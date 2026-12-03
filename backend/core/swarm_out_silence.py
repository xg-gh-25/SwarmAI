"""How long a dispatched run's Hive has not answered, as this Host recorded it.

A run reads as ``unknown`` when its Hive (or its elastic round's S3 prefix) did not answer
the refresh's probe (core/swarm_out ``run_state``, carriers' ``state``). One slow probe is
not news, but a Hive that stays silent leaves the run with nobody looking: the agent that
dispatched it ended its turn (s_swarm-out step 5), and an unknown run needs no one by the
other rules (core/swarm_out_record ``actionable``). This module gives that silence a
length the OS can decide on, never a model:

- **counted**: a run not settled whose state is ``unknown`` for a reason other than
  ``hive_updating`` (its Hive is updating and comes back by itself) or ``no_session_id``
  (the Hive has not named the session yet; the daemon asks it).
- **since**: the time this Host first read the run as counted unknown, kept in
  ``unknown_since.json`` (dispatch id -> ``{since, last, from}``, epoch seconds of this
  machine's clock) by ``stamp``, which every refresh of the runs calls (core/swarm_out
  ``_compute_runs``) and which puts it on the row as ``unknown_since``. A daemon restart
  keeps it (the file stays); the first refresh that reads the run as anything else, a
  settled run or one no longer listed drops it, so only continuous silence counts.
- **read from**: ``last`` is the refresh that last read the run so. When this Host did not
  read the runs for more than ``READ_GAP_S`` (the machine slept, the daemon was down), the
  first refresh after that starts ``from`` again (``unknown_read_from`` on the row), and
  ``since`` stays: what the Host did not see is not taken as an answer, but the first read
  after waking (often one slow probe while the network comes up) is not taken as
  silence either until the run has read so for ``CONFIRM_S`` more.
- **silent**: counted for at least ``SILENT_AFTER_S``, read so for at least ``CONFIRM_S``
  since ``from``, and by a refresh no older than ``READ_GAP_S`` (``unknown_read_last`` on the
  row: a snapshot kept from before the machine slept says nothing about now, whoever
  reads it before the next refresh). Such a run needs its owner
  (``actionable``), adds ``silent`` to its follow fingerprint the moment it crosses the
  threshold (core/swarm_out_follow, so one silence wakes once), and is woken with its own
  fixed text (core/swarm_out_wake ``SILENT_WAKE_TEXT``), then by the re-wake and Needs You
  rules every run that needs its owner follows.

Nothing here reads anything a Hive wrote: the state and its reason are this Host's words.

Public: ``SILENT_AFTER_S``, ``READ_GAP_S``, ``CONFIRM_S``, ``counted``, ``stamp``, ``since``, ``silent_for``,
``is_silent``, ``minutes``.
"""
from __future__ import annotations

import json
import logging
import math
import os
import secrets
import threading
import time
from typing import Any, Optional

logger = logging.getLogger(__name__)

#: how long a run stays counted unknown before it needs its owner: the time the s_swarm-out
#: skill gave the agent following a run before it ran ``diagnose``; fifteen refreshes
#: (core/swarm_out REFRESH_EVERY_S), far past one slow probe
SILENT_AFTER_S = 15 * 60
#: a pause in this Host's own reads longer than this (refreshes come about once a minute,
#: core/swarm_out REFRESH_EVERY_S, each bounded by its probes' timeouts) is a gap: the
#: machine slept or the daemon was down
READ_GAP_S = 5 * 60
#: after a gap, how long the run must read as counted unknown again before its kept
#: ``since`` counts: past one slow probe while the network or the Hive comes back
CONFIRM_S = 3 * 60
#: unknown reasons that are not silence: an updating Hive, a session not named yet
NOT_COUNTED = ("hive_updating", "no_session_id")

_LOCK = threading.Lock()


def counted(row: Any) -> bool:
    """The run is open and reads as unknown for a reason that is silence."""
    if not isinstance(row, dict) or row.get("state") != "unknown":
        return False
    if row.get("state_reason") in NOT_COUNTED:
        return False
    settle = row.get("settle") if isinstance(row.get("settle"), dict) else {}
    return not settle.get("settled")


def _path():
    from core import swarm_out
    return swarm_out._state_dir() / "unknown_since.json"


def _time(v: Any) -> Optional[float]:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
        return None
    return float(v)


_KEYS = ("since", "last", "from")


def _load() -> dict[str, dict[str, float]]:
    """dispatch id -> ``{since, last, from}``; an entry with a field that is not a time
    is left out (it starts again from the next read)."""
    try:
        d = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(d, dict):
        return {}
    out: dict[str, dict[str, float]] = {}
    for k, v in d.items():
        if not isinstance(k, str) or not isinstance(v, dict):
            continue
        times = {f: _time(v.get(f)) for f in _KEYS}
        if all(t is not None for t in times.values()):
            out[k] = times  # type: ignore[assignment]
    return out


def _save(d: dict[str, dict[str, float]]) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.parent / f".{p.name}.{secrets.token_hex(6)}.tmp"
    tmp.write_text(json.dumps(d), encoding="utf-8")
    os.replace(tmp, p)


def stamp(rows: list, now: Optional[float] = None) -> None:
    """Put ``unknown_since``, ``unknown_read_from`` and ``unknown_read_last`` (this
    refresh's time, which ``is_silent`` reads) on each counted row of one refresh
    (the times kept from earlier refreshes, or *now* for a run first read so; ``from``
    starts again at *now* after a gap in this Host's reads longer than READ_GAP_S; a kept
    entry with a time after *now*, the clock moved back, starts again at *now*) and keep
    the file to exactly those runs. Blocking (one small file). A write that fails is
    logged: the rows still carry the times for this refresh, and the next refresh writes
    again."""
    now = time.time() if now is None else float(now)
    with _LOCK:
        before = _load()
        after: dict[str, dict[str, float]] = {}
        for r in rows:
            if not counted(r) or not r.get("dispatch_id"):
                continue
            did = str(r["dispatch_id"])
            e = before.get(did)
            if e is None or any(e[f] > now for f in _KEYS):
                e = {"since": now, "last": now, "from": now}
            elif now - e["last"] > READ_GAP_S:
                e = {**e, "from": now}
            e = {**e, "last": now}
            after[did] = e
            r["unknown_since"], r["unknown_read_from"] = e["since"], e["from"]
            r["unknown_read_last"] = e["last"]
        if after != before:
            try:
                _save(after)
            except OSError as exc:
                logger.warning("swarm_out_silence: could not keep the first unknown times (%s)",
                               type(exc).__name__)


def since(row: Any) -> Optional[float]:
    """When this Host first read the run as counted unknown (``stamp``), or None."""
    return _time(row.get("unknown_since")) if counted(row) else None


def silent_for(row: Any, now: Optional[float] = None) -> Optional[float]:
    """Seconds the run has been counted unknown, or None when it is not."""
    t = since(row)
    if t is None:
        return None
    now = time.time() if now is None else now
    return max(0.0, now - t)


def is_silent(row: Any, now: Optional[float] = None) -> bool:
    """Counted unknown for at least SILENT_AFTER_S, and read so for at least CONFIRM_S
    since this Host's last gap in reading the runs, by a read no older than READ_GAP_S
    (a snapshot from before the machine slept is no evidence of silence now): the run
    needs its owner."""
    now = time.time() if now is None else now
    s = silent_for(row, now)
    if s is None or s < SILENT_AFTER_S:
        return False
    last = _time(row.get("unknown_read_last"))
    if last is not None and now - last > READ_GAP_S:
        return False
    read_from = _time(row.get("unknown_read_from")) or since(row) or now
    return now - read_from >= CONFIRM_S


def minutes(row: Any, now: Optional[float] = None) -> int:
    """Whole minutes the run has been counted unknown (0 when it is not)."""
    s = silent_for(row, now)
    return int(s // 60) if s is not None else 0
