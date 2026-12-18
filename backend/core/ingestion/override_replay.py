"""Replay the override declarations CDF did not judge by the rule in force, once per unit.

Two backlogs, judged the same way:
- ``provenance``: the declarations refused for where the unit's evidence came from before
  that was decided in one place (``ResolvedEvidence.cited_origin``, design
  2026-12-18-cdf-provenance-at-source): ``cited_external``, the earliest rule's reason (every
  declaration of a unit whose cited evidence held an external-trust root, and every tool
  result is external trust, the session's own git, tests and CI included), and
  ``third_party`` / ``origin_unknown``, which each reader then judged on its own. A unit
  written or found the same as an entry is judged once more by the one resolve; a unit the
  earlier replay judged is judged again once (``REPLAYED_KEY`` records the ``rule`` a
  replay applied, ``provenance.ORIGIN_RULE``): one replayed before rules were recorded,
  and one whose refusal under an earlier rule was ``origin_unknown`` (a bound
  repository's commit the person or Swarm made was of unknown origin before
  ``commit_origin``).
- ``same_unchecked``: a cognition unit found the same as an existing entry (reinforced, or
  rejected ``already_exists``) returned before its declared overrides were checked, so they
  were dropped with nothing recorded (neither ``overrides`` nor ``override_refused``). The
  units that carry a declaration (a payload with ``overrides``, which exists only since the
  override mechanism does) and record nothing about it are judged now.
- ``event_unchecked``: an event that was a later step of an event already recorded (or
  declared the same as one) was rejected ``already_exists`` with nothing recorded about the
  earlier events of its own session it declared it replaces
  (``overrides.check_session_own``), which under the old trust rule were refused
  ``cited_external``: TIMELINE kept several events for one thing. Such an event is judged
  again whole, by ``pipeline_v2.run_unit_v2`` (for an event it asks no model and writes
  nothing). When it is now written (its session-own overrides admitted), the unit is put
  back in the queue, so the worker judges and writes it as the live path does and
  ``overrides.apply`` retires the earlier events after the write; otherwise what refused
  its declarations is recorded on its decision (``override_refused``; ``event_not_written``
  when it is rejected before they are checked), so health check C11 counts it.
Every install has these backlogs.

The provenance backlog (``provenance_backlog``, from the daily maintenance, once, after a
verified backup) runs ``replay``: for each such unit not replayed yet, it judges those
declarations again with the same check the pipeline runs
(``pipeline_v2._check_overrides``; for a unit found the same as an entry,
``pipeline_v2._check_same_overrides``, which judges the floor where its statement lives,
that entry's file, and refuses that entry itself ``same_entry``), the unit's own recorded
evidence envelope, its recorded destination and basis, the project its source fixed. Targets it now admits join the unit's ``version_vector.overrides`` and are
retired by ``overrides.apply`` (withdrawn as ``overridden``, recorded in
``ingestion_events``); a declaration still refused keeps its new reason (``third_party``,
``origin_unknown``, ``not_found`` for a target rewritten or already withdrawn, ...). The
unit is marked replayed (``REPLAYED_KEY``), so it never runs again. A target resting on the
person's words still passes the isolated user check before it is retired, as in the
pipeline.

Three things make a late judgment safe where the pipeline's, made right after the decision,
needs none of them:
- the entry holding the unit's statement must still be in force: the unit's own entry in
  the file it was written to, or, for a unit found the same as an entry, that entry. One
  the person withdrew (or that a later unit overrode) retires nothing; the unit is marked
  replayed with reason ``unit_not_in_force`` (a file that could not be read is not told:
  ``store_unreadable``);
- a judgment that could not be told (``origin_unknown``: also what a busy or unreadable
  store gives; ``store_unreadable``) is not final until ``MAX_TRIES`` passes saw it: the
  unit keeps what it recorded and is judged again at the next pass;
- a pass judges at most ``PER_PASS`` units (the startup pass runs before the run lane, and
  a target resting on the person's words costs a model call), the rest the next pass.

``python -m core.ingestion.override_replay --dry-run`` prints what a pass would retire and
writes nothing (no decision, no event, no file, no unit put back in the queue; the user
check is not asked: such targets are listed as ``ask_user``; an event that would be written
is listed with ``write``). Without ``--dry-run`` it runs the pass now.

Public: ``replay``, ``main``, ``REPLAYED_KEY``, ``REPLAYED_EVENT``, ``LEGACY_REASON``,
``PROVENANCE_REASONS``, ``RULE``, ``SAME_UNCHECKED``, ``EVENT_UNCHECKED``, ``unchecked_refs``,
``remaining``.
"""
from __future__ import annotations

import argparse
import json
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .provenance import ORIGIN_RULE

logger = logging.getLogger(__name__)

LEGACY_REASON = "cited_external"
#: the refusal reasons a provenance replay judges again (``LEGACY_REASON`` and the two of
#: ``overrides.ORIGIN_REFUSALS``)
PROVENANCE_REASONS = frozenset({LEGACY_REASON, "third_party", "origin_unknown"})
PROVENANCE = "provenance"
#: the rule a replay applied, recorded in ``REPLAYED_KEY`` (the one resolve's,
#: ``provenance.ORIGIN_RULE``): a unit replayed before rules were recorded (no ``rule``) is
#: judged once more for its provenance refusals; one replayed under an earlier rule, once
#: more for a refusal whose origin that rule could not tell (``origin_unknown``)
RULE = ORIGIN_RULE
SAME_UNCHECKED = "same_unchecked"
EVENT_UNCHECKED = "event_unchecked"
REPLAYED_KEY = "override_replayed"
REPLAYED_EVENT = "override_replayed"
TRIES_KEY = "override_replay_tries"
MAX_TRIES = 3
PER_PASS = 100
# a refusal that may be a store that could not be read rather than an answer
_UNTOLD = frozenset({"origin_unknown", "store_unreadable"})

_COLUMNS = ("SELECT u.unit_id AS replay_unit_id, u.decision AS replay_decision, "
            "u.destination AS replay_destination, u.state AS replay_state, i.* FROM ingestion_units u "
            "JOIN ingestion_inbox i ON i.id = u.candidate_id WHERE ")
def _due_provenance() -> str:
    from .overrides import SAME_STATES
    return (_COLUMNS + "(u.state = 'written' OR " + SAME_STATES + ") "
            "AND u.decision LIKE '%\"override_refused\"%' AND ("
            + " OR ".join(f"u.decision LIKE '%{reason}%'" for reason in sorted(PROVENANCE_REASONS))
            + ")")


def _due_same() -> str:
    from .overrides import SAME_STATES
    return (_COLUMNS + SAME_STATES + " AND i.payload LIKE '%\"overrides\"%' "
            "AND u.decision NOT LIKE '%\"overrides\"%' AND u.decision NOT LIKE '%\"override_refused\"%'")


def _legacy(vector: dict) -> list[dict]:
    return [r for r in vector.get("override_refused") or []
            if isinstance(r, dict) and r.get("reason") in PROVENANCE_REASONS and r.get("ref")]


def _replayed_by_rule(vector: dict) -> bool:
    """Whether the unit's provenance refusals need no replay under the rule in force
    (``RULE``): a replay under it judged them, or a replay under an earlier rule did and
    left none whose origin could not be told (an answer the rule in force would give
    the same: only what was of unknown origin can have become own work)."""
    done = vector.get(REPLAYED_KEY)
    if not isinstance(done, dict) or not done.get("rule"):
        return False
    if done.get("rule") == RULE:
        return True
    return not any(r.get("reason") == "origin_unknown" for r in _legacy(vector))


def unchecked_refs(payload: Any, vector: Any) -> list[str]:
    """The override declarations of a unit found the same as an entry that its decision
    (*vector*) records nothing about: neither ``overrides`` nor ``override_refused``, not
    replayed. A cognition unit, or an event resolved to an earlier event (its decision names
    it, ``same_anchor``: a later step of it, or declared the same; an event refused because
    its key is already recorded is that event again, whose declarations were judged with
    it). Empty for any other payload or one that declares nothing. Health check C11 counts
    these."""
    if not isinstance(vector, dict) or REPLAYED_KEY in vector:
        return []
    if vector.get("overrides") or vector.get("override_refused"):
        return []
    try:
        value = json.loads(payload or "{}") if isinstance(payload, str) else payload
    except (TypeError, ValueError):
        return []
    if not isinstance(value, dict):
        return []
    if not (value.get("kind") == "cognition"
            or (value.get("kind") == "event" and vector.get("same_anchor"))):
        return []
    refs = value.get("overrides") or []
    return list(dict.fromkeys(str(r) for r in refs if r)) if isinstance(refs, list) else []


def _payload_kind(payload: Any) -> str | None:
    try:
        value = json.loads(payload or "{}") if isinstance(payload, str) else payload
    except (TypeError, ValueError):
        return None
    return str(value.get("kind")) if isinstance(value, dict) else None


def _destination(decision: dict, column: Any):
    from .contracts_v2 import DestinationV2
    value = decision.get("destination")
    if not value and column:
        try:
            value = json.loads(column)
        except (TypeError, ValueError):
            value = None
    if not isinstance(value, dict):
        return None
    try:
        return DestinationV2.model_validate(value)
    except ValueError:
        return None


def _same_entry(root: Path, anchor: str):
    """The ``relations_v2.Entry`` a unit was found the same as, read from its file by its
    identity (its section may have been renamed since); one with no text when it cannot be
    found there (``in_force`` found it, so only a read between the two misses it: no
    declaration then resolves to it, and ``check`` cannot find it as a target either)."""
    from . import relations_v2
    from .writer import folded_entries
    rel = anchor.split("#", 1)[0]
    identity = anchor.rsplit("#", 1)[-1]
    entries = relations_v2._entries_of(root / rel, root) + folded_entries(root, rel)
    found = [e for e in entries if e.anchor.rsplit("#", 1)[-1] == identity]
    if found:
        return found[0]
    return relations_v2.Entry("", anchor, rel, "", "")


def _basis(unit, row: dict, resolved, vector: dict) -> str:
    """What the unit rested on when it was judged: recorded on a written unit; for a unit
    found the same as an entry, the facts of its evidence with the user check it recorded
    (as ``pipeline_v2.run_unit_v2`` derived them)."""
    from dataclasses import replace
    from . import pipeline_v2
    if vector.get("basis"):
        return str(vector["basis"])
    facts = pipeline_v2._facts(unit, row, resolved)
    check = vector.get("user_check")
    if isinstance(check, dict):
        facts = replace(facts, confirmed=bool(check.get("holds")))
        if not check.get("holds"):
            facts = replace(facts, user_words=False)
    return facts.basis


def _judge(row: dict, decision: dict, refs: list[str], root: Path, *, ask: bool, same: bool):
    """The ``overrides.Checked`` for *refs* of the unit in *row* (written, or found the same
    as an entry: *same*), judged as the pipeline judges them now; None when the unit cannot
    be read back."""
    from . import pipeline_v2
    from .contracts_v2 import SOURCE_UNIT, CognitionUnit, EventUnit
    from .overrides import Checked, _same_in_force, in_force
    try:
        unit = SOURCE_UNIT.validate_python(json.loads(row.get("payload") or "{}"))
    except ValueError:
        return None
    if not isinstance(unit, CognitionUnit if same else (CognitionUnit, EventUnit)):
        return None
    destination = _destination(decision, row.get("replay_destination"))
    if destination is None:
        return None
    vector = decision.get("version_vector") or {}
    anchor = str(vector.get("same_anchor") or "")
    if same and not anchor:
        return None
    live = (_same_in_force(root, anchor) if same
            else in_force(root, destination.relative_path, f"cand:{row['unit_id']}"))
    if live is not True:
        why = "unit_not_in_force" if live is False else "store_unreadable"
        return Checked(refused=[{"ref": ref, "reason": why} for ref in refs])
    unit = unit.model_copy(update={"overrides": refs})
    projects = pipeline_v2._unit_projects(unit, row, root)
    resolved = pipeline_v2._resolved(row)
    if same:
        return pipeline_v2._check_same_overrides(
            unit, row, root, destination, projects.corpus_project, resolved, projects.home,
            basis=_basis(unit, row, resolved, vector), same=_same_entry(root, anchor), ask=ask)
    checked = pipeline_v2._check_overrides(unit, row, root, destination, projects.corpus_project,
                                           resolved, projects.home, basis=vector.get("basis"))
    if checked is not None and checked.ask_user and ask:
        pipeline_v2._ask_user_about_targets(checked, unit, row)
    return checked


def _due(conn: sqlite3.Connection, before: str | None = None):
    """``(row, decision text, decision, kind, refs, legacy refusals)`` of every unit due,
    the provenance refusals first. *before*: only units whose candidate arrived before it
    (ISO time; the backlog's cutoff: a unit judged since by the one resolve is no backlog)."""
    cur = conn.cursor()
    cur.row_factory = sqlite3.Row
    cutoff = " AND i.created_at < ?" if before else ""
    params = (before,) if before else ()
    for kind, rows in ((PROVENANCE, cur.execute(_due_provenance() + cutoff, params).fetchall()),
                       (SAME_UNCHECKED, cur.execute(_due_same() + cutoff, params).fetchall())):
        for raw in rows:
            row = dict(raw)
            text = row["replay_decision"]
            try:
                decision = json.loads(text or "{}")
            except (TypeError, ValueError):
                continue
            vector = decision.get("version_vector")
            if not isinstance(vector, dict):
                continue
            if kind == PROVENANCE:
                if _replayed_by_rule(vector):
                    continue
                legacy = _legacy(vector)
                refs = list(dict.fromkeys(str(r["ref"]) for r in legacy))
                if refs and str(row["replay_state"]) != "written":
                    if _payload_kind(row.get("payload")) == "event":
                        yield row, text, decision, EVENT_UNCHECKED, refs, legacy
                        continue
                    if not vector.get("same_anchor"):
                        continue           # found the same as nothing it names: not judged here
            else:
                if REPLAYED_KEY in vector:
                    continue
                legacy, refs = [], unchecked_refs(row.get("payload"), vector)
                if refs and _payload_kind(row.get("payload")) == "event":
                    yield row, text, decision, EVENT_UNCHECKED, refs, legacy
                    continue
            if refs:
                yield row, text, decision, kind, refs, legacy


def remaining(conn: sqlite3.Connection, before: str | None = None) -> int:
    """How many units are still due (``_due``): judged not at all yet, or not finally (an
    answer that could not be told, a judgment that failed). 0: the backlog is done."""
    return sum(1 for _ in _due(conn, before))


def replay(conn: sqlite3.Connection, workspace_root: Path | str, *,
           dry_run: bool = False, limit: int | None = PER_PASS,
           before: str | None = None) -> list[dict]:
    """Judge again the provenance refusals of the units written or found the same as an
    entry, and the unchecked declarations of the units found the same as an entry and of
    the events resolved to an earlier event, not yet replayed, at most *limit* units (None:
    all), of the candidates that arrived *before* (None: any) (module doc); return one plan
    per unit judged: ``{unit_id, replayed, retire, refused, ask_user, final}`` (an event
    also ``write``: whether it is now written). *dry_run*: judge and report only."""
    root = Path(workspace_root)
    plans: list[dict] = []
    for row, old_text, decision, kind, refs, legacy in list(_due(conn, before)):
        if limit is not None and len(plans) >= limit:
            break
        unit_id = str(row["replay_unit_id"])
        state = str(row["replay_state"])
        vector = decision["version_vector"]
        row.update(unit_id=unit_id)
        if kind == EVENT_UNCHECKED:
            plan = _replay_event(conn, row, state, old_text, decision, refs, root, dry_run=dry_run)
            if plan is not None:
                plans.append(plan)
            continue
        same = kind == SAME_UNCHECKED or state != "written"
        try:
            checked = _judge(row, decision, refs, root, ask=not dry_run, same=same)
        except Exception:  # noqa: BLE001 -- one unit's failure is its own; tried again next day
            logger.warning("CDF override replay: judging %s failed; tried again next day", unit_id,
                           exc_info=True)
            continue
        if checked is None:
            # its payload, destination or the entry it was the same as cannot be read back:
            # nothing can judge it, now or later; what it recorded stays, marked replayed
            logger.info("CDF override replay: %s cannot be read back; left as it is", unit_id)
            if not dry_run:
                vector[REPLAYED_KEY] = {"at": datetime.now(timezone.utc).isoformat(), "retired": 0,
                                        "refused": 0, "replayed": kind, "rule": RULE,
                                        "unreadable": True}
                decision["version_vector"] = vector
                if _swap(conn, unit_id, state, old_text, decision):
                    conn.commit()
            continue
        held = list(vector.get("overrides") or [])
        retire = [a for a in checked.targets if a not in held]
        tries = int(vector.get(TRIES_KEY) or 0) + 1
        final = tries >= MAX_TRIES or not any(r.get("reason") in _UNTOLD for r in checked.refused)
        plan = {"unit_id": unit_id, "replayed": kind, "retire": retire if final else [],
                "refused": [dict(r) for r in checked.refused],
                "ask_user": [a for a, _text in checked.ask_user], "final": final}
        plans.append(plan)
        if dry_run:
            continue
        if not final:
            # not told yet: what the unit recorded stays as it was, judged again next pass
            vector[TRIES_KEY] = tries
            decision["version_vector"] = vector
            if _swap(conn, unit_id, state, old_text, decision):
                conn.commit()
            continue
        kept = [r for r in vector.get("override_refused") or [] if r not in legacy]
        vector["overrides"] = held + retire
        if not vector["overrides"]:
            vector.pop("overrides")
        vector["override_refused"] = kept + list(checked.refused)
        if not vector["override_refused"]:
            vector.pop("override_refused")
        at = datetime.now(timezone.utc).isoformat()
        vector[REPLAYED_KEY] = {"at": at, "retired": len(retire), "refused": len(checked.refused),
                                "tries": tries, "replayed": kind, "rule": RULE}
        vector.pop(TRIES_KEY, None)
        decision["version_vector"] = vector
        if not _swap(conn, unit_id, state, old_text, decision):
            continue
        detail = json.dumps({"unit_id": unit_id, "replayed": kind, "retire": retire,
                             "refused": [r.get("reason") for r in checked.refused]},
                            ensure_ascii=False, sort_keys=True)
        conn.execute("INSERT INTO ingestion_events(at,kind,detail) VALUES (?,?,?)",
                     (at, REPLAYED_EVENT, detail))
        conn.commit()
        if retire:
            from .overrides import apply
            apply(conn, unit_id)
    if plans and not dry_run:
        logger.info("CDF override replay: %d units judged again, %d entries to retire",
                    len(plans), sum(len(p["retire"]) for p in plans))
    return plans


def _replay_event(conn: sqlite3.Connection, row: dict, state: str, old_text: str, decision: dict,
                  refs: list[str], root: Path, *, dry_run: bool) -> dict | None:
    """``event_unchecked`` (module doc): judge the event unit in *row* again whole with the
    pipeline's rules; when it is now written, put it back in the queue for the worker to
    write and retire what it replaces, else record what refused its declarations. The plan,
    or None when the unit cannot be judged (tried again next pass)."""
    from . import pipeline_v2
    unit_id = str(row["unit_id"])
    vector = decision["version_vector"]
    try:
        judged = pipeline_v2.run_unit_v2(row, root)
    except Exception:  # noqa: BLE001 -- one unit's failure is its own; tried again next day
        logger.warning("CDF override replay: judging event %s failed; tried again next day",
                       unit_id, exc_info=True)
        return None
    now = judged.version_vector
    write = judged.decision == "write"
    refused = [] if write else [dict(r) for r in now.get("override_refused") or []]
    if not write and not refused:
        # deferred (judged again at the next pass) or, from an older judgment, nothing
        # recorded: an unwritten event retires nothing
        refused = [{"ref": ref, "reason": pipeline_v2.EVENT_NOT_WRITTEN} for ref in refs]
    tries = int(vector.get(TRIES_KEY) or 0) + 1
    untold = judged.decision == "defer" or any(r.get("reason") in _UNTOLD for r in refused)
    final = tries >= MAX_TRIES or not untold
    plan = {"unit_id": unit_id, "replayed": EVENT_UNCHECKED, "write": write and final,
            "retire": list(now.get("overrides") or []) if write and final else [],
            "refused": refused, "ask_user": [], "final": final}
    if dry_run:
        return plan
    at = datetime.now(timezone.utc).isoformat()
    if not final:
        vector[TRIES_KEY] = tries
    else:
        if not write:
            vector["override_refused"] = refused
        vector[REPLAYED_KEY] = {"at": at, "retired": 0, "refused": len(refused), "tries": tries,
                                "replayed": EVENT_UNCHECKED, "requeued": write, "rule": RULE}
        vector.pop(TRIES_KEY, None)
    decision["version_vector"] = vector
    if write and final:
        if not _requeue(conn, unit_id, state, old_text, decision, str(row["id"])):
            return plan
    elif not _swap(conn, unit_id, state, old_text, decision):
        return plan
    if final:
        detail = json.dumps({"unit_id": unit_id, "replayed": EVENT_UNCHECKED, "write": write,
                             "retire": plan["retire"], "refused": [r.get("reason") for r in refused]},
                            ensure_ascii=False, sort_keys=True)
        conn.execute("INSERT INTO ingestion_events(at,kind,detail) VALUES (?,?,?)",
                     (at, REPLAYED_EVENT, detail))
    conn.commit()
    return plan


def _requeue(conn: sqlite3.Connection, unit_id: str, state: str, old_text: str, decision: dict,
             candidate_id: str) -> bool:
    """Put the unit back in the queue (no attempt spent, the current owner's epoch, so the
    worker's claim of it holds), only if it is still in *state* with *old_text*, and
    recompute its candidate so the worker selects it: it is judged and written there as
    any unit is, and what it overrides is retired after its write (``overrides.apply``)."""
    from .worker import reaggregate_candidates
    owner = conn.execute("SELECT epoch FROM ingestion_owner WHERE id=1").fetchone()
    cur = conn.execute(
        "UPDATE ingestion_units SET state='queued',reason=NULL,defer_reason=NULL,attempts=0,"
        "next_attempt_at=NULL,error_class=NULL,error_fingerprint=NULL,owner_epoch=?,updated_at=?,"
        "decision=? WHERE unit_id=? AND state=? AND decision=?",
        (int(owner[0]) if owner else 0, datetime.now(timezone.utc).isoformat(),
         json.dumps(decision, ensure_ascii=False), unit_id, state, old_text))
    if cur.rowcount != 1:
        if conn.in_transaction:
            conn.rollback()
        logger.info("CDF override replay: %s changed meanwhile; replayed at the next pass", unit_id)
        return False
    reaggregate_candidates(conn, [candidate_id])
    return True


def _swap(conn: sqlite3.Connection, unit_id: str, state: str, old_text: str, decision: dict) -> bool:
    """Write *decision* over the unit's, only if it is still in *state* with *old_text*
    (uncommitted)."""
    cur = conn.execute("UPDATE ingestion_units SET decision=? WHERE unit_id=? AND state=? "
                       "AND decision=?", (json.dumps(decision, ensure_ascii=False), unit_id, state,
                                          old_text))
    if cur.rowcount == 1:
        return True
    conn.rollback()
    logger.info("CDF override replay: %s changed meanwhile; replayed at the next pass", unit_id)
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m core.ingestion.override_replay",
        description="Judge again, once per unit, the override declarations refused for "
                    "provenance before it was decided in one place (cited_external, third_party, "
                    "origin_unknown) and those a unit found the same as an entry dropped "
                    "unchecked (same_unchecked).")
    parser.add_argument("--dry-run", action="store_true",
                        help="print what would be retired and write nothing")
    parser.add_argument("--limit", type=int, default=None,
                        help="judge at most this many units (default: all)")
    parser.add_argument("--before", default=None,
                        help="only units whose candidate arrived before this ISO time")
    args = parser.parse_args(argv)
    from config import get_swarmws
    from .store import connect_ro, connect_rw
    conn = connect_ro() if args.dry_run else connect_rw()
    try:
        plans = replay(conn, Path(get_swarmws()), dry_run=args.dry_run, limit=args.limit,
                       before=args.before)
    finally:
        conn.close()
    for plan in plans:
        print(json.dumps(plan, ensure_ascii=False, sort_keys=True))
    retire = sum(len(p["retire"]) for p in plans)
    verb = "would retire" if args.dry_run else "retired"
    print(f"{len(plans)} units judged again; {verb} {retire} entries")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
