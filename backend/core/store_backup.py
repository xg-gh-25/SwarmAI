"""The one owner of every backup on this machine: hourly snapshots of the workspace's
irreplaceable files (this module), daily checked copies of the databases
(``core/store_databases``), and the folder both live in (``core/store_backup_folder``).

``take`` (``python -m core.store_backup take --why "<words>"``) makes both now, before a risky
change: the one way for an agent and for product code, so nobody makes a copy of a store by
hand. Design: ``docs/design/2026-12-30-one-backup-system.md``.

Why: a deletion or overwrite that was approved by mistake must still be recoverable,
without relying on any gate having judged it right. The snapshots stay on this machine;
the remote backup (``core/backup_manager.py``, push to GitHub) is a separate, opt-in thing
this module never touches.

What is copied: ``SOURCES`` under the workspace root (``config.get_swarmws()``), into
``<app data dir>/backups/stores/<UTC time>/`` (``config.get_app_data_dir()``, so
``~/.swarm-ai`` on every platform). The files chats point to (``<app data dir>/attachments``,
``core/message_attachments``) are in it too, as ``chat-attachments``.

One snapshot (``take_snapshot``):

1. Walk the sources without following symbolic links (a link is recorded as a link with
   its target) and without entering the directories ``SKIP_RULES`` names.
2. Compare each file's size and mtime with the newest COMPLETE snapshot's manifest: an
   unchanged file is a hard link to that snapshot's copy, a changed one a new copy (a
   file system without hard links gets a copy). An SQLite database is written with the
   sqlite3 backup API, never copied as bytes; its ``-wal`` / ``-shm`` / ``-journal``
   sidecars are not copied (the backup is a self-contained database).
3. A file changed while it was being copied is copied again; one that keeps changing,
   one that cannot be read (or, on Windows, is an online-only cloud placeholder), or a
   database the backup API cannot read in time, is left out and named in the manifest's
   ``not_captured`` (logged at WARNING), so a completed snapshot never holds a torn copy. A file deleted
   during the walk is simply not in the snapshot.
4. Verify: the snapshot's tree holds exactly the manifest's entries, every file has the
   recorded size, every link its target, every database opens. Only then is ``COMPLETE``
   written and the ``<ts>.partial`` directory renamed to ``<ts>``. A failed snapshot is
   discarded; one left by a crash is discarded by the next run.
5. Prune (``prune``): keep the newest ``KEEP_HOURLY`` complete snapshots plus the last
   complete snapshot of each of the newest ``KEEP_DAILY`` UTC days. Incomplete snapshots
   are never counted and never pruned here; a snapshot dated after the clock (a clock
   that was ahead, then corrected) is kept but holds no hourly slot. A directory is
   removed only through ``_removable_snapshot_dir`` (a direct child of a directory named
   ``backups/stores``, named like a snapshot, not a link), renamed to ``<ts>.deleting``
   first so a removal cut short never looks complete.

Schedule: ``run_loop`` is started from the backend lifespan (``main.py``) in every
backend form that owns ``backend.json`` (macOS daemon, Windows / Linux desktop child
process, Hive under systemd, dev), not from the job scheduler, which runs only in daemon
and Hive mode. ``should_run`` leaves out the Elastic Workers microVM (a one-task copy of
the workspace whose results come back as commits, on a disk sized for the task). The
snapshot runs in its own thread, never on the event loop; while one is still running
the next is skipped (a WARNING once it has run for two intervals). A database held
locked is given up after ``DB_DEADLINE_S``, so one lock cannot stop every later snapshot.
A file lock in the stores directory keeps a second process (the CLI ``run`` command) from
writing at the same time. Problems that leave the person less protected are logged at
WARNING: a skipped run for low disk, files not captured, a discarded unfinished
snapshot, hard links not working, no complete snapshot for ``STALE_WARN_S``. After the
snapshot the same thread, at a lower priority, makes the day's copy of the databases
(``store_databases.daily``) and looks after the folder (``store_backup_folder``).

Restore (CLI): ``python -m core.store_backup list [<path>]`` lists the snapshots, or the
versions of one workspace path across them; ``restore <snapshot> <path> [--to <dest>]``
writes a version back: it is copied next to the destination first, then whatever exists
there is renamed to ``<name>.before-restore-<ts>`` (never overwritten) and the copy put in
its place, so a restore that fails part way changes nothing. A database is asked for by its
name (``restore <copy> data.db``) and is written into a new file. The person does the same in
Settings, This app (``core/store_restore``, routes ``/api/system/store-backup``).
"""
from __future__ import annotations

import argparse
import asyncio
import errno
import json
import logging
import os
import re
import shutil
import sqlite3
import stat
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable, Optional
from urllib.parse import quote

from core.bots import plugins

logger = logging.getLogger(__name__)

#: The workspace stores that are backed up, relative to the workspace root.
SOURCES: tuple[str, ...] = (
    ".context", "Projects", "Knowledge/Library", "Knowledge/Internal", "Knowledge/Personal",
    *(f"Knowledge/{name}" for name in (
        "Notes", "Designs", "Reports", "DailyActivity", "Learned", "Meetings", "Handoffs",
        "Archives", "JobResults", "Mockups")),
    "Attachments", *plugins.private_dirs())

#: What a disk with too little room for all of them still gets a backup of.
FIRST_SOURCES: tuple[str, ...] = (".context", "Projects", "Knowledge/Library", "Knowledge/Internal",
                                  "Knowledge/Personal", *plugins.private_dirs())

#: The files the chats in data.db point to, by content (``core/message_attachments``). They are
#: beside the database, not in the workspace, and a snapshot holds them under this name: on a
#: file system that ignores case "attachments" would be the workspace's own "Attachments".
CHAT_FILES = "chat-attachments"

#: Large and made by SwarmAI (decks, videos): left out on purpose, and said wherever the
#: backups are described (Settings, the docs), so that nobody counts on them.
PRODUCED_MEDIA: tuple[str, ...] = ("Knowledge/Pollinate", "Services/motion-video")

#: Directory names never entered: version-control internals and rebuildable trees.
SKIP_DIR_NAMES: frozenset[str] = frozenset({
    ".git", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", ".tox", ".hypothesis",
})

#: Folders never entered, by their path in the workspace: the temporary ones in a Bot plugin's
#: private folder (core/bots/plugins; ``*`` stands for one name).
SKIP_PATHS = re.compile("|".join(re.escape(d).replace(r"\*", "[^/]+") for d in plugins.temporary_dirs()) or r"(?!)")

#: SQLite sidecar suffixes: not copied next to a database the backup API wrote.
SQLITE_SIDECARS: tuple[str, ...] = ("-wal", "-shm", "-journal")

#: The skip list, as one table to check against (``list --skips`` prints it).
SKIP_RULES: tuple[tuple[str, str], ...] = (
    ("directory named " + ", ".join(sorted(SKIP_DIR_NAMES)),
     "version-control internals and rebuildable trees (dependencies, caches)"),
    ("the temporary folders of the Bots (" + ", ".join(plugins.temporary_dirs()) + ")",
     "removed by the Bot when what made them ends"),
    ("directory inside the bindings mirror (<app data dir>/bindings)",
     "the bind-managed clones of bound repos, restorable from their remotes"),
    ("the folders " + " and ".join(PRODUCED_MEDIA),
     "produced decks and videos: large, and named as not covered"),
    ("the snapshot store itself (<app data dir>/backups/stores)",
     "never back up the backups"),
    ("SQLite sidecar (" + ", ".join(SQLITE_SIDECARS) + ") next to an SQLite database",
     "the backup API writes a self-contained database"),
    ("symbolic link or junction target (below the top of a store)",
     "a link is recorded as a link; its target is never followed"),
    ("socket, FIFO, device", "not a file"),
)

KEEP_HOURLY = 24
KEEP_DAILY = 14
INTERVAL_S = 3600
FIRST_DELAY_S = 300            # after start: let the backend settle, keep short test lifespans out
#: left free on the backup disk after the copies. A fixed amount, not a share of the disk:
#: the reserve exists so a snapshot never fills the disk, and a share of a large disk
#: (5% of 460 GB is 24.7 GB) stopped every snapshot for a 115 MB copy with 11 GB free.
MIN_FREE_BYTES = 2 << 30
COPY_ATTEMPTS = 3
DB_DEADLINE_S = 60.0           # a database still locked after this is not captured this time
FUTURE_TOLERANCE_S = 3600      # a snapshot dated further ahead of the clock is "in the future"
STALE_WARN_S = 24 * 3600       # no complete snapshot for this long: WARNING each tick
EPHEMERAL_CARRIER = "agentcore"

_TS_FORMAT = "%Y%m%dT%H%M%SZ"
_TS_RE = re.compile(r"^\d{8}T\d{6}Z$")
_PARTIAL_SUFFIX = ".partial"
_DELETING_SUFFIX = ".deleting"
_SUFFIXES = (_PARTIAL_SUFFIX, _DELETING_SUFFIX)
_SQLITE_MAGIC = b"SQLite format 3\x00"
_COMPLETE = "COMPLETE"
_MANIFEST = "manifest.json"
_DATA = "data"
_LOCK = ".lock"
_STATUS = ".last-run.json"


# ── locations ───────────────────────────────────────────────────────────────

def stores_root() -> Path:
    """``<app data dir>/backups/stores``, resolved at call time."""
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / "backups" / "stores"


def workspace_root() -> Path:
    from config import get_swarmws
    return Path(get_swarmws())


def _in(rel: str, sources: Iterable[str]) -> bool:
    return any(rel == s or rel.startswith(s + "/") for s in sources)


def _places(root: Path) -> dict[str, Path]:
    """The sources that are not in the workspace, by their name in a snapshot. *root* is
    ``<app data dir>/backups/stores``, so the data dir is the one these snapshots are of."""
    return {CHAT_FILES: root.parent.parent / "attachments"}


def live_path(root: Path, workspace: Path, rel: str) -> Path:
    """Where the file a snapshot in *root* holds as *rel* lives."""
    for name, place in _places(root).items():
        if rel == name or rel.startswith(name + "/"):
            return place / rel[len(name) + 1:] if rel != name else place
    return workspace / rel


def bindings_root() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / "bindings"


def _ts(now: datetime) -> str:
    return now.astimezone(timezone.utc).strftime(_TS_FORMAT)


def _base_name(name: str) -> str:
    for suffix in _SUFFIXES:
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return name


def _parse_ts(name: str) -> Optional[datetime]:
    name = _base_name(name)
    if not _TS_RE.fullmatch(name):
        return None
    return datetime.strptime(name, _TS_FORMAT).replace(tzinfo=timezone.utc)


# ── listing snapshots ──────────────────────────────────────────────────────

@dataclass(frozen=True)
class Snapshot:
    name: str
    path: Path
    time: datetime
    complete: bool


def list_snapshots(root: Path) -> list[Snapshot]:
    """Every snapshot directory under *root*, oldest first, complete or not.

    Complete: named ``<ts>`` (no ``.partial`` / ``.deleting`` suffix), a real directory,
    with its manifest and its ``COMPLETE`` marker. Everything else that is named like a
    snapshot is incomplete.
    """
    out: list[Snapshot] = []
    try:
        names = os.listdir(root)
    except FileNotFoundError:
        return out
    for name in names:
        when = _parse_ts(name)
        if when is None:
            continue
        path = root / name
        complete = (_base_name(name) == name
                    and not path.is_symlink() and path.is_dir()
                    and (path / _COMPLETE).is_file() and (path / _MANIFEST).is_file())
        out.append(Snapshot(name, path, when, complete))
    out.sort(key=lambda s: (s.time, s.name))
    return out


def read_manifest(snap_dir: Path) -> dict:
    return json.loads((snap_dir / _MANIFEST).read_text(encoding="utf-8"))


def data_dir(snap: Snapshot) -> Path:
    """Where a snapshot's copies are: the workspace's own layout below it."""
    return snap.path / _DATA


def last_run(root: Path) -> dict:
    """What the last run wrote about itself (``take_snapshot``: ``at``, ``status``,
    ``reason``, ...); empty when none ran or it cannot be read."""
    try:
        doc = json.loads((root / _STATUS).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        logger.warning("store_backup: %s unreadable", root / _STATUS, exc_info=True)
        return {}
    return doc if isinstance(doc, dict) else {}


def _dedup_base(root: Path) -> tuple[Optional[Snapshot], dict]:
    """The newest complete snapshot whose manifest reads, and its entries: the one new
    copies are compared with. An unreadable manifest is skipped (WARNING), never fatal."""
    for s in reversed([s for s in list_snapshots(root) if s.complete]):
        try:
            return s, read_manifest(s.path)["entries"]
        except (OSError, ValueError, KeyError, TypeError):
            logger.warning("store_backup: manifest of %s unreadable, not used to compare",
                           s.name, exc_info=True)
    return None, {}


def _is_future(s: Snapshot, now: datetime) -> bool:
    return (s.time - now).total_seconds() > FUTURE_TOLERANCE_S


# ── retention ──────────────────────────────────────────────────────────────

def select_keep(snapshots: Iterable[Snapshot], now: datetime) -> set[str]:
    """Names kept: the newest ``KEEP_HOURLY`` complete snapshots plus the last complete
    snapshot of each of the newest ``KEEP_DAILY`` UTC days up to *now*. Only complete
    snapshots are passed in by ``prune``; this function trusts that. A snapshot dated
    after *now* (beyond ``FUTURE_TOLERANCE_S``) is kept and takes no hourly slot: it was
    taken while the clock was ahead, and the snapshots after the correction must not be
    pushed out by it."""
    snaps = sorted(snapshots, key=lambda s: (s.time, s.name), reverse=True)
    future = {s.name for s in snaps if _is_future(s, now)}
    snaps = [s for s in snaps if s.name not in future]
    keep = future | {s.name for s in snaps[:KEEP_HOURLY]}
    today = now.astimezone(timezone.utc).date()
    first_day = today - timedelta(days=KEEP_DAILY - 1)
    seen_days: set = set()
    for s in snaps:                       # newest first: the first seen is the day's last
        day = s.time.date()
        if first_day <= day <= today and day not in seen_days:
            seen_days.add(day)
            keep.add(s.name)
    return keep


def _removable_snapshot_dir(root: Path, name: str) -> Path:
    """The path of snapshot *name* under *root*, or ValueError when removing it could
    touch anything but a snapshot: *root* must be a directory named ``backups/stores`` (or
    ``backups/databases``, whose copies are named and removed the same way), *name* a
    snapshot name, the entry a real directory directly inside *root*."""
    if root.name not in ("stores", "databases") or root.parent.name != "backups":
        raise ValueError(f"not a backups/stores or backups/databases directory: {root}")
    if _parse_ts(name) is None or "/" in name or "\\" in name:
        raise ValueError(f"not a snapshot name: {name!r}")
    path = root / name
    if path.is_symlink() or not path.is_dir():
        raise ValueError(f"not a snapshot directory: {path}")
    if path.resolve().parent != root.resolve():
        raise ValueError(f"not directly inside {root}: {path}")
    return path


def _rmtree(path: Path) -> None:
    def _retry(func, p, _exc):            # a read-only file (Windows): make it writable, retry
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except OSError:
            logger.warning("store_backup: could not remove %s", p, exc_info=True)
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_retry)
    else:
        shutil.rmtree(path, onerror=_retry)


def _rename(src: Path, dst: Path, attempts: int = 5) -> None:
    """os.rename, retried briefly: on Windows a scanner holding a just-written file open
    makes a directory rename fail for a moment."""
    for i in range(attempts):
        try:
            os.rename(src, dst)
            return
        except PermissionError:
            if i == attempts - 1:
                raise
            time.sleep(0.2 * (i + 1))


def _remove_snapshot(root: Path, name: str) -> None:
    """Remove one snapshot directory: renamed to ``<ts>.deleting`` first (so a removal cut
    short is never taken for a complete snapshot), then deleted."""
    path = _removable_snapshot_dir(root, name)
    if not name.endswith(_DELETING_SUFFIX):
        doomed = root / (_base_name(name) + _DELETING_SUFFIX)
        if os.path.lexists(doomed):
            _rmtree(_removable_snapshot_dir(root, doomed.name))
        _rename(path, doomed)
        path = doomed
    _rmtree(path)


def prune(root: Path, now: datetime) -> list[str]:
    """Remove the complete snapshots ``select_keep`` does not keep; return their names."""
    complete = [s for s in list_snapshots(root) if s.complete]
    keep = select_keep(complete, now)
    removed: list[str] = []
    for s in complete:
        if s.name in keep:
            continue
        try:
            _remove_snapshot(root, s.name)
            removed.append(s.name)
        except (OSError, ValueError):
            logger.warning("store_backup: not pruned %s", s.name, exc_info=True)
    return removed


def _discard_stale_partials(root: Path) -> None:
    """Remove ``<ts>.partial`` (a snapshot cut short, e.g. the process was stopped) and
    ``<ts>.deleting`` directories: only called with the stores lock held, so none of them
    is being written."""
    for s in list_snapshots(root):
        if s.name != _base_name(s.name):
            try:
                _remove_snapshot(root, s.name)
            except (OSError, ValueError):
                logger.warning("store_backup: stale partial not removed %s", s.name, exc_info=True)
                continue
            if s.name.endswith(_PARTIAL_SUFFIX):
                logger.warning("store_backup: discarded unfinished snapshot %s (the run "
                               "that wrote it was stopped before it completed)", s.name)


# ── walking the sources ────────────────────────────────────────────────────

@dataclass
class _Walk:
    entries: dict = field(default_factory=dict)     # rel -> {"t": "file"|"link"|"dir", ...}
    skipped: dict = field(default_factory=dict)     # rule -> count
    not_captured: dict = field(default_factory=dict)   # rel -> why (seen, not readable)


def _is_sqlite(path: Path) -> bool:
    try:
        with open(path, "rb") as fh:
            return fh.read(16) == _SQLITE_MAGIC
    except OSError:
        return False


def _sidecar_base(name: str) -> Optional[str]:
    for suffix in SQLITE_SIDECARS:
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return None


def _sig(st: os.stat_result) -> list:
    return [st.st_size, st.st_mtime_ns]


def _under(path: Path, root: Path) -> bool:
    try:
        return path.resolve().is_relative_to(root.resolve())
    except OSError:
        return False


_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
_NAME_SURROGATE = 0x20000000   # reparse tag bit: the point names another path (a link)
_WINDOWS = os.name == "nt"
_ONLINE_ONLY = 0x00400000 | 0x00040000   # FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS | _ON_OPEN


def _windows_kind(st) -> Optional[str]:
    """On Windows: "link" for a reparse point whose tag names another path (symlink,
    junction and every other name-surrogate tag; a junction is not a symlink to
    ``DirEntry.is_symlink`` and must not be followed either; a reparse point whose tag
    cannot be read counts as a link too), "online-only" for a cloud placeholder whose
    content is not on this disk (reading it would download it), else None. Other reparse
    points (deduplicated files, ...) are ordinary files here."""
    attrs = getattr(st, "st_file_attributes", 0)
    if attrs & _REPARSE_POINT:
        tag = getattr(st, "st_reparse_tag", 0)
        if not tag or tag & _NAME_SURROGATE:
            return "link"
    if attrs & _ONLINE_ONLY:
        return "online-only"
    return None


def _is_link_entry(e) -> bool:
    if e.is_symlink():
        return True
    if _WINDOWS:
        try:
            return _windows_kind(e.stat(follow_symlinks=False)) == "link"
        except OSError:
            return False
    return False


def is_link(path: Path) -> bool:
    """A symbolic link, or a junction (Windows), which ``is_symlink`` does not count."""
    is_junction = getattr(os.path, "isjunction", None)
    return path.is_symlink() or bool(is_junction and is_junction(path))


def _excluded(real: Path, excluded: list[tuple[Path, str]]) -> Optional[str]:
    for root, rule in excluded:
        if real == root or real.is_relative_to(root):
            return rule
    return None


def walk_sources(workspace: Path, sources: Iterable[str] = SOURCES,
                 bindings: Optional[Path] = None, store: Optional[Path] = None,
                 places: Optional[dict[str, Path]] = None) -> _Walk:
    """List the sources (each below *workspace*, or where *places* says). The top of a store is followed when it is itself a link (the
    store moved to another disk); below it no link is followed. *bindings* and *store*
    (the snapshot store) are left out wherever they turn up."""
    walk = _Walk()

    def _skip(rule: str) -> None:
        walk.skipped[rule] = walk.skipped.get(rule, 0) + 1

    for src in sources:
        top = (places or {}).get(src) or workspace / src
        if not top.is_dir():
            continue
        try:
            top_real = top.resolve()
        except OSError:
            continue
        # only the excluded trees that can lie inside this store, resolved once: below
        # the top nothing is followed, so a directory's real path is top_real / rel
        excluded = []
        for root, rule in ((store, "snapshot store"), (bindings, "bindings mirror")):
            if root is None:
                continue
            try:
                r = root.resolve()
            except OSError:
                continue
            if r == top_real or r.is_relative_to(top_real) or top_real.is_relative_to(r):
                excluded.append((r, rule))
        rule = _excluded(top_real, excluded)
        if rule:
            _skip(rule)
            continue
        walk.entries[src] = {"t": "dir"}
        stack = [(top, src, top_real)]
        while stack:
            d, rel_d, real_d = stack.pop()
            try:
                with os.scandir(d) as it:
                    items = list(it)
            except FileNotFoundError:         # removed during the walk
                continue
            except OSError as exc:            # unreadable: named, not kept as an empty dir
                walk.entries.pop(rel_d, None)
                walk.not_captured[rel_d] = f"unreadable directory: {exc}"
                continue
            by_name = {e.name: e for e in items}
            dbs: dict[str, bool] = {}
            for e in items:
                rel = f"{rel_d}/{e.name}"
                try:
                    if _is_link_entry(e):
                        walk.entries[rel] = {"t": "link", "target": os.readlink(e.path)}
                    elif e.is_dir(follow_symlinks=False):
                        real = real_d / e.name
                        rule = _excluded(real, excluded) if excluded else None
                        if e.name in SKIP_DIR_NAMES:
                            _skip(e.name)
                        elif SKIP_PATHS.fullmatch(rel):
                            _skip("a Bot's temporary folder")
                        elif rule:
                            _skip(rule)
                        else:
                            walk.entries[rel] = {"t": "dir"}
                            stack.append((Path(e.path), rel, real))
                    elif e.is_file(follow_symlinks=False):
                        if _WINDOWS and _windows_kind(
                                e.stat(follow_symlinks=False)) == "online-only":
                            walk.not_captured[rel] = "online-only file, not on this disk"
                            continue
                        base = _sidecar_base(e.name)
                        if base is not None and base in by_name:
                            if base not in dbs:
                                b = by_name[base]
                                dbs[base] = (b.is_file(follow_symlinks=False)
                                             and _is_sqlite(Path(b.path)))
                            if dbs[base]:
                                _skip("sqlite sidecar")
                                continue
                        st = e.stat(follow_symlinks=False)
                        walk.entries[rel] = {"t": "file", "sig": _sig(st)}
                    else:
                        _skip("special file")
                except FileNotFoundError:     # vanished between listing and stat
                    continue
                except OSError as exc:        # seen but unreadable: named, never fatal
                    walk.not_captured[rel] = f"unreadable: {exc}"
    return walk


# ── writing one snapshot ───────────────────────────────────────────────────

@dataclass
class Result:
    status: str                    # "complete" | "skipped" | "failed"
    snapshot: Optional[str] = None
    reason: str = ""
    copied: int = 0
    linked: int = 0
    copied_bytes: int = 0
    not_captured: dict = field(default_factory=dict)
    pruned: list = field(default_factory=list)
    seconds: float = 0.0

    def as_dict(self) -> dict:
        return dict(self.__dict__)


def _wal_sig(src: Path) -> Optional[list]:
    try:
        return _sig(os.stat(f"{src}-wal"))
    except OSError:
        return None


_SQLITE_WAITING = (getattr(sqlite3, "SQLITE_BUSY", 5), getattr(sqlite3, "SQLITE_LOCKED", 6))


class _DatabaseBusy(Exception):
    """The source database stayed locked past ``DB_DEADLINE_S``."""


def _sqlite_backup(src: Path, dst: Path) -> None:
    """The sqlite3 backup API into *dst*, given up after ``DB_DEADLINE_S``: the API itself
    retries a locked source for as long as the lock lasts. The copy is one consistent
    state of the database, however much it is written meanwhile."""
    deadline = time.monotonic() + DB_DEADLINE_S

    def _progress(status, _remaining, _total):
        # called after every step, the last (done) one too: only a step that is still
        # waiting on a lock past the deadline gives up; a long unlocked copy finishes
        if status in _SQLITE_WAITING and time.monotonic() > deadline:
            raise _DatabaseBusy(f"database locked for more than {DB_DEADLINE_S:.0f} s")

    uri = "file:" + quote(str(src)) + "?mode=ro"
    s = sqlite3.connect(uri, uri=True, timeout=min(10.0, max(1.0, DB_DEADLINE_S)))
    try:
        d = sqlite3.connect(str(dst))
        try:
            s.backup(d, progress=_progress)
            # a self-contained file: opening the snapshot creates no -wal / -shm next to it
            d.execute("PRAGMA journal_mode=DELETE")
        finally:
            d.close()
    finally:
        s.close()


def _copy_file(src: Path, dst: Path) -> None:
    """One byte copy keeping mtime and mode (a seam the tests use to change a source)."""
    shutil.copy2(src, dst, follow_symlinks=False)


def _same_in_previous(prev_entries: dict, rel: str, entry: dict) -> bool:
    old = prev_entries.get(rel)
    return (old is not None and old.get("t") == entry["t"]
            and old.get("sig") == entry.get("sig") and old.get("wal") == entry.get("wal"))


def _try_link(prev_file: Path, dst: Path, size: Optional[int]) -> bool:
    """Hard-link the previous snapshot's copy; *size* None for a database (the backup
    API's output need not have the source's size)."""
    try:
        st = os.lstat(prev_file)
        if not stat.S_ISREG(st.st_mode) or (size is not None and st.st_size != size):
            return False
        os.link(prev_file, dst)
        return True
    except OSError:                       # no hard links on this file system, or gone
        return False


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except PermissionError:               # a read-only copy (Windows): make it writable
        os.chmod(path, stat.S_IWRITE)
        path.unlink()


def _capture(src: Path, dst: Path, entry: dict) -> Optional[str]:
    """Copy *src* to *dst*: a byte copy taken again until the source stayed the same
    through it, or the backup API for a database (its copy is consistent by itself; it
    is recorded with the signature read before it, so a write during the backup makes
    the next run copy it again). Returns None when captured (entry updated to the
    captured version), "vanished" or a not-captured reason. A full disk raises: that
    fails the snapshot instead of leaving files out of it."""
    last = "not captured"
    for _ in range(COPY_ATTEMPTS):
        try:
            before = os.lstat(src)
            is_db = before.st_size >= 512 and _is_sqlite(src)
            wal = _wal_sig(src) if is_db else None
            if os.path.lexists(dst):
                _unlink(dst)
            if is_db:
                _sqlite_backup(src, dst)
                os.chmod(dst, stat.S_IMODE(before.st_mode))
                entry.update(t="sqlite", sig=_sig(before), wal=wal)
                return None
            _copy_file(src, dst)
            after = os.lstat(src)
        except FileNotFoundError:
            return "vanished"
        except _DatabaseBusy as exc:
            last = str(exc)
            break                         # a lock that outlived the deadline: not again now
        except sqlite3.Error as exc:
            last = f"sqlite backup failed: {exc}"
            continue
        except OSError as exc:
            if exc.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)):
                raise
            last = f"unreadable: {exc}"
            continue
        if _sig(after) != _sig(before):
            last = "changed while copying"
            continue
        if os.lstat(dst).st_size != after.st_size:
            last = "copy size differs"
            continue
        entry["sig"] = _sig(after)
        return None
    try:
        if os.path.lexists(dst):
            _unlink(dst)
    except OSError:
        pass
    return last


def verify_snapshot(snap_dir: Path, manifest: dict) -> list[str]:
    """Problems with the snapshot's tree against its manifest; [] when usable."""
    problems: list[str] = []
    data = snap_dir / _DATA
    entries = manifest["entries"]
    expected = {rel for rel, e in entries.items() if e.get("materialized", True)}
    # the directories above a nested source (``Knowledge`` for ``Knowledge/Library``)
    ancestors = {"/".join(src.split("/")[:i]) for src in manifest.get("sources", [])
                 for i in range(1, src.count("/") + 1)}
    found: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(data, followlinks=False):
        rel_dir = Path(dirpath).relative_to(data).as_posix()
        for n in dirnames + filenames:
            found.add(n if rel_dir == "." else f"{rel_dir}/{n}")
    for rel in sorted(expected - found):
        problems.append(f"missing: {rel}")
    for rel in sorted(found - expected - ancestors):
        problems.append(f"unexpected: {rel}")
    counts = manifest.get("counts") or {}
    if counts and counts.get("walked") != (len(entries) + counts.get("not_captured", 0)
                                           + counts.get("vanished", 0)):
        problems.append(f"entry count differs from the source walk: {counts}")
    for rel in sorted(expected & found):
        e = entries[rel]
        p = data / rel
        try:
            if e["t"] == "link":
                if os.readlink(p) != e["target"]:
                    problems.append(f"link target differs: {rel}")
            elif e["t"] == "file":
                if os.lstat(p).st_size != e["sig"][0]:
                    problems.append(f"size differs: {rel}")
            elif e["t"] == "sqlite":
                conn = sqlite3.connect("file:" + quote(str(p)) + "?mode=ro&immutable=1",
                                       uri=True)
                try:
                    conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
                finally:
                    conn.close()
        except (OSError, sqlite3.Error) as exc:
            problems.append(f"unreadable: {rel} ({exc})")
    return problems


def _write_json(path: Path, doc: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(doc, separators=(",", ":"), sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def _write_snapshot(root: Path, workspace: Path, now: datetime, result: Result,
                    sources: Iterable[str], bindings: Optional[Path],
                    min_free: Optional[int]) -> None:
    name = _ts(now)
    final = root / name
    if os.path.lexists(final):
        result.status, result.snapshot, result.reason = "skipped", name, f"a snapshot {name} exists"
        return
    prev, prev_entries = _dedup_base(root)
    walk = walk_sources(workspace, sources, bindings, store=root, places=_places(root))
    earlier: set[str] = set()              # files held in their earlier version, for want of space

    to_copy = [rel for rel, e in walk.entries.items()
               if e["t"] == "file" and not _same_in_previous(prev_entries, rel, e)]
    need = sum(walk.entries[r]["sig"][0] for r in to_copy)
    free, reserve = shutil.disk_usage(root).free, MIN_FREE_BYTES if min_free is None else min_free
    if free < need + reserve:
        # a large attachment must not end the backup of what matters most
        first = [r for r in to_copy if _in(r, FIRST_SOURCES)]
        core = sum(walk.entries[r]["sig"][0] for r in first)
        if len(first) < len(to_copy) and free >= core + reserve:
            result.reason = (f"low disk: {free} bytes free, {need} to copy + {reserve} kept free; "
                             f"only {', '.join(FIRST_SOURCES)} are complete")
            for rel in set(to_copy) - set(first):
                old = prev_entries.get(rel)
                if old is not None and old.get("t") == "file":
                    walk.entries[rel] = dict(old)     # the version there is stays in a backup
                    earlier.add(rel)
                else:
                    del walk.entries[rel]
                source = next(s for s in sources if _in(rel, (s,)))
                walk.not_captured[source] = "low disk: its new and changed files are left out"
            need = core
    if free < need + reserve:
        result.status = "skipped"
        result.reason = (f"low disk: {free} bytes free, {need} to copy + {reserve} kept free")
        return

    partial = root / (name + _PARTIAL_SUFFIX)
    data = partial / _DATA
    partial.mkdir(mode=0o700)
    os.chmod(partial, 0o700)              # the copies are as private as the workspace
    data.mkdir()
    for src in sources:                   # the directories above a nested source
        for i in range(1, src.count("/") + 1):
            (data / "/".join(src.split("/")[:i])).mkdir(exist_ok=True)
    entries: dict = {}
    vanished = 0
    link_failed = 0
    result.not_captured.update(walk.not_captured)
    try:
        for rel in sorted(walk.entries):           # parents sort before their children
            e = dict(walk.entries[rel])
            src, dst = live_path(root, workspace, rel), data / rel
            if e["t"] == "dir":
                dst.mkdir(parents=True, exist_ok=True)
                entries[rel] = e
                continue
            if not dst.parent.is_dir():             # its directory was not captured
                vanished += 1
                continue
            if e["t"] == "link":
                try:
                    os.symlink(e["target"], dst)
                except OSError:                     # no symlink privilege (Windows)
                    e["materialized"] = False
                entries[rel] = e
                continue
            old = prev_entries.get(rel)
            if old is not None and old.get("t") == "sqlite" and old.get("sig") == e["sig"]:
                e["t"], e["wal"] = "sqlite", _wal_sig(src)
            if prev and _same_in_previous(prev_entries, rel, e):
                if _try_link(prev.path / _DATA / rel, dst,
                             None if e["t"] == "sqlite" else e["sig"][0]):
                    result.linked += 1
                    entries[rel] = e
                    continue
                link_failed += 1
            why = "low disk" if rel in earlier else _capture(src, dst, e)
            if why == "vanished":
                vanished += 1
                continue
            if why is not None:
                result.not_captured[rel] = why
                continue
            result.copied += 1
            result.copied_bytes += e["sig"][0]
            entries[rel] = e
        manifest = {
            "version": 1, "created": now.astimezone(timezone.utc).isoformat(),
            "workspace": str(workspace), "sources": list(sources), "entries": entries,
            "skipped": walk.skipped, "not_captured": result.not_captured,
            "copied": result.copied, "linked": result.linked,
            "copied_bytes": result.copied_bytes, "previous": prev.name if prev else None,
            "counts": {"walked": len(walk.entries) + len(walk.not_captured),
                       "vanished": vanished, "not_captured": len(result.not_captured)},
        }
        _write_json(partial / _MANIFEST, manifest)
        problems = verify_snapshot(partial, manifest)
        if problems:
            raise RuntimeError("verification failed: " + "; ".join(problems[:5]))
        _write_json(partial / _COMPLETE, {"verified": True, "entries": len(entries)})
        _rename(partial, final)
    except BaseException:
        try:
            _remove_snapshot(root, partial.name)
        except (OSError, ValueError):
            logger.warning("store_backup: failed snapshot not removed", exc_info=True)
        raise
    result.status, result.snapshot = "complete", name
    if link_failed and not result.linked:
        logger.warning("store_backup: hard links do not work under %s; every snapshot is a "
                       "full copy (%d unchanged files copied)", root, link_failed)


class _StoresLock:
    """A cross-process lock on ``<stores>/.lock``, tried again for *wait_s* seconds (0: once)."""

    def __init__(self, root: Path, wait_s: float = 0.0):
        self.path, self.wait_s = root / _LOCK, wait_s
        self.fd = None

    def __enter__(self) -> bool:
        from utils.file_lock import flock_exclusive_nb
        end = time.monotonic() + self.wait_s
        self.fd = open(self.path, "a+")  # noqa: SIM115 — closed in __exit__
        while True:
            try:
                flock_exclusive_nb(self.fd)
                return True
            except OSError:
                if time.monotonic() >= end:
                    self.fd.close()
                    self.fd = None
                    return False
            time.sleep(0.2)

    def __exit__(self, *exc) -> None:
        if self.fd is not None:
            from utils.file_lock import flock_unlock
            try:
                flock_unlock(self.fd)
            finally:
                self.fd.close()


def take_snapshot(*, root: Optional[Path] = None, workspace: Optional[Path] = None,
                  now: Optional[datetime] = None,
                  sources: Iterable[str] = (*SOURCES, CHAT_FILES),
                  bindings: Optional[Path] = None, min_free: Optional[int] = None,
                  wait_s: float = 0.0) -> Result:
    """Write one snapshot, then prune. Never raises: the outcome is the Result (and
    ``<stores>/.last-run.json``, which says "running" while it runs). *min_free*: bytes
    to leave free on the disk (default: ``MIN_FREE_BYTES``). *wait_s*: how long to wait for
    another process's snapshot to end (the schedule does not wait: the next hour comes)."""
    root = root or stores_root()
    workspace = workspace or workspace_root()
    if bindings is None:
        bindings = bindings_root()
    now = now or datetime.now(timezone.utc)
    started = time.monotonic()
    result = Result(status="failed")
    try:
        root.mkdir(parents=True, exist_ok=True)
        with _StoresLock(root, wait_s) as got:
            if not got:
                result.status, result.reason = "skipped", "another snapshot is running"
                return result
            try:
                _write_json(root / _STATUS, {"at": now.isoformat(), "status": "running"})
            except OSError:
                pass
            _discard_stale_partials(root)
            try:
                _write_snapshot(root, workspace, now, result, tuple(sources), bindings, min_free)
            except Exception as exc:  # noqa: BLE001 — reported in the Result
                logger.exception("store_backup: snapshot failed")
                result.status, result.reason = "failed", str(exc)[:500]
            result.pruned = prune(root, now)
    except OSError as exc:
        logger.exception("store_backup: snapshot not started")
        result.status, result.reason = "failed", str(exc)[:500]
    result.seconds = round(time.monotonic() - started, 3)
    try:
        _write_json(root / _STATUS, {"at": now.isoformat(), **result.as_dict()})
    except OSError:
        pass
    if result.status == "complete":
        logger.info("store_backup: snapshot %s (%d copied, %d linked, %d bytes, %.1fs)",
                    result.snapshot, result.copied, result.linked, result.copied_bytes,
                    result.seconds)
    elif result.reason.startswith("low disk"):
        logger.warning("store_backup: skipped, %s", result.reason)
    elif result.status == "skipped":
        logger.info("store_backup: skipped (%s)", result.reason)
    if result.not_captured:
        logger.warning("store_backup: %d file(s) not captured in %s: %s",
                       len(result.not_captured), result.snapshot or "this run",
                       "; ".join(f"{k} ({v})" for k, v in list(result.not_captured.items())[:3]))
    return result


# ── schedule ───────────────────────────────────────────────────────────────

_worker: Optional[threading.Thread] = None
_worker_started = 0.0
_worker_guard = threading.Lock()


def should_run(owns_backend_json: bool, carrier: Optional[str] = None) -> bool:
    """Every backend form that owns backend.json, except the Elastic Workers microVM."""
    return bool(owns_backend_json) and carrier != EPHEMERAL_CARRIER


def _lower_priority() -> None:
    """This thread's work comes after the person's: a nicer thread on Linux, the utility
    class on macOS (which also slows its disk use), background mode on Windows. Best effort."""
    try:
        if sys.platform == "darwin":
            import ctypes
            ctypes.CDLL(None).pthread_set_qos_class_self_np(0x11, 0)      # QOS_CLASS_UTILITY
        elif os.name == "nt":
            import ctypes
            k = ctypes.windll.kernel32
            k.GetCurrentThread.restype = ctypes.c_void_p
            k.SetThreadPriority(ctypes.c_void_p(k.GetCurrentThread()), 0x00010000)   # background
        else:
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 10)    # a thread on Linux
    except Exception:  # noqa: BLE001 — it only runs at the usual priority then
        logger.debug("store_backup: priority not lowered", exc_info=True)


def hourly() -> None:
    """What the schedule runs, in its own thread: the files' snapshot, then, once a day, the
    databases' copies, then the look after the folder they are in. A part that fails does not
    stop the next one."""
    from core import store_backup_folder, store_databases, store_restore
    _lower_priority()
    for part in (take_snapshot, store_databases.daily, store_restore.tidy, store_backup_folder.look_after):
        try:
            part()
        except Exception:  # noqa: BLE001 — logged; the next hour tries again
            logger.exception("store_backup: %s failed", part.__name__)


def start_background_snapshot(run: Callable[[], object] = hourly) -> bool:
    """Start one run in its own thread; False (skipped) while the last one runs. A
    daemon thread: stopping the backend stops it, and the next run discards what it left."""
    global _worker, _worker_started
    with _worker_guard:
        if _worker is not None and _worker.is_alive():
            running = time.monotonic() - _worker_started
            log = logger.warning if running > 2 * INTERVAL_S else logger.info
            log("store_backup: previous snapshot still running (%.0f s), this one skipped",
                running)
            return False
        _worker = threading.Thread(target=run, name="store-backup", daemon=True)
        _worker_started = time.monotonic()
        _worker.start()
        return True


def seconds_until_due(root: Path, now: datetime, interval: int = INTERVAL_S) -> float:
    """Seconds until the next snapshot: an interval after the newest complete one, never
    more than an interval. A snapshot dated after the clock does not count (the clock
    was ahead when it was taken, or has been put back)."""
    done = [s for s in list_snapshots(root) if s.complete]
    current = [s for s in done if not _is_future(s, now)]
    if len(current) < len(done):
        logger.warning("store_backup: %d snapshot(s) dated after the clock (%s); the clock "
                       "was ahead when they were taken", len(done) - len(current),
                       done[-1].name)
    if not current:
        return 0.0
    age = (now - current[-1].time).total_seconds()
    return min(float(interval), max(0.0, interval - age))


def _staleness_warning(root: Path, now: datetime, since: datetime) -> Optional[str]:
    """The WARNING to log when no complete snapshot is newer than ``STALE_WARN_S`` (or
    none exists ``STALE_WARN_S`` after *since*, when the loop started), else None."""
    done = [s for s in list_snapshots(root) if s.complete and not _is_future(s, now)]
    if done:
        age = (now - done[-1].time).total_seconds()
        if age > STALE_WARN_S:
            return f"newest complete snapshot {done[-1].name} is {age / 3600:.0f} h old"
        return None
    if (now - since).total_seconds() > STALE_WARN_S:
        return f"no complete snapshot since the backup loop started at {since.isoformat()}"
    return None


_loops = 0


def scheduled() -> bool:
    """Whether this backend takes the hourly snapshots: ``run_loop`` is running in it."""
    return _loops > 0


async def run_loop(*, first_delay: float = FIRST_DELAY_S, interval: int = INTERVAL_S) -> None:
    """Hourly: start a snapshot when the newest complete one is an interval old (a
    restart does not add one), then sleep until the next is due."""
    global _loops
    _loops += 1
    try:
        await _run_loop(first_delay, interval)
    finally:
        _loops -= 1


async def _run_loop(first_delay: float, interval: int) -> None:
    since = datetime.now(timezone.utc)
    try:
        from core import store_backup_folder
        # before anything else can be put there: what is there now is never removed by itself
        await asyncio.to_thread(store_backup_folder.begin)
    except Exception:  # noqa: BLE001 — tried again by every run
        logger.exception("store_backup: the backups folder could not be read")
    await asyncio.sleep(first_delay)
    while True:
        try:
            root = stores_root()
            now = datetime.now(timezone.utc)
            stale = await asyncio.to_thread(_staleness_warning, root, now, since)
            if stale:
                logger.warning("store_backup: %s; see %s", stale, root / _STATUS)
            wait = await asyncio.to_thread(seconds_until_due, root, now, interval)
            from core import store_databases
            if wait <= 0 or await asyncio.to_thread(store_databases.is_due):
                start_background_snapshot()
                wait = interval
        except Exception:  # noqa: BLE001 — the loop outlives one bad tick
            logger.exception("store_backup: schedule tick failed")
            wait = interval
        await asyncio.sleep(max(60.0, wait))


# ── list / restore ─────────────────────────────────────────────────────────

def _workspace_rel(path: str, workspace: Path) -> str:
    """*path* as a workspace-relative POSIX path inside one of ``SOURCES``."""
    p = Path(path)
    if p.is_absolute():
        try:
            p = Path(os.path.abspath(p)).relative_to(os.path.abspath(workspace))
        except ValueError:
            raise ValueError(f"{path} is not inside the workspace {workspace}") from None
    rel = p.as_posix().strip("/")
    parts = [x for x in rel.split("/") if x not in ("", ".")]
    if not parts or ".." in parts:
        raise ValueError(f"not a workspace path: {path!r}")
    rel = "/".join(parts)
    stores = (*SOURCES, CHAT_FILES)
    if not _in(rel, stores):
        raise ValueError(f"{rel} is not in a backed-up store ({', '.join(stores)})")
    return rel


def versions(root: Path, rel: str) -> list[dict]:
    """The versions of workspace path *rel* across the complete snapshots, oldest first."""
    out: list[dict] = []
    prev_sig = None
    for s in list_snapshots(root):
        if not s.complete:
            continue
        try:
            entries = read_manifest(s.path)["entries"]
        except (OSError, ValueError, KeyError, TypeError):
            logger.warning("store_backup: manifest of %s unreadable, left out", s.name)
            continue
        e = entries.get(rel)
        if e is None:
            under = [k for k in entries if k.startswith(rel + "/")]
            if under:
                e = {"t": "dir", "entries": len(under)}
        if e is None:
            continue
        sig = (e.get("t"), json.dumps(e.get("sig")), json.dumps(e.get("wal")),
               e.get("target"), e.get("entries"))
        row = {"snapshot": s.name, "kind": e["t"], "changed": sig != prev_sig}
        if "sig" in e:
            row["size"] = e["sig"][0]
            row["mtime"] = datetime.fromtimestamp(e["sig"][1] / 1e9, timezone.utc).isoformat()
        if "target" in e:
            row["target"] = e["target"]
        if "entries" in e:
            row["entries"] = e["entries"]
        prev_sig = sig
        out.append(row)
    return out


def _aside_name(dest: Path, stamp: str) -> Path:
    cand = dest.with_name(f"{dest.name}.before-restore-{stamp}")
    n = 1
    while os.path.lexists(cand):
        cand = dest.with_name(f"{dest.name}.before-restore-{stamp}-{n}")
        n += 1
    return cand


def _remove_own_temp(path: Path) -> None:
    """Remove the temporary copy restore() made (never anything else)."""
    try:
        if path.is_dir() and not path.is_symlink():
            _rmtree(path)
        elif os.path.lexists(path):
            _unlink(path)
    except OSError:
        logger.warning("store_backup: temporary restore copy left at %s", path, exc_info=True)


def restore(root: Path, snapshot: str, rel: str, dest: Path,
            now: Optional[datetime] = None) -> dict:
    """Write *rel* from complete *snapshot* to *dest*, never overwriting anything.

    1. Copy the version next to *dest* (``<name>.restoring-<ts>``): a new file, never a
       hard link into the snapshot. A copy that fails (the snapshot pruned meanwhile, a
       full disk) is removed and nothing else has changed.
    2. Rename whatever exists at *dest* (and, for a database, its ``-wal`` / ``-shm`` /
       ``-journal`` there, which would otherwise be replayed into the restored file) to
       ``<name>.before-restore-<ts>``.
    3. Rename the copy to *dest*; if that fails, the set-aside originals are put back.
    """
    snap = next((s for s in list_snapshots(root) if s.name == snapshot), None)
    if snap is None or not snap.complete:
        raise ValueError(f"no complete snapshot named {snapshot!r}")
    entries = read_manifest(snap.path)["entries"]
    e = entries.get(rel)
    is_dir = (e is not None and e["t"] == "dir") or (
        e is None and any(k.startswith(rel + "/") for k in entries))
    if e is None and not is_dir:
        raise ValueError(f"{rel} is not in snapshot {snapshot}")
    if _under(dest, root) or _under(dest.parent, root):
        raise ValueError("the destination is inside the snapshot store")
    src = snap.path / _DATA / rel
    stamp = _ts(now or datetime.now(timezone.utc))
    dest.parent.mkdir(parents=True, exist_ok=True)
    temp = dest.with_name(f"{dest.name}.restoring-{stamp}")
    n = 1
    while os.path.lexists(temp):
        temp = dest.with_name(f"{dest.name}.restoring-{stamp}-{n}")
        n += 1
    try:
        if is_dir:
            shutil.copytree(src, temp, symlinks=True, copy_function=shutil.copy2)
            for k, v in entries.items():      # links the snapshot could not hold as links
                if k.startswith(rel + "/") and v["t"] == "link" \
                        and not v.get("materialized", True):
                    target = temp / k[len(rel) + 1:]
                    if not os.path.lexists(target):
                        try:
                            os.symlink(v["target"], target)
                        except OSError:
                            logger.warning("store_backup: link not restored %s", target)
        elif e["t"] == "link":
            os.symlink(e["target"], temp)
        else:
            shutil.copy2(src, temp, follow_symlinks=False)
    except BaseException:
        _remove_own_temp(temp)
        raise
    candidates = [dest]
    if not is_dir and (e["t"] == "sqlite"
                       or any(os.path.lexists(f"{dest}{x}") for x in SQLITE_SIDECARS)):
        candidates += [Path(f"{dest}{x}") for x in SQLITE_SIDECARS]
    moved: list[tuple[Path, Path]] = []
    try:
        for c in candidates:
            if os.path.lexists(c):
                aside = _aside_name(c, stamp)
                _rename(c, aside)
                moved.append((c, aside))
        _rename(temp, dest)
    except BaseException:
        for c, aside in reversed(moved):
            try:
                _rename(aside, c)
            except OSError:
                logger.error("store_backup: could not put %s back to %s", aside, c)
        _remove_own_temp(temp)
        raise
    return {"restored": str(dest), "from": snapshot,
            "moved_aside": [str(a) for _, a in moved]}


# ── before a risky change ──────────────────────────────────────────────────

#: how long ``take`` waits for a run that is under way (a large database takes a minute or two)
TAKE_WAIT_S = 900.0


class NotTaken(RuntimeError):
    """``take`` could not make what was asked for: the change it was for must not run.
    ``bad_copy``: a copy was made and was not right."""

    def __init__(self, why: str, bad_copy: bool = False):
        super().__init__(why)
        self.bad_copy = bad_copy


@dataclass(frozen=True)
class Taken:
    """What there is to go back to. ``databases``: per store ``{copy, path, reused, rows}``.
    ``not_captured``: files the snapshot had to leave out (one that kept changing), and why."""
    snapshot: Optional[str]
    databases: dict
    not_captured: dict = field(default_factory=dict)


def take(why: str, *, stores: Optional[Iterable[str]] = None, files: bool = True,
         data_dir: Optional[Path] = None, workspace: Optional[Path] = None,
         now: Optional[datetime] = None, min_free: Optional[int] = None,
         wait_s: float = TAKE_WAIT_S) -> Taken:
    """A snapshot of the files (unless *files* is False) and a checked copy of each database in
    *stores* (default: all there are), NOW, before the change *why* says. A database that has
    not changed since its newest copy is not copied again: that copy is the answer. Raises
    ``NotTaken`` unless everything asked for is there. Blocking: never on the event loop."""
    from core import store_databases
    data_dir = data_dir or stores_root().parent.parent
    snapshot, left_out = None, {}
    if files:
        r = take_snapshot(root=data_dir / "backups" / "stores", workspace=workspace, now=now,
                          bindings=data_dir / "bindings", min_free=min_free, wait_s=wait_s)
        if r.status == "skipped" and r.snapshot:
            snapshot = r.snapshot       # one of the second this began in, by its own name: the wait may be longer
        elif r.status != "complete" or r.reason.startswith("low disk"):
            raise NotTaken(f"no snapshot of the files: {r.reason}")
        else:
            snapshot, left_out = r.snapshot, r.not_captured
    return Taken(snapshot, store_databases.copy_before(
        why, stores=stores, data_dir=data_dir, now=now, min_free=min_free, wait_s=wait_s), left_out)


def _print_taken(t: Taken) -> None:
    print(f"files: snapshot {t.snapshot}")
    for path, reason in t.not_captured.items():
        print(f"  not in it: {path} ({reason})")
    for store, d in t.databases.items():
        print(f"{store}: copy {d['copy']} "
              f"({'unchanged since then, not copied again' if d['reused'] else 'made and checked now'})")
    print("\nTo go back:\n"
          f"  a file or folder:  py -m core.store_backup restore {t.snapshot} <path>\n"
          + "".join(f"  {store}:  py -m core.store_backup restore {d['copy']} {store}"
                    "   (into a new file; the store in use is not touched)\n"
                    for store, d in t.databases.items())
          + "  as the store in use: the person chooses it in Settings > This app")


def _print_rows(rows: list[dict], cols: list[str]) -> None:
    widths = {c: max(len(c), *(len(str(r.get(c, ""))) for r in rows)) for c in cols} if rows \
        else {c: len(c) for c in cols}
    print("  ".join(c.ljust(widths[c]) for c in cols))
    for r in rows:
        print("  ".join(str(r.get(c, "")).ljust(widths[c]) for c in cols))


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m core.store_backup",
                                 description="Local versioned snapshots of the workspace stores.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_list = sub.add_parser("list", help="list snapshots, or the versions of one path")
    p_list.add_argument("path", nargs="?")
    p_list.add_argument("--json", action="store_true")
    p_list.add_argument("--skips", action="store_true", help="print the skip list")
    p_res = sub.add_parser("restore", help="restore a path from a snapshot, or a database "
                                           "(data.db, ingestion.db) from a copy into a new file")
    p_res.add_argument("snapshot", help="its name in `list`")
    p_res.add_argument("path")
    p_res.add_argument("--to", dest="dest")
    p_take = sub.add_parser("take", help="before a risky change: a snapshot of the files and a "
                                         "checked copy of the databases, now")
    p_take.add_argument("--why", required=True, help="the change it is for, in a few words")
    sub.add_parser("run", help="take one snapshot now")
    args = ap.parse_args(argv)
    root, ws = stores_root(), workspace_root()
    from core import store_backup_folder, store_databases
    try:
        if args.cmd != "list":
            store_backup_folder.begin()       # what this writes is not there before it began
        if args.cmd == "take":
            _print_taken(take(args.why))
            return 0
        if args.cmd == "list":
            if args.skips:
                _print_rows([{"skipped": a, "why": b} for a, b in SKIP_RULES], ["skipped", "why"])
                return 0
            if args.path:
                rows = versions(root, _workspace_rel(args.path, ws))
                cols = ["snapshot", "kind", "size", "mtime", "changed"]
            else:
                rows = []
                for s in list_snapshots(root):
                    row = {"snapshot": s.name, "complete": s.complete}
                    if s.complete:
                        try:
                            m = read_manifest(s.path)
                            row.update(entries=len(m["entries"]), copied=m.get("copied"),
                                       linked=m.get("linked"),
                                       not_captured=len(m.get("not_captured") or {}))
                        except (OSError, ValueError, KeyError, TypeError):
                            row["entries"] = "manifest unreadable"
                    rows.append(row)
                cols = ["snapshot", "complete", "entries", "copied", "linked", "not_captured"]
            copies = [] if args.path else store_databases.rows()
            if args.json:
                print(json.dumps(rows if args.path else {"files": rows, "databases": copies}, indent=1))
            else:
                print(f"snapshots in {root}")
                _print_rows(rows, cols)
                if not args.path:
                    print(f"\ncopies of the databases in {store_databases.databases_root()}")
                    _print_rows(copies, ["copy", "store", "size", "why"])
            return 0
        if args.cmd == "restore" and args.path in store_databases.STORES:
            print(json.dumps(store_databases.restore(
                args.snapshot, args.path, Path(args.dest).expanduser() if args.dest else None),
                indent=1))
            return 0
        if args.cmd == "restore":
            rel = _workspace_rel(args.path, ws)
            dest = Path(args.dest).expanduser() if args.dest else live_path(root, ws, rel)
            print(json.dumps(restore(root, args.snapshot, rel, dest), indent=1))
            return 0
        if args.cmd == "run":
            r = take_snapshot()
            print(json.dumps(r.as_dict(), indent=1))
            return 0 if r.status != "failed" else 1
    except (ValueError, OSError, NotTaken) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
