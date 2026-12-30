"""How the Inbox plugs into SwarmAI (``core.bots.contract.Plugin``): what its Bot reads, what waits there,
what it does while messages are collected, and its automatic replies."""
from __future__ import annotations

import asyncio
import logging
from datetime import date
from typing import Iterable, Mapping, Optional

from bot_plugins.inbox import bot_input
from bot_plugins.inbox.about import ABOUT
from bot_plugins.inbox.auto_reply import engine as auto_reply
from bot_plugins.inbox.messages import MESSAGES
from bot_plugins.inbox.outlook_calendar import has_outlook_source
from bot_plugins.inbox.routes import router
from bot_plugins.inbox.template import INBOX_BOT, connected, seed_if_connected
from core.bots.contract import Measure, Plugin, Row
from core.messages import agenda, standing
from core.messages.models import SourceCategory

logger = logging.getLogger(__name__)

_seeding: Optional[asyncio.Task] = None

#: the Inbox's own measures (``bot_input.InboxAdapter.measures``)
MEASURES = {
    "handled_by_hand_share": Measure("share", "down", ("handled by hand", "你亲手处理的比例")),
    "misrouted": Measure("count", "down", ("misrouted", "分错")),
    "stored_p90_s": Measure("seconds", "down", ("arrival to Inbox p90", "到达到进 Inbox p90")),
    "draft_ready_p90_s": Measure("seconds", "down", ("arrival to draft p90", "到达到草稿备好 p90")),
    "sent_unedited_share": Measure("share", "up", ("drafts sent unedited", "草稿原样发出")),
}


def _start() -> None:
    global _seeding
    bot_input.install()
    _seeding = asyncio.get_running_loop().create_task(seed_if_connected(), name="bots-seed-inbox")
    # answers by itself what is certain, once the person turned it on; last, so nothing goes out when a step
    # before it failed and the page says the Bot did not start
    auto_reply.start()


async def _stop() -> None:
    if _seeding is not None and not _seeding.done():
        _seeding.cancel()
    await auto_reply.stop_tasks()


async def _ready() -> Mapping[str, str]:
    from core import executors
    try:
        rows = await standing.sources_of(INBOX_BOT)
    except Exception as exc:  # noqa: BLE001 — unreadable: nothing is offered now
        logger.info("bots: the Inbox sources cannot be read (%s)", type(exc).__name__)
        rows = []
    here = any(r["category"] == SourceCategory.CONVERSATION.value for r in rows)
    outlook = await executors.run_in("nav", has_outlook_source)
    return {"inbox": "" if here else "the Inbox needs a work channel (Slack or mail) connected",
            "calendar": "" if outlook else "the calendar needs an Outlook mail source in the Inbox"}


def week_keys(rows: Iterable[dict], today: Optional[date] = None) -> frozenset[str]:
    """One ``due:<batch>`` key per thing to do within the week among *rows*."""
    return frozenset(f"due:{agenda.batch(r)}" for r in rows if agenda.when(r, today) == "week")


async def _keys() -> Optional[frozenset]:
    """What waits for the person in the Inbox (``core.bots.cards``): a thread that waits on their
    reply, and what they must do within the week (``core.messages.agenda``: notices that are one
    thing to do count once). None when it cannot be read."""
    from database import db
    try:
        threads = await db.inbox_reply_threads(INBOX_BOT)
        due = week_keys(await db.inbox_list_items("aware", owner=INBOX_BOT))     # the page's own rows
    except Exception as exc:  # noqa: BLE001 — unreadable: the count is unknown
        logger.info("bots: what waits in the Inbox cannot be read (%s)", type(exc).__name__)
        return None
    return frozenset(f"reply:{bot_input.thread_id(s, k)}" for s, k in threads) | due


async def _waiting(definitions: list) -> Mapping[str, Optional[frozenset]]:
    return {INBOX_BOT: await _keys()} if any(d.id == INBOX_BOT for d in definitions) else {}


async def _rows() -> list[Row]:
    """The work channels without an Inbox Bot (the person deleted it, or it could not be made): what
    waits there is the person's work, and a message collected is never out of reach."""
    from core.bots.cards import by_kind
    rows = await standing.sources_of(INBOX_BOT)
    if not rows:
        return []
    keys = await _keys()
    return [standing.row_of(INBOX_BOT, rows, waiting=None if keys is None else len(keys), waits=by_kind(keys))]


async def _paused(bot_id: str, paused: bool) -> None:
    """After the pause is written: an automatic reply that has not begun finds it, one that waits is
    stopped."""
    if bot_id != INBOX_BOT:
        return
    if paused:
        await auto_reply.stop_all("paused")
    else:
        auto_reply.wake()


PLUGIN = Plugin(router=router, rows=_rows, start=_start, stop=_stop, about=ABOUT, measures=MEASURES, ready=_ready, waiting=_waiting,
                messages=MESSAGES, paused=_paused, connected=connected)
