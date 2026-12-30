"""The recent items of the feeds, for whoever uses them as material (a Bot plugin): the one way to
them, so nobody else reads the tables. What was collected is there whatever the feeds' own plugin does.

Public: ``feed_items``, ``TREND_ROWS``.
"""
from __future__ import annotations

from datetime import timedelta
from typing import Callable

#: the most items one look at the last days reads
TREND_ROWS = 5_000


async def feed_items(days: int, limit: int, *, accepts: Callable[[str], bool]) -> "list[dict]":
    """The hottest items of the last *days*, at most *limit*, every feed getting its share:
    ``[{"url", "title", "text", "heat"}]``. *accepts* says which addresses the caller can use;
    the others take no place. The texts are strangers' and whole. Raises when the store
    cannot be read."""
    from core.messages import store
    from core.messages.heat import fair_share, heat_of
    from core.messages.models import Lane, SourceCategory
    from core.messages.owners import owner_of
    from database import db
    since = store.ts(store.now() - timedelta(days=days))
    owners = {owner_of(s["kind"]) for s in await db.inbox_list_sources() if s["category"] == SourceCategory.FEED.value}
    rows = [r for owner in sorted(owners) for r in await db.inbox_items_since(Lane.TREND.value, since, TREND_ROWS, owner=owner)]
    items = {m.url: m for m in map(store.item_message, rows) if accepts(m.url or "")}
    return [{"url": m.url, "title": m.title, "text": m.text, "heat": heat.words() if (heat := heat_of(m)) else ""}
            for m in fair_share(items.values(), limit)]
