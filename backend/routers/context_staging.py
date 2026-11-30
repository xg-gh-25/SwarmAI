"""Staged context-file changes (core.context_staging): read them, and adopt or discard one.

    GET  /api/context-staging               → {"items": [pending record summary + diff]}
    GET  /api/context-staging/{id}          → one record + diff
    POST /api/context-staging/{id}/adopt    → 200 record | 403 | 404 | 409 conflict / not adoptable | 422 guard
    POST /api/context-staging/{id}/discard  → 200 record | 403 | 404 | 409 already adopted

Both POSTs are the person's (``context_staging.adopt`` / ``discard`` check the request's
caller, ``core.caller_identity.require_person``): an agent, a job or a request with no
credential gets 403 (401 without a credential, from the middleware).

The person's actions for a Needs You item (the chat card path is
``security_hooks.create_ask_question_gate`` → ``context_staging.record_card_answer``).
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from core import caller_identity, context_staging, executors

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/context-staging", tags=["context-staging"])


def _view(record: dict[str, Any]) -> dict[str, Any]:
    out = context_staging._summary(record)
    out["diff"] = context_staging.diff(record)
    return out


def _list() -> list[dict[str, Any]]:
    return [_view(r) for r in context_staging.pending()]


def _one(record_id: str) -> dict[str, Any]:
    record = context_staging.get(record_id)
    if record is None:
        raise LookupError(record_id)
    return _view(record)


async def _act(fn, record_id: str, caller) -> dict[str, Any]:
    from core.memory_guard import MemoryGuardError
    caller_identity.require_person(caller, "deciding a staged context change")
    try:
        record = await executors.run_nav(lambda: fn(record_id, caller=caller))
    except LookupError:
        raise HTTPException(status_code=404, detail="No such staged change")
    except (context_staging.StagedConflict, context_staging.NotAdoptable) as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except MemoryGuardError as exc:
        # the reason names the phrase to reword (as the editor's save does)
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception:
        logger.warning("context_staging: %s of %s failed", fn.__name__, record_id, exc_info=True)
        raise HTTPException(status_code=500, detail="The staged change could not be applied")
    return context_staging._summary(record)


@router.get("")
async def list_staged():
    return {"items": await executors.run_nav(_list)}


@router.get("/{record_id}")
async def get_staged(record_id: str):
    try:
        return await executors.run_nav(_one, record_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="No such staged change")


@router.post("/{record_id}/adopt")
async def adopt_staged(record_id: str, request: Request):
    return await _act(context_staging.adopt, record_id, caller_identity.of_request(request))


@router.post("/{record_id}/discard")
async def discard_staged(record_id: str, request: Request):
    return await _act(context_staging.discard, record_id, caller_identity.of_request(request))
