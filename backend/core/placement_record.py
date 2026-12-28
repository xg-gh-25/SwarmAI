"""placement_record — what the chats of this machine executed, and how they were asked to send it
out, one line per event.

``<data dir>/state/swarm-out/placement.jsonl``, written by the Host's daemon only, one writer at
a time. Each line is ``{at, session, turn, event}`` and:

- ``executed``: ``seconds`` that chats spent on shell commands and sub-agents, all chats together
  (no ``session``, no ``turn``), written once a minute of it has come together
  (core/placement_count); the reader sums them by day;
- ``reminded``: the count of a session passed its mark while a Hive had room
  (core/placement_nudge), with ``minutes`` and ``machines``;
- ``stayed``: the agent recorded why the work stays here (``swarm_out stay``), with ``why``
  (``WHY``) and, when given, ``note``, ``here`` (the part that needs this machine or the person)
  and ``rest`` (where the rest goes: run ids, or why nothing else stands alone). ``person`` and
  ``local`` need both (``split_missing``).

Older rows read as well: a ``reminded`` row has ``trigger`` (``subagents`` /
``long``) and no ``minutes``, an ``ended`` row closed a reminded turn, ``why`` may be
``finishing``, and a ``stayed`` row may have neither ``here`` nor ``rest``.

A dispatch has no line here: the dispatch log holds it (``dispatched_from``, ``sent_at``).
``at`` is UTC to the second, as ``sent_at`` is, so the two files compare. Rows older than
``KEEP_DAYS`` are dropped by a write, at most once a day. Read by core/placement_measure.

Public: ``WHY``, ``SPLIT_WHY``, ``NOTE_MAX``, ``split_missing``, ``path``, ``stamp``, ``when``, ``append``, ``rows``.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

#: why work stays on this machine: it needs the person along the way; this machine's data, build
#: or daemon; internal access no machine has now; a small change; anything else
WHY = ("person", "local", "private", "small", "other")
#: the reasons that hold for a part of the work, seldom for all of it: they say what was split
SPLIT_WHY = ("person", "local")
#: the most characters of ``note``, ``here`` and ``rest`` each
NOTE_MAX = 200
KEEP_DAYS = 90

_LOCK = threading.Lock()
_PRUNED_ON: Optional[date] = None


def split_missing(why: str, here: Optional[str], rest: Optional[str]) -> Optional[str]:
    """Why a ``stay`` is refused: *why* is one of ``SPLIT_WHY`` and it does not say what was
    split. None when it may be recorded. The one rule of the CLI and the route."""
    if why not in SPLIT_WHY:
        return None
    missing = [flag for flag, v in (("--here", here), ("--rest", rest)) if not (v or "").strip()]
    if not missing:
        return None
    return (f"--why {why} also needs {' and '.join(missing)}; nothing was recorded. Name the parts of the work "
            "first: --here \"<the part that needs this machine or the person>\" --rest \"<where the rest goes: "
            "run ids, or why nothing else stands alone>\". Needing to see it here seldom keeps the writing here: "
            "a mockup, screenshots or a sample of real data can go with the task as files in the Brain; what "
            "stays is the look at the result on real data. Send the rest out first (s_swarm-out), then record "
            "its run ids")


def path() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / "state" / "swarm-out" / "placement.jsonl"


def stamp(now: Optional[datetime] = None) -> str:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def when(value: Any) -> Optional[datetime]:
    """A stamp of this file or of the dispatch log as a time, None when it is not one."""
    try:
        got = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return got if got.tzinfo else got.replace(tzinfo=timezone.utc)


def append(event: str, session: Any, turn: Optional[str], at: Optional[str] = None, **fields: Any) -> None:
    """Write one row (blocking: call it off the event loop)."""
    global _PRUNED_ON
    line = json.dumps({"at": at or stamp(), "session": session, "turn": turn, "event": event, **fields},
                      ensure_ascii=False) + "\n"
    with _LOCK:
        p = path()
        p.parent.mkdir(parents=True, exist_ok=True)
        today = datetime.now(timezone.utc).date()
        if _PRUNED_ON != today:
            _PRUNED_ON = today
            try:
                _prune(p)
            except OSError:     # tried again tomorrow; the row is written all the same
                logger.warning("placement_record: old rows not dropped", exc_info=True)
        with open(p, "a+b") as f:
            if f.tell():
                f.seek(-1, os.SEEK_END)
                if f.read(1) != b"\n":          # a write cut short: its line stays its own
                    line = "\n" + line
            f.write(line.encode("utf-8"))


def _prune(p: Path) -> None:
    """Drop the rows older than KEEP_DAYS and lines that are no row (a torn one)."""
    if not p.exists():
        return
    cutoff = datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)
    lines = _lines(p)
    kept = [ln for ln in lines if (r := _row(ln)) is not None and when(r["at"]) >= cutoff]
    if len(kept) == len(lines):
        return
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=".placement.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("".join(ln + "\n" for ln in kept))
        os.replace(tmp, p)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _lines(p: Path) -> list[str]:
    """The file's lines; a character cut in half (a write cut short) spoils its line only."""
    return p.read_text(encoding="utf-8", errors="replace").split("\n")[:-1]


def _row(line: str) -> Optional[dict[str, Any]]:
    try:
        row = json.loads(line)
    except ValueError:
        return None
    return row if isinstance(row, dict) and when(row.get("at")) is not None else None


def rows() -> list[dict[str, Any]]:
    """Every readable row in file order; [] without a file."""
    try:
        lines = _lines(path())
    except FileNotFoundError:
        return []
    return [r for ln in lines if (r := _row(ln)) is not None]
