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

THE ATTRIBUTION RULE (what cannot be told is not listed)
--------------------------------------------------------
A watcher event carries no writer identity (the kernel gives path + event only), and a chat
must never show another chat's output. So a file goes to a chat only on evidence of its own,
and only while no other session worked there too. The evidence is its calls that RAN WHEN
THE FILE CHANGED (core/open_commands: sub-agents' and background commands included; a file's
own time is compared, so neither a slow batch nor a Stop loses the call). ``owners`` answers
twice for each file:

- whose it is (``Owner.session``), recorded at once: the session whose file tool writes exactly
  this file; else the only session that WORKED AROUND it: its Bash command names the file, or
  starts in, names or cds into a folder that holds it and is a real place of work
  (``_place_of_work``).
  A program that only reads (``ls``, ``cat``) names nothing. Two sessions around it, whichever
  folder is deeper, and it is NOBODY's. A command left running in the background (a dev
  server) is there for hours, whoever writes: alone it does not make the file its chat's.
- who may hand it over (``Owner.hands_over``): listed only when that session's final answer
  names the file (core/answer_outputs). The only session around it; with none around it, the
  only session that ran anything that can have written it.

A call that only came near the change (its frame may have been late) counts against the
others, never for its own session. A channel session takes part and gets nothing.

The answer comes later than the change, when a rival's calls may be forgotten and its session
gone. So a file is judged ONCE per change, when it is seen, and the verdict is kept
(``_VERDICTS``); a change that is older than the calls are kept and was not judged is nobody's.
A later touch that leaves the content's time and size alone (opening the file on macOS) is no
new change.

Residual, known: what is written into the very folder a chat's own command works in at that
moment goes to that chat, though it came from a scheduled job, a Hive's return or the person's
editor (no session), or from another chat's program that runs elsewhere and is named nowhere
near it. What a job writes elsewhere, only if the one chat then working also hands it over.

DESIGN
------
- ``_QUEUES``: module-level ``{session_id: asyncio.Queue}``. The SSE handler
  (chat.py message_generator) registers its session's queue on turn start and
  unregisters in a ``finally`` (so a cancelled/crashed turn never leaks a queue).
- ``arrival`` (on the loop, when the batch arrives, before anything is awaited): the
  sessions as they are then. ``owners`` (off the loop: it asks the disk) decides each file.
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
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

from core.open_commands import KEEP_S, SLACK_S

logger = logging.getLogger(__name__)

# session_id → queue of file_changed event dicts awaiting injection into that
# session's live SSE stream. Module-level (process-global) by design: the watcher
# task and the SSE handlers live in the same daemon event loop.
_QUEUES: dict[str, "asyncio.Queue[dict]"] = {}

# Bound each queue so a pathological burst can't grow memory without limit. A
# full queue drops the oldest-unread (the surface is best-effort, not a ledger).
_MAX_QUEUE = 256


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


#: the owner of a file that cannot be told, or that a channel session made
NOBODY = ""


@dataclass(frozen=True)
class Owner:
    """Whose a file is (module doc): ``session`` (``NOBODY``), and the one session whose
    answer may still hand it over."""
    session: str = NOBODY
    hands_over: str = NOBODY


@dataclass
class _Session:
    """A session as it was when a batch arrived (what the rules read of a SessionUnit)."""
    session_id: str
    is_channel_session: bool
    calls: list


@dataclass
class Arrival:
    """The sessions when a batch arrived."""
    sessions: list[_Session] = field(default_factory=list)
    taken_at: float = field(default_factory=time.time)


#: real path -> (the change: mtime, size; its Owner), the last MAX_VERDICTS files seen
_VERDICTS: "OrderedDict[str, tuple[tuple[int, int], Owner]]" = OrderedDict()
_VERDICTS_LOCK = threading.Lock()       # the judging runs on pool threads
MAX_VERDICTS = 5000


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
            calls = getattr(u, "open_commands", None)
            out.sessions.append(_Session(
                u.session_id, bool(getattr(u, "is_channel_session", False)),
                calls.recent() if calls is not None else []))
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


_WORKED, _WROTE = 1, 2


def _claim(call: Any, path: str, root: str, folders: dict[str, tuple[str, str]]) -> int:
    """*call*'s claim to the file at *path* (real): ``_WROTE`` (it writes exactly this file),
    ``_WORKED`` (it names it, or a folder of work that holds it), 0. *folders*: each named path
    with its links followed, and the folder it stands for, "" for none (looked up once per
    batch)."""
    if call.path:
        mine = os.path.realpath(os.path.join(root, os.path.expanduser(call.path)))
        return _WROTE if mine == path else 0
    if not call.command:
        return 0
    if call.named is None:
        from core.file_change_classifier import bash_only_reads, parse_bash_named_paths
        call.only_reads = bash_only_reads(call.command)
        call.named = parse_bash_named_paths(call.command, call.cwd or root, os.path.expanduser("~"))
    for named in call.named:
        if named not in folders:
            real = os.path.realpath(named)
            folder = real if os.path.isdir(real) else os.path.dirname(real) if os.path.isfile(real) else ""
            folders[named] = real, folder if folder and _place_of_work(folder, root) else ""
        real, folder = folders[named]
        if real == path or (folder and path.startswith(folder + os.sep)):
            return _WORKED
    return 0


def owners(paths: list[str], at: Arrival, root: str) -> list[Owner]:
    """Whose each file of *paths* (real) is (module doc): the verdict on this change when it
    was judged, else by the sessions as they were *at* its batch's arrival. A file that changed
    again since is NOBODY's now: the next batch has it, with the sessions of then. *root*: the
    workspace's real path. Blocking."""
    folders: dict[str, tuple[str, str]] = {}
    out: list[Owner] = []
    for path in paths:
        try:
            st = os.stat(path)
        except OSError:
            out.append(Owner())
            continue
        change = (st.st_mtime_ns, st.st_size)
        with _VERDICTS_LOCK:
            judged = _VERDICTS.get(path)
        if judged is not None and judged[0] == change:
            out.append(judged[1])
            continue
        # a file moved or copied into place keeps an older mtime: its ctime says when
        changed = max(st.st_mtime, st.st_ctime)
        if changed > at.taken_at:
            out.append(Owner())
            continue
        owner = _judge(path, changed, at, root, folders) if at.taken_at - changed < KEEP_S else Owner()
        with _VERDICTS_LOCK:
            _VERDICTS[path] = change, owner
            _VERDICTS.move_to_end(path)
            while len(_VERDICTS) > MAX_VERDICTS:
                _VERDICTS.popitem(last=False)
        out.append(owner)
    return out


def _judge(path: str, changed: float, at: Arrival, root: str, folders: dict[str, tuple[str, str]]) -> Owner:
    """The two answers of the module doc for one file that changed at *changed*."""
    wrote, working = set(), set()       # by a call that ran then; working: not a background one
    around, could = set(), set()        # also by one that only came near
    ran = set()                         # any call that ran then and counts in the two above
    for s in at.sessions:
        for c in s.calls:
            if not c.ran_at(changed, SLACK_S):
                continue
            claim, then = _claim(c, path, root, folders), c.ran_at(changed)
            if claim:
                around.add(s.session_id)
            if claim or c.may_write_elsewhere:
                could.add(s.session_id)
                if then:
                    ran.add(s.session_id)
            if then and claim == _WROTE:
                wrote.add(s.session_id)
            if then and claim and not c.background:
                working.add(s.session_id)
    channels = {s.session_id for s in at.sessions if s.is_channel_session}

    def only(of: set) -> str:
        return next(iter(of)) if len(of) == 1 and not of & channels else NOBODY
    whose = only(wrote) if wrote else only(around) if around <= working else NOBODY
    hands_over = only(around or could)
    return Owner(whose, hands_over if hands_over in ran else NOBODY)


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
    """Test-only: clear the registry and the verdicts. Not for production use."""
    _QUEUES.clear()
    _VERDICTS.clear()
