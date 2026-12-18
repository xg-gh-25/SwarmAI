"""Elastic Workers: the account's AgentCore Runtime (design
docs/design/2026-11-20-swarm-out-multi-carrier.md §6.8, requirements R6.1-R6.3).

One runtime per account. Turning it on (``ElasticHive.enable``) makes, in the account and
region the Host manages:

- the S3 bridge bucket, public access blocked (the one ``hive/provisioner`` uses, by
  ``hive/bucket_name``'s rule; reused when it exists);
- the execution role ``SwarmAI-ElasticHive-<region>``: trusted only by
  ``bedrock-agentcore.amazonaws.com`` for this account's runtimes in this region
  (``aws:SourceAccount`` and ``aws:SourceArn`` conditions), its policy
  ``core.carriers.agentcore.execution_role_policy`` (reused and refreshed when it exists);
- the runtime ``swarmai_elastic_hive`` (``runtime_spec``: platform V2, network PUBLIC,
  protocol HTTP, ports 8080 and 8081, idle timeout 900 s, lifetime 28800 s, and
  ``resourceConfigurations`` ``minimumMemoryInMiB: 8192``: 2 vCPU / 8 GB baseline, 8 vCPU /
  32 GB peak, 32 GB disk), its image the configured repository at the tag of this Host's
  build (``_host_version``: ``<version>-b<build id>``, core/build_identity;
  ``image_location``). A runtime of that name already in the account that SwarmAI made
  (tagged ``swarmai:managed``) is updated to the same spec instead of created twice only when
  it is this Host's (``HOST_TAG`` names this Host's id: its row was lost) or, on the person's
  own turn-on only, no Host's (one made before that tag, then tagged as this Host's); one
  another SwarmAI Host owns is refused
  before the shared role is touched, and is never retagged, updated or deleted
  (docs/design/2026-12-15-elastic-runtime-host-owner.md). One SwarmAI did not make is refused,
  as is a role of the role's name that SwarmAI did not make for this or that carries other
  policies.

The ``hive_instances`` row (``carrier='agentcore'``, ``runtime_arn``, name ``elastic``) is
what ``core.carriers.agentcore`` offers from. It is written before the AWS steps, so a
runtime created by an enable that later failed is still known and ``disable`` deletes it;
the carrier offers a row only once it has a runtime ARN and is not changing, and asks AWS
whether that runtime is READY at this Host's build every time. A transient status left by
a SwarmAI that quit is settled from the runtime's live state (``ElasticHive.status``). The row never takes an EC2 status (``running``,
``stopped``, ``updating``, ``deleting``, ``error``): EC2 offers, idle stop, the interrupted-claim release (hive/claims)
and the EC2 routes act on those, so the elastic row keeps its own (``STATUSES``). It does not
count toward MAX_HIVES (``hive.accounts.COUNTED_SQL``).

The standby round reads each row's runtime (``_seen``): a READY row whose runtime is gone
from AWS is failed and turned on again, never reported ready; one whose runtime another Host
owns is failed with why; a runtime of no Host's that the row uses is tagged as this Host's.

``update(version)`` sends the whole ``runtime_spec`` again, ``resourceConfigurations``
included: an UpdateAgentRuntime without it falls back to the default size (2 vCPU, 8 GB,
10 GB disk) without an error. ``disable`` deletes the runtime and the row; the bucket stays
(it holds the runs' results and the EC2 Hives' packages) and so does the role (reused by the
next enable).

**Where the image comes from** (``image_location``): ``RELEASED_IMAGE``, the public ECR
repository the release pushes to (``.github/workflows/release.yml`` ``agentcore-image``:
``<repo>:<version>`` and ``<repo>:<version>-b<build id>``, its ``AGENTCORE_IMAGE_REPO``), unless the config key
``hive_agentcore_image`` names another repository (no tag) — a build of one's own. When the
released repository has no image of this Host's build (a Host built from a source checkout),
the standby round has the Host make one (``_own_image``, hive/host_artifacts.image): built by
CodeBuild in the account from Settings (the Host uploads the Hive package of its build and
follows the build, it runs no container build itself) and pushed to the private repository
``swarmai-hive`` of that account, which the setting is then
pointed at (``MANAGED_IMAGE_SETTING`` records that SwarmAI set it, so a later released Host
goes back to the released image once it holds that build). A setting that names a repository
the person chose is used as it is: nothing is built into it. A Host that cannot make the image
(no package of its build, a permission the account lacks, an ECR or CodeBuild refusal, a failed
build, a China region) takes the released image of
its version when the release published one (a setting SwarmAI made goes back to it), else keeps
the image the runtime has, and says why once, on the row. And
CreateAgentRuntime's ``containerUri`` accepts ``public.ecr.aws/...`` as well as
``<account>.dkr.ecr.<region>.amazonaws.com/...`` (the ``RuntimeContainerUri`` pattern of the
API model, botocore 1.44): a public image is used as it is, and the role gets no ECR
permission; a private one must be this account's, in this region, and the role may pull
exactly that repository. Anything else is refused before anything is created.

**An account that cannot be reached is not a failure** (``_unreachable``: no session,
credentials that cannot be had, an endpoint or registry that does not answer). A round that
cannot look the image up changes nothing, and an update or turn-off that meets it before
UpdateAgentRuntime / DeleteAgentRuntime is sent puts the row back to the status it had, saying
why (``ElasticUnreachable``): the runtime was never asked to change, and no repair is spent.

Every boto3 call runs off the event loop (``asyncio.to_thread``; the panel's live state,
``ElasticHive.status``, on the elastic_probe pool with a kept session); ARNs are built with
string formatting only.
"""
from __future__ import annotations

import asyncio
import functools
import json
import logging
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import aiosqlite

from core import owner_id
from core.carriers import agentcore as ac
from core.carriers.base import AGENTCORE

logger = logging.getLogger(__name__)

#: the config key naming another Elastic Workers image repository (no tag) than the released one
IMAGE_SETTING = "hive_agentcore_image"
#: the repository SwarmAI itself pointed IMAGE_SETTING at (its own private one, ``_own_image``);
#: any other value of IMAGE_SETTING is the person's
MANAGED_IMAGE_SETTING = "hive_agentcore_image_managed"
#: where the release pushes Elastic Workers image, ``<repo>:<version>`` (release.yml
#: ``AGENTCORE_IMAGE_REPO``): what every install uses unless IMAGE_SETTING names another
RELEASED_IMAGE = "public.ecr.aws/q4o1o9d0/swarmai-hive"
#: the runtime's name in the account (AgentRuntimeName: [a-zA-Z][a-zA-Z0-9_]{0,47})
RUNTIME_NAME = "swarmai_elastic_hive"
#: the hive_instances name of Elastic Workers (how a person or agent names it); another
#: account's (legacy mode, several accounts) is ``elastic-<account id>``
ELASTIC_NAME = "elastic"
ROLE_PREFIX = "SwarmAI-ElasticHive-"
ROLE_POLICY_NAME = "SwarmAI-ElasticHive"
PLATFORM_VERSION = "V2"
NETWORK_MODE = "PUBLIC"
SERVER_PROTOCOL = "HTTP"
PORTS = (8080, ac.BACKEND_PORT)
IDLE_TIMEOUT_S = ac.IDLE_TIMEOUT_S
MAX_LIFETIME_S = ac.MAX_RUN_S
#: the product size (design Q3): 2 vCPU / 8 GB baseline, 8 vCPU / 32 GB peak, 32 GB disk
MEMORY_MIB = 8192
SIZE = {"vcpu_base": 2, "memory_gib_base": 8, "vcpu_peak": 8, "memory_gib_peak": 32, "disk_gib": 32}
#: what CreateAgentRuntime / UpdateAgentRuntime must know for the size to hold
SDK_FIELDS = ("platformVersion", "allowedPorts", "resourceConfigurations")

ENABLING, READY, UPGRADING, DISABLING, FAILED = "enabling", "ready", "upgrading", "disabling", "failed"
STATUSES = (ENABLING, READY, UPGRADING, DISABLING, FAILED)
TRANSIENT = (ENABLING, UPGRADING, DISABLING)   # the carrier skips these (ac.CHANGING_ROW_STATUSES)

#: the spike measured about 6 minutes to READY after a create, 3.5 after an update
CREATE_WAIT_S = 20 * 60
UPDATE_WAIT_S = 15 * 60
DELETE_WAIT_S = 10 * 60
POLL_S = 10.0
#: a role just created, or just given a new policy, is not usable everywhere yet (IAM is eventually consistent)
ROLE_RETRIES = 6
ROLE_RETRY_S = 10.0
LIST_PAGES_MAX = 20

PUBLIC_REGISTRY = "public.ecr.aws"
_PRIVATE_RE = re.compile(r"^(\d{12})\.dkr\.ecr\.([a-z0-9-]+)\.amazonaws\.com(\.cn)?/(.+)$")
_VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:[.-][A-Za-z0-9]+)*$")

#: elastic rows a task in this process is working on (a transient status nobody holds is
#: settled from the runtime's live state by ``status``)
_WORKING: set[str] = set()


def _abandoned(row: dict) -> bool:
    """Whether *row* is in a transient status that no live task holds: this process's claim
    with no task of it running any more, or another process's (``claim_owner``, a
    core/owner_id token) whose owner is gone, or one from before owners were recorded. A
    claim of another live process (a second backend on this data dir, the one before a
    restart during the overlap) is held: settling it would undo a change still running."""
    if row.get("status") not in TRANSIENT:
        return False
    owner = row.get("claim_owner")
    if owner == owner_id.token():
        return row["id"] not in _WORKING
    return owner_id.alive(owner) is not True
#: (account id, region) -> the refusal the last permission check of it gave
#: (``_permission_gap``): what ``status`` shows without asking AWS again. Checked again
#: by every turn-on, so the standby round clears it once the permission is granted.
_PERMISSION_GAP: dict[tuple[str, str], str] = {}


class ElasticRefused(Exception):
    """Elastic Workers cannot be turned on, updated or off now; nothing was changed."""


class ElasticOwnedElsewhere(ElasticRefused):
    """The account's Elastic Workers runtime belongs to another SwarmAI Host (its ``HOST_TAG``
    names another Host's id): this Host neither takes it over, changes nor deletes it."""


class ElasticLegacyRuntime(ElasticOwnedElsewhere):
    """The account's Elastic Workers runtime carries no ``HOST_TAG`` (an older SwarmAI made it)
    and the turn-on is not the person's: only the person's own turn-on takes it over, since a
    Host still on an older build may be using it."""


class ElasticUnreachable(ElasticRefused):
    """The account or AWS could not be reached now (no session, credentials that cannot be
    had, an endpoint or registry that does not answer) before anything was asked to change:
    not an outcome. The row is left as it was, with why, and the next round tries again."""


#: what AWS answers for credentials that ran out (a fresh fetch fixes them)
_EXPIRED_CODES = ("ExpiredToken", "ExpiredTokenException", "RequestExpired")
#: core.aws_account.AccountError kinds a later try may not meet (a sign-in that expired, a
#: credential process or STS that did not answer); every other kind (a profile gone, a bad
#: record, credentials of another account, ada not installed) is a lasting setup error: an
#: outcome, which fails the row and counts the repair
_TRANSIENT_ACCOUNT_KINDS = ("needs_login", "ada_timeout", "ada_failed", "no_credentials", "resolve_failed",
                            "verify_failed", "unverified")
#: in every reason an ElasticUnreachable gives (the row's error_message): how a later round
#: that reached the account knows the row's message is stale (``_clear_unreachable``)
UNREACHABLE_NOTE = "AWS could not be reached now"


def _unreachable_cause(exc: BaseException) -> Optional[BaseException]:
    """The exception in *exc*'s explicit chain (``__cause__``: ``raise ... from``) that says
    the account or AWS could not be reached now, or None: an account that cannot be resolved
    now (an AccountError of ``_TRANSIENT_ACCOUNT_KINDS``, NeedsLogin included), credentials
    that cannot be had or ran out, an AWS endpoint or the public registry that does not
    answer. An ElasticUnreachable counts, though one below it is preferred (it names the
    cause). The implicit ``__context__`` is not followed: an exception raised while handling
    another is its own outcome. Anything else (a refusal, a missing tag) is an outcome."""
    import httpx
    from core import aws_account
    found: Optional[BaseException] = None
    seen: set[int] = set()
    cur: Optional[BaseException] = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, ElasticUnreachable):
            found = found or cur
        elif (isinstance(cur, aws_account.AccountError) and cur.kind in _TRANSIENT_ACCOUNT_KINDS) \
                or isinstance(cur, httpx.TransportError) or aws_account.credentials_unavailable(cur) \
                or aws_account.endpoint_unreachable(cur) or ac._error_code(cur) in _EXPIRED_CODES:
            return cur
        cur = cur.__cause__
    return found


def _unreachable(exc: BaseException) -> bool:
    """Whether *exc* says the account or AWS could not be reached now (``_unreachable_cause``)."""
    return _unreachable_cause(exc) is not None


def _unreachable_why(exc: BaseException) -> str:
    """Why, safe to show (the row, the routes' 409, the agent's hive list): UNREACHABLE_NOTE and
    the cause's type (and AccountError kind), never its text, which can carry a credential
    process's output (paths, user names). The text goes to the daemon log only."""
    cause = _unreachable_cause(exc) or exc
    logger.info("elastic workers: AWS not reached: %s", exc)
    if isinstance(cause, ElasticUnreachable):
        return str(cause).rstrip(".")
    kind = getattr(cause, "kind", None)
    return f"{UNREACHABLE_NOTE} ({type(cause).__name__}{f' {kind}' if isinstance(kind, str) else ''}); " \
           "nothing was changed"


class ElasticTargetError(Exception):
    """No account Elastic Workers can be turned on in (``status`` is the HTTP status the
    routes answer with, the message is safe to show)."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status


#: the config key: False once the person turned Elastic Workers off (Swarm Out › settings), so
#: the Host's standby never turns it on again; True (or missing) keeps it on standby
STANDBY_SETTING = "hive_elastic_standby"
#: how often the Host looks at the standby Elastic Workers (run_standby_loop)
STANDBY_EVERY_S = 300
#: ("repair:<account row id>", Host version) tried in this process: a repair that fails
#: again is not tried until a restart or another version (a failed update leaves the row
#: failed, so it is repaired once too). A repair that could not reach the account is not
#: counted (ElasticUnreachable): the next round tries it again
_STANDBY_TRIED: set[tuple[str, str]] = set()
#: the standby's last round in this process: when, and what it did or why not (shown to
#: the agent in core/swarm_out.hives)
LAST_STANDBY: dict[str, Optional[str]] = {"at": None, "did": None}
#: one standby round at a time (the loop's and an agent's: run_standby_round)
_ROUND_LOCK = asyncio.Lock()


def standby_on() -> bool:
    """Whether Elastic Workers is kept on standby: True unless the setting is False (the
    person turned it off). An unreadable config counts as off: nothing is created."""
    try:
        from core.app_config_manager import AppConfigManager
        return AppConfigManager.instance().get(STANDBY_SETTING, True) is not False
    except Exception as exc:  # noqa: BLE001 — unreadable: create nothing
        logger.warning("elastic workers: reading %s failed (%s)", STANDBY_SETTING, type(exc).__name__)
        return False


def set_standby(on: bool) -> None:
    """Record the person's turn-on (True) or turn-off (False) for the standby. A turn-off
    also withdraws a take-over the person granted (``grant_take_over``)."""
    from core.app_config_manager import AppConfigManager
    if not on:
        _TAKE_OVER.clear()
    AppConfigManager.instance().update({STANDBY_SETTING: bool(on)})


#: how long the person's take-over of a runtime no Host owns (their switch turned on again)
#: waits for a round that can use it: a round that finds a change still running (their
#: turn-off a moment before) is busy, and the standby's next round takes the grant
TAKE_OVER_S = 30 * 60
#: {"until": time.monotonic() deadline, "account": the account chosen then} while the
#: person's take-over is granted
_TAKE_OVER: dict[str, Any] = {}


def grant_take_over() -> None:
    """The person turned Elastic Workers on again (PUT /api/hive/elastic/standby, off to on):
    a turn-on in this process within TAKE_OVER_S, while the chosen account is still the one
    chosen now, may take over a runtime no Host owns (``_check_found``). Withdrawn by a
    turn-off (``set_standby``), used up by a turn-on that ends ready (``provision``)."""
    _TAKE_OVER.update(until=time.monotonic() + TAKE_OVER_S, account=chosen_account())


def _take_over_granted() -> bool:
    """Whether the person's take-over holds now: within TAKE_OVER_S and while the account
    chosen when it was given is still the chosen one. Read where it is used (a turn-on's owner
    check, the standby's repair of a row refused for a legacy runtime), never once per round,
    so another account chosen meanwhile is never taken over, even by a round under way. The
    grant itself stays: choosing its account again within TAKE_OVER_S makes it hold again (it
    was given for that account)."""
    return _TAKE_OVER.get("until", 0.0) > time.monotonic() and _TAKE_OVER.get("account") == chosen_account()


#: the config key naming the account row Elastic Workers uses when several accounts are
#: connected in the old mode (written only by PUT /api/hive/elastic/standby: the person's)
ACCOUNT_SETTING = "hive_elastic_account"


def chosen_account() -> Optional[str]:
    """The account row the person chose for Elastic Workers, or None."""
    try:
        from core.app_config_manager import AppConfigManager
        value = AppConfigManager.instance().get(ACCOUNT_SETTING, None)
    except Exception:  # noqa: BLE001 — unreadable: no choice
        return None
    return value.strip() if isinstance(value, str) and value.strip() else None


def set_chosen_account(account_ref: str) -> None:
    """Record the account the person chose. A take-over granted while another account was
    chosen does not hold while this one is (``_take_over_granted`` compares the account chosen
    when it was given)."""
    from core.app_config_manager import AppConfigManager
    AppConfigManager.instance().update({ACCOUNT_SETTING: account_ref})


def _image_published(account: str, region: str, version: str, session: Any = None) -> bool:
    """Whether the image of *version* (an image tag) can be pulled: a public repository's tag
    resolves to a digest; a private one's tag is in that ECR repository, looked up with
    *session*. Raises ElasticUnreachable when that cannot be told now (a private repository
    and no session, or a lookup the credentials or the network failed): never a guess, so
    no round updates toward an image nobody saw. Raises ElasticRefused for an image this
    account cannot use."""
    uri, repo = image_location(configured_image(), account, region, version)
    if repo is not None:
        if session is None:
            raise ElasticUnreachable(f"{repo}:{version} could not be looked up: {UNREACHABLE_NOTE} (no session "
                                     "for the account); nothing was changed.")
        try:
            got = session.client("ecr", region_name=region).describe_images(
                repositoryName=repo, imageIds=[{"imageTag": version}])
        except Exception as exc:  # noqa: BLE001 — not found or not readable: not published
            if _unreachable(exc):
                raise ElasticUnreachable(f"{repo}:{version} could not be looked up: {_unreachable_why(exc)}.") \
                    from exc
            logger.info("elastic workers: %s:%s not found (%s)", repo, version, type(exc).__name__)
            return False
        return bool(got.get("imageDetails"))
    path = uri[len(PUBLIC_REGISTRY) + 1:].rsplit(":", 1)[0]
    try:
        return _public_manifest_digest(path, version) is not None
    except Exception as exc:  # noqa: BLE001 — classified
        if _unreachable(exc):
            raise ElasticUnreachable(f"{uri} could not be looked up: {_unreachable_why(exc)}.") from exc
        raise


async def _target(account: Any, region: Any, tag: str, session: Any = None) -> Optional[str]:
    """The image tag Elastic Workers should run for this Host's tag *tag*: the image of its
    build when that is published, else its version's image (no image of this build exists:
    a Host started from changed source before anyone built one), else None. Raises
    ElasticUnreachable when the registry cannot be asked now (``_image_published``)."""
    from core import build_identity
    if await asyncio.to_thread(_image_published, str(account), str(region), tag, session):
        return tag
    bare = build_identity.display_version(tag)
    if bare != tag and await asyncio.to_thread(_image_published, str(account), str(region), bare, session):
        logger.info("elastic workers: no image of this Host's build (%s) is published: %s it is", tag, bare)
        return bare
    return None


async def _provision_target(account: Any, region: Any, session: Any) -> Optional[str]:
    """``_target`` for a turn-on: when the registry cannot be asked now (no session), the
    image is left to the provision's own pin (``pinned_uri``), which refuses an image that
    is not there."""
    try:
        return await _target(account, region, _host_version(), session)
    except ElasticUnreachable as exc:
        logger.info("elastic workers: image not looked up before the turn-on (%s)", exc)
        return None


async def _read_session(acct: dict, region: str) -> Any:
    """A read session for *acct* (to look a private image up), or None (``_image_published``
    then cannot tell whether a private image exists)."""
    from hive import accounts as hive_accounts
    try:
        return await asyncio.to_thread(hive_accounts.session_for, acct, region, "read")
    except Exception as exc:  # noqa: BLE001 — a private image is then not known now
        logger.info("elastic workers: no read session (%s)", type(exc).__name__)
        return None


def _sleep(seconds: float):
    return asyncio.sleep(seconds)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _partition(region: str) -> str:
    return "aws-cn" if region.startswith("cn-") else "aws-us-gov" if region.startswith("us-gov-") else "aws"


def _host_version() -> str:
    """The image tag of this Host's build, what Elastic Workers must run: its version and
    build identity (core/build_identity ``image_tag``: ``<version>-b<id>``, as
    hive/agentcore/build_image.sh tags the image of a package; the version alone when the
    Host knows no build). Blocking the first time in a process: an async caller warms it
    off the loop first (``_warm``)."""
    from config import settings
    from core import build_identity
    return build_identity.image_tag(str(settings.app_version), build_identity.current_id())


async def _warm() -> None:
    """Read this Host's build identity off the event loop (it may run git once), on the
    elastic_probe pool: the Elastic Workers panel waits on it, never on the default executor."""
    from core import build_identity, executors
    await executors.run_in("elastic_probe", build_identity.current)


def configured_image() -> Optional[str]:
    """The image repository: the ``hive_agentcore_image`` setting when it names one, else
    ``RELEASED_IMAGE``; None only when the config cannot be read."""
    try:
        from core.app_config_manager import AppConfigManager
        value = AppConfigManager.instance().get(IMAGE_SETTING, None)
    except Exception as exc:  # noqa: BLE001 — an unreadable config: no image
        logger.warning("elastic workers: reading %s failed (%s)", IMAGE_SETTING, type(exc).__name__)
        return None
    return value.strip() if isinstance(value, str) and value.strip() else RELEASED_IMAGE


def _managed_image() -> Optional[str]:
    """The repository SwarmAI set IMAGE_SETTING to (``_own_image``), or None."""
    try:
        from core.app_config_manager import AppConfigManager
        value = AppConfigManager.instance().get(MANAGED_IMAGE_SETTING, None)
    except Exception:  # noqa: BLE001 — unreadable: none of SwarmAI's
        return None
    return value.strip() if isinstance(value, str) and value.strip() else None


def _point_image_at(uri: Optional[str]) -> None:
    """IMAGE_SETTING (and the note that SwarmAI set it) to *uri*, or both back to the released
    image (None). Blocking (a config write)."""
    from core.app_config_manager import AppConfigManager
    AppConfigManager.instance().update({IMAGE_SETTING: uri or "", MANAGED_IMAGE_SETTING: uri or ""})


NO_IMAGE = ("SwarmAI's settings could not be read, so Elastic Workers image is not known: "
            "see the daemon log.")


def image_location(configured: Optional[str], account: str, region: str, version: str) -> tuple[str, Optional[str]]:
    """The one place that decides the runtime's image: ``(containerUri, repository pulled)``.

    ``configured`` is a repository without a tag. A public ECR repository
    (``public.ecr.aws/<alias>/<name>``) is used as it is and pulls without credentials: the
    repository is None, and the execution role gets no ECR permission. A private one must
    be this account's, in this region: the repository is its path, the only one the role may
    pull. The tag is *version*: an image tag of a version or of a build (``<version>-b<id>``,
    ``_host_version``), as hive/agentcore/build_image.sh pushes them. Raises ElasticRefused
    otherwise."""
    if not configured:
        raise ElasticRefused(NO_IMAGE)
    if not isinstance(version, str) or len(version) > 64 or not _VERSION_RE.fullmatch(version):
        raise ElasticRefused(f"Not an image tag of a version or build: {str(version)[:70]!r}.")
    ref = configured.strip().rstrip("/")
    if "://" in ref or "@" in ref or ":" in ref.rsplit("/", 1)[-1]:
        raise ElasticRefused(f"{IMAGE_SETTING} must name a repository without a scheme, tag or digest "
                             f"(it is {ref[:120]!r}); SwarmAI adds this version's tag.")
    host, _, path = ref.partition("/")
    if host == PUBLIC_REGISTRY:
        if "/" not in path or not ac.IMAGE_REPO_RE.fullmatch(path):
            raise ElasticRefused(f"{ref[:120]!r} is not a public ECR repository (public.ecr.aws/<alias>/<name>).")
        return f"{ref}:{version}", None
    m = _PRIVATE_RE.fullmatch(ref)
    if m is None or not ac.IMAGE_REPO_RE.fullmatch(m.group(4)):
        raise ElasticRefused(f"Elastic Workers image must be on public ECR or in this account's ECR "
                             f"({ref[:120]!r} is neither).")
    if m.group(1) != account or m.group(2) != region:
        raise ElasticRefused(f"The image repository is in account {m.group(1)}, region {m.group(2)}: the "
                             f"Elastic Workers pulls only from public ECR or from account {account} in {region}.")
    return f"{ref}:{version}", m.group(4)


_DIGEST_RE = re.compile(r"sha256:[0-9a-f]{64}")
#: what the registry may answer for a tag: a multi-platform index or one manifest
_MANIFEST_TYPES = ", ".join((
    "application/vnd.oci.image.index.v1+json", "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.oci.image.manifest.v1+json", "application/vnd.docker.distribution.manifest.v2+json"))
DIGEST_TIMEOUT_S = 20.0


def _public_manifest_digest(path: str, tag: str) -> Optional[str]:
    """The digest public ECR serves for ``public.ecr.aws/<path>:<tag>`` (the registry's
    anonymous pull token, then the manifest's ``Docker-Content-Digest``), or None. Only
    ever asks PUBLIC_REGISTRY; *path* and *tag* are checked by the caller."""
    import httpx
    base = f"https://{PUBLIC_REGISTRY}"
    with httpx.Client(timeout=DIGEST_TIMEOUT_S, follow_redirects=False) as c:
        t = c.get(f"{base}/token/", params={"scope": f"repository:{path}:pull"})
        token = t.json().get("token") if t.status_code == 200 else None
        if not isinstance(token, str) or not token:
            return None
        r = c.head(f"{base}/v2/{path}/manifests/{tag}",
                   headers={"Authorization": f"Bearer {token}", "Accept": _MANIFEST_TYPES})
    d = r.headers.get("docker-content-digest") if r.status_code == 200 else None
    return d if isinstance(d, str) and _DIGEST_RE.fullmatch(d) else None


async def _back_to_released(tag: str) -> bool:
    """When RELEASED_IMAGE holds *tag*: IMAGE_SETTING (set by SwarmAI) back to it, True.
    False when it does not, or the registry did not answer now (SwarmAI's own repository is
    then kept)."""
    try:
        held = await asyncio.to_thread(_public_manifest_digest, RELEASED_IMAGE[len(PUBLIC_REGISTRY) + 1:], tag)
    except Exception:  # noqa: BLE001 — not read now: kept as it is
        held = None
    if held is None:
        return False
    logger.info("elastic workers: the released image holds %s: back to it", tag)
    await asyncio.to_thread(_point_image_at, None)
    return True


def pinned_uri(uri: str, repo: Optional[str], session: Any, region: str) -> str:
    """*uri* (``<repository>:<version>``, from ``image_location``) with the digest the
    registry serves for it now: the runtime is made or updated on that content, so a tag
    pushed again later never changes what an Elastic Workers runtime runs. Raises ElasticRefused when
    the registry does not name one (no such tag, or it did not answer)."""
    ref, _, tag = uri.rpartition(":")
    try:
        if repo is None:                                  # public ECR
            digest = _public_manifest_digest(ref.partition("/")[2], tag)
        else:                                             # this account's ECR
            ecr = session.client("ecr", region_name=region)
            got = ecr.describe_images(repositoryName=repo, imageIds=[{"imageTag": tag}])
            details = got.get("imageDetails") or []
            digest = details[0].get("imageDigest") if details else None
    except Exception as exc:  # noqa: BLE001 — named in the refusal
        if _unreachable(exc):
            raise ElasticUnreachable(f"The image {uri} could not be looked up: {_unreachable_why(exc)}.") from exc
        raise ElasticRefused(f"The image {uri} could not be looked up ({type(exc).__name__}); nothing was "
                             "changed.") from None
    if not isinstance(digest, str) or not _DIGEST_RE.fullmatch(digest):
        raise ElasticRefused(f"The image {uri} was not found in its registry; nothing was changed.")
    return f"{uri}@{digest}"


def runtime_spec(container_uri: str, role_arn: str) -> dict[str, Any]:
    """Everything CreateAgentRuntime and UpdateAgentRuntime send, the same every time (an
    update without ``resourceConfigurations`` silently falls back to the default size)."""
    return {
        "agentRuntimeArtifact": {"containerConfiguration": {"containerUri": container_uri}},
        "roleArn": role_arn,
        "networkConfiguration": {"networkMode": NETWORK_MODE},
        "protocolConfiguration": {"serverProtocol": SERVER_PROTOCOL},
        "lifecycleConfiguration": {"idleRuntimeSessionTimeout": IDLE_TIMEOUT_S, "maxLifetime": MAX_LIFETIME_S},
        "platformVersion": PLATFORM_VERSION,
        "allowedPorts": [{"port": p} for p in PORTS],
        "resourceConfigurations": [{"minimumMemoryInMiB": MEMORY_MIB}],
    }


def trust_policy(account: str, region: str) -> dict[str, Any]:
    """Only AgentCore, for this account's Elastic Workers runtime in this region (runtime ids
    start with their name), may assume the role."""
    return {
        "Version": "2012-10-17",
        "Statement": [{
            "Sid": "AgentCoreRuntime", "Effect": "Allow",
            "Principal": {"Service": "bedrock-agentcore.amazonaws.com"},
            "Action": "sts:AssumeRole",
            "Condition": {
                "StringEquals": {"aws:SourceAccount": account},
                "ArnLike": {"aws:SourceArn":
                            f"arn:{_partition(region)}:bedrock-agentcore:{region}:{account}:runtime/{RUNTIME_NAME}-*"},
            },
        }],
    }


def role_name(region: str) -> str:
    return f"{ROLE_PREFIX}{region}"


def sdk_missing() -> list[str]:
    """What this machine's AWS SDK does not know of the runtime spec (empty: all of it).
    A field the SDK does not know is refused by it, or with validation off, left out of
    the request, and the runtime then gets the default size. Read once per process (the
    SDK does not change while it runs): reading it builds a botocore session and parses
    the service model, which the Elastic Workers panel would otherwise pay on every look."""
    return list(_sdk_missing())


@functools.lru_cache(maxsize=1)
def _sdk_missing() -> tuple[str, ...]:
    from core import aws_account
    try:
        model = aws_account.service_model(ac.CONTROL_SERVICE)
    except Exception:  # noqa: BLE001 — no AgentCore in this SDK at all
        return tuple(SDK_FIELDS)
    missing: list[str] = []
    for op in ("CreateAgentRuntime", "UpdateAgentRuntime"):
        members = model.operation_model(op).input_shape.members
        missing += [f for f in SDK_FIELDS if f not in members and f not in missing]
    return tuple(missing)


def _check_sdk() -> None:
    missing = sdk_missing()
    if missing:
        from core import aws_account
        raise ElasticRefused(f"This SwarmAI's AWS SDK (botocore {aws_account.sdk_version()}) does not know the "
                             f"Elastic Workers' {', '.join(missing)}; without them the runtime would get the "
                             "default size. Update SwarmAI.")


# ── the blocking AWS steps (run in a thread) ─────────────────────────────────────

def _account_of(session) -> str:
    from core import aws_account
    sts = session.client("sts", config=aws_account.client_config(
        connect_timeout=10, read_timeout=15, retries={"max_attempts": 2}))
    account = str(sts.get_caller_identity()["Account"])
    if not ac.ACCOUNT_RE.fullmatch(account):
        raise RuntimeError("STS answered no account id")
    return account


ROLE_TAG = "swarmai:elastic-hive"


def _check_adopted_role(iam, name: str, region: str) -> None:
    """A role of Elastic Workers' name that already exists is adopted only when SwarmAI
    made it for this (its two tags) and nothing but Elastic Workers' own policy is on
    it: a role someone else made, or one with more permissions attached, would give the
    runtime those permissions (or have its trust rewritten). Raises ElasticRefused."""
    from hive.provisioner import MANAGED_TAG
    role = iam.get_role(RoleName=name).get("Role") or {}
    tags = {t.get("Key"): t.get("Value") for t in role.get("Tags") or []}
    if tags.get(MANAGED_TAG["Key"]) != MANAGED_TAG["Value"] or tags.get(ROLE_TAG) != region:
        raise ElasticRefused(f"An IAM role named {name} exists that SwarmAI did not make for Elastic "
                             "Workers: delete or rename it, then turn Elastic Workers on again.")
    attached = iam.list_attached_role_policies(RoleName=name).get("AttachedPolicies") or []
    inline = [p for p in iam.list_role_policies(RoleName=name).get("PolicyNames") or [] if p != ROLE_POLICY_NAME]
    if attached or inline:
        extra = [str(p.get("PolicyName")) for p in attached] + inline
        raise ElasticRefused(f"The IAM role {name} has other policies on it ({', '.join(extra)[:200]}): remove "
                             "them, then try again. Elastic Workers' role carries only its own policy.")


def _ensure_role(session, account: str, region: str, bucket: str, repo: Optional[str]) -> str:
    """The execution role's ARN (created, or adopted, its trust and policy refreshed)."""
    from hive.provisioner import MANAGED_TAG, _boundary_arn
    iam = session.client("iam")
    name = role_name(region)
    trust = json.dumps(trust_policy(account, region))
    boundary = _boundary_arn(session, iam)
    try:
        kwargs: dict[str, Any] = {"PermissionsBoundary": boundary} if boundary else {}
        iam.create_role(RoleName=name, AssumeRolePolicyDocument=trust,
                        Description=f"SwarmAI Elastic Workers (AgentCore Runtime) in {region}",
                        Tags=[MANAGED_TAG, {"Key": ROLE_TAG, "Value": region}], **kwargs)
    except Exception as exc:  # noqa: BLE001 — classified
        if ac._error_code(exc) != "EntityAlreadyExists":
            raise
        _check_adopted_role(iam, name, region)
        if boundary:  # the account's boundary, on an adopted role as on a new one
            iam.put_role_permissions_boundary(RoleName=name, PermissionsBoundary=boundary)
        iam.update_assume_role_policy(RoleName=name, PolicyDocument=trust)
    iam.put_role_policy(RoleName=name, PolicyName=ROLE_POLICY_NAME,
                        PolicyDocument=json.dumps(ac.execution_role_policy(account, region, bucket, repo)))
    return f"arn:{_partition(region)}:iam::{account}:role/{name}"


def _permission_gap(session, account: str, region: str) -> Optional[str]:
    """Why this identity cannot run Elastic Workers, naming each missing permission
    (``core.aws_permissions.run_elastic_checks``: a simulation, nothing is made), or None:
    everything is allowed, or the check could not tell (an identity without
    iam:SimulatePrincipalPolicy is not refused for it: the steps' own errors then say what
    failed). Blocking; remembered for ``status``."""
    from core import aws_account, aws_permissions
    key = (account, region)
    try:
        sts = session.client("sts", config=aws_account.client_config(
            connect_timeout=10, read_timeout=15, retries={"max_attempts": 2}))
        arn = str(sts.get_caller_identity().get("Arn") or "")
        _, repo = image_location(configured_image(), account, region, _host_version())
        verdict = aws_permissions.run_elastic_checks(session, region, account, arn, repo)
    except Exception as exc:  # noqa: BLE001 — could not tell: not a reason to refuse
        logger.info("elastic workers: permission check not run (%s)", type(exc).__name__)
        verdict = {"status": "unknown"}
    if verdict.get("status") != "missing":
        if verdict.get("status") == "unknown":
            logger.info("elastic workers: permissions not confirmed: %s", verdict.get("detail"))
        _PERMISSION_GAP.pop(key, None)
        return None
    reason = (f"This AWS identity cannot run Elastic Workers: it is missing "
              f"{', '.join(verdict['missing'])}. Give the account's administrator SwarmAI's current "
              "permission template (Settings › AWS account › Details › Copy template); Elastic "
              "Workers then turns on by itself.")
    _PERMISSION_GAP[key] = reason
    return reason


def _control(session, region: str):
    return session.client(ac.CONTROL_SERVICE, region_name=region, config=ac._boto_config(60))


#: the runtime's tags: SwarmAI made it, and which elastic row turned it on last
MANAGED_RUNTIME_TAG = ("swarmai:managed", "true")
ROW_TAG = "swarmai:elastic-row"
#: the SwarmAI Host that owns the runtime: its stable id (``_host_id``). The row tag cannot say
#: it: a Host whose row was lost and another Host both hold no row of that id, and the adopting
#: Host writes the row tag itself. A Host adopts, updates or deletes only a runtime carrying its
#: own id, or none (made before this tag: it is then tagged as the adopting Host's)
HOST_TAG = "swarmai:elastic-host"
#: in every reason a runtime another Host owns gives (the row's error_message)
OWNED_ELSEWHERE_NOTE = "Another SwarmAI on this AWS account owns"
#: the row's error_message once the standby found its runtime gone from AWS
GONE_NOTE = ("The runtime this Elastic Workers used is no longer in AWS (deleted outside this "
             "SwarmAI): it is turned on again.")
_SAFE_TAG_RE = re.compile(r"[^0-9A-Za-z_.-]")


def _host_id() -> str:
    """This Host's stable id (hive/ssh_identity.host_id: made once per SwarmAI data directory,
    beside the database, so a lost row keeps it and another SwarmAI has its own). Blocking (a
    small file read)."""
    from hive import ssh_identity
    return ssh_identity.host_id()


def _owner(tags: Optional[dict]) -> Optional[str]:
    """The Host id a runtime's tags name (``HOST_TAG``), or None: one made before that tag."""
    value = (tags or {}).get(HOST_TAG)
    return str(value) if value else None


def _owned_elsewhere(other: str, mine: str) -> str:
    """Why this Host leaves the runtime alone, naming the other Host's tag, and the way out
    (shown on the row, at most 300 characters). Once that runtime is gone, or carries this
    Host's id, the standby turns Elastic Workers on here by itself (``_keep``)."""
    return (f"{OWNED_ELSEWHERE_NOTE} the Elastic Workers runtime ({HOST_TAG}="
            f"{_SAFE_TAG_RE.sub('?', other)[:16]}; this SwarmAI is {mine}): left alone here. Turn it "
            f"off in that SwarmAI, or if it is gone delete runtime {RUNTIME_NAME} in the AgentCore "
            "console; it then turns on here by itself.")


#: in every reason a runtime with no HOST_TAG gives to a turn-on that is not the person's
LEGACY_NOTE = "An Elastic Workers runtime made by an older SwarmAI is in this account"


def _legacy_refusal() -> str:
    return (f"{LEGACY_NOTE} (no {HOST_TAG} tag), so it is not taken over on its own. If it is this "
            "SwarmAI's, turn Elastic Workers off and on again in Swarm Out settings to take it over; if "
            "another SwarmAI uses it, update that one.")


def _check_found(found: Optional[dict], mine: str, adopt_legacy: bool) -> None:
    """Refuse a runtime of Elastic Workers' name SwarmAI did not make (ElasticRefused), one
    another Host owns (ElasticOwnedElsewhere), and one no Host owns unless *adopt_legacy*
    (the person's own turn-on: ElasticLegacyRuntime otherwise); nothing is asked of AWS."""
    if not found:
        return
    if not _ours(found):
        raise ElasticRefused(f"An AgentCore runtime named {RUNTIME_NAME} exists in this account and region "
                             "that SwarmAI did not make: delete or rename it, then try again.")
    other = _owner(found.get("tags"))
    if other is not None and other != mine:
        raise ElasticOwnedElsewhere(_owned_elsewhere(other, mine))
    if other is None and not adopt_legacy:
        raise ElasticLegacyRuntime(_legacy_refusal())


#: what AWS answers for a call it throttled (asked again later, it answers)
_THROTTLED_CODES = ("ThrottlingException", "ThrottledException", "TooManyRequestsException")


def _runtime_tags(ctl, account: str, region: str, runtime_id: str) -> Optional[dict]:
    """The runtime's tags, or None when it is no longer in AWS. Blocking. A read AWS throttled
    raises ElasticUnreachable (nothing was asked to change: an update or turn-off puts the row
    back as it was); any other error is raised as it is."""
    try:
        return ctl.list_tags_for_resource(resourceArn=_runtime_arn(account, region, runtime_id)).get("tags") or {}
    except Exception as exc:  # noqa: BLE001 — classified
        code = ac._error_code(exc)
        if code in ac.NOT_FOUND_CODES:
            return None
        if code in _THROTTLED_CODES:
            raise ElasticUnreachable(f"The runtime's owner could not be read now ({code}); nothing was "
                                     "changed.") from exc
        raise


def _runtime_arn(account: str, region: str, runtime_id: str) -> str:
    return f"arn:{_partition(region)}:bedrock-agentcore:{region}:{account}:runtime/{runtime_id}"


def _find_runtime(ctl, account: str, region: str) -> Optional[dict]:
    """The account's runtime named RUNTIME_NAME in this region with its tags
    (``{"agentRuntimeId", "tags"}``), or None."""
    kw: dict[str, Any] = {}
    for _ in range(LIST_PAGES_MAX):
        page = ctl.list_agent_runtimes(**kw)
        for rt in page.get("agentRuntimes") or []:
            if rt.get("agentRuntimeName") == RUNTIME_NAME and rt.get("agentRuntimeId"):
                rid = str(rt["agentRuntimeId"])
                tags = ctl.list_tags_for_resource(resourceArn=_runtime_arn(account, region, rid)).get("tags") or {}
                return {"agentRuntimeId": rid, "tags": tags}
        if not page.get("nextToken"):
            return None
        kw["nextToken"] = page["nextToken"]
    return None


def _ours(found: dict) -> bool:
    return (found.get("tags") or {}).get(MANAGED_RUNTIME_TAG[0]) == MANAGED_RUNTIME_TAG[1]


def _checked_arn(arn: Any, account: str, region: str) -> str:
    parsed = ac.parse_runtime_arn(arn)
    if parsed is None or parsed["account"] != account or parsed["region"] != region:
        raise RuntimeError(f"AgentCore answered an unexpected runtime ARN: {str(arn)[:200]!r}")
    return str(arn)


def _role_not_ready(exc: BaseException) -> bool:
    """A role AgentCore cannot use yet: just created (not assumable), or its policy just
    rewritten (an image pull the policy now grants, refused until IAM has it everywhere)."""
    if ac._error_code(exc) not in ("ValidationException", "AccessDeniedException"):
        return False
    return "role" in str(exc).lower()

async def _role_waited(call):
    """*call* (a CreateAgentRuntime or UpdateAgentRuntime), tried again while AgentCore
    cannot use the role yet (``_role_not_ready``): every turn-on and update writes the
    role's policy just before (``_ensure_role``), and a new role or a newly granted image
    pull is refused for a while after. ROLE_RETRIES tries, ROLE_RETRY_S apart; any other
    error, or the last try's, is raised."""
    for attempt in range(ROLE_RETRIES):
        try:
            return await asyncio.to_thread(call)
        except Exception as exc:  # noqa: BLE001 — classified
            if attempt + 1 >= ROLE_RETRIES or not _role_not_ready(exc):
                raise
            logger.info("elastic workers: AgentCore cannot use the role yet; again in %ss", ROLE_RETRY_S)
            await _sleep(ROLE_RETRY_S)
    raise AssertionError("unreachable")


def _wait_status(ctl, runtime_id: str, wait_s: float, want: str = "READY") -> dict:
    """Poll the runtime until it is *want*; raises on a failed state or after *wait_s*."""
    deadline = time.monotonic() + wait_s
    while True:
        rt = ctl.get_agent_runtime(agentRuntimeId=runtime_id)
        status = rt.get("status")
        if status == want:
            return rt
        if status in ("CREATE_FAILED", "UPDATE_FAILED"):
            raise RuntimeError(f"AgentCore says {status}: {str(rt.get('failureReason') or 'no reason given')[:300]}")
        if time.monotonic() >= deadline:
            raise RuntimeError(f"The runtime is still {status} after {int(wait_s // 60)} minutes; "
                               "its state is shown again in Swarm Out › settings.")
        time.sleep(POLL_S)


def _wait_gone(ctl, runtime_id: str, wait_s: float) -> None:
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        try:
            ctl.get_agent_runtime(agentRuntimeId=runtime_id)
        except Exception as exc:  # noqa: BLE001 — classified
            if ac._error_code(exc) in ac.NOT_FOUND_CODES:
                return
            raise
        time.sleep(POLL_S)
    raise RuntimeError(f"The runtime is still being deleted after {int(wait_s // 60)} minutes.")


# ── Elastic Workers ─────────────────────────────────────────────────────────────

class ElasticHive:
    """Turn the account's Elastic Workers on, update its image, turn it off, read its state."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        #: the panel's read sessions and control-plane clients (``_live``), kept per account
        #: row and connected account (core/carriers/agentcore.LocationSessions)
        self._sessions = ac.LocationSessions()

    async def _conn(self):
        conn = await aiosqlite.connect(str(self.db_path))
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA busy_timeout = 3000")
        await conn.execute("PRAGMA foreign_keys = ON")
        return conn

    async def rows(self, account_ref: Optional[str] = None) -> list[dict]:
        conn = await self._conn()
        try:
            sql = "SELECT * FROM hive_instances WHERE carrier = ?" + (" AND account_ref = ?" if account_ref else "")
            cur = await conn.execute(sql + " ORDER BY created_at", (AGENTCORE, account_ref) if account_ref else (AGENTCORE,))
            return [dict(r) for r in await cur.fetchall()]
        finally:
            await conn.close()

    async def _row(self, location_id: str) -> dict:
        conn = await self._conn()
        try:
            cur = await conn.execute("SELECT * FROM hive_instances WHERE id = ? AND carrier = ?", (location_id, AGENTCORE))
            row = await cur.fetchone()
        finally:
            await conn.close()
        if row is None:
            raise LookupError("no Elastic Workers with this id")
        return dict(row)

    async def _account(self, account_ref: str) -> dict:
        conn = await self._conn()
        try:
            cur = await conn.execute("SELECT * FROM hive_accounts WHERE id = ?", (account_ref,))
            row = await cur.fetchone()
        finally:
            await conn.close()
        if row is None:
            raise LookupError("account not found")
        return dict(row)

    async def _set(self, location_id: str, **fields: Any) -> None:
        allowed = {"status", "error_message", "runtime_arn", "s3_bucket", "iam_role_name", "version"}
        if set(fields) - allowed:
            raise ValueError(f"not an Elastic Workers runtime column: {sorted(set(fields) - allowed)}")
        conn = await self._conn()
        try:
            sets = ", ".join(f"{k} = ?" for k in fields)
            await conn.execute(f"UPDATE hive_instances SET {sets}, updated_at = ? WHERE id = ? AND carrier = ?",
                               (*fields.values(), _now(), location_id, AGENTCORE))
            await conn.commit()
        finally:
            await conn.close()

    async def _set_if(self, location_id: str, was: str, **fields: Any) -> bool:
        """``_set`` only while the row is still in status *was* (a claim made meanwhile, a
        person's turn-off, is never overwritten); whether it was written."""
        allowed = {"status", "error_message", "runtime_arn"}
        if set(fields) - allowed:
            raise ValueError(f"not a column this write may set: {sorted(set(fields) - allowed)}")
        conn = await self._conn()
        try:
            sets = ", ".join(f"{k} = ?" for k in fields)
            cur = await conn.execute(f"UPDATE hive_instances SET {sets}, updated_at = ? "
                                     "WHERE id = ? AND carrier = ? AND status = ?",
                                     (*fields.values(), _now(), location_id, AGENTCORE, was))
            await conn.commit()
            return cur.rowcount == 1
        finally:
            await conn.close()

    async def _claim(self, location_id: str, to: str, from_: tuple[str, ...]) -> dict:
        """Move the row to *to* only from one of *from_* (or from a transient status no task
        here holds: what a quit SwarmAI left); ElasticRefused otherwise. The row returned
        carries ``claimed_from``: the status it moved from, which a change that meets an
        unreachable account before asking AWS for anything puts back (``_put_back``)."""
        row = await self._row(location_id)
        status = row.get("status")
        if status not in from_ and not _abandoned(row):
            raise ElasticRefused(f"Elastic Workers is {status}: try again when that has finished.")
        conn = await self._conn()
        try:
            # the owner read is part of the guard: of two takers of one abandoned row (in two
            # backends, or two tasks here) only the first moves it, also when *to* is *status*
            cur = await conn.execute("UPDATE hive_instances SET status = ?, error_message = NULL, "
                                     "claim_owner = ?, updated_at = ? "
                                     "WHERE id = ? AND carrier = ? AND status = ? "
                                     "AND claim_owner IS ?",
                                     (to, owner_id.token(), _now(), location_id, AGENTCORE, status,
                                      row.get("claim_owner")))
            await conn.commit()
            if cur.rowcount != 1:
                raise ElasticRefused("Elastic Workers changed state: refresh and try again.")
        finally:
            await conn.close()
        _WORKING.add(location_id)
        return {**row, "status": to, "claimed_from": status}

    async def _put_back(self, location_id: str, prior: Optional[str], why: str) -> ElasticUnreachable:
        """A change that met an unreachable account before it asked AWS to change anything: the
        row back to *prior* (its status before the claim: the runtime is as it was), saying why.
        Not a failure, so no repair is spent on it. A claim whose prior status is not known
        (``prior`` None) or was itself transient is failed instead."""
        if prior in (READY, FAILED):
            logger.warning("elastic workers: %s", why)
            await self._set(location_id, status=prior, error_message=why[:300])
        else:
            await self._set(location_id, status=FAILED, error_message=why[:300])
        return ElasticUnreachable(why)

    # ── turn on ──

    async def claim(self, account_ref: str, region: str, tag: Optional[str] = None) -> dict:
        """Check what turning on needs and write the row (status ``enabling``), at image tag
        *tag* (default: this Host's build's image, else its version's: ``_target``). Raises
        ElasticRefused, creating nothing, when there is no usable image, the SDK cannot
        carry the size, the account's identity lacks a permission Elastic Workers needs
        (``_permission_gap``: IAM's simulator, nothing is made), or the account already
        has one."""
        await _warm()
        if not ac.REGION_RE.fullmatch(region or ""):
            raise ElasticRefused(f"Not an AWS region: {str(region)[:40]!r}.")
        acct = await self._account(account_ref)
        refusal = await self.refusal(acct.get("account_id"), region)
        if refusal:
            raise ElasticRefused(refusal)
        from hive import accounts as hive_accounts
        try:
            session = await asyncio.to_thread(hive_accounts.session_for, acct, region, "manage")
        except Exception as exc:  # noqa: BLE001 — provision reports an unusable account itself
            logger.info("elastic workers: no session for the permission check (%s)", type(exc).__name__)
            session = None
        if session is not None:
            gap = await asyncio.to_thread(_permission_gap, session, str(acct["account_id"]), region)
            if gap:
                raise ElasticRefused(gap)
        now = _now()
        row = {"id": str(uuid.uuid4()), "name": ELASTIC_NAME, "owner_name": None, "hive_type": "shared",
               "account_ref": account_ref, "region": region, "instance_type": AGENTCORE, "status": ENABLING,
               "version": tag or (await _provision_target(acct.get("account_id"), region, session))
               or _host_version(), "error_message": None, "created_at": now, "updated_at": now,
               "carrier": AGENTCORE, "runtime_arn": None,
               "claim_owner": owner_id.token()}
        async with hive_accounts.fleet_lock:
            conn = await self._conn()
            try:
                cur = await conn.execute("SELECT name FROM hive_instances WHERE carrier = ? AND account_ref = ?",
                                         (AGENTCORE, account_ref))
                if await cur.fetchone():
                    raise ElasticRefused("This account's Elastic Workers is already on.")
                # the first Elastic Workers is "elastic"; another account's is named after it
                cur = await conn.execute("SELECT 1 FROM hive_instances WHERE name = ?", (ELASTIC_NAME,))
                if await cur.fetchone():
                    row["name"] = f"{ELASTIC_NAME}-{acct.get('account_id')}"
                    cur = await conn.execute("SELECT 1 FROM hive_instances WHERE name = ?", (row["name"],))
                    if await cur.fetchone():
                        raise ElasticRefused(f"A Hive is already named {row['name']!r}: rename or delete it first.")
                cols = ", ".join(row)
                await conn.execute(f"INSERT INTO hive_instances ({cols}) VALUES ({', '.join('?' for _ in row)})",
                                   tuple(row.values()))
                await conn.commit()
            finally:
                await conn.close()
        _WORKING.add(row["id"])
        return row

    async def provision(self, location_id: str, adopt_legacy: bool = False) -> dict:
        """The AWS steps of turning on (bucket, role, runtime, READY); the row ends
        ``ready``, or ``failed`` with why. Returns the row. *adopt_legacy*: the turn-on is the
        person's own (``enable``, the routes), so a runtime no Host owns is taken over
        (``_check_found``); the standby's own turn-ons leave it alone."""
        _WORKING.add(location_id)
        try:
            row = await self._row(location_id)
            acct = await self._account(row["account_ref"])
            region = row["region"]
            from hive.accounts import session_for
            session = await asyncio.to_thread(session_for, acct, region, "manage")
            account = await asyncio.to_thread(_account_of, session)
            if acct.get("account_id") and str(acct["account_id"]) != account:
                raise RuntimeError(f"The credentials reach account {account}, not {acct['account_id']}.")
            uri, repo = image_location(configured_image(), account, region, row.get("version") or _host_version())
            uri = await asyncio.to_thread(pinned_uri, uri, repo, session, region)
            # whose the account's runtime is, before anything is written: the role is one per
            # account and region, and its policy names the image another Host's runtime pulls
            ctl = await asyncio.to_thread(_control, session, region)
            found = await asyncio.to_thread(_find_runtime, ctl, account, region)
            mine = await asyncio.to_thread(_host_id)
            adopt_legacy = adopt_legacy or _take_over_granted()     # read now, where it is used
            _check_found(found, mine, adopt_legacy)
            from hive.provisioner import HiveProvisioner
            bucket = await HiveProvisioner(self.db_path)._ensure_s3_bucket(session, region, account)
            if not ac.BUCKET_RE.fullmatch(bucket or ""):
                raise RuntimeError(f"Unexpected bucket name {bucket!r}.")
            role_arn = await asyncio.to_thread(_ensure_role, session, account, region, bucket, repo)
            await self._set(location_id, s3_bucket=bucket, iam_role_name=role_name(region))
            spec = runtime_spec(uri, role_arn)
            arn, runtime_id = await self._create_or_reuse(ctl, spec, account, region, location_id, found, mine,
                                                          adopt_legacy)
            await self._set(location_id, runtime_arn=arn)
            await asyncio.to_thread(_wait_status, ctl, runtime_id, CREATE_WAIT_S)
            await self._set(location_id, status=READY, error_message=None)
            _TAKE_OVER.clear()          # the person's take-over, if any, is used
            logger.info("elastic workers: %s is ready (%s)", arn, uri)
            return await self._row(location_id)
        except Exception as exc:  # noqa: BLE001 — the row says why
            logger.warning("elastic workers: turning on failed: %s", exc)
            await self._set(location_id, status=FAILED, error_message=str(exc)[:300])
            raise
        finally:
            _WORKING.discard(location_id)

    async def _create_or_reuse(self, ctl, spec: dict, account: str, region: str, location_id: str,
                               found: Optional[dict], mine: str, adopt_legacy: bool) -> tuple[str, str]:
        """Create the runtime (tagged with this Host's id *mine* and this row), or update *found*,
        the account's runtime of that name (``_find_runtime``), when it is this Host's (its row
        was lost) or no Host's (made before ``HOST_TAG``; the person's turn-on only,
        *adopt_legacy*): its ARN is recorded on the row before it
        is tagged as this Host's and this row's, so the no-ARN turn-off (``run_disable``) only ever
        meets a runtime this row created. One SwarmAI did not make, or another Host owns, is
        refused (``_check_found``)."""
        _check_found(found, mine, adopt_legacy)
        if found:
            rid = found["agentRuntimeId"]
            arn = _runtime_arn(account, region, rid)
            await self._set(location_id, runtime_arn=arn)
            logger.info("elastic workers: taking over %s runtime %s",
                        "this Host's" if _owner(found.get("tags")) == mine else "the account's untagged", rid)
            await asyncio.to_thread(lambda: ctl.tag_resource(resourceArn=arn,
                                                             tags={HOST_TAG: mine, ROW_TAG: location_id}))
            r = await _role_waited(lambda: ctl.update_agent_runtime(agentRuntimeId=rid, **spec))
        else:
            r = await _role_waited(lambda: ctl.create_agent_runtime(
                agentRuntimeName=RUNTIME_NAME, description="SwarmAI Elastic Workers",
                tags={MANAGED_RUNTIME_TAG[0]: MANAGED_RUNTIME_TAG[1], HOST_TAG: mine, ROW_TAG: location_id},
                **spec))
        return _checked_arn(r.get("agentRuntimeArn"), account, region), str(r["agentRuntimeId"])

    async def enable(self, account_ref: str, region: str) -> dict:
        """The person's turn-on: turn the account's Elastic Workers on (taking over a runtime no
        Host owns) and wait until it is READY."""
        row = await self.claim(account_ref, region)
        return await self.provision(row["id"], adopt_legacy=True)

    # ── update ──

    async def claim_update(self, location_id: str, version: Optional[str] = None) -> tuple[dict, str]:
        """Check the update can be made (image, SDK) and claim the row (``upgrading``).
        *version*: the image tag (default: this Host's build's image, else its version's:
        ``_target``; ElasticRefused, nothing claimed, when neither is published or the
        registry cannot be asked now). The row returned carries ``claimed_from``, which
        ``run_update`` takes as *prior*."""
        await _warm()
        row = await self._row(location_id)
        if not row.get("runtime_arn"):
            raise ElasticRefused("Elastic Workers has no runtime yet: turn it off and on again.")
        arn = ac.parse_runtime_arn(row["runtime_arn"])
        if arn is None:
            raise ElasticRefused("Elastic Workers' runtime ARN is not readable.")
        if not version:
            session = await _read_session(await self._account(row["account_ref"]), arn["region"])
            host = _host_version()
            version = await _target(arn["account"], arn["region"], host, session)
            if version is None:
                raise ElasticRefused(f"No Elastic Workers image of {host} is published in {configured_image()}; "
                                     "nothing was changed.")
        version = version.removeprefix("v")
        image_location(configured_image(), arn["account"], arn["region"], version)
        await asyncio.to_thread(_check_sdk)
        return await self._claim(location_id, UPGRADING, (READY, FAILED)), version

    async def run_update(self, location_id: str, version: str, prior: Optional[str] = None) -> dict:
        """UpdateAgentRuntime with the whole spec (the size every time), then READY. An error
        before UpdateAgentRuntime is sent that says the account or AWS could not be reached
        (``_unreachable``) puts the row back to *prior* (its status before ``claim_update``,
        ``claimed_from``) with why, and raises ElasticUnreachable: the runtime was never asked
        to change. Any other error, and any error from UpdateAgentRuntime on, leaves it
        ``failed``."""
        _WORKING.add(location_id)
        asked = False
        try:
            row = await self._row(location_id)
            arn = ac.parse_runtime_arn(row["runtime_arn"])
            acct = await self._account(row["account_ref"])
            from hive.accounts import session_for
            session = await asyncio.to_thread(session_for, acct, arn["region"], "manage")
            uri, repo = image_location(configured_image(), arn["account"], arn["region"], version)
            uri = await asyncio.to_thread(pinned_uri, uri, repo, session, arn["region"])
            bucket = row.get("s3_bucket") or ""
            if not ac.BUCKET_RE.fullmatch(bucket):
                raise RuntimeError("Elastic Workers has no bridge bucket recorded: turn it off and on again.")
            ctl = await asyncio.to_thread(_control, session, arn["region"])
            # whose the runtime is, before the shared role is written
            mine = await asyncio.to_thread(_host_id)
            tags = await asyncio.to_thread(_runtime_tags, ctl, arn["account"], arn["region"], arn["runtime_id"])
            if tags is None:
                raise RuntimeError("The runtime is no longer in AWS: turn Elastic Workers off and on again.")
            owner = _owner(tags)
            if owner is not None and owner != mine:
                raise ElasticOwnedElsewhere(_owned_elsewhere(owner, mine))
            role_arn = await asyncio.to_thread(_ensure_role, session, arn["account"], arn["region"], bucket, repo)
            spec = runtime_spec(uri, role_arn)
            asked = True
            if owner is None:       # made before HOST_TAG, and this row uses it: this Host's now
                await asyncio.to_thread(lambda: ctl.tag_resource(
                    resourceArn=row["runtime_arn"], tags={HOST_TAG: mine, ROW_TAG: location_id}))
            await _role_waited(lambda: ctl.update_agent_runtime(agentRuntimeId=arn["runtime_id"], **spec))
            await asyncio.to_thread(_wait_status, ctl, arn["runtime_id"], UPDATE_WAIT_S)
            await self._set(location_id, status=READY, version=version, error_message=None)
            return await self._row(location_id)
        except Exception as exc:  # noqa: BLE001 — the row says why
            if not asked and _unreachable(exc):
                raise await self._put_back(location_id, prior, f"Update to {version} not started: "
                                                               f"{_unreachable_why(exc)}.") from exc
            logger.warning("elastic workers: update failed: %s", exc)
            await self._set(location_id, status=FAILED, error_message=f"Update to {version} failed: {exc}"[:300])
            raise
        finally:
            _WORKING.discard(location_id)

    async def update(self, location_id: str, version: Optional[str] = None) -> dict:
        """Update the runtime's image to *version* (default: this Host's) and wait for READY."""
        row, version = await self.claim_update(location_id, version)
        return await self.run_update(location_id, version, row["claimed_from"])

    # ── turn off ──

    async def claim_disable(self, location_id: str) -> dict:
        return await self._claim(location_id, DISABLING, (READY, FAILED))

    async def run_disable(self, location_id: str, prior: Optional[str] = None) -> None:
        """Delete the runtime (one found by name when the row has none recorded), then
        the row. The bucket and the role stay. A runtime another Host owns (``HOST_TAG``) is
        never deleted: only this Host's row goes. Without a recorded ARN only a runtime carrying
        this Host's id and this row's id is deleted (one this row created: an adopted runtime
        has its ARN recorded before it is tagged). An error before DeleteAgentRuntime is sent
        that says the account or AWS could not be reached puts the row back to *prior* (its
        status before ``claim_disable``) with why and raises ElasticUnreachable; any other
        leaves it ``failed``."""
        _WORKING.add(location_id)
        asked = False
        try:
            row = await self._row(location_id)
            acct = await self._account(row["account_ref"])
            region = row["region"]
            from hive.accounts import session_for
            session = await asyncio.to_thread(session_for, acct, region, "manage")
            ctl = await asyncio.to_thread(_control, session, region)
            mine = await asyncio.to_thread(_host_id)
            arn = ac.parse_runtime_arn(row.get("runtime_arn"))
            runtime_id = arn["runtime_id"] if arn else None
            if runtime_id is not None:
                tags = await asyncio.to_thread(_runtime_tags, ctl, arn["account"], arn["region"], runtime_id)
                owner = _owner(tags)
                if tags is None:
                    runtime_id = None           # gone already: nothing to delete
                elif owner is not None and owner != mine:
                    logger.warning("elastic workers: turning off leaves runtime %s to the SwarmAI that owns it "
                                   "(%s=%s); only this Host's row goes", runtime_id, HOST_TAG, owner[:16])
                    runtime_id = None
            else:
                # no ARN recorded (the enable stopped between create and record): only the
                # runtime this row created, carrying this Host's id and this row's, never
                # another one of the same name, nor one whose row tag alone matches
                account = await asyncio.to_thread(_account_of, session)
                found = await asyncio.to_thread(_find_runtime, ctl, account, region)
                runtime_id = found["agentRuntimeId"] if found and _ours(found) \
                    and _owner(found["tags"]) == mine and found["tags"].get(ROW_TAG) == location_id else None
            asked = True
            if runtime_id:
                try:
                    await asyncio.to_thread(lambda: ctl.delete_agent_runtime(agentRuntimeId=runtime_id))
                except Exception as exc:  # noqa: BLE001 — classified
                    if ac._error_code(exc) not in ac.NOT_FOUND_CODES:
                        raise
                await asyncio.to_thread(_wait_gone, ctl, runtime_id, DELETE_WAIT_S)
            conn = await self._conn()
            try:
                await conn.execute("DELETE FROM hive_instances WHERE id = ? AND carrier = ?", (location_id, AGENTCORE))
                await conn.commit()
            finally:
                await conn.close()
            logger.info("elastic workers: turned off (%s)", row.get("runtime_arn") or runtime_id)
        except Exception as exc:  # noqa: BLE001 — the row says why
            if not asked and _unreachable(exc):
                raise await self._put_back(location_id, prior, f"Turning off not started: "
                                                               f"{_unreachable_why(exc)}.") from exc
            logger.warning("elastic workers: turning off failed: %s", exc)
            await self._set(location_id, status=FAILED, error_message=f"Turning off failed: {exc}"[:300])
            raise
        finally:
            _WORKING.discard(location_id)

    async def disable(self, location_id: str) -> None:
        """Delete the runtime and the row (not the bucket)."""
        row = await self.claim_disable(location_id)
        await self.run_disable(location_id, row["claimed_from"])

    # ── standby ──

    async def target(self, account_ref: Optional[str], region: Optional[str]) -> tuple[str, Optional[str], str]:
        """(account row id, its AWS account id, region) Elastic Workers is turned on in,
        chosen as create_instance chooses an account; ElasticTargetError when there is none."""
        from hive import accounts as hive_accounts
        mode = hive_accounts.swarmai_account()
        if mode is not None:
            if account_ref not in (None, hive_accounts.SWARMAI_ROW_ID):
                raise ElasticTargetError(409, "Elastic Workers is turned on in the SwarmAI account.")
            await hive_accounts.ensure_swarmai_row(self.db_path)
            account_ref = hive_accounts.SWARMAI_ROW_ID
        elif account_ref == hive_accounts.SWARMAI_ROW_ID:
            raise ElasticTargetError(409, "The SwarmAI account is not connected: connect it in Settings > SwarmAI account.")
        conn = await self._conn()
        try:
            if account_ref is None:
                cur = await conn.execute("SELECT id FROM hive_accounts WHERE auth_method NOT IN (?, ?, ?)",
                                         (hive_accounts.MERGED_METHOD, hive_accounts.RECORD_METHOD,
                                          hive_accounts.SWARMAI_METHOD))
                ids = [r["id"] for r in await cur.fetchall()]
                if not ids:
                    raise ElasticTargetError(409, "Add an AWS account first.")
                chosen = chosen_account()
                if len(ids) > 1 and chosen not in ids:
                    raise ElasticTargetError(422, "Choose the AWS account for Elastic Workers "
                                                  "in Swarm Out › settings.")
                account_ref = chosen if len(ids) > 1 else ids[0]
            cur = await conn.execute("SELECT account_id, auth_method, default_region FROM hive_accounts WHERE id = ?",
                                     (account_ref,))
            acct = await cur.fetchone()
        finally:
            await conn.close()
        if not acct or acct["auth_method"] in (hive_accounts.MERGED_METHOD, hive_accounts.RECORD_METHOD):
            raise ElasticTargetError(404, "Account not found")
        return account_ref, acct["account_id"], region or (mode or {}).get("region") or acct["default_region"] or "us-east-1"

    def _try_once(self, key: str, version: str) -> bool:
        """True the first time *key* is repaired for *version* in this process."""
        if (key, version) in _STANDBY_TRIED:
            return False
        _STANDBY_TRIED.add((key, version))
        return True

    async def reconcile(self, retry: bool = False, adopt_legacy: bool = False) -> str:
        """Keep Elastic Workers on standby (design 2026-11-20-swarm-out-multi-carrier
        §6.8): update every Elastic Workers there is to this Host's build and repair a
        failed one once per process and version (*retry*: once more, an agent's round; a
        round that cannot reach the account changes nothing and spends no repair, ``_keep``);
        turn one on when there is none. While the person has turned it off (read again
        before every change: a round waits minutes on AWS) it turns off one that is still
        there: a turn-on or update that was running when the person said off ends ready,
        and only this round turns it off then. Nothing while a change is in progress, or
        while this version has no published image. One round at a time. *adopt_legacy*: the
        round is the person's own turn-on (PUT /api/hive/elastic/standby), so it may take over
        a runtime no Host owns; no other round does, unless the person's take-over still holds
        where it is used (``grant_take_over``: their round found a change running). Returns
        what it did, for the log, the agent and the tests."""
        async with _ROUND_LOCK:
            return await self._round(retry, adopt_legacy)

    async def _round(self, retry: bool, adopt_legacy: bool = False) -> str:
        if not standby_on():
            return await self._off()
        await _warm()
        version = _host_version()           # the image tag of this Host's build
        rows = []
        for r in await self.rows():
            if _abandoned(r):
                r = await self._settle(r, await self._live(r))   # what a quit SwarmAI left
                if r is None:
                    continue
            rows.append(r)
        if any(r["id"] in _WORKING or r.get("status") in TRANSIENT for r in rows):
            return "busy"
        if not rows:
            # one Elastic Workers is the standby: only when there is none anywhere
            try:
                account_ref, account, region = await self.target(None, None)
            except ElasticTargetError as exc:
                return f"no target: {exc}"
            # an account added with access keys counts once its credentials answered STS
            # in a verify (routers/hive.verify_account writes verified_at then, even when a
            # later permission check fails); the SwarmAI account is verified by
            # core/aws_account and its row never has verified_at
            acct = await self._account(account_ref)
            from hive import accounts as hive_accounts
            if acct.get("auth_method") != hive_accounts.SWARMAI_METHOD and not acct.get("verified_at"):
                return "no target: the AWS account is not verified yet"
            reason = await self.refusal(account, region)
            if reason:
                return f"refused: {reason}"
            try:
                # building: on the version's image now, the build's once made
                target, why, _ = await self._image_for(acct, account, region, version)
            except ElasticUnreachable as exc:   # cannot tell now: the next round
                return f"not now: {exc}"
            if target is None:
                return f"no image for {version}" + (f": {why}" if why else "")
            if not standby_on():
                return "off"
            try:
                row = await self.claim(account_ref, region, target)
            except ElasticRefused as exc:   # nothing was made: say why (a missing permission)
                return f"refused: {exc}"
            try:
                await self.provision(row["id"], adopt_legacy)
            except ElasticOwnedElsewhere as exc:    # the row is failed and says why
                return f"refused: {exc}"
            return "enabled"
        did = []
        for row in rows:
            did.append(await self._keep(row, version, retry, adopt_legacy))
        return "; ".join(did)

    async def _off(self) -> str:
        """Standby is off: turn off each Elastic Workers still there that nothing is
        changing (one being changed is turned off by a later round, once it ends). A row
        left changing with no task holding it (SwarmAI quit meanwhile) is first settled
        from the runtime's live state, as a standby round does, so it is turned off too."""
        did = []
        for row in await self.rows():
            if row["id"] in _WORKING:
                continue
            if row.get("status") in TRANSIENT:
                if not _abandoned(row):
                    continue            # another live SwarmAI is changing it
                row = await self._settle(row, await self._live(row))
                if row is None:
                    continue
            if row.get("status") not in (READY, FAILED):
                continue
            try:
                claimed = await self.claim_disable(row["id"])
            except Exception as exc:  # noqa: BLE001 — changed meanwhile: the next round
                logger.info("elastic workers off: %s not claimed (%s)", row["id"][:8], type(exc).__name__)
                continue
            try:
                await self.run_disable(row["id"], claimed["claimed_from"])
            except ElasticUnreachable as exc:   # the row is as it was: the next round
                logger.info("elastic workers off: %s not turned off now (%s)", row["id"][:8], exc)
                continue
            did.append(row["id"][:8])
        return f"turned off {', '.join(did)}" if did else "off"

    async def _own_image(self, acct: dict, account: Any, region: Any,
                         version: str) -> tuple[Optional[str], Optional[str]]:
        """Make an image of this Host's build (*version*: its tag) reachable when nobody
        published one, else take the released one nearest to it. ``(tag, why)``:

        - ``(version, None)``: the configured repository now holds the build's image (the
          released repository holds it, or the Host pushed it to SwarmAI's own one).
        - ``(bare version, why)``: the build's image cannot be had (*why*), and the released
          repository holds the Host's version: a setting SwarmAI made goes back to it
          (``_target``'s rule, the build's image else the version's, applied to the released
          repository: the version's image of another build is what a Host from changed source
          runs).
        - ``(None, why)``: neither. *why* says why the build's image could not be made (the
          same every round: hive/host_artifacts keeps it per target, so nothing is built
          twice), or is "" when nothing is SwarmAI's to build here (the Host knows no build of
          its own, or IMAGE_SETTING names a repository the person chose, which is used as it
          is), and the round says what it said before.

        ``host_artifacts.Building``: the Host is making it in the background (the first ask
        starts it; a later round takes it). Builds only into SwarmAI's own repository: with
        IMAGE_SETTING unset (the released image) or set by SwarmAI (``MANAGED_IMAGE_SETTING``).
        The released repository is asked before a reason kept from an earlier try, so a
        release published meanwhile is taken at once. Every AWS call uses *acct*'s session
        (the account from Settings)."""
        from core import build_identity
        from hive import host_artifacts
        want = build_identity.current_id()
        bare = build_identity.display_version(version)
        if want is None or bare == version:
            return None, ""
        if not ac.ACCOUNT_RE.fullmatch(str(account or "")) or not ac.REGION_RE.fullmatch(str(region or "")):
            return None, ""
        configured, managed = configured_image(), _managed_image()
        if configured is None or (configured != RELEASED_IMAGE and configured != managed):
            return None, ""                 # unreadable, or the person's own repository
        # SwarmAI's own repository is set (with the released one set, _target asked it already)
        ours = configured != RELEASED_IMAGE
        if ours and await _back_to_released(version):
            return version, None
        why = host_artifacts.reason("image", account, region, version) \
            or await self._build_own(acct, account, region, bare, want, configured)
        if why is None:
            return version, None
        if ours and await _back_to_released(bare):
            return bare, why
        return None, why

    async def _build_own(self, acct: dict, account: Any, region: Any, bare: str, want: str,
                         configured: str) -> Optional[str]:
        """The image of build *want* of *bare* pushed to SwarmAI's own repository and the
        setting pointed at it (None), or why it cannot be (``host_artifacts.image``);
        ``host_artifacts.Building`` while it is being made."""
        from hive import host_artifacts
        from hive.accounts import session_for
        try:
            session = await asyncio.to_thread(session_for, acct, str(region), "manage")
        except Exception as exc:  # noqa: BLE001 — named in the reason (tried again next round)
            return f"the AWS account from Settings could not be used ({type(exc).__name__})"
        try:
            uri = await host_artifacts.image(session, str(account), str(region), bare, want)
        except host_artifacts.Unavailable as exc:
            return str(exc)                 # host_artifacts.Building goes to the round
        if configured != uri:
            await asyncio.to_thread(_point_image_at, uri)
        return None

    async def _image_for(self, acct: dict, account: Any, region: Any,
                         version: str) -> tuple[Optional[str], Optional[str], Optional[str]]:
        """The image tag Elastic Workers can run for this Host's tag *version*, every one
        confirmed in its registry: ``(tag or None, why, building)``. ``_target`` first (the
        build's image, else the version's, in the configured repository); when that is not
        the build's own, ``_own_image`` (made by the Host, or the released one). *why*: why
        the build's image cannot be had ("" or None: nothing to say); *building*: what the
        Host is making in the background (not a failure: a later round takes it). Raises
        ElasticUnreachable when the registry cannot be asked now."""
        from hive import host_artifacts
        target = await _target(account, region, version, await _read_session(acct, str(region)))
        why = building = None
        if target != version:
            try:
                own, why = await self._own_image(acct, account, region, version)
            except host_artifacts.Building as exc:
                own, why, building = None, "", str(exc)
            if own is not None:
                target = own
        return target, why, building

    async def _say_once(self, row: dict, why: Optional[str]) -> None:
        """*why* on the row (its status unchanged), unless it already says so."""
        if why and row.get("error_message") != why:
            await self._set(row["id"], error_message=why[:300])
            row["error_message"] = why[:300]

    async def _clear_unreachable(self, row: dict) -> None:
        """The row's error_message cleared when it is an ElasticUnreachable's (UNREACHABLE_NOTE)
        and this round has nothing to say against it: the account answered, or nothing is to be
        changed. Any other message stays."""
        if UNREACHABLE_NOTE in (row.get("error_message") or ""):
            await self._set(row["id"], error_message=None)
            row["error_message"] = None

    async def _keep(self, row: dict, version: str, retry: bool, adopt_legacy: bool = False) -> str:
        """One Elastic Workers kept at *version* (this Host's image tag), or repaired once.
        With no image of this Host's build published, the Host makes one (``_own_image``) and
        the runtime moves to it, or to the released image of the Host's version when it cannot;
        when neither, a runtime already at the Host's version keeps its image, one at another
        version moves to the version's image, and the row says why.

        A round that cannot ask the registry or reach the account now (ElasticUnreachable,
        raised before AWS was asked to change anything) leaves the row's status and version as
        they are, says why on it, and spends no repair: the next round tries again. A repair
        (once per account and Host version in this process, *retry*: once more) moves a failed
        runtime only to an image confirmed here (``_image_for``), else to the image it ran (the
        row's version, pinned again by ``run_update``); a failed row with no runtime is turned
        off and on again.

        Every round first reads the row's runtime (``_seen``; a failed row only while its
        repair is still to be tried), so a row is never kept ready on its own word: a runtime
        gone from AWS fails the row with its ARN cleared and the repair turns Elastic Workers
        on again (refused, nothing deleted, when another Host owns the account's runtime); a
        runtime another Host owns fails the row with why and spends no repair; a ready row's
        runtime no Host owns is tagged as this Host's (``_stamp``). A failed row with no runtime
        while another Host owns the account's runtime (``_account_owner``) stays failed with
        why and spends no repair: once that runtime is gone, the repair turns Elastic Workers on
        here. So does one no Host owns, unless the round is the person's turn-on
        (*adopt_legacy*), whose repair takes it over. A read that cannot be made leaves the
        row as it is."""
        from core import build_identity
        current = (row.get("version") or "").removeprefix("v")
        status = row.get("status")
        if status not in (READY, FAILED):
            return f"left {status}"
        # by account, not row: turning on again makes a new row, which must not count as
        # never tried
        key = f"repair:{row['account_ref']}"
        if retry and status == FAILED:
            _STANDBY_TRIED.discard((key, version))
        arn = ac.parse_runtime_arn(row.get("runtime_arn"))
        if arn is not None and (status == READY or (key, version) not in _STANDBY_TRIED):
            # the runtime itself, every round (two reads): a row is never kept ready on its word
            seen, owner = await self._seen(row, arn)
            if seen == "gone":
                logger.warning("elastic workers: runtime %s is no longer in AWS", arn["runtime_id"])
                if not await self._set_if(row["id"], status, status=FAILED, runtime_arn=None,
                                          error_message=GONE_NOTE):
                    return "busy"       # changed meanwhile (a person's turn-off): the next round
                row.update(status=FAILED, runtime_arn=None, error_message=GONE_NOTE)
                status, arn = FAILED, None
                if retry:
                    _STANDBY_TRIED.discard((key, version))
            elif seen == "other":
                why = _owned_elsewhere(owner, await asyncio.to_thread(_host_id))
                if status != FAILED or row.get("error_message") != why[:300]:
                    if not await self._set_if(row["id"], status, status=FAILED, error_message=why[:300]):
                        return "busy"
                return f"failed: {why}"     # nothing this Host may change helps: no repair
            elif seen == "legacy" and status == READY:
                await self._stamp(row, arn)
        if status == FAILED and arn is None:
            # turning on again would only be refused while another Host owns the account's
            # runtime: say so, spend no repair, and turn on by itself once it is gone
            held, other = await self._account_owner(row)
            if held == "other" or (held == "legacy" and not (adopt_legacy or _take_over_granted())):
                why = (_owned_elsewhere(other, await asyncio.to_thread(_host_id)) if held == "other"
                       else _legacy_refusal())[:300]
                if row.get("error_message") != why and not await self._set_if(row["id"], FAILED, error_message=why):
                    return "busy"
                return f"failed: {why}"
        if status == FAILED and (key, version) in _STANDBY_TRIED:
            return "repair tried"
        if status == READY and current == version:
            await self._clear_unreachable(row)      # nothing to change: an earlier note is stale
            return "ready"
        account = arn["account"] if arn else None
        region = arn["region"] if arn else row.get("region")
        if status == FAILED and arn is None:
            return await self._turn_on_again(row, key, version, current, adopt_legacy)
        try:
            target, why, building = await self._image_for(
                await self._account(row["account_ref"]), account, region, version)
        except ElasticUnreachable as exc:
            await self._say_once(row, str(exc))
            return f"{status} at {current}: {exc}"
        await self._clear_unreachable(row)          # the registry answered
        if status == READY:
            await self._say_once(row, why)
            if building and (target is None or build_identity.display_version(current) == target):
                return f"ready at {current}: {building}"
            if target is None:
                return f"no image for {version}" + (f": {why}" if why else "")
            if target != version and build_identity.display_version(current) == target:
                return f"ready at {current}: no image for {version}" + (f": {why}" if why else "")
            if not standby_on():
                return "off"
            try:
                await self.update(row["id"], target)
            except ElasticUnreachable as exc:   # put back ready by run_update
                return f"ready at {current}: {exc}"
            return "updated"
        fix = target or current     # never a tag nobody confirmed: else the image it ran
        if not fix:
            return f"no image for {version}" + (f": {why}" if why else "")
        if not standby_on():
            return "off"
        self._try_once(key, version)
        try:
            await self.update(row["id"], fix)
        except ElasticUnreachable as exc:   # put back failed by run_update: not a try
            _STANDBY_TRIED.discard((key, version))
            return f"failed at {current}: {exc}"
        return "repaired"

    async def _turn_on_again(self, row: dict, key: str, version: str, current: str,
                             adopt_legacy: bool = False) -> str:
        """The repair of a failed row with no runtime: turn it off, then on again. A step that
        meets an unreachable account (``_unreachable``: turning off puts the row back failed,
        a turn-on that made no runtime leaves its new row failed) is not counted as the try."""
        if not standby_on():
            return "off"
        self._try_once(key, version)
        try:
            await self.disable(row["id"])
            if not standby_on():        # turned off while the failed row was being removed
                return "off"
            try:
                new = await self.claim(row["account_ref"], row["region"])
            except ElasticUnreachable:
                raise
            except ElasticRefused as exc:   # nothing was made: say why (a missing permission)
                return f"refused: {exc}"
            try:
                await self.provision(new["id"], adopt_legacy)
            except ElasticOwnedElsewhere as exc:    # the new row is failed and says why: not
                _STANDBY_TRIED.discard((key, version))      # a try (on once that runtime is gone)
                return f"refused: {exc}"
        except Exception as exc:  # noqa: BLE001 — classified
            if not _unreachable(exc):
                raise
            _STANDBY_TRIED.discard((key, version))
            return f"failed at {current}: {_unreachable_why(exc)}"
        return "enabled again"

    # ── state ──

    async def refusal(self, account: Any, region: Any) -> Optional[str]:
        """Why Elastic Workers cannot be turned on in *account* / *region*, or None: no
        image configured, an image this account cannot pull, an SDK that cannot carry the
        size. No AWS call (the account id is checked against STS before anything is made)."""
        if not ac.ACCOUNT_RE.fullmatch(str(account or "")):
            return "The AWS account's id is not known: verify the account first."
        if not ac.REGION_RE.fullmatch(str(region or "")):
            return f"Not an AWS region: {str(region)[:40]!r}."
        await _warm()
        try:
            image_location(configured_image(), str(account), str(region), _host_version())
            from core import executors
            await executors.run_in("elastic_probe", _check_sdk)
        except ElasticRefused as exc:
            return str(exc)
        return None

    async def status(self, target: Optional[tuple[Any, Any]] = None) -> dict[str, Any]:
        """What Swarm Out › settings shows: whether it can be turned on in *target* (account id,
        region) and why not, and each Elastic Workers with its runtime's live state. A
        transient status no task here holds is settled from that live state. Versions are
        shown as versions; whether a runtime is up to date compares its image tag with the
        one of this Host's build."""
        from core import build_identity
        await _warm()
        host = _host_version()
        reason = (await self.refusal(*target) or _PERMISSION_GAP.get((str(target[0]), str(target[1])))) \
            if target else (None if configured_image() else NO_IMAGE)
        out = []
        for row in await self.rows():
            live = await self._live(row)
            if _abandoned(row):
                row = await self._settle(row, live)
                if row is None:
                    continue
            image = live.get("image_version")
            from core import executors
            open_runs = await executors.run_in("elastic_probe", ac._active_sessions, row["id"])
            out.append({"id": row["id"], "name": row["name"], "account_ref": row["account_ref"],
                        "region": row["region"], "status": row["status"], "error_message": row.get("error_message"),
                        "runtime_status": live.get("runtime_status"),
                        "image_version": build_identity.display_version(image),
                        "up_to_date": image is not None and image.removeprefix("v") == host,
                        "open_runs": open_runs, "working": row["id"] in _WORKING})
        return {"host_version": build_identity.display_version(host), "can_enable": reason is None,
                "reason": reason, "size": dict(SIZE),
                "hives": out}

    async def _settle(self, row: dict, live: dict) -> Optional[dict]:
        """A transient status no task here holds (SwarmAI quit or the task died), settled
        from the runtime's live state; None when the row is gone (a turn-off that deleted
        the runtime). The write applies only if the row is still in the status read, so a
        claim made meanwhile is never overwritten."""
        rs, status = live.get("runtime_status"), row["status"]
        if status == DISABLING and rs == "NOT_FOUND":
            conn = await self._conn()
            try:
                await conn.execute("DELETE FROM hive_instances WHERE id = ? AND carrier = ? AND status = ?",
                                   (row["id"], AGENTCORE, DISABLING))
                await conn.commit()
            finally:
                await conn.close()
            return None
        if rs == "READY" and status != DISABLING:
            to, why = READY, None
        elif rs in ("CREATE_FAILED", "UPDATE_FAILED"):
            to, why = FAILED, live.get("failure_reason")
        elif rs == "NOT_FOUND":
            to, why = FAILED, "The runtime is no longer in AWS: turn Elastic Workers off and on again."
        elif status == ENABLING and not row.get("runtime_arn"):
            to, why = FAILED, "Turning on was interrupted (SwarmAI stopped): turn it off, then on again."
        elif status == DISABLING and (rs == "READY" or not row.get("runtime_arn")):
            to, why = FAILED, "Turning off was interrupted (SwarmAI stopped): turn it off again."
        else:
            return row          # still changing in AWS, or not readable now: shown as it is
        conn = await self._conn()
        try:
            await conn.execute("UPDATE hive_instances SET status = ?, error_message = ?, updated_at = ? "
                               "WHERE id = ? AND carrier = ? AND status = ?",
                               (to, why, _now(), row["id"], AGENTCORE, status))
            await conn.commit()
        finally:
            await conn.close()
        return await self._row(row["id"])

    async def _seen(self, row: dict, arn: dict) -> tuple[str, Optional[str]]:
        """The row's runtime as AWS has it now: ``("gone", None)`` (GetAgentRuntime answers not
        found), ``("other", host id)`` (another Host owns it), ``("mine", id)``, ``("legacy",
        None)`` (no Host owns it), or ``("unknown", None)`` when it cannot be read now (the row
        is then left as it is). Two reads with the kept read session, on the elastic_probe pool."""
        from core import executors

        def read() -> Optional[dict]:
            ctl = self._sessions.client(session, ac.CONTROL_SERVICE, arn["region"], 60)
            try:
                ctl.get_agent_runtime(agentRuntimeId=arn["runtime_id"])
            except Exception as exc:  # noqa: BLE001 — classified
                if ac._error_code(exc) in ac.NOT_FOUND_CODES:
                    return None
                raise
            return _runtime_tags(ctl, arn["account"], arn["region"], arn["runtime_id"])
        try:
            acct = await self._account(row["account_ref"])
            session = await self._sessions.session(row["id"], acct, arn["region"], "read")
            tags = await executors.run_in("elastic_probe", read)
            mine = await asyncio.to_thread(_host_id)
        except Exception as exc:  # noqa: BLE001 — not known now: the row stays as it is
            logger.info("elastic workers: runtime %s not read (%s)", arn["runtime_id"],
                        ac._error_code(exc) or type(exc).__name__)
            return "unknown", None
        if tags is None:
            return "gone", None
        owner = _owner(tags)
        if owner is None:
            return "legacy", None
        return ("mine" if owner == mine else "other"), owner

    async def _account_owner(self, row: dict) -> tuple[str, Optional[str]]:
        """Whose the account's runtime of Elastic Workers' name is, for a row with none of its
        own: ``("other", host id)`` when another Host's, ``("legacy", None)`` when no Host's
        (made before ``HOST_TAG``), ``("free", None)`` when there is none (or one SwarmAI did
        not make: the turn-on refuses it) or it is this Host's, ``("unknown", None)`` when it
        cannot be read now.
        Reads only (ListAgentRuntimes, ListTagsForResource), with the kept read session."""
        from core import executors
        try:
            acct = await self._account(row["account_ref"])
            account, region = str(acct.get("account_id") or ""), str(row.get("region") or "")
            if not ac.ACCOUNT_RE.fullmatch(account) or not ac.REGION_RE.fullmatch(region):
                return "unknown", None
            session = await self._sessions.session(row["id"], acct, region, "read")
            found = await executors.run_in("elastic_probe", lambda: _find_runtime(
                self._sessions.client(session, ac.CONTROL_SERVICE, region, 60), account, region))
            mine = await asyncio.to_thread(_host_id)
        except Exception as exc:  # noqa: BLE001 — not known now: the repair decides as before
            logger.info("elastic workers: the account's runtime not read (%s)",
                        ac._error_code(exc) or type(exc).__name__)
            return "unknown", None
        if not found or not _ours(found):
            return "free", None
        owner = _owner(found.get("tags"))
        if owner is None:
            return "legacy", None
        return ("other", owner) if owner != mine else ("free", None)

    async def _stamp(self, row: dict, arn: dict) -> None:
        """Tag the runtime a ready row uses, which no Host owns yet (made before ``HOST_TAG``), as
        this Host's and this row's: a later Host then sees it is taken. A write that fails is
        logged and tried again next round."""
        try:
            acct = await self._account(row["account_ref"])
            from hive.accounts import session_for
            session = await asyncio.to_thread(session_for, acct, arn["region"], "manage")
            ctl = await asyncio.to_thread(_control, session, arn["region"])
            mine = await asyncio.to_thread(_host_id)
            await asyncio.to_thread(lambda: ctl.tag_resource(resourceArn=row["runtime_arn"],
                                                             tags={HOST_TAG: mine, ROW_TAG: row["id"]}))
            logger.info("elastic workers: runtime %s tagged as this Host's (%s)", arn["runtime_id"], mine)
        except Exception as exc:  # noqa: BLE001 — the next round tries again
            logger.info("elastic workers: runtime %s not tagged (%s)", arn["runtime_id"],
                        ac._error_code(exc) or type(exc).__name__)

    async def _live(self, row: dict) -> dict[str, Any]:
        arn = ac.parse_runtime_arn(row.get("runtime_arn"))
        if arn is None:
            return {}
        # what GET /api/hive/elastic shows on every look: the session kept (LocationSessions,
        # resolved on elastic_session), the control-plane client kept with it, the read on
        # the elastic_probe pool; never the default executor
        from core import executors
        try:
            acct = await self._account(row["account_ref"])
            session = await self._sessions.session(row["id"], acct, arn["region"], "read")
            rt = await executors.run_in("elastic_probe", lambda: self._sessions.client(
                session, ac.CONTROL_SERVICE, arn["region"], 60).get_agent_runtime(agentRuntimeId=arn["runtime_id"]))
        except Exception as exc:  # noqa: BLE001 — shown as not known
            code = ac._error_code(exc)
            if code in ac.NOT_FOUND_CODES:
                return {"runtime_status": "NOT_FOUND"}
            logger.info("elastic workers: runtime state not read (%s)", code or type(exc).__name__)
            return {}
        uri = ((rt.get("agentRuntimeArtifact") or {}).get("containerConfiguration") or {}).get("containerUri")
        return {"runtime_status": rt.get("status"), "image_version": ac._image_tag(uri),
                "failure_reason": str(rt.get("failureReason") or "")[:300] or None}


async def run_standby_round(db_path: Path, adopt_legacy: bool = False) -> str:
    """One standby round now, a failed repair tried once more: the agent's way to turn the
    Elastic Workers on or repair it without waiting for the loop (POST
    /api/swarm-out/elastic/standby), and the person's switch turned on (PUT
    /api/hive/elastic/standby off to on, *adopt_legacy*: the person's own turn-on, which may
    take over a runtime no Host owns, granted until a turn-on uses it: ``grant_take_over``).
    Nothing while the person has turned it off."""
    if adopt_legacy:
        grant_take_over()
    try:
        did = await ElasticHive(db_path).reconcile(retry=True)      # takes the grant
    except Exception as exc:  # noqa: BLE001 — the row says why
        did = f"failed: {type(exc).__name__}"
    LAST_STANDBY.update(at=_now(), did=did)
    return did


async def run_standby_loop(db_path: Path) -> None:
    """``ElasticHive.reconcile`` at once and then every STANDBY_EVERY_S (main.py, the
    desktop Host only). Never raises: a failed round is logged and the next one runs."""
    elastic = ElasticHive(db_path)
    while True:
        try:
            did = await elastic.reconcile()
            LAST_STANDBY.update(at=_now(), did=did)
            if did not in ("ready", "off", "busy"):
                logger.info("elastic workers standby: %s", did)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 — the row says why; tried again next round
            LAST_STANDBY.update(at=_now(), did=f"failed: {type(exc).__name__}")
            logger.warning("elastic workers standby: the round failed (%s)", type(exc).__name__)
        await _sleep(STANDBY_EVERY_S)
