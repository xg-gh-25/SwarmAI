"""The live state of a review Bot's changes, kept fresh in the background (design
2026-12-15-review-bot-work-page): the store the Work page's table answers from
(``core.bots.review_table.rows``), so opening the page never reads the review source.

**What is kept** (``<bots>/<id>/review_live.json``, in the Bot's protected store next to
its ledger; the product writes it only here, under one lock in the process, each write
whole; tests and the Feature Map seed write a made-up one directly): per
change (its ledger ``key``) the last read of it: ``state`` (``{status, approved,
approved_by, revision, changed_at}``) with ``state_at`` (when it was read), ``changes``
(what the reads saw change, below) and the ``facts`` the source gave with it (title, author,
created_at), and ``details`` (``{ref: {fixed, content, location, replies}}``, each
comment's own) with ``details_at`` and the ``refs`` asked, ``checks`` (``{ref: check}``,
``core.bots.review_after_merge``'s, written by ``put_checks``) and ``published`` (``{ref: bool}``:
whether the source last said the comment is published or a draft still, which the weekly
report counts, ``core.bots.report``; also what a wake read for its measures,
``put_published``; a comment the source does not list or tell of has none, and one no longer
asked about keeps its last). A read that failed changes
nothing it did not read: a change state that could not be read leaves the old state with
its old time, a comment group that could not be read leaves those comments' old state
(the ones that were read are kept), and the entry says what went wrong (``error``, ``""``
after a whole read) and when it was tried (``tried_at``). Entries of changes no longer in
the table's widest window (``review_table.MAX_DAYS``) are dropped on each write.

**What changed** (``changes``: ``[{what, at, seen, by, revision}]``, oldest first, the last
``MAX_CHANGES``): a read whose state differs from the one before it (for the first read,
from what the review record says; who had approved it by then is no news) adds ``merged``, ``cancelled``, ``approved`` (``by`` whom)
or ``revision`` (a newer one is out). ``seen`` is the read, ``at`` the time the source gives
for it, else the read. One that holds no longer (opened again, an approval taken back) goes.
A ``changed_at`` is kept from the first read of that status: the
source's time may move when someone comments later.

**Who reads the source** (``refresh``): the Bot runtime, from its loop
(``core.bots.triggers``: each review Bot at most once per the ``code_review`` input's check
interval, the interval its poll of the source's list runs at; ``due_bots``), and the
person's refresh button (``start``, ``POST /api/bots/{id}/reviews/refresh``). A round reads
the rows the table keeps live (``review_table.needs_live``) of the table's widest window
(``review_table.MAX_DAYS``), at most ``MAX_PER_ROUND`` of them, ``AT_ONCE`` at a time, each
waited for at most ``READ_TIMEOUT_S``, through ``review_table.read_live`` (only each
source's own allowed read calls; a source not set up here is not called). Which first
(``_due``): the rows of the page's own window (``review_table.DAYS``) before older ones;
among them a change not known merged or abandoned (one that may be offered for approval)
before a merged one kept live for its comments, and that before an abandoned one, which is
only read to see whether it was opened again (once per ``review_table.GIVEN_UP_EVERY_S``,
and when the person asks for a refresh);
then the never read, then the ones
read longest ago. A change the store already holds as merged with every comment fixed has
nothing left to change and is not read again (once more when its ``published`` was never
kept). So when more rows need reading than a few
rounds take, the open changes of the week stay fresh and the rest are read in turn (and
say how old their state is). One round per Bot at a time: a refresh asked for while one
runs is that round (``start`` returns it). Every review Bot is kept fresh, a paused one
too: the person's page shows its changes all the same, and the reads are reads only. The
runtime's loop cancels the rounds when it stops (``cancel_all``: a merge already running
on its thread still writes its result whole). After each round the problems merged unfixed
are looked at in the code as it is now, in a task of its own
(``core.bots.review_after_merge.start``).

**Fresh or stale** (``stale_after_s``): a state read longer ago than ``STALE_ROUNDS``
check intervals, or never read, is stale; the table marks it and never offers the change
for approval. One read longer ago than ``LATE_ROUNDS`` of them (``late_after_s``) says so
on the page.

Public: ``load``, ``refresh``, ``start``, ``refreshing``, ``cancel_all``, ``due_bots``, ``interval``,
``stale_after_s``, ``late_after_s``, ``put_checks``, ``put_published``, ``STORE_FILE``, ``MAX_PER_ROUND``,
``AT_ONCE``, ``READ_TIMEOUT_S``, ``STALE_ROUNDS``, ``LATE_ROUNDS``, ``MAX_CHANGES``.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

STORE_FILE = "review_live.json"
VERSION = 1
MAX_PER_ROUND = 60
AT_ONCE = 6
READ_TIMEOUT_S = 30.0
STALE_ROUNDS = 3
LATE_ROUNDS = 2
MAX_CHANGES = 5
#: what is kept of a source's comment (``comment_details``)
_DETAIL_KEYS = ("fixed", "content", "location", "replies")

_lock = threading.Lock()
#: bot -> its refresh round now
_rounds: dict[str, asyncio.Task] = {}
#: bot -> the loop time its last background round started (``due_bots``)
_started: dict[str, float] = {}


def _path(bot_id: str) -> Path:
    from core.bots.store import bot_store_dir
    return bot_store_dir(bot_id) / STORE_FILE


def load(bot_id: str) -> dict[str, dict]:
    """``{key: entry}`` (module docstring); ``{}`` when none is kept or it is unreadable
    (it is read again at the next round). Blocking."""
    from core.bots.store import _read_json
    data = _read_json(_path(bot_id))
    if not isinstance(data, dict) or data.get("v") != VERSION or not isinstance(data.get("changes"), dict):
        return {}
    return {str(k): v for k, v in data["changes"].items() if isinstance(v, dict)}


def interval() -> float:
    """Seconds between two polls of the review sources (the ``code_review`` input's check
    interval)."""
    from core.bots import inputs
    adapter = inputs.adapter_for(inputs.CODE_REVIEW)
    return inputs.check_every(adapter) if adapter is not None else float(inputs.CHECK_EVERY_S)


def stale_after_s() -> float:
    """How old a stored state may be and still be fresh (module docstring)."""
    return STALE_ROUNDS * interval()


def late_after_s() -> float:
    """How old a stored state may be before the page says when it was read."""
    return LATE_ROUNDS * interval()


def _due(records: list[dict], kept: dict[str, dict], now: datetime, asked: bool = False) -> list[tuple[dict, list]]:
    """``(record, comment groups)`` of the rows to read this round, in the order of the
    module docstring (Who reads the source); *asked*: the person asked for it."""
    from core.bots import review_table
    week = now - timedelta(days=review_table.DAYS)
    out = []
    for r in review_table.latest(records, now, review_table.MAX_DAYS):
        comments = review_table._change_comments(r, records)
        if not review_table.needs_live(r, records, comments):
            continue
        groups = review_table._groups(comments)
        entry = kept.get(str(r.get("key")))
        # (a store from before ``published`` was kept lacks it: read once more)
        if (review_table.settled_entry(entry, [ref for _of, refs in groups for ref in refs])
                and "published" in entry) \
                or (not asked and review_table.given_up(entry)
                    and review_table._fresh(entry, now, 0)):
            continue
        out.append((r, groups, entry))

    def order(item: tuple[dict, list, Optional[dict]]) -> tuple:
        record, _groups, entry = item
        at = review_table._when((entry or {}).get("state_at"))
        reviewed = review_table._when(record.get("at"))
        state = (entry or {}).get("state") if isinstance((entry or {}).get("state"), dict) else {}
        said = {review_table._recorded(record, records)[0], state.get("status")}
        rank = 1 if "merged" in said else 2 if "abandoned" in said else 0
        return (0 if reviewed is not None and reviewed >= week else 1, rank,
                0 if at is None else 1, at.timestamp() if at else 0.0)
    # sorted is stable: among equals, the newest change first
    return [(r, g) for r, g, _e in sorted(out, key=order)[:MAX_PER_ROUND]]


def _slim(details: dict) -> dict:
    return {str(ref): {k: d.get(k) for k in _DETAIL_KEYS} for ref, d in details.items() if isinstance(d, dict)}


def _changed(before: dict, now: dict, at: str) -> list[dict]:
    """What a read at *at* saw change from *before* to *now* (module docstring)."""
    out = []

    def add(what: str, when: Optional[str] = None, **more: Any) -> None:
        out.append({"what": what, "at": when or at, "seen": at, "by": [], "revision": None, **more})
    if now.get("approved") and not before.get("approved"):
        add("approved", by=list(now.get("approved_by") or []))
    revision = now.get("revision") or 0
    if revision > (before.get("revision") or revision) and now["status"] in ("open", "unknown"):
        add("revision", revision=revision)
    if now["status"] != before.get("status") and now["status"] in ("merged", "abandoned"):
        add("merged" if now["status"] == "merged" else "cancelled", now.get("changed_at"))
    return out


def _take_state(entry: dict, state: dict, before: dict, at: str) -> None:
    """Put the *state* read at *at* into *entry*; *before*: what the records say, for the
    first read of the change."""
    old = entry["state"] if isinstance(entry.get("state"), dict) else before
    # a store from before the revision was read: the reviewed one
    first = old is before
    old = {**old, "revision": old.get("revision") or before.get("revision"),
           "approved": bool(old.get("approved") or (first and state.get("approved")))}
    if old.get("status") == state["status"] and old.get("changed_at"):
        state = {**state, "changed_at": old["changed_at"]}
    if "approved" not in state:
        # who approved it could not be read this time: as the read before says
        state = {**state, "approved": old["approved"], **({"approved_by": old["approved_by"]} if old.get("approved_by") else {})}
    over = {"cancelled": state["status"] != "abandoned", "approved": not state.get("approved")}
    entry["changes"] = [c for c in [*(entry.get("changes") or []), *_changed(old, state, at)]
                        if not over.get(c.get("what"))][-MAX_CHANGES:]
    entry.update(state=state, state_at=at)


def _to_write(bot_id: str) -> dict[str, dict]:
    """What the store holds, for a writer (under ``_lock``). It holds more than can be read
    again (the checks, what changed), so a file that cannot be read now raises and nothing is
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
    """Store ``{key: {ref: check}}`` (``core.bots.review_after_merge``) into the entries the
    store holds; a change no longer kept gets none. Blocking."""
    from core.bots.store import _write_json
    with _lock:
        kept = _to_write(bot_id)
        if not set(checks) & set(kept):
            return
        for key, by_ref in checks.items():
            if key in kept:
                old = kept[key].get("checks")
                kept[key]["checks"] = {**(old if isinstance(old, dict) else {}), **by_ref}
        _write_json(_path(bot_id), {"v": VERSION, "changes": kept})


def _take_published(entry: dict, said: dict[str, Any]) -> None:
    """Put what the source answered about comments (``{ref: published}``, None when it does
    not list or tell) into *entry*'s ``published`` (module docstring). A published comment
    is never a draft again: such an answer is an older read stored late."""
    old = entry.get("published") if isinstance(entry.get("published"), dict) else {}
    entry["published"] = {ref: p or old.get(ref, False) for ref, p in {**old, **said}.items() if isinstance(p, bool)}


def put_published(bot_id: str, said: dict[str, dict[str, Any]]) -> None:
    """Store what a wake's read said of comments (``{key: {ref: published}}``,
    ``_take_published``). Blocking."""
    from core.bots.store import _write_json
    if not said:
        return
    with _lock:
        kept = _to_write(bot_id)
        for key, by_ref in said.items():
            _take_published(kept.setdefault(key, {}), by_ref)
        _write_json(_path(bot_id), {"v": VERSION, "changes": kept})


def _merge(bot_id: str, got: dict[str, tuple[list[str], dict]], keep: set[str], at: str,
           before: Optional[dict[str, dict]] = None) -> None:
    """Write what a round read into the store (module docstring); *before*: per change what
    the records say of it (``{status, approved, revision}``). Blocking."""
    from core.bots.store import _write_json
    with _lock:
        kept = _to_write(bot_id)
        for key, (refs, res) in got.items():
            entry = dict(kept.get(key) or {})
            if res.get("state") is not None:
                _take_state(entry, dict(res["state"]), (before or {}).get(key) or {}, at)
                entry["facts"] = dict(res.get("facts") or {})
            if res.get("details") is not None:
                old = entry.get("details") if isinstance(entry.get("details"), dict) else {}
                new = _slim(res["details"])
                # a whole read replaces; a partial one keeps the old state of what it missed
                entry["details"] = new if res.get("whole") else {**old, **new}
                _take_published(entry, {ref: (res["details"].get(ref) or {}).get("published")
                                        for ref in (refs if res.get("whole") else new)})
                entry.update(details_at=at, refs=refs)
            entry.update(error=str(res.get("error") or "")[:300], tried_at=at)
            kept[key] = entry
        _write_json(_path(bot_id), {"v": VERSION, "changes": {k: v for k, v in kept.items() if k in keep}})


async def _one(record: dict, groups: list, gate: asyncio.Semaphore) -> dict:
    from core.bots import review_table
    async with gate:
        try:
            return await asyncio.wait_for(review_table.read_live(record, groups), timeout=READ_TIMEOUT_S)
        except asyncio.TimeoutError:
            return {"state": None, "facts": {}, "details": None, "whole": False,
                    "error": f"the review source did not answer in {READ_TIMEOUT_S:g} s"}


async def refresh(bot_id: str, *, now: Optional[datetime] = None, asked: bool = False) -> dict:
    """One round for *bot_id* (module docstring): ``{"read": rows read whole, "failed":
    rows with an error}``. Never raises but for a cancellation or a ledger or store that
    cannot be read or written. A cancellation while it reads writes nothing; once the merge
    has started on its pool thread it still writes the result whole (``cancel_all``)."""
    from core import executors
    from core.bots import ledger, review_table
    now = now or datetime.now(timezone.utc)
    records = await executors.run_in("io", ledger.read_ledger, bot_id)
    kept = await executors.run_in("io", load, bot_id)
    todo = _due(records, kept, now, asked)
    if not todo:
        return {"read": 0, "failed": 0}
    gate = asyncio.Semaphore(AT_ONCE)
    results = await asyncio.gather(*(_one(r, g, gate) for r, g in todo))
    got = {str(r.get("key")): (sorted(ref for _of, refs in g for ref in refs), res)
           for (r, g), res in zip(todo, results)}
    keep = {str(r.get("key")) for r in review_table.latest(records, now, review_table.MAX_DAYS)}
    before = {}
    for r, _g in todo:
        status, approved = review_table._recorded(r, records)
        before[str(r.get("key"))] = {"status": status, "approved": approved, "revision": r.get("revision")}
    await executors.run_in("io", _merge, bot_id, got, keep, datetime.now(timezone.utc).isoformat(), before)
    failed = sum(1 for res in results if res.get("error"))
    return {"read": len(results) - failed, "failed": failed}


async def _round(bot_id: str, asked: bool) -> None:
    from core.bots import review_after_merge
    try:
        await (refresh(bot_id, asked=True) if asked else refresh(bot_id))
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
    """Start a round of *bot_id* now, or return the one running (module docstring); *asked*:
    by the person. Needs a running event loop."""
    task = _rounds.get(bot_id)
    if task is not None and not task.done():
        return task
    task = asyncio.get_running_loop().create_task(_round(bot_id, asked), name=f"bot-review-live:{bot_id}")
    _rounds[bot_id] = task
    task.add_done_callback(lambda t, b=bot_id: _rounds.pop(b, None) if _rounds.get(b) is t else None)
    return task


def cancel_all() -> None:
    """Cancel every round running in this process (the runtime's loop stops), without
    waiting for them. A round cancelled while it reads, or while its merge still waits for
    a pool thread, writes nothing; once the merge has started on its thread (which a
    cancellation cannot stop) it still writes the result, whole and under the lock. The
    next start reads again."""
    from core.bots import review_after_merge
    for task in list(_rounds.values()):
        task.cancel()
    review_after_merge.cancel_all()


def due_bots(definitions: list[Any], now: float) -> list[str]:
    """The review Bots whose background round is due at loop time *now* (one round per
    ``interval``): each definition without problems that reads ``code_review``, while a
    review source is registered. Each one returned counts as started now."""
    from core.bots import inputs
    if inputs.adapter_for(inputs.CODE_REVIEW) is None:
        return []
    every = interval()
    out = []
    for defn in definitions:
        if defn.problems or inputs.CODE_REVIEW not in defn.inputs:
            continue
        last = _started.get(defn.id)
        if last is not None and now - last < every:
            continue
        _started[defn.id] = now
        out.append(defn.id)
    return out
