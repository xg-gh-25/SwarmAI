"""Bots the product ships as templates (design docs/design/2026-11-27-bots.md §8, B3).

The Inbox Bot is every user's once they connect an Inbox conversation source (Slack,
mail, GitHub): ``seed_inbox_bot`` is called after such a source is connected
(``core.inbox.connect.add``) and at startup on the backend that runs the Inbox
(``main``), and does this only when ``Bots/inbox`` does not exist and the Bot's protected
store holds none of its records (``store.has_records``):

- writes ``Bots/inbox/bot.yaml`` (through ``definition_io.create_new``, the one writer of a
  definition) and ``SOP.md`` from ``templates/bots/inbox`` (shipped with the backend),
  creating the folder (never through a link, never over a file).
  When the person has an Outlook mail source (``core.inbox.sources.calendar``), the
  definition lists ``calendar`` as its second input (``inputs: [inbox, calendar]``);
  otherwise it is the shipped file as it is. An existing Bot is never rewritten: it gets
  the calendar from the Bot page (``store.add_input``);
- accepts the SOP, only while ``SOP.md``'s bytes are the shipped template's (what is
  accepted is product text, never text a session wrote meanwhile), with the definition's
  inputs, last: a seed that fails before it removes the folder it made, so the next one
  tries again.

The goal is the person's words when they write one on the Bot page; until then the Bot
works to its default goal, its definition's ``keeps`` line (``research.goal_line``). A Bot
whose protected store holds a record (its acceptance, or an older version's
``policy.json``) is the person's: deleting its folder does not bring the template back.

The AutoToDo Bot (``seed_autotodo_bot``, design 2026-12-24-todo-admission-and-close-judge
§5) is seeded the same way, at startup on the backend that runs the person's Bots.

Public: ``INBOX_BOT``, ``AUTOTODO_BOT``, ``template_dir``, ``definition_bytes``,
``seed_inbox_bot``, ``seed_autotodo_bot``.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Optional

import yaml

from core.bots.definition import BOTS_DIR, DEFINITION_FILE, SOP_FILE

logger = logging.getLogger(__name__)

INBOX_BOT = "inbox"
AUTOTODO_BOT = "autotodo"
_FILES = (DEFINITION_FILE, SOP_FILE)


def template_dir(bot_id: str = INBOX_BOT) -> Path:
    from utils.backend_bin import bundled_path
    return bundled_path("templates", "bots", bot_id)


def _write_new(path: Path, data: bytes) -> None:
    """Create *path* with *data*; fails when anything (a file, a link) is there."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o644)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)


#: the template's inputs line, and the one written when the person has an Outlook mail source
_INPUTS_LINE = b"inputs: [inbox]\n"
_INPUTS_WITH_CALENDAR = b"inputs: [inbox, calendar]\n"


def definition_bytes(source: Path, calendar: bool) -> bytes:
    """The template's ``bot.yaml``, with ``calendar`` as the second input when *calendar*.
    Raises ValueError when the shipped file no longer has the line this replaces."""
    data = (source / DEFINITION_FILE).read_bytes()
    if not calendar:
        return data
    if data.count(_INPUTS_LINE) != 1:
        raise ValueError("the Inbox Bot template's inputs line is not the one expected")
    return data.replace(_INPUTS_LINE, _INPUTS_WITH_CALENDAR)


def seed_inbox_bot(workspace: Path, calendar: Optional[bool] = None) -> Optional[str]:
    """Create the Inbox Bot from its template (module docstring). *calendar*: whether the
    person has an Outlook mail source (None: look, ``calendar.has_outlook_source``).
    Returns ``created`` or None when nothing was done. Blocking (file writes, one
    read-only query); raises OSError on a write that fails half-way and ValueError for a
    shipped template it cannot read, before anything is made (the caller logs both)."""
    ws = Path(workspace)
    if not _may_seed(ws, INBOX_BOT):
        return None
    source = template_dir(INBOX_BOT)
    if calendar is None:
        from core.inbox.sources.calendar import has_outlook_source
        calendar = has_outlook_source()
    files = {name: (source / name).read_bytes() for name in _FILES}
    files[DEFINITION_FILE] = definition_bytes(source, calendar)
    return _seed(ws, INBOX_BOT, files, "the Inbox Bot")


def seed_autotodo_bot(workspace: Path) -> Optional[str]:
    """Create the AutoToDo Bot from its template (design
    docs/design/2026-12-24-todo-admission-and-close-judge.md §5), as ``seed_inbox_bot``
    does: only when ``Bots/autotodo`` does not exist and its protected store holds no
    record, the shipped SOP accepted with the definition's inputs. Called at startup on
    the backend that runs the Bots for the person (``main``), once the ``todos`` input is
    installed (core/todo_bot_input). Returns ``created`` or None."""
    ws = Path(workspace)
    if not _may_seed(ws, AUTOTODO_BOT):
        return None
    source = template_dir(AUTOTODO_BOT)
    files = {name: (source / name).read_bytes() for name in _FILES}
    return _seed(ws, AUTOTODO_BOT, files, "the AutoToDo Bot")


def _may_seed(ws: Path, bot_id: str) -> bool:
    from core.bots import store
    root = ws / BOTS_DIR
    folder = root / bot_id
    if root.is_symlink() or folder.is_symlink() or folder.exists():
        return False
    return not store.has_records(bot_id)   # a record: the person's Bot, removed on purpose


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
