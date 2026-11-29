"""One wake of a Bot (design §4): status, pre-check, reader → research → executor.

``wake(bot_id, trigger)`` never raises. In order:

1. **Status** (``bot_status``): a Bot whose definition has problems, whose
   ``runtime.home`` is not ``local`` (§7: it does not start, and its page says why),
   that has no policy, no goal or no accepted SOP is ``not_started``; one the person
   paused is ``paused``; one whose last ``ledger.FAILURE_STREAK`` wakes since the
   person's last resume failed is ``failing``. None of them wakes (a failing Bot would
   read the same threads again on every trigger), and none writes the ledger.
2. **Pre-check, no model call**: the threads each input has new since its saved cursor
   (``inputs.InputAdapter.pending``), the Bot's open items that are due (open loops
   aside), the thread activity queued for its open loops (``loops.pending``), the loops
   due a reminder (``loops.reminders_due``), and its accepted measures. Nothing new and
   no measure changed: one ``quiet`` ledger record and the wake ends, without any model
   call (so the usage ledger gets no row). Only a measure changed: a ``done`` record
   with the values, still no model call.
2b. **Open loops** (``core.bots.loops``): the queued activity read and turned into loop
   changes (``executor.run_loop_activity``: one tool-less reader call per thread with
   the person's own messages), then each due loop's one reminder of the day
   (``executor.remind_loops``). A wake with only loop work ends here: no research
   (``quiet`` when it changed nothing: a read or reminder that failed and is tried again
   is no change; a thread given up on after ``loops.READ_ATTEMPTS`` is). A reader failure on a thread never fails the
   wake. Research of an external group sees only the loops of its own threads.
3. **Reader** (``core.bots.reader``): one tool-less structured call per thread.
4. **Research** (``core.bots.research``): one sealed read-only session per group of
   threads sharing the same allowed Brains and recipient class, with the executor's
   recall and the personal facts the policy lists (never for an external or public
   thread).
5. **Executor** (``core.bots.executor``): every proposed action decided by the policy;
   then one ``wake`` ledger record with the facts, every context unit, the actions, the
   measures and, when the wake did not fail, the new input cursors.

Any failure ends the wake as ``failed`` with the reason and what the research context
held so far; the cursors are not saved, so the next wake sees the same threads. Failed
wakes in a row make the Bot ``failing`` (``ledger.FAILURE_STREAK``): it stops waking until
the person resumes it, and shows one BLOCKING Needs You item
(``attention_authority._collect_bots``).

Public: ``Status``, ``bot_status``, ``wake``, ``NOT_STARTED``, ``PAUSED``, ``FAILING``,
``IDLE``.
"""
from __future__ import annotations

import logging
import secrets
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from core.bots import ledger, loops
from core.bots.definition import BotDefinition, load_bot, runtime_refusal

logger = logging.getLogger(__name__)

NOT_STARTED = "not_started"
PAUSED = "paused"
FAILING = "failing"
IDLE = "idle"


@dataclass(frozen=True)
class Status:
    state: str
    reason: str = ""


def _workspace() -> Path:
    from config import get_swarmws
    return Path(get_swarmws())


def bot_status(workspace: Path, bot_id: str, definition: Optional[BotDefinition] = None,
               summary: Optional[dict] = None) -> Status:
    """The Bot's status (module docstring). Blocking (file reads)."""
    from core.bots import store
    defn = definition or load_bot(workspace, bot_id)
    if defn.problems:
        return Status(NOT_STARTED, "its definition has problems: " + "; ".join(defn.problems))
    refusal = runtime_refusal(defn.runtime_home)
    if refusal:
        return Status(NOT_STARTED, refusal)
    if store.get_policy(bot_id) is None:
        return Status(NOT_STARTED, "it has no policy yet: set one on this page")
    if store.get_goal(bot_id) is None:
        return Status(NOT_STARTED, "it has no goal yet: write it in your words on this page")
    if not (store.get_accepted(bot_id).get("sop") or {}).get("text"):
        return Status(NOT_STARTED, "its SOP is not accepted yet")
    if store.is_paused(bot_id):
        return Status(PAUSED, "you paused it")
    streak = (summary if summary is not None else ledger.summary_for(bot_id))["failure_streak"]
    if streak >= ledger.FAILURE_STREAK:
        return Status(FAILING, f"its last {streak} wakes failed: it waits until you resume it")
    return Status(IDLE)


def _load(workspace: Path, bot_id: str) -> tuple:
    """(definition, status, ledger summary, policy, goal words, accepted, ledger records).
    Blocking."""
    from core.bots import store
    defn = load_bot(workspace, bot_id)
    records = ledger.read_ledger(bot_id)
    summary = ledger.summary(bot_id, records, since=store.resumed_at(bot_id))
    return (defn, bot_status(workspace, bot_id, defn, summary), summary,
            store.get_policy(bot_id), (store.get_goal(bot_id) or {}).get("said", ""),
            store.get_accepted(bot_id), records)


def _due(items: list[dict], today: date) -> list[dict]:
    """The tracked items that are due; open loops are reminded by ``loops`` instead, so a
    due loop never starts research on every wake."""
    return [i for i in items if not i.get("loop") and isinstance(i.get("due"), str) and i["due"]
            and i["due"] <= today.isoformat()]


async def wake(bot_id: str, trigger: dict, *, workspace: Optional[Path] = None,
               today: Optional[date] = None, now: Optional[datetime] = None) -> str:
    """Run one wake; returns its outcome (``quiet`` / ``done`` / ``failed``) or the
    status that kept it from waking. *now* (aware, local) and *today* default to the
    clock. Never raises."""
    try:
        now = now or datetime.now().astimezone()
        return await _wake(bot_id, trigger, workspace or _workspace(), today or now.date(), now)
    except Exception:  # noqa: BLE001 — a wake never takes its caller down
        logger.warning("bots: wake of %s failed outside its steps", bot_id, exc_info=True)
        return "failed"


async def _wake(bot_id: str, trigger: dict, workspace: Path, today: date, now: datetime) -> str:
    from core import executors
    from core.bots import executor, research, store
    from core.bots.inputs import adapter_for
    from core.bots.policy import OWNER_ONLY
    from core.bots.reader import read_thread

    defn, status, summary, policy, goal, accepted, records = await executors.run_in(
        "bots", _load, workspace, bot_id)
    if status.state in (NOT_STARTED, PAUSED, FAILING) or policy is None:
        logger.info("bots: %s not woken (%s: %s)", bot_id, status.state, status.reason)
        return status.state
    wake_id = secrets.token_hex(6)
    base = {"wake": wake_id, "trigger": dict(trigger)}

    # ① pre-check: no model call
    threads, cursors = [], {}
    for kind in defn.inputs:
        adapter = adapter_for(kind)
        if adapter is None:
            continue
        found, cursor = await adapter.pending(bot_id, summary["cursors"].get(kind))
        threads.extend(found)
        cursors[kind] = cursor
    due = _due(summary["open_items"], today)
    # someone else's message matters only in a thread a waiting loop is about
    activity, unread = loops.relevant(loops.pending(bot_id, defn.inputs), summary["open_items"])
    loops.mark_done(bot_id, unread)
    reminders = loops.reminders_due(records, summary["open_items"], now)
    measures, measure_notes = await executors.run_in("bots", executor.run_measures, workspace,
                                                     defn, accepted)
    changed = bool(measures) and measures != summary["last_measures"]
    if not threads and not due and not activity and not reminders:
        outcome = "done" if changed else "quiet"
        executor.record(bot_id, "wake", **base, outcome=outcome,
                        reason="measures changed" if changed else "nothing new",
                        measures=measures, measure_notes=measure_notes, cursors=cursors)
        return outcome

    by_id = {t.id: t for t in threads}
    ctx = executor.WakeContext(bot_id=bot_id, definition=defn, policy=policy,
                               workspace=workspace, wake_id=wake_id, today=today,
                               threads=by_id, open_items=summary["open_items"])
    context: dict[str, list] = {"units": [], "personal": [], "cognition": [], "reads": [],
                                "sessions": []}
    thread_rows = [{"thread": t.id, "input": t.input, "external": t.external} for t in threads]
    loop_rows: list[dict] = []

    def failed(reason: str) -> str:
        executor.record(bot_id, "wake", **base, outcome="failed", reason=reason[:300],
                        threads=thread_rows, facts=ctx.facts, context=context, loops=loop_rows,
                        measures=measures, measure_notes=measure_notes)
        return "failed"

    # ②b open loops: the queued activity, then the reminders due (no research). A reader
    # failure here never fails the wake: the thread stays queued (loops.READ_ATTEMPTS)
    if activity:
        loop_rows.extend(await executor.run_loop_activity(ctx, activity, records,
                                                          tz=now.tzinfo))
        reminders = loops.reminders_due(records, ctx.open_items, now)
    loop_rows.extend(await executor.remind_loops(ctx, reminders, now))
    if not threads and not due:
        # a read or reminder that failed (and is tried again) is not a change: such a
        # wake is quiet; a thread given up on is one (the person sees it on the page)
        changes = loops.changed(loop_rows)
        not_done = len(loop_rows) - len(changes)
        outcome = "done" if changes or changed else "quiet"
        reason = (f"{len(changes)} open-loop change(s)" if changes else
                  "measures changed" if changed else "no open-loop change")
        if not_done:
            reason += f"; {not_done} not done"
        executor.record(bot_id, "wake", **base, outcome=outcome, reason=reason,
                        loops=loop_rows, measures=measures, measure_notes=measure_notes,
                        cursors=cursors)
        return outcome

    # ② reader
    catalog = await executors.run_in("bots", research.brain_catalog, workspace)
    for t in threads:
        try:
            ctx.facts[t.id] = await read_thread(t, catalog)
        except Exception as exc:  # noqa: BLE001 — recorded; the streak counts it
            logger.warning("bots: %s reader failed on %s", bot_id, t.id, exc_info=True)
            return failed(f"reading a thread failed ({type(exc).__name__})")

    # ③ research, one sealed session per group
    snapshot = await executors.run_in("bots", store.all_visibility)

    def visibility(brain: str) -> str:
        return snapshot.get(brain, OWNER_ONLY)

    groups = research.groups_for(threads, ctx.facts, policy, visibility) if threads else \
        [research.Group(brains=(), external=False)]

    def open_for(group) -> list[dict]:
        """What research of *group* sees it keeps track of: an open loop of a thread
        outside an external group stays out of it (a private promise never reaches a
        draft to an outsider)."""
        ids = {t.id for t in group.threads}
        return [i for i in ctx.open_items
                if not i.get("loop") or not group.external or i.get("thread") in ids]
    proposals: list[tuple[dict, dict]] = []
    sop = str((accepted.get("sop") or {}).get("text") or "")
    for index, group in enumerate(groups):
        personal, personal_threads = [], []
        if policy.personal:
            for t in group.threads:
                if t.external:
                    continue    # the person's own facts never go toward an outsider
                adapter = adapter_for(t.input)
                if adapter is None:
                    continue
                for fact in await adapter.personal_facts(t, tuple(policy.personal)):
                    if fact.kind in policy.personal:
                        personal.append(fact)
                        personal_threads.append(t.id)
        try:
            result = await research.run_research(
                bot_id=bot_id, bot_name=defn.name, keeps=defn.keeps, goal=goal, sop=sop,
                group=group, facts=ctx.facts, personal=personal,
                personal_threads=personal_threads, open_items=open_for(group),
                workspace=workspace, visibility=visibility, today=today, group_index=index)
        except research.ResearchFailed as exc:
            for key in context:
                context[key].extend(exc.context.get(key) or [])
            return failed(f"research failed: {exc.why}")
        for key in context:
            context[key].extend(result.context.get(key) or [])
        group_ids = {t.id for t in group.threads}
        for note in result.notes:
            if note.get("thread") in group_ids:
                ctx.notes.setdefault(note["thread"], []).append(note)
        record = {"units": result.context.get("units") or []}
        for action in result.actions:
            if action.get("thread") is not None and action["thread"] not in group_ids:
                # an action on a thread of another group: decided against no context of
                # its own, so it is refused as a thread the research was not shown
                action = {**action, "thread": f"(not in this research) {action['thread']}"}
            proposals.append((action, record))

    # ⑤ executor
    rows = await executor.execute_actions(ctx, proposals)
    executor.record(bot_id, "wake", **base, outcome="done",
                    reason=f"{len(threads)} thread(s), {len(due)} due item(s)",
                    threads=thread_rows, facts=ctx.facts, brains=sorted({b for g in groups for b in g.brains}),
                    context=context, notes=sum(len(v) for v in ctx.notes.values()),
                    actions=rows, loops=loop_rows, measures=measures, measure_notes=measure_notes,
                    cursors=cursors)
    return "done"
