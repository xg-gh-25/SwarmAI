"""Real git adapters for Pipeline v1 code_tree and delivery_tree.

Public symbols:
- ``write_tree`` — the run's change as git was told it (the worktree's index, its tracked
  files as on disk), via a private copy of the index.
- ``untracked_files`` — the untracked, non-ignored files ``write_tree`` leaves out.
- ``added_secrets`` — credentials on lines a tree diff adds (the landing refuses them).
- ``list_reserved`` — list every existing item below a delivery-reserved prefix.
- ``diff_trees`` — exact status/path/content digest for LG-3.
- ``diff_text`` — one path's diff between two trees, without context lines.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path, PurePosixPath
from typing import Mapping


from core.run_protocol.infra import InfrastructureError


class GitTreeError(RuntimeError):
    """A git tree operation failed or received an unsafe path."""


class GitObjectWriteError(GitTreeError, InfrastructureError):
    """git could not write objects (``add`` / ``hash-object`` / ``write-tree``): the
    run's infrastructure failed (conformance F11)."""

    component = "git_objects"


_OBJECT_WRITERS = frozenset({"add", "hash-object", "write-tree"})


def _run(root: str | Path, *args: str, env: Mapping[str, str] | None = None,
         input: bytes | None = None) -> bytes:
    try:
        result = subprocess.run(  # lifetime: a short local git command; starts no long-lived children
            ["git", "-C", str(root), *args], input=input, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, env=dict(env) if env is not None else None,
            timeout=120, check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        message = f"git {' '.join(args[:2])} failed: {exc}"
        if args and args[0] in _OBJECT_WRITERS:
            raise GitObjectWriteError(message) from exc
        raise GitTreeError(message) from exc
    return result.stdout


def diff_text(root: str | Path, old: str, new: str, path: str) -> str:
    """One path's patch from *old* to *new* (trees or commits), hunks without context."""
    return _run(root, "--literal-pathspecs", "diff-tree", "-p", "-U0", "--no-renames",
                "--no-ext-diff", old, new, "--", path).decode("utf-8", "replace")


def _safe(path: str, *, prefix: bool = False) -> str:
    if not isinstance(path, str) or not path or path.startswith(("/", ":")) \
            or "\x00" in path or ".." in PurePosixPath(path).parts:
        raise GitTreeError(f"unsafe repo-relative path {path!r}")
    value = PurePosixPath(path).as_posix()
    return value.rstrip("/") + "/" if prefix else value


def list_reserved(root: str, reserved: str) -> list[str]:
    prefix = _safe(reserved, prefix=True)
    directory = Path(root) / prefix
    if not directory.exists():
        return []
    if directory.is_symlink():
        return [prefix.rstrip("/")]
    return sorted(path.relative_to(root).as_posix() for path in directory.rglob("*")
                  if path.exists() or path.is_symlink())


def untracked_files(root: str, excludes: tuple[str, ...]) -> list[str]:
    """The worktree files ``write_tree`` leaves out: untracked and not ignored, by git's
    own ignore rules (``.gitignore``, ``.git/info/exclude``, ``core.excludesFile``) and
    nothing else; never added to git (not in the worktree's index). Paths under an
    excluded prefix are left out. Read NUL-separated, so any file name comes back as
    written."""
    prefixes = tuple(_safe(path, prefix=True) for path in excludes)
    raw = _run(root, "ls-files", "-z", "--others", "--exclude-standard", "--", ".")
    names = [name for name in raw.decode("utf-8", "replace").split("\0") if name]
    return sorted(name for name in names
                  if not any(name == p.rstrip("/") or name.startswith(p) for p in prefixes))


def _index_path(root: Path) -> Path:
    """The worktree's own index file (a linked worktree keeps it under the common dir)."""
    rel = _run(root, "rev-parse", "--git-path", "index").decode("utf-8", "replace").strip()
    path = Path(rel)
    return path if path.is_absolute() else root / path


def write_tree(root: str, excludes: tuple[str, ...], overlays: Mapping[str, bytes]) -> str:
    """The run's change as one tree, without mutating the worktree's real index or files.

    The change is what git was told (design decision: a run's change is what git was
    told about, nothing else on disk): the worktree's index, copied, with every tracked
    path updated to its content on disk (``add -u``: an edit or a deletion of a tracked
    file). A new file is in it only once it is in the index: added by the agent
    (``git add``, ``git add -N``) or by the run_intent hook for a file a file tool wrote
    (core/run_intent). An untracked file nobody added (build output, a scratch file, a
    download) is left out; the REPORT names it (``untracked_files``)."""
    root_path = Path(root).resolve()
    if not (root_path / ".git").exists():
        # linked worktrees use a .git file, so existence (not is_dir) is intentional.
        raise GitTreeError("root is not a git worktree")
    prefixes = tuple(_safe(path, prefix=True) for path in excludes)
    overlay = {_safe(path): value for path, value in overlays.items()}
    if any(not isinstance(value, bytes) for value in overlay.values()):
        raise GitTreeError("tree overlays must be bytes")
    fd, index = tempfile.mkstemp(prefix="pipeline-v1-index-")
    os.close(fd)
    env = {**os.environ, "GIT_INDEX_FILE": index}
    try:
        real = _index_path(root_path)
        if real.is_file():
            # copy2: the copy keeps the index's own mtime, the one git compares with
            # each entry's to treat a "racily clean" file (edited in the instant the
            # index was written) as changed
            shutil.copy2(real, index)
        else:
            os.unlink(index)  # git read-tree creates a valid index; an empty file is invalid.
            _run(root_path, "read-tree", "HEAD", env=env)
        # no pathspec: "." errors on an index with no tracked file (an empty base)
        _run(root_path, "add", "-u", env=env)
        for prefix in prefixes:
            _run(root_path, "rm", "-r", "-q", "--cached", "--ignore-unmatch", "--",
                 prefix.rstrip("/"), env=env)
        for path, data in overlay.items():
            if any(path == prefix.rstrip("/") or path.startswith(prefix) for prefix in prefixes):
                blob = _run(root_path, "hash-object", "-w", "--stdin", input=data).decode().strip()
                _run(root_path, "update-index", "--add", "--cacheinfo", f"100644,{blob},{path}", env=env)
            else:
                raise GitTreeError("overlay must be inside an excluded reserved prefix")
        tree = _run(root_path, "write-tree", env=env).decode().strip()
        if len(tree) != 40:
            raise GitTreeError("git returned an invalid tree id")
        return tree
    finally:
        try:
            os.unlink(index)
        except FileNotFoundError:
            pass


def commit_code_tree(root: str, commit: str, excludes: tuple[str, ...]) -> str:
    """The code tree of a landed *commit*: its tree with the reserved prefixes removed,
    by the same rule as ``write_tree`` (a landed run's current code is its commit)."""
    prefixes = tuple(_safe(path, prefix=True) for path in excludes)
    fd, index = tempfile.mkstemp(prefix="pipeline-v1-index-")
    os.close(fd)
    os.unlink(index)
    env = {**os.environ, "GIT_INDEX_FILE": index}
    try:
        _run(root, "read-tree", f"{commit}^{{tree}}", env=env)
        for prefix in prefixes:
            _run(root, "rm", "-r", "-q", "--cached", "--ignore-unmatch", "--",
                 prefix.rstrip("/"), env=env)
        tree = _run(root, "write-tree", env=env).decode().strip()
        if len(tree) != 40:
            raise GitTreeError("git returned an invalid tree id")
        return tree
    finally:
        try:
            os.unlink(index)
        except FileNotFoundError:
            pass


def diff_trees(root: str, before: str, after: str) -> list[dict[str, str]]:
    raw = _run(root, "diff-tree", "--no-commit-id", "--name-status", "-r", "-z",
               before, after).decode("utf-8", "strict")
    tokens = raw.split("\0")
    out: list[dict[str, str]] = []
    index = 0
    while index < len(tokens) and tokens[index]:
        status = tokens[index]; index += 1
        if status.startswith(("R", "C")):
            if index + 1 >= len(tokens):
                raise GitTreeError("truncated rename/copy tree diff")
            old, path = tokens[index], tokens[index + 1]; index += 2
            out.append({"status": status, "old_path": old, "path": path})
            continue
        if index >= len(tokens):
            raise GitTreeError("truncated tree diff")
        path = tokens[index]; index += 1
        row = {"status": status, "path": path}
        if status == "A":
            data = _run(root, "cat-file", "blob", f"{after}:{path}")
            row["blob_sha256"] = hashlib.sha256(data).hexdigest()
        out.append(row)
    return out


# Credentials a landing refuses on an added line: shapes that are a secret by themselves
# (no entropy guess). The AWS documentation's example keys end in EXAMPLE and are not
# refused; a line carrying ``pragma: allowlist secret`` (the detect-secrets convention)
# is not either.
_SECRET_SHAPES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP |ENCRYPTED )?PRIVATE KEY-----")),
    ("AWS access key", re.compile(r"\b(?:AKIA|ASIA)(?![0-9A-Z]{9}EXAMPLE\b)[0-9A-Z]{16}\b")),
    ("AWS secret key", re.compile(
        r"(?i)\baws_secret_access_key\b\s*[=:]\s*['\"]?(?![A-Za-z0-9/+]{0,33}EXAMPLEKEY)[A-Za-z0-9/+]{40}\b")),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{60,})\b")),
    ("Slack token", re.compile(r"\bxox[bpar]-[0-9A-Za-z-]{20,}\b")),
)
_ALLOW = "pragma: allowlist secret"
_HUNK = re.compile(rb"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def _diff_path(name: str) -> str | None:
    """The path of a diff's ``+++`` header (``b/<path>``, or git's C-quoted form for a
    name with special characters, after which git may put a tab); None for
    ``/dev/null`` (a deleted file)."""
    name = name[:-1] if name.endswith("\t") else name
    if name.startswith('"') and name.endswith('"'):
        inner = name[1:-1]
        try:
            name = inner.encode("latin-1", "backslashreplace").decode("unicode_escape") \
                .encode("latin-1").decode("utf-8", "replace")
        except (UnicodeError, ValueError):
            name = inner
    return name[2:] if name.startswith("b/") else None


def added_secrets(root: str | Path, before: str, after: str,
                  skip: tuple[str, ...] = ()) -> list[tuple[str, int, str]]:
    """``[(path, line, kind)]`` for every line the diff *before* -> *after* adds that
    holds a credential (``_SECRET_SHAPES``). Only added lines count: a line already in
    the file at *before* is not this change's. Paths under a *skip* prefix (the run's
    renderer-owned REPORT) and binary files are not read."""
    prefixes = tuple(_safe(path, prefix=True) for path in skip)
    raw = _run(root, "-c", "core.quotePath=false", "diff", "--no-color", "--no-ext-diff",
               "--no-renames", "-U0", before, after)
    hits: list[tuple[str, int, str]] = []
    path: str | None = None
    line = 0
    header = False             # between a "diff --git" line and the file's first hunk
    for row in raw.split(b"\n"):
        if row.startswith(b"diff --git "):
            header, path = True, None
            continue
        if header:
            if row.startswith(b"+++ "):
                path = _diff_path(row[4:].decode("utf-8", "replace"))
                if path and any(path == p.rstrip("/") or path.startswith(p) for p in prefixes):
                    path = None
            elif row.startswith(b"@@"):
                header = False
            else:
                continue
        match = _HUNK.match(row)
        if match:
            header = False
            line = int(match.group(1))
            continue
        if row.startswith(b"+") and path is not None and not header:
            text = row[1:].decode("utf-8", "replace")
            if _ALLOW not in text:
                for kind, pattern in _SECRET_SHAPES:
                    if pattern.search(text):
                        hits.append((path, line, kind))
                        break
            line += 1
    return hits
