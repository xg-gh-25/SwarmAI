"""An open item is closed because the person answered it outside the app.

``runner.ingest`` calls ``answered_by`` for each message of the person's a pull brings, whatever the
source: what waited in its thread is answered, and leaves the lists. Whose item it is and which Bot
stands for it does not matter here. A Bot that finds an answer in another way (another place, a
search) closes the item with ``close``.

How it was answered is kept in meta ``answered`` (``how``, ``id``, ``at``, ``url``, ``where``) and shown
with a way back (``db.inbox_take_back``).

Public: ``answered_by``, ``close``.
"""
from __future__ import annotations

import json

from core.messages import feedback, store
from core.messages.models import Message


def _evidence(m: Message, how: str = "") -> dict:
    how = how or ("mail" if m.thread.source_kind == "mail" else "chat" if m.is_direct else "thread")
    meta = {"group_name": m.extra.get("channel_name"), "group_dm": m.extra.get("group_dm")}
    return {"how": how, "id": m.external_id, "at": store.ts(m.received_at), "url": m.url,
            "where": store.group_label(meta) if m.is_group else ""}


async def close(source_id: str, thread_key: str, m: Message, how: str = "", *, waiting_only: bool = True) -> int:
    """The person's message *m* answers what waits in one thread, as it stood then."""
    from database import db
    at = store.ts(m.received_at)
    await feedback.record_thread_replied(source_id, thread_key, at, waiting_only=waiting_only)
    return await db.inbox_close_thread(source_id, thread_key, at, store.ts(store.now()), said_at=at,
                                       answered=json.dumps(_evidence(m, how), ensure_ascii=False))


async def answered_by(source_id: str, m: Message) -> int:
    """The person wrote *m*: close what waits in its thread. Returns how many."""
    return await close(source_id, m.thread.key(), m, waiting_only=False)
