"""Re-home, once, the lessons about the agent or the world that a project's DDD holds only
because their evidence was taken for external content (design
docs/design/2026-12-18-cdf-provenance-at-source.md §4.4).

A unit about the agent or the world (scope ``agent`` / ``world``) that an every-turn file did
not admit goes to the General Brain, read in every project, unless it is ``cited_external``
(``pipeline_v2._home``). Until that was decided in one place, every tool result counted as
external content, the session's own git, test and CI output included, so most such units
went into the DDD of the project they came in through, read only while that project is the
active one. Judged now by the one resolve (``pipeline_v2._resolved``), such a unit belongs to
the General Brain. ``rehome`` moves each one there:

1. Due: a unit written to a project's DDD (``destination.store`` DDD) that the router moved
   out of the store its producer declared (``destination.rerouted_from``), whose scope is in
   ``pipeline_v2.GENERAL_SUBJECTS``, that is not ``cited_external`` now, whose recorded basis
   (``unit_basis``) is not ``external``, whose entry is still in force in the file it was
   written to, learned in a Brain that binds no internal repository
   (``pipeline_v2.internal_brain``: the General Brain reaches every Hive), and that has no
   ``unit_rehome`` row yet. A unit that is none of these, or whose new home already holds
   its text (``relations_v2.restated``), is recorded as staying (``left`` with its reason)
   and never judged again; one that cannot be told now (a store or file that cannot be
   read) is recorded nothing and judged at the next pass (``remaining`` counts it).
2. Write: the writer writes it at its General Brain home (``contracts_v2.route_general``
   under its subject, ``rerouted_from`` kept) under the same cand identity
   (``writer.apply_unit``), its recorded basis unchanged; the write plan of its first write
   is kept under its op id with ``#moved-from:<time>``. A write that does not finish puts the
   unit back as it was (its old decision, destination and plan).
3. Withdraw: the claim support and the relations naming the old block are moved to the new
   one, and the old block is withdrawn (``governed_edit.withdraw``, status ``moved``: no
   withdrawal a restatement is refused for, ``withdrawn.MOVED``). A withdrawal a concurrent
   edit made stale is tried again at the next pass (the unit's row stays ``writing``).
4. Record: the ``unit_rehome`` row (``moved``), and an ``ingestion_events`` row
   ``unit_rehomed`` {unit_id, from, to}.

Each unit is moved at most once: a unit with a ``moved`` or ``left`` row is never judged
again, except one left for where its evidence came from (``cited_external``,
``basis_external``) under an earlier rule than ``provenance.ORIGIN_RULE`` (each row records
the rule it was judged by), which is judged once more under the rule in force. ``provenance_backlog`` runs it from the daily maintenance after a verified backup;
``python -m core.ingestion.rehome --dry-run`` prints the plan and writes nothing.

Public: ``rehome``, ``remaining``, ``main``, ``ensure_table``, ``EVENT``, ``PER_PASS``.
"""
from __future__ import annotations

import argparse
import json
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

TABLE_DDL = """
CREATE TABLE IF NOT EXISTS unit_rehome (
  unit_id TEXT PRIMARY KEY,
  from_path TEXT NOT NULL,
  from_anchor TEXT,
  to_path TEXT,
  state TEXT NOT NULL CHECK (state IN ('writing','moved','left')),
  reason TEXT NOT NULL,
  at TEXT NOT NULL,
  rule TEXT
);
"""
EVENT = "unit_rehomed"
ACTOR = "cdf:rehome"
PER_PASS = 200
MOVED_FROM = "#moved-from:"
#: the reasons a unit was left where it is because of where its evidence came from: under
#: an earlier rule (``provenance.ORIGIN_RULE``) such a unit is judged once more
_ORIGIN_LEFT = ("cited_external", "basis_external")

_SELECT = """
SELECT u.unit_id AS unit_id, u.decision AS rehome_decision, u.destination AS rehome_destination,
       i.payload AS payload, i.envelope AS envelope, i.evidence_root_ids AS evidence_root_ids,
       i.created_at AS created_at,
       (SELECT w.target_path FROM ingestion_writes w WHERE w.op_id = 'ingestion:' || u.unit_id
          AND w.step = 'done') AS written_path,
       (SELECT b.basis FROM unit_basis b WHERE b.unit_id = u.unit_id) AS recorded_basis
FROM ingestion_units u JOIN ingestion_inbox i ON i.id = u.candidate_id
WHERE u.state = 'written'
  AND CASE WHEN json_valid(u.destination) THEN json_extract(u.destination, '$.store') END = 'DDD'
  AND CASE WHEN json_valid(u.destination) THEN json_extract(u.destination, '$.rerouted_from') END
      IS NOT NULL
  AND u.unit_id NOT IN (SELECT unit_id FROM unit_rehome WHERE NOT (state = 'left'
      AND reason IN (""" + ",".join(f"'{r}'" for r in _ORIGIN_LEFT) + """) AND COALESCE({rule}, '') <> ?))
  {cutoff}
ORDER BY u.unit_id
"""


def ensure_table(conn: sqlite3.Connection) -> None:
    conn.executescript(TABLE_DDL)
    if not _has_rule(conn):                 # a table made before rows recorded their rule
        try:
            conn.execute("ALTER TABLE unit_rehome ADD COLUMN rule TEXT")
            conn.commit()
        except sqlite3.OperationalError:
            if not _has_rule(conn):         # not another pass adding it at the same time
                raise


def _has_rule(conn: sqlite3.Connection) -> bool:
    return any(r[1] == "rule" for r in conn.execute("PRAGMA table_info(unit_rehome)"))


def _table(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                        (name,)).fetchone() is not None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(value: Any, default: Any) -> Any:
    try:
        return json.loads(value) if isinstance(value, str) else (value if value is not None else default)
    except (TypeError, ValueError):
        return default


def _rows(conn: sqlite3.Connection, before: str | None) -> list[dict]:
    """The units due (module doc §1): never recorded, or left for where their evidence
    came from (``_ORIGIN_LEFT``) under an earlier rule than ``provenance.ORIGIN_RULE``."""
    from .provenance import ORIGIN_RULE
    params: list[Any] = []
    if not _table(conn, "unit_rehome"):
        start = _SELECT.index("  AND u.unit_id NOT IN")
        sql = _SELECT[:start] + _SELECT[_SELECT.index("  {cutoff}"):]
        sql = sql.format(cutoff="AND i.created_at < ?" if before else "")
    else:
        # rule: the column, or NULL on a table made before rows recorded it (a dry run)
        sql = _SELECT.format(rule="rule" if _has_rule(conn) else "NULL",
                             cutoff="AND i.created_at < ?" if before else "")
        params.append(ORIGIN_RULE)
    if before:
        params.append(before)
    cur = conn.cursor()
    cur.row_factory = sqlite3.Row
    return [dict(r) for r in cur.execute(sql, params)]


def _plan(row: dict, root: Path) -> dict:
    """What re-homing *row*'s unit would do (module doc §1): ``{unit_id, from,
    from_anchor, to, decision, destination, left}``. ``left``: why it stays where it is
    for good (recorded, never judged again), else None. Raises when that cannot be told
    now (``provenance.OriginUnreadable``, an old file that cannot be read): the unit is
    judged again at the next pass."""
    from . import contracts_v2, pipeline_v2, relations_v2
    from .overrides import _cdf_anchor, in_force
    unit_id = str(row["unit_id"])
    destination = _json(row.get("rehome_destination"), {})
    old_rel = str(row.get("written_path") or destination.get("relative_path") or "")
    plan: dict[str, Any] = {"unit_id": unit_id, "from": old_rel, "from_anchor": None, "to": None,
                            "decision": None, "destination": None, "left": None}
    payload = _json(row.get("payload"), {})
    subject = pipeline_v2.GENERAL_SUBJECTS.get(str((payload or {}).get("scope") or ""))
    if not subject:
        return plan | {"left": "not_agent_or_world"}
    if str(row.get("recorded_basis") or "") == "external":
        return plan | {"left": "basis_external"}
    try:
        unit = contracts_v2.SOURCE_UNIT.validate_python(payload)
    except ValueError:
        return plan | {"left": "unreadable_payload"}
    if not isinstance(unit, contracts_v2.CognitionUnit):
        return plan | {"left": "not_cognition"}
    if pipeline_v2.internal_brain(root, destination.get("project")):
        return plan | {"left": "internal_brain"}      # what an internal Brain learned stays there
    if pipeline_v2._resolved(row).cited_external:    # raises when the stores cannot be read
        return plan | {"left": "cited_external"}
    cand = unit_id[:-len(".unit")] if unit_id.endswith(".unit") else unit_id
    held = in_force(root, old_rel, f"cand:{unit_id}") if old_rel else False
    if held is None:
        raise OSError(f"{old_rel} could not be read")
    old_anchor = _cdf_anchor(root, str(root / old_rel), cand) if held else None
    if old_anchor is None:
        return plan | {"left": "not_in_force"}
    decision = _json(row.get("rehome_decision"), {})
    if not isinstance(decision, dict):
        return plan | {"left": "unreadable_decision"}
    home = contracts_v2.route_general(unit, subject).model_copy(
        update={"rerouted_from": destination.get("rerouted_from")})
    decision = dict(decision, destination=home.model_dump(mode="json"))
    vector = dict(decision.get("version_vector") or {})
    if row.get("recorded_basis"):
        vector["basis"] = str(row["recorded_basis"])    # its basis stays what is recorded
    vector.pop("fold", None)
    decision["version_vector"] = vector
    plan.update(from_anchor=old_anchor, to=home.relative_path, decision=decision, destination=home)
    target = root / home.relative_path
    if target.is_file():
        known = relations_v2._entries_of(target, root)
        if relations_v2.restated(unit.title, unit.what, known, home.relative_path) is not None:
            plan["left"] = "restated_at_home"
    return plan


def _record(conn: sqlite3.Connection, plan: dict, state: str, reason: str) -> None:
    from .provenance import ORIGIN_RULE
    conn.execute(
        "INSERT INTO unit_rehome(unit_id,from_path,from_anchor,to_path,state,reason,at,rule) "
        "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(unit_id) DO UPDATE SET state=excluded.state,"
        "reason=excluded.reason,at=excluded.at,rule=excluded.rule",
        (plan["unit_id"], plan["from"], plan.get("from_anchor"), plan.get("to"), state, reason, _now(),
         ORIGIN_RULE))
    conn.commit()


def _write(conn: sqlite3.Connection, plan: dict, root: Path) -> bool:
    """Step 2: the unit written at its new home (True), or put back as it was (False)."""
    from .provenance import ORIGIN_RULE
    from .writer import apply_unit
    unit_id = plan["unit_id"]
    op_id = f"ingestion:{unit_id}"
    before = conn.execute("SELECT decision,destination,project,reason,attempts,next_attempt_at,"
                          "error_class,owner_epoch FROM ingestion_units WHERE unit_id=?",
                          (unit_id,)).fetchone()
    owner = conn.execute("SELECT epoch FROM ingestion_owner WHERE id=1").fetchone()
    epoch = int(owner[0]) if owner else int(before[7] or 0)
    aside = f"{op_id}{MOVED_FROM}{_now()}"
    destination = plan["destination"]
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("UPDATE ingestion_writes SET op_id=? WHERE op_id=? AND step='done'", (aside, op_id))
        cur = conn.execute(
            "UPDATE ingestion_units SET decision=?,destination=?,project=?,state='writing',"
            "owner_epoch=?,updated_at=? WHERE unit_id=? AND state='written'",
            (json.dumps(plan["decision"], ensure_ascii=False),
             json.dumps(destination.model_dump(mode="json"), ensure_ascii=False, sort_keys=True),
             destination.project, epoch, _now(), unit_id))
        if cur.rowcount != 1:
            conn.execute("ROLLBACK")
            return False
        # a unit left under an earlier rule has its row: it becomes the move's
        conn.execute(
            "INSERT INTO unit_rehome(unit_id,from_path,from_anchor,to_path,state,reason,at,rule) "
            "VALUES(?,?,?,?,'writing','written_at_home',?,?) ON CONFLICT(unit_id) DO UPDATE SET "
            "from_path=excluded.from_path,from_anchor=excluded.from_anchor,to_path=excluded.to_path,"
            "state=excluded.state,reason=excluded.reason,at=excluded.at,rule=excluded.rule",
            (unit_id, plan["from"], plan["from_anchor"], plan["to"], _now(), ORIGIN_RULE))
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    step = None
    try:
        unit_row = conn.execute("SELECT * FROM ingestion_units WHERE unit_id=?", (unit_id,)).fetchone()
        step = apply_unit(plan["decision"], unit_row, conn)
    except Exception:  # noqa: BLE001 -- put back below, tried again at the next pass
        logger.warning("CDF re-home: writing %s at %s failed; put back", unit_id, plan["to"],
                       exc_info=True)
        if conn.in_transaction:
            conn.execute("ROLLBACK")
    if step == "done":
        return True
    # put the unit back as it was: written at its old home, its first plan under its op id
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("DELETE FROM ingestion_writes WHERE op_id=? AND step <> 'done'", (op_id,))
        if conn.execute("SELECT 1 FROM ingestion_writes WHERE op_id=?", (op_id,)).fetchone() is None:
            conn.execute("UPDATE ingestion_writes SET op_id=? WHERE op_id=?", (op_id, aside))
        conn.execute(
            "UPDATE ingestion_units SET decision=?,destination=?,project=?,reason=?,attempts=?,"
            "next_attempt_at=?,error_class=?,owner_epoch=?,state='written',updated_at=? "
            "WHERE unit_id=?", (*before, _now(), unit_id))
        conn.execute("DELETE FROM unit_rehome WHERE unit_id=? AND state='writing'", (unit_id,))
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    logger.info("CDF re-home: %s not written at %s (%s); left where it was, tried next pass",
                unit_id, plan["to"], step)
    return False


def _withdraw_old(conn: sqlite3.Connection, unit_id: str, from_anchor: str, root: Path) -> str:
    """Step 3 for a unit written at its new home: ``moved`` (the old block withdrawn, or
    already gone), or ``pending`` (tried at the next pass)."""
    from . import governed_edit
    from .overrides import in_force
    row = conn.execute("SELECT to_path FROM unit_rehome WHERE unit_id=?", (unit_id,)).fetchone()
    to_path = str(row[0]) if row else ""
    identity = f"cand:{unit_id}"
    if in_force(root, to_path, identity) is not True:
        return "pending"                 # not readable at its new home yet: the old one stays
    old_rel = from_anchor.split("#", 1)[0]
    held = in_force(root, old_rel, identity)
    if held is None:
        return "pending"
    if held:
        from .overrides import _cdf_anchor
        new_anchor = _cdf_anchor(root, str(root / to_path), unit_id[:-len(".unit")]) or ""
        anchor = _cdf_anchor(root, str(root / old_rel), unit_id[:-len(".unit")]) or from_anchor
        if new_anchor:
            # what supported or named the entry follows it to its new place
            conn.execute("UPDATE OR IGNORE claim_support SET claim_anchor=? WHERE claim_anchor=? "
                         "AND inactive=0", (new_anchor, anchor))
            conn.execute("UPDATE OR IGNORE ingestion_relations SET object_anchor=? "
                         "WHERE object_anchor=? AND inactive=0", (new_anchor, anchor))
            conn.commit()
        try:
            governed_edit.withdraw(anchor, f"moved to {to_path}"[:500], actor=ACTOR, status="moved")
        except governed_edit.StaleRevision:
            logger.info("CDF re-home: %s changed meanwhile; its old copy is taken out next pass", old_rel)
            return "pending"
        except Exception:  # noqa: BLE001 -- recorded on the row, tried again next pass
            logger.warning("CDF re-home: taking %s out of %s failed", unit_id, old_rel, exc_info=True)
            return "pending"
    conn.execute("UPDATE unit_rehome SET state='moved',reason='moved',at=? WHERE unit_id=?",
                 (_now(), unit_id))
    conn.execute("INSERT INTO ingestion_events(at,kind,detail) VALUES (?,?,?)",
                 (_now(), EVENT, json.dumps({"unit_id": unit_id, "from": old_rel, "to": to_path},
                                            ensure_ascii=False, sort_keys=True)))
    conn.commit()
    return "moved"


def rehome(conn: sqlite3.Connection, workspace_root: Path | str, *, dry_run: bool = False,
           limit: int | None = PER_PASS, before: str | None = None) -> dict[str, Any]:
    """One pass (module doc) over at most *limit* due units (None: all) of the candidates
    that arrived *before* (ISO time; None: any), and every unit written at its new home whose
    old copy is still to be taken out. *dry_run*: plan and report only. Returns
    ``{judged, moved, left, pending, untold, units}`` (``judged``: units to move;
    ``left``: units recorded as staying; ``untold``: units that could not be told now;
    ``units``: one plan per unit to move)."""
    root = Path(workspace_root)
    out: dict[str, Any] = {"judged": 0, "moved": 0, "left": 0, "pending": 0, "untold": 0,
                           "units": []}
    if not _table(conn, "ingestion_units"):
        return out
    if not dry_run:
        ensure_table(conn)
        for unit_id, from_anchor in conn.execute(
                "SELECT unit_id, from_anchor FROM unit_rehome WHERE state='writing'").fetchall():
            done = _withdraw_old(conn, str(unit_id), str(from_anchor or ""), root)
            out["moved" if done == "moved" else "pending"] += 1
    for row in _rows(conn, before):
        if limit is not None and out["judged"] >= limit:
            break
        try:
            plan = _plan(row, root)
        except Exception:  # noqa: BLE001 -- not told now: judged again at the next pass
            logger.warning("CDF re-home: %s could not be judged now", row.get("unit_id"), exc_info=True)
            out["untold"] += 1
            continue
        if plan["left"]:
            out["left"] += 1
            if not dry_run:
                _record(conn, plan, "left", plan["left"])
            continue
        out["judged"] += 1
        out["units"].append({k: plan[k] for k in ("unit_id", "from", "to")})
        if dry_run:
            continue
        if not _write(conn, plan, root):
            out["pending"] += 1
            continue
        done = _withdraw_old(conn, plan["unit_id"], plan["from_anchor"], root)
        out["moved" if done == "moved" else "pending"] += 1
    if out["judged"] or out["pending"] or out["moved"] or out["untold"]:
        logger.info("CDF re-home: %s", {k: out[k] for k in ("judged", "moved", "left", "pending", "untold")})
    return out


def remaining(conn: sqlite3.Connection, before: str | None = None) -> int:
    """How many units are still to be told or moved: due and never recorded, or written
    at their new home with the old copy still to be taken out. 0: the backlog is done."""
    if not _table(conn, "ingestion_units"):
        return 0
    writing = (conn.execute("SELECT COUNT(*) FROM unit_rehome WHERE state='writing'").fetchone()[0]
               if _table(conn, "unit_rehome") else 0)
    return len(_rows(conn, before)) + int(writing)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m core.ingestion.rehome",
        description="Move, once per entry, the lessons about the agent or the world that a "
                    "project's DDD holds only because their evidence was taken for external "
                    "content, to the General Brain.")
    parser.add_argument("--dry-run", action="store_true", help="print the plan and write nothing")
    parser.add_argument("--limit", type=int, default=None, help="at most this many units (default: all)")
    parser.add_argument("--before", default=None,
                        help="only units whose candidate arrived before this ISO time")
    args = parser.parse_args(argv)
    from config import get_swarmws
    from .store import connect_ro, connect_rw
    conn = connect_ro() if args.dry_run else connect_rw()
    try:
        result = rehome(conn, Path(get_swarmws()), dry_run=args.dry_run, limit=args.limit,
                        before=args.before)
    finally:
        conn.close()
    for unit in result["units"]:
        print(json.dumps(unit, ensure_ascii=False, sort_keys=True))
    verb = "would move" if args.dry_run else "moved"
    print(f"{verb} {result['judged'] if args.dry_run else result['moved']}; {result['left']} stay; "
          f"{result['pending']} pending; {result['untold']} judged again next pass")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
