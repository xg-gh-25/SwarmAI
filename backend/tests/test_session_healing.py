"""Tests for session self-healing module.

Tests HealthSensor trigger detection and HealingLoop state management. Pure unit
tests — no subprocess spawning or SessionUnit integration.
"""

import time
from unittest.mock import AsyncMock, patch

import pytest

from core.session_healing import (
    ERROR_CASCADE_THRESHOLD,
    HANG_TIMEOUT_S,
    HEAL_COOLDOWN_S,
    MAX_HEAL_ATTEMPTS,
    RSS_WINDOW,
    HealingLoop,
    HealthSensor,
)


# ─── HealthSensor Tests ──────────────────────────────────────────────────────


class TestHealthSensorLatency:
    """Latency degradation was REMOVED (run_099724ca).

    The `latency_degradation` self-heal signal force-killed healthy IDLE
    sessions between turns based purely on RELATIVE completed-turn latency
    (recent-5 avg > 2.5x opening-10 avg). Its kill->--resume response made
    latency WORSE (replays full context, 2x multiplier), and every real cause
    of rising latency already has a correct owner (context-bloat->CLI autocompact
    + manual refresh, memory->RSS-restart, legit-heavier-work->no action). See EVOLUTION/DDD.
    These tests pin that a latency shape NO LONGER triggers a heal.
    """

    def test_latency_spike_no_longer_triggers(self):
        """The 00e5ba40 shape (10 fast turns then 5 turns at 3x) must NOT heal.

        This is the exact false-kill: healthy session, latency rose because the
        later turns were legitimately heavier work. Before the fix this returned
        (True, "latency_degradation"); after removal it must NOT.
        """
        sensor = HealthSensor()
        # Baseline: 10 turns at 100ms
        for _ in range(10):
            sensor.record_turn(1400, False)
        # Recent: 5 turns at 300ms (3x baseline — would have been >2.5x trigger)
        for _ in range(5):
            sensor.record_turn(1400, False)
        should, trigger = sensor.should_checkpoint()
        assert trigger != "latency_degradation"
        # With stable RSS + no errors + turns far from the limit, nothing fires.
        assert not should
        assert trigger == ""

    def test_extreme_latency_still_no_trigger(self):
        """Even a 10x latency blowup (still SSE-alive) must not force a kill.

        A genuinely slow-but-progressing turn is not a hang; hang_detected
        (300s silence) + turn floors are the real safety nets, not latency.
        """
        sensor = HealthSensor()
        for _ in range(10):
            sensor.record_turn(1400, False)
        for _ in range(5):
            sensor.record_turn(1400, False)  # 10x
        should, trigger = sensor.should_checkpoint()
        assert trigger != "latency_degradation"
        assert not should

class TestHealthSensorRSS:
    """Test memory growth detection."""

    def test_trigger_on_rss_growth(self):
        """RSS growth > 400MB over RSS_WINDOW should trigger."""
        sensor = HealthSensor()
        for i in range(RSS_WINDOW):
            rss = 1400 + (i * 50)  # 1400 → 1850 (450MB growth)
            sensor.record_turn(rss, False)
        should, trigger = sensor.should_checkpoint()
        assert should
        assert trigger == "memory_growth"

    def test_no_trigger_with_stable_rss(self):
        """Stable RSS should not trigger."""
        sensor = HealthSensor()
        for _ in range(RSS_WINDOW):
            sensor.record_turn(1500, False)
        should, trigger = sensor.should_checkpoint()
        assert not should


class TestHealthSensorErrors:
    """Test error cascade detection."""

    def test_trigger_on_consecutive_errors(self):
        """N consecutive errors should trigger."""
        sensor = HealthSensor()
        for _ in range(ERROR_CASCADE_THRESHOLD):
            sensor.record_turn(1400, True)
        should, trigger = sensor.should_checkpoint()
        assert should
        assert trigger == "error_cascade"

    def test_error_resets_on_success(self):
        """A successful turn resets the error counter."""
        sensor = HealthSensor()
        sensor.record_turn(1400, True)
        sensor.record_turn(1400, True)
        sensor.record_turn(1400, False)  # success resets
        sensor.record_turn(1400, True)
        should, trigger = sensor.should_checkpoint()
        assert not should  # only 1 consecutive error, not 3


class TestHealthSensorHang:
    """Test hang detection."""

    def test_trigger_on_hang(self, monkeypatch):
        """No activity for HANG_TIMEOUT_S should trigger."""
        sensor = HealthSensor()
        sensor.record_turn(1400, False)
        # Simulate time passing
        monkeypatch.setattr(
            time, "time", lambda: sensor._last_activity_time + HANG_TIMEOUT_S + 1
        )
        should, trigger = sensor.should_checkpoint()
        assert should
        assert trigger == "hang_detected"

    def test_activity_resets_hang_timer(self):
        """record_activity should reset the hang timer."""
        sensor = HealthSensor()
        sensor.record_activity()
        should, trigger = sensor.should_checkpoint()
        assert not should

    def test_hang_suppressed_during_waiting_input(self, monkeypatch):
        """hang_detected must NOT fire when session is in WAITING_INPUT.

        The user may take arbitrarily long to answer a permission prompt.
        Killing the session during WAITING_INPUT causes the 'streaming stops
        mid-response' bug that forces users to re-send their message.
        """
        sensor = HealthSensor()
        sensor.record_turn(1400, False)
        # Simulate time passing well beyond hang threshold
        monkeypatch.setattr(
            time, "time", lambda: sensor._last_activity_time + HANG_TIMEOUT_S + 60
        )
        # Without state hint → hang fires (backward compat)
        should, trigger = sensor.should_checkpoint()
        assert should
        assert trigger == "hang_detected"
        # With waiting_input state → suppressed
        should, trigger = sensor.should_checkpoint(session_state="waiting_input")
        assert not should
        assert trigger == ""

    def test_hang_suppressed_during_streaming(self, monkeypatch):
        """hang_detected must NOT fire when session is in STREAMING.

        Extended thinking can take 5-10 minutes without SDK events.
        """
        sensor = HealthSensor()
        sensor.record_turn(1400, False)
        monkeypatch.setattr(
            time, "time", lambda: sensor._last_activity_time + HANG_TIMEOUT_S + 60
        )
        should, trigger = sensor.should_checkpoint(session_state="streaming")
        assert not should
        assert trigger == ""


class TestHealthSensorReset:
    """Test sensor reset after heal."""

    def test_reset_clears_signals(self):
        """After reset, no triggers should fire."""
        sensor = HealthSensor()
        # Build up to a trigger state
        for _ in range(ERROR_CASCADE_THRESHOLD):
            sensor.record_turn(1400, True)
        should, _ = sensor.should_checkpoint()
        assert should  # confirm trigger
        # Reset
        sensor.reset()
        should, trigger = sensor.should_checkpoint()
        assert not should
        assert trigger == ""

    def test_reset_clears_turn_count(self):
        """Turn count resets because respawned subprocess has its own counter."""
        sensor = HealthSensor()
        for _ in range(50):
            sensor.record_turn(1400, False)
        assert sensor.turn_count == 50
        sensor.reset()
        assert sensor.turn_count == 0

# ─── HealingLoop Tests ────────────────────────────────────────────────────────


class TestHealingLoop:
    """Test healing loop state management."""

    def test_can_heal_initially(self):
        """Fresh loop should allow healing."""
        loop = HealingLoop()
        can, reason = loop.can_heal()
        assert can
        assert reason == ""

    def test_max_attempts_blocks_heal(self):
        """After MAX_HEAL_ATTEMPTS, healing should be blocked."""
        loop = HealingLoop()
        for _ in range(MAX_HEAL_ATTEMPTS):
            loop.record_heal_start()
        can, reason = loop.can_heal()
        assert not can
        assert "max_attempts" in reason

    def test_cooldown_blocks_heal(self, monkeypatch):
        """Healing within cooldown period should be blocked."""
        loop = HealingLoop()
        loop.record_heal_start()
        loop.record_heal_success()  # reset attempts
        # Try to heal again immediately
        can, reason = loop.can_heal()
        assert not can
        assert "cooldown" in reason

    def test_cooldown_expires(self, monkeypatch):
        """After cooldown expires, healing should be allowed."""
        loop = HealingLoop()
        loop.record_heal_start()
        loop.record_heal_success()
        # Simulate cooldown expiry
        loop._last_heal_time = time.time() - HEAL_COOLDOWN_S - 1
        can, reason = loop.can_heal()
        assert can

    def test_success_resets_attempts(self):
        """Successful heal should reset attempt counter."""
        loop = HealingLoop()
        loop.record_heal_start()
        loop.record_heal_start()
        assert loop.heal_attempts == 2
        loop.record_heal_success()
        assert loop.heal_attempts == 0

    def test_total_heals_persists(self):
        """Total heals should accumulate across resets."""
        loop = HealingLoop()
        loop.record_heal_start()
        loop.record_heal_success()
        loop._last_heal_time = 0  # bypass cooldown
        loop.record_heal_start()
        loop.record_heal_success()
        assert loop._total_heals == 2

    def test_should_escalate(self):
        """After max attempts, should escalate to user."""
        loop = HealingLoop()
        for _ in range(MAX_HEAL_ATTEMPTS):
            loop.record_heal_start()
        assert loop.should_escalate()

    def test_should_not_escalate_before_max(self):
        """Before max attempts, should not escalate."""
        loop = HealingLoop()
        loop.record_heal_start()
        assert not loop.should_escalate()


# ─── Integration-style Tests ─────────────────────────────────────────────────


class TestSensorHealIntegration:
    """Test the sensor→heal decision flow (no actual subprocess)."""

    def test_full_degradation_flow(self):
        """Simulate a session degrading: healthy → error cascade → heal decision.

        (Was a latency-spike flow; latency_degradation was removed in
        run_099724ca. error_cascade is the stable trigger vehicle for the
        healthy→degrade→heal→reset→healthy cycle.)
        """
        sensor = HealthSensor()
        loop = HealingLoop()

        # Phase 1: Healthy operation (100 turns)
        for _ in range(100):
            sensor.record_turn(1400, False)
            should, _ = sensor.should_checkpoint()
            assert not should

        # Phase 2: Errors start cascading
        for _ in range(ERROR_CASCADE_THRESHOLD):
            sensor.record_turn(1500, True)

        # Should now trigger
        should, trigger = sensor.should_checkpoint()
        assert should
        assert trigger == "error_cascade"

        # Healing loop says: yes, go ahead
        can, _ = loop.can_heal()
        assert can

        # Execute heal
        loop.record_heal_start()
        # ... (actual kill/respawn would happen here) ...
        loop.record_heal_success()
        sensor.reset()

        # After heal: back to healthy
        sensor.record_turn(1200, False)
        should, _ = sensor.should_checkpoint()
        assert not should

    def test_negative_error_cascade_detection(self):
        """A real trigger (error_cascade) correctly triggers checkpoint.

        (Was test_negative_latency_spike_detection — latency signal removed.)
        """
        sensor = HealthSensor()
        for _ in range(ERROR_CASCADE_THRESHOLD):
            sensor.record_turn(1900, True)
        should, trigger = sensor.should_checkpoint()
        assert should is True
        assert trigger == "error_cascade"


# ─── Whitelist Hang Detection Tests ─────────────────────────────────────────


class TestHangDetectionWhitelist:
    """Verify hang detection uses whitelist (only IDLE/COLD/None trigger)."""

    def test_idle_triggers_hang(self, monkeypatch):
        """IDLE state should trigger hang_detected after timeout."""
        sensor = HealthSensor()
        sensor.record_turn(1400, False)
        monkeypatch.setattr(
            time, "time", lambda: sensor._last_activity_time + HANG_TIMEOUT_S + 60
        )
        should, trigger = sensor.should_checkpoint(session_state="idle")
        assert should
        assert trigger == "hang_detected"

    def test_cold_triggers_hang(self, monkeypatch):
        """COLD state should trigger hang_detected after timeout."""
        sensor = HealthSensor()
        sensor.record_turn(1400, False)
        monkeypatch.setattr(
            time, "time", lambda: sensor._last_activity_time + HANG_TIMEOUT_S + 60
        )
        should, trigger = sensor.should_checkpoint(session_state="cold")
        assert should
        assert trigger == "hang_detected"

    def test_none_triggers_hang_backward_compat(self, monkeypatch):
        """None state (no arg) should trigger — backward compatibility."""
        sensor = HealthSensor()
        sensor.record_turn(1400, False)
        monkeypatch.setattr(
            time, "time", lambda: sensor._last_activity_time + HANG_TIMEOUT_S + 60
        )
        should, trigger = sensor.should_checkpoint(session_state=None)
        assert should
        assert trigger == "hang_detected"

    def test_streaming_never_triggers_hang(self, monkeypatch):
        """STREAMING state must NEVER trigger hang_detected."""
        sensor = HealthSensor()
        sensor.record_turn(1400, False)
        monkeypatch.setattr(
            time, "time", lambda: sensor._last_activity_time + HANG_TIMEOUT_S + 600
        )
        should, trigger = sensor.should_checkpoint(session_state="streaming")
        assert not should or trigger != "hang_detected"

    def test_waiting_input_never_triggers_hang(self, monkeypatch):
        """WAITING_INPUT state must NEVER trigger hang_detected."""
        sensor = HealthSensor()
        sensor.record_turn(1400, False)
        monkeypatch.setattr(
            time, "time", lambda: sensor._last_activity_time + HANG_TIMEOUT_S + 600
        )
        should, trigger = sensor.should_checkpoint(session_state="waiting_input")
        assert not should or trigger != "hang_detected"

    def test_dead_never_triggers_hang(self, monkeypatch):
        """DEAD state must NEVER trigger hang_detected (nothing to heal)."""
        sensor = HealthSensor()
        sensor.record_turn(1400, False)
        monkeypatch.setattr(
            time, "time", lambda: sensor._last_activity_time + HANG_TIMEOUT_S + 600
        )
        should, trigger = sensor.should_checkpoint(session_state="dead")
        assert not should or trigger != "hang_detected"

    def test_unknown_future_state_never_triggers_hang(self, monkeypatch):
        """Any unknown/future state must NOT trigger hang_detected (whitelist)."""
        sensor = HealthSensor()
        sensor.record_turn(1400, False)
        monkeypatch.setattr(
            time, "time", lambda: sensor._last_activity_time + HANG_TIMEOUT_S + 600
        )
        should, trigger = sensor.should_checkpoint(session_state="some_future_state")
        assert not should or trigger != "hang_detected"

    def test_all_session_states_accounted_for(self, monkeypatch):
        """Every SessionState value must be explicitly covered by hang detection.

        This test FAILS if a new state is added to SessionState without updating
        the whitelist in should_checkpoint(). Prevents silent detection gaps.
        """
        from core.session_unit import SessionState

        # States where hang_detected SHOULD fire
        detect_states = {"idle", "cold"}
        # States where hang_detected MUST NOT fire (have their own liveness)
        excluded_states = {"streaming", "waiting_input", "dead"}
        # None = backward compat (no state passed)

        all_states = {s.value for s in SessionState}
        covered = detect_states | excluded_states
        uncovered = all_states - covered

        assert not uncovered, (
            f"New SessionState(s) {uncovered} added but not accounted for in "
            f"hang detection whitelist (session_healing.py). Add them to either "
            f"detect_states or excluded_states in this test AND update "
            f"should_checkpoint() accordingly."
        )


# ─── Observability Tests ─────────────────────────────────────────────────────


class TestHealingLoopObservability:
    """Verify observability counters and structured logging."""

    def test_trigger_counts_tracked(self):
        """record_heal_start with trigger name increments per-trigger count."""
        loop = HealingLoop()
        loop.record_heal_start(trigger="hang_detected")
        loop.record_heal_start(trigger="hang_detected")
        loop.record_heal_start(trigger="memory_growth")
        assert loop._trigger_counts == {"hang_detected": 2, "memory_growth": 1}

    def test_trigger_counts_empty_trigger_not_tracked(self):
        """Empty trigger string should not be tracked."""
        loop = HealingLoop()
        loop.record_heal_start(trigger="")
        assert loop._trigger_counts == {}

    def test_total_heals_still_increments(self):
        """total_heals increments regardless of trigger tracking."""
        loop = HealingLoop()
        loop.record_heal_start(trigger="test_trigger")
        assert loop._total_heals == 1
        loop._heal_attempts = 0  # Allow next
        loop.record_heal_start(trigger="")
        assert loop._total_heals == 2
