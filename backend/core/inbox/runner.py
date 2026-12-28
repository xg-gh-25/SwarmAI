"""The Inbox runner: pulls each source on its own interval, triages, stores.

Design: ``docs/design/2026-11-20-inbox.md`` §9. One asyncio task in the backend lifespan
(``main.py``), started only when ``should_run(backend_mode, owns_backend_json)``: in
``daemon`` (macOS) and ``subprocess`` (Windows / Linux desktop) mode, by the backend that
owns ``backend.json``. Never on a Hive: it has no access to the person's channels and
should not hold their messages. Not the job scheduler: that wakes hourly, in UTC, and only
in daemon / hive mode.

The loop sleeps until the next source is due (``interval_s`` since its last attempt; a new
row gets ``store.default_interval_s``: 150 s for a conversation source, 900 s for mail,
21,600 s for the feed source; never before the end of a rate-limit backoff), pulls at any
hour, one source at a time, and after a sleep pulls once from the cursor
(no catch-up of missed intervals). The person's refresh and retry pull now
(``pull_now``), under the same lock.

One pull of a source:

1. ``whoami`` and ``can_send``, then ``find_sent`` for each ``unknown`` send of the source
   (``send.reconcile_unknown``, before the pull, so a pull that takes its whole budget never
   leaves an unknown send unsettled).
2. ``pull(cursor)``.
3. The open items an older version stored are sorted once by today's rules
   (``groups.resort``). Then each message: the person's own (``Identity.is_me``) is never
   stored; it closes what it answers by rule (``follow_up.answered_by``: the items of its
   thread that wait on them, received at or before it; the rest of a 1:1 DM is step 7's), after a
   ``replied`` owner-feedback row is written for each open item it answers
   (``core.inbox.feedback``), and goes, in memory only, to the Bots' open loops
   (``core.inbox.open_loops.hand_off``, with the others' messages of a conversation
   source, without their text). A message of the product's own Slack delivery bot (an
   author in the source's ``store.delivery_bot_ids``: the Inbox Bot's notices pulled back
   from the person's DM with it) is stored as SKIP, triaged, with no triage candidate, so
   no model answer can raise it, and is not handed to the open loops. Any other
   gets ``triage.rule_lane`` and is stored (one row per ``(source_id, external_id)``); new
   items and items an earlier batch did not cover go to ``triage.triage`` in batches, each
   candidate id being the item's row id. The answer's lane is applied, never below the
   rule's floor and never to PROPOSED (only ``inbox submit`` makes those).
   A message said in a group without naming the person is stored as SKIP, triaged, with no
   candidate: ``groups.update`` keeps one entry a group, after step 7. One whose mention only a
   later search shows becomes an item then (``db.inbox_raise_mention``).
4. Health: ``SourceAuthError`` -> ``auth_failed`` with its ``fix`` (Needs You shows it),
   any other error -> ``error``; neither is retried before the next interval. An ``error``
   of an ``mcp:<server>`` source that most likely means an expired sign-in (an
   ``McpTimeout``, or an auth-like text: ``common.signin_like``) keeps in ``fix`` the line
   ``common.likely_signin_fix`` reads from that server's MCP configuration (on the Inbox
   pool); any other ``error`` has an empty ``fix``. Each ``error`` also adds to the source's
   failing streak (``failing_s``: the time covered by consecutive failed pulls,
   ``health.streak_seconds``; any other outcome resets it); a conversation source whose
   streak passes ``health.stall_threshold_s`` is stalled and reaches Needs You. An error
   with no message keeps its class and code (``health.describe_error``). A source
   that pulls but cannot send is ``read_only``, with its ``status_detail()`` kept in the
   ``fix`` column (the channel row shows why).
5. Rate limits: a pull the backend rate-limited (``common.RateLimited``, raised, or left on
   the source as ``rate_limited`` by a pull that ended early with what it had) never sets
   ``error`` or ``auth_failed`` (a rate limit is not the person's to fix; an earlier ``error``
   ends, since the backend answered) and starts a backoff: the next
   pull of that source waits at least the Retry-After seconds, or, without one,
   ``BACKOFF_BASE_S`` doubling with each rate limit in a row up to ``BACKOFF_CAP_S``
   (``backoff_delay``). A pull without a rate limit ends it. The backoff lives in this
   process (``_backoff``): a restart forgets it and costs at most one more rate-limited call.
   The person's refresh (``pull_now``) pulls anyway.
6. Time: every call of one pull (``whoami``, ``can_send``, ``send.reconcile_unknown``, the
   pull) runs inside one ``common.operation_budget`` of the source's ``store.pull_budget_s``,
   so a server that hangs fails the pull at the budget's end (an ``error``, with the sign-in
   fix above) and the pull lock is never held past it. A pull that ended at its budget with
   what it had (``budget_cut`` on the source) keeps what it read and records
   ``BUDGET_CUT_NOTE`` as its ``last_error``; its health stands the first time, and the
   second pull in a row cut that way is an ``error`` (with the fix and the failing streak
   above): a call that hangs on every pull is a failure the person sees.

7. Follow-up (the Inbox Bot's own sources, ``core.inbox.owners``; then the automatic replies are
   woken, ``core.inbox.auto_reply.engine``, a task of their own), once the pull's cursor and
   health are stored: the open items are followed (``follow_up.run``: answered elsewhere, by a
   reaction, or moved on), its reads in what the pull left of the source's budget; then the
   groups' entries (``groups.update``). Neither can fail the pull, change the source's health or
   put off its next pull.

Triage floors: a direct message or mention whose author the person replied to on the same
source in the last ``triage.HISTORY_DAYS`` days (an item of theirs closed as replied, or a
send to one) has floor REPLY (``triage.history_floor``), looked up with one store query per
pull before the model is called; it holds only for an answer that says a reply is awaited
(``triage.reply_floor``: AWARE otherwise), and the meta of an item it kept in REPLY gets
``floor_reason`` so the list can say why.

Removing a source (``remove_source``) takes the pull lock, so no pull of it is half-way
when its rows go and none writes items for it afterwards.

Each cycle also writes an ``ignored`` owner-feedback row for every REPLY item left open two
days (``feedback.sweep_ignored``), then dismisses the open items older than
``store.ITEM_TTL_DAYS`` and those of the product's own delivery bot (``store.sweep_items``:
no owner feedback, the person did nothing).

The first pull after 07:00 local each day also writes the trend summary
(``trends.summarize`` over the last 24 h of the feeds' TREND items: the External Signals
Bot's daily pick, ``core.inbox.owners``).

Triage, drafting and the trend summary are async contract functions (``core/inbox/
{triage,trends}.py``); their model calls run off the event loop inside them. The runner's
own blocking work (file reads) runs on the Inbox pool (``store.run_blocking``).

Public: ``should_run``, ``start``, ``stop``, ``wake``, ``pull_now``, ``run_cycle``,
``pull_source``, ``remove_source``, ``next_delay``, ``kick_summary``,
``backoff_delay``, ``backoff_of``.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta
from typing import Optional

from core.inbox import health as source_health
from core.inbox import feedback, follow_up, groups, send, store, triage, trends
from core.inbox.models import Candidate, Lane, Message, SourceCategory, SourceHealth, TriageResult
from core.inbox.owners import INBOX, SIGNALS, owner_of
from core.inbox.sources.base import SourceAuthError
from core.inbox.sources.common import RateLimited, operation_budget

logger = logging.getLogger(__name__)

RUN_MODES = ("daemon", "subprocess")
MAX_SLEEP_S = 900.0   # also how soon a config.yaml feed edit made elsewhere is seen
MIN_SLEEP_S = 5.0
TREND_SUMMARY_HOUR = 7
#: how long "less like this" on a feed item weighs on the daily pick
LESS_LIKE_WINDOW = timedelta(days=60)
LESS_LIKE_ITEMS = 60       # how many of those the pick is told; one press can mark up to 5
TREND_ROWS = 5_000         # a day's feed items: all of them, trends.summarize chooses
SUMMARY_TIMEOUT_S = 300.0
#: the ``last_error`` of a pull that ended at its time budget before every read
BUDGET_CUT_NOTE = "the pull's time budget ran out before every read; the rest is read at the next pull"
REMOVE_WAIT_S = 15.0   # how long a removal waits for a running pull before answering "busy"
BACKOFF_BASE_S = 300.0       # the first rate-limit backoff without Retry-After (2x the 150 s interval)
BACKOFF_CAP_S = 1800.0       # the longest backoff without Retry-After
RETRY_AFTER_CAP_S = 3600.0   # the longest Retry-After honoured as given


_LANE_RANK = {Lane.REPLY: 0, Lane.AWARE: 1, Lane.TREND: 2, Lane.SKIP: 3}

_task: Optional[asyncio.Task] = None
_loop_state: dict = {}
#: source id -> (not before, the delay that set it): the rate-limit backoff of each source
_backoff: dict[str, tuple[datetime, float]] = {}


def should_run(backend_mode: str, owns_backend_json: bool) -> bool:
    """The runner runs in daemon and subprocess mode, by the backend that owns
    backend.json: never on a Hive, never in dev, never twice on one data dir."""
    return backend_mode in RUN_MODES and bool(owns_backend_json)


def _primitives() -> tuple[asyncio.Lock, asyncio.Event]:
    """The pull lock and the wake event of the running loop (a test's loop is new each
    time; one daemon loop in production)."""
    loop = asyncio.get_running_loop()
    if _loop_state.get("loop") is not loop:
        _loop_state.update(loop=loop, lock=asyncio.Lock(), wake=asyncio.Event(), summary=None)
    return _loop_state["lock"], _loop_state["wake"]


def wake() -> None:
    """Re-plan now (a source or the feed configuration changed)."""
    try:
        _primitives()[1].set()
    except RuntimeError:   # no running loop: nothing is sleeping
        pass


# ── schedule ─────────────────────────────────────────────────────────────────

def backoff_delay(previous_s: float, retry_after: Optional[float]) -> float:
    """Seconds to wait after a rate limit: the backend's Retry-After when it sent one (at
    most ``RETRY_AFTER_CAP_S``), else double the previous backoff, from ``BACKOFF_BASE_S``
    up to ``BACKOFF_CAP_S``."""
    if retry_after is not None and retry_after > 0:
        return min(float(retry_after), RETRY_AFTER_CAP_S)
    if previous_s <= 0:
        return BACKOFF_BASE_S
    return min(BACKOFF_CAP_S, max(BACKOFF_BASE_S, previous_s * 2))


def backoff_of(source_id: str) -> Optional[datetime]:
    """When the source's rate-limit backoff ends, None when it has none."""
    entry = _backoff.get(source_id)
    return entry[0] if entry else None


def _start_backoff(source_id: str, retry_after: Optional[float], at: datetime) -> datetime:
    previous = _backoff.get(source_id, (at, 0.0))[1]
    delay = backoff_delay(previous, retry_after)
    until = at + timedelta(seconds=delay)
    _backoff[source_id] = (until, delay)
    return until


def _due_at(row: dict) -> datetime:
    last = store.parse_ts(row.get("last_attempt_at"))
    if last is None:
        due = datetime.min.replace(tzinfo=store.now().tzinfo)
    else:
        due = last + timedelta(seconds=int(row["interval_s"]))
        if row.get("health") == SourceHealth.AUTH_FAILED.value:
            from core.aws_account import signed_in_at
            back = signed_in_at()
            if back is not None and back > last:
                due = back          # the sign-in came back since: read it again now
    until = backoff_of(row["id"]) if row.get("id") else None
    return max(due, until) if until is not None else due


def due_sources(rows: list[dict], at: datetime) -> list[dict]:
    return [r for r in rows if r["enabled"] and _due_at(r) <= at]


def next_delay(rows: list[dict], at: datetime) -> float:
    """Seconds to sleep: until the next due source."""
    enabled = [r for r in rows if r["enabled"]]
    if not enabled:
        return MAX_SLEEP_S
    soonest = min(_due_at(r) for r in enabled)
    return max(MIN_SLEEP_S, min((soonest - at).total_seconds(), MAX_SLEEP_S))


# ── loop ─────────────────────────────────────────────────────────────────────

async def run_forever() -> None:
    try:
        await send.recover_reserved()
    except Exception:  # noqa: BLE001 — pulls still run; the next start recovers again
        logger.exception("inbox runner: recovering interrupted sends failed")
    try:
        rekeyed = await store.rekey_threads()
        if rekeyed:
            logger.info("inbox runner: %d items regrouped by thread", rekeyed)
    except Exception:  # noqa: BLE001 — lists still work, grouped as before
        logger.exception("inbox runner: regrouping items by thread failed")
    while True:
        lock, event = _primitives()
        try:
            await run_cycle()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 — one bad cycle never ends the runner
            logger.exception("inbox runner: cycle failed")
        from database import db
        try:
            rows = await db.inbox_list_sources()
        except Exception as exc:  # noqa: BLE001
            logger.warning("inbox runner: sources unreadable (%s)", type(exc).__name__)
            rows = []
        delay = next_delay(rows, store.now())
        try:
            await asyncio.wait_for(event.wait(), timeout=delay)
        except asyncio.TimeoutError:
            pass
        event.clear()


def start() -> asyncio.Task:
    global _task
    if _task is None or _task.done():
        _task = asyncio.get_running_loop().create_task(run_forever(), name="inbox-runner")
        _task.add_done_callback(_log_end)
        logger.info("Inbox runner started")
    return _task


def _log_end(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        logger.error("inbox runner ended unexpectedly", exc_info=task.exception())


async def stop() -> None:
    """Stop the runner and a trend summary still running (no model call on the person's
    messages outlives the runner)."""
    global _task
    task, _task = _task, None
    summary = _loop_state.pop("summary", None)
    for t in (task, summary):
        if t is not None and not t.done():
            t.cancel()
            try:
                await t
            except asyncio.CancelledError:
                pass
    if task is not None:
        logger.info("Inbox runner stopped")


async def run_cycle(at: Optional[datetime] = None) -> int:
    """Pull every due source, one at a time. Returns how many."""
    from database import db
    at = at or store.now()
    await store.sync_feed_source()
    pulled = 0
    for row in due_sources(await db.inbox_list_sources(), at):
        await _pull_locked(row["id"], at)
        pulled += 1
    if pulled:
        kick_summary()
    # REPLY items left unanswered for two days (core.inbox.feedback): one query a cycle
    await feedback.sweep_ignored()
    # then the one-week window and the product's own notices (store.sweep_items)
    await store.sweep_items()
    return pulled


async def pull_now(source_ids: Optional[list[str]] = None) -> int:
    """The person's refresh / retry: pull now, ignoring the interval."""
    from database import db
    await store.sync_feed_source()
    rows = [r for r in await db.inbox_list_sources() if r["enabled"]]
    if source_ids is not None:
        rows = [r for r in rows if r["id"] in source_ids]
    for row in rows:
        await _pull_locked(row["id"])
    if rows:
        kick_summary()
    return len(rows)


def kick_summary() -> Optional[asyncio.Task]:
    """Start the daily trend summary in the background, unless one is already running.
    It never holds the pull lock: a slow model call delays no pull, and two kicks (a
    refresh during a cycle) write the day's summary once."""
    _primitives()
    running = _loop_state.get("summary")
    if running is not None and not running.done():
        return None
    task = asyncio.get_running_loop().create_task(_summarize_once(), name="inbox-trend-summary")
    _loop_state["summary"] = task
    return task


async def _summarize_once() -> None:
    try:
        # bounds a model call that never returns; a slow one finishes well inside it
        await asyncio.wait_for(maybe_summarize_trends(), SUMMARY_TIMEOUT_S)
    except asyncio.TimeoutError:
        logger.warning("inbox: trend summary gave no answer within %d s", int(SUMMARY_TIMEOUT_S))
    except Exception:  # noqa: BLE001 — tried again after the next pull
        logger.exception("inbox: trend summary failed")


class PullRunning(Exception):
    """A pull holds the lock longer than a removal waits."""


async def remove_source(source_id: str) -> Optional[dict]:
    """Remove a source and everything it pulled, between pulls (``store.delete_source_rows``:
    the counts removed, ``None`` when there is no such source, ``SendInFlight`` while one of
    its sends is reserved). Waits at most ``REMOVE_WAIT_S`` for a running pull, then raises
    ``PullRunning``: the person tries again, nothing is half removed."""
    lock, _ = _primitives()
    try:
        await asyncio.wait_for(lock.acquire(), REMOVE_WAIT_S)
    except asyncio.TimeoutError:
        raise PullRunning(source_id) from None
    try:
        removed = await store.delete_source_rows(source_id)
        if removed is not None:
            _backoff.pop(source_id, None)
        return removed
    finally:
        lock.release()


async def _pull_locked(source_id: str, at: Optional[datetime] = None) -> None:
    from database import db
    lock, _ = _primitives()
    async with lock:
        row = await db.inbox_get_source(source_id)   # read again under the lock
        if row is not None:
            await pull_source(row, at)


def _rate_limit_note(source_id: str, exc: RateLimited, attempt: datetime) -> str:
    until = _start_backoff(source_id, exc.retry_after, attempt)
    logger.info("inbox: source %s rate limited; next pull not before %s", source_id, store.ts(until))
    return f"rate limited; next pull not before {store.ts(until)}"


def _err(exc: BaseException) -> str:
    from channels.egress_redactor import redact_text
    return redact_text(source_health.describe_error(exc))[:500]


async def _error_fix(row: dict, exc: BaseException, error: str) -> str:
    """The ``fix`` kept with an ``error``: for an ``mcp:<server>`` source whose failure most
    likely means an expired sign-in, the renewal line from that server's MCP configuration
    (a file read, on the Inbox pool); '' for any other failure."""
    from core.inbox.sources.common import likely_signin_fix, signin_like
    backend = str(row.get("backend") or "")
    if not backend.startswith("mcp:") or not signin_like(exc, error):
        return ""
    return await store.run_blocking(likely_signin_fix, backend.split(":", 1)[1])


async def pull_source(row: dict, at: Optional[datetime] = None) -> str:
    """One pull of one source; records its health. Returns the health. ``at`` is the
    attempt time the schedule counts the interval from (default: now)."""
    from database import db
    sid = row["id"]
    attempt = at or store.now()
    await db.inbox_update_source(sid, store.ts(store.now()), last_attempt_at=store.ts(attempt))
    category = SourceCategory(row["category"])
    source = None
    try:
        # every call of this pull shares its budget, those before and after the pull too:
        # a server that hangs on the first call fails the pull at the budget's end, never
        # after the hang guard (common.operation_budget)
        with operation_budget(store.pull_budget_s(row)) as budget:
            source = await store.open_source(row)
            me = await source.whoami()
            can_send = category is SourceCategory.CONVERSATION and bool(await source.can_send())
            await send.reconcile_unknown(row, source)
            result = await source.pull(row.get("cursor"))
            await _check_proposed(row, source)
            left = budget.remaining()
        try:
            await groups.resort(row, source)
        except Exception:  # noqa: BLE001 — the pull goes on; sorted at the next one
            logger.warning("inbox: sorting the older items of %s failed", sid, exc_info=True)
        await ingest(row, me, category, list(result.messages))
        health = (SourceHealth.OK if category is SourceCategory.FEED or can_send
                  else SourceHealth.READ_ONLY).value
        detail = store.status_detail_of(source) if health == SourceHealth.READ_ONLY.value else ""
        limited = getattr(source, "rate_limited", None)
        cut = getattr(source, "budget_cut", None)
        note, failing = "", 0.0
        if isinstance(limited, RateLimited):
            note = _rate_limit_note(sid, limited, attempt)
        else:
            _backoff.pop(sid, None)       # a pull without a rate limit ends the backoff
            if cut:
                # the rest is read at the next pull; once, the health stands (the backend
                # answered), twice in a row something hangs on every pull: an error
                note = BUDGET_CUT_NOTE
                if row.get("last_error") == BUDGET_CUT_NOTE:
                    health = SourceHealth.ERROR.value
                    failing = source_health.streak_seconds(row, attempt)
                    reason = cut if isinstance(cut, BaseException) else TimeoutError(note)
                    try:
                        detail = await _error_fix(row, reason, note)
                    except Exception as fix_exc:  # noqa: BLE001 — the error stands without a fix line
                        logger.info("inbox: fix of source %s not worked out (%s)", sid, type(fix_exc).__name__)
                        detail = ""
        stamp = store.ts(store.now())
        await db.inbox_update_source(
            sid, stamp, cursor=result.cursor if result.cursor is not None else row.get("cursor"),
            me=store.identity_to_json(me), can_send=1 if can_send else 0, health=health,
            fix=detail, last_error=note, last_pull_at=stamp, failing_s=failing)
        if category is SourceCategory.CONVERSATION and owner_of(row["kind"]) == INBOX:
            await _follow_up(row, source, me, 0.0 if limited is not None or cut else left)
            from core.inbox.auto_reply import engine as auto_reply
            auto_reply.wake()
        return health
    except RateLimited as exc:
        # not the person's to fix: no Needs You, the next pull waits. The backend answered,
        # so an earlier ``error`` is over; ``auth_failed`` and ``read_only`` stay as they were
        health = row.get("health") or SourceHealth.OK.value
        fields: dict = {"last_error": _rate_limit_note(sid, exc, attempt), "failing_s": 0}
        if health == SourceHealth.ERROR.value:
            health = (SourceHealth.OK if category is SourceCategory.FEED or row.get("can_send")
                      else SourceHealth.READ_ONLY).value
            fields["health"] = health
        await db.inbox_update_source(sid, store.ts(store.now()), **fields)
        return health
    except SourceAuthError as exc:
        logger.warning("inbox: source %s needs sign-in again", sid)
        await db.inbox_update_source(sid, store.ts(store.now()),
                                     health=SourceHealth.AUTH_FAILED.value,
                                     fix=str(exc.fix or "")[:300], last_error=_err(exc), failing_s=0)
        return SourceHealth.AUTH_FAILED.value
    except Exception as exc:  # noqa: BLE001 — retried at the next interval
        error = _err(exc)
        logger.warning("inbox: pull of source %s failed: %s", sid, error)
        # the failure is recorded first: working out its fix can never lose it
        await db.inbox_update_source(sid, store.ts(store.now()), health=SourceHealth.ERROR.value,
                                     fix="", last_error=error,
                                     failing_s=source_health.streak_seconds(row, attempt))
        try:
            fix = await _error_fix(row, exc, error)
        except Exception as fix_exc:  # noqa: BLE001 — the error stands without a fix line
            logger.info("inbox: fix of source %s not worked out (%s)", sid, type(fix_exc).__name__)
            fix = ""
        if fix:
            await db.inbox_update_source(sid, store.ts(store.now()), fix=fix)
        return SourceHealth.ERROR.value
    finally:
        if source is not None:
            try:
                await source.close()
            except Exception:  # noqa: BLE001
                logger.debug("inbox: source close failed", exc_info=True)


async def _follow_up(row: dict, source, me, left: float) -> None:
    """Step 7. *left*: the seconds of the source's budget its pull did not use; with none, what
    is known already still closes items, and no conversation is read."""
    profile = await store.run_blocking(_user_profile)
    try:
        with operation_budget(left):
            done = await follow_up.run(row, source, me, profile=profile)
        if done["closed"] or done["changed"]:
            from core.bots.triggers import check_now
            check_now("inbox")
    except Exception:  # noqa: BLE001 — the pull itself stands; followed up at the next one
        logger.warning("inbox: following up the open items of %s failed", row["id"], exc_info=True)
    try:
        await groups.update(row, profile=profile)
    except Exception:  # noqa: BLE001 — as above
        logger.warning("inbox: the group entries of %s failed", row["id"], exc_info=True)


# ── ingest ───────────────────────────────────────────────────────────────────

def clamp_lane(rule: Lane, floor: Optional[Lane], answer: Lane) -> Lane:
    """The lane an answer may set: never PROPOSED (only submit makes those), never below
    the rule floor (a direct message may go to AWARE, never to SKIP)."""
    if answer not in _LANE_RANK:
        return rule
    if floor is not None and floor in _LANE_RANK and _LANE_RANK[answer] > _LANE_RANK[floor]:
        return floor
    return answer


#: how often the thread of an open proposed reply is looked at again, and how many a pull
PROPOSED_CHECK_EVERY = timedelta(hours=6)
PROPOSED_CHECKS_PER_PULL = 5
#: item id -> when its thread was last looked at (this process)
_proposed_checked: dict[str, datetime] = {}


async def _check_proposed(row: dict, source) -> int:
    """Withdraw the proposed replies of *row* whose thread was closed meanwhile (an optional
    ``thread_state(ref)`` of the source says so): nobody reads an answer there any more, and
    the person should not decide about it. The item is dismissed with meta
    ``thread_closed``, no owner feedback; one with no title gets its thread's. A thread that
    cannot be read is looked at again later. Returns how many were withdrawn."""
    from database import db
    look = getattr(source, "thread_state", None)
    if not callable(look):
        return 0
    now, withdrawn, looked = store.now(), 0, 0
    items = await db.inbox_open_proposed(row["id"])
    for gone in set(_proposed_checked) - {i["id"] for i in items}:
        _proposed_checked.pop(gone, None)
    for item in items:
        last = _proposed_checked.get(item["id"])
        if last is not None and now - last < PROPOSED_CHECK_EVERY:
            continue
        if looked >= PROPOSED_CHECKS_PER_PULL:
            break
        looked += 1
        _proposed_checked[item["id"]] = now
        try:
            state = await look(store.ref_from_json(item["thread_ref"]))
        except (SourceAuthError, RateLimited):
            raise
        except Exception as exc:  # noqa: BLE001 — looked at again later
            logger.info("inbox: the thread of a proposed reply could not be read (%s)", type(exc).__name__)
            continue
        if state is None:
            continue
        if state.get("closed"):
            meta = {**json.loads(item["meta"] or "{}"), "thread_closed": store.ts(now)}
            withdrawn += bool(await db.inbox_update_item(
                item["id"], store.ts(now), expect_state="open", state="dismissed",
                meta=json.dumps(meta, ensure_ascii=False)))
        elif not item["title"] and state.get("title"):
            await db.inbox_update_item(item["id"], store.ts(now), title=str(state["title"])[:500])
    if withdrawn:
        logger.info("inbox: %d proposed repl(ies) withdrawn, their threads are closed", withdrawn)
    return withdrawn


async def ingest(row: dict, me, category: SourceCategory, messages: list[Message]) -> dict:
    """Store and triage one pull's messages. Returns counts for the log and tests."""
    from database import db
    sid = row["id"]
    quiet = store.quiet_senders(row)
    product = store.delivery_bot_ids(row)
    own: list[Message] = []
    kept: list[tuple[Message, Lane, Optional[Lane]]] = []
    notices: list[Message] = []
    for msg in sorted(messages, key=lambda m: m.received_at):
        if me.is_me(msg.author_id):
            own.append(msg)
            continue
        if (msg.author_id or "").strip().lower() in product:
            notices.append(msg)      # the product's own notice: SKIP, never a candidate
            continue
        verdict = triage.rule_lane(msg, me, category, quiet)
        if verdict is None:          # the rules say it is the person's own
            own.append(msg)
            continue
        kept.append((msg, verdict.lane, verdict.floor))
    stored = await db.inbox_insert_items(
        [store.message_to_item_row(sid, m, lane, floor, triaged=floor is Lane.SKIP) for m, lane, floor in kept]
        + [store.message_to_item_row(sid, m, Lane.SKIP, None, triaged=True, product_notice=True)
           for m in notices])
    candidates: list[Candidate] = []
    seen: set[str] = set()
    by_thread: dict[str, list[Message]] = {}
    for msg, lane, floor in kept:
        item_id, inserted = stored[msg.external_id]
        if not inserted and msg.is_group and msg.mentions_me:
            inserted = await db.inbox_raise_mention(
                item_id, store.ts(store.now()), store.message_to_item_row(sid, msg, lane, floor))
        context = tuple(by_thread.get(msg.thread.key(), [])[-3:])
        by_thread.setdefault(msg.thread.key(), []).append(msg)
        if floor is Lane.SKIP:
            continue        # the rules are sure (triage.BUILD_REASONS): no model call
        if inserted and item_id not in seen:
            seen.add(item_id)
            candidates.append(Candidate(id=item_id, source_kind=msg.thread.source_kind,
                                        message=msg, rule_lane=lane, floor=floor,
                                        thread_context=context))
    for left in await db.inbox_untriaged_items(sid):
        if left["id"] in seen or (left.get("author_id") or "").strip().lower() in product:
            continue
        seen.add(left["id"])
        candidates.append(Candidate(
            id=left["id"], source_kind=left["source_kind"], message=store.item_message(left),
            rule_lane=Lane(left["rule_lane"]),
            floor=Lane(left["floor"]) if left["floor"] else None))
    # the person's own messages close what they answer (core.inbox.follow_up): items that wait
    # on them at once (by rule an ask, now answered); an item of another lane no triage
    # answer covers yet is marked answered, so an answer raising it to REPLY (now or at a
    # later pull) closes it instead of making an already answered item owed again
    closed = 0
    for msg in own:
        closed += await follow_up.answered_by(sid, msg)
    # the Bots' open loops (core.inbox.open_loops; design 2026-11-27-bots §8.2 C): the
    # person's own messages with their text, in memory only, the others' without it
    handed = 0
    for_inbox = owner_of(row["kind"]) == INBOX      # the Inbox Bot reads its own sources only
    if category is SourceCategory.CONVERSATION and for_inbox and (own or kept):
        from core.inbox.open_loops import hand_off
        handed = await hand_off(sid, me, own, [m for m, _l, _f in kept])
    elif category is SourceCategory.CONVERSATION and kept:
        # another Bot's source: only that someone wrote, so a loop kept from before the
        # sources were split still closes when it is answered; it opens none
        from core.inbox.open_loops import hand_off
        await hand_off(sid, me, [], [m for m, _l, _f in kept])
    triaged = await _triage(sid, candidates, quiet) if candidates else 0
    new_items = sum(1 for _i, ins in stored.values() if ins)
    if for_inbox and (new_items or closed or triaged or handed):
        # new items, items the person answered, or items a triage answer moved (an item a
        # failed triage left behind is triaged at a later pull): the Bots on the Inbox are
        # checked now (core.bots.triggers.check_now), a hint only. What wakes a Bot is what
        # is past its own cursor, so an item no wake finished wakes it at a later check
        # whether or not this hint ran. Returns at once, the check runs in its own task
        from core.bots.triggers import check_now
        check_now("inbox")
    return {"stored": new_items, "closed": closed, "triaged": triaged, "own": len(own)}


async def _context(source_id: str) -> triage.TriageContext:
    from database import db
    profile = await store.run_blocking(_user_profile)
    examples = []
    for fb in await db.inbox_recent_feedback(source_id):
        # only a relane says "this was not a reply": a dismiss (handled elsewhere) means the
        # person did answer, outside the Inbox, and teaches nothing about the lane
        if fb["action"] != "relane" or not fb["from_lane"] or not fb["to_lane"]:
            continue
        change = f"{fb['from_lane']} -> {fb['to_lane']}"
        item = await db.inbox_get_item(fb["item_id"]) or {}
        what = item.get("title") or " ".join(str(item.get("excerpt") or "").split())[:80]
        who = item.get("author_id") or item.get("author") or ""
        examples.append(f"{change}: from {who[:80]}: {what[:120]}")
    return triage.TriageContext(user_profile=profile, examples=tuple(examples))


_LANGUAGES = {"zh": "Chinese (简体中文)", "en": "English"}


def _app_language() -> str:
    try:
        from core.app_config_manager import AppConfigManager
        return _LANGUAGES.get(str(AppConfigManager.instance().get("ui_language") or ""), "")
    except Exception as exc:  # noqa: BLE001 — no setting: the profile's language
        logger.debug("inbox: ui_language unreadable (%s)", type(exc).__name__)
        return ""


def _user_profile() -> str:
    """The person's profile (USER.md) as triage and trend context, after the language
    they use the app in when the app has said it (``ui_language``): the Inbox's own
    sentences (the reason line, trend titles) are written in that language. Measured: a
    profile written in English made every reason English for a person using the app in
    Chinese. Blocking: a file read."""
    language = _app_language()
    head = f"App language: {language}\n\n" if language else ""
    try:
        from core.project_registry import get_swarmws
        path = get_swarmws() / ".context" / "USER.md"
        return head + (path.read_text(encoding="utf-8")[:3000] if path.is_file() else "")
    except Exception as exc:  # noqa: BLE001 — no profile: triage without it
        logger.debug("inbox: USER.md unreadable (%s)", type(exc).__name__)
        return head


async def _triage(source_id: str, candidates: list[Candidate],
                  quiet: frozenset[str] = frozenset()) -> int:
    from database import db
    context = await _context(source_id)
    candidates, raised = await _history_floor(source_id, candidates)
    done = 0
    # one batch per model call, applied as it comes back: a backlog is never all-or-nothing
    for i in range(0, len(candidates), triage.MAX_BATCH):
        batch = candidates[i:i + triage.MAX_BATCH]
        try:
            results = await triage.triage(batch, context)
        except Exception as exc:  # noqa: BLE001 — TriageRejected or a model error: next pull
            logger.info("inbox: triage batch of %d not applied (%s)", len(batch),
                        type(exc).__name__)
            continue
        if not _covers_exactly(batch, results):
            logger.info("inbox: triage answer does not cover the batch exactly; not applied")
            continue
        by_id = {c.id: c for c in batch}
        stamp = store.ts(store.now())
        for res in results:
            cand = by_id[res.id]
            # a floor of REPLY holds only for an answer that says a reply is awaited
            floor = triage.reply_floor(cand.floor, res.reply_expected)
            lane = clamp_lane(cand.rule_lane, floor, res.lane)
            if lane is Lane.REPLY and (cand.message.author_id or "").strip().lower() in quiet:
                lane = Lane.AWARE        # the person said this sender never waits on a reply
            fields: dict = {"lane": lane.value, "priority": max(0, min(3, int(res.priority))),
                            "reason": str(res.reason or "")[:300], "triaged_at": stamp}
            item = await db.inbox_get_item(res.id)
            if item is not None:
                meta = json.loads(item.get("meta") or "{}")
                meta["needs_action"] = bool(res.needs_action) and lane is not Lane.REPLY
                meta["due"] = str(res.due or "")
                if res.id in raised and lane is Lane.REPLY:
                    meta["floor_reason"] = triage.FLOOR_REPLIED_RECENTLY
                else:
                    meta.pop("floor_reason", None)
                fields["meta"] = json.dumps(meta, ensure_ascii=False)
            await db.inbox_update_item(res.id, stamp, **fields)
            await db.inbox_close_if_answered(res.id, stamp)
            done += 1
    return done


async def _history_floor(source_id: str, candidates: list[Candidate]) -> tuple[list[Candidate], set[str]]:
    """``triage.history_floor`` over the authors the person replied to on this source in the
    last ``triage.HISTORY_DAYS`` days: one store query for the whole pull, before any model
    call. A failing query leaves the floors as the rules set them."""
    from database import db
    authors = [c.message.author_id for c in candidates
               if c.rule_lane is Lane.REPLY and (c.message.is_direct or c.message.mentions_me)]
    if not authors:
        return candidates, set()
    since = store.ts(store.now() - timedelta(days=triage.HISTORY_DAYS))
    try:
        replied = await db.inbox_replied_authors(source_id, authors, since)
    except Exception as exc:  # noqa: BLE001 — triage still runs, with the rules' floors
        logger.warning("inbox: reply history of source %s unreadable (%s)", source_id, type(exc).__name__)
        return candidates, set()
    return triage.history_floor(candidates, replied)


def _covers_exactly(batch: list[Candidate], results: list[TriageResult]) -> bool:
    ids = [r.id for r in results]
    return len(ids) == len(set(ids)) and set(ids) == {c.id for c in batch}


# ── trend summary ────────────────────────────────────────────────────────────

async def maybe_summarize_trends() -> bool:
    """The first pull after 07:00 local each day writes the day's trend summary."""
    from database import db
    local = datetime.now().astimezone()
    if local.hour < TREND_SUMMARY_HOUR:
        return False
    day = local.date().isoformat()
    latest = await db.inbox_latest_trend_summary()
    if latest and latest["day"] == day:
        return False
    rows = await db.inbox_items_since(Lane.TREND.value,
                                      store.ts(store.now() - timedelta(hours=24)), TREND_ROWS, owner=SIGNALS)
    if not rows:
        return False
    try:
        less = await db.inbox_less_like(store.ts(store.now() - LESS_LIKE_WINDOW), LESS_LIKE_ITEMS)
        points = await trends.summarize(
            [store.item_message(r) for r in rows], await store.run_blocking(_user_profile),
            less=[f"{r['source_kind'].partition(':')[2]}: {r['title'] or r['excerpt'][:120]}" for r in less])
    except NotImplementedError:
        return False
    except Exception as exc:  # noqa: BLE001 — tried again at the next pull
        logger.info("inbox: trend summary failed (%s)", type(exc).__name__)
        return False
    # external ids are unique per source only: a source links to an item only when
    # exactly one trend item has its id
    by_ext: dict[str, list[dict]] = {}
    for r in rows:
        by_ext.setdefault(r["external_id"], []).append(r)
    out = []
    for p in points:
        sources = []
        for s in p.sources:
            matches = by_ext.get(s.external_id) or []
            item = matches[0] if len(matches) == 1 else None
            sources.append({"title": s.title, "source_label": s.source_label,
                            "item_id": item["id"] if item else None, "url": item["url"] if item else ""})
        # the first source is also the point's own item: how a point was stored before it
        # could have several
        out.append({"title": p.title, "why": p.why, **{k: sources[0][k] for k in ("source_label", "item_id", "url")},
                    "sources": sources})
    await db.inbox_put_trend_summary({"id": store.new_id("ts"), "day": day,
                                      "generated_at": store.ts(store.now()),
                                      "points": json.dumps(out, ensure_ascii=False)})
    return True
