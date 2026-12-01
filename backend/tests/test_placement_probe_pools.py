"""Placement's and the Hive panel probe's AWS calls under load.

Measured cause: the elastic carrier's offers, a location's probe and open_run resolved the
location's boto3 session and read the runtime (GetAgentRuntime, the session quota) through
``asyncio.to_thread``, the default executor the chat path and /health share, building a new
session and control-plane client on every call (28 s for one offers call with one CPU-bound
thread; dispatch cuts offers at OFFERS_TIMEOUT_S, 15 s). GET /api/hive/elastic
(ElasticHive.status) did the same, and rebuilt a botocore session for its SDK check. A
stopped EC2 Hive's start (placement's cold tier) and its stop waited for the default
executor for the session, held one of its threads for the EC2 waiter, and built the SSM
client of its health check on the event loop.

Each test answers one question:
- with the default executor held, do offers, a probe, open_run and the panel's status finish?
- is one session resolved, and one control-plane client made, for repeated calls on one
  location, account and connected account; is the SDK checked once?
- is a session resolved again when the account row or the connected SwarmAI account changed,
  and never kept for the previous SwarmAI account's kept credentials (record method)?
- does a start that waited for its kept session's lock get only the time left?
- with the default executor held, do an EC2 Hive's start and stop finish; is the SSM
  client of the start's health check made off the event loop?
"""
from __future__ import annotations

import asyncio
import sqlite3
import threading
import time
from unittest.mock import AsyncMock, MagicMock, patch

from core.carriers import agentcore as ac
from core.carriers.base import LocationUnavailable, Needs
from tests.test_carriers_agentcore import DID, DID2, FakeSession, _open, world  # noqa: F401
from tests.test_elastic_round_reads import _default_held

HOLD_S = 3.0


def _counting(world, monkeypatch):
    """session_for and the control-plane client counted: (purposes resolved, clients made)."""
    made: list[str] = []

    class Counted(FakeSession):
        def client(self, service, region_name=None, config=None):
            made.append(service)
            return super().client(service, region_name, config)

    def session_for(acct, region, purpose):
        world.purposes.append((acct["id"], region, purpose))
        if acct["id"] in world.refused_accounts:
            from hive.accounts import OtherAccountError
            raise OtherAccountError("another account")
        return Counted(world)
    monkeypatch.setattr(ac, "_session_for", session_for)
    return made


# ── placement and the probe with the default executor held ──────────────────────────

async def test_offers_probe_and_open_run_finish_with_the_default_executor_held(world):  # noqa: F811
    car = world.carrier
    with _default_held(threads=2, seconds=HOLD_S):
        t = time.monotonic()
        [o] = await car.offers(Needs())
        offers_s = time.monotonic() - t
        t = time.monotonic()
        probe = await car.location("ac1").probe()
        probe_s = time.monotonic() - t
        t = time.monotonic()
        h = await _open(world)
        open_s = time.monotonic() - t
    assert o.blocked is None and probe["blocked"] is None and probe["status"] == "READY"
    assert h.run_ref and h.carrier == "agentcore"
    assert offers_s < 1.0, offers_s
    assert probe_s < 1.0, probe_s
    assert open_s < 1.0, open_s


async def test_one_session_and_one_control_client_for_repeated_calls(world, monkeypatch):  # noqa: F811
    made = _counting(world, monkeypatch)
    car = world.carrier
    for _ in range(3):
        await car.offers(Needs())
    await car.location("ac1").probe()
    await car.location("ac1").probe()
    await _open(world)
    await _open(world, DID2)
    # one session per purpose: offers and open_run manage, the probe reads
    assert sorted(p for _a, _r, p in world.purposes) == ["manage", "read"]
    # one control-plane client per kept session, never one per call
    assert made.count(ac.CONTROL_SERVICE) == 2, made


async def test_a_changed_account_is_resolved_again_and_refused(world, monkeypatch):  # noqa: F811
    _counting(world, monkeypatch)
    car = world.carrier
    assert len(await car.offers(Needs())) == 1
    # the account row changed (another key, now refused): session_for decides again
    world.refused_accounts.add("acct1")
    with sqlite3.connect(world.db) as c:
        c.execute("UPDATE hive_accounts SET auth_config = '{\"profile\": \"other\"}' WHERE id = 'acct1'")
    assert await car.offers(Needs()) == []
    assert [p for _a, _r, p in world.purposes] == ["manage", "manage"]


async def test_a_changed_connected_account_is_resolved_again(world, monkeypatch):  # noqa: F811
    # a SwarmAI-account row: its kept session is for the account connected when it was made;
    # another account connected (or none) is another key, and session_for decides again
    _counting(world, monkeypatch)
    from hive import accounts
    with sqlite3.connect(world.db) as c:
        c.execute("UPDATE hive_accounts SET auth_method = ? WHERE id = 'acct1'", (accounts.SWARMAI_METHOD,))
    connected = {"account_id": "123456789012", "region": "us-east-1"}
    monkeypatch.setattr(accounts, "swarmai_account", lambda: connected)
    car = world.carrier
    assert len(await car.offers(Needs())) == 1
    assert len(await car.offers(Needs())) == 1
    assert len(world.purposes) == 1                      # kept while nothing changed
    world.refused_accounts.add("acct1")
    connected = {"account_id": "210987654321", "region": "us-east-1"}
    assert await car.offers(Needs()) == []               # another account connected: refused
    monkeypatch.setattr(accounts, "swarmai_account", lambda: None)
    assert await car.offers(Needs()) == []               # disconnected: refused again
    assert len(world.purposes) == 3
    with __import__("pytest").raises(LocationUnavailable):
        await _open(world)


async def test_a_start_waiting_for_its_session_lock_gets_only_the_time_left(world, monkeypatch):  # noqa: F811
    # another build of the same kept session holds its lock: the start's own timeout is
    # counted once the lock is held, so the wait is not added on top of the dispatch's deadline
    car = world.carrier
    await car.offers(Needs())
    (session,) = [s for _t, s in car._located._kept.values()]
    given = {}
    real = ac.AgentCoreLocation._invoke

    def spy(self, session, runtime_arn, region, sid, payload, timeout, **kw):
        given["t"] = timeout
        return real(self, session, runtime_arn, region, sid, payload, timeout, **kw)
    monkeypatch.setattr(ac.AgentCoreLocation, "_invoke", spy)
    lock = car._located.building(session)
    held = threading.Event()

    def hold():
        with lock:
            held.set()
            time.sleep(1.0)
    t = threading.Thread(target=hold)
    t.start()
    held.wait()
    try:
        await _open(world)
    finally:
        t.join()
    assert given["t"] <= ac.START_TIMEOUT_S - 0.9, given


async def test_a_record_method_session_is_never_kept(world, monkeypatch):  # noqa: F811
    _counting(world, monkeypatch)
    with sqlite3.connect(world.db) as c:
        c.execute("UPDATE hive_accounts SET auth_method = 'record' WHERE id = 'acct1'")
    car = world.carrier
    await car.offers(Needs())
    await car.offers(Needs())
    assert [p for _a, _r, p in world.purposes] == ["manage", "manage"]


# ── the panel: GET /api/hive/elastic ────────────────────────────────────────────────

def _panel(tmp_path, monkeypatch):
    from tests import test_elastic_hive_provisioning as tep
    w = tep.world.__wrapped__(tmp_path, monkeypatch)
    asyncio.run(w.elastic.enable("acct1", tep.REGION))
    return tep, w


def test_the_panel_status_finishes_with_the_default_executor_held(tmp_path, monkeypatch):
    tep, w = _panel(tmp_path, monkeypatch)

    async def go():
        with _default_held(threads=2, seconds=HOLD_S):
            t = time.monotonic()
            out = await w.elastic.status((tep.ACCOUNT, tep.REGION))
            return time.monotonic() - t, out
    took, out = asyncio.run(go())
    (h,) = out["hives"]
    assert h["runtime_status"] == "READY" and h["up_to_date"] is True
    assert took < 1.0, took


def test_the_panel_status_reuses_its_session_client_and_sdk_check(tmp_path, monkeypatch):
    tep, w = _panel(tmp_path, monkeypatch)
    from core import aws_account
    models: list[str] = []
    real_model = aws_account.service_model

    def service_model(service):
        models.append(service)
        return real_model(service)
    monkeypatch.setattr(aws_account, "service_model", service_model)
    from hive import agentcore_provisioner as ep
    getattr(getattr(ep, "_sdk_missing", None), "cache_clear", lambda: None)()
    w.sessions.clear()
    w.calls.clear()

    async def go():
        for _ in range(3):
            await w.elastic.status((tep.ACCOUNT, tep.REGION))
    asyncio.run(go())
    assert [p for _a, _r, p in w.sessions] == ["read"]
    assert w.calls.count(("client", ac.CONTROL_SERVICE)) == 1, w.calls
    assert len(models) <= 1, models


# ── placement's cold tier: an EC2 Hive's start and stop ────────────────────────────

def _ec2_lifecycle():
    from tests.test_hive_provisioner import _make_provisioner_and_mocks
    p, inst, acc, conn = _make_provisioner_and_mocks()
    seen: dict[str, str] = {}
    ec2, ssm, cf = MagicMock(), MagicMock(), MagicMock()
    waiter = MagicMock()
    waiter.wait.side_effect = lambda **kw: time.sleep(0.2)
    ec2.get_waiter.return_value = waiter
    ssm.send_command.return_value = {"Command": {"CommandId": "c1"}}
    ssm.get_command_invocation.return_value = {"Status": "Success", "StandardOutputContent": "HEALTHY"}
    cf.get_distribution.return_value = {"ETag": "E1", "Distribution": {"DistributionConfig": {"Enabled": True}}}
    session = MagicMock()

    def client(name, **kw):
        seen[name] = threading.current_thread().name
        return {"ec2": ec2, "ssm": ssm, "cloudfront": cf}[name]
    session.client.side_effect = client
    patches = [patch.object(p, "_get_instance", new_callable=AsyncMock, return_value=inst),
               patch.object(p, "_get_account", new_callable=AsyncMock, return_value=acc),
               patch.object(p, "_update_instance", new_callable=AsyncMock),
               patch.object(p, "_get_session", return_value=session),
               patch("hive.provisioner.aiosqlite.connect", return_value=conn)]
    return p, patches, seen, ec2


def test_an_ec2_start_and_stop_finish_with_the_default_executor_held():
    p, patches, seen, ec2 = _ec2_lifecycle()
    for x in patches:
        x.start()
    try:
        async def go():
            with _default_held(threads=2, seconds=HOLD_S):
                t = time.monotonic()
                await p.start("inst-1")
                start_s = time.monotonic() - t
                t = time.monotonic()
                await p.stop("inst-1")
                return start_s, time.monotonic() - t
        start_s, stop_s = asyncio.run(go())
    finally:
        for x in reversed(patches):
            x.stop()
    ec2.start_instances.assert_called_once()
    ec2.stop_instances.assert_called_once()
    assert start_s < 1.5, start_s
    assert stop_s < 1.5, stop_s


def test_the_start_health_check_makes_its_ssm_client_off_the_event_loop():
    p, patches, seen, _ec2 = _ec2_lifecycle()
    for x in patches:
        x.start()
    try:
        asyncio.run(p.start("inst-1"))
    finally:
        for x in reversed(patches):
            x.stop()
    assert seen["ssm"] != "MainThread", seen
    assert seen["ssm"].startswith("swarm-hive_lifecycle"), seen
    assert seen["ec2"].startswith("swarm-hive_lifecycle"), seen


# ── item 2: the result check's and the Runs refresh's local steps stay where they are ──

def test_the_result_check_and_the_runs_refresh_wait_for_a_held_default_executor_without_failing(
        world, monkeypatch):  # noqa: F811
    # what keeping their local steps (load, summarise, save, the usage write, the log reads)
    # on the default executor rests on: they wait for it, never fail for the wait, and their
    # own work takes milliseconds (measured: 13 ms and 87 ms idle, 5.0 s under a 5 s hold)
    from core import swarm_out, swarm_out_results
    from core.carriers import registry
    from tests.test_elastic_round_reads import _round
    car = world.carrier
    monkeypatch.setattr(registry, "carrier", lambda name: car)

    async def go():
        h = await _open(world)
        row = _round(world, h, DID)
        await car.state(h)
        t = time.monotonic()
        await swarm_out_results.fetch(row)
        idle = time.monotonic() - t
        with _default_held(threads=2, seconds=1.0):
            t = time.monotonic()
            rec = await swarm_out_results.fetch(row)
            runs = await swarm_out.list_runs()
            held = time.monotonic() - t
        return idle, held, rec, runs
    idle, _held, rec, runs = asyncio.run(go())
    assert rec["fetch_error"] is None and rec["records"]["closed"] is True
    assert isinstance(runs, dict)
    assert idle < 1.0, idle
