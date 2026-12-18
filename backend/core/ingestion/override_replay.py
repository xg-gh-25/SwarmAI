"""Replay the override declarations refused under the earlier trust rule, once per unit.

Until the origin rule (``overrides.check``: a declaration is refused for provenance only
when the unit's cited lineage is third-party or of unknown origin), every declaration of a
unit whose cited evidence held an external-trust root was refused with reason
``cited_external``. Every tool result is registered with external trust, the session's
own (git, tests, the CI of its own commits) included, so nearly every after-session
review about engineering work had its overrides refused, and the Brain kept the old and
the new statement side by side. Every install has that backlog.

The daily maintenance (``worker._maintain``) runs ``replay``: for each written unit whose
decision records a ``cited_external`` refusal and that was not replayed yet, it judges
those declarations again with the same check the pipeline runs (``pipeline_v2.
_check_overrides``, the unit's own recorded evidence envelope, its recorded destination
and basis, the project its source fixed). Targets it now admits join the unit's
``version_vector.overrides`` and are retired by ``overrides.apply`` (withdrawn as
``overridden``, recorded in ``ingestion_events``); a declaration still refused keeps its
new reason (``third_party``, ``origin_unknown``, ``not_found`` for a target rewritten or
already withdrawn, ...). The unit is marked replayed (``REPLAYED_KEY``), so it never runs
again. A target resting on the person's words still passes the isolated user check before
it is retired, as in the pipeline.

Three things make a late judgment safe where the pipeline's, made right after the write,
needs none of them:
- the unit's own entry must still be in force in the file it was written to: a unit the
  person withdrew (or that a later unit overrode) retires nothing, it is marked replayed
  with reason ``unit_not_in_force`` (a file that could not be read is not told:
  ``store_unreadable``);
- a judgment that could not be told (``origin_unknown``: also what a busy or unreadable
  store gives; ``store_unreadable``) is not final until ``MAX_TRIES`` passes saw it: the
  unit keeps its refusal and is judged again at the next pass;
- a pass judges at most ``PER_PASS`` units (the startup pass runs before the run lane, and
  a target resting on the person's words costs a model call), the rest the next pass.

``python -m core.ingestion.override_replay --dry-run`` prints what a pass would retire and
writes nothing (no decision, no event, no file; the user check is not asked: such targets
are listed as ``ask_user``). Without ``--dry-run`` it runs the pass now.

Public: ``replay``, ``main``, ``REPLAYED_KEY``, ``REPLAYED_EVENT``, ``LEGACY_REASON``.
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

LEGACY_REASON = "cited_external"
REPLAYED_KEY = "override_replayed"
REPLAYED_EVENT = "override_replayed"
TRIES_KEY = "override_replay_tries"
MAX_TRIES = 3
PER_PASS = 100
# a refusal that may be a store that could not be read rather than an answer
_UNTOLD = frozenset({"origin_unknown", "store_unreadable"})

_DUE = ("SELECT u.unit_id AS replay_unit_id, u.decision AS replay_decision, "
        "u.destination AS replay_destination, i.* FROM ingestion_units u "
        "JOIN ingestion_inbox i ON i.id = u.candidate_id WHERE u.state = 'written' "
        "AND u.decision LIKE '%\"override_refused\"%' AND u.decision LIKE ?")


def _legacy(vector: dict) -> list[dict]:
    return [r for r in vector.get("override_refused") or []
            if isinstance(r, dict) and r.get("reason") == LEGACY_REASON and r.get("ref")]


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


def _in_force(root: Path, destination, unit_id: str) -> bool | None:
    """Whether the unit's own entry is still in the file it was written to (a block of
    its own, or its fold line in an EVOLUTION class entry): False when the file is gone or
    does not hold it, None when the file could not be read (not told: judged again)."""
    from . import units
    from .writer import folded_identities
    path = root / destination.relative_path
    if not path.is_file():
        return False
    identity = f"cand:{unit_id}"
    try:
        return (any(u.identity == identity for u in units.parse_units(path, root=root))
                or identity in folded_identities(path))
    except (OSError, ValueError):
        return None


def _judge(row: dict, decision: dict, refs: list[str], root: Path, *, ask: bool):
    """The ``overrides.Checked`` for *refs* of the written unit in *row*, judged as the
    pipeline judges them now; None when the unit cannot be read back."""
    from . import pipeline_v2
    from .contracts_v2 import SOURCE_UNIT, CognitionUnit, EventUnit
    try:
        unit = SOURCE_UNIT.validate_python(json.loads(row.get("payload") or "{}"))
    except ValueError:
        return None
    if not isinstance(unit, (CognitionUnit, EventUnit)):
        return None
    destination = _destination(decision, row.get("replay_destination"))
    if destination is None:
        return None
    from .overrides import Checked
    live = _in_force(root, destination, str(row["unit_id"]))
    if live is not True:
        why = "unit_not_in_force" if live is False else "store_unreadable"
        return Checked(refused=[{"ref": ref, "reason": why} for ref in refs])
    unit = unit.model_copy(update={"overrides": refs})
    projects = pipeline_v2._unit_projects(unit, row, root)
    resolved = pipeline_v2._resolved(row)
    basis = (decision.get("version_vector") or {}).get("basis")
    checked = pipeline_v2._check_overrides(unit, row, root, destination, projects.corpus_project,
                                           resolved, projects.home, basis=basis)
    if checked is not None and checked.ask_user and ask:
        pipeline_v2._ask_user_about_targets(checked, unit, row)
    return checked


def replay(conn: sqlite3.Connection, workspace_root: Path | str, *,
           dry_run: bool = False, limit: int | None = PER_PASS) -> list[dict]:
    """Judge again the ``cited_external`` refusals of the written units not yet replayed,
    at most *limit* (None: all) (module doc); return one plan per unit judged:
    ``{unit_id, retire, refused, ask_user, final}``. *dry_run*: judge and report only."""
    root = Path(workspace_root)
    cur = conn.cursor()
    cur.row_factory = sqlite3.Row
    rows = cur.execute(_DUE, (f"%{LEGACY_REASON}%",)).fetchall()
    plans: list[dict] = []
    for raw in rows:
        if limit is not None and len(plans) >= limit:
            break
        row = dict(raw)
        unit_id = str(row["replay_unit_id"])
        old_text = row["replay_decision"]
        try:
            decision = json.loads(old_text or "{}")
        except (TypeError, ValueError):
            continue
        vector = decision.get("version_vector")
        if not isinstance(vector, dict) or REPLAYED_KEY in vector:
            continue
        legacy = _legacy(vector)
        if not legacy:
            continue
        refs = list(dict.fromkeys(str(r["ref"]) for r in legacy))
        row.update(unit_id=unit_id)
        try:
            checked = _judge(row, decision, refs, root, ask=not dry_run)
        except Exception:  # noqa: BLE001 -- one unit's failure is its own; tried again next day
            logger.warning("CDF override replay: judging %s failed; tried again next day", unit_id,
                           exc_info=True)
            continue
        if checked is None:
            logger.info("CDF override replay: %s cannot be read back; left as it is", unit_id)
            continue
        held = list(vector.get("overrides") or [])
        retire = [a for a in checked.targets if a not in held]
        tries = int(vector.get(TRIES_KEY) or 0) + 1
        final = tries >= MAX_TRIES or not any(r.get("reason") in _UNTOLD for r in checked.refused)
        plan = {"unit_id": unit_id, "retire": retire if final else [],
                "refused": [dict(r) for r in checked.refused],
                "ask_user": [a for a, _text in checked.ask_user], "final": final}
        plans.append(plan)
        if dry_run:
            continue
        if not final:
            # not told yet: the refusal stays as it was, judged again at the next pass
            vector[TRIES_KEY] = tries
            decision["version_vector"] = vector
            if _swap(conn, unit_id, old_text, decision):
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
                                "tries": tries}
        vector.pop(TRIES_KEY, None)
        decision["version_vector"] = vector
        if not _swap(conn, unit_id, old_text, decision):
            continue
        detail = json.dumps({"unit_id": unit_id, "retire": retire,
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


def _swap(conn: sqlite3.Connection, unit_id: str, old_text: str, decision: dict) -> bool:
    """Write *decision* over the unit's, only if it is still *old_text* (uncommitted)."""
    cur = conn.execute("UPDATE ingestion_units SET decision=? WHERE unit_id=? AND state='written' "
                       "AND decision=?", (json.dumps(decision, ensure_ascii=False), unit_id, old_text))
    if cur.rowcount == 1:
        return True
    conn.rollback()
    logger.info("CDF override replay: %s changed meanwhile; replayed at the next pass", unit_id)
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m core.ingestion.override_replay",
        description="Judge again the override declarations refused under the earlier trust "
                    "rule (cited_external), once per unit.")
    parser.add_argument("--dry-run", action="store_true",
                        help="print what would be retired and write nothing")
    parser.add_argument("--limit", type=int, default=None,
                        help="judge at most this many units (default: all)")
    args = parser.parse_args(argv)
    from config import get_swarmws
    from .store import connect_ro, connect_rw
    conn = connect_ro() if args.dry_run else connect_rw()
    try:
        plans = replay(conn, Path(get_swarmws()), dry_run=args.dry_run, limit=args.limit)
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
