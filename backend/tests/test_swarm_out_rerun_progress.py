"""A correction being sent shows the step it is in (core/swarm_out ``rerun``,
``sending_of``; route ``GET /api/swarm-out/runs/{id}/sending``).

The re-run route blocks for the whole new round (opening it on Elastic Workers, syncing
the Brain, preparing the workspace, starting the session: about a minute), so each step
is published in memory as it starts and ends, under the names the dispatch's timings use,
and the run card reads it. Each test answers one question:

- while a correction is sent, does ``sending_of`` (and the route, and the ``/runs`` row)
  name the step it is in and the steps it took; once sent, is it gone;
- when it fails, does the failure stay readable (the error, the steps it took) until the
  next correction replaces it, and does a cancelled request say so.
"""
from __future__ import annotations

import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import swarm_out as so
from core import swarm_out_results
from core.carriers import registry
from core.carriers.base import RunHandle
from tests.caller_helpers import with_caller
from tests.test_carriers_dispatch_layer import DID, LEGACY, _Reopening, world  # noqa: F401

OPEN_STEP = "opening a round on Elastic Workers rt"


class _Slow(_Reopening):
    """Opens the next round as one named step of the correction's deadline, and looks at
    what the card would read while that step runs. *spent*: seconds the opening is made to
    have used of the correction's deadline."""
    spent = 0.0

    async def next_round(self, handle, dispatch_id, deadline=None):
        started = __import__("time").monotonic()
        deadline.begin(OPEN_STEP)
        self.world["mid"] = so.sending_of(dispatch_id)
        deadline._at -= self.spent
        try:
            return RunHandle(carrier="fake", location_id="rt", round=handle.round + 1, run_ref=None)
        finally:
            deadline.took(OPEN_STEP, started)


@pytest.fixture
def rerun_world(world, monkeypatch):  # noqa: F811
    row = {**{k: v for k, v in LEGACY.items() if k != "project_agent"}, "session_id": "sess-old",
           "rounds": [RunHandle(carrier="fake", location_id="rt", round=1, run_ref="sess-old").to_row()]}
    monkeypatch.setattr(so, "_read_log", lambda: [dict(row)])
    monkeypatch.setitem(registry._MAKERS, "fake", lambda: _Slow(world))
    monkeypatch.delitem(registry._made, "fake", raising=False)
    monkeypatch.setattr(swarm_out_results, "load", lambda did: {})
    monkeypatch.setattr(swarm_out_results, "turn_started", lambda did: None)
    so._CORRECTIONS.clear()
    yield world
    so._CORRECTIONS.clear()


def _route_view(dispatch_id: str):
    from routers.swarm_out import router
    app = FastAPI()
    with_caller(app)
    app.include_router(router, prefix="/api/swarm-out")
    r = TestClient(app).get(f"/api/swarm-out/runs/{dispatch_id}/sending")
    assert r.status_code == 200, r.text
    return r.json()["sending"]


def test_a_rerun_publishes_its_steps_and_its_failure(rerun_world, monkeypatch):
    w = rerun_world
    assert asyncio.run(so.rerun(DID, "do it again"))["sent"] is True
    # while the round was being opened, the card could read that step
    mid = w["mid"]
    assert mid is not None and mid["now"] == OPEN_STEP and mid["error"] is None
    # sent: nothing is shown any more
    assert so.sending_of(DID) is None and _route_view(DID) is None

    # a failure after the round opened: the error and the steps it took stay readable
    async def refuse(self, handle):
        raise so.SwarmOutError("Hive worker-1 did not answer; nothing was sent")
    monkeypatch.setattr(_Slow, "connect", refuse)
    with pytest.raises(so.SwarmOutError):
        asyncio.run(so.rerun(DID, "and again"))
    got = so.sending_of(DID)
    assert got["error"] == "Hive worker-1 did not answer; nothing was sent"
    assert [s["step"] for s in got["steps"]] == [OPEN_STEP] and got["now"] is None and got["ended_at"]
    assert _route_view(DID) == got
    # the /runs row carries it too, as of the answer (never the snapshot's)
    rows = [{"dispatch_id": DID}, {"dispatch_id": "so_ffffffffffff", "sending": {"stale": True}}]
    so._with_sending(rows)
    assert rows[0]["sending"] == got and "sending" not in rows[1]
    # the next correction replaces it, and once sent leaves nothing
    monkeypatch.setattr(_Slow, "connect", _Reopening.connect)
    assert asyncio.run(so.rerun(DID, "once more"))["sent"] is True
    assert so.sending_of(DID) is None


def test_a_cancelled_rerun_says_it_was_not_confirmed(rerun_world, monkeypatch):
    async def hang(self, handle):
        raise asyncio.CancelledError()
    monkeypatch.setattr(_Slow, "connect", hang)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(so.rerun(DID, "do it again"))
    assert "cancelled" in so.sending_of(DID)["error"]


def test_a_failure_shown_expires(rerun_world, monkeypatch):
    p = so._sending_begin(DID)
    so._sending_end(DID, p, so.SwarmOutError("no"))
    assert so.sending_of(DID)["error"] == "no"
    p["_ended"] -= so.SENDING_KEEP_S + 1
    assert so.sending_of(DID) is None and DID not in so._CORRECTIONS


def test_the_new_round_keeps_its_own_budget(rerun_world, monkeypatch):
    """Opening the round (a lock wait, the take-back, packing, the start) does not come out
    of the new round's own DISPATCH_DEADLINE_S: its steps still record into the same
    timings and progress the card reads."""
    seen = {}
    real = so._rerun_on_new_round

    async def spy(*a, **k):
        seen["deadline"] = a[7] if len(a) > 7 else k.get("deadline")
        return await real(*a, **k)
    monkeypatch.setattr(so, "_rerun_on_new_round", spy)
    monkeypatch.setattr(_Slow, "spent", so.DISPATCH_DEADLINE_S - 30)
    assert asyncio.run(so.rerun(DID, "do it again"))["sent"] is True
    d = seen["deadline"]
    assert d.left() > so.DISPATCH_DEADLINE_S - 30
    assert d.timings[0]["step"] == OPEN_STEP                    # one list of steps, in order


def test_a_correction_being_sent_is_not_a_session_dispatching(rerun_world):
    """The two marks are two tables: a dispatch id under a correction is no session of
    ``is_sending``, and a session's mark is no correction the card shows."""
    so._sending_begin(DID)
    assert so.is_sending(DID) is False
    with so.sending("s-1"):
        assert so.is_sending("s-1") and so.sending_of("s-1") is None
    assert so.sending_of(DID) is not None
