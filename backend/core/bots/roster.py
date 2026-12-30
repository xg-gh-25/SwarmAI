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

A Bot that **comes as a plugin** (``core.bots.plugins``, docs/design/2026-12-30-bots-as-plugins.md)
has the same row once it is set up (``plugin_bots``), at the place it names (``PLACES``: GitHub
Community and the feeds have theirs). It never reads the Inbox's store, so one that cannot be
read hides neither. One whose plugin failed comes last, ``offline`` with the code
``failed_to_load``, ``status_params`` ``{step: load | start | list, error: <kind>}`` and a plain
``status_reason``; a person who never set it up sees nothing of it.

``group`` puts each Bot where the page lists it: ``work``, then ``external``.

Public: ``WORK``, ``EXTERNAL``, ``SURE``, ``channel_bots``, ``inbox_alone``,
``plugin_bots``, ``in_order``, ``PLACES``, ``FAILED``.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Iterable, Optional

from core.inbox.owners import GITHUB, INBOX, SIGNALS, owner_of

WORK = "work"
EXTERNAL = "external"
_CHANNELS = (GITHUB, SIGNALS)
#: where each stands among the external Bots, smallest first; a plugin names a number between
PLACES = {GITHUB: 10, SIGNALS: 30}
LAST = 1_000        # a plugin that failed: what it says of its own place is in its code
FAILED = "failed_to_load"
_FAILED_AT = {"load": "Its code could not be loaded", "start": "It could not be started",
              "list": "It could not say how it stands"}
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


def _base(bot_id: str, state: str, code: str, params: dict) -> dict:
    return {"id": bot_id, "kind": "channel", "group": EXTERNAL, "status": state, "status_code": code,
            "status_params": params, "status_reason": "", "waiting": 0, "fresh": 0, "attention_count": 0,
            "waits": {}, "last_wake_at": None, "sources": []}


def _row(owner: str, rows: list[dict]) -> dict:
    pulls = [r["last_pull_at"] for r in rows if r["last_pull_at"]]
    return {**_base(owner, *_status(rows)), "last_wake_at": max(pulls) if pulls else None,
            "sources": [r["id"] for r in rows]}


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


def plugin_bots() -> list[tuple[int, dict]]:
    """``(place, row)`` of the Bots that come as plugins (module docstring). Blocking."""
    from core.bots import plugins
    rows, failed = plugins.standings()
    return [*((r.place, {**_base(r.id, r.status, r.status, dict(r.params)), "waiting": r.waiting,
                         "last_wake_at": r.last_wake_at}) for r in rows),
            *((LAST, {**_base(f.id, "offline", FAILED, {"step": f.step, "error": f.error}),
                      "status_reason": f"{_FAILED_AT[f.step]} ({f.error}). SwarmAI's log has the details."})
              for f in failed)]


def in_order(channels: list[dict], plugged: list[tuple[int, dict]]) -> list[dict]:
    """The channel Bots and the plugins' as the page lists them; the Inbox's row first."""
    placed = [*((PLACES.get(row["id"], 0), row) for row in channels), *plugged]
    return [row for _place, row in sorted(placed, key=lambda p: p[0])]
