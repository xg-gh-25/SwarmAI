"""dangerous_command_gate: a git discard run in the session's own directory is saved
first and allowed; anything that could make it run elsewhere keeps the old prompt.

Real git repositories under tmp_path, a fake session router (a sibling session with
uncommitted work: the case that used to be asked), the real gate and core.preserve.
The approval wait is faked to "deny", so an ask shows up as a deny.

Invariants:
  - git checkout -- f / git restore f / git reset --hard / git clean -fd /
    git stash drop / clear, in the session's directory → not asked, and BEFORE the
    command runs the whole repository's uncommitted state (unstaged, staged,
    untracked; or every stash entry) is under refs/swarm-preserved/; after the
    command, restore brings every file (or stash entry) back; the agent is told how;
  - a command with cd, pushd, -C, --git-dir, --work-tree, GIT_DIR=, GIT_WORK_TREE= or
    a variable assignment, git clean -x / -ff, --recurse-submodules, a shell body →
    the old path: asked over a sibling's uncommitted work, nothing saved;
  - a save that fails → the old path too (never stricter than it), and the agent is
    told the discard was not saved first; the failure is logged;
  - a discard chained with a command another rule asks about (a store rm, a force
    push, a reserved action) is asked or denied under that rule, nothing saved;
  - the preserved decision is logged with source "gate", prompted false.

Since design 2026-12-16-approval-model-redesign (§3.2, §4) a session's git and rm run
through exec-time shims (core/exec_shims; tests/test_approval_model_invariants.py), and
these tests drive the gate's TEXT FALLBACK: a session without the shims (the hook context
here has no ``exec_shims.CONTEXT_KEY``), or a call that bypasses them. That fallback asks
nobody: where a test name or comment below says "asked", the command is now STOPPED,
refused with the way through (``_asked`` checks a deny), never put to the person.
"""
from __future__ import annotations

import json
import re
import subprocess
import time
from types import SimpleNamespace

import pytest

from core import preserve
from core import repo_guidance as rg
from core import shared_checkout as sc

ME, SIB = "sess-me", "sess-sib"


def _g(cwd, *a):
    return subprocess.run(["git", "-C", str(cwd), "-c", "core.hooksPath=/dev/null", *a],
                          check=True, capture_output=True, text=True).stdout


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    sc._dirty_cache.clear()
    rg._root_cache.clear()
    import tempfile
    monkeypatch.setattr(tempfile, "tempdir", "/nonexistent-temp-root")
    monkeypatch.setattr("core.security_hooks.get_app_data_dir", lambda: tmp_path / "appdata")
    (tmp_path / "appdata").mkdir()
    monkeypatch.setenv("SWARM_PRESERVE_DIR", str(tmp_path / "store"))
    monkeypatch.setenv("SWARM_GATE_LOG", str(tmp_path / "gate.jsonl"))
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                 "GIT_COMMITTER_EMAIL": "t@t"}.items():
        monkeypatch.setenv(k, v)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(r)], check=True)
    for n in ("a.py", "b.py"):
        (r / n).write_text(n + "\n")
    _g(r, "add", "-A")
    _g(r, "commit", "-qm", "init")
    return r.resolve()


@pytest.fixture
def router(monkeypatch):
    from core import session_registry
    units = {}

    def add(sid):
        ctx = {"sdk_session_id": sid, "_files_written": set()}
        units[sid] = SimpleNamespace(_hook_session_context=ctx, session_id=sid, is_alive=True)
        return ctx
    monkeypatch.setattr(session_registry, "session_router",
                        SimpleNamespace(_units=units, list_units=lambda: list(units.values())),
                        raising=False)
    return add


def _dirty(router, repo):
    """Mine: an unstaged edit, a staged edit; a sibling's: an uncommitted edit and a new
    untracked file (what made these discards ask before)."""
    (repo / "a.py").write_text("my unstaged edit\n")
    (repo / "b.py").write_text("my staged edit\n")
    _g(repo, "add", "b.py")
    sib = router(SIB)
    (repo / "sib.py").write_text("sibling's new file\n")
    sib["_files_written"].add(str(repo / "sib.py"))
    (repo / "a.py").write_text("my unstaged edit\n")


async def _run(ctx, command, cwd):
    from core.permission_manager import PermissionManager
    from core.security_hooks import create_dangerous_command_gate
    pm = PermissionManager()

    async def _deny(request_id, timeout=300):
        return "deny"
    pm.wait_for_permission_decision = _deny  # type: ignore[method-assign]
    gate = create_dangerous_command_gate(ctx, ME, pm, enable_human_approval=True)
    return await gate({"tool_name": "Bash", "cwd": str(cwd),
                       "tool_input": {"command": command}}, "tu-1", None)


def _asked(result) -> bool:
    return (result.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny"


def _note(result) -> str:
    return (result.get("hookSpecificOutput") or {}).get("additionalContext") or ""


def _refs(repo) -> list:
    return _g(repo, "for-each-ref", "--format=%(refname)", preserve.REF_PREFIX).split()


def _entry_ids(note: str) -> list:
    return re.findall(r"core\.preserve restore ([0-9A-Za-z-]+)`", note)


def _rows(tmp_path, timeout=5.0):
    log = tmp_path / "gate.jsonl"
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if log.exists() and log.read_text().strip():
            return [json.loads(x) for x in log.read_text().splitlines()]
        time.sleep(0.05)
    return []


# ── saved first, not asked ───────────────────────────────────────────────────
@pytest.mark.asyncio
@pytest.mark.parametrize("cmd", [
    "git checkout -- a.py",
    "git restore a.py",
    "git reset --hard",
    "git clean -fd",
])
async def test_a_discard_in_the_session_dir_is_saved_first_and_not_asked(
        repo, router, tmp_path, cmd):
    me = router(ME)
    _dirty(router, repo)
    result = await _run(me, cmd, repo)
    assert not _asked(result) and result["decision"] == "approve"
    # saved BEFORE the command: the ref exists now, holding the whole repo's state
    refs = _refs(repo)
    assert len(refs) == 1 and refs[0] in _note(result)
    assert set(_g(repo, "stash", "show", "--include-untracked", "--name-only",
                  refs[0]).split()) == {"a.py", "b.py", "sib.py"}
    # the command runs; then the restore the agent was told brings everything back
    subprocess.run(cmd, shell=True, cwd=repo, check=True, capture_output=True)
    ids = _entry_ids(_note(result))
    assert len(ids) == 1
    preserve.restore(ids[0])
    assert (repo / "a.py").read_text() == "my unstaged edit\n"
    assert (repo / "b.py").read_text() == "my staged edit\n"
    assert (repo / "sib.py").read_text() == "sibling's new file\n"
    row = [r for r in _rows(tmp_path) if r["decision"] == "preserved"]
    assert row and row[0]["rule"] == "discard_preserved"
    assert row[0]["source"] == "gate" and row[0]["decided_by"] == "gate"
    assert row[0]["prompted"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("cmd", ["git stash drop", "git stash clear"])
async def test_a_stash_drop_is_saved_first_and_not_asked(repo, router, cmd):
    me = router(ME)
    (repo / "a.py").write_text("one\n")
    _g(repo, "stash", "push", "-qm", "one")
    (repo / "a.py").write_text("two\n")
    _g(repo, "stash", "push", "-qm", "two")
    before = _g(repo, "stash", "list", "--format=%H").split()
    result = await _run(me, cmd, repo)
    assert not _asked(result)
    assert sorted(_g(repo, "rev-parse", *_refs(repo)).split()) == sorted(before)
    subprocess.run(cmd, shell=True, cwd=repo, check=True, capture_output=True)
    preserve.restore(_entry_ids(_note(result))[0])
    assert _g(repo, "stash", "list", "--format=%H").split() == before


@pytest.mark.asyncio
async def test_a_clean_repo_is_allowed_with_nothing_saved(repo, router):
    me = router(ME)
    assert await _run(me, "git reset --hard", repo) == {"decision": "approve"}
    assert _refs(repo) == []


# ── the old path: anything that could make it run elsewhere ──────────────────
@pytest.mark.asyncio
@pytest.mark.parametrize("make_cmd", [
    lambda r: f"cd {r} && git reset --hard",
    lambda r: f"pushd {r} && git reset --hard",
    lambda r: f"git -C {r} reset --hard",
    lambda r: f"git --git-dir={r}/.git --work-tree={r} reset --hard",
    lambda r: f"GIT_DIR={r}/.git git reset --hard",
    lambda r: f"GIT_WORK_TREE={r} git checkout -- a.py",
    lambda r: "X=1 git reset --hard",
    lambda r: "X=1; git checkout -- a.py",
    lambda r: "export X=1; git restore a.py",
    lambda r: "printf -v X %s y; git reset --hard",
    lambda r: "git clean -fdx",
    lambda r: "git clean -ffd",
    lambda r: "git clean --force --force -d",
    lambda r: "git reset --hard --recurse-submodules",
    lambda r: f"env -C {r} git reset --hard",
    lambda r: "git -c core.worktree=/elsewhere reset --hard",
    lambda r: "bash <<'EOF'\ngit reset --hard\nEOF",
])
async def test_a_retargeted_discard_keeps_the_old_prompt(repo, router, make_cmd):
    me = router(ME)
    _dirty(router, repo)
    (repo / "a.py").write_text("sibling edit\n")
    router(SIB)["_files_written"].add(str(repo / "a.py"))
    result = await _run(me, make_cmd(repo), repo)
    assert _asked(result)
    assert _refs(repo) == []
    assert "discard_foreign_uncommitted" in result["hookSpecificOutput"][
        "permissionDecisionReason"]


@pytest.mark.asyncio
async def test_a_retargeted_discard_with_nothing_foreign_is_allowed_unsaved(repo, router):
    """The old path unchanged: no other session's work at stake → allowed, as before."""
    me = router(ME)
    (repo / "a.py").write_text("mine\n")
    assert await _run(me, f"cd {repo} && git reset --hard", repo) == {"decision": "approve"}
    assert _refs(repo) == []


@pytest.mark.asyncio
async def test_a_retargeted_stash_drop_is_allowed_unsaved_as_before(repo, router):
    me = router(ME)
    (repo / "a.py").write_text("one\n")
    _g(repo, "stash", "push", "-qm", "one")
    assert await _run(me, f"cd {repo} && git stash drop", repo) == {"decision": "approve"}
    assert _refs(repo) == []


# ── a failed save: the old rule decides, and the agent is told ───────────────
@pytest.mark.asyncio
async def test_a_failed_save_falls_back_to_the_old_rule(repo, router, tmp_path, monkeypatch):
    me = router(ME)
    _dirty(router, repo)

    def boom(*a, **k):
        raise preserve.PreserveError("disk full")
    monkeypatch.setattr(preserve, "preserve_git_worktree", boom)
    # a sibling's uncommitted work is at stake: asked, as the old rule did
    result = await _run(me, "git reset --hard", repo)
    assert _asked(result)
    reason = result["hookSpecificOutput"]["permissionDecisionReason"]
    assert "discard_foreign_uncommitted" in reason and "saving them first failed" in reason
    rows = [r for r in _rows(tmp_path) if r["decision"] == "unpreserved"]
    assert rows and rows[0]["rule"] == "discard_not_preserved" and rows[0]["prompted"] is False


@pytest.mark.asyncio
async def test_a_failed_save_with_nothing_foreign_is_allowed_and_said(repo, router,
                                                                     monkeypatch):
    me = router(ME)
    (repo / "a.py").write_text("mine\n")

    def boom(*a, **k):
        raise preserve.PreserveError("disk full")
    monkeypatch.setattr(preserve, "preserve_git_worktree", boom)
    result = await _run(me, "git reset --hard", repo)
    assert not _asked(result) and result["decision"] == "approve"
    assert "could not save" in _note(result) and "disk full" in _note(result)


@pytest.mark.asyncio
async def test_a_repo_without_a_commit_is_saved_like_any_other(tmp_path, router):
    """No commit yet is a state the save keeps (its base is the empty tree), so the
    discard is saved first and allowed, as in a repository with commits, a sibling's
    file included: the save holds it, so nothing of anyone's is lost."""
    me = router(ME)
    r = tmp_path / "fresh"
    subprocess.run(["git", "init", "-q", str(r)], check=True)
    (r / "work.txt").write_text("unsaved\n")
    router(SIB)["_files_written"].add(str((r / "work.txt").resolve()))
    sc._dirty_cache.clear()
    result = await _run(me, "git clean -fd", r)
    assert not _asked(result)
    assert "SwarmAI saved" in _note(result) and "core.preserve restore" in _note(result)
    ref = _g(r, "for-each-ref", "--format=%(objectname)", "refs/swarm-preserved/").split()[0]
    assert _g(r, "show", f"{ref}^3:work.txt") == "unsaved\n"


# ── the save never runs ahead of another rule ────────────────────────────────
@pytest.mark.asyncio
@pytest.mark.parametrize("tail, rule", [
    ("rm -rf Projects/X", "store_root"),
    ("git push --force origin main", "irreversible_external"),
])
async def test_a_discard_chained_with_another_rule_is_asked_unsaved(repo, router, tmp_path,
                                                                   monkeypatch, tail, rule):
    home = tmp_path / "home"
    store = home / ".swarm-ai" / "SwarmWS" / "Projects" / "X"
    store.mkdir(parents=True)
    (store / "y").write_text("y")
    monkeypatch.setenv("HOME", str(home))
    me = router(ME)
    _dirty(router, repo)
    result = await _run(me, "git reset --hard && " + tail.format(store=store), repo)
    assert _asked(result)
    assert f"[rule: {rule}]" in result["hookSpecificOutput"]["permissionDecisionReason"]
    assert _refs(repo) == []


@pytest.mark.asyncio
async def test_a_discard_chained_with_a_reserved_action_is_denied_unsaved(repo, router,
                                                                         monkeypatch):
    import core.project_agent_session as pas

    async def _pin(ctx):
        return {"reserved": ["push"], "broken": False}
    monkeypatch.setattr(pas, "current_pin", _pin)
    me = router(ME)
    _dirty(router, repo)
    result = await _run(me, "git reset --hard && git push origin main", repo)
    assert _asked(result)
    assert "reserved" in result["hookSpecificOutput"]["permissionDecisionReason"]
    assert _refs(repo) == []


@pytest.mark.asyncio
async def test_find_execdir_discard_is_not_saved(repo, router):
    """A discard run by find in each directory it walks: not one the save covers."""
    me = router(ME)
    _dirty(router, repo)
    await _run(me, "find . -name a.py -execdir git checkout -- {} \\;", repo)
    assert _refs(repo) == []


@pytest.mark.asyncio
async def test_the_save_runs_on_the_discard_pool(repo, router, monkeypatch):
    from core import executors
    seen = []
    real = executors.run_in

    async def _spy(name, fn, *a, **k):
        seen.append((name, getattr(fn, "__name__", "")))
        return await real(name, fn, *a, **k)
    monkeypatch.setattr(executors, "run_in", _spy)
    me = router(ME)
    _dirty(router, repo)
    assert not _asked(await _run(me, "git reset --hard", repo))
    assert ("discard", "_preserve_before_discard") in seen


def test_restore_worktree_option_is_not_the_worktree_subcommand():
    from core.security_hooks import _preserve_repo
    import os
    here = os.getcwd()
    assert _preserve_repo("git restore --staged --worktree a.py", here, [here]) == here
    assert _preserve_repo("git worktree remove --force x", here, [here]) is None
    assert _preserve_repo("git clean -fdX", here, [here]) is None
