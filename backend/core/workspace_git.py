"""workspace_git — what may enter the workspace repository's history, bounded where it is
staged (design docs/design/2026-12-16-host-disk-growth.md §2.1).

Three paths stage the whole workspace (``git add -A``): the session-close auto-commit
(hooks/auto_commit_hook), the backup (core/git_sync_engine ``git_add_all``) and the first
commit (core/swarm_workspace_manager). Each calls ``exclude_large_new`` right before its
add. An untracked, not ignored file larger than ``NEW_FILE_MAX_MB`` (a video's working
files, a model download) is then written into the repository's local ``info/exclude``,
one anchored line per file, so no path adds it, ``git status`` and the preserve gate
(core/preserve, ``--exclude-standard``) no longer see it, and an add never compresses
hundreds of MB against its timeout. The rule only applies when a file first appears:
tracked files are never affected (a tracked file that grows is committed as before; a
file still being written and under the bound when a stage runs is committed then, as
the design's first-add rule has it), and ``git add -f <path>`` commits an excluded file.

Many files each under that bound can still add up (a video's scene clips and audio stems,
dozens of 5 to 20 MB files): the new files one stage would add may total at most
``NEW_PASS_MAX_MB``. Over that, the largest of them go into a second marked block until
the rest fits, and stay there while the file is there (whatever its size), so the next
stage does not add them either. Small files, the documents and images a session makes,
are what stays in.

The lines live in one marked block of ``info/exclude`` (``_BEGIN`` / ``_END``); the
person's own lines outside it are never changed. Each call keeps a block line only while
its file is still there and over the bound, so the block stays as long as the large files
are, and a small file later put at an excluded path is committed again.

A negation in a ``.gitignore`` of the tree (``!big.mp4``) ranks above ``info/exclude``
(gitignore precedence): such a file stays not ignored, its line is written once, never
again, and the person's own rule decides. ``git clean -x`` also deletes ignored files:
the dangerous-command gate counts a sibling session's ignored files for it
(core/security_hooks ``_cleans_ignored``).

Public: ``exclude_large_new``, ``NEW_FILE_MAX_MB``, ``NEW_PASS_MAX_MB``.
"""
from __future__ import annotations

import logging
import os
import stat
import subprocess

from utils.file_lock import flock_exclusive, flock_unlock

logger = logging.getLogger(__name__)

#: A new file above this size never enters the workspace history by itself.
NEW_FILE_MAX_MB = 20
#: The new files one stage adds total at most this; the largest over it are excluded.
NEW_PASS_MAX_MB = 50

_LOCK_NAME = "swarm-exclude.lck"   # beside info/exclude; not git's own ``.lock`` name
#: the lines of this module's block in info/exclude; nothing outside it is changed
_BEGIN = (b"# >>> SwarmAI: new files over %d MB, kept out of the workspace history "
          b"(git add -f <path> commits one)" % NEW_FILE_MAX_MB)
_END = b"# <<< SwarmAI"
_BEGIN_PASS = (b"# >>> SwarmAI: new files over the %d MB one stage may add, kept out of the "
               b"workspace history (git add -f <path> commits one)" % NEW_PASS_MAX_MB)
_END_PASS = b"# <<< SwarmAI pass"


def _escape(rel: bytes) -> bytes:
    """*rel* (a path from the repository top, ``/`` separated) as an anchored gitignore
    pattern that matches that path only: ``\\ * ? [`` and trailing spaces are escaped; a
    line break, which a pattern cannot hold, becomes ``?``."""
    out = bytearray(b"/")
    for b in rel:
        ch = bytes([b])
        if ch in (b"\\", b"*", b"?", b"["):
            out += b"\\" + ch
        elif ch in (b"\n", b"\r"):
            out += b"?"
        else:
            out += ch
    body = bytes(out)
    stripped = body.rstrip(b" ")
    return stripped + b"\\ " * (len(body) - len(stripped))


def _git(ws: str, args: list, timeout: float) -> bytes:
    cp = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=ws,  # lifetime: a short local git command; starts no long-lived children
                        capture_output=True, timeout=timeout)
    if cp.returncode != 0:
        raise OSError(f"git {' '.join(args)} exited {cp.returncode}: "
                      f"{cp.stderr.decode('utf-8', 'replace').strip()[:200]}")
    return cp.stdout


def exclude_large_new(ws: "str | os.PathLike", *, timeout: float = 10.0) -> list:
    """Write each untracked, not ignored regular file of the repository at *ws* that is
    larger than ``NEW_FILE_MAX_MB`` into its ``info/exclude``, and drop the lines of files
    no longer there or no longer over it (the module doc). Returns
    ``[(path, size)]`` of the files excluded now. Never raises: a git command that fails
    or passes *timeout* is logged by name and nothing is written (the caller's add then
    runs as it did before this step)."""
    ws = os.fspath(ws)
    limit = NEW_FILE_MAX_MB * 1024 * 1024
    try:
        top_b, exclude_b = _git(ws, ["rev-parse", "--show-toplevel", "--git-path",
                                     "info/exclude"], timeout).splitlines()[:2]
        top = os.fsdecode(top_b)
        exclude = os.path.join(ws, os.fsdecode(exclude_b))   # --git-path is cwd-relative
        raw = _git(top, ["ls-files", "-o", "--exclude-standard", "-z"], timeout)
    except subprocess.TimeoutExpired as exc:
        logger.warning("workspace_git: `%s` timed out after %ss; large new files not "
                       "excluded this time", " ".join(exc.cmd), timeout)
        return []
    except (OSError, ValueError) as exc:
        logger.warning("workspace_git: large new files not excluded: %s", exc)
        return []

    found, small = [], []
    for rel in raw.split(b"\0"):
        if not rel or rel.endswith(b"/"):     # "dir/": an untracked nested repository
            continue
        try:
            st = os.lstat(os.path.join(os.fsencode(top), rel))
        except OSError:
            continue                          # gone since the listing
        if stat.S_ISREG(st.st_mode) and st.st_size > limit:
            found.append((rel, st.st_size))
        elif stat.S_ISREG(st.st_mode):
            small.append((rel, st.st_size))
    over_pass, total = [], sum(size for _, size in small)
    for rel, size in sorted(small, key=lambda x: -x[1]):
        if total <= NEW_PASS_MAX_MB * 1024 * 1024:
            break
        over_pass.append((rel, size))
        total -= size

    excluded = []
    try:
        os.makedirs(os.path.dirname(exclude), exist_ok=True)
        with open(os.path.join(os.path.dirname(exclude), _LOCK_NAME), "w") as lock:
            flock_exclusive(lock)
            try:
                excluded = _update_block(exclude, top, found, limit)
                passed = _update_block(exclude, top, over_pass, None,
                                       begin=_BEGIN_PASS, end=_END_PASS)
            finally:
                flock_unlock(lock)
    except OSError as exc:
        logger.warning("workspace_git: writing %s failed: %s", exclude, exc)
        return []
    for path, size in excluded:
        logger.warning("workspace_git: %s (%.1f MB) is over %d MB and new: kept out of the "
                       "workspace history (`git add -f` commits it; the line is in %s)",
                       path, size / 1048576, NEW_FILE_MAX_MB, exclude)
    for path, size in passed:
        logger.warning("workspace_git: %s (%.1f MB) is new and the new files of this stage "
                       "are over %d MB together: kept out of the workspace history "
                       "(`git add -f` commits it; the line is in %s)",
                       path, size / 1048576, NEW_PASS_MAX_MB, exclude)
    return excluded + passed


def _over(top: str, rel: bytes, limit: "int | None") -> "bool | None":
    """Is *rel* a regular file over *limit* bytes (any regular file when *limit* is None)?
    None when it cannot be read (gone)."""
    try:
        st = os.lstat(os.path.join(os.fsencode(top), rel))
    except OSError:
        return None
    return stat.S_ISREG(st.st_mode) and (limit is None or st.st_size > limit)


def _unescape(line: bytes) -> "bytes | None":
    """The path *line* (an ``_escape`` result) was made from; None when it held a line
    break (written as ``?``, which cannot be told back)."""
    out, i = bytearray(), 1
    while i < len(line):
        ch = line[i:i + 1]
        if ch == b"\\" and i + 1 < len(line):
            out += line[i + 1:i + 2]
            i += 2
            continue
        if ch == b"?":
            return None
        out += ch
        i += 1
    return bytes(out)


def _update_block(exclude: str, top: str, found: list, limit: "int | None", *,
                  begin: bytes = _BEGIN, end: bytes = _END) -> list:
    """Rewrite one of this module's blocks of *exclude* (under the caller's lock): keep
    each line whose file is still there and over *limit* (*limit* None: still there), or
    cannot be told back; add a line for each ``(path, size)`` of *found* no line names
    yet; every other line of the file is kept as it is. Returns ``[(path, size)]`` of the
    lines added."""
    try:
        with open(exclude, "rb") as f:
            data = f.read()
    except FileNotFoundError:
        data = b""
    lines = data.split(b"\n")
    if lines and lines[-1] == b"":
        lines.pop()
    bare = [ln.rstrip(b"\r") for ln in lines]
    if begin in bare:
        b = bare.index(begin)
        e = bare.index(end, b + 1) if end in bare[b + 1:] else len(lines)
        before, block, after = lines[:b], bare[b + 1:e], lines[e + 1:]
    else:
        before, block, after = lines, [], []
    if not found and not block:
        return []
    kept = [ln for ln in block
            if ln and ((rel := _unescape(ln)) is None or _over(top, rel, limit) is True)]
    have = set(kept) | {ln.rstrip(b"\r") for ln in before + after}
    added = []
    for rel, size in found:
        line = _escape(rel)
        if line in have:
            continue                          # already written (a .gitignore negation wins)
        have.add(line)
        kept.append(line)
        added.append((os.fsdecode(rel), size))
    if kept == block:
        return added
    out = before + ([begin, *kept, end] if kept else []) + after
    tmp = exclude + ".swarm-tmp"
    with open(tmp, "wb") as f:
        f.write(b"\n".join(out) + (b"\n" if out else b""))
    os.replace(tmp, exclude)
    return added
