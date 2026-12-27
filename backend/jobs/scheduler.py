"""
Swarm Job Scheduler — Core Engine

Product-level scheduler that evaluates and executes due jobs.
Runs in-process in the backend (main.py's scheduler loop), or from the CLI below.

How a tick runs (``run_scheduler``): the short jobs that are due run one after another on
the tick's thread. A job declared ``long_running`` (jobs/models.py ``Job``) is handed to a
worker of its own, one long job at a time, and the tick does not wait for it, so the jobs
due every few minutes keep running beside it.

What holds for every path that runs a job (a tick, Run now, ``--run-now`` in a process of
its own; all go through ``_run``):

- a job's record is written as soon as that job ended, and the write replaces only that
  record (``_record_end``): nothing saves a whole snapshot of the state;
- one job never runs twice at once in this process: a tick skips a job that is running or
  waiting for the long worker, Run now refuses it (``JobAlreadyRunning``). ``--run-now`` of
  a long job is handed to the running backend, so it outlives the command. A due job is
  checked again when its turn comes, so one that ran meanwhile does not run again;
- an ``after:`` job runs once for a run of its parent (a slow one for the newest run), and an
  ``on:`` job once for an event, by what its record and the event say it answered, never by
  which ended first;
- a job the backend's shutdown broke off leaves no record and is due again
  (executor.stop_jobs);
- a record that could not be written is kept in memory, counts there, and is written with
  the next one or at the next tick (``_unsaved``).

Usage (standalone CLI — backwards compatible):
    python -m backend.jobs.scheduler               # Normal run
    python -m backend.jobs.scheduler --dry-run     # Show what would run
    python -m backend.jobs.scheduler --run-now JOB # Force-run
    python -m backend.jobs.scheduler --status      # Show state
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import yaml

from core.run_lock import atomic_write_json

from .models import Feed, FeedType, Job, JobResult, JobSafety, JobState, SchedulerState
from .executor import (
    FILE_WRITE_TOOLS, execute_job, file_lock, not_started, shutdown_count,
    _FAILURE_ALERT_THRESHOLD,
)
from .cron_utils import is_cron_due
from .job_manager import save_yaml
from .paths import (
    STATE_FILE, CONFIG_FILE, USER_JOBS_FILE,
)
from .system_jobs import get_all_system_jobs, SYSTEM_JOB_IDS

# Logging — only configure if running standalone (not imported by backend)
logger = logging.getLogger("swarm.jobs.scheduler")


def load_config() -> dict:
    """Load config.yaml."""
    if not CONFIG_FILE.exists():
        logger.error(f"Config not found: {CONFIG_FILE}")
        sys.exit(1)
    with open(CONFIG_FILE) as f:
        return yaml.safe_load(f) or {}


def load_feeds(config: dict) -> list[Feed]:
    """Parse feed definitions from config."""
    feeds = []
    for fd in config.get("feeds", []):
        try:
            feeds.append(Feed(
                id=fd["id"],
                name=fd["name"],
                type=FeedType(fd["type"]),
                config=fd.get("config", {}),
                tags=fd.get("tags", []),
                enabled=fd.get("enabled", True),
                managed_by=fd.get("managed_by", "manual"),
            ))
        except Exception as e:
            logger.warning(f"Skipping invalid feed '{fd.get('id', '?')}': {e}")
    return feeds


#: job config keys the executor no longer reads (design 2026-11-20-inbox §10): the
#: auth-failure ``fallback_script`` (+ its ``fallback_cwd``) and ``output_as_signals``.
RETIRED_CONFIG_KEYS = ("fallback_script", "fallback_cwd", "output_as_signals")


#: safety keys nothing ever read, removed from JobSafety: ``allow_write`` / ``allow_send``
RETIRED_SAFETY_KEYS = ("allow_write", "allow_send")


def _warn_retired_config_keys(job_id: str, config: dict, safety: "dict | None" = None) -> None:
    """Log one warning when a user job's config or safety block still carries a retired
    key; the job loads unchanged otherwise (the key is ignored, never silently dropped)."""
    found = [k for k in RETIRED_CONFIG_KEYS if isinstance(config, dict) and k in config]
    found += [f"safety.{k}" for k in RETIRED_SAFETY_KEYS if isinstance(safety, dict) and k in safety]
    if found:
        logger.warning(
            "Job '%s': config key(s) %s are no longer supported and are ignored",
            job_id, ", ".join(found),
        )
    tools = (safety or {}).get("allowed_tools") if isinstance(safety, dict) else None
    file_tools = [t for t in (tools or []) if isinstance(t, str)
                  and t.split("(", 1)[0].strip() in FILE_WRITE_TOOLS]
    if file_tools:
        logger.warning(
            "Job '%s': %s in allowed_tools are never given to a job; it writes through "
            "its result or through sandboxed Bash", job_id, ", ".join(file_tools),
        )


#: the system jobs a worker Hive runs (core/app_role); an allowlist, so a new job is off there.
#: Not ``log-patrol`` (it reads backend-daemon.log, which a Hive does not write) nor
#: ``session-health-probe`` (its alert needs notify-channels.yaml, which a Hive does not have;
#: the stalled streams and memory pressure it looks for are in the Hive's admission-state, which
#: the Host reads): on any worker Hive, EC2 or SSH machine alike
WORKER_SYSTEM_JOBS = frozenset({"worktree-sweep", "records-sweep"})


#: a user's script whose own declared time limit is longer than this (seconds) is long: the
#: tick may be held no longer than the shortest interval jobs are scheduled at, */5
SHORT_SCRIPT_S = 300


def _user_job_is_long(job_type: str, safety: JobSafety, declared: "dict | None") -> bool:
    """Whether a user's job runs on the long worker (``Job.long_running``). An agent task
    always: it is a model session, bounded only by its own time limit (two hours when the
    jobs file sets none). A script when the jobs file gives it a limit over SHORT_SCRIPT_S,
    which says it may take that long; a script without one is short, as most are."""
    if job_type == "agent_task":
        return True
    return (job_type == "script" and "timeout_seconds" in (declared or {})
            and safety.timeout_seconds > SHORT_SCRIPT_S)


def load_jobs() -> list[Job]:
    """Load system jobs (from code) + user jobs (from user-jobs.yaml).

    System jobs are defined in system_jobs.py (product-level code).
    User jobs live in SwarmWS/Services/swarm-jobs/user-jobs.yaml.
    Duplicate IDs across sources are rejected with a warning.
    """
    all_jobs: list[Job] = list(get_all_system_jobs())
    seen_ids: set[str] = set(SYSTEM_JOB_IDS)
    from core.app_role import is_worker
    if is_worker():
        # a worker Hive runs only the operational jobs it needs; every other job, and
        # any job added later, writes cognition it must not keep (design
        # 2026-10-29-hive-run-record-and-worker-role §3.2). No user jobs either.
        return [j for j in all_jobs if j.id in WORKER_SYSTEM_JOBS]

    # Load user jobs from YAML
    if USER_JOBS_FILE.exists():
        try:
            with open(USER_JOBS_FILE) as f:
                data = yaml.safe_load(f) or {}
        except Exception as e:
            logger.warning(f"Failed to load user jobs: {e}")
            return all_jobs

        for jd in data.get("jobs", []):
            try:
                job_id = jd["id"]
                if job_id in seen_ids:
                    logger.warning(f"Duplicate job ID '{job_id}' in user-jobs.yaml — skipped")
                    continue

                safety = JobSafety(**jd["safety"]) if "safety" in jd else JobSafety()
                _warn_retired_config_keys(job_id, jd.get("config") or {}, jd.get("safety"))

                all_jobs.append(Job(
                    id=job_id,
                    name=jd["name"],
                    type=jd["type"],
                    schedule=jd["schedule"],
                    enabled=jd.get("enabled", True),
                    category=jd.get("category", "user"),
                    config=jd.get("config", {}),
                    safety=safety,
                    long_running=_user_job_is_long(jd["type"], safety, jd.get("safety")),
                ))
                seen_ids.add(job_id)
            except Exception as e:
                logger.warning(f"Skipping invalid user job '{jd.get('id', '?')}': {e}")

    _warn_missing_dependencies(all_jobs)
    return all_jobs


def _warn_missing_dependencies(jobs: list[Job]) -> None:
    """One warning per user job scheduled ``after:<id>`` of a job that is not loaded (a
    removed system job such as the retired signal chain, or a typo): it would never run
    again once its dependency's last run is pruned from state."""
    ids = {j.id for j in jobs}
    for job in jobs:
        if job.category == "user" and job.schedule.startswith("after:"):
            dep = job.schedule[len("after:"):].strip()
            if dep not in ids:
                logger.warning(
                    "Job '%s' runs after '%s', which is not a known job: it will not run",
                    job.id, dep,
                )


def load_state() -> SchedulerState:
    """Load persistent state from JSON, or create fresh.

    A file that is there but cannot be read (OSError) raises: taken for a fresh state it
    would make every job due, and a writer would save that over every record. One that holds
    no valid state reads as fresh."""
    try:
        return _parse_state()
    except ValueError as e:   # not JSON, not text, not this shape
        logger.warning(f"Corrupt state file, starting fresh: {e}")
        return SchedulerState()


def _parse_state() -> SchedulerState:
    try:
        return SchedulerState.model_validate(json.loads(STATE_FILE.read_text()))
    except FileNotFoundError:
        return SchedulerState()


def _load_to_change() -> SchedulerState:
    """``load_state`` for a writer, inside the lock: a corrupt file is about to be replaced,
    so a copy of it is kept."""
    try:
        return _parse_state()
    except ValueError as e:
        kept = STATE_FILE.with_name(f"{STATE_FILE.name}.corrupt-{int(STATE_FILE.stat().st_mtime)}")
        logger.warning(f"Corrupt state file, starting fresh (kept as {kept.name}): {e}")
        shutil.copy2(STATE_FILE, kept)
        return SchedulerState()


def save_state(state: SchedulerState) -> None:
    """Write the whole state, atomically: a reader (a tick, the Jobs page) never sees half a
    file, which would read as a fresh state with every job due.

    It takes no lock: a caller that changes what is on disk reads, changes and saves inside
    ``_state_lock`` (``_update_state`` does all of it)."""
    atomic_write_json(STATE_FILE, state.model_dump(mode="json"))


def _state_lock():
    """The exclusive lock on state.json, across threads and processes. Every writer reads the
    state again inside it: ``_update_state`` (a job's end), ``emit_event_atomic`` (hooks) and
    core/brain_teardown (a deleted Brain's jobs). A holder only reads and writes small files."""
    return file_lock(STATE_FILE.with_suffix(".lock"))


#: the changes to the state that could not be written yet (a full disk, a failed read), in
#: order. Appended to at the end, taken from the front under the state lock.
_unsaved: "list[Callable[[SchedulerState], None]]" = []


def _update_state(change: "Callable[[SchedulerState], None] | None" = None) -> None:
    """Read the state from disk, apply what is unsaved and ``change`` to it, and write it
    back, under the lock. On a failure ``change`` is kept in ``_unsaved``."""
    try:
        with _state_lock():
            pending = list(_unsaved)
            state = _load_to_change()
            for one in [*pending, *([change] if change else [])]:
                one(state)
            save_state(state)
            del _unsaved[:len(pending)]
    except Exception as e:  # noqa: BLE001 — a run is over whatever happens to its record
        if change:
            _unsaved.append(change)
        logger.error(f"Job state not saved ({len(_unsaved)} change(s) kept in memory, tried "
                     f"again at the next tick): {type(e).__name__}: {e}")


def _state_now() -> SchedulerState:
    """The state on disk with what is not written yet: what a due check reads."""
    pending = list(_unsaved)    # before the file: one written in between is then in both
    state = load_state()
    for change in pending:
        change(state)
    return state


def _is_deleted(job_id: str) -> bool:
    """Whether the job's definition is gone: neither loaded nor in the jobs file. A file that
    is unreadable or empty proves nothing (an editor may be writing it), so a record is then
    kept rather than lost; no file at all means there are no user jobs."""
    if any(j.id == job_id for j in load_jobs()):
        return False
    try:
        data = yaml.safe_load(USER_JOBS_FILE.read_text())
        return job_id not in {jd.get("id") for jd in data["jobs"]}
    except FileNotFoundError:
        return True
    except Exception:  # noqa: BLE001 — see above
        return False


def _record_end(job: Job, ran: SchedulerState, result: JobResult, *, seen: "JobState | None",
                event_ids: "set[str]", jobs: list[Job], pruned: "set[str]") -> None:
    """Write what one job's run changed, and nothing else: its own record, the events it
    answered, the orphaned records maintenance dropped. ``ran`` is the state the run worked
    on, read when it started; every other record is taken from disk as it is now. ``seen``:
    the job's own record then. Another process may have run the job since (this write may
    come late, from ``_unsaved``): a record of a later run stays.

    ``event_ids``: the events that triggered the run. The run consumes them whatever it
    returned (a failed event job runs again at its next event, not on every tick), except on
    an auth failure, which keeps them, so the job stays due. ``done_by`` in an event names
    the jobs that answered it; it goes once no enabled one of ``jobs`` still has to.

    A job deleted while it ran gets no record back (core/brain_teardown drops the records of
    a deleted Brain's jobs), and maintenance drops no record of a job that exists by now."""
    consumed = event_ids if result.status != "auth_failed" else set()
    # a copy: a change that waits in _unsaved must not follow what a later run does to it
    record = ran.jobs[job.id].model_copy(deep=True) if job.id in ran.jobs else None

    def change(disk: SchedulerState) -> None:
        for job_id in pruned:
            if _is_deleted(job_id):
                disk.jobs.pop(job_id, None)
        now = disk.jobs.get(job.id)
        later = (now is not None and now != seen and now.last_run and record and record.last_run
                 and now.last_run > record.last_run)
        if record and not later and not _is_deleted(job.id):
            disk.jobs[job.id] = record.model_copy(deep=True)
        for event in disk.pending_events:
            if event.get("event_id") in consumed:
                event["done_by"] = sorted({*event.get("done_by", ()), job.id})
        disk.pending_events = [
            e for e in disk.pending_events
            if not e.get("done_by") or any(
                j.enabled and j.schedule == f"on:{e.get('event_name')}" and j.id not in e["done_by"]
                for j in jobs)
        ]
    _update_state(change)


def emit_event_atomic(event_name: str, data: dict | None = None) -> str:
    """Atomically emit an event into state without clobbering other fields.

    Events are consumed by jobs with schedule "on:<event_name>". This does a
    targeted load→append→save cycle under the shared state lock, so hooks and
    external callers that don't own the full scheduler state can emit safely.

    It never writes back a job's record as it was before: the state is read inside the lock
    (``_record_end`` does the same, so neither drops what the other wrote).
    """
    import uuid

    event_id = str(uuid.uuid4())
    event_entry = {
        "event_id": event_id,
        "event_name": event_name,
        "emitted_at": datetime.now(timezone.utc).isoformat(),
        "data": data or {},
    }

    try:
        with _state_lock():
            # Load current state, append event, save — all under lock
            state = _load_to_change()
            if len(state.pending_events) >= _MAX_PENDING_EVENTS:
                state.pending_events = state.pending_events[-(_MAX_PENDING_EVENTS // 2):]
            state.pending_events.append(event_entry)
            save_state(state)
    except Exception as e:
        logger.warning(f"emit_event_atomic failed: {e}")
        return ""

    logger.info(f"Event emitted (atomic): {event_name} (id={event_id[:8]})")
    return event_id


_MAX_PENDING_EVENTS = 50  # Cap to prevent unbounded queue growth


def _open_events(job: Job, state: SchedulerState) -> list[dict]:
    """The pending events an ``on:<event>`` job has not answered yet (none for another job)."""
    if not job.schedule.startswith("on:"):
        return []
    return [e for e in state.pending_events
            if e.get("event_name") == job.schedule[3:] and job.id not in e.get("done_by", ())]


def _parent_run(job: Job, state: SchedulerState) -> "datetime | None":
    """When the parent of an ``after:<job>`` job last ran, skips not counted: the run the job
    answers. None for another job, or a parent that never ran."""
    if not job.schedule.startswith("after:"):
        return None
    dep = state.jobs.get(job.schedule[6:])
    if dep is None:
        return None
    # a record written before last_executed existed: its last run, unless that was a skip
    return dep.last_executed or (dep.last_run if dep.last_status != "skipped" else None)


#: How long an auth-failed job waits before its fast retry. The scheduler looks for due jobs every
#: minute; the retry keeps the hour it had when that check was hourly, so a sign-in the person has not
#: renewed yet does not use up the streak in three minutes.
AUTH_RETRY_SPACING_S = 3600


def _auth_retry_spaced(last_run) -> bool:
    """Whether an auth-failed job's last run is at least AUTH_RETRY_SPACING_S ago (no last run: yes)."""
    if last_run is None:
        return True
    if last_run.tzinfo is None:
        last_run = last_run.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - last_run).total_seconds() >= AUTH_RETRY_SPACING_S


def signed_in_since(js) -> bool:
    """Whether the job's last run failed for the sign-in, and the sign-in came back after it
    (``core.aws_account.signed_in_at``)."""
    if js is None or getattr(js, "last_status", None) != "auth_failed" or js.last_run is None:
        return False
    try:
        from core.aws_account import signed_in_at
        back = signed_in_at()
    except Exception as e:  # noqa: BLE001 — the hourly retries and the schedule remain
        logger.warning(f"The sign-in's return could not be read ({type(e).__name__})")
        return False
    last = js.last_run if js.last_run.tzinfo else js.last_run.replace(tzinfo=timezone.utc)
    return back is not None and back > last


def _account_answers() -> bool:
    """Whether a fast retry can help: not while the account in use has ended or cannot be
    asked (offline). A retry then only uses up the streak, and a monthly job whose three
    are gone waits for the next month."""
    try:
        from core.aws_account import model_calls_can_sign
        return model_calls_can_sign()
    except Exception as e:  # noqa: BLE001 — retried as before
        logger.warning(f"The account's state could not be read ({type(e).__name__})")
        return True


def is_job_due(job: Job, state: SchedulerState) -> bool:
    """Check if a job should run now based on its schedule.

    Supports three schedule types:
    - Cron expressions (5-field): time-based evaluation
    - "after:<job-id>": dependency-based, runs after parent completes
    - "on:<event_name>": event-driven, runs when matching event is pending

    For dependency-based scheduling (after:X), runs once per run of the dependency,
    whether it succeeded or failed; a skipped one (a gate declined the run) triggers
    nothing. The dependent job is responsible for handling missing/partial data. Which
    run it answered last is in its record (``after_run``): the two may overlap, so
    comparing when each of them ran cannot tell. A dependent slower than its parent
    answers the parent's newest run.

    A failing job is not held back: it runs again at its next scheduled time.
    """
    if not job.enabled:
        return False

    # An auth-failed job runs again as soon as the sign-in is back, however many times it
    # failed meanwhile: its next cron time may be a month away. Once per return: a run that
    # fails again is later than it.
    if signed_in_since(state.jobs.get(job.id)):
        return True

    # Fast-retry auth_failed jobs on the next scheduler tick — but ONLY while the
    # auth failure still looks TRANSIENT (streak below the alert threshold). When
    # auth expires (SSO, token revocation), the agent itself ran fine; it is retried an
    # hour after its last run (AUTH_RETRY_SPACING_S), once the user restores auth.
    #
    # The streak gate (not a time window) is what BOUNDS this: `last_run` is
    # refreshed on every run, so a `now - last_run < 24h` window would never expire
    # for a permanently-dead auth job — it would retry every hour forever. Instead we
    # stop the fast-retry once consecutive_auth_failures crosses the threshold: at
    # that point the job falls back to its normal cron cadence (no more hourly precheck
    # churn) until the sign-in is back (above) or a run succeeds, which clears the
    # streak. attention_authority._collect_jobs says who it waits on meanwhile.
    job_state = state.jobs.get(job.id)
    if (
        job_state
        and job_state.last_status == "auth_failed"
        and (job_state.consecutive_auth_failures or 0) < _FAILURE_ALERT_THRESHOLD
        and _auth_retry_spaced(job_state.last_run)
        and _account_answers()
    ):
        return True

    # Handle event-driven scheduling (on:<event_name>)
    if job.schedule.startswith("on:"):
        return bool(_open_events(job, state))

    # Handle dependency-based scheduling (after:job-id)
    if job.schedule.startswith("after:"):
        parent_run = _parent_run(job, state)
        if parent_run is None:
            return False
        mine = state.jobs.get(job.id)
        if mine is None:
            return True
        # a record that says nothing about this parent (written before after_run existed, or
        # the schedule named another job then): its last run stands for the run it answered
        answered = mine.after_run.get(job.schedule[6:], mine.last_run)
        return answered is None or answered < parent_run

    # Cron-based scheduling
    job_state = state.jobs.get(job.id)
    if not job_state or not job_state.last_run:
        return True  # Never run before

    try:
        return is_cron_due(job.schedule, job_state.last_run)
    except Exception as e:
        logger.error(f"Invalid cron for job '{job.id}': {e}")
        return False


# ── Running jobs ──────────────────────────────────────────────────────

class JobAlreadyRunning(Exception):
    """The job runs in this process right now; no second run was started."""


#: guards the two sets below
_runs_lock = threading.Lock()
#: the jobs running now, whichever path started them
_running: set[str] = set()
#: the long jobs handed to the worker that have not ended yet (waiting or running)
_queued: set[str] = set()

#: runs the ``long_running`` jobs a tick found due, one at a time, in the order they came
_long_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="job-long")


def _run(job_id: str, shutdowns: int, *, only_if_due: bool = False) -> "JobResult | None":
    """Run one job and record its end; the one way every path runs a job. The definition and
    the state are read when the run starts, not when it was planned: a job that waited may
    have run, or been paused, edited or deleted since. None when there was nothing to run.
    ``shutdowns``: ``shutdown_count()`` when the run was planned; after a shutdown since then
    nothing starts (a result with ``broken_off``)."""
    with _runs_lock:
        if job_id in _running:
            raise JobAlreadyRunning(job_id)
        if shutdowns != shutdown_count():
            return not_started(job_id)
        _running.add(job_id)
    try:
        # the state first: maintenance drops the records whose job is not among ``jobs``, and
        # a job created in between must be in both or in neither
        state = _state_now()
        jobs = load_jobs()
        job = next((j for j in jobs if j.id == job_id), None)
        if job is None or not job.enabled or (only_if_due and not is_job_due(job, state)):
            return None
        # Run now does not consume events: the tick still answers them
        event_ids = {e["event_id"] for e in _open_events(job, state)
                     if only_if_due and e.get("event_id")}
        parent_run = _parent_run(job, state)
        records = set(state.jobs)
        seen = state.jobs[job_id].model_copy(deep=True) if job_id in records else None
        result = execute_job(job, state, {j.id for j in jobs})
        if result.broken_off:
            return result
        if job.schedule.startswith("after:") and job_id in state.jobs:
            state.jobs[job_id].after_run = {job.schedule[6:]: parent_run}
        _record_end(job, state, result, seen=seen, event_ids=event_ids, jobs=jobs,
                    pruned=records - set(state.jobs))
        logger.info(f"  {job_id}: {result.status} — {result.summary}")
        return result
    finally:
        with _runs_lock:
            _running.discard(job_id)


def run_job(job_id: str, shutdowns: "int | None" = None) -> "JobResult | None":
    """Run a job now, whatever its schedule says (Run now, ``--run-now``), on the caller's
    thread. None when there is no enabled job of that id; ``JobAlreadyRunning`` when it is
    running. A long job waiting for the worker runs here, and the worker then finds it no
    longer due. ``shutdowns``: see ``_run``, for a caller whose thread may start late."""
    return _run(job_id, shutdown_count() if shutdowns is None else shutdowns)


def start_job(job_id: str) -> None:
    """Run a job now on the long worker, without waiting for it: for a caller that may be
    gone before a long job ends. ``JobAlreadyRunning`` when it runs or waits there."""
    with _runs_lock:
        busy = job_id in _running or job_id in _queued
    if busy or not _hand_to_long_worker(job_id, shutdown_count(), only_if_due=False):
        raise JobAlreadyRunning(job_id)


def _run_long(job_id: str, shutdowns: int, only_if_due: bool = True) -> None:
    """The long worker's body: one job, if it is still due when its turn comes (one started
    by hand, ``start_job``, runs whatever its schedule says)."""
    try:
        _run(job_id, shutdowns, only_if_due=only_if_due)
    except JobAlreadyRunning:
        logger.info(f"Job '{job_id}' is already running (Run now): not started again")
    except Exception:  # noqa: BLE001 — nobody reads the worker's future
        logger.exception(f"Job '{job_id}' could not be run")
    finally:
        with _runs_lock:
            _queued.discard(job_id)


def _hand_to_long_worker(job_id: str, shutdowns: int, only_if_due: bool = True) -> bool:
    """Whether the worker took it (not when it has it already, or at a shutdown)."""
    with _runs_lock:
        if job_id in _queued or shutdowns != shutdown_count():
            return False
        _queued.add(job_id)
    try:
        _long_worker.submit(_run_long, job_id, shutdowns, only_if_due)
        return True
    except RuntimeError as e:   # the interpreter is exiting
        logger.warning(f"Job '{job_id}' not started: {e}")
        with _runs_lock:
            _queued.discard(job_id)
        return False


def run_scheduler(dry_run: bool = False, force_job: str | None = None,
                  one_shot: bool = False) -> None:
    """One tick: find the jobs that are due and run them. Returns when the short ones ended;
    the long ones go on on their worker. ``one_shot`` (the CLI): no tick follows, so the long
    ones run here too, in order, and what comes after them still runs."""
    shutdowns = shutdown_count()
    jobs = load_jobs()

    logger.debug(f"Scheduler starting: {len(jobs)} jobs")

    if force_job:
        # Force-run a specific job
        job = next((j for j in jobs if j.id == force_job), None)
        if not job:
            logger.error(f"Job not found: {force_job}")
            sys.exit(1)
        if not job.enabled:
            logger.error(f"Job '{force_job}' is disabled")
            sys.exit(1)
        logger.info(f"Force-running job: {job.id}")
        if dry_run:
            logger.info(f"[DRY RUN] Would execute: {job.id} ({job.type})")
            return
        try:
            result = run_job(job.id)
        except JobAlreadyRunning:
            logger.error(f"Job '{force_job}' is already running")
            sys.exit(1)
        if result is None:
            logger.error(f"Job '{force_job}' was deleted or disabled")
            sys.exit(1)
        # Print JSON result for --run-now callers
        print(json.dumps(result.model_dump(), default=str))
        return

    dep_based_jobs = [j for j in jobs if j.schedule.startswith("after:")]
    event_based_jobs = [j for j in jobs if j.schedule.startswith("on:")]
    time_based_jobs = [j for j in jobs if not j.schedule.startswith(("after:", "on:"))]

    if dry_run:
        state = load_state()
        for label, group in (("", time_based_jobs), (" (dep)", dep_based_jobs),
                             (" (event)", event_based_jobs)):
            for job in group:
                if is_job_due(job, state):
                    logger.info(f"[DRY RUN] Would execute{label}: {job.id} ({job.type})")
        return

    if _unsaved:
        _update_state()
    results: list[JobResult] = []

    def run_due(kind: str, group: list[Job]) -> None:
        with _runs_lock:
            busy = _running | _queued   # before the state: a job that ended in between shows
        state = _state_now()            # there with its record
        due: list[Job] = []
        looked_at = set(busy)

        def add(job: Job) -> None:
            """A due job, after its dependents that still have to answer its last run: once it
            runs again, that run is gone."""
            if job.id in looked_at or not is_job_due(job, state):
                return
            looked_at.add(job.id)
            for dependent in dep_based_jobs:
                if dependent.schedule[6:] == job.id:
                    add(dependent)
            due.append(job)
        for job in group:
            add(job)
        if due:
            logger.info(f"{len(due)} {kind} jobs due: {[j.id for j in due]}")
        for job in due:
            if job.long_running and not one_shot:
                _hand_to_long_worker(job.id, shutdowns)
                continue
            began = time.monotonic()
            try:
                result = _run(job.id, shutdowns, only_if_due=True)
            except JobAlreadyRunning:
                logger.info(f"Job '{job.id}' is already running (Run now): not started again")
                continue
            if result is not None and not result.broken_off:
                results.append(result)
            held = time.monotonic() - began
            if held > SHORT_SCRIPT_S and not one_shot:
                logger.warning(
                    f"Job '{job.id}' held the other short jobs for {held:.0f}s. A script that "
                    f"takes this long belongs on the long worker: give it a "
                    f"safety.timeout_seconds over {SHORT_SCRIPT_S}")

    # The time-based jobs, then the dependents of those that just ended (or that ended since
    # the last tick: on the long worker, by Run now, just before a restart), then the events.
    run_due("time-based", time_based_jobs)
    run_due("dependency", dep_based_jobs)
    run_due("event", event_based_jobs)

    if not results:
        logger.debug("No short jobs due")
        return

    # Summary
    ok = sum(1 for r in results if r.status in ("success", "skipped"))
    err = sum(1 for r in results if r.status == "failed")
    auth = sum(1 for r in results if r.status == "auth_failed")
    summary = f"Scheduler complete: {ok} ok, {err} errors"
    if auth:
        summary += f", {auth} auth_failed (will retry)"
    logger.info(summary)


def _job_spend_text() -> str:
    """This month's job spend from the usage ledger, or why it is not known."""
    try:
        from core import usage_report
        conn = usage_report.connect()
        try:
            spend = usage_report.month_spend(conn, "job")
            return f"{'≥ ' if spend['unpriced'] else ''}${spend['cost_usd']:.2f}"
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        return f"not known ({type(e).__name__})"


def show_status() -> None:
    """Print current scheduler state."""
    state = load_state()
    jobs = load_jobs()

    print(f"\n{'='*60}")
    print(f"Swarm Job Scheduler — Status")
    print(f"{'='*60}")
    print(f"Monthly job spend: {_job_spend_text()}")
    print()

    for job in jobs:
        js = state.jobs.get(job.id)
        status_icon = "✅" if (js and js.last_status == "success") else "⏳" if not js else "❌"
        last_run = js.last_run.strftime("%Y-%m-%d %H:%M") if (js and js.last_run) else "never"
        failures = js.consecutive_failures if js else 0
        total = js.total_runs if js else 0

        enabled = "🟢" if job.enabled else "🔴"
        print(f"  {enabled} {status_icon} {job.id:<25} last: {last_run}  runs: {total}  failures: {failures}")
        print(f"     schedule: {job.schedule}  type: {job.type}")

    print()


def list_jobs() -> None:
    """List all jobs with details (JSON output)."""
    jobs = load_jobs()
    state = load_state()

    result = []
    for job in jobs:
        js = state.jobs.get(job.id)
        result.append({
            "id": job.id,
            "name": job.name,
            "type": str(job.type),
            "schedule": job.schedule,
            "enabled": job.enabled,
            "category": job.category,
            "last_run": js.last_run.isoformat() if (js and js.last_run) else None,
            "last_status": js.last_status if js else "never",
            "total_runs": js.total_runs if js else 0,
            "consecutive_failures": js.consecutive_failures if js else 0,
        })

    print(json.dumps(result, indent=2, default=str))


def toggle_job(job_id: str, enabled: bool) -> None:
    """Enable or disable a user job in user-jobs.yaml. System jobs are defined in code
    (system_jobs.py), not in a file, so they cannot be toggled here."""
    action = "enable" if enabled else "disable"

    if job_id in SYSTEM_JOB_IDS:
        print(f"Job '{job_id}' is a system job (defined in code); it cannot be {action}d here",
              file=sys.stderr)
        sys.exit(1)

    path = USER_JOBS_FILE
    if path.exists():
        with open(path) as f:
            data = yaml.safe_load(f) or {}

        for jd in data.get("jobs", []):
            if jd.get("id") == job_id:
                jd["enabled"] = enabled
                save_yaml(path, data)
                print(f"Job '{job_id}' {action}d in {path.name}")
                return

    print(f"Job '{job_id}' not found", file=sys.stderr)
    sys.exit(1)


def validate_config() -> None:
    """Validate config.yaml and jobs.yaml for errors."""
    errors = []

    # Validate config
    try:
        config = load_config()
        feeds = load_feeds(config)
        print(f"config.yaml: {len(feeds)} feeds loaded OK")
    except Exception as e:
        errors.append(f"config.yaml: {e}")

    # Validate jobs
    try:
        jobs = load_jobs()
        print(f"jobs.yaml + user-jobs.yaml: {len(jobs)} jobs loaded OK")

        # Check for invalid cron expressions
        for job in jobs:
            if job.schedule.startswith("after:"):
                dep_id = job.schedule[6:]
                dep_exists = any(j.id == dep_id for j in jobs)
                if not dep_exists:
                    errors.append(f"Job '{job.id}': dependency '{dep_id}' not found")
            else:
                try:
                    from .cron_utils import is_cron_due
                    is_cron_due(job.schedule, datetime(2020, 1, 1, tzinfo=timezone.utc))
                except ValueError as e:
                    errors.append(f"Job '{job.id}': invalid cron: {e}")
    except Exception as e:
        errors.append(f"jobs.yaml: {e}")

    # Validate state
    try:
        state = load_state()
        print(f"state.json: {len(state.jobs)} job states")
    except Exception as e:
        errors.append(f"state.json: {e}")

    if errors:
        print(f"\n{len(errors)} errors found:")
        for err in errors:
            print(f"  ❌ {err}")
        sys.exit(1)
    else:
        print("\n✅ All configuration valid")


def _start_in_the_backend(job_id: str) -> "int | None":
    """``--run-now`` of a long job: the running backend runs it, and this command returns at
    once. Run here, it was a child of the session that asked for it: an automatic run ended
    after ten minutes of waiting and its half-done, paid-for job was killed with it. The
    exit code, or None to run it here (a short job, no backend, no credential to ask it)."""
    import contextlib
    import io
    job = next((j for j in load_jobs() if j.id == job_id), None)
    if job is None or not job.enabled or not job.long_running:
        return None
    from core.daemon_api import main as api
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = api(["POST", "/api/jobs/run", "--json",
                    json.dumps({"job_id": job_id, "background": True})])
    if code == 0:
        print(out.getvalue().strip())
        return 0
    if "HTTP 409" in err.getvalue():
        logger.error(f"Job '{job_id}' is already running")
        return 1
    return None


def main():
    parser = argparse.ArgumentParser(description="Swarm Job Scheduler")
    parser.add_argument("--dry-run", action="store_true", help="Show what would run")
    parser.add_argument("--run-now", type=str, metavar="JOB_ID", help="Force-run a specific job")
    parser.add_argument("--status", action="store_true", help="Show scheduler state")
    parser.add_argument("--list-jobs", action="store_true", help="List all jobs (JSON)")
    parser.add_argument("--enable", type=str, metavar="JOB_ID", help="Enable a job")
    parser.add_argument("--disable", type=str, metavar="JOB_ID", help="Disable a job")
    parser.add_argument("--validate", action="store_true", help="Validate config and jobs")
    args = parser.parse_args()

    if args.status:
        show_status()
    elif args.list_jobs:
        list_jobs()
    elif args.enable:
        toggle_job(args.enable, True)
    elif args.disable:
        toggle_job(args.disable, False)
    elif args.validate:
        validate_config()
    else:
        if args.run_now and not args.dry_run:
            code = _start_in_the_backend(args.run_now)
            if code is not None:
                sys.exit(code)
        run_scheduler(dry_run=args.dry_run, force_job=args.run_now, one_shot=True)


if __name__ == "__main__":
    main()
