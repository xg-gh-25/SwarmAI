"""Bots API (design docs/design/2026-11-27-bots.md §3, §9): the Bots page and its changes.

Reads (any caller): ``GET /api/bots`` (each Bot with its status), ``GET /api/bots/{id}``
(definition, goal, policy, acceptance, status, the ledger summary, the watch list, the
weekly report (``core.bots.report``) and the proposals waiting),
``GET /api/bots/brain-visibility`` (every Brain's mark).

Changes, one route each: ``PUT /{id}/policy``, ``PUT /{id}/goal``, ``PUT /{id}/watch`` (the
people and projects the person wants to hear about), ``POST /{id}/accept``
(the SOP and measure scripts as they are, or a proposed SOP whose text hash the page
showed), ``POST /{id}/escalations/{escalation}/close`` (the person answered what the Bot
asked), ``POST /{id}/loops/{item}/close`` (the person closed an open loop, design §8.2 C),
``POST /{id}/pause`` and ``/resume``, ``PUT /brain-visibility/{brain}``. Each one refuses (403) unless the request
carries ``X-Swarm-User-Action`` and the process holding its TCP connection is outside
the backend's process tree (``core.inbox.caller.check_caller``, the Inbox send routes'
check, design 2026-11-20-inbox §8 step 0): no agent CLI, job or script SwarmAI started
can change what a Bot may do. What they write is the protected store
(``core.bots.store``), which no session can write either.

Every file read and write, and the caller check (it walks the machine's sockets), runs on
the ``nav`` pool: never on the event loop, never on a pool the chat path waits on.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field

from core.inbox import caller

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/bots", tags=["bots"])

_UA = Header(default=None, alias="X-Swarm-User-Action")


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


class VisibilityIn(BaseModel):
    visibility: Literal["internal-ok", "owner-only"]


def _workspace() -> Path:
    from config import get_swarmws
    return Path(get_swarmws())


async def _nav(fn, *args):
    from core import executors
    return await executors.run_in("nav", fn, *args)


async def _require_desktop_ui(request: Request, user_action: Optional[str]) -> None:
    """Only the desktop UI may change a Bot (module docstring)."""
    if not user_action:
        raise HTTPException(status_code=403, detail={
            "code": "forbidden", "message": "X-Swarm-User-Action required"})
    client = (request.client.host, request.client.port) if request.client else None
    server = request.scope.get("server")
    try:
        await _nav(caller.check_caller, client, tuple(server) if server else None)
    except caller.CallerRefused as exc:
        logger.warning("bots: change refused, caller is not the desktop UI (%s)", exc.reason)
        raise HTTPException(status_code=403, detail={
            "code": "forbidden", "message": "only the desktop UI may change a Bot",
            "reason": exc.reason})


def _bot_or_404(bot_id: str) -> str:
    from core.bots.definition import list_bots, valid_bot_id
    if not valid_bot_id(bot_id) or bot_id not in list_bots(_workspace()):
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "no such Bot"})
    return bot_id


def _card(bot_id: str) -> dict:
    from core.bots import ledger
    from core.bots.definition import load_bot
    from core.bots.runner import bot_status
    ws = _workspace()
    defn = load_bot(ws, bot_id)
    summary = ledger.summary_for(bot_id)
    status = bot_status(ws, bot_id, defn, summary)
    return {"id": bot_id, "name": defn.name or bot_id, "keeps": defn.keeps,
            "status": status.state, "status_reason": status.reason,
            "runtime": defn.runtime_home, "last_wake_at": summary["last_wake_at"],
            "open_escalations": len(summary["open_escalations"])}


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
    return {
        **_card(bot_id),
        "definition": {"inputs": defn.inputs,
                       "triggers": [{"kind": t.kind, "value": t.value} for t in defn.triggers],
                       "measures": defn.measures, "report": defn.report,
                       "problems": defn.problems},
        "goal": store.get_goal(bot_id),
        "policy": policy_to_dict(policy) if policy else None,
        "accepted": {"sop_sha": (accepted.get("sop") or {}).get("sha"),
                     "at": accepted.get("at"), "scripts": accepted.get("scripts") or {}},
        "paused": store.is_paused(bot_id),
        "watch": store.get_watch(bot_id),
        "report": weekly_report(bot_id),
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
    return await _nav(_list)


@router.get("/brain-visibility")
async def get_brain_visibility() -> dict:
    from core.bots import store
    from core.bots.research import brain_catalog

    def read() -> dict:
        rows = store.all_visibility()
        return {"brains": {b: rows.get(b, "owner-only") for b in brain_catalog(_workspace())}}
    return await _nav(read)


@router.put("/brain-visibility/{brain}")
async def put_brain_visibility(brain: str, body: VisibilityIn, request: Request,
                               user_action: Optional[str] = _UA) -> dict:
    await _require_desktop_ui(request, user_action)
    from core.bots import store
    try:
        value = await _nav(store.set_brain_visibility, _workspace(), brain, body.visibility)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": str(exc)})
    return {"brain": brain, "visibility": value}


@router.get("/{bot_id}")
async def get_bot(bot_id: str) -> dict:
    await _nav(_bot_or_404, bot_id)
    return await _nav(_detail, bot_id)


@router.put("/{bot_id}/policy")
async def put_policy(bot_id: str, body: PolicyIn, request: Request,
                     user_action: Optional[str] = _UA) -> dict:
    await _require_desktop_ui(request, user_action)
    await _nav(_bot_or_404, bot_id)
    from core.bots import store
    from core.bots.policy import PolicyError, policy_to_dict
    try:
        policy = await _nav(store.set_policy, bot_id, body.policy)
    except PolicyError as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_policy", "message": str(exc)})
    return {"policy": policy_to_dict(policy)}


@router.put("/{bot_id}/goal")
async def put_goal(bot_id: str, body: GoalIn, request: Request,
                   user_action: Optional[str] = _UA) -> dict:
    await _require_desktop_ui(request, user_action)
    await _nav(_bot_or_404, bot_id)
    from core.bots import store
    try:
        goal = await _nav(lambda: store.set_goal(bot_id, body.said, session_id=body.session_id))
    except store.GoalError as exc:
        raise HTTPException(status_code=422, detail={"code": "goal_not_verified", "message": str(exc)})
    return {"goal": goal}


@router.put("/{bot_id}/watch")
async def put_watch(bot_id: str, body: WatchIn, request: Request,
                    user_action: Optional[str] = _UA) -> dict:
    await _require_desktop_ui(request, user_action)
    await _nav(_bot_or_404, bot_id)
    from core.bots import store
    try:
        watch = await _nav(store.set_watch, bot_id, body.model_dump())
    except store.WatchError as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_watch", "message": str(exc)})
    return {"watch": watch}


@router.post("/{bot_id}/accept")
async def accept(bot_id: str, body: AcceptIn, request: Request,
                 user_action: Optional[str] = _UA) -> dict:
    await _require_desktop_ui(request, user_action)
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


@router.post("/{bot_id}/escalations/{escalation}/close")
async def close_escalation(bot_id: str, escalation: str, body: CloseIn, request: Request,
                           user_action: Optional[str] = _UA) -> dict:
    """The person answered or dismissed what the Bot asked (its one Needs You REVIEW)."""
    await _require_desktop_ui(request, user_action)
    await _nav(_bot_or_404, bot_id)
    from core.bots import executor
    if not await _nav(executor.close_escalation, bot_id, escalation, body.why):
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                     "message": "no such open escalation"})
    return {"closed": escalation}


@router.post("/{bot_id}/loops/{item}/close")
async def close_loop(bot_id: str, item: str, body: LoopCloseIn, request: Request,
                     user_action: Optional[str] = _UA) -> dict:
    """The person closed an open loop (you promised / you wait for) on the Bot page."""
    await _require_desktop_ui(request, user_action)
    await _nav(_bot_or_404, bot_id)
    from core.bots import executor
    if not await _nav(executor.close_loop, bot_id, item, f"closed on the Bot page: {body.why}"):
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                     "message": "no such open loop"})
    return {"closed": item}


async def _set_paused(bot_id: str, paused: bool, request: Request, user_action: Optional[str]) -> dict:
    await _require_desktop_ui(request, user_action)
    await _nav(_bot_or_404, bot_id)
    from core.bots import store
    await _nav(store.set_paused, bot_id, paused)
    return await _nav(_card, bot_id)


@router.post("/{bot_id}/pause")
async def pause(bot_id: str, request: Request, user_action: Optional[str] = _UA) -> dict:
    return await _set_paused(bot_id, True, request, user_action)


@router.post("/{bot_id}/resume")
async def resume(bot_id: str, request: Request, user_action: Optional[str] = _UA) -> dict:
    return await _set_paused(bot_id, False, request, user_action)
