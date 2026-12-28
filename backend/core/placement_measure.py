"""placement_measure — was it decided where the long turns of this machine run?

A row of the record (core/placement_record) marks each turn the person started that grew long or
fanned out while a Hive had room and had not said where its work runs by then, so it was reminded
(core/placement_nudge). A turn that dispatched, or recorded why it stays, before that is not among
them: the lines say so. Each is one of:

- **sent out**: the dispatch log has a run of that session between the reminder and the turn's
  end. It wins over a recorded ``stay``.
- **stayed**: the agent recorded why (``swarm_out stay``).
- **not decided**: neither.

A turn with no end recorded yet is left out for a day; after that it ended at the session's next
row about another turn, or a day after the reminder, whichever came first (the daemon stopped
before it could write the end). No target and no verdict.

Beside them, of every turn that recorded a ``stay``, reminded or not (``stays``): how many named
a part that was sent out (``stays_split``: its ``rest`` names a run or plan the dispatch log
has), so an answer that keeps everything here shows as one. A row from before ``rest`` names none.

Files only. Read by core/north_star.

Public: ``report``, ``headline``, ``detail``.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timedelta
from typing import Any, Optional

from core import placement_record
from core.placement_record import when

DAYS = 7
WEEKS = 4
_OPEN_FOR = timedelta(hours=24)
_OUTCOMES = ("sent_out", "stayed", "not_decided")
#: a run or a plan as ``rest`` names it (ASCII word edges: text in Chinese puts no space around it)
_SENT_ID = re.compile(r"\b(?:so_[0-9a-f]{12}|pl_[0-9a-f]{8})\b", re.ASCII)


def _end(row: dict[str, Any], mine: list[dict[str, Any]], now: datetime) -> Optional[datetime]:
    """When the turn *row* reminded ended, from its session's rows (*mine*); None while it may
    still run."""
    at = when(row["at"])
    for r in mine:
        if r.get("event") == "ended" and r.get("turn") == row.get("turn"):
            return when(r["at"])
    if now - at < _OPEN_FOR:
        return None
    later = [t for r in mine if r.get("turn") != row.get("turn") and (t := when(r["at"])) >= at]
    return min([at + _OPEN_FOR, *later])


def _turns(now: datetime, rows: list[dict[str, Any]],
           log: list[dict[str, Any]]) -> list[tuple[datetime, str, Optional[str]]]:
    """(reminded at, outcome, the reason it stayed) of every reminded turn that ended."""
    by_session: dict[Any, list[dict[str, Any]]] = {}
    for r in rows:
        by_session.setdefault(r.get("session"), []).append(r)
    reminded = [r for mine in by_session.values() for r in mine if r.get("event") == "reminded"]
    sent: dict[Any, list[datetime]] = {}
    for d in log:
        if d.get("dispatched_from") and (t := when(d.get("sent_at"))) is not None:
            sent.setdefault(d["dispatched_from"], []).append(t)
    out: list[tuple[datetime, str, Optional[str]]] = []
    for r in reminded:
        mine = by_session[r.get("session")]
        at, end = when(r["at"]), _end(r, mine, now)
        if end is None:
            continue
        why = [s.get("why") for s in mine if s.get("event") == "stayed" and s.get("turn") == r.get("turn")]
        if any(at <= t <= end for t in sent.get(r.get("session"), ())):
            out.append((at, "sent_out", None))
        elif why:
            out.append((at, "stayed", str(why[-1])))
        else:
            out.append((at, "not_decided", None))
    return out


def _stays(rows: list[dict[str, Any]], log: list[dict[str, Any]]) -> list[tuple[datetime, bool]]:
    """(when it first recorded a stay, whether one of its stays named a part that was sent out)
    of every turn that recorded one."""
    ids = {str(d.get(k)) for d in log for k in ("dispatch_id", "plan") if d.get(k)}
    out: dict[tuple, tuple[datetime, bool]] = {}
    for r in rows:
        if r.get("event") != "stayed":
            continue
        key, at = (r.get("session"), r.get("turn")), when(r["at"])
        named = any(i in ids for i in _SENT_ID.findall(str(r.get("rest") or "")))
        first, before = out.get(key, (at, False))
        out[key] = (min(first, at), before or named)
    return list(out.values())


def _counts(turns: list, stays: list) -> dict[str, int]:
    got = Counter(outcome for _at, outcome, _why in turns)
    return {"turns": len(turns), **{k: got[k] for k in _OUTCOMES},
            "stays": len(stays), "stays_split": sum(named for _at, named in stays)}


def report(now: datetime) -> Optional[dict[str, Any]]:
    """The last DAYS days, the last WEEKS ISO weeks and the reasons for staying in those weeks;
    None when no reminded turn and no stay is in them."""
    rows = placement_record.rows()
    if not rows:
        return None
    from core.ingestion.cognition_level import weeks
    from core.swarm_out import _read_log
    log, spans = _read_log(), weeks(now, WEEKS)
    turns, stays = _turns(now, rows, log), _stays(rows, log)

    def within(start: datetime, end: Optional[datetime] = None) -> dict[str, int]:
        return _counts(*([t for t in every if start <= t[0] and (end is None or t[0] < end)]
                         for every in (turns, stays)))
    by_week = [{"week": label, **within(start, end)} for label, start, end in spans]
    if not any(w["turns"] or w["stays"] for w in by_week):
        return None
    reasons = Counter(why for at, _outcome, why in turns if why and at >= spans[0][1])
    return {"days": DAYS, **within(now - timedelta(days=DAYS)),
            "weeks": by_week, "reasons": dict(reasons.most_common())}


def _split(r: dict[str, Any]) -> str:
    n = r["stays"]
    return f"{n} {'turn' if n == 1 else 'turns'} recorded a stay, {r['stays_split']} naming a part that was sent out"


def headline(r: dict[str, Any]) -> str:
    """One line; "" when the last DAYS days have no reminded turn and no stay."""
    n, said = r["turns"], []
    if n:
        said.append(f"{n} {'turn was' if n == 1 else 'turns were'} reminded (long or "
                    f"fanned out, a Hive had room, nothing decided yet): {r['sent_out']} then sent work out, "
                    f"{r['stayed']} stayed with a reason, {r['not_decided']} not decided")
    if r["stays"]:
        said.append(_split(r))
    return f"Where work ran ({r['days']} days): {'; '.join(said)}." if said else ""


def detail(r: dict[str, Any]) -> list[str]:
    out = ["Where work ran (turns reminded: long or fanned out, a Hive had room, nothing decided yet):"]
    out += [f"  {w['week']}: {w['turns']}; {w['sent_out']} sent work out, {w['stayed']} stayed with a reason, "
            f"{w['not_decided']} not decided; {_split(w)}" for w in r["weeks"]]
    if r["reasons"]:
        out.append(f"  why work stayed ({len(r['weeks'])} weeks): "
                   + ", ".join(f"{k} {v}" for k, v in r["reasons"].items()))
    return out
