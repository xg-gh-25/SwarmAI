"""The SSH-machine carrier: a machine of the person's own, reached over an SSH tunnel, running
the same Hive package in a container (design docs/design/2026-11-24-swarm-out-ssh-machine.md
§4, decisions D1-D8). The first one is an internal Cloud Desktop: it has the person's
identity, tools and private network, which EC2 Hives and Elastic Workers do not.

Each machine is a ``hive_instances`` row with ``carrier = 'ssh'`` and its settings in
``carrier_config`` (``config``). To the rest of the Host it is a resident Hive: the same
Hive HTTP API, sessions, records, the S3 bridge (``bridge/<name>/``), Brain sync and usage
sync. What differs, and lives here:

- **Where requests go.** The location's record carries ``_base_url``, the local end of the
  machine's tunnel (core/carriers/ssh_tunnel), which ``swarm_out._base`` uses; the record is
  built here from the row (never ``swarm_out._validate_instance``, which wants a CloudFront
  domain), so nothing stored can change the address.
- **No start, no stop.** The Host does not start or stop the machine: the carrier has no
  ``idle_stop`` duty and offers only running machines, in the warm tier.
- **It reaches a private network** (``reaches_private`` per machine, default yes), so a task
  that needs one can be placed here.
- **What it offers a Bot** (core/bots/runtime): it is always on; it reads the input kinds
  it reports in ``admission-state`` (``bot_inputs``: those it reads with its own sign-ins);
  it holds the person's private context only when they turned ``bot_private_context`` on
  for it (off by default).
- **Its blocked reasons.** ``unreachable`` (no tunnel or no answer), ``cert_expired`` (the
  machine's latest SSH certificate ended: on a Cloud Desktop, Midway; the person renews it),
  ``out_of_date``, ``saturated``, and ``not_general`` when the person narrowed it to tasks that
  need a private network (``general_tasks`` off; it is on by default, D8). Two come from the
  machine itself rather than its Hive's answer, and win over ``unreachable`` because they say
  why it does not answer: ``disk_full`` (its home's or docker's disk has less than
  ``ssh_provisioner.MIN_FREE_GB`` free) and ``crash_loop`` (the Hive's container died
  ``ssh_provisioner.LOOP_RESTARTS`` times in ``LOOP_WINDOW_S``).
- **Its health look** (``look_soon``): whenever its admission probe runs with the tunnel up,
  the machine is also looked at over SSH (``ssh_provisioner.machine_health``: its disks' free
  space, the container's state) in the background, never holding the probe: every
  HEALTH_FRESH_S while its Hive answers and the last look found nothing, every HEALTH_RETRY_S
  otherwise. A look older than HEALTH_MAX_AGE_S blocks nothing. Placement reads the last look
  (``health_reason``) and ``open_run`` refuses the machine on it (waiting for a look in flight),
  so a task is never sent to a machine that cannot keep it; the settings list, the fleet and
  ``hives`` show the reason on the machine's row. An install, update or removal drops the
  machine's last look (``forget_health``): it describes a container no longer there.
- **Updates itself when idle** (``follow_host``): the new image is built and swapped by
  hive/ssh_provisioner.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any, Optional

import httpx

from core.carriers import ssh_tunnel
from core.carriers.base import (BRAIN_SYNC, FLEET, FOLLOW_HOST, SSH, TIER_WARM, USAGE_SYNC,
                                LocationUnavailable, Needs, Offer, RunHandle)

logger = logging.getLogger(__name__)

#: an SSH offer's blocked reasons beyond the EC2 ones (core/carriers/ec2)
UNREACHABLE, OUT_OF_DATE, SATURATED = "unreachable", "out_of_date", "saturated"
CERT_EXPIRED, NOT_GENERAL = "cert_expired", "not_general"
#: ... and the two the machine's own health look finds (``health_reason``)
DISK_FULL, CRASH_LOOP = "disk_full", "crash_loop"

#: the defaults of a machine's settings (``config``)
REMOTE_PORT = 18321
_AWS_PROFILE_RE = re.compile(r"^swarmai-hive-[a-z][a-z0-9-]{0,44}$")
#: a docker image tag (hive/ssh_provisioner._tag writes them)
_IMAGE_TAG_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._-]{0,127}$")


def config(row: dict[str, Any]) -> dict[str, Any]:
    """A machine's settings from its row's ``carrier_config``, with the defaults; ValueError
    when the host or a port is not usable (nothing is ever run with them then)."""
    raw = row.get("carrier_config")
    try:
        cfg = json.loads(raw) if isinstance(raw, str) and raw else (raw if isinstance(raw, dict) else {})
    except ValueError:
        raise ValueError("this SSH machine's settings cannot be read") from None
    if not isinstance(cfg, dict):
        raise ValueError("this SSH machine's settings cannot be read")
    out = {"ssh_host": cfg.get("ssh_host"), "remote_port": cfg.get("remote_port", REMOTE_PORT),
           "local_port": cfg.get("local_port"),
           "reaches_private": cfg.get("reaches_private", True) is not False,
           "general_tasks": cfg.get("general_tasks", True) is not False,
           # the person allows this machine to hold their private context for a Bot whose
           # policy reads it (core/bots/runtime; design 2026-11-27-bots §7): off by default
           "bot_private_context": cfg.get("bot_private_context") is True,
           "mounts": [m for m in (cfg.get("mounts") or []) if isinstance(m, str)],
           "mounts_auto": cfg.get("mounts_auto") is True,
           "cert_renew_hint": str(cfg.get("cert_renew_hint") or "")[:120]}
    # its own AWS identity (hive/ssh_provisioner, design 2026-11-24-ssh-machine-roles-anywhere §4.2):
    # none on a machine installed on a profile of the person's, until its next update
    for key in ("identity", "anchor_arn", "role_arn", "profile_arn", "identity_region", "cn"):
        out[key] = cfg.get(key) if isinstance(cfg.get(key), str) else None
    # it names the profile the container uses and goes into its environment file
    p = cfg.get("aws_profile")
    out["aws_profile"] = p if isinstance(p, str) and _AWS_PROFILE_RE.fullmatch(p) else None
    out["move_pending"] = cfg.get("move_pending") is True
    # the tag of the image its container runs (hive/ssh_provisioner._tag), None on a machine
    # installed before it was recorded (its image has the tag of its version alone)
    t = cfg.get("image_tag")
    out["image_tag"] = t if isinstance(t, str) and _IMAGE_TAG_RE.fullmatch(t) else None
    v = cfg.get("not_after")
    out["not_after"] = float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    if not ssh_tunnel.valid_host(out["ssh_host"]):
        raise ValueError("this SSH machine has no usable SSH host")
    if not ssh_tunnel.valid_port(out["local_port"]) or not ssh_tunnel.valid_port(out["remote_port"]):
        raise ValueError("this SSH machine has no usable ports")
    return out


def _now() -> float:
    return time.time()


async def _rows() -> list[dict[str, Any]]:
    """Every SSH machine's row with its account's role fields, by name."""
    import aiosqlite
    from core import swarm_out
    async with aiosqlite.connect(swarm_out._db_path()) as conn:
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA busy_timeout = 3000")
        cur = await conn.execute("PRAGMA table_info(hive_instances)")
        if "carrier" not in {r[1] for r in await cur.fetchall()}:
            return []
        cur = await conn.execute(
            "SELECT i.*, a.auth_method AS _auth_method, a.account_id AS _account_id "
            "FROM hive_instances i LEFT JOIN hive_accounts a ON a.id = i.account_ref "
            "WHERE i.carrier = ? ORDER BY i.name", (SSH,))
        return [dict(r) for r in await cur.fetchall()]


def parse_admission(d: Any) -> Optional[dict[str, Any]]:
    """An SSH machine's ``admission-state``, as the EC2 one is read, plus the end of its
    latest SSH certificate (``ssh_cert_valid_until``: None when it has none or did not say)."""
    from core.carriers.ec2 import parse_admission as ec2_parse
    got = ec2_parse(d)
    if got is None:
        return None
    v = d.get("ssh_cert_valid_until")
    got["cert_valid_until"] = float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    got["bot_inputs"] = bot_inputs(d)
    return got


def bot_inputs(d: Any) -> tuple[str, ...]:
    """The Bot input kinds the machine says it reads with its own sign-ins
    (``admission-state`` ``bot_inputs``, core/bots/inputs.readable_kinds), only kinds this
    Host knows; () for a machine from before the field or any other value."""
    from core.bots.inputs import INPUT_KINDS
    raw = d.get("bot_inputs") if isinstance(d, dict) else None
    if not isinstance(raw, list):
        return ()
    return tuple(sorted({k for k in raw if isinstance(k, str) and k in INPUT_KINDS}))


def _bot_fields(cfg: dict[str, Any], probe: Optional[dict[str, Any]]) -> dict[str, Any]:
    """What the machine offers a Bot (``Offer`` personal_channels, private_context,
    always_on): it stays up, reads the input kinds it reports, and holds private context
    only when the person allowed it for this machine."""
    return {"personal_channels": tuple((probe or {}).get("bot_inputs") or ()),
            "private_context": bool(cfg.get("bot_private_context")), "always_on": True}


def blocked(probe: Optional[dict[str, Any]], cfg: dict[str, Any], needs: Needs,
            now: Optional[float] = None, health: Optional[str] = None) -> Optional[str]:
    """Why the machine cannot take this task now, or None (design §4.2). *health*: the reason
    its last health look found (``health_reason``), before ``unreachable``: it says why the
    Hive does not answer, and a nearly full disk blocks a Hive that still answers. No
    certificate reported does not block: not every machine uses SSH certificates."""
    now = _now() if now is None else now
    if not needs.private and needs.named is None and not cfg["general_tasks"]:
        return NOT_GENERAL
    if health in (DISK_FULL, CRASH_LOOP):
        return health
    if probe is None:
        return UNREACHABLE
    until = probe.get("cert_valid_until")
    if isinstance(until, (int, float)) and until <= now:
        return CERT_EXPIRED
    if probe.get("capable") is not True:
        return OUT_OF_DATE
    if probe.get("saturated"):
        return SATURATED
    return None


async def private_reach() -> bool:
    """Whether a running SSH machine says it reaches a private network (``/spec`` tells the
    agent so: a task with private needs is placed there, design §4.4). Never raises."""
    try:
        rows = await _rows()
    except Exception as e:  # noqa: BLE001 — unreadable: none known
        logger.info("carriers.ssh: machines unreadable (%s)", type(e).__name__)
        return False
    for r in rows:
        if r.get("status") != "running":
            continue
        try:
            if config(r)["reaches_private"]:
                return True
        except ValueError:
            continue
    return False


# -- the location: one machine -----------------------------------------------------------------

class SshLocation:
    """One SSH machine (``hive_instances.id``; a name is taken too)."""
    carrier = SSH

    def __init__(self, location_id: str, name: Optional[str] = None):
        self.id = str(location_id)
        self.name = name or self.id

    async def _row(self) -> tuple[dict[str, Any], Optional[dict[str, Any]], dict[str, Any]]:
        from core import swarm_out
        row, acct = await swarm_out._row_and_account(self.id)
        if (row.get("carrier") or "ec2") != SSH:
            raise swarm_out.SwarmOutError(f"Hive {row.get('name')} is not an SSH machine")
        self.id, self.name = str(row["id"]), str(row.get("name") or self.id)
        try:
            cfg = config(row)
        except ValueError as e:
            raise swarm_out.SwarmOutError(f"SSH machine {self.name}: {e}") from None
        return row, acct, cfg

    def _record(self, row: dict[str, Any], acct: Optional[dict[str, Any]], cfg: dict[str, Any]) -> dict[str, Any]:
        """The record every per-machine and per-run caller reads (``swarm_out._client``,
        ``_s3``, ``_session_states``), checked as ``_validate_instance`` checks an EC2 Hive's,
        but with its address from the tunnel instead of a CloudFront domain."""
        from core import swarm_out
        if row.get("status") != "running":
            raise swarm_out.SwarmOutError(f"SSH machine {row.get('name')} is {row.get('status')}, not running")
        if not swarm_out.NAME_RE.match(row.get("name") or "") or not swarm_out.BUCKET_RE.match(row.get("s3_bucket") or ""):
            raise swarm_out.SwarmOutError(f"SSH machine {row.get('name')} has an unexpected name or bucket")
        if not row.get("auth_user") or not row.get("auth_password") or acct is None:
            raise swarm_out.SwarmOutError(f"SSH machine {row.get('name')} has no credentials or account")
        return {**row, "carrier": SSH, "cloudfront_domain": None, "_account": acct,
                "_base_url": f"http://127.0.0.1:{cfg['local_port']}"}

    async def hive(self, wait_s: float = ssh_tunnel.READY_TIMEOUT_S) -> dict[str, Any]:
        """The machine's record after making sure its tunnel runs (built when it does not:
        each start of the tunnel waits up to *wait_s*, and one that drops while connecting is
        started again, up to ssh_tunnel.CONNECT_TRIES starts). SwarmOutError when it is not
        running or not usable, or the tunnel could not be built."""
        from core import swarm_out
        row, acct, cfg = await self._row()
        rec = self._record(row, acct, cfg)
        try:
            await ssh_tunnel.ensure(self.id, cfg["ssh_host"], cfg["local_port"], cfg["remote_port"], wait_s)
        except ssh_tunnel.TunnelError as e:
            raise swarm_out.SwarmOutError(str(e)) from None
        return rec

    async def up(self, deadline: Any = None, held: frozenset = frozenset()) -> dict[str, Any]:
        """``hive``: an SSH machine is never started by the Host. One that another Swarm
        Run holds the task's Brain on (*held*) is refused before anything is asked of it."""
        from core import swarm_out
        if self.id in held or self.name in held:
            raise swarm_out._held_refusal(self.name)
        rec = await self.hive()
        if rec["id"] in held or rec["name"] in held:
            raise swarm_out._held_refusal(rec["name"])
        return rec

    def client(self, timeout: Optional[float] = None) -> "_MachineClient":
        return _MachineClient(self.id, timeout)

    async def sessions(self) -> Optional[dict[str, dict[str, Any]]]:
        from core import swarm_out
        return await swarm_out._session_states(await self.hive())

    async def admission(self, build: bool = False) -> Optional[dict[str, Any]]:
        """The machine's admission state (``parse_admission``), or None when it did not
        answer properly within PROBE_TIMEOUT_S. A probe (the fleet, placement's offers) only
        looks: a tunnel that is not up is started in the background and this answers None,
        so a dead machine never holds a probe for the tunnel's wait. *build*: wait for the
        tunnel first (a caller about to use the machine). Every answer is kept with its time
        (``last_admission``): the settings list shows it without probing again."""
        self._starting = False
        self._look: Optional[str] = None
        got = await self._admission(build)
        _LAST[self.id] = (_now(), got, self._starting)
        if self._look:
            look_soon(self.id, self.name, self._look, answered=got is not None)
        return got

    async def _admission(self, build: bool) -> Optional[dict[str, Any]]:
        from core import swarm_out
        try:
            row, acct, cfg = await self._row()
            rec = self._record(row, acct, cfg)
            if build:
                await ssh_tunnel.ensure(self.id, cfg["ssh_host"], cfg["local_port"], cfg["remote_port"])
            elif not await asyncio.to_thread(ssh_tunnel.alive, self.id, cfg["local_port"]):
                ssh_tunnel.ensure_soon(self.id, cfg["ssh_host"], cfg["local_port"], cfg["remote_port"])
                # not an answer yet while a first build runs; once a build failed (and none
                # came up since) it is one: unreachable, with ssh's error, while it retries
                self._starting = not ssh_tunnel.build_failed(self.id)
                return None
            self._look = cfg["ssh_host"]           # the tunnel is up: the machine is looked at too
            async with swarm_out._client(rec, swarm_out.PROBE_TIMEOUT_S) as client:
                r = await client.get("/api/chat/sessions/admission-state")
            if r.status_code != 200:
                return None
            d = r.json()
        except Exception as e:                          # unreachable, timed out, not JSON
            logger.warning("carriers.ssh: admission probe of %s failed (%s)", self.name, type(e).__name__)
            return None
        return parse_admission(d)

    async def probe(self) -> dict[str, Any]:
        from core import swarm_out
        row, _ = await swarm_out._row_and_account(self.id)
        out: dict[str, Any] = {"status": row.get("status"), "reachable": None, "streaming": None,
                               "saturated": None, "memory_percent": None, "capable": None,
                               "cert_valid_until": None}
        if row.get("status") != "running":
            return out
        p = await self.admission()
        out["reachable"] = p is not None
        if p is not None:
            out.update(p)
        out["blocked"] = health_reason(self.id)
        return out

    async def open_run(self, dispatch_id: str, round: int, deadline: Any = None,
                       needs: Optional[Needs] = None) -> RunHandle:
        """Make the machine ready for a run: its tunnel (at most READY_TIMEOUT_S), its health
        (``health_reason``, after the look in flight: a nearly full disk or a Hive in a restart
        loop), then its ``admission-state`` as an EC2 Hive's is read
        (``swarm_out._require_work_orders``), then its certificate. Each of these failing is LocationUnavailable, before anything is
        written to the machine. A machine another Swarm Run holds the task's Brain on is
        refused (SwarmOutError)."""
        from core import swarm_out
        deadline = deadline or swarm_out._Deadline(swarm_out.DISPATCH_DEADLINE_S)
        held = frozenset(needs.held) if needs else frozenset()
        if self.id in held or self.name in held:
            raise swarm_out._held_refusal(self.name)
        try:
            rec = await self.hive()
        except swarm_out.SwarmOutError as e:
            raise swarm_out.HiveUnavailable(f"SSH machine {self.name}: {e}; nothing was sent", UNREACHABLE) from None
        if rec["id"] in held or rec["name"] in held:
            raise swarm_out._held_refusal(rec["name"])
        await _look_done(rec["id"], min(30.0, max(0.0, deadline.left())))
        why = health_reason(rec["id"])
        if why is not None:
            raise swarm_out.HiveUnavailable(f"SSH machine {self.name}: {health_words(rec['id'])}; nothing was sent", why)
        body = await swarm_out._within(deadline, f"checking SSH machine {self.name}", 2 * swarm_out.PROBE_TIMEOUT_S,
                                       lambda: swarm_out._require_work_orders(rec, needs))
        until = body.get("ssh_cert_valid_until")
        if isinstance(until, (int, float)) and not isinstance(until, bool) and until <= _now():
            raise swarm_out.HiveUnavailable(
                f"SSH machine {self.name}'s SSH certificate has expired; renew it on the machine; nothing was sent",
                CERT_EXPIRED)
        logger.info("carriers.ssh: opened round %s of %s on %s", round, dispatch_id, self.name)
        return RunHandle(carrier=SSH, location_id=rec["id"], round=int(round), run_ref=None,
                         address=None, auth_ref=f"hive_instances:{rec['id']}", opened_at=_now())


class _MachineClient:
    """``async with``: a client to the machine's Hive, its address found from the location
    when the block is entered (never one kept from before)."""

    def __init__(self, location_id: str, timeout: Optional[float]):
        self._id, self._timeout = location_id, timeout
        self._client: Optional[httpx.AsyncClient] = None

    async def __aenter__(self) -> httpx.AsyncClient:
        from core import swarm_out
        rec = await SshLocation(self._id).hive()
        self._client = swarm_out._client(rec) if self._timeout is None else swarm_out._client(rec, self._timeout)
        return await self._client.__aenter__()

    async def __aexit__(self, *exc) -> Any:
        assert self._client is not None
        return await self._client.__aexit__(*exc)


def _ssh_handle(handle: RunHandle) -> str:
    if handle.carrier != SSH or not handle.location_id:
        raise ValueError(f"not an SSH machine's run handle: {handle.carrier!r}")
    return handle.location_id


# -- the carrier ---------------------------------------------------------------------------

class SshCarrier:
    kind = SSH
    reaches_private = True                # per machine: each offer carries its own
    max_run_s: Optional[int] = None
    brain_lock_scope = "machine"
    duties = frozenset({FLEET, BRAIN_SYNC, USAGE_SYNC, FOLLOW_HOST})

    async def offers(self, needs: Needs) -> list[Offer]:
        """One warm offer per running SSH machine of an account the Host manages. Only a
        live tunnel is probed: a machine without one is ``unreachable`` now and its tunnel
        is built in the background for the next dispatch (design §4.3). A named machine of
        this carrier gets its one offer unprobed; opening it finds out what it is."""
        from core import swarm_out
        from core.carriers.ec2 import _manageable
        from hive import accounts
        rows = await _rows()
        if needs.named is not None:
            named = [r for r in rows if needs.named in (r["id"], r["name"])]
            if len(named) != 1:
                return []
            r = named[0]
            try:
                cfg = config(r)
            except ValueError:
                return []
            last = _LAST.get(str(r["id"]))      # unprobed: its last answer, for a Bot's needs
            return [Offer(SSH, str(r["id"]), str(r["name"]), TIER_WARM,
                          in_flight=swarm_out.in_flight_at(str(r["id"]), str(r["name"])),
                          reaches_private=cfg["reaches_private"], brain_lock_scope=self.brain_lock_scope,
                          **_bot_fields(cfg, last[1] if last else None))]
        mode = await asyncio.to_thread(accounts.swarmai_account)
        open_runs = await asyncio.to_thread(swarm_out.open_runs_by_hive) or {}
        out: list[Offer] = []
        for r in rows:
            if r.get("status") != "running":
                continue
            acct = {"auth_method": r.get("_auth_method"), "account_id": r.get("_account_id"),
                    "id": r.get("account_ref")}
            if not _manageable(acct, mode):
                continue
            try:
                cfg = config(r)
            except ValueError as e:
                logger.warning("carriers.ssh: %s left out (%s)", r.get("name"), e)
                continue
            loc = SshLocation(str(r["id"]), str(r["name"]))
            probe = await loc.admission(build=False)
            if probe is None:
                ssh_tunnel.ensure_soon(loc.id, cfg["ssh_host"], cfg["local_port"], cfg["remote_port"])
            name = str(r["name"])
            out.append(Offer(SSH, loc.id, name, TIER_WARM, open_runs=open_runs.get(name, 0),
                             in_flight=swarm_out.in_flight_at(loc.id, name),
                             streaming=probe["streaming"] if probe else 0,
                             memory_percent=probe["memory_percent"] if probe else None,
                             reaches_private=cfg["reaches_private"], brain_lock_scope=self.brain_lock_scope,
                             blocked=blocked(probe, cfg, needs, health=health_reason(loc.id)),
                             **_bot_fields(cfg, probe)))
        return out

    def location(self, location_id: str, name: Optional[str] = None) -> SshLocation:
        return SshLocation(location_id, name)

    def client(self, handle: RunHandle, timeout: Optional[float] = None) -> _MachineClient:
        """``async with carrier.client(handle) as c``: a client to the round's machine, its
        tunnel's address found again each time (a rebuilt tunnel is on the same port)."""
        return _MachineClient(_ssh_handle(handle), timeout)

    async def connect(self, handle: RunHandle) -> dict[str, Any]:
        return await self.location(_ssh_handle(handle)).hive()

    async def running(self) -> list[SshLocation]:
        """The running SSH machines: the locations a timer of this carrier visits."""
        return [SshLocation(str(r["id"]), str(r["name"])) for r in await _rows() if r.get("status") == "running"]

    async def outputs(self, handle: RunHandle, dispatch_id: str) -> dict[str, Any]:
        """The run's kept result after one check on its machine, as an EC2 Hive's
        (``swarm_out_results.fetch``, which reaches it through this carrier's ``connect``).
        Never raises for the machine: a failure is the record's ``fetch_error``."""
        from core import swarm_out, swarm_out_results
        loc_id = _ssh_handle(handle)
        row = await asyncio.to_thread(swarm_out._log_row_of, dispatch_id)
        row = {**row, "hive_id": loc_id, "session_id": handle.run_ref or row.get("session_id")}
        return await swarm_out_results.fetch(row)

    async def state(self, handle: RunHandle) -> tuple[str, str]:
        """(state, reason) of the round's session from its machine, as an EC2 Hive's
        (``swarm_out.run_state`` over the row's status and the machine's session report)."""
        from core import swarm_out
        loc_id = _ssh_handle(handle)
        try:
            status: Optional[str] = (await swarm_out._hive_statuses()).get(loc_id, "gone")
        except Exception as e:  # noqa: BLE001 — store unreadable: the machine is asked anyway
            logger.warning("carriers.ssh: reading the statuses failed (%s)", type(e).__name__)
            status = None
        sessions = None
        if status in ("running", None):
            try:
                sessions = await self.location(loc_id).sessions()
            except Exception as e:  # noqa: BLE001 — the machine did not say: unknown
                logger.warning("carriers.ssh: session states of %s failed (%s)", loc_id, type(e).__name__)
        return swarm_out.run_state({"session_id": handle.run_ref}, status, sessions, False)

    async def release(self, handle: RunHandle, dispatch_id: str) -> None:
        """Tell the machine's Hive to remove the task's workspace (404: no such order there,
        done too). Raises when it was not done: the caller tries again."""
        from core import swarm_out, swarm_out_results
        if not isinstance(dispatch_id, str) or not swarm_out_results.DISPATCH_ID_RE.fullmatch(dispatch_id):
            raise ValueError("not a dispatch id")
        async with self.client(handle, swarm_out.PROBE_TIMEOUT_S * 4) as c:
            resp = await c.post(f"/api/hive/work/{dispatch_id}/release")
        if resp.status_code not in (200, 404):
            raise swarm_out.SwarmOutError(f"the SSH machine did not release {dispatch_id} (HTTP {resp.status_code})")

    async def follow_host(self) -> list[str]:
        """Update each running SSH machine that is idle and behind the Host's build, once per
        target (the Host's version and build id; design §5.4): claimed (running → updating),
        then ``hive.ssh_provisioner.update`` in the background, which ends 'running' (new or
        old container) or 'error'. Behind is ``hive_idle.follows``, the rule an EC2 Hive is
        judged by: another version, or at the version another build than the one this Host
        runs (from the machine's admission state; one that does not answer is judged by its
        version), unless this Host cannot make that build's package. Idle is
        ``hive_idle.busy_reasons`` empty, as for an EC2 Hive. Names of the machines whose
        update started. While this Host is making its build's package (hive/host_artifacts)
        no machine is updated; an update that ends asking to be tried again
        (``ssh_provisioner.update`` returns False: the package was still being made, or it
        could not be made for a reason that runs out, ``host_artifacts.package_expires``) is not
        counted: ``hive_idle.follows`` holds such a machine until that reason has run out."""
        from core import hive_idle, swarm_out
        from hive import host_artifacts
        version = hive_idle._host_version()
        if version is None:
            return []
        host_build = await hive_idle._host_build()
        if host_build is not None and host_artifacts.building("package", version, host_build):
            return []
        target = f"{version}+{host_build or ''}"
        machines = []
        for r in await _rows():
            if r.get("status") != "running" or (str(r["id"]), target) in _TRIED:
                continue
            at_version = str(r.get("version") or "").removeprefix("v") == version
            reported = await hive_idle._reported_build(str(r["id"])) \
                if host_build is not None and at_version else hive_idle._UNREAD
            if hive_idle.follows(r, version, host_build, reported):
                machines.append((r, reported))
        if not machines:
            return []
        open_runs = await asyncio.to_thread(swarm_out.open_runs_by_hive, True)
        lessons = await asyncio.to_thread(hive_idle._lessons_by_hive)
        started: list[str] = []
        for r, reported in machines:
            mid, name = str(r["id"]), str(r["name"])
            try:
                sessions = await SshLocation(mid, name).sessions()
            except Exception as e:  # noqa: BLE001 — unreachable: unknown, so busy
                logger.debug("ssh: sessions of %s not read (%s): counted busy", name, type(e).__name__)
                sessions = None
            reasons = hive_idle.busy_reasons(None if open_runs is None else open_runs.get(name, 0), sessions,
                                             None if lessons is None else lessons.get(mid, 0),
                                             swarm_out.dispatch_in_flight(mid, name))
            if reasons:
                continue
            from hive import ssh_provisioner
            try:
                await ssh_provisioner.claim_update(mid)
            except RuntimeError:                            # its status changed: tried next round
                continue
            if swarm_out.dispatch_in_flight(mid, name):     # began while the claim was made
                await ssh_provisioner.release_update_claim(mid)
                continue
            _TRIED.add((mid, target))                       # once per target, from here on
            logger.info("carriers.ssh: SSH machine %s is at v%s (build %s): updating it to the Host's "
                        "v%s (build %s)", name, str(r.get("version") or "?").removeprefix("v"),
                        reported[1] or "?", version, host_build or "?")
            task = asyncio.get_running_loop().create_task(ssh_provisioner.update(mid, version),
                                                          name=f"ssh-update-{mid[:8]}")
            _UPDATES.add(task)
            task.add_done_callback(_UPDATES.discard)
            task.add_done_callback(lambda t, k=(mid, target): _again(t, k))
            started.append(name)
        return started


#: machine id -> (when, its last admission state, whether its tunnel was only being started),
#: from every probe; a state of None with the tunnel answering means it did not answer
_LAST: dict[str, tuple[float, Optional[dict[str, Any]], bool]] = {}
#: a last answer older than this is refreshed in the background (the fleet polls every 30 s)
PROBE_FRESH_S = 30.0
#: ... and a probe that found no answer, or a tunnel still being started, after this
PROBE_RETRY_S = 5.0
#: the last background probe started by ``probe_soon`` for each machine
_PROBING: dict[str, asyncio.Task] = {}


def last_admission(location_id: str) -> Optional[tuple[float, Optional[dict[str, Any]], bool]]:
    """(when, the admission state, whether the tunnel was only being started) of the
    machine's last probe, or None when this Host never probed it."""
    return _LAST.get(str(location_id))


def probe_soon(location_id: str, name: str) -> None:
    """Probe the machine in the background (at most one probe of it at a time); its result is
    the next ``last_admission``."""
    running = _PROBING.get(str(location_id))
    if running is not None and not running.done():
        return

    async def go() -> None:
        try:
            await SshLocation(str(location_id), name).admission(build=False)
        except Exception as e:  # noqa: BLE001 — admission records what it can; the next read retries
            logger.info("carriers.ssh: background probe of %s failed (%s)", name, type(e).__name__)
    _PROBING[str(location_id)] = asyncio.get_running_loop().create_task(go(), name=f"ssh-probe-{location_id}")


#: machine id -> (when, what its last health look found: hive/ssh_provisioner.parse_health)
_HEALTH: dict[str, tuple[float, dict[str, Any]]] = {}
#: a machine whose Hive answers, and whose last look found nothing wrong, is looked at again
#: after this (a disk fills over hours, and each look is an SSH login) ...
HEALTH_FRESH_S = 300.0
#: ... one whose Hive does not answer, or whose last look found it blocked, after this (so a
#: machine that recovered is offered again within a minute)
HEALTH_RETRY_S = 60.0
#: a look older than this blocks nothing: the machine is not known now
HEALTH_MAX_AGE_S = 900.0
#: the look in flight for each machine
_LOOKING: dict[str, asyncio.Task] = {}
#: how often each machine's looks were forgotten (``forget_health``): what a look created
#: before the latest forget finds is discarded
_FORGOTTEN: dict[str, int] = {}


def forget_health(location_id: str) -> None:
    """Drop the machine's last health look (hive/ssh_provisioner: after an install, update or
    removal), and what a look in flight now finds (it began before the change); the next probe
    looks again."""
    lid = str(location_id)
    _HEALTH.pop(lid, None)
    _FORGOTTEN[lid] = _FORGOTTEN.get(lid, 0) + 1
    # the look in flight no longer counts as one: the next probe starts a fresh look at once,
    # and open_run waits for that one, not for the one whose finding is discarded
    _LOOKING.pop(lid, None)


def last_health(location_id: str) -> Optional[tuple[float, dict[str, Any]]]:
    """(when, what it found) of the machine's last health look, or None."""
    return _HEALTH.get(str(location_id))


def health_reason(location_id: str, now: Optional[float] = None) -> Optional[str]:
    """``disk_full`` or ``crash_loop`` when the machine's last health look, younger than
    HEALTH_MAX_AGE_S, found it so; None otherwise (no look, an old one, nothing wrong)."""
    from hive import ssh_provisioner
    got = _HEALTH.get(str(location_id))
    now = _now() if now is None else now
    if got is None or now - got[0] > HEALTH_MAX_AGE_S:
        return None
    if ssh_provisioner.low_disk(got[1]) is not None:
        return DISK_FULL
    if ssh_provisioner.restart_loop(got[1]):
        return CRASH_LOOP
    return None


def health_words(location_id: str) -> str:
    """The machine's health reason in words, with what to do; '' when it has none."""
    from hive import ssh_provisioner
    why = health_reason(location_id)
    h = (_HEALTH.get(str(location_id)) or (0.0, {}))[1]
    if why == DISK_FULL:
        return (f"its disk is nearly full ({ssh_provisioner.low_disk(h)} GB free, a task needs "
                f"{ssh_provisioner.MIN_FREE_GB} GB); updating it clears the Hive's build cache, or free space there")
    if why == CRASH_LOOP:
        return (f"its Hive keeps restarting ({_restarts(h)} restarts); "
                "its log is on the machine: docker logs swarmai-hive; updating it puts a new container in place")
    return ""


def _restarts(h: dict[str, Any]) -> int:
    """How often the Hive died lately (``deaths``), or its container's restart count when the
    event log was not read."""
    d = h.get("deaths")
    return d if isinstance(d, int) else int(h.get("restarts") or 0)


def look_soon(location_id: str, name: str, host: str, answered: bool) -> None:
    """Look at the machine's health in the background (at most one look at a time), unless
    its last look is younger than HEALTH_FRESH_S (its Hive *answered* and nothing was wrong)
    or HEALTH_RETRY_S. A look that fails keeps the last one, which ages out."""
    lid = str(location_id)
    last = _HEALTH.get(lid)
    every = HEALTH_FRESH_S if answered and health_reason(lid) is None else HEALTH_RETRY_S
    if last is not None and _now() - last[0] < every:
        return
    running = _LOOKING.get(lid)
    if running is not None and not running.done():
        return

    gen = _FORGOTTEN.get(lid, 0)           # when the look is created, not when it first runs

    async def go() -> None:
        from hive import ssh_provisioner
        try:
            got = await ssh_provisioner.machine_health(host)
        except Exception as e:  # noqa: BLE001 — not known now: the last look ages out
            logger.info("carriers.ssh: health look at %s failed (%s)", name, str(e)[:160])
            return
        if _FORGOTTEN.get(lid, 0) != gen:      # forgotten while it ran: it saw the machine before
            return
        _HEALTH[lid] = (_now(), got)
        if health_reason(lid) is not None:
            logger.warning("carriers.ssh: SSH machine %s takes no task: %s", name, health_words(lid))
    _LOOKING[lid] = asyncio.get_running_loop().create_task(go(), name=f"ssh-health-{lid}")


async def _look_done(location_id: str, timeout: float = 30.0) -> None:
    """Wait (at most *timeout*) for the machine's health look in flight, if one is: a task is
    then judged on what it finds. Never raises."""
    running = _LOOKING.get(str(location_id))
    if running is None or running.done():
        return
    try:
        if running.get_loop() is asyncio.get_running_loop():
            await asyncio.wait({running}, timeout=timeout)
    except Exception as e:  # noqa: BLE001 — judged on the last look
        logger.debug("carriers.ssh: waiting for the health look failed (%s)", type(e).__name__)


def _again(task: asyncio.Task, key: tuple[str, str]) -> None:
    """An update that asked to be tried again (it returned False) is not counted as tried."""
    if not task.cancelled() and task.exception() is None and task.result() is False:
        _TRIED.discard(key)


#: (machine id, "<version>+<build id>") whose automatic update was tried: once per target
_TRIED: set[tuple[str, str]] = set()
_UPDATES: set[asyncio.Task] = set()
