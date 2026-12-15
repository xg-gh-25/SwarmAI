"""Tests for core.run_worktree and core.run_lock
(docs/design/pipeline-run-worktree.md §4, §5, §7, §8, §15).

Methodology: real git in temp repos (a "main checkout" with its own empty hooks dir,
so the machine's global git hooks never run), WT_ROOT / ledger redirected into
tmp_path through SWARM_WORKTREE_ROOT / SWARM_WORKTREE_LEDGER. Invariants pinned:
- the worktree is derived from run_id and every use re-validates it;
- T excludes un-added files and B; un-added files block landing;
- sync rebases onto the moved integration branch and reports conflicts until the
  unmerged list is empty;
- landing is ff-only: keeps non-overlapping uncommitted main edits, refuses on
  overlap / moved branch, and always returns the worktree to HEAD == base;
- an unintegrated worktree is deleted only after a verified ledger snapshot;
- the run lock is re-entrant per thread and excludes other processes.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from core import run_lock
from core import run_worktree as rw


@pytest.fixture(autouse=True)
def _projection_is_the_signed_view(monkeypatch):
    """These tests drive gate / sweeper LOGIC with hand-written run.json files and no
    protected contract. Whether those fields can be trusted is tested separately on
    real signed runs (test_worktree_signed_authority.py); here the projection stands in
    for the signed view."""
    from core import run_worktree as _rw
    # an "integrated" row stands in for the signed landing the real view reads
    monkeypatch.setattr(_rw, "_signed_view", lambda f, d: {
        **d, "id": f.parent.name, "project": f.parents[3].name,
        "_settled": any(isinstance(e, dict) and e.get("state") in ("integrated", "released")
                        for e in d.get("worktrees") or [])})


RUN = "run_abc123"


def _g(cwd, *args, check=True):
    p = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    if check and p.returncode != 0:
        raise AssertionError(f"git {args}: {p.stderr}")
    return p.stdout.strip()


@pytest.fixture
def env(tmp_path, monkeypatch):
    tmp = Path(os.path.realpath(tmp_path))
    main = tmp / "repos" / "swarmai"
    main.mkdir(parents=True)
    hooks = tmp / "hooks"
    hooks.mkdir()
    _g(main, "init", "-q", "-b", "main")
    for k, v in (("user.name", "T"), ("user.email", "t@example.com"),
                 ("core.hooksPath", str(hooks)), ("commit.gpgsign", "false")):
        _g(main, "config", k, v)
    (main / "a.py").write_text("a = 1\n")
    (main / "b.py").write_text("b = 1\n")
    (main / "c.py").write_text("c = 1\n")
    _g(main, "add", "-A")
    _g(main, "commit", "-q", "-m", "init")
    monkeypatch.setenv("SWARM_WORKTREE_ROOT", str(tmp / "wt"))
    monkeypatch.setenv("SWARM_WORKTREE_LEDGER", str(tmp / "ledger"))
    return {"main": main, "tmp": tmp, "hooks": hooks}


def _commit_main(main, name, text, msg="main moves"):
    (main / name).write_text(text)
    _g(main, "add", name)
    _g(main, "commit", "-q", "-m", msg)
    return _g(main, "rev-parse", "HEAD")


# ── create / validate ──────────────────────────────────────────────────────────
def test_create_derives_path_and_branch(env):
    e = rw.create(RUN, "swarmai", env["main"])
    wt = rw.wt_path(RUN, "swarmai")
    assert wt.is_dir() and e["state"] == "active"
    assert e["base"] == _g(env["main"], "rev-parse", "HEAD")
    assert _g(wt, "symbolic-ref", "HEAD") == f"refs/heads/run/{RUN}"
    assert rw.validate(RUN, e, env["main"]) == wt


def test_create_excludes_other_sessions_uncommitted_edits(env):
    (env["main"] / "a.py").write_text("a = 'someone else'\n")
    rw.create(RUN, "swarmai", env["main"])
    assert (rw.wt_path(RUN, "swarmai") / "a.py").read_text() == "a = 1\n"


def test_create_refuses_detached_main(env):
    _g(env["main"], "checkout", "-q", "--detach")
    with pytest.raises(rw.WorktreeError) as ei:
        rw.create(RUN, "swarmai", env["main"])
    assert ei.value.code == "main_checkout_busy"


@pytest.mark.parametrize("field,value", [
    ("git_common_dir", "/elsewhere/.git"),
    ("integration_branch", "refs/heads/other"),
    ("repo_name", "../x"),
])
def test_validate_refuses_tampered_record(env, field, value):
    e = rw.create(RUN, "swarmai", env["main"])
    e[field] = value
    with pytest.raises(rw.WorktreeError) as ei:
        rw.validate(RUN, e, env["main"])
    assert ei.value.code == "worktree_invalid"


def test_validate_refuses_unregistered_dir(env):
    e = rw.create(RUN, "swarmai", env["main"])
    _g(env["main"], "worktree", "remove", "--force", str(rw.wt_path(RUN, "swarmai")))
    rw.wt_path(RUN, "swarmai").mkdir(parents=True)
    with pytest.raises(rw.WorktreeError):
        rw.validate(RUN, e, env["main"])


# ── change set ────────────────────────────────────────────────────────────────
def test_change_tree_tracks_edits_and_explicit_adds_only(env):
    e = rw.create(RUN, "swarmai", env["main"])
    wt = rw.wt_path(RUN, "swarmai")
    (wt / "a.py").write_text("a = 2\n")
    (wt / "c.py").unlink()
    (wt / "probe.py").write_text("print('probe')\n")
    (wt / "new.py").write_text("new = 1\n")
    _g(wt, "add", "new.py")
    t = rw.change_tree(wt, RUN)
    assert rw.changed_paths(wt, e["base"], t) == ["a.py", "c.py", "new.py"]
    assert rw.untracked_new_files(wt, RUN) == ["probe.py"]
    os.makedirs(wt / ".aidlc" / "deliverables" / RUN)
    (wt / ".aidlc" / "deliverables" / RUN / "REPORT.md").write_text("b")
    assert rw.untracked_new_files(wt, RUN) == ["probe.py"]
    assert rw.change_tree(wt, RUN) == t
    # deleting the probe leaves T unchanged
    (wt / "probe.py").unlink()
    assert rw.change_tree(wt, RUN) == t


# ── sync ────────────────────────────────────────────────────────────────────────
def test_sync_noop_when_branch_unmoved(env):
    e = rw.create(RUN, "swarmai", env["main"])
    assert rw.sync(RUN, e, env["main"])["status"] == "noop"


def test_sync_rebases_onto_moved_branch_keeping_change_uncommitted(env):
    e = rw.create(RUN, "swarmai", env["main"])
    wt = rw.wt_path(RUN, "swarmai")
    (wt / "a.py").write_text("a = 2\n")
    (wt / "probe.txt").write_text("x")
    c = _commit_main(env["main"], "b.py", "b = 2\n")
    res = rw.sync(RUN, e, env["main"])
    assert res["status"] == "rebased" and e["base"] == c
    assert _g(wt, "rev-parse", "HEAD") == c
    assert (wt / "b.py").read_text() == "b = 2\n" and (wt / "a.py").read_text() == "a = 2\n"
    assert rw.changed_paths(wt, c, rw.change_tree(wt, RUN)) == ["a.py"]
    assert (wt / "probe.txt").exists() and rw.untracked_new_files(wt, RUN) == ["probe.txt"]
    assert res["patch_changed"] is False


def test_sync_conflict_until_unmerged_list_is_empty(env):
    e = rw.create(RUN, "swarmai", env["main"])
    wt = rw.wt_path(RUN, "swarmai")
    (wt / "a.py").write_text("a = 'run'\n")
    c = _commit_main(env["main"], "a.py", "a = 'main'\n")
    with pytest.raises(rw.WorktreeError) as ei:
        rw.sync(RUN, e, env["main"])
    assert ei.value.code == "conflict" and ei.value.data["unmerged"] == ["a.py"]
    with pytest.raises(rw.WorktreeError):      # still unresolved
        rw.sync(RUN, e, env["main"])
    (wt / "a.py").write_text("a = 'both'\n")
    _g(wt, "add", "a.py")
    res = rw.sync(RUN, e, env["main"])
    assert res["status"] == "rebased" and e["base"] == c
    assert _g(wt, "rev-parse", "HEAD") == c and res["patch_changed"] is True
    assert rw.changed_paths(wt, c, rw.change_tree(wt, RUN)) == ["a.py"]


def _no_identity(main, monkeypatch):
    """git has no committer identity for the rebase (as on a machine where none is set):
    the repository's own config names an empty one, which outranks a global or system
    identity, and no GIT_COMMITTER_* / GIT_AUTHOR_* variable supplies one."""
    for k in ("GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "GIT_AUTHOR_NAME",
              "GIT_AUTHOR_EMAIL", "EMAIL"):
        monkeypatch.delenv(k, raising=False)
    _g(main, "config", "user.name", "")
    _g(main, "config", "user.email", "")


def _identity(main):
    _g(main, "config", "user.name", "T")
    _g(main, "config", "user.email", "t@example.com")


def test_sync_rebase_stopped_without_a_conflict_reports_gits_reason(env, monkeypatch):
    """The rebase stops with nothing unmerged (no committer identity): git's reason, never a
    conflict, and the worktree back at its base with the change intact; once the cause is
    fixed the next sync rebases."""
    e = rw.create(RUN, "swarmai", env["main"])
    wt = rw.wt_path(RUN, "swarmai")
    (wt / "a.py").write_text("a = 2\n")
    c = _commit_main(env["main"], "b.py", "b = 2\n")
    base = e["base"]
    _no_identity(env["main"], monkeypatch)
    with pytest.raises(rw.WorktreeError) as ei:
        rw.sync(RUN, e, env["main"])
    assert ei.value.code == "rebase_stopped", ei.value.as_dict()
    assert "without a conflict" in ei.value.message and "ident" in ei.value.message, ei.value.message
    assert "conflicts" not in ei.value.message and not ei.value.data.get("unmerged")
    assert rw._rebase_onto(wt) is None, "nothing to resolve: no rebase left in progress"
    assert e["base"] == base and _g(wt, "rev-parse", "HEAD") == base
    assert rw.changed_paths(wt, base, rw.change_tree(wt, RUN)) == ["a.py"]
    assert (wt / "a.py").read_text() == "a = 2\n"
    _identity(env["main"])
    res = rw.sync(RUN, e, env["main"])
    assert res["status"] == "rebased" and e["base"] == c and res["patch_changed"] is False


def test_sync_rebase_stopped_whose_abort_fails_says_it_stays_in_progress(env, monkeypatch):
    """The abort of a rebase that stopped without a conflict fails too: the message says the
    rebase stays in progress, and nothing is reset under it."""
    e = rw.create(RUN, "swarmai", env["main"])
    wt = rw.wt_path(RUN, "swarmai")
    (wt / "a.py").write_text("a = 2\n")
    _commit_main(env["main"], "b.py", "b = 2\n")
    _no_identity(env["main"], monkeypatch)
    real_git = rw.git
    rebased = []

    def git(cwd, *args, **kw):
        if args[:2] == ("rebase", "--abort"):
            return subprocess.CompletedProcess(["git", *args], 128, "", "fatal: could not abort (test)")
        if args[:1] == ("reset",) and rebased:
            raise AssertionError("reset under a rebase still in progress")
        if args[:2] == ("rebase", "-q"):
            rebased.append(args)
        return real_git(cwd, *args, **kw)
    monkeypatch.setattr(rw, "git", git)
    with pytest.raises(rw.WorktreeError) as ei:
        rw.sync(RUN, e, env["main"])
    assert ei.value.code == "rebase_stopped", ei.value.as_dict()
    assert "without a conflict" in ei.value.message and "could not be aborted" in ei.value.message
    assert "could not abort (test)" in ei.value.message and rw._rebase_onto(wt)


def test_sync_continue_stopped_without_a_conflict_keeps_the_rebase(env, monkeypatch):
    """A resolved conflict whose rebase --continue git stops for another reason: git's
    reason, the rebase and its resolution kept, and the next sync finishes it."""
    e = rw.create(RUN, "swarmai", env["main"])
    wt = rw.wt_path(RUN, "swarmai")
    (wt / "a.py").write_text("a = 'run'\n")
    c = _commit_main(env["main"], "a.py", "a = 'main'\n")
    with pytest.raises(rw.WorktreeError) as ei:
        rw.sync(RUN, e, env["main"])
    assert ei.value.code == "conflict" and ei.value.data["unmerged"] == ["a.py"]
    (wt / "a.py").write_text("a = 'both'\n")
    _g(wt, "add", "a.py")
    _no_identity(env["main"], monkeypatch)
    with pytest.raises(rw.WorktreeError) as ei:
        rw.sync(RUN, e, env["main"])
    assert ei.value.code == "rebase_stopped", ei.value.as_dict()
    assert "without a conflict" in ei.value.message and "ident" in ei.value.message
    assert rw._rebase_onto(wt), "the rebase and its resolution stay in progress"
    assert (wt / "a.py").read_text() == "a = 'both'\n"
    _identity(env["main"])
    res = rw.sync(RUN, e, env["main"])
    assert res["status"] == "rebased" and e["base"] == c and res["patch_changed"] is True
    assert (wt / "a.py").read_text() == "a = 'both'\n"
    assert rw.changed_paths(wt, c, rw.change_tree(wt, RUN)) == ["a.py"]


def test_sync_untracked_collision_restores_invariant(env):
    e = rw.create(RUN, "swarmai", env["main"])
    wt = rw.wt_path(RUN, "swarmai")
    (wt / "a.py").write_text("a = 2\n")
    (wt / "n.py").write_text("mine\n")
    _commit_main(env["main"], "n.py", "theirs\n")
    with pytest.raises(rw.WorktreeError) as ei:
        rw.sync(RUN, e, env["main"])
    assert ei.value.code == "untracked_collision"
    assert _g(wt, "rev-parse", "HEAD") == e["base"]
    assert rw.changed_paths(wt, e["base"], rw.change_tree(wt, RUN)) == ["a.py"]


# ── landing ─────────────────────────────────────────────────────────────────────
def _ready(env, edit=("a.py", "a = 2\n")):
    e = rw.create(RUN, "swarmai", env["main"])
    wt = rw.wt_path(RUN, "swarmai")
    (wt / edit[0]).write_text(edit[1])
    return e, wt, rw.change_tree(wt, RUN)


def _write_b(wt):
    d = wt / ".aidlc" / "deliverables" / RUN
    d.mkdir(parents=True, exist_ok=True)
    (d / "REPORT.md").write_text("# report\n")
    return [f".aidlc/deliverables/{RUN}/REPORT.md"]


def test_land_ff_keeps_non_overlapping_main_edits(env):
    main = env["main"]
    (main / "b.py").write_text("b = 'staged by someone'\n")
    _g(main, "add", "b.py")
    (main / "c.py").write_text("c = 'unstaged by someone'\n")
    e, wt, t = _ready(env)
    res = rw.land(RUN, e, main, "msg\n\nCo-Authored-By: Swarm <swarm@swarmai.dev>", t, write_b=_write_b)
    assert _g(main, "rev-parse", "HEAD") == res["sha"] and e["state"] == "integrated"
    assert (main / "a.py").read_text() == "a = 2\n"
    assert (main / "c.py").read_text() == "c = 'unstaged by someone'\n"
    assert "b.py" in _g(main, "diff", "--cached", "--name-only")
    assert sorted(res["files"]) == sorted(["a.py", f".aidlc/deliverables/{RUN}/REPORT.md"])
    assert _g(main, "show", "--name-only", "--format=", "HEAD").split() == sorted(res["files"])


def test_land_blocked_by_overlapping_uncommitted_edit(env):
    e, wt, t = _ready(env)
    (env["main"] / "a.py").write_text("a = 'someone'\n")
    before = _g(env["main"], "rev-parse", "HEAD")
    with pytest.raises(rw.WorktreeError) as ei:
        rw.land(RUN, e, env["main"], "m", t)
    assert ei.value.code == "blocked_by_uncommitted"
    assert _g(env["main"], "rev-parse", "HEAD") == before
    assert (env["main"] / "a.py").read_text() == "a = 'someone'\n"
    assert _g(wt, "rev-parse", "HEAD") == e["base"] and e["state"] == "active"


@pytest.mark.parametrize("case,code", [
    ("moved", "needs_resync"), ("edited", "changed_since_review"),
    ("untracked", "untracked_new_files"),
])
def test_land_preconditions(env, case, code):
    e, wt, t = _ready(env)
    if case == "moved":
        _commit_main(env["main"], "b.py", "b = 9\n")
    elif case == "edited":
        (wt / "a.py").write_text("a = 3\n")
    else:
        (wt / "foo_helper.py").write_text("x = 1\n")
    with pytest.raises(rw.WorktreeError) as ei:
        rw.land(RUN, e, env["main"], "m", t)
    assert ei.value.code == code
    assert _g(wt, "rev-parse", "HEAD") == e["base"]


def test_land_commit_timeout_returns_worktree_to_base(env, monkeypatch):
    hook = env["hooks"] / "pre-commit"
    hook.write_text("#!/bin/sh\nsleep 5\n")
    hook.chmod(0o755)
    monkeypatch.setattr(rw, "COMMIT_TIMEOUT_S", 1.0)
    e, wt, t = _ready(env)
    before = _g(env["main"], "rev-parse", "HEAD")
    with pytest.raises(rw.WorktreeError) as ei:
        rw.land(RUN, e, env["main"], "m", t)
    assert ei.value.code == "commit_slow"
    assert _g(wt, "rev-parse", "HEAD") == e["base"]
    assert _g(env["main"], "rev-parse", "HEAD") == before


def test_land_rejects_gitlink_and_outside_symlink(env):
    e = rw.create(RUN, "swarmai", env["main"])
    wt = rw.wt_path(RUN, "swarmai")
    os.symlink("/etc/passwd", wt / "evil")
    _g(wt, "add", "evil")
    with pytest.raises(rw.WorktreeError) as ei:
        rw.land(RUN, e, env["main"], "m", rw.change_tree(wt, RUN))
    assert ei.value.code == "path_rejected"


# ── release / ledger / sweep ──────────────────────────────────────────────────
def test_release_integrated_removes_worktree_and_branch(env):
    e, wt, t = _ready(env)
    rw.land(RUN, e, env["main"], "m", t)
    state = {"worktrees": [e]}
    res = rw.release(RUN, state, {"swarmai": env["main"]}, "completed")
    assert res[0]["ok"] and e["state"] == "released" and not wt.exists()
    assert _g(env["main"], "branch", "--list", f"run/{RUN}") == ""
    assert str(wt) not in _g(env["main"], "worktree", "list")


def test_release_unintegrated_snapshots_verified_ledger(env):
    e = rw.create(RUN, "swarmai", env["main"])
    wt = rw.wt_path(RUN, "swarmai")
    (wt / "a.py").write_text("a = 'wip'\n")
    (wt / "untracked.bin").write_bytes(b"\x00\x01")
    state = {"worktrees": [e]}
    res = rw.release(RUN, state, {"swarmai": env["main"]}, "cancelled")
    assert res[0]["ok"] and not wt.exists()
    assert _g(env["main"], "branch", "--list", f"run/{RUN}") == f"run/{RUN}"
    assert state["worktrees"][0]["branch"] == f"run/{RUN}"
    ledger = Path(res[0]["ledger"])
    meta = json.loads((ledger / "meta.json").read_text())
    restore = env["tmp"] / "restore"
    _g(env["main"], "worktree", "add", "-q", "--detach", str(restore), meta["base"])
    _g(restore, "fetch", "-q", str(ledger / "worktree.bundle"),
       f"refs/swarm-ledger/{RUN}/swarmai:refs/restored")
    _g(restore, "read-tree", "-u", "--reset", "refs/restored")
    assert (restore / "a.py").read_text() == "a = 'wip'\n"
    assert (restore / "untracked.bin").read_bytes() == b"\x00\x01"


def test_release_keeps_worktree_when_snapshot_fails(env, monkeypatch):
    e = rw.create(RUN, "swarmai", env["main"])
    wt = rw.wt_path(RUN, "swarmai")
    (wt / "a.py").write_text("a = 'wip'\n")

    def boom(*a, **k):
        raise rw.WorktreeError("snapshot_failed", "simulated")
    monkeypatch.setattr(rw, "_verify_bundle", boom)
    res = rw.release(RUN, {"worktrees": [e]}, {"swarmai": env["main"]}, "cancelled")
    assert not res[0]["ok"] and wt.exists() and e["state"] == "active"


def test_release_mid_rebase_keeps_conflict_work(env):
    e = rw.create(RUN, "swarmai", env["main"])
    wt = rw.wt_path(RUN, "swarmai")
    (wt / "a.py").write_text("a = 'run'\n")
    _commit_main(env["main"], "a.py", "a = 'main'\n")
    with pytest.raises(rw.WorktreeError):
        rw.sync(RUN, e, env["main"])
    (wt / "a.py").write_text("a = 'half resolved'\n")
    res = rw.release(RUN, {"worktrees": [e]}, {"swarmai": env["main"]}, "abandoned")
    assert res[0]["ok"]
    diff = (Path(res[0]["ledger"]) / "changes.diff").read_text()
    assert "half resolved" in diff


def test_ledger_snapshots_never_expire_without_authorized_discard(env):
    ledger = rw.ledger_root() / RUN / "swarmai"
    ledger.mkdir(parents=True)
    marker = ledger / "meta.json"; marker.write_text("{}")
    report = {"ledgers_purged": 0}
    rw._purge_ledgers(10**12, report)
    assert marker.is_file() and report["ledgers_purged"] == 0
def test_sweep_quarantines_unregistered_and_releases_terminal(env):
    ws = env["tmp"] / "ws"
    rd = ws / "Projects" / "P" / ".artifacts" / "runs" / RUN
    rd.mkdir(parents=True)
    e = rw.create(RUN, "swarmai", env["main"], workspace=ws)
    (rw.wt_path(RUN, "swarmai") / "a.py").write_text("a = 'wip'\n")
    (rd / "run.json").write_text(json.dumps({"id": RUN, "status": "cancelled",
                                             "worktree_mode": "isolated", "worktrees": [e]}))
    stray = rw.wt_root() / "run_stray1" / "swarmai"
    stray.mkdir(parents=True)
    rw.stamp_workspace("run_stray1", ws)
    rep = rw.sweep(ws, owner_active=lambda sid: False)
    assert len(rep["quarantined"]) == 1 and "swarmai-" in rep["quarantined"][0]
    assert not stray.exists() and not rw.wt_path(RUN, "swarmai").exists()
    data = json.loads((rd / "run.json").read_text())
    assert data["worktrees"][0]["state"] == "released" and data["worktrees"][0]["ledger"]


def _legacy_run(env, entry_main_path):
    """A finished run whose worktree row predates git_common_dir (the shape older
    run.json files carry: repo_name, main, path, state only)."""
    ws = env["tmp"] / "ws"
    rd = ws / "Projects" / "P" / ".artifacts" / "runs" / RUN
    rd.mkdir(parents=True)
    e = rw.create(RUN, "swarmai", env["main"], workspace=ws)
    (rw.wt_path(RUN, "swarmai") / "a.py").write_text("a = 'wip'\n")
    legacy = {"repo_name": "swarmai", "main": str(entry_main_path),
              "path": e["path"] if "path" in e else str(rw.wt_path(RUN, "swarmai")),
              "state": "active"}
    (rd / "run.json").write_text(json.dumps({"id": RUN, "status": "completed",
                                             "worktree_mode": "isolated",
                                             "worktrees": [legacy]}))
    return ws, rd


def test_sweep_releases_a_legacy_row_without_git_common_dir(env):
    """An old row without git_common_dir was never released: the sweep reported
    "main checkout unknown" every hour and kept the worktree forever."""
    ws, rd = _legacy_run(env, env["main"])
    rep = rw.sweep(ws, owner_active=lambda sid: False)
    row = rep["released"][0]["results"][0]
    assert row["ok"] and row.get("ledger"), row
    assert not rw.wt_path(RUN, "swarmai").exists()
    data = json.loads((rd / "run.json").read_text())
    assert data["worktrees"][0]["state"] == "released"
    # the release records the main's common dir, so the next sweep finds the run's
    # branch (_sweep_branches names mains only from git_common_dir)
    assert data["worktrees"][0]["git_common_dir"] == os.path.realpath(str(env["main"] / ".git"))
    branch = f"refs/heads/{rw.branch_name(RUN)}"
    assert subprocess.run(["git", "-C", str(env["main"]), "show-ref", "--verify", "-q", branch]).returncode == 0
    rep2 = rw.sweep(ws, owner_active=lambda sid: False)
    assert any(RUN in b for b in rep2["branches"]), rep2
    assert subprocess.run(["git", "-C", str(env["main"]), "show-ref", "--verify", "-q", branch]).returncode != 0



def test_sweep_deletes_a_run_branch_that_only_holds_upstream_commits(env):
    """A run started from the upstream tip of a checkout that was only behind
    (core/upstream_start) and was abandoned before it committed: its branch is in the
    upstream but not in the local branch, and the sweep kept it, as "unmerged", forever."""
    main = env["main"]
    base = _g(main, "rev-parse", "HEAD")
    up = _commit_main(main, "a.py", "a = 2\n", msg="upstream moves")
    _g(main, "update-ref", "refs/remotes/origin/main", up)
    _g(main, "reset", "-q", "--hard", base)            # the checkout is only behind
    for k, v in (("remote.origin.url", str(env["tmp"] / "nowhere.git")),
                 ("branch.main.remote", "origin"), ("branch.main.merge", "refs/heads/main")):
        _g(main, "config", k, v)
    _g(main, "branch", rw.branch_name(RUN), up)
    ws = env["tmp"] / "ws"
    rd = ws / "Projects" / "P" / ".artifacts" / "runs" / RUN
    rd.mkdir(parents=True)
    (rd / "run.json").write_text(json.dumps({"id": RUN, "status": "abandoned", "worktrees": [
        {"repo_name": "swarmai", "state": "released",
         "git_common_dir": os.path.realpath(str(main / ".git"))}]}))
    rep = rw.sweep(ws, owner_active=lambda sid: False)
    assert rep["errors"] == [], rep
    branch = f"refs/heads/{rw.branch_name(RUN)}"
    assert subprocess.run(["git", "-C", str(main), "show-ref", "--verify", "-q", branch]).returncode != 0, rep
    assert _g(main, "rev-parse", "HEAD") == base         # the person's checkout is untouched

def test_two_sweeps_at_once_do_not_fail_each_others_branch_bundle(env, monkeypatch):
    """Bugfix: on every daemon start the start-up sweep and the scheduled worktree-sweep
    job ran together; both ran ``git bundle create`` of the same unmerged run/* branch
    to the same ledger file, the second hit git's ``branch.bundle.lock`` ("File
    exists"), reported "bundle failed — branch kept" and failed the job (run_d3d5f345,
    2026-11-30). One sweep runs at a time; the other reports skipped, no error."""
    import threading
    ws = env["tmp"] / "ws"
    rd = ws / "Projects" / "P" / ".artifacts" / "runs" / RUN
    rd.mkdir(parents=True)
    rw.create(RUN, "swarmai", env["main"], workspace=ws)
    wt = rw.wt_path(RUN, "swarmai")
    (wt / "a.py").write_text("a = 'unmerged'\n")
    _g(wt, "commit", "-q", "-am", "pre-sync snapshot")
    _g(env["main"], "worktree", "remove", "--force", str(wt))
    (rd / "run.json").write_text(json.dumps({"id": RUN, "status": "completed", "worktrees": [
        {"repo_name": "swarmai", "state": "released",
         "git_common_dir": os.path.realpath(str(env["main"] / ".git"))}]}))
    real_git, holding, done = rw.git, threading.Event(), threading.Event()

    def slow_first_bundle(cwd, *args, **kw):
        if args[:2] == ("bundle", "create") and not holding.is_set():
            lock = Path(args[2] + ".lock")      # what git holds while it writes
            lock.write_text("")
            holding.set()
            done.wait(30)
            lock.unlink()
        return real_git(cwd, *args, **kw)
    monkeypatch.setattr(rw, "git", slow_first_bundle)
    first: dict = {}
    t = threading.Thread(target=lambda: first.update(
        rw.sweep(ws, owner_active=lambda sid: False)))
    t.start()
    try:
        assert holding.wait(30)
        second = rw.sweep(ws, owner_active=lambda sid: False)
    finally:
        done.set()
        t.join(30)
    assert second["errors"] == [] and second.get("skipped"), second
    assert first["errors"] == [], first
    assert any("bundle kept" in b for b in first["branches"]), first
    assert (rw.ledger_root() / RUN / "branch" / "branch.bundle").is_file()


@pytest.mark.parametrize("where, argv", [("wt", ("rev-parse", "--git-common-dir")),
                                         ("main", ("worktree", "list"))])
def test_sweep_keeps_with_reason_when_git_cannot_answer(env, monkeypatch, where, argv):
    """Bugfix: on a daemon start macOS asks whether the new python-backend build may
    read ~/Desktop (TCC, kTCCServiceSystemPolicyDesktopFolder); until the person
    answers, every git call into a checkout there waits and times out. The sweep then
    could not tell whether a run worktree is registered (run_3fe60e51, run_82c0dafd,
    2026-11-30 16:11 and 19:19), kept it -- right -- but filed that under errors and
    failed the job. Not knowing is a keep, with the reason, never a failure, and never
    a release or quarantine."""
    ws = env["tmp"] / "ws"
    (ws / "Projects").mkdir(parents=True)
    rw.create(RUN, "swarmai", env["main"], workspace=ws)
    wt = rw.wt_path(RUN, "swarmai")
    target = str(wt if where == "wt" else env["main"])
    monkeypatch.setattr(rw, "_REV_MEMO", {})
    real_git = rw.git

    def blocked(cwd, *args, **kw):
        if str(cwd) == target and args[:2] == argv:
            raise rw.WorktreeError("git_timeout", f"git {args[0]} timed out after 60s")
        return real_git(cwd, *args, **kw)
    monkeypatch.setattr(rw, "git", blocked)
    rep = rw.sweep(ws, owner_active=lambda sid: False, release_orphans=True)
    assert rep["errors"] == [], rep
    assert any(k.startswith(f"{RUN}/swarmai: git could not tell") and "timed out" in k
               for k in rep["kept"]), rep
    assert wt.is_dir() and not rep["released"] and not rep["quarantined"]


def test_sweep_keeps_a_legacy_row_whose_main_is_another_repo(env):
    other = _init_repo(env["tmp"] / "else" / "x", env["hooks"])
    ws, rd = _legacy_run(env, other)
    rep = rw.sweep(ws, owner_active=lambda sid: False)
    assert rw.wt_path(RUN, "swarmai").is_dir()
    assert all(not r["ok"] for x in rep["released"] for r in x["results"])
    assert json.loads((rd / "run.json").read_text())["worktrees"][0]["state"] == "active"


def test_sweep_never_touches_another_workspaces_worktrees(env):
    """A test / second install sweeping its own workspace must not see this install's
    live worktrees as "run record missing" (review HIGH-1)."""
    real_ws = env["tmp"] / "real"
    rw.create(RUN, "swarmai", env["main"], workspace=real_ws)
    other = env["tmp"] / "scratch"
    (other / "Projects").mkdir(parents=True)
    rep = rw.sweep(other, owner_active=lambda sid: False, release_orphans=True)
    assert rw.wt_path(RUN, "swarmai").is_dir() and not rep["released"] and not rep["quarantined"]


def test_release_refuses_symlinked_run_dir(env):
    """A planted symlink must never turn a release into deleting the main checkout
    (review HIGH-2)."""
    e = rw.create(RUN, "swarmai", env["main"])
    wt = rw.wt_path(RUN, "swarmai")
    _g(env["main"], "worktree", "remove", "--force", str(wt))
    import shutil as _sh
    _sh.rmtree(wt.parent)
    os.symlink(env["main"].parent, wt.parent)
    res = rw.release(RUN, {"worktrees": [e]}, {"swarmai": env["main"]}, "failed")
    assert not res[0]["ok"] and (env["main"] / ".git").exists() and (env["main"] / "a.py").exists()


def test_sync_recovers_from_aborted_rebase(env):
    e = rw.create(RUN, "swarmai", env["main"])
    wt = rw.wt_path(RUN, "swarmai")
    (wt / "a.py").write_text("a = 'run'\n")
    _commit_main(env["main"], "a.py", "a = 'main'\n")
    with pytest.raises(rw.WorktreeError):
        rw.sync(RUN, e, env["main"])
    _g(wt, "rebase", "--abort")             # the model gives up on the conflict
    assert _g(wt, "rev-parse", "HEAD") == e["pre_sync_tip"]
    with pytest.raises(rw.WorktreeError) as ei:  # re-entry: invariant restored, conflict again
        rw.sync(RUN, e, env["main"])
    assert ei.value.code == "conflict"




def test_sweep_leaves_run_of_active_owner(env):
    ws = env["tmp"] / "ws"
    rd = ws / "Projects" / "P" / ".artifacts" / "runs" / RUN
    rd.mkdir(parents=True)
    e = rw.create(RUN, "swarmai", env["main"], workspace=ws)
    (rd / "run.json").write_text(json.dumps({"id": RUN, "status": "cancelled", "session_id": "s1",
                                             "worktree_mode": "isolated", "worktrees": [e]}))
    rep = rw.sweep(ws, owner_active=lambda sid: sid == "s1")
    assert rw.wt_path(RUN, "swarmai").exists() and rep["kept"]


# ── marks ─────────────────────────────────────────────────────────────────────
def test_mark_and_diff_since(env):
    e = rw.create(RUN, "swarmai", env["main"])
    wt = rw.wt_path(RUN, "swarmai")
    (wt / "a.py").write_text("a = 2\n")
    rw.mark(RUN, e, env["main"], "cycle1")
    (wt / "b.py").write_text("b = 2\n")
    d = rw.diff_since(RUN, e, env["main"], "cycle1")
    assert "b.py" in d and "a.py" not in d
    assert "a.py" in rw.diff_since(RUN, e, env["main"], None)


# ── run lock ──────────────────────────────────────────────────────────────────
def test_run_lock_reentrant_and_excludes_other_process(tmp_path):
    with run_lock.run_lock(tmp_path):
        with run_lock.run_lock(tmp_path):      # re-entrant: no self-deadlock
            assert run_lock.is_held(tmp_path)
        code = ("import sys; sys.path.insert(0, %r); from core import run_lock as r;\n"
                "try:\n  r.acquire_for_process(%r, timeout=0.3); print('got')\n"
                "except r.RunLockTimeout: print('busy')\n") % (str(Path(__file__).parents[1]),
                                                              str(tmp_path))
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
        assert out.stdout.strip() == "busy", out.stderr
    assert not run_lock.is_held(tmp_path)


def test_update_run_is_atomic_read_modify_write(tmp_path):
    f = tmp_path / "run.json"
    f.write_text(json.dumps({"status": "active"}))
    run_lock.update_run(f, lambda d: d.update(status="cancelled"))
    assert json.loads(f.read_text())["status"] == "cancelled"
    assert [p.name for p in tmp_path.iterdir() if p.name.endswith(".tmp")] == []


# ── per-repo isolation: keys, pinned main, dependency links, isolatable repos ──
def _init_repo(path, hooks):
    path.mkdir(parents=True)
    _g(path, "init", "-q", "-b", "main")
    for k, v in (("user.name", "T"), ("user.email", "t@example.com"), ("core.hooksPath", str(hooks))):
        _g(path, "config", k, v)
    (path / "f.py").write_text("f = 1\n")
    _g(path, "add", "-A")
    _g(path, "commit", "-q", "-m", "init")
    return path


def test_repo_key_is_basename_until_it_collides(env):
    other = _init_repo(env["tmp"] / "else" / "swarmai", env["hooks"])
    assert rw.repo_key(env["main"], []) == "swarmai"
    taken = [{"repo_name": "swarmai", "main": str(env["main"])}]
    assert rw.repo_key(env["main"], taken) == "swarmai"          # same repo: same key
    k = rw.repo_key(other, taken)
    assert k != "swarmai" and k.startswith("swarmai-") and rw.REPO_NAME_RE.fullmatch(k)
    long = _init_repo(env["tmp"] / ("n" * 70), env["hooks"])
    assert rw.REPO_NAME_RE.fullmatch(rw.repo_key(long, []))


def test_create_pins_main_and_links_dependency_dirs(env):
    (env["main"] / "desktop").mkdir()
    (env["main"] / "desktop" / "app.ts").write_text("x\n")
    (env["main"] / ".swarmai").mkdir()
    (env["main"] / ".swarmai" / "pipeline.toml").write_text('[worktree]\nlink = ["desktop/node_modules"]\n')
    _g(env["main"], "add", "-A")
    _g(env["main"], "commit", "-q", "-m", "desktop")
    (env["main"] / "desktop" / "node_modules" / "pkg").mkdir(parents=True)
    (env["main"] / "node_modules" / "pkg").mkdir(parents=True)
    (env["main"] / ".venv" / "bin").mkdir(parents=True)
    e = rw.create(RUN, "swarmai", env["main"])
    wt = rw.wt_path(RUN, "swarmai")
    assert e["main"] == str(env["main"])
    assert e["dep_links"] == ["desktop/node_modules"]
    nm = wt / "desktop" / "node_modules"
    assert nm.is_dir() and not nm.is_symlink()                    # a real dir of entry links
    assert os.path.realpath(nm / "pkg") == os.path.realpath(env["main"] / "desktop" / "node_modules" / "pkg")
    assert not os.path.lexists(wt / "node_modules")     # never shared: installs would hit main
    assert not os.path.lexists(wt / ".venv")
    assert rw.untracked_new_files(wt, RUN) == []
    _g(wt, "add", "-A")                                           # excluded from git too
    assert "node_modules" not in _g(wt, "diff", "--cached", "--name-only")


def test_entry_main_cross_checks_git_and_the_pinned_path(env):
    e = rw.create(RUN, "swarmai", env["main"])
    assert rw.entry_main(RUN, e) == env["main"]
    legacy = {k: v for k, v in e.items() if k != "main"}
    assert rw.entry_main(RUN, legacy) == env["main"]              # legacy entry: from git
    other = _init_repo(env["tmp"] / "else" / "x", env["hooks"])
    with pytest.raises(rw.WorktreeError) as ex:
        rw.entry_main(RUN, dict(e, main=str(other)))
    assert ex.value.code == "worktree_invalid"
    with pytest.raises(rw.WorktreeError):
        rw.entry_main(RUN, dict(e, git_common_dir=str(other / ".git")))


def test_entry_main_of_a_released_entry_needs_matching_common_dir(env):
    e = rw.create(RUN, "swarmai", env["main"])
    rw._remove(RUN, e, env["main"], merged=True)
    assert rw.entry_main(RUN, e) == env["main"]
    other = _init_repo(env["tmp"] / "else" / "y", env["hooks"])
    with pytest.raises(rw.WorktreeError):
        rw.entry_main(RUN, dict(e, main=str(other)))


def test_repo_for_write_finds_isolatable_repos_only(env):
    ws = env["tmp"] / "SwarmWS"
    ws.mkdir()
    _g(ws, "init", "-q", "-b", "main")
    assert rw.repo_for_write(env["main"] / "a.py", ws) == env["main"]
    assert rw.repo_for_write(env["main"] / "new" / "deep.py", ws) == env["main"]
    assert rw.repo_for_write(ws / "Projects" / "x.md", ws) is None                 # SwarmWS
    plain = env["tmp"] / "plain"
    plain.mkdir()
    assert rw.repo_for_write(plain / "f", ws) is None                              # not git
    sub = _init_repo(env["tmp"] / "sub", env["hooks"])
    (sub / ".gitmodules").write_text("")
    assert rw.repo_for_write(sub / "f.py", ws) is None                             # submodules
    det = _init_repo(env["tmp"] / "det", env["hooks"])
    _g(det, "checkout", "-q", "--detach")
    assert rw.repo_for_write(det / "f.py", ws) is None                             # detached
    reb = _init_repo(env["tmp"] / "reb", env["hooks"])
    (reb / ".git" / "rebase-merge").mkdir()
    assert rw.repo_for_write(reb / "f.py", ws) is None                             # mid rebase
    e = rw.create(RUN, "swarmai", env["main"])
    assert rw.repo_for_write(rw.wt_path(RUN, "swarmai") / "a.py", ws) is None      # a worktree
    assert e["state"] == "active"


def _declare(repo, toml, commit=True):
    (repo / ".swarmai").mkdir(exist_ok=True)
    (repo / ".swarmai" / "pipeline.toml").write_text(toml)
    if commit:
        _g(repo, "add", "-A")
        _g(repo, "commit", "-q", "-m", "declare")


def test_a_repo_declaring_isolate_false_is_edited_in_place_and_the_default_isolates(env):
    """[worktree] isolate = false in the repo's committed pipeline.toml is the one way a
    repo opts out of a run worktree; a repo that declares nothing (or true, or a bad
    value, or only an uncommitted edit) is isolated as before."""
    inplace = _init_repo(env["tmp"] / "inplace", env["hooks"])
    _declare(inplace, "[worktree]\nisolate = false\n")
    assert rw.repo_for_write(inplace / "f.py", None) is None
    assert rw.repo_for_write(inplace / "new" / "deep.py", None) is None
    plain = _init_repo(env["tmp"] / "plain", env["hooks"])
    assert rw.repo_for_write(plain / "f.py", None) == plain
    declared_true = _init_repo(env["tmp"] / "yes", env["hooks"])
    _declare(declared_true, "[worktree]\nisolate = true\n")
    assert rw.repo_for_write(declared_true / "f.py", None) == declared_true
    bad = _init_repo(env["tmp"] / "bad", env["hooks"])
    _declare(bad, '[worktree]\nisolate = "no"\n')
    assert rw.repo_for_write(bad / "f.py", None) == bad
    uncommitted = _init_repo(env["tmp"] / "wip", env["hooks"])
    _declare(uncommitted, "[worktree]\nisolate = false\n", commit=False)
    assert rw.repo_for_write(uncommitted / "f.py", None) == uncommitted


def test_isolate_read_that_git_cannot_answer_in_time_isolates(env, monkeypatch):
    """The declaration is read under the write gate's budget: a git that does not answer
    within _ISOLATE_READ_S leaves the repo isolated, never edited in place."""
    from core import repo_pipeline_config as rpc
    inplace = _init_repo(env["tmp"] / "inplace", env["hooks"])
    _declare(inplace, "[worktree]\nisolate = false\n")
    seen = []

    def slow(*a, **k):
        seen.append(k.get("timeout"))
        raise subprocess.TimeoutExpired(a[0], k.get("timeout"))

    monkeypatch.setattr(rpc.subprocess, "run", slow)
    assert rw.repo_for_write(inplace / "f.py", None) == inplace
    assert seen == [rw._ISOLATE_READ_S]


def test_isolate_is_read_once_per_commit_and_not_without_budget(env, monkeypatch):
    """The write gate calls repo_for_write per write target: the declaration is read
    once per commit (a new commit is read again), and with less budget left than
    _ISOLATE_MIN_READ_S no git is started and the repo counts as isolated."""
    from core import repo_pipeline_config as rpc
    inplace = _init_repo(env["tmp"] / "inplace", env["hooks"])
    _declare(inplace, "[worktree]\nisolate = false\n")
    reads = []
    real = rpc.committed_isolate
    monkeypatch.setattr(rpc, "committed_isolate",
                        lambda *a, **k: reads.append(a[1]) or real(*a, **k))
    for name in ("a.py", "b.py", "c/d.py"):
        assert rw.repo_for_write(inplace / name, None) is None
    assert len(reads) == 1
    _declare(inplace, "[worktree]\nisolate = true\n")
    assert rw.repo_for_write(inplace / "a.py", None) == inplace
    assert len(reads) == 2
    fresh = _init_repo(env["tmp"] / "fresh2", env["hooks"])
    _declare(fresh, "[worktree]\nisolate = false\n")
    assert rw.repo_for_write(fresh / "f.py", None, read_budget=0.05) == fresh
    assert len(reads) == 2                                    # no git started
    assert rw.repo_for_write(fresh / "f.py", None, read_budget=0.5) is None


@pytest.fixture
def markers(tmp_path, monkeypatch):
    """A temp app config (AppConfigManager) whose worktree_inplace_markers the test sets;
    the per-commit isolate cache is emptied so each test reads its own repos."""
    from core.app_config_manager import AppConfigManager
    mgr = AppConfigManager(config_path=tmp_path / "cfg" / "config.json")
    mgr.load()
    monkeypatch.setattr(AppConfigManager, "_instance", mgr)
    monkeypatch.setattr(rw, "_ISOLATE_SEEN", {})
    return lambda value: mgr.update({"worktree_inplace_markers": value})


def _layout(env, name, *, marker=True):
    """A made-up build-workspace layout: <ws>/units/<name> is the repo, and
    <ws>/ws.marker-example marks the workspace (absent when *marker* is False)."""
    ws = env["tmp"] / f"ws-{name}"
    (ws / "units").mkdir(parents=True)
    if marker:
        (ws / "ws.marker-example").write_text("")
    return _init_repo(ws / "units" / name, env["hooks"])


_MARK = {"parent": "units", "marker": "../../ws.marker-example"}


def test_configured_marker_present_edits_in_place_and_absent_isolates(env, markers):
    """A marker the person configured in the app config makes a repo matching it edited
    in place, with no commit to the repository; the same layout without the marker file,
    under another parent name, or with no markers configured is isolated."""
    pkg = _layout(env, "Pkg")
    assert rw.repo_for_write(pkg / "f.py", None) == pkg                     # nothing configured
    markers([_MARK])
    assert rw.repo_for_write(pkg / "f.py", None) is None                    # marker present
    assert rw.repo_for_write(pkg / "deep" / "g.py", None) is None
    bare = _layout(env, "Bare", marker=False)
    assert rw.repo_for_write(bare / "f.py", None) == bare                   # marker absent
    markers([{"parent": "elsewhere", "marker": "../../ws.marker-example"}])
    assert rw.repo_for_write(pkg / "f.py", None) == pkg                     # parent differs
    markers([{"marker": "../../ws.marker-example"}])
    assert rw.repo_for_write(pkg / "f.py", None) is None                    # no parent named
    markers([{"marker": "/abs/ws.marker-example"}, {"marker": "../../../../../../x"}])
    assert rw.repo_for_write(pkg / "f.py", None) == pkg                     # invalid: ignored


def test_committed_isolate_true_beats_a_configured_marker(env, markers):
    """A committed [worktree] isolate = true wins over a matching marker."""
    markers([_MARK])
    pkg = _layout(env, "Pkg")
    _declare(pkg, "[worktree]\nisolate = true\n")
    assert rw.repo_for_write(pkg / "f.py", None) == pkg
    other = _layout(env, "Other")
    _declare(other, "[worktree]\nlink = []\n")       # a pipeline.toml that sets no isolate
    assert rw.repo_for_write(other / "f.py", None) is None


def test_committed_isolate_false_works_with_no_configuration(env, markers):
    markers([])
    inplace = _init_repo(env["tmp"] / "inplace", env["hooks"])
    _declare(inplace, "[worktree]\nisolate = false\n")
    assert rw.repo_for_write(inplace / "f.py", None) is None


def test_a_marker_never_turns_an_unanswered_read_into_in_place(env, markers):
    """With a matching marker, a committed isolate = true could still win, so when git
    cannot answer (no budget left) the repo stays isolated."""
    markers([_MARK])
    pkg = _layout(env, "Pkg")
    assert rw.repo_for_write(pkg / "f.py", None, read_budget=0.05) == pkg
    assert rw.repo_for_write(pkg / "f.py", None, read_budget=0.5) is None


@pytest.mark.parametrize("toml", [
    '[worktree]\nisolate = true\n[landing]\nauthor = "x"\n',      # a bad field beside it
    '[worktree]\nisolate = "true"\n',                                # not a bool
    '[worktree]\nisolate = true\nlink = ["/abs"]\n',
    '[worktree\nisolate = true\n',                                    # not TOML
])
def test_an_invalid_committed_file_never_lets_a_marker_decide(env, markers, toml):
    """A committed pipeline.toml that is not valid cannot say whether it sets isolate,
    so the repo stays isolated even with a matching marker."""
    markers([_MARK])
    pkg = _layout(env, "Pkg")
    _declare(pkg, toml)
    assert rw.repo_for_write(pkg / "f.py", None) == pkg


def test_a_git_that_refuses_the_repo_never_lets_a_marker_decide(env, markers, monkeypatch):
    """A nonzero git exit (a refused repository, a corrupt object) is not "no file":
    with a matching marker the repo stays isolated."""
    from core import repo_pipeline_config as rpc
    markers([_MARK])
    pkg = _layout(env, "Pkg")
    monkeypatch.setattr(rpc.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
        a[0], 128, b"", b"fatal: detected dubious ownership"))
    assert rw.repo_for_write(pkg / "f.py", None) == pkg


def test_committed_isolate_tells_no_file_from_an_unreadable_one(env):
    from core import repo_pipeline_config as rpc
    repo = _init_repo(env["tmp"] / "ci", env["hooks"])
    head = _g(repo, "rev-parse", "HEAD")
    assert rpc.committed_isolate(str(repo), head) is None                 # no file
    assert rpc.committed_isolate(str(repo), "0" * 40) == rpc.UNREADABLE   # no such commit
    _declare(repo, "[worktree]\nlink = []\n")
    assert rpc.committed_isolate(str(repo), "HEAD") is None               # sets no isolate
    _declare(repo, "[worktree]\nisolate = false\n")
    assert rpc.committed_isolate(str(repo), "HEAD") is False
    _declare(repo, "[worktree]\nisolate = true\n")
    assert rpc.committed_isolate(str(repo), "HEAD") is True
    _declare(repo, "[worktree]\nisolate = 1\n")
    assert rpc.committed_isolate(str(repo), "HEAD") == rpc.UNREADABLE
    assert rpc.committed_isolate(str(env["tmp"]), "HEAD") == rpc.UNREADABLE  # not a repo


def test_a_config_that_cannot_answer_means_no_marker(env, markers, monkeypatch):
    """When the app config raises, no marker applies: the repo is isolated."""
    from core.app_config_manager import AppConfigManager
    markers([_MARK])
    pkg = _layout(env, "Pkg")

    def broken(cls):
        raise RuntimeError("config unreadable")

    monkeypatch.setattr(AppConfigManager, "instance", classmethod(broken))
    assert rw.repo_for_write(pkg / "f.py", None) == pkg


def test_a_marker_counts_only_when_it_changed_before_the_run_started(env, markers):
    """markers_before (the asking run's start): a marker whose inode changed after it,
    created, moved, copied or linked into place by any command, does not count, so a
    run cannot give itself in-place editing; one that predates the run does."""
    import time
    markers([_MARK])
    pkg = _layout(env, "Pkg")
    marker = pkg.parent.parent / "ws.marker-example"
    made = os.lstat(marker).st_ctime
    assert rw.repo_for_write(pkg / "f.py", None, markers_before=made + 60) is None
    assert rw.repo_for_write(pkg / "f.py", None, markers_before=made - 60) == pkg
    assert rw.repo_for_write(pkg / "f.py", None, markers_before=0.0) == pkg
    staged = env["tmp"] / "staged.marker"
    staged.write_text("")
    marker.unlink()
    time.sleep(0.05)
    before = time.time()
    time.sleep(0.05)
    os.rename(staged, marker)                         # moved in after the run started
    assert rw.repo_for_write(pkg / "f.py", None, markers_before=before) == pkg
    marker.unlink()
    os.symlink(env["tmp"] / "nowhere", marker)        # a dangling symlink is no marker
    assert rw.repo_for_write(pkg / "f.py", None) == pkg


def test_a_marker_reached_through_a_symlinked_directory_never_counts(env, markers):
    """A two-name marker whose directory is a symlink to another layout's directory
    (holding an older marker) does not count, however old that marker is."""
    markers([{"marker": "../cfg/inplace.flag"}])
    real = env["tmp"] / "teamA"
    (real / "cfg").mkdir(parents=True)
    (real / "cfg" / "inplace.flag").write_text("")
    a = _init_repo(real / "repo", env["hooks"])
    assert rw.repo_for_write(a / "f.py", None) is None                     # the real layout
    other = env["tmp"] / "teamB"
    other.mkdir()
    os.symlink(real / "cfg", other / "cfg")
    b = _init_repo(other / "repo", env["hooks"])
    assert rw.repo_for_write(b / "f.py", None) == b


def test_own_isolated_run_reports_the_run_start(env):
    ws = env["tmp"] / "ws"
    rd = ws / "Projects" / "P" / ".artifacts" / "runs" / RUN
    rd.mkdir(parents=True)
    (rd / "run.json").write_text(json.dumps({
        "id": RUN, "project": "P", "status": "active", "session_id": "s1",
        "worktree_mode": "isolated", "worktrees": [],
        "created_at": "2026-01-02T03:04:05+00:00"}))
    assert rw.own_isolated_run("s1", ws)["created_at"] == "2026-01-02T03:04:05+00:00"


@pytest.mark.parametrize("entry", [
    "../x", {"marker": ""}, {"marker": "/x"}, {"marker": "a\\b"}, {"marker": "a/../b"},
    {"marker": "./a"}, {"marker": "a//b"}, {"marker": ".."}, {"marker": "../../../../../x"},
    {"marker": "a\nb"}, {"marker": "x", "parent": "a/b"}, {"marker": "x", "parent": ".."},
    {"marker": "x", "parent": None}, {"marker": "x", "other": 1}, {"parent": "units"},
])
def test_inplace_marker_refuses_a_malformed_entry(entry):
    assert rw.inplace_marker_refusal(entry)
    kept, problems = rw.parse_inplace_markers([entry, _MARK])
    assert kept == [("units", "../../ws.marker-example")] and len(problems) == 1


def test_inplace_markers_accept_the_documented_shapes():
    assert rw.parse_inplace_markers([]) == ([], [])
    assert rw.parse_inplace_markers(None) == ([], [])
    assert rw.parse_inplace_markers({"marker": "x"})[0] == []
    assert rw.parse_inplace_markers([{"marker": "build.marker"}, _MARK]) == (
        [(None, "build.marker"), ("units", "../../ws.marker-example")], [])


def test_the_public_default_configures_no_marker():
    from core.app_config_manager import DEFAULT_CONFIG
    assert DEFAULT_CONFIG[rw.INPLACE_MARKERS_KEY] == []


def test_own_isolated_run_includes_a_run_with_no_worktree_yet(env, tmp_path):
    ws = env["tmp"] / "ws"
    rd = ws / "Projects" / "P" / ".artifacts" / "runs" / RUN
    rd.mkdir(parents=True)
    (rd / "run.json").write_text(json.dumps({
        "id": RUN, "project": "P", "status": "active", "session_id": "s1",
        "worktree_mode": "isolated", "worktrees": []}))
    r = rw.own_isolated_run("s1", ws)
    assert r is not None and r["id"] == RUN and r["worktrees"] == []
    assert rw.own_isolated_run("s2", ws) is None


def test_a_repo_cloned_under_the_data_dir_is_isolatable(env, monkeypatch):
    """bindings clone into <data dir>/bindings/<project>/<repo>: those repos must get
    worktrees; only the data dir itself (as a repo) is excluded."""
    data = env["tmp"] / "appdata"
    monkeypatch.setattr(rw, "_data_dir", lambda: data)
    clone = _init_repo(data / "bindings" / "P" / "repo", env["hooks"])
    assert rw.repo_for_write(clone / "f.py", None) == clone


def test_landed_run_no_longer_claims_writes(env):
    ws = env["tmp"] / "ws"
    rd = ws / "Projects" / "P" / ".artifacts" / "runs" / RUN
    rd.mkdir(parents=True)
    e = rw.create(RUN, "swarmai", env["main"])
    e["state"] = "integrated"
    (rd / "run.json").write_text(json.dumps({
        "id": RUN, "project": "P", "status": "active", "session_id": "s1",
        "worktree_mode": "isolated", "worktrees": [e]}))
    assert rw.own_isolated_run("s1", ws) is None       # REFLECT writes go in place


def test_stamp_only_dir_is_dropped_but_nothing_else(env):
    ws = env["tmp"] / "ws"
    ws.mkdir()
    rw.stamp_workspace(RUN, ws)
    assert rw.drop_stamp_only_dir(RUN, ws) and not (rw.wt_root() / RUN).exists()
    rw.create("run_keep1", "swarmai", env["main"], workspace=ws)
    assert not rw.drop_stamp_only_dir("run_keep1", ws) and rw.wt_path("run_keep1", "swarmai").is_dir()
    rw.stamp_workspace("run_gone1", ws)                # no run record → the sweep drops it
    rw.sweep(ws, owner_active=lambda sid: False)
    assert not (rw.wt_root() / "run_gone1").exists()


def test_unborn_repo_is_not_isolatable(env):
    p = env["tmp"] / "fresh"
    p.mkdir()
    _g(p, "init", "-q", "-b", "main")
    assert rw.repo_for_write(p / "a.py", None) is None


def test_paused_run_without_worktrees_claims_nothing_and_newest_run_wins(env):
    ws = env["tmp"] / "ws"
    for rid, status in (("run_old1", "active"), ("run_new1", "active"), ("run_p1", "paused")):
        rd = ws / "Projects" / "P" / ".artifacts" / "runs" / rid
        rd.mkdir(parents=True)
        (rd / "run.json").write_text(json.dumps({
            "id": rid, "project": "P", "status": status, "session_id": "s1",
            "worktree_mode": "isolated", "worktrees": []}))
        time.sleep(0.02)
    old = ws / "Projects" / "P" / ".artifacts" / "runs" / "run_old1" / "run.json"
    os.utime(old, (1, 1))
    assert rw.own_isolated_run("s1", ws)["id"] == "run_new1"


def test_own_isolated_runs_lists_every_owned_run_newest_first(env):
    """The write gate judges a session against every run it owns (ToDo 1b97de01);
    own_isolated_run keeps the single newest one for the callers that need one."""
    ws = env["tmp"] / "ws"
    for rid, t, sid in (("run_old1", 1000, "s1"), ("run_new1", 3000, "s1"),
                        ("run_mid1", 2000, "s1"), ("run_them1", 4000, "s2")):
        rd = ws / "Projects" / "P" / ".artifacts" / "runs" / rid
        rd.mkdir(parents=True)
        (rd / "run.json").write_text(json.dumps({
            "id": rid, "project": "P", "status": "active", "session_id": sid,
            "worktree_mode": "isolated", "worktrees": []}))
        os.utime(rd / "run.json", (t, t))
    assert [r["id"] for r in rw.own_isolated_runs("s1", ws)] == [
        "run_new1", "run_mid1", "run_old1"]
    assert rw.own_isolated_run("s1", ws)["id"] == "run_new1"
    assert [r["id"] for r in rw.own_isolated_runs("s2", ws)] == ["run_them1"]
    assert rw.own_isolated_runs("s1", ws, with_empty=False) == []
    assert rw.own_isolated_run("s1", ws, with_empty=False) is None
    assert rw.own_isolated_runs("", ws) == [] and rw.own_isolated_run("", ws) is None


def test_adopt_records_a_worktree_left_unrecorded(env):
    rw.create(RUN, "swarmai", env["main"])
    e = rw.adopt(RUN, "swarmai", env["main"])
    assert e["state"] == "active" and rw.validate(RUN, e, env["main"]) == rw.wt_path(RUN, "swarmai")


def test_release_unintegrated_with_dependency_link_snapshots(env):
    """A worktree carrying the desktop/node_modules link (already in info/exclude)
    releases with a ledger snapshot: naming the ignored link in an :(exclude)
    pathspec made `git add` fail ("paths are ignored") and the release kept the
    worktree forever."""
    main = env["main"]
    (main / "desktop").mkdir()
    (main / "desktop" / "package.json").write_text("{}\n")
    (main / ".gitignore").write_text("node_modules/\n")
    (main / ".swarmai").mkdir()
    (main / ".swarmai" / "pipeline.toml").write_text('[worktree]\nlink = ["desktop/node_modules"]\n')
    _g(main, "add", "-A")
    _g(main, "commit", "-q", "-m", "desktop")
    (main / "desktop" / "node_modules" / "dep").mkdir(parents=True)
    (main / "desktop" / "node_modules" / "dep" / "index.js").write_text("x\n")
    e = rw.create(RUN, "swarmai", main)
    wt = rw.wt_path(RUN, "swarmai")
    assert (wt / "desktop" / "node_modules" / "dep").is_symlink()
    (wt / "a.py").write_text("a = 'wip'\n")
    res = rw.release(RUN, {"worktrees": [e]}, {"swarmai": main}, "cancelled")
    assert res[0]["ok"], res
    assert not wt.exists()
    assert (main / "desktop" / "node_modules" / "dep" / "index.js").exists()
    meta = json.loads((Path(res[0]["ledger"]) / "meta.json").read_text())
    tree = _g(main, "ls-tree", "-r", "--name-only", meta["tree"]).splitlines()
    assert "a.py" in tree
    assert not any(p.startswith("desktop/node_modules") for p in tree)


# ── carry-over after a rebase, uncommitted main edits (auto-landing) ──────────
_LINES = "".join(f"l{i} = {i}\n" for i in range(1, 9))


def _multi(env):
    _commit_main(env["main"], "m.py", _LINES, msg="multi-line file")


def test_land_carries_another_sessions_uncommitted_edit_in_the_same_file(env):
    """Another session edits a different hunk of a file the run changed: the landing
    merges it in place instead of blocking — HEAD gets the run's change only, the
    working file keeps both, and their bytes were saved before anything was touched."""
    _multi(env)
    e, wt, t = _ready(env, edit=("m.py", _LINES.replace("l2 = 2", "l2 = 'run'")))
    theirs = _LINES.replace("l7 = 7", "l7 = 'them'")
    (env["main"] / "m.py").write_text(theirs)
    res = rw.land(RUN, e, env["main"], "m", t)
    assert res["carried_uncommitted"] == ["m.py"]
    assert _g(env["main"], "show", "HEAD:m.py") + "\n" == _LINES.replace("l2 = 2", "l2 = 'run'")
    both = _LINES.replace("l2 = 2", "l2 = 'run'").replace("l7 = 7", "l7 = 'them'")
    assert (env["main"] / "m.py").read_text() == both
    assert _g(env["main"], "diff", "--name-only") == "m.py"
    kept = list((rw.ledger_root() / RUN / "main-uncommitted").rglob("m.py"))
    assert kept and kept[0].read_text() == theirs


@pytest.mark.parametrize("case", ["conflict", "staged"])
def test_land_still_blocks_an_uncommitted_edit_it_cannot_merge(env, case):
    _multi(env)
    e, wt, t = _ready(env, edit=("m.py", _LINES.replace("l2 = 2", "l2 = 'run'")))
    theirs = _LINES.replace("l2 = 2", "l2 = 'them'" if case == "conflict" else "l2 = 2") \
        .replace("l8 = 8", "l8 = 'x'")
    (env["main"] / "m.py").write_text(theirs)
    if case == "staged":
        _g(env["main"], "add", "m.py")
    before = _g(env["main"], "rev-parse", "HEAD")
    with pytest.raises(rw.WorktreeError) as ei:
        rw.land(RUN, e, env["main"], "m", t)
    assert ei.value.code == "blocked_by_uncommitted"
    assert _g(env["main"], "rev-parse", "HEAD") == before
    assert (env["main"] / "m.py").read_text() == theirs
    assert _g(wt, "rev-parse", "HEAD") == e["base"]


def test_land_puts_their_bytes_back_when_the_merge_fails(env, monkeypatch):
    _multi(env)
    e, wt, t = _ready(env, edit=("m.py", _LINES.replace("l2 = 2", "l2 = 'run'")))
    theirs = _LINES.replace("l7 = 7", "l7 = 'them'")
    (env["main"] / "m.py").write_text(theirs)
    real = rw.git

    def boom(cwd, *args, **kw):
        if args[:1] == ("merge",):
            raise rw.WorktreeError("git_timeout", "simulated")
        return real(cwd, *args, **kw)
    monkeypatch.setattr(rw, "git", boom)
    with pytest.raises(rw.WorktreeError):
        rw.land(RUN, e, env["main"], "m", t)
    assert (env["main"] / "m.py").read_text() == theirs


def test_land_restores_their_bytes_when_git_fails_after_checkout(env, monkeypatch):
    """git can update the file and then fail (a ref lock): their bytes still go back."""
    _multi(env)
    run_v = _LINES.replace("l2 = 2", "l2 = 'run'")
    e, wt, t = _ready(env, edit=("m.py", run_v))
    theirs = _LINES.replace("l7 = 7", "l7 = 'them'")
    (env["main"] / "m.py").write_text(theirs)
    real = rw.git

    def half(cwd, *args, **kw):
        if args[:1] == ("merge",):
            (env["main"] / "m.py").write_text(run_v)
            return subprocess.CompletedProcess(args, 1, "", "fatal: cannot lock ref")
        return real(cwd, *args, **kw)
    monkeypatch.setattr(rw, "git", half)
    with pytest.raises(rw.WorktreeError):
        rw.land(RUN, e, env["main"], "m", t)
    assert (env["main"] / "m.py").read_text() == theirs


def test_deliver_done_reads_the_v1_stage_map():
    """R6 review: run.json ``stages`` is v1's {stage: state} map, not old records."""
    assert rw._deliver_done({"stages": {"deliver": "completed", "reflect": "open"}})
    assert rw._deliver_done({"stages": {"deliver": "degraded"}})
    assert not rw._deliver_done({"stages": {"deliver": "open"}})
    assert not rw._deliver_done({"stages": [{"stage": "deliver", "status": "completed"}]})
    assert not rw._deliver_done({})


def test_without_a_declaration_nothing_is_linked(env):
    """Design 2026-10-24-swarmai-usable-by-anyone §3.3.6: links come from the repo's own
    .swarmai/pipeline.toml; a repo that declares none gets none."""
    (env["main"] / "desktop").mkdir()
    (env["main"] / "desktop" / "app.ts").write_text("x\n")
    _g(env["main"], "add", "-A")
    _g(env["main"], "commit", "-q", "-m", "desktop")
    (env["main"] / "desktop" / "node_modules" / "pkg").mkdir(parents=True)
    e = rw.create(RUN, "swarmai", env["main"])
    assert e["dep_links"] == []
    assert not os.path.lexists(rw.wt_path(RUN, "swarmai") / "desktop" / "node_modules")


def test_land_writes_the_landing_stamp(env, monkeypatch):
    """design 2026-10-29-pipeline-retro-fixes F1: the run's merge into main is recorded
    with core/session_landings.stamp, so the turn's changes card reads it."""
    from core import app_session_id as asi
    sid, turn = "11111111-2222-3333-4444-555555555555", "0123456789abcdef0123456789abcdef"
    monkeypatch.setenv("SWARM_APP_SESSION_ID", sid)
    monkeypatch.setenv("SWARM_TURN_ID", turn)
    main = env["main"]
    # written whatever the repo says: no reflog yet, and the repo would not start one
    _g(main, "config", "core.logAllRefUpdates", "false")
    (Path(_g(main, "rev-parse", "--absolute-git-dir")) / "logs" / "refs" / "heads" / "main").unlink()
    onto = _g(main, "rev-parse", "HEAD")
    e, wt, t = _ready(env)
    res = rw.land(RUN, e, main, "msg\n\nCo-Authored-By: Swarm <swarm@swarmai.dev>", t, write_b=_write_b)
    msg = _g(main, "reflog", "show", "-n1", "--format=%gs", "refs/heads/main")
    assert msg == (f"swarm-land run/{RUN} session={asi.session_key(sid)} turn={turn} "
                   f"onto={onto}: Fast-forward"), msg
    assert _g(main, "rev-parse", "HEAD") == res["sha"]



def _reinstall(d: Path) -> None:
    """What ``npm ci`` does first: empty the node_modules it finds, through links."""
    for name in os.listdir(d):
        p = os.path.join(d, name)
        if os.path.islink(p) or os.path.isfile(p):
            os.unlink(p)
        else:
            shutil.rmtree(p)


def test_a_reinstall_in_a_run_worktree_never_empties_the_main_checkout(env):
    """npm ci in a worktree emptied the main checkout's desktop/node_modules (shared by
    every worktree) when the worktree held one link to that directory."""
    main = env["main"]
    (main / ".swarmai").mkdir()
    (main / ".swarmai" / "pipeline.toml").write_text('[worktree]\nlink = ["desktop/node_modules"]\n')
    (main / "desktop").mkdir()
    (main / "desktop" / "package.json").write_text("{}\n")
    _g(main, "add", "-A")
    _g(main, "commit", "-q", "-m", "desktop")
    nm = main / "desktop" / "node_modules"
    (nm / "dep").mkdir(parents=True)
    (nm / "dep" / "index.js").write_text("x\n")
    (nm / ".package-lock.json").write_text("main\n")
    e = rw.create(RUN, "swarmai", main)
    wt_nm = rw.wt_path(RUN, "swarmai") / "desktop" / "node_modules"
    assert (wt_nm / "dep" / "index.js").read_text() == "x\n"      # visible through the link
    assert not (wt_nm / ".package-lock.json").is_symlink()        # a top-level file is a copy
    (wt_nm / ".package-lock.json").write_text("worktree\n")
    _reinstall(wt_nm)
    (wt_nm / "dep").mkdir()
    (wt_nm / "dep" / "index.js").write_text("installed in the worktree\n")
    assert (nm / "dep" / "index.js").read_text() == "x\n"
    assert (nm / ".package-lock.json").read_text() == "main\n"
    res = rw.release(RUN, {"worktrees": [e]}, {"swarmai": main}, "cancelled")
    assert res[0]["ok"], res
    assert (nm / "dep" / "index.js").read_text() == "x\n"


def test_unlink_entries_removes_only_links(tmp_path):
    outside = tmp_path / "main_nm"
    (outside / "pkg").mkdir(parents=True)
    (outside / "pkg" / "f").write_text("keep\n")
    old = tmp_path / "old"
    os.symlink(outside, old)                                      # the old single link
    rw.unlink_entries(old, outside)
    assert not os.path.lexists(old) and (outside / "pkg" / "f").exists()
    new = tmp_path / "new"
    assert rw.link_entries(outside, new)
    (new / "installed").mkdir()                                   # an install in the worktree
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    os.symlink(elsewhere, new / "tracked-link")                   # not a link into main's dir
    rw.unlink_entries(new, outside)
    assert not os.path.lexists(new / "pkg") and (new / "installed").is_dir()
    assert (new / "tracked-link").is_symlink()
    assert (outside / "pkg" / "f").read_text() == "keep\n"
    empty = tmp_path / "empty"
    assert rw.link_entries(outside, empty)
    rw.unlink_entries(empty, outside)
    assert not os.path.lexists(empty)


def test_link_entries_that_fails_leaves_nothing(tmp_path, monkeypatch):
    src = tmp_path / "src"
    (src / "pkg").mkdir(parents=True)
    (src / ".package-lock.json").write_text("x\n")
    real_symlink = os.symlink

    def fail(*a, **k):
        raise OSError("no links here")
    monkeypatch.setattr(rw.os, "symlink", fail)
    dst = tmp_path / "dst"
    assert rw.link_entries(src, dst) is False
    assert not os.path.lexists(dst)
    monkeypatch.setattr(rw.os, "symlink", real_symlink)
    assert (src / "pkg").is_dir() and (src / ".package-lock.json").exists()
