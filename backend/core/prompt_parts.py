"""The parts of what a chat's model is given before the person's words: the data of the
"What Swarm sees in this chat" panel (docs/design/2026-12-29-what-swarm-sees.md).

A part is recorded by whoever puts its text into the prompt or onto the query, at that
moment, with the text it puts there. Nothing is ever cut out of the assembled prompt
afterwards: a heading can also stand inside a text.

Two kinds, by how they reach the model:

- **fixed**: in the system prompt (``prompt_builder.build_system_prompt``: the framing and
  one part per context file). They travel with the prompt's metadata and are published when
  that prompt is handed to the CLI (``SessionUnit._adopt_client``).
- **given**: in front of a message (``session_router``: the session context's sections, the
  Brain, what was looked up, the screen, the dispatched runs, an attached terminal ...). They
  count from the moment the message is written to the CLI: a send that is refused, stopped or
  fails before that has given nothing. The model goes on seeing them after the turn that
  carried them, so they are kept on the unit (``_given_parts``), the newest copy of each id,
  until a compaction or a process without the transcript takes them away.

A part is a dict: ``id``, ``group`` (chat, works, you, learned), ``name_key`` (what the UI names it by),
``file`` (a context file's name), ``tokens``, ``text``, ``missing`` (it should be there and
did not go in; no text, no tokens), ``facts`` (small values its line shows: a count, the
Brain's name; of a context file how it is loaded, ``ContextDirectoryLoader.render_section``),
on a context file ``path`` (where it was read, for ``with_changes``) and, on ``looked`` only,
``recall`` (the search: its words and its hits).

Key public symbols:

- ``part`` / ``missing_part``     — make one
- ``file_id``                     — a context file's part id
- ``Carried`` -> ``begin_turn`` -> ``delivered`` — a turn's message: made ready, admitted, written
- ``carry`` / ``again``           — more is put in front of it; a retry writes it whole again
- ``give_steer`` / ``take_back_steer`` — a message written into the running turn
- ``new_process`` / ``compacted`` — what the model no longer has
- ``publish`` / ``show``          — put a session's parts and their total on its metadata
- ``with_changes``                — which context files are other ones now than what went in
- ``event_payload``               — the metadata as the SSE event sends it: no texts
- ``recall_of``                   — the search behind the ``looked`` part
"""
from __future__ import annotations

import functools
import logging
from pathlib import Path
from typing import Any, Callable, Iterable, NamedTuple, Optional

logger = logging.getLogger(__name__)

#: context file -> (part id, group); a file not listed here is shown under its own name
_FILES: dict[str, tuple[str, str]] = {
    "SOUL.md": ("soul", "works"),
    "AGENT.md": ("agent", "works"),
    "SWARMAI.md": ("swarmai", "works"),
    "SELF.md": ("self", "works"),
    "IDENTITY.md": ("identity", "works"),
    "STEERING.md": ("steering", "you"),
    "TOOLS.md": ("tools", "you"),
    "USER.md": ("user", "you"),
    "EVOLUTION.md": ("evolution", "learned"),
    "MEMORY.md": ("memory", "learned"),
    "TIMELINE.md": ("timeline", "learned"),
}
#: the parts of this chat, in the order they are read
_CHAT = ("looked", "brain", "resume", "days", "runs", "hives", "chats", "north", "mcp",
         "ui", "terminal", "onboarding", "audit")
_ORDER = {pid: i for i, pid in enumerate(
    (*_CHAT, "soul", "agent", "swarmai", "self", "identity", "frame",
     "steering", "tools", "user", "evolution", "memory", "timeline"))}
#: the sections only a subprocess's first query carries: a new first query replaces them
#: all, so one that has nothing to say this time does not leave its old copy standing
SESSION_SECTIONS = frozenset({"onboarding", "days", "north", "audit", "chats", "mcp"})
#: what the session-context block of the first query holds (session_router
#: ``_compose_turn_prefix``), sent again after a compaction and to a process without the
#: transcript: those sections, what was looked up and the Brain
_KEPT_BLOCK = SESSION_SECTIONS | {"looked", "brain"}


def file_id(filename: str) -> str:
    return _FILES.get(filename, (filename, "works"))[0]


def _group(pid: str, filename: Optional[str]) -> str:
    if filename:
        return _FILES.get(filename, (pid, "works"))[1]
    return "works" if pid == "frame" else "chat"


def part(pid: str, text: str, *, file: Optional[str] = None,
         facts: Optional[dict[str, Any]] = None, recall: Optional[dict] = None,
         path: Optional[str] = None) -> dict:
    """The part *pid* with the *text* its caller is putting in."""
    from .context_directory_loader import ContextDirectoryLoader
    text = text.strip("\n")
    out: dict[str, Any] = {
        "id": pid, "group": _group(pid, file), "name_key": pid, "file": file,
        "tokens": ContextDirectoryLoader.estimate_tokens(text), "text": text,
        "missing": False, "facts": dict(facts or {}),
    }
    if recall is not None:
        out["recall"] = recall
    if path is not None:
        out["path"] = path
    return out


def missing_part(pid: str, *, file: Optional[str] = None) -> dict:
    """A part that should be there and did not go in."""
    return {**part(pid, "", file=file), "tokens": 0, "missing": True}


def _joined(parts: Iterable[dict]) -> list[dict]:
    """*parts* with those of one id made one, in the order they came (the Brain's
    knowledge and its Project Agent are two blocks of one message)."""
    out: dict[str, dict] = {}
    for p in parts:
        first = out.get(p["id"])
        if first is None:
            out[p["id"]] = p
            continue
        both = part(p["id"], f"{first['text']}\n\n{p['text']}", file=p["file"],
                    facts={**first["facts"], **p["facts"]},
                    recall=p.get("recall") or first.get("recall"))
        out[p["id"]] = both
    return list(out.values())


def given(unit: Any) -> dict[str, dict]:
    """What *unit*'s messages carried, newest copy of each id, the running turn's added
    messages included."""
    kept = getattr(unit, "_given_parts", None)
    out = dict(kept) if isinstance(kept, dict) else {}
    steers = getattr(unit, "_steer_parts", None)
    for parts in (steers.values() if isinstance(steers, dict) else ()):
        out.update({p["id"]: p for p in parts})
    return out


def _quietly(record: Callable[..., None]) -> Callable[..., None]:
    """A panel must never break a send, a respawn or a compaction."""
    @functools.wraps(record)
    def run(*args: Any, **kwargs: Any) -> None:
        try:
            record(*args, **kwargs)
        except Exception:  # noqa: BLE001
            logger.debug("prompt_parts.%s: not recorded", record.__name__, exc_info=True)
    return run


class Carried(NamedTuple):
    """What one message carries. ``first_query``: it is the first one its subprocess reads,
    whose session sections replace the earlier ones. It travels with its own send
    (``SessionUnit.send(carries=...)``): two sends can wait for one session at a time."""
    parts: list[dict]
    first_query: bool = False


@_quietly
def begin_turn(unit: Any, carries: Optional[Carried]) -> None:
    """The send was admitted: this turn's message carries *carries*. Nothing is given yet, and
    a send that is refused before this leaves the running turn's as they are."""
    parts, first = carries or Carried([])
    unit._turn_parts, unit._turn_first, unit._turn_told = _joined(parts), first, False
    if first:
        unit._first_query_parts = unit._turn_parts


@_quietly
def delivered(unit: Any) -> None:
    """This turn's message was written to the CLI: now the model has its parts, once however
    often a retry writes it again."""
    if unit._turn_told:
        return
    kept = given(unit)
    if unit._turn_first:
        kept = {k: v for k, v in kept.items() if k not in SESSION_SECTIONS}
    kept.update({p["id"]: p for p in unit._turn_parts})
    unit._given_parts, unit._steer_parts, unit._turn_told = kept, {}, True
    show(unit)


@_quietly
def carry(unit: Any, parts: Iterable[dict]) -> None:
    """*parts* are put in front of the turn's message, which is still to be written."""
    unit._turn_parts = _joined([*parts, *unit._turn_parts])
    unit._turn_told = False


@_quietly
def again(unit: Any) -> None:
    """A retry writes the turn's message whole again: a compaction since then may have taken
    from the record what the model is about to get a second time."""
    unit._turn_told = False


def kept_block(unit: Any) -> list[dict]:
    """The parts of the session-context block *unit*'s first query carried."""
    return [p for p in unit._first_query_parts if p["id"] in _KEPT_BLOCK]


@_quietly
def new_process(unit: Any, *, resumed: bool) -> None:
    """*unit*'s subprocess was started. Without a transcript to go on from (``resumed``
    False) its model has nothing yet: what it gets is what the turn's message carries."""
    if not resumed:
        unit._given_parts, unit._steer_parts, unit._turn_told = {}, {}, False


@_quietly
def compacted(unit: Any) -> None:
    """The CLI summarized the conversation. Of what the messages carried the model keeps what
    is sent again with the next one (core/runtime_hooks): the session-context block and the
    Brain's contract. A message written into the turn and not read yet stays."""
    now = given(unit)
    kept = {p["id"]: p for p in kept_block(unit)}
    if "brain" in now:
        kept["brain"] = now["brain"]
    unread = getattr(unit, "_steer_rows", None) or {}
    unit._given_parts = kept
    unit._steer_parts = {u: p for u, p in unit._steer_parts.items() if u in unread}
    show(unit)


def session_sections(unit: Any) -> list[dict]:
    """The session sections of *unit*'s last first query, for one that sends them again
    without a new build."""
    return [p for p in unit._first_query_parts if p["id"] in SESSION_SECTIONS]


def give_steer(unit: Any, uuid: str, parts: Iterable[dict]) -> None:
    """Record what a message written into the running turn carries, until it is read for
    good (the next ``delivered`` keeps it) or taken back."""
    unit._steer_parts[uuid] = _joined(parts)


def take_back_steer(unit: Any, uuid: str) -> None:
    """The model never read that message."""
    unit._steer_parts.pop(uuid, None)


def publish(metadata: dict, unit: Any = None) -> dict:
    """*metadata* with ``parts`` (the prompt's own and what *unit*'s messages carried, in
    reading order) and ``total_tokens``, their sum. Composed from ``fixed`` every time, so
    turns never pile up."""
    parts = {p["id"]: p for p in metadata.get("fixed") or []}
    parts.update(given(unit))
    ordered = sorted(parts.values(), key=lambda p: _ORDER.get(p["id"], len(_ORDER)))
    metadata["parts"] = ordered
    metadata["total_tokens"] = sum(p["tokens"] for p in ordered)
    return metadata


def show(unit: Any) -> None:
    """Put what *unit* was given on its session's published metadata, if it has one (a spawn
    publishes its own: ``SessionUnit._adopt_client``)."""
    from . import session_registry
    shown = session_registry.system_prompt_metadata.get(unit.session_id or "")
    if shown:
        publish(shown, unit)


def with_changes(parts: Iterable[dict]) -> list[dict]:
    """*parts*, those of a context file that was written since it went in with two more facts:
    ``changed`` and ``now_tokens``, the size of the file as it is now. A file that cannot be read
    is not said to have changed. Reads the files: off the event loop."""
    from .context_directory_loader import ContextDirectoryLoader
    out = []
    for p in parts:
        version = p["facts"].get("version") if p.get("path") else None
        now = ContextDirectoryLoader.changed_since(Path(p["path"]), version) if version else None
        out.append(p if now is None else {**p, "facts": {**p["facts"], "changed": 1, "now_tokens": now}})
    return out


def event_payload(metadata: dict) -> dict:
    """*metadata* for the event stream: every part's id, name and size, never its text (the
    panel reads the texts when it is opened)."""
    out = {k: v for k, v in metadata.items() if k not in ("fixed", "parts")}
    out["parts"] = [{k: v for k, v in p.items() if k not in ("text", "recall", "path")}
                    for p in metadata.get("parts") or []]
    return out


def recall_of(metadata: Optional[dict]) -> Optional[dict]:
    """The search behind the ``looked`` part, or None when nothing was looked up."""
    for p in (metadata or {}).get("parts") or []:
        if p["id"] == "looked":
            return p.get("recall")
    return None
