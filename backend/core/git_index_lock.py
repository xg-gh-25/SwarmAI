"""A repository's ``.git/index.lock``: released when no git holds it, never while one does.

git writes the lock and records no owner in it. Its owner is a git process working in the
repository that started before the lock was written (git does not wait for an index lock: a
git started later failed at once and cannot be the one holding it). So a reader asks exactly
that (``holders``: a process named ``git...`` whose cwd is inside the repo, or whose arguments
name a path inside it, started no later than the lock's last write, running a git command that
can take the index lock): with none, the lock is a leftover of a git that died (a crash, a
killed hook) and is removed at once, whatever its age. A lock a holder keeps is kept however
long it takes (a person's ``git commit`` with its message open in an editor).

There is no age limit over a holder. Every git SwarmAI runs is ended with its group at its
timeout, and an agent's shell command is ended with its tree at the shell's timeout, so a git
of theirs left waiting (seen: on an editor with no terminal) ends, and the lock it left is an
orphan then. Only when the process table cannot be read is a holder assumed, and the lock kept
until ``STALE_S``.

One reader for every caller: the session-close auto-commit, the context health check and the
backend's start, which removed it unconditionally before (a person's own git running in the
workspace while the backend started lost its lock).

Public: ``STALE_S``, ``holders(repo, written)``, ``release_abandoned(repo, stale_s)``.
"""
from __future__ import annotations

import logging
import os
import time
from typing import Optional

logger = logging.getLogger(__name__)

#: when the process table cannot be read, a lock this old is taken for an abandoned one
STALE_S = 300

#: a git that started this much after the lock's last write is still counted as its holder:
#: the start and the mtime are both wall-clock readings, and a clock step must not make the
#: git that wrote the lock look younger than it (counting one too many only keeps the lock)
_CLOCK_SLACK_S = 60.0

#: git commands that never take the index lock: git's long-lived daemons, and commands that
#: only read (a ``git log`` left open in its pager must not keep a dead git's lock). Any
#: other command, a new or unknown one included, counts as one that may hold it.
_NEVER_LOCKS = frozenset({
    "fsmonitor--daemon", "credential-cache--daemon", "daemon", "credential",
    "log", "show", "blame", "annotate", "shortlog", "whatchanged", "reflog", "help",
    "grep", "cat-file", "rev-list", "rev-parse", "ls-tree", "for-each-ref", "show-ref",
    "describe", "config", "var", "version", "name-rev", "cherry", "range-diff",
})

#: git's options before the command that take the next argument as their value
_VALUED = frozenset({"-C", "-c", "--git-dir", "--work-tree", "--namespace",
                     "--exec-path", "--config-env", "--super-prefix"})

#: ``holders`` could not read the process table: a holder is assumed
UNKNOWN = None


def _path_like(arg: str) -> bool:
    return (os.sep in arg or bool(os.altsep and os.altsep in arg) or arg.startswith("~"))


def _command(name: str, args: "list[str]") -> str:
    """The git command a process runs: ``git-upload-pack`` is ``upload-pack``; for ``git``
    the first argument that is neither an option nor an option's value."""
    if name.startswith("git-"):
        return name[4:]
    skip = False
    for a in args:
        if skip:
            skip = False
        elif a in _VALUED:
            skip = True
        elif not a.startswith("-"):
            return a
    return ""


def holders(repo: str, written: Optional[float] = None) -> "Optional[list[int]]":
    """The pids of the git processes that may hold *repo*'s index lock: a process whose name
    starts with ``git`` (git, git-remote-https …) whose cwd is inside the repo or whose
    arguments name a path inside it (``git -C <repo> …`` from elsewhere), running a command
    that can take the lock, started no later than *written* (the lock's mtime; None: any
    start). None when that cannot be told: psutil missing, or a git process that cannot be
    read (another user's, say). A process that only names git and the path (a claude CLI
    whose command line has both) is not one."""
    try:
        import psutil
    except ImportError:
        return UNKNOWN
    root = os.path.realpath(repo)
    prefix = os.path.join(root, "")

    def _inside(p: str) -> bool:
        p = os.path.realpath(os.path.expanduser(p))
        return p == root or p.startswith(prefix)

    found: "list[int]" = []
    unknown = False
    for proc in psutil.process_iter(["name"]):
        try:
            name = proc.info.get("name") or ""
            if not name.startswith("git"):
                continue
            args = proc.cmdline()[1:]
            if _command(name, args) in _NEVER_LOCKS:
                continue
            if not (_inside(proc.cwd()) or any(
                    a and not a.startswith("-") and _path_like(a) and _inside(a) for a in args)):
                continue
            if written is not None and proc.create_time() > written + _CLOCK_SLACK_S:
                continue                  # started after the lock was written: not its holder
            found.append(proc.pid)
        except (psutil.NoSuchProcess, psutil.ZombieProcess):
            continue
        except (psutil.Error, OSError):
            unknown = True                # a git we cannot see into
    if unknown and not found:
        return UNKNOWN
    return found


def release_abandoned(repo: str, stale_s: float = STALE_S) -> Optional[str]:
    """Remove *repo*'s ``.git/index.lock`` when no git holds it (``"orphan"``), or, when the
    process table cannot be read, once it is older than *stale_s* (``"stale"``); None when
    there is no lock or it is kept. The lock removed is the one judged: a lock written again
    meanwhile (another git took it) is kept. Never raises for a lock that another process
    removed meanwhile."""
    lock_file = os.path.join(repo, ".git", "index.lock")
    try:
        seen = os.stat(lock_file)
    except OSError:
        return None
    age = time.time() - seen.st_mtime
    found = holders(repo, seen.st_mtime)
    if found is not UNKNOWN and not found:
        what = "orphan"
    elif found is UNKNOWN and age > stale_s:
        what = "stale"
    else:
        return None
    try:
        now = os.stat(lock_file)
        if (now.st_ino, now.st_mtime_ns) != (seen.st_ino, seen.st_mtime_ns):
            return None                   # another git wrote it after the judgement
        os.remove(lock_file)
    except FileNotFoundError:
        return None
    logger.warning("Removed %s .git/index.lock in %s (age %.0fs%s)", what, repo, age,
                   "" if what == "orphan" else ": the process table could not be read")
    return what
