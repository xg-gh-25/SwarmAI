"""Tests for the Slack Human Experience modules.

Tests cover:
1. HeartbeatManager — the placeholder message
1b. TurnText — which of a turn's text is the reply
2. HumanResponseFormatter — splitting long responses
3. Effort Calibration system prompt injection (channel-only)
"""
import asyncio

import pytest

from channels import heartbeat
from channels.heartbeat import (
    HeartbeatManager,
    TurnText,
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
    """The placeholder: posted, kept true, always taken away."""

    @pytest.fixture
    def fns(self, monkeypatch):
        monkeypatch.setattr(heartbeat, "REFRESH_SECONDS", 0.01)
        return MockHeartbeatFns()

    def manager(self, fns, **kw):
        return HeartbeatManager(post_fn=fns.post, update_fn=fns.update,
                                delete_fn=fns.delete, channel="C123", language="zh", **kw)

    @pytest.mark.asyncio
    async def test_it_shows_the_newest_line_once_and_goes(self, fns):
        hb = self.manager(fns)
        hb.start("看一下")
        await asyncio.sleep(0.05)
        hb.note("论文读完了，还差视频。")
        await asyncio.sleep(0.05)
        await hb.close()
        await hb.close()
        assert fns.messages == [("post", "看一下"), ("update", "论文读完了，还差视频。")]
        assert fns.deleted == ["ack_ts_123"]

    @pytest.mark.asyncio
    async def test_closed_while_it_is_being_posted_it_is_still_deleted(self, fns):
        sent, release = asyncio.Event(), asyncio.Event()

        async def slow_post(channel, text):
            sent.set()
            await release.wait()
            return "late_ts"
        fns.post = slow_post
        hb = self.manager(fns)
        hb.start("看一下")
        await sent.wait()
        closing = asyncio.create_task(hb.close())
        await asyncio.sleep(0.02)
        release.set()
        await asyncio.wait_for(closing, 2)
        assert fns.deleted == ["late_ts"]


    @pytest.mark.asyncio
    async def test_an_edit_under_way_is_not_cut_off(self, fns):
        """A refused edit runs the channel's recovery inside it (stop, then retry)."""
        editing, done = asyncio.Event(), asyncio.Event()

        async def edit(channel, ts, text):
            editing.set()
            await asyncio.sleep(0.05)
            done.set()
        fns.update = edit
        hb = self.manager(fns)
        hb.start("看一下")
        await asyncio.sleep(0)
        hb.note("读完了。")
        await asyncio.wait_for(editing.wait(), 2)
        await hb.close()
        await asyncio.wait_for(done.wait(), 2)


class TestTurnText:
    """Lines about the work leave the reply; content never does."""

    def turn(self, *parts):
        t, notes = TurnText(), []
        for p in parts:
            if p is None:
                notes.append(t.call())
            else:
                t.add(p)
        return t.reply(), [n for n in notes if n]

    def test_only_the_answer_is_the_reply(self):
        reply, notes = self.turn("我先看视频。", None, None, "论文读完了。", None, "结论：不照搬。")
        assert reply == "结论：不照搬。"
        assert notes == ["我先看视频。", "论文读完了。"]

    @pytest.mark.parametrize("content", [
        "Two causes.\n\nThe lock is held too long.", "原因：\n1、锁太久\n• 重试", "x" * 401])
    def test_content_written_before_a_call_stays(self, content):
        reply, notes = self.turn("Looking.", None, content, None, "Saved it.")
        assert reply == f"{content}\n\nSaved it."
        assert notes == ["Looking."]

    def test_a_short_answer_before_the_last_step_stays(self):
        answer = "The build failed because the token expired at 09:12. Rotating it fixes it; no code change."
        assert self.turn("Checking the calendar.", None, "At three.")[0] == "At three."
        assert self.turn("Looking.", None, answer, None, "Saved that.")[0] == f"{answer}\n\nSaved that."

    def test_a_block_that_comes_after_its_text_was_taken_is_not_repeated(self):
        t = TurnText()
        t.add("Which one?")
        t.keep()
        t.add_block("Which one?")
        t.add("Done.")
        assert t.reply() == "Which one?\n\nDone."

    def test_a_turn_that_ends_on_a_call_still_answers(self):
        assert self.turn("Looking.", None, "Sent it to the Hive.", None)[0] == "Sent it to the Hive."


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
