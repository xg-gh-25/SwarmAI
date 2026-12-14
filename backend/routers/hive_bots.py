"""The Bots a Hive keeps for its Host (design docs/design/2026-11-27-bots.md §7, B4;
core/bots/hosted, the Host side core/bots/hosting).

Served only by a Hive that stays (``SWARMAI_MODE=hive``, not an Elastic Workers microVM:
nothing stays there between runs); elsewhere every route answers 404. Every ``/api/*``
request on a Hive already passes ``hive_auth`` (the Host's credential, checked in the
app), so only the Host reaches these.

``PUT /api/hive/bots/{bot}``: body = the package (JSON), validated whole before it is kept
(422 and nothing kept otherwise); the outbox records up to its ``after`` are dropped.
``DELETE /api/hive/bots/{bot}?upto=``: forget the Bot, only when its outbox holds no record
after ``upto`` (the last one the Host took; 409 otherwise, nothing removed; 404 when it
is not kept here).
``GET /api/hive/bots/{bot}/records?after=``: the outbox records after a number, oldest
first, a page at a time.

Every file read and write runs on the ``bots`` pool, never on the event loop.
"""
from __future__ import annotations

import json
import logging
import os

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from core.caller_policy import ops_guard

logger = logging.getLogger(__name__)
# who may call each route: core/swarm_out_ops, checked from the caller credential
router = APIRouter(dependencies=[Depends(ops_guard)])


def _hive_only() -> None:
    if os.environ.get("SWARMAI_MODE") != "hive" or os.environ.get("SWARMAI_CARRIER") == "agentcore":
        raise HTTPException(status_code=404, detail="Not Found")


def _bot(bot_id: str) -> str:
    from core.bots.definition import valid_bot_id
    if not valid_bot_id(bot_id):
        raise HTTPException(status_code=404, detail="Not Found")
    return bot_id


async def _run(fn, *args):
    from core import executors
    return await executors.run_in("bots", fn, *args)


@router.put("/bots/{bot_id}")
async def put_bot(bot_id: str, request: Request) -> dict:
    _hive_only()
    _bot(bot_id)
    from core.bots import hosted
    length = request.headers.get("content-length")
    if not length or not length.isdigit():
        raise HTTPException(status_code=411, detail="Content-Length is required")
    if int(length) > hosted.MAX_PACKAGE_BYTES:
        raise HTTPException(status_code=413, detail="the package is too large")
    body = await request.body()
    if len(body) > hosted.MAX_PACKAGE_BYTES:
        raise HTTPException(status_code=413, detail="the package is too large")
    try:
        raw = json.loads(body)
    except ValueError:
        raise HTTPException(status_code=422, detail="the package is not JSON") from None
    try:
        out = await _run(hosted.store_package, bot_id, raw)
    except hosted.PackageError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    if out.pop("resumed", False):
        from core.bots import triggers
        triggers.check_now(bot_id=bot_id)      # the person resumed it: no start's hold stands
    return out


@router.delete("/bots/{bot_id}")
async def delete_bot(bot_id: str, upto: int = Query(0, ge=0)) -> dict:
    _hive_only()
    _bot(bot_id)
    from core.bots import hosted
    try:
        dropped = await _run(hosted.drop, bot_id, upto)
    except hosted.Unpulled as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    if not dropped:
        raise HTTPException(status_code=404, detail="this Bot is not kept here")
    return {"dropped": bot_id}


@router.get("/bots/{bot_id}/records")
async def bot_records(bot_id: str, after: int = Query(0, ge=0)) -> dict:
    _hive_only()
    _bot(bot_id)
    from core.bots import hosted
    return {"records": await _run(hosted.records_after, bot_id, after)}
