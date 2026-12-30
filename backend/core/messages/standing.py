"""How a Bot stands that has no wakes of its own but reads message sources (its row on the Bots page):
by its sources, for every Bot plugin that owns some.

- ``offline`` when a source of it needs a sign-in or has not been readable for long
  (``params.sources``, each with its fix, as a Bot's), ``paused`` when every one is switched off,
  ``connecting`` before the first read, else ``online``.

Public: ``sources_of``, ``row_of``, ``FEED_STALLED``.
"""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from core.bots.contract import Row
from core.messages import health, store
from core.messages.models import SourceCategory
from core.messages.owners import owner_of

#: a feed that could not be read for this long is said to be failing (one failed read of any
#: source is not: it is tried again at the next one)
FEED_STALLED = timedelta(days=1)


async def sources_of(owner: str) -> list[dict]:
    """The source rows of Bot *owner*. Raises when they cannot be read."""
    from database import db
    return [r for r in await db.inbox_list_sources() if owner_of(r["kind"]) == owner]


def _failing(row: dict) -> bool:
    if row["health"] == "auth_failed":
        return True
    if row["category"] == SourceCategory.CONVERSATION.value:
        return health.stalled_since(row) is not None
    last = store.parse_ts(row["last_pull_at"] or row["created_at"])
    return row["health"] == "error" and last is not None and store.now() - last > FEED_STALLED


def _status(rows: list[dict]) -> tuple[str, dict]:
    on = [r for r in rows if r["enabled"]]
    if not on:
        return "paused", {}
    broken = [{"kind": r["kind"], "source": "", "fix": r["fix"] or "", "why": r["last_error"] or ""}
              for r in on if _failing(r)]
    if broken:
        return "offline", {"sources": broken}
    return ("online" if any(r["last_pull_at"] for r in on) else "connecting"), {}


def row_of(bot_id: str, rows: list[dict], **more: Any) -> Row:
    """The row of a Bot that stands as its source *rows* do; *more*: what waits there and is new."""
    status, params = _status(rows)
    pulls = [r["last_pull_at"] for r in rows if r["last_pull_at"]]
    return Row(id=bot_id, status=status, params=params, last_wake_at=max(pulls) if pulls else None,
               sources=tuple(r["id"] for r in rows), **more)
