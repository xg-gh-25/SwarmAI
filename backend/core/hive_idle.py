"""Stop a Hive nobody uses, and start it again for the next task (Host side).

A Hive bills by the hour whether or not anything runs on it; most of a Hive's hours were
idle. The Host stops a running Hive once it has been idle for its idle time, and a dispatch
to a stopped Hive starts it first (``wake``, called from core/swarm_out), so no person is
needed to bring it back.

**Its idle time** is the Hive's own when it has one (``hive_instances.idle_stop_minutes``,
set per Hive in Swarm Out › settings, routers/hive ``set_idle_stop``): 0 is always on (the
Host never stops it), N > 0 stops it after N idle minutes. A row with none (NULL, every
Hive until someone sets it) follows the default, ``hive_idle_stop_minutes`` (app config,
default 120; 0 turns it off). Always on only means the Host never stops it: nothing here
starts a Hive a person stopped.

**Idle** means, at one look, every one of these, each read (one that cannot be read
counts as busy: stopping wrongly ends work, keeping wrongly costs one more period):

- no open run of this Host on it (``swarm_out.open_runs_by_hive(strict=True)``: a run
  waiting on the person holds its Hive too);
- no session on it streaming, waiting for input, busy with another activity, or with
  background work still going (its streaming-state probe, ``swarm_out._session_states``);
- no run of it still waiting for its lessons (a run whose settle names ``lessons`` in
  ``why_not``, from the runs snapshot): a stopped Hive's lessons are no longer pulled
  (core/swarm_out_settle), and they come back hours after a run ends;
- no dispatch to it in flight (``swarm_out.dispatch_in_flight``): a dispatch has no row
  or open run until its session starts.

The idle time runs from the latest real activity: the last look that found it busy, its
row's ``active_at`` (when it last came up: provisioned or started, hive/provisioner) and
this Host's own start, so a Hive stopped and started between two looks, or a Host that just
restarted, never counts hours it did not see. Never from ``updated_at``: every update
attempt writes it (the claim, then the failure's own end), and an update that keeps
failing is tried again at least hourly, so a clock read from it never reached an idle time
over an hour and the Hive billed around the clock (release review 2026-11-25 H1). Nor from
a finished update: it is the Host's upkeep, not use, and an update that ends with the Hive
still on another build is tried again; the next dispatch to a Hive stopped right after one
wakes it. Then the Hive is claimed (``claim_stop``) and stopped in the background; when a
dispatch began between the last look and the claim, the claim is given back.

**A Hive follows the Host's build** (``settings.app_version`` and the build identity,
core/build_identity: never the latest release), so no person has to press Update. A Hive is
behind when its row's ``version`` differs (a row with none differs), or, at the same version,
when the build its admission state reports is not the Host's (one that answers without a
build is behind; one whose admission state cannot be read is judged by the version alone; a
Host with no build identity compares versions only). Two moments update it: the idle loop,
for a running Hive idle at one look (the same checks as above) that is behind: it is claimed
(``claim_update``) and updated in the background, and not stopped in that round; and
``wake``, for a Hive it just started, before the dispatch is let through (within
WAKE_LIMIT_S; an update that raises or leaves the Hive not running fails the wake; one
another update holds is waited for). The idle loop updates even with the idle stop off (by
default, or for a Hive set always on), and gives the claim back when a dispatch began while
it was made. A Hive is tried again whenever it is still behind, after a backoff
(``swarm_out_settle``'s: RETRY_FIRST_S doubling up to RETRY_MAX_S, counted per Hive and
target): a refused claim or a failed update (``update`` records why on the row and ends it
'running') waits for it, and so does an update that ended with the Hive still on another
build. When no package of the Host's build is published, the update has the Host make it
(hive/host_artifacts, from the checkout its build comes from); a Host that cannot (no
checkout, Windows, no bash, a failed build) says why once, on the Hive's row, and a Hive
at its version is then not tried again for that build (``follows``: the one rule the SSH
carrier's follow uses too, core/carriers/ssh).

- ``idle_after_s(value)``    — the default as seconds, or None (off).
- ``own_minutes(value)``     — a row's own value as the loop reads it (None: the default).
- ``own_idle_after_s(own, default_s)`` — one Hive's idle time: its own value, else the default.
- ``busy_reasons(...)``      — why a Hive is not idle now ([] = idle).
- ``follows(hive, version, host_build, reported)`` — whether a follow brings this Hive to
  the Host's build now (behind, and the Host can make what it needs).
- ``check_once(now)``        — one look at every running Hive: updates the idle ones behind
  the Host's build, restarts the idle ones heading for PID exhaustion (core/hive_pids, at
  most hive_pids.RECYCLES a day each), stops the others idle long enough; returns the names
  stopped.
- ``run_loop()``             — ``check_once`` every CHECK_EVERY_S (main.py, host only).
- ``wake(hive_id)``          — bring a stopped (or stopping) Hive up at the Host's build;
  one start per Hive.
- ``wake_pending(hive_id)``  — whether one is under way (a dispatch then joins it).
"""
from __future__ import annotations

import asyncio
import calendar
import logging
import time
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

SETTING = "hive_idle_stop_minutes"
DEFAULT_IDLE_MINUTES = 120
CHECK_EVERY_S = 300
#: a session activity that is not work (core/swarm_out.run_state reads it the same way)
_RESTING = (None, "idle")

#: when this Host started looking (run_loop); idle time is never counted from before it
_HOST_UP_AT: dict[str, float] = {"at": time.time()}
#: hive id -> the last look (wall clock) that found it busy; kept while the Hive is away from
#: 'running' (updating, stopped), dropped when the idle stop claims it
_LAST_BUSY: dict[str, float] = {}
#: stops started by the loop (a reference keeps each alive until it ends)
_STOPS: set = set()
#: updates started by the loop or a wake (kept alive the same way)
_UPDATES: set = set()
#: hive id -> {target, tries, next_at} of its automatic updates: tried again, whenever it is
#: still behind, once ``next_at`` (wall clock) has passed
_TRIES: dict[str, dict[str, Any]] = {}
#: what ``_reported_build`` answers for a Hive whose admission state could not be read
_UNREAD = (False, None)


def _clock() -> float:
    return time.time()


def idle_after_s(value: Any = ...) -> Optional[float]:
    """The idle time in seconds: the setting's minutes, DEFAULT_IDLE_MINUTES when it is
    missing or not a number, None when it is 0 or false (off). ``...``: read it."""
    if value is ...:
        try:
            from core.app_config_manager import AppConfigManager
            value = AppConfigManager.instance().get(SETTING, None)
        except Exception as e:  # noqa: BLE001 — an unreadable config never turns this off
            logger.warning("hive_idle: reading %s failed (%s)", SETTING, type(e).__name__)
            value = None
    if value is None:
        return DEFAULT_IDLE_MINUTES * 60.0
    if value is False or (isinstance(value, (int, float)) and not isinstance(value, bool) and value == 0):
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
        return float(value) * 60.0
    logger.warning("hive_idle: %s=%r is not a number of minutes; using %d", SETTING, value,
                   DEFAULT_IDLE_MINUTES)
    return DEFAULT_IDLE_MINUTES * 60.0


def own_minutes(value: Any) -> Optional[int]:
    """A row's own ``idle_stop_minutes`` when it is a whole number >= 0 (0 = always on),
    else None: NULL, or a value no route writes (a fraction, a negative number, text),
    which follows the default. The one reading of the column: the idle loop and the Hive
    list (routers/hive) both go through it."""
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def own_idle_after_s(own: Any, default_s: Optional[float]) -> Optional[float]:
    """One Hive's idle time in seconds from its own ``idle_stop_minutes``: None when it is
    0 (always on), its minutes when it is a positive whole number, *default_s* (the
    default, ``idle_after_s()``) when it is NULL or anything else (``own_minutes``: a bad
    value never turns stopping off)."""
    minutes = own_minutes(own)
    if minutes is None:
        if own is not None:
            logger.warning("hive_idle: idle_stop_minutes=%r is not a whole number of minutes; "
                           "using the default", own)
        return default_s
    return None if minutes == 0 else float(minutes) * 60.0


def busy_reasons(open_runs: Optional[int], sessions: Optional[dict[str, dict[str, Any]]],
                 lessons_waiting: Optional[int], in_flight: bool) -> list[str]:
    """Why a Hive is not idle now; [] when it is. None for a count or the sessions:
    it could not be read (busy, see the module doc)."""
    out: list[str] = []
    if open_runs is None:
        out.append("open runs unknown")
    elif open_runs > 0:
        out.append(f"{open_runs} open run(s)")
    if sessions is None:
        out.append("sessions unknown")
    else:
        for sid, e in sessions.items():
            if e.get("streaming") or e.get("waiting_input") or e.get("background_work") \
                    or e.get("activity") not in _RESTING:
                out.append(f"session {sid} active")
                break
    if lessons_waiting is None:
        out.append("lessons unknown")
    elif lessons_waiting > 0:
        out.append(f"{lessons_waiting} run(s) waiting for lessons")
    if in_flight:
        out.append("dispatch in flight")
    return out


def _db_time(value: Any) -> float:
    """A row's ``active_at`` (SQLite datetime('now'), UTC) as epoch seconds; 0 when absent."""
    try:
        return float(calendar.timegm(time.strptime(str(value), "%Y-%m-%d %H:%M:%S")))
    except (ValueError, OverflowError):
        return 0.0


def _lessons_by_hive() -> Optional[dict[str, int]]:
    """Hive id -> the runs still waiting for their lessons, from the runs snapshot; None
    when there is a dispatch log but no snapshot yet (unknown)."""
    from core import swarm_out
    snap = swarm_out.snapshot()
    if snap is None:
        return {} if not swarm_out._log_path().exists() else None
    out: dict[str, int] = {}
    for r in snap.get("runs") or []:
        if not isinstance(r, dict):
            continue
        settle = r.get("settle") if isinstance(r.get("settle"), dict) else {}
        if "lessons" in (settle.get("why_not") or []):
            out[str(r.get("hive_id"))] = out.get(str(r.get("hive_id")), 0) + 1
    return out


async def _running_hives() -> list[dict[str, Any]]:
    """The running EC2 Hives: only they are stopped or updated here through the EC2
    provisioner (another carrier's row also says ``running``, core/carriers/ec2.ec2_only)."""
    import aiosqlite
    from core import swarm_out
    from core.carriers.ec2 import ec2_only
    async with aiosqlite.connect(swarm_out._db_path()) as conn:
        await conn.execute("PRAGMA busy_timeout = 3000")
        only = await ec2_only(conn)
        cur = await conn.execute(
            "SELECT id, name, active_at, version, idle_stop_minutes FROM hive_instances "
            f"WHERE status = 'running' AND {only}")
        return [{"id": r[0], "name": r[1], "active_at": r[2], "version": r[3],
                 "idle_stop_minutes": r[4]}
                for r in await cur.fetchall()]


async def _sessions(hive_id: str) -> Optional[dict[str, dict[str, Any]]]:
    from core.carriers import registry
    from core.carriers.base import EC2
    try:
        return await registry.carrier(EC2).location(hive_id).sessions()
    except Exception as e:  # noqa: BLE001 — unreachable, not answering: unknown (busy)
        logger.info("hive_idle: session probe of %s failed (%s)", hive_id, type(e).__name__)
        return None


def _provisioner():
    from database import db
    from hive.provisioner import HiveProvisioner
    return HiveProvisioner(Path(db.db_path))


async def _claim(prov, hive: dict[str, Any]) -> bool:
    """Claim the Hive for its idle stop; False (nothing claimed) when a dispatch to it is
    in flight, or began while the claim was being made, or the Hive is no longer running."""
    from core import swarm_out
    if swarm_out.dispatch_in_flight(hive["id"], hive["name"]):
        return False
    try:
        await prov.claim_stop(hive["id"])
    except RuntimeError:
        return False                      # stopped, updating or restarting meanwhile
    if swarm_out.dispatch_in_flight(hive["id"], hive["name"]):
        await prov.release_stop_claim(hive["id"])
        return False
    return True


async def _stop(prov, hive_id: str, name: str) -> None:
    try:
        await prov.stop(hive_id, claimed=True)
    except Exception as e:  # noqa: BLE001 — stop recorded it (error + why; AWS not reached: still running)
        logger.warning("hive_idle: stopping %s failed (%s)", name, type(e).__name__)


# ── follow the Host's version ────────────────────────────────────────────────

def _host_version() -> Optional[str]:
    """The Host's own version, or None when it has none a Hive could be updated to: not a
    release version, or config's "0.0.0-dev" for a missing VERSION file."""
    from config import settings
    from hive.provisioner import VERSION_RE
    version = str(settings.app_version).removeprefix("v")
    if len(version) > 32 or not VERSION_RE.fullmatch(version) or version.startswith("0.0.0"):
        return None
    return version


def _behind(hive: dict[str, Any], version: str, host_build: Optional[str] = None,
            reported: tuple[bool, Optional[str]] = _UNREAD) -> bool:
    """True when the row's version differs from *version* (a NULL or empty one differs), or,
    when the Host knows its build (*host_build*), the Hive answered (*reported*: whether its
    admission state was read, and the build id it gave) with another build or with none.
    A row read without its version column has nothing to compare and is left as it is."""
    if "version" not in hive:
        return False
    if str(hive.get("version") or "").removeprefix("v") != version:
        return True
    answered, build = reported
    return host_build is not None and answered and build != host_build


def follows(hive: dict[str, Any], version: str, host_build: Optional[str] = None,
            reported: tuple[bool, Optional[str]] = _UNREAD) -> bool:
    """The one rule every carrier's follow (the EC2 idle loop and wake, the SSH carrier's
    ``follow_host``) judges a Hive by: True when it is behind the Host (``_behind``: version,
    and the build it reports) and an update can bring it there. A Hive already at the Host's
    version on another build is not, once this Host found it cannot make its build's package
    (hive/host_artifacts.package_reason): the update that met that said why on its row, and
    trying it again would send nothing."""
    if not _behind(hive, version, host_build, reported):
        return False
    if host_build is not None and str(hive.get("version") or "").removeprefix("v") == version:
        from hive import host_artifacts
        if host_artifacts.package_reason(version, host_build):
            return False
    return True


async def _reported_build(hive_id: str) -> tuple[bool, Optional[str]]:
    """(answered, build id) of a running Hive's admission state (``swarm_out._admission``):
    ``_UNREAD`` when it did not answer properly, ``(True, None)`` when it answered without a
    build (a Hive older than build identities)."""
    from core import swarm_out
    try:
        probe = await swarm_out._admission(hive_id)
    except Exception as e:  # noqa: BLE001 — not read: the version alone decides this look
        logger.info("hive_idle: admission probe of %s failed (%s)", hive_id, type(e).__name__)
        return _UNREAD
    if probe is None:
        return _UNREAD
    return True, probe.get("build_id")


async def _host_build() -> Optional[str]:
    from core import build_identity
    return await asyncio.to_thread(build_identity.current_id)


def _to_try(hive: dict[str, Any], host_build: Optional[str] = None,
            reported: tuple[bool, Optional[str]] = _UNREAD, now: Optional[float] = None) -> Optional[str]:
    """The Host's version when this Hive is behind the Host and can follow it (``follows``) and its backoff
    for this target has passed (the try is counted now, and the next wait doubles), else
    None. A Hive no longer behind starts its count again; one whose admission state was not
    read keeps it (it is not judged, not caught up)."""
    version = _host_version()
    if version is None or not follows(hive, version, host_build, reported):
        if version is None or reported[0] or host_build is None \
                or str(hive.get("version") or "").removeprefix("v") != version:
            _TRIES.pop(str(hive.get("id")), None)   # caught up (a Hive not read is not judged)
        return None
    from core.swarm_out_settle import RETRY_FIRST_S, RETRY_MAX_S
    now = _clock() if now is None else now
    target = f"{version}+{host_build or ''}"
    last = _TRIES.get(hive["id"])
    if last is not None and last["target"] == target and now < last["next_at"]:
        return None
    tries = last["tries"] + 1 if last is not None and last["target"] == target else 1
    _TRIES[hive["id"]] = {"target": target, "tries": tries,
                          "next_at": now + min(RETRY_MAX_S, RETRY_FIRST_S * 2 ** (tries - 1)),
                          "before": None if last is None else {k: last[k] for k in ("target", "tries", "next_at")}}
    return version


def _untry(hive_id: str) -> None:
    """Take back the try ``_to_try`` just counted (nothing ran under it)."""
    entry = _TRIES.pop(hive_id, None)
    if entry is not None and entry.get("before") is not None:
        _TRIES[hive_id] = entry["before"]


async def _update(prov, hive_id: str, name: str, version: str) -> None:
    try:
        await prov.update(hive_id, version, claimed=True)
    except Exception as e:  # noqa: BLE001 — update recorded why on the Hive (error_message)
        logger.warning("hive_idle: updating %s to v%s failed (%s)", name, version, type(e).__name__)


def _keep(coro, name: str) -> asyncio.Task:
    task = asyncio.ensure_future(coro)
    task.set_name(name)
    _UPDATES.add(task)
    task.add_done_callback(_done)
    return task


def _done(task: asyncio.Task) -> None:
    _UPDATES.discard(task)
    if not task.cancelled():
        task.exception()                  # read here when the wake stopped waiting for it


async def _release_update_claim(hive_id: str) -> None:
    """Give back an update claim nothing ran under ('updating' → 'running'); one the store
    did not take is written by the next round (hive/claims.end_failed)."""
    import aiosqlite
    from core import swarm_out
    from hive import claims
    try:
        async with aiosqlite.connect(swarm_out._db_path()) as conn:
            await conn.execute("PRAGMA busy_timeout = 3000")
            await conn.execute(
                "UPDATE hive_instances SET status = 'running', updated_at = datetime('now') "
                "WHERE id = ? AND status = 'updating'", (hive_id,))
            await conn.commit()
    except Exception:
        claims.end_failed(hive_id, {"status": "running"})
        raise
    claims.written(hive_id, {"status": "running"})


async def _follow_host(prov, hive: dict[str, Any], now: Optional[float] = None) -> bool:
    """Start the update of an idle running Hive behind the Host's build. True when an
    update was tried or the Hive was claimed (it is then left alone for this round). A
    dispatch that began while the claim was made keeps the Hive: the claim is given back
    and the try is not counted."""
    from core import swarm_out
    host_build = await _host_build()
    reported = await _reported_build(hive["id"]) if host_build is not None else _UNREAD
    version = _to_try(hive, host_build, reported, now)
    if version is None:
        return False
    try:
        await prov.claim_update(hive["id"])
    except RuntimeError:
        logger.info("hive_idle: %s left 'running' before its update to v%s", hive["name"], version)
        return True
    except Exception as e:  # noqa: BLE001 — the store did not answer: not a try, next round
        _untry(hive["id"])
        logger.warning("hive_idle: claiming %s for its update failed (%s)", hive["name"],
                       type(e).__name__)
        return True
    if swarm_out.dispatch_in_flight(hive["id"], hive["name"]):
        _untry(hive["id"])
        await _release_update_claim(hive["id"])
        return True
    logger.info("hive_idle: Hive %s is at v%s (build %s): updating it to the Host's v%s (build %s)",
                hive["name"], str(hive.get("version") or "?").removeprefix("v"),
                reported[1] or "?", version, host_build or "?")
    _keep(_update(prov, hive["id"], hive["name"], version), f"hive-auto-update-{hive['id'][:8]}")
    return True


async def _follow_other_carriers() -> list[str]:
    """Every carrier that updates its own idle locations (``follow_host``: an SSH machine,
    design docs/design/2026-11-24-swarm-out-ssh-machine.md §5.4) gets its look. Names of the
    locations whose update it started. A carrier that fails is logged and the others go on."""
    from core.carriers import registry
    from core.carriers.base import FOLLOW_HOST
    started: list[str] = []
    for car in registry.with_duty(FOLLOW_HOST):
        try:
            started.extend(await car.follow_host())
        except Exception as e:  # noqa: BLE001 — tried again next round
            logger.warning("hive_idle: the %s carrier's update check failed (%s)", car.kind, type(e).__name__)
    return started


async def _renew_ssh_identities() -> list[str]:
    """Every running SSH machine whose own certificate is due gets a new one
    (hive/ssh_provisioner.renew_due; design 2026-11-24-ssh-machine-roles-anywhere §4.4): its own
    pass, so it runs whatever the versions and the Host's build (``follow_host`` returns early
    when no machine is behind or the Host is a development build). Never raises."""
    try:
        from hive import ssh_provisioner
        return await ssh_provisioner.renew_due()
    except Exception as e:  # noqa: BLE001 — tried again next round
        logger.warning("hive_idle: the SSH identity renewal check failed (%s)", type(e).__name__)
        return []


async def _mint_ssh_certificates() -> list[str]:
    """Every running SSH machine whose own SSH certificate ends within the hour, when the
    internal toolkit says how, has it renewed from this computer's sign-in
    (hive/ssh_provisioner.mint_due), after the probes that read its end. Never raises."""
    try:
        from hive import ssh_provisioner
        return await ssh_provisioner.mint_due()
    except Exception as e:  # noqa: BLE001 — tried again next round
        logger.warning("hive_idle: the SSH certificate renewal check failed (%s)", type(e).__name__)
        return []


async def _release_interrupted_claims() -> int:
    """First in a round, the claims no work runs under any more are ended (hive/claims): the
    daemon start's release of the claims a stopped SwarmAI left (an update, a restart or a
    delete it was in the middle of), once more only while it has not succeeded, and each end
    of this process's own claims whose write the store did not take. Every look below skips a
    machine that is not running (no probe, no SSH certificate renewal, no task). A claim of
    this process whose work is still on is never ended here, however long it takes. How many
    rows changed. Never raises."""
    from database import db
    from hive import claims
    n = 0
    try:
        n += await claims.release_if_pending(Path(db.db_path))
    except Exception as e:  # noqa: BLE001 — tried again next round
        logger.warning("hive_idle: releasing interrupted Hive claims failed (%s)", type(e).__name__)
    return n + await claims.write_failed_ends(Path(db.db_path))


async def _look_at_ssh_machines() -> list[str]:
    """Every running SSH machine is probed (core/carriers/ssh.probe_all: what it is now, read by
    ``swarm_out.hives``, the dispatch hint, ``private_reach`` and Needs You), whether or not it
    needs an update; one whose Hive does not answer behind a tunnel that is up gets
    ``ssh_provisioner.restart`` in the background, which starts it again only when it stopped by
    itself and has room (design 2026-12-14-persistent-ssh-machine-hive §3 C, F). The ids whose
    restart started. Never raises."""
    try:
        from core.carriers import ssh
        from hive import ssh_provisioner
        return [mid for mid in await ssh.probe_all() if ssh_provisioner.restart_soon(mid)]
    except Exception as e:  # noqa: BLE001 — tried again next round
        logger.warning("hive_idle: the SSH machine look failed (%s)", type(e).__name__)
        return []


async def _recycle_degraded(now: Optional[float] = None) -> list[str]:
    """Restart each running Hive whose process table is heading for PID exhaustion
    (core/hive_pids ``reason``) once it is idle (``busy_reasons`` empty: no open run, no active
    session, no lessons to pull, no dispatch in flight), at most hive_pids.RECYCLES times in
    RECYCLE_WINDOW_S per Hive (``may_recycle``; counted before it starts). An SSH machine's
    container is restarted in place (hive/ssh_provisioner ``restart_container``; one behind the
    Host's build was already given to its update by ``_follow_other_carriers`` this round, which
    puts a new container in place); an EC2 Hive is stopped and started (the provisioner's
    ``restart``, as the owner's restart route does). Each is claimed first, and the claim given
    back when a dispatch began meanwhile. An EC2 Hive's reading is this round's own probe of it
    (an SSH machine was probed by ``_look_at_ssh_machines``). Names of the Hives whose restart
    started; the work is Swarm's, never an item for the person. Never raises."""
    from core import hive_pids, swarm_out
    from core.carriers import ssh
    try:
        rows = [{"id": str(h["id"]), "name": str(h["name"]), "carrier": "ec2"} for h in await _running_hives()]
        rows += [{"id": str(r["id"]), "name": str(r["name"]), "carrier": "ssh"} for r in await ssh._rows()
                 if r.get("status") == "running"]
        await asyncio.gather(*(swarm_out._admission(r["id"]) for r in rows if r["carrier"] == "ec2"),
                             return_exceptions=True)
        now = time.time() if now is None else now
        degraded = [r for r in rows if hive_pids.reason(r["id"], now) is not None]
        if not degraded:
            return []
        waiting = [r for r in degraded if hive_pids.may_recycle(r["id"], now)]
        for r in degraded:
            if r not in waiting:
                logger.info("hive_idle: Hive %s is heading for PID exhaustion and was restarted %d times "
                            "in the last day: restarted again once the oldest leaves that day",
                            r["name"], hive_pids.recycles(r["id"], now))
        if not waiting:
            return []
        open_runs = await asyncio.to_thread(swarm_out.open_runs_by_hive, True)
        lessons = await asyncio.to_thread(_lessons_by_hive)
    except Exception as e:  # noqa: BLE001 — tried again next round
        logger.warning("hive_idle: the PID exhaustion check failed (%s)", type(e).__name__)
        return []
    started: list[str] = []
    prov = None
    for r in waiting:
        hid, name = r["id"], r["name"]
        try:
            if r["carrier"] == "ssh":
                sessions = await ssh.SshLocation(hid, name).sessions()
            else:
                sessions = await _sessions(hid)
        except Exception as e:  # noqa: BLE001 — unknown: busy
            logger.info("hive_idle: sessions of %s not read (%s): counted busy", name, type(e).__name__)
            sessions = None
        reasons = busy_reasons(None if open_runs is None else open_runs.get(name, 0), sessions,
                               None if lessons is None else lessons.get(hid, 0),
                               swarm_out.dispatch_in_flight(hid, name))
        if reasons:
            logger.info("hive_idle: Hive %s is heading for PID exhaustion; restarted once idle (%s)",
                        name, "; ".join(reasons))
            continue
        try:
            if r["carrier"] == "ssh":
                from hive import ssh_provisioner
                await ssh_provisioner.claim_restart(hid)
                if swarm_out.dispatch_in_flight(hid, name):     # began while the claim was made
                    await ssh_provisioner.release_restart_claim(hid)
                    continue
                hive_pids.count_recycle(hid, now)
                _keep(ssh_provisioner.restart_container(hid, claimed=True), f"hive-pids-restart-{hid[:8]}")
            else:
                prov = prov or _provisioner()
                await prov.claim_stop(hid)
                if swarm_out.dispatch_in_flight(hid, name):
                    await prov.release_stop_claim(hid)
                    continue
                hive_pids.count_recycle(hid, now)
                _keep(_restart_counted(prov, hid, now), f"hive-pids-restart-{hid[:8]}")
        except RuntimeError:                     # left 'running' meanwhile (an update, a stop)
            continue
        except Exception as e:  # noqa: BLE001 — not started: tried again next round
            logger.warning("hive_idle: restarting %s for its PIDs did not start (%s)", name, type(e).__name__)
            continue
        logger.warning("hive_idle: Hive %s is heading for PID exhaustion and holds no task: restarting it",
                       name)
        started.append(name)
    return started


async def _restart_counted(prov, hive_id: str, at: float) -> None:
    """The restart counted at *at*; one that never reached AWS restarted nothing and is not
    counted (else a lapsed sign-in would use up the day's restarts)."""
    from core import hive_pids
    if await prov.restart(hive_id) is False:
        hive_pids.uncount_recycle(hive_id, at)


async def check_once(now: Optional[float] = None) -> list[str]:
    """One look at every running Hive: update each idle one behind the Host's build,
    stop each other one idle for its idle time (its own, else the default; never one set
    always on). Returns the names of the Hives whose stop
    it started. Both are duties of the EC2 carrier (its Hives are EC2 instances this Host
    manages); without that carrier nothing more is looked at (design
    2026-11-20-swarm-out-multi-carrier §4.5). First, a carrier that updates its own
    locations (``follow_host``) gets its look (``_follow_other_carriers``), and each SSH machine
    whose identity certificate is due is renewed (``_renew_ssh_identities``); before them, every
    running SSH machine is probed (``_look_at_ssh_machines``) and one whose SSH certificate ends
    soon is renewed from this computer's sign-in (``_mint_ssh_certificates``). After the
    follow, each idle Hive heading for PID exhaustion is restarted, a bounded number of times
    (``_recycle_degraded``). Before all of them, the claims no work runs under any more are
    ended (``_release_interrupted_claims``)."""
    from core import swarm_out
    from core.carriers import registry
    from core.carriers.base import EC2, IDLE_STOP
    await _release_interrupted_claims()
    await _look_at_ssh_machines()
    await _mint_ssh_certificates()
    await _follow_other_carriers()
    await _recycle_degraded()
    await _renew_ssh_identities()
    default_s = idle_after_s()             # None: no stop by default, the Hives still follow the Host
    if EC2 not in {c.kind for c in registry.with_duty(IDLE_STOP)}:
        return []
    now = time.time() if now is None else now
    # A Hive missing from this look keeps its last busy look: one 'updating' (an update can
    # span several looks) comes back with its last use still counted, and one stopped and
    # started again counts from its newer ``active_at`` (the start writes it), so no entry
    # needs dropping here; the idle stop's own claim drops it.
    hives = await _running_hives()
    if not hives:
        return []
    open_runs = await asyncio.to_thread(swarm_out.open_runs_by_hive, True)
    lessons = await asyncio.to_thread(_lessons_by_hive)
    probes = await asyncio.gather(*(_sessions(h["id"]) for h in hives))
    prov = None
    stopped: list[str] = []
    for h, sessions in zip(hives, probes):
        reasons = busy_reasons(None if open_runs is None else open_runs.get(str(h["name"]), 0),
                               sessions,
                               None if lessons is None else lessons.get(str(h["id"]), 0),
                               swarm_out.dispatch_in_flight(h["id"], h["name"]))
        if reasons:
            _LAST_BUSY[h["id"]] = now
            continue
        prov = prov or _provisioner()
        idle_s = own_idle_after_s(h.get("idle_stop_minutes"), default_s)
        if await _follow_host(prov, h, now) or idle_s is None:
            continue
        since = max(_LAST_BUSY.get(h["id"], 0.0), _db_time(h.get("active_at")), _HOST_UP_AT["at"])
        if now - since < idle_s:
            continue
        prov = prov or _provisioner()
        if not await _claim(prov, h):
            # a dispatch that began meanwhile is use; a Hive that left 'running' first (an
            # update, a person's stop or restart) is not, and keeps its last real activity
            if swarm_out.dispatch_in_flight(h["id"], h["name"]):
                _LAST_BUSY[h["id"]] = now
            continue
        logger.info("hive_idle: Hive %s idle for %.0f min: stopping it", h["name"], (now - since) / 60)
        _LAST_BUSY.pop(h["id"], None)
        task = asyncio.create_task(_stop(prov, h["id"], h["name"]), name=f"hive-idle-stop-{h['id'][:8]}")
        _STOPS.add(task)
        task.add_done_callback(_STOPS.discard)
        stopped.append(str(h["name"]))
    return stopped


async def run_loop() -> None:
    """``check_once`` every CHECK_EVERY_S. Never raises."""
    _HOST_UP_AT["at"] = time.time()
    while True:
        await asyncio.sleep(CHECK_EVERY_S)
        try:
            await check_once()
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 — tried again next round
            logger.warning("hive_idle: the idle check failed (%s)", type(e).__name__)


# ── start for a dispatch ─────────────────────────────────────────────────────

class WakeError(RuntimeError):
    """The Hive could not be brought up; the message says why and is safe to show."""


#: how often a start in progress (or a stop to wait for) is looked at
WAKE_POLL_S = 5.0
#: a start that is not up by then has failed (EC2 start + the health check: minutes)
WAKE_LIMIT_S = 900.0
#: hive id -> the start in progress: every dispatch to the Hive waits for the same one,
#: and one whose caller stopped waiting still runs to its end (its status is never left
#: at 'starting')
_STARTS: dict[str, asyncio.Task] = {}

#: the statuses a dispatch brings up (core/swarm_out._ensure_running)
WAKES_FROM = ("stopped", "stopping")


async def hive_row(ref: str) -> dict[str, Any]:
    """id, name, status, error_message and version of the Hive with this id or name."""
    import aiosqlite
    from core import swarm_out
    async with aiosqlite.connect(swarm_out._db_path()) as conn:
        await conn.execute("PRAGMA busy_timeout = 3000")
        cur = await conn.execute(
            "SELECT id, name, status, error_message, version FROM hive_instances "
            "WHERE id = ? OR name = ?",
            (ref, ref))
        rows = await cur.fetchall()
    if len(rows) != 1:
        raise WakeError(f"no single Hive named {ref!r}")
    r = rows[0]
    return {"id": r[0], "name": r[1], "status": r[2], "error_message": r[3], "version": r[4]}


async def _update_for_wake(prov, row: dict[str, Any], version: str, end: float) -> None:
    """Update the Hive a wake just brought up to *version*, waiting at most until *end*;
    WakeError when it raises or does not end in time (the update goes on to its own end).
    A refused claim (another update holds it, or it left 'running') returns: the wake goes
    on from the Hive's status."""
    name = row["name"]
    try:
        await prov.claim_update(row["id"])
    except RuntimeError as e:
        logger.info("hive_idle: %s not claimed for its update to v%s (%s)", name, version, e)
        return
    except Exception as e:  # noqa: BLE001 — the store did not answer: not a try
        _untry(row["id"])
        raise WakeError(f"Hive {name} could not be claimed for its update to v{version} "
                        f"({type(e).__name__})") from None
    logger.info("hive_idle: Hive %s is at v%s: updating it to the Host's v%s before the "
                "dispatch", name, str(row.get("version") or "?").removeprefix("v"), version)
    task = _keep(prov.update(row["id"], version, claimed=True), f"hive-wake-update-{row['id'][:8]}")
    done, _ = await asyncio.wait({task}, timeout=max(0.0, end - time.monotonic()))
    if not done:
        raise WakeError(f"Hive {name} did not finish its update to v{version} within "
                        f"{WAKE_LIMIT_S:.0f} s")
    exc = task.exception()
    from hive.provisioner import BuildPackageMissing
    if isinstance(exc, BuildPackageMissing):
        # at the Host's version, another build, and no package of the Host's build: nothing
        # was sent to it, and it takes the task as it would have before (a task it cannot
        # read the walks of is refused when its round opens: swarm_out._require_work_orders)
        logger.info("hive_idle: %s stays on its build for this dispatch (%s)", name, exc)
        return
    if exc is not None:
        try:
            why = (await hive_row(row["id"])).get("error_message")
        except WakeError:
            why = None
        raise WakeError(f"Hive {name}: its update to v{version} failed: "
                        f"{why or f'{type(exc).__name__}: {exc}'[:300]}")


async def _bring_up(hive_id: str) -> None:
    prov = _provisioner()
    end = time.monotonic() + WAKE_LIMIT_S
    while time.monotonic() < end:
        row = await hive_row(hive_id)
        status = row["status"]
        if status == "running":
            host_build = await _host_build()
            reported = await _reported_build(row["id"]) if host_build is not None else _UNREAD
            version = _to_try(row, host_build, reported)
            if version is None:
                return
            await _update_for_wake(prov, row, version, end)
            continue                      # until it is running again
        if status == "stopped":
            try:
                await prov.start(hive_id)
            except Exception as e:  # noqa: BLE001 — start recorded it, or another start holds it
                logger.info("hive_idle: start of %s: %s", row["name"], type(e).__name__)
                from core import aws_account
                if aws_account.unreached(e) and (await hive_row(hive_id))["status"] == "stopped":
                    # the Hive is as it was: asking again in seconds finds the same
                    raise WakeError(f"Hive {row['name']} was not started: "
                                    f"{aws_account.unreached_words(e)}") from None
                await asyncio.sleep(WAKE_POLL_S)
            continue
        if status in ("stopping", "starting", "installing", "updating"):
            await asyncio.sleep(WAKE_POLL_S)
            continue
        why = f": {row['error_message']}" if row.get("error_message") else ""
        raise WakeError(f"Hive {row['name']} is {status}{why}")
    raise WakeError(f"Hive {hive_id} did not come up within {WAKE_LIMIT_S:.0f} s")


def wake_pending(hive_id: str) -> bool:
    """Whether a wake of this Hive is under way. It may update the Hive once it is running
    (``_update_for_wake``), so a dispatch that finds it running then joins the wake instead
    of sending under the update (core/carriers/ec2 ``instance_up``)."""
    task = _STARTS.get(str(hive_id))
    return task is not None and not task.done()


async def wake(hive_id: str) -> None:
    """Bring the Hive up: wait for a stop in progress to end, start it, wait until it is
    running, and update it when it is behind the Host's build. Raises WakeError when it
    ends anywhere else. Every caller waits for the same start; a caller that stops waiting
    leaves it running to its end."""
    task = _STARTS.get(hive_id)
    if task is None or task.done():
        task = asyncio.ensure_future(_bring_up(hive_id))
        _STARTS[hive_id] = task
        task.add_done_callback(lambda t, h=hive_id: _STARTS.pop(h, None) if _STARTS.get(h) is t else None)
    await asyncio.shield(task)
