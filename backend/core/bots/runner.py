"""One wake of a Bot (design §4): status, pre-check, reader → research → executor.

``wake(bot_id, trigger)`` never raises. In order:

1. **Status** (``bot_status``, computed when read from facts: design
   2026-12-14-bots-restart-reconcile O2, R3): a draft the person has not enabled
   (``core.bots.drafts``), a Bot whose definition has problems, that has no policy or no
   accepted SOP, or whose home cannot meet its needs (or was not checked yet:
   ``core.bots.runtime.home_status``; its page names what is missing) is ``not_started``
   (not set up: its code says which setting and where). It never lacks a goal: without
   the person's own it works to its default, the ``keeps`` line of its definition
   (``research.goal_line``). One whose protected records -- policy, goal, acceptance, state,
   watch list, its definition and the Brains' visibility -- hold what the Bots page did
   not write (``core.bots.record_hashes``) is ``changed`` until the person confirms it (a
   wake reads those records before they are checked); one the person paused is
   ``paused``. Any other Bot is, from the live facts of this backend's one Bot runtime
   (``core.bots.triggers``): ``working`` while a wake of it runs (with how many items it
   took up and how many are left, ``progress``); ``offline`` while an input it reads
   cannot be read (each with its fix, ``inputs.input_health``) or none of its inputs is
   set up here; ``connecting`` while an input it reads has not answered since the backend
   started; else ``online``. Failed wakes are a fact under any of these, never a state of
   their own: when its last ``ledger.FAILURE_STREAK`` finished wakes since the person's
   last resume failed, the params carry ``failed`` (the streak) and ``last_reason``
   (``failure_params``). A wake a stop killed is neither (``ledger.summary``). Where no
   Bot runtime runs (a second backend) or the Bot's home is another machine, the live
   part is not known here: ``online`` with those params. A ``not_started``, ``changed``
   or ``paused`` Bot is not woken and writes no ledger record; any other wakes (only the
   person's own pause stops a Bot that can run until they resume it). A Bot whose home
   is another machine is not woken here (``ELSEWHERE``): it wakes there (core/bots/hosted)
   and this machine appends what it did (core/bots/hosting). A wake that got past its
   status writes a ``started`` record before its work, so one a stop kills is a fact the
   ledger holds (``ledger.summary``'s ``interrupted``) and the runtime resumes it.
2. **Pre-check, no model call**: the threads each input has new since its saved cursor
   (``inputs.InputAdapter.pending``), the thread activity queued for its open loops
   (``loops.pending``), the open loops and tracked items due a reminder
   (``loops.reminders_due``: once a day; a due item never starts research), and its
   accepted measures. Nothing new and
   no measure changed: one ``quiet`` ledger record and the wake ends, without any model
   call (so the usage ledger gets no row). Only the inputs the person accepted are read
   (``inputs.accepted_inputs``; any other is named in the record). A structured input's
   threads (the calendar's, ``inputs.is_structured``) are recorded as ``events`` (the id
   and a hash of the facts, never a title) and never reach the reader, research or the
   executor; when they are all that is new, the wake is ``done`` with no model call. Only a measure changed
   or a digest is due: a ``done`` record (with the message,
   ``executor.send_wake_message``), still no model call; a message that did not go out
   is no change (``quiet``, and its digest goes out at the next wake). The digest (``_digest``): on a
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
   the person's own messages), then each due loop's (and due tracked item's) one
   reminder of the day, planned
   (``executor.remind_loops``) as lines of the wake's one message and settled after it
   (``executor.settle_reminders``: the ``remind`` records follow the message's real
   outcome, so a reminder whose message did not go out is tried again that day). A wake
   with only loop work ends here, with its message (the reminders, and the day's digest
   when one is due): no research (``quiet`` when it changed nothing: a read or reminder
   that failed and is tried again is no change; a thread given up on after
   ``loops.READ_ATTEMPTS`` is). A reader failure on a thread never fails the
   wake. Research of an external group sees only the loops of its own threads.
2c. **Reviews** (an input whose work is ``review``, ``inputs.work_of``; design
   2026-12-08-bots-review §3): its threads are revisions of changes, given to
   ``core.bots.review`` instead of ② → ④, one at a time: fetched into the Bot's
   ``.review/`` folder, one sealed read-only session each, the REVIEW block checked and
   the review's two actions decided and taken, one ``review`` ledger record each. Such an
   input's cursor is the runner's (``inputs.cursor_for``, ``review.handled``: per change,
   from those records), so a review that failed is the only one tried again, and a review
   a stop killed is done at the next wake while the ones it finished stay done. The
   revisions ``pending`` listed, and the follow-ups ``followups`` listed, that the wake
   does not take up (out of the accepted scope, newer than their change's merge, out of
   tries) are written in the wake record (``review.LEFT``, ``review.LEFT_FOLLOW``): they no
   longer wake the Bot. A failed review makes
   the wake ``failed`` (the others it reviewed stay done). A wake hosted for another
   machine reviews nothing (its records are the Host's): its record says so, as an input
   that could not be read. ``pending`` gets the Bot's ``review.stable_after_s`` when it
   is not the default; the changes the Bot follows (``review.following``) go to the
   input's ``followups``, whose follow-up threads join the ones to review and whose stops
   are written as ``follow`` records (``_followups``); a failure there is the input's
   error, and the revisions ``pending`` found are still reviewed.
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
5. **Executor** (``core.bots.executor``): every proposed action decided by the policy,
   each against the context record of its research -- the units it was given, every
   Brain its session could read and every file it read (``policy._owner_only_used``: an
   owner-only one keeps a draft from going automatically); then one ``wake`` ledger
   record with the facts, every context unit, the actions, the measures and the new
   input cursors.

Every record a wake writes, and every scan of its ledger, runs on the ``bots`` pool, never
on the event loop. The Brains' visibility a wake's research uses is the one read with the
other protected records, before they were checked.

Where each wake ran and where each group's research ran is on its record (``ran_at``,
``research_at``), for the Bot page. A wake reads its state through a loader: this
machine's protected store and ledger (``_load``), or a hosted Bot's package and outbox
(``core.bots.hosted.load_state``, with ``hosted=True``). Both run every step above,
open loops included; a hosted wake writes its records (``open``, ``close``, ``remind``,
``wake``, ``escalation``) to its outbox, runs no measure script, delegates nothing and
runs no step of the permission ladder (its evidence, approved classes and automatic sends
are the Host's own Inbox and protected store).

Any failure (an input whose ``pending`` cannot be read, the reader, research) ends the
wake as ``failed`` with the reason and what the research context held so far. A wake
that crashes outside its steps still gets a ``failed`` record (``_crash_record``), so
repeated crashes count as failed wakes too. A wake that is cancelled (the backend
stopping) writes nothing more: its ``started`` record stands, it counts neither as a
failure nor a success, and the runtime resumes it at the next start. A reader
or research failure saves no cursor, so the next wake sees the same threads; a wake that
failed only because an input could not be read keeps the new cursors of the inputs it
did read (the broken one keeps its old one). The day's digest and the open-loop reminders
need no model and still go out, alone, on a failed wake. Failed
wakes in a row (``ledger.FAILURE_STREAK``) are named in the Bot's status and make one
BLOCKING Needs You item (``attention_authority._collect_bots``) until a wake succeeds;
the work a failed wake left is still outstanding, so the runtime wakes the Bot for it
again (``core.bots.triggers``).

Public: ``Status``, ``WakeState``, ``bot_status``, ``failure_params``, ``progress``,
``wake``, ``NOT_STARTED``, ``PAUSED``, ``CONNECTING``, ``ONLINE``, ``WORKING``,
``OFFLINE``, ``RUNNABLE``, ``ELSEWHERE``, ``CHANGED``, ``STATUS_CODES``.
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
#: the states of a Bot that can run (module docstring, 1.)
CONNECTING = "connecting"
ONLINE = "online"
WORKING = "working"
OFFLINE = "offline"
RUNNABLE = (CONNECTING, ONLINE, WORKING, OFFLINE)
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
    #: every Brain's visibility, read with the other protected records before they were
    #: checked (``store.all_visibility``); None: read when research needs it (hosted)
    visibility: Optional[dict] = None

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
                "no_sop", "no_method", "home_checking", "home_unavailable",
                "home_cannot", "paused", "connecting", "online", "working", "offline",
                "no_input")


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
    if not (store.get_accepted(bot_id).get("sop") or {}).get("text"):
        return Status(NOT_STARTED, "its SOP is not accepted yet", code="no_sop")
    if defn.method and ((store.get_accepted(bot_id).get("method") or {}).get("name") != defn.method
                        or not (store.get_accepted(bot_id).get("method") or {}).get("text")):
        # a review runs only on the copy of its method the person accepted (core/bots/method)
        return Status(NOT_STARTED, "its review method is not accepted yet: accept it on this page",
                      code="no_method", params={"method": defn.method})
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
    return running_status(bot_id, summary, home, store.is_paused(bot_id), defn,
                          store.get_accepted(bot_id))


#: the longest ``last_reason`` a status names
LAST_REASON_MAX = 200


def failure_params(summary: dict, streak: Optional[int] = None) -> dict:
    """``{"failed": streak, "last_reason"}`` when the Bot's last ``ledger.FAILURE_STREAK``
    finished wakes or more failed (*streak*, default the summary's; ``last_reason`` the
    newest failed wake's reason, at most ``LAST_REASON_MAX`` characters, empty when none
    is listed), else ``{}`` (module docstring, 1.)."""
    streak = summary["failure_streak"] if streak is None else streak
    if streak < ledger.FAILURE_STREAK:
        return {}
    last = next((w for w in summary.get("last_wakes") or ()
                 if w.get("outcome") == "failed" and not ledger._killed(w)), {})
    return {"failed": streak, "last_reason": str(last.get("reason") or "")[:LAST_REASON_MAX]}


def _failure_words(params: dict) -> str:
    if not params.get("failed"):
        return ""
    reason = params.get("last_reason") or ""
    return (f"; its last {params['failed']} wakes failed" + (f" (last: {reason})" if reason else "")
            + ": it tries again at its next check")


#: ``{bot id: {"wake", "since", "total", "left"}}`` of each wake running now (``progress``)
_PROGRESS: dict[str, dict] = {}


def progress(bot_id: str) -> Optional[dict]:
    """The wake of *bot_id* running now in this backend: ``{"wake", "since", "total",
    "left"}`` (the items it took up and those not done yet, from its own ledger records),
    or None."""
    got = _PROGRESS.get(bot_id)
    if got is None:
        return None
    out = dict(got)
    reviews = got.get("reviews") or 0
    if reviews:
        try:
            finished = sum(1 for r in ledger.read_ledger(bot_id, kinds=("review",))
                           if r.get("wake") == got.get("wake") and r.get("stage") == "done")
        except Exception as exc:  # noqa: BLE001 — the count is a fact for the page only
            logger.warning("bots: the progress of %s could not be read (%s)", bot_id, type(exc).__name__)
            finished = 0
        out["left"] = max(0, int(got.get("total") or 0) - min(finished, reviews))
    out.pop("reviews", None)
    return out


def live_kinds(defn: BotDefinition, accepted: Optional[dict]) -> tuple[list[str], list[str]]:
    """``(the inputs this backend reads for the Bot, its inputs not set up here)``: of the
    inputs its definition names and the person accepted, those with a registered adapter
    that says it is set up (``inputs.source_configured``), and the rest."""
    from core.bots import inputs
    accepted_kinds = inputs.accepted_inputs(accepted or {})
    read, missing = [], []
    for kind in defn.inputs:
        if kind not in accepted_kinds:
            continue
        adapter = inputs.adapter_for(kind)
        if adapter is not None and inputs.source_configured(adapter):
            read.append(kind)
        else:
            missing.append(kind)
    return read, missing


def running_status(bot_id: str, summary: Optional[dict], home: Any, paused: bool,
                   definition: Optional[BotDefinition] = None,
                   accepted: Optional[dict] = None) -> Status:
    """The status of a Bot that can run (module docstring, 1.): ``paused``, ``working``,
    ``offline``, ``connecting`` or ``online``, with ``failure_params`` in its params."""
    if paused:
        return Status(PAUSED, "you paused it", home, code="paused")
    summary = summary if summary is not None else ledger.summary_for(bot_id)
    failure = failure_params(summary)
    tail = _failure_words(failure)
    work = progress(bot_id)
    if work is not None:
        params = {"total": work.get("total", 0), "left": work.get("left", 0), **failure}
        return Status(WORKING, f"working: {params['left']} of {params['total']} item(s) left" + tail,
                      home, code="working", params=params)
    from core.bots import triggers
    if definition is None or getattr(home, "remote", False) or not triggers.running_here():
        return Status(ONLINE, "online" + tail, home, code="online", params=failure)
    from core.bots import inputs
    read, missing = live_kinds(definition, accepted)
    if missing and not read:
        return Status(OFFLINE, "none of its inputs is set up on this machine: "
                      + ", ".join(missing) + tail, home, code="no_input",
                      params={"inputs": missing, **failure})
    offline: list[dict] = []
    connecting = False
    for kind in read:
        state, reports = inputs.input_health(kind)
        if state == inputs.UNHEALTHY:
            offline += [{"kind": r["kind"], "source": r["source"], "fix": r["fix"], "why": r["why"]}
                        for r in reports]
        elif state == inputs.CONNECTING:
            connecting = True
    if offline:
        words = "; ".join(f"{o['source'] or o['kind']} cannot be read"
                          + (f" ({o['why']})" if o["why"] else "")
                          + (f": {o['fix']}" if o["fix"] else "") for o in offline)
        return Status(OFFLINE, words + tail, home, code="offline",
                      params={"sources": offline, **failure})
    if connecting:
        return Status(CONNECTING, "connecting to its inputs" + tail, home, code="connecting",
                      params=failure)
    return Status(ONLINE, "online" + tail, home, code="online", params=failure)


def _load(workspace: Path, bot_id: str) -> WakeState:
    """This machine's state of the Bot (its protected store and ledger). Blocking."""
    from core.bots import store
    defn = load_bot(workspace, bot_id)
    records, summary = ledger.snapshot(bot_id, since=store.resumed_at(bot_id))
    # the protected records are read BEFORE their hashes are checked (in bot_status): a
    # file written between the two is seen by the check, so what this wake uses was
    # either checked or makes it not wake
    # the person's goal, or "" when they set none: the Bot then works to its default goal,
    # its definition's keeps line (research.goal_line says so in every prompt)
    policy, goal = store.get_policy(bot_id), (store.get_goal(bot_id) or {}).get("said", "")
    accepted = store.get_accepted(bot_id)
    watch, visibility = store.get_watch(bot_id), store.all_visibility()
    return WakeState(definition=defn, status=bot_status(workspace, bot_id, defn, summary),
                     summary=summary, policy=policy, goal=goal, accepted=accepted,
                     watch=watch, records=records, visibility=visibility)


def tries_since_of(bot_id: str, accepted: Optional[dict]) -> Optional[str]:
    """The later of the Bot's last resume and its acceptance: either is the person saying
    "try again" (a change's review tries count from it, ``core.bots.review.failed_tries``,
    and what a wake left on purpose is handled only after it, ``review.handled``).
    Blocking."""
    from core.bots import store
    resumed = store.resumed_at(bot_id)
    return max((x for x in (resumed, (accepted or {}).get("at")) if isinstance(x, str) and x),
               default=None)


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


def _review_actions(rows: list[dict]) -> dict:
    """A wake record's ``actions`` when it reviewed something (a Bot that reviews nothing
    writes its records as before)."""
    return {"actions": rows} if rows else {}


def _input_failure(errors: dict) -> str:
    return "an input could not be read: " + ", ".join(f"{k} ({v})" for k, v in sorted(errors.items()))


def _weekly(records: list[dict], measures: dict, defn, now: datetime) -> Optional[dict]:
    """The week's report this wake's message carries, or None (core.bots.report.week_due):
    the table as it stands with this wake's own readings, the rows that have a number, and
    the window it covers (``since`` .. ``until``, the wake's time): what the message keeps
    as the week's snapshot once it went out whole (``executor.send_wake_message``)."""
    from datetime import timedelta
    from core.bots import report
    week = report.week_due(records, now, defn.report)
    if week is None:
        return None
    current = [*records, {"kind": "wake", "at": now.isoformat(), "measures": dict(measures)}]
    rows = [r for r in report.rows(current, tuple(defn.measures))
            if r["this_week"] is not None or r["baseline"] is not None]
    if not rows:
        return None
    return {"week": week, "rows": rows, "until": now.isoformat(),
            "since": (now - timedelta(days=report.DAYS)).isoformat()}


def _watched(thread, facts: dict, watch: dict) -> bool:
    """Whether a thread is about someone or something the person watches: a participant
    (not the person) whose id or name is on the list, or a Brain of its facts."""
    people = {p.casefold() for p in watch.get("people") or []}
    projects = set(watch.get("projects") or [])
    if any(not p.is_owner and (p.id.casefold() in people or (p.name and p.name.casefold() in people))
           for p in thread.participants):
        return True
    return bool(projects & set(facts.get("projects") or []))


async def wake(bot_id: str, trigger: dict, *, workspace: Optional[Path] = None,
               today: Optional[date] = None, now: Optional[datetime] = None,
               hosted: bool = False) -> str:
    """Run one wake; returns its outcome (``quiet`` / ``done`` / ``failed``) or the
    status that kept it from waking (``ELSEWHERE``: its home is another machine).
    *now* (aware, local) and *today* default to the clock. *hosted*: a Bot this machine
    keeps for its Host (core/bots/hosted). Never raises."""
    import asyncio
    holder: dict = {"base": {"trigger": dict(trigger), "ran_at": "hosted" if hosted else "local"},
                    "write": None if hosted else _local_write, "written": False}
    try:
        if hosted:
            from core.bots import hosted as hosted_bots
            loader = hosted_bots.load_state
        else:
            loader = _load
        now = now or datetime.now().astimezone()
        return await _wake(bot_id, trigger, workspace or _workspace(), today or now.date(), now,
                           loader, holder)
    except asyncio.CancelledError:
        # the backend stopping, or the wake's task cancelled: nothing more is written. Its
        # ``started`` record stands, so the wake counts neither as a failure nor a success,
        # and the runtime resumes it at the next start (module docstring)
        raise
    except Exception as exc:  # noqa: BLE001 — a wake never takes its caller down
        logger.warning("bots: wake of %s failed outside its steps", bot_id, exc_info=True)
        from core import executors
        reason = (f"the wake's record could not be written ({type(exc).__name__})"
                  if holder.get("record_failed") else f"the wake crashed ({type(exc).__name__})")
        try:
            await executors.run_in("bots", _crash_record, bot_id, holder, reason)
        except Exception:  # noqa: BLE001 — logged in _crash_record's caller
            logger.warning("bots: the failed wake of %s could not be recorded", bot_id, exc_info=True)
        return "failed"
    finally:
        wake_id = (holder.get("base") or {}).get("wake")
        if wake_id and (_PROGRESS.get(bot_id) or {}).get("wake") == wake_id:
            _PROGRESS.pop(bot_id, None)


def _local_write(bot_id: str, kind: str, **fields: Any) -> dict:
    from core.bots import executor
    return executor.record(bot_id, kind, **fields)


def _crash_record(bot_id: str, holder: dict, reason: str) -> None:
    """The wake record of a wake that crashed before it wrote its own (best effort, never
    raises): ``failed``, so repeated crashes count as failed wakes and Needs You shows
    them. Nothing when the wake ended before its status let it run, or already wrote its
    record (a crash before the status was read is recorded: a state that cannot be read
    is broken). When it is the wake's own record that could not be written, this one
    carries the message's entry (``dm``), so what it told is not told again. Blocking (one
    ledger line)."""
    write = holder.get("write")
    if write is None or holder.get("written") or holder.get("not_woken"):
        return
    base = dict(holder.get("base") or {})
    wake_id = base.get("wake")
    try:
        if wake_id and write is _local_write and any(
                r.get("kind") == "wake" and r.get("wake") == wake_id
                for r in ledger.read_ledger(bot_id)[-5:]):
            return      # its own record went out after all (a write the cancel interrupted)
        extra = {"dm": holder["dm"]} if isinstance(holder.get("dm"), dict) else {}
        write(bot_id, "wake", **base, outcome="failed", reason=reason[:300], **extra)
        holder["written"] = True
    except Exception:  # noqa: BLE001 — best effort
        logger.warning("bots: the failed wake of %s could not be recorded", bot_id, exc_info=True)


async def _followups(adapter: Any, bot_id: str, records: list[dict], write, wake_id: str) -> list:
    """The follow-up threads of the changes the Bot follows (``core.bots.review.following``,
    the input's ``followups``), and a ``follow`` record (``stage: stopped``) for each change
    the input says is merged, abandoned or approved; that record joins *records*, so this
    wake already follows it no more. Raises as ``pending`` does (the input's error)."""
    from core.bots import review as review_work
    follow = review_work.following(records)
    fn = getattr(adapter, "followups", None)
    if not follow or not callable(fn):
        return []
    threads, stops = await fn(bot_id, follow)
    for key, stop in sorted((stops or {}).items()):
        if key not in follow:
            continue
        stop = stop if isinstance(stop, dict) else {"why": stop}
        seen_at = stop.get("revision")
        # the revision the source saw it at (a change merged at a newer revision than the one
        # followed still gets that one reviewed), else the one followed
        revision = seen_at if isinstance(seen_at, int) and not isinstance(seen_at, bool) \
            and seen_at >= follow[key]["revision"] else follow[key]["revision"]
        rec = await write("follow", stage="stopped", key=key, revision=revision,
                          change=follow[key].get("change"), source=follow[key].get("source"),
                          why=str(stop.get("why") or "")[:40], wake=wake_id)
        if isinstance(rec, dict):
            records.append(rec)
    return list(threads)


async def _wake(bot_id: str, trigger: dict, workspace: Path, today: date, now: datetime,
                loader: Optional[Callable[[Path, str], WakeState]] = None,
                holder: Optional[dict] = None) -> str:
    import functools

    from core import executors
    from core.bots import executor, research, store
    from core.bots import review as review_work
    from core.bots.inputs import (REVIEW, BotView, accepted_inputs, adapter_for, cursor_for,
                                  is_structured, work_of)
    from core.bots.policy import OWNER_ONLY
    from core.bots.reader import read_thread

    holder = holder if holder is not None else {}
    state = await executors.run_in("bots", loader or _load, workspace, bot_id)
    defn, status, summary, policy = state.definition, state.status, state.summary, state.policy
    goal, accepted, watch, records = state.goal, state.accepted, state.watch, state.records
    # a Bot whose wakes failed wakes (it tries again); only the person's pause stops it
    # until resumed
    if status.state in (NOT_STARTED, PAUSED, CHANGED) or policy is None:
        logger.info("bots: %s not woken (%s: %s)", bot_id, status.state, status.reason)
        holder["not_woken"] = True
        return status.state
    if getattr(status.home, "remote", False):
        logger.info("bots: %s runs on %s, not here", bot_id, status.home.runs_at)
        holder["not_woken"] = True
        return ELSEWHERE
    wake_id = secrets.token_hex(6)
    base = {"wake": wake_id, "trigger": dict(trigger), "ran_at": state.where}
    holder.update(base=base, write=state.record_fn or _local_write)

    async def write(kind: str, **fields) -> dict:
        # every record off the event loop, on the bots pool (a hosted Bot's outbox too).
        # The wake's own record counts as written once it is handed to the pool: a
        # cancellation while the pool writes it must not write a second, failed one
        if kind == "wake":
            holder["written"] = True
        try:
            return await executors.run_in("bots", functools.partial(state.record, bot_id, kind, **fields))
        except Exception:
            # the write itself failed: the crash record is still due (a cancellation,
            # a BaseException, keeps the mark: the pool may still be writing it), and it
            # carries what the wake's message told, so that is not told again
            if kind == "wake":
                holder.update(written=False, record_failed=True, dm=fields.get("dm"))
            raise

    # the wake's first record, before any of its work: a wake a stop kills is then a fact
    # of the ledger (``ledger.summary``'s ``interrupted``), resumed at the next start
    await write("started", wake=wake_id, trigger=dict(trigger), ran_at=state.where)
    _PROGRESS[bot_id] = {"wake": wake_id, "since": now.isoformat(), "total": 0, "left": 0}
    tries_since = await executors.run_in("bots", tries_since_of, bot_id, accepted)
    # the Bot's cursor on each input, read where the runtime reads it (inputs.cursor_for)
    view = BotView(bot_id=bot_id, definition=defn, records=records, summary=summary, since=tries_since)

    # ① pre-check: no model call
    threads, cursors, adapters, events = [], {}, [], []
    input_errors: dict[str, str] = {}
    accepted_kinds = accepted_inputs(accepted)
    not_accepted = [k for k in defn.inputs if k not in accepted_kinds]
    if not_accepted:
        base["inputs_not_accepted"] = not_accepted
    review_found: list = []
    review_adapter = None
    read_kinds: list[str] = []
    for kind in defn.inputs:
        adapter = adapter_for(kind)
        if adapter is None or kind in not_accepted:
            continue
        adapters.append(adapter)
        read_kinds.append(kind)
        reviews = work_of(adapter) == REVIEW
        if reviews and not state.ladder:
            # a review's records (its per-change cursor, the refs of its drafts) are this
            # machine's ledger: a wake kept for another machine reviews nothing, and says so
            input_errors[kind] = "reviews run only on the Bot's own machine"
            continue
        try:
            if reviews:
                # a review input's cursor is the runner's, per change (core.bots.review.handled);
                # the Bot's own wait for a stable revision only when it is not the default
                stable = defn.review.stable_after_s
                extra = {} if stable == review_work.STABLE_S else {"stable_after_s": stable}
                done = (cursor_for(kind, adapter, view) or {}).get("done") or None
                found, _unchanged = await adapter.pending(bot_id, done, **extra)
            else:
                found, cursor = await adapter.pending(bot_id, cursor_for(kind, adapter, view))
        except Exception as exc:  # noqa: BLE001 — that input waits for the next wake; its cursor stays
            logger.warning("bots: %s input %s has nothing readable now", bot_id, kind, exc_info=True)
            input_errors[kind] = type(exc).__name__
            continue
        if reviews:
            review_adapter = adapter
            review_found.extend(found)
            try:
                review_found.extend(await _followups(adapter, bot_id, records, write, wake_id))
            except Exception as exc:  # noqa: BLE001 — the reviews it found still go on
                logger.warning("bots: %s could not follow its commented changes", bot_id, exc_info=True)
                input_errors[kind] = f"following its commented changes: {type(exc).__name__}"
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
    review_todo: list = []
    if review_found:
        from core.bots import method as review_method
        scope_now = await executors.run_in("bots", review_method.review_scope, workspace, policy)
        review_todo = review_work.reviewable(review_found, accepted, records, scope_now,
                                             since=tries_since)
        # what the input listed and this wake does not take up, on purpose: recorded, so it
        # no longer counts as outstanding (core.bots.review.handled)
        left = review_work.left_of(review_found, review_todo)
        if left:
            base[review_work.LEFT] = left
        left_follow = review_work.left_follow_ups(review_found, review_todo)
        if left_follow:
            base[review_work.LEFT_FOLLOW] = left_follow
    _PROGRESS[bot_id].update(total=len(threads) + len(review_todo), left=len(threads) + len(review_todo),
                             reviews=len(review_todo))
    open_items = await executors.run_in("bots", loops.normalize_items, summary["open_items"])
    # someone else's message matters only in a thread a waiting loop is about
    activity, unread = loops.relevant(loops.pending(bot_id, defn.inputs), open_items)
    loops.mark_done(bot_id, unread)
    # open loops and tracked items that are due get one reminder a day (no research)
    reminders = await executors.run_in("bots", loops.reminders_due, records, open_items, now)
    if state.measures:
        measures, measure_notes = await executors.run_in("bots", executor.run_measures, workspace,
                                                         defn, accepted)
    else:
        measures, measure_notes = {}, {}     # the scripts stay with the Host (core/bots/hosting)
    input_values, input_notes = await _input_measures(adapters, bot_id)
    measures, measure_notes = {**measures, **input_values}, {**measure_notes, **input_notes}
    if input_errors:
        # recorded, and the wake counts as failed (an input that stays broken is named in the
        # Bot's status and in Needs You); the digest still goes out
        base["input_errors"] = input_errors
    changed = bool(measures) and measures != summary["last_measures"]
    digest = await _digest(adapters, trigger, summary, today)
    by_id = {t.id: t for t in threads}
    weekly = await executors.run_in("bots", _weekly, records, measures, defn, now)
    ctx = executor.WakeContext(bot_id=bot_id, definition=defn, policy=policy,
                               workspace=workspace, wake_id=wake_id, today=today,
                               threads=by_id, open_items=open_items,
                               digest=digest, told=dict(summary.get("told") or {}),
                               record_fn=state.record_fn, proposal_fn=state.proposal_fn,
                               ladder=state.ladder, weekly=weekly,
                               open_escalations=list(summary.get("open_escalations") or []))
    # the permission ladder: the reply-class proposals due now (no model call; this
    # machine's own Bot only)
    ladder_rows = (await executor.review_reply_classes(ctx, records, summary["open_escalations"])
                   if state.ladder else [])
    if ladder_rows:
        base["ladder"] = ladder_rows

    def visibility_of(snapshot: dict):
        return lambda brain: snapshot.get(brain, OWNER_ONLY)
    # ③' the reviews, one change at a time: fetched, one sealed read-only session each, the
    # executor's checks and actions, one ledger record each (core.bots.review)
    review_rows: list[dict] = []
    review_failures: list[str] = []
    if review_todo:
        snapshot0 = state.visibility if state.visibility is not None else \
            await executors.run_in("bots", store.all_visibility)
        review_rows, review_failures = await review_work.review_threads(
            ctx, review_todo, adapter=review_adapter, accepted=accepted, goal=goal,
            records=records, visibility=visibility_of(snapshot0), since=tries_since)

    # one change that fails while others are reviewed never fails the wake: it uses up one
    # of its tries, and its own record says why (core.bots.review.wake_failed)
    review_broke = review_work.wake_failed(review_rows)

    def review_reason() -> str:
        done = sum(1 for r in review_rows if r.get("outcome") != "failed")
        parts = [f"{done} change(s) reviewed"] if done else []
        if review_failures and not review_broke:
            parts.append(f"{len(review_failures)} could not be reviewed: " + "; ".join(review_failures)[:200])
        stopped = [r["thread"] for r in review_rows if r.get("given_up")]
        if stopped:
            parts.append("not tried again: " + ", ".join(stopped)[:200])
        return "; ".join(parts)

    def review_failed() -> str:
        return "a review failed: " + "; ".join(review_failures)[:250]
    if not threads and not activity and not reminders:
        dm = await executor.send_wake_message(ctx) if digest or ctx.weekly or ctx.review_told else None
        # a message counts only once it went out: one that was built and not delivered
        # changed nothing (its digest and report go out again at the next wake)
        told = bool(dm and dm.get("delivered"))
        outcome = "done" if changed or told or events or ladder_rows or review_rows else "quiet"
        reason = review_reason() or ("the digest" if told and dm.get("digest") else "") or \
            ("the week's report" if told else "") or ("a reply-class proposal" if ladder_rows else "") \
            or ("measures changed" if changed else "") or \
            (f"{len(events)} event(s) new or changed" if events else "nothing new")
        if dm and not told:
            reason += f"; the message was not sent ({str(dm.get('why') or 'not delivered')[:120]})"
        if review_broke:
            outcome, reason = "failed", review_failed()
        if input_errors:
            outcome, reason = "failed", _input_failure(input_errors)
        await write("wake", **base, outcome=outcome, reason=reason, **_review_actions(review_rows),
                    measures=measures, measure_notes=measure_notes, cursors=cursors, dm=dm)
        return outcome

    context: dict[str, list] = {"units": [], "brains": [], "personal": [], "cognition": [],
                                "reads": [], "sessions": []}
    thread_rows = [{"thread": t.id, "input": t.input, "external": t.external} for t in threads]
    loop_rows: list[dict] = []
    research_at: list[dict] = []

    async def failed(reason: str) -> str:
        # the day's digest and the reminders need no model: they still go out (alone) when
        # a step failed, and the reminders are settled from that message
        ctx.notify, ctx.watched = [], []
        dm = await executor.send_wake_message(ctx)
        loop_rows.extend(await executor.settle_reminders(ctx))
        await write("wake", **base, outcome="failed", reason=reason[:300], **_review_actions(review_rows),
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
        reminders = await executors.run_in("bots", loops.reminders_due, records, ctx.open_items, now)
    executor.remind_loops(ctx, reminders, now)
    if not threads:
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
                   or review_rows else "quiet")
        reason = review_reason() or (f"{len(changes)} open-loop change(s)" if changes else
                  "the digest" if told_digest else
                  "the week's report" if told_weekly else
                  "a reply-class proposal" if ladder_rows else
                  "measures changed" if changed else "no open-loop change")
        if not_done:
            reason += f"; {not_done} not done"
        if review_broke:
            outcome, reason = "failed", review_failed()
        if input_errors:
            outcome, reason = "failed", _input_failure(input_errors)
        await write("wake", **base, outcome=outcome, reason=reason, **_review_actions(review_rows),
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

    # ③ research, one sealed session per group; the visibility read with the checked
    # records (a hosted Bot reads its machine's)
    snapshot = state.visibility if state.visibility is not None else \
        await executors.run_in("bots", store.all_visibility)

    def visibility(brain: str) -> str:
        return snapshot.get(brain, OWNER_ONLY)

    groups = research.groups_for(threads, ctx.facts, policy, visibility)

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
        # what a draft from this group may hold: the units it was given, every Brain its
        # session could read, every file it read and the person's own facts it was given
        # (kind, ref, thread; never the text) (policy._owner_only_used)
        record = {"units": result.context.get("units") or [],
                  "brains": [{"brain": b, "visibility": visibility(b)} for b in group.brains],
                  "reads": result.context.get("reads") or [],
                  "personal": [{"kind": p.get("kind"), "ref": p.get("ref"), "thread": p.get("thread")}
                               for p in result.context.get("personal") or () if isinstance(p, dict)]}
        for action in result.actions:
            if action.get("thread") is not None and action["thread"] not in group_ids:
                # an action on a thread of another group: decided against no context of
                # its own, so it is refused as a thread the research was not shown
                action = {**action, "thread": f"(not in this research) {action['thread']}"}
            proposals.append((action, record))

    # ⑤ executor (the wake's message goes out at its end), then the reminders it carried
    rows = await executor.execute_actions(ctx, proposals)
    loop_rows.extend(await executor.settle_reminders(ctx))
    failed_now = bool(input_errors or review_broke)
    reason = _input_failure(input_errors) if input_errors else \
        review_failed() if review_broke else \
        "; ".join(x for x in (f"{len(threads)} thread(s)", review_reason()) if x)
    await write("wake", **base, outcome="failed" if failed_now else "done", reason=reason,
                threads=thread_rows, facts=ctx.facts, brains=sorted({b for g in groups for b in g.brains}),
                context=context, notes=sum(len(v) for v in ctx.notes.values()),
                actions=[*review_rows, *rows], loops=loop_rows, research_at=research_at,
                measures=measures, measure_notes=measure_notes, cursors=cursors, dm=ctx.dm)
    return "failed" if failed_now else "done"
