"""The one product writer of a Bot's definition, ``Bots/<id>/bot.yaml`` (design
docs/design/2026-12-01-bots-entry-closeout.md §5.6).

``bot.yaml`` sits in the workspace, where any session can write it; once the Bot has an
acceptance its sha is a protected record (``core.bots.record_hashes``, kind
``definition``): a wake, the Host's sync and Needs You compare the file with what the
product last wrote, and anything else stops the Bot until the person confirms it. So the
product writes the file only here, and every write of an enabled Bot's definition records
its hash in the same ``WRITE_LOCK``:

- ``write_new_at(dir_fd, data)``: a draft's copy (a template added on the Bots page,
  ``core.bots.drafts``). Through the folder's descriptor, never through a link, never over
  a file. No hash: a draft is not a running Bot, its enable form checks the file by its
  sha;
- ``create_new(path, data)``: the same for a path (the product template's seed); the
  seed's acceptance records the hash (``store.accept`` notes the definition);
- ``replace_enabled(workspace, bot_id, text, expect_sha=...)``: a change of an enabled
  Bot's definition made by the product (an input added or taken away on the Bot page,
  ``store.add_input`` / ``store.remove_input``): only while the file is still the one
  *expect_sha* names (``DefinitionChanged`` otherwise), by a rename (a link at
  ``bot.yaml`` is replaced, never followed), then ``record_hashes.note``.

A static test (``tests/test_bots_k_records.py``) fails on any other production module
that writes ``bot.yaml``. A session writing the file directly bypasses all of this and is
seen at the next check, which is the point.

Public: ``DefinitionChanged``, ``sha_of``, ``write_new_at``, ``create_new``,
``replace_enabled``.
"""
from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path
from typing import Optional

from core.bots.definition import DEFINITION_FILE, bot_dir

_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


class DefinitionChanged(ValueError):
    """The definition on disk is not the one the caller read: nothing was written."""


def sha_of(workspace: Path, bot_id: str) -> Optional[str]:
    """The sha256 of the Bot's ``bot.yaml`` as it is now, None when it cannot be read
    (or is a link)."""
    path = bot_dir(Path(workspace), bot_id) / DEFINITION_FILE
    try:
        if path.is_symlink():
            return None
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def write_new_at(dir_fd: int, data: bytes) -> None:
    """Create ``bot.yaml`` in the folder open as *dir_fd*; fails when anything (a file, a
    link) is there already."""
    fd = os.open(DEFINITION_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o644,
                 dir_fd=dir_fd)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)


def create_new(folder: Path, data: bytes) -> None:
    """Create ``bot.yaml`` in *folder*; fails when anything (a file, a link) is there."""
    fd = os.open(Path(folder) / DEFINITION_FILE,
                 os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o644)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)


def replace_enabled(workspace: Path, bot_id: str, text: str, *, expect_sha: str) -> None:
    """Replace the Bot's ``bot.yaml`` with *text* (its line endings as given) while it is
    still the file *expect_sha* names, then record its hash (module docstring). Raises
    DefinitionChanged (nothing written) and OSError."""
    from core.bots import record_hashes
    folder = bot_dir(Path(workspace), bot_id)
    with record_hashes.WRITE_LOCK:
        if sha_of(workspace, bot_id) != expect_sha:
            raise DefinitionChanged(f"{DEFINITION_FILE} changed meanwhile")
        fd, tmp = tempfile.mkstemp(prefix=f".{DEFINITION_FILE}.", dir=str(folder))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
                fh.write(text)
            os.replace(tmp, folder / DEFINITION_FILE)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        record_hashes.note(bot_id, "definition")
