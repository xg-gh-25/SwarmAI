"""Checked, compressed copies of the databases, once a day and before a risky change.

``data.db`` holds every chat, session and ToDo, ``ingestion.db`` the record of what was learned
(CDF). Neither can be made again from anything else, so both are copied while in use, into
``<app data dir>/backups/databases/<UTC time>/``:

    data.db.gz  ingestion.db.gz  manifest.json  COMPLETE

One copy (``_copy_store``):

1. One read transaction of the store: the rows of every table are counted and the store is
   copied with the SQLite backup API in it, so both are of the same moment, however much is
   written meanwhile (a reader never holds up a writer in WAL mode).
2. What ``LEFT_OUT`` names is emptied in the copy (its pages zeroed, so they cost nothing
   compressed): search indexes that ``restore`` fills again. So are the pages the store freed
   earlier, which still hold what was deleted. Everything else is in the copy, a table added
   later too.
3. It is compressed (gzip, level 1), and the compressed file is unpacked again and checked:
   ``quick_check`` is ok and every table holds the rows counted in step 1. Only then does the
   copy count. One that fails is removed, and the older ones stay.

Kept (``select_keep``): of the daily copies the last of each of the newest ``KEEP_DAYS`` days
and of each of the ``KEEP_WEEKS`` weeks before those; of the ones taken before a change
(``why`` in the manifest) the newest ``KEEP_ON_DEMAND``, for ``ON_DEMAND_DAYS`` days; and always
the newest copy of each store. Days and weeks that hold a copy are counted, not the calendar's:
a machine that was off for a month loses none by it. ``_prune`` runs only after a new checked
copy exists, so a copy is never removed before a newer one is there.

A copy holds what the store holds: the chats word for word, and the access data kept in
data.db (a channel's token, a Hive's password, an MCP server's settings). It is readable by the
owner only (folder 0700, files 0600) and stays on this machine. The settings' own files
(``config.json``, ``secrets.json``) are in no backup.

``restore`` writes a copy into a new file, checks it again and fills the search indexes. The
store in use is never touched here: the person puts a copy in its place in Settings, This app
(``core/store_restore``), through the recovery of ``core/data_safety`` at the next start.

Public: ``STORES``, ``LEFT_OUT``, ``databases_root``, ``Copy``, ``list_copies``, ``rows``,
``select_keep``, ``is_due``, ``daily``, ``copy_before``, ``damage``, ``damaged``, ``restore``,
``last_error``.
"""
from __future__ import annotations

import errno
import gzip
import logging
import os
import shutil
import re
import sqlite3
import time
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable, Optional
from urllib.parse import quote
from uuid import uuid4

from core import store_backup as sb

logger = logging.getLogger(__name__)

STORES: tuple[str, ...] = ("data.db", "ingestion.db")

KEEP_DAYS = 7
KEEP_WEEKS = 4
KEEP_ON_DEMAND = 3
ON_DEMAND_DAYS = 14
RETRY_S = 6 * 3600             # after a copy that failed: a damaged store is not read every hour
_CHUNK = 4 << 20
_ZEROS = 1 << 20


# ── what a copy leaves out ─────────────────────────────────────────────────

def _fill_message_index(conn: sqlite3.Connection, _workspace: Path) -> None:
    conn.execute("INSERT INTO messages_fts(messages_fts) VALUES('rebuild')")
    conn.commit()


def _fill_knowledge_index(conn: sqlite3.Connection, workspace: Path) -> None:
    """The entries of the Knowledge files from the files, as after every session, and the
    index over them and over the entries the copy kept (mounted folders, bound repositories)."""
    from core.knowledge_store import KnowledgeStore, sync_knowledge_index
    store = KnowledgeStore(conn)
    store.ensure_tables()
    conn.execute("INSERT INTO knowledge_fts(knowledge_fts) VALUES('rebuild')")
    conn.commit()
    sync_knowledge_index(store, workspace / "Knowledge")
    conn.commit()


@dataclass(frozen=True)
class LeftOut:
    """A table whose rows a copy does not hold. ``index``: an FTS5 table over another table's
    rows; ``keep``: SQL for the rows that are copied all the same; ``fill``: what fills it again
    after a restore (None: the entry before it does)."""
    table: str
    index: bool = False
    keep: str = ""
    fill: Optional[Callable[[sqlite3.Connection, Path], None]] = None


#: The one list. A table is on it only when ``fill`` fills it again after a restore and
#: tests/test_store_databases.py proves it; every other table is copied.
LEFT_OUT: dict[str, tuple[LeftOut, ...]] = {
    "data.db": (
        LeftOut("messages_fts", index=True, fill=_fill_message_index),
        LeftOut("knowledge_fts", index=True, fill=_fill_knowledge_index),
        # what a mounted folder or a bound repository gave is kept: its files may be on a disk
        # that is away, and nothing reads them again while its record says they were read
        LeftOut("knowledge_chunks",
                keep="substr(source_file,1,6)='mount:' OR substr(source_file,1,5)='bind:'"),
        LeftOut("knowledge_files", keep="0"),
    ),
}


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {str(r[0]) for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _left_out(conn: sqlite3.Connection, store: str) -> list[LeftOut]:
    there = _tables(conn)
    return [x for x in LEFT_OUT.get(store, ()) if x.table in there]


def _counts(conn: sqlite3.Connection, store: str) -> dict[str, int]:
    """The rows of every table a copy of *store* holds. A virtual table has none of its own
    (its rows are in tables beside it, counted like any other, but for an index left out)."""
    out = _left_out(conn, store)
    keeps = {x.table: x.keep for x in out if not x.index}
    index_parts = tuple(f"{x.table}_" for x in out if x.index)
    rows: dict[str, int] = {}
    for name, sql in conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table' ORDER BY name").fetchall():
        if str(sql or "").upper().startswith("CREATE VIRTUAL") or name.startswith("sqlite_stat") \
                or (index_parts and name.startswith(index_parts)):
            continue
        where = f" WHERE {keeps[name]}" if name in keeps else ""
        quoted = name.replace('"', '""')
        rows[name] = int(conn.execute(f'SELECT count(*) FROM "{quoted}"{where}').fetchone()[0])
    return rows


def _zero_free_pages(conn: sqlite3.Connection) -> None:
    """Zero the pages the store had already freed: they still hold what was deleted, which would
    then live on in every copy and take a fifth of it (measured: 452 MB, and 360 without). They are
    filled with zeros and freed again: VACUUM would need the disk space of one more store, and may
    number the rows of a table without an INTEGER PRIMARY KEY anew."""
    page = int(conn.execute("PRAGMA page_size").fetchone()[0])
    blobs = int(conn.execute("PRAGMA freelist_count").fetchone()[0]) * (page - 4) // _ZEROS
    if blobs:
        conn.execute("CREATE TABLE _zeros(b)")
        conn.executemany("INSERT INTO _zeros VALUES(zeroblob(?))", ((_ZEROS,) for _ in range(blobs)))
        conn.execute("DROP TABLE _zeros")


def _empty_left_out(conn: sqlite3.Connection, store: str) -> None:
    conn.execute("PRAGMA secure_delete=ON")        # zero what is freed: it compresses to nothing
    _zero_free_pages(conn)
    for x in _left_out(conn, store):
        if x.index:
            conn.execute(f"INSERT INTO {x.table}({x.table}) VALUES('delete-all')")
        else:
            conn.execute(f"DELETE FROM {x.table} WHERE NOT ({x.keep})")
    conn.commit()


# ── the copies there are ───────────────────────────────────────────────────

def databases_root(data_dir: Optional[Path] = None) -> Path:
    if data_dir is None:
        from config import get_app_data_dir
        data_dir = Path(get_app_data_dir())
    return Path(data_dir) / "backups" / "databases"


@dataclass(frozen=True)
class Copy:
    """One folder of copies made together. ``stores``: per store what the manifest says of it
    (``bytes``, ``raw_bytes``, ``rows``, ``sig``). ``why`` is empty for the daily one."""
    name: str
    path: Path
    time: datetime
    why: str
    stores: dict

    def file(self, store: str) -> Path:
        return self.path / f"{store}.gz"


def list_copies(root: Path) -> list[Copy]:
    """The checked copies, oldest first. One whose manifest or file cannot be read is not
    counted, and so never stands for another one."""
    out = []
    for s in sb.list_snapshots(root):
        if not s.complete:
            continue
        try:
            doc = sb.read_manifest(s.path)
            stores = {k: v for k, v in doc["stores"].items()
                      if (s.path / f"{k}.gz").stat().st_size == v["bytes"]}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            logger.warning("store_databases: copy %s cannot be read, not counted", s.name, exc_info=True)
            continue
        if stores:
            out.append(Copy(s.name, s.path, s.time, str(doc.get("why") or ""), stores))
    return out


def rows(root: Optional[Path] = None) -> list[dict]:
    """The copies as rows for ``list``: one per store and copy."""
    return [{"copy": c.name, "store": store, "size": v["bytes"], "why": c.why or "daily"}
            for c in list_copies(root or databases_root()) for store, v in c.stores.items()]


def _keep_of(copies: list[Copy], now: datetime) -> set[str]:
    newest_first = sorted(copies, key=lambda c: c.name, reverse=True)
    # dated after the clock (it was ahead, then put right): kept, and takes no other's place
    keep = {c.name for c in newest_first if sb._is_future(c, now)}
    current = [c for c in newest_first if c.name not in keep]
    if current:
        keep.add(current[0].name)
    days: dict = {}
    weeks: dict = {}
    for c in (c for c in current if not c.why):
        days.setdefault(c.time.date(), c)
        weeks.setdefault(tuple(c.time.isocalendar())[:2], c)
    kept_days = list(days.values())[:KEEP_DAYS]
    of_days = {tuple(c.time.isocalendar())[:2] for c in kept_days}
    keep |= {c.name for c in kept_days}
    keep |= {c.name for c in [c for week, c in weeks.items() if week not in of_days][:KEEP_WEEKS]}
    since = now - timedelta(days=ON_DEMAND_DAYS)
    keep |= {c.name for c in [c for c in current if c.why][:KEEP_ON_DEMAND] if c.time >= since}
    return keep


def select_keep(copies: Iterable[Copy], now: datetime) -> set[str]:
    """The names kept (module doc), decided for each store by itself: a folder stays while it
    holds a copy that any store keeps, so one that has long failed keeps its last good copy."""
    copies = list(copies)
    keep: set[str] = set()
    for store in {s for c in copies for s in c.stores}:
        keep |= _keep_of([c for c in copies if store in c.stores], now)
    return keep


def _prune(root: Path, now: datetime) -> list[str]:
    copies = list_copies(root)
    keep = select_keep(copies, now) | {c.name for c in copies[-1:]}
    # one that cannot be read is of no use to anyone: it goes once every store has a readable
    # copy newer than it by longer than any daily copy is kept
    newest = [_newest(copies, s, now) for s in _there(root.parent.parent, None)]
    old = min(c.time for c in newest) - timedelta(weeks=KEEP_WEEKS + 2) if newest and all(newest) else None
    unreadable = [s for s in sb.list_snapshots(root) if s.complete and old and s.time < old
                  and s.name not in {c.name for c in copies}]
    removed = []
    for c in [*copies, *unreadable]:
        if c.name in keep:
            continue
        try:
            sb._remove_snapshot(root, c.name)
            removed.append(c.name)
        except (OSError, ValueError):
            logger.warning("store_databases: not removed %s", c.name, exc_info=True)
    if removed:
        logger.info("store_databases: removed %s (newer copies are kept)", ", ".join(removed))
    return removed


# ── making one ─────────────────────────────────────────────────────────────

class NotCopied(Exception):
    """No checked copy of a store could be made. ``low_disk``: for want of space."""

    def __init__(self, why: str, low_disk: bool = False):
        super().__init__(why)
        self.low_disk = low_disk


def _sig(store: Path) -> list:
    """The store's file and its WAL, to tell whether anything was written since. An empty WAL
    is as good as none: a reader makes one."""
    st = os.stat(store)
    wal = sb._wal_sig(store)
    return [st.st_size, st.st_mtime_ns, *(wal if wal and wal[0] else (0, 0))]


def _ro(path: Path, immutable: bool = False) -> sqlite3.Connection:
    uri = "file:" + quote(str(path)) + "?mode=ro" + ("&immutable=1" if immutable else "")
    return sqlite3.connect(uri, uri=True, isolation_level=None, timeout=sb.DB_DEADLINE_S)


def _synced(path: Path) -> None:
    """On the disk, not only in its cache: the copies it stands for may go next."""
    fd = os.open(path, os.O_RDWR | getattr(os, "O_BINARY", 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _private(path: Path):
    """A new file only the owner can read, open for writing."""
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
                             0o600), "wb")


def _unpack(packed: Path, dest: Path) -> None:
    with gzip.open(packed, "rb") as src, _private(dest) as dst:
        shutil.copyfileobj(src, dst, _CHUNK)


#: What quick_check says that is no damage to what a store holds: a row written before its rule
#: was (or before ALTER TABLE added it), a search index that disagrees with itself (it is made
#: again from its table), a page nothing uses. The copy is as the store is, and refusing it for
#: one of these would leave no copy at all.
_NO_DAMAGE = re.compile(
    r"ok$|\*\*\* in database |(CHECK constraint failed|NULL value|NUMERIC value|TEXT value|non-\w+ value) in "
    r"|fts5: |malformed inverted index |(Tree \d+ )?[Pp]age \d+:? (is )?never used")


def damage(conn: sqlite3.Connection) -> list[str]:
    """What ``quick_check`` finds broken in the tables themselves; [] for a sound store. The one
    judge of a copy, and of a store the person wants back (``data_safety.check_recoverable``)."""
    return [line for r in conn.execute("PRAGMA quick_check(100000)")
            for line in str(r[0]).splitlines() if line.strip() and not _NO_DAMAGE.match(line)]


def damaged(source: Path) -> Optional[str]:
    """Why the store at *source* is itself damaged, else None: a copy of it can then never pass."""
    try:
        conn = _ro(source)
        try:
            said = damage(conn)
        finally:
            conn.close()
    except sqlite3.DatabaseError as exc:
        from core.data_safety import is_corruption_error
        return str(exc) if is_corruption_error(exc) else None
    return "; ".join(said[:3]) or None


def _check(path: Path, store: str, rows: dict[str, int]) -> None:
    """Raises ``NotCopied`` unless the database at *path* is sound and holds *rows*."""
    conn = _ro(path, immutable=True)
    try:
        said = damage(conn)
        there = _counts(conn, store)
    finally:
        conn.close()
    if said:
        raise NotCopied(f"the copy of {store} is damaged: {'; '.join(said[:3])}")
    if there != rows:
        differ = sorted(t for t in rows.keys() | there.keys() if rows.get(t) != there.get(t))
        raise NotCopied(f"the copy of {store} does not hold the rows of: {', '.join(differ[:5])}")


def _copy_store(source: Path, store: str, folder: Path) -> dict:
    """The checked ``<store>.gz`` in *folder* and what the manifest says of it."""
    raw, packed = folder / f"{store}.raw", folder / f"{store}.gz"
    sig = _sig(source)                             # before the read: a write since counts as one
    src = _ro(source)
    try:
        src.execute("BEGIN")
        counted = _counts(src, store)
        _private(raw).close()
        dst = sqlite3.connect(str(raw), isolation_level=None)
        try:
            src.backup(dst)
            # one self-contained file; nothing in this folder outlives a crash, so no journal
            for pragma in ("journal_mode=DELETE", "journal_mode=OFF", "synchronous=OFF"):
                dst.execute(f"PRAGMA {pragma}")
            _empty_left_out(dst, store)
        finally:
            dst.close()
    finally:
        src.close()
    raw_bytes = raw.stat().st_size
    with open(raw, "rb") as r, _private(packed) as f, gzip.GzipFile(
            filename="", mode="wb", fileobj=f, compresslevel=1, mtime=0) as z:
        shutil.copyfileobj(r, z, _CHUNK)
    raw.unlink()                                   # the check reads what a restore would read
    _unpack(packed, raw)
    try:
        _check(raw, store, counted)
    finally:
        raw.unlink()
    _synced(packed)
    return {"bytes": packed.stat().st_size, "raw_bytes": raw_bytes, "rows": counted, "sig": sig}


def _need(source: Path, last: Optional[Copy], store: str) -> int:
    """The most one copy takes while it is made: the store and its compressed copy side by
    side (as large as the last one and a half, or half the store when there is none yet: text
    and indexes take a quarter). One that takes more meets the full disk and is removed."""
    size = sum(f.stat().st_size for f in (source, Path(f"{source}-wal")) if f.exists())
    packed = last.stores[store]["bytes"] * 3 // 2 if last else size // 2
    return size + min(size, packed)


def _is_full(exc: BaseException) -> bool:
    return (isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC))
            or isinstance(exc, sqlite3.Error) and "disk is full" in str(exc))


def _why_not(exc: BaseException) -> NotCopied:
    if isinstance(exc, NotCopied):
        return exc
    full = _is_full(exc)
    return NotCopied(f"low disk: {exc}" if full else f"{type(exc).__name__}: {exc}", full)


@dataclass
class _Run:
    made: Optional[Copy] = None
    failed: dict = field(default_factory=dict)      # store -> NotCopied


def _newest(copies: list[Copy], store: str, now: datetime) -> Optional[Copy]:
    return next((c for c in reversed(copies) if store in c.stores and not sb._is_future(c, now)), None)


def _make(root: Path, stores: Iterable[str], why: str, now: datetime,
          min_free: Optional[int]) -> _Run:
    """One folder with a checked copy of each of *stores* that can be copied, then prune. Only
    with the lock held."""
    run, data_dir = _Run(), root.parent.parent
    while os.path.lexists(root / sb._ts(now)):     # two in one second
        now += timedelta(seconds=1)
    name = sb._ts(now)
    folder = root / (name + sb._PARTIAL_SUFFIX)
    folder.mkdir(mode=0o700)
    reserve = sb.MIN_FREE_BYTES if min_free is None else min_free
    copies, made = list_copies(root), {}
    try:
        for store in stores:
            started = time.monotonic()
            try:
                need = _need(data_dir / store, _newest(copies, store, now), store)
                free = shutil.disk_usage(root).free
                if free < need + reserve:
                    raise NotCopied(f"low disk: {free} bytes free, {need} to copy + {reserve} kept free",
                                    low_disk=True)
                made[store] = _copy_store(data_dir / store, store, folder)
            except (NotCopied, OSError, sqlite3.Error, EOFError, zlib.error) as exc:
                run.failed[store] = _why_not(exc)
                for part in folder.glob(f"{store}.*"):
                    part.unlink()
                logger.warning("store_databases: no copy of %s made (%s); the older ones stay",
                               store, run.failed[store])
                continue
            logger.info("store_databases: %s copied and checked: %d MB of %d MB, %.1f s%s", store,
                        made[store]["bytes"] >> 20, made[store]["raw_bytes"] >> 20,
                        time.monotonic() - started, f" ({why})" if why else "")
        if made:
            sb._write_json(folder / sb._MANIFEST, {
                "version": 1, "created": now.astimezone(timezone.utc).isoformat(), "why": why,
                "stores": made})
            sb._write_json(folder / sb._COMPLETE, {"checked": True})
            for f in (sb._MANIFEST, sb._COMPLETE):
                os.chmod(folder / f, 0o600)
                _synced(folder / f)
            sb._rename(folder, root / name)
            run.made = Copy(name, root / name, now, why, made)
    except OSError as exc:                         # its manifest could not be written
        logger.warning("store_databases: the copies made now cannot be kept", exc_info=True)
        run.failed.update({s: _why_not(exc) for s in made})
    finally:
        if folder.exists():
            try:
                sb._remove_snapshot(root, folder.name)
            except (OSError, ValueError):          # the next run removes it
                logger.warning("store_databases: %s not removed", folder.name, exc_info=True)
    if run.made:
        _prune(root, now)
    return run


def _note(root: Path, stores: Iterable[str], failed: dict, now: datetime) -> None:
    """How the last try for each store ended, for the person and for ``_due``."""
    doc = sb.last_run(root)
    doc.update({s: {"at": now.isoformat(), "error": None if s not in failed else
                    "low_disk" if failed[s].low_disk else "failed"} for s in stores})
    try:
        sb._write_json(root / sb._STATUS, doc)
    except OSError:
        logger.warning("store_databases: the last try could not be noted", exc_info=True)


def last_error(root: Path, store: str) -> Optional[str]:
    """Why the last try for *store* made no copy (``low_disk``, ``failed``), else None."""
    last = sb.last_run(root).get(store)
    return last.get("error") if isinstance(last, dict) else None


def _due(root: Path, store: str, copies: list[Copy], now: datetime) -> bool:
    """No daily copy of *store* yet on this UTC day, and it did not fail a moment ago (a want
    of space is looked at every hour: that costs nothing)."""
    if any(store in c.stores and not c.why and c.time.date() == now.date() for c in copies):
        return False
    last = sb.last_run(root).get(store)
    if isinstance(last, dict) and last.get("error") == "failed":
        try:
            since = (now - datetime.fromisoformat(last["at"])).total_seconds()
        except (KeyError, TypeError, ValueError):
            return True
        return not 0 <= since < RETRY_S
    return True


def _there(data_dir: Path, stores: Optional[Iterable[str]]) -> list[str]:
    return [s for s in (STORES if stores is None else stores)
            if (data_dir / s).is_file() and (data_dir / s).stat().st_size]


def is_due(data_dir: Optional[Path] = None, now: Optional[datetime] = None) -> bool:
    """Whether ``daily`` has anything to do: the schedule asks, since a snapshot of the files
    taken by hand puts off the hourly run."""
    root, now = databases_root(data_dir), now or datetime.now(timezone.utc)
    copies = list_copies(root)
    return any(_due(root, s, copies, now) for s in _there(root.parent.parent, None))


def daily(*, data_dir: Optional[Path] = None, now: Optional[datetime] = None,
          min_free: Optional[int] = None) -> _Run:
    """The day's copy of each store that has none yet; nothing to do otherwise. Another
    process making one now: the next hour looks again."""
    root = databases_root(data_dir)
    now = now or datetime.now(timezone.utc)
    if not _there(root.parent.parent, None):
        return _Run()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with sb._StoresLock(root) as got:
        if not got:
            return _Run()
        sb._discard_stale_partials(root)
        copies = list_copies(root)
        due = [s for s in _there(root.parent.parent, None) if _due(root, s, copies, now)]
        if not due:
            return _Run()
        run = _make(root, due, "", now, min_free)
        _note(root, due, run.failed, now)
    return run


def copy_before(why: str, *, stores: Optional[Iterable[str]] = None, data_dir: Optional[Path] = None,
                now: Optional[datetime] = None, min_free: Optional[int] = None,
                wait_s: float = sb.TAKE_WAIT_S) -> dict:
    """``store_backup.take``'s part: per store ``{copy, path, reused, rows}``. Raises
    ``store_backup.NotTaken`` unless there is a checked copy of each as it is now."""
    root = databases_root(data_dir)
    now = now or datetime.now(timezone.utc)
    data_dir = root.parent.parent
    wanted = _there(data_dir, stores)
    if not wanted:
        return {}
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    out: dict = {}
    with sb._StoresLock(root, wait_s) as got:
        if not got:
            raise sb.NotTaken(f"another copy has been running for more than {wait_s:.0f} s")
        sb._discard_stale_partials(root)
        copies = list_copies(root)
        for store in wanted:
            last = _newest(copies, store, now)
            # Windows writes a file's time only when it is closed: there it proves nothing
            if last and os.name != "nt" and last.stores[store].get("sig") == _sig(data_dir / store):
                out[store] = _taken(last, store, reused=True)
        changed = [s for s in wanted if s not in out]
        if changed:
            run = _make(root, changed, " ".join(why.split())[:200] or "a change", now, min_free)
            _note(root, changed, run.failed, now)
            if run.failed:
                # a file that is wrong, not a want of space or a lock: worth asking why
                raise sb.NotTaken("; ".join(f"no copy of {s}: {e}" for s, e in run.failed.items()),
                                  bad_copy=any(not e.low_disk and "locked" not in str(e)
                                               for e in run.failed.values()))
            out.update({s: _taken(run.made, s, reused=False) for s in changed})
    return out


def _taken(c: Copy, store: str, reused: bool) -> dict:
    return {"copy": c.name, "path": str(c.file(store)), "reused": reused,
            "rows": sum(c.stores[store]["rows"].values())}


# ── back again ─────────────────────────────────────────────────────────────

def restore(copy: str, store: str, dest: Optional[Path] = None, *, root: Optional[Path] = None,
            workspace: Optional[Path] = None, min_free: Optional[int] = None) -> dict:
    """*store* from *copy* as a complete database in the new file *dest* (default: in
    ``backups/``, where what is put by hand is removed after 30 days), checked, with its search
    indexes filled. Never writes over anything, never beside another store's WAL (SQLite would
    replay it into this one), and never as the store in use. Leaves *min_free* bytes on the disk
    (default: ``store_backup.MIN_FREE_BYTES``). Returns ``{restored, from, rows}``."""
    root = root or databases_root()
    workspace = workspace or sb.workspace_root()
    c = next((c for c in list_copies(root) if c.name == copy and store in c.stores), None)
    if c is None:
        raise ValueError(f"no checked copy of {store} named {copy!r}")
    dest = dest or root.parent / f"restored-{copy}-{store}"
    data_dir = root.parent.parent
    if dest.name in STORES and dest.parent.resolve() == data_dir.resolve():
        raise ValueError(f"{dest} is the store in use: the person goes back to a copy in "
                         "Settings > This app; name another file with --to")
    for f in (dest, *(Path(f"{dest}{x}") for x in sb.SQLITE_SIDECARS)):
        if os.path.lexists(f):
            raise ValueError(f"{f} is there already; name another file with --to")
    if sb._under(dest.parent, root) or sb._under(dest.parent, root.parent / "stores"):
        raise ValueError("the destination is inside the backups")
    dest.parent.mkdir(parents=True, exist_ok=True)
    held = c.stores[store]
    free = shutil.disk_usage(dest.parent).free
    reserve = sb.MIN_FREE_BYTES if min_free is None else min_free
    if free < held["raw_bytes"] + reserve:
        raise OSError(errno.ENOSPC, f"{free} bytes free, {held['raw_bytes']} to write + {reserve} kept free")
    temp = dest.with_name(f"{dest.name}.restoring-{uuid4().hex[:6]}")
    try:
        _unpack(c.file(store), temp)
        try:
            _check(temp, store, held["rows"])
        except NotCopied as exc:
            raise ValueError(str(exc)) from None
        conn = sqlite3.connect(str(temp))
        try:
            for x in _left_out(conn, store):
                if x.fill:
                    x.fill(conn, workspace)
        finally:
            conn.close()
        _publish(temp, dest)
    except BaseException:
        _forget(temp)
        raise
    return {"restored": str(dest), "from": copy, "rows": sum(held["rows"].values())}


def _publish(temp: Path, dest: Path) -> None:
    """*temp* as *dest*, which must still not exist: a rename would replace what came meanwhile."""
    try:
        os.link(temp, dest)
        temp.unlink()
    except FileExistsError:
        raise ValueError(f"{dest} appeared meanwhile; name another file with --to") from None
    except OSError:                                # a file system without hard links
        if os.path.lexists(dest):
            raise ValueError(f"{dest} appeared meanwhile; name another file with --to") from None
        sb._rename(temp, dest)


def _forget(temp: Path) -> None:
    """Removes a restore's own unfinished file."""
    for f in (temp, *(Path(f"{temp}{x}") for x in sb.SQLITE_SIDECARS)):
        f.unlink(missing_ok=True)
