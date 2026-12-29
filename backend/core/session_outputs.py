"""session_outputs — which files each chat session produced (the Canvas Artifacts tab).

The ONE record of "session S wrote file F", so the Canvas reads a single source: live rows
and a reloaded / restarted session come from the same file. Written by the backend as the
turn runs, on every ``file_changed`` of a rail kind (session_router); when the workspace
watcher gives a file a program wrote to the chat that made it (core/surface_injection); and
at a turn's end for the files its answer hands over (core/answer_outputs).
It records attribution only. WHAT a file is (product role, label, favorite) stays with
the workspace product catalog (core/product_registry); canvas_session joins the two.
The files a Hive run brought back are recorded for the session that answers for the run
(core/hive_files ``list_outputs``).

Store: ``<app data>/state/canvas_sessions/<session_id>.json`` (outside SwarmWS, so the
workspace watcher never sees its writes), one small file per session:
``{"version": 1, "rows": {absolutePath: {path, absolutePath, kind, firstAt, lastAt,
writes, deleted, baseRef?, unproven?}}, "backfilled": bool}``. Writes are flock-serialized and
atomic (temp + replace). At most MAX_ROWS rows per session (oldest lastAt dropped).

Ordering contract: ``record`` and ``read`` run on the single-worker ``canvas_session``
pool (core/executors) and a writer SUBMITS the write (``submit``) before the event goes to
the client; a refresh the client sends on that event is queued behind the write, so it
always sees the row.

Beside each record, core/canvas_comments keeps the session's review comments
(``<session_id>.comments.json``); core/output_versions keeps the versions of the listed
files, per file, in a directory of its own.

``unproven``: the session may not be the file's writer (its answer named the file, or another
session worked there too); such a row never keeps another session from listing the file.

Kinds recorded = the rail kinds (frontend railSsot.isRailKind): content, knowledge,
source-final, external-diff, external-nodiff. A ``deleted`` operation marks the row
(the rail shows it struck through); a later write clears the mark.

Public: ``record``, ``submit``, ``read``, ``listed_elsewhere``, ``backfill``, ``forget``, ``external_paths``, ``RAIL_KINDS``, ``MAX_ROWS``, ``store_dir``.
"""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

logger = logging.getLogger(__name__)

RAIL_KINDS = frozenset({"content", "knowledge", "source-final", "external-diff", "external-nodiff"})
MAX_ROWS = 300
_VERSION = 1
_SID = re.compile(r"[A-Za-z0-9_.:-]{1,128}")


def store_dir() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / "state" / "canvas_sessions"


def _path(session_id: str) -> Optional[Path]:
    if not isinstance(session_id, str) or not _SID.fullmatch(session_id) or session_id.startswith("."):
        return None
    return store_dir() / f"{session_id}.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load(p: Path) -> dict:
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("rows"), dict):
            return data
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as exc:
        logger.warning("session_outputs: unreadable %s: %s", p, exc)
    return {"version": _VERSION, "rows": {}}


def _mutate(session_id: str, fn) -> None:
    p = _path(session_id)
    if p is None:
        return
    from utils.file_lock import flock_exclusive, flock_unlock
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p.with_name(f".{p.name}.lock"), "w") as lock:
        flock_exclusive(lock)
        try:
            data = _load(p)
            if fn(data) is False:
                return
            rows = data["rows"]
            if len(rows) > MAX_ROWS:
                for key in sorted(rows, key=lambda k: rows[k].get("lastAt", ""))[: len(rows) - MAX_ROWS]:
                    rows.pop(key)
            fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=f".{p.stem}-", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False)
                os.replace(tmp, p)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise
        finally:
            flock_unlock(lock)


def _apply(rows: dict, ev: dict, at: str) -> bool:
    """Fold one file_changed event into *rows*; False when it is not a rail row."""
    ap = ev.get("absolutePath") or ev.get("path")
    if not isinstance(ap, str) or not ap:
        return False
    if ev.get("operation") == "deleted":
        row = rows.get(ap)
        if row is None:
            return False
        row.update(deleted=True, lastAt=at)
        return True
    if ev.get("kind") not in RAIL_KINDS:
        return False
    row = rows.get(ap)
    if row is None:
        row = rows[ap] = {"path": str(ev.get("path") or ap), "absolutePath": ap, "kind": ev["kind"],
                          "firstAt": at, "lastAt": at, "writes": 0, "deleted": False}
    row.update(kind=ev["kind"], lastAt=at, deleted=False, writes=row.get("writes", 0) + 1)
    if isinstance(ev.get("baseRef"), str) and ev["baseRef"]:
        row["baseRef"] = ev["baseRef"]
    if ev.get("unproven"):
        row["unproven"] = True
    else:
        row.pop("unproven", None)
    return True


def record(session_id: str, events: Iterable[dict], at: Optional[str] = None, *,
           only_new: bool = False) -> None:
    """Record the rail rows of *events* (file_changed dicts) for *session_id*. *only_new*:
    a file already listed keeps its row as it is (it was named, not written). Blocking."""
    evs = [e for e in events if isinstance(e, dict)]
    if not evs:
        return
    stamp = at or _now()

    def fn(data: dict):
        changed = False
        for ev in evs:
            row = data["rows"].get(ev.get("absolutePath")) if only_new else None
            if row is None or row.get("deleted"):
                changed = _apply(data["rows"], ev, stamp) or changed
        return changed

    _mutate(session_id, fn)


def submit(session_id: str, events: Iterable[dict], *, only_new: bool = False) -> None:
    """``record`` on the single-worker canvas_session pool, not waited for: the stream does
    not wait on disk, and a failure only costs a Canvas row. pool.submit, not
    loop.run_in_executor: the write must not depend on the loop being alive when it
    completes; FIFO order is the pool's."""
    from core import executors
    fut = executors.get_pool("canvas_session").submit(
        lambda evs: record(session_id, evs, only_new=only_new), [dict(e) for e in events])
    fut.add_done_callback(_log_failure)


def _log_failure(fut) -> None:
    """Done-callback of a record write (a concurrent.futures.Future)."""
    if not fut.cancelled() and fut.exception() is not None:
        logger.warning("canvas record write failed: %s", fut.exception())


def read(session_id: str) -> dict:
    """``{"rows": [...], "backfilled": bool}`` (rows newest lastAt first). Blocking."""
    p = _path(session_id)
    data = _load(p) if p else {"rows": {}}
    rows = sorted(data["rows"].values(), key=lambda r: r.get("lastAt", ""), reverse=True)
    return {"rows": rows, "backfilled": bool(data.get("backfilled"))}


def backfill(session_id: str, turns: Iterable[tuple[str, list[dict]]]) -> None:
    """One-time import for a session recorded before this store existed: *turns* are
    ``(created_at, turn_deliverables files)`` oldest first. Rows already recorded live
    win; marks the session backfilled so it never runs again. Blocking."""
    turns = list(turns)
    p = _path(session_id)
    if p is None or (not p.exists() and not any(files for _at, files in turns)):
        return    # nothing to import and no record: create nothing (re-checked next read)

    def fn(data: dict):
        if data.get("backfilled"):
            return False
        live = set(data["rows"])
        for at, files in turns:
            for f in files:
                ap = f.get("absolutePath") or f.get("path") if isinstance(f, dict) else None
                if ap and ap not in live:
                    _apply(data["rows"], {**f, "operation": "written"}, str(at))
        data["backfilled"] = True
        return True

    _mutate(session_id, fn)


def listed_elsewhere(session_id: str, changed: dict[str, float]) -> set[str]:
    """Which of the files *changed* (absolute path -> when it last changed, epoch) another
    session's record holds a write of at or after that time: that change is the other
    session's (an ``unproven`` row says no such thing). Reads only the records written since the oldest of them. Blocking."""
    out: set[str] = set()
    own, since = _path(session_id), min(changed.values(), default=0.0)
    try:
        records = [p for p in store_dir().glob("*.json") if p != own and not p.name.startswith(".")]
    except OSError:
        return out
    for p in records:
        try:
            if p.stat().st_mtime < since:
                continue
        except OSError:
            continue
        for ap, row in _load(p)["rows"].items() if not p.name.endswith(".comments.json") else ():
            if ap not in changed or row.get("deleted") or row.get("unproven"):
                continue
            try:
                if datetime.fromisoformat(str(row.get("lastAt"))).timestamp() >= changed[ap]:
                    out.add(ap)
            except ValueError:
                continue
    return out


EXTERNAL_KINDS = frozenset({"external-diff", "external-nodiff"})


def external_paths(session_id: str) -> set[str]:
    """Resolved absolute paths of the session's external rows (outside SwarmWS):
    the paths the live emit gate admitted for this session (session_registry.
    surfaced_paths), kept across a restart for GET /workspace/file. Blocking."""
    out = set()
    for r in read(session_id)["rows"]:
        if r.get("kind") in EXTERNAL_KINDS:
            try:
                out.add(str(Path(r["absolutePath"]).resolve()))
            except (OSError, RuntimeError, KeyError):
                continue
    return out


def forget(session_id: str) -> None:
    """Delete a session's record (the session was deleted). Blocking, never raises."""
    p = _path(session_id)
    if p is None:
        return
    for q in (p, p.with_name(f".{p.name}.lock")):
        try:
            q.unlink(missing_ok=True)
        except OSError:
            logger.debug("session_outputs: could not remove %s", q, exc_info=True)
