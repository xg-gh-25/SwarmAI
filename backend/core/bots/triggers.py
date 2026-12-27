"""The one Bot runtime (design §4; docs/design/2026-12-14-bots-restart-reconcile.md O1-O3, R1-R3): every
Bot, on every input, is brought online, woken on outstanding work and resumed after a
restart by the same code. An input is a plug-in with one contract (``core.bots.inputs``:
``connect``, ``outstanding``, ``pending``); a new kind of Bot or input brings nothing of
its own here.

**Online first** (O1). ``run_timer_loop`` starts with the start sequence, in a task of its
own (``reconcile_at_start``: chat and the rest of the backend never wait for it):

1. every input some Bot reads is connected at once (``connect_inputs``: its ``connect()``,
   at most ``CONNECT_TIMEOUT_S``), so each one has a health report within a minute: until
   then a Bot reading it is ``connecting`` (``core.bots.runner.running_status``), after it
   ``online``, or ``offline`` with the fix;
2. each Bot whose last wake was started and has no end record (a stop killed it:
   ``ledger.summary``'s ``interrupted``) is woken with ``{"kind": "resume"}``
   (``resume_interrupted``). The reviews that wake finished have their own records, so
   the resumed wake does only the rest. A wake that is running now is no killed one, and
   a wake killed ``RESUME_LIMIT`` times in a row (its resume was killed too: it may be what
   stops the backend) is not resumed again: it gets a ``failed`` record, which counts in the
   failure streak and reaches Needs You, and the Bot is held for one interval (``_hold``):
   no automatic wake of it starts then, from this start's check, a hint, a timer or a
   made-up timer (``request_wake`` drops them; no timer fires before the holds are
   applied), so a wake that takes the backend down never runs right at a start. The hold
   is read from the ledger (its give-up record, ``gave_up``), so a restart during it keeps
   it. The person resuming it ends the hold (``check_now(bot_id=...)``, and a resume newer
   than the give-up; for a Bot kept for a Host, the resume its package carries,
   ``resumed_at``, routers/hive_bots). It is not stopped: after the interval it wakes as usual;
3. every Bot is checked once (``check``);
4. the timers of today that passed while the backend was not running are made up
   (``missed_timers``), after the resume, so a made-up timer is never taken for a killed
   wake.

**Wake on outstanding work, never on news** (R1). On every check the runtime asks, for
each Bot that can run (``runner.RUNNABLE``; one paused, not set up or changed is never
woken, and stays so through every start) and has no wake running now (that wake reads
the same work; what it leaves is found at the next check): does an input it wakes on (a ``{input: <kind>}``
trigger of its definition, accepted by the person) have ``outstanding > 0`` past the
Bot's own cursor (``inputs.cursor_for``), or is an open loop's activity or reminder due
(``core.bots.loops``)? Any yes wakes the Bot. Both are read from the source's own list and
the Bot's own ledger, so a wake that failed, was skipped or was killed leaves its work
outstanding and a later check wakes the Bot again: nothing an adapter must remember can
be lost. An input is asked once per ``inputs.check_every`` (its ``POLL_EVERY_S``, else
``inputs.CHECK_EVERY_S``); the code that stores an input's new items may ask for a check
at once (``check_now``, the Inbox's ingest does): a hint, never the record. Each
``outstanding`` (and ``connect``) reports the input's health (``inputs.report_health``,
by the adapter itself for one that reports its sources', ``REPORTS_HEALTH``): a login
that expired (``SourceAuthError``) or an input that cannot be read is unhealthy with its
fix, one Needs You item, and wakes nobody for that input; a call that does not answer in
``POLL_TIMEOUT_S`` is a hang, unhealthy too. An input that is unhealthy is connected
again at each check until it answers. While the model itself cannot be reached (the
sign-in ended, the region or the network refuses it: ``core.bots.model_gate``) no Bot is
woken for work that needs it, and every Bot is checked at once when it answers again. Only the inputs some Bot reads are connected, and
one whose ``configured()`` says it is not set up here (``inputs.source_configured``) is
not read at all: no server started, and an earlier health report of it is dropped.

**Timers.** ``run_timer_loop`` also wakes a Bot at each of its ``{timer: "HH:MM"}`` times,
in local time, once per day and time. It is not the hourly job scheduler. Each tick
fires every time since the tick before it on the same day, so a late tick never skips
one. A time of today that passed before the loop started (the backend started late, the
app was closed, a stop killed the timer's wake) is made up once at the start
(``missed_timers``, in the start sequence): the latest such time of each Bot whose
ledger has no timer wake today, marked ``made_up`` (design §8.2 A: the morning digest
still goes out that day).
Hosted Bots are not made up here.

**Review state.** On the person's machine each tick also starts, for each Bot that reads
``code_review``, at most once per that input's check interval (the interval its source's
list is polled at), a background round that reads the state now of the changes its Work
page shows and stores it (``refresh_reviews``, ``core.bots.review_live``): the page answers
from that store and never reads the review source itself. A Hive keeps none.

One wake per Bot at a time (``request_wake``): a wake asked for while the Bot is awake
marks it to wake once more when that wake ends, so it is never lost and never runs twice
in parallel. The triggers queued meanwhile are merged into that one wake: a timer wins
(its digest is due), and every other queued trigger is kept in its ``also`` list.

**Where it runs.** ``should_run(backend_mode, owns_backend_json, carrier)`` decides: the
owner backend (the one that wrote backend.json) on the person's own machine
(``RUN_MODES``: the daemon on macOS, the app's child process on Windows / Linux, as the
Inbox runner ``core.inbox.runner``), or the owner backend of a Hive that stays (any
carrier but an Elastic Workers microVM, ``agentcore``, where nothing stays between runs),
for hosted Bots only. A second backend on the person's machine (dev, a probe) never runs
it, and there a Bot's status is read from its ledger alone (``running_here``). A Bot
whose home is another machine wakes there, never here (``runner.ELSEWHERE``). On the
person's machine the loop also syncs those Bots every ``hosting.SYNC_EVERY_S``
(core/bots/hosting: their package out, their records in), in a task of its own so a slow
machine never holds a timer back. On a Hive that keeps Bots for its Host
(``run_timer_loop(hosted=True)``) the runtime checks, resumes and wakes those
(core/bots/hosted) instead, and only those: a Hive never wakes a Bot of its own
workspace, and it has no owner resolver, so nothing there delivers as the person.

Public: ``should_run``, ``hosted_mode``, ``request_wake``, ``check_now``, ``check``,
``connect_inputs``, ``resume_interrupted``, ``reconcile_at_start``, ``run_timer_loop``,
``running_here``, ``missed_timers``, ``due_timers``, ``refresh_reviews``, ``TIMER_TICK_S``, ``RUN_MODES``,
``POLL_TIMEOUT_S``, ``CONNECT_TIMEOUT_S``, ``RESUME_LIMIT``.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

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
    """Wake *bot_id* now, or once more after the wake in progress; nothing while a start
    holds the Bot (``_hold``). *hosted*: a Bot this machine keeps for its Host. Needs a
    running event loop."""
    until = _held.get(bot_id)
    if until is not None:
        if asyncio.get_running_loop().time() < until:
            logger.info("bots: %s is held after its wakes were killed; not woken (%s)",
                        bot_id, trigger.get("kind"))
            return None
        _held.pop(bot_id, None)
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


def _hive() -> bool:
    import os
    return os.environ.get("SWARMAI_MODE") == "hive"


#: a call of an input's ``outstanding`` (or ``connect`` after the start) that takes this
#: long is a hang: the input is reported as not answering
POLL_TIMEOUT_S = 120
#: the first ``connect`` of each input at a start: a Bot is online or offline within a minute
CONNECT_TIMEOUT_S = 45

#: ``running``: this process runs the runtime (``run_timer_loop``); ``ready``: its start
#: sequence ended, so the regular checks run; ``holds``: its holds are applied (after the
#: resume step), so timers may fire
_state = {"running": False, "ready": False, "holds": False}
#: (bot, kind or "~loops") -> the loop time of its last check
_checked: dict[tuple[str, str], float] = {}
#: input kind -> the loop time of its last connect while unhealthy
_reconnected: dict[str, float] = {}
#: bot -> the loop time until which no automatic wake of it starts (``_hold``)
_held: dict[str, float] = {}
#: a due check of a Bot that cannot wake now is made again this many seconds later (it may
#: be set up meanwhile), not a whole interval later
NOT_READY_RECHECK_S = 60


def running_here() -> bool:
    """Whether this backend runs the Bot runtime (module docstring, Where it runs)."""
    return _state["running"]


def _busy(bot_id: str) -> bool:
    """Whether a wake of *bot_id* runs (or is queued) in this backend now."""
    task = _running.get(bot_id)
    return task is not None and not task.done()


def _definition(bot_id: str, hosted: bool) -> Any:
    """The Bot's definition only (no status, no ledger): what tells whether a check of it
    is due. Blocking."""
    from core.bots.definition import BotDefinition, Trigger, load_bot
    if not hosted:
        return load_bot(_workspace(), bot_id)
    from core.bots import hosted as hosted_bots
    pkg = hosted_bots.get_package(bot_id)
    if pkg is None:
        return BotDefinition(id=bot_id, problems=["not kept here"])
    d = pkg["definition"]
    return BotDefinition(id=bot_id, inputs=list(d["inputs"]),
                         triggers=[Trigger(t["kind"], t["value"]) for t in d["triggers"]])


def _bot_ids(hosted: bool) -> list[str]:
    """The Bots this runtime keeps: the workspace's, or on a Hive the hosted ones. Blocking."""
    if hosted:
        from core.bots import hosted as hosted_bots
        return hosted_bots.hosted_ids()
    from core.bots.definition import list_bots
    return list_bots(_workspace())


def _loader(hosted: bool) -> Callable:
    from core.bots import runner
    if hosted:
        from core.bots import hosted as hosted_bots
        return hosted_bots.load_state
    return runner._load


def _view(bot_id: str, hosted: bool) -> Any:
    """``(WakeState, BotView)`` of *bot_id*, read as its wake reads it. Blocking."""
    from core.bots import runner
    from core.bots.inputs import BotView
    state = _loader(hosted)(_workspace(), bot_id)
    since = None if hosted else runner.tries_since_of(bot_id, state.accepted)
    return state, BotView(bot_id=bot_id, definition=state.definition, records=state.records,
                          summary=state.summary, since=since)


def _can_wake(state: Any) -> bool:
    from core.bots import runner
    return (state.status.state in runner.RUNNABLE
            and not getattr(state.status.home, "remote", False))


def _kinds_read(hosted: bool) -> set[str]:
    """The input kinds a Bot definition without problems names. Blocking."""
    from core.bots.definition import load_bot
    out: set[str] = set()
    if hosted:
        from core.bots import hosted as hosted_bots
        for bot_id in hosted_bots.hosted_ids():
            pkg = hosted_bots.get_package(bot_id)
            if pkg:
                out.update(pkg["definition"]["inputs"])
        return out
    ws = _workspace()
    for bot_id in _bot_ids(False):
        defn = load_bot(ws, bot_id)
        if not defn.problems:
            out.update(defn.inputs)
    return out


def _fix_of(exc: BaseException) -> tuple[str, str]:
    from core.inbox.sources.base import SourceAuthError
    if isinstance(exc, SourceAuthError):
        return getattr(exc, "fix", "") or "", str(exc)
    if isinstance(exc, asyncio.TimeoutError):
        return "", "it did not answer in time"
    return "", f"it could not be read ({type(exc).__name__})"


async def _read(kind: str, adapter: Any, call: Callable[[], Any], timeout: float) -> tuple[bool, Any]:
    """Run one read of input *kind* (``connect`` or ``outstanding``) under *timeout* and
    report its health (module docstring): ``(answered, value)``. Never raises but for a
    cancellation."""
    from core import executors
    from core.bots import inputs
    own = getattr(adapter, "REPORTS_HEALTH", False)
    try:
        value = await asyncio.wait_for(call(), timeout=timeout)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 — an unreadable input is never "nothing outstanding"
        if not isinstance(exc, asyncio.TimeoutError):
            logger.warning("bots: input %s could not be read", kind, exc_info=True)
        fix, why = _fix_of(exc)
        if isinstance(exc, asyncio.TimeoutError):
            why = f"it did not answer in {int(timeout)} s"
        # an adapter that reports its own sources reports what it could; a source with no
        # report yet (a hang) is reported here, so none stays connecting
        sources = await executors.run_in("io", inputs.health_sources, kind) if own else [""]
        if inputs.is_registered(kind, "", adapter):
            seen = {(h["kind"], h["source"]) for h in inputs.health()}
            for src in sources:
                if not own or isinstance(exc, asyncio.TimeoutError) or (kind, src) not in seen:
                    inputs.report_health(kind, src, False, fix, why=why)
        return False, None
    if not own and inputs.is_registered(kind, "", adapter):
        inputs.report_health(kind, "", True)
    return True, value


async def connect_inputs(hosted: bool = False, timeout: float = CONNECT_TIMEOUT_S) -> list[str]:
    """Bring every input some Bot reads online at once (module docstring, Online first):
    each ``connect()`` concurrently, at most *timeout*; an input no Bot reads, or not set
    up here, is not connected and its health report is dropped. Returns the kinds that
    answered. Never raises but for a cancellation."""
    from core import executors
    from core.bots import inputs
    try:
        read = await executors.run_in("io", _kinds_read, hosted)
    except Exception:  # noqa: BLE001 — nothing known to connect: the checks connect them
        logger.warning("bots: the inputs the Bots read could not be listed", exc_info=True)
        return []
    found = sorted(inputs.adapters().items())
    ready = await inputs.configured_of([a for _k, a in found])
    todo = []
    for (kind, adapter), ok in zip(found, ready):
        if kind not in read or not ok:
            for src in await executors.run_in("io", inputs.health_sources, kind) or [""]:
                inputs.forget_health(kind, src)
            if kind == inputs.CODE_REVIEW:
                for src in inputs.review_sources():
                    inputs.forget_health(kind, src)
            continue
        fn = getattr(adapter, "connect", None)
        todo.append((kind, adapter, fn if callable(fn) else _nothing))
    got = await asyncio.gather(*(_read(k, a, fn, timeout) for k, a, fn in todo))
    return [k for (k, _a, _f), (ok, _v) in zip(todo, got) if ok]


async def _nothing() -> None:
    return None


async def _reconnect(now: float, hosted: bool) -> None:
    """Connect again each input whose last report says it cannot be read, once per its
    check interval (module docstring)."""
    from core.bots import inputs
    bad = {h["kind"] for h in inputs.unhealthy()}
    for kind in sorted(bad):
        adapter = inputs.adapter_for(kind)
        if adapter is None:
            continue
        last = _reconnected.get(kind)
        if last is not None and now - last < inputs.check_every(adapter):
            continue
        if not await inputs.is_configured(adapter):
            continue
        _reconnected[kind] = now
        fn = getattr(adapter, "connect", None)
        await _read(kind, adapter, fn if callable(fn) else _nothing, POLL_TIMEOUT_S)


def _loop_work(state: Any, now: datetime) -> bool:
    """Whether an open loop of the Bot has activity to read or a reminder due (the work
    a wake's step ②b does, ``core.bots.loops``). Blocking."""
    from core.bots import loops
    open_items = loops.normalize_items(state.summary.get("open_items") or [])
    activity, _unread = loops.relevant(loops.pending(state.definition.id, state.definition.inputs),
                                       open_items)
    if activity:
        return True
    return bool(loops.reminders_due(state.records, open_items, now))


def _reminder_due(state: Any, now: datetime) -> bool:
    """Whether an open loop's reminder is due: the loop work that needs no model. Blocking."""
    from core.bots import loops
    return bool(loops.reminders_due(state.records, loops.normalize_items(
        state.summary.get("open_items") or []), now))


def _due(key: tuple[str, str], every: float, now: float, force: bool) -> bool:
    """Whether the check *key* is due (it is marked when it is made, ``_checked``)."""
    last = _checked.get(key)
    return force or last is None or now - last >= every


def _hold(bot_id: str, hosted: bool, now: float, seconds: Optional[float] = None) -> None:
    """Hold the Bot for *seconds* (default its interval, ``_hold_every``) after *now*
    (module docstring): no automatic wake of it (``request_wake``), and its inputs and
    loops asked again only then (``_checked``). Blocking (its definition)."""
    every = _hold_every(bot_id, hosted)
    span = every if seconds is None else min(float(seconds), every)
    try:
        defn = _definition(bot_id, hosted)
    except Exception as exc:  # noqa: BLE001 — held all the same: request_wake drops its wakes
        logger.warning("bots: %s could not be read to hold it (%s)", bot_id, type(exc).__name__)
        defn = None
    # each check is due again when the hold ends: marked as made (span - every) from now
    for kind in (defn.inputs if defn is not None else ()):
        _checked[(bot_id, kind)] = now + span - every
    _checked[(bot_id, "~loops")] = now + span - every
    _held[bot_id] = now + span


async def _due_inputs(defn: Any, kinds: Optional[set], force: bool, now: float) -> list[tuple[str, Any]]:
    """``(kind, adapter)`` of each input of *defn* it wakes on whose check is due. The caller
    marks them as checked before its next await."""
    from core.bots import inputs
    out = []
    for kind in defn.inputs:
        if not defn.wakes_on_input(kind) or (kinds and kind not in kinds):
            continue
        adapter = inputs.adapter_for(kind)
        if adapter is not None and _due((defn.id, kind), inputs.check_every(adapter), now, force):
            out.append((kind, adapter))
    ready = await inputs.configured_of([a for _k, a in out])
    # due still: another check of the Bot (a hint) may have made one of them meanwhile
    return [(kind, a) for (kind, a), ok in zip(out, ready)
            if ok and _due((defn.id, kind), inputs.check_every(a), now, force)]


async def _check_bot(bot_id: str, hosted: bool, kinds: Optional[set], force: bool,
                     now: float, clock: Callable[[], datetime]) -> Optional[dict]:
    """Check one Bot (module docstring, R1) and wake it when anything is outstanding;
    returns the trigger it was woken with, or None. Its state and ledger are read only
    when one of its checks is due."""
    from core import executors
    from core.bots import inputs, model_gate
    until = _held.get(bot_id)
    if _busy(bot_id) or (until is not None and now < until):
        return None         # its wake reads the same work; a held Bot is not woken
    defn = await executors.run_in("io", _definition, bot_id, hosted)
    if defn.problems:
        return None
    due = await _due_inputs(defn, kinds, force, now)
    loops_key = (bot_id, "~loops")
    # the open loops' activity comes from the Bot's own inputs: a hint for one of them
    # checks them too
    loops_due = (kinds is None or any(k in defn.inputs for k in kinds)) and \
        _due(loops_key, float(inputs.CHECK_EVERY_S), now, force)
    if not due and not loops_due:
        return None
    # each due check counts as made now, whatever the state says below (a paused Bot, an
    # input not accepted): the state is read again only one interval later
    marked = [((bot_id, kind), inputs.check_every(adapter)) for kind, adapter in due]
    if loops_due:
        marked.append((loops_key, float(inputs.CHECK_EVERY_S)))
    for key, _every in marked:
        _checked[key] = now

    def recheck_soon() -> None:
        # it cannot wake now (not set up, changed, paused, its state unreadable): asked
        # again NOT_READY_RECHECK_S later, not a whole interval later
        for key, every in marked:
            _checked[key] = now - every + min(every, NOT_READY_RECHECK_S)
    try:
        state, view = await executors.run_in("io", _view, bot_id, hosted)
    except Exception:
        recheck_soon()
        raise
    if not _can_wake(state):
        recheck_soon()
        return None
    defn = state.definition
    accepted = inputs.accepted_inputs(state.accepted)
    reasons: list[dict] = []
    for kind, adapter in due:
        if kind not in accepted:
            continue
        cursor = inputs.cursor_for(kind, adapter, view)
        ok, count = await _read(kind, adapter, lambda a=adapter, c=cursor: a.outstanding(bot_id, c),
                                POLL_TIMEOUT_S)
        if ok and isinstance(count, int) and count > 0:
            reasons.append({"kind": "input", "value": kind})
    if await executors.run_in("io", model_gate.blocked):
        # the model cannot be reached: only what needs none wakes the Bot (a structured
        # input, a reminder due); the rest stays outstanding until ``_tick`` finds it back
        waits = [r for r in reasons if not inputs.is_structured(inputs.adapter_for(r["value"]))]
        reasons = [r for r in reasons if r not in waits]
        if waits or loops_due:
            await executors.run_in("io", model_gate.hold)
        if not reasons and loops_due and await executors.run_in("io", _reminder_due, state,
                                                                clock().astimezone()):
            reasons.append({"kind": "loops"})
    # any wake does the loop work, so the loops are asked only when no input woke the Bot
    elif not reasons and loops_due:
        if await executors.run_in("io", _loop_work, state, clock().astimezone()):
            reasons.append({"kind": "loops"})
    if not reasons:
        return None
    trigger = dict(reasons[0])
    if reasons[1:]:
        trigger["also"] = reasons[1:]
    request_wake(bot_id, trigger, hosted=hosted)
    return trigger


async def check(hosted: bool = False, *, kinds: Optional[set] = None, force: bool = False,
                now: Optional[float] = None, bots: Optional[set] = None,
                skip: Optional[set] = None,
                clock: Callable[[], datetime] = datetime.now) -> dict[str, dict]:
    """One check of every Bot (module docstring, R1): ``{bot: the trigger it was woken
    with}``. *kinds*: only those inputs (and the open loops of the Bots on them); *bots*:
    only those Bots; *skip*: not those (a start leaves out the Bots it gave up resuming);
    *force*: without waiting for each input's interval. Never raises but for a
    cancellation."""
    from core import executors
    mono = asyncio.get_running_loop().time() if now is None else now
    woke: dict[str, dict] = {}
    try:
        ids = await executors.run_in("io", _bot_ids, hosted)
    except Exception:  # noqa: BLE001 — tried again at the next check
        logger.warning("bots: the Bots could not be listed", exc_info=True)
        return woke
    if bots is not None:
        ids = [b for b in ids if b in bots]
    if skip:
        ids = [b for b in ids if b not in skip]
    for bot_id in ids:
        try:
            trigger = await _check_bot(bot_id, hosted, kinds, force, mono, clock)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 — one Bot never stops the others' check
            logger.warning("bots: check of %s failed", bot_id, exc_info=True)
            continue
        if trigger is not None:
            woke[bot_id] = trigger
    return woke


def check_now(kind: Optional[str] = None, *, bot_id: Optional[str] = None) -> Optional[asyncio.Task]:
    """Check now, a hint and never the record (module docstring): the Bots on input
    *kind* (an input stored new items), or Bot *bot_id* on every input (the person resumed
    it). Never raises; without a running event loop, or before the start sequence ended
    (it checks every Bot itself), it does nothing."""
    if bot_id:
        _held.pop(bot_id, None)        # the person resumed it: no hold of a start stands
        from core.bots import model_gate
        model_gate.ask_soon()
    if not _state["ready"]:
        return None
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return None
    try:
        return _keep(loop.create_task(
            check(_hive(), kinds={kind} if kind else None, bots={bot_id} if bot_id else None, force=True),
            name=f"bot-check:{kind or bot_id}"))
    except Exception:  # noqa: BLE001 — the input's own work never fails on a Bot
        logger.warning("bots: check of %s not started", kind or bot_id, exc_info=True)
        return None


#: a wake killed this many times in a row is not resumed again (module docstring)
RESUME_LIMIT = 2
#: the Bots this backend's start gave up resuming (``resume_interrupted``), and for the ones
#: an earlier start gave up on, what is left of that hold (seconds)
_given_up: set[str] = set()
_hold_for: dict[str, float] = {}


def _give_up(state: Any, bot_id: str, killed: dict, count: int) -> None:
    """End the newest killed wake with a ``failed`` record marked ``gave_up`` (module
    docstring): the fact a later start reads its hold from (``_still_held``). Blocking."""
    state.record(bot_id, "wake", wake=killed.get("wake"), trigger=dict(killed.get("trigger") or {}),
                 ran_at=state.where, outcome="failed", gave_up=True,
                 reason=f"the wake was stopped {count} times in a row before it ended: not resumed again")


def _still_held(state: Any, bot_id: str, hosted: bool) -> Optional[float]:
    """Seconds left of the hold an earlier start began (its newest wake record is a give-up,
    ``_give_up``, younger than the hold's interval, and the person did not resume the Bot
    after it), or None. The hold is a fact of the ledger, so a restart during it keeps it.
    Blocking."""
    wakes = state.summary.get("last_wakes") or []
    newest = wakes[0] if wakes else None
    if not isinstance(newest, dict) or not newest.get("gave_up"):
        return None
    try:
        at = datetime.fromisoformat(str(newest.get("at")))
    except ValueError:
        return None
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    if hosted:
        from core.bots import hosted as hosted_bots
        resumed = (hosted_bots.get_package(bot_id) or {}).get("resumed_at")   # the Host's word
    else:
        from core.bots import store
        resumed = store.resumed_at(bot_id)
    if resumed and str(resumed) > str(newest.get("at") or ""):
        return None        # the person resumed it since
    left = _hold_every(bot_id, hosted) - (datetime.now(timezone.utc) - at).total_seconds()
    return left if left > 0 else None


def _hold_every(bot_id: str, hosted: bool) -> float:
    """The interval a hold of *bot_id* lasts: the longest check interval of its inputs (at
    least ``inputs.CHECK_EVERY_S``). Blocking (its definition)."""
    from core.bots import inputs
    every = float(inputs.CHECK_EVERY_S)
    try:
        defn = _definition(bot_id, hosted)
    except Exception as exc:  # noqa: BLE001 — the default interval then
        logger.warning("bots: %s could not be read for its hold (%s)", bot_id, type(exc).__name__)
        return every
    for kind in defn.inputs:
        adapter = inputs.adapter_for(kind)
        if adapter is not None:
            every = max(every, inputs.check_every(adapter))
    return every


async def resume_interrupted(hosted: bool = False) -> list[str]:
    """Wake each Bot whose last wake a stop killed (module docstring, R2) with
    ``{"kind": "resume", "of": <its trigger>}``; one killed ``RESUME_LIMIT`` times in a row
    gets a failed record instead. Returns the ids woken. Never raises but for a
    cancellation."""
    from core import executors
    out: list[str] = []
    try:
        ids = await executors.run_in("io", _bot_ids, hosted)
    except Exception:  # noqa: BLE001 — the first check finds their work outstanding anyway
        logger.warning("bots: the Bots could not be listed to resume", exc_info=True)
        return out
    for bot_id in ids:
        try:
            state, _view_ = await executors.run_in("io", _view, bot_id, hosted)
        except Exception:  # noqa: BLE001 — one Bot never stops the others
            logger.warning("bots: %s could not be read to resume", bot_id, exc_info=True)
            continue
        try:
            left = await executors.run_in("io", _still_held, state, bot_id, hosted)
        except Exception:  # noqa: BLE001 — one Bot never stops the others; no hold is read
            logger.warning("bots: the hold of %s could not be read", bot_id, exc_info=True)
            left = None
        if left is not None:
            # an earlier start gave up on it and its hold still runs: it holds here too
            _given_up.add(bot_id)
            _hold_for[bot_id] = left
            continue
        killed = state.summary.get("interrupted")
        if not killed or not _can_wake(state) or _busy(bot_id):
            continue        # a wake running now is no killed one
        count = ledger_killed(state.records)
        if count >= RESUME_LIMIT:
            _given_up.add(bot_id)
            try:
                await executors.run_in("bots", _give_up, state, bot_id, killed, count)
            except Exception:  # noqa: BLE001 — it is not resumed either way
                logger.warning("bots: the killed wakes of %s could not be recorded", bot_id, exc_info=True)
            continue
        request_wake(bot_id, {"kind": "resume", "of": dict(killed.get("trigger") or {})}, hosted=hosted)
        out.append(bot_id)
    return out


def ledger_killed(records: list[dict]) -> int:
    from core.bots import ledger
    return ledger.killed_in_a_row(records)


async def reconcile_at_start(hosted: bool = False, clock: Callable[[], datetime] = datetime.now,
                             made_up_until: Optional[datetime] = None) -> None:
    """The start sequence (module docstring, Online first): connect, resume, check, then
    the timers missed before *made_up_until* (the loop's start; none when None, or on a
    Hive). Never raises but for a cancellation."""
    from core import executors
    try:
        await connect_inputs(hosted)
        _given_up.clear()
        _hold_for.clear()
        await resume_interrupted(hosted)
        # a Bot given up on is held for one interval (or what is left of an earlier
        # start's hold): its work never wakes it right at a start (module docstring)
        now = asyncio.get_running_loop().time()
        for bot_id in sorted(_given_up):
            await executors.run_in("io", _hold, bot_id, hosted, now, _hold_for.get(bot_id))
        # from here on a timer may fire: a Bot given up on is held (run_timer_loop)
        _state["holds"] = True
        await check(hosted, force=True, now=now, skip=set(_given_up), clock=clock)
        if made_up_until is not None and not hosted:
            try:
                # the morning timer missed while the backend was not running, made up once today
                for bot_id, t in await executors.run_in("io", missed_timers, made_up_until):
                    request_wake(bot_id, {"kind": "timer", "value": t, "made_up": True})
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 — the loop runs on without them
                logger.warning("bots: missed timers not made up", exc_info=True)
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 — the regular checks go on
        logger.warning("bots: the start sequence failed", exc_info=True)
    finally:
        # a loop stopped meanwhile stays stopped: no hint may start checks after it; a start
        # that failed early never keeps the timers back
        if _state["running"]:
            _state["ready"] = _state["holds"] = True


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
    """The runtime's loop (module docstring): the start sequence in a task of its own, then
    every ``TIMER_TICK_S`` the timers due (once the start applied its holds: a Bot given up
    on is held before any timer can wake it; the time of the last tick stays meanwhile, so
    no timer is skipped), the checks and reconnects (once the start sequence ended), and
    (on the person's machine) the sync of the Bots whose home is elsewhere, from the first
    tick. *hosted*: this is a Hive, and the Bots it keeps are those it keeps for its Host.
    Never raises."""
    from core import executors
    from core.bots import hosted as hosted_bots
    from core.bots import hosting
    _state["running"], _state["ready"], _state["holds"] = True, False, False
    fired: set[tuple[str, str, str]] = set()
    last = clock()
    synced_at = 0.0
    sync_task: Optional[asyncio.Task] = None
    check_task: Optional[asyncio.Task] = None
    due = hosted_bots.due_timers if hosted else due_timers
    # the start sequence makes up the timers that passed before *last*; the ticks fire the
    # ones after it (due_timers), so none fires twice
    start = _keep(asyncio.get_running_loop().create_task(
        reconcile_at_start(hosted, clock, made_up_until=last), name="bots-start"))
    try:
        while True:
            try:
                if _state["holds"]:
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
                if start.done() and (check_task is None or check_task.done()):
                    # the checks in a task of their own: a slow input never holds a timer back
                    check_task = _keep(asyncio.get_running_loop().create_task(
                        _tick(mono, hosted, clock), name="bots-check"))
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 — tried again next tick
                logger.warning("bots: timer tick failed", exc_info=True)
            if not _state["holds"] and not start.done():
                # the start is still applying its holds: the next tick as soon as it did
                await asyncio.wait({start}, timeout=max(float(TIMER_TICK_S), 0.05))
                continue
            await asyncio.sleep(TIMER_TICK_S)
    finally:
        _state["running"] = _state["ready"] = _state["holds"] = False
        start.cancel()
        from core.bots import review_live
        review_live.cancel_all()


async def _tick(now: float, hosted: bool, clock: Callable[[], datetime]) -> None:
    from core.bots import model_gate
    await _reconnect(now, hosted)
    try:
        back = await model_gate.came_back(now)
    except Exception:  # noqa: BLE001 — asked again at a later tick
        logger.warning("bots: whether the model answers could not be asked", exc_info=True)
        back = False
    await check(hosted, now=now, force=back, clock=clock)
    if not hosted:
        await refresh_reviews(now)


def _definitions() -> list[Any]:
    """Every Bot definition of the workspace. Blocking."""
    from core.bots.definition import load_bot
    ws = _workspace()
    return [load_bot(ws, bot_id) for bot_id in _bot_ids(False)]


async def refresh_reviews(now: float) -> list[str]:
    """Start the background round of each review Bot due (module docstring, Review
    state; ``core.bots.review_live``): the Bots started. Each round runs in a task of its
    own, so a slow source never holds the next check back. Never raises but for a
    cancellation."""
    from core import executors
    from core.bots import review_live
    try:
        defs = await executors.run_in("io", _definitions)
        due = review_live.due_bots(defs, now)
        for bot_id in due:
            review_live.start(bot_id)
        return due
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 — tried again at the next tick
        logger.warning("bots: the review states could not be refreshed", exc_info=True)
        return []
