"""How GitHub Community plugs into SwarmAI (``core.bots.contract.Plugin``): the person's GitHub
notifications, the comments proposed for them and what their jobs posted there, one message source. It
runs no wake; every send there is the person's click.

What waits is what the person has to decide there: threads awaiting a reply and proposed comments, by
kind ``post`` (comments their producer is sure enough of, ``SURE``), ``unsure`` (the others) and ``answer``
(someone wrote back). None of it moves the number on the nav card."""
from __future__ import annotations

from core.bots.contract import Plugin, Row
from core.messages import standing, store

GITHUB = "github"
#: a proposed comment below this confidence (0-10) is folded away on the page; one whose
#: producer gave none is shown
SURE = 7


async def _rows() -> list[Row]:
    from database import db
    rows = await standing.sources_of(GITHUB)
    if not rows:
        return []
    counts = await store.counts(GITHUB)
    sure = [store.item_out(r)["confidence"] for r in await db.inbox_list_items("proposed", owner=GITHUB)]
    unsure = sum(1 for c in sure if c is not None and c < SURE)
    return [standing.row_of(GITHUB, rows, waiting=counts["reply"] + counts["proposed"], fresh=counts["aware"],
                            waits={"post": len(sure) - unsure, "unsure": unsure,
                                   "answer": counts["reply"] + counts["aware"]})]


PLUGIN = Plugin(rows=_rows)
