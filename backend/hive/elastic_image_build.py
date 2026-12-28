"""The CodeBuild build of the Elastic Workers image, in the person's own AWS account.

A Host built from a source checkout runs a build nobody published, so the Elastic image of
that build is made for it (hive/host_artifacts.image). It is built inside the account the
image goes to, not on the Host: the build downloads system and browser packages, uv and the
pinned Chromium, which takes seconds in AWS and fails on a Host whose download link is slow,
and a local container VM takes gigabytes of the person's memory. The Host only uploads the
Hive package it already has (hive/provisioner._sync_release_to_s3) and follows the build.

What this module makes, once per account and region, and keeps:

- the IAM role ``SwarmAI-ElasticHive-image-<region>`` (``role_name``): trusted only by CodeBuild for
  this account's project (``trust_policy``), tagged ``swarmai:managed``, created with the
  account's SwarmAI permissions boundary when the account has one, and allowed only what the
  build does (``role_policy``): read the Hive bucket's release objects, push to (and read) the
  one ECR repository ``swarmai-hive``, write its own log group;
- the CodeBuild project ``swarmai-elastic-image`` (``PROJECT_NAME``): no source, an arm64
  environment (``ENVIRONMENT``: the AgentCore runtime image is linux/arm64), the role above,
  its own CloudWatch log group (``LOG_GROUP``), tagged ``swarmai:managed``. Updated when its
  settings differ from these (a newer SwarmAI changed them); a project of that name SwarmAI did
  not make is refused, as is such a role.

Every build is started with ``BUILDSPEC`` (sent with each StartBuild, so the Host's own code
always decides the steps) and plain inputs as environment variables (``build_inputs``): the
account, the bucket, the package's key, the sha256 the bucket's build.json names, the
version, the image tag and the repository. None of them is a credential: the build uses its
role, and the ECR password goes to docker on stdin. The buildspec downloads exactly that
object, refuses it unless its sha256 is the one given, takes the package's own
``hive/agentcore`` build files out of it, and runs its ``build_image.sh <version> --push
<repository>``: the tags (``<version>`` and ``<version>-b<build id>``) and the checks in the
image (the Chromium launch check, the library smoke) are the package's own.

All functions here are blocking boto3 calls (callers run them off the event loop); nothing
here decides when to build or what a failure means (hive/host_artifacts does).
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Optional

logger = logging.getLogger(__name__)

PROJECT_NAME = "swarmai-elastic-image"
#: the build's role, one per region (core/aws_permissions.IMAGE_BUILD_ROLE_PREFIX): one of
#: Elastic Workers' roles by name, so the permission template's boundary-bound statements for
#: those make and change it; only passing it (to CodeBuild) is its own
ROLE_PREFIX = "SwarmAI-ElasticHive-image-"
ROLE_POLICY_NAME = "swarmai-elastic-image-build"
#: the region the role was made for (an adopted role must carry it)
ROLE_TAG = "swarmai:image-build-region"
LOG_GROUP = f"/aws/codebuild/{PROJECT_NAME}"
SERVICE = "codebuild.amazonaws.com"
#: the account's private repository the image goes to (hive/host_artifacts.MANAGED_REPO)
IMAGE_REPO = "swarmai-hive"
#: 2 vCPU and 4 GB, the size of the container VM the image was built in on a Host before; a
#: build of about 15 minutes costs a few cents
ENVIRONMENT = {
    "type": "ARM_CONTAINER",
    "image": "aws/codebuild/amazonlinux-aarch64-standard:3.0",
    "computeType": "BUILD_GENERAL1_SMALL",
    "privilegedMode": True,          # the build runs docker
    "imagePullCredentialsType": "CODEBUILD",
}
#: CodeBuild ends a build that runs longer, or waits in its queue longer, by itself
BUILD_TIMEOUT_MIN = 60
QUEUED_TIMEOUT_MIN = 60
#: a newly created role is not assumable by CodeBuild for some seconds (IAM propagates it):
#: CreateProject / UpdateProject say so, and are asked again this many times
PROPAGATION_TRIES = 8
PROPAGATION_WAIT_S = 10.0
#: how many of the project's latest builds are looked at for one already building the image
RECENT_BUILDS = 10
MANAGED = {"key": "swarmai:managed", "value": "true"}

#: what the build's own failure lines say when its role was refused (reading the package,
#: logging in to ECR): a role made moments before may not have its policy in force yet
ROLE_REFUSED = "with the build's role"
#: the build's steps (buildspec 0.2: one shell for every command). Every value comes from the
#: environment variables of ``build_inputs``, always quoted.
BUILDSPEC = """\
version: 0.2
env:
  shell: bash
  variables:
    DOCKER_BUILDKIT: "1"
phases:
  build:
    commands:
      - |
        set -euo pipefail
        fail() { echo "[elastic-image] ERROR: $*" >&2; exit 1; }
        name="swarmai-hive-v${SWARM_VERSION}-linux-arm64.tar.gz"
        work="$(mktemp -d)"
        mkdir -p "${work}/dist" "${work}/src"
        pkg="${work}/dist/${name}"
        aws s3api get-object --bucket "${SWARM_BUCKET}" --key "${SWARM_PACKAGE_KEY}" \\
            --expected-bucket-owner "${SWARM_ACCOUNT}" "${pkg}" > /dev/null \\
          || fail "s3://${SWARM_BUCKET}/${SWARM_PACKAGE_KEY} could not be read with the build's role"
        got="$(sha256sum "${pkg}" | cut -d ' ' -f 1)"
        [ "${got}" = "${SWARM_PACKAGE_SHA256}" ] \\
          || fail "s3://${SWARM_BUCKET}/${SWARM_PACKAGE_KEY} is not the package the Host uploaded (sha256 ${got}, its build.json names ${SWARM_PACKAGE_SHA256})"
        printf '%s  %s\\n' "${SWARM_PACKAGE_SHA256}" "${name}" > "${work}/dist/checksums.txt"
        tar xzf "${pkg}" -C "${work}/src" --strip-components=1 --wildcards --no-wildcards-match-slash \\
            '*/hive/agentcore/build_image.sh' '*/hive/agentcore/Dockerfile' '*/hive/agentcore/supervisor.py' \\
          || fail "the package carries no hive/agentcore build files"
        registry="${SWARM_IMAGE_REPO%%/*}"
        aws ecr get-login-password --region "${AWS_REGION}" \\
          | docker login --username AWS --password-stdin "${registry}" > /dev/null \\
          || fail "docker could not log in to ${registry} with the build's role"
        DIST_DIR="${work}/dist" bash "${work}/src/hive/agentcore/build_image.sh" "${SWARM_VERSION}" --push "${SWARM_IMAGE_REPO}"
        echo "[elastic-image] pushed ${SWARM_IMAGE_REPO}:${SWARM_IMAGE_TAG}"
"""


class BuildRefused(RuntimeError):
    """A role or project of SwarmAI's name exists that SwarmAI did not make; the message says
    what to do and is safe to show."""


class NeedsBoundary(RuntimeError):
    """The identity may not create the build's role, and the account has no SwarmAI
    permissions boundary: SwarmAI's permission template creates roles only with it, so the
    boundary policy is what is missing. The message says what to do."""


_DENIED = ("AccessDenied", "AccessDeniedException", "UnauthorizedOperation")


def _code(exc: BaseException) -> str:
    resp = getattr(exc, "response", None)
    if isinstance(resp, dict):
        return str((resp.get("Error") or {}).get("Code") or "")
    return ""


def _message(exc: BaseException) -> str:
    resp = getattr(exc, "response", None)
    if isinstance(resp, dict):
        return str((resp.get("Error") or {}).get("Message") or "")
    return ""


def _partition(region: str) -> str:
    return "aws-cn" if region.startswith("cn-") else "aws-us-gov" if region.startswith("us-gov-") else "aws"


def role_name(region: str) -> str:
    return f"{ROLE_PREFIX}{region}"


def project_arn(account: str, region: str) -> str:
    return f"arn:{_partition(region)}:codebuild:{region}:{account}:project/{PROJECT_NAME}"


def trust_policy(account: str, region: str) -> dict:
    """CodeBuild may take the role only for this account's project (confused deputy)."""
    return {"Version": "2012-10-17", "Statement": [{
        "Effect": "Allow", "Principal": {"Service": SERVICE}, "Action": "sts:AssumeRole",
        "Condition": {"StringEquals": {"aws:SourceAccount": account},
                      "ArnLike": {"aws:SourceArn": project_arn(account, region)}}}]}


def role_policy(account: str, region: str, bucket: str) -> dict:
    """What the build may do: read the bucket's release objects (``v<version>/...``), log in
    to ECR and push to (and read) the one repository, write its own log group. The SwarmAI
    boundary allows the same (core/aws_permissions boundary_policy, ``ImageBuild*``)."""
    p = _partition(region)
    group = f"arn:{p}:logs:{region}:{account}:log-group:{LOG_GROUP}"
    return {"Version": "2012-10-17", "Statement": [
        {"Sid": "Package", "Effect": "Allow", "Action": ["s3:GetObject"],
         "Resource": [f"arn:{p}:s3:::{bucket}/v*"]},
        {"Sid": "ImageToken", "Effect": "Allow", "Action": ["ecr:GetAuthorizationToken"], "Resource": "*"},
        {"Sid": "ImagePush", "Effect": "Allow",
         "Action": ["ecr:BatchCheckLayerAvailability", "ecr:InitiateLayerUpload", "ecr:UploadLayerPart",
                    "ecr:CompleteLayerUpload", "ecr:PutImage", "ecr:BatchGetImage",
                    "ecr:GetDownloadUrlForLayer"],
         "Resource": [f"arn:{p}:ecr:{region}:{account}:repository/{IMAGE_REPO}"]},
        {"Sid": "Logs", "Effect": "Allow",
         "Action": ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"],
         "Resource": [group, f"{group}:*"]},
    ]}


def ensure_role(session: Any, account: str, region: str, bucket: str) -> tuple[str, bool]:
    """``(the role's ARN, whether it was created now)``: created when missing (with the
    account's SwarmAI boundary when it has one), its policy written again either way. A role
    that already exists is taken only when SwarmAI made it for this region (its tags), and is
    given the account's boundary (one made before the account had it) and its trust again
    (CodeBuild for this project only, whatever trust it had), before its policy is written: a
    role of that name made by someone else cannot gain the build's rights for its own
    principal. A role SwarmAI did not make raises BuildRefused; a create refused in an account
    without the boundary raises NeedsBoundary."""
    from hive.provisioner import MANAGED_TAG, _boundary_arn
    iam = session.client("iam")
    name = role_name(region)
    created = False
    boundary = _boundary_arn(session, iam)
    try:
        role = iam.get_role(RoleName=name).get("Role") or {}
    except Exception as exc:  # noqa: BLE001 — classified
        if _code(exc) != "NoSuchEntity":
            raise
        kwargs: dict[str, Any] = {"PermissionsBoundary": boundary} if boundary else {}
        try:
            iam.create_role(RoleName=name, AssumeRolePolicyDocument=json.dumps(trust_policy(account, region)),
                            Description=f"SwarmAI: builds the Elastic Workers image in {region} (CodeBuild)",
                            Tags=[MANAGED_TAG, {"Key": ROLE_TAG, "Value": region}], **kwargs)
            created = True
            logger.info("elastic image build: created the IAM role %s", name)
        except Exception as exc2:  # noqa: BLE001 — made meanwhile (another Host of this account)
            if _code(exc2) in _DENIED and not boundary:
                from core.aws_permissions import BOUNDARY_NAME
                raise NeedsBoundary(
                    f"the AWS account from Settings may not create the IAM role {name} ({_code(exc2)}), and the "
                    f"account has no {BOUNDARY_NAME}: SwarmAI's permission template creates roles only with "
                    "it, so create that policy from the template's boundary document (Settings › "
                    "Account and model › For an administrator › Copy template); the next round builds it by itself") from None
            if _code(exc2) != "EntityAlreadyExists":
                raise
        role = iam.get_role(RoleName=name).get("Role") or {}
    tags = {t.get("Key"): t.get("Value") for t in role.get("Tags") or []}
    if tags.get(MANAGED_TAG["Key"]) != MANAGED_TAG["Value"] or tags.get(ROLE_TAG) != region:
        raise BuildRefused(f"An IAM role named {name} exists that SwarmAI did not make for the Elastic "
                           "image build: delete or rename it, and the next build makes its own.")
    if boundary and (role.get("PermissionsBoundary") or {}).get("PermissionsBoundaryArn") != boundary:
        iam.put_role_permissions_boundary(RoleName=name, PermissionsBoundary=boundary)
    if not created:
        iam.update_assume_role_policy(RoleName=name, PolicyDocument=json.dumps(trust_policy(account, region)))
    iam.put_role_policy(RoleName=name, PolicyName=ROLE_POLICY_NAME,
                        PolicyDocument=json.dumps(role_policy(account, region, bucket)))
    return f"arn:{_partition(region)}:iam::{account}:role/{name}", created


def project_settings(role_arn: str) -> dict:
    """The project's settings, as CreateProject / UpdateProject take them."""
    return {"name": PROJECT_NAME,
            "description": "SwarmAI: builds the Elastic Workers image of a Host's build",
            "source": {"type": "NO_SOURCE", "buildspec": BUILDSPEC},
            "artifacts": {"type": "NO_ARTIFACTS"},
            "environment": dict(ENVIRONMENT),
            "serviceRole": role_arn,
            "timeoutInMinutes": BUILD_TIMEOUT_MIN,
            "queuedTimeoutInMinutes": QUEUED_TIMEOUT_MIN,
            "logsConfig": {"cloudWatchLogs": {"status": "ENABLED", "groupName": LOG_GROUP},
                           "s3Logs": {"status": "DISABLED"}}}


def _differs(have: dict, want: dict) -> bool:
    env = have.get("environment") or {}
    logs = ((have.get("logsConfig") or {}).get("cloudWatchLogs") or {})
    return (have.get("serviceRole") != want["serviceRole"]
            or any(env.get(k) != v for k, v in ENVIRONMENT.items())
            or (have.get("source") or {}).get("type") != "NO_SOURCE"
            or (have.get("source") or {}).get("buildspec") != BUILDSPEC
            or have.get("timeoutInMinutes") != BUILD_TIMEOUT_MIN
            or have.get("queuedTimeoutInMinutes") != QUEUED_TIMEOUT_MIN
            or logs.get("status") != "ENABLED" or logs.get("groupName") != LOG_GROUP)


def _propagating(exc: BaseException) -> bool:
    """CodeBuild cannot take a role IAM has not propagated yet: its own words for that."""
    return _code(exc) == "InvalidInputException" and "sts:AssumeRole" in _message(exc)


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def ensure_project(session: Any, region: str, role_arn: str, fresh_role: bool, _again: bool = False) -> str:
    """``created``, ``updated`` or ``kept``: the project made when missing, its settings put
    back when they differ. A newly made role (*fresh_role*) is waited for while IAM propagates
    it (``PROPAGATION_TRIES``). A project of that name SwarmAI did not make raises
    BuildRefused."""
    cb = session.client("codebuild", region_name=region)
    want = project_settings(role_arn)
    found = cb.batch_get_projects(names=[PROJECT_NAME]).get("projects") or []
    if found:
        have = found[0]
        if MANAGED not in (have.get("tags") or []):
            raise BuildRefused(f"A CodeBuild project named {PROJECT_NAME} exists in {region} that SwarmAI did "
                               "not make: delete or rename it, and the next build makes its own.")
        if not _differs(have, want):
            return "kept"
        call, done = (lambda: cb.update_project(**want)), "updated"
    else:
        call, done = (lambda: cb.create_project(**want, tags=[MANAGED])), "created"
    for attempt in range(PROPAGATION_TRIES):
        try:
            call()
            break
        except Exception as exc:  # noqa: BLE001 — classified
            if done == "created" and _code(exc) == "ResourceAlreadyExistsException" and not _again:
                return ensure_project(session, region, role_arn, fresh_role, True)   # made meanwhile
            if not (fresh_role and _propagating(exc)) or attempt == PROPAGATION_TRIES - 1:
                raise
            _sleep(PROPAGATION_WAIT_S)
    logger.info("elastic image build: %s the CodeBuild project %s in %s", done, PROJECT_NAME, region)
    return done


def build_inputs(account: str, bucket: str, key: str, sha256: str, version: str, tag: str,
                 repo_uri: str) -> list[dict]:
    """The build's environment variables (plain text, none a credential)."""
    values = {"SWARM_ACCOUNT": account, "SWARM_BUCKET": bucket, "SWARM_PACKAGE_KEY": key,
              "SWARM_PACKAGE_SHA256": sha256, "SWARM_VERSION": version, "SWARM_IMAGE_TAG": tag,
              "SWARM_IMAGE_REPO": repo_uri}
    return [{"name": k, "value": v, "type": "PLAINTEXT"} for k, v in values.items()]


def find_running(session: Any, region: str, tag: str, sha256: str) -> Optional[str]:
    """The id of a build of the project still running for exactly this tag and package (a Host
    that restarted meanwhile follows it instead of starting another), or None."""
    cb = session.client("codebuild", region_name=region)
    ids = (cb.list_builds_for_project(projectName=PROJECT_NAME, sortOrder="DESCENDING").get("ids")
           or [])[:RECENT_BUILDS]
    if not ids:
        return None
    for build in cb.batch_get_builds(ids=ids).get("builds") or []:
        env = {v.get("name"): v.get("value")
               for v in ((build.get("environment") or {}).get("environmentVariables") or [])}
        if (build.get("buildStatus") == "IN_PROGRESS" and env.get("SWARM_IMAGE_TAG") == tag
                and env.get("SWARM_PACKAGE_SHA256") == sha256):
            return str(build.get("id"))
    return None


def start(session: Any, region: str, inputs: list[dict]) -> str:
    """Start one build with ``BUILDSPEC`` and *inputs*; its id."""
    cb = session.client("codebuild", region_name=region)
    build = cb.start_build(projectName=PROJECT_NAME, buildspecOverride=BUILDSPEC,
                           environmentVariablesOverride=inputs)["build"]
    logger.info("elastic image build: started CodeBuild build %s", build.get("id"))
    return str(build["id"])


def get_build(session: Any, region: str, build_id: str) -> Optional[dict]:
    cb = session.client("codebuild", region_name=region)
    builds = cb.batch_get_builds(ids=[build_id]).get("builds") or []
    return builds[0] if builds else None


#: CodeBuild's own log lines: they name its phases and the command that failed, never why
_OWN = "[Container]"


def build_log(session: Any, region: str, build: dict, limit: int = 500) -> str:
    """The last *limit* lines the build's commands printed (CodeBuild's own ``[Container]``
    lines left out), or "" when its log cannot be read."""
    logs_at = build.get("logs") or {}
    group, stream = logs_at.get("groupName"), logs_at.get("streamName")
    if not group or not stream:
        return ""
    logs = session.client("logs", region_name=region)
    try:
        events = logs.get_log_events(logGroupName=group, logStreamName=stream, startFromHead=False,
                                     limit=limit).get("events") or []
    except Exception as exc:  # noqa: BLE001 — the phase's message is the reason then
        logger.info("elastic image build: the log of %s could not be read (%s)", build.get("id"),
                    _code(exc) or type(exc).__name__)
        return ""
    lines = "".join(str(e.get("message") or "") for e in events).splitlines()
    return "\n".join(ln for ln in lines if not ln.lstrip().startswith(_OWN))


def phase_reason(build: dict) -> str:
    """The message CodeBuild gave the phase that did not succeed, or ""."""
    for phase in build.get("phases") or []:
        if phase.get("phaseStatus") not in (None, "SUCCEEDED"):
            for ctx in phase.get("contexts") or []:
                msg = str(ctx.get("message") or "").strip()
                if msg:
                    return f"{phase.get('phaseType')}: {msg}"
    return ""
