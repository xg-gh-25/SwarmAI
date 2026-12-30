"""a Slack channel target is public (design 2026-11-27-bots §20), against the real Inbox
module; Slack is the repo's fake."""
from __future__ import annotations

import json
from datetime import timedelta

from core.messages import store as inbox_store
from core.messages.models import Identity, Message, ThreadRef
from tests import inbox_bot_fixtures as ib

CHANNEL, TS = "C0LAUNCH1", "1764400000.000100"


def _channel_message(external_id: str, author: str, name: str, minutes_ago: float) -> Message:
    return Message(external_id=external_id,
                   thread=ThreadRef("slack", {"channel": CHANNEL, "thread_ts": TS}),
                   author_id=author, author_name=name,
                   received_at=inbox_store.now() - timedelta(minutes=minutes_ago),
                   text="Can someone confirm the launch date?", is_direct=False)


async def test_slack_channel_target_is_public():
    from core.messages.sources.base import SourceConfig
    from core.messages.sources.slack import SlackMcpSource
    src = SlackMcpSource(SourceConfig(id="slack-1", kind="slack", backend="mcp:slack-mcp"))
    src._me = Identity(ids=frozenset({ib.OWNER}), display="Owner")
    src._me_id = ib.OWNER
    channel = await src._target(ThreadRef("slack", {"channel": CHANNEL, "thread_ts": TS}),
                                (_channel_message("m1", ib.PRIYA, "Priya", 3),))
    assert channel.public is True
    dm_msg = Message(external_id="D1:1", thread=ib.dm_ref(), author_id=ib.PRIYA,
                     author_name="Priya", received_at=inbox_store.now(), text="hi", is_direct=True)
    direct = await src._target(ib.dm_ref(), (dm_msg,))
    assert direct.public is False
    assert json.loads(json.dumps({"p": channel.public}))["p"] is True
