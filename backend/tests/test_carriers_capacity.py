"""A machine takes at most as many runs as it can carry (core/carriers/capacity, placement).

Questions: (1) is a machine's capacity derived from its cores and memory in one place (EC2
from its instance type, an SSH machine from what its install recorded), for every type a
Hive may have; (2) does placement pass over an offer at its capacity for a free one, and
when every offer is full fall back to what it does for full Hives (a stopped Hive started,
else nothing and the refusal); (3) is a named machine still used past its capacity, with its
record and card saying so; (4) are Elastic Workers never capped; (5) do the EC2 and SSH
offers carry their capacity and open runs, a named one too; (6) does ``hives`` show
``open/capacity``; (7) does a Bot's home check ignore capacity.
"""
from __future__ import annotations

import asyncio

import pytest

from core import swarm_out as so
from core import swarm_out_card
from core.carriers import capacity, ec2, ssh
from core.carriers.base import AGENTCORE, EC2, SSH, TIER_COLD, TIER_ELASTIC, TIER_WARM, LocationUnavailable, Needs, Offer
from core.carriers.placement import open_with_failover, place
from tests import _ssh_machine_store as hive_store


def warm(name, open_runs=0, in_flight=0, cap=None, carrier=EC2, blocked=None):
    return Offer(carrier, f"id-{name}", name, TIER_WARM, open_runs=open_runs, in_flight=in_flight,
                 memory_percent=10.0, capacity=cap, blocked=blocked)


def cold(name, cap=None, open_runs=0):
    return Offer(EC2, f"id-{name}", name, TIER_COLD, open_runs=open_runs, start_s=270.0, capacity=cap)


def elastic(in_flight=0, cap=None):
    return Offer(AGENTCORE, "id-elastic", "elastic", TIER_ELASTIC, in_flight=in_flight, start_s=60.0,
                 brain_lock_scope="run", capacity=cap)


# ── (1) the capacity of a machine ────────────────────────────────────────────

def test_capacity_from_cores_and_memory():
    assert capacity.of_ec2("m7g.xlarge") == 2           # 4 vCPU / 16 GB
    assert capacity.of_ec2("m7g.2xlarge") == 4          # 8 vCPU / 32 GB
    assert capacity.of_ec2("c7g.xlarge") == 1           # 4 vCPU / 8 GB: memory decides
    assert capacity.of_ec2("m7g.medium") == 1           # 1 vCPU: at least one
    assert capacity.of_ec2("x9.huge") is None and capacity.of_ec2(None) is None
    # an SSH machine: what its install recorded (MemTotal rounded down: a 16 GB machine says 15)
    assert capacity.of_ssh("x86_64 · 4 vCPU · 15 GB") == 2
    assert capacity.of_ssh("aarch64 · 16 vCPU · 62 GB") == 8        # a 64 GB machine
    assert capacity.of_ssh("aarch64 · 16 vCPU · 31 GB") == 4        # a 32 GB machine
    assert capacity.of_ssh("x86_64 · 8 vCPU · 7 GB") == 1
    # it did not say, or the row has no description yet
    for unknown in ("x86_64 · ? vCPU · ? GB", "ssh", "m7g.xlarge", "", None, "x86_64 · 0 vCPU · 0 GB"):
        assert capacity.of_ssh(unknown) is None, unknown


def test_every_hive_instance_type_has_a_size():
    from hive.provisioner import ALLOWED_INSTANCE_TYPES
    assert set(capacity.EC2_SIZES) == set(ALLOWED_INSTANCE_TYPES)


# ── (2) placement passes over a full machine ─────────────────────────────────

def test_an_offer_at_capacity_is_skipped_for_a_free_one():
    p = place(Needs(), [warm("full", open_runs=1, in_flight=1, cap=2), warm("free", open_runs=3, cap=4)])
    assert p.offer.name == "free"
    assert ("full", "at_capacity:2/2") in p.skipped
    # without capacities the less busy one would have been chosen
    assert place(Needs(), [warm("full", open_runs=1, in_flight=1), warm("free", open_runs=3)]).offer.name == "full"
    # below its capacity it is still a candidate, by load as before
    p = place(Needs(), [warm("a", open_runs=1, cap=2), warm("b", open_runs=2, cap=4)])
    assert p.offer.name == "a" and [o.name for o in p.candidates] == ["b"]
    # an SSH machine the same
    p = place(Needs(), [warm("dev", open_runs=2, cap=2, carrier=SSH), warm("h1", cap=2)])
    assert p.offer.name == "h1" and ("dev", "at_capacity:2/2") in p.skipped


def test_all_full_falls_back_to_a_stopped_hive_or_the_refusal():
    full = [warm("w1", open_runs=2, cap=2), warm("w2", open_runs=4, cap=2)]
    # a stopped Hive is started, as when every running one is saturated (D5), even one whose
    # runs not yet accepted reach its capacity: nothing runs on a stopped Hive
    p = place(Needs(), [*full, cold("c1", cap=2, open_runs=2)])
    assert p.offer.name == "c1" and p.reason == "started"
    # one full and one out of date: not started, as with saturated + out of date (D5)
    p = place(Needs(), [warm("w1", open_runs=2, cap=2), warm("w3", blocked="out_of_date"), cold("c1", cap=2)])
    assert p.offer is None and ("c1", "running_not_full") in p.skipped
    # nothing else: no offer, and the refusal names every machine's load
    p = place(Needs(), full)
    assert p.offer is None and p.candidates == ()
    assert set(p.skipped) == {("w1", "at_capacity:2/2"), ("w2", "at_capacity:4/2")}

    async def never(_o):
        raise AssertionError("nothing is opened when no offer can take the task")
    with pytest.raises(LocationUnavailable) as e:
        asyncio.run(open_with_failover(p, never, lambda: 600.0))
    assert "w1: at_capacity:2/2" in str(e.value) and "w2: at_capacity:4/2" in str(e.value)
    err = asyncio.run(so._placement_refused("SwarmAI", "t", p, str(e.value)))
    assert "no Hive can take SwarmAI's task now" in str(err) and "at_capacity:2/2" in str(err)


def test_a_refusal_records_no_load_and_a_failover_records_the_machine_it_went_to(monkeypatch):
    got = []
    monkeypatch.setattr(so, "_record_refusal", lambda *a: got.append(a[-1]))
    p = place(Needs(), [warm("w1", open_runs=1, cap=2), warm("w2", open_runs=1, cap=4)])

    async def unavailable(_o):
        raise LocationUnavailable("busy")
    with pytest.raises(LocationUnavailable) as e:
        asyncio.run(open_with_failover(p, unavailable, lambda: 600.0))
    asyncio.run(so._placement_refused("SwarmAI", "t", e.value.placement, str(e.value)))
    assert "open_runs" not in got[0] and "capacity" not in got[0]   # no run was opened
    # the first is unavailable at open: the record says the load of the one it went to

    async def second_only(o):
        if o.name == "w1":
            raise LocationUnavailable("busy")
        return o
    _, done = asyncio.run(open_with_failover(p, second_only, lambda: 600.0))
    assert done.offer.name == "w2" and (done.record()["open_runs"], done.record()["capacity"]) == (2, 4)


# ── (3) a named machine is still used ────────────────────────────────────────

def test_a_named_hive_at_capacity_is_still_used_and_says_so():
    p = place(Needs(named="w1"), [warm("w1", open_runs=2, cap=2), warm("w2", cap=2)])
    assert p.offer.name == "w1" and p.reason == "named"
    rec = p.record()
    assert (rec["open_runs"], rec["capacity"]) == (3, 2)            # with this run: over
    card = swarm_out_card.from_row({"dispatch_id": "so_0123456789ab", "title": "t", "hive": "w1",
                                    "hive_reason": "named", "placement": rec})
    assert (card["hiveOpen"], card["hiveCapacity"]) == (3, 2)
    assert "• Hive: w1 · 3/2 runs open, over its capacity" in card["text"]


def test_the_card_shows_open_over_capacity_and_nothing_without_one():
    p = place(Needs(), [warm("w1", open_runs=1, cap=2)])
    card = swarm_out_card.from_row({"dispatch_id": "so_0123456789ab", "title": "t", "hive": "w1",
                                    "hive_reason": p.reason, "placement": p.record()})
    assert "• Hive: w1 · 2/2 runs open (the only one free)" in card["text"] and "over" not in card["text"]
    p = place(Needs(), [elastic()])
    assert "open_runs" not in p.record() and "capacity" not in p.record()
    card = swarm_out_card.from_row({"dispatch_id": "so_0123456789ab", "title": "t", "hive": "elastic",
                                    "hive_reason": "elastic", "placement": p.record()})
    assert card["hiveOpen"] is None and "runs open" not in card["text"]
    # a row from before capacities
    old = swarm_out_card.from_row({"dispatch_id": "so_0123456789ab", "title": "t", "hive": "w1"})
    assert old["hiveOpen"] is None and old["hiveCapacity"] is None
    assert swarm_out_card.failure("x", "t", "B", None)["hiveCapacity"] is None


# ── (4) Elastic Workers are never capped ─────────────────────────────────────

def test_elastic_workers_are_never_capped():
    p = place(Needs(), [elastic(in_flight=40, cap=1), warm("w1", cap=2)])
    assert p.offer.name == "elastic" and not any(n == "elastic" for n, _ in p.skipped)
    # and the Elastic carrier gives no capacity: Offer's default
    assert elastic().capacity is None


# ── (5) the offers carry it ──────────────────────────────────────────────────

@pytest.fixture
def store(tmp_path, monkeypatch):
    db = hive_store.make(tmp_path, monkeypatch)
    monkeypatch.setattr("hive.accounts.swarmai_account", lambda: {"account_id": hive_store.ACCOUNT})
    monkeypatch.setattr(so, "open_runs_by_hive", lambda strict=False, executing=False: {"h-small": 2, "h-big": 1, "dev": 2})
    so._IN_FLIGHT.clear()
    yield db
    so._IN_FLIGHT.clear()


def test_ec2_offers_carry_their_capacity(store, monkeypatch):
    hive_store.add(store, "h1", "h-small", instance_type="m7g.xlarge")
    hive_store.add(store, "h2", "h-big", instance_type="m7g.2xlarge")
    hive_store.add(store, "h3", "h-odd", instance_type="x9.huge")
    ok = {"streaming": 0, "saturated": False, "memory_percent": 20.0, "capable": True}

    async def admission(_hid):
        return ok
    monkeypatch.setattr(so, "_admission", admission)
    got = {o.name: o for o in asyncio.run(ec2.Ec2Carrier().offers(Needs()))}
    assert (got["h-small"].capacity, got["h-small"].open_runs) == (2, 2)
    assert (got["h-big"].capacity, got["h-big"].open_runs) == (4, 1)
    assert got["h-odd"].capacity is None
    p = place(Needs(), list(got.values()))
    assert ("h-small", "at_capacity:2/2") in p.skipped and p.offer.name == "h-odd"
    # a named Hive: its open runs and capacity from its row, by id or by name
    for ref in ("h1", "h-small"):
        [named] = asyncio.run(ec2.Ec2Carrier().offers(Needs(named=ref)))
        # marked in flight by the Hive's id however it was named
        assert (named.name, named.location_id, named.open_runs, named.capacity) == (ref, "h1", 2, 2)
        p = place(Needs(named=ref), [named])
        assert p.offer is named and p.record()["open_runs"] == 3


def test_ssh_offers_carry_their_capacity(store, monkeypatch):
    hive_store.add(store, "s1", "dev", carrier="ssh", instance_type="x86_64 · 4 vCPU · 15 GB",
                   carrier_config=hive_store.ssh_config(28411))
    good = {"streaming": 0, "saturated": False, "memory_percent": 20.0, "capable": True,
            "cert_valid_until": None, "cert_unreadable": False, "bot_inputs": ()}

    async def admission(self, build=True):
        return good
    monkeypatch.setattr(ssh.SshLocation, "admission", admission)
    monkeypatch.setattr(ssh, "health_reason", lambda _id, now=None: None)
    [o] = asyncio.run(ssh.SshCarrier().offers(Needs()))
    assert (o.capacity, o.open_runs, o.blocked) == (2, 2, None)
    assert place(Needs(), [o]).offer is None                          # full: passed over
    [named] = asyncio.run(ssh.SshCarrier().offers(Needs(named="dev")))
    assert (named.open_runs, named.capacity) == (2, 2)
    assert place(Needs(named="dev"), [named]).offer is named          # named: used past it


# ── (6) hives shows open/capacity ────────────────────────────────────────────

def test_hives_shows_open_over_capacity(store, monkeypatch):
    hive_store.add(store, "h1", "h-small", instance_type="m7g.xlarge")
    hive_store.add(store, "s1", "dev", carrier="ssh", instance_type="x86_64 · 4 vCPU · 15 GB",
                   carrier_config=hive_store.ssh_config(28411))
    hive_store.add(store, "e1", "elastic", carrier="agentcore", instance_type="agentcore", status="ready")
    monkeypatch.setattr(ssh, "machine_reason", lambda _id, now=None: None)
    so._IN_FLIGHT["h1"] = 1
    rows = {r["name"]: r for r in asyncio.run(so.hives())["hives"]}
    load = ("load_runs", "capacity", "load")
    assert tuple(rows["h-small"][k] for k in load) == (3, 2, "3/2")
    assert tuple(rows["dev"][k] for k in load) == (2, 2, "2/2")
    assert tuple(rows["elastic"][k] for k in load) == (None, None, None)     # one shape, no capacity
    assert "open_runs" not in rows["h-small"]           # not the fleet's strict count


def test_the_dispatch_hint_leaves_a_full_machine_out(monkeypatch):
    from core.run_protocol import child_cli, cli_commands
    rows = [{"name": "full", "status": "running", "carrier": "ec2", "load_runs": 2, "capacity": 2},
            {"name": "room", "status": "running", "carrier": "ssh", "load_runs": 1, "capacity": 2},
            {"name": "unknown", "status": "running", "carrier": "ec2", "load_runs": 5, "capacity": None},
            {"name": "elastic", "status": "ready", "carrier": "agentcore", "load_runs": None, "capacity": None}]
    monkeypatch.setattr(child_cli, "_http", lambda *a, **kw: {"hives": rows})
    assert cli_commands._running_hives() == ["room", "unknown", "elastic"]


def test_a_dispatch_is_no_longer_in_flight_once_its_row_is_written():
    d = so._Deadline(60)
    with so._Placed() as mark:
        d.placed = mark
        mark.at("h1")
        assert so.in_flight_at("h1") == 1
        d.row_written()                     # its run now counts as open in the log
        assert so.in_flight_at("h1") == 0
    assert so._IN_FLIGHT == {}


# ── (7) a Bot's home is not a run ────────────────────────────────────────────

def test_a_bot_home_check_ignores_capacity():
    from core.bots import runtime
    machine = Offer(SSH, "id-dev", "dev", TIER_WARM, open_runs=5, capacity=2, reaches_private=True,
                    always_on=True)
    got = runtime.check("auto", Needs(always_on=True), [machine], {"id-dev": 1})
    assert got.accepted and got.location_id == "id-dev"
