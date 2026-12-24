"""Where work an agent left for later goes (design
docs/design/2026-12-24-todo-admission-and-close-judge.md §6, D5).

A todo unit (core/ingestion/contracts_v2.TodoUnit: a run's REFLECT ``open_work``, a worker
Hive's session review) says why its work was left (``left_because``). The CDF writer
(``core.ingestion.writer._make_todo``) asks ``route`` before it writes anything, after
``hive_lessons.settle`` has queued the units of a Hive run:

- ``scope`` / ``capability`` / ``review_cap``: Swarm's own work the run could not do. It is
  handed to the Swarm Out hub as a follow-up task (``send``: one system message into the
  Swarm Out session through ``core.swarm_hub``, the entry a ToDo hand-off uses too), and
  the hub decides where it runs (AGENT R1). No ToDo is written. A follow-up carries its
  chain level: 1 for work a run left that was not itself a follow-up, one more than the
  level of the follow-up whose dispatch left it (``level_for``: the unit's origin is a
  Hive dispatch, or a pipeline run on this machine, one of a dispatch's runs by
  ``swarm_out.pipeline_run_ids``). The hub's dispatch names the follow-up (``swarm_out
  dispatch --followup fu_…``), which records the dispatch on it (``link``; a follow-up
  dispatched again, after a dispatch that failed, records each). Level ``MAX_AUTO_LEVEL + 1`` is not dispatched again: it becomes a ToDo of
  Swarm's whose start is the next day (``start_tomorrow``), for the AutoToDo Bot to judge.
  A long chain is Swarm's own matter, never the person's. That ToDo is a follow-up of its
  own (``record``, ``followup_id`` in its work packet), so a later hand-off of it is
  dispatched with ``--followup`` and keeps the chain's level: the hand-off's system head
  names the id (``core.todo_handoff.conductor_text``), read by ``of_todo`` from the
  record this module wrote for that ToDo, never from the packet's text.
- ``waits_on``: a ToDo of Swarm's with the unit's ``start_when``.
- ``needs_person``: a ToDo of the person's with the unit's ``person_reason``.

A follow-up's id is derived from the unit's (``followup_id``), and the hub's send uses it
as its client id, so a retry of the unit (a crash, a timeout) is the router's duplicate,
never a second follow-up. The records (``state/todo_followups.json`` in the app data
dir: ``{id: {unit_id, origin, level, title, project, source, at, dispatches}}``) are written only
here, under one lock.

Public: ``FOLLOWUP_KINDS``, ``MAX_AUTO_LEVEL``, ``FollowupError``, ``followup_id``,
``level_for``, ``route``, ``message``, ``send``, ``record``, ``link``, ``load``, ``of_todo``,
``start_tomorrow``.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import tempfile
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping, Optional

logger = logging.getLogger(__name__)

FOLLOWUP_KINDS = ("scope", "capability", "review_cap")
#: chain levels handed to the hub automatically; the next one becomes a ToDo (design §6)
MAX_AUTO_LEVEL = 2
FOLLOWUP_RE = re.compile(r"^fu_[0-9a-f]{12}$")
_DISPATCH_RE = re.compile(r"^so_[0-9a-f]{12}$")
_RUN_RE = re.compile(r"^run_[0-9a-f]{8}$")
#: dispatches one follow-up records at most (a dispatch that failed, then another)
MAX_DISPATCHES = 8
_FILE = "todo_followups.json"
_lock = threading.Lock()
_WHY = {"scope": "the task's scope did not allow it",
        "capability": "the machine it ran on lacked what it needs",
        "review_cap": "the review rounds ran out before it was fixed"}


class FollowupError(RuntimeError):
    """The hub did not take the follow-up (no session router here, or no answer): the unit
    is tried again later; nothing was recorded."""


def _path() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / "state" / _FILE


def load() -> dict[str, dict]:
    """Every follow-up record (``{}`` when there is none, or the file cannot be read)."""
    try:
        got = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def _save(records: dict[str, dict]) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(records, fh, ensure_ascii=False, sort_keys=True)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def followup_id(unit_id: str) -> str:
    """The follow-up id of a todo unit (the same on every retry of that unit)."""
    return "fu_" + hashlib.sha256(f"followup\n{unit_id}".encode()).hexdigest()[:12]


def _dispatches(rec: Mapping[str, Any]) -> list[str]:
    got = rec.get("dispatches")
    return [d for d in got if isinstance(d, str)] if isinstance(got, list) else []


def _level_of_origin(origin: str, records: Mapping[str, dict]) -> int:
    """The chain level an origin carries: that of the follow-up whose dispatch it is
    (``link``), or one of whose dispatches' pipeline runs it is; else 0 (work dispatched,
    or run, for itself)."""
    if _DISPATCH_RE.fullmatch(origin):
        return max((int(r.get("level") or 0) for r in records.values()
                    if origin in _dispatches(r)), default=0)
    from core.swarm_out import pipeline_run_ids
    return max((int(r.get("level") or 0) for r in records.values()
                if any(origin in pipeline_run_ids(d) for d in _dispatches(r))), default=0)


def level_for(origin: Optional[str]) -> int:
    """The chain level of work a run left (*origin*: its Hive dispatch, or its pipeline
    run's id): one more than its origin's (module docstring); 1 for work no follow-up's
    dispatch left."""
    if not origin or not (_DISPATCH_RE.fullmatch(origin) or _RUN_RE.fullmatch(origin)):
        return 1
    return _level_of_origin(origin, load()) + 1


def start_tomorrow() -> dict:
    """The start condition of a chain's last level: the next day (the AutoToDo Bot judges it
    then)."""
    return {"kind": "date", "at": (date.today() + timedelta(days=1)).isoformat(),
            "note": "a follow-up chain reached its last level: judge whether to dispatch it again"}


def route(spec: Mapping[str, Any]) -> dict:
    """Where the work of a todo unit's ToDo spec (core/ingestion/writer._todo_spec) goes:
    ``{"to": "followup", "level"}``, or ``{"to": "todo", "owner", "start_when",
    "person_reason", "level"?}``; ``{"to": "refuse", "why"}`` for a unit without
    ``left_because`` (one written before the field existed)."""
    lb = spec.get("left_because")
    if lb in FOLLOWUP_KINDS:
        level = level_for(spec.get("dispatch_id") or spec.get("run_id"))
        if level <= MAX_AUTO_LEVEL:
            return {"to": "followup", "level": level}
        return {"to": "todo", "owner": "swarm", "start_when": start_tomorrow(),
                "person_reason": None, "level": level}
    if lb == "waits_on":
        try:
            start = json.loads(str(spec.get("start_when") or ""))
        except ValueError:
            start = None
        return {"to": "todo", "owner": "swarm", "start_when": start, "person_reason": None}
    if lb == "needs_person":
        return {"to": "todo", "owner": "person", "start_when": None,
                "person_reason": spec.get("person_reason")}
    return {"to": "refuse", "why": "the unit says no left_because (written before the field existed)"}


def message(fid: str, spec: Mapping[str, Any], level: int) -> str:
    """The follow-up as the hub receives it: the system's lines (what it is, its level, how
    to dispatch it), then the work inside the UNTRUSTED fence (a run wrote it)."""
    from core.ingestion.untrusted_fence import FENCE_CLOSE, FENCE_NOTE, _inner
    lb = str(spec.get("left_because") or "")
    origin = spec.get("dispatch_id") or spec.get("run_id") or "a run on this machine"
    head = (f"Follow-up {fid} (chain level {level} of at most {MAX_AUTO_LEVEL}): work that {origin} "
            f"left because {_WHY.get(lb, lb)}, in Brain {spec.get('project') or '?'}. It is Swarm's "
            "own work, not a ToDo: carry it out where it can run (AGENT R1), choosing a machine "
            "that has what it needs (`swarm_out spec --needs ...`). Dispatch it with "
            f"`--followup {fid}` so its chain level is recorded; work it leaves again comes back "
            f"one level higher, and level {MAX_AUTO_LEVEL + 1} becomes a ToDo instead.")
    body = "\n".join(part for part in (
        f"Title: {spec.get('title') or ''}", str(spec.get("description") or ""),
        f"Acceptance: {spec.get('acceptance') or ''}") if part)
    return (f"{head}\n\n{FENCE_NOTE}\n<untrusted-entry source=\"followup:{lb}\">\n{_inner(body)}\n"
            f"{FENCE_CLOSE}")


async def send(spec: Mapping[str, Any], level: int, unit_id: str) -> str:
    """Hand the follow-up to the Swarm Out hub and record it; its id. Raises FollowupError
    when the hub cannot take it here (the writer tries the unit again later)."""
    import asyncio
    from core import session_registry, swarm_hub
    router = session_registry.session_router
    if router is None:
        raise FollowupError("no session router here: the Swarm Out hub cannot take the follow-up")
    fid = followup_id(unit_id)
    try:
        await swarm_hub.send(router, message(fid, spec, level), client_id=f"followup-{fid}",
                             label=f"followup-{fid[3:11]}")
    except swarm_hub.HubSendError as exc:
        raise FollowupError(str(exc)) from exc

    await asyncio.to_thread(record, fid, spec, level, unit_id)
    logger.info("todo follow-up %s (level %d) handed to the Swarm Out hub", fid, level)
    return fid


def record(fid: str, spec: Mapping[str, Any], level: int, unit_id: str) -> None:
    """Keep follow-up *fid* (a hub's, or the last level's ToDo: its hand-off names it with
    ``--followup``, so the chain's level is carried past the ToDo). Blocking; the first
    record of an id stays."""
    with _lock:
        records = load()
        records.setdefault(fid, {"unit_id": unit_id, "origin": spec.get("dispatch_id") or spec.get("run_id"),
                                 "level": level, "title": str(spec.get("title") or "")[:200],
                                 "project": spec.get("project"), "left_because": spec.get("left_because"),
                                 "source": spec.get("source"),
                                 "at": datetime.now(timezone.utc).isoformat(), "dispatches": []})
        _save(records)


def link(fid: str, dispatch_id: str) -> dict:
    """Record that *dispatch_id* carries follow-up *fid* (``swarm_out dispatch --followup``):
    ``{"ok", "level"}``, or ``{"ok": False, "detail"}`` for an unknown follow-up, a malformed
    id, or one dispatched ``MAX_DISPATCHES`` times already. A follow-up dispatched again
    (the first dispatch failed) keeps every dispatch, so each one's leftovers carry the
    chain's level. Blocking."""
    if not FOLLOWUP_RE.fullmatch(fid or "") or not _DISPATCH_RE.fullmatch(dispatch_id or ""):
        return {"ok": False, "detail": "not a follow-up id or dispatch id"}
    with _lock:
        records = load()
        rec = records.get(fid)
        if rec is None:
            return {"ok": False, "detail": f"no follow-up {fid} on this machine"}
        known = _dispatches(rec)
        if dispatch_id not in known:
            if len(known) >= MAX_DISPATCHES:
                return {"ok": False, "detail": f"{fid} was dispatched {len(known)} times already",
                        "level": rec.get("level")}
            rec["dispatches"] = [*known, dispatch_id]
            _save(records)
    return {"ok": True, "level": rec.get("level")}


def of_todo(row: Mapping[str, Any]) -> Optional[str]:
    """The follow-up a ToDo row carries (a chain's last level, ``record``), or None: its
    work packet's ``followup_id`` counts only when it is a follow-up id, this machine
    recorded it, and the record names the ToDo's own ``source`` (so an id copied into
    another ToDo's packet carries nothing). Blocking."""
    try:
        ctx = json.loads(row.get("linked_context") or "{}")
    except (TypeError, ValueError):
        return None
    fid = ctx.get("followup_id") if isinstance(ctx, dict) else None
    if not isinstance(fid, str) or not FOLLOWUP_RE.fullmatch(fid):
        return None
    rec = load().get(fid)
    if not isinstance(rec, dict) or not rec.get("source") or rec.get("source") != row.get("source"):
        return None
    return fid


__all__ = ["FOLLOWUP_KINDS", "FollowupError", "MAX_AUTO_LEVEL", "followup_id", "level_for", "link",
           "load", "message", "of_todo", "record", "route", "send", "start_tomorrow"]
