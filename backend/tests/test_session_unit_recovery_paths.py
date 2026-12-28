"""Execution tests for HIGH-risk recovery paths in session_unit.py.

WHAT IS TESTED
--------------
Recovery/error paths that are critical for user-visible stability. Each test calls
the REAL SessionUnit / RetryManager method with mocked external dependencies and
verifies correct behavior (never-raise, graceful degradation, correct state
transition).

MOTIVATION
----------
- COE10: ``self._pid`` AttributeError in crash recovery — path existed 7+ hours
  but was never executed until production failure
- STEERING #11: "Recovery Paths Must Have Execution Tests"
- Design doc: Knowledge/Designs/2026-06-18-recovery-path-execution-tests-design.md
"""

import asyncio
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.session_unit import SessionState, SessionUnit


# ═══════════════════════════════════════════════════════════════════
# Shared helpers (same pattern as test_recovery_checkpoint_unified.py)
# ═══════════════════════════════════════════════════════════════════


def _make_unit(
    state: SessionState = SessionState.STREAMING,
    *,
    session_id: str = "sess-recovery-test",
    is_channel: bool = False,
) -> SessionUnit:
    """Build a bare SessionUnit with minimal attrs for recovery path testing.

    Uses __new__ to avoid constructor side effects (no DB, no spawn, no lock
    acquisition). Each test stubs additional fields as needed.
    """
    unit = SessionUnit.__new__(SessionUnit)
    unit.session_id = session_id
    unit.state = state
    unit._heal_checkpoint = None
    unit._wrapper = None
    unit._last_event_time = None
    unit._streaming_start_time = None
    unit._content_emitted = False
    unit._interrupted = False
    unit._user_stopped_current_turn = False
    unit._retry_count = 0
    unit._consecutive_oom_kills = 0
    unit._OOM_KILL_LIMIT = 3
    unit._sdk_session_id = "sdk-sess-123"
    unit._app_session_id = "app-sess-456"
    unit._model_name = "claude-opus-4-8"
    unit._lock = asyncio.Lock()
    unit._on_state_change = None
    unit._client = None
    unit.is_channel_session = is_channel
    unit._channel_history_injected = False
    unit.last_used = time.time()
    unit._lifecycle_response_count = 0
    unit._peak_tree_rss_bytes = 0
    unit._recall_injected = False
    unit._pid_watchdog_task = None
    unit._send_generation = 0
    # Extracted modules need to be instantiated for delegation stubs
    from core.streaming_orchestrator import StreamingOrchestrator
    from core.retry_manager import RetryManager
    unit._streaming_orchestrator = StreamingOrchestrator(parent=unit)
    unit._retry_manager = RetryManager(parent=unit)
    return unit


# ═══════════════════════════════════════════════════════════════════
# T5: Abandon Continuation Timeout Degradation
# Path: lines 1883-1889, 1937-1943
# Guards against: DB hang during retry context build
# ═══════════════════════════════════════════════════════════════════


class TestT5AbandonContinuationTimeout:
    """Call the REAL _inject_abandon_continuation with mocked build_resume_context.
    Verifies never-raise contract and graceful degradation on timeout/error."""

    @pytest.mark.asyncio
    async def test_timeout_returns_original_query_unchanged(self):
        """When build_resume_context hangs >5s, timeout is caught and
        original query returned unchanged (no crash, no injection)."""
        unit = _make_unit(state=SessionState.COLD)
        unit._model_name = "claude-opus-4-8"
        query_content = "Please continue the task"

        # Mock build_resume_context to hang (simulating DB lock)
        async def _slow_resume(*args, **kwargs):
            await asyncio.sleep(100)  # Will be cancelled by wait_for timeout
            return "enriched context"

        with patch("core.context_injector.build_resume_context", side_effect=_slow_resume):
            # Call the REAL method on a real (bare) SessionUnit
            result, injected = await unit._retry_manager._inject_abandon_continuation(query_content)

        assert result == query_content, "Original query must be returned unchanged on timeout"
        assert injected is False, "Must report no injection on timeout"

    @pytest.mark.asyncio
    async def test_generic_exception_returns_original_query(self):
        """On any Exception (e.g., DB corruption), returns original unchanged."""
        unit = _make_unit(state=SessionState.COLD)
        unit._model_name = "claude-opus-4-8"
        query_content = "Continue please"

        # Mock build_resume_context to raise a DB error
        async def _db_broken(*args, **kwargs):
            raise RuntimeError("database is locked")

        with patch("core.context_injector.build_resume_context", side_effect=_db_broken):
            result, injected = await unit._retry_manager._inject_abandon_continuation(query_content)

        assert result == query_content
        assert injected is False

    @pytest.mark.asyncio
    async def test_empty_continuation_returns_original(self):
        """When build_resume_context returns empty string, no injection."""
        unit = _make_unit(state=SessionState.COLD)
        unit._model_name = "claude-opus-4-8"
        query_content = "My query"

        # Mock build_resume_context to return empty (no history)
        async def _empty_resume(*args, **kwargs):
            return ""

        with patch("core.context_injector.build_resume_context", side_effect=_empty_resume):
            result, injected = await unit._retry_manager._inject_abandon_continuation(query_content)

        assert result == query_content
        assert injected is False

    @pytest.mark.asyncio
    async def test_successful_injection_prepends_context(self):
        """When build_resume_context succeeds, continuation is prepended."""
        unit = _make_unit(state=SessionState.COLD)
        unit._model_name = "claude-opus-4-8"
        query_content = "My original query"

        async def _good_resume(*args, **kwargs):
            return "Here is the conversation history summary."

        with patch("core.context_injector.build_resume_context", side_effect=_good_resume):
            result, injected = await unit._retry_manager._inject_abandon_continuation(query_content)

        assert injected is True
        assert "Here is the conversation history summary." in result
        assert "My original query" in result


# ═══════════════════════════════════════════════════════════════════
# R4 (M5): RecoveryTransaction — _crash_to_cold_async TOCTOU lock
# Path: _crash_to_cold_async (the single convergence point of all 15
#       recovery callers). Two async tasks (lifecycle bg loop + streaming
#       task) can race it; the lock must serialize + make it idempotent.
# Guards against: double _force_kill, double transition, the TOCTOU window
#       between transition(DEAD) and transition(COLD).
# ═══════════════════════════════════════════════════════════════════


class TestR4RecoveryTransaction:
    """FORCING TESTS (STEERING #11): the crash→COLD transaction must serialize
    concurrent entries and run the kill exactly once."""

    @pytest.mark.asyncio
    async def test_concurrent_crashes_serialize_single_kill(self):
        """Two tasks entering _crash_to_cold_async concurrently must result in
        exactly ONE _force_kill and ONE transition to DEAD — not two."""
        unit = _make_unit(state=SessionState.STREAMING)

        force_kill_calls = []

        async def _slow_force_kill(graceful=False):
            # Simulate real teardown taking time → widens the TOCTOU window so a
            # lockless impl would let the 2nd task interleave.
            force_kill_calls.append(1)
            await asyncio.sleep(0.02)

        unit._force_kill = _slow_force_kill
        unit._cleanup_internal = MagicMock()
        unit._full_cleanup = MagicMock()
        transitions = []
        unit._transition = lambda s: (transitions.append(s), setattr(unit, "state", s))[-1]

        # Launch two concurrent crashes.
        await asyncio.gather(
            unit._crash_to_cold_async(clear_identity=False),
            unit._crash_to_cold_async(clear_identity=False),
        )

        # Exactly one real teardown — the 2nd entry must no-op (already COLD).
        assert len(force_kill_calls) == 1, (
            f"expected 1 force_kill, got {len(force_kill_calls)} "
            "— TOCTOU window not closed (lockless double-kill)"
        )
        # Ends COLD.
        assert unit.state == SessionState.COLD

    @pytest.mark.asyncio
    async def test_crash_is_idempotent_when_already_cold(self):
        """Calling _crash_to_cold_async on an already-COLD unit is a no-op
        (no kill, no exception)."""
        unit = _make_unit(state=SessionState.COLD)
        unit._force_kill = AsyncMock()
        unit._cleanup_internal = MagicMock()
        unit._full_cleanup = MagicMock()

        await unit._crash_to_cold_async(clear_identity=False)

        unit._force_kill.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_clear_identity_on_cold_unit_still_drops_resume(self):
        """REGRESSION GUARD (adversarial M5 Q3): the retry-exhausted give-up path
        calls _crash_to_cold_async(clear_identity=True) AFTER a failed re-spawn
        already left the unit COLD. The idempotent guard must STILL drop the
        --resume identity, or the give-up silently revives the doomed session."""
        unit = _make_unit(state=SessionState.COLD)
        unit._sdk_session_id = "doomed-sdk-session"
        unit._force_kill = AsyncMock()
        unit._cleanup_internal = MagicMock()
        unit._full_cleanup = MagicMock()

        await unit._crash_to_cold_async(clear_identity=True)

        # No re-kill (already COLD)...
        unit._force_kill.assert_not_awaited()
        # ...but the --resume identity MUST be dropped.
        assert unit._sdk_session_id is None, (
            "clear_identity=True on a COLD unit must still drop _sdk_session_id "
            "(else the retry-exhausted give-up revives the doomed --resume)"
        )

    @pytest.mark.asyncio
    async def test_crash_still_kills_and_cleans_normally(self):
        """Single crash path unchanged: transitions DEAD→COLD, force-kills,
        cleans (parity with pre-R4)."""
        unit = _make_unit(state=SessionState.STREAMING)
        unit._force_kill = AsyncMock()
        unit._cleanup_internal = MagicMock()
        unit._full_cleanup = MagicMock()

        await unit._crash_to_cold_async(clear_identity=False)
        unit._force_kill.assert_awaited_once()
        unit._cleanup_internal.assert_called_once()
        unit._full_cleanup.assert_not_called()
        assert unit.state == SessionState.COLD

    @pytest.mark.asyncio
    async def test_crash_clear_identity_uses_full_cleanup(self):
        """clear_identity=True → _full_cleanup (drops --resume identity)."""
        unit = _make_unit(state=SessionState.STREAMING)
        unit._force_kill = AsyncMock()
        unit._cleanup_internal = MagicMock()
        unit._full_cleanup = MagicMock()

        await unit._crash_to_cold_async(clear_identity=True)
        unit._full_cleanup.assert_called_once()
        unit._cleanup_internal.assert_not_called()
        assert unit.state == SessionState.COLD
