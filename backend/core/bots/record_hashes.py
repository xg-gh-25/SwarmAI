"""What the Bots page wrote into a Bot's protected records, to notice any other write
(design docs/design/2026-12-01-bots-entry.md §4A.2 B, step 5; 2026-12-01-bots-entry-closeout
§5.6 for the definition).

The records a wake reads and the person sets (``KINDS``):

- a Bot's ``policy.json``, ``goal.jsonl``, ``accepted.json``, ``state.json`` (paused,
  resumed) and ``watch.json`` (``core.bots.store``, in its protected store);
- the Bot's definition ``Bots/<id>/bot.yaml`` in the workspace, once the Bot has an
  acceptance (a draft's is not a running Bot's: the enable form checks it by its sha);
- ``brain_visibility.json``, one record for every Bot (``GLOBAL``): which Brains are
  ``internal-ok``.

They are written only by the caller-checked Bot routes, the product template's seed and
the Bot's own demotion of a reply class -- all through ``core.bots.store`` (the definition
through ``core.bots.definition_io``, and at every acceptance). The audit write gate denies
the store's files to an agent's file tools, but it does not parse Bash, and ``bot.yaml``
sits in the workspace any session writes. So every write through the store also records
the file's sha256 here (``note``), with a version one higher than the last, in ``data.db``
(``bot_record_hashes``, schema v31; v32 added the last four kinds); a wake, the Bot page,
the Host's sync and Needs You compare the files with the latest rows (``changed``). Any
other content -- an edit, or an older file put back -- is a change: the Bot does not wake,
is not pushed to another machine, its status is ``changed`` and Needs You says so, until
the person looks at the records on the Bots page and confirms them (``confirm``: the
current files become the latest rows; a changed ``brain_visibility.json`` is confirmed
for every Bot at once). Writes and checks both hold ``WRITE_LOCK``, so a check never sees a
file between its write and its row.

What it stops and what it does not: an agent that edits a record by mistake or because
some text told it to (getting the row in the database right as well is not an accident);
not a session that sets out to change the database too. Keeping that out needs the agent
in another system user or a sandbox, a design of its own.

A record that exists with no row is a change too: nothing at run time takes a file as it
is. The records of Bots made before the table (or before a kind) get their first rows
once, when the database is migrated (``baseline`` at v31, ``baseline_v32`` at v32, from the
files as they are then); after that a missing row means the row could not be written
(``note`` failed), the database was restored from an older copy or the records moved
without it -- each waits for the person's confirm. A missing file is not a change for a
record whose absence starts nothing or narrows what the Bot does (no policy, goal,
acceptance or definition: the Bot is not started; no visibility: every Brain is
owner-only; no watch list: nothing extra is told), but it is for ``state`` once a row says
it existed (a removed ``state.json`` would resume a paused Bot; every acceptance writes one
when there is none, so an accepted Bot always has it). A file that cannot be read (its permissions, a disk error) makes the check
``RecordsUnchecked`` -- the Bot does not wake that time and nothing says it was changed --
until it has been unreadable for ``UNREADABLE_BOUND_S``: then it is reported as changed, so
the person sees it in Needs You. When the database cannot be read, ``RecordsUnchecked`` is
raised.

One global record is checked by its own reader instead (``OTHER_GLOBAL_KINDS``):
``brain_harness.json`` (``core.bots.store.all_harness``), written by the person's route and
noted here the same way, read by the attribution carriers and SHIP; its content differing
from the latest row (``matches``) reads every Brain as hidden, so an edit outside the route
can only hide SwarmAI, never show it. It is not one of ``KINDS``: no Bot wake reads it, so it
never stops a Bot.

Public: ``KINDS``, ``STORE_KINDS``, ``GLOBAL``, ``OTHER_GLOBAL_KINDS``, ``RecordsUnchecked``,
``WRITE_LOCK``, ``record_path``, ``note``, ``changed``, ``matches``, ``confirm``, ``baseline``, ``baseline_v32``,
``WORDS`` (``WORDS_EN``; ``WORDS_ZH`` the same words in Chinese), ``UNREADABLE_BOUND_S``.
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

#: the protected records (module docstring)
KINDS = ("policy", "goal", "accepted", "state", "watch", "definition", "visibility")
#: a Bot's own records in its protected store (what a failed enable puts back)
STORE_KINDS = ("policy", "goal", "accepted", "state", "watch")
#: the kinds of schema v31 (``baseline``); v32 added the others (``baseline_v32``)
V31_KINDS = ("policy", "goal", "accepted")
#: the Bot id the one global record (``visibility``) is kept under
GLOBAL = "*"
_FILES = {"policy": "policy.json", "goal": "goal.jsonl", "accepted": "accepted.json",
          "state": "state.json", "watch": "watch.json"}
#: a missing file of these kinds is a change once a row says it existed (a removed
#: ``state.json`` would resume a paused Bot; every acceptance writes one, ``store.accept``)
_MISSING_IS_CHANGE = frozenset({"state"})
#: how the Bot page and Needs You name a record
WORDS_EN = {"policy": "its policy", "goal": "its goal",
            "accepted": "what you accepted (SOP, scripts, inputs)",
            "state": "whether it is paused", "watch": "the people and projects it watches",
            "definition": "its definition (bot.yaml)",
            "visibility": "which Brains are internal-ok"}
#: the same words in Chinese, for the Needs You item when the app runs in Chinese
#: (core/ui_language; the Bot's own status reason stays English)
WORDS_ZH = {"policy": "它的策略", "goal": "它的目标",
            "accepted": "你接受过的内容（SOP、脚本、输入）",
            "state": "它是否暂停", "watch": "它关注的人和项目",
            "definition": "它的定义（bot.yaml）",
            "visibility": "哪些 Brain 是 internal-ok"}
WORDS = WORDS_EN
#: how long a record file may be unreadable before it is reported as changed
UNREADABLE_BOUND_S = 15 * 60


class RecordsUnchecked(RuntimeError):
    """The database could not be read or written: the records were not checked."""


#: global records outside ``KINDS``: noted and checked like them, but no Bot wake reads
#: them, so a change never stops a Bot (``brain_harness.json``: read by the attribution
#: carriers and SHIP, ``core.bots.store.all_harness``, through ``matches``)
OTHER_GLOBAL_KINDS = ("harness",)


def _owner(bot_id: str, kind: str) -> str:
    return GLOBAL if kind == "visibility" or kind in OTHER_GLOBAL_KINDS else bot_id


def record_path(bot_id: str, kind: str) -> Path:
    from core.bots.store import HARNESS_FILE, VISIBILITY_FILE, bot_store_dir, bots_root
    if kind == "visibility":
        return bots_root() / VISIBILITY_FILE
    if kind == "harness":
        return bots_root() / HARNESS_FILE
    if kind == "definition":
        from config import get_swarmws
        from core.bots.definition import DEFINITION_FILE, bot_dir
        return bot_dir(Path(get_swarmws()), bot_id) / DEFINITION_FILE
    return bot_store_dir(bot_id) / _FILES[kind]


def _sha(bot_id: str, kind: str) -> Optional[str]:
    """The file's sha256, None when there is none. Raises OSError when it is there but
    cannot be read."""
    try:
        return hashlib.sha256(record_path(bot_id, kind).read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


def _connect() -> sqlite3.Connection:
    from database import db
    return sqlite3.connect(str(db.db_path), timeout=5)


def _insert(conn: sqlite3.Connection, bot_id: str, kind: str, sha: Optional[str]) -> None:
    bot_id = _owner(bot_id, kind)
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
    right after each write, under ``WRITE_LOCK``; ``visibility`` is kept under ``GLOBAL``
    whatever *bot_id*). False when the row cannot be written or the file read (logged):
    the write is then seen as a change at the next check and waits for the person's
    confirm, the safe side; the write itself stands."""
    try:
        sha = _sha(bot_id, kind)
    except OSError as exc:
        logger.warning("bots: the %s of %s cannot be read to record it (%s)", kind, bot_id,
                       type(exc).__name__)
        return False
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


#: (bot, kind) -> when its file was first found unreadable (monotonic), until it reads
_UNREADABLE: dict[tuple[str, str], float] = {}


def changed(bot_id: str) -> list[str]:
    """The kinds whose file is not what the Bot page last wrote, in ``KINDS`` order: a
    file whose sha differs from its latest row, or a file with no row at all (module
    docstring). Read only, under ``WRITE_LOCK``. Raises RecordsUnchecked when the database
    cannot be read, or a file cannot be read and has not been unreadable for
    ``UNREADABLE_BOUND_S`` yet."""
    import time
    with WRITE_LOCK:
        try:
            conn = _connect()
            try:
                latest = _latest(conn, bot_id)
                latest.update({k: v for k, v in _latest(conn, GLOBAL).items() if k == "visibility"})
            finally:
                conn.close()
        except sqlite3.Error as exc:
            logger.warning("bots: the records of %s cannot be checked (%s)", bot_id, type(exc).__name__)
            raise RecordsUnchecked(f"the records of {bot_id} cannot be checked") from None
        try:
            accepted = record_path(bot_id, "accepted").exists()
        except OSError:
            accepted = True
        out, unchecked = [], []
        for kind in KINDS:
            if kind == "definition" and not accepted:
                continue        # a draft's definition: checked by the enable form, not here
            key = (_owner(bot_id, kind), kind)
            try:
                sha = _sha(bot_id, kind)
            except OSError as exc:
                first = _UNREADABLE.setdefault(key, time.monotonic())
                logger.warning("bots: the %s of %s cannot be read (%s)", kind, bot_id, type(exc).__name__)
                if time.monotonic() - first >= UNREADABLE_BOUND_S:
                    out.append(kind)
                else:
                    unchecked.append(kind)
                continue
            _UNREADABLE.pop(key, None)
            if sha is None:
                if kind in _MISSING_IS_CHANGE and accepted and latest.get(kind):
                    out.append(kind)    # removed from an accepted Bot, which always has it
                continue        # no such record: the Bot is not started anyway
            if sha != latest.get(kind):
                out.append(kind)
        if unchecked and not out:
            raise RecordsUnchecked(f"the {', '.join(unchecked)} of {bot_id} cannot be read")
        return out


def matches(kind: str, sha: Optional[str]) -> Optional[bool]:
    """Whether *sha* (the file of the global record *kind* of ``OTHER_GLOBAL_KINDS`` as a
    reader just read it) is what the person's route last wrote: True when it equals the
    latest row, False when it differs or there is no row, None when the database cannot be
    read. Read only, under ``WRITE_LOCK``."""
    if kind not in OTHER_GLOBAL_KINDS:
        raise ValueError(f"{kind} is not a global record checked by its reader")
    with WRITE_LOCK:
        try:
            conn = _connect()
            try:
                latest = _latest(conn, GLOBAL).get(kind)
            finally:
                conn.close()
        except sqlite3.Error as exc:
            logger.warning("bots: the %s record cannot be checked (%s)", kind, type(exc).__name__)
            return None
    return latest is not None and latest == (sha or "")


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
    ``(bot_id, kind, sha256, at)`` per record file of ``V31_KINDS`` under *bots_root* as it
    is now. Read only; the migration inserts them (version 1). Never raises: a folder that
    cannot be read gives no rows (its Bot then waits for the person's confirm)."""
    return _baseline_files(bots_root, V31_KINDS)


def _baseline_files(bots_root: Path, kinds: tuple[str, ...]) -> list[tuple[str, str, str, str]]:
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
        for kind in kinds:
            try:
                data = (folder / _FILES[kind]).read_bytes()
            except OSError:
                continue
            out.append((folder.name, kind, hashlib.sha256(data).hexdigest(), now))
    return out


def baseline_v32(bots_root: Path, workspace: Optional[Path]) -> list[tuple[str, str, str, str]]:
    """The first rows of the kinds schema v32 added, from the files as they are when it
    runs: ``state`` and ``watch`` of every Bot under *bots_root*, ``definition`` of each
    Bot with an acceptance (its ``bot.yaml`` in *workspace*; drafts get none), and the one
    ``visibility`` row (under ``GLOBAL``). Read only, never raises (a file that cannot be
    read gives no row: its Bot waits for the person's confirm)."""
    from core.bots.definition import BOTS_DIR, DEFINITION_FILE, valid_bot_id
    from core.bots.store import VISIBILITY_FILE
    now = datetime.now(timezone.utc).isoformat()
    out = _baseline_files(bots_root, ("state", "watch"))
    try:
        folders = sorted(p for p in Path(bots_root).iterdir() if p.is_dir() and not p.is_symlink())
    except OSError:
        folders = []
    for folder in folders:
        if workspace is None or not valid_bot_id(folder.name) or not (folder / _FILES["accepted"]).is_file():
            continue
        try:
            data = (Path(workspace) / BOTS_DIR / folder.name / DEFINITION_FILE).read_bytes()
        except OSError:
            continue
        out.append((folder.name, "definition", hashlib.sha256(data).hexdigest(), now))
    try:
        data = (Path(bots_root) / VISIBILITY_FILE).read_bytes()
        out.append((GLOBAL, "visibility", hashlib.sha256(data).hexdigest(), now))
    except OSError:
        pass
    return out
