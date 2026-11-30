"""FastAPI endpoint for CDF worker wakeups.

- ``wake_ingestion`` accepts no data and only signals the local owner event. Like every
  write it needs a caller credential (``middleware/caller_identity.py`` answers 401
  without one); any caller that has one may wake the worker.
"""
from __future__ import annotations

from fastapi import APIRouter, Response

from core.ingestion.wake import signal_local

router = APIRouter(prefix="/api/ingestion", tags=["ingestion"])


@router.post("/wake", status_code=204)
async def wake_ingestion() -> Response:
    """Signal the in-process worker."""
    signal_local()
    return Response(status_code=204)
