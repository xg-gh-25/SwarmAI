"""Session lifecycle hook framework for post-session-close behaviors.

This module provides a general-purpose hook system that fires registered
callbacks when sessions truly close (TTL expiry, explicit delete, backend
shutdown). It is intentionally memory-agnostic — any post-session behavior
can be registered as a hook.

Key public symbols:

- ``HookContext``                   — Frozen dataclass with session metadata
                                      passed to every hook on fire.
- ``SessionLifecycleHook``         — Runtime-checkable Protocol defining the
                                      hook interface (``name`` property +
                                      ``async execute(context)`` method).
- ``SessionLifecycleHookManager``  — Manages registration and sequential,
                                      error-isolated execution of hooks at
                                      session lifecycle events.

Design decisions:
- Hooks execute in registration order so dependencies can be expressed
  (e.g., DailyActivity extraction before distillation trigger).
- Each hook is error-isolated: a failing hook logs the error and does not
  prevent subsequent hooks from running.
- Per-hook timeout via ``asyncio.wait_for`` prevents any single hook from
  blocking session cleanup indefinitely.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Protocol, runtime_checkable

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class HookContext:
    """Immutable context passed to every post-session-close hook.

    Built from ``SessionUnit`` state (for TTL / shutdown triggers)
    or from the database (for explicit delete trigger).

    Attributes:
        session_id:         The session being closed.
        agent_id:           Agent that owned the session.
        message_count:      Number of messages in the conversation.
        session_start_time: ISO 8601 timestamp of session creation.
        session_title:      Session title for commit messages / headers.
    """

    session_id: str
    agent_id: str
    message_count: int
    session_start_time: str  # ISO 8601
    session_title: str
    #: set by DELETE /sessions/{id}: the session's records are being deleted while
    #: the hooks run (a hook that reads them would see a half-deleted session)
    deleting: bool = False
    #: Immutable provenance events available to every extractor. Empty means the
    #: extractor must use the conservative session-ledger taint fallback.
    input_event_ids: tuple[str, ...] = ()
    #: the SDK session id of the session's CLI conversation, so the after-session
    #: review can resume a fork of it (2026-10-29-cdf-session-review.md §16)
    sdk_session_id: str | None = None
    #: one of the sessions the startup scan queued together: the hooks about the whole
    #: workspace run once for all of them, after the last (``BackgroundHookExecutor``)
    backlog: bool = False


@runtime_checkable
class SessionLifecycleHook(Protocol):
    """Protocol that all session lifecycle hooks must implement.

    Hooks are registered with ``SessionLifecycleHookManager`` and executed
    sequentially when a ``post_session_close`` event fires.  Each hook
    receives a ``HookContext`` with session metadata.

    Implementors must provide:
    - A ``name`` property returning a human-readable identifier (used in
      log messages).
    - An ``async execute(context)`` method containing the hook logic.

    A hook whose work is about the whole workspace, not about the session it is given,
    says so with a class attribute ``workspace_wide = True``.
    """

    @property
    def name(self) -> str:
        """Human-readable hook identifier for logging."""
        ...

    async def execute(self, context: HookContext) -> None:
        """Run the hook logic for the given session context."""
        ...


class SessionLifecycleHookManager:
    """Manages registration and execution of session lifecycle hooks.

    Hooks are registered at startup and executed in registration order
    when a ``post_session_close`` event fires.  Each hook is
    error-isolated: a failing hook logs the error and does not prevent
    subsequent hooks from running.

    Args:
        timeout_seconds: Per-hook timeout enforced via
            ``asyncio.wait_for``.  Defaults to 30 seconds.
    """

    def __init__(self, timeout_seconds: float = 30.0) -> None:
        self._hooks: list[SessionLifecycleHook] = []
        self._timeout = timeout_seconds

    def timeout_for(self, hook: SessionLifecycleHook) -> float:
        """The hook's own ``timeout_seconds`` when it declares one, else the default.

        A hang guard: a hook whose normal work takes longer (several model calls)
        says so on the class instead of being cut by the shared default."""
        own = getattr(hook, "timeout_seconds", None)
        return float(own) if isinstance(own, (int, float)) and own > 0 else self._timeout

    def register(self, hook: SessionLifecycleHook) -> None:
        """Register a hook.  Hooks execute in registration order."""
        self._hooks.append(hook)

    async def fire_post_session_close(self, context: HookContext) -> None:
        """Execute all registered hooks for a session close event.

        Each hook runs in sequence.  If a hook raises, the error is
        logged and execution continues with the next hook.  Per-hook
        timeout is enforced via ``asyncio.wait_for``.
        """
        for hook in self._hooks:
            try:
                await asyncio.wait_for(
                    hook.execute(context),
                    timeout=self.timeout_for(hook),
                )
                logger.info(
                    "Hook '%s' completed for session %s",
                    hook.name,
                    context.session_id,
                )
            except asyncio.TimeoutError:
                logger.error(
                    "Hook '%s' timed out for session %s",
                    hook.name,
                    context.session_id,
                )
            except Exception as exc:
                logger.error(
                    "Hook '%s' failed for session %s: %s",
                    hook.name,
                    context.session_id,
                    exc,
                    exc_info=True,
                )


class _HookWorkItem:
    """Internal work item for the hook serialization queue.

    Each item represents a full hook chain (``fire()``).  The worker
    processes items one at a time, guaranteeing no two hook executions
    overlap.
    """

    __slots__ = ("context", "skip_hooks")

    def __init__(
        self,
        context: HookContext,
        skip_hooks: list[str] | None = None,
    ) -> None:
        self.context = context
        self.skip_hooks = skip_hooks


class BackgroundHookExecutor:
    """Fire-and-forget hook execution, serialized through a single queue.

    All hook work (``fire()``, a full hook chain) is enqueued and
    processed one at a time by a single background worker.  This prevents concurrent hook runs
    across sessions, eliminating race conditions on shared resources
    (git index, DailyActivity files, EVOLUTION_CHANGELOG).

    The chat path (session cleanup, shutdown, idle check) never blocks
    waiting for hook completion — ``fire()`` returns immediately after
    enqueuing.

    A shared ``git_lock`` serializes git operations within hooks that
    need it (e.g. ``WorkspaceAutoCommitHook``).

    On shutdown, ``drain()`` signals the worker to stop, gives pending
    hooks a bounded grace period, then cancels stragglers.

    Key design decisions:
    - ``fire()`` enqueues and returns immediately — caller is never
      blocked.
    - A single ``_worker`` task processes items sequentially — no two
      hook executions overlap across sessions.
    - Each item is fully error-isolated — a failing hook does not
      affect the chat experience or other hooks.
    - A chain that ran to its end is recorded on its session with how far it covered it
      (``db.record_hooks``), so the startup scan does not queue it again. A chain cut by
      a shutdown or a crash is not recorded; a hook that failed or timed out inside a
      finished chain does not change that.
    - The sessions of a startup backlog (``HookContext.backlog``) each run their own
      hooks; the ``workspace_wide`` ones run once, after the last of them.
    - ``drain()`` is only called once during shutdown, with a bounded
      timeout.  Hooks that don't finish are cancelled — they are
      designed to be idempotent and will retry next session/startup.
    """

    def __init__(self, hook_manager: SessionLifecycleHookManager) -> None:
        self._hook_manager = hook_manager
        self._pending: set[asyncio.Task] = set()
        self._git_lock = asyncio.Lock()
        # unbounded: one item per session or single hook; a bound of 100 dropped a
        # session's hooks (its summary, ToDos and review request) when it filled
        self._queue: asyncio.Queue[_HookWorkItem | None] = asyncio.Queue()
        self._worker_task: asyncio.Task | None = None
        self._started = False
        # Per-hook status tracking: {hook_name: {last_run, last_status, total_runs, total_errors}}
        self._hook_stats: dict[str, dict] = {}
        # backlog sessions queued and not run yet
        self._backlog_left = 0

    def start(self) -> None:
        """Start the background worker that processes the hook queue.

        Must be called once after construction (typically at app startup).
        Safe to call multiple times — subsequent calls are no-ops.
        """
        if self._started:
            return
        self._started = True
        self._worker_task = asyncio.create_task(
            self._worker(), name="hook-queue-worker"
        )

    def _ensure_started(self) -> None:
        """Auto-start the worker on first enqueue if not already started.

        This provides backward compatibility — callers that don't
        explicitly call ``start()`` still get a working executor.
        """
        if not self._started:
            self.start()

    @property
    def hooks(self) -> list[SessionLifecycleHook]:
        """Access registered hooks (for selective firing)."""
        return self._hook_manager._hooks

    @property
    def git_lock(self) -> asyncio.Lock:
        """Shared lock for serializing git operations across hooks."""
        return self._git_lock

    def get_status(self) -> dict:
        """Return status of the hook executor and per-hook last-run info."""
        hook_statuses = []
        for hook in self._hook_manager._hooks:
            stats = self._hook_stats.get(hook.name, {})
            hook_statuses.append({
                "name": hook.name,
                "last_run": stats.get("last_run"),
                "last_status": stats.get("last_status", "never"),
                "total_runs": stats.get("total_runs", 0),
                "total_errors": stats.get("total_errors", 0),
                "consecutive_failures": stats.get("consecutive_failures", 0),
            })
        return {
            "worker_running": self._started and self._worker_task is not None
                              and not self._worker_task.done(),
            "queue_size": self._queue.qsize(),
            "hooks": hook_statuses,
        }

    # Consecutive failures above this threshold trigger a CRITICAL log.
    # This catches scenarios like PyInstaller archive corruption where
    # a hook fails deterministically on every invocation for hours
    # without anyone noticing (e.g. a post-session hook's zlib
    # errors 2026-04-30 through 2026-05-01).
    CONSECUTIVE_FAILURE_ALERT_THRESHOLD: int = 3

    def _record_hook_result(
        self, hook_name: str, success: bool, error_msg: str = "",
        is_timeout: bool = False,
    ) -> None:
        """Record a hook execution result for status reporting.

        When a hook fails ``CONSECUTIVE_FAILURE_ALERT_THRESHOLD`` times
        in a row, emits a CRITICAL log so the issue surfaces immediately
        instead of silently accumulating for days.
        """
        stats = self._hook_stats.setdefault(hook_name, {
            "last_run": None, "last_status": "never",
            "total_runs": 0, "total_errors": 0,
            "consecutive_failures": 0, "last_error": "",
        })
        stats["last_run"] = datetime.now(timezone.utc).isoformat()
        stats["total_runs"] += 1

        if success:
            stats["last_status"] = "success"
            stats["consecutive_failures"] = 0
            stats["last_error"] = ""
        else:
            stats["last_status"] = "error"
            stats["total_errors"] += 1
            stats["consecutive_failures"] += 1
            stats["last_error"] = error_msg[:200] if error_msg else ""

            if stats["consecutive_failures"] >= self.CONSECUTIVE_FAILURE_ALERT_THRESHOLD:
                # A timeout is graceful-degrade, not a deterministic fault: the
                # hook ran out of wall-clock budget (e.g. a slow Bedrock embed)
                # and its work is DELTA/self-healing — it picks up next session.
                # Escalating that to CRITICAL "investigate immediately" is a
                # false alarm (context_health timed out ×6/day under Bedrock
                # latency, none of it an actual fault). Reserve CRITICAL for hard
                # faults (archive corruption, missing dependency, config error)
                # that fail deterministically forever. NB: discriminate on the
                # explicit is_timeout flag set by the TimeoutError handler, NOT
                # on the error text — a real fault whose message merely contains
                # "timeout" (e.g. botocore ReadTimeoutError from a MISconfigured
                # endpoint, a SQLite lock-wait) must still escalate.
                if is_timeout:
                    logger.warning(
                        "Hook '%s' has timed out %d consecutive times "
                        "(budget exhausted, work deferred to next session — "
                        "self-healing, not a fault).",
                        hook_name,
                        stats["consecutive_failures"],
                    )
                else:
                    logger.critical(
                        "Hook '%s' has failed %d consecutive times. "
                        "Last error: %s. This is NOT transient — "
                        "investigate immediately (archive corruption? "
                        "missing dependency? config error?).",
                        hook_name,
                        stats["consecutive_failures"],
                        stats["last_error"] or "(no message)",
                    )

    def fire(self, context: HookContext, skip_hooks: list[str] | None = None) -> None:
        """Enqueue all hooks for serialized background execution.

        Returns immediately — the caller is never blocked.  The work
        item is processed by the single background worker, ensuring
        hooks from different sessions do not run concurrently.

        Args:
            context: Session metadata for the hooks.
            skip_hooks: Optional list of hook names to skip (e.g.
                ``["daily_activity_extraction"]`` when activity was
                already extracted by the idle trigger).
        """
        self._ensure_started()
        if context.backlog:
            self._backlog_left += 1
        item = _HookWorkItem(context=context, skip_hooks=skip_hooks)
        self._queue.put_nowait(item)

    @property
    def pending_count(self) -> int:
        """Number of hook items queued plus any currently executing.

        Includes: items waiting in the queue + 1 if the worker is
        actively processing an item (worker task alive and queue was
        non-empty when it last dequeued).
        """
        queued = self._queue.qsize()
        worker_active = (
            self._worker_task is not None
            and not self._worker_task.done()
        )
        # If worker is active, it's either processing an item or waiting
        # for the next one.  Count it as 1 additional pending item when
        # there are queued items or the worker just started.
        return queued + (1 if worker_active else 0)

    async def drain(self, timeout: float = 10.0) -> tuple[int, int]:
        """Signal the worker to stop and wait for pending hooks.

        Called once during shutdown.  Returns ``(completed, cancelled)``
        counts.  A chain cut here, or still queued, is not recorded on its
        session (``db.record_hooks``): the next startup scan queues it again.
        """
        # Send sentinel to tell worker to exit after current queue
        self._queue.put_nowait(None)

        tasks_to_wait: set[asyncio.Task] = set()
        if self._worker_task and not self._worker_task.done():
            tasks_to_wait.add(self._worker_task)
        tasks_to_wait.update(self._pending)

        if not tasks_to_wait:
            return (0, 0)

        logger.info(
            "Draining hook executor (queue=%d, in-flight=%d, timeout=%ds)",
            self._queue.qsize(),
            len(self._pending),
            timeout,
        )

        done, still_pending = await asyncio.wait(
            tasks_to_wait, timeout=timeout
        )

        for task in still_pending:
            task.cancel()

        # Brief wait for cancellation to propagate
        if still_pending:
            await asyncio.wait(still_pending, timeout=2.0)

        logger.info(
            "Hook drain complete: %d done, %d cancelled",
            len(done),
            len(still_pending),
        )
        return (len(done), len(still_pending))

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _worker(self) -> None:
        """Single background worker that processes hook items sequentially.

        Runs forever until a ``None`` sentinel is received (from
        ``drain()``) or the task is cancelled.  Each item is executed
        in its own error-isolated wrapper — a failing hook never
        crashes the worker.
        """
        logger.info("Hook queue worker started")
        try:
            while True:
                item = await self._queue.get()
                if item is None:
                    # Sentinel — drain remaining items then exit
                    await self._drain_remaining()
                    break
                await self._process_item(item)
                self._queue.task_done()
        except asyncio.CancelledError:
            logger.info("Hook queue worker cancelled (shutdown)")
            return
        except Exception as exc:
            logger.error("Hook queue worker crashed: %s", exc, exc_info=True)
        finally:
            logger.info("Hook queue worker stopped")

    async def _drain_remaining(self) -> None:
        """Process any remaining items in the queue after sentinel."""
        while not self._queue.empty():
            try:
                item = self._queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            if item is None:
                continue
            await self._process_item(item)
            self._queue.task_done()

    async def _process_item(self, item: _HookWorkItem) -> None:
        """Execute a single work item: a full hook chain, or a backlog session's own
        hooks, then the workspace-wide ones when it was the backlog's last."""
        context, skip = item.context, set(item.skip_hooks or ())
        if not context.backlog:
            await self._run_session(context, skip)
            return
        self._backlog_left -= 1
        wide = {h.name for h in self._hook_manager._hooks if getattr(h, "workspace_wide", False)}
        finished = await self._run_session(context, skip | wide)
        if finished and wide and self._backlog_left == 0:
            await self._run_all_safe(
                context, skip | {h.name for h in self._hook_manager._hooks if h.name not in wide})

    async def _run_session(self, context: HookContext, skip: set[str]) -> bool:
        """The session's chain, recorded when it ran to its end. Returns whether it did.

        How far it covers is read before the first hook: a message written while the
        hooks run may have been missed by one of them."""
        rev = None if context.deleting else await self._last_message_rev(context.session_id)
        finished = await self._run_all_safe(context, skip)
        if finished and rev is not None:
            try:
                from database import db
                await db.record_hooks(context.session_id, rev)
            except Exception as exc:  # noqa: BLE001 — not recorded: run once more after a restart
                logger.warning("Hook chain of session %s not recorded: %s", context.session_id, exc)
        return finished

    @staticmethod
    async def _last_message_rev(session_id: str) -> int | None:
        try:
            from database import db
            return await db.last_message_rev(session_id)
        except Exception as exc:  # noqa: BLE001 — unknown: the chain runs and is not recorded
            logger.warning("Last message of session %s unreadable: %s", session_id, exc)
            return None

    async def _run_all_safe(
        self,
        context: HookContext,
        skip_hooks: set[str] | None = None,
    ) -> bool:
        """Run hooks sequentially with full error isolation. Returns False when the chain
        was cancelled, True when it ran to its end.

        Adds duration tracking and explicit CancelledError handling
        for observability during shutdown drain.  Since Python 3.9,
        CancelledError is a BaseException — the existing ``except
        Exception`` does NOT catch it, so cancellation already works
        correctly.  The explicit handler adds logging only.
        """
        skip_set = skip_hooks or set()
        t0 = time.monotonic()
        completed = 0
        try:
            for hook in self._hook_manager._hooks:
                if hook.name in skip_set:
                    continue
                try:
                    await asyncio.wait_for(
                        hook.execute(context),
                        timeout=self._hook_manager.timeout_for(hook),
                    )
                    completed += 1
                    self._record_hook_result(hook.name, True)
                    logger.info(
                        "Background hook '%s' completed for session %s",
                        hook.name,
                        context.session_id,
                    )
                except asyncio.TimeoutError:
                    self._record_hook_result(hook.name, False, "timeout", is_timeout=True)
                    logger.error(
                        "Background hook '%s' timed out for session %s",
                        hook.name,
                        context.session_id,
                    )
                except asyncio.CancelledError:
                    logger.info(
                        "Background hook '%s' cancelled for session %s (shutdown)",
                        hook.name,
                        context.session_id,
                    )
                    raise  # Re-raise to let task cancellation propagate
                except Exception as exc:
                    self._record_hook_result(hook.name, False, str(exc))
                    logger.error(
                        "Background hook '%s' failed for session %s: %s",
                        hook.name,
                        context.session_id,
                        exc,
                        exc_info=True,
                    )
        except asyncio.CancelledError:
            elapsed = time.monotonic() - t0
            logger.info(
                "Hook task cancelled for session %s after %.1fs (%d hooks completed)",
                context.session_id,
                elapsed,
                completed,
            )
            return False
        elapsed = time.monotonic() - t0
        logger.info(
            "All hooks completed for session %s in %.1fs (%d hooks)",
            context.session_id,
            elapsed,
            completed,
        )
        return True


def register_default_hooks(manager: "SessionLifecycleHookManager", *, git_lock: Any,
                           summarization_pipeline: Any, compliance_tracker: Any) -> list[str]:
    """Register the product's post-session hooks on *manager*, in order; returns their
    names. Order matters: DailyActivity remains the working-memory product; S2 is the
    only semantic session extractor. The CDF kick is registered last by the caller,
    after the session registry exists.

    A worker Hive (core/app_role) registers the S2/S7 extraction only: the other hooks
    write its own cognition (DailyActivity, AGENTS.md, SkillEvals), commit its workspace
    or move ToDos nobody there has (design 2026-10-29-hive-run-record-and-worker-role
    §3.2)."""
    from core.app_role import is_worker
    from core.ingestion.sources.s2_session import SessionExtractionHook
    if is_worker():
        hook = SessionExtractionHook()
        manager.register(hook)
        return [hook.name]
    from hooks.auto_commit_hook import WorkspaceAutoCommitHook
    from hooks.context_health_hook import ContextHealthHook
    from hooks.daily_activity_hook import DailyActivityExtractionHook
    from hooks.todo_lifecycle_hook import TodoLifecycleHook

    hooks: list[Any] = [
        DailyActivityExtractionHook(summarization_pipeline=summarization_pipeline,
                                    compliance_tracker=compliance_tracker),
        SessionExtractionHook(),
        # the shared git lock prevents .git/index.lock contention
        WorkspaceAutoCommitHook(git_lock=git_lock),
        ContextHealthHook(),
        TodoLifecycleHook(),
    ]
    # SkillMetricsHook: records skill invocation metrics post-session
    try:
        from hooks.skill_metrics_hook import SkillMetricsHook
        hooks.append(SkillMetricsHook())
    except Exception as exc:  # noqa: BLE001 — one optional hook never stops the others
        logger.warning("SkillMetricsHook registration failed: %s", exc)
    for hook in hooks:
        manager.register(hook)
    return [h.name for h in hooks]
