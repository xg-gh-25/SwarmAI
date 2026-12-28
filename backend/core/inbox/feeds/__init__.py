"""Feed fetchers: one ``fetch_x(feed, max_age_hours=...) -> list[RawSignal]`` per feed type.

Design: ``docs/design/2026-11-20-inbox.md`` §2 and §10. The Inbox feed source
(``core/inbox/sources/feeds.py``) turns each fetcher of ``ADAPTER_MAP`` into one source
kind ``feed:<FeedType value>``. Every outbound request goes through the SSRF-guarded
client in ``core/http_client.py``. The feeds themselves stay configured in
``Services/swarm-jobs/config.yaml`` (``feeds:``); ``config.py`` reads that list for the
Inbox's feed settings.

``FeedType.GITHUB_COMMUNITY`` and ``FeedType.GITHUB_PEOPLE`` have no fetcher on purpose:
those feeds are the subscription list of the GitHub community engine, which reads
config.yaml itself.

A feed type can be removed: a saved feed whose type is no longer in ``FeedType`` stays in
config.yaml, is listed in the feed settings, and is skipped at every pull
(``sources/feeds.AllFeedsSource``).

``GROWING_SCORE`` names the types whose items qualify by a score that grows after they were
published (points, stars, upvotes). An item of theirs that was below the bar at one pull can
be above it at the next, so "published before the last pull" does not mean "seen": the feed
source looks at their whole window every time.

Key public symbols: ``ADAPTER_MAP``, ``GROWING_SCORE``.
"""
from __future__ import annotations

from typing import Callable

from jobs.models import Feed, FeedType, RawSignal

from .github_releases import fetch_github_releases
from .github_rising import fetch_github_rising
from .github_trending import fetch_github_trending
from .hacker_news import fetch_hacker_news
from .hugging_face import fetch_hugging_face
from .rss import fetch_rss
from .trending import fetch_trending
from .weibo_trending import fetch_weibo_trending

Fetcher = Callable[..., "list[RawSignal]"]

ADAPTER_MAP: dict[FeedType, Fetcher] = {
    FeedType.RSS: fetch_rss,
    FeedType.GITHUB_RELEASES: fetch_github_releases,
    FeedType.HACKER_NEWS: fetch_hacker_news,
    FeedType.TRENDING: fetch_trending,
    FeedType.GITHUB_TRENDING: fetch_github_trending,
    FeedType.GITHUB_RISING: fetch_github_rising,
    FeedType.HUGGING_FACE: fetch_hugging_face,
    FeedType.WEIBO_TRENDING: fetch_weibo_trending,
}

GROWING_SCORE: frozenset[FeedType] = frozenset({
    FeedType.HACKER_NEWS,
    FeedType.GITHUB_TRENDING,
    FeedType.GITHUB_RISING,
    FeedType.HUGGING_FACE,
})

__all__ = ["ADAPTER_MAP", "GROWING_SCORE", "Feed", "Fetcher"]
