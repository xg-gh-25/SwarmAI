"""How hot a feed item is where it was found, and what is chosen by it: the items the daily
pick reads, and the two lists of the External Signals page.

A feed that knows it puts ``extra["heat"] = {"value": <number>, "unit": <unit>}`` on an item's
``Message``. Two values compare only inside one unit (812 points and 340 stars a day do not),
so nothing here ever orders two units against each other: they take turns, rank by rank. An
item without a heat (an older one, a feed that has none) comes after those with one, newest
first; with no heat anywhere that is simply newest first.

Design: docs/design/2026-12-27-bots-redesign.md.

Key public symbols: ``Heat``, ``heat_of``, ``hottest_first``, ``fair_share``,
``repositories``, ``models``, ``REPOSITORY_KINDS``, ``MODEL_KINDS``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import zip_longest
from typing import Callable, Hashable, Iterable, Optional
from urllib.parse import urlparse

from core.inbox.models import Message

#: every unit a feed may give, as words after the number
UNITS = {
    "points": "points",
    "stars_per_day": "stars a day",
    "stars_today": "stars today",
    "trending": "trending score",
    "upvotes": "upvotes",
}

REPOSITORY_KINDS = ("feed:github-rising", "feed:github-trending")
MODEL_KINDS = ("feed:hugging-face",)
LIST_ROWS = 8

#: what a Hugging Face address starts with when it is not a model's (`<owner>/<name>`)
_NOT_A_MODEL = frozenset({"papers", "datasets", "spaces", "blog", "collections", "posts", "learn", "docs"})


@dataclass(frozen=True)
class Heat:
    value: float
    unit: str

    def words(self) -> str:
        """``812 points``, ``340 stars a day``."""
        return f"{self.value:,.{0 if self.value >= 10 else 1}f}".removesuffix(".0") + f" {UNITS[self.unit]}"


def heat_of(m: Message) -> Optional[Heat]:
    """The item's heat; None when its feed gave none, or nothing that can be read as one."""
    raw = m.extra.get("heat") if isinstance(m.extra, dict) else None
    if not isinstance(raw, dict):
        return None
    value, unit = raw.get("value"), raw.get("unit")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isinstance(unit, str):
        return None
    if unit not in UNITS or not math.isfinite(value) or value <= 0:
        return None
    return Heat(float(value), unit)


def received(m: Message) -> datetime:
    dt = m.received_at
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def hottest_first(items: Iterable[Message]) -> list[Message]:
    """*items* by heat inside each unit, the units taking turns; those without a heat last,
    newest first (which also orders equal heats)."""
    by_unit: dict[str, list[tuple[float, Message]]] = {u: [] for u in UNITS}
    cold: list[Message] = []
    for m in sorted(items, key=received, reverse=True):
        heat = heat_of(m)
        if heat is None:
            cold.append(m)
        else:
            by_unit[heat.unit].append((heat.value, m))
    ranked = [[m for _, m in sorted(rows, key=lambda r: r[0], reverse=True)] for rows in by_unit.values()]
    return [m for rank in zip_longest(*ranked) for m in rank if m is not None] + cold


def _feed(m: Message) -> Hashable:
    """The feed an item came from. Several RSS feeds share one kind and are told apart by
    their own title; any other kind is one feed, whatever its items name as author (a
    language, a platform, a repository)."""
    kind = m.thread.source_kind
    return (kind, m.author_name) if kind == "feed:rss" else kind


def fair_share(items: Iterable[Message], limit: int) -> list[Message]:
    """Up to *limit* of *items*: one of each feed in turn, each feed's hottest first, so a
    feed gets more than another only once the other has no more. Returned feed by feed."""
    feeds: dict[Hashable, list[Message]] = {}
    for m in sorted(items, key=received, reverse=True):
        feeds.setdefault(_feed(m), []).append(m)
    queues = [hottest_first(rows) for rows in feeds.values()]
    taken = [0] * len(queues)
    left = limit
    while left > 0 and any(n < len(q) for n, q in zip(taken, queues)):
        for i, q in enumerate(queues):
            if left > 0 and taken[i] < len(q):
                taken[i] += 1
                left -= 1
    return [m for n, q in zip(taken, queues) for m in q[:n]]


def _path(m: Message) -> list[str]:
    return [p.lower() for p in urlparse(m.url).path.split("/") if p]


def _once(items: Iterable[Message], key: Callable[[Message], Hashable]) -> list[Message]:
    first: dict[Hashable, Message] = {}
    for m in hottest_first(items):
        first.setdefault(key(m), m)
    return list(first.values())[:LIST_ROWS]


def _owner_and_name(m: Message) -> Hashable:
    """``owner/name`` of a repository or model, however its address goes on or is written."""
    path = _path(m)
    return tuple(path[:2]) if len(path) >= 2 else (m.url or m.external_id)


def repositories(items: Iterable[Message]) -> list[Message]:
    """The hottest repositories of the feeds that follow them, each once."""
    return _once((m for m in items if m.thread.source_kind in REPOSITORY_KINDS), _owner_and_name)


def _is_model(m: Message) -> bool:
    path = _path(m)
    return urlparse(m.url).hostname == "huggingface.co" and len(path) >= 1 and path[0] not in _NOT_A_MODEL


def models(items: Iterable[Message]) -> list[Message]:
    """The hottest models of the feeds that follow them, each once."""
    return _once((m for m in items if m.thread.source_kind in MODEL_KINDS and _is_model(m)), _owner_and_name)
