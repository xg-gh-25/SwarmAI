"""A Bot's ledger: what it is working on and what each wake did (design §1, §3).

One JSONL file per Bot, ``<app data>/state/pipeline_agent_audit/bots/<id>/ledger.jsonl``
(inside the audit write gate's directory, ``core.bots.store``). The executor is its only
writer (``append_record``, called from ``core.bots.executor`` alone); everything else —
the runner's pre-check, the Bots page, Needs You — reads it through ``read_ledger`` and
``summary``. Lines are appended whole; a line that is torn, not JSON, not an object or
of another version is skipped by the reader, never fatal.

Every record: ``{"v": 1, "at": ISO time, "bot": id, "kind": ...}`` and, by kind:

- ``wake`` — one per wake that got past the status check:
  ``wake`` (id), ``trigger`` ``{kind: input|timer|manual, value}``,
  ``outcome`` ``quiet`` | ``done`` | ``failed``, ``reason`` (why it failed, or what was
  new), ``threads`` ``[{thread, input, external}]``, ``facts`` ``{thread: facts}``,
  ``context`` — what the research step's context held, every unit of it:
  ``units`` ``[{brain, unit, path, line, visibility, group}]`` (the Brain units the
  executor recalled), ``personal`` ``[{kind, ref, thread}]`` (the personal facts it put
  in), ``cognition`` ``[{brain, query_sha, units}]`` (each recall call), ``reads``
  ``[{tool, path}]`` (each file the session read), ``sessions`` (the research session
  ids), ``actions`` ``[{action, thread, verdict, reason, result}]``, ``measures``
  ``{measure: number | null}``, ``cursors`` ``{input: cursor}`` (kept from a wake that did
  not fail, or that failed only on ``input_errors``), ``dm`` — the wake's one message to the person
  (``executor.send_wake_message``): ``{built, delivered, why, result, threads, told,
  digest, reminders?}`` with ``told`` ``{thread: facts sha}`` (each thread it told, and the facts it
  told it with), ``digest`` ``{kind: morning | update, day, threads}`` or null and
  ``reminders`` the open loops whose reminder line it held in full (their ``remind``
  records follow its outcome),
  ``input_errors`` ``{input: error type}`` (an input whose ``pending`` failed: the wake is
  ``failed``, and only the inputs it read have a cursor in it, which is kept),
  ``ran_at`` (the place it ran: ``local``, or the machine of a Bot whose home is another
  one) and ``research_at`` ``[{group, ran_at, location?, dispatch_id?, fell_back?, why?,
  tried?}]`` (where each group's research ran: here, a place it was delegated to, or here
  again because no place took it, core/bots/delegate);
- any kind: ``remote`` ``{location, seq}`` on a record the Host took from the machine a
  Bot runs on (core/bots/hosting; the Host appends it, through the executor);
- ``open`` ``{item, thread, what, due}`` / ``close`` ``{item}`` — something the Bot keeps
  track of until it is closed (``due`` a date, ``YYYY-MM-DD`` or empty). An open loop
  (``core.bots.loops``) is an ``open`` record with ``loop`` (``promised`` | ``waiting``)
  and ``input``, ``to``, ``to_name``, ``owner``, ``since`` (when it opened, ISO),
  ``title``, ``ref`` (the input's thread handle), ``external``, ``public``; its ``close``
  has ``why`` and ``by`` (``thread`` | ``person``);
- ``remind`` ``{item, day, why, actions}`` — one reminder attempt of an open loop on a
  local day (``why`` due | waiting, ``actions`` ``[{action, verdict, result}]``; an action
  done, held or refused settles it for the day, ``loops.done_today``);
- ``escalation`` ``{escalation, asks, summary, thread, proposal}`` (``asks``: the
  escalation kind, ``policy.ESCALATIONS``) /
  ``escalation_closed`` ``{escalation, why}`` — something only the person can decide. A
  reply-class proposal (``core.bots.ladder``, B5) is an escalation with ``auto_class``
  ``{id, source, counterpart, kind, public, ask_kinds, who}`` and ``sends`` (the drafts
  sent unedited it rests on: ``[{draft, item, send, sent_at}]``); its close says
  ``approved`` when the person approved it on the Bot page;
- ``class_change`` ``{class, change, why, by, entry, send}`` — a reply class became
  automatic (``change`` ``approved``, ``by`` ``person``) or stopped being so (``demoted``,
  ``by`` ``person`` | ``bot``, ``why`` what went wrong, ``send`` the automatic reply it was
  about). A wake's automatic replies are its ``actions`` rows ``auto_send`` ``{thread,
  class, draft, send, who}``.

Public: ``VERSION``, ``ledger_path``, ``append_record``, ``read_ledger``, ``summary``,
``summary_for``, ``FAILURE_STREAK``.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

VERSION = 1
KINDS = ("wake", "open", "close", "remind", "escalation", "escalation_closed", "class_change")
#: wakes failed in a row that make a Needs You BLOCKING item and the "failing" status
FAILURE_STREAK = 3
LAST_WAKES = 20


def ledger_path(bot_id: str) -> Path:
    from core.bots.store import bot_store_dir
    return bot_store_dir(bot_id) / "ledger.jsonl"


def append_record(bot_id: str, kind: str, **fields: Any) -> dict:
    """Append one record. Only the executor calls this (module docstring)."""
    if kind not in KINDS:
        raise ValueError(f"unknown ledger record kind {kind!r}")
    record = {**fields, "v": VERSION, "at": datetime.now(timezone.utc).isoformat(),
              "bot": bot_id, "kind": kind}
    line = json.dumps(record, ensure_ascii=False, default=str) + "\n"
    path = ledger_path(bot_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    # one write of one whole line in append mode: lines never interleave
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, line.encode("utf-8"))
    finally:
        os.close(fd)
    return record


def read_ledger(bot_id: str, *, kinds: Optional[tuple[str, ...]] = None) -> list[dict]:
    """Every readable record, oldest first; *kinds* keeps only those. Never raises."""
    try:
        text = ledger_path(bot_id).read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return []
    out = []
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict) or row.get("v") != VERSION or row.get("kind") not in KINDS:
            continue
        if kinds is None or row["kind"] in kinds:
            out.append(row)
    return out


def _open_items(records: list[dict]) -> list[dict]:
    opened: dict[str, dict] = {}
    for r in records:
        if r["kind"] == "open" and isinstance(r.get("item"), str):
            opened[r["item"]] = r
        elif r["kind"] == "close":
            opened.pop(str(r.get("item")), None)
    return list(opened.values())


def _open_escalations(records: list[dict]) -> list[dict]:
    opened: dict[str, dict] = {}
    for r in records:
        if r["kind"] == "escalation" and isinstance(r.get("escalation"), str):
            opened[r["escalation"]] = r
        elif r["kind"] == "escalation_closed":
            opened.pop(str(r.get("escalation")), None)
    return list(opened.values())


def summary(bot_id: str, records: Optional[list[dict]] = None,
            since: Optional[str] = None) -> dict:
    """What the page, the pre-check and Needs You read: the last wakes (newest first),
    each measure's series, the failure streak (failed wakes in a row, counting only those
    after *since*: the person resuming the Bot starts it again), open items and
    escalations, the saved input cursors, the last measured values, what the delivered
    messages told (``told``: thread -> facts sha), the last digest delivered and when the
    last timer wake was (``last_timer_at``)."""
    records = read_ledger(bot_id) if records is None else records
    wakes = [r for r in records if r["kind"] == "wake"]
    streak = 0
    for r in reversed(wakes):
        if r.get("outcome") != "failed" or (since and str(r.get("at") or "") <= since):
            break
        streak += 1
    series: dict[str, list[dict]] = {}
    last_measures: dict[str, Any] = {}
    cursors: dict[str, Any] = {}
    told: dict[str, str] = {}
    last_digest: Optional[dict] = None
    for r in wakes:
        for name, value in (r.get("measures") or {}).items():
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                series.setdefault(name, []).append({"at": r.get("at"), "value": value})
        if r.get("measures"):
            last_measures = dict(r["measures"])
        # a failed wake's cursors are not kept (it sees the same threads again), except the
        # wake that failed only because an input could not be read: the inputs it did read
        # keep theirs (the broken one has none in the record)
        if (r.get("outcome") != "failed" or r.get("input_errors")) and isinstance(r.get("cursors"), dict):
            cursors.update(r["cursors"])
        dm = r.get("dm")
        if isinstance(dm, dict) and dm.get("delivered"):
            if isinstance(dm.get("told"), dict):
                told.update({str(k): str(v) for k, v in dm["told"].items()})
            if isinstance(dm.get("digest"), dict):
                last_digest = {**dm["digest"], "at": r.get("at")}
    return {
        "last_wakes": list(reversed(wakes[-LAST_WAKES:])),
        "measures": series,
        "last_measures": last_measures,
        "failure_streak": streak,
        "open_items": _open_items(records),
        "open_escalations": _open_escalations(records),
        "cursors": cursors,
        "told": told,
        "last_digest": last_digest,
        "last_timer_at": next((r.get("at") for r in reversed(wakes)
                               if (r.get("trigger") or {}).get("kind") == "timer"), None),
        "last_wake_at": wakes[-1].get("at") if wakes else None,
    }


def summary_for(bot_id: str) -> dict:
    """``summary`` with the streak counted from the person's last resume."""
    from core.bots.store import resumed_at
    return summary(bot_id, since=resumed_at(bot_id))
