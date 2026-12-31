"""``POST /api/approved-changes/{id}``: a chat carries out the change the person approved on its card
(``core.approved_change``, which decides whether it may). 409 with ``{"code", "message"}`` when nothing is written."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request

from core import approved_change, caller_identity

router = APIRouter(prefix="/api/approved-changes", tags=["approved-changes"])


@router.post("/{change_id}")
async def post_approved_change(change_id: str, request: Request) -> Any:
    try:
        return await approved_change.carry_out(change_id, caller_identity.of_request(request))
    except approved_change.Refused as exc:
        raise HTTPException(status_code=409, detail={"code": exc.code, "message": str(exc)}) from None
