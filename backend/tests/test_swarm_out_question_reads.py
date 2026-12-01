"""Swarm Out's question and decision reads under load, and the warning they show.

Owner's evidence: under load (three Hive runs active) the Runs tab showed six "could not
read the questions" lines at once, every read timing out within 0.4 s of the others while
S3 answered. Measured cause: each read built a new boto3 session and S3 client (63 ms
idle, 21-33 s with one or two CPU-bound threads holding the GIL) and ran on the event
loop's default executor under one 10 s bound that also counted the wait for a thread.

Each test answers one question:
- with the default executor saturated, do a Hive's and an elastic round's question reads,
  and the round's state read, still finish?
- does QUESTIONS_TIMEOUT_S count from the moment a thread starts the read, the wait for a
  thread bounded on its own, and is each read's timing logged?
- is one S3 client reused per account, region and purpose, and a new one built for any
  other account credential, region, purpose or connected SwarmAI account?
- is a read failure shown only from its second consecutive refresh, as one line naming
  every affected Hive and run, cleared by a good read, kept while it keeps failing?
- is a Hive record error (not a slow poll) still shown at once?
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from core import executors, swarm_out
from tests.test_carriers_agentcore import _open, world  # noqa: F401
from tests.test_carriers_agentcore import ac as car_mod
from tests.test_swarm_out_live_dashboard import _inst   # a running Hive record, validated

REAL_READ_DECISIONS = swarm_out._read_decisions
REAL_OPEN_ASKS = swarm_out._open_asks
ASK = {"kind": "question", "session_id": "s1", "request_id": "r1", "phase": "waiting"}


@contextlib.contextmanager
def _default_executor_busy():
    """Inside a running loop: the loop's default executor has one thread, held until the
    block ends (every ``asyncio.to_thread`` queues behind it)."""
    loop = asyncio.get_running_loop()
    loop.set_default_executor(ThreadPoolExecutor(max_workers=1, thread_name_prefix="busy-default"))
    release = threading.Event()
    loop.run_in_executor(None, release.wait, 5)
    try:
        yield
    finally:
        release.set()


def _hive_env(monkeypatch, open_asks):
    class Loc:
        def __init__(self, hid):
            self.hid = hid

        async def hive(self):
            return _inst(self.hid)

    async def machine(hid):
        return Loc(hid)

    async def states(inst):
        return {}
    monkeypatch.setattr(swarm_out, "_machine", machine)
    monkeypatch.setattr(swarm_out, "_session_states", states)
    monkeypatch.setattr(swarm_out, "_s3", lambda inst, purpose="manage": SimpleNamespace(hive=inst["name"]))
    monkeypatch.setattr(swarm_out, "_read_decisions", lambda s3, b, h: [])
    monkeypatch.setattr(swarm_out, "_open_asks", open_asks)


class _Car:
    async def bridge(self, h, purpose="read"):
        return SimpleNamespace(hive="round"), "bucket-x", "sid-1"


# ── with the default executor saturated ─────────────────────────────────────────

def test_question_reads_finish_with_the_default_executor_saturated(monkeypatch, world):  # noqa: F811
    monkeypatch.setattr(swarm_out, "QUESTIONS_TIMEOUT_S", 0.5)
    _hive_env(monkeypatch, lambda s3, b, h, *_a: [dict(ASK)])
    row = {"hive": "elastic", "dispatch_id": "so_0123456789ab"}
    h = asyncio.run(_open(world))
    world.s3.put(f"bridge/{h.run_ref}/state.json", {"state": "running"})
    cold = car_mod.AgentCoreCarrier()                   # no session, no client yet

    async def go():
        with _default_executor_busy():
            t = time.monotonic()
            hive = await swarm_out._read_hive("h1")
            rnd = await swarm_out._round_waits(row, SimpleNamespace(location_id="ac1"), _Car())
            st = await cold.state(h)
            return hive, rnd, st, time.monotonic() - t
    (asks, _sessions, errors), (round_asks, round_errors), state, took = asyncio.run(go())
    assert errors == [] and [a["request_id"] for a in asks] == ["r1"]
    assert round_errors == [] and [a["request_id"] for a in round_asks] == ["r1"]
    assert state == ("running", "streaming")
    assert took < 2.0                                    # never waited for the default executor


def test_a_round_state_read_never_waits_on_the_chat_preflight_pool(world):  # noqa: F811
    # 'aws_account' is where a chat spawn's credential preflight waits: a Runs refresh
    # resolving an elastic location's session must not hold or need its threads
    h = asyncio.run(_open(world))
    world.s3.put(f"bridge/{h.run_ref}/state.json", {"state": "running"})
    cold = car_mod.AgentCoreCarrier()
    pool = executors.get_pool("aws_account")
    release = threading.Event()
    held = [pool.submit(release.wait, 5) for _ in range(executors._POOL_SPECS["aws_account"])]
    try:
        t = time.monotonic()
        assert asyncio.run(cold.state(h)) == ("running", "streaming")
        assert time.monotonic() - t < 2.0
    finally:
        release.set()
        for f in held:
            f.result()


# ── the timeout counts the read, not the wait for a thread ──────────────────────

def test_the_timeout_counts_the_read_not_the_wait_for_a_thread(monkeypatch, caplog):
    monkeypatch.setattr(swarm_out, "QUESTIONS_TIMEOUT_S", 0.4)
    ran = []

    def asks(s3, b, h, *_a):
        ran.append(h)
        time.sleep(1.0 if h == "w-slow" else 0.05)
        return [dict(ASK)]
    _hive_env(monkeypatch, asks)
    pool = executors.get_pool("swarm_out_waits")
    width = executors._POOL_SPECS["swarm_out_waits"]

    def hold(seconds):
        release = threading.Event()
        return [pool.submit(release.wait, seconds) for _ in range(width)]

    # every thread of the read pool busy for 0.6 s: the read starts late and still counts
    # only its own 0.05 s
    hold(0.6)
    caplog.set_level(logging.DEBUG, logger="core.swarm_out")
    got, _s, errors = asyncio.run(swarm_out._read_hive("h1"))
    assert errors == [] and [a["request_id"] for a in got] == ["r1"]
    line = next(r.getMessage() for r in caplog.records if "questions of Hive w-h1 read" in r.getMessage())
    assert "queued" in line and "client" in line and "read" in line

    # a read that itself runs past the timeout: its warning says how long it queued and ran
    caplog.clear()
    got, _s, errors = asyncio.run(swarm_out._read_hive("slow"))
    assert [str(e) for e in errors] == ["could not read the questions of Hive w-slow"]
    warn = next(r.getMessage() for r in caplog.records if r.levelno == logging.WARNING)
    assert "TimeoutError" in warn and "queued" in warn and "read" in warn

    # no thread within QUESTIONS_QUEUE_MAX_S: the read is dropped before it starts
    time.sleep(1.0)
    monkeypatch.setattr(swarm_out, "QUESTIONS_QUEUE_MAX_S", 0.2)
    ran.clear()
    hold(0.8)
    t = time.monotonic()
    got, _s, errors = asyncio.run(swarm_out._read_hive("h1"))
    assert time.monotonic() - t < 0.7
    assert [str(e) for e in errors] == ["could not read the questions of Hive w-h1"]
    time.sleep(1.0)
    assert ran == []                                     # never started after it was dropped


def test_a_read_past_its_time_stops_at_its_next_s3_call(monkeypatch):
    monkeypatch.setattr(swarm_out, "QUESTIONS_TIMEOUT_S", 0.4)
    calls = []

    class SlowS3:
        class exceptions:
            class NoSuchKey(Exception):
                pass

        def get_object(self, **kw):
            calls.append("get")
            time.sleep(0.3)
            raise self.exceptions.NoSuchKey()

        def get_paginator(self, op):
            calls.append("list")

            class P:
                def paginate(self, **kw):
                    time.sleep(0.3)
                    yield {"Contents": []}
            return P()
    _hive_env(monkeypatch, REAL_OPEN_ASKS)                # the real reads, on a slow S3
    monkeypatch.setattr(swarm_out, "_read_decisions", REAL_READ_DECISIONS)
    monkeypatch.setattr(swarm_out, "_s3", lambda inst, purpose="manage": SlowS3())
    _a, _s, errors = asyncio.run(swarm_out._read_hive("h1"))
    assert [str(e) for e in errors] == ["could not read the questions of Hive w-h1"]
    time.sleep(1.5)                                       # the abandoned read has had its time
    # the decisions read and the first listing began within the 0.4 s; nothing after
    assert calls == ["get", "list"]


# ── one S3 client per account, region and purpose ───────────────────────────────

def test_one_s3_client_per_account_region_and_purpose(monkeypatch):
    from hive import accounts
    made, resolved = [], []

    class Session:
        def client(self, service, region_name=None, config=None):
            c = SimpleNamespace(service=service, region=region_name, config=config)
            made.append(c)
            return c

    def session_for(row, region, purpose):
        resolved.append((row["id"], region, purpose))
        if row.get("auth_method") == "refused":
            raise accounts.OtherAccountError("another account")
        return Session()
    connected = {"v": {"account_id": "111111111111", "region": "us-east-1"}}
    monkeypatch.setattr(accounts, "session_for", session_for)
    monkeypatch.setattr(accounts, "swarmai_account", lambda: connected["v"])
    swarm_out._S3_CLIENTS.clear()
    acct = {"id": "a1", "account_id": "111111111111", "auth_method": "swarmai", "auth_config": "{}"}
    inst = {"_account": acct, "region": "us-east-1"}

    first = swarm_out._s3(inst, "read")
    assert swarm_out._s3(inst, "read") is first and len(resolved) == 1
    assert first.config is not None                      # a read client is bounded in time
    others = [swarm_out._s3(inst, "manage"),
              swarm_out._s3({**inst, "region": "eu-west-1"}, "read"),
              swarm_out._s3({**inst, "_account": {**acct, "auth_config": '{"k": 2}'}}, "read"),
              swarm_out._s3({**inst, "_account": {**acct, "id": "a2"}}, "read")]
    connected["v"] = {"account_id": "222222222222", "region": "us-east-1"}
    others.append(swarm_out._s3(inst, "read"))
    assert len({id(c) for c in [first, *others]}) == 6 and len(resolved) == 6
    # a key that session_for refuses is refused every time, never served from a cache
    bad = {**inst, "_account": {**acct, "auth_method": "refused"}}
    for _ in range(2):
        with pytest.raises(accounts.OtherAccountError):
            swarm_out._s3(bad, "read")
    # a key superseded (same account row, region and purpose; another connected account)
    # is dropped with its client, not kept for the life of the daemon
    assert [k[4] for k in swarm_out._S3_CLIENTS if k[0] == "a1" and k[5] == "us-east-1" and k[6] == "read"
            and k[3] == swarm_out._s3_key(inst, "read")[3]] == ["222222222222"]
    # the previous SwarmAI account's kept (temporary, STS-checked) credentials: never kept
    kept = {**inst, "_account": {**acct, "id": "a9", "auth_method": accounts.RECORD_METHOD}}
    assert swarm_out._s3(kept, "read") is not swarm_out._s3(kept, "read")
    assert not any(k[0] == "a9" for k in swarm_out._S3_CLIENTS)
    # resolved again once its time is up
    monkeypatch.setattr(swarm_out, "S3_CLIENT_TTL_S", 0)
    assert swarm_out._s3(inst, "read") is not others[-1]


# ── the person's view: two refreshes in a row, one line ─────────────────────────

def test_a_read_failure_is_shown_from_its_second_refresh_in_one_line(monkeypatch):
    rows = [{"dispatch_id": f"d{i}", "hive_id": f"h{i}", "hive": "w", "session_id": "s1", "title": "A"}
            for i in (1, 2)]
    monkeypatch.setattr(swarm_out, "_read_log", lambda: list(rows))
    failing: set = set()

    async def statuses():
        return {"h1": "running", "h2": "running"}

    async def instance(ref):
        return _inst(ref)

    async def states(inst):
        return {}

    def asks(s3, b, h, *_a):
        if h in failing:
            raise TimeoutError("slow")
        return []
    monkeypatch.setattr(swarm_out, "_hive_statuses", statuses)
    monkeypatch.setattr(swarm_out, "_instance", instance)
    monkeypatch.setattr(swarm_out, "_session_states", states)
    monkeypatch.setattr(swarm_out, "_s3", lambda inst, purpose="manage": None)
    monkeypatch.setattr(swarm_out, "_read_decisions", lambda s3, b, h: [])
    monkeypatch.setattr(swarm_out, "_open_asks", asks)

    def refresh(*fail):
        failing.clear()
        failing.update(f"w-{h}" for h in fail)
        return asyncio.run(swarm_out.list_runs())["errors"]

    assert refresh() == []
    assert refresh("h1", "h2") == []                     # one failed refresh: nothing
    both = refresh("h1", "h2")
    assert both == ["could not read the questions of: Hive w-h1; Hive w-h2"]
    assert refresh("h2") == ["could not read the questions of: Hive w-h2"]   # h1 read: cleared
    assert refresh("h2") == ["could not read the questions of: Hive w-h2"]   # keeps failing: kept
    assert refresh() == []
    assert refresh("h1") == []                           # counted afresh, never dropped for good
    assert refresh("h1") == ["could not read the questions of: Hive w-h1"]


def test_runs_and_decisions_fold_into_one_line_each():
    swarm_out._UNREAD.clear()
    fails = [swarm_out._Unread("questions", "Hive dev-dsk-a"),
             swarm_out._Unread("questions", "elastic's run so_e76103ced4fa"),
             swarm_out._Unread("decisions", "Hive xg-swarm-remote-demo")]
    assert swarm_out._fold_unread(["could not read a Hive record", *fails]) == ["could not read a Hive record"]
    assert swarm_out._fold_unread(fails + [fails[0]]) == [
        "could not read the questions of: Hive dev-dsk-a; elastic's run so_e76103ced4fa",
        "could not read the decisions of: Hive xg-swarm-remote-demo"]


def test_an_account_error_is_shown_at_once(monkeypatch):
    class Loc:
        async def hive(self):
            raise swarm_out.SwarmOutError("Hive w has no credentials or account")

    async def machine(hid):
        return Loc()
    rows = [{"dispatch_id": "d1", "hive_id": "h1", "hive": "w", "session_id": "s1", "title": "A"}]
    monkeypatch.setattr(swarm_out, "_read_log", lambda: list(rows))

    async def statuses():
        return {"h1": "running"}
    monkeypatch.setattr(swarm_out, "_hive_statuses", statuses)
    monkeypatch.setattr(swarm_out, "_machine", machine)
    assert asyncio.run(swarm_out.list_runs())["errors"] == ["Hive w has no credentials or account"]
