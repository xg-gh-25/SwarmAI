"""Permission state management for command approval and human-in-the-loop decisions.

Encapsulates all mutable permission state. Uses a singleton pattern to ensure exactly one instance exists,
preserving the current single-process concurrency model.

State managed:
    - _approved_commands: session ID → set of approved (command, cwd) hashes
    - _permission_events: request ID → asyncio.Event for signaling decisions
    - _permission_results: request ID → decision string ("approve" or "deny")
    - _prompts: session ID → the open prompts a hook is blocked on (the board)

The prompt board (one source of truth for "the user must decide something"):
    A gate publishes its prompt with ``publish_prompt`` and blocks; the prompt is
    on the board exactly while a waiter for it is alive and undecided. Readers
    never TAKE an item: the session's stream reads ``open_prompts`` and waits on
    ``wait_prompt_change`` (a fresh future each time, carrying no data), so a
    reader that is cancelled, or that loses a race, can lose nothing. This
    replaced a per-session asyncio.Queue whose items were taken by a losing
    ``queue.get()`` task and thrown away (7 of 43 prompts 2026-10-13..17, and
    perm_5cfb878b39ba on 2026-10-22), patched over by a 15-30 s "rescue".
    Gates that wait on a PermissionManager decision use ``request_decision``,
    which publishes and waits as one step.
"""

import asyncio
import hashlib
import json
import logging
import os
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)


def _default_persist_path() -> Path:
    """Canonical daemon-persistent location for pending approvals: the app data dir
    (config imports only the standard library and model_registry, ~25 ms)."""
    from config import get_app_data_dir
    return get_app_data_dir() / "pending_approvals.json"

# How long a surfaced dangerous-command approval prompt waits for the user's
# decision before auto-denying ("审批超时"). Set to 4h to match
# ask_question_manager.ASK_ANSWER_TIMEOUT_SECONDS — a human may step away (meal,
# meeting, nap) and a HITL approval should survive that, exactly like an
# AskUserQuestion does. Was 300s (5min, run_6e780e00): once the artificial 5s
# chain-timeout guillotine was removed (hook_builder no_timeout), 300s became the
# real ceiling — too short and inconsistent with the 4h ask gate. The lifecycle
# WAITING_INPUT watchdog (14700s / 4h05m) is sized strictly GREATER than this, so
# a 4h approval block is fully accommodated with headroom (the watchdog remains
# the ultimate backstop against a truly-stuck slot). MUST stay < that watchdog.
PERMISSION_ANSWER_TIMEOUT_SECONDS = 14400  # 4 hours


class PermissionManager:
    """Manages command approval tracking and permission request/response flow.

    Provides methods for:
    - Hashing and tracking approved commands per session
    - Waiting for and setting human permission decisions
    - Per-session permission request queues for parallel session isolation
    """

    # Bound on retained DECIDED records. Decided requests are kept (not deleted) so
    # decided_status() reads an already-decided (session,tool_call) across a daemon
    # restart. But they must not grow without limit: on load and on save we keep at
    # most this many most-recent decided records (pending are always kept).
    MAX_RESOLVED_RETAINED = 200

    def __init__(self, persist_path: "str | Path | None" = None) -> None:
        self._approved_commands: dict[str, set[str]] = {}
        self._permission_events: dict[str, asyncio.Event] = {}
        self._permission_results: dict[str, str] = {}
        # request id → who made its decision when it was not the person on this
        # machine (the Hive bridge delivering the dispatching agent's answer: "host").
        # Read once by the gate that waited (pop_decided_by); a decision with no entry
        # is the person's.
        self._decided_by: dict[str, str] = {}
        # The prompt board: session id → prompt key (requestId, or tool_use_id
        # for an AskUserQuestion) → the prompt as streamed to the frontend.
        self._prompts: dict[str, dict[str, dict[str, Any]]] = {}
        # session id → futures of readers waiting for the board to change.
        self._board_waiters: dict[str, list["asyncio.Future[None]"]] = {}
        # Durable store for pending permission requests. Mirrored to disk so a pending
        # approval survives a DAEMON RESTART (the in-memory dict alone only survived a
        # subprocess respawn). Idempotency across a restart-replayed resolve is keyed by
        # (session_id, tool_call_id). Guarded by a threading.Lock (Gate-1 B2): the class
        # is synchronous and concurrent sessions mutate this dict, so mutate+persist must
        # be atomic to avoid lost writes.
        #
        # persist_path=None → default daemon location. Tests pass a tmp path. A caller
        # that truly wants in-memory-only can pass a path in a throwaway dir; the default
        # singleton (bottom of module) uses the real ~/.swarm-ai location.
        self._persist_path: Path = (
            Path(persist_path) if persist_path is not None else _default_persist_path()
        )
        self._lock = threading.Lock()
        self._pending_requests: dict[str, dict[str, Any]] = self._load_pending()

    def hash_command(self, command: str, cwd: str) -> str:
        """The approval key of *command* run in *cwd*: the danger rules read both (a
        relative ``rm -rf build`` is another target in another directory), so an
        approval covers the command in the directory it was approved in."""
        # the whole digest: a cut-down one lets two prepared commands share one approval
        return hashlib.sha256(json.dumps([command, cwd]).encode()).hexdigest()

    def approve_command(self, session_id: str, command: str, *, cwd: str) -> None:
        """Mark *command*, run in *cwd*, as approved for a session."""
        if session_id not in self._approved_commands:
            self._approved_commands[session_id] = set()
        command_hash = self.hash_command(command, cwd)
        self._approved_commands[session_id].add(command_hash)
        logger.info(f"Command approved for session {session_id} (hash: {command_hash})")

    def is_command_approved(self, session_id: str, command: str, *, cwd: str) -> bool:
        """Whether *command*, run in *cwd*, was approved before in this session."""
        if session_id not in self._approved_commands:
            return False
        command_hash = self.hash_command(command, cwd)
        return command_hash in self._approved_commands[session_id]

    def clear_session_approvals(self, session_id: str) -> None:
        """Clear all approved commands for a session."""
        self._approved_commands.pop(session_id, None)

    # -- durable pending-request store ------------------------------------------
    def _load_pending(self) -> dict[str, dict[str, Any]]:
        """Load the pending-request store from disk. Fail-OPEN: a missing, unreadable,
        or corrupt file yields an empty store — never crash the daemon on boot."""
        try:
            raw = self._persist_path.read_text(encoding="utf-8")
        except (OSError, FileNotFoundError):
            return {}
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            logger.warning(
                "pending_approvals store at %s is corrupt — starting empty",
                self._persist_path,
            )
            return {}
        if not isinstance(data, dict):
            return {}
        return self._prune_resolved(data)

    def _prune_resolved(
        self, store: dict[str, dict[str, Any]]
    ) -> dict[str, dict[str, Any]]:
        """Keep ALL pending requests + at most MAX_RESOLVED_RETAINED most-recent
        resolved ones. Decided records are retained so their decision holds across a
        restart (decided_status) but bounded so the store can't grow forever. 'Most recent' =
        by resolved_at (falls back to created_at) descending."""
        pending = {k: v for k, v in store.items() if v.get("status", "pending") == "pending"}
        resolved = [
            (k, v) for k, v in store.items() if v.get("status", "pending") != "pending"
        ]
        if len(resolved) <= self.MAX_RESOLVED_RETAINED:
            return store
        resolved.sort(
            key=lambda kv: str(kv[1].get("resolved_at") or kv[1].get("created_at") or ""),
            reverse=True,
        )
        kept = dict(resolved[: self.MAX_RESOLVED_RETAINED])
        kept.update(pending)
        return kept

    def _save_pending_locked(self) -> None:
        """Persist the store atomically (mkstemp + os.replace, matching escalation.py),
        decided records bounded first (``_prune_resolved``). MUST be called with
        self._lock held."""
        self._pending_requests = self._prune_resolved(self._pending_requests)
        try:
            self._persist_path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(
                dir=str(self._persist_path.parent), suffix=".tmp"
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(self._pending_requests, f, default=str)
                os.replace(tmp, self._persist_path)
            finally:
                # If replace succeeded the tmp is gone; unlink is a best-effort cleanup
                # for the write-failure path only.
                Path(tmp).unlink(missing_ok=True)
        except OSError as e:
            # Persistence is durability, not correctness — a disk error must not break
            # the live in-memory approval flow. Log and continue.
            logger.warning("failed to persist pending_approvals: %s", e)

    def store_pending_request(self, request_data: dict[str, Any]) -> None:
        """Store a pending permission request (durable — mirrored to disk)."""
        with self._lock:
            self._pending_requests[request_data["id"]] = request_data
            self._save_pending_locked()

    def get_pending_request(self, request_id: str) -> Optional[dict[str, Any]]:
        """The request with this ID while it is still undecided; None once it was
        decided (approve / deny / expired) or is unknown."""
        req = self._pending_requests.get(request_id)
        return req if req is not None and req.get("status", "pending") == "pending" else None

    def update_pending_request(self, request_id: str, updates: dict[str, Any]) -> None:
        """Update fields on a request (durable). A decision is final: the status of a
        request that is no longer pending is never changed, so a late or repeated
        decision cannot turn a denial or an expiry into an approval."""
        with self._lock:
            req = self._pending_requests.get(request_id)
            if req is None:
                return
            if "status" in updates and req.get("status", "pending") != "pending":
                logger.warning("PermissionManager: request %s already %s; status %r ignored",
                               request_id, req.get("status"), updates.get("status"))
                updates = {k: v for k, v in updates.items() if k != "status"}
            req.update(updates)
            self._save_pending_locked()

    def remove_pending_request(self, request_id: str) -> None:
        """Retire a request its gate is done with. It is NOT deleted: a decided record
        keeps its decision (approve / deny / expired) and one still pending is marked
        ``status='resolved'``, both with ``resolved_at``, so ``decided_status`` reads a
        (session, tool_call)'s decision across a daemon restart. Retained records are
        bounded by _prune_resolved on load and on save.

        get_pending_for_session and get_pending_request return only pending records, so
        a retired one never re-surfaces as a live prompt."""
        with self._lock:
            req = self._pending_requests.get(request_id)
            if req is None:
                return
            if req.get("status", "pending") == "pending":
                req["status"] = "resolved"
            req.setdefault("resolved_at", datetime.now().isoformat())
            self._save_pending_locked()

    def decided_status(self, session_id: str, tool_call_id: str) -> Optional[str]:
        """The decision recorded for this (session_id, tool_call_id): ``approve``,
        ``deny`` or ``expired`` (``resolved`` for one retired without a decision), or
        None when no decided record exists. The newest record wins. Read from the
        durable store, so it holds across a daemon restart: the external gate approves
        a replayed call only on ``approve`` and denies it on ``deny`` / ``expired``."""
        if not tool_call_id:
            return None
        found: Optional[dict[str, Any]] = None
        for req in self._pending_requests.values():
            if (req.get("session_id") == session_id and req.get("tool_call_id") == tool_call_id
                    and req.get("status", "pending") != "pending"):
                if found is None or str(req.get("created_at") or "") >= str(found.get("created_at") or ""):
                    found = req
        return str(found.get("status")) if found is not None else None

    def get_pending_for_session(self, session_id: str) -> list[dict[str, Any]]:
        """Return all still-pending permission requests for a session.

        Used by the reconnect/resume re-surface path (chat.py streaming-state):
        the durable store survives respawn, so when a session's transient
        ``_pending_question`` is gone but a request is still ``status=='pending'``
        and has a LIVE waiter, the frontend can re-render the approval prompt.

        Filters to ``status == 'pending'`` only — expired/resolved requests must
        never be re-surfaced. Returns a list (FIFO order of insertion).
        """
        return [
            req
            for req in self._pending_requests.values()
            if req.get("session_id") == session_id
            and req.get("status", "pending") == "pending"
        ]

    def has_live_waiter(self, request_id: str) -> bool:
        """True iff a ``wait_for_permission_decision`` coroutine is currently
        blocked on this request.

        This is the respawn-immune liveness signal: the event is registered on
        entry to ``wait_for_permission_decision`` and popped in its ``finally``
        (on decision, timeout, OR cancellation when the subprocess is killed and
        the hook task is torn down). So ``has_live_waiter`` is True only while a
        real awaiting hook exists to receive the decision — re-surfacing a
        request with no live waiter would let the user "approve" into the void.
        """
        return request_id in self._permission_events

    async def wait_for_permission_decision(
        self, request_id: str, timeout: int = PERMISSION_ANSWER_TIMEOUT_SECONDS
    ) -> str:
        """Wait for user permission decision.

        Args:
            request_id: The permission request ID
            timeout: Timeout in seconds (default 4 hours —
                     PERMISSION_ANSWER_TIMEOUT_SECONDS, matching the ask gate).
                     Bounded so an un-surfaced or unanswered prompt does not
                     hang the subprocess forever. The subprocess stays alive
                     in WAITING_INPUT state (protected from eviction) until the
                     decision arrives OR the timeout fires. A human may step
                     away (meal, meeting) and the HITL approval survives that;
                     the lifecycle WAITING_INPUT watchdog (4h05m, strictly
                     greater) is the ultimate backstop for a truly-stuck slot.

        Returns:
            'approve', 'deny', or 'timeout'. ``'timeout'`` is a DISTINCT
            sentinel (not folded into 'deny') so the caller can emit a visible
            "审批超时" message — a timeout is a different user-facing event than
            an explicit denial. The caller is responsible for treating
            'timeout' as deny-equivalent for the SDK decision while surfacing
            the distinct reason.
        """
        # publish_prompt registers the event (so the prompt is live from the
        # moment it is on the board); a direct caller gets one here.
        event = self._permission_events.setdefault(request_id, asyncio.Event())

        try:
            await asyncio.wait_for(event.wait(), timeout=timeout)
            return self._permission_results.get(request_id, "deny")
        except asyncio.TimeoutError:
            # Update in-memory pending request with expired status
            self.update_pending_request(request_id, {"status": "expired"})
            return "timeout"
        except asyncio.CancelledError:
            # The awaiting hook coroutine was cancelled BEFORE the user decided —
            # e.g. the SDK cancelled the detached PreToolUse control-request task
            # (control_cancel_request) while the session sat in WAITING_INPUT. The
            # finally below then pops _pending_requests, so a later approve reads
            # "request not found" and the session's _pending_tool_use_id is left
            # stranded (approve-into-void deadlock, run_65f317db). This used to be
            # SILENT — log it so the desync is diagnosable, then re-raise (a cancel
            # must never be swallowed). The send-path / lifecycle / approve-endpoint
            # dead-waiter reap (has_live_waiter==False) is what actually recovers
            # the session; this log is the breadcrumb that explains WHY it fired.
            logger.warning(
                "PermissionManager: wait_for_permission_decision CANCELLED before "
                "decision for request_id=%s — popping pending request (waiter is now "
                "dead; session recovery relies on has_live_waiter==False reap)",
                request_id,
            )
            raise
        finally:
            self._permission_events.pop(request_id, None)
            self._permission_results.pop(request_id, None)
            # A request left undecided (the CancelledError branch above, or a caller
            # that decides without writing a status) leaves memory here; the
            # CancelledError branch INTENTIONALLY relies on this pop (it is the desync
            # source, not a leak) — recovery is via the has_live_waiter reap. A decided
            # one (approve / deny / expired written to its status) stays in the durable
            # store, bounded by _prune_resolved, so its decision survives a restart.
            with self._lock:
                req = self._pending_requests.get(request_id)
                if req is not None and req.get("status", "pending") == "pending":
                    self._pending_requests.pop(request_id, None)
            self._drop_prompt(request_id)

    def pop_decided_by(self, request_id: str) -> "str | None":
        """Who made the decision the gate just received: ``person`` or ``host``; None when
        nothing was recorded (never read as the person's)."""
        return self._decided_by.pop(request_id, None)

    def set_permission_decision(self, request_id: str, decision: str, by: str) -> None:
        """Set the permission decision and signal waiting tasks. *by* (required): who
        decided, ``person`` (a caller the route checked, ``session_router``) or ``host``
        (on a Hive, the agent that dispatched the run, design 2026-10-31-hive-approvals
        §2.4); kept with the decision for the gate that waits (``pop_decided_by``), so it
        never outlives the decision it belongs to. Anything else is a ValueError."""
        if by not in ("person", "host"):
            raise ValueError(f"a permission decision is the person's or the host's, not {by!r}")
        self._permission_results[request_id] = decision
        if request_id in self._permission_events:
            self._decided_by[request_id] = by
            self._permission_events[request_id].set()
        else:
            # No waiter — clean up immediately to prevent memory leak
            self._permission_results.pop(request_id, None)
            self._decided_by.pop(request_id, None)
        # Decided: off the board now, not when the waiter's finally runs.
        self._drop_prompt(request_id)

    def is_open(self, request_id: str) -> bool:
        """A hook is blocked on this request and it has not been decided."""
        return (request_id in self._permission_events
                and request_id not in self._permission_results)

    # ------------------------------------------------------------------
    # The prompt board
    # ------------------------------------------------------------------

    @staticmethod
    def _prompt_key(item: dict[str, Any]) -> Optional[str]:
        key = item.get("requestId") or item.get("tool_use_id")
        return str(key) if key else None

    def publish_prompt(self, session_id: str, item: dict[str, Any]) -> None:
        """Put a prompt on the session's board and wake its readers.

        A permission prompt's waiter is registered here, so the prompt is live
        (``has_live_waiter``) from the moment a reader can see it. An
        AskUserQuestion prompt (``kind == "ask_user_question"``) is live while
        ask_question_manager holds its waiter (the gate registers it first).
        """
        key = self._prompt_key(item)
        if not key:
            raise ValueError("a prompt needs a requestId or tool_use_id")
        if item.get("kind") != "ask_user_question":
            self._permission_events.setdefault(key, asyncio.Event())
        self._prompts.setdefault(session_id, {})[key] = item
        logger.info("Published prompt %s for session %s", key, session_id)
        self._wake(session_id)

    def _prompt_live(self, item: dict[str, Any]) -> bool:
        key = self._prompt_key(item) or ""
        if item.get("kind") == "ask_user_question":
            from core.ask_question_manager import ask_question_manager as _aqm
            return _aqm.is_open(key)
        return self.is_open(key)

    def session_of_prompt(self, key: str) -> Optional[str]:
        """The session whose board holds the prompt ``key`` (a requestId or an
        AskUserQuestion tool_use_id), None when no board holds it."""
        for session_id, board in list(self._prompts.items()):
            if key in board:
                return session_id
        return None

    def prompt_session_ids(self) -> list[str]:
        """Sessions that currently have something on their board (the Hive bridge
        walks these to mirror open prompts; ``open_prompts`` drops dead ones)."""
        return list(self._prompts)

    def open_prompts(self, session_id: str) -> list[dict[str, Any]]:
        """The session's prompts that are live and undecided, oldest first.
        Prompts whose waiter is gone are dropped from the board here."""
        board = self._prompts.get(session_id)
        if not board:
            return []
        out = []
        for key, item in list(board.items()):
            if self._prompt_live(item):
                out.append(item)
            else:
                board.pop(key, None)
        if not board:
            self._prompts.pop(session_id, None)
        return out

    def wait_prompt_change(self, session_id: str) -> "asyncio.Future[None]":
        """A future resolved at the next change of the session's board. It carries
        no data: cancel it freely, then read ``open_prompts``. Register it BEFORE
        reading the board, so a publish in between is not missed."""
        fut: "asyncio.Future[None]" = asyncio.get_running_loop().create_future()
        waiters = self._board_waiters.setdefault(session_id, [])
        waiters[:] = [w for w in waiters if not w.done()]
        waiters.append(fut)
        return fut

    def _wake(self, session_id: str) -> None:
        for fut in self._board_waiters.pop(session_id, []):
            if not fut.done():
                fut.set_result(None)

    def _drop_prompt(self, key: str) -> None:
        for sid, board in list(self._prompts.items()):
            if board.pop(key, None) is not None:
                if not board:
                    self._prompts.pop(sid, None)
                self._wake(sid)

    def close_prompt(self, key: str) -> None:
        """Take a prompt off the board (its question was answered)."""
        self._drop_prompt(key)

    async def request_decision(
        self, session_id: str, item: dict[str, Any],
        timeout: int = PERMISSION_ANSWER_TIMEOUT_SECONDS,
    ) -> str:
        """Publish a permission prompt and wait for its decision, as one step:
        'approve', 'deny' or 'timeout'. The prompt leaves the board when it is
        decided, times out, or this wait is cancelled."""
        key = self._prompt_key(item)
        self.publish_prompt(session_id, item)
        try:
            return await self.wait_for_permission_decision(key, timeout=timeout)
        finally:
            self._drop_prompt(key)

    def clear_session(self, session_id: str) -> None:
        """Drop the session's board and its readers' futures (session end)."""
        self._prompts.pop(session_id, None)
        for fut in self._board_waiters.pop(session_id, []):
            if not fut.done():
                fut.cancel()


# Module-level singleton
permission_manager = PermissionManager()
