"""The elastic carrier's round reads (results, checks, usage, diagnose state and logs)
under load.

Measured cause: AgentCoreCarrier.outputs (the record pull, then checks.json), usage
(usage.json) and round_state (state.json) ran on the event loop's default executor
(``asyncio.to_thread``), and the Runs refresh's result check bounded outputs and usage
with one ``asyncio.wait_for`` that also counted the wait for a thread. With the default
executor held each read waited for it (5.0 s for a 5 s hold) and a result check whose
bound was shorter than the hold ended ``hive_silent``; while a pull waited on S3 it held
a default-executor thread, so a Runs refresh with two result checks pulling waited 3.0 s.

Each test answers one question:
- with the default executor saturated, do outputs, usage's read, round_state and the
  diagnose log read still finish?
- is one S3 client reused across them?
- does a read's bound count from its start, not the wait for a thread; does a read past
  its time stop at its next S3 call; is a read no thread starts dropped before it runs?
- is a result check of an elastic round not failed for the time it waited?
- does a Runs refresh finish while two result checks pull on a two-thread default executor?
- does elastic_s3 have a thread for every read a refresh starts, with record pulls limited
  whoever starts them; is the diagnose log read off nav_action, its wait bounded?
- does an EC2 Hive run's record pull keep its PULL_TIMEOUT_S bound?
"""
from __future__ import annotations

import asyncio
import contextlib
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from core import executors, swarm_out, swarm_out_results
from tests.test_carriers_agentcore import (ARN, DID, DID2, _hive_record, _open, _to_s3,  # noqa: F401
                                           _usage_row, world)
from tests.test_carriers_agentcore import ac

HOLD_S = 3.0


@contextlib.contextmanager
def _default_held(threads: int = 1, seconds: float = HOLD_S):
    """Inside a running loop: the loop's default executor has ``threads`` threads, each
    held until the block ends (every ``asyncio.to_thread`` queues behind them)."""
    loop = asyncio.get_running_loop()
    loop.set_default_executor(ThreadPoolExecutor(max_workers=threads, thread_name_prefix="busy-default"))
    release = threading.Event()
    for _ in range(threads):
        loop.run_in_executor(None, release.wait, seconds)
    try:
        yield
    finally:
        release.set()


def _hold_pool(name: str, seconds: float) -> threading.Event:
    pool = executors.get_pool(name)
    release = threading.Event()
    for _ in range(executors._POOL_SPECS[name]):
        pool.submit(release.wait, seconds)
    return release


def _round(w, h, did):
    """A round with its record, check record, usage and state in S3; its dispatch row."""
    sid = h.run_ref
    ws = w.tmp / f"ws-{did}"
    _hive_record(ws, sid)
    _to_s3(w, ws, sid)
    w.s3.put(f"bridge/{sid}/checks.json", {"at": 1.0, "orders": [
        {"work_id": did, "checks": [{"id": "backend-bvt", "exit": 0}]}]})
    w.s3.put(f"bridge/{sid}/usage.json", {"rows": [_usage_row(1)]})
    w.s3.put(f"bridge/{sid}/state.json", {"state": "running"})
    return {"dispatch_id": did, "hive_id": "ac1", "hive": "elastic", "session_id": f"chat-{did}",
            "sent_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "rounds": [h.to_row()]}


def _threads_of(w, monkeypatch):
    """Record the thread each S3 call of the fake runs on: key -> thread name."""
    seen: dict[str, str] = {}
    real = w.s3.get_object

    def get_object(Bucket, Key, **kw):
        seen[Key] = threading.current_thread().name
        return real(Bucket=Bucket, Key=Key, **kw)
    monkeypatch.setattr(w.s3, "get_object", get_object)
    return seen


class _Logs:
    def describe_log_groups(self, **kw):
        # the runtime's one log group: the root, the runtime id of the fixture's ARN, an endpoint
        runtime = ac.parse_runtime_arn(ARN)["runtime_id"]
        return {"logGroups": [{"logGroupName": ac.LOG_GROUP_ROOT + runtime + "-DEFAULT"}]}

    def describe_log_streams(self, **kw):
        return {"logStreams": []}

    def filter_log_events(self, **kw):
        return {"events": []}


# ── with the default executor saturated ─────────────────────────────────────────

def test_round_reads_finish_with_the_default_executor_saturated(world, monkeypatch):  # noqa: F811
    car = world.carrier
    seen = _threads_of(world, monkeypatch)
    _logs_world(world, monkeypatch)

    async def go():
        h = await _open(world)
        row = _round(world, h, DID)
        await car.state(h)                       # session and client made before the hold
        out = {}
        with _default_held():
            t = time.monotonic()
            out["outputs"] = await asyncio.wait_for(car.outputs(h, DID, row), 2.0)
            out["outputs_s"] = time.monotonic() - t
            t = time.monotonic()
            out["round_state"] = await asyncio.wait_for(car.round_state(h), 2.0)
            out["round_state_s"] = time.monotonic() - t
            t = time.monotonic()
            out["logs"] = await asyncio.wait_for(car.log_events(h, time.time() - 60, time.time(), [h.run_ref]), 2.0)
            out["logs_s"] = time.monotonic() - t
            # usage: its read must be done well before the hold ends; the ledger write
            # after it is local and waits for the default executor
            t = time.monotonic()
            usage = asyncio.ensure_future(car.usage(h, DID))
            for _ in range(100):
                if f"bridge/{h.run_ref}/usage.json" in seen:
                    break
                await asyncio.sleep(0.02)
            out["usage_read_s"] = time.monotonic() - t
        out["usage"] = await usage
        return h, out
    h, out = asyncio.run(go())
    assert out["outputs"]["supported"] and out["outputs"]["closed"] and out["outputs"]["error"] is None
    assert [(c["id"], c["exit"]) for c in out["outputs"]["check_records"]] == [("backend-bvt", 0)]
    assert out["round_state"] == {"state": "running"}
    assert out["logs"]["groups"] and out["logs"]["events"] == []
    assert out["usage"]["rows"] == 1
    assert out["outputs_s"] < 2.0 and out["round_state_s"] < 2.0 and out["logs_s"] < 2.0
    assert out["usage_read_s"] < 2.0
    # every S3 read of the round ran on the carrier's own pool, never the default one
    sid = h.run_ref
    for key in (f"bridge/{sid}/checks.json", f"bridge/{sid}/usage.json", f"bridge/{sid}/records/manifest/000001.json"):
        assert seen[key].startswith("swarm-elastic_s3"), (key, seen[key])


def test_round_reads_reuse_one_client(world):  # noqa: F811
    car = world.carrier

    async def go():
        h = await _open(world)
        row = _round(world, h, DID)
        world.purposes.clear()
        for _ in range(2):
            await car.outputs(h, DID, row)
            await car.usage(h, DID)
            await car.round_state(h)
        return h
    asyncio.run(go())
    assert [p for p in world.purposes if p[2] == "read"] == [("acct1", "us-east-1", "read")]
    assert [k for k in car._s3_clients if k[1] == "read"] == [("ac1", "read", "us-east-1")]


# ── the bound counts the read, not the wait for a thread ────────────────────────

def test_a_round_read_waits_for_a_thread_without_failing(world, monkeypatch):  # noqa: F811
    for name in ("RESULTS_READ_S", "ROUND_READ_S"):
        monkeypatch.setattr(ac, name, 0.4, raising=False)
    car = world.carrier

    async def go():
        h = await _open(world)
        row = _round(world, h, DID)
        await car.state(h)
        release = _hold_pool("elastic_s3", 0.8)     # every thread busy longer than a bound
        try:
            got = await car.outputs(h, DID, row)
            st = await car.round_state(h)
        finally:
            release.set()
        return got, st
    got, st = asyncio.run(go())
    assert got["error"] is None and got["closed"]
    assert [(c["id"], c["exit"]) for c in got["check_records"]] == [("backend-bvt", 0)]
    assert st == {"state": "running"}


def test_a_round_read_past_its_time_stops_at_its_next_s3_call(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ac, "RESULTS_READ_S", 0.4, raising=False)
    car = world.carrier
    calls: list[str] = []

    async def go():
        h = await _open(world)
        row = _round(world, h, DID)
        await car.state(h)
        real_get, real_list = world.s3.get_object, world.s3.list_objects_v2

        def get_object(**kw):
            calls.append(kw["Key"])
            time.sleep(0.3)
            return real_get(**kw)

        def list_objects_v2(**kw):
            calls.append("list")
            time.sleep(0.3)
            return real_list(**kw)
        monkeypatch.setattr(world.s3, "get_object", get_object)
        monkeypatch.setattr(world.s3, "list_objects_v2", list_objects_v2)
        t = time.monotonic()
        with pytest.raises(TimeoutError) as e:
            await car.outputs(h, DID, row)
        took = time.monotonic() - t
        await asyncio.sleep(1.5)                    # the abandoned pull has had its time
        return took, e.value
    took, err = asyncio.run(go())
    assert took < 1.0
    assert hasattr(err, "queued") and hasattr(err, "ran")      # executors.RunTimeout
    # the listing and the first manifest entry began within the 0.4 s; nothing after
    assert calls[0] == "list" and len(calls) == 2, calls


def test_a_round_read_with_no_thread_is_dropped_before_it_runs(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ac, "ROUND_READ_QUEUE_MAX_S", 0.2, raising=False)
    car = world.carrier
    seen = _threads_of(world, monkeypatch)

    async def go():
        h = await _open(world)
        world.s3.put(f"bridge/{h.run_ref}/state.json", {"state": "running"})
        await car.state(h)
        seen.clear()
        release = _hold_pool("elastic_s3", 0.8)
        t = time.monotonic()
        with pytest.raises(ac.AgentCoreError) as e:
            await car.round_state(h)
        took = time.monotonic() - t
        await asyncio.sleep(1.0)
        release.set()
        return took, e.value
    took, err = asyncio.run(go())
    assert took < 0.6 and "StartTimeout" in str(err)
    assert seen == {}                                # never started after it was dropped


# ── the Runs refresh's result check ─────────────────────────────────────────────

def test_a_result_check_is_not_failed_for_its_wait_on_the_default_executor(world, monkeypatch):  # noqa: F811
    # the outer bound that counted the queue, and the carrier's own read bounds, all 0.5 s;
    # the default executor and the carrier's own pool are held 1.5 s from the moment the
    # check reaches the carrier: the reads wait for a thread, then each takes milliseconds
    monkeypatch.setattr(swarm_out_results, "PULL_TIMEOUT_S", 0.5)
    for name in ("RESULTS_READ_S", "ROUND_READ_S"):
        monkeypatch.setattr(ac, name, 0.5, raising=False)
    car = world.carrier
    from core.carriers import registry
    monkeypatch.setattr(registry, "carrier", lambda name: car)

    async def go():
        h = await _open(world)
        row = _round(world, h, DID)
        await car.state(h)
        loop = asyncio.get_running_loop()
        loop.set_default_executor(ThreadPoolExecutor(max_workers=1, thread_name_prefix="busy-default"))
        release = threading.Event()
        real = car.outputs

        held = []

        async def outputs(*a, **kw):
            loop.run_in_executor(None, release.wait, 1.5)
            held.append(_hold_pool("elastic_s3", 1.5))
            return await real(*a, **kw)
        monkeypatch.setattr(car, "outputs", outputs)
        try:
            return await swarm_out_results.fetch(row)
        finally:
            release.set()
            for r in held:
                r.set()
    rec = asyncio.run(go())
    assert rec["fetch_error"] is None
    assert rec["records"]["closed"] is True and rec["records"]["error"] is None


def test_the_runs_refresh_is_not_held_by_result_checks(world, monkeypatch):  # noqa: F811
    for op in ("get_object", "list_objects_v2"):
        real = getattr(world.s3, op)

        def slow(*a, _real=real, **kw):
            time.sleep(0.25)
            return _real(*a, **kw)
        monkeypatch.setattr(world.s3, op, slow)
    car = world.carrier
    from core.carriers import registry
    monkeypatch.setattr(registry, "carrier", lambda name: car)

    async def go():
        rows = []
        for did in (DID, DID2):
            h = await _open(world, did)
            rows.append(_round(world, h, did))
            await car.state(h)
        loop = asyncio.get_running_loop()
        loop.set_default_executor(ThreadPoolExecutor(max_workers=2, thread_name_prefix="default"))
        checks = [asyncio.ensure_future(swarm_out_results.fetch(r)) for r in rows]
        await asyncio.sleep(0.3)                     # both pulls are under way
        t = time.monotonic()
        await swarm_out.list_runs()
        took = time.monotonic() - t
        return took, await asyncio.gather(*checks)
    took, recs = asyncio.run(go())
    assert [r["fetch_error"] for r in recs] == [None, None]
    assert took < 1.0, took


def test_elastic_s3_has_a_thread_for_every_read_a_refresh_starts():
    # the refresh's state reads and the record pulls (whoever starts them) each have a thread
    assert executors._POOL_SPECS["elastic_s3"] >= swarm_out.ROUND_READS_AT_ONCE + ac.ROUND_PULLS_AT_ONCE
    assert ac.ROUND_PULLS_AT_ONCE >= swarm_out_results.MAX_CONCURRENT_CHECKS


def test_record_pulls_are_limited_whoever_starts_them(world, monkeypatch):  # noqa: F811
    # three pulls at once (background checks, a card's refresh, a delegate): never more than
    # ROUND_PULLS_AT_ONCE hold elastic_s3 threads, and each still reads its record
    car = world.carrier
    running, most = [0], [0]
    lock = threading.Lock()
    real = ac._pull_s3

    def pull(*a, **kw):
        with lock:
            running[0] += 1
            most[0] = max(most[0], running[0])
        try:
            time.sleep(0.3)
            return real(*a, **kw)
        finally:
            with lock:
                running[0] -= 1
    monkeypatch.setattr(ac, "_pull_s3", pull)

    async def go():
        rounds = []
        for did in (DID, DID2, "so_" + "c" * 12):
            h = await _open(world, did)
            rounds.append((h, did, _round(world, h, did)))
            await car.state(h)
        return await asyncio.gather(*(car.outputs(h, did, row) for h, did, row in rounds))
    got = asyncio.run(go())
    assert [g["error"] for g in got] == [None, None, None] and all(g["closed"] for g in got)
    assert most[0] == ac.ROUND_PULLS_AT_ONCE


def _logs_world(world, monkeypatch):
    from tests.test_carriers_agentcore import FakeSession

    class Session(FakeSession):
        def client(self, service, region_name=None, config=None):
            return _Logs() if service == "logs" else super().client(service, region_name, config)
    monkeypatch.setattr(ac, "_session_for", lambda acct, region, purpose: Session(world))


def test_the_log_read_never_waits_on_nav_action(world, monkeypatch):  # noqa: F811
    # nav_action is held for minutes by a job's Run now; the diagnose log read is not on it,
    # and a read no thread of its own pool starts is refused, never left to hang
    _logs_world(world, monkeypatch)
    monkeypatch.setattr(ac, "ROUND_READ_QUEUE_MAX_S", 0.2)
    car = world.carrier

    async def go():
        h = await _open(world)
        held = _hold_pool("nav_action", 2.0)
        try:
            t = time.monotonic()
            got = await car.log_events(h, time.time() - 60, time.time(), [h.run_ref])
            took = time.monotonic() - t
        finally:
            held.set()
        held = _hold_pool("elastic_logs", 1.0)
        try:
            with pytest.raises(ac.AgentCoreError) as e:
                await car.log_events(h, time.time() - 60, time.time(), [h.run_ref])
        finally:
            held.set()
        return got, took, str(e.value)
    got, took, err = asyncio.run(go())
    assert got["groups"] and took < 1.0
    assert "did not start" in err


# ── an EC2 Hive run keeps its bound ─────────────────────────────────────────────

def test_an_ec2_record_pull_keeps_its_bound(monkeypatch, tmp_path):
    from core import hive_records
    from tests.test_swarm_out_results import INST, ROW

    async def fake_instance(ref):
        return swarm_out._validate_instance(INST, {"id": "a1"})

    async def hang(row, inst):
        await asyncio.sleep(5)
    monkeypatch.setattr(swarm_out, "_instance", fake_instance)
    monkeypatch.setattr(swarm_out, "_state_dir", lambda: tmp_path)
    monkeypatch.setattr(swarm_out_results, "_take_check_records", lambda *a: asyncio.sleep(0))
    monkeypatch.setattr(hive_records, "pull", hang)
    monkeypatch.setattr(swarm_out_results, "PULL_TIMEOUT_S", 0.3)
    t = time.monotonic()
    rec = asyncio.run(swarm_out_results.fetch(dict(ROW)))
    assert rec["fetch_error"] == "hive_silent" and time.monotonic() - t < 2.0
