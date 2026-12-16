"""chat-turn-liveness P3 (docs/design/chat-turn-liveness.md S2): the failure policy
outside the turn reader -- a failed drain is retried later, a bounded number of times.

Methodology: the real SessionRouter with only the far leaf replaced (the pending-store
calls); timers made short so the delayed retry is observed directly.

- a failed drain delivery schedules a delayed kick; it stops after the limit;
  a delivery forgets the count; a gone session forgets it
"""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from core import session_pending
from core.session_router import SessionRouter


def _router() -> SessionRouter:
    pb = MagicMock()
    pb.build_options = AsyncMock(return_value=MagicMock(model="test", system_prompt="test"))
    return SessionRouter(prompt_builder=pb, config=MagicMock())


@pytest.mark.asyncio
async def test_a_failed_drain_is_retried_later_then_given_up(monkeypatch):
    r = _router()
    r._units["s-dr"] = MagicMock()
    kicks: list[str] = []
    monkeypatch.setattr(r, "kick", lambda sid: kicks.append(sid))
    monkeypatch.setattr(SessionRouter, "_DRAIN_RETRY_DELAYS", (0.01, 0.01, 0.01))
    monkeypatch.setattr(session_pending, "rollback_claim_batch", AsyncMock())
    monkeypatch.setattr(session_pending, "mark_sent_batch", AsyncMock())
    for _ in range(4):
        await r._finalize_pending_delivery("s-dr", [1], delivered_ok=False, saw_error="E")
        await asyncio.sleep(0.05)
    assert kicks == ["s-dr"] * 3, "three delayed retries, then the messages stay queued"
    assert "s-dr" not in r._drain_retries
    # a delivery forgets the count: the next failure starts over
    await r._finalize_pending_delivery("s-dr", [1], delivered_ok=False, saw_error="E")
    await r._finalize_pending_delivery("s-dr", [2], delivered_ok=True, saw_error=None)
    assert "s-dr" not in r._drain_retries


@pytest.mark.asyncio
async def test_a_gone_session_is_forgotten(monkeypatch):
    r = _router()
    kicks: list[str] = []
    monkeypatch.setattr(r, "kick", lambda sid: kicks.append(sid))
    monkeypatch.setattr(SessionRouter, "_DRAIN_RETRY_DELAYS", (0.01, 0.01, 0.01))
    r._retry_drain_later("s-gone")          # the session is not (any more) a unit
    await asyncio.sleep(0.05)
    assert kicks == [] and "s-gone" not in r._drain_retries


def test_every_drain_rollback_schedules_the_retry():
    """Both places a drain's claim is rolled back (the delivery raised; it ended
    undelivered) schedule the delayed retry."""
    import inspect
    src = inspect.getsource(SessionRouter.drain_pending) + inspect.getsource(
        SessionRouter._finalize_pending_delivery)
    rollbacks = src.count("await session_pending.rollback_claim_batch(")
    assert rollbacks >= 2
    import re
    tails = re.findall(r"await session_pending\.rollback_claim_batch\([^)]*\)\n(?:.*\n){0,6}?\s*self\._retry_drain_later\(session_id\)", src)
    assert len(tails) == rollbacks


@pytest.mark.asyncio
async def test_a_delivery_or_shutdown_cancels_the_pending_retry(monkeypatch):
    r = _router()
    r._units["s-c"] = MagicMock()
    kicks: list[str] = []
    monkeypatch.setattr(r, "kick", lambda sid: kicks.append(sid))
    monkeypatch.setattr(SessionRouter, "_DRAIN_RETRY_DELAYS", (0.03, 0.03, 0.03))
    monkeypatch.setattr(session_pending, "mark_sent_batch", AsyncMock())
    r._retry_drain_later("s-c")
    await r._finalize_pending_delivery("s-c", [1], delivered_ok=True, saw_error=None)
    r._retry_drain_later("s-c")
    for sid in list(r._drain_retry_timers):
        r._forget_drain_retry(sid)          # what disconnect_all does first
    await asyncio.sleep(0.08)
    assert kicks == [] and not r._drain_retry_timers and not r._drain_retries


def test_disconnect_all_cancels_the_retry_timers_before_the_worker():
    import inspect
    src = inspect.getsource(SessionRouter.disconnect_all)
    assert src.index("_forget_drain_retry(") < src.index("self._drain_worker_task.cancel()")


@pytest.mark.asyncio
async def test_a_terminally_dropped_drain_forgets_its_retry(monkeypatch):
    r = _router()
    r._units["s-t"] = MagicMock()
    monkeypatch.setattr(r, "kick", lambda sid: None)
    monkeypatch.setattr(session_pending, "mark_sent_batch", AsyncMock())
    r._retry_drain_later("s-t")
    await r._finalize_pending_delivery("s-t", [1], delivered_ok=False, saw_error="E400", terminal=True)
    assert "s-t" not in r._drain_retries and "s-t" not in r._drain_retry_timers
