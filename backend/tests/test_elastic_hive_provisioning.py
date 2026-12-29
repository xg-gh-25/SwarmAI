"""The elastic Hive's provisioning (design docs/design/2026-11-20-swarm-out-multi-carrier.md
§6.8; requirements R6.1-R6.3 of run_fd94fed6). No network: boto3 clients are fakes.

Questions:
- do CreateAgentRuntime and UpdateAgentRuntime both carry the size (minimumMemoryInMiB
  8192), platform V2, network PUBLIC, protocol HTTP, ports 8080/8081 and the lifecycle, and
  is that request one this SDK's model accepts;
- is turning on refused, with nothing created, when no image is configured, the image is
  not one this account can pull, or the SDK cannot carry the size;
- is the image a public ECR one used as it is (no ECR permission on the role), a private
  one only this account's in this region (the role pulls exactly that repository);
- does the role trust only AgentCore for this account's runtimes in this region;
- is a runtime of the same name reused, a not-yet-assumable new role waited for, and does
  turning off delete the runtime and the row but not the bucket;
- does the elastic row stay out of MAX_HIVES, the EC2 Hive list and the EC2 delete;
- does the carrier registry offer the elastic Hive.
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path

import pytest
from botocore.exceptions import ClientError

from core.carriers import agentcore as ac
from hive import accounts as hive_accounts
from hive import agentcore_provisioner as ep

ACCOUNT = "123456789012"
REGION = "us-east-1"
PUBLIC_IMAGE = "public.ecr.aws/swarmai/swarmai-hive"
#: what the fixture replaces: the Host's tag made of its version and build (core/build_identity)
_REAL_EP_HOST, _REAL_AC_HOST = ep._host_version, ac._host_version
#: what the fixture replaces: the image setting read from the config
_REAL_CONFIGURED = ep.configured_image
PRIVATE_IMAGE = f"{ACCOUNT}.dkr.ecr.{REGION}.amazonaws.com/swarmai-hive"
RUNTIME_ID = "swarmai_elastic_hive-AbC123"
RUNTIME_ARN = f"arn:aws:bedrock-agentcore:{REGION}:{ACCOUNT}:runtime/{RUNTIME_ID}"
BUCKET = f"swarmai-hive-{ACCOUNT}-{REGION}"


def _err(code, msg=None, op="Op"):
    return ClientError({"Error": {"Code": code, "Message": msg or code}}, op)


class FakeSts:
    def get_caller_identity(self):
        return {"Account": ACCOUNT}


class FakeIam:
    def __init__(self, world):
        self.w = world
        self.roles: dict[str, dict] = {}
        self.policies: dict[tuple, dict] = {}

    def get_policy(self, PolicyArn):
        raise _err("NoSuchEntity")

    def create_role(self, RoleName, AssumeRolePolicyDocument, **kw):
        self.w.calls.append(("create_role", RoleName))
        if RoleName in self.roles:
            raise _err("EntityAlreadyExists")
        self.roles[RoleName] = {"trust": json.loads(AssumeRolePolicyDocument), **kw}
        return {"Role": {"Arn": f"arn:aws:iam::{ACCOUNT}:role/{RoleName}"}}

    def get_role(self, RoleName):
        r = self.roles[RoleName]
        return {"Role": {"RoleName": RoleName, "Tags": r.get("Tags") or []}}

    def list_attached_role_policies(self, RoleName):
        return {"AttachedPolicies": [{"PolicyName": n} for n in self.roles[RoleName].get("attached", [])]}

    def list_role_policies(self, RoleName):
        return {"PolicyNames": [n for (r, n) in self.policies if r == RoleName] + self.roles[RoleName].get("inline", [])}

    def update_assume_role_policy(self, RoleName, PolicyDocument):
        self.w.calls.append(("update_trust", RoleName))
        self.roles[RoleName]["trust"] = json.loads(PolicyDocument)

    def put_role_policy(self, RoleName, PolicyName, PolicyDocument):
        self.w.calls.append(("put_role_policy", RoleName))
        self.policies[(RoleName, PolicyName)] = json.loads(PolicyDocument)


class FakeS3:
    def __init__(self, world):
        self.w = world
        self.buckets: set[str] = set()

    def head_bucket(self, Bucket, ExpectedBucketOwner=None):
        if Bucket not in self.buckets:
            raise _err("404")
        return {}

    def create_bucket(self, Bucket, **kw):
        self.w.calls.append(("create_bucket", Bucket))
        self.buckets.add(Bucket)

    def put_public_access_block(self, Bucket, PublicAccessBlockConfiguration, **kw):
        self.w.calls.append(("block_public", Bucket))
        assert all(PublicAccessBlockConfiguration.values())

    def __getattr__(self, name):   # any other S3 call (a delete) is a failure of the test
        raise AssertionError(f"unexpected S3 call {name}")


class FakeControl:
    def __init__(self, world):
        self.w = world
        self.runtimes: dict[str, dict] = {}
        self.creates: list[dict] = []
        self.updates: list[dict] = []
        self.deletes: list[str] = []
        self.create_errors: list = []
        self.update_errors: list = []
        self.tag_writes: list[tuple[str, dict]] = []

    def list_agent_runtimes(self, **kw):
        return {"agentRuntimes": [{"agentRuntimeName": r["name"], "agentRuntimeId": rid}
                                  for rid, r in self.runtimes.items()]}

    def list_tags_for_resource(self, resourceArn):
        rid = resourceArn.rsplit("/", 1)[1]
        assert resourceArn == f"arn:aws:bedrock-agentcore:{REGION}:{ACCOUNT}:runtime/{rid}"
        if rid not in self.runtimes:
            raise _err("ResourceNotFoundException")
        return {"tags": dict(self.runtimes[rid].get("tags") or {})}

    def tag_resource(self, resourceArn, tags):
        self.tag_writes.append((resourceArn.rsplit("/", 1)[1], dict(tags)))
        self.runtimes[resourceArn.rsplit("/", 1)[1]].setdefault("tags", {}).update(tags)

    def create_agent_runtime(self, **kw):
        self.creates.append(kw)
        if self.create_errors:
            raise self.create_errors.pop(0)
        self.runtimes[RUNTIME_ID] = {"name": kw["agentRuntimeName"], "spec": kw, "status": "READY",
                                     "tags": dict(kw.get("tags") or {})}
        return {"agentRuntimeArn": RUNTIME_ARN, "agentRuntimeId": RUNTIME_ID, "status": "CREATING"}

    def update_agent_runtime(self, agentRuntimeId, **kw):
        self.updates.append({"agentRuntimeId": agentRuntimeId, **kw})
        if self.update_errors:
            raise self.update_errors.pop(0)
        self.runtimes[agentRuntimeId]["spec"] = kw
        return {"agentRuntimeArn": RUNTIME_ARN, "agentRuntimeId": agentRuntimeId, "status": "UPDATING"}

    def get_agent_runtime(self, agentRuntimeId):
        rt = self.runtimes.get(agentRuntimeId)
        if rt is None:
            raise _err("ResourceNotFoundException")
        return {"status": rt["status"], "agentRuntimeArtifact": rt["spec"]["agentRuntimeArtifact"],
                "roleArn": rt["spec"]["roleArn"]}

    def delete_agent_runtime(self, agentRuntimeId):
        self.deletes.append(agentRuntimeId)
        self.runtimes.pop(agentRuntimeId, None)


class FakeSession:
    def __init__(self, world):
        self.w = world

    def client(self, service, region_name=None, config=None):
        self.w.calls.append(("client", service))
        return {"sts": self.w.sts, "iam": self.w.iam, "s3": self.w.s3, "ecr": self.w.ecr,
                ac.CONTROL_SERVICE: self.w.control}[service]


#: what the fake registries serve for a tag (the image is pinned by it)
DIGEST = "sha256:" + "ab" * 32


class FakeEcr:
    def __init__(self, world):
        self.w = world

    def describe_images(self, repositoryName, imageIds):
        tag = imageIds[0]["imageTag"]
        if tag in self.w.missing_tags:
            return {"imageDetails": []}
        return {"imageDetails": [{"imageDigest": DIGEST, "imageTags": [tag]}]}


class _FakeConfig:
    """The config the routes and the standby read and write (never the real config.json)."""

    def __init__(self, store: dict):
        self.store = store

    def get(self, key, default=None):
        return self.store.get(key, default)

    def update(self, updates):
        self.store.update(updates)


class World:
    def __init__(self):
        self.calls: list[tuple] = []
        self.sessions: list[tuple] = []
        self.sts, self.iam, self.s3, self.control = FakeSts(), FakeIam(self), FakeS3(self), FakeControl(self)
        self.ecr, self.missing_tags = FakeEcr(self), set()
        #: this Host's stable id (hive/ssh_identity.host_id, replaced: ep._host_id)
        self.host = "aaaaaaaa"


def _make_db(path: Path):
    from database.sqlite import SQLiteDatabase, close_all_pools

    async def go():
        await SQLiteDatabase(db_path=str(path)).initialize()
        await close_all_pools()
    asyncio.run(go())


@pytest.fixture
def world(tmp_path, monkeypatch):
    import database
    from core import swarm_out
    w = World()
    db = tmp_path / "data.db"
    _make_db(db)
    with sqlite3.connect(db) as c:
        c.execute("INSERT INTO hive_accounts (id, account_id, label, auth_method, created_at, default_region, "
                  "verified_at) VALUES ('acct1', ?, '', 'access_keys', 't', ?, 't')", (ACCOUNT, REGION))
    w.db = db
    monkeypatch.setattr(database.db, "db_path", db)
    monkeypatch.setattr(swarm_out, "_read_log", lambda: [])
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setattr(swarm_out, "_state_dir", lambda: state)
    monkeypatch.setattr(ep, "_host_version", lambda: "2.5.5")
    monkeypatch.setattr(ep, "_host_id", lambda: w.host)
    monkeypatch.setattr(ep, "configured_image", lambda: w.image)
    monkeypatch.setattr(ep, "POLL_S", 0)
    monkeypatch.setattr(ep, "ROLE_RETRY_S", 0)
    monkeypatch.setattr(ep, "_public_manifest_digest",
                        lambda path, tag: None if tag in w.missing_tags else DIGEST)
    w.image = PUBLIC_IMAGE
    from core import app_config_manager
    w.config = {}
    monkeypatch.setattr(app_config_manager.AppConfigManager, "instance", lambda: _FakeConfig(w.config))
    ep._STANDBY_TRIED.clear()
    ep._TAKE_OVER.clear()

    def session_for(acct, region, purpose):
        w.sessions.append((acct["id"], region, purpose))
        return FakeSession(w)
    monkeypatch.setattr(hive_accounts, "session_for", session_for)
    monkeypatch.setattr(hive_accounts, "swarmai_account", lambda: None)
    ep._WORKING.clear()
    monkeypatch.setattr(ep, "_ROUND_LOCK", asyncio.Lock())   # one per test: a lock waited on keeps its loop
    w.elastic = ep.ElasticHive(db)
    return w


def _rows(db):
    with sqlite3.connect(db) as c:
        c.row_factory = sqlite3.Row
        return [dict(r) for r in c.execute("SELECT * FROM hive_instances")]


def _assert_size(call: dict, uri: str):
    assert call["resourceConfigurations"] == [{"minimumMemoryInMiB": 8192}]
    assert call["platformVersion"] == "V2"
    assert call["networkConfiguration"] == {"networkMode": "PUBLIC"}
    assert call["protocolConfiguration"] == {"serverProtocol": "HTTP"}
    assert call["allowedPorts"] == [{"port": 8080}, {"port": 8081}]
    assert call["lifecycleConfiguration"] == {"idleRuntimeSessionTimeout": 900, "maxLifetime": 28800}
    assert call["agentRuntimeArtifact"] == {"containerConfiguration": {"containerUri": uri}}
    assert call["roleArn"] == f"arn:aws:iam::{ACCOUNT}:role/SwarmAI-ElasticHive-{REGION}"


# ── the size on every create and update ─────────────────────────────────────────

def test_create_and_update_carry_size(world):
    row = asyncio.run(world.elastic.enable("acct1", REGION))
    assert len(world.control.creates) == 1
    _assert_size(world.control.creates[0], f"{PUBLIC_IMAGE}:2.5.5@{DIGEST}")
    assert world.control.creates[0]["agentRuntimeName"] == "swarmai_elastic_hive"
    assert row["status"] == "ready" and row["carrier"] == "agentcore" and row["runtime_arn"] == RUNTIME_ARN
    assert row["s3_bucket"] == BUCKET and row["name"] == "elastic"

    row = asyncio.run(world.elastic.update(row["id"], "2.5.6"))
    assert len(world.control.updates) == 1
    _assert_size(world.control.updates[0], f"{PUBLIC_IMAGE}:2.5.6@{DIGEST}")
    assert world.control.updates[0]["agentRuntimeId"] == RUNTIME_ID
    assert row["status"] == "ready" and row["version"] == "2.5.6"


def test_the_spec_is_a_request_this_sdk_accepts():
    """The fakes take anything: the real model says whether the shape is right."""
    import botocore.session
    from botocore.validate import ParamValidator
    model = botocore.session.get_session().get_service_model(ac.CONTROL_SERVICE)
    spec = ep.runtime_spec(f"{PUBLIC_IMAGE}:2.5.5", f"arn:aws:iam::{ACCOUNT}:role/SwarmAI-ElasticHive-{REGION}")
    for op, extra in (("CreateAgentRuntime", {"agentRuntimeName": ep.RUNTIME_NAME}),
                      ("UpdateAgentRuntime", {"agentRuntimeId": RUNTIME_ID})):
        report = ParamValidator().validate({**spec, **extra}, model.operation_model(op).input_shape)
        assert not report.has_errors(), report.generate_report()
    assert ep.sdk_missing() == []
    import re
    pattern = model.shape_for("RuntimeContainerUri").metadata["pattern"]
    assert re.fullmatch(pattern, f"{PUBLIC_IMAGE}:2.5.5") and re.fullmatch(pattern, f"{PRIVATE_IMAGE}:2.5.5")


# ── refusals create nothing ─────────────────────────────────────────────────────

@pytest.mark.parametrize("image", [None, "docker.io/library/ubuntu", f"999999999999.dkr.ecr.{REGION}.amazonaws.com/x",
                                   f"{PUBLIC_IMAGE}:2.5.5"])
def test_refused_without_a_usable_image_creates_nothing(world, image):
    world.image = image
    with pytest.raises(ep.ElasticRefused) as e:
        asyncio.run(world.elastic.enable("acct1", REGION))
    if image is None:
        assert "settings could not be read" in str(e.value)
    assert world.calls == [] and world.sessions == [] and _rows(world.db) == []


def test_refused_when_the_sdk_cannot_carry_the_size(world, monkeypatch):
    monkeypatch.setattr(ep, "sdk_missing", lambda: ["resourceConfigurations"])
    with pytest.raises(ep.ElasticRefused, match="resourceConfigurations"):
        asyncio.run(world.elastic.enable("acct1", REGION))
    assert world.calls == [] and _rows(world.db) == []


def test_only_one_per_account(world):
    asyncio.run(world.elastic.enable("acct1", REGION))
    with pytest.raises(ep.ElasticRefused, match="already on"):
        asyncio.run(world.elastic.claim("acct1", REGION))
    assert len(world.control.creates) == 1 and len(_rows(world.db)) == 1


# ── the image and the role ──────────────────────────────────────────────────────

def test_image_location():
    assert ep.image_location(PUBLIC_IMAGE, ACCOUNT, REGION, "2.5.5") == (f"{PUBLIC_IMAGE}:2.5.5", None)
    assert ep.image_location(PRIVATE_IMAGE, ACCOUNT, REGION, "2.5.5") == (f"{PRIVATE_IMAGE}:2.5.5", "swarmai-hive")
    for bad, region in ((PRIVATE_IMAGE, "us-west-2"), (PRIVATE_IMAGE + "@sha256:ab", REGION),
                        ("https://" + PUBLIC_IMAGE, REGION), ("public.ecr.aws/onlyalias", REGION)):
        with pytest.raises(ep.ElasticRefused):
            ep.image_location(bad, ACCOUNT, region, "2.5.5")
    with pytest.raises(ep.ElasticRefused):
        ep.image_location(PUBLIC_IMAGE, ACCOUNT, REGION, "2.5.5; rm -rf /")


def _sids(policy):
    return {s["Sid"]: s for s in policy["Statement"]}


def test_role_trusts_agentcore_only_and_pulls_only_its_image(world):
    asyncio.run(world.elastic.enable("acct1", REGION))
    role = world.iam.roles[f"SwarmAI-ElasticHive-{REGION}"]
    (stmt,) = role["trust"]["Statement"]
    assert stmt["Principal"] == {"Service": "bedrock-agentcore.amazonaws.com"}
    assert stmt["Condition"] == {"StringEquals": {"aws:SourceAccount": ACCOUNT},
                                 "ArnLike": {"aws:SourceArn":
                                             f"arn:aws:bedrock-agentcore:{REGION}:{ACCOUNT}:runtime/swarmai_elastic_hive-*"}}
    policy = world.iam.policies[(f"SwarmAI-ElasticHive-{REGION}", "SwarmAI-ElasticHive")]
    assert "ImagePull" not in _sids(policy) and "ImageToken" not in _sids(policy)   # public: no ECR at all
    assert _sids(policy)["BridgeList"]["Resource"] == [f"arn:aws:s3:::{BUCKET}"]

    world.image = PRIVATE_IMAGE      # the update moves to a private repository: the role follows
    asyncio.run(world.elastic.update(_rows(world.db)[0]["id"]))
    policy = world.iam.policies[(f"SwarmAI-ElasticHive-{REGION}", "SwarmAI-ElasticHive")]
    assert _sids(policy)["ImagePull"]["Resource"] == [f"arn:aws:ecr:{REGION}:{ACCOUNT}:repository/swarmai-hive"]
    _assert_size(world.control.updates[-1], f"{PRIVATE_IMAGE}:2.5.5@{DIGEST}")


def test_a_runtime_of_the_same_name_is_reused_only_when_swarmai_made_it(world):
    world.control.runtimes[RUNTIME_ID] = {"name": ep.RUNTIME_NAME, "status": "READY", "tags": {"swarmai:managed": "true"},
                                          "spec": {"agentRuntimeArtifact": {}, "roleArn": "x"}}
    row = asyncio.run(world.elastic.enable("acct1", REGION))
    assert world.control.creates == [] and len(world.control.updates) == 1
    _assert_size(world.control.updates[0], f"{PUBLIC_IMAGE}:2.5.5@{DIGEST}")
    assert row["runtime_arn"] == RUNTIME_ARN and row["status"] == "ready"
    assert world.control.runtimes[RUNTIME_ID]["tags"]["swarmai:elastic-row"] == row["id"]


def test_a_runtime_of_the_same_name_swarmai_did_not_make_is_left_alone(world):
    world.control.runtimes[RUNTIME_ID] = {"name": ep.RUNTIME_NAME, "status": "READY", "tags": {},
                                          "spec": {"agentRuntimeArtifact": {}, "roleArn": "theirs"}}
    with pytest.raises(ep.ElasticRefused, match="did not make"):
        asyncio.run(world.elastic.enable("acct1", REGION))
    assert world.control.creates == [] and world.control.updates == []
    (row,) = _rows(world.db)
    assert row["status"] == "failed"
    asyncio.run(world.elastic.disable(row["id"]))      # no ARN recorded: never deletes theirs
    assert world.control.deletes == [] and RUNTIME_ID in world.control.runtimes and _rows(world.db) == []


def test_turning_off_without_an_arn_deletes_only_the_runtime_this_row_made(world, monkeypatch):
    real = ep.ElasticHive._set

    async def lose_the_arn(self, location_id, **fields):   # the enable stopped between create and record
        if "runtime_arn" in fields:
            raise RuntimeError("SwarmAI stopped")
        return await real(self, location_id, **fields)
    monkeypatch.setattr(ep.ElasticHive, "_set", lose_the_arn)
    with pytest.raises(RuntimeError):
        asyncio.run(world.elastic.enable("acct1", REGION))
    monkeypatch.setattr(ep.ElasticHive, "_set", real)
    (row,) = _rows(world.db)
    assert row["runtime_arn"] is None and RUNTIME_ID in world.control.runtimes
    asyncio.run(world.elastic.disable(row["id"]))
    assert world.control.deletes == [RUNTIME_ID] and _rows(world.db) == []


@pytest.mark.parametrize("role", [{"Tags": []},                                   # someone else's
                                  {"Tags": [{"Key": "swarmai:managed", "Value": "true"},
                                            {"Key": "swarmai:elastic-hive", "Value": REGION}],
                                   "attached": ["AdministratorAccess"]}])          # ours, but widened
def test_a_role_of_that_name_is_adopted_only_when_it_is_ours_and_bare(world, role):
    world.iam.roles[f"SwarmAI-ElasticHive-{REGION}"] = {"trust": {"theirs": True}, **role}
    with pytest.raises(ep.ElasticRefused):
        asyncio.run(world.elastic.enable("acct1", REGION))
    assert world.iam.roles[f"SwarmAI-ElasticHive-{REGION}"]["trust"] == {"theirs": True}
    assert world.iam.policies == {} and world.control.creates == []


def test_our_own_role_is_adopted(world):
    world.iam.roles[f"SwarmAI-ElasticHive-{REGION}"] = {"trust": {}, "Tags": [
        {"Key": "swarmai:managed", "Value": "true"}, {"Key": "swarmai:elastic-hive", "Value": REGION}]}
    row = asyncio.run(world.elastic.enable("acct1", REGION))
    assert row["status"] == "ready"
    assert world.iam.roles[f"SwarmAI-ElasticHive-{REGION}"]["trust"]["Statement"][0]["Principal"] == \
        {"Service": "bedrock-agentcore.amazonaws.com"}


def test_credentials_reaching_another_account_create_nothing(world, monkeypatch):
    monkeypatch.setattr(world.sts, "get_caller_identity", lambda: {"Account": "999999999999"})
    with pytest.raises(RuntimeError, match="999999999999"):
        asyncio.run(world.elastic.enable("acct1", REGION))
    assert world.control.creates == [] and world.iam.roles == {} and world.s3.buckets == set()


def test_a_foreign_runtime_arn_is_not_recorded(world, monkeypatch):
    real = world.control.create_agent_runtime

    def foreign(**kw):
        r = real(**kw)
        return {**r, "agentRuntimeArn": RUNTIME_ARN.replace(ACCOUNT, "999999999999")}
    monkeypatch.setattr(world.control, "create_agent_runtime", foreign)
    with pytest.raises(RuntimeError, match="unexpected runtime ARN"):
        asyncio.run(world.elastic.enable("acct1", REGION))
    assert _rows(world.db)[0]["runtime_arn"] is None


def test_a_new_role_not_yet_assumable_is_waited_for(world):
    world.control.create_errors = [_err("ValidationException", "Role validation failed for roleArn")] * 2
    row = asyncio.run(world.elastic.enable("acct1", REGION))
    assert len(world.control.creates) == 3 and row["status"] == "ready"


def test_an_update_waits_for_the_role_policy_it_just_wrote(world):
    """Moving to a private image adds the ECR pull to the role in the same update; AgentCore
    checks the image against the role before IAM has the new policy everywhere, and refuses
    it for seconds after (seen live on the first move to the Host-built image)."""
    row = asyncio.run(world.elastic.enable("acct1", REGION))
    world.image = PRIVATE_IMAGE
    world.control.update_errors = [_err(
        "ValidationException", "Access denied while validating ECR URI 'x'. The execution role requires "
        "permissions for ecr:GetAuthorizationToken, ecr:BatchGetImage, and ecr:GetDownloadUrlForLayer "
        "operations.", "UpdateAgentRuntime")] * 2
    row = asyncio.run(world.elastic.update(row["id"]))
    assert len(world.control.updates) == 3 and row["status"] == "ready"


def test_an_update_refused_for_another_reason_is_not_retried(world):
    row = asyncio.run(world.elastic.enable("acct1", REGION))
    world.control.update_errors = [_err("ValidationException", "minimumMemoryInMiB is too large")]
    with pytest.raises(ClientError):
        asyncio.run(world.elastic.update(row["id"], "2.5.6"))
    assert len(world.control.updates) == 1 and _rows(world.db)[0]["status"] == "failed"


def test_a_failed_create_leaves_a_failed_row_that_turns_off(world):
    world.control.create_errors = [_err("ServiceQuotaExceededException", "too many runtimes")]
    with pytest.raises(ClientError):
        asyncio.run(world.elastic.enable("acct1", REGION))
    (row,) = _rows(world.db)
    assert row["status"] == "failed" and "too many runtimes" in row["error_message"]
    asyncio.run(world.elastic.disable(row["id"]))
    assert _rows(world.db) == []


# ── turning off ─────────────────────────────────────────────────────────────────

def test_disable_deletes_runtime_and_row_not_bucket(world):
    row = asyncio.run(world.elastic.enable("acct1", REGION))
    asyncio.run(world.elastic.disable(row["id"]))
    assert world.control.deletes == [RUNTIME_ID]
    assert _rows(world.db) == []
    assert BUCKET in world.s3.buckets     # FakeS3 fails on any delete call


# ── the elastic row is not an EC2 Hive ──────────────────────────────────────────

def _insert_ec2(db, n, status="running"):
    with sqlite3.connect(db) as c:
        for i in range(n):
            c.execute("INSERT INTO hive_instances (id, name, account_ref, region, status, ec2_instance_id, "
                      "created_at, updated_at) VALUES (?, ?, 'acct1', ?, ?, ?, 't', 't')",
                      (f"h{i}", f"hive-{i}", REGION, status, f"i-{i}"))


async def _counted(db):
    import aiosqlite
    async with aiosqlite.connect(db) as c:
        return await hive_accounts.counted(c)


def test_elastic_row_is_not_counted_toward_max_hives(world):
    _insert_ec2(world.db, hive_accounts.MAX_HIVES - 1)
    asyncio.run(world.elastic.enable("acct1", REGION))
    assert asyncio.run(_counted(world.db)) == hive_accounts.MAX_HIVES - 1
    with sqlite3.connect(world.db) as c:       # every reader of COUNTED_SQL sees the same
        n = c.execute(f"SELECT COUNT(*) FROM hive_instances WHERE {hive_accounts.COUNTED_SQL}").fetchone()[0]
    assert n == hive_accounts.MAX_HIVES - 1


def test_ec2_routes_leave_the_elastic_row_alone(world):
    from fastapi import HTTPException
    from routers import hive as hive_router
    _insert_ec2(world.db, 1)
    row = asyncio.run(world.elastic.enable("acct1", REGION))
    listed = asyncio.run(hive_router.list_instances())
    assert [i.id for i in listed] == ["h0"]
    with pytest.raises(HTTPException) as e:
        asyncio.run(hive_router.delete_instance(row["id"]))
    assert e.value.status_code == 409
    with pytest.raises(HTTPException) as e:
        asyncio.run(hive_router.replace_instance(row["id"]))
    assert e.value.status_code == 409
    assert len(_rows(world.db)) == 2 and world.control.deletes == []


# ── the routes ──────────────────────────────────────────────────────────────────

def test_routes_refuse_without_image_and_report_the_reason(world):
    from fastapi import HTTPException
    from routers import hive as hive_router
    world.image = None
    got = asyncio.run(hive_router.elastic_status())
    assert got["can_enable"] is False and "settings could not be read" in got["reason"] and got["hives"] == []
    assert got["size"] == {"vcpu_base": 2, "memory_gib_base": 8, "vcpu_peak": 8, "memory_gib_peak": 32, "disk_gib": 32}
    with pytest.raises(HTTPException) as e:
        asyncio.run(hive_router.elastic_enable(None))
    assert e.value.status_code == 409 and "settings could not be read" in e.value.detail
    assert _rows(world.db) == [] and world.calls == []


def test_routes_turn_on_show_status_and_turn_off(world):
    from routers import hive as hive_router

    async def go():
        got = await hive_router.elastic_status()
        assert got["can_enable"] is True and got["reason"] is None
        started = await hive_router.elastic_enable(None)
        assert started["status"] == "enabling"
        for _ in range(200):
            await asyncio.sleep(0.01)
            if not ep._WORKING:
                break
        got = await hive_router.elastic_status()
        (h,) = got["hives"]
        assert h["status"] == "ready" and h["runtime_status"] == "READY" and h["up_to_date"] is True
        off = await hive_router.elastic_disable(h["id"])
        assert off["status"] == "disabling"
        for _ in range(200):
            await asyncio.sleep(0.01)
            if not ep._WORKING:
                break
        assert (await hive_router.elastic_status())["hives"] == []
    asyncio.run(go())
    assert world.control.deletes == [RUNTIME_ID]


def _ec2_hive(world, monkeypatch, cleanup):
    """An EC2 Hive in the same account, and the EC2 provisioner replaced by *cleanup*."""
    from routers import hive as hive_router
    with sqlite3.connect(world.db) as c:
        c.execute("INSERT INTO hive_instances (id, name, account_ref, region, status, ec2_instance_id, "
                  "created_at, updated_at) VALUES ('e1', 'one', 'acct1', ?, 'running', 'i-1', 't', 't')", (REGION,))

    class Provisioner:
        async def _session(self, *a):
            return None
        cleanup = staticmethod(lambda iid: cleanup(iid))
    monkeypatch.setattr(hive_router, "_get_provisioner", lambda: Provisioner())


def test_deleting_an_account_turns_its_elastic_workers_off(world, monkeypatch):
    """The runtime goes with the account, reached as a cleanup (the only thing another
    account's credentials may be used for), and a standby round that comes while the
    account's EC2 Hives are deleted makes no new one in it."""
    from routers import hive as hive_router
    assert asyncio.run(world.elastic.enable("acct1", REGION))["status"] == "ready"
    world.sessions.clear()
    cleaned = []

    async def go():
        rounds = []

        async def cleanup(iid):
            cleaned.append(iid)
            rounds.append(asyncio.create_task(world.elastic.reconcile()))
            await asyncio.sleep(0.2)
        _ec2_hive(world, monkeypatch, cleanup)
        assert await hive_router.delete_account("acct1") == {"deleted": True}
        await asyncio.gather(*rounds)
    asyncio.run(go())
    assert cleaned == ["e1"] and world.control.deletes == [RUNTIME_ID]
    assert world.sessions == [("acct1", REGION, "cleanup")]
    assert _rows(world.db) == [] and world.control.runtimes == {} and len(world.control.creates) == 1


def test_a_machine_a_retry_made_while_elastic_workers_went_off_is_cleaned_up(world, monkeypatch):
    """The account's rows are read again after that wait: a Hive in 'error' whose Retry ended
    meanwhile has a machine the first read did not know, which would be left in AWS."""
    from hive import claims
    from routers import hive as hive_router
    cleaned = []

    async def cleanup(iid):
        cleaned.append(iid)
    _ec2_hive(world, monkeypatch, cleanup)
    asyncio.run(world.elastic.enable("acct1", REGION))
    _force(world.db, "e1", status="error", ec2_instance_id=None)
    elastic = hive_router._get_elastic()
    real = elastic.disable

    async def disable(iid):
        out = await real(iid)
        _force(world.db, "e1", status="running", ec2_instance_id="i-retried")
        return out
    monkeypatch.setattr(elastic, "disable", disable)
    monkeypatch.setattr(hive_router, "_get_elastic", lambda: elastic)
    monkeypatch.setitem(claims._FAILED_ENDS, "e1", {"status": "error"})     # of an earlier claim
    assert asyncio.run(hive_router.delete_account("acct1")) == {"deleted": True}
    assert cleaned == ["e1"] and "e1" not in claims._FAILED_ENDS


def test_a_hive_added_while_the_account_goes_is_not_forgotten(world, monkeypatch):
    """Elastic Workers turned on by hand while the account's EC2 Hives are deleted: its row
    and the account stay, so its runtime is still tracked."""
    from fastapi import HTTPException
    from routers import hive as hive_router
    monkeypatch.setattr(ep, "ROUND_WAIT_S", 0.05)

    async def cleanup(iid):
        await world.elastic.enable("acct1", REGION)
    _ec2_hive(world, monkeypatch, cleanup)

    async def refused():
        with pytest.raises(HTTPException) as got:
            await hive_router.delete_account("acct1")
        assert got.value.status_code == 409
        return got.value.detail

    async def go():
        await world.elastic.enable("acct1", REGION)
        assert "added" in await refused()
        (left,) = _rows(world.db)
        assert left["carrier"] == "agentcore" and RUNTIME_ID in world.control.runtimes
        async with ep._ROUND_LOCK:                             # says so instead of hanging
            assert (await refused()).startswith("Nothing was deleted")
        assert await hive_router.delete_account("acct1") == {"deleted": True}
    asyncio.run(go())
    assert world.control.runtimes == {} and _rows(world.db) == []


@pytest.mark.parametrize("why", ["unreachable", "aws refuses", "changing"])
def test_an_account_whose_elastic_workers_cannot_be_turned_off_is_kept(world, monkeypatch, why):
    from fastapi import HTTPException
    from routers import hive as hive_router
    row = asyncio.run(world.elastic.enable("acct1", REGION))
    cleaned = []

    async def cleanup(iid):
        cleaned.append(iid)
    _ec2_hive(world, monkeypatch, cleanup)
    if why == "unreachable":
        _offline(world, monkeypatch, ("cleanup",))
    elif why == "changing":
        _force(world.db, row["id"], status="upgrading")
        ep._WORKING.add(row["id"])
        from core import owner_id
        _force(world.db, row["id"], claim_owner=owner_id.token())
    else:
        def refuse(agentRuntimeId):
            raise _err("AccessDeniedException", "arn:aws:iam::secret")
        monkeypatch.setattr(world.control, "delete_agent_runtime", refuse)
    with pytest.raises(HTTPException) as got:
        asyncio.run(hive_router.delete_account("acct1"))
    assert got.value.status_code == 409 and got.value.detail.startswith("Nothing was deleted")
    assert "secret" not in got.value.detail
    assert {r["id"] for r in _rows(world.db)} == {"e1", row["id"]} and cleaned == []
    assert RUNTIME_ID in world.control.runtimes
    ep._WORKING.clear()


def _force(db, row_id, **cols):
    with sqlite3.connect(db) as c:
        c.execute(f"UPDATE hive_instances SET {', '.join(f'{k} = ?' for k in cols)} WHERE id = ?",
                  (*cols.values(), row_id))


def test_a_transient_status_left_by_a_quit_host_is_settled(world):
    row = asyncio.run(world.elastic.enable("acct1", REGION))
    _force(world.db, row["id"], status="upgrading")
    assert asyncio.run(world.elastic.status((ACCOUNT, REGION)))["hives"][0]["status"] == "ready"
    # turning off stopped after the runtime was deleted: the row goes too
    _force(world.db, row["id"], status="disabling")
    world.control.runtimes.clear()
    assert asyncio.run(world.elastic.status((ACCOUNT, REGION)))["hives"] == []


def test_an_enable_stopped_before_any_runtime_settles_failed_and_turns_off(world):
    row = asyncio.run(world.elastic.claim("acct1", REGION))
    ep._WORKING.clear()                                    # the task died with SwarmAI
    (h,) = asyncio.run(world.elastic.status((ACCOUNT, REGION)))["hives"]
    assert h["status"] == "failed" and "interrupted" in h["error_message"] and h["working"] is False
    asyncio.run(world.elastic.disable(row["id"]))
    assert _rows(world.db) == [] and world.control.deletes == []


def test_the_settle_never_overwrites_a_claim_made_meanwhile(world, monkeypatch):
    row = asyncio.run(world.elastic.enable("acct1", REGION))
    _force(world.db, row["id"], status="upgrading")
    real_live = ep.ElasticHive._live

    async def live_then_claim(self, r):
        got = await real_live(self, r)
        _force(world.db, row["id"], status="disabling")       # a turn-off claimed it in between
        return got
    monkeypatch.setattr(ep.ElasticHive, "_live", live_then_claim)
    asyncio.run(world.elastic.status((ACCOUNT, REGION)))
    assert _rows(world.db)[0]["status"] == "disabling"


def test_a_second_account_gets_its_own_name(world):
    with sqlite3.connect(world.db) as c:
        c.execute("INSERT INTO hive_accounts (id, account_id, label, auth_method, created_at, default_region) "
                  "VALUES ('acct2', '210987654321', '', 'access_keys', 't', ?)", (REGION,))
    asyncio.run(world.elastic.claim("acct1", REGION))
    row = asyncio.run(world.elastic.claim("acct2", REGION))
    assert row["name"] == "elastic-210987654321"


def test_the_carrier_offers_no_row_that_is_changing(world, monkeypatch):
    row = asyncio.run(world.elastic.enable("acct1", REGION))
    monkeypatch.setattr(ac, "_session_for", lambda acct, region, purpose: FakeSession(world))
    monkeypatch.setattr(ac, "_host_version", lambda: "2.5.5")
    monkeypatch.setattr(ac, "_session_quota", lambda *a: 10)
    from core.carriers.base import Needs
    car = ac.AgentCoreCarrier()
    (offer,) = asyncio.run(car.offers(Needs()))
    assert offer.blocked is None and offer.name == "elastic"
    assert ep.TRANSIENT == ac.CHANGING_ROW_STATUSES
    for status in ep.TRANSIENT:
        _force(world.db, row["id"], status=status)
        (offer,) = asyncio.run(car.offers(Needs()))
        assert offer.blocked == "not_ready", status


def test_write_routes_refuse_on_a_hive(world, monkeypatch):
    from fastapi import HTTPException
    from routers import hive as hive_router
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    for call in (lambda: hive_router.elastic_enable(None), lambda: hive_router.elastic_update("x", None),
                 lambda: hive_router.elastic_disable("x")):
        with pytest.raises(HTTPException) as e:
            asyncio.run(call())
        assert e.value.status_code == 403
    assert _rows(world.db) == [] and world.calls == []


# ── the registry ────────────────────────────────────────────────────────────────

def test_registry_offers_the_elastic_hive():
    from core.carriers import registry
    from core.carriers.base import AGENTCORE
    car = registry.carrier(AGENTCORE)
    assert isinstance(car, ac.AgentCoreCarrier) and car in registry.carriers()


def test_the_image_is_pinned_by_the_digest_its_registry_serves(world):
    # a tag pushed again later never changes what the runtime runs; a tag the registry
    # does not serve creates nothing
    row = asyncio.run(world.elastic.enable("acct1", REGION))
    uri = world.control.creates[-1]["agentRuntimeArtifact"]["containerConfiguration"]["containerUri"]
    assert uri == f"{PUBLIC_IMAGE}:2.5.5@{DIGEST}" and ac._image_tag(uri) == "2.5.5"
    world.missing_tags.add("2.5.6")
    with pytest.raises(ep.ElasticRefused):
        asyncio.run(world.elastic.update(row["id"], "2.5.6"))
    assert world.control.updates == []
    assert _rows(world.db)[0]["status"] == "failed"


class _Config:
    def __init__(self, value):
        self.value = value

    def get(self, key, default=None):
        return self.value if key == ep.IMAGE_SETTING else default


@pytest.mark.parametrize("value", [None, "", "   "])
def test_with_no_image_setting_the_released_image_is_used(monkeypatch, value):
    # every install can turn the elastic Hive on: the release pushes the image to one public
    # repository, so nobody has to find and type it before the Hive page lets them
    from core import app_config_manager
    monkeypatch.setattr(app_config_manager.AppConfigManager, "instance", lambda: _Config(value))
    assert ep.configured_image() == ep.RELEASED_IMAGE == "public.ecr.aws/q4o1o9d0/swarmai-hive"


def test_the_image_setting_overrides_the_released_image(monkeypatch):
    from core import app_config_manager
    monkeypatch.setattr(app_config_manager.AppConfigManager, "instance",
                        lambda: _Config(" public.ecr.aws/someone/hive-dev "))
    assert ep.configured_image() == "public.ecr.aws/someone/hive-dev"


def test_the_elastic_hive_settings_cannot_be_written_through_settings():
    # through PUT /api/settings an agent could undo the person's turn-off or choose the
    # image the standby deploys: only the person's Hive page routes (and config.json by
    # hand) write them
    from routers.settings import WRITABLE_KEYS
    assert ep.IMAGE_SETTING not in WRITABLE_KEYS and ep.STANDBY_SETTING not in WRITABLE_KEYS


# ── standby (the Host keeps the elastic Hive on by itself) ─────────────────────

def _aws_writes(world):
    return len(world.control.creates) + len(world.control.updates) + len(world.control.deletes)


def test_standby_turns_the_elastic_hive_on(world):
    assert asyncio.run(world.elastic.reconcile()) == "enabled"
    (row,) = _rows(world.db)
    assert row["status"] == "ready" and row["carrier"] == "agentcore" and row["version"] == "2.5.5"
    assert len(world.control.creates) == 1
    # a second round finds it ready and does nothing
    assert asyncio.run(world.elastic.reconcile()) == "ready"
    assert len(world.control.creates) == 1 and world.control.updates == []


def test_standby_creates_nothing_without_a_published_image(world):
    world.missing_tags.add("2.5.5")     # a Host built from code no release published
    assert asyncio.run(world.elastic.reconcile()) == "no image for 2.5.5"
    assert _rows(world.db) == [] and _aws_writes(world) == 0 and world.calls == []


def test_standby_creates_nothing_without_one_account_or_with_a_refusal(world):
    with sqlite3.connect(world.db) as c:
        c.execute("INSERT INTO hive_accounts (id, account_id, label, auth_method, created_at, default_region) "
                  "VALUES ('acct2', '222222222222', '', 'access_keys', 't', ?)", (REGION,))
    assert asyncio.run(world.elastic.reconcile()).startswith("no target: Choose the AWS account")
    with sqlite3.connect(world.db) as c:
        c.execute("DELETE FROM hive_accounts")
    assert asyncio.run(world.elastic.reconcile()).startswith("no target: Add an AWS account")
    with sqlite3.connect(world.db) as c:
        c.execute("INSERT INTO hive_accounts (id, account_id, label, auth_method, created_at, default_region) "
                  "VALUES ('acct1', ?, '', 'access_keys', 't', ?)", (ACCOUNT, REGION))
    # an access-key account its verify never succeeded for is not used
    assert asyncio.run(world.elastic.reconcile()) == "no target: the AWS account is not verified yet"
    with sqlite3.connect(world.db) as c:
        c.execute("UPDATE hive_accounts SET verified_at = 't'")
    world.image = "docker.io/library/ubuntu"
    assert asyncio.run(world.elastic.reconcile()).startswith("refused: ")
    assert _rows(world.db) == [] and _aws_writes(world) == 0 and world.calls == []


def test_a_person_turn_off_keeps_standby_off(world):
    from routers import hive as hive_router
    asyncio.run(world.elastic.reconcile())
    (row,) = _rows(world.db)
    seen = {}
    real_claim = world.elastic.claim_disable

    async def claim_disable(location_id):
        seen["standby_at_claim"] = world.config.get(ep.STANDBY_SETTING)
        return await real_claim(location_id)
    world.elastic.claim_disable = claim_disable
    hive_router._elastic = world.elastic

    async def go():
        await hive_router.elastic_disable(row["id"])
        for _ in range(200):
            await asyncio.sleep(0.01)
            if not ep._WORKING:
                break
    asyncio.run(go())
    assert seen["standby_at_claim"] is False and _rows(world.db) == []
    creates = len(world.control.creates)
    assert asyncio.run(world.elastic.reconcile()) == "off"
    assert _rows(world.db) == [] and len(world.control.creates) == creates


def test_a_person_turn_on_sets_standby(world):
    from routers import hive as hive_router
    world.config[ep.STANDBY_SETTING] = False

    async def go():
        await hive_router.elastic_enable(None)
        for _ in range(200):
            await asyncio.sleep(0.01)
            if not ep._WORKING:
                break
    asyncio.run(go())
    assert world.config[ep.STANDBY_SETTING] is True
    assert ep.standby_on() is True


def test_standby_is_on_when_the_setting_is_missing(world):
    assert ep.STANDBY_SETTING not in world.config and ep.standby_on() is True
    from core.app_config_manager import DEFAULT_CONFIG
    assert DEFAULT_CONFIG[ep.STANDBY_SETTING] is True
    world.config[ep.STANDBY_SETTING] = False
    assert ep.standby_on() is False


def test_standby_updates_to_the_host_version(world, monkeypatch):
    asyncio.run(world.elastic.reconcile())
    monkeypatch.setattr(ep, "_host_version", lambda: "2.5.6")
    assert asyncio.run(world.elastic.reconcile()) == "updated"
    (row,) = _rows(world.db)
    assert row["status"] == "ready" and row["version"] == "2.5.6"
    _assert_size(world.control.updates[0], f"{PUBLIC_IMAGE}:2.5.6@{DIGEST}")


def test_standby_leaves_an_up_to_date_hive_alone(world):
    asyncio.run(world.elastic.reconcile())
    calls, tags = list(world.calls), dict(world.control.runtimes[RUNTIME_ID]["tags"])
    assert asyncio.run(world.elastic.reconcile()) == "ready"
    # the round reads the runtime (it is live and this Host's), and changes nothing: no IAM,
    # S3 or ECR call, no create, update, delete or tag write
    assert [c for c in world.calls[len(calls):] if c != ("client", ac.CONTROL_SERVICE)] == []
    assert len(world.control.creates) == 1 and world.control.updates == [] and world.control.deletes == []
    assert world.control.tag_writes == [] and world.control.runtimes[RUNTIME_ID]["tags"] == tags
    assert _rows(world.db)[0]["status"] == "ready"


def test_standby_repairs_a_failed_runtime_once(world):
    asyncio.run(world.elastic.reconcile())
    (row,) = _rows(world.db)
    _force(world.db, row["id"], status="failed", error_message="the update broke")
    assert asyncio.run(world.elastic.reconcile()) == "repaired"
    (row,) = _rows(world.db)
    assert row["status"] == "ready" and len(world.control.updates) == 1
    # failed again: not tried again in this process for this version
    _force(world.db, row["id"], status="failed", error_message="broke again")
    assert asyncio.run(world.elastic.reconcile()) == "repair tried"
    assert len(world.control.updates) == 1 and _rows(world.db)[0]["status"] == "failed"


def test_standby_turns_on_again_after_a_failed_turn_on_once(world):
    world.control.create_errors = [_err("ServiceQuotaExceededException", "too many runtimes")]
    with pytest.raises(ClientError):
        asyncio.run(world.elastic.reconcile())
    (row,) = _rows(world.db)
    assert row["status"] == "failed" and row["runtime_arn"] is None
    assert asyncio.run(world.elastic.reconcile()) == "enabled again"
    (new,) = _rows(world.db)
    assert new["id"] != row["id"] and new["status"] == "ready" and len(world.control.creates) == 2
    _force(world.db, new["id"], status="failed", runtime_arn=None)
    assert asyncio.run(world.elastic.reconcile()) == "repair tried"


def test_the_standby_loop_runs_at_once_and_survives_a_failure(world, monkeypatch):
    rounds = []

    async def reconcile(self):
        rounds.append(len(rounds))
        if len(rounds) == 1:
            raise RuntimeError("AWS was not reachable")
        return "ready"
    sleeps = []

    async def sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) == 2:
            raise asyncio.CancelledError
    monkeypatch.setattr(ep.ElasticHive, "reconcile", reconcile)
    monkeypatch.setattr(ep, "_sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(ep.run_standby_loop(world.db))
    # the first round ran before any wait, failed, and the next round still ran
    assert rounds == [0, 1] and sleeps == [ep.STANDBY_EVERY_S, ep.STANDBY_EVERY_S]


def test_status_reports_standby(world):
    from routers import hive as hive_router
    assert asyncio.run(hive_router.elastic_status())["standby"] is True
    world.config[ep.STANDBY_SETTING] = False
    assert asyncio.run(hive_router.elastic_status())["standby"] is False



def test_the_agent_reads_the_elastic_hive_and_its_standby_in_its_hive_list(world, monkeypatch):
    from core import swarm_out
    monkeypatch.setattr(swarm_out, "_db_path", lambda: world.db)
    monkeypatch.setitem(ep.LAST_STANDBY, "did", "no image for 2.5.5")
    got = asyncio.run(swarm_out.hives())
    assert got["hives"] == [] and got["elastic_standby"]["on"] is True
    assert got["elastic_standby"]["did"] == "no image for 2.5.5"
    asyncio.run(world.elastic.reconcile())
    (h,) = asyncio.run(swarm_out.hives())["hives"]
    assert h["carrier"] == "agentcore" and h["status"] == "ready" and h["name"] == "elastic"



def test_standby_keeps_every_elastic_hive_whatever_the_account_count(world, monkeypatch):
    # a second AWS account makes the turn-on target ambiguous; the Hive already on in the
    # first one is still updated, and no second one is turned on
    asyncio.run(world.elastic.reconcile())
    with sqlite3.connect(world.db) as c:
        c.execute("INSERT INTO hive_accounts (id, account_id, label, auth_method, created_at, default_region) "
                  "VALUES ('acct2', '222222222222', '', 'access_keys', 't', ?)", (REGION,))
    monkeypatch.setattr(ep, "_host_version", lambda: "2.5.6")
    assert asyncio.run(world.elastic.reconcile()) == "updated"
    (row,) = _rows(world.db)
    assert row["version"] == "2.5.6" and len(world.control.creates) == 1


def test_a_turn_off_during_a_round_stops_the_round(world):
    # the round removes a failed row with no runtime, and the person turns it off meanwhile:
    # it must not turn a new one on
    world.control.create_errors = [_err("ServiceQuotaExceededException", "too many runtimes")]
    with pytest.raises(ClientError):
        asyncio.run(world.elastic.reconcile())
    real_disable = world.elastic.disable

    async def disable(location_id):
        world.config[ep.STANDBY_SETTING] = False      # the person's click, mid-round
        await real_disable(location_id)
    world.elastic.disable = disable
    assert asyncio.run(world.elastic.reconcile()) == "off"
    assert _rows(world.db) == [] and len(world.control.creates) == 1


def test_an_agent_round_retries_a_repair_and_never_passes_the_turn_off(world, monkeypatch):
    from routers import swarm_out as so_router
    asyncio.run(world.elastic.reconcile())
    (row,) = _rows(world.db)
    _force(world.db, row["id"], status="failed")
    assert asyncio.run(world.elastic.reconcile()) == "repaired"
    _force(world.db, row["id"], status="failed")
    assert asyncio.run(world.elastic.reconcile()) == "repair tried"
    # the agent's round tries once more
    assert asyncio.run(ep.run_standby_round(world.db)) == "repaired"
    assert ep.LAST_STANDBY["did"] == "repaired" and len(world.control.updates) == 2
    # and is refused once the person turned it off
    world.config[ep.STANDBY_SETTING] = False
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        asyncio.run(so_router.elastic_standby_round())
    assert e.value.status_code == 409
    # off means none is left: a round turns off the one still there, then does nothing
    assert asyncio.run(ep.run_standby_round(world.db)).startswith("turned off")
    assert _rows(world.db) == []
    assert asyncio.run(ep.run_standby_round(world.db)) == "off"



def test_a_turn_off_while_the_image_is_checked_stops_the_turn_on_and_the_update(world, monkeypatch):
    # the round waits on the registry before it changes anything; the person's click then
    # wins, both for turning one on and for updating one
    real = ep._image_published

    def published_then_off(*a):
        world.config[ep.STANDBY_SETTING] = False
        return real(*a)
    monkeypatch.setattr(ep, "_image_published", published_then_off)
    assert asyncio.run(world.elastic.reconcile()) == "off"
    assert _rows(world.db) == [] and world.control.creates == []
    monkeypatch.setattr(ep, "_image_published", real)
    world.config[ep.STANDBY_SETTING] = True
    asyncio.run(world.elastic.reconcile())
    monkeypatch.setattr(ep, "_host_version", lambda: "2.5.6")
    monkeypatch.setattr(ep, "_image_published", published_then_off)
    assert asyncio.run(world.elastic.reconcile()) == "off"
    assert world.control.updates == [] and _rows(world.db)[0]["version"] == "2.5.5"



def test_standby_turns_it_on_in_the_swarmai_account(world, monkeypatch):
    # the main product mode: the SwarmAI account's row is never marked verified (core/
    # aws_account verifies that account), and the standby must still turn the Hive on
    from hive import accounts as hive_accounts
    monkeypatch.setattr(hive_accounts, "swarmai_account", lambda: {"account_id": ACCOUNT, "region": REGION})
    assert asyncio.run(world.elastic.reconcile()) == "enabled"
    (row,) = _rows(world.db)
    assert row["account_ref"] == hive_accounts.SWARMAI_ROW_ID and row["status"] == "ready"
    with sqlite3.connect(world.db) as c:
        assert c.execute("SELECT verified_at FROM hive_accounts WHERE id = ?",
                         (hive_accounts.SWARMAI_ROW_ID,)).fetchone()[0] is None


# ── the permissions are checked before anything is made ────────────────────────

CALLER = f"arn:aws:sts::{ACCOUNT}:assumed-role/Admin/me"


def _simulated(world, monkeypatch, denied=(), error=None):
    """The account identity as IAM's simulator sees it: *denied* actions refused, or the
    simulation itself refused with *error*."""
    monkeypatch.setattr(ep, "_PERMISSION_GAP", {})
    monkeypatch.setattr(world.sts, "get_caller_identity", lambda: {"Account": ACCOUNT, "Arn": CALLER})
    world.denied = set(denied)

    def simulate_principal_policy(**kw):
        world.calls.append(("simulate", tuple(kw["ActionNames"])))
        if error:
            raise _err(error)
        return {"EvaluationResults": [{"EvalActionName": a,
                                       "EvalDecision": "implicitDeny" if a in world.denied else "allowed"}
                                      for a in kw["ActionNames"]]}
    monkeypatch.setattr(world.iam, "simulate_principal_policy", simulate_principal_policy, raising=False)


def _writes(world):
    return [c for c in world.calls if c[0] in ("create_role", "put_role_policy", "update_trust", "create_bucket")]


def test_a_missing_permission_refuses_before_anything_is_created(world, monkeypatch):
    _simulated(world, monkeypatch, denied=["bedrock-agentcore:CreateAgentRuntime", "iam:PassRole"])
    with pytest.raises(ep.ElasticRefused) as e:
        asyncio.run(world.elastic.enable("acct1", REGION))
    assert "bedrock-agentcore:CreateAgentRuntime" in str(e.value) and "iam:PassRole" in str(e.value)
    assert _rows(world.db) == [] and _writes(world) == [] and _aws_writes(world) == 0
    assert any(c[0] == "simulate" for c in world.calls)
    # the settings view says why, without asking AWS again
    n = len(world.calls)
    status = asyncio.run(world.elastic.status((ACCOUNT, REGION)))
    assert status["can_enable"] is False and "iam:PassRole" in status["reason"]
    assert [c for c in world.calls[n:] if c[0] == "simulate"] == []


def test_standby_names_the_missing_permission(world, monkeypatch):
    _simulated(world, monkeypatch, denied=["bedrock-agentcore:CreateAgentRuntime"])
    did = asyncio.run(world.elastic.reconcile())
    assert did.startswith("refused: ") and "bedrock-agentcore:CreateAgentRuntime" in did
    assert _rows(world.db) == [] and _writes(world) == [] and _aws_writes(world) == 0
    # the person grants it: the next round turns Elastic Workers on, and the reason is gone
    world.denied.clear()
    assert asyncio.run(world.elastic.reconcile()) == "enabled"
    assert asyncio.run(world.elastic.status((ACCOUNT, REGION)))["reason"] is None


def test_a_permission_check_that_cannot_run_does_not_refuse(world, monkeypatch):
    _simulated(world, monkeypatch, error="AccessDenied")
    row = asyncio.run(world.elastic.enable("acct1", REGION))
    assert row["status"] == "ready" and len(world.control.creates) == 1
    assert any(c[0] == "simulate" for c in world.calls)


def test_a_repair_that_is_refused_names_the_missing_permission(world, monkeypatch):
    asyncio.run(world.elastic.reconcile())
    (row,) = _rows(world.db)
    with sqlite3.connect(world.db) as c:     # a failed turn-on: no runtime recorded
        c.execute("UPDATE hive_instances SET status = 'failed', runtime_arn = NULL")
    _simulated(world, monkeypatch, denied=["iam:PassRole"])
    did = asyncio.run(world.elastic.reconcile())
    assert did.startswith("refused: ") and "iam:PassRole" in did
    assert _rows(world.db) == []


# ── the build, not only the version (core/build_identity) ──

def _host_build(monkeypatch, commit_char: str) -> str:
    """Make this Host's build known (core/build_identity) with the real tag functions; its tag."""
    import config
    from core import build_identity as bi
    host = {"commit": commit_char * 40, "digest": commit_char * 64}   # another build: other source
    host["id"] = bi._tool().make_id(host["commit"], host["digest"])
    bi._CACHE[:] = [True, host]
    monkeypatch.setattr(config.settings, "app_version", "2.5.5")
    monkeypatch.setattr(ep, "_host_version", _REAL_EP_HOST)
    monkeypatch.setattr(ac, "_host_version", _REAL_AC_HOST)
    return f"2.5.5-b{host['id']}"


def test_a_runtime_of_another_build_is_updated_to_the_hosts_build(world, monkeypatch):
    """Same version, another build: the standby round updates the runtime to the image of the
    Host's build (tag <version>-b<id>) through the update path a version change takes; it
    takes tasks meanwhile, and the settings page shows versions, never tags."""
    from core.carriers.base import Needs
    asyncio.run(world.elastic.reconcile())                       # on, at 2.5.5 (no build known)
    tag = _host_build(monkeypatch, "a")
    monkeypatch.setattr(ac, "_session_for", lambda acct, region, purpose: FakeSession(world))
    monkeypatch.setattr(ac, "_session_quota", lambda *a: 10)
    car = ac.AgentCoreCarrier()
    (offer,) = asyncio.run(car.offers(Needs()))
    assert offer.blocked is None
    (h,) = asyncio.run(world.elastic.status())["hives"]
    assert h["up_to_date"] is False and h["image_version"] == "2.5.5"

    assert asyncio.run(world.elastic.reconcile()) == "updated"
    (row,) = _rows(world.db)
    assert row["status"] == "ready" and row["version"] == tag
    _assert_size(world.control.updates[-1], f"{PUBLIC_IMAGE}:{tag}@{DIGEST}")
    (offer,) = asyncio.run(car.offers(Needs()))
    assert offer.blocked is None
    got = asyncio.run(world.elastic.status())
    (h,) = got["hives"]
    assert h["up_to_date"] is True and h["image_version"] == "2.5.5" and got["host_version"] == "2.5.5"
    assert asyncio.run(world.elastic.reconcile()) == "ready"

    # a newer build with no image published: the runtime stays at its image of this version
    newer = _host_build(monkeypatch, "c")
    world.missing_tags.add(newer)
    assert asyncio.run(world.elastic.reconcile()) == f"ready at {tag}: no image for {newer}"
    assert len(world.control.updates) == 1
    (offer,) = asyncio.run(car.offers(Needs()))
    assert offer.blocked is None


def test_a_host_whose_build_has_no_image_turns_on_at_its_version(world, monkeypatch):
    """A Host started from changed source before anyone built its image still gets Elastic
    Workers, on its version's image; the image of its build replaces it once published."""
    tag = _host_build(monkeypatch, "d")
    world.missing_tags.add(tag)
    assert asyncio.run(world.elastic.reconcile()) == "enabled"
    (row,) = _rows(world.db)
    assert row["version"] == "2.5.5"
    assert world.control.creates[0]["agentRuntimeArtifact"]["containerConfiguration"]["containerUri"] == \
        f"{PUBLIC_IMAGE}:2.5.5@{DIGEST}"
    assert asyncio.run(world.elastic.reconcile()) == f"ready at 2.5.5: no image for {tag}"
    world.missing_tags.discard(tag)
    assert asyncio.run(world.elastic.reconcile()) == "updated"
    assert _rows(world.db)[0]["version"] == tag


# ── an offline period never leaves Elastic Workers failed ───────────────────────

def _offline(world, monkeypatch, purposes=("read", "manage", "cleanup")):
    """session_for raises AccountError for *purposes*, as on a Host that lost its network
    (an ada credential that cannot be fetched); returns the working session_for."""
    from core import aws_account
    online = hive_accounts.session_for

    def session_for(acct, region, purpose):
        if purpose in purposes:
            world.sessions.append((acct["id"], region, purpose))
            # what ada answers offline (the account service's host does not resolve)
            raise aws_account.AccountError("ada_failed", "unable to retrieve credentials")
        return online(acct, region, purpose)
    monkeypatch.setattr(hive_accounts, "session_for", session_for)
    return online


def _unreachable_endpoint(url="https://iam.amazonaws.com/"):
    from botocore.exceptions import EndpointConnectionError
    return EndpointConnectionError(endpoint_url=url)


def test_an_offline_round_starts_no_update(world, monkeypatch):
    """A private image repository cannot be read without a session: the round cannot tell
    whether the Host's image exists, so it changes nothing (it used to update toward it)."""
    world.image = PRIVATE_IMAGE
    assert asyncio.run(world.elastic.reconcile()) == "enabled"
    monkeypatch.setattr(ep, "_host_version", lambda: "2.5.6")
    online = _offline(world, monkeypatch)
    did = asyncio.run(world.elastic.reconcile())
    assert did.startswith("ready at 2.5.5: ") and world.control.updates == []
    (row,) = _rows(world.db)
    assert row["status"] == "ready" and row["version"] == "2.5.5" and row["error_message"]
    assert ep._STANDBY_TRIED == set() and not ep._WORKING
    # the network is back: the next round updates, with no person's step
    monkeypatch.setattr(hive_accounts, "session_for", online)
    assert asyncio.run(world.elastic.reconcile()) == "updated"
    (row,) = _rows(world.db)
    assert row["status"] == "ready" and row["version"] == "2.5.6" and row["error_message"] is None


def test_claim_update_refuses_without_a_confirmed_image(world, monkeypatch):
    world.image = PRIVATE_IMAGE
    row = asyncio.run(world.elastic.enable("acct1", REGION))
    monkeypatch.setattr(ep, "_host_version", lambda: "2.5.6")
    online = _offline(world, monkeypatch, ("read",))
    with pytest.raises(ep.ElasticRefused):           # cannot tell: nothing claimed
        asyncio.run(world.elastic.claim_update(row["id"]))
    monkeypatch.setattr(hive_accounts, "session_for", online)
    world.missing_tags.add("2.5.6")
    with pytest.raises(ep.ElasticRefused, match="2.5.6"):   # no image of it: nothing claimed
        asyncio.run(world.elastic.claim_update(row["id"]))
    (row,) = _rows(world.db)
    assert row["status"] == "ready" and row["version"] == "2.5.5" and world.control.updates == []
    assert not ep._WORKING


@pytest.mark.parametrize("where", ["session", "endpoint"])
def test_an_update_that_cannot_reach_aws_before_the_call_leaves_the_row(world, monkeypatch, where):
    """The credentials or an endpoint fail before UpdateAgentRuntime: the runtime was never
    asked to change, so the row keeps its status and version, says why, and no repair is spent."""
    assert asyncio.run(world.elastic.reconcile()) == "enabled"
    monkeypatch.setattr(ep, "_host_version", lambda: "2.5.6")
    if where == "session":
        _offline(world, monkeypatch, ("manage",))
    else:
        def put_role_policy(**kw):
            raise _unreachable_endpoint()
        monkeypatch.setattr(world.iam, "put_role_policy", put_role_policy)
    did = asyncio.run(world.elastic.reconcile())
    assert did.startswith("ready at 2.5.5: ")
    (row,) = _rows(world.db)
    assert row["status"] == "ready" and row["version"] == "2.5.5" and "2.5.6" in row["error_message"]
    assert world.control.updates == [] and ep._STANDBY_TRIED == set() and not ep._WORKING
    # a person's update meanwhile is refused the same way and leaves the row
    with pytest.raises(ep.ElasticUnreachable):
        asyncio.run(world.elastic.update(row["id"], "2.5.6"))
    assert _rows(world.db)[0]["status"] == "ready"
    # a failed row's repair meeting it stays failed, and the repair is not spent
    _force(world.db, row["id"], status="failed")
    did = asyncio.run(world.elastic.reconcile())
    assert did.startswith("failed at 2.5.5: ")
    assert _rows(world.db)[0]["status"] == "failed" and ep._STANDBY_TRIED == set()
    assert world.control.updates == []


def test_a_failed_row_recovers_once_the_account_answers(world, monkeypatch):
    """What an offline round left before this fix: failed, toward an image nobody confirmed.
    Offline rounds spend nothing; the first round with a working account repairs it to the
    image it can confirm (the one the runtime ran), never to the unconfirmed tag."""
    world.image = PRIVATE_IMAGE
    assert asyncio.run(world.elastic.reconcile()) == "enabled"
    (row,) = _rows(world.db)
    monkeypatch.setattr(ep, "_host_version", lambda: "2.5.6")
    world.missing_tags.add("2.5.6")
    _force(world.db, row["id"], status="failed",
           error_message="Update to 2.5.6 failed: unable to retrieve credentials")
    online = _offline(world, monkeypatch)
    for _ in range(2):
        did = asyncio.run(world.elastic.reconcile())
        assert did.startswith("failed at 2.5.5: ") and world.control.updates == []
    assert _rows(world.db)[0]["status"] == "failed" and ep._STANDBY_TRIED == set()
    monkeypatch.setattr(hive_accounts, "session_for", online)
    assert asyncio.run(world.elastic.reconcile()) == "repaired"
    (row,) = _rows(world.db)
    assert row["status"] == "ready" and row["version"] == "2.5.5" and row["error_message"] is None
    assert len(world.control.updates) == 1
    _assert_size(world.control.updates[-1], f"{PRIVATE_IMAGE}:2.5.5@{DIGEST}")
    # once 2.5.6's image is published the ready runtime moves to it
    world.missing_tags.discard("2.5.6")
    assert asyncio.run(world.elastic.reconcile()) == "updated"
    assert _rows(world.db)[0]["version"] == "2.5.6"


def test_an_error_after_the_update_call_still_fails_the_row(world):
    """An endpoint error on UpdateAgentRuntime itself: AWS may have received it, so the row
    is failed as before."""
    row = asyncio.run(world.elastic.enable("acct1", REGION))
    world.control.update_errors = [_unreachable_endpoint("https://bedrock-agentcore-control.amazonaws.com/")]
    with pytest.raises(Exception) as e:
        asyncio.run(world.elastic.update(row["id"], "2.5.6"))
    assert not isinstance(e.value, ep.ElasticUnreachable)
    (row,) = _rows(world.db)
    assert row["status"] == "failed" and row["version"] == "2.5.5" and len(world.control.updates) == 1


def test_a_turn_off_or_turn_on_again_that_cannot_reach_aws_spends_no_repair(world, monkeypatch):
    """The repair of a failed turn-on (no runtime) turns the row off and on again; either step
    meeting an unreachable account leaves the repair to the next round."""
    world.control.create_errors = [_err("ServiceQuotaExceededException", "too many runtimes")]
    with pytest.raises(ClientError):
        asyncio.run(world.elastic.reconcile())
    (row,) = _rows(world.db)
    assert row["status"] == "failed" and row["runtime_arn"] is None
    online = _offline(world, monkeypatch, ("manage", "cleanup"))
    did = asyncio.run(world.elastic.reconcile())             # the turn-off cannot reach AWS
    assert did.startswith("failed at 2.5.5: ")
    (left,) = _rows(world.db)
    assert left["id"] == row["id"] and left["status"] == "failed" and left["error_message"]
    assert ep._STANDBY_TRIED == set() and not ep._WORKING
    monkeypatch.setattr(hive_accounts, "session_for", online)
    real_create_role = world.iam.create_role

    def create_role(**kw):                                    # the turn-on cannot reach IAM
        raise _unreachable_endpoint()
    monkeypatch.setattr(world.iam, "create_role", create_role)
    did = asyncio.run(world.elastic.reconcile())
    assert did.startswith("failed at 2.5.5: ")
    (new,) = _rows(world.db)
    assert new["status"] == "failed" and new["runtime_arn"] is None and new["error_message"]
    assert ep._STANDBY_TRIED == set() and len(world.control.creates) == 1
    monkeypatch.setattr(world.iam, "create_role", real_create_role)
    assert asyncio.run(world.elastic.reconcile()) == "enabled again"
    (ready,) = _rows(world.db)
    assert ready["status"] == "ready" and len(world.control.creates) == 2


@pytest.mark.parametrize("released", ["bare", "build"])
def test_the_released_image_is_used_when_the_host_cannot_have_its_own(world, monkeypatch, released):
    """A Host built from source, its image of its own build not makeable (a cached build
    failure) and SwarmAI's private repository holding neither its build nor its version: the
    released image of its build, else of its version, is used (checked before the cached
    reason), and the setting goes back to the released repository."""
    from hive import host_artifacts as ha
    assert asyncio.run(world.elastic.reconcile()) == "enabled"
    (row,) = _rows(world.db)
    _force(world.db, row["id"], version="2.5.4")             # the runtime is on an older release
    tag = _host_build(monkeypatch, "e")
    monkeypatch.setattr(ep, "configured_image", _REAL_CONFIGURED)
    world.config.update({ep.IMAGE_SETTING: PRIVATE_IMAGE, ep.MANAGED_IMAGE_SETTING: PRIVATE_IMAGE})
    world.missing_tags |= {tag, "2.5.5"}                     # SwarmAI's private repository
    held = {"bare": "2.5.5", "build": tag}[released]
    released_path = ep.RELEASED_IMAGE[len(ep.PUBLIC_REGISTRY) + 1:]
    monkeypatch.setattr(ep, "_public_manifest_digest",
                        lambda path, t: DIGEST if (path, t) == (released_path, held) else None)
    monkeypatch.setitem(ha._FAILED, ha._key("image", ACCOUNT, REGION, tag),
                        ("hive/agentcore/build_image.sh failed (exit 1)", ha._now() + 3600))

    def never(*a, **k):
        raise AssertionError("the build failed already: nothing is built again")
    monkeypatch.setattr(ha, "image", never)
    assert asyncio.run(world.elastic.reconcile()) == "updated"
    (row,) = _rows(world.db)
    assert row["status"] == "ready" and row["version"] == held
    assert world.control.updates[-1]["agentRuntimeArtifact"]["containerConfiguration"]["containerUri"] == \
        f"{ep.RELEASED_IMAGE}:{held}@{DIGEST}"
    assert world.config[ep.IMAGE_SETTING] == "" and world.config[ep.MANAGED_IMAGE_SETTING] == ""
    # the next round keeps it there: no update loop
    n = len(world.control.updates)
    did = asyncio.run(world.elastic.reconcile())
    assert did == "ready" if released == "build" else did.startswith(f"ready at 2.5.5: no image for {tag}")
    assert len(world.control.updates) == n



def test_a_turn_off_that_cannot_reach_aws_leaves_the_row(world, monkeypatch):
    """The person turned standby off while the account cannot be reached: the round cannot
    delete the runtime, so the row stays ready (not failed) and a later round turns it off."""
    assert asyncio.run(world.elastic.reconcile()) == "enabled"
    world.config[ep.STANDBY_SETTING] = False
    online = _offline(world, monkeypatch, ("manage", "cleanup"))
    assert asyncio.run(world.elastic.reconcile()) == "off"
    (row,) = _rows(world.db)
    assert row["status"] == "ready" and "Turning off not started" in row["error_message"]
    assert world.control.deletes == [] and not ep._WORKING
    with pytest.raises(ep.ElasticUnreachable):
        asyncio.run(world.elastic.disable(row["id"]))
    assert _rows(world.db)[0]["status"] == "ready"
    monkeypatch.setattr(hive_accounts, "session_for", online)
    assert asyncio.run(world.elastic.reconcile()).startswith("turned off")
    assert _rows(world.db) == [] and world.control.deletes == [RUNTIME_ID]


@pytest.mark.parametrize("kind", ["profile_not_found", "bad_record", "account_mismatch"])
def test_a_lasting_account_error_still_fails_the_row(world, monkeypatch, kind):
    """A setup error no later try changes (the profile is gone, a bad record, credentials of
    another account) is an outcome, not an outage: the update fails the row as before."""
    from core import aws_account
    assert asyncio.run(world.elastic.reconcile()) == "enabled"
    monkeypatch.setattr(ep, "_host_version", lambda: "2.5.6")
    online = hive_accounts.session_for

    def session_for(acct, region, purpose):
        if purpose == "manage":
            if kind == "account_mismatch":
                raise aws_account.AccountMismatch(ACCOUNT, "999999999999")
            raise aws_account.AccountError(kind, "the setup is broken")
        return online(acct, region, purpose)
    monkeypatch.setattr(hive_accounts, "session_for", session_for)
    with pytest.raises(aws_account.AccountError):
        asyncio.run(world.elastic.reconcile())
    (row,) = _rows(world.db)
    assert row["status"] == "failed" and "could not be reached" not in row["error_message"]


def test_the_unreachable_note_goes_once_the_account_answers(world, monkeypatch):
    """The note an offline round left is cleared by the first round that reached the account,
    also when there is still nothing to update to, and by a round with nothing to change."""
    world.image = PRIVATE_IMAGE
    assert asyncio.run(world.elastic.reconcile()) == "enabled"
    (row,) = _rows(world.db)
    monkeypatch.setattr(ep, "_host_version", lambda: "2.5.6")
    world.missing_tags.add("2.5.6")
    online = _offline(world, monkeypatch)
    asyncio.run(world.elastic.reconcile())
    assert ep.UNREACHABLE_NOTE in _rows(world.db)[0]["error_message"]
    monkeypatch.setattr(hive_accounts, "session_for", online)
    assert asyncio.run(world.elastic.reconcile()) == "no image for 2.5.6"
    assert _rows(world.db)[0]["error_message"] is None
    # a person's update that could not start, on a row the standby has nothing to change on
    monkeypatch.setattr(ep, "_host_version", lambda: "2.5.5")
    _offline(world, monkeypatch, ("manage",))
    with pytest.raises(ep.ElasticUnreachable):
        asyncio.run(world.elastic.update(row["id"], "2.5.5"))
    assert ep.UNREACHABLE_NOTE in _rows(world.db)[0]["error_message"]
    assert asyncio.run(world.elastic.reconcile()) == "ready"
    assert _rows(world.db)[0]["error_message"] is None


def test_an_unreachable_reason_never_carries_the_underlying_text(world, monkeypatch):
    """What a credential process printed (paths, user names) stays in the daemon log: the row,
    the route's 409 and the round's result name the cause's type and kind only."""
    from botocore.exceptions import CredentialRetrievalError
    from core import aws_account
    from fastapi import HTTPException
    from routers import hive as hive_router
    marker = "/Users/someone/.ada/SECRET-MARKER"
    world.image = PRIVATE_IMAGE
    assert asyncio.run(world.elastic.reconcile()) == "enabled"
    (row,) = _rows(world.db)
    monkeypatch.setattr(ep, "_host_version", lambda: "2.5.6")

    def describe_images(**kw):
        raise CredentialRetrievalError(provider="custom-process", error_msg=marker)
    monkeypatch.setattr(world.ecr, "describe_images", describe_images)
    did = asyncio.run(world.elastic.reconcile())
    assert marker not in did and "CredentialRetrievalError" in did
    assert marker not in _rows(world.db)[0]["error_message"]
    monkeypatch.setattr(hive_router, "_require_desktop", lambda: None)
    monkeypatch.setattr(hive_router, "_elastic", world.elastic)
    with pytest.raises(HTTPException) as e:
        asyncio.run(hive_router.elastic_update(row["id"], None))
    assert e.value.status_code == 409 and marker not in str(e.value.detail)
    assert ep.UNREACHABLE_NOTE in str(e.value.detail)
    # an account error's message is not shown either, only its kind
    online = hive_accounts.session_for

    def session_for(acct, region, purpose):
        if purpose == "manage":
            raise aws_account.AccountError("ada_failed", marker)
        return online(acct, region, purpose)
    monkeypatch.setattr(hive_accounts, "session_for", session_for)
    with pytest.raises(ep.ElasticUnreachable) as e2:
        asyncio.run(world.elastic.update(row["id"], "2.5.5"))
    assert marker not in str(e2.value) and "ada_failed" in str(e2.value)
    assert marker not in _rows(world.db)[0]["error_message"]
