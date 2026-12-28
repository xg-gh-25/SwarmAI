"""One command on a Hive (``swarm_out exec``): what both sides agree on.

The Host (core/swarm_exec) sends one argv and the commit to run it on; the Hive
(core/hive_exec) runs it in a worktree of its own and keeps its output in a log. Each side
checks what it takes with the functions here, so the Hive never relies on the Host's check.

- ``new_id`` / ``EXEC_ID_RE``   — ``ex_<12 hex>``; ``work_id`` is the work order of its worktree
- ``check_argv`` / ``check_seconds`` / ``check_cwd`` / ``check_fetch`` — raise ``ExecError``
- ``read_log(path, offset, ...)`` — what a log holds past an offset, waiting a bounded time for
  more: how the output travels on both hops, so a lost connection loses nothing (the reader
  asks again from the length it has)
"""
from __future__ import annotations

import asyncio
import posixpath
import re
import secrets
from pathlib import Path
from typing import Any, Callable, Optional

EXEC_ID_RE = re.compile(r"ex_[0-9a-f]{12}")
#: the command's wall-clock cap
DEFAULT_MINUTES = 20
MAX_MINUTES = 60
#: an argv's bounds: far above a real command, below what an exec() takes
MAX_ARGS = 1000
MAX_ARGV_BYTES = 100_000
#: the log is kept whole; a command that writes more is ended
MAX_LOG_BYTES = 200 * 1024 * 1024
#: files ``--fetch`` brings back
MAX_FETCH = 20
MAX_FETCH_BYTES = 50 * 1024 * 1024
#: one answer's share of the log, and the longest it waits for more
CHUNK_BYTES = 256 * 1024
MAX_WAIT_S = 20.0
_TICK_S = 0.05

#: how an exec ended (``outcome``). ``exited``: the command ended by itself, its code is in
#: ``exit_code``; every other one is exec's own
EXITED = "exited"
TIMEOUT = "timeout"
STOPPED = "stopped"
LOG_LIMIT = "log_limit"          # it wrote more than MAX_LOG_BYTES
REFUSED = "refused"              # the Hive's command policy
FAILED = "failed"                # the worktree or the process could not be made
INTERRUPTED = "interrupted"      # the Hive's daemon ended while it ran
LOST = "lost"                    # the Hive did not answer until long past the cap
OUTCOMES = (EXITED, TIMEOUT, STOPPED, LOG_LIMIT, REFUSED, FAILED, INTERRUPTED, LOST)


class ExecError(ValueError):
    """Not accepted; the message is safe to show."""


def new_id() -> str:
    return "ex_" + secrets.token_hex(6)


def work_id(exec_id: str) -> str:
    """The work order (core/hive_workspace) that holds the exec's worktree."""
    if not EXEC_ID_RE.fullmatch(exec_id or ""):
        raise ExecError("not an exec id")
    return "so_" + exec_id[3:]


def check_argv(argv: Any) -> list[str]:
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
        raise ExecError("give the command as a program and its arguments")
    if not argv[0] or argv[0].startswith("-"):
        # a leading option has no program: whoever launches it could read it as its own
        raise ExecError("the command starts with its program, not with an option")
    if any("\0" in a for a in argv):
        raise ExecError("an argument holds a NUL byte")
    try:
        size = sum(len(a.encode("utf-8")) + 1 for a in argv)
    except UnicodeEncodeError:
        raise ExecError("an argument is not valid text") from None
    if len(argv) > MAX_ARGS or size > MAX_ARGV_BYTES:
        raise ExecError(f"the command is longer than {MAX_ARGS} arguments or {MAX_ARGV_BYTES} bytes")
    return list(argv)


def check_seconds(seconds: Any) -> int:
    if isinstance(seconds, bool) or not isinstance(seconds, int) or not 1 <= seconds <= MAX_MINUTES * 60:
        raise ExecError(f"a command runs from 1 second to {MAX_MINUTES} minutes")
    return seconds


def _plain(rel: str) -> bool:
    return not ("\0" in rel or "\\" in rel or rel.startswith("/")
                or any(p in ("", ".", "..") for p in rel.split("/")))


def check_cwd(cwd: Any) -> str:
    """The directory the command runs in, from the repository's root ("" is the root)."""
    if not isinstance(cwd, str) or len(cwd) > 1000 or (cwd and not _plain(cwd)):
        raise ExecError("the directory to run in is not one inside the repository")
    return cwd


def check_fetch(paths: Any) -> list[str]:
    """The files to bring back, from the repository's root: each inside it, never ``.git``."""
    if not isinstance(paths, list) or len(paths) > MAX_FETCH:
        raise ExecError(f"at most {MAX_FETCH} files can be brought back")
    for p in paths:
        if not isinstance(p, str) or not p or len(p) > 1000 or not _plain(p) or p.split("/")[0].lower() == ".git":
            raise ExecError(f"{str(p)[:80]!r} is not a file inside the repository")
    return list(dict.fromkeys(paths))


def from_dir(cwd: str, path: str) -> str:
    """*path* as given in the repository's directory *cwd*, from the root; ExecError when it
    leaves the repository."""
    if not path or posixpath.isabs(path) or "\\" in path:
        raise ExecError(f"{path[:80]!r} is not a file inside the repository")
    rel = posixpath.normpath(posixpath.join(cwd, path))
    if rel == ".." or rel.startswith("../"):
        raise ExecError(f"{path[:80]!r} is not a file inside the repository")
    return rel


def _read(path: Path, offset: int) -> tuple[bytes, int]:
    """(up to CHUNK_BYTES past *offset*, the log's size); an absent log is empty."""
    try:
        with open(path, "rb") as f:
            size = f.seek(0, 2)
            f.seek(min(offset, size))
            return f.read(CHUNK_BYTES), size
    except FileNotFoundError:
        return b"", 0


async def read_log(path: Path, offset: int, wait_s: float, settled: Callable[[], bool],
                   pool: Optional[Callable[..., Any]] = None) -> tuple[bytes, int]:
    """What the log holds past *offset* and its size: at once when there is more or nothing
    will follow (*settled*), else after at most *wait_s*. *settled* is asked before the log
    is read, so what a command wrote last is never missed. *pool*: runs the blocking read."""
    end = asyncio.get_running_loop().time() + max(0.0, min(wait_s, MAX_WAIT_S))
    run = pool or asyncio.to_thread
    size = -1
    while True:
        done = settled()
        try:
            now = path.stat().st_size
        except OSError:
            now = 0
        if now != size or done:
            size = now
            if size > offset or done:
                return await run(_read, path, offset)
        if asyncio.get_running_loop().time() >= end:
            return b"", size
        await asyncio.sleep(_TICK_S)
