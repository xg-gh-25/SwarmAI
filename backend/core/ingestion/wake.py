"""Best-effort wake signaling for the CDF owner worker.

- ``install_owner_event`` binds the owner worker's event in this process.
- ``wake`` signals locally, or POSTs to the registered loopback backend with this
  process's caller credential (``core/caller_identity.py``: an agent session's or a job's
  ``SWARM_CALLER_KEY``). The route needs only that credential: the daemon refuses a write
  without one (``middleware/caller_identity.py``), and a wake changes nothing but when the
  worker looks at its queue.
"""
from __future__ import annotations

import asyncio
import json
import logging
import urllib.request

from config import get_app_data_dir
from core.caller_identity import client_headers

from .api import Lane

_owner_event: asyncio.Event | None = None
_owner_loop: asyncio.AbstractEventLoop | None = None


def install_owner_event(event: asyncio.Event, loop: asyncio.AbstractEventLoop) -> None:
    """Bind the owner event (the worker's) and its loop."""
    global _owner_event, _owner_loop
    _owner_event, _owner_loop = event, loop


def uninstall_owner_event() -> None:
    """Forget the local owner event."""
    global _owner_event, _owner_loop
    _owner_event = None
    _owner_loop = None


def signal_local() -> bool:
    """Set the owner event thread-safely when this process owns it."""
    event, loop = _owner_event, _owner_loop
    if event is None or loop is None or loop.is_closed():
        return False
    loop.call_soon_threadsafe(event.set)
    return True


def wake(lane: Lane | None = None) -> None:
    """Wake the owner, swallowing all local and cross-process errors. A process with no
    caller credential does not call (the daemon would refuse it): the worker's 60 s poll
    picks the row up anyway."""
    del lane
    try:
        if signal_local():
            return
        headers = client_headers()
        if not headers:
            return
        root = get_app_data_dir()
        info = json.loads((root / "backend.json").read_text(encoding="utf-8"))
        port = int(info["port"])
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/ingestion/wake",
            data=b"",
            method="POST",
            headers=headers,
        )
        with urllib.request.urlopen(request, timeout=0.25):  # noqa: S310 -- fixed loopback URL
            pass
    except Exception as exc:  # best-effort nudge: the 60 s poll picks the row up anyway
        logging.getLogger(__name__).debug("CDF wake POST failed: %s", exc)
        return
