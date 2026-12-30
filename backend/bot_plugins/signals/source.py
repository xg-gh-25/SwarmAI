"""Feed sources (``kind="feed:<type>"``): the existing signal fetchers, read only.

Design: ``docs/design/2026-11-20-inbox.md`` §2 and §4. Each fetcher of
``bot_plugins.signals.feeds.ADAPTER_MAP`` (RSS, Hacker News, GitHub releases and
trending, Hugging Face, ...) becomes one class, ``feed:<FeedType value>``, that
``AllFeedsSource`` (the one registered source, kind ``feed``) pulls. The fetchers are called
off the event loop.

The feed's configuration stays in ``config.yaml`` (``feeds:``) and is handed over as
``options["feed"]``. Every item is a ``Message`` whose ``external_id`` is its URL (items
without a URL have no identity and are skipped); the cursor is the newest publication
time, and items not newer than it are dropped.

A type in ``feeds.GROWING_SCORE`` is different: a story posted before the last pull may only
now have the points to qualify. Its whole window (``window_hours`` of the feed's config, 48 by
default) is read at every pull and no item is dropped for its age; the store keeps one row per
item, so a repeat changes nothing but a higher heat. Such an item is received when it is
taken, not when it was posted: the day's trend pick reads the last 24 hours, and an item's
week in the list counts from there.

``extra["heat"]`` is ``{"value": number, "unit": str}`` for an item whose fetcher gives a heat.

Feeds are read-only: ``AllFeedsSource.can_send`` is false, ``reply`` raises ``SendFailed``, ``find_sent``
finds nothing, and ``thread`` has no reply target.

Key public symbols: ``FeedSource``, ``FEED_SOURCE_CLASSES``, ``AllFeedsSource``.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any, ClassVar, Optional

from core.messages.models import Identity, Message, PullResult, SendReceipt, SourceCategory, Thread, ThreadRef
from core.messages.sources.base import SendFailed, SourceConfig, register_source
from core.messages.sources.common import ToolGate, parse_time
from bot_plugins.signals.feeds import ADAPTER_MAP, GROWING_SCORE
from jobs.models import Feed, FeedType

logger = logging.getLogger(__name__)

_DEFAULT_AGE_H = 48
_MAX_AGE_H = 24 * 7


def _window_hours(feed: Feed) -> int:
    """The window a growing-score feed reads at every pull: its ``window_hours``, 1 hour to
    a week."""
    try:
        hours = int(feed.config.get("window_hours", _DEFAULT_AGE_H))
    except (TypeError, ValueError):
        hours = _DEFAULT_AGE_H
    return min(max(hours, 1), _MAX_AGE_H)


def _heat(sig: Any) -> dict[str, Any]:
    """``{"heat": {"value", "unit"}}`` of a fetched item, or nothing when it has none."""
    value, unit = getattr(sig, "heat", None), getattr(sig, "heat_unit", "")
    return {"heat": {"value": value, "unit": unit}} if value is not None and unit else {}


class FeedSource:
    """One feed type's pull. Subclasses (one per ``FeedType`` in ``ADAPTER_MAP``) set the class vars."""

    kind: ClassVar[str] = "feed"
    category: ClassVar[SourceCategory] = SourceCategory.FEED
    feed_type: ClassVar[FeedType]
    READ_TOOLS: ClassVar[frozenset[str]] = frozenset()

    def __init__(self, config: SourceConfig, *, fetcher: Any = None) -> None:
        self.config = config
        self._gate = ToolGate(f"{self.kind}:{config.id}", self.READ_TOOLS)
        self._fetcher = fetcher

    @classmethod
    def tool_name(cls) -> str:
        return f"fetch:{cls.feed_type.value}"

    async def pull(self, cursor: Optional[str]) -> PullResult:
        feed = Feed(**self.config.options["feed"])
        since = parse_time(cursor) if cursor else None
        growing = self.feed_type in GROWING_SCORE
        age_h = _window_hours(feed) if growing else _DEFAULT_AGE_H
        if since is not None and not growing:
            hours = (datetime.now(timezone.utc) - since).total_seconds() / 3600 + 1
            age_h = int(min(max(hours, 1), _MAX_AGE_H))
        self._gate.check(self.tool_name())
        fetch = self._fetcher or ADAPTER_MAP[self.feed_type]
        signals = await asyncio.to_thread(fetch, feed, max_age_hours=age_h)
        now = datetime.now(timezone.utc)
        out: dict[str, Message] = {}
        newest = since
        skipped = 0
        for sig in signals or ():
            url = str(getattr(sig, "url", "") or "")
            if not url:
                skipped += 1
                continue
            published = parse_time(getattr(sig, "published", None))
            if not growing and since is not None and published is not None and published <= since:
                continue
            if published is not None and (newest is None or published > newest):
                newest = published
            out.setdefault(url, Message(
                external_id=url,
                thread=ThreadRef(self.kind, {"url": url}),
                author_id=str(getattr(sig, "source", "") or feed.name),
                author_name=str(getattr(sig, "source", "") or feed.name),
                received_at=now if growing else published or now,
                text=str(getattr(sig, "summary", "") or ""),
                url=url,
                title=str(getattr(sig, "title", "") or ""),
                extra={"source_label": feed.name, **_heat(sig)},
            ))
        if skipped:
            logger.info("feed source %s: %d item(s) without a URL skipped", self.config.id, skipped)
        cursor_out = (newest or since or now).isoformat()
        return PullResult(tuple(sorted(out.values(), key=lambda m: m.received_at)), cursor_out)

def _feed_class(feed_type: FeedType) -> type[FeedSource]:
    name = "FeedSource_" + feed_type.value.replace("-", "_")
    return type(name, (FeedSource,), {
        "kind": f"feed:{feed_type.value}",
        "feed_type": feed_type,
        "READ_TOOLS": frozenset({f"fetch:{feed_type.value}"}),
        "__doc__": f"The {feed_type.value} feed.",
    })


FEED_SOURCE_CLASSES: dict[str, type[FeedSource]] = {}
for _type in ADAPTER_MAP:
    _cls = _feed_class(_type)
    FEED_SOURCE_CLASSES[_cls.kind] = _cls


class AllFeedsSource:
    """The one ``feed`` source the store keeps for every enabled feed of config.yaml
    (or of ``options["feeds"]``): each feed is pulled through its type's source, with
    its own cursor (the cursor of this source is a JSON map ``{feed id: cursor}``). A feed
    whose type has no fetcher (the GitHub community subscriptions) or was removed from
    ``FeedType`` is skipped; a feed that fails is logged and skipped, so one broken feed
    never stops the others."""

    kind: ClassVar[str] = "feed"
    category: ClassVar[SourceCategory] = SourceCategory.FEED
    READ_TOOLS: ClassVar[frozenset[str]] = frozenset(
        tool for cls in FEED_SOURCE_CLASSES.values() for tool in cls.READ_TOOLS)

    def __init__(self, config: SourceConfig, *, fetchers: Optional[dict[FeedType, Any]] = None) -> None:
        self.config = config
        self._fetchers = fetchers or {}

    def _one(self, feed: dict) -> Optional[FeedSource]:
        try:
            cls = FEED_SOURCE_CLASSES.get(f"feed:{FeedType(feed.get('type')).value}")
        except ValueError:
            cls = None
        if cls is None:
            return None
        return cls(SourceConfig(id=f"{self.config.id}:{feed.get('id')}", kind=cls.kind, backend="feed",
                                options={"feed": feed}), fetcher=self._fetchers.get(cls.feed_type))

    async def whoami(self) -> Identity:
        return Identity(ids=frozenset(), display="")

    async def can_send(self) -> bool:
        return False

    async def pull(self, cursor: Optional[str]) -> PullResult:
        feeds = (self.config.options or {}).get("feeds")
        if feeds is None:
            from bot_plugins.signals.messages import enabled_feeds
            feeds = await asyncio.to_thread(enabled_feeds)
        try:
            cursors = json.loads(cursor) if cursor else {}
        except ValueError:
            cursors = {}
        if not isinstance(cursors, dict):
            cursors = {}
        out: list[Message] = []
        for feed in feeds:
            if not isinstance(feed, dict) or not feed.get("id"):
                continue
            src = self._one(feed)
            if src is None:
                continue
            try:
                result = await src.pull(cursors.get(str(feed["id"])))
            except Exception as exc:  # noqa: BLE001 — one feed never stops the others
                logger.warning("feed %s skipped this pull: %s", feed.get("id"), type(exc).__name__)
                continue
            out.extend(result.messages)
            if result.cursor is not None:
                cursors[str(feed["id"])] = result.cursor
        return PullResult(tuple(sorted(out, key=lambda m: m.received_at)), json.dumps(cursors, sort_keys=True))

    async def thread(self, ref: ThreadRef) -> Thread:
        return Thread(ref=ref, messages=(), target=None)

    async def reply(self, ref: ThreadRef, text: str) -> SendReceipt:
        raise SendFailed("feeds are read-only")

    async def find_sent(self, ref: ThreadRef, after: datetime, text: str) -> Optional[SendReceipt]:
        return None

    async def close(self) -> None:
        return None


register_source(AllFeedsSource.kind, AllFeedsSource)
