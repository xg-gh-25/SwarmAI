"""What the Inbox hands the Bots' open loops after a pull (docs/design/2026-11-27-bots.md
§8.2 C; ``core.bots.loops``).

``runner.ingest`` calls ``hand_off`` with one pull's messages of a conversation source:

- the person's own messages (never stored by the Inbox) go with their text, in memory
  only, for the Bots' tool-less reader, which reads what they promised and asked;
- everyone else's go without text (who wrote, in which thread, when), so a Bot can close
  a loop that waits for them.

Feed sources hand nothing: nobody answers there. Nothing is written here: the activity
waits in ``core.bots.loops``' in-process queue until each Bot on the Inbox read it.

The counterpart of one of the person's messages (``Message`` has no recipients) is, in
order: the first ``to`` address of a mail that is not the person's, the latest other
author of the same thread in this pull (before the message, else after it), the author of
the newest stored item of the thread. None found leaves it unknown.

Whether a thread reaches outside the organisation or is public is not known at ingest
(``Message`` carries neither): ``external`` / ``public`` stay None, and a Bot's decision
treats unknown as external.

A loop's thread id is ``thread_id(source_id, thread_key)`` (the Inbox input's own id of the
thread; loops recorded before it used ``<source>:<thread>`` and are read with the new one,
``InboxAdapter.loop_thread_id``) and its handle (``ref``)
``{"source_id", "thread_key", "thread_ref"}`` (``thread_ref``: the JSON ``store.ref_to_json``
writes, as the ``inbox_items.thread_ref`` column): what the Inbox input adapter's
``draft_reply`` needs to fetch the thread fresh for a follow-up draft.

Public: ``thread_id``, ``thread_handle``, ``hand_off``.
"""
from __future__ import annotations

import logging
from typing import Optional

from core.bots.inputs import Participant
from core.messages import store
from core.messages.models import Identity, Message

logger = logging.getLogger(__name__)

INPUT = "inbox"


def thread_id(source_id: str, thread_key: str) -> str:
    """The id a Bot knows an Inbox thread by: the Inbox input's own
    (``bot_plugins.inbox.bot_input.thread_id``), so a loop, its reminder's link and the threads
    research is given name a thread the same way."""
    from bot_plugins.inbox.bot_input import thread_id as input_thread_id
    return input_thread_id(source_id, thread_key)


def thread_handle(source_id: str, msg: Message) -> dict:
    return {"source_id": source_id, "thread_key": msg.thread.key(),
            "thread_ref": store.ref_to_json(msg.thread)}


def _mail_to(msg: Message, me: Identity) -> Optional[Participant]:
    for addr in msg.extra.get("to") or ():
        if isinstance(addr, str) and addr.strip() and not me.is_me(addr):
            return Participant(id=addr.strip(), name=addr.strip())
    return None


def _in_pull(msg: Message, me: Identity, others: list[Message]) -> Optional[Participant]:
    same = [m for m in others if m.thread.key() == msg.thread.key() and not me.is_me(m.author_id)]
    before = [m for m in same if m.received_at <= msg.received_at]
    pick = (before[-1] if before else same[0]) if same else None
    return Participant(id=pick.author_id, name=pick.author_name or pick.author_id) if pick else None


async def _stored(source_id: str, msg: Message, me: Identity) -> Optional[Participant]:
    from database import db
    item_id = await db.inbox_later_item(source_id, msg.thread.key(), "")
    item = await db.inbox_get_item(item_id) if item_id else await db.inbox_group_item(source_id, msg.thread.key())
    if item and item.get("author_id") and not me.is_me(item["author_id"]):
        return Participant(id=item["author_id"], name=item.get("author") or item["author_id"])
    return None


async def _counterpart(source_id: str, msg: Message, me: Identity,
                       others: list[Message]) -> Optional[Participant]:
    found = _mail_to(msg, me) or _in_pull(msg, me, others)
    if found is not None:
        return found
    try:
        return await _stored(source_id, msg, me)
    except Exception as exc:  # noqa: BLE001 — the loop is kept with no counterpart
        logger.info("inbox: counterpart of an own message not found (%s)", type(exc).__name__)
        return None


async def hand_off(source_id: str, me: Identity, own: list[Message], others: list[Message]) -> int:
    """Hand one pull's thread activity to the Bots' open loops (module docstring).
    Returns how many of the person's own messages went. Never raises."""
    from core.bots.loops import ThreadActivity, note_activity
    try:
        others = sorted(others, key=lambda m: m.received_at)
        acts = []
        for msg in sorted(own, key=lambda m: m.received_at):
            acts.append(ThreadActivity(
                input=INPUT, thread=thread_id(source_id, msg.thread.key()),
                message_id=msg.external_id, author_id=msg.author_id, at=msg.received_at,
                own=True, text=msg.text or "", title=msg.title or "",
                author_name=msg.author_name or "",
                counterpart=await _counterpart(source_id, msg, me, others),
                ref=thread_handle(source_id, msg)))
        for msg in others:
            acts.append(ThreadActivity(
                input=INPUT, thread=thread_id(source_id, msg.thread.key()),
                message_id=msg.external_id, author_id=msg.author_id, at=msg.received_at,
                own=False, author_name=msg.author_name or "",
                ref=thread_handle(source_id, msg)))
        note_activity(acts)
        return len(own)
    except Exception:  # noqa: BLE001 — the pull's own work never fails on a Bot
        logger.warning("inbox: handing activity to the Bots failed", exc_info=True)
        return 0
