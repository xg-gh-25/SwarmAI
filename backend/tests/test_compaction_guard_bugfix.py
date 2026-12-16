"""CompactionGuard bugfix regressions.

- Escalation persistence: ``reset()`` keeps the escalation level.
- Diversity stall: 20 identical calls escalate; 20 different reads do not.
- ``reset_all()`` fully resets all state.
- ``record_tool_call()`` never raises on malformed input.
- Single-tool repetition (identical consecutive calls) escalates.
"""
from __future__ import annotations


from core.compaction_guard import (
    CompactionGuard,
    EscalationLevel,
    _STALL_WINDOW,
)


class TestBugfixRegressions:

    def test_reset_preserves_escalation(self):
        """reset() should NOT wipe escalation level."""
        guard = CompactionGuard()
        guard._escalation = EscalationLevel.SOFT_WARN
        guard.reset()
        assert guard.escalation == EscalationLevel.SOFT_WARN

    def test_diversity_stall_detection_fires(self):
        """20 identical Read calls = 1 unique / 20 = 5% diversity → escalates.
        Normal research (20 different files) would NOT trigger this."""
        guard = CompactionGuard()
        for _ in range(_STALL_WINDOW):
            guard.record_tool_call("Read", {"path": "test.py"})
        level = guard.check()
        assert level in (
            EscalationLevel.SOFT_WARN,
            EscalationLevel.HARD_WARN,
            EscalationLevel.KILL,
        )

    def test_diverse_reads_do_not_trigger(self):
        """Reading 20 DIFFERENT files is healthy research, not a stall."""
        guard = CompactionGuard()
        for i in range(_STALL_WINDOW):
            guard.record_tool_call("Read", {"path": f"file_{i}.py"})
        assert guard.check() == EscalationLevel.MONITORING

    def test_reset_all_clears_everything(self):
        guard = CompactionGuard()
        guard._escalation = EscalationLevel.HARD_WARN
        guard.record_tool_call("Read", {"path": "x"})
        guard.reset_all()
        assert guard.escalation == EscalationLevel.MONITORING
        assert len(guard._tool_records) == 0

    def test_record_tool_call_never_raises(self):
        guard = CompactionGuard()
        guard.record_tool_call("Read", None)
        guard.record_tool_call("", "")
        guard.record_tool_call("Read", {"a": {"b": {"c": "d" * 10000}}})

    def test_single_tool_repetition_detection(self):
        """Six identical consecutive calls escalate."""
        guard = CompactionGuard()
        for _ in range(6):
            guard.record_tool_call("Read", {"path": "same_file.py"})
        assert guard.check() != EscalationLevel.MONITORING
