"""A store isolated at boot (core.data_safety): the person recovers or discards it from
its Needs You card.

    POST /api/db-recovery/recover  {isolated_path}  → {status: "recorded", ...} | 403 | 404 | 409
    POST /api/db-recovery/discard  {isolated_path}  → {status: "trashed", moved: [...]} | 403 | 404 | 409

Both are the person's (``caller_identity.require_person``: 403 for an agent, a job or the
system, checked before anything is read). Only a path that is exactly a still-pending
entry of the recovery marker is acted on, so neither route can move any other file.

RECOVER never swaps a live database: the isolated copy is read-checked on a scratch copy
(``data_safety.check_recoverable``; a copy that is still damaged is refused with the
reason, 409), and the choice is RECORDED; the swap runs at the next backend start, before
data.db is opened (``data_safety.apply_recovery_choices``). The route never restarts
anything: the card says it takes effect after a restart, which the person does.
DISCARD moves the isolated file and its sidecars to the Trash, never deletes them (STEERING
#20); a file that was left in place (the live settings file) is never discarded here (409).
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from config import get_app_data_dir
from core import caller_identity, data_safety, executors

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/db-recovery", tags=["db-recovery"])


class IsolatedBody(BaseModel):
    isolated_path: str = Field(min_length=1, max_length=4096)


def _recover(path: str) -> dict:
    if data_safety.find_pending(get_app_data_dir(), path) is None:
        raise LookupError(path)
    if data_safety.isolated_store_kind(path) != "db":
        raise ValueError("Only an isolated data.db is recovered here; a settings file is "
                         "repaired by hand (ask Swarm in chat).")
    why = data_safety.check_recoverable(path)
    if why:
        raise ValueError(f"The preserved copy is still damaged ({why}); recovering it as it "
                         "is would only isolate it again at the next start. Ask Swarm in chat "
                         "about repairing it, or discard it.")
    data_safety.record_recovery_choice(get_app_data_dir(), path)
    return {"status": "recorded", "isolated_path": path, "takes_effect": "next_start"}


def _discard(path: str) -> dict:
    return {"status": "trashed", "moved": data_safety.discard_isolated(get_app_data_dir(), path)}


async def _act(request: Request, what: str, fn, path: str) -> dict:
    caller_identity.require_person(caller_identity.of_request(request), what)
    try:
        # the read check copies a whole database: a long action, off the overlay pool
        return await executors.run_nav_action(fn, path)
    except LookupError:
        raise HTTPException(status_code=404, detail="Nothing is waiting for that file any more")
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except Exception:
        logger.warning("db_recovery: %s of %s failed", what, path, exc_info=True)
        raise HTTPException(status_code=500, detail="That could not be done; nothing was changed")


@router.post("/recover")
async def recover(body: IsolatedBody, request: Request):
    return await _act(request, "recovering preserved data", _recover, body.isolated_path)


@router.post("/discard")
async def discard(body: IsolatedBody, request: Request):
    return await _act(request, "discarding preserved data", _discard, body.isolated_path)
