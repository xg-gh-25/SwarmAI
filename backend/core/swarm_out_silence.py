"""How long a dispatched run's Hive has not answered, or a running run has had no new
event, as this Host recorded it.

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
  fixed text (core/swarm_out_wake ``SILENT_WAKE_TEXT``), then by the re-wake and hand-over
  rules every run that needs its owner follows.

For silence nothing here reads anything a Hive wrote: the state and its reason are this
Host's words.

**Quiet: a run that runs with no new event.** A Hive that answers can still hold a run that
makes no progress (a stuck turn). The Hive reports when the run's session last published an
event that shows its work moving (``last_event_at`` on the row, epoch seconds: the Hive's
streaming-state entry, or an elastic round's heartbeat.json; core/session_events stamps it
as each event goes out, never a model). The same read clock as silence decides when that
report counts:

- **quiet counted** (``quiet_counted``): a run not settled that reads as ``running`` (any
  reason, ``background`` too) and carries a valid ``last_event_at``. An older Hive reports
  no time, and a Hive's backend that published nothing since it started reports none: the
  time is unknown then and the run is never counted (unknown is not "no event").
- the Host keeps ``quiet_since.json`` (dispatch id -> ``{since, last, from, value}``) by
  ``stamp`` with exactly the rules above, plus one: ``value`` is the reported time, and a
  refresh that reads another one starts ``since`` (and ``from``) again at its own time. So
  ``since`` is when this Host first read the time the Hive reports now, and how long the
  run has had no new event is measured on this Host's clock only: the Hive's clock says
  whether something happened, never how long ago (a Hive clock behind or ahead of this
  one changes nothing; a change this Host reads one refresh, or one elastic heartbeat,
  late only makes the count shorter). A refresh that does not know the time
  (the Hive did not answer, or an elastic round's heartbeat could not be read) says nothing
  of the last event, so it leaves the entry as it was, and a run that still reads as running
  keeps the time last read. ``stamp`` puts ``quiet_since``, ``quiet_read_from``
  and ``quiet_read_last`` on the row.
- **quiet** (``is_quiet``): counted, the reported time unchanged for at least
  ``QUIET_AFTER_S`` since ``since``, read so for at least ``CONFIRM_S`` since ``from``, by
  a refresh no older than ``READ_GAP_S``. Such a run needs its owner
  (``actionable``), adds ``quiet`` (the last event's time) to its follow fingerprint, so one
  stall wakes once and a later stall is a change of its own, and is woken with its own
  fixed text (core/swarm_out_wake ``QUIET_WAKE_TEXT``), then by the re-wake and hand-over
  rules. A wake only asks the agent to look: nothing here stops, interrupts or cuts a run.
- **Why ``QUIET_AFTER_S`` is 75 minutes.** A foreground tool call publishes its start and
  its result and nothing in between, so the start is the last event while it runs. A
  foreground Bash call is capped at ten minutes by the CLI, and a foreground sub-agent's
  own frames are events. So healthy work rarely stays quiet that long: a run that does is
  likely stuck, whatever the Hive's own recovery does about it later, and the wake only
  asks its agent to look. A turn that ended with background work
  counts too: a background sub-agent's progress publishes events, a background command
  does not, and a turn waiting on one for this long is worth one look.

The reported time is the only Hive-written value read here, kept only as a finite positive
number (``event_time``) and compared only for change; the minutes in a wake are this
Host's own count.

Public: ``SILENT_AFTER_S``, ``QUIET_AFTER_S``, ``READ_GAP_S``, ``CONFIRM_S``, ``counted``,
``stamp``, ``since``, ``silent_for``, ``is_silent``, ``minutes``, ``event_time``,
``quiet_counted``, ``quiet_since``, ``quiet_for``, ``quiet_pending``, ``is_quiet``,
``quiet_minutes``.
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
#: how long a running run's reported last event may be old before it needs its owner:
#: above the Hive's own bound on one foreground tool call (module doc)
QUIET_AFTER_S = 75 * 60

_LOCK = threading.Lock()


def counted(row: Any) -> bool:
    """The run is open and reads as unknown for a reason that is silence."""
    if not isinstance(row, dict) or row.get("state") != "unknown":
        return False
    if row.get("state_reason") in NOT_COUNTED:
        return False
    settle = row.get("settle") if isinstance(row.get("settle"), dict) else {}
    return not settle.get("settled")


def _path(name: str = "unknown_since.json"):
    from core import swarm_out
    return swarm_out._state_dir() / name


def _time(v: Any) -> Optional[float]:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
        return None
    return float(v)


_KEYS = ("since", "last", "from")


def event_time(v: Any) -> Optional[float]:
    """A Hive's reported ``last_event_at`` as a time, or None (unknown) when it is not a
    finite positive number (Hive-written data; an older Hive sends none)."""
    return _time(v)


def _load(name: str = "unknown_since.json") -> dict[str, dict[str, float]]:
    """dispatch id -> ``{since, last, from[, value]}``; an entry with a field that is not
    a time is left out (it starts again from the next read)."""
    try:
        d = json.loads(_path(name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(d, dict):
        return {}
    out: dict[str, dict[str, float]] = {}
    for k, v in d.items():
        if not isinstance(k, str) or not isinstance(v, dict):
            continue
        times = {f: _time(v.get(f)) for f in _KEYS}
        if "value" in v:
            times["value"] = _time(v.get("value"))
        if all(t is not None for t in times.values()):
            out[k] = times  # type: ignore[assignment]
    return out


def _save(d: dict[str, dict[str, float]], name: str = "unknown_since.json") -> None:
    p = _path(name)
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
    the file to exactly those runs; then the same for the quiet clock (``quiet_counted``
    rows, ``quiet_since.json``, the ``quiet_`` fields). Blocking (two small files). A
    write that fails is logged: the rows still carry the times for this refresh, and the
    next refresh writes again."""
    now = time.time() if now is None else float(now)
    _stamp(rows, now, counted, "unknown_since.json", ("unknown_since", "unknown_read_from",
                                                       "unknown_read_last"), "first unknown")
    _stamp(rows, now, quiet_counted, "quiet_since.json", ("quiet_since", "quiet_read_from",
                                                          "quiet_read_last"), "first quiet",
           value_of=lambda r: event_time(r.get("last_event_at")), unread=_event_unread)


def _event_unread(row: Any) -> bool:
    """The run is open and this refresh does not know when its session's last event was: its
    Hive did not answer, or it reads as running with no time (an elastic round's heartbeat
    that could not be read; a Hive that published nothing since it started)."""
    if not isinstance(row, dict) or row.get("state") not in ("unknown", "running"):
        return False
    settle = row.get("settle") if isinstance(row.get("settle"), dict) else {}
    return not settle.get("settled") and (row["state"] == "unknown" or event_time(row.get("last_event_at")) is None)


def _stamp(rows: list, now: float, is_counted: Any, name: str, fields: tuple[str, str, str],
           what: str, value_of: Any = None, unread: Any = None) -> None:
    """One read clock (``stamp``): the counted rows of one refresh, kept in *name*, their
    times put on the row as *fields* (since, read from, read last). With *value_of*, the
    entry also keeps that value of the row, and a row read with another value starts
    again at *now*. A row that is *unread* (this refresh says nothing about the value) leaves
    its entry as it is; when it still reads as running, the value and the times last read
    are put on it: nothing newer is known. ``last`` does not move, so READ_GAP_S after the
    last real read it is evidence no more."""
    with _LOCK:
        before = _load(name)
        after: dict[str, dict[str, float]] = {}
        for r in rows:
            did = str(r.get("dispatch_id") or "") if isinstance(r, dict) else ""
            if not did or not is_counted(r):
                if did in before and unread is not None and unread(r):
                    after[did] = e = before[did]
                    if r["state"] == "running":
                        r["last_event_at"] = e["value"]
                        r[fields[0]], r[fields[1]], r[fields[2]] = e["since"], e["from"], e["last"]
                continue
            e = before.get(did)
            value = value_of(r) if value_of is not None else None
            if e is None or any(e[f] > now for f in _KEYS) or \
                    (value_of is not None and e.get("value") != value):
                e = {"since": now, "last": now, "from": now}
            elif now - e["last"] > READ_GAP_S:
                e = {**e, "from": now}
            e = {**e, "last": now}
            if value_of is not None:
                e["value"] = value  # type: ignore[assignment]
            after[did] = e
            r[fields[0]], r[fields[1]], r[fields[2]] = e["since"], e["from"], e["last"]
        if after != before:
            try:
                _save(after, name)
            except OSError as exc:
                logger.warning("swarm_out_silence: could not keep the %s times (%s)", what,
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


# ── quiet: running with no new event (module doc) ──────────────────────────────

def quiet_counted(row: Any) -> bool:
    """The run is open, reads as running, and its Hive reported when its session last
    published an event (a valid ``last_event_at``)."""
    if not isinstance(row, dict) or row.get("state") != "running":
        return False
    if event_time(row.get("last_event_at")) is None:
        return False
    settle = row.get("settle") if isinstance(row.get("settle"), dict) else {}
    return not settle.get("settled")


def quiet_since(row: Any) -> Optional[float]:
    """When this Host first read the run as quiet counted (``stamp``), or None."""
    return _time(row.get("quiet_since")) if quiet_counted(row) else None


def quiet_for(row: Any, now: Optional[float] = None) -> Optional[float]:
    """Seconds since this Host first read the time the Hive reports now (``quiet_since``,
    this Host's clock only), or None when the run is not quiet counted or not stamped."""
    t = quiet_since(row)
    if t is None:
        return None
    now = time.time() if now is None else now
    return max(0.0, now - t)


def quiet_pending(row: Any, now: Optional[float] = None) -> bool:
    """Counted, with the reported time unchanged for at least QUIET_AFTER_S, whatever this
    Host's reads say since (the wake keeps such a run's re-wake count through a gap)."""
    q = quiet_for(row, now)
    return q is not None and q >= QUIET_AFTER_S


def is_quiet(row: Any, now: Optional[float] = None) -> bool:
    """Running with the reported last event unchanged for at least QUIET_AFTER_S (this
    Host's clock), read so for at least
    CONFIRM_S since this Host's last gap in reading the runs, by a read no older than
    READ_GAP_S (``is_silent``'s rules): the run needs its owner."""
    now = time.time() if now is None else now
    if not quiet_pending(row, now):
        return False
    last = _time(row.get("quiet_read_last"))
    if last is not None and now - last > READ_GAP_S:
        return False
    read_from = _time(row.get("quiet_read_from")) or quiet_since(row) or now
    return now - read_from >= CONFIRM_S


def quiet_minutes(row: Any, now: Optional[float] = None) -> int:
    """Whole minutes the run's reported last event has not changed, by this Host's clock
    (0 when it is not counted)."""
    q = quiet_for(row, now)
    return int(q // 60) if q is not None else 0
