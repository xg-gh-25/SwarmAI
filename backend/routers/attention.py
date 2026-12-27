"""Attention API — the unified "Need You" channel read endpoint.

Design: Knowledge/Designs/2026-08-08-unified-need-you-channel-design.md

    GET /api/attention            → aggregate all 5 sources, normalized+tiered
    GET /api/attention?brain=<P>  → only that brain's items (governance excluded)
    POST /api/attention/auto/report → the Swarm Out session's report on an attempt at
                                      one of Swarm's own items (core.attention_auto)

Single source of truth behind BOTH the frontend needs-you overlay AND agent
SENSE ("show me / handle Need You"). Read-only, fail-soft (a broken source logs
+ returns [] rather than blanking the channel). No /act endpoint: a card the person
decides on calls its source's own person-only route with the ids in the item's
``dispatch.context`` (design 2026-12-14-needs-you-direct-actions); any other item's
``dispatch.message`` is put into a chat tab.
"""
from __future__ import annotations

from core import executors
import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from jobs.paths import SWARMWS
from core import attention_authority

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/attention", tags=["attention"])


@router.get("")
async def get_attention(brain: Optional[str] = None):
    """Return the unified attention queue.

    `brain` (optional): scope to one project. Governance (OS-level, brain=None)
    is excluded from a per-brain query — this is what makes a brain card's
    pending count truthful (includes escalation, excludes OS-level governance).

    Offloaded to a thread: the paused-run source stat()s+parses every run file
    (see pipelines._load_pipeline_runs), which would block the event loop inline.
    """
    result = await executors.run_nav(
        attention_authority.collect, SWARMWS, brain=brain
    )
    return result.to_dict()


class AttemptReport(BaseModel):
    """What the Swarm Out session says about one attempt at one of Swarm's items."""
    attempt: str = Field(..., min_length=1, max_length=64)
    outcome: str = Field(..., max_length=20)
    reason: Optional[str] = Field(None, max_length=20)
    note: str = Field("", max_length=4000)
    clears_at: Optional[str] = Field(None, max_length=40)


@router.post("/auto/report")
async def report_attempt(body: AttemptReport, request: Request):
    """Record the outcome of an open attempt (core.attention_auto.report): only the agent
    session the attempt was sent to may report it (403 for anyone else, the person
    included: the person decides an item in its card, never by answering for Swarm), and
    only on that attempt (404 when it is not open). ``needs_person`` names one of the four
    person reasons (422 otherwise); ``resolved`` may carry ``clears_at``, the time a fixed
    item clears by when it counts a past period (it is not sent again before then)."""
    from core import attention_auto, caller_identity
    status, message = attention_auto.report(caller_identity.of_request(request), body.attempt,
                                            body.outcome, body.reason, body.note, body.clears_at)
    if status != 200:
        raise HTTPException(status_code=status, detail=message)
    return {"status": "recorded"}
