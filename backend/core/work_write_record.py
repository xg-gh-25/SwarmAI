"""work_write_record — what agent sessions wrote into Pollinate work folders.

Who wrote a change to a work's source is decided by a record the product keeps, not by
looking at the bytes (docs/Pollinate-Content-Engine.md §5): a person's edit in the app or
an editor is no agent tool call, so it never reaches these hooks, and an agent's write is
recorded with what the file held before and after it. ``work.py open`` and ``cut``
(backend/skills/s_pollinate/scripts/work.py) read the record to tell an agent's direct
edit of the source from the person's.

Why a record of its own: the records the product already keeps cannot say which slide
an agent wrote. The session's Canvas record (core/session_outputs) is per file, without
content, filtered by display kind, and lives under the app data dir a skill script
cannot resolve; the transcript has the tool's input but not the file before an Edit or a
Bash command; the turn's changes card (core/turn_changes) covers code repos only and is
made when the turn ends, after ``cut`` ran; ``_files_written`` (runtime_hooks.file_tracker)
is in memory and has no content.

What is recorded: a Write / Edit / MultiEdit / NotebookEdit of a file, and a Bash command
that names a file (a parsed write target such as ``>``, ``tee``, ``cp``/``mv`` destination
or ``sed -i`` file, or a word or glob of the command that resolves to it; a parsed target
that is a folder covers the files directly in it), when the file lies in a work folder
(an ancestor folder with a schema-1 ``work.json``; dot paths, ``out/`` and ``review/``
are not the source) and its content differs after the call. Not seen: a Bash command
that writes the source without naming the file (a script that holds the path, a path
built at run time, a recursive copy into a folder); such a change is the person's, as
before this record existed. A person's save that lands while an agent command naming the
same file runs would look like the agent's write: an entry whose before-read and
after-read lie more than ``UNSURE_AFTER_S`` apart (the call waited for an approval, which
comes after PreToolUse, or ran long) is marked ``unsure``, and work.py then refuses to take
that file apart rather than put anything back. A shorter window is accepted; ``cut`` keeps
whatever it puts back in the version, so nothing is lost.

Store: ``<work>/.pollinate-writes/`` — ``log.jsonl``, one JSON object per write
(``{"v": 1, "t": epoch, "at": iso, "session", "tool", "file": path relative to the work,
"before": sha256|null, "after": sha256|null, "before_kept": bool, "after_kept": bool,
"unsure": true and "waited_s" when the call took long}``; null = the file did not exist), ``blobs/<sha256>`` with the contents (not kept beyond
``MAX_BLOB_BYTES``), and a ``.gitignore`` of ``*`` so the folder never enters git. The
newest ``KEEP_ENTRIES`` are kept; blobs no entry names are removed then. Nothing is
written through a symlink (the folder, ``blobs/`` and every file in it), and a glob of a
command is expanded only below a work folder, within ``SNAPSHOT_BUDGET_S``.

The hooks never deny, never change a call and add nothing to its context. Their file
work runs on the dedicated ``work_writes`` pool, bounded by ``HOOK_TIMEOUT_S``; any error
or timeout records nothing (fail-open). This defends against a mistaken or injected agent
edit, not against an agent forging the record (any writer of the folder can).

Public: ``create_work_write_hooks``, ``work_of``, ``bash_paths``, ``snapshot``,
``record``, ``RECORD_DIR``, ``POOL``.
"""
from __future__ import annotations

import asyncio
import glob
import hashlib
import itertools
import json
import logging
import os
import re
import tempfile
import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any, Optional

logger = logging.getLogger(__name__)

RECORD_DIR = ".pollinate-writes"
LOG = "log.jsonl"
BLOBS = "blobs"
POOL = "work_writes"
#: one side of a write larger than this is hashed, not kept (work.py then cannot take
#: the file apart and refuses the cut while the file still holds that write)
MAX_BLOB_BYTES = 8 * 1024 * 1024
#: before-contents held in memory for one call, and for all pending calls together
MAX_CALL_BYTES = 32 * 1024 * 1024
MAX_PENDING_BYTES = 64 * 1024 * 1024
MAX_PENDING = 64
PENDING_STALE_S = 3600.0
MAX_FILES_PER_CALL = 32
MAX_CANDIDATES = 128
MAX_GLOB = 64
MAX_ANCESTORS = 32
MAX_WORK_JSON = 1024 * 1024
KEEP_ENTRIES = 200
COMPACT_AT = 400
HOOK_TIMEOUT_S = 3.0
#: the snapshot's own time budget: it stops looking at more files after this
SNAPSHOT_BUDGET_S = 1.0
#: a call whose before-read and after-read lie further apart than this may have waited
#: for an approval (PreToolUse runs before it) or run long: a person's save in between
#: cannot be told from the call's write, so the entry says ``unsure`` and work.py refuses
#: to take its content apart instead of putting anything back
UNSURE_AFTER_S = 10.0
TOOLS = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit", "Bash"})
#: the hooks' matcher: its own group string, so it is chained with no other hook
MATCHER = "Edit|Write|MultiEdit|NotebookEdit|Bash"
_NOT_SOURCE = ("out", "review")
_WORD_RE = re.compile(r"[^\s'\"`;|&<>(){}=,]+")
_GLOB_CHARS = re.compile(r"[*?\[]")

_work_cache: "OrderedDict[str, tuple]" = OrderedDict()
_work_cache_lock = threading.Lock()


# ── where a path belongs ───────────────────────────────────────────────────

def _is_work(folder: str) -> bool:
    """A folder with a schema-1 work.json (cached by the file's mtime and size)."""
    path = os.path.join(folder, "work.json")
    try:
        st = os.stat(path)
    except OSError:
        return False
    if not os.path.isfile(path) or st.st_size > MAX_WORK_JSON:
        return False
    stamp = (st.st_mtime_ns, st.st_size)
    with _work_cache_lock:
        hit = _work_cache.get(folder)
        if hit is not None and hit[0] == stamp:
            return hit[1]
    try:
        with open(path, "rb") as fh:
            data = json.loads(fh.read())
        ok = isinstance(data, dict) and data.get("schema") == 1 and isinstance(data.get("kind"), str)
    except (OSError, ValueError):
        ok = False
    with _work_cache_lock:
        _work_cache[folder] = (stamp, ok)
        while len(_work_cache) > 256:
            _work_cache.popitem(last=False)
    return ok


def _work_folder(start: str, memo: dict) -> Optional[str]:
    """The nearest ancestor of folder *start* (itself included) that is a work."""
    seen, folder, found = [], start, None
    for _ in range(MAX_ANCESTORS):
        if folder in memo:
            found = memo[folder]
            break
        seen.append(folder)
        if _is_work(folder):
            found = folder
            break
        parent = os.path.dirname(folder)
        if parent == folder:
            break
        folder = parent
    for s in seen:
        memo[s] = found
    return found


def work_of(path: str, memo: Optional[dict] = None) -> Optional[tuple]:
    """``(work folder, path relative to it)`` for a real path that may be part of a work's
    source, else None (not in a work, a dot path, out/ or review/, the work.json itself)."""
    memo = {} if memo is None else memo
    work = _work_folder(os.path.dirname(path), memo)
    if work is None:
        return None
    rel = os.path.relpath(path, work)
    parts = rel.replace(os.sep, "/").split("/")
    if rel.startswith("..") or any(p.startswith(".") for p in parts) or parts[0] in _NOT_SOURCE:
        return None
    if parts == ["work.json"]:
        return None
    return work, "/".join(parts)


def _resolve(raw: str, cwd: str) -> Optional[str]:
    raw = os.path.expanduser(raw)
    if not os.path.isabs(raw):
        if not cwd or not os.path.isabs(cwd):
            return None
        raw = os.path.join(cwd, raw)
    try:
        return os.path.realpath(raw)
    except (OSError, ValueError):
        return None


def bash_paths(command: str, cwd: str) -> list:
    """The real paths of the files a Bash command names (see the module doc), at most
    ``MAX_CANDIDATES`` words looked at. Pure path work, no file is read."""
    from core.file_change_classifier import parse_bash_write_targets
    if not isinstance(command, str) or not command.strip():
        return []
    try:
        targets = parse_bash_write_targets(command)
    except Exception as exc:  # noqa: BLE001 — the words below still count
        logger.debug("work_write_record: write targets not parsed: %s", exc)
        targets = []
    cands, seen = [], set()
    for word, is_target in [(t, True) for t in targets] + [(w, False) for w in _WORD_RE.findall(command)]:
        if word in seen or len(word) > 1024:
            continue
        if not is_target and "/" not in word and "." not in word:
            continue
        seen.add(word)
        cands.append((word, is_target))
        if len(cands) >= MAX_CANDIDATES:
            break
    out, have, memo = [], set(), {}
    deadline = time.monotonic() + SNAPSHOT_BUDGET_S
    for word, is_target in cands:
        if time.monotonic() > deadline:
            break
        full = _resolve(word, cwd)
        if full is None:
            continue
        if _GLOB_CHARS.search(word):
            # expanded only below a work folder, and lazily: a broad glob (/*/*/*) never
            # walks the file system
            fixed = full[:_GLOB_CHARS.search(full).start()] if _GLOB_CHARS.search(full) else full
            prefix = fixed if fixed.endswith(os.sep) else os.path.dirname(fixed)
            prefix = prefix.rstrip(os.sep) or os.sep
            if _work_folder(prefix, memo) is None:
                continue
            matches = sorted(itertools.islice(glob.iglob(full), MAX_GLOB))
        else:
            matches = [full]
        for m in matches:
            real = os.path.realpath(m)
            if os.path.isdir(real):
                if not is_target:
                    continue        # a folder a command only names (work.py --dir D) is no write
                try:
                    names = sorted(os.listdir(real))[:MAX_FILES_PER_CALL]
                except OSError:
                    continue
                files = [os.path.join(real, n) for n in names if os.path.isfile(os.path.join(real, n))]
            else:
                files = [real]
            for f in files:
                if f not in have:
                    have.add(f)
                    out.append(f)
    return out


def _tool_paths(tool: str, tool_input: dict, cwd: str) -> list:
    if tool == "Bash":
        return bash_paths(tool_input.get("command") or "", cwd)
    raw = tool_input.get("notebook_path") if tool == "NotebookEdit" else tool_input.get("file_path")
    if not isinstance(raw, str) or not raw:
        return []
    full = _resolve(raw, cwd)
    return [full] if full else []


# ── before and after ───────────────────────────────────────────────────────

def _read(path: str, budget: int):
    """(sha256 | None when absent, bytes | None when not kept). A folder or unreadable
    path is treated as absent."""
    try:
        if not os.path.isfile(path):
            return None, None
        size = os.path.getsize(path)
        h = hashlib.sha256()
        if size <= min(MAX_BLOB_BYTES, budget):
            with open(path, "rb") as fh:
                data = fh.read()
            h.update(data)
            return h.hexdigest(), data
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest(), None
    except OSError:
        return None, None


def snapshot(tool: str, tool_input: dict, cwd: str) -> list:
    """Before a call: ``[{path, work, file, before, data}]`` for each file of a work the
    call names (at most ``MAX_FILES_PER_CALL``). Blocking; run it on ``POOL``."""
    if tool not in TOOLS or not isinstance(tool_input, dict):
        return []
    memo, snaps, budget = {}, [], MAX_CALL_BYTES
    started = time.monotonic()
    for path in _tool_paths(tool, tool_input, cwd):
        where = work_of(path, memo)
        if where is None:
            continue
        sha, data = _read(path, budget)
        if data is not None:
            budget -= len(data)
        snaps.append({"path": path, "work": where[0], "file": where[1], "before": sha, "data": data,
                      "read_at": time.monotonic()})
        if len(snaps) >= MAX_FILES_PER_CALL or time.monotonic() - started > SNAPSHOT_BUDGET_S:
            break
    return snaps


_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


def _open_plain(path: str, flags: int, mode: str):
    """Open a file of the record folder, never through a symlink (a planted link must not
    make the backend write a file elsewhere): O_NOFOLLOW where the OS has it, and a link
    is refused where it has not."""
    if os.path.islink(path):
        raise OSError(f"{path} is a symlink")
    fd = os.open(path, flags | _NOFOLLOW, 0o600)
    return os.fdopen(fd, mode, encoding=None if "b" in mode else "utf-8")


def _write_blob(blobs: str, sha: str, data: bytes) -> None:
    dest = os.path.join(blobs, sha)
    if os.path.isfile(dest) and not os.path.islink(dest):
        return
    fd, tmp = tempfile.mkstemp(prefix=".blob-", dir=blobs)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, dest)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _compact(rdir: str) -> None:
    """Keep the newest KEEP_ENTRIES lines; remove blobs no kept entry names. Under the lock."""
    log = os.path.join(rdir, LOG)
    with _open_plain(log, os.O_RDONLY, "rb") as fh:
        lines = fh.read().splitlines()
    if len(lines) <= COMPACT_AT:
        return
    keep = lines[-KEEP_ENTRIES:]
    fd, tmp = tempfile.mkstemp(prefix=".log-", dir=rdir)
    with os.fdopen(fd, "wb") as fh:
        fh.write(b"\n".join(keep) + b"\n")
    os.replace(tmp, log)
    named = set()
    for line in keep:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        named.update(v for v in (e.get("before"), e.get("after")) if isinstance(v, str))
    blobs = os.path.join(rdir, BLOBS)
    for name in os.listdir(blobs):
        if name not in named and not name.startswith("."):
            try:
                os.unlink(os.path.join(blobs, name))
            except OSError:
                pass


def _append(work: str, entries: list, blobs_data: dict) -> None:
    from utils.file_lock import flock_exclusive, flock_unlock
    rdir = os.path.join(work, RECORD_DIR)
    if os.path.islink(rdir) or (os.path.exists(rdir) and not os.path.isdir(rdir)):
        logger.warning("work_write_record: %s is not a plain folder; nothing recorded", rdir)
        return
    blobs = os.path.join(rdir, BLOBS)
    if os.path.islink(blobs) or (os.path.exists(blobs) and not os.path.isdir(blobs)):
        logger.warning("work_write_record: %s is not a plain folder; nothing recorded", blobs)
        return
    os.makedirs(blobs, exist_ok=True)
    if os.path.realpath(rdir) != os.path.join(os.path.realpath(work), RECORD_DIR):
        logger.warning("work_write_record: %s is not inside its work; nothing recorded", rdir)
        return
    ignore = os.path.join(rdir, ".gitignore")
    if not os.path.lexists(ignore):
        try:
            with _open_plain(ignore, os.O_WRONLY | os.O_CREAT | os.O_EXCL, "w") as fh:
                fh.write("*\n")
        except FileExistsError:
            pass                # another session made it just now
    with _open_plain(os.path.join(rdir, ".lock"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, "a") as lock:
        flock_exclusive(lock)
        try:
            # blobs under the lock too: a compaction (also under it) never removes a blob
            # whose entry is not in the log yet
            for sha, data in blobs_data.items():
                _write_blob(blobs, sha, data)
            with _open_plain(os.path.join(rdir, LOG), os.O_WRONLY | os.O_CREAT | os.O_APPEND, "a") as fh:
                for e in entries:
                    fh.write(json.dumps(e, ensure_ascii=False) + "\n")
            _compact(rdir)
        finally:
            flock_unlock(lock)


def record(snaps: list, session: Optional[str], tool: str) -> list:
    """After a call: append an entry for each snapped file whose content changed; returns
    the entries. Blocking; run it on ``POOL``."""
    by_work: dict = {}
    for s in snaps:
        after, adata = _read(s["path"], MAX_BLOB_BYTES)
        if after == s["before"]:
            continue
        now = time.time()
        waited = time.monotonic() - s.get("read_at", time.monotonic())
        unsure = waited > UNSURE_AFTER_S
        entry = {"v": 1, "t": now,
                 "at": datetime.fromtimestamp(now, timezone.utc).isoformat(timespec="milliseconds"),
                 "session": session or None, "tool": tool, "file": s["file"],
                 "before": s["before"], "after": after,
                 "before_kept": s["before"] is None or s["data"] is not None,
                 "after_kept": after is None or adata is not None}
        if unsure:
            entry["unsure"] = True
            entry["waited_s"] = round(waited, 1)
        entries, blobs = by_work.setdefault(s["work"], ([], {}))
        entries.append(entry)
        if s["data"] is not None:
            blobs[s["before"]] = s["data"]
        if adata is not None:
            blobs[after] = adata
    out = []
    for work, (entries, blobs) in by_work.items():
        try:
            _append(work, entries, blobs)
            out.extend(entries)
        except OSError as exc:
            logger.warning("work_write_record: cannot record in %s: %s", work, exc)
    return out


# ── the hooks ──────────────────────────────────────────────────────────────

def create_work_write_hooks(session_context: "dict[str, Any]"):
    """``(pre, post)`` async hooks; ``post.for_event("PostToolUseFailure")`` gives the
    failure twin (a Bash command that fails may still have written). Never deny, never
    change the call, add no context; bounded and fail-open."""
    from core import executors

    pending: "OrderedDict[str, tuple]" = OrderedDict()
    lock = threading.Lock()

    def _sid() -> Optional[str]:
        sid = (session_context or {}).get("sdk_session_id")
        return sid if isinstance(sid, str) and sid else None

    def _size(snaps: list) -> int:
        return sum(len(s["data"]) for s in snaps if s["data"] is not None)

    async def pre(input_data: Any, tool_use_id: Any, context: Any) -> dict:
        try:
            if not isinstance(input_data, dict) or not tool_use_id:
                return {}
            tool = input_data.get("tool_name")
            tool_input = input_data.get("tool_input")
            if tool not in TOOLS or not isinstance(tool_input, dict):
                return {}
            cwd = input_data.get("cwd") or ""
            snaps = await asyncio.wait_for(
                executors.run_in(POOL, snapshot, tool, tool_input, cwd), timeout=HOOK_TIMEOUT_S)
            if not snaps:
                return {}
            now = time.monotonic()
            with lock:
                pending[str(tool_use_id)] = (now, tool, snaps)
                total = sum(_size(v[2]) for v in pending.values())
                while pending and (len(pending) > MAX_PENDING or total > MAX_PENDING_BYTES
                                   or now - next(iter(pending.values()))[0] > PENDING_STALE_S):
                    _k, old = pending.popitem(last=False)
                    total -= _size(old[2])
        except Exception:  # noqa: BLE001 — a record, never a reason to stop a call
            logger.debug("work_write_record pre failed open", exc_info=True)
        return {}

    def _make_post(event: str):
        async def post(input_data: Any, tool_use_id: Any, context: Any) -> dict:
            try:
                if not tool_use_id:
                    return {}
                with lock:
                    entry = pending.pop(str(tool_use_id), None)
                if entry is None:
                    return {}
                _at, tool, snaps = entry
                await asyncio.wait_for(
                    executors.run_in(POOL, record, snaps, _sid(), tool), timeout=HOOK_TIMEOUT_S)
            except Exception:  # noqa: BLE001 — fail-open
                logger.debug("work_write_record %s failed open", event, exc_info=True)
            return {}
        return post

    post = _make_post("PostToolUse")
    post.for_event = _make_post            # type: ignore[attr-defined]
    return pre, post
