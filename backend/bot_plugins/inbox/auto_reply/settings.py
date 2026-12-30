"""What the person set for automatic replies.

Kept in the Bots' protected store (``core.bots.store``) as ``auto_reply.json`` of the Inbox Bot,
written only by the person's route (``bot_plugins.inbox.routes``), with its hash in the database
(``core.bots.record_hashes``). An agent's shell can write the file but not by accident the hash
too. Content that differs from what the route wrote, or a removed file, is set aside whole: the
setting reads as new, off and empty, and the page says so (``outside``); the person's next change
starts from there, so nothing written elsewhere becomes theirs. While it cannot be checked it is off
and takes no change.

``mode_now`` is what holds: off without the Inbox Bot, while it is paused, or while its records
wait for the person's confirm.

Public: ``Settings``, ``Assistant``, ``MODES``, ``SettingsError``, ``load``, ``save``,
``mode_now``. All blocking: run them off the event loop.
"""
from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

MODES = ("off", "trial", "on")
KIND = "auto_reply"
MAX_NAMES = 200
MAX_CHARS = 200


class SettingsError(ValueError):
    """Why the setting was not saved: ``code``, and the value it is about."""

    def __init__(self, code: str, value: str = "") -> None:
        super().__init__(f"{code}: {value}" if value else code)
        self.code, self.value = code, value


@dataclass(frozen=True)
class Assistant:
    """An assistant that writes from a colleague's own account."""

    account: str    # the colleague's user name in the workspace
    name: str       # what the assistant calls itself


@dataclass(frozen=True)
class Settings:
    mode: str = "off"
    #: when the mode was last turned to trial or on: older messages are never decided
    since: str = ""
    #: always ask me for these people (user names)
    ask_for: tuple[str, ...] = ()
    #: ask me for everybody but ``only_for``; needed where no people directory is installed
    only_some: bool = False
    only_for: tuple[str, ...] = ()
    assistants: tuple[Assistant, ...] = ()
    #: what colleagues may be answered from: nothing of the person's own until they name it
    brains: tuple[str, ...] = ()
    files: tuple[str, ...] = ()
    #: the reply ends with a line saying it was sent automatically
    sign: bool = True
    #: not kept: "changed" outside the person's route (set aside), or "unchecked"
    outside: str = ""

    def out(self) -> dict:
        return {k: v for k, v in asdict(self).items() if k != "outside"}


def _bot() -> str:
    from core.messages.owners import INBOX
    return INBOX


def _path() -> Path:
    from core.bots.record_hashes import record_path
    return record_path(_bot(), KIND)


def _names(value: Any) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    names = dict.fromkeys(" ".join(str(v).split())[:MAX_CHARS] for v in value if isinstance(v, str))
    return tuple(n for n in names if n)[:MAX_NAMES]


def _user(name: str) -> str:
    return name.lstrip("@").strip().lower()


def _read(doc: Any) -> Settings:
    if not isinstance(doc, dict):
        return Settings()
    assistants = []
    for a in doc.get("assistants") or ():
        account, name = _user(str((a or {}).get("account") or "")), " ".join(str((a or {}).get("name") or "").split())
        if account and name:
            assistants.append(Assistant(account[:MAX_CHARS], name[:40]))
    return Settings(
        mode=doc.get("mode") if doc.get("mode") in MODES else "off", since=str(doc.get("since") or ""),
        ask_for=tuple(dict.fromkeys(_user(n) for n in _names(doc.get("ask_for")) if _user(n))),
        only_some=doc.get("only_some") is True,
        only_for=tuple(dict.fromkeys(_user(n) for n in _names(doc.get("only_for")) if _user(n))),
        assistants=tuple(assistants[:MAX_NAMES]), brains=_names(doc.get("brains")), files=_names(doc.get("files")),
        sign=doc.get("sign") is not False)


def load() -> Settings:
    """The setting as the person's route wrote it (module docstring)."""
    from core.bots import record_hashes, store
    with record_hashes.WRITE_LOCK:
        doc = store._read_json(_path())
        found = record_hashes.standing(_bot(), KIND)
    if found == "changed":
        logger.warning("inbox: the automatic-reply setting is not what the person set; set aside until they set it again")
        return Settings(outside=found)
    return replace(_read(doc), mode="off", outside=found) if found == "unchecked" else _read(doc)


def save(**changes: Any) -> Settings:
    """The person's change (only the fields named). Raises ``SettingsError``, and ``plugins.NotStarted``
    while the Inbox Bot's plugin does not run: then only a step down of the mode, a kind of pause, is written."""
    from core.bots import record_hashes, store
    from core.messages import store as inbox
    from bot_plugins.inbox.auto_reply import directory, facts, writer
    with record_hashes.WRITE_LOCK:
        before = load()
        if set(changes) != {"mode"} or changes["mode"] not in MODES[:MODES.index(before.mode)]:
            store.whole(_bot())
        if before.outside == "unchecked":
            raise SettingsError("unchecked")
        after = _read({**before.out(), **changes})
        for a in after.assistants:
            if not writer.usable_name(a.name):
                raise SettingsError("assistant_name", a.name)
        for path in after.files:
            if path not in before.files and facts.shared_file(path) is None:
                raise SettingsError("no_such_file", path)
            why = "" if path in before.files else facts.file_why_not(facts.shared_file(path))
            if why:
                raise SettingsError(f"file_{why}", path)
        for brain in after.brains:
            if brain not in before.brains and facts.brain_root(brain) is None:
                raise SettingsError("no_such_brain", brain)
        if after.mode != "off" and not directory.installed() and not (after.only_some and after.only_for):
            raise SettingsError("name_people_first")
        if after.mode == "off":
            after = replace(after, since="")
        elif before.mode == "off" or not before.since:
            after = replace(after, since=inbox.ts(inbox.now()))
        store._write_json(_path(), after.out())
        record_hashes.note(_bot(), KIND)
    return after


def mode_now(settings: Settings | None = None) -> str:
    """The mode that holds at this moment (module docstring)."""
    from config import get_swarmws
    from core.bots import record_hashes, store
    from core.bots.definition import DEFINITION_FILE, bot_dir
    mode = (settings or load()).mode
    if mode == "off":
        return mode
    try:
        there = (bot_dir(Path(get_swarmws()), _bot()) / DEFINITION_FILE).is_file()
        if not there or store.is_paused(_bot()) or not store.get_accepted(_bot()).get("at") \
                or record_hashes.changed(_bot()):
            return "off"
    except (record_hashes.RecordsUnchecked, OSError, ValueError):
        return "off"
    return mode
