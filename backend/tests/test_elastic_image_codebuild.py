"""The Elastic image of a Host build nobody published is built by CodeBuild in the person's AWS
account (hive/host_artifacts.image, hive/elastic_image_build), not on the Host.

No AWS, docker or network: STS, IAM, CodeBuild, CloudWatch Logs, S3 and ECR are fakes at the
boundary; the buildspec's script is run with a fake aws CLI and docker.

Questions:
- are the project and its role created once, and reused by a later build;
- does a build that succeeds make image() return the repository, with no process started on
  the Host and the build followed until it ended;
- does the build take exactly the bucket's package of the Host's build (its key and the sha256
  its build.json names), refuse any other object before docker runs, and run the package's own
  build_image.sh --push;
- does no AWS credential reach the build or its inputs;
- does a failed build keep its real reason (the failing log line, else the phase's message);
- is a missing permission named before anything is created, and tried again soon, so a
  granted permission is picked up by a later round; is a refused call named the same way;
- is a build that never ends given up on, a running build of the same package followed after
  a restart, a new role waited for while IAM propagates it, and a project or role of
  SwarmAI's name that SwarmAI did not make refused.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest
import yaml

from core import aws_permissions as ap
from core import build_identity as bi
from hive import elastic_image_build as eib
from hive import host_artifacts as ha

_REAL_TOOL = bi._tool()
VERSION = "9.9.9"
ACCOUNT = "123456789012"
REGION = "us-east-1"
BUCKET = f"swarmai-hive-{ACCOUNT}-{REGION}"
PKG_NAME = f"swarmai-hive-v{VERSION}-linux-arm64.tar.gz"
PKG_KEY = f"v{VERSION}/{PKG_NAME}"
CALLER = f"arn:aws:iam::{ACCOUNT}:user/someone"
#: a value that stands for the Host's own credentials in its environment (never a real one)
MARKER = "local-credential-marker"


def _ident(c: str) -> dict:
    d = {"commit": c * 40, "digest": c * 64}
    d["id"] = _REAL_TOOL.make_id(d["commit"], d["digest"])
    return d


HOST = _ident("a")
TAG = bi.image_tag(VERSION, HOST["id"])
URI = f"{ACCOUNT}.dkr.ecr.{REGION}.amazonaws.com/{ha.MANAGED_REPO}"


class ClientError(Exception):
    def __init__(self, code: str, message: str = "no"):
        super().__init__(f"{code}: {message}")
        self.response = {"Error": {"Code": code, "Message": message}}


# ── fakes at the boundary ────────────────────────────────────────────────────

class World:
    """One AWS account: every call is recorded in ``calls`` as (service, operation)."""

    def __init__(self, package: bytes = b"the package of the Host's build"):
        self.calls: list[tuple[str, str]] = []
        self.denied: set[str] = set()          # actions the identity's policy does not allow
        self.simulate_error: str | None = None
        self.refuse: dict[str, str] = {}       # operation -> error code it raises
        self.boundary = None                    # the account's SwarmAI boundary document
        self.roles: dict[str, dict] = {}
        self.role_policies: list[dict] = []
        self.projects: dict[str, dict] = {}
        self.created_projects: list[dict] = []
        self.updated_projects: list[dict] = []
        self.propagating = 0                    # CreateProject refusals before IAM propagated
        self.builds: dict[str, dict] = {}
        self.started: list[dict] = []
        self.statuses: list[str] = ["IN_PROGRESS", "SUCCEEDED"]
        self.log_lines: list[str] | None = ["[agentcore-image] done"]
        self.pushed: set[str] = set()
        self.repo = None
        sha = hashlib.sha256(package).hexdigest()
        self.objects = {PKG_KEY: package, f"v{VERSION}/checksums.txt": f"{sha}  {PKG_NAME}\n".encode(),
                        f"v{VERSION}/build.json": json.dumps({**HOST, "package_sha256": sha}).encode()}
        self.puts: list[str] = []
        self.sha = sha

    def _call(self, service: str, op: str) -> None:
        self.calls.append((service, op))
        if op in self.refuse:
            raise ClientError(self.refuse[op])

    def client(self, name, region_name=None, **kw):
        return {"sts": _Sts, "iam": _Iam, "codebuild": _CodeBuild, "logs": _Logs, "s3": _S3,
                "ecr": _Ecr}[name](self)

    def made(self) -> list[tuple[str, str]]:
        """Every call that creates or changes something in the account."""
        writes = ("create_", "put_", "update_", "start_", "tag_")
        return [c for c in self.calls if c[1].startswith(writes)]


class _Svc:
    service = ""

    def __init__(self, world: World):
        self.w = world

    def _c(self, op: str) -> None:
        self.w._call(self.service, op)


class _Sts(_Svc):
    service = "sts"

    def get_caller_identity(self):
        self._c("get_caller_identity")
        return {"Arn": CALLER, "Account": ACCOUNT}


class _Iam(_Svc):
    service = "iam"

    def simulate_principal_policy(self, **kw):
        self._c("simulate_principal_policy")
        if self.w.simulate_error:
            raise ClientError(self.w.simulate_error)
        assert kw["PolicySourceArn"] == CALLER
        return {"EvaluationResults": [{"EvalActionName": a, "EvalDecision":
                                       "implicitDeny" if a in self.w.denied else "allowed"}
                                      for a in kw["ActionNames"]]}

    def get_policy(self, PolicyArn):
        self._c("get_policy")
        if self.w.boundary is None:
            raise ClientError("NoSuchEntity")
        return {"Policy": {"DefaultVersionId": "v1", "Arn": PolicyArn}}

    def get_policy_version(self, PolicyArn, VersionId):
        self._c("get_policy_version")
        return {"PolicyVersion": {"Document": self.w.boundary}}

    def get_role(self, RoleName):
        self._c("get_role")
        if RoleName not in self.w.roles:
            raise ClientError("NoSuchEntity")
        return {"Role": self.w.roles[RoleName]}

    def create_role(self, RoleName, AssumeRolePolicyDocument, Description, Tags, **kw):
        self._c("create_role")
        self.w.roles[RoleName] = {"RoleName": RoleName, "Tags": Tags, "Trust": json.loads(AssumeRolePolicyDocument)}
        if kw.get("PermissionsBoundary"):
            self.w.roles[RoleName]["PermissionsBoundary"] = {"PermissionsBoundaryArn": kw["PermissionsBoundary"]}
        return {"Role": self.w.roles[RoleName]}

    def update_assume_role_policy(self, RoleName, PolicyDocument):
        self._c("update_assume_role_policy")
        self.w.roles[RoleName]["Trust"] = json.loads(PolicyDocument)

    def put_role_permissions_boundary(self, RoleName, PermissionsBoundary):
        self._c("put_role_permissions_boundary")
        self.w.roles[RoleName]["PermissionsBoundary"] = {"PermissionsBoundaryArn": PermissionsBoundary}

    def put_role_policy(self, RoleName, PolicyName, PolicyDocument):
        self._c("put_role_policy")
        self.w.role_policies.append({"role": RoleName, "name": PolicyName, "doc": json.loads(PolicyDocument)})


class _CodeBuild(_Svc):
    service = "codebuild"

    def batch_get_projects(self, names):
        self._c("batch_get_projects")
        return {"projects": [self.w.projects[n] for n in names if n in self.w.projects]}

    def create_project(self, **kw):
        self._c("create_project")
        if self.w.propagating:
            self.w.propagating -= 1
            raise ClientError("InvalidInputException", "CodeBuild is not authorized to perform: sts:AssumeRole "
                                                      f"on arn:aws:iam::{ACCOUNT}:role/x")
        self.w.projects[kw["name"]] = dict(kw)
        self.w.created_projects.append(kw)
        return {"project": kw}

    def update_project(self, **kw):
        self._c("update_project")
        self.w.projects[kw["name"]] = {**self.w.projects[kw["name"]], **kw}
        self.w.updated_projects.append(kw)
        return {"project": kw}

    def list_builds_for_project(self, projectName, sortOrder):
        self._c("list_builds_for_project")
        return {"ids": list(reversed(list(self.w.builds)))}

    def start_build(self, projectName, buildspecOverride, environmentVariablesOverride, **kw):
        self._c("start_build")
        assert projectName == eib.PROJECT_NAME and not kw
        bid = f"{eib.PROJECT_NAME}:build-{len(self.w.started) + 1}"
        build = {"id": bid, "buildStatus": "IN_PROGRESS", "phases": [],
                 "environment": {"environmentVariables": environmentVariablesOverride},
                 "logs": {"groupName": eib.LOG_GROUP, "streamName": bid.split(":")[1]}}
        self.w.builds[bid] = build
        self.w.started.append({"buildspec": buildspecOverride, "env": environmentVariablesOverride})
        return {"build": dict(build)}

    def batch_get_builds(self, ids):
        self._c("batch_get_builds")
        out = []
        for bid in ids:
            build = self.w.builds[bid]
            if build["buildStatus"] == "IN_PROGRESS" and len(ids) == 1 and self.w.statuses:
                build["buildStatus"] = self.w.statuses.pop(0)
                if build["buildStatus"] == "SUCCEEDED":
                    env = {v["name"]: v["value"] for v in build["environment"]["environmentVariables"]}
                    self.w.pushed.add(env["SWARM_IMAGE_TAG"])
            out.append(dict(build))
        return {"builds": out}


class _Logs(_Svc):
    service = "logs"

    def get_log_events(self, logGroupName, logStreamName, startFromHead, limit):
        self._c("get_log_events")
        assert logGroupName == eib.LOG_GROUP and startFromHead is False
        if self.w.log_lines is None:
            raise ClientError("ResourceNotFoundException")
        return {"events": [{"message": ln + "\n"} for ln in self.w.log_lines]}


class _S3(_Svc):
    service = "s3"

    def head_bucket(self, Bucket, **kw):
        self._c("head_bucket")
        if Bucket != BUCKET:
            raise ClientError("404")
        return {}

    def create_bucket(self, Bucket, **kw):
        self._c("create_bucket")
        return {}

    def put_public_access_block(self, **kw):
        self._c("put_public_access_block")

    def get_object(self, Bucket, Key, **kw):
        self._c("get_object")
        assert Bucket == BUCKET and kw.get("ExpectedBucketOwner") == ACCOUNT
        if Key not in self.w.objects:
            raise ClientError("NoSuchKey")
        return {"Body": io.BytesIO(self.w.objects[Key])}

    def put_object(self, Bucket, Key, Body, **kw):
        self._c("put_object")
        self.w.objects[Key] = Body
        self.w.puts.append(Key)


class _Ecr(_Svc):
    service = "ecr"

    def describe_repositories(self, repositoryNames):
        self._c("describe_repositories")
        if self.w.repo is None:
            raise ClientError("RepositoryNotFoundException")
        return {"repositories": [self.w.repo]}

    def create_repository(self, repositoryName, imageTagMutability, tags):
        self._c("create_repository")
        self.w.repo = {"repositoryUri": f"{ACCOUNT}.dkr.ecr.{REGION}.amazonaws.com/{repositoryName}"}
        return {"repository": self.w.repo}

    def describe_images(self, repositoryName, imageIds):
        self._c("describe_images")
        return {"imageDetails": [{}] if imageIds[0]["imageTag"] in self.w.pushed else []}


@pytest.fixture
def world(monkeypatch, tmp_path):
    """This Host runs build HOST of VERSION; the account's bucket holds its package; polls do
    not wait; no process may be started on the Host."""
    saved = list(bi._CACHE)
    bi._CACHE[:] = [True, HOST]
    monkeypatch.setattr(ha, "POLL_S", 0)
    monkeypatch.setattr(ha, "_db_path", lambda: tmp_path / "unused.db")
    monkeypatch.setattr(eib, "_sleep", lambda s: None)

    def no_process(*a, **k):
        raise AssertionError(f"the Host started a process: {a[:1]}")
    monkeypatch.setattr(subprocess, "run", no_process)
    monkeypatch.setattr(subprocess, "Popen", no_process)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", no_process)
    yield World()
    bi._CACHE[:] = saved


def _ask(world: World, times: int = 2) -> list:
    """*times* asks for the image in one event loop, each after the build the one before started
    ended: the repository each returned, or the Building / Unavailable it raised."""
    async def go():
        got = []
        for _ in range(times):
            try:
                got.append(await ha.image(world, ACCOUNT, REGION, VERSION, HOST["id"]))
            except (ha.Building, ha.Unavailable) as e:
                got.append(e)
            await ha.settle()
        return got
    return asyncio.run(go())


def _role() -> str:
    return eib.role_name(REGION)


# ── tests ────────────────────────────────────────────────────────────────────

def test_a_build_that_succeeds_returns_the_repository(world):
    first, second = _ask(world)
    assert isinstance(first, ha.Building) and "CodeBuild" in str(first)
    assert second == URI
    # followed until it ended: one poll IN_PROGRESS, one SUCCEEDED
    assert world.statuses == [] and world.calls.count(("codebuild", "batch_get_builds")) == 2
    assert len(world.started) == 1 and TAG in world.pushed
    # the package was already the Host's build in the bucket: nothing uploaded again
    assert world.puts == []
    # a later ask builds nothing
    n = len(world.calls)
    assert _ask(world, 1) == [URI] and len(world.calls) == n


def test_project_and_role_are_created_once(world):
    assert _ask(world)[1] == URI
    ha._DONE.clear()
    world.pushed.clear()                       # the image is gone: built again
    world.statuses = ["SUCCEEDED"]
    assert _ask(world)[1] == URI
    assert world.calls.count(("iam", "create_role")) == 1
    assert world.calls.count(("codebuild", "create_project")) == 1
    assert world.updated_projects == [] and len(world.started) == 2
    assert [p["role"] for p in world.role_policies] == [_role(), _role()]   # its policy written again

    role = world.roles[_role()]
    assert {"Key": "swarmai:managed", "Value": "true"} in role["Tags"]
    trust, = role["Trust"]["Statement"]
    assert trust["Principal"] == {"Service": "codebuild.amazonaws.com"}
    assert trust["Condition"]["StringEquals"] == {"aws:SourceAccount": ACCOUNT}
    assert trust["Condition"]["ArnLike"]["aws:SourceArn"].endswith(f":{ACCOUNT}:project/{eib.PROJECT_NAME}")
    project, = world.created_projects
    assert project["environment"]["type"] == "ARM_CONTAINER" and project["environment"]["privilegedMode"] is True
    assert project["serviceRole"] == f"arn:aws:iam::{ACCOUNT}:role/{_role()}"
    assert project["source"]["type"] == "NO_SOURCE" and project["tags"] == [eib.MANAGED]
    assert project["logsConfig"]["cloudWatchLogs"]["groupName"] == eib.LOG_GROUP
    # least privilege: the bucket's release objects, the one repository, its own log group
    policy = world.role_policies[0]["doc"]
    resources = {r for st in policy["Statement"] for r in ([st["Resource"]] if isinstance(st["Resource"], str)
                                                           else st["Resource"])}
    assert resources == {f"arn:aws:s3:::{BUCKET}/v*", "*",
                         f"arn:aws:ecr:{REGION}:{ACCOUNT}:repository/{ha.MANAGED_REPO}",
                         f"arn:aws:logs:{REGION}:{ACCOUNT}:log-group:{eib.LOG_GROUP}",
                         f"arn:aws:logs:{REGION}:{ACCOUNT}:log-group:{eib.LOG_GROUP}:*"}
    star, = [st for st in policy["Statement"] if st["Resource"] == "*"]
    assert star["Action"] == ["ecr:GetAuthorizationToken"]


def test_a_project_with_other_settings_is_updated_and_one_not_swarmais_is_refused(world):
    role_arn = f"arn:aws:iam::{ACCOUNT}:role/{_role()}"
    world.projects[eib.PROJECT_NAME] = {**eib.project_settings(role_arn), "tags": [eib.MANAGED],
                                        "environment": {**eib.ENVIRONMENT, "computeType": "BUILD_GENERAL1_LARGE"}}
    assert _ask(world)[1] == URI
    assert len(world.updated_projects) == 1 and world.created_projects == []
    assert world.updated_projects[0]["environment"] == eib.ENVIRONMENT

    ha._DONE.clear()
    world.pushed.clear()
    world.projects[eib.PROJECT_NAME]["tags"] = []
    got = _ask(world)[1]
    assert isinstance(got, ha.Unavailable) and "SwarmAI did not make" in str(got)
    assert len(world.started) == 1


def test_a_role_of_that_name_swarmai_did_not_make_is_refused(world):
    world.roles[_role()] = {"RoleName": _role(), "Tags": []}
    got = _ask(world)[1]
    assert isinstance(got, ha.Unavailable) and f"{_role()} exists that SwarmAI did not make" in str(got)
    assert ("iam", "put_role_policy") not in world.calls and world.started == []


def test_the_build_is_given_the_bucket_package_by_its_sha(world):
    assert _ask(world)[1] == URI
    env = {v["name"]: v["value"] for v in world.started[0]["env"]}
    assert all(v["type"] == "PLAINTEXT" for v in world.started[0]["env"])
    assert env == {"SWARM_ACCOUNT": ACCOUNT, "SWARM_BUCKET": BUCKET, "SWARM_PACKAGE_KEY": PKG_KEY,
                   "SWARM_PACKAGE_SHA256": world.sha, "SWARM_VERSION": VERSION, "SWARM_IMAGE_TAG": TAG,
                   "SWARM_IMAGE_REPO": URI}
    assert world.started[0]["buildspec"] == eib.BUILDSPEC


def test_no_credential_reaches_the_build(world, monkeypatch, caplog):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIAEXAMPLEEXAMPLE")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", MARKER)
    monkeypatch.setenv("AWS_SESSION_TOKEN", MARKER + "-token")
    caplog.set_level("DEBUG")
    assert _ask(world)[1] == URI
    started, = world.started
    names = {v["name"] for v in started["env"]}
    assert all(n.startswith("SWARM_") for n in names)
    text = json.dumps(started) + json.dumps(world.created_projects) + caplog.text
    for value in ("AKIAEXAMPLEEXAMPLE", MARKER):
        assert value not in text
    for word in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        assert word not in eib.BUILDSPEC


def test_a_failed_build_keeps_its_log_reason(world):
    world.statuses = ["FAILED"]
    world.log_lines = [
        "[Container] 2026/12/17 10:00:00.1 Running command set -euo pipefail",
        "#11 217.2 ERROR: dnf gave up on chromium-libs after 200 s",
        "#11 ERROR: process \"/bin/sh -c dnf install\" did not complete successfully: exit code: 1",
        "[Container] 2026/12/17 10:04:00.1 Command did not exit successfully exit status 1",
        "[Container] 2026/12/17 10:04:00.2 Phase context status code: COMMAND_EXECUTION_ERROR Message: Error",
    ]
    got = _ask(world)[1]
    assert isinstance(got, ha.Unavailable)
    why = str(got)
    assert "ended FAILED" in why and "dnf gave up on chromium-libs after 200 s" in why
    assert "COMMAND_EXECUTION_ERROR" not in why
    until = ha._FAILED[ha._key("image", ACCOUNT, REGION, TAG)][1]
    assert until - ha._now() > ha.RETRY_SOON_S                    # a failed build: RETRY_AFTER_S
    assert len(world.started) == 1 and _ask(world, 1)[0].args[0] == why    # not built again meanwhile
    assert len(world.started) == 1


def test_a_failure_with_no_readable_log_says_the_phase(world):
    world.statuses = ["FAILED"]
    world.log_lines = None

    real = world.client

    def client(name, region_name=None, **kw):
        c = real(name, region_name, **kw)
        if name == "codebuild":
            get = c.batch_get_builds

            def batch_get_builds(ids):
                out = get(ids)
                for b in out["builds"]:
                    b["phases"] = [{"phaseType": "SUBMITTED", "phaseStatus": "SUCCEEDED"},
                                   {"phaseType": "PROVISIONING", "phaseStatus": "FAILED",
                                    "contexts": [{"message": "ARM_CONTAINER is not available in this region"}]}]
                return out
            c.batch_get_builds = batch_get_builds
        return c
    world.client = client
    got = _ask(world)[1]
    assert isinstance(got, ha.Unavailable)
    assert "PROVISIONING: ARM_CONTAINER is not available in this region" in str(got)


def test_a_missing_permission_is_named_before_anything_is_created(world, monkeypatch):
    world.denied = {"codebuild:CreateProject", "iam:PassRole"}
    got = _ask(world)[1]
    assert isinstance(got, ha.Unavailable)
    why = str(got)
    assert "codebuild:CreateProject" in why and "iam:PassRole" in why and "Copy template" in why
    assert world.made() == [] and world.started == []               # nothing made, the repository neither
    until = ha._FAILED[ha._key("image", ACCOUNT, REGION, TAG)][1]
    assert until - ha._now() <= ha.RETRY_SOON_S
    # named once: nothing is asked again while the reason lasts
    n = len(world.calls)
    assert str(_ask(world, 1)[0]) == why and len(world.calls) == n
    # the person adds the permission: a later round goes on by itself
    world.denied = set()
    later = ha._now() + ha.RETRY_SOON_S + 1
    monkeypatch.setattr(ha, "_now", lambda: later)
    assert _ask(world)[1] == URI


def test_a_boundary_older_than_the_image_build_is_named(world):
    current = ap.boundary_policy(ACCOUNT)
    world.boundary = {"Version": "2012-10-17",
                      "Statement": [st for st in current["Statement"] if not st["Sid"].startswith("ImageBuild")]}
    got = _ask(world)[1]
    assert isinstance(got, ha.Unavailable) and "SwarmAI-Hive-Boundary" in str(got)
    assert world.started == []
    # the current one: the role is created with it
    ha._FAILED.clear()
    world.boundary = current
    assert _ask(world)[1] == URI
    boundary = f"arn:aws:iam::{ACCOUNT}:policy/SwarmAI-Hive-Boundary"
    assert world.roles[_role()]["PermissionsBoundary"] == {"PermissionsBoundaryArn": boundary}
    assert ("iam", "put_role_permissions_boundary") not in world.calls


def test_a_role_made_before_the_account_had_its_boundary_is_given_it(world):
    tags = [{"Key": "swarmai:managed", "Value": "true"}, {"Key": eib.ROLE_TAG, "Value": REGION}]
    world.roles[_role()] = {"RoleName": _role(), "Tags": tags}
    world.boundary = ap.boundary_policy(ACCOUNT)
    assert _ask(world)[1] == URI
    boundary = f"arn:aws:iam::{ACCOUNT}:policy/SwarmAI-Hive-Boundary"
    assert world.roles[_role()]["PermissionsBoundary"] == {"PermissionsBoundaryArn": boundary}
    assert ("iam", "create_role") not in world.calls
    # before the policy is written under it
    assert world.calls.index(("iam", "put_role_permissions_boundary")) < world.calls.index(("iam", "put_role_policy"))


@pytest.mark.parametrize("op, step", [("create_project", f"create or update the CodeBuild project {eib.PROJECT_NAME}"),
                                      ("batch_get_builds", "read the CodeBuild build")])
def test_a_refused_call_is_named_and_retried_soon(world, op, step):
    world.simulate_error = "AccessDenied"           # the check cannot tell: not a reason to refuse
    world.refuse = {op: "AccessDeniedException"}
    got = _ask(world)[1]
    assert isinstance(got, ha.Unavailable)
    why = str(got)
    assert step in why and "AccessDeniedException" in why
    until = ha._FAILED[ha._key("image", ACCOUNT, REGION, TAG)][1]
    assert until - ha._now() <= ha.RETRY_SOON_S
    assert len(world.started) == (1 if op == "batch_get_builds" else 0)


def test_a_build_that_never_ends_is_given_up(world, monkeypatch):
    world.statuses = ["IN_PROGRESS"] * 5
    monkeypatch.setattr(ha, "HANG_GUARD_S", 0)
    got = _ask(world)[1]
    assert isinstance(got, ha.Unavailable) and "did not end within" in str(got)
    assert world.calls.count(("codebuild", "batch_get_builds")) == 1


def test_a_running_build_of_the_same_package_is_followed(world):
    bid = f"{eib.PROJECT_NAME}:already-running"
    env = eib.build_inputs(ACCOUNT, BUCKET, PKG_KEY, world.sha, VERSION, TAG, URI)
    world.builds[bid] = {"id": bid, "buildStatus": "IN_PROGRESS", "environment": {"environmentVariables": env},
                         "logs": {}, "phases": []}
    other = f"{eib.PROJECT_NAME}:another-package"
    world.builds[other] = {"id": other, "buildStatus": "IN_PROGRESS", "logs": {}, "phases": [], "environment": {
        "environmentVariables": eib.build_inputs(ACCOUNT, BUCKET, PKG_KEY, "0" * 64, VERSION, TAG, URI)}}
    assert _ask(world)[1] == URI
    assert world.started == [] and world.builds[bid]["buildStatus"] == "SUCCEEDED"


def test_a_new_role_is_waited_for_while_iam_propagates(world):
    world.propagating = 2
    assert _ask(world)[1] == URI
    assert world.calls.count(("codebuild", "create_project")) == 3 and len(world.created_projects) == 1


def test_a_china_region_builds_nothing(world):
    async def go():
        with pytest.raises(ha.Unavailable) as e:
            await ha.image(world, ACCOUNT, "cn-north-1", VERSION, HOST["id"])
        return str(e.value)
    assert "China region" in asyncio.run(go()) and world.calls == []


# ── the buildspec's own script ───────────────────────────────────────────────

def _package_tar(files: dict) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for path, body in files.items():
            data = body.encode()
            info = tarfile.TarInfo(f"swarmai-hive-v{VERSION}/{path}")
            info.size, info.mode = len(data), 0o755
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _script() -> str:
    spec = yaml.safe_load(eib.BUILDSPEC)
    assert spec["version"] == 0.2 and spec["env"]["shell"] == "bash"
    assert spec["env"]["variables"]["DOCKER_BUILDKIT"] == "1"
    command, = spec["phases"]["build"]["commands"]
    return command


def _codebuild_tar(bin_dir: Path) -> None:
    """The buildspec runs on CodeBuild's Amazon Linux, whose tar is GNU tar (the script uses
    --wildcards): put a GNU tar first on the test's PATH, or skip on a host that has none
    (macOS ships bsdtar, which refuses the option, so the script's run says nothing there)."""
    for name in ("tar", "gtar"):
        path = shutil.which(name)
        if path and "GNU tar" in subprocess.run([path, "--version"], capture_output=True, text=True).stdout:
            if name != "tar":
                (bin_dir / "tar").symlink_to(path)
            return
    pytest.skip("the buildspec runs on CodeBuild's Amazon Linux, whose tar is GNU tar; this host has none")


@pytest.mark.parametrize("matches", [True, False])
def test_the_buildspec_checks_the_package_and_runs_its_own_build_image(tmp_path, matches):
    bin_dir, log = tmp_path / "bin", tmp_path / "calls.log"
    bin_dir.mkdir()
    _codebuild_tar(bin_dir)
    record = ("python3 -c 'import json, os, sys; open(sys.argv[1], \"a\").write(json.dumps({\"tool\": sys.argv[2], "
              "\"argv\": sys.argv[3:], \"stdin\": \"\" if sys.stdin.isatty() else sys.stdin.read(), "
              "\"dist\": sorted(os.listdir(os.environ[\"DIST_DIR\"])) if \"DIST_DIR\" in os.environ else None, "
              "\"sums\": open(os.path.join(os.environ[\"DIST_DIR\"], \"checksums.txt\")).read() "
              "if \"DIST_DIR\" in os.environ else None}) + \"\\n\")'")
    build_image = f"#!/bin/bash\n{record} {log} build_image.sh \"$@\" < /dev/null\n"
    package = _package_tar({"hive/agentcore/build_image.sh": build_image, "hive/agentcore/Dockerfile": "FROM x\n",
                            "hive/agentcore/supervisor.py": "print()\n", "backend/main.py": "print()\n"})
    src = tmp_path / "served.tar.gz"
    src.write_bytes(package)
    # aws: s3api get-object writes the served package to its last argument; ecr prints a password
    (bin_dir / "aws").write_text(
        "#!/bin/bash\n"
        f"{record} {log} aws \"$@\" < /dev/null\n"
        f"if [ \"$1\" = s3api ]; then cp {src} \"${{@: -1}}\"; echo '{{}}'; fi\n"
        "if [ \"$1\" = ecr ]; then echo the-registry-password; fi\n")
    (bin_dir / "docker").write_text(f"#!/bin/bash\n{record} {log} docker \"$@\"\n")
    for tool in ("aws", "docker"):
        (bin_dir / tool).chmod(0o755)
    sha = hashlib.sha256(package).hexdigest() if matches else "0" * 64
    env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "HOME": str(tmp_path), "AWS_REGION": REGION}
    env.update({v["name"]: v["value"] for v in eib.build_inputs(ACCOUNT, BUCKET, PKG_KEY, sha, VERSION, TAG, URI)})
    r = subprocess.run(["bash", "-c", _script()], env=env, capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL)
    calls = [json.loads(ln) for ln in log.read_text().splitlines()] if log.exists() else []
    get = calls[0]
    assert get["tool"] == "aws" and get["argv"][:2] == ["s3api", "get-object"]
    assert get["argv"][get["argv"].index("--bucket") + 1] == BUCKET
    assert get["argv"][get["argv"].index("--key") + 1] == PKG_KEY
    assert get["argv"][get["argv"].index("--expected-bucket-owner") + 1] == ACCOUNT
    if not matches:
        assert r.returncode == 1 and "is not the package the Host uploaded" in r.stderr
        assert [c["tool"] for c in calls] == ["aws"]                      # nothing built, nothing pushed
        return
    assert r.returncode == 0, r.stderr
    login, = [c for c in calls if c["tool"] == "docker"]
    assert login["argv"] == ["login", "--username", "AWS", "--password-stdin",
                             f"{ACCOUNT}.dkr.ecr.{REGION}.amazonaws.com"]
    assert login["stdin"].strip() == "the-registry-password"             # on stdin, never in argv
    build, = [c for c in calls if c["tool"] == "build_image.sh"]
    assert build["argv"] == [VERSION, "--push", URI]
    assert build["dist"] == ["checksums.txt", PKG_NAME] and build["sums"] == f"{sha}  {PKG_NAME}\n"


def test_the_buildspec_takes_only_the_named_files_from_the_package(tmp_path):
    """Members that name another place, or a package without the build files, write nothing
    outside the build's own folder, and the build stops before docker."""
    bin_dir, log = tmp_path / "bin", tmp_path / "calls.log"
    bin_dir.mkdir()
    _codebuild_tar(bin_dir)
    buf = io.BytesIO()
    top = f"swarmai-hive-v{VERSION}"
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name in (f"{top}/hive/agentcore/../../../escape.sh", "/tmp/escape-absolute.sh",
                     f"{top}/hive/agentcore/supervisor.py"):
            info = tarfile.TarInfo(name)
            info.size = 3
            tar.addfile(info, io.BytesIO(b"bad"))
    src = tmp_path / "served.tar.gz"
    src.write_bytes(buf.getvalue())
    (bin_dir / "aws").write_text(f"#!/bin/bash\necho \"$*\" >> {log}\n"
                                 f"if [ \"$1\" = s3api ]; then cp {src} \"${{@: -1}}\"; fi\n")
    (bin_dir / "docker").write_text(f"#!/bin/bash\necho docker \"$*\" >> {log}\n")
    for tool in ("aws", "docker"):
        (bin_dir / tool).chmod(0o755)
    work = tmp_path / "work"
    work.mkdir()
    env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "HOME": str(tmp_path), "TMPDIR": str(work),
           "AWS_REGION": REGION}
    env.update({v["name"]: v["value"] for v in eib.build_inputs(
        ACCOUNT, BUCKET, PKG_KEY, hashlib.sha256(buf.getvalue()).hexdigest(), VERSION, TAG, URI)})
    r = subprocess.run(["bash", "-c", _script()], env=env, capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL, cwd=str(work))
    assert r.returncode == 1 and "carries no hive/agentcore build files" in r.stderr
    assert "docker" not in log.read_text()
    assert not list(tmp_path.rglob("escape*.sh")) and not Path("/tmp/escape-absolute.sh").exists()


def test_an_adopted_role_gets_its_trust_again(world):
    """A role of the build's name with SwarmAI's tags but another trust (someone who may create
    roles made it for their own principal) is given CodeBuild's trust before it is given the
    build's rights."""
    tags = [{"Key": "swarmai:managed", "Value": "true"}, {"Key": eib.ROLE_TAG, "Value": REGION}]
    foreign = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": "sts:AssumeRole",
                                                       "Principal": {"AWS": "arn:aws:iam::999999999999:root"}}]}
    world.roles[_role()] = {"RoleName": _role(), "Tags": tags, "Trust": foreign}
    assert _ask(world)[1] == URI
    assert world.roles[_role()]["Trust"] == eib.trust_policy(ACCOUNT, REGION)
    assert world.calls.index(("iam", "update_assume_role_policy")) < world.calls.index(("iam", "put_role_policy"))


def test_a_role_create_refused_without_a_boundary_names_the_boundary(world):
    """An identity on the permission template may create the role only with the boundary: in an
    account without it, the refusal says to create the boundary, and is tried again soon."""
    world.refuse = {"create_role": "AccessDenied"}
    got = _ask(world)[1]
    assert isinstance(got, ha.Unavailable)
    why = str(got)
    assert "has no SwarmAI-Hive-Boundary" in why and "Copy template" in why
    until = ha._FAILED[ha._key("image", ACCOUNT, REGION, TAG)][1]
    assert until - ha._now() <= ha.RETRY_SOON_S and world.started == []


def test_a_new_roles_first_build_refused_by_its_role_is_tried_again_soon(world, monkeypatch):
    """The role made this round may not have its policy in force when the build uses it: that
    failure is tried again soon; the same failure with a role that already existed is a failed
    build (RETRY_AFTER_S)."""
    assert eib.ROLE_REFUSED in eib.BUILDSPEC
    world.statuses = ["FAILED"]
    world.log_lines = [f"[elastic-image] ERROR: s3://{BUCKET}/{PKG_KEY} could not be read {eib.ROLE_REFUSED}"]
    got = _ask(world)[1]
    assert isinstance(got, ha.Unavailable) and "its role was new" in str(got)
    key = ha._key("image", ACCOUNT, REGION, TAG)
    assert ha._FAILED[key][1] - ha._now() <= ha.RETRY_SOON_S
    world.statuses = ["FAILED"]
    later = ha._now() + ha.RETRY_SOON_S + 1
    monkeypatch.setattr(ha, "_now", lambda: later)
    got = _ask(world)[1]
    assert isinstance(got, ha.Unavailable) and "its role was new" not in str(got)
    assert ha._FAILED[key][1] - later > ha.RETRY_SOON_S and len(world.started) == 2


def test_every_call_matches_the_aws_api_model():
    """The requests hive/elastic_image_build sends, checked by botocore's own clients against the
    IAM, CodeBuild and CloudWatch Logs API models (a parameter or a shape the API does not have
    fails here), with the answers those APIs give."""
    import boto3
    from botocore import UNSIGNED
    from botocore.config import Config
    from botocore.stub import Stubber
    clients, stubs = {}, {}
    for name in ("sts", "iam", "codebuild", "logs"):
        # unsigned: the stubbed calls need no credentials
        clients[name] = boto3.client(name, region_name=REGION, config=Config(signature_version=UNSIGNED))
        stubs[name] = Stubber(clients[name])

    class Session:
        def client(self, name, region_name=None, **kw):
            return clients[name]
    sts, iam, cb, logs = (stubs[n] for n in ("sts", "iam", "codebuild", "logs"))
    sts.add_response("get_caller_identity", {"Account": ACCOUNT, "Arn": CALLER, "UserId": "AIDAEXAMPLE"})
    iam.add_client_error("get_policy", "NoSuchEntity")
    iam.add_client_error("get_role", "NoSuchEntity")
    role = {"Path": "/", "RoleName": _role(), "RoleId": "AROAEXAMPLEEXAMPLE1",
            "Arn": f"arn:aws:iam::{ACCOUNT}:role/{_role()}", "CreateDate": "2026-12-17T00:00:00Z",
            "Tags": [{"Key": "swarmai:managed", "Value": "true"}, {"Key": eib.ROLE_TAG, "Value": REGION}]}
    iam.add_response("create_role", {"Role": role})
    iam.add_response("get_role", {"Role": role})
    iam.add_response("put_role_policy", {})
    role_arn = role["Arn"]
    cb.add_response("batch_get_projects", {"projects": [], "projectsNotFound": [eib.PROJECT_NAME]})
    cb.add_response("create_project", {"project": {"name": eib.PROJECT_NAME}})
    cb.add_response("list_builds_for_project", {})                       # no builds: no "ids" at all
    bid = f"{eib.PROJECT_NAME}:0a1b2c3d"
    cb.add_response("start_build", {"build": {"id": bid, "buildStatus": "IN_PROGRESS"}})
    cb.add_response("batch_get_builds", {"builds": [{"id": bid, "buildStatus": "FAILED",
                                                     "logs": {"groupName": eib.LOG_GROUP, "streamName": "0a1b2c3d"},
                                                     "phases": [{"phaseType": "BUILD", "phaseStatus": "FAILED",
                                                                 "contexts": [{"statusCode": "COMMAND_EXECUTION_ERROR",
                                                                               "message": "exit status 1"}]}]}]})
    logs.add_response("get_log_events", {"events": [{"timestamp": 1, "message": "ERROR: dnf gave up\n"}]})
    for st in stubs.values():
        st.activate()
    sess = Session()
    arn, fresh = eib.ensure_role(sess, ACCOUNT, REGION, BUCKET)
    assert (arn, fresh) == (role_arn, True)
    assert eib.ensure_project(sess, REGION, role_arn, fresh) == "created"
    assert eib.find_running(sess, REGION, TAG, "0" * 64) is None
    assert eib.start(sess, REGION, eib.build_inputs(ACCOUNT, BUCKET, PKG_KEY, "0" * 64, VERSION, TAG, URI)) == bid
    build = eib.get_build(sess, REGION, bid)
    assert eib.build_log(sess, REGION, build) == "ERROR: dnf gave up"
    assert eib.phase_reason(build) == "BUILD: exit status 1"
    for st in stubs.values():
        st.assert_no_pending_responses()

    # a later round: the role and the project exist (the account has its boundary now, the
    # project an older setting): the adopt and update requests, checked the same way
    boundary = f"arn:aws:iam::{ACCOUNT}:policy/SwarmAI-Hive-Boundary"
    sts.add_response("get_caller_identity", {"Account": ACCOUNT, "Arn": CALLER, "UserId": "AIDAEXAMPLE"})
    iam.add_response("get_policy", {"Policy": {"PolicyName": "SwarmAI-Hive-Boundary", "Arn": boundary,
                                               "DefaultVersionId": "v1"}})
    iam.add_response("get_role", {"Role": role})
    iam.add_response("put_role_permissions_boundary", {})
    iam.add_response("update_assume_role_policy", {})
    iam.add_response("put_role_policy", {})
    old = {**eib.project_settings(role_arn), "tags": [eib.MANAGED],
           "environment": {**eib.ENVIRONMENT, "computeType": "BUILD_GENERAL1_LARGE"}}
    cb.add_response("batch_get_projects", {"projects": [old]})
    cb.add_response("update_project", {"project": {"name": eib.PROJECT_NAME}})
    assert eib.ensure_role(sess, ACCOUNT, REGION, BUCKET) == (role_arn, False)
    assert eib.ensure_project(sess, REGION, role_arn, False) == "updated"
    for st in stubs.values():
        st.assert_no_pending_responses()
