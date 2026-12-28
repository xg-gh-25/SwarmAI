"""
Hacker News Adapter

Fetches AI-filtered top stories from HN via Algolia API.
Free, no API key needed. A story's points grow for hours after it was posted, so the feed
source gives this fetcher its whole window at every pull (``feeds.GROWING_SCORE``).
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from core.http_client import safe_client
from jobs.models import DEFAULT_MEMBERS, Feed, FeedType, RawSignal

logger = logging.getLogger(__name__)

HN_SEARCH_API = "https://hn.algolia.com/api/v1/search"
HN_ITEM_URL = "https://news.ycombinator.com/item?id="
# Stories asked for per keyword. The API orders them by relevance, so asking only for as many
# as are kept would cut before the ranking by points.
HITS_PER_KEYWORD = 200


def fetch_hacker_news(feed: Feed, max_age_hours: int = 48) -> list[RawSignal]:
    """
    Fetch AI-relevant stories from Hacker News via Algolia search API.

    Searches for each keyword, filters by min_score, deduplicates by story ID and keeps the
    max_stories stories with the most points, most first. The whole window shares that
    number at every pull, the stories already taken included: a low one hides new stories.
    """
    keywords: list[str] = feed.config.get("keywords", list(DEFAULT_MEMBERS[FeedType.HACKER_NEWS]))
    min_score: int = feed.config.get("min_score", 100)
    max_stories: int = feed.config.get("max_stories", 30)

    seen_ids: set[int] = set()
    signals: list[RawSignal] = []

    # Calculate time filter: last N hours
    seconds_ago = max_age_hours * 3600
    created_after = int(datetime.now(timezone.utc).timestamp() - seconds_ago)

    with safe_client(timeout=15) as client:
        for keyword in keywords:
            try:
                resp = client.get(HN_SEARCH_API, params={
                    "query": keyword,
                    "tags": "story",
                    "numericFilters": f"points>={min_score},created_at_i>={created_after}",
                    "hitsPerPage": HITS_PER_KEYWORD,
                })
                resp.raise_for_status()
                data = resp.json()

                for hit in data.get("hits", []):
                    story_id = hit.get("objectID")
                    if not story_id or int(story_id) in seen_ids:
                        continue
                    seen_ids.add(int(story_id))

                    title = hit.get("title", "").strip()
                    url = hit.get("url") or f"{HN_ITEM_URL}{story_id}"
                    points = hit.get("points") or 0
                    num_comments = hit.get("num_comments") or 0
                    created_at = hit.get("created_at_i", 0)

                    if not title:
                        continue

                    published = datetime.fromtimestamp(created_at, tz=timezone.utc) if created_at else None

                    signals.append(RawSignal(
                        feed_id=feed.id,
                        title=title,
                        url=url,
                        summary=f"HN: {points} points, {num_comments} comments"
                                + (f", posted {published:%Y-%m-%d %H:%M} UTC" if published else ""),
                        published=published,
                        source="Hacker News",
                        tags=feed.tags,
                        heat=float(points),
                        heat_unit="points",
                    ))

            except Exception as e:
                logger.warning(f"Error fetching HN for keyword '{keyword}': {e}")
                continue

    signals.sort(key=lambda s: s.heat or 0.0, reverse=True)
    signals = signals[:max_stories]

    logger.info(f"HN adapter '{feed.id}': fetched {len(signals)} stories")
    return signals
