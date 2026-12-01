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

**Reading is incremental.** The file only grows (one writer, whole lines appended), but
the Bot page, a wake, the Host's sync and Needs You read it many times, and a year of wakes
is tens of megabytes. ``read_ledger`` keeps each Bot's parsed records in memory with the
file's device and inode, the byte offset parsed up to (the end of its last whole line) and
a digest of the first bytes and of the bytes just before that offset; a read of a file
that grew parses only the
new whole lines after it, and anything else (another file, a shorter file, a rewrite the
digest sees) is parsed whole again. A torn last line waits until it is whole. The records
are shared between readers: they are read, never changed (a reader that needs another
shape copies). ``summary`` is cached the same way, per file state and *since*, and
returns its own copy of every list and mapping in it. Both are thread-safe. Only the
``MAX_CACHED`` most recently read Bots are kept: a year of busy wakes parses to well over
a hundred megabytes.

Public: ``VERSION``, ``ledger_path``, ``append_record``, ``read_ledger``, ``summary``,
``snapshot``, ``summary_for``, ``FAILURE_STREAK``.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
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


#: bytes before the parsed offset whose digest tells an append from a rewrite
_TAIL_CHECK = 4096


class _Cached:
    __slots__ = ("dev", "ino", "offset", "check", "records", "generation")

    def __init__(self, dev: int, ino: int, offset: int, check: bytes, records: list,
                 generation: int) -> None:
        self.dev, self.ino, self.offset, self.check = dev, ino, offset, check
        self.records, self.generation = records, generation


#: the Bots whose parsed ledger is kept (the most recently read ones); another Bot's is
#: parsed again when it is read next
MAX_CACHED = 4
_CACHE: dict[str, _Cached] = {}
_SUMMARIES: dict[tuple, dict] = {}
_LOCK = threading.Lock()
_generation = 0


def _parse_lines(text: str) -> list[dict]:
    """The readable records of whole lines *text* (module docstring). The lines are
    parsed as one JSON array when they all parse (the decoder then keeps one copy of each
    key for every record: a year of records takes about a quarter less memory), else one
    by one, skipping those that do not."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    try:
        rows = json.loads("[" + ",".join(lines) + "]")
    except ValueError:
        rows = []
        for line in lines:
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    return [row for row in rows if isinstance(row, dict) and row.get("v") == VERSION
            and row.get("kind") in KINDS]


def _digest(fh, offset: int) -> bytes:
    """A digest of the first and the last ``_TAIL_CHECK`` bytes before *offset*: what
    tells a file that only grew from one rewritten (truncated, replaced, edited)."""
    fh.seek(0)
    head = fh.read(min(offset, _TAIL_CHECK))
    start = max(0, offset - _TAIL_CHECK)
    fh.seek(start)
    tail = fh.read(offset - start)
    return hashlib.blake2b(head + b"\0" + tail, digest_size=16).digest()


def _records(bot_id: str) -> tuple[list[dict], int]:
    """(every readable record, the cache generation they are of). Never raises."""
    global _generation
    path = ledger_path(bot_id)
    key = str(path)
    with _LOCK:
        try:
            with open(path, "rb") as fh:
                st = os.fstat(fh.fileno())
                cached = _CACHE.get(key)
                if (cached is not None and (cached.dev, cached.ino) == (st.st_dev, st.st_ino)
                        and st.st_size >= cached.offset and _digest(fh, cached.offset) == cached.check):
                    if st.st_size == cached.offset:
                        _CACHE[key] = _CACHE.pop(key)       # most recently read
                        return cached.records, cached.generation
                    fh.seek(cached.offset)
                    data = fh.read(st.st_size - cached.offset)
                    base, records = cached.offset, list(cached.records)
                else:
                    fh.seek(0)
                    data = fh.read(st.st_size)
                    base, records = 0, []
                end = data.rfind(b"\n") + 1      # whole lines only: a torn last line waits
                if end == 0 and base and cached is not None:
                    return cached.records, cached.generation
                if end:
                    records.extend(_parse_lines(data[:end].decode("utf-8", errors="replace")))
                offset = base + end
                _generation += 1
                entry = _Cached(st.st_dev, st.st_ino, offset, _digest(fh, offset), records, _generation)
                _CACHE.pop(key, None)
                _CACHE[key] = entry             # the newest last: the oldest goes first
                while len(_CACHE) > MAX_CACHED:
                    gone = next(iter(_CACHE))
                    del _CACHE[gone]
                    for old in [k for k in _SUMMARIES if k[0] == gone]:
                        del _SUMMARIES[old]
                for old in [k for k in _SUMMARIES if k[0] == key]:
                    del _SUMMARIES[old]
                return entry.records, entry.generation
        except (OSError, ValueError):
            _CACHE.pop(key, None)
            return [], -1


def read_ledger(bot_id: str, *, kinds: Optional[tuple[str, ...]] = None) -> list[dict]:
    """Every readable record, oldest first; *kinds* keeps only those. A new list each
    call; its records are shared (module docstring). Never raises."""
    records, _gen = _records(bot_id)
    if kinds is None:
        return list(records)
    return [r for r in records if r["kind"] in kinds]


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
    if records is None:
        return snapshot(bot_id, since)[1]
    return _summary(records, since)


def _copy(summary_: dict) -> dict:
    """A cached summary's own lists and mappings, copied (the records in them, and each
    series point, stay shared: they are never changed)."""
    out = dict(summary_)
    for key in ("last_wakes", "open_items", "open_escalations"):
        out[key] = list(summary_[key])
    out["measures"] = {k: list(v) for k, v in summary_["measures"].items()}
    for key in ("last_measures", "cursors", "told"):
        out[key] = dict(summary_[key])
    if summary_["last_digest"] is not None:
        out["last_digest"] = dict(summary_["last_digest"])
    return out


def _summary(records: list[dict], since: Optional[str]) -> dict:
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


def snapshot(bot_id: str, since: Optional[str] = None) -> tuple[list[dict], dict]:
    """``(read_ledger(bot_id), summary(bot_id, since=since))`` of one and the same read of
    the file (a wake's pre-check reads both): from the cache when the file did not change."""
    records, generation = _records(bot_id)
    key = (str(ledger_path(bot_id)), generation, since)
    with _LOCK:
        hit = _SUMMARIES.get(key) if generation >= 0 else None
    if hit is None:
        hit = _summary(records, since)
        if generation >= 0:
            with _LOCK:
                _SUMMARIES[key] = hit
    return list(records), _copy(hit)


def summary_for(bot_id: str) -> dict:
    """``summary`` with the streak counted from the person's last resume."""
    from core.bots.store import resumed_at
    return summary(bot_id, since=resumed_at(bot_id))
