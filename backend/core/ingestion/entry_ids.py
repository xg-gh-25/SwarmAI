"""The IDs a person sees on an entry, and which entries were taken out, for the Cognition
flow's entry list (flow_view.list_units, queries.item_detail).

An Evolution entry is numbered by the writer when it is rendered (``### C225 | <date>``,
writer._render_block); the number lives only in the file, never in ingestion.db. So it is
read from the file, by the unit's own ``<!-- cand:<unit id> -->`` marker:

- a block whose own (last) marker names the unit: the block's heading number, and the
  numbers on its ``**Holds:**`` line when it is a class entry;
- a unit folded into a class entry (writer.unfold's fold line
  ``- C226 (<date>): <title> <!-- cand:<id> -->``): the fold line's number;
- a withdrawn entry is no longer in the file: its number is read from the original text
  its withdrawal record keeps (``withdrawn.records``).

Withdraw is offered on every written entry (``redaction_anchor``): the anchor POST
/api/ingestion/redact takes, unless the unit was not written, has no file, is no longer in
that file (``markers_in``), was already taken out, or is a reference written as a document
of its own (governed_edit.withdraw refuses a whole document); the button could only fail.

Public: ``evolution_ids``, ``read_evolution_ids``, ``markers_in``, ``removed_entries``,
``redaction_anchor``, ``EVOLUTION_PATH``, ``is_entry_id``.
"""
from __future__ import annotations

from pathlib import Path
import re
import sqlite3
import threading
from typing import Any

EVOLUTION_PATH = ".context/EVOLUTION.md"
_HEAD = re.compile(r"^###\s+([CK]\d+)\b")
_ID = re.compile(r"\b[CK]\d+\b")
_ID_ONLY = re.compile(r"^[CKck]\d+$")
_FOLD_HEAD = re.compile(r"^-\s+([CK]\d+)\s+\(")
_CACHE: dict[str, tuple[tuple[int, int], dict[str, dict[str, Any]]]] = {}
_MARKERS: dict[str, tuple[tuple[int, int], frozenset[str]]] = {}
_LOCK = threading.Lock()


def is_entry_id(text: str) -> bool:
    """Whether *text* reads as an entry number (``C225``, ``k12``)."""
    return bool(_ID_ONLY.match((text or "").strip()))


def evolution_ids(content: str) -> dict[str, dict[str, Any]]:
    """``{unit id: {"entry_id": "C225", "holds": ["C079", ...]}}`` for every unit an
    EVOLUTION text names by its marker: a block's own marker takes the block's number
    and Holds list, a fold line's marker its own number (with no holds)."""
    from .units import _parse_evolution, cand_marker
    from .writer import _FOLD_LINE, _HOLDS_LISTS

    out: dict[str, dict[str, Any]] = {}
    for unit in _parse_evolution(content or "", "", {}):
        head = _HEAD.match(unit.text)
        if head is None:
            continue
        for fold in _FOLD_LINE.finditer(unit.text):
            out[fold.group(3)] = {"entry_id": f"{fold.group(1)}{fold.group(2)}", "holds": []}
        own = cand_marker(unit.text)
        if own and own not in out:
            holds: list[str] = []
            for held in _HOLDS_LISTS.finditer(unit.text):
                holds += [i for i in _ID.findall(held.group(1)) if i not in holds]
            out[own] = {"entry_id": head.group(1), "holds": holds}
    return out


def read_evolution_ids(workspace: Path) -> dict[str, dict[str, Any]]:
    """``evolution_ids`` of the workspace's EVOLUTION.md, read again only when its size or
    modification time changed; empty when the file cannot be read."""
    path = Path(workspace) / EVOLUTION_PATH
    try:
        stat = path.stat()
    except OSError:
        return {}
    key, stamp = str(path), (stat.st_mtime_ns, stat.st_size)
    with _LOCK:
        cached = _CACHE.get(key)
        if cached and cached[0] == stamp:
            return cached[1]
    try:
        ids = evolution_ids(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return {}
    with _LOCK:
        _CACHE[key] = (stamp, ids)
    return ids


def markers_in(workspace: Path, relative: str | None) -> frozenset[str]:
    """The unit ids whose own ``<!-- cand:<id> -->`` marker is in the workspace file
    *relative* (units._MARKER, the identity withdraw resolves an anchor by), read again
    only when the file's size or modification time changed; empty when it cannot be read."""
    if not relative:
        return frozenset()
    from .units import _MARKER
    path = Path(workspace) / relative
    try:
        stat = path.stat()
    except OSError:
        return frozenset()
    key, stamp = str(path), (stat.st_mtime_ns, stat.st_size)
    with _LOCK:
        cached = _MARKERS.get(key)
        if cached and cached[0] == stamp:
            return cached[1]
    try:
        found = frozenset(_MARKER.findall(path.read_text(encoding="utf-8", errors="replace")))
    except OSError:
        return frozenset()
    with _LOCK:
        _MARKERS[key] = (stamp, found)
    return found


def _own_document(store: str | None, target_path: str, destination_path: str | None) -> bool:
    """Whether the writer gave the unit a document of its own (governed_edit.withdraw refuses
    a whole document): a Knowledge or General Brain destination that is a folder
    (writer._target_path), and any Knowledge file outside ``Links/``, which the writer
    writes as the block alone (writer._compose_intended)."""
    if store in ("KNOWLEDGE", "COMMON_DDD") and not str(destination_path or target_path).endswith(".md"):
        return True
    return store == "KNOWLEDGE" and Path(target_path).parent.name != "Links"


def redaction_anchor(*, state: str | None, unit_id: str, target_path: str | None,
                     section: str | None, store: str | None, destination_path: str | None,
                     removed: bool, present: bool) -> str | None:
    """``<target_path>#<section>#cand:<unit id>`` for a unit whose entry can be withdrawn:
    written, with a file, its marker still in that file (*present*: ``markers_in``; an
    entry edited or consolidated out of it cannot be found), not already taken out, and
    not a whole document of its own; else None. The section part is informative: withdraw
    finds the entry by its identity."""
    if state != "written" or not target_path or removed or not present or not unit_id:
        return None
    if _own_document(store, target_path, destination_path):
        return None
    return f"{target_path}#{section or ''}#cand:{unit_id}"


def removed_entries(conn: sqlite3.Connection,
                    unit_ids: set[str] | None = None) -> dict[str, dict[str, Any]]:
    """``{unit id: {"status", "entry_id"}}`` for every entry a finished withdrawal took out
    of its file (status ``withdrawn`` / ``overridden`` / ``closed`` / ``done``), read from
    the one reader of the write journal (``withdrawn.records``). ``entry_id`` is read from
    the original text the record keeps (None when it has none). *unit_ids*: only these
    units (a page of the list); the original texts of the others are not parsed."""
    from .withdrawn import records
    try:
        found = records(conn)
    except sqlite3.Error:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for record in found:
        if not record.identity.startswith("cand:"):
            continue
        unit_id = record.identity[len("cand:"):]
        if unit_ids is not None and unit_id not in unit_ids:
            continue
        original = record.text.strip()
        entry_id = (evolution_ids(original).get(unit_id) or {}).get("entry_id")
        if entry_id is None:
            head = _HEAD.match(original) or _FOLD_HEAD.match(original)
            entry_id = head.group(1) if head else None
        out[unit_id] = {"status": record.status, "entry_id": entry_id}
    return out
