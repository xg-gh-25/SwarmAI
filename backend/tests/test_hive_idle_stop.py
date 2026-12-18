"""The Host stops a Hive nobody uses (core/hive_idle).

Questions: (1) does the setting give 120 minutes by default, its own minutes, or off;
(2) does each condition (an open run of this Host, a session at work, a run waiting for
its lessons, a dispatch in flight) and each unreadable one keep the Hive; (3) is an idle
Hive stopped (claim_stop, then stop as claimed) only once the idle time has passed since
its last busy look, when it last came up (active_at) and the Host's own start, and never
kept by a row change that is not activity (updated_at, which an update attempt writes); (4) does a run
waiting for its lessons keep its Hive until they are in; (5) does a dispatch that begins
while the claim is made keep the Hive; (6) does a dispatch's wake wait for a stop, start
the Hive once for every caller, and say why when it ends elsewhere; (7) does a Hive's own
idle_stop_minutes decide for it: 0 never stopped, N after N minutes whatever the default,
NULL (or a bad value) the default, also after the default changes.
"""
from __future__ import annotations

import asyncio
import time

import pytest

from core import hive_idle
from core import swarm_out as so

H = {"id": "h1", "name": "worker-1"}
NOW = 1_800_000_000.0


def _db(ts: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(ts))


class _Prov:
    def __init__(self, on_claim=None):
        self.calls: list = []
        self.on_claim = on_claim

    async def claim_stop(self, hid):
        self.calls.append(("claim", hid))
        if self.on_claim:
            self.on_claim()

    async def release_stop_claim(self, hid):
        self.calls.append(("release", hid))
        return True

    async def stop(self, hid, claimed=False):
        self.calls.append(("stop", hid, claimed))


@pytest.fixture
def world(monkeypatch):
    """One running Hive, idle on every count, last changed and Host up 3 h before NOW."""
    w = {"minutes": None, "own": None, "active_at": _db(NOW - 3 * 3600), "updated_at": _db(NOW - 3 * 3600),
         "open_runs": {}, "sessions": {},
         "snapshot": {"runs": []}, "log": True, "prov": _Prov()}
    hive_idle._LAST_BUSY.clear()
    so._IN_FLIGHT.clear()
    monkeypatch.setitem(hive_idle._HOST_UP_AT, "at", NOW - 3 * 3600)

    class Cfg:
        def get(self, key, default=None):
            assert key == hive_idle.SETTING
            return w["minutes"]
    from core import app_config_manager
    monkeypatch.setattr(app_config_manager.AppConfigManager, "instance", classmethod(lambda cls: Cfg()))

    async def running():
        return [{**H, "active_at": w["active_at"], "updated_at": w["updated_at"],
                 "idle_stop_minutes": w["own"]}]
    monkeypatch.setattr(hive_idle, "_running_hives", running)
    monkeypatch.setattr(so, "open_runs_by_hive", lambda strict=False, executing=False: w["open_runs"])

    async def sessions(hid):
        return w["sessions"]
    monkeypatch.setattr(hive_idle, "_sessions", sessions)
    monkeypatch.setattr(so, "snapshot", lambda: w["snapshot"])

    class _P:
        def exists(self):
            return w["log"]
    monkeypatch.setattr(so, "_log_path", lambda: _P())
    monkeypatch.setattr(hive_idle, "_provisioner", lambda: w["prov"])
    yield w
    so._IN_FLIGHT.clear()
    hive_idle._LAST_BUSY.clear()


def _look(now: float = NOW) -> list[str]:
    async def go():
        stopped = await hive_idle.check_once(now)
        await asyncio.gather(*list(hive_idle._STOPS))
        return stopped
    return asyncio.run(go())


# ── (1) the setting ──

@pytest.mark.parametrize("value,expected", [
    (None, 7200.0), (30, 1800.0), (2.5, 150.0), (0, None), (False, None),
    ("soon", 7200.0), (-5, 7200.0), (True, 7200.0)])
def test_the_setting(value, expected):
    assert hive_idle.idle_after_s(value) == expected


def test_the_setting_is_read_from_the_app_config(world):
    world["minutes"] = 45
    assert hive_idle.idle_after_s() == 45 * 60.0
    world["minutes"] = 0
    assert hive_idle.idle_after_s() is None
    assert _look() == [] and world["prov"].calls == []


def test_the_default_setting_is_two_hours():
    from core.app_config_manager import DEFAULT_CONFIG
    assert DEFAULT_CONFIG[hive_idle.SETTING] == 120
    assert hive_idle.idle_after_s(DEFAULT_CONFIG[hive_idle.SETTING]) == 7200.0


# ── (2) each condition ──

@pytest.mark.parametrize("kw,reason", [
    ({"open_runs": 1}, "open run"),
    ({"open_runs": None}, "open runs unknown"),
    ({"sessions": {"s1": {"streaming": True}}}, "active"),
    ({"sessions": {"s1": {"waiting_input": True}}}, "active"),
    ({"sessions": {"s1": {"background_work": True}}}, "active"),
    ({"sessions": {"s1": {"activity": "preparing"}}}, "active"),
    ({"sessions": None}, "sessions unknown"),
    ({"lessons_waiting": 2}, "lessons"),
    ({"lessons_waiting": None}, "lessons unknown"),
    ({"in_flight": True}, "dispatch in flight"),
])
def test_each_condition_keeps_the_hive(kw, reason):
    args = {"open_runs": 0, "sessions": {"s1": {"streaming": False, "activity": "idle"}},
            "lessons_waiting": 0, "in_flight": False, **kw}
    assert any(reason in r for r in hive_idle.busy_reasons(**args))


def test_a_hive_with_every_condition_met_is_idle():
    assert hive_idle.busy_reasons(0, {"s1": {"streaming": False, "activity": "idle"}}, 0, False) == []
    assert hive_idle.busy_reasons(0, {}, 0, False) == []


@pytest.mark.parametrize("change", [
    lambda w: w.update(open_runs={"worker-1": 1}),
    lambda w: w.update(open_runs=None),
    lambda w: w.update(sessions={"s1": {"streaming": True}}),
    lambda w: w.update(sessions=None),
    lambda w: w.update(snapshot=None),                       # a log, no snapshot yet: unknown
    lambda w: so._IN_FLIGHT.update({"worker-1": 1}),
])
def test_a_busy_or_unreadable_hive_is_kept_and_its_idle_time_starts_again(world, change):
    change(world)
    assert _look() == [] and world["prov"].calls == []
    assert hive_idle._LAST_BUSY["h1"] == NOW
    # idle again from the next look: stopped only two hours after the busy one
    world.update(open_runs={}, sessions={}, snapshot={"runs": []})
    so._IN_FLIGHT.clear()
    assert _look(NOW + 3600) == []
    assert _look(NOW + 7200) == ["worker-1"]


def test_an_open_run_on_another_hive_does_not_keep_this_one(world):
    world["open_runs"] = {"worker-2": 3}
    assert _look() == ["worker-1"]


# ── (3) stopped after the idle time ──

def test_an_idle_hive_is_stopped_after_the_idle_time(world):
    assert _look() == ["worker-1"]
    assert world["prov"].calls == [("claim", "h1"), ("stop", "h1", True)]


@pytest.mark.parametrize("recent", ["active_at", "host_up", "last_busy"])
def test_an_idle_hive_is_kept_until_the_idle_time_has_passed(world, monkeypatch, recent):
    if recent == "active_at":
        world["active_at"] = _db(NOW - 1800)           # came up (provisioned, started) 30 min ago
    elif recent == "host_up":
        monkeypatch.setitem(hive_idle._HOST_UP_AT, "at", NOW - 1800)
    else:
        hive_idle._LAST_BUSY["h1"] = NOW - 1800
    assert _look() == [] and world["prov"].calls == []
    assert _look(NOW + 5400) == ["worker-1"]



def test_a_row_change_that_is_not_activity_never_keeps_the_hive(world):
    """``updated_at`` moves on every status change, an update claim and a failed update too
    (hive/provisioner): none of them is use, so a recent one does not keep an idle Hive."""
    world["updated_at"] = _db(NOW - 60)
    assert _look() == ["worker-1"]


def test_a_row_without_active_at_counts_from_the_host_start(world, monkeypatch):
    """A row from before migration v24 (NULL active_at) came up before this Host started:
    its idle time runs from the Host's start."""
    world["active_at"] = None
    monkeypatch.setitem(hive_idle._HOST_UP_AT, "at", NOW - 1800)
    assert _look() == []
    assert _look(NOW + 5400) == ["worker-1"]


def test_migration_v24_adds_active_at_to_an_existing_store(tmp_path):
    """A store from v2.5.5 (schema 19: none of the v21-v24 columns) and one at v23 gain the
    nullable column, rows untouched."""
    import sqlite3
    from database.sqlite import CURRENT_SCHEMA_VERSION, SQLiteDatabase
    for version in (19, 23):
        db = tmp_path / f"v{version}.db"
        asyncio.run(SQLiteDatabase(db).initialize())
        with sqlite3.connect(db) as c:
            c.execute("INSERT INTO hive_instances (id, name, account_ref, status, created_at, updated_at) "
                      "VALUES ('h1', 'one', 'swarmai', 'running', '2026-11-24', '2026-11-24 10:00:00')")
            later = ("active_at",) if version == 23 else \
                ("active_at", "carrier_config", "idle_stop_minutes", "runtime_arn", "carrier")
            for col in later:
                c.execute(f"ALTER TABLE hive_instances DROP COLUMN {col}")
            c.execute(f"PRAGMA user_version = {version}")
        asyncio.run(SQLiteDatabase(db).initialize())
        with sqlite3.connect(db) as c:
            assert c.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION >= 24
            assert c.execute("SELECT id, status, updated_at, active_at FROM hive_instances").fetchall() \
                == [("h1", "running", "2026-11-24 10:00:00", None)]

def test_a_hive_away_from_running_keeps_its_last_busy_look(world, monkeypatch):
    """Used until NOW, then 'updating' (absent from the running rows) for a few looks: once it
    runs again its idle time still counts from its last use, not from when it came up hours
    ago (a finished update writes no ``active_at``)."""
    world["sessions"] = {"s1": {"streaming": True}}
    assert _look() == [] and hive_idle._LAST_BUSY["h1"] == NOW
    world["sessions"] = {}
    real = hive_idle._running_hives

    async def none():
        return []
    monkeypatch.setattr(hive_idle, "_running_hives", none)
    assert _look(NOW + 300) == [] and _look(NOW + 600) == []
    assert hive_idle._LAST_BUSY["h1"] == NOW
    monkeypatch.setattr(hive_idle, "_running_hives", real)
    assert _look(NOW + 900) == [] and world["prov"].calls == []
    assert _look(NOW + 7200) == ["worker-1"]
    assert "h1" not in hive_idle._LAST_BUSY          # the stop's claim drops it


def test_a_hive_started_again_counts_from_its_start(world):
    """Used, then stopped (absent from the running rows) and started again: its newer
    active_at (start() writes it) wins over the old busy look it kept."""
    world["sessions"] = {"s1": {"streaming": True}}
    assert _look(NOW - 3 * 3600) == [] and hive_idle._LAST_BUSY["h1"] == NOW - 3 * 3600
    world["sessions"] = {}
    real = hive_idle._running_hives

    async def none():
        return []
    hive_idle._running_hives = none
    try:
        assert _look(NOW - 3600) == []                 # stopped by a person
    finally:
        hive_idle._running_hives = real
    world["active_at"] = _db(NOW - 1800)               # started again 30 min ago
    assert _look() == []
    assert _look(NOW + 5400) == ["worker-1"]


def test_a_hive_no_longer_running_at_the_claim_is_left_alone(world):
    class Gone(_Prov):
        async def claim_stop(self, hid):
            raise RuntimeError("Instance h1 is not in 'running' state")
    world["prov"] = Gone()
    assert _look() == []
    assert "h1" not in hive_idle._LAST_BUSY          # leaving 'running' first is not use


# ── (4) lessons ──

def test_a_run_waiting_for_its_lessons_keeps_the_hive(world):
    world["snapshot"] = {"runs": [{"hive_id": "h1", "settle": {"why_not": ["lessons"]}},
                                  {"hive_id": "h2", "settle": {"why_not": []}}]}
    assert _look() == [] and world["prov"].calls == []
    world["snapshot"] = {"runs": [{"hive_id": "h1", "settle": {"why_not": []}}]}   # lessons in
    assert _look(NOW + 3600) == []
    assert _look(NOW + 7200) == ["worker-1"]


def test_lessons_waiting_on_another_hive_do_not_keep_this_one(world):
    world["snapshot"] = {"runs": [{"hive_id": "h2", "settle": {"why_not": ["lessons", "code"]}}]}
    assert _look() == ["worker-1"]


def test_no_dispatch_log_means_no_lessons_to_wait_for(world):
    world.update(snapshot=None, log=False)
    assert _look() == ["worker-1"]


# ── (5) a dispatch during the claim ──

def test_a_dispatch_arriving_during_the_claim_keeps_the_hive(world):
    world["prov"] = _Prov(on_claim=lambda: so._IN_FLIGHT.update({"worker-1": 1}))
    assert _look() == []
    assert world["prov"].calls == [("claim", "h1"), ("release", "h1")]
    assert hive_idle._LAST_BUSY["h1"] == NOW          # the dispatch is use: its count starts again


def test_the_in_flight_marker_counts_nested_dispatches():
    so._IN_FLIGHT.clear()
    with so._Dispatching("worker-1"):
        with so._Dispatching("worker-1"):
            assert so.dispatch_in_flight("h1", "worker-1")
        assert so.dispatch_in_flight("h1", "worker-1")
    assert not so.dispatch_in_flight("h1", "worker-1") and so._IN_FLIGHT == {}


# ── (6) wake ──

class _Row:
    def __init__(self, statuses):
        self.statuses = list(statuses)
        self.status = self.statuses.pop(0)
        self.error = None
        self.starts = 0


@pytest.fixture
def waking(monkeypatch):
    monkeypatch.setattr(hive_idle, "WAKE_POLL_S", 0.01)
    hive_idle._STARTS.clear()
    r = _Row(["stopping", "stopping", "stopped"])

    async def row(ref):
        if r.statuses and r.status == "stopping":
            r.status = r.statuses.pop(0)        # the stop ends after a few looks
        return {"id": "h1", "name": "worker-1", "status": r.status, "error_message": r.error}
    monkeypatch.setattr(hive_idle, "hive_row", row)

    class P:
        async def start(self, hid):
            r.starts += 1
            r.status = "starting"
            await asyncio.sleep(0.05)
            if r.error:
                r.status = "error"
                return
            r.status = "running"
    monkeypatch.setattr(hive_idle, "_provisioner", lambda: P())
    return r


def test_wake_waits_for_the_stop_and_starts_the_hive_once_for_every_caller(waking):
    async def go():
        await asyncio.gather(hive_idle.wake("h1"), hive_idle.wake("h1"))
    asyncio.run(go())
    assert waking.status == "running" and waking.starts == 1


def test_wake_says_why_when_the_hive_ends_in_error(waking):
    waking.error = "Start failed: InsufficientInstanceCapacity"
    with pytest.raises(hive_idle.WakeError, match="InsufficientInstanceCapacity"):
        asyncio.run(hive_idle.wake("h1"))


# ── the restart route uses the same marker ──

def test_the_restart_route_refuses_while_a_dispatch_is_in_flight(monkeypatch, tmp_path):
    from tests import test_zero_touch as zt
    so._IN_FLIGHT.clear()
    so._IN_FLIGHT["h1"] = 1
    try:
        r, fake = zt._restart_route(monkeypatch, tmp_path, probe=zt._QUIET)
    finally:
        so._IN_FLIGHT.clear()
    assert r.status_code == 409 and "being sent" in r.json()["detail"]
    assert fake.claimed == [] and fake.restarted == []


def test_the_restart_route_gives_the_claim_back_when_a_dispatch_began_meanwhile(monkeypatch, tmp_path):
    from tests import test_zero_touch as zt

    class Racing(zt._RestartProvisioner):
        released: list = []

        async def claim_stop(self, instance_id):
            await super().claim_stop(instance_id)
            so._IN_FLIGHT["h1"] = 1                    # a dispatch to it began

        async def release_stop_claim(self, instance_id):
            self.released.append(instance_id)
            return True
    monkeypatch.setattr(zt, "_RestartProvisioner", Racing)
    so._IN_FLIGHT.clear()
    try:
        r, fake = zt._restart_route(monkeypatch, tmp_path, probe=zt._QUIET)
    finally:
        so._IN_FLIGHT.clear()
    assert r.status_code == 409 and fake.released == ["i1"] and fake.restarted == []


# ── (7) each Hive's own idle stop ──

@pytest.mark.parametrize("own,default_s,expected", [
    (None, 7200.0, 7200.0), (None, None, None),          # NULL: the default, whatever it is
    (0, 7200.0, None), (0, None, None),                  # always on
    (30, 7200.0, 1800.0), (240, None, 14400.0),          # its own minutes, also with the default off
    ("soon", 7200.0, 7200.0), (True, 7200.0, 7200.0), (-5, None, None),   # bad: the default
    (45.5, 7200.0, 7200.0), (30.0, None, None)])          # a fraction (no route writes one) too
def test_the_own_value(own, default_s, expected):
    assert hive_idle.own_idle_after_s(own, default_s) == expected


def test_a_hive_set_always_on_is_never_stopped(world):
    world["own"] = 0
    assert _look() == [] and world["prov"].calls == []
    assert _look(NOW + 30 * 86400) == [] and world["prov"].calls == []
    world["minutes"] = 30                               # a shorter default does not reach it
    assert _look(NOW + 31 * 86400) == [] and world["prov"].calls == []


def test_a_hive_with_its_own_minutes_stops_after_them(world):
    world["own"] = 240                                  # idle 3 h at NOW, the default is 2 h
    assert _look() == [] and world["prov"].calls == []
    assert _look(NOW + 3600) == ["worker-1"]
    assert world["prov"].calls == [("claim", "h1"), ("stop", "h1", True)]


def test_a_hive_with_its_own_minutes_stops_with_the_default_off(world):
    world.update(own=30, minutes=0)
    assert _look() == ["worker-1"]


def test_a_hive_without_its_own_value_follows_the_default(world):
    world["minutes"] = 240                              # idle 3 h: kept
    assert _look() == [] and world["prov"].calls == []
    world["minutes"] = 0                                # off: kept however long
    assert _look(NOW + 86400) == [] and world["prov"].calls == []
    world["minutes"] = 60                               # the default changed: the next look follows it
    assert _look(NOW + 86400) == ["worker-1"]


def test_a_bad_own_value_follows_the_default(world):
    world["own"] = "never"
    assert _look() == ["worker-1"]                      # the default 120 min, idle 3 h
