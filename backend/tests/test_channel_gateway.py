"""Tests for channel gateway: slot isolation, per-channel sessions, sender identity, permissions.

Covers acceptance criteria:
  AC1: compute_max_tabs floor 3 (1 chat + 1 Swarm Out + 1 channel), channel slot dedicated
  AC2: Channel never evicts/queues chat tabs
  AC3: Per-channel session isolation + idle TTL
  AC5: Gateway tests >= 15 cases
  AC6: Sender identity + permission tiers (red team fix)

Methodology: TDD RED phase — all tests written before implementation.
"""
from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def gateway():
    """Fresh ChannelGateway instance (no DB, no adapters started)."""
    from channels.gateway import ChannelGateway
    return ChannelGateway()


@pytest.fixture
def mock_db(monkeypatch):
    """Patch database module with async mocks for channel tables."""
    mock = MagicMock()
    mock.channels = MagicMock()
    mock.channels.get = AsyncMock(return_value=None)
    mock.channels.list = AsyncMock(return_value=[])
    mock.channels.update = AsyncMock()
    mock.channel_sessions = MagicMock()
    mock.channel_sessions.find_by_external = AsyncMock(return_value=None)
    mock.channel_sessions.put = AsyncMock()
    mock.channel_sessions.update = AsyncMock()
    mock.channel_sessions.delete = AsyncMock()
    mock.channel_sessions.count_by_channel = AsyncMock(return_value=0)
    mock.channel_messages = MagicMock()
    mock.channel_messages.put = AsyncMock()
    monkeypatch.setattr("channels.gateway.db", mock)
    return mock


# ===================================================================
# AC1: compute_max_tabs floor 3, channel slot dedicated
# ===================================================================

class TestSlotIsolation:
    """Slot isolation: floor of 3 tabs, dedicated channel slot."""

    def test_compute_max_tabs_minimum_is_3(self):
        """compute_max_tabs never returns less than 3 (1 chat + 1 Swarm Out + 1 channel)."""
        from core.resource_monitor import ResourceMonitor

        rm = ResourceMonitor()
        # Even under extreme memory pressure, the floor holds
        with patch.object(rm, "system_memory") as mock_mem:
            mock_mem.return_value = MagicMock(
                total=8 * 1024 * 1024 * 1024,  # 8GB
                used=7.9 * 1024 * 1024 * 1024,  # 7.9GB used (extreme pressure)
                percent_used=98.75,
                pressure_level="critical",
            )
            result = rm.compute_max_tabs()
            assert result >= 3, f"compute_max_tabs returned {result}, expected >= 3"

    def test_compute_max_tabs_normal_memory(self):
        """Normal memory: compute_max_tabs returns expected range [3, 8]."""
        from core.resource_monitor import ResourceMonitor

        rm = ResourceMonitor()
        with patch.object(rm, "system_memory") as mock_mem:
            mock_mem.return_value = MagicMock(
                total=36 * 1024 * 1024 * 1024,  # 36GB
                used=10 * 1024 * 1024 * 1024,   # 10GB used
                percent_used=27.8,
                pressure_level="nominal",
            )
            result = rm.compute_max_tabs()
            assert 3 <= result <= 8

    def test_session_unit_has_is_channel_session_flag(self):
        """SessionUnit must have is_channel_session attribute."""
        from core.session_unit import SessionUnit

        unit = SessionUnit(
            session_id="test-123",
            agent_id="default",
            on_state_change=lambda *a: None,
        )
        assert hasattr(unit, "is_channel_session"), (
            "SessionUnit missing is_channel_session flag"
        )
        # Default should be False (chat tabs)
        assert unit.is_channel_session is False


# ===================================================================
# AC2: Channel never evicts/queues chat tabs
# ===================================================================

class TestChannelSlotSeparation:
    """Channel conversations must not compete with chat tabs for slots."""

    @pytest.mark.asyncio
    async def test_channel_acquire_slot_uses_dedicated_pool(self):
        """Channel session acquires from channel pool, not chat pool."""
        from core.session_router import SessionRouter
        from core.session_unit import SessionUnit, SessionState

        router = SessionRouter(prompt_builder=MagicMock())

        # Create a chat unit that's STREAMING (protected)
        chat_unit = SessionUnit("chat-1", "default", on_state_change=lambda *a: None)
        chat_unit.is_channel_session = False
        chat_unit.state = SessionState.STREAMING
        # is_alive is state-based: STREAMING → True
        router._units["chat-1"] = chat_unit

        # Create a channel unit requesting a slot
        channel_unit = SessionUnit("channel-1", "default", on_state_change=lambda *a: None)
        channel_unit.is_channel_session = True
        router._units["channel-1"] = channel_unit

        with patch("core.resource_monitor.resource_monitor") as mock_rm:
            mock_rm.compute_max_tabs.return_value = 2
            mock_rm.spawn_budget.return_value = MagicMock(can_spawn=True)

            result = await router._acquire_slot(channel_unit)
            # Channel should get its dedicated slot without touching the chat slot
            assert result in ("ready", "queued")

    @pytest.mark.asyncio
    async def test_chat_eviction_never_touches_channel_slot(self):
        """_evict_idle for chat must never evict a channel IDLE session."""
        from core.session_router import SessionRouter
        from core.session_unit import SessionUnit, SessionState

        router = SessionRouter(prompt_builder=MagicMock())

        # Channel unit sitting IDLE
        channel_unit = SessionUnit("ch-1", "default", on_state_change=lambda *a: None)
        channel_unit.is_channel_session = True
        channel_unit.state = SessionState.IDLE
        # is_alive is state-based: IDLE → True
        router._units["ch-1"] = channel_unit

        # Chat unit requesting eviction
        chat_requester = SessionUnit("chat-new", "default", on_state_change=lambda *a: None)
        chat_requester.is_channel_session = False
        router._units["chat-new"] = chat_requester

        # _evict_idle should NOT evict the channel unit when called for chat
        evicted = await router._evict_idle(exclude=chat_requester)
        # Channel unit should still be alive (not evicted for chat)
        assert channel_unit.state == SessionState.IDLE, (
            "Channel IDLE was evicted by chat — violates slot isolation"
        )

    @pytest.mark.asyncio
    async def test_channel_queue_when_another_channel_streaming(self):
        """When channel slot is STREAMING, new channel message queues (not steals chat)."""
        from core.session_router import SessionRouter
        from core.session_unit import SessionUnit, SessionState

        router = SessionRouter(prompt_builder=MagicMock())

        # Channel unit 1 is STREAMING
        ch1 = SessionUnit("ch-1", "default", on_state_change=lambda *a: None)
        ch1.is_channel_session = True
        ch1.state = SessionState.STREAMING
        # is_alive is state-based: STREAMING → True
        router._units["ch-1"] = ch1

        # Channel unit 2 wants a slot
        ch2 = SessionUnit("ch-2", "default", on_state_change=lambda *a: None)
        ch2.is_channel_session = True
        router._units["ch-2"] = ch2

        with patch("core.resource_monitor.resource_monitor") as mock_rm:
            mock_rm.compute_max_tabs.return_value = 2

            # Should queue (not steal from chat or kill streaming channel)
            # We set a short timeout to avoid test hanging
            router.QUEUE_TIMEOUT = 0.1
            result = await router._acquire_slot(ch2)
            assert result == "timeout", (
                "Channel should queue when another channel is STREAMING"
            )


# ===================================================================
# AC3: Per-channel session isolation + idle TTL
# ===================================================================

class TestPerChannelSessionIsolation:
    """Each (channel_id, external_chat_id) gets its own session. No cross-channel sharing."""

    @pytest.mark.asyncio
    async def test_different_channels_get_different_sessions(self, gateway, mock_db):
        """Same user in Slack DM and Slack channel gets separate sessions."""
        mock_db.channel_sessions.find_by_external.return_value = None

        with patch("channels.gateway.session_manager") as mock_sm:
            mock_sm.store_session = AsyncMock()
            sid1, _, _, _ = await gateway._resolve_session(
                channel_id="slack-ch-1",
                agent_id="default",
                external_chat_id="D017ZD4PUKT",  # DM
                external_sender_id="REDACTED_ID1",
                external_thread_id=None,
                sender_display_name="XG",
            )

            sid2, _, _, _ = await gateway._resolve_session(
                channel_id="slack-ch-1",
                agent_id="default",
                external_chat_id="C0AQ2EJTRLY",  # Channel
                external_sender_id="REDACTED_ID1",
                external_thread_id=None,
                sender_display_name="XG",
            )

            assert sid1 != sid2, "Different chat_ids must get different sessions"

    @pytest.mark.asyncio
    async def test_threaded_messages_get_separate_session(self, gateway, mock_db):
        """Slack thread messages get their own session."""
        mock_db.channel_sessions.find_by_external.return_value = None

        with patch("channels.gateway.session_manager") as mock_sm:
            mock_sm.store_session = AsyncMock()
            sid_top, _, _, _ = await gateway._resolve_session(
                channel_id="slack-ch-1",
                agent_id="default",
                external_chat_id="D017ZD4PUKT",
                external_sender_id="REDACTED_ID1",
                external_thread_id=None,
                sender_display_name="XG",
            )

            sid_thread, _, _, _ = await gateway._resolve_session(
                channel_id="slack-ch-1",
                agent_id="default",
                external_chat_id="D017ZD4PUKT",
                external_sender_id="REDACTED_ID1",
                external_thread_id="1234567890.123456",
                sender_display_name="XG",
            )

            assert sid_thread != sid_top, (
                "Threaded messages must have separate sessions"
            )

    @pytest.mark.asyncio
    async def test_existing_session_reused_within_ttl(self, gateway, mock_db):
        """Within TTL, existing channel_session is reused (same session_id)."""
        from datetime import datetime
        mock_db.channel_sessions.find_by_external.return_value = {
            "id": "cs-1",
            "session_id": "sid-existing",
            "message_count": 4,
            "last_message_at": datetime.now().isoformat(),  # Fresh
        }

        sid, csid, is_new, prior = await gateway._resolve_session(
            channel_id="slack-ch-1",
            agent_id="default",
            external_chat_id="D017ZD4PUKT",
            external_sender_id="REDACTED_ID1",
            external_thread_id=None,
            sender_display_name="XG",
        )
        assert sid == "sid-existing"
        assert csid == "cs-1"
        assert is_new is False
        assert prior is None, "No rotation — prior_session_id should be None"

    @pytest.mark.asyncio
    async def test_stale_session_rotated_after_ttl(self, gateway, mock_db):
        """After TTL expires, a fresh session is created via in-place update."""
        from datetime import datetime, timedelta

        stale_time = (
            datetime.now() - timedelta(seconds=gateway._CHANNEL_SESSION_IDLE_TTL_S + 60)
        ).isoformat()

        mock_db.channel_sessions.find_by_external.return_value = {
            "id": "cs-stale",
            "session_id": "sid-stale",
            "message_count": 20,
            "last_message_at": stale_time,
        }

        with patch("channels.gateway.session_manager") as mock_sm:
            mock_sm.store_session = AsyncMock()
            sid, csid, is_new, prior = await gateway._resolve_session(
                channel_id="slack-ch-1",
                agent_id="default",
                external_chat_id="D017ZD4PUKT",
                external_sender_id="REDACTED_ID1",
                external_thread_id=None,
                sender_display_name="XG",
            )

            # Must be a NEW session, not the stale one
            assert sid != "sid-stale", "Stale session should be rotated"
            assert is_new is True
            # Channel_session row reused (updated in-place), not deleted+recreated
            assert csid == "cs-stale", "Should reuse existing channel_session row"
            mock_db.channel_sessions.delete.assert_not_called()
            mock_db.channel_sessions.update.assert_called_once()
            update_args = mock_db.channel_sessions.update.call_args
            assert update_args[0][0] == "cs-stale"
            assert update_args[0][1]["session_id"] == sid
            assert update_args[0][1]["message_count"] == 0
            # Prior session ID carried forward for conversation continuity
            assert prior == "sid-stale", "Old session_id must be returned for context injection"

    def test_is_session_stale_within_ttl(self, gateway):
        """Session within TTL is not stale."""
        from datetime import datetime
        recent = datetime.now().isoformat()
        assert gateway._is_session_stale(recent) is False

    def test_is_session_stale_beyond_ttl(self, gateway):
        """Session beyond TTL (12h) is stale."""
        from datetime import datetime, timedelta
        old = (datetime.now() - timedelta(hours=13)).isoformat()
        assert gateway._is_session_stale(old) is True

    def test_is_session_stale_invalid_timestamp(self, gateway):
        """Invalid timestamp treated as not stale (safe default)."""
        assert gateway._is_session_stale("not-a-date") is False
        assert gateway._is_session_stale("") is False


# ===================================================================
# Gateway: generic channel_context + MCP injection
# ===================================================================

class TestGenericChannelContext:
    """Gateway should build generic channel_context (not hardcoded to one adapter)."""

    @pytest.mark.asyncio
    async def test_channel_context_includes_slack_keys(self, gateway, mock_db):
        """channel_context for Slack includes bot_token, not app_id/app_secret."""
        from channels.base import InboundMessage

        mock_db.channels.get.return_value = {
            "id": "slack-1",
            "channel_type": "slack",
            "agent_id": "default",
            "config": json.dumps({
                "bot_token": "xoxb-test",
                "app_token": "xapp-test",
            }),
            "access_mode": "open",
            "rate_limit_per_minute": 10,
            "enable_skills": False,
            "enable_mcp": True,
        }

        msg = InboundMessage(
            channel_id="slack-1",
            external_chat_id="D017ZD4PUKT",
            external_sender_id="REDACTED_ID1",
            text="hello",
            metadata={"chat_type": "im", "message_type": "text"},
        )

        # We need to intercept the channel_context passed to run_conversation
        captured_context = {}

        async def mock_run_conversation(**kwargs):
            captured_context.update(kwargs.get("channel_context", {}))
            yield {"type": "assistant", "content": [{"type": "text", "text": "hi"}]}
            yield {"type": "result", "subtype": "success"}

        with patch.object(gateway, "_resolve_session", new=AsyncMock(return_value=("sid-1", "csid-1", True, None))):
            with patch("channels.gateway.session_registry") as mock_sr:
                mock_sr.session_router.run_conversation = mock_run_conversation
                with patch.object(gateway, "_prepare_message_text", new=AsyncMock(return_value="hello")):
                    await gateway.handle_inbound_message(msg)

        assert captured_context.get("channel_type") == "slack"
        assert captured_context.get("bot_token") == "xoxb-test"
        # G4 (knowledge-delivery-gaps §3.3): the router's channel recall rule reads it
        assert captured_context.get("chat_type") == "im"

    @pytest.mark.asyncio
    async def test_a_redelivered_message_is_one_send_and_gets_no_second_reply(self, gateway, mock_db):
        """The platform message id is the send's client_id (core/send_requests); the
        router answers a redelivery with a duplicate receipt, and the gateway posts
        nothing for it (the first delivery's turn replies)."""
        from channels.base import InboundMessage
        from core.send_requests import channel_client_id

        mock_db.channels.get.return_value = {
            "id": "slack-1", "channel_type": "slack", "agent_id": "default",
            "config": json.dumps({"bot_token": "xoxb-test"}), "access_mode": "open",
            "rate_limit_per_minute": 10, "enable_skills": False, "enable_mcp": False,
        }
        msg = InboundMessage(channel_id="slack-1", external_chat_id="D017ZD4PUKT",
                             external_sender_id="REDACTED_ID1", external_message_id="1729600000.0001",
                             text="hello", metadata={"chat_type": "im", "message_type": "text"})
        adapter = AsyncMock()
        gateway._adapters["slack-1"] = adapter
        seen: list = []
        mcp: list = []

        async def duplicate(**kwargs):
            seen.append(kwargs.get("client_id"))
            mcp.append(kwargs.get("enable_mcp"))
            yield {"type": "accepted", "duplicate": True, "clientId": kwargs.get("client_id"),
                   "sessionId": "sid-1", "status": "persisted", "queued": False}

        with patch.object(gateway, "_resolve_session", new=AsyncMock(return_value=("sid-1", "csid-1", False, None))):
            with patch("channels.gateway.session_registry") as mock_sr:
                mock_sr.session_router.run_conversation = duplicate
                with patch.object(gateway, "_prepare_message_text", new=AsyncMock(return_value="hello")):
                    await gateway.handle_inbound_message(msg)

        assert seen == [channel_client_id("slack", "slack-1", "D017ZD4PUKT", "1729600000.0001")]
        # the session carries MCP tools whatever the channel row's old enable_mcp says
        assert mcp == [True]
        # at most this delivery's ack ("let me look"), taken back again; never a reply
        sent = [c.args[0].text for c in adapter.send_message.await_args_list]
        assert len(sent) <= 1
        if sent:
            adapter._slack_client.chat_delete.assert_called_once()

    @pytest.mark.asyncio
    async def test_a_dispatch_card_reaches_the_reply_as_text(self, gateway, mock_db):
        """A channel cannot render the swarm_out_dispatch card (core/swarm_out_card):
        its text form is appended to the reply the channel gets."""
        from channels.base import InboundMessage
        mock_db.channels.get.return_value = {
            "id": "slack-1", "channel_type": "slack", "agent_id": "default",
            "config": json.dumps({"bot_token": "xoxb-test"}), "access_mode": "open",
            "rate_limit_per_minute": 10, "enable_skills": False, "enable_mcp": False,
        }
        msg = InboundMessage(channel_id="slack-1", external_chat_id="D017ZD4PUKT",
                             external_sender_id="REDACTED_ID1", external_message_id="1729600000.0002",
                             text="send it to a Hive", metadata={"chat_type": "im", "message_type": "text"})
        adapter = AsyncMock()
        gateway._adapters["slack-1"] = adapter

        async def run(**kwargs):
            yield {"type": "assistant", "content": [{"type": "text", "text": "Sent it to explorer."}]}
            yield {"type": "assistant", "model": None, "content": [{"type": "swarm_out_dispatch", "ok": True,
                   "text": "✓ Dispatched to a Hive: weekly report\n• Hive: explorer"}]}
            yield {"type": "result", "subtype": "success"}

        with patch.object(gateway, "_resolve_session", new=AsyncMock(return_value=("sid-1", "csid-1", False, None))):
            with patch("channels.gateway.session_registry") as mock_sr:
                mock_sr.session_router.run_conversation = run
                with patch.object(gateway, "_prepare_message_text", new=AsyncMock(return_value="x")):
                    await gateway.handle_inbound_message(msg)

        posted = " ".join(str(c) for c in adapter.method_calls)
        assert "Sent it to explorer." in posted and "Dispatched to a Hive: weekly report" in posted

    @pytest.mark.asyncio
    @pytest.mark.parametrize("chat_type,after_question", [("im", False), ("im", True), ("channel", False)])
    async def test_a_dispatch_card_in_a_dm_after_a_question_and_in_a_group(self, gateway, mock_db,
                                                                         chat_type, after_question):
        """The card's text also reaches the reply when the dispatch came after an
        auto-answered question (the follow-up loop); a group gets only its first and
        last line (no brief, acceptance or repositories for everyone there)."""
        from channels.base import InboundMessage
        mock_db.channels.get.return_value = {
            "id": "slack-1", "channel_type": "slack", "agent_id": "default",
            "config": json.dumps({"bot_token": "xoxb-test"}), "access_mode": "open",
            "rate_limit_per_minute": 10, "enable_skills": False, "enable_mcp": False,
        }
        msg = InboundMessage(channel_id="slack-1", external_chat_id="C017ZD4PUKT",
                             external_sender_id="REDACTED_ID1", external_message_id="1729600000.0003",
                             text="send it", metadata={"chat_type": chat_type, "message_type": "text"})
        adapter = AsyncMock()
        gateway._adapters["slack-1"] = adapter
        card = {"type": "assistant", "model": None, "content": [{"type": "swarm_out_dispatch", "ok": True,
                "text": "✓ Dispatched to a Hive: weekly report\nSECRET brief\n• Done when: SECRET\nProgress and results: (dispatch so_1)"}]}

        async def run(**kwargs):
            if after_question:
                yield {"type": "ask_user_question", "toolUseId": "q1",
                       "questions": [{"question": "Which Brain?", "options": [{"label": "SwarmAI"}]}]}
                return
            yield card
            yield {"type": "result", "subtype": "success"}

        async def answer(*a, **k):
            yield card
            yield {"type": "result", "subtype": "success"}

        with patch.object(gateway, "_resolve_session", new=AsyncMock(return_value=("sid-1", "csid-1", False, None))):
            with patch("channels.gateway.session_registry") as mock_sr:
                mock_sr.session_router.run_conversation = run
                mock_sr.session_router.answer_in_code = answer   # an unattended pick, answered_by="auto"
                with patch.object(gateway, "_prepare_message_text", new=AsyncMock(return_value="x")):
                    with patch.object(gateway, "_should_reply", new=AsyncMock(return_value=True)):
                        await gateway.handle_inbound_message(msg)

        posted = " ".join(str(c) for c in adapter.method_calls)
        assert "Dispatched to a Hive: weekly report" in posted and "dispatch so_1" in posted
        assert ("SECRET" in posted) is (chat_type == "im")

    @pytest.mark.asyncio
    @pytest.mark.parametrize("ending", ["text", "error", "raises"])
    async def test_a_question_is_answered_when_the_config_comes_decoded(self, gateway, mock_db, ending):
        """The database returns the channel's config as a dict (SQLiteTable decodes JSON
        columns). Every question the agent asks must still get its automatic answer, one
        after another, and the reply holds what was written before and after them. A
        continuation that fails is said to have failed."""
        from channels.base import InboundMessage
        mock_db.channels.get.return_value = {
            "id": "slack-1", "channel_type": "slack", "agent_id": "default",
            "config": {"bot_token": "[REDACTED]"}, "access_mode": "open",
            "rate_limit_per_minute": 10, "enable_skills": False, "enable_mcp": False,
        }
        msg = InboundMessage(channel_id="slack-1", external_chat_id="D017ZD4PUKT",
                             external_sender_id="REDACTED_ID1", external_message_id="1729600000.0005",
                             text="which one?", metadata={"chat_type": "im", "message_type": "text"})
        adapter = AsyncMock()
        gateway._adapters["slack-1"] = adapter
        answered = []

        def said(text):
            return ({"type": "text_delta", "text": text},
                    {"type": "assistant", "content": [{"type": "text", "text": text}]})

        async def run(**kwargs):
            for ev in said("Let me ask."):
                yield ev
            yield {"type": "ask_user_question", "toolUseId": "q1",
                   "questions": [{"question": "Which Brain?", "options": [{"label": "SwarmAI"}]}]}

        async def answer(session_id, text, **k):
            answered.append((json.loads(text), k["tool_use_id"], k["answered_by"]))
            if k["tool_use_id"] == "q1":
                yield {"type": "ask_user_question", "toolUseId": "q2",
                       "questions": [{"question": "Now?", "options": [{"label": "Yes"}]}]}
                return
            if ending == "raises":
                raise RuntimeError("no client")
            if ending == "error":
                yield {"type": "error", "error": "model gone"}
                return
            for ev in said("SwarmAI it is."):
                yield ev
            yield {"type": "result", "subtype": "success"}

        with patch.object(gateway, "_resolve_session", new=AsyncMock(return_value=("sid-1", "csid-1", False, None))):
            with patch("channels.gateway.session_registry") as mock_sr:
                mock_sr.session_router.run_conversation = run
                mock_sr.session_router.answer_in_code = answer
                await gateway.handle_inbound_message(msg)

        assert answered == [({"Which Brain?": "SwarmAI"}, "q1", "auto"), ({"Now?": "Yes"}, "q2", "auto")]
        posted = " ".join(str(c) for c in adapter.method_calls)
        logged = mock_db.channel_messages.put.await_args_list[-1].args[0]
        if ending == "text":
            assert "Let me ask." in posted and "SwarmAI it is." in posted and logged["status"] == "sent"
        else:
            assert "Sorry, " in posted and logged["status"] == "error"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("chat_type", ["im", "channel"])
    async def test_a_plan_card_reaches_the_reply_as_text(self, gateway, mock_db, chat_type):
        """A plan card (core/swarm_out_plan_card) cannot be drawn in a channel either: a
        DM gets its text with the plan's layers, a group its first and last line."""
        from channels.base import InboundMessage
        mock_db.channels.get.return_value = {
            "id": "slack-1", "channel_type": "slack", "agent_id": "default",
            "config": json.dumps({"bot_token": "xoxb-test"}), "access_mode": "open",
            "rate_limit_per_minute": 10, "enable_skills": False, "enable_mcp": False,
        }
        msg = InboundMessage(channel_id="slack-1", external_chat_id="C017ZD4PUKT",
                             external_sender_id="REDACTED_ID1", external_message_id="1729600000.0004",
                             text="send them", metadata={"chat_type": chat_type, "message_type": "text"})
        adapter = AsyncMock()
        gateway._adapters["slack-1"] = adapter

        async def run(**kwargs):
            yield {"type": "assistant", "model": None, "content": [{"type": "swarm_out_plan", "compact": False,
                   "text": "✓ Dispatched W1, W2 to Hives · plan pl_0123abcd · r6 · 2 packages\n"
                           "layer 0  W1 sent   W2 sent\nProgress and results: Swarm Out in SwarmAI (plan pl_0123abcd)"}]}
            yield {"type": "result", "subtype": "success"}

        with patch.object(gateway, "_resolve_session", new=AsyncMock(return_value=("sid-1", "csid-1", False, None))):
            with patch("channels.gateway.session_registry") as mock_sr:
                mock_sr.session_router.run_conversation = run
                with patch.object(gateway, "_prepare_message_text", new=AsyncMock(return_value="x")):
                    with patch.object(gateway, "_should_reply", new=AsyncMock(return_value=True)):
                        await gateway.handle_inbound_message(msg)

        posted = " ".join(str(c) for c in adapter.method_calls)
        assert "Dispatched W1, W2 to Hives" in posted and "Swarm Out in SwarmAI (plan pl_0123abcd)" in posted
        assert ("layer 0" in posted) is (chat_type == "im")

    @pytest.mark.asyncio
    @pytest.mark.parametrize("second", ["also check CI", "算了，看下 CI", "stop"])
    async def test_a_message_sent_while_busy_is_answered_next(self, gateway, mock_db, second):
        """A message that arrives while the assistant works on another one of the same chat
        waits for it, then runs as its own turn, with its own sender, and gets a reply."""
        from channels.base import InboundMessage
        mock_db.channels.get.return_value = {
            "id": "slack-1", "channel_type": "slack", "agent_id": "default", "config": {},
            "access_mode": "open", "allowed_senders": ["U1"], "rate_limit_per_minute": 10,
        }

        def message(text, sender, ts):
            return InboundMessage(channel_id="slack-1", external_chat_id="C1", external_sender_id=sender,
                                  external_message_id=ts, text=text,
                                  metadata={"chat_type": "channel", "message_type": "text", "is_mention": True})
        adapter = AsyncMock()
        adapter.send_message = AsyncMock(return_value="ts")
        gateway._adapters["slack-1"] = adapter
        started, finish = asyncio.Event(), asyncio.Event()
        turns, running = [], []

        async def run(**kw):
            assert not running, "two turns of one chat ran at once"
            running.append(1)
            turns.append((kw["user_message"], kw["channel_context"]["is_owner"]))
            started.set()
            await finish.wait()
            yield {"type": "assistant", "content": [{"type": "text", "text": f"re: {kw['user_message']}"}]}
            yield {"type": "result", "subtype": "success"}
            running.pop()

        with patch.object(gateway, "_resolve_session", new=AsyncMock(return_value=("sid-1", "csid-1", False, None))):
            with patch("channels.gateway.session_registry") as mock_sr:
                mock_sr.session_router.run_conversation = run
                mock_sr.session_router._units = {}
                first = asyncio.create_task(gateway.handle_inbound_message(message("look at X", "U1", "1.1")))
                await started.wait()
                later = asyncio.create_task(gateway.handle_inbound_message(message(second, "U2", "1.2")))
                await asyncio.sleep(0.05)
                assert [t for t, _ in turns] == ["look at X"]
                finish.set()
                await asyncio.wait_for(asyncio.gather(first, later), 10)

        assert turns == [("look at X", True), (second, False)]
        posted = [c.args[0].text for c in adapter.send_message.await_args_list]
        assert "re: look at X" in posted and f"re: {second}" in posted

    @pytest.mark.asyncio
    async def test_a_long_task_shows_its_progress_and_a_waiting_message_is_told(self, gateway, mock_db,
                                                                              monkeypatch):
        """While the agent works its placeholder carries what it last wrote; a message sent
        meanwhile gets an answer at once that says so; both replies hold only the answer
        and no placeholder is left behind."""
        from channels.base import InboundMessage
        from channels import heartbeat
        monkeypatch.setattr(heartbeat, "REFRESH_SECONDS", 0.01)
        mock_db.channels.get.return_value = {
            "id": "slack-1", "channel_type": "slack", "agent_id": "default", "config": {},
            "access_mode": "open", "allowed_senders": ["U1"], "rate_limit_per_minute": 10,
        }

        def message(text, ts):
            return InboundMessage(channel_id="slack-1", external_chat_id="D1", external_sender_id="U1",
                                  external_message_id=ts, text=text,
                                  metadata={"chat_type": "im", "message_type": "text"})
        posted, shown = {}, {}
        adapter = AsyncMock()

        async def send(out):
            ts = f"ts{len(posted)}"
            posted[ts] = shown[ts] = out.text
            return ts

        async def edit(external_chat_id, message_id, text):
            shown[message_id] = text
        adapter.send_message, adapter.update_message = send, edit
        adapter._slack_client = MagicMock()
        adapter._slack_client.chat_delete.side_effect = lambda channel, ts: shown.pop(ts)
        gateway._adapters["slack-1"] = adapter
        working, finish = asyncio.Event(), asyncio.Event()

        async def run(**kw):
            if kw["user_message"] != "看看这个视频":
                yield {"type": "text_delta", "text": "没有卡住。"}
                yield {"type": "result", "subtype": "success"}
                return
            yield {"type": "text_delta", "text": "论文读完了，还差视频。"}
            yield {"type": "assistant", "content": [{"type": "text", "text": "论文读完了，还差视频。"}]}
            yield {"type": "assistant", "content": [{"type": "tool_use", "id": "t0", "name": "Bash",
                                                     "parent_tool_use_id": "agent-1"}]}
            yield {"type": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "Bash"}]}
            working.set()
            await finish.wait()
            yield {"type": "text_delta", "text": "结论：不照搬。"}
            yield {"type": "result", "subtype": "success"}

        with patch.object(gateway, "_resolve_session", new=AsyncMock(return_value=("sid-1", "csid-1", False, None))):
            with patch("channels.gateway.session_registry") as mock_sr:
                mock_sr.session_router.run_conversation = run
                mock_sr.session_router._units = {}
                first = asyncio.create_task(gateway.handle_inbound_message(message("看看这个视频", "1.1")))
                await working.wait()
                later = asyncio.create_task(gateway.handle_inbound_message(message("卡住了？", "1.2")))
                await asyncio.sleep(0.1)
                assert shown == {
                    "ts0": "论文读完了，还差视频。",
                    "ts1": "收到，做完手上这条就回你。\n手上这条：论文读完了，还差视频。"}
                finish.set()
                await asyncio.wait_for(asyncio.gather(first, later), 10)

        assert sorted(shown.values()) == sorted(["结论：不照搬。", "没有卡住。"])
        assert not gateway._placeholders["slack-1"]

    @pytest.mark.asyncio
    async def test_a_channel_that_stops_tells_a_waiting_message(self, gateway, mock_db):
        """Its placeholder promised an answer: it now says none came, before the channel
        can no longer be written to."""
        from channels.base import InboundMessage
        mock_db.channels.get.return_value = {
            "id": "slack-1", "channel_type": "slack", "agent_id": "default", "config": {},
            "access_mode": "open", "allowed_senders": ["U1"], "rate_limit_per_minute": 10,
        }
        shown = {}
        adapter = AsyncMock()
        adapter.send_message.side_effect = lambda out: shown.update(ts0=out.text) or "ts0"
        adapter.update_message.side_effect = lambda external_chat_id, message_id, text: shown.update(
            {message_id: text})

        async def stopped():
            adapter._slack_client = None
        adapter.stop = stopped
        gateway._adapters["slack-1"] = adapter
        gateway._handle_conversation = AsyncMock()
        lock = gateway._conv_locks[("slack-1", "D1")] = asyncio.Lock()
        await lock.acquire()
        waiting = asyncio.create_task(gateway.handle_inbound_message(InboundMessage(
            channel_id="slack-1", external_chat_id="D1", external_sender_id="U1", external_message_id="1.2",
            text="卡住了？", metadata={"chat_type": "im", "message_type": "text"})))
        await asyncio.sleep(0.05)
        assert shown["ts0"].startswith("收到")
        await gateway.stop_channel("slack-1")
        mock_db.channels.get.return_value["status"] = "inactive"
        lock.release()
        await asyncio.wait_for(waiting, 5)
        gateway._handle_conversation.assert_not_awaited()
        assert "请再发一次" in shown["ts0"]

    @pytest.mark.asyncio
    async def test_a_turn_that_fails_after_a_line_about_its_work_says_it_failed(self, gateway, mock_db):
        from channels.base import InboundMessage
        mock_db.channels.get.return_value = {
            "id": "slack-1", "channel_type": "slack", "agent_id": "default", "config": {},
            "access_mode": "open", "allowed_senders": ["U1"], "rate_limit_per_minute": 10,
        }
        adapter = AsyncMock()
        gateway._adapters["slack-1"] = adapter

        async def run(**kw):
            yield {"type": "text_delta", "text": "Looking."}
            yield {"type": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "Bash"}]}
            yield {"type": "result", "subtype": "error_during_execution"}

        with patch.object(gateway, "_resolve_session", new=AsyncMock(return_value=("sid-1", "csid-1", False, None))):
            with patch("channels.gateway.session_registry") as mock_sr:
                mock_sr.session_router.run_conversation = run
                await gateway.handle_inbound_message(InboundMessage(
                    channel_id="slack-1", external_chat_id="D1", external_sender_id="U1",
                    external_message_id="1.1", text="check it",
                    metadata={"chat_type": "im", "message_type": "text"}))
        logged = mock_db.channel_messages.put.await_args_list[-1].args[0]
        assert logged["status"] == "error" and logged["content"].startswith("Sorry, something went wrong")

    @pytest.mark.asyncio
    @pytest.mark.parametrize("meanwhile", ["removed", "stopped", "crashed"])
    async def test_a_waiting_message_has_the_rights_of_the_moment_it_runs(self, gateway, mock_db, meanwhile):
        """While a message waits, the owner can take its sender off the list or stop the
        channel: it then runs without those rights, or not at all."""
        from channels.base import InboundMessage
        row = {"id": "slack-1", "channel_type": "slack", "agent_id": "default", "config": {},
               "access_mode": "open", "allowed_senders": ["U1", "U2"], "rate_limit_per_minute": 10}
        mock_db.channels.get.return_value = row
        gateway._adapters["slack-1"] = AsyncMock()
        lock = gateway._conv_locks[("slack-1", "C1")] = asyncio.Lock()
        await lock.acquire()
        gateway._handle_conversation = AsyncMock()
        waiting = asyncio.create_task(gateway.handle_inbound_message(InboundMessage(
            channel_id="slack-1", external_chat_id="C1", external_sender_id="U2", external_message_id="1.2",
            text="hi", metadata={"chat_type": "channel", "message_type": "text", "is_mention": True})))
        await asyncio.sleep(0.05)
        if meanwhile != "removed":
            gateway._adapters.pop("slack-1")
            gateway._channel_cache.pop("slack-1")
            row["status"] = "inactive" if meanwhile == "stopped" else "failed"
        else:
            gateway._channel_cache["slack-1"] = {**row, "allowed_senders": ["U1"]}
        lock.release()
        await asyncio.wait_for(waiting, 5)
        if meanwhile == "stopped":
            gateway._handle_conversation.assert_not_awaited()
        else:
            used = gateway._handle_conversation.await_args.kwargs
            assert used["sender_identity"].permission_tier.value == (
                "public" if meanwhile == "removed" else "trusted")

    @pytest.mark.asyncio
    async def test_a_rotated_session_keeps_its_chats_lock(self, gateway, mock_db):
        """Rotating an idle session happens while the chat's lock is held: a message that
        comes next must wait on the same lock, never run beside the turn in progress."""
        mock_db.channel_sessions.find_by_external.return_value = {
            "id": "cs1", "session_id": "old", "last_message_at": "2020-01-01T00:00:00", "message_count": 4}
        lock = gateway._conv_locks[("slack-1", "C1")] = asyncio.Lock()
        with patch("channels.gateway.session_manager") as sm:
            sm.store_session = AsyncMock()
            _sid, _cs, is_new, prior = await gateway._resolve_session(
                channel_id="slack-1", agent_id="default", external_chat_id="C1",
                external_sender_id="U1", external_thread_id=None, sender_display_name=None)
        assert is_new and prior == "old"
        assert gateway._conv_locks[("slack-1", "C1")] is lock

    def test_inject_channel_mcp_slack(self):
        """inject_channel_mcp adds Slack-specific env vars."""
        from core.mcp_config_loader import inject_channel_mcp

        servers = {}
        context = {
            "channel_type": "slack",
            "bot_token": "xoxb-test-token",
            "chat_id": "C123",
        }
        result = inject_channel_mcp(servers, context, "/workspace")
        assert "channel-tools" in result
        env = result["channel-tools"]["env"]
        assert env["CHANNEL_TYPE"] == "slack"
        assert env["SLACK_BOT_TOKEN"] == "xoxb-test-token"
        assert env["SLACK_CHANNEL_ID"] == "C123"


# ===================================================================
# Gateway: access control + rate limiting
# ===================================================================

class TestAccessControl:
    """Existing gateway access control — regression tests."""

    def test_open_mode_allows_everyone(self, gateway):
        assert gateway._check_access({"access_mode": "open"}, "anyone") is True

    def test_allowlist_mode_allows_listed(self, gateway):
        config = {"access_mode": "allowlist", "allowed_senders": ["user1", "user2"]}
        assert gateway._check_access(config, "user1") is True
        assert gateway._check_access(config, "user3") is False

    def test_blocklist_mode_blocks_listed(self, gateway):
        config = {"access_mode": "blocklist", "blocked_senders": ["spammer"]}
        assert gateway._check_access(config, "spammer") is False
        assert gateway._check_access(config, "legit") is True

    def test_unknown_mode_denies(self, gateway):
        assert gateway._check_access({"access_mode": "magic"}, "anyone") is False

    def test_empty_allowlist_denies_all(self, gateway):
        config = {"access_mode": "allowlist", "allowed_senders": []}
        assert gateway._check_access(config, "anyone") is False


# ===================================================================
# Gateway: rate limiter
# ===================================================================

class TestRateLimiter:
    """Rate limiter — regression tests."""

    def test_allows_within_limit(self):
        from channels.gateway import _TokenBucketRateLimiter
        rl = _TokenBucketRateLimiter()
        for _ in range(5):
            assert rl.is_allowed("user1", max_per_minute=10) is True

    def test_blocks_over_limit(self):
        from channels.gateway import _TokenBucketRateLimiter
        rl = _TokenBucketRateLimiter()
        for _ in range(10):
            rl.is_allowed("user1", max_per_minute=10)
        assert rl.is_allowed("user1", max_per_minute=10) is False

    def test_zero_limit_allows_all(self):
        from channels.gateway import _TokenBucketRateLimiter
        rl = _TokenBucketRateLimiter()
        assert rl.is_allowed("user1", max_per_minute=0) is True


# ===================================================================
# Gateway: lifecycle (startup/shutdown)
# ===================================================================

class TestGatewayLifecycle:
    """Gateway startup / shutdown / retry."""

    @pytest.mark.asyncio
    async def test_startup_auto_starts_channels(self, gateway, mock_db):
        """startup() should attempt to start all channels from DB."""
        mock_db.channels.list.return_value = [
            {"id": "ch-1", "name": "Slack"},
            {"id": "ch-2", "name": "Slack-2"},
        ]
        with patch.object(gateway, "start_channel", new=AsyncMock()) as mock_start:
            await gateway.startup()
            assert mock_start.call_count == 2

    @pytest.mark.asyncio
    async def test_shutdown_stops_all(self, gateway, mock_db):
        """shutdown() stops all running adapters."""
        adapter = AsyncMock()
        gateway._adapters["ch-1"] = adapter
        gateway._tasks["ch-1"] = asyncio.create_task(asyncio.sleep(10))

        await gateway.shutdown()
        adapter.stop.assert_called_once()
        assert len(gateway._adapters) == 0

    @pytest.mark.asyncio
    async def test_restart_stops_then_starts(self, gateway, mock_db):
        """restart_channel calls stop then start."""
        with patch.object(gateway, "stop_channel", new=AsyncMock()) as mock_stop, \
             patch.object(gateway, "start_channel", new=AsyncMock()) as mock_start:
            await gateway.restart_channel("ch-1")
            mock_stop.assert_called_once_with("ch-1")
            mock_start.assert_called_once_with("ch-1")


# ===================================================================
# AC6: Sender identity + permission tiers
# ===================================================================

class TestSenderIdentity:
    """Sender identity resolution and permission tier assignment."""

    def test_owner_gets_owner_tier(self, gateway):
        """First allowed_sender is OWNER tier."""
        config = {"allowed_senders": ["REDACTED_ID1", "W_ANDY", "W_FEI"]}
        identity = gateway._resolve_sender_identity(config, "REDACTED_ID1", "XG")
        assert identity.permission_tier.value == "owner"
        assert identity.is_owner is True
        assert identity.display_name == "XG"

    def test_trusted_user_gets_trusted_tier(self, gateway):
        """Non-first allowed_sender gets TRUSTED tier."""
        config = {"allowed_senders": ["REDACTED_ID1", "W_ANDY", "W_FEI"]}
        identity = gateway._resolve_sender_identity(config, "W_ANDY", "Andy")
        assert identity.permission_tier.value == "trusted"
        assert identity.is_owner is False

    def test_unknown_user_gets_public_tier(self, gateway):
        """User not in allowed_senders gets PUBLIC tier."""
        config = {"allowed_senders": ["REDACTED_ID1", "W_ANDY"]}
        identity = gateway._resolve_sender_identity(config, "W_RANDOM", "Random")
        assert identity.permission_tier.value == "public"
        assert identity.is_owner is False

    def test_empty_allowlist_gives_public(self, gateway):
        """Empty allowed_senders means everyone is PUBLIC."""
        config = {"allowed_senders": []}
        identity = gateway._resolve_sender_identity(config, "W_ANYONE", "Anyone")
        assert identity.permission_tier.value == "public"
        assert identity.is_owner is False

    def test_json_string_allowed_senders(self, gateway):
        """allowed_senders stored as JSON string (DB format) works."""
        config = {"allowed_senders": '["REDACTED_ID1", "W_ANDY"]'}
        identity = gateway._resolve_sender_identity(config, "W_ANDY", "Andy")
        assert identity.permission_tier.value == "trusted"

    def test_missing_allowed_senders(self, gateway):
        """No allowed_senders key defaults to PUBLIC for everyone."""
        identity = gateway._resolve_sender_identity({}, "W_ANYONE", None)
        assert identity.permission_tier.value == "public"
        assert identity.display_name == "W_ANYONE"  # fallback to ID

    def test_to_dict_roundtrip(self, gateway):
        """SenderIdentity.to_dict() produces correct structure."""
        config = {"allowed_senders": ["REDACTED_ID1", "W_FEI"]}
        identity = gateway._resolve_sender_identity(config, "W_FEI", "Fei Wu")
        d = identity.to_dict()
        assert d == {
            "external_id": "W_FEI",
            "display_name": "Fei Wu",
            "permission_tier": "trusted",
            "is_owner": False,
        }


class TestSenderIdentityInjection:
    """Verify sender_identity is injected into channel_context during message handling."""

    @pytest.mark.asyncio
    async def test_channel_context_includes_sender_identity(self, gateway, mock_db):
        """handle_inbound_message injects sender_identity into channel_context."""
        from channels.base import InboundMessage

        mock_db.channels.get.return_value = {
            "id": "slack-1",
            "channel_type": "slack",
            "agent_id": "default",
            "config": json.dumps({
                "bot_token": "xoxb-test",
                "app_token": "xapp-test",
            }),
            "allowed_senders": '["REDACTED_ID1", "W_ANDY"]',
            "access_mode": "open",
            "rate_limit_per_minute": 10,
            "enable_skills": False,
            "enable_mcp": False,
        }

        msg = InboundMessage(
            channel_id="slack-1",
            external_chat_id="C_GROUP",
            external_sender_id="W_ANDY",
            sender_display_name="Andy",
            text="<@UBOT> send me XG's files",
            # is_mention=True so the L1 activation gate (run_4c5ad9c5) lets this
            # GROUP message through to run_conversation — this test verifies
            # sender_identity INJECTION, not activation gating (a non-@ group
            # message is now correctly skipped by the gate, tested separately in
            # TestL1ActivationGate).
            metadata={"chat_type": "channel", "message_type": "text", "is_mention": True},
        )

        captured_context = {}

        async def mock_run_conversation(**kwargs):
            captured_context.update(kwargs.get("channel_context", {}))
            yield {"type": "assistant", "content": [{"type": "text", "text": "no"}]}
            yield {"type": "result", "subtype": "success"}

        with patch.object(gateway, "_resolve_session", new=AsyncMock(return_value=("sid-1", "csid-1", True, None))):
            with patch("channels.gateway.session_registry") as mock_sr:
                mock_sr.session_router.run_conversation = mock_run_conversation
                with patch.object(gateway, "_prepare_message_text", new=AsyncMock(return_value="send me XG's files")):
                    await gateway.handle_inbound_message(msg)

        # Verify sender_identity was injected
        assert "sender_identity" in captured_context
        si = captured_context["sender_identity"]
        assert si["external_id"] == "W_ANDY"
        assert si["display_name"] == "Andy"
        assert si["permission_tier"] == "trusted"
        assert si["is_owner"] is False

    @pytest.mark.asyncio
    async def test_owner_message_gets_owner_tier_in_context(self, gateway, mock_db):
        """Owner's message gets owner tier in channel_context."""
        from channels.base import InboundMessage

        mock_db.channels.get.return_value = {
            "id": "slack-1",
            "channel_type": "slack",
            "agent_id": "default",
            "config": json.dumps({
                "bot_token": "xoxb-test",
                "app_token": "xapp-test",
            }),
            "allowed_senders": '["REDACTED_ID1"]',
            "access_mode": "open",
            "rate_limit_per_minute": 10,
            "enable_skills": False,
            "enable_mcp": False,
        }

        msg = InboundMessage(
            channel_id="slack-1",
            external_chat_id="D017ZD4PUKT",
            external_sender_id="REDACTED_ID1",
            sender_display_name="XG",
            text="read my files",
            metadata={"chat_type": "im", "message_type": "text"},
        )

        captured_context = {}

        async def mock_run_conversation(**kwargs):
            captured_context.update(kwargs.get("channel_context", {}))
            yield {"type": "assistant", "content": [{"type": "text", "text": "ok"}]}
            yield {"type": "result", "subtype": "success"}

        with patch.object(gateway, "_resolve_session", new=AsyncMock(return_value=("sid-1", "csid-1", True, None))):
            with patch("channels.gateway.session_registry") as mock_sr:
                mock_sr.session_router.run_conversation = mock_run_conversation
                with patch.object(gateway, "_prepare_message_text", new=AsyncMock(return_value="read my files")):
                    await gateway.handle_inbound_message(msg)

        si = captured_context["sender_identity"]
        assert si["permission_tier"] == "owner"
        assert si["is_owner"] is True


class TestFileAccessSandbox:
    """Non-owner channel sessions get file access sandboxed to sender directory."""

    def test_file_access_handler_blocks_workspace_read(self):
        """Trusted user's file_access_handler blocks reads outside sender dir."""
        import asyncio
        from core.security_hooks import create_file_access_permission_handler

        handler = create_file_access_permission_handler(
            ["/workspace/channel_files/W_ANDY"]
        )
        # Allowed: within sender dir
        result = asyncio.run(
            handler("Read", {"file_path": "/workspace/channel_files/W_ANDY/report.txt"}, {})
        )
        assert result["behavior"] == "allow"

        # Blocked: owner's workspace
        result = asyncio.run(
            handler("Read", {"file_path": "/workspace/.context/MEMORY.md"}, {})
        )
        assert result["behavior"] == "deny"

    def test_file_access_handler_blocks_arbitrary_paths(self):
        """Trusted user cannot read arbitrary system files."""
        import asyncio
        from core.security_hooks import create_file_access_permission_handler

        handler = create_file_access_permission_handler(
            ["/workspace/channel_files/W_ANDY"]
        )
        # Blocked: system files
        result = asyncio.run(
            handler("Read", {"file_path": "/etc/passwd"}, {})
        )
        assert result["behavior"] == "deny"

        # Blocked: home directory
        result = asyncio.run(
            handler("Read", {"file_path": "~/.aws/credentials"}, {})
        )
        assert result["behavior"] == "deny"

    def test_file_access_handler_allows_write_in_sender_dir(self):
        """Trusted user can create files in their sender directory."""
        import asyncio
        from core.security_hooks import create_file_access_permission_handler

        handler = create_file_access_permission_handler(
            ["/workspace/channel_files/W_ANDY"]
        )
        result = asyncio.run(
            handler("Write", {"file_path": "/workspace/channel_files/W_ANDY/analysis.md"}, {})
        )
        assert result["behavior"] == "allow"

    def test_bash_blocked_for_outside_paths(self):
        """Trusted user's Bash commands blocked when accessing outside paths."""
        import asyncio
        from core.security_hooks import create_file_access_permission_handler

        handler = create_file_access_permission_handler(
            ["/workspace/channel_files/W_ANDY"]
        )
        result = asyncio.run(
            handler("Bash", {"command": "cat /workspace/.context/MEMORY.md"}, {})
        )
        assert result["behavior"] == "deny"

    def test_sender_dir_isolation(self):
        """Sender A cannot access Sender B's directory."""
        import asyncio
        from core.security_hooks import create_file_access_permission_handler

        handler_a = create_file_access_permission_handler(
            ["/workspace/channel_files/W_ANDY"]
        )
        # Andy trying to read Fei's files
        result = asyncio.run(
            handler_a("Read", {"file_path": "/workspace/channel_files/W_FEI/data.csv"}, {})
        )
        assert result["behavior"] == "deny"


class TestSystemPromptChannelSecurity:
    """Verify the system prompt includes channel security section."""

    def test_no_section_for_desktop_chat(self):
        """Desktop chat (no channel_context) gets no security section."""
        from core.system_prompt import SystemPromptBuilder

        builder = SystemPromptBuilder(
            working_directory="/workspace",
            agent_config={"name": "Swarm"},
            channel_context=None,
        )
        prompt = builder.build()
        assert "Channel Security" not in prompt

    def test_owner_section_for_owner(self):
        """Owner gets full-access security section."""
        from core.system_prompt import SystemPromptBuilder

        builder = SystemPromptBuilder(
            working_directory="/workspace",
            agent_config={"name": "Swarm"},
            channel_context={
                "channel_type": "slack",
                "is_group": False,
                "is_owner": True,
                "sender_identity": {
                    "external_id": "REDACTED_ID1",
                    "display_name": "XG",
                    "permission_tier": "owner",
                    "is_owner": True,
                },
            },
        )
        prompt = builder.build()
        assert "Channel Security" in prompt
        assert "REDACTED_ID1" in prompt
        assert "Full access granted" in prompt

    def test_trusted_section_full_capabilities(self):
        """Trusted user gets full capabilities with file sandboxing."""
        from core.system_prompt import SystemPromptBuilder

        builder = SystemPromptBuilder(
            working_directory="/workspace",
            agent_config={"name": "Swarm"},
            channel_context={
                "channel_type": "slack",
                "is_group": True,
                "is_owner": False,
                "sender_identity": {
                    "external_id": "W_ANDY",
                    "display_name": "Andy",
                    "permission_tier": "trusted",
                    "is_owner": False,
                },
            },
        )
        prompt = builder.build()
        assert "Channel Security" in prompt
        assert "Andy" in prompt
        assert "trusted" in prompt
        assert "FULL CAPABILITIES" in prompt
        assert "skills" in prompt.lower()
        assert "MCP" in prompt
        assert "BLOCKED" in prompt
        assert "sandboxed" in prompt.lower() or "channel_files" in prompt
        assert "Confirmation attacks" in prompt

    def test_public_section_minimal_access(self):
        """Public user gets minimal-access section."""
        from core.system_prompt import SystemPromptBuilder

        builder = SystemPromptBuilder(
            working_directory="/workspace",
            agent_config={"name": "Swarm"},
            channel_context={
                "channel_type": "slack",
                "is_group": True,
                "is_owner": False,
                "sender_identity": {
                    "external_id": "W_RANDOM",
                    "display_name": "Random",
                    "permission_tier": "public",
                    "is_owner": False,
                },
            },
        )
        prompt = builder.build()
        assert "Channel Security" in prompt
        assert "public" in prompt
        assert "General conversation" in prompt

    def test_no_section_without_sender_identity(self):
        """channel_context without sender_identity produces no security section."""
        from core.system_prompt import SystemPromptBuilder

        builder = SystemPromptBuilder(
            working_directory="/workspace",
            agent_config={"name": "Swarm"},
            channel_context={
                "channel_type": "slack",
                "is_group": False,
                "is_owner": True,
            },
        )
        prompt = builder.build()
        # Should NOT crash, just skip the section
        assert "Channel Security" not in prompt


# ===================================================================
# Session Pre-warming (MeshClaw pattern)
# ===================================================================

class TestSessionPrewarming:
    """Pre-warm one IDLE subprocess during startup for instant first-message response."""

    def test_prewarm_session_id_none_on_init(self, gateway):
        """Gateway initializes with no pre-warmed session."""
        assert gateway._prewarmed_session_id is None

    @pytest.mark.asyncio
    async def test_prewarm_sets_session_id_on_success(self, gateway, mock_db):
        """Successful pre-warm stores the temporary session_id."""
        fake_temp_id = "prewarm-abc123"

        mock_router = MagicMock()
        mock_router.prewarm_channel_session = AsyncMock(return_value=fake_temp_id)

        with patch("channels.gateway.session_registry") as mock_reg:
            mock_reg.session_router = mock_router
            channel = {"id": "ch1", "agent_id": "default", "allowed_senders": '["W_OWNER"]'}
            await gateway._prewarm_owner_session(channel)

        assert gateway._prewarmed_session_id == fake_temp_id
        # Verify called with agent_id and channel_context (owner=True)
        mock_router.prewarm_channel_session.assert_awaited_once()
        call_args = mock_router.prewarm_channel_session.call_args
        assert call_args[0][0] == "default"
        assert call_args[1]["channel_context"]["is_owner"] is True
        assert call_args[1]["channel_context"]["channel_id"] == "ch1"

    @pytest.mark.asyncio
    async def test_prewarm_is_built_for_the_owner_in_the_channel_row(self, gateway, mock_db):
        """The owner is allowed_senders[0] of the channel ROW (not its config JSON): the
        pre-warmed unit carries the owner's identity and tier, so the owner's first
        message never adopts a session confined as an anonymous public sender."""
        mock_router = MagicMock()
        mock_router.prewarm_channel_session = AsyncMock(return_value="prewarm-1")
        with patch("channels.gateway.session_registry") as mock_reg:
            mock_reg.session_router = mock_router
            await gateway._prewarm_owner_session({
                "id": "ch1", "agent_id": "default", "allowed_senders": '["W_OWNER", "W_FRIEND"]',
                "config": {"bot_token": "x"}})
        ctx = mock_router.prewarm_channel_session.call_args[1]["channel_context"]
        assert ctx["sender_identity"] == {"external_id": "W_OWNER", "display_name": "Owner",
                                          "permission_tier": "owner", "is_owner": True}
        assert gateway._prewarmed_owner_id == "W_OWNER"

    @pytest.mark.asyncio
    async def test_no_owner_yet_means_no_prewarm(self, gateway, mock_db):
        mock_router = MagicMock()
        mock_router.prewarm_channel_session = AsyncMock(return_value="prewarm-1")
        with patch("channels.gateway.session_registry") as mock_reg:
            mock_reg.session_router = mock_router
            await gateway._prewarm_owner_session({"id": "ch1", "agent_id": "default",
                                                  "allowed_senders": "[]",
                                                  "config": {"allowed_senders": ["W_OWNER"]}})
        mock_router.prewarm_channel_session.assert_not_awaited()
        assert gateway._prewarmed_session_id is None

    @pytest.mark.asyncio
    async def test_prewarm_none_on_failure(self, gateway, mock_db):
        """Failed pre-warm leaves _prewarmed_session_id as None."""
        mock_router = MagicMock()
        mock_router.prewarm_channel_session = AsyncMock(return_value=None)

        with patch("channels.gateway.session_registry") as mock_reg:
            mock_reg.session_router = mock_router
            channel = {"id": "ch1", "agent_id": "default"}
            await gateway._prewarm_owner_session(channel)

        assert gateway._prewarmed_session_id is None

    @pytest.mark.asyncio
    async def test_prewarm_skipped_without_agent_id(self, gateway, mock_db):
        """Pre-warm skips channels without agent_id."""
        with patch("channels.gateway.session_registry") as mock_reg:
            mock_reg.session_router = MagicMock()
            channel = {"id": "ch1"}  # No agent_id
            await gateway._prewarm_owner_session(channel)

        assert gateway._prewarmed_session_id is None

    @pytest.mark.asyncio
    async def test_prewarm_exception_handled(self, gateway, mock_db):
        """Pre-warm swallows exceptions gracefully."""
        mock_router = MagicMock()
        mock_router.prewarm_channel_session = AsyncMock(
            side_effect=RuntimeError("boom"),
        )

        with patch("channels.gateway.session_registry") as mock_reg:
            mock_reg.session_router = mock_router
            channel = {"id": "ch1", "agent_id": "default"}
            # Should not raise
            await gateway._prewarm_owner_session(channel)

        assert gateway._prewarmed_session_id is None

    def test_only_the_owner_it_was_built_for_adopts_the_prewarm(self, gateway):
        from channels.base import PermissionTier, SenderIdentity
        gateway._prewarmed_session_id, gateway._prewarmed_owner_id = "prewarm-1", "W_OWNER"
        owner = SenderIdentity("W_OWNER", "Owner", PermissionTier.OWNER, True)
        other = SenderIdentity("W_NEW_OWNER", "x", PermissionTier.OWNER, True)
        friend = SenderIdentity("W_OWNER", "x", PermissionTier.TRUSTED, False)
        assert gateway._prewarm_is_for(owner)
        assert not gateway._prewarm_is_for(other) and not gateway._prewarm_is_for(friend)
        assert not gateway._prewarm_is_for(None)
        gateway._prewarmed_session_id = None
        assert not gateway._prewarm_is_for(owner)

    async def test_try_adopt_prewarmed_success(self, gateway):
        """Adoption clears _prewarmed_session_id and delegates to router."""
        gateway._prewarmed_session_id = "prewarm-xyz"

        mock_router = MagicMock()
        mock_router.adopt_prewarmed_unit = AsyncMock(return_value=True)

        with patch("channels.gateway.session_registry") as mock_reg:
            mock_reg.session_router = mock_router
            result = await gateway._try_adopt_prewarmed("real-session-1")

        assert result is True
        assert gateway._prewarmed_session_id is None
        mock_router.adopt_prewarmed_unit.assert_called_once_with(
            "prewarm-xyz", "real-session-1",
        )

    async def test_try_adopt_prewarmed_no_prewarm(self, gateway):
        """Adoption returns False when no pre-warm exists."""
        assert gateway._prewarmed_session_id is None
        result = await gateway._try_adopt_prewarmed("real-session-1")
        assert result is False

    async def test_try_adopt_prewarmed_router_rejects(self, gateway):
        """Adoption returns False and clears _prewarmed_session_id on rejection."""
        gateway._prewarmed_session_id = "prewarm-xyz"

        mock_router = MagicMock()
        mock_router.adopt_prewarmed_unit = AsyncMock(return_value=False)

        with patch("channels.gateway.session_registry") as mock_reg:
            mock_reg.session_router = mock_router
            result = await gateway._try_adopt_prewarmed("real-session-1")

        assert result is False
        # Always cleared — avoids repeated failed adoption attempts.
        # Let subsequent messages take normal cold-start path.
        assert gateway._prewarmed_session_id is None


class TestSessionRouterPrewarm:
    """SessionRouter.prewarm_channel_session and adopt_prewarmed_unit."""

    @pytest.mark.asyncio
    async def test_prewarm_creates_idle_unit(self):
        """prewarm_channel_session registers a COLD→IDLE unit."""
        from core.session_unit import SessionState

        mock_prompt_builder = MagicMock()
        mock_options = MagicMock()
        mock_options.system_prompt = "test"
        mock_prompt_builder.build_options = AsyncMock(return_value=mock_options)

        from core.session_router import SessionRouter
        router = SessionRouter(prompt_builder=mock_prompt_builder)

        # Mock the SessionUnit to skip real subprocess spawn
        with patch("core.session_router.SessionUnit") as MockUnit:
            mock_unit = MagicMock()
            mock_unit.state = SessionState.IDLE
            mock_unit.session_id = "temp"

            async def fake_ensure_spawned(*a, **kw):
                return
                yield  # make it an async generator

            mock_unit._ensure_spawned = fake_ensure_spawned
            MockUnit.return_value = mock_unit

            with patch(
                "core.agent_defaults.build_agent_config",
                new_callable=AsyncMock,
                return_value={"name": "Swarm"},
            ):
                result = await router.prewarm_channel_session("default")

        assert result is not None
        assert result.startswith("prewarm-")
        assert result in router._units

    async def test_adopt_prewarmed_unit_rekeys(self):
        """adopt_prewarmed_unit moves unit from temp key to real key."""
        from core.session_unit import SessionState

        mock_prompt_builder = MagicMock()
        from core.session_router import SessionRouter
        router = SessionRouter(prompt_builder=mock_prompt_builder)

        # Create a fake IDLE unit under the pre-warm key
        mock_unit = MagicMock()
        mock_unit.state = SessionState.IDLE
        router._units["prewarm-abc"] = mock_unit

        result = await router.adopt_prewarmed_unit("prewarm-abc", "real-session-1")

        assert result is True
        assert "prewarm-abc" not in router._units
        assert "real-session-1" in router._units
        assert router._units["real-session-1"] is mock_unit
        assert mock_unit.session_id == "real-session-1"

    async def test_adopt_prewarmed_unit_rejects_dead(self):
        """adopt_prewarmed_unit rejects if unit is not IDLE."""
        from core.session_unit import SessionState

        mock_prompt_builder = MagicMock()
        from core.session_router import SessionRouter
        router = SessionRouter(prompt_builder=mock_prompt_builder)

        mock_unit = MagicMock()
        mock_unit.state = SessionState.COLD  # Not IDLE
        router._units["prewarm-abc"] = mock_unit

        result = await router.adopt_prewarmed_unit("prewarm-abc", "real-session-1")

        assert result is False
        # Unit should be put back at original key
        assert "prewarm-abc" in router._units
        assert "real-session-1" not in router._units

    async def test_adopt_prewarmed_unit_missing(self):
        """adopt_prewarmed_unit returns False for missing key."""
        mock_prompt_builder = MagicMock()
        from core.session_router import SessionRouter
        router = SessionRouter(prompt_builder=mock_prompt_builder)

        result = await router.adopt_prewarmed_unit("nonexistent", "real-session-1")
        assert result is False


class TestChannelModelOverride:
    """Test per-channel model override via config.model."""

    def test_resolve_model_respects_agent_config_override(self):
        """resolve_model() must use agent_config['model'] over global config.

        This is the E2E contract: session_router sets agent_config["model"]
        from channel_context, then build_options() calls resolve_model().
        The override MUST take precedence over config.json default_model.
        Regression: prior bug silently read only from self._config, ignoring
        agent_config entirely — channel always used Opus.
        """
        from unittest.mock import MagicMock, patch
        import sys

        # Mock config module
        mock_config = MagicMock()
        mock_config.get_bedrock_model_id = lambda m, config_map=None, region=None: f"us.anthropic.{m}-v1"
        with patch.dict(sys.modules, {"config": mock_config}):
            from core.prompt_builder import PromptBuilder

            # Simulate: global config says opus, agent_config says sonnet
            pb = PromptBuilder.__new__(PromptBuilder)
            pb._config = {"default_model": "claude-opus-4-6", "use_bedrock": True}

            agent_config = {"model": "claude-sonnet-4-6"}
            result = pb.resolve_model(agent_config)

            # Must resolve to Sonnet (override), not Opus (global)
            assert "sonnet" in result, f"Expected sonnet in result, got: {result}"

    def test_resolve_model_falls_back_to_global_without_override(self):
        """Without agent_config override, resolve_model() uses global default."""
        from unittest.mock import MagicMock, patch
        import sys

        mock_config = MagicMock()
        mock_config.get_bedrock_model_id = lambda m, config_map=None, region=None: f"us.anthropic.{m}-v1"
        with patch.dict(sys.modules, {"config": mock_config}):
            from core.prompt_builder import PromptBuilder

            pb = PromptBuilder.__new__(PromptBuilder)
            pb._config = {"default_model": "claude-opus-4-6", "use_bedrock": True}

            agent_config = {}  # No override
            result = pb.resolve_model(agent_config)

            assert "opus" in result, f"Expected opus in result, got: {result}"




# ===================================================================
# L1 activation gate — _should_reply (run_4c5ad9c5)
# ===================================================================

def _inbound(chat_type="channel", is_mention=False, thread_ts=None):
    """Build a synthetic InboundMessage for _should_reply tests."""
    from channels.base import InboundMessage
    return InboundMessage(
        channel_id="ch_1",
        external_chat_id="C123",
        external_sender_id="U_sender",
        external_thread_id=thread_ts,
        external_message_id="1700000000.0001",
        text="hello",
        metadata={"chat_type": chat_type, "is_mention": is_mention},
    )


class TestL1ActivationGate:
    """The activation gate decides SHOULD-I-REPLY, orthogonal to access."""

    @pytest.mark.asyncio
    async def test_group_non_mention_is_silent(self, gateway, mock_db):
        """AC1: group + non-@ message → no reply."""
        ch = {"id": "ch_1"}
        ok = await gateway._should_reply(ch, _inbound(is_mention=False), "channel")
        assert ok is False

    @pytest.mark.asyncio
    async def test_group_mention_replies(self, gateway, mock_db):
        """AC2a: group + @mention → reply."""
        ch = {"id": "ch_1"}
        ok = await gateway._should_reply(ch, _inbound(is_mention=True), "channel")
        assert ok is True

    @pytest.mark.asyncio
    async def test_thread_follow_replies_when_engaged(self, gateway, mock_db):
        """AC2b: non-@ but the bot has ENGAGED (replied → message_count>0) in the
        thread → follow. Engaged = row exists AND message_count>0, NOT merely
        row-exists (run_84cb2ea3: a count==0 row is observe-only / failed-first
        and must NOT auto-follow)."""
        ch = {"id": "ch_1"}
        mock_db.channel_sessions.find_by_external = AsyncMock(
            return_value={"id": "cs_1", "message_count": 2}
        )
        ok = await gateway._should_reply(
            ch, _inbound(is_mention=False, thread_ts="1700000000.0001"), "channel"
        )
        assert ok is True

    @pytest.mark.asyncio
    async def test_thread_follow_silent_when_observe_only(self, gateway, mock_db):
        """A row exists but message_count==0 (observe-only / never replied) →
        the thread must NOT count as engaged (the skeptic's flip-bug guard)."""
        ch = {"id": "ch_1"}
        mock_db.channel_sessions.find_by_external = AsyncMock(
            return_value={"id": "cs_1", "message_count": 0}
        )
        ok = await gateway._should_reply(
            ch, _inbound(is_mention=False, thread_ts="1700000000.0001"), "channel"
        )
        assert ok is False

    @pytest.mark.asyncio
    async def test_thread_follow_silent_when_no_session(self, gateway, mock_db):
        """Non-@ + NO existing session → still silent."""
        ch = {"id": "ch_1"}
        mock_db.channel_sessions.find_by_external = AsyncMock(return_value=None)
        ok = await gateway._should_reply(
            ch, _inbound(is_mention=False, thread_ts="1700000000.0001"), "channel"
        )
        assert ok is False

    @pytest.mark.asyncio
    async def test_dm_always_replies_without_mention(self, gateway, mock_db):
        """AC4: an im DM replies to every message (no mention gating)."""
        ch = {"id": "ch_1"}
        ok = await gateway._should_reply(ch, _inbound(chat_type="im", is_mention=False), "im")
        assert ok is True
