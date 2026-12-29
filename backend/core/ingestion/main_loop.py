"""The daemon's main event loop, recorded for code that runs on another thread.

``worker.WorkerHandle.start`` records the loop it is started from (``set_loop``), and the
lifecycle manager records the same loop when the daemon starts, so it is known also
while another backend holds the CDF owner lock; the in-process Brain setup resume job
(``jobs.handlers.brain_setup_resume``) reads it through ``usable_loop``.

Public: ``set_loop``, ``usable_loop``.
"""
from __future__ import annotations

import asyncio
import threading

_lock = threading.Lock()
_loop: asyncio.AbstractEventLoop | None = None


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


