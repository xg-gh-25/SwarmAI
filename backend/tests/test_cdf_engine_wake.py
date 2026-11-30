"""ASGI boundary test for the CDF wake endpoint.

The route takes no data and only signals the owner worker's event. It has no secret
or peer check of its own any more: like every write it needs a caller credential,
which ``middleware/caller_identity.py`` checks before the route runs (401 without one).
"""
from __future__ import annotations

import asyncio

import httpx
import pytest
from fastapi import FastAPI

from routers.ingestion_wake import router


@pytest.mark.asyncio
async def test_wake_signals_the_owner_event(tmp_path, monkeypatch):
    monkeypatch.setenv("SWARM_DATA_DIR", str(tmp_path))
    from core.ingestion.wake import install_owner_event, uninstall_owner_event

    event = asyncio.Event()
    install_owner_event(event, asyncio.get_running_loop())
    app = FastAPI()
    app.include_router(router)
    try:
        transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 1234))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            assert (await client.post("/api/ingestion/wake")).status_code == 204
        await asyncio.wait_for(event.wait(), timeout=1)
        assert not (tmp_path / "state" / "ingestion_wake.key").exists()   # no key file
    finally:
        uninstall_owner_event()
