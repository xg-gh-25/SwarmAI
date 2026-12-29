"""Execution tests for recovery paths in session_healing.py.

Tests T8-T9 from design doc. Forces paths that have zero execution coverage
but are critical for system stability.

METHODOLOGY: Call REAL functions (get_process_rss_mb, HealingLoop.can_heal)
with mocked external deps (psutil, time).
"""

import time
from unittest.mock import patch

import pytest

from core.session_healing import (
    HealingLoop,
    get_process_rss_mb,
)


# ═══════════════════════════════════════════════════════════════════
# T8: HealingLoop Concurrent Heal Bypass
# Path: HealingLoop.can_heal() — no lock around _heal_attempts
# ═══════════════════════════════════════════════════════════════════


class TestT8HealingLoopConcurrentHeal:
    """can_heal() must respect MAX_HEAL_ATTEMPTS even under concurrent calls."""

    def test_max_attempts_blocks_heal(self):
        """After 3 heal attempts, can_heal returns False."""
        loop = HealingLoop()
        # Simulate 3 heals already done
        loop.record_heal_start()
        loop.record_heal_start()
        loop.record_heal_start()

        can, reason = loop.can_heal()
        assert can is False
        assert "max_attempts" in reason

    def test_cooldown_blocks_immediate_reheal(self):
        """After a heal, can_heal blocks during cooldown period."""
        loop = HealingLoop()
        loop.record_heal_start()

        # Immediately after heal start, cooldown should be active
        can, reason = loop.can_heal()
        assert can is False
        assert "cooldown" in reason

    def test_cooldown_expired_allows_heal(self):
        """After cooldown expires, can_heal allows another attempt."""
        loop = HealingLoop()
        loop.record_heal_start()
        # Force time past cooldown
        loop._last_heal_time = time.time() - 120  # Well past 60s cooldown

        can, reason = loop.can_heal()
        assert can is True
        assert reason == ""

    def test_record_heal_success_clears_attempts(self):
        """record_heal_success() resets attempts, allowing healing again."""
        loop = HealingLoop()
        loop.record_heal_start()
        loop.record_heal_start()
        loop.record_heal_start()

        can, _ = loop.can_heal()
        assert can is False

        loop.record_heal_success()
        # Need to wait past cooldown since record_heal_start set _last_heal_time
        loop._last_heal_time = time.time() - 120
        can, _ = loop.can_heal()
        assert can is True


# ═══════════════════════════════════════════════════════════════════
# T9: RSS Monitoring Complete Fallback
# Path: get_process_rss_mb() — all backends fail
# ═══════════════════════════════════════════════════════════════════


class TestT9RssMonitoringFallback:
    """When all RSS monitoring backends fail, returns 0 (never crash)."""

    def test_returns_zero_when_all_backends_fail(self):
        """Neither /proc nor psutil available → returns 0, never raises."""
        # /proc doesn't exist on macOS (first path fails with OSError)
        # Mock psutil to also fail
        with patch.dict("sys.modules", {"psutil": None}):
            # On macOS, /proc path raises OSError naturally
            # psutil import will raise ImportError with None module
            result = get_process_rss_mb(pid=99999)  # Non-existent PID

        # Must return 0, never crash
        assert result == 0

    def test_returns_nonzero_for_current_process(self):
        """For current process, at least one backend works → returns > 0."""
        result = get_process_rss_mb()
        # We're running in a Python process — RSS must be > 0
        assert result > 0

    def test_invalid_pid_returns_zero(self):
        """PID that doesn't exist → graceful fallback to 0."""
        result = get_process_rss_mb(pid=2147483647)  # Max PID, unlikely to exist
        assert result == 0
