"""A Hive reports when its session last published an event (core/session_events
``last_event_at``), on both carriers, and the Host keeps only a valid time
(core/swarm_out ``_session_states`` / ``_round_states``, core/carriers/agentcore
``AgentCoreCarrier.last_event_at``).

Each test answers one question:
- does the hub stamp the Hive's own time on an event that shows work moving (a turn's
  start, a tool call starting and ending, an assistant block, a background agent's
  progress), never on a keep-alive, a retry notice or a state snapshot (so the probe never
  moves the clock it reads), and does the streaming-state entry carry it (EC2/SSH Hive)?
- does the Host keep a finite positive time from a Hive's entry and read anything else
  (an older Hive sends none) as unknown?
- does an Elastic Worker's heartbeat carry the newest event time, and does the Host read
  it only from a fresh heartbeat (a stale one, or an image older than the field, is
  unknown)?
- does a refresh read the time only for an elastic round that runs, and keep the state
  when the time cannot be read?
"""
from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace

import httpx
import pytest

from core import session_events, swarm_out
from core.carriers import agentcore as car
from core.session_state import session_state_entry
from core.session_unit import SessionState, SessionUnit
from tests.test_carriers_agentcore import _open, world  # noqa: F401
from tests.test_hive_agentcore_mode import AC_SID, HIVE_SID, Router, Unit, ac, pm  # noqa: F401


@pytest.fixture
def hub(monkeypatch):
    """A fresh process-wide hub, and the clock it stamps with."""
    h = session_events.SessionEventHub()
    monkeypatch.setattr(session_events, "_hub", h)
    clock = {"t": 1_700_000_000.0}
    monkeypatch.setattr(session_events.time, "time", lambda: clock["t"])
    return SimpleNamespace(hub=h, clock=clock)


def _at(hub, t: float) -> None:
    hub.clock["t"] = t


async def test_the_hub_stamps_progress_and_the_entry_reports_it(hub):
    h = hub.hub
    sid = "S-last-event"
    assert h.last_event_at(sid) is None and h.newest_event_at() is None   # nothing yet
    t = hub.clock["t"]
    h.publish(sid, {"type": "turn_start", "source": "chat"}, turn_id="t1")
    assert h.last_event_at(sid) == t
    # the events of a turn's work: a tool call's start and its result, an assistant block
    for k, ev in enumerate(({"type": "assistant", "content": [{"type": "tool_use", "name": "Bash"}]},
                            {"type": "tool_result", "content": "ok"},
                            {"type": "text_delta", "text": "x"}), start=1):
        _at(hub, t + 60 * k)
        h.publish(sid, ev, turn_id="t1")
        assert h.last_event_at(sid) == t + 60 * k, ev["type"]
    moved = t + 180
    # keep-alives, a retry notice and the state snapshots never move it
    for k, etype in enumerate(sorted(session_events.NOT_PROGRESS_TYPES), start=1):
        _at(hub, moved + 600 * k)
        h.publish(sid, {"type": etype}, turn_id="t1" if etype != "session_state" else "")
        assert h.last_event_at(sid) == moved, etype
    # a background agent's progress (published outside any turn) does
    _at(hub, moved + 7200)
    h.publish(sid, {"type": "background_agents", "agents": []}, turn_id="")
    assert h.last_event_at(sid) == moved + 7200
    # the newest of every session here; a relayed session is a Hive's, not this process's
    _at(hub, moved + 9000)
    h.publish("S-relayed", {"type": "turn_start"}, turn_id="t9")
    h.mark_relayed("S-relayed")
    assert h.newest_event_at() == moved + 7200
    h.unmark_relayed("S-relayed")
    assert h.newest_event_at() == moved + 9000
    # the streaming-state entry (an EC2/SSH Hive's probe) carries the session's time, and
    # reading it (it refreshes the activity, which may publish) does not move it
    unit = SessionUnit(session_id=sid, agent_id="default")
    unit._transition(SessionState.IDLE)
    unit._transition(SessionState.STREAMING)
    _at(hub, moved + 99_999)
    entry = await session_state_entry(unit)
    assert entry["last_event_at"] == moved + 7200
    assert h.last_event_at(sid) == moved + 7200
    other = SessionUnit(session_id="S-none", agent_id="default")
    other._transition(SessionState.IDLE)
    assert (await session_state_entry(other))["last_event_at"] is None


def _serve(monkeypatch, sessions: dict) -> None:
    def hive(request):
        return httpx.Response(200, json={"sessions": sessions})
    monkeypatch.setattr(swarm_out, "_client", lambda inst, timeout=None: httpx.AsyncClient(
        base_url="http://hive", transport=httpx.MockTransport(hive)))


@pytest.mark.parametrize("sent, kept", [
    (1_700_000_123.5, 1_700_000_123.5), (1_700_000_000, 1_700_000_000.0),
    ("1700000000", None), (True, None), (0, None), (-5, None), ({"t": 1}, None), ([1], None), (None, None),
    ("missing", None)])
def test_the_host_keeps_only_a_valid_time_from_the_hive(monkeypatch, sent, kept):
    entry = {"streaming": True, "waiting_input": False, "activity": "streaming"}
    if sent != "missing":
        entry["last_event_at"] = sent
    _serve(monkeypatch, {"s1": entry})
    got = asyncio.run(swarm_out._session_states({"id": "h1", "name": "h1"}))
    assert got["s1"]["last_event_at"] == kept
    assert got["s1"]["streaming"] is True


async def test_the_hosts_reading_of_a_real_entry_keeps_its_time(hub, monkeypatch):
    """What an EC2/SSH Hive serves (its own entry producer) is what the Host keeps."""
    sid = "S-served"
    hub.hub.publish(sid, {"type": "turn_start"}, turn_id="t1")
    unit = SessionUnit(session_id=sid, agent_id="default")
    unit._transition(SessionState.IDLE)
    unit._transition(SessionState.STREAMING)
    _serve(monkeypatch, {sid: json.loads(json.dumps(await session_state_entry(unit)))})
    got = await swarm_out._session_states({"id": "h1", "name": "h1"})
    assert got[sid]["last_event_at"] == hub.clock["t"]


# ── Elastic Workers ──────────────────────────────────────────────────────────────

async def test_the_elastic_heartbeat_carries_the_time_and_the_host_reads_it(ac, pm, hub, monkeypatch):  # noqa: F811
    key = f"bridge/{AC_SID}/heartbeat.json"
    clock = {"t": 1_700_000_500.0}
    monkeypatch.setattr(ac.mod, "time", SimpleNamespace(time=lambda: clock["t"]))
    busy = Router(Unit(HIVE_SID, SessionState.STREAMING))
    # no event yet (a backend just started): the heartbeat names none
    await ac.mod.sync_pass(router=busy, pm=pm, workspace=ac.ws)
    assert json.loads(ac.s3.objects[key]) == {"at": clock["t"], "every": ac.mod.HEARTBEAT_S}
    # a session here published an event: the next due heartbeat carries its time
    hub.hub.publish(HIVE_SID, {"type": "tool_use", "name": "Bash"}, turn_id="t1")
    event_at = hub.clock["t"]
    clock["t"] += ac.mod.HEARTBEAT_S
    await ac.mod.sync_pass(router=busy, pm=pm, workspace=ac.ws)
    body = json.loads(ac.s3.objects[key])
    assert body == {"at": clock["t"], "every": ac.mod.HEARTBEAT_S, "last_event_at": event_at}

    # the Host reads it from a fresh heartbeat only
    now = body["at"] + 30
    assert car.event_time_of(body, now) == event_at
    assert car.event_time_of(body, body["at"] + 2 * body["every"] + car.END_MARGIN_S + 1) is None
    assert car.event_time_of({"at": body["at"], "every": body["every"]}, now) is None   # an older image
    for bad in ({"at": body["at"], "last_event_at": "x"}, {"at": body["at"], "last_event_at": True},
                {"at": body["at"], "last_event_at": 0}, {"at": "x", "last_event_at": event_at},
                [1, 2], None):
        assert car.event_time_of(bad, now) is None, bad


async def test_the_elastic_carrier_reads_the_time_of_its_round(world, monkeypatch):  # noqa: F811
    h = await _open(world)
    hb = f"bridge/{h.run_ref}/heartbeat.json"
    assert await world.carrier.last_event_at(h) is None                       # no heartbeat
    t = time.time()
    world.s3.put(hb, {"at": t - 10, "every": car.HEARTBEAT_S, "last_event_at": t - 4000})
    assert await world.carrier.last_event_at(h) == pytest.approx(t - 4000)
    world.s3.put(hb, {"at": t - 10, "every": car.HEARTBEAT_S})                 # an older image
    assert await world.carrier.last_event_at(h) is None
    world.s3.put(hb, b"not json")
    assert await world.carrier.last_event_at(h) is None


def test_a_refresh_reads_the_time_only_for_a_running_elastic_round():
    class Car:
        def __init__(self, state, at=None, fail=False):
            self.st, self.at, self.fail, self.read = state, at, fail, 0

        async def state(self, h):
            return self.st

        async def last_event_at(self, h):
            self.read += 1
            if self.fail:
                raise RuntimeError("s3 down")
            return self.at

    running = Car(("running", "streaming"), 1_700_000_000.0)
    stopped = Car(("stopped", "idle"), 1_700_000_000.0)
    failing = Car(("running", "streaming"), fail=True)
    junk = Car(("running", "streaming"), "yesterday")
    old = SimpleNamespace(state=running.state)                      # a carrier without it
    rows = [{"dispatch_id": f"so_{k}"} for k in range(5)]
    got = asyncio.run(swarm_out._round_states([(rows[0], None, running), (rows[1], None, stopped),
                                               (rows[2], None, failing), (rows[3], None, junk),
                                               (rows[4], None, old)]))
    assert got[id(rows[0])] == ("running", "streaming", 1_700_000_000.0)
    assert got[id(rows[1])] == ("stopped", "idle", None) and stopped.read == 0
    assert got[id(rows[2])] == ("running", "streaming", None)        # the state stands
    assert got[id(rows[3])] == ("running", "streaming", None)
    assert got[id(rows[4])] == ("running", "streaming", None)
