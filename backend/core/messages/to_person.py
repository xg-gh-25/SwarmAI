"""Who the person is and how a message reaches them, for every Bot (``core.bots.dm``;
design docs/design/2026-11-27-bots.md §8, B3).

``install()`` is called in ``main``'s lifespan only where the Inbox runner runs (the backend that
owns backend.json, never a Hive), by the shared start-up and by no Bot's plugin: a Bot can tell the
person something also when the Inbox did not start. It registers:

1. **The owner resolver** (``core.bots.dm.set_owner_resolver``), ``owner_slack_id``: the
   Slack user id in the stored identity (``store.identity_from_row``) of the person's own
   Slack source (enabled, the oldest first). None: no message is built, and the wake's
   record says why. It runs on the Bots pool (``executor.send_wake_message``): one
   read-only query of ``data.db``.

2. **The delivery** (``core.bots.dm.set_delivery``), ``deliver_to_owner``: only when the
   message's recipient is one of the ids that Slack source's live ``whoami`` gives. When a
   SwarmAI Slack bot is connected (``channel_gateway.connected_slack_adapter``), the message
   goes through that bot into its DM with the person (``_post_through_bot``); otherwise, or
   when nothing was posted through the bot, it goes through the source's ``post_to_self``
   (its own user id, no channel argument). Both post the same text, links only, after the
   outbound redactor once more. A result starting ``sent`` is a delivery; anything else says
   why nothing was sent. A failure is the wake's record only: it never changes the source's
   health, and nothing is ever sent to anyone but the person.

Public: ``owner_slack_id``, ``deliver_to_owner``, ``install``, ``SLACK_USER_ID``.
"""
from __future__ import annotations

import asyncio
import logging
import re
import sqlite3
from typing import Any, Optional

from core.messages import store
from core.messages.sources.common import operation_budget

logger = logging.getLogger(__name__)

DELIVERY_TIMEOUT_S = 60.0
#: opening the bot's DM with the person
OPEN_DM_TIMEOUT_S = 20.0
SLACK_USER_ID = re.compile(r"[UW][A-Z0-9]{2,}")


def _slack_rows_sql() -> str:
    return ("SELECT id, me FROM inbox_sources WHERE kind = 'slack' AND enabled = 1 "
            "AND category = 'conversation' ORDER BY created_at, id")


def _slack_id(me_json: Optional[str]) -> Optional[str]:
    me = store.identity_from_row({"me": me_json})
    ids = sorted(i for i in (me.ids if me else ()) if SLACK_USER_ID.fullmatch(i))
    return ids[0] if ids else None


def owner_slack_id() -> Optional[str]:
    """The person's own Slack user id (module docstring), None when no Slack source has
    one. Blocking: one read-only query; run it off the event loop."""
    from database import db
    try:
        conn = sqlite3.connect(f"file:{db.db_path}?mode=ro", uri=True, timeout=5)
    except sqlite3.Error as exc:
        logger.info("bots: the Inbox sources cannot be read (%s)", type(exc).__name__)
        return None
    try:
        rows = conn.execute(_slack_rows_sql()).fetchall()
    except sqlite3.Error as exc:
        logger.info("bots: the Inbox sources cannot be read (%s)", type(exc).__name__)
        return None
    finally:
        conn.close()
    for _sid, me_json in rows:
        found = _slack_id(me_json)
        if found:
            return found
    return None


async def _own_slack_row(user_id: str) -> Optional[dict]:
    """The person's own Slack source whose stored Slack id is *user_id* (oldest first)."""
    from database import db
    rows = [r for r in await db.inbox_list_sources()
            if r["kind"] == "slack" and r["enabled"] and r["category"] == "conversation"]
    rows.sort(key=lambda r: (r["created_at"], r["id"]))
    return next((r for r in rows if _slack_id(r.get("me")) == user_id), None)


async def deliver_to_owner(dm) -> str:
    """Send the Bot's message to the person's own Slack DM (module docstring). A short
    result line; ``sent ...`` only when Slack took it. Every call of the delivery shares
    one ``common.operation_budget`` of ``DELIVERY_TIMEOUT_S``: a post with no time left is
    refused unsent, never cut after it went out."""
    from channels.egress_redactor import redact_text
    row = await _own_slack_row(dm.recipient)
    if row is None:
        return "not sent: no Slack source of yours has that id"
    try:
        source = await store.open_source(row)
    except Exception as exc:  # noqa: BLE001 — not sent; the source's health is not touched
        return f"not sent: the Slack source cannot be opened ({type(exc).__name__})"
    try:
        with operation_budget(DELIVERY_TIMEOUT_S):
            me = await source.whoami()
            if dm.recipient not in me.ids:
                return "not sent: the recipient is not you on this Slack source"
            bot = _connected_bot()
            if bot is not None:
                # the bot's own ids first: what it posts into this DM is pulled back by this
                # source, and is never an item (store.delivery_bot_ids)
                await _remember_bot(row["id"], bot)
                result = await _post_through_bot(bot, dm)
                if result is not None:
                    return result       # posted through the bot, or why not
                # None: nothing was posted through the bot: the source posts it, below
            post = getattr(source, "post_to_self", None)
            if not callable(post):
                return "not sent: this Slack source cannot post to you"
            await asyncio.wait_for(post(redact_text(dm.text)), DELIVERY_TIMEOUT_S)
        return "sent to you on Slack"
    except asyncio.TimeoutError:
        return f"not sent: Slack did not answer in {int(DELIVERY_TIMEOUT_S)} s"
    except Exception as exc:  # noqa: BLE001 — recorded in the wake; never marks the source
        logger.info("bots: the message to the person was not sent (%s)", type(exc).__name__)
        return f"not sent: {type(exc).__name__}"
    finally:
        try:
            await source.close()
        except Exception:  # noqa: BLE001
            logger.debug("bots: source close failed", exc_info=True)


def _connected_bot() -> Optional[Any]:
    """The SwarmAI Slack bot connected now, or None."""
    try:
        from channels.gateway import channel_gateway
        return channel_gateway.connected_slack_adapter()
    except Exception as exc:  # noqa: BLE001 — no gateway: the source posts it
        logger.debug("bots: no channel gateway (%s)", type(exc).__name__)
        return None


async def _post_through_bot(bot: Any, dm) -> Optional[str]:
    """Post *dm*'s text into *bot*'s own DM with the person. None when nothing was posted
    (the DM did not open, Slack refused the post), so the caller posts it another way; else
    a result line, ``sent ...`` only when Slack took it. A post with no clear answer may
    have gone out: it is reported not sent and never posted again elsewhere."""
    from channels.egress_redactor import redact_text
    try:
        channel = await asyncio.wait_for(bot.open_dm(dm.recipient), OPEN_DM_TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001 — a timeout too: nothing posted
        logger.info("bots: the bot's DM with the person did not open (%s)", type(exc).__name__)
        return None
    if not channel:
        return None
    try:
        ts = await asyncio.wait_for(bot.post_text(channel, redact_text(dm.text)), DELIVERY_TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001 — a timeout too; a refused post is None
        logger.info("bots: the bot's post got no clear answer (%s)", type(exc).__name__)
        return f"not sent: Slack gave the bot no clear answer ({type(exc).__name__})"
    return "sent to you on Slack" if ts else None


async def _remember_bot(source_id: str, bot) -> None:
    """Keep the delivery bot's Slack ids on the person's Slack source
    (``store.remember_delivery_bot``); a failure is logged, the delivery goes on."""
    ids = getattr(bot, "own_ids", None)
    try:
        ids = tuple(ids() if callable(ids) else ids or ())
        if ids:
            await store.remember_delivery_bot(source_id, ids)
    except Exception as exc:  # noqa: BLE001 — the next delivery records it again
        logger.info("bots: the delivery bot's id was not kept (%s)", type(exc).__name__)


def install() -> None:
    """Register the owner resolver and the delivery (module docstring)."""
    from core.bots import dm
    dm.set_owner_resolver(owner_slack_id)
    dm.set_delivery(deliver_to_owner)
