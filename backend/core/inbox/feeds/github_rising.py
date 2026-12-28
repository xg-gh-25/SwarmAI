"""GitHub Rising: repositories created recently and gaining stars fastest.

The Trending page (``github_trending.py``) lists what gained most stars today among all
repositories and shows few new ones. This fetcher asks GitHub's public search API for the
repositories created in the last ``created_within_days`` days and ranks them by stars per day
since creation.

No token is sent; without one the search API allows ``SEARCHES_PER_MINUTE`` requests a minute.
A search returns at most 100 repositories, those with the most stars in total, which hides a
day-old repository behind older ones. So a query with more matches than that is asked again
for the last ``YOUNG_DAYS`` days only, while the minute's requests last.

A rate limit ends the fetch with what was found: a pull holds the Inbox's one pull lock, so
waiting here would hold up mail and Slack. With more queries than a minute allows, each pull
asks a random choice of them, so every word gets its turn.

Stars can be bought. A repository people really use is also forked: on a measured month every
real project among the fastest had at least 2 forks per 100 stars, while link farms and malware
with thousands of stars had 0 to 8 forks in all. One under ``MIN_FORKS_PER_STAR`` is left out.

Config: ``queries`` (words, the feed's editable members; ``jobs.models.DEFAULT_MEMBERS`` when
the key is absent), ``created_within_days`` (30), ``min_stars`` (300), ``top_n`` (25).

Key public symbols: ``fetch_github_rising``.
"""
from __future__ import annotations

import logging
import random
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from core.http_client import safe_client
from jobs.models import DEFAULT_MEMBERS, Feed, FeedType, RawSignal

logger = logging.getLogger(__name__)

SEARCH_API = "https://api.github.com/search/repositories"
HEADERS = {
    "User-Agent": "SwarmAI/1.x (+https://github.com/xg-gh-25/SwarmAI)",
    "Accept": "application/vnd.github+json",
}
PER_PAGE = 100               # the API's maximum
SEARCHES_PER_MINUTE = 10     # the API's limit without a token
YOUNG_DAYS = 3
MIN_FORKS_PER_STAR = 0.01

_RE_SLUG = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")


class _RateLimited(Exception):
    """GitHub refuses more searches for now."""


class _Search:
    """The searches of one fetch, counted."""

    def __init__(self, client: Any, min_stars: int) -> None:
        self._client = client
        self._min_stars = min_stars
        self.sent = 0

    def run(self, query: str, created_from: datetime) -> dict:
        self.sent += 1
        resp = self._client.get(SEARCH_API, params={
            "q": f"{query} created:>={created_from:%Y-%m-%d} stars:>={self._min_stars}",
            "sort": "stars", "order": "desc", "per_page": PER_PAGE,
        })
        if resp.status_code in (403, 429):
            raise _RateLimited()
        resp.raise_for_status()
        return resp.json()


def fetch_github_rising(feed: Feed, max_age_hours: int = 48) -> list[RawSignal]:
    """The ``top_n`` repositories by stars per day since creation, best first.
    ``max_age_hours`` is not used: ``created_within_days`` is this feed's window."""
    configured = feed.config.get("queries", DEFAULT_MEMBERS[FeedType.GITHUB_RISING])
    queries = list(dict.fromkeys(q.strip() for q in configured or () if isinstance(q, str) and q.strip()))
    within_days = max(1, int(feed.config.get("created_within_days", 30)))
    top_n = max(0, int(feed.config.get("top_n", 25)))
    if not queries:
        logger.warning("GitHub Rising feed '%s' has no queries configured", feed.id)
        return []
    if len(queries) > SEARCHES_PER_MINUTE:
        logger.info("GitHub Rising '%s': %d of %d queries this pull", feed.id, SEARCHES_PER_MINUTE, len(queries))
        queries = random.sample(queries, SEARCHES_PER_MINUTE)

    now = datetime.now(timezone.utc)
    window = now - timedelta(days=within_days)
    young = now - timedelta(days=YOUNG_DAYS)
    found: dict[str, RawSignal] = {}

    with safe_client(timeout=15, headers=HEADERS) as client:
        search = _Search(client, int(feed.config.get("min_stars", 300)))

        def collect(query: str, created_from: datetime) -> int:
            """Add one search's repositories to ``found``; returns how many match in all."""
            data = search.run(query, created_from)
            for repo in data.get("items") or []:
                signal = _signal(feed, repo, now)
                if signal is not None:
                    found.setdefault(signal.url, signal)
            return int(data.get("total_count") or 0)

        cut: list[str] = []      # queries with more matches than one search returns
        try:
            for query in queries:
                try:
                    if collect(query, window) > PER_PAGE and within_days > YOUNG_DAYS:
                        cut.append(query)
                except _RateLimited:
                    raise
                except Exception as e:  # noqa: BLE001 — one query never stops the others
                    logger.warning("GitHub Rising: query '%s' failed: %s", query, e)
            for query in cut:
                if search.sent >= SEARCHES_PER_MINUTE:
                    break
                try:
                    collect(query, young)
                except _RateLimited:
                    raise
                except Exception as e:  # noqa: BLE001
                    logger.warning("GitHub Rising: newest of '%s' failed: %s", query, e)
        except _RateLimited:
            logger.warning("GitHub Rising: rate limited, keeping the %d repositories found so far", len(found))

    signals = sorted(found.values(), key=lambda s: s.heat or 0.0, reverse=True)[:top_n]
    logger.info("GitHub Rising '%s': %d of %d repositories kept", feed.id, len(signals), len(found))
    return signals


def _signal(feed: Feed, repo: Any, now: datetime) -> Optional[RawSignal]:
    """One repository of the answer, or None when it is not usable or its stars look bought."""
    try:
        slug = str(repo["full_name"])
        stars, forks = int(repo["stargazers_count"]), int(repo["forks_count"])
        created = datetime.fromisoformat(str(repo["created_at"]).replace("Z", "+00:00"))
        age_days = (now - created).total_seconds() / 86400
    except (KeyError, TypeError, ValueError):
        return None
    if not _RE_SLUG.fullmatch(slug) or forks < stars * MIN_FORKS_PER_STAR:
        return None
    # a repository a few hours old counts as one day: its stars so far, never a projection
    per_day = round(stars / max(age_days, 1.0), 1)
    days = max(1, int(age_days))
    facts = [f"{stars:,} stars", f"{per_day:,.0f} stars a day", f"{days} day{'s' if days > 1 else ''} old"]
    if language := str(repo.get("language") or ""):
        facts.append(language)
    description = " ".join(str(repo.get("description") or "").split())
    return RawSignal(
        feed_id=feed.id,
        title=slug,
        url=f"https://github.com/{slug}",      # the same address as the Trending feed's: one item
        summary="\n".join(filter(None, (description, " · ".join(facts)))),
        published=now,                         # rising now; its age is in the summary
        source="GitHub",
        tags=feed.tags + ([language.lower()] if language else []),
        heat=per_day,
        heat_unit="stars_per_day",
    )
