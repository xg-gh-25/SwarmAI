"""Open loops: what the person promised, and what they wait for (design §8.2 C, B3c).

Every Bot can keep open loops; the Inbox feeds them (``core.inbox.open_loops``). Two
kinds, both kept in the Bot's ledger as ``open`` / ``close`` records (``core.bots.ledger``)
with a ``loop`` field, written only by the executor:

- ``promised`` — something the person promised someone in a thread ("I'll send the deck
  by Friday"): what, to whom, due if they said when. The tool-less reader
  (``reader.read_own_messages``) extracts it from the person's own messages. It closes
  when a later message of theirs in the same thread reads as done (the reader names its
  id), or when they close it on the Bot page.
- ``waiting`` — a thread where the person's own message is the last one and it asked
  something (the reader's ``ask_kind`` question, review or decision): "waiting for
  <counterpart>". It closes when the counterpart writes in that thread (anyone other than
  the person, when no counterpart is known), or on the Bot page.

**Thread activity reaches a Bot in memory only.** The Inbox never stores the person's
own messages, so its ingest hands each pull's activity to ``note_activity``: the
person's own messages with their text (for the reader), the others' messages without it
(only who wrote, where, when). The entries wait in one bounded in-process queue
(``QUEUE_LIMIT``, oldest dropped) until each Bot on that input processed them; the Bot
marks a thread's entries done right after it wrote that thread's loops, so a wake that
failed part-way retries only the threads it did not finish. Nothing here is written to
disk; a restart loses what no wake had read yet, as for any message the Inbox does not
store. The text never reaches the ledger, Knowledge or CDF: the ledger keeps the reader's
short ``what``. When the queue is full, someone else's entries go first (a warning is
logged). A thread the reader keeps failing on is tried ``READ_ATTEMPTS`` times, then
dropped with a note in the wake's record; the wake itself goes on (a side feature never
stops a Bot or reaches Needs You).

**Reminders** (``reminders_due``): a loop whose due date is today or earlier, or a
``waiting`` loop the person has waited on for more than ``WAIT_WORKING_S`` (two working
days: Monday to Friday time, in local time, the zone the Bot timers use), gets at most one
reminder a day: one ``notify_self`` for all the loops due in the wake, each loop a line of
the wake's one message to the person (``executor.send_wake_message``, ``core.bots.dm``:
fields and a link only) and, for each ``waiting`` loop, a follow-up draft through the
input adapter's ``draft_reply`` (the person sends it), made after that message. Each is
decided by the policy (``policy.decide``); a ``remind`` ledger record per attempt, written
after the message (``executor.settle_reminders``), says what was done: ``notify_self`` is
done only when the message was delivered with the loop's line in it, else "not done" and
why. An action that is done, held or refused is settled for the day; one that failed (an
error, "not done") is tried again at the next wake, at most ``REMIND_ATTEMPTS`` attempts a day.

**Tracked items** (open items research asked to keep track of, ``track_item``) whose due
date is today or earlier get the same once-a-day reminder (``notify_self`` only); they
never start research on their own.

**For the Inbox Bot's SOP and digest**: ``open_loops(bot_id, now=None)`` returns
``{"promised": [...], "waiting": [...]}``, oldest first, each row
``{item, loop, thread, input, to, to_name, what, due, since, title}`` and, when *now* is
given, ``age_days`` (calendar days since it opened), ``waited_working_days`` (working days
waited, one decimal) and ``reminder_due`` (whether a reminder is due now). Research sees
the same loops among the Bot's open items (``What the Bot keeps track of now``); it cannot
close one (``close_item`` refuses a loop).

The thread id and handle an input gives: ``ThreadActivity.thread`` is the input's own
thread id (Inbox: ``core.inbox.open_loops.thread_id``) and ``ref`` its handle for the
adapter (Inbox: ``{source_id, thread_key, thread_ref}``); a follow-up draft calls
``adapter.draft_reply`` with a ``BotThread`` of that id, ref and the counterpart.

Public: ``LOOP_KINDS``, ``ASKING``, ``ThreadActivity``, ``note_activity``, ``pending``,
``relevant``, ``mark_done``, ``read_failed``, ``clear``, ``working_seconds``, ``loop_items``,
``failed_result``, ``changed``, ``done_today``, ``reminder_actions``, ``reminders_due``, ``open_loops``,
``normalize_items``,
``loop_thread``, ``QUEUE_LIMIT``, ``READ_ATTEMPTS``, ``REMIND_ATTEMPTS``, ``WAIT_WORKING_S``.
"""
from __future__ import annotations

import itertools
import logging
import threading
from collections import deque
from dataclasses import dataclass, field, replace
from datetime import datetime, time, timedelta, timezone
from typing import Iterable, Optional

from core.bots.inputs import BotThread, Participant

logger = logging.getLogger(__name__)

PROMISED = "promised"
WAITING = "waiting"
LOOP_KINDS = (PROMISED, WAITING)
#: the reader's ask_kind values that make the person wait for an answer
ASKING = frozenset({"question", "review", "decision"})
QUEUE_LIMIT = 1000
TEXT_CHARS = 3000
#: reader attempts on one queued own message before it is dropped (the wake goes on)
READ_ATTEMPTS = 3
#: reminder attempts of one loop on one day whose actions failed (an error, "not done")
REMIND_ATTEMPTS = 3
WAIT_WORKING_S = 2 * 24 * 3600
_MAX_DAYS = 400     # working_seconds walks day by day; older than this is simply "long"


@dataclass(frozen=True)
class ThreadActivity:
    """One message an input saw in a thread. ``own``: the person wrote it; only then is
    ``text`` set (held in memory for the reader, never written)."""
    input: str
    thread: str
    message_id: str
    author_id: str
    at: datetime
    own: bool
    text: str = ""
    title: str = ""
    author_name: str = ""
    counterpart: Optional[Participant] = None
    ref: dict = field(default_factory=dict)
    #: whether the thread reaches outside the organisation / is public; None: the input
    #: does not know, and a decision treats it as external
    external: Optional[bool] = None
    public: Optional[bool] = None


_lock = threading.Lock()
_seq = itertools.count(1)
_queue: deque = deque()               # (seq, ThreadActivity)
_done: dict[str, set[int]] = {}       # bot id -> seqs it processed
_attempts: dict[tuple[str, int], int] = {}   # (bot id, seq) -> failed reader attempts


def note_activity(activities: Iterable[ThreadActivity]) -> int:
    """Queue an input's thread activity for the Bots on it (module docstring). Returns
    how many entries were queued. Never raises; cheap (memory only)."""
    n = 0
    with _lock:
        for a in activities:
            text = a.text[:TEXT_CHARS] if a.own else ""
            if text != a.text:
                a = replace(a, text=text)
            if a.at.tzinfo is None:     # a source that gave a naive time: it is UTC
                a = replace(a, at=a.at.replace(tzinfo=timezone.utc))
            _queue.append((next(_seq), a))
            n += 1
        dropped = _trim()
        live = {s for s, _ in _queue}
        for seqs in _done.values():
            seqs.intersection_update(live)
        for key in [k for k in _attempts if k[1] not in live]:
            del _attempts[key]
    if dropped:
        logger.warning("bots: open-loop queue full: %d entr(ies) dropped (%d of the person's own)",
                       dropped[0], dropped[1])
    return n


def _trim() -> Optional[tuple[int, int]]:
    """Keep the queue at ``QUEUE_LIMIT``: someone else's entries go first, oldest first;
    the person's own (the ones a commitment comes from) only when nothing else is left.
    (dropped, of them the person's own), or None. Call under the lock."""
    over = len(_queue) - QUEUE_LIMIT
    if over <= 0:
        return None
    others = [e for e in _queue if not e[1].own][:over]
    gone = {s for s, _a in others}
    own_gone = 0
    if len(gone) < over:
        for s, a in _queue:
            if len(gone) >= over:
                break
            if s not in gone:
                gone.add(s)
                own_gone += 1
    kept = [e for e in _queue if e[0] not in gone]
    _queue.clear()
    _queue.extend(kept)
    return len(gone), own_gone


def pending(bot_id: str, inputs: Iterable[str]) -> list[tuple[int, ThreadActivity]]:
    """The queued activity of *inputs* the Bot has not processed, oldest first."""
    kinds = set(inputs)
    with _lock:
        done = _done.get(bot_id, set())
        return [(s, a) for s, a in _queue if a.input in kinds and s not in done]


def relevant(entries: list[tuple[int, ThreadActivity]], open_items: Iterable[dict]
             ) -> tuple[list[tuple[int, ThreadActivity]], list[int]]:
    """(the entries a wake has to read, the seqs it can mark done unread): the person's
    own messages, and someone else's only in a thread with an open ``waiting`` loop or
    with one of the person's own messages among the entries (it may answer it)."""
    waiting = {(i.get("input"), i.get("thread")) for i in loop_items(open_items)
               if i.get("loop") == WAITING}
    waiting |= {(a.input, a.thread) for _s, a in entries if a.own}
    keep, skip = [], []
    for seq, a in entries:
        (keep if a.own or (a.input, a.thread) in waiting else skip).append((seq, a))
    return keep, [s for s, _a in skip]


def mark_done(bot_id: str, seqs: Iterable[int]) -> None:
    seqs = list(seqs)
    with _lock:
        _done.setdefault(bot_id, set()).update(seqs)
        for s in seqs:
            _attempts.pop((bot_id, s), None)


def read_failed(bot_id: str, seqs: Iterable[int]) -> bool:
    """The reader failed on these entries once more; True when that was the last of
    ``READ_ATTEMPTS`` and they are now marked done (dropped)."""
    seqs = list(seqs)
    with _lock:
        n = 0
        for s in seqs:
            _attempts[(bot_id, s)] = n = max(n, _attempts.get((bot_id, s), 0) + 1)
        if n < READ_ATTEMPTS:
            return False
        _done.setdefault(bot_id, set()).update(seqs)
        for s in seqs:
            _attempts.pop((bot_id, s), None)
        return True


def clear() -> None:
    """Forget every queued entry (tests; a removed input)."""
    with _lock:
        _queue.clear()
        _done.clear()
        _attempts.clear()


# ── time ─────────────────────────────────────────────────────────────────────

def working_seconds(start: datetime, end: datetime) -> float:
    """Seconds between *start* and *end* that fall on Monday to Friday, in *end*'s time
    zone (the local one)."""
    if end <= start:
        return 0.0
    if (end - start).days > _MAX_DAYS:
        return float(_MAX_DAYS * 24 * 3600)
    tz = end.tzinfo
    cur = start.astimezone(tz) if tz is not None else start
    total = 0.0
    while cur < end:
        midnight = datetime.combine(cur.date() + timedelta(days=1), time(0), tzinfo=cur.tzinfo)
        seg_end = min(end, midnight)
        if cur.weekday() < 5:
            total += (seg_end - cur).total_seconds()
        cur = seg_end
    return total


def _parse(value: object) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


# ── reading the ledger ───────────────────────────────────────────────────────

def loop_items(open_items: Iterable[dict]) -> list[dict]:
    """The open items that are loops, each with its thread id as its input names threads
    now (``normalize_items``)."""
    return [i for i in normalize_items(open_items) if i.get("loop") in LOOP_KINDS]


def normalize_items(open_items: Iterable[dict]) -> list[dict]:
    """*open_items* with each loop's ``thread`` as its input names that thread now: an
    input adapter whose thread ids changed answers the current one from the loop's own
    handle (an optional ``loop_thread_id(loop)``; the Inbox's: loops recorded before its
    ids were the Inbox input's own). Another item, or an input without it, is as it was.
    A loop that changes is a copy; the records themselves are never changed."""
    from core.bots.inputs import adapter_for
    out = []
    for item in open_items:
        if item.get("loop") in LOOP_KINDS:
            fn = getattr(adapter_for(str(item.get("input") or "")), "loop_thread_id", None)
            if callable(fn):
                try:
                    tid = fn(item)
                except Exception:  # noqa: BLE001 — the loop keeps the id it was recorded with
                    logger.warning("bots: a loop's thread id could not be read again", exc_info=True)
                    tid = None
                if tid and tid != item.get("thread"):
                    item = {**item, "thread": tid}
        out.append(item)
    return out


def _tracked_due(open_items: Iterable[dict], today: str) -> list[dict]:
    """The tracked items (open items that are not loops) whose due date is today or
    earlier."""
    return [i for i in open_items if not i.get("loop") and isinstance(i.get("item"), str)
            and isinstance(i.get("due"), str) and i["due"] and i["due"] <= today]


def failed_result(result: object) -> bool:
    """Whether an allowed action's result line says it did not happen."""
    text = str(result or "")
    return text.startswith("error:") or text.startswith("not done")


def changed(rows: Iterable[dict]) -> list[dict]:
    """The loop rows of a wake that changed something: a loop opened or closed, a thread
    given up on (``dropped``: the person should see it), or a reminder with an action that
    settled (``failed_result`` is not)."""
    out = []
    for r in rows:
        if r.get("change") in ("opened", "closed", "dropped") or (r.get("change") == "reminded" and any(
                isinstance(a, dict) and not (a.get("verdict") == "allow" and failed_result(a.get("result")))
                for a in r.get("actions") or ())):
            out.append(r)
    return out


def done_today(records: Iterable[dict], day: str) -> dict[str, set[str]]:
    """{loop item: the reminder actions settled on *day*}: done, or decided by the policy
    as held or refused; an allowed action that failed is not settled."""
    out: dict[str, set[str]] = {}
    for r in records:
        if r.get("kind") != "remind" or r.get("day") != day:
            continue
        settled = out.setdefault(str(r.get("item")), set())
        for a in r.get("actions") or ():
            if isinstance(a, dict) and not (a.get("verdict") == "allow" and failed_result(a.get("result"))):
                settled.add(str(a.get("action")))
    return out


def _attempts_on(records: Iterable[dict], day: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in records:
        if r.get("kind") == "remind" and r.get("day") == day:
            out[str(r.get("item"))] = out.get(str(r.get("item")), 0) + 1
    return out


def reminder_actions(loop: dict) -> tuple[str, ...]:
    """A waiting loop's reminder also prepares a follow-up; a promise's, or a tracked
    item's, only tells the person."""
    return ("notify_self", "draft_reply") if loop.get("loop") == WAITING else ("notify_self",)


def _why_due(loop: dict, now: datetime) -> str:
    today = now.date().isoformat()
    due = loop.get("due") or ""
    if due and due <= today:
        return "due"
    since = _parse(loop.get("since"))
    if loop.get("loop") == WAITING and since is not None and \
            working_seconds(since, now) > WAIT_WORKING_S:
        return "waiting"
    return ""


def reminders_due(records: list[dict], open_items: Iterable[dict], now: datetime) -> list[dict]:
    """The open loops that get a reminder now: due, or waited on too long, and their
    reminder of today (local) not over: an action of it not settled yet and fewer than
    ``REMIND_ATTEMPTS`` attempts today; and the tracked items that are due, the same way
    (one reminder a day: a due item never starts research on every wake). Each is the open
    record with ``why`` (due / waiting) and ``settled``, the actions already settled today
    (not done again). Blocking (a scan of the records): a wake runs it on the bots pool."""
    day = now.date().isoformat()
    settled, attempts = done_today(records, day), _attempts_on(records, day)
    items = list(open_items)
    out = []
    for loop in [*loop_items(items), *_tracked_due(items, day)]:
        item = str(loop.get("item"))
        why = _why_due(loop, now)
        if not why or attempts.get(item, 0) >= REMIND_ATTEMPTS:
            continue
        done = settled.get(item, set())
        if all(a in done for a in reminder_actions(loop)):
            continue
        out.append({**loop, "why": why, "settled": sorted(done)})
    return out


_ROW_KEYS = ("item", "loop", "thread", "input", "to", "to_name", "what", "due", "since", "title")


def open_loops(bot_id: str, now: Optional[datetime] = None, *,
               records: Optional[list[dict]] = None) -> dict:
    """The Bot's open loops for its SOP, digest and page (module docstring). Blocking (a
    ledger read)."""
    from core.bots import ledger
    records = ledger.read_ledger(bot_id) if records is None else records
    summary = ledger.summary(bot_id, records)
    due_now = {str(r.get("item")) for r in reminders_due(records, summary["open_items"], now)} \
        if now is not None else set()
    out: dict[str, list[dict]] = {PROMISED: [], WAITING: []}
    for loop in sorted(loop_items(summary["open_items"]), key=lambda r: str(r.get("since") or "")):
        row = {k: loop.get(k) if loop.get(k) is not None else "" for k in _ROW_KEYS}
        if now is not None:
            since = _parse(loop.get("since"))
            row["age_days"] = (now.date() - since.astimezone(now.tzinfo).date()).days \
                if since is not None else None
            row["waited_working_days"] = round(working_seconds(since, now) / 86400, 1) \
                if since is not None and loop.get("loop") == WAITING else None
            row["reminder_due"] = str(loop.get("item")) in due_now
        out[loop["loop"]].append(row)
    return out


def loop_thread(loop: dict) -> BotThread:
    """The thread a loop is about, as the input adapter receives it (for a follow-up
    draft): its id, input, title, handle, and the person and counterpart."""
    people = [Participant(id=str(loop.get("owner") or ""), is_owner=True)] if loop.get("owner") else []
    if loop.get("to"):
        # an input that does not know (None) counts as external
        people.append(Participant(id=str(loop["to"]), name=str(loop.get("to_name") or ""),
                                  external=loop.get("external") is not False))
    return BotThread(id=str(loop.get("thread") or ""), input=str(loop.get("input") or ""),
                     title=str(loop.get("title") or ""), participants=tuple(people),
                     public=bool(loop.get("public")), ref=dict(loop.get("ref") or {}))


