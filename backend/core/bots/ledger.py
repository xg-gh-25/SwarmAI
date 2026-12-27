"""A Bot's ledger: what it is working on and what each wake did (design §1, §3).

One JSONL file per Bot, ``<app data>/state/pipeline_agent_audit/bots/<id>/ledger.jsonl``
(inside the audit write gate's directory, ``core.bots.store``). The executor is its only
writer (``append_record``, called from ``core.bots.executor`` alone); everything else —
the runner's pre-check, the Bots page, Needs You — reads it through ``read_ledger`` and
``summary``. Lines are appended whole; a line that is torn, not JSON, not an object or
of another version is skipped by the reader, never fatal.

Every record: ``{"v": 1, "at": ISO time, "bot": id, "kind": ...}`` and, by kind:

- ``started`` — written by a wake that got past the status check before any of its work:
  ``wake`` (id), ``trigger``. A ``started`` with no ``wake`` record of the same id after
  it is a wake killed in the middle (the backend stopped): ``summary``'s ``interrupted``,
  which the runtime wakes again at the next start (``{"kind": "resume"}``,
  core/bots/triggers). It is neither a failure nor a success;
- ``wake`` — one per wake that got past the status check, when it ends:
  ``wake`` (id), ``trigger`` ``{kind: input|timer|manual|resume|loops, value}``,
  ``outcome`` ``quiet`` | ``done`` | ``failed``, ``reason`` (why it failed, or what was
  new), ``threads`` ``[{thread, input, external}]``, ``facts`` ``{thread: facts}``,
  ``context`` — what the research step's context held, every unit of it:
  ``units`` ``[{brain, unit, path, line, visibility, group}]`` (the Brain units the
  executor recalled), ``personal`` ``[{kind, ref, thread}]`` (the personal facts it put
  in), ``cognition`` ``[{brain, query_sha, units}]`` (each recall call), ``reads``
  ``[{tool, path}]`` (each file the session read), ``sessions`` (the research session
  ids), ``actions`` ``[{action, thread, verdict, reason, result}]``, ``measures``
  ``{measure: number | null}``, ``cursors`` ``{input: cursor}`` (kept from a wake that did
  not fail, or that failed only on ``input_errors`` or ``blocked``), ``dm`` — the wake's one message to the person
  (``executor.send_wake_message``): ``{built, delivered, why, result, threads, told,
  digest, reminders?, report_week?, report_snapshot?}`` with ``told`` ``{thread: facts sha}``
  (each thread it told, and the facts it told it with), ``digest`` ``{kind: morning |
  update, day, threads}`` or null, ``reminders`` the open loops whose reminder line it held
  in full (their ``remind`` records follow its outcome), and, when it carried the week's
  report whole, the week and the table it carried (``report.history``),
  ``input_errors`` ``{input: error type}`` (an input whose ``pending`` failed: the wake is
  ``failed``, and only the inputs it read have a cursor in it, which is kept),
  ``blocked`` (why the model could not be reached, ``core.bots.model_gate``: the wake is
  ``failed`` but says nothing about the Bot, so the failure streak and the week's report
  skip it; its work waits),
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
- ``escalation`` ``{escalation, asks, summary, thread, proposal, text_sha?}`` (``asks``: the
  escalation kind, ``actions.ESCALATIONS``; an older ledger's SOP proposal says
  ``policy-change-request``; ``text_sha``: the proposed SOP text's sha256, on an SOP
  proposal recorded since escalations are keyed on what they are about) /
  ``escalation_closed`` ``{escalation, why}`` — something only the person can decide.
  ``escalation_subject`` says what one is about: the same subject is one ask, whatever
  its id (an older ledger's id hashed the model's wording too). Two kinds an older version
  recorded are never open, since nothing can act on them any more (``_open_escalations``):
  a reply-class proposal (an escalation with ``auto_class``) and a Bot policy change (a
  ``policy-change-request`` with no ``proposal``: the Bot policy it asked to change is gone);
- ``review`` — one revision of one change a review Bot took up (core/bots/review):
  ``{thread, key, revision, stage}`` with ``stage`` ``drafted`` (the refs of the drafts just
  written, before anything else), ``publishing`` (an older version's, written right before
  its one publish attempt) and ``done`` (``outcome`` ``done`` | ``failed``, ``reason``, ``refs``, ``view``,
  ``findings``, ``for_you``, ``published``, ``publish``, ``actions``, ``files`` (name and
  sha256 of each file fetched, never its text), ``context``, ``source``, ``change``,
  ``url``, ``status``, ``pending_at``, ``first_seen``, ``drafted_at``, the source's
  ``title``, ``author``, ``created_at``, ``packages`` and ``thread_ref``, and the review's
  ``what``, ``decisions``, ``direction``, ``summary`` and ``comments``, which the Bots
  page's table reads, ``core.bots.review_table``); the change's cursor
  is the last revision with a ``done`` one (``review.cursor``);
- ``review_choice`` ``{item, key, choice, by, todo}`` — what the person chose on a review
  Bot's Work page about one comment or one item kept for them (``item``, the id the table
  gives it, ``core.bots.review_table``; ``key`` its change): ``no_follow`` (a blocking
  comment merged without the fix is not followed up), ``todo`` (followed up in a ToDo,
  ``todo`` its id), ``ignore`` or ``sent`` (a kept item ignored, or taken to the change by
  the person); ``by`` ``person``. The newest choice of an item is the one that holds;
- an older version's ``class_change`` records and ``auto_send`` action rows (its
  automatic replies) stay as they are: read as history, never written now.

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
``MAX_CACHED`` most recently read Bots are kept.

**What the cache keeps of an old wake.** A wake older than the newest ``LAST_WAKES`` (the
page shows those whole) is kept without the fields no reader of an old wake reads
(``OLD_WAKE_DROPPED``: its research context, where research ran, measure notes, loops,
Brains, notes, facts) and without the cursors a later wake supersedes (the summary
keeps the newest cursor of each input); its short repeated strings and its trigger are
kept once. Every record
after the oldest of the newest ``LAST_WAKES`` wakes, and every record that is not a wake,
is kept whole. A busy Bot's year (``scripts/bench_bot_ledger.py``) then takes well under
half the memory, at the same read speed; ``tests/test_bots_l_ledger.py`` holds every
reader (summary, weekly report, loops, the Host's reminders, waiting proposals) to
the same answers from the cache as from the whole file. A new reader of an old wake's
field drops it from ``OLD_WAKE_DROPPED`` first.

Public: ``VERSION``, ``ledger_path``, ``append_record``, ``read_ledger``, ``summary``,
``snapshot``, ``derived``, ``summary_for``, ``killed_in_a_row``, ``FAILURE_STREAK``,
``KILLED_REASON``,
``OLD_WAKE_DROPPED``.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

VERSION = 1
KINDS = ("wake", "open", "close", "remind", "escalation", "escalation_closed", "class_change",
         "review", "follow", "started", "review_choice")
#: wakes failed in a row that make a Needs You BLOCKING item and the failure the Bot's
#: status names (core.bots.runner)
FAILURE_STREAK = 3
#: the reason an earlier build recorded for a wake the backend's stop cancelled: such a wake
#: was killed, not failed (``summary``'s streak skips it)
KILLED_REASON = "the wake was cancelled before it ended"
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
    __slots__ = ("dev", "ino", "offset", "check", "records", "generation", "slim_upto")

    def __init__(self, dev: int, ino: int, offset: int, check: bytes, records: list,
                 generation: int, slim_upto: int = 0) -> None:
        self.dev, self.ino, self.offset, self.check = dev, ino, offset, check
        self.records, self.generation = records, generation
        #: the records before this index are kept slim (``_slim_old``)
        self.slim_upto = slim_upto


#: the fields of a wake no reader of an old wake reads: the cache drops them from a wake
#: older than the newest ``LAST_WAKES`` (module docstring)
OLD_WAKE_DROPPED = frozenset({"context", "research_at", "measure_notes", "loops", "brains", "notes",
                              "facts"})
#: values many records repeat ("quiet", "local", "inbox", "nothing new"): kept once
_SHARED_KEYS = ("bot", "kind", "outcome", "ran_at", "reason")
_SHARED_MAX = 64


def _shared(value: Any) -> Any:
    return sys.intern(value) if isinstance(value, str) and len(value) <= _SHARED_MAX else value


#: one copy of each trigger mapping old wakes carry ({"kind": "input", "value": "inbox"}):
#: records are never changed, so equal ones can be the same object
_TRIGGERS: dict[tuple, dict] = {}


def _trigger(value: dict) -> dict:
    try:
        key = tuple(sorted(value.items()))
        hash(key)
    except TypeError:
        return value
    if len(_TRIGGERS) > 256 and key not in _TRIGGERS:
        return {k: _shared(v) for k, v in value.items()}
    return _TRIGGERS.setdefault(key, {k: _shared(v) for k, v in value.items()})


def _keeps_cursors(record: dict) -> bool:
    """Whether the summary takes this wake's cursors (``_summary``)."""
    return (record.get("outcome") != "failed" or bool(record.get("input_errors") or record.get("blocked"))) \
        and isinstance(record.get("cursors"), dict)


def _slim(record: dict, cursors_covered: bool = False) -> dict:
    """An old wake as the cache keeps it (module docstring): a new dict, never a change of
    *record* (a reader may hold it). *cursors_covered*: a later wake the summary takes the
    cursors of has every input this one has a cursor for, so its own are never read."""
    out = {k: _shared(v) if k in _SHARED_KEYS else v
           for k, v in record.items() if k not in OLD_WAKE_DROPPED}
    trigger = record.get("trigger")
    if isinstance(trigger, dict):
        out["trigger"] = _trigger(trigger)
    if cursors_covered:
        out.pop("cursors", None)
    return out


def _slim_old(records: list, slim_upto: int) -> int:
    """Slim, in *records*, every wake from *slim_upto* up to the oldest of the newest
    ``LAST_WAKES`` wakes; returns the index the records are slim up to now. A slimmed
    wake also loses the cursors a later wake supersedes (the summary keeps only the newest
    cursor of each input)."""
    seen, whole_from = 0, len(records)
    for i in range(len(records) - 1, slim_upto - 1, -1):
        if records[i]["kind"] == "wake":
            seen += 1
            if seen == LAST_WAKES:
                whole_from = i
                break
    else:
        return slim_upto        # fewer than LAST_WAKES wakes since: nothing more to slim
    # the inputs whose cursor a wake from whole_from on gives: older ones are superseded
    covered: set = set()
    for r in records[whole_from:]:
        if r["kind"] == "wake" and _keeps_cursors(r):
            covered.update(r["cursors"])
    for i in range(whole_from - 1, slim_upto - 1, -1):
        r = records[i]
        if r["kind"] != "wake":
            continue
        mine = set(r["cursors"]) if _keeps_cursors(r) else set()
        records[i] = _slim(r, cursors_covered=mine <= covered)
        covered |= mine
    return whole_from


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
                    base, records, slim_upto = cached.offset, list(cached.records), cached.slim_upto
                else:
                    fh.seek(0)
                    data = fh.read(st.st_size)
                    base, records, slim_upto = 0, [], 0
                end = data.rfind(b"\n") + 1      # whole lines only: a torn last line waits
                if end == 0 and base and cached is not None:
                    return cached.records, cached.generation
                if end:
                    records.extend(_parse_lines(data[:end].decode("utf-8", errors="replace")))
                slim_upto = _slim_old(records, slim_upto)
                offset = base + end
                _generation += 1
                entry = _Cached(st.st_dev, st.st_ino, offset, _digest(fh, offset), records, _generation,
                                slim_upto)
                _CACHE.pop(key, None)
                _CACHE[key] = entry             # the newest last: the oldest goes first
                while len(_CACHE) > MAX_CACHED:
                    gone = next(iter(_CACHE))
                    del _CACHE[gone]
                    # its summaries go with its records; what ``derived`` computed stays
                    # while the file does not change (_STATES)
                    for old in [k for k in _SUMMARIES if k[0] == gone and not _is_derived(k)]:
                        del _SUMMARIES[old]
                for old in [k for k in _SUMMARIES if k[0] == key]:
                    del _SUMMARIES[old]
                _STATES.pop(key, None)
                _STATES[key] = (entry.dev, entry.ino, entry.offset, entry.check, entry.generation)
                while len(_STATES) > MAX_STATES:
                    gone = next(iter(_STATES))
                    del _STATES[gone]
                    for old in [k for k in _SUMMARIES if k[0] == gone]:
                        del _SUMMARIES[old]
                return entry.records, entry.generation
        except (OSError, ValueError):
            _CACHE.pop(key, None)
            _STATES.pop(key, None)
            return [], -1


#: the file state (device, inode, offset parsed up to, digest, generation) of each Bot's
#: ledger read lately, kept after its records left the cache: ``derived`` answers from it
#: while the file has not changed, without parsing it again
_STATES: dict[str, tuple] = {}
MAX_STATES = 256


def _is_derived(key: tuple) -> bool:
    return isinstance(key[2], tuple) and key[2][:1] == ("derived",)


def _unchanged(bot_id: str) -> Optional[int]:
    """The generation of the Bot's ledger when the file holds no whole line more than
    what was last parsed (``_STATES``), else None. Never raises."""
    path = ledger_path(bot_id)
    key = str(path)
    with _LOCK:
        state = _STATES.get(key)
        if state is None:
            return None
        dev, ino, offset, check, generation = state
        try:
            with open(path, "rb") as fh:
                st = os.fstat(fh.fileno())
                if (st.st_dev, st.st_ino) != (dev, ino) or st.st_size < offset \
                        or _digest(fh, offset) != check:
                    return None
                if st.st_size > offset:
                    fh.seek(offset)
                    if b"\n" in fh.read(st.st_size - offset):
                        return None     # it grew by a whole line: parse it
                return generation
        except OSError:
            return None


def read_ledger(bot_id: str, *, kinds: Optional[tuple[str, ...]] = None) -> list[dict]:
    """Every readable record, oldest first; *kinds* keeps only those. A new list each
    call; its records are shared, and a wake older than the newest ``LAST_WAKES`` is
    kept without ``OLD_WAKE_DROPPED`` (module docstring). Never raises."""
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


def escalation_subject(record: dict) -> str:
    """What an escalation record is about, for "already asked" and for counting: an ask the
    person alone can decide about a thread is ``decide:<thread>``; an SOP proposal about a
    thread is ``sop:<thread>`` whatever its text (the model rewords it every wake: one thread,
    one proposal), one about no thread ``sop::<text sha>``; anything else (an ask about no
    thread, an older SOP proposal about no thread and without ``text_sha``) is its own id, so
    two different asks are never one. Pure."""
    asks = str(record.get("asks") or "")
    thread = record.get("thread")
    has_thread = isinstance(thread, str) and bool(thread)
    if asks == "only-person-can-decide" and has_thread:
        return f"decide:{thread}"
    if asks in ("sop-change-request", "policy-change-request"):
        if has_thread:
            return f"sop:{thread}"
        if record.get("text_sha"):
            return f"sop::{record['text_sha']}"
    return f"id:{record.get('escalation')}"


def one_per_subject(escalations: list[dict]) -> list[dict]:
    """*escalations* with one record per ``escalation_subject``, the newest (the last in
    ledger order), in the order of each subject's first record: what the Bot page lists, as
    the card counts. Pure."""
    newest: dict[str, dict] = {}
    for e in escalations:
        subject = escalation_subject(e)
        if subject in newest:
            del newest[subject]
        newest[subject] = e
    order = list(dict.fromkeys(escalation_subject(e) for e in escalations))
    return [newest[s] for s in order]


def _never_open(record: dict) -> bool:
    """An escalation an older version recorded that nothing can act on any more (module
    docstring): a reply-class proposal, or a Bot policy change (no SOP text to accept)."""
    return "auto_class" in record or (
        record.get("asks") == "policy-change-request" and not record.get("proposal"))


def _open_escalations(records: list[dict]) -> list[dict]:
    opened: dict[str, dict] = {}
    for r in records:
        if r["kind"] == "escalation" and isinstance(r.get("escalation"), str) \
                and not _never_open(r):
            opened[r["escalation"]] = r
        elif r["kind"] == "escalation_closed":
            opened.pop(str(r.get("escalation")), None)
    return list(opened.values())


def summary(bot_id: str, records: Optional[list[dict]] = None,
            since: Optional[str] = None) -> dict:
    """What the page, the pre-check and Needs You read: the last wakes (newest first),
    each measure's series, the failure streak (failed wakes in a row, counting only those
    after *since*: the person resuming the Bot starts it again; a wake killed by a stop, or
    one the model could not be reached for (``blocked``), is neither counted nor ends it), the wake a stop killed (``interrupted``: its ``started``
    record, or None), open items and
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


def _killed(record: dict) -> bool:
    """A wake record an earlier build wrote for a wake the backend's stop cancelled."""
    return record.get("outcome") == "failed" and record.get("reason") == KILLED_REASON


def _interrupted(records: list[dict]) -> Optional[dict]:
    """The newest ``started`` record when no ``wake`` record came after it and none has
    its id: a wake a stop killed (module docstring)."""
    started_at = wake_at = -1
    ended: set = set()
    for i, r in enumerate(records):
        if r["kind"] == "started":
            started_at = i
        elif r["kind"] == "wake":
            wake_at = i
            ended.add(r.get("wake"))
    if started_at < 0 or started_at < wake_at:
        return None
    started = records[started_at]
    return None if started.get("wake") in ended else started


def killed_in_a_row(records: list[dict]) -> int:
    """How many wakes in a row were killed: the ``started`` records after the last ``wake``
    record (one wake of a Bot runs at a time, so each one is a wake that never ended)."""
    count = 0
    for r in reversed(records):
        if r["kind"] == "wake":
            break
        if r["kind"] == "started":
            count += 1
    return count


def _summary(records: list[dict], since: Optional[str]) -> dict:
    wakes = [r for r in records if r["kind"] == "wake"]
    streak = 0
    for r in reversed(wakes):
        if _killed(r) or r.get("blocked"):
            continue        # killed, or the model out of reach: neither counted nor the streak's end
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
        # wake that failed only because an input or the model could not be reached: what it
        # did handle keeps its cursor (an input it left has none in the record)
        if _keeps_cursors(r):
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
        "interrupted": _interrupted(records),
    }


def _cached_value(path: str, generation: int, name: Any, make: Callable[[], Any]) -> Any:
    """*make()* once per file state of *path* (kept with the summaries, evicted with them)."""
    key = (path, generation, name)
    with _LOCK:
        hit = _SUMMARIES.get(key, _MISSING) if generation >= 0 else _MISSING
    if hit is _MISSING:
        hit = make()
        if generation >= 0:
            with _LOCK:
                _SUMMARIES[key] = hit
    return hit


_MISSING = object()


def snapshot(bot_id: str, since: Optional[str] = None) -> tuple[list[dict], dict]:
    """``(read_ledger(bot_id), summary(bot_id, since=since))`` of one and the same read of
    the file (a wake's pre-check reads both): from the cache when the file did not change."""
    records, generation = _records(bot_id)
    hit = _cached_value(str(ledger_path(bot_id)), generation, since, lambda: _summary(records, since))
    return list(records), _copy(hit)


def derived(bot_id: str, derive: dict[Any, Callable[[list[dict]], Any]]) -> dict:
    """``{name: fn(records)}`` of the Bot's ledger as it is now, each computed once per
    file state and kept while the file does not change, also after its records left the
    cache (``MAX_CACHED``): a read of many Bots (the Bots list) parses no ledger that did
    not change. The values are shared: read them, never change them. *name* must say
    everything its *fn* depends on besides the records. Never raises (a *fn* may)."""
    path = str(ledger_path(bot_id))
    generation = _unchanged(bot_id)
    if generation is not None:
        with _LOCK:
            hits = {name: _SUMMARIES.get((path, generation, ("derived", name)), _MISSING)
                    for name in derive}
        if all(v is not _MISSING for v in hits.values()):
            return hits
    records, generation = _records(bot_id)
    return {name: _cached_value(path, generation, ("derived", name), lambda fn=fn: fn(records))
            for name, fn in derive.items()}


def summary_for(bot_id: str) -> dict:
    """``summary`` with the streak counted from the person's last resume."""
    from core.bots.store import resumed_at
    return summary(bot_id, since=resumed_at(bot_id))
