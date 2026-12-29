"""The SwarmAI account's resident Hives (hive/fleet.py, routers aws_account /hives and
/hive-fleet, hive /replace; design 2026-10-31-swarmai-aws-account §7.3 without its desired
count).

Questions answered:
1. "Add" creates exactly one Hive per click: a repeated, concurrent or retried request of
   the same click (its request id, kept on the row: also after a restart, and the
   database refuses a second row with it) creates nothing more; never above 8, counting
   Hives kept in another account; a refused or failed add changes no default; only the
   person may add, and never on a Hive. Migration v35 adds the column to a v34 store.
2. status has no target count: no shortfall, surplus or "later" for any number of Hives,
   whatever an older version left in ``hive_fleet``; PUT /hive-fleet writes only the
   defaults for new Hives and refuses a count.
3. without Elastic Workers on standby the last Hive can only be replaced; a replacement counts as one Hive, the old one is
   deleted once the new one runs, and kept when the new one fails.
4. reconcile: an instance EC2 no longer has is marked on its own row (it stops counting,
   the reason says it was deleted outside SwarmAI) and nothing is created to make up for
   it; a failed lookup changes nothing.
5. provisioner: every resource is tagged swarmai:managed in its create call, and a role
   gets the SwarmAI boundary when the account has it.
"""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import aiosqlite
import pytest
from httpx import ASGITransport, AsyncClient

from hive import accounts as ha
from hive import fleet

ACCT = "111111111111"
MODE = {"account_id": ACCT, "region": "us-east-1"}


@pytest.fixture(autouse=True)
async def _no_real_deploys(monkeypatch):
    from routers import hive as hive_router
    prov = MagicMock()
    prov.deploy = AsyncMock(return_value=None)
    # like the real cleanup: the row is 'deleting', then 'deleted', before the route
    # deletes it (a mock that leaves the status alone hid a delete that lowered nothing)
    prov.cleanup = AsyncMock(side_effect=_mark_deleted)
    monkeypatch.setattr(hive_router, "_provisioner", prov)
    monkeypatch.setattr(ha, "swarmai_account", lambda: dict(MODE))
    fleet._save_config({})          # the config manager outlives a test: start clean
    yield prov
    fleet._save_config({})
    tasks = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()
             and t.get_name().startswith("hive-deploy-")]
    if tasks:
        await asyncio.gather(*tasks)


@pytest.fixture
async def client():
    from core import caller_identity
    from main import app
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test",
                           headers={caller_identity.HEADER: caller_identity.start_person()}) as c:
        yield c


def _db():
    from database import db
    return db.db_path


async def _mark_deleted(instance_id, *_a, **_k):
    """What ``HiveProvisioner.cleanup`` writes to the row once AWS is cleaned up."""
    async with aiosqlite.connect(str(_db())) as c:
        await c.execute("UPDATE hive_instances SET status = 'deleted' WHERE id = ?",
                        (instance_id,))
        await c.commit()


async def _seed(n, *, status="running", ec2="i-x", ref="swarmai", prefix="s"):
    await ha.ensure_swarmai_row(_db())
    ids = []
    async with aiosqlite.connect(str(_db())) as c:
        for i in range(n):
            iid = f"{prefix}-{status}-{i}"
            await c.execute(
                "INSERT INTO hive_instances (id, name, account_ref, region, instance_type, status, "
                "ec2_instance_id, created_at, updated_at) VALUES (?, ?, ?, 'us-east-1', "
                "'m7g.xlarge', ?, ?, 't', 't')", (iid, iid, ref, status, f"{ec2}{i}" if ec2 else None))
            ids.append(iid)
        await c.commit()
    return ids


async def _rows(where="1=1"):
    async with aiosqlite.connect(str(_db())) as c:
        return [r[0] for r in await (await c.execute(f"SELECT id FROM hive_instances WHERE {where}")).fetchall()]


def _add(client, request_id, **defaults):
    return client.post("/api/aws-account/hives", json={"request_id": request_id, **defaults})


@pytest.mark.asyncio
async def test_add_creates_exactly_one_per_click(client, _no_real_deploys):
    await _seed(1)
    r = await _add(client, "click-0001")
    assert r.status_code == 200 and r.json()["hive"]["state"] == "available"
    (created,) = await _rows("status = 'pending'")
    assert r.json()["created"] == created and _no_real_deploys.deploy.await_count == 1
    again = await _add(client, "click-0001")                     # the same click, repeated
    assert again.status_code == 200 and again.json()["created"] == created
    assert await _rows("status = 'pending'") == [created]
    assert _no_real_deploys.deploy.await_count == 1
    assert (await _add(client, "click-0002")).status_code == 200  # a second click: one more
    assert len(await _rows("status = 'pending'")) == 2


@pytest.mark.asyncio
async def test_concurrent_requests_of_one_click_create_one(client, monkeypatch):
    await _seed(1)
    real = ha.counted

    async def slow(conn, **kw):
        n = await real(conn, **kw)
        await asyncio.sleep(0.05)
        return n
    import hive.accounts as mod
    monkeypatch.setattr(mod, "counted", slow)
    rs = await asyncio.gather(*(_add(client, "click-same") for _ in range(4)))
    assert {r.status_code for r in rs} == {200}
    assert len(await _rows("status = 'pending'")) == 1
    assert len({r.json()["created"] for r in rs}) == 1
    # three different clicks at the same time: three, each counted under the lock
    await asyncio.gather(*(_add(client, f"click-{i}-abcd") for i in range(3)))
    assert len(await _rows("status = 'pending'")) == 4


@pytest.mark.asyncio
async def test_a_retry_after_a_restart_returns_the_same_hive(client, _no_real_deploys):
    """Nothing about the click is kept in the process: the row is the record, so a request
    retried after the backend restarted (its answer lost) finds the Hive it created."""
    first = (await _add(client, "click-restart")).json()["created"]
    import importlib
    importlib.reload(fleet)                                       # a fresh process's module state
    again = await _add(client, "click-restart")
    assert again.status_code == 200 and again.json()["created"] == first
    assert await _rows("status = 'pending'") == [first] and _no_real_deploys.deploy.await_count == 1
    async with aiosqlite.connect(str(_db())) as c:                # and the store refuses a second row
        with pytest.raises(aiosqlite.IntegrityError):
            await c.execute("INSERT INTO hive_instances (id, name, account_ref, status, request_id, "
                            "created_at, updated_at) VALUES ('x2', 'x2', 'swarmai', 'pending', "
                            "'click-restart', 't', 't')")


@pytest.mark.asyncio
async def test_a_click_whose_hive_failed_builds_one_again(client, _no_real_deploys):
    """The click asked for a Hive that counts: when the one it made failed (no instance,
    so it no longer counts), the same click builds one again instead of answering with the
    failed one; the failed row stays for its own Retry or Delete."""
    failed = (await _add(client, "click-failed")).json()["created"]
    async with aiosqlite.connect(str(_db())) as c:
        await c.execute("UPDATE hive_instances SET status = 'error' WHERE id = ?", (failed,))
        await c.commit()
    r = await _add(client, "click-failed", instance_type="t4g.large")
    assert r.status_code == 200 and r.json()["created"] != failed
    assert await _rows("status = 'pending'") == [r.json()["created"]]
    assert sorted(await _rows()) == sorted([failed, r.json()["created"]])
    assert fleet.get_config()["instance_type"] == "t4g.large"
    async with aiosqlite.connect(str(_db())) as c:
        ids = dict(await (await c.execute("SELECT id, request_id FROM hive_instances")).fetchall())
    assert ids == {failed: None, r.json()["created"]: "click-failed"}
    assert _no_real_deploys.deploy.await_count == 2


@pytest.mark.asyncio
async def test_a_failed_click_refused_at_eight_keeps_its_id(client, _no_real_deploys):
    failed = (await _add(client, "click-full8")).json()["created"]
    async with aiosqlite.connect(str(_db())) as c:
        await c.execute("UPDATE hive_instances SET status = 'error' WHERE id = ?", (failed,))
        await c.commit()
    await _seed(8, prefix="full")
    r = await _add(client, "click-full8")
    assert r.status_code == 409 and "At most 8 Hives" in r.json()["detail"]
    async with aiosqlite.connect(str(_db())) as c:
        rows = await (await c.execute("SELECT id, request_id FROM hive_instances "
                                      "WHERE request_id IS NOT NULL OR status = 'pending'")).fetchall()
    assert rows == [(failed, "click-full8")]                       # nothing created, id kept
    assert _no_real_deploys.deploy.await_count == 1


@pytest.mark.asyncio
async def test_a_failed_commit_saves_no_default(client, monkeypatch, _no_real_deploys):
    fleet._save_config({"instance_type": "m7g.xlarge"})
    real = fleet._connect

    async def failing(db_path):
        conn = await real(db_path)

        async def commit():
            raise RuntimeError("disk full")
        conn.commit = commit
        return conn
    monkeypatch.setattr(fleet, "_connect", failing)
    with pytest.raises(RuntimeError):
        await fleet.add_one(_db(), start_deploy=lambda iid: None, request_id="click-commit",
                            defaults={"instance_type": "t4g.large", "region": "eu-west-1"})
    assert fleet.get_config() == {"instance_type": "m7g.xlarge"}
    assert await _rows("status = 'pending'") == []


@pytest.mark.asyncio
async def test_a_hive_cannot_add_hives(client, monkeypatch, _no_real_deploys):
    from core import aws_account
    monkeypatch.setattr(aws_account, "is_hive_mode", lambda: True)
    r = await _add(client, "click-on-hive")
    assert r.status_code == 403
    assert await _rows("status = 'pending'") == [] and _no_real_deploys.deploy.await_count == 0


def test_migration_v35_adds_the_request_id(tmp_path):
    import sqlite3

    from tests.test_carriers_agentcore import _make_db
    from database.sqlite import CURRENT_SCHEMA_VERSION
    path = tmp_path / "m.db"
    _make_db(path)
    with sqlite3.connect(path) as c:
        assert "request_id" in {r[1] for r in c.execute("PRAGMA table_info(hive_instances)")}
        c.execute("INSERT INTO hive_accounts (id, account_id, created_at) VALUES ('a', '1', 'now')")
        c.execute("INSERT INTO hive_instances (id, name, account_ref, created_at, updated_at) "
                  "VALUES ('i', 'n', 'a', 'now', 'now')")
        c.execute("DROP INDEX idx_hive_instances_request_id")       # a v34 store: no index yet
        c.execute("PRAGMA user_version = 34")
    _make_db(path)
    with sqlite3.connect(path) as c:
        assert c.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION >= 35
        assert c.execute("SELECT id, request_id FROM hive_instances").fetchall() == [("i", None)]
        assert "idx_hive_instances_request_id" in {r[1] for r in c.execute("PRAGMA index_list(hive_instances)")}


@pytest.mark.asyncio
async def test_never_above_eight(client):
    await _seed(7)
    assert (await _add(client, "click-eight")).status_code == 200
    r = await _add(client, "click-nine")
    assert r.status_code == 409 and "At most 8 Hives" in r.json()["detail"]
    assert len(await _rows("status = 'pending'")) == 1


@pytest.mark.asyncio
async def test_hives_of_another_account_count_toward_eight(client):
    await _seed(6, ref="kept-old", prefix="k")                   # kept from the previous account
    await _seed(1)
    assert (await _add(client, "click-seven")).status_code == 200
    assert (await _add(client, "click-eight")).status_code == 409   # 6 + 2 is 8
    assert len(await _rows("status = 'pending'")) == 1


@pytest.mark.asyncio
async def test_a_request_without_a_well_formed_click_id_is_refused(client):
    assert (await client.post("/api/aws-account/hives", json={})).status_code == 400   # the app answers a bad body with 400
    assert (await _add(client, "x")).status_code == 409
    assert await _rows("status = 'pending'") == []


@pytest.mark.asyncio
async def test_the_route_is_the_persons(client, _no_real_deploys):
    """Adding a Hive is the person's consent: an agent's or a job's key is refused."""
    from core import caller_identity
    await _seed(1)
    for key in (caller_identity.agent_key("sess-fleet"), caller_identity.issue_job("job-fleet")):
        r = await client.post("/api/aws-account/hives", json={"request_id": "click-agent"},
                              headers={caller_identity.HEADER: key})
        assert r.status_code == 403
    assert len(await _rows("status = 'pending'")) == 0
    assert _no_real_deploys.deploy.await_count == 0


_NO_TARGET = ("short", "over", "desired", "dismissed")


@pytest.mark.asyncio
@pytest.mark.parametrize("standby", [False, True])
async def test_status_has_no_target_count(client, monkeypatch, standby):
    from core import aws_account
    from hive import agentcore_provisioner as ep
    monkeypatch.setattr(ep, "standby_on", lambda: standby)
    st = await fleet.status(_db())
    assert st["state"] == "available" and st["counted"] == 0
    assert not set(_NO_TARGET) & set(st)
    assert len(await _rows()) == 0                                  # nothing created for them
    # what an older version left (a count of 3, "later" not chosen) is not read
    aws_account._cfg().update({"hive_fleet": {"desired_count": 3, "dismissed": False}})
    await _seed(1)
    st = await fleet.status(_db())
    assert (st["state"], st["counted"], st["monthly_usd"]) == ("available", 1, 119)
    assert not set(_NO_TARGET) & set(st)
    await _seed(4, prefix="m")
    await _seed(1, status="error", ec2=None, prefix="f")           # a failed create: not counted
    st = await fleet.status(_db())
    assert st["state"] == "available" and st["counted"] == 5 and not set(_NO_TARGET) & set(st)
    assert len(st["hives"]) == 5 and all(h["status"] == "running" for h in st["hives"])
    # what is missing for creating one is said (where the person adds), never as a shortfall
    monkeypatch.setattr(aws_account, "get_record", lambda: {"capabilities": {
        "hive": {"status": "missing", "detail": "missing ec2:RunInstances"}}})
    st = await fleet.status(_db())
    assert st["state"] == "available" and st["capability"]["status"] == "missing"
    monkeypatch.setattr(ha, "swarmai_account", lambda: None)
    assert (await fleet.status(_db()))["state"] == "unavailable"


@pytest.mark.asyncio
async def test_the_fleet_route_writes_only_the_defaults(client, _no_real_deploys):
    await _seed(1)
    r = await client.put("/api/aws-account/hive-fleet", json={"instance_type": "t4g.large"})
    assert r.status_code == 200 and r.json()["hive"]["instance_type"] == "t4g.large"
    assert await _rows("status = 'pending'") == [] and _no_real_deploys.deploy.await_count == 0
    for stale in ({"desired_count": 3}, {"dismissed": True}):    # an old client's count or "later"
        assert (await client.put("/api/aws-account/hive-fleet", json=stale)).status_code == 400
    assert fleet.get_config() == {"instance_type": "t4g.large"}
    assert await _rows("status = 'pending'") == []


@pytest.mark.asyncio
async def test_the_last_hive_is_replaced_never_deleted(client, _no_real_deploys, monkeypatch):
    # without Elastic Workers on standby (with it, the last one may go: test_swarm_out_single_entry)
    from hive import agentcore_provisioner as ep
    monkeypatch.setattr(ep, "standby_on", lambda: False)
    (only,) = await _seed(1)
    r = await client.delete(f"/api/hive/instances/{only}")
    assert r.status_code == 409 and "nothing would be left" in r.json()["detail"]
    r = await client.post(f"/api/hive/instances/{only}/replace")
    assert r.status_code == 200
    new = r.json()["new"]
    assert (await fleet.status(_db()))["counted"] == 1             # a pair counts as one
    assert len(await _rows()) == 2
    # the new one runs: reconcile deletes the old one
    async with aiosqlite.connect(str(_db())) as c:
        await c.execute("UPDATE hive_instances SET status='running', ec2_instance_id='i-new' WHERE id=?", (new,))
        await c.commit()
    cleaned = []

    async def cleanup(iid):
        cleaned.append(iid)
    monkeypatch.setattr(fleet, "_ec2_states", lambda session, region, ids: {i: "running" for i in ids})
    out = await fleet.reconcile(_db(), cleanup=cleanup)
    assert out["replaced"] == [only] and cleaned == [only]
    assert fleet.get_config().get("replacing") == {}


@pytest.mark.asyncio
async def test_a_replaced_hive_still_being_built_is_deleted_by_a_later_round(client, _no_real_deploys, monkeypatch):
    """The replacement's pair is forgotten before the old Hive is deleted: a deletion put off
    because the old one's own deploy still runs would otherwise never come again."""
    from routers import hive as hive_router
    (old,) = await _seed(1)
    new = (await client.post(f"/api/hive/instances/{old}/replace")).json()["new"]
    async with aiosqlite.connect(str(_db())) as c:
        await c.execute("UPDATE hive_instances SET status='running', ec2_instance_id=id")
        await c.commit()
    monkeypatch.setattr(fleet, "_ec2_states", lambda session, region, ids: {i: "running" for i in ids})
    provisioner = MagicMock(cleanup=AsyncMock())
    monkeypatch.setattr(hive_router, "_get_provisioner", lambda: provisioner)
    finish = asyncio.Event()
    deploy = hive_router._keep(asyncio.create_task(finish.wait(), name=f"hive-deploy-{old[:8]}"))
    out = await fleet.reconcile(_db(), cleanup=hive_router.delete_row)
    assert out["replaced"] == [] and fleet.get_config()["replacing"] == {new: old}
    provisioner.cleanup.assert_not_awaited()
    finish.set()
    await deploy
    await asyncio.sleep(0)
    out = await fleet.reconcile(_db(), cleanup=hive_router.delete_row)
    assert out["replaced"] == [old] and fleet.get_config()["replacing"] == {}
    assert await _rows() == [new]


@pytest.mark.asyncio
async def test_a_replacement_keeps_the_custom_image(client):
    (only,) = await _seed(1)
    async with aiosqlite.connect(str(_db())) as c:
        await c.execute("UPDATE hive_instances SET custom_ami_id = 'ami-0123456789abcdef0'")
        await c.commit()
    new = (await client.post(f"/api/hive/instances/{only}/replace")).json()["new"]
    assert set(await _rows("custom_ami_id = 'ami-0123456789abcdef0'")) == {only, new}


@pytest.mark.asyncio
async def test_a_failed_replacement_keeps_the_old_hive(client, monkeypatch):
    (only,) = await _seed(1)
    new = (await client.post(f"/api/hive/instances/{only}/replace")).json()["new"]
    async with aiosqlite.connect(str(_db())) as c:
        await c.execute("UPDATE hive_instances SET status='error' WHERE id=?", (new,))
        await c.commit()
    monkeypatch.setattr(fleet, "_ec2_states", lambda session, region, ids: {i: "running" for i in ids})
    cleaned = []

    async def cleanup(iid):
        cleaned.append(iid)
    out = await fleet.reconcile(_db(), cleanup=cleanup)
    assert out["replaced"] == [] and cleaned == []
    assert fleet.get_config().get("replacing") == {}


@pytest.mark.asyncio
async def test_reconcile_follows_ec2_and_creates_nothing(client, monkeypatch):
    ids = await _seed(3)
    monkeypatch.setattr(ha, "session_for", lambda row, region, purpose: "S")
    monkeypatch.setattr(fleet, "_ec2_states", lambda session, region, eids: {
        eids[0]: "gone", eids[1]: "terminated", eids[2]: "running"})
    out = await fleet.reconcile(_db(), cleanup=AsyncMock())
    assert sorted(out["gone"]) == sorted(ids[:2])
    st = await fleet.status(_db())
    assert st["counted"] == 1 and len(await _rows("status = 'pending'")) == 0
    assert not set(_NO_TARGET) & set(st)                         # no fleet-level total
    # each one is said on its own row: why, and that Retry rebuilds it, Delete removes it
    async with aiosqlite.connect(str(_db())) as c:
        rows = await (await c.execute("SELECT status, ec2_instance_id, error_message FROM hive_instances "
                                      "WHERE id IN (?, ?)", tuple(ids[:2]))).fetchall()
    for status_, ec2_id, why in rows:
        assert (status_, ec2_id) == ("error", None)
        assert "deleted outside SwarmAI" in why and "Retry" in why and "Delete" in why
    # a lookup that fails: everything stays as it is
    ids2 = await _seed(1, prefix="z")

    def boom(*a):
        raise RuntimeError("offline")
    monkeypatch.setattr(fleet, "_ec2_states", boom)
    assert (await fleet.reconcile(_db(), cleanup=AsyncMock()))["gone"] == []
    assert ids2[0] in await _rows("status = 'running'")


@pytest.mark.asyncio
@pytest.mark.parametrize("state, status", [("running", "running"), ("stopping", "stopped"), ("stopped", "stopped"),
                                           ("pending", "error")])
async def test_a_failed_stop_becomes_what_ec2_says_once(client, monkeypatch, state, status):
    """A Hive an earlier stop marked broken (this computer's sign-in had lapsed: nothing was
    sent) is running all along, and only a running Hive is stopped when idle."""
    monkeypatch.setattr(fleet, "_SETTLED", set())
    (stuck, other) = await _seed(2, status="error")
    monkeypatch.setattr(ha, "session_for", lambda row, region, purpose: "S")
    monkeypatch.setattr(fleet, "_ec2_states", lambda session, region, ids: {i: state for i in ids})

    async def say(iid, message):
        async with aiosqlite.connect(str(_db())) as c:
            await c.execute("UPDATE hive_instances SET status = 'error', error_message = ? WHERE id = ?", (message, iid))
            await c.commit()

    async def read(iid):
        async with aiosqlite.connect(str(_db())) as c:
            return await (await c.execute("SELECT status, error_message FROM hive_instances WHERE id = ?", (iid,))).fetchone()
    await say(stuck, "Stop failed: the sign-in has expired")
    await say(other, "Failed to become healthy after start")
    await fleet.reconcile(_db(), cleanup=AsyncMock())
    assert await read(stuck) == ((status, None) if status != "error" else ("error", "Stop failed: the sign-in has expired"))
    assert (await read(other))[0] == "error", "another failure is not a failed stop"
    if status != "error":                                 # a stop AWS keeps refusing stays said
        await say(stuck, "Stop failed: not allowed")
        await fleet.reconcile(_db(), cleanup=AsyncMock())
        assert await read(stuck) == ("error", "Stop failed: not allowed")


def _prov_session(captured, *, boundary):
    class C:
        def __getattr__(self, name):
            def call(**kw):
                captured.setdefault(name, []).append(kw)
                if name == "get_policy" and not boundary:
                    raise RuntimeError("NoSuchEntity")
                if name == "get_caller_identity":
                    return {"Account": ACCT}
                if name == "create_role":
                    return {"Role": {"Arn": "arn:aws:iam::1:role/SwarmAI-Hive-x"}}
                if name == "create_security_group":
                    return {"GroupId": "sg-1"}
                if name == "describe_vpcs":
                    return {"Vpcs": [{"VpcId": "vpc-1"}]}
                if name == "describe_managed_prefix_lists":
                    return {"PrefixLists": [{"PrefixListId": "pl-1"}]}
                if name == "allocate_address":
                    return {"AllocationId": "a", "PublicIp": "1.2.3.4"}
                return {}
            return call
    s = MagicMock()
    s.client = lambda *a, **k: C()
    return s


@pytest.mark.asyncio
@pytest.mark.parametrize("boundary", [True, False])
async def test_everything_is_tagged_while_created(tmp_path, boundary):
    from hive.provisioner import HiveProvisioner
    p = HiveProvisioner(tmp_path / "x.db")
    cap: dict = {}
    sess = _prov_session(cap, boundary=boundary)
    await p._create_iam_role(sess, "x")
    role = cap["create_role"][0]
    assert {"Key": "swarmai:managed", "Value": "true"} in role["Tags"]
    assert ("PermissionsBoundary" in role) is boundary
    await p._create_security_group(sess, "x", "us-east-1")
    sg = cap["create_security_group"][0]
    assert {"Key": "swarmai:managed", "Value": "true"} in sg["TagSpecifications"][0]["Tags"]
    assert "create_tags" not in cap                               # never tagged afterwards
    await p._allocate_elastic_ip(sess, "i-1", "x", "us-east-1")
    eip = cap["allocate_address"][0]
    assert {"Key": "swarmai:managed", "Value": "true"} in eip["TagSpecifications"][0]["Tags"]


@pytest.mark.asyncio
async def test_a_refused_add_changes_no_default(client):
    await _seed(8, prefix="full")
    fleet._save_config({"instance_type": "m7g.xlarge", "region": "us-east-1"})
    r = await _add(client, "click-full", instance_type="t4g.large", region="eu-west-1")
    assert r.status_code == 409
    assert fleet.get_config() == {"instance_type": "m7g.xlarge", "region": "us-east-1"}


@pytest.mark.asyncio
async def test_an_accepted_add_uses_and_saves_its_defaults(client):
    r = await _add(client, "click-dflt", instance_type="t4g.large", region="eu-west-1")
    assert r.status_code == 200
    assert {k: fleet.get_config()[k] for k in ("instance_type", "region")} == {
        "instance_type": "t4g.large", "region": "eu-west-1"}
    async with aiosqlite.connect(str(_db())) as c:
        row = await (await c.execute("SELECT instance_type, region, status FROM hive_instances "
                                     "WHERE id = ?", (r.json()["created"],))).fetchone()
    assert tuple(row) == ("t4g.large", "eu-west-1", "pending")


@pytest.mark.asyncio
async def test_a_replacement_written_meanwhile_is_never_lost(client, monkeypatch):
    await _seed(1)
    monkeypatch.setattr(ha, "fleet_lock", asyncio.Lock())         # this test's own event loop
    async with ha.fleet_lock:                                     # add_one waits here...
        task = asyncio.create_task(fleet.add_one(_db(), start_deploy=lambda iid: None,
                                                 request_id="click-meanwhile",
                                                 defaults={"instance_type": "t4g.large"}))
        await asyncio.sleep(0.05)
        fleet._save_config({**fleet.get_config(), "replacing": {"new": "old"}})   # ...replace() ran
    await task
    assert fleet.get_config()["replacing"] == {"new": "old"}


@pytest.mark.asyncio
async def test_reconcile_settles_only_its_pairs(client, monkeypatch):
    (a, b) = await _seed(2)
    (new_a,) = await _seed(1, status="running", ec2="i-na", prefix="na")
    (new_b,) = await _seed(1, status="pending", ec2=None, prefix="nb")
    fleet._save_config({"replacing": {new_a: a, new_b: b}})
    monkeypatch.setattr(fleet, "_ec2_states", lambda session, region, ids: {i: "running" for i in ids})
    out = await fleet.reconcile(_db(), cleanup=AsyncMock())
    assert out["replaced"] == [a]
    assert fleet.get_config()["replacing"] == {new_b: b}          # still building: kept


@pytest.mark.asyncio
async def test_a_hive_relaunched_meanwhile_is_not_marked_gone(client, monkeypatch):
    (iid,) = await _seed(1, status="error", ec2="i-old")
    monkeypatch.setattr(ha, "session_for", lambda row, region, purpose: "S")

    def states(session, region, ids):
        import sqlite3
        with sqlite3.connect(str(_db())) as c:                    # a retry launched a new one
            c.execute("UPDATE hive_instances SET ec2_instance_id='i-new', status='running' WHERE id=?", (iid,))
        return {i: "terminated" for i in ids}
    monkeypatch.setattr(fleet, "_ec2_states", states)
    assert (await fleet.reconcile(_db(), cleanup=AsyncMock()))["gone"] == []
    async with aiosqlite.connect(str(_db())) as c:
        row = await (await c.execute("SELECT status, ec2_instance_id FROM hive_instances WHERE id=?", (iid,))).fetchone()
    assert tuple(row) == ("running", "i-new")


@pytest.mark.asyncio
async def test_the_launch_tags_everything_it_creates(tmp_path):
    """The template allows RunInstances only when every created resource is tagged."""
    from hive.provisioner import HiveProvisioner
    p = HiveProvisioner(tmp_path / "x.db")
    sess, ec2 = MagicMock(), MagicMock()
    sess.client.return_value = ec2
    ec2.run_instances.return_value = {"Instances": [{"InstanceId": "i-new"}]}
    await p._launch_ec2(sess, "x", "arn:profile", "sg-1", "#!/bin/bash", "m7g.xlarge",
                        "us-east-1", "2.0.1", custom_ami_id="ami-0868a14e13f356561")
    specs = ec2.run_instances.call_args[1]["TagSpecifications"]
    assert {s["ResourceType"] for s in specs} == {"instance", "volume", "network-interface"}
    assert all({"Key": "swarmai:managed", "Value": "true"} in s["Tags"] for s in specs)
