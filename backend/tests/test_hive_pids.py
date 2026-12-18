"""A Hive heading for PID exhaustion is seen, kept from new tasks and restarted by Swarm
(core/proc_table, core/hive_pids, core/hive_idle ``_recycle_degraded``).

An SSH machine's container whose PID 1 did not reap orphans held 12,568 zombies, growing about
1,900 an hour, on a 32,768 PID limit, and nothing in the Host's Hive health looked at the
process table. The final test set, one question each:

1. does a Hive's own read of its process table count processes, zombies, threads and both PID
   limits (the kernel's pid_max, its cgroup's pids.max, ``max`` being no limit);
2. is a process table that keeps growing (zombies, or PIDs that run out within hours) marked
   degraded with its numbers, and one that is steady not;
3. does a degraded Hive get no new placement (an EC2 Hive's offer and its round, an SSH
   machine's health reason), and does it show on ``swarm_out hives`` with the numbers;
4. does Swarm restart a degraded Hive once it holds no open run, never one still busy, and
   never more than RECYCLES times a day?
"""
from __future__ import annotations

import asyncio
import os

import pytest

from core import hive_pids, proc_table

LIMIT = 32_768


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    """hive_pids' in-memory state, empty, put back after the test."""
    monkeypatch.setattr(hive_pids, "_LATEST", {})
    monkeypatch.setattr(hive_pids, "_SERIES", {})
    monkeypatch.setattr(hive_pids, "_RECYCLED", {})


def _reading(zombies: int, threads: int, processes: int | None = None, pids_max=None, pids_current=None):
    return {"processes": processes if processes is not None else max(zombies, threads // 2), "zombies": zombies,
            "threads": threads, "pid_max": LIMIT, "pids_max": pids_max, "pids_current": pids_current}


def _feed(hive_id: str, readings, start: float = 1_000_000.0, every: float = 300.0) -> float:
    """Record *readings* one hive_idle round (5 min) apart; the time of the last."""
    t = start
    for r in readings:
        hive_pids.record(hive_id, hive_pids.parse(r), t)
        t += every
    return t - every


# -- 1. the Hive's own read ----------------------------------------------------------------------

def _proc(tmp_path, stats: dict[str, bytes], pid_max: bytes = b"32768\n", cgroup: bytes = b"0::/\n"):
    proc = tmp_path / "proc"
    for pid, stat in stats.items():
        (proc / pid).mkdir(parents=True)
        (proc / pid / "stat").write_bytes(stat)
    (proc / "sys" / "kernel").mkdir(parents=True)
    (proc / "sys" / "kernel" / "pid_max").write_bytes(pid_max)
    (proc / "self").mkdir()
    (proc / "self" / "cgroup").write_bytes(cgroup)
    (proc / "not-a-pid").mkdir()
    return proc


def _stat(pid: int, comm: str, state: str, threads: int) -> bytes:
    # 52 fields: pid (comm) state ppid ... num_threads is field 20
    rest = ["0"] * 49
    rest[16] = str(threads)
    return f"{pid} ({comm}) {state} {' '.join(rest)}\n".encode()


def test_the_hive_reads_processes_zombies_threads_and_both_limits(tmp_path):
    stats = {"1": _stat(1, "init.py", "S", 1), "7": _stat(7, "python3", "S", 12),
             # a comm with spaces and a closing parenthesis: the state is still found
             "40": _stat(40, "git) Z (x", "Z", 1), "41": _stat(41, "sleep", "Z", 0), "42": b"garbage"}
    proc = _proc(tmp_path, stats)
    cg = tmp_path / "cg"
    cg.mkdir()
    (cg / "pids.max").write_bytes(b"4096\n")
    (cg / "pids.current").write_bytes(b"17\n")
    got = proc_table.read(str(proc), str(cg))
    assert got == {"processes": 5, "zombies": 2, "threads": 1 + 12 + 1 + 1 + 1, "pid_max": 32768,
                   "pids_max": 4096, "pids_current": 17}
    # no limit set on the cgroup ("max"), and cgroup v1's pids controller line
    (cg / "pids.max").write_bytes(b"max\n")
    assert proc_table.read(str(proc), str(cg))["pids_max"] is None
    proc_v1 = _proc(tmp_path / "v1", {"1": _stat(1, "init", "S", 1)}, cgroup=b"5:pids:/docker/abc\n")
    (tmp_path / "v1cg" / "pids" / "docker" / "abc").mkdir(parents=True)
    (tmp_path / "v1cg" / "pids" / "docker" / "abc" / "pids.current").write_bytes(b"3\n")
    (tmp_path / "v1cg" / "pids" / "docker" / "abc" / "pids.max").write_bytes(b"100\n")
    v1 = proc_table.read(str(proc_v1), str(tmp_path / "v1cg"))
    assert (v1["pids_max"], v1["pids_current"]) == (100, 3)
    assert proc_table.read(str(tmp_path / "absent")) is None


def test_admission_state_carries_the_read_and_the_host_parses_it():
    from core.carriers import ec2, ssh
    body = {"streaming_count": 0, "saturated": False, "memory_percent": 10,
            "proc_table": {"processes": 300, "zombies": 4, "threads": 900, "pid_max": LIMIT,
                           "pids_max": None, "pids_current": None}}
    assert ec2.parse_admission(body)["proc"]["zombies"] == 4
    assert ssh.parse_admission(body)["proc"]["processes"] == 300
    # an older Hive says nothing, and a value that is not a count is not taken
    assert ec2.parse_admission({**body, "proc_table": None})["proc"] is None
    assert ec2.parse_admission({**body, "proc_table": {**body["proc_table"], "zombies": "many"}})["proc"] is None
    assert hive_pids.parse({**body["proc_table"], "zombies": 301}) is None, "more zombies than processes"
    if os.path.isdir("/proc/self"):
        from routers import chat
        got = asyncio.run(chat.get_admission_state_endpoint())["proc_table"]
        assert got["processes"] > 0 and got["threads"] >= got["processes"] and got["pid_max"] > 0


# -- 2. growing vs steady ------------------------------------------------------------------------

def test_zombies_that_keep_growing_mark_the_hive_degraded_with_the_numbers():
    # the incident: ~1,900 zombies an hour, 12,568 after 6.5 h (5 min apart: +158 a read)
    end = _feed("h", [_reading(12_000 + 158 * i, 12_400 + 158 * i) for i in range(6)])
    s = hive_pids.summary("h", end)
    assert s["degraded"] == hive_pids.ZOMBIES_GROWING
    assert s["zombies"] == 12_790 and s["limit"] == LIMIT and s["in_use"] == 13_190
    assert 1_800 < s["zombies_per_h"] < 2_000
    assert hive_pids.reason("h", end) == hive_pids.PID_EXHAUSTION
    words = hive_pids.words("h", now=end)
    assert "12,790" in words and "32,768" in words and "restarts" in words


def test_a_steady_process_table_is_not_degraded():
    # a busy healthy Hive: zombies come and go, PIDs in use move up and down
    end = _feed("h", [_reading(z, t) for z, t in ((3, 900), (0, 940), (5, 880), (2, 910), (4, 930), (1, 900))])
    s = hive_pids.summary("h", end)
    assert s["degraded"] is None and hive_pids.reason("h", end) is None
    assert hive_pids.words("h", now=end) == ""
    # a few zombies that rise for a while but stay under the floor are no leak either
    end = _feed("h2", [_reading(z, 900) for z in (1, 2, 3, 4, 5)])
    assert hive_pids.summary("h2", end)["degraded"] is None
    # many zombies that do not grow (a parent that waits late, a leftover batch) are not a leak
    end = _feed("h3", [_reading(z, 2_000) for z in (400, 400, 380, 420, 410)])
    assert hive_pids.summary("h3", end)["degraded"] is None


def test_pids_running_out_within_hours_mark_it_degraded_and_a_slow_rise_does_not():
    # 60% of the limit, +4,000 an hour: gone in about 3 h
    fast = [_reading(0, 19_000 + 333 * i) for i in range(5)]
    end = _feed("fast", fast)
    s = hive_pids.summary("fast", end)
    assert s["degraded"] == hive_pids.PIDS_RUNNING_OUT and s["hours_left"] < hive_pids.HOURS_LEFT
    # the same share rising by 100 an hour has days left
    end = _feed("slow", [_reading(0, 19_000 + 8 * i) for i in range(5)])
    assert hive_pids.summary("slow", end)["degraded"] is None
    # nearly full is degraded whatever the rate
    end = _feed("full", [_reading(0, 30_000) for _ in range(2)])
    assert hive_pids.summary("full", end)["degraded"] == hive_pids.PIDS_RUNNING_OUT


def test_the_cgroup_limit_is_judged_with_its_own_count():
    # the cgroup's pids.max bites first: 900 of 1,000, though threads are far from pid_max
    end = _feed("c", [_reading(0, 950, pids_max=1_000, pids_current=900)])
    s = hive_pids.summary("c", end)
    assert (s["in_use"], s["limit"], s["degraded"]) == (900, 1_000, hive_pids.PIDS_RUNNING_OUT)
    # a cgroup far from its limit leaves the namespace's pair to decide
    end = _feed("n", [_reading(0, 30_000, pids_max=100_000, pids_current=50)])
    s = hive_pids.summary("n", end)
    assert (s["in_use"], s["limit"]) == (30_000, LIMIT)


def test_an_old_reading_says_nothing():
    end = _feed("h", [_reading(12_000 + 158 * i, 12_400) for i in range(6)])
    assert hive_pids.reason("h", end + hive_pids.STALE_S + 1) is None
    assert hive_pids.summary("h", end + hive_pids.STALE_S + 1) is None


# -- 3. no new placement, shown on the rows ------------------------------------------------------

def _degrade(hive_id: str) -> None:
    import time
    now = time.time()
    _feed(hive_id, [_reading(1_000 + 200 * i, 4_000) for i in range(5)], start=now - 4 * 300)


def test_a_degraded_ec2_hive_is_offered_blocked():
    from core.carriers import ec2
    probe = {"capable": True, "saturated": False}
    assert ec2.running_blocked(probe, hive_pids.reason("e1")) is None
    _degrade("e1")
    assert ec2.running_blocked(probe, hive_pids.reason("e1")) == hive_pids.PID_EXHAUSTION
    assert ec2.running_blocked(None, hive_pids.reason("e1")) == ec2.UNREACHABLE, "not answering says more"


def test_a_degraded_ec2_hive_refuses_a_round_before_anything_is_sent(monkeypatch):
    from core import swarm_out
    from core.carriers import ec2

    async def up(self, deadline, held=frozenset()):
        return {"id": "e1", "name": "hive-one"}
    sent: list = []

    async def work_orders(inst, needs):
        return {}
    monkeypatch.setattr(ec2.Ec2Location, "up", up)
    monkeypatch.setattr(swarm_out, "_require_work_orders", work_orders)
    monkeypatch.setattr(ec2, "_remember", lambda d: sent.append(d))
    handle = asyncio.run(ec2.Ec2Location("e1", "hive-one").open_run("so_x", 1))
    assert handle.location_id == "e1", "a steady Hive opens"
    _degrade("e1")
    with pytest.raises(swarm_out.HiveUnavailable) as e:
        asyncio.run(ec2.Ec2Location("e1", "hive-one").open_run("so_y", 1))
    assert e.value.why == hive_pids.PID_EXHAUSTION and "PID exhaustion" in str(e.value)


@pytest.fixture
def machines(tmp_path, monkeypatch):
    from core.carriers import ssh
    from tests import _ssh_machine_store as store
    for name in ("_HEALTH", "_LOOKING", "_FORGOTTEN", "_LAST", "_WHY", "_BLOCKED", "_PROBING"):
        monkeypatch.setattr(ssh, name, {})
    db = store.make(tmp_path, monkeypatch)
    store.add(db, "s1", "dev-dsk", carrier="ssh", carrier_config=store.ssh_config(28411))
    store.add(db, "e1", "hive-one")
    return db


def test_a_degraded_ssh_machine_takes_no_task_and_hives_shows_the_numbers(machines, monkeypatch):
    import time
    from core import swarm_out
    from core.carriers import ssh
    from core.carriers.base import Needs
    from core.run_protocol import child_cli, cli_commands
    good = {"streaming": 0, "saturated": False, "memory_percent": 20.0, "capable": True, "cert_valid_until": None,
            "cert_unreadable": False, "bots": 0, "build_id": None, "bot_inputs": ()}
    ssh._LAST["s1"] = (time.time(), dict(good), False)
    _feed("s1", [_reading(2, 900) for _ in range(5)], start=time.time() - 4 * 300)
    _feed("e1", [_reading(1, 500) for _ in range(5)], start=time.time() - 4 * 300)
    rows = {r["name"]: r for r in asyncio.run(swarm_out.hives())["hives"]}
    assert rows["dev-dsk"]["blocked"] is None and rows["hive-one"]["blocked"] is None
    assert rows["dev-dsk"]["pids"]["processes"] == 450 and rows["dev-dsk"]["pids"]["zombies"] == 2
    assert rows["hive-one"]["pids"]["limit"] == LIMIT and rows["hive-one"]["pids"]["degraded"] is None

    _degrade("s1")
    _degrade("e1")
    assert ssh.health_reason("s1") == hive_pids.PID_EXHAUSTION
    assert ssh.blocked(ssh._LAST["s1"][1], ssh.config({"carrier_config": store_cfg()}), Needs(),
                       health=ssh.health_reason("s1")) == hive_pids.PID_EXHAUSTION
    assert ssh.shown_reason("s1") == hive_pids.PID_EXHAUSTION
    assert "PID exhaustion" in ssh.health_words("s1")
    rows = {r["name"]: r for r in asyncio.run(swarm_out.hives())["hives"]}
    for name in ("dev-dsk", "hive-one"):
        assert rows[name]["blocked"] == hive_pids.PID_EXHAUSTION
        assert rows[name]["pids"]["degraded"] == hive_pids.ZOMBIES_GROWING and rows[name]["pids"]["zombies"] == 1_800
    monkeypatch.setattr(child_cli, "_http", lambda *a, **k: {"hives": list(rows.values())})
    assert cli_commands._running_hives() == [], "the dispatch hint leaves both out"


def store_cfg():
    from tests import _ssh_machine_store as store
    return store.ssh_config(28411)


# -- 4. Swarm restarts it once idle, a bounded number of times -----------------------------------

@pytest.fixture
def round_(monkeypatch):
    """One EC2 Hive and one SSH machine, both running and idle; what was restarted."""
    from core import hive_idle, swarm_out
    from core.carriers import ssh
    from hive import ssh_provisioner as sp
    w = {"open_runs": {}, "sessions": {}, "done": [], "claims": []}

    async def ec2_rows():
        return [{"id": "e1", "name": "hive-one"}]

    async def ssh_rows():
        return [{"id": "s1", "name": "dev-dsk", "status": "running"}]

    async def admission(hid):
        return None
    monkeypatch.setattr(hive_idle, "_running_hives", ec2_rows)
    monkeypatch.setattr(ssh, "_rows", ssh_rows)
    monkeypatch.setattr(swarm_out, "_admission", admission)
    monkeypatch.setattr(swarm_out, "open_runs_by_hive", lambda strict=False: w["open_runs"])
    monkeypatch.setattr(hive_idle, "_lessons_by_hive", lambda: {})
    swarm_out._IN_FLIGHT.clear()

    async def sessions(hid):
        return w["sessions"]
    monkeypatch.setattr(hive_idle, "_sessions", sessions)

    async def ssh_sessions(self):
        return w["sessions"]
    monkeypatch.setattr(ssh.SshLocation, "sessions", ssh_sessions)

    async def claim_restart(mid):
        w["claims"].append(("ssh", mid))

    async def restart_container(mid, claimed=False):
        assert claimed
        w["done"].append(mid)
        return True
    monkeypatch.setattr(sp, "claim_restart", claim_restart)
    monkeypatch.setattr(sp, "restart_container", restart_container)

    class Prov:
        async def claim_stop(self, hid):
            w["claims"].append(("ec2", hid))

        async def release_stop_claim(self, hid):
            return True

        async def restart(self, hid):
            w["done"].append(hid)
    monkeypatch.setattr(hive_idle, "_provisioner", lambda: Prov())
    return w


def _round() -> list[str]:
    from core import hive_idle

    async def go():
        started = await hive_idle._recycle_degraded()
        await asyncio.gather(*list(hive_idle._UPDATES))
        return started
    return asyncio.run(go())


def test_a_steady_hive_is_never_restarted(round_):
    import time
    _feed("e1", [_reading(2, 900) for _ in range(5)], start=time.time() - 4 * 300)
    _feed("s1", [_reading(3, 800) for _ in range(5)], start=time.time() - 4 * 300)
    assert _round() == [] and round_["done"] == []


def test_a_degraded_hive_is_restarted_once_idle_and_at_most_recycles_times(round_):
    _degrade("e1")
    _degrade("s1")
    round_["open_runs"] = {"hive-one": 1}
    round_["sessions"] = {}
    started = _round()
    assert started == ["dev-dsk"] and round_["done"] == ["s1"], "a Hive with an open run keeps it"
    assert hive_pids.reason("s1") is None, "its readings went with the restart"
    assert "PID exhaustion" in hive_pids.words("e1")
    round_["open_runs"] = {}
    assert _round() == ["hive-one"] and round_["done"] == ["s1", "e1"]
    # it comes back degraded again and again: restarted up to RECYCLES times, then left as it is
    for _ in range(5):
        _degrade("e1")
        _round()
    assert round_["done"].count("e1") == hive_pids.RECYCLES
    assert hive_pids.reason("e1") == hive_pids.PID_EXHAUSTION, "still degraded, still blocked"
    s = hive_pids.summary("e1")
    assert s["recycles_left"] == 0 and s["recycle_again_at"] is not None
    assert "restarts it again in about 24 h" in hive_pids.words("e1")


def test_a_session_at_work_keeps_a_degraded_hive(round_):
    _degrade("s1")
    round_["sessions"] = {"sess": {"streaming": True}}
    assert _round() == [] and round_["done"] == [] and round_["claims"] == []


class _Answering:
    """A client to a Hive whose admission state reports a process table."""

    def __init__(self, table):
        self.table = table

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, path):
        assert path == "/api/chat/sessions/admission-state"
        import httpx
        return httpx.Response(200, json={"streaming_count": 0, "saturated": False, "memory_percent": 5,
                                         "proc_table": self.table})


def test_each_probe_hands_its_process_table_to_the_trend(machines, monkeypatch):
    from core import swarm_out
    from core.carriers import ec2, ssh, ssh_tunnel
    table = {"processes": 77, "zombies": 9, "threads": 120, "pid_max": LIMIT, "pids_max": None, "pids_current": None}
    monkeypatch.setattr(swarm_out, "_client", lambda rec, timeout=None: _Answering(table))
    monkeypatch.setattr(ssh_tunnel, "alive", lambda lid, port: True)
    monkeypatch.setattr(ssh, "look_soon", lambda *a, **k: None)
    asyncio.run(ssh.SshLocation("s1", "dev-dsk").admission())
    assert hive_pids.summary("s1")["zombies"] == 9

    async def instance(ref):
        return {"id": "e1", "name": "hive-one"}
    monkeypatch.setattr(swarm_out, "_instance", instance)
    asyncio.run(ec2.Ec2Location("e1", "hive-one").admission())
    assert hive_pids.summary("e1")["processes"] == 77


def test_a_hive_that_cannot_start_a_thread_still_answers_without_its_table(monkeypatch):
    from routers import chat

    async def no_thread(fn, *a, **k):
        raise RuntimeError("can't start new thread")
    monkeypatch.setattr(chat.asyncio, "to_thread", no_thread)
    assert asyncio.run(chat._proc_table()) is None


def test_check_once_restarts_a_degraded_idle_hive_from_its_own_probe(round_, monkeypatch):
    from core import hive_idle, swarm_out
    from core.carriers import registry
    monkeypatch.setattr(registry, "with_duty", lambda duty: [])        # no follow, no idle stop
    for step in ("_release_interrupted_claims", "_look_at_ssh_machines", "_mint_ssh_certificates",
                 "_renew_ssh_identities"):
        async def nothing():
            return []
        monkeypatch.setattr(hive_idle, step, nothing)
    import time
    probes = {"n": 0}

    async def admission(hid):
        # the round's own probe of the EC2 Hive brings its newest reading (as Ec2Location.admission)
        if hid == "e1":
            hive_pids.record("e1", hive_pids.parse(_reading(1_000 + 200 * (4 + probes["n"]), 4_000)), time.time())
            probes["n"] += 1
        return None
    monkeypatch.setattr(swarm_out, "_admission", admission)
    _feed("e1", [_reading(1_000 + 200 * i, 4_000) for i in range(4)], start=time.time() - 5 * 300)
    async def go():
        await hive_idle.check_once()
        await asyncio.gather(*list(hive_idle._UPDATES))
    asyncio.run(go())
    assert probes["n"] == 1 and round_["done"] == ["e1"]


# -- the SSH machine's container restart itself ---------------------------------------------------

@pytest.fixture
def restart_world(machines, monkeypatch):
    from core.carriers import ssh
    from hive import ssh_provisioner as sp
    w = {"ran": [], "fail": None, "probed": []}

    async def run(host, remote, data=None, timeout=60, step="", tries=3, **k):
        w["ran"].append((host, step, tries))
        if w["fail"] == "run":
            raise sp.SshInstallError("docker: Error response from daemon")
        return "restarted"

    async def health(mid, timeout=60, version=None):
        if w["fail"] == "health":
            raise sp.SshInstallError("start: the Hive did not answer /health")
    monkeypatch.setattr(sp, "_run", run)
    monkeypatch.setattr(sp, "_health", health)
    monkeypatch.setattr(ssh, "probe_soon", lambda mid, name: w["probed"].append(mid))
    return w


def test_the_container_restart_runs_once_and_always_gives_its_claim_back(machines, restart_world):
    from hive import ssh_provisioner as sp
    from tests import _ssh_machine_store as store
    w = restart_world
    assert asyncio.run(sp.restart_container("s1")) is True
    assert w["ran"] == [("dev-dsk-test.example.com", "restart", 1)], "docker restart, once"
    assert store.status_of(machines, "s1")[0] == "running" and w["probed"] == ["s1"]
    for fail in ("run", "health"):
        w.update(fail=fail, ran=[], probed=[])
        asyncio.run(sp.claim_restart("s1"))
        assert asyncio.run(sp.restart_container("s1", claimed=True)) is False
        assert store.status_of(machines, "s1")[0] == "running", f"the claim is given back when {fail} fails"
        assert w["probed"] == ["s1"]
    # a machine another restart or an update holds is not restarted again
    asyncio.run(sp.claim_restart("s1"))
    w.update(fail=None, ran=[])
    with pytest.raises(RuntimeError):
        asyncio.run(sp.restart_container("s1"))
    assert w["ran"] == []
    assert store.status_of(machines, "s1")[0] == "restarting", "the other holder's claim is left alone"


def test_a_read_that_keeps_failing_is_warned_about_once(monkeypatch, caplog):
    import logging
    monkeypatch.setattr(proc_table, "CACHE_S", -1.0)                 # every call reads
    monkeypatch.setattr(proc_table, "_cached", {"at": None, "value": None, "failing": False})
    outcome = {"fail": True}

    def read():
        if outcome["fail"]:
            raise ValueError("a /proc entry that does not parse")
        return {"processes": 1, "zombies": 0, "threads": 1, "pid_max": LIMIT, "pids_max": None, "pids_current": None}
    monkeypatch.setattr(proc_table, "read", read)
    with caplog.at_level(logging.DEBUG, logger="core.proc_table"):
        assert [proc_table.current() for _ in range(3)] == [None, None, None]
        outcome["fail"] = False
        assert proc_table.current()["processes"] == 1
        outcome["fail"] = True
        assert proc_table.current() is None
    warned = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warned) == 2, "once when it starts failing, once more after a read that worked"
    assert warned[0].exc_info is not None
