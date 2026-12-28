"""What the person did with an Inbox item, with the thread's facts (design 2026-11-27-bots §8.5).

Behaviour is the Inbox Bot's calibration signal: what the person replied to, dismissed,
left unanswered and edited. One ``inbox_owner_feedback`` row per item and action
(``db.inbox_insert_owner_feedback``; a second one of the same action is ignored):

- ``replied`` — the person answered: their own message in the thread, seen at a pull
  (``core.inbox.runner.ingest``, every open item of the thread it answers, any lane: a
  reply to an AWARE item is the "misrouted" measure), or a reply sent from the Inbox
  (``core.inbox.send``). ``facts.origin`` says which (``elsewhere`` / ``inbox``, or
  ``auto`` for a reply an older version's Bot sent itself);
- ``dismissed`` — 不用回 in the Inbox (``routers.inbox.item_action``);
- ``edited`` — a draft sent after the person changed it (``core.inbox.send``);
- ``ignored`` — an open REPLY item untouched ``IGNORED_AFTER`` after it arrived
  (``sweep_ignored``, once per runner cycle).

``facts``: who (author id and name), the thread key, when it was received, its lane,
whether it waited on a reply, the source kind, whether it was a direct message, and
whether a Bot had prepared a draft for it (``bot_draft``). In v1 only the Inbox Bot's
measures read these rows (``core.inbox.bot_input``). They live in ``data.db`` only, like
every Inbox table: never in a backup or an index; removing a source removes them.

Recording never fails its caller: an error is logged and the pull, send or action goes
on.

Public: ``ACTIONS``, ``IGNORED_AFTER``, ``item_facts``, ``record``,
``record_thread_replied``, ``sweep_ignored``.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from typing import Optional

from core.inbox import store

logger = logging.getLogger(__name__)

ACTIONS = ("replied", "dismissed", "ignored", "edited")
IGNORED_AFTER = timedelta(days=2)


def item_facts(item: dict, *, bot_draft: bool, origin: str = "") -> dict:
    """The facts of an item an owner-feedback row keeps."""
    try:
        meta = json.loads(item.get("meta") or "{}")
    except ValueError:
        meta = {}
    facts = {"who": item.get("author_id") or "", "who_name": item.get("author") or "",
             "thread": item.get("thread_key") or "", "received": item.get("received_at") or "",
             "lane": item.get("lane") or "", "needs_reply": item.get("lane") == "reply",
             "source_kind": item.get("source_kind") or "",
             "is_direct": bool(meta.get("is_direct")) if isinstance(meta, dict) else False,
             "bot_draft": bool(bot_draft)}
    if origin:
        facts["origin"] = origin
    return facts


async def _bot_drafted(item_id: str) -> bool:
    from core.inbox.drafting import BOT_MAKER_PREFIX
    from database import db
    return any(str(m or "").startswith(BOT_MAKER_PREFIX)
               for m in await db.inbox_item_draft_models(item_id))


async def record(item: dict, action: str, *, origin: str = "",
                 at: Optional[datetime] = None) -> bool:
    """One row of what the person did with *item*. False when not written (already
    recorded, or an error, which is logged)."""
    from database import db
    if action not in ACTIONS:
        raise ValueError(f"unknown owner action {action!r}")
    try:
        facts = item_facts(item, bot_draft=await _bot_drafted(item["id"]), origin=origin)
        return await db.inbox_insert_owner_feedback({
            "id": store.new_id("of"), "item_id": item["id"], "source_id": item["source_id"],
            "thread_key": item.get("thread_key") or "", "action": action,
            "facts": json.dumps(facts, ensure_ascii=False),
            "created_at": store.ts(at or store.now())})
    except Exception as exc:  # noqa: BLE001 — the pull, send or action goes on
        logger.warning("inbox: owner feedback %s for %s not recorded (%s)", action,
                       item.get("id"), type(exc).__name__)
        return False


async def record_thread_replied(source_id: str, thread_key: str, until: str, *, origin: str = "elsewhere",
                                waiting_only: bool = False) -> int:
    """The person wrote in a thread at *until*: a ``replied`` row for every open item of
    it received at or before then that waited on them. Call it before the items are
    closed. An item they took back after that is not one it answers. *waiting_only*: not the AWARE items without a date, for an answer given in another
    place than the thread. Returns the rows written."""
    from database import db
    try:
        rows = await db.inbox_open_thread_rows(source_id, thread_key, until)
    except Exception as exc:  # noqa: BLE001
        logger.warning("inbox: thread items for owner feedback unreadable (%s)", type(exc).__name__)
        return 0
    written = 0
    for row in rows:
        meta = json.loads(row.get("meta") or "{}")
        if (origin == "elsewhere" and str(meta.get("still_open_at") or "") >= until) \
                or (waiting_only and row["lane"] == "aware" and not meta.get("due")):
            continue
        written += bool(await record(row, "replied", origin=origin))
    return written


async def sweep_ignored(now: Optional[datetime] = None) -> int:
    """An ``ignored`` row for each open REPLY item older than ``IGNORED_AFTER`` that has
    none yet. Returns the rows written."""
    from database import db
    current = now or store.now()
    try:
        rows = await db.inbox_unanswered_reply_items(store.ts(current - IGNORED_AFTER))
    except Exception as exc:  # noqa: BLE001
        logger.warning("inbox: unanswered items unreadable (%s)", type(exc).__name__)
        return 0
    written = 0
    for row in rows:
        written += bool(await record(row, "ignored", at=current))
    return written
