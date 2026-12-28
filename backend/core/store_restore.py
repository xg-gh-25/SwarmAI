"""What the person sees of the hourly backup, and getting a file back from it (Settings,
This app; routes ``/api/system/store-backup``, person only: the copies hold private memory).

``core/store_backup`` writes the snapshots and owns ``restore``; this module answers three
questions for a person who picks with the mouse:

- ``overview``: is it running, when was the last one, how many are there, how far back;
- ``list_files``: one folder of one snapshot, bounded (``LIST_LIMIT``), with what is gone
  from the workspace now marked;
- ``get_back``: one file or folder put back in its place, with ``store_backup.restore``: what
  is there now is renamed beside it, never overwritten.

What a caller names is checked, never trusted: the snapshot must be one of the complete ones
listed, the path a plain relative one inside a backed-up store (no ``..``, no absolute path),
and no link is followed, neither in the snapshot nor on the way to the place it goes back to
(a folder that became a link since would send the copy somewhere else). A whole store is not
put back from here: every session works in it. Refusals are ``BackupRefused``: a ``code`` the
page has its own words for, a text saying what to do, and no path of this machine.

Blocking (file reads and copies): the routes run it off the event loop.

Public: ``LIST_LIMIT``, ``BackupRefused``, ``overview``, ``list_files``, ``get_back``.
"""
from __future__ import annotations

import errno
import logging
import os
import shutil
import stat
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional

from core import store_backup

logger = logging.getLogger(__name__)

#: entries of one folder in one answer: more is said (``cut``), not sent
LIST_LIMIT = 500


class BackupRefused(Exception):
    """A request that cannot be done: ``status`` for HTTP, ``code`` for the page's own words,
    the message for any other caller."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _gone() -> BackupRefused:
    return BackupRefused(404, "not_in_backup",
                         "That is not in this backup any more. Choose another one, or go up a folder.")


def _bad_path() -> BackupRefused:
    return BackupRefused(400, "bad_path", "Choose a file or folder listed in the backup.")


def _is_link(path: Path) -> bool:
    """A symbolic link, or a junction (Windows), which ``is_symlink`` does not count."""
    is_junction = getattr(os.path, "isjunction", None)
    return path.is_symlink() or bool(is_junction and is_junction(path))


def _snapshot(root: Path, name: str) -> store_backup.Snapshot:
    snap = next((s for s in store_backup.list_snapshots(root) if s.name == name and s.complete), None)
    if snap is None:
        raise BackupRefused(404, "no_backup", "That backup is not there any more. Choose another one.")
    return snap


def _checked(path: str) -> "tuple[str, str]":
    """``(store, path)`` of a plain relative path inside a backed-up store."""
    parts = path.split("/")
    if "\0" in path or any(p in ("", ".", "..") for p in parts) \
            or (os.name == "nt" and any("\\" in p or ":" in p for p in parts)):
        raise _bad_path()
    store = next((s for s in store_backup.SOURCES if path == s or path.startswith(s + "/")), None)
    if store is None:
        raise _bad_path()
    return store, path


def _walked(base: Path, rel: str) -> "tuple[Path, os.stat_result]":
    """*rel* below *base*, reached through real folders only."""
    here = base
    parts = rel.split("/")
    for i, part in enumerate(parts):
        here = here / part
        try:
            st = os.lstat(here)
        except (OSError, ValueError):
            raise _gone() from None
        if i < len(parts) - 1 and not stat.S_ISDIR(st.st_mode):
            raise _gone()
    return here, st


def _kind(st: os.stat_result) -> str:
    return "link" if stat.S_ISLNK(st.st_mode) else "folder" if stat.S_ISDIR(st.st_mode) else "file"


def overview(root: Optional[Path] = None) -> dict:
    """``{enabled, last_at, last_ok, last_error, count, oldest_at, path, snapshots}``.
    ``last_at``: the newest complete snapshot. ``last_ok``: whether the last run left one;
    None while one runs and before the first. ``last_error``: ``low_disk`` | ``failed`` (the
    reason itself names paths and stays in the log). ``snapshots``: ``{name, at}``, newest
    first."""
    root = root or store_backup.stores_root()
    snaps = [s for s in store_backup.list_snapshots(root) if s.complete]
    run = store_backup.last_run(root)
    status, reason = run.get("status"), str(run.get("reason") or "")
    ok: Optional[bool] = {"complete": True, "failed": False}.get(str(status))
    error = "failed" if status == "failed" else None
    if status == "skipped":
        # another one was running, or one of this second exists: nothing is wrong
        low = reason.startswith("low disk")
        ok, error = not low, "low_disk" if low else None
    return {"enabled": store_backup.scheduled(),
            "last_at": snaps[-1].time.isoformat() if snaps else None,
            "last_ok": ok, "last_error": error, "count": len(snaps),
            "oldest_at": snaps[0].time.isoformat() if snaps else None,
            "path": str(root),
            "snapshots": [{"name": s.name, "at": s.time.isoformat()} for s in reversed(snaps)]}


def list_files(snapshot: str, path: str = "", *, root: Optional[Path] = None,
               workspace: Optional[Path] = None) -> dict:
    """One folder of one snapshot: ``{snapshot, path, entries, total, cut}``, folders first.
    An entry: ``{name, path, kind: folder | file | link, size (a file's), exists (is there
    something of that name in the workspace now)}``. The empty path lists the stores."""
    root = root or store_backup.stores_root()
    workspace = workspace or store_backup.workspace_root()
    data = store_backup.data_dir(_snapshot(root, snapshot))
    if not path:
        found = [(s, s) for s in store_backup.SOURCES if (data / s).is_dir()]
        total = len(found)
    else:
        _, rel = _checked(path)
        folder, st = _walked(data, rel)
        if not stat.S_ISDIR(st.st_mode):
            raise _bad_path()
        try:
            with os.scandir(folder) as it:
                names = [(not e.is_dir(follow_symlinks=False), e.name.casefold(), e.name) for e in it]
        except OSError:
            raise _gone() from None
        total = len(names)
        found = [(n, f"{rel}/{n}") for _, _, n in sorted(names) if _sendable(n)][:LIST_LIMIT]
    entries = []
    for name, rel in found:
        try:
            st = os.lstat(data / rel)
        except OSError:                       # removed with its snapshot just now
            continue
        kind = _kind(st)
        entries.append({"name": name, "path": rel, "kind": kind,
                        "size": st.st_size if kind == "file" else None,
                        "exists": os.path.lexists(workspace / rel)})
    return {"snapshot": snapshot, "path": path, "entries": entries, "total": total,
            "cut": total > len(entries)}


def _sendable(name: str) -> bool:
    """A name that is no text (bytes from another encoding) cannot be sent or asked for."""
    try:
        name.encode("utf-8")
        return True
    except UnicodeEncodeError:
        return False


#: Two requests for one file in the same second would pick the same name for what is kept.
_one_at_a_time = threading.Lock()


def _disk_full(exc: OSError) -> bool:
    """A folder's copy (``shutil.copytree``) reports its files' errors as text, with no errno."""
    codes = {errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)}
    if exc.errno in codes:
        return True
    return isinstance(exc, shutil.Error) and any(f"[Errno {c}]" in str(exc) for c in codes)


def get_back(snapshot: str, path: str, *, root: Optional[Path] = None,
             workspace: Optional[Path] = None, now: Optional[datetime] = None) -> dict:
    """Put *path* of *snapshot* back in its place: ``{snapshot, restored, kept_as}``, paths
    relative to the workspace. ``kept_as``: what was there, under its new name (empty when
    nothing was)."""
    root = root or store_backup.stores_root()
    workspace = workspace or store_backup.workspace_root()
    snap = _snapshot(root, snapshot)
    store, rel = _checked(path)
    if rel == store:
        raise BackupRefused(400, "whole_store",
                            "Open the folder and choose what to get back: all of it at once is "
                            "not possible from here.")
    _walked(store_backup.data_dir(snap), rel)
    dest = workspace / rel
    # the store itself may be a link (moved to another disk); below it none is followed
    way = workspace / store
    for part in rel[len(store) + 1:].split("/")[:-1]:
        way = way / part
        if _is_link(way) or (os.path.lexists(way) and not way.is_dir()):
            raise BackupRefused(409, "in_the_way",
                                "The folder it was in is now a link or a file. Move that away "
                                "first, then try again.")
    was_there = os.path.lexists(dest)
    try:
        with _one_at_a_time:
            done = store_backup.restore(root, snap.name, rel, dest, now)
    except ValueError:
        logger.warning("store_restore: %s of %s refused", rel, snap.name, exc_info=True)
        raise _gone() from None
    except OSError as exc:
        logger.warning("store_restore: %s of %s not restored", rel, snap.name, exc_info=True)
        if was_there and not os.path.lexists(dest):
            raise BackupRefused(500, "set_aside",
                                "It could not be put back. What was there is safe: it is beside "
                                "its place, with \"before-restore\" and the time at the end of "
                                "its name. Give it its old name again.") from None
        if _disk_full(exc):
            raise BackupRefused(507, "no_space", "There is not enough free space on this disk. "
                                                 "Free some, then try again.") from None
        raise BackupRefused(500, "failed", "It could not be put back, and nothing was changed. "
                                           "Try again, or choose another backup.") from None
    logger.info("store_restore: %s put back from %s", rel, snap.name)
    return {"snapshot": snap.name, "restored": rel,
            "kept_as": [Path(p).relative_to(workspace).as_posix() for p in done["moved_aside"]]}
