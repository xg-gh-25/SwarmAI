"""Tests for resource management hardening (run_bc707066).

Covers 3 fixes:
- Fix 1: a STREAMING session is killed for memory only when the machine itself is short
  of it (> MEMORY_EVICT_PCT, no IDLE unit left), never for its own size
- Fix 2: compute_max_tabs logs at DEBUG normally, INFO only on change or low headroom
- Fix 3: Channel session rotation kills old SessionUnit subprocess

Testing methodology: unit tests with mocked resource_monitor and session state.
"""
from __future__ import annotations

import asyncio
import logging
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.session_unit import SessionState, SessionUnit


# ── Helpers ─────────────────────────────────────────────────────────────

def _make_unit(session_id: str = "test-session") -> SessionUnit:
    """Build a SessionUnit in COLD state."""
    return SessionUnit(session_id=session_id, agent_id="default")


def _set_streaming_with_pid(unit: SessionUnit, pid: int = 12345) -> None:
    """Put unit into STREAMING state with a fake PID."""
    unit.state = SessionState.IDLE
    unit._client = MagicMock()
    unit._wrapper = MagicMock()
    unit._wrapper.pid = pid  # SessionUnit.pid property reads _wrapper.pid
    unit._wrapper.process = MagicMock()
    unit._wrapper.process.pid = pid
    # Transition to STREAMING (bypass _transition to avoid PID watchdog)
    unit.state = SessionState.STREAMING
    unit._streaming_start_time = time.time()
    unit._last_event_time = time.time()


# ── Fix 1: STREAMING kill under memory pressure ─────────────────────────


class TestStreamingMemoryKill:
    """A working session's own size never ends it; a machine short of memory does."""

    @staticmethod
    def _pressure_manager(units, rss_by_pid, percent):
        """A LifecycleManager over ``units`` with resource_monitor swapped for a mock
        reporting ``percent`` system memory and per-pid tree RSS."""
        import core.resource_monitor as rm_mod
        from core.lifecycle_manager import LifecycleManager

        router = MagicMock()
        router.list_units.return_value = units
        mgr = LifecycleManager(router=router)
        mock_rm = MagicMock()
        mock_rm.process_tree_rss.side_effect = lambda pid: rss_by_pid.get(pid, 0)
        mock_rm.system_memory.return_value = MagicMock(percent_used=percent)
        return mgr, mock_rm, rm_mod

    @pytest.mark.asyncio
    async def test_system_pressure_kills_heaviest_streaming_once_no_idle_is_left(self):
        """AC2: > MEMORY_EVICT_PCT with no IDLE unit left → the heaviest STREAMING
        session is killed (last resort), in the memory-pressure pass."""
        unit1 = _make_unit("small-stream")
        _set_streaming_with_pid(unit1, pid=11111)
        unit1.kill = AsyncMock()
        unit2 = _make_unit("big-stream")
        _set_streaming_with_pid(unit2, pid=22222)
        unit2.kill = AsyncMock()
        unit2._arm_recovery_checkpoint = AsyncMock()
        mgr, mock_rm, rm_mod = self._pressure_manager(
            [unit1, unit2], {11111: int(1.0 * 1024**3), 22222: int(2.0 * 1024**3)}, 92.0)
        orig = rm_mod.resource_monitor
        rm_mod.resource_monitor = mock_rm
        try:
            await mgr._check_memory_pressure()
        finally:
            rm_mod.resource_monitor = orig
        unit2.kill.assert_called_once()
        unit2._arm_recovery_checkpoint.assert_awaited_once_with("rss_streaming")
        unit1.kill.assert_not_called()

    @pytest.mark.asyncio
    async def test_idle_is_evicted_before_any_streaming_kill(self):
        """IDLE first: evicting an IDLE unit defers the STREAMING kill to the next cycle."""
        idle = _make_unit("idle")
        idle.state = SessionState.IDLE
        idle.kill = AsyncMock()
        idle._hooks_enqueued = True
        stream = _make_unit("stream")
        _set_streaming_with_pid(stream, pid=33333)
        stream.kill = AsyncMock()
        mgr, mock_rm, rm_mod = self._pressure_manager([idle, stream], {33333: int(3 * 1024**3)}, 93.0)
        orig = rm_mod.resource_monitor
        rm_mod.resource_monitor = mock_rm
        try:
            await mgr._check_memory_pressure()
        finally:
            rm_mod.resource_monitor = orig
        idle.kill.assert_called_once()
        stream.kill.assert_not_called()

    @pytest.mark.asyncio
    async def test_unit_waiting_for_streaming_admission_is_not_evicted(self):
        """A send() waiting for admission sits in IDLE while memory is under
        pressure; evicting it would drop the user's new turn. Other IDLE units are
        still evicted."""
        waiting = _make_unit("waiting")
        waiting.state = SessionState.IDLE
        waiting._admission_waiting = True
        waiting.kill = AsyncMock()
        idle = _make_unit("idle")
        idle.state = SessionState.IDLE
        idle.kill = AsyncMock()
        idle._hooks_enqueued = True
        stream = _make_unit("stream")
        _set_streaming_with_pid(stream, pid=44444)
        stream.kill = AsyncMock()
        mgr, mock_rm, rm_mod = self._pressure_manager([waiting, idle, stream], {44444: int(3 * 1024**3)}, 93.0)
        orig = rm_mod.resource_monitor
        rm_mod.resource_monitor = mock_rm
        try:
            await mgr._check_memory_pressure()
        finally:
            rm_mod.resource_monitor = orig
        waiting.kill.assert_not_called()
        idle.kill.assert_called_once()

    @classmethod
    async def _one_maintenance_cycle(cls, units, rss_by_pid, percent, caplog):
        """Run the real maintenance loop for exactly one cycle over ``units``: every
        check runs, in its order; the state save that follows them ends the loop."""
        mgr, mock_rm, rm_mod = cls._pressure_manager(units, rss_by_pid, percent)
        mgr.LOOP_INTERVAL = 0
        mgr._router.save_session_state.side_effect = asyncio.CancelledError
        for u in units:
            u.kill = AsyncMock()
            u.health_check = AsyncMock(return_value=True)
            u._arm_recovery_checkpoint = AsyncMock()
        with patch.object(rm_mod, "resource_monitor", mock_rm), caplog.at_level(logging.INFO):
            await asyncio.wait_for(mgr._maintenance_loop(), timeout=20)
        mgr._router.save_session_state.assert_called_once()   # the cycle ran to its end
        assert "Maintenance loop error" not in caplog.text

    @pytest.mark.asyncio
    async def test_a_20gb_working_session_survives_a_cycle_on_a_machine_with_memory(self, caplog):
        """A test run's workers are part of the session's process tree: 20 GB of them on
        a machine at 20% is work, not a leak, and nothing in the cycle ends it."""
        unit = _make_unit("heavy-tests")
        _set_streaming_with_pid(unit, pid=20202)
        await self._one_maintenance_cycle([unit], {20202: 20 * 1024**3}, 20.0, caplog)
        unit.kill.assert_not_called()
        assert unit.state == SessionState.STREAMING

    @pytest.mark.asyncio
    async def test_a_cycle_at_95_percent_kills_only_the_heaviest_working_session(self, caplog):
        """The machine short of memory with no IDLE session left: one kill, the heaviest."""
        big, small = _make_unit("big"), _make_unit("small")
        _set_streaming_with_pid(big, pid=20202)
        _set_streaming_with_pid(small, pid=30303)
        await self._one_maintenance_cycle(
            [small, big], {20202: 20 * 1024**3, 30303: 8 * 1024**3}, 95.0, caplog)
        big.kill.assert_awaited_once()
        small.kill.assert_not_called()

    @pytest.mark.asyncio
    async def test_no_last_resort_kill_once_fresh_memory_is_below_threshold(self):
        """IDLE kills earlier in the cycle freed memory: the uncached re-read sees it."""
        stream = _make_unit("stream-fresh")
        _set_streaming_with_pid(stream, pid=66666)
        stream.kill = AsyncMock()
        mgr, mock_rm, rm_mod = self._pressure_manager([stream], {66666: int(3 * 1024**3)}, 92.0)
        mock_rm.system_memory.side_effect = [MagicMock(percent_used=92.0), MagicMock(percent_used=80.0)]
        orig = rm_mod.resource_monitor
        rm_mod.resource_monitor = mock_rm
        try:
            await mgr._check_memory_pressure()
        finally:
            rm_mod.resource_monitor = orig
        stream.kill.assert_not_called()
        mock_rm.invalidate_cache.assert_called()

    @pytest.mark.asyncio
    async def test_turn_that_ends_during_the_checkpoint_is_not_killed(self):
        stream = _make_unit("stream-ends")
        _set_streaming_with_pid(stream, pid=77777)
        stream.kill = AsyncMock()

        stream._heal_checkpoint = None

        async def _arm(trigger):
            stream._heal_checkpoint = "armed"
            stream._send_generation += 1  # a new turn started on the same subprocess
        stream._arm_recovery_checkpoint = _arm
        mgr, mock_rm, rm_mod = self._pressure_manager([stream], {77777: int(3 * 1024**3)}, 93.0)
        orig = rm_mod.resource_monitor
        rm_mod.resource_monitor = mock_rm
        try:
            await mgr._check_memory_pressure()
        finally:
            rm_mod.resource_monitor = orig
        stream.kill.assert_not_called()
        assert stream._heal_checkpoint is None  # the stale checkpoint is dropped


# ── Fix 2: compute_max_tabs Log Level ───────────────────────────────────


class TestComputeMaxTabsLogLevel:
    """compute_max_tabs uses DEBUG normally, INFO only on change or low headroom."""

    def test_stable_result_logs_at_debug(self, caplog):
        """AC3: Repeated same result logs at DEBUG, not INFO."""
        from core.resource_monitor import ResourceMonitor

        rm = ResourceMonitor()
        # Seed with known state: the ceiling, which this ample memory yields again
        rm._last_max_tabs_result = ResourceMonitor._MAX_TABS_CEILING

        mock_mem = MagicMock(
            total=36 * 1024**3,
            available=15 * 1024**3,
            used=21 * 1024**3,
            effective_used=21 * 1024**3,
            percent_used=57.0,
            pressure_level="ok",
        )
        rm._cached_memory = mock_mem
        rm._cache_time = time.time()

        with caplog.at_level(logging.DEBUG, logger="core.resource_monitor"):
            result = rm.compute_max_tabs()

        assert result == ResourceMonitor._MAX_TABS_CEILING
        # Should be DEBUG, not INFO
        info_msgs = [r for r in caplog.records if r.levelno == logging.INFO
                     and "compute_max_tabs" in r.message]
        assert len(info_msgs) == 0, f"Expected no INFO logs, got: {info_msgs}"

    def test_result_change_logs_at_info(self, caplog):
        """When result changes (e.g., 4→3), log at INFO."""
        from core.resource_monitor import ResourceMonitor

        rm = ResourceMonitor()
        rm._last_max_tabs_result = 4  # Previous was 4

        # Force low headroom → result = 3
        mock_mem = MagicMock(
            total=36 * 1024**3,
            available=2 * 1024**3,
            used=34 * 1024**3,
            effective_used=34 * 1024**3,
            percent_used=94.0,
            pressure_level="warn",
        )
        rm._cached_memory = mock_mem
        rm._cache_time = time.time()

        with caplog.at_level(logging.DEBUG, logger="core.resource_monitor"):
            result = rm.compute_max_tabs()

        # Result is the floor since headroom is negative
        assert result == ResourceMonitor._MIN_TABS_FLOOR
        # Should emit INFO because result changed
        info_msgs = [r for r in caplog.records if r.levelno == logging.INFO
                     and "compute_max_tabs" in r.message]
        assert len(info_msgs) >= 1

    def test_low_headroom_logs_at_info(self, caplog):
        """When headroom < 3GB, log at INFO even if result is same."""
        from core.resource_monitor import ResourceMonitor

        rm = ResourceMonitor()
        rm._last_max_tabs_result = 4  # Same result

        # Headroom just barely allows 4 tabs (low headroom scenario)
        # total=36GB, used=30.5GB → headroom_to_90% = 36*0.9 - 30.5 = 1.9GB
        mock_mem = MagicMock(
            total=36 * 1024**3,
            available=5.5 * 1024**3,
            used=int(30.5 * 1024**3),
            effective_used=int(30.5 * 1024**3),
            percent_used=84.7,
            pressure_level="ok",
        )
        rm._cached_memory = mock_mem
        rm._cache_time = time.time()

        with caplog.at_level(logging.DEBUG, logger="core.resource_monitor"):
            result = rm.compute_max_tabs()

        # Headroom = 36*0.9 - 30.5 = 1.9GB < 3GB → INFO
        info_msgs = [r for r in caplog.records if r.levelno == logging.INFO
                     and "compute_max_tabs" in r.message]
        assert len(info_msgs) >= 1


# ── Fix 3: Channel Session Rotation Kills Old Unit ──────────────────────


class TestChannelRotationKillsOldSession:
    """Gateway rotation must kill old SessionUnit on TTL rotation."""

    def _make_router(self):
        """Create a SessionRouter with mocked prompt_builder."""
        from core.session_router import SessionRouter
        return SessionRouter(prompt_builder=MagicMock())

    @pytest.mark.asyncio
    async def test_rotation_kills_old_session_unit(self):
        """AC4: When rotating channel session, old SessionUnit is killed."""
        router = self._make_router()

        # Create old unit and mark as channel session
        old_unit = router.get_or_create_unit("old-session-123", "default")
        old_unit.is_channel_session = True
        old_unit.state = SessionState.IDLE
        old_unit._client = MagicMock()
        old_unit._wrapper = MagicMock()
        old_unit._wrapper.process = MagicMock()
        old_unit._wrapper.process.pid = 55555
        old_unit.kill = AsyncMock()

        # Simulate what gateway should do on rotation
        await router.kill_rotated_channel_session("old-session-123")

        old_unit.kill.assert_called_once()

    @pytest.mark.asyncio
    async def test_rotation_kill_handles_missing_session(self):
        """Kill rotated session gracefully handles non-existent session_id."""
        router = self._make_router()

        # Should not raise
        await router.kill_rotated_channel_session("nonexistent-session")

    @pytest.mark.asyncio
    async def test_rotation_kill_handles_already_cold_session(self):
        """Kill rotated session is no-op for already COLD session."""
        router = self._make_router()

        unit = router.get_or_create_unit("cold-session", "default")
        unit.is_channel_session = True
        # Already COLD — no subprocess
        assert unit.state == SessionState.COLD
        unit.kill = AsyncMock()

        await router.kill_rotated_channel_session("cold-session")

        # kill() not needed for COLD (no subprocess)
        unit.kill.assert_not_called()
