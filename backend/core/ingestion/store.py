"""SQLite storage for the Cognitive Distillation Flow.

- ``ingestion_db_path`` resolves the per-user store.
- ``connect_rw`` opens the WAL database. A current store is opened without a lock; creating,
  migrating or isolating one happens under ``utils.file_lock.store_lock``, one opener at a
  time, and is decided again under it.
- ``connect_ro`` opens an existing database without creating it.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from config import get_app_data_dir
from utils.file_lock import store_lock

from .api import DB_FILENAME, PRAGMAS, SCHEMA_DDL, SCHEMA_VERSION
from .api_v2 import SCHEMA_V2_DDL, SCHEMA_V2_VERSION, UNIT_BASIS_DDL

logger = logging.getLogger(__name__)


_USAGE_SCHEMA_DDL = """
CREATE TABLE IF NOT EXISTS unit_usage (
  anchor TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('recall_injected','cited_as_evidence','read_by_agent')),
  session_id TEXT NOT NULL,
  at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_unit_usage_anchor_at ON unit_usage(anchor, at);
"""


# v6: Bedrock usage gets its own record (llm_usage.py), written at each call. The
# daily-stats llm_calls/tokens columns never held usage (one counted judged units, the
# other stayed 0), so they go. ingestion_eval_log keeps each unit's outcome for 180 days
# after the 30-day cleanup (eval_log.py, design §14.2).
_V6_DDL = """
CREATE TABLE IF NOT EXISTS ingestion_llm_usage (
  utc_day TEXT NOT NULL,
  source TEXT NOT NULL,
  calls INTEGER NOT NULL DEFAULT 0,
  input_tokens INTEGER NOT NULL DEFAULT 0,
  output_tokens INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (utc_day, source)
);
CREATE TABLE IF NOT EXISTS ingestion_eval_log (
  unit_id TEXT PRIMARY KEY,
  at TEXT NOT NULL,
  source TEXT NOT NULL,
  state TEXT NOT NULL,
  reason TEXT NOT NULL,
  record TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_eval_log_at ON ingestion_eval_log(at);
ALTER TABLE ingestion_daily_stats DROP COLUMN llm_calls;
ALTER TABLE ingestion_daily_stats DROP COLUMN tokens;
"""


def _attempts_rebuild() -> str:
    """v7 widens extraction_attempts.source to S7. SQLite cannot alter a CHECK, so the
    table is rebuilt from the one definition in api_v2 (same columns, same order)."""
    import re as _re
    create = _re.search(r"CREATE TABLE IF NOT EXISTS extraction_attempts \(.*?\n\);",
                        SCHEMA_V2_DDL, _re.S).group(0)
    return (create.replace("IF NOT EXISTS extraction_attempts (", "extraction_attempts_v7 (") + "\n"
            "INSERT INTO extraction_attempts_v7 SELECT * FROM extraction_attempts;\n"
            "DROP TABLE extraction_attempts;\n"
            "ALTER TABLE extraction_attempts_v7 RENAME TO extraction_attempts;\n"
            "CREATE INDEX IF NOT EXISTS ix_attempts_started ON extraction_attempts(started_at);\n")

# v7: S2 extraction jobs (design §12 r16.13). Its own step: v6 drops columns, so a
# database already at v6 cannot re-run _V6_DDL to pick up a new table.
_V7_DDL = """
CREATE TABLE IF NOT EXISTS ingestion_s2_jobs (
  session_id TEXT PRIMARY KEY,
  reason TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('queued','running','done','failed')),
  attempts INTEGER NOT NULL DEFAULT 0,
  again INTEGER NOT NULL DEFAULT 0,
  requested_at TEXT NOT NULL,
  next_attempt_at TEXT,
  started_at TEXT,
  finished_at TEXT,
  error TEXT,
  sdk_session_id TEXT,   -- for the review's resume; NULL -> S2 main pass instead
  reviewed_to TEXT,      -- watermark: the last message the review covered
  again_after TEXT       -- not-before for the extra run a request during a run asks for
);
CREATE INDEX IF NOT EXISTS ix_s2_jobs_state ON ingestion_s2_jobs(state, requested_at);
""" + _attempts_rebuild()


# v8: a session job keeps the project of the repo the session worked in (s2_jobs.request),
# so its S2 passes and review enqueue with that project (2026-10-29).
_V8_DDL = """
ALTER TABLE ingestion_s2_jobs ADD COLUMN project TEXT;
"""

def _roots_rebuild() -> str:
    """v9 widens evidence_roots.trust to 'inferred' (cdf-fixing-spec C1), rebuilt from the
    one definition in api_v2 like extraction_attempts in v7 (same columns, same order)."""
    import re as _re
    create = _re.search(r"CREATE TABLE IF NOT EXISTS evidence_roots \(.*?\n\);",
                        SCHEMA_V2_DDL, _re.S).group(0)
    return (create.replace("IF NOT EXISTS evidence_roots (", "evidence_roots_v9 (") + "\n"
            "INSERT INTO evidence_roots_v9 SELECT * FROM evidence_roots;\n"
            "DROP TABLE evidence_roots;\n"
            "ALTER TABLE evidence_roots_v9 RENAME TO evidence_roots;\n"
            "CREATE INDEX IF NOT EXISTS ix_roots_locator ON evidence_roots(root_kind, locator);\n")


# v9: each CDF entry's basis (api_v2.UNIT_BASIS_DDL), and evidence_roots.trust widened
# to 'inferred'
_V9_DDL = UNIT_BASIS_DDL + _roots_rebuild()

# v10 (design 2026-10-30-cdf-agent-decides §5): the backlog left by the two deleted
# paths — units held for the daily write quota and units parked on an unknown domain —
# is not run again. It was extracted with no relation declarations, so every unit would
# now be written as new (duplicates, stale entries). Each such unit becomes rejected with
# reason ``discarded_backlog``; what held it stays in ``defer_reason`` (``quota`` /
# ``unknown_domain``) and the candidate keeps its payload, so it can be put back:
#   UPDATE ingestion_units SET state='queued', reason=NULL, defer_reason=NULL
#    WHERE reason='discarded_backlog';
# Other deferred units (writer busy, lane backoff, a missing section) are left alone;
# the candidates' own state follows at start (worker.reconcile_candidate_states).
_V10_DDL = """
UPDATE ingestion_units
   SET state='rejected', defer_reason=COALESCE(defer_reason, reason),
       reason='discarded_backlog', next_attempt_at=NULL,
       updated_at=strftime('%Y-%m-%dT%H:%M:%f+00:00','now')
 WHERE state='deferred' AND (reason='quota' OR defer_reason='unknown_domain');
"""


# v11: a settled write plan (done / abandoned) no longer holds its target file's whole
# bytes — nothing reads them after it settles (writer._advance now releases them); the
# migration's checked backup keeps them. And the breaker events of the removed source
# breaker are resolved: they asked a person about pauses that ended long ago.
_V11_DDL = """
UPDATE ingestion_writes SET intended_bytes=NULL
 WHERE step IN ('done','abandoned') AND intended_bytes IS NOT NULL;
UPDATE ingestion_events SET resolved=1 WHERE kind='breaker' AND resolved=0;
"""


# v12: the ``user_race`` events recorded before the writer settled them itself
# (writer._mark_written) and before a person's edit stopped recording one. Two kinds are
# over, by the journal's own facts: the event of a person's edit (its plan is abandoned,
# nothing is pending), and the event of a unit written since (its row, or its eval-log
# record once the 30-day cleanup removed the row). The person was told of a lost edit at
# once, except one that recovery resumed after the process running it died; the old rows do
# not tell the two apart, so those are settled as well (recorded from now on, such an event
# stays). A repository sync is journaled as a ``user_edit`` too (op_id ``sync:``), but
# nobody was told of its loss: its event stays, like that of a unit in any other state.
# Only the ``resolved`` flag changes.
_V12_DDL = """
UPDATE ingestion_events SET resolved=1
 WHERE kind='user_race' AND resolved=0 AND CASE WHEN json_valid(detail) THEN
   EXISTS (SELECT 1 FROM ingestion_writes w
            WHERE w.op_id=json_extract(detail,'$.op_id') AND w.op_kind='user_edit'
              AND w.step='abandoned' AND w.op_id NOT LIKE 'sync:%')
   OR EXISTS (SELECT 1 FROM ingestion_units u
               WHERE 'ingestion:' || u.unit_id=json_extract(detail,'$.op_id') AND u.state='written')
   OR EXISTS (SELECT 1 FROM ingestion_eval_log l
               WHERE 'ingestion:' || l.unit_id=json_extract(detail,'$.op_id') AND l.state='written')
 END;
"""


# v13 (design 2026-12-25-ddd-refresh-corrects-entries): the correction of DDD entries by merged
# commits (``corrections``). Only new tables: nothing stored changes.
# - commit_mainline: when a registered commit was made, and the main branch of its
#   repository's remote it was found on (NULL: not found there);
# - correction_runs / _batches / _items: a run's plan, the model's answers (each stored as it
#   comes, so none is paid for twice) and what is to be written;
# - correction_commits: a project's commits that are done with (the job's progress);
# - correction_state: ``start``, when this came to the install. Commits read before it are
#   left to the one-time cleanup a person starts (``scripts.ddd_corrections --from earliest``).
_V13_DDL = """
CREATE TABLE IF NOT EXISTS commit_mainline (
  root_id TEXT PRIMARY KEY,
  committed_at TEXT NOT NULL,
  on_ref TEXT,
  checked_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS correction_runs (
  run_id TEXT PRIMARY KEY,
  project TEXT NOT NULL,
  start TEXT NOT NULL,
  dry_run INTEGER NOT NULL,
  prompt_hash TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('judging','judged','applying','done')),
  waiting INTEGER NOT NULL DEFAULT 0,
  refused TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS correction_batches (
  run_id TEXT NOT NULL REFERENCES correction_runs(run_id) ON DELETE CASCADE,
  seq INTEGER NOT NULL,
  commits TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'open' CHECK (state IN ('open','judged','given_up')),
  tries INTEGER NOT NULL DEFAULT 0,
  shown TEXT,
  answer TEXT,
  model_id TEXT,
  error TEXT,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (run_id, seq)
);
CREATE TABLE IF NOT EXISTS correction_items (
  item_id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL REFERENCES correction_runs(run_id) ON DELETE CASCADE,
  change TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'planned' CHECK (state IN ('planned','enqueued','applied','refused')),
  candidate_id TEXT,
  reason TEXT,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_correction_items_run ON correction_items(run_id, state);
CREATE TABLE IF NOT EXISTS correction_commits (
  project TEXT NOT NULL,
  repository TEXT NOT NULL,
  sha TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('corrected','not_on_main','given_up')),
  run_id TEXT NOT NULL,
  at TEXT NOT NULL,
  PRIMARY KEY (project, repository, sha)
);
CREATE TABLE IF NOT EXISTS correction_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
INSERT OR IGNORE INTO correction_state(key, value)
  VALUES ('start', strftime('%Y-%m-%dT%H:%M:%f+00:00','now'));
"""


class MigrationBackupFailed(OSError):
    """The copy taken before a schema migration did not open or was incomplete: the
    migration does not run."""


def _backup_before_migration(conn: sqlite3.Connection, path: Path, version: int) -> Path:
    """Copy the store before a migration that rebuilds a table (AGENT § Safety: a
    destructive step in shipped code first takes a backup and checks it opens and is
    complete). Returns the backup path; raises ``MigrationBackupFailed`` otherwise, with
    nothing left of its own copy (a full disk would keep one more at each start).

    Its own copy, not ``store_backup.take``: every opener comes through here, a hook on a
    budget and a request included, holding the store's lock. ``take`` waits for a copy that is
    under way (minutes for a large data.db), and every reader of this store would wait with it.
    One such copy is kept (``_drop_older_migration_backups``); the daily copies are beside it."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    dest = path.with_name(f"{path.name}.pre-v{SCHEMA_V2_VERSION}-from-v{version}-{stamp}.bak")
    try:
        os.close(os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))    # the owner's only
        copy = sqlite3.connect(dest)
        try:
            conn.backup(copy)
            copy.execute("PRAGMA journal_mode=DELETE")     # one file: reading it leaves none beside it
        finally:
            copy.close()
        check = sqlite3.connect(f"file:{dest.resolve().as_posix()}?mode=ro", uri=True)
        try:
            ok = check.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            tables = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            for table in tables:
                ok = ok and (check.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                             == conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
        finally:
            check.close()
    except (sqlite3.Error, OSError) as exc:
        _remove_backup(dest)
        raise MigrationBackupFailed(f"backup before migration failed: {exc}") from exc
    if not ok:
        _remove_backup(dest)
        raise MigrationBackupFailed(f"backup before migration incomplete: {dest}")
    return dest


def _remove_backup(backup: Path) -> bool:
    """One backup file and its sidecars; whether it is gone. What cannot be removed is logged."""
    for f in (backup, backup.with_name(backup.name + "-wal"), backup.with_name(backup.name + "-shm")):
        try:
            f.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("ingestion store: migration backup %s not removed: %s", f, exc)
    return not backup.exists()


def _drop_older_migration_backups(path: Path, keep: Path, step: str = "v*-from-v*") -> int:
    """After a migration succeeded on a checked backup *keep*, remove the backups earlier
    migrations left next to the store (with their ``-wal``/``-shm`` files). The newest
    backup is always a complete copy taken later than any of them, so each migration
    leaves one backup instead of one more. With *step* (``v12-from-v11``), before the
    migration runs: only the copies earlier failed tries of this same step made of the same
    store, so a start that fails again and again keeps one. Returns the number removed; a file that cannot
    be removed stays and is logged, it never fails the open. Only under the store's lock:
    none of them is then a backup another opener is still writing or checking."""
    removed = 0
    for old in path.parent.glob(f"{path.name}.pre-{step}-*.bak"):
        if old != keep:
            removed += _remove_backup(old)
    return removed


_V2_MIGRATION_DDL = """
ALTER TABLE ingestion_units RENAME TO ingestion_units_v1;
ALTER TABLE ingestion_inbox RENAME TO ingestion_inbox_v1;
ALTER TABLE ingestion_writes RENAME TO ingestion_writes_v1;
ALTER TABLE ingestion_relations RENAME TO ingestion_relations_v1;
DROP INDEX IF EXISTS ix_units_cand;
DROP INDEX IF EXISTS ix_units_state;
DROP INDEX IF EXISTS ix_inbox_state_lane;
DROP INDEX IF EXISTS ix_inbox_created;
DROP INDEX IF EXISTS ix_writes_step;

CREATE TABLE ingestion_inbox (
  id TEXT PRIMARY KEY,
  idem_key TEXT NOT NULL UNIQUE,
  source TEXT NOT NULL,
  source_ref TEXT NOT NULL,
  lane TEXT NOT NULL CHECK (lane IN ('immediate','session','run','scheduled','maintenance')),
  payload TEXT NOT NULL,
  payload_schema TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  envelope TEXT NOT NULL,
  project_snapshot TEXT NOT NULL,
  project_candidates TEXT NOT NULL DEFAULT '[]',
  state TEXT NOT NULL DEFAULT 'queued'
    CHECK (state IN ('queued','in_progress','partial_pending','done')),
  owner_epoch INTEGER,
  versions TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  unit_kind TEXT,
  source_v2 TEXT,
  extraction_pass TEXT,
  evidence_root_ids TEXT,
  project_hint TEXT,
  dedup_key TEXT
);
CREATE INDEX ix_inbox_state_lane ON ingestion_inbox(state, lane, created_at);
CREATE INDEX ix_inbox_created ON ingestion_inbox(created_at);
CREATE INDEX ix_inbox_dedup_key ON ingestion_inbox(dedup_key);

CREATE TABLE ingestion_units (
  unit_id TEXT PRIMARY KEY,
  candidate_id TEXT NOT NULL REFERENCES ingestion_inbox(id) ON DELETE CASCADE,
  claim_group TEXT NOT NULL,
  decision TEXT,
  destination TEXT,
  project TEXT,
  action TEXT,
  reason TEXT,
  state TEXT NOT NULL DEFAULT 'queued' CHECK (state IN
    ('queued','merged','judged','writing','written','reinforced','rejected','deferred','failed_poison','expired_unprocessed')),
  merged_into TEXT,
  attempts INTEGER NOT NULL DEFAULT 0,
  next_attempt_at TEXT,
  error_class TEXT,
  error_fingerprint TEXT,
  owner_epoch INTEGER,
  updated_at TEXT NOT NULL,
  defer_reason TEXT,
  rerouted_from TEXT
);
CREATE INDEX ix_units_cand ON ingestion_units(candidate_id);
CREATE INDEX ix_units_state ON ingestion_units(state, next_attempt_at);

CREATE TABLE ingestion_writes (
  op_id TEXT PRIMARY KEY,
  op_kind TEXT NOT NULL CHECK (op_kind IN ('ingestion_unit','user_edit','user_tree_move','user_redact')),
  unit_id TEXT,
  target_path TEXT NOT NULL,
  before_hash TEXT,
  intended_bytes BLOB,
  after_hash TEXT,
  archive_path TEXT,
  archive_hash TEXT,
  anchors_present TEXT NOT NULL DEFAULT '[]',
  anchors_absent TEXT NOT NULL DEFAULT '[]',
  relations TEXT NOT NULL DEFAULT '[]',
  baseline_patch TEXT,
  tree_manifest TEXT,
  step TEXT NOT NULL DEFAULT 'planned' CHECK (step IN
    ('planned','archive_applied','target_applied','relations_applied','baseline_applied','done','abandoned')),
  step_owner TEXT,
  owner_epoch INTEGER,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX ix_writes_step ON ingestion_writes(step);

CREATE TABLE ingestion_relations (
  subject_anchor TEXT NOT NULL,
  predicate TEXT NOT NULL CHECK (predicate IN ('supersedes','derived_from')),
  object_anchor TEXT NOT NULL,
  created TEXT NOT NULL,
  inactive INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (subject_anchor, predicate, object_anchor)
);

INSERT INTO ingestion_inbox(
  id, idem_key, source, source_ref, lane, payload, payload_schema, content_hash,
  envelope, project_snapshot, project_candidates, state, owner_epoch, versions, created_at
) SELECT id, idem_key, source, source_ref, lane, payload, payload_schema, content_hash,
         envelope, project_snapshot, project_candidates, state, owner_epoch, versions, created_at
  FROM ingestion_inbox_v1;
INSERT INTO ingestion_units(
  unit_id, candidate_id, claim_group, decision, destination, project, action, reason,
  state, merged_into, attempts, next_attempt_at, error_class, error_fingerprint,
  owner_epoch, updated_at
) SELECT unit_id, candidate_id, claim_group, decision, destination, project, action, reason,
         state, merged_into, attempts, next_attempt_at, error_class, error_fingerprint,
         owner_epoch, updated_at
  FROM ingestion_units_v1;
INSERT INTO ingestion_writes SELECT * FROM ingestion_writes_v1;
INSERT INTO ingestion_relations SELECT * FROM ingestion_relations_v1;

DROP TABLE ingestion_units_v1;
DROP TABLE ingestion_writes_v1;
DROP TABLE ingestion_relations_v1;
DROP TABLE ingestion_inbox_v1;
"""


def ingestion_db_path() -> Path:
    """Return the CDF database path, honoring ``SWARM_DATA_DIR``."""
    return get_app_data_dir() / DB_FILENAME


def _pragma_value(conn: sqlite3.Connection, name: str):
    row = conn.execute(f"PRAGMA {name}").fetchone()
    return row[0] if row else None


def _assert_pragmas(conn: sqlite3.Connection) -> None:
    expected = {"auto_vacuum": 2, "journal_mode": "wal", "synchronous": 1}
    for name, value in expected.items():
        actual = _pragma_value(conn, name)
        if isinstance(actual, str):
            actual = actual.lower()
        if actual != value:
            raise sqlite3.DatabaseError(f"PRAGMA {name} expected {value!r}, got {actual!r}")


def _unsupported(version: int) -> sqlite3.DatabaseError:
    text = f"unsupported ingestion schema {version}"
    if version > SCHEMA_V2_VERSION:
        text += (f": this version of SwarmAI knows up to {SCHEMA_V2_VERSION}, a newer one migrated "
                 "this store; update SwarmAI to open it")
    return sqlite3.DatabaseError(text)


#: held by this process's openers from their look at the file to their first read of it, and
#: while the file is moved away or connected to under the store's lock (``_connect_here``)
_OPENING = threading.Lock()


def _file_id(path: Path) -> "tuple[int, int] | None":
    """Which file is at *path* (device and inode); None: none, or an empty one."""
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    return (st.st_dev, st.st_ino) if st.st_size else None


def _connect_here(path: Path, mode: str, busy_timeout_ms: int):
    """The file at *path* connected and read once: (connection, its user_version, or the
    sqlite3.Error the read met); None when there is no store, or the file was moved away
    meanwhile. Never creates one.

    One step, because SQLite opens the file at connect but its -wal and -shm by name at the
    first read. When a corrupt store is isolated and made again between the two, the connection
    holds the old file with the new store's -wal and would checkpoint one into the other; so
    the file at *path* must still be the one opened, whatever the read said. Closing such a
    connection also drops every lock this process has on the new store (POSIX locks are the
    process's), so within a process nobody moves the file or connects to a new one meanwhile."""
    with _OPENING:
        opened = _file_id(path)
        if opened is None:
            return None
        conn = None
        try:
            conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode={mode}", uri=True,
                                   timeout=busy_timeout_ms / 1000, isolation_level=None)
            conn.row_factory = sqlite3.Row
            conn.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)}")
            found = _pragma_value(conn, "user_version")
        except sqlite3.Error as exc:
            found = exc
        except BaseException:
            if conn is not None:
                conn.close()
            raise
        if _file_id(path) != opened or getattr(found, "sqlite_errorcode", None) == sqlite3.SQLITE_CANTOPEN:
            if conn is not None:
                conn.close()
            return None
        return conn, found


def _open_current(path: Path, busy_timeout_ms: int) -> sqlite3.Connection | None:
    """The store when it is there and current, opened without the lock; None when it has to be
    created, migrated or isolated (or another opener is doing that now), which the caller
    decides under the lock, where a file that really cannot be opened raises. A store of a
    newer version, a busy one and any other fault raise as they are."""
    here = _connect_here(path, "rw", busy_timeout_ms)
    if here is None:
        return None
    conn, found = here
    try:
        if isinstance(found, sqlite3.Error):
            raise found
        if found == SCHEMA_V2_VERSION:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            _assert_pragmas(conn)
            conn.execute("PRAGMA foreign_keys=ON")
            return conn
        if found > SCHEMA_V2_VERSION:
            raise _unsupported(found)
    except BaseException as exc:
        if conn is not None:
            conn.close()
        if _is_corruption(exc):
            return None
        raise
    conn.close()
    return None


def _is_unmade(conn: sqlite3.Connection) -> bool:
    """A store whose creator died between the first PRAGMA and the schema's COMMIT: a file with
    a header, no version and no table."""
    return (_pragma_value(conn, "user_version") == 0
            and conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0] == 0)


def _create(path: Path, busy_timeout_ms: int) -> sqlite3.Connection:
    """Open the store, creating or migrating it first when needed. Only under the store's lock."""
    existed = path.exists()
    with _OPENING:
        conn = sqlite3.connect(path, timeout=busy_timeout_ms / 1000, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)}")
        if not existed or path.stat().st_size == 0 or _is_unmade(conn):
            for name, value in PRAGMAS:
                conn.execute(f"PRAGMA {name}={value}")
                _assert_one_pragma(conn, name)
            script = (
                f"BEGIN IMMEDIATE;\n{SCHEMA_DDL}\n{_V2_MIGRATION_DDL}\n{SCHEMA_V2_DDL}\n"
                f"{_USAGE_SCHEMA_DDL}\n{_V6_DDL}\n{_V7_DDL}\n{_V8_DDL}\n{_V9_DDL}\n{_V10_DDL}\n{_V11_DDL}\n{_V12_DDL}\n{_V13_DDL}\n"
                f"PRAGMA user_version={SCHEMA_V2_VERSION};\nCOMMIT;"
            )
            try:
                conn.executescript(script)
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        else:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            version = _pragma_value(conn, "user_version")
            # the steps an existing store at *version* still needs, in order
            steps = {
                SCHEMA_VERSION: f"{_V2_MIGRATION_DDL}\n{SCHEMA_V2_DDL}\n{_USAGE_SCHEMA_DDL}\n"
                                f"{_V6_DDL}\n{_V7_DDL}\n{_V8_DDL}\n{_V9_DDL}\n{_V10_DDL}\n{_V11_DDL}\n{_V12_DDL}\n{_V13_DDL}",
                3: f"{SCHEMA_V2_DDL}\n{_USAGE_SCHEMA_DDL}\n{_V6_DDL}\n{_V7_DDL}\n{_V8_DDL}\n{_V9_DDL}\n{_V10_DDL}\n{_V11_DDL}\n{_V12_DDL}\n{_V13_DDL}",
                6: f"{_V7_DDL}\n{_V8_DDL}\n{_V9_DDL}\n{_V10_DDL}\n{_V11_DDL}\n{_V12_DDL}\n{_V13_DDL}",
                7: f"{_V8_DDL}\n{_V9_DDL}\n{_V10_DDL}\n{_V11_DDL}\n{_V12_DDL}\n{_V13_DDL}",
                8: f"{_V9_DDL}\n{_V10_DDL}\n{_V11_DDL}\n{_V12_DDL}\n{_V13_DDL}",
                9: f"{_V10_DDL}\n{_V11_DDL}\n{_V12_DDL}\n{_V13_DDL}",
                10: f"{_V11_DDL}\n{_V12_DDL}\n{_V13_DDL}",
                11: f"{_V12_DDL}\n{_V13_DDL}",
                12: _V13_DDL,
            }
            steps[4] = steps[5] = steps[3]
            if version in steps and SCHEMA_V2_VERSION == 13:
                backup = _backup_before_migration(conn, path, int(version))
                _drop_older_migration_backups(path, backup, f"v{SCHEMA_V2_VERSION}-from-v{version}")
                conn.executescript(
                    f"BEGIN IMMEDIATE;\n{steps[version]}\n"
                    f"PRAGMA user_version={SCHEMA_V2_VERSION};\nCOMMIT;"
                )
                _drop_older_migration_backups(path, backup)
                if int(version) < 11:
                    # v11 released the settled plans' bytes: give the pages back to the
                    # file system (auto_vacuum is INCREMENTAL). executescript runs a statement to
                    # its end; execute() stops at the first step, one page, where the PRAGMA
                    # returns no row (SQLite 3.55)
                    try:
                        conn.executescript("PRAGMA incremental_vacuum;")
                    except sqlite3.OperationalError as exc:
                        # the store is migrated and open to others, one of them writing: the
                        # daily cleanup (worker.cleanup_expired) gives the pages back
                        logger.warning("ingestion store: space not given back yet: %s", exc)
        _assert_pragmas(conn)
        version = _pragma_value(conn, "user_version")
        if version != SCHEMA_V2_VERSION:
            raise _unsupported(version)
        conn.execute("PRAGMA foreign_keys=ON")
        return conn
    except BaseException:
        conn.close()
        if not existed:
            _remove_database_files(path)
        raise


def _assert_one_pragma(conn: sqlite3.Connection, name: str) -> None:
    expected = {"auto_vacuum": 2, "journal_mode": "wal", "synchronous": 1}[name]
    actual = _pragma_value(conn, name)
    if isinstance(actual, str):
        actual = actual.lower()
    if actual != expected:
        raise sqlite3.DatabaseError(f"PRAGMA {name} did not take effect")


def _remove_database_files(path: Path) -> None:
    for candidate in (path, Path(str(path) + "-wal"), Path(str(path) + "-shm")):
        candidate.unlink(missing_ok=True)


def _is_corruption(exc: BaseException) -> bool:
    from core.data_safety import is_corruption_error
    return is_corruption_error(exc)


def _rename(src: Path, dest: Path, wait_s: float = 2.0) -> None:
    """Rename; on Windows, which refuses it while a file is open, wait a moment for the other
    openers that have just found the store corrupt to close it."""
    end = time.monotonic() + wait_s
    while True:
        try:
            src.rename(dest)
            return
        except PermissionError:
            if os.name != "nt" or time.monotonic() >= end:
                raise
        time.sleep(0.05)


def _isolate_corrupt(path: Path) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    isolated = path.with_name(f"{path.name}.corrupt-{stamp}")
    _rename(path, isolated)
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(path) + suffix)
        if sidecar.exists():
            _rename(sidecar, Path(str(isolated) + suffix))
    return isolated


#: connect_rw's own busy timeout
BUSY_TIMEOUT_MS = 5000


def connect_rw(*, busy_timeout_ms: int = BUSY_TIMEOUT_MS) -> sqlite3.Connection:
    """Open the writable CDF store, creating or recovering it when needed. While another opener
    does that, waits for it; a caller that asked for a shorter busy timeout than the default
    is on a budget and waits that long, then gets the "database is locked" of a busy store."""
    path = ingestion_db_path()
    conn = _open_current(path, busy_timeout_ms)
    if conn is not None:
        return conn
    path.parent.mkdir(parents=True, exist_ok=True)
    with store_lock(path, None if busy_timeout_ms >= BUSY_TIMEOUT_MS else busy_timeout_ms / 1000):
        try:
            return _create(path, busy_timeout_ms)
        except sqlite3.DatabaseError as exc:
            # judged on the store as it is under the lock: one another opener isolated and
            # made again a moment ago opened above, and is never isolated a second time
            if not path.exists() or not _is_corruption(exc):
                raise
            with _OPENING:
                isolated = _isolate_corrupt(path)
            conn = _create(path, busy_timeout_ms)
            now = datetime.now(timezone.utc).isoformat()
            detail = json.dumps({"isolated_path": str(isolated), "reason": str(exc)}, ensure_ascii=False)
            conn.execute(
                "INSERT INTO ingestion_events(at, kind, detail) VALUES (?, 'restored_orphan', ?)",
                (now, detail),
            )
            return conn


def connect_ro() -> sqlite3.Connection:
    """Open the existing CDF store read-only; never create a database file."""
    path = ingestion_db_path()
    here = _connect_here(path, "ro", BUSY_TIMEOUT_MS)
    if here is None:
        # one more look when another opener has just put a new store there
        here = _connect_here(path, "ro", BUSY_TIMEOUT_MS)
    if here is None:
        if _file_id(path) is not None:
            # there and not to be opened (permissions, no file handle left): "no store" is an
            # answer to its readers, and untrusted_fence would then fence nothing
            raise sqlite3.OperationalError(f"unable to open database file: {path}")
        raise FileNotFoundError(path)
    conn, found = here
    if conn is None:
        raise found
    conn.execute("PRAGMA query_only=ON")
    if _pragma_value(conn, "query_only") != 1:
        conn.close()
        raise sqlite3.DatabaseError("query_only did not take effect")
    return conn
