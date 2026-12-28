"""placement_measure — where execution ran each week: in the chats of this machine, or on the
person's Hives.

Two sides, each a sum of seconds by the time they ended:

- **in chats**: the ``executed`` rows of the record (core/placement_record), written as a chat's
  shell commands and sub-agents end (core/placement_count);
- **on Hives**: the rounds of every run in the dispatch log, from its kept result
  (``turn_spans``: ``end`` and ``active_s``, core/swarm_out_results).

A span is compared from the first ``executed`` row on: before it only one side is known. The line
says so, and a week that ended before it reads "not recorded".

Beside them, how often a chat was reminded (core/placement_nudge) and how many reminders were
followed: the session sent work out before its next reminder and within ``FOLLOWED_FOR``. The
detail adds why work stayed (``swarm_out stay``) and how many of those stays named a part that
was sent out (``rest`` names a run or plan the dispatch log has), and what is not covered
(``NOT_COVERED``). No target and no verdict.

Files only. Read by core/north_star.

Public: ``report``, ``headline``, ``detail``.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timedelta
from typing import Any, Iterable, Optional

from core import placement_record
from core.placement_record import when

DAYS = 7
WEEKS = 4
#: a reminder counts as followed when work went out within this time (a choice)
FOLLOWED_FOR = timedelta(hours=1)
NOT_COVERED = (
    "a chat's side is its shell commands and sub-agents, not its own thinking and edits, a Hive's side is its "
    "whole turns; left out: commands moved to the background, scheduled jobs and Bots, channel sessions with "
    "other people, runs whose result has not come back")
#: a run or a plan as ``rest`` names it (ASCII word edges: text in Chinese puts no space around it)
_SENT_ID = re.compile(r"\b(?:so_[0-9a-f]{12}|pl_[0-9a-f]{8})\b", re.ASCII)

#: (when it ended, seconds)
_Spent = tuple[datetime, float]


def _seconds(value: Any) -> float:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else 0.0


def _in_chats(rows: list[dict[str, Any]]) -> list[_Spent]:
    return [(when(r["at"]), _seconds(r.get("seconds"))) for r in rows if r.get("event") == "executed"]


def _on_hives(log: list[dict[str, Any]]) -> list[_Spent]:
    """Each round of each run whose result this machine has."""
    from core.swarm_out_results import _kept_for_list
    out: list[_Spent] = []
    for run in {str(d["dispatch_id"]) for d in log}:
        result = (_kept_for_list(run) or {}).get("result")
        if not isinstance(result, dict):
            continue
        spans = [s for s in result.get("turn_spans") or [] if isinstance(s, dict)]
        rounds = ([(s.get("end"), s.get("active_s")) for s in spans]
                  or [(result.get("ended_at"), result.get("active_s"))])
        out += [(at, _seconds(s)) for end, s in rounds if (at := when(end)) is not None]
    return out


def _reminders(rows: list[dict[str, Any]], log: list[dict[str, Any]]) -> list[tuple[datetime, bool]]:
    """(when, whether the session then sent work out) of every reminder."""
    sent: dict[Any, list[datetime]] = {}
    for d in log:
        if d.get("dispatched_from") and (t := when(d.get("sent_at"))) is not None:
            sent.setdefault(d["dispatched_from"], []).append(t)
    by_session: dict[Any, list[datetime]] = {}
    for r in rows:
        if r.get("event") == "reminded":
            by_session.setdefault(r.get("session"), []).append(when(r["at"]))
    out = []
    for session, times in by_session.items():
        times.sort()
        for at, following in zip(times, [*times[1:], None]):
            end = min(at + FOLLOWED_FOR, following or at + FOLLOWED_FOR)
            out.append((at, any(at <= t <= end for t in sent.get(session, ()))))
    return out


def _stays(rows: list[dict[str, Any]], log: list[dict[str, Any]]) -> list[tuple[datetime, bool, str]]:
    """(when it first recorded a stay, whether one of its stays named a part that was sent out,
    the last reason) of every turn that recorded one."""
    ids = {str(d.get(k)) for d in log for k in ("dispatch_id", "plan") if d.get(k)}
    out: dict[tuple, tuple[datetime, bool, str]] = {}
    for r in rows:
        if r.get("event") != "stayed":
            continue
        key, at = (r.get("session"), r.get("turn")), when(r["at"])
        named = any(i in ids for i in _SENT_ID.findall(str(r.get("rest") or "")))
        first, before, _why = out.get(key, (at, False, ""))
        out[key] = (min(first, at), before or named, str(r.get("why")))
    return list(out.values())


def report(now: datetime) -> Optional[dict[str, Any]]:
    """The last DAYS days and the last WEEKS ISO weeks, with the stays of those weeks; None when
    this machine recorded no execution, reminder or stay in them."""
    rows = placement_record.rows()
    if not rows:
        return None
    from core.ingestion.cognition_level import weeks
    from core.swarm_out import _read_log
    log, spans = _read_log(), weeks(now, WEEKS)
    here, reminders = _in_chats(rows), _reminders(rows, log)
    stays = [s for s in _stays(rows, log) if s[0] >= spans[0][1]]
    first = min((at for at, _s in here), default=None)
    hives = _on_hives(log) if first is not None else []

    def total(spent: Iterable[_Spent], start: datetime, end: datetime) -> int:
        return round(sum(s for at, s in spent if start <= at < end))

    def within(start: datetime, end: datetime) -> dict[str, Any]:
        told = [followed for at, followed in reminders if start <= at < end]
        out: dict[str, Any] = {"here_s": None, "hives_s": None, "since": None,
                               "reminded": len(told), "sent_out": sum(told)}
        if first is not None and first < end:
            begin = max(start, first)
            out.update(here_s=total(here, begin, end), hives_s=total(hives, begin, end),
                       since=first.isoformat() if first > start else None)
        return out
    by_week = [{"week": label, **within(start, end)} for label, start, end in spans]
    if not stays and not any(w["here_s"] or w["reminded"] for w in by_week):
        return None
    return {"days": DAYS, **within(now - timedelta(days=DAYS), now + timedelta(seconds=1)), "weeks": by_week,
            "stays": len(stays), "stays_split": sum(named for _at, named, _why in stays),
            "reasons": dict(Counter(why for _at, _named, why in stays).most_common())}


def _hours(seconds: int) -> str:
    if seconds < 3600:
        return f"{round(seconds / 60)} min"
    hours = seconds / 3600
    return f"{hours:.1f} h" if hours < 9.95 else f"{hours:.0f} h"


def _line(r: dict[str, Any]) -> str:
    if r["here_s"] is None:
        ran = "not recorded"
    else:
        both = r["here_s"] + r["hives_s"]
        share = f" ({100 * r['here_s'] / both:.0f}% here)" if both else ""
        since = f", recorded since {when(r['since']).astimezone():%m-%d %H:%M}" if r["since"] else ""
        ran = f"{_hours(r['here_s'])} in chats, {_hours(r['hives_s'])} on Hives{share}{since}"
    n = r["reminded"]
    return f"{ran}; reminded {n} {'time' if n == 1 else 'times'}, {r['sent_out']} then sent work out"


def headline(r: dict[str, Any]) -> str:
    """One line; "" when nothing ran and nobody was reminded in the last DAYS days."""
    if not (r["here_s"] or r["hives_s"] or r["reminded"]):
        return ""
    return f"Where execution ran ({r['days']} days): {_line(r)}."


def detail(r: dict[str, Any]) -> list[str]:
    out = ["Where execution ran (by the time it ended):"]
    out += [f"  {w['week']}: {_line(w)}" for w in r["weeks"]]
    if r["stays"]:
        n = r["stays"]
        out.append(f"  why work stayed ({len(r['weeks'])} weeks): "
                   + ", ".join(f"{k} {v}" for k, v in r["reasons"].items())
                   + f"; {n} {'turn' if n == 1 else 'turns'} recorded a stay, {r['stays_split']} naming a part "
                     "that was sent out")
    return out + [f"  how it is counted: {NOT_COVERED}"]
