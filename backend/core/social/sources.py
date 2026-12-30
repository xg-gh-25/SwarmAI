"""What one writing session may read: files of the folders the person listed, copied into the
run's own folder, and the brief that goes with them.

The person's folders lie outside the workspace, where a session cannot read, and hold more than
a note needs: code ranks the files by the words of the line and the topic, and copies the best.
``read`` is the only way in: a ref the store resolves (``Store.resolve``: inside a listed folder,
of its pattern, through no link), not hidden, a text of at most ``FILE_BYTES``. A file is copied whole or not at all,
under a name made here.

Texts of strangers (feed items, readers' comments) stand in the brief inside one nonce fence
(``core.inbox.prompts.ExternalFence``), one entry a line, since a session's Read cuts long lines.

All of it blocks except ``signals``: call it on a worker thread.

Public: ``Document``, ``documents``, ``read``, ``for_topic``, ``for_proposals``, ``copy``,
``signals``, ``brief``.
"""
from __future__ import annotations

import fnmatch
import logging
import math
import os
import re
from collections import Counter
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Iterator, Optional

from core.cjk_index import expand_cjk
from core.social import learning

logger = logging.getLogger(__name__)

FILE_BYTES = 200 * 1024
ALL_BYTES = 3 * 1024 * 1024
MAX_LISTED = 3000               # files read, and entries looked at to find them: the folders share
MAX_SEEN = 50_000               # both equally, so that a huge one takes nothing from the others
RELATED = 8                     # files of the line beside the topic's own
FOR_PROPOSALS = 16
SIGNAL = "signal:"
SIGNAL_DAYS = 3
MAX_SIGNALS = 60
SIGNAL_TEXT = 400

_HEADING = re.compile(r"#{1,6}\s")


@dataclass(frozen=True)
class Document:
    ref: str
    title: str
    title_words: "frozenset[str]"       # of its title and its name
    head_words: "frozenset[str]"        # of its headings


# ── reading the person's folders ─────────────────────────────────────────────

def read(store: Any, ref: str) -> Optional[str]:
    """The text behind a source ref, or None when it is no file of a listed folder (a hidden one
    is none)."""
    path = store.resolve(ref)
    if path is None or any(part.startswith(".") for part in PurePosixPath(ref.partition(":")[2]).parts):
        return None
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
                     | getattr(os, "O_BINARY", 0))
        with os.fdopen(fd, "rb") as fh:
            data = fh.read(FILE_BYTES + 1)
        text = data.decode("utf-8-sig") if len(data) <= FILE_BYTES else "\0"
    except (OSError, ValueError):
        return None
    return None if "\0" in text else text


def _headings(text: str) -> "list[str]":
    """The title in its front matter, then the headings of a Markdown text. Line by line and only
    the start of each: one pattern over a whole file can take minutes on an unusual one."""
    lines = [line[:300].strip() for line in text.split("\n")]
    front = lines[1:lines.index("---", 1)] if lines[0] == "---" and "---" in lines[1:] else []
    found = [line[6:].strip().strip("\"'") for line in front if line.startswith("title:")]
    return [h for h in (*found, *(line.strip("#").strip() for line in lines if _HEADING.match(line))) if h]


def _words(text: str) -> "frozenset[str]":
    return frozenset(w for w in re.findall(r"\w+", expand_cjk(text).casefold()) if len(w) > 1)


def _document(store: Any, ref: str) -> Optional[Document]:
    text = read(store, ref)
    if text is None or not text.strip():
        return None
    rel = PurePosixPath(ref.partition(":")[2])
    heads = _headings(text)
    title = (heads or [rel.stem])[0]
    return Document(ref, title, _words(f"{title} {rel}"), _words(" ".join(heads)))


def _listed(source: dict, files: int, entries: int) -> "Iterator[str]":
    """The refs of one folder's files that fit its pattern, until it proves too large."""
    for here, folders, names in os.walk(source["path"]):        # never into a linked folder
        folders[:] = sorted(f for f in folders if not f.startswith("."))
        for name in sorted(names):
            entries -= 1
            rel = Path(here, name).relative_to(source["path"])
            if not name.startswith(".") and fnmatch.fnmatch(name, source["pattern"]):
                files -= 1
                yield f"{source['id']}:{rel.as_posix()}"
            if files <= 0 or entries <= 0:
                logger.warning("social: a listed folder holds too much; what comes after %s is left out", here)
                return


def documents(store: Any) -> "list[Document]":
    """Every file of the listed folders that may be copied, hidden folders left out."""
    listed = store.settings()["sources"]
    share = max(1, len(listed))
    return [doc for source in listed for ref in _listed(source, MAX_LISTED // share, MAX_SEEN // share)
            if (doc := _document(store, ref))]


# ── choosing ─────────────────────────────────────────────────────────────────

def _scores(docs: "list[Document]", about: str) -> "dict[str, float]":
    """How well each document fits *about*: a word counts more in a title than in a heading, and
    more when few documents have it."""
    have = Counter(w for d in docs for w in d.title_words | d.head_words)
    asked = _words(about)
    return {d.ref: sum((3 if w in d.title_words else 1) * math.log(1 + len(docs) / have[w])
                       for w in asked & (d.title_words | d.head_words)) for d in docs}


def for_topic(store: Any, docs: "list[Document]", topic: dict, line: dict) -> "list[Document]":
    """The topic's own files, whether the listing reached them or not, then the most related others."""
    by_ref = {d.ref: d for d in docs}
    own = [d for r in dict.fromkeys(topic["sources"]) if (d := by_ref.get(r) or _document(store, r))]
    score = _scores(docs, " ".join((line["name"], line["about"], topic["title"], topic["claim"])))
    rest = sorted((d for d in docs if d not in own and (score[d.ref] or not own)), key=lambda d: -score[d.ref])
    return own + rest[:RELATED]


def for_proposals(docs: "list[Document]", lines: "list[dict]", used: "Counter[str]") -> "list[Document]":
    """The files least used so far, the lines taking turns, each its most related first."""
    ranked = []
    for line in lines:
        score = _scores(docs, f"{line['name']} {line['about']}")
        ranked.append(sorted(docs, key=lambda d: (not score[d.ref], used[d.ref], -score[d.ref])))
    turns = (row[i] for i in range(len(docs)) for row in ranked)
    return list(dict.fromkeys(turns))[:FOR_PROPOSALS]


def copy(store: Any, docs: "Iterable[Document]", into: Path) -> "list[dict]":
    """Copy *docs* into the new folder *into*: ``[{"file", "ref", "title"}]``. One that would
    pass the limit of all together is left out, a smaller one after it may still fit."""
    into.mkdir()
    given, size = [], 0
    for doc in docs:
        text = read(store, doc.ref)
        data = (text or "").encode("utf-8")
        if not data or size + len(data) > ALL_BYTES:
            continue
        size += len(data)
        name = f"{len(given) + 1:02d}.md"
        (into / name).write_bytes(data)
        given.append({"file": f"{into.name}/{name}", "ref": doc.ref, "title": doc.title})
    return given


# ── texts of strangers ───────────────────────────────────────────────────────

async def signals(store: Any, settings: dict) -> "list[dict]":
    """The hottest feed items of the last days: ``[{"ref", "title", "text", "heat"}]``. Empty when
    the person does not use them or the feeds cannot be read: a note never waits for them."""
    if not settings["use_signals"]:
        return []
    from core.inbox import store as inbox
    from core.inbox.heat import fair_share, heat_of
    from core.inbox.models import Lane
    from core.inbox.owners import SIGNALS
    from core.inbox.prompts import clip
    from core.inbox.runner import TREND_ROWS
    from database import db
    try:
        since = inbox.ts(inbox.now() - timedelta(days=SIGNAL_DAYS))
        rows = await db.inbox_items_since(Lane.TREND.value, since, TREND_ROWS, owner=SIGNALS)
        # an address the store would not keep as a source is not shown as one
        items = {m.url: m for m in map(inbox.item_message, rows) if store.ref_ok(SIGNAL + (m.url or ""))}
    except Exception:  # noqa: BLE001: evidence beside the person's own material, never needed
        logger.warning("social: the feeds could not be read", exc_info=True)
        return []
    return [{"ref": SIGNAL + m.url, "title": clip(" ".join(m.title.split()), 200),
             "text": clip(" ".join(m.text.split()), SIGNAL_TEXT), "heat": heat.words() if (heat := heat_of(m)) else ""}
            for m in fair_share(items.values(), MAX_SIGNALS)]


# ── the brief ────────────────────────────────────────────────────────────────

_BETTER = {"better": "did better", "worse": "did worse"}


def _learned(finding: dict, lines: "dict[str, str]") -> str:
    """An applied finding as a sentence. What readers asked is not one: it reaches a brief only
    as a topic the person made of it."""
    p = finding.get("params") or {}
    if finding["code"] == "next_note":
        return str(finding.get("text") or "")
    if finding["code"] not in _BETTER:
        return ""
    group, per = lines.get(p["group"], p["group"]), learning.RATES[p["metric"]][1]
    metric = f"{p['metric']} per {per} views" if per else "the share of those shown it who opened it"
    return (f"Notes whose {finding['about']} is \"{group}\" {_BETTER[finding['code']]} than the others: "
            f"{metric} {p['rate']:.3g} against {p['rest']:.3g} ({p['n']} and {p['n_rest']} notes).")


def brief(store: Any, *, topic: Optional[dict], given: "list[dict]", feed: "list[dict]") -> dict:
    """What the sessions read first (``brief.json``). Folders, account and bar stay out of it."""
    from core.inbox.prompts import ExternalFence
    from core.social import cards
    settings, topics, notes = store.settings(), store.topics(), store.notes()
    names = {line["id"]: line["name"] for line in settings["lines"]}
    claim_of = {t["id"]: t["claim"] for t in topics}
    here = (topic or {}).get("id")
    asked = set((topic or {}).get("comment_ids") or ())
    comments = [{"text": c["text"]} for c in store.comments() if c["id"] in asked]
    fence = ExternalFence.for_texts([v for row in (*feed, *comments) for v in row.values()])

    def fenced(rows: "list[dict]") -> list:
        return [fence.open, *rows, fence.close] if rows else []

    return {
        "language": settings["language"],
        "lines": settings["lines"],
        "reader": settings["reader"].splitlines(),
        "voice": settings["voice"].splitlines(),
        "banned": settings["banned"],
        "topic": topic and {**{k: topic[k] for k in ("line", "title", "claim")},
                            "sources": [d["ref"] for d in given if d["ref"] in topic["sources"]]},
        "documents": given,
        "taken": [{"title": n["title"], "claim": claim_of.get(n["topic_id"], "")} for n in notes
                  if here is None or n["topic_id"] != here]       # its own notes: this is that topic written again
        + [{"title": t["title"], "claim": t["claim"]} for t in topics if t["id"] != here],
        "learned": [s for f in store.findings() if f["state"] == "applied" and (s := _learned(f, names))],
        "limits": store.platform.limits(),
        "card_types": cards.SPEC,
        "a_character": cards.COUNTED,
        "a_page_holds": cards.ROOM,
        "from_others": fence.preamble(),
        "signals": fenced(feed),
        "reader_comments": fenced(comments),
    }
