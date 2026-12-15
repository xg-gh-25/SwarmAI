"""Tests for core.shared_checkout and scripts/session_worktree (design
2026-10-24-swarmai-usable-by-anyone §3.8): native work in a checkout another live
session has uncommitted edits in.

Methodology: real git repos under tmp_path; a fake session router holding hook
contexts (the file tracker's ``_files_written`` is driven through the real
PostToolUse hook). Invariants:
  - another session's written + still-uncommitted file → one note per repo, never a deny;
  - its reads, its committed files, and this session's own edits → no note;
  - a lone session runs no git (no subprocess);
  - session_worktree create → edit+commit → land (ff into the main branch, the other
    session's uncommitted edit untouched) → remove; remove refuses unmerged work.
"""
import asyncio
import json
import os
import subprocess
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from core import repo_guidance as rg
from core import shared_checkout as sc
from core.runtime_hooks import create_file_tracker


def _g(cwd, *a):
    return subprocess.run(["git", "-C", str(cwd), *a], check=True, capture_output=True,
                          text=True).stdout


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    sc._dirty_cache.clear()
    rg._root_cache.clear()
    rg._excluded_cache.clear()
    data = tmp_path / "appdata"
    ws = data / "SwarmWS"
    ws.mkdir(parents=True)
    monkeypatch.setattr("config.get_app_data_dir", lambda: data)
    monkeypatch.setattr("core.project_registry.get_swarmws", lambda: ws)
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                 "GIT_COMMITTER_EMAIL": "t@t"}.items():
        monkeypatch.setenv(k, v)
    yield {"data": data}


@pytest.fixture
def router(monkeypatch):
    units = {}
    from core import session_registry
    monkeypatch.setattr(session_registry, "session_router",
                        SimpleNamespace(_units=units), raising=False)

    def add(sid):
        ctx = {"sdk_session_id": sid}
        units[sid] = SimpleNamespace(_hook_session_context=ctx)
        return ctx
    return add


def _repo(path):
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    (path / "a.py").write_text("a = 1\n")
    (path / "b.py").write_text("b = 1\n")
    _g(path, "add", "-A")
    _g(path, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "init")
    return path


def _track(ctx, tool, **ti):
    hook = create_file_tracker(ctx)
    asyncio.run(hook({"tool_name": tool, "tool_input": ti, "cwd": ti.pop("cwd", "")},
                     None, MagicMock()))


def _note(ctx, event, tool, **ti):
    hook = sc.create_shared_checkout_hook(ctx, event)
    out = asyncio.run(hook({"tool_name": tool, "tool_input": ti, "cwd": ti.pop("cwd", "")},
                           None, MagicMock()))
    assert "permissionDecision" not in json.dumps(out)        # inject-only, never a deny
    return (out.get("hookSpecificOutput") or {}).get("additionalContext", "")


def test_sibling_uncommitted_write_is_noted_once(tmp_path, router):
    repo = _repo(tmp_path / "proj")
    other, me = router("other-session-1"), router("me")
    (repo / "a.py").write_text("a = 2\n")
    _track(other, "Edit", file_path=str(repo / "a.py"))
    text = _note(me, "PostToolUse", "Read", file_path=str(repo / "b.py"))
    assert "Another live session has uncommitted changes" in text
    assert "a.py" in text and "other-se" in text
    assert "scripts.session_worktree create" in text
    assert _note(me, "PreToolUse", "Edit", file_path=str(repo / "b.py")) == ""  # once per repo


def test_reads_committed_files_and_own_edits_are_not_noted(tmp_path, router):
    repo = _repo(tmp_path / "proj")
    other, me = router("other"), router("me")
    _track(other, "Read", file_path=str(repo / "a.py"))            # a read is not a write
    (repo / "b.py").write_text("b = 2\n")
    _track(other, "Write", file_path=str(repo / "b.py"))
    _g(repo, "-c", "core.hooksPath=/dev/null", "commit", "-qam", "other committed")
    (repo / "a.py").write_text("mine\n")
    _track(me, "Edit", file_path=str(repo / "a.py"))               # my own edit
    assert _note(me, "PreToolUse", "Edit", file_path=str(repo / "a.py")) == ""


def test_bash_write_target_counts_and_untracked_new_file(tmp_path, router):
    repo = _repo(tmp_path / "proj")
    other, me = router("other"), router("me")
    _track(other, "Bash", command="echo hi > new.txt", cwd=str(repo))
    (repo / "new.txt").write_text("hi\n")
    assert "new.txt" in _note(me, "PostToolUse", "Bash", command="ls", cwd=str(repo))


def test_lone_session_runs_no_git(tmp_path, router, monkeypatch):
    repo = _repo(tmp_path / "proj")
    me = router("me")
    called = []
    monkeypatch.setattr(sc.subprocess, "run", lambda *a, **k: called.append(a))
    assert _note(me, "PreToolUse", "Edit", file_path=str(repo / "a.py")) == ""
    assert called == []


def test_swarmws_is_skipped(tmp_path, router, _iso):
    ws = _iso["data"] / "SwarmWS"
    subprocess.run(["git", "init", "-q", str(ws)], check=True)
    other, me = router("other"), router("me")
    (ws / "x.md").write_text("x\n")
    _track(other, "Write", file_path=str(ws / "x.md"))
    assert _note(me, "PreToolUse", "Edit", file_path=str(ws / "y.md")) == ""


# ── scripts/session_worktree ─────────────────────────────────────────────────

def _cli(*args):
    from scripts import session_worktree as sw
    import io, contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = sw.main(list(args))
    return rc, json.loads(buf.getvalue())


def test_create_land_remove_keeps_the_other_sessions_edit(tmp_path):
    repo = _repo(tmp_path / "proj")
    (repo / "b.py").write_text("other session, uncommitted\n")     # someone else's edit
    rc, out = _cli("create", str(repo), "--name", "t1")
    assert rc == 0 and out["branch"] == "session/t1" and out["base_branch"] == "main"
    wt = out["path"]
    assert wt.startswith(str(tmp_path / "appdata" / "session-worktrees"))
    assert (open(os.path.join(wt, "b.py")).read() == "b = 1\n")    # not carried over
    with open(os.path.join(wt, "a.py"), "w") as f:
        f.write("a = 3\n")
    rc, out = _cli("land", wt)
    assert rc == 1 and "uncommitted" in out["error"]               # commit first
    _g(wt, "-c", "core.hooksPath=/dev/null", "commit", "-qam", "mine")
    rc, out = _cli("land", wt)
    assert rc == 0, out
    assert (repo / "a.py").read_text() == "a = 3\n"
    assert (repo / "b.py").read_text() == "other session, uncommitted\n"
    rc, out = _cli("remove", wt)
    assert rc == 0 and not os.path.exists(wt)
    assert "session/t1" not in _g(repo, "branch", "--list")


def test_remove_refuses_unmerged_work(tmp_path):
    repo = _repo(tmp_path / "proj")
    rc, out = _cli("create", str(repo), "--name", "t2")
    wt = out["path"]
    with open(os.path.join(wt, "a.py"), "w") as f:
        f.write("unlanded\n")
    _g(wt, "-c", "core.hooksPath=/dev/null", "commit", "-qam", "unlanded")
    rc, out = _cli("remove", wt)
    assert rc == 1 and "not merged" in out["error"] and os.path.exists(wt)


def test_land_refuses_a_squash_that_undoes_the_base(tmp_path):
    """The 2026-10-24 incident: `reset --soft main` from an old tree, then land."""
    repo = _repo(tmp_path / "proj")
    rc, out = _cli("create", str(repo), "--name", "t3")
    wt = out["path"]
    (repo / "b.py").write_text("b = 2  # landed by another session\n")
    _g(repo, "-c", "core.hooksPath=/dev/null", "commit", "-qam", "other session")
    with open(os.path.join(wt, "a.py"), "w") as f:
        f.write("a = 9\n")
    _g(wt, "add", "-A")
    _g(wt, "reset", "-q", "--soft", "main")
    _g(wt, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "squashed")
    rc, out = _cli("land", wt)
    assert rc == 1 and "b.py" in out["error"] and "merge-base" in out["error"]
    assert (repo / "b.py").read_text() == "b = 2  # landed by another session\n"


def _land_with_base_moving(tmp_path, monkeypatch, *, when):
    """Land t4 while another session commits b.py to main at a chosen point.

    when="after_rebase": between our rebase and the revert check.
    when="before_merge": after the revert check, before the ff-only merge.
    """
    from scripts import session_worktree as sw
    repo = _repo(tmp_path / "proj")
    rc, out = _cli("create", str(repo), "--name", "t4")
    wt = out["path"]
    with open(os.path.join(wt, "a.py"), "w") as f:
        f.write("a = 4\n")
    _g(wt, "-c", "core.hooksPath=/dev/null", "commit", "-qam", "mine")
    # main moves before the landing, so it rebases and runs the revert check: a branch
    # that already holds main's tip does neither, and the moves below would never happen
    (repo / "c.py").write_text("c = 1\n")
    _g(repo, "add", "c.py")
    _g(repo, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "main moves first")

    def other_lands():
        (repo / "b.py").write_text("b = 5  # another session\n")
        _g(repo, "-c", "core.hooksPath=/dev/null", "commit", "-qam", "other session")

    real_git, real_check = sw._git, sw.check_no_revert.reverted_paths
    if when == "after_rebase":
        def git(cwd, *args, **kw):
            p = real_git(cwd, *args, **kw)
            if args[:1] == ("rebase",) and p.returncode == 0 and "--abort" not in args:
                other_lands()
            return p
        monkeypatch.setattr(sw, "_git", git)
    else:
        def check(*a, **kw):
            r = real_check(*a, **kw)
            other_lands()
            return r
        monkeypatch.setattr(sw.check_no_revert, "reverted_paths", check)
    return repo, _cli("land", wt)


@pytest.mark.parametrize("when", ["after_rebase", "before_merge"])
def test_land_reports_a_base_that_moved_mid_land_not_a_false_revert(tmp_path, monkeypatch,
                                                                    when):
    """The check and the rebase judge one pinned tip; a later move is named, not merged."""
    repo, (rc, out) = _land_with_base_moving(tmp_path, monkeypatch, when=when)
    assert rc == 1
    assert "moved while landing" in out["error"], out
    assert "puts" not in out["error"]                      # not blamed as our revert
    assert (repo / "a.py").read_text() == "a = 1\n"        # nothing merged
    assert (repo / "b.py").read_text() == "b = 5  # another session\n"


def test_land_and_remove_only_touch_session_worktrees(tmp_path):
    repo = _repo(tmp_path / "proj")
    rc, out = _cli("remove", str(repo))
    assert rc == 1 and "not a session worktree" in out["error"]


# ── a repo that is no longer a git work tree holds nothing to lose (design
#    2026-11-25-approval-prompt-false-positives-r2 §A): sibling sessions create and
#    remove session worktrees all day, and their written paths outlive them ──────────
def _sibling_wrote(router, path):
    router("sess-sib")["_files_written"] = {str(path)}


def test_strict_check_of_a_removed_worktree_reads_clean(tmp_path, router):
    main = _repo(tmp_path / "repo").resolve()
    wt = tmp_path.resolve() / "session-worktrees" / "wt"
    _g(main, "worktree", "add", "-q", "-b", "x", str(wt), "main")
    me = router("sess-me")
    (wt / "a.py").write_text("edited\n")
    _sibling_wrote(router, wt / "a.py")
    assert sc.sibling_uncommitted(str(wt), me, strict=True) == [("sess-sib", ["a.py"])]
    _g(main, "worktree", "remove", "--force", str(wt))
    assert sc.sibling_uncommitted(str(wt), me, strict=True) == []


@pytest.mark.parametrize("dotgit", [None, "gitdir: /nonexistent-swarm-test/.git/worktrees/x\n"])
def test_strict_check_of_a_directory_that_is_no_work_tree_reads_clean(tmp_path, router,
                                                                       dotgit):
    d = tmp_path.resolve() / "left-behind"
    d.mkdir()
    if dotgit is not None:
        (d / ".git").write_text(dotgit)
    (d / "a.py").write_text("x\n")
    me = router("sess-me")
    _sibling_wrote(router, d / "a.py")
    assert sc.sibling_uncommitted(str(d), me, strict=True) == []


def test_strict_git_failure_on_a_live_work_tree_still_raises(tmp_path, router, monkeypatch):
    main = _repo(tmp_path / "repo").resolve()
    me = router("sess-me")
    (main / "a.py").write_text("edited\n")
    _sibling_wrote(router, main / "a.py")
    monkeypatch.setattr(sc, "_git_status", lambda root, rels: None)
    with pytest.raises(sc.GitUnknown):
        sc.sibling_uncommitted(str(main), me, strict=True)
    assert sc.sibling_uncommitted(str(main), me) == []     # the note still fails open
