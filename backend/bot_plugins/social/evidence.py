"""What the posts of a topic are written from: the topics proposed and the core of one
(docs/design/2026-12-31-social-bot.md, "The day").

A core is made by one sealed session that reads the topic's documents. Its blocks are checked by
code before they are stored: a block names a source the session was given, its numbers stand there,
a quote stands there word for word; one that does not is left out. Whether a block is the person's
own is computed by the store from its kind and its source, so the session says ``whose`` it is, and
what is not the person's never keeps a kind that counts as first-hand.

Every answer of the person ends up in a block: an answer the session made nothing of stands as it is.

Public: ``Material``, ``propose``, ``make_core``, ``has_own``, ``unread``, ``shown``,
``from_strangers``, ``comments_of``.
"""
from __future__ import annotations

import functools
import json
import logging
import re
import shutil
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from bot_plugins.social import checks, sources, steps
from bot_plugins.social.steps import End, one_line
from bot_plugins.social.notes import Refused
from bot_plugins.social.store import (BLOCK_CHARS, BLOCK_KINDS, HOLDS_CHARS, MAX_BLOCKS, MAX_QUESTIONS, OWN_KINDS,
                                      QUESTION_CHARS, unread)

logger = logging.getLogger(__name__)

MAX_NEW = 12            # blocks of one session
MAX_PROPOSED = 8
ANSWER = "answer:"


@dataclass
class Material:
    """What a run read of the person's folders and the feeds, once. *store*: any channel's, for the
    folders are shared."""
    store: Any
    settings: dict          # the shared ones
    docs: "list[sources.Document]"
    feed: "list[dict]"

    @classmethod
    async def read(cls, store: Any, settings: dict) -> "Material":
        docs = await steps.folders("material", sources.documents, store)
        return cls(store, settings, docs, await sources.signals(store, settings))


def has_own(topic: dict) -> bool:
    return any(b.get("own") for b in (topic["core"] or {}).get("blocks", ()))


def comments_of(social: Any, topic: dict, channel_ids: "list[str]") -> "list[dict]":
    """The readers' comments a topic was made of, in whichever channel they stand."""
    wanted = set(topic.get("comment_ids") or ())
    return [{"text": c["text"]} for i in (channel_ids if wanted else ()) for c in social.notes(i).comments() if c["id"] in wanted]


def from_strangers(comments: "list[dict]", feed: "list[dict]" = ()) -> dict:
    """Texts of strangers as a brief holds them: between the markers of one fence."""
    from core.messages.prompts import ExternalFence
    fence = ExternalFence.for_texts([v for row in (*feed, *comments) for v in row.values()])

    def fenced(rows: "list[dict]") -> list:
        return [fence.open, *rows, fence.close] if rows else []
    return {"from_others": fence.preamble(), "signals": fenced(list(feed)), "reader_comments": fenced(comments)}


def shown(block: dict) -> dict:
    """A block as the later sessions read it; ``by`` marks what a stranger said."""
    return {**{k: block.get(k) for k in ("id", "kind", "text", "holds_when", "own")},
            **({"by": "others"} if block["from"].startswith(sources.SIGNAL) else {})}


def write_brief(work: Path, brief: dict) -> None:
    (work / "brief.json").write_text(json.dumps(brief, ensure_ascii=False, indent=1), encoding="utf-8")


def _folder(work: Path, store: Any, docs: "list[sources.Document]") -> "list[dict]":
    """A new folder for one session with copies of *docs*."""
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir()        # in the run's folder: a thread that outlives its run finds that gone, and ends
    return sources.copy(store, docs, work / "sources")


# ── new topics ───────────────────────────────────────────────────────────────

async def propose(social: Any, work: Path, material: Material, notes: "list[dict]") -> None:
    """A session proposes topics from the documents used least; the store keeps the new ones.
    *notes*: every channel's."""
    settings, topics = material.settings, await steps.io(social.topics)
    used = Counter([r for t in topics for r in (*t["sources"], *(b["from"] for b in (t["core"] or {}).get("blocks", ())))])
    readers = [r for i in await steps.io(social.on) if (r := (await steps.io(social.notes(i).settings))["reader"])]

    def fill() -> "list[dict]":
        given = _folder(work, material.store, sources.for_proposals(material.docs, settings["lines"], used))
        if not given:
            raise End("nothing", "no_material")
        write_brief(work, {
            "language": settings["language"], "lines": settings["lines"], "readers": [r.splitlines() for r in readers],
            "banned": settings["banned"], "documents": given,
            "taken": [{"title": t["title"], "claim": t["claim"]} for t in topics] + [{"title": n["title"]} for n in notes],
            **from_strangers([], material.feed)})
        return given
    given = await steps.folders("material", fill)
    answer = await steps.ask(work, await steps.io(steps.rules, "topics"), workspace=material.store.workspace,
                             step="material", answer="topics-json", title="social: topics")
    if not isinstance(answer, list):
        raise End("failed", "bad_answer", step="material")
    refs = {d["ref"] for d in given}
    rows = []
    for row in answer:      # the store leaves out what cannot be a topic, and a claim made before
        if not isinstance(row, dict) or not isinstance(row.get("line"), str) or not isinstance(row.get("sources"), list):
            continue
        named = [r for r in row["sources"] if isinstance(r, str) and r in refs]
        if named and (claim := one_line(row.get("claim"))):
            rows.append({"line": row["line"], "title": one_line(row.get("title")), "claim": claim, "sources": named,
                         "from": "sources"})
    try:
        await steps.io(social.add_topics, rows[:MAX_PROPOSED])
    except Refused:
        logger.warning("social: %d proposed topics have no room beside the open ones", len(rows))


# ── the core ─────────────────────────────────────────────────────────────────

def _flat(text: str) -> str:
    """*text* without what a quotation may lose: marks of Markdown, quotation marks, spaces, case."""
    return re.sub(r"[\s*_`>\"'“”‘’「」『』]+", "", text).casefold()


def _blocks(answer: dict, texts: "dict[str, str]") -> "list[dict]":
    """The blocks of a session's answer that hold against *texts*, by their source."""
    kept = []
    for row in answer["blocks"]:
        row = row if isinstance(row, dict) else {}
        kind, ref, text, when = row.get("kind"), row.get("from"), one_line(row.get("text")), one_line(row.get("holds_when"))
        if kind not in BLOCK_KINDS or not text or not isinstance(ref, str) or ref not in texts:
            why = "names no kind or source that was given"
        elif len(text) > BLOCK_CHARS or len(when) > HOLDS_CHARS:
            why = "is too long to be one"
        elif missing := checks.unsourced(f"{text}\n{when}", [texts[ref]]):
            why = f"has numbers its source does not: {', '.join(missing)}"
        elif kind == "quote" and _flat(text) not in _flat(texts[ref]):
            why = "is no quotation of its source"
        else:
            if kind in OWN_KINDS and row.get("whose") != "person":
                kind = "fact"
            kept.append({"kind": kind, "text": text, "holds_when": when, "from": ref})
            continue
        logger.warning("social: a block of evidence was left out: it %s", why)
    return kept[:MAX_NEW]


async def make_core(social: Any, work: Path, topic: dict, material: Optional[Material], comments: "list[dict]") -> dict:
    """The topic with its core, and its questions when nothing in it is the person's own. Blocks
    that stand stay as they are, the person's among them. Raises ``End`` (``sources_dont_carry``)
    when the documents say the opposite of the claim."""
    store, language = material.store, material.settings["language"]
    line = next(x for x in material.settings["lines"] if x["id"] == topic["line"])
    core = topic["core"] or {}
    answers = [{"id": f"{ANSWER}{q['id']}", "question": q["text"], "answer": q["answer"]} for q in unread(topic)]
    again = {a["id"] for a in answers}      # what stands from one that was changed is taken from its new words
    before = [b for b in core.get("blocks") or [] if b["from"] in again]
    standing = [b for b in core.get("blocks") or [] if b["from"] not in again]

    def fill() -> "dict[str, str]":
        given = _folder(work, store, sources.for_topic(store, material.docs, topic, line))
        write_brief(work, {
            "language": language, "line": line,
            "topic": {**{k: topic[k] for k in ("title", "claim")}, "sources": [d["ref"] for d in given if d["ref"] in topic["sources"]]},
            "documents": given, "answers": answers, "blocks": [{k: b.get(k) for k in ("kind", "text", "from")} for b in standing],
            **from_strangers(comments, material.feed)})
        return {**{d["ref"]: (work / d["file"]).read_text(encoding="utf-8") for d in given},
                **{s["ref"]: "\n".join((s["title"], s["text"], s["heat"])) for s in material.feed},
                **{a["id"]: a["answer"] for a in answers}}
    texts = await steps.folders("core", fill)
    if not texts:
        raise End("nothing", "no_material")
    answer = await steps.ask(work, await steps.io(steps.rules, "core"), workspace=store.workspace,
                             step="core", answer="core-json", title=f"social: {topic['title']}")
    if isinstance(answer, dict) and isinstance(answer.get("none"), str):
        raise End("nothing", "sources_dont_carry", why=one_line(answer["none"]))
    if not isinstance(answer, dict) or not all(isinstance(answer.get(k), list) for k in ("blocks", "questions")):
        raise End("failed", "bad_answer", step="core")
    new = _blocks(answer, texts)
    told = {b["from"] for b in new}
    new += [b for b in before if b["from"] not in told]
    told |= {b["from"] for b in before}
    new += [{"kind": "fact", "text": a["answer"], "holds_when": "", "from": a["id"]} for a in answers if a["id"] not in told]
    if new:
        blocks = [*standing, *new][:MAX_BLOCKS]
        stand = {b["from"] for b in blocks}     # one there was no room for is read again when there is
        try:
            await steps.io(functools.partial(social.set_core, topic["id"], blocks, version=core.get("version", 0),
                                             read={a["id"].removeprefix(ANSWER): a["answer"] for a in answers if a["id"] in stand}))
        except Refused:         # the person changed it meanwhile: theirs stands
            logger.warning("social: the evidence of topic %s changed while it was collected", topic["id"])
    topic = await steps.io(social.topic, topic["id"])
    # an answer that came meanwhile is read by the next run, before more is asked
    if not has_own(topic) and not topic["waits"] and not unread(topic):
        asked = [{"text": text[:QUESTION_CHARS], "why": one_line(q.get("why"))[:QUESTION_CHARS]} for q in answer["questions"]
                 if isinstance(q, dict) and (text := one_line(q.get("text")))]
        if not asked:
            raise End("failed", "bad_answer", step="core")
        await steps.io(social.ask, topic["id"], asked[:MAX_QUESTIONS])
        topic = await steps.io(social.topic, topic["id"])
    return topic
