"""Tests for CompactionGuard — anti-loop protection.

Tests the CompactionGuard with:
- Graduated escalation (MONITORING → SOFT_WARN → HARD_WARN → KILL)
- Consecutive-repeat and diversity-stall loop detection
- Rich work summaries with input details
- SSE event builders
- Lifecycle (reset, reset_all)

Covers sub-tasks 1.1–1.10 of the compaction-guard-redesign spec.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest

from core.compaction_guard import (
    CompactionGuard,
    EscalationLevel,
    ToolRecord,
    _CONSEC_HARD,
    _CONSEC_KILL,
    _CONSEC_SOFT,
)


# ── 1.1: Enums, Data Models, Constants ──────────────────────────


class TestEnumsAndConstants:
    """Sub-task 1.1: Verify enums, dataclass, and constants."""

    def test_escalation_level_values(self):
        assert EscalationLevel.MONITORING.value == "monitoring"
        assert EscalationLevel.SOFT_WARN.value == "soft_warn"
        assert EscalationLevel.HARD_WARN.value == "hard_warn"
        assert EscalationLevel.KILL.value == "kill"

    def test_tool_record_fields(self):
        rec = ToolRecord(
            tool_name="Bash",
            input_hash="abc123",
            input_detail='{"command": "pytest"}',
        )
        assert rec.tool_name == "Bash"
        assert rec.input_hash == "abc123"
        assert rec.input_detail == '{"command": "pytest"}'
        assert isinstance(rec.timestamp, float)


# ── 1.2: Init and Properties ────────────────────────────────────


class TestInitAndProperties:
    """Sub-task 1.2: Verify __init__ state and properties."""

    def test_initial_escalation_is_monitoring(self):
        guard = CompactionGuard()
        assert guard.escalation == EscalationLevel.MONITORING

    def test_initial_collections_empty(self):
        guard = CompactionGuard()
        assert len(guard._recent_calls) == 0
        assert len(guard._tool_records) == 0


# ── 1.3: record_tool_call() ──────────────────────────────────────


class TestRecordToolCall:
    """Sub-task 1.3: Verify record_tool_call tracking."""

    def test_appends_to_recent_calls(self):
        guard = CompactionGuard()
        guard.record_tool_call("Bash", {"command": "pytest"})
        assert len(guard._recent_calls) == 1
        name, hash_ = guard._recent_calls[0]
        assert name == "Bash"
        assert isinstance(hash_, str)

    def test_appends_tool_record(self):
        guard = CompactionGuard()
        guard.record_tool_call("Bash", {"command": "pytest"})
        assert len(guard._tool_records) == 1
        rec = guard._tool_records[0]
        assert rec.tool_name == "Bash"
        assert isinstance(rec.input_hash, str)
        assert isinstance(rec.input_detail, str)

    def test_input_detail_truncated_to_200(self):
        guard = CompactionGuard()
        long_input = {"data": "x" * 500}
        guard.record_tool_call("Write", long_input)
        assert len(guard._tool_records[0].input_detail) <= 200

    def test_none_input_produces_empty_detail(self):
        guard = CompactionGuard()
        guard.record_tool_call("TodoWrite", None)
        assert guard._tool_records[0].input_detail == ""

    def test_string_input_detail(self):
        guard = CompactionGuard()
        guard.record_tool_call("Bash", "pytest -q")
        assert guard._tool_records[0].input_detail == "pytest -q"

    def test_duplicate_calls_tracked_in_sequence(self):
        guard = CompactionGuard()
        for _ in range(3):
            guard.record_tool_call("Bash", {"command": "pytest"})
        # The window has 3 entries (duplicates allowed), one identity
        assert len(guard._recent_calls) == 3
        assert len(set(guard._recent_calls)) == 1


# ── 1.7: check() ────────────────────────────────────────────────


class TestCheck:
    """Sub-task 1.7: Graduated escalation logic."""

    def test_one_call_is_monitoring(self):
        guard = CompactionGuard()
        guard.record_tool_call("Bash", {"command": "pytest"})
        assert guard.check() == EscalationLevel.MONITORING

    def test_layer0_kills_a_real_loop(self):
        """7 identical consecutive calls are a real loop and reach KILL."""
        guard = CompactionGuard()
        for _ in range(7):
            guard.record_tool_call("Bash", {"command": "pytest"})
        assert guard.check() == EscalationLevel.KILL

    def test_kill_stays_kill(self):
        guard = CompactionGuard()
        guard._escalation = EscalationLevel.KILL
        assert guard.check() == EscalationLevel.KILL
        assert guard.check() == EscalationLevel.KILL

    def test_no_loop_returns_monitoring(self):
        guard = CompactionGuard()
        # Only 2 calls — not enough for loop detection
        guard.record_tool_call("Bash", {"command": "pytest"})
        guard.record_tool_call("Read", {"file_path": "/a.py"})
        assert guard.check() == EscalationLevel.MONITORING

    def test_check_exception_returns_monitoring(self):
        """check() must never raise — returns MONITORING on error."""
        guard = CompactionGuard()
        guard.record_tool_call("Bash", {"command": "pytest"})
        # Corrupt internal state to force exception
        guard._recent_calls = None  # type: ignore
        assert guard.check() == EscalationLevel.MONITORING


# ── 1.8: work_summary() ─────────────────────────────────────────


class TestWorkSummary:
    """Sub-task 1.8: Rich work summary generation."""

    def test_empty_when_no_tools(self):
        guard = CompactionGuard()
        assert guard.work_summary() == ""

    def test_contains_tool_names_and_counts(self):
        guard = CompactionGuard()
        guard.record_tool_call("Bash", {"command": "pytest"})
        guard.record_tool_call("Read", {"file_path": "/a.py"})
        guard.record_tool_call("Bash", {"command": "echo done"})
        summary = guard.work_summary()
        assert "Bash: ×2" in summary
        assert "Read: ×1" in summary
        assert "3 total calls" in summary

    def test_states_what_ran_and_gives_no_stop_instruction(self):
        guard = CompactionGuard()
        guard.record_tool_call("Bash", {"command": "pytest"})
        summary = guard.work_summary()
        assert "Bash: ×1" in summary
        for word in ("CRITICAL", "Do NOT", "ask the user", "STOP"):
            assert word not in summary

    def test_sorted_by_count_descending(self):
        guard = CompactionGuard()
        for _ in range(5):
            guard.record_tool_call("Bash", {"command": f"echo {_}"})
        guard.record_tool_call("Read", {"file_path": "/a.py"})
        summary = guard.work_summary()
        bash_pos = summary.index("Bash")
        read_pos = summary.index("Read")
        assert bash_pos < read_pos

    def test_input_details_included(self):
        guard = CompactionGuard()
        guard.record_tool_call("Read", {"file_path": "/src/main.py"})
        summary = guard.work_summary()
        assert "/src/main.py" in summary

    def test_input_details_truncated_to_200(self):
        guard = CompactionGuard()
        long_path = "/very/long/" + "x" * 300
        guard.record_tool_call("Read", {"file_path": long_path})
        summary = guard.work_summary()
        # Each detail line should be ≤200 chars of content
        for line in summary.split("\n"):
            if line.strip().startswith("- "):
                detail = line.strip()[2:]  # Remove "- " prefix
                assert len(detail) <= 200

    def test_max_5_details_per_group(self):
        guard = CompactionGuard()
        for i in range(10):
            guard.record_tool_call("Read", {"file_path": f"/file_{i}.py"})
        summary = guard.work_summary()
        # Count detail lines for Read group
        detail_lines = [
            l for l in summary.split("\n")
            if l.strip().startswith("- ") and "file_" in l
        ]
        assert len(detail_lines) <= 5


# ── 1.9: build_guard_event() ─────────────────────────────────────


class TestBuildGuardEvent:
    """Sub-task 1.9: SSE event builder."""

    def test_monitoring_returns_none(self):
        guard = CompactionGuard()
        assert guard.build_guard_event(EscalationLevel.MONITORING) is None

    def test_soft_warn_event_structure(self):
        guard = CompactionGuard()
        event = guard.build_guard_event(EscalationLevel.SOFT_WARN)
        assert event is not None
        assert event["type"] == "compaction_guard"
        assert event["subtype"] == "soft_warn"
        assert "context_pct" not in event
        assert isinstance(event["message"], str)
        assert "pattern_description" in event

    def test_hard_warn_event_structure(self):
        guard = CompactionGuard()
        event = guard.build_guard_event(EscalationLevel.HARD_WARN)
        assert event is not None
        assert event["type"] == "compaction_guard"
        assert event["subtype"] == "hard_warn"

    def test_kill_event_structure(self):
        guard = CompactionGuard()
        event = guard.build_guard_event(EscalationLevel.KILL)
        assert event is not None
        assert event["type"] == "compaction_guard"
        assert event["subtype"] == "kill"
        assert "❌" in event["message"]

    def test_event_messages_differ_by_level(self):
        guard = CompactionGuard()
        soft = guard.build_guard_event(EscalationLevel.SOFT_WARN)
        hard = guard.build_guard_event(EscalationLevel.HARD_WARN)
        kill = guard.build_guard_event(EscalationLevel.KILL)
        assert soft["message"] != hard["message"]
        assert hard["message"] != kill["message"]

    def test_pattern_description_of_a_detection(self):
        guard = CompactionGuard()
        for _ in range(3):
            guard.record_tool_call("Bash", {"command": "pytest"})
        assert guard.check() == EscalationLevel.SOFT_WARN
        event = guard.build_guard_event(EscalationLevel.SOFT_WARN)
        assert event is not None
        assert "times" in event["pattern_description"]


# ── 1.10: reset() and reset_all() ───────────────────────────────


class TestResetLifecycle:
    """Sub-task 1.10: Lifecycle reset methods."""

    def test_reset_preserves_escalation(self):
        """reset() preserves escalation level (bugfix: was incorrectly clearing it)."""
        guard = CompactionGuard()
        guard._escalation = EscalationLevel.HARD_WARN
        guard.reset()
        assert guard.escalation == EscalationLevel.HARD_WARN

    def test_reset_clears_the_grace_counter(self):
        guard = CompactionGuard()
        guard._grace_calls_remaining = 3
        guard.reset()
        assert guard._grace_calls_remaining == 0

    def test_reset_preserves_tool_records(self):
        guard = CompactionGuard()
        guard.record_tool_call("Bash", {"command": "pytest"})
        guard.reset()
        assert len(guard._tool_records) == 1

    def test_reset_all_clears_everything(self):
        guard = CompactionGuard()
        guard._escalation = EscalationLevel.KILL
        guard.record_tool_call("Bash", {"command": "pytest"})
        guard.reset_all()
        assert guard.escalation == EscalationLevel.MONITORING
        assert len(guard._recent_calls) == 0
        assert len(guard._tool_records) == 0


# ── Hash Consistency ─────────────────────────────────────────────


class TestHashInput:
    """Hash determinism for deduplication."""

    def test_dict_order_independent(self):
        h1 = CompactionGuard._hash_input({"a": 1, "b": 2})
        h2 = CompactionGuard._hash_input({"b": 2, "a": 1})
        assert h1 == h2

    def test_none_consistent(self):
        assert CompactionGuard._hash_input(None) == "none"

    def test_string_hashed(self):
        h = CompactionGuard._hash_input("hello")
        assert isinstance(h, str)
        assert len(h) == 12

    def test_different_inputs_different_hashes(self):
        h1 = CompactionGuard._hash_input({"command": "pytest"})
        h2 = CompactionGuard._hash_input({"command": "echo hi"})
        assert h1 != h2


# ── Bash Command Normalization ────────────────────────────────────


class TestBashCommandNormalization:
    """Bash command normalization for loop detection.

    The pytest dead-loop bug: agent runs the same pytest command with
    different ``| tail -N`` suffixes, ``2>&1`` redirections, and ``cd``
    prefixes. Without normalization, each looks like a unique call and
    the guard never fires.
    """

    def test_strips_tail_suffix(self):
        n = CompactionGuard._normalize_bash_command
        assert n("python -m pytest tests/ -x -q | tail -20") == "python -m pytest tests/ -x -q"
        assert n("python -m pytest tests/ -x -q | tail -30") == "python -m pytest tests/ -x -q"
        assert n("python -m pytest tests/ | head -5") == "python -m pytest tests/"

    def test_strips_2_redirect(self):
        n = CompactionGuard._normalize_bash_command
        assert n("python -m pytest tests/ -x -q 2>&1") == "python -m pytest tests/ -x -q"

    def test_strips_tail_and_redirect_together(self):
        n = CompactionGuard._normalize_bash_command
        assert (
            n("python -m pytest tests/ -x -q 2>&1 | tail -20")
            == "python -m pytest tests/ -x -q"
        )

    def test_strips_cd_prefix(self):
        n = CompactionGuard._normalize_bash_command
        assert (
            n("cd ~/swarmai/backend && python -m pytest tests/")
            == "python -m pytest tests/"
        )

    def test_strips_rm_cleanup_prefix(self):
        n = CompactionGuard._normalize_bash_command
        assert (
            n("rm -f /tmp/lock 2>/dev/null; python -m pytest tests/")
            == "python -m pytest tests/"
        )

    def test_strips_combined_preamble(self):
        """The exact pattern from the dead-loop sample."""
        n = CompactionGuard._normalize_bash_command
        cmd1 = "cd ~/swarmai/backend && rm -f /private/tmp/claude-503/pytest_lock 2>/dev/null; python -m pytest tests/ -x -q 2>&1 | tail -20"
        cmd2 = "python -m pytest tests/ -x -q 2>&1 | tail -30"
        cmd3 = "python -m pytest tests/ -x -q"
        # All three should normalize to the same core command
        assert n(cmd1) == n(cmd2) == n(cmd3)

    def test_hash_equality_for_cosmetic_bash_variants(self):
        """Bash tool calls with cosmetic variations produce the same hash."""
        base = {"command": "python -m pytest tests/ -x -q"}
        with_tail = {"command": "python -m pytest tests/ -x -q 2>&1 | tail -20"}
        with_cd = {"command": "cd /foo && python -m pytest tests/ -x -q 2>&1 | tail -30"}
        with_rm = {"command": "rm -f /tmp/lock; python -m pytest tests/ -x -q"}

        h_base = CompactionGuard._hash_input(base)
        h_tail = CompactionGuard._hash_input(with_tail)
        h_cd = CompactionGuard._hash_input(with_cd)
        h_rm = CompactionGuard._hash_input(with_rm)

        assert h_base == h_tail == h_cd == h_rm

    def test_description_field_ignored_in_hash(self):
        """Bash tool 'description' varies per call but shouldn't affect hash."""
        cmd1 = {"command": "python -m pytest tests/", "description": "Run tests"}
        cmd2 = {"command": "python -m pytest tests/", "description": "Re-running the test suite"}
        assert CompactionGuard._hash_input(cmd1) == CompactionGuard._hash_input(cmd2)

    def test_non_bash_dicts_unchanged(self):
        """Non-Bash tool inputs (no 'command' key) hash as before."""
        inp = {"file_path": "/a.py", "content": "hello"}
        # Should still produce a valid hash without normalization
        h = CompactionGuard._hash_input(inp)
        assert isinstance(h, str) and len(h) == 12

    def test_preserves_meaningful_differences(self):
        """Different core commands must NOT normalize to the same hash."""
        h1 = CompactionGuard._hash_input({"command": "python -m pytest tests/"})
        h2 = CompactionGuard._hash_input({"command": "python -m pytest tests/ -k session"})
        assert h1 != h2

    def test_consecutive_repeat_catches_normalized_bash_loop(self):
        """Integration: 5 cosmetically different pytest runs trigger loop detection."""
        guard = CompactionGuard()

        # 5 different-looking but semantically identical pytest invocations
        variants = [
            {"command": "python -m pytest tests/ -x -q"},
            {"command": "python -m pytest tests/ -x -q 2>&1 | tail -20"},
            {"command": "cd /foo && python -m pytest tests/ -x -q 2>&1 | tail -30"},
            {"command": "rm -f /tmp/lock; python -m pytest tests/ -x -q"},
            {"command": "python -m pytest tests/ -x -q | tail -20"},
        ]
        for v in variants:
            guard.record_tool_call("Bash", v)

        # All 5 normalize to the same hash → 5 consecutive identical calls
        assert guard._consec_count == 5
        assert guard.check() != EscalationLevel.MONITORING

    def test_pipe_in_middle_preserved(self):
        """Pipes that are part of the core command (not tail/head) are preserved."""
        n = CompactionGuard._normalize_bash_command
        # grep | wc is core logic, not cosmetic
        result = n("grep -r TODO src/ | wc -l")
        assert "grep -r TODO src/ | wc -l" == result

    def test_empty_command(self):
        n = CompactionGuard._normalize_bash_command
        assert n("") == ""
        assert n("   ") == ""

    def test_chained_rm_prefixes(self):
        """Multiple rm -f cleanup commands chained with ; or &&."""
        n = CompactionGuard._normalize_bash_command
        result = n("rm -f /tmp/a; rm -f /tmp/b; python -m pytest")
        assert result == "python -m pytest"


# ── Consecutive Identical Call Detection ──────────────────────────


class TestConsecutiveRepeatDetection:
    """Layer 0: Consecutive identical call detection.

    Catches the pytest dead-loop at low context usage where:
    - No compaction → guard stays PASSIVE
    - Only 6-8 calls → diversity window (20) never fills
    - Context at ~8% → ACTIVE context gate (40%) never fires

    This detector needs only 3 consecutive identical calls. No window,
    no context gate, no phase dependency.
    """

    def test_constants(self):
        assert _CONSEC_SOFT == 3
        assert _CONSEC_HARD == 5
        assert _CONSEC_KILL == 7

    def test_below_threshold_returns_monitoring(self):
        guard = CompactionGuard()
        guard.record_tool_call("Bash", {"command": "pytest"})
        guard.record_tool_call("Bash", {"command": "pytest"})
        assert guard.check() == EscalationLevel.MONITORING

    def test_3_consecutive_triggers_soft_warn(self):
        guard = CompactionGuard()
        for _ in range(3):
            guard.record_tool_call("Bash", {"command": "pytest"})
        assert guard.check() == EscalationLevel.SOFT_WARN

    def test_5_consecutive_triggers_hard_warn(self):
        guard = CompactionGuard()
        for _ in range(5):
            guard.record_tool_call("Bash", {"command": "pytest"})
        assert guard.check() == EscalationLevel.HARD_WARN

    def test_7_consecutive_triggers_kill(self):
        guard = CompactionGuard()
        for _ in range(7):
            guard.record_tool_call("Bash", {"command": "pytest"})
        assert guard.check() == EscalationLevel.KILL

    def test_broken_by_different_call(self):
        """A different tool call resets the consecutive counter."""
        guard = CompactionGuard()
        guard.record_tool_call("Bash", {"command": "pytest"})
        guard.record_tool_call("Bash", {"command": "pytest"})
        guard.record_tool_call("Read", {"file_path": "/a.py"})  # break
        guard.record_tool_call("Bash", {"command": "pytest"})
        guard.record_tool_call("Bash", {"command": "pytest"})
        assert guard.check() == EscalationLevel.MONITORING

    def test_works_without_a_compaction(self):
        """The whole point: fires with no compaction at all."""
        guard = CompactionGuard()
        for _ in range(3):
            guard.record_tool_call("Bash", {"command": "pytest"})
        assert guard.check() == EscalationLevel.SOFT_WARN

    def test_normalized_bash_variants_are_consecutive(self):
        """Cosmetically different pytest commands count as consecutive."""
        guard = CompactionGuard()
        guard.record_tool_call("Bash", {"command": "python -m pytest tests/ -x -q"})
        guard.record_tool_call("Bash", {"command": "python -m pytest tests/ -x -q 2>&1 | tail -20"})
        guard.record_tool_call("Bash", {"command": "cd /foo && python -m pytest tests/ -x -q | tail -30"})
        # All 3 normalize to same hash → 3 consecutive
        assert guard.check() == EscalationLevel.SOFT_WARN

    def test_escalation_is_monotonic(self):
        """Once at HARD_WARN via consecutive, adding more calls escalates to KILL (after grace)."""
        guard = CompactionGuard()
        for _ in range(5):
            guard.record_tool_call("Bash", {"command": "pytest"})
        assert guard.check() == EscalationLevel.HARD_WARN
        # Drain grace window (3 calls)
        for _ in range(3):
            assert guard.check() == EscalationLevel.HARD_WARN
        guard.record_tool_call("Bash", {"command": "pytest"})
        guard.record_tool_call("Bash", {"command": "pytest"})
        assert guard.check() == EscalationLevel.KILL

    def test_pattern_description_set(self):
        """Pattern description includes tool name and count."""
        guard = CompactionGuard()
        for _ in range(3):
            guard.record_tool_call("Bash", {"command": "pytest"})
        guard.check()
        assert "Bash" in guard._last_pattern_desc
        assert "3" in guard._last_pattern_desc

    def test_reset_all_clears_consecutive(self):
        guard = CompactionGuard()
        for _ in range(3):
            guard.record_tool_call("Bash", {"command": "pytest"})
        guard.reset_all()
        assert guard._consec_count == 0
        assert guard._last_pair is None

    def test_e2e_pytest_dead_loop_scenario(self):
        """Full integration test: the exact pattern from the bug report.

        Agent at 8% context on 1M window, PASSIVE phase, runs pytest
        6 times with cosmetic variations. Guard must escalate.

        With grace period: after SOFT_WARN at call 3, the next 3 check()
        calls hold at SOFT_WARN. HARD_WARN requires draining the grace
        window first.
        """
        guard = CompactionGuard()
        guard._context_window = 1_000_000

        # The exact sequence from the bug report (normalized to same hash)
        commands = [
            "python -m pytest tests/ -x -q 2>&1 | tail -30",
            "python -m pytest tests/ -x -q 2>&1 | tail -20",
            "cd ~/swarmai/backend && python -m pytest tests/ -x -q 2>&1 | tail -20",
            "rm -f /private/tmp/claude-503/pytest_lock 2>/dev/null; python -m pytest tests/ -x -q 2>&1 | tail -30",
            "python -m pytest tests/ -x -q 2>&1 | tail -20",
            "python -m pytest tests/ -x -q",
        ]

        results = []
        for cmd in commands:
            guard.record_tool_call("Bash", {"command": cmd})
            results.append(guard.check())

        # Call 1-2: MONITORING (< 3 consecutive)
        assert results[0] == EscalationLevel.MONITORING
        assert results[1] == EscalationLevel.MONITORING
        # Call 3: SOFT_WARN (3 consecutive)
        assert results[2] == EscalationLevel.SOFT_WARN
        # Calls 4-5: grace window holds at SOFT_WARN
        assert results[3] == EscalationLevel.SOFT_WARN
        assert results[4] == EscalationLevel.SOFT_WARN
        # Call 6: still in grace (grace_calls_remaining was 3, decremented to 0 by call 5)
        # Grace expired at call 6, consecutive count is now 6 → HARD_WARN
        # But wait: call 6 is the last grace call (3→2→1→0 at calls 4,5,6)
        # So call 6 still returns SOFT_WARN (grace decrement)
        assert results[5] == EscalationLevel.SOFT_WARN
