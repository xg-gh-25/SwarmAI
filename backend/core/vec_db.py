"""Shared recall DB connection helper (FTS5, pure keyword — NO vector).

Centralizes the sqlite3 connection pattern used by the Knowledge Library,
Transcript index, and Recall Engine. Recall is pure FTS5+BM25 (the sqlite-vec
vector leg was removed 2026-08-14 — see PRI11: FTS5-only, zero-embedding is the
intended architecture). This module NO LONGER loads any vector extension; it is
a plain sqlite3 connection factory with the WAL + busy_timeout PRAGMAs the recall
callers rely on.

Filename kept as ``vec_db`` for import-path stability across the many callers;
the "vec" is historical — there is no vector code here anymore.

Public symbols:

- ``open_vec_db``   — Context manager yielding a sqlite3.Connection (FTS5-ready).
                      ALWAYS yields a real connection (never None on success) —
                      the old "None if sqlite-vec missing" path was a silent
                      single-point-of-failure that killed FTS5 recall when an
                      unrelated dependency was absent (Gate-1 run_f8675981).
"""

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Generator, Optional

# Default database path (all SwarmAI data lives under ~/.swarm-ai/)
from jobs.paths import DB_PATH as _DEFAULT_DB_PATH


@contextmanager
def open_vec_db(
    db_path: Optional[Path] = None,
    busy_timeout_ms: int = 30000,
) -> Generator[Optional[sqlite3.Connection], None, None]:
    """Open a plain sqlite3 connection (FTS5-ready) for recall/indexing.

    Usage::

        from core.vec_db import open_vec_db

        with open_vec_db() as conn:
            # conn is always a live connection here; a connect/PRAGMA failure
            # RAISES rather than yielding None. (An `if conn is None` guard is
            # harmless but now unreachable on this path.)
            # ... use conn with the FTS5 tables ...

    Args:
        db_path: Override database path (default: ~/.swarm-ai/data.db).
        busy_timeout_ms: SQLite busy_timeout (default 30000). A LATENCY-BOUNDED
            caller (e.g. synchronous recall under a wait_for disaster cap) MUST
            pass a value SHORTER than its cap, so a sqlite write-lock wait cannot
            out-hang the cap — otherwise the cap is theater (asyncio wait_for
            cannot cancel a to_thread C-level sqlite block). (run_4d06640b B3)

    Yields:
        A live sqlite3.Connection. NEVER yields None — a connect or PRAGMA-setup
        failure RAISES (loud-on-degradation), it is not swallowed into a silent
        empty-recall. (Callers may still guard ``if conn is None`` defensively;
        that branch is now unreachable on this path.)
    """
    path = db_path or _DEFAULT_DB_PATH
    # All fallible setup happens BEFORE the yield so a failure PROPAGATES (loud —
    # honoring this module's loud-on-degradation principle) instead of silently
    # yielding None → empty recall (the silent-dead-path class removed elsewhere).
    # sqlite3.connect + these PRAGMAs are the only fallible steps; there is no
    # optional-dependency reason to swallow them (the sqlite-vec leg is gone).
    conn = sqlite3.connect(str(path))
    # busy_timeout: WAL allows concurrent readers but a SINGLE writer. Writers
    # (context_health index sync) can overlap; without a timeout the loser gets an
    # immediate SQLITE_BUSY → OperationalError, aborting a batch mid-sync. Default
    # 30s waits the lock out; a latency-bounded caller passes a shorter value so a
    # lock wait cannot exceed its disaster cap (run_4d06640b).
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)}")
    except Exception:
        conn.close()  # don't leak the fd on a setup failure — then re-raise (loud)
        raise
    try:
        yield conn
    finally:
        conn.close()
