"""What the Inbox does while messages are collected (``core.bots.contract.Messages``).

- Messages that begin with the mark of a colleague's assistant are completed with whose account they
  come from, and shown as the assistant's (``core.inbox.assistants``).
- The person's own messages go, in memory only, to the Bots' open loops, with the others' without their
  text (``core.inbox.open_loops``; design 2026-11-27-bots §8.2 C).
- Once a pull of its own channels is stored: its open items are followed (``core.inbox.follow_up``:
  answered elsewhere, by a reaction, or moved on), the groups' entries brought up to date
  (``core.inbox.groups``) and the automatic replies woken (``core.inbox.auto_reply.engine``, tasks of their own).
- A row of what waits for a reply says what the automatic replies do about it (``auto_reply.views``).

Public: ``MESSAGES``.
"""
from __future__ import annotations

import logging
from typing import Mapping

from core.bots.contract import Messages
from core.inbox import assistants, follow_up, groups, store
from core.inbox.auto_reply import engine as auto_reply, views
from core.inbox.owners import INBOX, owner_of
from core.inbox.profile import user_profile
from core.inbox.sources.common import operation_budget

logger = logging.getLogger(__name__)


async def _stored(row: dict, me, own: list, others: list) -> int:
    from core.inbox.open_loops import hand_off
    if owner_of(row["kind"]) == INBOX:      # the Inbox Bot reads its own sources only
        return await hand_off(row["id"], me, own, others)
    if others:
        # another Bot's source: only that someone wrote, so a loop kept from before the
        # sources were split still closes when it is answered; it opens none
        await hand_off(row["id"], me, [], others)
    return 0


def _changed() -> None:
    """The Bots on the Inbox are checked now, a hint only: what wakes a Bot is what is past its own
    cursor, so an item no wake finished wakes it at a later check whether or not this ran."""
    from core.bots.triggers import check_now
    check_now(INBOX)


async def _pulled(row: dict, source, me, left: float) -> None:
    """*left*: the seconds of the source's budget its pull did not use; with none, what
    is known already still closes items, and no conversation is read."""
    profile = await store.run_blocking(user_profile)
    try:
        with operation_budget(left):
            done = await follow_up.run(row, source, me, profile=profile)
        if done["closed"] or done["changed"]:
            _changed()
    except Exception:  # noqa: BLE001 — the pull itself stands; followed up at the next one
        logger.warning("inbox: following up the open items of %s failed", row["id"], exc_info=True)
    try:
        await groups.update(row, profile=profile)
    except Exception:  # noqa: BLE001 — as above
        logger.warning("inbox: the group entries of %s failed", row["id"], exc_info=True)
    auto_reply.wake()


async def _beside(lane: str, ids: list[str]) -> Mapping[str, dict]:
    return await views.for_items(ids) if lane == "reply" else {}


MESSAGES = Messages(complete=assistants.with_handles, named=assistants.load, stored=_stored, changed=_changed,
                    pulled=_pulled, beside=_beside)
