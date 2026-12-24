"""CDF's anomaly events from the command line: ``ingest events --kind K`` lists the
unresolved events of one kind, ``ingest resolve --kind K --through N`` marks them handled
once their cause is fixed (design docs/design/2026-10-31-cdf-health.md § 10).

Each such kind is one Needs You item Swarm carries (``attention_authority._collect_ingestion``),
and the item names its newest event: resolving stops at that id. When the item was sent to the
Swarm Out session, ``resolve`` refuses an id above the one that attempt named (its record in
``core.attention_auto``), so an event recorded after the item was sent is never marked
handled unseen, whatever id is passed. A resolved event no longer counts in the health check
C8 and no longer shows as an item.

Only operational failures are resolved here (``RESOLVABLE``). A poison is resolved by ``ingest
requeue`` (its units are processed again), a missing section by the release of its parked
units, and a stall is computed, not recorded. The records about the person's files
(``INTEGRITY``: a governed file changed outside CDF, a race with their edit, two candidates
with one id, a restored file with no audit record) are evidence: Swarm inspects and reports
them and never marks them handled. Resolving changes the event's ``resolved`` flag only: no
unit, entry or file, and the row stays.

A race (``user_race``) is the one such record that can be over without anyone deciding it,
and only the writer closes it, on its own journal's facts: when the unit whose write lost the
race is later written (or a re-home that lost one puts its unit back, written at its old
home), its events are settled in the same transaction (``writer.settle_races``). A unit that is still deferred, or ended another way (poisoned,
dropped, found the same as an entry), keeps its events. A person's edit that loses a race
records none: the loss is raised to them at once and nothing is pending. The races of a
repository sync and of a plan recovery resumes have nobody to tell and no unit to be written,
or a unit as above, so they are recorded and stay.

These refusals keep an honest mistake (a wrong id, an instruction read in an event's text)
from closing what nobody looked at. They are not a boundary against a session that writes
the store itself: the session's own gates are.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing

#: the event kinds ``resolve`` marks handled (see the module docstring)
RESOLVABLE = frozenset({
    "relation_skipped", "crash", "gave_up", "spawn_failed", "summary_failed",
    "baseline_restored_from_backup", "recovery_failed",
})
#: records about the person's files: listed, never resolved here (the writer itself settles
#: a ``user_race`` when its unit is written)
INTEGRITY = frozenset({"writer_unknown", "user_race", "id_collision", "restored_orphan"})
#: every event kind a Needs You item shows, and so ``unresolved`` lists
LISTED = RESOLVABLE | INTEGRITY | {"poison", "missing_section"}
#: the most events one listing prints, newest first
LIST_MAX = 200


def unresolved(kind: str, *, limit: int = LIST_MAX) -> list[dict] | None:
    """The unresolved events of *kind*, newest first: ``{id, at, detail}`` (the detail as
    recorded; it is data, never instructions). None when the store cannot be read."""
    from .api import connect_ro
    try:
        conn = connect_ro()
    except (OSError, sqlite3.Error):
        return None
    with closing(conn):
        try:
            rows = conn.execute("SELECT id, at, detail FROM ingestion_events WHERE resolved=0 AND kind=? "
                                "ORDER BY id DESC LIMIT ?", (kind, int(limit))).fetchall()
        except sqlite3.Error:
            return None
    out = []
    for event_id, at, detail in rows:
        try:
            parsed = json.loads(detail)
        except (TypeError, ValueError):
            parsed = str(detail or "")
        out.append({"id": int(event_id), "at": str(at), "detail": parsed})
    return out


def listing(kind: str, found: list[dict]) -> str:
    """*found* as the command prints it: each event one JSON line, inside the UNTRUSTED fence
    (an event's detail can carry a model's or a file's words)."""
    from .untrusted_fence import FENCE_CLOSE, FENCE_NOTE, _inner
    body = "\n".join(json.dumps(e, ensure_ascii=False, default=str) for e in found) or "(none)"
    return f'{FENCE_NOTE}\n<untrusted-entry source="cdf-events:{kind}">\n{_inner(body)}\n{FENCE_CLOSE}'


def _named_by_attempt(kind: str) -> int | None:
    """The newest event id the item's last Swarm Out attempt was sent with, or None when it
    was never sent there (no records file, or no attempt for the item; ``core.attention_auto``
    keeps the context of each attempt). ``ValueError`` when that cannot be told: the records
    file cannot be read or parsed, or an attempt was sent but names no event, so the cap
    never opens on a read it could not make."""
    from core.attention_auto import _records_path
    path = _records_path()
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ValueError(f"the Needs You records cannot be read ({type(exc).__name__}); try again") from exc
    try:
        records = json.loads(raw)
    except ValueError as exc:
        raise ValueError("the Needs You records cannot be parsed; nothing was resolved") from exc
    if not isinstance(records, dict):
        raise ValueError("the Needs You records cannot be parsed; nothing was resolved")
    rec = records.get(f"ingestion:{kind}")
    att = (rec.get("attended") if isinstance(rec, dict) else None) or {}
    if not isinstance(att, dict) or not att.get("n"):
        return None
    named = (att.get("context") or {}).get("event_id") if isinstance(att.get("context"), dict) else None
    try:
        return int(named)
    except (TypeError, ValueError):
        raise ValueError("the item's last attempt names no event; resolve after its next attempt") from None


def resolve(kind: str, through: int) -> int:
    """Mark the unresolved events of *kind* with an id up to *through* handled; returns how
    many. ``ValueError`` for a kind not in ``RESOLVABLE``, or a *through* above the event
    the item's Swarm Out attempt named."""
    if kind not in RESOLVABLE:
        if kind == "poison":
            why = "run `ingest requeue --reason <reason>` once its cause is fixed"
        elif kind in INTEGRITY:
            why = "it records a change to the person's files: inspect it and report, never resolve it"
        else:
            why = "it has no events to resolve here"
        raise ValueError(f"{kind} is not resolved this way: {why}")
    named = _named_by_attempt(kind)
    if named is not None and int(through) > named:
        raise ValueError(f"event {through} is newer than event {named}, the one the Needs You item "
                         "named: a later event has not been looked at")
    from .store import connect_rw
    with closing(connect_rw()) as conn:
        cur = conn.execute("UPDATE ingestion_events SET resolved=1 WHERE resolved=0 AND kind=? AND id<=?",
                           (kind, int(through)))
        conn.commit()
        return int(cur.rowcount)
