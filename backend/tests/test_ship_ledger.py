"""Tests for core/ship_ledger: the landings on a branch and who owns each (design
docs/design/2026-12-01-ship-loop.md §3, §4.1, §4.5, §5.3, §8 row A and invariant 1).

What is tested (real git repos in tmp_path; the dispatch rows and run records the owner
sources point at are stubbed):
- invariant 1: every forward move of the branch is exactly one landing with the right
  owner: a session stamp, a Hive landing (``session=none`` + ``Hive-Dispatch``), a
  pipeline landing (``Agent-Run``), an outside ``merge kiro/x`` fast-forward, a bare
  terminal commit, a real merge commit (walked on ``--first-parent``), a direct commit
  made under the ``swarm-commit`` ``GIT_REFLOG_ACTION``;
- the owner sources are tried in order (the mutation check reverts this order);
- a move that is not forward is no landing;
- ``refresh`` is idempotent, reads only new entries, marks ``pushed`` from
  ``refs/remotes/origin/<branch>`` and runs no network command;
- a corrupt ledger is renamed aside and rebuilt; concurrent writers lose nothing;
- the owners of ``landings_in_range`` / ``steward_for`` (including nobody to steward);
- a direct commit under ``commit_action``'s ``GIT_REFLOG_ACTION`` is its session's, and
  ``session_worktree land``'s own stamp still wins for its moves under it;
- the Swarm Out refresh loop runs the ledger refresh on its own pool and survives it failing.
"""
from __future__ import annotations

import asyncio
import contextlib
import io
import json
import os
import subprocess
import threading
from pathlib import Path

import pytest

from core import app_session_id as asi
from core import session_landings
from core import ship_ledger

SID = "11111111-2222-3333-4444-555555555555"
HIVE_OWNER = "hive-owner-session"
RUN_OWNER = "run-owner-session"
DISPATCH = "so_aaaaaaaaaaaa"
RUN = "run_0123abcd"
KEY = asi.session_key(SID)


def _g(cwd, *a, env=None):
    return subprocess.run(["git", "-C", str(cwd), *a], check=True, capture_output=True,
                          text=True, env={**os.environ, **(env or {})}).stdout


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    data = tmp_path / "appdata"
    (data / "SwarmWS").mkdir(parents=True)
    monkeypatch.setattr("config.get_app_data_dir", lambda: data)
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                 "GIT_COMMITTER_EMAIL": "t@t"}.items():
        monkeypatch.setenv(k, v)
    for k in ("SWARM_APP_SESSION_ID", "SWARM_TURN_ID", "GIT_REFLOG_ACTION"):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture()
def owners(monkeypatch):
    """The dispatch row and the run record the trailers name (stubbed readers)."""
    from core import swarm_out, swarm_run
    rows = {DISPATCH: {"dispatch_id": DISPATCH, "dispatched_from": HIVE_OWNER}}
    runs = {RUN: RUN_OWNER}

    def row_of(dispatch_id):
        if dispatch_id not in rows:
            raise swarm_out.SwarmOutError(f"no dispatch {dispatch_id!r}")
        return rows[dispatch_id]

    def lead(run_id):
        owner = runs.get(run_id)
        return swarm_run.Lead(run_id=run_id, project="P", owner=owner, status="completed",
                              stage="reflect") if owner else None
    monkeypatch.setattr(swarm_out, "_log_row_of", row_of)
    monkeypatch.setattr(swarm_run, "lead", lead)
    return {"rows": rows, "runs": runs}


def _repo(path):
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    (path / "a.txt").write_text("a\n")
    _g(path, "add", "-A")
    _g(path, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "init")
    return path


def _commit(repo, name, msg=None, env=None):
    (Path(repo) / name).write_text(name + "\n")
    _g(repo, "add", "-A")
    _g(repo, "-c", "core.hooksPath=/dev/null", "commit", "-qm", msg or name, env=env)
    return _g(repo, "rev-parse", "HEAD").strip()


def _side(repo, branch, *commits):
    """Commits on *branch* (new, off main's tip); main stays checked out."""
    _g(repo, "checkout", "-q", "-b", branch)
    for name, msg in commits:
        _commit(repo, name, msg)
    _g(repo, "checkout", "-q", "main")


def _ff(repo, branch, action=None):
    _g(repo, "merge", "-q", "--ff-only", branch,
       env={"GIT_REFLOG_ACTION": action} if action else None)
    return _g(repo, "rev-parse", "main").strip()


def _head(repo):
    return _g(repo, "rev-parse", "main").strip()


def _fp(repo, onto, new):
    out = _g(repo, "rev-list", "--first-parent", "--reverse", f"{onto}..{new}")
    return out.split()


def _fixture(repo, monkeypatch):
    """The seven landings of invariant 1, in order; returns {name: (onto, new)}."""
    moves = {}
    # 1. a session landing: session_worktree's stamp with a real session key
    onto = _head(repo)
    branch = f"session/{KEY}-t1"
    _side(repo, branch, ("s1", "s1"), ("s2", "s2"))
    monkeypatch.setenv("SWARM_APP_SESSION_ID", SID)
    moves["session"] = (onto, _ff(repo, branch, session_landings.stamp(branch, onto)))
    monkeypatch.delenv("SWARM_APP_SESSION_ID")
    # 2. a Hive landing: return-land's stamp with session=none + the dispatch trailer
    onto = _head(repo)
    _side(repo, "hive-tip", ("h1", f"hive work\n\nHive-Dispatch: {DISPATCH}"))
    moves["hive"] = (onto, _ff(repo, "hive-tip",
                               f"swarm-land hive/{DISPATCH} session=none turn=none onto={onto}"))
    # 3. a pipeline landing with no session in its stamp: the Agent-Run trailer
    onto = _head(repo)
    _side(repo, f"run/{RUN}", ("r1", f"run work\n\nAgent-Run: {RUN}"))
    moves["run"] = (onto, _ff(repo, f"run/{RUN}", session_landings.stamp(f"run/{RUN}", onto)))
    # 4. the person's Kiro merge, a fast-forward with git's own message
    onto = _head(repo)
    _side(repo, "kiro/x", ("k1", "kiro one"), ("k2", "kiro two"))
    moves["kiro"] = (onto, _ff(repo, "kiro/x"))
    # 5. a bare terminal commit
    onto = _head(repo)
    moves["terminal"] = (onto, _commit(repo, "t1", "terminal"))
    # 6. a real merge commit: walked on --first-parent only
    onto = _head(repo)
    _side(repo, "feat", ("f1", "feat one"), ("f2", "feat two"))
    _g(repo, "merge", "-q", "--no-ff", "feat", "-m", "merge feat")
    moves["merge"] = (onto, _head(repo))
    # 7. a direct commit made under the swarm-commit GIT_REFLOG_ACTION
    onto = _head(repo)
    env = {"GIT_REFLOG_ACTION": session_landings.commit_action(SID)}
    moves["direct"] = (onto, _commit(repo, "d1", "direct", env=env))
    return moves


def _landings(repo, branch="main"):
    """*branch*'s landings as ``refresh`` records them, oldest first."""
    return [lg for lg in ship_ledger.refresh(repo, branch)["landings"] if lg["branch"] == branch]


def _owners(ledger, last_green_sha, red_sha):
    """The owner of each landing in ``(last_green, red]``, oldest first."""
    return [lg["owner"] for lg in ship_ledger.landings_in_range(ledger, last_green_sha, red_sha)]


# ── invariant 1 ──────────────────────────────────────────────────────────────

def test_every_landing_maps_to_one_owner(tmp_path, monkeypatch, owners):
    repo = _repo(tmp_path / "r")
    moves = _fixture(repo, monkeypatch)
    landings = _landings(repo)
    assert [(lg["onto"], lg["new"]) for lg in landings] == list(moves.values())
    by = dict(zip(moves, landings))
    want = {
        "session": {"kind": "session", "id": KEY, "session": KEY},
        "hive": {"kind": "dispatch", "id": DISPATCH, "session": asi.session_key(HIVE_OWNER)},
        "run": {"kind": "run", "id": RUN, "session": asi.session_key(RUN_OWNER)},
        "kiro": {"kind": "outside", "id": None, "session": None},
        "terminal": {"kind": "outside", "id": None, "session": None},
        "merge": {"kind": "outside", "id": None, "session": None},
        "direct": {"kind": "session", "id": KEY, "session": KEY},
    }
    for name, lg in by.items():
        assert lg["owner"] == want[name], name
        onto, new = moves[name]
        assert lg["shas"] == _fp(repo, onto, new), name
        assert set(lg) >= {"id", "onto", "new", "shas", "owner", "at"}
        assert isinstance(lg["at"], int) and lg["at"] > 0
    assert len(by["merge"]["shas"]) == 1          # the merge commit, not feat's two
    assert len(by["session"]["shas"]) == 2 and len(by["kiro"]["shas"]) == 2
    # every first-parent commit after init is in exactly one landing
    init = _g(repo, "rev-list", "--max-parents=0", "main").strip()
    every = [s for lg in landings for s in lg["shas"]]
    assert sorted(every) == sorted(_fp(repo, init, _head(repo)))
    assert len(set(lg["id"] for lg in landings)) == len(landings)


def test_owner_resolution_order(tmp_path, monkeypatch, owners):
    repo = _repo(tmp_path / "r")
    # a session stamp beats an Agent-Run trailer
    monkeypatch.setenv("SWARM_APP_SESSION_ID", SID)
    onto = _head(repo)
    branch = f"run/{RUN}"
    _side(repo, branch, ("a", f"a\n\nAgent-Run: {RUN}"))
    _ff(repo, branch, session_landings.stamp(branch, onto))
    monkeypatch.delenv("SWARM_APP_SESSION_ID")
    # Hive-Dispatch beats Agent-Run (a Hive's pipeline run)
    onto = _head(repo)
    _side(repo, "hive-tip", ("b", f"b\n\nHive-Dispatch: {DISPATCH}\nAgent-Run: {RUN}"))
    _ff(repo, "hive-tip", f"swarm-land hive/{DISPATCH} session=none turn=none onto={onto}")
    # a pipeline landing with no session: the run, not the swarm-commit-less outside
    onto = _head(repo)
    _side(repo, "run-tip", ("c", f"c\n\nAgent-Run: {RUN}"))
    _ff(repo, "run-tip", f"swarm-land run/{RUN} session=none turn=none onto={onto}")
    kinds = [lg["owner"]["kind"] for lg in _landings(repo)]
    assert kinds == ["session", "dispatch", "run"]


def test_unknown_dispatch_or_run_is_still_its_kind(tmp_path, monkeypatch, owners):
    repo = _repo(tmp_path / "r")
    owners["rows"].clear()
    owners["runs"].clear()
    onto = _head(repo)
    _side(repo, "h", ("a", f"a\n\nHive-Dispatch: {DISPATCH}"))
    _ff(repo, "h", f"swarm-land hive/{DISPATCH} session=none turn=none onto={onto}")
    onto = _head(repo)
    _side(repo, "r", ("b", f"b\n\nAgent-Run: {RUN}"))
    _ff(repo, "r", f"swarm-land run/{RUN} session=none turn=none onto={onto}")
    got = [lg["owner"] for lg in _landings(repo)]
    assert got == [{"kind": "dispatch", "id": DISPATCH, "session": None},
                   {"kind": "run", "id": RUN, "session": None}]


def test_copied_trailers_stay_outside(tmp_path, monkeypatch, owners):
    """A trailer is text any author writes: a pulled or merged commit, a terminal commit,
    or a landing stamped for another id never takes the dispatch's or the run's owner."""
    repo = _repo(tmp_path / "r")
    trailers = f"\n\nHive-Dispatch: {DISPATCH}\nAgent-Run: {RUN}"
    _side(repo, "contrib", ("p1", "contributed" + trailers))
    _g(repo, "merge", "-q", "--ff-only", "contrib", env={"GIT_REFLOG_ACTION": "pull"})
    _commit(repo, "t", "terminal" + trailers)
    onto = _head(repo)
    _side(repo, "other", ("o", "other" + trailers))
    _ff(repo, "other", f"swarm-land hive/so_bbbbbbbbbbbb session=none turn=none onto={onto}")
    _commit(repo, "c", "commit" + trailers,
            env={"GIT_REFLOG_ACTION": session_landings.commit_action(SID)})
    got = [lg["owner"] for lg in _landings(repo)]
    outside = {"kind": "outside", "id": None, "session": None}
    assert got == [outside, outside, outside, _session(KEY)]


def test_landings_without_trailers_keep_their_owner_from_the_stamp(tmp_path, owners):
    """A repository whose Brain turned attribution off (core/repo_attribution) lands with
    no Hive-Dispatch / Agent-Run trailer: the local reflog stamp names the owner."""
    repo = _repo(tmp_path / "r")
    onto = _head(repo)
    _side(repo, "h", ("a", "a hive change"))
    _ff(repo, "h", f"swarm-land hive/{DISPATCH} session=none turn=none onto={onto}")
    onto = _head(repo)
    _side(repo, "r", ("b", "a run change"))
    _ff(repo, "r", f"swarm-land run/{RUN} session=none turn=none onto={onto}")
    # a pulled commit with a copied trailer and no stamp stays outside (existing rule)
    _side(repo, "contrib", ("p", f"contributed\n\nHive-Dispatch: {DISPATCH}\nAgent-Run: {RUN}"))
    _g(repo, "merge", "-q", "--ff-only", "contrib", env={"GIT_REFLOG_ACTION": "pull"})
    # a stamp naming no valid id is no owner
    onto = _head(repo)
    _side(repo, "x", ("x", "x"))
    _ff(repo, "x", f"swarm-land hive/not-an-id session=none turn=none onto={onto}")
    got = [lg["owner"] for lg in _landings(repo)]
    outside = {"kind": "outside", "id": None, "session": None}
    assert got == [{"kind": "dispatch", "id": DISPATCH, "session": asi.session_key(HIVE_OWNER)},
                   {"kind": "run", "id": RUN, "session": asi.session_key(RUN_OWNER)},
                   outside, outside]


def _session(key):
    return {"kind": "session", "id": key, "session": key}


def test_non_forward_entries_are_no_landing(tmp_path, owners):
    repo = _repo(tmp_path / "r")
    a = _commit(repo, "a")
    b = _commit(repo, "b")
    _g(repo, "reset", "-q", "--hard", a)               # backwards
    _g(repo, "checkout", "-q", "-b", "other", a)
    c = _commit(repo, "c")
    _g(repo, "checkout", "-q", "main")
    _g(repo, "reset", "-q", "--hard", b)               # forward again (a reset that adds b)
    _g(repo, "reset", "-q", "--hard", c)               # a rewrite: c is not after b
    _g(repo, "update-ref", "refs/heads/main", c)       # no move at all
    got = _landings(repo)
    init = _g(repo, "rev-list", "--max-parents=0", "main").strip()
    # the reset back to b moves main forward again: a landing of its own (b came back)
    assert [(lg["onto"], lg["new"]) for lg in got] == [(init, a), (a, b), (a, b)]
    assert got[2]["owner"]["kind"] == "outside" and len({lg["id"] for lg in got}) == 3


def test_an_amended_commit_is_a_landing_onto_its_parent(tmp_path, owners):
    # git commit --amend replaces the last commit: the amended one must ship, and the
    # one it replaced has left the branch (it was a landing of its own)
    repo = _repo(tmp_path / "r")
    a = _commit(repo, "a")
    (Path(repo) / "b").write_text("b\n")
    _g(repo, "add", "-A")
    _g(repo, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "b")
    b = _head(repo)
    _g(repo, "-c", "core.hooksPath=/dev/null", "commit", "-q", "--amend", "-m", "b, reworded")
    b2 = _head(repo)
    got = _landings(repo)
    assert [(lg["onto"], lg["new"]) for lg in got][-2:] == [(a, b), (a, b2)]
    assert got[-1]["shas"] == [b2]
    assert len({lg["id"] for lg in got}) == len(got)
    # a reset onto a commit with the same parent is still a rewrite, no landing
    _g(repo, "checkout", "-q", "-b", "other", a)
    c = _commit(repo, "c")
    _g(repo, "checkout", "-q", "main")
    _g(repo, "reset", "-q", "--hard", c)
    assert [lg["new"] for lg in _landings(repo)][-1] == b2


def test_reftable_repo_reads_the_same(tmp_path, owners):
    path = tmp_path / "rt"
    r = subprocess.run(["git", "init", "-q", "-b", "main", "--ref-format=reftable", str(path)],
                       capture_output=True)
    if r.returncode != 0:
        pytest.skip("git without reftable")
    (path / "x").write_text("x")
    _g(path, "add", "-A")
    _g(path, "commit", "-qm", "init")
    a = _commit(path, "a")
    b = _commit(path, "b")
    init = _g(path, "rev-list", "--max-parents=0", "main").strip()
    news = [(lg["onto"], lg["new"]) for lg in _landings(path)]
    assert news == [(init, a), (a, b)]


# ── refresh ──────────────────────────────────────────────────────────────────

def test_refresh_is_idempotent_and_marks_pushed(tmp_path, monkeypatch, owners):
    repo = _repo(tmp_path / "r")
    _g(repo, "remote", "add", "origin", "https://github.com/acme/widget.git")
    moves = _fixture(repo, monkeypatch)
    _g(repo, "update-ref", "refs/remotes/origin/main", moves["run"][1])
    led = ship_ledger.refresh(repo, "main")
    path = ship_ledger.ledger_path(repo)
    assert path.parent == Path(ship_ledger.state_dir()) and path.is_file()
    assert path.name == ship_ledger.repo_key(repo) + ".json"
    assert led["version"] == ship_ledger.SCHEMA_VERSION
    states = [lg["state"] for lg in led["landings"]]
    assert states == ["pushed"] * 3 + ["landed"] * 4
    first = path.read_bytes()
    again = ship_ledger.refresh(repo, "main")
    assert again["landings"] == led["landings"]
    assert path.read_bytes() == first                  # nothing new: not rewritten
    # origin moves on: the next refresh marks the rest, and nothing recorded changes
    _g(repo, "update-ref", "refs/remotes/origin/main", _head(repo))
    third = ship_ledger.refresh(repo, "main")
    assert [lg["state"] for lg in third["landings"]] == ["pushed"] * 7
    base = ("id", "branch", "onto", "new", "shas", "owner", "at", "reflog")
    assert [{k: lg[k] for k in base} for lg in third["landings"]] == \
        [{k: lg[k] for k in base} for lg in led["landings"]]


def test_refresh_reads_only_new_entries(tmp_path, monkeypatch, owners):
    repo = _repo(tmp_path / "r")
    _fixture(repo, monkeypatch)
    ship_ledger.refresh(repo, "main")
    resolved = []
    real = ship_ledger._owner
    monkeypatch.setattr(ship_ledger, "_owner",
                        lambda *a, **k: resolved.append(a) or real(*a, **k))
    owners["rows"][DISPATCH] = {"dispatch_id": DISPATCH, "dispatched_from": "someone-else"}
    assert ship_ledger.refresh(repo, "main")["landings"][1]["owner"]["session"] == \
        asi.session_key(HIVE_OWNER)                    # a recorded landing never changes
    assert resolved == []
    _commit(repo, "late")
    led = ship_ledger.refresh(repo, "main")
    assert len(resolved) == 1 and len(led["landings"]) == 8


def test_refresh_runs_no_network_command(tmp_path, monkeypatch, owners):
    repo = _repo(tmp_path / "r")
    _g(repo, "remote", "add", "origin", "https://github.com/acme/widget.git")
    _fixture(repo, monkeypatch)
    _g(repo, "update-ref", "refs/remotes/origin/main", _head(repo))
    calls = []
    real = subprocess.run

    def spy(argv, *a, **k):
        calls.append(list(argv))
        return real(argv, *a, **k)
    monkeypatch.setattr(ship_ledger.subprocess, "run", spy)
    ship_ledger.refresh(repo, "main")
    ship_ledger.record_push(repo, _head(repo), 1)
    assert calls and all(c[0] == "git" for c in calls)
    net = {"fetch", "push", "pull", "ls-remote", "clone", "remote"}
    assert not [c for c in calls if net & set(c)]


def test_corrupt_ledger_is_isolated_and_rebuilt(tmp_path, monkeypatch, owners):
    repo = _repo(tmp_path / "r")
    _fixture(repo, monkeypatch)
    ship_ledger.refresh(repo, "main")
    path = ship_ledger.ledger_path(repo)
    path.write_text("{not json")
    led = ship_ledger.refresh(repo, "main")
    assert len(led["landings"]) == 7
    aside = [p for p in path.parent.iterdir() if p.name.startswith(path.name + ".corrupt-")]
    assert len(aside) == 1 and aside[0].read_text() == "{not json"
    assert json.loads(path.read_text())["landings"] == led["landings"]
    # a JSON file that is not a ledger is set aside the same way
    path.write_text(json.dumps([1, 2]))
    assert len(ship_ledger.refresh(repo, "main")["landings"]) == 7
    assert len([p for p in path.parent.iterdir() if ".corrupt-" in p.name]) == 2
    # a ledger of a NEWER schema is left as it is, and refused
    newer = json.dumps({"version": ship_ledger.SCHEMA_VERSION + 1, "landings": []})
    path.write_text(newer)
    with pytest.raises(ship_ledger.LedgerError):
        ship_ledger.refresh(repo, "main")
    assert path.read_text() == newer


def test_repo_key_from_the_origin_url(tmp_path):
    a = _repo(tmp_path / "a")
    b = _repo(tmp_path / "b")
    _g(a, "remote", "add", "origin", "https://github.com/Acme/widget.git")
    _g(b, "remote", "add", "origin", "git@github.com:Acme/widget")
    assert ship_ledger.repo_key(a) == ship_ledger.repo_key(b)
    assert ship_ledger.repo_key(a).startswith("github.com-Acme-widget-")
    c = _repo(tmp_path / "c")                          # no origin: keyed by its path
    assert ship_ledger.repo_key(c).startswith("local-c-")
    assert ship_ledger.repo_key(c) != ship_ledger.repo_key(_repo(tmp_path / "x" / "c"))


def test_repo_key_of_an_ssh_url_origin(tmp_path):
    keys = set()
    for i, origin in enumerate(("ssh://git.example.com:2222/pkg/Widget", "ssh://git@git.example.com/pkg/Widget.git",
                                "git@git.example.com:pkg/Widget", "https://git.example.com/pkg/Widget")):
        r = _repo(tmp_path / f"r{i}")
        _g(r, "remote", "add", "origin", origin)
        keys.add(ship_ledger.repo_key(r))
    assert len(keys) == 1 and keys.pop().startswith("git.example.com-pkg-Widget-")


def test_a_ledger_kept_under_the_path_key_moves_to_the_origin_key(tmp_path, monkeypatch, owners):
    # before core/task_repos read ssh:// URLs, such an origin was keyed by the checkout's
    # path: its ledger (landings, holds, cursors) is carried over, never started anew
    repo = _repo(tmp_path / "r")
    _commit(repo, "b")
    led = ship_ledger.refresh(repo, "main")
    earlier = ship_ledger.ledger_path(repo)
    assert earlier.name.startswith("local-r-")
    lid = led["landings"][-1]["id"]
    ship_ledger.hold(repo, lid, "not sure about it")
    _g(repo, "remote", "add", "origin", "ssh://git.example.com:2222/pkg/Widget")
    path = ship_ledger.ledger_path(repo)
    assert path != earlier and not path.exists()
    assert [lg["id"] for lg in ship_ledger.load(repo)["landings"]] == [lg["id"] for lg in led["landings"]]
    again = ship_ledger.refresh(repo, "main")
    assert path.is_file() and not earlier.exists()
    assert again["key"] == json.loads(path.read_text())["key"] == ship_ledger.repo_key(repo)
    held = next(lg for lg in again["landings"] if lg["id"] == lid)
    assert held["state"] == "held" and held["hold"]["why"] == "not sure about it"


# ── the update API ───────────────────────────────────────────────────────────

def _ledger(tmp_path, monkeypatch):
    repo = _repo(tmp_path / "r")
    moves = _fixture(repo, monkeypatch)
    return repo, moves, ship_ledger.refresh(repo, "main")


def test_update_api(tmp_path, monkeypatch, owners):
    repo, moves, led = _ledger(tmp_path, monkeypatch)
    ids = [lg["id"] for lg in led["landings"]]
    led = ship_ledger.record_push(repo, moves["run"][1], 100)
    assert [lg["state"] for lg in led["landings"]][:4] == ["pushed"] * 3 + ["landed"]
    assert led["pushes"] == [{"sha": moves["run"][1], "at": 100}]
    led = ship_ledger.record_ci(repo, moves["hive"][1], [{"name": "CI"}], "shipped")
    assert [lg["state"] for lg in led["landings"]][:3] == ["shipped", "shipped", "pushed"]
    assert led["ci"][moves["hive"][1]]["state"] == "shipped"
    led = ship_ledger.record_ci(repo, moves["run"][1], [{"name": "CI"}], "red")
    assert led["landings"][2]["state"] == "pushed"     # attribution is the caller's
    led = ship_ledger.set_state(repo, ids[2], "red", "CI failed on it")
    assert led["landings"][2]["state"] == "red" and led["landings"][2]["why"] == "CI failed on it"
    led = ship_ledger.hold(repo, ids[3], "not sure about it")
    assert led["landings"][3]["state"] == "held"
    led = ship_ledger.record_ci(repo, _head(repo), [], "shipped")
    assert led["landings"][3]["state"] == "held"       # a hold is never shipped past
    assert led["landings"][2]["state"] == "shipped"    # a later green ships the red below it
    led = ship_ledger.release_hold(repo, ids[3])
    assert led["landings"][3]["state"] == "landed" and led["landings"][3]["hold"] is None
    assert ship_ledger.count(repo, ids[2], "fix") == 1
    assert ship_ledger.count(repo, ids[2], "fix") == 2
    assert ship_ledger.count(repo, ids[2], "rerun") == 1
    assert ship_ledger.count(repo, ids[2], "fix", add=0) == 2
    with pytest.raises(ship_ledger.LedgerError):
        ship_ledger.count(repo, ids[2], "bogus")
    with pytest.raises(ship_ledger.LedgerError):
        ship_ledger.hold(repo, "l_nope", "why")
    with pytest.raises(ship_ledger.LedgerError):
        ship_ledger.record_ci(repo, _head(repo), [], "maybe")
    final = ship_ledger.load(repo)["landings"][2]
    assert final["counts"] == {"fix": 2, "rerun": 1, "revert": 0} and final["state"] == "shipped"


def test_set_state_refuses_unknown_state(tmp_path, monkeypatch, owners):
    repo, _moves, led = _ledger(tmp_path, monkeypatch)
    before = ship_ledger.ledger_path(repo).read_bytes()
    with pytest.raises(ship_ledger.LedgerError):
        ship_ledger.set_state(repo, led["landings"][0]["id"], "almost", "why")
    assert ship_ledger.ledger_path(repo).read_bytes() == before
    assert set(ship_ledger.STATES) == {"landed", "pushed", "shipped", "red", "infra", "held"}


def test_concurrent_record_calls_lose_no_write(tmp_path, monkeypatch, owners):
    repo, _moves, led = _ledger(tmp_path, monkeypatch)
    lid = led["landings"][0]["id"]
    shas = [f"{i:040x}" for i in range(24)]
    errors = []

    def work(i):
        try:
            ship_ledger.record_ci(repo, shas[i], [{"n": i}], "wait")
            ship_ledger.count(repo, lid, "rerun")
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)
    threads = [threading.Thread(target=work, args=(i,)) for i in range(len(shas))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    final = ship_ledger.load(repo)
    assert set(final["ci"]) == set(shas)
    assert ship_ledger.count(repo, lid, "rerun", add=0) == len(shas)


def test_hold_bookkeeping(tmp_path, monkeypatch, owners):
    repo, _moves, led = _ledger(tmp_path, monkeypatch)
    lid = led["landings"][0]["id"]
    with pytest.raises(ship_ledger.LedgerError):
        ship_ledger.set_state(repo, lid, "held", "only hold() holds")
    ship_ledger.set_state(repo, lid, "shipped", "green")
    ship_ledger.hold(repo, lid, "unsure")
    led = ship_ledger.set_state(repo, lid, "red", "CI failed")
    assert led["landings"][0]["hold"] is None
    led = ship_ledger.release_hold(repo, lid)           # nothing held: the red stays
    assert led["landings"][0]["state"] == "red"
    ship_ledger.hold(repo, lid, "unsure again")
    ship_ledger.hold(repo, lid, "still unsure")         # a second hold keeps where it came from
    led = ship_ledger.release_hold(repo, lid)
    assert led["landings"][0]["state"] == "red" and led["landings"][0]["hold"] is None


def test_refresh_keeps_progress_when_an_entry_fails(tmp_path, monkeypatch, owners):
    repo = _repo(tmp_path / "r")
    for i in range(7):
        _commit(repo, f"c{i}")
    monkeypatch.setattr(ship_ledger, "CHUNK", 2)
    real = ship_ledger._landing
    calls = {"n": 0}

    def flaky(*a, **k):
        calls["n"] += 1
        if calls["n"] == 5:
            raise ship_ledger.LedgerError("git log timed out in r")
        return real(*a, **k)
    monkeypatch.setattr(ship_ledger, "_landing", flaky)
    with pytest.raises(ship_ledger.LedgerError):
        ship_ledger.refresh(repo, "main")
    # call 1 is init's entry (no landing), 2-4 land c0-c2 (c0-c1 written as a chunk),
    # call 5 (c3) fails: c2, resolved after the last chunk, is written too
    assert len(ship_ledger.load(repo)["landings"]) == 3   # what was resolved is kept
    led = ship_ledger.refresh(repo, "main")
    assert calls["n"] == 9                                # the next pass resolved only c3-c6
    assert [lg["new"] for lg in led["landings"]] == \
        _g(repo, "rev-list", "--reverse", "main").split()[1:]


def test_record_calls_can_be_scoped_to_a_branch(tmp_path, monkeypatch, owners):
    repo = _repo(tmp_path / "r")
    _commit(repo, "m1")
    _g(repo, "branch", "rel")
    _g(repo, "checkout", "-q", "rel")
    _commit(repo, "r1")
    _g(repo, "checkout", "-q", "main")
    _g(repo, "merge", "-q", "--ff-only", "rel")
    ship_ledger.refresh(repo, "main")
    led = ship_ledger.refresh(repo, "rel")
    led = ship_ledger.record_push(repo, _head(repo), 1, branch="rel")
    by_branch = {}
    for lg in led["landings"]:
        by_branch.setdefault(lg["branch"], set()).add(lg["state"])
    assert by_branch == {"main": {"landed"}, "rel": {"pushed"}}
    led = ship_ledger.record_ci(repo, _head(repo), [], "shipped", branch="main")
    assert {lg["state"] for lg in led["landings"] if lg["branch"] == "main"} == {"shipped"}
    assert {lg["state"] for lg in led["landings"] if lg["branch"] == "rel"} == {"pushed"}


def test_one_checkout_per_ledger(tmp_path, monkeypatch, owners):
    a = _repo(tmp_path / "a")
    b = _repo(tmp_path / "b")
    for r in (a, b):
        _g(r, "remote", "add", "origin", "https://github.com/acme/widget.git")
        _commit(r, "x")
    ship_ledger.refresh(a, "main")
    with pytest.raises(ship_ledger.LedgerError):
        ship_ledger.refresh(b, "main")
    monkeypatch.setattr("config.get_swarmws", lambda: tmp_path / "ws")
    proj = tmp_path / "ws" / "Projects" / "P"
    proj.mkdir(parents=True)
    rows = "".join(
        f"- repo: {r.name}\n  kind: external\n  clone: https://github.com/acme/widget.git\n"
        f"  worktree: {r}\n  delivery_contract:\n    remote_kind: github-pr\n"
        f"    branch: main\n    review_path: pr\n    auto_send: never\n" for r in (a, b))
    (proj / "bindings.yaml").write_text(f"bindings:\n{rows}")
    assert ship_ledger.bound_repos() == [(a.resolve(), "main")]
    # a checkout moved away: the ledger follows it to where it is now
    moved = tmp_path / "moved"
    a.rename(moved)
    assert ship_ledger.refresh(moved, "main")["repo"] == str(moved.resolve())


# ── owners and the steward ───────────────────────────────────────────────────

def test_the_steward_is_the_newest_live_owner_within_one_second(tmp_path, monkeypatch, owners):
    # landings made in the same second: the ledger's order says which is newer
    _r, _m, led = _ledger(tmp_path, monkeypatch)
    only_out = [{"kind": "outside", "id": None, "session": None}]
    for at in (5, None):
        same = {**led, "landings": [{**lg, "at": at} for lg in led["landings"]]}
        assert ship_ledger.steward_for(same, only_out, [asi.session_key(HIVE_OWNER), SID]) == KEY
    split = {**led, "landings": [{**lg, "at": 1 if i == 0 else 2} for i, lg in enumerate(led["landings"])]}
    assert ship_ledger.steward_for(split, only_out, [asi.session_key(HIVE_OWNER), SID]) == KEY


def test_owners_in_range_and_steward(tmp_path, monkeypatch, owners):
    repo, moves, led = _ledger(tmp_path, monkeypatch)
    run_o = {"kind": "run", "id": RUN, "session": asi.session_key(RUN_OWNER)}
    outside = {"kind": "outside", "id": None, "session": None}
    got = _owners(led, moves["hive"][1], moves["merge"][1])
    assert got == [run_o, outside, outside, outside]
    assert ship_ledger.steward_for(led, got, []) == run_o["session"]
    # a red mid-landing still names that landing
    mid = _fp(repo, *moves["kiro"])[0]
    assert _owners(led, moves["run"][1], mid) == [outside]
    # only outside landings: the newest live owner session of the repo
    only_out = _owners(led, moves["run"][1], moves["merge"][1])
    assert only_out == [outside] * 3
    assert ship_ledger.steward_for(led, only_out, [HIVE_OWNER, "unrelated"]) == \
        asi.session_key(HIVE_OWNER)
    assert ship_ledger.steward_for(led, only_out, [asi.session_key(HIVE_OWNER), SID]) == KEY
    # nobody: no owned landing in range and no live owner
    assert ship_ledger.steward_for(led, only_out, ["unrelated"]) is None
    assert ship_ledger.steward_for(led, [], []) is None
    # no green yet: everything up to the red
    assert len(_owners(led, None, moves["run"][1])) == 3


# ── direct commits: the session's GIT_REFLOG_ACTION ──────────────────────────

def test_commit_action_stamps_a_direct_commit(tmp_path, owners):
    env = {"GIT_REFLOG_ACTION": session_landings.commit_action(SID)}
    assert env["GIT_REFLOG_ACTION"] == f"swarm-commit session={KEY}"
    repo = _repo(tmp_path / "r")
    _commit(repo, "d", "direct", env=env)
    msg = _g(repo, "reflog", "show", "--format=%gs", "-n1", "main").strip()
    assert msg == f"swarm-commit session={KEY}: direct"
    (lg,) = _landings(repo)
    assert lg["owner"] == {"kind": "session", "id": KEY, "session": KEY}


def test_session_env_does_not_set_reflog_action(monkeypatch):
    """git uses GIT_REFLOG_ACTION for every ref it moves: set for a whole session it
    breaks ``git checkout -`` / ``@{-1}`` and the ``fetch`` / ``commit`` words other
    readers parse (core/session_landings module doc)."""
    from core.prompt_builder import with_app_session_id
    monkeypatch.setattr("core.session_inputs.latest_user_event_id", lambda sid: None)
    assert "GIT_REFLOG_ACTION" not in with_app_session_id({}, {"sdk_session_id": SID})


def test_land_stamp_wins_under_session_env(tmp_path, monkeypatch, owners):
    from scripts import session_worktree as sw
    monkeypatch.setenv("SWARM_APP_SESSION_ID", SID)
    monkeypatch.setenv("GIT_REFLOG_ACTION", session_landings.commit_action("someone-else"))
    repo = _repo(tmp_path / "proj")

    def cli(*args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = sw.main(list(args))
        return rc, json.loads(buf.getvalue())
    rc, out = cli("create", str(repo), "--name", "t1")
    assert rc == 0, out
    _commit(out["path"], "b.py")
    rc, landed = cli("land", out["path"])
    assert rc == 0 and landed["landed"], landed
    msg = _g(repo, "reflog", "show", "--format=%gs", "-n1", "main").strip()
    assert msg.startswith(f"swarm-land {out['branch']} session={KEY} ")
    (lg,) = _landings(repo)
    assert lg["owner"] == {"kind": "session", "id": KEY, "session": KEY}


# ── wiring: the Swarm Out refresh loop ───────────────────────────────────────

def _loop_once(monkeypatch, passes=2):
    from core import swarm_out, swarm_out_wake, swarm_run_conductor
    rounds = {"n": 0}

    async def sleep(s):
        rounds["n"] += 1
        if swarm_out._SHIP is not None:
            await asyncio.wait({swarm_out._SHIP})
        if rounds["n"] >= passes:
            raise asyncio.CancelledError

    async def nothing(*a, **k):
        return False
    monkeypatch.setattr(swarm_out.asyncio, "sleep", sleep)
    monkeypatch.setattr(swarm_out_wake, "wake_sessions", nothing)
    monkeypatch.setattr(swarm_run_conductor, "end_children", nothing)
    monkeypatch.setattr(swarm_out, "_SHIP", None)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(swarm_out.run_refresh_loop())
    return rounds


def test_refresh_loop_runs_ledger_on_its_pool(monkeypatch):
    seen = []
    monkeypatch.setattr(ship_ledger, "refresh_all",
                        lambda: seen.append(threading.current_thread().name) or [])
    _loop_once(monkeypatch)
    assert seen and all(n.startswith("swarm-ship_ledger") for n in seen)


def test_refresh_loop_survives_ledger_error(monkeypatch):
    calls = []

    def boom():
        calls.append(1)
        raise OSError("disk")
    monkeypatch.setattr(ship_ledger, "refresh_all", boom)
    rounds = _loop_once(monkeypatch, passes=3)
    assert rounds["n"] == 3 and len(calls) == 3


def test_refresh_all_refreshes_each_bound_repo(tmp_path, monkeypatch, owners):
    good = _repo(tmp_path / "good")
    _commit(good, "x")
    monkeypatch.setattr(ship_ledger, "bound_repos",
                        lambda: [(tmp_path / "missing", "main"), (good, "main")])
    out = ship_ledger.refresh_all()
    assert [r["landings"] for r in out if r.get("repo") == str(good.resolve())] == [1]
    assert any(r.get("error") for r in out)


def test_a_store_being_moved_never_reads_as_absent(tmp_path):
    new, old = tmp_path / "new.json", tmp_path / "old.json"
    old.write_text("{}")
    seen = []

    def parse(p):
        seen.append(p.name)
        if p == old:                       # renamed by a writer between the two reads
            os.replace(old, new)
            return None
        return {"at": p.name} if p.exists() else None
    assert ship_ledger.read_moving(parse, new, old) == {"at": "new.json"}
    assert seen == ["new.json", "old.json", "new.json"]
    assert ship_ledger.read_moving(lambda p: None, new, None) is None


def test_scan_logs_of_the_earlier_key_are_pruned(tmp_path, monkeypatch, owners):
    from core import ship_engine
    repo = _repo(tmp_path / "r")
    ship_ledger.refresh(repo, "main")
    path_key = ship_ledger.repo_key(repo)
    _g(repo, "remote", "add", "origin", "ssh://git.example.com:2222/pkg/Widget")
    led = ship_ledger.refresh(repo, "main")
    assert led["key_before"] == path_key and led["key"] == ship_ledger.repo_key(repo)
    logs = ship_ledger.state_dir() / "scans"
    logs.mkdir(parents=True, exist_ok=True)
    stale = [logs / f"{path_key}-1.log", logs / f"{led['key']}-1.log"]
    kept = logs / f"{path_key}-2.log"
    for f in [*stale, kept]:
        f.write_text("x")
        os.utime(f, (1, 1))
    ship_engine._prune_logs({**led, "ship_scans": {"k": {"exits": [{"log": str(kept)}]}}})
    assert not any(f.exists() for f in stale) and kept.exists()
