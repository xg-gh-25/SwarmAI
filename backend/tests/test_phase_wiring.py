"""Tests for phase 1+2 wiring — import checks."""
from __future__ import annotations





class TestSessionRecallImportable:
    def test_session_recall_importable(self):
        from core.session_recall import SessionRecall
        assert SessionRecall is not None


class TestSkillMetricsImportable:
    def test_skill_metrics_importable(self):
        from core.skill_metrics import SkillMetricsStore
        assert SkillMetricsStore is not None


class TestMemoryGuardImportable:
    def test_memory_guard_importable(self):
        from core.memory_guard import MemoryGuard, ScanResult
        assert MemoryGuard is not None
        assert ScanResult is not None
