"""Install, update and remove the Hive on an SSH machine (design
docs/design/2026-11-24-swarm-out-ssh-machine.md §5.3-§5.4, decisions D2, D4, D7).

Everything runs from the Host over SSH; the person only gives the machine's SSH host: the
machine needs no AWS setup of its own (design docs/design/2026-11-24-ssh-machine-roles-anywhere.md).
A machine is a ``hive_instances`` row with
``carrier = 'ssh'`` (core/carriers/ssh), whose ``status`` goes ``provisioning → running``, or
``error`` with ``error_message`` saying which step failed and why. Every step can be run again
(``retry``): an image already built, a role or profile already there, is taken as it is.

Steps of ``add`` / ``retry`` (``_install``):

1. **preflight** (one ssh call, read-only): the machine answers in BatchMode, ``docker`` runs
   for this user, the home's disk has MIN_FREE_GB free, the Hive's port is free; its uid, gid, user, home,
   architecture, cores and memory are read for the image and the panel.
2. **image**: the Host takes the release package of its own version from the account's bucket,
   checks it against the ``checksums.txt`` beside it (as an EC2 Hive's first boot does), and
   sends it with the Dockerfile (hive/ssh_image) and the IAM Roles Anywhere credential helper
   (hive/ssh_identity.helper_binary, checked against its SHA256) to the machine, which builds
   ``swarmai-hive-ssh:<version>-h<helper version>-p<package digest>`` (``_tag``), with the
   classic builder, after removing the Hive's build cache ("Build cache" below). The package is root's inside
   the image: the Hive's own gate code cannot be changed by a task running as the same uid.
3. **identity** (hive/ssh_identity): the Host's CA and its trust anchor; the role (D4)
   ``SwarmAI-Hive-<name>`` with the EC2 Hive's policy and its ``HiveName`` tag (it reads
   release packages, writes only its own ``bridge/<name>/`` asks and closed marks, reads only
   its own answers, calls Bedrock), trusting only a certificate of that anchor with this
   install's CN; the machine's Roles Anywhere profile; then the machine makes a new key in
   ``~/.swarmai-hive/identity/`` (it never leaves the machine) and the Host signs its
   30-day certificate.
4. **profile**: one profile ``swarmai-hive-<name>`` in the machine's ``~/.aws/config`` (a
   ``credential_process`` running the helper with that certificate), between marker lines;
   nothing else in the file is changed. Checked inside the image: the ARN must be the Hive's
   role. What was set up is recorded in ``carrier_config`` (``identity``, ``anchor_arn``,
   ``role_arn``, ``profile_arn``, ``identity_region``, ``cn``, ``not_after``, ``aws_profile``).
5. **start**: the environment file (mode 600, sent on ssh's stdin, never on a command line)
   and the container (``--restart unless-stopped``, the machine's network, the person's
   ``$HOME``, the configured mounts and, read-only, the paths the internal toolkit declares
   for the machine: ``_container_mounts``); every other image of the Hive and the build cache
   removed; then ``/health`` through the tunnel.

**The machine's own sign-in in the container.** The container sees the person's home, so a
sign-in kept there as a file (on a Cloud Desktop, the Midway cookie) is the one its tools find,
and only the person renews that file. The internal toolkit can declare paths of the machine
the container shows too, read-only at the same path (``core.internal_toolkit.machine_mounts``:
the directory of the machine's sign-in agent's socket and its client, ``mounts_declared``): the
tools a task runs then sign in with the machine's live session, the one ``mint_due`` keeps
renewed from this computer's sign-in. They are read from the toolkit at each install and
update, never stored in ``carrier_config``; a machine they do not cover, or a manifest that
cannot be used, starts with its own mounts only. On the machine (``_RUN_HIVE``) each one is
resolved to where it really is and left out, with a line on stderr, when it is not there, when
that place or the path itself passes through anything the person owns or can write (their home,
/tmp, a link a task could point elsewhere), or is /proc, /sys, /dev or a docker socket; what is
left is bound at its resolved place (``--mount ... readonly``), so a later start follows no link
again and never creates a missing path: such a start fails, and the restart round starts it
again (``restart_plan``: docker recorded an error). A configured mount whose path the machine
does not have is left out of ``docker run`` too, which would otherwise create it there as an
empty directory of root's.

**Build cache.** Every install and update builds an image on the machine, and a BuildKit build
leaves its steps in docker's build cache, which ``docker rmi`` of the old image never frees (a
Cloud Desktop's disk filled with 13 GB of it, and the Hive crash-looped on ENOSPC). Docker
cannot tell whose a BuildKit record is (it has no owner or label), so no BuildKit cache is
kept: the image is built with the classic builder (``DOCKER_BUILDKIT=0``), whose steps are the
image's own layers and go with it; every image it makes carries ``IMAGE_LABEL``, so the steps a
failed build leaves are removed by that label alone (``docker image prune`` removes only
untagged images no image or container uses). The BuildKit cache of the builds before this one
is removed record by record, only a record whose description is a step of the Hive's
Dockerfile (``_CACHE_SH``). This runs before each build (a machine already full has room again)
and after each install and update; nothing else of the person's (their images, containers,
volumes, their own build cache) is touched.

``update`` (D7): the preflight, the new version's image (step 2), the old container stopped and
the new one started, ``/health`` and the new container's identity awaited (a start that fails
exits, and ``--restart unless-stopped`` starts it again within that wait: a fault that passes
costs one more start, one that does not ends in the rollback); when the new one does
not come up, the old one is started again, and when the new one had already migrated the CDF
store past what the old one can open (STORE_SH), the machine's error says that updating again
is the way on: nothing here restores or deletes a store; once it is kept, the old container, every other
image of the Hive and the build cache go (COMMIT_SH). A machine installed before its own identity (on a profile of the
person's) moves to it in its update, and back with the old container when that fails. Its
claim, like the restart's, records this boot (hive/claims): one a stopped SwarmAI left is
released at the next start, one this process holds never by its age. ``renew_due`` (hive_idle.check_once, every round)
gives a machine whose certificate has less than ten days left a new key and certificate.
``mint_due`` (every round, after the probes) renews the machine's own SSH certificate (on a
Cloud Desktop, its Midway one) from this computer's sign-in, when the internal toolkit says how
(``core.internal_toolkit.cert_mint``) and the machine's ends within ``CERT_WARN_S``.
``remove`` deletes the container, the images and the Hive's build cache, the machine's identity
and Roles Anywhere profile, the role and the added profile, and the row; the Hive's data
(``~/.swarmai-hive/data``) stays on the machine.

``restart`` (design 2026-12-14-persistent-ssh-machine-hive §3 F): a running machine whose
Hive does not answer behind a tunnel that is up (hive_idle.check_once) is claimed (running →
restarting, so never during an update) and its container started again only when it stopped by
itself, both disks have room and it was restarted fewer than RESTARTS_PER_HOUR times in the last
hour; with only an interrupted update's ``swarmai-hive-old`` there, that one is started
(ROLLBACK_SH). An ``update`` on a machine short of room does not start (``short_of_room``, the
install's check, after the Hive's own build cache and unused images are removed).

``machine_health`` is the Host's look at a running machine besides its Hive's answer (HEALTH_SH,
read-only): the free space of its home's and docker's disks and the Hive container's state, and
on a nearly full disk what takes it (``_usage``): the Hive's part counts its folder, its images,
its container's writable layer and its hive-work and run worktree roots, and of it the scratch its
tasks left outside their orders (the container's /tmp, the roots' stray entries), which the Hive
clears once it holds no order (core/hive_workspace ``clear_scratch``).
core/carriers/ssh turns it into the blocked reasons ``disk_full`` (``low_disk``: under
MIN_FREE_GB) and ``crash_loop`` (``restart_loop``: LOOP_RESTARTS deaths in LOOP_WINDOW_S). When
the internal toolkit declares a sign-in check for the machine (``core.internal_toolkit
.session_check``, ``check_declared``), the look runs it too (``signin_valid``): a check that
exits non-zero is ``signin_expired`` there, which keeps only tasks that need the private
network or name the machine away. A successful install or update, and a removal, drop the
machine's last look.

Security: every value that reaches the machine's shell is checked against a strict pattern and
quoted (``shlex.quote``); the scripts themselves are fixed text. This computer's ssh agent is
forwarded only for the toolkit's certificate renewal, one connection at a time: every other
step (and the tunnel, core/carriers/ssh_tunnel) passes ``ForwardAgent=no``, whatever the
person's ssh config says. The Hive's password never
leaves the Host: the machine gets its bcrypt hash, inside the environment file, on stdin.
"""
from __future__ import annotations

import asyncio
import calendar
import hashlib
import io
import json
import logging
import re
import secrets
import shlex
import tarfile
import time
from pathlib import Path
from typing import Any, Optional

from core import process_group
from core.carriers import ssh_tunnel
from hive import ssh_identity, ssh_seccomp

logger = logging.getLogger(__name__)

CARRIER = "ssh"
#: the container's name on the machine (one Hive per machine)
CONTAINER = "swarmai-hive"
IMAGE = "swarmai-hive-ssh"
#: where the Hive keeps its files on the machine
HIVE_DIR = "~/.swarmai-hive"
#: local ports the Host's tunnels are given (core/carriers/ssh_tunnel), one per machine
LOCAL_PORTS = range(28400, 29000)
#: hang guards, per step (a step that never finishes; a slow one is normal)
SSH_TIMEOUT_S = 60
BUILD_TIMEOUT_S = 1800
HEALTH_TIMEOUT_S = 120

NAME_RE = re.compile(r"^[a-z][a-z0-9-]{0,40}$")
MOUNT_RE = re.compile(r"^/[A-Za-z0-9._/-]{1,200}(:ro)?$")
VERSION_RE = re.compile(r"^[0-9][0-9A-Za-z.+-]{0,31}$")
_ARN_RE = re.compile(r"^arn:aws[a-z-]*:[a-z0-9-]+:[a-z0-9-]*:\d{12}:[A-Za-z0-9+=,.@_/:-]{1,200}$")


class SshInstallError(RuntimeError):
    """One step failed; the message names the step and is safe to show."""


# -- the store ---------------------------------------------------------------------------

def _db_path() -> str:
    from database import db
    return str(db.db_path)


async def _row(machine_id: str) -> dict[str, Any]:
    import aiosqlite
    async with aiosqlite.connect(_db_path()) as conn:
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA busy_timeout = 3000")
        cur = await conn.execute("SELECT * FROM hive_instances WHERE id = ? AND carrier = ?", (machine_id, CARRIER))
        got = await cur.fetchone()
    if got is None:
        raise SshInstallError("no such SSH machine")
    return dict(got)


async def _set(machine_id: str, **fields: Any) -> None:
    """Write *fields* of the machine's row; a status that claims it (hive/claims.CLAIMED)
    records this boot in ``claim_boot`` too, and a status change the store does not take is
    kept for the next hive_idle round (claims.end_failed)."""
    import aiosqlite
    from hive import claims
    allowed = {"status", "error_message", "version", "instance_type", "iam_role_name", "carrier_config",
               "s3_bucket", "auth_user", "auth_password"}
    assert set(fields) <= allowed, set(fields) - allowed
    fields = claims.boot_fields(fields)
    sets = ", ".join(f"{k} = ?" for k in fields)
    try:
        async with aiosqlite.connect(_db_path()) as conn:
            await conn.execute("PRAGMA busy_timeout = 3000")
            # updated_at in SQLite's own text form, as every other writer of the row writes it
            await conn.execute(f"UPDATE hive_instances SET {sets}, updated_at = datetime('now') "
                               "WHERE id = ? AND carrier = ?", (*fields.values(), machine_id, CARRIER))
            await conn.commit()
    except Exception:
        claims.end_failed(machine_id, fields)     # the next hive_idle round writes it
        raise
    claims.written(machine_id, fields)


async def _merge_config(machine_id: str, _drop: tuple = (), **keys: Any) -> dict[str, Any]:
    """Set *keys* (and remove *_drop*) in the machine's ``carrier_config``, reading it under
    the write lock: the install, an update and the card's switches each change only their own
    keys, so a switch turned while an image builds is never written back over. The merged
    settings."""
    import aiosqlite
    async with aiosqlite.connect(_db_path()) as conn:
        await conn.execute("PRAGMA busy_timeout = 3000")
        await conn.execute("BEGIN IMMEDIATE")
        cur = await conn.execute("SELECT carrier_config FROM hive_instances WHERE id = ? AND carrier = ?",
                                 (machine_id, CARRIER))
        got = await cur.fetchone()
        if got is None:
            await conn.rollback()
            raise SshInstallError("no such SSH machine")
        raw = json.loads(got[0] or "{}")
        raw.update(keys)
        for k in _drop:
            raw.pop(k, None)
        await conn.execute("UPDATE hive_instances SET carrier_config = ?, updated_at = datetime('now') "
                           "WHERE id = ? AND carrier = ?", (json.dumps(raw), machine_id, CARRIER))
        await conn.commit()
    return raw


def _iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


async def claim_update(machine_id: str) -> None:
    """running → updating, atomically, recording this boot (hive/claims); RuntimeError when
    the machine is not running."""
    import aiosqlite
    from core.boot_id import BOOT_ID
    async with aiosqlite.connect(_db_path()) as conn:
        await conn.execute("PRAGMA busy_timeout = 3000")
        cur = await conn.execute(
            "UPDATE hive_instances SET status = 'updating', claim_boot = ?, updated_at = datetime('now') "
            "WHERE id = ? AND carrier = ? AND status = 'running'", (BOOT_ID, machine_id, CARRIER))
        await conn.commit()
    if cur.rowcount == 0:
        raise RuntimeError("the SSH machine is not running")
    from hive import claims
    claims.claimed(machine_id)


async def claim_restart(machine_id: str) -> None:
    """running → restarting, atomically (as ``claim_update``: the two never run at once),
    recording this boot (hive/claims); RuntimeError when the machine is not running."""
    import aiosqlite
    from core.boot_id import BOOT_ID
    async with aiosqlite.connect(_db_path()) as conn:
        await conn.execute("PRAGMA busy_timeout = 3000")
        cur = await conn.execute(
            "UPDATE hive_instances SET status = 'restarting', claim_boot = ?, updated_at = datetime('now') "
            "WHERE id = ? AND carrier = ? AND status = 'running'", (BOOT_ID, machine_id, CARRIER))
        await conn.commit()
    if cur.rowcount == 0:
        raise RuntimeError("the SSH machine is not running")
    from hive import claims
    claims.claimed(machine_id)


async def release_restart_claim(machine_id: str) -> None:
    """restarting → running (the restart's own end; one a stopped Host left is released at
    the next start: hive/claims.release_other_boots; one the store did not take, by the next
    hive_idle round: claims.end_failed)."""
    import aiosqlite
    from hive import claims
    try:
        async with aiosqlite.connect(_db_path()) as conn:
            await conn.execute("PRAGMA busy_timeout = 3000")
            await conn.execute("UPDATE hive_instances SET status = 'running', updated_at = datetime('now') "
                               "WHERE id = ? AND carrier = ? AND status = 'restarting'", (machine_id, CARRIER))
            await conn.commit()
    except Exception:
        claims.end_failed(machine_id, {"status": "running"})
        raise
    claims.written(machine_id, {"status": "running"})


async def release_update_claim(machine_id: str) -> None:
    """Give back an update claim nothing ran under (updating → running); one the store did
    not take is written by the next hive_idle round (claims.end_failed)."""
    import aiosqlite
    from hive import claims
    try:
        async with aiosqlite.connect(_db_path()) as conn:
            await conn.execute("PRAGMA busy_timeout = 3000")
            await conn.execute("UPDATE hive_instances SET status = 'running', updated_at = datetime('now') "
                               "WHERE id = ? AND carrier = ? AND status = 'updating'", (machine_id, CARRIER))
            await conn.commit()
    except Exception:
        claims.end_failed(machine_id, {"status": "running"})
        raise
    claims.written(machine_id, {"status": "running"})


# -- settings ------------------------------------------------------------------------------

def check_settings(ssh_host: Any, mounts: Any = None, remote_port: Any = 18321) -> None:
    """ValueError for anything that may not reach the machine's shell or its config file.
    *mounts* None means the install finds them on the machine."""
    if not ssh_tunnel.valid_host(ssh_host):
        raise ValueError("not an SSH host (letters, digits, dots and hyphens, optionally user@)")
    if mounts is not None and (not isinstance(mounts, (list, tuple)) or not all(_mount_ok(m) for m in mounts)):
        raise ValueError("each mount is an absolute path, optionally ending in :ro "
                         "(not the root, not a docker socket)")
    if not ssh_tunnel.valid_port(remote_port):
        raise ValueError("the machine's port must be between 1024 and 65535")


#: the toolkit errors already logged by ``mounts_declared`` (each said once)
_MOUNTS_ERRORS: set[str] = set()


def mounts_declared(host: str) -> tuple[str, ...]:
    """The paths the internal toolkit declares for the Hive container of the machine at *host*
    (``core.internal_toolkit.machine_mounts``), or none: no toolkit, no ``mounts``, another
    host, or a manifest that cannot be used (logged once). Never raises."""
    from core import internal_toolkit
    try:
        decl = internal_toolkit.machine_mounts()
    except internal_toolkit.ToolkitError as e:
        if str(e) not in _MOUNTS_ERRORS:
            _MOUNTS_ERRORS.add(str(e))
            logger.warning("ssh_provisioner: the toolkit's mounts cannot be used (%s)", e)
        return ()
    except Exception as e:  # noqa: BLE001 — the config or the toolkit directory unreadable: none
        logger.info("ssh_provisioner: the toolkit's mounts not read (%s)", type(e).__name__)
        return ()
    return decl.paths if decl is not None and decl.covers(host) else ()


def _container_mounts(cfg: dict[str, Any]) -> list[str]:
    """What the Hive container is started with besides the home: the machine's configured
    mounts (``carrier_config.mounts``), then each path the toolkit declares for it
    (``mounts_declared``, already passing ``_mount_ok``) as ``path:machine``, which the start
    script checks on the machine and binds read-only (``_RUN_HIVE``); one the configured mounts
    already name is left out."""
    out = list(cfg.get("mounts") or [])
    named = {m.removesuffix(":ro") for m in out}
    for path in mounts_declared(cfg.get("ssh_host", "")):
        if path not in named:
            out.append(f"{path}:machine")
            named.add(path)
    return out


#: the directories under / that belong to the system itself, never mounted from the machine:
#: the container has its own, and a machine's own toolchains and workspaces live elsewhere
STANDARD_TOP_DIRS = frozenset({"bin", "boot", "dev", "etc", "home", "lib", "lib32", "lib64", "libx32",
                               "lost+found", "media", "mnt", "opt", "proc", "root", "run", "sbin", "snap",
                               "srv", "sys", "tmp", "usr", "var"})

def _found_mounts(facts: dict[str, str], home: str) -> list[str]:
    """The machine's own top-level directories to mount (its preflight's ``topdirs``,
    ``path:rw:real`` or ``path:ro:real``, *real* where a link points): directly under /, not a
    system directory, and neither is where it really is (a link to /var/run or / is not
    mounted, docker would follow it); not a system directory
    (``STANDARD_TOP_DIRS``), not the home or a directory above the home's path or real path
    (one above it would show other users' homes), and passing ``_mount_ok``. Read-write
    when the user can write it or a folder directly in it (``/workplace/<user>``), else
    read-only. Holds on any Linux machine: it names no
    directory of one company or machine."""
    import posixpath
    homes = {h.rstrip("/") for h in (home, facts.get("home_real") or home) if h}
    out: set[str] = set()
    for item in (facts.get("topdirs") or "").split(","):
        path, _, rest = item.strip().partition(":")
        mode, _, real = rest.partition(":")
        real = real or path
        if mode not in ("rw", "ro") or posixpath.dirname(path) != "/" \
                or posixpath.basename(path) in STANDARD_TOP_DIRS:
            continue
        top = real.lstrip("/").split("/", 1)[0]
        if not real.startswith("/") or not top or top in STANDARD_TOP_DIRS:
            continue                           # the root, or a link into a system directory
        if any(h == p or h.startswith(p + "/") for h in homes for p in (path, real)):
            continue
        mount = path if mode == "rw" else f"{path}:ro"
        if _mount_ok(mount) and _mount_ok(real):
            out.add(mount)
    return sorted(out)


#: what no mount may show inside the container: the docker socket (root on the machine) and
#: /tmp, where the start script keeps the environment file for the moment docker reads it
_NEVER_MOUNTED = ("/var/run/docker.sock", "/run/docker.sock", "/tmp")


def _mount_ok(m: Any) -> bool:
    """A mount the machine's start script may split on spaces and pass to ``docker run -v``:
    an absolute path in its normal form (no '.', '..', '//' or trailing '/'), optionally
    ':ro', never the root, a docker socket or a folder above one (each gives a run root on the
    machine), never /tmp (``_NEVER_MOUNTED``), and nothing under /proc, /sys or /dev (a kernel
    link there, /proc/1/root, is the machine's whole root). The internal toolkit's declared
    mounts are checked by this same rule (``core.internal_toolkit``)."""
    import posixpath
    if not isinstance(m, str) or not MOUNT_RE.fullmatch(m):
        return False
    path = m.removesuffix(":ro")
    if posixpath.normpath(path) != path or path == "/" or path.startswith("//") \
            or posixpath.basename(path).startswith("docker.sock") \
            or path.split("/")[1] in ("proc", "sys", "dev"):
        return False
    # the path itself or a folder above it: a mount of /var shows /var/run/docker.sock too
    return not any(p == path or p.startswith(path + "/") for p in _NEVER_MOUNTED)


def default_name(ssh_host: str) -> str:
    """The first label of the host, lower-cased, as a Hive name (``dev-dsk-alice-1a``)."""
    label = ssh_host.split("@")[-1].split(".")[0].lower()
    label = re.sub(r"[^a-z0-9-]", "-", label).strip("-")[:40] or "ssh-machine"
    return label if label[0].isalpha() else f"m-{label}"[:40]


async def _free_local_port() -> int:
    import aiosqlite
    async with aiosqlite.connect(_db_path()) as conn:
        await conn.execute("PRAGMA busy_timeout = 3000")
        cur = await conn.execute("SELECT carrier_config FROM hive_instances WHERE carrier = ?", (CARRIER,))
        taken = set()
        for (raw,) in await cur.fetchall():
            try:
                taken.add(int(json.loads(raw or "{}").get("local_port")))
            except (TypeError, ValueError):
                pass
    for port in LOCAL_PORTS:
        if port not in taken and not await asyncio.to_thread(ssh_tunnel._port_answers, port, 0.2):
            return port
    raise SshInstallError("no free local port for the tunnel")


# -- running things on the machine ------------------------------------------------------------

#: an agent socket ``_ssh_cmd`` may forward (core.internal_toolkit ``_SOCKET_PATH``)
_AGENT_SOCKET_RE = re.compile(r"^/[A-Za-z0-9._/-]{1,200}$")


def _ssh_cmd(host: str, remote: str, forward_agent: str = "") -> list[str]:
    """The ssh command line for *remote* on *host*. *forward_agent*: the local agent socket
    forwarded for this connection only (``mint``); '' forwards none, whatever the ssh config says."""
    if not ssh_tunnel.valid_host(host):
        raise SshInstallError("not an SSH host")
    if forward_agent and not _AGENT_SOCKET_RE.fullmatch(forward_agent):
        raise SshInstallError("not an agent socket path")
    agent = ["-o", f"ForwardAgent={forward_agent or 'no'}"]
    return ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "-o", "ControlMaster=no",
            "-o", "ControlPath=none", *agent, "--", host, remote]


async def _run(host: str, remote: str, data: Optional[bytes] = None, timeout: float = SSH_TIMEOUT_S,
               step: str = "", tries: int = ssh_tunnel.CONNECT_TRIES, forward_agent: str = "") -> str:
    """Run *remote* (a fixed command line, every value in it quoted) on the machine with
    *data* on stdin; its stdout. A connection that failed while it was being set up is tried
    again, up to *tries* attempts: ssh's own connection-phase message
    (``ssh_tunnel.connect_failed``) and no BEGUN marker on stdout, which the machine prints
    before the command, so a command whose marker arrived is never run twice whatever ssh
    printed after (the marker can still be lost on a link that stalls just after the command
    began, so a step sent here must be safe to run twice: SWAP_SH's attempt label).
    *forward_agent*: ``_ssh_cmd``'s.
    SshInstallError with what it said went wrong on failure (``ssh_tunnel.error_line``: the
    command failed, ssh refused the key or the host, or the last attempt could not connect),
    or when it ran longer than
    *timeout* (it is then killed, and not run again)."""
    for attempt in range(1, max(1, tries) + 1):
        # its own process group (core/process_group): the timeout, a cancelled install and
        # the daemon's shutdown end ssh with a ProxyCommand it started
        try:
            returncode, out, err = await process_group.run_async(
                *_ssh_cmd(host, f"printf '{BEGUN}\\n'; {remote}", forward_agent),
                input=data or b"", timeout=timeout, grace=0,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE)
        except asyncio.TimeoutError:
            raise SshInstallError(f"{step}: did not finish within {timeout:.0f}s") from None
        # the marker's line, wherever it is (a login script may print before it), is taken off
        mark = out.find(BEGUN.encode() + b"\n")
        began = mark >= 0
        if began:
            out = out[:mark] + out[mark + len(BEGUN) + 1:]
        if returncode == 0:
            return out.decode(errors="replace")
        text = (err or out).decode(errors="replace")
        # a command that began is its own reason (its last line); before that, ssh's own
        why = ssh_tunnel.error_line(text, prefer_failure=not began) or f"exit code {returncode}"
        if attempt < tries and not began \
                and ssh_tunnel.connect_failed(returncode, (err or b"").decode(errors="replace")):
            logger.info("ssh_provisioner: %s could not connect to %s (%s): trying again", step, host, why[:160])
            await asyncio.sleep(ssh_tunnel.CONNECT_RETRY_S)
            continue
        raise SshInstallError(f"{step}: {why}")
    raise SshInstallError(f"{step}: could not connect")    # not reached: the loop returns or raises


#: what the machine prints before every command _run sends (its first stdout line, taken off
#: the output): a connection that printed it had started the command
BEGUN = "__swarmai_begun__"


def _bash(script: str, *args: str) -> str:
    """``bash -c <script> bash <args...>``: the script fixed, each argument quoted."""
    return "bash -c " + shlex.quote(script) + " bash " + " ".join(shlex.quote(a) for a in args)


#: a machine with less than this free (GB) on its home's disk or on docker's takes no install and
#: no task (``disk_full``, core/carriers/ssh); kept in core/build_workspace, whose ``reclaim``
#: asks a provider to free up to twice it (``RECLAIM_TARGET_GB``)
from core.build_workspace import MIN_FREE_GB  # noqa: E402

#: the free space (whole GB, the space this user may use: df's Available) of the disk holding $1;
#: nothing when it cannot be read. The preflight and the health look measure it the same way.
_FREE_GB_FN = r'''
free_gb() { df -Pk "$1" 2>/dev/null | awk 'NR==2 {printf "%d", $4/1048576}'; }
'''

PREFLIGHT_SH = r'''
set -u
home="$HOME"; port="$1"
''' + _FREE_GB_FN + r'''
echo "uid=$(id -u)"; echo "gid=$(id -g)"; echo "user=$(id -un)"; echo "home=$home"
echo "arch=$(uname -m)"; echo "cores=$(nproc 2>/dev/null || echo 0)"
echo "mem_gb=$(awk '/MemTotal/ {printf "%d", $2/1048576}' /proc/meminfo 2>/dev/null || echo 0)"
echo "disk_free_gb=$(free_gb "$home")"
root="$(docker info -f '{{.DockerRootDir}}' 2>/dev/null || true)"
[ -n "$root" ] && echo "docker_free_gb=$(free_gb "$root")"
if docker info >/dev/null 2>&1; then echo "docker=ok"
elif ! command -v docker >/dev/null 2>&1; then echo "docker=missing"
elif docker info 2>&1 | grep -qi "permission denied"; then echo "docker=denied"
else echo "docker=stopped"; fi
if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then echo "port=taken"; else echo "port=free"; fi
if docker inspect swarmai-hive >/dev/null 2>&1; then echo "hive_container=yes"; else echo "hive_container=no"; fi
# what the Host chooses the mounts from (hive/ssh_provisioner._found_mounts)
dirs=""
for d in /*; do
  [ -d "$d" ] || continue
  real="$(readlink -f "$d" 2>/dev/null || echo "$d")"
  # writable when the user can write it or a folder directly in it (/workplace/<user>)
  if [ -w "$d" ] || [ -n "$(find "$d" -mindepth 1 -maxdepth 1 -type d -writable -print -quit 2>/dev/null)" ]; then
    mode=rw; else mode=ro; fi
  dirs="$dirs${dirs:+,}$d:$mode:$real"
done
echo "topdirs=$dirs"
echo "home_real=$(readlink -f "$home" 2>/dev/null || echo "$home")"
'''

#: the label every image a build of the Hive makes carries (hive/ssh_image's LABEL, right after
#: FROM, so each step's image of the classic builder has it too)
IMAGE_LABEL = "swarmai.hive-image"

# The build cache the Hive's own image builds leave (module docstring, "Build cache"). Never
# fails, removes nothing of anyone else's:
# 1. a classic build that failed leaves its finished steps as untagged images: those with the
#    Hive's label that no other image builds on and no container uses (docker's "dangling"), and
#    their untagged parents with them. A tagged image, the steps under one, and every image
#    without the label stay.
# 2. the BuildKit cache that builds of the Hive made before it was built with the classic
#    builder: BuildKit's cache has no owner or label, so a record is taken only when its
#    description is a step of the Hive's Dockerfile (it names the package, /opt/swarmai, the
#    credential helper, a HIVE_ build argument, or is its dnf line), each by its own id; and
#    without --all: a record an image still uses (shared) or a running build holds stays. The
#    records that describe nothing of the Hive (the base image pulled, the build context
#    loaded) stay: they cannot be told from the person's.
_CACHE_SH = r'''
docker image prune -f --filter "label=swarmai.hive-image" >/dev/null 2>&1 || true
if docker buildx version >/dev/null 2>&1; then
  docker buildx du --verbose 2>/dev/null | awk '
    /^ID:/ { id = $2; next }
    /^$/ { id = "" }
    /^Description:/ {
      d = $0; sub(/^Description:[ \t]*/, "", d)
      hive = d ~ /swarmai-hive\.tar\.gz|\/opt\/swarmai|aws_signing_helper|HIVE_(UID|GID|USER|HOME)/
      if (!hive && d ~ /dnf install/ && d ~ /libxcrypt-compat/ && d ~ /python3\.12-devel/) hive = 1
      if (hive && id ~ /^[A-Za-z0-9]+$/) print id
      id = ""
    }' | while read -r id; do docker buildx prune -f --filter "id=$id" >/dev/null 2>&1 || true; done || true
fi
'''

# Every image of the Hive but the one named "$keep" (none: all of them). An image a container
# still uses (swarmai-hive-old during an update) is refused by docker and stays.
_OLD_IMAGES_SH = r'''
for img in $(docker images --format '{{.Repository}}:{{.Tag}}' swarmai-hive-ssh); do
  [ "$img" = "swarmai-hive-ssh:$keep" ] || docker rmi "$img" >/dev/null 2>&1 || true
done
'''

# A machine short of room before an update (``update``): the Hive's own build cache and every
# image of the Hive no container uses go (docker refuses one in use), then both disks are
# measured again as the preflight measures them. Nothing else of the person's is touched.
ROOM_SH = r'''
set -u
keep="$1"
''' + _CACHE_SH + _OLD_IMAGES_SH + _FREE_GB_FN + r'''
echo "disk_free_gb=$(free_gb "$HOME")"
root="$(docker info -f '{{.DockerRootDir}}' 2>/dev/null || true)"
[ -n "$root" ] && echo "docker_free_gb=$(free_gb "$root")"
'''

# every script that names the image is given its tag (``_tag``: the version and the helper's).
# The cache earlier builds left goes first, so a machine whose disk they filled has room for this
# one. The classic builder (DOCKER_BUILDKIT=0) keeps no build cache: its steps are the image's
# own layers, removed with the image (_OLD_IMAGES_SH); --force-rm removes a failed step's
# container, and a failed build's finished steps go with _CACHE_SH. The Dockerfile needs nothing
# of BuildKit (hive/ssh_image).
BUILD_SH = r'''
set -eu
ver="$1"; uid="$2"; gid="$3"; user="$4"; home="$5"
dir="$HOME/.swarmai-hive"; mkdir -p "$dir"; chmod 700 "$dir"
''' + _CACHE_SH + r'''
if docker image inspect "swarmai-hive-ssh:$ver" >/dev/null 2>&1; then echo "image=kept"; exit 0; fi
rm -rf "$dir/ctx"; mkdir -p "$dir/ctx"; tar -xf - -C "$dir/ctx"
built=0
DOCKER_BUILDKIT=0 docker build --force-rm -q -t "swarmai-hive-ssh:$ver" --build-arg HIVE_UID="$uid" \
  --build-arg HIVE_GID="$gid" --build-arg HIVE_USER="$user" --build-arg HIVE_HOME="$home" "$dir/ctx" >/dev/null \
  || built=$?
rm -rf "$dir/ctx"
if [ "$built" != 0 ]; then
''' + _CACHE_SH + r'''
  exit "$built"
fi
echo "image=built"
'''

IDENTITY_SH = r'''
set -eu
ver="$1"; profile="$2"
docker run --rm --network host -u "$(id -u):$(id -g)" -v "$HOME:$HOME" -e HOME="$HOME" -e AWS_PROFILE="$profile" \
  "swarmai-hive-ssh:$ver" /opt/swarmai/backend/.venv/bin/python -c \
  'import boto3, json; print(json.dumps(boto3.client("sts").get_caller_identity()["Arn"]))'
'''

# the identity of the Hive running now, from inside its own container (its environment's AWS_PROFILE)
WHOAMI_SH = r'''
set -eu
docker exec swarmai-hive /opt/swarmai/backend/.venv/bin/python -c \
  'import boto3, json; print(json.dumps(boto3.client("sts").get_caller_identity()["Arn"]))'
'''

# A new key for the machine's identity, made inside the image with no network and only the
# identity folder mounted: written next to the current one (key.pem.new, 0600) until its
# certificate comes (CERT_SH). Only the certificate request is printed; the key never leaves.
KEYGEN_SH = r'''
set -eu
ver="$1"
dir="$HOME/.swarmai-hive/identity"; mkdir -p "$dir"; chmod 700 "$HOME/.swarmai-hive" "$dir"
docker run --rm --network none -u "$(id -u):$(id -g)" -v "$dir:$dir" -e ID_DIR="$dir" \
  "swarmai-hive-ssh:$ver" /opt/swarmai/backend/.venv/bin/python -c '
import os
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
key = ec.generate_private_key(ec.SECP256R1())
path = os.path.join(os.environ["ID_DIR"], "key.pem.new")
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
os.write(fd, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                               serialization.NoEncryption()))
os.close(fd)
req = x509.CertificateSigningRequestBuilder().subject_name(
    x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "swarmai-hive")])).sign(key, hashes.SHA256())
print(req.public_bytes(serialization.Encoding.PEM).decode(), end="")
'
'''

# The certificate the Host signed (stdin) for the key KEYGEN_SH made: both put in place. The
# helper reads both files at each credential fetch; credentials already given stay valid.
CERT_SH = r'''
set -eu
dir="$HOME/.swarmai-hive/identity"
[ -f "$dir/key.pem.new" ] || { echo "the machine has no new key for this certificate" >&2; exit 1; }
(umask 077; cat > "$dir/cert.pem.new")
grep -q -- "-----BEGIN CERTIFICATE-----" "$dir/cert.pem.new" || { echo "no certificate came" >&2; exit 1; }
chmod 600 "$dir/cert.pem.new"
mv -f "$dir/key.pem.new" "$dir/key.pem"; mv -f "$dir/cert.pem.new" "$dir/cert.pem"
echo cert=written
'''

# The Hive's AWS profile swarmai-hive-<id> (<id>: the machine's name, or <name>-ra while it
# moves to its own identity): written between marker lines, replacing the block of that id;
# nothing else in the file changes. credential_process does not expand ~: paths are absolute.
PROFILE_SH = r'''
set -eu
id="$1"; anchor="$2"; profile="$3"; role="$4"; region="$5"
cfg="$HOME/.aws/config"; mkdir -p "$HOME/.aws"; chmod 700 "$HOME/.aws"; touch "$cfg"; chmod 600 "$cfg"
idd="$HOME/.swarmai-hive/identity"
begin="# swarmai-hive $id begin"; end="# swarmai-hive $id end"
cp -p "$cfg" "$cfg.swarmai-bak.$(date +%s)"
# the earlier block of this id out, and the blank lines it leaves at the end (one comes back
# before the new block): written again at each renewal, the file does not grow
awk -v b="$begin" -v e="$end" 'index($0, b) == 1 {skip = 1; next} skip && index($0, e) == 1 {skip = 0; next} !skip' \
  "$cfg" | awk '/^$/ {n++; next} {for (; n > 0; n--) print ""; print}' > "$cfg.swarmai-tmp"
printf '\n%s (written by SwarmAI; removed with the machine)\n[profile swarmai-hive-%s]\ncredential_process = /opt/swarmai/bin/aws_signing_helper credential-process --certificate %s/cert.pem --private-key %s/key.pem --trust-anchor-arn %s --profile-arn %s --role-arn %s\nregion = %s\n%s\n' \
  "$begin" "$id" "$idd" "$idd" "$anchor" "$profile" "$role" "$region" "$end" >> "$cfg.swarmai-tmp"
chmod 600 "$cfg.swarmai-tmp"; mv "$cfg.swarmai-tmp" "$cfg"
echo profile=written
'''

UNPROFILE_SH = r'''
set -eu
name="$1"; cfg="$HOME/.aws/config"
[ -f "$cfg" ] || exit 0
begin="# swarmai-hive $name begin"; end="# swarmai-hive $name end"
grep -qF "$begin" "$cfg" || exit 0
cp -p "$cfg" "$cfg.swarmai-bak.$(date +%s)"
awk -v b="$begin" -v e="$end" 'index($0, b) == 1 {skip = 1; next} skip && index($0, e) == 1 {skip = 0; next} !skip' \
  "$cfg" > "$cfg.swarmai-tmp" && chmod 600 "$cfg.swarmai-tmp" && mv "$cfg.swarmai-tmp" "$cfg"
'''

# The Hive container, the same for an install and an update. A mount 'path:ro' becomes
# '-v path:path:ro'; a mount whose path the machine does not have is left out (docker would
# create it, an empty directory of root's, on the machine). A mount 'path:machine' (one the
# toolkit declares, _container_mounts) is checked on the machine and bound read-only at the
# place it resolves to (module docstring, "The machine's own sign-in"). A home reached through a link
# (/home/<user> -> /local/home/<user>) is also mounted at its real path: docker mounts the link's target at $HOME, and a link inside the home
# that names the real path (a command installed in the home whose links point at
# <real home>/...) would otherwise point at nothing in the container. It is the same directory,
# so a run sees nothing it did not already see; a real path with a space is left out (the mounts
# are split on spaces). Its stdout goes to docker's json-file log, capped at 3 files of 10 MB (it
# had no cap, and a full disk left it unreadable); the driver is named because --log-opt fails
# the start under another one, which a machine's daemon.json may make the default (journald).
# A container made before this keeps its log as it is until its next update. The environment file (it decides how the Hive process starts) comes from
# the Host on stdin and lives only for this script, in a private temporary directory outside
# the home: the home is mounted writable and a run has the Hive's own uid, so a file kept
# there could be changed by a run (a PYTHONPATH or a password hash that holds across
# restarts). docker keeps the environment in the container's own configuration, so a
# restart needs no file. check_settings refuses a mount that would show /tmp in a container.
#
# Two security options let a Feature Map replay in the container make its private namespace
# with bubblewrap (core/feature_map/replay_ns), which is what keeps the replayed code off the
# machine's metadata service, its network and the person's home:
# - seccomp: docker's own default profile plus the five calls bubblewrap makes (hive/ssh_seccomp),
#   not "unconfined": the rest of what docker blocks stays blocked. The docker client reads the
#   file and docker keeps it in the container's configuration, so it lives in the same temporary
#   directory. Given only where docker filters calls at all (a kernel without seccomp refuses a
#   profile, and needs none);
# - systempaths=unconfined: docker covers a few files of /proc, and the kernel then refuses a
#   new PID namespace its own /proc. The covered ones (/proc/kcore, keys, timer_list, sysrq, ...)
#   are root's to read or write, and the container runs as the person's uid with no capability.
# A docker older than 19.03 knows neither: the Hive starts without them and replay says why it
# cannot run. The volume keeps what a replay runs, the pinned browser runtime, the task tools
# and the package cache, outside the home (core/feature_map/replay_user.SHARED_DIR) and across
# updates, each of which replaces the container; a volume, not a folder of the home, because a
# run could point a folder there at another path of the machine. Docker gives a new volume the
# owner and mode of the image's folder at that path (hive/replay-host.sh namespace).
_ENV_IN = r'''
dir="$HOME/.swarmai-hive"; mkdir -p "$dir/data"; chmod 700 "$dir"; rm -f "$dir/hive.env"
tmp="$(mktemp -d /tmp/swarmai-hive-env.XXXXXXXX)"; trap 'rm -rf "$tmp"' EXIT
env="$tmp/hive.env"; (umask 077; cat > "$env")
'''

_RUN_HIVE = r'''
# a path no task can point elsewhere: neither it nor a directory above it is the person's or
# writable by them (a link in such a directory could be changed to name their agent's socket)
fixed() {
  p="$1"
  while :; do
    if [ -O "$p" ] || [ -w "$p" ]; then return 1; fi
    [ "$p" = / ] && return 0
    p="$(dirname -- "$p")"
  done
}
mounts=""
for m in "$@"; do
  case "$m" in
    *:machine)
      src="${m%:machine}"
      real="$(readlink -f -- "$src" 2>/dev/null || true)"
      why=""
      if [ -z "$real" ] || [ ! -e "$real" ]; then why="not on the machine"
      else
        case "$real" in
          /|/proc|/proc/*|/sys|/sys/*|/dev|/dev/*|*/docker.sock*|*[!A-Za-z0-9._/-]*) why="it is $real" ;;
          *) { fixed "$src" && fixed "$real"; } || why="the person can change it" ;;
        esac
      fi
      if [ -n "$why" ]; then echo "swarmai-hive: $src is not mounted: $why" >&2; continue; fi
      mounts="$mounts --mount type=bind,src=$real,dst=$src,readonly"
      continue ;;
  esac
  src="${m%:ro}"
  [ -e "$src" ] || continue
  if [ "$src" = "$m" ]; then mounts="$mounts -v $src:$src"; else mounts="$mounts -v $src:$src:ro"; fi
done
home_real="$(readlink -f "$HOME" 2>/dev/null || echo "$HOME")"
case "$home_real" in
  "$HOME"|*" "*) ;;
  /?*) mounts="$mounts -v $home_real:$home_real" ;;
esac
sec=""
docker_major="$(docker version -f '{{.Client.Version}}' 2>/dev/null | cut -d. -f1 || true)"
case "$docker_major" in
  ''|*[!0-9]*) ;;
  *) if [ "$docker_major" -ge 19 ]; then
       sec="--security-opt systempaths=unconfined"
       if docker info -f '{{.SecurityOptions}}' 2>/dev/null | grep -q 'name=seccomp'; then
         cat > "$tmp/seccomp.json" <<'SECCOMP'
''' + ssh_seccomp.profile() + r'''
SECCOMP
         sec="$sec --security-opt seccomp=$tmp/seccomp.json"
       fi
     fi ;;
esac
# shellcheck disable=SC2086
docker run -d --name swarmai-hive --restart unless-stopped --network host -u "$(id -u):$(id -g)" $sec \
  --mount type=volume,src=swarmai-hive-replay,dst=/var/lib/swarmai/replay \
  --log-driver json-file --log-opt max-size=10m --log-opt max-file=3 \
  -v "$HOME:$HOME" $mounts --env-file "$env" -e HOME="$HOME" ${attempt:+--label swarmai.attempt=$attempt} \
  "swarmai-hive-ssh:$ver" >/dev/null
'''

# An install's start: the container of this image; then every other image of the Hive (an
# earlier install's, a retry's) and the build cache, as an update's COMMIT_SH does.
START_SH = r'''
set -eu
ver="$1"; shift; attempt=""; keep="$ver"
''' + _ENV_IN + r'''
docker rm -f swarmai-hive >/dev/null 2>&1 || true
''' + _RUN_HIVE + _OLD_IMAGES_SH + _CACHE_SH + r'''
echo started
'''

# Arguments: the version, the attempt (an id update() makes for each call) and the mounts. Safe
# to run twice within one call: _run sends a command again only when ssh's connection failed
# before the machine's start marker arrived, and on a link that stalls just after the command
# began that marker can be lost. When this attempt's container already runs (labelled with the
# attempt, the old one kept as swarmai-hive-old), the second run changes nothing, so the
# container to go back to is never removed. Another update() is another attempt: it swaps.
SWAP_SH = r'''
set -eu
ver="$1"; attempt="$2"; shift 2
''' + _ENV_IN + r'''
if docker inspect swarmai-hive-old >/dev/null 2>&1 \
    && [ "$(docker inspect -f '{{index .Config.Labels "swarmai.attempt"}}' swarmai-hive 2>/dev/null)" = "$attempt" ] \
    && [ "$(docker inspect -f '{{.State.Running}}' swarmai-hive 2>/dev/null)" = "true" ]; then
  echo swapped; exit 0
fi
docker rm -f swarmai-hive-old >/dev/null 2>&1 || true
if docker inspect swarmai-hive >/dev/null 2>&1; then
  docker stop swarmai-hive >/dev/null; docker rename swarmai-hive swarmai-hive-old
fi
''' + _RUN_HIVE + r'''
echo swapped
'''

ROLLBACK_SH = r'''
set -eu
docker rm -f swarmai-hive >/dev/null 2>&1 || true
if docker inspect swarmai-hive-old >/dev/null 2>&1; then
  docker rename swarmai-hive-old swarmai-hive; docker start swarmai-hive >/dev/null; echo restored
fi
'''

# After a rollback, read-only: the version the CDF store on the machine is at, and the newest one
# the version now back can open, asked of that version's own code in its own image (its
# container may be restarting because it cannot open the store).
STORE_SH = r'''
set -eu
db="$HOME/.swarmai-hive/data/ingestion.db"
[ -f "$db" ] || exit 0
img="$(docker inspect -f '{{.Image}}' swarmai-hive)"
docker run --rm --network none -u "$(id -u):$(id -g)" -v "$HOME:$HOME" -e HOME="$HOME" -e STORE="$db" \
  "$img" /opt/swarmai/backend/.venv/bin/python -c '
import os, pathlib, sqlite3
from core.ingestion.api_v2 import SCHEMA_V2_VERSION
conn = sqlite3.connect(pathlib.Path(os.environ["STORE"]).as_uri() + "?mode=ro", uri=True)
print("store=%d" % conn.execute("PRAGMA user_version").fetchone()[0])
print("opens=%d" % SCHEMA_V2_VERSION)
'
'''

# The new container kept: the old one and every other image of the Hive go, then the build cache
# (the BuildKit records of an image built before the classic builder are only free once that
# image is gone).
COMMIT_SH = r'''
set -eu
keep="$1"
docker rm -f swarmai-hive-old >/dev/null 2>&1 || true
''' + _OLD_IMAGES_SH + _CACHE_SH

# What the Host reads of a running machine besides its Hive's answer (``machine_health``): the
# free space of the home's disk and of docker's (the same measure as the preflight's), and the
# Hive container's state and how often it died in the last "$1" seconds. Read-only. ``now``: the
# machine's own clock, against which the container's start is read (the Host's clock may differ).
HEALTH_SH = r'''
set -u
''' + _FREE_GB_FN + r'''
echo "home_free_gb=$(free_gb "$HOME")"
root="$(docker info -f '{{.DockerRootDir}}' 2>/dev/null || true)"
[ -n "$root" ] && echo "docker_free_gb=$(free_gb "$root")"
# a disk under "$2" GB free (MIN_FREE_GB): what takes it, the Hive's part and the rest (read-only;
# du is bounded, docker's sizes are its own numbers)
low="${2:-0}"; hf="$(free_gb "$HOME")"; df_="$( [ -n "$root" ] && free_gb "$root" )"
if { [ -n "$hf" ] && [ "$hf" -lt "$low" ]; } || { [ -n "$df_" ] && [ "$df_" -lt "$low" ]; }; then
  echo "used_gb=$(df -Pk "$HOME" 2>/dev/null | awk 'NR==2 {printf "%d", $3/1048576}')"
  # the Hive's own folder, and its hive-work and run worktree roots (core/worktree_base: the
  # base each pointer in its data dir names, a root holding SwarmAI's marker, on the home's
  # disk; the run root's fallback lies in the data dir, counted with it); of the roots and the
  # container's /tmp, the scratch core/hive_workspace ``clear_scratch`` removes once the Hive
  # holds no order. Measured at once, so the look stays within its time
  data="$HOME/.swarmai-hive/data"
  dev() { df -P "$1" 2>/dev/null | awk 'NR==2 {print $1}'; }
  home_dev="$(dev "$HOME")"
  root_of() {
    b="$(head -n 1 "$data/$1" 2>/dev/null)"
    case "$b" in /*) ;; *) return 0 ;; esac
    case "$b" in *..*|"$HOME/.swarmai-hive"|"$HOME/.swarmai-hive/"*) return 0 ;; esac
    [ -n "$home_dev" ] && [ -f "$b/$2/.swarmai-worktree-root" ] && [ ! -L "$b/$2" ] \
      && [ "$(dev "$b/$2")" = "$home_dev" ] \
      && printf '%s' "$b/$2"
  }
  kb() { timeout 20 du -sk "$1" 2>/dev/null | awk '{printf "%d", $1}'; }
  # a root's entries but its marker, the order and run dirs, the run root's own and one
  # holding a git checkout or changed anywhere in the last 600 s (core/hive_workspace
  # ``_root_strays``, SCRATCH_MIN_AGE_S); one find could not look through (it timed out, a
  # folder it cannot read) counts as in use, as there
  cut="$(( $(date +%s) - 600 ))"
  strays() {
    for e in "$1"/* "$1"/.[!.]* "$1"/..?*; do
      { [ -e "$e" ] || [ -L "$e" ]; } || continue
      case "${e##*/}" in .swarmai-worktree-root|so_*|run_*|.quarantine|.integrate) continue ;; esac
      g="$(timeout 10 find "$e" \( -name .git -o -newermt "@$cut" \) -print -quit 2>/dev/null)"; rc=$?
      { [ "$rc" -ne 0 ] || [ -n "$g" ]; } && continue
      printf '%s\0' "$e"
    done | timeout 20 xargs -0 -r du -sk 2>/dev/null | awk '{s += $1} END {printf "%d", s}'
  }
  hw="$(root_of hive-work-base hive-work)"; wt="$(root_of worktree-base worktrees)"
  { echo "hive_dir_gb=$(timeout 20 du -sk "$HOME/.swarmai-hive" 2>/dev/null | awk '{printf "%d", $1/1048576}')"; } &
  if [ -n "$hw" ]; then
    { echo "hive_work_kb=$(kb "$hw")"; } &
    { echo "hive_work_stray_kb=$(strays "$hw")"; } &
  fi
  if [ -n "$wt" ]; then
    { echo "worktrees_kb=$(kb "$wt")"; } &
    { echo "worktrees_stray_kb=$(strays "$wt")"; } &
  fi
  # the Hive's container's own writable layer (what its tasks wrote inside it), and its /tmp
  { echo "layer_size=$(timeout 20 docker ps -a -s --format '{{.Names}} {{.Size}}' 2>/dev/null | awk '$1 == "swarmai-hive" {print $2; exit}')"; } &
  # (but the session CLI's own folders there, which the clear keeps: core/hive_workspace
  # ``_CLI_TMP_RE``)
  { echo "ctmp_kb=$(timeout 20 docker exec swarmai-hive du -sk --exclude='claude-[0-9]*' --exclude='cc-socks*' \
      --exclude=node-compile-cache /tmp 2>/dev/null | awk '{printf "%d", $1}')"; } &
  wait
  imgs="$(docker images -q swarmai-hive-ssh 2>/dev/null | sort -u | tr '\n' ' ')"
  # shellcheck disable=SC2086
  [ -n "$imgs" ] && echo "hive_images_gb=$(docker image inspect -f '{{.Size}}' $imgs 2>/dev/null | awk '{s += $1} END {printf "%d", s/1073741824}')"
  echo "docker_df=$(docker system df --format '{{.Type}}={{.Size}}' 2>/dev/null | tr -d ' ' | tr '\n' ';')"
  if [ -n "$root" ] && [ "$(df -P "$HOME" 2>/dev/null | awk 'NR==2 {print $1}')" = "$(df -P "$root" 2>/dev/null | awk 'NR==2 {print $1}')" ]; then
    echo "same_disk=yes"; else echo "same_disk=no"; fi
fi
now="$(date -u +%s)"; echo "now=$now"
echo "container=$(docker inspect -f '{{.State.Status}} {{.State.Restarting}} {{.RestartCount}} {{.State.StartedAt}}' swarmai-hive 2>/dev/null || echo missing)"
# how often the Hive's container died in the last LOOP_WINDOW_S (docker's own event log, kept
# since the daemon started): what a loop is, where RestartCount counts the container's whole life.
# This container's, by its id: a new version an update tried and took back died under the same name
id="$(docker inspect -f '{{.Id}}' swarmai-hive 2>/dev/null || true)"
if [ -n "$id" ] && deaths="$(docker events --since "$(( now - $1 ))" --until "$now" --filter "container=$id" \
    --filter event=die --format x 2>/dev/null)"; then
  echo "deaths=$(printf '%s' "$deaths" | grep -c x)"
fi
'''

REMOVE_SH = r'''
set -u
keep=""
docker rm -f swarmai-hive swarmai-hive-old >/dev/null 2>&1 || true
docker volume rm swarmai-hive-replay >/dev/null 2>&1 || true   # downloaded tools and caches only
''' + _OLD_IMAGES_SH + _CACHE_SH + r'''
rm -rf "$HOME/.swarmai-hive/ctx"
rm -f "$HOME/.swarmai-hive/hive.env"
rm -rf "$HOME/.swarmai-hive/identity"
echo removed
'''


#: the Hive's container is in a restart loop when it died at least LOOP_RESTARTS times in the
#: last LOOP_WINDOW_S (docker's event log): a Hive that keeps failing at start (ENOSPC) dies
#: every few seconds to a minute (docker's back-off doubles up to one minute), while an update
#: stops it once and a reboot once. Where the event log cannot be read, the container's state
#: stands in: "restarting", or up for less than LOOP_UPTIME_S, with RestartCount at least
#: LOOP_RESTARTS (that count is the container's whole life, so it alone says nothing).
LOOP_RESTARTS = 3
LOOP_WINDOW_S = 600
LOOP_UPTIME_S = 120
#: hang guard of one health look (HEALTH_SH); its own name: ``_health`` waits HEALTH_TIMEOUT_S
LOOK_TIMEOUT_S = 30


def parse_health(text: str) -> dict[str, Any]:
    """HEALTH_SH's answer: ``home_free_gb`` / ``docker_free_gb`` (None when not read), the
    container's ``state`` (``missing`` when there is none), ``restarting``, ``restarts``,
    ``uptime_s`` and ``deaths`` (in the last LOOP_WINDOW_S; None when not known); and, when a
    disk was nearly full, ``usage`` (``_usage``): what takes it."""
    kv = _parse_kv(text)

    def num(v: Any) -> Optional[int]:
        return int(v) if isinstance(v, str) and v.isdigit() else None
    out: dict[str, Any] = {"home_free_gb": num(kv.get("home_free_gb")), "docker_free_gb": num(kv.get("docker_free_gb")),
                           "state": None, "restarting": False, "restarts": None, "uptime_s": None,
                           "deaths": num(kv.get("deaths"))}
    parts = (kv.get("container") or "").split()
    if parts and re.fullmatch(r"[a-z]{1,20}", parts[0]):
        out["state"] = parts[0]
    if len(parts) >= 4:
        out["restarting"] = parts[1] == "true"
        out["restarts"] = num(parts[2])
        now = num(kv.get("now"))
        try:                                   # RFC 3339 in UTC: 2026-12-14T02:30:01.123456789Z
            started: Optional[int] = calendar.timegm(time.strptime(parts[3][:19], "%Y-%m-%dT%H:%M:%S"))
        except ValueError:
            started = None
        if now is not None and started is not None and started > 0:
            out["uptime_s"] = max(0, int(now - started))
    usage = _usage(kv)
    if usage is not None:
        out["usage"] = usage
    return out


_SIZE_RE = re.compile(r"^([0-9]+(?:\.[0-9]+)?)([kMGT]?)B$")
_SIZE_UNITS = {"": 1, "k": 1e3, "M": 1e6, "G": 1e9, "T": 1e12}


def _gb(v: Any) -> Optional[float]:
    """docker's own size (``13.32GB``, ``512MB``, ``0B``) in GB, or None."""
    m = _SIZE_RE.fullmatch(v) if isinstance(v, str) else None
    return float(m.group(1)) * _SIZE_UNITS[m.group(2)] / 1e9 if m else None


def _usage(kv: dict[str, str]) -> Optional[dict[str, Any]]:
    """What takes a nearly full disk (HEALTH_SH, read-only): the home disk's ``used_gb``, the
    Hive's own part (``hive_gb``: its folder ``~/.swarmai-hive``, its images, its container's
    writable layer, and its hive-work and run worktree roots when they are on the home's
    disk), of it ``scratch_gb`` (what its tasks left outside their orders and runs: the
    container's /tmp and the roots' stray entries, which the Hive clears once it holds no
    order, core/hive_workspace ``clear_scratch``), docker's build cache (``build_cache_gb``,
    which the Hive cleans of its own steps at each update), and ``other_gb``, the rest of the
    home disk (the person's files: never touched). The images, the cache and the layer live
    on docker's disk: they count against the home disk only when it is the same one. None
    when it was not measured."""
    if "used_gb" not in kv:
        return None

    def whole(k: str) -> int:
        v = kv.get(k)
        return int(v) if isinstance(v, str) and v.isdigit() else 0
    docker = {k: _gb(v) for k, _, v in (item.partition("=") for item in (kv.get("docker_df") or "").split(";")) if k}
    cache = round(docker.get("BuildCache") or 0.0, 1)
    layer = _gb(kv.get("layer_size")) or 0.0
    roots = (whole("hive_work_kb") + whole("worktrees_kb")) / 1048576
    scratch = round((whole("ctmp_kb") + whole("hive_work_stray_kb") + whole("worktrees_stray_kb")) / 1048576, 1)
    hive = round(whole("hive_dir_gb") + whole("hive_images_gb") + layer + roots)
    same = kv.get("same_disk") == "yes"
    other = max(0, round(whole("used_gb") - whole("hive_dir_gb") - roots
                         - (whole("hive_images_gb") + cache + layer if same else 0)))
    return {"used_gb": whole("used_gb"), "hive_gb": hive, "scratch_gb": scratch,
            "build_cache_gb": cache, "other_gb": other}


def low_disk(h: Optional[dict[str, Any]]) -> Optional[int]:
    """The smaller free space (GB) of the machine's home and docker disks when it is below
    MIN_FREE_GB, else None."""
    free = [v for v in ((h or {}).get("home_free_gb"), (h or {}).get("docker_free_gb")) if isinstance(v, int)]
    return min(free) if free and min(free) < MIN_FREE_GB else None


def restart_loop(h: Optional[dict[str, Any]]) -> bool:
    """Whether the Hive's container is in a restart loop (LOOP_RESTARTS)."""
    h = h or {}
    deaths = h.get("deaths")
    if isinstance(deaths, int):
        return deaths >= LOOP_RESTARTS
    restarts, up = h.get("restarts"), h.get("uptime_s")
    if not isinstance(restarts, int) or restarts < LOOP_RESTARTS:
        return False
    if h.get("state") == "restarting" or h.get("restarting") is True:
        return True
    return h.get("state") == "running" and isinstance(up, int) and up < LOOP_UPTIME_S


def short_of_room(facts: dict[str, str]) -> Optional[int]:
    """The smaller free space (GB) of the home's disk and docker's that the preflight measured
    (``disk_free_gb``, ``docker_free_gb``), when below MIN_FREE_GB; None otherwise. The one
    check an install, an update and a restart make. ValueError when the home's was not said."""
    home = facts.get("disk_free_gb")
    if not isinstance(home, str) or not home.isdigit():
        raise ValueError("the machine did not say how much disk is free")
    docker = facts.get("docker_free_gb")
    return low_disk({"home_free_gb": int(home),
                     "docker_free_gb": int(docker) if isinstance(docker, str) and docker.isdigit() else None})


async def machine_health(host: str) -> dict[str, Any]:
    """One HEALTH_SH look at the machine (``parse_health``); SshInstallError when ssh fails.
    When the internal toolkit declares a sign-in check for *host* (``check_declared``), it runs
    beside the script, over its own connection, and the look says ``signin_checked`` and
    ``signin_ok`` (True: exit 0,
    False: any other exit of the check itself); a check that could not run or did not end
    within SIGNIN_CHECK_TIMEOUT_S leaves ``signin_ok`` out: it adds nothing, and the carrier
    keeps the last answer (core/carriers/ssh ``_keep_signin``)."""
    check = check_declared(host)
    look = _run(host, _bash(HEALTH_SH, str(LOOP_WINDOW_S), str(MIN_FREE_GB)),
                timeout=LOOK_TIMEOUT_S, step="health", tries=1)
    # its own connection beside the script's, not after it: one after the other would hold a
    # look (and open_run, which waits for one in flight) past LOOK_TIMEOUT_S
    if check is None:
        return parse_health(await look)
    text, ok = await asyncio.gather(look, signin_valid(host, check.command), return_exceptions=True)
    if isinstance(text, BaseException):
        raise text
    got = parse_health(text)
    got["signin_checked"] = True           # a check ran, whether or not it answered
    if isinstance(ok, bool):
        got["signin_ok"] = ok
    return got


#: hang guard of one sign-in check (``signin_valid``): below LOOK_TIMEOUT_S, so the look it runs
#: beside is not held longer than it already is
SIGNIN_CHECK_TIMEOUT_S = 20
#: the toolkit errors already logged by ``check_declared`` (each said once)
_CHECK_ERRORS: set[str] = set()


def check_declared(host: str) -> Optional[Any]:
    """The toolkit's sign-in check (``core.internal_toolkit.SessionCheck``) when it applies to
    *host*, else None (no toolkit, no ``session_check``, another host, or a manifest that
    cannot be used, which is logged once). Never raises."""
    from core import internal_toolkit
    try:
        decl = internal_toolkit.session_check()
    except internal_toolkit.ToolkitError as e:
        if str(e) not in _CHECK_ERRORS:
            _CHECK_ERRORS.add(str(e))
            logger.warning("ssh_provisioner: the toolkit's sign-in check cannot be used (%s)", e)
        return None
    except Exception as e:  # noqa: BLE001 — the config or the toolkit directory unreadable: no check
        logger.info("ssh_provisioner: the toolkit's sign-in check not read (%s)", type(e).__name__)
        return None
    return decl if decl is not None and decl.covers(host) else None


async def signin_valid(host: str, command: str, timeout: float = SIGNIN_CHECK_TIMEOUT_S) -> Optional[bool]:
    """Run the toolkit's sign-in check *command* on the machine (no agent forwarded, one
    attempt): True when it exited 0, False when the check itself exited with another code,
    None when that is not known (ssh could not connect or failed, the check did not begin,
    exit 255, which is also ssh's own failure, or it ran past *timeout* and was ended). What it
    prints is never kept or logged: a sign-in tool may print a link or a token. Never raises
    but for cancellation."""
    try:
        returncode, out, _err = await process_group.run_async(
            *_ssh_cmd(host, f"printf '{BEGUN}\\n'; {command}"), timeout=timeout, grace=0,
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL)
    except asyncio.TimeoutError:
        logger.info("ssh_provisioner: the sign-in check on %s did not end within %ss", host, timeout)
        return None
    except (OSError, SshInstallError) as e:
        logger.info("ssh_provisioner: the sign-in check on %s could not run (%s)", host, type(e).__name__)
        return None
    if (BEGUN.encode() + b"\n") not in (out or b"") or returncode == 255:
        logger.info("ssh_provisioner: the sign-in check on %s did not run (exit %s)", host, returncode)
        return None
    return returncode == 0


def _forget_health(machine_id: str) -> None:
    """The carrier's last health look at the machine is dropped (core/carriers/ssh): after an
    install or update that put a new container in place and cleared the cache, or a removal,
    it describes a machine that is no longer there; the next probe looks again."""
    from core.carriers import ssh as ssh_carrier
    ssh_carrier.forget_health(machine_id)


#: what the person does on the machine when docker is not usable there (the preflight's
#: ``docker``): the one thing SwarmAI asks of a machine besides SSH, it does not install it
DOCKER_HINTS = {
    "missing": "docker is not installed on the machine; install Docker Engine there "
               "(https://docs.docker.com/engine/install/), then Retry",
    "denied": "this user may not use docker on the machine; add it to the docker group there "
              "(sudo usermod -aG docker $USER, then sign in again), then Retry",
    "stopped": "docker is installed on the machine but not running; start it there "
               "(sudo systemctl start docker), then Retry",
}


def _ssh_hint(error: str, host: str) -> str:
    """What the person can do when this Mac cannot reach the machine over SSH, read from ssh's
    own error line (``ssh_tunnel.error_line``); '' when it says nothing known."""
    low = error.lower()
    if "permission denied" in low:
        return (f"; this computer cannot sign in to {host} without a password: add your SSH key there "
                f"(ssh-copy-id {host}) or renew your SSH certificate, then Retry")
    if "host key verification failed" in low:
        return f"; this computer does not know {host}'s host key yet: run ssh {host} once in a terminal and accept it, then Retry"
    if "could not resolve hostname" in low or "name or service not known" in low:
        return f"; {host} does not resolve from this computer: check the name, or join the network it is on, then Retry"
    if any(w in low for w in ("timed out", "connection refused", "no route to host", "did not finish within")):
        return f"; {host} does not answer on SSH: check that it is running and reachable from this computer, then Retry"
    return ""


def _parse_kv(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for ln in text.splitlines():
        k, sep, v = ln.partition("=")
        if sep and re.fullmatch(r"[a-z_]{1,20}", k):
            out[k] = v.strip()
    return out


# -- the package ---------------------------------------------------------------------------

def _host_version() -> str:
    from core import hive_idle
    v = hive_idle._host_version()
    if v is None:
        raise SshInstallError("this Host has no release version to install (a development build)")
    return v


async def _session(acct: dict[str, Any], region: str):
    from hive.provisioner import HiveProvisioner
    return await HiveProvisioner(Path(_db_path()))._session(acct, region, "manage")


async def _bucket(acct: dict[str, Any], region: str) -> str:
    """The account's SwarmAI bucket in *region* (the one EC2 Hives use; created when there is
    none, ``HiveProvisioner._ensure_s3_bucket``)."""
    from hive.provisioner import HiveProvisioner
    return await HiveProvisioner(Path(_db_path()))._ensure_s3_bucket(
        await _session(acct, region), region, str(acct.get("account_id") or ""))


async def _package(acct: dict[str, Any], region: str, bucket: str, version: str,
                   at_version: bool = False) -> bytes:
    """The release package of *version* of this Host's build. First the one beside this Host's
    checkout (``provisioner._local_package``: of the Host's build, its sha256 the one its
    build.json names): the package reaches an SSH machine over ssh from this Host, so the
    bucket is not on its way, and fetching the same bytes back from it can take longer than
    the whole update on a slow link. Else from the account's bucket (put there first when it
    is not, as an EC2 deploy and update do: ``_sync_release_to_s3`` with the Host's build
    identity, which also makes it when nobody published it, hive/host_artifacts), checked
    against the ``checksums.txt`` beside it. *at_version*: the machine already runs
    *version*, so only a package of the Host's build is taken (BuildPackageMissing otherwise,
    before anything reaches the machine)."""
    from core import build_identity
    from hive.provisioner import HiveProvisioner, _local_package, bucket_owner
    host_build = await asyncio.to_thread(build_identity.current)
    want = build_identity.reported_id(host_build)
    if want is not None:
        local = await asyncio.to_thread(_local_package, version, want)
        if local is not None:
            logger.info("ssh_provisioner: the package v%s of build %s is taken from beside this Host's "
                        "checkout", version, want)
            return local[0]
    prov = HiveProvisioner(Path(_db_path()))
    session = await _session(acct, region)
    await prov._sync_release_to_s3(session, bucket, version, region, str(acct.get("account_id") or ""),
                                   build=host_build, strict=at_version)
    name = f"swarmai-hive-v{version}-linux-arm64.tar.gz"

    def get() -> tuple[bytes, str]:
        s3 = session.client("s3", region_name=region)
        owner = bucket_owner(bucket)
        data = s3.get_object(Bucket=bucket, Key=f"v{version}/{name}", **owner)["Body"].read()
        sums = s3.get_object(Bucket=bucket, Key=f"v{version}/checksums.txt", **owner)["Body"].read().decode()
        return data, sums

    data, sums = await asyncio.to_thread(get)
    want = next((ln.split()[0].lower() for ln in sums.splitlines() if name in ln and ln.split()), "")
    if not re.fullmatch(r"[0-9a-f]{64}", want) or hashlib.sha256(data).hexdigest() != want:
        raise SshInstallError(f"image: the package v{version} does not match its checksums.txt; not installed")
    return data


def _tag(version: str, package: Optional[bytes] = None) -> str:
    """The image's tag: the Hive's version, the credential helper's version and the digest of the
    package it is built from (its first 12 hex digits), so an image of another build of the same
    version, or one built before the helper was in it, is never taken as it is (BUILD_SH keeps a
    tag it has). Without *package*: the tag an image built before the digest was in it has (a
    machine whose config records no ``image_tag`` runs one)."""
    if package is None:
        return f"{version}-h{ssh_identity.HELPER_VERSION}"
    return f"{version}-h{ssh_identity.HELPER_VERSION}-p{hashlib.sha256(package).hexdigest()[:12]}"


async def _helper(facts: dict[str, str]) -> bytes:
    """The credential helper for the machine's architecture, checked against its SHA256."""
    return await asyncio.to_thread(ssh_identity.helper_binary, facts.get("arch", ""))


def _context(package: bytes, helper: bytes) -> bytes:
    """The image's build context as a tar: the Dockerfile, the checked package and the checked
    credential helper."""
    from hive.ssh_image import DOCKERFILE
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, body, mode in (("Dockerfile", DOCKERFILE.encode(), 0o644), ("swarmai-hive.tar.gz", package, 0o644),
                                 ("aws_signing_helper", helper, 0o755)):
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = len(body), mode, int(time.time())
            tar.addfile(info, io.BytesIO(body))
    return buf.getvalue()


# -- the role (D4) --------------------------------------------------------------------------

def role_name(name: str) -> str:
    return f"SwarmAI-Hive-{name}"


async def _ensure_role(acct: dict[str, Any], region: str, name: str, trust: dict[str, Any]) -> str:
    """The Hive's role, created or brought up to date: the EC2 Hive's inline policy and
    ``HiveName`` tag (hive/provisioner._put_hive_role_policy), with the trust policy *trust*."""
    from hive.provisioner import MANAGED_TAG, _boundary_arn, _put_hive_role_policy
    session = await _session(acct, region)
    rname = role_name(name)

    def ensure() -> str:
        iam = session.client("iam")
        doc = json.dumps(trust)
        try:
            kwargs: dict[str, Any] = {}
            boundary = _boundary_arn(session, iam)
            if boundary:
                kwargs["PermissionsBoundary"] = boundary
            arn = iam.create_role(RoleName=rname, AssumeRolePolicyDocument=doc,
                                  Description=f"SwarmAI Hive role for the SSH machine {name}",
                                  Tags=[{"Key": "HiveName", "Value": name}, MANAGED_TAG], **kwargs)["Role"]["Arn"]
        except iam.exceptions.EntityAlreadyExistsException:
            arn = iam.get_role(RoleName=rname)["Role"]["Arn"]
            iam.update_assume_role_policy(RoleName=rname, PolicyDocument=doc)
        _put_hive_role_policy(iam, rname)
        return arn

    return await asyncio.to_thread(ensure)


async def _role_trust(acct: dict[str, Any], region: str, name: str) -> dict[str, Any]:
    """The trust policy the Hive's role has now ({} when there is no such role)."""
    session = await _session(acct, region)

    def get() -> dict[str, Any]:
        iam = session.client("iam")
        try:
            doc = iam.get_role(RoleName=role_name(name))["Role"].get("AssumeRolePolicyDocument") or {}
        except iam.exceptions.NoSuchEntityException:
            return {}
        if isinstance(doc, str):
            from urllib.parse import unquote
            doc = json.loads(unquote(doc))
        return doc if isinstance(doc, dict) else {}
    return await asyncio.to_thread(get)


async def _set_role_trust(acct: dict[str, Any], region: str, name: str, trust: dict[str, Any]) -> None:
    session = await _session(acct, region)
    await asyncio.to_thread(lambda: session.client("iam").update_assume_role_policy(
        RoleName=role_name(name), PolicyDocument=json.dumps(trust)))


def _also_roles_anywhere(trust: dict[str, Any], anchor_arn: str, cn: str) -> dict[str, Any]:
    """*trust* as it is (the person's role a machine was installed with) and this install's
    Roles Anywhere certificate: a moving machine's old and new container both get credentials."""
    kept = [st for st in (trust.get("Statement") or []) if isinstance(st, dict)
            and not str(st.get("Sid") or "").startswith("RolesAnywhere")]
    return {"Version": "2012-10-17", "Statement": kept + [ssh_identity.roles_anywhere_statement(anchor_arn, cn)]}


async def _delete_role(acct: dict[str, Any], region: str, name: str) -> None:
    session = await _session(acct, region)

    def delete() -> None:
        iam = session.client("iam")
        rname = role_name(name)
        try:
            for p in iam.list_role_policies(RoleName=rname).get("PolicyNames", []):
                iam.delete_role_policy(RoleName=rname, PolicyName=p)
            iam.delete_role(RoleName=rname)
        except iam.exceptions.NoSuchEntityException:
            pass

    await asyncio.to_thread(delete)


# -- the steps ------------------------------------------------------------------------------

def _hash(password: str) -> str:
    import bcrypt
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(14)).decode()


def env_file(row: dict[str, Any], cfg: dict[str, Any], pass_hash: str, region: str) -> bytes:
    """The container's environment file. Every value has a fixed shape (checked here again):
    an environment file has no quoting."""
    lines = {
        "SWARMAI_MODE": "hive", "SWARMAI_CARRIER": CARRIER,
        "SWARMAI_PORT": str(int(cfg["remote_port"])),
        "SWARM_DATA_DIR": f"{cfg['_home']}/.swarmai-hive/data",
        "SWARMAI_HIVE_NAME": row["name"], "SWARMAI_HIVE_BUCKET": row["s3_bucket"], "AWS_REGION": region,
        "AWS_PROFILE": cfg.get("aws_profile") or f"swarmai-hive-{row['name']}",
        "CLAUDE_CODE_USE_BEDROCK": "1", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "SWARM_RESUME_VIA_QUERY": "true",
        "HIVE_USER": row["auth_user"], "HIVE_PASS_HASH": pass_hash,
    }
    for k, v in lines.items():
        if not re.fullmatch(r"[A-Za-z0-9_./:$@+-]{1,200}", v):
            raise SshInstallError(f"start: {k} has an unexpected value")
    return ("".join(f"{k}={v}\n" for k, v in lines.items())).encode()


async def _health(machine_id: str, timeout: float = HEALTH_TIMEOUT_S, version: Optional[str] = None) -> None:
    """``/health`` through the tunnel answers ``healthy`` (at *version* when given)."""
    import httpx
    from core.carriers.ssh import config
    row = await _row(machine_id)
    cfg = config(row)
    end = time.monotonic() + timeout
    last = ""
    while time.monotonic() < end:
        try:
            await ssh_tunnel.ensure(machine_id, cfg["ssh_host"], cfg["local_port"], cfg["remote_port"])
            async with httpx.AsyncClient(timeout=5) as c:
                r = await c.get(f"http://127.0.0.1:{cfg['local_port']}/health")
            d = r.json() if r.status_code == 200 else {}
            if d.get("status") == "healthy" and (version is None or str(d.get("version")) == version):
                return
            last = f"HTTP {r.status_code}, version {d.get('version')}"
        except Exception as e:  # noqa: BLE001 — not up yet
            last = str(e)[:200] or type(e).__name__
        await asyncio.sleep(3)
    raise SshInstallError(f"start: the Hive did not answer /health within {timeout:.0f}s ({last})")


def _who(facts: dict[str, str]) -> tuple[int, int, str, str]:
    """The uid, gid, user name and home the machine's preflight reported, each of a fixed
    shape (they go into the image build and the environment file)."""
    try:
        uid, gid = int(facts["uid"]), int(facts["gid"])
    except (KeyError, ValueError):
        raise SshInstallError("preflight: the machine did not say who the user is") from None
    user, home = facts.get("user", ""), facts.get("home", "")
    if uid < 0 or gid < 0 or not re.fullmatch(r"[a-z_][a-z0-9_.-]{0,31}", user) \
            or not re.fullmatch(r"/[A-Za-z0-9._/-]{1,200}", home) or ".." in home:
        raise SshInstallError("preflight: unexpected user name or home directory")
    return uid, gid, user, home


def _region(acct_row: dict[str, Any]) -> str:
    """The account's region, of a region's shape: it is written into the machine's AWS config."""
    from core.hive_ssh_mode import REGION_RE
    region = acct_row.get("default_region") or "us-east-1"
    if not REGION_RE.fullmatch(region):
        raise SshInstallError("the SwarmAI account's region has an unexpected value")
    return region


async def _install(machine_id: str) -> None:
    """Steps 1-6 (module docstring); each failure ends the row in 'error' with why."""
    from core.carriers.ssh import config
    from hive import accounts
    row = await _row(machine_id)
    raw = json.loads(row.get("carrier_config") or "{}")
    cfg = config(row)
    host, name = cfg["ssh_host"], row["name"]
    acct_row = await _account(row["account_ref"])
    region = _region(acct_row)
    version = _host_version()

    try:
        out = await _run(host, _bash(PREFLIGHT_SH, str(cfg["remote_port"])), step="preflight")
    except SshInstallError as e:               # the first contact: say what the person can do about it
        raise SshInstallError(f"{e}{_ssh_hint(str(e), host)}") from None
    facts = _parse_kv(out)
    if facts.get("docker") != "ok":
        raise SshInstallError(f"preflight: {DOCKER_HINTS.get(facts.get('docker', ''), DOCKER_HINTS['missing'])}")
    if facts.get("port") == "taken" and facts.get("hive_container") != "yes":
        raise SshInstallError(f"preflight: port {cfg['remote_port']} is taken on the machine by another program; "
                              "free it there, then Retry")
    try:
        short = short_of_room(facts)
    except ValueError:
        raise SshInstallError("preflight: the machine did not say how much disk is free") from None
    if short is not None:
        raise SshInstallError(f"preflight: less than {MIN_FREE_GB} GB free in the home directory or on docker's "
                              "disk; free some space there, then Retry")
    uid, gid, user, home = _who(facts)
    desc = f"{facts.get('arch', '?')} · {facts.get('cores', '?')} vCPU · {facts.get('mem_gb', '?')} GB"
    found: dict[str, Any] = {"_home": home}
    if raw.get("mounts_auto"):                 # added without mounts: the machine's own, found now
        found["mounts"] = cfg["mounts"] = _found_mounts(facts, home)
    await _set(machine_id, instance_type=desc)
    await _merge_config(machine_id, **found)
    cfg["_home"] = home

    if not row.get("s3_bucket"):
        bucket = await _bucket(acct_row, region)
        await _set(machine_id, s3_bucket=bucket)
        row["s3_bucket"] = bucket

    package = await _package(acct_row, region, row["s3_bucket"], version)
    helper = await _helper(facts)
    tag = _tag(version, package)
    await _run(host, _bash(BUILD_SH, tag, str(uid), str(gid), user, home), _context(package, helper),
               BUILD_TIMEOUT_S, "image")

    cn = ssh_identity.cn_for(name, machine_id)
    ca, anchor, hive_role, profile_arn = await _identity_aws(acct_row, region, name, cn)
    await _set(machine_id, iam_role_name=role_name(name))
    # recorded at once: a removal deletes the profile even when a later step fails
    await _merge_config(machine_id, profile_arn=profile_arn, identity_region=region)
    not_after = await _new_certificate(host, tag, ca, cn)
    aws_profile = f"swarmai-hive-{name}"
    await _run(host, _bash(PROFILE_SH, name, anchor, profile_arn, hive_role, region), step="profile")
    await _check_identity(host, tag, aws_profile, name)
    await _merge_config(machine_id, identity=IDENTITY, anchor_arn=anchor, role_arn=hive_role, cn=cn,
                        not_after=not_after, aws_profile=aws_profile, renew_error=None)
    cfg["aws_profile"] = aws_profile

    password = row.get("auth_password") or secrets.token_urlsafe(24)
    user_name = row.get("auth_user") or "admin"
    await _set(machine_id, auth_user=user_name, auth_password=password)
    row.update(auth_user=user_name, auth_password=password)
    pass_hash = await asyncio.to_thread(_hash, password)
    await _run(host, _bash(START_SH, tag, *_container_mounts(cfg)), env_file(row, cfg, pass_hash, region),
               timeout=120, step="start")
    await _health(machine_id, version=version)
    await _merge_config(machine_id, image_tag=tag)          # the image the container runs (renew)
    await _set(machine_id, status="running", version=version, error_message=None)
    _forget_health(machine_id)
    logger.info("ssh_provisioner: %s runs the Hive v%s", name, version)


#: ``carrier_config.identity`` of a machine with its own identity (one installed on a profile of
#: the person's has none, and moves to it in its next update)
IDENTITY = "rolesanywhere"
#: a just-created role can take a few seconds before Roles Anywhere accepts it in a profile
PROFILE_TRIES = 5


async def _identity_aws(acct: dict[str, Any], region: str, name: str, cn: str,
                        keep_trust: bool = False) -> tuple[Any, str, str, str]:
    """In AWS: the Host's CA and its trust anchor in *region*, the Hive's role trusting only a
    certificate of that anchor with the CN *cn* (*keep_trust*: and what it trusts now), and the
    machine's Roles Anywhere profile. (CA, anchor ARN, role ARN, profile ARN)."""
    session = await _session(acct, region)
    ca, anchor = await asyncio.to_thread(ssh_identity.anchor_for, session, str(acct.get("account_id") or ""), region)
    trust = ssh_identity.trust_policy(anchor, cn)
    if keep_trust:
        trust = _also_roles_anywhere(await _role_trust(acct, region, name), anchor, cn)
    hive_role = await _ensure_role(acct, region, name, trust)
    for attempt in range(PROFILE_TRIES):
        try:
            profile_arn = await asyncio.to_thread(ssh_identity.ensure_profile, session, region,
                                                  f"swarmai-hive-{name}", hive_role)
            break
        except Exception as e:  # noqa: BLE001 — only AWS's "not yet" is waited out, anything else raised
            code = ((getattr(e, "response", None) or {}).get("Error") or {}).get("Code")
            if code != "ValidationException" or attempt == PROFILE_TRIES - 1:
                raise
            await asyncio.sleep(5)
    _check_arns(anchor, hive_role, profile_arn)
    return ca, anchor, hive_role, profile_arn


def _check_arns(*arns: Any) -> None:
    """Each value written into the machine's AWS config is an ARN of a fixed shape."""
    for arn in arns:
        if not isinstance(arn, str) or not _ARN_RE.fullmatch(arn):
            raise SshInstallError("identity: an ARN for the machine's AWS config has an unexpected value")


_CSR_RE = re.compile(r"-----BEGIN CERTIFICATE REQUEST-----[A-Za-z0-9+/=\s]+-----END CERTIFICATE REQUEST-----")


async def _new_certificate(host: str, tag: str, ca: Any, cn: str, profile: tuple = ()) -> float:
    """A new key on the machine (KEYGEN_SH), its certificate signed here for *cn* and put next
    to it (CERT_SH). With *profile* (PROFILE_SH's arguments: a new trust anchor), the profile
    is written in the same script, so the files and the anchor the profile names always match.
    The certificate's end (Unix seconds)."""
    out = await _run(host, _bash(KEYGEN_SH, tag), timeout=120, step="identity key")
    m = _CSR_RE.search(out)
    if not m:
        raise SshInstallError("identity key: the machine gave no certificate request")
    pem, not_after = await asyncio.to_thread(ssh_identity.sign_csr, ca, m.group(0) + "\n", cn)
    await _run(host, _bash(CERT_SH + PROFILE_SH, *profile) if profile else _bash(CERT_SH), pem.encode(),
               step="identity certificate")
    return not_after


async def _check_identity(host: str, tag: str, aws_profile: str, name: str) -> None:
    """*aws_profile* resolves, inside the image, to the Hive's role. IAM is eventually
    consistent: a new role or trust can take a few seconds to be assumable."""
    got: Any = ""
    for _ in range(6):
        out = await _retry_identity(host, tag, aws_profile)
        got = _arn(out)
        if f":assumed-role/{role_name(name)}/" in got:
            return
        await asyncio.sleep(5)
    raise SshInstallError(f"profile check: {aws_profile} does not resolve to {role_name(name)} "
                          f"({str(got)[:80] or 'no answer'})")


def _arn(out: str) -> str:
    """The ARN the identity script printed last (a JSON string), or ''."""
    try:
        got = json.loads(out.strip().splitlines()[-1]) if out.strip() else ""
    except ValueError:
        return ""
    return got if isinstance(got, str) else ""


async def _retry_identity(host: str, tag: str, aws_profile: str) -> str:
    try:
        # one attempt each: _check_identity's own loop tries again
        return await _run(host, _bash(IDENTITY_SH, tag, aws_profile), timeout=120, step="profile check", tries=1)
    except SshInstallError as e:
        logger.info("ssh_provisioner: profile check not yet (%s)", e)
        return ""


async def _account(account_ref: str) -> dict[str, Any]:
    import aiosqlite
    async with aiosqlite.connect(_db_path()) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute("SELECT * FROM hive_accounts WHERE id = ?", (account_ref,))
        got = await cur.fetchone()
    if got is None:
        raise SshInstallError("the machine's account is not known here")
    return dict(got)


async def _guarded(machine_id: str, coro) -> None:
    try:
        await coro
    except Exception as e:  # noqa: BLE001 — every failure ends in 'error' with why
        why = str(e) if isinstance(e, (SshInstallError, ssh_identity.IdentityError, ValueError)) \
            else f"{type(e).__name__}: {str(e)[:200]}"
        logger.warning("ssh_provisioner: %s failed (%s)", machine_id, why)
        try:
            await _set(machine_id, status="error", error_message=why[:500])
        except Exception:  # noqa: BLE001 — the row may be gone
            pass


_TASKS: set[asyncio.Task] = set()


def _keep(coro, name: str) -> None:
    task = asyncio.get_running_loop().create_task(coro, name=name)
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)


async def add(ssh_host: str, name: Optional[str] = None, mounts: Optional[tuple] = None,
              reaches_private: bool = True, general_tasks: bool = True,
              remote_port: int = 18321) -> dict[str, Any]:
    """Record a new SSH machine (``provisioning``) and install it in the background.
    ValueError for unusable settings; LookupError when the SwarmAI account is not connected;
    FileExistsError for a name already taken. Only *ssh_host* is needed: *mounts* None are
    found on the machine by the install (and again at each update); given ones are kept as
    given. The machine's AWS identity is its own (``_identity_aws``)."""
    import uuid

    import aiosqlite
    from hive import accounts
    check_settings(ssh_host, None if mounts is None else list(mounts), remote_port)
    name = name or default_name(ssh_host)
    if not NAME_RE.fullmatch(name):
        raise ValueError("a name is lower-case letters, digits and hyphens, starting with a letter")
    if accounts.swarmai_account() is None:
        raise LookupError("connect the SwarmAI account first (Settings)")
    await accounts.ensure_swarmai_row(Path(_db_path()))
    cfg = {"ssh_host": ssh_host, "remote_port": int(remote_port), "local_port": await _free_local_port(),
           "reaches_private": bool(reaches_private),
           "general_tasks": bool(general_tasks), "mounts": list(mounts or ()), "mounts_auto": mounts is None}
    from core.boot_id import BOOT_ID
    now = _iso()
    row = {"id": str(uuid.uuid4()), "name": name, "account_ref": accounts.SWARMAI_ROW_ID,
           "region": (accounts.swarmai_account() or {}).get("region") or "us-east-1",
           "instance_type": "ssh", "status": "provisioning", "claim_boot": BOOT_ID, "carrier": CARRIER,
           "carrier_config": json.dumps(cfg), "auth_user": "admin", "created_at": now, "updated_at": now}
    async with accounts.fleet_lock, aiosqlite.connect(_db_path()) as conn:
        await conn.execute("PRAGMA busy_timeout = 3000")
        from core import hive_alias
        # its name is never another machine's name or alias (regardless of case): --hive
        # would then mean two machines
        taken = hive_alias.name_taken(name, await hive_alias.rows_of(conn))
        if taken:
            raise FileExistsError(taken)
        cols = ", ".join(row)
        await conn.execute(f"INSERT INTO hive_instances ({cols}) VALUES ({', '.join('?' for _ in row)})",
                           tuple(row.values()))
        await conn.commit()
    _keep(_guarded(row["id"], _install(row["id"])), f"ssh-install-{row['id'][:8]}")
    return {k: v for k, v in row.items() if k not in ("carrier_config", "claim_boot")} | {"config": cfg}


async def retry(machine_id: str) -> None:
    """Run the install again (a row in 'error'): every step that is already done is kept."""
    import aiosqlite
    from core.boot_id import BOOT_ID
    from hive import claims
    async with aiosqlite.connect(_db_path()) as conn:
        await conn.execute("PRAGMA busy_timeout = 3000")
        cur = await conn.execute("UPDATE hive_instances SET status = 'provisioning', error_message = NULL, "
                                 "claim_boot = ?, updated_at = datetime('now') "
                                 "WHERE id = ? AND carrier = ? AND status = 'error'",
                                 (BOOT_ID, machine_id, CARRIER))
        await conn.commit()
    if cur.rowcount == 0:
        raise RuntimeError("only an SSH machine in error is retried")
    claims.claimed(machine_id)
    _keep(_guarded(machine_id, _install(machine_id)), f"ssh-retry-{machine_id[:8]}")


def _failed_update(version: str, why: str, then: str) -> str:
    """The machine's error after a failed update, at most 500 characters: *why* is what is
    shortened, never *then* (what became of the machine, and what to do)."""
    head = f"update to v{version} failed: "
    return head + why[:max(0, 500 - len(head) - len(then))] + then


async def _rolled_back(host: str, version: str) -> str:
    """What a rollback left, for the machine's error: the previous version runs again, or it was
    started again and cannot open the CDF store *version* migrated before it failed, so the
    Hive stays silent until the machine is updated again."""
    try:
        got = _parse_kv(await _run(host, _bash(STORE_SH), timeout=60, step="store check"))
        at, opens = int(got.get("store") or 0), int(got.get("opens") or 0)
    except Exception as e:  # noqa: BLE001 — a note for the person; the rollback itself is done
        logger.warning("ssh_provisioner: the store on %s was not read after the rollback (%s)", host, e)
        return ("; the previous version was started again (whether it can open the store was not found "
                "out: if this Hive does not answer, update the machine again in Swarm Out settings)")
    if at <= opens:
        return "; the previous version was started again"
    return (f"; the previous version was started again but cannot open the store v{version} already "
            f"migrated (schema {at}, it opens up to {opens}), so this Hive does not answer. Nothing is "
            "lost: update the machine again (Swarm Out settings) to go on")


async def update(machine_id: str, version: str) -> bool:
    """A claimed ('updating') machine to *version*: new image, container swapped, ``/health``
    at that version and the new container's identity the Hive's role; the old container
    restored when the new one does not come up. A machine without its own identity yet
    (installed on a profile of the person's) moves to it here (design §4.5): before the swap
    the role trusts both, the new container uses a new profile ``swarmai-hive-<name>-ra``;
    once the new one is kept, the role trusts only the certificate and the old profile is
    removed. Ends 'running' (either version) or 'error' with why. Returns False when the same
    target should be tried again (the SSH follow tries it at its next look): the package of
    the Host's build is still being made by this Host (hive/host_artifacts) or the release
    could not be read (a BuildPackageMissing that is not final), it could not be made for a
    reason that runs out (``host_artifacts.package_expires``: ``hive_idle.follows`` holds the
    machine until then), or the machine moved to its version on another build while the
    Host's own package is being made; True otherwise."""
    from core.carriers.ssh import config
    swapped = committed = False
    try:
        if not VERSION_RE.fullmatch(version):
            raise SshInstallError("update: unexpected version")
        row = await _row(machine_id)
        cfg = config(row)
        host, name = cfg["ssh_host"], row["name"]
        facts = _parse_kv(await _run(host, _bash(PREFLIGHT_SH, str(cfg["remote_port"])), step="preflight"))
        uid, gid, user, home = _who(facts)
        # room for the new image beside the running one (it builds before the old one goes):
        # the install's check, after the Hive's own build cache and unused images are gone
        try:
            if short_of_room(facts) is not None:
                facts.update(_parse_kv(await _run(host, _bash(ROOM_SH, cfg["image_tag"] or ""), step="update room")))
                short = short_of_room(facts)
            else:
                short = None
        except ValueError:
            raise SshInstallError("preflight: the machine did not say how much disk is free") from None
        if short is not None:
            return await _no_room(machine_id, version, facts, short)
        if cfg["mounts_auto"]:                 # a directory added to the machine since is mounted now
            cfg["mounts"] = _found_mounts(facts, home)
        acct = await _account(row["account_ref"])
        region = _region(acct)
        package = await _package(acct, region, row["s3_bucket"], version,
                                 at_version=str(row.get("version") or "").removeprefix("v") == version)
        helper = await _helper(facts)
        tag = _tag(version, package)
        await _run(host, _bash(BUILD_SH, tag, str(uid), str(gid), user, home), _context(package, helper),
                   BUILD_TIMEOUT_S, "image")
        moving = cfg["identity"] != IDENTITY
        if moving:                             # the old container keeps its profile and the trust in it
            cn = ssh_identity.cn_for(name, machine_id)
            ca, anchor, hive_role, profile_arn = await _identity_aws(acct, region, name, cn, keep_trust=True)
            await _merge_config(machine_id, profile_arn=profile_arn, identity_region=region)
            not_after = await _new_certificate(host, tag, ca, cn)
            cfg["aws_profile"] = f"swarmai-hive-{name}-ra"
            await _run(host, _bash(PROFILE_SH, f"{name}-ra", anchor, profile_arn, hive_role, region), step="profile")
            await _check_identity(host, tag, cfg["aws_profile"], name)
        # the environment again, from the Host (on stdin): nothing found on the machine is used
        if not row.get("auth_password"):
            raise SshInstallError("update: the machine has no password recorded; retry its install")
        cfg["_home"] = home
        pass_hash = await asyncio.to_thread(_hash, row["auth_password"])
        await _run(host, _bash(SWAP_SH, tag, secrets.token_hex(8), *_container_mounts(cfg)),
                   env_file(row, cfg, pass_hash, region),
                   timeout=180, step="update")
        swapped = True
        await _health(machine_id, version=version)
        got = _arn(await _run(host, _bash(WHOAMI_SH), timeout=120, step="identity check"))
        if f":assumed-role/{role_name(name)}/" not in got:
            raise SshInstallError(f"identity check: the new container is not {role_name(name)} ({got[:80] or 'no answer'})")
        await _run(host, _bash(COMMIT_SH, tag), timeout=120, step="update")
        committed = True
        if moving:                             # the identity the running container has, recorded at once
            await _merge_config(machine_id, identity=IDENTITY, anchor_arn=anchor, role_arn=hive_role, cn=cn,
                                not_after=not_after, aws_profile=cfg["aws_profile"], renew_error=None,
                                move_pending=True)
            await _set(machine_id, version=version)
            await _finish_move(machine_id)
        if cfg["mounts_auto"]:                 # recorded once the container with them is the one running
            await _merge_config(machine_id, mounts=cfg["mounts"])
        await _merge_config(machine_id, image_tag=tag)      # the image the container runs (renew)
        await _set(machine_id, status="running", version=version, error_message=None)
        _forget_health(machine_id)
        logger.info("ssh_provisioner: %s updated to v%s", name, version)
        from core import build_identity
        from hive import host_artifacts
        want = await asyncio.to_thread(build_identity.current_id)
        return not (want and host_artifacts.building("package", version, want))
    except Exception as e:  # noqa: BLE001 — restore what ran before, say why
        why, then = str(e), ""
        # before the swap the old container never stopped: the machine still runs it; once the
        # new one is kept (committed) there is no old one, and the new one runs
        still_runs = not swapped or committed
        if swapped and not committed:
            try:
                row = await _row(machine_id)
                await _run(config(row)["ssh_host"], _bash(ROLLBACK_SH), timeout=120, step="rollback")
                still_runs = True
                then = await _rolled_back(config(row)["ssh_host"], version)
            except Exception as e2:  # noqa: BLE001
                then = f"; restoring the previous version failed too ({str(e2)[:120]})"
        logger.warning("ssh_provisioner: update of %s failed (%s%s)", machine_id, why, then)
        try:
            kept = {"version": version} if committed else {}    # the new container is the one running
            await _set(machine_id, status="running" if still_runs else "error",
                       error_message=_failed_update(version, why, then), **kept)
        except Exception:  # noqa: BLE001
            pass
        from hive.provisioner import BuildPackageMissing
        if not isinstance(e, BuildPackageMissing):
            return True
        from core import build_identity
        from hive import host_artifacts
        want = build_identity.current_id()       # read already (by _package)
        return e.final and not host_artifacts.package_expires(version, want)


async def _no_room(machine_id: str, version: str, facts: dict[str, str], short: int) -> bool:
    """An update that does not start for want of room: the claim given back (the machine runs as
    before), why on its row, and the disks recorded as the machine's health (``disk_full``:
    placement skips it and Needs You says so after BLOCKED_AFTER_S). False: the next follow
    tries again, once room was made."""
    from core.carriers import ssh as ssh_carrier
    why = (f"update to v{version} not started: only {short} GB free on the machine, an update needs "
           f"{MIN_FREE_GB} GB (the Hive's own build cache and unused images are already removed); "
           "free space there and it updates by itself")
    logger.warning("ssh_provisioner: %s", why)
    await release_update_claim(machine_id)
    await _set(machine_id, error_message=why[:500])
    ssh_carrier.record_disk(machine_id, facts.get("disk_free_gb"), facts.get("docker_free_gb"))
    return False


async def _finish_move(machine_id: str) -> None:
    """The end of a machine's move to its own identity, once its new container is kept: the
    role trusts only the certificate, the person's profile block goes. Run again by
    ``renew_due`` until it succeeds (``move_pending``)."""
    from core.carriers.ssh import config
    row = await _row(machine_id)
    cfg = config(row)
    acct = await _account(row["account_ref"])
    region = cfg["identity_region"] or _region(acct)
    await _set_role_trust(acct, region, row["name"], ssh_identity.trust_policy(cfg["anchor_arn"], cfg["cn"]))
    await _run(cfg["ssh_host"], _bash(UNPROFILE_SH, row["name"]), step="update profile")
    await _merge_config(machine_id, _drop=("source_profile", "move_pending"))


# -- a stopped Hive started again (design 2026-12-14-persistent-ssh-machine-hive §3 F) ----------

#: at most this many restarts of one machine's Hive in RESTART_WINDOW_S, counted in its
#: ``carrier_config`` (``restarts``: their times), so a Host restart does not reset it; past it
#: the machine is left as it is and Needs You says so (core/carriers/ssh ``attention_words``)
RESTARTS_PER_HOUR = 3
RESTART_WINDOW_S = 3600

# What ``restart`` reads before it acts, read-only: both disks' free space as the preflight
# measures it, the Hive container's state and exit code, whether docker recorded an error for
# it, and whether an update's old container is there.
RESTART_CHECK_SH = r'''
set -u
''' + _FREE_GB_FN + r'''
echo "disk_free_gb=$(free_gb "$HOME")"
root="$(docker info -f '{{.DockerRootDir}}' 2>/dev/null || true)"
[ -n "$root" ] && echo "docker_free_gb=$(free_gb "$root")"
echo "current=$(docker inspect -f '{{.State.Status}} {{.State.ExitCode}}' swarmai-hive 2>/dev/null || echo missing)"
if [ -n "$(docker inspect -f '{{.State.Error}}' swarmai-hive 2>/dev/null)" ]; then echo "error=yes"; else echo "error=no"; fi
if docker inspect swarmai-hive-old >/dev/null 2>&1; then echo "old=yes"; else echo "old=no"; fi
'''

# The Hive's own container started again (docker keeps its environment and settings).
START_AGAIN_SH = r'''
set -eu
docker start swarmai-hive >/dev/null
echo started
'''

#: what ``restart_plan`` decides, and what ``restart`` did (``last_restart``)
START, ROLLBACK = "start", "rollback"
LOW_DISK, STOPPED_BY_PERSON, LEAVE, MISSING, LIMIT = "low_disk", "stopped", "leave", "missing", "limit"
#: its container runs, and the Hive in it does not answer: not started again (nothing stopped)
RUNNING = "running"
RESTARTED, FAILED = "restarted", "failed"


def restart_plan(facts: dict[str, str]) -> str:
    """What to do with a machine whose Hive does not answer behind a tunnel that is up
    (RESTART_CHECK_SH's answer): LOW_DISK when a disk has less than MIN_FREE_GB (or it was not
    said: nothing is started on a disk not known); for its container ``swarmai-hive``: RUNNING
    while it runs (the Hive in it hangs: nothing to start), LEAVE while docker restarts it, START
    when it stopped by itself (docker recorded an error,
    or it exited with a code other than 0 and 143: a person's ``docker stop`` ends it with 143,
    or 0 when it shuts down cleanly), STOPPED_BY_PERSON otherwise; with none, ROLLBACK when an
    interrupted update left ``swarmai-hive-old``, else MISSING."""
    try:
        if short_of_room(facts) is not None:
            return LOW_DISK
    except ValueError:
        return LOW_DISK
    state, _, code = (facts.get("current") or "missing").partition(" ")
    if state == "missing":
        return ROLLBACK if facts.get("old") == "yes" else MISSING
    if state in ("running", "paused"):
        return RUNNING
    if state not in ("exited", "dead", "created"):
        return LEAVE
    if facts.get("error") == "yes" or code.strip() not in ("0", "143"):
        return START
    return STOPPED_BY_PERSON


def recent_restarts(raw: dict[str, Any], now: float) -> list[float]:
    """The times of the machine's restarts within the last RESTART_WINDOW_S (``carrier_config``)."""
    got = raw.get("restarts") if isinstance(raw, dict) else None
    return sorted(float(t) for t in (got if isinstance(got, list) else [])
                  if isinstance(t, (int, float)) and not isinstance(t, bool) and 0 <= now - t < RESTART_WINDOW_S)


#: machine id -> (when, what its last ``restart`` did: one of the outcomes above), for the Needs
#: You words; never text read from the machine (why a start failed is in the Host's log)
_RESTART_NOTE: dict[str, tuple[float, str]] = {}
#: machines whose restart is under way here
_RESTARTING: set[str] = set()


def last_restart(machine_id: str) -> Optional[tuple[float, str]]:
    return _RESTART_NOTE.get(str(machine_id))


async def restart(machine_id: str) -> str:
    """Start the Hive of a running machine again when it stopped by itself (``restart_plan``),
    at most RESTARTS_PER_HOUR times an hour (counted in ``carrier_config`` before the start, so
    one that hangs counts too); then ``/health`` is waited for. The machine is looked at first
    without a claim; only a plan to start it claims it (running → restarting: never while an
    update runs, and no update starts while it does) and looks again under the claim, so what
    an update changed in between is never acted on. What it did (``last_restart``); a claim
    taken is always given back, and a machine started again is probed at once (``probe_soon``).
    RuntimeError when the machine is not running."""
    from core.carriers.ssh import config
    row = await _row(machine_id)
    if row.get("status") != "running":
        raise RuntimeError("the SSH machine is not running")
    cfg = config(row)

    def limited(r: dict[str, Any]) -> list[float] | None:
        times = recent_restarts(json.loads(r.get("carrier_config") or "{}"), time.time())
        return None if len(times) >= RESTARTS_PER_HOUR else times
    if limited(row) is None:
        _RESTART_NOTE[str(machine_id)] = (time.time(), LIMIT)
        return LIMIT

    async def look() -> tuple[str, dict[str, str]]:
        facts = _parse_kv(await _run(cfg["ssh_host"], _bash(RESTART_CHECK_SH), step="restart check", tries=1))
        return restart_plan(facts), facts
    outcome, claimed = FAILED, False
    try:
        plan, facts = await look()
        if plan in (START, ROLLBACK):
            try:
                await claim_restart(machine_id)
            except RuntimeError:                 # an update took it meanwhile: it puts a container in place
                outcome = LEAVE
                return outcome
            claimed = True
            times = limited(await _row(machine_id))
            if times is None:
                outcome = LIMIT
                return outcome
            plan, facts = await look()
        if plan not in (START, ROLLBACK):
            outcome = plan
            if plan == LOW_DISK:
                from core.carriers import ssh as ssh_carrier
                ssh_carrier.record_disk(machine_id, facts.get("disk_free_gb"), facts.get("docker_free_gb"))
            return outcome
        await _merge_config(machine_id, restarts=[*times, time.time()])
        logger.warning("ssh_provisioner: the Hive on %s stopped (%s): starting it again (%s)", row["name"],
                       facts.get("current") or "missing", plan)
        # once only (tries=1): ROLLBACK_SH run a second time would remove what the first restored
        await _run(cfg["ssh_host"], _bash(START_AGAIN_SH if plan == START else ROLLBACK_SH), timeout=120,
                   step="restart", tries=1)
        await _health(machine_id)
        outcome = RESTARTED
        return outcome
    except Exception as e:  # noqa: BLE001 — logged here; Needs You says it in fixed words
        outcome = FAILED
        logger.warning("ssh_provisioner: restarting the Hive on %s failed (%s)", machine_id,
                       str(e)[:200] or type(e).__name__)
        return outcome
    finally:
        _RESTART_NOTE[str(machine_id)] = (time.time(), outcome)
        if claimed:
            try:
                await release_restart_claim(machine_id)
            except Exception as e:  # noqa: BLE001 — kept: the next hive_idle round writes it
                logger.error("ssh_provisioner: releasing the restart claim of %s failed (%s)", machine_id,
                             type(e).__name__)
        if outcome == RESTARTED:
            # probed again now that it answers: until then the Host's last probe (the one that
            # found it silent) would keep it blocked, and placement skipping it, until the next
            # 5-minute round
            from core.carriers import ssh as ssh_carrier
            ssh_carrier.probe_soon(str(machine_id), str(row.get("name") or ""))


# The Hive's own running container restarted in place (docker keeps its environment, settings and
# image): a new PID namespace, so whatever its process table held is gone. Docker's own stop
# timeout ends a backend that does not stop within 30 s.
RESTART_CONTAINER_SH = r'''
set -eu
docker restart -t 30 swarmai-hive >/dev/null
echo restarted
'''


async def restart_container(machine_id: str, claimed: bool = False) -> bool:
    """Restart the running Hive container of a machine whose process table is heading for PID
    exhaustion (core/hive_pids; core/hive_idle ``_recycle_degraded``, which counts it and checks
    that the machine holds no task first): claimed (running → restarting, so no update or other
    restart runs at once; *claimed*: the caller holds that claim already), ``docker restart``
    once, ``/health`` waited for, the claim given back, and the machine probed again at once.
    True when its Hive answers again. RuntimeError when the machine is not running and the
    claim was not held (an update or another restart holds it); any other failure is logged
    and returns False, with the claim given back."""
    from core.carriers.ssh import config
    if not claimed:
        await claim_restart(machine_id)
    ok = False
    row: dict[str, Any] = {}
    try:
        row = await _row(machine_id)
        cfg = config(row)
        logger.warning("ssh_provisioner: restarting the Hive container on %s: its process table is "
                       "heading for PID exhaustion", row["name"])
        # once only (tries=1): a second restart right after the first would cut the new one off
        await _run(cfg["ssh_host"], _bash(RESTART_CONTAINER_SH), timeout=120, step="restart", tries=1)
        await _health(machine_id)
        ok = True
    except Exception as e:  # noqa: BLE001 — logged; it stays degraded and is not restarted past its count
        logger.warning("ssh_provisioner: restarting the Hive container on %s failed (%s)",
                       row.get("name") or machine_id, str(e)[:200] or type(e).__name__)
    finally:
        try:
            await release_restart_claim(machine_id)
        except Exception as e:  # noqa: BLE001 — kept: the next hive_idle round writes it
            logger.error("ssh_provisioner: releasing the restart claim of %s failed (%s)", machine_id,
                         type(e).__name__)
        from core.carriers import ssh as ssh_carrier
        ssh_carrier.probe_soon(str(machine_id), str(row.get("name") or ""))
    return ok


def restart_soon(machine_id: str) -> bool:
    """``restart`` in the background, one at a time per machine; whether one started."""
    mid = str(machine_id)
    if mid in _RESTARTING:
        return False
    _RESTARTING.add(mid)

    async def go() -> None:
        try:
            await restart(mid)
        except RuntimeError:              # not running (an update claimed it): nothing to do
            pass
        finally:
            _RESTARTING.discard(mid)
    _keep(go(), f"ssh-restart-{mid[:8]}")
    return True


# -- the machine's certificate, renewed (design §4.4) ---------------------------------------

#: machines whose renewal is under way (one at a time per machine)
_RENEWING: set[str] = set()


def renewal_due(cfg: dict[str, Any], now: Optional[float] = None) -> bool:
    """A machine with its own identity whose certificate has less than RENEW_BEFORE_S left
    (or no end recorded)."""
    if cfg.get("identity") != IDENTITY:
        return False
    until = cfg.get("not_after")
    now = time.time() if now is None else now
    return not isinstance(until, (int, float)) or until - now < ssh_identity.RENEW_BEFORE_S


async def renew_due(now: Optional[float] = None) -> list[str]:
    """Start the renewal of every running machine whose certificate is due (``renewal_due``),
    and the end of a move a failed step left (``move_pending``); a machine with neither is not
    contacted. Names of the machines started. Run by hive_idle.check_once every round,
    whatever the versions and the Host's build."""
    from core.carriers import ssh
    from core.carriers.ssh import config
    started: list[str] = []
    for row in await ssh._rows():
        if row.get("status") != "running" or row["id"] in _RENEWING:
            continue
        try:
            cfg = config(row)
        except ValueError:
            continue
        if not (cfg["move_pending"] or renewal_due(cfg, now)):
            continue
        _RENEWING.add(row["id"])
        _keep(_renew_guarded(row["id"], cfg["move_pending"]), f"ssh-renew-{row['id'][:8]}")
        started.append(str(row["name"]))
    return started


async def _renew_guarded(machine_id: str, finish_move: bool = False) -> None:
    try:
        await (_finish_move(machine_id) if finish_move else renew(machine_id))
    except Exception as e:  # noqa: BLE001 — said on the card; tried again next round
        why = str(e) if isinstance(e, (SshInstallError, ssh_identity.IdentityError, ValueError)) \
            else f"{type(e).__name__}: {str(e)[:200]}"
        logger.warning("ssh_provisioner: renewing the identity of %s failed (%s)", machine_id, why)
        try:
            await _merge_config(machine_id, renew_error=why[:300])
        except Exception:  # noqa: BLE001 — the row may be gone
            pass
    finally:
        _RENEWING.discard(machine_id)


async def renew(machine_id: str) -> float:
    """A new key and certificate for a running machine with its own identity (its container
    keeps running: the helper reads the files at each credential fetch). A trust anchor that
    changed (the CA rotated, or the Host's CA made again) is brought into the role's trust and
    the profile: the role trusts both anchors until the machine resolves with the new one, then
    only the new one. The end is recorded only once the profile resolves to the Hive's role with the
    new certificate; until then the next round tries again. The new certificate's end."""
    from core.carriers.ssh import config
    row = await _row(machine_id)
    cfg = config(row)
    if cfg["identity"] != IDENTITY or not row.get("version"):
        raise SshInstallError("renew: the machine has no identity of its own yet")
    name, host = row["name"], cfg["ssh_host"]
    acct = await _account(row["account_ref"])
    region = cfg["identity_region"] or _region(acct)
    cn = cfg["cn"] or ssh_identity.cn_for(name, machine_id)
    session = await _session(acct, region)
    account = str(acct.get("account_id") or "")
    ca, anchor = await asyncio.to_thread(ssh_identity.anchor_for, session, account, region)
    aws_profile = cfg["aws_profile"] or f"swarmai-hive-{name}"
    role_arn = cfg["role_arn"] or f"arn:aws:iam::{account}:role/{role_name(name)}"
    _check_arns(anchor, role_arn, cfg["profile_arn"])
    moved = anchor != cfg["anchor_arn"]
    if moved:                                  # both anchors until the machine works with the new one
        both = ssh_identity.trust_policy(anchor, cn)
        if cfg["anchor_arn"]:
            both["Statement"].append(dict(ssh_identity.roles_anywhere_statement(cfg["anchor_arn"], cn),
                                          Sid="RolesAnywherePrevious"))
        await _set_role_trust(acct, region, name, both)
    tag = cfg["image_tag"] or _tag(str(row["version"]))
    profile = (aws_profile.removeprefix("swarmai-hive-"), anchor, cfg["profile_arn"], role_arn, region) if moved else ()
    not_after = await _new_certificate(host, tag, ca, cn, profile)
    await _check_identity(host, tag, aws_profile, name)
    if moved:
        await _set_role_trust(acct, region, name, ssh_identity.trust_policy(anchor, cn))
    await _merge_config(machine_id, not_after=not_after, anchor_arn=anchor, renew_error=None)
    logger.info("ssh_provisioner: %s has a new identity certificate", name)
    return not_after


# -- the machine's SSH certificate, renewed from this computer's sign-in -------------------

#: a machine's certificate renewal is tried at most once in this (a sign-in that ended here
#: fails every try until the person renews it; each try is one ssh login)
MINT_EVERY_S = 600.0
#: how much later this computer's certificate must end than the machine's for a renewal to
#: run again while the machine's last one still holds: a sign-in renewed since then
MINT_GAIN_S = 3600.0
#: a hang guard: the renewal asks this computer's agent over the forwarded connection
MINT_TIMEOUT_S = 90
#: machine id -> when its renewal was last started
_MINT_STARTED: dict[str, float] = {}
#: machine id -> (when, whether it worked) of its last renewal
_MINTED: dict[str, tuple[float, bool]] = {}
#: the toolkit errors already logged (each is said once, not every round)
_MINT_ERRORS: set[str] = set()
#: machines whose renewal is under way
_MINTING: set[str] = set()


def mint_declared(host: str) -> Optional[Any]:
    """The toolkit's certificate renewal (``core.internal_toolkit.CertMint``) when it applies
    to *host*, else None (no toolkit, no ``[ssh_machine]``, another host, or a manifest that
    cannot be used, which is logged). Never raises."""
    from core import internal_toolkit
    try:
        decl = internal_toolkit.cert_mint()
    except internal_toolkit.ToolkitError as e:
        if str(e) not in _MINT_ERRORS:
            _MINT_ERRORS.add(str(e))
            logger.warning("ssh_provisioner: the toolkit's certificate renewal cannot be used (%s)", e)
        return None
    return decl if decl is not None and decl.covers(host) else None


def mint_wanted(machine_id: str, until: Any, now: float, host_until: Any = None) -> bool:
    """A certificate end the machine reported that has passed or comes within CERT_WARN_S,
    unless the machine's last renewal worked and that certificate has not ended yet: a renewal
    gives a certificate that ends with this computer's sign-in, so renewing again before then
    gives the same one (and would let a machine that keeps reporting an end within the hour
    have this computer's agent forwarded to it every MINT_EVERY_S). The exception to that
    exception: this computer's own certificate (*host_until*, ``hive_ssh_mode.cert_valid_until``)
    now ends at least MINT_GAIN_S later than the machine's, because the person renewed their
    sign-in since; a renewal then gives a longer certificate, and waiting for the machine's to
    end would cut its tasks off from git and sign-in until the next round."""
    from core.carriers import ssh
    if not isinstance(until, (int, float)) or isinstance(until, bool) or until - now >= ssh.CERT_WARN_S:
        return False
    last = _MINTED.get(str(machine_id))
    if not (last is not None and last[1] and until > now):
        return True
    return (isinstance(host_until, (int, float)) and not isinstance(host_until, bool)
            and host_until - until >= MINT_GAIN_S)


async def mint_due(now: Optional[float] = None) -> list[str]:
    """Start the certificate renewal (``mint``) of every running machine the toolkit's
    renewal applies to (``mint_declared``) whose last answer (``ssh.last_admission``) reported a
    certificate that ends within CERT_WARN_S (``mint_wanted``) or no certificate file at all
    (``cert_missing``: the same renewal writes its first one), at most once per MINT_EVERY_S
    each. Nothing when
    the agent socket to forward is not on this computer. Names of the machines started. Run by
    hive_idle.check_once every round, after the probes."""
    import os
    from core.carriers import ssh
    from core.carriers.ssh import config
    now = time.time() if now is None else now
    started: list[str] = []
    host_until: Any = None
    rows = await ssh._rows()
    if rows:
        from core import hive_ssh_mode
        # this computer's certificate end, once per round (blocking: ssh-keygen, cached)
        host_until = await asyncio.to_thread(hive_ssh_mode.cert_valid_until)
    for row in rows:
        mid = str(row["id"])
        if row.get("status") != "running" or mid in _MINTING:
            continue
        try:
            cfg = config(row)
        except ValueError:
            continue
        last = ssh.last_admission(mid)
        if last is None:
            continue
        # a machine with no certificate file at all (cert_missing) gets its first one the same way:
        # its Hive cannot clone internal repositories until it has one
        if (last[1] or {}).get("cert_missing") is not True and not mint_wanted(
                mid, (last[1] or {}).get("cert_valid_until"), now, host_until):
            continue
        if now - _MINT_STARTED.get(mid, float("-inf")) < MINT_EVERY_S:
            continue
        decl = mint_declared(cfg["ssh_host"])
        if decl is None:
            continue
        if decl.forward_agent and not os.path.exists(decl.forward_agent):
            logger.info("ssh_provisioner: no agent at %s here: %s's certificate is not renewed",
                        decl.forward_agent, row["name"])
            continue
        _MINTING.add(mid)
        _MINT_STARTED[mid] = now
        _keep(_mint_guarded(mid, str(row["name"]), cfg["ssh_host"], decl), f"ssh-mint-{mid[:8]}")
        started.append(str(row["name"]))
    return started


async def _mint_guarded(machine_id: str, name: str, host: str, decl: Any) -> None:
    try:
        await mint(machine_id, name, host, decl)
    except Exception as e:  # noqa: BLE001 — the machine stays blocked: the next try, or Needs You
        # what the command printed stays out of the log at warning level: a renewal tool may
        # print a link or a token when it fails
        logger.warning("ssh_provisioner: renewing %s's SSH certificate failed (%s)", name, type(e).__name__)
        logger.debug("ssh_provisioner: renewing %s's SSH certificate: %s", name, str(e)[:200])
        _MINTED[machine_id] = (time.time(), False)
    finally:
        _MINTING.discard(machine_id)


async def mint(machine_id: str, name: str, host: str, decl: Any) -> None:
    """Run the toolkit's renewal on the machine with this computer's agent forwarded for that
    connection, then probe the machine, so its new certificate is seen at once. Safe to run
    twice (``_run`` may): a renewal makes a new certificate and replaces the old."""
    from core.carriers import ssh
    await _run(host, decl.command, timeout=MINT_TIMEOUT_S, step="certificate renewal",
               forward_agent=decl.forward_agent)
    _MINTED[machine_id] = (time.time(), True)
    logger.info("ssh_provisioner: %s has a new SSH certificate from this computer's sign-in", name)
    ssh.probe_soon(machine_id, name)


def last_mint(machine_id: str) -> Optional[tuple[float, bool]]:
    """(when, whether it worked) of the machine's last certificate renewal, or None."""
    return _MINTED.get(str(machine_id))


async def remove(machine_id: str) -> dict[str, Any]:
    """Remove the Hive from the machine (container, images, environment file, its identity,
    the added profile), its Roles Anywhere profile and its role, then its row. The trust
    anchor and the Host's CA stay for the other machines. The Hive's data stays on the
    machine. A machine that cannot be reached is still removed here; what was left on it is
    said."""
    from core.carriers.ssh import config
    row = await _row(machine_id)
    left: list[str] = []
    cfg: dict[str, Any] = {}
    try:
        cfg = config(row)
        await _run(cfg["ssh_host"], _bash(REMOVE_SH), timeout=120, step="remove")
        # its own block, and the one a move writes (left by a move that did not finish)
        ids = {row["name"], f"{row['name']}-ra", str(cfg.get("aws_profile") or "").removeprefix("swarmai-hive-")} - {""}
        for profile_id in sorted(ids):
            await _run(cfg["ssh_host"], _bash(UNPROFILE_SH, profile_id), step="remove profile")
    except Exception as e:  # noqa: BLE001 — unreachable: say what may be left
        left.append(f"on the machine: the container, its identity and the swarmai-hive-{row['name']} profile "
                    f"({str(e)[:160]})")
    try:
        acct = await _account(row["account_ref"])
        if cfg.get("profile_arn"):
            region = cfg.get("identity_region") or _region(acct)
            session = await _session(acct, region)
            await asyncio.to_thread(ssh_identity.delete_profile, session, region, cfg["profile_arn"])
    except Exception as e:  # noqa: BLE001
        left.append(f"in AWS: the Roles Anywhere profile swarmai-hive-{row['name']} ({str(e)[:160]})")
    try:
        acct = await _account(row["account_ref"])
        await _delete_role(acct, acct.get("default_region") or "us-east-1", row["name"])
    except Exception as e:  # noqa: BLE001
        left.append(f"in AWS: the role {role_name(row['name'])} ({str(e)[:160]})")
    ssh_tunnel.stop(machine_id)
    _forget_health(machine_id)
    import aiosqlite
    async with aiosqlite.connect(_db_path()) as conn:
        await conn.execute("DELETE FROM hive_instances WHERE id = ? AND carrier = ?", (machine_id, CARRIER))
        await conn.commit()
    return {"deleted": True, "left": left, "data_kept": "~/.swarmai-hive/data on the machine"}


async def set_options(machine_id: str, general_tasks: Optional[bool] = None,
                      reaches_private: Optional[bool] = None) -> dict[str, Any]:
    """Change the settings that take effect without a reinstall: which tasks it takes."""
    keys: dict[str, Any] = {}
    if general_tasks is not None:
        keys["general_tasks"] = bool(general_tasks)
    if reaches_private is not None:
        keys["reaches_private"] = bool(reaches_private)
    return await _merge_config(machine_id, **keys)
