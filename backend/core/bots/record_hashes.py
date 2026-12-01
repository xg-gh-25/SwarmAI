"""What the Bots page wrote into a Bot's protected records, to notice any other write
(design docs/design/2026-12-01-bots-entry.md §4A.2 B, step 5).

A Bot's policy, goal and acceptance (``core.bots.store``: ``policy.json``,
``goal.jsonl``, ``accepted.json``) are written only by the caller-checked Bot routes, the
product template's seed, and the Bot's own demotion of a reply class -- all through
``core.bots.store``. The audit write gate denies them to an agent's file tools, but it
does not parse Bash, so a chat session can still write them by a shell command. So every
write through ``store`` also records the file's sha256 here (``note``), with a version one
higher than the last, in ``data.db`` (``bot_record_hashes``, schema v31); a wake, the Bot
page and Needs You compare the file with the latest row (``changed``). Any other content
-- an edit, or an older file put back -- is a change: the Bot does not wake, its status
is ``changed`` and Needs You says so, until the person looks at the records on the Bots
page and confirms them (``confirm``: the current files become the latest rows).

What it stops and what it does not: an agent that edits a record by mistake or because
some text told it to (getting the row in the database right as well is not an accident);
not a session that sets out to change the database too. Keeping that out needs the agent
in another system user or a sandbox, a design of its own.

A record that exists with no row is a change too: nothing at run time takes a file as it
is. The records of Bots made before this table get their first rows once, when the
database is migrated to v31 (``baseline``, from the files as they are then); after that
a missing row means the row could not be written (``note`` failed), the database was
restored from an older copy or the records moved without it -- each waits for the
person's confirm. A missing file is not a change: a Bot without its policy, goal or
acceptance is not started anyway, and a file put back later is compared with the latest
row. When the database cannot be read, ``RecordsUnchecked`` is raised: the Bot does not
wake that time and nothing says it was changed.

Public: ``KINDS``, ``RecordsUnchecked``, ``WRITE_LOCK``, ``record_path``, ``note``,
``changed``, ``confirm``, ``baseline``, ``WORDS``.
"""
from __future__ import annotations

import hashlib
import logging
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

#: the protected records, and their files under ``store.bot_store_dir``
KINDS = ("policy", "goal", "accepted")
_FILES = {"policy": "policy.json", "goal": "goal.jsonl", "accepted": "accepted.json"}
#: how the Bot page and Needs You name a record
WORDS = {"policy": "its policy", "goal": "its goal", "accepted": "what you accepted (SOP, scripts, inputs)"}


class RecordsUnchecked(RuntimeError):
    """The database could not be read or written: the records were not checked."""


def record_path(bot_id: str, kind: str) -> Path:
    from core.bots.store import bot_store_dir
    return bot_store_dir(bot_id) / _FILES[kind]


def _sha(bot_id: str, kind: str) -> Optional[str]:
    try:
        return hashlib.sha256(record_path(bot_id, kind).read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


def _connect() -> sqlite3.Connection:
    from database import db
    return sqlite3.connect(str(db.db_path), timeout=5)


def _insert(conn: sqlite3.Connection, bot_id: str, kind: str, sha: Optional[str]) -> None:
    conn.execute(
        "INSERT INTO bot_record_hashes (bot_id, kind, version, sha256, at) "
        "SELECT ?, ?, COALESCE(MAX(version), 0) + 1, ?, ? FROM bot_record_hashes "
        "WHERE bot_id = ? AND kind = ?",
        (bot_id, kind, sha or "", datetime.now(timezone.utc).isoformat(), bot_id, kind))


#: held by ``core.bots.store`` around a protected write and its ``note``, so two writers
#: of one record (a route, a wake's demotion) record their versions in the order their
#: files were written (this process is the only writer through the store)
WRITE_LOCK = threading.RLock()


def note(bot_id: str, kind: str) -> bool:
    """Record the file of *kind* as the Bot page wrote it (called by ``core.bots.store``
    right after each write, under ``WRITE_LOCK``). False when the row cannot be written
    (logged): the write is then seen as a change at the next check and waits for the
    person's confirm, the safe side; the write itself stands."""
    sha = _sha(bot_id, kind)
    try:
        conn = _connect()
        try:
            with conn:
                _insert(conn, bot_id, kind, sha)
        finally:
            conn.close()
    except sqlite3.Error as exc:
        logger.warning("bots: the %s of %s could not be recorded (%s)", kind, bot_id, type(exc).__name__)
        return False
    return True


def _latest(conn: sqlite3.Connection, bot_id: str) -> dict[str, str]:
    rows = conn.execute(
        "SELECT kind, sha256 FROM bot_record_hashes WHERE bot_id = ? AND version = "
        "(SELECT MAX(version) FROM bot_record_hashes h WHERE h.bot_id = bot_record_hashes.bot_id "
        "AND h.kind = bot_record_hashes.kind)", (bot_id,)).fetchall()
    return {str(k): str(s) for k, s in rows}


def changed(bot_id: str) -> list[str]:
    """The kinds whose file is not what the Bot page last wrote, in ``KINDS`` order: a
    file whose sha differs from its latest row, or a file with no row at all (module
    docstring). Read only. Raises RecordsUnchecked when the database cannot be read."""
    try:
        conn = _connect()
        try:
            latest = _latest(conn, bot_id)
            out = []
            for kind in KINDS:
                sha = _sha(bot_id, kind)
                if sha is None:
                    continue        # no such record: the Bot is not started anyway
                if sha != latest.get(kind):
                    out.append(kind)
            return out
        finally:
            conn.close()
    except (sqlite3.Error, OSError) as exc:
        logger.warning("bots: the records of %s cannot be checked (%s)", bot_id, type(exc).__name__)
        raise RecordsUnchecked(f"the records of {bot_id} cannot be checked") from None


def confirm(bot_id: str) -> list[str]:
    """The person looked at the records on the Bots page and keeps them: every changed one
    becomes the latest row. Returns the kinds confirmed. Raises RecordsUnchecked."""
    with WRITE_LOCK:
        kinds = changed(bot_id)
        for kind in kinds:
            if not note(bot_id, kind):
                raise RecordsUnchecked(f"the {kind} of {bot_id} could not be recorded")
    return kinds


def baseline(bots_root: Path) -> list[tuple[str, str, str, str]]:
    """The first rows for the Bots that exist when the table is made (schema v31): one
    ``(bot_id, kind, sha256, at)`` per record file under *bots_root* as it is now. Read
    only; the migration inserts them (version 1). Never raises: a folder that cannot be
    read gives no rows (its Bot then waits for the person's confirm)."""
    from core.bots.definition import valid_bot_id
    now = datetime.now(timezone.utc).isoformat()
    out = []
    try:
        folders = sorted(p for p in Path(bots_root).iterdir() if p.is_dir() and not p.is_symlink())
    except OSError:
        return out
    for folder in folders:
        if not valid_bot_id(folder.name):
            continue
        for kind in KINDS:
            try:
                data = (folder / _FILES[kind]).read_bytes()
            except OSError:
                continue
            out.append((folder.name, kind, hashlib.sha256(data).hexdigest(), now))
    return out
