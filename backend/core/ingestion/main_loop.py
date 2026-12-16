"""Run a coroutine of the daemon's own services from a CDF thread, on the daemon's loop.

The CDF writer runs on two threads: ``cdf-ingestion``, which runs an event loop of its
own, and ``cdf-run-lane``, which runs none (``worker.WorkerHandle``). A service such as
``todo_manager.create`` is a coroutine whose database connections are pooled per
(database file, event loop) (``database.sqlite._POOL_REGISTRY``): started with
``asyncio.run`` on a CDF thread, every call would open a pool of its own and leave it
behind. So it runs on the daemon's main loop (``asyncio.run_coroutine_threadsafe``),
which ``WorkerHandle.start`` records here (``set_loop``), and the CDF thread waits for it.
The lifecycle manager records the same loop when the daemon starts, so it is known also
while another backend holds the CDF owner lock; the in-process Brain setup resume job
(``jobs.handlers.brain_setup_resume``) reads it through ``usable_loop``.

A timeout guards only a genuine hang: the future is cancelled and the caller treats it as
an infrastructure failure (it is retried). No loop recorded, a closed loop, or a call
from the loop's own thread (it would wait on itself) is ``Unavailable``.

Public: ``Unavailable``, ``set_loop``, ``usable_loop``, ``run``.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import threading
from typing import Any, Coroutine

_lock = threading.Lock()
_loop: asyncio.AbstractEventLoop | None = None


class Unavailable(RuntimeError):
    """There is no daemon loop to run the coroutine on."""


def set_loop(loop: asyncio.AbstractEventLoop | None) -> None:
    """Record the daemon's main loop (None forgets it)."""
    global _loop
    with _lock:
        _loop = loop


def usable_loop() -> asyncio.AbstractEventLoop | None:
    """The daemon's main loop when this thread may wait on it: None when none is recorded,
    it is closed or not running, or this thread runs it (waiting would deadlock)."""
    with _lock:
        loop = _loop
    try:
        running = asyncio.get_running_loop()
    except RuntimeError:
        running = None
    if loop is None or loop.is_closed() or not loop.is_running() or running is loop:
        return None
    return loop


def run(coro: Coroutine[Any, Any, Any], *, timeout: float) -> Any:
    """The result of *coro*, run on the daemon's main loop; raises what it raised,
    ``Unavailable`` when there is no usable loop, ``TimeoutError`` after *timeout*."""
    loop = usable_loop()
    if loop is None:
        coro.close()
        raise Unavailable("the daemon's main loop is not available to this thread")
    future = asyncio.run_coroutine_threadsafe(coro, loop)
    try:
        return future.result(timeout)
    except concurrent.futures.TimeoutError:
        future.cancel()
        raise TimeoutError(f"no answer from the daemon's main loop in {timeout:.0f} s") from None


__all__ = ["Unavailable", "set_loop", "usable_loop", "run"]
