"""Every Bot the Bots page lists, in one answer (docs/design/2026-12-27-bots-redesign.md):
the person's Bots (``Bots/<id>``, each with its card) and the two that come with their
sources.

A **channel Bot** (``kind: channel``) is a source owner without a definition of its own
(``core.inbox.owners``): GitHub Community (the person's GitHub notifications and the
comments proposed for them) and External Signals (the feeds). It is there once the person
connected a source of it, reads on its sources' own interval, runs no wake, and never
sends a message by itself. Its row:

- ``status``: ``offline`` when a source of it needs a sign-in or has not been readable for long (``status_params.sources``,
  each with its fix, as a Bot's), ``paused`` when every one is switched off, ``connecting``
  before the first read, else ``online``;
- ``waiting``: what a person has to decide there (threads awaiting a reply, proposed
  comments), by kind in ``waits`` (``post``: proposed comments their producer is sure enough
  of, ``SURE``; ``unsure``: the others; ``answer``: someone wrote back); ``fresh``: threads only to know, or today's picks. None of these is in
  ``attention_count``, which stays 0: only the work Bots move the number on the nav card.

The work channels without an Inbox Bot (the person deleted it, or it could not be made) are
listed the same way, as ``inbox`` (``inbox_alone``): what waits there is counted, since it
is the person's work, and a message collected is never out of reach.

A **publishing Bot** (``core.social``, docs/design/2026-12-29-publishing-bot.md) has the same
row once it is set up, after GitHub Community (``with_publishing``). Its ``waiting`` is the
finished notes and the comments worth answering, and it reads its own files, never the Inbox's
store, so one that cannot be read hides neither.

``group`` puts each Bot where the page lists it: ``work``, then ``external``.

Public: ``WORK``, ``EXTERNAL``, ``SURE``, ``channel_bots``, ``inbox_alone``,
``publishing_bots``, ``with_publishing``.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Iterable, Optional

from core.inbox.owners import GITHUB, INBOX, SIGNALS, owner_of

WORK = "work"
EXTERNAL = "external"
_CHANNELS = (GITHUB, SIGNALS)
#: a feed that could not be read for this long is said to be failing (one failed read of any
#: source is not: it is tried again at the next one)
FEED_STALLED = timedelta(days=1)
#: a proposed comment below this confidence (0-10) is folded away on the page; one whose
#: producer gave none is shown
SURE = 7


def _failing(row: dict) -> bool:
    from core.inbox import health, store
    if row["health"] == "auth_failed":
        return True
    if row["category"] == "conversation":
        return health.stalled_since(row) is not None
    last = store.parse_ts(row["last_pull_at"] or row["created_at"])
    return row["health"] == "error" and last is not None and store.now() - last > FEED_STALLED


def _status(rows: list[dict]) -> tuple[str, str, dict]:
    """``(state, code, params)`` of a channel Bot from its source *rows*."""
    on = [r for r in rows if r["enabled"]]
    if not on:
        return "paused", "paused", {}
    broken = [{"kind": r["kind"], "source": "", "fix": r["fix"] or "", "why": r["last_error"] or ""}
              for r in on if _failing(r)]
    if broken:
        return "offline", "offline", {"sources": broken}
    if not any(r["last_pull_at"] for r in on):
        return "connecting", "connecting", {}
    return "online", "online", {}


def _row(owner: str, rows: list[dict]) -> dict:
    state, code, params = _status(rows)
    pulls = [r["last_pull_at"] for r in rows if r["last_pull_at"]]
    return {"id": owner, "kind": "channel", "group": EXTERNAL, "status": state, "status_code": code,
            "status_params": params, "status_reason": "", "waiting": 0, "fresh": 0, "attention_count": 0,
            "waits": {}, "last_wake_at": max(pulls) if pulls else None, "sources": [r["id"] for r in rows]}


async def _github_waits(counts: dict) -> dict[str, int]:
    from core.inbox import store
    from database import db
    sure = [store.item_out(r)["confidence"] for r in await db.inbox_list_items("proposed", owner=GITHUB)]
    unsure = sum(1 for c in sure if c is not None and c < SURE)
    return {"post": len(sure) - unsure, "unsure": unsure, "answer": counts["reply"] + counts["aware"]}


async def _picked_today() -> int:
    """How many picks today's summary of the feeds holds."""
    import json

    from database import db
    latest = await db.inbox_latest_trend_summary()
    if not latest or latest["day"] != datetime.now().astimezone().date().isoformat():
        return 0
    points = json.loads(latest["points"] or "[]")
    return len(points) if isinstance(points, list) else 0


async def channel_bots() -> list[dict]:
    """The channel Bots' rows (module docstring), in the page's order. Raises when the
    Inbox's store cannot be read."""
    from core.inbox import store
    from database import db
    await store.sync_feed_source()
    sources = await db.inbox_list_sources()
    out = []
    for owner in _CHANNELS:
        rows = [r for r in sources if owner_of(r["kind"]) == owner]
        if not rows:
            continue
        counts = await store.counts(owner)
        waiting = counts["reply"] + counts["proposed"]
        fresh = await _picked_today() if owner == SIGNALS else counts["aware"]
        waits = await _github_waits(counts) if owner == GITHUB else {}
        out.append({**_row(owner, rows), "waiting": 0 if owner == SIGNALS else waiting, "fresh": fresh, "waits": waits})
    return out


async def inbox_alone(keys: Optional[Iterable[str]]) -> Optional[dict]:
    """The Inbox's row when no Bot of that id exists (module docstring); *keys*: what waits
    there, one ``<kind>:<id>`` each, None when it could not be read. None without a source."""
    from core.bots.cards import by_kind
    from database import db
    rows = [r for r in await db.inbox_list_sources() if owner_of(r["kind"]) == INBOX]
    if not rows:
        return None
    count = None if keys is None else len(set(keys))
    return {**_row(INBOX, rows), "group": WORK, "waiting": count, "attention_count": count, "waits": by_kind(keys)}


def publishing_bots() -> list[dict]:
    """The row of each publishing Bot that is set up (module docstring). Blocking."""
    from core.social import service
    from core.social.platforms import PLATFORMS
    from core.social.store import Store
    out = []
    for platform in PLATFORMS:
        now = service.standing(Store(platform))
        if now is None:
            continue
        status = "online" if now["enabled"] else "paused"
        out.append({"id": platform, "kind": "channel", "group": EXTERNAL, "status": status, "status_code": status,
                    "status_params": now["params"], "status_reason": "", "waiting": now["waiting"], "fresh": 0,
                    "attention_count": 0, "waits": {}, "last_wake_at": now["last_wake_at"], "sources": []})
    return out


def with_publishing(channels: list[dict], publishing: list[dict]) -> list[dict]:
    """*channels* with the publishing Bots after GitHub Community, before the feeds."""
    at = next((i for i, row in enumerate(channels) if row["id"] == SIGNALS), len(channels))
    return [*channels[:at], *publishing, *channels[at:]]
