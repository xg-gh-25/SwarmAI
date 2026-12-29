"""What was withdrawn from the main cognition files, read from the records (design
docs/design/2026-10-30-brain-driven.md §2.2).

A withdrawal removes an entry from its main file; its original text, status and reason stay
in the write journal (``ingestion_writes`` op ``user_redact``: ``anchors_absent`` holds the
original, ``relations`` the redaction anchor, reason and status). Readers that need that
history read it here, never from the main files:

- re-ingestion: a unit that restates a withdrawn entry (status ``withdrawn``, or
  ``overridden`` by a newer declared decision) is refused, so what was taken out does not come back (it did once: a withdrawn lesson was written
  again into another file the next day). A restatement is refused
  (``restating``).
- recurrence: a closed gap or a done item (status ``closed`` / ``done``) that comes back is
  written again, as a new entry; it is never refused as a duplicate.
- undone: a withdrawal whose entry was put back (status ``restored``) is no longer a
  withdrawal: it is left out of ``records`` (``UNDONE``); nor is an entry moved to its home
  (``MOVED``: in force there, under the same identity).

Public: ``Record``, ``records``, ``normalize``, ``restating``, ``ANCHOR_PREFIX``,
``REFUSING``.
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
from dataclasses import dataclass

logger = logging.getLogger(__name__)

ANCHOR_PREFIX = "withdrawn:"
# a withdrawal that refuses a restatement; closed / done are history a recurrence may repeat
REFUSING = frozenset({"withdrawn", "overridden"})
# a withdrawal that was undone: its entry is back in the file
UNDONE = "restored"
# an entry CDF wrote again at its home and took out of its old file: it is in force there,
# so it is no withdrawal (governed_edit.WITHDRAW_STATUSES)
MOVED = "moved"
_COMMENT = re.compile(r"<!--.*?-->", re.S)
_LEAD = re.compile(r"^\s*-\s*\[[^\]]*\]\s*")
_MARKUP = re.compile(r"[*`_>#]+")
_SPACE = re.compile(r"\s+")
MIN_RESTATED = 40        # characters of a unit's body that must appear verbatim


@dataclass(frozen=True)
class Record:
    op_id: str
    path: str
    text: str
    status: str
    reason: str
    # the withdrawn unit's identity, the last part of its redaction anchor (``cand:<id>``);
    # empty when the record names none
    identity: str = ""

    @property
    def anchor(self) -> str:
        return ANCHOR_PREFIX + self.op_id


def normalize(text: str) -> str:
    """Comparable form of an entry or a unit: no comments, no list lead or type label, no
    markdown markup, one space, lower case."""
    out = _COMMENT.sub(" ", text or "")
    out = "\n".join(_LEAD.sub("", line) for line in out.splitlines())
    return _SPACE.sub(" ", _MARKUP.sub(" ", out)).strip().lower()


def records(conn: sqlite3.Connection) -> list[Record]:
    """Every completed withdrawal, oldest first."""
    out: list[Record] = []
    for op_id, path, absent, relations in conn.execute(
            "SELECT op_id, target_path, anchors_absent, relations FROM ingestion_writes "
            "WHERE op_kind='user_redact' AND step='done' ORDER BY created_at"):
        try:
            texts = [t for t in json.loads(absent or "[]") if isinstance(t, str)]
            items = [r for r in json.loads(relations or "[]") if isinstance(r, dict)]
        except (TypeError, ValueError):
            continue
        if not texts:
            continue
        item = items[0] if items else {}
        if item.get("status") in (UNDONE, MOVED):
            continue
        identity = str(item.get("redact_anchor") or "").rsplit("#", 1)[-1] if item.get("redact_anchor") else ""
        out.append(Record(str(op_id), str(path or ""), texts[0], str(item.get("status") or "withdrawn"),
                          str(item.get("reason") or ""), identity))
    return out


def restating(unit: dict, withdrawn: list[Record]) -> list[Record]:
    """Every refusing withdrawal whose original contains the unit's body verbatim (after
    ``normalize``). A body shorter than ``MIN_RESTATED`` is never matched."""
    body = normalize(str(unit.get("what") or unit.get("text") or ""))
    if len(body) < MIN_RESTATED:
        return []
    return [r for r in withdrawn if r.status in REFUSING and body in normalize(r.text)]


def carried_by(unit: dict, records: list[Record], entries):
    """The one entry in force (``relations_v2.Entry``) that carried an overridden text
    forward, or None. Only when every record is ``overridden`` (a text the user withdrew
    never comes back, from any file) and exactly one entry in the same file as those
    records holds the unit's body."""
    if not records or any(r.status != "overridden" for r in records):
        return None
    body = normalize(str(unit.get("what") or unit.get("text") or ""))
    files = {r.path for r in records}
    found = [e for e in entries if e.path in files and body in normalize(e.text)]
    return found[0] if len({e.anchor for e in found}) == 1 else None
