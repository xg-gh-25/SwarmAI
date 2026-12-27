"""swarm_hub — the Swarm Out session, as the backend names it.

The Swarm Out tab's session is the one conversation where Swarm dispatches and manages
work (desktop ``pages/chat/swarmOut.ts``). The backend puts work into it by itself: a ToDo
the person dispatched (core/todo_handoff), Swarm's own Needs You items
(core/attention_auto) and the work a scheduled job hands in (core/job_message). This module is how the backend finds that session without the
frontend naming it, and how it starts one when the tab has none.

Which session (``find``):

- The Swarm Out tab's session, read from ``open_tabs.json`` (the frontend writes it on
  every tab change; routers/settings, the person's only), when the session table knows it
  (``_known``). That session was started in the Swarm Out tab or adopted by it: the tab is
  never where History or a job lands a session (desktop pages/chat/swarmOut.ts), so the
  person-only file is the guard, and ``_known`` adds what the table can tell (not another
  person's session, not the session a channel conversation uses now). The record below
  then follows it (``shown``), so a later "New session" in the tab reads as a reset: the
  old session is never used again.
- Else the session this module started (``HUB_FILE``) while the tab had none, as long as
  no tab has shown it: the tab adopts it (``GET /api/swarm-out/hub`` names it, ``POST
  /api/swarm-out/hub/adopt`` claims it; desktop ``pages/chat/swarmHub.ts``) and then
  shows its turns live, approvals and questions included.
- Else none: ``send`` starts a new session and records it, not yet shown.

A started hub counts as owned (``owned``, read by ``routers/settings.owned_session_ids``),
so the orphan reaper and eviction treat it like a tab's session while no tab has it yet.

Sending (``send_message``): one ``system`` message (its words are the system's, not the
person's: CDF provenance), sent with ``steer=False``: a session busy with a turn queues it
(session_router pending messages, drained when the turn ends), it is never written into
the running turn. The caller's ``client_id`` makes a retry the router's duplicate. It
returns once the router owns the message: the ``accepted`` receipt says so, not an error
code (a ``SESSION_BUSY`` after it is the queue's reply).

State: ``HUB_FILE`` in the app data dir, ``{"session_id", "shown", "at"}``, written only
here, under one lock.

Public: ``SWARM_OUT_TAB_ID``, ``HUB_FILE``, ``ACCEPT_WAIT_S``, ``HubSendError``,
``tab_session``, ``find``, ``is_hub``, ``pending``, ``adopt``, ``owned``, ``target``,
``send_message``, ``system_row``, ``send``.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

#: the Swarm Out tab's id in open_tabs.json (desktop pages/chat/swarmOut.ts
#: SWARM_OUT_TAB_ID; tests/test_swarm_hub pins the two equal)
SWARM_OUT_TAB_ID = "swarm-out"
HUB_FILE = "swarm_hub.json"
#: how long a sender waits for the router to own the message (sent or queued); the turn
#: itself is read to its end in a task of its own
ACCEPT_WAIT_S = 20.0
_MAX_ID = 80

_lock = threading.Lock()
_DRAINS: "set[asyncio.Task]" = set()


class HubSendError(RuntimeError):
    """The session did not take the message in time; nothing of the caller's was recorded."""


def _app_dir() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir())


def _session_id(value: Any) -> Optional[str]:
    return value if isinstance(value, str) and 0 < len(value) <= _MAX_ID else None


def _load() -> dict:
    try:
        data = json.loads((_app_dir() / HUB_FILE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        logger.warning("swarm_hub: %s unreadable (%s); no started hub", HUB_FILE, type(exc).__name__)
        return {}
    return data if isinstance(data, dict) else {}


def _save(record: dict) -> None:
    path = _app_dir() / HUB_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".swarm_hub.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _record(session_id: str, shown: bool) -> dict:
    return {"session_id": session_id, "shown": shown, "at": datetime.now(timezone.utc).isoformat()}


def _known(session_id: str) -> bool:
    """The session table holds *session_id*, not as another person's (``user_id``) and not
    as the session a channel conversation uses now (a ``channel_sessions`` row; a channel
    session records no ``user_id``). A session a channel conversation used before it moved
    to a new one has no such row and is not told apart: what keeps one out of the Swarm Out
    tab is that only the person writes ``open_tabs.json`` and the tab never takes a session
    from History (module docstring). A database that cannot be read is no: nothing is sent
    to a session that cannot be checked."""
    from core.attention_authority import session_person
    exists, person = session_person(session_id)
    return exists and person == "" and _channel_free(session_id)


def _channel_free(session_id: str) -> bool:
    """No channel conversation (Slack, mail, ...) uses *session_id* now."""
    import sqlite3
    db_path = _app_dir() / "data.db"
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
        try:
            row = conn.execute("SELECT 1 FROM channel_sessions WHERE session_id = ? LIMIT 1",
                               (session_id,)).fetchone()
        finally:
            conn.close()
    except (OSError, sqlite3.Error):
        return False
    return row is None


def tab_session() -> Optional[str]:
    """The Swarm Out tab's session in ``open_tabs.json``, or None (no file, no tab, no
    session yet, or a file that cannot be read)."""
    try:
        data = json.loads((_app_dir() / "open_tabs.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    tabs = data.get("tabs") if isinstance(data, dict) else None
    for tab in tabs if isinstance(tabs, list) else ():
        if isinstance(tab, dict) and tab.get("id") == SWARM_OUT_TAB_ID:
            return _session_id(tab.get("sessionId"))
    return None


def find() -> Optional[str]:
    """The Swarm Out session the backend sends to now, or None when there is none yet
    (module docstring). Seeing the tab's session records it as shown."""
    tab = tab_session()
    with _lock:
        if tab and _known(tab):
            rec = _load()
            if rec.get("session_id") != tab or rec.get("shown") is not True:
                _save(_record(tab, True))
            return tab
        return pending()


def pending() -> Optional[str]:
    """The session this module started that no tab has shown yet, when the session table
    knows it; else None. What the Swarm Out tab adopts when it has no session."""
    rec = _load()
    sid = _session_id(rec.get("session_id"))
    if sid and rec.get("shown") is not True and _known(sid):
        return sid
    return None


def adopt(session_id: str) -> bool:
    """The Swarm Out tab takes the started session *session_id*: it is shown from now on.
    False (nothing changed) when it is not the session waiting to be shown."""
    with _lock:
        if not session_id or pending() != session_id:
            return False
        _save(_record(session_id, True))
        return True


def owned() -> Optional[str]:
    """The session this module started and no tab has shown yet, read without the session
    table (``routers/settings.owned_session_ids`` reads it: such a session is no orphan)."""
    rec = _load()
    sid = _session_id(rec.get("session_id"))
    return sid if sid and rec.get("shown") is not True else None


def is_hub(session_id: str) -> bool:
    """*session_id* is the Swarm Out session now, for a view that asks often: the same
    answer as ``find`` for a session the caller knows to exist, from the two small files
    alone (no session table, nothing recorded)."""
    return bool(session_id) and session_id == (tab_session() or owned())


def _find_with_target() -> "tuple[Optional[str], str]":
    """``find()`` and the target key it stands for (``target``), from one read."""
    sid = find()
    if sid:
        return sid, sid
    return None, "new-after:" + (_session_id(_load().get("session_id")) or "")


def target() -> str:
    """Where a send would go now, as a key for a sender's idempotent client id: the Swarm
    Out session (``find``), else ``new-after:<the session last recorded>``, which changes
    with every session this module starts. The same text with the same target is one send;
    after the tab's New session it is a new one. ``send`` takes a client id built from it
    (``client_id`` as a callable), so the key and the destination come from one read."""
    return _find_with_target()[1]


async def send_message(router: Any, session_id: Optional[str], text: str, *,
                       client_id: str, label: str,
                       wait: Optional[float] = None, agent_id: str = "default",
                       row_metadata: Optional[dict[str, Any]] = None,
                       started: Optional[asyncio.Event] = None,
                       ended: Optional[asyncio.Event] = None) -> dict[str, Any]:
    """Send *text* into *session_id* (None: a new session) as one system message, never
    steered into a running turn. Returns the router's ``accepted`` receipt (``sessionId``,
    ``queued``) once it owns the message; raises HubSendError when it does not within
    *wait* seconds (default ACCEPT_WAIT_S; the send may still be taken later: a retry
    with the same *client_id* is then the router's duplicate). The turn is read to its
    end in a task of its own.

    *row_metadata* goes on the message's row (session_router ``user_row_metadata``).
    *started* is set once the turn runs (its process is up), *ended* once it is over;
    both are set when the send ends any other way, so a caller can wait for either
    (core/restart_continue: one continuation after another)."""
    accepted = asyncio.Event()
    receipt: dict[str, Any] = {}

    async def drain() -> None:
        try:
            # skills and MCPs on: the send may be what spawns the session's process, and
            # the Swarm Out session needs s_swarm-out (the prewarm path spawns the same way)
            extra = {"row_metadata": row_metadata} if row_metadata is not None else {}
            gen = router.run_conversation(agent_id=agent_id, user_message=text,
                                          session_id=session_id, client_id=client_id,
                                          enable_skills=True, enable_mcp=True,
                                          input_origin="system", steer=False, **extra)
            async with contextlib.aclosing(gen) as events:
                async for ev in events:
                    if isinstance(ev, dict) and ev.get("type") == "accepted" and not accepted.is_set():
                        receipt.update(ev)
                        accepted.set()
                    if started is not None and isinstance(ev, dict) and ev.get("type") == "session_start":
                        started.set()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 — reported to the caller as not taken
            logger.warning("swarm_hub: sending %s to %s failed (%s)", label,
                           (session_id or "a new session")[:8], type(exc).__name__)
        finally:
            for ev_ in (started, ended):
                if ev_ is not None:
                    ev_.set()

    task = asyncio.create_task(drain(), name=f"swarm-hub-{label}"[:60])
    _DRAINS.add(task)
    task.add_done_callback(_DRAINS.discard)
    got = asyncio.ensure_future(accepted.wait())
    try:
        await asyncio.wait({got, task}, timeout=ACCEPT_WAIT_S if wait is None else wait,
                           return_when=asyncio.FIRST_COMPLETED)
    finally:
        got.cancel()
    if not accepted.is_set():
        raise HubSendError("the Swarm Out session did not take the message")
    return receipt


#: the kinds of ``system_row``: a piece of work of its own, unlike a wake about dispatched
#: runs, so a turn it started is continued after a restart (core/restart_continue)
OWN_WORK_KINDS = ("needs_you", "job")


def is_own_work(metadata: Any) -> bool:
    """*metadata* is a row's of ``system_row``."""
    wake = metadata.get("wake") if isinstance(metadata, dict) and metadata.get("origin") == "wake" else None
    return isinstance(wake, dict) and wake.get("kind") in OWN_WORK_KINDS


def system_row(kind: str, title: str) -> dict[str, Any]:
    """The row metadata of work the backend puts into the session by itself: the chat then
    shows it as one system line naming *title*, not as a message the person typed (desktop
    WakeLine; the same mark a Swarm Out wake carries). *kind*: ``needs_you`` or ``job``."""
    return {"origin": "wake", "wake": {"kind": kind, "dispatches": [
        {"id": "", "title": " ".join(str(title or "").split())[:120], "stage": None}]}}


async def send(router: Any, text: str, *, client_id: "str | Callable[[str], str]",
               label: str, row_metadata: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Send *text* to the Swarm Out session (``find``), starting one when there is none
    and recording it as the hub not yet shown. Returns ``{"session_id", "queued",
    "started", "duplicate"}``; raises HubSendError as ``send_message`` does. *client_id*
    is the send's id, or a callable that builds it from the ``target`` of the same read
    that picks the session. A *client_id*
    the router took before (``duplicate``) is answered with the session that first send
    went to. With no hub now, that session is recorded as the hub only when the record
    does not name it already (the first send was not taken in time, so it was never
    recorded); a session the record names is one the tab showed and left, never used
    again. The file and session-table reads run in a worker thread, never on the event
    loop. *row_metadata*: see ``system_row``."""
    sid, where = await asyncio.to_thread(_find_with_target)
    cid = client_id(where) if callable(client_id) else client_id
    receipt = await send_message(router, sid, text, client_id=cid, label=label,
                                 row_metadata=row_metadata)
    got = _session_id(receipt.get("sessionId")) or sid
    if not got:
        raise HubSendError("the router took the message but named no session")
    duplicate = receipt.get("duplicate") is True
    started = False
    if sid is None:
        def keep() -> bool:
            with _lock:
                if duplicate and _session_id(_load().get("session_id")) == got:
                    return False
                _save(_record(got, False))
                return True
        started = await asyncio.to_thread(keep)
        if started:
            logger.info("swarm_hub: started the Swarm Out session %s", got[:8])
    return {"session_id": got, "queued": receipt.get("queued") is True, "started": started,
            "duplicate": duplicate}
