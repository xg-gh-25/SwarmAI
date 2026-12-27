"""output_versions — the versions of a session's outputs that the Canvas shows.

A version is a whole copy of one listed output (core/session_outputs), kept in the app
data dir (design docs/design/2026-12-27-canvas-review-in-place.md §6). It is a
convenience, unlike the safety copies of ``core/preserve``: the two stores share how a
copy is made and put back (``core/saved_copies``) and nothing else, so a version never
counts against, evicts or is evicted with a safety copy.

**When.** At the end of every turn, each file the session lists whose CONTENT differs
from what was last seen (``changed_outputs`` then ``save_after_turn``, driven by
core/canvas_turn): a file a program wrote has no ``file_changed`` event. Before a batch
of comments goes out (``save_for_comments``), before and after a person's save
(``before_user_save`` / ``after_user_save``, called by PUT /workspace/file), and before
and after a restore. A person's saves with no turn and no batch between them are one
version: the newest is updated in place (same ``n``, same id, ``why.count`` grows).

**Not versioned** (``NotVersioned``): a file over ``MAX_FILE_BYTES``, and source code git
tracks in a repository outside the workspace (git is its history). A tracked document
there (``DOCUMENTS``) is versioned: it is what people comment on.

**Store.** ``<app data>/output_versions/<key>/``, key = a hash of the file's real path, so
two sessions that list one file share its versions: ``index.json`` (the path, the next
``n``, what was last seen of the file, its versions oldest first) and one copy per version.
The index is replaced atomically and is the only thing read: a crash between the copy and
the index leaves a copy no version names (removed by the first prune of the next process),
never half a version. Every write holds the store's lock, across processes.

**Last seen.** ``seen`` = the file's size, mtime and ctime with its digest. Equal stats mean
the turn-end pass does not read the file. A file written within ``_RACY_NS`` of being
hashed has no stats recorded (a second write in the same clock tick would look the same),
so it is hashed once more next time. ``seen`` outlives a pruned version: a session that
lists more than the store holds does not copy it all again at every turn.

**Limits**, applied at every write: ``MAX_PER_FILE`` versions of one file, ``MAX_AGE_DAYS``,
``MAX_STORE_BYTES`` in all, oldest first. ``n`` is never used again: the index stays when
its versions are gone.

An id is ``<key>-<n>``: matched against ``_ID`` before it reaches a file name, and no path
of a request ever does. Everything here blocks; callers run it on the single-worker
``canvas_session`` pool (the two save hooks do so themselves).

Public: ``NotVersioned``, ``Stale``, ``changed_outputs``, ``untracked``,
``save_after_turn``, ``save_for_comments``, ``version_at``, ``before_user_save``, ``after_user_save``, ``history``,
``history_now``, ``find``,
``restore``, ``prune``, ``store_dir``, the limits, ``DOCUMENTS``.
"""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import re
import secrets
import stat
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Optional

from core.saved_copies import SourceChanged, copy_verified, locked, put_back, sha256_file

logger = logging.getLogger(__name__)

MAX_PER_FILE = 20
MAX_AGE_DAYS = 30
MAX_STORE_BYTES = 500 * 1024 * 1024
MAX_FILE_BYTES = 20 * 1024 * 1024
#: a file changed this recently may change again without its stats moving (the clock tick
#: of a file system: some keep whole seconds)
_RACY_NS = 2_000_000_000
_ID = re.compile(r"([0-9a-f]{32})-([1-9][0-9]{0,8})")


def _documents() -> frozenset:
    from core.product_registry import _PRODUCT_EXTENSIONS
    return _PRODUCT_EXTENSIONS | {".md", ".markdown", ".rst", ".txt", ".tsv"}


#: what people read and comment on, as opposed to source code
DOCUMENTS = _documents()


class NotVersioned(Exception):
    """The file gets no version; ``str(exc)`` says why."""


class Stale(Exception):
    """The file is not at the revision the caller read."""


@dataclass(frozen=True)
class Version:
    """One version found by its id: its facts, the file it is of, its copy."""
    id: str
    path: str
    entry: dict
    content: Path


# ── store ────────────────────────────────────────────────────────────────────

def store_dir() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / "output_versions"


def _key(real: str) -> str:
    return hashlib.sha256(os.fsencode(real)).hexdigest()[:32]


def _lock():
    return locked(store_dir() / ".lock")


#: index file -> ((mtime, size, inode), its record): an index is only ever replaced
_CACHE: dict = {}


def _load(key: str, root: Optional[str] = None) -> Optional[dict]:
    """The record of *key*, or None when there is none or its content is broken. Shared and
    cached: never changed by a caller. *root*: the store, for a caller that reads every
    record of it. Raises OSError when it cannot be read now: it is there, so nobody may
    write a new one over it."""
    p = os.path.join(root or str(store_dir()), key, "index.json")
    try:
        st = os.stat(p)
        sig = (st.st_mtime_ns, st.st_size, st.st_ino)
        hit = _CACHE.get(p)
        if hit and hit[0] == sig:
            return hit[1]
        with open(p, encoding="utf-8") as fh:
            rec = json.load(fh)
        if not (isinstance(rec, dict) and isinstance(rec.get("versions"), list)
                and isinstance(rec.get("path"), str) and isinstance(rec.get("next"), int)):
            raise ValueError("not a version index")
    except FileNotFoundError:
        return None
    except ValueError as exc:
        logger.warning("output_versions: broken index %s: %s", p, exc)
        return None
    if len(_CACHE) > 20000:
        _CACHE.clear()
    _CACHE[p] = (sig, rec)
    return rec


def _peek(key: str) -> Optional[dict]:
    """``_load`` for a reader: a record that cannot be read now is none."""
    try:
        return _load(key)
    except OSError as exc:
        logger.warning("output_versions: index of %s not read: %s", key, exc)
        return None


def _write(key: str, rec: dict) -> None:
    from core.run_lock import atomic_write_json
    atomic_write_json(store_dir() / key / "index.json", rec)


def _new_record(key: str, real: str) -> dict:
    """An empty record. Its first ``n`` is past any copy already there (an index that could
    not be read): an ``n`` is never given twice."""
    used = [int(p.name.split("-")[0]) for p in (store_dir() / key).glob("[0-9]*-*")
            if p.name.split("-")[0].isdigit()]
    return {"version": 1, "path": real, "next": max(used, default=0) + 1, "seen": None, "versions": []}


def _sig(st: os.stat_result) -> list:
    return [st.st_size, st.st_mtime_ns, st.st_ctime_ns]


def _stat(real: str) -> os.stat_result:
    try:
        st = os.stat(real)
    except OSError as exc:
        raise NotVersioned(f"cannot read the file ({exc.strerror or exc})") from exc
    if not stat.S_ISREG(st.st_mode):
        raise NotVersioned("not a regular file")
    if st.st_size > MAX_FILE_BYTES:
        raise NotVersioned(f"the file is over the {MAX_FILE_BYTES // (1024 * 1024)} MB limit")
    return st


def _save(real: str, *, by: str, why: Optional[dict] = None, turn_end: bool = False,
          person_edit: bool = False, seal: bool = True, protect: Iterable[str] = ()) -> Optional[dict]:
    """The file's content as its newest version; the newest entry afterwards (None only when
    *turn_end* finds content already seen whose version was pruned).

    *why* None: ``created`` for the file's first version, else ``turn``. *turn_end*: content
    equal to the last seen makes no version even when that version was pruned.
    *person_edit*: updates the newest version when it is an ``open`` one of the person's.
    *seal*: closes that open version, so the next save makes a new one. Raises
    ``NotVersioned`` or ``SourceChanged``, and ``OSError``."""
    key = _key(real)
    with _lock():
        before = _stat(real)
        old = _load(key)
        rec = copy.deepcopy(old) if old else _new_record(key, real)
        versions = rec["versions"]
        newest = versions[-1] if versions else None
        digest = sha256_file(real)
        changed_at = max(before.st_mtime_ns, before.st_ctime_ns)
        dropped = None
        saved_id = None
        if not (newest and newest["sha256"] == digest) and not (
                turn_end and (rec["seen"] or {}).get("sha256") == digest):
            merge = person_edit and newest is not None and bool(newest.get("open"))
            n = newest["n"] if merge else rec["next"]
            name = _copy_in(key, n, real, digest)
            entry = {"n": n, "by": by, "at": datetime.now(timezone.utc).isoformat(), "ts": time.time(),
                     "since": changed_at / 1e9,       # the content's time, not the copy's (version_at)
                     "size": before.st_size, "mode": stat.S_IMODE(before.st_mode), "sha256": digest,
                     "file": name,
                     "why": why or {"kind": "created" if n == 1 else "turn"}}
            if merge:
                dropped, versions[-1] = newest["file"], entry
                entry["opened"] = newest.get("opened", newest["since"])
                entry["why"] = {**entry["why"], "count": int(newest["why"].get("count") or 1) + 1}
            else:
                versions.append(entry)
                rec["next"] = n + 1
            if person_edit:
                entry["open"] = True
            newest, saved_id = entry, f"{key}-{n}"
        if seal and newest is not None:
            newest.pop("open", None)
        try:
            after = _sig(os.stat(real))
        except OSError:                # gone since it was copied: the copy stands
            after = None
        trusted = after == _sig(before) and time.time_ns() - changed_at > _RACY_NS
        rec["seen"] = {"stat": after if trusted else None, "sha256": digest}
        if rec != old:
            (store_dir() / key).mkdir(parents=True, exist_ok=True)
            try:
                _write(key, rec)
            except OSError:            # no room for the index: leave no copy behind either
                if saved_id:
                    (store_dir() / key / newest["file"]).unlink(missing_ok=True)
                raise
        if dropped:
            (store_dir() / key / dropped).unlink(missing_ok=True)
        if saved_id:
            try:
                _prune({saved_id, *protect})
            except OSError as exc:     # a failed prune never undoes a made version
                logger.warning("output_versions: prune failed: %s", exc)
        return dict(newest) if newest is not None else None


def _copy_in(key: str, n: int, real: str, digest: str) -> str:
    """Copy the file into the store; the copy's name. Nothing names it until the index does."""
    d = store_dir() / key
    d.mkdir(parents=True, exist_ok=True)
    name = f"{n}-{secrets.token_hex(4)}"
    tmp = d / f".tmp-{name}"
    try:
        os.close(os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        copy_verified(real, tmp, digest)
        os.replace(tmp, d / name)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return name


# ── limits ───────────────────────────────────────────────────────────────────

_SWEPT: set = set()        # the stores whose leftovers this process removed


def prune(now: Optional[float] = None) -> list:
    """Apply the limits; the ids removed. Every save does it."""
    if not store_dir().is_dir():
        return []
    with _lock():
        return _prune((), now)


def _prune(protect: Iterable[str], now: Optional[float] = None) -> list:
    """``prune`` with the lock held; the ids in *protect* stay."""
    now = time.time() if now is None else now
    keep, root = set(protect), store_dir()
    sweep = str(root) not in _SWEPT
    rows = []                                      # (ts, size, key, n) of what the first two limits keep
    drop: dict = {}                                # key -> {n}
    for d in os.scandir(root):
        if d.name.startswith(".") or not d.is_dir(follow_symlinks=False):
            continue
        try:
            rec = _load(d.name, str(root))
        except OSError:
            rec = None
        if rec is None:
            continue
        if sweep:
            named = {"index.json", *(v["file"] for v in rec["versions"])}
            for f in os.scandir(d.path):           # the lock is held: nobody is mid-copy
                if f.name not in named:
                    Path(f.path).unlink(missing_ok=True)
        over = len(rec["versions"]) - MAX_PER_FILE
        for i, v in enumerate(rec["versions"]):
            if (i < over or now - v["ts"] > MAX_AGE_DAYS * 86400) and f"{d.name}-{v['n']}" not in keep:
                drop.setdefault(d.name, set()).add(v["n"])
            else:
                rows.append((v["ts"], v["size"], d.name, v["n"]))
    _SWEPT.add(str(root))
    total = sum(row[1] for row in rows)
    for _ts, size, key, n in sorted(rows) if total > MAX_STORE_BYTES else ():
        if total <= MAX_STORE_BYTES:
            break
        if f"{key}-{n}" not in keep:
            drop.setdefault(key, set()).add(n)
            total -= size
    removed = []
    for key, ns in drop.items():
        rec = copy.deepcopy(_load(key))
        gone = [v for v in rec["versions"] if v["n"] in ns]
        rec["versions"] = [v for v in rec["versions"] if v["n"] not in ns]
        _write(key, rec)                           # first: a crash leaves a copy, not a gap
        for v in gone:
            (root / key / v["file"]).unlink(missing_ok=True)
            removed.append(f"{key}-{v['n']}")
    return removed


# ── which files ──────────────────────────────────────────────────────────────

def _code_by_repo(paths: Iterable[str]) -> dict:
    """{repository: files} of those of *paths* (real paths) that are source code in a
    repository outside the workspace: git has to say whether it tracks them."""
    from core.canvas_session import _repo_root
    from core.project_registry import get_swarmws
    workspace = os.path.realpath(str(get_swarmws())) + os.sep
    by_root: dict = {}
    for p in paths:
        if p.startswith(workspace) or os.path.splitext(p)[1].lower() in DOCUMENTS:
            continue
        root = _repo_root(os.path.dirname(p))
        if root:
            by_root.setdefault(root, []).append(p)
    return by_root


def untracked(root: str, files: list) -> list:
    """Those of *files* git does not track in the repository *root*: the ones that may be
    versioned. One ``git ls-files``. When git cannot say, none."""
    from core.run_worktree import WorktreeError, git
    rels = {os.path.relpath(p, root).replace(os.sep, "/"): p for p in files}
    try:
        r = git(root, "ls-files", "-z", "--", *rels, env={"GIT_LITERAL_PATHSPECS": "1"}, timeout=10)
    except WorktreeError as exc:
        logger.warning("output_versions: git ls-files in %s: %s", root, exc)
        return []
    if r.returncode != 0:
        return []
    tracked = set(r.stdout.split("\0"))
    return [p for rel, p in rels.items() if rel not in tracked]


def _tracked_code(real: str) -> bool:
    return any(not untracked(root, files) for root, files in _code_by_repo([real]).items())


def _listed(session_id: str) -> list:
    """The real paths of the files the session lists, each once."""
    from core import session_outputs
    return list(dict.fromkeys(os.path.realpath(r["absolutePath"])
                              for r in session_outputs.read(session_id)["rows"]
                              if os.path.isabs(str(r.get("absolutePath") or ""))))


def changed_outputs(session_id: str) -> tuple:
    """``(files, {repository: files})``: the listed files the end of a turn has to look into
    (there, small enough, and not with the stats of the last look), and apart those that are
    code in an outside repository, of which only the ``untracked`` get a version. Reads no
    file's content and runs no git."""
    out = []
    for real in _listed(session_id):
        try:
            st = _stat(real)
        except NotVersioned:
            continue
        rec = _peek(_key(real))
        if rec is not None and (rec["seen"] or {}).get("stat") == _sig(st) \
                and not (rec["versions"] and rec["versions"][-1].get("open")):
            continue
        out.append(real)
    by_repo = _code_by_repo(out)
    code = {p for files in by_repo.values() for p in files}
    return [p for p in out if p not in code], by_repo


def save_after_turn(real: str, comments: int = 0) -> None:
    """One file of the turn-end pass (from ``changed_outputs``). *comments*: how many
    comments on it the turn read."""
    try:
        _save(real, by="swarm", turn_end=True,
              why={"kind": "comments", "count": comments} if comments else None)
    except (NotVersioned, SourceChanged) as exc:   # gone, grown, or being written: next turn
        logger.debug("output_versions: no version of %s: %s", real, exc)


def save_for_comments(path: str) -> Optional[str]:
    """The id of the version a batch of comments is about (made when the content is not
    the newest version's), or None when the file gets none."""
    real = os.path.realpath(path)
    try:
        if _tracked_code(real):
            return None
        return f"{_key(real)}-{_save(real, by='swarm')['n']}"
    except (NotVersioned, SourceChanged, OSError) as exc:
        logger.info("output_versions: no version of %s for its comments: %s", real, exc)
        return None


def version_at(path: str, at: datetime) -> Optional[str]:
    """The id of the version that holds what the file was at *at*: the newest whose content
    was written by then, whenever it was copied. None when there is none, and when the
    person's later save took its place in the same version. Content that was written over
    before anybody copied it is not known here: the version before it is the answer then."""
    key, t = _key(os.path.realpath(path)), at.timestamp()
    rec = _peek(key)
    for v in reversed(rec["versions"] if rec else ()):
        if v["since"] <= t:
            return f"{key}-{v['n']}"
        if v.get("opened", v["since"]) <= t:
            return None
    return None


# ── a person's save ──────────────────────────────────────────────────────────

def _wanted(real: str, session_id: Optional[str]) -> bool:
    """A listed output: of this session, or one that has versions already."""
    if _load(_key(real)) is None and not (session_id and real in _listed(session_id)):
        return False
    return not _tracked_code(real)


def _user_save(path: str, session_id: Optional[str], after: bool) -> None:
    real = os.path.realpath(path)
    if not os.path.isfile(real) or not _wanted(real, session_id):
        return
    if after:
        _save(real, by="person", why={"kind": "edit"}, person_edit=True, seal=False)
    else:
        _save(real, by="swarm", seal=False)


async def _on_user_save(path: "str | Path", session_id: object, actor: str, after: bool) -> None:
    if actor != "user":
        return           # an agent's or a job's write: the end of the turn sees it
    from core import executors
    try:
        await executors.run_in("canvas_session", _user_save, str(path),
                               session_id if isinstance(session_id, str) else None, after)
    except (NotVersioned, SourceChanged) as exc:
        logger.debug("output_versions: no version of %s: %s", path, exc)
    except Exception:  # noqa: BLE001 — a version is a convenience: the person's save goes on
        logger.warning("output_versions: the version of a save of %s failed", path, exc_info=True)


async def before_user_save(path: "str | Path", session_id: object, actor: str) -> None:
    """Call before a person's save writes *path*: what is on disk becomes a version when it
    is not the newest one. *actor*: ``caller_identity.journal_actor``; only the person's
    saves are versioned here. Never raises."""
    await _on_user_save(path, session_id, actor, after=False)


async def after_user_save(path: "str | Path", session_id: object, actor: str) -> None:
    """Call after the save was written. Never raises."""
    await _on_user_save(path, session_id, actor, after=True)


# ── reading and restoring ────────────────────────────────────────────────────

def _revision(real: str) -> str:
    """sha256 of the file ("" when there is none): GET /workspace/file's ``revision``."""
    try:
        return sha256_file(real)
    except FileNotFoundError:
        return ""


def _public(key: str, v: dict, current: bool) -> dict:
    return {"id": f"{key}-{v['n']}", "n": v["n"], "by": v["by"], "why": v["why"], "at": v["at"],
            "size": v["size"], "revision": v["sha256"], "current": current}


def history(path: str) -> list:
    """``history_now``'s versions."""
    return history_now(path)[0]


def history_now(path: str) -> tuple:
    """``(versions, revision)``: the file's versions, newest first, and the file's revision
    now ("" when it is gone or too large for a version). ``current``: the newest whose content
    is the file's now (none after a change no version holds yet)."""
    real = os.path.realpath(path)
    key = _key(real)
    rec = _peek(key)
    if rec is None or not rec["versions"]:
        return [], ""
    try:
        now = _revision(real) if os.path.getsize(real) <= MAX_FILE_BYTES else ""
    except OSError:
        now = ""
    revision = now
    out = []
    for v in reversed(rec["versions"]):
        current = bool(now) and v["sha256"] == now
        out.append(_public(key, v, current))
        now = "" if current else now
    return out, revision


def find(version_id: str) -> Optional[Version]:
    """The version *version_id* names, or None (also for anything that is not an id)."""
    m = _ID.fullmatch(version_id) if isinstance(version_id, str) else None
    rec = _peek(m.group(1)) if m else None
    for v in rec["versions"] if rec else ():
        if v["n"] == int(m.group(2)):
            return Version(version_id, rec["path"], dict(v), store_dir() / m.group(1) / v["file"])
    return None


def restore(version_id: str, expected_revision: str, *, by: str = "person",
            write: Optional[Callable[[bytes], object]] = None) -> dict:
    """Put a version's content back over its file: ``{revision, version}``. The current
    content is a version first, so a restore can be undone, and the restored content is a
    new one. ``Stale`` when the file is not at *expected_revision* ("" = no file);
    ``NotVersioned`` when the current content cannot be kept (nothing is written then);
    ``LookupError`` for an unknown id. ``version`` is None when the file is restored but its
    new version could not be made (a writer changed it again, the disk is full). *write*: writes the content itself (a governed
    file's journaled edit) and raises when it refuses. The caller decides who may write."""
    v = find(version_id)
    if v is None:
        raise LookupError(version_id)
    if _revision(v.path) != expected_revision:
        raise Stale(v.path)
    mode = v.entry["mode"]
    if expected_revision:
        mode = stat.S_IMODE(os.stat(v.path).st_mode)
        _save(v.path, by="swarm", protect={version_id})

    def unchanged() -> None:
        if _revision(v.path) != expected_revision:
            raise Stale(v.path)

    if v.entry["sha256"] != expected_revision:
        if write is not None:
            write(v.content.read_bytes())
        else:
            put_back(v.content, v.path, mode=mode, before=unchanged)
    try:
        made = _save(v.path, by=by, why={"kind": "restore", "n": v.entry["n"]})
    except (NotVersioned, SourceChanged, OSError) as exc:      # the restore itself is done
        logger.warning("output_versions: no version of the restored %s: %s", v.path, exc)
        return {"revision": _revision(v.path), "version": None}
    return {"revision": made["sha256"], "version": _public(_key(v.path), made, True)}
