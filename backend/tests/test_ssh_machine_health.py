"""An SSH machine that cannot keep a task: its disk nearly full, or its Hive restarting in a
loop (core/carriers/ssh health look and blocked reasons, hive/ssh_provisioner HEALTH_SH,
routers/hive ssh_machines, core/swarm_out hives and fleet). A Cloud Desktop's disk filled and
its Hive crash-looped on ENOSPC while ``swarm_out hives`` still listed it as running.

Questions: (1) does the health script, run by bash against a recording docker, say the disks'
free space and the container's state, and are a disk under MIN_FREE_GB and a restart loop
told from a healthy machine (one restart long ago, or one now, is no loop); (2) is each a
blocked reason that wins over ``unreachable``, so placement skips the machine and takes another
place, and does ``open_run`` refuse it before anything is asked of its Hive; (3) is the machine
looked at when its probe runs with the tunnel up, again only after HEALTH_FRESH_S while all is
well and after HEALTH_RETRY_S otherwise, and does an old look block nothing; (4) do the settings
list, ``hives`` and the fleet show the reason on the machine's row?
"""
from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import time

import pytest

from core.carriers.base import EC2, SSH, TIER_WARM, Needs, Offer
from core.carriers.placement import place
from hive import ssh_provisioner as sp
from tests import _ssh_machine_store as store

GOOD = {"streaming": 0, "saturated": False, "memory_percent": 20.0, "capable": True, "cert_valid_until": None}
WELL = {"home_free_gb": 40, "docker_free_gb": 40, "state": "running", "restarting": False, "restarts": 0,
        "uptime_s": 86400}


@pytest.fixture
def looks(monkeypatch):
    """The carrier's health looks, empty, and put back after the test."""
    from core.carriers import ssh
    monkeypatch.setattr(ssh, "_HEALTH", {})
    monkeypatch.setattr(ssh, "_LOOKING", {})
    monkeypatch.setattr(ssh, "_FORGOTTEN", {})
    return ssh._HEALTH


# -- (1) the look and its rules ----------------------------------------------------------------

@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("df") is None, reason="needs bash and df")
def test_the_health_script_says_disks_and_container(tmp_path):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "docker").write_text(
        "#!/usr/bin/env bash\n"
        f"case \"$1\" in info) echo '{tmp_path}';; "
        "inspect) echo 'restarting true 5 2026-12-14T02:30:01.123456789Z';; "
        "events) [ \"$3\" -gt 0 ] && printf 'x\\nx\\nx\\nx\\n';; esac\n")
    (bin_ / "docker").chmod(0o755)
    env = {"PATH": f"{bin_}{os.pathsep}{os.environ['PATH']}", "HOME": str(tmp_path)}
    out = subprocess.run(["bash", "-c", sp.HEALTH_SH, "bash", str(sp.LOOP_WINDOW_S)], env=env, capture_output=True,
                         timeout=30, text=True)
    assert out.returncode == 0, out.stderr
    got = sp.parse_health(out.stdout)
    assert isinstance(got["home_free_gb"], int) and isinstance(got["docker_free_gb"], int)
    assert (got["state"], got["restarting"], got["restarts"], got["deaths"]) == ("restarting", True, 5, 4)
    assert isinstance(got["uptime_s"], int) and sp.restart_loop(got)
    # no container: said, and no loop
    (bin_ / "docker").write_text("#!/usr/bin/env bash\nexit 1\n")
    out = subprocess.run(["bash", "-c", sp.HEALTH_SH, "bash", str(sp.LOOP_WINDOW_S)], env=env, capture_output=True,
                         timeout=30, text=True)
    got = sp.parse_health(out.stdout)
    assert got["state"] == "missing" and got["docker_free_gb"] is None and got["deaths"] is None
    assert not sp.restart_loop(got)


@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("df") is None, reason="needs bash and df")
def test_the_deaths_of_a_version_taken_back_are_not_the_hives(tmp_path):
    """An update's new container died again and again under the Hive's name and was taken back:
    the container that runs now, asked by its id, died once (the swap's own stop)."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "docker").write_text(
        "#!/usr/bin/env bash\n"
        "case \"$*\" in *'{{.Id}}'*) echo 0ldc0nta1ner;; "
        "inspect*) echo 'running false 0 2026-12-14T02:30:01.123456789Z';; "
        "events*container=0ldc0nta1ner*) printf 'x\\n';; "
        "events*) printf 'x\\nx\\nx\\nx\\n';; esac\n")
    (bin_ / "docker").chmod(0o755)
    env = {"PATH": f"{bin_}{os.pathsep}{os.environ['PATH']}", "HOME": str(tmp_path)}
    out = subprocess.run(["bash", "-c", sp.HEALTH_SH, "bash", str(sp.LOOP_WINDOW_S)], env=env, capture_output=True,
                         timeout=30, text=True)
    got = sp.parse_health(out.stdout)
    assert got["deaths"] == 1 and not sp.restart_loop(got)


def test_low_disk_and_restart_loop():
    assert sp.parse_health("home_free_gb=3\ndocker_free_gb=60\nnow=1000\ncontainer=running false 0 1970-01-01T00:15:00Z\n") \
        == {"home_free_gb": 3, "docker_free_gb": 60, "state": "running", "restarting": False, "restarts": 0,
            "uptime_s": 100, "deaths": None}
    assert sp.low_disk(dict(WELL, home_free_gb=sp.MIN_FREE_GB - 1)) == sp.MIN_FREE_GB - 1
    assert sp.low_disk(dict(WELL, docker_free_gb=0)) == 0                 # docker's disk counts too
    assert sp.low_disk(dict(WELL, home_free_gb=sp.MIN_FREE_GB)) is None
    assert sp.low_disk(dict(WELL, home_free_gb=None, docker_free_gb=None)) is None   # not read: not low
    # what docker's event log says decides: deaths in the last LOOP_WINDOW_S
    assert sp.restart_loop(dict(WELL, state="restarting", restarting=True, restarts=5, deaths=sp.LOOP_RESTARTS))
    assert sp.restart_loop(dict(WELL, restarts=0, deaths=sp.LOOP_RESTARTS))
    # a reboot or an update: one death now, whatever the container's lifetime count
    assert not sp.restart_loop(dict(WELL, state="restarting", restarting=True, restarts=9, deaths=1))
    assert not sp.restart_loop(dict(WELL, restarts=9, uptime_s=20, deaths=1))
    # no event log: the container's state, with a count of at least LOOP_RESTARTS
    assert sp.restart_loop(dict(WELL, state="restarting", restarting=True, restarts=5))
    assert sp.restart_loop(dict(WELL, restarts=sp.LOOP_RESTARTS, uptime_s=20))      # young and counting
    assert not sp.restart_loop(dict(WELL, state="restarting", restarting=True, restarts=1))   # one crash now
    assert not sp.restart_loop(dict(WELL, restarts=sp.LOOP_RESTARTS, uptime_s=86400))  # restarts long ago
    assert not sp.restart_loop(dict(WELL, restarts=1, uptime_s=20))                  # one restart is no loop
    assert not sp.restart_loop(dict(WELL, state="exited", restarts=9, uptime_s=None))
    assert not sp.restart_loop(WELL)


# -- (2) blocked, placement and open_run ----------------------------------------------------------

def test_health_reasons_block_before_unreachable(looks):
    from core.carriers import ssh
    cfg = ssh.config({"carrier_config": store.ssh_config()})
    assert ssh.blocked(None, cfg, Needs(), health=ssh.CRASH_LOOP) == ssh.CRASH_LOOP
    assert ssh.blocked(None, cfg, Needs(), health=ssh.DISK_FULL) == ssh.DISK_FULL
    assert ssh.blocked(dict(GOOD), cfg, Needs(), health=ssh.DISK_FULL) == ssh.DISK_FULL   # its Hive still answers
    assert ssh.blocked(None, cfg, Needs(), health=None) == ssh.UNREACHABLE
    assert ssh.blocked(dict(GOOD), cfg, Needs(), health=None) is None
    now = time.time()
    looks["m1"] = (now, dict(WELL, home_free_gb=1, state="restarting", restarting=True))
    assert ssh.health_reason("m1", now) == ssh.DISK_FULL        # the disk is what to fix first
    looks["m1"] = (now, dict(WELL, state="restarting", restarting=True, restarts=4))
    assert ssh.health_reason("m1", now) == ssh.CRASH_LOOP and "4 restarts" in ssh.health_words("m1")
    assert ssh.health_reason("m1", now + ssh.HEALTH_MAX_AGE_S + 1) is None   # an old look blocks nothing
    looks["m1"] = (now, dict(WELL))
    assert ssh.health_reason("m1", now) is None and ssh.health_words("m1") == ""


@pytest.mark.parametrize("found,why", [
    (dict(WELL, docker_free_gb=2), "disk_full"),
    (dict(WELL, state="restarting", restarting=True, restarts=5), "crash_loop"),
])
def test_placement_sends_no_task_to_a_machine_that_cannot_keep_it(tmp_path, monkeypatch, looks, found, why):
    from core.carriers import ssh, ssh_tunnel
    db = store.make(tmp_path, monkeypatch)
    store.add(db, "s1", "dev-dsk", carrier="ssh", carrier_config=store.ssh_config(28411))
    monkeypatch.setattr("hive.accounts.swarmai_account", lambda: {"account_id": store.ACCOUNT, "region": "us-east-1"})

    async def admission(self, build=True):
        return dict(GOOD)                  # its Hive answers between crashes, or on a full disk
    monkeypatch.setattr(ssh.SshLocation, "admission", admission)
    monkeypatch.setattr(ssh_tunnel, "ensure_soon", lambda lid, *a: None)
    looks["s1"] = (time.time(), found)
    (offer,) = asyncio.run(ssh.SshCarrier().offers(Needs()))
    assert offer.blocked == why
    ec2 = Offer(EC2, "e1", "hive-one", TIER_WARM)
    p = place(Needs(), [offer, ec2])
    assert p.offer.location_id == "e1" and not p.candidates and ("dev-dsk", why) in p.skipped
    # with nothing else, nothing is chosen
    assert place(Needs(), [offer]).offer is None
    # a machine that recovered is offered again
    looks["s1"] = (time.time(), dict(WELL))
    (offer,) = asyncio.run(ssh.SshCarrier().offers(Needs()))
    assert offer.blocked is None and offer.carrier == SSH


def test_open_run_refuses_a_machine_that_cannot_keep_the_task(tmp_path, monkeypatch, looks):
    from core import swarm_out
    from core.carriers import ssh, ssh_tunnel
    from core.carriers.base import LocationUnavailable
    db = store.make(tmp_path, monkeypatch)
    store.add(db, "s1", "dev-dsk", carrier="ssh", carrier_config=store.ssh_config(28411))

    async def up(*a, **k):
        return "http://127.0.0.1:28411"
    monkeypatch.setattr(ssh_tunnel, "ensure", up)
    asked: list = []

    async def fine(inst, needs=None):
        asked.append(inst["id"])
        return {"work_orders": True, "fixed_reserved": True, "zero_touch": True, "saturated": False}
    monkeypatch.setattr(swarm_out, "_require_work_orders", fine)
    looks["s1"] = (time.time(), dict(WELL, home_free_gb=1))
    with pytest.raises(LocationUnavailable) as e:
        asyncio.run(ssh.SshLocation("s1").open_run("so_aaaaaaaaaaaa", 1))
    assert e.value.why == ssh.DISK_FULL and "1 GB free" in str(e.value) and "nothing was sent" in str(e.value)
    assert asked == [], "its Hive is not asked anything"
    # a look in flight is waited for, and its finding decides
    looks.clear()

    async def go():
        async def look():
            await asyncio.sleep(0.05)
            looks["s1"] = (time.time(), dict(WELL, state="restarting", restarting=True, restarts=6))
        ssh._LOOKING["s1"] = asyncio.get_running_loop().create_task(look())
        return await ssh.SshLocation("s1").open_run("so_aaaaaaaaaaaa", 1)
    with pytest.raises(LocationUnavailable) as e:
        asyncio.run(go())
    assert e.value.why == ssh.CRASH_LOOP and asked == []
    looks["s1"] = (time.time(), dict(WELL))
    assert asyncio.run(ssh.SshLocation("s1").open_run("so_aaaaaaaaaaaa", 1)).location_id == "s1" and asked == ["s1"]


# -- (3) when the machine is looked at --------------------------------------------------------------

def test_the_probe_looks_at_the_machine_when_its_tunnel_is_up(tmp_path, monkeypatch, looks):
    from core import swarm_out
    from core.carriers import ssh, ssh_tunnel
    db = store.make(tmp_path, monkeypatch)
    store.add(db, "s1", "dev-dsk", carrier="ssh", carrier_config=store.ssh_config(28411))
    hosts: list = []

    async def health(host):
        hosts.append(host)
        return dict(WELL, state="restarting", restarting=True, restarts=5)
    monkeypatch.setattr(sp, "machine_health", health)

    class NoAnswer:                       # the tunnel is up, the Hive behind it does not answer
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, path):
            raise ConnectionError("connection reset by peer")
    monkeypatch.setattr(swarm_out, "_client", lambda rec, timeout=None: NoAnswer())
    clock = {"now": 1000.0}
    monkeypatch.setattr(ssh, "_now", lambda: clock["now"])

    async def probe():
        got = await ssh.SshLocation("s1", "dev-dsk").admission(build=False)
        await asyncio.gather(*[t for t in ssh._LOOKING.values() if not t.done()])
        return got
    monkeypatch.setattr(ssh_tunnel, "alive", lambda lid, port: False)
    assert asyncio.run(probe()) is None and hosts == [], "no tunnel: no look (ssh does not reach it either)"
    monkeypatch.setattr(ssh_tunnel, "alive", lambda lid, port: True)
    assert asyncio.run(probe()) is None and len(hosts) == 1
    assert ssh.health_reason("s1") == ssh.CRASH_LOOP
    clock["now"] += ssh.HEALTH_RETRY_S - 1
    asyncio.run(probe())
    assert len(hosts) == 1, "looked at again only after HEALTH_RETRY_S"
    clock["now"] += 2
    asyncio.run(probe())
    assert len(hosts) == 2


def test_a_well_machine_is_looked_at_less_often(monkeypatch, looks):
    from core.carriers import ssh
    hosts: list = []

    async def health(host):
        hosts.append(host)
        return dict(WELL)
    monkeypatch.setattr(sp, "machine_health", health)
    clock = {"now": 1000.0}
    monkeypatch.setattr(ssh, "_now", lambda: clock["now"])

    async def look(answered):
        ssh.look_soon("s1", "dev-dsk", "dev-dsk.example.com", answered=answered)
        await asyncio.gather(*[t for t in ssh._LOOKING.values() if not t.done()])
    asyncio.run(look(True))
    clock["now"] += ssh.HEALTH_RETRY_S + 1
    asyncio.run(look(True))
    assert len(hosts) == 1, "its Hive answers and all was well: HEALTH_FRESH_S"
    asyncio.run(look(False))
    assert len(hosts) == 2, "its Hive stopped answering: HEALTH_RETRY_S"

    async def broken(host):
        raise sp.SshInstallError("health: Permission denied (publickey)")
    monkeypatch.setattr(sp, "machine_health", broken)
    clock["now"] += ssh.HEALTH_FRESH_S + 1
    asyncio.run(look(True))
    assert ssh.last_health("s1")[0] == 1000.0 + ssh.HEALTH_RETRY_S + 1, "a failed look keeps the last one"


# -- (4) the machine's row --------------------------------------------------------------------------

def test_the_rows_say_why_the_machine_takes_no_task(tmp_path, monkeypatch, looks):
    from core import swarm_out
    from core.carriers import ssh
    from routers import hive as route
    db = store.make(tmp_path, monkeypatch)
    store.add(db, "s1", "dev-dsk", carrier="ssh", carrier_config=store.ssh_config(28411))
    store.add(db, "s2", "lab-box", carrier="ssh", carrier_config=store.ssh_config(28412))
    store.add(db, "e1", "hive-one")
    monkeypatch.setattr(route, "_require_desktop", lambda: None)
    monkeypatch.setattr(ssh, "probe_soon", lambda *a: None)
    monkeypatch.setattr("core.hive_ssh_mode.cert_valid_until", lambda: None)
    now = time.time()
    looks["s1"] = (now, dict(WELL, home_free_gb=0, docker_free_gb=3))
    looks["s2"] = (now, dict(WELL))
    machines = {m["name"]: m for m in asyncio.run(route.ssh_machines())["machines"]}
    full = machines["dev-dsk"]
    assert (full["blocked"], full["free_gb"], full["restarts"]) == ("disk_full", 0, 0)
    assert "0 GB free" in full["blocked_detail"] and "build cache" in full["blocked_detail"]
    assert machines["lab-box"]["blocked"] is None and machines["lab-box"]["free_gb"] == 40

    rows = {h["name"]: h for h in asyncio.run(swarm_out.hives())["hives"]}
    assert rows["dev-dsk"]["blocked"] == "disk_full" and rows["dev-dsk"]["status"] == "running"
    assert rows["lab-box"]["blocked"] is None and rows["hive-one"]["blocked"] is None

    async def admission(hive_id):
        return None
    monkeypatch.setattr(swarm_out, "_admission", admission)
    monkeypatch.setattr(swarm_out, "open_runs_by_hive", lambda strict=False, executing=False: {})
    fleet = {h["name"]: h for h in asyncio.run(swarm_out.fleet())["hives"]}
    assert fleet["dev-dsk"]["blocked"] == "disk_full" and fleet["lab-box"]["blocked"] is None
    assert fleet["hive-one"]["blocked"] is None and "blocked" in swarm_out.FLEET_KEYS


def test_a_look_in_flight_when_the_machine_is_forgotten_is_not_kept(monkeypatch, looks):
    """An update or removal forgets the machine's look; a look created before it saw the
    machine before, so what it finds is not kept (also one not yet started when the forget
    came), and the next probe starts a fresh look at once."""
    from core.carriers import ssh
    gate: dict = {}

    async def health(host):
        await gate["go"].wait()
        return dict(WELL, home_free_gb=1)
    monkeypatch.setattr(sp, "machine_health", health)

    async def go():
        gate["go"] = asyncio.Event()
        ssh.look_soon("s1", "dev-dsk", "dev-dsk.example.com", answered=True)
        running = ssh._LOOKING["s1"]
        await asyncio.sleep(0)                 # the look has started: it waits on the machine
        ssh.forget_health("s1")                # the update committed while the look ran
        gate["go"].set()
        await running
    asyncio.run(go())
    assert ssh.last_health("s1") is None

    calls: list = []

    async def counted(host):
        calls.append(host)
        if len(calls) == 1:                    # the look created before the forget: slow, stale
            await gate["go"].wait()
            return dict(WELL, state="restarting", restarting=True, restarts=7, deaths=7)
        return dict(WELL)                      # the fresh one, after the update

    monkeypatch.setattr(sp, "machine_health", counted)

    async def not_started_yet():
        gate["go"] = asyncio.Event()
        ssh.look_soon("s1", "dev-dsk", "dev-dsk.example.com", answered=True)
        stale = ssh._LOOKING["s1"]
        ssh.forget_health("s1")                # before the look's task first ran
        # the forgotten look no longer holds the slot: a fresh one starts at once
        ssh.look_soon("s1", "dev-dsk", "dev-dsk.example.com", answered=True)
        fresh = ssh._LOOKING["s1"]
        await asyncio.wait_for(asyncio.shield(fresh), 5)  # a slot still held would wait for the gate
        assert len(calls) == 2 and ssh.last_health("s1")[1] == dict(WELL)
        gate["go"].set()
        await stale
    asyncio.run(not_started_yet())
    assert ssh.last_health("s1")[1] == dict(WELL), "the stale look's finding is discarded"
    looks.clear()
    monkeypatch.setattr(sp, "machine_health", health)
    # the next look is kept
    async def again():
        gate["go"] = asyncio.Event()
        gate["go"].set()
        ssh.look_soon("s1", "dev-dsk", "dev-dsk.example.com", answered=True)
        await asyncio.gather(*[t for t in ssh._LOOKING.values() if not t.done()])
    asyncio.run(again())
    assert ssh.health_reason("s1") == ssh.DISK_FULL
