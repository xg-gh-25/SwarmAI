"""CliStreamReader — the one consumer of a Claude CLI subprocess's SDK message stream.

Why it exists
-------------
The SDK reads the CLI's stdout in ONE loop that both answers control requests (hooks,
permissions, SDK MCP) and pushes every other frame into a 100-slot memory stream
(``claude_agent_sdk/_internal/query.py``). The daemon used to drain that stream only
inside a turn it started (``receive_response()`` per send). The CLI also starts turns
on its own — a background command or background subagent finished — and such a turn
filled the buffer, parked the SDK reader, and left the turn's first PreToolUse hook
unanswered until the user's next message. It was also invisible, and a CLI-initiated
text-only turn could leave a ResultMessage that ended the user's next turn early.

What it does
------------
One task per live client iterates ``client.receive_messages()`` from spawn to kill and
routes every frame into a ``TurnStream`` (an async iterator with the
``receive_response()`` contract: yields up to and including the turn's ResultMessage).

Turn ownership (verified against the real CLI, see the design doc §2):

- ``init`` opens a turn. If a claim is waiting (``claim()`` is called BEFORE the query
  is written) and no task notification arrived since it was registered, the turn is
  the claimant's — live, exactly as ``receive_response`` behaved.
- Otherwise the turn is a provisional *injected* turn (the CLI started it): its frames
  buffer in its stream and ``on_injected`` hands the stream to the session.
- With ``replay-user-messages`` on, the CLI echoes each user message we write, with our
  uuid, where it consumes it. An echo of a waiting claim inside an injected turn whose
  sink has not started TRANSFERS that turn (buffered frames included) to the claimant —
  the notification race, where the CLI folds our message into its own turn. If the sink
  already started, both streams receive the rest and end on the same ResultMessage.
- Echoes are consumed here, never forwarded.
- A ResultMessage closes the open turn; a claimant turn that never showed its echo is
  logged as ``turn_owner_mismatch``.

Steer claims (``kind="steer"``, design docs/design/2026-10-24-chat-steer.md D3): a
message written INTO a running turn. Its echo marks where the CLI read it, as a
``SteerRead`` item in the stream of the turn it lands in:

- the claim's own round (``init`` opened it), or an injected turn nobody consumes
  yet (transferred as above): ``opened`` -- the claim owns the round;
- any other open turn (a human turn, a sink-started injected turn, another steer's
  round): ``folded`` -- the claim ends there and is NEVER merged (no frame is
  delivered to two streams).

``on_steer_echo(uuid, outcome)`` fires once at the echo; ``on_steer_end(uuid,
outcome, echo_seen)`` once when the claim ends: ``folded`` (at the echo),
``opened`` (its round's ResultMessage) or ``reader_closed`` (ended without one:
close, end of stream, stream error, or an idle before its result). A withdrawn
claim (``drop_claim``) is not reported. A steer claim is never ended by the idle
rule for unconsumed claims: the running turn reads it (D6).

Quiescence (``quiescent``): the CLI may be written to only when its last
``session_state_changed`` was ``idle`` with no finished-task signal since (a
``task_notification`` or a terminal ``task_updated``), no turn open and no claim waiting. Without session-state frames (an older CLI) a ResultMessage
counts as idle. ``on_idle`` fires whenever the CLI reports idle. ``on_task(subtype, msg)`` gets every
``task_started`` / ``task_notification`` / ``task_updated`` frame, turn open or not.

Background tasks (``background_tasks``): a ``task_started`` task counts until its
end frame, or until it has gone longer than its cap without a sign of life
(``BG_AGENT_SILENCE_CAP_S`` / ``BG_SILENT_TASK_CAP_S``; logged once), so a lost end
frame can no longer exempt its session from reclaim forever.

Running commands (``commands``, core/open_commands, the session's own): told when each Bash
and file tool call starts and ends, a sub-agent's and a background command's included, so a
file a program wrote can be given to the chat whose command works in its folder.

Restatement ledger (``ledger``, core/restatement_gate): where the CLI consumes a user
message (a claimant's turn opening, an echo, a transfer, a steer read) the ledger starts a
segment under that claim's ``person_key``, and a turn's end (its result, or an idle that
abandons it) ends it; every main-agent assistant frame is given to it in stream order, so
the PreToolUse hook can tell whether text came before a turn's first tool call.
Bookkeeping only: it never changes routing.

Failure:

- The stream ENDS (EOF): the open turn and every waiting claim end as an ended stream
  (as ``receive_response`` did); the stream raises: they raise that exception. Either
  way the reader is ``dead``, every later ``claim()`` raises, ``on_error`` fires once,
  and a dead reader counts as quiescent with no background work: the session respawns
  on its next write instead of reporting a busy CLI forever.
- ``close()`` (our own teardown) ends them with ``TurnAbandoned``.
- With the CLI alive: an idle while a turn is still open ends it with
  ``TurnAbandoned``; an idle after a ``running`` that opened no turn ends the waiting
  claims with ``MessageNotConsumed`` (the message never reached the model). Never a hang.

Design: Knowledge/Designs/2026-10-20-continuous-cli-stream-reader-design.md (v2).
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from core.awake_clock import awake_time  # liveness durations exclude sleep
from collections import OrderedDict
from typing import Any, Callable, Optional

from claude_agent_sdk import (
    AssistantMessage, ResultMessage, SystemMessage, ToolResultBlock, ToolUseBlock, UserMessage,
)

from core.background_agents import normalize_status  # the one terminal-status list
from core.open_commands import OpenCommands

logger = logging.getLogger(__name__)

_END = object()

# How long a started, unended background task may go without a sign of life (its
# task_started, a task_progress, a non-terminal task_updated, or a sub-agent frame
# under its Agent call) and still hold its session from routine reclaim (TTL, RSS
# restart, channel eviction). Past it the task is still tracked (a late end frame or
# a new sign of life counts), it just no longer counts as background work. Awake
# time: a sleeping machine does not age a task.
# - An agent's own frames are its evidence of life. The longest silence of a live
#   agent is one blocked call: a PreToolUse approval / AskUserQuestion wait is 4h
#   (permission_manager / ask_question_manager), so 6h leaves margin.
# - Any other task (a background Bash: no frames until it ends) has no evidence
#   channel, so this is a lifetime bound: one TTL (24h) past its start.
BG_AGENT_SILENCE_CAP_S = 6 * 3600.0
BG_SILENT_TASK_CAP_S = 24 * 3600.0
# How long a background task's end (task_notification / terminal task_updated) with no
# idle report since counts as a CLI-initiated turn about to start (``turn_pending``). The
# CLI opens that turn right after the end frame (tests/fixtures/cli_stream/
# idle_notification.jsonl: the next frames), and once it opens the turn is held by its own
# signals (queued for the sink, then STREAMING). Past this, a CLI that never answered
# (alive, silent) no longer holds its session: logged once, as a stale task is.
PENDING_TURN_CAP_S = 600.0


def _patch_status(data: dict) -> Optional[str]:
    patch = data.get("patch")
    return patch.get("status") if isinstance(patch, dict) else None


@dataclass
class _BgTask:
    """One started, unended CLI background task."""
    task_type: Optional[str]
    tool_use_id: Optional[str]
    last_at: float  # awake_time() of its last sign of life
    #: what the CLI says it does (``task_started``'s description): its title on screen
    description: str = ""
    stale: bool = False  # past its cap (logged once)
    agent: Optional[str] = None  # the outermost Agent call whose sub-agent made it
    started_at: int = field(default_factory=lambda: int(time.time() * 1000))  # epoch ms

    @property
    def cap(self) -> float:
        return BG_AGENT_SILENCE_CAP_S if self.task_type == "local_agent" else BG_SILENT_TASK_CAP_S


_ABANDONED = "turn abandoned: "
#: sub-agents' calls remembered, newest kept (a task starts right after its call)
CALL_AGENT_MAX = 2000
_NOT_CONSUMED = _ABANDONED + "message not consumed: "


class TurnAbandoned(Exception):
    """The turn could not complete while the CLI is ALIVE: it went idle before the
    turn's ResultMessage, or our own close() tore the reader down. A dead stream (EOF,
    transport error) is never a TurnAbandoned: it keeps its own error so the existing
    retry-with-resume classification applies (see ``CliStreamReader.dead``)."""

    def __init__(self, detail: str) -> None:
        super().__init__(_ABANDONED + detail)


class MessageNotConsumed(TurnAbandoned):
    """The CLI went idle without taking the claimed message: it never reached the model,
    so it can be delivered again (the session stores it as pending)."""

    def __init__(self, detail: str) -> None:
        Exception.__init__(self, _NOT_CONSUMED + detail)


class CliStreamEnded(Exception):
    """The CLI's message stream ended (the subprocess exited)."""


def is_turn_abandoned(err: Any) -> bool:
    """True for a TurnAbandoned, or the str() of one (a recovery path that passes the
    error on as text, e.g. a ``_fallthrough_error``)."""
    return isinstance(err, TurnAbandoned) or str(err).startswith(_ABANDONED)


def is_message_not_consumed(err: Any) -> bool:
    return isinstance(err, MessageNotConsumed) or str(err).startswith(_NOT_CONSUMED)


@dataclass(frozen=True)
class SteerRead:
    """In a turn's stream: the CLI read the steer ``uuid`` here (its echo).
    ``outcome``: ``folded`` (read inside this turn) or ``opened`` (this round is
    the steer's own). ``client_id``: the message's, for its row key (D4)."""
    uuid: str
    client_id: Optional[str]
    outcome: str


class TurnStream:
    """One turn's frames. Async iterator with the ``receive_response()`` contract."""

    def __init__(self, kind: str, uuid: Optional[str] = None) -> None:
        self.kind = kind
        self.uuid = uuid
        self.client_id: Optional[str] = None  # a steer claim's message (D3/D4)
        # the id of the person's message this claim writes, None for any other
        # message (core/restatement_gate: only a person's turn is checked)
        self.person_key: Optional[str] = None
        self._steer_reported = False  # on_steer_end fired
        self._steer_outcome: Optional[str] = None  # folded / opened / reader_closed
        self.origin: Optional[dict] = None
        self.echo_seen = False
        self.transferred = False
        self.started = False
        self.closed = False
        self._q: asyncio.Queue = asyncio.Queue()
        # set when the turn ended: at its result (kept here), or without one
        self.finished = asyncio.Event()
        self.result: Optional[ResultMessage] = None
        self._notif_mark = 0
        # A waiting claim saw the CLI start running after it was registered, and no
        # turn opened since: an idle then means the CLI went quiet without it.
        self._running_seen = False
        # time.time() of this turn's first frame (set when the reader opens or hands
        # over the turn): a turn whose frames were buffered before its consumer
        # started is measured from when the CLI ran it, not from when it was read.
        self.opened_at: Optional[float] = None

    def _put(self, msg: Any) -> None:
        if not self.closed:
            self._q.put_nowait(msg)

    def _end(self, exc: Optional[BaseException] = None) -> None:
        if self.closed:
            return
        self.closed = True
        self._q.put_nowait(exc if exc is not None else _END)
        self.finished.set()

    def arrived(self) -> int:
        """How many frames came in that nobody has read yet."""
        return self._q.qsize()

    def _take_buffer(self) -> list:
        out = []
        while not self._q.empty():
            out.append(self._q.get_nowait())
        return out

    def __aiter__(self) -> "TurnStream":
        return self

    async def __anext__(self) -> Any:
        item = await self._q.get()
        if item is _END:
            self._q.put_nowait(_END)  # stay exhausted for any later read
            raise StopAsyncIteration
        if isinstance(item, BaseException):
            self._q.put_nowait(item)
            raise item
        return item


class CliStreamReader:
    """Consumes one client's message stream for the client's whole life."""

    def __init__(
        self,
        client: Any,
        session_id: str,
        *,
        on_injected: Optional[Callable[[TurnStream], None]] = None,
        on_idle: Optional[Callable[[], None]] = None,
        on_error: Optional[Callable[[], None]] = None,
        on_task: Optional[Callable[[str, Any], None]] = None,
        on_bg_frame: Optional[Callable[[str, Any], None]] = None,
        on_steer_echo: Optional[Callable[[str, str], None]] = None,
        on_steer_end: Optional[Callable[[str, str, bool], None]] = None,
        ledger: Any = None,
        commands: Optional[OpenCommands] = None,
    ) -> None:
        self._client = client
        # core/restatement_gate.TurnTextLedger: told where each consumed user message
        # starts a segment and given every main-agent assistant frame, in stream order
        self._ledger = ledger
        self._on_steer_echo = on_steer_echo
        self._on_steer_end = on_steer_end
        self._on_task = on_task
        self._on_bg_frame = on_bg_frame
        self._session_id = session_id
        self._on_injected = on_injected
        self._on_idle = on_idle
        self._on_error = on_error
        self._closed_by_us = False
        self._task: Optional[asyncio.Task] = None
        self._open: Optional[TurnStream] = None
        self._merged: Optional[TurnStream] = None  # a claimant sharing a started injected turn
        self._claims: "OrderedDict[str, TurnStream]" = OrderedDict()
        # steer claims, in write order, until the running turn takes one (take_steer)
        self._steers: "OrderedDict[str, TurnStream]" = OrderedDict()
        self._notif_count = 0
        self._notif_at_idle = 0
        self._notif_at: float = 0.0  # awake_time() of the last finished-task signal
        self._pending_stale_logged = False
        self._state: Optional[str] = None  # last session_state_changed value
        self._state_seen = False
        self._idle = True  # nothing has run yet
        self._bg: dict[str, _BgTask] = {}  # task_id -> started, not ended
        self._bg_tool: dict[str, str] = {}  # its Agent call's tool_use_id -> task_id
        # a sub-agent's call (tool_use_id) -> the outermost Agent call it works under
        self._call_agent: "OrderedDict[str, str]" = OrderedDict()
        self._open_commands = commands if commands is not None else OpenCommands()
        self._bg_frames = 0  # background sub-agent frames seen with no turn open
        self.error: Optional[BaseException] = None

    # ── lifecycle ──────────────────────────────────────────────────────

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.ensure_future(self._run())

    def close(self) -> None:
        """Stop reading and fail every open stream (the client is being torn down)."""
        self._closed_by_us = True
        if self.error is None:
            self.error = TurnAbandoned(f"stream reader closed (session {self._session_id})")
        self._fail_all(self.error)
        if self._task is not None and not self._task.done():
            self._task.cancel()

    # ── public state ───────────────────────────────────────────────────

    @property
    def dead(self) -> bool:
        """The stream failed or ended on its own (not our close()): the subprocess is
        gone or unreadable. Nothing will run on it; the session must respawn."""
        return self.error is not None and not self._closed_by_us

    @property
    def open_turn(self) -> Optional[TurnStream]:
        """The turn the CLI is inside now (its result has not come yet), or None."""
        return self._open

    @property
    def notif_count(self) -> int:
        """Finished-task signals seen so far (a gate records it; see ``claim``)."""
        return self._notif_count

    @property
    def quiescent(self) -> bool:
        if self.dead:
            return True  # nothing runs on a dead stream; the next write respawns
        return (
            self.error is None
            and self._idle
            and self._notif_count == self._notif_at_idle
            and self._open is None
            and not self._claims
        )

    @property
    def turn_pending(self) -> bool:
        """A background task ended (a ``task_notification`` or a terminal
        ``task_updated``) since the CLI last reported idle: the CLI is about to start a
        turn of its own to answer it (its ``init`` may not have come yet), so the
        session is not quiet. False on a dead reader or one with an error (nothing will
        start there), as ``background_tasks`` is empty then, and False once
        PENDING_TURN_CAP_S passed since that end with no idle report (logged once)."""
        if self.dead or self.error is not None or self._notif_count == self._notif_at_idle:
            return False
        waited = awake_time() - self._notif_at
        if waited < PENDING_TURN_CAP_S:
            return True
        if not self._pending_stale_logged:
            self._pending_stale_logged = True
            logger.warning(
                "cli_stream_reader.pending_turn_stale session_id=%s waited=%.0fs cap=%.0fs — a "
                "background task ended and the CLI neither started its turn nor reported idle; "
                "it no longer holds the session", self._session_id, waited, PENDING_TURN_CAP_S)
        return False

    @property
    def background_tasks(self) -> frozenset:
        """Task ids of the background tasks that still count as running: started,
        not ended, and heard from within their cap (``BG_*_CAP_S``). The first read
        that finds a task past its cap logs it once (WARNING)."""
        now = awake_time()
        live = set()
        for tid, t in list(self._bg.items()):  # list(): one atomic copy
            silent = now - t.last_at
            if silent < t.cap:
                live.add(tid)
            elif not t.stale:
                t.stale = True
                logger.warning(
                    "cli_stream_reader.bg_task_stale session_id=%s task_id=%s task_type=%s "
                    "silent=%.0fs cap=%.0fs — no end frame and no sign of life; it no "
                    "longer holds the session from TTL / RSS reclaim",
                    self._session_id, tid, t.task_type, silent, t.cap)
        return frozenset(live)

    def background_task_rows(self) -> list[dict]:
        """The tasks ``background_tasks`` counts, oldest first, as a tab names them; what
        a running agent does itself is that agent's work, not one more (a command it left
        running is named once the agent ended):
        ``{"id", "tool_use_id", "title", "kind", "started_at"}`` (epoch ms)."""
        live = self.background_tasks
        return [{"id": tid, "tool_use_id": t.tool_use_id, "title": t.description[:200], "kind": t.task_type,
                 "started_at": t.started_at}
                for tid, t in list(self._bg.items())
                if tid in live and not (t.agent and self._bg_tool.get(t.agent) in live)]

    @property
    def background_seen_at(self) -> Optional[float]:
        """The newest sign of life of the background tasks that count as running
        (``awake_time()``), None when none does."""
        live = self.background_tasks
        return max((t.last_at for tid, t in list(self._bg.items()) if tid in live), default=None)

    def _note_calls(self, msg: Any) -> None:
        """Keep the commands that run (core/open_commands): a call starts with its
        ``tool_use`` and ends with its result, whoever made it; one left running in the
        background (its task runs) ends with the task."""
        for b in msg.content if isinstance(msg.content, list) else ():
            if isinstance(b, ToolUseBlock):
                self._open_commands.started(b.id, b.name, b.input, self._call_agent.get(b.id))
            elif isinstance(b, ToolResultBlock):
                if b.tool_use_id in self._bg_tool:      # answered, and its task still runs
                    self._open_commands.left_running(b.tool_use_id)
                else:
                    self._open_commands.ended(b.tool_use_id, self._bg_tool)

    def _bg_untool(self, task_id: Optional[str]) -> None:
        """Drop *task_id*'s tool_use_id mapping, only if it still points at it."""
        t = self._bg.get(task_id) if task_id else None
        if t is not None and t.tool_use_id and self._bg_tool.get(t.tool_use_id) == task_id:
            del self._bg_tool[t.tool_use_id]

    def _bg_touch(self, task_id: Optional[str]) -> None:
        """A sign of life from a tracked background task."""
        t = self._bg.get(task_id) if task_id else None
        if t is None:
            return
        t.last_at = awake_time()
        if t.stale:
            t.stale = False
            logger.info("cli_stream_reader.bg_task_alive_again session_id=%s task_id=%s",
                        self._session_id, task_id)

    def claim(self, uuid: str, kind: str = "human",
              notif_mark: Optional[int] = None,
              client_id: Optional[str] = None,
              person_key: Optional[str] = None) -> TurnStream:
        """Register the next turn's owner. Call BEFORE writing the query.

        *person_key*: the id of the person's message being written (None for any
        other message), handed to the ledger where the CLI consumes it.

        *notif_mark*: the finished-task count the caller saw when it decided the CLI
        was quiescent (its gate). A notification after that point means the next
        turn may be the CLI's own: it goes to the sink, and the echo transfer gives it
        to this claim if the CLI folded the message in. Default: the current count."""
        if self.error is not None:
            raise self.error
        ts = TurnStream(kind, uuid)
        ts.client_id = client_id
        ts.person_key = person_key
        ts._notif_mark = self._notif_count if notif_mark is None else notif_mark
        self._claims[uuid] = ts
        if kind == "steer":
            self._steers[uuid] = ts
        return ts

    def take_steer(self) -> Optional[TurnStream]:
        """Hand the running turn the earliest steer whose stream nobody reads yet:
        still waiting, or already its own round (this reader can be ahead of the
        turn's reader: the round may have opened, even ended, before the turn reads
        its own Result). A folded steer, a withdrawn one and one that ended unread
        are not handed out. None once the stream failed."""
        while self._steers:
            uuid, ts = next(iter(self._steers.items()))
            del self._steers[uuid]
            if self.error is not None:
                continue
            if ts._steer_outcome == "folded" or (ts.closed and not ts.echo_seen):
                continue
            return ts
        return None

    def drop_claim(self, uuid: str) -> None:
        """Withdraw a claim whose message the CLI will not read: the write failed, or
        the CLI took it off its queue (``SessionRouter.cancel_message``)."""
        ts = self._claims.pop(uuid, None)
        if ts is not None:
            ts._end(TurnAbandoned("the user message was withdrawn"))

    def withdraw_steers(self) -> None:
        """The process is about to go (a Stop): every steer the CLI has not echoed ends
        unread now, as ``close()`` ends it, so its row goes back to the queue. Left waiting,
        the CLI would open its round right after the stopped turn, and the echo would mark
        read a message nobody is going to answer."""
        for uuid, ts in list(self._claims.items()):
            if ts.kind == "steer":
                del self._claims[uuid]
                self._steer_ended(ts, "reader_closed")
                ts._end(TurnAbandoned("the turn was stopped before the steer was read"))

    def start_sink(self, ts: TurnStream) -> bool:
        """Mark an injected stream as consumed by the session's sink. False when it was
        transferred to a claimant (or already ended without frames to give)."""
        if ts.transferred or ts.started:
            return False
        ts.started = True
        return True

    # ── reading ────────────────────────────────────────────────────────

    async def _run(self) -> None:
        try:
            async for msg in self._client.receive_messages():
                try:
                    self._route(msg)
                except Exception:  # noqa: BLE001 — one bad frame must not stop reading
                    logger.exception("cli_stream_reader.route_failed session_id=%s", self._session_id)
            ended = self.error is None
            if ended:
                self.error = CliStreamEnded(f"CLI stream ended (session {self._session_id})")
            # EOF: the open turn and waiting claims end as an ended stream, exactly as
            # receive_response did, so the orchestrator's end-of-stream handling (zombie
            # detection -> retry with --resume) runs; later claims raise the error.
            self._fail_all(None if ended else self.error)
        except asyncio.CancelledError:
            if self.error is None:
                self.error = TurnAbandoned(f"stream reader cancelled (session {self._session_id})")
            self._fail_all(self.error)
            raise
        except Exception as exc:  # noqa: BLE001 — surfaced to the turn that waits for it
            self.error = exc
            # A CLI we SIGKILLed ourselves (release, refresh, recycle, reap) ends its
            # stream with exit -9: expected, INFO. Any other end stays WARNING.
            ours = False
            if "-9" in str(exc):
                try:
                    from core import kill_audit
                    ours = kill_audit.killed_session_recently(self._session_id)
                except Exception:  # noqa: BLE001
                    logger.debug("kill audit unreadable", exc_info=True)
            (logger.info if ours else logger.warning)(
                "cli_stream_reader.stream_error session_id=%s: %s: %s%s",
                self._session_id, type(exc).__name__, exc, " (killed by SwarmAI)" if ours else "")
            self._fail_all(exc)
        finally:
            if self.dead and self._on_error is not None:
                try:
                    self._on_error()
                except Exception:  # noqa: BLE001
                    logger.exception("cli_stream_reader.on_error_failed session_id=%s", self._session_id)

    def _fail_all(self, exc: Optional[BaseException]) -> None:
        """End every open and waiting stream: with *exc*, or as a plain end of stream.
        The background-task set goes with the stream (the tasks cannot report back)."""
        for ts in (self._open, self._merged, *self._claims.values()):
            if ts is not None:
                self._steer_ended(ts, "reader_closed")
                ts._end(exc)
        self._open = None
        self._merged = None
        self._claims.clear()
        self._bg.clear()
        self._bg_tool.clear()
        self._open_commands.end_all()
        self._open_commands = OpenCommands()    # a later end of ours is no end of the next reader's

    def _deliver(self, msg: Any) -> None:
        if self._open is not None:
            self._open._put(msg)
        if self._merged is not None:
            self._merged._put(msg)

    def _open_turn(self, msg: Any) -> None:
        # A turn opened: a running the waiting claims saw is explained by it, so an
        # idle after it does not mean the CLI skipped them (it may take one next).
        for waiting in self._claims.values():
            waiting._running_seen = False
        claim = next(iter(self._claims.values()), None)
        if claim is not None and claim._notif_mark == self._notif_count:
            self._claims.pop(claim.uuid, None)
            self._open = claim
        else:
            ts = TurnStream("injected")
            self._open = ts
            if self._on_injected is not None:
                try:
                    self._on_injected(ts)
                except Exception:  # noqa: BLE001
                    logger.exception("cli_stream_reader.on_injected_failed session_id=%s", self._session_id)
            else:
                logger.warning("cli_stream_reader.injected_turn_unhandled session_id=%s", self._session_id)
        self._idle = False
        self._open.opened_at = awake_time()
        self._segment(self._open)
        self._open._put(msg)

    def _segment(self, ts: Optional[TurnStream]) -> None:
        """The CLI consumed *ts*'s message (or opened a turn of its own), or with None
        a turn ended: the ledger starts a segment there."""
        if self._ledger is None:
            return
        try:
            self._ledger.start(ts.person_key if ts is not None else None)
        except Exception:  # noqa: BLE001 — a guard's bookkeeping never stops reading
            logger.exception("cli_stream_reader.ledger_failed session_id=%s", self._session_id)

    def _steer_read(self, ts: TurnStream, into: TurnStream, outcome: str) -> None:
        """Put the steer's marker at its echo into *into* and report the echo."""
        ts._steer_outcome = outcome
        into._put(SteerRead(ts.uuid, ts.client_id, outcome))
        logger.info("cli_stream_reader.steer_read session_id=%s uuid=%s outcome=%s",
                    self._session_id, ts.uuid, outcome)
        if self._on_steer_echo is not None:
            try:
                self._on_steer_echo(ts.uuid, outcome)
            except Exception:  # noqa: BLE001
                logger.exception("cli_stream_reader.on_steer_echo_failed session_id=%s", self._session_id)

    def _steer_ended(self, ts: TurnStream, outcome: str) -> None:
        """Report a steer claim's end, once."""
        if ts.kind != "steer" or ts._steer_reported or ts.closed:
            return
        ts._steer_reported = True
        if self._on_steer_end is not None:
            try:
                self._on_steer_end(ts.uuid, outcome, ts.echo_seen)
            except Exception:  # noqa: BLE001
                logger.exception("cli_stream_reader.on_steer_end_failed session_id=%s", self._session_id)

    def _on_echo(self, uuid: str) -> None:
        """A user message we wrote was consumed by the CLI in the open turn."""
        cur = self._open
        if cur is not None and cur.uuid == uuid:
            first = not cur.echo_seen
            cur.echo_seen = True
            if cur.kind == "steer" and first:
                self._steer_read(cur, cur, "opened")  # its own round (X7/X8, E10)
            return
        claim = self._claims.pop(uuid, None)
        if claim is None:
            return
        claim.echo_seen = True
        self._segment(claim)
        if cur is None:
            # an echo outside any turn (should not happen): the claimant owns what follows
            claim.opened_at = awake_time()
            self._open = claim
            if claim.kind == "steer":
                self._steer_read(claim, claim, "opened")
            return
        claim.opened_at = cur.opened_at
        if cur.kind == "injected" and not cur.started:
            for item in cur._take_buffer():
                claim._put(item)
            cur.transferred = True
            cur._end()
            self._open = claim
            logger.info("cli_stream_reader.claim_transferred session_id=%s uuid=%s",
                        self._session_id, uuid)
            if claim.kind == "steer":
                self._steer_read(claim, claim, "opened")  # E11 / E13a
            return
        if claim.kind == "steer":
            # read inside a turn that is not its own: folded there, never merged (H4)
            self._steer_read(claim, cur, "folded")
            self._steer_ended(claim, "folded")
            claim._end()
            return
        self._merged = claim
        logger.warning("cli_stream_reader.merged_into_injected session_id=%s uuid=%s open_kind=%s",
                       self._session_id, uuid, cur.kind)

    def _route(self, msg: Any) -> None:
        try:
            self._dispatch(msg)
        finally:
            # after the dispatch (and also when it raised): a frame that opens a turn
            # is recorded in that turn's segment (the ledger, core/restatement_gate),
            # never in the one before
            if (self._ledger is not None and isinstance(msg, AssistantMessage)
                    and not getattr(msg, "parent_tool_use_id", None)):
                try:
                    self._ledger.observe(msg)
                except Exception:  # noqa: BLE001 — a guard's bookkeeping never stops reading
                    logger.exception("cli_stream_reader.ledger_failed session_id=%s",
                                     self._session_id)

    def _note_agent_calls(self, parent: str, msg: Any) -> None:
        """Remember whose calls these are: the CLI reports a sub-agent's own command as a
        task of its own (``task_started``) and does not say who runs it."""
        for b in msg.content if isinstance(msg.content, list) else ():
            if isinstance(b, ToolUseBlock):
                self._call_agent[b.id] = self._call_agent.get(parent, parent)
        while len(self._call_agent) > CALL_AGENT_MAX:
            self._call_agent.popitem(last=False)

    def _dispatch(self, msg: Any) -> None:
        parent = getattr(msg, "parent_tool_use_id", None)
        if parent and isinstance(msg, AssistantMessage):
            self._note_agent_calls(parent, msg)
        if isinstance(msg, (AssistantMessage, UserMessage)):
            self._note_calls(msg)
        if parent and self._bg_tool:
            # its sub-agent is working. shortcut: a foreground Agent nested inside a
            # background agent streams under the nested call's id, which is not
            # mapped; only an outer agent silent past its cap inside one nested call
            # is affected. Upgrade: map nested ids when such a case is seen.
            self._bg_touch(self._bg_tool.get(parent))
        if parent and self._on_bg_frame is not None and not isinstance(msg, SystemMessage):
            # a sub-agent's own frame: the session learns a background agent is
            # working (its progress), with or without a turn open; routing below is
            # unchanged (docs/design/2026-10-24-bg-agent-stop-livereload.md D1)
            try:
                self._on_bg_frame(parent, msg)
            except Exception:  # noqa: BLE001 — a display aid never stops reading
                logger.exception("cli_stream_reader.on_bg_frame_failed session_id=%s", self._session_id)
        if isinstance(msg, SystemMessage):
            sub = msg.subtype
            data = msg.data if isinstance(getattr(msg, "data", None), dict) else {}
            if sub == "session_state_changed":
                self._state_seen = True
                self._state = data.get("state")
                if self._state == "running":
                    for ts in self._claims.values():
                        ts._running_seen = True
                if self._state == "idle":
                    self._abandon_unconsumed_claims()
                    if self._open is not None:
                        logger.error("cli_stream_reader.idle_with_open_turn session_id=%s kind=%s",
                                     self._session_id, self._open.kind)
                        self._steer_ended(self._open, "reader_closed")
                        self._open._end(TurnAbandoned("the CLI went idle before the turn's result"))
                        if self._merged is not None:
                            self._merged._end(TurnAbandoned("the CLI went idle before the turn's result"))
                        self._open = None
                        self._merged = None
                        self._open_commands.end_all(self._bg_tool)
                        self._segment(None)
                    self._mark_idle()
                else:
                    self._idle = False
                return
            if sub in ("task_started", "task_notification", "task_updated"):
                self._task_event(sub, msg)
            if sub == "task_started":
                tid = data.get("task_id")
                if tid:
                    tool = data.get("tool_use_id")
                    self._bg_untool(tid)  # a repeated task_started replaces its record
                    self._bg[tid] = _BgTask(data.get("task_type"), tool, awake_time(),
                                            str(data.get("description") or ""),
                                            agent=self._call_agent.get(tool) if tool else None)
                    if tool:
                        self._bg_tool[tool] = tid
                        if self._open_commands.is_over(tool):    # its result came first
                            self._open_commands.left_running(tool)
            elif sub == "task_notification" or (
                    sub == "task_updated"
                    and normalize_status(_patch_status(data)) is not None):
                # A finished background task: the CLI is about to start a turn for it.
                # The terminal task_updated is the earliest sign; a non-terminal one
                # (running / paused progress) does not end quiescence.
                if sub == "task_notification" and normalize_status(data.get("status")) is None:
                    logger.warning(
                        "cli_stream_reader.task_end_unknown_status session_id=%s task_id=%s "
                        "status=%r — counted as ended", self._session_id,
                        data.get("task_id"), data.get("status"))
                self._notif_count += 1
                self._notif_at = awake_time()
                self._pending_stale_logged = False
                ended = self._bg.get(data.get("task_id"))
                if ended is not None and ended.tool_use_id:
                    self._open_commands.ended(ended.tool_use_id, self._bg_tool)
                self._bg_untool(data.get("task_id"))
                self._bg.pop(data.get("task_id"), None)
            elif sub in ("task_updated", "task_progress"):
                self._bg_touch(data.get("task_id"))  # still running: a sign of life
            if sub == "init" and self._open is None:
                self._open_turn(msg)
                return
            if self._open is not None:
                self._deliver(msg)
            return
        if isinstance(msg, UserMessage) and msg.uuid and (
                msg.uuid in self._claims
                or (self._open is not None and msg.uuid == self._open.uuid)
                or (self._merged is not None and msg.uuid == self._merged.uuid)):
            self._on_echo(msg.uuid)
            return
        if self._open is None:
            if isinstance(msg, ResultMessage):
                # A result with no turn open (e.g. the output of an interrupt sent
                # to an idle CLI) ends nothing and must not open a turn: as a
                # claimant's first frame it would end that user turn at once.
                logger.warning("cli_stream_reader.stray_result session_id=%s subtype=%s",
                               self._session_id, getattr(msg, "subtype", None))
                if not self._state_seen:
                    self._mark_idle()
                return
            if getattr(msg, "parent_tool_use_id", None):
                # A background sub-agent's own progress (its Agent was called in a
                # turn that has ended): it belongs to that Agent, not to a new turn.
                # Opening one here showed an empty, endlessly streaming reply and
                # gave a waiting user claim a turn that was not its own. The CLI
                # opens its own turn (init) when the task finishes and it answers.
                self._bg_frames += 1
                if self._bg_frames == 1 or self._bg_frames % 50 == 0:
                    logger.info("cli_stream_reader.background_subagent_frames session_id=%s count=%d",
                                self._session_id, self._bg_frames)
                return
            self._open_turn(msg)
            return
        self._deliver(msg)
        if isinstance(msg, ResultMessage):
            self._close_turn(msg)

    def _task_event(self, sub: str, msg: Any) -> None:
        """Hand a task frame to the session (``on_task``), with or without a turn
        open: a background agent's start and end arrive between turns too."""
        if self._on_task is None:
            return
        try:
            self._on_task(sub, msg)
        except Exception:  # noqa: BLE001 — a display aid never stops reading
            logger.exception("cli_stream_reader.on_task_failed session_id=%s", self._session_id)

    def _abandon_unconsumed_claims(self) -> None:
        """On idle: end every waiting claim the CLI ran past without consuming.

        Only claims that saw a ``running`` after they were registered: an idle
        already in flight when a claim was written (a leak continuation written
        right after a result) precedes the CLI reading that message and must not
        abandon it."""
        for uuid, ts in list(self._claims.items()):
            if ts._running_seen and ts.kind != "steer":  # the running turn reads a steer (D6)
                del self._claims[uuid]
                logger.error("cli_stream_reader.claim_not_consumed session_id=%s uuid=%s kind=%s",
                             self._session_id, uuid, ts.kind)
                ts._end(MessageNotConsumed("the CLI went idle without taking the message"))

    def _close_turn(self, result: ResultMessage) -> None:
        for ts in (self._open, self._merged):
            if ts is None:
                continue
            ts.origin = getattr(result, "origin", None)
            if ts.kind != "injected" and not ts.echo_seen:
                logger.error(
                    "cli_stream_reader.turn_owner_mismatch session_id=%s kind=%s uuid=%s origin=%s",
                    self._session_id, ts.kind, ts.uuid, ts.origin)
            if ts.kind == "steer" and not ts.echo_seen and not ts.closed:
                # the CLI ran the steer's round to its Result without echoing it (not
                # seen with replay on): it did read it -- report the read, so its row
                # is confirmed and never queued a second time
                ts.echo_seen = True
                ts._steer_outcome = "opened"
                if self._on_steer_echo is not None:
                    try:
                        self._on_steer_echo(ts.uuid, "opened")
                    except Exception:  # noqa: BLE001
                        logger.exception("cli_stream_reader.on_steer_echo_failed session_id=%s",
                                         self._session_id)
            self._steer_ended(ts, "opened")
            ts.result = result
            ts._end()
        self._open = None
        self._merged = None
        self._open_commands.end_all(self._bg_tool)
        self._segment(None)  # what follows is no longer that message's turn
        if not self._state_seen:
            self._mark_idle()

    def _mark_idle(self) -> None:
        self._idle = True
        self._notif_at_idle = self._notif_count
        if self._on_idle is not None:
            try:
                self._on_idle()
            except Exception:  # noqa: BLE001
                logger.exception("cli_stream_reader.on_idle_failed session_id=%s", self._session_id)
