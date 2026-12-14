"""When a Bot wakes (design §4): on its input's own events, and on its local-time timer.

- ``input_event(kind)``: the code that stores an input's new items calls this right
  after storing them (the Inbox runner, ``core.inbox.runner.ingest``). Every Bot whose
  definition has a trigger ``{input: <kind>}`` is woken. It returns at once: the Bots
  are listed and woken in a task of their own, off the caller's path.
- ``run_timer_loop()``: a daemon task (started in ``main``'s lifespan only where
  ``should_run``: the backend that owns backend.json on the person's own machine, the one
  that runs the Inbox, or on a Hive that stays, for the Bots it keeps for its Host; never
  a second backend, which must not act as the person) that wakes a Bot at each of its ``{timer: "HH:MM"}``
  times, in local time, once per day and time. It is not the hourly job scheduler. Each
  tick fires every time since the tick before it on the same day, so a late tick never
  skips one. A time of today that passed before the loop started (the backend started
  late, the app was closed) is made up once at the start (``missed_timers``): the latest
  such time of each Bot whose ledger has no timer wake today, marked ``made_up`` (design
  §8.2 A: the morning digest still goes out that day). Hosted Bots are not made up here.

- ``poll_inputs()``: the inputs whose adapter polls its own source (``POLL_EVERY_S``,
  ``core.bots.inputs.pollers``: each review source on its own) are read every that many
  seconds from the timer loop, in a task of its own. A poll that finds something new
  (``poll()`` True) wakes the Bots on that input (``input_event``); one that finds nothing
  writes nothing and wakes only the Bots whose newest wake failed because that input could
  not be read (``_failed_on_input``): the poll already reported what came in while they
  failed, so without this they would wait for the next new item. A source whose Bots set ``review.stable_after_s`` is
  polled once per wait they ask for (``_stable_after``), and keeps what it reported per
  wait. Every poll reports the source's health
  (``inputs.report_health``): a login that expired (``SourceAuthError``) or a queue that
  cannot be read is unhealthy with its fix, one Needs You item, and wakes nobody, so it
  never counts toward a Bot's failure streak (design 2026-12-08-bots-review §3.7). A
  poll that does not answer in ``POLL_TIMEOUT_S`` (a hang) is unhealthy too. Only the
  inputs some Bot's definition names are polled, and a source whose ``configured()``
  says it is not set up here (``inputs.source_configured``) is not polled at all: no
  server started, and an earlier health report of it is dropped. A poll whose adapter was
  replaced while it ran (``crux.set_alias``: new options) reports no health
  (``inputs.is_registered``); what new it found still wakes the Bots. What "set up" means is
  the adapter's: crux needs its alias and host, GitHub only an installed ``gh`` (whether it
  is signed in cannot be told without a network call, so a signed-out ``gh`` is polled
  and reported once, with ``gh auth login`` as the fix).

One wake per Bot at a time (``request_wake``): a trigger that arrives while the Bot is
awake marks it to wake once more when that wake ends, so an event is never lost and
never runs twice in parallel. The triggers queued meanwhile are merged into that one
wake: a timer wins (its digest is due), and every other queued trigger is kept in its
``also`` list.

A Bot whose home is another machine wakes there, never here (``runner.ELSEWHERE``). On
the person's machine the timer loop also syncs those Bots every
``hosting.SYNC_EVERY_S`` (core/bots/hosting: their package out, their records in), in a
task of its own so a slow machine never holds a timer back. On a Hive that keeps Bots for
its Host (``run_timer_loop(hosted=True)``) the loop and the input events wake those
(core/bots/hosted) instead, and only those: a Hive never wakes a Bot of its own
workspace, and it has no owner resolver, so nothing there delivers as the person.

``should_run(backend_mode, owns_backend_json, carrier)`` decides where the loop starts:
the owner backend (the one that wrote backend.json) on the person's own machine
(``RUN_MODES``), or the owner backend of a Hive that stays (any carrier but an Elastic
Workers microVM, ``agentcore``, where nothing stays between runs), for hosted Bots only.
A second backend on the person's machine (dev, a probe) never runs it.

Public: ``should_run``, ``hosted_mode``, ``input_event``, ``request_wake``,
``run_timer_loop``, ``missed_timers``, ``poll_inputs``, ``TIMER_TICK_S``, ``RUN_MODES``,
``POLL_TIMEOUT_S``.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

logger = logging.getLogger(__name__)

TIMER_TICK_S = 30
#: the backend modes a Bot runs in: the person's own machine (daemon on macOS, the app's
#: child process on Windows / Linux), as the Inbox runner (``core.inbox.runner``)
RUN_MODES = ("daemon", "subprocess")

_running: dict[str, asyncio.Task] = {}
_again: dict[str, dict] = {}
_tasks: set[asyncio.Task] = set()


#: the Hive carrier where nothing stays between runs: no Bot is kept there
EPHEMERAL_CARRIER = "agentcore"


def hosted_mode(backend_mode: str) -> bool:
    """Whether the timer loop here wakes the Bots kept for a Host (a Hive), not the
    workspace's own."""
    return backend_mode == "hive"


def should_run(backend_mode: str, owns_backend_json: bool, carrier: Optional[str] = None) -> bool:
    """Whether this backend runs the Bots timer loop (module docstring): only the backend
    that owns backend.json; on the person's own machine it wakes their Bots and delivers
    their messages, on a Hive that stays (*carrier* not ``agentcore``) it wakes only the
    Bots hosted there."""
    if not owns_backend_json:
        return False
    if backend_mode in RUN_MODES:
        return True
    return hosted_mode(backend_mode) and carrier != EPHEMERAL_CARRIER


def _workspace() -> Path:
    from config import get_swarmws
    return Path(get_swarmws())


def _keep(task: asyncio.Task) -> asyncio.Task:
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return task


async def _wake_loop(bot_id: str, trigger: dict, hosted: bool = False) -> None:
    from core.bots import runner
    while True:
        await runner.wake(bot_id, trigger, hosted=hosted)
        nxt = _again.pop(bot_id, None)
        if nxt is None:
            return
        trigger = nxt


def request_wake(bot_id: str, trigger: dict, hosted: bool = False) -> Optional[asyncio.Task]:
    """Wake *bot_id* now, or once more after the wake in progress. *hosted*: a Bot this
    machine keeps for its Host. Needs a running event loop."""
    task = _running.get(bot_id)
    if task is not None and not task.done():
        _again[bot_id] = _merge(_again.get(bot_id), dict(trigger))
        return None
    task = asyncio.get_running_loop().create_task(_wake_loop(bot_id, dict(trigger), hosted),
                                                  name=f"bot-wake:{bot_id}")
    _running[bot_id] = task
    task.add_done_callback(lambda t, b=bot_id: _running.pop(b, None) if _running.get(b) is t else None)
    return _keep(task)


def _merge(queued: Optional[dict], new: dict) -> dict:
    """The one trigger a Bot wakes with for everything queued while it was awake: a
    timer wins (a later timer over an earlier one), else the newest trigger; every other
    trigger queued is kept in ``also`` (module docstring)."""
    if queued is None:
        return new
    also = [*queued.get("also", []), *new.pop("also", [])]
    timer_waits = queued.get("kind") == "timer" and new.get("kind") != "timer"
    first, second = (queued, new) if timer_waits else (new, queued)
    first = {k: v for k, v in first.items() if k != "also"}
    second = {k: v for k, v in second.items() if k != "also"}
    if second != first and second not in also:
        also.append(second)
    out = dict(first)
    if also:
        out["also"] = [a for i, a in enumerate(also) if a not in also[:i] and a != first]
    return out


def missed_timers(now: datetime) -> list[tuple[str, str]]:
    """``(bot, HH:MM)`` for each Bot whose latest timer of today is at or before *now*
    (local) and whose ledger records no timer wake today (module docstring). Blocking
    (definitions and ledgers)."""
    from core.bots import ledger
    from core.bots.definition import list_bots, load_bot
    today, until = now.date(), now.strftime("%H:%M")
    ws = _workspace()
    out = []
    for bot_id in list_bots(ws):
        defn = load_bot(ws, bot_id)
        passed = sorted(t for t in defn.timers if t <= until) if not defn.problems else []
        if not passed:
            continue
        last = ledger.summary(bot_id).get("last_timer_at")
        try:
            day = datetime.fromisoformat(str(last)).astimezone().date() if last else None
        except ValueError:
            day = None
        if day != today:
            out.append((bot_id, passed[-1]))
    return out


def _bots_on(predicate: Callable) -> list[str]:
    from core.bots.definition import list_bots, load_bot
    ws = _workspace()
    return [b for b in list_bots(ws) if predicate(load_bot(ws, b))]


def _hive() -> bool:
    import os
    return os.environ.get("SWARMAI_MODE") == "hive"


async def _wake_input(kind: str) -> list[str]:
    from core import executors
    if _hive():
        from core.bots import hosted
        ids = await executors.run_in("bots", hosted.wakes_on_input, kind)
    else:
        ids = await executors.run_in("bots", _bots_on, lambda d: d.wakes_on_input(kind))
    for bot_id in ids:
        request_wake(bot_id, {"kind": "input", "value": kind}, hosted=_hive())
    return ids


def input_event(kind: str) -> Optional[asyncio.Task]:
    """An input stored new items: wake the Bots that wake on it (module docstring).
    Never raises; without a running event loop it does nothing."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return None
    try:
        return _keep(loop.create_task(_wake_input(kind), name=f"bot-input:{kind}"))
    except Exception:  # noqa: BLE001 — the input's own work never fails on a Bot
        logger.warning("bots: input event %s not delivered", kind, exc_info=True)
        return None


#: a poll that takes this long is a hang: the source is reported as not answering
POLL_TIMEOUT_S = 120
#: (kind, source) -> the loop time of its last poll
_polled: dict[tuple[str, str], float] = {}


def _inputs_read() -> set[str]:
    """The input kinds a Bot definition without problems names. Blocking (definitions)."""
    from core.bots.definition import list_bots, load_bot
    ws = _workspace()
    out: set[str] = set()
    for bot_id in list_bots(ws):
        defn = load_bot(ws, bot_id)
        if not defn.problems:
            out.update(defn.inputs)
    return out


def _stable_after() -> dict[str, list[int]]:
    """``{input kind: every review.stable_after_s of the Bots without problems that name
    it}``, for the kinds where one is not the default: the source is polled once per wait,
    and a source keeps what it reported per wait, so each Bot is woken when its own wait
    has passed (one that waits less, sooner; one that waits more, still). Blocking
    (definitions)."""
    from core.bots.definition import list_bots, load_bot
    from core.bots.review import STABLE_S
    ws = _workspace()
    waits: dict[str, set[int]] = {}
    for bot_id in list_bots(ws):
        defn = load_bot(ws, bot_id)
        if defn.problems:
            continue
        for kind in defn.inputs:
            waits.setdefault(kind, set()).add(defn.review.stable_after_s)
    return {kind: sorted(w) for kind, w in waits.items() if w != {STABLE_S}}


async def poll_inputs(now: float) -> list[str]:
    """One round of polls at loop time *now* (module docstring): every poller whose
    ``POLL_EVERY_S`` passed since its last poll is read once. Returns the input kinds whose
    Bots it woke. Never raises (a cancellation goes on)."""
    from core import executors
    from core.bots import inputs
    from core.bots.review import STABLE_S
    from core.inbox.sources.base import SourceAuthError
    woke: list[str] = []
    retry: list[tuple[str, float]] = []
    pollers = inputs.pollers()
    if not pollers:
        return woke
    try:
        read = await executors.run_in("bots", _inputs_read)
    except Exception:  # noqa: BLE001 — cannot tell which inputs a Bot reads: poll none this round
        logger.warning("bots: the inputs the Bots read could not be listed", exc_info=True)
        return woke
    try:
        stable = await executors.run_in("bots", _stable_after)
    except Exception:  # noqa: BLE001 — every source polls with its own default wait then
        logger.warning("bots: the Bots' review waits could not be read", exc_info=True)
        stable = {}
    for kind, source, adapter in pollers:
        # a source no Bot reads, or one not set up on this machine (no sign-in, no
        # options), is not read at all: no server started, no health reported
        if kind not in read or not inputs.source_configured(adapter):
            inputs.forget_health(kind, source)
            continue
        try:
            every = float(adapter.POLL_EVERY_S)
        except (TypeError, ValueError):
            continue
        last = _polled.get((kind, source))
        if last is not None and now - last < every:
            continue
        _polled[(kind, source)] = now
        new = False
        failed: Optional[tuple[str, str]] = None
        # once per wait the Bots on this input ask for (the default without a keyword); each
        # its own try: what one wait found (and recorded as reported) still wakes the Bots
        # when a later one fails
        for wait in stable.get(kind) or [None]:
            extra = {} if wait is None or wait == STABLE_S else {"stable_after_s": wait}
            try:
                new = bool(await asyncio.wait_for(adapter.poll(**extra), timeout=POLL_TIMEOUT_S)) or new
            except asyncio.CancelledError:
                raise
            except SourceAuthError as exc:
                failed = failed or (getattr(exc, "fix", "") or "", str(exc))
            except asyncio.TimeoutError:
                failed = failed or ("", f"it did not answer in {POLL_TIMEOUT_S} s")
            except Exception as exc:  # noqa: BLE001 — an unreadable queue is never "nothing new"
                logger.warning("bots: poll of %s %s failed", kind, source, exc_info=True)
                failed = failed or ("", f"it could not be read ({type(exc).__name__})")
            if failed:
                break         # the source is unhealthy: the other waits wait for the next round
        # replaced while it polled (new options): its health is not the new source's, but
        # a new revision it found (and recorded as reported) still wakes the Bots
        if inputs.is_registered(kind, source, adapter):
            if failed:
                inputs.report_health(kind, source, False, failed[0], why=failed[1])
            else:
                inputs.report_health(kind, source, True)
        if new and kind not in woke:
            woke.append(kind)
        elif not failed and kind not in woke and all(k != kind for k, _ in retry):
            retry.append((kind, every))
    for kind in woke:
        try:
            await _wake_input(kind)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 — tried again at the next poll that finds something
            logger.warning("bots: input %s woke nobody", kind, exc_info=True)
    # a readable input with nothing new still wakes the Bots whose last wake failed on it:
    # this poll's source reported what arrived while they failed, so no later "new" would
    # wake them for it
    for kind, every in retry:
        try:
            ids = await executors.run_in("bots", _failed_on_input, kind, every)
        except Exception:  # noqa: BLE001 — tried again at the next healthy poll
            logger.warning("bots: the Bots that failed on %s could not be listed", kind, exc_info=True)
            continue
        for bot_id in ids:
            request_wake(bot_id, {"kind": "input", "value": kind})
    return woke


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


#: the most a failing Bot's retries are spaced, in poll intervals (1, 2, 4, 8, then 16)
RETRY_SPACING_MAX = 16


def _failed_on_input(kind: str, every: float, now: Optional[datetime] = None) -> list[str]:
    """The Bots of this machine on input *kind* whose newest wake failed because *kind*
    could not be read (its ``input_errors`` name it), and whose retry is due. Only such a
    failure is retried on a healthy poll: the poll shows the input readable again, while a
    failure elsewhere waits for the next new item or timer. The poll's queue can read while
    one change's page still cannot, so the retries space out: the *n*-th failure in a row
    waits 2**(n-1) poll intervals of *every* seconds (at most ``RETRY_SPACING_MAX``) after
    that wake; the streak counts from the person's last resume, as the Bot's status does.
    A paused Bot is not listed (it is not woken, so its failed wake would stay newest and
    be due at every poll), nor one kept for a Host. Blocking."""
    if _hive():
        return []
    from core.bots import ledger, store
    now = now or _utcnow()
    out = []
    for bot_id in _bots_on(lambda d: d.wakes_on_input(kind)):
        if store.is_paused(bot_id):
            continue
        summary = ledger.summary_for(bot_id)
        wakes = summary.get("last_wakes") or []
        last = wakes[0] if wakes else None
        if not (isinstance(last, dict) and last.get("outcome") == "failed"
                and kind in (last.get("input_errors") or {})):
            continue
        try:
            at = datetime.fromisoformat(str(last.get("at")))
        except ValueError:
            at = None
        if at is not None and at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)   # an old record without a zone: UTC, as written
        streak = max(1, int(summary.get("failure_streak") or 1))
        spacing = every * min(2 ** (streak - 1), RETRY_SPACING_MAX)
        if at is None or (now - at).total_seconds() >= spacing:
            out.append(bot_id)
    return out


def due_timers(last: datetime, now: datetime, fired: set[tuple[str, str, str]]) -> list[tuple[str, str]]:
    """The (bot, HH:MM) timers of today whose time is after *last* and at or before *now*
    (local), not fired yet: a tick that came late still fires the minutes it skipped. A
    new day starts from midnight. Blocking (definition reads)."""
    from core.bots.definition import list_bots, load_bot
    day = now.date().isoformat()
    after = last.strftime("%H:%M") if last.date() == now.date() else ""
    until = now.strftime("%H:%M")
    ws = _workspace()
    out = []
    for bot_id in list_bots(ws):
        defn = load_bot(ws, bot_id)
        if defn.problems:
            continue
        for t in defn.timers:
            if (after < t <= until if after else t <= until) and (bot_id, day, t) not in fired:
                out.append((bot_id, t))
    return out


async def run_timer_loop(clock: Callable[[], datetime] = datetime.now, hosted: bool = False) -> None:
    """Wake each Bot at its timer times, local time, and (on the person's machine) sync
    the Bots whose home is elsewhere (module docstring). *hosted*: this is a Hive, and the
    Bots it wakes are those it keeps for its Host. Never raises."""
    from core import executors
    from core.bots import hosted as hosted_bots
    from core.bots import hosting
    fired: set[tuple[str, str, str]] = set()
    last = clock()
    synced_at = 0.0
    sync_task: Optional[asyncio.Task] = None
    poll_task: Optional[asyncio.Task] = None
    due = hosted_bots.due_timers if hosted else due_timers
    if not hosted:
        try:
            # the morning timer missed while the backend was not running, made up once today
            for bot_id, t in await executors.run_in("io", missed_timers, last):
                fired.add((bot_id, last.date().isoformat(), t))
                request_wake(bot_id, {"kind": "timer", "value": t, "made_up": True})
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 — the loop runs on without it
            logger.warning("bots: missed timers not made up", exc_info=True)
    while True:
        try:
            now = clock()
            # the definition reads run on 'io', never behind a wake on the 'bots' pool
            for bot_id, t in await executors.run_in("io", due, last, now, fired):
                fired.add((bot_id, now.date().isoformat(), t))
                request_wake(bot_id, {"kind": "timer", "value": t}, hosted=hosted)
            today = now.date().isoformat()
            fired = {f for f in fired if f[1] == today}
            last = now
            mono = asyncio.get_running_loop().time()
            if not hosted and mono - synced_at >= hosting.SYNC_EVERY_S and \
                    (sync_task is None or sync_task.done()):
                synced_at = mono
                sync_task = _keep(asyncio.get_running_loop().create_task(hosting.sync_all(),
                                                                         name="bots-hosting-sync"))
            from core.bots.inputs import pollers
            if pollers() and (poll_task is None or poll_task.done()):
                # the inputs that poll their own source, in a task of their own: a slow
                # source never holds a timer back
                poll_task = _keep(asyncio.get_running_loop().create_task(poll_inputs(mono),
                                                                         name="bots-input-poll"))
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 — tried again next tick
            logger.warning("bots: timer tick failed", exc_info=True)
        await asyncio.sleep(TIMER_TICK_S)
