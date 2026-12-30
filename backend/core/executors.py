"""Central dedicated-executor registry — class-scoped bounded thread pools.

ROOT-CAUSE FIX for backend-offline (run_b36c7880). Symptom: the right-hand
"backend offline" banner flapped under load and disabled the chat input.

Diagnosis (audit run_688ba817): the backend runs a SINGLE asyncio event loop.
`asyncio.to_thread(...)` ALWAYS offloads to the loop's ONE default
ThreadPoolExecutor (``min(32, cpu+4)`` = 16 workers on a 12-core box). ~50
call sites across the codebase — git subprocess, STS/credential probes, LLM
inference, sqlite reads, filesystem scans, the Welcome-Screen briefing glob —
all pile onto that one pool. A burst of slow work saturates all 16 workers, and
the event loop can then no longer promptly schedule even the ZERO-I/O ``/health``
cache-read handler, nor the readiness-sampler tick — so ``/health`` misses the
Rust watchdog's 3s budget and the frontend declares the (perfectly alive) daemon
offline. One saturated pool, two failure modes (dead health + stale sampler).

The fix is NOT "make /health faster" (it is already instant) and NOT "widen the
watchdog" (that masks a real hang — O030). It is to stop the default pool from
saturating: give each class of slow/blocking work its OWN bounded pool, distinct
from the default pool, so the default pool (and thus /health scheduling +
the sampler) is never starved by a briefing/LLM/git burst.

This mirrors the existing per-purpose pools (``session_unit.subprocess_executor``,
``rss_executor``) but centralizes them so
callers route by CLASS instead of each rolling their own or falling back to the
default pool. EVOLUTION O006/O020: "blocking >1s → dedicated executor, never the
default pool" — this module is where that rule is finally enforced structurally.

Usage:
    from core import executors
    result = await executors.run_in("subprocess", _run_git, cwd)   # off default pool
    # or, for library APIs that want a raw executor:
    loop.run_in_executor(executors.get_pool("llm"), fn, *args)

Pools (bounded on purpose — a class saturating its OWN pool must not bleed into
another, and MUST never touch the default pool the event loop schedules on):
  io          — filesystem scans / git status / sqlite reads (medium, frequent)
  subprocess  — git subprocess, ada/aws CLI probes (slow WRITERS: commit, clone,
                index rebuild — can block many seconds to ~100s)
  llm         — Bedrock inference (memory extract, summarization) (very slow)
  spawn       — LATENCY-SENSITIVE cold-spawn READERS only (STS preflight, resume
                git) — isolated from the slow 'subprocess' writers so a 100s index
                or an unbounded git-clone never delays a cold-session TTFT
  gate        — per-tool-call hook judgments (fail-open timeouts count queueing)
  maintenance — context_health post-session work (slow, uncancellable)
  nav         — Left Nav overlay reads (``run_nav``; a long queue wait is logged)
  nav_action  — Left Nav actions that run for minutes (``run_nav_action``)
  turn_snapshot / turn_changes — core/turn_changes' per-send start snapshots and
                its finish diffs / on-demand diffs; kept off 'subprocess' so they
                never delay its fail-open safety gates, and apart from each other
                so a start is never queued behind a finish
  bots        — core/bots wakes: their file reads and recall
  thumbs / thumb_page — core/artifact_thumbs: an output's picture from an image or a
                video, and from an HTML page (one browser at a time)
  feature_map_notice — core/feature_map/notice's commit snapshot and reach (two git
                calls, ~75 ms); off 'gate' and 'subprocess' so it neither queues a
                per-call gate nor waits behind auto-commit
  work_writes — core/work_write_record's before/after reads of a file an agent call
                names in a Pollinate work folder; off 'gate' so no gate queues behind it
  swarm_out_waits — core/swarm_out's question and decision reads of every Hive and
                elastic round in a Runs refresh (``run_started``: the timeout counts the
                read, not the wait for a thread)
  elastic_session — core/carriers/agentcore's session resolution, off 'aws_account'
  elastic_probe — a runtime's readiness for placement and a location's probe, and the
                Elastic Workers panel's live state (GetAgentRuntime, the session quota)
  skills      — the skill tiers' scan, the copy into .claude/skills and the internal
                toolkit's check: one thread, so none of them overlaps another
  daily_activity — the DailyActivity hook's file scans and its writes under a day's lock
  short_reads — the lifecycle loop's one-file and one-query reads
  hive_rows   — one Hive's row and account, the SSH machines' rows (short sqlite reads)
  hive_session / hive_lifecycle — hive/provisioner's session resolution, and an EC2
                Hive's start and stop (EC2 waiters, CloudFront, SSM health checks)
"""

from __future__ import annotations

import asyncio
import atexit
import functools
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, TypeVar

T = TypeVar("T")
logger = logging.getLogger(__name__)

# A nav call that waits this long for a free 'nav' thread is logged (run_nav). Idle,
# a Workspace read takes 0.02-0.3 s, so a second of queueing means the pool is full.
NAV_QUEUE_WARN_S = 1.0

# Per-class worker caps. Deliberately small: the goal is ISOLATION + BOUNDING,
# not throughput. A class that needs more than its cap should queue within its
# own pool rather than steal workers from the default pool (which schedules
# /health) or from another class. Sized so the SUM stays well under the machine's
# core count so the event loop always has CPU/scheduler headroom.
_POOL_SPECS: dict[str, int] = {
    "io": 6,          # fs/git-status/sqlite — frequent, medium; the widest pool
    "subprocess": 3,  # git/ada/aws CLI — slow, bursty (the slow-WRITER pool)
    "gate": 4,        # PreToolUse/PostToolUse judgments run on EVERY tool call
                      # (worktree write gate, commit / run-owner gates). Each waits with a
                      # short fail-open timeout that counts queueing, so they must
                      # never sit behind a slow writer: on 'subprocess' (3 threads,
                      # shared with auto-commit's 4×10s git and context_health) the
                      # worktree gate timed out and failed open 324 times in a week.
    "feature_map_notice": 2,  # core/feature_map/notice: a commit's HEAD snapshot and
                      # reach (two git calls, ~75 ms); its own pool so it neither queues
                      # a per-call gate nor waits behind auto-commit on 'subprocess';
                      # 2 so one slow repo does not hold every session's notice.
    "work_writes": 2, # core/work_write_record: the before/after read of a file an agent
                      # Write / Edit / Bash names inside a Pollinate work folder (a few
                      # stats when it is in none). Its own pool so it never queues a gate.
    "run_intent": 1,  # core/run_intent: `git add -N` of a new file a Write put in a run
                      # worktree (two git calls, ~10-20 ms; nothing outside run worktrees).
                      # Its own pool so it never queues a gate or the chat's readers.
    "maintenance": 1, # post-session context_health refresh/deep check (~16s, and
                      # uncancellable once its timeout fires): alone, so it can
                      # neither hold a 'subprocess' worker nor queue another hook.
    "llm": 2,         # Bedrock inference — very slow, low concurrency by design
    "model_probe": 1, # core/model_wait: the one-token call that asks whether the model can
                      # be reached. Apart from 'llm', whose minutes-long calls would hold
                      # the person's "Try now".
    "spawn": 2,       # LATENCY-SENSITIVE cold-spawn READERS ONLY (run_e76b3ea5):
                      # credential STS preflight (blocks _ensure_spawned → TTFT) +
                      # resume git status/diff. Isolated from 'subprocess' so a
                      # ~100s uncancellable context_health index rebuild (or, before
                      # it was deleted, a plugin git-clone) can NEVER queue ahead
                      # of a cold-session TTFT read. cap=2: readers are low-concurrency.
                      # NEVER route a slow writer here — that defeats the isolation.
    "turn_snapshot": 2,  # core/turn_changes START snapshots: a full `git add -u` per
                      # code repo on EVERY send. Apart from the finish work below, so
                      # a start never runs late behind another session's finish (a
                      # late start bakes the turn's own edit into its baseline).
    "canvas_session": 1,  # core/canvas_session Artifacts: the session_outputs writes
                      # and reads, one writer so a read sees every write queued before it;
                      # and the stores beside it, core/output_versions and
                      # core/canvas_comments (a turn's end is one short job per file).
    "canvas_changes": 2,  # core/canvas_session Changes: read-only git over the session's
                      # own worktrees and landings. Apart from canvas_session so an
                      # Artifacts refresh never waits for git, and from turn_changes so
                      # it never queues ahead of a streaming turn's finish diff.
    "turn_changes": 2,  # core/turn_changes finish diffs + GET /api/chat/turn-diff. Both
                      # are kept off 'subprocess', whose fail-open safety gates
                      # (worktree write gate, commit gates) must never wait on them.
    "turn_landings": 2,  # core/turn_changes: which landings a turn made, a short read. Apart
                      # from turn_changes, whose slow file rows it must not wait behind.
    "pipeline_signal": 1,  # pipeline v1 bookkeeping a chat hook triggers (an approval's
                      # required-approval count): fire-and-forget, one writer, never
                      # on the event loop and never ahead of a gate.
    "nav": 2,         # Left Nav overlay endpoints (Brain Hub, Need You, Pipeline, Library,
                      # Inbox feeds, Jobs, ToDo, Pollinate, Hive, C&M, the Workspace tree):
                      # a slow overlay waits here, never ahead of chat or /health. Small
                      # on purpose: it also bounds how much nav Python competes for the GIL.
                      # Reads only: an action that runs for minutes goes to 'nav_action'.
    "brain_search": 2,  # GET /api/ddd/brain/search: about half a second over every store, up to
                      # _INDEX_WAIT_MS more for the index's lock, and one starts at every pause
                      # in typing. On 'nav' two of them held Needs You and the Brain list.
    "brain_model": 3,  # core/brain_find_further: the two short model calls behind a search on the
                      # Brain page, which a person waits for. Apart from 'llm', whose calls hold a
                      # thread for minutes. One that hangs gives its thread back after the few
                      # seconds its socket waits (_CALL_S).
    "nav_action": 2,  # Left Nav ACTIONS that run seconds to minutes: Jobs "Run now" (a
                      # whole job: LLM calls / scripts, up to its timeout) and Hive account
                      # verify (5 AWS API calls). On 'nav' two of them held both threads
                      # and every overlay read (the Workspace tree, a location list)
                      # queued behind them for minutes.
    "bots": 1,        # core/bots: a wake's file reads and its Brain recall. One thread:
                      # Bots wake rarely, and nothing on the chat path ever waits behind
                      # them.
    "thumbs": 2,      # core/artifact_thumbs: the Outputs page's pictures of images and videos
                      # (a decode of up to MAX_PIXELS, an ffmpeg run). Apart from 'nav', whose
                      # overlay reads would queue behind them, and from every pool a chat uses;
                      # 2 also bounds the decoded images in memory.
    "first_look": 4,  # core/first_look: a page drawn and looked at (a browser for a few seconds, then
                      # one model call of about half a minute); 4 pages of a turn at once.
    "thumb_page": 1,  # core/artifact_thumbs: the picture of an HTML output, one headless browser
                      # for about two seconds (a hang guard of 90). ONE thread is what makes
                      # them one at a time; apart from 'thumbs' so no image waits for a page.
    "brain_gate": 2,  # core/project_agent_session: a Project Agent session's Brain gates
                      # (one short subprocess per gate per Bash / Write / Edit call). Only
                      # those sessions use it, so other sessions' gates never wait on it.
    "brain_versions": 1,  # core/brain_versions on a Hive: the copy of a Brain version turns
                      # still use, its session markers and their removal. One thread, so a
                      # cleanup never runs alongside the copy it would remove. A turn's start
                      # waits only for a cleanup of its own Brain, which may queue behind
                      # another Brain's copy (measured: 9 ms for a 4.7 MB Brain) but never
                      # behind any other class of work.
    "skills": 1,      # core/skill_manager's tier scan, core/projection_layer's copy into
                      # .claude/skills, the skill registry's manifest and the toolkit check of
                      # core/internal_toolkit_refresh. ONE thread is the lock: jobs run whole, in
                      # the order the event loop asked for them, so two projections never write
                      # one tree together and a later one never loses to an earlier skill list,
                      # also after a caller was cancelled. A process start waits here, so not on
                      # 'spawn': a projection copies whole skills, and that pool takes no slow
                      # writer.
    "daily_activity": 1,  # hooks/daily_activity_hook and core/daily_activity_writer: the day
                      # rows, the open problems (every day's files at the first read) and the
                      # writes under a day file's lock, which another process may hold. The hook
                      # runs one session at a time; nothing else waits here.
    "short_reads": 2,  # core/lifecycle_manager: one file or one query each (a session's input
                      # ids, the open tabs, the MCP config). A turn waits on the input ids when
                      # it evicts an idle session, and so does a session delete: never put a
                      # scan, or anything that waits for a lock, here.
    "hive_rows": 2,   # core/swarm_out._row_and_account and core/carriers/ssh._rows: one short
                      # sqlite read each. aiosqlite starts a thread per connection, and the
                      # event loop waits in Thread.start() until that thread first runs.
    "aws_account": 2,  # core/aws_account: credential resolution for every child process's
                      # `swarmai` profile (ada up to a minute, STS). One lock serializes it,
                      # so it must not hold 'spawn' workers a cold session's preflight needs.
    "preserve": 2,    # core/overwrite_preserve_hook: the copy of a governed workspace
                      # file before a file tool overwrites it (up to 50 MB). Apart so a
                      # large copy never holds a worker another gate's judgment waits on.
    "discard": 2,     # dangerous_command_gate's discard check: fresh `git status` over
                      # the repos other sessions wrote in (seconds when there are several).
                      # Only discard commands use it, so it never holds a 'gate' worker
                      # every other tool call's judgment waits on.
    "elastic_start": 4,  # core/carriers/agentcore: InvokeAgentRuntime(start) of a run round
                      # (about 17 s while the microVM's backend comes up). Sized to the
                      # dispatches Swarm Out sends at once (core/swarm_out.BATCH_CONCURRENCY):
                      # a batch's starts overlap, and none holds a thread of the default pool
                      # the chat path waits on. A start that waited here for a thread gets
                      # only what is left of its time (``open_run``).
    "elastic_stop": 2,  # core/carriers/agentcore: StopRuntimeSession (a release, a start it
                      # cannot use); apart from elastic_start so a release never queues
                      # ahead of the starts that pool is sized for.
    "elastic_s3": 6,  # core/carriers/agentcore: the round-end check (S3 reads) before every
                      # request to a run round; apart from elastic_start so a request to an
                      # open round never queues behind another round's start. A Runs refresh
                      # reads each round's state here too (``state``: the end check, then
                      # state.json; up to swarm_out.ROUND_READS_AT_ONCE at once), the result
                      # checks read each round's record, check record and usage here
                      # (``_round_read``: a record pull can take tens of seconds, and at most
                      # agentcore.ROUND_PULLS_AT_ONCE run at once, whoever starts them), and
                      # diagnose reads state.json here. 4 + 2: the refresh's state reads and the
                      # pulls each have a thread, so the state reads never queue behind the
                      # pulls; the S3 clients are made here, so a request's end check can wait
                      # behind them.
    "caller_claim": 1,  # routers/caller: the person-key claim's peer lookup (psutil walks
                      # every socket of the machine; on macOS every process), at app start
                      # and after a daemon restart; apart so it never queues chat work.
    "ship_gate": 2,   # core/security_hooks.create_ship_gate: a few git config reads for a
                      # Bash command that may push; apart so a push check never waits on
                      # another gate's git work or on the chat path's pools.
    "ship_ledger": 1,  # core/ship_ledger: the Swarm Out refresh loop's pass over the bound
                      # repos' reflogs (local git reads; a first build of a long reflog
                      # takes seconds) and, for a repo whose ship grant is auto, its SHIP
                      # pass (core/ship_engine: a fetch, the exposure scans, about a minute
                      # per new tip on SwarmAI, and the push with the person's pre-push
                      # hook). The ship routes' writes (hold, release, fix, ship now) queue
                      # here too, so none lands inside a pass. One thread, one pass at a
                      # time, never on a pool the chat path or /health waits on.
                      # The same pass runs the CI watch first (core/ship_ci.watch: gh reads,
                      # a failed log saved per red).
    "ship_io": 2,     # core/ship_ci for the wake pass (core/swarm_out_wake: the red records,
                      # the session table, the ledger) and the owner's ship commands
                      # (routers/ship.py; a rerun waits on gh up to 30 s). Apart from
                      # ship_ledger so a command never queues behind a long log download.
    "swarm_out_waits": 6,  # core/swarm_out: the question and decision reads (S3) of each running
                      # Hive and of up to ROUND_READS_AT_ONCE elastic rounds in a Runs refresh.
                      # On the default executor they timed out together whenever it was busy
                      # (the 10 s bound counted the wait for a thread). Its own pool so neither
                      # the chat path nor elastic_s3's round-end checks queue behind them; a
                      # read that ran out of time stops at its next S3 call (``Deadlined``).
    "elastic_logs": 2,  # core/carriers/agentcore ``log_events``: a person's diagnose reads the
                      # round's CloudWatch lines (up to LOG_READ_BUDGET_S, a minute). Apart from
                      # elastic_s3, whose threads the round reads and round-end checks need, and
                      # from nav_action, which a job's Run now holds for minutes.
    "elastic_session": 2,  # core/carriers/agentcore: the boto3 session of a location (an STS
                      # check, ada for a kept account), cached SESSION_CACHE_S. Apart from
                      # 'aws_account', whose two threads a chat spawn's preflight waits on.
    "elastic_probe": 4,  # core/carriers/agentcore ``_readiness``: GetAgentRuntime, the session
                      # quota and the open-round count of a runtime, for placement's offers and a
                      # location's probe; hive/agentcore_provisioner: the Elastic Workers panel's
                      # live state (GET /api/hive/elastic) and its build and SDK checks. On the
                      # default executor, with a session and client built per call, one offers
                      # call took 28 s with one CPU-bound thread, past the dispatch's offers bound.
                      # Sized to the dispatches placed at once (swarm_out.BATCH_CONCURRENCY), each
                      # reading the runtime once; apart from elastic_s3 (round reads, round-end
                      # checks), elastic_start (the starts that follow) and 'nav' (overlay reads).
    "hive_session": 2,  # hive/provisioner ``_session``: the boto3 session of an EC2 Hive's
                      # account for every provisioner step (an STS check, ada for a kept account).
                      # Apart from 'aws_account' (a chat spawn's preflight) and elastic_session.
    "hive_lifecycle": 4,  # hive/provisioner start and stop: StartInstances / StopInstances and
                      # their waiters (up to minutes), the CloudFront enable and each SSM health
                      # check (up to 30 s). A dispatch to a stopped Hive starts it here
                      # (placement's cold tier, core/hive_idle.wake); never a thread of the
                      # default executor held for an EC2 wait.
    "hive_auth": 2,   # middleware/hive_auth: the bcrypt check (cost 14, about 1 s) of a
                      # credential not yet in its success cache. A wrong password is never
                      # cached, so a flood of them lands here (the middleware caps how many
                      # are pending), never on a pool the chat path or /health waits on.
}

_pools: dict[str, ThreadPoolExecutor] = {}
_lock = threading.Lock()
_shutdown = False


def get_pool(name: str) -> ThreadPoolExecutor:
    """Return the named dedicated pool, lazily creating it. Raises KeyError for
    an unknown class name (fail-loud — a typo must not silently fall back to the
    default pool, which would reintroduce the starvation this module prevents)."""
    if name not in _POOL_SPECS:
        raise KeyError(
            f"unknown executor pool {name!r}; known: {sorted(_POOL_SPECS)}"
        )
    pool = _pools.get(name)
    if pool is not None:
        return pool
    with _lock:
        pool = _pools.get(name)  # re-check under lock
        if pool is None:
            if _shutdown:
                raise RuntimeError("executor registry already shut down")
            pool = ThreadPoolExecutor(
                max_workers=_POOL_SPECS[name],
                thread_name_prefix=f"swarm-{name}",
            )
            _pools[name] = pool
        return pool


async def run_in(name: str, fn: Callable[..., T], *args: Any) -> T:
    """``await`` ``fn(*args)`` on the named dedicated pool (NOT the default pool).

    Drop-in replacement for ``asyncio.to_thread(fn, *args)`` that routes to a
    class-scoped bounded pool, so slow work never starves the default pool the
    event loop uses to schedule /health. For kwargs, pass a lambda/partial.

    ONE semantic difference from ``to_thread`` (inert today, documented so a future
    caller isn't surprised): ``to_thread`` copies the current ``contextvars.Context``
    into the worker thread; this bare ``run_in_executor`` does NOT. A ``ContextVar`` set on
    the event loop is therefore None in a pooled ``fn`` (``core.swarm_out._BATCH``, the
    batch a dispatch belongs to, is read only on the event loop for this reason). A pooled
    ``fn`` that must read one is wrapped with
    ``functools.partial(contextvars.copy_context().run, fn, *args)`` at that callsite."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(get_pool(name), fn, *args)


class StartTimeout(TimeoutError):
    """``run_started``: no thread of the pool started the call within its queue bound
    (the call was dropped before it ran). ``queued``: the seconds it waited."""

    def __init__(self, queued: float):
        super().__init__(f"no thread within {queued:.2f}s")
        self.queued = queued


class RunTimeout(TimeoutError):
    """``run_started``: the call started but ran past its timeout (its thread may finish
    later; its answer is dropped). ``queued`` / ``ran``: seconds waiting, then running."""

    def __init__(self, queued: float, ran: float):
        super().__init__(f"ran {ran:.2f}s after {queued:.2f}s queued")
        self.queued, self.ran = queued, ran


class Deadlined:
    """A client whose calls refuse to start past ``deadline`` (time.monotonic()): a read
    run with ``run_started`` that ran past its timeout, its answer already dropped, stops at
    its next call (a ``TimeoutError`` with ``why``) instead of holding a thread of its pool
    for every call left. Anything that is not a call (``exceptions``) is the client's own."""

    def __init__(self, client: Any, deadline: float, why: str = "the read ran past its time"):
        self._client, self._deadline, self._why = client, deadline, why

    def __getattr__(self, name: str) -> Any:
        got = getattr(self._client, name)
        if not callable(got):
            return got

        def call(*args: Any, **kwargs: Any) -> Any:
            if time.monotonic() >= self._deadline:
                raise TimeoutError(self._why)
            return got(*args, **kwargs)
        return call


async def run_started(name: str, fn: Callable[[], T], timeout: float,
                      queue_timeout: float) -> tuple[T, float, float]:
    """``fn()`` on the named pool with ``timeout`` counted from the moment a thread starts
    it, and the wait for that thread bounded by ``queue_timeout`` on its own (a call not
    started by then is cancelled: it never runs). Returns (result, seconds queued, seconds
    run); raises ``StartTimeout`` / ``RunTimeout``, or what ``fn`` raised.

    A deadline taken at submit time would also count the queue, so every call queued
    behind a busy pool would time out together while the work itself is quick."""
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    at: dict[str, float] = {}
    submitted = time.monotonic()

    def _run() -> T:
        at["start"] = time.monotonic()
        try:
            loop.call_soon_threadsafe(started.set)
        except RuntimeError:            # the caller's loop is gone: nobody waits for the stamp
            pass
        return fn()

    job = get_pool(name).submit(_run)
    fut = asyncio.wrap_future(job, loop=loop)
    waiter = asyncio.ensure_future(started.wait())
    try:
        await asyncio.wait({fut, waiter}, timeout=queue_timeout, return_when=asyncio.FIRST_COMPLETED)
    except BaseException:
        fut.cancel()
        raise
    finally:
        waiter.cancel()
    if "start" not in at and job.cancel():   # True only while no thread has taken it
        fut.cancel()
        raise StartTimeout(time.monotonic() - submitted)
    start = at.get("start", time.monotonic())  # taken this instant: its stamp may lag
    queued = start - submitted
    try:
        result = await asyncio.wait_for(fut, max(0.0, timeout - (time.monotonic() - start)))
    except asyncio.TimeoutError:
        raise RunTimeout(queued, time.monotonic() - start) from None
    return result, queued, time.monotonic() - start


async def run_nav(fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """``asyncio.to_thread`` for Left Nav endpoints: same call shape (kwargs too), on
    the ``nav`` pool. Design left-nav-backend-and-visual-system.md B4.

    A call that waited ``NAV_QUEUE_WARN_S`` or longer for a free thread is logged
    (function name + wait), so a full nav pool shows in the daemon log."""
    call = functools.partial(fn, *args, **kwargs)
    queued = time.monotonic()

    def _timed() -> T:
        waited = time.monotonic() - queued
        if waited >= NAV_QUEUE_WARN_S:
            logger.warning("nav pool: %s waited %.2fs for a thread",
                           getattr(fn, "__qualname__", repr(fn)), waited)
        return call()

    return await run_in("nav", _timed)


async def run_nav_action(fn: Callable[..., T], *args: Any) -> T:
    """A Left Nav ACTION that runs seconds to minutes (Jobs Run now, Hive verify), on
    the ``nav_action`` pool so it never holds a thread an overlay read waits on."""
    return await run_in("nav_action", fn, *args)


def shutdown(wait: bool = False) -> None:
    """Shut down all pools. Registered via ``atexit`` (fires at interpreter
    exit). ``wait=False`` so shutdown never blocks daemon stop on an in-flight
    slow job (the OS reaps the threads). NOTE: not yet wired into the FastAPI
    lifespan teardown — atexit is the sole trigger today; in-flight briefing/llm
    threads are not drained on a graceful lifespan stop (acceptable: wait=False
    + daemon process exit reaps them)."""
    global _shutdown
    with _lock:
        _shutdown = True
        for pool in _pools.values():
            pool.shutdown(wait=wait)
        _pools.clear()


atexit.register(lambda: shutdown(wait=False))
