"""The host side of Brain sync (design docs/design/2026-10-28-project-agent-flow.md §6):
push a Brain to a Hive and compare what each side has.

- ``local_brains(workspace)``: every Brain on this machine (``Projects/*`` and the
  General Brain) with its Project Agent status and its content digest (computed here, from ``brain_sync.collect``).
- ``hive_brains(inst)``: what the Hive reports (``GET /api/hive/brains``), reduced to
  validated digests, times and counts; a Hive without the endpoint (404) is reported
  as too old to sync, so one update makes it syncable.
- ``sync(inst, brain)``: package, push (``PUT /api/hive/brains/<brain>``) and check
  the Hive answered with the same digest. A Brain other than the two default ones
  (SwarmAI and General) leaves this machine only when it has a valid Project Agent
  (nothing is confirmed: design 2026-11-01-project-agent-simple).
- ``status(hive_ref)``: the console's rows for one Hive, and ``sync_defaults`` (the
  SwarmAI and General Brains, synced when missing or out of date).
- ``receives_internal(inst)``: whether this host's own record of the Hive says it is an
  SSH machine that reaches the private network, the one kind of Hive a package with
  internal toolchain skills goes to (``brain_sync`` module doc); ``sync`` refuses such a
  package for any other Hive before anything is sent, whatever the Hive says of itself.

Nothing the Hive writes is shown as text: only digests, ISO times and counts, each
checked for its shape.
"""
from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from typing import Any, Optional

import yaml

from core import brain_sync
from core.project_agent import (GENERAL_BRAIN, PROJECT_AGENT_FILE, general_brain_dir, is_general_name,
                                validate)

logger = logging.getLogger(__name__)

DEFAULT_BRAINS = ("SwarmAI", GENERAL_BRAIN)
SYNC_TIMEOUT_S = 120.0
_HEX64 = re.compile(r"[0-9a-f]{64}")
_ISO = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")


class SyncRefused(ValueError):
    """The host will not (or cannot) sync this Brain to this Hive."""


# what each refusal of the install endpoint means (routers/hive_brains); the Hive's own
# text is never shown
_REFUSALS = {
    404: "this Hive's version cannot receive Brains; update it once, then sync",
    # a Hive whose turns hold the Brain installs beside them; an older Hive still answers
    # 423 for that
    423: "the Hive is busy with {brain} (it is being installed, or on an older Hive a run is "
         "using it); sync again in a moment",
    409: "the Hive's copy of {brain} cannot be written (a link or a file where a directory "
         "belongs, a Brain whose name differs only in case, or the version its running turns "
         "use could not be kept); fix it on the Hive, then sync",
    413: "{brain} is larger than the Hive accepts",
    400: "the Hive did not accept the package of {brain} (its content did not match its digest)",
}


def receives_internal(inst: dict[str, Any]) -> bool:
    """True when *inst* (a Hive's record, or a run's connection) is, by this host's own
    record, an SSH machine whose settings say it reaches the private network: the one
    kind of Hive a Brain's internal toolchain skills travel to. The settings must say so
    (``reaches_private: true``, as hive/ssh_provisioner writes it): placement's default
    for a record without the key (``carriers.ssh.config``) is not taken for this, so a
    record that says nothing sends nothing. An EC2 Hive, an Elastic Workers round, or a
    record whose settings cannot be read: False. Nothing the Hive answers is read."""
    import json as _json
    from core.carriers.base import RunHandle
    from core.carriers.ssh import SSH, config
    if not isinstance(inst, dict):
        return False
    round_of = inst.get("_handle")
    if isinstance(round_of, RunHandle) and round_of.carrier != SSH:
        return False
    if inst.get("carrier") != SSH:
        return False
    raw = inst.get("carrier_config")
    try:
        cfg = _json.loads(raw) if isinstance(raw, str) else raw
        config(inst)                        # a machine whose settings are not usable: False
    except (ValueError, KeyError, TypeError):
        return False
    return isinstance(cfg, dict) and cfg.get("reaches_private") is True


def internal_refusal(brain: str, inst: dict[str, Any], skills: list[str]) -> str:
    """Why a package with internal toolchain skills does not go to *inst*."""
    names = sorted({s.split("/")[1] for s in skills if s.count("/") >= 2}) or skills
    return (f"{brain} carries internal toolchain skills ({', '.join(names[:5])}), which travel only "
            f"to an SSH machine whose settings say it reaches the private network; Hive "
            f"{inst.get('name')} is not one; nothing was sent")


def _brain_dir(workspace: Path, brain: str) -> tuple[Path, bool]:
    return brain_sync.brain_root(workspace, brain)


def _agent(root: Path) -> dict[str, Any]:
    """{status: ready | invalid | None (no definition)}."""
    try:
        doc = yaml.safe_load((root / PROJECT_AGENT_FILE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"status": None}
    except (OSError, UnicodeError, yaml.YAMLError):
        return {"status": "invalid"}
    return {"status": "invalid" if not isinstance(doc, dict) or validate(doc, root) else "ready"}


def local_brain(workspace: Path, brain: str) -> dict[str, Any]:
    root, general = _brain_dir(workspace, brain)
    from core.project_agent import internal_skills
    row: dict[str, Any] = {"brain": brain, **_agent(root), "digest": None, "files": 0, "error": None,
                           "internal_skills": [] if general else internal_skills(root)}
    try:
        files = brain_sync.collect(root, general)
        row["digest"] = brain_sync.content_digest(files)
        row["files"] = len(files)
    except brain_sync.SyncError as exc:
        row["error"] = str(exc)
    return row


def local_brains(workspace: Path) -> list[dict[str, Any]]:
    names = [GENERAL_BRAIN]
    projects = Path(workspace) / "Projects"
    if projects.is_dir():
        names += sorted(p.name for p in projects.iterdir()
                        if p.is_dir() and not p.is_symlink() and (p / ".project.json").is_file()
                        and brain_sync.BRAIN_NAME_RE.fullmatch(p.name) and not is_general_name(p.name))
    return [local_brain(workspace, n) for n in names]


def _clean_remote(row: Any) -> Optional[dict[str, Any]]:
    if not isinstance(row, dict) or not isinstance(row.get("brain"), str) \
            or not brain_sync.BRAIN_NAME_RE.fullmatch(row["brain"]):
        return None
    digest = row.get("digest")
    current = row.get("current_digest")
    at = row.get("installed_at")
    changed, running = row.get("changed_files"), row.get("running")
    return {"brain": row["brain"],
            "digest": digest if isinstance(digest, str) and _HEX64.fullmatch(digest) else None,
            "current_digest": current if isinstance(current, str) and _HEX64.fullmatch(current) else None,
            "installed_at": at if isinstance(at, str) and _ISO.fullmatch(at) else None,
            "changed_files": changed if isinstance(changed, int) and 0 <= changed < 10 ** 6 else None,
            "running": running if isinstance(running, int) and 0 <= running < 10 ** 4 else None}


async def hive_brains(inst: dict[str, Any]) -> dict[str, Any]:
    """``{supported, brains: {name: row}}``; supported False when the Hive's version
    has no Brains endpoint. *inst*: the Hive's record, or a run's connection (its
    carrier's ``connect``, as ``registry.client_for`` takes it: an elastic round)."""
    from core.carriers import registry
    async with registry.client_for(inst) as client:
        r = await client.get("/api/hive/brains")
    if r.status_code == 404:
        return {"supported": False, "brains": {}}
    if r.status_code != 200:
        raise SyncRefused(f"the Hive answered {r.status_code} for its Brains")
    try:
        data = r.json()
    except ValueError:
        raise SyncRefused("the Hive's list of Brains cannot be read") from None
    rows = [_clean_remote(x) for x in (data.get("brains") if isinstance(data, dict) else None) or []]
    return {"supported": True, "brains": {x["brain"]: x for x in rows if x}}


def _package(workspace: Path, brain: str, default: bool) -> tuple[bytes, str, int]:
    root, general = _brain_dir(workspace, brain)
    if not root.is_dir():
        raise SyncRefused(f"there is no Brain {brain} on this machine")
    agent = _agent(root)
    if not default and agent["status"] != "ready":
        raise SyncRefused(f"{brain} has no valid Project Agent; fix it, then send it")
    files = brain_sync.collect(root, general)
    data = brain_sync.pack(files)
    if len(data) > brain_sync.MAX_PACKAGE_BYTES:
        raise SyncRefused(f"{brain} is larger than a Hive accepts (20 MB packed)")
    return data, brain_sync.content_digest(files), len(files)


# one push of a Brain to a Hive at a time from this host (dispatches, the console and
# the default sync all push through ``sync``): the Hive refuses a second install of a
# Brain while one runs
_push_locks: dict[tuple[str, str], tuple[asyncio.AbstractEventLoop, asyncio.Lock]] = {}


def _push_lock(inst: dict[str, Any], brain: str) -> asyncio.Lock:
    # per machine: a Hive by its id; an elastic round (a machine of its own) by its run
    round_of = inst.get("_handle")
    run = getattr(round_of, "run_ref", None)
    key = (f"run:{run}" if run else str(inst.get("id") or inst.get("name") or ""), brain)
    loop = asyncio.get_running_loop()
    held = _push_locks.get(key)
    if held is None or held[0] is not loop:       # a lock belongs to one event loop
        held = _push_locks[key] = (loop, asyncio.Lock())
    return held[1]


async def sync(inst: dict[str, Any], brain: str, workspace: Optional[Path] = None,
               package: Optional[tuple[bytes, str, int]] = None) -> dict[str, Any]:
    """Push *brain* to the Hive; returns ``{brain, digest, files, installed_at}``.
    *package*: these bytes instead of packaging the Brain now (a Swarm Run's frozen
    Brain, core/swarm_run.freeze). Pushes of one Brain to one Hive run one at a time; a
    push that waited for another is not made again when the Hive now has exactly this
    version, unchanged."""
    from core.project_registry import get_swarmws
    ws = workspace or get_swarmws()
    try:
        data, digest, n = package or await asyncio.to_thread(_package, ws, brain, brain in DEFAULT_BRAINS)
        # decided from the package itself (a frozen one may predate the Brain's current
        # definition) and this host's record of the Hive, before anything is sent
        if not receives_internal(inst):
            internal = await asyncio.to_thread(brain_sync.internal_members, data)
            if internal:
                raise SyncRefused(internal_refusal(brain, inst, internal))
    except brain_sync.SyncError as exc:
        raise SyncRefused(str(exc)) from None
    lock = _push_lock(inst, brain)
    waited = lock.locked()
    try:
        async with lock:
            if waited:
                have = (await hive_brains(inst))["brains"].get(brain) or {}
                if have.get("digest") == digest and have.get("current_digest") == digest:
                    logger.info("brain sync: %s -> %s already at %s", brain, inst.get("name"), digest[:12])
                    return {"brain": brain, "digest": digest, "files": n,
                            "installed_at": have.get("installed_at")}
            return await _push(inst, brain, data, digest, n)
    finally:
        _forget_run_lock(inst, brain, lock)


def _forget_run_lock(inst: dict[str, Any], brain: str, lock: asyncio.Lock) -> None:
    """Drop an elastic round's push lock once nobody holds or waits for it: a round is a
    machine of its own, so its key is never used again after its pushes (a Hive's key
    stays: it is the same machine run after run)."""
    run = getattr(inst.get("_handle"), "run_ref", None)
    if not run or lock.locked() or getattr(lock, "_waiters", None):
        return
    key = (f"run:{run}", brain)
    held = _push_locks.get(key)
    if held is not None and held[1] is lock:
        _push_locks.pop(key, None)


async def _push(inst: dict[str, Any], brain: str, data: bytes, digest: str, n: int) -> dict[str, Any]:
    from core.carriers import registry
    async with registry.client_for(inst, SYNC_TIMEOUT_S) as client:
        r = await client.put(f"/api/hive/brains/{brain}", content=data,
                             headers={"X-Brain-Digest": digest, "Content-Type": "application/gzip"})
    if r.status_code != 200:
        raise SyncRefused(_REFUSALS.get(r.status_code, "the Hive refused {brain} ({code})").format(
            brain=brain, code=r.status_code))
    try:
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    except ValueError:
        body = {}
    if not isinstance(body, dict) or body.get("digest") != digest:
        raise SyncRefused(f"the Hive did not confirm {brain} at this version")
    at = body.get("installed_at")
    logger.info("brain sync: %s -> %s (%s, %d files)", brain, inst.get("name"), digest[:12], n)
    return {"brain": brain, "digest": digest, "files": n,
            "installed_at": at if isinstance(at, str) and _ISO.fullmatch(at) else None}


def _row(local: dict[str, Any], remote: Optional[dict[str, Any]], supported: bool,
         internal_ok: bool = False) -> dict[str, Any]:
    """One console row: the local version, the Hive's, and whether it can be sent.
    *internal_ok*: the Hive receives internal toolchain skills (``receives_internal``)."""
    hive_digest = remote.get("digest") if remote else None
    synced = bool(local["digest"]) and hive_digest == local["digest"]
    reasons = []
    internal = list(local.get("internal_skills") or [])
    blocked_internal = bool(internal) and not internal_ok
    if not supported:
        reasons.append("this Hive's version is too old to receive Brains")
    if local["status"] != "ready":
        reasons.append("it has no valid Project Agent")
    if blocked_internal:
        reasons.append(f"its Project Agent uses internal toolchain skills ({', '.join(internal[:5])}), "
                       "which travel only to an SSH machine that reaches the private network")
    if supported and not synced:
        reasons.append("not synced" if remote is None else "out of date")
    modified = None
    if remote and remote.get("current_digest") and remote.get("digest"):
        modified = remote.get("changed_files") if remote["current_digest"] != remote["digest"] else 0
    return {"brain": local["brain"], "agent": local["status"], "local_digest": local["digest"],
            "local_error": local["error"], "hive_digest": hive_digest,
            "installed_at": remote.get("installed_at") if remote else None,
            "synced": synced, "hive_changed_files": modified,
            "running": remote.get("running") if remote else None,
            "dispatchable": not reasons, "reasons": reasons,
            "default": local["brain"] in DEFAULT_BRAINS,
            "syncable": supported and not blocked_internal
            and (local["brain"] in DEFAULT_BRAINS or local["status"] == "ready")}


async def hive_of(hive_ref: str) -> dict[str, Any]:
    """The record of a Hive that keeps Brains between runs, through its location: Brains
    are kept per machine by a carrier with the ``brain_sync`` duty (an EC2 Hive, an SSH
    machine; an elastic run gets its Brain with each dispatch), found by the carrier the
    Hive's row names (``registry.location_of``). SwarmOutError when it is not running or not
    usable, or its carrier keeps no Brains."""
    from core.carriers import registry
    from core.carriers.base import BRAIN_SYNC
    from core.swarm_out import SwarmOutError
    if not registry.with_duty(BRAIN_SYNC):
        raise SwarmOutError("no Hive here keeps Brains between runs")
    return await (await registry.location_of(hive_ref, BRAIN_SYNC)).hive()


async def status(hive_ref: str) -> dict[str, Any]:
    from core.project_registry import get_swarmws
    inst = await hive_of(hive_ref)
    local, remote = await asyncio.gather(asyncio.to_thread(local_brains, get_swarmws()), hive_brains(inst))
    return {"hive": inst["name"], "supported": remote["supported"],
            "brains": [_row(b, remote["brains"].get(b["brain"]), remote["supported"], receives_internal(inst))
                       for b in local]}


async def sync_defaults(hive_ref: str) -> dict[str, Any]:
    """Sync the SwarmAI and General Brains to the Hive when they are missing there or
    out of date. Returns ``{synced: [...], skipped: {brain: why}}``."""
    from core.project_registry import get_swarmws
    inst = await hive_of(hive_ref)
    remote = await hive_brains(inst)
    out: dict[str, Any] = {"synced": [], "skipped": {}}
    if not remote["supported"]:
        out["skipped"] = {b: "this Hive's version is too old to receive Brains" for b in DEFAULT_BRAINS}
        return out
    ws = get_swarmws()
    for brain in DEFAULT_BRAINS:
        local = await asyncio.to_thread(local_brain, ws, brain)
        have = remote["brains"].get(brain)
        if local["digest"] is None:
            out["skipped"][brain] = local["error"] or "not on this machine"
        elif have and have.get("digest") == local["digest"]:
            out["skipped"][brain] = "up to date"
        else:
            try:
                await sync(inst, brain, ws)
                out["synced"].append(brain)
            except SyncRefused as exc:
                out["skipped"][brain] = str(exc)
    return out
