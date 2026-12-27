"""Every Bot the Bots page lists, in one answer (docs/design/2026-12-27-bots-redesign.md):
the person's Bots (``Bots/<id>``, each with its card) and the two that come with their
sources.

A **channel Bot** (``kind: channel``) is a source owner without a definition of its own
(``core.inbox.owners``): GitHub Community (the person's GitHub notifications and the
comments proposed for them) and External Signals (the feeds). It is there once the person
connected a source of it, reads on its sources' own interval, runs no wake, and never
sends a message by itself. Its row:

- ``status``: ``offline`` when a source of it cannot be read (``status_params.sources``,
  each with its fix, as a Bot's), ``paused`` when every one is switched off, ``connecting``
  before the first read, else ``online``;
- ``waiting``: what a person has to decide there (threads awaiting a reply, proposed
  comments); ``fresh``: threads only to know, or today's picks. None of these is in
  ``attention_count``, which stays 0: only the work Bots move the number on the nav card.

``group`` puts each Bot where the page lists it: ``work``, then ``external``.

Public: ``WORK``, ``EXTERNAL``, ``channel_bots``.
"""
from __future__ import annotations

from datetime import datetime

from core.inbox.owners import GITHUB, SIGNALS, owner_of

WORK = "work"
EXTERNAL = "external"
_CHANNELS = (GITHUB, SIGNALS)
_FAILING = ("auth_failed", "error")


def _status(rows: list[dict]) -> tuple[str, str, dict]:
    """``(state, code, params)`` of a channel Bot from its source *rows*."""
    on = [r for r in rows if r["enabled"]]
    if not on:
        return "paused", "paused", {}
    broken = [{"kind": r["kind"], "source": "", "fix": r["fix"] or "", "why": r["last_error"] or ""}
              for r in on if r["health"] in _FAILING]
    if broken:
        return "offline", "offline", {"sources": broken}
    if not any(r["last_pull_at"] for r in on):
        return "connecting", "connecting", {}
    return "online", "online", {}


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
        state, code, params = _status(rows)
        counts = await store.counts(owner)
        waiting = counts["reply"] + counts["proposed"]
        fresh = await _picked_today() if owner == SIGNALS else counts["aware"]
        pulls = [r["last_pull_at"] for r in rows if r["last_pull_at"]]
        out.append({"id": owner, "kind": "channel", "group": EXTERNAL,
                    "status": state, "status_code": code, "status_params": params, "status_reason": "",
                    "waiting": 0 if owner == SIGNALS else waiting, "fresh": fresh,
                    "attention_count": 0, "last_wake_at": max(pulls) if pulls else None,
                    "sources": [r["id"] for r in rows]})
    return out
