"""What External Signals does while messages are collected (``core.bots.contract.Messages``).

- There is one feed source row (``FEED_SOURCE_ID``): its cursor and health live with the other sources;
  the feeds it pulls are read from ``Services/swarm-jobs/config.yaml`` ``feeds:`` (``jobs.config_io``) each
  time it is opened, so a feed edit applies at the next pull. ``prepare`` keeps the row in step.
- The first round after 07:00 local each day writes the day's picks (``trends.summarize`` over the last
  24 h of the feeds' items), in a task of its own: a slow model call holds up no pull, and two rounds
  write the day's picks once.

Public: ``SIGNALS``, ``FEED_SOURCE_ID``, ``enabled_feeds``, ``sync_feed_source``, ``kick_summary``,
``stop_summary``, ``MESSAGES``.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta
from typing import Mapping, Optional

from bot_plugins.signals import trends
from core.bots.contract import Messages
from core.messages import store
from core.messages.models import Lane, SourceCategory, SourceHealth
from core.messages.profile import user_profile
from core.messages.recent import TREND_ROWS
from core.ui_language import text

logger = logging.getLogger(__name__)

SIGNALS = "signals"
FEED_SOURCE_ID = "feed"
TREND_SUMMARY_HOUR = 7
LESS_LIKE_WINDOW = timedelta(days=60)
LESS_LIKE_ITEMS = 60
SUMMARY_TIMEOUT_S = 300.0     # bounds a model call that never returns; a slow one finishes well inside it

_TEXT_EN = {"feeds": "{n} feeds", "one": "1 feed"}
_TEXT_ZH = {"feeds": "{n} 个 feed", "one": "1 个 feed"}

_summary: Optional[asyncio.Task] = None


def enabled_feeds() -> list[dict]:
    """The enabled feeds of config.yaml (blocking: a file read)."""
    from jobs.config_io import read_config
    feeds = read_config().get("feeds") or []
    return [f for f in feeds if isinstance(f, dict) and f.get("enabled", True) is not False]


async def sync_feed_source() -> int:
    """Keep the one feed source row in step with config.yaml: enabled while at least one
    feed is enabled. Returns the number of enabled feeds."""
    from database import db
    feeds = await store.run_blocking(enabled_feeds)
    row = await db.inbox_get_source(FEED_SOURCE_ID)
    stamp = store.ts(store.now())
    if row is None:
        if not feeds:
            return 0
        await db.inbox_put_source({
            "id": FEED_SOURCE_ID, "kind": "feed", "backend": "feed",
            "category": SourceCategory.FEED.value, "config": "{}", "enabled": 1,
            "interval_s": store.DEFAULT_INTERVAL_S[SourceCategory.FEED.value], "cursor": None,
            "me": None, "can_send": 0, "health": SourceHealth.OK.value, "fix": "",
            "last_pull_at": None, "last_attempt_at": None, "last_error": "",
            "created_at": stamp, "updated_at": stamp})
    elif bool(row["enabled"]) != bool(feeds):
        await db.inbox_update_source(FEED_SOURCE_ID, stamp, enabled=1 if feeds else 0)
    return len(feeds)


def _said(n: int) -> str:
    return text(_TEXT_EN, _TEXT_ZH, "one" if n == 1 else "feeds", n=n)


async def _prepare() -> Mapping[str, str]:
    return {FEED_SOURCE_ID: _said(await sync_feed_source())}


# ── the day's picks ──────────────────────────────────────────────────────────

async def maybe_summarize_trends() -> bool:
    """The first pull after 07:00 local each day writes the day's trend summary."""
    from database import db
    local = datetime.now().astimezone()
    if local.hour < TREND_SUMMARY_HOUR:
        return False
    day = local.date().isoformat()
    latest = await db.inbox_latest_trend_summary()
    if latest and latest["day"] == day:
        return False
    rows = await db.inbox_items_since(Lane.TREND.value,
                                      store.ts(store.now() - timedelta(hours=24)), TREND_ROWS, owner=SIGNALS)
    if not rows:
        return False
    try:
        less = await db.inbox_less_like(store.ts(store.now() - LESS_LIKE_WINDOW), LESS_LIKE_ITEMS)
        points = await trends.summarize(
            [store.item_message(r) for r in rows], await store.run_blocking(user_profile),
            less=[f"{r['source_kind'].partition(':')[2]}: {r['title'] or r['excerpt'][:120]}" for r in less])
    except Exception as exc:  # noqa: BLE001 — tried again at the next pull
        logger.info("inbox: trend summary failed (%s)", type(exc).__name__)
        return False
    # external ids are unique per source only: a source links to an item only when
    # exactly one trend item has its id
    by_ext: dict[str, list[dict]] = {}
    for r in rows:
        by_ext.setdefault(r["external_id"], []).append(r)
    out = []
    for p in points:
        sources = []
        for s in p.sources:
            matches = by_ext.get(s.external_id) or []
            item = matches[0] if len(matches) == 1 else None
            sources.append({"title": s.title, "source_label": s.source_label,
                            "item_id": item["id"] if item else None, "url": item["url"] if item else ""})
        # the first source is also the point's own item: how a point was stored before it
        # could have several
        out.append({"title": p.title, "why": p.why, **{k: sources[0][k] for k in ("source_label", "item_id", "url")},
                    "sources": sources})
    await db.inbox_put_trend_summary({"id": store.new_id("ts"), "day": day,
                                      "generated_at": store.ts(store.now()),
                                      "points": json.dumps(out, ensure_ascii=False)})
    return True


def kick_summary() -> Optional[asyncio.Task]:
    """Start the day's picks in the background, unless that is already running."""
    global _summary
    loop = asyncio.get_running_loop()
    if _summary is not None and not _summary.done() and _summary.get_loop() is loop:
        return None
    _summary = loop.create_task(_summarize_once(), name="signals-trend-summary")
    return _summary


async def _summarize_once() -> None:
    try:
        await asyncio.wait_for(maybe_summarize_trends(), SUMMARY_TIMEOUT_S)
    except asyncio.TimeoutError:
        logger.warning("inbox: trend summary gave no answer within %d s", int(SUMMARY_TIMEOUT_S))
    except Exception:  # noqa: BLE001 — tried again after the next pull
        logger.exception("inbox: trend summary failed")


async def stop_summary() -> None:
    task = _summary
    if task is not None and not task.done():
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


MESSAGES = Messages(prepare=_prepare, round=kick_summary)
