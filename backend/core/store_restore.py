"""What the person sees of the backups, and getting a file or a database back from one
(Settings, This app; routes ``/api/system/store-backup``, person only: the copies hold private
memory).

``core/store_backup`` writes the snapshots of the files and owns ``restore``,
``core/store_databases`` the copies of the databases; this module answers a person who picks
with the mouse:

- ``overview``: is it running, when was the last one of the files and of each database, how
  many are there, how far back, how much disk they take, and what is in none of them;
- ``list_files``: one folder of one snapshot, bounded (``LIST_LIMIT``), with what is gone
  from the workspace now marked;
- ``get_back``: one file or folder put back in its place, with ``store_backup.restore``: what
  is there now is renamed beside it, never overwritten;
- ``go_back``: a database as it was in one of its copies. The copy is unpacked, checked and
  laid beside the store, which stays in use; ``core/data_safety`` puts it in place at the next
  start and sets aside what was in use (``data_safety.apply_recovery_choices``: a store is never
  swapped under open connections). It takes a minute or two for a large store, so it runs in a
  thread of its own and ``overview`` says how far it is (``going_back``). ``stay`` takes the
  choice back.

What a caller names is checked, never trusted: the snapshot must be one of the complete ones
listed, the path a plain relative one inside a backed-up store (no ``..``, no absolute path),
and no link is followed, neither in the snapshot nor on the way to the place it goes back to
(a folder that became a link since would send the copy somewhere else). A whole store is not
put back from here: every session works in it. Refusals are ``BackupRefused``: a ``code`` the
page has its own words for, a text saying what to do, and no path of this machine.

Blocking (file reads and copies): the routes run it off the event loop.

Public: ``LIST_LIMIT``, ``BackupRefused``, ``overview``, ``list_files``, ``get_back``, ``go_back``,
``stay``, ``tidy``.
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
from uuid import uuid4

from core import data_safety, store_backup, store_backup_folder, store_databases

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


def _database(copies: "list[store_databases.Copy]", folder: Path, store: str) -> dict:
    mine = [c for c in copies if store in c.stores]
    return {"store": store, "last_error": store_databases.last_error(folder, store),
            "last_at": mine[-1].time.isoformat() if mine else None,
            "count": len(mine), "oldest_at": mine[0].time.isoformat() if mine else None,
            "copies": [{"name": c.name, "at": c.time.isoformat(), "why": c.why,
                        "bytes": c.stores[store]["bytes"]} for c in reversed(mine)]}


def _not_covered(workspace: Path) -> "list[dict]":
    """The folders of the workspace that are in no backup, as they are on this machine:
    ``{path, media}``, *media* for the ones left out for their size
    (``store_backup.PRODUCED_MEDIA``). A folder is looked into when some of it is covered."""
    covered = store_backup.SOURCES
    out: "list[dict]" = []

    def look(rel: str) -> None:
        try:
            with os.scandir(workspace / rel) as it:
                names = sorted(e.name for e in it if e.is_dir() and not e.name.startswith("."))
        except OSError:
            return
        for name in names:
            path = f"{rel}/{name}" if rel else name
            if path in covered or not _sendable(name):
                continue
            if any(s.startswith(path + "/") for s in covered):
                look(path)
            else:
                out.append({"path": path, "media": path in store_backup.PRODUCED_MEDIA})
    look("")
    return sorted(out, key=lambda x: not x["media"])[:50]


def overview(root: Optional[Path] = None, workspace: Optional[Path] = None) -> dict:
    """``{enabled, last_at, last_error, count, oldest_at, path, snapshots}`` of the files, and
    ``databases`` (per store there is the same, with its ``copies``), ``used_bytes`` (all
    backups, measured once a day; None before), ``not_covered`` and ``going_back``.
    ``last_at``: the newest complete snapshot. ``last_error``: why the last run left
    none (``low_disk`` | ``failed``) or not a full one (``low_disk_part``), else None (the reason itself names paths and stays in the log). ``snapshots``: ``{name, at}``, newest
    first."""
    root = root or store_backup.stores_root()
    snaps = [s for s in store_backup.list_snapshots(root) if s.complete]
    run = store_backup.last_run(root)
    status, reason = run.get("status"), str(run.get("reason") or "")
    error = "failed" if status == "failed" else None
    if status == "skipped":
        # another one was running, or one of this second exists: nothing is wrong
        error = "low_disk" if reason.startswith("low disk") else None
    elif status == "complete" and reason.startswith("low disk"):
        error = "low_disk_part"          # made, without the new files of the larger folders
    data_dir = root.parent.parent
    folder = store_databases.databases_root(data_dir)
    copies = store_databases.list_copies(folder)
    return {"enabled": store_backup.scheduled(),
            "last_at": snaps[-1].time.isoformat() if snaps else None,
            "last_error": error, "count": len(snaps),
            "oldest_at": snaps[0].time.isoformat() if snaps else None,
            "path": str(root.parent),
            "databases": [_database(copies, folder, s)
                          for s in store_databases._there(data_dir, None)],
            "used_bytes": store_backup_folder.disk_use(data_dir),
            "not_covered": _not_covered(workspace or store_backup.workspace_root()),
            "going_back": _going_back(data_dir),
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
        if store_backup.is_link(way) or (os.path.lexists(way) and not way.is_dir()):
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


# ── a database as it was ───────────────────────────────────────────────────

#: the one being laid out now, or how the last one failed: ``{store, copy, state, code}``
_going: "dict | None" = None
_going_guard = threading.Lock()


def _said(store: str, copy: str, state: str, code: Optional[str] = None) -> dict:
    when = store_backup._parse_ts(copy)
    return {"store": store, "copy": copy, "at": when.isoformat() if when else None,
            "state": state, "code": code}


def _going_back(data_dir: Path) -> "dict | None":
    """``{store, copy, at (the copy's time), state, code}``: ``preparing``; ``waiting`` for the next start; ``failed``
    (``code``: ``no_space``, ``failed``, or ``not_placed`` when the last start could not put it in
    place). None when nothing of the kind is under way."""
    with _going_guard:
        if _going is not None:
            return dict(_going)
    for store in store_databases.STORES:
        choice = data_safety.restored_choice(data_dir, store)
        if choice:
            failed = "error" in choice
            copy = Path(choice["path"]).name.split(".restored-")[-1].split("-")[0]
            return _said(store, copy, "failed" if failed else "waiting", "not_placed" if failed else None)
    return None


def _lay_out(store: str, copy: store_databases.Copy, data_dir: Path, workspace: Path) -> None:
    """Unpack *copy* beside *store* and record the choice for the next start."""
    global _going
    code = None
    try:
        data_safety.forget_restored(data_dir, store)
        dest = data_dir / f"{store}.restored-{copy.name}-{uuid4().hex[:6]}"
        store_databases.restore(copy.name, store, dest, root=copy.path.parent, workspace=workspace)
        data_safety.write_recovery_marker(
            data_dir, isolated_path=dest,
            reason=f"The copy of {store} from {copy.time.isoformat()}, chosen in Settings.",
            data_as_of=copy.time.isoformat())
        data_safety.record_recovery_choice(data_dir, str(dest))
        logger.info("store_restore: %s of %s waits for the next start", store, copy.name)
    except Exception as exc:  # noqa: BLE001 — said on the page; the store in use is untouched
        logger.warning("store_restore: %s of %s not laid out", store, copy.name, exc_info=True)
        code = "no_space" if isinstance(exc, OSError) and _disk_full(exc) \
            or store_databases._is_full(exc) else "failed"
        try:
            data_safety.forget_restored(data_dir, store)
        except (OSError, ValueError):
            logger.warning("store_restore: an unused copy of %s stays", store, exc_info=True)
    with _going_guard:
        _going = _said(store, copy.name, "failed", code) if code else None


def go_back(copy: str, store: str, *, root: Optional[Path] = None,
            workspace: Optional[Path] = None) -> dict:
    """Start laying out *store* as it was in *copy*, for the next start. Returns
    ``going_back`` (``preparing``); one at a time."""
    global _going
    root = root or store_backup.stores_root()
    data_dir = root.parent.parent
    found = next((c for c in store_databases.list_copies(store_databases.databases_root(data_dir))
                  if c.name == copy and store in c.stores), None)
    if found is None or store not in store_databases.STORES:
        raise BackupRefused(404, "no_backup", "That backup is not there any more. Choose another one.")
    with _going_guard:
        if _going and _going["state"] == "preparing":
            raise BackupRefused(409, "busy", "Another one is being got ready. Wait until it is done.")
        _going = _said(store, copy, "preparing")
        doing = dict(_going)
    threading.Thread(target=_lay_out, name="store-go-back", daemon=True,
                     args=(store, found, data_dir, workspace or store_backup.workspace_root())).start()
    return doing


def stay(store: str, *, root: Optional[Path] = None) -> dict:
    """Take the choice back: *store* stays as it is, and the unpacked copy goes (its backup is
    still there)."""
    global _going
    if store not in store_databases.STORES:
        raise BackupRefused(404, "no_backup", "That is not a database that is backed up.")
    with _going_guard:
        if _going and _going["state"] == "preparing":
            raise BackupRefused(409, "busy", "It is being got ready. Wait until it is done.")
        _going = None
    data_safety.forget_restored((root or store_backup.stores_root()).parent.parent, store)
    return {"going_back": None}


def tidy(data_dir: Optional[Path] = None) -> None:
    """An unpacked copy that nobody waits for goes: one left by a stop half way."""
    data_dir = data_dir or store_backup.stores_root().parent.parent
    with _going_guard:
        if _going and _going["state"] == "preparing":
            return
        for store in store_databases.STORES:
            if any(data_dir.glob(f"{store}.restored-*")) \
                    and data_safety.restored_choice(data_dir, store) is None:
                data_safety.forget_restored(data_dir, store)
