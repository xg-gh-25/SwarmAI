"""Bots the product ships as templates (design docs/design/2026-11-27-bots.md §8, B3): each a folder
(``bot.yaml``, ``SOP.md``) its plugin's manifest names (``core.bots.manifest``, ``TEMPLATES``).

The person adds one from the page (``core.bots.drafts``), or its plugin makes it for them:
``seed`` does this only when ``Bots/<id>`` does not exist and the Bot's protected
store holds none of its records (``store.has_records``):

- writes ``Bots/<id>/bot.yaml`` (through ``definition_io.create_new``, the one writer of a
  definition; the shipped file, or the text the plugin made of it) and ``SOP.md``,
  creating the folder (never through a link, never over a file). An existing Bot is never rewritten;
- accepts the SOP, only while ``SOP.md``'s bytes are the shipped template's (what is
  accepted is product text, never text a session wrote meanwhile), with the definition's
  inputs, last: a seed that fails before it removes the folder it made, so the next one
  tries again.

The goal is the person's words when they write one on the Bot page; until then the Bot
works to its default goal, its definition's ``keeps`` line (``research.goal_line``). A Bot
whose protected store holds a record (its acceptance, or an older version's
``policy.json``) is the person's: deleting its folder does not bring the template back.

Public: ``template_dirs``, ``seed``.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Callable, Optional

import yaml

from core.bots import plugins
from core.bots.definition import BOTS_DIR, DEFINITION_FILE, SOP_FILE

logger = logging.getLogger(__name__)


def template_dirs() -> dict[str, Path]:
    """The shipped templates: ``{Bot id: its folder}``."""
    from utils.backend_bin import bundled_path
    return {bot_id: bundled_path(*folder.split("/")) for bot_id, folder in plugins.templates().items()}


def _write_new(path: Path, data: bytes) -> None:
    """Create *path* with *data*; fails when anything (a file, a link) is there."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o644)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)


def _may_seed(ws: Path, bot_id: str) -> bool:
    from core.bots import store
    root = ws / BOTS_DIR
    folder = root / bot_id
    if root.is_symlink() or folder.is_symlink() or folder.exists():
        return False
    return not store.has_records(bot_id)   # a record: the person's Bot, removed on purpose


def seed(workspace: Path, bot_id: str, definition: "Optional[Callable[[bytes], bytes]]" = None) -> Optional[str]:
    """Create Bot *bot_id* from its template (module docstring); *definition* makes the ``bot.yaml``
    from the shipped one. Returns ``created`` or None when nothing was done. Blocking (file writes);
    raises OSError on a write that fails half-way and ValueError for a shipped template it cannot
    read, before anything is made."""
    ws = Path(workspace)
    if not _may_seed(ws, bot_id):
        return None
    source = template_dirs()[bot_id]
    files = {name: (source / name).read_bytes() for name in (DEFINITION_FILE, SOP_FILE)}
    if definition is not None:
        files[DEFINITION_FILE] = definition(files[DEFINITION_FILE])
    return _seed(ws, bot_id, files, f"the Bot {bot_id}")


def _seed(ws: Path, bot_id: str, files: dict[str, bytes], what: str) -> Optional[str]:
    """Write *files* into ``Bots/<bot_id>`` and accept the SOP while it is the shipped
    text, with the inputs of the definition written (module docstring)."""
    from core.bots import store
    root = ws / BOTS_DIR
    folder = root / bot_id
    # the inputs to accept: those of the bytes written here, parsed before anything is made
    # (never a re-read of bot.yaml a session could swap meanwhile)
    try:
        written = yaml.safe_load(files[DEFINITION_FILE].decode("utf-8"))
    except (UnicodeError, yaml.YAMLError) as exc:
        raise ValueError(f"the {what} template's {DEFINITION_FILE} cannot be read") from exc
    if not isinstance(written, dict) or not isinstance(written.get("inputs"), list):
        raise ValueError(f"the {what} template's {DEFINITION_FILE} has no inputs list")
    seeded_inputs = [str(k) for k in written["inputs"]]
    root.mkdir(exist_ok=True)
    try:
        folder.mkdir()
    except FileExistsError:
        return None     # made meanwhile
    made: list[Path] = []
    try:
        from core.bots import definition_io
        for name, data in files.items():
            made.append(folder / name)      # before the write: a file cut short goes too
            if name == DEFINITION_FILE:
                definition_io.create_new(folder, data)
            else:
                _write_new(folder / name, data)
        sop = folder / SOP_FILE
        if not sop.is_symlink() and sop.read_bytes() == files[SOP_FILE]:
            # accept keeps only those of the seeded inputs bot.yaml still lists; last: the
            # acceptance makes the Bot the person's (seeding never runs again)
            store.accept(ws, bot_id, inputs=seeded_inputs)
    except BaseException:
        # nothing half-made stays: the folder this call made goes, so the next seed tries again
        for p in made:
            p.unlink(missing_ok=True)
        try:
            folder.rmdir()
        except OSError:
            logger.warning("bots: the half-made %s folder could not be removed", what)
        raise
    logger.info("bots: %s was created from its template", what)
    return "created"
