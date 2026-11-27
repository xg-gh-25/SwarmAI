"""⑤ The executor: the only part of a Bot that does anything (design §4, §6).

For each action research proposed, the executor asks ``policy.decide`` (a pure function
of the action, the reader's facts, its own record of what research's context held, and
the policy) and then:

- ``allow``: runs the action's backend function (``_ACTIONS``, one per action of
  ``policy.ACTIONS`` except ``send_reply``, which has none: sending stays the person's
  click in the app);
- ``hold``: runs nothing; the action is recorded as prepared for the person;
- ``refuse``: runs nothing; recorded with the reason.

The actions:

- ``draft_reply`` / ``close_aware_item`` — the thread's input adapter prepares a reply
  from the thread and the research notes for it (``inputs.InputAdapter.draft_reply``),
  or marks its item done; never a send;
- ``create_todo`` — a ToDo for the person (``todo_manager``, as ``ai_detected``, so its
  text goes through the manager's injection and credential gate);
- ``notify_self`` — the person's direct message (``core.bots.dm``): fields and a link;
- ``track_item`` / ``close_item`` — an ``open`` / ``close`` ledger record;
- ``escalate`` / ``propose_policy_change`` / ``propose_sop_change`` — an ``escalation``
  ledger record (the SOP text kept as a proposal in the protected store), shown as the
  Bot's one Needs You REVIEW item; nothing changes until the person acts.

It is also the only writer of the Bot's ledger (``record`` → ``ledger.append_record``)
and runs the Bot's measures (``run_measures``): a script runs only while its sha256 is
the one the person accepted, off the event loop, with a time limit and without the
credential variables (an allowlist of the environment), and the bytes that run are the
bytes that were hashed; its last line of output is the value (a JSON number). The page's
answers to an escalation (``close_escalation``, ``close_escalations_for_proposal``) are
ledger records too, so they are written here.

Public: ``WakeContext``, ``execute_actions``, ``record``, ``run_measures``,
``close_escalation``, ``close_escalations_for_proposal``, ``MEASURE_TIMEOUT_S``.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from core.bots import ledger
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
        items.append(DMItem(who=who, what=what, due=str(facts.get("due") or ""),
                            action="reply" if facts.get("needs_reply") else "look",
                            link=open_link(ctx.bot_id, tid)))
    return items


async def _notify_self(ctx: WakeContext, action: dict) -> str:
    from core.bots.dm import DMUnavailable, build_owner_dm, deliver
    thread = action.get("thread")
    ids = [thread] if thread else [tid for tid, f in ctx.facts.items() if f.get("needs_reply")]
    if not ids:
        return "not done: nothing to tell"
    try:
        dm = build_owner_dm(_dm_items(ctx, ids), title=ctx.definition.name)
    except DMUnavailable as exc:
        return f"not done: {exc}"
    return await deliver(dm)


async def _track_item(ctx: WakeContext, action: dict) -> str:
    args = action.get("args") or {}
    what = " ".join(str(args.get("what") or "").split())[:SUMMARY_CHARS]
    if not what:
        return "not done: nothing to track"
    due = args.get("due") if isinstance(args.get("due"), str) and _DATE_RE.fullmatch(args["due"]) else ""
    item = hashlib.sha256(f"{action['thread']}\n{what}".encode("utf-8")).hexdigest()[:12]
    if any(i.get("item") == item for i in ctx.open_items):
        return f"already tracked ({item})"
    record(ctx.bot_id, "open", item=item, thread=action["thread"], what=what, due=due,
           wake=ctx.wake_id)
    return f"tracking {item}"


async def _close_item(ctx: WakeContext, action: dict) -> str:
    item = (action.get("args") or {}).get("item")
    if not any(i.get("item") == item for i in ctx.open_items):
        return "not done: no such open item"
    record(ctx.bot_id, "close", item=item, wake=ctx.wake_id)
    return f"closed {item}"


async def _escalate(ctx: WakeContext, action: dict) -> str:
    from core.bots import store
    args = action.get("args") or {}
    summary = " ".join(str(args.get("summary") or "").split())[:SUMMARY_CHARS]
    proposal = None
    if action["action"] == "propose_sop_change":
        text = str(args.get("text") or "")
        if not text.strip():
            return "not done: no SOP text"
        proposal = store.add_proposal(ctx.bot_id, text, wake=ctx.wake_id)
        summary = summary or "a new SOP to accept"
    if not summary:
        return "not done: nothing to ask"
    escalation = hashlib.sha256(f"{ctx.wake_id}\n{action['action']}\n{summary}".encode("utf-8")
                                ).hexdigest()[:12]
    record(ctx.bot_id, "escalation", escalation=escalation, asks=PROPOSALS[action["action"]],
           summary=summary, thread=action.get("thread"), proposal=proposal, wake=ctx.wake_id)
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
    return rows


# ── measures ─────────────────────────────────────────────────────────────────

#: the variables a measure script gets: an allowlist, so a credential variable added to
#: the backend's environment later never reaches one
_MEASURE_ENV = ("PATH", "HOME", "USER", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TMPDIR",
                "SYSTEMROOT", "TEMP", "TMP")


def _measure_env() -> dict:
    return {k: v for k, v in os.environ.items() if k in _MEASURE_ENV}


def run_measures(workspace: Path, definition: BotDefinition, accepted: dict) -> tuple[dict, dict]:
    """({measure: value or None}, {measure: why it has no value}). The script's bytes are
    read once, their sha256 checked against the accepted one, and those same bytes are
    what Python runs (on stdin): a file rewritten after the check never runs. Blocking:
    run it on the ``bots`` pool."""
    scripts = (accepted or {}).get("scripts") or {}
    values: dict[str, Optional[float]] = {}
    notes: dict[str, str] = {}
    for measure in definition.measures:
        path = script_path(Path(workspace), definition.id, measure)
        try:
            code = b"" if path.is_symlink() else path.read_bytes()
        except OSError:
            code = b""
        if not code or scripts.get(measure) != hashlib.sha256(code).hexdigest():
            values[measure], notes[measure] = None, "not accepted"
            continue
        try:
            done = subprocess.run([sys.executable, "-I", "-"], input=code,
                                  cwd=str(bot_dir(Path(workspace), definition.id)),
                                  env=_measure_env(), capture_output=True,
                                  timeout=MEASURE_TIMEOUT_S, check=False)
        except subprocess.TimeoutExpired:
            values[measure], notes[measure] = None, f"did not finish in {MEASURE_TIMEOUT_S} s"
            continue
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
