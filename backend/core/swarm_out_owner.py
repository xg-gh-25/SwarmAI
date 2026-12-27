"""The session that answers for a dispatched run, looked at from outside it (design
docs/design/2026-12-27-hive-run-popup.md §3.1, §3.2).

- ``view(dispatch_id, router)``: what the run's pop-up says about it (``GET
  /api/swarm-out/runs/{id}/owner``, asked every few seconds while the pop-up is open): who
  it is, whether it works or waits for the person, the last thing it said, and whether
  SwarmAI moved the run to it. From the runs snapshot, the owners file, the session router
  and one bounded query of the session table; no Hive is asked, the dispatch log is not
  read. None when no session answers for the run or it no longer exists.
- ``last_message_at(session)``: when the last message of the session was written, for the
  wake that decides whether a session has stopped moving (core/swarm_out_wake).

``said`` is the last text of the session's own replies: never its thinking, a tool's input
or output, or a sub-agent's text. It may be about other work, so the pop-up quotes it as
what the session said, not as the run's progress.

A session table that cannot be read is never "no session" nor "nothing was said":
``view`` raises OwnerUnreadable and ``last_message_at`` answers None.

The messages table keeps naive local time (``datetime.now().isoformat()``).
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

MAX_SAID_CHARS = 200
#: the session's newest assistant rows looked through for a text (a row is one event of a
#: turn, most of them tool calls); none among them: nothing is quoted
SAID_ROWS = 60


class OwnerUnreadable(RuntimeError):
    """The session table cannot be read now."""


def _db() -> sqlite3.Connection:
    from config import get_app_data_dir
    return sqlite3.connect(f"file:{Path(get_app_data_dir()) / 'data.db'}?mode=ro", uri=True, timeout=5.0)


def last_message_at(session: str) -> Optional[float]:
    """When the last message of *session* was written (epoch seconds; 0.0: it has none), or
    None when that cannot be known: an unreadable table, a session it does not hold, a time
    that is not one. From the (session_id, created_at) index: no message is read."""
    try:
        with contextlib.closing(_db()) as conn:
            row = conn.execute("SELECT (SELECT MAX(created_at) FROM messages WHERE session_id = s.id) "
                               "FROM sessions s WHERE s.id = ?", (session,)).fetchone()
        if row is None:
            return None
        return datetime.fromisoformat(row[0]).timestamp() if row[0] else 0.0
    except (OSError, sqlite3.Error, ValueError, TypeError, OverflowError) as exc:
        logger.warning("swarm_out_owner: the last message of %s could not be read (%s)", str(session)[:8],
                       type(exc).__name__)
        return None


def _last_text(content: Any) -> Optional[str]:
    """The first line of the last text block of one assistant row, or None."""
    try:
        blocks = json.loads(content) if isinstance(content, str) else None
    except ValueError:
        return None
    for b in reversed(blocks if isinstance(blocks, list) else []):
        if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str) \
                and not b.get("parent_tool_use_id"):
            line = next((ln.strip() for ln in b["text"].splitlines() if ln.strip()), None)
            if line:
                return line[:MAX_SAID_CHARS]
    return None


def _utc(created_at: Any) -> Optional[str]:
    try:
        return datetime.fromisoformat(created_at).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, TypeError, OverflowError):
        return None


def _session(session: str) -> Optional[dict[str, Any]]:
    """``{title, said, said_at}`` of *session*, None when the table does not hold it. One
    query, its rows read newest first off the (session_id, created_at) index and only as
    far as the first text (``+m.role``: never the role index, which would sort them all)."""
    try:
        with contextlib.closing(_db()) as conn:
            rows = conn.execute(
                "SELECT s.title, m.content, m.created_at FROM sessions s "
                "LEFT JOIN messages m ON m.session_id = s.id AND +m.role = 'assistant' "
                "WHERE s.id = ? ORDER BY m.created_at DESC, m.rowid DESC LIMIT ?", (session, SAID_ROWS))
            out: Optional[dict[str, Any]] = None
            for title, content, at in rows:
                out = out or {"title": title or None, "said": None, "said_at": None}
                said = _last_text(content)
                if said:
                    out.update(said=said, said_at=_utc(at))
                    break
            return out
    except (OSError, sqlite3.Error) as exc:
        raise OwnerUnreadable(type(exc).__name__) from exc


def _known(dispatch_id: str) -> Optional[dict[str, Any]]:
    from core import swarm_hub, swarm_out, swarm_run
    row = next((r for r in (swarm_out.snapshot() or {}).get("runs") or []
                if isinstance(r, dict) and r.get("dispatch_id") == dispatch_id), None)
    owner = swarm_run.owner_of(row)
    found = _session(owner) if owner else None
    if not owner or found is None:
        return None
    took = swarm_run.handed_over(dispatch_id)
    return {"session_id": owner, "title": found["title"], "hub": swarm_hub.is_hub(owner), "busy": False,
            "waiting_input": False, "said": found["said"], "said_at": found["said_at"],
            "handed_over": {"at": took.get("at"), "from_session": took["from"]} if took else None}


def works_behind(router: Any, session: str) -> bool:
    """The session has background work (a command, a sub-agent, a turn about to start) while
    no turn is open."""
    return getattr(router.get_unit(session), "has_background_work", False) is True


async def view(dispatch_id: str, router: Any) -> Optional[dict[str, Any]]:
    """The owner of the run as the pop-up shows it (module doc). *router*: the session
    router, None before it is up."""
    from core.session_unit import SessionState
    out = await asyncio.to_thread(_known, dispatch_id)
    if out is not None and router is not None:
        sid = out["session_id"]
        # a session that waits for the person counts as busy too (``is_busy``), so it is said apart
        out["busy"] = router.is_busy(sid) is True or works_behind(router, sid)
        out["waiting_input"] = getattr(router.get_unit(sid), "state", None) == SessionState.WAITING_INPUT
    return out
