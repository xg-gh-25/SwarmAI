"""What the review sites say of a review Bot's changes, kept fresh in the background (design
docs/design/2026-12-30-review-bot-page.md): the store the page answers from
(``bot_plugins.review.review_table.rows``), so opening the page never reads a review site.

**What is kept** (``<bots>/<id>/review_live.json``, in the Bot's protected store next to
its ledger; the product writes it only here, under one lock in the process, each write
whole; tests and the Feature Map seed write a made-up one directly): ``queues`` (``{source:
{"read_at", "error"}}``: when its review queue was last read, and what is wrong since, ``""``
when nothing is), and per change (its ledger ``key``):

- ``queued``: the change's row in the person's review queue (``{title, author, url, mark}``;
  ``mark``: its status, version, last update and approvals; ``read_mark``: the mark its own read
  was made at), None
  once the queue was read without it, absent while its source has no queue to read;
- ``state`` (``{status, approved, approved_by, revision, changed_at, updated_at, made_at}``;
  ``made_at``: when that revision was made, only its own read tells) with
  ``state_at``, from the queue or the change's own read, whichever is later (a queue that does
  not tell the version of an open change, GitHub's, says nothing of how fresh that is: a newer
  one may be out), and ``version_at``: the last of those that told its version (None: none
  did); ``facts`` (title,
  author, packages) and ``gates`` (``{met, checks, revision, at}``: the approval rules and the
  required checks of that revision; ``tells_checks``: whether the source tells them at all) from the change's own read; ``you``, the person's name there;
- ``details`` (``{ref: {fixed, content, location, replies}}``, the Bot's comments) with
  ``details_at`` and the ``refs`` asked, ``checks`` (``{ref: check}``,
  ``bot_plugins.review.review_after_merge``'s, written by ``put_checks``) and ``published`` (``{ref: bool}``:
  whether the source last said the comment is published or a draft still, for the page and
  the weekly report, ``core.bots.report``; also what a wake read, ``put_published``; a
  comment the source does not list or tell of has none, and one no longer asked about
  keeps its last);
- ``approvals`` (``{revision: names}``: who approved an older revision, read once each, the
  newest first, until one the person approved is found) and ``own`` (``{revision: {at,
  comments, read_at}}``: what the person wrote by hand on a revision, ``0`` where the source
  lists all of them together); ``failed`` (``{read: when}``: such a read that failed since it
  last went well, or did not end in time); ``own_unread``: whether a comment of theirs may
  stand that was not read (a revision of an open change without a read, or the current one's
  last read failed), so that nobody is told to approve over it.

A read that failed changes nothing it did not read: the old stays with its old time, and the
entry says what went wrong (``error``, ``""`` after a whole read) and when it was tried
(``tried_at``). An entry whose change was neither reviewed nor, in the queue, moved within the
widest window (``review_table.MAX_DAYS``) is dropped on each write. A ``changed_at`` is kept from
the first read of that status: the source's time may move later.

**Who reads the source** (``refresh``): the Bot runtime, from its loop
(``core.bots.triggers``: each review Bot at most once per the ``code_review`` input's check
interval, about a minute; ``due_bots``), the person opening the page or coming back to it when the
last read is older than ``LOOK_S`` (``look``), and their refresh button (``start``, ``POST
/api/bots/{id}/reviews/refresh``). A round reads each set-up source's queue once
(``queue``, ``review_table.DAYS`` back; the check of the same minute reads the same list,
``review_sources.pace``): the state of every change in it, reviewed or not. Then it
reads single changes, each only when its row changed since its own read or that is
``SINGLES_EVERY_S`` old (``_its_turn``; the person's refresh reads them all), at most
``MAX_PER_ROUND`` in ``SINGLES_EVERY_S`` whatever the number of rounds, ``AT_ONCE`` at a time, each waited for at
most ``READ_TIMEOUT_S``, only through each source's own allowed read calls (``_due``):

- the state and the Bot's comments of a reviewed change ``review_table.needs_live`` keeps
  fresh, and the state of an open one in the queue (of one merged without a review that the
  person approved, once: why the Bot did not read it needs its packages and its revision's
  time). Not of one with nothing open: merged with
  every comment fixed, or cancelled (one whose source has no queue is looked at once per
  ``review_table.GIVEN_UP_EVERY_S``, to see whether it was opened again);
- once each, at most ``MAX_ONCE`` per change and round, for a change that is open or moved
  within ``review_table.DAYS`` (``_once``): who approved an older revision, and the person's own
  comments of a revision. One that failed is asked for again after ``RETRY_S``, for good: it
  waits its turn and holds no other back. The current revision's are read again only when its status, its
  last update or its approvals changed, or the person asks for a refresh: a comment alone moves nothing
  a source tells, so one written later is seen then. A problem of theirs that still stands on an
  open change is looked at each time the change is read, as the Bot's are: it holds the advice back.

A source whose queue could not be read for an ended sign-in or a rate limit is not asked for
single changes in that round, and one that limits its reads during it no further. First the changes of the page's own window; among them the open ones, then the merged, then
the cancelled; then the never tried, then the ones tried longest ago. So the open changes of
the week stay fresh and the rest are read in turn. One round per Bot at a time: a refresh
asked for while one runs is that round (``start`` returns it), and the person's is made
right after it, as it reads more. A paused Bot is kept fresh
too: the reads are reads only, and what is reviewed is decided elsewhere. The runtime's loop
cancels the rounds when it stops (``cancel_all``: a merge already running on its thread
still writes its result whole). After a round, once per ``SINGLES_EVERY_S``, the problems merged
unfixed are looked at in the code as it is now, in a task of its own
(``bot_plugins.review.review_after_merge.start``).

**Fresh or stale** (``stale_after_s``): a state read longer ago than ``STALE_ROUNDS`` times
``SINGLES_EVERY_S``, or never read, is stale: the page says it could not be read. One read
longer ago than ``LATE_ROUNDS`` times it (``late_after_s``) says when it was.

Public: ``load``, ``queues``, ``every_since``, ``refresh``, ``start``, ``look``, ``refreshing``, ``cancel_all``, ``due_bots``, ``interval``,
``stale_after_s``, ``late_after_s``, ``put_checks``, ``put_published``, ``STORE_FILE``, ``MAX_PER_ROUND``,
``MAX_ONCE``, ``RETRY_S``, ``AT_ONCE``, ``READ_TIMEOUT_S``, ``SINGLES_EVERY_S``, ``LOOK_S``, ``STALE_ROUNDS``, ``LATE_ROUNDS``.
"""
from __future__ import annotations

import asyncio
import itertools
import json
import logging
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, NamedTuple, Optional

from bot_plugins.review import sources as review_inputs

logger = logging.getLogger(__name__)

STORE_FILE = "review_live.json"
VERSION = 1
MAX_PER_ROUND = 60
AT_ONCE = 6
READ_TIMEOUT_S = 30.0
#: how often a single change is read when its row did not change, and the span ``MAX_PER_ROUND``
#: bounds: the queue is read every round, the changes in turn
SINGLES_EVERY_S = 300.0
#: how old the last read may be when the person looks at the page (``look``)
LOOK_S = 60.0
#: in ``SINGLES_EVERY_S``: when a change's own read is too old to go by, and when that is said
STALE_ROUNDS = 3
LATE_ROUNDS = 2
#: reads made once per change and revision that one round makes of a change
MAX_ONCE = 4
#: how long one of them that failed waits for its next try
RETRY_S = 900.0
#: what is kept of a source's comment (``comment_details``)
_DETAIL_KEYS = ("fixed", "content", "location", "replies")

_lock = threading.Lock()
#: bot -> its refresh round now
_rounds: dict[str, asyncio.Task] = {}
#: bot -> the loop time its last background round started (``due_bots``)
_started: dict[str, float] = {}
#: bot -> (when, how many) single changes its rounds read of late (``_room_for``)
_singles: dict[str, list[tuple[datetime, int]]] = {}
#: bot -> the loop time a round last started the looks at merged code (``_round``)
_looks: dict[str, float] = {}
#: the bots whose person asked for a refresh while a round ran (``start``)
_asked: set[str] = set()


def _path(bot_id: str) -> Path:
    from core.bots.store import bot_store_dir
    return bot_store_dir(bot_id) / STORE_FILE


def _read(bot_id: str) -> dict:
    """The whole store; empty when none is kept or it is unreadable. Blocking."""
    from core.bots.store import _read_json
    data = _read_json(_path(bot_id))
    if not isinstance(data, dict) or data.get("v") != VERSION or not isinstance(data.get("changes"), dict):
        return {}
    return data


def load(bot_id: str) -> dict[str, dict]:
    """``{key: entry}`` (module docstring); ``{}`` when none is kept or it is unreadable
    (it is read again at the next round). Blocking."""
    return {str(k): v for k, v in _read(bot_id).get("changes", {}).items() if isinstance(v, dict)}


def queues(bot_id: str) -> dict[str, dict]:
    """``{source: {"read_at", "error"}}`` (module docstring). Blocking."""
    kept = _read(bot_id).get("queues")
    return {str(k): v for k, v in kept.items() if isinstance(v, dict)} if isinstance(kept, dict) else {}


def _save(bot_id: str, kept: dict[str, dict], read: Optional[dict[str, dict]] = None) -> None:
    """Write the store whole (under ``_lock``); *read*: the ``queues`` a round read, else as
    they were."""
    from core.bots.store import _write_json
    _write_json(_path(bot_id), {"v": VERSION, "queues": {**queues(bot_id), **(read or {})}, "changes": kept})


def every_since(bot_id: str) -> dict[str, str]:
    """The sources of which the Bot reviews every change, and since when
    (``method.every_change_since``). Blocking."""
    from config import get_swarmws
    from core.bots import store
    from core.bots.definition import load_bot
    from bot_plugins.review.method import every_change_since
    return every_change_since(store.get_accepted(bot_id), load_bot(Path(get_swarmws()), bot_id).review.every_change_from)


def interval() -> float:
    """Seconds between two polls of the review sources (the ``code_review`` input's check
    interval)."""
    from core.bots import inputs
    adapter = inputs.adapter_for(review_inputs.CODE_REVIEW)
    return inputs.check_every(adapter) if adapter is not None else float(inputs.CHECK_EVERY_S)


def _singles_every() -> float:
    return max(SINGLES_EVERY_S, interval())


def stale_after_s() -> float:
    """How old a stored state may be and still be fresh (module docstring)."""
    return STALE_ROUNDS * _singles_every()


def late_after_s() -> float:
    """How old a stored state may be before the page says when it was read."""
    return LATE_ROUNDS * _singles_every()


def _its_turn(entry: dict, now: datetime) -> bool:
    """The change is read by itself in this round (module docstring, Who reads the source): its
    row in the queue changed since it was, or that was ``SINGLES_EVERY_S`` ago; every round when
    they come no more often than that."""
    from bot_plugins.review import review_table
    if interval() >= SINGLES_EVERY_S or entry.get("tried_at") is None:
        return True
    queued = entry.get("queued") or {}
    if "mark" in queued and queued["mark"] != entry.get("read_mark"):
        return True
    at = review_table._when(entry["tried_at"])
    # half a round early: a read is stamped when its round ends
    return at is None or (now - at).total_seconds() >= SINGLES_EVERY_S - interval() / 2


def _room_for(bot_id: str, now: datetime) -> int:
    """How many single changes a round may read now: ``MAX_PER_ROUND`` in ``SINGLES_EVERY_S``."""
    if interval() >= SINGLES_EVERY_S:
        return MAX_PER_ROUND
    since = now - timedelta(seconds=SINGLES_EVERY_S - interval() / 2)
    _singles[bot_id] = [(at, n) for at, n in _singles.get(bot_id, []) if at > since]
    return max(0, MAX_PER_ROUND - sum(n for _at, n in _singles[bot_id]))


def _own_at(entry: dict) -> str:
    """What the person's comments of the current revision were last read at: with any of it
    moved they are read again."""
    state = entry.get("state") or {}
    return "|".join(str(x) for x in (state.get("status"), state.get("updated_at"), sorted(state.get("approved_by") or ())))


def _in_queue(entry: dict, now: datetime) -> bool:
    """The change is in the person's queue, and moved within the widest window: a source that
    is no longer read keeps none for ever."""
    from bot_plugins.review import review_table
    at = _moved(entry) or review_table._when(entry.get("state_at"))
    return entry.get("queued") is not None and at is not None and (now - at).total_seconds() <= review_table.MAX_DAYS * 86400


def _moved(entry: dict) -> Optional[datetime]:
    from bot_plugins.review import review_table
    state = entry.get("state") or {}
    return review_table._when(state.get("updated_at")) or review_table._when(state.get("changed_at"))


class _Read(NamedTuple):
    """One read of ``_once``: ``what`` (``own`` or ``approvals``) of ``revision`` (0: of all),
    stored as read at ``at``; ``name``: its key in the entry's ``failed``."""
    what: str
    revision: int
    at: str = ""

    @property
    def name(self) -> str:
        return f"{self.what}:{self.revision}"


def _tells_own(source: Any) -> bool:
    return callable(getattr(source, "own_comments", None))


def _own_revisions(entry: dict, source: Any) -> list[int]:
    """The revisions whose comments of the person are read one by one, the current one first
    (0: all of them together); empty when the source tells none or no revision is known."""
    from bot_plugins.review import review_table
    if not _tells_own(source):
        return []
    if not getattr(source, "COMMENTS_BY_REVISION", False):
        return [0]
    return list(range(review_table._pos((entry.get("state") or {}).get("revision")), 0, -1))


def _own_unread(entry: dict, source: Any) -> bool:
    """The entry's ``own_unread`` (module docstring)."""
    revisions, own = _own_revisions(entry, source), entry.get("own") or {}
    if (entry.get("state") or {}).get("status") != "open" or not _tells_own(source):
        return False
    return not revisions or any(str(n) not in own for n in revisions) \
        or _Read("own", revisions[0]).name in (entry.get("failed") or {})


def _once(entry: dict, source: Any, now: datetime, asked: bool) -> list[_Read]:
    """The reads of a change besides its state (module docstring), at most ``MAX_ONCE``: the
    person's comments of the current revision, then in turn those never read, their problems
    that stand (the one read longest ago first) and an older revision's approvals, so that
    none of them waits for ever for another. One that failed before goes last."""
    from bot_plugins.review import review_table
    state = entry.get("state") or {}
    moved, you, open_now = _moved(entry), entry.get("you") or "", state.get("status") == "open"
    if not open_now and (moved is None or (now - moved).total_seconds() > review_table.DAYS * 86400):
        return []
    failed, revision = entry.get("failed") or {}, review_table._pos(state.get("revision"))

    def rests(read: _Read) -> bool:
        at = review_table._when(failed.get(read.name))
        return not asked and at is not None and (now - at).total_seconds() < RETRY_S
    current: list[_Read] = []
    unread: list[_Read] = []
    stand: list[tuple[str, _Read]] = []
    own = entry.get("own") or {}
    for i, n in enumerate(_own_revisions(entry, source)):
        last, read = own.get(str(n)) or {}, _Read("own", n, "older" if i else _own_at(entry))
        stands = open_now and any(c.get("blocking") and not c.get("fixed") for c in last.get("comments") or ())
        if i == 0:
            current = [read] if last.get("at") != read.at or stands or asked and open_now else []
        elif last.get("at") != "older":
            unread += [] if rests(read) else [read]
        elif stands:
            stand.append((max(str(last.get("read_at") or ""), str(failed.get(read.name) or "")), read))
    approvals: list[_Read] = []
    if callable(getattr(source, "approvers_at", None)) and you \
            and not review_table._same(you, (entry.get("facts") or {}).get("author") or (entry.get("queued") or {}).get("author")):
        mine = review_table._approved_you(entry, you)
        # the newest one they approved is asked for: none older than one known is
        above = (mine["revision"] or 0 if mine["older"] else revision) if mine else 0
        approvals = [x for n in range(revision - 1, above, -1) if str(n) not in (entry.get("approvals") or {})
                     and not rests(x := _Read("approvals", n))]
    turns = itertools.zip_longest(unread, [x for _at, x in sorted(stand, key=lambda s: s[0])], approvals)
    chosen = [*current, *(x for turn in turns for x in turn if x is not None)][:MAX_ONCE]
    return sorted(chosen, key=lambda x: x.name in failed)


def _reviewed_lately(record: dict, now: datetime) -> bool:
    from bot_plugins.review import review_table
    at = review_table._when(record.get("at"))
    return at is not None and (now - at).total_seconds() <= review_table.MAX_DAYS * 86400


class _Todo(NamedTuple):
    """What a round reads of one change: ``state``: its state and *groups*, the Bot's comments;
    ``once``: ``_once``'s."""
    record: dict
    groups: list
    state: bool
    once: list


def _due(records: list[dict], kept: dict[str, dict], now: datetime, asked: bool = False,
         down: frozenset[str] = frozenset(), most: Optional[int] = None) -> list[_Todo]:
    """The changes to read this round, in the order of the module docstring (Who reads the
    source), at most *most*; *asked*: the person asked for it; *down*: the sources not to ask now."""
    from bot_plugins.review import review_table
    week = now - timedelta(days=review_table.DAYS)
    sources = review_inputs.review_sources()
    # one reviewed long ago that is in the queue again too: its review says what was read
    recent = {str(r["key"]): r for r in review_table.latest(records, now, None)
              if _reviewed_lately(r, now) or _in_queue(kept.get(str(r["key"])) or {}, now)}
    out = []
    for key in [*recent, *(k for k in kept if k not in recent and _in_queue(kept[k], now))]:
        if key.partition(":")[0] in down:
            continue
        record, entry = recent.get(key), kept.get(key) or {}
        if not asked and not _its_turn(entry, now):
            continue
        said = (entry.get("state") or {}).get("status")
        groups: list = []
        if record is not None:
            comments = review_table._change_comments(record, records)
            groups = review_table._groups(comments)
            refs = [ref for _of, rs in groups for ref in rs]
            gone = review_table.given_up(entry) and not asked and (
                "details" in entry or not refs if entry.get("queued") is not None
                else review_table._fresh(entry, now, review_table.GIVEN_UP_EVERY_S))
            # (a store from before ``published`` was kept lacks it: read once more)
            state = review_table.needs_live(record, records, comments) and not gone \
                and not (review_table.settled_entry(entry, refs) and "published" in entry)
            said = "merged" if review_table._recorded(record, records) == "merged" else said
        else:
            source, _, change = key.partition(":")
            record = {"key": key, "thread": key, "source": source, "change": change,
                      "revision": (entry.get("state") or {}).get("revision")}
            tried = review_table._when(entry.get("tried_at"))
            state = said in ("open", "unknown") or "facts" not in entry \
                and review_table._approved_you(entry, entry.get("you") or "") is not None \
                and (asked or tried is None or (now - tried).total_seconds() >= RETRY_S)
        once = _once(entry, sources.get(str(record.get("source"))), now, asked)
        if state or once:
            out.append((_Todo(record, groups, state, once), entry, said))

    def order(item: tuple[_Todo, dict, Optional[str]]) -> tuple:
        todo, entry, said = item
        moved = [review_table._when(todo.record.get("at")), _moved(entry)]
        # when it was read by itself: the queue gives every one a state, also those never read
        at = review_table._when(entry.get("tried_at"))
        rank = 1 if said == "merged" else 2 if said == "abandoned" else 0
        return (0 if any(m and m >= week for m in moved) else 1, rank, 0 if at is None else 1, at.timestamp() if at else 0.0)
    # sorted is stable: among equals, the newest change first
    return [t for t, _e, _s in sorted(out, key=order)[:MAX_PER_ROUND if most is None else most]]


def _slim(details: dict) -> dict:
    return {str(ref): {k: d.get(k) for k in _DETAIL_KEYS} for ref, d in details.items() if isinstance(d, dict)}


def _take_state(entry: dict, state: dict, at: str) -> None:
    """Put the *state* read at *at* into *entry*."""
    old = entry["state"] if isinstance(entry.get("state"), dict) else {}
    if old.get("status") == state["status"] and old.get("changed_at"):
        state = {**state, "changed_at": old["changed_at"]}
    if "approved" not in state:
        # who approved it could not be read this time: as the read before says of that revision,
        # else not known (None)
        same = state.get("revision") in (None, old.get("revision"))
        state = {**state, "approved": bool(old.get("approved")) and same, "approved_by": old.get("approved_by") if same else None}
    if not state.get("made_at") and old.get("made_at") and state.get("revision") in (None, old.get("revision")):
        state = {**state, "made_at": old["made_at"]}
    # an open change whose version was not told may have a newer one than the one known
    version_at = at if state.get("revision") or state["status"] not in ("open", "unknown") \
        else entry.get("version_at", entry.get("state_at") if old.get("revision") else None)
    if not state.get("revision") and old.get("revision"):
        state = {**state, "revision": old["revision"]}
    entry.update(state=state, state_at=at, version_at=version_at)


def _take_queue(kept: dict[str, dict], queues: dict[str, list[dict]], read: dict[str, dict]) -> dict[str, dict]:
    """*kept* with what the *queues* (``{source: its queue}``), read when *read* (the store's
    ``queues``) says, tell (module docstring). A state read since is not put back."""
    out = {k: ({**e, "queued": None} if k.partition(":")[0] in queues else e) for k, e in kept.items()}
    for source, listed in queues.items():
        at = read[source]["read_at"]
        for q in listed:
            key = f"{source}:{q['change']}"
            mark = [q["status"], q.get("revision"), q.get("updated_at"), sorted(q.get("approved_by") or ())]
            entry = out[key] = {**(out.get(key) or {}), "queued": {**{k: q.get(k) for k in ("title", "author", "url")}, "mark": mark},
                                "you": q.get("you") or ""}
            old = entry.get("state") or {}
            # its row is of its newest revision, which may be open again: merged stays merged
            if old.get("status") == "merged" and q["status"] != "merged" or str(entry.get("state_at") or "") > at:
                continue
            if not q.get("revision") and q["status"] in ("open", "unknown"):
                # it is open, but of which version is not told: how old that is stays as it was
                entry["state"] = {**old, "status": q["status"], "updated_at": q.get("updated_at")}
                continue
            _take_state(entry, {"status": q["status"], "revision": q.get("revision"), "updated_at": q.get("updated_at"),
                                **({"changed_at": q.get("updated_at")} if q["status"] in ("merged", "abandoned") else {}),
                                **({} if q.get("approved_by") is None else
                                   {"approved": bool(q["approved_by"]), "approved_by": list(q["approved_by"])})}, at)
    return out


def _to_write(bot_id: str) -> dict[str, dict]:
    """What the store holds, for a writer (under ``_lock``). It holds more than can be read
    again (the checks), so a file that cannot be read now raises and nothing is
    written over it, and one that is not JSON is set aside first. Blocking."""
    path = _path(bot_id)
    try:
        json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except ValueError:
        aside = path.with_name(f"{path.name}.corrupt-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}")
        path.rename(aside)
        logger.warning("bots review live: the store of %s is not JSON; set aside as %s", bot_id, aside.name)
        return {}
    return load(bot_id)


def put_checks(bot_id: str, checks: dict[str, dict[str, dict]]) -> None:
    """Store ``{key: {ref: check}}`` (``bot_plugins.review.review_after_merge``) into the entries the
    store holds; a change no longer kept gets none. Blocking."""
    with _lock:
        kept = _to_write(bot_id)
        if not set(checks) & set(kept):
            return
        for key, by_ref in checks.items():
            if key in kept:
                old = kept[key].get("checks")
                kept[key]["checks"] = {**(old if isinstance(old, dict) else {}), **by_ref}
        _save(bot_id, kept)


def _take_published(entry: dict, said: dict[str, Any]) -> None:
    """Put what the source answered about comments (``{ref: published}``, None when it does
    not list or tell) into *entry*'s ``published`` (module docstring). A published comment
    is never a draft again: such an answer is an older read stored late."""
    old = entry.get("published") if isinstance(entry.get("published"), dict) else {}
    entry["published"] = {ref: p or old.get(ref, False) for ref, p in {**old, **said}.items() if isinstance(p, bool)}


def put_published(bot_id: str, said: dict[str, dict[str, Any]]) -> None:
    """Store what a wake's read said of comments (``{key: {ref: published}}``,
    ``_take_published``). Blocking."""
    if not said:
        return
    with _lock:
        kept = _to_write(bot_id)
        for key, by_ref in said.items():
            _take_published(kept.setdefault(key, {}), by_ref)
        _save(bot_id, kept)


class _Queues(NamedTuple):
    """What a round read of the review queues: ``rows`` (``{source: its queue}``) of
    those read, ``read`` (the store's ``queues``: when) of all asked, ``down``: the ones whose sign-in
    ended or that limit us now."""
    rows: dict
    read: dict
    down: frozenset = frozenset()


def _merge(bot_id: str, got: dict[str, tuple[list[str], dict]], keep: set[str], at: str,
           listed: Optional[_Queues] = None) -> None:
    """Write what a round read into the store (module docstring). Blocking."""
    listed, sources = listed or _Queues({}, {}), review_inputs.review_sources()
    with _lock:
        kept = _take_queue(_to_write(bot_id), listed.rows, listed.read)
        for key, (refs, res) in got.items():
            entry = dict(kept.get(key) or {})
            if res.get("state") is not None:
                _take_state(entry, dict(res["state"]), at)
                entry["facts"] = dict(res.get("facts") or {})
                entry["you"] = res.get("you") or entry.get("you") or ""
                if res.get("gates"):
                    entry["gates"] = {**res["gates"], "revision": entry["state"].get("revision") or 0, "at": at}
                # else they were not read: the old ones stay, with their revision and their time
            if res.get("details") is not None:
                old = entry.get("details") if isinstance(entry.get("details"), dict) else {}
                new = _slim(res["details"])
                # a whole read replaces; a partial one keeps the old state of what it missed
                entry["details"] = new if res.get("whole") else {**old, **new}
                _take_published(entry, {ref: (res["details"].get(ref) or {}).get("published")
                                        for ref in (refs if res.get("whole") else new)})
                entry.update(details_at=at, refs=refs)
            for name in ("approvals", "own"):
                if res.get(name):
                    entry[name] = {**(entry.get(name) or {}), **res[name]}
            if res.get("asked"):
                # {read: whether it went well}
                entry["failed"] = {**{x: t for x, t in (entry.get("failed") or {}).items() if x not in res["asked"]},
                                   **{x: at for x, well in res["asked"].items() if not well}}
            entry.update(error=str(res.get("error") or "")[:300], tried_at=at,
                         read_mark=(entry.get("queued") or {}).get("mark"))
            kept[key] = entry
        for key, entry in kept.items():
            source = key.partition(":")[0]
            # (a source that answered nothing this round says nothing new of it)
            if source in listed.rows or (got.get(key) or ((), {}))[1].get("state") is not None:
                kept[key] = {**entry, "own_unread": _own_unread(entry, sources.get(source)),
                             "tells_checks": getattr(sources.get(source), "TELLS_CHECKS", False)}
        now = datetime.now(timezone.utc)
        _save(bot_id, {k: v for k, v in kept.items() if k in keep or _in_queue(v, now)}, listed.read)


def _quiet(source: Any) -> bool:
    """The source limits its reads now (``review_sources.pace``)."""
    from core.bots import inputs
    pace = getattr(review_inputs.review_sources().get(str(source or "")), "pace", None)
    return pace is not None and pace.quiet_for() > 0


async def _one(todo: _Todo, gate: asyncio.Semaphore) -> Optional[dict]:
    """What the source says of one change; None when it limits its reads by the time it is this
    one's turn. Never raises but for a cancellation."""
    from bot_plugins.review import review_table
    out: dict = {"state": None, "facts": {}, "details": None, "whole": False, "error": ""}

    async def read() -> None:
        if todo.state:
            await review_table.read_live(todo.record, todo.groups, out)
        await _read_once(todo, out)
    async with gate:
        if _quiet(todo.record.get("source")):
            return None
        try:
            await asyncio.wait_for(read(), timeout=READ_TIMEOUT_S)
        except asyncio.TimeoutError:
            # what was read by then is kept
            out["error"] = out["error"] or f"the review source did not answer in {READ_TIMEOUT_S:g} s"
    return out


async def _read_once(todo: _Todo, out: dict) -> None:
    """``_once``'s reads into *out*, with ``asked`` (``{read: whether it went well}``): one
    that does not end before the change's time is up is held as failed."""
    from bot_plugins.review.sources import REVIEW_SOURCES
    from core.bots.inputs import BotThread
    from bot_plugins.review.review import record_ref
    from core.messages.sources.base import SourceAuthError
    from core.messages.sources.common import RateLimited
    for read in todo.once:
        ref = {**record_ref(todo.record), **({"revision": read.revision} if read.revision else {})}
        thread = BotThread(id=str(todo.record.get("key")), input="code_review", ref=ref)
        asked = out.setdefault("asked", {})
        asked[read.name] = False
        try:
            if read.what == "approvals":
                got: Any = await REVIEW_SOURCES.approvers_at(thread, read.revision)
                if got is None:
                    raise LookupError("who approved it cannot be told")
            else:
                got = {"at": read.at, "comments": await REVIEW_SOURCES.own_comments(thread),
                       "read_at": datetime.now(timezone.utc).isoformat()}
            out.setdefault(read.what, {})[str(read.revision)] = got
            asked[read.name] = True
        except asyncio.CancelledError:
            raise
        except (SourceAuthError, RateLimited) as exc:
            out["error"] = out["error"] or f"the review source refuses reads now ({type(exc).__name__})"
            return
        except Exception as exc:  # noqa: BLE001 — the rest of the change is read all the same
            logger.info("bots review live: %s of %s@%s not read (%s: %s)", read.what, todo.record.get("key"),
                        read.revision, type(exc).__name__, str(exc)[:200])
            out["error"] = out["error"] or f"{read.what} of version {read.revision} could not be read ({type(exc).__name__})"


async def _queues(bot_id: str, before: dict[str, dict], every: dict[str, str], fresh: bool = False) -> _Queues:
    """The person's review queue in each set-up source that has one. One that cannot be read
    leaves what the store holds, and is said to be (*before*: the store's ``queues``; *every*: ``every_since``;
    *fresh*: not what another reader got a moment ago)."""
    from bot_plugins.review import review_table
    from core.bots import inputs
    from core.messages.sources.base import SourceAuthError
    from core.messages.sources.common import RateLimited
    rows: dict[str, list[dict]] = {}
    read: dict[str, dict] = {}
    down = set()
    for source, adapter in sorted(review_inputs.review_sources().items()):
        fn = getattr(adapter, "queue", None)
        if not callable(fn) or not await inputs.is_configured(adapter):
            continue
        last = before.get(source) or {}
        if fresh and getattr(adapter, "pace", None) is not None:
            adapter.pace.forget()
        try:
            rows[source] = list(await asyncio.wait_for(fn(bot_id, review_table.DAYS, **({"every": True} if source in every else {})), timeout=READ_TIMEOUT_S))
            age = timedelta(seconds=getattr(adapter, "queue_age", 0.0))
            read[source] = {"read_at": (datetime.now(timezone.utc) - age).isoformat(), "error": ""}
            if last.get("error"):
                logger.warning("bots review live: the review queue of %s is read again", source)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 — the other sources and the single reads go on
            why = f"{type(exc).__name__}: {exc}"[:300]
            read[source] = {"read_at": last.get("read_at"), "error": why}
            logger.log(logging.INFO if last.get("error") else logging.WARNING,
                       "bots review live: the review queue of %s was not read (%s)", source, why)
            if isinstance(exc, (SourceAuthError, RateLimited)):
                down.add(source)
    return _Queues(rows, read, frozenset(down))


async def refresh(bot_id: str, *, now: Optional[datetime] = None, asked: bool = False) -> dict:
    """One round for *bot_id* (module docstring): ``{"read": changes read whole, "failed":
    changes with an error}``. Never raises but for a cancellation or a ledger or store that
    cannot be read or written. A cancellation while it reads writes nothing; once the merge
    has started on its pool thread it still writes the result whole (``cancel_all``)."""
    from core import executors
    from bot_plugins.review import review_table
    from core.bots import ledger
    now = now or datetime.now(timezone.utc)
    records = await executors.run_in("io", ledger.read_ledger, bot_id)
    listed = await _queues(bot_id, await executors.run_in("io", queues, bot_id),
                           await executors.run_in("io", every_since, bot_id), asked)
    kept = _take_queue(await executors.run_in("io", load, bot_id), listed.rows, listed.read)
    todo = _due(records, kept, now, asked, listed.down, MAX_PER_ROUND if asked else _room_for(bot_id, now))
    _singles.setdefault(bot_id, []).append((now, len(todo)))
    if not todo and not listed.read:
        return {"read": 0, "failed": 0}
    gate = asyncio.Semaphore(AT_ONCE)
    results = await asyncio.gather(*(_one(t, gate) for t in todo))
    todo, results = [t for t, res in zip(todo, results) if res is not None], [res for res in results if res is not None]
    got = {str(t.record.get("key")): (sorted(ref for _of, refs in t.groups for ref in refs), res)
           for t, res in zip(todo, results)}
    keep = {str(r.get("key")) for r in review_table.latest(records, now, review_table.MAX_DAYS)}
    await executors.run_in("io", _merge, bot_id, got, keep, datetime.now(timezone.utc).isoformat(), listed)
    failed = sum(1 for res in results if res.get("error"))
    return {"read": len(results) - failed, "failed": failed}


async def _round(bot_id: str, asked: bool) -> None:
    from bot_plugins.review import review_after_merge
    from core.bots import inputs
    try:
        await (refresh(bot_id, asked=True) if asked else refresh(bot_id))
        now, last = asyncio.get_running_loop().time(), _looks.get(bot_id)
        if (asked or last is None or now - last >= _singles_every() - interval() / 2) \
                and not any(_quiet(source) for source in review_inputs.review_sources()):
            _looks[bot_id] = now
            review_after_merge.start(bot_id)
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 — the next round reads again; the page says how old it is
        logger.warning("bots review live: refresh of %s failed", bot_id, exc_info=True)


def refreshing(bot_id: str) -> bool:
    """Whether a round of *bot_id* runs now."""
    task = _rounds.get(bot_id)
    return task is not None and not task.done()


def start(bot_id: str, *, asked: bool = False) -> asyncio.Task:
    """Start a round of *bot_id* now, or return the one running (module docstring), after which
    the person's own is made (*asked*: by the person). Needs a running event loop."""
    task = _rounds.get(bot_id)
    if task is not None and not task.done():
        if asked:
            _asked.add(bot_id)
        return task
    task = asyncio.get_running_loop().create_task(_round(bot_id, asked), name=f"bot-review-live:{bot_id}")
    _rounds[bot_id] = task

    def ended(t: asyncio.Task) -> None:
        if _rounds.get(bot_id) is t:
            _rounds.pop(bot_id, None)
        if bot_id in _asked:
            _asked.discard(bot_id)
            if not t.cancelled():
                start(bot_id, asked=True)
    task.add_done_callback(ended)
    return task


def look(bot_id: str) -> bool:
    """The person looks at the page: a round now when the queue was last read more than
    ``LOOK_S`` ago (or never). Whether one runs. Blocking (the store), so its caller starts it
    (``start``) on the loop."""
    from bot_plugins.review import review_table
    from core.bots import inputs
    now, sources = datetime.now(timezone.utc), review_inputs.review_sources()
    # (one that is no longer set up is never read again; one without a queue: when one of its
    # changes was last read)
    read = [q.get("read_at") for s, q in queues(bot_id).items() if s in sources and inputs.source_configured(sources[s])] or \
        [max((str(e.get("tried_at") or "") for e in load(bot_id).values()), default="")]
    ages = [(now - at).total_seconds() if (at := review_table._when(x)) else LOOK_S + 1 for x in read]
    return refreshing(bot_id) or max(ages) > LOOK_S


def cancel_all() -> None:
    """Cancel every round running in this process (the runtime's loop stops), without
    waiting for them. A round cancelled while it reads, or while its merge still waits for
    a pool thread, writes nothing; once the merge has started on its thread (which a
    cancellation cannot stop) it still writes the result, whole and under the lock. The
    next start reads again."""
    from bot_plugins.review import review_after_merge
    for task in list(_rounds.values()):
        task.cancel()
    review_after_merge.cancel_all()


def due_bots(definitions: list[Any], now: float) -> list[str]:
    """The review Bots whose background round is due at loop time *now* (one round per
    ``interval``): each definition without problems that reads ``code_review``, while a
    review source is registered. Each one returned counts as started now."""
    from core.bots import inputs
    if inputs.adapter_for(review_inputs.CODE_REVIEW) is None:
        return []
    every = interval()
    out = []
    for defn in definitions:
        if defn.problems or review_inputs.CODE_REVIEW not in defn.inputs:
            continue
        last = _started.get(defn.id)
        if last is not None and now - last < every:
            continue
        _started[defn.id] = now
        out.append(defn.id)
    return out
