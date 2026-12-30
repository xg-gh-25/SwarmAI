"""What an automatic reply may rest on, and whether it does.

**A source** is something the program can open again, that comes from the person, and that the
asker may see:

- ``said``   a message of the person's own in the same conversation, or in a channel everyone in
  the workspace can read (never for a guest). Never one that was sent automatically: one wrong
  answer would then prove itself.
- ``brain``  an entry of a Brain the person opened for answers (``settings.brains``), resting on
  their own words (``core.project_agent_ddd.policies``). A Brain is private until then.
- ``file``   a short text file of the workspace, or of a folder there, the person named for answers.

**In the source's own words.** A reply is one source, whole and unchanged: a message, an entry of a
Brain, a file. Nothing is cut out of one: what stands beside a statement, or above it, may turn it,
and no rule finds every way it can. The model only names one by its number. One that is longer than
``REPLY_CHARS``, quotes somebody or holds code is no source (``why_not``). Whether it answers this question, and
means here what it meant there, is for the two judgements. One with a day that moves ("tomorrow",
"下周") is refused: it meant another day.

Public: ``Fact``, ``gather``, ``opens_again``, ``moving_day``, ``shared_file``,
``why_not``, ``file_why_not``, ``brain_root``.
"""
from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional

from core.messages import store
from core.messages.models import Message

logger = logging.getLogger(__name__)

TOP = 6                         # sources of one kind shown to the model
REPLY_CHARS = 600               # a longer source is no reply (never a cut one)
FILE_BYTES = 1_000_000
MAX_FILES = 200
_TEXT_FILES = (".md", ".txt")


@dataclass(frozen=True)
class Fact:
    kind: str                   # said | brain | file
    text: str
    label: str                  # where it is, in words the person knows
    url: str = ""
    ref: dict = field(default_factory=dict)

    def out(self) -> dict:
        return asdict(self)

    @classmethod
    def read(cls, d: dict) -> "Fact":
        return cls(**{k: d[k] for k in ("kind", "text", "label", "url", "ref")})


# ── where the person's own things are (blocking) ─────────────────────────────

def _workspace() -> Path:
    from config import get_swarmws
    return Path(get_swarmws()).resolve()


def brain_root(brain: str) -> Optional[Path]:
    from core.project_agent import GENERAL_BRAIN
    from core.project_agent_session import brain_dir
    try:
        return None if brain == GENERAL_BRAIN else brain_dir(_workspace(), brain)
    except ValueError:
        return None


def shared_file(path: str) -> Optional[Path]:
    """The file or folder *path* (relative to the workspace) names; None when it is outside, in
    a hidden folder, or not there."""
    root = _workspace()
    try:
        found = (root / path).resolve(strict=True)
        parts = found.relative_to(root).parts
    except (OSError, ValueError, RuntimeError):
        return None
    if not parts or any(p.startswith(".") for p in parts):
        return None
    return found if found.is_dir() or found.suffix.lower() in _TEXT_FILES else None


def _brain_entries(brain: str) -> list[Fact]:
    from core.project_agent_ddd import policies
    root = brain_root(brain)
    if root is None:
        return []
    return [Fact("brain", p["text"], brain, ref={"brain": brain, "path": p["path"]}) for p in policies(root)]


def _text_of(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8") if path.stat().st_size <= FILE_BYTES else ""
    except (OSError, UnicodeDecodeError):
        return ""


def _notes(named: str) -> list[Fact]:
    found = shared_file(named)
    if found is None:
        return []
    files = [found] if found.is_file() else [
        f for f in sorted(found.rglob("*")) if f.is_file() and shared_file(str(f.relative_to(_workspace()))) == f][:MAX_FILES]
    out = []
    for f in files:
        rel = f.relative_to(_workspace()).as_posix()
        out.append(Fact("file", _text_of(f), rel, ref={"named": named, "path": rel}))
    return out


def _best(facts: list[Fact], query: str) -> list[Fact]:
    from core.memory_index import _bm25_scores
    usable = {str(n): f for n, f in enumerate(facts) if not why_not(f.text)}
    scores = _bm25_scores(query, {n: f.text for n, f in usable.items()})
    return [usable[n] for n in sorted(scores, key=lambda n: -scores[n])[:TOP]]


def _own(brains: Iterable[str], files: Iterable[str], query: str) -> list[Fact]:
    entries = [f for b in brains for f in _brain_entries(b)]
    notes = [f for p in files for f in _notes(p)]
    return [*_best(entries, query), *_best(notes, query)]


# ── gathering and opening again ──────────────────────────────────────────────

def _said(m: Message, *, public: bool) -> Fact:
    where = store.group_label({"group_name": m.extra.get("channel_name"), "group_dm": m.extra.get("group_dm")})
    return Fact("said", m.text, where, m.url, {"thread": {"source_kind": m.thread.source_kind, "data": m.thread.data},
                                                "id": m.external_id, "public": public})


async def gather(source: Any, here: list[Message], question: str, searches: list[str], settings: Any, *,
                 guest: bool, automatic: Any) -> list[Fact]:
    """The best sources for *question*. *here*: the person's own messages of this conversation;
    *automatic*: whether one of theirs was sent automatically."""
    from core import executors
    said = [_said(m, public=False) for m in here if not automatic(m)]
    if not guest:
        seen = {f.ref["id"] for f in said}
        for words in searches[:3]:
            for m in await source.own_public(words):
                if m.external_id not in seen and not automatic(m):
                    seen.add(m.external_id)
                    said.append(_said(m, public=True))
    query = " ".join([question, *searches])
    best = await executors.run_in("bots", _best, said, query)
    return [*best, *await executors.run_in("bots", _own, settings.brains, settings.files, query)]


async def opens_again(fact: Fact, source: Any, me: Any, settings: Any, place: Any = None) -> bool:
    """Whether *fact* still says the same, where it was, and may still be used."""
    from core import executors
    if fact.kind == "said":
        ref = store.ThreadRef(**fact.ref["thread"])
        m = await source.again(ref, fact.ref["id"])
        if m is None or not me.is_me(m.author_id) or m.text != fact.text:
            return False
        return not fact.ref["public"] or (await source.place(ref)).public is True
    if fact.kind == "brain":
        return fact.ref["brain"] in settings.brains and any(
            f.text == fact.text for f in await executors.run_in("bots", _brain_entries, fact.ref["brain"]))
    return fact.ref["named"] in settings.files and any(
        f == fact for f in await executors.run_in("bots", _notes, fact.ref["named"]))


# ── what is no source, and no reply ──────────────────────────────────────────

_MOVING_DAY = re.compile(r"\b(?:today|tomorrow|yesterday|tonight|(?:this|next|last|coming)\s+(?:week|weekend|month|quarter|"
                         r"year|morning|afternoon|evening|(?:mon|tues|wednes|thurs|fri|satur|sun)day))\b"
                         r"|今天|明天|后天|昨天|前天|今晚|明晚|今早|明早|[这本下上]个?(?:周|星期|礼拜|月|季度)|今年|明年|去年", re.I)
#: somebody else's words (> ...) or code: fenced, or set in as only code and the text of a list is
_OTHERS = re.compile(r"(?m)^(?:\s|[-*+•]\s|\d+[.)]\s)*(?:>|&gt;|~~~)|```|^(?: {4}|\t)\s*(?![-*+•\s]|\d+[.)])")
_HEADER = re.compile(r"\A---\s*\n")


def why_not(text: str) -> str:
    """Why *text* is no source: ``empty``, ``too_long``, ``not_yours`` (it quotes somebody or holds
    code), ``header`` (a front matter is not said to a colleague), ``secret``; "" when it is one."""
    from channels.egress_redactor import redact_text
    if not text.strip():
        return "empty"
    if len(text.strip()) > REPLY_CHARS:
        return "too_long"
    if _OTHERS.search(text):
        return "not_yours"
    if _HEADER.match(text):
        return "header"
    return "secret" if redact_text(text) != text else ""


def file_why_not(path: Path) -> str:
    """The same for a file the person names; a folder is asked file by file, when it is read."""
    return "" if path.is_dir() else why_not(_text_of(path))


def moving_day(text: str) -> str:
    """The first day in *text* that means another one now; "" when there is none."""
    found = _MOVING_DAY.search(text)
    return found.group(0) if found else ""
