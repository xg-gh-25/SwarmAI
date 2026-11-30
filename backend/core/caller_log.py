"""Which caller kinds reached which routes: counts for the enforcement step to read.

``middleware/caller_identity.py`` calls :meth:`CallerLog.count` once per request (on the
event loop: one dict increment, no I/O). The counts are written every
``FLUSH_INTERVAL_S`` and at shutdown, off the event loop, to ``<data dir>/state/
caller_counts.json``, merged with what the file already held, so they accumulate across
daemon restarts. They hold route templates, methods, caller kinds and counts: never a key,
a session id or a path parameter.

File shape (version 1)::

    {"version": 1, "since": "<first count, ISO>", "updated": "<last write, ISO>",
     "routes": {"POST /api/x/{id}": {"person": 3, "none": 1, "bad_key": 1}}}

``bad_key`` counts requests that carried a key this daemon did not issue (also counted
under ``none``). ``scripts/caller_report.py`` prints the file.

Public: ``CallerLog``, ``caller_log``, ``counts_path``, ``read_counts``, ``UNSAFE_METHODS``.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

FLUSH_INTERVAL_S = 60.0
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
#: A request no route matched (a 404, a static mount): one bucket, so the file stays bounded.
UNMATCHED = "<unmatched>"
BAD_KEY = "bad_key"
_VERSION = 1
#: Methods counted under their own name; any other token a client sends is ``OTHER``, so a
#: flood of made-up methods cannot grow the counts.
KNOWN_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "WS"})
# One merge of the file at a time: a periodic flush cancelled at shutdown keeps running on
# its pool thread, and the final flush must not read the file before that write lands.
_WRITE_LOCK = threading.Lock()


def counts_path() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / "state" / "caller_counts.json"


def read_counts(path: Optional[Path] = None) -> dict:
    """The counts file, or an empty version-1 document when it is missing or unreadable."""
    path = path or counts_path()
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {"version": _VERSION, "since": None, "updated": None, "routes": {}}
    if not isinstance(data, dict) or not isinstance(data.get("routes"), dict):
        return {"version": _VERSION, "since": None, "updated": None, "routes": {}}
    return data


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class CallerLog:
    """In-memory counts: ``"<METHOD> <route>"`` -> {kind: n}. ``count`` runs on the event
    loop only; ``take`` hands the pending counts to a writer and starts afresh."""

    def __init__(self) -> None:
        self._pending: dict[str, dict[str, int]] = {}
        self._since: Optional[str] = None

    def count(self, method: str, route: str, kind: str, bad_key: bool = False) -> None:
        method = method if method in KNOWN_METHODS else "OTHER"
        bucket = self._pending.setdefault(f"{method} {route}", {})
        bucket[kind] = bucket.get(kind, 0) + 1
        if bad_key:
            bucket[BAD_KEY] = bucket.get(BAD_KEY, 0) + 1
        if self._since is None:
            self._since = _now()

    def snapshot(self) -> dict[str, dict[str, int]]:
        """A copy of the counts not yet written (for tests and the in-process report)."""
        return {k: dict(v) for k, v in self._pending.items()}

    def take(self) -> tuple[dict[str, dict[str, int]], Optional[str]]:
        pending, since = self._pending, self._since
        self._pending, self._since = {}, None
        return pending, since

    def give_back(self, pending: dict[str, dict[str, int]], since: Optional[str]) -> None:
        """A write failed: put its counts back so the next flush writes them."""
        for route, kinds in pending.items():
            bucket = self._pending.setdefault(route, {})
            for kind, n in kinds.items():
                bucket[kind] = bucket.get(kind, 0) + n
        if since and (self._since is None or since < self._since):
            self._since = since

    @staticmethod
    def write(pending: dict[str, dict[str, int]], since: Optional[str],
              path: Optional[Path] = None) -> None:
        """Merge *pending* into the file (blocking: run it off the event loop)."""
        with _WRITE_LOCK:
            CallerLog._write_locked(pending, since, path or counts_path())

    @staticmethod
    def _write_locked(pending: dict[str, dict[str, int]], since: Optional[str], path: Path) -> None:
        data = read_counts(path)
        routes = data["routes"]
        for route, kinds in pending.items():
            bucket = routes.setdefault(route, {})
            for kind, n in kinds.items():
                bucket[kind] = int(bucket.get(kind, 0)) + n
        data["version"] = _VERSION
        data["since"] = data.get("since") or since or _now()
        data["updated"] = _now()
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".caller_counts.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=1, sort_keys=True)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    async def flush(self, path: Optional[Path] = None) -> bool:
        """Write the pending counts on the ``io`` pool; on failure keep them. True when
        something was written."""
        pending, since = self.take()
        if not pending:
            return False
        from core import executors
        try:
            await executors.run_in("io", self.write, pending, since, path)
        except Exception as exc:  # noqa: BLE001 — counting must never hurt a request
            logger.warning("caller_log: could not write the caller counts (%s); kept in memory",
                           type(exc).__name__)
            self.give_back(pending, since)
            return False
        return True


#: The daemon's one log.
caller_log = CallerLog()


async def run_flush_loop(interval_s: float = FLUSH_INTERVAL_S) -> None:
    """Flush every *interval_s* until cancelled (lifespan task); a final flush runs at
    shutdown from the lifespan teardown."""
    import asyncio
    while True:
        await asyncio.sleep(interval_s)
        await caller_log.flush()
