"""Bots API (design docs/design/2026-11-27-bots.md §3, §9): the Bots page and its changes.

Reads (any caller): ``GET /api/bots`` (each Bot with its status), ``GET /api/bots/{id}``
(definition, goal, policy, acceptance, status, the ledger summary, the watch list, the
weekly report (``core.bots.report``), the proposals waiting, and the reply classes with
their evidence and the Bot's automatic replies, ``executor.reply_class_view``),
``GET /api/bots/brain-visibility`` (every Brain's mark). Each card says where the Bot runs
(``home``: core/bots/runtime's check, every unmet need in words) and what it delegates;
a Bot whose home is another place is checked again first when its last check is older
than CHECK_FRESH_S (the machines are probed, never on the event loop's pools).

Changes, one route each: ``PUT /{id}/policy``, ``PUT /{id}/goal``, ``PUT /{id}/watch`` (the
people and projects the person wants to hear about), ``POST /{id}/accept``
(the SOP and measure scripts as they are, or a proposed SOP whose text hash the page
showed), ``POST /{id}/escalations/{escalation}/close`` (the person answered what the Bot
asked), ``POST /{id}/loops/{item}/close`` (the person closed an open loop, design §8.2 C),
``POST /{id}/pause`` and ``/resume``, ``POST /{id}/inputs/calendar`` (the person adds the
calendar to a Bot that has none, offered in the page's ``offers`` when they have an Outlook
mail source; the SOP stays as accepted), ``PUT /brain-visibility/{brain}``, and the permission
ladder's two (design §6.3, §20, B5): ``POST /{id}/reply-classes/approve`` (the person approves a
reply-class proposal: the only way a class becomes one the Bot sends itself) and
``POST /{id}/reply-classes/{class}/demote`` (the person recalled or edited an automatic
reply, or no longer wants the class: it stops at once). Each one is the person's decision
(``core.caller_identity.require_person`` on the request's caller, 403 for anyone else): no
agent CLI, job or script SwarmAI started can change what a Bot may do, and a route that
records who decided passes the caller's label (``person``) to the executor. What they
write is the protected store (``core.bots.store``), which no session can write either.

One route is a chat session's, not the person's: ``POST /{id}/draft`` (the skill
``s_bot-builder`` asks for the draft of the Bot it wrote in the workspace,
``core.bots.drafts.make_chat_draft``). Only an owner chat session's caller key; it writes
``Bots/<id>/draft.json`` and nothing protected, and the Bot is not started until the
person enables it here (``POST /{id}/enable``).

Every file read and write runs on the ``nav`` pool: never on the event loop, never on a
pool the chat path waits on (the reply-class evidence is the Inbox database's own async
reads).
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from core import caller_identity

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/bots", tags=["bots"])


class PolicyIn(BaseModel):
    policy: dict[str, Any]


class GoalIn(BaseModel):
    said: str = Field(..., min_length=1, max_length=4000)
    session_id: Optional[str] = Field(None, max_length=200)


class AcceptIn(BaseModel):
    proposal_id: Optional[str] = Field(None, max_length=64)
    #: the sha256 of the proposal text the page showed: only that text is accepted
    proposal_sha: Optional[str] = Field(None, max_length=64)


class WatchIn(BaseModel):
    people: list[str] = Field(default_factory=list, max_length=50)
    projects: list[str] = Field(default_factory=list, max_length=50)


class CloseIn(BaseModel):
    why: Literal["answered", "dismissed"] = "answered"


class LoopCloseIn(BaseModel):
    why: Literal["done", "not needed"] = "done"


class ApproveIn(BaseModel):
    #: the reply-class proposal (its escalation id) the page showed
    escalation: str = Field(..., min_length=1, max_length=64)


class DemoteIn(BaseModel):
    why: Literal["recalled", "edited", "not wanted"] = "not wanted"
    #: the automatic reply it is about, when the person demotes from one
    send: Optional[str] = Field(None, max_length=64)


_DEMOTE_WHY = {"recalled": "you recalled an automatic reply",
               "edited": "you edited an automatic reply after it went out",
               "not wanted": "you stopped it on the Bot page"}


class VisibilityIn(BaseModel):
    visibility: Literal["internal-ok", "owner-only"]


def _workspace() -> Path:
    from config import get_swarmws
    return Path(get_swarmws())


async def _nav(fn, *args):
    from core import executors
    return await executors.run_in("nav", fn, *args)


def _the_person(request: Request, what: str) -> str:
    """Only the person may change a Bot (module docstring): 403 for any other caller.
    Returns the decider label the ledger records (``person``)."""
    caller = caller_identity.of_request(request)
    caller_identity.require_person(caller, what)
    return "person"


def _bot_or_404(bot_id: str) -> str:
    from core.bots.definition import list_bots, valid_bot_id
    if not valid_bot_id(bot_id) or bot_id not in list_bots(_workspace()):
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "no such Bot"})
    return bot_id


def _card(bot_id: str) -> dict:
    from core.bots import drafts, ledger, runtime, store
    from core.bots.definition import load_bot
    from core.bots.runner import bot_status
    ws = _workspace()
    defn = load_bot(ws, bot_id)
    summary = ledger.summary_for(bot_id)
    status = bot_status(ws, bot_id, defn, summary)
    home = runtime.home_status(bot_id, defn, store.get_policy(bot_id)) if not defn.problems else None
    return {"id": bot_id, "name": defn.name or bot_id, "keeps": defn.keeps,
            "status": status.state, "status_reason": status.reason,
            "runtime": defn.runtime_home, "last_wake_at": summary["last_wake_at"],
            "open_escalations": len(summary["open_escalations"]),
            # where it runs and what its home cannot meet (core/bots/runtime); None while
            # another place has not been checked yet
            "home": home.to_dict() if home is not None else None,
            "delegate": {k: list(v) for k, v in defn.delegate.items()},
            # made from a template or in chat, not enabled yet (core/bots/drafts)
            "draft": drafts.is_draft(ws, bot_id)}


def _to_check(bot_id: str) -> Optional[tuple]:
    """(definition, policy) of a Bot whose home is another place and whose last check is
    older than CHECK_FRESH_S, else None. Blocking."""
    import time
    from core.bots import runtime, store
    from core.bots.definition import load_bot
    defn = load_bot(_workspace(), bot_id)
    if defn.problems or defn.runtime_home == "local":
        return None
    policy = store.get_policy(bot_id)
    got = runtime.cached(bot_id)
    if got is not None and got.home == defn.runtime_home and got.needs == runtime.bot_needs(defn, policy) \
            and time.time() - got.at < CHECK_FRESH_S:
        return None
    return defn, policy


#: a page read checks a Bot's home again when its last check is older than this, or was
#: made for other needs
CHECK_FRESH_S = 30
#: what the checks of one page read may take together; a check not done by then is
#: shown as not checked yet, and finishes for the next read
CHECKS_WAIT_S = 20.0


#: the home check running for each Bot, with the home and needs it checks: a page read
#: while one runs for the same home and needs waits on that one instead of probing the
#: machines again
_CHECKING: dict = {}
#: a home check still running after this is ended (a lookup that hangs), so the next read
#: can check again
CHECK_DEADLINE_S = 90.0


def _check_done(bot_id: str, task) -> None:
    if (_CHECKING.get(bot_id) or (None,))[0] is task:
        _CHECKING.pop(bot_id, None)
    if not task.cancelled() and task.exception() is not None:
        logger.warning("bots: the home check of %s failed (%s)", bot_id, type(task.exception()).__name__)


async def _check_homes(bot_ids: list[str]) -> None:
    """Check the homes of *bot_ids* before their cards are read, all at once and within
    CHECKS_WAIT_S (machines are probed: never on the pools the chat path waits on). A
    check already running for a Bot's same home and needs is waited on, never started
    twice; one not done in time goes on (at most CHECK_DEADLINE_S), and the card shows the
    Bot as not checked until it is."""
    import asyncio
    from core.bots import runtime
    loop = asyncio.get_running_loop()
    todo = []
    for bot_id in bot_ids:
        got = await _nav(_to_check, bot_id)
        if got is None:
            continue
        defn, policy = got
        key = (defn.runtime_home, runtime.bot_needs(defn, policy))
        task, running_key = _CHECKING.get(bot_id) or (None, None)
        if task is None or task.done() or task.get_loop() is not loop or running_key != key:
            if task is not None and not task.done() and task.get_loop() is loop:
                task.cancel()           # a check for the old home or needs: its answer would be stale
            task = loop.create_task(asyncio.wait_for(runtime.check_home(bot_id, defn, policy), CHECK_DEADLINE_S),
                                    name=f"bot-home-check:{bot_id}")
            _CHECKING[bot_id] = (task, key)
            task.add_done_callback(lambda t, b=bot_id: _check_done(b, t))
        todo.append(task)
    if todo:
        await asyncio.wait(todo, timeout=CHECKS_WAIT_S)


def _list() -> list[dict]:
    from core.bots.definition import list_bots
    return [_card(b) for b in list_bots(_workspace())]


def _detail(bot_id: str) -> dict:
    from core.bots import ledger, loops, store
    from core.bots.report import weekly_report
    from core.bots.definition import load_bot
    from core.bots.policy import policy_to_dict
    ws = _workspace()
    defn = load_bot(ws, bot_id)
    summary = ledger.summary_for(bot_id)
    policy = store.get_policy(bot_id)
    accepted = store.get_accepted(bot_id)
    from core.bots.inputs import accepted_inputs
    from core.inbox.sources.calendar import has_outlook_source
    have = accepted_inputs(accepted) & set(defn.inputs)
    from core.bots import record_hashes
    try:
        changed = record_hashes.changed(bot_id)
    except record_hashes.RecordsUnchecked:
        changed = []
    return {
        **_card(bot_id),
        # an input the page can add with one click (the person's Outlook mail source
        # reaches the calendar too); "add" calls POST /{id}/inputs/{kind}
        "offers": ["calendar"] if "calendar" not in have and has_outlook_source() else [],
        "definition": {"inputs": defn.inputs,
                       "triggers": [{"kind": t.kind, "value": t.value} for t in defn.triggers],
                       "measures": defn.measures, "report": defn.report,
                       "problems": defn.problems},
        "goal": store.get_goal(bot_id),
        "policy": policy_to_dict(policy) if policy else None,
        "accepted": {"sop_sha": (accepted.get("sop") or {}).get("sha"),
                     "at": accepted.get("at"), "scripts": accepted.get("scripts") or {},
                     "inputs": [k for k in defn.inputs if k in have]},
        # which protected records were changed outside this page (record_hashes), and
        # the accepted SOP whole when the acceptance is one of them: the person reads
        # what a confirm would keep
        "records_changed": changed,
        "accepted_sop": (accepted.get("sop") or {}).get("text") if "accepted" in changed else None,
        "paused": store.is_paused(bot_id),
        "watch": store.get_watch(bot_id),
        "report": weekly_report(bot_id, definition_measures=tuple(defn.measures)),
        "summary": {k: summary[k] for k in ("last_wakes", "measures", "last_measures",
                                            "failure_streak", "open_items",
                                            "open_escalations")},
        # what the person promised and what they wait for (core.bots.loops), oldest first
        "open_loops": loops.open_loops(bot_id),
        # shown whole: the person reads what the Bot proposes before accepting it
        "proposals": [{k: p.get(k) for k in ("id", "kind", "at", "text", "sha")}
                      for p in store.list_proposals(bot_id)],
    }


@router.get("")
async def list_bots_route() -> list[dict]:
    from core.bots.definition import list_bots
    await _check_homes(await _nav(list_bots, _workspace()))
    return await _nav(_list)


def _inputs_in_use() -> dict[str, list[str]]:
    """Per Bot, the inputs a wake reads: those its definition names AND its acceptance lists
    (``runner.wake``); none for a Bot without an acceptance record."""
    from core.bots import store
    from core.bots.definition import list_bots, load_bot
    from core.bots.inputs import accepted_inputs
    ws = _workspace()
    out = {}
    for b in list_bots(ws):
        rec = store.get_accepted(b)
        out[b] = [k for k in load_bot(ws, b).inputs if k in accepted_inputs(rec)] if rec else []
    return out


@router.get("/inputs")
async def list_inputs_route() -> dict:
    """The Inputs view (``core.bots.input_sources``): each Inbox source, the input kinds it
    serves, and the Bots that accepted each kind. Read only; stores nothing."""
    from core.bots.input_sources import input_map
    from database import db
    rows = await db.inbox_list_sources()
    return await _nav(input_map, rows, await _nav(_inputs_in_use))


@router.get("/templates")
async def list_templates_route() -> list[dict]:
    """The templates a Bot can be added from (``core.bots.drafts.list_templates``)."""
    from core.bots.drafts import list_templates
    return await _nav(list_templates, _workspace())


@router.post("/templates/{template_id}")
async def add_from_template_route(template_id: str, request: Request) -> dict:
    """The person adds a Bot from a template: its files are copied and it is a draft
    (``drafts.add_from_template``); nothing protected is written, nothing runs."""
    _the_person(request, "adding a Bot")
    from core.bots import drafts
    try:
        bot_id = await _nav(drafts.add_from_template, _workspace(), template_id)
    except drafts.DraftError as exc:
        raise HTTPException(status_code=422, detail={"code": "not_added", "message": str(exc)})
    return {"id": bot_id}


@router.get("/brain-visibility")
async def get_brain_visibility() -> dict:
    from core.bots import store
    from core.bots.research import brain_catalog

    def read() -> dict:
        rows = store.all_visibility()
        return {"brains": {b: rows.get(b, "owner-only") for b in brain_catalog(_workspace())}}
    return await _nav(read)


@router.put("/brain-visibility/{brain}")
async def put_brain_visibility(brain: str, body: VisibilityIn, request: Request) -> dict:
    _the_person(request, "changing a Brain's visibility to Bots")
    from core.bots import store
    try:
        value = await _nav(store.set_brain_visibility, _workspace(), brain, body.visibility)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": str(exc)})
    return {"brain": brain, "visibility": value}


def _ladder_inputs(bot_id: str) -> tuple:
    from core.bots import ledger, store
    from core.bots.definition import load_bot
    records = ledger.read_ledger(bot_id)
    return (load_bot(_workspace(), bot_id), store.get_policy(bot_id), records,
            ledger.summary(bot_id, records)["open_escalations"])


@router.get("/{bot_id}")
async def get_bot(bot_id: str) -> dict:
    from core.bots import executor
    await _nav(_bot_or_404, bot_id)
    await _check_homes([bot_id])
    detail = await _nav(_detail, bot_id)
    defn, policy, records, open_esc = await _nav(_ladder_inputs, bot_id)
    detail.update(await executor.reply_class_view(defn, bot_id, policy, records, open_esc))
    return detail


@router.put("/{bot_id}/policy")
async def put_policy(bot_id: str, body: PolicyIn, request: Request) -> dict:
    _the_person(request, "changing a Bot's policy")
    await _nav(_bot_or_404, bot_id)
    from core.bots import store
    from core.bots.policy import PolicyError, policy_to_dict
    try:
        policy = await _nav(store.set_policy, bot_id, body.policy)
    except PolicyError as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_policy", "message": str(exc)})
    return {"policy": policy_to_dict(policy)}


@router.put("/{bot_id}/goal")
async def put_goal(bot_id: str, body: GoalIn, request: Request) -> dict:
    _the_person(request, "changing a Bot's goal")
    await _nav(_bot_or_404, bot_id)
    from core.bots import store
    try:
        goal = await _nav(lambda: store.set_goal(bot_id, body.said, session_id=body.session_id))
    except store.GoalError as exc:
        raise HTTPException(status_code=422, detail={"code": "goal_not_verified", "message": str(exc)})
    return {"goal": goal}


@router.put("/{bot_id}/watch")
async def put_watch(bot_id: str, body: WatchIn, request: Request) -> dict:
    _the_person(request, "changing a Bot's watch list")
    await _nav(_bot_or_404, bot_id)
    from core.bots import store
    try:
        watch = await _nav(store.set_watch, bot_id, body.model_dump())
    except store.WatchError as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_watch", "message": str(exc)})
    return {"watch": watch}


@router.post("/{bot_id}/accept")
async def accept(bot_id: str, body: AcceptIn, request: Request) -> dict:
    _the_person(request, "accepting a Bot's SOP")
    await _nav(_bot_or_404, bot_id)
    from core.bots import executor, store
    try:
        record = await _nav(store.accept, _workspace(), bot_id, body.proposal_id, body.proposal_sha)
    except store.AcceptError as exc:
        raise HTTPException(status_code=422, detail={"code": "not_accepted", "message": str(exc)})
    if body.proposal_id:
        # the escalation that asked for this SOP is answered (Needs You drops it)
        await _nav(executor.close_escalations_for_proposal, bot_id, body.proposal_id)
    return {"sop_sha": record["sop"]["sha"], "scripts": record["scripts"], "at": record["at"]}


def _add_input(bot_id: str, kind: str) -> dict:
    from core.bots import store
    from core.inbox.sources.calendar import has_outlook_source
    if kind != "calendar":
        raise store.AcceptError(f"{kind} cannot be added from this page")
    if not has_outlook_source():
        raise store.AcceptError("the calendar needs an Outlook mail source in the Inbox")
    return store.add_input(_workspace(), bot_id, kind)


@router.post("/{bot_id}/inputs/{kind}")
async def add_input_route(bot_id: str, kind: str, request: Request) -> dict:
    """The person adds an input to their Bot (``store.add_input``; only ``calendar``, and
    only with an Outlook mail source)."""
    _the_person(request, "adding an input to a Bot")
    await _nav(_bot_or_404, bot_id)
    from core.bots import store
    try:
        record = await _nav(_add_input, bot_id, kind)
    except store.AcceptError as exc:
        raise HTTPException(status_code=422, detail={"code": "not_added", "message": str(exc)})
    return {"inputs": record.get("inputs") or []}


@router.get("/{bot_id}/draft")
async def get_draft(bot_id: str) -> dict:
    """What a draft's enable form shows, all of it (``drafts.draft_view``). Read only."""
    await _nav(_bot_or_404, bot_id)
    from core.bots import drafts
    return await _nav(drafts.draft_view, _workspace(), bot_id)


class ChatDraftIn(BaseModel):
    goal_said: str = Field(..., max_length=4000)
    proposed_policy: dict


@router.post("/{bot_id}/draft")
async def make_chat_draft(bot_id: str, body: ChatDraftIn, request: Request) -> dict:
    """The chat skill ``s_bot-builder`` asks for the draft of the Bot it wrote
    (``drafts.make_chat_draft``). Only a chat session's own caller key (an owner's, not a
    channel peer's): the draft's ``owner_session`` is that session, never one the body
    names. Writes ``draft.json`` only; nothing protected."""
    caller = caller_identity.of_request(request)
    if caller.kind != "agent" or not caller.id or caller.restricted:
        raise HTTPException(status_code=403, detail={
            "code": "not_a_chat", "message": "a draft is made from your own chat session"})
    await _nav(_bot_or_404, bot_id)
    from core.bots import drafts
    try:
        draft = await _nav(drafts.make_chat_draft, _workspace(), bot_id, caller.id,
                           body.goal_said, body.proposed_policy)
    except drafts.DraftError as exc:
        raise HTTPException(status_code=422, detail={"code": "not_a_draft", "message": str(exc)})
    return {"draft": bot_id, "goal_event": draft["goal_event"]}


class EnableIn(BaseModel):
    policy: dict
    goal: str
    sop_sha: str
    scripts: dict[str, str] = {}
    goal_from: Literal["chat", "typed"] = "typed"
    #: the hash of the bot.yaml the form showed (``drafts.draft_view``)
    definition_sha: str


@router.post("/{bot_id}/enable")
async def enable_route(bot_id: str, body: EnableIn, request: Request) -> dict:
    """The person enables a draft (``drafts.enable``): policy, goal and acceptance in one
    go, each recorded with its hash; any step failing leaves it a draft."""
    _the_person(request, "enabling a Bot")
    await _nav(_bot_or_404, bot_id)
    from core.bots import drafts
    try:
        ws = _workspace()
        return await _nav(lambda: drafts.enable(
            ws, bot_id, body.policy, body.goal, body.sop_sha, body.scripts, body.goal_from,
            definition_sha=body.definition_sha))
    except drafts.DraftError as exc:
        raise HTTPException(status_code=422, detail={"code": "not_enabled", "message": str(exc)})


@router.post("/{bot_id}/records/confirm")
async def confirm_records(bot_id: str, request: Request) -> dict:
    """The person looked at a Bot whose records were changed outside this page and keeps
    them as they are (``core.bots.record_hashes.confirm``): the Bot wakes again."""
    _the_person(request, "confirming a Bot's records")
    await _nav(_bot_or_404, bot_id)
    from core.bots import record_hashes
    try:
        kinds = await _nav(record_hashes.confirm, bot_id)
    except record_hashes.RecordsUnchecked:
        raise HTTPException(status_code=503, detail={"code": "unchecked",
                                                     "message": "the records cannot be checked right now"})
    return {"confirmed": kinds}


@router.delete("/{bot_id}/inputs/{kind}")
async def remove_input_route(bot_id: str, kind: str, request: Request) -> dict:
    """The person takes an input away from their Bot (``store.remove_input``: its triggers
    go with it, its ledger cursor stays; never the last input)."""
    _the_person(request, "taking an input away from a Bot")
    await _nav(_bot_or_404, bot_id)
    from core.bots import store
    try:
        record = await _nav(store.remove_input, _workspace(), bot_id, kind)
    except store.AcceptError as exc:
        raise HTTPException(status_code=422, detail={"code": "not_removed", "message": str(exc)})
    return {"inputs": record.get("inputs") or []}


@router.post("/{bot_id}/escalations/{escalation}/close")
async def close_escalation(bot_id: str, escalation: str, body: CloseIn, request: Request) -> dict:
    """The person answered or dismissed what the Bot asked (its one Needs You REVIEW)."""
    _the_person(request, "answering a Bot's escalation")
    await _nav(_bot_or_404, bot_id)
    from core.bots import executor
    if not await _nav(executor.close_escalation, bot_id, escalation, body.why):
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                     "message": "no such open escalation"})
    return {"closed": escalation}


@router.post("/{bot_id}/loops/{item}/close")
async def close_loop(bot_id: str, item: str, body: LoopCloseIn, request: Request) -> dict:
    """The person closed an open loop (you promised / you wait for) on the Bot page."""
    by = _the_person(request, "closing a Bot's open loop")
    await _nav(_bot_or_404, bot_id)
    from core.bots import executor
    why = f"closed on the Bot page: {body.why}"
    if not await _nav(lambda: executor.close_loop(bot_id, item, why, by=by)):
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                     "message": "no such open loop"})
    return {"closed": item}


@router.post("/{bot_id}/reply-classes/approve")
async def approve_reply_class(bot_id: str, body: ApproveIn, request: Request) -> dict:
    """The person approves a reply-class proposal: from now on the Bot sends that class's
    drafts itself and tells them after (design §6.3, B5). Only this route adds a class."""
    by = _the_person(request, "authorising a Bot's automatic reply")
    await _nav(_bot_or_404, bot_id)
    from core.bots import executor
    from core.bots.definition import load_bot
    from core.bots.policy import PolicyError
    defn = await _nav(load_bot, _workspace(), bot_id)
    held = await executor.proposal_holds(defn, bot_id, body.escalation)
    # go on only on an answer that allows it: the evidence holds, or there is no such
    # open class proposal (approve_class answers that: 404); anything else is refused
    if held == executor.UNREADABLE:
        raise HTTPException(status_code=503, detail={
            "code": "evidence_unavailable",
            "message": "the sends this proposal rests on cannot be read now: try again"})
    if held not in (executor.HOLDS, executor.NOT_A_PROPOSAL):
        raise HTTPException(status_code=409, detail={
            "code": "evidence_changed" if held == executor.BROKEN else "not_approved",
            "message": "the sends this proposal rests on changed since: it is no longer due"
            if held == executor.BROKEN else "the Bot has no policy to add the class to"})
    try:
        entry = await _nav(lambda: executor.approve_class(bot_id, body.escalation, by=by))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": str(exc)})
    except PolicyError as exc:
        raise HTTPException(status_code=409, detail={"code": "not_approved", "message": str(exc)})
    return {"approved": entry}


@router.post("/{bot_id}/reply-classes/{class_id}/demote")
async def demote_reply_class(bot_id: str, class_id: str, body: DemoteIn, request: Request) -> dict:
    """The class stops being one the Bot sends itself, at once; the next proposal needs
    fresh unedited sends."""
    by = _the_person(request, "authorising a Bot's automatic reply")
    await _nav(_bot_or_404, bot_id)
    from core.bots import executor
    if not await _nav(lambda: executor.demote_class(bot_id, class_id, _DEMOTE_WHY[body.why],
                                                    by=by, send=body.send)):
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                     "message": "no such automatic reply class"})
    return {"demoted": class_id}


async def _set_paused(bot_id: str, paused: bool, request: Request) -> dict:
    _the_person(request, "pausing or resuming a Bot")
    await _nav(_bot_or_404, bot_id)
    from core.bots import store
    await _nav(store.set_paused, bot_id, paused)
    return await _nav(_card, bot_id)


@router.post("/{bot_id}/pause")
async def pause(bot_id: str, request: Request) -> dict:
    return await _set_paused(bot_id, True, request)


@router.post("/{bot_id}/resume")
async def resume(bot_id: str, request: Request) -> dict:
    return await _set_paused(bot_id, False, request)
