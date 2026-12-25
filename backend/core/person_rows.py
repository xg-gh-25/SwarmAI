"""Which ``role='user'`` rows of the chat store the person wrote, decided per row.

A user row is not always the person's: SwarmAI starts sessions by itself (a Bot's
research, an automatic run) and sends messages into sessions the person works in (a Swarm
Out wake, a Needs You item, a job's work), and stores its own text as the turn's user row.
A session is never judged as a whole and never by its title: each row is decided, in this
order.

1. **The provenance ledger** (``session_inputs`` in ``data.db``; its ``ref`` is the row's
   id): the router records whose words every send is (``session_router``'s
   ``input_origin``, ``session_inputs.record_user_input_parts``). ``user_message`` is the
   person's, the channel owner included; ``system_prompt`` is SwarmAI's or a Host agent's;
   ``channel_message`` is somebody else's in a channel. The ledger decides whatever the
   text says, with one exception: a prompt the app sends when the person presses a button
   is recorded as the person's send, though they did not write it (``is_click_prompt``).
2. **A row with no such record** (stored before the ledger existed, whose record could not
   be written, or a message of the person's that is only a quote, a fenced block or an
   attachment, recorded in parts): the row's own mark (``metadata.origin`` ``host`` or ``wake``,
   ``session_router.user_row_metadata``) says it is not the person's.
3. **Neither**: the fixed opening words of the prompts SwarmAI sends, read from the
   constants that send them (``is_product_prompt``). Anything else is taken as the
   person's.

What stays undecidable: a row with neither record nor mark whose text opens like no known
prompt (a prompt whose wording has changed since, a channel peer's old message); a
message an agent or a job posted to the chat route before callers were identified
(2026-12-01), recorded as the person's; and a click prompt outside ``is_click_prompt``: the
Brain Hub's "Create" and "Add knowledge" and Needs You's "send now" put text built from a
form or an item into the chat box and send it, and nothing on the row tells it from typed
text, so it counts. Words the person adds to a prompt that is known do not count.

Public: ``UserRow``, ``read``, ``last_said``, ``ledger_origins``, ``without_person``, ``is_click_prompt``,
``is_product_prompt``. Read-only; a store that
cannot be read raises ``sqlite3.Error``, so no caller mistakes "unknown" for "none".
Readers: ``core.run_interventions``, ``core.ingestion.cognition_level``, and the reply-language
hook (``core.runtime_hooks``).
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Any, Iterable, Sequence

PERSON, SYSTEM, CHANNEL = "person", "system", "channel"
#: a ledger kind -> whose row it is (``session_inputs.record_user_input_parts``)
_ORIGIN_OF_KIND = {"user_message": PERSON, "system_prompt": SYSTEM, "channel_message": CHANNEL}
#: ``metadata.origin`` values of a row that is not the person's
_SYSTEM_MARKS = frozenset({"host", "wake"})
#: how the prompts the Pipelines view sends on a click begin: the one that continues a run
#: (core/pipeline_human.continue_prompt) and the note put in front of it after a decision
#: was answered there (desktop PipelineRunCard; earlier also on Needs You). The whole fixed
#: shape, never the first words alone: "I answered decision 2 wrong, undo it" is the person's
_PIPELINE_CLICK = re.compile(r"Continue pipeline run \S+ \(project [^\n]*?\): run "
                             r"|I answered decision \S+ on (?:the dashboard|Needs You): ")
_CHUNK = 500


@dataclass(frozen=True)
class UserRow:
    """One ``role='user'`` row: ``text`` everything it holds, ``person`` what of it the
    person wrote ("" when nothing), ``by_person`` whether the person sent it as their own
    message (true for an attachment without words, whose ``person`` is "")."""

    id: str
    session_id: str
    at: str                 # as stored: local time without a zone
    text: str
    person: str
    by_person: bool


# ── the product's own prompts ─────────────────────────────────────────────────────

def _opening(preamble: str) -> str:
    """A preamble's first sentence: what a later rewording of the rest leaves in place."""
    return preamble.split(". ", 1)[0]


@lru_cache(maxsize=1)
def _dispatch_opening() -> str:
    from core.swarm_out import UNATTENDED_PREAMBLE
    return _opening(UNATTENDED_PREAMBLE)


@lru_cache(maxsize=1)
def _product_openings() -> tuple[str, ...]:
    """How the messages SwarmAI sends by itself begin, from the constants that send them."""
    from core import attention_auto, job_message, todo_close_judge
    from core.bots import delegate, research, review
    return (_opening(attention_auto.PREAMBLE), attention_auto.ATTENDED_HEAD, job_message.HEAD_PREFIX,
            _opening(todo_close_judge.PREAMBLE),
            _opening(research.RESEARCH_PREAMBLE), _opening(review.REVIEW_PREAMBLE),
            _opening(delegate.PREAMBLE))


def is_click_prompt(text: str) -> bool:
    """*text* is a prompt the ledger records as the person's send though the product wrote
    it: the Pipelines view's continue prompt and decision note, the Brain Hub's "Continue
    setup", a ToDo dispatched into a Swarm Out tab that has no session yet, and on a Hive the task a Host dispatched (the Host's client speaks for the
    person there, routers/chat ``_input_origin``)."""
    from core.ddd_setup_state import is_resume_prompt
    from core.todo_handoff import is_conductor_text
    body = text.lstrip()
    return (_PIPELINE_CLICK.match(body) is not None or body.startswith(_dispatch_opening())
            or is_resume_prompt(body) or is_conductor_text(body))


def is_product_prompt(text: str) -> bool:
    """*text* opens like a message SwarmAI sends (a click prompt, a wake with a new or old
    marker, a prompt of a session it starts): the rule for a row nothing else marks."""
    from core.swarm_out_wake import is_wake_text
    return is_click_prompt(text) or is_wake_text(text) or text.lstrip().startswith(_product_openings())


# ── reading rows ──────────────────────────────────────────────────────────────────

def _texts(content: Any) -> list[str]:
    """The text blocks of a stored message (its content as JSON blocks, else plain text)."""
    blocks: Any = content
    if isinstance(content, str) and content.strip().startswith("["):
        try:
            parsed = json.loads(content)
        except ValueError:
            parsed = None
        if isinstance(parsed, list) and all(isinstance(b, dict) for b in parsed):
            blocks = parsed
    if isinstance(blocks, list):
        return [b["text"] for b in blocks if isinstance(b, dict) and b.get("type") == "text"
                and isinstance(b.get("text"), str)]
    return [str(blocks or "")]


def _marked_system(metadata: Any) -> bool:
    try:
        meta = json.loads(metadata) if isinstance(metadata, str) and metadata else metadata
    except ValueError:
        return False
    return isinstance(meta, dict) and meta.get("origin") in _SYSTEM_MARKS


def _decide(content: Any, origin: str | None, metadata: Any) -> tuple[str, str, bool]:
    """(the row's text, what of it the person wrote, whether the person sent it)."""
    texts = _texts(content)
    whole = "\n".join(texts).strip()
    if origin in (SYSTEM, CHANNEL) or (origin is None and _marked_system(metadata)):
        return whole, "", False
    product = is_click_prompt if origin == PERSON else is_product_prompt
    own = [t for t in texts if not product(t)]
    said = "\n".join(own).strip()
    return whole, said, bool(said) or len(own) == len(texts)


def ledger_origins(conn: sqlite3.Connection, session_ids: Iterable[str],
                   since: str = "") -> dict[tuple[str, str], str]:
    """``{(session id, row id): PERSON | SYSTEM | CHANNEL}`` of the user rows of
    *session_ids* the ledger has a record for, recorded at or after *since* (a UTC ISO
    time). A store without the ledger has none."""
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='session_inputs'").fetchone():
        return {}
    wanted, out = sorted(set(session_ids)), {}
    kinds = tuple(_ORIGIN_OF_KIND)
    for i in range(0, len(wanted), _CHUNK):
        part = wanted[i:i + _CHUNK]
        for sid, ref, kind in conn.execute(
                f"SELECT session_id, ref, kind FROM session_inputs WHERE session_id IN ({','.join('?' * len(part))}) "
                f"AND created_at >= ? AND kind IN ({','.join('?' * len(kinds))}) AND ref IS NOT NULL",
                (*part, since, *kinds)):
            out[(str(sid), str(ref))] = _ORIGIN_OF_KIND[kind]
    return out


def read(conn: sqlite3.Connection, where: str, params: Sequence[Any]) -> list[UserRow]:
    """The user rows that match *where* (a constant condition on ``messages``, its values
    in *params*), oldest first, each decided (module docstring)."""
    has_mark = any(r[1] == "metadata" for r in conn.execute("PRAGMA table_info(messages)"))
    rows = conn.execute(
        f"SELECT id, session_id, content, created_at, {'metadata' if has_mark else 'NULL'} FROM messages "
        f"WHERE role='user' AND {where} ORDER BY created_at", tuple(params)).fetchall()
    if not rows:
        return []
    origins = ledger_origins(conn, {str(r[1]) for r in rows}, _ledger_floor(str(rows[0][3])))
    out = []
    for mid, sid, content, at, metadata in rows:
        text, person, by_person = _decide(content, origins.get((str(sid), str(mid))), metadata)
        out.append(UserRow(str(mid), str(sid), str(at), text, person, by_person))
    return out


def last_said(conn: sqlite3.Connection, session_id: str, rows: int = 100) -> list[str]:
    """What the person wrote among the last *rows* user rows of a session, newest first."""
    found = read(conn, "id IN (SELECT id FROM messages WHERE role='user' AND session_id=? "
                       "ORDER BY created_at DESC LIMIT ?)", (session_id, rows))
    return [r.person for r in reversed(found) if r.person]


def _ledger_floor(first: str) -> str:
    """A UTC time safely before the record of a row stored at *first* (local, no zone): a
    long session's ledger also holds every tool result, so older ones are not read."""
    try:
        return (datetime.fromisoformat(first).replace(tzinfo=None) - timedelta(days=2)).isoformat()
    except ValueError:
        return ""


def without_person(conn: sqlite3.Connection, session_ids: Iterable[str]) -> set[str]:
    """Those of *session_ids* the store holds user rows of, none of them the person's. A
    session it holds none of (deleted, never stored) is unknown, and not returned."""
    wanted, seen, persons = sorted(set(session_ids)), set(), set()
    for i in range(0, len(wanted), _CHUNK):
        part = wanted[i:i + _CHUNK]
        for row in read(conn, f"session_id IN ({','.join('?' * len(part))})", part):
            seen.add(row.session_id)
            if row.by_person:
                persons.add(row.session_id)
    return seen - persons
