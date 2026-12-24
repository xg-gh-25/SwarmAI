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
  machine's latest SSH certificate ended: on a Cloud Desktop, Midway; SwarmAI renews it from
  this computer's sign-in when the internal toolkit says how, hive/ssh_provisioner.mint_due,
  else the person renews it on the machine: ``cert_fix``),
  ``out_of_date``, ``saturated``, and ``not_general`` when the person narrowed it to tasks that
  need a private network (``general_tasks`` off; it is on by default, D8). Two come from the
  machine itself rather than its Hive's answer, and win over ``unreachable`` because they say
  why it does not answer: ``disk_full`` (its home's or docker's disk has less than
  ``ssh_provisioner.MIN_FREE_GB`` free) and ``crash_loop`` (the Hive's container died
  ``ssh_provisioner.LOOP_RESTARTS`` times in ``LOOP_WINDOW_S``). ``signin_expired``: the sign-in
  check the internal toolkit declares for the machine (``core.internal_toolkit.session_check``)
  exited non-zero at its last health look, so the sign-in its private work needs has lapsed
  there; it keeps away only a task that needs a private network or names the machine (never a
  general task), and it is the person's to renew (``signin_reason``). ``pid_exhaustion`` comes from
  the process table its Hive reports with each probe (core/hive_pids: zombies that keep growing,
  or PIDs running out within hours at the measured rate); core/hive_idle restarts its container
  in place once it holds no task, a bounded number of times. ``cert_unreadable``: the
  machine has SSH certificate files but none it can use (one is empty or damaged, none is
  readable and valid: core/hive_ssh_mode ``cert_state``); a Hive from before that field never
  says so and is not blocked by it. ``cert_missing``: the machine's ``~/.ssh`` holds no
  certificate file at all (``ssh_cert_missing``), so its container, which signs in to internal
  git with that file and never the SSH agent, can clone no internal repository; like a lapsed
  sign-in it keeps away only a task that needs a private network or names the machine, and the
  fix is the person's command on the machine (``missing_fix``). Only a machine known to use SSH
  certificates is judged so (``uses_certificates``: the person set its renew command, or the
  internal toolkit renews its certificate): one that signs in with plain keys never had one.
  A Hive from before that field never says so.
- **What the machine is now** (``machine_reason``): its fault, whatever the task (all but
  ``not_general`` and ``saturated``), from its last probe (``_LAST``, with why it did not answer:
  ``no_answer``, the tunnel down or its Hive silent behind a tunnel that is up) and its last
  health look. ``swarm_out.hives``, the dispatch hint (run_protocol ``_running_hives``) and
  ``private_reach`` read it, never the stored ``status`` alone: a machine that stopped
  answering stays ``running`` in its row. hive_idle.check_once probes every running machine
  each round (``probe_all``), so it is never older than a round.
- **How long it has been blocked** (``blocked_for``): this Host's own count of the time it
  saw the machine blocked, read at each probe; a gap between two reads longer than
  BLOCKED_GAP_S (the Host slept, or its daemon was down) adds nothing, nor does the time the
  machine was not ``running`` (an update, a restart: ``pause``). Past BLOCKED_AFTER_S the
  machine is a Needs You item (core/attention_authority) with ``attention_words``.
- **Its health look** (``look_soon``): whenever its admission probe runs with the tunnel up,
  the machine is also looked at over SSH (``ssh_provisioner.machine_health``: its disks' free
  space, the container's state, and the sign-in check the internal toolkit declares for it) in
  the background, never holding the probe: every
  HEALTH_FRESH_S while its Hive answers and the last look found nothing, every HEALTH_RETRY_S
  otherwise. A look older than HEALTH_MAX_AGE_S blocks nothing. Placement reads the last look
  (``health_reason``) and ``open_run`` refuses the machine on it (waiting for a look in flight),
  so a task is never sent to a machine that cannot keep it; the settings list, the fleet and
  ``hives`` show the reason on the machine's row. An install, update or removal drops the
  machine's last look (``forget_health``): it describes a container no longer there.
- **Frees its build tools' disk when it is nearly full** (``reclaim_soon``): a look that finds
  ``disk_full`` asks the machine's Hive to clear its scratch outside any order when it holds
  none (core/hive_workspace ``clear_scratch``: the container's /tmp, the unowned entries of
  its hive-work and run worktree roots) and then run its toolkit's ``reclaim`` (``POST
  /api/hive/reclaim``, core/build_workspace; design
  docs/design/2026-12-15-build-workspace-reclaim-and-land-on-latest.md §2.1) at once, not at
  its next sweep; at most once per machine per RECLAIM_EVERY_S, counted from when it was
  last asked. The next look (within HEALTH_RETRY_S) sees the space it freed; the machine's
  health words say what the last reclaim freed, the scratch included (``health_words``),
  and how much of the Hive's part is that scratch (``usage_words``).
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

from core import hive_pids
from core.carriers import capacity, ssh_tunnel
from core.carriers.base import (BRAIN_SYNC, FLEET, FOLLOW_HOST, SSH, TIER_WARM, USAGE_SYNC,
                                LocationUnavailable, Needs, Offer, RunHandle)

logger = logging.getLogger(__name__)

#: an SSH offer's blocked reasons beyond the EC2 ones (core/carriers/ec2)
UNREACHABLE, OUT_OF_DATE, SATURATED = "unreachable", "out_of_date", "saturated"
CERT_EXPIRED, NOT_GENERAL = "cert_expired", "not_general"
#: the sign-in a private task needs has lapsed on the machine (its health look's sign-in check)
SIGNIN_EXPIRED = "signin_expired"
#: the machine's certificate files are there, but none can be used (core/hive_ssh_mode)
CERT_UNREADABLE = "cert_unreadable"
#: the machine has no certificate file at all (core/hive_ssh_mode ``ssh_cert_missing``): only
#: a task that needs a private network or names the machine is kept away
CERT_MISSING = "cert_missing"
#: the reasons that keep only such tasks away: a general task still goes to the machine
PRIVATE_ONLY = frozenset({SIGNIN_EXPIRED, CERT_MISSING})
#: ... and the two the machine's own health look finds (``health_reason``)
DISK_FULL, CRASH_LOOP = "disk_full", "crash_loop"
#: ... and the one its Hive's process table says (core/hive_pids, also ``health_reason``)
PID_EXHAUSTION = hive_pids.PID_EXHAUSTION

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


def _read_rows() -> list[dict[str, Any]]:
    """``_rows``. Blocking."""
    import sqlite3
    from contextlib import closing

    from core import swarm_out
    with closing(sqlite3.connect(swarm_out._db_path(), timeout=3.0)) as conn:
        conn.row_factory = sqlite3.Row
        if "carrier" not in {r[1] for r in conn.execute("PRAGMA table_info(hive_instances)")}:
            return []
        return [dict(r) for r in conn.execute(
            "SELECT i.*, a.auth_method AS _auth_method, a.account_id AS _account_id "
            "FROM hive_instances i LEFT JOIN hive_accounts a ON a.id = i.account_ref "
            "WHERE i.carrier = ? ORDER BY i.name", (SSH,))]


async def _rows() -> list[dict[str, Any]]:
    """Every SSH machine's row with its account's role fields, by name (one read on a pool
    thread, as ``swarm_out._row_and_account``)."""
    from core import executors
    return await executors.run_in("hive_rows", _read_rows)


def parse_admission(d: Any) -> Optional[dict[str, Any]]:
    """An SSH machine's ``admission-state``, as the EC2 one is read, plus the end of its
    latest SSH certificate (``ssh_cert_valid_until``: None when it has none or did not say)."""
    from core.carriers.ec2 import parse_admission as ec2_parse
    got = ec2_parse(d)
    if got is None:
        return None
    v = d.get("ssh_cert_valid_until")
    got["cert_valid_until"] = float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    # only a Hive that says so: one from before the field is not blocked by it
    got["cert_unreadable"] = d.get("ssh_cert_unreadable") is True
    got["cert_missing"] = d.get("ssh_cert_missing") is True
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
            now: Optional[float] = None, health: Optional[str] = None,
            signin: Optional[str] = None) -> Optional[str]:
    """Why the machine cannot take this task now, or None (design §4.2). *health*: the reason
    its last health look found (``health_reason``), before ``unreachable``: it says why the
    Hive does not answer, and a nearly full disk blocks a Hive that still answers. No
    certificate end reported does not block a general task: not every machine uses SSH
    certificates; a machine known to use them (``uses_certificates``) whose Hive says it has no
    certificate file (``cert_missing``, judged in ``admission``) takes no task that needs a
    private network or names it. *signin*: ``signin_reason``, which blocks
    only those tasks too."""
    now = _now() if now is None else now
    if not needs.private and needs.named is None and not cfg["general_tasks"]:
        return NOT_GENERAL
    why = fault(probe, now, health)
    if why is not None:
        return why
    if _signs_in(needs) and missing(probe) is not None:
        return CERT_MISSING
    if signin == SIGNIN_EXPIRED and _signs_in(needs):
        return SIGNIN_EXPIRED
    if (probe or {}).get("saturated"):
        return SATURATED
    return None


def _signs_in(needs: Optional[Needs]) -> bool:
    """Whether a task with *needs* is one a lapsed sign-in keeps away (``signin_expired``): it
    needs a private network, or names the machine."""
    return needs is not None and (bool(needs.private) or needs.named is not None)


def uses_certificates(cfg: dict[str, Any]) -> bool:
    """Whether the machine is known to sign in with an SSH certificate, so that having no
    certificate file there (``cert_missing``) keeps its private work away: the person set the
    command that renews its certificate (``cert_renew_hint``), or the internal toolkit renews
    its certificate from this computer's sign-in (hive/ssh_provisioner.mint_declared). A
    machine that signs in with plain keys has neither. Blocking (it may read the toolkit's
    manifest): call it off the loop. A change of the renew command is judged at the machine's
    next probe, which saving it starts (hive/ssh_provisioner.set_options). Never raises."""
    if str(cfg.get("cert_renew_hint") or "").strip():
        return True
    try:
        from hive import ssh_provisioner
        return ssh_provisioner.mint_declared(str(cfg.get("ssh_host") or "")) is not None
    except Exception as e:  # noqa: BLE001 — not known: not judged
        logger.info("carriers.ssh: the toolkit's certificate renewal unreadable (%s)", type(e).__name__)
        return False


def missing(probe: Optional[dict[str, Any]]) -> Optional[str]:
    """``cert_missing`` when the machine's Hive said at *probe* that it has no SSH certificate
    file (``parse_admission``), else None."""
    return CERT_MISSING if (probe or {}).get("cert_missing") is True else None


def fault(probe: Optional[dict[str, Any]], now: float, health: Optional[str] = None) -> Optional[str]:
    """What is wrong with the machine itself, whatever the task (``blocked`` without the
    person's settings and the load): its health reason, ``unreachable`` (*probe* None),
    ``cert_expired``, ``cert_unreadable`` or ``out_of_date``; None when nothing is."""
    if health in (DISK_FULL, CRASH_LOOP, PID_EXHAUSTION):
        return health
    if probe is None:
        return UNREACHABLE
    until = probe.get("cert_valid_until")
    if isinstance(until, (int, float)) and until <= now:
        return CERT_EXPIRED
    if probe.get("cert_unreadable") is True:
        return CERT_UNREADABLE
    if probe.get("capable") is not True:
        return OUT_OF_DATE
    return None


async def private_reach() -> bool:
    """Whether a running SSH machine that is not blocked now (``machine_reason``, which
    includes a lapsed sign-in: such a machine takes no private task) says it reaches a private
    network (``/spec`` tells the agent so: a task with private needs is
    placed there, design §4.4). Never raises."""
    try:
        rows = await _rows()
    except Exception as e:  # noqa: BLE001 — unreadable: none known
        logger.info("carriers.ssh: machines unreadable (%s)", type(e).__name__)
        return False
    for r in rows:
        if r.get("status") != "running" or machine_reason(str(r["id"])) is not None:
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
        (``last_admission``), with why there was none (``no_answer``): the settings list shows
        it without probing again, and the machine's blocked clock reads it (``observe``)."""
        self._starting = False
        self._look: Optional[str] = None
        self._why: Optional[str] = None
        got = await self._admission(build)
        now = _now()
        if self._why == NOT_RUNNING:              # updating, restarting: nothing known of it now
            _LAST.pop(self.id, None)
            _WHY.pop(self.id, None)
            pause(self.id, now)
            return got
        _LAST[self.id] = (now, got, self._starting)
        _WHY[self.id] = None if got is not None else self._why
        if got is not None:                       # its process table, for the trend (core/hive_pids)
            hive_pids.record(self.id, got.get("proc"), now)
        if self._look:
            look_soon(self.id, self.name, self._look, answered=got is not None)
        if got is not None or self._why in (TUNNEL_DOWN, HIVE_SILENT):
            observe(self.id, now)
        return got

    async def _admission(self, build: bool) -> Optional[dict[str, Any]]:
        from core import swarm_out
        try:
            row, acct, cfg = await self._row()
            if row.get("status") != "running":
                self._why = NOT_RUNNING
            rec = self._record(row, acct, cfg)
            self._why = TUNNEL_DOWN
            if build:
                await ssh_tunnel.ensure(self.id, cfg["ssh_host"], cfg["local_port"], cfg["remote_port"])
            elif not await asyncio.to_thread(ssh_tunnel.alive, self.id, cfg["local_port"]):
                ssh_tunnel.ensure_soon(self.id, cfg["ssh_host"], cfg["local_port"], cfg["remote_port"])
                # not an answer yet while a first build runs; once a build failed (and none
                # came up since) it is one: unreachable, with ssh's error, while it retries
                self._starting = not ssh_tunnel.build_failed(self.id)
                return None
            self._why = HIVE_SILENT
            self._look = cfg["ssh_host"]           # the tunnel is up: the machine is looked at too
            async with swarm_out._client(rec, swarm_out.PROBE_TIMEOUT_S) as client:
                r = await client.get("/api/chat/sessions/admission-state")
            if r.status_code != 200:
                return None
            d = r.json()
        except Exception as e:                          # unreachable, timed out, not JSON
            logger.warning("carriers.ssh: admission probe of %s failed (%s)", self.name, type(e).__name__)
            return None
        got = parse_admission(d)
        # plain keys: no certificate is expected (the toolkit's manifest is read off the loop)
        if got is not None and got["cert_missing"] and not await asyncio.to_thread(uses_certificates, cfg):
            got["cert_missing"] = False
        return got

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
        out["blocked"] = shown_reason(self.id)
        return out

    async def open_run(self, dispatch_id: str, round: int, deadline: Any = None,
                       needs: Optional[Needs] = None) -> RunHandle:
        """Make the machine ready for a run: its tunnel (at most READY_TIMEOUT_S), its health
        (``health_reason``, after the look in flight: a nearly full disk or a Hive in a restart
        loop; for a task that needs a private network or names the machine, also a lapsed
        sign-in: ``signin_reason``), then its ``admission-state`` as an EC2 Hive's is read
        (``swarm_out._require_work_orders``), then its certificate (for a task that needs a
        private network or names the machine, also a certificate file it has at all:
        ``cert_missing``). Each of these failing is LocationUnavailable, before anything is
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
        if _signs_in(needs) and signin_reason(rec["id"]) == SIGNIN_EXPIRED:
            raise swarm_out.HiveUnavailable(
                f"SSH machine {self.name}: {_w('en', 'health_signin')}; nothing was sent", SIGNIN_EXPIRED)
        body = await swarm_out._within(deadline, f"checking SSH machine {self.name}", 2 * swarm_out.PROBE_TIMEOUT_S,
                                       lambda: swarm_out._require_work_orders(rec, needs))
        until = body.get("ssh_cert_valid_until")
        if isinstance(until, (int, float)) and not isinstance(until, bool) and until <= _now():
            raise swarm_out.HiveUnavailable(
                f"SSH machine {self.name}'s SSH certificate has expired; renew it on the machine; nothing was sent",
                CERT_EXPIRED)
        if body.get("ssh_cert_unreadable") is True:
            raise swarm_out.HiveUnavailable(
                f"SSH machine {self.name}'s SSH certificate cannot be read (a certificate file in ~/.ssh is "
                "empty or damaged); renew it on the machine; nothing was sent", CERT_UNREADABLE)
        try:
            cfg = config(rec)
        except ValueError:
            cfg = {}
        if _signs_in(needs) and body.get("ssh_cert_missing") is True \
                and await asyncio.to_thread(uses_certificates, cfg):
            raise swarm_out.HiveUnavailable(
                f"SSH machine {self.name}: {refusal_words(CERT_MISSING, cfg)}; nothing was sent", CERT_MISSING)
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
    brain_lock_scope = "machine"
    duties = frozenset({FLEET, BRAIN_SYNC, USAGE_SYNC, FOLLOW_HOST})

    async def offers(self, needs: Needs) -> list[Offer]:
        """One warm offer per running SSH machine of an account the Host manages. Only a
        live tunnel is probed: a machine without one is ``unreachable`` now and its tunnel
        is built in the background for the next dispatch (design §4.3). A named machine of
        this carrier gets its one offer unprobed; opening it finds out what it is. Every
        offer carries the machine's open runs and its ``capacity`` from what its install
        recorded about it (``instance_type``, core/carriers/capacity.of_ssh)."""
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
            open_runs = await asyncio.to_thread(swarm_out.open_runs_by_hive, False, True) or {}
            return [Offer(SSH, str(r["id"]), str(r["name"]), TIER_WARM,
                          open_runs=open_runs.get(str(r["name"]), 0),
                          in_flight=swarm_out.in_flight_at(str(r["id"]), str(r["name"])),
                          reaches_private=cfg["reaches_private"], brain_lock_scope=self.brain_lock_scope,
                          capacity=capacity.of_ssh(r.get("instance_type")),
                          **_bot_fields(cfg, last[1] if last else None))]
        mode = await asyncio.to_thread(accounts.swarmai_account)
        open_runs = await asyncio.to_thread(swarm_out.open_runs_by_hive, False, True) or {}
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
                             blocked=blocked(probe, cfg, needs, health=health_reason(loc.id),
                                             signin=signin_reason(loc.id)),
                             capacity=capacity.of_ssh(r.get("instance_type")),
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
#: why the last probe of each machine got no answer (``no_answer``), None when it got one
TUNNEL_DOWN, HIVE_SILENT, NOT_RUNNING = "tunnel", "hive", "not_running"
_WHY: dict[str, Optional[str]] = {}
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


def no_answer(location_id: str) -> Optional[str]:
    """Why the machine's last probe got no answer: TUNNEL_DOWN (this Host's tunnel to it is not
    up: ssh's error is ``ssh_tunnel.last_error``), HIVE_SILENT (the tunnel is up, the Hive
    behind it did not answer), or None (it answered, or was never probed)."""
    return _WHY.get(str(location_id))


def machine_reason(location_id: str, now: Optional[float] = None) -> Optional[str]:
    """What is wrong with the machine now (``fault``: its health reason, else what its last
    probe found, else ``missing`` and ``signin_reason``, which keep only private and named
    tasks away: PRIVATE_ONLY), or
    None when nothing is or it is not known: never probed, its last probe older than
    HEALTH_MAX_AGE_S or caught its tunnel being built for the first time."""
    return _reason(location_id, now)[1]


def _reason(location_id: str, now: Optional[float] = None) -> tuple[bool, Optional[str]]:
    """(known, ``machine_reason``)."""
    lid = str(location_id)
    now = _now() if now is None else now
    health = health_reason(lid, now)
    if health is not None:
        return True, health
    last = _LAST.get(lid)
    if last is None or now - last[0] > HEALTH_MAX_AGE_S or (last[1] is None and last[2]):
        return False, None
    return True, fault(last[1], now) or missing(last[1]) or signin_reason(lid, now)


#: the reasons a machine's row names itself (``shown_reason``): what the machine lacks beside
#: an answer (the panel says ``unreachable`` and ``cert_expired`` from the probe's fields)
SHOWN = (DISK_FULL, CRASH_LOOP, PID_EXHAUSTION, CERT_UNREADABLE, SIGNIN_EXPIRED, CERT_MISSING)


def shown_reason(location_id: str) -> Optional[str]:
    """``machine_reason`` when it is one of SHOWN, else None (the fleet's and the settings
    row's ``blocked``)."""
    why = machine_reason(location_id)
    return why if why in SHOWN else None


# -- how long a machine has been blocked (module doc) ------------------------------------------

#: a gap between two reads of a machine longer than this adds nothing to its blocked time: the
#: Host slept or its daemon was down (two rounds of hive_idle.check_once, which probes every
#: running machine; the fleet probes more often while the panel is open)
BLOCKED_GAP_S = 600.0
#: how long a machine must have been seen blocked before it is a Needs You item: the read clock
#: of a silent run (core/swarm_out_silence SILENT_AFTER_S)
BLOCKED_AFTER_S = 15 * 60.0
#: how long before a machine's SSH certificate ends the panel says so, and Needs You too while a
#: task runs or is being sent there (core/attention_authority): as for this computer's own
CERT_WARN_S = 3600.0
#: machine id -> {reason, since, last, counted, paused} while it is blocked
_BLOCKED: dict[str, dict[str, Any]] = {}


def observe(location_id: str, now: Optional[float] = None) -> None:
    """One read of a running machine (each probe): its blocked time grows by the time since the
    last read when it was blocked then and now, that read was not a pause and the gap is at most
    BLOCKED_GAP_S; a machine found not blocked loses its clock; one not known now keeps it as it
    is."""
    lid = str(location_id)
    now = _now() if now is None else now
    known, why = _reason(lid, now)
    if not known:
        return
    if why is None:
        _BLOCKED.pop(lid, None)
        return
    e = _BLOCKED.get(lid)
    # new, the clock moved back, or the reason moved to or from one that lets general tasks in
    # (PRIVATE_ONLY: a lapsed sign-in, no certificate file) and can last for days, so its time
    # says nothing of a machine that takes no task at all, nor the other way round
    if e is None or now < e["last"] or (e["reason"] != why and bool(PRIVATE_ONLY & {e["reason"], why})):
        _BLOCKED[lid] = {"reason": why, "since": now, "last": now, "counted": 0.0, "paused": False}
        return
    gap = now - e["last"]
    if not e["paused"] and gap <= BLOCKED_GAP_S:
        e["counted"] += gap
    e.update(reason=why, last=now, paused=False)


def pause(location_id: str, now: Optional[float] = None) -> None:
    """The machine is not ``running`` (an update, a restart, an error): the time until its next
    read as running is not counted."""
    e = _BLOCKED.get(str(location_id))
    if e is not None:
        e.update(last=_now() if now is None else now, paused=True)


def blocked_for(location_id: str, now: Optional[float] = None) -> Optional[tuple[str, float]]:
    """(reason, seconds this Host saw it blocked) of a machine blocked now, or None: not
    blocked, paused, or its last read older than BLOCKED_GAP_S (a clock from before the Host
    slept says nothing about now)."""
    e = _BLOCKED.get(str(location_id))
    now = _now() if now is None else now
    if e is None or e["paused"] or now - e["last"] > BLOCKED_GAP_S:
        return None
    return str(e["reason"]), float(e["counted"])


async def probe_all() -> list[str]:
    """Probe every running SSH machine at once (hive_idle.check_once, each round, whether or
    not it needs an update): its answer, why it gave none and its blocked clock; a machine not
    running has its clock paused. The ids of the machines whose Hive did not answer behind a
    tunnel that is up (HIVE_SILENT: hive/ssh_provisioner.restart looks at them). Never raises."""
    try:
        rows = await _rows()
    except Exception as e:  # noqa: BLE001 — unreadable: next round
        logger.info("carriers.ssh: machines unreadable (%s)", type(e).__name__)
        return []
    now = _now()
    for r in rows:
        if r.get("status") != "running":
            pause(str(r["id"]), now)

    async def one(r: dict[str, Any]) -> None:
        try:
            await SshLocation(str(r["id"]), str(r["name"])).admission(build=False)
        except Exception as e:  # noqa: BLE001 — admission records what it can
            logger.info("carriers.ssh: probe of %s failed (%s)", r.get("name"), type(e).__name__)
    running = [r for r in rows if r.get("status") == "running"]
    await asyncio.gather(*(one(r) for r in running))
    try:
        # a withdraw of the person's settings that has not reached its machine yet, in the
        # background (core/host_sync ``retry_withdraws_soon``): it never holds up the round
        from core import host_sync
        host_sync.retry_withdraws_soon()
    except Exception as e:  # noqa: BLE001 — next round
        logger.info("carriers.ssh: pending withdraws not retried (%s)", type(e).__name__)
    return [str(r["id"]) for r in running if _WHY.get(str(r["id"])) == HIVE_SILENT]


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


#: a machine's Hive is asked to reclaim at most once in this (``reclaim_soon``)
RECLAIM_EVERY_S = 1800.0
#: the wait for its answer: the provider's own bound (core/build_workspace
#: RECLAIM_TIMEOUT_S) and a margin; a guard against a Hive that never answers
RECLAIM_WAIT_S = 960.0
#: what the last reclaim freed is said for this long (``last_reclaim``): about two asks
RECLAIM_SHOWN_S = 2 * RECLAIM_EVERY_S
#: machine id -> when its Hive was last asked to reclaim
_RECLAIM_ASKED: dict[str, float] = {}
#: machine id -> (when, GB the last reclaim freed, or None when it failed); a machine whose
#: toolkit has no reclaim, whose Hive is older than the route or did not answer, has no entry
_RECLAIMED: dict[str, tuple[float, Optional[float]]] = {}
#: the reclaim request in flight for each machine
_RECLAIMING: dict[str, asyncio.Task] = {}


def reclaim_soon(location_id: str, name: str) -> bool:
    """Ask the machine's Hive to reclaim its build tools' disk now (module doc), unless it was
    asked within RECLAIM_EVERY_S or an ask is in flight; True when it was asked. What it
    freed is kept for ``health_words``; a failure is logged only. An ask that never reached
    the Hive (no tunnel, no answer) does not count: the next look asks again."""
    lid = str(location_id)
    now = _now()
    last = _RECLAIM_ASKED.get(lid)
    running = _RECLAIMING.get(lid)
    if (last is not None and now - last < RECLAIM_EVERY_S) or (running is not None and not running.done()):
        return False
    _RECLAIM_ASKED[lid] = now

    async def go() -> None:
        from core.carriers import registry
        try:
            rec = await SshLocation(lid, name).hive()
            async with registry.client_for(rec, RECLAIM_WAIT_S) as client:
                r = await client.post("/api/hive/reclaim")
            body = r.json() if r.status_code == 200 else None
        except Exception as e:  # noqa: BLE001 — logged; the machine stays disk_full till space is free
            # not reached (no tunnel, no answer in time): nothing is known of what it freed,
            # and it was not asked
            logger.info("carriers.ssh: reclaim on %s not asked (%s)", name, str(e)[:160])
            if _RECLAIM_ASKED.get(lid) == now:
                _RECLAIM_ASKED.pop(lid, None)
            return
        if r.status_code == 404:
            return                          # a Hive older than the route
        if not isinstance(body, dict):
            logger.info("carriers.ssh: reclaim on %s answered HTTP %s", name, r.status_code)
            _RECLAIMED[lid] = (_now(), None)
            return
        # the Hive's scratch outside any order, cleared first when it held none
        # (core/hive_workspace.clear_scratch; a Hive older than it sends none)
        scratch = body.get("scratch") if isinstance(body.get("scratch"), dict) else {}
        sgb = scratch.get("freed_gb")
        sgb = float(sgb) if scratch.get("cleared") is True and isinstance(sgb, (int, float)) \
            and not isinstance(sgb, bool) and sgb > 0 else 0.0
        if body.get("busy") or not (body.get("providers") or body.get("errors")):
            if sgb:                         # no provider ran, the scratch clear did
                _RECLAIMED[lid] = (_now(), round(sgb, 1))
                logger.warning("carriers.ssh: reclaim on %s: the Hive's scratch freed %s GB", name, sgb)
            return                          # one already runs, or no provider declares reclaim
        freed = body.get("freed_gb")
        ok = isinstance(freed, (int, float)) and not isinstance(freed, bool) and freed >= 0 \
            and bool(body.get("providers"))
        # a provider's failure with the scratch cleared still says what was freed (the
        # failure is in the log line below and the Hive's)
        _RECLAIMED[lid] = (_now(), round(float(freed) + sgb, 1) if ok else (round(sgb, 1) if sgb else None))
        logger.warning("carriers.ssh: reclaim on %s: %s", name,
                       f"freed {freed} GB, the Hive's scratch {sgb} GB" if ok else f"failed {body.get('errors')}")
    task = asyncio.get_running_loop().create_task(go(), name=f"ssh-reclaim-{lid}")
    _RECLAIMING[lid] = task
    task.add_done_callback(lambda t: _RECLAIMING.pop(lid, None) if _RECLAIMING.get(lid) is t else None)
    return True


def last_reclaim(location_id: str, now: Optional[float] = None) -> Optional[tuple[float, Optional[float]]]:
    """(when, GB freed or None when it failed) of the machine's last reclaim, younger than
    RECLAIM_SHOWN_S, or None: an older one says nothing of the disk now."""
    got = _RECLAIMED.get(str(location_id))
    now = _now() if now is None else now
    return got if got is not None and now - got[0] <= RECLAIM_SHOWN_S else None


def forget_health(location_id: str) -> None:
    """Drop the machine's last health look (hive/ssh_provisioner: after an install, update or
    removal), and what a look in flight now finds (it began before the change); the next probe
    looks again."""
    lid = str(location_id)
    _HEALTH.pop(lid, None)
    # its reclaims too: a reinstalled machine is asked at once when its disk is full, and an
    # ask in flight to the old container is dropped (the Hive's own reclaim ends by itself;
    # what a provider deletes is its caches, which are made again)
    _RECLAIM_ASKED.pop(lid, None)
    _RECLAIMED.pop(lid, None)
    asking = _RECLAIMING.pop(lid, None)
    if asking is not None and not asking.done():
        asking.cancel()
    _FORGOTTEN[lid] = _FORGOTTEN.get(lid, 0) + 1
    # the look in flight no longer counts as one: the next probe starts a fresh look at once,
    # and open_run waits for that one, not for the one whose finding is discarded
    _LOOKING.pop(lid, None)


def last_health(location_id: str) -> Optional[tuple[float, dict[str, Any]]]:
    """(when, what it found) of the machine's last health look, or None."""
    return _HEALTH.get(str(location_id))


def health_reason(location_id: str, now: Optional[float] = None) -> Optional[str]:
    """``disk_full`` or ``crash_loop`` when the machine's last health look, younger than
    HEALTH_MAX_AGE_S, found it so (``_look_reason``), else ``pid_exhaustion`` when the process
    table its Hive reports is heading for PID exhaustion (core/hive_pids ``reason``); None
    otherwise (no look and no reading, old ones, nothing wrong)."""
    now = _now() if now is None else now
    return _look_reason(location_id, now) or hive_pids.reason(str(location_id), now)


def _look_reason(location_id: str, now: Optional[float] = None) -> Optional[str]:
    """``health_reason`` from the machine's last health look alone."""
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


def signin_reason(location_id: str, now: Optional[float] = None) -> Optional[str]:
    """``signin_expired`` when the toolkit's sign-in check, at its last answer younger than
    HEALTH_MAX_AGE_S (``signin_at``, kept across looks whose check could not answer:
    ``_keep_signin``), exited non-zero (``signin_ok`` False); None otherwise (no look, an old
    answer, no check declared, or one that passed). Only a task that needs a private network or names the machine is kept away by it
    (``blocked``, ``open_run``)."""
    got = _HEALTH.get(str(location_id))
    now = _now() if now is None else now
    if got is None or got[1].get("signin_ok") is not False:
        return None
    at = got[1].get("signin_at")
    at = at if isinstance(at, (int, float)) and not isinstance(at, bool) else got[0]
    return SIGNIN_EXPIRED if now - at <= HEALTH_MAX_AGE_S else None


def _keep_signin(old: Optional[tuple[float, dict[str, Any]]], got: dict[str, Any], now: float,
                 checked: bool = True) -> None:
    """Carry the last sign-in answer of the look *old* (when, what it found) into *got* when *got*
    has none of its own: a check that could not answer this time says nothing, so the earlier
    answer stands, aged by its own time (``signin_at``, else that look's), never by the new
    look's. *checked* False: the new look ran no check (the toolkit no longer declares one for
    the machine), so nothing is carried."""
    if not checked or old is None or "signin_ok" in got or not isinstance(old[1].get("signin_ok"), bool):
        return
    at = old[1].get("signin_at")
    at = at if isinstance(at, (int, float)) and not isinstance(at, bool) else old[0]
    if now - at <= HEALTH_MAX_AGE_S:
        got["signin_ok"], got["signin_at"] = old[1]["signin_ok"], at


#: the words of a machine's health and of its Needs You item (``health_words``,
#: ``usage_words``, ``attention_words``), in English and Chinese (core/ui_language: same
#: keys, same placeholders). English unless a caller asks for another language: the Needs
#: You card asks for the app's, its message and every other reader keep English.
_WORDS_EN = {
    "sentence_sep": " ",
    "health_disk": ("its disk is nearly full ({free} GB free, a task needs {need} GB); updating it "
                    "clears the Hive's build cache, or free space there"),
    "health_disk_used": "{words}; {used}",
    "reclaimed": ("{words}; SwarmAI's last cleanup there (the Hive's scratch and its build tools' "
                  "caches) freed {gb} GB"),
    "reclaim_failed": ("{words}; SwarmAI's last cleanup of its build tools' caches there failed "
                       "(its Hive's log says why)"),
    "health_crash": ("its Hive keeps restarting ({n} restarts); its log is on the machine: docker "
                     "logs swarmai-hive; updating it puts a new container in place"),
    "health_signin": ("the sign-in its private tasks need has lapsed on the machine (its sign-in "
                      "check fails), so it takes no task that needs the private network or names it; "
                      "other tasks still go there"),
    "usage": ("of the {used} GB in use, the Hive takes {hive} GB (its folder ~/.swarmai-hive, "
              "its images, its container and its work folders), docker's build cache {cache} GB, "
              "and other files {other} GB (the machine's own: SwarmAI never removes them)"),
    "usage_scratch": ("{words}; {scratch} GB of the Hive's part is scratch its tasks left outside "
                      "their own folders (in its container's /tmp and beside its work folders), "
                      "which SwarmAI clears as soon as the Hive holds no task"),
    "on_machine_hint": "on the machine, run {hint}",
    "on_machine": "renew it on the machine",
    "mint_fix": ("SwarmAI renews it from this computer's sign-in by itself, and it is still not "
                 "renewed: {host}, and the machine's follows within {m} minutes; if it still does "
                 "not, {machine}"),
    "did_limit": ("SwarmAI started it again {n} times in the last hour and does not start it "
                  "again by itself."),
    "did_stopped_by_person": ("Its container was stopped on the machine (not by a crash), so "
                              "SwarmAI leaves it stopped: start it there with docker start "
                              "swarmai-hive."),
    "did_low_disk": ("SwarmAI does not start it again while the machine has less than {gb} GB "
                     "free: free space there."),
    "did_missing": ("Its container is gone from the machine: update it in Swarm Out settings to "
                    "put a new one in place."),
    "did_leave": "docker is starting its container again.",
    "did_running": ("Its container runs, but the Hive in it does not answer: restart it on the "
                    "machine (docker restart swarmai-hive)."),
    "did_restarted": "SwarmAI started it again, and it still does not answer.",
    "did_failed": "SwarmAI could not start it again (why is in this computer's SwarmAI log).",
    "silent_title": "{name}'s Hive does not answer",
    "silent_lead": "The machine answers over SSH, but its Hive does not.",
    "silent_log": ("Its log on the machine: docker logs swarmai-hive, or the Hive's own "
                   "~/.swarmai-hive/data/logs/backend.log."),
    "host_cert_title": "Renew this computer's SSH certificate to reach {name}",
    "host_cert_detail": ("ssh refused this computer's login to {name}, and this computer's own SSH "
                         "certificate has ended: {fix}. The machine is fine; it is reached again "
                         "by itself once you have."),
    "host_fix_hint": "run {hint} here",
    "host_fix": "renew it on this computer",
    "unreachable_title": "{name} cannot be reached",
    "unreachable_detail": ("This computer cannot reach it over SSH (ssh's error is on its row in "
                           "Swarm Out settings). Check that the machine is running and reachable "
                           "from this computer."),
    "disk_title": "{name}'s disk is nearly full",
    "no_task": "It takes no task: {why}.",
    "crash_title": "{name}'s Hive keeps restarting",
    "pids_title": "{name}'s Hive is running out of PIDs",
    "cert_title": "Renew {name}'s SSH certificate",
    "cert_detail": "Its SSH certificate on the machine has expired, so it takes no task: {fix}.",
    "unreadable_title": "{name}'s SSH certificate cannot be read",
    "unreadable_detail": ("A certificate file in ~/.ssh on the machine is empty or damaged (a "
                          "renewal on a full disk leaves it so) and no valid one is left, so it "
                          "takes no task: {fix}."),
    "health_missing": ("it has no SSH certificate file in ~/.ssh (its Hive signs in to internal git "
                       "with that file, never the SSH agent), so it takes no task that needs the "
                       "private network or names it; other tasks still go there"),
    "missing_title": "Put an SSH certificate file on {name}",
    "missing_detail": ("Its Hive finds no SSH certificate file in ~/.ssh on the machine: it signs in "
                       "to internal git with that file, never the SSH agent, so it can clone no "
                       "internal repository and takes no task that needs the private network or "
                       "names it; other tasks still go there: {fix}. If that writes no file, the "
                       "machine has no SSH key to sign yet: make one there with ssh-keygen first."),
    "missing_fix_hint": "on the machine, run {hint}",
    "missing_fix": ("on the machine, run your SSH sign-in so that it writes the certificate to a "
                    "file in ~/.ssh, not only to the SSH agent"),
    "refuse_missing": ("it has no SSH certificate file in ~/.ssh (its Hive signs in to internal git "
                       "with that file, never the SSH agent), so it takes no task that needs the "
                       "private network or names it: {fix}"),
    "refuse_expired": "its SSH certificate on the machine has expired: {fix}",
    "refuse_unreadable": ("its SSH certificate on the machine cannot be read (a certificate file in "
                          "~/.ssh is empty or damaged): {fix}"),
    "signin_title": "Sign in again on {name}",
    "signin_detail": ("The sign-in its private tasks need has lapsed on the machine (its sign-in "
                      "check fails), so it takes no task that needs the private network or names "
                      "it; other tasks still go there: {fix}. It takes them again once the check "
                      "passes."),
    "signin_fix": "sign in again on the machine",
    "signin_fix_hint": ("sign in again on the machine (when that sign-in comes from this computer's, "
                        "renew this one first: run {hint} here)"),
    "old_title": "{name}'s Hive is too old to take tasks",
    "old_detail": "It does not offer what a task needs: update it in Swarm Out settings.",
    "other_title": "{name} takes no task",
    "other_detail": "It is blocked ({reason}).",
}
_WORDS_ZH = {
    "sentence_sep": "",
    "health_disk": "它的磁盘快满了（剩 {free} GB，一个任务需要 {need} GB）；更新它会清掉 Hive 的构建缓存，也可以在那里腾出空间",
    "health_disk_used": "{words}；{used}",
    "reclaimed": "{words}；SwarmAI 上一次清理那里（Hive 的临时文件和构建工具的缓存），释放了 {gb} GB",
    "reclaim_failed": "{words}；SwarmAI 上一次清理那里构建工具的缓存失败了（原因在它的 Hive 日志里）",
    "health_crash": "它的 Hive 一直在重启（{n} 次重启）；日志在机器上：docker logs swarmai-hive；更新它会换上一个新容器",
    "health_signin": "机器上私有任务需要的登录已经失效（它的登录检查不通过），所以它不接需要内网或点名它的任务；其他任务照常发过去",
    "usage": "已用的 {used} GB 里，Hive 占 {hive} GB（它的文件夹 ~/.swarmai-hive、镜像、容器和工作目录），docker 的构建缓存 {cache} GB，其他文件 {other} GB（机器自己的，SwarmAI 从不删除）",
    "usage_scratch": "{words}；Hive 这部分里有 {scratch} GB 是任务留在自己目录之外的临时文件（在它容器的 /tmp 里和工作目录旁边），Hive 一没有任务，SwarmAI 就会清掉",
    "on_machine_hint": "在机器上运行 {hint}",
    "on_machine": "在机器上续期它",
    "mint_fix": "SwarmAI 会用这台电脑的登录自动续期它，但它还没续上：{host}，机器的证书会在 {m} 分钟内自动跟上；如果还是不行，{machine}",
    "did_limit": "SwarmAI 在过去一小时里重启了它 {n} 次，不会再自己重启。",
    "did_stopped_by_person": "它的容器是在机器上被停掉的（不是崩溃），所以 SwarmAI 让它保持停止：在那里用 docker start swarmai-hive 启动它。",
    "did_low_disk": "机器剩余空间不到 {gb} GB 时，SwarmAI 不会重启它：请在那里腾出空间。",
    "did_missing": "它的容器已经不在机器上了：在 Swarm Out 设置里更新它，换上一个新的。",
    "did_leave": "docker 正在重新启动它的容器。",
    "did_running": "它的容器在运行，但里面的 Hive 没有回应：在机器上重启它（docker restart swarmai-hive）。",
    "did_restarted": "SwarmAI 重启了它，它还是没有回应。",
    "did_failed": "SwarmAI 没能重启它（原因在这台电脑的 SwarmAI 日志里）。",
    "silent_title": "{name} 的 Hive 没有回应",
    "silent_lead": "机器能通过 SSH 回应，但它的 Hive 不回应。",
    "silent_log": "它在机器上的日志：docker logs swarmai-hive，或者 Hive 自己的 ~/.swarmai-hive/data/logs/backend.log。",
    "host_cert_title": "续期这台电脑的 SSH 证书，才能连上 {name}",
    "host_cert_detail": "ssh 拒绝了这台电脑登录 {name}，这台电脑自己的 SSH 证书已经到期：{fix}。机器本身没问题；你续期后会自动重新连上。",
    "host_fix_hint": "在这里运行 {hint}",
    "host_fix": "在这台电脑上续期它",
    "unreachable_title": "连不上 {name}",
    "unreachable_detail": "这台电脑无法通过 SSH 连上它（ssh 的报错在 Swarm Out 设置里它那一行）。请确认机器在运行，并且这台电脑能连到它。",
    "disk_title": "{name} 的磁盘快满了",
    "no_task": "它不接任务：{why}。",
    "crash_title": "{name} 的 Hive 一直在重启",
    "pids_title": "{name} 的 Hive 的 PID 快用完了",
    "cert_title": "续期 {name} 的 SSH 证书",
    "cert_detail": "它在机器上的 SSH 证书已过期，所以不接任务：{fix}。",
    "unreadable_title": "{name} 的 SSH 证书读不出来",
    "unreadable_detail": "机器上 ~/.ssh 里的一个证书文件是空的或坏了（在满了的磁盘上续期会这样），也没有剩下有效的，所以它不接任务：{fix}。",
    "health_missing": "它的 ~/.ssh 里没有 SSH 证书文件（它的 Hive 用这个文件登录内部 git，从不用 SSH agent），所以它不接需要内网或点名它的任务；其他任务照常发过去",
    "missing_title": "给 {name} 放一个 SSH 证书文件",
    "missing_detail": "它的 Hive 在机器的 ~/.ssh 里找不到 SSH 证书文件：它用这个文件登录内部 git，从不用 SSH agent，所以克隆不了任何内部仓库，也不接需要内网或点名它的任务；其他任务照常发过去：{fix}。如果这样还是没有写出文件，说明机器上还没有可签名的 SSH 密钥：先在那里用 ssh-keygen 生成一个。",
    "missing_fix_hint": "在机器上运行 {hint}",
    "missing_fix": "在机器上运行你的 SSH 登录命令，让它把证书写成 ~/.ssh 里的文件，而不是只放进 SSH agent",
    "refuse_missing": "它的 ~/.ssh 里没有 SSH 证书文件（它的 Hive 用这个文件登录内部 git，从不用 SSH agent），所以它不接需要内网或点名它的任务：{fix}",
    "refuse_expired": "它在机器上的 SSH 证书已过期：{fix}",
    "refuse_unreadable": "它在机器上的 SSH 证书读不出来（~/.ssh 里有证书文件是空的或坏了）：{fix}",
    "signin_title": "在 {name} 上重新登录",
    "signin_detail": "机器上私有任务需要的登录已经失效（它的登录检查不通过），所以它不接需要内网或点名它的任务；其他任务照常发过去：{fix}。检查一通过，它就会重新接这些任务。",
    "signin_fix": "在机器上重新登录",
    "signin_fix_hint": "在机器上重新登录（如果那个登录来自这台电脑的登录，先在这里运行 {hint} 续期这台电脑的）",
    "old_title": "{name} 的 Hive 太旧，接不了任务",
    "old_detail": "它提供不了任务需要的东西：在 Swarm Out 设置里更新它。",
    "other_title": "{name} 不接任务",
    "other_detail": "它被挡住了（{reason}）。",
}


def _w(lang: str, key: str, /, **fmt: object) -> str:
    from core.ui_language import text
    return text(_WORDS_EN, _WORDS_ZH, key, lang, **fmt)


def health_words(location_id: str, lang: str = "en") -> str:
    """The machine's health reason in words, with what to do, else its lapsed sign-in in words
    when that is the machine's reason (``machine_reason``); '' when it has neither. *lang*: ``"zh"`` for Chinese, else
    English."""
    from hive import ssh_provisioner
    why = health_reason(location_id)
    h = (_HEALTH.get(str(location_id)) or (0.0, {}))[1]
    if why == DISK_FULL:
        used = usage_words(h, lang)
        words = _w(lang, "health_disk", free=ssh_provisioner.low_disk(h), need=ssh_provisioner.MIN_FREE_GB)
        words = _w(lang, "health_disk_used", words=words, used=used) if used else words
        last = last_reclaim(location_id)
        if last is not None:
            words = (_w(lang, "reclaimed", words=words, gb=last[1]) if last[1] is not None
                     else _w(lang, "reclaim_failed", words=words))
        return words
    if why == CRASH_LOOP:
        return _w(lang, "health_crash", n=_restarts(h))
    if why == PID_EXHAUSTION:
        return hive_pids.words(str(location_id), lang)
    if why is None and machine_reason(location_id) == SIGNIN_EXPIRED:
        return _w(lang, "health_signin")
    if why is None and machine_reason(location_id) == CERT_MISSING:
        return _w(lang, "health_missing")
    return ""


def usage_words(h: dict[str, Any], lang: str = "en") -> str:
    """What takes the nearly full disk, when the look measured it (ssh_provisioner ``_usage``):
    the Hive's part and the rest, and of the Hive's part the scratch its tasks left outside
    their orders (``scratch_gb``, at least 1 GB), which the Hive clears once it holds no
    task (core/hive_workspace ``clear_scratch``, run first by the reclaim this disk asks
    for, ``reclaim_soon``); '' when it was not measured. *lang* as for ``health_words``."""
    u = h.get("usage") if isinstance(h, dict) else None
    if not isinstance(u, dict):
        return ""
    words = _w(lang, "usage", used=u.get("used_gb", 0), hive=u.get("hive_gb", 0),
               cache=u.get("build_cache_gb", 0), other=u.get("other_gb", 0))
    scratch = u.get("scratch_gb")
    if isinstance(scratch, (int, float)) and not isinstance(scratch, bool) and scratch >= 1:
        words = _w(lang, "usage_scratch", words=words, scratch=scratch)
    return words


def record_disk(location_id: str, home_free_gb: Any, docker_free_gb: Any) -> None:
    """Keep free space SwarmAI measured on the machine itself (an update's or a restart's
    check, hive/ssh_provisioner) as its last health look: a disk under MIN_FREE_GB is then
    ``disk_full`` at once. Nothing else of the last look is kept but what took the disk and
    what its sign-in check found."""
    def num(v: Any) -> Optional[int]:
        return int(v) if isinstance(v, str) and v.isdigit() else (v if isinstance(v, int) and not isinstance(v, bool) else None)
    lid = str(location_id)
    old = (_HEALTH.get(lid) or (0.0, {}))[1]
    got: dict[str, Any] = {"home_free_gb": num(home_free_gb), "docker_free_gb": num(docker_free_gb), "state": None,
                           "restarting": False, "restarts": None, "uptime_s": None, "deaths": None}
    if isinstance(old.get("usage"), dict):
        got["usage"] = old["usage"]
    # what the last look's sign-in check found, with its own time: a restart's measurement
    # says nothing of it
    now = _now()
    _keep_signin(_HEALTH.get(lid), got, now)
    _HEALTH[lid] = (now, got)


def cert_fix(cfg: dict[str, Any], lang: str = "en") -> str:
    """What renews the machine's SSH certificate, in words (no final stop): this computer's
    sign-in, which SwarmAI renews it from (hive/ssh_provisioner.mint_due), when the internal
    toolkit says how for its host; else the person's command on the machine
    (``cert_renew_hint``). Fixed words and the person's own settings only."""
    from core import hive_idle
    from hive import ssh_provisioner as sp
    hint = str(cfg.get("cert_renew_hint") or "").strip()
    machine = _w(lang, "on_machine_hint", hint=hint) if hint else _w(lang, "on_machine")
    if sp.mint_declared(str(cfg.get("ssh_host") or "")) is None:
        return machine
    login = str(cfg.get("login_renew_hint") or "").strip()
    host = _w(lang, "host_fix_hint", hint=login) if login else _w(lang, "host_fix")
    m = int((sp.MINT_EVERY_S + hive_idle.CHECK_EVERY_S) // 60)
    return _w(lang, "mint_fix", host=host, m=m, machine=machine)


def missing_fix(cfg: dict[str, Any], lang: str = "en") -> str:
    """What puts an SSH certificate file on a machine that has none, in words (no final stop):
    the person's renew command on the machine (``cert_renew_hint``), else running their SSH
    sign-in there so that it writes a file. A machine the toolkit's renewal applies to gets
    its first certificate from this computer's sign-in at the next round
    (hive/ssh_provisioner.mint_due), so for it these words are what to do only when that
    renewal fails. Fixed words and the person's own settings only."""
    hint = str(cfg.get("cert_renew_hint") or "").strip()
    return _w(lang, "missing_fix_hint", hint=hint) if hint else _w(lang, "missing_fix")


def refusal_words(reason: str, cfg: dict[str, Any], lang: str = "en") -> str:
    """Why a machine with a certificate *reason* took no task, with the fix (no final stop),
    for the dispatch refusal (``skipped_words``, ``open_run``); '' for any other reason. Fixed
    words and the person's own settings only."""
    if reason == CERT_MISSING:
        return _w(lang, "refuse_missing", fix=missing_fix(cfg, lang))
    if reason == CERT_EXPIRED:
        return _w(lang, "refuse_expired", fix=cert_fix(cfg, lang))
    if reason == CERT_UNREADABLE:
        hint = str(cfg.get("cert_renew_hint") or "").strip()
        return _w(lang, "refuse_unreadable",
                  fix=_w(lang, "on_machine_hint", hint=hint) if hint else _w(lang, "on_machine"))
    return ""


async def skipped_words(skipped: Any) -> tuple[tuple[str, str], ...]:
    """Placement's ``skipped`` (name, reason) with the words and fix of an SSH machine's
    certificate reason added to its reason (``refusal_words``), so a refused dispatch says why
    and what fixes it; every other entry as it is. Never raises: unreadable machines leave the
    reasons as they are."""
    pairs = tuple(tuple(x) for x in skipped)
    if not any(why in (CERT_MISSING, CERT_EXPIRED, CERT_UNREADABLE) for _, why in pairs):
        return pairs
    try:
        rows = {str(r.get("name")): r for r in await _rows()}
    except Exception as e:  # noqa: BLE001 — the codes alone still say why
        logger.info("carriers.ssh: machines unreadable for the refusal (%s)", type(e).__name__)
        return pairs
    out = []
    for name, why in pairs:
        r = rows.get(name)
        words = ""
        if r is not None:
            try:
                words = refusal_words(why, config(r))
            except ValueError:
                words = refusal_words(why, {})
        out.append((name, f"{why} ({words})" if words else why))
    return tuple(out)


def signin_fix(cfg: dict[str, Any], lang: str = "en") -> str:
    """What renews the sign-in the toolkit's check tests on the machine, in words (no final
    stop): signing in again on the machine, where the check runs; when the person set the
    command that renews this computer's own sign-in (``login_renew_hint``), it is named too,
    for a sign-in there that comes from this computer's. Fixed words and the person's own
    settings only: the product never names the sign-in."""
    login = str(cfg.get("login_renew_hint") or "").strip()
    return _w(lang, "signin_fix_hint", hint=login) if login else _w(lang, "signin_fix")


def attention_words(location_id: str, name: str, reason: str, cfg: dict[str, Any],
                    host_cert_ended: bool = False, lang: str = "en") -> tuple[str, str]:
    """(title, what to do) of a machine blocked for BLOCKED_AFTER_S, for its Needs You item
    (core/attention_authority: the card in the app's language, its message in English).
    *host_cert_ended*: ssh refused this computer's login and this computer's own SSH
    certificate has ended, so what to renew is here, not on the machine. *lang*: ``"zh"``
    for Chinese, else English.
    Fixed words, numbers and the person's own settings only, never text read from the machine
    (ssh's error, a failed start's output): the item's message goes into a chat as the
    person's, and a task on the machine can write what ssh prints there."""
    from hive import ssh_provisioner as sp
    lid = str(location_id)
    hint = str(cfg.get("cert_renew_hint") or "").strip()
    on_machine = _w(lang, "on_machine_hint", hint=hint) if hint else _w(lang, "on_machine")
    if reason == UNREACHABLE and no_answer(lid) == HIVE_SILENT:
        note = (sp.last_restart(lid) or (0.0, ""))[1]
        did_key = {sp.LIMIT: "did_limit", sp.STOPPED_BY_PERSON: "did_stopped_by_person",
                   sp.LOW_DISK: "did_low_disk", sp.MISSING: "did_missing", sp.LEAVE: "did_leave",
                   sp.RUNNING: "did_running", sp.RESTARTED: "did_restarted",
                   sp.FAILED: "did_failed"}.get(note)
        did = _w(lang, did_key, n=sp.RESTARTS_PER_HOUR, gb=sp.MIN_FREE_GB) if did_key else ""
        return (_w(lang, "silent_title", name=name),
                _w(lang, "sentence_sep").join(
                    x for x in (_w(lang, "silent_lead"), did, _w(lang, "silent_log")) if x))
    if reason == UNREACHABLE and host_cert_ended:
        login = str(cfg.get("login_renew_hint") or "").strip()
        fix = _w(lang, "host_fix_hint", hint=login) if login else _w(lang, "host_fix")
        return (_w(lang, "host_cert_title", name=name), _w(lang, "host_cert_detail", name=name, fix=fix))
    if reason == UNREACHABLE:
        return _w(lang, "unreachable_title", name=name), _w(lang, "unreachable_detail")
    if reason == DISK_FULL:
        return _w(lang, "disk_title", name=name), _w(lang, "no_task", why=health_words(lid, lang))
    if reason == CRASH_LOOP:
        return _w(lang, "crash_title", name=name), _w(lang, "no_task", why=health_words(lid, lang))
    if reason == PID_EXHAUSTION:
        return _w(lang, "pids_title", name=name), _w(lang, "no_task", why=health_words(lid, lang))
    if reason == CERT_EXPIRED:
        return _w(lang, "cert_title", name=name), _w(lang, "cert_detail", fix=cert_fix(cfg, lang))
    if reason == CERT_UNREADABLE:
        return _w(lang, "unreadable_title", name=name), _w(lang, "unreadable_detail", fix=on_machine)
    if reason == SIGNIN_EXPIRED:
        return _w(lang, "signin_title", name=name), _w(lang, "signin_detail", fix=signin_fix(cfg, lang))
    if reason == CERT_MISSING:
        return _w(lang, "missing_title", name=name), _w(lang, "missing_detail", fix=missing_fix(cfg, lang))
    if reason == OUT_OF_DATE:
        return _w(lang, "old_title", name=name), _w(lang, "old_detail")
    return _w(lang, "other_title", name=name), _w(lang, "other_detail", reason=reason)


def _restarts(h: dict[str, Any]) -> int:
    """How often the Hive died lately (``deaths``), or its container's restart count when the
    event log was not read."""
    d = h.get("deaths")
    return d if isinstance(d, int) else int(h.get("restarts") or 0)


def look_soon(location_id: str, name: str, host: str, answered: bool) -> None:
    """Look at the machine's health in the background (at most one look at a time), unless
    its last look is younger than HEALTH_FRESH_S (its Hive *answered* and nothing was wrong,
    its sign-in included) or HEALTH_RETRY_S. A look that fails keeps the last one, which ages out."""
    lid = str(location_id)
    last = _HEALTH.get(lid)
    # the look's own findings decide (a process table heading for exhaustion is read with
    # every probe, not by this look)
    # (a lapsed sign-in too: the machine takes private tasks again within HEALTH_RETRY_S of
    # the person renewing it)
    every = HEALTH_FRESH_S if answered and _look_reason(lid) is None and signin_reason(lid) is None \
        else HEALTH_RETRY_S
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
        now = _now()
        lapsed_before = signin_reason(lid, now) is not None
        if "signin_ok" in got:                 # the check answered now
            got["signin_at"] = now
        _keep_signin(_HEALTH.get(lid), got, now, checked=got.get("signin_checked") is True)
        _HEALTH[lid] = (now, got)
        why = health_reason(lid)
        if why == DISK_FULL:
            reclaim_soon(lid, name)
        if why is not None:
            logger.warning("carriers.ssh: SSH machine %s takes no task: %s", name, health_words(lid))
        elif signin_reason(lid, now) is not None:
            # said once when it begins: a lapsed sign-in can last for days, looked at every minute
            (logger.debug if lapsed_before else logger.warning)(
                "carriers.ssh: SSH machine %s takes no private or named task: its sign-in check failed", name)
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
