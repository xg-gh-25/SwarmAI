"""This daemon's dispatch-log rows by the chat session that sent them, and which of them
already have a card in that session.

A dispatch card is drawn from the dispatch log row the daemon wrote (its ``dispatch_id``
and ``dispatched_from``), not from the text of the Bash command that sent it: a wrapper
script, a loop or an alias sends a task just as ``scripts.swarm_out dispatch`` does. The
streaming orchestrator asks this index after every Bash result which rows its session
sent while that call ran (core/streaming_orchestrator ``_bash_card_events``).

The daemon is the dispatch log's only writer (core/swarm_out ``_append``; the CLI and a
Swarm Run's ``pipeline-v1 child dispatch`` go through its HTTP route), so every row a
live chat session's Bash call can have sent is recorded here as it is written. A Bash
call never outlives the daemon that streams it, so a row from before a restart is never
inside a live call's window. A row is written once and never changed, so the few fields
kept here (id, sent time, title, lead run, plan and work package) cannot go stale; what a
card shows is read from the log row itself when it is drawn (core/swarm_out_card
``cards_of_claimed``).

Claimed keys, per session: a dispatch id (``so_…``) or a Swarm Run's id (``run_…``) that
has a card in the session, or is represented by one (a "not sure" card). Whoever draws a
card claims its key first, the literal dispatch path included, so one dispatch never
gets two cards, also when two parallel calls' windows both hold its row.

- ``record(row)`` — index a row just appended (one without ``dispatched_from`` is not)
- ``has(session_id)`` — whether the session sent anything since the daemon started: one
  dict lookup, no lock, no I/O (the streaming path's skip)
- ``sent_since(session_id, since)`` — whether the session sent a run at or after that time
  (core/placement_nudge)
- ``last_sent(session_id)`` — when the session last sent a run (core/placement_count)
- ``claim(session_id, since, until, title=None, plan=None)`` — the rows of the session
  sent within ``[since - SKEW_S, until]`` that nothing claimed yet, claimed now, after
  whatever an earlier draw left undrawn: ``(dispatch_ids, runs, plans)`` in sent order,
  ``runs`` as ``(run_id, since)``, ``plans`` as ``(plan_id, since, [(wp, dispatch_id),
  …])``. A Swarm Run child's row claims its own id and yields its run once (the run's
  card, never a card per child), with the ``since`` its first-children check takes; a
  session plan's row is grouped with the other rows of its plan (one plan card,
  core/swarm_out_plan_card, never a dispatch card per package)
- ``mark(session_id, key)`` — claim one key the literal path drew; False when claimed
- ``undrawn(session_id, dispatch_ids, runs, plans)`` — what a claim returned but could not be
  drawn (the log unreadable): it stays claimed, and the session's next ``claim`` returns
  it first, whatever that call's window
"""
from __future__ import annotations

import threading
from datetime import datetime
from typing import Any, NamedTuple, Optional

#: the dispatch log's clock (``sent_at`` is cut to the second) vs the moment a call was
#: seen, as core/swarm_out_card takes it
SKEW_S = 5.0
#: rows are appended in the order they were made, give or take a thread hop: a scan from
#: the newest row back stops this far before the window
_REORDER_S = 60.0


class _Row(NamedTuple):
    dispatch_id: str
    sent_at: float
    title: str
    parent_run: Optional[str]
    #: a session plan's package (``plan`` and ``wp`` on the row; never with ``parent_run``)
    plan: Optional[str] = None
    wp: Optional[str] = None


#: a plan's rows one claim found: (plan id, the call's since, [(wp, dispatch id), …])
PlanClaim = tuple[str, float, list[tuple[str, str]]]


_LOCK = threading.Lock()
_BY_SESSION: dict[str, list[_Row]] = {}
_CLAIMED: dict[str, set[str]] = {}
#: per session: (dispatch ids, runs, plans) claimed whose card could not be drawn yet
_UNDRAWN: dict[str, tuple[list[str], list[tuple[str, float]], list[PlanClaim]]] = {}


def _epoch(value: Any) -> Optional[float]:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def record(row: dict) -> None:
    """Index *row*, a dispatch log row just written. A row no chat session sent
    (``dispatched_from`` None: the person's own dispatch from the panel) or without a
    readable ``sent_at`` is not indexed: no session's Bash call sent it."""
    sid, did, at = row.get("dispatched_from"), row.get("dispatch_id"), _epoch(row.get("sent_at"))
    if not isinstance(sid, str) or not sid or not isinstance(did, str) or at is None:
        return
    parent = row.get("parent_run")
    parent = parent if isinstance(parent, str) and parent else None
    plan, wp = row.get("plan"), row.get("wp")
    plan = plan if isinstance(plan, str) and plan and parent is None else None
    entry = _Row(did, at, str(row.get("title") or ""), parent, plan,
                 str(wp) if plan and isinstance(wp, str) and wp else None)
    with _LOCK:
        _BY_SESSION.setdefault(sid, []).append(entry)


def has(session_id: Optional[str]) -> bool:
    """Whether *session_id* sent any dispatch this daemon recorded."""
    return bool(session_id) and session_id in _BY_SESSION


def sent_since(session_id: Optional[str], since: float) -> bool:
    """Whether *session_id* sent a run at or after *since* (epoch seconds; ``sent_at`` is cut to
    the second, so *since* is too). Memory only."""
    with _LOCK:
        return any(r.sent_at >= int(since) for r in _BY_SESSION.get(session_id or "", ()))


def last_sent(session_id: Optional[str]) -> Optional[float]:
    """When *session_id* last sent a run (epoch seconds, ``sent_at``), None when it sent none.
    Memory only."""
    with _LOCK:
        return max((r.sent_at for r in _BY_SESSION.get(session_id or "", ())), default=None)


def claim(session_id: Optional[str], since: float, until: float, title: Optional[str] = None,
          plan: Optional[str] = None) -> tuple[list[str], list[tuple[str, float]], list[PlanClaim]]:
    """Claim the session's unclaimed rows sent within ``[since - SKEW_S, until]`` (with
    *title*: only rows of that title; with *plan*: only that plan's rows) and return
    ``(dispatch_ids, runs, plans)``, oldest first, after what an earlier draw left
    undrawn (``undrawn``; not with *title* or *plan*): the dispatch ids of rows that are
    neither a Swarm Run's child nor a plan's package, ``(run_id, since)`` for children
    whose run nothing claimed yet, and ``(plan_id, since, [(wp, dispatch_id), …])`` for
    each plan whose packages' rows were found (each plan once, in the order its first
    row was sent)."""
    if not session_id:
        return [], [], []
    lo, stop = since - SKEW_S, since - SKEW_S - _REORDER_S
    with _LOCK:
        rows = _BY_SESSION.get(session_id)
        if not rows:
            return [], [], []
        ids: list[str] = []
        runs: list[tuple[str, float]] = []
        plans: list[PlanClaim] = []
        if title is None and plan is None and session_id in _UNDRAWN:
            ids, runs, plans = _UNDRAWN.pop(session_id)
        claimed = _CLAIMED.setdefault(session_id, set())
        found: list[_Row] = []
        for r in reversed(rows):
            if r.sent_at < stop:
                break
            if (lo <= r.sent_at <= until and r.dispatch_id not in claimed
                    and (title is None or r.title == title) and (plan is None or r.plan == plan)):
                found.append(r)
        found.reverse()                       # append order, kept by the stable sort
        of_plan: dict[str, list[tuple[str, str]]] = {}
        for r in sorted(found, key=lambda r: r.sent_at):
            claimed.add(r.dispatch_id)
            if r.plan is not None:
                if r.plan not in of_plan:
                    of_plan[r.plan] = []
                    plans.append((r.plan, since, of_plan[r.plan]))
                of_plan[r.plan].append((r.wp or "", r.dispatch_id))
            elif r.parent_run is None:
                ids.append(r.dispatch_id)
            elif r.parent_run not in claimed:
                claimed.add(r.parent_run)
                runs.append((r.parent_run, since))
        return ids, runs, plans


def mark(session_id: Optional[str], key: Optional[str]) -> bool:
    """Claim *key* (a dispatch id or a run id) for the session: True when it was not
    claimed yet (the card may be drawn), False when a card for it exists."""
    if not session_id or not key:
        return True
    with _LOCK:
        claimed = _CLAIMED.setdefault(session_id, set())
        if key in claimed:
            return False
        claimed.add(key)
        return True


def undrawn(session_id: Optional[str], dispatch_ids: list[str], runs: list[tuple[str, float]],
            plans: Optional[list[PlanClaim]] = None) -> None:
    """Keep what a ``claim`` returned but could not be drawn: still claimed (no other
    call draws it), returned first by the session's next ``claim``."""
    if not session_id or not (dispatch_ids or runs or plans):
        return
    with _LOCK:
        ids, rs, ps = _UNDRAWN.get(session_id, ([], [], []))
        _UNDRAWN[session_id] = (list(dispatch_ids) + ids, list(runs) + rs, list(plans or []) + ps)


def _reset() -> None:
    """Forget everything (tests)."""
    with _LOCK:
        _BY_SESSION.clear()
        _CLAIMED.clear()
        _UNDRAWN.clear()
