"""Tests for the Slack Human Experience modules.

Tests cover:
1. HeartbeatManager — phase progression, ack lifecycle
2. HumanResponseFormatter — splitting long responses
3. Effort Calibration system prompt injection (channel-only)
"""
import pytest

from channels.heartbeat import (
    HeartbeatManager,
    estimate_complexity,
    pick_ack,
    ACK_TEMPLATES,
)
from channels.response_formatter import HumanResponseFormatter


# ===========================================================================
# Heartbeat tests
# ===========================================================================

class MockHeartbeatFns:
    """Mock callables for heartbeat testing."""

    def __init__(self):
        self.messages: list[tuple[str, str]] = []  # (action, text)
        self.deleted: list[str] = []

    async def post(self, channel: str, text: str):
        self.messages.append(("post", text))
        return "ack_ts_123"

    async def update(self, channel: str, ts: str, text: str):
        self.messages.append(("update", text))

    async def delete(self, channel: str, ts: str):
        self.deleted.append(ts)


class TestHeartbeatManager:
    """Test heartbeat lifecycle."""

    @pytest.mark.asyncio
    async def test_post_ack(self):
        fns = MockHeartbeatFns()
        hb = HeartbeatManager(
            post_fn=fns.post, update_fn=fns.update,
            delete_fn=fns.delete, channel="C123",
        )
        ts = await hb.post_ack("看一下")
        assert ts == "ack_ts_123"
        assert hb.ack_ts == "ack_ts_123"
        assert fns.messages[0] == ("post", "看一下")

    @pytest.mark.asyncio
    async def test_delete_ack(self):
        fns = MockHeartbeatFns()
        hb = HeartbeatManager(
            post_fn=fns.post, update_fn=fns.update,
            delete_fn=fns.delete, channel="C123",
        )
        await hb.post_ack("看一下")
        await hb.delete_ack()
        assert "ack_ts_123" in fns.deleted
        assert hb.ack_ts is None


class TestComplexityEstimation:
    """Test request complexity classification."""

    def test_quick_short_question(self):
        assert estimate_complexity("几点了?") == "quick"
        assert estimate_complexity("CI green?") == "quick"

    def test_medium_normal_question(self):
        assert estimate_complexity("帮我看下昨天的 deploy 有没有问题") == "medium"

    def test_heavy_research_keywords(self):
        assert estimate_complexity("dive deep into the compaction issue") == "heavy"
        assert estimate_complexity("全面分析一下这个 bug") == "heavy"
        assert estimate_complexity("深入看看这个问题") == "heavy"

    def test_pick_ack_returns_string(self):
        for level in ("quick", "medium", "heavy"):
            for lang in ("zh", "en"):
                ack = pick_ack(level, lang)
                assert isinstance(ack, str)
                assert len(ack) > 0
                assert ack in ACK_TEMPLATES[lang][level]


# ===========================================================================
# ResponseFormatter tests
# ===========================================================================

class TestHumanResponseFormatter:
    """Test response splitting."""

    @pytest.fixture
    def formatter(self):
        return HumanResponseFormatter(max_single_msg=200, max_segment=300)

    def test_short_response_single_message(self, formatter):
        text = "The bug is in session_unit.py line 42."
        segments = formatter.format(text)
        assert len(segments) == 1
        assert segments[0] == text

    def test_empty_response(self, formatter):
        segments = formatter.format("")
        assert segments == ["(No response)"]

    def test_long_response_splits_on_paragraphs(self, formatter):
        text = "First paragraph with enough content to exceed the limit." + "x" * 100
        text += "\n\n"
        text += "Second paragraph with more details." + "y" * 100
        text += "\n\n"
        text += "Third paragraph conclusion." + "z" * 100
        segments = formatter.format(text)
        assert len(segments) >= 2

    def test_never_splits_code_block(self):
        formatter = HumanResponseFormatter(max_single_msg=50, max_segment=100)
        text = "Here's the code:\n\n```python\ndef foo():\n    return 42\n```\n\nDone."
        segments = formatter.format(text)
        # Code block should be intact in one segment
        found_code = False
        for seg in segments:
            if "```python" in seg and "```" in seg[seg.index("```python") + 10:]:
                found_code = True
        assert found_code

    def test_splits_on_headers(self):
        formatter = HumanResponseFormatter(max_single_msg=50, max_segment=100)
        text = "Introduction text here.\n\n## Section One\n\nContent of section one.\n\n## Section Two\n\nContent of section two."
        segments = formatter.format(text)
        assert len(segments) >= 2

    def test_default_max_values(self):
        formatter = HumanResponseFormatter()
        assert formatter.max_single_msg == 2000
        assert formatter.max_segment == 3000
