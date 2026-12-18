"""The workspace's .git/index.lock: removed when no git holds it, never while one does.

Bug (2026-07-24): cleanup skipped removing .git/index.lock whenever `pgrep -f "git.*{ws}"`
matched ANY git process, the claude CLI included (its command line names git and the workspace
path); the lock accumulated, concurrent auto-commit hooks saturated the thread pool and every
chat tab froze. The age-first fix that followed then deleted ANY lock past 300s, which also
took the lock of a person's `git commit` whose message was open in an editor.

Now (core/git_index_lock, the one reader, used by the auto-commit, the context health check
and the backend's start): a lock is held by a git working in the repo, started before the lock
was written, running a command that can take it. With none it is removed at once; one a holder
keeps is kept however old. Only when the process table cannot be read does the 300s age decide.

Methodology: drive the REAL readers against a real temp .git dir + a real lock file with a
forced mtime; monkeypatch ``core.git_index_lock.holders`` to simulate the git processes, or
psutil's process table for the reader itself.
"""
from __future__ import annotations

import os
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from hooks.auto_commit_hook import WorkspaceAutoCommitHook


@pytest.fixture
def ws_with_lock(tmp_path):
    """A workspace with a .git/index.lock; returns (ws_path, lock_file)."""
    ws = tmp_path / "ws"
    (ws / ".git").mkdir(parents=True)
    lock = ws / ".git" / "index.lock"
    lock.write_text("")
    return str(ws), lock


def _set_age(lock: Path, seconds: float) -> None:
    """Force the lock's mtime to `seconds` in the past."""
    t = time.time() - seconds
    os.utime(lock, (t, t))


_HOLDERS = "core.git_index_lock.holders"
_A_GIT = [4242]


def test_an_old_lock_a_git_holds_is_kept(ws_with_lock):
    """`git commit` with its message open in an editor: past 300s, still its lock."""
    ws_path, lock = ws_with_lock
    _set_age(lock, 3600)
    with patch(_HOLDERS, return_value=_A_GIT):
        WorkspaceAutoCommitHook._cleanup_stale_git_lock(ws_path)
    assert lock.exists()


def test_an_old_lock_no_git_holds_is_removed(ws_with_lock):
    ws_path, lock = ws_with_lock
    _set_age(lock, 3600)
    with patch(_HOLDERS, return_value=[]):
        WorkspaceAutoCommitHook._cleanup_stale_git_lock(ws_path)
    assert not lock.exists()


def test_young_lock_kept_when_git_process_running(ws_with_lock):
    """A young lock (<=300s) with a live git process is NOT deleted."""
    ws_path, lock = ws_with_lock
    _set_age(lock, 10)  # fresh — could be a live commit
    with patch(_HOLDERS, return_value=_A_GIT):
        WorkspaceAutoCommitHook._cleanup_stale_git_lock(ws_path)
    assert lock.exists(), "A young lock held by a live git must NOT be deleted"


def test_young_orphan_lock_removed_when_no_git(ws_with_lock):
    """A young lock with NO git process is removed (existing orphan behavior)."""
    ws_path, lock = ws_with_lock
    _set_age(lock, 10)
    with patch(_HOLDERS, return_value=[]):
        WorkspaceAutoCommitHook._cleanup_stale_git_lock(ws_path)
    assert not lock.exists(), "A young orphan lock (no git) must be removed"


def test_an_unreadable_process_table_keeps_a_young_lock(ws_with_lock):
    from core import git_index_lock
    ws_path, lock = ws_with_lock
    _set_age(lock, 10)
    with patch(_HOLDERS, return_value=None):
        assert git_index_lock.release_abandoned(ws_path) is None
    assert lock.exists()
    _set_age(lock, 310)
    with patch(_HOLDERS, return_value=None):
        assert git_index_lock.release_abandoned(ws_path) == "stale"


def test_a_lock_written_again_after_the_judgement_is_kept(ws_with_lock):
    """Two readers judge "orphan" at once: the first removes it, a new git takes the lock,
    the second must not remove that new lock."""
    from core import git_index_lock
    ws_path, lock = ws_with_lock
    _set_age(lock, 10)

    def judge_then_rewrite(repo, written=None):
        lock.unlink()
        lock.write_text("new")            # another git's lock: a new file
        return []
    with patch(_HOLDERS, side_effect=judge_then_rewrite):
        assert git_index_lock.release_abandoned(ws_path) is None
    assert lock.read_text() == "new"


def test_no_lock_is_noop(ws_with_lock):
    """No lock file → no error, no subprocess call."""
    ws_path, lock = ws_with_lock
    lock.unlink()
    with patch("subprocess.run") as run:
        WorkspaceAutoCommitHook._cleanup_stale_git_lock(ws_path)
        run.assert_not_called()


def test_old_lock_deleted_out_from_under_us_is_safe(ws_with_lock):
    """TOCTOU: lock vanishing between age-read and unlink must not raise."""
    ws_path, lock = ws_with_lock
    _set_age(lock, 310)
    # Delete the lock during the getmtime/remove window by having the removal
    # already be gone: simulate via a race where unlink target is missing.
    real_remove = os.remove

    def _racing_remove(p):
        # Simulate another process already removed it.
        raise FileNotFoundError(p)

    with patch("os.remove", side_effect=_racing_remove):
        # Must swallow the error, not crash the hook.
        WorkspaceAutoCommitHook._cleanup_stale_git_lock(ws_path)


def test_a_claude_cli_naming_git_and_the_workspace_is_not_a_git_process(tmp_path):
    """The 10-14 → 10-21 bug: pgrep -f matched the claude CLI's command line."""
    import subprocess
    import sys
    from core.git_index_lock import holders
    ws = tmp_path / "ws"
    ws.mkdir()
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)",
                          "--add-dir", f"git {ws}"], cwd=str(ws))
    try:
        assert holders(str(ws)) == []
    finally:
        p.kill()
        p.wait()


@pytest.mark.skipif(os.name == "nt", reason="a POSIX shell script on PATH, process groups")
def test_git_timeout_ends_git_with_sigterm_first(tmp_path, monkeypatch):
    """A timed-out git is ended with its whole group, SIGTERM first (git removes its own
    lock files then), and what it started (a hook, an alias's shell) ends with it."""
    import subprocess
    from hooks import auto_commit_hook as ach
    graces = []
    real = ach.process_group.kill_group
    monkeypatch.setattr(ach.process_group, "kill_group",
                        lambda proc, grace=3.0: (graces.append(grace), real(proc, grace))[1])
    pidfile = tmp_path / "child.pid"
    bindir = tmp_path / "bin"                      # a git that starts a child and hangs
    bindir.mkdir()
    fake = bindir / "git"
    fake.write_text("#!/bin/sh\nsleep 30 &\necho $! > '" + str(pidfile) + "'\nwait\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ.get('PATH', '')}")
    with pytest.raises(subprocess.TimeoutExpired):
        ach._git(["add", "-A"], str(tmp_path), 1)
    assert graces and graces[0] > 0
    child = int(pidfile.read_text().strip())
    import psutil
    for _ in range(100):
        try:
            if psutil.Process(child).status() == psutil.STATUS_ZOMBIE:
                break
        except psutil.NoSuchProcess:
            break
        time.sleep(0.05)
    else:
        pytest.fail("the alias's sleep outlived the git it ran under")


def test_the_start_and_the_health_check_keep_a_lock_a_live_git_holds(tmp_path):
    """The backend's start removed the lock unconditionally: a person's git running in the
    workspace lost it. The start and the context health check now ask whether a git holds it."""
    from core.initialization_manager import clear_abandoned_git_lock
    from hooks.context_health_hook import ContextHealthHook
    ws = tmp_path / "ws"
    (ws / ".git").mkdir(parents=True)
    lock = ws / ".git" / "index.lock"
    lock.write_text("")
    with patch(_HOLDERS, return_value=_A_GIT):
        assert clear_abandoned_git_lock(str(ws)) is False
        findings = ContextHealthHook()._check_git_health(ws, str(ws))
    assert lock.exists()
    assert not any("index.lock" in f for f in findings)
    with patch(_HOLDERS, return_value=[]):
        assert clear_abandoned_git_lock(str(ws)) is True
    assert not lock.exists()
    lock.write_text("")
    with patch(_HOLDERS, return_value=[]):
        findings = ContextHealthHook()._check_git_health(ws, str(ws))
    assert not lock.exists()
    assert any("AUTO-FIXED: removed orphan .git/index.lock" in f for f in findings)


def test_git_dash_c_from_elsewhere_counts_as_running(tmp_path):
    """`git -C <ws> …` started from another directory holds the lock too (its cwd
    is elsewhere); a non-git process naming the path does not count, nor do git's daemons,
    commands that only read (a `git log` in its pager), or a git started after the lock was
    written. A git that cannot be read leaves it unknown."""
    import psutil
    from core import git_index_lock
    ws = tmp_path / "ws"
    ws.mkdir()
    now = time.time()

    class _P:
        pid = 4242

        def __init__(self, name, cwd, argv, started=now - 100):
            self.info = {"name": name}
            self._cwd, self._argv, self._started = cwd, argv, started

        def cwd(self):
            if self._cwd is PermissionError:
                raise psutil.AccessDenied(self.pid)
            return self._cwd

        def cmdline(self):
            return self._argv

        def create_time(self):
            return self._started

    def run(procs, written=None):
        with patch("psutil.process_iter", return_value=procs):
            return git_index_lock.holders(str(ws), written)

    assert run([_P("git", "/tmp", ["git", "-C", str(ws), "add", "-A"])]) == [4242]
    assert run([_P("git", str(ws / "sub"), ["git", "status"])]) == [4242]
    assert run([_P("claude", "/tmp", ["claude", "--add-dir", str(ws), "git"])]) == []
    assert run([_P("git", "/tmp", ["git", "-C", "/elsewhere", "status"])]) == []
    assert run([_P("git", str(ws), ["git", "fsmonitor--daemon", "run"])]) == []
    assert run([_P("git", str(ws), ["git", "-c", "core.pager=less", "log"])]) == []
    assert run([_P("git", str(ws), ["git", "add", "daemon"])]) == [4242]     # a file named so
    assert run([_P("git", str(ws), ["git", "commit", "-m", "log"])]) == [4242]
    assert run([_P("git", str(ws), ["git", "commit"], started=now)], written=now - 3600) == []
    assert run([_P("git", str(ws), ["git", "commit"], started=now - 30)], written=now - 10)
    assert run([_P("git", PermissionError, ["git", "status"])]) is None
    with patch.object(git_index_lock.os, "sep", "\\"), \
            patch.object(git_index_lock.os, "altsep", "/"):
        assert git_index_lock._path_like("C:\\Users\\me\\SwarmWS")


def test_a_git_started_after_the_lock_was_written_does_not_hold_it(tmp_path):
    """A real git in the repo, started now, next to a lock written an hour ago: git fails at
    once on an existing index lock, so this git cannot be the one holding it."""
    import shutil
    import subprocess
    import sys
    from core import git_index_lock
    if sys.platform == "win32":
        pytest.skip("a POSIX sleep binary")
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    fake = tmp_path / "git-hang"                    # a process named git… working in the repo
    shutil.copy(shutil.which("sleep"), fake)
    hang = subprocess.Popen([str(fake), "30"], cwd=str(repo))
    try:
        time.sleep(0.3)
        assert git_index_lock.holders(str(repo)), "the running git is seen"
        assert git_index_lock.holders(str(repo), time.time() - 3600) == []
    finally:
        hang.kill()
        hang.wait()
