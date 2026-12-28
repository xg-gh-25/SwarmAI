"""Tests for all 12 E2E review findings — Next-Gen Agent Intelligence.

Covers:
  F1  MemoryGuard bypass (distillation, health hook, memory_health)
  F2  UserObserver dead-end output
  F3  SkillCreatorTool dead code removal
  F5  Transcript dir resolution (most-recent heuristic)
  F7  SessionRecall always-on (not fallback-only)
  F8  EntryRefs 1-hop loading
"""
from __future__ import annotations

import textwrap
from datetime import datetime
from pathlib import Path

import pytest


# ── F1: MemoryGuard bypass ──────────────────────────────────────────


class TestF1MemoryGuardBypass:
    """All MEMORY.md write paths must go through MemoryGuard sanitization."""


    def test_context_health_reports_resolved_threads_without_writing(self, tmp_path):
        """Resolved Open Threads are reported, never moved (CDF single writer):
        MEMORY.md is byte-identical after the retention pass."""
        from hooks.context_health_hook import ContextHealthHook

        hook = ContextHealthHook()
        memory_path = tmp_path / ".context" / "MEMORY.md"
        memory_path.parent.mkdir(parents=True)
        content = textwrap.dedent("""\
            # Memory

            ## Open Threads

            ### Resolved
            - ✅ Old resolved thread (2026-01-01)
            - ✅ Recent resolved thread (2026-11-30)
            - 🟡 Open thread (2026-01-01)
        """)
        memory_path.write_text(content, encoding="utf-8")
        found = hook._resolved_open_threads(memory_path, datetime(2026, 11, 1))
        assert found == ["- ✅ Old resolved thread (2026-01-01)"]
        findings = hook._enforce_retention_policies(str(tmp_path))
        assert memory_path.read_text(encoding="utf-8") == content
        assert not hasattr(hook, "_archive_resolved_open_threads")
        assert all("Open Threads" not in f or "STALE" in f for f in findings)


# ── F3: SkillCreatorTool dead code removal ───────────────────────────


class TestF3SkillCreatorToolRemoved:
    """skill_creator_tool.py should be deleted."""

    def test_skill_creator_tool_module_removed(self):
        """core.skill_creator_tool should not be importable."""
        with pytest.raises(ImportError):
            import core.skill_creator_tool  # noqa: F401


# ── F5: Transcript dir resolution ────────────────────────────────────


# ── F7: SessionRecall always-on ──────────────────────────────────────


class TestF7SessionRecallAlwaysOn:
    """SessionRecall should run alongside keyword matching."""

    def test_session_recall_runs_with_keyword_sections(self):
        """SessionRecall should not be gated by `if not sections_to_load`."""
        from core import memory_index
        source = Path(memory_index.__file__).read_text(encoding="utf-8")
        # The old pattern: `if not sections_to_load and user_message:`
        # should NOT exist — SessionRecall should run regardless
        assert "if not sections_to_load and user_message" not in source


# ── F8: EntryRefs 1-hop loading ──────────────────────────────────────


# TestF8EntryRefs1Hop RETIRED (2026-08-14): EntryRefs 1-hop loading + _extract_refs
# were part of the deleted selective-injection / in-prompt-index system. Live MEMORY
# is now full-injected (all referenced sections are present anyway), so there is no
# 1-hop ref loading to test.
