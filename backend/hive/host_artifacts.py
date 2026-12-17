"""The Hive artifacts of the Host's own build, made by the Host when nobody published them.

Every Hive follows the Host's build (core/hive_idle for EC2, core/carriers/ssh for an SSH
machine, the Elastic Workers standby round in hive/agentcore_provisioner). A Host on a
released build finds its build's package in the GitHub release and its Elastic image in
the released repository, and nothing here runs. A Host built from a source checkout (a
developer's) runs a build nobody published: this module is the one place that makes its
artifacts, from the checkout that build came from (``core.build_identity.source_root``).

Making one takes minutes, so it never runs inside the call that asks for it: the first ask
starts it in the background and hears ``Building``; an ask after it ended gets the artifact,
or ``Unavailable`` with the reason. A dispatch's wake, an update and a standby round therefore
never wait on a build (the follows try again: hive_idle after its backoff, the SSH follow and
the standby round at their next look).

- ``package(version, want)`` -> ``(bytes, build info)`` of the Hive package of build *want*,
  when the checkout's ``dist/`` holds it; else a build is started there with
  ``hive/release.sh --no-upload --fresh-frontend <version>``: the default seed (never
  ``--with-live-ddd``), the frontend built again from the checkout, and no S3 upload of its own (the caller uploads it with the account from Settings:
  hive/provisioner._sync_release_to_s3). ``Unavailable`` when it cannot be made: this Host
  runs on Windows or has no bash, it has no source checkout, its checkout is no longer at build
  *want* or holds files that are not part of it (untracked under the packaged directories),
  or release.sh failed.
- ``image(session, account, region, version, want)`` -> the private repository (no tag) that
  holds the Elastic image ``<version>-b<want>``: ``MANAGED_REPO`` in that account and region,
  created when missing, its login token from *session* (the Settings account's), the image
  built and pushed by the package's own ``hive/agentcore/build_image.sh`` with docker or
  finch; ``Building`` while that runs. ``Unavailable`` when it cannot: a China region, Windows
  or no bash, no container tool, no package of the build, no ECR permission, or the build or
  push failed.
- ``reason(kind, *key)`` / ``package_reason(version, want)`` -> why that target could not be
  made, or None; ``package_expires(version, want)`` -> whether that reason runs out;
  ``building(kind, *key)`` -> whether a build of it is under way.
- ``settle()`` -> waits for every build under way (tests, shutdown).

**Once per target.** A target that could not be made keeps its reason (``_FAILED``): for the
life of the process when it is a fact of this Host that no retry changes (Windows, no bash,
no checkout, a checkout at another build, a China region), else for ``RETRY_AFTER_S`` (a
failed build, an ECR refusal the person may fix, a tool installed later), or
``EXPIRED_LOGIN_RETRY_S`` when build_image.sh named an expired login to the base image's
registry (the person's one logout command fixes it). Meanwhile nothing
is tried again: the follows read ``package_reason`` and leave a Hive at the Host's version
alone, its row saying why (written by the update that met it). A new Host build is another
target.

Every subprocess runs off the event loop (``asyncio.to_thread``), from an argument list
(no shell), with a wall-clock timeout and without the environment's ``AWS_*`` variables:
nothing here reaches AWS with a local profile or default credentials. The registry password
goes to the container tool on stdin only, and the login is removed again (``logout``) once
the push ended, whatever its outcome.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import logging
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

#: the account's private ECR repository the Host pushes the Elastic image of its build to
#: (core/aws_permissions.ELASTIC_IMAGE_REPO grants exactly this one)
MANAGED_REPO = "swarmai-hive"
#: hive/release.sh can build the frontend first (npm run build): minutes
PACKAGE_TIMEOUT_S = 30 * 60
#: build_image.sh builds a linux/arm64 image with Chromium in it, then pushes it
IMAGE_TIMEOUT_S = 60 * 60
LOGIN_TIMEOUT_S = 120
GIT_TIMEOUT_S = 60
#: how long a reason that a retry may change is kept before the target is tried again
RETRY_AFTER_S = 6 * 3600
#: build_image.sh's exit code for a login to the public base image's registry that the
#: registry refuses (an expired token): the person fixes it with one logout command, so the
#: image is tried again after EXPIRED_LOGIN_RETRY_S instead of RETRY_AFTER_S
EXPIRED_LOGIN_EXIT = 3
EXPIRED_LOGIN_RETRY_S = 5 * 60
#: the files of hive/agentcore build_image.sh needs, taken from the package itself
AGENTCORE_FILES = ("build_image.sh", "Dockerfile", "supervisor.py")
#: the directories hive/release.sh packages from the checkout (and the build identity covers)
PACKAGED = ("backend", "hive", "desktop")
_DENIED = ("AccessDenied", "AccessDeniedException", "UnauthorizedOperation", "UnrecognizedClientException")

#: (kind, *key) -> (why it could not be made, when it may be tried again: None = never in
#: this process)
_FAILED: dict[tuple, tuple[str, Optional[float]]] = {}
#: (kind, *key) -> the background build of it (kept referenced until it ends)
_TASKS: dict[tuple, asyncio.Task] = {}
#: ("image", account, region, tag) -> the repository that holds it, once pushed
_DONE: dict[tuple, str] = {}
_LOCKS: dict[str, tuple[Any, asyncio.Lock]] = {}


class Unavailable(RuntimeError):
    """The artifact of the Host's build cannot be made here; the message says why and is
    safe to show (no credential, no address beyond the account's own repository)."""


class Building(Exception):
    """This Host is making the artifact now (in the background): ask again later."""


def _key(kind: str, *key: Any) -> tuple:
    return (kind, *(str(k) for k in key))


def _now() -> float:
    return time.time()


def reason(kind: str, *key: Any) -> Optional[str]:
    """Why that target could not be made, while that is still the answer, else None."""
    k = _key(kind, *key)
    got = _FAILED.get(k)
    if got is None:
        return None
    why, until = got
    if until is not None and _now() >= until:
        _FAILED.pop(k, None)
        return None
    return why


def package_reason(version: str, want: Optional[str]) -> Optional[str]:
    """Why the package of build *want* of *version* could not be made, or None (not tried,
    made, being made, or its reason has run out)."""
    return reason("package", version, want) if want else None


def package_expires(version: str, want: Optional[str]) -> bool:
    """Whether the reason the package of build *want* could not be made runs out (a retry may
    change it: a failed build, untracked files), so a follow that keeps a machine as tried for
    good (the SSH carrier's) must not count this try."""
    got = _FAILED.get(_key("package", version, want)) if want else None
    return got is not None and got[1] is not None


def building(kind: str, *key: Any) -> bool:
    task = _TASKS.get(_key(kind, *key))
    return task is not None and not task.done()


class _ExpiredLogin(str):
    """A build failure build_image.sh named as an expired login to the base image's
    registry (``EXPIRED_LOGIN_EXIT``): its text carries the fix."""


def _fail(key: tuple, why: str, permanent: bool = False,
          retry_after: float = RETRY_AFTER_S) -> Unavailable:
    _FAILED[key] = (why, None if permanent else _now() + retry_after)
    logger.warning("host_artifacts: %s %s cannot be made: %s", key[0], " ".join(key[1:]), why)
    return Unavailable(why)


def _lock(kind: str) -> asyncio.Lock:
    """One build of *kind* at a time, per event loop (a lock is bound to the loop it waits on)."""
    loop = asyncio.get_running_loop()
    held = _LOCKS.get(kind)
    if held is None or held[0] is not loop:
        held = _LOCKS[kind] = (loop, asyncio.Lock())
    return held[1]


def _start(key: tuple, coro) -> None:
    """Run *coro* in the background as the build of *key*; one that raises is recorded as
    that target's reason (never lost silently)."""
    async def guarded():
        try:
            await coro
        except Unavailable:
            pass                                  # already recorded
        except Exception as e:  # noqa: BLE001 — recorded as the reason, tried again later
            _fail(key, f"building it failed ({type(e).__name__})")
    _TASKS[key] = asyncio.ensure_future(guarded())


async def settle() -> None:
    """Wait for every build under way."""
    while any(not t.done() for t in _TASKS.values()):
        await asyncio.gather(*[t for t in _TASKS.values() if not t.done()], return_exceptions=True)


def dist_dirs() -> list[Path]:
    """Where packages hive/release.sh built for this Host are: ``dist/`` of the source
    checkout its build comes from, and of the tree the backend runs from (the same for a
    Host started from source)."""
    from config import _PROJECT_ROOT
    from core import build_identity
    out: list[Path] = []
    for root in (build_identity.source_root(), Path(_PROJECT_ROOT)):
        if root is not None and (root / "dist") not in out:
            out.append(root / "dist")
    return out


def _clean_env(**extra: str) -> dict[str, str]:
    """This process's environment without any ``AWS_*`` variable (no profile, no keys)."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("AWS_")}
    env.update(extra)
    return env


#: a container build tool's own words that a step failed: they repeat the step's command and
#: say nothing of why (the why is what the step printed before them)
_STEP_FAILED = ("did not complete successfully", "failed to solve")
#: a build tool's step prefix ("#11 217.2 "): the step and the seconds, not the message
_STEP_PREFIX = re.compile(r"^#\d+ (?:\d+\.\d+ )?")


def _tail(text: str, limit: int = 400) -> str:
    """Why a tool failed, in one line: its last ERROR line that is not the build tool saying
    a step failed, else the last two WARN lines (a step that gave up on a download warns,
    then fails), else the last ERROR line, else the last line."""
    lines = [_STEP_PREFIX.sub("", ln.strip()) for ln in (text or "").splitlines() if ln.strip()]
    errors = [ln for ln in lines if "ERROR" in ln]
    own = [ln for ln in errors if not any(s in ln for s in _STEP_FAILED)]
    warned = [ln for ln in lines if "WARN" in ln and not any(s in ln for s in _STEP_FAILED)]
    picked = own[-1:] or warned[-2:] or errors[-1:] or lines[-1:] or [""]
    return " | ".join(picked)[:limit]


def _no_shell() -> Optional[str]:
    if os.name == "nt":
        return "this Host runs on Windows, where SwarmAI's bash build scripts cannot run"
    if shutil.which("bash") is None:
        return "this Host has no bash to run SwarmAI's build scripts"
    return None


# ── the Hive package ─────────────────────────────────────────────────────────

def _untracked(root: Path) -> tuple[Optional[list[str]], Optional[str]]:
    """(untracked files under the packaged directories, None) or (None, why they could not
    be listed). Blocking."""
    try:
        r = subprocess.run(["git", "-C", str(root), "ls-files", "--others", "--exclude-standard", "-z", "--",
                            *PACKAGED], capture_output=True, text=True, timeout=GIT_TIMEOUT_S,
                           env=_clean_env(LC_ALL="C"), stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        return None, f"git could not list the checkout's files ({type(e).__name__})"
    if r.returncode != 0:
        return None, f"git could not list the checkout's files: {_tail(r.stderr)}"
    return [p for p in r.stdout.split("\0") if p], None


def _checkout_for(want: str) -> tuple[Optional[Path], Optional[str], bool]:
    """(the checkout to build *want* in, None, _) or (None, why not, whether that stays so
    for this process). Blocking (git calls)."""
    why = _no_shell()
    if why:
        return None, why, True
    from core import build_identity
    root = build_identity.source_root()
    if root is None:
        return None, ("this Host has no source checkout of its build (an installed release "
                      "or a build whose checkout is gone)"), True
    try:
        got = build_identity._tool().compute(root)["id"]
    except Exception as e:  # noqa: BLE001 — named in the reason
        return None, f"the build identity of the checkout {root} could not be computed ({type(e).__name__})", False
    if got != want:
        return None, (f"the checkout {root} is at build {got} now, not this Host's build {want}: "
                      "a build of it is not this Host's (build the Host from it again to follow)"), True
    # untracked files would go into the package without changing its build id: a package of
    # "this build" must hold nothing the Host's own build was not checked to be
    files, why = _untracked(root)
    if why:
        return None, why, False
    if files:
        shown = ", ".join(files[:3]) + (f" and {len(files) - 3} more" if len(files) > 3 else "")
        return None, (f"the checkout {root} holds files that are not part of build {want} "
                      f"(untracked: {shown}); commit or remove them, and the next try builds it"), False
    return root, None, False


def _run_release(root: Path, version: str) -> Optional[str]:
    """``hive/release.sh --no-upload --fresh-frontend <version>`` in *root*: no S3 upload of its
    own, and the frontend built again from the checkout (desktop/dist is ignored by git, so the
    build identity does not cover an older one left there). None when it succeeded, else why.
    Blocking."""
    cmd = ["bash", str(root / "hive" / "release.sh"), "--no-upload", "--fresh-frontend", version]
    try:
        r = subprocess.run(cmd, cwd=str(root), env=_clean_env(), capture_output=True, text=True,
                           timeout=PACKAGE_TIMEOUT_S, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return f"hive/release.sh did not finish within {PACKAGE_TIMEOUT_S // 60} minutes"
    except OSError as e:
        return f"hive/release.sh could not be started ({type(e).__name__})"
    if r.returncode != 0:
        return f"hive/release.sh failed (exit {r.returncode}): {_tail(r.stderr or r.stdout)}"
    return None


def _local(version: str, want: str):
    from hive.provisioner import _local_package
    return _local_package(version, want)


async def _build_package(key: tuple, root: Path, version: str, want: str) -> None:
    async with _lock("package"):
        if await asyncio.to_thread(_local, version, want) is not None:
            return                                # built meanwhile
        logger.info("host_artifacts: building the Hive package v%s of this Host's build %s in %s",
                    version, want, root)
        why = await asyncio.to_thread(_run_release, root, version)
        if why is None:
            if await asyncio.to_thread(_local, version, want) is not None:
                logger.info("host_artifacts: built the Hive package v%s of build %s", version, want)
                return
            why = f"hive/release.sh ran in {root}, but its dist/ holds no package of build {want}"
        raise _fail(key, why)


async def package(version: str, want: str) -> tuple[bytes, dict]:
    """The Hive package of build *want* (``(bytes, build info)``) when ``dist/`` holds it;
    else ``Building`` (its build was started, or is under way) or ``Unavailable`` (module
    doc). Never waits for a build."""
    key = _key("package", version, want)
    why = reason(*key)
    if why:
        raise Unavailable(why)
    found = await asyncio.to_thread(_local, version, want)
    if found is not None:
        return found
    if not building(*key):
        root, why, permanent = await asyncio.to_thread(_checkout_for, want)
        if why:
            raise _fail(key, why, permanent)
        _start(key, _build_package(key, root, version, want))
    raise Building(f"this Host is building the Hive package v{version} of its build {want}")


async def _package_now(version: str, want: str) -> tuple[bytes, dict]:
    """``package``, waiting for its build (the image's own background build only)."""
    key = _key("package", version, want)
    try:
        return await package(version, want)
    except Building:
        pass
    task = _TASKS.get(key)
    if task is not None:
        await asyncio.gather(task, return_exceptions=True)
    found = await asyncio.to_thread(_local, version, want)
    if found is not None:
        return found
    raise Unavailable(reason(*key) or f"no package of build {want} was made")


# ── the Elastic Workers image ────────────────────────────────────────────────

def _container_tool() -> Optional[str]:
    """docker, else finch (build_image.sh picks the same way), or None."""
    for tool in ("docker", "finch"):
        if shutil.which(tool):
            return tool
    return None


def _code(exc: BaseException) -> str:
    return str(getattr(exc, "response", {}).get("Error", {}).get("Code", "") or "")


def _ecr_reason(exc: BaseException, doing: str) -> str:
    code = _code(exc)
    if code in _DENIED:
        return (f"the AWS account from Settings may not {doing} ({code}): Elastic Workers keeps "
                f"the released image")
    return f"ECR did not let SwarmAI {doing} ({code or type(exc).__name__})"


def repo_uri(account: str, region: str) -> str:
    return f"{account}.dkr.ecr.{region}.amazonaws.com/{MANAGED_REPO}"


def _ensure_repo(session: Any, account: str, region: str) -> str:
    """The managed repository's URI, created (tagged ``swarmai:managed``) when missing.
    Raises Unavailable when ECR refuses. Blocking."""
    ecr = session.client("ecr", region_name=region)
    try:
        got = ecr.describe_repositories(repositoryNames=[MANAGED_REPO])["repositories"][0]
    except Exception as e:  # noqa: BLE001 — classified
        if _code(e) != "RepositoryNotFoundException":
            raise Unavailable(_ecr_reason(e, f"read its ECR repository {MANAGED_REPO}")) from None
        try:
            got = ecr.create_repository(repositoryName=MANAGED_REPO, imageTagMutability="MUTABLE",
                                        tags=[{"Key": "swarmai:managed", "Value": "true"}])["repository"]
        except Exception as e2:  # noqa: BLE001 — classified
            raise Unavailable(_ecr_reason(e2, f"create the private ECR repository {MANAGED_REPO}")) from None
        logger.info("host_artifacts: created the private ECR repository %s", repo_uri(account, region))
    uri = got.get("repositoryUri")
    if uri != repo_uri(account, region):
        raise Unavailable(f"the ECR repository {MANAGED_REPO} answered another address ({str(uri)[:120]})")
    return uri


def _token(session: Any, region: str) -> tuple[str, str, str]:
    """(user, password, registry host) of an ECR login, from *session*. Blocking."""
    ecr = session.client("ecr", region_name=region)
    try:
        data = ecr.get_authorization_token()["authorizationData"][0]
        user, _, password = base64.b64decode(data["authorizationToken"]).decode().partition(":")
        registry = str(data["proxyEndpoint"]).removeprefix("https://").rstrip("/")
    except Exception as e:  # noqa: BLE001 — classified
        raise Unavailable(_ecr_reason(e, "log in to its ECR registry")) from None
    if not user or not password or not registry:
        raise Unavailable("ECR answered no usable login")
    return user, password, registry


def _has_tag(session: Any, region: str, tag: str) -> bool:
    ecr = session.client("ecr", region_name=region)
    try:
        got = ecr.describe_images(repositoryName=MANAGED_REPO, imageIds=[{"imageTag": tag}])
    except Exception:  # noqa: BLE001 — not there (or not readable): not pushed
        return False
    return bool(got.get("imageDetails"))


def _unpack_agentcore(data: bytes, dest: Path) -> Optional[str]:
    """The package's own hive/agentcore files (under its ``swarmai-hive-v...`` top directory),
    written to *dest* by name only (nothing the archive names elsewhere is written, and only
    regular files are read). None, or why not."""
    dest.mkdir(parents=True, exist_ok=True)
    found: set[str] = set()
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            for m in tar.getmembers():
                parts = m.name.split("/")
                if (len(parts) == 4 and parts[0].startswith("swarmai-hive-v") and parts[1:3] == ["hive", "agentcore"]
                        and parts[3] in AGENTCORE_FILES and m.isfile()):
                    fh = tar.extractfile(m)
                    if fh is not None:
                        (dest / parts[3]).write_bytes(fh.read())
                        found.add(parts[3])
    except (tarfile.TarError, OSError) as e:
        return f"the package could not be read ({type(e).__name__})"
    missing = sorted(set(AGENTCORE_FILES) - found)
    return f"the package carries no hive/agentcore/{', '.join(missing)}" if missing else None


def _build_and_push(session: Any, region: str, uri: str, version: str, data: bytes,
                    side: dict, tool: str) -> Optional[str]:
    """Build the image of the package *data* with its own build_image.sh and push it to
    *uri*; None when it went through, else why (an ``_ExpiredLogin`` when the script named
    an expired login to the base image's registry, ``EXPIRED_LOGIN_EXIT``). The tool keeps its own configuration (its
    context and plugins: Docker Desktop's builder); the login it is given is logged out again
    in any case. Blocking."""
    name = f"swarmai-hive-v{version}-linux-arm64.tar.gz"
    tmp = Path(tempfile.mkdtemp(prefix="swarmai-elastic-image-"))
    registry = None
    env = _clean_env()
    try:
        dist = tmp / "dist"
        dist.mkdir()
        (dist / name).write_bytes(data)
        sha = side.get("package_sha256") or hashlib.sha256(data).hexdigest()
        (dist / "checksums.txt").write_text(f"{sha}  {name}\n")
        script_dir = tmp / "src" / "hive" / "agentcore"
        why = _unpack_agentcore(data, script_dir)
        if why:
            return why
        user, password, host = _token(session, region)
        try:
            r = subprocess.run([tool, "login", "--username", user, "--password-stdin", host],
                               input=password, env=env, capture_output=True, text=True, timeout=LOGIN_TIMEOUT_S)
            if r.returncode != 0:
                return f"{tool} could not log in to the account's ECR registry: {_tail(r.stderr or r.stdout)}"
            registry = host
            r = subprocess.run(["bash", str(script_dir / "build_image.sh"), version, "--push", uri],
                               env={**env, "DIST_DIR": str(dist)}, capture_output=True, text=True,
                               timeout=IMAGE_TIMEOUT_S, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            return f"building or pushing the Elastic image did not finish within {IMAGE_TIMEOUT_S // 60} minutes"
        except OSError as e:
            return f"{tool} could not be started ({type(e).__name__})"
        if r.returncode != 0:
            why = f"hive/agentcore/build_image.sh failed (exit {r.returncode}): {_tail(r.stderr or r.stdout)}"
            return _ExpiredLogin(why) if r.returncode == EXPIRED_LOGIN_EXIT else why
        return None
    except Unavailable as e:
        return str(e)
    finally:
        if registry is not None:                 # the login is not left in the tool's store
            try:
                subprocess.run([tool, "logout", registry], env=env, capture_output=True, text=True,
                               timeout=LOGIN_TIMEOUT_S, stdin=subprocess.DEVNULL)
            except (OSError, subprocess.SubprocessError) as e:
                logger.warning("host_artifacts: %s logout from %s failed (%s)", tool, registry, type(e).__name__)
        shutil.rmtree(tmp, ignore_errors=True)


async def _build_image(key: tuple, session: Any, account: str, region: str, version: str,
                       want: str, tool: str) -> None:
    from core import build_identity
    tag = build_identity.image_tag(version, want)
    async with _lock("image"):
        try:
            uri = await asyncio.to_thread(_ensure_repo, session, account, region)
        except Unavailable as e:
            raise _fail(key, str(e)) from None
        if not await asyncio.to_thread(_has_tag, session, region, tag):
            try:
                data, side = await _package_now(version, want)
            except Unavailable as e:
                raise _fail(key, f"no Hive package of this Host's build to build the image from: {e}") from None
            logger.info("host_artifacts: building the Elastic image %s:%s with %s", uri, tag, tool)
            why = await asyncio.to_thread(_build_and_push, session, region, uri, version, data, side, tool)
            if why is None and not await asyncio.to_thread(_has_tag, session, region, tag):
                why = f"the push ended, but {uri} holds no image {tag}"
            if why:
                raise _fail(key, why, retry_after=(EXPIRED_LOGIN_RETRY_S if isinstance(why, _ExpiredLogin)
                                                   else RETRY_AFTER_S))
            logger.info("host_artifacts: pushed the Elastic image %s:%s", uri, tag)
        _DONE[key] = uri


async def image(session: Any, account: str, region: str, version: str, want: str) -> str:
    """The managed private repository (no tag) holding the Elastic image of build *want*,
    once it is there; ``Building`` while it is being made (started by the first ask), or
    ``Unavailable`` (module doc). Never waits for a build. *session* is the Settings
    account's (hive.accounts.session_for)."""
    from core import build_identity
    tag = build_identity.image_tag(version, want)
    key = _key("image", account, region, tag)
    if key in _DONE:
        return _DONE[key]
    why = reason(*key)
    if why:
        raise Unavailable(why)
    if not building(*key):
        if str(region).startswith("cn-"):
            raise _fail(key, f"{region} is a China region: SwarmAI builds no Elastic image there; "
                             "Elastic Workers keeps the released image", permanent=True)
        why = _no_shell()
        if why:
            raise _fail(key, why, permanent=True)
        tool = _container_tool()
        if tool is None:
            raise _fail(key, "neither docker nor finch is installed on this Host to build the Elastic image")
        _start(key, _build_image(key, session, str(account), str(region), version, want, tool))
    raise Building(f"this Host is building the Elastic image {tag}")
