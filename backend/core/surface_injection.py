"""Whose file is it: attribution of what a program wrote, and its way to that chat.

WHY THIS EXISTS
---------------
Layer-1 (streaming_orchestrator._build_file_write_events) emits ``file_changed`` for the
files a tool call NAMES (Write/Edit, a redirect, ``cp``). A file written by a program the
command starts (python, node, ffmpeg), or by a background sub-agent between turns, is named
nowhere there. Layer-2 is a daemon filesystem watcher (workspace_surface_watcher.py) that
catches those writes, and has no chat of its own. This module decides which chat such a file
belongs to, records it for that chat (core/session_outputs, the one record its Canvas reads,
live, reloaded or restarted) and hands the event to the chat's open SSE stream, if it has one.

THE ATTRIBUTION RULE (never by time alone)
------------------------------------------
A watcher event carries no writer identity (the kernel gives path + event only). Guessing by
wall clock which tab a write belongs to once showed one tab's files in another. So a chat is a
candidate only through a call of its own that RAN WHEN THE FILE CHANGED (core/open_commands:
sub-agents and background commands included; a file's own time is compared, so neither a slow
batch nor a Stop loses the call), and then (``owners``):

1. BY FOLDER. A candidate matches when its Bash command names, or cds into, a folder that
   holds the file and is a real place of work (``_place_of_work``), or when its file tool
   writes exactly this file. A named file stands for its folder; a program that only reads
   (``ls``, ``cat``) names nothing. The writer itself wins, then the deepest folder. A tie
   goes to NOBODY, and so does a file whose best match only came near the change (its frame
   may have been late): such a call can cast doubt, never win. A channel session takes part
   and gets nothing: its file must not land in a chat that works above it.
2. ONE STREAMING CHAT, only when no candidate matched by folder: exactly ONE non-channel
   session was STREAMING with an in-flight tool when the batch arrived
   (``resolve_sole_streaming_session``), and no other session, streaming or not, ran a
   call that can have written the file (a command that does not only read, an MCP tool).
   Else the file is dropped.

What this leaves open (a tie, a command that names no folder), the chat whose final answer
names the file still gets (core/answer_outputs), also when another chat's deeper folder won:
such a row is ``unproven``.

Residual, narrow and known: a chat whose program works in a folder but did not write the file
gets it when the real writer named no folder, or one further up. Losing a row is strictly
better than showing it in the wrong tab, so everything else that is unclear is dropped.

DESIGN
------
- ``_QUEUES``: module-level ``{session_id: asyncio.Queue}``. The SSE handler
  (chat.py message_generator) registers its session's queue on turn start and
  unregisters in a ``finally`` (so a cancelled/crashed turn never leaks a queue).
- ``arrival`` (on the loop, when the batch arrives, before anything is awaited): the
  sessions as they are then. ``owners`` (off the loop: it asks the disk) decides each file.
- ``publish_file_event``: the sole streaming session of a router, or of an ``Arrival``, then
  ``deliver``.
- ``deliver``: records the event when it is marked ``product`` (what the product rule leaves
  out takes no row), then enqueues it if the session has a registered queue (non-blocking).
  Returns the count enqueued (0 or 1) — never raises (a surfacing failure must never crash a
  turn or the watcher). A chat with no queue (between turns, or a turn that has no chat POST)
  shows the row with its next Canvas refresh, at the latest when a turn ends.
- ``drain_nowait``: the SSE handler drains all pending events between SDK messages.

All functions are deterministic given the router, the registry and the disk — unit-testable
without watchfiles or a live SSE stream.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from core.open_commands import SLACK_S

logger = logging.getLogger(__name__)

# session_id → queue of file_changed event dicts awaiting injection into that
# session's live SSE stream. Module-level (process-global) by design: the watcher
# task and the SSE handlers live in the same daemon event loop.
_QUEUES: dict[str, "asyncio.Queue[dict]"] = {}

# Bound each queue so a pathological burst can't grow memory without limit. A
# full queue drops the oldest-unread (the surface is best-effort, not a ledger).
_MAX_QUEUE = 256

# Latch so the "surfacing is disabled" warning is emitted once per process rather
# than once per file event (see resolve_sole_streaming_session's import guard).
_WARNED_SESSION_STATE_IMPORT: set[bool] = set()


def register(session_id: str) -> "asyncio.Queue[dict]":
    """Register (or return the existing) injection queue for a session.

    Called by the SSE handler at turn start. Idempotent — a re-register returns
    the same queue so an in-flight event is not lost across a re-entrant call.
    """
    q = _QUEUES.get(session_id)
    if q is None:
        q = asyncio.Queue(maxsize=_MAX_QUEUE)
        _QUEUES[session_id] = q
    return q


def unregister(session_id: str) -> None:
    """Drop a session's injection queue. Called in the SSE handler's ``finally``
    (fires on normal completion AND on CancelledError) — so a dropped/crashed
    turn can never leak a queue. Safe to call for an unregistered id."""
    _QUEUES.pop(session_id, None)


def drain_nowait(session_id: str) -> list[dict]:
    """Return all currently-queued events for a session, emptying the queue.

    Non-blocking: the SSE handler calls this between SDK messages to interleave
    watcher events into the live stream. Returns [] if no queue or nothing
    pending."""
    q = _QUEUES.get(session_id)
    if q is None:
        return []
    out: list[dict] = []
    while True:
        try:
            out.append(q.get_nowait())
        except asyncio.QueueEmpty:
            break
    return out


#: the owner of a file two chats have the same claim to, a channel session made, or a chat
#: other than the streaming one may have made
NOBODY = ""


@dataclass(frozen=True)
class Owner:
    """Whose a file is: ``session`` (``NOBODY``; None: no folder tells, rule 2 decides), and
    every session that matched it by folder or as its writer."""
    session: Optional[str]
    claimed_by: frozenset[str] = frozenset()
    #: its own file tool wrote it, or no other session matched
    certain: bool = False


@dataclass
class _Session:
    """A session as it was when a batch arrived (what the rules read of a SessionUnit)."""
    session_id: str
    state: Any
    is_channel_session: bool
    open_tools: bool
    calls: list

    def has_open_tools(self) -> bool:
        return self.open_tools


@dataclass
class Arrival:
    """The sessions when a batch arrived; it answers ``list_units`` like the router."""
    sessions: list[_Session] = field(default_factory=list)
    taken_at: float = field(default_factory=time.time)

    def list_units(self) -> list[_Session]:
        return self.sessions


def _router(router: Any = None) -> Any:
    if router is None:
        from core import session_registry
        router = getattr(session_registry, "session_router", None)
    return router


def arrival(router: Any = None) -> Arrival:
    """Every session as it is now. On the event loop, before anything is awaited: a turn may
    end while the batch is judged."""
    out = Arrival()
    try:
        router = _router(router)
        for u in router.list_units() if router is not None else ():
            has_open, calls = getattr(u, "has_open_tools", None), getattr(u, "open_commands", None)
            out.sessions.append(_Session(
                u.session_id, getattr(u, "state", None), bool(getattr(u, "is_channel_session", False)),
                bool(callable(has_open) and has_open()), calls.recent() if calls is not None else []))
    except Exception as exc:  # noqa: BLE001 — not knowing who works, nobody is given a file
        logger.warning("surface_injection: the sessions could not be read: %s", exc)
        return Arrival()
    return out


def _place_of_work(folder: str, root: str) -> bool:
    """A folder of the workspace deep enough to be one piece of work: not the root, not
    ``Projects/<name>``, ``Knowledge`` or ``Knowledge/<folder>``, which chats share."""
    parts = os.path.relpath(folder, root).split(os.sep)
    if parts[0] in (os.curdir, os.pardir):
        return False
    return len(parts) > (2 if parts[0] in ("Projects", "Knowledge") else 0)


def _claim(call: Any, path: str, root: str, folders: dict[str, str]) -> int:
    """How specific *call*'s claim to the file at *path* (real) is; 0: none. *folders*: the
    folder each named path stands for, "" for none (looked up once per batch)."""
    if call.path:
        mine = os.path.realpath(os.path.join(root, os.path.expanduser(call.path)))
        return len(Path(path).parts) + 1 if mine == path else 0     # the writer itself
    if not call.command:
        return 0
    if call.named is None:
        from core.file_change_classifier import bash_only_reads, parse_bash_named_paths
        call.only_reads = bash_only_reads(call.command)
        call.named = parse_bash_named_paths(call.command, root, os.path.expanduser("~"))
    best = 0
    for named in call.named:
        if named not in folders:
            real = os.path.realpath(named)
            real = real if os.path.isdir(real) else os.path.dirname(real) if os.path.isfile(real) else ""
            folders[named] = real if real and _place_of_work(real, root) else ""
        folder = folders[named]
        if folder and path.startswith(folder + os.sep):
            best = max(best, len(Path(folder).parts))
    return best


def owners(paths: list[str], at: Arrival, root: str) -> list[Owner]:
    """Whose each file of *paths* (real) is, by the sessions as they were *at* its batch's
    arrival (module doc). A file that changed again since is NOBODY's now: the next batch has
    it, with the sessions of then. *root*: the workspace's real path. Blocking."""
    folders: dict[str, str] = {}
    sole = resolve_sole_streaming_session(at)
    out: list[Owner] = []
    for path in paths:
        try:
            st = os.stat(path)
        except OSError:
            out.append(Owner(NOBODY))
            continue
        # a file moved or copied into place keeps an older mtime: its ctime says when
        changed = max(st.st_mtime, st.st_ctime)
        ran: dict[str, int] = {}         # session -> its best claim by a call that ran then
        near: dict[str, int] = {}        # the same by one that only came near
        others = False
        for s in at.sessions:
            for c in s.calls:
                if not c.ran_at(changed, SLACK_S):
                    continue
                kind, claim = ran if c.ran_at(changed) else near, _claim(c, path, root, folders)
                if claim:
                    kind[s.session_id] = max(claim, kind.get(s.session_id, 0))
                others = others or (s.session_id != sole and c.may_write_elsewhere)
        claimed_by = frozenset(ran) | frozenset(near)
        best = max(ran.values(), default=0)
        first = [sid for sid, claim in ran.items() if claim == best]
        doubt = any(claim >= best for sid, claim in near.items() if sid not in first)
        if changed > at.taken_at:
            out.append(Owner(NOBODY, claimed_by))
        elif not claimed_by:
            out.append(Owner(NOBODY if others else None))
        elif len(first) != 1 or doubt or any(s.is_channel_session for s in at.sessions if s.session_id == first[0]):
            out.append(Owner(NOBODY, claimed_by))
        else:
            writer = best > len(Path(path).parts)
            out.append(Owner(first[0], claimed_by, certain=writer or len(claimed_by) == 1))
    return out


def resolve_sole_streaming_session(router: Any) -> Optional[str]:
    """Return the session_id of the ONE eligible STREAMING session, else None.

    Two conditions (both required): exactly one non-channel unit is STREAMING
    AND that unit has an in-flight tool (unit.has_open_tools()). 0 or 2+ streaming
    → None (never guess between tabs — prevents simultaneous ambiguity, though a
    narrow ~2s time-shift residual remains; see module docstring). Idle-tool sole
    streaming → None (in-flight gate — a background write is not mis-attributed).
    Reads ``unit.state``/``unit.is_channel_session``/``unit.session_id``/
    ``unit.has_open_tools()``. Fail-safe: any error → None (do not surface).
    """
    # Import here (not module-top) to avoid a heavy import at daemon boot and to
    # keep this module unit-testable with a fake router.
    try:
        from core.session_unit import SessionState
    except Exception as exc:  # pragma: no cover - import guard
        # WARNING, not debug: this import either always works or always fails, so a
        # failure here does not degrade surfacing — it disables the feature ENTIRELY for
        # the life of the process while every call returns the same legitimate-looking
        # "no sole streaming session". Warn ONCE so a total outage is visible without
        # emitting a line per file event.
        if not _WARNED_SESSION_STATE_IMPORT:
            _WARNED_SESSION_STATE_IMPORT.add(True)
            logger.warning(
                "SessionState import failed; file-event surfacing is disabled for this "
                "process: %s", exc)
        return None

    try:
        streaming = [
            u for u in router.list_units()
            if getattr(u, "state", None) == SessionState.STREAMING
            and not getattr(u, "is_channel_session", False)
        ]
    except Exception as exc:  # pragma: no cover - defensive
        logger.debug("resolve_sole_streaming_session failed: %s", exc)
        return None

    if len(streaming) != 1:
        return None
    unit = streaming[0]
    # In-flight gate (run_bfbbe0fd): only surface LIVE while the sole streaming
    # session is running a tool — so a background-job write during an idle-tool
    # chat is not mis-attributed. A sub-agent write is covered because the
    # parent's Agent-tool stays open across the whole sub-agent run. Fail-safe:
    # a missing accessor reads as "no open tool" → do not surface.
    has_open = getattr(unit, "has_open_tools", None)
    if not callable(has_open) or not has_open():
        return None
    return getattr(unit, "session_id", None)


def publish_file_event(event: dict, router: Any = None) -> int:
    """Deliver a file_changed event no folder tells the owner of to the sole streaming
    session (rule 2). Returns what ``deliver`` returns, 0 when there is none. NEVER raises."""
    try:
        router = _router(router)
        session_id = resolve_sole_streaming_session(router) if router is not None else None
        return 0 if session_id is None else deliver(session_id, event)
    except Exception as exc:  # pragma: no cover - defensive
        logger.debug("publish_file_event failed: %s", exc)
        return 0


def deliver(session_id: str, event: dict) -> int:
    """Give *event* to *session_id*: into its Canvas record when it is a ``product``, and
    onto its live stream. Returns the number of queues it was put on (0 or 1). NEVER raises.

    The record is SUBMITTED before the event is enqueued, so a refresh the client sends on
    the event is queued behind the write (session_outputs' ordering contract)."""
    try:
        if event.get("product"):
            from core import session_outputs
            session_outputs.submit(session_id, [event])
        q = _QUEUES.get(session_id)
        if q is None:
            return 0
        try:
            q.put_nowait(event)
            return 1
        except asyncio.QueueFull:
            # Best-effort surface: drop the oldest unread, enqueue the newest.
            q.get_nowait()
            q.put_nowait(event)
            return 1
    except Exception as exc:  # noqa: BLE001
        # a live event is a hint, the record is what the list is read from; still worth a
        # line, as here one is genuinely lost
        logger.debug("deliver failed: %s", exc)
        return 0


def _reset_for_test() -> None:
    """Test-only: clear the registry. Not for production use."""
    _QUEUES.clear()
