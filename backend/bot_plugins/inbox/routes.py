"""The Inbox Bot's own routes (``schemas``): its automatic replies (``/api/inbox/auto``), and what the
groups said lately (``/api/inbox/groups``).

Turning it on, stopping, sending now, marking and taking back are the person's
(``core.caller_identity.require_person``, 403 for an agent, a job or a keyless caller). No route
sends: "send now" only ends the wait, and the program makes every check it would have made
(``auto_reply.engine``).
"""
from __future__ import annotations

from datetime import timedelta
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Request

from bot_plugins.inbox import groups
from bot_plugins.inbox.auto_reply import engine, settings as person, views
from bot_plugins.inbox.schemas import (
    AutoMarkIn,
    AutoOut,
    AutoSettingsIn,
    AutoTakeBackIn,
    AutoWriterIn,
    GroupOut,
    HeldBackOut,
    TakeBackOut,
)
from core import caller_identity
from core.bots import plugins
from core.messages import store
from core.messages.models import ItemState
from core.messages.owners import OWNERS

router = APIRouter(prefix="/api/inbox", tags=["inbox"])


def _the_person(request: Request, what: str) -> None:
    caller_identity.require_person(caller_identity.of_request(request), what)


def _refused(exc: engine.Refused) -> HTTPException:
    return HTTPException(status_code=404 if exc.code == "not_found" else 409,
                         detail={"code": exc.code, "message": exc.message})


async def _all() -> AutoOut:
    return AutoOut(**await views.listing())


@router.get("/auto", response_model=AutoOut)
async def get_auto() -> AutoOut:
    return await _all()


@router.put("/auto/settings", response_model=AutoOut)
async def put_settings(body: AutoSettingsIn, request: Request) -> AutoOut:
    _the_person(request, "changing automatic replies")
    changes = body.model_dump(exclude_none=True)
    try:
        now = await store.run_blocking(lambda: person.save(**changes))
    except person.SettingsError as exc:
        raise HTTPException(status_code=409, detail={"code": exc.code, "value": exc.value, "message": str(exc)})
    except plugins.NotStarted as exc:
        raise exc.answer()
    if now.mode != "on":
        # after it is written: a send that has not begun finds it, one that waits is stopped
        await engine.stop_all("turned_off")
    engine.wake()
    return await _all()


@router.get("/auto/held-back", response_model=HeldBackOut)
async def held_back(request: Request, again: bool = False) -> HeldBackOut:
    _the_person(request, "looking up who is a leader")
    return HeldBackOut(**await views.held_back(again=again))


@router.post("/auto/{auto_id}/stop", response_model=AutoOut)
async def stop(auto_id: str, request: Request) -> AutoOut:
    _the_person(request, "stopping an automatic reply")
    try:
        await engine.stop(auto_id)
    except engine.Refused as exc:
        raise _refused(exc)
    return await _all()


@router.post("/auto/{auto_id}/now", response_model=AutoOut)
async def now(auto_id: str, request: Request) -> AutoOut:
    _the_person(request, "sending an automatic reply now")
    try:
        await engine.send_now(auto_id)
    except engine.Refused as exc:
        raise _refused(exc)
    return await _all()


@router.post("/auto/{auto_id}/mark", response_model=AutoOut)
async def mark(auto_id: str, body: AutoMarkIn, request: Request) -> AutoOut:
    _the_person(request, "judging an automatic reply")
    try:
        await engine.mark(auto_id, body.mark)
    except engine.Refused as exc:
        raise _refused(exc)
    return await _all()


@router.post("/auto/{auto_id}/writer", response_model=AutoOut)
async def writer(auto_id: str, body: AutoWriterIn, request: Request) -> AutoOut:
    _the_person(request, "saying who wrote a message")
    try:
        await engine.correct_writer(auto_id, body.who)
    except engine.Refused as exc:
        raise _refused(exc)
    return await _all()


@router.post("/auto/{auto_id}/take-back", response_model=TakeBackOut)
async def take_back(auto_id: str, body: AutoTakeBackIn, request: Request) -> TakeBackOut:
    _the_person(request, "taking back an automatic reply")
    try:
        if body.confirm:
            await engine.take_back(auto_id)
            return TakeBackOut(done=True)
        return TakeBackOut(done=False, **await engine.taking_back(auto_id))
    except engine.Refused as exc:
        raise _refused(exc)


@router.get("/groups", response_model=list[GroupOut])
async def list_groups(bot: Optional[Literal[OWNERS]] = None) -> list[GroupOut]:
    """What groups said lately without naming the person, one entry a group."""
    from database import db
    sources = {s["id"]: s for s in await db.inbox_list_sources()}
    rows = await db.inbox_group_entries(state=ItemState.OPEN.value, since=store.ts(store.now() - timedelta(days=store.ITEM_TTL_DAYS)), owner=bot)
    return [GroupOut(**groups.group_out(r, sources.get(r["source_id"]))) for r in rows]
