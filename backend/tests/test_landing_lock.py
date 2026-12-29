"""One landing at a time into a repository, whichever door it comes through
(core/run_worktree ``landing_lock``): a pipeline run's (core/run_protocol/landing), a Hive
run's (core/hive_return) and a session worktree's (scripts/session_worktree).

Questions:
- while a run's landing over two repositories is between them, can another landing move the
  second one (it once could: half of the change landed, and the run ended partial_land)?
- does each door, finding the lock held, land nothing, move nothing and say so?
"""
from __future__ import annotations

import asyncio
import threading
from contextlib import contextmanager
from pathlib import Path

import pytest

from core import run_worktree as rw
from core.run_lock import RunLockTimeout
from core.run_protocol import landing
from tests.test_hive_return import (DID, URL, _commit, _git_world, _hive_bundle, _no_network,  # noqa: F401
                                    _rewrites, git, world)
from tests.test_pipeline_v1_conformance_k2 import _git, _land, _repos


@contextmanager
def _another_landing(repo):
    """Another landing (its own thread, as another process would) holds *repo*'s lock."""
    held, done = threading.Event(), threading.Event()

    def hold():
        with rw.landing_lock(repo):
            held.set()
            done.wait(30)
    t = threading.Thread(target=hold)
    t.start()
    assert held.wait(10)
    try:
        yield
    finally:
        done.set()
        t.join(10)


@pytest.fixture(autouse=True)
def _short_wait(monkeypatch):
    monkeypatch.setattr(rw, "INTEGRATE_LOCK_TIMEOUT_S", 0.2)


def test_no_other_landing_moves_the_second_repo_between_the_two(tmp_path, monkeypatch):
    roots, bases, bindings = _repos(tmp_path)
    b, refused = Path(roots["b"]), []
    first = landing._fast_forward

    def between(root, commit, run_id=None):
        first(root, commit, run_id)
        if root == roots["a"]:
            def other():
                try:
                    with rw.landing_lock(b):
                        (b / "other.py").write_text("another landing\n")
                        _git(b, "add", "-A")
                        _git(b, "commit", "-q", "-m", "another landing")
                except RunLockTimeout:
                    refused.append(True)
            t = threading.Thread(target=other)
            t.start()
            t.join(20)
    monkeypatch.setattr(landing, "_fast_forward", between)
    commits = _land(tmp_path, roots, bases, bindings)
    assert refused == [True]
    assert {n: _git(Path(roots[n]), "rev-parse", "HEAD") for n in roots} == dict(commits)


def test_a_runs_landing_waits_for_another_and_lands_nothing_when_it_stays(tmp_path):
    roots, bases, bindings = _repos(tmp_path)
    with _another_landing(roots["b"]):
        with pytest.raises(landing.LandingError, match="another landing"):
            _land(tmp_path, roots, bases, bindings)
    assert {n: _git(Path(roots[n]), "rev-parse", "HEAD") for n in roots} == bases
    assert set(_land(tmp_path, roots, bases, bindings)) == {"a", "b"}      # then it lands


def test_a_hive_runs_landing_waits_for_the_same_lock(world, monkeypatch):  # noqa: F811
    from core import hive_return
    _no_network(monkeypatch, world)
    _commit(world["hive"], "src/a.py", "a = 2\n", "change")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    before = git(world["host"], "rev-parse", "main")
    with _another_landing(world["host"]):
        with pytest.raises(hive_return.ReturnError, match="another landing"):
            hive_return.land(DID, st["key"], st["tip"])
        assert git(world["host"], "rev-parse", "main") == before
    assert hive_return.land(DID, st["key"], st["tip"])["landed"]


def test_a_checkout_switched_while_the_landing_waited_gets_nothing(world, monkeypatch):  # noqa: F811
    """The merge moves whatever is checked out: the commit once landed on the branch the
    person had just switched to, and the run was recorded as landed on the other."""
    from core import hive_return
    _no_network(monkeypatch, world)
    _commit(world["hive"], "src/a.py", "a = 2\n", "change")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    before = git(world["host"], "rev-parse", "main")
    lock = rw.landing_lock

    @contextmanager
    def switched_meanwhile(*repos):
        with lock(*repos):
            git(world["host"], "checkout", "-q", "-b", "feature")
            yield
    monkeypatch.setattr(rw, "landing_lock", switched_meanwhile)
    with pytest.raises(hive_return.ReturnError, match="switched while landing"):
        hive_return.land(DID, st["key"], st["tip"])
    assert git(world["host"], "rev-parse", "main", "feature").split() == [before, before]
    monkeypatch.undo()


def test_a_session_worktrees_landing_waits_for_the_same_lock(tmp_path, monkeypatch):
    from scripts import session_worktree as sw
    roots, bases, _bindings = _repos(tmp_path)
    monkeypatch.setenv("SWARM_SESSION_WORKTREE_ROOT", str(tmp_path / "sw"))
    monkeypatch.setattr(sw, "_build_dirs", lambda path: None)
    wt = Path(sw.create(roots["a"], "fix")["path"])
    (wt / "new.py").write_text("x\n")
    _git(wt, "add", "-A")
    _git(wt, "commit", "-q", "-m", "new")
    tip = _git(wt, "rev-parse", "HEAD")
    with _another_landing(roots["a"]):
        with pytest.raises(sw.Refused, match="another landing"):
            sw.land(str(wt))
        assert _git(Path(roots["a"]), "rev-parse", "HEAD") == bases["a"]
        assert _git(wt, "rev-parse", "HEAD") == tip
    assert sw.land(str(wt))["landed"]
