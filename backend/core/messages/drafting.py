"""Make and store one reply draft for an Inbox item.

Design: ``docs/design/2026-11-20-inbox.md`` §6.3. ``prepare_draft`` is the one place a
draft row is made: the API makes one when the person opens a reply item (and on
重新起草, ``routers.inbox``), and a Bot makes one ahead of the person
(an input's ``draft_reply``, design 2026-11-27-bots §8.2 B) with the research notes its
research step wrote for the thread: they go to ``drafts.make_draft`` and are kept on the
row as ``evidence`` (JSON ``[{text, brain, unit}]``), and the row's ``model`` names the Bot
(``bots:<id>``). Either way it is an ordinary ``inbox_drafts`` row: the Inbox opens it and
sends from it as from any other. The row also keeps the reply target the thread had when
the draft was made (``target``, the ``ReplyTarget`` JSON, and ``target_sha``, its
``models.target_sha``; empty when the source cannot reply there), a record of what the
draft was written for (every send checks the target fresh, ``core.messages.send``). The thread is fetched fresh from the item's source; the
only context is that thread and the person's own messages in it plus, when the source
offers ``own_messages_to(thread)``, their recent messages to the one person a reply to
this thread reaches (the source returns none when a reply reaches anyone else: a
channel thread, a Reply-To elsewhere). Any message by someone else is dropped before
drafting (``drafts.make_draft`` drops them again).

When its thread was read is kept with the item (meta ``draft_read``): a message that came after
that puts the draft out of date (``store.draft_outdated``), and it is made again.

A failure raises ``DraftUnavailable`` with the HTTP status and code the route answers
with: ``cannot_send`` (409, the item's source is not configured), ``source_unavailable``
(503, the source cannot be opened), ``draft_unavailable`` (503, signed out, no model).

Public: ``DraftUnavailable``, ``prepare_draft``, ``own_messages_to``, ``MAKER``,
``BOT_MAKER_PREFIX``, ``DRAFT_HISTORY_TIMEOUT_S``.
"""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import asdict, replace
from typing import Sequence

from core.messages import drafts, runner, store
from core.messages.models import target_sha

logger = logging.getLogger(__name__)

DRAFT_HISTORY_TIMEOUT_S = 30.0
#: the ``model`` of a draft the person asked for (opening an item, 重新起草)
MAKER = "drafts.make_draft"
#: a draft a Bot prepared: ``bots:<bot id>``
BOT_MAKER_PREFIX = "bots:"


class DraftUnavailable(Exception):
    """No draft was made. ``status`` / ``code`` / ``message``: the route's answer."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


async def own_messages_to(source, thread) -> list:
    """The source's optional ``own_messages_to``: the person's own recent messages to the
    one person a reply to ``thread`` reaches (none when the source has no such method, the
    reply reaches anyone else, or it fails)."""
    fn = getattr(source, "own_messages_to", None)
    if not callable(fn):
        return []
    try:
        return list(await asyncio.wait_for(fn(thread, drafts.HISTORY_MESSAGES),
                                           DRAFT_HISTORY_TIMEOUT_S))
    except Exception as exc:  # noqa: BLE001 — the thread alone still makes a draft
        logger.info("inbox: own messages to the counterparty unavailable (%s)", type(exc).__name__)
        return []


async def prepare_draft(item: dict, *, notes: Sequence[drafts.ResearchNote] = (),
                        by: str = MAKER) -> dict:
    """One draft of *item* from its thread fetched fresh, stored as an ``inbox_drafts``
    row made by *by*, with *notes* as its evidence (module docstring). Returns the row.
    Raises ``DraftUnavailable``."""
    from database import db
    source_row = await db.inbox_get_source(item["source_id"])
    if source_row is None:
        raise DraftUnavailable(409, "cannot_send", "the item's source is not configured")
    try:
        source = await store.open_source(source_row)
    except Exception as exc:  # noqa: BLE001
        raise DraftUnavailable(503, "source_unavailable", type(exc).__name__) from None
    try:
        me = store.identity_from_row(source_row) or await source.whoami()
        ref = store.ref_from_json(item["thread_ref"])
        read_at = store.ts(store.now())
        thread = await source.thread(ref)
        history = list(thread.messages) + await own_messages_to(source, thread)
        # only the person's own words: whatever a source returns, nobody else's text is drafted from
        history = [m for m in history if me.is_me(m.author_id)]
        named = await runner.names()     # after *history*: only what the model is shown is turned
        thread_shown = replace(thread, messages=tuple(named.message(m) for m in thread.messages))
        draft = await (drafts.make_draft(thread_shown, me, history, research_notes=tuple(notes)) if notes
                       else drafts.make_draft(thread_shown, me, history))
    except Exception as exc:  # noqa: BLE001 — signed out, no model: the UI shows it
        logger.info("inbox: draft for %s failed: %s", item["id"], type(exc).__name__)
        raise DraftUnavailable(503, "draft_unavailable", type(exc).__name__) from None
    finally:
        try:
            await source.close()
        except Exception:  # noqa: BLE001
            logger.debug("inbox: source close failed", exc_info=True)
    row = {"id": store.new_id("dr"), "item_id": item["id"], "text": draft.text,
           "lang": draft.lang or "", "note": draft.note or "", "model": by,
           "created_at": store.ts(store.now()),
           "evidence": json.dumps([{"text": n.text, "brain": n.brain, "unit": n.unit} for n in notes],
                                  ensure_ascii=False),
           "target": json.dumps(asdict(thread.target), ensure_ascii=False) if thread.target else "{}",
           "target_sha": target_sha(thread.target, ref) if thread.target else ""}
    await db.inbox_insert_draft(row)
    current = await db.inbox_get_item(item["id"]) or item
    await db.inbox_patch_meta(item["id"], row["created_at"], {"draft_read": {"id": row["id"], "at": read_at}},
                              expect_state=current["state"])
    return row
