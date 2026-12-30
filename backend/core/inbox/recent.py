"""The recent items of the feeds, for whoever uses them as material (a Bot plugin): the one way to
them from outside the Inbox, so nobody else reads its tables.

Public: ``feed_items``.
"""
from __future__ import annotations

from datetime import timedelta
from typing import Callable


async def feed_items(days: int, limit: int, *, accepts: Callable[[str], bool]) -> "list[dict]":
    """The hottest items of the last *days*, at most *limit*, every feed getting its share:
    ``[{"url", "title", "text", "heat"}]``. *accepts* says which addresses the caller can use;
    the others take no place. The texts are strangers' and whole. Raises when the store
    cannot be read."""
    from core.inbox import store
    from core.inbox.heat import fair_share, heat_of
    from core.inbox.models import Lane
    from core.inbox.owners import SIGNALS
    from core.inbox.runner import TREND_ROWS
    from database import db
    since = store.ts(store.now() - timedelta(days=days))
    rows = await db.inbox_items_since(Lane.TREND.value, since, TREND_ROWS, owner=SIGNALS)
    items = {m.url: m for m in map(store.item_message, rows) if accepts(m.url or "")}
    return [{"url": m.url, "title": m.title, "text": m.text, "heat": heat.words() if (heat := heat_of(m)) else ""}
            for m in fair_share(items.values(), limit)]
