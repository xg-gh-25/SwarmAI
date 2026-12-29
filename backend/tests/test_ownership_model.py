"""Tests for the ownership-based orphan detection model.

Validates that the reaper only kills processes it owns (via SWARMAI_OWNER_PID
env tag) and never touches untagged or foreign-owned processes.

Key properties:
- Processes with SWARMAI_OWNER_PID matching current PID + dead parent = orphan
- Processes with SWARMAI_OWNER_PID matching a live PID = not orphan
- Processes without SWARMAI_OWNER_PID = not orphan (never touch)
- Ownership tag is set at startup in os.environ
"""

import os
from unittest.mock import MagicMock, patch

import pytest

from core.lifecycle_manager import LifecycleManager


class TestOwnershipTagSetup:
    """Verify SWARMAI_OWNER_PID is set correctly."""

    def test_env_var_set_after_configure(self):
        """_configure_claude_environment sets SWARMAI_OWNER_PID."""
        from core.claude_environment import _configure_claude_environment
        from core.app_config_manager import AppConfigManager

        config = AppConfigManager.instance()
        config.load()

        # Ensure it's set (may already be from a previous test)
        old_val = os.environ.get("SWARMAI_OWNER_PID")
        try:
            os.environ.pop("SWARMAI_OWNER_PID", None)
            _configure_claude_environment(config)
            assert os.environ.get("SWARMAI_OWNER_PID") == str(os.getpid())
        finally:
            if old_val:
                os.environ["SWARMAI_OWNER_PID"] = old_val

class TestIsOwnedOrphan:
    """Test _is_owned_orphan logic."""

    @pytest.mark.asyncio
    async def test_no_tag_returns_false(self):
        """Process without SWARMAI_OWNER_PID is never an orphan."""
        mock_router = MagicMock()
        mock_router.list_units.return_value = []
        manager = LifecycleManager(router=mock_router)

        with patch.object(manager, "_read_process_owner", return_value=None):
            result = await manager._is_owned_orphan(99999)
            assert result is False

    @pytest.mark.asyncio
    async def test_live_owner_returns_false(self):
        """Process owned by a live backend is not an orphan."""
        mock_router = MagicMock()
        mock_router.list_units.return_value = []
        manager = LifecycleManager(router=mock_router)

        # Owner is this process (alive)
        from core import owner_id
        with patch.object(manager, "_read_process_owner",
                          return_value=owner_id.token()):
            # Parent is our PID (not reparented); read via psutil, no `ps` fork
            proc = MagicMock()
            proc.ppid.return_value = os.getpid()
            with patch("psutil.Process", return_value=proc):
                result = await manager._is_owned_orphan(99999)
                assert result is False

    @pytest.mark.asyncio
    async def test_dead_owner_returns_true(self):
        """Process owned by a dead backend IS an orphan."""
        mock_router = MagicMock()
        mock_router.list_units.return_value = []
        manager = LifecycleManager(router=mock_router)

        # Owner PID is 999999 (definitely dead)
        with patch.object(manager, "_read_process_owner",
                          return_value="999999:"):
            result = await manager._is_owned_orphan(99999)
            assert result is True

    @pytest.mark.asyncio
    async def test_own_child_reparented_is_orphan(self):
        """Our own child that got reparented to launchd (ppid=1) is orphan."""
        mock_router = MagicMock()
        mock_router.list_units.return_value = []
        manager = LifecycleManager(router=mock_router)

        from core import owner_id
        with patch.object(manager, "_read_process_owner",
                          return_value=owner_id.token()):
            # ppid=1 (reparented to launchd); read via psutil, no `ps` fork
            proc = MagicMock()
            proc.ppid.return_value = 1
            with patch("psutil.Process", return_value=proc):
                result = await manager._is_owned_orphan(99999)
                assert result is True


class TestSnapshotKnownPids:
    """Verify _snapshot_known_pids includes self-protection."""

    def test_includes_own_pid(self):
        mock_router = MagicMock()
        mock_router.list_units.return_value = []
        manager = LifecycleManager(router=mock_router)
        pids = manager._snapshot_known_pids()
        assert os.getpid() in pids

    def test_includes_parent_pid(self):
        mock_router = MagicMock()
        mock_router.list_units.return_value = []
        manager = LifecycleManager(router=mock_router)
        pids = manager._snapshot_known_pids()
        ppid = os.getppid()
        if ppid > 1:
            assert ppid in pids



def test_read_owner_reads_the_environment_without_ps():
    """The orphan reaper ran past its 30s budget 11 times on 10-21: one `ps eww`
    fork per pgrep match. read_owner now asks psutil (sysctl, no fork)."""
    import subprocess as sp
    import sys
    from core.session_utils import read_owner
    p = sp.Popen([sys.executable, "-c", "import time; time.sleep(20)"],
                 env={"SWARMAI_OWNER_PID": "4242", "PATH": "/usr/bin:/bin"})
    try:
        import time as _t
        _t.sleep(0.3)
        with patch("core.session_utils.subprocess.run",
                   side_effect=AssertionError("no ps fork")):
            assert read_owner(p.pid) == "4242:"     # a child of a backend from before SWARMAI_OWNER
    finally:
        p.kill()
        p.wait()
    assert read_owner(p.pid) is None   # gone


def test_a_tag_with_our_pid_and_another_start_is_a_dead_backends():
    """A child tagged by a backend that died, whose pid this backend now has: its tag's start
    time is not ours, so it is an orphan (a pid-only check took it for our own child)."""
    import asyncio
    mock_router = MagicMock()
    mock_router.list_units.return_value = []
    manager = LifecycleManager(router=mock_router)
    with patch.object(manager, "_read_process_owner", return_value=f"{os.getpid()}:12.0"):
        assert asyncio.run(manager._is_owned_orphan(99999)) is True


def test_read_owner_reads_the_owner_with_its_start_time():
    import subprocess as sp
    import sys
    from core import owner_id
    from core.session_utils import read_owner
    me = owner_id.token()
    p = sp.Popen([sys.executable, "-c", "import time; time.sleep(20)"],
                 env={"SWARMAI_OWNER_PID": str(os.getpid()), "SWARMAI_OWNER": me,
                      "PATH": "/usr/bin:/bin"})
    try:
        import time as _t
        _t.sleep(0.3)
        assert read_owner(p.pid) == me
    finally:
        p.kill()
        p.wait()


# ── A process of another PID namespace (a container, a sandbox) ─────────────────────────────
# Its tag names its backend by the pid that one has in there. Read out here, that pid is
# nobody's or anybody's, so the owner looked dead and the reaper killed a session at work.

def _reaper() -> LifecycleManager:
    router = MagicMock()
    router.list_units.return_value = []
    return LifecycleManager(router=router)


def _tagged_sleep(owner: str, *before: str):
    import subprocess as sp
    import sys
    return sp.Popen([*before, sys.executable, "-c", "print('up', flush=True); import time; time.sleep(30)"],
                    env={"SWARMAI_OWNER_PID": owner.split(":")[0], "SWARMAI_OWNER": owner,
                         "PATH": "/usr/bin:/bin"}, stdout=sp.PIPE, stderr=sp.DEVNULL, text=True)


def test_a_process_in_a_container_is_never_an_orphan_of_this_backend():
    """The real thing: a process whose owner's pid counts in another PID namespace."""
    import asyncio
    import shutil
    import psutil
    from core.session_utils import read_owner
    if not shutil.which("unshare"):
        pytest.skip("no unshare here")
    p = _tagged_sleep("999999:12.0", "unshare", "--user", "--map-current-user", "--pid", "--fork",
                      "--kill-child")
    try:
        if p.stdout.readline().strip() != "up":
            pytest.skip("this machine allows no PID namespace")
        inside = psutil.Process(p.pid).children()[0].pid
        assert read_owner(inside) is None
        assert asyncio.run(_reaper()._is_owned_orphan(inside)) is False
    finally:
        p.kill()
        p.wait()


@pytest.mark.skipif(not os.path.exists("/proc/self/ns/pid"), reason="Linux PID namespaces")
@pytest.mark.parametrize("theirs", ["pid:[1]", OSError("denied")])
def test_the_owner_of_a_process_counted_elsewhere_is_not_known(theirs):
    import asyncio
    from core.session_utils import read_owner
    p = _tagged_sleep("999999:12.0")
    real = os.readlink

    def readlink(path, *a, **k):
        if path == f"/proc/{p.pid}/ns/pid":
            if isinstance(theirs, OSError):
                raise theirs
            return theirs
        return real(path, *a, **k)
    try:
        assert p.stdout.readline().strip() == "up"
        # in this namespace the same tag names a dead backend: still reaped
        assert asyncio.run(_reaper()._is_owned_orphan(p.pid)) is True
        with patch("os.readlink", readlink):
            assert read_owner(p.pid) is None
            assert asyncio.run(_reaper()._is_owned_orphan(p.pid)) is False
    finally:
        p.kill()
        p.wait()
