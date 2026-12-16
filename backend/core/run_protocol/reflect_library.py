"""The pipeline lesson files a project's DDD could not take, in the shared Library (design
docs/design/2026-10-25-knowledge-delivery-gaps.md §3.1, part B / G1): read side only.

``Knowledge/Library/pipeline-lessons/<repo>.md``, one file per main checkout: in the
Recall index (``knowledge_store`` indexes all of ``Knowledge/``), and delivered the
first time a session touches the repo (``repo_guidance``, part A). Its name is the
checkout's directory name; the file's first line names the checkout, and a second
checkout with the same name has ``<name>-<sha256(path)[:8]>.md``. REFLECT no longer
writes these files (its lessons go to CDF); the files already on disk stay readable.

- ``find(workspace, root)`` — the existing file of one main checkout, read-only (for
  ``repo_guidance``); follows no symlink.

Public: ``SUBDIR``, ``LESSONS``, ``PENDING``, ``find``.

``LESSONS`` and ``PENDING`` are the section headings of the lesson files already on
disk, which the readers (``repo_guidance``, ``run_knowledge``) match exactly, so they
keep their original text.
"""
from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

SUBDIR = ("Knowledge", "Library", "pipeline-lessons")
# headings matched in existing files (see the module docstring), not new text
LESSONS = "## 经验"
PENDING = "## 待审"
_HEADER_RE = re.compile(r"^<!-- swarmai pipeline lessons for: (.+) -->$")
_PLAIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def _read(fd: int, name: str) -> "str | None":
    try:
        handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
    except FileNotFoundError:
        return None
    with os.fdopen(handle, "r", encoding="utf-8") as f:
        return f.read()


def _owner(text: "str | None") -> "str | None":
    first = (text or "").split("\n", 1)[0]
    m = _HEADER_RE.match(first)
    return m.group(1) if m else None


def _name(fd: int, root: str) -> str:
    base = Path(root).name
    base = base if _PLAIN.match(base) else "repo"
    plain = f"{base}.md"
    text = _read(fd, plain)
    if text is None or _owner(text) == root:
        return plain
    return f"{base}-{hashlib.sha256(root.encode('utf-8')).hexdigest()[:8]}.md"


def find(workspace: "str | Path", root: str) -> "Path | None":
    """The EXISTING lessons file of main checkout *root*, or None. Read-only: creates
    nothing and follows no symlink (repo_guidance calls this on every first touch)."""
    try:
        fd = os.open(Path(workspace), os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        return None
    try:
        for part in SUBDIR:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        name = _name(fd, root)
        if _owner(_read(fd, name)) != root:
            return None
        return Path(workspace).joinpath(*SUBDIR, name)
    except (OSError, UnicodeDecodeError):
        return None
    finally:
        os.close(fd)
