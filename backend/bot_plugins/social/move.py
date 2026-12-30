"""The one move of what the publishing Bot kept for one platform into what all channels share
(docs/design/2026-12-31-social-bot.md, "What is kept").

While there is no ``shared/`` and a channel's folder has ``settings.json`` or ``topics.json``, that Bot's
files are in force and the Social Bot makes nothing. ``move``:

1. a snapshot by the one owner of backups (``core.store_backup.take``), in which every file of the folder
   is then looked for: there, as large, a JSON file the same bytes. Without that nothing moves;
2. the channel's own settings go into its ``channel.json``, which means nothing before the last step;
3. the shared settings, the topics and the day the timer last took its turn are written into a new folder
   nothing reads, read back and compared, and that folder gets its name ``shared`` by one rename.

A stop anywhere leaves the old files in force and the next start begins again. They are never changed. One
that is no JSON is not left behind silently: its bytes go along as ``<name>.corrupt-<time>``, which the page
names, and the rest moves.

Public: ``move``, ``state``.
"""
from __future__ import annotations

import json
import logging
import os
import secrets
import shutil
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from bot_plugins.social import notes
from bot_plugins.social.platforms import PLATFORMS

logger = logging.getLogger(__name__)

SHARED = "shared"
_NEW = ".shared-"           # no channel's id begins with a point
_OLD = ("settings.json", "topics.json")
_moving = threading.Lock()
#: the folders whose move failed since this backend started
_failed: "set[Path]" = set()


class _NotMoved(Exception):
    """Why the old files stay in force."""


def _old(social: Path) -> "list[str]":
    """The channels with files of the Bot before; none once ``shared/`` is there."""
    if (social / SHARED).is_dir():
        return []
    return [p for p in PLATFORMS if any((social / p / name).is_file() for name in _OLD)]


def state(social: Path) -> Optional[str]:
    """None when nothing is to be moved, else ``moving`` (also before it began) or ``failed``."""
    if not _old(social):
        return None
    return "failed" if social in _failed else "moving"


def again(social: Path) -> None:
    """The person asked for another try: what ``state`` says until it is over."""
    _failed.discard(social)


def move(social: Path) -> Optional[str]:
    """Move once what is in *social* (``Services/social``); ``state`` after it. Blocks, minutes when the
    backup is large, and raises nothing: where it cannot be done the old files stay in force."""
    with _moving:
        for cut in social.glob(f"{_NEW}*"):
            shutil.rmtree(cut, ignore_errors=True)
        channels = _old(social)
        if channels:
            _failed.discard(social)
            try:
                if len(channels) > 1:       # one platform was all there was
                    raise _NotMoved(f"files of {len(channels)} Bots: {', '.join(channels)}")
                _share(social, channels[0], _backup(social))
                logger.info("social: what %s was written from is shared by all channels now", channels[0])
            except Exception as exc:  # noqa: BLE001: the old files are whole and stay in force
                _failed.add(social)
                logger.warning("social: nothing was moved: %s", exc, exc_info=True)
        return state(social)


# ── the backup ───────────────────────────────────────────────────────────────

def _backup(social: Path) -> Path:
    """Where the checked copy of *social* is."""
    from core import store_backup
    workspace = social.parents[1]
    # no database is touched, so no copy of one is asked for
    taken = store_backup.take("the Social Bot takes over what the publishing Bot kept", stores=(), workspace=workspace)
    snapshot = next((s for s in store_backup.list_snapshots(store_backup.stores_root())
                     if s.name == taken.snapshot and s.complete), None)
    if snapshot is None:
        raise _NotMoved("the backup is not there")
    copy = store_backup.data_dir(snapshot) / social.relative_to(workspace)
    for here, folders, names in os.walk(social):
        if Path(here).parent == social:
            folders[:] = [f for f in folders if f != "work"]       # what a cut run left, in no backup
        for name in names:
            file = Path(here, name)
            if file.is_symlink():
                continue
            kept, rel = copy / file.relative_to(social), file.relative_to(social)
            if not kept.is_file() or kept.stat().st_size != file.stat().st_size:
                raise _NotMoved(f"the backup lacks {rel}")
            if file.suffix == ".json" and kept.read_bytes() != file.read_bytes():
                raise _NotMoved(f"the backup of {rel} is not what it was made of")
    return copy


# ── the old shapes in the new ones ───────────────────────────────────────────

def _json(data: Optional[bytes], kind: type) -> Any:
    """The JSON of *data*, None when it is none of this *kind*."""
    try:
        value = json.loads(data) if data is not None else None
    except ValueError:
        return None
    return value if isinstance(value, kind) else None


def _written_by(home: Path) -> "dict[str, str]":
    """``{topic: its note}``: the newest one, before that one that was not sent back or put away."""
    found: "dict[str, tuple]" = {}
    for file in home.glob("notes/*/note.json"):
        try:
            note = _json(file.read_bytes(), dict)
        except OSError:
            continue
        if note and note.get("topic_id"):
            rank = (note.get("state") not in ("rejected", "dropped"), str(note.get("made_at")))
            if note["topic_id"] not in found or rank > found[note["topic_id"]][0]:
                found[note["topic_id"]] = (rank, file.parent.name)
    return {topic: note for topic, (_, note) in found.items()}


def _topics(old: "list[dict]", channel: str, notes: "dict[str, str]") -> "list[dict]":
    """The pool, in the order it had."""
    out, is_next = [], next((t["id"] for t in old if t.get("state") == "next"), None)
    for topic in old:
        was = topic.get("state")
        row = {**{k: v for k, v in topic.items() if k not in ("state", "was", "reason")},
               "next": topic["id"] == is_next or is_next is None and was == "writing" and topic.get("was") == "next",
               # put away by the person: for no channel, or it would be written elsewhere by surprise
               "out": was == "dropped" and not topic.get("reason"),
               "not_before": None, "channels": None, "core": None, "questions": [], "at": {}}
        if was in ("written", "writing") or was == "dropped" and topic.get("reason"):
            row["at"][channel] = {"state": was, "why": topic.get("reason"),
                                  "note_id": None if was == "dropped" else notes.get(topic["id"])}
        out.append(row)
    return out


def _share(social: Path, channel: str, copy: Path) -> None:
    from bot_plugins.social import store
    home = social / channel
    with notes._lock:
        had = {}
        for name in (*_OLD, "run.json"):
            file = home / name
            had[name] = file.read_bytes() if file.is_file() else None
            if had[name] is not None and had[name] != (copy / channel / name).read_bytes():
                raise _NotMoved(f"{name} was changed after the backup")
        settings, topics = _json(had["settings.json"], dict), _json(had["topics.json"], list)
        new: "dict[str, Any]" = {}
        if settings is not None:
            known = {**store.SHARED, **store.CHANNEL, "min_score": 8, **settings}     # 8: what it was there without a word
            new["settings.json"] = {k: known.get(k, default) for k, default in store.SHARED.items()}
            own = {k: known.get(k, default) for k, default in store.CHANNEL.items()}
            notes._write(home / "channel.json", {**own, "on": True, "days": list(range(7)), "window": False})
        if topics is not None:
            new["topics.json"] = _topics(notes._rows(topics), channel, _written_by(home))
        day = (_json(had["run.json"], dict) or {}).get("timer_day")
        if isinstance(day, str):
            new["run.json"] = {"timer_day": day}

        fresh = social / f"{_NEW}{secrets.token_hex(4)}"
        try:
            fresh.mkdir()
            for name, value in new.items():
                notes._write(fresh / name, value)
                if _json((fresh / name).read_bytes(), type(value)) != value:
                    raise _NotMoved(f"what was written of {name} is not what was there")
            for name in _OLD:
                if had[name] is not None and name not in new:
                    (fresh / f"{name}.corrupt-{datetime.now().strftime('%Y%m%d-%H%M%S')}").write_bytes(had[name])
            os.rename(fresh, social / SHARED)
        except BaseException:
            shutil.rmtree(fresh, ignore_errors=True)
            raise
