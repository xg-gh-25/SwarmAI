"""Acceptance tests for the "discards another session's uncommitted work" rule of
dangerous_command_gate (replaces the history-rewrite rule).

What git can lose: a ref move (rebase, amend, reset to another commit, branch -f,
update-ref) keeps the old commits in the reflog, so it is recoverable. Discarding the
working tree (reset --hard/--merge, checkout -f / -- <path>, restore, switch
--discard-changes, clean -f, worktree remove --force) is not. The gate asks only when
such a discard runs in a repo where ANOTHER session wrote files that git still reports
as uncommitted (shared_checkout.sibling_uncommitted, the file tracker's facts).
That rule now applies only to a discard that may run elsewhere than the session's
directory (cd, -C, GIT_DIR=, a variable assignment, a shell body, clean -x, worktree
remove): a discard run right in the session's directory is saved first (the whole
repository, refs/swarm-preserved/) and allowed (tests/test_discard_preserve.py), so
the shapes below are checked through a ``cd`` too.

Methodology: real git repos under tmp_path (main checkout + a linked worktree), a fake
session router holding hook contexts with ``_files_written``, the real gate. The
approval wait is faked to "deny", so an ask shows up as a deny result.

Invariants:
  - the commands that prompted on 2026-10-24/25 (commit + rebase + ff-merge in a
    linked worktree, reset --hard in it) approve while a sibling has uncommitted
    edits in the main checkout;
  - a discard where the sibling's uncommitted files are → saved first in the session's
    directory, asked when it is reached through cd / -C;
  - this session's own uncommitted files, a sibling's committed files, no sibling → approve;
  - a discard whose directory cannot be followed → judged against every repo a
    sibling wrote in; git failing → ask.

Since design 2026-12-16-approval-model-redesign (§3.2, §4) a session's git and rm run
through exec-time shims (core/exec_shims; tests/test_approval_model_invariants.py), and
these tests drive the gate's TEXT FALLBACK: a session without the shims (the hook context
here has no ``exec_shims.CONTEXT_KEY``), or a call that bypasses them. That fallback asks
nobody: where a test name or comment below says "asked", the command is now STOPPED,
refused with the way through (``_asked`` checks a deny), never put to the person.
"""
from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest

from core import repo_guidance as rg
from core import shared_checkout as sc

ME, SIB = "sess-me", "sess-sib"


def _g(cwd, *a):
    return subprocess.run(["git", "-C", str(cwd), *a], check=True, capture_output=True,
                          text=True).stdout


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    sc._dirty_cache.clear()
    rg._root_cache.clear()
    # Where the repos live must not matter: a user's checkout is not under a temp dir,
    # so the test's own temp dir must not read as one either (run with --basetemp
    # outside /tmp, e.g. under $KIROCREW_SCRATCH).
    import tempfile
    monkeypatch.setattr(tempfile, "tempdir", "/nonexistent-temp-root")
    monkeypatch.setattr("core.security_hooks.get_app_data_dir", lambda: tmp_path / "appdata")
    (tmp_path / "appdata").mkdir()
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                 "GIT_COMMITTER_EMAIL": "t@t"}.items():
        monkeypatch.setenv(k, v)


@pytest.fixture
def repos(tmp_path):
    main = tmp_path / "repo"
    main.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(main)], check=True)
    for n in ("a.py", "b.py"):
        (main / n).write_text(n + "\n")
    _g(main, "add", "-A")
    _g(main, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "init")
    wt = tmp_path / "scratch" / "wt-topic"
    _g(main, "worktree", "add", "-q", "-b", "kiro/topic", str(wt), "main")
    return SimpleNamespace(main=main.resolve(), wt=wt.resolve())


@pytest.fixture
def router(monkeypatch):
    """Both the shape shared_checkout reads (_units + _hook_session_context) and the
    one the old rule read (list_units + is_alive), so the old code sees a live sibling."""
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


def _gate(ctx):
    from core.permission_manager import PermissionManager
    from core.security_hooks import create_dangerous_command_gate
    pm = PermissionManager()

    async def _deny(request_id, timeout=300):
        return "deny"
    pm.wait_for_permission_decision = _deny  # type: ignore[method-assign]
    return create_dangerous_command_gate(ctx, ME, pm, enable_human_approval=True)


async def _run(ctx, command, cwd):
    return await _gate(ctx)({"tool_name": "Bash", "cwd": str(cwd),
                             "tool_input": {"command": command}}, "tu-1", None)


def _asked(result) -> bool:
    """The discard was stopped: refused by the gate (a discard is never asked since design
    2026-12-16-approval-model-redesign §4), or denied at its card in an older test."""
    return (result.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny"


def _saved(repo) -> bool:
    return bool(_g(repo, "for-each-ref", "refs/swarm-preserved/").strip())


def _sibling_dirty(router, path, text="edited\n"):
    """A sibling session wrote *path* and left it uncommitted."""
    path.write_text(text)
    router(SIB)["_files_written"].add(str(path.resolve()))


# ── the commands that prompted: worktree flow while a sibling edits main ─────
@pytest.mark.asyncio
@pytest.mark.parametrize("make_cmd", [
    lambda r: (f"cd {r.wt} && echo x > c.py && git add c.py && git commit -qm c "
               f"&& git rebase -q main && git -C {r.main} merge --ff-only kiro/topic"),
    lambda r: f"cd {r.wt} && git reset -q --hard HEAD",
    lambda r: f"git -C {r.wt} reset -q --hard main",
    lambda r: f"cd {r.wt} && git commit -q --amend --allow-empty --no-edit",
])
async def test_worktree_flow_is_not_asked_while_a_sibling_edits_main(repos, router, make_cmd):
    me = router(ME)
    _sibling_dirty(router, repos.main / "a.py")
    assert not _asked(await _run(me, make_cmd(repos), repos.wt))
    assert (repos.main / "a.py").read_text() == "edited\n"


@pytest.mark.asyncio
@pytest.mark.parametrize("cmd", [
    "git rebase main",
    "git commit --amend --no-edit --allow-empty",
    "git reset --soft HEAD",
    "git branch -f other HEAD",
    "git update-ref refs/heads/other HEAD",
    "git checkout main",
    "git restore --staged a.py",
    "git reset -q -- a.py",
    "git clean -n",
])
async def test_a_ref_move_or_non_discard_in_main_is_not_asked(repos, router, cmd):
    me = router(ME)
    _sibling_dirty(router, repos.main / "a.py")
    assert not _asked(await _run(me, cmd, repos.main))


# ── discards that would destroy the sibling's uncommitted file ───────────────
@pytest.mark.asyncio
@pytest.mark.parametrize("cmd", [
    "git reset --hard",
    "git reset --hard HEAD~0",
    "git reset --merge",
    "git checkout -- a.py",
    "git checkout .",
    "git checkout a.py",
    "git checkout -f main",
    "git restore a.py",
    "git restore --staged --worktree a.py",
    "git switch --discard-changes main",
    "echo hi && git reset --hard",
])
async def test_a_discard_over_a_siblings_uncommitted_file_is_saved_or_asked(repos, router,
                                                                          tmp_path, cmd):
    me = router(ME)
    _sibling_dirty(router, repos.main / "a.py")
    # reached through cd: the old rule, asked
    assert _asked(await _run(me, f"cd {repos.main} && {cmd}", tmp_path))
    assert not _saved(repos.main)
    # in the session's directory: saved first, not asked
    assert not _asked(await _run(me, cmd, repos.main))
    assert _saved(repos.main)


@pytest.mark.asyncio
async def test_a_discard_in_a_shell_body_is_asked(repos, router):
    me = router(ME)
    _sibling_dirty(router, repos.main / "a.py")
    assert _asked(await _run(me, "bash <<'EOF'\ngit reset --hard\nEOF", repos.main))
    assert not _saved(repos.main)


@pytest.mark.asyncio
async def test_clean_over_a_siblings_new_untracked_file_is_saved_or_asked(repos, router,
                                                                         tmp_path):
    me = router(ME)
    _sibling_dirty(router, repos.main / "new.py")
    assert _asked(await _run(me, f"git -C {repos.main} clean -fd", tmp_path))
    assert not _asked(await _run(me, "git clean -fd", repos.main))
    assert _saved(repos.main)


@pytest.mark.asyncio
async def test_worktree_remove_force_over_a_siblings_edit_is_asked(repos, router, tmp_path):
    me = router(ME)
    _sibling_dirty(router, repos.wt / "a.py")
    assert _asked(await _run(me, f"git worktree remove --force {repos.wt}", repos.main))
    # the sibling's edit is in the worktree, not in main: discarding main is fine
    assert not _asked(await _run(me, "git reset --hard", repos.main))


@pytest.mark.asyncio
async def test_a_discard_from_another_directory_is_judged_where_it_runs(repos, router, tmp_path):
    me = router(ME)
    _sibling_dirty(router, repos.main / "a.py")
    assert _asked(await _run(me, f"git -C {repos.main} reset --hard", tmp_path))
    assert _asked(await _run(me, f"cd {repos.main} && git reset --hard", tmp_path))


# ── nothing of anyone else's at stake ────────────────────────────────────────
@pytest.mark.asyncio
async def test_own_uncommitted_files_are_not_asked(repos, router):
    me = router(ME)
    router(SIB)
    (repos.main / "a.py").write_text("mine\n")
    me["_files_written"].add(str((repos.main / "a.py").resolve()))
    assert not _asked(await _run(me, "git reset --hard", repos.main))


@pytest.mark.asyncio
async def test_a_siblings_committed_file_is_not_asked(repos, router):
    me = router(ME)
    _sibling_dirty(router, repos.main / "a.py")
    _g(repos.main, "-c", "core.hooksPath=/dev/null", "commit", "-qam", "sib")
    assert not _asked(await _run(me, "git reset --hard", repos.main))


@pytest.mark.asyncio
async def test_a_solo_session_is_not_asked(repos, router):
    me = router(ME)
    (repos.main / "a.py").write_text("hand edit\n")
    assert not _asked(await _run(me, "git reset --hard", repos.main))


# ── cannot tell ──────────────────────────────────────────────────────────────
@pytest.mark.asyncio
@pytest.mark.parametrize("cmd", [
    "cd $X && git reset --hard",
    'eval "cd $X" && git reset --hard',
    "GIT_DIR=/elsewhere/.git git reset --hard",
    "env -C /elsewhere git reset --hard",
    "git --git-dir=/elsewhere/.git reset --hard",
    'git reset --hard "unbalanced',
])
async def test_an_unfollowed_discard_is_judged_against_every_sibling_repo(repos, router,
                                                                          tmp_path, cmd):
    me = router(ME)
    assert not _asked(await _run(me, cmd, tmp_path))      # no sibling edits anywhere
    _sibling_dirty(router, repos.main / "a.py")
    assert _asked(await _run(me, cmd, tmp_path))


@pytest.mark.asyncio
async def test_git_failing_is_asked(repos, router, monkeypatch):
    me = router(ME)
    _sibling_dirty(router, repos.main / "a.py")
    monkeypatch.setattr(sc, "_git_status", lambda root, rels: None)
    assert _asked(await _run(me, f"git -C {repos.main} reset --hard", repos.main))
    # the inject-only note treats the same failure as "nothing to say"
    assert sc.sibling_uncommitted(str(repos.main), me) == []


# ── expert review round 1 (2026-10-25): shapes the classifier missed ─────────
# The discard parser had its own wrapper list and never opened `sh -c` / `eval`
# bodies; it now goes through the shared normalizer (_unwrap_program,
# _inner_shell_scripts) the other command predicates use.
@pytest.mark.asyncio
@pytest.mark.parametrize("cmd", [
    "sh -c 'git reset --hard'",
    "bash -lc 'cd . && git checkout -- a.py'",
    "eval 'git reset --hard'",
])
async def test_review_round1_discard_shapes_are_asked(repos, router, cmd):
    me = router(ME)
    _sibling_dirty(router, repos.main / "a.py")
    assert _asked(await _run(me, cmd, repos.main))


@pytest.mark.asyncio
@pytest.mark.parametrize("cmd", [
    "timeout 30 git reset --hard",
    "/usr/bin/git reset --hard",
    "git switch -fq main",
    "git checkout '*.py'",
    "git checkout ':(top)a.py'",
])
async def test_review_round1_discard_shapes_are_saved_first(repos, router, tmp_path, cmd):
    """Still seen as discards: saved in the session's directory, asked through cd."""
    me = router(ME)
    _sibling_dirty(router, repos.main / "a.py")
    assert _asked(await _run(me, f"cd {repos.main} && {cmd}", tmp_path))
    assert not _asked(await _run(me, cmd, repos.main))
    assert _saved(repos.main)


@pytest.mark.asyncio
async def test_worktree_remove_with_clustered_force_is_asked(repos, router):
    me = router(ME)
    _sibling_dirty(router, repos.wt / "a.py")
    assert _asked(await _run(me, f"git worktree remove -ff {repos.wt}", repos.main))


@pytest.mark.asyncio
async def test_a_foreign_work_discard_is_refused_every_time_never_asked(repos, router):
    """A discard over another session's uncommitted work is refused, with the session and
    its files named, each time it runs; nobody is asked (design 2026-12-16 §4)."""
    from core.permission_manager import PermissionManager
    from core.security_hooks import create_dangerous_command_gate
    me = router(ME)
    _sibling_dirty(router, repos.main / "a.py")
    pm = PermissionManager()
    asked = []

    async def _answer(request_id, timeout=300):
        asked.append(request_id)
        return "approve"
    pm.wait_for_permission_decision = _answer  # type: ignore[method-assign]
    gate = create_dangerous_command_gate(me, ME, pm, enable_human_approval=True)
    call = {"tool_name": "Bash", "cwd": str(repos.main),
            "tool_input": {"command": f"git -C {repos.main} reset --hard"}}
    for tu in ("tu-1", "tu-2"):
        result = await gate(call, tu, None)
        assert _asked(result)
        reason = result["hookSpecificOutput"]["permissionDecisionReason"]
        assert "a.py" in reason and "discard_foreign_uncommitted" in reason
    assert asked == []


@pytest.mark.asyncio
async def test_the_discard_check_runs_on_its_own_pool(repos, router, monkeypatch):
    """Not on the 'gate' pool every other tool-call judgment waits on."""
    from core import executors
    seen = []
    real = executors.run_in

    async def _spy(name, fn, *a, **k):
        seen.append(name)
        return await real(name, fn, *a, **k)
    monkeypatch.setattr(executors, "run_in", _spy)
    me = router(ME)
    _sibling_dirty(router, repos.main / "a.py")
    assert _asked(await _run(me, f"git -C {repos.main} reset --hard", repos.main))
    assert "discard" in seen and "gate" not in seen


def test_the_discard_check_stops_at_its_deadline(repos, router):
    """Past the deadline it stops scanning repos and reports 'cannot tell' rather than
    leaving uncancellable git work running after the gate gave up."""
    from core.security_hooks import _foreign_uncommitted
    me = router(ME)
    _sibling_dirty(router, repos.main / "a.py")
    with pytest.raises(sc.GitUnknown):
        _foreign_uncommitted([str(repos.main)], me, deadline=0.0)


# ── clean -x / -X also deletes ignored files: a sibling's ignored files count ────────
@pytest.mark.asyncio
@pytest.mark.parametrize("cmd", ["git clean -fdx", "git clean -fX", "git clean -f -d -x"])
async def test_clean_x_over_a_siblings_excluded_large_new_file_is_asked(repos, router,
                                                                        tmp_path, cmd):
    """A large new file core/workspace_git kept out of the history is ignored by git; a
    clean -x would delete it, so the gate still asks (design 2026-12-16-host-disk-growth
    §2.1, review finding: the guard must not lose sight of it)."""
    from core.workspace_git import exclude_large_new
    me = router(ME)
    big = repos.main / "render.mp4"
    with open(big, "wb") as f:
        f.truncate(30 * 1024 * 1024)
    router(SIB)["_files_written"].add(str(big.resolve()))
    assert exclude_large_new(repos.main)                      # now ignored by git
    assert _asked(await _run(me, f"cd {repos.main} && {cmd}", tmp_path))
    assert _asked(await _run(me, cmd, repos.main))           # -x is never saved first
    assert big.exists()


@pytest.mark.asyncio
async def test_clean_x_over_a_siblings_file_in_an_ignored_dir_is_asked(repos, router, tmp_path):
    me = router(ME)
    (repos.main / ".gitignore").write_text("Projects/\n")
    (repos.main / "Projects" / "p").mkdir(parents=True)
    _sibling_dirty(router, repos.main / "Projects" / "p" / "notes.md")
    assert _asked(await _run(me, f"cd {repos.main} && git clean -fdx", tmp_path))
    # without -x the ignored file is not deleted: nothing of the sibling's is at stake
    assert not _asked(await _run(me, f"cd {repos.main} && git clean -fd -e .gitignore", tmp_path))


@pytest.mark.asyncio
@pytest.mark.parametrize("cmd", ['git clean -fd"x"', "git clean -fd'x'", "git clean -fd\\x",
                                 "git clean -fd $FLAG", "git clean -f{d,x}",
                                 "git clean -fd -{x,}", "git clean -f{,x}d", "git clean -fd -[x]",
                                 "git clean -fd `echo -x`"])
async def test_a_quoted_or_expanded_clean_x_is_not_taken_for_a_plain_clean(repos, router, cmd):
    """The shell builds `-x` (removing quotes, expanding braces, globs, variables): any
    word that is not plain counts as -x, so the command is neither saved-first-and-allowed
    (the save does not keep ignored files) nor let past the foreign-work check."""
    from core.workspace_git import exclude_large_new
    me = router(ME)
    big = repos.main / "render.mp4"
    with open(big, "wb") as f:
        f.truncate(30 * 1024 * 1024)
    router(SIB)["_files_written"].add(str(big.resolve()))
    assert exclude_large_new(repos.main)
    assert _asked(await _run(me, cmd, repos.main))
    assert not _saved(repos.main)


@pytest.mark.parametrize("cmd,want", [
    ("git clean -fd", False), ("git clean -fd -e build/ && git status", False),
    ("git clean -fdx", True), ("git clean -n -X", True), ('git clean -fd "x"', True),
    ("git status", False)])
def test_cleans_ignored_is_plain_words_or_yes(cmd, want):
    from core.security_hooks import _cleans_ignored
    assert _cleans_ignored(cmd) is want
