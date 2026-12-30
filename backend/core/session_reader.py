"""Past conversations read by reference: one message whole, or a session's user messages.

``cognition find --in session`` (core/session_recall) names each matched message; this
opens what it names, for ``cognition get``:

- ``msg:<message id>`` -- that message whole, as readable text (its text blocks and tool
  summaries, core/message_search_text), and the N messages with text on each side of it;
- ``session:<session id>`` -- the user messages of that session in order, each named with
  its reference, its time and its first sentence: where to start reading a conversation. One
  page at a time; ``after`` a message of it goes on.

A user message is not always the person's: SwarmAI, another agent or somebody in a channel
writes there too. ``core.person_rows`` decides, and one that is not is marked (``by_person``).

An id may be shortened to its first ``PREFIX_MIN`` characters or more: it is read when one
message (session) starts with it, else those that do are named, never guessed. A bare id
(no ``msg:`` / ``session:``) is a session's or a message's.

A message that was not sent (``sent = 0``) does not exist here: it is not opened, not listed
and not named, and a session that holds nothing else is not found. No message and no sentence
is ever cut; a credential in one is masked (``session_recall.readable``). The connection
cannot write. Who may read is not decided here: ``core.cognition.locate`` asks
``worker_refusal`` first, and the command refuses whole in a channel conversation.

Public: ``read_past``, ``is_past_ref``, ``Past``, ``AROUND_MAX``.
"""
from __future__ import annotations

import contextlib
import json
import sqlite3
from dataclasses import dataclass, field
from itertools import islice
from pathlib import Path
from typing import Optional

from core.message_search_text import message_search_text
from core.message_sentences import first_statement, own_text
from core.session_recall import MSG_REF, SESSION_REF, SessionRecall, read_only, readable

AROUND_MAX = 10             # messages on each side of an opened one, at most
PREFIX_MIN = 8              # characters of an id that may stand for the whole
PAGE_MESSAGES = 50          # one page of a session's list: at most so many messages,
PAGE_CHARS = 12_000         # and so many characters of their sentences
SENTENCE_MAX = 400          # a longer first sentence is not listed; its message's length is
_CANDIDATES = 5             # messages (sessions) an ambiguous reference names

_SENT = "(sent IS NULL OR sent != 0)"


@dataclass
class Past:
    """What a reference named. ``messages``: ``{id, session_id, title, role, by_person,
    created_at, text, length, asked}`` in the session's order (``by_person`` None for a
    message that is no user's or holds no text). ``session``: ``{id, session_id, title,
    messages, next}``. ``several``: the references an ambiguous one may mean. ``problem``:
    why the question itself does not work."""
    messages: list[dict] = field(default_factory=list)
    session: Optional[dict] = None
    several: list[str] = field(default_factory=list)
    problem: str = ""


def is_past_ref(ref: str) -> bool:
    return ref.startswith((MSG_REF, SESSION_REF))


def _starting(conn: sqlite3.Connection, column: str, ref: str) -> list[str]:
    """The ids in *column* that *ref* names: itself, else the first few that start with it.
    One index seek per id, so a session's thousands of rows are not stepped through."""
    found: list[str] = []
    if conn.execute(f"SELECT 1 FROM messages WHERE {column} = ? AND {_SENT} LIMIT 1", (ref,)).fetchone():
        return [ref]
    if len(ref) < PREFIX_MIN:
        return []
    low, end = ref, ref + "\U0010ffff"
    while len(found) < _CANDIDATES:
        row = conn.execute(f"SELECT {column} FROM messages WHERE {column} > ? AND {column} < ? "
                           f"AND {_SENT} ORDER BY {column} LIMIT 1", (low, end)).fetchone()
        if row is None:
            break
        low = row[0]
        found.append(low)
    return found


def _title(conn: sqlite3.Connection, session_id: str) -> str:
    row = conn.execute("SELECT title FROM sessions WHERE id = ?", (session_id,)).fetchone()
    return readable(" ".join(str(row[0] or "").split())) if row else ""


def _place(conn: sqlite3.Connection, message_id: str) -> sqlite3.Row:
    return conn.execute("SELECT rowid, session_id, created_at FROM messages WHERE id = ?",
                        (message_id,)).fetchone()


def _mark_person(conn: sqlite3.Connection, messages: list[dict]) -> None:
    """Set ``by_person`` of each: whether the person wrote it (user messages only)."""
    from core import person_rows
    ids = [m["id"].removeprefix(MSG_REF) for m in messages if m["role"] == "user"]
    rows = person_rows.read(conn, f"id IN ({','.join('?' * len(ids))})", ids) if ids else []
    by = {MSG_REF + r.id: r.by_person for r in rows}
    for m in messages:
        m["by_person"] = by.get(m["id"])


def _open(conn: sqlite3.Connection, message_id: str, around: int) -> Past:
    at = _place(conn, message_id)
    sid, key = at["session_id"], (at["created_at"], at["rowid"])
    title = _title(conn, sid)

    def _message(row: sqlite3.Row) -> dict:
        text = message_search_text(row["content"]).strip()
        return {"id": MSG_REF + row["id"], "session_id": sid, "title": title, "role": row["role"],
                "created_at": row["created_at"], "text": readable(text), "length": len(text),
                "asked": row["id"] == message_id}

    walk = SessionRecall._walk
    back = map(_message, walk(conn, sid, key, back=True))
    asked = next(back)
    before = list(islice((m for m in back if m["text"]), around)) if around else []
    ahead = map(_message, walk(conn, sid, key, back=False))
    after = list(islice((m for m in ahead if m["text"]), around)) if around else []
    messages = [*reversed(before), asked, *after]
    _mark_person(conn, messages)
    if not asked["length"]:
        asked["by_person"] = None       # a tool's result, most likely: nobody's words
    return Past(messages=messages)


def _first_said(content: str) -> Optional[tuple[str, int]]:
    """(the first sentence of a user row, or "" when it is too long to list; the length of
    what was written), or None for a row nobody wrote (a tool's result)."""
    text = own_text(content)
    if not text.strip():
        try:
            blocks = json.loads(content)
        except ValueError:
            return None
        sent_a_file = isinstance(blocks, list) and any(
            isinstance(b, dict) and b.get("type") in ("image", "document") for b in blocks)
        return ("", 0) if sent_a_file else None
    clean = readable(text)
    said = readable(first_statement(clean) or " ".join(clean.split()))   # "OK", a heading, code
    return (said if len(said) <= SENTENCE_MAX else ""), len(text)


def _list(conn: sqlite3.Connection, session_id: str, after: Optional[str]) -> Past:
    key = ("", 0)                                               # before every message
    if after:
        ref = after.removeprefix(MSG_REF)
        ids = _starting(conn, "id", ref)
        at = _place(conn, ids[0]) if len(ids) == 1 else None
        if at is None or at["session_id"] != session_id:
            return Past(problem=f"--after {after}: that is not one message of this session")
        key = (at["created_at"], at["rowid"])
    listed: list[dict] = []
    used, more = 0, False
    for row in SessionRecall._walk(conn, session_id, key, back=False, role="user"):
        said = _first_said(row["content"])
        if said is None:
            continue
        used += len(said[0])
        if len(listed) == PAGE_MESSAGES or used > PAGE_CHARS:
            more = True
            break
        listed.append({"id": MSG_REF + row["id"], "role": row["role"], "created_at": row["created_at"],
                       "sentence": said[0] or None, "length": said[1]})
    _mark_person(conn, listed)
    return Past(session={"id": SESSION_REF + session_id, "session_id": session_id,
                         "title": _title(conn, session_id), "messages": listed,
                         "next": listed[-1]["id"] if more else None})


def read_past(db_path: Path, ref: str, *, around: int = 0, after: Optional[str] = None) -> Past:
    """What *ref* names (see the module docstring); an empty ``Past`` when nothing does.
    Raises ``sqlite3.Error`` when the database cannot be read: that is not "not found"."""
    if not Path(db_path).is_file():
        return Past()
    kinds = [(MSG_REF, "id"), (SESSION_REF, "session_id")]
    named = [k for k in kinds if ref.startswith(k[0])]
    with contextlib.closing(read_only(db_path)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("BEGIN")                                   # one snapshot for every read
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'messages'").fetchone():
            return Past()                                       # a store no chat was ever in
        for prefix, column in named or reversed(kinds):         # a bare id: a session's first
            ids = _starting(conn, column, ref.removeprefix(prefix).strip())
            if len(ids) > 1:
                return Past(several=[prefix + i for i in ids])
            if ids and column == "id":
                return _open(conn, ids[0], max(0, min(around, AROUND_MAX)))
            if ids:
                return _list(conn, ids[0], after)
    return Past()
