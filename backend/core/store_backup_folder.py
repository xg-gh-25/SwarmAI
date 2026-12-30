"""The folder the backups are in, ``<app data dir>/backups``: what it says to whoever opens it,
what is put there by hand, and how much disk all of it takes.

SwarmAI's own copies are in ``stores/`` and ``databases/`` (``OWN``) and are looked after by the
modules that write them. Anything else directly in the folder was put there by hand, or by an
agent that made its own copy:

- what was there when this first ran (``begin``) is never removed by itself: it may be the only
  copy of something, made before the databases were backed up;
- what appears later is removed once it was there on ``BY_HAND_DAYS`` days, and only while every
  database has a checked copy made after it appeared. Its name and size are logged. The days on
  which this ran are counted, not the time between two clock readings: a clock that was wrong for
  one run takes nothing away.

When something was first seen is kept in ``.seen.json``, not read from the file: a copy keeps the
time of what it was made from. A record that cannot be read counts everything as there before. A
``README.txt`` in the folder says all this. Nothing outside the folder is ever touched, and a
link in it is removed as a link.

Public: ``backups_root``, ``begin``, ``look_after``, ``disk_use``.
"""
from __future__ import annotations

import json
import logging
import os
import stat
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from core import store_backup as sb
from core import store_databases

logger = logging.getLogger(__name__)

BY_HAND_DAYS = 30
_SEEN, _README = ".seen.json", "README.txt"
OWN = frozenset({"stores", "databases", _SEEN, _SEEN + ".tmp", _README, _README + ".tmp"})

README = f"""SwarmAI's backups of this machine's data

stores/      your files, every hour (the last 24, and one per day for 14 days)
databases/   chats, sessions, ToDos and what was learned, every day (7 days, then one per
             week for 4 weeks) and before a risky change (the newest 3, for 14 days)

To get something back: Settings > This app.
To make a copy before a risky change, tell SwarmAI, or run:
  py -m core.store_backup take --why "what you are about to do"

Do not put copies here by hand. What is put here all the same is removed after {BY_HAND_DAYS} days
on which SwarmAI ran.
What was already here before SwarmAI looked after this folder is left alone: delete it yourself
when you no longer need it.

----

SwarmAI 在这台机器上的备份

stores/      你的文件，每小时一次（最近 24 份，另外 14 天内每天一份）
databases/   聊天、会话、待办和学到的东西，每天一次（最近 7 天，再往前每周一份、共 4 周），
             有风险的改动之前也会做一份（最新 3 份，最多 14 天）

找回东西：设置 > 这个应用。
请不要手工往这里放副本：放进来的东西，SwarmAI 运行满 {BY_HAND_DAYS} 天后会被删除。
在 SwarmAI 开始管理这个文件夹之前就在这里的东西不会动，不需要时请你自己删除。
"""


def backups_root(data_dir: Optional[Path] = None) -> Path:
    return store_databases.databases_root(data_dir).parent


def _by_hand(root: Path) -> list[str]:
    try:
        return sorted(n for n in os.listdir(root) if n not in OWN)
    except FileNotFoundError:
        return []


def _read(root: Path) -> Optional[dict]:
    """``{"before": [names], "seen": {name: (when, on how many days, the last)}}``, or None: none yet, or not readable."""
    try:
        doc = json.loads((root / _SEEN).read_text(encoding="utf-8"))
        return {"before": [str(n) for n in doc["before"]],
                "seen": {str(k): (datetime.fromisoformat(v[0]), int(v[1]), str(v[2]))
                         for k, v in doc["seen"].items()}}
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError):
        logger.warning("backups folder: %s unreadable; what is there counts as there before",
                       root / _SEEN, exc_info=True)
        return None


def _write(root: Path, doc: dict) -> None:
    extra = {"used": doc["used"]} if "used" in doc else {}
    sb._write_json(root / _SEEN, {"before": sorted(doc["before"]),
                                  "seen": {k: (v[0].isoformat(), *v[1:]) for k, v in doc["seen"].items()}, **extra})


def begin(data_dir: Optional[Path] = None) -> dict:
    """The record of the folder, made with everything there now when there is none; and the
    README."""
    root = backups_root(data_dir)
    root.mkdir(parents=True, exist_ok=True)
    doc = _read(root)
    if doc is None:
        doc = {"before": _by_hand(root), "seen": {}}
        _write(root, doc)
        if doc["before"]:
            logger.info("backups folder: %d item(s) were here before (%s); they are never removed "
                        "automatically", len(doc["before"]), ", ".join(doc["before"][:20]))
    readme = root / _README
    try:
        if not readme.is_file() or readme.read_text(encoding="utf-8") != README:
            tmp = readme.with_name(_README + ".tmp")
            tmp.write_text(README, encoding="utf-8")
            os.replace(tmp, readme)
    except (OSError, ValueError):
        logger.warning("backups folder: README not written", exc_info=True)
    return doc


def _copied_since(root: Path, when: datetime, now: datetime) -> bool:
    """Every database there is has a checked copy made after *when*."""
    copies = store_databases.list_copies(root / "databases")
    newest = [store_databases._newest(copies, s, now)
              for s in store_databases._there(root.parent, None)]
    return bool(newest) and all(c is not None and c.time > when for c in newest)


def _size(path: Path, seen: set) -> int:
    """The bytes of *path* on the disk, a file with several names once; no link followed."""
    try:
        st = os.lstat(path)
    except OSError:
        return 0
    if not stat.S_ISDIR(st.st_mode):
        if st.st_nlink > 1:
            if (st.st_dev, st.st_ino) in seen:
                return 0
            seen.add((st.st_dev, st.st_ino))
        return st.st_size
    try:
        with os.scandir(path) as it:
            names = [e.path for e in it]
    except OSError:
        return 0
    return sum(_size(Path(p), seen) for p in names)


def _remove(root: Path, name: str) -> None:
    """One entry directly in *root*, a link as a link; never a mounted disk."""
    path = root / name
    if name in OWN or os.sep in name or path.parent != root or os.path.ismount(path):
        raise ValueError(f"not removed: {path}")
    if path.is_dir() and not sb.is_link(path):
        sb._rmtree(path)
    else:
        sb._unlink(path)


def look_after(data_dir: Optional[Path] = None, now: Optional[datetime] = None) -> list[str]:
    """Notes what is new in the folder, removes what was put there by hand long enough ago
    (module doc), and measures the disk all of it takes. Returns the names removed."""
    root = backups_root(data_dir)
    now = now or datetime.now(timezone.utc)
    doc = begin(data_dir)
    before, there = set(doc["before"]), _by_hand(root)
    removed = []
    today, seen = now.date().isoformat(), {}
    for name in (n for n in there if n not in before):
        when, days, last = doc["seen"].get(name, (now, 0, ""))
        seen[name] = (when, days + (last != today), today)
        if seen[name][1] <= BY_HAND_DAYS or not _copied_since(root, when, now):
            continue
        size = _size(root / name, set())
        try:
            _remove(root, name)
        except (OSError, ValueError):
            logger.warning("backups folder: %s not removed", name, exc_info=True)
            continue
        del seen[name]
        removed.append(name)
        logger.warning("backups folder: removed %s (%d bytes), put there by hand and first seen on "
                       "%s", name, size, when.date().isoformat())
    used = _used(root)
    if removed or used is None or used["at"][:10] != now.isoformat()[:10]:
        # once a day: it looks at every file of every snapshot
        used = {"bytes": _size(root, set()), "at": now.isoformat()}
    _write(root, {"before": before, "seen": seen, "used": used})
    return removed


def _used(root: Path) -> Optional[dict]:
    try:
        used = json.loads((root / _SEEN).read_text(encoding="utf-8"))["used"]
        return {"bytes": int(used["bytes"]), "at": str(used["at"])}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def disk_use(data_dir: Optional[Path] = None) -> Optional[int]:
    """The bytes all backups take, as last measured (once a day, after that day's copies);
    None before that."""
    used = _used(backups_root(data_dir))
    return used["bytes"] if used else None
