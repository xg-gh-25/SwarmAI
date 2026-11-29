"""When a Bot wakes (design §4): on its input's own events, and on its local-time timer.

- ``input_event(kind)``: the code that stores an input's new items calls this right
  after storing them (the Inbox runner, ``core.inbox.runner.ingest``). Every Bot whose
  definition has a trigger ``{input: <kind>}`` is woken. It returns at once: the Bots
  are listed and woken in a task of their own, off the caller's path.
- ``run_timer_loop()``: a daemon task (started in ``main``'s lifespan only where
  ``should_run``: the backend that owns backend.json on the person's own machine, the one
  that runs the Inbox; never a Hive, never a second backend, which must not act as the
  person) that wakes a Bot at each of its ``{timer: "HH:MM"}``
  times, in local time, once per day and time. It is not the hourly job scheduler. Each
  tick fires every time since the tick before it on the same day, so a late tick never
  skips one; a time that passed before the loop started (the machine asleep, the app
  closed) is not made up for.

One wake per Bot at a time (``request_wake``): a trigger that arrives while the Bot is
awake marks it to wake once more when that wake ends, so an event is never lost and
never runs twice in parallel.

Public: ``should_run``, ``input_event``, ``request_wake``, ``run_timer_loop``,
``TIMER_TICK_S``, ``RUN_MODES``.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime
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


def should_run(backend_mode: str, owns_backend_json: bool) -> bool:
    """Whether this backend wakes Bots on timers and delivers their messages: the one that
    owns backend.json on the person's own machine (module docstring)."""
    return backend_mode in RUN_MODES and bool(owns_backend_json)


def _workspace() -> Path:
    from config import get_swarmws
    return Path(get_swarmws())


def _keep(task: asyncio.Task) -> asyncio.Task:
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return task


async def _wake_loop(bot_id: str, trigger: dict) -> None:
    from core.bots import runner
    while True:
        await runner.wake(bot_id, trigger)
        nxt = _again.pop(bot_id, None)
        if nxt is None:
            return
        trigger = nxt


def request_wake(bot_id: str, trigger: dict) -> Optional[asyncio.Task]:
    """Wake *bot_id* now, or once more after the wake in progress. Needs a running
    event loop."""
    task = _running.get(bot_id)
    if task is not None and not task.done():
        _again[bot_id] = dict(trigger)
        return None
    task = asyncio.get_running_loop().create_task(_wake_loop(bot_id, dict(trigger)),
                                                  name=f"bot-wake:{bot_id}")
    _running[bot_id] = task
    task.add_done_callback(lambda t, b=bot_id: _running.pop(b, None) if _running.get(b) is t else None)
    return _keep(task)


def _bots_on(predicate: Callable) -> list[str]:
    from core.bots.definition import list_bots, load_bot
    ws = _workspace()
    return [b for b in list_bots(ws) if predicate(load_bot(ws, b))]


async def _wake_input(kind: str) -> list[str]:
    from core import executors
    ids = await executors.run_in("bots", _bots_on, lambda d: d.wakes_on_input(kind))
    for bot_id in ids:
        request_wake(bot_id, {"kind": "input", "value": kind})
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


async def run_timer_loop(clock: Callable[[], datetime] = datetime.now) -> None:
    """Wake each Bot at its timer times, local time (module docstring). Never raises."""
    from core import executors
    fired: set[tuple[str, str, str]] = set()
    last = clock()
    while True:
        try:
            now = clock()
            # the definition reads run on 'io', never behind a wake on the 'bots' pool
            for bot_id, t in await executors.run_in("io", due_timers, last, now, fired):
                fired.add((bot_id, now.date().isoformat(), t))
                request_wake(bot_id, {"kind": "timer", "value": t})
            today = now.date().isoformat()
            fired = {f for f in fired if f[1] == today}
            last = now
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 — tried again next tick
            logger.warning("bots: timer tick failed", exc_info=True)
        await asyncio.sleep(TIMER_TICK_S)
