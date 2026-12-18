"""The backlog of the earlier provenance rules, judged once by the one resolve (design
docs/design/2026-12-18-cdf-provenance-at-source.md §4).

Until where a unit's evidence comes from was decided in one place (``cited_external``:
third-party or of unknown origin, ``provenance.lineage_origin``), every tool result counted
as external content, the session's own included; and until S4 recorded whose a bound
repository's commit is (``commit_origin``), every such commit was of unknown origin, the
person's and Swarm's own included. What was recorded then is judged again here, each step
by its own module, each once per rule (``provenance.ORIGIN_RULE``):

1. ``commit_origin`` (``commit_origin.backfill``): each bound repository's commit S4
   registered before its origin was recorded gets its row, decided as at registration
   (git read once per repository for its commits; a repository that cannot be read gets
   none). It writes only that table, and runs before the steps that read it;
2. ``rederive`` (``basis_rederive``): an ``external`` basis of a unit that cites own work
   only is lowered to ``inferred`` and its file mark re-rendered; nothing is raised;
3. ``replay`` (``override_replay``): the override declarations refused for provenance
   (``cited_external``, ``third_party``, ``origin_unknown``) are judged again;
4. ``rehome`` (``rehome``): the lessons about the agent or the world that a project's DDD
   holds only because of the earlier rule move to the General Brain.

``run`` is called by the daily maintenance (``worker._maintain``, at the worker's start
too). Before anything is changed, once:

- a store snapshot of the workspace files is taken (``store_backup.take_snapshot``) and
  must be complete with nothing left out;
- the CDF store (``ingestion.db``) is copied with the SQLite backup API into
  ``<app data dir>/backups/ingestion/``, inside one read transaction of the store, and the
  copy is checked: it opens, its ``quick_check`` is ``ok``, and every table holds the rows
  the store held at that moment; a copy that fails the check is removed.

Any failure there and nothing runs; it is tried again at the next maintenance. The moment
the backup is taken is the backlog's cutoff: only units whose candidate arrived before it
are judged (a unit that arrived since was judged by the one resolve), and only commit roots
registered before it are backfilled (S4 records the rest). ``rederive`` and ``replay``
wait until ``commit_origin`` is done (they read the origins it records), and ``rehome``
until ``rederive`` is (it moves only units whose basis is no longer ``external``). A step is done once a pass finds nothing left of its
backlog (each module marks each unit it judges, so a pass never judges one twice; a pass
judges a bounded number); a done step never runs again under the same rule, and once all
are done ``run`` does nothing. The marks are the ``provenance_backlog`` table's rows, each
with the rule it was done under: when the rule changes, the backup is taken again (a new
cutoff) and every step runs again, each module judging once more only what the earlier
rule could not tell. An Elastic Workers microVM (a one-task copy of the workspace) runs
none of it.

``python -m core.ingestion.provenance_backlog --dry-run`` prints what each step would do
and writes nothing (no backup either); the steps after ``commit_origin`` read the origins it
would record (``commit_origin.assumed``). Without ``--dry-run`` it runs one pass now.

Public: ``run``, ``backup_store``, ``main``, ``STEPS``, ``ensure_table``.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

logger = logging.getLogger(__name__)

STEPS = ("commit_origin", "rederive", "replay", "rehome")
#: the step each step waits for: what it reads is what that one writes
_AFTER = {"rederive": "commit_origin", "replay": "commit_origin", "rehome": "rederive"}
BACKUP = "backup"
#: the dry run's backfill origins, handed to the steps after it (never stored)
_ORIGINS = "_origins"
EVENT = "provenance_backlog"
TABLE_DDL = """
CREATE TABLE IF NOT EXISTS provenance_backlog (
  step TEXT PRIMARY KEY,
  state TEXT NOT NULL CHECK (state IN ('running','done')),
  cutoff TEXT NOT NULL,
  runs INTEGER NOT NULL DEFAULT 0,
  detail TEXT,
  at TEXT NOT NULL,
  rule TEXT
);
"""


class BackupFailed(RuntimeError):
    """The store or the workspace could not be backed up and verified: nothing runs."""


def ensure_table(conn: sqlite3.Connection) -> None:
    conn.executescript(TABLE_DDL)
    if not _has_rule(conn):                 # a table made before marks recorded their rule
        try:
            conn.execute("ALTER TABLE provenance_backlog ADD COLUMN rule TEXT")
            conn.commit()
        except sqlite3.OperationalError:
            if not _has_rule(conn):         # not another pass adding it at the same time
                raise


def _has_rule(conn: sqlite3.Connection) -> bool:
    return any(r[1] == "rule" for r in conn.execute("PRAGMA table_info(provenance_backlog)"))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _marks(conn: sqlite3.Connection) -> dict[str, dict]:
    """{step: {state, cutoff, runs, detail, rule}}; ``rule`` None for a mark made before
    marks recorded it (an earlier rule)."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='provenance_backlog'"
                    ).fetchone() is None:
        return {}
    rule = "rule" if _has_rule(conn) else "NULL"
    out: dict[str, dict] = {}
    for r in conn.execute(f"SELECT step,state,cutoff,runs,detail,{rule} FROM provenance_backlog"):
        try:
            detail = json.loads(r[4]) if r[4] else {}
        except (TypeError, ValueError):
            detail = {}
        out[str(r[0])] = {"state": str(r[1]), "cutoff": str(r[2]), "runs": int(r[3]),
                          "detail": detail if isinstance(detail, dict) else {}, "rule": r[5]}
    return out


def _done(marks: dict[str, dict], step: str) -> bool:
    """Whether *step* (or the backup) is done under the rule in force."""
    from .provenance import ORIGIN_RULE
    mark = marks.get(step) or {}
    return mark.get("state") == "done" and mark.get("rule") == ORIGIN_RULE


def _tables(conn: sqlite3.Connection) -> list[str]:
    return [str(r[0]) for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]


def _counts(conn: sqlite3.Connection) -> dict[str, int]:
    return {t: int(conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]) for t in _tables(conn)}


def backup_store(*, now: datetime | None = None) -> dict[str, Any]:
    """The verified copy of the CDF store and a complete workspace snapshot (module doc);
    raises ``BackupFailed`` with what failed. Returns ``{path, rows, snapshot}``."""
    from config import get_app_data_dir
    from core import store_backup
    from .store import ingestion_db_path
    source = ingestion_db_path()
    if not source.is_file():
        raise BackupFailed("no CDF store to back up")
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    directory = get_app_data_dir() / "backups" / "ingestion"
    try:
        directory.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(directory).free
    except OSError as exc:
        raise BackupFailed(f"backup directory not writable: {exc}") from exc
    if free < 2 * source.stat().st_size:
        raise BackupFailed(f"low disk: {free} bytes free for a {source.stat().st_size}-byte store")
    target = directory / f"ingestion-{stamp}-before-provenance-backlog.db"
    if target.exists():
        raise BackupFailed(f"{target.name} exists already")
    # the workspace first: a snapshot that cannot be taken leaves no store copy behind
    snap = store_backup.take_snapshot()
    if snap.status != "complete" or snap.not_captured:
        raise BackupFailed(f"workspace snapshot {snap.status}: {snap.reason or snap.not_captured}")
    try:
        _copy_verified(source, target)
    except BaseException:
        try:
            target.unlink(missing_ok=True)       # an unverified copy is no backup: never kept
        except OSError:
            logger.warning("CDF provenance backlog: could not remove %s", target, exc_info=True)
        raise
    return {"path": str(target), "rows": _rows_of(target), "snapshot": snap.snapshot}


def _rows_of(path: Path) -> int:
    check = sqlite3.connect(f"file:{quote(str(path))}?mode=ro", uri=True)
    try:
        return sum(_counts(check).values())
    finally:
        check.close()


def _copy_verified(source: Path, target: Path) -> None:
    """The store copied into *target* in one read transaction, then checked: it opens, its
    quick_check is ok, every table holds the rows the store held then. Raises
    ``BackupFailed``."""
    try:
        src = sqlite3.connect(f"file:{quote(str(source))}?mode=ro", uri=True, isolation_level=None,
                              timeout=30.0)
        try:
            src.execute("BEGIN")                 # one moment of the store: counts and copy agree
            rows = _counts(src)
            dst = sqlite3.connect(str(target))
            try:
                src.backup(dst)
                dst.execute("PRAGMA journal_mode=DELETE")
            finally:
                dst.close()
            src.execute("ROLLBACK")
        finally:
            src.close()
        check = sqlite3.connect(f"file:{quote(str(target))}?mode=ro", uri=True)
        try:
            quick = check.execute("PRAGMA quick_check").fetchone()[0]
            copied = _counts(check)
        finally:
            check.close()
    except sqlite3.Error as exc:
        raise BackupFailed(f"store backup failed: {exc}") from exc
    if quick != "ok":
        raise BackupFailed(f"the copy's quick_check says {quick}")
    if copied != rows:
        raise BackupFailed("the copy's rows differ from the store's: "
                           + ", ".join(t for t in sorted(set(rows) | set(copied))
                                       if rows.get(t) != copied.get(t)))


def _step(name: str, conn: sqlite3.Connection, root: Path, *, dry_run: bool,
          before: str | None) -> tuple[dict[str, Any], bool]:
    """One pass of step *name*: (its summary, whether anything is left to do after it). A
    step is done only when nothing of its backlog is still due: a unit it could not judge
    now (a store that could not be read, a judgment that failed) keeps it running."""
    if name == "commit_origin":
        from .commit_origin import PER_PASS, backfill
        from .provenance import ORIGIN_RULE
        mark = _marks(conn).get(name) or {}
        # where the pass before ended, under the rule in force: its cursor and the roots
        # whose git call failed then (tried again)
        detail = (mark.get("detail") or {}) if mark.get("rule") == ORIGIN_RULE else {}
        result = backfill(conn, dry_run=dry_run, before=before, after=str(detail.get("after") or ""),
                          limit=None if dry_run else PER_PASS,
                          retry=detail.get("retry") if isinstance(detail.get("retry"), dict) else None)
        summary = {k: result[k] for k in ("judged", "own", "unknown", "unread", "after", "retry")}
        if dry_run:
            summary[_ORIGINS] = result["origins"]     # read by the dry run's next steps
        return summary, bool(result["judged"])
    if name == "rederive":
        from .basis_rederive import _migrated, rederive
        if not _migrated():
            # it waits for the one-time migration of the in-file marks (basis_rederive)
            return {"waiting": "in-file mark migration"}, True
        result = rederive(conn, root, dry_run=dry_run, before=before)
        summary = {k: result[k] for k in ("judged", "lowered", "kept", "untold")}
        summary["files"] = len(result["files"])
        return summary, bool(result["judged"] or result["files"])
    if name == "replay":
        from .override_replay import remaining, replay
        plans = replay(conn, root, dry_run=dry_run, before=before)
        left = remaining(conn, before)
        return ({"judged": len(plans), "retire": sum(len(p["retire"]) for p in plans),
                 "final": sum(bool(p["final"]) for p in plans), "remaining": left},
                bool(plans) if dry_run else left > 0)
    from .rehome import rehome, remaining
    result = rehome(conn, root, dry_run=dry_run, before=before)
    summary = {k: result[k] for k in ("judged", "moved", "left", "pending", "untold")}
    if dry_run:
        return summary, bool(result["judged"] or result["untold"])
    summary["remaining"] = remaining(conn, before)
    return summary, summary["remaining"] > 0


def run(conn: sqlite3.Connection, workspace_root: Path | str, *, dry_run: bool = False) -> dict[str, Any]:
    """One pass of the backlog (module doc). Returns ``{state, steps}``: ``state`` is
    ``done`` (nothing left, nothing run), ``skipped`` (an ephemeral copy), ``backup_failed``
    (with ``reason``), ``ran`` or ``dry_run``; ``steps``: per step run, its summary."""
    from core.store_backup import EPHEMERAL_CARRIER
    from .commit_origin import assumed
    from .provenance import ORIGIN_RULE
    root = Path(workspace_root)
    marks = _marks(conn)
    if all(_done(marks, s) for s in STEPS):
        return {"state": "done", "steps": {}}
    if os.environ.get("SWARMAI_CARRIER") == EPHEMERAL_CARRIER:
        return {"state": "skipped", "steps": {}}
    if dry_run:
        before = (marks[BACKUP]["cutoff"] if _done(marks, BACKUP) else None) or _now()
        steps: dict[str, Any] = {}
        origins: dict[str, str] = {}
        for s in STEPS:
            if _done(marks, s):
                continue
            with assumed(origins):              # what the backfill would record
                steps[s] = _step(s, conn, root, dry_run=True, before=before)[0]
            origins.update(steps[s].pop(_ORIGINS, {}))
        return {"state": "dry_run", "cutoff": before, "steps": steps}
    ensure_table(conn)
    if not _done(marks, BACKUP):
        # first, or a mark of an earlier rule: what this rule judges again is changed only
        # after a backup of its own, its moment the new cutoff
        cutoff = _now()
        try:
            backup = backup_store()
        except BackupFailed as exc:
            logger.warning("CDF provenance backlog: not run, the backup failed (%s); tried again "
                           "at the next maintenance", exc)
            conn.execute("INSERT INTO ingestion_events(at,kind,detail) VALUES (?,?,?)",
                         (_now(), EVENT, json.dumps({"state": "backup_failed", "reason": str(exc)[:500]})))
            conn.commit()
            return {"state": "backup_failed", "reason": str(exc), "steps": {}}
        conn.execute("INSERT INTO provenance_backlog(step,state,cutoff,runs,detail,at,rule) "
                     "VALUES (?,?,?,1,?,?,?) ON CONFLICT(step) DO UPDATE SET state=excluded.state,"
                     "cutoff=excluded.cutoff,runs=runs+1,detail=excluded.detail,at=excluded.at,"
                     "rule=excluded.rule",
                     (BACKUP, "done", cutoff, json.dumps(backup), _now(), ORIGIN_RULE))
        conn.commit()
        logger.info("CDF provenance backlog: store backed up to %s, snapshot %s",
                    backup["path"], backup["snapshot"])
        marks = _marks(conn)
    before = marks[BACKUP]["cutoff"]
    steps: dict[str, Any] = {}
    for name in STEPS:
        if _done(marks, name):
            continue
        waits = _AFTER.get(name)
        if waits and not _done(_marks(conn), waits):
            # it reads what that step writes (the origins backfilled, the bases lowered):
            # it waits until that is done
            steps[name] = {"waiting": waits}
            continue
        try:
            summary, more = _step(name, conn, root, dry_run=False, before=before)
        except Exception:  # noqa: BLE001 -- the next maintenance tries this step again
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            logger.warning("CDF provenance backlog: step %s failed; tried again next maintenance",
                           name, exc_info=True)
            continue
        steps[name] = summary
        conn.execute(
            "INSERT INTO provenance_backlog(step,state,cutoff,runs,detail,at,rule) VALUES (?,?,?,1,?,?,?) "
            "ON CONFLICT(step) DO UPDATE SET state=excluded.state,cutoff=excluded.cutoff,runs=runs+1,"
            "detail=excluded.detail,at=excluded.at,rule=excluded.rule",
            (name, "running" if more else "done", before, json.dumps(summary), _now(), ORIGIN_RULE))
        conn.execute("INSERT INTO ingestion_events(at,kind,detail) VALUES (?,?,?)",
                     (_now(), EVENT, json.dumps({"step": name, "done": not more, **summary},
                                                sort_keys=True)))
        conn.commit()
    return {"state": "ran", "cutoff": before, "steps": steps}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m core.ingestion.provenance_backlog",
        description="Judge once, by the one resolve, what the earlier provenance rules recorded: "
                    "external bases of own work, override refusals, lessons kept in a project.")
    parser.add_argument("--dry-run", action="store_true",
                        help="print what each step would do and write nothing (no backup)")
    args = parser.parse_args(argv)
    from config import get_swarmws
    from .store import connect_ro, connect_rw
    conn = connect_ro() if args.dry_run else connect_rw()
    try:
        result = run(conn, Path(get_swarmws()), dry_run=args.dry_run)
    finally:
        conn.close()
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2))
    return 0 if result["state"] != "backup_failed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
