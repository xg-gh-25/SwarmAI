"""The hourly sweep's session-worktree part (design
docs/design/2026-12-14-session-worktree-sweep.md §3, verified as §4 lists), on real git
repositories in temporary folders, the session router stubbed (``held_keys``).

Questions:
1. which session worktrees the sweep removes (clean, landed, owner not held, idle 24 h),
   with the preserved ref written before the removal, and which it keeps (uncommitted or
   untracked files idle under 30 days, owner held, router unavailable, recent activity,
   a branch that moved after the check);
2. does ``landed`` prove each of its four cases, each with a branch only that proof (or
   the earlier ones) reaches, and refuse a branch that is not merged;
3. a worktree with uncommitted changes idle 30 days is removed only behind a snapshot
   commit that holds its working tree (untracked files too); a failed snapshot keeps it;
   a clean unproven worktree is removed after 7 idle days under ``unlanded/``;
4. what is not a worktree goes to ``.quarantine/`` after 24 hours, dot entries never;
5. preserved refs and quarantine entries (both roots) expire;
6. ``session_worktree remove`` uses the same judgment and leaves a preserved ref.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import subprocess
import time
from pathlib import Path

import pytest

SID = "11111111-2222-3333-4444-555555555555"
DAY = 86400


def _g(cwd, *a, check=True):
    p = subprocess.run(["git", "-C", str(cwd), "-c", "core.hooksPath=/dev/null", *a],
                       capture_output=True, text=True)
    if check and p.returncode != 0:
        raise AssertionError(f"git {a}: {p.stderr}")
    return p.stdout


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    data = tmp_path / "appdata"
    (data / "SwarmWS").mkdir(parents=True)
    monkeypatch.setattr("config.get_app_data_dir", lambda: data)
    monkeypatch.setattr("core.project_registry.get_swarmws", lambda: data / "SwarmWS")
    monkeypatch.setenv("SWARM_SESSION_WORKTREE_ROOT", str(tmp_path / "sessions"))
    monkeypatch.setenv("SWARM_WORKTREE_ROOT", str(tmp_path / "runs"))
    monkeypatch.setenv("SWARM_APP_SESSION_ID", SID)
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                 "GIT_COMMITTER_EMAIL": "t@t"}.items():
        monkeypatch.setenv(k, v)


def _key():
    from core.app_session_id import session_key
    return session_key(SID)


def _repo(tmp_path, name="proj"):
    path = tmp_path / name
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    for f in ("a.py", "b.py", "c.py"):
        (path / f).write_text(f"{f[0]} = 1\n")
    (path / "m.py").write_text("".join(f"l{i}\n" for i in range(1, 21)))
    (path / ".gitignore").write_text("*.log\n")
    _g(path, "add", "-A")
    _g(path, "commit", "-qm", "init")
    return path


def _wt(repo, name):
    from scripts import session_worktree as sw
    out = sw.create(str(repo), name)
    return Path(out["path"]), out["branch"]


def _commit(cwd, name, text, msg):
    Path(cwd, name).write_text(text)
    _g(cwd, "add", "-A")
    _g(cwd, "commit", "-qm", msg)
    return _g(cwd, "rev-parse", "HEAD").strip()


def _sweep(keys=frozenset(), now=None, **kw):
    from core.session_worktree_sweep import sweep
    return sweep(held_keys=(lambda: keys) if not callable(keys) else keys,
                 now=time.time() + 2 * DAY if now is None else now, **kw)


def _refs(repo, kind=""):
    out = _g(repo, "for-each-ref", "--format=%(refname) %(objectname)",
             "refs/swarm-preserved/session-worktrees/" + kind)
    return dict(reversed(line.split(" ")) for line in out.splitlines())


def _day(now):
    return time.strftime("%Y-%m-%d", time.gmtime(now))


def _landed_wt(tmp_path, name="w1"):
    repo = _repo(tmp_path)
    wt, branch = _wt(repo, name)
    tip = _commit(wt, "a.py", "a = 2\n", "work")
    _g(repo, "merge", "--ff-only", "-q", branch)
    return repo, wt, branch, tip


# ── 1. removal conditions ────────────────────────────────────────────────────
def test_a_clean_landed_idle_worktree_of_a_gone_owner_is_removed_behind_its_ref(tmp_path,
                                                                                 monkeypatch):
    from scripts import session_worktree as sw
    repo, wt, branch, tip = _landed_wt(tmp_path)
    (wt / "debug.log").write_text("ignored\n")          # ignored files do not keep it
    seen = []
    real = sw._git

    def spy(cwd, *args, **kw):
        if args[:2] == ("worktree", "remove"):
            seen.append(dict(_refs(repo, "landed/")))
        return real(cwd, *args, **kw)
    monkeypatch.setattr(sw, "_git", spy)
    now = time.time() + 2 * DAY
    rep = _sweep(now=now)
    want = f"refs/swarm-preserved/session-worktrees/landed/{_day(now)}/w1-proj"
    assert [r["worktree"] for r in rep["removed"]] == ["w1/proj"], rep
    assert rep["removed"][0]["proof"] == "ancestor"
    assert seen == [{tip: want}]                         # written before the removal
    assert not wt.exists() and not wt.parent.exists()
    assert branch not in _g(repo, "branch", "--list")
    assert _refs(repo) == {tip: want}


@pytest.mark.parametrize("case", ["uncommitted", "untracked", "owner_held", "no_router",
                                  "recent"])
def test_a_worktree_is_kept(tmp_path, case):
    repo, wt, branch, tip = _landed_wt(tmp_path)
    keys, now = frozenset(), None
    if case == "uncommitted":
        (wt / "b.py").write_text("b = 5\n")
    elif case == "untracked":
        (wt / "new.py").write_text("x = 1\n")
    elif case == "owner_held":
        keys = frozenset({_key()})
    elif case == "no_router":
        keys = lambda: None  # noqa: E731
    elif case == "recent":
        now = time.time()
    rep = _sweep(keys=keys, now=now)
    assert rep["removed"] == [] and rep["errors"] == [], rep
    assert wt.is_dir() and branch in _g(repo, "branch", "--list")
    assert _refs(repo) == {}


def test_a_branch_that_moves_after_the_check_is_kept(tmp_path, monkeypatch):
    from scripts import session_worktree as sw
    repo, wt, branch, tip = _landed_wt(tmp_path)
    real = sw.landed

    def judged_then_moved(main, t, base):
        got = real(main, t, base)
        _commit(wt, "c.py", "c = 7  # made meanwhile\n", "meanwhile")
        return got
    monkeypatch.setattr(sw, "landed", judged_then_moved)
    rep = _sweep()
    assert rep["removed"] == [], rep
    assert wt.is_dir() and "meanwhile" in _g(repo, "log", "-1", "--format=%s", branch)
    assert any("moved" in k for k in rep["kept"]), rep["kept"]


def test_at_most_limit_worktrees_are_judged_per_round_the_longest_idle_first(tmp_path):
    repo, wt1, b1, _ = _landed_wt(tmp_path, "w1")
    wt2, b2 = _wt(repo, "w2")
    now = time.time() + 3 * DAY
    old = time.time() - 2 * DAY
    for d in (wt2,):                                    # w2 has been idle longer
        g = Path(_g(d, "rev-parse", "--absolute-git-dir").strip())
        for f in ("index", "logs/HEAD"):
            os.utime(g / f, (old, old))
    rep = _sweep(now=now, limit=1)
    assert [r["worktree"] for r in rep["removed"]] == ["w2/proj"], rep
    assert wt1.is_dir() and any("next round" in k for k in rep["kept"])


# ── 2. the landed check ──────────────────────────────────────────────────────
def _two_commits(tmp_path, name):
    repo = _repo(tmp_path)
    wt, branch = _wt(repo, name)
    _commit(wt, "a.py", "a = 2\n", "one")
    tip = _commit(wt, "b.py", "b = 2\n", "two")
    return repo, wt, branch, tip


def _landed(repo, tip):
    from scripts import session_worktree as sw
    return sw.landed(repo, tip, _g(repo, "rev-parse", "main").strip())


def test_landed_by_ancestor(tmp_path):
    repo, wt, branch, tip = _two_commits(tmp_path, "p1")
    _g(repo, "merge", "--ff-only", "-q", branch)
    assert _landed(repo, tip) == "ancestor"


def test_landed_by_merge_after_a_squash_and_later_work_elsewhere(tmp_path):
    repo, wt, branch, tip = _two_commits(tmp_path, "p2")
    _g(repo, "merge", "--squash", "-q", branch)
    _g(repo, "commit", "-qm", "squash")
    _commit(repo, "c.py", "c = 2\n", "later, another file")
    assert _landed(repo, tip) == "merge"


def test_landed_by_cherry_after_a_rewrite_and_later_work_on_the_same_lines(tmp_path):
    from scripts import session_worktree as sw
    repo, wt, branch, tip = _two_commits(tmp_path, "p3")
    for c in _g(repo, "rev-list", "--reverse", f"main..{branch}").split():
        _g(repo, "cherry-pick", "-x", c)                 # landed under new SHAs
    _commit(repo, "a.py", "a = 3\n", "later, the same line")
    base = _g(repo, "rev-parse", "main").strip()
    assert not sw._content_in_base(repo, tip, base)     # only cherry can tell
    assert not sw._reverse_applies(repo, tip, base)
    assert _landed(repo, tip) == "cherry"


def test_landed_by_reverse_after_a_squash_and_a_later_move_in_the_file(tmp_path):
    from scripts import session_worktree as sw
    repo = _repo(tmp_path)
    wt, branch = _wt(repo, "p4")
    lines = [f"l{i}\n" for i in range(1, 21)]
    lines[4] = "X5\n"
    _commit(wt, "m.py", "".join(lines), "one")
    lines[14] = "X15\n"
    tip = _commit(wt, "m.py", "".join(lines), "two")
    _g(repo, "merge", "--squash", "-q", branch)
    _g(repo, "commit", "-qm", "squash")
    moved = lines[:1] + lines[8:] + lines[1:8]          # the block holding X5 moved down
    _commit(repo, "m.py", "".join(moved), "later, the block moved")
    base = _g(repo, "rev-parse", "main").strip()
    assert not sw._content_in_base(repo, tip, base)
    assert not sw._cherry_all_in_base(repo, tip, base)
    assert _landed(repo, tip) == "reverse"


def test_a_branch_that_is_not_merged_is_not_landed(tmp_path):
    repo, wt, branch, tip = _two_commits(tmp_path, "p5")
    _commit(repo, "a.py", "a = 9\n", "main changed the same line otherwise")
    assert _landed(repo, tip) is None


# ── 3. uncommitted changes, unproven landings ────────────────────────────────
def test_uncommitted_work_idle_30_days_is_removed_behind_a_snapshot_of_its_tree(tmp_path):
    repo = _repo(tmp_path)
    wt, branch = _wt(repo, "d1")
    tip = _commit(wt, "a.py", "a = 2\n", "committed")
    (wt / "b.py").write_text("b = edited\n")
    (wt / "c.py").unlink()
    (wt / "new.py").write_text("brand new\n")
    (wt / "debug.log").write_text("ignored\n")
    now = time.time() + 31 * DAY
    rep = _sweep(now=now)
    assert [r["kind"] for r in rep["removed"]] == ["snapshot"], rep
    refs = _refs(repo, "unlanded/")
    assert list(refs.values()) == [f"refs/swarm-preserved/session-worktrees/unlanded/{_day(now)}/d1-proj"]
    snap = next(iter(refs))
    assert _g(repo, "rev-parse", f"{snap}^").strip() == tip
    files = set(_g(repo, "ls-tree", "-r", "--name-only", snap).split())
    assert files == {".gitignore", "a.py", "b.py", "m.py", "new.py"}
    assert _g(repo, "show", f"{snap}:b.py") == "b = edited\n"
    assert _g(repo, "show", f"{snap}:new.py") == "brand new\n"
    assert _g(repo, "show", f"{snap}:a.py") == "a = 2\n"
    assert not wt.exists() and branch not in _g(repo, "branch", "--list")


def test_a_failed_snapshot_keeps_the_worktree(tmp_path, monkeypatch):
    from scripts import session_worktree as sw
    repo = _repo(tmp_path)
    wt, branch = _wt(repo, "d2")
    (wt / "new.py").write_text("brand new\n")
    real = sw._out_env

    def fail_commit(cwd, env, *args):
        if args[0] == "commit-tree":
            raise sw.Refused("commit-tree failed")
        return real(cwd, env, *args)
    monkeypatch.setattr(sw, "_out_env", fail_commit)
    rep = _sweep(now=time.time() + 31 * DAY)
    assert rep["removed"] == [], rep
    assert wt.is_dir() and (wt / "new.py").read_text() == "brand new\n"
    assert _refs(repo) == {}


def test_a_worktree_whose_commits_are_on_the_upstream_counts_landed(tmp_path):
    """The person's main is behind its upstream, and the worktree's commit is on the
    upstream: landed (proof ancestor), removed after the 24 hours, not after 7 days."""
    repo = _repo(tmp_path)
    wt, branch = _wt(repo, "up1")
    tip = _commit(wt, "a.py", "a = 2\n", "pushed from elsewhere")
    _g(repo, "remote", "add", "origin", "https://example.invalid/proj.git")
    _g(repo, "update-ref", "refs/remotes/origin/main", tip)   # on the remote; main still behind
    rep = _sweep()
    assert [(r["kind"], r["proof"]) for r in rep["removed"]] == [("landed", "ancestor")], rep
    assert not wt.exists()


@pytest.mark.parametrize("days,removed", [(8, True), (3, False)])
def test_a_clean_unproven_worktree_goes_after_7_idle_days(tmp_path, days, removed):
    repo = _repo(tmp_path)
    wt, branch = _wt(repo, "u1")
    tip = _commit(wt, "a.py", "a = 2  # abandoned\n", "wip")
    now = time.time() + days * DAY
    rep = _sweep(now=now)
    assert "needs_you" not in json.dumps(rep).lower()
    if removed:
        assert [(r["kind"], r["proof"]) for r in rep["removed"]] == [("unlanded", None)], rep
        assert _refs(repo) == {tip: f"refs/swarm-preserved/session-worktrees/unlanded/"
                                    f"{_day(now)}/u1-proj"}
        assert not wt.exists()
    else:
        assert rep["removed"] == [] and wt.is_dir() and _refs(repo) == {}


# ── 4. what is not a worktree ────────────────────────────────────────────────
def test_entries_that_are_not_worktrees_are_quarantined_after_24_hours(tmp_path):
    from scripts import session_worktree as sw
    repo, wt, branch, tip = _landed_wt(tmp_path)
    root = sw.root()
    now = time.time()
    old = now - 2 * DAY
    (root / "logs").mkdir()
    (root / "logs" / "pytest.log").write_text("x\n")
    (root / "notes.txt").write_text("x\n")
    (wt.parent / "mutation.json").write_text("{}\n")       # next to a worktree
    (root / "ghost" / "proj").mkdir(parents=True)          # a .git pointer to nothing
    (root / "ghost" / "proj" / ".git").write_text("gitdir: /nowhere/at/all\n")
    (root / "ghost" / "proj" / "edit.py").write_text("the only copy\n")
    subprocess.run(["git", "init", "-q", str(root / "clone")], check=True)   # a clone
    (root / "fresh").mkdir()
    (root / ".keep").mkdir()
    for p in (root / "logs" / "pytest.log", root / "logs", root / "notes.txt",
              wt.parent / "mutation.json", root / "ghost" / "proj" / ".git",
              root / "ghost" / "proj" / "edit.py", root / "ghost" / "proj", root / "ghost",
              root / "clone" / ".git", root / "clone", root / ".keep"):
        os.utime(p, (old, old))
    rep = _sweep(keys=frozenset({_key()}), now=now)
    q = root / ".quarantine"
    names = sorted(n.rsplit("-", 1)[0] for n in os.listdir(q))
    assert names == ["logs", "notes.txt", "w1-mutation.json"], rep
    assert (root / "fresh").is_dir() and (root / ".keep").is_dir() and wt.is_dir()
    # git checkouts git does not list as worktrees can hold the only copy: never moved
    assert (root / "ghost" / "proj" / "edit.py").read_text() == "the only copy\n"
    assert (root / "clone" / ".git").is_dir()
    assert sum("git worktree repair" in k for k in rep["kept"]) == 2, rep["kept"]
    assert (q / next(n for n in os.listdir(q) if n.startswith("logs-")) / "pytest.log").is_file()


# ── 5. expiry ────────────────────────────────────────────────────────────────
def test_preserved_refs_and_quarantine_entries_expire(tmp_path):
    from core import run_worktree as rw
    from scripts import session_worktree as sw
    repo = _repo(tmp_path)
    head = _g(repo, "rev-parse", "HEAD").strip()
    now = time.time()
    ages = {"landed": (31, 29), "unlanded": (91, 89)}
    for kind, (gone, kept) in ages.items():
        sw.preserve(repo, head, kind, f"old{gone}", "proj", now=now - gone * DAY)
        sw.preserve(repo, head, kind, f"new{kept}", "proj", now=now - kept * DAY)
    _g(repo, "update-ref", "refs/swarm-preserved/other/2020-01-01/x", head)   # not ours
    for root in (sw.root(), rw.wt_root()):
        (root / ".quarantine").mkdir(parents=True)
        (root / ".quarantine" / f"old-{int(now - 31 * DAY)}").mkdir()
        (root / ".quarantine" / f"old-{int(now - 31 * DAY)}" / "f").write_text("x")
        (root / ".quarantine" / f"new-{int(now - 29 * DAY)}").write_text("x")
    rep = _sweep(now=now)
    left = sorted(r.rsplit("/", 1)[-1] for r in _g(
        repo, "for-each-ref", "--format=%(refname)",
        "refs/swarm-preserved/session-worktrees/").split())
    assert len(rep["refs_purged"]) == 2, rep
    assert left == ["new29-proj", "new89-proj"]
    assert "refs/swarm-preserved/other/2020-01-01/x" in _g(repo, "for-each-ref")
    assert os.listdir(sw.root() / ".quarantine") == [f"new-{int(now - 29 * DAY)}"]
    ws = tmp_path / "ws"
    ws.mkdir()
    run_rep = rw.sweep(ws, owner_active=lambda _s: True, now=now)
    assert len(run_rep["quarantine_purged"]) == 1, run_rep
    assert os.listdir(rw.wt_root() / ".quarantine") == [f"new-{int(now - 29 * DAY)}"]


# ── 6. remove ────────────────────────────────────────────────────────────────
def _cli(*args):
    from scripts import session_worktree as sw
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = sw.main(list(args))
    return rc, json.loads(buf.getvalue())


def test_remove_takes_a_rewritten_landing_and_leaves_a_preserved_ref(tmp_path):
    repo, wt, branch, tip = _two_commits(tmp_path, "r1")
    for c in _g(repo, "rev-list", "--reverse", f"main..{branch}").split():
        _g(repo, "cherry-pick", "-x", c)
    _commit(repo, "a.py", "a = 3\n", "later, the same line")
    rc, out = _cli("remove", str(wt))
    assert rc == 0, out
    assert not wt.exists() and branch not in _g(repo, "branch", "--list")
    assert list(_refs(repo, "landed/")) == [tip] and out["preserved"].endswith("/r1-proj")


def test_a_worktree_that_changes_after_its_snapshot_is_kept(tmp_path, monkeypatch):
    from scripts import session_worktree as sw
    repo = _repo(tmp_path)
    wt, branch = _wt(repo, "d3")
    (wt / "new.py").write_text("brand new\n")
    real = sw.snapshot

    def then_edited(w, tip):
        got = real(w, tip)
        (w / "later.py").write_text("written after the snapshot\n")
        return got
    monkeypatch.setattr(sw, "snapshot", then_edited)
    rep = _sweep(now=time.time() + 31 * DAY)
    assert rep["removed"] == [], rep
    assert (wt / "later.py").is_file() and (wt / "new.py").is_file()
    assert any("changed since its snapshot" in k for k in rep["kept"]), rep["kept"]


# ── the job and the router ───────────────────────────────────────────────────
@pytest.mark.parametrize("with_run_root", [False, True])
def test_the_hourly_job_runs_the_session_sweep(tmp_path, monkeypatch, with_run_root):
    from core import build_workspace, session_worktree_sweep
    from jobs.handlers import worktree_sweep
    from scripts import session_worktree as sw
    monkeypatch.setattr(build_workspace, "reconcile",
                        lambda ws: {"removed": [], "kept": [], "failed": [], "errors": []})
    monkeypatch.setattr(session_worktree_sweep, "held_session_keys", lambda: set())
    if with_run_root:
        (tmp_path / "runs").mkdir()
    root = sw.root()
    root.mkdir(parents=True)
    (root / "old.log").write_text("x\n")
    old = time.time() - 2 * DAY
    os.utime(root / "old.log", (old, old))
    out = worktree_sweep.run_worktree_sweep()
    assert out["session_quarantined"] == 1 and out["status"] == "success", out


def test_held_session_keys_names_every_unit_the_router_holds(monkeypatch):
    from types import SimpleNamespace

    from core import session_registry
    from core.app_session_id import session_key
    from core.session_worktree_sweep import held_session_keys
    router = SimpleNamespace(list_units=lambda: [SimpleNamespace(session_id=SID),
                                                 SimpleNamespace(session_id="other")])
    monkeypatch.setattr(session_registry, "session_router", router)
    assert held_session_keys() == {session_key(SID), session_key("other")}
    monkeypatch.setattr(session_registry, "session_router", None)
    assert held_session_keys() is None


# ── owners that cannot be read, links, budgets, failures (review round 1) ─────
def test_a_worktree_without_a_session_key_waits_30_idle_days(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    monkeypatch.delenv("SWARM_APP_SESSION_ID")
    wt, branch = _wt(repo, "nokey")
    assert branch == "session/nokey"
    _commit(wt, "a.py", "a = 2\n", "work")
    _g(repo, "merge", "--ff-only", "-q", branch)
    rep = _sweep(keys=frozenset({_key()}), now=time.time() + 2 * DAY)
    assert rep["removed"] == [] and wt.is_dir(), rep
    assert any("owner cannot be told" in k for k in rep["kept"]), rep["kept"]
    rep = _sweep(keys=frozenset({_key()}), now=time.time() + 31 * DAY)
    assert [r["worktree"] for r in rep["removed"]] == ["nokey/proj"], rep


def test_a_detached_worktree_whose_owner_may_be_held_waits_30_idle_days(tmp_path):
    repo, wt, branch, tip = _landed_wt(tmp_path, "det")
    _g(wt, "checkout", "-q", "--detach")
    rep = _sweep(keys=frozenset({_key()}), now=time.time() + 2 * DAY)
    assert rep["removed"] == [] and wt.is_dir(), rep
    rep = _sweep(keys=frozenset({_key()}), now=time.time() + 31 * DAY)
    assert [r["worktree"] for r in rep["removed"]] == ["det/proj"], rep
    assert "branch_deleted" not in rep["removed"][0]
    assert branch in _g(repo, "branch", "--list")       # a branch it was not on stays


def test_held_session_keys_counts_sessions_restored_after_a_restart(monkeypatch):
    from types import SimpleNamespace

    from core import session_registry
    from core.app_session_id import session_key
    from core.session_worktree_sweep import held_session_keys
    router = SimpleNamespace(list_units=lambda: [], _persisted_sdk_ids={SID: "sdk-1"})
    monkeypatch.setattr(session_registry, "session_router", router)
    assert held_session_keys() == {session_key(SID)}


def test_the_per_round_limit_counts_only_worktrees_that_reach_the_git_judgment(tmp_path):
    repo, wt1, b1, _ = _landed_wt(tmp_path, "w1")
    _g(wt1, "checkout", "-q", "-b", "other")             # never judged further
    wt2, b2 = _wt(repo, "w2")
    old = time.time() - 2 * DAY
    g = Path(_g(wt1, "rev-parse", "--absolute-git-dir").strip())
    for f in ("index", "logs/HEAD"):                    # w1 is the longest idle
        os.utime(g / f, (old - DAY, old - DAY))
    rep = _sweep(now=time.time() + 3 * DAY, limit=1)
    assert [r["worktree"] for r in rep["removed"]] == ["w2/proj"], rep
    assert wt1.is_dir()


def test_links_are_moved_as_links_and_a_linked_quarantine_is_never_used(tmp_path):
    from core import run_worktree as rw
    from scripts import session_worktree as sw
    repo, wt, branch, tip = _landed_wt(tmp_path)
    root = sw.root()
    now = time.time()
    old = now - 40 * DAY
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "inside").mkdir(parents=True)
    (elsewhere / "inside" / "keep.txt").write_text("not ours\n")
    os.symlink(elsewhere, root / "linked")               # a <name> that is a link
    os.utime(root / "linked", (old, old), follow_symlinks=False)
    rep = _sweep(keys=frozenset({_key()}), now=now)
    moved = [n for n in os.listdir(root / ".quarantine") if n.startswith("linked-")]
    assert len(moved) == 1 and os.path.islink(root / ".quarantine" / moved[0]), rep
    assert (elsewhere / "inside" / "keep.txt").is_file()
    # a quarantined link older than 30 days is unlinked; its target stays
    os.rename(root / ".quarantine" / moved[0], root / ".quarantine" / f"linked-{int(old)}")
    rep = _sweep(keys=frozenset({_key()}), now=now)
    assert rep["quarantine_purged"] == [str(root / ".quarantine" / f"linked-{int(old)}")]
    assert (elsewhere / "inside" / "keep.txt").is_file()
    # a .quarantine that is a link is neither filled nor purged
    for q in (root / ".quarantine", rw.wt_root() / ".quarantine"):
        if q.exists():
            os.rmdir(q)
        q.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(elsewhere, q)
    (elsewhere / f"gone-{int(old)}").write_text("x")
    (root / "notes.txt").write_text("x\n")
    os.utime(root / "notes.txt", (old, old))
    rep = _sweep(keys=frozenset({_key()}), now=now)
    assert rep["quarantined"] == [] and rep["quarantine_purged"] == [], rep
    assert (root / "notes.txt").is_file() and (elsewhere / f"gone-{int(old)}").is_file()
    ws = tmp_path / "ws"
    ws.mkdir()
    assert rw.sweep(ws, owner_active=lambda _s: True, now=now)["quarantine_purged"] == []
    assert (elsewhere / f"gone-{int(old)}").is_file()


def test_the_purge_never_deletes_a_quarantined_git_checkout(tmp_path):
    from core import run_worktree as rw
    from scripts import session_worktree as sw
    now = time.time()
    stamp = int(now - 40 * DAY)
    for root in (sw.root(), rw.wt_root()):
        d = root / ".quarantine" / f"run_x-{stamp}" / "proj"
        d.mkdir(parents=True)
        (d / ".git").write_text("gitdir: /moved/away\n")
        (d / "edit.py").write_text("the only copy\n")
    deep = sw.root() / ".quarantine" / f"logs-{stamp}" / "a" / "b" / "c" / "d" / "clone"
    deep.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(deep)], check=True)  # a clone far down
    _sweep(now=now)
    assert (deep / ".git").is_dir()
    ws = tmp_path / "ws"
    ws.mkdir()
    run_rep = rw.sweep(ws, owner_active=lambda _s: True, now=now)
    assert run_rep["quarantine_purged"] == [] and any("git checkout" in k for k in run_rep["kept"])
    for root in (sw.root(), rw.wt_root()):
        assert (root / ".quarantine" / f"run_x-{stamp}" / "proj" / "edit.py").is_file()


def test_a_failing_ref_delete_is_an_error_of_that_ref_not_of_the_round(tmp_path, monkeypatch):
    from core import run_worktree as rw
    from scripts import session_worktree as sw
    repo, wt, branch, tip = _landed_wt(tmp_path)
    head = _g(repo, "rev-parse", "HEAD").strip()
    now = time.time() + 2 * DAY
    sw.preserve(repo, head, "landed", "old", "proj", now=now - 40 * DAY)
    real = rw.git

    def slow_delete(cwd, *args, **kw):
        if args[:2] == ("update-ref", "-d") and "/landed/" in args[2] and "old-proj" in args[2]:
            raise rw.WorktreeError("git_timeout", "git update-ref timed out after 60s")
        return real(cwd, *args, **kw)
    monkeypatch.setattr(rw, "git", slow_delete)
    rep = _sweep(now=now)
    assert [r["worktree"] for r in rep["removed"]] == ["w1/proj"], rep
    assert any("timed out" in e for e in rep["errors"]), rep["errors"]
    assert str(Path(os.path.realpath(repo))) in sw.recorded_repos()   # tried again next round


def test_the_startup_sweep_runs_off_the_default_thread_pool():
    """Minutes of git at daemon start (bundles, the session worktrees' landed checks) go
    to the nav_action pool, never asyncio.to_thread's default pool /health shares."""
    import ast
    tree = ast.parse((Path(__file__).resolve().parents[1] / "main.py").read_text())
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.AsyncFunctionDef) and n.name == "_startup_worktree_sweep")
    calls = {getattr(c.func, "id", None) or getattr(c.func, "attr", None)
             for c in ast.walk(fn) if isinstance(c, ast.Call)}
    assert "run_nav_action" in calls and "to_thread" not in calls


def test_a_worktree_reached_through_a_link_is_never_judged(tmp_path):
    """_scan never hands _judge a path through a link (the root is resolved, links are
    moved as links); _judge refuses one anyway, since git would be asked to remove a
    worktree by a path that is not its own."""
    from core import session_worktree_sweep as sws
    from scripts import session_worktree as sw
    repo, wt, branch, tip = _landed_wt(tmp_path)
    link = tmp_path / "via-link"
    os.symlink(sw.root(), link)
    report = {"removed": [], "kept": [], "quarantined": [], "errors": []}
    sws._judge(link / "w1" / "proj", link, frozenset(), time.time() + 2 * DAY, report, set(), [5])
    assert report["removed"] == [] and wt.is_dir(), report
    assert any("crosses a link" in k for k in report["kept"]), report["kept"]


def _remove_tree(top):
    """Bottom-up removal with an explicit stack (a tree deeper than the stack allows)."""
    order, stack = [], [str(top)]
    while stack:
        d = stack.pop()
        order.append(d)
        with os.scandir(d) as it:
            for e in it:
                if e.is_dir(follow_symlinks=False):
                    stack.append(e.path)
                else:
                    os.unlink(e.path)
    for d in reversed(order):
        os.rmdir(d)


def test_the_purge_keeps_a_folder_it_cannot_read_and_survives_any_depth(tmp_path):
    from core import run_worktree as rw
    from scripts import session_worktree as sw
    repo = _repo(tmp_path)
    head = _g(repo, "rev-parse", "HEAD").strip()
    now = time.time()
    stamp = int(now - 40 * DAY)
    sw.preserve(repo, head, "landed", "old", "proj", now=now - 40 * DAY)
    q = sw.root() / ".quarantine"
    locked = q / f"locked-{stamp}" / "sub"
    (locked / "checkout").mkdir(parents=True)
    (locked / "checkout" / ".git").mkdir()
    os.chmod(locked, 0)
    deep = q / f"deep-{stamp}"
    cur = str(deep)
    os.makedirs(cur)
    # deeper than the recursion limit; the limit is lowered so the path stays within
    # every platform's path length (macOS: 1024 bytes)
    limit = sys.getrecursionlimit()
    depth = 300
    for _ in range(depth):
        cur = os.path.join(cur, "d")
        os.mkdir(cur)
    sys.setrecursionlimit(depth - 100)
    try:
        rep = _sweep(now=now)
        sys.setrecursionlimit(limit)
        assert (q / f"locked-{stamp}").is_dir()
        assert any(k.startswith(str(q / f"locked-{stamp}")) for k in rep["kept"]), rep["kept"]
        # the round went on past the deep folder: the expired ref was still purged
        assert len(rep["refs_purged"]) == 1, rep
        assert str(deep) in rep["quarantine_purged"] or any(str(deep) in e for e in rep["errors"])
    finally:
        sys.setrecursionlimit(limit)
        os.chmod(locked, 0o755)
        if deep.exists():
            _remove_tree(deep)
    assert rw._holds_git(q / f"locked-{stamp}")
