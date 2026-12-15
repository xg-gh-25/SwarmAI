"""Two SwarmAI Hosts on one AWS account and region share the one Elastic Workers runtime name
(docs/design/2026-12-15-elastic-runtime-host-owner.md). No network: the AgentCore control
client and every other boto3 client are the fakes of test_elastic_hive_provisioning.

Questions:
- does a second Host with an empty database leave the first Host's runtime (its tags, spec
  and existence) and the shared execution role alone, ending with a failed row that names
  the other Host's tag;
- does turning off without a recorded ARN never delete by the row tag alone;
- does a Host whose row was lost adopt its own runtime, and is a runtime with no Host tag
  (made before it) adopted as before and tagged as the adopting Host's;
- is a READY row whose runtime is gone not reported ready by the standby round, and repaired;
  is a runtime read that fails no reason to change the row;
- does the standby round tag a legacy runtime its ready row uses;
- does a Host whose row points at a deleted runtime, while the account's runtime is another
  Host's, end failed with a message saying so, deleting nothing;
- do update and turn-off leave a runtime another Host owns alone.
"""
from __future__ import annotations

import asyncio
import sqlite3
import uuid

import pytest

from hive import agentcore_provisioner as ep
from tests.test_elastic_hive_provisioning import (ACCOUNT, BUCKET, REGION, RUNTIME_ARN,  # noqa: F401
                                                  RUNTIME_ID, _err, _rows, world)

HOST_A, HOST_B = "aaaaaaaa", "bbbbbbbb"
#: what touches the shared execution role
ROLE_WRITES = ("create_role", "put_role_policy", "update_trust")


def _runtime(world, rid: str, tags: dict) -> None:
    world.control.runtimes[rid] = {"name": ep.RUNTIME_NAME, "status": "READY", "tags": dict(tags),
                                   "spec": {"agentRuntimeArtifact": {"containerConfiguration": {
                                       "containerUri": "public.ecr.aws/swarmai/swarmai-hive:2.5.5@x"}},
                                       "roleArn": "theirs"}}


def _first_hosts(world, rid: str = RUNTIME_ID) -> dict:
    """The account's runtime as Host A made it (its row is in A's database, not here)."""
    tags = {"swarmai:managed": "true", ep.HOST_TAG: HOST_A, ep.ROW_TAG: "row-of-host-a"}
    _runtime(world, rid, tags)
    return tags


def _role_writes(world) -> list:
    return [c for c in world.calls if c[0] in ROLE_WRITES]


def _insert_row(world, **cols) -> str:
    row = {"id": str(uuid.uuid4()), "name": "elastic", "hive_type": "shared", "account_ref": "acct1",
           "region": REGION, "instance_type": "agentcore", "status": "ready", "version": "2.5.5",
           "created_at": "t", "updated_at": "t", "carrier": "agentcore", "runtime_arn": None,
           "s3_bucket": BUCKET, "iam_role_name": f"SwarmAI-ElasticHive-{REGION}", **cols}
    with sqlite3.connect(world.db) as c:
        c.execute(f"INSERT INTO hive_instances ({', '.join(row)}) VALUES ({', '.join('?' for _ in row)})",
                  tuple(row.values()))
    return row["id"]


def test_a_second_host_with_an_empty_database_neither_retags_nor_deletes_the_first_hosts_runtime(world):
    world.host = HOST_B                                   # the probe: its own data dir, no row
    tags = _first_hosts(world)
    spec = dict(world.control.runtimes[RUNTIME_ID]["spec"])
    # the turn-on: refused before the role or the runtime is touched
    did = asyncio.run(world.elastic.reconcile())
    assert did.startswith("refused: ") and ep.OWNED_ELSEWHERE_NOTE in did
    (row,) = _rows(world.db)
    assert row["status"] == "failed" and row["runtime_arn"] is None
    assert ep.OWNED_ELSEWHERE_NOTE in row["error_message"] and f"{ep.HOST_TAG}={HOST_A}" in row["error_message"]
    # later rounds: the account's runtime is still the other Host's, so no repair is spent
    # on a turn-on that would be refused
    for _ in range(2):
        assert asyncio.run(world.elastic.reconcile()).startswith("failed: " + ep.OWNED_ELSEWHERE_NOTE)
    (again,) = _rows(world.db)
    assert again["id"] == row["id"] and again["status"] == "failed" and ep.OWNED_ELSEWHERE_NOTE in again["error_message"]
    assert world.control.deletes == [] and world.control.updates == [] and world.control.creates == []
    assert world.control.tag_writes == [] and _role_writes(world) == []
    assert world.control.runtimes[RUNTIME_ID]["tags"] == tags and world.control.runtimes[RUNTIME_ID]["spec"] == spec


def test_a_refused_host_turns_on_by_itself_once_the_other_runtime_is_gone(world):
    # a SwarmAI whose data directory was lost (a new id) meets its own old runtime: refused,
    # and the message says how out; once the runtime is deleted it turns on with no other step
    world.host = HOST_B
    _first_hosts(world)
    asyncio.run(world.elastic.reconcile())
    (row,) = _rows(world.db)
    assert "AgentCore console" in row["error_message"] and len(row["error_message"]) <= 300
    assert asyncio.run(world.elastic.reconcile()).startswith("failed: ")
    del world.control.runtimes[RUNTIME_ID]            # the person deletes it (or that SwarmAI turns off)
    assert asyncio.run(world.elastic.reconcile()) == "enabled again"
    (new,) = _rows(world.db)
    assert new["status"] == "ready" and world.control.runtimes[RUNTIME_ID]["tags"][ep.HOST_TAG] == HOST_B
    assert world.control.deletes == []


@pytest.mark.parametrize("owner", [HOST_A, None])     # another Host's; or made before Host tags
def test_turning_off_without_an_arn_never_deletes_by_the_row_tag_alone(world, owner):
    world.host = HOST_B
    row_id = _insert_row(world, status="failed", runtime_arn=None)
    # the row tag names this row (an older SwarmAI retagged it so), the Host tag does not
    _runtime(world, RUNTIME_ID, {"swarmai:managed": "true", ep.ROW_TAG: row_id,
                                 **({ep.HOST_TAG: owner} if owner else {})})
    asyncio.run(world.elastic.disable(row_id))
    assert world.control.deletes == [] and RUNTIME_ID in world.control.runtimes and _rows(world.db) == []


def test_a_host_whose_row_was_lost_adopts_its_own_runtime(world):
    world.host = HOST_A                                   # its database lost the row, not its data dir
    _first_hosts(world)
    row = asyncio.run(world.elastic.enable("acct1", REGION))
    assert world.control.creates == [] and len(world.control.updates) == 1
    assert row["status"] == "ready" and row["runtime_arn"] == RUNTIME_ARN
    tags = world.control.runtimes[RUNTIME_ID]["tags"]
    assert tags[ep.HOST_TAG] == HOST_A and tags[ep.ROW_TAG] == row["id"]


def test_a_legacy_runtime_with_no_host_tag_is_adopted_and_tagged(world, monkeypatch):
    _runtime(world, RUNTIME_ID, {"swarmai:managed": "true", ep.ROW_TAG: "a-lost-row"})
    seen = {}
    real_tag = world.control.tag_resource

    def tag_resource(resourceArn, tags):          # the ARN is on the row before any tag is written
        seen["arn_on_row"] = [r["runtime_arn"] for r in _rows(world.db)]
        return real_tag(resourceArn, tags)
    monkeypatch.setattr(world.control, "tag_resource", tag_resource)
    row = asyncio.run(world.elastic.enable("acct1", REGION))
    assert world.control.creates == [] and len(world.control.updates) == 1 and row["status"] == "ready"
    assert seen["arn_on_row"] == [RUNTIME_ARN]
    tags = world.control.runtimes[RUNTIME_ID]["tags"]
    assert tags[ep.HOST_TAG] == HOST_A and tags[ep.ROW_TAG] == row["id"]


def test_a_ready_row_whose_runtime_is_gone_is_not_reported_ready_and_is_repaired(world):
    assert asyncio.run(world.elastic.reconcile()) == "enabled"
    (old,) = _rows(world.db)
    del world.control.runtimes[RUNTIME_ID]                # deleted outside this SwarmAI
    did = asyncio.run(world.elastic.reconcile())
    assert did == "enabled again"
    (new,) = _rows(world.db)
    assert new["id"] != old["id"] and new["status"] == "ready" and new["runtime_arn"] == RUNTIME_ARN
    assert len(world.control.creates) == 2 and RUNTIME_ID in world.control.runtimes
    assert world.control.runtimes[RUNTIME_ID]["tags"][ep.HOST_TAG] == HOST_A
    assert asyncio.run(world.elastic.reconcile()) == "ready"


def test_a_ready_row_whose_runtime_is_gone_is_failed_when_its_repair_was_tried(world):
    assert asyncio.run(world.elastic.reconcile()) == "enabled"
    (row,) = _rows(world.db)
    ep._STANDBY_TRIED.add((f"repair:{row['account_ref']}", "2.5.5"))
    del world.control.runtimes[RUNTIME_ID]
    assert asyncio.run(world.elastic.reconcile()) == "repair tried"
    (row,) = _rows(world.db)          # what the hives list shows: failed, saying why
    assert row["status"] == "failed" and row["runtime_arn"] is None and row["error_message"] == ep.GONE_NOTE


def test_a_runtime_read_that_fails_leaves_a_ready_row_ready(world, monkeypatch):
    assert asyncio.run(world.elastic.reconcile()) == "enabled"

    def throttled(agentRuntimeId):
        raise _err("ThrottlingException")
    monkeypatch.setattr(world.control, "get_agent_runtime", throttled)
    assert asyncio.run(world.elastic.reconcile()) == "ready"
    (row,) = _rows(world.db)
    assert row["status"] == "ready" and row["runtime_arn"] == RUNTIME_ARN and len(world.control.creates) == 1


def test_a_ready_round_tags_a_legacy_runtime_with_this_host(world):
    assert asyncio.run(world.elastic.reconcile()) == "enabled"
    (row,) = _rows(world.db)
    del world.control.runtimes[RUNTIME_ID]["tags"][ep.HOST_TAG]     # as a SwarmAI before Host tags made it
    assert asyncio.run(world.elastic.reconcile()) == "ready"
    tags = world.control.runtimes[RUNTIME_ID]["tags"]
    assert tags[ep.HOST_TAG] == HOST_A and tags[ep.ROW_TAG] == row["id"]
    assert world.control.updates == [] and world.control.deletes == []


def test_a_gone_runtime_while_another_host_owns_the_account_runtime_fails_the_row_and_deletes_nothing(world):
    assert asyncio.run(world.elastic.reconcile()) == "enabled"       # Host A's runtime
    # Host B (an older SwarmAI) took it over and deleted it, then made its own
    del world.control.runtimes[RUNTIME_ID]
    other = "swarmai_elastic_hive-New222"
    tags = {"swarmai:managed": "true", ep.HOST_TAG: HOST_B, ep.ROW_TAG: "row-of-host-b"}
    _runtime(world, other, tags)
    spec = dict(world.control.runtimes[other]["spec"])
    (old,) = _rows(world.db)
    did = asyncio.run(world.elastic.reconcile())
    assert did.startswith("failed: ") and ep.OWNED_ELSEWHERE_NOTE in did
    (row,) = _rows(world.db)
    assert row["id"] == old["id"] and row["status"] == "failed" and row["runtime_arn"] is None
    assert ep.OWNED_ELSEWHERE_NOTE in row["error_message"] and f"{ep.HOST_TAG}={HOST_B}" in row["error_message"]
    assert asyncio.run(world.elastic.reconcile()).startswith("failed: ")
    assert world.control.deletes == [] and world.control.updates == [] and world.control.tag_writes == []
    assert world.control.runtimes[other]["tags"] == tags and world.control.runtimes[other]["spec"] == spec
    assert len(world.control.creates) == 1 and other in world.control.runtimes


def test_update_and_turn_off_leave_a_runtime_another_host_owns(world):
    assert asyncio.run(world.elastic.reconcile()) == "enabled"
    (row,) = _rows(world.db)
    world.control.runtimes[RUNTIME_ID]["tags"][ep.HOST_TAG] = HOST_B   # another Host owns it now
    role_writes = len(_role_writes(world))
    # the standby round: failed with why, no repair spent, nothing sent
    did = asyncio.run(world.elastic.reconcile())
    assert did.startswith("failed: ") and ep.OWNED_ELSEWHERE_NOTE in did
    assert _rows(world.db)[0]["status"] == "failed"
    assert asyncio.run(world.elastic.reconcile(retry=True)).startswith("failed: ")
    # an update asked for directly: refused before the role
    with pytest.raises(ep.ElasticOwnedElsewhere):
        asyncio.run(world.elastic.update(row["id"], "2.5.5"))
    (got,) = _rows(world.db)
    assert got["status"] == "failed" and ep.OWNED_ELSEWHERE_NOTE in got["error_message"]
    assert world.control.updates == [] and len(_role_writes(world)) == role_writes
    # turning off on this Host removes only this Host's row
    asyncio.run(world.elastic.disable(row["id"]))
    assert world.control.deletes == [] and RUNTIME_ID in world.control.runtimes and _rows(world.db) == []
    assert world.control.tag_writes == []


def test_a_turn_off_whose_owner_read_is_throttled_leaves_the_row(world, monkeypatch):
    assert asyncio.run(world.elastic.reconcile()) == "enabled"
    (row,) = _rows(world.db)

    def throttled(resourceArn):
        raise _err("ThrottlingException")
    monkeypatch.setattr(world.control, "list_tags_for_resource", throttled)
    with pytest.raises(ep.ElasticUnreachable):
        asyncio.run(world.elastic.disable(row["id"]))
    (got,) = _rows(world.db)        # nothing was asked to change: back to ready, saying why
    assert got["status"] == "ready" and "ThrottlingException" in got["error_message"]
    assert world.control.deletes == [] and RUNTIME_ID in world.control.runtimes


def test_the_standby_never_overwrites_a_turn_off_claimed_while_it_read(world, monkeypatch):
    assert asyncio.run(world.elastic.reconcile()) == "enabled"
    (row,) = _rows(world.db)

    def gone_after_a_claim(agentRuntimeId):     # the person turns it off while the round reads
        with sqlite3.connect(world.db) as c:
            c.execute("UPDATE hive_instances SET status = 'disabling' WHERE id = ?", (row["id"],))
        raise _err("ResourceNotFoundException")
    monkeypatch.setattr(world.control, "get_agent_runtime", gone_after_a_claim)
    assert asyncio.run(world.elastic.reconcile()) == "busy"
    (got,) = _rows(world.db)
    assert got["status"] == "disabling" and got["runtime_arn"] == RUNTIME_ARN and got["error_message"] is None


def test_a_host_id_that_cannot_be_read_is_never_replaced(tmp_path, monkeypatch):
    from pathlib import Path

    from hive import ssh_identity
    monkeypatch.setattr(ssh_identity, "_root", lambda: tmp_path)
    (tmp_path / "host-id").write_text("12345678")
    assert ssh_identity.host_id() == "12345678"
    real = Path.read_text

    def unreadable(self, *a, **k):
        if self.name == "host-id":
            raise PermissionError("denied")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", unreadable)
    with pytest.raises(PermissionError):
        ssh_identity.host_id()
    monkeypatch.setattr(Path, "read_text", real)
    assert (tmp_path / "host-id").read_text() == "12345678"


def test_a_turn_on_again_refused_as_owned_elsewhere_spends_no_repair(world, monkeypatch):
    world.host = HOST_B
    _first_hosts(world)
    asyncio.run(world.elastic.reconcile())              # refused: a failed row with no runtime

    async def unknown(self, row):                       # the account's runtime not read this round
        return "unknown", None
    monkeypatch.setattr(ep.ElasticHive, "_account_owner", unknown)
    assert asyncio.run(world.elastic.reconcile()).startswith("refused: " + ep.OWNED_ELSEWHERE_NOTE)
    assert ("repair:acct1", "2.5.5") not in ep._STANDBY_TRIED
    assert world.control.deletes == [] and world.control.updates == [] and world.control.tag_writes == []


def test_the_standby_never_takes_over_a_legacy_runtime_on_its_own(world):
    # a Host still on an older build uses it (no Host tag): an empty-database Host's own
    # rounds leave it alone; the person's switch turned on takes it over
    tags = {"swarmai:managed": "true", ep.ROW_TAG: "row-of-an-older-swarmai"}
    _runtime(world, RUNTIME_ID, tags)
    did = asyncio.run(world.elastic.reconcile())
    assert did.startswith("refused: " + ep.LEGACY_NOTE)
    assert asyncio.run(world.elastic.reconcile()).startswith("failed: " + ep.LEGACY_NOTE)
    assert asyncio.run(ep.run_standby_round(world.db)).startswith("failed: " + ep.LEGACY_NOTE)  # an agent's
    (row,) = _rows(world.db)
    assert row["status"] == "failed" and ep.LEGACY_NOTE in row["error_message"] and len(row["error_message"]) <= 300
    assert world.control.tag_writes == [] and world.control.updates == [] and world.control.deletes == []
    assert _role_writes(world) == [] and world.control.runtimes[RUNTIME_ID]["tags"] == tags
    assert asyncio.run(ep.run_standby_round(world.db, adopt_legacy=True)) == "enabled again"
    (new,) = _rows(world.db)
    assert new["status"] == "ready" and world.control.creates == [] and len(world.control.updates) == 1
    assert world.control.runtimes[RUNTIME_ID]["tags"][ep.HOST_TAG] == HOST_A


def _legacy(world) -> dict:
    tags = {"swarmai:managed": "true", ep.ROW_TAG: "row-of-an-older-swarmai"}
    _runtime(world, RUNTIME_ID, tags)
    return tags


def test_a_take_over_granted_while_a_change_runs_is_used_by_the_next_round(world):
    _legacy(world)
    assert asyncio.run(world.elastic.reconcile()).startswith("refused: " + ep.LEGACY_NOTE)
    (row,) = _rows(world.db)
    ep._WORKING.add(row["id"])          # the person's turn-off a moment before is still running
    assert asyncio.run(ep.run_standby_round(world.db, adopt_legacy=True)) == "busy"
    ep._WORKING.discard(row["id"])
    assert asyncio.run(world.elastic.reconcile()) == "enabled again"     # the standby's own round
    assert world.control.runtimes[RUNTIME_ID]["tags"][ep.HOST_TAG] == HOST_A
    assert not ep._take_over_granted()                                 # used up


def test_a_turn_off_withdraws_the_take_over(world):
    ep.grant_take_over()
    assert ep._take_over_granted()
    ep.set_standby(False)
    assert not ep._take_over_granted()


def _settle_tasks():
    async def go():
        for _ in range(300):
            await asyncio.sleep(0.01)
            if not ep._WORKING:
                return
    return go()


def test_the_persons_turn_on_route_takes_over_a_legacy_runtime(world):
    from routers import hive as hive_router
    _legacy(world)
    hive_router._elastic = world.elastic

    async def go():
        await hive_router.elastic_enable(None)
        await _settle_tasks()
    asyncio.run(go())
    (row,) = _rows(world.db)
    assert row["status"] == "ready" and world.control.creates == []
    assert world.control.runtimes[RUNTIME_ID]["tags"][ep.HOST_TAG] == HOST_A


@pytest.mark.parametrize("was_on", [False, True])
def test_only_the_switch_turned_on_is_a_take_over(world, monkeypatch, was_on):
    from routers import hive as hive_router
    seen = []

    async def round_(db_path, adopt_legacy=False):
        seen.append(adopt_legacy)
        return "enabled"
    monkeypatch.setattr(ep, "run_standby_round", round_)
    world.config[ep.STANDBY_SETTING] = was_on     # on already: choosing an account is no take-over

    async def go():
        await hive_router.elastic_standby(hive_router.ElasticStandby(on=True))
        await asyncio.sleep(0.01)
    asyncio.run(go())
    assert seen == [not was_on]


def test_an_agents_round_is_never_a_take_over(world, monkeypatch):
    from routers import swarm_out as so_router
    seen = []

    async def round_(db_path, adopt_legacy=False):
        seen.append(adopt_legacy)
        return "enabled"
    monkeypatch.setattr(ep, "run_standby_round", round_)

    async def go():
        await so_router.elastic_standby_round()
        await asyncio.sleep(0.01)
    asyncio.run(go())
    assert seen == [False]


def test_a_take_over_holds_only_while_its_account_is_chosen(world):
    world.config[ep.ACCOUNT_SETTING] = "acct1"
    ep.grant_take_over()
    ep.set_chosen_account("acct1")                # the same account sent again: still granted
    assert ep._take_over_granted()
    ep.set_chosen_account("acct2")                # another account: not for this one
    assert not ep._take_over_granted()
    ep.set_chosen_account("acct1")                # back to the account it was given for
    assert ep._take_over_granted()


def test_another_account_chosen_during_a_round_is_never_taken_over(world, monkeypatch):
    _legacy(world)
    ep.grant_take_over()                          # the person's switch, for the account chosen then
    real = ep.ElasticHive.claim

    async def claim(self, *a, **k):               # the person chooses another account meanwhile
        ep.set_chosen_account("acct2")
        return await real(self, *a, **k)
    monkeypatch.setattr(ep.ElasticHive, "claim", claim)
    assert asyncio.run(world.elastic.reconcile()).startswith("refused: " + ep.LEGACY_NOTE)
    assert world.control.tag_writes == [] and world.control.updates == []
