"""Whether a Hive is heading for PID exhaustion, from the process table it reports (Host side).

A Hive whose PIDs run out fails every task in ways that look like unrelated tool errors. An
SSH machine's container whose PID 1 did not reap orphans held 12,568 zombies, growing about
1,900 an hour, on a 32,768 PID limit before anyone looked. Each Hive reports its process
table in ``admission-state`` (core/proc_table: processes, zombies, threads, ``pid_max`` and
its cgroup's ``pids.max`` / ``pids.current``); every probe the Host already makes of a Hive
(an EC2 Hive's and an SSH machine's ``admission``: the fleet, placement's offers, the
hive_idle round) hands its reading to ``record``. Nothing here runs on its own.

- **The readings.** The newest is kept as it is (what the rows show); the trend reads a
  series of them at least READ_EVERY_S apart, over the last HISTORY_S. A Hive whose newest
  reading is older than STALE_S is not known now: it is shown with nothing and blocks nothing
  (as an SSH machine's old health look, core/carriers/ssh HEALTH_MAX_AGE_S). A Hive from before
  the report says nothing, and nothing is judged.
- **PIDs in use and the limit** are one of two pairs, whichever is nearer its limit in the
  newest reading (``usage``): the cgroup's ``pids.current`` against its ``pids.max`` (a
  container's ``--pids-limit``, a systemd unit's ``TasksMax``: they count the Hive's own
  cgroup), or the threads its PID namespace holds against the kernel's ``pid_max`` (each
  thread holds a PID, and so does each zombie). The trend follows the same pair.
- **Degraded** (``degraded`` in ``summary``) when either holds:
  ``zombies_growing``: the zombie count rose at each of the last ZOMBIE_RISES steps of the
  series and is at least ZOMBIE_FLOOR (a few zombies come and go on a busy healthy Hive; a
  count that only climbs is a parent that never waits, which only a restart clears);
  ``pids_running_out``: PIDs in use are at least SHARE of the limit and, at the rate measured
  over the last RATE_WINDOW_S (at least MIN_SPAN_S of series), run out in under HOURS_LEFT
  hours; or they are at least FULL_SHARE of the limit, whatever the rate.
  A degraded Hive is blocked with PID_EXHAUSTION (``reason``): placement offers it no new
  task (core/carriers/ec2 ``running_blocked``, core/carriers/ssh ``health_reason``) and opening
  a round there is refused before anything is sent. It stops being degraded as soon as a
  reading no longer says so.
- **What Swarm does about it** (core/hive_idle ``_recycle_degraded``): a degraded Hive that
  holds no open run, no active session, no lessons to pull and no dispatch in flight is
  restarted (an SSH machine: its container restarted in place; an EC2 Hive: stopped and
  started; one behind the Host's build is updated by its follow anyway, which puts a new
  container in place), at most RECYCLES times in RECYCLE_WINDOW_S per Hive (``may_recycle``,
  counted before it starts, so one that hangs counts too; the count is this Host's, in memory,
  and starts again with its daemon). Its readings are dropped when it
  starts (``forget``): they describe a process table that is going away. With the count spent
  it stays degraded and its row says when SwarmAI restarts it again (``recycle_again_at``: the
  oldest counted restart leaves the window); it is Swarm's to fix, never an item for the person.
"""
from __future__ import annotations

import time
from typing import Any, Optional

#: the blocked reason of a degraded Hive (an SSH machine's ``health_reason``, an EC2 Hive's
#: ``running_blocked``; ``swarm_out.hives`` and the fleet show it on its row)
PID_EXHAUSTION = "pid_exhaustion"
#: why it is degraded (``summary`` ``degraded``)
ZOMBIES_GROWING, PIDS_RUNNING_OUT = "zombies_growing", "pids_running_out"

#: the series keeps readings at least this far apart (the fleet polls every 30 s while the
#: panel is open; the hive_idle round reads every running Hive every 5 minutes)
READ_EVERY_S = 60.0
#: ... over this long, and at most this many
HISTORY_S = 2 * 3600.0
MAX_READS = 120
#: a newest reading older than this says nothing about the Hive now
STALE_S = 900.0
#: zombies rising at this many steps in a row ...
ZOMBIE_RISES = 3
#: ... up to at least this many
ZOMBIE_FLOOR = 100
#: PIDs in use at this share of the limit or more ...
SHARE = 0.5
#: ... that run out within this many hours at the measured rate
HOURS_LEFT = 6.0
#: the rate is measured over this window, once the series spans at least MIN_SPAN_S of it
RATE_WINDOW_S = 3600.0
MIN_SPAN_S = 600.0
#: at this share of the limit a Hive is degraded whatever the rate
FULL_SHARE = 0.9
#: a degraded Hive is restarted by Swarm at most this many times in this window
RECYCLES = 2
RECYCLE_WINDOW_S = 24 * 3600.0

#: hive id -> (when, the newest reading)
_LATEST: dict[str, tuple[float, dict[str, Any]]] = {}
#: hive id -> [(when, reading)], at least READ_EVERY_S apart, oldest first
_SERIES: dict[str, list[tuple[float, dict[str, Any]]]] = {}
#: hive id -> when Swarm started restarting it for its PIDs (``count_recycle``)
_RECYCLED: dict[str, list[float]] = {}

#: the largest number a reading may hold (Linux's pid_max is at most 2^22)
_MAX = 1 << 31


def _now() -> float:
    return time.time()


def _whole(v: Any) -> Optional[int]:
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < _MAX else None


def parse(d: Any) -> Optional[dict[str, Optional[int]]]:
    """An ``admission-state`` ``proc_table`` (core/proc_table.read), validated: whole numbers
    only, or None (absent: a Hive from before the report, one without /proc, or a value that
    is not one)."""
    if not isinstance(d, dict):
        return None
    out = {k: _whole(d.get(k)) for k in ("processes", "zombies", "threads", "pid_max", "pids_max",
                                           "pids_current")}
    if out["processes"] is None or out["zombies"] is None or out["threads"] is None:
        return None
    if out["zombies"] > out["processes"]:
        return None
    return out


#: the two pairs of PIDs in use and their limit (``usage``)
CGROUP, NAMESPACE = "cgroup", "namespace"


def _pair(r: dict[str, Any], kind: str) -> tuple[Optional[int], Optional[int]]:
    """(PIDs in use, limit) of *kind* in reading *r*; a part not known is None."""
    if kind == CGROUP:
        lim = r.get("pids_max")
        return r.get("pids_current"), lim if isinstance(lim, int) and lim > 0 else None
    lim = r.get("pid_max")
    return int(r["threads"]), lim if isinstance(lim, int) and lim > 0 else None


def usage(r: dict[str, Any]) -> tuple[int, Optional[int], str]:
    """(PIDs in use, limit, which pair) of a reading (module doc): of the pairs whose two parts
    are known, the one nearest its limit; with none, the threads and no limit."""
    best: Optional[tuple[float, int, int, str]] = None
    for kind in (CGROUP, NAMESPACE):
        used, lim = _pair(r, kind)
        if isinstance(used, int) and lim is not None and (best is None or used / lim > best[0]):
            best = (used / lim, used, lim, kind)
    if best is None:
        return int(r["threads"]), None, NAMESPACE
    return best[1], best[2], best[3]


def _used(kind: str):
    """The PIDs in use of *kind* in a reading (the threads where that pair is not known)."""
    def key(r: dict[str, Any]) -> int:
        used = _pair(r, kind)[0]
        return used if isinstance(used, int) else int(r["threads"])
    return key


def record(hive_id: str, reading: Optional[dict[str, Any]], now: Optional[float] = None) -> None:
    """Keep a probe's reading (``parse``'s; None: the Hive said nothing, nothing kept)."""
    if reading is None:
        return
    hid = str(hive_id)
    now = _now() if now is None else now
    _LATEST[hid] = (now, reading)
    series = _SERIES.setdefault(hid, [])
    if series and now < series[-1][0]:            # the clock moved back: start again
        series.clear()
    if not series or now - series[-1][0] >= READ_EVERY_S:
        series.append((now, reading))
    cut = now - HISTORY_S
    while series and (series[0][0] < cut or len(series) > MAX_READS):
        series.pop(0)


def forget(hive_id: str) -> None:
    """Drop the Hive's readings (Swarm restarts it: they describe a process table that goes
    away). Its recycle count stays."""
    _LATEST.pop(str(hive_id), None)
    _SERIES.pop(str(hive_id), None)


def _rate(series: list[tuple[float, dict[str, Any]]], key) -> Optional[float]:
    """The change per hour of *key*(reading) over the last RATE_WINDOW_S of *series*, or None
    when that stretch spans less than MIN_SPAN_S."""
    if not series:
        return None
    newest = series[-1][0]
    window = [(t, r) for t, r in series if newest - t <= RATE_WINDOW_S]
    span = window[-1][0] - window[0][0]
    if span < MIN_SPAN_S:
        return None
    return (key(window[-1][1]) - key(window[0][1])) * 3600.0 / span


def _zombies_growing(series: list[tuple[float, dict[str, Any]]]) -> bool:
    last = [r["zombies"] for _, r in series[-(ZOMBIE_RISES + 1):]]
    return (len(last) == ZOMBIE_RISES + 1 and last[-1] >= ZOMBIE_FLOOR
            and all(b > a for a, b in zip(last, last[1:])))


def summary(hive_id: str, now: Optional[float] = None) -> Optional[dict[str, Any]]:
    """What the Hive's newest reading says, for its rows (``swarm_out.hives``, the fleet, the
    SSH machines' settings): ``processes``, ``zombies``, ``threads``, ``pid_max``,
    ``pids_max``, ``pids_current``, ``in_use``, ``limit`` (``usage``), ``read_at``, the measured ``pids_per_h`` and
    ``zombies_per_h`` (None until the series spans MIN_SPAN_S), ``hours_left`` (None when PIDs
    in use do not grow or there is no limit), ``degraded`` (None, ZOMBIES_GROWING or
    PIDS_RUNNING_OUT), ``recycles`` (Swarm's restarts of it in the last RECYCLE_WINDOW_S),
    ``recycles_left`` (how many more it makes by itself now) and ``recycle_again_at`` (with
    none left: when the next one may start, else None). None when there is no reading younger than STALE_S."""
    hid = str(hive_id)
    now = _now() if now is None else now
    got = _LATEST.get(hid)
    if got is None or now - got[0] > STALE_S or now < got[0] - STALE_S:
        return None
    at, r = got
    series = _SERIES.get(hid) or []
    used, lim, kind = usage(r)
    pids_per_h = _rate(series, _used(kind))
    zombies_per_h = _rate(series, lambda x: x["zombies"])
    hours_left = None
    if lim is not None and pids_per_h is not None and pids_per_h > 0:
        hours_left = max(0.0, (lim - used) / pids_per_h)
    degraded = None
    if lim is not None and (used >= FULL_SHARE * lim
                            or (used >= SHARE * lim and hours_left is not None and hours_left < HOURS_LEFT)):
        degraded = PIDS_RUNNING_OUT
    elif _zombies_growing(series):
        degraded = ZOMBIES_GROWING
    return {"processes": r["processes"], "zombies": r["zombies"], "threads": r["threads"],
            "pid_max": r.get("pid_max"), "pids_max": r.get("pids_max"), "pids_current": r.get("pids_current"),
            "in_use": used, "limit": lim,
            "read_at": at,
            "pids_per_h": None if pids_per_h is None else round(pids_per_h, 1),
            "zombies_per_h": None if zombies_per_h is None else round(zombies_per_h, 1),
            "hours_left": None if hours_left is None else round(hours_left, 1),
            "degraded": degraded, "recycles": recycles(hid, now),
            "recycles_left": max(0, RECYCLES - recycles(hid, now)), "recycle_again_at": again_at(hid, now)}


def reason(hive_id: str, now: Optional[float] = None) -> Optional[str]:
    """PID_EXHAUSTION when the Hive is degraded now (``summary``), else None."""
    s = summary(hive_id, now)
    return PID_EXHAUSTION if s is not None and s["degraded"] else None


# -- Swarm's restarts of it (core/hive_idle) ----------------------------------------------------

def recycles(hive_id: str, now: Optional[float] = None) -> int:
    """How often Swarm restarted the Hive for its PIDs in the last RECYCLE_WINDOW_S."""
    now = _now() if now is None else now
    return sum(1 for t in _RECYCLED.get(str(hive_id), ()) if 0 <= now - t <= RECYCLE_WINDOW_S)


def may_recycle(hive_id: str, now: Optional[float] = None) -> bool:
    """Whether Swarm may restart the Hive for its PIDs now (RECYCLES not spent)."""
    return recycles(hive_id, now) < RECYCLES


def again_at(hive_id: str, now: Optional[float] = None) -> Optional[float]:
    """With RECYCLES spent: when the next restart may start (the oldest counted one leaves
    RECYCLE_WINDOW_S); None while one may start now."""
    now = _now() if now is None else now
    kept = sorted(t for t in _RECYCLED.get(str(hive_id), ()) if 0 <= now - t <= RECYCLE_WINDOW_S)
    return kept[-RECYCLES] + RECYCLE_WINDOW_S if len(kept) >= RECYCLES else None


def count_recycle(hive_id: str, now: Optional[float] = None) -> None:
    """Count one restart, before it starts (one that hangs counts too), and drop the Hive's
    readings (``forget``)."""
    hid = str(hive_id)
    now = _now() if now is None else now
    kept = [t for t in _RECYCLED.get(hid, ()) if 0 <= now - t <= RECYCLE_WINDOW_S]
    _RECYCLED[hid] = [*kept, now]
    forget(hid)


def uncount_recycle(hive_id: str, at: float) -> None:
    """Take back the restart counted at *at*: nothing was restarted."""
    hid = str(hive_id)
    _RECYCLED[hid] = [t for t in _RECYCLED.get(hid, ()) if t != at]


# -- in words -----------------------------------------------------------------------------------

#: the words of a degraded Hive (``words``), in English and Chinese (core/ui_language: same
#: keys, same placeholders)
_WORDS_EN = {
    "zombies_growing": ("it is heading for PID exhaustion: its zombie processes keep growing ({zombies} "
                        "now{rate}), {used} of {limit} PIDs in use"),
    "pids_running_out": "it is heading for PID exhaustion: {used} of {limit} PIDs in use{left}, {zombies} zombies",
    "zombie_rate": ", +{n} an hour",
    "left": ", gone in about {h} h at the measured rate",
    "no_limit": "an unknown number of",
    "will": "; SwarmAI restarts it as soon as it holds no task",
    "spent": "; SwarmAI restarted it {n} times in the last day and restarts it again in about {h} h",
}
_WORDS_ZH = {
    "zombies_growing": "它的 PID 快用完了：僵尸进程一直在增加（现在 {zombies} 个{rate}），已用 {used} / {limit} 个 PID",
    "pids_running_out": "它的 PID 快用完了：已用 {used} / {limit} 个 PID{left}，僵尸进程 {zombies} 个",
    "zombie_rate": "，每小时 +{n}",
    "left": "，按目前的速度约 {h} 小时后用完",
    "no_limit": "未知",
    "will": "；它一没有任务，SwarmAI 就会重启它",
    "spent": "；SwarmAI 在过去一天里已经重启了它 {n} 次，大约 {h} 小时后会再重启它",
}


def _w(lang: str, key: str, /, **fmt: object) -> str:
    from core.ui_language import text
    return text(_WORDS_EN, _WORDS_ZH, key, lang, **fmt)


def words(hive_id: str, lang: str = "en", now: Optional[float] = None) -> str:
    """Why the Hive is degraded, with the numbers and what Swarm does about it; '' when it is
    not. Fixed words and numbers only. *lang*: ``"zh"`` for Chinese, else English."""
    s = summary(hive_id, now)
    if s is None or not s["degraded"]:
        return ""
    lim = f"{s['limit']:,}" if s["limit"] is not None else _w(lang, "no_limit")
    if s["degraded"] == ZOMBIES_GROWING:
        z = s["zombies_per_h"]
        rate = _w(lang, "zombie_rate", n=f"{round(z):,}") if isinstance(z, (int, float)) and z > 0 else ""
        text = _w(lang, ZOMBIES_GROWING, zombies=f"{s['zombies']:,}", rate=rate, used=f"{s['in_use']:,}", limit=lim)
    else:
        left = _w(lang, "left", h=s["hours_left"]) if s["hours_left"] is not None else ""
        text = _w(lang, PIDS_RUNNING_OUT, used=f"{s['in_use']:,}", limit=lim, left=left, zombies=f"{s['zombies']:,}")
    if s["recycle_again_at"] is None:
        return text + _w(lang, "will")
    now = _now() if now is None else now
    return text + _w(lang, "spent", n=s["recycles"], h=max(1, round((s["recycle_again_at"] - now) / 3600)))
