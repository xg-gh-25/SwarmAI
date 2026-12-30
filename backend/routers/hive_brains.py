"""The Brains a Hive holds: the install endpoint the host pushes to, and the list the
host's console reads (design docs/design/2026-10-28-project-agent-flow.md §6).

Served only by a Hive (``SWARMAI_MODE=hive``); on a desktop both answer 404. Every
``/api/*`` request on a Hive already passes ``hive_auth`` (the Caddy credential,
checked again in the app).

``PUT /api/hive/brains/{brain}``: body = the package (``core.brain_sync.pack``), header
``X-Brain-Digest`` = its content digest. Checked before anything is written (name,
size before reading, members, digest); then installed and the domain skills
re-scanned and projected, while no new turn can take the Brain (``core.brain_use``).
Turns holding the Brain go on reading the version they started with: it is kept
beside the new one first (``core.brain_versions``; 409 when that copy cannot be made,
and nothing is installed). Only a second install of the same Brain while one runs
answers 423; every other refusal keeps its own status and says why.
``GET /api/hive/brains``: for every Brain installed this way, its recorded digest,
revision and time, how many of its files changed on the Hive since, the digest of its
files now, how many turns hold a version of it (``running``) and, per version, its
digest and how many turns hold it (``versions``, the current one first). Nothing else.

``PUT /api/hive/repos?url=&branch=&sha=``: keep the host's commit of a dispatched
task's repository (body = a git bundle from core/repo_ship) as
``Hive/incoming/<sha>.bundle`` (core/hive_repo_inbox). No git runs for this request; the
backend fetches it when it prepares the task's workspace (``POST /api/hive/work``).

``PUT /api/hive/toolkit`` / ``GET /api/hive/toolkit``: the person's internal toolkit,
a sync unit of its own (core/toolkit_sync): header ``X-Toolkit-Digest`` = its digest;
installed only on an SSH machine Hive, never over a toolkit SwarmAI did not install (409,
with the fixed reason), then the skills are re-projected. The GET answers whether this
daemon takes one, why not, and the digest it holds.

``PUT /api/hive/host-sync`` / ``GET /api/hive/host-sync``: the person's own settings and
skills, read-only here (core/host_sync): header ``X-Host-Sync-Digest``; installed only on an
SSH machine Hive, then the person's MCP names are aligned into this workspace's MCP list
(core/mcp_alignment) and the skills re-projected. Both answer what the alignment found
(``mcp``: names only). ``POST /api/hive/work`` aligns them again first.
``DELETE /api/hive/host-sync`` drops them (the Host no longer sends them to this machine).

``POST /api/hive/reclaim``: free the build tools' disk now: the Hive's scratch outside any
order when it holds none (core/hive_workspace ``clear_scratch``), then core/build_workspace
``reclaim`` (the toolkit's providers that declare one): the Host asks when this SSH
machine's disk is nearly full. Answers what each provider freed, and ``scratch``.

``POST /api/hive/work`` / ``POST /api/hive/work/{id}/release``: prepare a dispatched
task's workspace before its session starts, and remove it when the Host settled the
task (core/hive_workspace).
``PUT /api/hive/work/{id}/files``: the files of the person's workspace the task or a
correction names, kept in the task's own directory (core/task_files).

``GET /api/hive/exec`` · ``POST /api/hive/exec`` · ``GET|DELETE /api/hive/exec/{id}`` ·
``POST /api/hive/exec/{id}/stop`` · ``GET /api/hive/exec/{id}/files/{n}``: one command of the
Host's (``swarm_out exec``) in a worktree of its own (core/hive_exec): whether this daemon
runs one, start, state and output past an offset, stop, a file it left, drop its record. Not
on an AgentCore Hive (404): a microVM belongs to its one run.

``GET /api/hive/usage?after_id=``: this Hive's usage ledger rows after an id, the
accounting columns only (core/usage_accounting.rows_after), for the host's ledger.

``GET /api/hive/busy``: only on an AgentCore Hive (core/hive_agentcore; 404 elsewhere):
``{"busy", "reasons"}``, whether this run still has something to produce or to write
to S3, for the supervisor's ``/ping``.

``GET /api/hive/records/{session}`` and ``.../{seq}``: a dispatched session's run
record (core/hive_records), what the host takes back. Kept for a host that does not read
records yet: ``GET /api/hive/bundles/{session}/{key}`` (the newest sealed bundle of a
key, core/hive_bundle) and ``GET /api/hive/lessons/{session}`` (core/hive_lessons).
"""
from __future__ import annotations

import asyncio
import base64
import logging
import os
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request

from core.caller_policy import ops_guard
from pydantic import BaseModel, Field

from core import brain_sync, brain_use, brain_versions, exec_wire, task_repos

logger = logging.getLogger(__name__)
# who may call each route: core/swarm_out_ops, checked from the caller credential
router = APIRouter(dependencies=[Depends(ops_guard)])



def _hive_only() -> None:
    if os.environ.get("SWARMAI_MODE") != "hive":
        raise HTTPException(status_code=404, detail="Not Found")


def _workspace() -> Path:
    from core.project_registry import get_swarmws
    return get_swarmws()


async def _read_body(request: Request) -> bytes:
    length = request.headers.get("content-length")
    if not length or not length.isdigit():
        raise HTTPException(status_code=411, detail="Content-Length is required")
    if int(length) > brain_sync.MAX_PACKAGE_BYTES:
        raise HTTPException(status_code=413, detail="the package is larger than 20 MB")
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > brain_sync.MAX_PACKAGE_BYTES:
            raise HTTPException(status_code=413, detail="the package is larger than 20 MB")
        chunks.append(chunk)
    return b"".join(chunks)


async def refresh_skills(workspace: Path) -> None:
    """Re-scan the domain skills and project them, as a workspace refresh does."""
    from core.projection_layer import refresh_workspace_skills
    await refresh_workspace_skills(workspace, why="hive brain install")


@router.put("/brains/{brain}")
async def put_brain(brain: str, request: Request) -> dict:
    _hive_only()
    digest = request.headers.get("x-brain-digest", "")   # unpack() checks it against the content
    ws = _workspace()
    try:
        _root, general = brain_sync.brain_root(ws, brain)
    except brain_sync.SyncError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from None
    data = await _read_body(request)
    try:
        files = await asyncio.to_thread(brain_sync.unpack, data, general, digest)
    except brain_sync.SyncError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from None
    if not brain_use.begin_install(brain):
        raise HTTPException(status_code=423, detail=f"{brain} is being installed already; sync again in a moment")
    work = None
    vid = None
    try:
        if brain_use.needs_keep(brain):
            # the turns holding the Brain keep reading these files: copied first, and
            # their sessions marked, before any file of the new version is written
            vid = brain_use.reserve(brain)
            try:
                kept = await brain_use.run_disk(brain_versions.keep, ws, brain, vid)
            except (brain_sync.SyncError, OSError) as exc:
                logger.warning("hive brains: the version of %s running turns use was not kept: %s", brain, exc)
                raise HTTPException(status_code=409, detail=(
                    f"the version of {brain} running turns use could not be kept; nothing was installed")) from None
            n = brain_use.retire(brain, vid, kept, ws)
            try:
                await brain_use.sync_disk(brain)
            except (brain_sync.SyncError, OSError) as exc:
                # without their markers the turns would read the new files: not installed
                brain_use.unretire(brain, vid)
                logger.warning("hive brains: the sessions using %s could not be marked: %s", brain, exc)
                raise HTTPException(status_code=409, detail=(
                    f"the version of {brain} running turns use could not be kept; nothing was installed")) from None
            logger.info("hive brains: kept %s for %d running turn(s)", brain, n)
        work = asyncio.ensure_future(asyncio.to_thread(brain_sync.install, ws, brain, files, digest))
        try:
            record = await asyncio.shield(work)
        except brain_sync.SyncError as exc:
            raise HTTPException(status_code=exc.status, detail=str(exc)) from None
        await refresh_skills(ws)          # before a turn can take the Brain again
    finally:
        # cancelled while the files are written: the Brain stays marked until the
        # thread is done, so no turn reads it half-written. A further cancel while
        # waiting must not end the wait early (that unmarked the Brain mid-write).
        while work is not None and not work.done():
            try:
                await asyncio.wait({work})
            except asyncio.CancelledError:
                logger.info("hive brains: install of %s cancelled again; waiting for "
                            "its files to finish", brain)
        if vid is not None:
            brain_use.unreserve(brain, vid, ws)   # not retired onto: its copy is removed
        brain_use.end_install(brain)
    logger.info("hive brains: installed %s (%s, %d files)", brain, digest[:12], len(files))
    return {"brain": brain, "digest": record["digest"], "revision": record["revision"],
            "installed_at": record["installed_at"], "files": len(files)}


@router.get("/toolkit")
async def toolkit_state() -> dict:
    """Whether this daemon takes the toolkit and the digest it holds (core/toolkit_sync).
    Hive only."""
    _hive_only()
    from core import toolkit_sync
    return await asyncio.to_thread(toolkit_sync.state)


@router.post("/reclaim")
async def reclaim() -> dict:
    """Free the build tools' disk now: first the Hive's scratch outside any order when it
    holds none (core/hive_workspace ``clear_scratch``, its report as ``scratch``), then
    core/build_workspace ``reclaim`` up to ``RECLAIM_TARGET_GB`` (``busy`` while one already
    runs). The Host asks when this SSH machine's disk is nearly full (core/carriers/ssh
    ``reclaim_soon``). Hive only."""
    _hive_only()
    from core import build_workspace, hive_workspace
    # its own worker (build_workspace.start_reclaim), not the pool other requests share:
    # the scratch first, then the providers
    return await asyncio.wrap_future(build_workspace.start_reclaim(
        build_workspace.RECLAIM_TARGET_GB, first=hive_workspace.clear_scratch))


@router.put("/toolkit")
async def put_toolkit(request: Request) -> dict:
    """Install the person's internal toolkit (core/toolkit_sync ``install``), checked
    before anything is written, then re-project the skills (its ``skills/`` are a tier of
    their own, core/skill_manager). Hive only."""
    _hive_only()
    from core import toolkit_sync
    want = request.headers.get("x-toolkit-digest", "")
    data = await _read_body(request)
    try:
        files = await asyncio.to_thread(toolkit_sync.unpack, data, want)
        out = await asyncio.to_thread(toolkit_sync.install, files, want)
    except toolkit_sync.ToolkitError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from None
    if not out.get("unchanged"):
        await refresh_skills(_workspace())
    return out


@router.get("/host-sync")
async def host_sync_state() -> dict:
    """Whether this daemon takes the person's settings, the digest it holds and what the
    alignment of their MCP names finds now (core/host_sync). Hive only."""
    _hive_only()
    from core import host_sync
    return await asyncio.to_thread(host_sync.state, _workspace())


@router.delete("/host-sync")
async def delete_host_sync() -> dict:
    """Drop the person's settings and the MCP entries aligned from them (core/host_sync
    ``withdraw``): the Host no longer sends them to this machine. Then re-project the
    skills. Hive only."""
    _hive_only()
    from core import host_sync
    try:
        out = await asyncio.to_thread(host_sync.withdraw, _workspace())
    except host_sync.HostSyncError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from None
    if out.get("withdrawn"):
        await refresh_skills(_workspace())
    return out


@router.put("/host-sync")
async def put_host_sync(request: Request) -> dict:
    """Install the person's settings and skills (core/host_sync ``install``: checked
    before anything is written; the MCP names aligned into this workspace's list), then
    re-project the skills. Hive only."""
    _hive_only()
    from core import host_sync
    want = request.headers.get("x-host-sync-digest", "")
    data = await _read_body(request)
    try:
        files = await asyncio.to_thread(host_sync.unpack, data, want)
        out = await asyncio.to_thread(host_sync.install, files, want, _workspace())
    except host_sync.HostSyncError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from None
    if not out.get("unchanged"):
        await refresh_skills(_workspace())
    return out


@router.put("/repos")
async def put_repo(request: Request, url: str, branch: str, sha: str) -> dict:
    """Keep a dispatched task's repository at the host's commit: body = a git bundle
    (core/repo_ship), stored as ``Hive/incoming/<sha>.bundle`` (core/hive_repo_inbox) for
    ``POST /work`` to fetch (core/hive_workspace). No git runs here. Hive only."""
    _hive_only()
    from core import hive_repo_inbox, repo_ship, task_repos
    length = request.headers.get("content-length")
    if length is None or not length.isdigit() or not int(length):
        raise HTTPException(status_code=411, detail="Content-Length is required")
    if int(length) > repo_ship.MAX_BUNDLE_BYTES:
        raise HTTPException(status_code=413, detail="the bundle is larger than a Hive takes")
    try:
        task_repos.parse([{"url": url, "ref": branch, "sha": sha}])
    except task_repos.TaskRepoError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    ws = _workspace()
    try:
        inbox = await asyncio.to_thread(hive_repo_inbox.Inbox, ws, sha)
    except hive_repo_inbox.InboxError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from None
    size = 0
    try:
        async for chunk in request.stream():
            size += len(chunk)
            if size > repo_ship.MAX_BUNDLE_BYTES:
                raise HTTPException(status_code=413, detail="the bundle is larger than a Hive takes")
            inbox.write(chunk)
        rel = await asyncio.to_thread(inbox.commit)
    except hive_repo_inbox.InboxError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from None
    except BaseException:
        inbox.abort()
        raise
    logger.info("hive repos: kept %s for %s (%d bytes)", rel, branch, size)
    return {"bundle": rel, "sha": sha, "bytes": size}


class WorkBody(BaseModel):
    work_id: str = Field(max_length=40)
    # what this daemon takes in a task, as its admission state says (``max_repos``): a
    # longer list is refused here (422); a Host refuses such a task before it sends it,
    # saying how to narrow it (core/task_repos.too_many_for_hive)
    repos: list[dict] = Field(default_factory=list, max_length=task_repos.MAX_REPOS)
    # the task's setup and checks by id (core/swarm_out work_checks); only a Host that
    # read task_checks in this daemon's admission state sends them
    checks: Optional[dict] = None


def session_busy(session_id: str) -> bool:
    """A session of this daemon has a turn open (SessionRouter.is_busy); False when the
    router is not running here."""
    from core import session_registry
    r = session_registry.session_router
    return bool(r is not None and r.is_busy(session_id))


@router.post("/work")
async def prepare_work(body: WorkBody) -> dict:
    """Make a dispatched task's work order real before its session starts: each
    repository's worktree at its commit, read-only or on ``hive/<work_id>``, and
    ``Outputs/<work_id>/`` (core/hive_workspace). 422 with a fixed reason when it cannot
    be; nothing is left then. Hive only."""
    _hive_only()
    from core import hive_workspace, host_sync
    # the machine's own MCP config may have changed since the person's settings were
    # installed: the session about to start reads the list as aligned now (core/host_sync)
    await asyncio.to_thread(host_sync.realign, _workspace())
    try:
        order = await asyncio.to_thread(hive_workspace.prepare, _workspace(), body.work_id, body.repos,
                                        body.checks)
    except hive_workspace.WorkError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    logger.info("hive work: prepared %s (%d repositories)", body.work_id, len(order["repos"]))
    try:
        # each clone a Brain binds gets its code graph built now, in a child, while the
        # task's setup runs: a new clone has none (core/code_intel/build.prepare_clone_graphs)
        from core.code_intel.build import prepare_clone_graphs
        roots = [p for p in (hive_workspace.work_path(_workspace(), r.get("dir"))
                             for r in order["repos"] if isinstance(r, dict)) if p is not None]
        asked = await asyncio.to_thread(prepare_clone_graphs, roots)
        if asked:
            logger.info("hive work: code graphs of %s requested: %s", body.work_id, asked)
    except Exception as exc:  # noqa: BLE001 -- a graph is help for the task, never a gate
        logger.warning("hive work: code graphs of %s not requested: %s", body.work_id,
                       type(exc).__name__)
    return order


@router.put("/work/{work_id}/files")
async def put_task_files(work_id: str, request: Request) -> dict:
    """Keep the files a task names in the task's own directory (core/task_files): body = a
    package, header ``X-Files-Digest`` = its content digest. Hive only."""
    _hive_only()
    from core import hive_workspace, task_files
    if not hive_workspace.WORK_ID_RE.fullmatch(work_id or ""):
        raise HTTPException(status_code=422, detail="not a work id")
    data = await _read_body(request)
    try:
        n = await asyncio.to_thread(task_files.install, _workspace(), work_id, data,
                                    request.headers.get("x-files-digest", ""))
    except brain_sync.SyncError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from None
    logger.info("hive work: kept %d file(s) %s names", n, work_id)
    return {"files": n}


@router.get("/work/{work_id}")
async def work_order(work_id: str) -> dict:
    """Whether the order exists, a session start took it, and the session it named
    (core/hive_workspace.order_state). Hive only."""
    _hive_only()
    from core import hive_workspace
    if not hive_workspace.WORK_ID_RE.fullmatch(work_id or ""):
        raise HTTPException(status_code=422, detail="not a work id")
    return await asyncio.to_thread(hive_workspace.order_state, _workspace(), work_id)


@router.post("/work/{work_id}/release")
async def release_work(work_id: str) -> dict:
    """The Host settled the task: remove its worktrees, ``Hive/work/<work_id>/`` and
    ``Outputs/<work_id>/`` (core/hive_workspace.release). 409 while its session runs.
    Hive only."""
    _hive_only()
    from core import hive_workspace
    try:
        # the pipeline runs the order's session owns end first, while their checkout is
        # still there (core/pipeline_human.end_session_runs); a failure removes nothing
        from core.pipeline_human import end_session_runs
        done = await asyncio.to_thread(hive_workspace.release, _workspace(), work_id, session_busy,
                                       end_session_runs)
    except hive_workspace.WorkError as exc:
        status = 409 if str(exc) == hive_workspace.ERR_BUSY else 422
        raise HTTPException(status_code=status, detail=str(exc)) from None
    return {"released": done}


@router.get("/work/{work_id}/checks")
async def work_checks(work_id: str) -> dict:
    """The check record of a work order (scripts/task_checks: one line per check run,
    with its exit code), for the Host to read the checks' statuses from. 404 for an order
    that is not here. Hive only."""
    _hive_only()
    from core import hive_workspace
    try:
        order = await asyncio.to_thread(hive_workspace.load, _workspace(), work_id)
    except hive_workspace.WorkError:
        order = None
    if order is None:
        raise HTTPException(status_code=404, detail="no such work order")
    lines = await asyncio.to_thread(hive_workspace.checks_record, _workspace(), work_id)
    return {"work_id": work_id, "checks": lines}


class ExecBody(BaseModel):
    """One command; every value is checked by core/hive_exec ``start``."""
    id: str = Field(max_length=40)
    repo: dict
    argv: list[str] = Field(max_length=exec_wire.MAX_ARGS)
    cwd: str = Field(default="", max_length=1000)
    seconds: int
    fetch: list[str] = Field(default_factory=list, max_length=exec_wire.MAX_FETCH)


def _exec_here() -> None:
    _hive_only()
    from core import hive_agentcore
    if hive_agentcore.active():
        raise HTTPException(status_code=404, detail="Not Found")


async def _exec_call(coro):
    from core import hive_exec
    try:
        return await coro
    except hive_exec.ExecRefused as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from None


@router.get("/exec")
async def exec_known() -> dict:
    """This daemon runs one command for its Host. Hive only."""
    _exec_here()
    from core import hive_exec
    return {"exec": True, "running": hive_exec.running()}


@router.post("/exec")
async def start_exec(body: ExecBody) -> dict:
    """Run one argv on the Host's commit (core/hive_exec); answers before it runs. Hive only."""
    _exec_here()
    from core import hive_exec
    return await _exec_call(hive_exec.start(body.id, body.repo, body.argv, body.cwd, body.seconds, body.fetch))


@router.get("/exec/{exec_id}")
async def exec_output(exec_id: str, offset: int = 0, wait: float = 0) -> dict:
    """The exec's state and its output past ``offset`` (``data``: base64), waiting up to
    ``wait`` seconds for more. Hive only."""
    _exec_here()
    from core import hive_exec
    row, data, size = await _exec_call(hive_exec.output(exec_id, offset, wait))
    return {**row, "data": base64.b64encode(data).decode("ascii"), "size": size}


@router.post("/exec/{exec_id}/stop")
async def stop_exec(exec_id: str) -> dict:
    """End the command and everything it started. Hive only."""
    _exec_here()
    from core import hive_exec
    return await _exec_call(hive_exec.stop(exec_id))


@router.get("/exec/{exec_id}/files/{n}")
async def exec_file(exec_id: str, n: int):
    """The n-th file asked for, copied out of the worktree when the command ended. Hive only."""
    _exec_here()
    from core import hive_exec
    try:
        fd, size = await asyncio.to_thread(hive_exec.open_file, exec_id, n)
    except (OSError, exec_wire.ExecError):
        raise HTTPException(status_code=404, detail="no such file") from None
    return _stream_fd(fd, size)


@router.delete("/exec/{exec_id}")
async def forget_exec(exec_id: str) -> dict:
    """The Host has the output and the files: drop them here. Hive only."""
    _exec_here()
    from core import hive_exec
    return {"removed": await _exec_call(hive_exec.forget(exec_id))}


def _stream_fd(fd: int, size: int):
    from fastapi.responses import StreamingResponse

    def chunks():
        try:
            while True:
                b = os.read(fd, 1 << 20)
                if not b:
                    return
                yield b
        finally:
            os.close(fd)
    return StreamingResponse(chunks(), media_type="application/octet-stream",
                             headers={"Content-Length": str(size)})


@router.get("/bundles/{session_id}/{key}")
async def get_bundle(session_id: str, key: str):
    """A turn's commits of one declared repository (core/hive_bundle), for the host to
    take back. Hive only."""
    _hive_only()
    from fastapi.responses import StreamingResponse
    from core import hive_bundle
    try:
        fd, size = await asyncio.to_thread(hive_bundle.open_bundle, _workspace(), session_id, key)
    except OSError:
        raise HTTPException(status_code=404, detail="no such bundle") from None

    def chunks():
        try:
            while True:
                b = os.read(fd, 1 << 20)
                if not b:
                    return
                yield b
        finally:
            os.close(fd)
    return StreamingResponse(chunks(), media_type="application/octet-stream",
                             headers={"Content-Length": str(size)})


@router.get("/usage")
async def get_usage(after_id: int = 0, limit: int = 1000) -> dict:
    """This Hive's usage ledger rows after ``after_id`` (core/usage_accounting), for the
    host's platform-wide ledger (core/usage_hive_sync). Hive only; read-only; the
    accounting columns only — no session content."""
    _hive_only()
    from core import usage_accounting
    return await asyncio.to_thread(usage_accounting.rows_after, max(0, after_id), max(1, min(limit, 2000)))


@router.get("/busy")
async def get_busy() -> dict:
    """``{"busy": bool, "reasons": [...]}`` (core/hive_agentcore.busy). AgentCore Hive only."""
    _hive_only()
    from core import hive_agentcore
    if not hive_agentcore.active():
        raise HTTPException(status_code=404, detail="Not Found")
    return await hive_agentcore.busy()


@router.get("/records/{session_id}")
async def get_record(session_id: str, after: int = 0) -> dict:
    """The entries of a session's run record after ``after`` (core/hive_records), for the
    host to take back. Hive only; read-only."""
    _hive_only()
    from core import hive_records
    try:
        d = hive_records.session_dir(_workspace(), session_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="not a session id") from None
    if not (d / hive_records.MANIFEST).is_file():
        raise HTTPException(status_code=404, detail="no record for this session")
    return await asyncio.to_thread(hive_records.entries, _workspace(), session_id, max(0, after))


@router.get("/records/{session_id}/{seq}")
async def get_record_entry(session_id: str, seq: int):
    """One entry's file, opened without following a link. Hive only."""
    _hive_only()
    from fastapi.responses import StreamingResponse
    from core import hive_records
    try:
        fd, size = await asyncio.to_thread(hive_records.open_entry, _workspace(), session_id, seq)
    except (OSError, ValueError):
        raise HTTPException(status_code=404, detail="no such entry") from None

    def chunks():
        try:
            while True:
                b = os.read(fd, 1 << 20)
                if not b:
                    return
                yield b
        finally:
            os.close(fd)
    return StreamingResponse(chunks(), media_type="application/octet-stream",
                             headers={"Content-Length": str(size)})


@router.get("/lessons/{session_id}")
async def get_lessons(session_id: str) -> dict:
    """The lessons this Hive's own CDF sources extracted for one dispatched session
    (core/hive_lessons.collect), for the host's judge. Hive only; read-only."""
    _hive_only()
    from core import hive_lessons
    try:
        return await asyncio.to_thread(hive_lessons.collect, session_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="not a session id") from None


@router.get("/brains")
async def list_brains() -> dict:
    _hive_only()
    ws = _workspace()

    def _work() -> list[dict]:
        from core.project_agent import GENERAL_BRAIN
        names = [GENERAL_BRAIN]
        projects = ws / "Projects"
        if projects.is_dir():
            names += sorted(p.name for p in projects.iterdir()
                            if p.is_dir() and (p / brain_sync.STATE_FILE).is_file()
                            and brain_sync.BRAIN_NAME_RE.fullmatch(p.name))
        out = []
        for name in names:
            try:
                state = brain_sync.installed_state(ws, name)
            except (brain_sync.SyncError, OSError):
                state = None
            if state is not None:
                out.append(state)
        return out

    brains = await asyncio.to_thread(_work)
    for b in brains:
        b["running"] = brain_use.in_use(b["brain"])
        b["versions"] = [{"digest": b["digest"], "current": True, "running": brain_use.live_count(b["brain"])}] + [
            {"digest": v["digest"], "current": False, "running": v["running"]} for v in brain_use.versions(b["brain"])]
    return {"brains": brains}
