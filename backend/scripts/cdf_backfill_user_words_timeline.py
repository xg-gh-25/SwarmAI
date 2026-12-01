"""One-time: apply the third-party TIMELINE rule to what CDF already wrote.

Before this change every TIMELINE event citing tool output went under "## Not injected",
where the month summary never reads. The live pipeline now keeps out of the month only
events whose cited evidence is explicitly third-party (provenance.lineage_third_party).
This script runs the same decision over what is already written: each TIMELINE event under
"Not injected" whose cited lineage is known to hold no explicitly third-party content moves
under its month section with its ``taint:external`` mark removed, in one
``governed_edit.apply_user_edit`` of TIMELINE.md (archive first, baseline revised); its
active relations are carried to its new anchor (the old ones are ended, kept), its unit's
destination says injectable, and the move is recorded (``ingestion_events`` kind
``backfill_timeline``). For a ledger row written before the third-party flag, the answer is
told from what is recorded (root kind, the ledger's kind and ref, the session transcript's
tool call); an event whose answer cannot be told stays where it is.

The corrections rerouted from EVOLUTION / MEMORY that this script once re-decided (and
whose DDD copies it withdrew) are re-admitted by ``scripts/readmit_rerouted_corrections.py``
instead, which keeps every DDD copy (design docs/design/2026-12-02-correction-loop-gaps.md
§3.2); units this script already decided are left to that record (``backfill_b1``).

Dry run by default: prints what it would do (nothing written, the stores opened
read-only). ``--apply`` first takes a backup of ``ingestion.db`` and ``data.db`` (SQLite
backup, opened, ``integrity_check`` ok, every table's row count equal) and copies every
file it will touch (SHA-256 compared), and stops before any write when a copy fails
(``take_backups``, also used by the re-admission). It never deletes a row or a file.
Running it again changes nothing: a moved event is no longer under "Not injected". Run it
on the person's machine, with the app running or not.

Usage: ``python -m scripts.cdf_backfill_user_words_timeline [--apply]`` from ``backend/``.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

TIMELINE = ".context/TIMELINE.md"
NOT_INJECTED = "Not injected"
#: the record of a rerouted unit this script decided before its unit part was removed
B1_EVENT = "backfill_b1"
TIMELINE_EVENT = "backfill_timeline"
_TAINT = re.compile(r"\s*\|\s*taint:external(?=\s*(?:\||-->))")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(value: Any, default: Any) -> Any:
    try:
        return json.loads(value) if isinstance(value, str) else (value if value is not None else default)
    except (TypeError, ValueError):
        return default


# ── backups ──────────────────────────────────────────────────────────────────

class BackupFailed(RuntimeError):
    """A copy could not be taken or did not verify: nothing is written."""


def _backup_db(db: Path, dest: Path) -> dict[str, Any]:
    if not db.is_file():
        raise BackupFailed(f"{db} not found")
    # isolation_level=None: the explicit BEGIN below is the only transaction. The counts
    # and the copy are read inside one read transaction, so both see the same snapshot
    # while the running app keeps writing (a count read after the copy would include rows
    # written since, and refuse a good backup).
    src = sqlite3.connect(f"file:{db.resolve().as_posix()}?mode=ro", uri=True, isolation_level=None)
    try:
        src.execute("BEGIN")
        # a virtual table (FTS5, vec0) is counted through its shadow tables, which are
        # ordinary tables; reading it would need its module loaded here
        tables = [r[0] for r in src.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' "
            "AND COALESCE(sql, '') NOT LIKE 'CREATE VIRTUAL TABLE%'")]
        wanted = {table: src.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0] for table in tables}
        copy = sqlite3.connect(dest)
        try:
            src.backup(copy)
        finally:
            copy.close()
        src.execute("COMMIT")
        check = sqlite3.connect(f"file:{dest.resolve().as_posix()}?mode=ro", uri=True)
        try:
            if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise BackupFailed(f"{dest}: integrity_check failed")
            counts = {}
            for table, want in wanted.items():
                got = check.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                if want != got:
                    raise BackupFailed(f"{dest}: {table} holds {got} rows, the store {want}")
                counts[table] = want
        finally:
            check.close()
    except sqlite3.Error as exc:
        raise BackupFailed(f"{db}: {exc}") from exc
    finally:
        src.close()
    return {"path": str(dest), "tables": len(counts)}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def take_backups(data_dir: Path, workspace: Path, files: list[Path], stamp: str, *,
                 databases: list[Path] | None = None, label: str = "cdf-backfill") -> dict[str, Any]:
    """Back up *databases* (default: both stores, ``ingestion.db`` and ``data.db``) and
    *files* into ``<data dir>/backups/<label>-<stamp>/``; raise BackupFailed (before
    anything is written) when a copy does not verify."""
    from core.ingestion.store import ingestion_db_path
    from core import session_inputs
    root = data_dir / "backups" / f"{label}-{stamp}"
    root.mkdir(parents=True, exist_ok=False)
    out: dict[str, Any] = {"dir": str(root), "databases": [], "files": []}
    if databases is None:
        databases = [ingestion_db_path(), session_inputs._db_path()]
    for db in databases:
        out["databases"].append(_backup_db(db, root / db.name))
    for path in dict.fromkeys(files):
        if not path.is_file():
            continue
        try:
            rel = path.resolve().relative_to(workspace.resolve())
        except ValueError:
            rel = Path("outside") / path.name
        dest = root / "files" / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(path, dest)
            same = _sha(dest) == _sha(path)
        except OSError as exc:
            raise BackupFailed(f"{path}: {exc}") from exc
        if not same:
            raise BackupFailed(f"{path}: the copy's SHA-256 differs")
        out["files"].append(str(rel))
    return out


# ── TIMELINE events under "Not injected" ──────────────────────────────────

def plan_events(conn: sqlite3.Connection, workspace: Path) -> list[dict[str, Any]]:
    """Every CDF event under "Not injected", and whether it moves (``move``: its lineage
    is known to hold no explicitly third-party content). Read-only."""
    from core.ingestion.provenance import lineage_third_party
    from core.ingestion.units import parse_units
    path = workspace / TIMELINE
    if not path.is_file():
        return []
    out = []
    for unit in parse_units(path, root=workspace):
        if unit.section != NOT_INJECTED or not str(unit.identity).startswith("cand:"):
            continue
        unit_id = str(unit.identity)[len("cand:"):]
        head = re.match(r"###\s+(\d{4}-\d{2})", unit.text.lstrip())
        item: dict[str, Any] = {"anchor": unit.anchor, "unit_id": unit_id,
                                "title": unit.text.lstrip().split("\n", 1)[0][4:],
                                "month": head.group(1) if head else None}
        out.append(item)
        row = conn.execute("""SELECT i.envelope FROM ingestion_units u JOIN ingestion_inbox i
                              ON i.id=u.candidate_id WHERE u.unit_id=?""", (unit_id,)).fetchone()
        lineage = _json(row[0], {}).get("lineage_root_ids") if row else None
        if not item["month"]:
            item.update(move=False, reason="no_month")
        elif lineage is None:
            item.update(move=False, reason="record_purged")
        else:
            answer = lineage_third_party(lineage, conn=conn)
            item.update(move=answer is False,
                        reason={True: "third_party", None: "cannot_tell", False: "own_work"}[answer])
    return out


def _moved_text(content: str, workspace: Path, moves: list[dict[str, Any]]) -> str:
    """TIMELINE.md with each of *moves* under its month, its taint mark removed."""
    from core.ingestion.units import parse_units
    from core.ingestion.writer import _append_timeline
    path = workspace / TIMELINE
    data = content.encode("utf-8")
    spans = {u.anchor: (u.byte_start, u.byte_end) for u in parse_units(path, root=workspace)}
    blocks: list[tuple[str, str]] = []
    for item in sorted(moves, key=lambda m: spans[m["anchor"]][0], reverse=True):
        start, end = spans[item["anchor"]]
        block = data[start:end].decode("utf-8")
        blocks.append((item["month"], _TAINT.sub("", block).strip()))
        data = data[:start].rstrip(b"\n") + b"\n\n" + data[end:].lstrip(b"\n")
    text = data.decode("utf-8")
    for month, block in reversed(blocks):
        text = _append_timeline(text, {"when": month, "timeline_injectable": True}, block)
    return text


def apply_events(conn: sqlite3.Connection, workspace: Path, moves: list[dict[str, Any]]) -> int:
    from core.ingestion.governed_edit import apply_user_edit, revision_of
    if not moves:
        return 0
    path = workspace / TIMELINE
    revision = revision_of(path)
    new_text = _moved_text(path.read_text(encoding="utf-8"), workspace, moves)
    carried = []
    for item in moves:
        new_anchor = f"{TIMELINE}#{item['month']}#cand:{item['unit_id']}"
        for subject, predicate, obj in conn.execute(
                "SELECT subject_anchor,predicate,object_anchor FROM ingestion_relations "
                "WHERE inactive=0 AND (subject_anchor=? OR object_anchor=?)", (item["anchor"], item["anchor"])):
            carried.append((new_anchor if subject == item["anchor"] else subject, predicate,
                            new_anchor if obj == item["anchor"] else obj))
    # the edit ends the relations of each old anchor (the baseline patch marks them
    # inactive, kept); the same relations are carried to the new anchor
    apply_user_edit(path, new_text.encode("utf-8"), expected_revision=revision, actor="cdf-backfill")
    for subject, predicate, obj in carried:
        conn.execute("INSERT OR IGNORE INTO ingestion_relations(subject_anchor,predicate,object_anchor,"
                     "created,inactive) VALUES (?,?,?,?,0)", (subject, predicate, obj, _now()))
    for item in moves:
        # the unit's record says where it now is (read by the flow views)
        conn.execute("UPDATE ingestion_units SET destination=json_set(destination,'$.injectable',"
                     "json('true')),updated_at=? WHERE unit_id=?", (_now(), item["unit_id"]))
        conn.execute("INSERT INTO ingestion_events(at,kind,detail,resolved) VALUES (?,?,?,1)",
                     (_now(), TIMELINE_EVENT, json.dumps({"unit_id": item["unit_id"], "from": item["anchor"],
                                                          "to": f"{TIMELINE}#{item['month']}#cand:{item['unit_id']}"},
                                                         ensure_ascii=False, sort_keys=True)))
    conn.commit()
    return len(moves)


# ── the run ──────────────────────────────────────────────────────────────────

def run(workspace: Path, *, apply: bool) -> dict[str, Any]:
    from config import get_app_data_dir
    from core.ingestion.store import connect_ro, connect_rw
    workspace = Path(workspace)
    conn = connect_ro()
    try:
        events = plan_events(conn, workspace)
    finally:
        conn.close()
    moves = [e for e in events if e["move"]]
    report: dict[str, Any] = {
        "applied": apply,
        "events": {"move": moves, "stay": [e for e in events if not e["move"]]},
    }
    if not apply or not moves:
        return report
    from core.ingestion.writer import baseline_path
    files = [workspace / TIMELINE, baseline_path()]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    report["backup"] = take_backups(Path(get_app_data_dir()), workspace, files, stamp)
    conn = connect_rw()
    conn.row_factory = sqlite3.Row
    try:
        report["events_moved"] = apply_events(conn, workspace, moves)
    finally:
        conn.close()
    return report


def _summary(report: dict[str, Any]) -> str:
    lines = [f"{'APPLIED' if report['applied'] else 'DRY RUN (nothing written; --apply to run)'}"]
    events = report["events"]
    lines.append(f"TIMELINE events under Not injected to move under their month: {len(events['move'])},"
                 f" staying: {len(events['stay'])}")
    for e in events["move"]:
        lines.append(f"  -> ## {e['month']}: {e['title']}")
    stay: dict[str, int] = {}
    for e in events["stay"]:
        stay[e["reason"]] = stay.get(e["reason"], 0) + 1
    for reason, n in sorted(stay.items()):
        lines.append(f"  staying ({reason}): {n}")
    if report.get("backup"):
        lines.append(f"backup: {report['backup']['dir']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--apply", action="store_true", help="write (after a verified backup)")
    parser.add_argument("--json", action="store_true", help="print the whole report as JSON")
    args = parser.parse_args(argv)
    from config import get_swarmws
    try:
        report = run(Path(get_swarmws()), apply=args.apply)
    except BackupFailed as exc:
        print(f"stopped before any write: the backup failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=1, default=str) if args.json else _summary(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
