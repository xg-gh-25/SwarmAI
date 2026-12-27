"""Hive AWS resource provisioner.

Creates, manages, and cleans up all AWS resources for a Hive instance:
IAM Role, Instance Profile, Security Group, EC2, Elastic IP, CloudFront, and, in a region
where VPC Block Public Access is on, the SwarmAI Hive subnet and its exclusion
(hive/bpa_subnet.py).

All boto3 calls are sync — wrapped in asyncio.to_thread() for async compat; the session
(``_session``) resolves on the hive_session pool, and a Hive's start and stop (EC2 waiters,
CloudFront, SSM health checks) run on hive_lifecycle, off the default executor.
Each step updates the local SQLite DB so status is visible in the UI.

Key design decisions (from approved design doc):
- S3 bucket per account+region, named by hive/bucket_name.py (the rule release.sh uses too):
  the account's existing 4-digit bucket when it owns one, else one named with the whole ID.
  See _ensure_s3_bucket; update() keeps the bucket recorded at deploy.
- Security Group: ports 80 + 443 only (no SSH, use SSM)
- EIP: stable IP for CloudFront origin + stop/start resilience
- CloudFront: Authorization header forwarded, CachingDisabled for API/SSE
- SSM for updates: no SSH key management
- User data safety: /opt/swarmai/ (code) vs /home/swarm/.swarm-ai/ (data)
"""

import asyncio
import copy
import hashlib
import ipaddress
import json
import logging
import re
import secrets
import time
from pathlib import Path
from typing import Any, Optional

import aiosqlite
import httpx

from hive import bpa_subnet
from hive import bucket_name as _bucket_name
from hive import user_data as _user_data
from hive.user_data import UPDATE_LOCK_PATH, UPDATE_LOCK_SH  # noqa: F401 — the scripts' lock
from core.boot_id import BOOT_ID
from hive import claims

logger = logging.getLogger(__name__)

# GitHub repo for release downloads
GITHUB_REPO = "xg-gh-25/SwarmAI"

# Allowed instance types — ARM64 Graviton only
ALLOWED_INSTANCE_TYPES = frozenset({
    "m7g.medium", "m7g.large", "m7g.xlarge", "m7g.2xlarge",
    "c7g.medium", "c7g.large", "c7g.xlarge", "c7g.2xlarge",
    "t4g.medium", "t4g.large", "t4g.xlarge", "t4g.2xlarge",
})

# Allowlist of valid column names for _update_instance (PE-review P0-2: prevent SQL injection)
_VALID_INSTANCE_COLUMNS = frozenset({
    "status", "version", "error_message",
    "ec2_instance_id", "ec2_public_ip", "elastic_ip_alloc_id",
    "security_group_id", "iam_role_name", "iam_instance_profile_arn",
    "cloudfront_dist_id", "cloudfront_domain", "s3_bucket",
    "auth_user", "auth_password", "custom_ami_id", "origin_secret",
})

# Hive name regex — single source of truth, imported by routers/hive.py
HIVE_NAME_RE = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
# Single source of truth for custom AMI id shape — shared by the API validator
# (routers/hive.py) AND the deploy-time DB re-validation below. Defense-in-depth:
# the value flows into boto3 run_instances(ImageId=...), so a DB row written outside
# the API (manual sqlite / migration) must NOT reach AWS unvalidated (Gate-2 security).
AMI_ID_RE = re.compile(r"^ami-[0-9a-f]{8,}$")

# Every resource a Hive deploy creates carries this tag, set while creating it (the
# permission template only allows tags in the create call, and only stop / start /
# terminate / SSM on tagged instances: core/aws_permissions.py).
MANAGED_TAG = {"Key": "swarmai:managed", "Value": "true"}
# The bucket name rule lives in hive/bucket_name.py (stdlib only: release.sh runs it too).
bucket_owner = _bucket_name.owner
swarmai_bucket_name = _bucket_name.canonical

# IAM policy for Hive instances
HIVE_IAM_POLICY = {
    "Version": "2012-10-17",
    "Statement": [
        {
            "Sid": "BedrockAccess",
            "Effect": "Allow",
            "Action": [
                "bedrock:InvokeModel",
                "bedrock:InvokeModelWithResponseStream",
                "bedrock:ListFoundationModels",
            ],
            "Resource": "*",
        },
        {
            # Release packages only (v<version>/...). Was the whole bucket, which let
            # every Hive in the account read every other Hive's Swarm Out bridge.
            "Sid": "S3HivePackage",
            "Effect": "Allow",
            "Action": ["s3:GetObject"],
            "Resource": ["arn:aws:s3:::swarmai-hive-*/v*"],
        },
        {
            # Swarm Out bridge (core/swarm_out_bridge.py): a Hive writes its own
            # questions and closed markers ...
            "Sid": "SwarmOutBridgeWrite",
            "Effect": "Allow",
            "Action": ["s3:PutObject"],
            "Resource": [
                "arn:aws:s3:::swarmai-hive-*/bridge/${aws:PrincipalTag/HiveName}/ask/*",
                "arn:aws:s3:::swarmai-hive-*/bridge/${aws:PrincipalTag/HiveName}/closed/*",
                # the pipeline decisions waiting on a person (core/swarm_out_decisions)
                "arn:aws:s3:::swarmai-hive-*/bridge/${aws:PrincipalTag/HiveName}/decisions.json",
            ],
        },
        {
            # ... and reads only its own answers, which only the Host can write.
            "Sid": "SwarmOutBridgeRead",
            "Effect": "Allow",
            "Action": ["s3:GetObject"],
            "Resource": ["arn:aws:s3:::swarmai-hive-*/bridge/${aws:PrincipalTag/HiveName}/answer/*"],
        },
        {
            "Sid": "SwarmOutBridgeList",
            "Effect": "Allow",
            "Action": ["s3:ListBucket"],
            "Resource": ["arn:aws:s3:::swarmai-hive-*"],
            # answer/: to find the Host's answers; ask/ + closed/: to close, after a
            # restart, the asks whose waiters are gone (swarm_out_bridge.reconcile).
            "Condition": {"StringLike": {"s3:prefix": [
                "bridge/${aws:PrincipalTag/HiveName}/answer/*",
                "bridge/${aws:PrincipalTag/HiveName}/ask/*",
                "bridge/${aws:PrincipalTag/HiveName}/closed/*",
            ]}},
        },
        {
            "Sid": "SelfTagging",
            "Effect": "Allow",
            "Action": ["ec2:CreateTags"],
            "Resource": "*",
            "Condition": {
                "StringEquals": {"ec2:ResourceTag/HiveName": "${aws:PrincipalTag/HiveName}"}
            },
        },
    ],
}

EC2_TRUST_POLICY = {
    "Version": "2012-10-17",
    "Statement": [
        {
            "Effect": "Allow",
            "Principal": {"Service": "ec2.amazonaws.com"},
            "Action": "sts:AssumeRole",
        }
    ],
}

# SSM parameter for latest Amazon Linux 2023 ARM64 AMI
AL2023_ARM64_SSM_PARAM = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64"


def _boundary_arn(session, iam) -> Optional[str]:
    """The account's SwarmAI permissions boundary, when it exists (it is created by the
    account admin from the permission template; owners without it need none)."""
    from core.aws_permissions import BOUNDARY_NAME
    try:
        account = session.client("sts").get_caller_identity()["Account"]
        arn = f"arn:aws:iam::{account}:policy/{BOUNDARY_NAME}"
        iam.get_policy(PolicyArn=arn)
        return arn
    except Exception:  # noqa: BLE001 — absent, or cannot be read: create without one
        return None


def elastic_ip_or_none(value: Any) -> Optional[str]:
    """*value* as a public IPv4 address (the shape an Elastic IP has), else None."""
    try:
        ip = ipaddress.IPv4Address(str(value or "").strip())
    except ValueError:
        return None
    return str(ip) if ip.is_global else None


_VPC_ID_RE = re.compile(r"^vpc-[0-9a-f]{8,17}$")


def hive_iam_policy(source_ip: Optional[str] = None, vpc_id: Optional[str] = None) -> dict:
    """HIVE_IAM_POLICY, plus Denies that make the role's credentials useless off the Hive
    (anything on the Hive can read them):

    - with *source_ip*, the Hive's Elastic IP: every request that does not come from it.
      With *vpc_id* as well, only requests over the internet: one through a VPC endpoint
      carries ``aws:SourceVpc`` and no public ``aws:SourceIp``, so it is left to the next
      statement (else an account with an S3 or SSM endpoint in the Hive's VPC would cut the
      Hive off). Without a known VPC, endpoint requests are refused too (closed, never
      open: the credentials must not work through someone else's endpoint);
    - with *vpc_id*, the Hive's VPC (whether or not the Elastic IP is known): every
      request through a VPC endpoint of another VPC.

    Calls an AWS service makes on the Hive's behalf (``aws:ViaAWSService``) stay allowed.
    A value that is not a public IPv4 leaves the statements out, never written with
    another address (an IP that is not the Hive's would cut the Hive off)."""
    policy = copy.deepcopy(HIVE_IAM_POLICY)
    ip = elastic_ip_or_none(source_ip)
    vpc = vpc_id if isinstance(vpc_id, str) and _VPC_ID_RE.match(vpc_id) else None
    if ip:
        condition: dict[str, Any] = {"NotIpAddress": {"aws:SourceIp": f"{ip}/32"}}
        if vpc:
            condition["Null"] = {"aws:SourceVpc": "true"}
        condition["Bool"] = {"aws:ViaAWSService": "false"}
        policy["Statement"].append({
            "Sid": "DenyOutsideHiveElasticIp",
            "Effect": "Deny",
            "Action": "*",
            "Resource": "*",
            "Condition": condition,
        })
    if vpc:
        policy["Statement"].append({
            "Sid": "DenyOutsideHiveVpc",
            "Effect": "Deny",
            "Action": "*",
            "Resource": "*",
            "Condition": {
                "StringNotEquals": {"aws:SourceVpc": vpc},
                "Null": {"aws:SourceVpc": "false"},
                "Bool": {"aws:ViaAWSService": "false"},
            },
        })
    return policy


#: describe_instances tries before the Hive's VPC counts as unreadable (hive_network)
_VPC_READ_TRIES = 3


def hive_network(session, region: str, ec2_id: Optional[str],
                 alloc_id: Optional[str] = None) -> tuple[Optional[str], Optional[str], bool]:
    """(the Elastic IP of *alloc_id*, the VPC of instance *ec2_id*, whether the VPC was
    read). Blocking boto3. An Elastic IP that cannot be read is None (the policy is then
    written without the Elastic IP statement). The VPC is read up to _VPC_READ_TRIES
    times; ``read`` is False when every try failed (a failed read is not a VPC that is not
    known). What the caller does then is _refresh_role_policy's: an update keeps the
    role's current policy, a deploy writes the closed one (no VPC: requests through any
    VPC endpoint are refused, the Hive's own included)."""
    ec2 = session.client("ec2", region_name=region)
    ip = vpc = None
    read = True
    if alloc_id:
        try:
            addrs = ec2.describe_addresses(AllocationIds=[alloc_id]).get("Addresses") or []
            ip = addrs[0].get("PublicIp") if addrs else None
        except Exception as e:  # noqa: BLE001 — best-effort
            logger.warning("Elastic IP %s could not be read: %s", alloc_id, type(e).__name__)
    if ec2_id:
        read = False
        for attempt in range(_VPC_READ_TRIES):
            try:
                res = ec2.describe_instances(InstanceIds=[ec2_id])["Reservations"]
                vpc = res[0]["Instances"][0].get("VpcId") if res else None
                read = True
                break
            except Exception as e:  # noqa: BLE001 — retried, then reported as not read
                logger.warning("the VPC of %s could not be read (try %d): %s", ec2_id, attempt + 1,
                               type(e).__name__)
                if attempt + 1 < _VPC_READ_TRIES:
                    time.sleep(1.0)
    vpc = vpc if isinstance(vpc, str) else None
    if ec2_id and read and vpc is None:
        logger.warning("the VPC of %s is not known; its role refuses requests through any VPC "
                       "endpoint", ec2_id)
    return (ip if isinstance(ip, str) else None), vpc, read


def _refresh_role_policy(session, region: str, role_name: str, ec2_id: Optional[str],
                         stored_ip: Optional[str] = None, alloc_id: Optional[str] = None,
                         keep_on_failed_read: bool = True) -> str:
    """Write the role's policy with the Hive's Elastic IP (*stored_ip*, else read back by
    *alloc_id*) and VPC (hive_network). Blocking. When the VPC cannot be read:
    *keep_on_failed_read* (update: the current policy already carries the Hive's address)
    keeps the role's current policy (``kept``), since written with no VPC it would refuse
    the Hive's own VPC endpoints; otherwise (deploy: the current policy is step 3's, with no
    Deny) the policy is written with no VPC: ``closed`` when the Elastic IP is known (its
    Deny refuses endpoint traffic too), ``open`` when it is not (no Deny can be written).
    ``written``: the VPC was read and the policy written with it."""
    eip, vpc, read = hive_network(session, region, ec2_id, None if stored_ip else alloc_id)
    if not read and keep_on_failed_read:
        logger.warning("%s: its VPC could not be read; its role policy is left as it is until "
                       "the next update", role_name)
        return "kept"
    eip = stored_ip or eip
    known_ip = elastic_ip_or_none(eip) is not None
    if not known_ip:
        logger.warning("%s: no Elastic IP known; its role policy is written without the Elastic "
                       "IP condition", role_name)
    elif not read:
        logger.warning("%s: its VPC could not be read; its role refuses requests through any VPC "
                       "endpoint until the next update", role_name)
    _put_hive_role_policy(session.client("iam"), role_name, eip, vpc)
    if read:
        return "written"
    return "closed" if known_ip else "open"


def _put_hive_role_policy(iam, role_name: str, source_ip: Optional[str] = None,
                          vpc_id: Optional[str] = None) -> None:
    """Write the current policy (``hive_iam_policy(source_ip, vpc_id)``) as the role's
    inline policy (replaces it), and make sure the role carries its HiveName tag: every
    bridge statement is scoped by ``${aws:PrincipalTag/HiveName}``, which resolves to
    nothing on an untagged role. Called at create (no Elastic IP yet), again once the
    Elastic IP is associated, and at every update with the Hive's address, so an existing
    Hive picks up a changed policy (an inline policy is replaced whole, so a removed
    statement is removed)."""
    if role_name.startswith("SwarmAI-Hive-"):
        iam.tag_role(RoleName=role_name,
                     Tags=[{"Key": "HiveName", "Value": role_name[len("SwarmAI-Hive-"):]}])
    if source_ip and not elastic_ip_or_none(source_ip):
        logger.warning("Hive role %s: %r is not a public IPv4 address; its policy is written "
                       "without the Elastic IP condition", role_name, source_ip)
    iam.put_role_policy(
        RoleName=role_name,
        PolicyName="SwarmAI-Hive-Policy",
        PolicyDocument=json.dumps(hive_iam_policy(source_ip, vpc_id)),
    )


# ── Origin secret (design 2026-11-04-kirocrew-borrow §3.C1) ─────────────────
# The distribution's origin is "hive-origin" (_create_cloudfront); its CustomHeaders
# carry X-Swarm-Origin, which the Caddyfile requires (hive/user_data.py, origin guard).
_HIVE_ORIGIN_ID = "hive-origin"


class OriginLockError(RuntimeError):
    """A step of adding or removing the origin secret failed. Its message is written by
    this module and never holds the secret, so it may be logged and shown."""


class OriginGuardIntact(OriginLockError):
    """Removing the guard failed and the Hive still has it: the script ran to its end and
    put the previous Caddyfile back ('Failed'). Every other way a removal can end without
    Success (the SSM call timed out or was cancelled, a polling error, a cancellation) leaves
    it unknown whether the Caddy rule is still there."""

def _hive_origin(config: dict) -> dict:
    for origin in (config.get("Origins") or {}).get("Items") or []:
        if origin.get("Id") == _HIVE_ORIGIN_ID:
            return origin
    raise OriginLockError(f"the distribution has no origin {_HIVE_ORIGIN_ID!r}")


def _origin_header_value(config: dict) -> Optional[str]:
    """The X-Swarm-Origin value the distribution sends to the Hive, or None."""
    from hive.user_data import ORIGIN_HEADER
    items = (_hive_origin(config).get("CustomHeaders") or {}).get("Items") or []
    for item in items:
        if item.get("HeaderName", "").lower() == ORIGIN_HEADER.lower():
            return item.get("HeaderValue")
    return None


def _set_origin_header(config: dict, secret: Optional[str]) -> None:
    """Set (or, with None, remove) X-Swarm-Origin on the Hive origin of a distribution
    config, in place; any other custom header is kept."""
    from hive.user_data import ORIGIN_HEADER
    origin = _hive_origin(config)
    items = [i for i in (origin.get("CustomHeaders") or {}).get("Items") or []
             if i.get("HeaderName", "").lower() != ORIGIN_HEADER.lower()]
    if secret is not None:
        items.append({"HeaderName": ORIGIN_HEADER, "HeaderValue": secret})
    origin["CustomHeaders"] = {"Quantity": len(items), "Items": items}


def _origin_guard_script(mode: str, secret: Optional[str]) -> str:
    """The SSM script that adds (``apply``) or removes (``remove``) the origin guard in an
    existing Hive's Caddyfile, the way update_caddyfile edits it: back up, edit, ``caddy
    validate``, restart, and put the previous file back when validate fails. After the
    restart it checks that a request without the header gets 403 (apply) or 401 (remove,
    basic auth), and restores the previous file and restarts again when it does not.
    In apply mode it also sends the secret and expects 401 (past the guard, at basic auth),
    so a Caddyfile whose value is not the one the distribution sends is never left in
    place. The secret reaches the editor on stdin and curl from a 0600 temp file (never an
    argument), base64-encoded in the script; nothing the script prints holds it. It holds
    the Hive's script lock (UPDATE_LOCK_SH) like the update script, so the two never edit
    the Caddyfile at once."""
    import base64
    from hive.user_data import origin_guard_editor_source, valid_origin_secret
    if mode == "apply":
        if not valid_origin_secret(secret):
            raise OriginLockError("refusing to apply an origin secret of unexpected shape")
        feed = f"echo '{base64.b64encode(secret.encode()).decode()}' | base64 -d"
        expect = "403"
        with_header = "401"
    elif mode == "remove":
        feed, expect, with_header = "true", "401", ""
    else:
        raise ValueError(f"unknown origin guard mode {mode!r}")
    editor_b64 = base64.b64encode(origin_guard_editor_source().encode()).decode()
    return f"""#!/bin/bash
set -euo pipefail
{UPDATE_LOCK_SH}
CADDYFILE="/etc/caddy/Caddyfile"
BACKUP="$CADDYFILE.origin-bak"
if [ ! -f "$CADDYFILE" ]; then
  echo "ERROR: Caddyfile not found" >&2
  exit 1
fi
cp -p "$CADDYFILE" "$BACKUP"
put_back() {{
  cp -p "$BACKUP" "$CADDYFILE"
  rm -f "$BACKUP"
}}
EDITOR_PY=$(echo '{editor_b64}' | base64 -d)
if ! {feed} | python3 -c "$EDITOR_PY" {mode} "$CADDYFILE"; then
  put_back
  echo "ERROR: the origin guard edit failed; previous Caddyfile kept" >&2
  exit 1
fi
if ! caddy validate --config "$CADDYFILE" --adapter caddyfile >/dev/null 2>&1; then
  put_back
  echo "ERROR: caddy validate failed; previous Caddyfile restored" >&2
  exit 1
fi
if ! systemctl restart caddy; then
  put_back
  systemctl restart caddy || true
  echo "ERROR: caddy did not restart; previous Caddyfile restored" >&2
  exit 1
fi
CODE=""
for i in $(seq 1 15); do
  CODE=$(curl -s -o /dev/null -w '%{{http_code}}' http://127.0.0.1/ || true)
  if [ "$CODE" = "{expect}" ]; then
    break
  fi
  sleep 1
done
if [ "$CODE" != "{expect}" ]; then
  put_back
  systemctl restart caddy || true
  echo "ERROR: a request without the header got $CODE, not {expect}; previous Caddyfile restored" >&2
  exit 1
fi
if [ -n "{with_header}" ]; then
  HDR=$(mktemp)
  {{ printf 'X-Swarm-Origin: '; {feed}; }} > "$HDR"
  CODE=$(curl -s -o /dev/null -w '%{{http_code}}' -H "@$HDR" http://127.0.0.1/ || true)
  rm -f "$HDR"
  if [ "$CODE" != "{with_header}" ]; then
    put_back
    systemctl restart caddy || true
    echo "ERROR: a request with the secret got $CODE, not {with_header}; previous Caddyfile restored" >&2
    exit 1
  fi
fi
rm -f "$BACKUP"
echo "Origin guard {mode}: done"
"""


# A release version as it appears in a tag, an S3 key and the update script: digits and
# dots, optionally a suffix (2.3.0-hive1). fullmatch only: re.match with ^...$ accepts a
# trailing newline.
VERSION_RE = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:[.-][A-Za-z0-9]+)*")
# How long update() waits for its SSM update script: every bounded step in that script
# (the tree-sitter grammar step's deadline, user_data.TREE_SITTER_SETUP_DEADLINE_S, and the
# Feature Map replay host step's, user_data.REPLAY_HOST_DEADLINE_S: the first update installs
# Chromium's packages; and the Node 22 step's, UPDATE_NODE22_DEADLINE_S) must fit well inside
# it, or a slow step reports a failed update while the script still runs. The restart's hang
# guard (UPDATE_START_WAIT_S) is one of those bounded steps. 220 x 5 s = 1100 s: twice the
# three install steps (1080 s), and more than all four bounded steps together (780 s).
UPDATE_WAIT_POLLS = 220
UPDATE_WAIT_INTERVAL_S = 5
# The update script's restart is blocking: `systemctl restart` returns once the old process
# stopped and the new one passed the unit's ExecStartPost /health check, so the result is the
# new process's, never the old one still running. This bounds it as a hang guard only: the
# unit's own limits end a slow restart first (the stop's systemd default TimeoutStopSec of 90 s,
# the unit sets none, plus TimeoutStartSec=120 in hive/swarmai-hive.service), with a margin.
# A bound below them rolls back a start the unit would have accepted.
UPDATE_START_WAIT_S = 240

# Node 22 on a Hive whose first boot installed an older Node: the first boot is the only
# place dnf runs, so a running Hive stayed on the Node it was made with (Node 20 is past its
# end of life). Installs nodejs22 with its npm (node-22, npm-22, npx-22) unless both node-22
# and npm-22 are there (a dnf ended between the two packages left node-22 alone, and
# ensure-node.sh links npm only from npm-22), bounded, and only warns: the backend needs no
# Node, so a slow or failed dnf never fails the update; update() puts the warning on the
# Hive's card (NODE22_WARN). The ensure-node step right after it makes the newest Node the
# default. The deadline is soft by a package: rpm finishes the package it is writing before
# it acts on timeout's SIGTERM (no -k: a SIGKILL there leaves a half-written package); the
# update wait's doubling covers that. NODE22_DIR overrides where it looks (tests).
UPDATE_NODE22_DEADLINE_S = 180
NODE22_WARN = "WARN: nodejs22 could not be installed"
_UPDATE_NODE22_SH = r"""# Node 22 (skipped when installed; bounded, warn-only)
NODE22_DIR="${NODE22_DIR:-/usr/bin}"
if [ -x "$NODE22_DIR/node-22" ] && [ -x "$NODE22_DIR/npm-22" ]; then
  echo "Node 22: already installed ($NODE22_DIR/node-22)"
else
  node22_rc=0
  timeout @DEADLINE@ dnf install -y nodejs22 nodejs22-npm 2>&1 | tail -5 || node22_rc=$?
  if [ "$node22_rc" = 0 ] && [ -x "$NODE22_DIR/node-22" ] && [ -x "$NODE22_DIR/npm-22" ]; then
    echo "Node 22: installed"
  elif [ "$node22_rc" = 0 ]; then
    echo "@WARN@ (dnf exited 0 but node-22 or npm-22 is missing); the Hive keeps its older Node until a later update installs it"
  elif [ "$node22_rc" = 124 ]; then
    echo "@WARN@ (dnf took over @DEADLINE@s); the Hive keeps its older Node until a later update installs it"
  else
    echo "@WARN@ (dnf exited $node22_rc); the Hive keeps its older Node until a later update installs it"
  fi
fi""".replace("@DEADLINE@", str(UPDATE_NODE22_DEADLINE_S)).replace("@WARN@", NODE22_WARN)


# The rollback of a failed update (provisioner.update renders it before the rsync into
# /opt/swarmai). The backup leaves out backend/.venv, so the rollback restores the backup in
# place and never touches the venv: swapping the whole directory for the backup deleted the
# only venv, and hive/swarmai-hive.sh then refused to start ("No venv found"). It runs at most
# once, from whichever fires first: the ERR trap (any failing step from the rsync on), the EXIT
# trap (an exit ERR does not see, such as an unbound variable), or the start and version
# checks after the restart.
_UPDATE_ROLLBACK_SH = r"""# ── Rollback of a failed update ──
UPDATE_ARMED=0
UPDATE_PIP_STARTED=0
UPDATE_RESTARTED=0
UPDATE_UNIT_PREV=""
UPDATE_UNIT_NEW=""
rollback_update() {
    [ "$UPDATE_ARMED" = 1 ] || return 0
    UPDATE_ARMED=0
    trap - ERR
    set +e
    echo "Rolling back to previous version..."
    cd /
    # The failed update's install step may have changed the venv: when pyproject.toml or
    # uv.lock changed, the restored code's dependencies are installed again, its own locked
    # set (install_backend; compared before the restore).
    local deps_changed=0 dep
    if [ "$UPDATE_PIP_STARTED" = 1 ]; then
        for dep in pyproject.toml uv.lock; do      # absent from both versions: unchanged
            if [ -e "/opt/swarmai.bak/backend/$dep" ] || [ -e "/opt/swarmai/backend/$dep" ]; then
                cmp -s "/opt/swarmai.bak/backend/$dep" "/opt/swarmai/backend/$dep" || deps_changed=1
            fi
        done
    fi
    if ! rsync -a --delete --exclude='backend/.venv' /opt/swarmai.bak/ /opt/swarmai/; then
        echo "ERROR: rollback could not restore /opt/swarmai from /opt/swarmai.bak; the backup is kept" | tee /dev/stderr
        return 1
    fi
    if [ "$deps_changed" = 1 ]; then
        echo "the dependencies changed in the failed update: reinstalling the previous version's"
        install_backend /opt/swarmai swarm \
            || echo "ERROR: the previous version's dependencies could not be reinstalled" | tee /dev/stderr
    fi
    # The systemd unit lives outside the tree: put back the one this update replaced, from the
    # copy only root can write. Never from the restored tree: the Hive user owns it, and a unit
    # root installs from there would run whatever that user wrote into it as root.
    if [ -n "$UPDATE_UNIT_PREV" ]; then
        echo "Restoring the swarmai-hive.service this update replaced"
        { install -m 644 "$UPDATE_UNIT_PREV" /etc/systemd/system/swarmai-hive.service \
            && systemctl daemon-reload && rm -f "$UPDATE_UNIT_PREV"; } \
            || echo "ERROR: the previous swarmai-hive.service could not be restored from $UPDATE_UNIT_PREV" | tee /dev/stderr
    fi
    if [ -n "$UPDATE_UNIT_NEW" ]; then rm -f "$UPDATE_UNIT_NEW"; fi
    rm -rf /opt/swarmai.bak
    # A failure before the restart leaves the old process running on the restored tree.
    if [ "$UPDATE_RESTARTED" = 1 ]; then
        systemctl restart swarmai-hive --no-block \
            || echo "ERROR: swarmai-hive could not be restarted on the previous version" | tee /dev/stderr
    fi
    echo "Rolled back to the previous version"
}
trap 'echo "ERROR: update step failed (line $LINENO): $BASH_COMMAND" | tee /dev/stderr; rollback_update; exit 1' ERR
trap 'rollback_update' EXIT"""

# How long deploy() waits for a new instance's first boot to tag it (HiveStatus). A hang
# guard, not a limit on work: the wait ends at once on ready or error, and it outlasts every
# bounded step of the boot (their own deadlines) plus FIRST_BOOT_UNBOUNDED_S for the steps
# with none (the instance's own boot, dnf, the package download, Node, pip, Caddy).
FIRST_BOOT_UNBOUNDED_S = 420
FIRST_BOOT_WAIT_S = (FIRST_BOOT_UNBOUNDED_S + _user_data.TREE_SITTER_SETUP_DEADLINE_S
                     + _user_data.REPLAY_HOST_DEADLINE_S + _user_data.BACKEND_HEALTH_WAIT_S)
#: how much of the console output a failed first boot keeps in its error (its end: where it
#: stopped)
CONSOLE_TAIL_CHARS = 1500
_CONSOLE_JUNK_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|[^\x20-\x7e\n\t]")


def _console_tail(session, region: str, ec2_id: str) -> Optional[str]:
    """The end of the instance's console output (GetConsoleOutput, which carries the
    first-boot script's lines: hive/user_data tees its log there), printable text only, or
    None when it cannot be read. Blocking."""
    import base64
    ec2 = session.client("ec2", region_name=region)
    try:
        try:
            got = ec2.get_console_output(InstanceId=ec2_id, Latest=True)
        except Exception as exc:  # noqa: BLE001 — Latest is for Nitro instances only
            logger.info("console output (latest) of %s not read (%s): the buffered one", ec2_id, type(exc).__name__)
            got = ec2.get_console_output(InstanceId=ec2_id)
        raw = got.get("Output") if isinstance(got, dict) else None
        if not isinstance(raw, str) or not raw:
            return None
        text = base64.b64decode(raw).decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001 — the error says what it can without it
        logger.warning("console output of %s not read (%s)", ec2_id, type(exc).__name__)
        return None
    text = _CONSOLE_JUNK_RE.sub("", text.replace("\r\n", "\n").replace("\r", "\n")).strip()
    return text[-CONSOLE_TAIL_CHARS:] or None


def _script_error(output: str, limit: int = 300) -> str:
    """What a failed on-box script says went wrong: its last ``ERROR:`` line (the
    package check, a failed start), else the start of its output."""
    errors = [ln.strip() for ln in (output or "").splitlines() if ln.strip().startswith("ERROR:")]
    return (errors[-1] if errors else (output or "").strip())[:limit]


# ── the package of a build (core/build_identity) ────────────────────────────

class BuildPackageMissing(RuntimeError):
    """No package of the Host's build was found or made for a Hive already at its version:
    updating would change nothing, so nothing was sent to the Hive (``_sync_release_to_s3``
    strict). ``final``: the Host cannot make that package (hive/host_artifacts keeps why, and
    hive_idle.follows leaves the Hive alone for that target while the reason lasts: for good, or
    until it runs out, ``host_artifacts.package_expires``); otherwise the package is being built,
    or the GitHub release could not be read, and a later try may find it. The SSH follow tries a
    machine again after either a non-final one or a final one whose reason runs out
    (hive/ssh_provisioner.update returns False)."""

    def __init__(self, message: str, final: bool = False):
        super().__init__(message)
        self.final = final


class _ReleaseUnread(Exception):
    """The GitHub release could not be read (no answer, a 5xx or a rate limit, a download that
    broke off): not an answer that no package of the build is published."""


#: a build.json is a few hundred bytes; anything bigger is not one
BUILD_INFO_MAX_BYTES = 8192


def _parse_build_info(data: Optional[bytes]) -> Optional[dict]:
    """A ``<package>.build.json`` (hive/release.sh) read and checked, or None."""
    if not data:
        return None
    from core import build_identity
    try:
        return build_identity._tool().valid(json.loads(data.decode("utf-8")))
    except (ValueError, UnicodeDecodeError):
        return None


def _build_json(side: dict) -> bytes:
    return (json.dumps(side, indent=2, sort_keys=True) + "\n").encode()


def _local_package_dirs() -> list[Path]:
    """Where this Host finds the packages hive/release.sh built for it: ``dist/`` of the
    source checkout its build comes from (a Host started from it, or the one a desktop bundle
    names: hive/host_artifacts.dist_dirs); nothing else on this machine is looked at."""
    from hive import host_artifacts
    return host_artifacts.dist_dirs()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _local_package(version: str, want: str) -> Optional[tuple[bytes, dict]]:
    """(bytes, build info) of a package of build *want* beside this Host's checkout whose
    sha256 is the one its build.json names, or None. Blocking."""
    base = f"swarmai-hive-v{version}-linux-arm64"
    for d in _local_package_dirs():
        pkg, info = d / f"{base}.tar.gz", d / f"{base}.build.json"
        try:
            if not (pkg.is_file() and info.is_file()):
                continue
            side = _parse_build_info(info.read_bytes()[:BUILD_INFO_MAX_BYTES + 1])
            if side is None or side["id"] != want or not side.get("package_sha256"):
                continue
            if _sha256_file(pkg) != side["package_sha256"]:
                logger.warning("Hive package %s is not the package its build.json names; not used", pkg)
                continue
            return pkg.read_bytes(), side
        except OSError as e:
            logger.warning("Hive package %s could not be read (%s)", pkg, type(e).__name__)
    return None


async def _release_build_info(client: httpx.AsyncClient, gh_url: str, sha: str) -> Optional[dict]:
    """The release's ``<package>.build.json`` when it names the package of *sha*, else None."""
    url = gh_url.removesuffix(".tar.gz") + ".build.json"
    try:
        r = await client.get(url)
    except httpx.HTTPError:
        return None
    side = _parse_build_info(r.content[:BUILD_INFO_MAX_BYTES + 1]) if r.status_code == 200 else None
    return side if side is not None and side.get("package_sha256") == sha else None


async def _hosts_package(version: str, want: str) -> Optional[tuple[bytes, dict]]:
    """A package of build *want*: beside this Host's checkout, else in the GitHub release of
    *version* (its build.json first, the package only when that names *want*, checked
    against both its published ``.sha256`` and the build.json). None: no package of *want*
    is published; ``_ReleaseUnread`` when the release could not be read (no answer, a 5xx or
    a rate limit, a download that broke off), which says nothing about what is published."""
    found = await asyncio.to_thread(_local_package, version, want)
    if found is not None:
        return found
    package = f"swarmai-hive-v{version}-linux-arm64.tar.gz"
    gh_url = f"https://github.com/{GITHUB_REPO}/releases/download/v{version}/{package}"
    async with httpx.AsyncClient(follow_redirects=True, timeout=120) as client:
        try:
            r = await client.get(gh_url.removesuffix(".tar.gz") + ".build.json")
        except httpx.HTTPError as e:
            raise _ReleaseUnread(f"the GitHub release v{version} did not answer ({type(e).__name__})") from None
        if r.status_code >= 500 or r.status_code == 429:
            raise _ReleaseUnread(f"the GitHub release v{version} answered HTTP {r.status_code}")
        side = _parse_build_info(r.content[:BUILD_INFO_MAX_BYTES + 1]) if r.status_code == 200 else None
        if side is None or side["id"] != want or not side.get("package_sha256"):
            return None
        try:
            resp = await client.get(gh_url)
            sums = await client.get(gh_url + ".sha256")
        except httpx.HTTPError as e:
            logger.warning("Hive release v%s of build %s could not be downloaded (%s)", version, want,
                           type(e).__name__)
            raise _ReleaseUnread(f"the package of build {want} in the GitHub release v{version} could "
                                 f"not be downloaded ({type(e).__name__})") from None
    if resp.status_code != 200:
        raise _ReleaseUnread(f"the package of build {want} in the GitHub release v{version} answered "
                             f"HTTP {resp.status_code}")
    published = sums.text.split()[0].lower() if sums.status_code == 200 and sums.text.split() else ""
    actual = hashlib.sha256(resp.content).hexdigest()
    if actual != published or actual != side["package_sha256"]:
        logger.warning("Hive release v%s: its package is not the one its checksum and build.json name; "
                       "not used", version)
        return None
    return resp.content, side


class HiveProvisioner:
    """Manages AWS resources for Hive instances.

    Usage:
        provisioner = HiveProvisioner(db_path)
        await provisioner.deploy(instance_id, account_row, params)
        await provisioner.stop(instance_row, account_row)
        await provisioner.start(instance_row, account_row)
        await provisioner.update(instance_row, account_row, version)
        await provisioner.cleanup(instance_row, account_row)
    """

    def __init__(self, db_path: Path):
        self.db_path = db_path

    # ── boto3 session ──────────────────────────────────────────────

    def _get_session(self, account_row: dict, region: str = "us-east-1",
                     purpose: str = "manage"):
        """The boto3 session for a Hive row: the SwarmAI account when it is connected,
        another account's own credentials only to stop, clean up or read
        (``hive.accounts.session_for``)."""
        from hive.accounts import session_for
        return session_for(account_row, region, purpose)

    async def _session(self, account_row: dict, region: str = "us-east-1",
                       purpose: str = "manage"):
        """``_get_session`` off the event loop (resolving the account can run ada), on the
        hive_session pool: never the default executor, nor 'aws_account', which a chat
        spawn's preflight waits on."""
        from core import executors
        return await executors.run_in(
            "hive_session", lambda: self._get_session(account_row, region, purpose))

    async def _lifecycle_session(self, instance_id: str, account_row: dict, region: str,
                                 purpose: str):
        """The session for stop/start, after their status gate; what a failure does to the
        Hive is the caller's (``_lifecycle_failed``)."""
        return await self._session(account_row, region, purpose)

    async def _lifecycle_failed(self, instance_id: str, what: str, exc: BaseException,
                                before: dict[str, Any]) -> None:
        """Put a claimed Hive ('stopping' / 'starting') out of its claim after *exc*. This
        computer not reaching AWS (``aws_account.unreached``: its sign-in lapsed, it is
        offline) says nothing about the Hive: it goes back to what it was (*before*: status
        and message) and a later try finds it there. Anything else is an outcome: 'error',
        saying why."""
        from core import aws_account
        if aws_account.unreached(exc):
            logger.warning("Hive %s: %s not done, %s (%s)", instance_id, what.lower(),
                           aws_account.unreached_words(exc), type(exc).__name__)
            await self._update_instance(instance_id, **before)
            return
        await self._update_instance(instance_id, status="error",
                                    error_message=f"{what} failed: {str(exc)[:300]}")

    # ── DB helpers ─────────────────────────────────────────────────

    async def _update_instance(self, instance_id: str, *, came_up: bool = False, **fields) -> None:
        """Update hive_instances fields in SQLite. ``came_up``: the Hive was just brought up
        (provisioned or started, now 'running'), so its ``active_at`` is set too: the idle
        stop counts the Hive's idle time from it (core/hive_idle), never from ``updated_at``,
        which every update attempt and every other status change also writes. A status that
        claims the row (hive/claims.CLAIMED) records this boot in ``claim_boot`` too; a status
        change the store does not take is kept for the next hive_idle round (claims.end_failed)."""
        if not fields:
            return
        # PE-review P0-2: validate column names against allowlist
        bad_cols = set(fields) - _VALID_INSTANCE_COLUMNS
        if bad_cols:
            raise ValueError(f"Invalid column names: {bad_cols}")
        fields = claims.boot_fields(fields)
        sets = ", ".join(f"{k} = ?" for k in fields)
        if came_up:
            sets += ", active_at = datetime('now')"
        vals = list(fields.values()) + [instance_id]
        try:
            async with aiosqlite.connect(str(self.db_path)) as conn:
                await conn.execute("PRAGMA busy_timeout = 3000")
                await conn.execute("PRAGMA foreign_keys = ON")
                await conn.execute(
                    f"UPDATE hive_instances SET {sets}, updated_at = datetime('now') WHERE id = ?",
                    vals,
                )
                await conn.commit()
        except Exception:
            claims.end_failed(instance_id, fields)
            raise
        claims.written(instance_id, fields)

    async def _get_account(self, account_ref: str) -> dict:
        """Fetch account row by id."""
        async with aiosqlite.connect(str(self.db_path)) as conn:
            conn.row_factory = aiosqlite.Row
            await conn.execute("PRAGMA busy_timeout = 3000")
            await conn.execute("PRAGMA foreign_keys = ON")
            cursor = await conn.execute(
                "SELECT * FROM hive_accounts WHERE id = ?", (account_ref,)
            )
            row = await cursor.fetchone()
            if not row:
                raise ValueError(f"Account {account_ref} not found")
            return dict(row)

    async def _get_instance(self, instance_id: str) -> dict:
        """Fetch instance row by id."""
        async with aiosqlite.connect(str(self.db_path)) as conn:
            conn.row_factory = aiosqlite.Row
            await conn.execute("PRAGMA busy_timeout = 3000")
            await conn.execute("PRAGMA foreign_keys = ON")
            cursor = await conn.execute(
                "SELECT * FROM hive_instances WHERE id = ?", (instance_id,)
            )
            row = await cursor.fetchone()
            if not row:
                raise ValueError(f"Instance {instance_id} not found")
            return dict(row)

    # ── Version resolution ────────────────────────────────────────

    async def _resolve_version(self, version: str | None) -> str:
        """Resolve version string. If None or 'latest', read the latest release's version.

        It is read from the release's own ``latest.json`` (the updater manifest the
        release workflow publishes, only once every build including the Hive package
        succeeded), downloaded like any release asset. Not from the REST API: without a
        token that allows 60 calls an hour per public IP, which a shared office network
        uses up for everyone behind it, and then answers 403.

        Raises RuntimeError if no release is found — never silently falls back.
        """
        if version and version != "latest":
            return version
        url = f"https://github.com/{GITHUB_REPO}/releases/latest/download/latest.json"
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
            resp = await client.get(url)
        if resp.status_code != 200:
            raise RuntimeError(
                f"Cannot determine the latest SwarmAI release ({GITHUB_REPO}): "
                f"its latest.json answered HTTP {resp.status_code}.")
        try:
            found = str(resp.json().get("version") or "").lstrip("v")
        except (ValueError, AttributeError):
            found = ""
        if len(found) > 32 or not VERSION_RE.fullmatch(found):
            raise RuntimeError(
                f"Cannot determine the latest SwarmAI release ({GITHUB_REPO}): "
                f"its latest.json carries no valid version.")
        return found

    # ── S3 ─────────────────────────────────────────────────────────

    async def _ensure_s3_bucket(self, session, region: str, account_id: str = "") -> str:
        """The account's SwarmAI bucket in *region*, by hive/bucket_name.py's rule: the first
        of its candidates this account owns (the 4-digit bucket of an older deployment,
        which hive/release.sh uploads to as well), else the one named with the whole account
        ID, created here. S3 names are global, so another account can take that one first:
        that is reported as such (the Hive is not built into a bucket this account does not
        own), and every S3 call the provisioner makes on either passes ``ExpectedBucketOwner``
        (``bucket_owner(bucket, account_id)``)."""
        names = _bucket_name.candidates(account_id, region)
        bucket_name = names[-1]

        def _owned(s3, name: str) -> bool:
            # 404: no such bucket; 403: another account's (or not readable); anything
            # else (network, throttling) stops the deploy rather than make a second bucket.
            try:
                s3.head_bucket(Bucket=name, ExpectedBucketOwner=account_id)
                return True
            except Exception as e:
                code = str(getattr(e, "response", {}).get("Error", {}).get("Code", ""))
                if code in ("404", "403", "NoSuchBucket", "NotFound", "Forbidden", "AccessDenied"):
                    if code not in ("404", "NoSuchBucket", "NotFound"):
                        logger.warning("S3 bucket %s is not this account's (or it cannot list it: "
                                       "s3:ListBucket); not used", name)
                    return False
                raise

        def _create():
            nonlocal bucket_name
            s3 = session.client("s3", region_name=region)
            found = next((name for name in names[:-1] if _owned(s3, name)), None)
            if found:
                logger.info("Using the account's existing S3 bucket: %s", found)
                bucket_name = found
            else:
                try:
                    if region == "us-east-1":
                        s3.create_bucket(Bucket=bucket_name)
                    else:
                        s3.create_bucket(
                            Bucket=bucket_name,
                            CreateBucketConfiguration={"LocationConstraint": region},
                        )
                    logger.info("Created S3 bucket: %s", bucket_name)
                except s3.exceptions.BucketAlreadyOwnedByYou:
                    logger.info("S3 bucket already exists: %s", bucket_name)
                except Exception as e:
                    if "BucketAlreadyOwnedByYou" in str(e):
                        pass
                    elif "BucketAlreadyExists" in str(e):
                        raise RuntimeError(
                            f"The S3 bucket name {bucket_name} is taken by another AWS account. "
                            "SwarmAI only uses a bucket this account owns; ask AWS Support or "
                            "use another region for the Hive.") from e
                    else:
                        raise
            # Block public access
            s3.put_public_access_block(
                Bucket=bucket_name, **bucket_owner(bucket_name, account_id),
                PublicAccessBlockConfiguration={
                    "BlockPublicAcls": True,
                    "IgnorePublicAcls": True,
                    "BlockPublicPolicy": True,
                    "RestrictPublicBuckets": True,
                },
            )
            return bucket_name

        return await asyncio.to_thread(_create)

    async def _sync_release_to_s3(
        self, session, bucket: str, version: str, region: str, account_id: str = "",
        build: Optional[dict] = None, strict: bool = False,
    ) -> Optional[str]:
        """Make sure the bucket holds the Hive package of *version* that *build* (the Host's
        build identity, core/build_identity) names, and return the build id of the package
        the bucket then holds (None: not known).

        The bucket's ``v<version>/build.json`` says which build its package is, and counts
        only when its ``package_sha256`` is the checksum beside the package. When it is not
        *build* (or says nothing), a package of *build* is looked for, each checked against
        the sha256 its own ``.build.json`` names: in ``dist/`` of the checkout this Host's
        build comes from (``_local_package_dirs``: what hive/release.sh built there), then in
        the GitHub release of *version*, then made by this Host from that checkout
        (hive/host_artifacts.package, only when the release answered that it has none; it is
        built in the background, so this call meets it on a later try); the first found replaces the bucket's package, its checksum and its build.json, uploaded
        with *session* (the account from Settings). When none is found: with *strict* (the
        Hive already runs *version*, so the version's package would change nothing)
        BuildPackageMissing naming the build and why, before anything reaches the Hive
        (``final`` when the Host cannot make it); otherwise the version's package as it is
        (``_ensure_version_package``: the Hive still moves to the Host's version). Without
        *build* (a Host with no build identity) only the version decides, as before."""
        from core import build_identity
        want = build_identity.reported_id(build)
        package = f"swarmai-hive-v{version}-linux-arm64.tar.gz"
        s3_key = f"v{version}/{package}"
        expected_owner = bucket_owner(bucket, account_id)

        def _get(key: str) -> Optional[bytes]:
            s3 = session.client("s3", region_name=region)
            try:
                body = s3.get_object(Bucket=bucket, Key=key, **expected_owner)["Body"]
                data = body.read(BUILD_INFO_MAX_BYTES + 1)
            except Exception:
                return None
            return data if len(data) <= BUILD_INFO_MAX_BYTES else None

        def _bucket_build() -> Optional[str]:
            side = _parse_build_info(_get(f"v{version}/build.json"))
            sums = (_get(f"v{version}/checksums.txt") or b"").decode("utf-8", "replace").split()
            sha = sums[0].lower() if sums else ""
            return side["id"] if side and side.get("package_sha256") == sha else None

        def _put(key: str, body: bytes) -> None:
            s3 = session.client("s3", region_name=region)
            s3.put_object(Bucket=bucket, Key=key, Body=body, **expected_owner)
            logger.info("Uploaded s3://%s/%s (%d bytes)", bucket, key, len(body))

        if want is None:
            await self._ensure_version_package(session, bucket, version, region, account_id)
            return await asyncio.to_thread(_bucket_build)
        have = await asyncio.to_thread(_bucket_build)
        if have == want:
            logger.info("Release v%s of build %s already in S3", version, want)
            return want
        why, final = None, False
        try:
            found = await _hosts_package(version, want)
        except _ReleaseUnread as e:
            found, why = None, str(e)
        if found is None and why is None:
            from hive import host_artifacts
            try:
                found = await host_artifacts.package(version, want)
            except host_artifacts.Building as e:      # made in the background: a later try takes it
                why = f"{e}; a later update takes it"
            except host_artifacts.Unavailable as e:
                why, final = f"this Host could not make it: {e}", True
        if found is not None:
            data, side = found
            logger.info("Replacing s3://%s/%s (build %s) with this Host's build %s", bucket, s3_key,
                        have or "unknown", want)
            await asyncio.to_thread(_put, s3_key, data)
            await asyncio.to_thread(_put, f"v{version}/checksums.txt",
                                    f"{side['package_sha256']}  {package}\n".encode())
            await asyncio.to_thread(_put, f"v{version}/build.json", _build_json(side))
            return want
        if strict:
            raise BuildPackageMissing(
                f"Hive release v{version}: the bucket's package is build {have or 'unknown'}, not "
                f"this Host's build {want}, and no package of build {want} was found (beside "
                f"this Host's checkout or in the GitHub release v{version}); {why}. Updating "
                f"would change nothing, so nothing was sent to the Hive.", final=final)
        await self._ensure_version_package(session, bucket, version, region, account_id)
        return await asyncio.to_thread(_bucket_build)

    async def _ensure_version_package(
        self, session, bucket: str, version: str, region: str, account_id: str = ""
    ) -> None:
        """Make sure the bucket holds a Hive package of *version* and the ``checksums.txt``
        beside it, which first boot and every update check the package against before
        unpacking it (hive/user_data.PACKAGE_CHECK_SH). A package not in the bucket comes
        from the GitHub release, checked against the release's ``.sha256``; its checksum is
        written with it, and the release's ``.build.json`` (its build identity) when it
        names that package. A package already there without a checksum (put there by an
        older SwarmAI) gets the release's published checksum; ``hive/release.sh`` uploads
        all three itself."""
        package = f"swarmai-hive-v{version}-linux-arm64.tar.gz"
        s3_key = f"v{version}/{package}"
        sums_key = f"v{version}/checksums.txt"
        # the account's 4-digit bucket carries no owner in its name: *account_id* gives it
        expected_owner = bucket_owner(bucket, account_id)

        def _exists(key: str) -> bool:
            s3 = session.client("s3", region_name=region)
            try:
                s3.head_object(Bucket=bucket, Key=key, **expected_owner)
                return True
            except Exception:
                return False

        def _put(key: str, body: bytes) -> None:
            s3 = session.client("s3", region_name=region)
            s3.put_object(Bucket=bucket, Key=key, Body=body, **expected_owner)
            logger.info("Uploaded s3://%s/%s (%d bytes)", bucket, key, len(body))

        def _sums(digest: str) -> bytes:
            return f"{digest}  {package}\n".encode()

        gh_url = (
            f"https://github.com/{GITHUB_REPO}/releases/download/"
            f"v{version}/{package}"
        )

        if await asyncio.to_thread(_exists, s3_key):
            logger.info("Release v%s already in S3", version)
            if await asyncio.to_thread(_exists, sums_key):
                return
            async with httpx.AsyncClient(follow_redirects=True, timeout=60) as client:
                sums = await client.get(gh_url + ".sha256")
            expected = sums.text.split()[0].lower() if sums.status_code == 200 and sums.text.split() else ""
            if not re.fullmatch(r"[0-9a-f]{64}", expected):
                raise RuntimeError(
                    f"Hive release v{version}: s3://{bucket}/{s3_key} has no checksums.txt beside "
                    f"it, and no published checksum was found (HTTP {sums.status_code} for "
                    f"{gh_url}.sha256), so a Hive cannot check the package. Fix: from a source "
                    f"checkout run `./hive/release.sh {version}`, which uploads both.")
            await asyncio.to_thread(_put, sums_key, _sums(expected))
            return

        # Download from GitHub
        logger.info("Downloading %s", gh_url)

        async with httpx.AsyncClient(follow_redirects=True, timeout=120) as client:
            resp = await client.get(gh_url)
            if resp.status_code != 200:
                raise RuntimeError(
                    f"Hive release v{version} is not available.\n"
                    f"  Missing from S3:  s3://{bucket}/{s3_key}\n"
                    f"  GitHub Releases returned HTTP {resp.status_code}: no published release "
                    f"v{version} carries a Hive package (releases before the Hive package was "
                    f"published with each release do not, and a draft release is not visible).\n"
                    f"  Fix: deploy or update to a published release that has one, or from a "
                    f"source checkout run `./hive/release.sh {version}`, which uploads the "
                    f"package to {bucket}. Then re-run this provision/update."
                )
            data = resp.content
            # Integrity: the release publishes <package>.sha256 next to the package (release.yml
            # build-hive). Refuse a package without one or with a different hash: every Hive
            # installs what lands in S3 under this key.
            sums = await client.get(gh_url + ".sha256")
            expected = sums.text.split()[0].lower() if sums.status_code == 200 and sums.text.split() else ""
            actual = hashlib.sha256(data).hexdigest()
            if expected != actual:
                raise RuntimeError(
                    f"Hive release v{version}: the downloaded package does not match its published "
                    f"checksum (HTTP {sums.status_code} for {gh_url}.sha256). Not uploaded."
                )

            side = await _release_build_info(client, gh_url, actual)

        # Upload to S3: the package, then its checksum (a package without one is refused
        # on the box, so a failed second put is repaired by the next sync above), then the
        # build identity that names both
        await asyncio.to_thread(_put, s3_key, data)
        await asyncio.to_thread(_put, sums_key, _sums(actual))
        if side is not None:
            await asyncio.to_thread(_put, f"v{version}/build.json", _build_json(side))

    # ── IAM ────────────────────────────────────────────────────────

    async def _create_iam_role(self, session, name: str) -> str:  # noqa: C901
        """Create IAM role for Hive instance. Returns role ARN."""
        role_name = f"SwarmAI-Hive-{name}"

        def _create():
            iam = session.client("iam")
            kwargs: dict = {}
            boundary = _boundary_arn(session, iam)
            if boundary:  # an account set up from the permission template requires it
                kwargs["PermissionsBoundary"] = boundary
            try:
                resp = iam.create_role(
                    RoleName=role_name,
                    AssumeRolePolicyDocument=json.dumps(EC2_TRUST_POLICY),
                    Description=f"SwarmAI Hive instance role for {name}",
                    Tags=[{"Key": "HiveName", "Value": name}, MANAGED_TAG],
                    **kwargs,
                )
                role_arn = resp["Role"]["Arn"]
            except iam.exceptions.EntityAlreadyExistsException:
                resp = iam.get_role(RoleName=role_name)
                role_arn = resp["Role"]["Arn"]

            _put_hive_role_policy(iam, role_name)
            # SSM managed policy (for updates via SSM Run Command)
            iam.attach_role_policy(
                RoleName=role_name,
                PolicyArn="arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore",
            )
            return role_arn

        return await asyncio.to_thread(_create)

    async def _create_instance_profile(self, session, name: str) -> str:
        """Create instance profile and attach role. Returns profile ARN."""
        profile_name = f"SwarmAI-Hive-{name}"
        role_name = f"SwarmAI-Hive-{name}"

        def _create():
            iam = session.client("iam")
            try:
                resp = iam.create_instance_profile(InstanceProfileName=profile_name)
                profile_arn = resp["InstanceProfile"]["Arn"]
            except iam.exceptions.EntityAlreadyExistsException:
                resp = iam.get_instance_profile(InstanceProfileName=profile_name)
                profile_arn = resp["InstanceProfile"]["Arn"]

            # Attach role (may already be attached)
            try:
                iam.add_role_to_instance_profile(
                    InstanceProfileName=profile_name, RoleName=role_name
                )
            except iam.exceptions.LimitExceededException:
                # M3: Verify the attached role is the one we want
                ip = iam.get_instance_profile(InstanceProfileName=profile_name)
                attached = [r["RoleName"] for r in ip["InstanceProfile"].get("Roles", [])]
                if role_name not in attached:
                    raise RuntimeError(
                        f"Instance profile {profile_name} has wrong role attached: "
                        f"{attached} (expected {role_name})"
                    )
            except Exception as e:
                if "Cannot exceed quota" in str(e) or "already" in str(e).lower():
                    pass
                else:
                    raise
            return profile_arn

        profile_arn = await asyncio.to_thread(_create)
        # Wait for propagation (IAM is eventually consistent)
        logger.info("Waiting 15s for IAM instance profile propagation...")
        await asyncio.sleep(15)
        return profile_arn

    # ── Security Group ─────────────────────────────────────────────

    async def _create_security_group(
        self, session, name: str, region: str
    ) -> str:
        """Create security group. Returns SG ID."""
        sg_name = f"SwarmAI-Hive-{name}-sg"

        def _create():
            ec2 = session.client("ec2", region_name=region)

            # Get default VPC
            vpcs = ec2.describe_vpcs(Filters=[{"Name": "isDefault", "Values": ["true"]}])
            vpc_id = vpcs["Vpcs"][0]["VpcId"] if vpcs["Vpcs"] else None

            try:
                kwargs: dict[str, Any] = {
                    "GroupName": sg_name,
                    "Description": f"SwarmAI Hive {name} - HTTP from CloudFront only",
                    "TagSpecifications": [{"ResourceType": "security-group", "Tags": [
                        {"Key": "Name", "Value": sg_name}, {"Key": "HiveName", "Value": name},
                        MANAGED_TAG]}],
                }
                if vpc_id:
                    kwargs["VpcId"] = vpc_id
                resp = ec2.create_security_group(**kwargs)
                sg_id = resp["GroupId"]

                # Inbound rules: port 80 from CloudFront ONLY (NO SSH, no 443)
                #
                # CloudFront connects to origin via HTTP (OriginProtocolPolicy:
                # http-only), so only port 80 is needed.  Port 443 is NOT opened
                # because all HTTPS terminates at CloudFront.
                #
                # We use the AWS-managed prefix list for CloudFront origin-facing
                # IPs instead of 0.0.0.0/0.  This prevents DyePack alerts
                # (palisade_dyepack_ec2_ip_authentication) by making the EC2
                # unreachable from the public internet — only CloudFront can
                # connect.  Defense-in-depth: Caddy still enforces bcrypt basic
                # auth on ALL paths.
                #
                # Prefix list lookup: com.amazonaws.global.cloudfront.origin-facing
                # This is a global AWS-managed prefix list containing all CF IPs.
                cf_prefix_lists = ec2.describe_managed_prefix_lists(
                    Filters=[{
                        "Name": "prefix-list-name",
                        "Values": ["com.amazonaws.global.cloudfront.origin-facing"],
                    }]
                )
                if cf_prefix_lists["PrefixLists"]:
                    cf_pl_id = cf_prefix_lists["PrefixLists"][0]["PrefixListId"]
                    ec2.authorize_security_group_ingress(
                        GroupId=sg_id,
                        IpPermissions=[
                            {
                                "IpProtocol": "tcp",
                                "FromPort": 80,
                                "ToPort": 80,
                                "PrefixListIds": [{
                                    "PrefixListId": cf_pl_id,
                                    "Description": "HTTP from CloudFront only",
                                }],
                            },
                        ],
                    )
                else:
                    # PE-review P1-7: fail instead of falling back to 0.0.0.0/0.
                    # If the prefix list isn't found, the region likely has other
                    # issues. Failing here is safer than opening port 80 to the internet.
                    raise RuntimeError(
                        f"CloudFront origin-facing prefix list not found in {region}. "
                        f"Cannot create secure security group — aborting deploy."
                    )
                return sg_id
            except Exception as e:
                if "InvalidGroup.Duplicate" in str(e):
                    # SG exists from prior failed deploy
                    sgs = ec2.describe_security_groups(
                        Filters=[{"Name": "group-name", "Values": [sg_name]}]
                    )
                    return sgs["SecurityGroups"][0]["GroupId"]
                raise

        return await asyncio.to_thread(_create)

    # ── EC2 ────────────────────────────────────────────────────────

    @staticmethod
    def _validate_custom_ami_id(custom_ami_id: str | None) -> str | None:
        """Defense-in-depth guard for the pre-baked AMI id read from the DB row.

        The API validates custom_ami_id on write (routers/hive.py), but a row
        written outside the API (manual sqlite / migration) must NOT reach
        boto3 run_instances(ImageId=...) unvalidated — an arbitrary/typo'd id
        would launch the wrong image or emit a cryptic AWS error. Returns the id
        unchanged when valid; None/empty → None (deploy falls back to base AL2023);
        malformed → raises ValueError (fail-loud, before any resource is created).
        """
        if not custom_ami_id:
            return None
        if not AMI_ID_RE.match(custom_ami_id):
            raise ValueError(
                f"Invalid custom_ami_id in DB row: {custom_ami_id!r} "
                f"(must match {AMI_ID_RE.pattern})"
            )
        return custom_ami_id

    async def _get_latest_ami(self, session, region: str) -> str:
        """Get latest Amazon Linux 2023 ARM64 AMI via SSM parameter."""
        def _lookup():
            ssm = session.client("ssm", region_name=region)
            # L: No fallback — region-specific hardcoded AMI would fail in other regions.
            # Let the exception propagate so deploy() reports a clear error.
            resp = ssm.get_parameter(Name=AL2023_ARM64_SSM_PARAM)
            return resp["Parameter"]["Value"]

        return await asyncio.to_thread(_lookup)

    async def _launch_ec2(
        self,
        session,
        name: str,
        instance_profile_arn: str,
        sg_id: str,
        user_data: str,
        instance_type: str,
        region: str,
        version: str,
        custom_ami_id: str | None = None,
    ) -> str:
        """Launch EC2 instance. Returns instance ID.

        custom_ami_id: when set (a pre-baked AMI), use it as the ImageId and skip
        the SSM base-AL2023 lookup. When None/empty, fall back to the base AL2023
        AMI + full on-machine install (existing behavior, zero regression).
        Explicit truthiness (not ``or``) so an empty string can't silently mask a
        misconfigured value — it falls back to base, which is the safe default.
        """
        if instance_type not in ALLOWED_INSTANCE_TYPES:
            raise ValueError(
                f"Instance type '{instance_type}' not allowed. "
                f"Permitted: {', '.join(sorted(ALLOWED_INSTANCE_TYPES))}"
            )

        if custom_ami_id:
            ami_id = custom_ami_id
        else:
            ami_id = await self._get_latest_ami(session, region)

        def _launch():
            ec2 = session.client("ec2", region_name=region)
            # Under VPC Block Public Access the Hive goes into the SwarmAI Hive subnet, the
            # only one excluded (hive/bpa_subnet.py); without BPA, the default subnet as
            # before. The lock keeps a cleanup from deleting that subnet before the launch.
            with bpa_subnet.region_lock(region):
                subnet_id = bpa_subnet.ensure_hive_subnet(ec2, region, instance_type)
                placement = bpa_subnet.launch_placement(subnet_id, sg_id)
                resp = self._run_instances(ec2, ami_id, instance_type, instance_profile_arn,
                                           user_data, name, version, placement)
            instance_id = resp["Instances"][0]["InstanceId"]
            logger.info("Launched EC2: %s (type=%s, ami=%s, subnet=%s)", instance_id,
                        instance_type, ami_id, subnet_id or "default")

            # Wait until running
            ec2.get_waiter("instance_running").wait(InstanceIds=[instance_id])
            return instance_id

        return await asyncio.to_thread(_launch)

    @staticmethod
    def _run_instances(ec2, ami_id: str, instance_type: str, instance_profile_arn: str,
                       user_data: str, name: str, version: str, placement: dict) -> dict:
        """One run_instances call: the Hive's image, profile, disk and tags, placed by
        *placement* (bpa_subnet.launch_placement: its security group, and under VPC Block
        Public Access its network interface in the Hive subnet)."""
        return ec2.run_instances(
            **placement,
            ImageId=ami_id,
            InstanceType=instance_type,
            MinCount=1,
            MaxCount=1,
            IamInstanceProfile={"Arn": instance_profile_arn},
            UserData=user_data,
            BlockDeviceMappings=[
                {
                    "DeviceName": "/dev/xvda",
                    "Ebs": {
                        "VolumeSize": 50,
                        "VolumeType": "gp3",
                        "DeleteOnTermination": True,
                    },
                }
            ],
            TagSpecifications=[
                {
                    "ResourceType": "instance",
                    "Tags": [
                        {"Key": "Name", "Value": f"SwarmAI-Hive-{name}"},
                        {"Key": "HiveName", "Value": name},
                        {"Key": "HiveStatus", "Value": "provisioning"},
                        {"Key": "HiveVersion", "Value": version},
                        MANAGED_TAG,
                    ],
                },
                {"ResourceType": "volume", "Tags": [{"Key": "HiveName", "Value": name},
                                                    MANAGED_TAG]},
                # the template allows RunInstances only when every created resource
                # is tagged (core/aws_permissions RunTaggedInstances)
                {"ResourceType": "network-interface", "Tags": [{"Key": "HiveName", "Value": name},
                                                               MANAGED_TAG]},
            ],
            MetadataOptions={
                "HttpTokens": "required",  # IMDSv2 only
                "HttpEndpoint": "enabled",
            },
        )

    # ── Elastic IP ─────────────────────────────────────────────────

    async def _allocate_elastic_ip(
        self, session, instance_id: str, name: str, region: str
    ) -> tuple[str, str]:
        """Allocate and associate EIP. Returns (alloc_id, public_ip)."""
        def _allocate():
            ec2 = session.client("ec2", region_name=region)
            alloc = ec2.allocate_address(
                Domain="vpc",
                TagSpecifications=[
                    {
                        "ResourceType": "elastic-ip",
                        "Tags": [
                            {"Key": "Name", "Value": f"SwarmAI-Hive-{name}"},
                            {"Key": "HiveName", "Value": name},
                            MANAGED_TAG,
                        ],
                    }
                ],
            )
            alloc_id = alloc["AllocationId"]
            public_ip = alloc["PublicIp"]

            ec2.associate_address(
                AllocationId=alloc_id, InstanceId=instance_id
            )
            logger.info("EIP %s (%s) associated with %s", alloc_id, public_ip, instance_id)
            return alloc_id, public_ip

        return await asyncio.to_thread(_allocate)

    # ── Health check ───────────────────────────────────────────────

    async def _wait_healthy_via_tag(
        self, session, ec2_id: str, region: str, timeout: int = 300
    ) -> bool:
        """Poll EC2 HiveStatus tag until 'ready' or timeout.

        User-data script tags the instance with HiveStatus=ready when setup
        completes (step 9).  This avoids network-level issues:
        - SG only allows CloudFront IPs (deployer IP blocked)
        - Caddy requires basic auth on all paths including /health

        EC2 DescribeTags uses the AWS API, not the instance network.
        """
        start = time.monotonic()
        # Create client once — reused across all poll iterations (PE-H1)
        ec2_client = session.client("ec2", region_name=region)

        def _check():
            resp = ec2_client.describe_tags(
                Filters=[
                    {"Name": "resource-id", "Values": [ec2_id]},
                    {"Name": "key", "Values": ["HiveStatus"]},
                ]
            )
            for tag in resp.get("Tags", []):
                if tag["Key"] == "HiveStatus":
                    return tag["Value"]
            return None

        while time.monotonic() - start < timeout:
            status = await asyncio.to_thread(_check)
            if status == "ready":
                logger.info("Hive %s healthy (tag HiveStatus=ready)", ec2_id)
                return True
            if status == "error":
                logger.warning("Hive %s user-data failed (tag HiveStatus=error)", ec2_id)
                return False
            await asyncio.sleep(10)

        logger.warning("Hive %s tag not ready within %ds", ec2_id, timeout)
        return False

    async def _wait_healthy_via_ssm(
        self, session, ec2_id: str, region: str, timeout: int = 180
    ) -> bool:
        """Check health via SSM Run Command (curl localhost).

        Used for start() where the instance is already running but we can't
        reach it via network (SG only allows CloudFront).
        """
        # one client for every poll (PE-H1), made in the first check's thread: a client
        # build parses the service model (seconds under CPU load), never on the event loop
        made: dict[str, Any] = {}

        def _check():
            try:
                ssm_client = made.get("ssm")
                if ssm_client is None:
                    ssm_client = made["ssm"] = session.client("ssm", region_name=region)
                resp = ssm_client.send_command(
                    InstanceIds=[ec2_id],
                    DocumentName="AWS-RunShellScript",
                    Parameters={"commands": [
                        "curl -sf http://127.0.0.1:18321/health && echo HEALTHY || echo UNHEALTHY"
                    ]},
                    TimeoutSeconds=30,
                    Comment="SwarmAI Hive health check",
                )
                command_id = resp["Command"]["CommandId"]
                # PE-H2: max 6 iterations (30s) instead of 12 (60s) to avoid
                # blocking thread pool worker too long. Outer loop retries.
                for _ in range(6):
                    result = ssm_client.get_command_invocation(
                        CommandId=command_id, InstanceId=ec2_id
                    )
                    if result["Status"] in ("Success", "Failed", "Cancelled", "TimedOut"):
                        return "HEALTHY" in result.get("StandardOutputContent", "")
                    time.sleep(5)
            except Exception as e:
                logger.debug("SSM health check failed (retrying): %s", e)
            return False

        from core import executors
        start = time.monotonic()
        while time.monotonic() - start < timeout:
            # each check holds its thread up to 30 s: hive_lifecycle, never the default executor
            if await executors.run_in("hive_lifecycle", _check):
                logger.info("Hive %s healthy (SSM)", ec2_id)
                return True
            await asyncio.sleep(10)

        logger.warning("Hive %s SSM health check timeout after %ds", ec2_id, timeout)
        return False

    # ── CloudFront ─────────────────────────────────────────────────

    async def _get_ec2_public_dns(
        self, session, instance_id: str, region: str
    ) -> str:
        """Get EC2 instance's public DNS name (required for CloudFront origin)."""
        def _lookup():
            ec2 = session.client("ec2", region_name=region)
            resp = ec2.describe_instances(InstanceIds=[instance_id])
            return resp["Reservations"][0]["Instances"][0].get("PublicDnsName", "")

        dns = await asyncio.to_thread(_lookup)
        if not dns:
            raise RuntimeError(f"EC2 {instance_id} has no public DNS name")
        return dns

    async def _create_cloudfront(
        self, session, origin_domain: str, name: str, origin_secret: str
    ) -> tuple[str, str]:
        """Create CloudFront distribution. Returns (dist_id, domain_name).

        origin_domain must be a DNS name (not an IP) — CloudFront rejects IPs.
        Use _get_ec2_public_dns() to resolve the EC2 public DNS name.
        origin_secret is sent to the origin as X-Swarm-Origin (CustomHeaders): the
        Hive's Caddyfile answers 403 without it.
        """
        import uuid as _uuid

        def _create():
            cf = session.client("cloudfront")
            caller_ref = f"hive-{name}-{_uuid.uuid4().hex[:8]}"

            dist_config = {
                "CallerReference": caller_ref,
                "Comment": f"SwarmAI Hive: {name}",
                "Enabled": True,
                "PriceClass": "PriceClass_100",
                "HttpVersion": "http2and3",
                "DefaultRootObject": "",
                "Origins": {
                    "Quantity": 1,
                    "Items": [
                        {
                            "Id": _HIVE_ORIGIN_ID,
                            "DomainName": origin_domain,
                            "CustomOriginConfig": {
                                "HTTPPort": 80,
                                "HTTPSPort": 443,
                                "OriginProtocolPolicy": "http-only",
                                "OriginReadTimeout": 60,
                                "OriginKeepaliveTimeout": 30,
                            },
                        }
                    ],
                },
                "DefaultCacheBehavior": {
                    "TargetOriginId": "hive-origin",
                    "ViewerProtocolPolicy": "redirect-to-https",
                    "AllowedMethods": {
                        "Quantity": 7,
                        "Items": ["GET", "HEAD", "OPTIONS", "PUT", "POST", "PATCH", "DELETE"],
                        "CachedMethods": {"Quantity": 2, "Items": ["GET", "HEAD"]},
                    },
                    "CachePolicyId": "4135ea2d-6df8-44a3-9df3-4b5a84be39ad",  # CachingDisabled
                    "OriginRequestPolicyId": "216adef6-5c7f-47e4-b989-5492eafa07d3",  # AllViewer
                    "Compress": True,
                    "FunctionAssociations": {"Quantity": 0},
                },
                # No separate /assets/* behavior — all traffic uses default
                # (CachingDisabled + AllViewer which forwards Authorization).
                # Caddy enforces basic auth on ALL paths including assets,
                # so a CachingOptimized behavior without auth forwarding = 401.
                # Browser-side caching via hashed filenames is sufficient.
                "CacheBehaviors": {"Quantity": 0, "Items": []},
            }
            _set_origin_header(dist_config, origin_secret)

            resp = cf.create_distribution(DistributionConfig=dist_config)
            dist_id = resp["Distribution"]["Id"]
            domain = resp["Distribution"]["DomainName"]
            logger.info("CloudFront created: %s (%s)", dist_id, domain)
            return dist_id, domain

        return await asyncio.to_thread(_create)

    async def _wait_cloudfront_deployed(
        self, session, dist_id: str, timeout: int = 1200
    ) -> bool:
        """Wait for CloudFront distribution to reach Deployed status."""
        # M1: Create client once — reused across all poll iterations
        cf_client = session.client("cloudfront")

        def _check():
            resp = cf_client.get_distribution(Id=dist_id)
            return resp["Distribution"]["Status"]

        start = time.monotonic()
        while time.monotonic() - start < timeout:
            status = await asyncio.to_thread(_check)
            if status == "Deployed":
                logger.info("CloudFront %s deployed", dist_id)
                return True
            logger.info("CloudFront %s status: %s (waiting...)", dist_id, status)
            await asyncio.sleep(30)

        logger.warning("CloudFront %s not deployed within %ds", dist_id, timeout)
        return False

    # ── Deploy orchestration ───────────────────────────────────────

    async def deploy(self, instance_id: str) -> None:
        """Full deploy: S3 -> IAM -> SG -> EC2 -> EIP -> health -> CF.

        Called as a background task via asyncio.create_task().
        Updates DB status at each step. On failure, cleans up partial resources.
        """
        created_resources: dict[str, str] = {}  # track for cleanup on failure

        try:
            # PE-review P0-4: atomic status gate prevents TOCTOU race.
            # UPDATE WHERE returns rowcount=0 if another task already claimed it.
            async with aiosqlite.connect(str(self.db_path)) as conn:
                await conn.execute("PRAGMA busy_timeout = 3000")
                cursor = await conn.execute(
                    "UPDATE hive_instances SET status = 'provisioning', claim_boot = ?, "
                    "updated_at = datetime('now') WHERE id = ? AND status IN ('pending', 'error')",
                    (BOOT_ID, instance_id),
                )
                await conn.commit()
                if cursor.rowcount:
                    claims.claimed(instance_id)
                if cursor.rowcount == 0:
                    logger.warning("Deploy skipped — instance %s not in pending/error (concurrent deploy?)", instance_id)
                    return
            instance = await self._get_instance(instance_id)

            account = await self._get_account(instance["account_ref"])
            name = instance["name"]
            # PE-review P1-8: defensive name validation (not just router-level)
            if not HIVE_NAME_RE.match(name):
                raise ValueError(f"Invalid hive name: {name!r}")
            region = instance["region"]
            version = await self._resolve_version(instance.get("version"))
            instance_type = instance.get("instance_type", "m7g.xlarge")
            # Optional pre-baked AMI: when set, ImageId=this AMI + user_data skips
            # dnf/pip (AMI already固化 them). None/empty → base AL2023 + full install.
            # Re-validate the DB value before it reaches boto3 (defense-in-depth;
            # see _validate_custom_ami_id). Empty/NULL → base AL2023 fallback.
            custom_ami_id = self._validate_custom_ami_id(instance.get("custom_ami_id"))
            # Persist resolved version
            await self._update_instance(instance_id, version=version)

            session = await self._session(account, region, "manage")
            aws_account_id = account.get("account_id", "")

            # Step 0: a region whose VPC Block Public Access forbids exclusions can never
            # be reached through CloudFront: stop before anything is created
            # (the subnet itself is prepared at the launch, hive/bpa_subnet.py)
            bpa = await asyncio.to_thread(
                bpa_subnet.bpa_state, session.client("ec2", region_name=region))
            if bpa and bpa["blocking"] and not bpa["exclusions_allowed"]:
                raise bpa_subnet.BpaError(bpa_subnet.blocked_message(region))

            # Step 1: S3
            bucket = await self._ensure_s3_bucket(session, region, aws_account_id)
            await self._update_instance(instance_id, s3_bucket=bucket)

            # Step 2: Sync release to S3 (the package of this Host's build when one is found)
            from core import build_identity
            host_build = await asyncio.to_thread(build_identity.current)
            await self._sync_release_to_s3(session, bucket, version, region, aws_account_id,
                                           build=host_build)

            # Step 3: IAM
            role_arn = await self._create_iam_role(session, name)
            created_resources["iam_role"] = f"SwarmAI-Hive-{name}"
            await self._update_instance(instance_id, iam_role_name=f"SwarmAI-Hive-{name}")

            # Step 4: Instance Profile
            profile_arn = await self._create_instance_profile(session, name)
            created_resources["instance_profile"] = f"SwarmAI-Hive-{name}"
            await self._update_instance(instance_id, iam_instance_profile_arn=profile_arn)

            # Step 5: Security Group
            sg_id = await self._create_security_group(session, name, region)
            created_resources["security_group"] = sg_id
            await self._update_instance(instance_id, security_group_id=sg_id)

            # Step 6: Generate user-data. The origin secret is made here, before the
            # launch: the Caddyfile is written from user data on first boot, and the
            # distribution that sends the secret is only created at step 10.
            # The access list (hive/access.py): the Host's own key, and the person keys the
            # Host already has for this Hive (a retry keeps them).
            from hive.access import HOST_USERS, deploy_access
            from hive.user_data import render_user_data

            host_key, host_hash, person_keys = await deploy_access(str(self.db_path), instance_id)
            origin_secret = secrets.token_urlsafe(32)
            user_data = render_user_data(
                s3_bucket=bucket,
                version=version,
                auth_user=HOST_USERS[0],
                auth_hash=host_hash,
                region=region,
                prebaked=bool(custom_ami_id),
                origin_secret=origin_secret,
                access=person_keys,
            )
            await self._update_instance(
                instance_id, auth_user=HOST_USERS[0], auth_password=host_key,
                origin_secret=origin_secret,
            )

            # Step 7: Launch EC2
            await self._update_instance(instance_id, status="installing")
            ec2_id = await self._launch_ec2(
                session, name, profile_arn, sg_id, user_data, instance_type, region, version,
                custom_ami_id=custom_ami_id,
            )
            created_resources["ec2_instance"] = ec2_id
            await self._update_instance(instance_id, ec2_instance_id=ec2_id)

            # Step 8: Elastic IP
            alloc_id, public_ip = await self._allocate_elastic_ip(
                session, ec2_id, name, region
            )
            created_resources["elastic_ip"] = alloc_id
            await self._update_instance(
                instance_id,
                elastic_ip_alloc_id=alloc_id,
                ec2_public_ip=public_ip,
            )
            # Step 8b: the role's credentials work only from this address (and its VPC's
            # endpoints) from now on (hive_iam_policy); written once the Elastic IP is the
            # instance's address
            # (a VPC that cannot be read: the Elastic IP Deny refusing endpoint traffic too,
            # not step 3's policy with no Deny; with no valid Elastic IP either, step 3's stays)
            role_policy = await asyncio.to_thread(
                _refresh_role_policy, session, region, f"SwarmAI-Hive-{name}", ec2_id, public_ip,
                None, False)

            # Step 9: Wait for healthy (via EC2 tag, not HTTP — SG blocks non-CF traffic)
            healthy = await self._wait_healthy_via_tag(session, ec2_id, region, timeout=FIRST_BOOT_WAIT_S)
            if not healthy:
                note = (" The Hive's VPC could not be read, so its role refused requests through "
                        "this VPC's endpoints (an S3 or SSM endpoint there stops the setup); retry "
                        "once EC2 answers." if role_policy == "closed" else "")
                # read now: the cleanup below terminates the instance, and its log with it
                console = await asyncio.to_thread(_console_tail, session, region, ec2_id)
                await self._update_instance(
                    instance_id,
                    status="error",
                    error_message="EC2 setup timeout — check /var/log/hive-setup.log." + note
                    + (f"\nThe instance's console output, last lines:\n{console}" if console else ""),
                )
                # Cleanup partial resources on health timeout
                try:
                    await self._cleanup_resources(
                        session, region, created_resources,
                    )
                    await self._forget_terminated_instance(
                        session, region, instance_id, created_resources.get("ec2_instance"))
                except Exception as cleanup_err:
                    logger.error("Cleanup on health timeout also failed: %s", cleanup_err)
                return

            await self._update_instance(instance_id, status="running", came_up=True)

            # Step 10: CloudFront (needs DNS name, not IP — CF rejects IPs)
            origin_dns = await self._get_ec2_public_dns(session, ec2_id, region)
            dist_id, cf_domain = await self._create_cloudfront(
                session, origin_dns, name, origin_secret)
            created_resources["cloudfront"] = dist_id
            await self._update_instance(
                instance_id,
                cloudfront_dist_id=dist_id,
                cloudfront_domain=cf_domain,
            )

            # Step 11: Wait for CloudFront
            cf_deployed = await self._wait_cloudfront_deployed(session, dist_id, timeout=1200)
            if not cf_deployed:
                logger.warning("CloudFront not deployed in time, but Hive is running via HTTP")
                # Don't fail the deploy — Hive is already accessible via HTTP

            logger.info(
                "Hive %s fully deployed: https://%s (EC2: %s, IP: %s)",
                name, cf_domain, ec2_id, public_ip,
            )

        except Exception as e:
            logger.exception("Deploy failed for instance %s", instance_id)
            # G10: Track resource cleanup status so users know if they're being billed
            cleanup_status = "no_resources"
            if created_resources:
                try:
                    instance = await self._get_instance(instance_id)
                    account = await self._get_account(instance["account_ref"])
                    cleanup_session = await self._session(account, instance["region"], "cleanup")
                    await self._cleanup_resources(
                        cleanup_session,
                        instance["region"],
                        created_resources,
                    )
                    cleanup_status = "cleaned"
                    await self._forget_terminated_instance(
                        cleanup_session, instance["region"], instance_id,
                        created_resources.get("ec2_instance"))
                except Exception as cleanup_err:
                    logger.error("Cleanup also failed: %s", cleanup_err)
                    cleanup_status = f"partial_cleanup_failed: {str(cleanup_err)[:100]}"

            await self._update_instance(
                instance_id,
                status="error",
                error_message=f"{str(e)[:400]} [resources: {cleanup_status}]",
            )

    # ── CloudFront left enabled ──────────────────────────────────────

    async def _ensure_cloudfront_enabled(self, session, dist_id: str) -> None:
        """Enable a distribution an older SwarmAI disabled when it stopped the Hive.

        Stop and start no longer touch the distribution: it stays enabled while the Hive
        is stopped (a distribution with no traffic costs nothing), so a dispatch right
        after a start does not wait minutes for CloudFront to propagate. A Hive stopped by
        an older version still has a disabled one: start enables it once (that start then
        waits for it like before). No call is made to change an enabled distribution.
        Best-effort: logs a warning on failure, never blocks start.
        """
        if not dist_id:
            return

        def _enable():
            cf = session.client("cloudfront")
            try:
                dist = cf.get_distribution(Id=dist_id)
                config = dist["Distribution"]["DistributionConfig"]
                if config["Enabled"]:
                    return
                config["Enabled"] = True
                cf.update_distribution(
                    Id=dist_id, DistributionConfig=config, IfMatch=dist["ETag"]
                )
                logger.info("CloudFront %s enabled (an older version had disabled it)", dist_id)
            except Exception as e:
                logger.warning("Failed to enable CloudFront %s: %s", dist_id, e)

        from core import executors
        await executors.run_in("hive_lifecycle", _enable)

    # ── Lifecycle operations ───────────────────────────────────────

    async def claim_stop(self, instance_id: str) -> None:
        """H1: atomic status gate running → stopping; raises RuntimeError when the Hive is
        not running (or another stop or restart holds it)."""
        async with aiosqlite.connect(str(self.db_path)) as conn:
            await conn.execute("PRAGMA busy_timeout = 3000")
            await conn.execute("PRAGMA foreign_keys = ON")
            cursor = await conn.execute(
                "UPDATE hive_instances SET status = 'stopping', claim_boot = ?, "
                "updated_at = datetime('now') WHERE id = ? AND status = 'running'",
                (BOOT_ID, instance_id),
            )
            await conn.commit()
            if cursor.rowcount == 0:
                raise RuntimeError(f"Instance {instance_id} is not in 'running' state")
            claims.claimed(instance_id)

    async def release_stop_claim(self, instance_id: str) -> bool:
        """Give back a claim_stop nothing has acted on yet (stopping → running): the idle
        stop's claim when a dispatch to the Hive began meanwhile (core/hive_idle). True
        when the claim was given back."""
        async with aiosqlite.connect(str(self.db_path)) as conn:
            await conn.execute("PRAGMA busy_timeout = 3000")
            await conn.execute("PRAGMA foreign_keys = ON")
            cursor = await conn.execute(
                "UPDATE hive_instances SET status = 'running', updated_at = datetime('now') "
                "WHERE id = ? AND status = 'stopping'",
                (instance_id,),
            )
            await conn.commit()
            return cursor.rowcount == 1

    async def restart(self, instance_id: str) -> bool:
        """Stop a Hive the restart route claimed (claim_stop), then start it: the owner
        agent's restart (scripts.swarm_out restart-hive), run in the background so the
        start never depends on the caller still waiting. A failed stop is not followed by
        a start (stop leaves the Hive in error with the reason, or running when AWS was not
        reached); start records its own outcome (running, or error with the reason).
        False when AWS was not reached for the stop: nothing was restarted."""
        try:
            await self.stop(instance_id, claimed=True)
        except Exception as e:  # noqa: BLE001 — stop recorded it on the Hive; nothing to start
            logger.warning("Hive %s restart: the stop failed (%s); not starting it",
                           instance_id, type(e).__name__)
            from core import aws_account
            return not aws_account.unreached(e)
        try:
            await self.start(instance_id)
        except Exception as e:  # noqa: BLE001 — start recorded it on the Hive
            logger.warning("Hive %s restart: the start failed (%s)", instance_id, type(e).__name__)
        return True

    async def stop(self, instance_id: str, claimed: bool = False) -> None:
        """Stop a running Hive (EC2 stop). Its CloudFront distribution stays enabled
        (_ensure_cloudfront_enabled). ``claimed``: the caller already moved it to
        'stopping' (claim_stop). AWS not reached leaves it 'running', which it is: the idle
        stop tries again at its next round. Once AWS took the stop, losing the connection
        while waiting for its end changes nothing: the Hive is 'stopped'."""
        before = {"status": "running"}
        asked = False   # AWS took the stop: from then on the instance is on its way down
        if not claimed:
            await self.claim_stop(instance_id)

        try:
            instance = await self._get_instance(instance_id)
            account = await self._get_account(instance["account_ref"])
            session = await self._lifecycle_session(instance_id, account, instance["region"], "stop")
            ec2_id = instance.get("ec2_instance_id")
            if not ec2_id:
                raise ValueError("No EC2 instance ID")
        except Exception as e:
            # claimed but never reached EC2: 'stopping' would stay forever (nothing resets
            # it and start takes only stopped or error)
            await self._lifecycle_failed(instance_id, "Stop", e, before)
            raise

        def _stop():
            nonlocal asked
            ec2 = session.client("ec2", region_name=instance["region"])
            ec2.stop_instances(InstanceIds=[ec2_id])
            asked = True
            ec2.get_waiter("instance_stopped").wait(InstanceIds=[ec2_id])

        from core import executors
        try:
            # the waiter holds its thread up to minutes: hive_lifecycle, never the default executor
            await executors.run_in("hive_lifecycle", _stop)
        except Exception as e:
            # U1/PE-3: Rollback status on failure — prevent zombie 'stopping' state. Never back
            # to 'running' once AWS took the stop: a stopped instance answers nothing, which
            # the idle stop reads as busy, and tasks would be sent to it
            from core import aws_account
            if not (asked and aws_account.unreached(e)):
                await self._lifecycle_failed(instance_id, "Stop", e, before)
                raise
            logger.info("Hive %s: stop asked; its end was not seen (%s)", instance_id, type(e).__name__)
        await self._update_instance(instance_id, status="stopped")

    async def start(self, instance_id: str) -> None:
        """Start a stopped Hive (EC2 start + wait healthy). Its CloudFront distribution
        stayed enabled, so nothing waits for CloudFront; one an older version disabled is
        enabled here (_ensure_cloudfront_enabled).

        Also the non-destructive recovery for an errored Hive whose instance still exists
        (a failed stop/start/health check): start_instances on a running instance is a
        no-op, then the same health check runs.

        AWS not reached before the start was asked for leaves the Hive as it was (stopped,
        or its earlier error)."""
        # H1: Atomic status gate — prevents concurrent start calls
        async with aiosqlite.connect(str(self.db_path)) as conn:
            await conn.execute("PRAGMA busy_timeout = 3000")
            await conn.execute("PRAGMA foreign_keys = ON")
            await conn.execute("BEGIN IMMEDIATE")   # what it was and the claim, as one step
            was = await (await conn.execute(
                "SELECT status, error_message FROM hive_instances WHERE id = ?", (instance_id,))).fetchone()
            cursor = await conn.execute(
                "UPDATE hive_instances SET status = 'starting', error_message = NULL, "
                "claim_boot = ?, updated_at = datetime('now') "
                "WHERE id = ? AND (status = 'stopped' OR (status = 'error' "
                "AND ec2_instance_id IS NOT NULL AND ec2_instance_id != ''))",
                (BOOT_ID, instance_id),
            )
            await conn.commit()
            if cursor.rowcount == 0:
                raise RuntimeError(f"Instance {instance_id} is not in 'stopped' state")
            claims.claimed(instance_id)
        before = {"status": was[0], "error_message": was[1]}
        asked = False   # AWS took the start: from then on the instance may be running

        try:
            instance = await self._get_instance(instance_id)
            account = await self._get_account(instance["account_ref"])
            region = instance["region"]
            session = await self._lifecycle_session(instance_id, account, region, "manage")
            ec2_id = instance.get("ec2_instance_id")
            if not ec2_id:
                raise ValueError("No EC2 instance ID")
        except Exception as e:
            # claimed but never reached EC2: 'starting' would stay forever, as in stop()
            await self._lifecycle_failed(instance_id, "Start", e, before)
            raise

        def _start():
            nonlocal asked
            ec2 = session.client("ec2", region_name=region)
            ec2.start_instances(InstanceIds=[ec2_id])
            asked = True
            ec2.get_waiter("instance_running").wait(InstanceIds=[ec2_id])

        from core import executors
        try:
            # a dispatch to a stopped Hive waits here (core/hive_idle.wake): the waiter holds
            # its thread up to minutes, on hive_lifecycle, never the default executor
            await executors.run_in("hive_lifecycle", _start)
        except Exception as e:
            # U1/PE-3: Rollback status on failure — prevent zombie 'starting' state. Once AWS
            # took the start, 'stopped' could be untrue (and never stopped when idle): 'error'
            if asked:
                await self._update_instance(instance_id, status="error",
                                            error_message=f"Start failed: {str(e)[:300]}")
            else:
                await self._lifecycle_failed(instance_id, "Start", e, before)
            raise
        await self._update_instance(instance_id, status="installing")
        # a distribution an older version disabled at stop: enabled while the health
        # check runs (an enabled one is left as it is)
        await self._ensure_cloudfront_enabled(session, instance.get("cloudfront_dist_id"))

        # Health check via SSM (SG blocks non-CloudFront HTTP traffic)
        if ec2_id:
            healthy = await self._wait_healthy_via_ssm(session, ec2_id, region, timeout=180)
            if healthy:
                await self._update_instance(instance_id, status="running", came_up=True)
            else:
                await self._update_instance(
                    instance_id, status="error",
                    error_message="Failed to become healthy after start",
                )
        else:
            await self._update_instance(instance_id, status="running", came_up=True)

    async def claim_update(self, instance_id: str) -> None:
        """G6: atomic status gate running → updating; raises RuntimeError when the Hive is
        not running (or another update holds it). The update route claims first, then
        runs update(claimed=True) in the background, so the UI sees 'updating' at once. The
        claim records this boot (hive/claims): a SwarmAI that stops in the middle leaves a
        claim the next start releases."""
        async with aiosqlite.connect(str(self.db_path)) as conn:
            await conn.execute("PRAGMA busy_timeout = 3000")
            await conn.execute("PRAGMA foreign_keys = ON")
            cursor = await conn.execute(
                "UPDATE hive_instances SET status = 'updating', claim_boot = ?, "
                "updated_at = datetime('now') WHERE id = ? AND status = 'running'",
                (BOOT_ID, instance_id),
            )
            await conn.commit()
            if cursor.rowcount == 0:
                raise RuntimeError(
                    f"Instance {instance_id} is not in 'running' state (concurrent update?)"
                )
        claims.claimed(instance_id)

    async def update(self, instance_id: str, version: str, claimed: bool = False) -> None:
        """Update a Hive to a new version via SSM Run Command."""
        if not claimed:
            await self.claim_update(instance_id)

        # P0-4: never leave a zombie 'updating' state. Every failure ends 'running' with the
        # reason, never 'error': an errored Hive is offered Retry, which deletes and recreates
        # it. A failure before the SSM command is sent never touched the Hive; after it is
        # sent the outcome on the box is unknown (the script rolls back a failure of its own
        # steps from the install on, but not one of SSM itself), so the message says which.
        _update_succeeded = False
        _command_sent = [False]
        try:
            instance = await self._get_instance(instance_id)
            account = await self._get_account(instance["account_ref"])
            session = await self._session(account, instance["region"], "manage")
            ec2_id = instance.get("ec2_instance_id")
            region = instance["region"]
            # Fail-loud on a missing persisted bucket rather than silently
            # recomputing a possibly-wrong name (recompute = new drift source).
            # s3_bucket is written at deploy Step 1; a NULL here means the
            # instance was never fully deployed (e.g. reset by a failed retry).
            bucket = instance.get("s3_bucket")
            if not bucket:
                raise RuntimeError(
                    f"Instance {instance_id} has no persisted s3_bucket "
                    f"(region {region}); it was never fully deployed — "
                    f"run deploy/retry before update."
                )

            if not ec2_id:
                raise ValueError("No EC2 instance ID")

            if not VERSION_RE.fullmatch(version):
                raise ValueError(f"Invalid version string: {version!r}")

            # Ensure the package of this Host's build is in S3 (core/build_identity), made by
            # this Host when nobody published it (hive/host_artifacts: minutes). The Hive
            # already at *version* is updated only to that build: without its package the
            # sync refuses before anything reaches the Hive.
            from core import build_identity
            host_build = await asyncio.to_thread(build_identity.current)
            want = build_identity.reported_id(host_build)
            at_version = str(instance.get("version") or "").removeprefix("v") == version
            got_build = await self._sync_release_to_s3(session, bucket, version, region,
                                                       account.get("account_id", ""),
                                                       build=host_build, strict=at_version)
            # the Hive moves to the version, on another build than the Host's: said on its card
            # (and read by update-hive), never raised: a dispatch's wake still lets the task through
            build_note = None
            if want is not None and got_build != want:
                from hive import host_artifacts
                why_not = (host_artifacts.package_reason(version, want)
                           or ("this Host is building its package; a later update takes it"
                               if host_artifacts.building("package", version, want) else "no package of it was found"))
                build_note = (f"Updated to v{version}, but on build {got_build or 'unknown'}, not this "
                              f"Host's build {want}: {why_not}.")

            # Refresh the role's inline policy so a policy change reaches existing Hives,
            # with the Hive's Elastic IP (stored at deploy step 8; read back from EC2 when
            # the row has none) and its VPC
            await asyncio.to_thread(
                _refresh_role_policy, session, region, f"SwarmAI-Hive-{instance['name']}", ec2_id,
                instance.get("ec2_public_ip"), instance.get("elastic_ip_alloc_id"))

            # SSM Run Command
            from hive.user_data import (BACKEND_INSTALL_SH, PACKAGE_CHECK_SH, REPLAY_HOST_SH,
                                        TMP_ON_DISK_SH,
                                        TREE_SITTER_GRAMMARS_SH, access_list_fix_sh,
                                        caddy_binary_update_sh, health_exempt_fix_sh)
            health_fix_sh = health_exempt_fix_sh()
            caddy_binary_sh = caddy_binary_update_sh()
            access_fix_sh = access_list_fix_sh()
            update_script = f"""#!/bin/bash
set -euo pipefail
{UPDATE_LOCK_SH}
echo "=== Updating to v{version} ==="

# First, before the install is touched: the Caddyfile's /health exemption becomes the
# literal request path (a failure restores the file and stops here).
{health_fix_sh}

# Then the Caddy binary: the pinned, checksum-checked release first boot installs, put in
# only when /usr/bin/caddy is another build (a failure keeps the old one and stops here).
{caddy_binary_sh}

# Then the access list: the Caddyfile's inline basic-auth line becomes the list both auth
# layers read (hive/access.py), and hive-auth.env becomes root-only (a failure restores the
# file and stops here). Prints "Access list: on" when the Hive has the list.
{access_fix_sh}

# G7: Backup for rollback — exclude .venv (~300MB, never overwritten by rsync; the rollback
# keeps the one in the install tree). --delete: an exact copy, also over a backup an aborted
# update left behind.
echo "Backing up current installation..."
rsync -a --delete --exclude='backend/.venv' /opt/swarmai/ /opt/swarmai.bak/

# Download and extract new version. A failed update leaves these behind, and /tmp is on
# disk (user_data.py TMP_ON_DISK_SH), so a reboot no longer clears them: start empty, or
# the files of the failed version would be deployed with this one.
rm -rf /tmp/hive-new /tmp/hive-update.tar.gz
aws s3 cp s3://{bucket}/v{version}/swarmai-hive-v{version}-linux-arm64.tar.gz /tmp/hive-update.tar.gz --region {region}
# Unpacked only when it is the package checksums.txt (uploaded with it) names; a mismatch
# stops here, before /opt/swarmai is touched.
{PACKAGE_CHECK_SH}
verify_hive_package /tmp/hive-update.tar.gz {bucket} {version} {region}
mkdir -p /tmp/hive-new
tar xzf /tmp/hive-update.tar.gz --strip-components=1 -C /tmp/hive-new/

{BACKEND_INSTALL_SH}

{_UPDATE_ROLLBACK_SH}
# From here on every failure rolls back.
UPDATE_ARMED=1

# Single rsync: sync EVERYTHING from tarball, protect ONLY runtime state.
# Denylist (protect): .venv (installed deps), .hive-bucket (deploy-time config), the
# code-intel grammars (gitignored, so never in the package; the step below rebuilds them
# only when the library version changed).
# Anything new in the tarball is automatically deployed — no allowlist to maintain.
rsync -a --delete \
  --exclude='backend/.venv' \
  --exclude='.hive-bucket' \
  --exclude='backend/generated/tree_sitter_grammars' \
  /tmp/hive-new/ /opt/swarmai/

# The new version's dependencies, at exactly the versions its uv.lock locks (install_backend)
# (a function's own failure does not reach the ERR trap, so it is named here)
UPDATE_PIP_STARTED=1
install_backend /opt/swarmai swarm || {{ echo "ERROR: update step failed: install_backend (the new version's dependencies)" | tee /dev/stderr; rollback_update; exit 1; }}
cd /opt/swarmai/backend

{TREE_SITTER_GRAMMARS_SH}

# Feature Map replay on this Hive: Chromium's packages, the replay user and its firewall rule
# (hive/replay-host.sh, taken from the checked package, never from the synced tree the Hive
# user owns; bounded, warn-only).
REPLAY_HOST_TARBALL=/tmp/hive-update.tar.gz
{REPLAY_HOST_SH}

{_UPDATE_NODE22_SH}

# The newest installed Node as the default node / npm / npx (design
# 2026-10-31-swarm-out-single-loop-fixes §2.7). The backend needs no Node, so a Hive whose
# Node is older than the frontend needs still updates; the reason is in this output. Root
# runs a root-only copy taken from the checked package, never the synced tree's script,
# which the Hive user owns and could rewrite (during the pip step) before root runs it.
ensure_node=$(mktemp /run/swarmai-ensure-node.XXXXXX)
{{ tar xzf /tmp/hive-update.tar.gz --wildcards --no-wildcards-match-slash -O '*/hive/ensure-node.sh' > "$ensure_node" \
    && [ -s "$ensure_node" ] && bash "$ensure_node"; }} \
  || echo "WARN: the Hive's Node is older than the frontend needs (or the package's ensure-node.sh could not run); its frontend tests cannot run"
rm -f "$ensure_node"

# NOTE: /etc/caddy/Caddyfile and /usr/bin/caddy live OUTSIDE /opt/swarmai/ — never touched
# by rsync. The Caddyfile imports the access list (/etc/swarmai-auth/hive-users). It changes
# only through its own edits: the /health and access list steps at the top of this script,
# the origin guard (_origin_guard_script) and update_caddyfile; the binary only through the
# step after the /health one; the list only through those steps and hive/access.py.

# ── MIGRATION (idempotent): backfill /etc/swarmai/hive-auth.env for hives provisioned
# BEFORE app-layer auth existed. Those instances have no env file, so the new
# HiveAuthMiddleware would read an empty hash and FAIL-CLOSED → total lockout on this
# very upgrade. rsync+restart does NOT re-run user_data step 6b, so we self-heal HERE:
# if the env file is absent, reconstruct it from the credential ALREADY on the box —
# the inline bcrypt hash in the deployed Caddyfile (guaranteed present on any running
# hive) + the admin user. Idempotent: skipped entirely if the file already exists
# (fresh provisions + already-migrated hives are untouched). Caught by meta-review
# (run_1e1cc8af); without it, deploying this feature would lock out every existing hive.
if [ ! -f /etc/swarmai/hive-auth.env ]; then
  echo "hive-auth.env absent — backfilling from deployed Caddyfile (pre-auth hive migration)"
  # The regex writes a literal dollar as [$]: inside these bash double quotes a
  # backslash-dollar reaches Python as a bare dollar, which the regex reads as
  # end-of-line, so the hash never matched and this backfill wrote nothing.
  MIG_HASH=$(python3 -c "
import re, sys
try:
    content = open('/etc/caddy/Caddyfile').read()
except OSError:
    sys.exit(0)  # no Caddyfile → nothing to migrate; middleware stays fail-closed
m = re.search(r'\\s+admin\\s+([$]2[abxy][$]\\S+)', content)
print(m.group(1) if m else '')
")
  if [ -n "$MIG_HASH" ]; then
    install -m 700 -d /etc/swarmai
    install -m 600 /dev/null /etc/swarmai/hive-auth.env
    printf 'HIVE_USER=%s\\nHIVE_PASS_HASH=%s\\n' 'admin' "$MIG_HASH" > /etc/swarmai/hive-auth.env
    chown root:root /etc/swarmai/hive-auth.env
    chmod 600 /etc/swarmai/hive-auth.env
    echo "hive-auth.env backfilled (app-layer auth will match the existing Caddy credential)"
  else
    echo "WARN: could not extract admin hash from Caddyfile — hive-auth.env NOT written; the backend reads the access list instead"
  fi
fi

# The systemd unit is installed once, at provision (user_data.py), and rsync only
# refreshes the copy under /opt/swarmai/hive/. A Hive provisioned before a unit change
# kept running the old unit: one without EnvironmentFile=/etc/swarmai/hive-auth.env
# started the backend with an empty HIVE_PASS_HASH, and app-layer auth denied every
# API request from that update on. Install the package's unit whenever it differs.
# Root takes it from the checked package itself, never from the synced tree: the Hive user
# owns that tree and could rewrite the unit there (during the pip step) before root installs
# it, and the unit says which user and commands the service runs. The unit it replaces is
# kept for the rollback in a file only root can write.
UPDATE_UNIT_NEW=$(mktemp /run/swarmai-hive.service.new.XXXXXX)
unit_new=$UPDATE_UNIT_NEW
tar xzf /tmp/hive-update.tar.gz --wildcards --no-wildcards-match-slash -O '*/hive/swarmai-hive.service' > "$unit_new"
[ -s "$unit_new" ]
if ! cmp -s "$unit_new" /etc/systemd/system/swarmai-hive.service; then
  echo "systemd unit changed — installing the package's swarmai-hive.service"
  if [ -f /etc/systemd/system/swarmai-hive.service ]; then
    unit_prev=$(mktemp /run/swarmai-hive.service.prev.XXXXXX)
    cp /etc/systemd/system/swarmai-hive.service "$unit_prev"
    UPDATE_UNIT_PREV=$unit_prev
  fi
  install -m 644 "$unit_new" /etc/systemd/system/swarmai-hive.service
  systemctl daemon-reload
fi
rm -f "$unit_new"
UPDATE_UNIT_NEW=""

# The nightly workspace backup cron is gone: the Hive role never had write access to
# backups/, so it never succeeded. A Hive provisioned before its removal still has it.
rm -f /etc/cron.daily/swarmai-backup /tmp/swarm-backup-*.tar.gz

# A Hive provisioned with /tmp on tmpfs gets it on disk from its next boot (user_data.py).
{TMP_ON_DISK_SH}

# Blocking restart: it returns once the new process passed the unit's /health check (or its
# start failed), so what follows sees the new process (UPDATE_START_WAIT_S).
UPDATE_RESTARTED=1
echo "Restarting swarmai-hive..."
if timeout {UPDATE_START_WAIT_S} systemctl restart swarmai-hive && systemctl is-active --quiet swarmai-hive; then
  echo "swarmai-hive active"
else
  echo "ERROR: swarmai-hive did not start (restart failed or took over {UPDATE_START_WAIT_S}s)"
  systemctl status swarmai-hive --no-pager || true
  rollback_update
  exit 1
fi

# Post-restart version verification — catches silent deploy failures
ACTUAL_V=$(curl -sf http://127.0.0.1:18321/health 2>/dev/null | python3 -c "import sys,json; print(json.load(sys.stdin).get('version',''))" 2>/dev/null || echo "")
if [ -n "$ACTUAL_V" ] && [ "$ACTUAL_V" != "{version}" ]; then
  echo "ERROR: Expected v{version} but health reports v$ACTUAL_V — rolling back"
  rollback_update
  exit 1
fi

# Success — nothing to roll back any more; remove backup and temp files
UPDATE_ARMED=0
trap - ERR EXIT
if [ -n "$UPDATE_UNIT_PREV" ]; then rm -f "$UPDATE_UNIT_PREV"; fi
rm -rf /opt/swarmai.bak /tmp/hive-new /tmp/hive-update.tar.gz
echo "=== Update to v{version} verified ==="
"""

            def _run_command():
                ssm = session.client("ssm", region_name=region)
                _command_sent[0] = True
                resp = ssm.send_command(
                    InstanceIds=[ec2_id],
                    DocumentName="AWS-RunShellScript",
                    Parameters={"commands": [update_script]},
                    TimeoutSeconds=300,
                    Comment=f"SwarmAI Hive update to v{version}",
                )
                command_id = resp["Command"]["CommandId"]

                import time as _time
                for _ in range(UPDATE_WAIT_POLLS):
                    result = ssm.get_command_invocation(
                        CommandId=command_id, InstanceId=ec2_id
                    )
                    status = result["Status"]
                    if status in ("Success", "Failed", "Cancelled", "TimedOut"):
                        return status, result.get("StandardOutputContent", "")
                    _time.sleep(UPDATE_WAIT_INTERVAL_S)
                return "TimedOut", ""

            status, output = await asyncio.to_thread(_run_command)
            if status == "Success":
                healthy = await self._wait_healthy_via_ssm(
                    session, ec2_id, region, timeout=60
                )
                if healthy:
                    # A Hive made before the origin secret gets it now (§3.C1). Its failure
                    # leaves the Hive on the new version and is retried by the next update.
                    origin_note = None
                    if instance.get("cloudfront_dist_id") and not instance.get("origin_secret"):
                        # The Hive is on the new version now, whatever the next step does.
                        await self._update_instance(instance_id, version=version)
                        try:
                            await self._lock_origin(instance_id, instance, session)
                        except Exception as e:  # noqa: BLE001 — recorded on the card below
                            reason = str(e) if isinstance(e, OriginLockError) else type(e).__name__
                            origin_note = (f"Updated to v{version}, but limiting the origin to "
                                           f"its CloudFront distribution failed ({reason}); "
                                           f"the next update tries it again.")
                    # A Hive the update just gave the access list moves to one key per
                    # person (hive/access.migrate) while the update still holds it. Its
                    # failure leaves the Host on the shared password, which the Hive still
                    # accepts, and is retried by the next update.
                    access_note = None
                    if ("Access list: off" in (output or "")
                            and instance.get("auth_user") == "admin"):
                        access_note = (f"Updated to v{version}, but this Hive's Caddyfile is not "
                                       f"one the update can move to one key per person; it keeps "
                                       f"its shared password. Replace the Hive to get it.")
                    if "Access list: on" in (output or ""):
                        from hive import access as hive_access
                        try:
                            await hive_access.migrate(self, instance_id)
                        except Exception as e:  # noqa: BLE001 — recorded on the card below
                            reason = str(e) if isinstance(e, hive_access.AccessError) else type(e).__name__
                            access_note = (f"Updated to v{version}, but moving it to one key per "
                                           f"person failed ({reason}); the next update tries "
                                           f"it again.")
                    note = origin_note or access_note
                    # the update's Node 22 step only warns (_UPDATE_NODE22_SH): said on the
                    # card, which nothing else reads that output for. SSM returns only the
                    # first 24,000 characters of it, so a far longer output loses the warning
                    # (the steps before it print little).
                    node_note = None
                    if NODE22_WARN in (output or ""):
                        node_note = (f"Updated to v{version}, but Node 22 could not be installed "
                                     f"on it (the update's output says why); it keeps its older Node "
                                     f"until a later update installs it.")
                        logger.warning("Hive %s: %s", instance["name"], node_note)
                    await self._update_instance(
                        instance_id, version=version, status="running",
                        error_message=note or " ".join(n for n in (build_note, node_note) if n) or None)
                    _update_succeeded = True
                    logger.info("Hive %s updated to v%s (health verified)", instance["name"], version)
                    if note:
                        logger.warning("Hive %s: %s", instance["name"], note)
                        raise RuntimeError(note)
                else:
                    await self._update_instance(
                        instance_id, status="running",
                        error_message=f"Update deployed but health check failed after 60s",
                    )
                    _update_succeeded = True
                    raise RuntimeError(
                        f"Hive {instance['name']} update to v{version}: SSM succeeded but service unreachable"
                    )
            else:
                await self._update_instance(
                    instance_id, status="running",
                    error_message=f"Update failed: {status}. {_script_error(output)}",
                )
                _update_succeeded = True
                raise RuntimeError(f"SSM update failed: {status}")
        except BaseException as e:
            if not _update_succeeded:
                try:
                    where = (f"the update command was sent, so the Hive may be on v{version} "
                             f"or its previous version" if _command_sent[0]
                             else "the Hive was not changed and still runs its previous version")
                    await self._update_instance(
                        instance_id, status="running",
                        error_message=f"Update to v{version} failed; {where}. "
                                      f"{type(e).__name__}: {str(e)[:300]}",
                    )
                except Exception:
                    logger.error("Failed to reset status after update error for %s", instance_id)
            raise

    # ── Caddy config management (G5) ─────────────────────────────

    async def update_caddyfile(
        self, instance_id: str, new_routes: list[dict] | None = None
    ) -> None:
        """Update Caddy config on a running Hive via SSM (G5).

        Adds new route handles to the Caddyfile. Each route dict:
          {"path": "/api/new/endpoint", "flush": True, "timeout": 120}

        Uses Python on the instance for safe file manipulation.
        Validates via `caddy validate` and rolls back on failure.
        """
        instance = await self._get_instance(instance_id)
        account = await self._get_account(instance["account_ref"])
        session = await self._session(account, instance["region"], "manage")
        ec2_id = instance.get("ec2_instance_id")
        region = instance["region"]

        if not ec2_id:
            raise ValueError("No EC2 instance ID")

        # Build route insertion snippet
        route_lines = []
        _SAFE_PATH = re.compile(r'^/[a-zA-Z0-9/_\-.*]+$')
        for route in (new_routes or []):
            path = route["path"]
            if not _SAFE_PATH.match(path):
                raise ValueError(f"Invalid route path: {path!r} — must be /alphanumeric")
            if len(path) > 200:
                raise ValueError(f"Route path too long: {len(path)} chars (max 200)")
            if route.get("flush"):
                timeout = route.get("timeout", 120)
                route_lines.append(
                    f'    handle {path} {{\n'
                    f'        reverse_proxy 127.0.0.1:18321 {{\n'
                    f'            flush_interval -1\n'
                    f'            transport http {{\n'
                    f'                read_timeout {timeout}s\n'
                    f'            }}\n'
                    f'        }}\n'
                    f'    }}'
                )
            else:
                route_lines.append(
                    f'    handle {path} {{\n'
                    f'        reverse_proxy 127.0.0.1:18321\n'
                    f'    }}'
                )

        import base64
        routes_b64 = base64.b64encode('\n'.join(route_lines).encode()).decode()

        update_script = f"""#!/bin/bash
set -euo pipefail
{UPDATE_LOCK_SH}
CADDYFILE="/etc/caddy/Caddyfile"
cp "$CADDYFILE" "$CADDYFILE.bak"
ROUTES=$(echo '{routes_b64}' | base64 -d)
python3 -c "
import sys
routes = sys.argv[1]
with open('/etc/caddy/Caddyfile') as f:
    content = f.read()
# Insert new routes before the generic /api/* catch-all
marker = '    # CUSTOM_ROUTES_ABOVE — do not remove this marker'
generic_api = '    handle /api/* {{'
# P1-12: Use dedicated marker if present, fall back to handle /api/* catch-all
target = marker if marker in content else generic_api
if target in content:
    content = content.replace(target, routes + '\\n' + target, 1)
    with open('/etc/caddy/Caddyfile', 'w') as f:
        f.write(content)
    print('Routes inserted')
else:
    print('WARNING: catch-all marker not found, routes not inserted', file=sys.stderr)
" "$ROUTES"
if caddy validate --config "$CADDYFILE" --adapter caddyfile >/dev/null 2>&1; then
  systemctl restart caddy
  rm -f "$CADDYFILE.bak"
  echo "Caddyfile updated"
else
  mv "$CADDYFILE.bak" "$CADDYFILE"
  echo "ERROR: validation failed, rolled back" >&2
  exit 1
fi
"""

        def _run():
            ssm = session.client("ssm", region_name=region)
            resp = ssm.send_command(
                InstanceIds=[ec2_id],
                DocumentName="AWS-RunShellScript",
                Parameters={"commands": [update_script]},
                TimeoutSeconds=30,
                Comment="SwarmAI Hive Caddyfile update",
            )
            command_id = resp["Command"]["CommandId"]
            for _ in range(12):
                result = ssm.get_command_invocation(
                    CommandId=command_id, InstanceId=ec2_id
                )
                if result["Status"] in ("Success", "Failed", "Cancelled", "TimedOut"):
                    return result["Status"], result.get("StandardOutputContent", "")
                time.sleep(5)
            return "TimedOut", ""

        status, output = await asyncio.to_thread(_run)
        if status != "Success":
            raise RuntimeError(f"Caddyfile update failed: {status}. {output[:200]}")
        logger.info("Hive %s Caddyfile updated", instance["name"])

    # ── Origin secret on an existing Hive (§3.C1) ───────────────────

    @staticmethod
    def _run_ssm_script(session, region: str, ec2_id: str, script: str,
                        comment: str) -> tuple[str, str]:
        """Send one shell script over SSM and wait for its end (sync: run it in a thread).
        Returns (status, stdout + stderr)."""
        ssm = session.client("ssm", region_name=region)
        resp = ssm.send_command(
            InstanceIds=[ec2_id],
            DocumentName="AWS-RunShellScript",
            Parameters={"commands": [script]},
            TimeoutSeconds=120,
            Comment=comment,
        )
        command_id = resp["Command"]["CommandId"]
        for _ in range(30):  # 30 x 5 s: the script's own checks take at most ~20 s
            result = ssm.get_command_invocation(CommandId=command_id, InstanceId=ec2_id)
            if result["Status"] in ("Success", "Failed", "Cancelled", "TimedOut"):
                out = (result.get("StandardOutputContent", "") + "\n"
                       + result.get("StandardErrorContent", "")).strip()
                return result["Status"], out
            time.sleep(5)
        return "TimedOut", ""

    async def _lock_origin(self, instance_id: str, instance: dict, session) -> None:
        """Give an existing Hive its origin secret without ever locking it out:

        1. the distribution gets the X-Swarm-Origin header (get_distribution, then
           update_distribution with IfMatch). Caddy does not look at it yet, so this
           changes nothing for the Hive;
        2. wait until the distribution is Deployed, so every edge sends the header;
        3. only then the SSM edit adds the 403 rule to the Caddyfile (validate, restart,
           previous file back on any failure);
        4. the secret is stored with the instance record.

        When a step fails the header stays on the distribution (harmless) and no secret is
        stored, so the next update runs this again and reuses the value the distribution
        already sends. Raises OriginLockError (or a boto/SSM error) on failure."""
        from hive.user_data import valid_origin_secret
        dist_id = instance["cloudfront_dist_id"]
        ec2_id = instance.get("ec2_instance_id")
        if not ec2_id:
            raise OriginLockError("the Hive has no EC2 instance")
        cf = session.client("cloudfront")

        def _put_header() -> str:
            dist = cf.get_distribution(Id=dist_id)
            config = dist["Distribution"]["DistributionConfig"]
            current = _origin_header_value(config)
            secret = current if valid_origin_secret(current) else secrets.token_urlsafe(32)
            if current != secret:
                _set_origin_header(config, secret)
                cf.update_distribution(Id=dist_id, DistributionConfig=config,
                                       IfMatch=dist["ETag"])
            return secret

        secret = await asyncio.to_thread(_put_header)

        if not await self._wait_cloudfront_deployed(session, dist_id, timeout=1200):
            raise OriginLockError("the distribution was not Deployed within 20 minutes; "
                                  "the Caddyfile was not changed")
        status, output = await asyncio.to_thread(
            self._run_ssm_script, session, instance["region"], ec2_id,
            _origin_guard_script("apply", secret), "SwarmAI Hive origin guard: apply")
        if status != "Success":
            raise OriginLockError(f"the Caddyfile edit ended {status}: {output[-200:]}")
        await self._update_instance(instance_id, origin_secret=secret)
        logger.info("Hive %s: origin limited to its CloudFront distribution", instance["name"])

    async def remove_origin_secret(self, instance_id: str, claimed: bool = False) -> None:
        """Roll the origin secret back, in the order that never locks the Hive out: first
        the Caddyfile loses its 403 rule and Caddy restarts (previous file back on any
        failure, and then the distribution is not touched); then the header leaves the
        distribution. The stored secret is cleared between the two, so a Hive whose
        distribution step failed is still offered the lock again. The next update adds
        the secret back (a fresh one or the one the distribution still sends): roll back
        to stop a broken release, not to turn the lock off for good.

        It holds the same running → updating gate as update (claim_update), so it never
        interleaves with an update's own origin step, and ends 'running' in every case,
        with the reason when it failed. An operator path: no route calls it."""
        if not claimed:
            await self.claim_update(instance_id)
        try:
            await self._remove_origin_secret(instance_id)
        except BaseException as e:
            reason = str(e) if isinstance(e, OriginLockError) else type(e).__name__
            try:
                await self._update_instance(
                    instance_id, status="running",
                    error_message=f"Removing the origin secret failed ({reason}).")
            except Exception:  # noqa: BLE001
                logger.error("Failed to reset status after origin rollback error for %s",
                             instance_id)
            raise
        await self._update_instance(instance_id, status="running", error_message=None)

    async def rotate_origin_secret(self, instance_id: str, claimed: bool = False) -> None:
        """Replace a Hive's origin secret with a fresh one, so a copy that leaked (a log, a
        backup) no longer opens its origin. It is the two existing paths in a row, each in
        the order that never locks the Hive out: _remove_origin_secret (Caddy rule out,
        then the header off the distribution), then _lock_origin (with no header left it
        makes a new value: the header, the distribution Deployed, then the Caddy rule). Between
        the two the origin is guarded by its security group (CloudFront only) and basic
        auth, not by a secret, for as long as the distribution takes to deploy.

        The old values are the one stored AND the one the distribution sends (read first):
        a Host restored from a backup stores none, and a rotation that failed halfway may
        have cleared the stored one while the distribution still sends it. The guard is
        removed when either is set: otherwise _lock_origin would re-lock with the value still
        sent (the leaked one), and the rotation succeeds only when the new stored value is
        neither. A Hive that never had a secret is simply locked with one.

        It holds the running → updating gate (claim_update) throughout and ends 'running',
        with error_message cleared, or with what state it left the Hive in; the error is
        raised. What a failure does depends on what is known about the guard: the removal
        failed and put the Caddyfile back (OriginGuardIntact): nothing to do, the old secret
        stays; the guard came off (the stored secret is cleared only then) and a later step
        failed: it locks the origin again once, now, with the value the distribution sends
        (possibly the old one); the removal ended any other way (a timeout, a polling error,
        a cancellation: its script may still be running, and a relock now could overlap it):
        the stored secret is cleared, so the next update's origin step locks the origin again
        (provisioner.update runs it whenever no secret is stored)."""
        if not claimed:
            await self.claim_update(instance_id)
        old: set = set()
        session = None
        instance: dict = {}
        # the removal started / its Caddy step reported Success (a stored secret of None does
        # not tell: a Host restored from a backup stores none before anything was removed)
        remove_started = False
        rule_off = {"done": False}
        try:
            instance = await self._get_instance(instance_id)
            dist_id = instance.get("cloudfront_dist_id")
            if not dist_id:
                raise OriginLockError("the Hive has no CloudFront distribution")
            account = await self._get_account(instance["account_ref"])
            session = await self._session(account, instance["region"], "manage")
            cf = session.client("cloudfront")

            def _sent() -> Optional[str]:
                return _origin_header_value(cf.get_distribution(Id=dist_id)["Distribution"]
                                            ["DistributionConfig"])
            old = {v for v in (instance.get("origin_secret"), await asyncio.to_thread(_sent)) if v}
            if old:
                remove_started = True
                await self._remove_origin_secret(
                    instance_id, on_rule_off=lambda: rule_off.update(done=True))
                instance = await self._get_instance(instance_id)
            await self._lock_origin(instance_id, instance, session)
            after = (await self._get_instance(instance_id)).get("origin_secret")
            if not after or after in old:
                raise OriginLockError("the stored secret did not change")
        except BaseException as e:
            reason = str(e) if isinstance(e, OriginLockError) else type(e).__name__
            note = "the Hive keeps its old secret; rotate again"
            try:
                stored = (await self._get_instance(instance_id)).get("origin_secret")
                removed = rule_off["done"]
                if remove_started and not removed and not isinstance(e, OriginGuardIntact):
                    # unknown: no relock now; the next update locks the origin again
                    if stored:
                        await self._update_instance(instance_id, origin_secret=None)
                    note = ("removing the guard did not report back, so the origin may have no "
                            "secret check until the next update locks it again; rotate again")
                elif removed and not stored:
                    # the guard came off and no script is left running: lock it again now
                    try:
                        await self._lock_origin(instance_id, await self._get_instance(instance_id), session)
                        note = ("the origin is locked again with the value its distribution sends "
                                "now, which may still be the old one; rotate again")
                    except Exception:  # noqa: BLE001 — the note says the guard is off
                        note = ("the origin has no secret check until the next update or a "
                                "rotation succeeds; rotate again")
                await self._update_instance(
                    instance_id, status="running",
                    error_message=f"Rotating the origin secret failed ({reason}); {note}.")
            except Exception:  # noqa: BLE001
                logger.error("Failed to reset status after origin rotation error for %s",
                             instance_id)
            raise
        await self._update_instance(instance_id, status="running", error_message=None)
        logger.info("Hive %s: origin secret rotated", instance.get("name"))

    async def _remove_origin_secret(self, instance_id: str, on_rule_off=None) -> None:
        """Caddy rule out (SSM), the stored secret cleared, then the header off the
        distribution. ``on_rule_off`` is called once the rule is out and the secret cleared:
        a failure after it (the header step) leaves no script running on the Hive."""
        instance = await self._get_instance(instance_id)
        account = await self._get_account(instance["account_ref"])
        session = await self._session(account, instance["region"], "manage")
        ec2_id = instance.get("ec2_instance_id")
        if not ec2_id:
            raise ValueError("No EC2 instance ID")

        status, output = await asyncio.to_thread(
            self._run_ssm_script, session, instance["region"], ec2_id,
            _origin_guard_script("remove", None), "SwarmAI Hive origin guard: remove")
        if status != "Success":
            error = OriginGuardIntact if status == "Failed" else OriginLockError
            raise error(f"removing the Caddy rule ended {status}: {output[-200:]}; "
                        f"the distribution was not changed")
        await self._update_instance(instance_id, origin_secret=None)
        if on_rule_off is not None:
            on_rule_off()

        dist_id = instance.get("cloudfront_dist_id")
        if dist_id:
            def _drop_header() -> None:
                cf = session.client("cloudfront")
                dist = cf.get_distribution(Id=dist_id)
                config = dist["Distribution"]["DistributionConfig"]
                if _origin_header_value(config) is not None:
                    _set_origin_header(config, None)
                    cf.update_distribution(Id=dist_id, DistributionConfig=config,
                                           IfMatch=dist["ETag"])
            await asyncio.to_thread(_drop_header)
        logger.info("Hive %s: origin secret removed", instance["name"])

    # ── Cleanup ────────────────────────────────────────────────────

    @staticmethod
    def _ec2_present(session, region: str, ec2_id: str) -> bool:
        """Whether EC2 instance *ec2_id* still exists (blocking; run in a thread). Gone only
        on NotFound or an explicit terminated / shutting-down state: any lookup failure or
        empty answer counts as present, so a caller protects the data instead of assuming
        there is none."""
        ec2 = session.client("ec2", region_name=region)
        try:
            res = ec2.describe_instances(InstanceIds=[ec2_id])
        except Exception as e:
            if "InvalidInstanceID.NotFound" in str(e):
                return False
            logger.warning("Instance %s: lookup failed (%s); treating it as present", ec2_id, e)
            return True
        states = [i["State"]["Name"] for r in res.get("Reservations", []) for i in r.get("Instances", [])]
        if not states:
            return True
        return any(s not in ("terminated", "shutting-down") for s in states)

    async def instance_exists(self, instance_id: str) -> bool:
        """Whether the Hive's EC2 instance still exists (its disks hold the Hive's data)."""
        instance = await self._get_instance(instance_id)
        ec2_id = instance.get("ec2_instance_id")
        if not ec2_id:
            return False
        account = await self._get_account(instance["account_ref"])
        session = await self._session(account, instance["region"], "read")
        return await asyncio.to_thread(self._ec2_present, session, instance["region"], ec2_id)

    async def _forget_terminated_instance(self, session, region: str, instance_id: str,
                                          ec2_id: Optional[str]) -> None:
        """After a failed deploy cleaned up, drop the instance id once EC2 confirms the
        instance is gone, so the card does not offer Start (or warn about data) for it."""
        if ec2_id and not await asyncio.to_thread(self._ec2_present, session, region, ec2_id):
            await self._update_instance(instance_id, ec2_instance_id=None, ec2_public_ip=None)

    async def snapshot_volumes(self, instance_id: str, purpose: str) -> list[str]:
        """Snapshot every EBS volume of the Hive's instance and wait until each snapshot
        is complete, so the volumes can be deleted afterwards. Raises when any snapshot
        cannot be made or does not complete: the caller then deletes nothing."""
        instance = await self._get_instance(instance_id)
        account = await self._get_account(instance["account_ref"])
        session = await self._session(account, instance["region"], "cleanup")
        ec2_id = instance.get("ec2_instance_id")
        name = instance["name"]
        if not ec2_id:
            return []

        def _snap() -> list[str]:
            ec2 = session.client("ec2", region_name=instance["region"])
            res = ec2.describe_instances(InstanceIds=[ec2_id])
            volumes = [m["Ebs"]["VolumeId"]
                       for r in res.get("Reservations", []) for i in r.get("Instances", [])
                       for m in i.get("BlockDeviceMappings", []) if m.get("Ebs", {}).get("VolumeId")]
            if not volumes:
                raise RuntimeError(f"no EBS volume found on {ec2_id}")
            stamp = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
            ids = []
            for vol in volumes:
                snap = ec2.create_snapshot(
                    VolumeId=vol,
                    Description=f"SwarmAI Hive {name}: {purpose} ({stamp})",
                    TagSpecifications=[{"ResourceType": "snapshot", "Tags": [
                        {"Key": "Name", "Value": f"SwarmAI-Hive-{name} {purpose} {stamp}"},
                        {"Key": "HiveName", "Value": name},
                        MANAGED_TAG,
                    ]}],
                )
                ids.append(snap["SnapshotId"])
            ec2.get_waiter("snapshot_completed").wait(
                SnapshotIds=ids, WaiterConfig={"Delay": 15, "MaxAttempts": 160})  # up to 40 min
            return ids

        snapshots = await asyncio.to_thread(_snap)
        logger.info("Hive %s: saved %s as %s", name, purpose, snapshots)
        return snapshots

    async def cleanup(self, instance_id: str) -> None:
        """Delete all AWS resources for a Hive instance."""
        instance = await self._get_instance(instance_id)
        account = await self._get_account(instance["account_ref"])
        session = await self._session(account, instance["region"], "cleanup")
        region = instance["region"]

        await self._update_instance(instance_id, status="deleting")

        resources = {
            "ec2_instance": instance.get("ec2_instance_id"),
            "cloudfront": instance.get("cloudfront_dist_id"),
            "elastic_ip": instance.get("elastic_ip_alloc_id"),
            "security_group": instance.get("security_group_id"),
            "iam_role": instance.get("iam_role_name"),
            "instance_profile": instance.get("iam_role_name"),  # same name
        }

        await self._cleanup_resources(session, region, resources)
        # H5: Set terminal status so retry path doesn't find instance stuck in 'deleting'
        await self._update_instance(instance_id, status="deleted")

    async def _cleanup_resources(
        self, session, region: str, resources: dict[str, Optional[str]]
    ) -> None:
        """Clean up AWS resources in correct dependency order."""

        def _do_cleanup():
            ec2 = session.client("ec2", region_name=region)
            iam = session.client("iam")
            cf = session.client("cloudfront")

            # 1. Terminate EC2
            ec2_id = resources.get("ec2_instance")
            if ec2_id:
                try:
                    ec2.terminate_instances(InstanceIds=[ec2_id])
                    ec2.get_waiter("instance_terminated").wait(
                        InstanceIds=[ec2_id],
                        WaiterConfig={"Delay": 10, "MaxAttempts": 30},
                    )
                    logger.info("Terminated EC2: %s", ec2_id)
                except Exception as e:
                    logger.warning("Failed to terminate EC2 %s: %s", ec2_id, e)

            # 2. Disable + delete CloudFront
            cf_id = resources.get("cloudfront")
            if cf_id:
                try:
                    dist = cf.get_distribution(Id=cf_id)
                    etag = dist["ETag"]
                    config = dist["Distribution"]["DistributionConfig"]
                    if config["Enabled"]:
                        config["Enabled"] = False
                        cf.update_distribution(
                            Id=cf_id, DistributionConfig=config, IfMatch=etag
                        )
                        logger.info("Disabled CloudFront %s, waiting to settle...", cf_id)
                        import time as _time
                        # Poll until disabled (up to 10 min), then delete
                        for _poll in range(20):
                            _time.sleep(30)
                            try:
                                _d = cf.get_distribution(Id=cf_id)
                                if _d["Distribution"]["Status"] == "Deployed":
                                    break
                            except Exception:
                                break
                    # Attempt delete
                    dist = cf.get_distribution(Id=cf_id)
                    cf.delete_distribution(Id=cf_id, IfMatch=dist["ETag"])
                    logger.info("Deleted CloudFront: %s", cf_id)
                except Exception as e:
                    logger.warning(
                        "CloudFront %s cleanup partial (may need manual): %s", cf_id, e
                    )

            # 3. Release Elastic IP
            alloc_id = resources.get("elastic_ip")
            if alloc_id:
                try:
                    ec2.release_address(AllocationId=alloc_id)
                    logger.info("Released EIP: %s", alloc_id)
                except Exception as e:
                    logger.warning("Failed to release EIP %s: %s", alloc_id, e)

            # 4. Delete Security Group
            sg_id = resources.get("security_group")
            if sg_id:
                try:
                    ec2.delete_security_group(GroupId=sg_id)
                    logger.info("Deleted SG: %s", sg_id)
                except Exception as e:
                    logger.warning("Failed to delete SG %s: %s", sg_id, e)

            # 4b. The Hive subnet and its BPA exclusion, once no Hive uses them
            # (hive/bpa_subnet.py; never raises)
            # (also after a deploy that failed before EC2: its subnet may already exist)
            with bpa_subnet.region_lock(region):
                bpa_subnet.release_unused_hive_subnets(ec2, region)

            # 5. Delete IAM (instance profile first, then role)
            profile_name = resources.get("instance_profile")
            role_name = resources.get("iam_role")

            if profile_name:
                try:
                    if role_name:
                        iam.remove_role_from_instance_profile(
                            InstanceProfileName=profile_name, RoleName=role_name
                        )
                    iam.delete_instance_profile(InstanceProfileName=profile_name)
                    logger.info("Deleted instance profile: %s", profile_name)
                except Exception as e:
                    logger.warning("Failed to delete instance profile %s: %s", profile_name, e)

            if role_name:
                try:
                    # Detach managed policies
                    policies = iam.list_attached_role_policies(RoleName=role_name)
                    for p in policies.get("AttachedPolicies", []):
                        iam.detach_role_policy(
                            RoleName=role_name, PolicyArn=p["PolicyArn"]
                        )
                    # Delete inline policies
                    inline = iam.list_role_policies(RoleName=role_name)
                    for pname in inline.get("PolicyNames", []):
                        iam.delete_role_policy(RoleName=role_name, PolicyName=pname)
                    iam.delete_role(RoleName=role_name)
                    logger.info("Deleted IAM role: %s", role_name)
                except Exception as e:
                    logger.warning("Failed to delete IAM role %s: %s", role_name, e)

        await asyncio.to_thread(_do_cleanup)
