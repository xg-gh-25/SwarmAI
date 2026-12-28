"""Hugging Face: the trending models and, when asked for, the daily papers.

Models come in Hugging Face's own trending order. One that only repackages another (a
quantized copy: a ``base_model:quantized:...`` tag, or GGUF / AWQ / GPTQ in its name) is
left out, because one release is repackaged many times. A model that only offers GGUF files
next to its own weights is kept: the ``gguf`` tag alone says nothing.

Config: ``top_n`` (15, of the models and of the papers each: their scores do not compare),
``papers`` (false), ``min_upvotes`` (20, papers only). No token is sent.

Key public symbols: ``fetch_hugging_face``.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any, Optional

from core.http_client import safe_client
from jobs.models import Feed, RawSignal

logger = logging.getLogger(__name__)

HUB = "https://huggingface.co"
MODELS_API = f"{HUB}/api/models"
PAPERS_API = f"{HUB}/api/daily_papers"
HEADERS = {"User-Agent": "SwarmAI/1.x (+https://github.com/xg-gh-25/SwarmAI)", "Accept": "application/json"}
FETCH_LIMIT = 100            # more than is kept: repackages are about half of the top

_RE_MODEL_ID = re.compile(r"(?:[A-Za-z0-9_.-]+/)?[A-Za-z0-9_.-]+")
_RE_PAPER_ID = re.compile(r"[A-Za-z0-9.]+")
_RE_REPACKAGED_NAME = re.compile(r"(?:^|[-_.])(?:gguf|awq|gptq|exl2)(?:$|[-_.])", re.IGNORECASE)
_REPACKAGED_TAGS = frozenset({"awq", "gptq"})


def fetch_hugging_face(feed: Feed, max_age_hours: int = 48) -> list[RawSignal]:
    """Trending models, then papers, each best first. ``max_age_hours`` is not used: both
    lists are what is hot now."""
    top_n = max(0, int(feed.config.get("top_n", 15)))
    now = datetime.now(timezone.utc)
    signals: list[RawSignal] = []
    with safe_client(timeout=15, headers=HEADERS) as client:
        try:
            resp = client.get(MODELS_API, params={"sort": "trendingScore", "limit": FETCH_LIMIT})
            resp.raise_for_status()
            signals += _top((_model(feed, m, now) for m in resp.json()), top_n)
        except Exception as e:  # noqa: BLE001 — the papers are still read
            logger.warning("Hugging Face: trending models failed: %s", e)
        if feed.config.get("papers"):
            try:
                min_upvotes = int(feed.config.get("min_upvotes", 20))
                resp = client.get(PAPERS_API, params={"limit": FETCH_LIMIT})
                resp.raise_for_status()
                signals += _top((_paper(feed, p, now, min_upvotes) for p in resp.json()), top_n)
            except Exception as e:  # noqa: BLE001 — the models are kept
                logger.warning("Hugging Face: daily papers failed: %s", e)
    logger.info("Hugging Face '%s': %d items", feed.id, len(signals))
    return signals


def _top(signals: Any, n: int) -> list[RawSignal]:
    return sorted((s for s in signals if s is not None), key=lambda s: s.heat or 0.0, reverse=True)[:n]


def _repackaged(model_id: str, tags: list[str]) -> bool:
    return (any(t.startswith("base_model:quantized:") or t.lower() in _REPACKAGED_TAGS for t in tags)
            or _RE_REPACKAGED_NAME.search(model_id.rpartition("/")[2]) is not None)


def _model(feed: Feed, model: Any, now: datetime) -> Optional[RawSignal]:
    """One trending model, or None when it is a repackage or not usable."""
    try:
        model_id = str(model["id"])
        trending = float(model["trendingScore"])
        tags = [str(t) for t in model.get("tags") or ()]
        likes, downloads = int(model.get("likes") or 0), int(model.get("downloads") or 0)
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
    if not _RE_MODEL_ID.fullmatch(model_id) or _repackaged(model_id, tags):
        return None
    task = str(model.get("pipeline_tag") or "")
    facts = [task, f"{likes:,} likes", f"{downloads:,} downloads"]
    if created := str(model.get("createdAt") or "")[:10]:
        facts.append(f"created {created}")
    return RawSignal(
        feed_id=feed.id,
        title=model_id,
        url=f"{HUB}/{model_id}",
        summary="Trending model: " + " · ".join(filter(None, facts)),
        published=now,                 # trending now; its creation day is in the summary
        source="Hugging Face",
        tags=feed.tags + ([task] if task else []),
        heat=trending,
        heat_unit="trending",
    )


def _paper(feed: Feed, entry: Any, now: datetime, min_upvotes: int) -> Optional[RawSignal]:
    """One daily paper, or None when it has too few upvotes or is not usable."""
    try:
        paper = entry["paper"]
        paper_id = str(paper["id"])
        upvotes = int(paper.get("upvotes") or 0)
        title = " ".join(str(paper.get("title") or entry.get("title") or "").split())
        abstract = " ".join(str(paper.get("ai_summary") or paper.get("summary") or "").split())
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
    if upvotes < min_upvotes or not title or not _RE_PAPER_ID.fullmatch(paper_id):
        return None
    return RawSignal(
        feed_id=feed.id,
        title=title,
        url=f"{HUB}/papers/{paper_id}",
        summary="\n".join(filter(None, (f"Paper: {upvotes:,} upvotes", abstract))),
        published=now,
        source="Hugging Face Papers",
        tags=feed.tags,
        heat=float(upvotes),
        heat_unit="upvotes",
    )
