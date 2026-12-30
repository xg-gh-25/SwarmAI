"""The day's picks of the feeds: one model call over the last 24 h of trend items whose only
tool is the answer tool.

Design: docs/design/2026-11-20-inbox.md §6.5. ``messages.py`` calls ``summarize`` once a day, at
the first round after 7:00 in the person's local time, with the feeds' items.

The model reads up to ``MAX_ITEMS`` items, each feed's hottest in fair shares
(``core.messages.heat``), and names what is moving: a point cites the 1 to 5 items that show it.

The call is ``jobs.bedrock.structured`` (its one answer tool, only parsed). Each point names
its items by the short ids of this call (``i1``, ``i2``, …) through the schema's ``enum``, so a point always references
items that were passed in; the title shown comes from the first of them when the model gives
none. Item text sits in the user turn inside a nonce fence
(``core.messages.prompts.ExternalFence``).

Key public symbols: ``TrendPointData``, ``TrendSourceData``, ``summarize``, ``SummaryRejected``.
"""
from __future__ import annotations

import functools
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Sequence
from urllib.parse import urlparse

from core import executors
from core.messages.heat import fair_share, heat_of, received
from core.messages.models import Message
from core.messages.prompts import ExternalFence, clip, with_profile
from jobs import bedrock

SYSTEM = """You read one day's feed and watched-repository items for one person and name the 3 to 5
things that are moving today and most worth their time.

A pick is a trend, not a headline. Look first for the same movement in several places: when
items from different feeds or authors show it (several projects answering the same need, a
release and the discussion of it), make one pick that names the movement and cites those
items. A single item is a pick only when it matters by itself. Never join items that merely
share a word or a broad subject.

For each pick give:
- items: the ids of the 1 to 5 items that show it, the strongest first.
- title: a short headline in the person's language that names what is moving.
- why: one sentence, in the person's language, on why it matters to this person (their work,
  their projects), not a summary of the items.

Some items show their heat where they were found (points, stars a day). It compares items of
the same unit only, and it says what is loud, not what matters to this person.

The person's language is the app language their profile below names ("App language: ..."); when
it names none, the language the profile is written in; without a profile, English. Cite each item in at most one pick. Answer only through the answer tool."""

FEATURE = "inbox.trends"        # the usage ledger's name for these calls
WINDOW = timedelta(hours=24)
MAX_POINTS = 5
MIN_POINTS = 3
MAX_SOURCES = 5                 # the items one point may cite
MAX_ITEMS = 200                 # the items shown to the model (heat.fair_share); the rest are counted
ITEM_TEXT_LIMIT = 500
MAX_TOKENS = 6000               # up to 25 cited ids, and an id is a whole web address


@dataclass(frozen=True)
class TrendSourceData:
    """One item a point cites."""
    external_id: str
    title: str
    source_label: str


@dataclass(frozen=True)
class TrendPointData:
    title: str
    why: str
    sources: tuple[TrendSourceData, ...]    # 1 to MAX_SOURCES, the strongest first


class SummaryRejected(Exception):
    """The model answer was unusable or gave fewer distinct points than asked for."""


async def summarize(items: list[Message], user_profile: str, *,
                    less: Sequence[str] = ()) -> list[TrendPointData]:
    """Name the 3-5 things moving today that are worth the person's time, each with one
    sentence of why and the items that show it.

    Only items received in the last 24 hours count; with none, the result is ``[]`` and no
    model call is made. An item counts for the first point that cites it; a point left with
    no item, or with an empty why, is left out. *less*: earlier items the person asked for
    less of, shown to the model as such. An answer that is cut, filtered or off-schema, that
    names an item that was not given, or that keeps fewer than three points while enough
    items are cited by none, raises ``SummaryRejected``; a Bedrock error propagates
    unchanged."""
    since = datetime.now(timezone.utc) - WINDOW
    by_id: dict[str, Message] = {}
    for m in sorted(items, key=received, reverse=True):
        if received(m) >= since and m.external_id not in by_id:
            by_id[m.external_id] = m
    if not by_id:
        return []
    shown = fair_share(by_id.values(), MAX_ITEMS)
    # Short ids of this one call: an item's own id is often a long web address, and a model
    # that copies one back changes it ("&amp;" to "&"), which refused the whole answer.
    given = {f"i{n}": m for n, m in enumerate(shown, 1)}
    call = functools.partial(_ask, _prompt(given, len(by_id) - len(shown), less), schema=_schema(list(given)),
                             system=with_profile(SYSTEM, user_profile))
    try:
        answer = await executors.run_in("llm", call)  # off the event loop and its default pool
    except bedrock.StructuredOutputError as exc:
        raise SummaryRejected(f"the model answer is not usable ({exc.kind})") from exc
    points: list[TrendPointData] = []
    used: set[str] = set()
    for p in answer.get("points") or []:
        cited: list[Message] = []
        for i in dict.fromkeys(p["items"]):
            if i not in given:  # the enum already refuses it; kept so no point can name a non-item
                raise SummaryRejected(f"a point names an item that was not given: {i!r}")
            if given[i].external_id not in used:
                cited.append(given[i])
        cited = cited[:MAX_SOURCES]
        why = " ".join(str(p.get("why") or "").split())
        if not cited or not why:
            continue          # a repeat, or a point without its one sentence of why
        used.update(m.external_id for m in cited)
        points.append(TrendPointData(
            title=" ".join(str(p.get("title") or "").split()) or " ".join(cited[0].title.split()),
            why=why,
            sources=tuple(TrendSourceData(m.external_id, " ".join(m.title.split()), _source_label(m))
                          for m in cited),
        ))
        if len(points) == MAX_POINTS:
            break
    # a quiet day whose items are all one movement is one point: only what no point cites
    # could have made another
    needed = min(MIN_POINTS, len(points) + len(shown) - len(used))
    if len(points) < needed:
        raise SummaryRejected(f"{len(points)} distinct points, at least {needed} needed")
    return points


def _ask(prompt: str, *, schema: dict, system: str) -> dict:
    """The one model call (blocking: run it on the 'llm' pool); the answer is parsed only."""
    return bedrock.structured(prompt, schema=schema, model_id=bedrock.get_model_id(),
                              max_tokens=MAX_TOKENS, system=system,
                              description="Record the picked items.", feature=FEATURE)


def _source_label(m: Message) -> str:
    """The label shown next to a point: the source's own label when it set one
    (``extra["source_label"]``), else the feed type of its kind ("feed:rss" -> "rss"),
    else the host of its link."""
    label = m.extra.get("source_label") if isinstance(m.extra, dict) else None
    if isinstance(label, str) and label.strip():
        return label.strip()
    kind = m.thread.source_kind
    if kind.startswith("feed:") and kind[5:]:
        return kind[5:]
    return urlparse(m.url).hostname or kind


def _schema(ids: list[str]) -> dict:
    return {
        "type": "object",
        "properties": {
            "points": {
                "type": "array",
                "description": "3 to 5 picks, most worth the person's time first, each item in at most one.",
                "items": {
                    "type": "object",
                    "properties": {
                        "items": {
                            "type": "array",
                            "description": f"The 1 to {MAX_SOURCES} items that show it, the strongest first.",
                            "items": {"type": "string", "enum": list(ids)},
                        },
                        "title": {"type": "string"},
                        "why": {"type": "string"},
                    },
                    "required": ["items", "title", "why"],
                },
            },
        },
        "required": ["points"],
    }


def _prompt(given: dict[str, Message], hidden: int, less: Sequence[str] = ()) -> str:
    items = list(given.values())
    texts = [t for m in items for t in (m.title, m.text, m.url, _source_label(m), m.author_name)] + list(less)
    fence = ExternalFence.for_texts(texts)
    blocks = []
    for i, m in given.items():
        lines = [f"<item-{fence.nonce}>", f"id: {i}",
                 f"source: {_source_label(m)}", f"received: {m.received_at.isoformat()}"]
        if m.author_name and m.author_name != _source_label(m):
            lines.append(f"from: {clip(' '.join(m.author_name.split()), 200)}")
        if heat := heat_of(m):
            lines.append(f"heat: {heat.words()}")
        if m.title:
            lines.append(f"title: {clip(m.title, 300)}")
        if m.url:
            lines.append(f"url: {m.url}")
        if m.text:
            lines.append(f"text: {clip(m.text, ITEM_TEXT_LIMIT)}")
        lines.append(f"</item-{fence.nonce}>")
        blocks.append("\n".join(lines))
    lo, hi = min(MIN_POINTS, len(items)), min(MAX_POINTS, len(items))
    want = str(lo) if lo == hi else f"{lo} to {hi}"
    parts = [f"Make {want} picks from these {len(items)} items for today (fewer only when together they cite "
             "every item), then answer with the answer tool.",
             fence.preamble()]
    if hidden:
        parts.append(f"({hidden} more items of the same day are not shown; of every feed you see the hottest.)")
    if less:
        parts.append("The person asked for less like these earlier items: pick one of the same kind only when "
                     "it changes their work.\n" + fence.wrap("\n".join(f"- {clip(t, 300)}" for t in less)))
    parts.append("Items, feed by feed, each feed's hottest first:\n" + fence.wrap("\n\n".join(blocks)))
    return "\n\n".join(parts)
