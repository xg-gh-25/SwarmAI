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

What is recorded: every file of a work's source whose content an agent call changed, found
by comparing content, never by reading the command. Before each Write / Edit / MultiEdit /
NotebookEdit / Bash call the hook takes the content hashes of the source of every work the
call may touch, and after it compares them: a file whose content differs (changed, made or
removed) gets an entry. A work's source is ``src/`` for the standard layout (work.json's
``src`` under ``src/``), else the work folder without dot paths, ``out/``, ``review/`` and
``work.json``; at most ``MAX_TREE_FILES`` files. The works a Bash call may touch: the work
its working directory lies in; every work a path of the call lies in (a word of the command
that resolves to a path, ``D=/w/deck`` included); every work the same session met in an
earlier call (at most ``MAX_REMEMBERED``, whether or not a revision is open); and every work
of the Pollinate registry (``<workspace>/.pollinate/works.json``, ``registry_works``: at most
``MAX_REGISTERED_WORKS``, the most recently updated first), so a write through a shell
variable, a script that finds the work through the registry, or a move is seen whether or not
the command names the work. A change in a registered work the call neither names, runs in nor
met earlier is ``unsure`` (``unmet``): a person's save there while an unrelated call ran looks
exactly like a script's write, so work.py asks the person instead of putting anything back or
storing it as theirs (and asks nothing once the person saved the file again: the source no
longer holds that write). Such a change seen after a call longer than ``UNMET_MAX_S`` (a test
run, a render) is not recorded: that window holds the person's saves far likelier than a
script's. Of the registered works' sources one call hashes at most ``MAX_REGISTERED_FILES``
files, only their hashes (their entries are never taken apart). A Write / Edit / MultiEdit / NotebookEdit call touches the work its file
lies in. A file the call names outright is snapshotted too when it lies in a work outside its
source (``brief.md``). The hashes are kept per file with the
file's stat (inode, size, mtime, ctime), so a file whose stat did not change is not read
again: the cost of a call is a directory walk and a stat per source file (measured numbers
in ``create_work_write_hooks``). Write / Edit / MultiEdit / NotebookEdit change only the
file they name, so for them only that file is compared; the source walk is for Bash. A
change seen after an agent call is the agent's. A person's save that lands while an agent
call runs looks the same: an entry whose before-read and after-read lie more than
``UNSURE_AFTER_S`` apart (the call waited for an approval, which comes after PreToolUse, or
ran long), or ``UNSURE_UNNAMED_S`` for a file the command did not name, is marked
``unsure``, and work.py then refuses to take that file apart rather than put anything back.
A shorter window is accepted; ``cut`` keeps whatever it puts back in the version, so
nothing is lost.

Not seen: a write that lands after the call returned (a background or delayed command), a
tool outside these five (an MCP file writer), a work beyond the bounds above (more than
``MAX_WORKS_PER_CALL`` works the call names, ``MAX_REMEMBERED`` met works or
``MAX_REGISTERED_WORKS`` registered works, their files beyond ``MAX_REGISTERED_FILES``) or
not registered at all and not reached by the call, a change in an unmet registered work after
a call longer than ``UNMET_MAX_S``, a file beyond ``MAX_TREE_FILES`` of a source, the files the snapshot did not reach within
``SNAPSHOT_BUDGET_S``, and a new file when the walk stopped at a bound or its time budget
(then no file is taken as new). Such a change counts as the person's.

Store: ``<work>/.pollinate-writes/`` — ``log.jsonl``, one JSON object per write
(``{"v": 1, "t": epoch, "at": iso, "session", "tool", "file": path relative to the work,
"before": sha256|null, "after": sha256|null, "before_kept": bool, "after_kept": bool,
"unsure": true and "waited_s" when the call took long}``; null = the file did not exist), ``blobs/<sha256>`` with the contents (not kept beyond
``MAX_BLOB_BYTES``), and a ``.gitignore`` of ``*`` so the folder never enters git. The
newest ``KEEP_ENTRIES`` are kept; blobs no entry names are removed then. Nothing is
written through a symlink (the folder, ``blobs/`` and every file in it); a source walk
follows no symlinked folder, and a glob of a command is expanded only below a work folder,
within ``SNAPSHOT_BUDGET_S``.

The hooks never deny, never change a call and add nothing to its context. Their file
work runs on the dedicated ``work_writes`` pool, bounded by ``HOOK_TIMEOUT_S``; any error
or timeout records nothing (fail-open). This defends against a mistaken or injected agent
edit, not against an agent forging the record (any writer of the folder can).

Public: ``create_work_write_hooks``, ``work_of``, ``bash_paths``, ``call_works``,
``source_files``, ``snapshot``, ``record``, ``RECORD_DIR``, ``POOL``.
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
#: files of one work's source snapshotted around a call, and works per call
MAX_TREE_FILES = 256
MAX_TREE_DEPTH = 8
MAX_WORKS_PER_CALL = 4
#: works a session met, remembered so a later call is snapshotted for them
MAX_REMEMBERED = 16
#: works of the Pollinate registry snapshotted around a Bash call (the newest first), and
#: the files of theirs one call hashes at most (they stay within CACHE_MAX_ENTRIES, so an
#: unchanged registry costs a stat per file, never a re-read)
MAX_REGISTERED_WORKS = 64
MAX_REGISTERED_FILES = 1024
#: a change in a registered work the call never named, ran in or met, seen after a call
#: longer than this, is not recorded: the window held a person's saves far likelier than a
#: script's write (a long test run, a render), and the record would only make work.py ask
UNMET_MAX_S = 10.0
REGISTRY_REL = (".pollinate", "works.json")
MAX_REGISTRY_BYTES = 4 * 1024 * 1024
#: the per-file hash cache (content kept only for files up to MAX_BLOB_BYTES)
CACHE_MAX_BYTES = 64 * 1024 * 1024
CACHE_MAX_ENTRIES = 8192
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
#: the same for a file the Bash command does not name (seen by content only: a variable,
#: a script): its call was snapshotted because it runs in, names or met the work, so a
#: person's save while it ran (a render, a test run) is far likelier than for a command
#: that names the file. Past this the entry is ``unsure`` and work.py asks the person
#: instead of putting anything back; an agent's own quick write (sed through a variable,
#: a short script) stays certain.
UNSURE_UNNAMED_S = 1.0
TOOLS = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit", "Bash"})
#: the hooks' matcher: its own group string, so it is chained with no other hook
MATCHER = "Edit|Write|MultiEdit|NotebookEdit|Bash"
_NOT_SOURCE = ("out", "review")
_WORD_RE = re.compile(r"[^\s'\"`;|&<>(){}=,]+")
_GLOB_CHARS = re.compile(r"[*?\[]")

_work_cache: "OrderedDict[str, tuple]" = OrderedDict()
_work_cache_lock = threading.Lock()


# ── where a path belongs ───────────────────────────────────────────────────

def _work_meta(folder: str) -> Optional[dict]:
    """``{"open": bool, "src": str}`` for a folder with a schema-1 work.json, else None
    (cached by the file's mtime and size)."""
    path = os.path.join(folder, "work.json")
    try:
        st = os.stat(path)
    except OSError:
        return None
    if not os.path.isfile(path) or st.st_size > MAX_WORK_JSON:
        return None
    stamp = (st.st_mtime_ns, st.st_size)
    with _work_cache_lock:
        hit = _work_cache.get(folder)
        if hit is not None and hit[0] == stamp:
            return hit[1]
    try:
        with open(path, "rb") as fh:
            data = json.loads(fh.read())
        ok = isinstance(data, dict) and data.get("schema") == 1 and isinstance(data.get("kind"), str)
        meta = {"open": bool(data.get("open")), "src": data.get("src") if isinstance(data.get("src"), str) else ""} if ok else None
    except (OSError, ValueError):
        meta = None
    with _work_cache_lock:
        _work_cache[folder] = (stamp, meta)
        while len(_work_cache) > 256:
            _work_cache.popitem(last=False)
    return meta


def _is_work(folder: str) -> bool:
    """A folder with a schema-1 work.json."""
    return _work_meta(folder) is not None


_registry_cache: dict = {}
_registry_lock = threading.Lock()


def registry_works() -> list:
    """The real paths of the works the Pollinate registry lists, most recently updated first,
    at most ``MAX_REGISTERED_WORKS`` (each a folder with a schema-1 work.json). Read again only
    when the registry file's stat changed; a missing or invalid registry gives []."""
    try:
        from config import get_swarmws
        path = os.path.join(str(get_swarmws()), *REGISTRY_REL)
        st = os.stat(path)
    except (ImportError, OSError, RuntimeError, ValueError):   # no workspace or no registry
        return []
    if os.path.islink(path) or st.st_size > MAX_REGISTRY_BYTES:
        return []
    stamp = (path, st.st_mtime_ns, st.st_size, st.st_ino)
    with _registry_lock:
        listed = _registry_cache["works"] if _registry_cache.get("stamp") == stamp else None
    if listed is None:
        try:
            with open(path, "rb") as fh:
                data = json.loads(fh.read())
            rows = [w for w in data.get("works") or [] if isinstance(w, dict) and isinstance(w.get("path"), str)]
        except (OSError, ValueError, AttributeError):
            rows = []
        rows.sort(key=lambda w: str(w.get("updated") or ""), reverse=True)
        listed = []
        for w in rows:
            # registry rows are data any writer of the workspace can plant: a row that is no
            # usable path is skipped, never a reason to lose the rest of the record
            if "\x00" in w["path"] or not os.path.isabs(w["path"]):
                continue
            try:
                real = os.path.realpath(w["path"])
            except (OSError, ValueError):
                continue
            if real not in listed:
                listed.append(real)
        with _registry_lock:
            _registry_cache.update(stamp=stamp, works=listed)
    out = []
    for w in listed:
        if len(out) >= MAX_REGISTERED_WORKS:
            break
        if _is_work(w):
            out.append(w)
    return out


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
        if budget > 0 and size <= min(MAX_BLOB_BYTES, budget):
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


def call_works(tool: str, tool_input: dict, cwd: str, memo: Optional[dict] = None) -> list:
    """The work folders a call may touch by its own words: the one its working directory
    lies in, and every one a path of the call lies in (a Write/Edit file; a word of a Bash
    command that resolves to a path, which also finds ``D=/w/deck`` and ``--dir /w/deck``).
    Pure path work, no file is read; at most ``MAX_WORKS_PER_CALL``."""
    memo = {} if memo is None else memo
    found: list = []

    def add(folder: Optional[str]) -> None:
        if folder and folder not in found:
            found.append(folder)

    if isinstance(cwd, str) and os.path.isabs(cwd):
        add(_work_folder(os.path.realpath(cwd), memo))
    if tool == "Bash":
        command = tool_input.get("command") or ""
        if isinstance(command, str):
            deadline = time.monotonic() + SNAPSHOT_BUDGET_S
            for word in dict.fromkeys(_WORD_RE.findall(command[:65536])).keys():
                if len(found) >= MAX_WORKS_PER_CALL or time.monotonic() > deadline:
                    break
                if len(word) > 1024 or ("/" not in word and "." not in word):
                    continue
                g = _GLOB_CHARS.search(word)
                full = _resolve(word[:g.start()] if g else word, cwd)
                if full is None:
                    continue
                add(_work_folder(full if os.path.isdir(full) else os.path.dirname(full), memo))
    else:
        raw = tool_input.get("notebook_path") if tool == "NotebookEdit" else tool_input.get("file_path")
        full = _resolve(raw, cwd) if isinstance(raw, str) and raw else None
        if full:
            add(_work_folder(os.path.dirname(full), memo))
    return found


_walk_cache: "OrderedDict[str, tuple]" = OrderedDict()
_walk_cache_lock = threading.Lock()


def _dir_sig(folder: str):
    try:
        st = os.stat(folder)
    except OSError:
        return None
    return (st.st_ino, st.st_mtime_ns, st.st_ctime_ns)


def source_files(work: str) -> tuple:
    """``(paths, complete)``: the files of a work's source (module doc), at most
    ``MAX_TREE_FILES``; ``complete`` is False when the walk stopped at a bound. Dot names
    are skipped, no symlinked folder is followed, and a symlinked file is kept only when it
    points inside the work. A walk is reused while none of the folders it listed changed
    (a file made, removed or renamed changes its folder's mtime), each last changed at
    least ``RACY_NS`` before the walk, so an unchanged work costs a stat per folder."""
    meta = _work_meta(work) or {}
    src = (meta.get("src") or "").replace("\\", "/")
    with _walk_cache_lock:
        hit = _walk_cache.get(work)
    if hit is not None and hit[0] == src and all(_dir_sig(f) == s for f, s in hit[1].items()):
        with _walk_cache_lock:
            _walk_cache.move_to_end(work)
        return list(hit[2]), hit[3]
    started_ns = time.time_ns()
    folders: dict = {}
    out, complete = _walk_source(work, src, folders)
    if all(s is not None and started_ns - max(s[1], s[2]) >= RACY_NS for s in folders.values()):
        with _walk_cache_lock:
            _walk_cache[work] = (src, folders, tuple(out), complete)
            while len(_walk_cache) > 4 * MAX_REGISTERED_WORKS:
                _walk_cache.popitem(last=False)
    return out, complete


def _walk_source(work: str, src: str, folders: dict) -> tuple:
    standard = src.startswith("src/")
    root = os.path.join(work, "src") if standard else work
    real_work = os.path.realpath(work)
    out: list = []
    complete = True
    if not os.path.isdir(root) or os.path.islink(root):
        folders[work] = _dir_sig(work)
        return out, complete
    stack = [(root, 0)]
    while stack:
        folder, depth = stack.pop()
        folders[folder] = _dir_sig(folder)
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            continue
        for name in names:
            if name.startswith("."):
                continue
            if not standard and folder == root and name in ("out", "review", "work.json"):
                continue
            path = os.path.join(folder, name)
            if os.path.islink(path):
                target = os.path.realpath(path)
                if os.path.isdir(target) or not (target == real_work or target.startswith(real_work + os.sep)):
                    continue
            if os.path.isdir(path):
                if depth + 1 < MAX_TREE_DEPTH:
                    stack.append((path, depth + 1))
                else:
                    complete = False
                continue
            if len(out) >= MAX_TREE_FILES:
                return out, False
            out.append(path)
    return out, complete


_content_cache: "OrderedDict[str, tuple]" = OrderedDict()
_content_cache_lock = threading.Lock()
_content_cache_bytes = [0]
#: a stat signature says "unchanged" only for a file last changed this long before it was
#: read: file times come from a coarse clock (a few ms; 1-2 s on some file systems), so a
#: second write in the same tick, of the same size, leaves the stat as it was ("racy git")
RACY_NS = 2_000_000_000


def _trusted(sig, read_ns: int) -> bool:
    """The stat ``sig`` (taken at ``read_ns``) can stand for the content: the file's last
    change (mtime or ctime) lies at least RACY_NS before the read."""
    return sig is not None and read_ns - max(sig[2], sig[3]) >= RACY_NS


def _sig(path: str):
    try:
        st = os.stat(path)
    except OSError:
        return None
    if not os.path.isfile(path):
        return None
    return (st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _cached_read(path: str, budget: int, keep: bool = True):
    """(sha256 | None, bytes | None, stat signature | None) of a file, read only when its
    stat changed since the last read (the cache), and kept when it fits ``budget``. With
    ``keep`` False only the hash is wanted (an unmet registered work, whose entry is unsure
    and never taken apart): a cached hash serves, and the content is not held."""
    sig = _sig(path)
    if sig is None:
        return None, None, None
    with _content_cache_lock:
        hit = _content_cache.get(path)
        if (hit is not None and hit[0] == sig and _trusted(sig, hit[3])
                and (hit[2] is not None or not keep or sig[1] > min(MAX_BLOB_BYTES, budget))):
            _content_cache.move_to_end(path)
            return hit[1], (hit[2] if keep else None), sig
    read_ns = time.time_ns()
    sha, data = _read(path, budget if keep else 0)
    if sha is None or _sig(path) != sig:
        return sha, data, None          # changed while it was read: not cached
    if not _trusted(sig, read_ns):
        return sha, data, None          # changed just now: the stat cannot vouch for it
    with _content_cache_lock:
        old = _content_cache.pop(path, None)
        if old is not None and old[2] is not None:
            _content_cache_bytes[0] -= len(old[2])
        _content_cache[path] = (sig, sha, data, read_ns)
        _content_cache_bytes[0] += len(data) if data is not None else 0
        while _content_cache and (len(_content_cache) > CACHE_MAX_ENTRIES
                                  or _content_cache_bytes[0] > CACHE_MAX_BYTES):
            _k, gone = _content_cache.popitem(last=False)
            if gone[2] is not None:
                _content_cache_bytes[0] -= len(gone[2])
    return sha, data, sig


def snapshot(tool: str, tool_input: dict, cwd: str, remembered=()) -> dict:
    """Before a call: ``{"files": [{path, work, file, before, data, sig, read_at}],
    "works": {work: complete}, "found": [works the call's own words name]}`` for the
    source of every work the call may touch (module doc) and the files it names in a
    work. ``remembered``: works the session met earlier. A Bash call also takes every
    registered work (``registry_works``); those the call does not name or run in and the
    session did not meet are ``unmet``. Blocking; run it on ``POOL``."""
    empty = {"files": [], "works": {}, "found": [], "at": time.monotonic()}
    if tool not in TOOLS or not isinstance(tool_input, dict):
        return empty
    memo: dict = {}
    started = time.monotonic()
    found = call_works(tool, tool_input, cwd, memo)
    named = _tool_paths(tool, tool_input, cwd)[:MAX_FILES_PER_CALL]
    paths: list = []
    complete: dict = {}
    unmet: set = set()
    if tool == "Bash":
        # A command can write anything: the source of every work it may touch is compared.
        works = list(found)
        for w in list(remembered)[-MAX_REMEMBERED:]:
            if w not in works and _is_work(w):
                works.append(w)
        try:
            registered = registry_works()
        except Exception as exc:  # noqa: BLE001 — the registry never costs the call's own works
            logger.debug("work_write_record: registry not read: %s", exc)
            registered = []
        for w in registered:
            if w not in works:
                works.append(w)
                unmet.add(w)
        unmet_files = 0
        for w in works:
            files, done = source_files(w)
            if w in unmet:
                room = MAX_REGISTERED_FILES - unmet_files
                if len(files) > room:
                    files, done = files[:max(room, 0)], False
                unmet_files += len(files)
            complete[w] = done
            if not done:
                logger.debug("work_write_record: the source walk of %s stopped at a bound", w)
            paths.extend((p, w) for p in files)
    # Write / Edit / MultiEdit / NotebookEdit change only the file they name: no walk, so a
    # person's save elsewhere in the work while an Edit of the draft runs is never taken in.
    have = {p for p, _w in paths}
    for p in named:
        where = work_of(p, memo)
        if where is not None and p not in have:
            have.add(p)
            paths.append((p, where[0]))
            complete.setdefault(where[0], False)    # a named file only: no new-file search
    named = set(named)
    snaps, budget = [], MAX_CALL_BYTES
    for p, w in paths:
        if time.monotonic() - started > SNAPSHOT_BUDGET_S:
            for _p, other in paths:
                complete[other] = False         # unseen files must not look new afterwards
            break
        rel = os.path.relpath(p, w).replace(os.sep, "/")
        sha, data, sig = _cached_read(p, budget, keep=w not in unmet)
        if data is not None:
            budget -= len(data)
        snaps.append({"path": p, "work": w, "file": rel, "before": sha, "data": data, "sig": sig,
                      "read_at": time.monotonic(), "named": p in named, "unmet": w in unmet})
    return {"files": snaps, "works": complete, "found": found, "at": started, "unmet": sorted(unmet)}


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


def record(snaps, session: Optional[str], tool: str) -> list:
    """After a call: append an entry for each source file whose content the call changed
    (made, changed or removed); returns the entries. ``snaps`` is ``snapshot``'s result.
    Blocking; run it on ``POOL``."""
    if isinstance(snaps, list):                 # a list of file snaps (older callers)
        snaps = {"files": snaps, "works": {}}
    files = list(snaps.get("files") or [])
    known = {s["path"] for s in files}
    oldest = snaps.get("at", time.monotonic())
    unmet = set(snaps.get("unmet") or ())
    for w, complete in (snaps.get("works") or {}).items():
        if not complete:
            continue
        now_files, _done = source_files(w)
        for p in now_files:
            if p not in known:                  # made by the call
                known.add(p)
                files.append({"path": p, "work": w, "file": os.path.relpath(p, w).replace(os.sep, "/"),
                              "before": None, "data": None, "sig": None, "read_at": oldest,
                              "named": False, "unmet": w in unmet})
    by_work: dict = {}
    for s in files:
        if s.get("sig") is not None and _sig(s["path"]) == s["sig"]:
            continue                            # untouched: its stat did not change
        far = bool(s.get("unmet"))
        waited = time.monotonic() - s.get("read_at", time.monotonic())
        if far and waited > UNMET_MAX_S:
            continue                            # a long call: the person's save, as before
        after, adata, _sig_now = _cached_read(s["path"], MAX_BLOB_BYTES, keep=not far)
        if after == s["before"]:
            continue
        now = time.time()
        unsure = far or waited > (UNSURE_AFTER_S if s.get("named", True) else UNSURE_UNNAMED_S)
        entry = {"v": 1, "t": now,
                 "at": datetime.fromtimestamp(now, timezone.utc).isoformat(timespec="milliseconds"),
                 "session": session or None, "tool": tool, "file": s["file"],
                 "before": s["before"], "after": after,
                 "before_kept": s["before"] is None or s["data"] is not None,
                 "after_kept": after is None or adata is not None}
        if unsure:
            entry["unsure"] = True
            entry["waited_s"] = round(waited, 1)
        if far:
            entry["unmet"] = True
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
    change the call, add no context; bounded and fail-open.

    Cost, measured on an 8-core Linux host through the hooks themselves (pre + post, the
    hop to the ``work_writes`` pool included; ``scripts/bench_work_write_record.py``, 300
    calls each, every work a deck.html of 120 KB, a shared.css and 6 assets of 200 KB, files
    last changed more than ``RACY_NS`` before): a Bash call outside every work with nothing
    registered p50 0.20 / p95 0.24 ms; the same call with 20 registered works p50 3.5 / p95
    3.6 ms, with ``MAX_REGISTERED_WORKS`` (64) p50 10.1 / p95 10.3 ms, and 64 works of 48 files
    each, past ``MAX_REGISTERED_FILES``, p50 17.7 / p95 18.0 ms; a Bash call in a work
    that changed nothing, 20 registered, p50 3.4 / p95 3.6 ms; ``D=…; sed -i …
    $D/src/deck.html`` recorded, 20 registered, p50 4.8 / p95 5.1 ms; a recorded Edit of
    deck.html p50 1.0 / p95 1.1 ms (Write and Edit never walk a source). An unchanged work
    costs a stat per folder and per file (its walk and its hashes are cached by stat); a work
    whose files changed in the last ``RACY_NS`` is read again. The work runs on the pool, never
    on the event loop; ``HOOK_TIMEOUT_S`` bounds the wait for it."""
    from core import executors

    pending: "OrderedDict[str, tuple]" = OrderedDict()
    lock = threading.Lock()
    # works this session's calls named or ran in: a later Bash call is snapshotted for them,
    # whatever it names (a script holding the path)
    seen: "OrderedDict[str, None]" = OrderedDict()

    def _sid() -> Optional[str]:
        sid = (session_context or {}).get("sdk_session_id")
        return sid if isinstance(sid, str) and sid else None

    def _size(snaps: dict) -> int:
        return sum(len(s["data"]) for s in snaps["files"] if s["data"] is not None)

    async def pre(input_data: Any, tool_use_id: Any, context: Any) -> dict:
        try:
            if not isinstance(input_data, dict) or not tool_use_id:
                return {}
            tool = input_data.get("tool_name")
            tool_input = input_data.get("tool_input")
            if tool not in TOOLS or not isinstance(tool_input, dict):
                return {}
            cwd = input_data.get("cwd") or ""
            with lock:
                remembered = list(seen)
            snaps = await asyncio.wait_for(
                executors.run_in(POOL, snapshot, tool, tool_input, cwd, remembered), timeout=HOOK_TIMEOUT_S)
            now = time.monotonic()
            with lock:
                for w in snaps["found"]:
                    seen[w] = None
                    seen.move_to_end(w)
                while len(seen) > MAX_REMEMBERED:
                    seen.popitem(last=False)
            if not snaps["files"] and not any(snaps["works"].values()):
                return {}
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
