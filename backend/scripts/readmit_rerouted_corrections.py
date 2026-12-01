"""One-time: re-admit the quoted corrections that were kept out of EVOLUTION and MEMORY
before the person's words were checked (design
docs/design/2026-12-02-correction-loop-gaps.md §3.2, §3.3).

Before 2026-11-24 a correction that quoted the person but also cited the session's tool
output was rerouted from EVOLUTION (``scope: agent``) or MEMORY (``scope: world``) to a
project's DDD or the General Brain without ``user_check`` ever running. The live pipeline
now admits the person's verified words; this script gives each such correction, once, the
decision today's rules give it.

Which units (all read from CDF's own records, never from a file's text):

- written, and the router recorded it moved them out of EVOLUTION or MEMORY
  (``basis_rejudge.rerouted_self``: ``destination.rerouted_from``);
- their decision holds no ``user_check`` conclusion (the check never ran, or did not
  answer: "check failed: …"; a unit it answered is never asked again), and no other
  record answered for them already: a
  ``readmit_rerouted`` event of an earlier run, a ``backfill_b1`` event of the older
  backfill, a ``basis_rejudge`` row whose check denied the entry;
- a cognition ``correction`` whose candidate still exists, with a ``user_quote`` found
  verbatim in a person's message it cites (``pipeline_v2._facts``), and whose copy is
  still in its file.

What it does for each, with ``--apply``:

1. The relation turn of the session review (``s7_review.relation_prompt``, sent in a fresh
   conversation as the review does when its own cannot answer; ``apply_relations``) declares
   whether the correction is the ``same`` as, or ``adds`` to, an entry of the file it is
   declared for (EVOLUTION or MEMORY, its captured corrections and class entries); it is
   never shown its own copy. Only ``same`` / ``adds`` are kept: a re-admission retires
   nothing (no ``overrides``) and is no new occurrence of a mistake (no ``repeats``).
   This is the one step that declares those relations: no other source writes them, and
   ``run_unit_v2`` only checks them.
2. ``pipeline_v2.run_unit_v2`` decides it as a new candidate
   (``cand-<sha256("readmit-rerouted:" + old candidate)[:24]>``) carrying the original
   inbox row: its quote, evidence and envelope. That runs today's rules: the quote check,
   ``user_check`` (the one model call besides the relation turn), the every-turn floor,
   the declared relations (an ``adds`` to a class entry is folded into it).
3. Only when that decision writes to EVOLUTION or MEMORY is it written, by the journaled
   writer (``writer.apply_unit``). Any other decision (the check denies, the same as an
   entry, rerouted again) writes nothing.
4. The outcome is recorded against the old unit (``ingestion_events`` kind
   ``readmit_rerouted``). The DDD / General Brain copy stays where it is: nothing is
   deleted or moved. That copy is no Brain policy (``project_agent_ddd``), whatever it rests
   on, so the lesson's one home every session reads is EVOLUTION / MEMORY.

A call that did not answer (the relation turn failed, ``user_check`` said "check failed:
…", the model unreachable) records nothing: the next run asks again. After
``MAX_UNANSWERED_IN_A_ROW`` of them in a row the run stops. A decision deferred (the
section it goes to is missing) records nothing either and is listed apart: it is decided
once the section is there. Either way the run exits 3: run it again.

Dry run by default: lists what it would re-admit and why each other unit is skipped,
opens the stores read-only and calls no model. ``--apply`` first backs up ``ingestion.db``
(SQLite backup, ``integrity_check`` ok, every table's row count equal), EVOLUTION.md and
MEMORY.md with their archive shards, and the writer's baseline manifest (SHA-256
compared), into ``<data dir>/backups/cdf-readmit-<stamp>/``, checks the backup is there
and opens, and writes nothing when it is not. Running it again changes nothing for a unit
it decided. Run it on the person's machine, with the app running or not.

Usage, from ``backend/``::

    python -m scripts.readmit_rerouted_corrections            # dry run
    python -m scripts.readmit_rerouted_corrections --apply    # back up, then re-admit
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from scripts.cdf_backfill_user_words_timeline import (  # noqa: E402
    B1_EVENT,
    BackupFailed,
    take_backups,
)

READMIT_EVENT = "readmit_rerouted"
#: calls in a row that did not answer before the run stops (the model is unreachable)
MAX_UNANSWERED_IN_A_ROW = 3
_FAILED = "check failed"
__all__ = ["BackupFailed", "plan", "run", "verify_backup"]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(value: Any, default: Any) -> Any:
    try:
        return json.loads(value) if isinstance(value, str) else (value if value is not None else default)
    except (TypeError, ValueError):
        return default


def new_candidate_id(old: str) -> str:
    """The re-admission's candidate for the old candidate *old*: fixed, so a rerun finds it."""
    return "cand-" + hashlib.sha256(f"readmit-rerouted:{old}".encode("utf-8")).hexdigest()[:24]


def _table(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                        (name,)).fetchone() is not None


def _event_units(conn: sqlite3.Connection, kind: str) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for (detail,) in conn.execute("SELECT detail FROM ingestion_events WHERE kind=? ORDER BY id", (kind,)):
        value = _json(detail, {})
        if isinstance(value, dict) and value.get("unit_id"):
            out[str(value["unit_id"])] = value
    return out


def _copy_anchor(destination: dict[str, Any], unit_id: str) -> str:
    return f"{destination.get('relative_path')}#{destination.get('section') or ''}#cand:{unit_id}"


def _anchor_in_file(workspace: Path, anchor: str) -> bool:
    from core.ingestion.units import parse_units
    path = workspace / anchor.split("#", 1)[0]
    if not path.is_file():
        return False
    identity = anchor.rsplit("#", 1)[-1]
    return any(u.identity == identity for u in parse_units(path, root=workspace))


# ── what would be re-admitted (read-only) ────────────────────────────────────

def plan(conn: sqlite3.Connection, workspace: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """``(readmit, skipped)``: every unit rerouted out of EVOLUTION / MEMORY, those this
    run would re-admit and the rest with their ``reason`` (module doc). Read-only: no
    model call, nothing written."""
    from core.ingestion import pipeline_v2
    from core.ingestion.basis_rejudge import rerouted_self
    from core.ingestion.contracts_v2 import SOURCE_UNIT, CognitionUnit
    written = [str(r[0]) for r in conn.execute("SELECT unit_id FROM ingestion_units WHERE state='written'")]
    rerouted = rerouted_self(conn, written)
    done = _event_units(conn, READMIT_EVENT)
    b1 = _event_units(conn, B1_EVENT)
    denied = ({str(r[0]) for r in conn.execute(
        "SELECT unit_id FROM basis_rejudge WHERE reason='user_check_denied'")}
        if _table(conn, "basis_rejudge") else set())
    readmit: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for unit_id in sorted(rerouted):
        candidate_id, destination_raw, decision_raw = conn.execute(
            "SELECT candidate_id, destination, decision FROM ingestion_units WHERE unit_id=?",
            (unit_id,)).fetchone()
        destination = _json(destination_raw, {}) or {}
        item: dict[str, Any] = {"unit_id": unit_id, "candidate_id": candidate_id,
                                "declared_for": destination.get("rerouted_from"),
                                "copy": _copy_anchor(destination, unit_id),
                                "new_candidate": new_candidate_id(str(candidate_id))}

        def skip(reason: str) -> None:
            item["reason"] = reason
            skipped.append(item)
        vector = (_json(decision_raw, {}) or {}).get("version_vector") or {}
        if unit_id in done:
            skip(f"readmitted_before: {done[unit_id].get('outcome')}")
            continue
        if unit_id in b1:
            skip(f"decided_by_backfill_b1: {b1[unit_id].get('outcome')}")
            continue
        new_unit = conn.execute("SELECT state FROM ingestion_units WHERE unit_id=?",
                                (f"{item['new_candidate']}.unit",)).fetchone()
        if new_unit is not None:
            skip(f"readmit_unit_{new_unit[0]}")
            continue
        check = vector.get("user_check") if isinstance(vector, dict) else None
        if check is not None and not (isinstance(check, dict)
                                      and str(check.get("reason") or "").startswith(_FAILED)):
            skip("checked_when_judged")       # answered: a "check failed" is no answer
            continue
        if unit_id in denied:
            skip("denied_by_rejudge")
            continue
        inbox = conn.execute("SELECT * FROM ingestion_inbox WHERE id=?", (candidate_id,)).fetchone()
        if inbox is None:
            skip("record_purged")
            continue
        inbox = dict(inbox)
        item["session"] = str(inbox.get("source_ref") or "")
        try:
            unit = SOURCE_UNIT.validate_python(_json(inbox.get("payload"), {}))
        except Exception:  # noqa: BLE001 -- a payload of an older shape: nothing to decide it with
            skip("payload_unreadable")
            continue
        item["title"] = getattr(unit, "title", "")
        if not (isinstance(unit, CognitionUnit) and unit.type == "correction"):
            skip("not_a_correction")
            continue
        if not unit.user_quote:
            skip("no_user_quote")
            continue
        texts = pipeline_v2.read_user_texts(unit, inbox)
        if texts is None:
            skip("messages_unreadable")
            continue
        facts = pipeline_v2._facts(unit, inbox, pipeline_v2._resolved(inbox), texts=texts)
        if not facts.user_words:
            skip("quote_not_in_the_persons_messages")
            continue
        if not _anchor_in_file(workspace, item["copy"]):
            skip("copy_not_in_its_file")
            continue
        item["reason"] = "verified_quote"
        readmit.append(item)
    return readmit, skipped


# ── the backup ───────────────────────────────────────────────────────────────

def _backup_files(workspace: Path) -> list[Path]:
    from core.ingestion.writer import baseline_path
    context = workspace / ".context"
    shards = sorted(p for pattern in ("EVOLUTION*.md", "MEMORY*.md") for p in context.glob(pattern))
    return [context / "EVOLUTION.md", context / "MEMORY.md", *shards, baseline_path()]


def verify_backup(backup: dict[str, Any], workspace: Path) -> None:
    """Raise BackupFailed unless *backup* is there: every database copy opens with
    ``integrity_check`` ok, every file copy holds the bytes the file holds now."""
    root = Path(str(backup.get("dir") or ""))
    if not backup.get("dir") or not root.is_dir():
        raise BackupFailed(f"backup directory {root} is not there")
    if not backup.get("databases"):
        raise BackupFailed("no database was backed up")
    for db in backup["databases"]:
        path = Path(str(db.get("path") or ""))
        if not path.is_file():
            raise BackupFailed(f"{path} is not there")
        try:
            check = sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True)
            try:
                ok = check.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            finally:
                check.close()
        except sqlite3.Error as exc:
            raise BackupFailed(f"{path}: {exc}") from exc
        if not ok:
            raise BackupFailed(f"{path}: integrity_check failed")
    for rel in backup.get("files") or []:
        copy, original = root / "files" / rel, workspace / rel
        if not copy.is_file():
            raise BackupFailed(f"{copy} is not there")
        if original.is_file() and hashlib.sha256(copy.read_bytes()).digest() != \
                hashlib.sha256(original.read_bytes()).digest():
            raise BackupFailed(f"{copy}: differs from {original}")
    if ".context/EVOLUTION.md" not in set(backup.get("files") or []) and (workspace / ".context/EVOLUTION.md").is_file():
        raise BackupFailed("EVOLUTION.md was not backed up")


# ── one re-admission ─────────────────────────────────────────────────────────

class Unanswered(Exception):
    """A model call that did not answer: nothing is recorded for the unit."""


class Deferred(Exception):
    """Today's decision waits for something in the file (a missing section): nothing is
    recorded, and it is no outage."""


def _record(conn: sqlite3.Connection, detail: dict[str, Any]) -> None:
    conn.execute("INSERT INTO ingestion_events(at,kind,detail,resolved) VALUES (?,?,?,1)",
                 (_now(), READMIT_EVENT, json.dumps(detail, ensure_ascii=False, sort_keys=True)))
    conn.commit()


def _relations(unit: Any, workspace: Path, runner: Callable[..., Any], model: str | None,
               session_id: str) -> Any:
    """*unit* with the ``same`` / ``adds`` the review's relation turn declares against the
    entries of the every-turn file it is declared for (module doc, step 1)."""
    from core.ingestion import contracts_v2, relations_v2
    from core.ingestion.sources import s7_review
    target = contracts_v2.route_unit(unit, None).relative_path
    entries = [e for e in relations_v2.pool(workspace, None) if e.path == target]
    text = relations_v2.unit_text(unit)
    also = relations_v2.candidates(text, relations_v2.corrections(entries), top=s7_review.CORRECTIONS_SHOWN)
    shown = relations_v2.candidates(text, entries, also=also)
    attempt = SimpleNamespace(evidence_range={})
    try:
        answer = s7_review._relations(runner, None, str(workspace), s7_review.relation_prompt([unit], [shown]),
                                      model, attempt, session_id)
    except Exception as exc:  # noqa: BLE001 -- the model unreachable: asked again next run
        raise Unanswered(f"relation turn: {type(exc).__name__}: {exc}"[:300]) from exc
    if answer is None:
        raise Unanswered(f"relation turn failed: {attempt.evidence_range.get('relations_failed')}"[:300])
    declared = s7_review.apply_relations([unit], answer)[0]
    return unit.model_copy(update={"same": getattr(declared, "same", None),
                                   "adds": getattr(declared, "adds", None)})


def readmit_one(conn: sqlite3.Connection, workspace: Path, item: dict[str, Any], *,
                runner: Callable[..., Any], model: str | None) -> str:
    """Re-admit one planned unit (module doc, steps 1-4); returns the recorded outcome.
    Raises Unanswered when a model call did not answer, Deferred when the decision waits
    for a section (nothing recorded for either)."""
    from core.ingestion import pipeline_v2
    from core.ingestion.contracts_v2 import SOURCE_UNIT
    from core.ingestion.worker import _decision_fields
    from core.ingestion.writer import apply_unit
    inbox = dict(conn.execute("SELECT * FROM ingestion_inbox WHERE id=?", (item["candidate_id"],)).fetchone())
    payload = dict(_json(inbox["payload"], {}))
    for name in ("same", "adds", "repeats"):
        payload.pop(name, None)
    payload["overrides"] = []
    unit = _relations(SOURCE_UNIT.validate_python(payload), workspace, runner, model,
                      str(inbox.get("source_ref") or ""))
    new_id = item["new_candidate"]
    unit_id = f"{new_id}.unit"
    new_payload = json.dumps(unit.model_dump(mode="json", exclude_none=True), ensure_ascii=False)
    row = {**inbox, "id": new_id, "unit_id": unit_id, "payload": new_payload}
    decision = pipeline_v2.run_unit_v2(row, workspace)
    check = decision.version_vector.get("user_check") or {}
    if str(check.get("reason") or "").startswith(_FAILED):
        raise Unanswered(str(check["reason"])[:300])
    store = getattr(decision.destination, "store", None)
    if decision.decision == "defer":
        raise Deferred(f"{decision.reason}: {getattr(decision.destination, 'relative_path', '')}"
                       f" ## {getattr(decision.destination, 'section', '')}")
    item["new_unit_id"] = unit_id
    if decision.decision != "write" or store not in pipeline_v2.AGENT_SELF_STORES:
        outcome = f"stays: {decision.decision} {decision.reason} -> {store}"
        _record(conn, {"unit_id": item["unit_id"], "outcome": outcome, "new_unit_id": unit_id,
                       "user_check": check or None})
        return outcome
    epoch_row = conn.execute("SELECT epoch FROM ingestion_owner WHERE id=1").fetchone()
    epoch = int(epoch_row[0]) if epoch_row else 0
    now = _now()
    claim = dict(unit.model_dump(mode="json", exclude_none=True))
    claim["domain"] = _json(inbox.get("envelope"), {}).get("domain")
    claim["evidence_root_ids"] = _json(inbox.get("evidence_root_ids"), [])
    columns = [c for c in inbox if c not in ("id", "idem_key", "state", "owner_epoch", "created_at",
                                             "versions", "payload")]
    conn.execute(
        f"INSERT INTO ingestion_inbox(id,idem_key,state,owner_epoch,created_at,payload,{','.join(columns)}) "
        f"VALUES (?,?,?,?,?,?,{','.join('?' * len(columns))})",
        (new_id, hashlib.sha256(f"readmit-rerouted|{inbox['idem_key']}".encode()).hexdigest(),
         "in_progress", epoch, now, new_payload, *[inbox[c] for c in columns]))
    fields = _decision_fields(decision)
    conn.execute(
        """INSERT INTO ingestion_units(unit_id,candidate_id,claim_group,decision,destination,project,
                                       action,reason,state,owner_epoch,updated_at)
           VALUES (?,?,?,?,?,?,?,?,'judged',?,?)""",
        (unit_id, new_id, json.dumps(claim, ensure_ascii=False, sort_keys=True), fields["decision"],
         fields["destination"], fields["project"], fields["action"], fields["reason"], epoch, now))
    conn.commit()
    unit_row = conn.execute("SELECT * FROM ingestion_units WHERE unit_id=?", (unit_id,)).fetchone()
    step = apply_unit(decision, unit_row, conn)
    if step != "done":
        # the new unit keeps its state (the writer's recovery finishes it); a rerun skips it
        return f"write_not_done: {step}"
    conn.execute("UPDATE ingestion_inbox SET state='done' WHERE id=?", (new_id,))
    conn.commit()
    outcome = f"written to {store} ({decision.reason}) as cand:{unit_id}; the copy {item['copy']} stays"
    _record(conn, {"unit_id": item["unit_id"], "outcome": outcome, "new_unit_id": unit_id})
    return outcome


# ── the run ──────────────────────────────────────────────────────────────────

def run(workspace: Path, *, apply: bool, runner: Callable[..., Any] | None = None) -> dict[str, Any]:
    """Plan, and with *apply* back up and re-admit (module doc). *runner*: the relation
    turn's model (``s7_review.sdk_runner`` when None)."""
    from config import get_app_data_dir
    from core.ingestion.store import connect_ro, connect_rw, ingestion_db_path
    workspace = Path(workspace)
    conn = connect_ro()
    try:
        readmit, skipped = plan(conn, workspace)
    finally:
        conn.close()
    report: dict[str, Any] = {"applied": apply, "readmit": readmit, "skipped": skipped, "unanswered": 0,
                              "deferred": 0}
    if not apply or not readmit:
        return report
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = take_backups(Path(get_app_data_dir()), workspace, _backup_files(workspace), stamp,
                          databases=[ingestion_db_path()], label="cdf-readmit")
    verify_backup(backup, workspace)
    report["backup"] = backup
    from core.ingestion.sources import s7_review
    use_runner = runner or s7_review.sdk_runner
    conn = connect_rw()
    conn.row_factory = sqlite3.Row
    in_a_row = 0
    try:
        for item in readmit:
            model = None
            if runner is None:
                model = s7_review.session_model(str(item.get("session") or ""), None)
            try:
                item["outcome"] = readmit_one(conn, workspace, item, runner=use_runner, model=model)
                in_a_row = 0
            except Unanswered as exc:
                if conn.in_transaction:
                    conn.rollback()
                item["outcome"] = f"unanswered: {exc}"
                report["unanswered"] += 1
                in_a_row += 1
                if in_a_row >= MAX_UNANSWERED_IN_A_ROW:
                    report["stopped"] = f"{in_a_row} calls in a row did not answer; run it again later"
                    break
            except Deferred as exc:
                if conn.in_transaction:
                    conn.rollback()
                item["outcome"] = f"deferred: {exc}"
                report["deferred"] += 1
                in_a_row = 0
            except Exception as exc:  # noqa: BLE001 -- reported per unit; the rest go on
                if conn.in_transaction:
                    conn.rollback()
                item["outcome"] = f"failed: {type(exc).__name__}: {exc}"
                in_a_row = 0
    finally:
        conn.close()
    return report


def _summary(report: dict[str, Any]) -> str:
    lines = ["APPLIED" if report["applied"] else "DRY RUN (nothing written; --apply to run)"]
    lines.append(f"rerouted corrections to re-admit: {len(report['readmit'])}, skipped: {len(report['skipped'])}")
    for u in report["readmit"]:
        what = u.get("outcome", f"would ask the relation turn and user_check, then write to {u['declared_for']}")
        lines.append(f"  {u['unit_id']} [{u['declared_for']}] {u.get('title', '')}: {what}")
    reasons: dict[str, int] = {}
    for u in report["skipped"]:
        key = u["reason"].split(":", 1)[0]
        reasons[key] = reasons.get(key, 0) + 1
    for reason, n in sorted(reasons.items()):
        lines.append(f"  skipped ({reason}): {n}")
    if report.get("unanswered"):
        lines.append(f"unanswered (asked again next run): {report['unanswered']}")
    if report.get("deferred"):
        lines.append(f"deferred (decided once the section they go to exists): {report['deferred']}")
    if report.get("stopped"):
        lines.append(f"stopped: {report['stopped']}")
    if report.get("backup"):
        lines.append(f"backup: {report['backup']['dir']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--apply", action="store_true", help="write (after a verified backup)")
    parser.add_argument("--dry-run", action="store_true", help="list what would be written (the default)")
    parser.add_argument("--json", action="store_true", help="print the whole report as JSON")
    args = parser.parse_args(argv)
    if args.apply and args.dry_run:
        parser.error("--apply and --dry-run exclude each other")
    from config import get_swarmws
    try:
        report = run(Path(get_swarmws()), apply=args.apply)
    except BackupFailed as exc:
        print(f"stopped before any write: the backup failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=1, default=str) if args.json else _summary(report))
    return 3 if report.get("unanswered") or report.get("deferred") else 0


if __name__ == "__main__":
    sys.exit(main())
