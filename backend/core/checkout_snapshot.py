"""A commit of a checkout exactly as it is now, without touching it.

``swarm_out exec`` (core/swarm_exec) runs a command on what a checkout holds, uncommitted and
untracked files included. ``take`` makes the commit git would make after ``git add -A``, but
from a private copy of the index and into an object directory of its own (the checkout's
store is only read, as an alternate): the checkout's files, index, refs, stash and objects
stay as they are. Its parent is HEAD, its author, committer and date are fixed (HEAD's date),
so the same state gives the same commit.

What stays out: everything git ignores; another repository inside the checkout; a new file (one HEAD does not have) whose name is a
credential's (``brain_bootstrap.repo_read.is_secret_path``, the rule what is synced from this
machine follows); and a new file the person added in spite of an ignore rule. A file HEAD
has is part of the repository's history and goes as a dispatch sends it. ``left_out`` names
the untracked and added files that did not go.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from core import process_group
from core.brain_bootstrap.repo_read import is_secret_path
from core.repo_ship import ShipError

#: hang guard of one git command (a large checkout's ``add`` reads every changed file)
TIMEOUT_S = 180
_WHO = ("SwarmAI", "swarm@swarmai.dev")


@dataclass(frozen=True)
class Snapshot:
    sha: str                         # the commit to run on
    head: str                        # the checkout's HEAD
    objects: Optional[Path]          # where the commit's new objects are; None: HEAD itself
    left_out: tuple[str, ...] = ()   # new files that were not taken

    def remove(self) -> None:
        if self.objects is not None:
            shutil.rmtree(self.objects.parent, ignore_errors=True)


def _git(root: Path, *args: str, env: Optional[dict[str, str]] = None, stdin: Optional[bytes] = None) -> bytes:
    full = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C", **(env or {})}
    try:
        # a repository's own clean filters (Git LFS) run here, as for the person's own add
        p = process_group.run(["git", "-c", "core.hooksPath=" + os.devnull, "-c", "core.fsmonitor=false",
                               "-c", "core.untrackedCache=false", "-c", "core.splitIndex=false", *args],
                              cwd=str(root), env=full, input=stdin, capture_output=True, timeout=TIMEOUT_S)
    except subprocess.TimeoutExpired:
        raise ShipError(f"git {args[0]} timed out in {root.name}") from None
    except OSError as exc:
        raise ShipError(f"git could not run in {root.name} ({type(exc).__name__})") from None
    if p.returncode != 0:
        why = p.stderr.decode("utf-8", "replace").strip().splitlines()
        raise ShipError(f"git {args[0]} failed in {root.name}: {(why[-1] if why else '')[:200]}")
    return p.stdout


def _names(out: bytes) -> list[str]:
    return [os.fsdecode(n) for n in out.split(b"\0") if n]


def toplevel(path: Path) -> tuple[Path, str]:
    """(the checkout *path* is in, *path* from its root, "" for the root)."""
    if not path.is_dir():
        raise ShipError(f"{path} is not a directory")
    out = _git(path, "rev-parse", "--show-toplevel", "--show-prefix").decode("utf-8", "surrogateescape").split("\n")
    if not out[0]:
        raise ShipError(f"{path} is not in a git checkout")
    return Path(out[0]), out[1].rstrip("/")


def take(root: Path) -> Snapshot:
    """The snapshot of the checkout at *root* (its top level). The caller ``remove``s it.
    ShipError when git cannot make it."""
    root = Path(root)
    head = _git(root, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
    paths = _git(root, "rev-parse", "--path-format=absolute", "--git-path", "index", "--git-path", "objects")
    index, store = (Path(p) for p in os.fsdecode(paths).split("\n")[:2])
    tmp = Path(tempfile.mkdtemp(prefix="swarm-snapshot-"))
    try:
        objects = tmp / "objects"
        objects.mkdir()
        if index.exists():
            # with its mtime: git compares each file's with the index's to see a racy edit
            shutil.copy2(index, tmp / "index")
        env = {"GIT_INDEX_FILE": str(tmp / "index"), "GIT_OBJECT_DIRECTORY": str(objects),
               "GIT_ALTERNATE_OBJECT_DIRECTORIES": _alternates(store),
               "GIT_LITERAL_PATHSPECS": "1"}
        # tracked files first (also what a merge left unmerged), then the new ones by name:
        # a credential's file is never read into an object
        _git(root, "add", "-u", "--", ".", env=env)
        untracked = _names(_git(root, "ls-files", "--others", "--exclude-standard", "-z", env=env))
        # a name ending in "/" is another repository inside this one: its files are its own
        out = [n for n in untracked if n.endswith("/") or is_secret_path(n)]
        go = [n for n in untracked if n not in set(out)]
        if go:
            _git(root, "add", "--pathspec-from-file=-", "--pathspec-file-nul", env=env,
                 stdin=b"\0".join(os.fsencode(n) for n in go))
        added = _names(_git(root, "diff", "--cached", "--name-only", "--no-renames", "--diff-filter=A", "-z", head,
                            env=env))
        ignored = set(_names(_git(root, "ls-files", "--cached", "--ignored", "--exclude-standard", "-z", env=env)))
        drop = [n for n in added if n in ignored or is_secret_path(n)]
        if drop:
            _git(root, "rm", "-q", "--cached", "--force", "--pathspec-from-file=-", "--pathspec-file-nul", env=env,
                 stdin=b"\0".join(os.fsencode(n) for n in drop))
        left = tuple(sorted({*out, *drop}))
        tree = _git(root, "write-tree", env=env).decode().strip()
        if tree == _git(root, "rev-parse", "--verify", head + "^{tree}").decode().strip():
            shutil.rmtree(tmp, ignore_errors=True)
            return Snapshot(head, head, None, left)
        when = _git(root, "show", "-s", "--format=%ct", head).decode().strip() + " +0000"
        who = {f"GIT_{r}_{k}": v for r in ("AUTHOR", "COMMITTER")
               for k, v in (("NAME", _WHO[0]), ("EMAIL", _WHO[1]), ("DATE", when))}
        sha = _git(root, "-c", "commit.gpgSign=false", "commit-tree", tree, "-p", head,
                   "-m", "The checkout as it was, uncommitted changes included", env={**env, **who}).decode().strip()
        return Snapshot(sha, head, objects, left)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def _alternates(store: Path) -> str:
    """*store* as git reads this variable: paths joined by the path separator, one with a
    special character quoted. An inherited list is kept."""
    text = str(store)
    if '"' in text or os.pathsep in text:
        text = '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'
    inherited = os.environ.get("GIT_ALTERNATE_OBJECT_DIRECTORIES")
    return text + (os.pathsep + inherited if inherited else "")
