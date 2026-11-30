"""The person's CDF redaction route.

Withdrawing written knowledge is the person's decision: ``governed_edit.redact`` takes
the request's caller (``request.state.caller``) and refuses anyone but the person (403),
and CDF's own workers never reach it (they withdraw with their own actor). An agent that
the person asks in chat to withdraw an entry uses ``scripts.knowledge_withdraw`` on the
person's own words of that turn instead.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from core import caller_identity, executors
from core.ingestion.api import StaleRevision
from core.ingestion.governed_edit import redact

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/ingestion", tags=["ingestion"])


class RedactRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    anchor: str = Field(min_length=3)
    reason: str = Field(min_length=1, max_length=500)


class RedactResponse(BaseModel):
    revision: str


@router.post("/redact", response_model=RedactResponse)
async def redact_ingestion_unit(body: RedactRequest, request: Request) -> RedactResponse:
    """Withdraw (delete) one entry, only for the person (403 for any other caller)."""
    caller = caller_identity.of_request(request)
    caller_identity.require_person(caller, "withdrawing written knowledge")
    # CDF may write the same file between the read and the write: the plan is then
    # stale and abandoned (governed_edit.withdraw). One fresh attempt locates the entry
    # by its identity in the file as it is now; still changing → 409, never a 500.
    for attempt in (1, 2):
        try:
            revision = await executors.run_in(
                "io", lambda: redact(body.anchor, body.reason, caller=caller),
            )
            break
        except StaleRevision as exc:
            if attempt == 2:
                logger.warning("CDF redact stale twice for %s: %s", body.anchor, exc)
                raise HTTPException(status_code=409, detail="This entry changed; refresh and try again") from exc
        except (ValueError, PermissionError) as exc:
            logger.warning("CDF redact refused for %s: %s", body.anchor, exc)
            raise HTTPException(status_code=400, detail="This entry cannot be withdrawn") from exc
    return RedactResponse(revision=revision)
