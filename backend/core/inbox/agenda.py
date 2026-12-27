"""When something the person must do falls due, and which notices are one thing to do (the
Inbox Bot's page and its count, docs/design/2026-12-27-bots-redesign.md).

An item of the 需要知道 lane either asks nothing (``""``) or needs an action
(``meta.needs_action``, triage); one that does is, by its ``due`` date against today
(local): ``late`` (before today), ``week`` (today to ``WEEK_DAYS`` ahead) or ``later``
(further ahead, or no date). ``week`` is what the person sees beside the replies and what
the Bot's count holds; the rest waits folded.

One system often sends the same notice once per account or region. ``batch`` names them as
one thing to do: same source, same author, same due date and the same subject once its
digits and case are gone. An item with no subject is its own.

A message that names an hour keeps it: ``local_due`` writes the moment in local time
(``2026-12-27T08:00+08:00``), so its first ten characters are always the person's own day,
and ``passed`` says when that moment is behind us while the day is not over yet.

Public: ``WEEK_DAYS``, ``local_due``, ``passed``, ``when``, ``batch``, ``week_keys``.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timedelta
from typing import Iterable, Optional

WEEK_DAYS = 7


def _meta(row: dict) -> dict:
    try:
        meta = json.loads(row.get("meta") or "{}")
    except ValueError:
        return {}
    return meta if isinstance(meta, dict) else {}


def local_due(text: str) -> str:
    """A due date as triage answered it, for ``meta.due``: a plain date as it is, a moment in
    local time to the minute (one with no offset is local already), ``""`` when it is
    neither. Midnight ends the day before, so it is written as that day's last minute."""
    text = str(text or "").strip()
    try:
        if len(text) <= 10:
            return date.fromisoformat(text).isoformat()
        at = datetime.fromisoformat(text).astimezone()
    except (ValueError, OverflowError, OSError):
        return text[:10]
    if at.hour == at.minute == 0:
        at -= timedelta(minutes=1)
    return at.isoformat(timespec="minutes")


def passed(due: str, now: Optional[datetime] = None) -> bool:
    """Whether the moment a due date names is behind us; a plain date never says."""
    if len(due) <= 10:
        return False
    try:
        return datetime.fromisoformat(due) <= (now or datetime.now().astimezone())
    except (ValueError, TypeError):
        return False


def when(row: dict, today: Optional[date] = None) -> str:
    """``late`` | ``week`` | ``later`` for an item that needs an action, else ``""``."""
    meta = _meta(row)
    if row.get("lane") != "aware" or not meta.get("needs_action"):
        return ""
    try:
        due = date.fromisoformat(str(meta.get("due") or "")[:10])
    except ValueError:
        return "later"
    days = (due - (today or date.today())).days
    return "late" if days < 0 else "week" if days <= WEEK_DAYS else "later"


def batch(row: dict) -> str:
    """The id shared by notices that are one thing to do (module docstring)."""
    subject = re.sub(r"[\d\W_]+", " ", str(row.get("title") or "")).strip().casefold()
    if not subject:
        return str(row.get("id") or "")
    key = "\n".join([str(row.get("source_id") or ""), str(row.get("author_id") or "").casefold(),
                     str(_meta(row).get("due") or "")[:10], subject])
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def week_keys(rows: Iterable[dict], today: Optional[date] = None) -> frozenset[str]:
    """One ``due:<batch>`` key per thing to do within the week among *rows*."""
    return frozenset(f"due:{batch(r)}" for r in rows if when(r, today) == "week")
