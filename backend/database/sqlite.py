"""SQLite database client for local desktop storage."""
from __future__ import annotations

import aiosqlite
import asyncio
import contextvars
import json
import logging
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional, Sequence, TypeVar, Generic, ClassVar
from uuid import uuid4

from config import get_app_data_dir
from utils.file_lock import store_lock
from database.base import BaseTable, BaseDatabase

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=dict)


def dumps_json(value) -> str:
    """THE single JSON encoder for anything stored in a DB TEXT column.

    ``ensure_ascii=False`` is the whole point: the stdlib default escapes every
    non-ASCII character to ``\\uXXXX``, so a Chinese message was stored as ASCII
    escapes. That is not merely ugly — ``messages_fts`` is an **external-content**
    FTS5 index over ``messages.content``, so it indexed the escape tokens and no
    Chinese query could ever match a third of recorded history (run_a7587134).

    Use this instead of a bare ``json.dumps`` for EVERY write door that targets a
    DB column. Two doors write ``messages.content`` — this table's
    ``_serialize_value`` and ``core.session_pending``'s raw ``INSERT`` — and a
    second, independently-decided encoding policy is exactly how the defect
    recurs when a third door is added. One authority, no drift.

    Read-compatible in both directions: ``json.loads`` parses the escaped and raw
    forms to the identical object, so a corpus holding a mix of both reads fine
    and this fix needs no coordinated migration.
    """
    return json.dumps(value, ensure_ascii=False)

# Constants
DEFAULT_AUDIT_LOG_LIMIT: int = 100


class _WALConnection:
    """Wrapper around aiosqlite.connect that enables WAL mode and busy timeout.

    WAL (Write-Ahead Logging) mode allows readers and writers to operate
    concurrently without blocking each other — critical when multiple
    chat sessions save messages in parallel.

    WAL mode is set once per db_path per process (it persists in the DB file).
    Busy timeout (100ms) is short — just enough to handle brief lock
    contention.  Application-level retry (SQLiteTable.put: 50+200+500ms)
    controls the actual backoff strategy.  Previously this was 5000ms which
    meant SQLite's internal wait dominated and app retries never fired.
    Total worst-case: 100ms (SQLite) × 3 attempts + 750ms (app sleep) ≈ 1050ms.
    """

    # Class-level set: tracks which db_paths have had WAL mode enabled
    # this process.  WAL persists in the DB file, so this is idempotent
    # across restarts.
    _wal_initialized: ClassVar[set] = set()

    def __init__(self, db_path: str):
        self._db_path = db_path
        self._conn = None

    async def __aenter__(self):
        self._conn = await aiosqlite.connect(self._db_path)
        # Enable WAL mode if not already done for this db_path in this process.
        if self._db_path not in _WALConnection._wal_initialized:
            await self._conn.execute("PRAGMA journal_mode=WAL")
            await self._conn.execute("PRAGMA busy_timeout=5000")
            # Checkpoint every 1000 pages (~4MB) to prevent WAL bloat.
            # Without this, WAL grows unbounded until a reader closes.
            await self._conn.execute("PRAGMA wal_autocheckpoint=1000")
            _WALConnection._wal_initialized.add(self._db_path)
            logger.info("SQLite WAL mode enabled for %s", self._db_path)
        else:
            # Still set busy_timeout per connection (not persisted in DB file)
            await self._conn.execute("PRAGMA busy_timeout=5000")
        return self._conn

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self._conn:
            await self._conn.__aexit__(exc_type, exc_val, exc_tb)


class PoolBorrowTimeout(Exception):
    """Raised when a read-pool borrow can't be satisfied within borrow_timeout.

    This is BACKPRESSURE / liveness signalling, NOT the O030 disaster-recovery
    timeout antipattern: its job is to convert a silent forever-hang (all read
    connections stuck) into a loud, catchable error so a slow/hung read can
    never deadlock the request path. It does not truncate legitimate in-progress
    work — the holder keeps its connection; only the *waiter* gives up.
    """


class _ConnectionPool:
    """Bounded aiosqlite connection pool: 1 write connection + N read connections.

    ROOT-CAUSE FIX (run_7e8a2030): the old model did ``aiosqlite.connect()`` on
    every DB op, and aiosqlite spawns ONE OS worker-thread per connection. Under
    concurrent load (multi-tab + background hooks) this spawned 20+ short-lived
    threads (live probe: 20 concurrent connects → peak 21 threads), starving the
    default asyncio executor so even a 2s-capped ``/health`` DB check could not get
    SCHEDULED → request queued → round-trip >3s → Rust watchdog false "offline".
    A bounded pool caps threads at ``1 + read_size`` (probe: 20 ops → peak ~5).

    Design (matches aiosqlite + WAL's real concurrency model):
    - **1 persistent WRITE connection** serialized by an ``asyncio.Lock``. SQLite
      already serializes writers via the file lock, so a single write conn adds no
      artificial bottleneck — it just removes connect+PRAGMA churn and SQLITE_BUSY
      thrash between our OWN writers.
    - **N persistent READ connections** in an ``asyncio.Queue`` (borrow/return). WAL
      lets readers run concurrently with the writer, so reads never block on writes.
    - WAL PRAGMA is set ONCE per connection at creation (not per-op).
    - ``borrow()`` is an async context manager; the connection is ALWAYS returned
      (try/finally) even if the caller raises — no leak.

    aiosqlite connections are safe for SEQUENTIAL borrowers (each op serializes
    through the connection's own worker thread+queue); the pool guarantees a
    connection is owned by at most one task at a time, so interleaved-cursor
    corruption is impossible.
    """

    # Default read-pool size. 4 absorbed 20 concurrent ops at peak 5 threads in
    # the live probe; raised to 6 for the 24/7 daemon where persistent background
    # readers (readiness sampler 10s, TopBar 30s poll, streaming-state 15s reconcile,
    # cold-resume history loads) co-exist with 1-4 tabs — 4 could momentarily
    # saturate on a multi-tab reconnect burst. WAL reads are cheap; 6 still caps
    # threads far below the old unbounded per-connect model. (Meta-review LOW.)
    DEFAULT_READ_SIZE: int = 6
    # Backpressure bound on a read borrow. A read that can't get a connection in
    # this window raises PoolBorrowTimeout rather than hanging the request path.
    DEFAULT_BORROW_TIMEOUT: float = 10.0

    def __init__(self, db_path: str, read_size: int | None = None):
        self._db_path = str(db_path)
        self._read_size = read_size if read_size is not None else self.DEFAULT_READ_SIZE
        self.borrow_timeout: float = self.DEFAULT_BORROW_TIMEOUT
        self._write_conn: aiosqlite.Connection | None = None
        self._write_lock = asyncio.Lock()
        self._start_lock = asyncio.Lock()  # guards start() against concurrent first-borrows
        self._read_pool: asyncio.Queue = asyncio.Queue()
        self._all_conns: list[aiosqlite.Connection] = []
        self._connecting: set[aiosqlite.Connection] = set()
        self._read_created = 0  # how many read conns created so far (lazy grow ≤ read_size)
        self._started = False
        self._closed = False

    #: How long ending a connecting connection's worker may take (a teardown path:
    #: the worker finishes the connect it is running, then the stop).
    END_WORKER_S: float = 2.0

    @classmethod
    async def _end_worker(cls, conn: aiosqlite.Connection) -> None:
        """End a connection's NON-daemon worker thread and wait for it while this
        loop runs (an answer to a loop that has closed makes the worker raise).
        aiosqlite stops it itself when its connect fails or is cancelled
        (``_running`` is then False); stopping twice would wait for an answer the
        exited worker never sends, so only stop a running one. ``_running`` and
        ``_thread`` are aiosqlite internals (0.22): without them this only stops."""
        thread = getattr(conn, "_thread", None)
        if getattr(conn, "_running", True):
            conn.stop()
        if thread is None:
            return
        deadline = time.monotonic() + cls.END_WORKER_S
        while thread.is_alive() and time.monotonic() < deadline:
            await asyncio.sleep(0.01)
        if thread.is_alive():
            logger.warning("pool: a connection worker did not end within %.0fs", cls.END_WORKER_S)

    async def _new_conn(self) -> aiosqlite.Connection:
        # Tracked from before the connect until it joins the pool: a borrow whose
        # task never resumes (its loop stopped running: a test's loop after the
        # test, a task pending at daemon shutdown) never reaches the append, and
        # close() must still stop the NON-daemon worker thread it started.
        conn = aiosqlite.connect(self._db_path)
        self._connecting.add(conn)
        try:
            await conn
            # WAL + busy_timeout set ONCE per connection at creation. journal_mode=WAL
            # persists in the DB file (idempotent); busy_timeout is per-connection.
            await conn.execute("PRAGMA journal_mode=WAL")
            await conn.execute("PRAGMA busy_timeout=5000")
            await conn.execute("PRAGMA wal_autocheckpoint=1000")
            if self._closed:
                # close() ran while this connect was in flight: it stopped this
                # connection's worker; fail the borrow.
                raise RuntimeError(f"connection pool for {self._db_path} closed during connect")
            self._all_conns.append(conn)
        except BaseException:
            if conn in self._connecting:
                await self._end_worker(conn)
            raise
        finally:
            self._connecting.discard(conn)
        return conn

    async def start(self) -> None:
        """Create the write conn + prime ONE read conn (call at warmup).

        Read connections fill LAZILY up to ``read_size`` on demand (see the read
        borrow path): priming all N eagerly cost ~5 connects on every short-lived
        pool (notably each test's per-loop pool), for no benefit when only 1-2
        reads are in flight. One primed read conn keeps the common single-reader
        path fast; the pool grows to the cap only under real concurrency.
        """
        # Double-checked under _start_lock: two concurrent first-borrows both see
        # _started=False, but the first _new_conn() await is a yield point — without
        # the lock the second borrow would race past the check and double-create the
        # write conn + double-fill the read pool. The lock serializes; the re-check
        # inside makes the loser a no-op.
        if self._started:
            return
        async with self._start_lock:
            if self._started:
                return
            # Transactional: a failed or cancelled second connect closes the first,
            # so a retry starts from nothing (never 2 write conns in _all_conns).
            write = await self._new_conn()
            try:
                read = await self._new_conn()
            except BaseException:
                if write in self._all_conns:
                    self._all_conns.remove(write)
                    try:
                        await write.close()
                    except Exception as exc:  # noqa: BLE001 - already failing
                        logger.debug("pool start: closing the write conn failed: %s", exc)
                raise
            self._write_conn = write
            self._read_pool.put_nowait(read)
            self._read_created = 1
            self._started = True
            logger.info(
                "SQLite connection pool started for %s (1 write + lazy read up to %d)",
                self._db_path, self._read_size,
            )

    def borrow(self, readonly: bool = False):
        """Borrow a connection. ``async with pool.borrow(readonly=...) as conn:``.

        readonly=True  → a read connection from the pool (concurrent).
        readonly=False → the single write connection under the write lock (serial).
        Default is WRITE (fail-safe: an ambiguous caller must never be routed to a
        read conn and hit SQLITE_BUSY on a write).
        """
        return _PoolBorrow(self, readonly)

    async def close(self) -> None:
        """Drain + close every pooled connection (graceful teardown / test reset)."""
        if self._closed:
            return
        self._closed = True
        for conn in self._all_conns:
            try:
                await conn.close()
            except Exception as exc:  # pragma: no cover - best-effort teardown
                logger.debug("pool close: conn.close failed: %s", exc)
        self._all_conns.clear()
        # Connections still connecting (their borrow's task may never resume):
        # stop their workers (closes the sqlite handle, ends the thread); the
        # borrow, if it ever resumes, finds the pool closed.
        for conn in list(self._connecting):
            try:
                await self._end_worker(conn)
            except Exception as exc:  # pragma: no cover - best-effort teardown
                logger.debug("pool close: stopping a connecting conn failed: %s", exc)
        self._connecting.clear()
        self._write_conn = None
        self._read_created = 0
        self._started = False


class _PoolBorrow:
    """Async-context-manager returned by ``_ConnectionPool.borrow()``.

    Same ``async with ... as conn`` shape as the legacy ``_WALConnection`` so the
    56 call sites are unchanged (strangler-fig). Guarantees return-to-pool on the
    exception path (AC5) and typed timeout on read-pool exhaustion (AC8).
    """

    def __init__(self, pool: "_ConnectionPool", readonly: bool):
        self._pool = pool
        self._readonly = readonly
        self._conn: aiosqlite.Connection | None = None
        self._is_write = False

    async def __aenter__(self) -> aiosqlite.Connection:
        pool = self._pool
        if pool._closed:
            # Borrow after close() would hand out (or wait forever for) a drained
            # connection. Fail loud instead — a re-borrow on a closed pool is a
            # lifecycle bug (shutdown race), not a normal path. (Meta-review LOW.)
            raise RuntimeError(
                f"connection pool for {pool._db_path} is closed — borrow after close()"
            )
        if not pool._started:
            await pool.start()
        if self._readonly:
            # Fast path: a read conn is already idle in the pool.
            try:
                self._conn = pool._read_pool.get_nowait()
                return self._conn
            except asyncio.QueueEmpty:
                pass
            # Lazy grow: if we haven't hit read_size yet, create one more on demand
            # rather than pre-allocating all N at start (keeps short-lived pools cheap).
            if pool._read_created < pool._read_size:
                pool._read_created += 1
                try:
                    self._conn = await pool._new_conn()
                except BaseException:
                    # the slot was never filled: give it back, or the pool counts
                    # a connection it lacks and later borrows wait out the timeout
                    if not pool._closed:
                        pool._read_created -= 1
                    raise
                return self._conn
            # At capacity and all busy: wait for a return, with a backpressure bound.
            try:
                self._conn = await asyncio.wait_for(
                    pool._read_pool.get(), timeout=pool.borrow_timeout
                )
            except asyncio.TimeoutError as exc:
                raise PoolBorrowTimeout(
                    f"read-pool borrow timed out after {pool.borrow_timeout}s "
                    f"({pool._db_path}) — all {pool._read_size} read connections busy"
                ) from exc
            return self._conn
        # Write path: acquire the single write connection under the lock.
        self._is_write = True
        await pool._write_lock.acquire()
        self._conn = pool._write_conn
        return self._conn

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        pool = self._pool
        if self._is_write:
            # BEHAVIOR-PRESERVING SAFETY NET: the legacy _WALConnection closed the
            # connection on exit, and sqlite (isolation_level='') implicitly opens a
            # transaction on DML — so any write NOT explicitly committed by the call
            # site was DISCARDED on close. A persistent pooled write conn is NOT
            # closed between borrows, so a dangling uncommitted transaction would
            # leak onto the NEXT borrower (lock held / stale reads). Roll it back on
            # return to reproduce the old "uncommitted work is discarded" semantics
            # exactly and hand the next borrower a clean connection. Committed work
            # is already durable and unaffected.
            conn = self._conn
            if conn is not None:
                try:
                    if conn.in_transaction:
                        await conn.rollback()
                except Exception as exc:  # pragma: no cover - defensive
                    logger.debug("pool write-conn rollback on return failed: %s", exc)
            try:
                pool._write_lock.release()
            except RuntimeError:  # pragma: no cover - defensive
                pass
        elif self._conn is not None:
            # Reset per-connection mutable state before returning to the pool:
            # callers set conn.row_factory = aiosqlite.Row for dict rows, and a
            # persistent pooled conn would leak that factory to the next borrower
            # that expects tuple rows. Reset to the default so each borrow starts
            # clean (shared-mutable-state hygiene surfaced by adversarial review).
            try:
                self._conn.row_factory = None
            except Exception:  # pragma: no cover - defensive
                pass
            # Return the read connection to the pool — ALWAYS, even on exception.
            pool._read_pool.put_nowait(self._conn)
        self._conn = None
        return False  # never suppress exceptions


# ── Module-level connection-pool registry ──────────────────────────────────
# One pool per (db_path, event-loop). Keying on the loop id is REQUIRED for test
# isolation: aiosqlite connections bind to the loop they were created on, and the
# test suite uses a fresh event loop per test — a pool cached across loops would
# hand out connections bound to a dead loop. In production there is exactly one
# long-lived loop, so this degenerates to one pool per db_path.
_POOL_REGISTRY: dict[tuple[str, int], _ConnectionPool] = {}


def _percentile(sorted_values: list[float], pct: float) -> float:
    """Nearest-rank percentile of an ALREADY-SORTED, non-empty list.

    Used by get_recall_metrics_summary — SQLite has no percentile function, so p50/p95
    are computed read-side from the raw latency rows. Nearest-rank (not interpolated):
    for [10,20,30,40,50], p50→30, p95→50. Returns 0.0 for an empty list (defensive; the
    caller only passes non-empty groups). rounded to 0.1ms for a clean UI read-out.
    """
    n = len(sorted_values)
    if n == 0:
        return 0.0
    # nearest-rank: rank = ceil(pct/100 * n), 1-based → index rank-1, clamped.
    import math
    rank = max(1, math.ceil((pct / 100.0) * n))
    idx = min(rank - 1, n - 1)
    return round(float(sorted_values[idx]), 1)


def _get_pool(db_path: str) -> _ConnectionPool:
    """Return the process pool for this db_path on the current event loop.

    Lazily creates (but does not yet start) the pool; the first borrow starts it.
    """
    try:
        loop_id = id(asyncio.get_running_loop())
    except RuntimeError:
        # No running loop → a pool created here would be bound to loop_id=0 and its
        # aiosqlite connections to whatever loop first borrows — a latent
        # dead-loop-binding hazard. In the daemon EVERY pooled call must run on the
        # one running loop, so this branch is a bug signal, not a normal path. Log
        # loudly (observable) rather than silently creating a loop-0 pool.
        # (Meta-review LOW, run_7e8a2030: make the off-loop case visible.)
        loop_id = 0
        logger.warning(
            "sqlite pool requested with NO running event loop (db=%s) — "
            "loop_id=0 fallback; a pooled DB call is running off the daemon loop",
            db_path,
        )
    key = (str(db_path), loop_id)
    pool = _POOL_REGISTRY.get(key)
    if pool is None:
        pool = _ConnectionPool(str(db_path))
        _POOL_REGISTRY[key] = pool
    return pool


async def close_loop_pools() -> None:
    """Drain + close the pools of the RUNNING event loop only: a test's own loop,
    before pytest-asyncio closes it (tests/test_session_injected_turn.py), since
    the autouse reset_database teardown runs on the session loop, after it."""
    try:
        loop_id = id(asyncio.get_running_loop())
    except RuntimeError:
        return
    for key in [k for k in _POOL_REGISTRY if k[1] == loop_id]:
        pool = _POOL_REGISTRY.pop(key)
        try:
            await pool.close()
        except Exception as exc:  # pragma: no cover - best-effort teardown
            logger.debug("close_loop_pools: %s", exc)


async def close_all_pools() -> None:
    """Drain + close every pooled connection across all db_paths/loops.

    Called at daemon shutdown (lifespan) and in test teardown so aiosqlite worker
    threads are joined and no connection leaks across tests.
    """
    pools = list(_POOL_REGISTRY.values())
    _POOL_REGISTRY.clear()
    for pool in pools:
        try:
            await pool.close()
        except Exception as exc:  # pragma: no cover - best-effort teardown
            logger.debug("close_all_pools: %s", exc)


class SQLiteTable(BaseTable[T], Generic[T]):
    """SQLite table implementation of BaseTable interface."""

    def __init__(self, table_name: str, db_path: Path):
        self.table_name = table_name
        self.db_path = db_path

    def _get_connection(self, readonly: bool = False):
        """Borrow a pooled async SQLite connection (WAL mode).

        Strangler-fig: this KEEPS the exact ``async with self._get_connection()
        as conn`` interface the 56 call sites use — it now borrows from the
        per-db_path connection pool instead of opening a fresh
        ``aiosqlite.connect()`` (which spawned 1 OS thread per op → executor
        starvation → /health >3s → false offline; see _ConnectionPool docstring).

        readonly=True  → a concurrent read connection from the pool.
        readonly=False → the single serialized write connection (DEFAULT — an
                         ambiguous/unclassified caller must never write on a read
                         conn). Callers doing only SELECT should pass readonly=True
                         to run concurrently.

        Usage:
            async with self._get_connection(readonly=True) as conn:
                conn.row_factory = aiosqlite.Row
                # use conn
        """
        return _get_pool(str(self.db_path)).borrow(readonly=readonly)

    # Columns that exist only to feed a search index. They are a DERIVED copy of a
    # column already in the row, so returning them doubles a payload while adding
    # no information — and `list_by_session` feeds the chat history API with no
    # response_model, so anything here reaches the client and its logs verbatim.
    # Stripped at this single read chokepoint rather than per-route: every table
    # subclass returns rows through here.
    _INTERNAL_COLUMN_SUFFIX = "_seg"

    def _row_to_dict(self, row: aiosqlite.Row) -> dict:
        """Convert a SQLite row to a dictionary, parsing JSON fields.

        Search-index columns (``*_seg``) are omitted — see
        ``_INTERNAL_COLUMN_SUFFIX``.
        """
        if row is None:
            return None
        result = {k: v for k, v in dict(row).items()
                  if not k.endswith(self._INTERNAL_COLUMN_SUFFIX)}
        # Parse JSON fields (lists and nested objects)
        for key, value in result.items():
            if isinstance(value, str) and (value.startswith('[') or value.startswith('{')):
                try:
                    result[key] = json.loads(value)
                except json.JSONDecodeError:
                    pass
        return result

    def _serialize_value(self, value) -> str | int | float | None:
        """Serialize a value for SQLite storage."""
        if isinstance(value, (list, dict)):
            return dumps_json(value)
        if isinstance(value, datetime):
            return value.isoformat()
        if isinstance(value, bool):
            return 1 if value else 0
        return value

    _PUT_MAX_RETRIES = 3
    _PUT_RETRY_DELAYS = (0.05, 0.2, 0.5)  # exponential-ish, total < 1s

    async def put(self, item: T) -> T:
        """Insert or update an item with retry on transient DB errors.

        Retries up to 3 times on SQLITE_BUSY / OperationalError with
        exponential backoff (50ms → 200ms → 500ms).  Total worst-case
        wait: ~750ms.  Non-transient errors propagate immediately.
        """
        import asyncio

        if "id" not in item:
            item["id"] = str(uuid4())
        if "created_at" not in item:
            item["created_at"] = datetime.now().isoformat()
        item["updated_at"] = datetime.now().isoformat()

        last_error: Exception | None = None
        for attempt in range(self._PUT_MAX_RETRIES):
            try:
                # Refresh updated_at on retry so timestamp reflects actual write time
                if attempt > 0:
                    item["updated_at"] = datetime.now().isoformat()
                return await self._put_once(item)
            except Exception as exc:
                last_error = exc
                err_str = str(exc).lower()
                # Only retry on transient SQLite locking errors.
                # Disk I/O errors are NOT transient (hardware/corruption).
                is_transient = (
                    "database is locked" in err_str
                    or "busy" in err_str
                )
                if not is_transient or attempt >= self._PUT_MAX_RETRIES - 1:
                    raise
                delay = self._PUT_RETRY_DELAYS[min(attempt, len(self._PUT_RETRY_DELAYS) - 1)]
                logger.info(
                    "DB put retry %d/%d for %s (table=%s): %s",
                    attempt + 1, self._PUT_MAX_RETRIES,
                    item.get("id", "?")[:12], self.table_name,
                    str(exc)[:80],
                )
                await asyncio.sleep(delay)

        # Should not reach here, but satisfy type checker
        raise last_error  # type: ignore[misc]

    async def _put_once(self, item: T) -> T:
        """Single put attempt (insert or update)."""
        existing = await self.get(item["id"])

        async with self._get_connection() as conn:
            if existing:
                columns = [k for k in item.keys() if k != "id"]
                set_clause = ", ".join(f"{col} = ?" for col in columns)
                values = [self._serialize_value(item[col]) for col in columns]
                values.append(item["id"])
                await conn.execute(
                    f"UPDATE {self.table_name} SET {set_clause} WHERE id = ?",
                    values
                )
            else:
                columns = list(item.keys())
                placeholders = ", ".join("?" for _ in columns)
                values = [self._serialize_value(item[col]) for col in columns]
                await conn.execute(
                    f"INSERT INTO {self.table_name} ({', '.join(columns)}) VALUES ({placeholders})",
                    values
                )
            await conn.commit()
        return item

    async def get(self, item_id: str) -> Optional[T]:
        """Get an item by ID."""
        async with self._get_connection() as conn:
            conn.row_factory = aiosqlite.Row
            async with conn.execute(
                f"SELECT * FROM {self.table_name} WHERE id = ?",
                (item_id,)
            ) as cursor:
                row = await cursor.fetchone()
                return self._row_to_dict(row) if row else None

    async def list(self, user_id: Optional[str] = None) -> list[T]:
        """List all items, optionally filtered by user_id."""
        async with self._get_connection() as conn:
            conn.row_factory = aiosqlite.Row
            if user_id:
                query = f"SELECT * FROM {self.table_name} WHERE user_id = ? ORDER BY created_at DESC"
                params = (user_id,)
            else:
                query = f"SELECT * FROM {self.table_name} ORDER BY created_at DESC"
                params = ()

            async with conn.execute(query, params) as cursor:
                rows = await cursor.fetchall()
                return [self._row_to_dict(row) for row in rows]

    async def delete(self, item_id: str) -> bool:
        """Delete an item by ID."""
        async with self._get_connection() as conn:
            cursor = await conn.execute(
                f"DELETE FROM {self.table_name} WHERE id = ?",
                (item_id,)
            )
            await conn.commit()
            return cursor.rowcount > 0

    async def update(self, item_id: str, updates: dict) -> Optional[T]:
        """Update an item."""
        if not updates:
            return await self.get(item_id)

        updates["updated_at"] = datetime.now().isoformat()

        async with self._get_connection() as conn:
            columns = list(updates.keys())
            set_clause = ", ".join(f"{col} = ?" for col in columns)
            values = [self._serialize_value(updates[col]) for col in columns]
            values.append(item_id)

            cursor = await conn.execute(
                f"UPDATE {self.table_name} SET {set_clause} WHERE id = ?",
                values
            )
            await conn.commit()

            if cursor.rowcount == 0:
                return None

        return await self.get(item_id)


class SQLiteMessagesTable(SQLiteTable[T], Generic[T]):
    """Specialized SQLite table for messages with session_id querying support.

    A message is never deleted by age. The ``expires_at`` column is no longer
    written or read; the values older rows carry stay as they are."""

    async def put(self, item: T) -> T:
        """Insert or update a message."""
        if "id" not in item:
            item["id"] = str(uuid4())
        if "created_at" not in item:
            item["created_at"] = datetime.now().isoformat()
        item["updated_at"] = datetime.now().isoformat()

        # CJK-searchable index text (run_4ed75215, schema v10). messages_fts
        # indexes `content_seg`, not `content`, because a 2-character Chinese
        # word is unfindable under any FTS5 built-in tokenizer. Populating it
        # HERE — at the write chokepoint — is what keeps the index and its
        # content source in agreement; the triggers only copy the column.
        # Only searchable words are indexed (text blocks + tool summaries), never
        # base64 payloads, signatures, ids or JSON keys -- see
        # core/message_search_text.py.
        if "content" in item:
            # Imported lazily: `core/__init__` eagerly imports the session stack,
            # which imports `database`, so a module-level import here would be
            # circular.
            from core.message_attachments import (
                attachments_dir, externalize_attachments)
            from core.message_search_text import message_content_seg

            # Attachment bytes go to files; the row keeps a reference
            # (core/message_attachments.py). A disk failure must not lose the
            # message, so it falls back to storing the block as it came.
            try:
                item["content"] = externalize_attachments(
                    item["content"], attachments_dir(self.db_path))
            except OSError as exc:
                logger.warning("messages.put: attachment externalize failed, "
                               "storing inline: %s", exc)
            item["content_seg"] = message_content_seg(item["content"])

        existed = False
        if TRANSCRIPT_LISTENERS and not TRANSCRIPT_FEED_SUPPRESSED.get():
            existed = await self.get(item["id"]) is not None
        out = await super().put(item)
        await self._report(item["id"], "update" if existed else "insert")
        return out

    async def _report(self, row_id: str, op: str = "update") -> None:
        """Hand a committed change of this row to the transcript feed (see
        TRANSCRIPT_LISTENERS): the row as the history shows it, with its rev."""
        if not TRANSCRIPT_LISTENERS or TRANSCRIPT_FEED_SUPPRESSED.get():
            return
        try:
            async with self._get_connection(readonly=True) as conn:
                conn.row_factory = aiosqlite.Row
                async with conn.execute(
                    f"SELECT m.*, r.rev AS _rev FROM {self.table_name} m "
                    "LEFT JOIN transcript_revs r ON r.row_id = m.id WHERE m.id = ?", (row_id,)) as cur:
                    raw = await cur.fetchone()
        except Exception:  # noqa: BLE001
            logger.warning("transcript feed read failed row=%s", row_id, exc_info=True)
            return
        if raw is None:
            return
        row = self._row_to_dict(raw)
        _feed({"kind": "message", "session_id": row["session_id"], "rev": row.get("_rev") or 0,
               "pending": row.get("sent") == 0, "op": op,
               "row": {k: row[k] for k in TRANSCRIPT_ROW_FIELDS if k in row}})

    async def delete(self, item_id: str) -> bool:
        """Delete a message; the feed reports the removal."""
        sid = None
        if TRANSCRIPT_LISTENERS and not TRANSCRIPT_FEED_SUPPRESSED.get():
            got = await self.get(item_id)
            sid = (got or {}).get("session_id")
        ok = await super().delete(item_id)
        if ok and sid:
            _feed({"kind": "delete", "session_id": sid, "row_id": item_id,
                   "rev": await _session_rev(self.db_path, sid)})
        return ok

    async def update(self, item_id: str, updates: dict):
        out = await super().update(item_id, updates)
        if out is not None:
            await self._report(item_id)
        return out

    # Root-1 SSOT Phase 2: a user message that arrives while the session is busy
    # is persisted with sent=0 (pending) and drained later. EVERY reader that
    # feeds cold-resume / history / analytics MUST exclude sent=0 rows or an
    # un-delivered message phantom-injects as if the agent already saw it (P3).
    # Rather than patch ~14 call sites, the filter lives here at the chokepoint:
    # the 3 read methods default to sent-only. NULL is treated as sent (pre-v6
    # rows). Callers that genuinely need pending rows pass include_pending=True
    # (session_pending.py uses its own explicit sent=0 queries and is unaffected).
    _PENDING_EXCLUDE_SQL = "(sent IS NULL OR sent != 0)"

    async def list_by_session(
        self, session_id: str, *, include_pending: bool = False, with_rev: bool = False,
    ) -> list[T]:
        """List all messages for a session, ordered by timestamp.

        By default excludes unsent pending rows (sent=0). Pass
        ``include_pending=True`` to return them too. ``with_rev``: each row also
        carries ``_rev``, its transcript rev, read in the same statement as its
        content (so the rev is exactly the version of the content returned).
        """
        sent_clause = "" if include_pending else f" AND {self._PENDING_EXCLUDE_SQL}"
        rev_col = self._rev_col() if with_rev else ""
        async with self._get_connection() as conn:
            conn.row_factory = aiosqlite.Row
            async with conn.execute(
                f"SELECT *{rev_col} FROM {self.table_name} WHERE session_id = ?{sent_clause} "
                f"ORDER BY created_at ASC",
                (session_id,)
            ) as cursor:
                rows = await cursor.fetchall()
                return [self._row_to_dict(row) for row in rows]

    def _rev_col(self) -> str:
        """A column giving each row's transcript rev (schema v15), as ``_rev``."""
        return (f", (SELECT r.rev FROM transcript_revs r WHERE r.row_id = {self.table_name}.id)"
                " AS _rev")

    async def list_session_blocks(self, session_id: str, needles: list[str]) -> list[tuple[str, list]]:
        """``(created_at, blocks)`` of a session's sent rows whose content contains any
        of *needles* (a SQL prefilter on the raw JSON text, e.g. ``'"type": "turn_changes"'``;
        callers check the decoded blocks exactly), oldest first."""
        import json as _json
        if not needles:
            return []
        likes = " OR ".join("content LIKE ?" for _ in needles)
        args = [session_id, *(f"%{n}%" for n in needles)]
        async with self._get_connection() as conn:
            async with conn.execute(
                f"SELECT created_at, content FROM {self.table_name} WHERE session_id = ? "
                f"AND {self._PENDING_EXCLUDE_SQL} AND ({likes}) ORDER BY created_at ASC",
                args,
            ) as cursor:
                rows = await cursor.fetchall()
        out: list[tuple[str, list]] = []
        for created_at, raw in rows:
            try:
                blocks = _json.loads(raw) if isinstance(raw, str) else raw
            except (TypeError, ValueError):
                continue
            if isinstance(blocks, list):
                out.append((str(created_at), blocks))
        return out

    async def update_agent_result(self, session_id: str, tool_use_id: str, subagent: dict) -> bool:
        """Set the ``subagent`` outcome on the stored Agent tool_result ``tool_use_id``
        of a session (a background agent's final status arrives turns later).
        Returns True when a row was updated. The match is narrowed in SQL by the id
        and done exactly on the decoded blocks."""
        import json as _json
        needle = f'%"tool_use_id": "{tool_use_id}"%'
        async with self._get_connection() as conn:
            async with conn.execute(
                f"SELECT id, content FROM {self.table_name} WHERE session_id = ? AND content LIKE ? "
                f"ORDER BY created_at DESC LIMIT 5",
                (session_id, needle),
            ) as cursor:
                rows = await cursor.fetchall()
            for row_id, raw in rows:
                try:
                    blocks = _json.loads(raw) if isinstance(raw, str) else raw
                except (TypeError, ValueError):
                    continue
                if not isinstance(blocks, list):
                    continue
                hit = False
                for blk in blocks:
                    if isinstance(blk, dict) and blk.get("type") == "tool_result" \
                            and blk.get("tool_use_id") == tool_use_id and not blk.get("parent_tool_use_id"):
                        blk["subagent"] = dict(subagent)
                        hit = True
                if hit:
                    await conn.execute(
                        f"UPDATE {self.table_name} SET content = ?, updated_at = ? WHERE id = ?",
                        (self._serialize_value(blocks), datetime.now().isoformat(), row_id),
                    )
                    await conn.commit()
                    break
            else:
                return False
        await self._report(row_id)
        return True

    async def update_permission_decision(self, session_id: str, request_id: str, decision: str,
                                         decided_by: Optional[str] = None) -> bool:
        """Set ``decision`` on the stored ``cmd_permission_request`` block
        ``request_id`` of a session (core/permission_prompt), and who made it
        (``decided_by``: ``person`` / ``host``, the dispatching agent of a Hive run). True
        when a row was updated; a block that already has a decision is left as it is."""
        import json as _json
        needle = f'%"requestId": "{request_id}"%'
        async with self._get_connection() as conn:
            async with conn.execute(
                f"SELECT id, content FROM {self.table_name} WHERE session_id = ? AND content LIKE ? "
                f"ORDER BY created_at DESC LIMIT 5",
                (session_id, needle),
            ) as cursor:
                rows = await cursor.fetchall()
            for row_id, raw in rows:
                try:
                    blocks = _json.loads(raw) if isinstance(raw, str) else raw
                except (TypeError, ValueError):
                    continue
                if not isinstance(blocks, list):
                    continue
                hit = False
                for blk in blocks:
                    if isinstance(blk, dict) and blk.get("type") == "cmd_permission_request" \
                            and blk.get("requestId") == request_id and not blk.get("decision"):
                        blk["decision"] = decision
                        if decided_by in ("person", "host"):
                            blk["decided_by"] = decided_by
                        hit = True
                if hit:
                    await conn.execute(
                        f"UPDATE {self.table_name} SET content = ?, updated_at = ? WHERE id = ?",
                        (self._serialize_value(blocks), datetime.now().isoformat(), row_id),
                    )
                    await conn.commit()
                    break
            else:
                return False
        await self._report(row_id)
        return True

    async def delivered_client_ids(self, session_id: str, client_ids: Sequence[str],
                                   until: str) -> list[str]:
        """Those of *client_ids* whose user message had entered the conversation by *until*
        (local ISO time, this table's clock): delivered, and at a time not later. A queued
        message takes the time a turn took it (session_pending.claim_pending_batch), a
        steered one the time the CLI read it (confirm_steer)."""
        ids = list(client_ids)
        if not ids:
            return []
        marks = ",".join("?" for _ in ids)
        async with self._get_connection() as conn:
            async with conn.execute(
                f"SELECT DISTINCT json_extract(metadata, '$.client_id') FROM {self.table_name} "
                f"WHERE session_id = ? AND role = 'user' AND {self._PENDING_EXCLUDE_SQL} "
                f"AND created_at <= ? AND json_valid(metadata) "
                f"AND json_extract(metadata, '$.client_id') IN ({marks})",
                (session_id, until, *ids),
            ) as cursor:
                return [row[0] for row in await cursor.fetchall()]

    async def read_at(self, session_id: str, client_id: str) -> tuple[Optional[str], bool]:
        """``(when, answered)`` of the user message *client_id*: when it entered the
        conversation (its row's time; None while it waits), and whether the model wrote
        something after it."""
        wrote = " OR ".join(f"""a.content LIKE '%"type": "{kind}"%'""" for kind in
                            ("text", "thinking", "tool_use"))
        async with self._get_connection() as conn:
            async with conn.execute(
                f"SELECT m.created_at, EXISTS (SELECT 1 FROM {self.table_name} a "
                f"WHERE a.session_id = m.session_id AND a.role = 'assistant' "
                f"AND a.created_at >= m.created_at AND ({wrote})) FROM {self.table_name} m "
                f"WHERE m.session_id = ? AND m.role = 'user' AND (m.sent IS NULL OR m.sent != 0) "
                f"AND json_valid(m.metadata) AND json_extract(m.metadata, '$.client_id') = ? "
                f"ORDER BY m.created_at LIMIT 1",
                (session_id, client_id),
            ) as cursor:
                row = await cursor.fetchone()
                return (row[0], bool(row[1])) if row else (None, False)

    async def send_state(self, session_id: str, client_id: str) -> str:
        """Where the user message *client_id* is: ``left`` (it entered the conversation),
        ``waiting`` (queued, or written into a running turn and not read yet) or ``none`` (no
        such message: never accepted, cancelled, or handed back)."""
        async with self._get_connection() as conn:
            async with conn.execute(
                f"SELECT MAX(sent IS NULL OR sent != 0) FROM {self.table_name} "
                f"WHERE session_id = ? AND role = 'user' AND json_valid(metadata) "
                f"AND json_extract(metadata, '$.client_id') = ?",
                (session_id, client_id),
            ) as cursor:
                row = await cursor.fetchone()
        return "none" if row is None or row[0] is None else "left" if row[0] else "waiting"

    async def append_to_turn_row(self, session_id: str, client_id: str, blocks: list) -> bool:
        """Append ``blocks`` to the newest row of a turn (``metadata.client_id``).
        False when the turn has no row yet. One statement: durable at once."""
        import json as _json
        async with self._get_connection() as conn:
            async with conn.execute(
                f"SELECT id, content FROM {self.table_name} WHERE session_id = ? AND role = 'assistant' "
                f"AND json_valid(metadata) AND json_extract(metadata, '$.client_id') = ? "
                f"ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (session_id, client_id),
            ) as cursor:
                row = await cursor.fetchone()
            if row is None:
                return False
            row_id, raw = row
            try:
                existing = _json.loads(raw) if isinstance(raw, str) else raw
            except (TypeError, ValueError):
                return False
            if not isinstance(existing, list):
                return False
            await conn.execute(
                f"UPDATE {self.table_name} SET content = ?, updated_at = ? WHERE id = ?",
                (self._serialize_value(existing + list(blocks)), datetime.now().isoformat(), row_id),
            )
            await conn.commit()
        await self._report(row_id)
        return True

    async def update_question_answers(self, session_id: str, tool_use_id: str, answers: dict,
                                      answered_by: Optional[str] = None) -> bool:
        """Set ``answers`` (and who gave them, ``answered_by``: person or host) on the
        stored ``ask_user_question`` block ``tool_use_id`` (core/question_prompt). True
        when a row changed; an answered block stays."""
        import json as _json
        needle = f'%"toolUseId": "{tool_use_id}"%'
        async with self._get_connection() as conn:
            async with conn.execute(
                f"SELECT id, content FROM {self.table_name} WHERE session_id = ? AND content LIKE ? "
                f"ORDER BY created_at DESC LIMIT 5",
                (session_id, needle),
            ) as cursor:
                rows = await cursor.fetchall()
            for row_id, raw in rows:
                try:
                    blocks = _json.loads(raw) if isinstance(raw, str) else raw
                except (TypeError, ValueError):
                    continue
                if not isinstance(blocks, list):
                    continue
                hit = False
                for blk in blocks:
                    if isinstance(blk, dict) and blk.get("type") == "ask_user_question" \
                            and blk.get("toolUseId") == tool_use_id and not blk.get("answers"):
                        blk["answers"] = dict(answers)
                        if answered_by in ("person", "host"):
                            blk["answered_by"] = answered_by
                        hit = True
                if hit:
                    await conn.execute(
                        f"UPDATE {self.table_name} SET content = ?, updated_at = ? WHERE id = ?",
                        (self._serialize_value(blocks), datetime.now().isoformat(), row_id),
                    )
                    await conn.commit()
                    break
            else:
                return False
        await self._report(row_id)
        return True

    async def list_by_session_paginated(
        self,
        session_id: str,
        limit: Optional[int] = None,
        before_id: Optional[str] = None,
        *,
        include_pending: bool = False,
        with_rev: bool = False,
    ) -> list[T]:
        """List messages for a session with optional cursor-based pagination.

        Supports three modes:
        - **Both limit and before_id**: Return up to ``limit`` messages older
          than the message identified by ``before_id``, using
          ``(created_at, rowid)`` as a stable cursor for tie-breaking when
          multiple messages share the same timestamp.
        - **Only limit**: Return the ``limit`` most recent messages.
        - **Neither** (backward compat): Return all messages in chronological
          order, identical to ``list_by_session()``.

        In all paginated modes the result is returned in chronological
        (ascending) order so callers can append/prepend without re-sorting.

        Args:
            session_id: The session to query.
            limit: Max number of messages to return (most recent first when
                paginating).  Must be between 1 and 200 inclusive.
            before_id: Return only messages created before the message with
                this ID.  Uses ``(created_at, rowid)`` for deterministic
                cursor positioning even when timestamps collide.

        Returns:
            Messages ordered by ``created_at ASC`` (chronological).
        """
        # --- Neither param: backward-compatible full fetch ---
        if limit is None and before_id is None:
            return await self.list_by_session(session_id, include_pending=include_pending,
                                              with_rev=with_rev)

        # Root-1 SSOT Phase 2: exclude sent=0 pending rows by default (P3).
        # NULL treated as sent (pre-v6). The before_id cursor subqueries look up
        # a SPECIFIC row by id (positioning) and are intentionally unfiltered.
        sent_clause = "" if include_pending else f" AND {self._PENDING_EXCLUDE_SQL}"
        rev_col = self._rev_col() if with_rev else ""

        async with self._get_connection() as conn:
            conn.row_factory = aiosqlite.Row

            if before_id is not None and limit is not None:
                # Both limit and before_id: cursor-based page of older messages.
                # SQLite doesn't support tuple comparison directly, so we
                # expand (created_at, rowid) < (cursor_ca, cursor_rowid) into:
                #   (created_at < cursor_ca) OR
                #   (created_at = cursor_ca AND rowid < cursor_rowid)
                query = (
                    f"SELECT *, rowid{rev_col} FROM {self.table_name} "
                    f"WHERE session_id = ?{sent_clause} "
                    f"  AND ("
                    f"    created_at < (SELECT created_at FROM {self.table_name} WHERE id = ?)"
                    f"    OR ("
                    f"      created_at = (SELECT created_at FROM {self.table_name} WHERE id = ?)"
                    f"      AND rowid < (SELECT rowid FROM {self.table_name} WHERE id = ?)"
                    f"    )"
                    f"  ) "
                    f"ORDER BY created_at DESC, rowid DESC "
                    f"LIMIT ?"
                )
                params = (session_id, before_id, before_id, before_id, limit)
            elif limit is not None:
                # Only limit: most recent N messages.
                query = (
                    f"SELECT *, rowid{rev_col} FROM {self.table_name} "
                    f"WHERE session_id = ?{sent_clause} "
                    f"ORDER BY created_at DESC, rowid DESC "
                    f"LIMIT ?"
                )
                params = (session_id, limit)
            else:
                # Only before_id without limit — fetch all older messages.
                query = (
                    f"SELECT *, rowid{rev_col} FROM {self.table_name} "
                    f"WHERE session_id = ?{sent_clause} "
                    f"  AND ("
                    f"    created_at < (SELECT created_at FROM {self.table_name} WHERE id = ?)"
                    f"    OR ("
                    f"      created_at = (SELECT created_at FROM {self.table_name} WHERE id = ?)"
                    f"      AND rowid < (SELECT rowid FROM {self.table_name} WHERE id = ?)"
                    f"    )"
                    f"  ) "
                    f"ORDER BY created_at ASC"
                )
                params = (session_id, before_id, before_id, before_id)

            async with conn.execute(query, params) as cursor:
                rows = await cursor.fetchall()
                results = [self._row_to_dict(row) for row in rows]

            # When fetching with DESC ordering (limit provided), reverse to
            # return chronological order.
            if limit is not None:
                results.reverse()

            return results


    async def delete_by_session(self, session_id: str) -> int:
        """Delete all messages for a session, and in the same transaction the
        compaction summaries derived from them (a summary can quote tool output,
        paths, secrets, so it never outlives its messages). Returns the count of
        messages deleted."""
        async with self._get_connection() as conn:
            cursor = await conn.execute(
                f"DELETE FROM {self.table_name} WHERE session_id = ?",
                (session_id,)
            )
            await conn.execute("DELETE FROM compactions WHERE session_id = ?", (session_id,))
            await conn.commit()
            return cursor.rowcount


    async def count_by_session(self, session_id: str) -> int:
        """Count messages for a session without loading them into memory."""
        async with self._get_connection() as conn:
            cursor = await conn.execute(
                f"SELECT COUNT(*) FROM {self.table_name} WHERE session_id = ?",
                (session_id,),
            )
            row = await cursor.fetchone()
            return row[0] if row else 0

    async def sessions_written_since(self, since: str) -> list[str]:
        """The sessions with a row created at or after *since* (the column's own naive
        local format), read from the (session_id, created_at) index alone."""
        async with self._get_connection() as conn:
            cursor = await conn.execute(
                f"SELECT DISTINCT session_id FROM {self.table_name} WHERE created_at >= ?", (since,))
            return [r[0] for r in await cursor.fetchall() if r[0]]

    async def newest_user_rows(self, session_id: str, limit: int = 50) -> list[dict]:
        """The session's newest user rows, newest first, queued ones included, without
        their content: ``{id, role, created_at, sent, metadata}``."""
        async with self._get_connection() as conn:
            conn.row_factory = aiosqlite.Row
            cursor = await conn.execute(
                f"SELECT id, role, created_at, sent, metadata FROM {self.table_name} "
                "WHERE session_id = ? AND role = 'user' ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (session_id, limit))
            return [self._row_to_dict(row) for row in await cursor.fetchall()]

    async def get_last_by_session(
        self, session_id: str, role: str | None = None,
        *, include_pending: bool = False,
    ) -> dict | None:
        """Return the most recent message for a session, optionally filtered by role.

        By default excludes unsent pending rows (sent=0). Pass
        ``include_pending=True`` to consider them (Root-1 SSOT Phase 2).
        """
        sent_clause = "" if include_pending else f" AND {self._PENDING_EXCLUDE_SQL}"
        async with self._get_connection() as conn:
            conn.row_factory = aiosqlite.Row
            if role:
                query = (
                    f"SELECT * FROM {self.table_name} "
                    f"WHERE session_id = ? AND role = ?{sent_clause} "
                    "ORDER BY created_at DESC LIMIT 1"
                )
                params = (session_id, role)
            else:
                query = (
                    f"SELECT * FROM {self.table_name} "
                    f"WHERE session_id = ?{sent_clause} ORDER BY created_at DESC LIMIT 1"
                )
                params = (session_id,)
            async with conn.execute(query, params) as cursor:
                row = await cursor.fetchone()
                return self._row_to_dict(row) if row else None


class SQLiteMCPServersTable(SQLiteTable[T], Generic[T]):
    """Specialized SQLite table for MCP servers with system resource querying support."""

    async def list_by_system(self) -> list[T]:
        """List all MCP servers where is_system=True."""
        async with self._get_connection() as conn:
            conn.row_factory = aiosqlite.Row
            async with conn.execute(
                f"SELECT * FROM {self.table_name} WHERE is_system = 1 ORDER BY created_at DESC"
            ) as cursor:
                rows = await cursor.fetchall()
                return [self._row_to_dict(row) for row in rows]


class SQLiteChannelSessionsTable(SQLiteTable[T], Generic[T]):
    """Specialized SQLite table for channel sessions with lookup support."""

    async def find_by_external(
        self, channel_id: str, external_chat_id: str, external_thread_id: Optional[str] = None
    ) -> Optional[T]:
        """Find a channel session by external identifiers."""
        async with self._get_connection() as conn:
            conn.row_factory = aiosqlite.Row
            if external_thread_id:
                query = (
                    f"SELECT * FROM {self.table_name} "
                    "WHERE channel_id = ? AND external_chat_id = ? AND external_thread_id = ?"
                )
                params = (channel_id, external_chat_id, external_thread_id)
            else:
                query = (
                    f"SELECT * FROM {self.table_name} "
                    "WHERE channel_id = ? AND external_chat_id = ? AND external_thread_id IS NULL"
                )
                params = (channel_id, external_chat_id)
            async with conn.execute(query, params) as cursor:
                row = await cursor.fetchone()
                return self._row_to_dict(row) if row else None

    async def count_by_channel(self, channel_id: str) -> int:
        """Count sessions for a channel."""
        async with self._get_connection() as conn:
            async with conn.execute(
                f"SELECT COUNT(*) FROM {self.table_name} WHERE channel_id = ?",
                (channel_id,)
            ) as cursor:
                row = await cursor.fetchone()
                return row[0] if row else 0

    async def delete_by_channel(self, channel_id: str) -> int:
        """Delete all sessions for a channel."""
        async with self._get_connection() as conn:
            cursor = await conn.execute(
                f"DELETE FROM {self.table_name} WHERE channel_id = ?",
                (channel_id,)
            )
            await conn.commit()
            return cursor.rowcount

    async def find_stale(self, ttl_seconds: int) -> list[T]:
        """Find all channel sessions idle longer than *ttl_seconds*.

        Used by LifecycleManager to clean up stale channel sessions in
        the background — prevents unbounded accumulation when a user
        never messages a conversation again.
        """
        async with self._get_connection() as conn:
            conn.row_factory = aiosqlite.Row
            # datetime('now', 'localtime') matches the datetime.now().isoformat()
            # writes in gateway._resolve_session (both use local time).
            query = (
                f"SELECT * FROM {self.table_name} "
                "WHERE last_message_at IS NOT NULL "
                "AND datetime(last_message_at) < datetime('now', 'localtime', ?)"
            )
            modifier = f"-{ttl_seconds} seconds"
            async with conn.execute(query, (modifier,)) as cursor:
                rows = await cursor.fetchall()
                return [self._row_to_dict(row) for row in rows]


class SQLiteChannelUserIdentitiesTable(SQLiteTable[T], Generic[T]):
    """Maps platform-specific sender IDs to unified user keys."""


class SQLiteChannelMessagesTable(SQLiteTable[T], Generic[T]):
    """Specialized SQLite table for channel messages."""

    async def list_by_session(self, channel_session_id: str) -> list[T]:
        """List all messages for a channel session."""
        async with self._get_connection() as conn:
            conn.row_factory = aiosqlite.Row
            async with conn.execute(
                f"SELECT * FROM {self.table_name} WHERE channel_session_id = ? ORDER BY created_at ASC",
                (channel_session_id,)
            ) as cursor:
                rows = await cursor.fetchall()
                return [self._row_to_dict(row) for row in rows]


class SQLiteWorkspaceConfigTable(SQLiteTable[T], Generic[T]):
    """Single-row workspace configuration table for the SwarmWS singleton.

    The workspace_config table always has exactly one row with id='swarmws'.
    This replaces the multi-workspace table for the new
    single-workspace model.
    """

    async def get_config(self) -> Optional[T]:
        """Get the singleton workspace config row."""
        async with self._get_connection() as conn:
            conn.row_factory = aiosqlite.Row
            async with conn.execute(
                f"SELECT * FROM {self.table_name} WHERE id = 'swarmws'"
            ) as cursor:
                row = await cursor.fetchone()
                return self._row_to_dict(row) if row else None

class WorkspaceScopedTable(SQLiteTable[T], Generic[T]):
    """Base class for tables with workspace_id filtering.
    
    Subclasses should set:
    - filter_field: The column name to filter by (e.g., 'status', 'focus_type', 'artifact_type')
    - order_by: The ORDER BY clause (default: 'created_at DESC')
    
    This eliminates code duplication across workspace-scoped tables.
    """
    
    filter_field: ClassVar[Optional[str]] = None
    order_by: ClassVar[str] = "created_at DESC"
    
    async def list_by_workspace(
        self, 
        workspace_id: str, 
        filter_value: Optional[str] = None
    ) -> list[T]:
        """List all items for a workspace, optionally filtered by filter_field."""
        async with self._get_connection() as conn:
            conn.row_factory = aiosqlite.Row
            if filter_value and self.filter_field:
                query = f"SELECT * FROM {self.table_name} WHERE workspace_id = ? AND {self.filter_field} = ? ORDER BY {self.order_by}"
                params = (workspace_id, filter_value)
            else:
                query = f"SELECT * FROM {self.table_name} WHERE workspace_id = ? ORDER BY {self.order_by}"
                params = (workspace_id,)
            async with conn.execute(query, params) as cursor:
                rows = await cursor.fetchall()
                return [self._row_to_dict(row) for row in rows]


    async def delete_by_workspace(self, workspace_id: str) -> int:
        """Delete all items for a workspace. Returns count of deleted items."""
        async with self._get_connection() as conn:
            cursor = await conn.execute(
                f"DELETE FROM {self.table_name} WHERE workspace_id = ?",
                (workspace_id,)
            )
            await conn.commit()
            return cursor.rowcount


class SQLiteToDosTable(WorkspaceScopedTable[T], Generic[T]):
    """Specialized SQLite table for ToDos with workspace and status filtering."""

    filter_field: ClassVar[str] = "status"
    order_by: ClassVar[str] = "created_at DESC"

    async def update_if(self, item_id: str, updates: dict, *, status_in: "tuple[str, ...]",
                        review_state_null: bool = False,
                        where_eq: "Optional[dict]" = None) -> bool:
        """ONE conditional UPDATE: applied only while the ToDo's status is in
        *status_in* (and, with *review_state_null*, it has no review_state; with
        *where_eq*, those columns still hold the values the caller read), so a
        person's Confirm / Reject or edit wins over an automatic write. Column names
        come from the caller's code only. True when the row was changed."""
        if not updates or not status_in:
            return False
        updates = {**updates, "updated_at": datetime.now().isoformat()}
        columns = list(updates.keys())
        set_clause = ", ".join(f"{col} = ?" for col in columns)
        values = [self._serialize_value(updates[col]) for col in columns]
        where = f"id = ? AND status IN ({', '.join('?' for _ in status_in)})"
        if review_state_null:
            where += " AND review_state IS NULL"
        eq = list((where_eq or {}).items())
        for col, _v in eq:
            where += f" AND {col} = ?"
        async with self._get_connection() as conn:
            cursor = await conn.execute(
                f"UPDATE {self.table_name} SET {set_clause} WHERE {where}",
                [*values, item_id, *status_in, *(self._serialize_value(v) for _c, v in eq)])
            await conn.commit()
            return cursor.rowcount > 0

    def _row_to_dict(self, row: aiosqlite.Row) -> dict:
        """Same as the base, but keep ``linked_context`` a STRING.

        The base ``_row_to_dict`` auto-``json.loads`` any field whose value
        starts with ``{``/``[`` — great for genuine JSON columns, wrong for
        ``linked_context``, which is a JSON-object *string* by contract
        (``ToDoResponse.linked_context: Optional[str]``; the frontend does
        ``JSON.parse`` on it, the skill ``json.dumps`` it). Left as a dict it
        400s every read path (list/get/update/list_history). Re-serialize it
        back to a string here — the single DB-read boundary all those paths
        share — instead of touching the base method (33 other tables rely on
        its auto-parse). run_61f1b635."""
        result = super()._row_to_dict(row)
        if result is not None:
            lc = result.get("linked_context")
            if isinstance(lc, (dict, list)):
                # ensure_ascii=False so CJK round-trips byte-identically to what
                # the writer stored (JS JSON.stringify + the skill's json.dumps
                # both emit raw UTF-8) — no \uXXXX drift between create and read.
                result["linked_context"] = json.dumps(lc, ensure_ascii=False)
        return result

    async def find_open_by_source_ref(self, source_ref: str, *,
                                      status_in: "tuple[str, ...]",
                                      review_state_null: bool = False) -> Optional[T]:
        """The oldest ToDo whose status is in *status_in* (and, with *review_state_null*,
        that is not in review) and whose ``source_ref`` is exactly *source_ref* (already
        normalized: core/todo_conditions.normalize_source_ref), or None. Reader:
        ``todo_manager.create`` (one open ToDo per source object)."""
        if not source_ref or not status_in:
            return None
        marks = ", ".join("?" for _ in status_in)
        review = " AND review_state IS NULL" if review_state_null else ""
        async with self._get_connection() as conn:
            conn.row_factory = aiosqlite.Row
            async with conn.execute(
                f"SELECT * FROM {self.table_name} WHERE source_ref = ? AND status IN ({marks})"
                f"{review} ORDER BY created_at, rowid LIMIT 1", (source_ref, *status_in)
            ) as cursor:
                row = await cursor.fetchone()
                return self._row_to_dict(row) if row else None

    async def list_with_condition(self, *, status_in: "tuple[str, ...]") -> list[T]:
        """The ToDos whose status is in *status_in* and that carry a ``done_when``,
        oldest first. Reader: ``core.todo_conditions.sweep``."""
        if not status_in:
            return []
        marks = ", ".join("?" for _ in status_in)
        async with self._get_connection() as conn:
            conn.row_factory = aiosqlite.Row
            async with conn.execute(
                f"SELECT * FROM {self.table_name} WHERE done_when IS NOT NULL AND done_when != '' "
                f"AND status IN ({marks}) ORDER BY created_at, rowid", status_in
            ) as cursor:
                rows = await cursor.fetchall()
                return [self._row_to_dict(row) for row in rows]

    async def list_by_status(self, status: str) -> list[T]:
        """List all ToDos with a specific status (across all workspaces)."""
        async with self._get_connection() as conn:
            conn.row_factory = aiosqlite.Row
            async with conn.execute(
                f"SELECT * FROM {self.table_name} WHERE status = ? ORDER BY created_at DESC",
                (status,)
            ) as cursor:
                rows = await cursor.fetchall()
                return [self._row_to_dict(row) for row in rows]


    async def list_history(self, limit: int = 500, window_days: int | None = None) -> list[T]:
        """List todos for the History view — a DIRECT query that BYPASSES the
        todo_manager.list() python-side soft-filter (which hides handled/cancelled
        older than 7 days). Gate-1 E: a confirmed todo in the 7-14d window would be
        silently dropped by list(); History must see it. Ordered most-recent-first.

        Args:
            limit: max rows (default 500).
            window_days: if set, only rows whose updated_at is within N days.
        """
        async with self._get_connection() as conn:
            conn.row_factory = aiosqlite.Row
            if window_days is not None:
                from datetime import datetime, timedelta, timezone
                cutoff = (
                    datetime.now(timezone.utc) - timedelta(days=window_days)
                ).strftime("%Y-%m-%dT%H:%M:%S+00:00")
                sql = (
                    f"SELECT * FROM {self.table_name} WHERE updated_at >= ? "
                    f"ORDER BY updated_at DESC LIMIT ?"
                )
                params: tuple = (cutoff, limit)
            else:
                sql = (
                    f"SELECT * FROM {self.table_name} "
                    f"ORDER BY updated_at DESC LIMIT ?"
                )
                params = (limit,)
            async with conn.execute(sql, params) as cursor:
                rows = await cursor.fetchall()
                return [self._row_to_dict(row) for row in rows]


class SQLiteChatThreadsTable(SQLiteTable[T], Generic[T]):
    """Specialized SQLite table for Chat Threads with workspace and project filtering.

    Supports project-scoped thread queries, global (unassociated) thread
    listing, mid-session thread binding, and context version tracking.

    Validates: Requirements 26.1, 26.4, 26.5, 26.6, 35.1, 35.2, 35.3, 35.4
    """

    async def list_by_workspace(self, workspace_id: str) -> list[T]:
        """List all chat threads for a workspace."""
        async with self._get_connection() as conn:
            conn.row_factory = aiosqlite.Row
            async with conn.execute(
                f"SELECT * FROM {self.table_name} WHERE workspace_id = ? ORDER BY updated_at DESC",
                (workspace_id,)
            ) as cursor:
                rows = await cursor.fetchall()
                return [self._row_to_dict(row) for row in rows]

    async def list_by_project(self, project_id: str) -> list[T]:
        """List all chat threads associated with a specific project.

        Validates: Requirement 26.1
        """
        async with self._get_connection() as conn:
            conn.row_factory = aiosqlite.Row
            async with conn.execute(
                f"SELECT * FROM {self.table_name} WHERE project_id = ? ORDER BY updated_at DESC",
                (project_id,)
            ) as cursor:
                rows = await cursor.fetchall()
                return [self._row_to_dict(row) for row in rows]

    async def list_global(self) -> list[T]:
        """List all chat threads not associated with any project (project_id IS NULL).

        Validates: Requirement 26.4
        """
        async with self._get_connection() as conn:
            conn.row_factory = aiosqlite.Row
            async with conn.execute(
                f"SELECT * FROM {self.table_name} WHERE project_id IS NULL ORDER BY updated_at DESC"
            ) as cursor:
                rows = await cursor.fetchall()
                return [self._row_to_dict(row) for row in rows]

    async def bind_thread(
        self, thread_id: str, task_id: Optional[str], todo_id: Optional[str], mode: str
    ) -> Optional[T]:
        """Bind or rebind a thread to a task/todo mid-session.

        Args:
            thread_id: The thread to bind.
            task_id: Task ID to bind (or None to leave unchanged in 'add' mode).
            todo_id: ToDo ID to bind (or None to leave unchanged in 'add' mode).
            mode: 'replace' overwrites existing task_id/todo_id.
                  'add' only sets fields that are currently NULL.

        Returns:
            The updated thread dict, or None if thread not found.

        Validates: Requirements 35.1, 35.2, 35.3, 35.4
        """
        async with self._get_connection() as conn:
            conn.row_factory = aiosqlite.Row

            # Fetch current thread state
            async with conn.execute(
                f"SELECT * FROM {self.table_name} WHERE id = ?", (thread_id,)
            ) as cursor:
                row = await cursor.fetchone()
                if row is None:
                    return None
                current = dict(row)

            if mode == "replace":
                # Overwrite existing task_id/todo_id with new values
                new_task_id = task_id
                new_todo_id = todo_id
            else:
                # 'add' mode: only set fields that are currently NULL
                new_task_id = task_id if current["task_id"] is None else current["task_id"]
                new_todo_id = todo_id if current["todo_id"] is None else current["todo_id"]

            now = datetime.now().isoformat()
            await conn.execute(
                f"UPDATE {self.table_name} "
                f"SET task_id = ?, todo_id = ?, context_version = context_version + 1, updated_at = ? "
                f"WHERE id = ?",
                (new_task_id, new_todo_id, now, thread_id),
            )
            await conn.commit()

        # Return the updated thread
        return await self.get(thread_id)

    async def increment_context_version(self, thread_id: str) -> int:
        """Increment and return the new context_version for a thread.

        Uses atomic SQL ``context_version + 1`` to avoid race conditions.

        Returns:
            The new context_version value, or -1 if thread not found.

        Validates: Requirement 26.6
        """
        async with self._get_connection() as conn:
            conn.row_factory = aiosqlite.Row
            now = datetime.now().isoformat()
            cursor = await conn.execute(
                f"UPDATE {self.table_name} "
                f"SET context_version = context_version + 1, updated_at = ? "
                f"WHERE id = ?",
                (now, thread_id),
            )
            await conn.commit()

            if cursor.rowcount == 0:
                return -1

            # Read back the new value
            async with conn.execute(
                f"SELECT context_version FROM {self.table_name} WHERE id = ?",
                (thread_id,),
            ) as cur:
                row = await cur.fetchone()
                return row[0] if row else -1


class SQLiteThreadSummariesTable(SQLiteTable[T], Generic[T]):
    """Specialized SQLite table for Thread Summaries.
    
    Thread summaries only have updated_at (no created_at) since they are
    rolling summaries that get updated over time.
    """

    async def put(self, item: T) -> T:
        """Insert or update a thread summary."""
        if "id" not in item:
            item["id"] = str(uuid4())
        item["updated_at"] = datetime.now().isoformat()

        # Get existing item to decide insert vs update
        existing = await self.get(item["id"])

        async with self._get_connection() as conn:
            if existing:
                # Update
                columns = [k for k in item.keys() if k != "id"]
                set_clause = ", ".join(f"{col} = ?" for col in columns)
                values = [self._serialize_value(item[col]) for col in columns]
                values.append(item["id"])

                await conn.execute(
                    f"UPDATE {self.table_name} SET {set_clause} WHERE id = ?",
                    values
                )
            else:
                # Insert
                columns = list(item.keys())
                placeholders = ", ".join("?" for _ in columns)
                values = [self._serialize_value(item[col]) for col in columns]

                await conn.execute(
                    f"INSERT INTO {self.table_name} ({', '.join(columns)}) VALUES ({placeholders})",
                    values
                )

            await conn.commit()
        return item


    async def delete_by_thread(self, thread_id: str) -> int:
        """Delete all summaries for a thread."""
        async with self._get_connection() as conn:
            cursor = await conn.execute(
                f"DELETE FROM {self.table_name} WHERE thread_id = ?",
                (thread_id,)
            )
            await conn.commit()
            return cursor.rowcount


class SQLiteChatMessagesTable(SQLiteTable[T], Generic[T]):
    """Specialized SQLite table for Chat Messages.
    
    Chat messages are immutable once created, so they don't have an updated_at column.
    """

    async def put(self, item: T) -> T:
        """Insert a chat message (messages are immutable, no updates)."""
        if "id" not in item:
            item["id"] = str(uuid4())
        if "created_at" not in item:
            item["created_at"] = datetime.now().isoformat()

        async with self._get_connection() as conn:
            columns = list(item.keys())
            placeholders = ", ".join("?" for _ in columns)
            values = [self._serialize_value(item[col]) for col in columns]

            await conn.execute(
                f"INSERT OR REPLACE INTO {self.table_name} ({', '.join(columns)}) VALUES ({placeholders})",
                values
            )
            await conn.commit()
        return item


    async def delete_by_thread(self, thread_id: str) -> int:
        """Delete all messages for a thread."""
        async with self._get_connection() as conn:
            cursor = await conn.execute(
                f"DELETE FROM {self.table_name} WHERE thread_id = ?",
                (thread_id,)
            )
            await conn.commit()
            return cursor.rowcount


# Schema version history (append-only, never reorder):
# 0 — original (no user_version set, or pre-existing DB)
# 1 — add skill_metrics table (2026-04-09)
# 2 — add token_usage table (2026-04-25)
# 3 — add hive_accounts + hive_instances tables (2026-04-28)
# 4 — add messages_fts virtual table + triggers (2026-04-28)
# 5 — extend messages TTL from 7 days to 90 days (2026-05-02)
# 6 — pending-message contract: messages.sent/pending_seq/claimed_at + idx (2026-06-20)
# 7 — add recall_metrics table (2026-08-09)
# 8 — index recall_metrics(timestamp) so the retention prune range-seeks (2026-08-10)
# 9-11 — hive custom_ami_id; CJK-searchable messages (content_seg + FTS rebuild)
# 12 — compactions table: one row per context compaction + its summary (2026-10-18)
# 13 — drop transcript_chunks / transcript_fts
# 14 — send_requests: one row per send (client_id), the idempotency ledger (2026-10-22)
# 15 — transcript revisions: session_revs + transcript_revs, kept by triggers (2026-10-23)
# 16 — session_inputs: append-only provenance ledger for CDF (2026-10-27)
# 17 — session_inputs.root_id + measured trust for CDF v2 (2026-10-27)
# 18 — usage_ledger: the platform's one record of model usage and spend (2026-10-29)
# 19 — hive_instances.origin_secret (2026-11-04)
# 20 — Inbox: inbox_sources / items / drafts / sends / feedback / trend_summaries (2026-11-20)
# 21 — hive_instances.carrier + runtime_arn: the AgentCore carrier (2026-11-20)
# 22 — hive_instances.idle_stop_minutes: each EC2 Hive's own idle stop (2026-11-24)
# 23 — hive_instances.carrier_config: the SSH-machine carrier's per-machine settings (2026-11-24)
# 24 — hive_instances.active_at: when an EC2 Hive last came up, for its idle stop (2026-11-25)
# 25 — hive_access: one key per person on an EC2 Hive, hash only (2026-11-26)
# 26 — Inbox Bot: inbox_owner_feedback + inbox_drafts.evidence (2026-11-29)
# 27 — inbox_sources.failing_s: pull-window time of a source's current failing streak (2026-11-29)
# 28 — inbox_send_buttons: the Bot DM's single-use Send buttons (2026-11-29)
# 29 — Bots ladder: inbox_drafts.target + target_sha, what a draft was made for (2026-11-29)
# 30 — inbox_drafts.shown_at + shown_sha: a draft the desktop UI displayed (2026-11-29)
# 31 — bot_record_hashes: what the Bots page wrote into a Bot's protected records (2026-12-01)
# 32 — bot_record_hashes baseline of state, watch, definition and visibility (2026-12-01)
# 33 — hive_instances.claim_boot: the boot id of the process that claimed a row (2026-12-18)
# 34 — messages.claim_owner + hive_instances.claim_owner: who holds a claim (core/owner_id) (2026-12-18)
# 35 — hive_instances.request_id: the "Add" click that created a Hive, unique (2026-12-21)
# 36 — todos.done_when, closed_by, source_ref: a ToDo's completion condition (2026-12-23)
# 37 — hive_instances.alias: the short name the person gives a machine (2026-12-24)
# 38 — todos.owner, person_reason, start_when, priority_reason: ToDo admission (2026-12-24)
# 39 — model_waits: chat turns waiting for a model that could not be reached (2026-12-24)
# 40 — inbox_auto_replies: the ledger of automatic Inbox replies (2026-12-28)
CURRENT_SCHEMA_VERSION = 40

#: how long an opener waits for another one that creates or migrates the store. The wait holds
#: the event loop, so main._init_db_bounded's own limit (the same 45 s) cannot end it: a holder
#: that hangs fails this start, and the supervisor starts it again.
MIGRATION_LOCK_WAIT_S = 45.0

#: core/model_wait: one row per session whose turn waits (migration v39)
_MODEL_WAITS_DDL = """
    CREATE TABLE IF NOT EXISTS model_waits (
        session_id TEXT PRIMARY KEY,
        wait_id TEXT NOT NULL,
        kind TEXT NOT NULL,
        outcome_at TEXT NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 0,
        not_before REAL NOT NULL DEFAULT 0,
        enable_skills INTEGER NOT NULL DEFAULT 0,
        enable_mcp INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
    )
"""

#: the ToDo admission columns (migration v38, and the legacy step for a store at version 0)
_TODO_ADMISSION_COLS = {
    "owner": "TEXT CHECK (owner IS NULL OR owner IN ('person','swarm'))",
    "person_reason": "TEXT",
    "start_when": "TEXT",
    "priority_reason": "TEXT",
}

#: core/bots/record_hashes (design 2026-12-01-bots-entry §4A.2 B): one row per write of a
#: Bot's protected records (goal, acceptance, ...) through core.bots.store, the latest version per kind
#: being what the file must hold.
_BOT_RECORD_HASHES_DDL = (
    """CREATE TABLE IF NOT EXISTS bot_record_hashes (
        bot_id TEXT NOT NULL,
        kind TEXT NOT NULL,
        version INTEGER NOT NULL,
        sha256 TEXT NOT NULL,
        at TEXT NOT NULL,
        PRIMARY KEY (bot_id, kind, version)
    )""",
)

#: Inbox tables (v20, core/inbox/store.py, design docs/design/2026-11-20-inbox.md §5). The
#: person's own messages: never in a backup (core/backup_manager.L2_TABLES lists what is),
#: never in the workspace's knowledge folders or a recall index. Times are UTC ISO-8601 of one fixed width, so a
#: string comparison is a time comparison.
_INBOX_DDL = (
    """CREATE TABLE IF NOT EXISTS inbox_sources (
        id TEXT PRIMARY KEY,
        kind TEXT NOT NULL,
        backend TEXT NOT NULL,
        category TEXT NOT NULL CHECK (category IN ('conversation', 'feed')),
        config TEXT NOT NULL DEFAULT '{}',
        enabled INTEGER NOT NULL DEFAULT 1,
        interval_s INTEGER NOT NULL,
        cursor TEXT,
        me TEXT,
        can_send INTEGER NOT NULL DEFAULT 0,
        health TEXT NOT NULL DEFAULT 'ok'
            CHECK (health IN ('ok', 'auth_failed', 'error', 'read_only')),
        fix TEXT NOT NULL DEFAULT '',
        last_pull_at TEXT,
        last_attempt_at TEXT,
        last_error TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS inbox_items (
        id TEXT PRIMARY KEY,
        source_id TEXT NOT NULL,
        external_id TEXT NOT NULL,
        source_kind TEXT NOT NULL,
        thread_key TEXT NOT NULL,
        thread_ref TEXT NOT NULL,
        origin TEXT NOT NULL,
        author TEXT NOT NULL DEFAULT '',
        author_id TEXT NOT NULL DEFAULT '',
        received_at TEXT NOT NULL,
        title TEXT NOT NULL DEFAULT '',
        excerpt TEXT NOT NULL DEFAULT '',
        url TEXT NOT NULL DEFAULT '',
        meta TEXT NOT NULL DEFAULT '{}',
        lane TEXT NOT NULL CHECK (lane IN ('reply', 'proposed', 'aware', 'trend', 'skip')),
        rule_lane TEXT NOT NULL,
        floor TEXT,
        priority INTEGER NOT NULL DEFAULT 3,
        reason TEXT NOT NULL DEFAULT '',
        state TEXT NOT NULL DEFAULT 'open'
            CHECK (state IN ('open', 'replied', 'done', 'dismissed', 'snoozed')),
        snooze_until TEXT,
        triaged_at TEXT,
        answered_at TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE (source_id, external_id)
    )""",
    "CREATE INDEX IF NOT EXISTS idx_inbox_items_lane_state ON inbox_items(lane, state)",
    "CREATE INDEX IF NOT EXISTS idx_inbox_items_thread ON inbox_items(source_id, thread_key)",
    """CREATE TABLE IF NOT EXISTS inbox_drafts (
        id TEXT PRIMARY KEY,
        item_id TEXT NOT NULL,
        text TEXT NOT NULL,
        lang TEXT NOT NULL DEFAULT '',
        note TEXT NOT NULL DEFAULT '',
        model TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_inbox_drafts_item ON inbox_drafts(item_id, created_at)",
    """CREATE TABLE IF NOT EXISTS inbox_sends (
        id TEXT PRIMARY KEY,
        item_id TEXT NOT NULL,
        source_id TEXT NOT NULL,
        draft_id TEXT,
        origin TEXT NOT NULL,
        target TEXT NOT NULL DEFAULT '{}',
        target_sha TEXT NOT NULL DEFAULT '',
        text TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('reserved', 'sent', 'failed', 'unknown')),
        external_msg_id TEXT,
        url TEXT NOT NULL DEFAULT '',
        error TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        sent_at TEXT,
        updated_at TEXT NOT NULL
    )""",
    # at most one send in flight or of unknown outcome per item: a double click, or the
    # same item sent again with edited text, finds this row instead of sending twice
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_inbox_sends_open ON inbox_sends(item_id) "
    "WHERE status IN ('reserved', 'unknown')",
    # one row per message the source assigned an id (a job recording the same comment twice)
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_inbox_sends_msg ON inbox_sends(source_id, external_msg_id) "
    "WHERE external_msg_id IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS idx_inbox_sends_status ON inbox_sends(status, created_at)",
    """CREATE TABLE IF NOT EXISTS inbox_feedback (
        id TEXT PRIMARY KEY,
        item_id TEXT NOT NULL,
        source_id TEXT NOT NULL,
        action TEXT NOT NULL CHECK (action IN ('relane', 'dismiss', 'edit_sent')),
        from_lane TEXT,
        to_lane TEXT,
        created_at TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_inbox_feedback_source ON inbox_feedback(source_id, created_at)",
    # What the person did with an item, with the thread's facts (v26, core/inbox/feedback.py;
    # design 2026-11-27-bots §8.5): the Inbox Bot's measures read it. A table of its own:
    # inbox_feedback's action CHECK admits only its three triage actions, and widening a
    # CHECK in SQLite is a table rebuild. One row per item and action.
    """CREATE TABLE IF NOT EXISTS inbox_owner_feedback (
        id TEXT PRIMARY KEY,
        item_id TEXT NOT NULL,
        source_id TEXT NOT NULL,
        thread_key TEXT NOT NULL DEFAULT '',
        action TEXT NOT NULL CHECK (action IN ('replied', 'dismissed', 'ignored', 'edited')),
        facts TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL,
        UNIQUE (item_id, action)
    )""",
    "CREATE INDEX IF NOT EXISTS idx_inbox_owner_feedback_at ON inbox_owner_feedback(created_at)",
    # One single-use Send button on a line of a Bot's Slack DM to the person (v27; design
    # 2026-11-27-bots §17). The button was removed: nothing writes or reads these rows now,
    # and the table stays as older versions made it. ``secret_sha`` is the sha256
    # of the secret the button carries (the secret itself is only in Slack); the row binds
    # the click to what the line was built for: the Bot, the item, the draft id, the draft
    # text's sha256, the target sha shown, the person's Slack id and the message posted.
    # Consumed once (``consumed_at``), then ``outcome`` says what the click did.
    """CREATE TABLE IF NOT EXISTS inbox_send_buttons (
        id TEXT PRIMARY KEY,
        secret_sha TEXT NOT NULL,
        bot_id TEXT NOT NULL,
        item_id TEXT NOT NULL,
        draft_id TEXT NOT NULL,
        text_sha TEXT NOT NULL,
        target_sha TEXT NOT NULL,
        recipient TEXT NOT NULL,
        label TEXT NOT NULL DEFAULT '',
        link TEXT NOT NULL DEFAULT '',
        channel TEXT NOT NULL DEFAULT '',
        message_ts TEXT,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        consumed_at TEXT,
        outcome TEXT NOT NULL DEFAULT '',
        send_id TEXT,
        updated_at TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_inbox_send_buttons_expires ON inbox_send_buttons(expires_at)",
    """CREATE TABLE IF NOT EXISTS inbox_trend_summaries (
        id TEXT PRIMARY KEY,
        day TEXT NOT NULL,
        generated_at TEXT NOT NULL,
        points TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_inbox_trend_summaries_day ON inbox_trend_summaries(day)",
    # One decision about answering an item automatically (v40, core/inbox/auto_reply; design
    # 2026-12-28-inbox-auto-reply): ``line`` / ``reason`` say which condition stopped it,
    # ``facts`` what it was decided from, ``sources`` what the reply rests on. A decision made
    # again (after a restart during its wait) leaves its row in state ``again``.
    """CREATE TABLE IF NOT EXISTS inbox_auto_replies (
        id TEXT PRIMARY KEY,
        item_id TEXT NOT NULL,
        source_id TEXT NOT NULL,
        mode TEXT NOT NULL CHECK (mode IN ('trial', 'on')),
        state TEXT NOT NULL CHECK (state IN
            ('held', 'would_send', 'waiting', 'sending', 'done', 'stopped', 'again')),
        line TEXT NOT NULL DEFAULT '',
        reason TEXT NOT NULL DEFAULT '',
        facts TEXT NOT NULL DEFAULT '{}',
        text TEXT NOT NULL DEFAULT '',
        sources TEXT NOT NULL DEFAULT '[]',
        due_at TEXT,
        send_id TEXT,
        mark TEXT CHECK (mark IS NULL OR mark IN ('right', 'wrong')),
        told_at TEXT,
        taken_back_at TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_inbox_auto_replies_item ON inbox_auto_replies(item_id) "
    "WHERE state != 'again'",
    "CREATE INDEX IF NOT EXISTS idx_inbox_auto_replies_state ON inbox_auto_replies(state, created_at)",
)

#: usage_ledger (v18). ``kind``: spend rows are what was spent and the only rows any
#: total adds; attribution rows split spend rows (a pipeline run inside a chat turn).
_USAGE_LEDGER_COLUMNS = (
    "at_utc", "machine", "surface", "feature", "session_id", "run_id", "stage", "job_id",
    "dispatch_id", "model", "input", "output", "cache_read", "cache_write", "cost_usd",
    "cost_source", "cli_pid", "cli_cost_total", "kind", "imported", "dedup_key",
)


def _local_midnight_utc() -> str:
    """This machine's local midnight today, as the ledger's UTC ISO text (rows compare as
    strings: every ``at_utc`` is written the same way, ``YYYY-MM-DDTHH:MM:SS+00:00``)."""
    from datetime import datetime, timezone
    local = datetime.now().astimezone()
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).isoformat(timespec="seconds")


def usage_ledger_insert_sql(replace: bool = False) -> str:
    """The one INSERT of usage ledger rows (async pool and sync writers share it): a row
    whose ``dedup_key`` is already there is skipped, or with ``replace`` (attribution
    rows: a later measurement of the same run) updated in place."""
    cols = _USAGE_LEDGER_COLUMNS
    values = ", ".join("?" for _ in cols)
    if not replace:
        return f"INSERT OR IGNORE INTO usage_ledger({', '.join(cols)}) VALUES ({values})"
    update = ", ".join(f"{c}=excluded.{c}" for c in cols if c != "dedup_key")
    return (f"INSERT INTO usage_ledger({', '.join(cols)}) VALUES ({values}) "
            f"ON CONFLICT(dedup_key) DO UPDATE SET {update}")


def usage_ledger_values(rows: list) -> list:
    return [tuple(r.get(c) for c in _USAGE_LEDGER_COLUMNS) for r in rows]


_USAGE_LEDGER_DDL = (
    """CREATE TABLE IF NOT EXISTS usage_ledger (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        at_utc TEXT NOT NULL,
        machine TEXT NOT NULL DEFAULT 'host',
        surface TEXT NOT NULL,
        feature TEXT,
        session_id TEXT, run_id TEXT, stage TEXT, job_id TEXT, dispatch_id TEXT,
        model TEXT,
        input INTEGER NOT NULL DEFAULT 0,
        output INTEGER NOT NULL DEFAULT 0,
        cache_read INTEGER NOT NULL DEFAULT 0,
        cache_write INTEGER NOT NULL DEFAULT 0,
        cost_usd REAL,
        cost_source TEXT NOT NULL DEFAULT 'none',
        cli_pid INTEGER, cli_cost_total REAL,
        kind TEXT NOT NULL DEFAULT 'spend' CHECK (kind IN ('spend', 'attribution')),
        imported INTEGER NOT NULL DEFAULT 0,
        dedup_key TEXT NOT NULL UNIQUE
    )""",
    "CREATE INDEX IF NOT EXISTS idx_usage_ledger_at ON usage_ledger(at_utc)",
    "CREATE INDEX IF NOT EXISTS idx_usage_ledger_session ON usage_ledger(session_id)",
    "CREATE INDEX IF NOT EXISTS idx_usage_ledger_run ON usage_ledger(run_id)",
    "CREATE INDEX IF NOT EXISTS idx_usage_ledger_dispatch ON usage_ledger(dispatch_id)",
)


# ── Transcript feed (core/transcript_feed) ─────────────────────────────────
# A committed transcript change is handed to the registered listeners: the
# messages table reports its writes here, the compactions writes too. A turn's
# own rows (written through core/turn_writer) are not reported — the turn's
# events carry them — so TurnWriter suppresses the feed around its writes.
TRANSCRIPT_LISTENERS: list = []
TRANSCRIPT_FEED_SUPPRESSED = contextvars.ContextVar("transcript_feed_suppressed", default=False)
TRANSCRIPT_ROW_FIELDS = ("id", "session_id", "role", "content", "model", "created_at", "metadata")


def _feed(change: dict) -> None:
    for listener in tuple(TRANSCRIPT_LISTENERS):
        try:
            listener(change)
        except Exception:  # noqa: BLE001 — a listener never fails a write
            logger.warning("transcript listener failed", exc_info=True)


async def _session_rev(db_path, session_id: str) -> int:
    async with _get_pool(str(db_path)).borrow(readonly=True) as conn:
        cursor = await conn.execute("SELECT rev FROM session_revs WHERE session_id = ?", (session_id,))
        row = await cursor.fetchone()
    return int(row[0]) if row else 0


def _rev_bump(session: str, row: str, kind: str) -> str:
    return (f"INSERT INTO session_revs(session_id, rev, deleted_rev) VALUES ({session}, 1, 0) "
            f"ON CONFLICT(session_id) DO UPDATE SET rev = rev + 1; "
            f"INSERT OR REPLACE INTO transcript_revs(row_id, session_id, kind, rev) VALUES "
            f"({row}, {session}, '{kind}', (SELECT rev FROM session_revs WHERE session_id = {session}));")


def _rev_delete(session: str, row: str) -> str:
    return (f"INSERT INTO session_revs(session_id, rev, deleted_rev) VALUES ({session}, 1, 1) "
            f"ON CONFLICT(session_id) DO UPDATE SET rev = rev + 1, deleted_rev = rev + 1; "
            f"DELETE FROM transcript_revs WHERE row_id = {row};")


#: schema v15 (see the migration): the transcript revision tables and triggers
_TRANSCRIPT_REV_DDL = (
    """CREATE TABLE IF NOT EXISTS session_revs (
        session_id TEXT PRIMARY KEY, rev INTEGER NOT NULL, deleted_rev INTEGER NOT NULL DEFAULT 0)""",
    """CREATE TABLE IF NOT EXISTS transcript_revs (
        row_id TEXT PRIMARY KEY, session_id TEXT NOT NULL, kind TEXT NOT NULL, rev INTEGER NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS idx_transcript_revs_session ON transcript_revs(session_id, rev)",
    f"CREATE TRIGGER IF NOT EXISTS messages_rev_insert AFTER INSERT ON messages BEGIN "
    f"{_rev_bump('NEW.session_id', 'NEW.id', 'message')} END",
    f"CREATE TRIGGER IF NOT EXISTS messages_rev_update AFTER UPDATE OF content, sent, metadata "
    f"ON messages BEGIN {_rev_bump('NEW.session_id', 'NEW.id', 'message')} END",
    f"CREATE TRIGGER IF NOT EXISTS messages_rev_delete AFTER DELETE ON messages BEGIN "
    f"{_rev_delete('OLD.session_id', 'OLD.id')} END",
    f"CREATE TRIGGER IF NOT EXISTS compactions_rev_insert AFTER INSERT ON compactions BEGIN "
    f"{_rev_bump('NEW.session_id', 'NEW.id', 'compaction')} END",
    f"CREATE TRIGGER IF NOT EXISTS compactions_rev_update AFTER UPDATE OF summary "
    f"ON compactions BEGIN {_rev_bump('NEW.session_id', 'NEW.id', 'compaction')} END",
    f"CREATE TRIGGER IF NOT EXISTS compactions_rev_delete AFTER DELETE ON compactions BEGIN "
    f"{_rev_delete('OLD.session_id', 'OLD.id')} END",
)


class SQLiteDatabase(BaseDatabase):
    """SQLite database client implementing BaseDatabase interface."""

    # SQL Schema for all tables
    SCHEMA = """
    -- Agents table
    CREATE TABLE IF NOT EXISTS agents (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        description TEXT,
        model TEXT,
        permission_mode TEXT DEFAULT 'default',
        max_turns INTEGER,
        system_prompt TEXT,
        allowed_tools TEXT DEFAULT '[]',
        plugin_ids TEXT DEFAULT '[]',
        allowed_skills TEXT DEFAULT '[]',
        allow_all_skills INTEGER DEFAULT 0,
        mcp_ids TEXT DEFAULT '[]',
        working_directory TEXT,
        enable_bash_tool INTEGER DEFAULT 1,
        enable_file_tools INTEGER DEFAULT 1,
        enable_web_tools INTEGER DEFAULT 0,
        enable_tool_logging INTEGER DEFAULT 1,
        enable_safety_checks INTEGER DEFAULT 1,
        enable_file_access_control INTEGER DEFAULT 1,
        allowed_directories TEXT DEFAULT '[]',
        global_user_mode INTEGER DEFAULT 0,
        enable_human_approval INTEGER DEFAULT 1,
        sandbox_enabled INTEGER DEFAULT 1,
        sandbox TEXT DEFAULT '{}',
        is_default INTEGER DEFAULT 0,
        is_system_agent INTEGER DEFAULT 0,
        status TEXT DEFAULT 'active',
        user_id TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_agents_user_id ON agents(user_id);

    -- MCP servers table
    -- Validates: Requirements 19.4
    CREATE TABLE IF NOT EXISTS mcp_servers (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        description TEXT,
        connection_type TEXT NOT NULL,
        config TEXT NOT NULL DEFAULT '{}',
        allowed_tools TEXT DEFAULT '[]',
        rejected_tools TEXT DEFAULT '[]',
        endpoint TEXT,
        version TEXT,
        source_type TEXT DEFAULT 'user',
        is_active INTEGER DEFAULT 1,
        is_system INTEGER DEFAULT 0,
        is_privileged INTEGER DEFAULT 0,
        user_id TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_mcp_servers_user_id ON mcp_servers(user_id);

    -- Sessions table
    CREATE TABLE IF NOT EXISTS sessions (
        id TEXT PRIMARY KEY,
        agent_id TEXT,
        user_id TEXT,
        title TEXT,
        status TEXT DEFAULT 'active',
        metadata TEXT DEFAULT '{}',
        work_dir TEXT,
        workspace_id TEXT,
        last_accessed TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_sessions_user_id ON sessions(user_id);
    CREATE INDEX IF NOT EXISTS idx_sessions_agent_id ON sessions(agent_id);

    -- Messages table (expires_at: an old TTL column, no longer written or read)
    CREATE TABLE IF NOT EXISTS messages (
        id TEXT PRIMARY KEY,
        session_id TEXT NOT NULL,
        role TEXT NOT NULL,
        content TEXT NOT NULL,
        -- CJK-segmented copy of `content`; messages_fts indexes THIS column,
        -- not `content` (see migration v10 and core/cjk_index). Declared here so
        -- the canonical schema and the migration agree: SQLiteMessagesTable.put
        -- writes this column on every insert, and a database whose base DDL
        -- omitted it would fail every write if v10 were ever skipped.
        content_seg TEXT,
        model TEXT,
        metadata TEXT DEFAULT '{}',
        expires_at INTEGER,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS idx_messages_session_id ON messages(session_id);
    CREATE INDEX IF NOT EXISTS idx_messages_expires_at ON messages(expires_at);
    CREATE INDEX IF NOT EXISTS idx_messages_session_created ON messages(session_id, created_at);
    -- role FIRST: the reads of every user row in a time window (core/person_rows)
    -- seek role='user' instead of scanning the table.
    CREATE INDEX IF NOT EXISTS idx_messages_role_session ON messages(role, session_id);

    -- Immutable provenance ledger for Cognitive Distillation Flow sources.
    CREATE TABLE IF NOT EXISTS session_inputs (
        event_id TEXT PRIMARY KEY,
        session_id TEXT NOT NULL,
        kind TEXT NOT NULL,
        trust TEXT NOT NULL CHECK (trust IN ('user', 'external', 'agent', 'measured')),
        content_hash TEXT NOT NULL,
        ref TEXT,
        root_id TEXT,
        created_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_session_inputs_session_created
        ON session_inputs(session_id, created_at);

    -- Users table: nothing reads or writes it; kept so an existing database needs
    -- no migration (its rows stay).
    CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY,
        username TEXT UNIQUE,
        email TEXT UNIQUE,
        name TEXT,
        password_hash TEXT,
        preferences TEXT DEFAULT '{}',
        last_login TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );

    -- App settings table (single row for app-wide settings)
    -- Non-credential config moved to SwarmWS/config.json (AppConfigManager)
    -- Credentials delegated to AWS credential chain (never stored in DB)
    CREATE TABLE IF NOT EXISTS app_settings (
        id TEXT PRIMARY KEY DEFAULT 'default',
        initialization_complete INTEGER DEFAULT 0,
        onboarding_complete INTEGER DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );

    -- Marketplaces and plugins: rows an earlier version's plugin install stored.
    -- Nothing reads or writes them now; the tables stay so that data is kept.
    CREATE TABLE IF NOT EXISTS marketplaces (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        description TEXT,
        type TEXT NOT NULL,
        url TEXT NOT NULL,
        branch TEXT DEFAULT 'main',
        is_active INTEGER DEFAULT 1,
        last_synced_at TEXT,
        cached_plugins TEXT DEFAULT '[]',
        user_id TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_marketplaces_user_id ON marketplaces(user_id);

    CREATE TABLE IF NOT EXISTS plugins (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        description TEXT,
        version TEXT NOT NULL,
        marketplace_id TEXT NOT NULL,
        author TEXT,
        license TEXT,
        homepage TEXT,
        repository TEXT,
        keywords TEXT DEFAULT '[]',
        installed_skills TEXT DEFAULT '[]',
        installed_commands TEXT DEFAULT '[]',
        installed_agents TEXT DEFAULT '[]',
        installed_hooks TEXT DEFAULT '[]',
        installed_mcp_servers TEXT DEFAULT '[]',
        status TEXT DEFAULT 'installed',
        install_path TEXT,
        user_id TEXT,
        installed_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (marketplace_id) REFERENCES marketplaces(id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS idx_plugins_marketplace_id ON plugins(marketplace_id);
    CREATE INDEX IF NOT EXISTS idx_plugins_user_id ON plugins(user_id);
    CREATE INDEX IF NOT EXISTS idx_plugins_name ON plugins(name);

    -- Tasks table (background agent tasks)
    -- Validates: Requirements 5.1, 13.2, 13.3, 13.4
    CREATE TABLE IF NOT EXISTS tasks (
        id TEXT PRIMARY KEY,
        agent_id TEXT NOT NULL,
        session_id TEXT,
        status TEXT NOT NULL DEFAULT 'pending',
        title TEXT NOT NULL,
        description TEXT,
        priority TEXT DEFAULT 'none' CHECK (priority IN ('high', 'medium', 'low', 'none')),
        model TEXT,
        workspace_id TEXT,
        source_todo_id TEXT,
        blocked_reason TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        started_at TEXT,
        completed_at TEXT,
        error TEXT,
        work_dir TEXT,
        FOREIGN KEY (workspace_id) REFERENCES swarm_workspaces(id) ON DELETE SET NULL,
        FOREIGN KEY (source_todo_id) REFERENCES todos(id) ON DELETE SET NULL
    );
    CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
    CREATE INDEX IF NOT EXISTS idx_tasks_agent_id ON tasks(agent_id);
    CREATE INDEX IF NOT EXISTS idx_tasks_workspace_id ON tasks(workspace_id);

    -- Channels table
    CREATE TABLE IF NOT EXISTS channels (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        channel_type TEXT NOT NULL,
        agent_id TEXT NOT NULL,
        config TEXT NOT NULL DEFAULT '{}',
        status TEXT DEFAULT 'inactive',
        error_message TEXT,
        access_mode TEXT DEFAULT 'allowlist',
        allowed_senders TEXT DEFAULT '[]',
        blocked_senders TEXT DEFAULT '[]',
        api_keys TEXT DEFAULT '[]',
        rate_limit_per_minute INTEGER DEFAULT 10,
        enable_skills INTEGER DEFAULT 0,
        enable_mcp INTEGER DEFAULT 0,
        user_id TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (agent_id) REFERENCES agents(id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS idx_channels_agent_id ON channels(agent_id);
    CREATE INDEX IF NOT EXISTS idx_channels_status ON channels(status);

    -- Channel sessions table (maps external conversations to internal sessions)
    CREATE TABLE IF NOT EXISTS channel_sessions (
        id TEXT PRIMARY KEY,
        channel_id TEXT NOT NULL,
        external_chat_id TEXT NOT NULL,
        external_sender_id TEXT,
        external_thread_id TEXT,
        session_id TEXT NOT NULL,
        agent_id TEXT NOT NULL,
        sender_display_name TEXT,
        user_key TEXT,
        last_message_at TEXT,
        message_count INTEGER DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE CASCADE,
        FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE,
        UNIQUE(channel_id, external_chat_id, external_thread_id)
    );
    CREATE INDEX IF NOT EXISTS idx_channel_sessions_lookup
        ON channel_sessions(channel_id, external_chat_id, external_thread_id);
    CREATE INDEX IF NOT EXISTS idx_channel_sessions_user_key
        ON channel_sessions(user_key);

    -- Channel messages table (audit log)
    CREATE TABLE IF NOT EXISTS channel_messages (
        id TEXT PRIMARY KEY,
        channel_session_id TEXT NOT NULL,
        direction TEXT NOT NULL,
        external_message_id TEXT,
        content TEXT NOT NULL,
        content_type TEXT DEFAULT 'text',
        metadata TEXT DEFAULT '{}',
        status TEXT DEFAULT 'sent',
        error_message TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (channel_session_id) REFERENCES channel_sessions(id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS idx_channel_messages_session ON channel_messages(channel_session_id);

    -- Channel user identity mapping (cross-channel session sharing)
    CREATE TABLE IF NOT EXISTS channel_user_identities (
        user_key TEXT NOT NULL,
        platform TEXT NOT NULL,
        external_sender_id TEXT NOT NULL,
        display_name TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (platform, external_sender_id)
    );
    CREATE INDEX IF NOT EXISTS idx_channel_uid_user ON channel_user_identities(user_key);

    -- Workspace Config table (singleton SwarmWS configuration)
    -- Validates: SwarmWS Foundation Requirements 19.1, 19.2, 19.5
    CREATE TABLE IF NOT EXISTS workspace_config (
        id TEXT PRIMARY KEY DEFAULT 'swarmws',
        name TEXT NOT NULL DEFAULT 'SwarmWS',
        file_path TEXT NOT NULL,
        icon TEXT DEFAULT '🏠',
        context TEXT DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );

    -- ToDos table (Signals in Daily Work Operating Loop)
    CREATE TABLE IF NOT EXISTS todos (
        id TEXT PRIMARY KEY,
        workspace_id TEXT NOT NULL,
        title TEXT NOT NULL,
        description TEXT,
        source TEXT,
        source_type TEXT NOT NULL DEFAULT 'manual' CHECK (source_type IN ('manual', 'email', 'slack', 'meeting', 'integration', 'chat', 'ai_detected')),
        status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'overdue', 'in_discussion', 'handled', 'cancelled', 'deleted')),
        priority TEXT NOT NULL DEFAULT 'none' CHECK (priority IN ('high', 'medium', 'low', 'none')),
        due_date TEXT,
        linked_context TEXT,
        task_id TEXT,
        review_state TEXT CHECK (review_state IS NULL OR review_state IN ('completed','confirmed','rejected')),
        review_kind TEXT CHECK (review_kind IS NULL OR review_kind IN ('manual','auto')),
        dispatched_session_id TEXT,
        dispatched_tab_label TEXT,
        dispatched_at TEXT,
        completed_at TEXT,
        reviewed_at TEXT,
        done_when TEXT,
        closed_by TEXT,
        source_ref TEXT,
        owner TEXT CHECK (owner IS NULL OR owner IN ('person','swarm')),
        person_reason TEXT,
        start_when TEXT,
        priority_reason TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (workspace_id) REFERENCES swarm_workspaces(id) ON DELETE CASCADE,
        FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE SET NULL
    );
    CREATE INDEX IF NOT EXISTS idx_todos_workspace_id ON todos(workspace_id);
    CREATE INDEX IF NOT EXISTS idx_todos_status ON todos(status);
    CREATE INDEX IF NOT EXISTS idx_todos_due_date ON todos(due_date);
    CREATE INDEX IF NOT EXISTS idx_todos_workspace_status ON todos(workspace_id, status);

    -- ToDo attachments (run_162b8817) — user-uploaded files attached to a ToDo.
    -- Metadata lives HERE (not in the linked_context work-packet JSON) so uploads
    -- never race the work-packet edit and never hit the 10K-char linked_context cap.
    -- The file itself lives on disk at Attachments/todos/<todo_id>/<filename>;
    -- rel_path is workspace-relative. FK CASCADE cleans rows on a todo HARD-delete;
    -- the on-disk dir is swept by the lifecycle purge (soft-delete keeps both).
    CREATE TABLE IF NOT EXISTS todo_attachments (
        id TEXT PRIMARY KEY,
        todo_id TEXT NOT NULL,
        filename TEXT NOT NULL,
        rel_path TEXT NOT NULL,
        size INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL DEFAULT '',
        FOREIGN KEY (todo_id) REFERENCES todos(id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS idx_todo_attachments_todo_id ON todo_attachments(todo_id);

    -- Workspace MCPs junction table (MCP server configuration per workspace)
    -- Validates: Requirements 19.3
    CREATE TABLE IF NOT EXISTS workspace_mcps (
        id TEXT PRIMARY KEY,
        workspace_id TEXT NOT NULL,
        mcp_server_id TEXT NOT NULL,
        enabled INTEGER DEFAULT 1,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (workspace_id) REFERENCES swarm_workspaces(id) ON DELETE CASCADE,
        UNIQUE(workspace_id, mcp_server_id)
    );
    CREATE INDEX IF NOT EXISTS idx_workspace_mcps_workspace_id ON workspace_mcps(workspace_id);

    -- Workspace Knowledgebases table (Knowledge sources per workspace)
    -- Validates: Requirements 19.5
    CREATE TABLE IF NOT EXISTS workspace_knowledgebases (
        id TEXT PRIMARY KEY,
        workspace_id TEXT NOT NULL,
        source_type TEXT NOT NULL CHECK (source_type IN ('local_file', 'url', 'indexed_document', 'context_file', 'vector_index')),
        source_path TEXT NOT NULL,
        display_name TEXT NOT NULL,
        metadata TEXT DEFAULT '{}',
        excluded_sources TEXT DEFAULT '[]',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (workspace_id) REFERENCES swarm_workspaces(id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS idx_workspace_kbs_workspace_id ON workspace_knowledgebases(workspace_id);

    -- Workspace Audit Log table (Configuration change tracking)
    -- Validates: Requirements 25.2
    CREATE TABLE IF NOT EXISTS workspace_audit_log (
        id TEXT PRIMARY KEY,
        workspace_id TEXT NOT NULL,
        change_type TEXT NOT NULL CHECK (change_type IN ('enabled', 'disabled', 'added', 'removed', 'updated')),
        entity_type TEXT NOT NULL CHECK (entity_type IN ('skill', 'mcp', 'knowledgebase', 'workspace_setting')),
        entity_id TEXT NOT NULL,
        old_value TEXT,
        new_value TEXT,
        changed_by TEXT NOT NULL,
        changed_at TEXT NOT NULL,
        FOREIGN KEY (workspace_id) REFERENCES swarm_workspaces(id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS idx_audit_log_workspace_id ON workspace_audit_log(workspace_id);
    CREATE INDEX IF NOT EXISTS idx_audit_log_changed_at ON workspace_audit_log(changed_at);

    -- Chat Threads table (Workspace-bound conversations)
    -- Validates: Requirements 30.1, 30.3, 30.9, 26.5, 26.6
    CREATE TABLE IF NOT EXISTS chat_threads (
        id TEXT PRIMARY KEY,
        workspace_id TEXT NOT NULL,
        agent_id TEXT NOT NULL,
        task_id TEXT,
        todo_id TEXT,
        mode TEXT NOT NULL DEFAULT 'explore' CHECK (mode IN ('explore', 'execute')),
        title TEXT NOT NULL,
        project_id TEXT DEFAULT NULL,
        context_version INTEGER DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (workspace_id) REFERENCES swarm_workspaces(id) ON DELETE CASCADE,
        FOREIGN KEY (agent_id) REFERENCES agents(id) ON DELETE CASCADE,
        FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE SET NULL,
        FOREIGN KEY (todo_id) REFERENCES todos(id) ON DELETE SET NULL
    );
    CREATE INDEX IF NOT EXISTS idx_chat_threads_workspace_id ON chat_threads(workspace_id);
    CREATE INDEX IF NOT EXISTS idx_chat_threads_agent_id ON chat_threads(agent_id);
    CREATE INDEX IF NOT EXISTS idx_chat_threads_task_id ON chat_threads(task_id);
    CREATE INDEX IF NOT EXISTS idx_chat_threads_project_id ON chat_threads(project_id);

    -- Thread Summaries table (Rolling summaries for chat threads)
    -- Validates: Requirements 30.9
    CREATE TABLE IF NOT EXISTS thread_summaries (
        id TEXT PRIMARY KEY,
        thread_id TEXT NOT NULL,
        summary_type TEXT NOT NULL DEFAULT 'rolling' CHECK (summary_type IN ('rolling', 'final')),
        summary_text TEXT NOT NULL,
        key_decisions TEXT DEFAULT '[]',
        open_questions TEXT DEFAULT '[]',
        updated_at TEXT NOT NULL,
        FOREIGN KEY (thread_id) REFERENCES chat_threads(id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS idx_thread_summaries_thread_id ON thread_summaries(thread_id);
    CREATE INDEX IF NOT EXISTS idx_thread_summaries_text ON thread_summaries(summary_text);

    -- Chat Messages table (Messages within chat threads)
    -- Validates: Requirements 30.3
    CREATE TABLE IF NOT EXISTS chat_messages (
        id TEXT PRIMARY KEY,
        thread_id TEXT NOT NULL,
        role TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'tool', 'system')),
        content TEXT NOT NULL,
        tool_calls TEXT,
        created_at TEXT NOT NULL,
        FOREIGN KEY (thread_id) REFERENCES chat_threads(id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS idx_chat_messages_thread_id ON chat_messages(thread_id);
    """

    def __init__(self, db_path: str | Path | None = None):
        """Initialize SQLite database.

        Args:
            db_path: Path to the SQLite database file. If None, uses default location.
        """
        if db_path is None:
            # Default to user data directory
            data_dir = get_app_data_dir()
            data_dir.mkdir(parents=True, exist_ok=True)
            db_path = data_dir / "data.db"
        else:
            db_path = Path(db_path)
            db_path.parent.mkdir(parents=True, exist_ok=True)

        self.db_path = db_path
        self._initialized = False

        # Initialize tables
        self._agents = SQLiteTable[dict]("agents", self.db_path)
        self._mcp_servers = SQLiteMCPServersTable[dict]("mcp_servers", self.db_path)
        self._sessions = SQLiteTable[dict]("sessions", self.db_path)
        self._messages = SQLiteMessagesTable[dict]("messages", self.db_path)
        self._app_settings = SQLiteTable[dict]("app_settings", self.db_path)
        self._tasks = SQLiteTable[dict]("tasks", self.db_path)
        self._channels = SQLiteTable[dict]("channels", self.db_path)
        self._channel_sessions = SQLiteChannelSessionsTable[dict]("channel_sessions", self.db_path)
        self._channel_messages = SQLiteChannelMessagesTable[dict]("channel_messages", self.db_path)
        self._channel_user_identities = SQLiteChannelUserIdentitiesTable[dict]("channel_user_identities", self.db_path)
        self._workspace_config = SQLiteWorkspaceConfigTable[dict]("workspace_config", self.db_path)
        # Daily Work Operating Loop tables
        self._todos = SQLiteToDosTable[dict]("todos", self.db_path)
        self._todo_attachments = SQLiteTable[dict]("todo_attachments", self.db_path)
        # Workspace configuration tables
        # Chat thread tables
        self._chat_threads = SQLiteChatThreadsTable[dict]("chat_threads", self.db_path)
        self._thread_summaries = SQLiteThreadSummariesTable[dict]("thread_summaries", self.db_path)
        self._chat_messages = SQLiteChatMessagesTable[dict]("chat_messages", self.db_path)

    async def initialize(self, skip_init: bool = False) -> None:
        """Initialize database schema.

        Args:
            skip_init: When True, mark the database as initialized without
                running schema DDL or migrations.  Used for seed-sourced
                databases that already contain the complete schema and data.
        """
        if self._initialized:
            return

        if skip_init:
            logger.info("Skipping schema DDL (seed-sourced) — running migrations only")
            # Even seed-sourced / returning-user databases need migrations:
            # new tables (skill_metrics, messages_fts) added after the seed was
            # built must be created.  Migrations are all idempotent (IF NOT EXISTS).
            with store_lock(self.db_path, MIGRATION_LOCK_WAIT_S):
                async with aiosqlite.connect(str(self.db_path)) as conn:
                    await conn.execute("PRAGMA journal_mode=WAL")
                    await conn.execute("PRAGMA busy_timeout=5000")
                    _WALConnection._wal_initialized.add(str(self.db_path))
                    await self._run_migrations(conn)
            self._initialized = True
            return

        import time
        t0 = time.monotonic()
        logger.info("DB init: opening connection to %s", self.db_path)

        with store_lock(self.db_path, MIGRATION_LOCK_WAIT_S):
            async with aiosqlite.connect(str(self.db_path)) as conn:
                t1 = time.monotonic()
                logger.info("DB init: connection opened in %.2fs, executing schema...", t1 - t0)

                # Enable WAL mode for concurrent read/write from parallel chat sessions.
                # WAL persists in the DB file, so this is idempotent across restarts.
                # busy_timeout: 5s — long enough to ride out WAL checkpoint
                # contention from parallel sessions without app-level retry.
                await conn.execute("PRAGMA journal_mode=WAL")
                await conn.execute("PRAGMA busy_timeout=5000")
                _WALConnection._wal_initialized.add(str(self.db_path))
                logger.info("DB init: WAL mode enabled")

                await conn.executescript(self.SCHEMA)
                await conn.commit()
                t2 = time.monotonic()
                logger.info("DB init: schema executed in %.2fs, running migrations...", t2 - t1)

                # Run migrations for existing databases
                await self._run_migrations(conn)
                t3 = time.monotonic()
                logger.info("DB init: migrations completed in %.2fs (total: %.2fs)", t3 - t2, t3 - t0)

        self._initialized = True

    async def _run_migrations(self, conn: aiosqlite.Connection) -> None:
        """Run database migrations. Two phases:

        Phase 1 (legacy): Detection-based column migrations for pre-user_version
        databases. Uses PRAGMA table_info to find missing columns. Idempotent.

        Phase 2 (versioned): PRAGMA user_version gated migrations. Each version
        runs exactly once. Fast path: if user_version >= CURRENT_SCHEMA_VERSION,
        skip everything (~1ms).
        """
        import time
        t0 = time.monotonic()

        # Fast path: if DB is already at current version, skip schema migrations
        cursor = await conn.execute("PRAGMA user_version")
        current_version = (await cursor.fetchone())[0]

        # Data cleanups always run (idempotent check-then-act, ~1ms).
        # These clean up legacy tables that may exist regardless of schema version.
        await self._run_data_cleanups(conn)

        if current_version >= CURRENT_SCHEMA_VERSION:
            logger.debug(
                "DB schema at version %d (current=%d) — skipping migrations (%.1fms)",
                current_version, CURRENT_SCHEMA_VERSION,
                (time.monotonic() - t0) * 1000,
            )
            return

        # Phase 1: Legacy detection-based migrations (for pre-user_version DBs)
        # These handle all column additions via PRAGMA table_info detection.
        # After first run + Phase 2 sets user_version, subsequent startups skip here.
        if current_version == 0:
            logger.info("DB at user_version=0 — running legacy detection-based migrations")
            await self._run_legacy_migrations(conn)

        # Phase 2: Version-gated migrations (incremental, each runs exactly once)
        await self._run_versioned_migrations(conn, current_version)

        elapsed_ms = (time.monotonic() - t0) * 1000
        logger.info(
            "Migrations complete: version %d → %d (%.1fms)",
            current_version, CURRENT_SCHEMA_VERSION, elapsed_ms,
        )

    async def _populate_messages_seg(self, conn, chunk_size: int = 2000) -> int:
        """Fill ``messages.content_seg`` with SEGMENTED text, chunked.

        This is what ``messages_fts`` indexes, so it must be the bigram expansion —
        a raw copy of ``content`` leaves a 2-character Chinese query returning
        nothing while costing the full index growth (that was v10's bug).

        Committed PER CHUNK, deliberately. The daemon owns this database and the
        write lock; holding one transaction over ~84K rows would block it for the
        whole run and make a mid-migration kill discard all the work. Per-chunk
        commits mean an interrupted upgrade resumes from where it stopped, because
        the predicate below skips rows already correct.

        Idempotent: only rows whose segmented value differs are rewritten, so this
        is safe to re-run and converges to zero.
        """
        from core.message_search_text import message_content_seg

        cursor = await conn.execute(
            "SELECT rowid, content, content_seg FROM messages")
        rows = await cursor.fetchall()
        pending = []
        for rowid, content, seg in rows:
            wanted = message_content_seg(content)
            if seg != wanted:
                pending.append((wanted, rowid))
        if not pending:
            return 0
        for i in range(0, len(pending), chunk_size):
            for wanted, rowid in pending[i:i + chunk_size]:
                await conn.execute(
                    "UPDATE messages SET content_seg = ? WHERE rowid = ?",
                    (wanted, rowid))
            await conn.commit()
        logger.info("messages: segmented %d row(s) for CJK search", len(pending))
        return len(pending)

    async def _run_versioned_migrations(
        self, conn: aiosqlite.Connection, current_version: int
    ) -> None:
        """Run version-gated migrations using PRAGMA user_version.

        Each migration block is idempotent (CREATE IF NOT EXISTS / ADD COLUMN
        IF NOT EXISTS) so re-running is safe even if user_version was manually
        altered.
        """
        if current_version < 1:
            # Version 1: skill_metrics table (2026-04-09)
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS skill_metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    skill_name TEXT NOT NULL,
                    invocation_date TEXT NOT NULL,
                    session_id TEXT,
                    outcome TEXT NOT NULL CHECK(outcome IN ('success', 'partial', 'failure', 'abandoned')),
                    duration_seconds REAL DEFAULT 0.0,
                    user_satisfaction TEXT DEFAULT 'unknown' CHECK(user_satisfaction IN ('correction', 'accepted', 'unknown'))
                )
            """)
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_skill_metrics_name ON skill_metrics(skill_name)"
            )
            await conn.execute("PRAGMA user_version = 1")
            await conn.commit()
            logger.info("Migration v1: skill_metrics table created")

        if current_version < 2:
            # Version 2: token_usage table (2026-04-25)
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS token_usage (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
                    session_id TEXT,
                    source TEXT NOT NULL DEFAULT 'cli',
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    cache_read_tokens INTEGER NOT NULL DEFAULT 0,
                    cache_create_tokens INTEGER NOT NULL DEFAULT 0,
                    cost_usd REAL,
                    model TEXT
                )
            """)
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_token_usage_timestamp ON token_usage(timestamp)"
            )
            await conn.execute("PRAGMA user_version = 2")
            await conn.commit()
            logger.info("Migration v2: token_usage table created")

        if current_version < 3:
            # Version 3: hive_accounts + hive_instances tables (2026-04-28)
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS hive_accounts (
                    id TEXT PRIMARY KEY,
                    account_id TEXT NOT NULL,
                    label TEXT NOT NULL DEFAULT '',
                    auth_method TEXT NOT NULL DEFAULT 'access_keys',
                    auth_config TEXT NOT NULL DEFAULT '{}',
                    default_region TEXT NOT NULL DEFAULT 'us-east-1',
                    created_at TEXT NOT NULL,
                    verified_at TEXT
                )
            """)
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS hive_instances (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL UNIQUE,
                    owner_name TEXT,
                    hive_type TEXT DEFAULT 'shared',
                    account_ref TEXT NOT NULL,
                    region TEXT NOT NULL DEFAULT 'us-east-1',
                    instance_type TEXT NOT NULL DEFAULT 'm7g.xlarge',
                    ec2_instance_id TEXT,
                    ec2_public_ip TEXT,
                    elastic_ip_alloc_id TEXT,
                    security_group_id TEXT,
                    iam_role_name TEXT,
                    iam_instance_profile_arn TEXT,
                    cloudfront_dist_id TEXT,
                    cloudfront_domain TEXT,
                    s3_bucket TEXT,
                    ssh_key_name TEXT,
                    auth_user TEXT DEFAULT 'admin',
                    auth_password TEXT,
                    status TEXT NOT NULL DEFAULT 'pending',
                    version TEXT,
                    error_message TEXT,
                    seed_data TEXT,
                    shared_content TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (account_ref) REFERENCES hive_accounts(id) ON DELETE CASCADE
                )
            """)
            # Migrate existing DBs: add new columns if missing
            for col, default in [
                ("owner_name", None), ("hive_type", "'shared'"),
                ("iam_instance_profile_arn", None), ("s3_bucket", None),
                ("auth_user", "'admin'"), ("auth_password", None),
                ("seed_data", None), ("shared_content", None),
                # NOTE: custom_ami_id was mistakenly added here (594528a6). The v3
                # block only runs on a DB upgrading from <3, so every live DB (already
                # at v8) never got the column → create_instance INSERT 500. Moved to
                # the v9 block below. Do NOT re-add it here.
            ]:
                try:
                    default_clause = f" DEFAULT {default}" if default else ""
                    await conn.execute(
                        f"ALTER TABLE hive_instances ADD COLUMN {col} TEXT{default_clause}"
                    )
                except Exception:
                    pass  # Column already exists
            await conn.execute("PRAGMA user_version = 3")
            await conn.commit()
            logger.info("Migration v3: hive_accounts + hive_instances tables created")

        if current_version < 4:
            # Version 4: FTS5 full-text search on messages (2026-04-28)
            try:
                await conn.execute("""
                    CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
                        content,
                        content=messages,
                        content_rowid=rowid
                    )
                """)
                await conn.execute("""
                    CREATE TRIGGER IF NOT EXISTS messages_fts_insert
                    AFTER INSERT ON messages BEGIN
                        INSERT INTO messages_fts(rowid, content) VALUES (new.rowid, new.content);
                    END
                """)
                await conn.execute("""
                    CREATE TRIGGER IF NOT EXISTS messages_fts_delete
                    AFTER DELETE ON messages BEGIN
                        INSERT INTO messages_fts(messages_fts, rowid, content)
                        VALUES('delete', old.rowid, old.content);
                    END
                """)
                await conn.execute("""
                    CREATE TRIGGER IF NOT EXISTS messages_fts_update
                    AFTER UPDATE ON messages BEGIN
                        INSERT INTO messages_fts(messages_fts, rowid, content)
                        VALUES('delete', old.rowid, old.content);
                        INSERT INTO messages_fts(rowid, content)
                        VALUES (new.rowid, new.content);
                    END
                """)
                await conn.commit()
                # Rebuild index from existing data (only on first creation)
                try:
                    cursor = await conn.execute("SELECT COUNT(*) FROM messages_fts LIMIT 1")
                    fts_count = (await cursor.fetchone())[0]
                    if fts_count == 0:
                        msg_cursor = await conn.execute("SELECT COUNT(*) FROM messages")
                        msg_count = (await msg_cursor.fetchone())[0]
                        if msg_count > 0:
                            logger.info("FTS5: Rebuilding index for %d existing messages", msg_count)
                            await conn.execute("INSERT INTO messages_fts(messages_fts) VALUES('rebuild')")
                            await conn.commit()
                except Exception as e:
                    logger.debug("FTS5 rebuild check skipped: %s", e)
                await conn.execute("PRAGMA user_version = 4")
                await conn.commit()
                logger.info("DB migration v4 (FTS5) complete")
            except Exception as e:
                logger.warning("FTS5 migration skipped (SQLite may lack fts5): %s", e)

        if current_version < 5:
            # Version 5: Extend messages TTL from 7 days to 90 days (2026-05-02)
            # Existing messages have expires_at = created_at + 7 days.
            # Add 83 days (7_171_200 seconds) so they expire at created_at + 90 days.
            # Messages already past their old 7-day TTL but not yet cleaned up
            # also get extended — no data loss.
            updated = 0
            try:
                cursor = await conn.execute(
                    "UPDATE messages SET expires_at = expires_at + 7171200 "
                    "WHERE expires_at IS NOT NULL"
                )
                updated = cursor.rowcount
                await conn.commit()
            except Exception as e:
                logger.warning("v5 TTL extension failed (non-fatal): %s", e)
            await conn.execute("PRAGMA user_version = 5")
            await conn.commit()
            logger.info(
                "DB migration v5 (TTL 7d→90d) complete: %d messages extended",
                updated,
            )

        if current_version < 6:
            # Version 6: Pending-message contract columns on `messages` (2026-06-20)
            # Root-1 SSOT Phase 1 — PURELY ADDITIVE, zero behavior change.
            # A user message that arrives while a session is busy is persisted
            # with sent=0 and a per-session monotonic pending_seq, then drained
            # server-side later (Phase 2). claimed_at supports the three-phase
            # row lifecycle (pending → claimed → sent) so a crash mid-drain
            # never loses the message.
            #
            # `sent` defaults to 1 so EVERY existing row is treated as
            # already-sent — no backfill, no phantom replay of historical
            # messages in cold-resume context injection.
            #
            # Idempotent: ADD COLUMN guarded by PRAGMA table_info check so a
            # manually-reverted user_version re-runs safely.
            cursor = await conn.execute("PRAGMA table_info(messages)")
            messages_cols = {col[1] for col in await cursor.fetchall()}
            if "sent" not in messages_cols:
                await conn.execute(
                    "ALTER TABLE messages ADD COLUMN sent INTEGER NOT NULL DEFAULT 1"
                )
            if "pending_seq" not in messages_cols:
                await conn.execute(
                    "ALTER TABLE messages ADD COLUMN pending_seq INTEGER"
                )
            if "claimed_at" not in messages_cols:
                await conn.execute(
                    "ALTER TABLE messages ADD COLUMN claimed_at TEXT"
                )
            # Drain order + fast "has pending?" check.
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_messages_pending "
                "ON messages (session_id, sent, pending_seq)"
            )
            # Partial index for the startup reopen_dangling_claims sweep, which
            # filters by (sent=0 AND claimed_at NOT NULL) WITHOUT a session_id —
            # the composite index above (leading session_id) can't serve that, so
            # without this the sweep is a full table scan on every daemon start.
            # Partial = tiny (only dangling rows, normally ~0).
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_messages_dangling_claim "
                "ON messages (claimed_at) WHERE sent = 0 AND claimed_at IS NOT NULL"
            )
            # Cross-process guard for pending_seq monotonicity: the per-session
            # asyncio.Lock only serializes within one daemon process. A UNIQUE
            # constraint makes a cross-process MAX+1 collision (deploy overlap,
            # stray CLI) fail LOUDLY instead of silently duplicating the coalesce
            # key. NULL pending_seq (every sent/non-pending row) is exempt —
            # SQLite treats NULLs as distinct in UNIQUE indexes.
            await conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_messages_pending_seq_uniq "
                "ON messages (session_id, pending_seq) WHERE pending_seq IS NOT NULL"
            )
            await conn.execute("PRAGMA user_version = 6")
            await conn.commit()
            logger.info(
                "DB migration v6 (pending-message contract: sent/pending_seq/"
                "claimed_at + idx_messages_pending) complete"
            )

        if current_version < 7:
            # Version 7: recall_metrics table (2026-08-09, run_40091f5c) — one ROW
            # PER RECALL (raw samples, NOT pre-aggregated) so p50/p95 latency by
            # (context, domain) can be computed downstream (Run 3). Written only by
            # the 5-min batch flush (core/recall_metrics.drain_samples →
            # bulk_insert_recall_metrics), never per-recall. Mirrors the old token_usage
            # table's column style; timestamp defaults UTC in DDL but the writer overrides
            # with local time (see bulk_insert_recall_metrics), as token_usage did.
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS recall_metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    -- LOCAL-NAIVE default (no 'Z') to MATCH bulk_insert_recall_metrics'
                    -- writer format — get_recall_metrics_summary/prune_recall_metrics
                    -- do lexicographic string compares on this column, so a UTC-'Z'
                    -- default would sort AFTER every written row and silently escape both
                    -- the window filter and the retention DELETE (Run-3 review LOW). The
                    -- writer always supplies timestamp so this default is a fallback only,
                    -- but it must not lie about the format.
                    timestamp TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S', 'now', 'localtime')),
                    context TEXT NOT NULL,
                    domains TEXT NOT NULL DEFAULT '',
                    latency_ms REAL NOT NULL,
                    hit_count INTEGER NOT NULL DEFAULT 0,
                    degraded_reason TEXT
                )
            """)
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_recall_metrics_ctx_ts "
                "ON recall_metrics(context, timestamp)"
            )
            await conn.execute("PRAGMA user_version = 7")
            await conn.commit()
            logger.info("Migration v7: recall_metrics table created")

        if current_version < 8:
            # Version 8: index recall_metrics(timestamp) for the retention DELETE.
            # prune_recall_metrics does `DELETE ... WHERE timestamp < ?` (no context
            # predicate), but the only index was the COMPOSITE (context, timestamp).
            # SQLite can use a composite index only when its LEFTMOST column (context)
            # is constrained — a timestamp-only range can't, so prune fell back to a
            # full-table SCAN (EXPLAIN: SCAN recall_metrics). A leading-timestamp index
            # lets the range DELETE seek. The composite stays for the by-context window
            # summary. Cheap: this table is tiny (5-min batch, 30d retention).
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_recall_metrics_ts "
                "ON recall_metrics(timestamp)"
            )
            await conn.execute("PRAGMA user_version = 8")
            await conn.commit()
            logger.info("Migration v8: idx_recall_metrics_ts (timestamp) for prune range")

        if current_version < 9:
            # Version 9: hive_instances.custom_ami_id. This column was originally
            # (594528a6) added inside the v3 block, but v3 only runs when a DB
            # upgrades from <3 — every live DB is already at v8, so it never re-ran
            # v3 and the column was never created. create_instance's INSERT then
            # failed with "no column named custom_ami_id" (HTTP 500). Placing it in
            # its own CURRENT block fixes both paths: a fresh DB (v0→v3 builds the
            # table without the column →…→ v9 adds it) and every existing v8 DB
            # (8 < 9 → v9 adds it). Idempotent: ADD COLUMN is guarded so a re-run
            # (or a DB that somehow already has it) is a no-op.
            try:
                await conn.execute(
                    "ALTER TABLE hive_instances ADD COLUMN custom_ami_id TEXT"
                )
            except Exception:
                pass  # Column already exists
            await conn.execute("PRAGMA user_version = 9")

        if current_version < 10:
            # Version 10 (run_4ed75215): CJK-searchable messages.
            #
            # messages_fts declared no `tokenize=`, so the default unicode61
            # indexed a whole Chinese run as ONE token and a 2-character Chinese
            # word — the most common Chinese word length — was structurally
            # unfindable. FTS5 ships no built-in tokenizer that reaches 2-char
            # CJK (all six probed return 0), and a custom one needs the C API,
            # unreachable from Python's sqlite3. So the text is segmented into
            # overlapping bigrams in Python (see core/cjk_index).
            #
            # The segmented text lives in a PERSISTED `content_seg` column and
            # the index points at THAT, rather than expanded text being written
            # into an index whose content source is the raw column. That
            # distinction is load-bearing: FTS5 re-derives tokens from the
            # content source on 'rebuild' AND inside these very triggers via
            # `old.<col>`. With a raw source, every UPDATE would subtract tokens
            # that were never inserted — verified to leave stale postings and to
            # fail `integrity-check rank=1` with "database disk image is
            # malformed". Since `UPDATE messages SET sent=...` runs on the
            # pending-queue hot path, that corruption would accumulate.
            #
            # Deliberately NOT a SQL UDF or a generated column: both need the
            # function registered on every writing connection, and one without it
            # fails the whole INSERT — unacceptable on the message store.
            # A PLAIN nullable column, deliberately — not a generated one.
            #
            # A generated `COALESCE(content_seg_raw, content)` column would be
            # strictly nicer: a raw `INSERT INTO messages` that forgets the
            # segmented text would degrade to raw indexing instead of vanishing
            # from search. It was rejected because SQLite cannot add a generated
            # column to an existing table — `ALTER TABLE ADD ... GENERATED`
            # SILENTLY SUCCEEDS AND ADDS NOTHING (verified on 3.47.1: the
            # statement returns OK and PRAGMA table_info shows no new column).
            # The only route is a full table rebuild — copy every row, DROP the
            # original, RENAME — on the user's irreplaceable message history.
            # That is the exact shape STEERING #20 forbids, traded for a
            # convenience, so the honest plain column wins and the risk it leaves
            # (a future writer forgetting the column) is covered by a test that
            # enumerates the writers instead.
            try:
                await conn.execute(
                    "ALTER TABLE messages ADD COLUMN content_seg TEXT")
            except aiosqlite.OperationalError:
                # Narrow, then VERIFY: "duplicate column" and "database is locked"
                # both land here, and a bare `except Exception: pass` treated them
                # alike. That matters because SQLiteMessagesTable.put writes this
                # column unconditionally — if the ALTER genuinely failed, EVERY
                # subsequent message insert would fail with "no such column" and
                # new chat history would silently stop persisting. So confirm the
                # column is really there before letting the migration proceed.
                cursor = await conn.execute("PRAGMA table_info(messages)")
                cols = {r[1] for r in await cursor.fetchall()}
                if "content_seg" not in cols:
                    raise
            # Re-point the index.            # Re-point the index. A virtual table cannot be ALTERed, so this is
            # DROP + CREATE. Safe: the index is DERIVED from messages, carries no
            # unique data, and is repopulated by 'rebuild' below once content_seg
            # is filled (_populate_messages_seg does that for history; new rows
            # are populated by the writers).
            try:
                await conn.execute("DROP TRIGGER IF EXISTS messages_fts_insert")
                await conn.execute("DROP TRIGGER IF EXISTS messages_fts_delete")
                await conn.execute("DROP TRIGGER IF EXISTS messages_fts_update")
                await conn.execute("DROP TABLE IF EXISTS messages_fts")
                await conn.execute("""
                    CREATE VIRTUAL TABLE messages_fts USING fts5(
                        content_seg,
                        content=messages,
                        content_rowid=rowid
                    )
                """)
                # Triggers carry the SEGMENTED column on both sides. `old.content_seg`
                # is exactly what was indexed, so a delete reverses the right postings.
                # REBUILD IMMEDIATELY, before the triggers exist.
                # A freshly created external-content index is EMPTY, while its
                # source column already has a value for every row (NULL until it
                # is populated). Those two states disagree, and the first
                # `UPDATE messages` then issues a 'delete' for postings that were
                # never inserted → "database disk image is malformed". Verified on
                # a copy of the real database: without this line the seg-population
                # UPDATE fails and search returns 0 for EVERY query, Chinese and
                # English alike. 'rebuild' reconciles index to source (both empty
                # of real tokens), so the later UPDATEs are consistent.
                # POPULATE BEFORE REBUILDING. The rebuild derives the index from
                # content_seg, which is NULL for every pre-existing row, so
                # rebuilding first yields an EMPTY index and silently kills ALL
                # historical message search — English included — while
                # integrity-check still reports OK (reproduced). Deferring this to
                # an operator-run script was the original design; that left a
                # window on every deploy where search was dead.
                await self._populate_messages_seg(conn)
                await conn.execute(
                    "INSERT INTO messages_fts(messages_fts) VALUES('rebuild')")
                await conn.execute("""
                    CREATE TRIGGER messages_fts_insert
                    AFTER INSERT ON messages BEGIN
                        INSERT INTO messages_fts(rowid, content_seg)
                        VALUES (new.rowid, new.content_seg);
                    END
                """)
                await conn.execute("""
                    CREATE TRIGGER messages_fts_delete
                    AFTER DELETE ON messages BEGIN
                        INSERT INTO messages_fts(messages_fts, rowid, content_seg)
                        VALUES('delete', old.rowid, old.content_seg);
                    END
                """)
                await conn.execute("""
                    CREATE TRIGGER messages_fts_update
                    AFTER UPDATE ON messages BEGIN
                        INSERT INTO messages_fts(messages_fts, rowid, content_seg)
                        VALUES('delete', old.rowid, old.content_seg);
                        INSERT INTO messages_fts(rowid, content_seg)
                        VALUES (new.rowid, new.content_seg);
                    END
                """)
                logger.info(
                    "Migration v10: messages_fts re-pointed at content_seg "
                    "(CJK-segmented)"
                )
                v10_ok = True
            except Exception as exc:
                # DDL in Python's sqlite3 AUTO-COMMITS (there is no implicit BEGIN
                # before CREATE/DROP), so a failure part-way through leaves the
                # DROPs already durable. If we bumped user_version anyway, the next
                # startup would take the >= CURRENT_SCHEMA_VERSION fast path and
                # never retry — message search would be permanently empty with no
                # self-heal, because nothing else recreates messages_fts.
                #
                # So: log loudly and leave the version BEHIND, which makes the next
                # startup re-run this block. Every statement in it is idempotent
                # (DROP IF EXISTS / CREATE), so re-running is safe, and the index
                # is DERIVED so nothing is lost in the meantime.
                v10_ok = False
                logger.error(
                    "Migration v10: messages_fts re-point failed (will retry on "
                    "next startup, user_version NOT advanced): %s: %s",
                    type(exc).__name__, exc,
                )
            if v10_ok:
                await conn.execute("PRAGMA user_version = 10")

        if current_version < 11:
            # Version 11 (run_4ed75215): re-populate messages.content_seg with
            # SEGMENTED text.
            #
            # v10 shipped `UPDATE messages SET content_seg = content` — a RAW copy.
            # The ordering was right (populate before rebuild) but the VALUE was
            # wrong: nothing segmented it, so the largest table paid the full index
            # cost while a 2-character Chinese query still returned nothing
            # (reproduced: MATCH '部署' = 0, MATCH 'daemon' = 1). The knowledge and
            # transcript paths call expand_cjk correctly, which is exactly why a
            # per-file review missed the one that did not.
            #
            # A version bump is REQUIRED rather than fixing v10 in place: a database
            # that already ran v10 carries user_version=10 and has no marker table,
            # so it would never retry.
            try:
                await self._populate_messages_seg(conn)
                await conn.execute(
                    "INSERT INTO messages_fts(messages_fts) VALUES('rebuild')")
                await conn.execute("PRAGMA user_version = 11")
            except Exception as exc:
                # Leave the version behind so the next startup retries (the step is
                # idempotent). Loud, never silent.
                logger.error(
                    "Migration v11: messages segmentation failed (will retry on "
                    "next startup): %s: %s", type(exc).__name__, exc)
            await conn.commit()
            logger.info("Migration v9: hive_instances.custom_ami_id (moved out of v3)")

        if current_version < 12:
            # Version 12: compactions (core/compact_summary.py). NOT messages rows:
            # a compaction describes stream state, and message rows feed the
            # cold-resume layers and recall; the summary is re-injected as its own
            # dated section instead. created_at uses the messages format (naive
            # local ISO) so history rows and compactions sort together.
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS compactions (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    trigger TEXT NOT NULL DEFAULT 'auto',
                    pre_tokens INTEGER,
                    post_tokens INTEGER,
                    duration_ms INTEGER,
                    summary TEXT NOT NULL DEFAULT ''
                )
            """)
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_compactions_session_created "
                "ON compactions(session_id, created_at)"
            )
            # Bump only from 11: a failed v11 (left at 10 to retry next startup)
            # must not be skipped by the fast path. The table above is idempotent.
            cursor = await conn.execute("PRAGMA user_version")
            if (await cursor.fetchone())[0] >= 11:
                await conn.execute("PRAGMA user_version = 12")
            await conn.commit()
            logger.info("Migration v12: compactions table")

        if current_version < 13:
            # Version 13: drop the transcript recall index. transcript_chunks was a
            # second copy of the SDK jsonl transcripts (~470 MB with its FTS),
            # indexed once per session and never updated or pruned, and read only
            # by the legacy recall fallback. Past conversations are recalled from
            # messages_fts. The orphan vec0 table `transcript_vec` (vector leg,
            # removed 2026-08-14) needs the sqlite-vec module to drop and holds no
            # data, so it is left alone. Freed pages are reused; the file shrinks
            # only on a VACUUM.
            try:
                for _tbl in ("transcript_fts", "transcript_chunks",
                             "transcript_chunks_index_state"):
                    await conn.execute(f"DROP TABLE IF EXISTS {_tbl}")
                cursor = await conn.execute("PRAGMA user_version")
                if (await cursor.fetchone())[0] >= 12:
                    await conn.execute("PRAGMA user_version = 13")
                await conn.commit()
                logger.info("Migration v13: dropped transcript_chunks / transcript_fts")
            except Exception as exc:
                logger.error("Migration v13: transcript drop failed (will retry on "
                             "next startup): %s: %s", type(exc).__name__, exc)

        if current_version < 14:
            # Version 14: send_requests (core/send_requests.py, design
            # chat-transcript-single-source.md S2). One row per send, keyed by its
            # client_id: the send reserves it before doing anything, so the same
            # client_id sent again — a retry, a resend after SESSION_BUSY, a first
            # send retried before its session existed, a channel redelivery — is
            # answered from this row instead of running again. It records only what
            # nothing else does (the send was taken, its session, its user row);
            # whether that row is still queued is the row's own sent/pending_seq.
            # `owner` is the process that reserved it: a reservation a dead process
            # left before writing its user row may be taken again.
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS send_requests (
                    client_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    owner TEXT NOT NULL,
                    user_message_id TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_send_requests_created "
                "ON send_requests(created_at)"
            )
            cursor = await conn.execute("PRAGMA user_version")
            if (await cursor.fetchone())[0] >= 13:
                await conn.execute("PRAGMA user_version = 14")
            await conn.commit()
            logger.info("Migration v14: send_requests table")

        if current_version < 15:
            # Version 15: transcript revisions (design chat-transcript-single-source
            # S1 3.1). Every write to a session's transcript — a messages row
            # inserted, changed (content / sent / metadata) or deleted, a compaction
            # inserted or changed — bumps the session's rev IN THE SAME TRANSACTION,
            # by trigger, so no write path can skip it. The row's rev is kept in
            # transcript_revs (not a messages column: setting a column from an
            # INSERT trigger is an UPDATE, which would re-run the FTS triggers on
            # every insert). deleted_rev: the rev of the last delete — an
            # incremental read from before it cannot see the removal.
            for stmt in _TRANSCRIPT_REV_DDL:
                await conn.execute(stmt)
            cursor = await conn.execute("PRAGMA user_version")
            if (await cursor.fetchone())[0] >= 14:
                await conn.execute("PRAGMA user_version = 15")
            await conn.commit()
            logger.info("Migration v15: transcript revisions")

        if current_version < 16:
            # Version 16: immutable input-event provenance used by CDF. Keep the
            # DDL and version bump in one explicit transaction: a failed CREATE
            # must leave user_version behind so startup retries it.
            await conn.execute("BEGIN")
            try:
                await conn.execute("""
                    CREATE TABLE IF NOT EXISTS session_inputs (
                        event_id TEXT PRIMARY KEY,
                        session_id TEXT NOT NULL,
                        kind TEXT NOT NULL,
                        trust TEXT NOT NULL CHECK (trust IN ('user', 'external', 'agent', 'measured')),
                        content_hash TEXT NOT NULL,
                        ref TEXT,
                        root_id TEXT,
                        created_at TEXT NOT NULL
                    )
                """)
                await conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_session_inputs_session_created "
                    "ON session_inputs(session_id, created_at)"
                )
                cursor = await conn.execute("PRAGMA user_version")
                if (await cursor.fetchone())[0] >= 15:
                    await conn.execute("PRAGMA user_version = 16")
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
            logger.info("Migration v16: session input provenance ledger")


        if current_version < 17 and (
                await (await conn.execute("PRAGMA user_version")).fetchone())[0] >= 16:
            # Version 17: every session input points at its immutable evidence root,
            # and structured measurements use the already-supported measured trust.
            columns = await (await conn.execute(
                "PRAGMA table_info(session_inputs)")).fetchall()
            names = {row[1] for row in columns}
            schema_row = await (await conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='session_inputs'"
            )).fetchone()
            schema_sql = str(schema_row[0] if schema_row else "")
            if "root_id" not in names or "'measured'" not in schema_sql:
                await conn.execute("BEGIN")
                try:
                    await conn.execute("ALTER TABLE session_inputs RENAME TO session_inputs_v16")
                    await conn.execute("DROP INDEX IF EXISTS idx_session_inputs_session_created")
                    await conn.execute("""
                        CREATE TABLE session_inputs (
                            event_id TEXT PRIMARY KEY,
                            session_id TEXT NOT NULL,
                            kind TEXT NOT NULL,
                            trust TEXT NOT NULL CHECK (
                                trust IN ('user', 'external', 'agent', 'measured')),
                            content_hash TEXT NOT NULL,
                            ref TEXT,
                            root_id TEXT,
                            created_at TEXT NOT NULL
                        )
                    """)
                    root_expr = "root_id" if "root_id" in names else "NULL"
                    await conn.execute(
                        "INSERT INTO session_inputs(event_id,session_id,kind,trust,content_hash,"
                        "ref,root_id,created_at) SELECT event_id,session_id,kind,trust,content_hash,"
                        f"ref,{root_expr},created_at FROM session_inputs_v16"
                    )
                    await conn.execute("DROP TABLE session_inputs_v16")
                    await conn.execute(
                        "CREATE INDEX idx_session_inputs_session_created "
                        "ON session_inputs(session_id, created_at)"
                    )
                    await conn.execute("PRAGMA user_version = 17")
                    await conn.commit()
                except Exception:
                    await conn.rollback()
                    raise
            else:
                await conn.execute("PRAGMA user_version = 17")
                await conn.commit()
            logger.info("Migration v17: session input evidence roots")

        if current_version < 18 and (
                await (await conn.execute("PRAGMA user_version")).fetchone())[0] >= 17:
            # Version 18: the platform's one usage ledger (core/usage_accounting, design
            # 2026-10-29-usage-accounting): one row per model per billed call or CLI
            # result, the four kinds of token apart, the row's own cost (never a running
            # total), who spent it. New table only: nothing existing is touched.
            await conn.execute("BEGIN")
            try:
                for stmt in _USAGE_LEDGER_DDL:
                    await conn.execute(stmt)
                await conn.execute("PRAGMA user_version = 18")
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
            logger.info("Migration v18: usage ledger")

        if current_version < 19 and (
                await (await conn.execute("PRAGMA user_version")).fetchone())[0] >= 18:
            # Version 19: hive_instances.origin_secret, the per-Hive value CloudFront sends
            # as X-Swarm-Origin and the Hive's Caddy requires (design
            # 2026-11-04-kirocrew-borrow §3.C1). Additive only: one nullable column, no
            # row touched. It sits next to auth_password; the API response models list
            # their fields, so no endpoint returns it.
            await conn.execute("BEGIN")
            try:
                cols = {r[1] for r in await (await conn.execute(
                    "PRAGMA table_info(hive_instances)")).fetchall()}
                if cols and "origin_secret" not in cols:   # no table: nothing to add to
                    await conn.execute("ALTER TABLE hive_instances ADD COLUMN origin_secret TEXT")
                await conn.execute("PRAGMA user_version = 19")
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
            logger.info("Migration v19: hive_instances.origin_secret")

        if current_version < 20 and (
                await (await conn.execute("PRAGMA user_version")).fetchone())[0] >= 19:
            # Version 20: the Inbox tables (_INBOX_DDL, design 2026-11-20-inbox §5). New
            # tables only, nothing existing is touched; DDL and the version bump in one
            # transaction, so a failed CREATE leaves user_version at 19 and startup retries.
            await conn.execute("BEGIN")
            try:
                for stmt in _INBOX_DDL:
                    await conn.execute(stmt)
                await conn.execute("PRAGMA user_version = 20")
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
            logger.info("Migration v20: Inbox tables")

        if current_version < 21 and (
                await (await conn.execute("PRAGMA user_version")).fetchone())[0] >= 20:
            # Version 21: hive_instances.carrier and runtime_arn (design
            # 2026-11-20-swarm-out-multi-carrier §6.8). ``carrier`` says which executor a row
            # is (``ec2``: a Hive EC2 instance, every row before this; ``agentcore``: the
            # account's AgentCore runtime, core/carriers/agentcore); ``runtime_arn`` is that
            # runtime's ARN. Additive only: each column added when missing, no row touched
            # (every existing row reads ``ec2`` through the default).
            await conn.execute("BEGIN")
            try:
                cols = {r[1] for r in await (await conn.execute(
                    "PRAGMA table_info(hive_instances)")).fetchall()}
                if cols and "carrier" not in cols:      # no table: nothing to add to
                    await conn.execute(
                        "ALTER TABLE hive_instances ADD COLUMN carrier TEXT NOT NULL DEFAULT 'ec2'")
                if cols and "runtime_arn" not in cols:
                    await conn.execute("ALTER TABLE hive_instances ADD COLUMN runtime_arn TEXT")
                await conn.execute("PRAGMA user_version = 21")
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
            logger.info("Migration v21: hive_instances.carrier, runtime_arn")

        if current_version < 22 and (
                await (await conn.execute("PRAGMA user_version")).fetchone())[0] >= 21:
            # Version 22: hive_instances.idle_stop_minutes, one EC2 Hive's own idle stop
            # (core/hive_idle): NULL follows the app config's hive_idle_stop_minutes (the
            # default), 0 is always on (the Host never stops it), N > 0 stops it after N idle
            # minutes. Additive only: one nullable column, no row touched, so every existing
            # Hive reads NULL and behaves as before until someone sets it.
            await conn.execute("BEGIN")
            try:
                cols = {r[1] for r in await (await conn.execute(
                    "PRAGMA table_info(hive_instances)")).fetchall()}
                if cols and "idle_stop_minutes" not in cols:   # no table: nothing to add to
                    await conn.execute(
                        "ALTER TABLE hive_instances ADD COLUMN idle_stop_minutes INTEGER")
                await conn.execute("PRAGMA user_version = 22")
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
            logger.info("Migration v22: hive_instances.idle_stop_minutes")

        if current_version < 23 and (
                await (await conn.execute("PRAGMA user_version")).fetchone())[0] >= 22:
            # Version 23: hive_instances.carrier_config (design
            # docs/design/2026-11-24-swarm-out-ssh-machine.md §4.2): the JSON settings of a
            # ``carrier = 'ssh'`` row (its SSH host, ports, AWS source profile, mounts, whether
            # it takes tasks that need no private network). Read only by core/carriers/ssh and
            # hive/ssh_provisioner. Additive only: the column added when missing, no row touched.
            # idle_stop_minutes too when missing: a store an earlier build of this change
            # stamped 22 (its v22 was carrier_config) never ran the idle stop's v22.
            await conn.execute("BEGIN")
            try:
                cols = {r[1] for r in await (await conn.execute(
                    "PRAGMA table_info(hive_instances)")).fetchall()}
                if cols and "carrier_config" not in cols:   # no table: nothing to add to
                    await conn.execute("ALTER TABLE hive_instances ADD COLUMN carrier_config TEXT")
                if cols and "idle_stop_minutes" not in cols:
                    await conn.execute("ALTER TABLE hive_instances ADD COLUMN idle_stop_minutes INTEGER")
                await conn.execute("PRAGMA user_version = 23")
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
            logger.info("Migration v23: hive_instances.carrier_config")

        if current_version < 24 and (
                await (await conn.execute("PRAGMA user_version")).fetchone())[0] >= 23:
            # Version 24: hive_instances.active_at, when an EC2 Hive last came up (provisioned
            # or started: hive/provisioner ``_update_instance(came_up=True)``). The idle stop
            # (core/hive_idle) counts idle time from it, never from ``updated_at``, which every
            # update attempt also writes (release review 2026-11-25 H1). Additive only: one
            # nullable column, no row touched; NULL counts from this Host's own start.
            await conn.execute("BEGIN")
            try:
                cols = {r[1] for r in await (await conn.execute(
                    "PRAGMA table_info(hive_instances)")).fetchall()}
                if cols and "active_at" not in cols:   # no table: nothing to add to
                    await conn.execute("ALTER TABLE hive_instances ADD COLUMN active_at TEXT")
                await conn.execute("PRAGMA user_version = 24")
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
            logger.info("Migration v24: hive_instances.active_at")

        if current_version < 25 and (
                await (await conn.execute("PRAGMA user_version")).fetchone())[0] >= 24:
            # Version 25: hive_access (design docs/design/2026-11-26-hive-access-credentials.md):
            # the person keys of an EC2 Hive, each a bcrypt hash only (the password is shown
            # once when the key is made, never stored); hive/access.py reads and writes it.
            # A key leaves with its Hive: the trigger deletes a Hive's rows when its
            # hive_instances row is deleted (it is deleted in several places, and
            # foreign keys are not on for every connection). Additive only.
            await conn.execute("BEGIN")
            try:
                await conn.execute("""
                    CREATE TABLE IF NOT EXISTS hive_access (
                        id TEXT PRIMARY KEY,
                        hive_id TEXT NOT NULL,
                        user TEXT NOT NULL,
                        label TEXT,
                        pass_hash TEXT NOT NULL,
                        legacy INTEGER NOT NULL DEFAULT 0,
                        created_at TEXT NOT NULL,
                        UNIQUE (hive_id, user)
                    )
                """)
                has_hives = await (await conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='hive_instances'"
                )).fetchone()
                if has_hives:
                    await conn.execute("""
                    CREATE TRIGGER IF NOT EXISTS hive_access_with_hive
                    AFTER DELETE ON hive_instances
                    BEGIN
                        DELETE FROM hive_access WHERE hive_id = OLD.id;
                    END
                """)
                await conn.execute("PRAGMA user_version = 25")
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
            logger.info("Migration v25: hive_access")

        if current_version < 26 and (
                await (await conn.execute("PRAGMA user_version")).fetchone())[0] >= 25:
            # Version 26: the Inbox Bot (design 2026-11-27-bots §8): inbox_owner_feedback (in
            # _INBOX_DDL too, so a database migrating from before v20 gets it there) and
            # inbox_drafts.evidence, the research notes a Bot-prepared draft carries (JSON
            # list). Additive only; the column is added only when it is missing.
            await conn.execute("BEGIN")
            try:
                for stmt in _INBOX_DDL:
                    if "inbox_owner_feedback" in stmt:
                        await conn.execute(stmt)
                cols = {r[1] for r in await (await conn.execute(
                    "PRAGMA table_info(inbox_drafts)")).fetchall()}
                if cols and "evidence" not in cols:
                    await conn.execute(
                        "ALTER TABLE inbox_drafts ADD COLUMN evidence TEXT NOT NULL DEFAULT '[]'")
                await conn.execute("PRAGMA user_version = 26")
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
            logger.info("Migration v26: inbox_owner_feedback, inbox_drafts.evidence")

        if current_version < 27 and (
                await (await conn.execute("PRAGMA user_version")).fetchone())[0] >= 26:
            # Version 27: inbox_sources.failing_s, the pull-window seconds covered by a
            # source's current run of failed pulls (core/inbox/health.py: a source failing for
            # long enough is stalled and reaches Needs You). Written by the runner on each
            # failed pull, reset by a successful one. Additive only: one nullable column, no
            # row touched; NULL counts as 0, so an existing failing source starts its streak
            # at its next failed pull. It was built in parallel with v26 and first numbered
            # 26 too, so a database a test build took to "v26" by either change gets both
            # here: every step adds only what is missing.
            await conn.execute("BEGIN")
            try:
                for stmt in _INBOX_DDL:
                    if "inbox_owner_feedback" in stmt:
                        await conn.execute(stmt)
                cols = {r[1] for r in await (await conn.execute(
                    "PRAGMA table_info(inbox_drafts)")).fetchall()}
                if cols and "evidence" not in cols:
                    await conn.execute(
                        "ALTER TABLE inbox_drafts ADD COLUMN evidence TEXT NOT NULL DEFAULT '[]'")
                cols = {r[1] for r in await (await conn.execute(
                    "PRAGMA table_info(inbox_sources)")).fetchall()}
                if cols and "failing_s" not in cols:   # no table: nothing to add to
                    await conn.execute("ALTER TABLE inbox_sources ADD COLUMN failing_s REAL")
                await conn.execute("PRAGMA user_version = 27")
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
            logger.info("Migration v27: inbox_sources.failing_s")

        if current_version < 28 and (
                await (await conn.execute("PRAGMA user_version")).fetchone())[0] >= 27:
            # Version 28: inbox_send_buttons, the Bot DM's single-use Send buttons (design
            # 2026-11-27-bots §18; in _INBOX_DDL too, so a database migrating from before
            # v20 gets it there). Additive only. Built in parallel with v27 and first
            # numbered 27, so a test build's "v27" may have either change: every step adds
            # only what is missing.
            await conn.execute("BEGIN")
            try:
                for stmt in _INBOX_DDL:
                    if "inbox_send_buttons" in stmt or "inbox_owner_feedback" in stmt:
                        await conn.execute(stmt)
                cols = {r[1] for r in await (await conn.execute(
                    "PRAGMA table_info(inbox_sources)")).fetchall()}
                if cols and "failing_s" not in cols:
                    await conn.execute("ALTER TABLE inbox_sources ADD COLUMN failing_s REAL")
                await conn.execute("PRAGMA user_version = 28")
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
            logger.info("Migration v28: inbox_send_buttons")

        if current_version < 29 and (
                await (await conn.execute("PRAGMA user_version")).fetchone())[0] >= 28:
            # Version 29: the Bots permission ladder (design 2026-11-27-bots §6.3, B5):
            # inbox_drafts.target (the ReplyTarget JSON the draft was made for) and
            # target_sha (its fingerprint), so a Bot's automatic send is bound to what the
            # draft targets (core.inbox.send.send_prepared). Additive only. Built in
            # parallel with v27 and v28 and first numbered 27, so a test build's "v27"
            # may already have these columns (v28 then adds what that build lacked): each
            # column is added only when it is missing.
            await conn.execute("BEGIN")
            try:
                cols = {r[1] for r in await (await conn.execute(
                    "PRAGMA table_info(inbox_drafts)")).fetchall()}
                if cols and "target" not in cols:
                    await conn.execute(
                        "ALTER TABLE inbox_drafts ADD COLUMN target TEXT NOT NULL DEFAULT '{}'")
                if cols and "target_sha" not in cols:
                    await conn.execute(
                        "ALTER TABLE inbox_drafts ADD COLUMN target_sha TEXT NOT NULL DEFAULT ''")
                await conn.execute("PRAGMA user_version = 29")
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
            logger.info("Migration v29: inbox_drafts.target, inbox_drafts.target_sha")

        if current_version < 30 and (
                await (await conn.execute("PRAGMA user_version")).fetchone())[0] >= 29:
            # Version 30: a draft the person has seen in the app (design 2026-11-27-bots
            # §18 item 8, §22): inbox_drafts.shown_at (when the desktop UI first displayed
            # it, NULL until then) and shown_sha (the sha256 of the text it displayed).
            # Written only by POST /api/inbox/items/{id}/draft/shown. Additive
            # only; each column is added only when it is missing.
            await conn.execute("BEGIN")
            try:
                cols = {r[1] for r in await (await conn.execute(
                    "PRAGMA table_info(inbox_drafts)")).fetchall()}
                if cols and "shown_at" not in cols:
                    await conn.execute("ALTER TABLE inbox_drafts ADD COLUMN shown_at TEXT")
                if cols and "shown_sha" not in cols:
                    await conn.execute(
                        "ALTER TABLE inbox_drafts ADD COLUMN shown_sha TEXT NOT NULL DEFAULT ''")
                await conn.execute("PRAGMA user_version = 30")
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
            logger.info("Migration v30: inbox_drafts.shown_at, inbox_drafts.shown_sha")

        if current_version < 31 and (
                await (await conn.execute("PRAGMA user_version")).fetchone())[0] >= 30:
            # Version 31: bot_record_hashes (core/bots/record_hashes, design
            # 2026-12-01-bots-entry §4A.2 B). The table, and once, the first row of each
            # record of the Bots that exist now (record_hashes.baseline: their files as
            # they are); from then on rows come only from the Bot store's writes, and a
            # record with no row waits for the person's confirm.
            from core.bots import record_hashes as _hashes
            from core.bots.store import bots_root as _bots_root
            first = _hashes.baseline(_bots_root())
            await conn.execute("BEGIN")
            try:
                for stmt in _BOT_RECORD_HASHES_DDL:
                    await conn.execute(stmt)
                for bot_id, kind, sha, at in first:
                    await conn.execute(
                        "INSERT OR IGNORE INTO bot_record_hashes (bot_id, kind, version, sha256, at) "
                        "VALUES (?, ?, 1, ?, ?)", (bot_id, kind, sha, at))
                await conn.execute("PRAGMA user_version = 31")
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
            logger.info("Migration v31: bot_record_hashes")

        if current_version < 32 and (
                await (await conn.execute("PRAGMA user_version")).fetchone())[0] >= 31:
            # Version 32: the protected records the Bots' wakes also read (core/bots/
            # record_hashes, closeout 2026-12-01 §5.6): each Bot's state.json and
            # watch.json, the definition (bot.yaml) of each Bot with an acceptance (drafts
            # get none) and the one brain_visibility.json, their first rows from the files
            # as they are now (record_hashes.baseline_v32). Rows only: no table changes.
            from config import get_swarmws as _swarmws
            from core.bots import record_hashes as _hashes
            from core.bots.store import bots_root as _bots_root
            try:
                _ws = _swarmws()
            except Exception:  # noqa: BLE001 — no workspace: no definition rows (each waits for a confirm)
                _ws = None
            first = _hashes.baseline_v32(_bots_root(), _ws)
            await conn.execute("BEGIN")
            try:
                for stmt in _BOT_RECORD_HASHES_DDL:
                    await conn.execute(stmt)
                for bot_id, kind, sha, at in first:
                    await conn.execute(
                        "INSERT OR IGNORE INTO bot_record_hashes (bot_id, kind, version, sha256, at) "
                        "VALUES (?, ?, 1, ?, ?)", (bot_id, kind, sha, at))
                await conn.execute("PRAGMA user_version = 32")
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
            logger.info("Migration v32: bot_record_hashes baseline of the Bots' other records")

        if current_version < 33 and (
                await (await conn.execute("PRAGMA user_version")).fetchone())[0] >= 32:
            # Version 33: hive_instances.claim_boot, the boot id (core/boot_id) of the process
            # that claimed the row ('updating', 'restarting', 'deleting': hive/claims.py), so
            # the next start releases a claim nothing runs under at once, never by its age.
            # Additive only: one nullable column, no row touched; NULL is a claim of a daemon
            # from before it, released like another boot's.
            await conn.execute("BEGIN")
            try:
                cols = {r[1] for r in await (await conn.execute(
                    "PRAGMA table_info(hive_instances)")).fetchall()}
                if cols and "claim_boot" not in cols:   # no table: nothing to add to
                    await conn.execute("ALTER TABLE hive_instances ADD COLUMN claim_boot TEXT")
                await conn.execute("PRAGMA user_version = 33")
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
            logger.info("Migration v33: hive_instances.claim_boot")

        if current_version < 34 and (
                await (await conn.execute("PRAGMA user_version")).fetchone())[0] >= 33:
            # Version 34: claim_owner, the core/owner_id token (pid and start time) of the
            # process that holds a claim: messages (a pending row claimed or a steer in flight,
            # core/session_pending) and hive_instances (an Elastic Workers change,
            # hive/agentcore_provisioner), so a reader settles a claim whose owner is gone and
            # never one a live backend still holds. Additive only: nullable columns, no row
            # touched; NULL is a claim from before it, settled as before.
            await conn.execute("BEGIN")
            try:
                cols = {r[1] for r in await (await conn.execute(
                    "PRAGMA table_info(messages)")).fetchall()}
                if cols and "claim_owner" not in cols:
                    await conn.execute("ALTER TABLE messages ADD COLUMN claim_owner TEXT")
                cols = {r[1] for r in await (await conn.execute(
                    "PRAGMA table_info(hive_instances)")).fetchall()}
                if cols and "claim_owner" not in cols:
                    await conn.execute("ALTER TABLE hive_instances ADD COLUMN claim_owner TEXT")
                await conn.execute("PRAGMA user_version = 34")
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
            logger.info("Migration v34: messages.claim_owner, hive_instances.claim_owner")

        if current_version < 35 and (
                await (await conn.execute("PRAGMA user_version")).fetchone())[0] >= 34:
            # Version 35: hive_instances.request_id, the id of the person's "Add" click that
            # created the row (hive/fleet.add_one), unique where set: a repeated or retried
            # request of the same click returns that Hive, also after a restart, and never
            # inserts a second. Additive only: one nullable column and a partial index, no
            # row touched; NULL is a Hive created any other way.
            await conn.execute("BEGIN")
            try:
                cols = {r[1] for r in await (await conn.execute(
                    "PRAGMA table_info(hive_instances)")).fetchall()}
                if cols:                                   # no table: nothing to add to
                    if "request_id" not in cols:
                        await conn.execute("ALTER TABLE hive_instances ADD COLUMN request_id TEXT")
                    await conn.execute(
                        "CREATE UNIQUE INDEX IF NOT EXISTS idx_hive_instances_request_id "
                        "ON hive_instances(request_id) WHERE request_id IS NOT NULL")
                await conn.execute("PRAGMA user_version = 35")
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
            logger.info("Migration v35: hive_instances.request_id")

        if current_version < 36 and (
                await (await conn.execute("PRAGMA user_version")).fetchone())[0] >= 35:
            # Version 36: todos.done_when, closed_by and source_ref (core/todo_conditions: a
            # ToDo's completion condition, the evidence an automatic close stored, the external
            # object it is about) and the source_ref index. The legacy block adds them only to a
            # store at user_version 0 and the SCHEMA only to a new one, so every store already
            # at 35 needs this step. Additive only: three nullable columns, no row touched.
            await conn.execute("BEGIN")
            try:
                cols = {r[1] for r in await (await conn.execute(
                    "PRAGMA table_info(todos)")).fetchall()}
                if cols:                                   # no table: nothing to add to
                    for col in ("done_when", "closed_by", "source_ref"):
                        if col not in cols:
                            await conn.execute(f"ALTER TABLE todos ADD COLUMN {col} TEXT")
                    await conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_todos_source_ref ON todos(source_ref)")
                await conn.execute("PRAGMA user_version = 36")
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
            logger.info("Migration v36: todos.done_when, closed_by, source_ref")

        if current_version < 37 and (
                await (await conn.execute("PRAGMA user_version")).fetchone())[0] >= 36:
            # Version 37: hive_instances.alias, the short name the person gives one of their
            # machines (core/hive_alias), shown wherever the machine is named; ``name`` stays
            # the key. Additive only: one nullable column, no row touched; NULL is a machine
            # without one.
            await conn.execute("BEGIN")
            try:
                cols = {r[1] for r in await (await conn.execute(
                    "PRAGMA table_info(hive_instances)")).fetchall()}
                if cols and "alias" not in cols:           # no table: nothing to add to
                    await conn.execute("ALTER TABLE hive_instances ADD COLUMN alias TEXT")
                await conn.execute("PRAGMA user_version = 37")
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
            logger.info("Migration v37: hive_instances.alias")

        if current_version < 38 and (
                await (await conn.execute("PRAGMA user_version")).fetchone())[0] >= 37:
            # Version 38: ToDo admission (design 2026-12-24-todo-admission-and-close-judge
            # §3.1, core/todo_admission): who must act (owner), why a model-written ToDo is
            # the person's (person_reason), when Swarm starts its own (start_when, a JSON
            # condition) and why this priority (priority_reason). Additive only: four
            # nullable columns, no row touched; a row without an owner is read with its
            # effective owner (todo_admission.effective_owner).
            await conn.execute("BEGIN")
            try:
                cols = {r[1] for r in await (await conn.execute(
                    "PRAGMA table_info(todos)")).fetchall()}
                if cols:                                   # no table: nothing to add to
                    for col, decl in _TODO_ADMISSION_COLS.items():
                        if col not in cols:
                            await conn.execute(f"ALTER TABLE todos ADD COLUMN {col} {decl}")
                await conn.execute("PRAGMA user_version = 38")
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
            logger.info("Migration v38: todos.owner, person_reason, start_when, priority_reason")

        if current_version < 39 and (
                await (await conn.execute("PRAGMA user_version")).fetchone())[0] >= 38:
            # Version 39: model_waits (core/model_wait): a chat turn that failed because the
            # model could not be reached waits here, across a restart, until its one
            # continuation deletes the row. Additive only: a new, empty table.
            await conn.execute("BEGIN")
            try:
                await conn.execute(_MODEL_WAITS_DDL)
                await conn.execute("PRAGMA user_version = 39")
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
            logger.info("Migration v39: model_waits table")

        if current_version < 40 and (
                await (await conn.execute("PRAGMA user_version")).fetchone())[0] >= 39:
            # Version 40: inbox_auto_replies (core/inbox/auto_reply), in _INBOX_DDL. Additive
            # only: a new, empty table and its indexes.
            await conn.execute("BEGIN")
            try:
                for stmt in _INBOX_DDL:
                    if "inbox_auto_replies" in stmt:
                        await conn.execute(stmt)
                await conn.execute("PRAGMA user_version = 40")
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
            logger.info("Migration v40: inbox_auto_replies table")

    async def _run_legacy_migrations(self, conn: aiosqlite.Connection) -> None:
        """Legacy detection-based column migrations for pre-user_version databases.

        Uses PRAGMA table_info to detect missing columns and adds them.
        All migrations are idempotent. This method only runs when
        user_version == 0 (first time encountering user_version system).
        """
        # Migration: Add plugin_ids column to agents table (added 2026-01-19)
        # Can be removed after all existing deployments are migrated
        cursor = await conn.execute("PRAGMA table_info(agents)")
        columns = await cursor.fetchall()
        column_names = [col[1] for col in columns]

        if "plugin_ids" not in column_names:
            logger.info("Running migration: Adding plugin_ids column to agents table")
            await conn.execute("ALTER TABLE agents ADD COLUMN plugin_ids TEXT DEFAULT '[]'")
            await conn.commit()
            logger.info("Migration complete: plugin_ids column added")

        # Migration: Add work_dir column to sessions table (added 2026-01-25)
        # Stores the working directory for session continuity (e.g., when answering AskUserQuestion)
        cursor = await conn.execute("PRAGMA table_info(sessions)")
        session_columns = await cursor.fetchall()
        session_column_names = [col[1] for col in session_columns]

        if "work_dir" not in session_column_names:
            logger.info("Running migration: Adding work_dir column to sessions table")
            await conn.execute("ALTER TABLE sessions ADD COLUMN work_dir TEXT")
            await conn.commit()
            logger.info("Migration complete: work_dir column added")

        # Migration: Add workspace_id column to sessions table (added 2026-02-15)
        # Stores the Swarm Workspace ID for session workspace tracking (Requirement 5.7)
        if "workspace_id" not in session_column_names:
            logger.info("Running migration: Adding workspace_id column to sessions table")
            await conn.execute("ALTER TABLE sessions ADD COLUMN workspace_id TEXT")
            await conn.commit()
            logger.info("Migration complete: workspace_id column added")

        # Migration: Add updated_at column to tasks table (added 2026-02-03)
        # Required by base SQLiteTable.put() method
        cursor = await conn.execute("PRAGMA table_info(tasks)")
        tasks_columns = await cursor.fetchall()
        tasks_column_names = [col[1] for col in tasks_columns]

        if "updated_at" not in tasks_column_names:
            logger.info("Running migration: Adding updated_at column to tasks table")
            # Set default to current timestamp for existing rows (datetime already imported at module level)
            await conn.execute(f"ALTER TABLE tasks ADD COLUMN updated_at TEXT DEFAULT '{datetime.now().isoformat()}'")
            await conn.commit()
            logger.info("Migration complete: updated_at column added")

        # Migration: Add sandbox_enabled column to agents table (added 2026-02-10)
        # Per-agent sandbox toggle, defaults to enabled
        if "sandbox_enabled" not in column_names:
            logger.info("Running migration: Adding sandbox_enabled column to agents table")
            await conn.execute("ALTER TABLE agents ADD COLUMN sandbox_enabled INTEGER DEFAULT 1")
            await conn.commit()
            logger.info("Migration complete: sandbox_enabled column added")

        # Migration: Add is_default column to agents table (added 2026-02-13)
        # Marks the protected default agent that cannot be deleted
        if "is_default" not in column_names:
            logger.info("Running migration: Adding is_default column to agents table")
            await conn.execute("ALTER TABLE agents ADD COLUMN is_default INTEGER DEFAULT 0")
            await conn.commit()
            logger.info("Migration complete: is_default column added")

        # Migration: Add is_system_agent column to agents table (added 2026-02-15)
        # Marks the protected system agent (SwarmAgent) that cannot be deleted or renamed
        if "is_system_agent" not in column_names:
            logger.info("Running migration: Adding is_system_agent column to agents table")
            await conn.execute("ALTER TABLE agents ADD COLUMN is_system_agent INTEGER DEFAULT 0")
            await conn.commit()
            logger.info("Migration complete: is_system_agent column added")

        # Migration: Add is_system column to mcp_servers table (added 2026-02-15)
        # Marks system MCP servers that are automatically bound to SwarmAgent
        cursor = await conn.execute("PRAGMA table_info(mcp_servers)")
        mcp_columns = await cursor.fetchall()
        mcp_column_names = [col[1] for col in mcp_columns]

        if "is_system" not in mcp_column_names:
            logger.info("Running migration: Adding is_system column to mcp_servers table")
            await conn.execute("ALTER TABLE mcp_servers ADD COLUMN is_system INTEGER DEFAULT 0")
            await conn.commit()
            logger.info("Migration complete: is_system column added to mcp_servers")

        # Migration: Add excluded_sources column to workspace_knowledgebases table (added 2026-02-25)
        # Stores JSON array of KnowledgebaseSource IDs to exclude from inheritance
        # Validates: Requirements 19.5
        cursor = await conn.execute("PRAGMA table_info(workspace_knowledgebases)")
        kb_columns = await cursor.fetchall()
        kb_column_names = [col[1] for col in kb_columns]

        if "excluded_sources" not in kb_column_names:
            logger.info("Running migration: Adding excluded_sources column to workspace_knowledgebases table")
            await conn.execute("ALTER TABLE workspace_knowledgebases ADD COLUMN excluded_sources TEXT DEFAULT '[]'")
            await conn.commit()
            logger.info("Migration complete: excluded_sources column added")

        # ============================================================================
        # Chat Thread Project Association Migrations (Cadence 4 — SwarmWS Intelligence)
        # Validates: Requirements 26.5, 26.6, 37.1, 37.2, 37.3
        # Safe schema evolution: ADD COLUMN IF NOT EXISTS for existing DBs.
        # On clean installs these columns already exist in the CREATE TABLE.
        # ============================================================================
        cursor = await conn.execute("PRAGMA table_info(chat_threads)")
        chat_thread_columns = await cursor.fetchall()
        chat_thread_column_names = [col[1] for col in chat_thread_columns]

        if "project_id" not in chat_thread_column_names:
            logger.info("Running migration: Adding project_id column to chat_threads table")
            await conn.execute("ALTER TABLE chat_threads ADD COLUMN project_id TEXT DEFAULT NULL")
            await conn.commit()
            logger.info("Migration complete: project_id column added to chat_threads")

        if "context_version" not in chat_thread_column_names:
            logger.info("Running migration: Adding context_version column to chat_threads table")
            await conn.execute("ALTER TABLE chat_threads ADD COLUMN context_version INTEGER DEFAULT 0")
            await conn.commit()
            logger.info("Migration complete: context_version column added to chat_threads")

        # Ensure index exists (safe: CREATE INDEX IF NOT EXISTS)
        try:
            await conn.execute("CREATE INDEX IF NOT EXISTS idx_chat_threads_project_id ON chat_threads(project_id)")
            await conn.commit()
        except Exception:
            pass  # Index may already exist

        # ============================================================================
        # Workspace Refactor Migrations (Task 1.8)
        # Validates: Requirements 5.1, 13.2, 13.3, 13.4, 19.2, 19.4
        # ============================================================================

        # Migration: Add workspace_id, source_todo_id, blocked_reason, priority, description columns to tasks table
        # Validates: Requirements 5.1, 13.2, 13.3, 13.4
        # Re-fetch tasks columns in case they were updated earlier in this migration run
        cursor = await conn.execute("PRAGMA table_info(tasks)")
        tasks_columns = await cursor.fetchall()
        tasks_column_names = [col[1] for col in tasks_columns]

        if "workspace_id" not in tasks_column_names:
            logger.info("Running migration: Adding workspace_id column to tasks table")
            await conn.execute("ALTER TABLE tasks ADD COLUMN workspace_id TEXT")
            await conn.commit()
            logger.info("Migration complete: workspace_id column added to tasks")

        if "source_todo_id" not in tasks_column_names:
            logger.info("Running migration: Adding source_todo_id column to tasks table")
            await conn.execute("ALTER TABLE tasks ADD COLUMN source_todo_id TEXT")
            await conn.commit()
            logger.info("Migration complete: source_todo_id column added to tasks")

        if "blocked_reason" not in tasks_column_names:
            logger.info("Running migration: Adding blocked_reason column to tasks table")
            await conn.execute("ALTER TABLE tasks ADD COLUMN blocked_reason TEXT")
            await conn.commit()
            logger.info("Migration complete: blocked_reason column added to tasks")

        if "priority" not in tasks_column_names:
            logger.info("Running migration: Adding priority column to tasks table")
            await conn.execute("ALTER TABLE tasks ADD COLUMN priority TEXT DEFAULT 'none'")
            await conn.commit()
            logger.info("Migration complete: priority column added to tasks")

        if "description" not in tasks_column_names:
            logger.info("Running migration: Adding description column to tasks table")
            await conn.execute("ALTER TABLE tasks ADD COLUMN description TEXT")
            await conn.commit()
            logger.info("Migration complete: description column added to tasks")

        # Create index on tasks.workspace_id if it doesn't exist
        try:
            await conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_workspace_id ON tasks(workspace_id)")
            await conn.commit()
        except Exception:
            pass  # Index may already exist

        # Migration: Add is_privileged column to skills table (if table exists)
        # Validates: Requirements 19.2
        # Note: Skills table may not exist if using filesystem-only skills
        cursor = await conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='skills'")
        skills_table_exists = await cursor.fetchone() is not None
        
        if skills_table_exists:
            cursor = await conn.execute("PRAGMA table_info(skills)")
            skills_columns = await cursor.fetchall()
            skills_column_names = [col[1] for col in skills_columns]

            if "is_privileged" not in skills_column_names:
                logger.info("Running migration: Adding is_privileged column to skills table")
                await conn.execute("ALTER TABLE skills ADD COLUMN is_privileged INTEGER DEFAULT 0")
                await conn.commit()
                logger.info("Migration complete: is_privileged column added to skills")

        # Migration: Add is_privileged column to mcp_servers table
        # Validates: Requirements 19.4
        # Re-fetch mcp_servers columns
        cursor = await conn.execute("PRAGMA table_info(mcp_servers)")
        mcp_columns = await cursor.fetchall()
        mcp_column_names = [col[1] for col in mcp_columns]

        if "is_privileged" not in mcp_column_names:
            logger.info("Running migration: Adding is_privileged column to mcp_servers table")
            await conn.execute("ALTER TABLE mcp_servers ADD COLUMN is_privileged INTEGER DEFAULT 0")
            await conn.commit()
            logger.info("Migration complete: is_privileged column added to mcp_servers")

        # Migration: Add source_type column to mcp_servers table (added 2026-02-22)
        # Consistent with skills table source tracking
        # Re-fetch mcp_servers columns in case they were updated earlier
        cursor = await conn.execute("PRAGMA table_info(mcp_servers)")
        mcp_columns = await cursor.fetchall()
        mcp_column_names = [col[1] for col in mcp_columns]

        if "source_type" not in mcp_column_names:
            logger.info("Running migration: Adding source_type column to mcp_servers table")
            await conn.execute("ALTER TABLE mcp_servers ADD COLUMN source_type TEXT DEFAULT 'user'")
            await conn.commit()
            logger.info("Migration complete: source_type column added to mcp_servers")

        # NOTE: swarm_workspaces cleanup and task data migration moved to
        # _run_data_cleanups() — they run regardless of user_version.

        # ============================================================================
        # ToDo Schema Extensions (Swarm Radar ToDos — Sub-Spec 2)
        # Validates: Requirements 5.6
        # Step 1: Add linked_context column (safe ALTER TABLE)
        # Step 2: Update source_type CHECK constraint via table-rebuild
        # ============================================================================

        # Migration Step 1: Add linked_context column to todos table
        cursor = await conn.execute("PRAGMA table_info(todos)")
        todo_columns = await cursor.fetchall()
        todo_column_names = [col[1] for col in todo_columns]

        if "linked_context" not in todo_column_names:
            logger.info("Running migration: Adding linked_context column to todos table")
            await conn.execute("ALTER TABLE todos ADD COLUMN linked_context TEXT")
            await conn.commit()
            logger.info("Migration complete: linked_context column added to todos")

        # Migration Step 1b (run_162b8817): create todo_attachments on existing DBs.
        # The schema CREATE only runs on a fresh init; this backfills older DBs.
        # Idempotent (IF NOT EXISTS) — safe to run every startup.
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS todo_attachments (
                id TEXT PRIMARY KEY,
                todo_id TEXT NOT NULL,
                filename TEXT NOT NULL,
                rel_path TEXT NOT NULL,
                size INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT '',
                FOREIGN KEY (todo_id) REFERENCES todos(id) ON DELETE CASCADE
            )
        """)
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_todo_attachments_todo_id ON todo_attachments(todo_id)"
        )
        await conn.commit()

        # Migration Step 2: Update source_type CHECK constraint to include 'chat' and 'ai_detected'
        # SQLite cannot ALTER CHECK constraints, so we use the table-rebuild pattern.
        # Wrapped in BEGIN IMMEDIATE ... COMMIT for crash safety (PE Finding #7).
        # Idempotency: skip if 'chat' is already in the CREATE TABLE SQL.
        cursor = await conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='todos'"
        )
        row = await cursor.fetchone()
        create_sql = row[0] if row else ""

        if "'chat'" not in create_sql:
            logger.info("Running migration: Updating source_type CHECK constraint in todos table")
            # ⚠️ FUTURE-TRAP (run_d28de5fd): this table-rebuild's INSERT..SELECT copies
            # ONLY the columns listed below. It is a one-time source_type migration and
            # is inert on any DB that already has 'chat' (all current DBs). If you EVER
            # re-trigger a todos rebuild, you MUST add the 10 additive columns
            # (review_state, review_kind, dispatched_session_id, dispatched_tab_label,
            # dispatched_at, completed_at, reviewed_at, done_when, closed_by, source_ref)
            # to BOTH the CREATE and the INSERT..SELECT here, or they will be silently
            # DROPPED. The additive migration (Step 3) runs AFTER this block precisely to
            # avoid that drop.
            await conn.execute("BEGIN IMMEDIATE")
            try:
                await conn.execute("""
                    CREATE TABLE todos_new (
                        id TEXT PRIMARY KEY,
                        workspace_id TEXT NOT NULL,
                        title TEXT NOT NULL,
                        description TEXT,
                        source TEXT,
                        source_type TEXT NOT NULL DEFAULT 'manual'
                            CHECK (source_type IN ('manual','email','slack','meeting','integration','chat','ai_detected')),
                        status TEXT NOT NULL DEFAULT 'pending'
                            CHECK (status IN ('pending','overdue','in_discussion','handled','cancelled','deleted')),
                        priority TEXT NOT NULL DEFAULT 'none'
                            CHECK (priority IN ('high','medium','low','none')),
                        due_date TEXT,
                        linked_context TEXT,
                        task_id TEXT,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                """)
                await conn.execute("""
                    INSERT INTO todos_new
                    SELECT id, workspace_id, title, description, source, source_type,
                           status, priority, due_date, linked_context, task_id,
                           created_at, updated_at
                    FROM todos
                """)
                await conn.execute("DROP TABLE todos")
                await conn.execute("ALTER TABLE todos_new RENAME TO todos")
                # Recreate indexes lost during table rebuild
                await conn.execute("CREATE INDEX IF NOT EXISTS idx_todos_workspace_id ON todos(workspace_id)")
                await conn.execute("CREATE INDEX IF NOT EXISTS idx_todos_status ON todos(status)")
                await conn.execute("CREATE INDEX IF NOT EXISTS idx_todos_due_date ON todos(due_date)")
                await conn.execute("CREATE INDEX IF NOT EXISTS idx_todos_workspace_status ON todos(workspace_id, status)")
                await conn.execute("COMMIT")
                logger.info("Migration complete: source_type CHECK constraint updated in todos")
            except Exception as e:
                await conn.execute("ROLLBACK")
                logger.error("Migration failed: source_type CHECK update in todos: %s", e)
                raise

        # Migration Step 3: ToDo flow-closure columns (run_d28de5fd, 2026-08-01).
        # 7 additive nullable columns for the review/dispatch flow. MUST run AFTER
        # the Step 2 source_type table-rebuild — that rebuild's INSERT..SELECT copies
        # only the 13 legacy columns, so adding these BEFORE it would silently DROP
        # them. Re-fetch PRAGMA here because the rebuild may have just replaced todos.
        # Each new column carries its OWN CHECK — verified enforced on ALTER TABLE ADD
        # COLUMN in sqlite 3.47.1 (only ALTERING an existing column's CHECK needs the
        # table-rebuild pattern). status enum is NOT touched.
        cursor = await conn.execute("PRAGMA table_info(todos)")
        todo_column_names = [col[1] for col in await cursor.fetchall()]
        _flow_cols = {
            "review_state": "TEXT CHECK (review_state IS NULL OR review_state IN ('completed','confirmed','rejected'))",
            "review_kind": "TEXT CHECK (review_kind IS NULL OR review_kind IN ('manual','auto'))",
            "dispatched_session_id": "TEXT",
            "dispatched_tab_label": "TEXT",
            "dispatched_at": "TEXT",
            "completed_at": "TEXT",
            "reviewed_at": "TEXT",
            # a ToDo's completion condition, the evidence an automatic close stored, and
            # the external object it is about (core/todo_conditions)
            "done_when": "TEXT",
            "closed_by": "TEXT",
            "source_ref": "TEXT",
            **_TODO_ADMISSION_COLS,
        }
        for _col, _decl in _flow_cols.items():
            if _col not in todo_column_names:
                logger.info("Running migration: Adding %s column to todos table", _col)
                await conn.execute(f"ALTER TABLE todos ADD COLUMN {_col} {_decl}")
                await conn.commit()
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_todos_review_state ON todos(review_state)"
        )
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_todos_dispatched_session ON todos(dispatched_session_id)"
        )
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_todos_source_ref ON todos(source_ref)"
        )
        await conn.commit()

        # NOTE: task data migration moved to _run_data_cleanups().
        # skill_metrics, token_usage, hive tables, and FTS5 are now
        # managed by _run_versioned_migrations() (PRAGMA user_version gated).
        # They were moved there on 2026-04-28 to enable explicit schema versioning.

    async def _run_data_cleanups(self, conn: aiosqlite.Connection) -> None:
        """One-time data cleanups that run regardless of user_version.

        These are idempotent check-then-act operations that clean up legacy
        data structures. They must NOT be gated on user_version because
        the triggering condition (e.g., swarm_workspaces table exists) can
        arise independently of schema version.
        """
        # ── Legacy swarm_workspaces cleanup ──
        cursor = await conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='swarm_workspaces'"
        )
        legacy_table_exists = await cursor.fetchone()

        if legacy_table_exists:
            logger.info("Legacy cleanup: Detected swarm_workspaces table, starting clean-slate removal")

            legacy_paths: list[str] = []
            try:
                cursor = await conn.execute("SELECT file_path FROM swarm_workspaces")
                rows = await cursor.fetchall()
                legacy_paths = [row[0] for row in rows if row[0]]
                logger.info("Legacy cleanup: Found %d workspace path(s) to evaluate for removal", len(legacy_paths))
            except Exception as e:
                logger.warning("Legacy cleanup: Could not read legacy workspace paths: %s", e)

            try:
                await conn.execute("DROP TABLE IF EXISTS swarm_workspaces")
                await conn.commit()
                logger.info("Legacy cleanup: Dropped swarm_workspaces table")
            except Exception as e:
                logger.warning("Legacy cleanup: Failed to drop swarm_workspaces table: %s", e)

            from config import get_swarmws
            app_data_dir = str(get_app_data_dir())
            # never delete the live workspace, nor the default one when it is relocated
            keep_dirs = {Path(get_swarmws()).resolve(), (Path(app_data_dir) / "SwarmWS").resolve()}

            for raw_path in legacy_paths:
                expanded = raw_path
                if "{app_data_dir}" in expanded:
                    expanded = expanded.replace("{app_data_dir}", app_data_dir)
                expanded = str(Path(expanded).expanduser())

                if Path(expanded).resolve() in keep_dirs:
                    logger.info("Legacy cleanup: Skipping active SwarmWS directory: %s", expanded)
                    continue

                try:
                    resolved = Path(expanded).resolve()
                    if not str(resolved).startswith(str(Path(app_data_dir).resolve())):
                        logger.warning("Legacy cleanup: Skipping directory outside app data dir: %s", expanded)
                        continue
                except (OSError, ValueError):
                    logger.warning("Legacy cleanup: Could not resolve path, skipping: %s", expanded)
                    continue

                if Path(expanded).exists() and Path(expanded).is_dir():
                    try:
                        shutil.rmtree(expanded)
                        logger.info("Legacy cleanup: Removed legacy workspace directory: %s", expanded)
                    except Exception as e:
                        logger.warning("Legacy cleanup: Failed to remove directory %s: %s", expanded, e)

            try:
                cursor = await conn.execute(
                    "SELECT COUNT(*) FROM chat_threads WHERE workspace_id IS NOT NULL"
                )
                row = await cursor.fetchone()
                thread_count = row[0] if row else 0
                if thread_count > 0:
                    await conn.execute("UPDATE chat_threads SET workspace_id = NULL")
                    await conn.commit()
                    logger.info("Legacy cleanup: Cleared workspace_id on %d chat thread(s)", thread_count)
            except Exception as e:
                logger.warning("Legacy cleanup: Failed to clear chat_threads workspace_id: %s", e)

            logger.info("Legacy cleanup: Clean-slate removal complete")

        # ── Task data migration (idempotent) ──
        await self._migrate_existing_task_data(conn)

    async def _migrate_existing_task_data(self, conn: aiosqlite.Connection) -> None:
        """Migrate existing task data for workspace refactor.
        
        This migration:
        1. Maps legacy task statuses to new values: pending→draft, running→wip, failed→blocked
        2. Sets workspace_id to SwarmWS.id for existing tasks with NULL workspace_id
        
        Uses transactions for atomicity.
        Validates: Requirements 5.4, 13.7, 13.8
        """
        # Check if migration has already been run by looking for any tasks with new status values
        # If we find tasks with 'draft', 'wip', or 'blocked' status, migration was already done
        cursor = await conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE status IN ('draft', 'wip', 'blocked')"
        )
        row = await cursor.fetchone()
        new_status_count = row[0] if row else 0

        # Also check if there are any tasks with old status values that need migration
        cursor = await conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE status IN ('pending', 'running', 'failed')"
        )
        row = await cursor.fetchone()
        old_status_count = row[0] if row else 0

        # Only run status migration if there are old status values to migrate
        if old_status_count > 0:
            logger.info(f"Running migration: Mapping {old_status_count} tasks with legacy status values")
            
            try:
                # Map pending → draft
                cursor = await conn.execute(
                    "UPDATE tasks SET status = 'draft' WHERE status = 'pending'"
                )
                pending_count = cursor.rowcount
                
                # Map running → wip
                cursor = await conn.execute(
                    "UPDATE tasks SET status = 'wip' WHERE status = 'running'"
                )
                running_count = cursor.rowcount
                
                # Map failed → blocked (preserve failure context in blocked_reason if not already set)
                # First, copy error message to blocked_reason for failed tasks that don't have blocked_reason set
                await conn.execute(
                    """
                    UPDATE tasks 
                    SET blocked_reason = COALESCE(blocked_reason, error, 'Task failed (migrated from legacy status)')
                    WHERE status = 'failed' AND (blocked_reason IS NULL OR blocked_reason = '')
                    """
                )
                
                # Then update the status
                cursor = await conn.execute(
                    "UPDATE tasks SET status = 'blocked' WHERE status = 'failed'"
                )
                failed_count = cursor.rowcount
                
                await conn.commit()
                logger.info(
                    f"Migration complete: Status mapping done - "
                    f"pending→draft: {pending_count}, running→wip: {running_count}, failed→blocked: {failed_count}"
                )
            except Exception as e:
                logger.error(f"Migration failed during status mapping: {e}")
                raise
        else:
            logger.debug("Status migration skipped: No tasks with legacy status values found")

        # Migration: Set workspace_id to SwarmWS.id for existing tasks with NULL workspace_id
        # Always use 'swarmws' as the workspace ID (legacy swarm_workspaces table is dropped)
        swarm_ws_id = 'swarmws'
        
        if swarm_ws_id:
            
            # Check how many tasks need workspace_id assignment
            cursor = await conn.execute(
                "SELECT COUNT(*) FROM tasks WHERE workspace_id IS NULL"
            )
            row = await cursor.fetchone()
            null_workspace_count = row[0] if row else 0
            
            if null_workspace_count > 0:
                logger.info(f"Running migration: Assigning workspace_id to {null_workspace_count} tasks with NULL workspace_id")
                
                try:
                    cursor = await conn.execute(
                        "UPDATE tasks SET workspace_id = ? WHERE workspace_id IS NULL",
                        (swarm_ws_id,)
                    )
                    updated_count = cursor.rowcount
                    await conn.commit()
                    logger.info(f"Migration complete: Assigned workspace_id '{swarm_ws_id}' to {updated_count} tasks")
                except Exception as e:
                    logger.error(f"Migration failed during workspace_id assignment: {e}")
                    raise
            else:
                logger.debug("Workspace assignment migration skipped: No tasks with NULL workspace_id found")
        else:
            # SwarmWS doesn't exist yet - this is fine, it will be created during initialization
            # and new tasks will get the workspace_id assigned properly
            logger.debug("Workspace assignment migration skipped: SwarmWS not found (will be created during initialization)")

        # Migration: Add onboarding_complete column to app_settings table (added 2026-03-26)
        app_settings_cols = [row[1] for row in await conn.execute_fetchall("PRAGMA table_info(app_settings)")]
        if "onboarding_complete" not in app_settings_cols:
            logger.info("Running migration: Adding onboarding_complete column to app_settings table")
            await conn.execute("ALTER TABLE app_settings ADD COLUMN onboarding_complete INTEGER DEFAULT 0")
            # Existing users who already completed initialization should skip onboarding.
            # ALTER TABLE ADD COLUMN gives existing rows DEFAULT 0, but these users have
            # been using the app — don't make them re-run the wizard.
            await conn.execute(
                "UPDATE app_settings SET onboarding_complete = 1 WHERE initialization_complete = 1"
            )
            await conn.commit()
            logger.info("Migration complete: onboarding_complete column added to app_settings")

        # Migration: Add user_key column to channel_sessions (added 2026-03-26)
        # Required for L2 cross-channel session sharing (Swarm Brain model)
        cs_cols = [row[1] for row in await conn.execute_fetchall("PRAGMA table_info(channel_sessions)")]
        if "user_key" not in cs_cols:
            logger.info("Running migration: Adding user_key column to channel_sessions table")
            await conn.execute("ALTER TABLE channel_sessions ADD COLUMN user_key TEXT")
            await conn.execute("CREATE INDEX IF NOT EXISTS idx_channel_sessions_user_key ON channel_sessions(user_key)")
            await conn.commit()
            logger.info("Migration complete: user_key column added to channel_sessions")

        # Migration: Add script task columns to tasks table (added 2026-05-20)
        # Required for TaskRunner script execution (daemon-owned subprocesses)
        cursor = await conn.execute("PRAGMA table_info(tasks)")
        tasks_columns = await cursor.fetchall()
        tasks_column_names = [col[1] for col in tasks_columns]
        script_task_cols = {"type", "command", "cwd", "timeout", "pid", "exit_code", "log_path"}
        missing_cols = script_task_cols - set(tasks_column_names)
        if missing_cols:
            logger.info(f"Running migration: Adding script task columns to tasks table (missing: {missing_cols})")
            if "type" not in tasks_column_names:
                await conn.execute("ALTER TABLE tasks ADD COLUMN type TEXT DEFAULT 'agent'")
            if "command" not in tasks_column_names:
                await conn.execute("ALTER TABLE tasks ADD COLUMN command TEXT")
            if "cwd" not in tasks_column_names:
                await conn.execute("ALTER TABLE tasks ADD COLUMN cwd TEXT")
            if "timeout" not in tasks_column_names:
                await conn.execute("ALTER TABLE tasks ADD COLUMN timeout INTEGER DEFAULT 600")
            if "pid" not in tasks_column_names:
                await conn.execute("ALTER TABLE tasks ADD COLUMN pid INTEGER")
            if "exit_code" not in tasks_column_names:
                await conn.execute("ALTER TABLE tasks ADD COLUMN exit_code INTEGER")
            if "log_path" not in tasks_column_names:
                await conn.execute("ALTER TABLE tasks ADD COLUMN log_path TEXT")
            await conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_type ON tasks(type)")
            await conn.commit()
            logger.info("Migration complete: script task columns added to tasks table")

    @property
    def agents(self) -> SQLiteTable:
        """Get the agents table."""
        return self._agents

    @property
    def mcp_servers(self) -> SQLiteMCPServersTable:
        """Get the MCP servers table."""
        return self._mcp_servers

    @property
    def sessions(self) -> SQLiteTable:
        """Get the sessions table."""
        return self._sessions

    @property
    def messages(self) -> SQLiteMessagesTable:
        """Get the messages table."""
        return self._messages

    @property
    def app_settings(self) -> SQLiteTable:
        """Get the app settings table."""
        return self._app_settings

    @property
    def tasks(self) -> SQLiteTable:
        """Get the tasks table."""
        return self._tasks

    @property
    def channels(self) -> SQLiteTable:
        """Get the channels table."""
        return self._channels

    @property
    def channel_sessions(self) -> SQLiteChannelSessionsTable:
        """Get the channel sessions table."""
        return self._channel_sessions

    @property
    def channel_messages(self) -> SQLiteChannelMessagesTable:
        """Get the channel messages table."""
        return self._channel_messages

    @property
    def channel_user_identities(self) -> SQLiteChannelUserIdentitiesTable:
        """Get the channel user identities table (cross-channel session sharing)."""
        return self._channel_user_identities

    @property
    def workspace_config(self) -> SQLiteWorkspaceConfigTable:
        """Get the workspace_config table (singleton SwarmWS config)."""
        return self._workspace_config

    @property
    def todos(self) -> SQLiteToDosTable:
        """Get the todos table."""
        return self._todos

    @property
    def todo_attachments(self) -> "SQLiteTable":
        """Get the todo_attachments table (run_162b8817)."""
        return self._todo_attachments

    @property
    def chat_threads(self) -> SQLiteChatThreadsTable:
        """Get the chat threads table."""
        return self._chat_threads

    @property
    def thread_summaries(self) -> SQLiteThreadSummariesTable:
        """Get the thread summaries table."""
        return self._thread_summaries

    @property
    def chat_messages(self) -> SQLiteChatMessagesTable:
        """Get the chat messages table."""
        return self._chat_messages

    async def health_check(self) -> bool:
        """Check if the database is healthy.

        Borrows a POOLED read connection rather than a fresh aiosqlite.connect()
        (run_7e8a2030): the readiness sampler calls this every 10s, so a per-call
        connect would spawn one OS worker-thread each cycle — re-introducing, on
        the exact background probe this fix protects, the executor thread-churn the
        pool exists to eliminate. Pooled read borrow = zero new threads per sample.
        """
        try:
            async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
                await conn.execute("SELECT 1")
            return True
        except Exception:
            return False

    # ── Token Usage Tracking ─────────────────────────────────────────────
    async def insert_usage_rows(self, rows: list[dict]) -> int:
        """Insert usage ledger rows (core/usage_accounting); a row whose ``dedup_key``
        is already there is skipped. Returns how many were written."""
        if not rows:
            return 0
        sql, values = usage_ledger_insert_sql(), usage_ledger_values(rows)
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            before = conn.total_changes
            await conn.executemany(sql, values)
            await conn.commit()
            return conn.total_changes - before

    # ── Send requests (schema v14, core/send_requests.py) ─────────────
    SEND_REQUEST_COLS = ("client_id", "session_id", "status", "owner",
                         "user_message_id", "created_at", "updated_at")
    _SEND_REQUEST_FIELDS = frozenset(("status", "user_message_id"))

    async def reserve_send_request(self, row: dict) -> bool:
        """Insert the row unless its client_id exists; True when this call inserted it
        (atomic: of two concurrent reservations exactly one wins)."""
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            cursor = await conn.execute(
                f"INSERT OR IGNORE INTO send_requests ({', '.join(self.SEND_REQUEST_COLS)}) "
                f"VALUES ({', '.join('?' for _ in self.SEND_REQUEST_COLS)})",
                tuple(row.get(c) for c in self.SEND_REQUEST_COLS),
            )
            await conn.commit()
            return cursor.rowcount == 1

    async def retake_send_request(self, client_id: str, owner: str, now: str) -> bool:
        """Take over a reservation that never reached its user row: failed, or
        reserved by another (dead) process. True when this call took it."""
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            cursor = await conn.execute(
                "UPDATE send_requests SET status = 'reserved', owner = ?, updated_at = ? "
                "WHERE client_id = ? AND user_message_id IS NULL "
                "AND (status = 'failed' OR (status = 'reserved' AND owner != ?))",
                (owner, now, client_id, owner),
            )
            await conn.commit()
            return cursor.rowcount == 1

    async def get_send_request(self, client_id: str) -> Optional[dict]:
        async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
            cursor = await conn.execute(
                f"SELECT {', '.join(self.SEND_REQUEST_COLS)} FROM send_requests WHERE client_id = ?",
                (client_id,))
            row = await cursor.fetchone()
        return dict(zip(self.SEND_REQUEST_COLS, row)) if row else None

    async def update_send_request(self, client_id: str, now: str, **fields: Any) -> bool:
        """Set fields of one send request (only the ledger's own columns)."""
        bad = set(fields) - self._SEND_REQUEST_FIELDS
        if bad or not fields:
            raise ValueError(f"send_requests: cannot set {sorted(bad) or 'nothing'}")
        cols = sorted(fields)
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            cursor = await conn.execute(
                f"UPDATE send_requests SET {', '.join(f'{c} = ?' for c in cols)}, updated_at = ? "
                "WHERE client_id = ?",
                (*(fields[c] for c in cols), now, client_id),
            )
            await conn.commit()
            return cursor.rowcount == 1

    # ── Model waits (schema v39, core/model_wait.py) ──────────────────
    MODEL_WAIT_COLS = ("session_id", "wait_id", "kind", "outcome_at", "attempts",
                       "not_before", "enable_skills", "enable_mcp", "created_at")

    async def put_model_wait(self, row: dict) -> None:
        """The session's wait: one per session, a newer one replaces it."""
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            await conn.execute(
                f"INSERT OR REPLACE INTO model_waits ({', '.join(self.MODEL_WAIT_COLS)}) "
                f"VALUES ({', '.join('?' for _ in self.MODEL_WAIT_COLS)})",
                tuple(row[c] for c in self.MODEL_WAIT_COLS))
            await conn.commit()

    async def list_model_waits(self) -> list[dict]:
        async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
            cursor = await conn.execute(
                f"SELECT {', '.join(self.MODEL_WAIT_COLS)} FROM model_waits ORDER BY created_at")
            rows = await cursor.fetchall()
        return [dict(zip(self.MODEL_WAIT_COLS, r)) for r in rows]

    async def delete_model_wait(self, session_id: str, wait_id: Optional[str] = None) -> bool:
        """Delete the session's wait (only *wait_id* when given). True when this call
        deleted it: of a continuation, a message and a Stop, exactly one gets it."""
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            cursor = await conn.execute(
                "DELETE FROM model_waits WHERE session_id = ? AND (? IS NULL OR wait_id = ?)",
                (session_id, wait_id, wait_id))
            await conn.commit()
            return cursor.rowcount == 1

    # ── Transcript revisions (schema v15) ─────────────────────────────
    async def transcript_rev(self, session_id: str) -> int:
        """The session's current transcript rev (0: never written since v15)."""
        async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
            cursor = await conn.execute(
                "SELECT rev FROM session_revs WHERE session_id = ?", (session_id,))
            row = await cursor.fetchone()
        return int(row[0]) if row else 0

    async def transcript_since(self, session_id: str, rev: int) -> dict:
        """What changed after ``rev``: ``{rev, reset, messages: [(rev, row)],
        compactions: [(rev, record)]}``. ``reset``: a row was deleted after
        ``rev`` — an incremental read cannot show a removal, read the whole history.
        Pending (unsent) rows are left out, as the history leaves them out."""
        async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
            cursor = await conn.execute(
                "SELECT rev, deleted_rev FROM session_revs WHERE session_id = ?", (session_id,))
            head = await cursor.fetchone()
            current, deleted = (int(head[0]), int(head[1])) if head else (0, 0)
            conn.row_factory = aiosqlite.Row
            cursor = await conn.execute(
                "SELECT r.rev AS _rev, m.* FROM transcript_revs r JOIN messages m ON m.id = r.row_id "
                "WHERE r.session_id = ? AND r.kind = 'message' AND r.rev > ? "
                f"AND {SQLiteMessagesTable._PENDING_EXCLUDE_SQL.replace('sent', 'm.sent')} "
                "ORDER BY m.created_at ASC", (session_id, rev))
            msgs = [dict(r) for r in await cursor.fetchall()]
            cursor = await conn.execute(
                f"SELECT r.rev AS _rev, {', '.join('c.' + c for c in self._COMPACTION_COLS)} "
                "FROM transcript_revs r JOIN compactions c ON c.id = r.row_id "
                "WHERE r.session_id = ? AND r.kind = 'compaction' AND r.rev > ? "
                "ORDER BY c.created_at ASC", (session_id, rev))
            comps = [dict(r) for r in await cursor.fetchall()]
        return {"rev": current, "reset": deleted > rev,
                "messages": [(m.pop("_rev"), self._messages._row_to_dict(m)) for m in msgs],
                "compactions": [(c.pop("_rev"), c) for c in comps]}

    async def row_revs(self, row_ids: list[str]) -> dict[str, int]:
        """The rev of each row (messages / compactions) that has one."""
        if not row_ids:
            return {}
        async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
            cursor = await conn.execute(
                f"SELECT row_id, rev FROM transcript_revs WHERE row_id IN ({', '.join('?' for _ in row_ids)})",
                tuple(row_ids))
            return {r[0]: int(r[1]) for r in await cursor.fetchall()}

    # ── Post-session hooks: how far they covered a session ────────────
    # ``sessions.metadata.hooks_rev``: the rev of the session's last message when a hook
    # chain that ran to its end began (``record_hooks``), so everything up to it was
    # there for the hooks to read. A row's rev moves when it is written again, so a
    # message the turn was still writing then does not count as covered.
    # ``HOOKS_OWED``: the hooks were asked for and no chain has finished yet. In the
    # metadata, changed in place by json_set: a writer that puts back an older copy of
    # the metadata can only make the hooks run once more.
    HOOKS_OWED = -1
    _HOOKS_REV_SQL = "CASE WHEN json_valid(s.metadata) THEN json_extract(s.metadata, '$.hooks_rev') END"
    _LAST_MESSAGE_REV_SQL = (
        "COALESCE((SELECT r.rev FROM transcript_revs r JOIN messages m ON m.id = r.row_id "
        "WHERE r.session_id = s.id AND r.kind = 'message' "
        f"AND {SQLiteMessagesTable._PENDING_EXCLUDE_SQL.replace('sent', 'm.sent')} "
        "ORDER BY r.rev DESC LIMIT 1), 0)")

    async def session_first_messages(self, session_ids: "Sequence[str] | None" = None) -> list[tuple]:
        """``(id, stored title, metadata.unattended, first words)`` of these sessions (None:
        all). First words: the text of the first message sent in it that is not marked as
        SwarmAI's own (``metadata.origin``: a wake, a restart, the Host), None without one."""
        only, args = "", ()
        if session_ids is not None:
            if not session_ids:
                return []
            only, args = f" WHERE s.id IN ({','.join('?' * len(session_ids))})", tuple(session_ids)
        async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
            rows = await (await conn.execute(
                "SELECT s.id, s.title, CASE WHEN json_valid(s.metadata) THEN "
                "json_extract(s.metadata, '$.unattended') END, "
                "(SELECT substr(CASE WHEN json_valid(m.content) THEN (SELECT json_extract(j.value, '$.text') "
                "FROM json_each(m.content) j WHERE j.type = 'object' AND json_extract(j.value, '$.type') = 'text' "
                "LIMIT 1) ELSE m.content END, 1, 400) FROM messages m "
                "WHERE m.session_id = s.id AND m.role = 'user' AND m.sent = 1 "
                "AND (m.metadata IS NULL OR NOT json_valid(m.metadata) "
                "OR json_extract(m.metadata, '$.origin') IS NULL) "
                f"ORDER BY m.created_at, m.rowid LIMIT 1) FROM sessions s{only}", args)).fetchall()
        return [tuple(r) for r in rows]

    async def session_short_title(self, session_id: str) -> "str | None":
        """The short title kept for the session's tab (core/session_titles), or None."""
        async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
            row = await (await conn.execute(
                "SELECT CASE WHEN json_valid(metadata) THEN json_extract(metadata, '$.short_title') END "
                "FROM sessions WHERE id = ?", (session_id,))).fetchone()
        return row[0] if row and isinstance(row[0], str) and row[0] else None

    async def session_short_titles(self, session_ids: "Sequence[str] | None" = None) -> dict[str, str]:
        """``{session id: short title}`` of these sessions that have one (None: all)."""
        if session_ids is not None and not session_ids:
            return {}
        only = "" if session_ids is None else f" AND id IN ({','.join('?' * len(session_ids))})"
        async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
            rows = await (await conn.execute(
                "SELECT id, json_extract(metadata, '$.short_title') FROM sessions "
                f"WHERE json_valid(metadata) AND json_extract(metadata, '$.short_title') IS NOT NULL{only}",
                tuple(session_ids or ()))).fetchall()
        return {r[0]: r[1] for r in rows if isinstance(r[1], str) and r[1]}

    async def sessions_named(self, words: "Sequence[str]", limit: int, workspace_id: "str | None" = None) -> list[dict]:
        """The sessions whose short title holds every one of *words*, the latest used first."""
        name = "CASE WHEN json_valid(metadata) THEN json_extract(metadata, '$.short_title') END"
        where = " AND ".join([f"instr(lower({name}), lower(?)) > 0"] * len(words)) or "0"
        scope, args = ("", list(words)) if workspace_id is None else (" AND workspace_id = ?", [*words, workspace_id])
        async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
            rows = await (await conn.execute(
                "SELECT id, agent_id, title, created_at, last_accessed FROM sessions "
                f"WHERE {where}{scope} ORDER BY last_accessed DESC LIMIT ?", (*args, limit))).fetchall()
        return [dict(zip(("id", "agent_id", "title", "created_at", "last_accessed"), r)) for r in rows]

    async def set_session_short_title(self, session_id: str, title: str) -> None:
        """Keep it, in place, like ``hooks_rev`` below: nothing else of the metadata moves.
        A title already kept stays: a tab and a list may name one chat at the same time."""
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            await conn.execute(
                "UPDATE sessions SET metadata = json_set(COALESCE(NULLIF(metadata, ''), '{}'), "
                "'$.short_title', ?) WHERE id = ? "
                "AND json_valid(COALESCE(NULLIF(metadata, ''), '{}')) "
                "AND COALESCE(json_extract(NULLIF(metadata, ''), '$.short_title'), '') = ''", (title, session_id))
            await conn.commit()

    async def last_message_rev(self, session_id: str) -> "int | None":
        """The highest rev of the session's sent messages (0: none written since v15);
        None when there is no such session."""
        async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
            row = await (await conn.execute(
                f"SELECT {self._LAST_MESSAGE_REV_SQL} FROM sessions s WHERE s.id = ?",
                (session_id,))).fetchone()
        return None if row is None else int(row[0])

    async def record_hooks(self, session_id: str, rev: int) -> None:
        """The session's hook chain ended, having covered its messages up to *rev*."""
        await self._set_hooks_rev([(rev, session_id)])

    async def owe_hooks(self, session_ids: "list[str]") -> None:
        """The hooks of these sessions were asked for: kept until a chain finishes, for a
        session no chain ever finished (one with a record keeps it)."""
        await self._set_hooks_rev([(self.HOOKS_OWED, sid) for sid in session_ids],
                                  f" AND ({self._HOOKS_REV_SQL}) IS NULL")

    async def _set_hooks_rev(self, rows: "list[tuple[int, str]]", only: str = "") -> None:
        if not rows:
            return
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            await conn.executemany(
                "UPDATE sessions AS s SET metadata = json_set(COALESCE(NULLIF(s.metadata, ''), '{}'), "
                "'$.hooks_rev', ?) WHERE s.id = ? "
                f"AND json_valid(COALESCE(NULLIF(s.metadata, ''), '{{}}')){only}", rows)
            await conn.commit()

    async def hooks_covered(self) -> "dict[str, bool]":
        """``{session id: whether the recorded chain covered its last message}`` for every
        session with a record (one whose hooks were only asked for: False)."""
        async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
            rows = await (await conn.execute(
                f"SELECT s.id, {self._HOOKS_REV_SQL} AS done, {self._LAST_MESSAGE_REV_SQL} "
                f"FROM sessions s WHERE done IS NOT NULL")).fetchall()
        return {r[0]: isinstance(r[1], int) and r[1] >= r[2] for r in rows}

    # ── Inbox (schema v20, core/inbox/store.py) ───────────────────────
    # Thin typed access; the domain rules (what a state change means, which source a row
    # opens) live in core/inbox/store.py. Every UPDATE names its columns from a fixed set.
    INBOX_SOURCE_COLS = ("id", "kind", "backend", "category", "config", "enabled", "interval_s",
                         "cursor", "me", "can_send", "health", "fix", "last_pull_at",
                         "last_attempt_at", "last_error", "failing_s", "created_at", "updated_at")
    INBOX_ITEM_COLS = ("id", "source_id", "external_id", "source_kind", "thread_key", "thread_ref",
                       "origin", "author", "author_id", "received_at", "title", "excerpt", "url",
                       "meta", "lane", "rule_lane", "floor", "priority", "reason", "state",
                       "snooze_until", "triaged_at", "answered_at", "created_at", "updated_at")
    INBOX_DRAFT_COLS = ("id", "item_id", "text", "lang", "note", "model", "created_at", "evidence",
                        "target", "target_sha", "shown_at", "shown_sha")
    INBOX_SEND_COLS = ("id", "item_id", "source_id", "draft_id", "origin", "target", "target_sha",
                       "text", "status", "external_msg_id", "url", "error", "created_at",
                       "sent_at", "updated_at")
    INBOX_AUTO_COLS = ("id", "item_id", "source_id", "mode", "state", "line", "reason", "facts", "text",
                       "sources", "due_at", "send_id", "mark", "told_at", "taken_back_at", "created_at",
                       "updated_at")
    _INBOX_AUTO_SET = frozenset(("state", "line", "reason", "facts", "text", "due_at", "send_id", "mark",
                                 "told_at", "taken_back_at"))
    INBOX_FEEDBACK_COLS = ("id", "item_id", "source_id", "action", "from_lane", "to_lane",
                           "created_at")
    INBOX_OWNER_FEEDBACK_COLS = ("id", "item_id", "source_id", "thread_key", "action", "facts",
                                 "created_at")
    _INBOX_SOURCE_SET = frozenset(("kind", "backend", "category", "config", "enabled",
                                   "interval_s", "cursor", "me", "can_send", "health", "fix",
                                   "last_pull_at", "last_attempt_at", "last_error", "failing_s"))
    _INBOX_ITEM_SET = frozenset(("lane", "priority", "reason", "state", "snooze_until",
                                 "triaged_at", "meta", "title", "excerpt"))
    #: origin: only a resend of a failed automatic send changes it, to ``click``
    _INBOX_SEND_SET = frozenset(("status", "external_msg_id", "url", "error", "sent_at", "origin"))

    @staticmethod
    def _inbox_values(cols: tuple, row: dict) -> tuple:
        return tuple(row.get(c) for c in cols)

    async def _inbox_fetch(self, sql: str, params: tuple = (), cols: tuple = ()) -> list[dict]:
        async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
            cursor = await conn.execute(sql, params)
            rows = await cursor.fetchall()
        return [dict(zip(cols, r)) for r in rows]

    async def _inbox_update(self, table: str, allowed: frozenset, key: str, now: str,
                            fields: dict, where_extra: str = "", extra_params: tuple = ()) -> bool:
        bad = set(fields) - allowed
        if bad or not fields:
            raise ValueError(f"{table}: cannot set {sorted(bad) or 'nothing'}")
        cols = sorted(fields)
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            cursor = await conn.execute(
                f"UPDATE {table} SET {', '.join(f'{c} = ?' for c in cols)}, updated_at = ? "
                f"WHERE id = ?{where_extra}",
                (*(fields[c] for c in cols), now, key, *extra_params))
            await conn.commit()
            return cursor.rowcount == 1

    # sources
    async def inbox_put_source(self, row: dict) -> None:
        """Insert a source, or update its configuration (kind, backend, category, config,
        enabled, interval_s); its cursor, identity and health are kept."""
        cols = self.INBOX_SOURCE_COLS
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            await conn.execute(
                f"INSERT INTO inbox_sources ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)}) "
                "ON CONFLICT(id) DO UPDATE SET kind = excluded.kind, backend = excluded.backend, "
                "category = excluded.category, config = excluded.config, "
                "enabled = excluded.enabled, interval_s = excluded.interval_s, "
                "updated_at = excluded.updated_at",
                self._inbox_values(cols, row))
            await conn.commit()

    async def inbox_get_source(self, source_id: str) -> Optional[dict]:
        rows = await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_SOURCE_COLS)} FROM inbox_sources WHERE id = ?",
            (source_id,), self.INBOX_SOURCE_COLS)
        return rows[0] if rows else None

    async def inbox_list_sources(self) -> list[dict]:
        return await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_SOURCE_COLS)} FROM inbox_sources ORDER BY category, id",
            (), self.INBOX_SOURCE_COLS)

    async def inbox_update_source(self, source_id: str, now: str, **fields: Any) -> bool:
        return await self._inbox_update("inbox_sources", self._INBOX_SOURCE_SET, source_id, now, fields)

    async def inbox_delete_source(self, source_id: str) -> Optional[dict]:
        """Remove a source with its items, drafts, sends and feedback, in one write.

        Returns the counts removed (``items``, ``drafts``, ``sends``), ``None`` when there is
        no such source, and ``{"in_flight": True}`` without removing anything while one of
        its sends is reserved (being sent now)."""
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            if await (await conn.execute("SELECT 1 FROM inbox_sources WHERE id = ?",
                                         (source_id,))).fetchone() is None:
                return None
            if await (await conn.execute(
                    "SELECT 1 FROM inbox_sends WHERE source_id = ? AND status = 'reserved' LIMIT 1",
                    (source_id,))).fetchone() is not None:
                return {"in_flight": True}
            items = "SELECT id FROM inbox_items WHERE source_id = ?"
            drafts = (await conn.execute(f"DELETE FROM inbox_drafts WHERE item_id IN ({items})",
                                         (source_id,))).rowcount
            sends = (await conn.execute(
                f"DELETE FROM inbox_sends WHERE source_id = ? OR item_id IN ({items})",
                (source_id, source_id))).rowcount
            await conn.execute(f"DELETE FROM inbox_feedback WHERE source_id = ? OR item_id IN ({items})",
                               (source_id, source_id))
            await conn.execute(
                f"DELETE FROM inbox_owner_feedback WHERE source_id = ? OR item_id IN ({items})",
                (source_id, source_id))
            await conn.execute(f"DELETE FROM inbox_send_buttons WHERE item_id IN ({items})",
                               (source_id,))
            await conn.execute(f"DELETE FROM inbox_auto_replies WHERE source_id = ? OR item_id IN ({items})",
                               (source_id, source_id))
            removed_items = (await conn.execute("DELETE FROM inbox_items WHERE source_id = ?",
                                                (source_id,))).rowcount
            await conn.execute("DELETE FROM inbox_sources WHERE id = ?", (source_id,))
            await conn.commit()
        return {"items": removed_items, "drafts": drafts, "sends": sends}

    # items
    async def inbox_insert_items(self, rows: list[dict]) -> dict[str, tuple[str, bool]]:
        """Insert items unless their (source_id, external_id) exists, in one transaction.
        Returns ``{external_id: (item id, inserted)}``: an existing row keeps its id and
        everything else, its state included, except that a higher heat in the new row's
        meta (``{"value", "unit"}``) replaces the stored one. Heats of two units do not
        compare: the stored one stays."""
        cols = self.INBOX_ITEM_COLS
        out: dict[str, tuple[str, bool]] = {}
        if not rows:
            return out
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            for row in rows:
                cursor = await conn.execute(
                    f"INSERT OR IGNORE INTO inbox_items ({', '.join(cols)}) "
                    f"VALUES ({', '.join('?' for _ in cols)})", self._inbox_values(cols, row))
                if cursor.rowcount == 1:
                    out[row["external_id"]] = (row["id"], True)
                    continue
                found = await (await conn.execute(
                    "SELECT id FROM inbox_items WHERE source_id = ? AND external_id = ?",
                    (row["source_id"], row["external_id"]))).fetchone()
                out[row["external_id"]] = (found[0], False)
                heat = json.loads(row.get("meta") or "{}").get("heat")
                if heat:
                    stored = f"json_extract({self._INBOX_META}, '$.heat.%s')"
                    await conn.execute(
                        f"UPDATE inbox_items SET meta = json_set({self._INBOX_META}, '$.heat', json(?)) "
                        f"WHERE id = ? AND ({stored % 'value'} IS NULL "
                        f"OR ({stored % 'unit'} = ? AND {stored % 'value'} < ?))",
                        (json.dumps(heat), found[0], heat["unit"], heat["value"]))
            await conn.commit()
        return out

    async def inbox_get_item(self, item_id: str) -> Optional[dict]:
        rows = await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_ITEM_COLS)} FROM inbox_items WHERE id = ?",
            (item_id,), self.INBOX_ITEM_COLS)
        return rows[0] if rows else None

    async def inbox_get_item_by_external(self, source_id: str, external_id: str) -> Optional[dict]:
        rows = await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_ITEM_COLS)} FROM inbox_items "
            "WHERE source_id = ? AND external_id = ?",
            (source_id, external_id), self.INBOX_ITEM_COLS)
        return rows[0] if rows else None

    @staticmethod
    def _inbox_owned(owner: Optional[str], column: str = "source_kind") -> tuple[str, list]:
        """`` AND <the rows of owner>`` and its parameters (core.inbox.owners), or nothing."""
        if owner is None:
            return "", []
        from core.inbox.owners import where
        condition, params = where(owner, column)
        return f" AND {condition}", params

    async def inbox_list_items(self, lane: str, state: str = "open", limit: int = 200,
                               owner: Optional[str] = None, query: str = "") -> list[dict]:
        """One row per thread of a lane and state: the thread's newest item (one that asks for
        an action before one that does not, so a later "thank you" never hides it), with
        ``thread_count`` = that thread's items in the lane and state. Newest first.
        PROPOSED items are one row each (a producer may propose twice in one thread, and
        each draft is its own decision). ``owner``: only that Bot's (core.inbox.owners).
        ``query``: only items whose title, sentence or text holds it (any case)."""
        owned, params = self._inbox_owned(owner)
        if query:
            owned += " AND instr(lower(title || ' ' || COALESCE(reason, '') || ' ' || excerpt), lower(?)) > 0"
            params = [*params, query]
        cols = ", ".join(self.INBOX_ITEM_COLS)
        group = "id" if lane == "proposed" else "source_id, thread_key"
        return await self._inbox_fetch(
            f"SELECT {cols}, thread_count FROM (SELECT {cols}, "
            f"ROW_NUMBER() OVER (PARTITION BY {group} ORDER BY "
            "CASE WHEN json_valid(meta) THEN COALESCE(json_extract(meta, '$.needs_action'), 0) ELSE 0 END DESC, received_at DESC, id DESC) AS rn, "
            f"COUNT(*) OVER (PARTITION BY {group}) AS thread_count "
            f"FROM inbox_items WHERE lane = ? AND state = ?{owned}) WHERE rn = 1 "
            "ORDER BY received_at DESC, id DESC LIMIT ?",
            (lane, state, *params, limit), (*self.INBOX_ITEM_COLS, "thread_count"))

    async def inbox_thread_keys(self) -> list[dict]:
        """Every item's id, thread_key and thread_ref (``store.rekey_threads``)."""
        return await self._inbox_fetch("SELECT id, thread_key, thread_ref FROM inbox_items",
                                       (), ("id", "thread_key", "thread_ref"))

    async def inbox_set_thread_key(self, item_id: str, thread_key: str, thread_ref: Optional[str] = None) -> None:
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            await conn.execute("UPDATE inbox_items SET thread_key = ?, thread_ref = COALESCE(?, thread_ref) "
                               "WHERE id = ?", (thread_key, thread_ref, item_id))
            await conn.commit()

    async def inbox_thread_items(self, source_id: str, thread_key: str, lane: str,
                                 state: str = "open") -> list[dict]:
        """The items of one thread in a lane and state, newest first (an action on a row
        of a list applies to all of them)."""
        return await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_ITEM_COLS)} FROM inbox_items WHERE source_id = ? "
            "AND thread_key = ? AND lane = ? AND state = ? ORDER BY received_at DESC, id DESC",
            (source_id, thread_key, lane, state), self.INBOX_ITEM_COLS)

    async def inbox_forget_dismissal(self, item_id: str) -> None:
        """The person took a dismissal back: what was learned from it goes too."""
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            await conn.execute("DELETE FROM inbox_feedback WHERE item_id = ? AND action = 'dismiss'", (item_id,))
            await conn.commit()

    async def inbox_less_like(self, since: str, limit: int = 20) -> list[dict]:
        """The feed items the person asked for less of since *since*, newest first."""
        return await self._inbox_fetch(
            "SELECT i.id, i.title, i.excerpt, i.source_kind FROM inbox_feedback f JOIN inbox_items i "
            "ON i.id = f.item_id WHERE f.action = 'dismiss' AND f.from_lane = 'trend' AND f.created_at >= ? "
            "ORDER BY f.created_at DESC, f.id ASC LIMIT ?", (since, limit),
            ("id", "title", "excerpt", "source_kind"))

    async def inbox_sender_items(self, source_id: str, author_id: str, lane: str,
                                 state: str = "open") -> list[dict]:
        """The items of one sender in a lane and state (a muted sender's open REPLY items)."""
        return await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_ITEM_COLS)} FROM inbox_items WHERE source_id = ? "
            "AND lower(author_id) = lower(?) AND lane = ? AND state = ? ORDER BY received_at DESC, id DESC",
            (source_id, author_id, lane, state), self.INBOX_ITEM_COLS)

    async def inbox_replied_authors(self, source_id: str, author_ids: list[str], since: str) -> set[str]:
        """Of ``author_ids`` (compared lowercased), the authors the person replied to on this
        source since ``since``: an item of theirs closed as replied then (``updated_at``, the
        write that closed it), or a send that went out to one of their items then. One read,
        made before a triage batch (``runner._triage``)."""
        wanted = sorted({a.strip().lower() for a in author_ids if a and a.strip()})
        if not wanted:
            return set()
        marks = ", ".join("?" for _ in wanted)
        rows = await self._inbox_fetch(
            f"SELECT DISTINCT lower(author_id) FROM inbox_items WHERE source_id = ? "
            f"AND lower(author_id) IN ({marks}) AND ((state = 'replied' AND updated_at >= ?) "
            "OR id IN (SELECT item_id FROM inbox_sends WHERE source_id = ? AND status = 'sent' "
            "AND COALESCE(sent_at, created_at) >= ?))",
            (source_id, *wanted, since, source_id, since), ("author",))
        return {r["author"] for r in rows}

    async def inbox_latency_samples(self, since: str) -> list[dict]:
        """Per pulled item created since ``since``: its source, the seconds from arrival
        (``received_at``) to being stored (``created_at``), and to its first draft (None when
        it has none). A message that arrived before its source was connected (the first
        pull's look back) is not a sample: it measures the connection, not the pull.
        ``store.latency_by_source`` turns them into percentiles."""
        return await self._inbox_fetch(
            "SELECT i.source_id, (julianday(i.created_at) - julianday(i.received_at)) * 86400.0, "
            "(julianday((SELECT MIN(d.created_at) FROM inbox_drafts d WHERE d.item_id = i.id)) "
            "- julianday(i.received_at)) * 86400.0 "
            "FROM inbox_items i JOIN inbox_sources s ON s.id = i.source_id "
            "WHERE i.origin = 'pull' AND i.created_at >= ? AND i.received_at >= s.created_at",
            (since,), ("source_id", "stored_s", "draft_s"))

    async def inbox_items_since(self, lane: str, since: str, limit: int = 200,
                                owner: Optional[str] = None, kinds: Sequence[str] = ()) -> list[dict]:
        """The newest *limit* items of a lane received since *since*, whatever their state.
        ``owner``: only that Bot's; ``kinds``: only those of these source kinds."""
        owned, params = self._inbox_owned(owner)
        if kinds:
            owned += f" AND source_kind IN ({', '.join('?' for _ in kinds)})"
            params = [*params, *kinds]
        return await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_ITEM_COLS)} FROM inbox_items WHERE lane = ? "
            f"AND received_at >= ?{owned} ORDER BY received_at DESC, id ASC LIMIT ?",
            (lane, since, *params, limit), self.INBOX_ITEM_COLS)

    async def inbox_untriaged_items(self, source_id: str, limit: int = 200) -> list[dict]:
        """Pulled items of a source that no triage answer has covered yet (a rejected or
        failed batch): offered to triage again at the next pull."""
        return await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_ITEM_COLS)} FROM inbox_items WHERE source_id = ? "
            "AND origin = 'pull' AND triaged_at IS NULL AND state = 'open' "
            "ORDER BY received_at ASC, id ASC LIMIT ?",
            (source_id, limit), self.INBOX_ITEM_COLS)

    async def inbox_update_item(self, item_id: str, now: str, *, expect_state: Optional[str] = None,
                                **fields: Any) -> bool:
        """Set fields of one item; with ``expect_state`` only while it is in that state."""
        if expect_state is None:
            return await self._inbox_update("inbox_items", self._INBOX_ITEM_SET, item_id, now, fields)
        return await self._inbox_update("inbox_items", self._INBOX_ITEM_SET, item_id, now, fields,
                                        " AND state = ?", (expect_state,))

    #: an item's meta as a JSON object to set keys on (a row whose meta is not JSON starts again)
    _INBOX_META = "CASE WHEN json_valid(meta) THEN meta ELSE '{}' END"
    #: what waits on the person and an answer of theirs closes: a reply owed, a proposed reply,
    #: something to do by a date
    _INBOX_WAITS = (f"(lane IN ('reply', 'proposed') OR (lane = 'aware' AND "
                    f"COALESCE(json_extract({_INBOX_META}, '$.due'), '') != ''))")
    #: what a group said without naming the person (core/inbox/groups.py)
    _INBOX_GROUP_TALK = (f"(lane = 'skip' AND origin = 'pull' AND COALESCE(json_extract({_INBOX_META}, '$.is_group'), 0) = 1 "
                         f"AND COALESCE(json_extract({_INBOX_META}, '$.mentions_me'), 0) = 0)")

    async def inbox_close_thread(self, source_id: str, thread_key: str, until: str, now: str, *,
                                 said_at: Optional[str] = None, answered: str = "{}") -> int:
        """The person answered a thread as it stood at ``until``: every open or snoozed item of
        it that waits on them (``_INBOX_WAITS``) received at or before then is replied, triaged
        or not (by rule a direct ask, now answered; a later answer lowering it to AWARE leaves
        it replied). An item of another lane no triage answer has covered yet is only marked
        ``answered_at``: it becomes replied if its answer later makes it wait
        (``inbox_close_if_answered``), and stays open where it is otherwise. An item the person
        took back (meta ``still_open_at``) is closed only by what they did after that:
        ``said_at``, now when not given. ``answered``: how, a JSON object kept as the meta
        ``answered`` of both (core/inbox/follow_up.py)."""
        meta = self._INBOX_META
        where = ("WHERE source_id = ? AND thread_key = ? AND received_at <= ? AND state IN ('open', 'snoozed') "
                 f"AND COALESCE(json_extract({meta}, '$.still_open_at'), '') < ? ")
        which = (source_id, thread_key, until, said_at or now)
        keep = f"meta = json_set({meta}, '$.answered', json(?))" if answered != "{}" else "meta = meta"
        said = (answered,) if answered != "{}" else ()
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            cursor = await conn.execute(
                f"UPDATE inbox_items SET state = 'replied', snooze_until = NULL, updated_at = ?, {keep} "
                + where + f"AND {self._INBOX_WAITS}", (now, *said, *which))
            closed = cursor.rowcount
            await conn.execute(
                f"UPDATE inbox_items SET answered_at = ?, updated_at = ?, {keep} " + where
                + "AND triaged_at IS NULL AND (answered_at IS NULL OR answered_at < ?)",
                (until, now, *said, *which, until))
            await conn.commit()
            return closed

    async def inbox_raise_mention(self, item_id: str, now: str, row: dict) -> bool:
        """A stored group message turns out to name the person (the search that says so came
        later): it becomes the item *row* describes, for triage. False when it is no such one."""
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            cursor = await conn.execute(
                "UPDATE inbox_items SET thread_key = ?, thread_ref = ?, meta = ?, lane = ?, rule_lane = ?, floor = ?, "
                f"state = 'open', triaged_at = NULL, updated_at = ? WHERE id = ? AND {self._INBOX_GROUP_TALK}",
                (*(row[c] for c in ("thread_key", "thread_ref", "meta", "lane", "rule_lane", "floor")), now, item_id))
            await conn.commit()
            return cursor.rowcount == 1

    async def inbox_follow_items(self, source_id: str, limit: int = 200) -> list[dict]:
        """The open items of a source that wait on the person, as its lists show them: one a
        thread and lane (the newest, with ``oldest``: when the first of the row came), each
        proposed reply its own. Newest first."""
        cols = ", ".join(self.INBOX_ITEM_COLS)
        row = "PARTITION BY lane, CASE WHEN lane = 'proposed' THEN id ELSE thread_key END"
        return await self._inbox_fetch(
            f"SELECT {cols}, oldest FROM (SELECT {cols}, MIN(received_at) OVER ({row}) AS oldest, "
            f"ROW_NUMBER() OVER ({row} ORDER BY received_at DESC, id DESC) AS rn "
            f"FROM inbox_items WHERE source_id = ? AND state = 'open' AND {self._INBOX_WAITS}) WHERE rn = 1 "
            "ORDER BY received_at DESC, id DESC LIMIT ?", (source_id, limit), (*self.INBOX_ITEM_COLS, "oldest"))

    async def inbox_group_item(self, source_id: str, thread_key: str) -> Optional[dict]:
        """The newest message to the person at the top level of a group, by the group's own
        thread key: each is an item of its own there (``store.item_ref``: ``at`` in its ref)."""
        try:
            data = json.loads(thread_key.partition(":")[2])
        except ValueError:
            return None
        if not data.get("channel") or data.get("thread_ts"):
            return None
        rows = await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_ITEM_COLS)} FROM inbox_items WHERE source_id = ? AND lane != 'skip' "
            "AND json_extract(thread_ref, '$.data.at') IS NOT NULL AND json_extract(thread_ref, '$.data.channel') = ? "
            "ORDER BY received_at DESC, id DESC LIMIT 1", (source_id, data["channel"]), self.INBOX_ITEM_COLS)
        return rows[0] if rows else None

    async def inbox_unsorted_items(self, source_id: str, limit: int = 500) -> list[dict]:
        """Open or snoozed items of a source an older version stored: their meta does not say
        whether they were said in a group."""
        return await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_ITEM_COLS)} FROM inbox_items WHERE source_id = ? AND origin = 'pull' "
            "AND state IN ('open', 'snoozed') AND lane IN ('reply', 'aware') "
            f"AND json_extract({self._INBOX_META}, '$.is_group') IS NULL ORDER BY received_at DESC, id LIMIT ?",
            (source_id, limit), self.INBOX_ITEM_COLS)

    async def inbox_patch_meta(self, item_id: str, now: str, values: dict, *,
                               expect_state: str = "open", **fields: Any) -> bool:
        """Set keys of one item's meta (a dotted key is a path; None removes it), and *fields*
        with them, in one statement while the item is in ``expect_state``: what another writer
        set meanwhile is kept."""
        bad = set(fields) - self._INBOX_ITEM_SET
        if bad or "meta" in fields or not values:
            raise ValueError(f"inbox_items: cannot set {sorted(bad) or 'nothing'}")
        expr, params = self._INBOX_META, []
        for key, value in values.items():
            if value is None:
                expr = f"json_remove({expr}, ?)"
                params.append(f"$.{key}")
            else:
                expr = f"json_set({expr}, ?, json(?))"
                params += [f"$.{key}", json.dumps(value, ensure_ascii=False)]
        cols = sorted(fields)
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            cursor = await conn.execute(
                f"UPDATE inbox_items SET {''.join(f'{c} = ?, ' for c in cols)}meta = {expr}, updated_at = ? "
                "WHERE id = ? AND state = ?", (*(fields[c] for c in cols), *params, now, item_id, expect_state))
            await conn.commit()
            return cursor.rowcount == 1

    async def inbox_take_back(self, item_id: str, now: str) -> int:
        """The person says an item closed as answered is still open: it and the items of its
        thread closed by the same answer are open again (meta ``still_open_at`` and ``woken_at``
        = ``now``: only a later answer closes them, and their age counts from now), and what
        was learned from the answer goes. Returns how many; 0 when it is not such an item."""
        meta = self._INBOX_META
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            rows = await (await conn.execute(
                f"SELECT i.id, json_extract({meta.replace('meta', 'i.meta')}, '$.answered.all') FROM inbox_items i JOIN inbox_items x ON x.id = ? AND i.source_id = x.source_id "
                "AND i.thread_key = x.thread_key WHERE i.state = 'replied' AND x.state = 'replied' "
                f"AND json_extract({meta.replace('meta', 'x.meta')}, '$.answered.id') IS NOT NULL "
                f"AND json_extract({meta.replace('meta', 'i.meta')}, '$.answered.id') "
                f"= json_extract({meta.replace('meta', 'x.meta')}, '$.answered.id')", (item_id,))).fetchall()
            for row_id, reactions in rows:
                # the reactions there when one closed it are known; else the next look notes them
                await conn.execute(
                    "UPDATE inbox_items SET state = 'open', answered_at = NULL, updated_at = ?, meta = json_remove("
                    f"json_set({meta}, '$.still_open_at', ?, '$.woken_at', ?, '$.reactions_seen', json(?)), "
                    "'$.answered', '$.expired_at') WHERE id = ?", (now, now, now, reactions or "null", row_id))
                await conn.execute("DELETE FROM inbox_owner_feedback WHERE item_id = ? AND action = 'replied'", (row_id,))
            await conn.commit()
            return len(rows)

    async def inbox_answered(self, since: str, owner: Optional[str] = None, limit: int = 100) -> list[dict]:
        """The items closed since ``since`` because the person answered outside the app (meta
        ``answered``), one a thread, newest closed first."""
        owned, params = self._inbox_owned(owner)
        cols = ", ".join(self.INBOX_ITEM_COLS)
        return await self._inbox_fetch(
            f"SELECT {cols} FROM (SELECT {cols}, ROW_NUMBER() OVER (PARTITION BY source_id, thread_key "
            "ORDER BY received_at DESC, id DESC) AS rn FROM inbox_items WHERE state = 'replied' "
            f"AND json_extract({self._INBOX_META}, '$.answered.id') IS NOT NULL AND updated_at >= ?{owned}) "
            "WHERE rn = 1 ORDER BY updated_at DESC, id LIMIT ?", (since, *params, limit), self.INBOX_ITEM_COLS)

    # what groups said (core/inbox/groups.py): the messages are SKIP rows, each conversation's
    # one entry is a row of origin 'group', in no lane any list, count or Bot reads
    async def inbox_group_newest(self, source_id: str, since: str) -> dict[str, tuple[str, str]]:
        """Per conversation (its channel): when its newest message without a mention was sent,
        and when the last one was stored (a message may come in late)."""
        async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
            rows = await (await conn.execute(
                "SELECT json_extract(thread_ref, '$.data.channel') AS place, MAX(received_at), MAX(created_at) "
                f"FROM inbox_items WHERE source_id = ? AND received_at >= ? AND {self._INBOX_GROUP_TALK} GROUP BY place",
                (source_id, since))).fetchall()
        return {str(p): (sent, stored) for p, sent, stored in rows if p}

    async def inbox_group_talk(self, source_id: str, channel: str, after: str, stored_after: str = "",
                               limit: int = 200) -> list[dict]:
        """The newest messages of one group sent after ``after`` and stored after
        ``stored_after`` that name nobody the person is, oldest first, each with ``total``: how
        many there are."""
        rows = await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_ITEM_COLS)}, COUNT(*) OVER () FROM inbox_items WHERE source_id = ? "
            f"AND received_at > ? AND created_at > ? AND {self._INBOX_GROUP_TALK} "
            "AND json_extract(thread_ref, '$.data.channel') = ? ORDER BY received_at DESC, id DESC LIMIT ?",
            (source_id, after, stored_after, channel, limit),
            (*self.INBOX_ITEM_COLS, "total"))
        return list(reversed(rows))

    async def inbox_group_entries(self, *, source_id: Optional[str] = None, state: Optional[str] = None,
                                  since: str = "", owner: Optional[str] = None) -> list[dict]:
        owned, params = self._inbox_owned(owner)
        where = "origin = 'group' AND received_at >= ?"
        args: list = [since]
        for column, value in (("source_id", source_id), ("state", state)):
            if value is not None:
                where += f" AND {column} = ?"
                args.append(value)
        return await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_ITEM_COLS)} FROM inbox_items WHERE {where}{owned} "
            "ORDER BY received_at DESC, id", (*args, *params), self.INBOX_ITEM_COLS)

    async def inbox_put_group(self, row: dict) -> None:
        """Write a group's entry: a new one, or what it says now (open again)."""
        cols = self.INBOX_ITEM_COLS
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            await conn.execute(
                f"INSERT INTO inbox_items ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)}) "
                "ON CONFLICT(source_id, external_id) DO UPDATE SET title = excluded.title, url = excluded.url, excerpt = excluded.excerpt, "
                "meta = excluded.meta, received_at = excluded.received_at, state = 'open', "
                "updated_at = excluded.updated_at", self._inbox_values(cols, row))
            await conn.commit()

    async def inbox_close_if_answered(self, item_id: str, now: str) -> bool:
        """After a triage answer: an item the person answered in its thread while it was
        untriaged, and that waits on them now (``_INBOX_WAITS``), is replied."""
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            cursor = await conn.execute(
                "UPDATE inbox_items SET state = 'replied', snooze_until = NULL, updated_at = ? "
                f"WHERE id = ? AND answered_at IS NOT NULL AND {self._INBOX_WAITS} "
                "AND state IN ('open', 'snoozed')", (now, item_id))
            await conn.commit()
            return cursor.rowcount == 1

    async def inbox_wake_snoozed(self, now: str) -> int:
        """Snoozed items whose time came are open again, with meta ``woken_at`` = ``now``:
        ``snooze_until`` is cleared, and an item's age for ``inbox_expire_items`` counts from
        the later of its arrival and that wake."""
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            cursor = await conn.execute(
                "UPDATE inbox_items SET state = 'open', snooze_until = NULL, updated_at = ?, "
                f"meta = json_set({self._INBOX_META}, '$.woken_at', ?) "
                "WHERE state = 'snoozed' AND snooze_until IS NOT NULL AND snooze_until <= ?",
                (now, now, now))
            await conn.commit()
            return cursor.rowcount

    async def inbox_skip_build_notices(self, now: str) -> int:
        """Open notices of a code host's build runs kept from before triage left them out
        (``triage.BUILD_REASONS``) go out of the lists. Returns how many."""
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            cursor = await conn.execute(
                "UPDATE inbox_items SET lane = 'skip', updated_at = ? WHERE lane = 'aware' AND state = 'open' "
                "AND source_kind = 'github' AND json_valid(thread_ref) "
                "AND json_extract(thread_ref, '$.data.subject') = 'CheckSuite'", (now,))
            await conn.commit()
            return cursor.rowcount

    async def inbox_expire_items(self, before: str, now: str) -> int:
        """Open items of a shown lane (reply, proposed, aware, trend) whose age counts from
        before ``before`` (the later of ``received_at`` and meta ``woken_at``) are
        dismissed, with meta ``expired_at`` = ``now``. A snoozed item is never expired.
        Writes nothing else: no owner feedback, no send. Returns the items expired."""
        age_from = (f"MAX(received_at, COALESCE(CASE WHEN json_valid(meta) "
                    "THEN json_extract(meta, '$.woken_at') END, ''))")
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            cursor = await conn.execute(
                "UPDATE inbox_items SET state = 'dismissed', snooze_until = NULL, updated_at = ?, "
                f"meta = json_set({self._INBOX_META}, '$.expired_at', ?) "
                "WHERE state = 'open' AND lane IN ('reply', 'proposed', 'aware', 'trend') "
                f"AND {age_from} < ?", (now, now, before))
            await conn.commit()
            return cursor.rowcount

    async def inbox_dismiss_authors(self, source_id: str, author_ids: list[str], now: str) -> int:
        """Open or snoozed items of a shown lane on ``source_id`` written by one of
        ``author_ids`` (compared lowercased) are dismissed, with meta ``product_notice``
        true: the product's own notices pulled back from the person's DM with its Slack
        bot. No owner feedback, no send. Returns the items dismissed."""
        wanted = sorted({a.strip().lower() for a in author_ids if a and a.strip()})
        if not wanted:
            return 0
        marks = ", ".join("?" for _ in wanted)
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            cursor = await conn.execute(
                "UPDATE inbox_items SET state = 'dismissed', snooze_until = NULL, updated_at = ?, "
                f"meta = json_set({self._INBOX_META}, '$.product_notice', json('true')) "
                "WHERE source_id = ? AND state IN ('open', 'snoozed') "
                "AND lane IN ('reply', 'proposed', 'aware', 'trend') "
                f"AND lower(author_id) IN ({marks})", (now, source_id, *wanted))
            await conn.commit()
            return cursor.rowcount

    async def inbox_item_counts(self, skipped_since: str, owner: Optional[str] = None) -> dict[str, int]:
        """Threads with an open item per lane (the rows ``inbox_list_items`` returns), and
        SKIP items received since ``skipped_since`` (not what groups said, which has its own
        list); ``owner``: only that Bot's."""
        owned, params = self._inbox_owned(owner)
        async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
            rows = await (await conn.execute(
                "SELECT lane, COUNT(*) FROM (SELECT DISTINCT lane, "
                "CASE WHEN lane = 'proposed' THEN id ELSE source_id || char(31) || thread_key END "
                f"FROM inbox_items WHERE state = 'open'{owned}) GROUP BY lane", params)).fetchall()
            skipped = await (await conn.execute(
                f"SELECT COUNT(*) FROM inbox_items WHERE lane = 'skip' AND received_at >= ?{owned} "
                f"AND origin != 'group' AND NOT {self._INBOX_GROUP_TALK}",
                (skipped_since, *params))).fetchone()
        out = {lane: int(n) for lane, n in rows}
        out["skipped"] = int(skipped[0])
        return out

    async def inbox_reply_threads(self, owner: Optional[str] = None) -> list[tuple[str, str]]:
        """``(source_id, thread_key)`` of each thread with an open item waiting on the
        person's reply: the threads ``inbox_item_counts`` counts for the reply lane (the
        Bots list's attention count, core/bots/cards). ``owner``: only that Bot's."""
        owned, params = self._inbox_owned(owner)
        async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
            rows = await (await conn.execute(
                "SELECT DISTINCT source_id, thread_key FROM inbox_items "
                f"WHERE state = 'open' AND lane = 'reply'{owned}", params)).fetchall()
        return [(str(s), str(k)) for s, k in rows]

    async def inbox_later_item(self, source_id: str, thread_key: str, after: str) -> Optional[str]:
        """The newest pulled item of a thread received after ``after`` (a reply came
        back): the row the list shows for that thread."""
        rows = await self._inbox_fetch(
            "SELECT id FROM inbox_items WHERE source_id = ? AND thread_key = ? AND origin = 'pull' "
            "AND received_at > ? ORDER BY received_at DESC, id DESC LIMIT 1",
            (source_id, thread_key, after), ("id",))
        return rows[0]["id"] if rows else None

    # drafts
    async def inbox_insert_draft(self, row: dict) -> None:
        cols = self.INBOX_DRAFT_COLS
        # a new draft is never shown: only inbox_mark_draft_shown writes shown_at / shown_sha
        row = {**row, "evidence": row.get("evidence") or "[]", "target": row.get("target") or "{}",
               "target_sha": row.get("target_sha") or "", "shown_at": None, "shown_sha": ""}
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            await conn.execute(
                f"INSERT INTO inbox_drafts ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
                self._inbox_values(cols, row))
            await conn.commit()

    async def inbox_item_draft_models(self, item_id: str) -> list[str]:
        """The ``model`` of every draft of an item (who made it: ``drafts.make_draft``,
        ``bots:<id>``, a producer), oldest first."""
        rows = await self._inbox_fetch(
            "SELECT model FROM inbox_drafts WHERE item_id = ? ORDER BY created_at, rowid",
            (item_id,), ("model",))
        return [r["model"] for r in rows]

    async def inbox_latest_draft(self, item_id: str) -> Optional[dict]:
        rows = await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_DRAFT_COLS)} FROM inbox_drafts WHERE item_id = ? "
            "ORDER BY created_at DESC, rowid DESC LIMIT 1", (item_id,), self.INBOX_DRAFT_COLS)
        return rows[0] if rows else None

    async def inbox_get_draft(self, draft_id: str) -> Optional[dict]:
        rows = await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_DRAFT_COLS)} FROM inbox_drafts WHERE id = ?",
            (draft_id,), self.INBOX_DRAFT_COLS)
        return rows[0] if rows else None

    async def inbox_mark_draft_shown(self, draft_id: str, item_id: str, text_sha: str,
                                     at: str) -> Optional[str]:
        """Record that the desktop UI displayed draft *draft_id* of *item_id* with the text
        whose sha256 is *text_sha* (the caller checked it is that draft's text). The first
        time is kept. The only writer of ``shown_at`` / ``shown_sha`` (the route
        ``POST /api/inbox/items/{id}/draft/shown``). Returns the recorded ``shown_at``, or
        None when no such draft of that item exists."""
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            cur = await conn.execute(
                "UPDATE inbox_drafts SET shown_at = COALESCE(shown_at, ?), shown_sha = ? "
                "WHERE id = ? AND item_id = ?", (at, text_sha, draft_id, item_id))
            await conn.commit()
            if not cur.rowcount:
                return None
            row = await (await conn.execute(
                "SELECT shown_at FROM inbox_drafts WHERE id = ?", (draft_id,))).fetchone()
        return row[0] if row else None

    # sends
    async def inbox_insert_send(self, row: dict, *, only: str = "") -> bool:
        """Insert a send; False when a unique index refuses it (the item already has a
        reserved / unknown send, or the source's message id is already recorded), or when
        *only* does not hold in the same statement: ``open``: the item still is; ``first``:
        that, it still waits on a reply, and nothing was ever sent for it."""
        cols = self.INBOX_SEND_COLS
        where, params = "", ()
        if only:
            where = " WHERE EXISTS (SELECT 1 FROM inbox_items WHERE id = ? AND state = 'open')"
            params = (row["item_id"],)
        if only == "first":
            where = where[:-1] + " AND lane = 'reply')"
            where += (" AND NOT EXISTS (SELECT 1 FROM inbox_sends WHERE item_id = ? "
                      "AND status IN ('reserved', 'unknown', 'sent'))")
            params = (*params, row["item_id"])
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            try:
                cursor = await conn.execute(
                    f"INSERT INTO inbox_sends ({', '.join(cols)}) SELECT {', '.join('?' for _ in cols)}{where}",
                    (*self._inbox_values(cols, row), *params))
            except aiosqlite.IntegrityError:
                return False
            await conn.commit()
            return cursor.rowcount == 1

    async def inbox_get_send(self, send_id: str) -> Optional[dict]:
        rows = await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_SEND_COLS)} FROM inbox_sends WHERE id = ?",
            (send_id,), self.INBOX_SEND_COLS)
        return rows[0] if rows else None

    async def inbox_open_send(self, item_id: str) -> Optional[dict]:
        """The item's send that is reserved or of unknown outcome, if any (at most one)."""
        rows = await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_SEND_COLS)} FROM inbox_sends WHERE item_id = ? "
            "AND status IN ('reserved', 'unknown')", (item_id,), self.INBOX_SEND_COLS)
        return rows[0] if rows else None

    async def inbox_send_by_msg(self, source_id: str, external_msg_id: str) -> Optional[dict]:
        rows = await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_SEND_COLS)} FROM inbox_sends WHERE source_id = ? "
            "AND external_msg_id = ?", (source_id, external_msg_id), self.INBOX_SEND_COLS)
        return rows[0] if rows else None

    async def inbox_update_send(self, send_id: str, now: str, *, expect_status: str,
                                **fields: Any) -> bool:
        """Move one send out of ``expect_status`` (atomic: of two concurrent moves one
        wins). False when it is no longer in that state, or a unique index refuses."""
        try:
            return await self._inbox_update("inbox_sends", self._INBOX_SEND_SET, send_id, now,
                                            fields, " AND status = ?", (expect_status,))
        except aiosqlite.IntegrityError:
            return False

    async def inbox_sends(self, statuses: tuple[str, ...], *, source_id: Optional[str] = None,
                          origin: Optional[str] = None, since: Optional[str] = None,
                          open_items_only: bool = False, limit: int = 200,
                          owner: Optional[str] = None) -> list[dict]:
        """Sends in ``statuses``, newest first. ``origin``: 'click' (the person's own:
        ``click`` and a Bot DM's ``slack_button``) or 'auto' (every auto:<producer>). ``open_items_only``: only sends whose item is still open or
        snoozed (a failed send the item was answered after no longer needs the person)."""
        where = [f"status IN ({', '.join('?' for _ in statuses)})"]
        if open_items_only:
            where.append("item_id IN (SELECT id FROM inbox_items WHERE state IN ('open', 'snoozed'))")
        params: list[Any] = list(statuses)
        if source_id is not None:
            where.append("source_id = ?")
            params.append(source_id)
        if origin == "click":
            # the person's own sends, by name: a click in the app, or (an older version's)
            # on a Bot DM's Send button
            where.append("origin IN ('click', 'slack_button')")
        elif origin == "auto":
            where.append("origin LIKE 'auto%'")
        if since is not None:
            where.append("created_at >= ?")
            params.append(since)
        if owner is not None:
            owned, more = self._inbox_owned(owner, "kind")
            where.append(f"source_id IN (SELECT id FROM inbox_sources WHERE 1{owned})")
            params.extend(more)
        return await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_SEND_COLS)} FROM inbox_sends WHERE {' AND '.join(where)} "
            "ORDER BY created_at DESC, id ASC LIMIT ?", (*params, limit), self.INBOX_SEND_COLS)

    async def inbox_send_counts(self, since: str, owner: Optional[str] = None) -> dict[str, int]:
        owned, params = self._inbox_owned(owner, "kind")
        if owned:
            owned = f" AND source_id IN (SELECT id FROM inbox_sources WHERE 1{owned})"
        async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
            need = await (await conn.execute(
                "SELECT COUNT(*) FROM inbox_sends WHERE status IN ('failed', 'unknown') "
                f"AND item_id IN (SELECT id FROM inbox_items WHERE state IN ('open', 'snoozed')){owned}",
                params)).fetchone()
            sent = await (await conn.execute(
                "SELECT COUNT(*), SUM(CASE WHEN origin LIKE 'auto%' THEN 1 ELSE 0 END) "
                f"FROM inbox_sends WHERE status = 'sent' AND created_at >= ?{owned}",
                (since, *params))).fetchone()
        return {"need_you": int(need[0]), "sent": int(sent[0] or 0), "auto": int(sent[1] or 0)}

    async def inbox_delete_send(self, send_id: str) -> None:
        """Remove one send row (a reservation made for a source removed meanwhile)."""
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            await conn.execute("DELETE FROM inbox_sends WHERE id = ?", (send_id,))
            await conn.commit()

    async def inbox_reserved_to_unknown(self, now: str) -> int:
        """A send left reserved by a process that stopped may have gone out: unknown."""
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            cursor = await conn.execute(
                "UPDATE inbox_sends SET status = 'unknown', updated_at = ?, "
                "error = CASE WHEN error = '' THEN 'the backend stopped while sending' ELSE error END "
                "WHERE status = 'reserved'", (now,))
            await conn.commit()
            return cursor.rowcount

    # automatic replies (core/inbox/auto_reply)
    async def inbox_auto_insert(self, row: dict) -> bool:
        """One decision; False when the item already has one that stands."""
        cols = self.INBOX_AUTO_COLS
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            try:
                await conn.execute(
                    f"INSERT INTO inbox_auto_replies ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
                    self._inbox_values(cols, row))
            except aiosqlite.IntegrityError:
                return False
            await conn.commit()
            return True

    async def inbox_auto_get(self, auto_id: str) -> Optional[dict]:
        rows = await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_AUTO_COLS)} FROM inbox_auto_replies WHERE id = ?",
            (auto_id,), self.INBOX_AUTO_COLS)
        return rows[0] if rows else None

    async def inbox_auto_move(self, auto_id: str, now: str, *, expect: str, **fields: Any) -> bool:
        """Change one decision while it is in state *expect* (atomic: of Stop and the send's
        claim one wins). ``facts`` is merged into what is there, so two writers of different
        facts keep both."""
        facts = fields.pop("facts", None)
        bad = set(fields) - self._INBOX_AUTO_SET
        if bad or not (fields or facts):
            raise ValueError(f"inbox_auto_replies: cannot set {sorted(bad) or 'nothing'}")
        sets, params = [f"{c} = ?" for c in fields], list(fields.values())
        if facts:
            sets.append("facts = json_patch(facts, ?)")
            params.append(json.dumps(facts, ensure_ascii=False))
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            cursor = await conn.execute(
                f"UPDATE inbox_auto_replies SET {', '.join(sets)}, updated_at = ? WHERE id = ? AND state = ?",
                (*params, now, auto_id, expect))
            await conn.commit()
            return cursor.rowcount == 1

    async def inbox_auto_stop_waiting(self, now: str, reason: str) -> int:
        """Every reply still waiting is stopped, in one statement."""
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            cursor = await conn.execute(
                "UPDATE inbox_auto_replies SET state = 'stopped', reason = ?, updated_at = ? "
                "WHERE state = 'waiting'", (reason, now))
            await conn.commit()
            return cursor.rowcount

    async def inbox_auto_rows(self, states: tuple[str, ...], *, since: str = "", limit: int = 200) -> list[dict]:
        """Decisions in *states*, newest first."""
        return await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_AUTO_COLS)} FROM inbox_auto_replies "
            f"WHERE state IN ({', '.join('?' for _ in states)}) AND created_at >= ? "
            "ORDER BY created_at DESC, id DESC LIMIT ?", (*states, since, limit), self.INBOX_AUTO_COLS)

    async def inbox_auto_of_items(self, item_ids: list[str]) -> dict[str, dict]:
        """The decision that stands for each of *item_ids*."""
        rows = await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_AUTO_COLS)} FROM inbox_auto_replies WHERE state != 'again' "
            "AND item_id IN (SELECT value FROM json_each(?))", (json.dumps(item_ids),), self.INBOX_AUTO_COLS)
        return {r["item_id"]: r for r in rows}

    async def inbox_auto_marks(self) -> dict[str, int]:
        """How many replies the person marked right and wrong."""
        rows = await self._inbox_fetch(
            "SELECT mark, COUNT(*) FROM inbox_auto_replies WHERE mark IS NOT NULL AND state != 'again' "
            "GROUP BY mark", (), ("mark", "n"))
        return {"right": 0, "wrong": 0, **{r["mark"]: int(r["n"]) for r in rows}}

    async def inbox_auto_corrected(self, limit: int = 20) -> list[dict]:
        """The decisions whose writer the person corrected, newest first."""
        return await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_AUTO_COLS)} FROM inbox_auto_replies "
            "WHERE json_extract(facts, '$.writer.corrected') IS NOT NULL ORDER BY updated_at DESC LIMIT ?",
            (limit,), self.INBOX_AUTO_COLS)

    async def inbox_auto_todo(self, since: str, limit: int = 20) -> list[dict]:
        """Open Slack items of a source that is on, that wait on a reply, arrived at or after *since*,
        triaged, with no decision that stands: oldest first."""
        return await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_ITEM_COLS)} FROM inbox_items i WHERE lane = 'reply' AND state = 'open' "
            "AND source_kind = 'slack' AND triaged_at IS NOT NULL AND received_at >= ? "
            "AND source_id IN (SELECT id FROM inbox_sources WHERE enabled = 1) AND NOT EXISTS "
            "(SELECT 1 FROM inbox_auto_replies a WHERE a.item_id = i.id AND a.state != 'again') "
            "ORDER BY received_at, id LIMIT ?", (since, limit), self.INBOX_ITEM_COLS)

    # feedback and trend summaries
    async def inbox_insert_feedback(self, row: dict) -> None:
        cols = self.INBOX_FEEDBACK_COLS
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            await conn.execute(
                f"INSERT INTO inbox_feedback ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
                self._inbox_values(cols, row))
            await conn.commit()

    async def inbox_recent_feedback(self, source_id: str, limit: int = 10) -> list[dict]:
        return await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_FEEDBACK_COLS)} FROM inbox_feedback WHERE source_id = ? "
            "ORDER BY created_at DESC, id ASC LIMIT ?", (source_id, limit), self.INBOX_FEEDBACK_COLS)

    async def inbox_insert_owner_feedback(self, row: dict) -> bool:
        """One row of what the person did with an item; False when the item already has a
        row of that action (one per item and action)."""
        cols = self.INBOX_OWNER_FEEDBACK_COLS
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            cursor = await conn.execute(
                f"INSERT OR IGNORE INTO inbox_owner_feedback ({', '.join(cols)}) "
                f"VALUES ({', '.join('?' for _ in cols)})", self._inbox_values(cols, row))
            await conn.commit()
            return cursor.rowcount == 1

    async def inbox_owner_feedback_since(self, since: str) -> list[dict]:
        return await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_OWNER_FEEDBACK_COLS)} FROM inbox_owner_feedback "
            "WHERE created_at >= ? ORDER BY created_at, id", (since,),
            self.INBOX_OWNER_FEEDBACK_COLS)

    async def inbox_open_thread_rows(self, source_id: str, thread_key: str, until: str) -> list[dict]:
        """The open or snoozed items of a thread received at or before ``until`` that wait
        on the person (reply, proposed, aware): what the person's own message there answers."""
        return await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_ITEM_COLS)} FROM inbox_items WHERE source_id = ? "
            "AND thread_key = ? AND received_at <= ? AND state IN ('open', 'snoozed') "
            "AND lane IN ('reply', 'proposed', 'aware') ORDER BY received_at, id",
            (source_id, thread_key, until), self.INBOX_ITEM_COLS)

    async def inbox_unanswered_reply_items(self, received_before: str, limit: int = 200) -> list[dict]:
        """Open reply items received before ``received_before`` with no ``ignored`` owner
        feedback yet, oldest first."""
        return await self._inbox_fetch(
            f"SELECT {', '.join('i.' + c for c in self.INBOX_ITEM_COLS)} FROM inbox_items i "
            "WHERE i.lane = 'reply' AND i.state = 'open' AND i.received_at < ? "
            "AND NOT EXISTS (SELECT 1 FROM inbox_owner_feedback f WHERE f.item_id = i.id "
            "AND f.action = 'ignored') ORDER BY i.received_at, i.id LIMIT ?",
            (received_before, limit), self.INBOX_ITEM_COLS)

    async def inbox_items_seen_after(self, seen_at: str, item_id: str, limit: int = 200,
                                     owner: Optional[str] = None) -> list[dict]:
        """Pulled items of a conversation lane (reply, aware) whose ``seen_at`` (stored,
        or last triaged when later: a later triage can raise an item to REPLY) is after the
        position ``(seen_at, item_id)``, in that order, each with its ``seen_at``: what a
        Bot on the Inbox has not seen. ``owner``: only that Bot's."""
        owned, params = self._inbox_owned(owner)
        seen = "MAX(created_at, COALESCE(triaged_at, created_at))"
        return await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_ITEM_COLS)}, {seen} AS seen_at FROM inbox_items "
            f"WHERE origin = 'pull' AND lane IN ('reply', 'aware') "
            f"AND ({seen} > ? OR ({seen} = ? AND id > ?)){owned} ORDER BY seen_at, id LIMIT ?",
            (seen_at, seen_at, item_id, *params, limit), (*self.INBOX_ITEM_COLS, "seen_at"))

    async def inbox_thread_rows(self, source_id: str, thread_key: str, limit: int = 20) -> list[dict]:
        """The newest ``limit`` items of a thread, any lane or state, oldest first."""
        rows = await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_ITEM_COLS)} FROM inbox_items WHERE source_id = ? "
            "AND thread_key = ? ORDER BY received_at DESC, id DESC LIMIT ?",
            (source_id, thread_key, limit), self.INBOX_ITEM_COLS)
        return list(reversed(rows))

    async def inbox_open_waiting_items(self, limit: int = 500, owner: Optional[str] = None) -> list[dict]:
        """Open items that wait on the person: the reply lane and the aware lane (the
        caller keeps the aware ones that need an action). ``owner``: only that Bot's."""
        owned, params = self._inbox_owned(owner)
        return await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_ITEM_COLS)} FROM inbox_items WHERE state = 'open' "
            f"AND lane IN ('reply', 'aware'){owned} ORDER BY received_at DESC, id DESC LIMIT ?",
            (*params, limit), self.INBOX_ITEM_COLS)

    async def inbox_sent_with_drafts(self, since: str) -> list[dict]:
        """Sends that went out since ``since`` with the draft they were made from: the
        draft's maker, whether the sent text is the draft's text unchanged, and the send's
        origin (``click`` or ``auto:<producer>``)."""
        return await self._inbox_fetch(
            "SELECT s.id, s.item_id, s.source_id, d.model, (s.text = d.text), s.origin "
            "FROM inbox_sends s JOIN inbox_drafts d ON d.id = s.draft_id WHERE s.status = 'sent' "
            "AND COALESCE(s.sent_at, s.created_at) >= ?", (since,),
            ("id", "item_id", "source_id", "model", "unedited", "origin"))

    async def inbox_put_trend_summary(self, row: dict) -> None:
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            await conn.execute(
                "INSERT INTO inbox_trend_summaries (id, day, generated_at, points) VALUES (?, ?, ?, ?)",
                (row["id"], row["day"], row["generated_at"], row["points"]))
            await conn.commit()

    async def inbox_trend_summaries(self, limit: int) -> list[dict]:
        """The newest *limit* days' summaries, newest first."""
        return await self._inbox_fetch(
            "SELECT id, day, generated_at, points FROM inbox_trend_summaries "
            "ORDER BY day DESC, generated_at DESC LIMIT ?", (limit,), ("id", "day", "generated_at", "points"))

    async def inbox_count_since(self, lane: str, since: str, owner: Optional[str] = None) -> int:
        """How many items of a lane were received since ``since``."""
        owned, params = self._inbox_owned(owner)
        async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
            row = await (await conn.execute(
                f"SELECT COUNT(*) FROM inbox_items WHERE lane = ? AND received_at >= ?{owned}",
                (lane, since, *params))).fetchone()
        return int(row[0])

    async def inbox_open_proposed(self, source_id: str) -> list[dict]:
        """The open proposed replies of a source, oldest first."""
        return await self._inbox_fetch(
            f"SELECT {', '.join(self.INBOX_ITEM_COLS)} FROM inbox_items WHERE source_id = ? "
            "AND lane = 'proposed' AND state = 'open' ORDER BY received_at, id",
            (source_id,), self.INBOX_ITEM_COLS)

    async def inbox_latest_trend_summary(self) -> Optional[dict]:
        rows = await self._inbox_fetch(
            "SELECT id, day, generated_at, points FROM inbox_trend_summaries "
            "ORDER BY generated_at DESC LIMIT 1", (), ("id", "day", "generated_at", "points"))
        return rows[0] if rows else None

    # ── Recall Metrics (batch flush) ─────────────────────────────────────
    # ── Compactions (schema v12, core/compact_summary.py) ─────────────
    _COMPACTION_COLS = ("id", "session_id", "created_at", "trigger",
                        "pre_tokens", "post_tokens", "duration_ms", "summary")

    async def insert_compaction(self, session_id: str, record: dict) -> bool:
        """Store one compaction record (``compact_summary.build_record``)."""
        row = {**record, "session_id": session_id}
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            await conn.execute(
                f"INSERT OR REPLACE INTO compactions ({', '.join(self._COMPACTION_COLS)}) "
                f"VALUES ({', '.join('?' for _ in self._COMPACTION_COLS)})",
                tuple(row.get(c) if c != "summary" else (row.get(c) or "")
                      for c in self._COMPACTION_COLS),
            )
            await conn.commit()
        await self._report_compaction(row.get("id"))
        return True

    async def _report_compaction(self, compaction_id: Optional[str]) -> None:
        if not compaction_id or not TRANSCRIPT_LISTENERS or TRANSCRIPT_FEED_SUPPRESSED.get():
            return
        try:
            async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
                cursor = await conn.execute(
                    f"SELECT {', '.join('c.' + c for c in self._COMPACTION_COLS)}, r.rev FROM compactions c "
                    "LEFT JOIN transcript_revs r ON r.row_id = c.id WHERE c.id = ?", (compaction_id,))
                got = await cursor.fetchone()
        except Exception:  # noqa: BLE001
            logger.warning("transcript feed compaction read failed id=%s", compaction_id, exc_info=True)
            return
        if got:
            rec = dict(zip(self._COMPACTION_COLS, got[:-1]))
            _feed({"kind": "compaction", "session_id": rec["session_id"], "rev": got[-1] or 0, "row": rec})

    async def update_compaction_summary(self, compaction_id: str, summary: str) -> bool:
        """Attach a summary that arrived after its compaction row was stored."""
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            cursor = await conn.execute(
                "UPDATE compactions SET summary = ? WHERE id = ?", (summary, compaction_id))
            await conn.commit()
            changed = cursor.rowcount > 0
        if changed:
            await self._report_compaction(compaction_id)
        return changed

    async def list_compactions(self, session_id: str) -> list[dict]:
        """A session's compactions, oldest first."""
        async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
            cursor = await conn.execute(
                f"SELECT {', '.join(self._COMPACTION_COLS)} FROM compactions "
                "WHERE session_id = ? ORDER BY created_at ASC", (session_id,))
            rows = await cursor.fetchall()
        return [dict(zip(self._COMPACTION_COLS, r)) for r in rows]

    async def get_latest_compaction(self, session_id: str) -> Optional[dict]:
        """The session's most recent compaction, or None."""
        async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
            cursor = await conn.execute(
                f"SELECT {', '.join(self._COMPACTION_COLS)} FROM compactions "
                "WHERE session_id = ? ORDER BY created_at DESC LIMIT 1", (session_id,))
            row = await cursor.fetchone()
        return dict(zip(self._COMPACTION_COLS, row)) if row else None

    async def count_compactions(self, session_id: str) -> int:
        async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
            cursor = await conn.execute(
                "SELECT COUNT(*) FROM compactions WHERE session_id = ?", (session_id,))
            row = await cursor.fetchone()
        return int(row[0]) if row else 0

    async def compaction_signature(self, session_id: str) -> str:
        """"<count>.<total summary chars>" — changes when a row is added AND when
        a late summary lands on an existing row (history ETag)."""
        async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
            cursor = await conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(LENGTH(summary)), 0) FROM compactions "
                "WHERE session_id = ?", (session_id,))
            row = await cursor.fetchone()
        return f"{int(row[0])}.{int(row[1])}" if row else "0.0"

    async def delete_compactions_by_session(self, session_id: str) -> int:
        async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
            cursor = await conn.execute(
                "DELETE FROM compactions WHERE session_id = ?", (session_id,))
            await conn.commit()
            return cursor.rowcount

    async def bulk_insert_recall_metrics(self, samples: list[dict]) -> int:
        """Batch-insert recall samples drained from core.recall_metrics. Returns the
        count inserted. Fire-and-forget safe — never raises (observability only).

        ONE transaction / executemany per drain (not per-sample) to minimise the
        pooled writer's lock hold-time (the flush loop calls this every ~5 min with
        a whole window of samples).

        TIMESTAMP: use each SAMPLE's own record-time timestamp (stamped in
        core.recall_metrics.record_recall_metric at MEASUREMENT time). A single
        flush-time timestamp used to collapse a whole 5-min window onto one instant —
        the table then could not answer WHEN recall was slow (the substrate's whole
        purpose) and skewed window filters by up to the flush interval. Fall back to
        flush-time local now() only for a legacy sample that predates the per-sample
        stamp (an in-flight ring across the deploy). Local time, same convention as
        the old token_usage rows (time-of-day aggregation matches the user's day).
        """
        if not samples:
            return 0
        try:
            from datetime import datetime
            now_local = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
            rows = [
                (str(s.get("timestamp") or now_local),
                 str(s.get("context", "")), str(s.get("domains", "")),
                 float(s.get("latency_ms", 0.0)), int(s.get("hit_count", 0) or 0),
                 s.get("degraded_reason"))
                for s in samples
            ]
            async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
                await conn.executemany(
                    """
                    INSERT INTO recall_metrics
                        (timestamp, context, domains, latency_ms, hit_count, degraded_reason)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    rows,
                )
                await conn.commit()
            return len(rows)
        except Exception:
            logger.warning("Failed to bulk-insert recall metrics", exc_info=True)
            return 0

    async def get_recall_metrics_summary(
        self, window_hours: "int | None" = None, context: "str | None" = None
    ) -> list[dict]:
        """Aggregate recall_metrics into count/p50/p95 latency by (context, domain).

        The READ side of the recall-metrics visibility layer (Run 3). Percentiles are
        computed READ-SIDE in Python from the raw rows — SQLite has no percentile
        function, and the design (§3.3) forbids pre-aggregation (it would permanently
        destroy the latency distribution). Row volume is tiny (session once/session +
        overlay per-search, bounded by retention), so fetch-and-sort is cheap.

        Read-only: a single SELECT via a readonly pooled borrow. It reads the TABLE only
        and NEVER touches core.recall_metrics' in-memory rings (no double-drain).

        Args:
            window_hours: if set, only rows with timestamp >= now-window (local-naive,
                matching the writer's format); None = all-time.
            context: if set, restrict to that one recall context.

        Returns: list of {context, domain, count, p50_ms, p95_ms}, one per
        (context, domains) group. Never raises (observability read) — [] on error.
        """
        try:
            clauses: list[str] = []
            params: list = []
            if window_hours is not None:
                from datetime import datetime, timedelta
                # Cutoff MUST match the writer's LOCAL-NAIVE '%Y-%m-%dT%H:%M:%S' format
                # (bulk_insert_recall_metrics) — a UTC-suffixed form would string-compare
                # wrong against the suffix-less rows (Gate-1 SSA(b)).
                cutoff = (datetime.now() - timedelta(hours=window_hours)).strftime(
                    "%Y-%m-%dT%H:%M:%S")
                clauses.append("timestamp >= ?")
                params.append(cutoff)
            if context:
                clauses.append("context = ?")
                params.append(context)
            where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
            groups: dict[tuple, list[float]] = {}
            async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
                cursor = await conn.execute(
                    f"SELECT context, domains, latency_ms FROM recall_metrics{where}",
                    params,
                )
                for ctx, dom, lat in await cursor.fetchall():
                    groups.setdefault((ctx, dom), []).append(float(lat))
            out: list[dict] = []
            for (ctx, dom), lats in groups.items():
                lats.sort()
                out.append({
                    "context": ctx,
                    "domain": dom,
                    "count": len(lats),
                    "p50_ms": _percentile(lats, 50),
                    "p95_ms": _percentile(lats, 95),
                })
            # Stable order: by context then domain, so the dashboard render is deterministic.
            out.sort(key=lambda r: (r["context"], r["domain"]))
            return out
        except Exception:
            logger.warning("Failed to summarize recall metrics", exc_info=True)
            return []

    async def get_recall_hit_windows(self, days: int = 7, now: "Optional[datetime]" = None) -> dict:
        """Per recall context, how many recalls ran and how many brought something back,
        in the last ``days`` days and in the ``days`` days before that.

        ``{context: {"runs", "hits", "prev_runs", "prev_hits"}}``; a run "hits" when its
        ``hit_count`` > 0 (session_prompt / session_followup record 1 or 0, session_ddd the
        number of DDD sections found). Windows: this one is ``[now - days, now]``, the one
        before ``[now - 2*days, now - days)``. The cutoffs are formatted LOCAL-NAIVE
        ``%Y-%m-%dT%H:%M:%S`` to MATCH the writer (bulk_insert_recall_metrics): the column
        is compared as a string, as in get_recall_metrics_summary. Rows not yet flushed
        from the in-memory rings (at most the ~5-min flush interval) are not counted.
        Read-only, one SELECT; never raises ({} on error)."""
        try:
            from datetime import timedelta
            now = now or datetime.now()
            fmt = "%Y-%m-%dT%H:%M:%S"
            cut = (now - timedelta(days=days)).strftime(fmt)
            cut_prev = (now - timedelta(days=2 * days)).strftime(fmt)
            end = now.strftime(fmt)
            out: dict[str, dict] = {}
            async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
                cursor = await conn.execute(
                    """
                    SELECT context,
                           SUM(timestamp >= ?),
                           SUM(timestamp >= ? AND hit_count > 0),
                           SUM(timestamp < ?),
                           SUM(timestamp < ? AND hit_count > 0)
                      FROM recall_metrics
                     WHERE timestamp >= ? AND timestamp <= ?
                     GROUP BY context
                    """,
                    (cut, cut, cut, cut, cut_prev, end),
                )
                for ctx, runs, hits, prev_runs, prev_hits in await cursor.fetchall():
                    out[str(ctx)] = {"runs": int(runs or 0), "hits": int(hits or 0),
                                     "prev_runs": int(prev_runs or 0), "prev_hits": int(prev_hits or 0)}
            return out
        except Exception:
            logger.warning("Failed to count recall hits", exc_info=True)
            return {}

    async def count_message_sessions(self) -> "int | None":
        """How many sessions have messages (the past sessions recall can search).
        Read-only, one indexed COUNT(DISTINCT); None on error."""
        try:
            async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
                cursor = await conn.execute("SELECT COUNT(DISTINCT session_id) FROM messages")
                row = await cursor.fetchone()
                return int(row[0] or 0) if row else 0
        except Exception:
            logger.warning("Failed to count message sessions", exc_info=True)
            return None

    async def prune_recall_metrics(self, days: int = 30) -> int:
        """Delete recall_metrics rows older than ``days`` — age-based retention that
        bounds the table's otherwise-unbounded growth. Returns rows pruned.

        This is legitimate retention cleanup, NOT an O030/STEERING#2 disaster-recovery
        control: it removes nothing in-progress and papers over no root cause — it just
        ages out stale observability rows. Called from flush_once (the existing 5-min
        loop), so no new scheduler. Fire-and-forget — never raises.

        The cutoff is formatted LOCAL-NAIVE '%Y-%m-%dT%H:%M:%S' to MATCH the writer
        (bulk_insert_recall_metrics). The comparison is a lexicographic string compare,
        so a UTC-suffixed cutoff would mis-compare against the suffix-less rows and
        delete the wrong set (Gate-1 SSA(b)).
        """
        try:
            from datetime import datetime, timedelta
            cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")
            async with _get_pool(str(self.db_path)).borrow(readonly=False) as conn:
                cursor = await conn.execute(
                    "DELETE FROM recall_metrics WHERE timestamp < ?", (cutoff,))
                await conn.commit()
                return cursor.rowcount if cursor.rowcount is not None else 0
        except Exception:
            logger.warning("Failed to prune recall metrics", exc_info=True)
            return 0

    async def turn_cost_rows(self, since: str) -> list[tuple[str, str, float]]:
        """``(session_id, timestamp, cost_usd)`` of every chat or channel turn of this host
        that began at or after ``since`` (local time, ``YYYY-MM-DDTHH:MM:SS``), oldest
        first, read from the usage ledger (core/usage_accounting). A turn is one CLI
        result, all its models' rows together (``usage_report.call_key``), and its cost is
        its own: the ledger keeps each row's cost, never a running total.
        ``timestamp`` is the turn's local time in the same format. Online eval scoring
        (jobs/handlers/session_quality._turn_costs) reads these."""
        from datetime import datetime, timezone
        from core.usage_report import TURN_SURFACES, call_key
        t = datetime.fromisoformat(since)
        since_utc = (t if t.tzinfo else t.astimezone()).astimezone(timezone.utc).isoformat(timespec="seconds")
        marks = ",".join("?" * len(TURN_SURFACES))
        async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
            cursor = await conn.execute(
                "SELECT session_id, at_utc, cost_usd, dedup_key, machine, job_id FROM usage_ledger "
                "WHERE kind = 'spend' AND machine = 'host' AND session_id IS NOT NULL "
                f"AND cost_usd IS NOT NULL AND surface IN ({marks}) AND at_utc >= ? ORDER BY at_utc, id",
                (*sorted(TURN_SURFACES), since_utc))
            rows = await cursor.fetchall()
        turns: dict[str, list] = {}
        for sid, at, cost, key, machine, job in rows:
            k = call_key({"dedup_key": key, "session_id": sid, "machine": machine,
                          "job_id": job, "at_utc": at})
            cur = turns.get(k)
            if cur is None:
                turns[k] = [sid, at, float(cost)]
            else:
                cur[2] += float(cost)
        out = []
        for sid, at, cost in turns.values():
            local = datetime.fromisoformat(at).astimezone().replace(tzinfo=None).isoformat(timespec="seconds")
            out.append((sid, local, cost))
        return out

    async def get_token_usage_summary(self) -> dict:
        """Return aggregated usage for the top bar: today + total, the tokens billed and
        the book cost, from the usage ledger's spend rows (core/usage_accounting: every
        machine, every surface; attribution rows split spend and are never added).

        Tokens are every kind the model bills (input, output, cache reads, cache
        writes), each kind also returned on its own (``today_breakdown`` /
        ``total_breakdown``). Each ledger row holds its own cost, so the cost is a plain
        sum. "Today" is this machine's local day of the row's UTC time.

        Returns dict with keys: today_tokens, total_tokens, today_cost_usd,
        total_cost_usd, today_breakdown, total_breakdown (input, output, cache_read,
        cache_write).
        """
        kinds = ("input", "output", "cache_read", "cache_write")
        empty = lambda: dict.fromkeys(kinds, 0)  # noqa: E731
        try:
            # Pooled read borrow (run_7e8a2030): the top bar polls this ~30s.
            sums = ", ".join(f"COALESCE(SUM({k}), 0)" for k in kinds) + ", COALESCE(SUM(cost_usd), 0.0)"
            async with _get_pool(str(self.db_path)).borrow(readonly=True) as conn:
                total_row = await (await conn.execute(
                    f"SELECT {sums} FROM usage_ledger WHERE kind = 'spend'")).fetchone()
                today_row = await (await conn.execute(
                    f"SELECT {sums} FROM usage_ledger WHERE kind = 'spend' "
                    "AND at_utc >= ?", (_local_midnight_utc(),))).fetchone()
            total = dict(zip(kinds, total_row[:4]))
            today = dict(zip(kinds, today_row[:4]))
            return {
                "total_tokens": sum(total.values()),
                "total_cost_usd": float(total_row[4]),
                "today_tokens": sum(today.values()),
                "today_cost_usd": float(today_row[4]),
                "total_breakdown": total,
                "today_breakdown": today,
            }
        except Exception:
            logger.warning("Failed to get token usage summary", exc_info=True)
            return {
                "total_tokens": 0,
                "total_cost_usd": 0.0,
                "today_tokens": 0,
                "today_cost_usd": 0.0,
                "total_breakdown": empty(),
                "today_breakdown": empty(),
            }
