"""workspace_mirror — the person's own machines hold the documents of their workspace.

A Cloud Desktop (an SSH machine inside the person's network, ``brain_sync_host.receives_internal``)
is the person's second computer: it knows what this one knows and may do what this one may do.
So every document (``DOCUMENTS``: the text a session reads) is copied to it, at the same path,
before every task and every correction, and by the probe rounds between them. Pictures, videos,
decks and mockups are nine tenths of a workspace and few tasks need one: those a task names go
with it (core/task_files), as on any other Hive. It takes every level (core/content_level). EC2
Hives and Elastic Workers get no copy, and no internal project ever runs there (core/task_spec
``private_needs``).

``sync(inst)``: rsync over the machine's own SSH; True once the machine holds them all. A first
copy the line is too slow for goes on in the background, and until it is done a document a task
names goes with it too.

Two things write there and never the same file: each Brain's synced files go by the Brain sync
(core/brain_sync_host), which keeps the version a running task reads; everything else by rsync.
Only what belongs to a machine and not to the person stays out (``NOT_THE_PERSONS``): databases
(copied while written they would be broken; the machine builds its own index, ``index_soon``), run
state, work orders, installed packages, locks. Newer files there are kept (a running task's); the
private context files are always this computer's, as a Hive writes none. Nothing is deleted there.

On the machine, ``.context/.persons-copy`` says it holds the copy: its sessions then read the
person's memory and Knowledge, and ask the person where this computer would
(core/app_role ``is_persons_copy``). What a task learns still comes back and is written here only.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Optional

from core.brain_bootstrap.repo_read import _SECRET_NAME_PATTERNS

logger = logging.getLogger(__name__)

#: what is copied: the text a session reads, and what says how a project is kept
DOCUMENTS = ("*.md", "*.txt", "*.yaml", "*.yml", "*.csv", ".project.json",
             "/Knowledge/DailyActivity/*.jsonl")
NOT_THE_PERSONS = (
    *_SECRET_NAME_PATTERNS,           # a password or key goes nowhere
    "/.*", "/Hive", "/Outputs", "/config.json", "/CLAUDE.md", "/AGENTS.md",
    "/Projects/.trash",
    "/Projects/*/bindings.yaml",      # it holds this computer's checkouts; the Brain sync brings it
    ".artifacts", "node_modules", ".venv", "__pycache__", ".DS_Store",
    "*.lock", "*.tmp", "*.db", "*.db-wal", "*.db-shm")
#: of ``.context``: the person's files with their archives; the rest is each build's own
CONTEXT_INCLUDE = tuple(f"/{n}{part}" for n in ("USER", "MEMORY", "EVOLUTION", "STEERING", "TOOLS", "TIMELINE")
                        for part in (".md", "-archive*.md")) + ("/Archives/", "/Archives/**")
#: where the workspace is on the machine, from its home (hive/ssh_provisioner)
REMOTE = ".swarmai-hive/data/SwarmWS/"
#: a task waits this long for the copy (a look at everything takes seconds), then goes on; one
#: that has already run longer than this (a first copy) is not waited for
WAIT_S = 90.0
#: between tasks, each machine is brought in line this often
EVERY_S = 1800.0
#: rsync ends itself when the line moves nothing for this long
IDLE_S = 180

_RUNNING: dict[str, asyncio.Task] = {}
_LAST: dict[str, float] = {}
#: host -> the Brains its last copy left at an earlier version (``_sync_brains``)
_OLDER: dict[str, list[str]] = {}


def _host_of(inst: dict[str, Any]) -> Optional[str]:
    from core.brain_sync_host import receives_internal
    return _ssh_host(inst) if receives_internal(inst) else None


def _ssh_host(inst: dict[str, Any]) -> Optional[str]:
    from core.carriers import ssh_tunnel
    raw = inst.get("carrier_config")
    try:
        cfg = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return None
    host = cfg.get("ssh_host") if isinstance(cfg, dict) else None
    return host if isinstance(host, str) and ssh_tunnel.valid_host(host) else None


async def _still_theirs(inst: dict[str, Any]) -> dict[str, Any]:
    """The machine's record as it is now; OSError when the person ended the copy to it meanwhile."""
    from core import brain_sync_host, host_sync
    rec = await host_sync._record_of(inst)
    if rec is None or not brain_sync_host.receives_internal(rec):
        raise OSError("the machine is not reached, or no longer the person's second computer")
    return rec


async def _sync_brains(ws: Path, inst: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Bring every Brain on the machine in line by the Brain sync: the ones it answers for, and of
    those the ones that stay at an earlier version. Such a one is refused now, or a running Swarm
    Run holds it frozen there. One the machine never got that way and that is refused (no valid
    Project Agent: no task can run on it either) is copied like any folder."""
    from core import brain_sync_host, swarm_out, swarm_run
    rec = await _still_theirs(inst)
    have = (await brain_sync_host.hive_brains(rec))["brains"]
    rows = await asyncio.to_thread(swarm_out._read_log)
    done, older = [], []
    for local in await asyncio.to_thread(brain_sync_host.local_brains, ws):
        name, there = local["brain"], have.get(local["brain"]) or {}
        same = local["digest"] is not None and local["digest"] == there.get("digest") == there.get("current_digest")
        try:
            if not same and str(rec.get("id")) in await asyncio.to_thread(
                    swarm_run.held_hives, rows, name, local["digest"], None):
                older.append(name)
            elif not same:
                await brain_sync_host.sync(rec, name, ws)
        except brain_sync_host.SyncRefused as e:
            logger.info("workspace mirror: Brain %s not synced (%s)", name, e)
            if not there:
                continue
            older.append(name)
        done.append(name)
    return done, older


def _brain_files(ws: Path, brains: list[str]) -> list[str]:
    """rsync patterns of the files the Brain sync answers for in *brains*."""
    from core import brain_sync
    out = []
    for name in brains:
        root, general = brain_sync.brain_root(ws, name)
        at = root.relative_to(ws).as_posix()
        # a name with *, ? or [ in it is a name, not a pattern
        out += [re.sub(r"([*?\[])", r"\\\1", f"/{at}/{rel}") for rel in brain_sync._synced(root, general, True)]
    return out


def _commands(ws: Path, dest: str, mark: Path, synced: Path, rsh: Optional[str] = None) -> list[list[str]]:
    """The three copies (the private context, the documents, the mark) to *dest* (``host:path/``, or a folder), the mark last. *synced*: a file
    of patterns that stay out, one per line (``_brain_files``)."""
    run = ["rsync", "-az", "--partial", f"--timeout={IDLE_S}", *(["-e", rsh] if rsh else [])]
    context = [*(f"--include={p}" for p in CONTEXT_INCLUDE), "--exclude=*"]
    return [[*run, *context, f"{ws}/.context/", f"{dest}.context/"],
            [*run, "-u", *(f"--exclude={p}" for p in NOT_THE_PERSONS), f"--exclude-from={synced}",
             "-m", "--include=*/", *(f"--include={p}" for p in DOCUMENTS), "--exclude=*", f"{ws}/", dest],
            [*run, str(mark), f"{dest}.context/.persons-copy"]]


def carries(rel: str) -> bool:
    """Whether the file at *rel* of the workspace is one the copy brings (a Brain's synced files
    come by the Brain sync)."""
    from fnmatch import fnmatchcase
    parts = rel.split("/")

    def one_of(patterns: tuple[str, ...], names: list[str]) -> bool:
        return any(fnmatchcase(rel, p[1:]) or rel.startswith(p[1:] + "/") if p.startswith("/")
                   else any(fnmatchcase(n, p) for n in names) for p in patterns)
    return one_of(DOCUMENTS, parts[-1:]) and not one_of(NOT_THE_PERSONS, parts)


def _lists(d: Path, ws: Path, brains: list[str]) -> tuple[Path, Path]:
    """In *d*: the mark, and the patterns of what the Brain sync answers for."""
    mark, synced = d / "persons-copy", d / "synced"
    mark.write_text(time.strftime("%Y-%m-%dT%H:%M:%SZ\n", time.gmtime()))
    synced.write_text("".join(f"{f}\n" for f in _brain_files(ws, brains)), encoding="utf-8")
    return mark, synced


async def _copy(ws: Path, host: str, inst: dict[str, Any]) -> bool:
    from core import process_group
    from hive.ssh_provisioner import _ssh_cmd
    rsh = " ".join(_ssh_cmd(host, "")[:-3])              # its options, without "-- host command"
    began = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="swarm-mirror-") as d:
        brains, older = await _sync_brains(ws, inst)
        mark, synced = await asyncio.to_thread(_lists, Path(d), ws, brains)
        for cmd in _commands(ws, f"{host}:{REMOTE}", mark, synced, rsh):
            await _still_theirs(inst)
            code, _out, err = await process_group.run_async(
                *cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
            # 24: a file went away while it was copied, as files of a used workspace do
            if code not in (0, 24):
                said = (err or b"").decode("utf-8", "replace").strip().splitlines()[-1:]
                logger.warning("workspace mirror: %s not in line (rsync %s: %s)", host, code, said)
                return False
    _OLDER[host] = older
    logger.info("workspace mirror: %s in line (%.0f s)", host, time.monotonic() - began)
    return True


def start(inst: dict[str, Any]) -> Optional[asyncio.Task]:
    """Bring the machine of *inst* in line, or join the copy that runs; None when it is no
    machine of the person's, or this computer has no rsync."""
    host = _host_of(inst)
    if host is None or shutil.which("rsync") is None:
        return None
    task = _RUNNING.get(host)
    if task is None or task.done():
        from core.project_registry import get_swarmws
        _LAST[host] = time.monotonic()
        task = _RUNNING[host] = asyncio.get_running_loop().create_task(
            _logged(_copy(Path(get_swarmws()).resolve(), host, inst), host), name=f"workspace-mirror-{host}")
    return task


async def _logged(copy: Any, host: str) -> bool:
    try:
        return await copy
    except Exception as e:  # noqa: BLE001 - the task goes on with the files it names; the next round copies
        logger.warning("workspace mirror: %s not in line (%s: %s)", host, type(e).__name__, e)
        return False


async def stop(inst: dict[str, Any]) -> None:
    """End the copy to a machine that is no longer the person's second computer (core/host_sync
    then has it drop the mark)."""
    task = _RUNNING.pop(_ssh_host(inst) or "", None)
    if task is not None and not task.done():
        task.cancel()
        await asyncio.wait({task}, timeout=10)


async def sync(inst: dict[str, Any], wait: float = WAIT_S) -> bool:
    """Whether the machine of *inst* holds the workspace as it is now. A copy that runs is waited
    for and followed by one of its own (it may have passed a file before it changed). Never
    raises; past *wait* the copy goes on and the answer is False."""
    host = _host_of(inst)
    until = time.monotonic() + wait
    earlier = _RUNNING.get(host) if host else None
    try:
        if earlier is not None and not earlier.done():
            if time.monotonic() - _LAST[host] > WAIT_S:
                return False
            await asyncio.wait({earlier}, timeout=max(0.0, until - time.monotonic()))
            if not earlier.done() or earlier.cancelled():
                return False
        task = start(inst)
        if task is None:
            return False
        await asyncio.wait({task}, timeout=max(0.0, until - time.monotonic()))
        return task.done() and not task.cancelled() and task.result()
    except (OSError, ValueError) as e:
        logger.warning("workspace mirror: not started (%s)", type(e).__name__)
        return False


def sync_soon(inst: dict[str, Any]) -> None:
    """Between tasks (carriers/ssh ``probe_all``): at most every ``EVERY_S`` per machine."""
    host = _host_of(inst)
    if host is not None and time.monotonic() - _LAST.get(host, -EVERY_S) >= EVERY_S:
        start(inst)


_INDEXED: Optional[int] = None
_INDEXING = threading.Lock()


def index_soon() -> None:
    """On the machine: index the Knowledge that came with the last copy, in the background (only
    changed files are read). This computer does it when a session ends, in a hook a Hive has not."""
    from core import app_role
    from core.project_registry import get_swarmws
    if not app_role.is_persons_copy():
        return
    ws = Path(get_swarmws())

    def run() -> None:
        global _INDEXED
        if not _INDEXING.acquire(blocking=False):
            return
        try:
            came = (ws / app_role.COPY_MARK).stat().st_mtime_ns
            if came != _INDEXED:
                from hooks.context_health_hook import ContextHealthHook
                ContextHealthHook()._sync_knowledge_library(ws)
                _INDEXED = came
        except Exception as e:  # noqa: BLE001 - recall finds what is indexed; the next session tries again
            logger.warning("workspace mirror: Knowledge not indexed (%s: %s)", type(e).__name__, e)
        finally:
            _INDEXING.release()
    threading.Thread(target=run, name="workspace-mirror-index", daemon=True).start()


def note(ws: Path, inst: dict[str, Any]) -> str:
    """What the task is told once its machine holds the copy."""
    older = _OLDER.get(_ssh_host(inst) or "")
    return (f"\n\n---\nThis machine holds the documents of the person's workspace ({', '.join(DOCUMENTS[:5])}): a path "
            f"under {ws} is the same path under your workspace here. A picture, video, page or deck is here only when "
            "this text names it; one you need besides is on the person's computer: say so in your reply."
            + (f" The documents of {', '.join(older)} are of an earlier version." if older else ""))
