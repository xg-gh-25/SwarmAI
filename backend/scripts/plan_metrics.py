"""Is the session dispatch plan used, and what does it show? (design
docs/design/2026-11-30-session-dispatch-plan.md §14.3, the measures of §11.)

Reads the dispatch log (``state/swarm-out/dispatches.jsonl``), the session plans
(``state/swarm-out/plans/pl_*.json``) and the settle records; writes nothing. Each plan's
picture is ``core/swarm_out_plans.view`` without the runs snapshot (it lives in the daemon's
memory, ``swarm_out._SNAPSHOT``: a command has none), so stages and times come from the
settle records (a run still going has no stage there: it counts as sent; a pass verdict a
newer turn replaced still reads as accepted there, where ``plan show`` in the daemon
reads the snapshot's stage), and a package's state, its "sent before its upstream" and "upstream
closed later" marks and the longest chain are ``core/dispatch_plan.derive``'s, never
computed again here. Five measures:

1. of the plans, the share with at least one ``after`` edge (since every multi-dispatch
   writes a plan, design docs/design/2026-11-30-runs-grouped-by-plan.md §4.1, the share
   of sessions that used one says nothing; this says how often the work had an order),
   and of the re-sends of a package, the share made with ``plan dispatch --again`` (a
   plan's row after the first of its package) against a discard then a new loose
   dispatch (a row with no plan and no lead run whose title, whitespace collapsed, is
   that of an earlier row of the same session closed before it was sent: a person's
   measure, read with that in mind, never an identity the product decides on);
2. of the plans' packages, how many are marked sent before their upstream (``early``) and
   how many upstream closed later (``closed_later``);
3. from the moment the last upstream of a package was done to that package's dispatch:
   the median and the longest (the dispatch is the first of the package sent at or after
   that moment, so a correction sent later does not count as the wait; a package sent
   early has none);
4. each plan's wall-clock time, from its first dispatch to the acceptance of its last
   package (still open: to now), and its longest chain's time.

No thresholds and no judgment (§11): the numbers are read by the agent at REFLECT and by
the person. Only session plans are read; a lead run's ``children.json`` is the pipeline's.

Usage (from backend/, or anywhere through the backend binary):
    "$SWARM_BACKEND_BIN" py -m scripts.plan_metrics [--days N] [--json]
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


def _state_root() -> Path:
    """Where Swarm Out keeps its state, found without creating it (``swarm_out._state_dir``
    makes the directory; a read-only command must not)."""
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / "state" / "swarm-out"


def _empty(days: Optional[int]) -> dict[str, Any]:
    return {"days": days,
            "plans_with_after": {"plans": 0, "with_after": 0, "share": None},
            "resends": {"again": 0, "discard_then_new": 0, "share": None},
            "packages": {"sent": 0, "early": 0, "closed_later": 0},
            "upstream_to_dispatch": {"count": 0, "median_seconds": None, "max_seconds": None},
            "plans": []}


def _plan_docs() -> list[dict[str, Any]]:
    from core import swarm_out_plans as sp
    try:
        # ``pl_<id>.sent.json`` (the sent marks) is no plan id: ``load`` returns None for it
        names = sorted(p.name[:-5] for p in sp._dir().glob("pl_*.json"))
    except OSError:
        return []
    return [d for d in (sp.load(n) for n in names) if d is not None]


def compute(days: Optional[int] = None, now: Any = None) -> dict[str, Any]:
    """The measures over the dispatches sent in the last *days* (None: all of them)
    and the plans that dispatched in that window (one that dispatched nothing yet: written
    in it). *now*: an ISO time or epoch seconds (default: the clock)."""
    from core import dispatch_plan, swarm_out, swarm_out_plans as sp
    t_now = dispatch_plan._epoch(now) if now is not None else datetime.now(timezone.utc).timestamp()
    since = t_now - days * 86400 if days is not None else None
    out = _empty(days)
    if not _state_root().is_dir():
        return out
    log = swarm_out._read_log()

    def in_window(at: Any) -> bool:
        t = dispatch_plan._epoch(at)
        return since is None or (t is not None and t >= since)

    # 1b. re-sends: a plan package's rows after its first, against discard-then-new
    first: set[tuple[str, str]] = set()
    again = 0
    for r in log:
        if not r.get("plan") or not r.get("wp"):
            continue
        k = (str(r["plan"]), str(r["wp"]))
        if k in first and in_window(r.get("sent_at")):
            again += 1
        first.add(k)
    out["resends"] = {"again": again, "discard_then_new": _discard_then_new(log, in_window),
                      "share": None}
    n = again + out["resends"]["discard_then_new"]
    out["resends"]["share"] = round(again / n, 3) if n else None

    intervals: list[int] = []
    for doc in _plan_docs():
        pid = str(doc.get("plan"))
        rows = [r for r in log if r.get("plan") == pid]
        if not (any(in_window(r.get("sent_at")) for r in rows) if rows else in_window(doc.get("updated_at"))):
            continue
        v = sp.view(doc, log, None, now=t_now)
        items = {i["wp"]: i for i in v["packages"]}
        # 1a. the plan has an order
        out["plans_with_after"]["plans"] += 1
        out["plans_with_after"]["with_after"] += int(any(i.get("after") for i in v["packages"]))
        sent = [i for i in v["packages"] if i["sent"]]
        # 2. the marks, as derive set them
        out["packages"]["sent"] += len(sent)
        out["packages"]["early"] += sum(1 for i in sent if i.get("early"))
        out["packages"]["closed_later"] += sum(1 for i in sent if i.get("closed_later"))
        # 3. last upstream done -> the package's first dispatch after that. An upstream is
        # done from its first accepted dispatch on (derive's ``early`` judges the same way:
        # one sent again since stays done for what went out after); a package with an
        # upstream that has no acceptance time that reads is left out, never guessed
        facts = sp.facts_of(rows, {})
        accepted: dict[str, list[Optional[float]]] = {}
        for r in rows:
            f = facts.get(str(r.get("dispatch_id") or "")) or {}
            if f.get("stage") == dispatch_plan.DONE:
                accepted.setdefault(str(r.get("wp")), []).append(dispatch_plan._epoch(f.get("done_at")))
        for i in sent:
            ups = [u for u in i.get("after") or [] if u in items]
            times = [accepted.get(u) or [None] for u in ups]
            if not ups or any(None in t for t in times):
                continue
            ready = max(min(t) for t in times)
            sends = [t for t in (dispatch_plan._epoch(r.get("sent_at")) for r in rows if r.get("wp") == i["wp"])
                     if t is not None and t >= ready]
            if sends:
                intervals.append(int(min(sends) - ready))
        # 4. the plan's wall clock and its longest chain
        starts = [t for t in (dispatch_plan._epoch(r.get("sent_at")) for r in rows) if t is not None]
        ends = [t for t in (dispatch_plan._epoch(i.get("done_at")) for i in v["packages"]) if t is not None]
        if not starts:
            wall = None
        elif v["done"]:
            wall = int(max(ends) - min(starts)) if ends else None
        else:
            wall = int(t_now - min(starts))
        out["plans"].append({"plan": pid, "title": doc.get("title"), "packages": len(v["packages"]),
                             "sent": len(sent), "done": v["done"], "wall_clock_seconds": wall,
                             "longest_chain": [c["wp"] for c in v["longest"]["chain"]],
                             "longest_chain_seconds": v["longest"]["seconds"]})
    pa = out["plans_with_after"]
    pa["share"] = round(pa["with_after"] / pa["plans"], 3) if pa["plans"] else None
    out["upstream_to_dispatch"] = {"count": len(intervals),
                                   "median_seconds": int(statistics.median(intervals)) if intervals else None,
                                   "max_seconds": max(intervals) if intervals else None}
    return out


def _discard_then_new(log: list[dict], in_window) -> int:
    """Loose dispatches (no plan, no lead run) that re-send an earlier dispatch of the same
    session closed before they went out, matched by title (whitespace collapsed): how a
    package was re-done without ``--again``."""
    from core import dispatch_plan, swarm_out_plans as sp

    def title(r: dict) -> str:
        return " ".join(str(r.get("title") or "").split())
    closed: dict[tuple[str, str], list[float]] = {}
    for r in log:
        if not r.get("dispatched_from") or not title(r):
            continue
        t = sp.facts_of([r], {}).get(str(r.get("dispatch_id") or ""), {})
        at = dispatch_plan._epoch(t.get("closed_at")) if t.get("stage") == dispatch_plan.CLOSED else None
        if at is not None:
            closed.setdefault((str(r["dispatched_from"]), title(r)), []).append(at)
    n = 0
    for r in log:
        if r.get("plan") or r.get("parent_run") or not r.get("dispatched_from") or not in_window(r.get("sent_at")):
            continue
        sent = dispatch_plan._epoch(r.get("sent_at"))
        if sent is not None and any(at <= sent for at in closed.get((str(r["dispatched_from"]), title(r)), [])):
            n += 1
    return n


def _pct(share: Optional[float]) -> str:
    return f"{round(share * 100)}%" if share is not None else "—"


def render(m: dict[str, Any]) -> str:
    from core.dispatch_plan import duration
    pa, rs, p, u = m["plans_with_after"], m["resends"], m["packages"], m["upstream_to_dispatch"]
    lines = [f"Session dispatch plans ({'last ' + str(m['days']) + ' days' if m['days'] is not None else 'all time'})",
             f"plans with an after edge  {pa['with_after']} of {pa['plans']} ({_pct(pa['share'])})",
             f"package re-sends  {rs['again']} with --again, {rs['discard_then_new']} discarded then sent anew "
             f"({_pct(rs['share'])} with --again)",
             f"plan packages sent  {p['sent']}, sent before upstream {p['early']}, "
             f"upstream closed later {p['closed_later']}",
             f"upstream done → downstream dispatched  {u['count']} package(s), median "
             f"{duration(u['median_seconds'])}, max {duration(u['max_seconds'])}"]
    for pl in m["plans"]:
        state = "done" if pl["done"] else "open"
        wall = duration(pl["wall_clock_seconds"]) + ("" if pl["done"] or pl["wall_clock_seconds"] is None else "…")
        chain = " → ".join(pl["longest_chain"]) or "—"
        lines.append(f"plan {pl['plan']} · {pl['title'] or ''} · {pl['packages']} packages, {pl['sent']} sent · "
                     f"{state} · wall clock {wall} · longest chain {chain} {duration(pl['longest_chain_seconds'])}")
    if not m["plans"]:
        lines.append("no plans")
    return "\n".join(lines)


def main(argv: "list[str] | None" = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=None, help="re-sends of the last N days; plans that dispatched (or were "
                        "written) in them, each measured whole")
    parser.add_argument("--json", action="store_true", help="print the measures as JSON")
    args = parser.parse_args(argv)
    if args.days is not None and args.days < 1:
        parser.error("--days is a whole number of days, 1 or more")
    m = compute(args.days)
    print(json.dumps(m, ensure_ascii=False, indent=1) if args.json else render(m))
    return 0


if __name__ == "__main__":
    sys.exit(main())
