"""Group talk as the message layer keeps it: a message in a group that does not name the person waits
for nobody (``triage.rule_lane``). It is stored as SKIP, in no list; what a Bot tells the person about
the groups is one entry a conversation, an ``inbox_items`` row of origin ``ORIGIN`` in the same lane, so no
lane, count or notice ever holds it.

``resort`` puts right what an older version stored: a group DM was taken for a direct message,
so what anyone said there waited for a reply.

Public: ``ORIGIN``, ``resort``.
"""
from __future__ import annotations

import logging
from typing import Any

from core.messages import store
from core.messages.models import ItemState, Lane

logger = logging.getLogger(__name__)

ORIGIN = "group"


async def resort(row: dict, source: Any) -> int:
    """Sort the open items an older version stored by today's rules (``source.facts_of``), once
    each. A group message that does not name the person waits for nobody: it joins its group's
    entry, its text and time kept. Returns how many did."""
    from database import db
    facts_of = getattr(source, "facts_of", None)
    if not callable(facts_of):
        return 0
    moved = 0
    for item in await db.inbox_unsorted_items(row["id"]):
        m = facts_of(store.item_message(item))
        stamp = store.ts(store.now())
        values: dict = {"is_direct": m.is_direct, "is_group": m.is_group, "mentions_me": m.mentions_me}
        fields: dict = {}
        if m.is_group:
            values.update(group_name=m.extra.get("channel_name") or "", group_dm=bool(m.extra.get("group_dm")))
            if not m.mentions_me:
                values.update(due=None, needs_action=None)
                fields = {"lane": Lane.SKIP.value, "state": ItemState.OPEN.value, "snooze_until": None,
                          "triaged_at": item["triaged_at"] or stamp}
            else:
                ref = store.item_ref(m)
                await db.inbox_set_thread_key(item["id"], ref.key(), store.ref_to_json(ref))
        done = await db.inbox_patch_meta(item["id"], stamp, values, expect_state=item["state"], **fields)
        moved += bool(done and fields)
    if moved:
        logger.info("inbox: %d open items of %s were group talk, not messages to the person", moved, row["id"])
    return moved
