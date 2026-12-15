"""The live state of a review Bot's changes, kept fresh in the background (design
2026-12-15-review-bot-work-page): the store the Work page's table answers from
(``core.bots.review_table.rows``), so opening the page never reads the review source.

**What is kept** (``<bots>/<id>/review_live.json``, in the Bot's protected store next to
its ledger; the product writes it only here, under one lock in the process, each write
whole; tests and the Feature Map seed write a made-up one directly): per
change (its ledger ``key``) the last read of it: ``state`` (``{status, approved}``) with
``state_at`` (when it was read) and the ``facts`` the source gave with it (title, author,
created_at), and ``details`` (``{ref: {fixed, content, location, replies}}``, each
comment's own) with ``details_at`` and the ``refs`` asked. A read that failed changes
nothing it did not read: a change state that could not be read leaves the old state with
its old time, a comment group that could not be read leaves those comments' old state
(the ones that were read are kept), and the entry says what went wrong (``error``, ``""``
after a whole read) and when it was tried (``tried_at``). Entries of changes no longer in
the table's widest window (``review_table.MAX_DAYS``) are dropped on each write.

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
before a final one kept live only for its comments; then the never read, then the ones
read longest ago. A change the store already holds as final with every comment fixed has
nothing left to change and is not read again. So when more rows need reading than a few
rounds take, the open changes of the week stay fresh and the rest are read in turn (and
say how old their state is). One round per Bot at a time: a refresh asked for while one
runs is that round (``start`` returns it). Every review Bot is kept fresh, a paused one
too: the person's page shows its changes all the same, and the reads are reads only. The
runtime's loop cancels the rounds when it stops (``cancel_all``: a merge already running
on its thread still writes its result whole).

**Fresh or stale** (``stale_after_s``): a state read longer ago than ``STALE_ROUNDS``
check intervals, or never read, is stale; the table marks it and never offers the change
for approval.

Public: ``load``, ``refresh``, ``start``, ``refreshing``, ``cancel_all``, ``due_bots``, ``interval``,
``stale_after_s``, ``STORE_FILE``, ``MAX_PER_ROUND``, ``AT_ONCE``, ``READ_TIMEOUT_S``,
``STALE_ROUNDS``.
"""
from __future__ import annotations

import asyncio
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


def _due(records: list[dict], kept: dict[str, dict], now: datetime) -> list[tuple[dict, list]]:
    """``(record, comment groups)`` of the rows to read this round, in the order of the
    module docstring (Who reads the source)."""
    from core.bots import review_table
    week = now - timedelta(days=review_table.DAYS)
    out = []
    for r in review_table.latest(records, now, review_table.MAX_DAYS):
        comments = review_table._change_comments(r, records)
        if not review_table.needs_live(r, records, comments):
            continue
        groups = review_table._groups(comments)
        entry = kept.get(str(r.get("key")))
        if review_table.settled_entry(entry, [ref for _of, refs in groups for ref in refs]):
            continue
        out.append((r, groups, entry))

    def order(item: tuple[dict, list, Optional[dict]]) -> tuple:
        record, _groups, entry = item
        at = review_table._when((entry or {}).get("state_at"))
        reviewed = review_table._when(record.get("at"))
        state = (entry or {}).get("state") if isinstance((entry or {}).get("state"), dict) else {}
        final = review_table._recorded(record, records)[0] in review_table.FINAL \
            or state.get("status") in review_table.FINAL
        return (0 if reviewed is not None and reviewed >= week else 1, 1 if final else 0,
                0 if at is None else 1, at.timestamp() if at else 0.0)
    # sorted is stable: among equals, the newest change first
    return [(r, g) for r, g, _e in sorted(out, key=order)[:MAX_PER_ROUND]]


def _slim(details: dict) -> dict:
    return {str(ref): {k: d.get(k) for k in _DETAIL_KEYS} for ref, d in details.items() if isinstance(d, dict)}


def _merge(bot_id: str, got: dict[str, tuple[list[str], dict]], keep: set[str], at: str) -> None:
    """Write what a round read into the store (module docstring). Blocking."""
    from core.bots.store import _write_json
    with _lock:
        kept = load(bot_id)
        for key, (refs, res) in got.items():
            entry = dict(kept.get(key) or {})
            if res.get("state") is not None:
                entry.update(state=res["state"], state_at=at, facts=dict(res.get("facts") or {}))
            if res.get("details") is not None:
                old = entry.get("details") if isinstance(entry.get("details"), dict) else {}
                new = _slim(res["details"])
                # a whole read replaces; a partial one keeps the old state of what it missed
                entry["details"] = new if res.get("whole") else {**old, **new}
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


async def refresh(bot_id: str, *, now: Optional[datetime] = None) -> dict:
    """One round for *bot_id* (module docstring): ``{"read": rows read whole, "failed":
    rows with an error}``. Never raises but for a cancellation or a ledger or store that
    cannot be read or written. A cancellation while it reads writes nothing; once the merge
    has started on its pool thread it still writes the result whole (``cancel_all``)."""
    from core import executors
    from core.bots import ledger, review_table
    now = now or datetime.now(timezone.utc)
    records = await executors.run_in("io", ledger.read_ledger, bot_id)
    kept = await executors.run_in("io", load, bot_id)
    todo = _due(records, kept, now)
    if not todo:
        return {"read": 0, "failed": 0}
    gate = asyncio.Semaphore(AT_ONCE)
    results = await asyncio.gather(*(_one(r, g, gate) for r, g in todo))
    got = {str(r.get("key")): (sorted(ref for _of, refs in g for ref in refs), res)
           for (r, g), res in zip(todo, results)}
    keep = {str(r.get("key")) for r in review_table.latest(records, now, review_table.MAX_DAYS)}
    await executors.run_in("io", _merge, bot_id, got, keep, datetime.now(timezone.utc).isoformat())
    failed = sum(1 for res in results if res.get("error"))
    return {"read": len(results) - failed, "failed": failed}


async def _round(bot_id: str) -> None:
    try:
        await refresh(bot_id)
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 — the next round reads again; the page says how old it is
        logger.warning("bots review live: refresh of %s failed", bot_id, exc_info=True)


def refreshing(bot_id: str) -> bool:
    """Whether a round of *bot_id* runs now."""
    task = _rounds.get(bot_id)
    return task is not None and not task.done()


def start(bot_id: str) -> asyncio.Task:
    """Start a round of *bot_id* now, or return the one running (module docstring). Needs
    a running event loop."""
    task = _rounds.get(bot_id)
    if task is not None and not task.done():
        return task
    task = asyncio.get_running_loop().create_task(_round(bot_id), name=f"bot-review-live:{bot_id}")
    _rounds[bot_id] = task
    task.add_done_callback(lambda t, b=bot_id: _rounds.pop(b, None) if _rounds.get(b) is t else None)
    return task


def cancel_all() -> None:
    """Cancel every round running in this process (the runtime's loop stops), without
    waiting for them. A round cancelled while it reads, or while its merge still waits for
    a pool thread, writes nothing; once the merge has started on its thread (which a
    cancellation cannot stop) it still writes the result, whole and under the lock. The
    next start reads again."""
    for task in list(_rounds.values()):
        task.cancel()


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
