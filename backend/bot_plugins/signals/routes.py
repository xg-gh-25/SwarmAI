"""External Signals' routes: the day's picks, and the feeds they come from. They keep the addresses
they had as part of the Inbox (``/api/inbox/trends``, ``/api/inbox/feeds``).

- ``GET  /api/inbox/trends/summary``            -> ``TrendSummaryOut``
- ``GET/POST /api/inbox/feeds``, ``PUT/DELETE /api/inbox/feeds/{id}``,
  ``POST/DELETE /api/inbox/feeds/{id}/members``. ``GET /api/inbox/feeds`` -> ``FeedsOut``.

A feed lives in config.yaml (``feeds:``): every write goes through the one write path
``jobs.config_io.mutate_config``, and is refused (403) to a job's caller
(``core.caller_policy.refuse_job``); any other caller with a credential may. Blocking work (config.yaml
reads and writes) runs on ``executors.run_nav``.

Public: ``router``.
"""
from __future__ import annotations

import json
from datetime import timedelta

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from bot_plugins.signals import rising
from bot_plugins.signals.messages import SIGNALS, enabled_feeds
from bot_plugins.signals.schemas import (
    FeedOut,
    FeedsOut,
    RisingItem,
    TrendDay,
    TrendPoint,
    TrendSource,
    TrendSummaryOut,
)
from core import caller_identity, caller_policy, executors
from core.messages import heat, runner, store
from core.messages.models import Lane, Message
from core.messages.recent import TREND_ROWS
from schemas.inbox import ItemHeat

router = APIRouter(prefix="/api/inbox", tags=["inbox"])


def _no_job(request: Request) -> None:
    """A feed write creates or changes a scheduled job: a job may not (403)."""
    caller_policy.refuse_job(caller_identity.of_request(request), "create or change a feed's job")


#: how many earlier days' picks the External Signals page shows under today's
EARLIER_DAYS = 2
#: how far back its lists of repositories and models go
RISING_DAYS = 7


def _trend_point(stored: dict, less: set[str]) -> TrendPoint:
    """A stored pick. One written before a pick could cite several items names its one item
    itself, and has that as its only source."""
    p = TrendPoint(**stored)
    if not p.sources and (p.item_id or p.url):
        p.sources = [TrendSource(title=p.title, source_label=p.source_label, item_id=p.item_id, url=p.url)]
    for s in p.sources:
        s.less = s.item_id in less
    marked = [s.less for s in p.sources if s.item_id]
    p.less = bool(marked) and all(marked)
    return p


async def _rising() -> tuple[list[RisingItem], list[RisingItem]]:
    """The repositories and the models of the last ``RISING_DAYS`` days, without a model."""
    from database import db
    rows = await db.inbox_items_since(Lane.TREND.value, store.ts(store.now() - timedelta(days=RISING_DAYS)),
                                      TREND_ROWS, kinds=(*rising.REPOSITORY_KINDS, *rising.MODEL_KINDS))
    items = [store.item_message(r) for r in rows]

    def out(m: Message) -> RisingItem:
        hot = heat.heat_of(m)
        return RisingItem(title=" ".join(m.title.split()) or m.url, description=" ".join(m.text.split())[:300],
                          url=m.url, heat=ItemHeat(value=hot.value, unit=hot.unit) if hot else None)
    return [out(m) for m in rising.repositories(items)], [out(m) for m in rising.models(items)]


@router.get("/trends/summary", response_model=TrendSummaryOut)
async def trend_summary() -> TrendSummaryOut:
    from database import db
    latest = await db.inbox_latest_trend_summary()
    feeds = await executors.run_nav(enabled_feeds)
    less = {r["id"] for r in await db.inbox_less_like(
        store.ts(store.now() - timedelta(days=EARLIER_DAYS + 7)), 1_000)}
    days = [(d["day"], [_trend_point(p, less) for p in json.loads(d["points"])])
            for d in await db.inbox_trend_summaries(1 + EARLIER_DAYS)]
    repositories, models = await _rising()
    read_from = await db.inbox_count_since(Lane.TREND.value, store.ts(store.now() - timedelta(hours=24)), SIGNALS)
    return TrendSummaryOut(generated_at=latest["generated_at"] if latest else None,
                           points=days[0][1] if days else [], day=days[0][0] if days else "",
                           feeds=len(feeds), read_from=read_from,
                           earlier=[TrendDay(day=day, points=points) for day, points in days[1:]],
                           repositories=repositories, models=models)


# ── feed configuration (config.yaml ``feeds:``, read by bot_plugins.signals.feeds.config) ──

def _config_path():
    from jobs.paths import CONFIG_FILE
    return CONFIG_FILE


@router.get("/feeds", response_model=FeedsOut)
async def list_feeds() -> FeedsOut:
    """Configured feeds (a view of config.yaml ``feeds:``)."""
    from bot_plugins.signals.feeds.config import parse_sources
    sources = await executors.run_nav(parse_sources, _config_path())
    return FeedsOut(sources=[FeedOut(**s) for s in sources])


class NewFeed(BaseModel):
    id: str
    name: str
    type: str
    config: dict = {}


class FeedPatch(BaseModel):
    enabled: bool


class MemberBody(BaseModel):
    """One editable member of a feed (a URL / keyword / repo / login), in the body (member
    values contain slashes)."""
    value: str


class _InvalidMember(Exception):
    """A member value that fails its kind's format rule."""


def _valid_type(t: str) -> bool:
    from jobs.models import FeedType
    try:
        FeedType(t)
        return True
    except ValueError:
        return False


def _member_key_for_type(feed_type: str) -> str | None:
    """The config key holding this feed type's editable string members, or None."""
    from bot_plugins.signals.feeds.config import member_key
    return member_key(feed_type)


def _validate_member(key: str, value: str) -> None:
    """Per-kind validation (raise _InvalidMember -> 422): urls https-only and not a
    private/link-local/metadata IP literal; repos ``owner/repo``; logins a valid GitHub
    login; keywords free text."""
    if key == "urls":
        from urllib.parse import urlparse
        p = urlparse(value)
        if p.scheme != "https" or not p.netloc:
            raise _InvalidMember("must be an https:// URL")
        from core.http_client import is_blocked_ip_literal
        if is_blocked_ip_literal(p.hostname):
            raise _InvalidMember("must not be a private/link-local/metadata IP")
    elif key == "repos":
        parts = value.split("/")
        if len(parts) != 2 or not parts[0] or not parts[1] or any(c.isspace() for c in value):
            raise _InvalidMember("must be 'owner/repo'")
    elif key == "logins":
        import re as _re
        if not _re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}", value):
            raise _InvalidMember("must be a valid GitHub login (alphanumeric + hyphens, ≤39 chars)")


@router.post("/feeds")
async def add_feed(feed: NewFeed, request: Request) -> dict:
    """Add a feed (managed_by:user). 422 on an empty id, an unknown type, or an
    invalid url in config.urls; 409 on a duplicate id. A feed sent without its members starts
    with its type's own (``jobs.models.DEFAULT_MEMBERS``)."""
    _no_job(request)
    if not feed.id.strip():
        raise HTTPException(status_code=422, detail="Feed id cannot be empty")
    if not _valid_type(feed.type):
        raise HTTPException(status_code=422, detail=f"Invalid feed type '{feed.type}'")
    urls = feed.config.get("urls") if isinstance(feed.config, dict) else None
    if isinstance(urls, list):
        for u in urls:
            if not isinstance(u, str) or not u.strip():
                continue
            try:
                _validate_member("urls", u.strip())
            except _InvalidMember as e:
                raise HTTPException(status_code=422, detail=f"Invalid url '{u}': {e}")

    from jobs.config_io import mutate_config
    from jobs.models import DEFAULT_MEMBERS, FeedType

    feed_config, members = feed.config, DEFAULT_MEMBERS.get(FeedType(feed.type))
    if members and (key := _member_key_for_type(feed.type)) not in feed_config:
        feed_config = {**feed_config, key: list(members)}

    class _Dup(Exception):
        pass

    def _mutator(config: dict) -> None:
        feeds = config.setdefault("feeds", [])
        if any(isinstance(f, dict) and f.get("id") == feed.id for f in feeds):
            raise _Dup()
        feeds.append({
            "id": feed.id, "name": feed.name, "type": feed.type,
            "config": feed_config, "enabled": True, "managed_by": "user",
        })

    try:
        await executors.run_nav(mutate_config, _mutator)
    except _Dup:
        raise HTTPException(status_code=409, detail=f"Feed id '{feed.id}' already exists")
    runner.wake()
    return {"ok": True, "id": feed.id}


@router.put("/feeds/{feed_id}")
async def update_feed(feed_id: str, patch: FeedPatch, request: Request) -> dict:
    """Toggle enabled. 404 if absent; the edit stamps managed_by:user."""
    _no_job(request)

    from jobs.config_io import mutate_config

    class _NotFound(Exception):
        pass

    def _mutator(config: dict) -> None:
        for f in config.get("feeds", []):
            if isinstance(f, dict) and f.get("id") == feed_id:
                f["enabled"] = patch.enabled
                f["managed_by"] = "user"
                return
        raise _NotFound()

    try:
        await executors.run_nav(mutate_config, _mutator)
    except _NotFound:
        raise HTTPException(status_code=404, detail=f"Feed '{feed_id}' not found")
    runner.wake()
    return {"ok": True, "id": feed_id}


@router.delete("/feeds/{feed_id}")
async def delete_feed(feed_id: str, request: Request) -> dict:
    """Remove a feed. Idempotent: a missing id is a 200 with removed=false."""
    _no_job(request)
    from jobs.config_io import mutate_config

    def _mutator(config: dict) -> bool:
        feeds = config.get("feeds", [])
        kept = [f for f in feeds if not (isinstance(f, dict) and f.get("id") == feed_id)]
        removed = len(kept) != len(feeds)
        config["feeds"] = kept
        return removed

    removed = await executors.run_nav(mutate_config, _mutator)
    runner.wake()
    return {"ok": True, "id": feed_id, "removed": bool(removed)}


@router.post("/feeds/{feed_id}/members")
async def add_member(feed_id: str, body: MemberBody, request: Request) -> dict:
    """Add a string member to a feed. 422 empty / no editable members / invalid for its
    kind, 409 duplicate, 404 missing feed; stamps managed_by:user."""
    _no_job(request)
    value = body.value.strip()
    if not value:
        raise HTTPException(status_code=422, detail="Member value cannot be empty")

    from jobs.config_io import mutate_config

    class _NotFound(Exception):
        pass

    class _NoMemberType(Exception):
        pass

    class _Dup(Exception):
        pass

    def _mutator(config: dict) -> None:
        for f in config.get("feeds", []):
            if isinstance(f, dict) and f.get("id") == feed_id:
                key = _member_key_for_type(f.get("type", ""))
                if key is None:
                    raise _NoMemberType()
                _validate_member(key, value)
                cfg = f.get("config")
                if not isinstance(cfg, dict):
                    cfg = {}
                    f["config"] = cfg
                members = cfg.get(key)
                if not isinstance(members, list):
                    members = []
                    cfg[key] = members
                if value in members:
                    raise _Dup()
                members.append(value)
                f["managed_by"] = "user"
                return
        raise _NotFound()

    try:
        await executors.run_nav(mutate_config, _mutator)
    except _NotFound:
        raise HTTPException(status_code=404, detail=f"Feed '{feed_id}' not found")
    except _NoMemberType:
        raise HTTPException(status_code=422, detail=f"Feed '{feed_id}' has no editable members")
    except _InvalidMember as e:
        raise HTTPException(status_code=422, detail=f"Invalid member for '{feed_id}': {e}")
    except _Dup:
        raise HTTPException(status_code=409, detail=f"Member already exists in '{feed_id}'")
    runner.wake()
    return {"ok": True, "id": feed_id, "value": value}


@router.delete("/feeds/{feed_id}/members")
async def delete_member(feed_id: str, body: MemberBody, request: Request) -> dict:
    """Remove a string member. Idempotent: an absent member is a 200 with removed=false."""
    _no_job(request)
    value = body.value.strip()

    from jobs.config_io import mutate_config

    def _mutator(config: dict) -> bool:
        for f in config.get("feeds", []):
            if isinstance(f, dict) and f.get("id") == feed_id:
                key = _member_key_for_type(f.get("type", ""))
                if key is None:
                    return False
                cfg = f.get("config")
                if not isinstance(cfg, dict):
                    return False
                members = cfg.get(key)
                if not isinstance(members, list) or value not in members:
                    return False
                cfg[key] = [m for m in members if m != value]
                f["managed_by"] = "user"
                return True
        return False

    removed = await executors.run_nav(mutate_config, _mutator)
    runner.wake()
    return {"ok": True, "id": feed_id, "value": value, "removed": bool(removed)}
