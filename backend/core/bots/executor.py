"""⑤ The executor: the only part of a Bot that does anything (design §4, §6).

For each action research proposed, the executor asks ``policy.decide`` (a pure function
of the action, the reader's facts, its own record of what research's context held, and
the policy) and then:

- ``allow``: runs the action's backend function (``_ACTIONS``, one per action of
  ``policy.ACTIONS`` except ``send_reply``, which has none: sending stays the person's
  click in the app, and the two review actions, which ``core.bots.review`` takes on the
  change under review; research cannot propose those);
- ``hold``: runs nothing; the action is recorded as prepared for the person;
- ``refuse``: runs nothing; recorded with the reason.

The actions:

- ``draft_reply`` / ``close_aware_item`` — the thread's input adapter prepares a reply
  from the thread and the research notes for it (``inputs.InputAdapter.draft_reply``),
  or marks its item done; never a send;
- ``create_todo`` — a ToDo for the person (``todo_manager``, as ``ai_detected``, so its
  text goes through the manager's injection and credential gate);
- ``notify_self`` — the thread goes into the wake's one message to the person
  (``send_wake_message``);
- ``track_item`` / ``close_item`` — an ``open`` / ``close`` ledger record;
- ``draft_review`` / ``publish_review`` — a review's own two actions, taken on the change
  a review thread is by ``core.bots.review`` (decided here by ``policy.decide`` too, never
  proposed by research); the wake's message tells each review that needs the person;
- ``escalate`` / ``propose_policy_change`` / ``propose_sop_change`` — an ``escalation``
  ledger record (the SOP text kept as a proposal in the protected store), shown as the
  Bot's one Needs You REVIEW item; nothing changes until the person acts. Its id is the
  hash of what it asks (action, thread, summary, the SOP text), never of the wake: a wake
  run again asks an open one once.

Open loops (``core.bots.loops``) are written here too: ``run_loop_activity`` reads the
person's own messages with the tool-less reader (``reader.read_own_messages``) and opens
``promised`` / ``waiting`` loops, closes the ones the messages answer, and marks each
thread's queued activity processed (a thread the reader fails on stays queued, and is
dropped after ``loops.READ_ATTEMPTS``: the wake goes on). Each due loop gets its one
reminder of the day in two steps around the wake's one message: ``remind_loops`` decides
its ``notify_self`` by ``policy.decide`` with an empty research context and, when allowed,
puts the loop on the wake's message (``WakeContext.reminders``, a ``ReminderPlan``); after
the message, ``settle_reminders`` makes the follow-up ``draft_reply`` of a ``waiting`` loop
(decided the same way; a thread whose recipient class is unknown counts as external;
through the input's ``follow_up_draft`` when it has one: the Inbox's finds the thread's
newest item in any state, since the person's own message closed the one they answered) and
writes the loop's ``remind`` record, whose ``notify_self`` is the message's real outcome:
the delivery's result when the message was delivered with the loop's line in it, else
``not done: <why>``. An action that failed (or a message that did not go out) is tried
again at a later wake that day, one already settled today is not. ``close_loop`` is the
Bot page's close. ``close_item`` never closes a loop. A tracked item that is due gets
the same once-a-day reminder (``notify_self`` only); ``close_tracked`` is the Bot page's
close of one.
**The permission ladder** (``core.bots.ladder``, design §6.3 and §20, B5) runs here too, on
the Bot's own machine only (``WakeContext.ladder``: a wake hosted for another machine's Bot
proposes, demotes and sends nothing automatically, since the evidence, the approved classes
and the send path are the Host's):

- after an allowed ``draft_reply`` prepared a draft (its row carries ``draft``), the thread's
  input gives the draft's reply class (``reply_class``); ``ladder.auto_decision`` says
  whether that class is one the person approved and the draft may go (never when the
  research context held an owner-only Brain unit, or the ask is not one the class covers).
  Allowed: the input sends that draft through its own send path (``auto_send``: for the
  Inbox, ``core.inbox.send.send_prepared``, every check of a click, bound to the target the
  draft was made for), origin ``auto:bot:<id>``, after asking again with the policy as
  stored at that moment (a class demoted, a Bot paused, or a protected record changed,
  while the wake ran is not sent); an input that looks at the thread fresh may still keep
  it for the person (``held``: the Inbox's, for a thread whose newest message is not the
  class counterpart's);
  held: nothing is sent, the draft waits for the person. A send whose outcome is unknown
  counts as possibly sent: it is told and can be demoted like a sent one. Either way an ``auto_send`` row records it, and a reply that went out is
  told in the wake's message (``WakeContext.auto_sent``);
- ``review_reply_classes`` (the runner's pre-check) records each class proposal due
  (``ladder.proposals_due``) as an ``escalation`` with ``auto_class`` and ``sends``, only
  when the policy escalates ``policy-change-request``, and closes an open one whose run of
  unedited sends broke since (``evidence changed``);
- ``approve_class`` (the Bot page's approve route only) writes the class into the policy
  (``store.add_auto_class``) and closes its proposal; ``demote_class`` takes a class out at
  once (the page's demote, or ``demote_on_corrections``: the counterpart's next message
  after an automatic reply reads as a correction), with a ``class_change`` record of why.

**One message per wake** (``send_wake_message``, called at the end of
``execute_actions`` and, on a wake that ends before research, by the runner): the
person's direct message (``core.bots.dm``: fields and a link, and where a SwarmAI Slack bot
can receive the click a Send button under a line with a prepared draft, design §18; the
recipient from the owner resolver, built on the ``bots`` pool) holds the wake's digest (``WakeContext.digest``: what
needs the person today, design §8.2 A), then the open-loop reminders due
(``WakeContext.reminders``: who, what, due, the action and a link; no draft, and no Send
button, since a waiting loop's follow-up draft is made after the message), then the reviews
that wait for the person (``WakeContext.review_told``: the change, how many comments were
drafted or published, the findings only for them, why nothing was published, or that its
review failed its last try and is not tried again; numbers and ids, never a comment's
text), then each thread
to know: the replies the Bot sent itself, the ones ``notify_self`` named and the ones the
person watches (``WakeContext.watched``, §8.2 D). A thread is told
once per set of its facts (``facts_sha``; ``WakeContext.told``, from the ledger's earlier
delivered messages). Nothing to tell: no message. No owner id, a delivery that fails or
none set up: nothing is sent and the wake's record says why (``dm``); it never changes the
input's own state, and a reminder it carried is not done (``settle_reminders``).

It is also the only writer of the Bot's ledger (``record`` → ``ledger.append_record``;
a wake writes through its context, ``WakeContext.arecord``, on the ``bots`` pool and never
on the event loop, which for a Bot hosted on another machine is that machine's outbox,
appended here by the Host: core/bots/hosting)
and runs the Bot's measures (``run_measures``): a script runs only while its sha256 is
the one the person accepted, off the event loop, with a time limit and without the
credential variables (an allowlist of the environment), in the product's sandbox where
this machine has one (``core.bots.sandbox``; ``measure_sandbox`` says whether), and the
bytes that run are the bytes that were hashed; its last line of output is the value (a
JSON number). The page's
answers to an escalation (``close_escalation``, ``close_escalations_for_proposal``) are
ledger records too, so they are written here, and so are the person's choices on a review
Bot's Work page (``record_review_choice``).

Public: ``WakeContext``, ``execute_actions``, ``send_wake_message``, ``facts_sha``,
``record``, ``run_measures``, ``close_escalation``, ``close_escalations_for_proposal``,
``run_loop_activity``, ``ReminderPlan``, ``remind_loops``, ``settle_reminders``,
``close_loop``, ``review_reply_classes``,
``approve_class``, ``proposal_holds``, ``demote_class``, ``demote_on_corrections``,
``reply_class_view``,
``auto_origin``, ``measure_sandbox``, ``close_tracked``, ``record_review_choice``,
``MEASURE_TIMEOUT_S``.
"""
from __future__ import annotations

import functools
import hashlib
import json
import logging
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from core.bots import ladder, ledger
from core.bots.definition import BotDefinition, bot_dir, script_path
from core.bots.inputs import BotThread, adapter_for
from core.bots.policy import ALLOW, HOLD, PROPOSALS, Policy, decide

logger = logging.getLogger(__name__)

MEASURE_TIMEOUT_S = 60
TITLE_CHARS = 200
SUMMARY_CHARS = 300
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


@dataclass
class WakeContext:
    bot_id: str
    definition: BotDefinition
    policy: Policy
    workspace: Path
    wake_id: str
    today: date
    threads: dict[str, BotThread] = field(default_factory=dict)
    facts: dict[str, dict] = field(default_factory=dict)
    notes: dict[str, list[dict]] = field(default_factory=dict)   # by thread id
    open_items: list[dict] = field(default_factory=list)
    #: the wake's one message to the person (``send_wake_message``)
    notify: list[str] = field(default_factory=list)      # threads notify_self named
    watched: list[str] = field(default_factory=list)     # threads of watched people / projects
    digest: Optional[dict] = None                        # {kind, day, items: [DigestItem]}
    told: dict[str, str] = field(default_factory=dict)   # thread -> facts sha already told
    dm: Optional[dict] = None                            # what send_wake_message did
    auto_sent: list[str] = field(default_factory=list)   # threads the Bot replied to itself
    #: the open-loop reminders of this wake (``remind_loops``), until ``settle_reminders``
    reminders: Optional["ReminderPlan"] = None
    #: where the wake's records and SOP proposals go: this machine's ledger and protected
    #: store, or a hosted Bot's outbox on the machine it runs on (core/bots/hosted), from
    #: which its Host appends them to its own ledger
    record_fn: Optional[Callable[..., dict]] = None
    proposal_fn: Optional[Callable[[str, str, str], str]] = None
    #: the permission ladder runs (this machine's own Bot only: its evidence, approved
    #: classes and automatic sends are the Host's Inbox and protected store)
    ladder: bool = True
    #: the week's report this wake's message carries (``core.bots.report.week_due``):
    #: ``{"week": "2026-W49", "rows": [...]}``, None when it is not due
    weekly: Optional[dict] = None
    #: the escalations open when the wake began (one already asked is not asked again)
    open_escalations: list[dict] = field(default_factory=list)
    #: the reviews the wake's message tells (``core.bots.review``): each ``{thread,
    #: author, change, revision, comments, for_you, published, why}``, numbers and ids only
    review_told: list[dict] = field(default_factory=list)

    def record(self, kind: str, **fields: Any) -> dict:
        """Write one record (blocking: a wake calls ``arecord``)."""
        if self.record_fn is not None:
            return self.record_fn(self.bot_id, kind, **fields)
        return record(self.bot_id, kind, **fields)

    async def arecord(self, kind: str, **fields: Any) -> dict:
        """``record`` on the ``bots`` pool: a wake never writes on the event loop."""
        from core import executors
        return await executors.run_in("bots", functools.partial(self.record, kind, **fields))

    def add_proposal(self, text: str) -> str:
        if self.proposal_fn is not None:
            return self.proposal_fn(self.bot_id, text, self.wake_id)
        from core.bots import store
        return store.add_proposal(self.bot_id, text, wake=self.wake_id)

    def decision_facts(self) -> dict:
        return {"threads": {tid: {**(self.facts.get(tid) or {}), "external": t.external,
                                  "public": t.public}
                            for tid, t in self.threads.items()}}


def record(bot_id: str, kind: str, **fields: Any) -> dict:
    """Write one ledger record (the executor is the ledger's only writer)."""
    return ledger.append_record(bot_id, kind, **fields)


# ── the actions ──────────────────────────────────────────────────────────────

ActionFn = Callable[[WakeContext, dict], Awaitable[str]]


def _thread(ctx: WakeContext, action: dict) -> BotThread:
    return ctx.threads[action["thread"]]


async def _draft_reply(ctx: WakeContext, action: dict) -> str:
    from core.inbox.drafts import ResearchNote
    thread = _thread(ctx, action)
    adapter = adapter_for(thread.input)
    if adapter is None:
        return "not done: the thread's input is not connected"
    notes = [ResearchNote(text=n["text"], brain=n.get("brain") or "", unit=n.get("unit") or "")
             for n in ctx.notes.get(thread.id, [])]
    return await adapter.draft_reply(thread, notes)


async def _close_aware_item(ctx: WakeContext, action: dict) -> str:
    thread = _thread(ctx, action)
    adapter = adapter_for(thread.input)
    if adapter is None:
        return "not done: the thread's input is not connected"
    return await adapter.close_item(thread)


async def _create_todo(ctx: WakeContext, action: dict) -> str:
    from core.todo_manager import todo_manager
    from schemas.todo import ToDoCreate, ToDoSourceType
    title = " ".join(str((action.get("args") or {}).get("title") or "").split())[:TITLE_CHARS]
    if not title:
        return "not done: no title"
    thread = action.get("thread")
    todo = await todo_manager.create(ToDoCreate(
        workspace_id="", title=title, source=f"Bot {ctx.definition.name}"[:1000],
        source_type=ToDoSourceType.AI_DETECTED,
        linked_context=json.dumps({"type": "bot", "bot": ctx.bot_id, "thread": thread})))
    return f"ToDo {todo.id}"


def _dm_items(ctx: WakeContext, thread_ids: list[str]) -> list:
    from core.bots.dm import DMItem, open_link
    items = []
    for tid in thread_ids:
        thread, facts = ctx.threads[tid], ctx.facts.get(tid) or {}
        names = {p.id: p.name or p.id for p in thread.participants}
        who = ", ".join(names.get(p, p) for p in facts.get("people") or []) or \
            ", ".join(n for p, n in names.items() if not any(
                q.id == p and q.is_owner for q in thread.participants))
        what = " / ".join([str(facts.get("ask_kind") or "other"), *(facts.get("projects") or [])])
        # the item a prepared reply answers: the input's own handle names it (Inbox: item_id)
        reply_item = str((thread.ref or {}).get("item_id") or "")
        # the link opens that item only on a line about a reply that waits for the person
        # (the app opens it in 等你回复); any other line opens the Bot's work page
        needs_reply = bool(facts.get("needs_reply"))
        items.append(DMItem(who=who, what=what, due=str(facts.get("due") or ""),
                            action="reply" if needs_reply else "look",
                            link=open_link(ctx.bot_id, tid, reply_item if needs_reply else ""),
                            reply_item=reply_item))
    return items


_MEASURE_EN = {"handled_by_hand_share": "handled by hand", "misrouted": "misrouted",
               "stored_p90_s": "arrival to Inbox p90", "draft_ready_p90_s": "arrival to draft p90",
               "sent_unedited_share": "drafts sent unedited"}
_MEASURE_ZH = {"handled_by_hand_share": "你亲手处理的比例", "misrouted": "分错",
               "stored_p90_s": "到达到进 Inbox p90", "draft_ready_p90_s": "到达到草稿备好 p90",
               "sent_unedited_share": "草稿原样发出"}
_WEEKLY_EN = {"title": "{name} · this week's report", "line": "baseline {b} · this week {t}",
              "vs_baseline": "{d} vs baseline", "vs_last": "{d} vs last week", "none": "none"}
_WEEKLY_ZH = {"title": "{name} · 本周周报", "line": "基线 {b} · 本周 {t}",
              "vs_baseline": "比基线 {d}", "vs_last": "比上周 {d}", "none": "无"}


def _fmt_measure(unit: Optional[str], value: Optional[float], signed: bool = False) -> str:
    if value is None:
        return "—"
    sign = "+" if signed and value > 0 else ""
    if unit == "share":
        return f"{sign}{round(value * 100)}%"
    if unit == "seconds":
        return f"{sign}{round(value)} s" if abs(value) < 120 else f"{sign}{round(value / 60)} min"
    return f"{sign}{round(value, 2):g}"


def _weekly_title(ctx: WakeContext) -> str:
    from core.ui_language import text
    return text(_WEEKLY_EN, _WEEKLY_ZH, "title", name=ctx.definition.name)


def _weekly_dm_items(ctx: WakeContext, weekly: dict) -> list:
    """The message's lines for the week's report: each measure's baseline, this week and the
    change, numbers only (design 2026-12-01-bot-weekly-report §4); every line opens the Bot."""
    from core.bots.dm import DMItem, report_link
    from core.ui_language import text
    items = []
    for row in weekly.get("rows") or []:
        name, unit = str(row.get("measure")), row.get("unit")
        label = text(_MEASURE_EN, _MEASURE_ZH, name) if name in _MEASURE_EN else name
        base = row.get("baseline")
        line = text(_WEEKLY_EN, _WEEKLY_ZH, "line",
                    b=_fmt_measure(unit, base) if base is not None else text(_WEEKLY_EN, _WEEKLY_ZH, "none"),
                    t=_fmt_measure(unit, row.get("this_week")))
        if row.get("delta") is not None:
            key = "vs_baseline" if row.get("compare") == "baseline" else "vs_last"
            line += " · " + text(_WEEKLY_EN, _WEEKLY_ZH, key, d=_fmt_measure(unit, row["delta"], True))
        items.append(DMItem(who=label, what=line, due="", action="", link=report_link(ctx.bot_id)))
    return items


def _auto_dm_items(ctx: WakeContext, thread_ids: list[str]) -> list:
    """The message's lines for the replies the Bot sent itself: who and that it went, never
    its text (the person reads it in the Sent tab, and recalls it on the Bot page)."""
    from core.bots.dm import DMItem, open_link
    from core.ui_language import text
    items = []
    for tid in thread_ids:
        thread = ctx.threads[tid]
        who = ", ".join(_dm_text(p.name or p.id) for p in thread.participants if not p.is_owner)
        items.append(DMItem(who=who or "someone", what=text(_AUTO_EN, _AUTO_ZH, "what"),
                            due="", action=text(_AUTO_EN, _AUTO_ZH, "action"),
                            # sent already: nothing waits in the Inbox, the link opens the Bot
                            link=open_link(ctx.bot_id, tid)))
    return items


def _review_dm_items(ctx: WakeContext, reviews: list[dict]) -> list:
    """The message's lines for the reviews it tells (``core.bots.review``): the change, how
    many comments were drafted or published, how many findings only you hear about, and
    why nothing was published; numbers and ids, never a comment's text (the person reads
    those in the review system, and the findings for them on the Bot page)."""
    from core.bots.dm import DMItem, open_link
    from core.ui_language import text
    items = []
    for r in reviews:
        state = "given_up" if r.get("given_up") else "published" if r.get("published") else \
            "drafted" if r.get("drafted") else "kept" if r.get("kept") else "none"
        what = text(_REVIEW_EN, _REVIEW_ZH, state,
                    change=_dm_text(r.get("change")), rev=r.get("revision"),
                    n=int(r.get("given_up") or r.get("comments") or 0))
        if r.get("for_you"):
            what += text(_REVIEW_EN, _REVIEW_ZH, "for_you", n=int(r["for_you"]))
        if r.get("resolve_held"):
            what += text(_REVIEW_EN, _REVIEW_ZH, "resolve_held", n=int(r["resolve_held"]))
        if r.get("why"):
            what += " · " + _dm_text(str(r["why"])[:200])
        items.append(DMItem(who=_dm_text(r.get("author")) or "", what=what, due="",
                            action=text(_REVIEW_EN, _REVIEW_ZH, "action"),
                            link=open_link(ctx.bot_id, str(r.get("thread")))))
    return items


_REVIEW_EN = {"drafted": "review of {change} rev {rev}: {n} comment(s) drafted",
              "published": "review of {change} rev {rev}: {n} comment(s) published",
              "kept": "review of {change} rev {rev}: {n} comment(s) kept for you, not drafted",
              "none": "review of {change} rev {rev}: no comment written",
              "given_up": "review of {change} rev {rev}: failed {n} times, not tried again "
                          "until you resume the Bot",
              "for_you": "; {n} finding(s) for you only (lower confidence)",
              "resolve_held": "; {n} of its own comment(s) look fixed: resolve them yourself",
              "action": "look at it in the review system and on the Bot page"}
_REVIEW_ZH = {"drafted": "{change} 第 {rev} 版的评审：写好 {n} 条草稿评论",
              "published": "{change} 第 {rev} 版的评审：已发布 {n} 条评论",
              "kept": "{change} 第 {rev} 版的评审：{n} 条评论留给你，没写成草稿",
              "none": "{change} 第 {rev} 版的评审：没写评论",
              "given_up": "{change} 第 {rev} 版的评审：失败 {n} 次，恢复 Bot 之前不再重试",
              "for_you": "；另有 {n} 条只给你看（置信度较低）",
              "resolve_held": "；它自己的 {n} 条评论看来已解决，请你去标为已解决",
              "action": "在评审系统和 Bot 页上看"}


_AUTO_EN = {"what": "replied for you automatically (a class you approved)",
            "action": "read it in Sent; demote on the Bot page if it was wrong"}
_AUTO_ZH = {"what": "已自动替你回复（你批准过的类别）",
            "action": "在已发里看；不对就在 Bot 页降级"}


async def _notify_self(ctx: WakeContext, action: dict) -> str:
    thread = action.get("thread")
    ids = [thread] if thread else [tid for tid, f in ctx.facts.items() if f.get("needs_reply")]
    if not ids:
        return "not done: nothing to tell"
    for tid in ids:
        if tid not in ctx.notify:
            ctx.notify.append(tid)
    return NOTIFY_PENDING


#: a notify_self row's result until the wake's message went out (then: its result)
NOTIFY_PENDING = "in this wake's message"


def facts_sha(facts: dict) -> str:
    """What a thread was told with: the facts the message shows, hashed. New facts (a new
    due date, now waiting on a reply) tell it again."""
    shown = {k: facts.get(k) for k in ("needs_reply", "ask_kind", "due", "projects")}
    shown["lane"] = (facts.get("input") or {}).get("lane") if isinstance(facts.get("input"), dict) else None
    return hashlib.sha256(json.dumps(shown, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:12]


def _digest_items(ctx: WakeContext) -> list:
    """The digest's lines. An item with no reason says what it waits for, never the
    message's own words (a direct message carries no quote). An event (an item with a
    title) is its local time and title only."""
    from core.bots.dm import DMItem, open_link
    from core.ui_language import text
    items = []
    for rank, it in enumerate((ctx.digest or {}).get("items") or [], start=1):
        if it.title:
            items.append(DMItem(who="", what=f"{rank}. {it.at} {it.title}".replace("  ", " "),
                                due="", action="", link=open_link(ctx.bot_id, it.thread)))
            continue
        reason = it.reason or text(_REASON_EN, _REASON_ZH, it.action if it.action in _REASON_EN else "look")
        reply_item = str(getattr(it, "reply_item", "") or "")
        # the item only on a line that waits on a reply (the app opens it in 等你回复)
        link_item = reply_item if it.action == "reply" else ""
        items.append(DMItem(who=it.who, what=f"{rank}. {reason}", due=it.due, action=it.action,
                            link=open_link(ctx.bot_id, it.thread, link_item), reply_item=reply_item))
    return items


_REASON_EN = {"reply": "waits on your reply", "look": "needs something from you"}
_REASON_ZH = {"reply": "在等你回复", "look": "需要你处理"}


def _title(ctx: WakeContext, digest_n: int, notice_n: int, loops_n: int = 0) -> str:
    """The message's title: the digest's when it has one, else the threads to know; the
    open-loop reminders it carries are named after it, or alone when there is nothing else."""
    from core.ui_language import text
    name = ctx.definition.name
    kind = (ctx.digest or {}).get("kind") if digest_n else None
    if kind:
        title = text(_TITLE_EN, _TITLE_ZH, kind, name=name, n=digest_n)
    elif notice_n or not loops_n:
        title = text(_TITLE_EN, _TITLE_ZH, "notice", name=name, n=notice_n)
    else:
        return text(_TITLE_EN, _TITLE_ZH, "loops", name=name, n=loops_n)
    return text(_TITLE_EN, _TITLE_ZH, "and_loops", title=title, n=loops_n) if loops_n else title


_TITLE_EN = {"morning": "{name} · today, {n} need you", "update": "{name} · today's list changed ({n})",
             "notice": "{name} · {n} to know", "loops": "{name} · open loops: {n}",
             "and_loops": "{title} · open loops: {n}"}
_TITLE_ZH = {"morning": "{name} · 今天要你处理 {n} 件", "update": "{name} · 今天的清单变了（{n} 件）",
             "notice": "{name} · {n} 件要知道", "loops": "{name} · 没闭环的事 {n} 件",
             "and_loops": "{title} · 没闭环的事 {n} 件"}


async def send_wake_message(ctx: WakeContext) -> Optional[dict]:
    """The wake's one message to the person (module docstring); the ``dm`` entry of the
    wake's ledger record, None when there was nothing to tell. Never raises."""
    from core import executors
    from core.bots.dm import MAX_ITEMS, DMUnavailable, build_owner_dm, deliver
    # an automatic reply is always told (it is news, whatever was told before), once
    auto = [tid for tid in dict.fromkeys(ctx.auto_sent) if tid in ctx.threads]
    candidates = [t for t in dict.fromkeys([*ctx.notify, *ctx.watched]) if t not in auto]
    shas = {tid: facts_sha(ctx.facts.get(tid) or {}) for tid in [*candidates, *auto]
            if tid in ctx.threads}
    new = [tid for tid in candidates if tid in shas and ctx.told.get(tid) != shas[tid]]
    digest = ctx.digest if (ctx.digest or {}).get("items") else None
    in_digest = {it.thread for it in digest["items"]} if digest else set()
    told = [*new, *auto]                # a thread in the digest is told there, once
    new = [tid for tid in new if tid not in in_digest]
    loops_told = ctx.reminders.told() if ctx.reminders is not None else []
    entry: dict = {"built": False, "delivered": False, "why": "", "result": "",
                   "threads": new, "told": {}, "digest": None}
    if auto:
        entry["auto"] = auto
    weekly = ctx.weekly if (ctx.weekly or {}).get("rows") else None
    reviews = [r for r in ctx.review_told if r.get("thread") in ctx.threads]
    if not new and not digest and not auto and not loops_told and not weekly and not reviews:
        ctx.dm = None
        return None
    if reviews:
        entry["reviews"] = [r["thread"] for r in reviews]
    digest_n = len(digest["items"]) if digest else 0
    if digest:
        entry["digest"] = {"kind": digest["kind"], "day": digest.get("day"),
                           "threads": [it.thread for it in digest["items"]],
                           "structured": list(digest.get("structured") or [])}
    if loops_told:
        # the reminders whose line the message holds in full (each digest item is one line
        # before them); one folded into "+N more" was not shown, so it is not done
        entry["reminders"] = [str(loop["item"]) for loop in loops_told[:max(0, MAX_ITEMS - digest_n)]]

    def build():
        # the lines and the title read the app language, the resolver the database: off the loop
        drafts = ctx.reminders.drafts if ctx.reminders is not None else {}
        items = (_digest_items(ctx)
                 + [_loop_dm_item(ctx, loop, getattr(drafts.get(str(loop["item"])), "verdict", None)
                                  == ALLOW) for loop in loops_told]
                 + _auto_dm_items(ctx, auto) + _review_dm_items(ctx, reviews) + _dm_items(ctx, new))
        # the week's report goes last: the message's own news first, then the numbers
        news = len(items)
        items += _weekly_dm_items(ctx, weekly) if weekly else []
        entry["lines"] = len(items)
        # the report counts as told only when all its lines fit (the message holds MAX_ITEMS;
        # lines past it fold into "+N more"), or when it is alone in the message: longer
        # than one message, it never fits, and its link opens the whole table
        entry["weekly_shown"] = bool(weekly) and (len(items) <= MAX_ITEMS or news == 0)
        if not (digest_n or new or auto or loops_told or reviews):
            title = _weekly_title(ctx)
        else:
            title = _title(ctx, digest_n, len(new) + len(auto) + len(reviews), len(loops_told))
        return build_owner_dm(items, title=title, bot=ctx.bot_id)
    try:
        message = await executors.run_in("bots", build)
    except DMUnavailable as exc:
        entry["why"] = str(exc)
        ctx.dm = entry
        return entry
    except Exception as exc:  # noqa: BLE001 — a message that cannot be built is not sent
        logger.warning("bots: %s message not built", ctx.bot_id, exc_info=True)
        entry["why"] = f"the message could not be built ({type(exc).__name__})"
        ctx.dm = entry
        return entry
    entry.update(built=True, recipient=message.recipient,
                 text_sha=hashlib.sha256(message.text.encode("utf-8")).hexdigest()[:12])
    try:
        result = str(await deliver(message))[:300]
    except Exception as exc:  # noqa: BLE001 — recorded; the input's own state is not touched
        logger.warning("bots: %s message not delivered (%s)", ctx.bot_id, type(exc).__name__)
        result = f"not sent: {type(exc).__name__}"
    entry["result"] = result
    entry["delivered"] = result.startswith("sent")
    if entry["delivered"]:
        entry["told"] = {tid: shas[tid] for tid in told}
        if weekly and entry.get("weekly_shown"):
            # recorded only once delivered and shown whole: a message that did not go out,
            # or had no room for it, carries the report again at the next wake
            # (core.bots.report.week_due). The table it carried is kept with it, in the
            # same record, for looking back (report.history; design
            # 2026-12-01-bots-entry-closeout §5.4): never computed again
            entry["report_week"] = weekly["week"]
            entry["report_snapshot"] = {"v": 1, "week": weekly["week"],
                                        "since": weekly.get("since"), "until": weekly.get("until"),
                                        "rows": list(weekly.get("rows") or [])}
    else:
        entry["why"] = result
    ctx.dm = entry
    return entry


async def _track_item(ctx: WakeContext, action: dict) -> str:
    args = action.get("args") or {}
    what = " ".join(str(args.get("what") or "").split())[:SUMMARY_CHARS]
    if not what:
        return "not done: nothing to track"
    due = args.get("due") if isinstance(args.get("due"), str) and _DATE_RE.fullmatch(args["due"]) else ""
    item = hashlib.sha256(f"{action['thread']}\n{what}".encode("utf-8")).hexdigest()[:12]
    if any(i.get("item") == item for i in ctx.open_items):
        return f"already tracked ({item})"
    await ctx.arecord("open", item=item, thread=action["thread"], what=what, due=due, wake=ctx.wake_id)
    return f"tracking {item}"


async def _close_item(ctx: WakeContext, action: dict) -> str:
    item = (action.get("args") or {}).get("item")
    if not any(i.get("item") == item for i in ctx.open_items):
        return "not done: no such open item"
    if any(i.get("item") == item and i.get("loop") for i in ctx.open_items):
        return "not done: an open loop closes from its thread or on the Bot page"
    await ctx.arecord("close", item=item, wake=ctx.wake_id)
    return f"closed {item}"


async def _escalate(ctx: WakeContext, action: dict) -> str:
    from core import executors
    args = action.get("args") or {}
    summary = " ".join(str(args.get("summary") or "").split())[:SUMMARY_CHARS]
    text = ""
    if action["action"] == "propose_sop_change":
        text = str(args.get("text") or "")
        if not text.strip():
            return "not done: no SOP text"
        summary = summary or "a new SOP to accept"
    if not summary:
        return "not done: nothing to ask"
    # keyed on what is asked, never on the wake: a wake run again (a failed one sees the
    # same threads) asks the same thing once
    text_sha = hashlib.sha256(text.encode("utf-8")).hexdigest() if text else ""
    escalation = hashlib.sha256(
        f"{action['action']}\n{action.get('thread') or ''}\n{summary}\n{text_sha}".encode("utf-8")
    ).hexdigest()[:12]
    if any(e.get("escalation") == escalation for e in ctx.open_escalations):
        return f"already waiting for the person ({escalation})"
    proposal = await executors.run_in("bots", ctx.add_proposal, text) if text else None
    rec = await ctx.arecord("escalation", escalation=escalation, asks=PROPOSALS[action["action"]],
                            summary=summary, thread=action.get("thread"), proposal=proposal,
                            wake=ctx.wake_id)
    ctx.open_escalations.append(rec)
    return f"waiting for the person ({escalation})"


def close_escalation(bot_id: str, escalation: str, why: str) -> bool:
    """The person answered or dismissed *escalation* on the Bot page: an
    ``escalation_closed`` record (Needs You then drops it). False when it is not open."""
    if not any(e.get("escalation") == escalation for e in ledger.summary(bot_id)["open_escalations"]):
        return False
    record(bot_id, "escalation_closed", escalation=escalation, why=why)
    return True


def close_escalations_for_proposal(bot_id: str, proposal: str) -> int:
    """The person accepted SOP proposal *proposal*: close the escalations that asked for it."""
    n = 0
    for e in ledger.summary(bot_id)["open_escalations"]:
        if e.get("proposal") == proposal:
            record(bot_id, "escalation_closed", escalation=e["escalation"], why="accepted")
            n += 1
    return n


# ── open loops (core.bots.loops) ─────────────────────────────────────────────

def _loop_id(*parts: str) -> str:
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:12]


def _answers(loop: dict, activity) -> bool:
    """Whether *activity* (someone else's message) answers waiting *loop*."""
    from core.bots.loops import _parse
    since = _parse(loop.get("since"))
    if since is None or activity.at <= since:
        return False
    to = str(loop.get("to") or "").strip().lower()
    return not to or activity.author_id.strip().lower() == to


def _same_what(a: object, b: object) -> bool:
    return " ".join(str(a or "").split()).casefold() == " ".join(str(b or "").split()).casefold()


def _dm_text(value: object) -> str:
    """A DM field from text someone else may have chosen (a display name, the reader's
    words): no ``<`` / ``>``, so it cannot make a Slack link or mention."""
    return str(value or "").replace("<", "‹").replace(">", "›")


async def _close_loop_record(ctx: WakeContext, loop: dict, why: str, rows: list[dict]) -> None:
    await ctx.arecord("close", item=loop["item"], why=why, by="thread", wake=ctx.wake_id)
    rows.append({"item": loop["item"], "loop": loop.get("loop"), "thread": loop.get("thread"),
                 "change": "closed", "why": why})


async def run_loop_activity(ctx: WakeContext, entries: list, records: list[dict], *,
                            tz=None, ask: Optional[Any] = None) -> list[dict]:
    """Open and close loops from the queued thread activity *entries* (``(seq,
    ThreadActivity)``, ``loops.pending``), one thread at a time; *records* is the ledger
    as the wake read it. Returns one row per change, and one per thread the reader failed
    on (``not read``, or ``dropped`` after ``loops.READ_ATTEMPTS``). Never raises for a
    reader failure: the thread stays queued and the next thread is read."""
    from core.bots import loops
    from core.bots.inputs import BotMessage, Participant
    from core.bots.reader import read_own_messages
    from core import executors
    rows: list[dict] = []
    open_loops = {i["item"]: dict(i) for i in loops.loop_items(ctx.open_items)}
    known = await executors.run_in("bots", _opened_items, records)
    by_thread: dict[tuple[str, str], list] = {}
    for seq, activity in entries:
        by_thread.setdefault((activity.input, activity.thread), []).append((seq, activity))
    for (input_kind, tid), acts in by_thread.items():
        acts.sort(key=lambda e: e[1].at)

        def on_thread(kind: str) -> list[dict]:
            return [loop for loop in open_loops.values() if loop.get("loop") == kind
                    and loop.get("thread") == tid and loop.get("input") == input_kind]
        for _seq, activity in acts:
            if activity.own:
                continue
            for loop in on_thread(loops.WAITING):
                if _answers(loop, activity):
                    await _close_loop_record(ctx, loop, f"{activity.author_name or activity.author_id} replied", rows)
                    open_loops.pop(loop["item"], None)
        own = [a for _s, a in acts if a.own]
        if own:
            last = own[-1]
            owners = list(dict.fromkeys(a.author_id for a in own))
            people = [Participant(id=o, name="", is_owner=True) for o in owners]
            others: dict[str, Participant] = {}
            if last.counterpart is not None and last.counterpart.id not in owners:
                others[last.counterpart.id] = last.counterpart
            for _s, a in acts:
                if not a.own and a.author_id not in owners and a.author_id not in others:
                    others[a.author_id] = Participant(id=a.author_id, name=a.author_name)
            people.extend(others.values())
            names = {p.id: p.name or p.id for p in people}
            promised = {loop["item"]: {"what": loop.get("what"), "to": loop.get("to"),
                                       "due": loop.get("due")} for loop in on_thread(loops.PROMISED)}
            thread = BotThread(id=tid, input=input_kind, title=last.title,
                               messages=tuple(BotMessage(author_id=a.author_id, text=a.text, at=a.at)
                                              for a in own),
                               participants=tuple(people), public=last.public, ref=dict(last.ref))
            try:
                facts = await read_own_messages(thread, promised, tz, ask=ask)
            except Exception as exc:  # noqa: BLE001 — this thread stays queued, the rest goes on
                logger.warning("bots: %s reader failed on own messages of %s", ctx.bot_id, tid,
                               exc_info=True)
                dropped = loops.read_failed(ctx.bot_id, [s for s, _a in acts])
                rows.append({"thread": tid, "change": "dropped" if dropped else "not read",
                             "why": f"reading your own messages failed ({type(exc).__name__})"})
                continue
            for item in facts["done"]:
                if item in open_loops:
                    await _close_loop_record(ctx, open_loops.pop(item), "done, from your later message", rows)
            default_to = next(iter(others)) if len(others) == 1 else ""
            base = {"thread": tid, "input": input_kind, "owner": last.author_id,
                    "since": last.at.isoformat(), "title": last.title[:TITLE_CHARS],
                    "ref": dict(last.ref), "external": last.external, "public": last.public,
                    "wake": ctx.wake_id}
            for c in facts["commitments"]:
                to = c["to"] if c["to"] and c["to"] not in owners else default_to
                item = "p-" + _loop_id(loops.PROMISED, input_kind, tid, last.message_id, c["what"])
                if item in known:
                    continue
                if any(_same_what(p.get("what"), c["what"]) and (p.get("to") or "") == to
                       for p in on_thread(loops.PROMISED)):
                    continue        # the same promise, said again: still the one loop
                known.add(item)
                row = {**base, "item": item, "loop": loops.PROMISED, "what": c["what"],
                       "due": c["due"], "to": to, "to_name": names.get(to, "") if to else ""}
                await ctx.arecord("open", **row)
                open_loops[item] = row
                rows.append({"item": item, "loop": loops.PROMISED, "thread": tid, "change": "opened",
                             "due": c["due"]})
            owner_last = acts[-1][1].own
            if owner_last and facts["ask_kind"] in loops.ASKING and not on_thread(loops.WAITING):
                to = last.counterpart.id if last.counterpart is not None else default_to
                item = "w-" + _loop_id(loops.WAITING, input_kind, tid, last.message_id)
                if item not in known:
                    known.add(item)
                    what = facts.get("asked") or last.title[:SUMMARY_CHARS] or facts["ask_kind"]
                    row = {**base, "item": item, "loop": loops.WAITING, "what": what, "due": "",
                           "ask_kind": facts["ask_kind"], "to": to or "",
                           "to_name": names.get(to, "") if to else ""}
                    await ctx.arecord("open", **row)
                    open_loops[item] = row
                    rows.append({"item": item, "loop": loops.WAITING, "thread": tid,
                                 "change": "opened"})
        loops.mark_done(ctx.bot_id, [s for s, _a in acts])
    ctx.open_items = [i for i in ctx.open_items if not i.get("loop")] + list(open_loops.values())
    return rows


def _opened_items(records: list[dict]) -> set[str]:
    return {str(r.get("item")) for r in records if r.get("kind") == "open"}


def _loop_dm_item(ctx: WakeContext, loop: dict, drafted: bool = False):
    """A reminder's line in the wake's message: fields and a link, no draft and no
    ``reply_item`` (a waiting loop's follow-up draft is made after the message, so the line
    says one follows only when *drafted*: the policy allows it)."""
    from core.bots.dm import DMItem, open_link
    from core.ui_language import text
    kind = loop.get("loop") if loop.get("loop") in ("waiting", "promised") else "tracked"
    action = "drafted_action" if kind == "waiting" and drafted else kind + "_action"
    who = _dm_text(loop.get("to_name") or loop.get("to")
                   or ("" if kind == "tracked" else text(_LOOP_EN, _LOOP_ZH, "someone")))
    return DMItem(who=who, what=text(_LOOP_EN, _LOOP_ZH, kind) + _dm_text(loop.get("what")),
                  due=_dm_text(loop.get("due")), action=text(_LOOP_EN, _LOOP_ZH, action),
                  link=open_link(ctx.bot_id, str(loop.get("thread") or "")))


_LOOP_EN = {"waiting": "waiting for an answer: ", "promised": "you promised: ",
            "tracked": "due: ",
            "waiting_action": "follow up", "drafted_action": "follow up (a draft follows in SwarmAI)",
            "promised_action": "deliver it", "tracked_action": "look at it", "someone": "someone"}
_LOOP_ZH = {"waiting": "在等回复：", "promised": "你答应过：", "tracked": "到期：",
            "waiting_action": "跟进", "drafted_action": "跟进（催问草稿随后在 SwarmAI 里备好）",
            "promised_action": "记得兑现", "tracked_action": "看一下", "someone": "某人"}


async def _follow_up_draft(ctx: WakeContext, loop: dict, now) -> str:
    from core.bots import loops
    from core.inbox.drafts import ResearchNote
    adapter = adapter_for(str(loop.get("input") or ""))
    if adapter is None:
        return "not done: the thread's input is not connected"
    since = loops._parse(loop.get("since"))
    days = round(loops.working_seconds(since, now) / 86400, 1) if since is not None else 0
    asked = since.astimezone(now.tzinfo).date().isoformat() if since is not None else "earlier"
    who = loop.get("to_name") or loop.get("to") or "them"
    note = ResearchNote(text=(f"A follow-up: on {asked} the person asked {who}: "
                              f"{loop.get('what') or ''}. There has been no answer for {days} "
                              f"working days. Prepare a short, friendly follow-up in this thread."))
    thread = loops.loop_thread(loop)
    thread = replace(thread, ref={**thread.ref, "bot": ctx.bot_id})
    follow_up = getattr(adapter, "follow_up_draft", None)
    if callable(follow_up):
        # the input's own path: the thread's newest item in any state (the person's own
        # reply closed the one they answered), once per loop
        return await follow_up(thread, [note], str(loop.get("item") or ""))
    return await adapter.draft_reply(thread, [note])


@dataclass
class ReminderPlan:
    """The open-loop reminders of one wake: every loop due (``loops.reminders_due``), the
    policy's decision on ``notify_self`` for them, and when they were planned. Kept on the
    ``WakeContext`` from ``remind_loops`` until ``settle_reminders`` writes their records."""
    loops: list[dict]
    notify: Any                     # policy.Decision
    now: datetime
    #: the policy's decision on each ``waiting`` loop's follow-up ``draft_reply`` not
    #: settled today, by loop item (the line says a draft follows only when allowed)
    drafts: dict = field(default_factory=dict)
    settled: bool = False

    def told(self) -> list[dict]:
        """The loops the wake's message tells: ``notify_self`` allowed and not settled
        today yet."""
        if self.notify.verdict != ALLOW:
            return []
        return [loop for loop in self.loops if "notify_self" not in (loop.get("settled") or ())]


def remind_loops(ctx: WakeContext, due_loops: list[dict], now) -> None:
    """Plan the one reminder of the day for each loop in *due_loops*
    (``loops.reminders_due``): ``notify_self`` for them all, as the policy decides; when it
    is allowed, each loop not settled today is a line of the wake's one message
    (``send_wake_message``). Nothing is sent or recorded here: ``settle_reminders`` writes
    the records once the message's outcome is known."""
    if not due_loops:
        ctx.reminders = None
        return
    notify = decide({"action": "notify_self"}, {"threads": {}}, {"units": []}, ctx.policy)
    drafts = {str(loop["item"]): _draft_decision(ctx, loop) for loop in due_loops
              if loop.get("loop") == "waiting" and "draft_reply" not in (loop.get("settled") or ())}
    ctx.reminders = ReminderPlan(loops=list(due_loops), notify=notify, now=now, drafts=drafts)


def _draft_decision(ctx: WakeContext, loop: dict):
    """The policy's decision on a waiting loop's follow-up ``draft_reply`` (an input that
    does not know the recipient class, None, counts as external)."""
    tid = str(loop.get("thread") or "")
    return decide({"action": "draft_reply", "thread": tid},
                  {"threads": {tid: {"external": loop.get("external") is not False,
                                     "public": bool(loop.get("public"))}}},
                  {"units": []}, ctx.policy)


def _reminder_result(ctx: WakeContext, loop: dict) -> str:
    """An allowed reminder's ``notify_self`` result: the delivery's result line when the
    wake's message was delivered with the loop's line in it; else ``not done`` and why, so
    a later wake that day tries again (``loops.failed_result``, ``REMIND_ATTEMPTS``)."""
    sent = ctx.dm
    if not sent:
        return "not done: the wake's message was not sent"
    if str(loop.get("item")) not in (sent.get("reminders") or ()):
        return "not done: the wake's message had no room for it"
    if sent.get("delivered"):
        return str(sent.get("result") or "sent")
    return f"not done: {sent.get('why') or sent.get('result') or 'the message was not sent'}"


async def settle_reminders(ctx: WakeContext) -> list[dict]:
    """After the wake's message (``send_wake_message``): for each loop of the wake's
    ``ReminderPlan``, a follow-up draft per ``waiting`` loop as the policy decides, and a
    ``remind`` record whose ``notify_self`` follows the message's real outcome
    (``_reminder_result``). Returns one row per loop; runs once per plan."""
    plan = ctx.reminders
    if plan is None or plan.settled:
        return []
    plan.settled = True
    now, notify = plan.now, plan.notify
    day = now.date().isoformat()
    rows = []
    for loop in plan.loops:
        settled = set(loop.get("settled") or ())
        actions = []
        if "notify_self" not in settled:
            result = _reminder_result(ctx, loop) if notify.verdict == ALLOW else \
                "prepared for the person" if notify.verdict == HOLD else ""
            actions.append({"action": "notify_self", "verdict": notify.verdict,
                            "reason": notify.reason, "result": result[:300]})
        if loop.get("loop") == "waiting" and "draft_reply" not in settled:
            # the decision the message's line was worded from (remind_loops)
            draft = plan.drafts.get(str(loop["item"])) or _draft_decision(ctx, loop)
            result = ""
            if draft.verdict == ALLOW:
                try:
                    result = str(await _follow_up_draft(ctx, loop, now))[:300]
                except Exception as exc:  # noqa: BLE001 — recorded
                    logger.warning("bots: %s follow-up draft failed", ctx.bot_id, exc_info=True)
                    result = f"error: {type(exc).__name__}"
            elif draft.verdict == HOLD:
                result = "prepared for the person"
            actions.append({"action": "draft_reply", "verdict": draft.verdict,
                            "reason": draft.reason, "result": result})
        await ctx.arecord("remind", item=loop["item"], day=day, why=loop.get("why", ""),
                          actions=actions, wake=ctx.wake_id)
        rows.append({"item": loop["item"], "loop": loop.get("loop"), "thread": loop.get("thread"),
                     "change": "reminded", "why": loop.get("why", ""), "actions": actions})
    return rows


def close_tracked(bot_id: str, item: str, why: str, *, by: str) -> bool:
    """The person closed tracked item *item* (an open item that is not a loop: what
    research asked to keep track of) on the Bot page: a ``close`` record with the decider
    *by* (the route's caller label: ``person``) and *why*. False when no such item is
    open, or it is an open loop (``close_loop`` closes those). Blocking."""
    open_items = ledger.summary(bot_id)["open_items"]
    if not any(i.get("item") == item and not i.get("loop") for i in open_items):
        return False
    record(bot_id, "close", item=item, why=str(why)[:300], by=by)
    return True


def record_review_choice(bot_id: str, item: str, choice: str, *, by: str,
                         todo: Optional[str] = None) -> Optional[dict]:
    """The person's choice about one comment or kept item of a review Bot's Work page
    (``review_table`` module docstring, choices): a ``review_choice`` record with the
    decider *by* (the route's caller label: ``person``). None when the table offers no
    such item, or *choice* does not fit it (``no_follow`` and ``todo`` are for a blocking
    comment, ``ignore`` and ``sent`` for an item kept for the person). Blocking."""
    from core.bots import review_live, review_table
    known = review_table.items(ledger.read_ledger(bot_id), review_live.load(bot_id)).get(item)
    fits = {"blocking": ("no_follow", "todo"), "kept": ("ignore", "sent"), "for_you": ("ignore", "sent")}
    if known is None or choice not in fits.get(known["kind"], ()):
        return None
    return record(bot_id, "review_choice", item=item, key=known["key"], choice=choice, by=by,
                  todo=str(todo)[:100] if todo else None)


def close_loop(bot_id: str, item: str, why: str, *, by: str) -> bool:
    """The person closed open loop *item* on the Bot page: a ``close`` record with the
    decider *by* (the route's caller label: ``person``). False when no such loop is open."""
    from core.bots import loops
    if not any(i.get("item") == item for i in loops.loop_items(ledger.summary(bot_id)["open_items"])):
        return False
    record(bot_id, "close", item=item, why=why, by=by)
    return True


_ACTIONS: dict[str, ActionFn] = {
    "draft_reply": _draft_reply,
    "close_aware_item": _close_aware_item,
    "create_todo": _create_todo,
    "notify_self": _notify_self,
    "track_item": _track_item,
    "close_item": _close_item,
    "escalate": _escalate,
    "propose_policy_change": _escalate,
    "propose_sop_change": _escalate,
}


#: an input's draft_reply result naming the draft it made (core.inbox.bot_input)
_DRAFT_RE = re.compile(r"draft prepared \(([A-Za-z0-9_\-]{1,64})\)")


def auto_origin(bot_id: str) -> str:
    """The send origin of a Bot's automatic reply (``inbox_sends.origin``)."""
    return f"auto:bot:{bot_id}"


async def _auto_send(ctx: WakeContext, action: dict, draft_id: str,
                     context_record: dict) -> Optional[dict]:
    """The ladder's step after a draft was prepared (module docstring): None when the
    draft's class is not approved, else the ``auto_send`` row. Never raises."""
    thread = _thread(ctx, action)
    adapter = adapter_for(thread.input)
    class_fn = getattr(adapter, "reply_class", None)
    send_fn = getattr(adapter, "auto_send", None)
    if not ctx.ladder or not callable(class_fn) or not callable(send_fn) \
            or not ctx.policy.auto_classes:
        return None
    try:
        cls = await class_fn(thread, draft_id)
    except Exception:  # noqa: BLE001 — no class: the draft waits for the person
        logger.warning("bots: %s reply class of %s unreadable", ctx.bot_id, draft_id, exc_info=True)
        return None
    ask_kind = (ctx.facts.get(thread.id) or {}).get("ask_kind")
    decision = ladder.auto_decision(cls, ask_kind, context_record, ctx.policy,
                                    thread_external=thread.external)
    if decision is None:
        return None
    names = {p.id: p.name for p in thread.participants}
    row = {"action": "auto_send", "thread": thread.id, "verdict": decision.verdict,
           "reason": decision.reason, "result": "", "class": cls.id, "draft": draft_id,
           "send": None, "who": names.get(cls.counterpart) or cls.counterpart}
    if decision.verdict == ALLOW:
        # the policy as stored now: a class the person demoted (or a Bot they paused) while
        # this wake ran is not sent
        decision = await _still_allowed(ctx, cls, ask_kind, context_record, thread.external)
        row.update(verdict=decision.verdict, reason=decision.reason)
    if decision.verdict != ALLOW:
        row["result"] = "prepared for the person"
        return row
    try:
        out = await send_fn(thread, draft_id, auto_origin(ctx.bot_id))
        if out.get("held"):
            # the input looked at the thread fresh and keeps it for the person (a thread
            # class whose newest message is not the counterpart's)
            row.update(verdict=HOLD, reason=str(out["held"])[:300], result="prepared for the person")
            return row
        row["result"], row["send"] = str(out.get("result") or "")[:300], out.get("send")
    except Exception as exc:  # noqa: BLE001 — recorded; the draft still waits for the person
        logger.warning("bots: %s automatic send failed", ctx.bot_id, exc_info=True)
        row["result"] = f"error: {type(exc).__name__}"
    if row["result"].startswith(ladder.MAYBE_SENT):
        ctx.auto_sent.append(thread.id)
    return row


async def _still_allowed(ctx: WakeContext, cls, ask_kind, context_record,
                         thread_external: bool):
    from core import executors
    from core.bots import store
    from core.bots.policy import Decision

    def read():
        from core.bots import record_hashes
        # the records as they are now, checked: one rewritten while the wake ran stops it
        return (store.get_policy(ctx.bot_id), store.is_paused(ctx.bot_id),
                record_hashes.changed(ctx.bot_id))
    try:
        policy, paused, changed = await executors.run_in("bots", read)
    except Exception:  # noqa: BLE001 — cannot tell (RecordsUnchecked too): not sent
        logger.warning("bots: %s policy unreadable before an automatic send", ctx.bot_id,
                       exc_info=True)
        return Decision(HOLD, "the policy could not be read again: kept for you")
    if changed:
        return Decision(HOLD, "its records changed outside the Bots page while it worked: kept for you")
    if paused or policy is None:
        return Decision(HOLD, "the Bot was paused while it worked: kept for you")
    again = ladder.auto_decision(cls, ask_kind, context_record, policy,
                                 thread_external=thread_external)
    if again is None:
        return Decision(HOLD, "the class was stopped while the Bot worked: kept for you")
    return again


async def execute_actions(ctx: WakeContext, proposals: list[tuple[dict, dict]]) -> list[dict]:
    """Decide and carry out each proposed ``(action, context_record)``; the rows for the
    wake's ledger record."""
    facts = ctx.decision_facts()
    rows = []
    for action, context_record in proposals:
        decision = decide(action, facts, context_record, ctx.policy)
        name = action.get("action")
        row = {"action": name, "thread": action.get("thread"), "verdict": decision.verdict,
               "reason": decision.reason, "result": ""}
        if decision.verdict == ALLOW:
            fn = _ACTIONS.get(name)
            if fn is None:      # decide allowed an action with no function: nothing runs
                row["result"] = "not done: no backend function"
            else:
                try:
                    row["result"] = str(await fn(ctx, action))[:300]
                except Exception as exc:  # noqa: BLE001 — one failed action never stops the rest
                    logger.warning("bots: %s action %s failed", ctx.bot_id, name, exc_info=True)
                    row["result"] = f"error: {type(exc).__name__}"
        elif decision.verdict == HOLD:
            row["result"] = "prepared for the person"
        rows.append(row)
        if name == "draft_reply" and decision.verdict == ALLOW:
            prepared = _DRAFT_RE.match(row["result"])
            if prepared:
                row["draft"] = prepared.group(1)
                auto = await _auto_send(ctx, action, prepared.group(1), context_record)
                if auto is not None:
                    rows.append(auto)
    dm = await send_wake_message(ctx)
    sent = set((dm or {}).get("threads") or []) | set(((dm or {}).get("digest") or {}).get("threads") or []) \
        | set((dm or {}).get("auto") or [])
    for row in rows:
        if row["result"] == NOTIFY_PENDING:
            # the message's outcome for a thread it carried; else the thread was told before
            named = [row["thread"]] if row["thread"] else \
                [tid for tid, f in ctx.facts.items() if f.get("needs_reply")]
            if dm and set(named) & sent:
                row["result"] = dm.get("result") or dm.get("why") or "not sent"
            else:
                row["result"] = "already told"
    return rows


# ── the permission ladder (core.bots.ladder) ────────────────────────────────

async def _evidence(definition: BotDefinition, bot_id: str) -> list:
    out: list = []
    for kind in definition.inputs:
        fn = getattr(adapter_for(kind), "reply_evidence", None)
        if callable(fn):
            out.extend(await fn(bot_id))
    return out


async def review_reply_classes(ctx: WakeContext, records: list[dict],
                               open_escalations: list[dict]) -> list[dict]:
    """Record each reply-class proposal due now (module docstring); one row per proposal.
    Never raises: the wake goes on without them."""
    if PROPOSALS["propose_policy_change"] not in ctx.policy.escalate:
        return []
    try:
        evidence = await _evidence(ctx.definition, ctx.bot_id)
    except Exception:  # noqa: BLE001
        logger.warning("bots: %s reply-class evidence unreadable", ctx.bot_id, exc_info=True)
        return []
    from core import executors
    rows = []

    def judge():
        # the scans of the whole ledger, off the event loop
        broken = [(cid, esc) for cid, esc in ladder.open_proposals(open_escalations).items()
                  if not ladder.streak_holds(evidence, records, ctx.policy, cid)]
        return broken, ladder.proposals_due(evidence, records, open_escalations, ctx.policy)
    broken, due_now = await executors.run_in("bots", judge)
    # a proposal whose run of unedited sends broke since it was written (an edit, a failed
    # send) is closed: approving it would rest on evidence that no longer holds
    for cid, esc in broken:
        await ctx.arecord("escalation_closed", escalation=esc["escalation"], why="evidence changed")
        rows.append({"class": cid, "change": "withdrawn", "escalation": esc["escalation"]})
    for due in due_now:
        cls, sends = due["class"], due["sends"]
        escalation = "ac-" + hashlib.sha256(
            f"{cls.id}\n{sends[-1].draft}".encode("utf-8")).hexdigest()[:12]
        auto_class = {**cls.to_dict(), "id": cls.id, "who": _dm_text(due["who"])[:100]}
        if due["ask_kinds"]:
            auto_class["ask_kinds"] = due["ask_kinds"]
        await ctx.arecord("escalation", escalation=escalation,
                          asks=PROPOSALS["propose_policy_change"],
                          summary=_proposal_summary(cls, due["who"], len(sends)), thread=None,
                          proposal=None, auto_class=auto_class,
                          sends=[{"draft": e.draft, "item": e.item, "send": e.send, "sent_at": e.sent_at}
                                 for e in sends], wake=ctx.wake_id)
        rows.append({"class": cls.id, "change": "proposed", "escalation": escalation})
    return rows


def _class_proposal(open_escalations: list[dict], escalation: str):
    """``(record, class)`` of open reply-class proposal *escalation*: ``(None, None)`` when
    there is none, ``(record, None)`` when its fields make no class or not the class its id
    names (the evidence is read by that id, the policy is given the fields' class: they
    must be the same one)."""
    found = next((e for e in open_escalations if e.get("escalation") == escalation
                  and isinstance(e.get("auto_class"), dict)), None)
    if found is None:
        return None, None
    cls = ladder.ReplyClass.from_dict(found["auto_class"])
    if cls is None or cls.id != found["auto_class"].get("id"):
        return found, None
    return found, cls


def _proposal_summary(cls, who: str, n: int) -> str:
    """A class proposal's one line (Needs You and the Bot page show it): fields only,
    never message text."""
    from core.ui_language import text
    name = " ".join(_dm_text(who or cls.counterpart).split())[:80]
    where = text(_PROPOSAL_EN, _PROPOSAL_ZH, "dm" if cls.kind == "dm" else "thread")
    public = text(_PROPOSAL_EN, _PROPOSAL_ZH, "public") if cls.public else ""
    return text(_PROPOSAL_EN, _PROPOSAL_ZH, "line", name=name, where=where, public=public, n=n)


_PROPOSAL_EN = {"line": "Send replies to {name} ({where}{public}) automatically and tell you "
                        "after? Your last {n} drafts for them went out unedited.",
                "dm": "direct messages", "thread": "threads", "public": ", public"}
_PROPOSAL_ZH = {"line": "以后给 {name}（{where}{public}）的回复自动发、发完告诉你？"
                        "最近 {n} 份给 TA 的草稿你都一字未改发出了。",
                "dm": "私信", "thread": "线程", "public": "，公开"}


def approve_class(bot_id: str, escalation: str, *, by: str) -> dict:
    """The person approved reply-class proposal *escalation* on the Bot page (its route
    is this function's only caller): the class goes into the policy, the proposal closes,
    a ``class_change`` record with the decider *by* (the route's caller label: ``person``).
    Returns the entry. Raises LookupError when no such proposal
    is open, ``policy.PolicyError`` when the class cannot be stored. Blocking."""
    from core.bots import store
    found, cls = _class_proposal(ledger.summary(bot_id)["open_escalations"], escalation)
    if found is None:
        raise LookupError("no such open reply-class proposal")
    if cls is None:
        raise LookupError("the proposal names no reply class")
    auto = found["auto_class"]
    entry = cls.to_dict()
    if auto.get("ask_kinds"):
        entry["ask_kinds"] = list(auto["ask_kinds"])
    store.add_auto_class(bot_id, entry)
    record(bot_id, "escalation_closed", escalation=escalation, why="approved")
    record(bot_id, "class_change", **{"class": cls.id},
           change="approved", why="you approved it on the Bot page", by=by, entry=entry,
           escalation=escalation, send=None)
    return entry


def demote_class(bot_id: str, class_id: str, why: str, *, by: str,
                 send: Optional[str] = None) -> bool:
    """Take reply class *class_id* out of the automatic ones at once, no approval asked,
    with a ``class_change`` record of why (*by*: ``person`` | ``bot``). False when it was
    not automatic. Blocking."""
    from core.bots import store
    removed = store.remove_auto_class(bot_id, class_id)
    if removed is None:
        return False
    record(bot_id, "class_change", **{"class": class_id}, change="demoted",
           why=str(why)[:300], by=by, entry=removed, send=send)
    logger.info("bots: %s reply class %s demoted (%s)", bot_id, class_id, why)
    return True


async def demote_on_corrections(ctx: WakeContext, records: list[dict]) -> list[dict]:
    """Demote the class of each automatic reply whose thread this wake read with a
    counterpart's message after it that the reader calls a ``correction``. One row per
    demotion."""
    from core import executors
    from core.bots.reader import CORRECTION
    rows = []
    automatic = {ladder.ReplyClass.from_dict(e).id for e in ctx.policy.auto_classes
                 if ladder.ReplyClass.from_dict(e) is not None}
    if not automatic:
        return rows
    for sent in await executors.run_in("bots", ladder.auto_sends, records):
        tid, cid = sent.get("thread"), sent.get("class")
        facts = ctx.facts.get(tid) if isinstance(tid, str) else None
        if not facts or facts.get("ask_kind") != CORRECTION or cid not in automatic:
            continue
        # the counterpart's message came after the automatic reply (the input's own time)
        if ladder.when((facts.get("input") or {}).get("received")) <= ladder.when(sent.get("at")):
            continue
        if await executors.run_in("bots", functools.partial(
                demote_class, ctx.bot_id, cid,
                "the counterpart answered your automatic reply with a correction",
                by="bot", send=sent.get("send"))):
            automatic.discard(cid)
            # the rest of this wake decides with the class gone too
            ctx.policy = replace(ctx.policy, auto_classes=tuple(
                e for e in ctx.policy.auto_classes
                if (ladder.ReplyClass.from_dict(e) or ladder.ReplyClass("", "", "", False)).id != cid))
            rows.append({"class": cid, "change": "demoted", "why": "correction",
                         "send": sent.get("send"), "thread": tid})
    return rows


#: ``proposal_holds`` answers
HOLDS, BROKEN, NOT_A_PROPOSAL, NO_POLICY, UNREADABLE = (
    "holds", "broken", "not_a_proposal", "no_policy", "unreadable")


async def proposal_holds(definition: BotDefinition, bot_id: str, escalation: str) -> str:
    """Whether open reply-class proposal *escalation* still rests on an unbroken run of
    unedited sends (the approve route asks before ``approve_class``): ``holds``,
    ``broken`` (its evidence changed since), ``not_a_proposal`` (no such open class
    proposal, or one whose fields are not the class its id names: ``approve_class``
    answers that), ``no_policy`` (the Bot has none) or
    ``unreadable`` (the evidence could not be read: nothing can be judged)."""
    from core import executors
    from core.bots import store

    def read():
        records = ledger.read_ledger(bot_id)
        return records, ledger.summary(bot_id, records)["open_escalations"], store.get_policy(bot_id)
    records, open_esc, policy = await executors.run_in("nav", read)
    found, cls = _class_proposal(open_esc, escalation)
    if found is None or cls is None:
        return NOT_A_PROPOSAL
    if policy is None:
        return NO_POLICY
    try:
        evidence = await _evidence(definition, bot_id)
    except Exception:  # noqa: BLE001
        logger.warning("bots: %s reply-class evidence unreadable", bot_id, exc_info=True)
        return UNREADABLE
    held = ladder.streak_holds(evidence, records, policy, cls.id)
    return HOLDS if held else BROKEN


async def reply_class_view(definition: BotDefinition, bot_id: str, policy: Optional[Policy],
                           records: list[dict], open_escalations: list[dict]) -> dict:
    """What the Bot page shows of the ladder: the classes (``ladder.class_views``), the
    automatic replies (``ladder.auto_sends``) and N. Never raises."""
    if policy is None:
        return {"reply_classes": [], "auto_sends": [], "auto_evidence": None}
    try:
        evidence = await _evidence(definition, bot_id)
    except Exception:  # noqa: BLE001
        logger.warning("bots: %s reply-class evidence unreadable", bot_id, exc_info=True)
        evidence = []
    return {"reply_classes": ladder.class_views(evidence, records, open_escalations, policy),
            "auto_sends": ladder.auto_sends(records), "auto_evidence": policy.auto_evidence}


# ── measures ─────────────────────────────────────────────────────────────────

#: the variables a measure script gets: an allowlist, so a credential variable added to
#: the backend's environment later never reaches one
_MEASURE_ENV = ("PATH", "HOME", "USER", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TMPDIR",
                "SYSTEMROOT", "TEMP", "TMP")


def _measure_env() -> dict:
    return {k: v for k, v in os.environ.items() if k in _MEASURE_ENV}


def measure_sandbox() -> dict:
    """Whether this machine runs measure scripts in the product's sandbox
    (``core.bots.sandbox``): ``{"sandboxed": bool, "why": str}``, what the enable and
    accept forms show next to the scripts."""
    from core.bots import sandbox
    ok, why = sandbox.availability()
    return {"sandboxed": ok, "why": why}


def run_measures(workspace: Path, definition: BotDefinition, accepted: dict) -> tuple[dict, dict]:
    """({measure: value or None}, {measure: why it has no value}). The script's bytes are
    read once, their sha256 checked against the accepted one, and those same bytes are
    what Python runs (on stdin): a file rewritten after the check never runs. Where the
    product's sandbox exists the run is inside it (``core.bots.sandbox``: no network, reads
    of the Bot's folder and the interpreter only, writes to a fresh temp dir, removed
    after); elsewhere it runs as before, isolated only by ``python -I`` and an allowlist of
    the environment (``measure_sandbox`` says so). Blocking: run it on the ``bots`` pool."""
    import shutil
    import tempfile

    from core.bots import sandbox
    scripts = (accepted or {}).get("scripts") or {}
    values: dict[str, Optional[float]] = {}
    notes: dict[str, str] = {}
    folder = bot_dir(Path(workspace), definition.id)
    for measure in definition.measures:
        path = script_path(Path(workspace), definition.id, measure)
        try:
            code = b"" if path.is_symlink() else path.read_bytes()
        except OSError:
            code = b""
        if not code or scripts.get(measure) != hashlib.sha256(code).hexdigest():
            values[measure], notes[measure] = None, "not accepted"
            continue
        tmp = tempfile.mkdtemp(prefix="swarm-measure-")
        try:
            env = _measure_env()
            argv = sandbox.wrap(sandbox.command(), folder, Path(tmp),
                                {**env, "HOME": tmp, "TMPDIR": tmp})
            if argv is not None:
                env = {**env, "HOME": tmp, "TMPDIR": tmp}
            else:
                # no sandbox here: as before (the packaged app runs it through its ``py``)
                argv = sandbox.command() if getattr(sys, "frozen", False) else [sys.executable, "-I", "-"]
            try:
                done = subprocess.run(argv, input=code, cwd=str(folder), env=env,
                                      capture_output=True, timeout=MEASURE_TIMEOUT_S, check=False)
            except subprocess.TimeoutExpired:
                values[measure], notes[measure] = None, f"did not finish in {MEASURE_TIMEOUT_S} s"
                continue
            except OSError as exc:
                values[measure], notes[measure] = None, f"could not start ({type(exc).__name__})"
                continue
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        out = (done.stdout or b"").decode("utf-8", errors="replace")
        lines = [ln for ln in out.splitlines() if ln.strip()]
        try:
            value = json.loads(lines[-1]) if done.returncode == 0 and lines else None
        except ValueError:
            value = None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            values[measure], notes[measure] = None, f"no number (exit {done.returncode})"
            continue
        values[measure] = value
    return values, notes
