"""One wake of a Bot (design §4): status, pre-check, reader → research → executor.

``wake(bot_id, trigger)`` never raises. In order:

1. **Status** (``bot_status``): a draft the person has not enabled (``core.bots.drafts``),
   a Bot whose definition has problems, that has no
   policy, no goal or no accepted SOP, or whose home cannot meet its needs (or was not
   checked yet: ``core.bots.runtime.home_status``; its page names what is missing) is
   ``not_started``; one whose policy, goal or acceptance holds what the Bots page did not
   write (``core.bots.record_hashes``) is ``changed`` until the person confirms it (a
   wake reads those records before they are checked); one the person paused is
   ``paused``; one whose last
   ``ledger.FAILURE_STREAK`` wakes since the person's last resume failed is ``failing``.
   None of them wakes (a failing Bot would read the same threads again on every
   trigger), and none writes the ledger. A Bot whose home is another machine is not
   woken here (``ELSEWHERE``): it wakes there (core/bots/hosted) and this machine appends
   what it did (core/bots/hosting).
2. **Pre-check, no model call**: the threads each input has new since its saved cursor
   (``inputs.InputAdapter.pending``), the Bot's open items that are due (open loops
   aside), the thread activity queued for its open loops (``loops.pending``), the loops
   due a reminder (``loops.reminders_due``), and its accepted measures. Nothing new and
   no measure changed: one ``quiet`` ledger record and the wake ends, without any model
   call (so the usage ledger gets no row). Only the inputs the person accepted are read
   (``inputs.accepted_inputs``; any other is named in the record). A structured input's
   threads (the calendar's, ``inputs.is_structured``) are recorded as ``events`` (the id
   and a hash of the facts, never a title) and never reach the reader, research or the
   executor; when they are all that is new, the wake is ``done`` with no model call. Only a measure changed
   or a digest is due: a ``done`` record (with the message,
   ``executor.send_wake_message``), still no model call. The digest (``_digest``): on a
   timer wake, what needs the person today (``InputAdapter.must_handle`` of every input,
   merged by ``DigestItem.rank``, the first ``DIGEST_ITEMS``); after the day's digest
   went out, the same list again when a thread joined it or one left it (a structured
   input's item leaving by itself, a meeting that started, does not count). The inputs' own measures (``InputAdapter.measures``) are
   taken with the accepted ones.
   The permission ladder's proposals (``executor.review_reply_classes``, design §6.3,
   B5) are taken here too, from the input's records, without a model: a proposal written
   makes the wake ``done``.
2b. **Open loops** (``core.bots.loops``): the queued activity read and turned into loop
   changes (``executor.run_loop_activity``: one tool-less reader call per thread with
   the person's own messages), then each due loop's one reminder of the day, planned
   (``executor.remind_loops``) as lines of the wake's one message and settled after it
   (``executor.settle_reminders``: the ``remind`` records follow the message's real
   outcome, so a reminder whose message did not go out is tried again that day). A wake
   with only loop work ends here, with its message (the reminders, and the day's digest
   when one is due): no research (``quiet`` when it changed nothing: a read or reminder
   that failed and is tried again is no change; a thread given up on after
   ``loops.READ_ATTEMPTS`` is). A reader failure on a thread never fails the
   wake. Research of an external group sees only the loops of its own threads.
3. **Reader** (``core.bots.reader``): one tool-less structured call per thread. The
   input's own facts are kept next to the reader's (``facts.input``), and a thread the
   input says waits on a reply keeps ``needs_reply`` whatever the reader answered. A
   Brain whose ``intake.aliases`` names something in the thread is added to its
   ``projects`` (``research.alias_matches``), next to the reader's choice. Threads of the
   people and projects the person watches (``store.get_watch``) go into the wake's message.
   A thread the Bot replied to automatically whose counterpart's later message reads as a
   ``correction`` demotes that reply's class at once (``executor.demote_on_corrections``).
4. **Research** (``core.bots.research``): one sealed read-only session per group of
   threads sharing the same allowed Brains and recipient class, with the executor's
   recall and the personal facts the policy lists (never for an external or public
   thread). With ``runtime.delegate.research`` (this machine only), a group's research
   is first sent to those places through Swarm Out (``core.bots.delegate``: only the
   facts and the internal-ok Brains travel); one that no place takes runs here, and the
   wake's record says so (``research_at``).
5. **Executor** (``core.bots.executor``): every proposed action decided by the policy;
   then one ``wake`` ledger record with the facts, every context unit, the actions, the
   measures and the new input cursors.

Where each wake ran and where each group's research ran is on its record (``ran_at``,
``research_at``), for the Bot page. A wake reads its state through a loader: this
machine's protected store and ledger (``_load``), or a hosted Bot's package and outbox
(``core.bots.hosted.load_state``, with ``hosted=True``). Both run every step above,
open loops included; a hosted wake writes its records (``open``, ``close``, ``remind``,
``wake``, ``escalation``) to its outbox, runs no measure script, delegates nothing and
runs no step of the permission ladder (its evidence, approved classes and automatic sends
are the Host's own Inbox and protected store).

Any failure (an input whose ``pending`` cannot be read, the reader, research) ends the
wake as ``failed`` with the reason and what the research context held so far. A reader
or research failure saves no cursor, so the next wake sees the same threads; a wake that
failed only because an input could not be read keeps the new cursors of the inputs it
did read (the broken one keeps its old one). The day's digest and the open-loop reminders
need no model and still go out, alone, on a failed wake. Failed
wakes in a row make the Bot ``failing`` (``ledger.FAILURE_STREAK``): it stops waking until
the person resumes it, and shows one BLOCKING Needs You item
(``attention_authority._collect_bots``).

Public: ``Status``, ``WakeState``, ``bot_status``, ``wake``, ``NOT_STARTED``, ``PAUSED``,
``FAILING``, ``IDLE``, ``ELSEWHERE``, ``CHANGED``.
"""
from __future__ import annotations

import logging
import secrets
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Optional

from core.bots import ledger, loops
from core.bots.definition import BotDefinition, load_bot

logger = logging.getLogger(__name__)

NOT_STARTED = "not_started"
PAUSED = "paused"
FAILING = "failing"
IDLE = "idle"
#: a Bot made from a template or in chat that the person has not enabled (core/bots/drafts)
DRAFT_REASON = "a draft: look at it and enable it on this page"
#: a protected record (policy, goal, acceptance) holds what the Bots page did not write
#: (core/bots/record_hashes): not woken until the person confirms
CHANGED = "changed"
#: what ``wake`` returns for a Bot whose home is another machine
ELSEWHERE = "elsewhere"


@dataclass(frozen=True)
class Status:
    """A Bot's status: ``state`` (what the runner acts on), ``reason`` in English words
    (the fallback the page shows when it does not know ``code``), and ``code`` with its
    ``params`` (``bot_status``: what the page says in the person's language)."""
    state: str
    reason: str = ""
    #: the home check (core.bots.runtime.HomeCheck) when it got that far
    home: Any = None
    code: str = ""
    params: dict = field(default_factory=dict)


@dataclass
class WakeState:
    """What one wake reads, and where it writes (module docstring)."""
    definition: BotDefinition
    status: Status
    summary: dict
    policy: Any
    goal: str
    accepted: dict
    record_fn: Optional[Callable[..., dict]] = None     # None: this machine's ledger
    proposal_fn: Optional[Callable[[str, str, str], str]] = None
    measures: bool = True           # the measure scripts run (this machine only)
    delegate: bool = True           # runtime.delegate applies (this machine only)
    ladder: bool = True             # the permission ladder runs (this machine only)
    where: str = "local"            # recorded as the wake's ``ran_at``
    #: the people and projects the person watches (``store.get_watch``; none when hosted)
    watch: dict = field(default_factory=dict)
    #: the records the wake reads its open loops' reminders from (this ledger, or a
    #: hosted Bot's package and outbox)
    records: list = field(default_factory=list)

    def record(self, bot_id: str, kind: str, **fields: Any) -> dict:
        from core.bots import executor
        if self.record_fn is not None:
            return self.record_fn(bot_id, kind, **fields)
        return executor.record(bot_id, kind, **fields)


def _workspace() -> Path:
    from config import get_swarmws
    return Path(get_swarmws())


#: ``bot_status`` codes (``Status.code``); the page translates each (en.json / zh.json,
#: ``ui.BotsOverlay.reason_<code>``) with its params, and shows ``reason`` for any other
STATUS_CODES = ("draft", "definition_problems", "records_unchecked", "changed", "no_policy",
                "no_goal", "no_sop", "home_checking", "home_unavailable", "home_cannot",
                "paused", "failing", "idle")


def bot_status(workspace: Path, bot_id: str, definition: Optional[BotDefinition] = None,
               summary: Optional[dict] = None) -> Status:
    """The Bot's status (module docstring), with its code and params (``STATUS_CODES``).
    A home that cannot run the Bot only for now (every unmet code is one of
    ``runtime.TRANSIENT``: the machine is stopped, does not answer, ...) is
    ``home_unavailable``, one that cannot at all ``home_cannot``; both are ``not_started``
    (never woken). Blocking (file reads, one query)."""
    from core.bots import drafts, record_hashes, runtime, store
    if drafts.is_draft(workspace, bot_id):
        return Status(NOT_STARTED, DRAFT_REASON, code="draft")
    defn = definition or load_bot(workspace, bot_id)
    if defn.problems:
        return Status(NOT_STARTED, "its definition has problems: " + "; ".join(defn.problems),
                      code="definition_problems", params={"problems": list(defn.problems)})
    try:
        kinds = record_hashes.changed(bot_id)
    except record_hashes.RecordsUnchecked:
        return Status(NOT_STARTED, "its records cannot be checked right now: it tries again at its next wake",
                      code="records_unchecked")
    if kinds:
        return Status(CHANGED, "changed outside the Bots page: "
                      + ", ".join(record_hashes.WORDS[k] for k in kinds)
                      + ". It stopped until you look at it and confirm on this page",
                      code="changed", params={"kinds": list(kinds)})
    policy = store.get_policy(bot_id)
    if policy is None:
        return Status(NOT_STARTED, "it has no policy yet: set one on this page", code="no_policy")
    if store.get_goal(bot_id) is None:
        return Status(NOT_STARTED, "it has no goal yet: write it in your words on this page",
                      code="no_goal")
    if not (store.get_accepted(bot_id).get("sop") or {}).get("text"):
        return Status(NOT_STARTED, "its SOP is not accepted yet", code="no_sop")
    place = defn.runtime_home
    home = runtime.home_status(bot_id, defn, policy)
    if home is None:
        return Status(NOT_STARTED, f"checking whether {runtime.place_label(place)} can run it",
                      code="home_checking", params={"place": place})
    if not home.accepted:
        params = {"place": place, "unmet": list(home.unmet), "reasons": list(home.reasons)}
        if home.unmet and set(home.unmet) <= runtime.TRANSIENT:
            return Status(NOT_STARTED, f"{runtime.place_label(place)} cannot run it now: "
                          + home.reason(), home, code="home_unavailable", params=params)
        return Status(NOT_STARTED, f"{runtime.place_label(place)} cannot run it: "
                      + home.reason(), home, code="home_cannot", params=params)
    return _running_status(bot_id, summary, home, store.is_paused(bot_id))


def _running_status(bot_id: str, summary: Optional[dict], home: Any, paused: bool) -> Status:
    """``paused`` / ``failing`` / ``idle`` for a Bot that can start."""
    if paused:
        return Status(PAUSED, "you paused it", home, code="paused")
    streak = (summary if summary is not None else ledger.summary_for(bot_id))["failure_streak"]
    if streak >= ledger.FAILURE_STREAK:
        return Status(FAILING, f"its last {streak} wakes failed: it waits until you resume it", home,
                      code="failing", params={"streak": streak})
    return Status(IDLE, "", home, code="idle")


def _load(workspace: Path, bot_id: str) -> WakeState:
    """This machine's state of the Bot (its protected store and ledger). Blocking."""
    from core.bots import store
    defn = load_bot(workspace, bot_id)
    records = ledger.read_ledger(bot_id)
    summary = ledger.summary(bot_id, records, since=store.resumed_at(bot_id))
    # the protected records are read BEFORE their hashes are checked (in bot_status): a
    # file written between the two is seen by the check, so what this wake uses was
    # either checked or makes it not wake
    policy, goal = store.get_policy(bot_id), (store.get_goal(bot_id) or {}).get("said", "")
    accepted = store.get_accepted(bot_id)
    return WakeState(definition=defn, status=bot_status(workspace, bot_id, defn, summary),
                     summary=summary, policy=policy, goal=goal, accepted=accepted,
                     watch=store.get_watch(bot_id), records=records)


#: the most items a digest lists (design §8.2 A: 3 to 5)
DIGEST_ITEMS = 5


def _local_day(at: object) -> str:
    try:
        return datetime.fromisoformat(str(at)).astimezone().date().isoformat()
    except ValueError:
        return ""


async def _digest(adapters: list, trigger: dict, summary: dict, today: date) -> Optional[dict]:
    """The digest due on this wake, or None: on a timer wake the list of what needs the
    person today, and on a later wake of a day whose timer wake delivered none (it failed,
    or the message did not go out) that list still; once the day's digest went out, the
    list again when a thread joined it or a thread of an input that is not structured left
    it. No model call."""
    last = summary.get("last_digest") or {}
    day = today.isoformat()
    timer = trigger.get("kind") == "timer" or (
        last.get("day") != day and _local_day(summary.get("last_timer_at")) == day)
    if not timer and last.get("day") != day:
        return None
    from core.bots.inputs import digest_rank, is_structured
    found: list = []
    for index, adapter in enumerate(adapters):
        fn = getattr(adapter, "must_handle", None)
        if not callable(fn):
            continue
        try:
            got = list(await fn(DIGEST_ITEMS))
        except Exception:  # noqa: BLE001 — no digest from this input this time
            logger.warning("bots: must_handle failed", exc_info=True)
            continue
        # every input's items by their rank, an input's own order kept among equals
        found.extend((digest_rank(it), index, pos, it) for pos, it in enumerate(got))
    found.sort(key=lambda x: x[:3])
    kept = found[:DIGEST_ITEMS]
    items = [it for *_key, it in kept]
    if not items:
        return None
    # a structured input's item leaves the list by itself (a meeting started, the person
    # answered the invitation): that alone is no reason to send the list again
    structured = [it.thread for _r, index, _p, it in kept if is_structured(adapters[index])]
    digest = {"day": today.isoformat(), "items": items, "structured": structured}
    if timer:
        return {"kind": "morning", **digest}
    current, before = {it.thread for it in items}, set(last.get("threads") or [])
    if not (current - before) and not (before - current - set(last.get("structured") or [])):
        return None
    return {"kind": "update", **digest}


async def _input_measures(adapters: list, bot_id: str) -> tuple[dict, dict]:
    values: dict = {}
    notes: dict = {}
    for adapter in adapters:
        fn = getattr(adapter, "measures", None)
        if not callable(fn):
            continue
        try:
            values.update(await fn(bot_id))
        except Exception as exc:  # noqa: BLE001 — the wake goes on without them
            logger.warning("bots: input measures of %s failed", bot_id, exc_info=True)
            notes["input"] = f"input measures failed ({type(exc).__name__})"
    return values, notes


def _facts_sha(facts: dict) -> str:
    import hashlib
    import json
    return hashlib.sha256(json.dumps(facts, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:12]


def _input_failure(errors: dict) -> str:
    return "an input could not be read: " + ", ".join(f"{k} ({v})" for k, v in sorted(errors.items()))


def _weekly(records: list[dict], measures: dict, defn, now: datetime) -> Optional[dict]:
    """The week's report this wake's message carries, or None (core.bots.report.week_due):
    the table as it stands with this wake's own readings, the rows that have a number."""
    from core.bots import report
    week = report.week_due(records, now, defn.report)
    if week is None:
        return None
    current = [*records, {"kind": "wake", "at": now.isoformat(), "measures": dict(measures)}]
    rows = [r for r in report.rows(current, tuple(defn.measures))
            if r["this_week"] is not None or r["baseline"] is not None]
    return {"week": week, "rows": rows} if rows else None


def _watched(thread, facts: dict, watch: dict) -> bool:
    """Whether a thread is about someone or something the person watches: a participant
    (not the person) whose id or name is on the list, or a Brain of its facts."""
    people = {p.casefold() for p in watch.get("people") or []}
    projects = set(watch.get("projects") or [])
    if any(not p.is_owner and (p.id.casefold() in people or (p.name and p.name.casefold() in people))
           for p in thread.participants):
        return True
    return bool(projects & set(facts.get("projects") or []))


def _due(items: list[dict], today: date) -> list[dict]:
    """The tracked items that are due; open loops are reminded by ``loops`` instead, so a
    due loop never starts research on every wake."""
    return [i for i in items if not i.get("loop") and isinstance(i.get("due"), str) and i["due"]
            and i["due"] <= today.isoformat()]


async def wake(bot_id: str, trigger: dict, *, workspace: Optional[Path] = None,
               today: Optional[date] = None, now: Optional[datetime] = None,
               hosted: bool = False) -> str:
    """Run one wake; returns its outcome (``quiet`` / ``done`` / ``failed``) or the
    status that kept it from waking (``ELSEWHERE``: its home is another machine).
    *now* (aware, local) and *today* default to the clock. *hosted*: a Bot this machine
    keeps for its Host (core/bots/hosted). Never raises."""
    try:
        if hosted:
            from core.bots import hosted as hosted_bots
            loader = hosted_bots.load_state
        else:
            loader = _load
        now = now or datetime.now().astimezone()
        return await _wake(bot_id, trigger, workspace or _workspace(), today or now.date(), now,
                           loader)
    except Exception:  # noqa: BLE001 — a wake never takes its caller down
        logger.warning("bots: wake of %s failed outside its steps", bot_id, exc_info=True)
        return "failed"


async def _wake(bot_id: str, trigger: dict, workspace: Path, today: date, now: datetime,
                loader: Optional[Callable[[Path, str], WakeState]] = None) -> str:
    from core import executors
    from core.bots import executor, research, store
    from core.bots.inputs import accepted_inputs, adapter_for, is_structured
    from core.bots.policy import OWNER_ONLY
    from core.bots.reader import read_thread

    state = await executors.run_in("bots", loader or _load, workspace, bot_id)
    defn, status, summary, policy = state.definition, state.status, state.summary, state.policy
    goal, accepted, watch, records = state.goal, state.accepted, state.watch, state.records
    if status.state in (NOT_STARTED, PAUSED, FAILING, CHANGED) or policy is None:
        logger.info("bots: %s not woken (%s: %s)", bot_id, status.state, status.reason)
        return status.state
    if getattr(status.home, "remote", False):
        logger.info("bots: %s runs on %s, not here", bot_id, status.home.runs_at)
        return ELSEWHERE
    wake_id = secrets.token_hex(6)
    base = {"wake": wake_id, "trigger": dict(trigger), "ran_at": state.where}

    def write(kind: str, **fields) -> dict:
        return state.record(bot_id, kind, **fields)

    # ① pre-check: no model call
    threads, cursors, adapters, events = [], {}, [], []
    input_errors: dict[str, str] = {}
    accepted_kinds = accepted_inputs(accepted)
    not_accepted = [k for k in defn.inputs if k not in accepted_kinds]
    if not_accepted:
        base["inputs_not_accepted"] = not_accepted
    for kind in defn.inputs:
        adapter = adapter_for(kind)
        if adapter is None or kind in not_accepted:
            continue
        adapters.append(adapter)
        try:
            found, cursor = await adapter.pending(bot_id, summary["cursors"].get(kind))
        except Exception as exc:  # noqa: BLE001 — that input waits for the next wake; its cursor stays
            logger.warning("bots: %s input %s has nothing readable now", bot_id, kind, exc_info=True)
            input_errors[kind] = type(exc).__name__
            continue
        if is_structured(adapter):
            # facts only: recorded by id and facts hash (no title, no attendee list),
            # never given to the reader, research or the executor (core.bots.inputs)
            events.extend({"thread": t.id, "input": t.input, "facts_sha": _facts_sha(t.facts)}
                          for t in found)
        else:
            threads.extend(found)
        cursors[kind] = cursor
    if events:
        base["events"] = events
    due = _due(summary["open_items"], today)
    # someone else's message matters only in a thread a waiting loop is about
    activity, unread = loops.relevant(loops.pending(bot_id, defn.inputs), summary["open_items"])
    loops.mark_done(bot_id, unread)
    reminders = loops.reminders_due(records, summary["open_items"], now)
    if state.measures:
        measures, measure_notes = await executors.run_in("bots", executor.run_measures, workspace,
                                                         defn, accepted)
    else:
        measures, measure_notes = {}, {}     # the scripts stay with the Host (core/bots/hosting)
    input_values, input_notes = await _input_measures(adapters, bot_id)
    measures, measure_notes = {**measures, **input_values}, {**measure_notes, **input_notes}
    if input_errors:
        # recorded, and the wake counts as failed (an input that stays broken makes the Bot
        # failing: Needs You shows it); the digest still goes out
        base["input_errors"] = input_errors
    changed = bool(measures) and measures != summary["last_measures"]
    digest = await _digest(adapters, trigger, summary, today)
    by_id = {t.id: t for t in threads}
    ctx = executor.WakeContext(bot_id=bot_id, definition=defn, policy=policy,
                               workspace=workspace, wake_id=wake_id, today=today,
                               threads=by_id, open_items=summary["open_items"],
                               digest=digest, told=dict(summary.get("told") or {}),
                               record_fn=state.record_fn, proposal_fn=state.proposal_fn,
                               ladder=state.ladder, weekly=_weekly(records, measures, defn, now))
    # the permission ladder: the reply-class proposals due now (no model call; this
    # machine's own Bot only)
    ladder_rows = (await executor.review_reply_classes(ctx, records, summary["open_escalations"])
                   if state.ladder else [])
    if ladder_rows:
        base["ladder"] = ladder_rows
    if not threads and not due and not activity and not reminders:
        dm = await executor.send_wake_message(ctx) if digest or ctx.weekly else None
        outcome = "done" if changed or dm or events or ladder_rows else "quiet"
        reason = ("the digest" if dm and dm.get("digest") else "") or \
            ("the week's report" if dm else "") or ("a reply-class proposal" if ladder_rows else "") \
            or ("measures changed" if changed else "") or \
            (f"{len(events)} event(s) new or changed" if events else "nothing new")
        if input_errors:
            outcome, reason = "failed", _input_failure(input_errors)
        write("wake", **base, outcome=outcome, reason=reason,
              measures=measures, measure_notes=measure_notes, cursors=cursors, dm=dm)
        return outcome

    context: dict[str, list] = {"units": [], "personal": [], "cognition": [], "reads": [],
                                "sessions": []}
    thread_rows = [{"thread": t.id, "input": t.input, "external": t.external} for t in threads]
    loop_rows: list[dict] = []
    research_at: list[dict] = []

    async def failed(reason: str) -> str:
        # the day's digest and the reminders need no model: they still go out (alone) when
        # a step failed, and the reminders are settled from that message
        ctx.notify, ctx.watched = [], []
        dm = await executor.send_wake_message(ctx)
        loop_rows.extend(await executor.settle_reminders(ctx))
        write("wake", **base, outcome="failed", reason=reason[:300],
              threads=thread_rows, facts=ctx.facts, context=context, loops=loop_rows,
              research_at=research_at, measures=measures, measure_notes=measure_notes, dm=dm)
        return "failed"

    # ②b open loops: the queued activity, then the reminders due (no research). A reader
    # failure here never fails the wake: the thread stays queued (loops.READ_ATTEMPTS).
    # The reminders are lines of the wake's one message; their records are written after
    # it (executor.settle_reminders), from its outcome
    if activity:
        loop_rows.extend(await executor.run_loop_activity(ctx, activity, records,
                                                          tz=now.tzinfo))
        reminders = loops.reminders_due(records, ctx.open_items, now)
    executor.remind_loops(ctx, reminders, now)
    if not threads and not due:
        # the wake's one message: the reminders, and the day's digest (it needs no model)
        dm = await executor.send_wake_message(ctx)
        loop_rows.extend(await executor.settle_reminders(ctx))
        # a read or reminder that failed (and is tried again) is not a change: such a
        # wake is quiet; a thread given up on is one (the person sees it on the page)
        changes = loops.changed(loop_rows)
        not_done = len(loop_rows) - len(changes)
        told_digest = bool(dm and dm.get("digest"))
        told_weekly = bool(dm and dm.get("report_week"))
        outcome = ("done" if changes or changed or told_digest or told_weekly or ladder_rows
                   else "quiet")
        reason = (f"{len(changes)} open-loop change(s)" if changes else
                  "the digest" if told_digest else
                  "the week's report" if told_weekly else
                  "a reply-class proposal" if ladder_rows else
                  "measures changed" if changed else "no open-loop change")
        if not_done:
            reason += f"; {not_done} not done"
        if input_errors:
            outcome, reason = "failed", _input_failure(input_errors)
        write("wake", **base, outcome=outcome, reason=reason,
              loops=loop_rows, measures=measures, measure_notes=measure_notes,
              cursors=cursors, dm=dm)
        return outcome

    # ② reader
    catalog = await executors.run_in("bots", research.brain_catalog, workspace)
    aliases = await executors.run_in("bots", research.brain_aliases, workspace) if threads else {}
    for t in threads:
        try:
            facts = await read_thread(t, catalog)
        except Exception as exc:  # noqa: BLE001 — recorded; the streak counts it
            logger.warning("bots: %s reader failed on %s", bot_id, t.id, exc_info=True)
            return await failed(f"reading a thread failed ({type(exc).__name__})")
        named = [b for b in research.alias_matches(t, aliases)
                 if b in catalog and b not in facts["projects"]]
        if named:
            facts["projects"] = [*facts["projects"], *named]
            facts["alias_projects"] = named
        if t.facts:
            facts["input"] = dict(t.facts)
            if t.facts.get("needs_reply"):
                facts["needs_reply"] = True     # the reader never turns the input's off
        ctx.facts[t.id] = facts
    ctx.watched = [t.id for t in threads if _watched(t, ctx.facts[t.id], watch)]
    demoted = await executor.demote_on_corrections(ctx, records) if state.ladder else []
    if demoted:
        base["ladder"] = [*base.get("ladder", []), *demoted]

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
    places = list(defn.delegate.get("research") or []) if state.delegate else []
    for index, group in enumerate(groups):
        result = None
        if places:
            from core.bots import delegate
            try:
                result, row = await delegate.run(
                    bot_id=bot_id, places=places, group=group, facts=ctx.facts,
                    workspace=workspace, visibility=visibility, group_index=index)
            except research.ResearchFailed as exc:
                research_at.append({"group": index, "ran_at": exc.context.get("ran_at")})
                for key in context:
                    context[key].extend(exc.context.get(key) or [])
                return await failed(f"research failed: {exc.why}")
            research_at.append(row)
        if result is None:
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
            if not places:
                research_at.append({"group": index, "ran_at": state.where})
            try:
                result = await research.run_research(
                    bot_id=bot_id, bot_name=defn.name, keeps=defn.keeps, goal=goal, sop=sop,
                    group=group, facts=ctx.facts, personal=personal,
                    personal_threads=personal_threads, open_items=open_for(group),
                    workspace=workspace, visibility=visibility, today=today, group_index=index)
            except research.ResearchFailed as exc:
                for key in context:
                    context[key].extend(exc.context.get(key) or [])
                return await failed(f"research failed: {exc.why}")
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

    # ⑤ executor (the wake's message goes out at its end), then the reminders it carried
    rows = await executor.execute_actions(ctx, proposals)
    loop_rows.extend(await executor.settle_reminders(ctx))
    write("wake", **base, outcome="failed" if input_errors else "done",
          reason=_input_failure(input_errors) if input_errors else
          f"{len(threads)} thread(s), {len(due)} due item(s)",
          threads=thread_rows, facts=ctx.facts, brains=sorted({b for g in groups for b in g.brains}),
          context=context, notes=sum(len(v) for v in ctx.notes.values()),
          actions=rows, loops=loop_rows, research_at=research_at, measures=measures,
          measure_notes=measure_notes, cursors=cursors, dm=ctx.dm)
    return "failed" if input_errors else "done"
