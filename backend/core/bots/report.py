"""A Bot's weekly report (design docs/design/2026-11-27-bots.md §6.4: "每周 — 周报，放在 Bot 页上").

``weekly_report(bot_id)`` is read from the Bot's ledger when its report is opened
(``routers.bots``): nothing is written for it and no model is called. Over the last
``DAYS`` days:

- ``wakes``: how many, by outcome (``quiet`` / ``done`` / ``failed``);
- ``threads``: the distinct threads the Bot read;
- ``actions``: how many of each action ran (verdict ``allow``), were prepared for the
  person (``hold``) or refused, and ``drafts``: the drafts it prepared;
- ``reviews``: a review Bot's reviews (design docs/design/2026-12-08-bots-review.md §8: a
  wake's ``{"kind": "review", ...}`` rows, which have no ``action`` verdict and so are not
  in ``actions``): ``reviewed`` the revisions of changes reviewed to the end (``outcome:
  done``); of the comments the Bot wrote in the window (the refs of its ``review``
  records), ``published`` the published ones and ``kept`` the drafts left on the change
  for the person to publish. The person publishes them later, so which is which is what the
  review system said at the last look, a wake's or the background round's, stored by
  ``core.bots.review_live``: opening the report reads no source, and a comment not looked up
  yet, or that the source does not tell of, is in neither;
- ``messages``: its messages to the person that were delivered, and ``digests`` among them;
- ``measures``: each measure's first and last reading in the window, and how many;
- ``rows``: the weekly table (design docs/design/2026-12-01-bot-weekly-report.md), one row
  per measure: its baseline, last week's and this week's reading, and the change;
- ``history``: the reports the Bot sent, for looking back (design
  docs/design/2026-12-01-bots-entry-closeout.md §5.4): each delivered wake message that
  carried the week's report whole keeps the table it carried in its ``dm.report_snapshot``
  (``executor.send_wake_message``), and ``history`` lists them, newest first, the first one
  of each week, at most ``HISTORY_MAX``, each with the rows it was sent with (never
  computed again). Weeks sent before snapshots were kept have only ``report_week`` and are
  not listed; a snapshot that cannot be read is skipped (logged without its rows).

**Baseline** (``baseline``): the measures of the Bot's first ``wake`` record. A wake computes
its measures before any action runs (``core.bots.runner``), over the 7 days before it, so the
first one is the week before the Bot did anything. When an action record of another wake (or
of none) precedes the first wake record, that wake is not the Bot's first and there is no
baseline; the first wake's own actions come before its record (a wake writes it last). The
ledger is append-only,
so the baseline never moves.

**This week** is a measure's latest reading; **last week** the reading nearest to 7 days
before it (a rolling snapshot, not a calendar week), none when no reading is within a day.

``week_due`` says whether a wake carries the report in its message: the first wake of an
ISO week at or after Monday ``PUSH_AT`` local time, once the Bot's first wake is at least
``DAYS`` days old, unless a delivered message of a wake in that week already carried it
(``dm.report_week``) or the definition says ``report: none``.

``trend`` is the change's verdict a row carries (better, worse, same, or None for a measure
of unknown direction); the Bots list's headline uses it too (core/bots/cards).

Public: ``DAYS``, ``PUSH_AT``, ``DIRECTIONS``, ``UNITS``, ``HISTORY_MAX``, ``weekly_report``,
``baseline``, ``rows``, ``trend``, ``history``, ``week_due``.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, time, timedelta, timezone
from typing import Any, Optional

logger = logging.getLogger(__name__)

DAYS = 7
#: Monday's local time from which a wake carries the week's report (the Inbox Bot's timer)
PUSH_AT = time(8, 30)
#: which way is better for the measures the product computes (an input's own)
DIRECTIONS = {"handled_by_hand_share": "down", "misrouted": "down", "stored_p90_s": "down",
              "draft_ready_p90_s": "down", "sent_unedited_share": "up",
              # a review Bot's (core/bots/review.measures)
              "reviewed_share": "up", "review_ready_p90_s": "down",
              "fixed_share_open": "up", "fixed_share_merged": "up"}
UNITS = {"handled_by_hand_share": "share", "sent_unedited_share": "share", "misrouted": "count",
         "stored_p90_s": "seconds", "draft_ready_p90_s": "seconds",
         "reviewed_share": "share", "review_ready_p90_s": "seconds",
         "fixed_share_open": "share", "fixed_share_merged": "share"}
#: ledger records of things a Bot did (core/bots/ledger.KINDS without its wakes)
_ACTION_KINDS = frozenset({"open", "close", "remind", "escalation", "escalation_closed",
                           "class_change"})
#: a change smaller than this is "the same": a share in absolute points, a duration relative
#: to what it is compared with; a count only when it does not change
SAME_SHARE = 0.05
SAME_RELATIVE = 0.05
_NEAR = timedelta(days=1)
#: the sent reports ``history`` lists
HISTORY_MAX = 12
_WEEK_RE = re.compile(r"\d{4}-W\d{2}")


def weekly_report(bot_id: str, records: Optional[list[dict]] = None,
                  now: Optional[datetime] = None, definition_measures: tuple[str, ...] = ()) -> dict:
    """The report of the last ``DAYS`` days (module docstring). Blocking (file reads)."""
    from core.bots import ledger, review_live
    records = ledger.read_ledger(bot_id) if records is None else records
    until = now or datetime.now(timezone.utc)
    since = (until - timedelta(days=DAYS)).isoformat()
    wakes = [r for r in records if r.get("kind") == "wake" and str(r.get("at") or "") >= since]
    outcomes = {k: 0 for k in ("quiet", "done", "failed")}
    threads: set[str] = set()
    actions: dict[str, dict[str, int]] = {}
    drafts = messages = digests = 0
    reviews = {"reviewed": 0, **_comments([r for r in records if str(r.get("at") or "") >= since],
                                          review_live.load(bot_id))}
    measures: dict[str, dict] = {}
    for w in wakes:
        if w.get("outcome") in outcomes and not w.get("blocked"):
            outcomes[w["outcome"]] += 1
        threads.update(str(t.get("thread")) for t in w.get("threads") or [] if isinstance(t, dict))
        for a in w.get("actions") or []:
            if not isinstance(a, dict):
                continue
            if a.get("kind") == "review":
                reviews["reviewed"] += a.get("outcome") == "done"
                continue
            row = actions.setdefault(str(a.get("action")), {"allow": 0, "hold": 0, "refuse": 0})
            if a.get("verdict") in row:
                row[a["verdict"]] += 1
            if a.get("action") == "draft_reply" and str(a.get("result") or "").startswith("draft prepared"):
                drafts += 1
        dm = w.get("dm")
        if isinstance(dm, dict) and dm.get("delivered"):
            messages += 1
            digests += bool(dm.get("digest"))
        for name, value in (w.get("measures") or {}).items():
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            m = measures.setdefault(name, {"first": value, "last": value, "n": 0})
            m["last"] = value
            m["n"] += 1
    return {"days": DAYS, "since": since, "wakes": outcomes, "threads": len(threads),
            "actions": actions, "drafts": drafts, "reviews": reviews,
            "messages": messages, "digests": digests,
            "measures": measures, "rows": rows(records, tuple(definition_measures)),
            "history": history(records, bot_id)}


def _comments(records: list[dict], live: dict[str, dict]) -> dict[str, int]:
    """``{"published", "kept"}`` of the comments *records* wrote, each once, by what the
    stored looks *live* (``review_live.load``) say of them (module docstring)."""
    written = {(str(r.get("key")), str(ref)) for r in records
               if r.get("kind") == "review" and r.get("stage") == "done" for ref in r.get("refs") or []}
    said = [((live.get(key) or {}).get("published") or {}).get(ref) for key, ref in written]
    return {"published": said.count(True), "kept": said.count(False)}


def _snapshot(value: Any) -> Optional[dict]:
    """A ``report_snapshot`` as history shows it, or None when it is not one."""
    if not isinstance(value, dict) or value.get("v") != 1:
        return None
    week, rows_ = value.get("week"), value.get("rows")
    if not isinstance(week, str) or not _WEEK_RE.fullmatch(week) or not isinstance(rows_, list) \
            or not all(isinstance(r, dict) for r in rows_):
        return None
    since, until = value.get("since"), value.get("until")
    if not isinstance(since, str) or not isinstance(until, str):
        return None
    return {"week": week, "since": since, "until": until, "rows": rows_}


def history(records: list[dict], bot_id: str = "") -> list[dict]:
    """The reports the Bot sent, newest first (module docstring)."""
    seen: set[str] = set()
    out: list[dict] = []
    for r in records:
        dm = r.get("dm") if r.get("kind") == "wake" else None
        if not isinstance(dm, dict) or not dm.get("delivered") or "report_snapshot" not in dm:
            continue
        snap = _snapshot(dm["report_snapshot"])
        if snap is None:
            # what is wrong with it, never its rows (they are the person's numbers)
            logger.warning("bots: a report snapshot of %s at %s cannot be read; it is not listed",
                           bot_id or "a Bot", r.get("at"))
            continue
        if snap["week"] in seen:
            continue
        seen.add(snap["week"])
        out.append(snap)
    out.reverse()
    return out[:HISTORY_MAX]


def _num(value: Any) -> Optional[float]:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _at(record: dict) -> Optional[datetime]:
    try:
        at = datetime.fromisoformat(str(record.get("at") or ""))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def baseline(records: list[dict]) -> Optional[dict]:
    """The measures of the Bot's first wake, or None (module docstring). A wake writes its
    actions before its own wake record, so actions carrying the first wake's id come before
    it; any other action before it means the ledger is not the Bot's from its start."""
    first = next((r for r in records if r.get("kind") == "wake"), None)
    if first is None:
        return None
    for r in records:
        if r is first:
            break
        if r.get("kind") in _ACTION_KINDS and (not first.get("wake") or r.get("wake") != first.get("wake")):
            return None
    measures = first.get("measures")
    return dict(measures) if isinstance(measures, dict) else {}


def _readings(records: list[dict]) -> dict[str, list[tuple[datetime, float]]]:
    out: dict[str, list[tuple[datetime, float]]] = {}
    for r in records:
        if r.get("kind") != "wake" or not isinstance(r.get("measures"), dict):
            continue
        at = _at(r)
        if at is None:
            continue
        for name, value in r["measures"].items():
            v = _num(value)
            if v is not None:
                out.setdefault(str(name), []).append((at, v))
    return out


def trend(name: str, delta: float, against: Optional[float]) -> Optional[str]:
    """Whether a change of *delta* against *against* is better, worse or the same for
    measure *name*; None when its direction is not known (module docstring)."""
    direction = DIRECTIONS.get(name)
    if direction is None:
        return None
    unit = UNITS.get(name)
    if unit == "share":
        same = abs(delta) < SAME_SHARE
    elif unit == "seconds" and against:
        same = abs(delta) / abs(against) < SAME_RELATIVE
    else:
        same = delta == 0
    if same:
        return "same"
    return "better" if (delta < 0) == (direction == "down") else "worse"


def rows(records: list[dict], measures: tuple[str, ...] = ()) -> list[dict]:
    """The weekly table: one row per measure (the definition's *measures* first, then every
    other one the ledger records, in the order they first appear). A measure the product
    does not compute (an older version's script: its last reading never changes) has none."""
    base = baseline(records) or {}
    readings = _readings(records)
    names = [n for n in dict.fromkeys([*measures, *base, *readings]) if n in DIRECTIONS]
    out = []
    for name in names:
        series = readings.get(name) or []
        this_at, this = series[-1] if series else (None, None)
        last = None
        if this_at is not None:
            target = this_at - timedelta(days=DAYS)
            near = [(abs(at - target), v) for at, v in series[:-1] if abs(at - target) <= _NEAR]
            last = min(near, key=lambda p: p[0])[1] if near else None
        b = _num(base.get(name))
        compare, against = ("baseline", b) if b is not None else (
            ("last_week", last) if last is not None else (None, None))
        delta = this - against if this is not None and against is not None else None
        out.append({"measure": name, "unit": UNITS.get(name), "direction": DIRECTIONS.get(name),
                    "baseline": b, "last_week": last, "this_week": this, "compare": compare,
                    "delta": delta,
                    "trend": trend(name, delta, against) if delta is not None else None})
    return out


def week_due(records: list[dict], now: datetime, report: str = "weekly") -> Optional[str]:
    """The ISO week (``2026-W49``) a wake at *now* (aware, local) reports, or None."""
    if report == "none":
        return None
    monday = now.date() - timedelta(days=now.weekday())
    if now < datetime.combine(monday, PUSH_AT, tzinfo=now.tzinfo):
        return None
    # a Bot younger than a week has no week to report (its baseline is its first wake)
    first = next((_at(r) for r in records if r.get("kind") == "wake"), None)
    if first is None or now - first < timedelta(days=DAYS):
        return None
    year, week, _ = now.isocalendar()
    key = f"{year}-W{week:02d}"
    for r in records:
        dm = r.get("dm") if r.get("kind") == "wake" else None
        if isinstance(dm, dict) and dm.get("delivered") and dm.get("report_week") == key:
            return None
    return key
