"""Where each chat of a list stopped, and what it made (All Chats).

``session_summaries(ids)`` answers for the rows on screen, per chat:

- ``conclusion``: the first sentence that says something (core/message_sentences) of the
  last assistant message that has text, looked for among the chat's last
  ``LOOK_BACK`` delivered messages. No model is asked. None when there is none: that last
  text only says "Done", or nothing was answered yet. An earlier answer is never shown
  instead: it is not where the chat stopped.
- ``outputs``: the files the chat's own record names (core/session_outputs) that the
  workspace catalog calls deliverables and that still exist, newest first, at most
  ``MAX_OUTPUTS``; ``outputs_total`` counts all of them. ``title`` is what the document calls
  itself (core/file_title), else its file name.

A chat that is not in the session list is left out, as is, for an agent that answers somebody
other than the owner in a channel (``Caller.restricted``), every chat but its own.

Everything blocks (SQLite, small files, one git call), so it runs in one go on the ``nav``
pool, on a read-only connection of its own. The messages come off
``idx_messages_session_created`` newest first and reading stops at the answer.

@exports session_summaries, readable_by, MAX_IDS, MAX_OUTPUTS, LOOK_BACK
"""
from __future__ import annotations

import contextlib
import logging
import os
import sqlite3
from pathlib import Path
from typing import Optional, Sequence

from core import executors
from core.caller_identity import Caller
from core.message_sentences import first_statement, own_text

logger = logging.getLogger(__name__)

MAX_IDS = 40
LOOK_BACK = 30
MAX_OUTPUTS = 20

#: the recorded kinds a deliverable can have: the others are source files and files outside
#: the workspace (core/session_outputs)
_KINDS = frozenset({"content", "knowledge"})

#: the content is read only for an assistant's row: a tool result can be megabytes
_LAST_MESSAGES = """
    SELECT CASE WHEN role = 'assistant' THEN content END
    FROM messages INDEXED BY idx_messages_session_created
    WHERE session_id = ? AND (sent IS NULL OR sent != 0)
    ORDER BY created_at DESC, rowid DESC
    LIMIT ?"""


def _conclusion(conn: sqlite3.Connection, session_id: str) -> Optional[str]:
    for (content,) in conn.execute(_LAST_MESSAGES, (session_id, LOOK_BACK)):
        text = own_text(content) if content else ""
        if text:
            return first_statement(text)
    return None


def _outputs(ids: Sequence[str], workspace: Optional[str]) -> dict[str, list[tuple[str, str]]]:
    """``{session id: [(workspace path, absolute path)]}``, newest first."""
    if not workspace:
        return {}
    from core import session_outputs
    from core.product_registry import ProductRegistry, Role, derive_role
    root = os.path.realpath(workspace)
    wanted = Role.DELIVERABLES.value
    named: dict[str, list[tuple[str, str]]] = {}
    for sid in ids:
        for row in session_outputs.read(sid)["rows"]:
            if row.get("deleted") or row.get("kind") not in _KINDS:
                continue
            full = os.path.realpath(row["absolutePath"])
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            # the path decides the role; the catalog below also knows what git ignores
            if not rel.startswith("../") and derive_role(rel, None) == Role.DELIVERABLES:
                named.setdefault(sid, []).append((rel, full))
    facts = ProductRegistry(root).lookup(sorted({full for rows in named.values() for _rel, full in rows})) if named else {}
    return {sid: [(rel, full) for rel, full in rows
                  if facts[full]["product"] and facts[full]["role"] == wanted and os.path.isfile(full)]
            for sid, rows in named.items()}


def _read(ids: list[str], db_path: Path, workspace: Optional[str]) -> dict[str, dict]:
    from core.file_title import title_of
    with contextlib.closing(sqlite3.connect(f"{Path(db_path).resolve().as_uri()}?mode=ro", uri=True)) as conn:
        conn.execute("PRAGMA busy_timeout=5000")
        known = {r[0] for r in conn.execute(
            f"SELECT id FROM sessions WHERE id IN ({','.join('?' * len(ids))})", ids)}
        said = {sid: _conclusion(conn, sid) for sid in ids if sid in known}
    try:
        made = _outputs(list(said), workspace)
    except Exception:  # noqa: BLE001 — a catalog that cannot be read hides what was made, not where the chat stopped
        logger.warning("session_summaries: outputs could not be read", exc_info=True)
        made = {}
    return {sid: {
        "conclusion": text,
        "outputs": [{"path": rel, "title": title_of(full) or os.path.basename(rel)}
                    for rel, full in made.get(sid, ())[:MAX_OUTPUTS]],
        "outputs_total": len(made.get(sid, ())),
    } for sid, text in said.items()}


def readable_by(caller: Caller, session_id: str) -> bool:
    """May what was said in this chat be shown to *caller*? To everybody the session list is
    shown to, but a channel agent that answers somebody other than the owner: only its own."""
    return not caller.restricted or caller.id == session_id


async def session_summaries(session_ids: Sequence[str], caller: Caller) -> dict[str, dict]:
    """``{session id: {conclusion, outputs, outputs_total}}`` (see the module docstring)."""
    from core.project_registry import get_swarmws
    from database import db
    ids = [sid for sid in dict.fromkeys(session_ids) if readable_by(caller, sid)][:MAX_IDS]
    if not ids:
        return {}
    try:
        workspace: Optional[str] = str(get_swarmws())
    except Exception as exc:  # noqa: BLE001 — no workspace: nothing was made in it
        logger.debug("session_summaries: no workspace: %s", exc)
        workspace = None
    return await executors.run_nav(_read, ids, db.db_path, workspace)
