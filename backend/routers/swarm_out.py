"""Swarm Out routes (Host only): list Hives, dispatch a task to one, list runs, answer questions.

Thin layer over ``core/swarm_out.py``. Every route refuses on a Hive (a Hive must not
dispatch to other Hives or read their credentials, same rule as ``routers/hive.py``).
Who acts is the caller credential's (``request.state.caller``): the person, or an agent
whose session is the one in its key (``_session_of``); a session or a ``by`` in a body
counts only from the person. A scheduled job has one route here, ``/hub/job-message``:
it hands work to the Swarm Out session, whose agent dispatches it (core/job_message).
Errors the person can act on come back as 400 with the module's safe message; anything
else is a generic 500 with no internal detail.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator

from core import (caller_identity, exec_wire, job_message, placement_nudge, placement_record, swarm_exec,
                  swarm_out, task_repos)
from core import source_ref as source_ref_mod
from core.caller_policy import ops_guard

logger = logging.getLogger(__name__)
# who may call each route: core/swarm_out_ops, checked from the caller credential
router = APIRouter(dependencies=[Depends(ops_guard)])


def _require_desktop() -> None:
    if os.environ.get("SWARMAI_MODE") == "hive":
        raise HTTPException(status_code=403, detail="Swarm Out is not available on a Hive")


class DispatchBody(BaseModel):
    # None: the dispatch layer places it (core/carriers/placement)
    hive: Optional[str] = Field(default=None, max_length=128)
    title: str = Field(min_length=1, max_length=swarm_out.MAX_TITLE_CHARS * 2)
    task: str = Field(min_length=1, max_length=swarm_out.MAX_TASK_CHARS)
    origin: str = Field(default="swarm-out", max_length=40)
    # the Brain whose Project Agent the task goes under ("General" = the Runner Agent),
    # the mode chosen from its definition, how this task runs (native or
    # pipeline:<profile>, core/task_spec.parse_execution) and why, and what done looks
    # like. The repositories come from the definition (core/task_spec), not the caller:
    # every one the Brain binds, or the ones ``repos`` names (each one it binds).
    brain: Optional[str] = Field(default=None, max_length=80)
    mode: Optional[str] = Field(default=None, max_length=80)
    execution: Optional[str] = Field(default=None, max_length=40)
    why: Optional[str] = Field(default=None, max_length=600)
    # the agent's reason the task needs a private network (it adds a refusal, §2.2)
    needs_private: Optional[str] = Field(default=None, max_length=600)
    # what the task needs of its machine (core/task_spec.parse_needs)
    needs: Optional[list[str]] = Field(default=None, max_length=8)
    # who comes to the page the task draws or changes, and what they come to answer
    page_for: Optional[str] = Field(default=None, max_length=1000)
    # what comes back: answer / document / commits (core/task_spec.RETURNS)
    returns: Optional[str] = Field(default=None, max_length=20)
    acceptance: Optional[str] = Field(default=None, max_length=4000)
    # the revision /spec showed the person: a definition changed since is refused
    revision: Optional[str] = Field(default=None, max_length=64)
    # one or two sentences of what the task is, for the dispatch card
    brief: Optional[str] = Field(default=None, max_length=swarm_out.MAX_BRIEF_CHARS * 2)
    # the agent session that dispatched it (the CLI's SWARM_APP_SESSION_ID): it follows
    # the run (design 2026-10-31-swarm-out-agent-owns-its-runs §2.1)
    session: Optional[str] = Field(default=None, max_length=80)
    # where the task starts instead of each checkout's HEAD: ["<ref>"] or
    # ["<repo>=<ref>", ...] (core/task_spec.build; design 2026-10-31-swarm-run §5.1)
    base: Optional[list[str]] = Field(default=None, max_length=8)
    # the repositories the task needs, by their bindings.yaml names (core/task_spec.build);
    # None: every one the Brain binds. Unknown names are refused, naming the bound ones; a
    # list longer than a task carries (task_repos.MAX_REPOS) is refused here (422) as such
    repos: Optional[list[str]] = Field(default=None, max_length=task_repos.MAX_REPOS)
    # a Swarm Run's child: the lead run and the work package (core/swarm_run; only the
    # session that drives the run may send them)
    parent_run: Optional[str] = Field(default=None, max_length=40)
    wp: Optional[str] = Field(default=None, max_length=32)
    # a session plan's package: the plan (core/swarm_out_plans; only the session that
    # answers for the plan sends them). ``wp`` goes with ``plan`` or ``parent_run``, never alone
    plan: Optional[str] = Field(default=None, max_length=40)
    # a new attempt at a work package that went out (core/dispatch_plan.reserve)
    again: Optional[bool] = None
    # the outside object the task works on (core/source_ref: a URL or <kind>:<id>, at most
    # 200 characters once trimmed, checked there): one open dispatch per value
    source_ref: Optional[str] = Field(default=None, max_length=source_ref_mod.MAX_CHARS * 2)


class ActorBody(BaseModel):
    """A command on a run (core/swarm_out_actor). Who gives it is the caller's
    (``_actor``): ``by`` is ignored, and ``session`` counts only from the person (an
    agent's must be the one in its key)."""
    by: Optional[str] = Field(default=None, max_length=10)
    session: Optional[str] = Field(default=None, max_length=80)
    why: Optional[str] = Field(default=None, max_length=1000)


def _session_of(request: Request, named: Optional[str]) -> Optional[str]:
    """The session a request acts for: from the person (or the Host on a Hive) the one the
    body names; from an agent the one in its caller key, and a different one in the body is
    refused (403); a job or anyone else has none (a body's is refused)."""
    caller = caller_identity.of_request(request)
    if caller_identity.speaks_for_person(caller):
        return named
    own = caller.id if caller.kind == "agent" else None
    if named and named != own:
        raise HTTPException(status_code=403, detail=(
            "a session id in the body is the person's to name; this request acts for the "
            "session of its own caller credential"))
    return own


def _dispatched_by(request: Request) -> str:
    """Who dispatched a task, for the first line of its decision record."""
    return "person" if caller_identity.speaks_for_person(caller_identity.of_request(request)) else "agent"


class RouteBody(BaseModel):
    text: str = Field(min_length=1, max_length=swarm_out.MAX_TASK_CHARS)
    brain: Optional[str] = Field(default=None, max_length=80)
    # the deterministic signals of detect_active_project: an open file, the project
    # whose bound repository the calling session works in
    editor_file_path: Optional[str] = Field(default=None, max_length=1000)
    session_bound_project: Optional[str] = Field(default=None, max_length=80)


class SpecBody(BaseModel):
    brain: str = Field(min_length=1, max_length=80)
    task: str = Field(min_length=1, max_length=swarm_out.MAX_TASK_CHARS)
    acceptance: str = Field(default="", max_length=4000)
    mode: Optional[str] = Field(default=None, max_length=80)
    execution: Optional[str] = Field(default=None, max_length=40)
    why: Optional[str] = Field(default=None, max_length=600)
    returns: Optional[str] = Field(default=None, max_length=20)
    needs_private: Optional[str] = Field(default=None, max_length=600)
    needs: Optional[list[str]] = Field(default=None, max_length=8)
    page_for: Optional[str] = Field(default=None, max_length=1000)
    base: Optional[list[str]] = Field(default=None, max_length=8)
    repos: Optional[list[str]] = Field(default=None, max_length=task_repos.MAX_REPOS)
    # a Swarm Run child's spec: its base may be off this machine's branch (its commits
    # are its lead run's material, never landed here: core/task_spec.build). Only
    # admission reads it; /dispatch checks the run and the session
    parent_run: Optional[str] = Field(default=None, max_length=40)
    # the outside object the task works on: the answer says whether a dispatch of it is open
    source_ref: Optional[str] = Field(default=None, max_length=source_ref_mod.MAX_CHARS * 2)


class AnswerBody(BaseModel):
    answers: Optional[dict[str, str]] = None
    decision: Optional[str] = None
    # an approval names what the card showed (core.swarm_out.answer)
    shown_sha256: Optional[str] = Field(default=None, max_length=64)
    # a pipeline decision is answered with one of its option ids
    option_id: Optional[str] = Field(default=None, max_length=200)


async def _call(coro) -> Any:
    try:
        return await coro
    except swarm_out.SwarmOutRefused as e:
        # refused at intake: nothing was sent (dispatch-center §2.3)
        raise HTTPException(status_code=422, detail={"message": str(e), "refused": True, "private": e.private})
    except swarm_out.SwarmOutMaybeSent as e:
        # the task may be running on the Hive: not a plain refusal (core/swarm_out_card)
        raise HTTPException(status_code=504, detail=str(e))
    except swarm_out.SwarmOutDuplicate as e:
        # the same outside object is open as another dispatch: nothing was sent
        raise HTTPException(status_code=409, detail={"message": str(e), "duplicate_of": e.dispatch_id})
    except swarm_out.SwarmOutError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception:
        logger.exception("swarm_out route failed")
        raise HTTPException(status_code=500, detail="Swarm Out request failed")


@router.post("/dispatch")
async def dispatch(body: DispatchBody, request: Request) -> dict[str, Any]:
    _require_desktop()
    args = _dispatch_args(body, request)
    with swarm_out.sending(args["dispatched_from"]):
        return await _call(swarm_out.dispatch_spec(**args))


class ExecBody(BaseModel):
    """One command on a Hive (core/swarm_exec ``start`` checks each value)."""
    repo: str = Field(min_length=1, max_length=4096)
    argv: list[str] = Field(min_length=1, max_length=exec_wire.MAX_ARGS)
    hive: Optional[str] = Field(default=None, max_length=128)
    minutes: int = Field(default=exec_wire.DEFAULT_MINUTES, ge=1, le=exec_wire.MAX_MINUTES)
    fetch: list[str] = Field(default_factory=list, max_length=exec_wire.MAX_FETCH)
    session: Optional[str] = Field(default=None, max_length=80)


def _exec_caller(request: Request) -> None:
    """Who may run one command on a Hive: who may dispatch (the person or their agent),
    never a job: it runs code on another machine with nobody following it."""
    _require_desktop()
    caller = caller_identity.of_request(request)
    if not (caller_identity.speaks_for_person(caller) or caller.kind == "agent"):
        raise HTTPException(status_code=403, detail="only the person or their agent runs a command on a Hive")


@router.post("/exec")
async def start_exec(body: ExecBody, request: Request) -> dict[str, Any]:
    """Run one argv on a Hive, on the checkout ``repo`` is in as it is now (core/swarm_exec)."""
    _exec_caller(request)
    return await _call(swarm_exec.start(body.repo, body.argv, body.hive or None, body.minutes * 60, body.fetch,
                                        _session_of(request, body.session)))


@router.get("/exec/{exec_id}")
async def exec_output(exec_id: str, request: Request, offset: int = 0, wait: float = 0) -> dict[str, Any]:
    """An exec's state and its output past ``offset``, waiting up to ``wait`` seconds for more."""
    _exec_caller(request)
    return await _call(swarm_exec.output(exec_id, offset, wait))


@router.post("/exec/{exec_id}/stop")
async def stop_exec(exec_id: str, request: Request) -> dict[str, Any]:
    _exec_caller(request)
    return await _call(swarm_exec.stop(exec_id))


class BatchBody(BaseModel):
    """Several dispatches at once (``dispatch_batch``): each item is a /dispatch body,
    validated on its own so one bad item is that item's answer, not the batch's. The
    length bound is the request's size (each item up to MAX_TASK_CHARS), not a limit on
    how many tasks go out: send more in another batch."""
    session: Optional[str] = Field(default=None, max_length=80)
    items: list[dict[str, Any]] = Field(min_length=1, max_length=100)


def _item_error(e: BaseException) -> dict[str, Any]:
    """One batch item's failure, as /dispatch would answer it (``_call``): its status and
    detail, a refusal at intake with ``refused`` and ``private``, a dispatch the Hive may
    have taken with ``maybe_sent``, one whose ``source_ref`` is open as another dispatch
    with ``duplicate_of`` (409); anything else a generic 500 with no internal detail."""
    if isinstance(e, swarm_out.SwarmOutRefused):
        return {"status": 422, "detail": str(e), "refused": True, "private": e.private}
    if isinstance(e, swarm_out.SwarmOutMaybeSent):
        return {"status": 504, "detail": str(e), "maybe_sent": True}
    if isinstance(e, swarm_out.SwarmOutDuplicate):
        return {"status": 409, "detail": str(e), "duplicate_of": e.dispatch_id}
    if isinstance(e, swarm_out.SwarmOutError):
        return {"status": 400, "detail": str(e)}
    if isinstance(e, HTTPException):
        return {"status": e.status_code, "detail": e.detail}
    logger.error("swarm_out batch item failed", exc_info=e)
    return {"status": 500, "detail": "Swarm Out request failed"}


def _dispatch_args(body: DispatchBody, request: Request) -> dict[str, Any]:
    """``swarm_out.dispatch_spec``'s arguments for one /dispatch body (what ``dispatch``
    passes), or HTTPException 400 for what /dispatch refuses before it (403 for a body
    session that is not the caller's: ``_session_of``)."""
    if not body.brain:
        raise HTTPException(status_code=400, detail=(
            "say which Brain the task belongs to (route it first); General sends it to the "
            "Runner Agent"))
    if not body.revision:
        raise HTTPException(status_code=400, detail="pass the revision the spec showed (run spec first)")
    return {"hive_ref": body.hive or None, "title": body.title, "brain": body.brain, "task": body.task,
            "acceptance": body.acceptance or "", "mode": body.mode, "execution": body.execution,
            "origin": body.origin, "seen_revision": body.revision, "brief": body.brief or "",
            "why": body.why or "", "returns": body.returns, "needs_private": body.needs_private or "",
            "dispatched_from": _session_of(request, body.session), "base": body.base, "repos": body.repos,
            "parent_run": body.parent_run, "wp": body.wp, "again": bool(body.again), "plan": body.plan,
            "dispatched_by": _dispatched_by(request), "needs": body.needs,
            **({"page_for": body.page_for} if body.page_for else {}),
            **({"source_ref": body.source_ref} if body.source_ref else {})}


@router.post("/dispatch/batch")
async def dispatch_batch(body: BatchBody, request: Request) -> dict[str, Any]:
    """Several dispatches at once (core/swarm_out.dispatch_batch, at most BATCH_CONCURRENCY
    at a time, within one DISPATCH_DEADLINE_S): ``{"results": [{index, ok, ...}]}`` in the
    items' order, each the row /dispatch returns (``ok: true``) or its own failure
    (``ok: false`` with ``status`` and ``detail``; a validation error with its
    ``fields``). One item's failure never fails another. Every item goes under the
    batch's ``session`` unless it names its own."""
    from pydantic import ValidationError
    _require_desktop()
    results: list[Optional[dict[str, Any]]] = [None] * len(body.items)
    calls: list[tuple[int, dict[str, Any]]] = []
    for i, raw in enumerate(body.items):
        try:
            item = DispatchBody.model_validate({**({"session": body.session} if body.session else {}), **raw})
            calls.append((i, _dispatch_args(item, request)))
        except ValidationError as e:
            fields = [{"field": ".".join(str(x) for x in err.get("loc", ())), "error": err.get("msg", "")}
                      for err in e.errors()]
            results[i] = {"index": i, "ok": False, "status": 400, "fields": fields,
                          "detail": "; ".join(f"{f['field']}: {f['error']}" for f in fields)[:600]}
        except HTTPException as e:
            results[i] = {"index": i, "ok": False, **_item_error(e)}
    with swarm_out.sending(calls[0][1]["dispatched_from"] if calls else None):
        got = await swarm_out.dispatch_batch([kw for _i, kw in calls]) if calls else []
    for (i, _kw), g in zip(calls, got):
        results[i] = {"index": i, "ok": False, **_item_error(g)} if isinstance(g, BaseException) \
            else {"index": i, "ok": True, **g}
    return {"results": results}


class ReturnBody(ActorBody):
    url: Optional[str] = Field(default=None, max_length=300)
    key: Optional[str] = Field(default=None, max_length=16)
    tip: Optional[str] = Field(default=None, max_length=64)
    summary: Optional[str] = Field(default=None, max_length=8000)
    # the chat turn the command runs in: the landing is stamped with it (core/session_landings)
    turn: Optional[str] = Field(default=None, max_length=64)
    # the person-only files the dispatching agent read and names as reviewed (exactly the
    # landing's, checked from git by core/hive_return.reviewed_refusal); a bound on the body
    # only, far above any real landing (the set it must equal has no limit of its own)
    reviewed: list[str] = Field(default_factory=list, max_length=20000)


def _actor(request: Request, body: "Optional[ActorBody]"):
    """The actor of a command: the person, or the agent of the caller's own session
    (``_session_of``), never what the body's ``by`` says."""
    from core import swarm_out_actor
    caller = caller_identity.of_request(request)
    by = "person" if caller_identity.speaks_for_person(caller) else "agent"
    return swarm_out_actor.actor(by, _session_of(request, body.session if body else None),
                                 body.why if body else None)


async def _allowed(actor, command: str, dispatch_id: str,
                   ended_at: Optional[str] = None) -> None:
    """Refuse (403) what an agent may not do on this run now (core/swarm_out_actor): the
    request's own limits, then the run's row as /runs has it (which session answers for
    it, what the panel offers on it, for a discard what would be lost). For the person
    only what nobody does on a Swarm Run's child (land it here, take or correct it in
    its lead run's place) is refused. ``row_blocker`` reads the lead run's audit log, so
    it runs off the event loop."""
    import asyncio
    from core import swarm_out_actor
    try:
        swarm_out_actor.check(actor, command)
    except swarm_out_actor.ActorError as e:
        raise HTTPException(status_code=403, detail=str(e))
    if not actor.agent and command not in swarm_out_actor.CHILD_REFUSED | swarm_out_actor.CHILD_LEAD_ONLY:
        return
    row = await _call(swarm_out.run_row(dispatch_id))
    if row is None and not actor.agent:
        # not in the runs snapshot now: whether it is a child is in the dispatch log
        try:
            row = await asyncio.to_thread(swarm_out._log_row_of, dispatch_id)
        except swarm_out.SwarmOutError:
            row = None
    why = await asyncio.to_thread(swarm_out_actor.row_blocker, actor, command, row, ended_at)
    if why is None and actor.agent and command == "discard":
        why = await asyncio.to_thread(swarm_out_actor.discard_blocker, row)
    if why is None and actor.agent and command in ("return_land", "landed_by_hand"):
        # also for a landing recorded from an earlier round's commits: a round whose check
        # errored is re-run (it starts from those commits and brings them back with checks
        # of their own), never recorded past the check
        why = await asyncio.to_thread(swarm_out_actor.land_blocker, dispatch_id)
    if why:
        who = "an agent" if actor.agent else "you"
        raise HTTPException(status_code=403, detail=f"{who} may not {command.replace('_', ' ')} this run now: {why}")


def _recorded(actor, command: str, dispatch_id: str, extra: Optional[dict[str, Any]] = None) -> None:
    """Keep the command, the agent's or the person's, as one entry of the run's decision
    record (core/swarm_out_record, after it succeeded); a failure to keep it does not
    undo the command."""
    from core import swarm_out_actor
    try:
        swarm_out_actor.record(dispatch_id, actor, command, extra)
    except Exception:  # noqa: BLE001 — the command happened; only its record is missing
        logger.warning("swarm_out: command not recorded for %s", dispatch_id, exc_info=True)


class _Conflict(Exception):
    """``land`` met a branch the change no longer applies to (``conflict``)."""

    def __init__(self, conflict):
        super().__init__(str(conflict))
        self.conflict = conflict


async def _return(fn, *args) -> dict[str, Any]:
    from core import hive_return
    try:
        res = fn(*args)
        if hasattr(res, "__await__"):
            res = await res
    except hive_return.ReturnConflict as e:
        raise _Conflict(e) from None
    except hive_return.ReturnError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except swarm_out.SwarmOutError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception:
        logger.exception("swarm_out return failed")
        raise HTTPException(status_code=500, detail="taking the commits back failed")
    swarm_out._refresh_soon()                  # a landing changes the run: settle it now
    return res


@router.post("/runs/{dispatch_id}/return/prepare")
async def return_prepare(dispatch_id: str, body: ReturnBody, request: Request) -> dict[str, Any]:
    """Take one declared repository's commits back from the Hive and check them
    (core/hive_return): nothing lands. The panel shows the result for review: the person
    looking at it decides nothing, so only an agent's is an entry of the decision record."""
    _require_desktop()
    from core import hive_return
    if not body.url:
        raise HTTPException(status_code=400, detail="name the repository")
    actor = _actor(request, body)
    await _allowed(actor, "return_prepare", dispatch_id)
    out = await _return(hive_return.prepare, dispatch_id, body.url)
    if actor.agent:
        _recorded(actor, "return_prepare", dispatch_id)
    return out


@router.get("/runs/{dispatch_id}/return/file")
async def return_file(dispatch_id: str, url: str = "", path: str = "") -> dict[str, Any]:
    """Both versions of one file the prepared review lists (core/hive_return.file_versions):
    read from git's objects on this machine, nothing written. A path the review does not
    list is 400; commits not taken back for review yet are 409."""
    _require_desktop()
    import asyncio
    from core import hive_return
    if not url or len(url) > 300:
        raise HTTPException(status_code=400, detail="name the repository")
    try:
        return await asyncio.to_thread(hive_return.file_versions, dispatch_id, url, path)
    except hive_return.ReturnPathError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except hive_return.ReturnError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except swarm_out.SwarmOutError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception:
        logger.exception("swarm_out return file failed")
        raise HTTPException(status_code=500, detail="reading the file's versions failed")


@router.post("/runs/{dispatch_id}/return/land")
async def return_land(dispatch_id: str, body: ReturnBody, request: Request) -> dict[str, Any]:
    """Land the prepared commits: the panel's button, or the dispatching agent's command. A
    change that no longer applies answers 409 with ``detail`` and, for the agent, ``next``: the
    commands that go on, the first to take first (core/return_ways ``after_conflict``: back to
    its worker with a correction already written; by hand last).
    The agent lands the repository's protected paths it reviewed (design
    2026-11-02-hive-run-decision-record §2: the funnel lands or re-runs, it never hands
    unlanded work to the person; the land entry keeps the paths and the reason), and the
    person-only paths (``hive_return.PERSON_ONLY``: git hooks and filters, CI pipelines,
    coding-agent configuration; ``allow_git_exec`` False) only when ``reviewed`` names
    exactly those of the landing: the land entry lists them (``landed-by-hand`` checks them
    the same way). Only the session that answers for the run (``_allowed``)."""
    _require_desktop()
    import asyncio
    from core import hive_return
    actor = _actor(request, body)
    if any(len(p) > 500 for p in body.reviewed):
        raise HTTPException(status_code=400, detail="a path is too long")
    await _allowed(actor, "return_land", dispatch_id)
    try:
        out = await _return(asyncio.to_thread, hive_return.land, dispatch_id, body.key or "", body.tip or "",
                            not actor.agent, body.summary, list(body.reviewed) if actor.agent else None,
                            actor.session, body.turn)
    except _Conflict as e:
        ways: list[dict[str, str]] = []
        if actor.agent:
            from core import return_ways
            row = await _call(swarm_out.run_row(dispatch_id))
            try:
                ways = await asyncio.to_thread(return_ways.after_conflict, dispatch_id, e.conflict, row)
            except Exception:  # noqa: BLE001 — the conflict is the answer; only its commands are missing
                logger.exception("swarm_out: the ways on from a conflict could not be written")
        return JSONResponse(status_code=409, content={"detail": str(e.conflict), **({"next": ways} if ways else {})})
    reviewed = (out.get("reviewed") or []) if isinstance(out, dict) else []
    _recorded(actor, "return_land", dispatch_id, {"reviewed": reviewed} if reviewed else None)
    return out


@router.post("/route")
async def route(body: RouteBody) -> dict[str, Any]:
    """Which Brain a task belongs to (core.task_spec.route)."""
    _require_desktop()
    import asyncio
    from core import task_spec
    from core.project_registry import get_swarmws
    try:
        return await asyncio.to_thread(task_spec.route, get_swarmws(), body.text, body.brain,
                                       body.editor_file_path, body.session_bound_project)
    except task_spec.SpecError as e:
        raise HTTPException(status_code=400, detail=str(e))


def _decisions(brain: str, about: list[str]) -> list[list[dict[str, str]]]:
    """For each task (what it is *about*: its title and acceptance), the Brain's recorded
    decisions closest to it, shown beside the task before it is sent
    (``addressing.decisions_about``). Never a reason to refuse one: a Brain that cannot be
    searched shows none."""
    from core import addressing
    try:
        return [[{"id": u.id, "at": f"{u.path}:{u.line}", "text": u.text} for u in found]
                for found in addressing.decisions_about(brain, about)]
    except Exception:  # noqa: BLE001 -- a help to the reader; the dispatch goes on without it
        logger.warning("swarm out: the decisions of %s were not searched", brain, exc_info=True)
        return [[] for _ in about]


def _first_line(text: str) -> str:
    return next((ln.strip("# \t") for ln in (text or "").splitlines() if ln.strip("# \t")), "")


@router.post("/spec")
async def spec(body: SpecBody) -> dict[str, Any]:
    """The Task Spec the dispatch would send, its admission and the project section:
    what the confirmation shows. Nothing is sent. ``decisions``: what the Brain already
    decided about this (``_decisions``). ``one_run``: for a task that returns commits, the
    question whether it is several (task_spec.ONE_RUN). ``left_behind``: what the task names
    that cannot go to the Hive with it (core/task_files)."""
    _require_desktop()
    import asyncio
    from core import task_spec
    from core.project_registry import get_swarmws
    try:
        s = await asyncio.to_thread(task_spec.build, get_swarmws(), body.brain, body.task,
                                    body.acceptance, body.mode, body.execution, body.why or "",
                                    returns=body.returns, needs_private=body.needs_private or "",
                                    base=body.base, parent_run=body.parent_run, repos=body.repos,
                                    needs=body.needs, page_for=body.page_for or "")
    except task_spec.SpecError as e:
        raise HTTPException(status_code=400, detail=str(e))
    try:
        ref = source_ref_mod.clean(body.source_ref)
    except source_ref_mod.SourceRefError as e:
        raise HTTPException(status_code=400, detail=str(e))
    # whether a machine that reaches a private network is set up and running (an SSH
    # machine, design 2026-11-24-swarm-out-ssh-machine §4.4): a task with private needs is
    # placed there, and refused at dispatch only when none can take it
    from core.carriers import ssh as ssh_carrier
    reach = await ssh_carrier.private_reach()
    decided = await asyncio.to_thread(_decisions, body.brain, [f"{_first_line(body.task)}\n{body.acceptance}"])
    left = await asyncio.to_thread(_left_behind, body.brain, f"{body.task}\n{body.acceptance}")
    return {**({"one_run": task_spec.ONE_RUN} if body.returns == "commits" else {}),
            **({"left_behind": left} if left else {}),
            "spec": {k: v for k, v in s.items() if k != "task"},
            "refusals": task_spec.admit(s), "segment": task_spec.segment(s),
            "private_reach": reach, "needs_check": task_spec.needs_check(s, reach),
            "decisions": decided[0],
            # a dispatch of the same outside object still open: this one would be refused
            **({"source_ref": ref, "open_dispatch": await swarm_out.source_ref_open(ref)} if ref else {})}


def _left_behind(brain: str, text: str) -> Optional[str]:
    """What *text* names in this workspace that cannot go to the Hive with it (the rest does:
    core/task_files), as advice, or None. It never stops a dispatch."""
    from core import task_files
    try:
        _ws, _files, left = task_files.select_for(text, brain)
    except (OSError, ValueError) as e:
        logger.warning("swarm-out: what stays behind of a task for %s cannot be told: %s", brain, e)
        return None
    return task_files.left_note(left) if left else None


@router.get("/hives")
async def hives() -> dict[str, Any]:
    _require_desktop()
    return await _call(swarm_out.hives())


@router.post("/elastic/standby", status_code=202)
async def elastic_standby_round() -> dict[str, Any]:
    """Run one round of Elastic Workers' standby now (hive/agentcore_provisioner
    .run_standby_round): turn it on, update or repair it, in the background. Refused while
    the person has turned it off; only their turn-on in Swarm Out › settings sets it again."""
    _require_desktop()
    import asyncio
    from database import db
    from hive import agentcore_provisioner as elastic
    if not elastic.standby_on():
        raise HTTPException(status_code=409, detail=(
            "The person turned Elastic Workers off: only they turn it on again (Swarm Out › settings)."))
    task = asyncio.create_task(elastic.run_standby_round(db.db_path), name="hive-elastic-standby-now")
    _STANDBY_ROUNDS.add(task)
    task.add_done_callback(_STANDBY_ROUNDS.discard)
    return {"started": True, "detail": "read `hives` for its state (elastic_standby.did)"}


#: rounds started by the route (a reference keeps each alive until it ends)
_STANDBY_ROUNDS: set = set()


@router.get("/fleet")
async def fleet() -> dict[str, Any]:
    _require_desktop()
    return await _call(swarm_out.fleet())


class VerdictBody(ActorBody):
    value: str = Field(max_length=10)
    note: str = Field(default="", max_length=4000)
    # the result the card showed (its ended_at): a newer turn voids the verdict
    ended_at: Optional[str] = Field(default=None, max_length=40)


async def _settle(fn, *args) -> dict[str, Any]:
    import asyncio
    from core import swarm_out_settle
    try:
        out = await asyncio.to_thread(fn, *args)
    except swarm_out_settle.SettleError as e:
        raise HTTPException(status_code=400, detail=str(e))
    swarm_out._refresh_soon()                  # settled now, not at the next look
    return out


@router.post("/runs/{dispatch_id}/verdict")
async def run_verdict(dispatch_id: str, body: VerdictBody, request: Request) -> dict[str, Any]:
    """The pass on an answer or a document (run-review §1.1), the person's or the
    dispatching agent's (core/swarm_out_actor); on commits the dispatching agent landed,
    its judgment of them (design 2026-11-02-hive-run-decision-record §1, gate 3): that
    entry is what closes the funnel, so a failure to keep it is the command's failure."""
    _require_desktop()
    import asyncio
    from core import swarm_out_actor, swarm_out_settle
    actor = _actor(request, body)
    await _allowed(actor, "accept", dispatch_id, ended_at=body.ended_at)
    out = await _settle(swarm_out_settle.set_verdict, dispatch_id, body.value, body.note or actor.why,
                        body.ended_at)
    if isinstance(out, dict) and out.get("judged") is True:
        try:                                   # the judgment of a landing: the entry is the decision
            await asyncio.to_thread(swarm_out_actor.record, dispatch_id, actor, "accept")
        except swarm_out_settle.SettleError as e:
            raise HTTPException(status_code=400, detail=str(e))
        swarm_out._refresh_soon()
        return {"judged": True}
    _recorded(actor, "accept", dispatch_id)
    return out


@router.post("/runs/{dispatch_id}/manual-landed")
async def run_manual_landed(dispatch_id: str, request: Request,
                            body: Optional[ActorBody] = None) -> dict[str, Any]:
    """The commits were landed by hand: the code is handled and the task passes."""
    _require_desktop()
    from core import swarm_out_settle
    actor = _actor(request, body)
    await _allowed(actor, "manual_landed", dispatch_id)
    out = await _settle(swarm_out_settle.set_manual_landed, dispatch_id)
    _recorded(actor, "manual_landed", dispatch_id)
    return out


class LandedByHandBody(ActorBody):
    # the commits on the prepared branch that landed the run's change (hex ids, checked
    # by core/hive_return.verify_hand_landing), and returned files left out on purpose
    # (``<path>``, or ``<url>::<path>`` when several repositories returned it)
    # bounded as ``dropped``: a run of many commits is named one completing commit per file
    commits: list[str] = Field(default_factory=list, max_length=1000)
    dropped: list[str] = Field(default_factory=list, max_length=1000)
    # a run whose current result brought no commits back: the round whose kept bundle the
    # commits landed (None: the newest kept bundle across its rounds)
    round: Optional[int] = Field(default=None, ge=1, le=1000)
    # every person-only file the run returned, named as reviewed (``<url>::<path>`` like
    # ``dropped``; checked by core/hive_return.verify_hand_landing; bounded as ReturnBody's)
    reviewed: list[str] = Field(default_factory=list, max_length=20000)
    # a run that delivered its change as patch files in its Outputs, applied here by hand:
    # those returned files, in the order applied (``<url>::<path>`` when several
    # repositories were declared; checked by core/swarm_out_settle._outputs_states)
    patches: list[str] = Field(default_factory=list, max_length=1000)


@router.post("/runs/{dispatch_id}/landed-by-hand")
async def run_landed_by_hand(dispatch_id: str, body: LandedByHandBody, request: Request) -> dict[str, Any]:
    """The dispatching agent landed the run's commits by hand (return-land answered a
    conflict, or the commits came back in an earlier round whose result never offered
    them: ``round``, or the run delivered its change as patch files this host applied:
    ``patches``) and names the commits: git here checks them before anything is
    written (core/swarm_out_settle.set_landed_by_hand), then the run settles accepted,
    kept as one entry of its decision record. The agent's only (the CLI's
    ``landed-by-hand``); the person's own is manual-landed (the run card's "Landed by hand"
    confirmation)."""
    _require_desktop()
    from core import swarm_out_settle
    actor = _actor(request, body)
    if not actor.agent:
        raise HTTPException(status_code=403, detail="you say the commits were landed by hand with the "
                                                    "run's Landed by hand button")
    if any(len(c) > 80 for c in body.commits) or any(len(p) > 500 for p in [*body.dropped, *body.reviewed,
                                                                          *body.patches]):
        raise HTTPException(status_code=400, detail="a commit id or a path is too long")
    await _allowed(actor, "landed_by_hand", dispatch_id)
    return await _settle(swarm_out_settle.set_landed_by_hand, dispatch_id, list(body.commits),
                         list(body.dropped), actor.why, actor.session, body.round, list(body.reviewed),
                         list(body.patches))


class RerunBody(ActorBody):
    text: str = Field(min_length=1, max_length=swarm_out.MAX_TASK_CHARS)


class DiscardBody(ActorBody):
    note: str = Field(default="", max_length=4000)


@router.post("/runs/{dispatch_id}/rerun")
async def run_rerun(dispatch_id: str, body: RerunBody, request: Request) -> dict[str, Any]:
    """Re-run with a correction: the text goes into the run's own Hive session."""
    _require_desktop()
    from core import swarm_out_actor
    actor = _actor(request, body)
    await _allowed(actor, "rerun", dispatch_id)
    try:
        # an agent's re-send is counted before it is sent (two at once cannot both pass)
        reserved = swarm_out_actor.reserve_rerun(dispatch_id, actor)
    except swarm_out_actor.ActorError as e:
        raise HTTPException(status_code=403, detail=str(e))
    try:
        # an agent's correction is the host's, never the person's words (swarm-run §5.10)
        out = await _call(swarm_out.rerun(dispatch_id, body.text, origin="host" if actor.agent else None))
        if not actor.agent:
            _recorded(actor, "rerun", dispatch_id)   # an agent's re-send is its reservation
        return out
    except HTTPException as e:
        # refused before anything was sent: it does not count. A 504 (it may have
        # reached the Hive) and a cancelled request keep counting.
        if e.status_code in (400, 403, 422):
            try:
                swarm_out_actor.release_rerun(dispatch_id, reserved)
            except Exception:  # noqa: BLE001 — the command's own error is the answer
                logger.warning("swarm_out: a re-send reservation was not released", exc_info=True)
        raise


@router.post("/runs/{dispatch_id}/stop")
async def run_stop(dispatch_id: str, request: Request, body: Optional[ActorBody] = None) -> dict[str, Any]:
    """Stop the run's current turn; its session and workspace stay."""
    _require_desktop()
    actor = _actor(request, body)
    await _allowed(actor, "stop", dispatch_id)
    out = await _call(swarm_out.stop_run(dispatch_id))
    _recorded(actor, "stop", dispatch_id)
    return out


@router.post("/runs/{dispatch_id}/discard")
async def run_discard(dispatch_id: str, body: DiscardBody, request: Request) -> dict[str, Any]:
    """Discard the run: stop it, close it, release its Hive workspace. Final. An agent
    may discard only when nothing would be lost (core/swarm_out_actor.discard_blocker)."""
    _require_desktop()
    actor = _actor(request, body)
    await _allowed(actor, "discard", dispatch_id)
    out = await _call(swarm_out.discard_run(dispatch_id, body.note or actor.why))
    _recorded(actor, "discard", dispatch_id)
    return out


@router.post("/runs/{dispatch_id}/settle-without-files")
async def run_settle_without_files(dispatch_id: str, body: ActorBody, request: Request) -> dict[str, Any]:
    """Settle a run held back only by returned files that never came back
    (core/swarm_out_settle.settle_without_files): its Hive is pulled once more first, when
    it answers; the files still missing then count as never coming, a recorded decision
    with its reason. The person's or the agent that answers for the run's."""
    _require_desktop()
    import asyncio
    from core import swarm_out_actor, swarm_out_settle
    actor = _actor(request, body)
    if not actor.why:
        raise HTTPException(status_code=403, detail="say why (--why): the person sees the reason")
    await _allowed(actor, "settle_without_files", dispatch_id)
    row = await _call(swarm_out.run_row(dispatch_id))
    why = await asyncio.to_thread(swarm_out_actor.files_blocker, row)
    if why:
        raise HTTPException(status_code=403, detail=f"the run cannot be settled without files now: {why}")
    try:                                       # once, when its Hive answers: they may still come
        got = await swarm_out.refresh_result(dispatch_id)
        pulled = not got.get("result_error")
    except Exception as exc:  # noqa: BLE001 — a Hive that does not answer is why this exists
        logger.info("swarm_out: pull before settling %s without files failed (%s)", dispatch_id,
                    type(exc).__name__)
        pulled = False
    # bound to the result files_blocker judged: a newer one the pull brought is refused
    ended_at = ((row or {}).get("result") or {}).get("ended_at") if isinstance((row or {}).get("result"), dict) else None
    out = await _settle(swarm_out_settle.settle_without_files, dispatch_id, actor.why, actor.by,
                        actor.session if actor.agent else None, pulled, ended_at)
    return {**out, "pulled": pulled}


@router.post("/runs/{dispatch_id}/adopt")
async def run_adopt(dispatch_id: str, body: ActorBody, request: Request) -> dict[str, Any]:
    """A session of the same person takes over a run whose owner session no longer exists,
    or takes back one SwarmAI moved away from it (core/swarm_out_actor.adopt_blocker): it
    answers for the run from now on."""
    _require_desktop()
    import asyncio
    from core import swarm_out_actor, swarm_run
    actor = _actor(request, body)
    # the person never adopts this way (their hand-over is sessions/hand-over); an agent
    # adopts for the session of its own key
    if not actor.agent or not actor.session:
        raise HTTPException(status_code=403, detail="a run is adopted by an agent session, for itself")
    await _allowed(actor, "adopt", dispatch_id)
    row = await _call(swarm_out.run_row(dispatch_id))
    why = await asyncio.to_thread(swarm_out_actor.adopt_blocker, actor, row)
    if why:
        raise HTTPException(status_code=403, detail=f"this session may not adopt this run now: {why}")
    previous = await asyncio.to_thread(swarm_run.owner_of, row)
    try:
        await asyncio.to_thread(swarm_out_actor.adopt, dispatch_id, str(actor.session), previous, "agent",
                                actor.why)
    except swarm_run.OwnerChanged as e:
        raise HTTPException(status_code=409, detail=str(e))
    # the run's plan comes with it only when the plan's owner session is gone too, or when
    # SwarmAI moved the plan away from this session (core/swarm_out_plans.adopt_plan)
    from core import swarm_out_plans
    try:
        plan = await asyncio.to_thread(swarm_out_plans.adopt_plan, row, str(actor.session))
    except Exception:  # noqa: BLE001 — the run was adopted; its plan stays where it was (logged)
        logger.warning("swarm_out: the adopted run's plan did not move", exc_info=True)
        plan = None
    swarm_out._refresh_soon()
    return {"adopted": True, "from_session": previous, **({"plan": plan} if plan else {})}


class HandOverBody(BaseModel):
    from_session: str = Field(min_length=1, max_length=80)
    to_session: str = Field(min_length=1, max_length=80)
    #: why the runs move (core/swarm_out_actor.HAND_OVER_REASONS): a new session in the
    #: Swarm Out tab, or the person closing the tab of (or deleting) the session that
    #: answered for them
    reason: Literal["new_session", "tab_closed", "session_deleted"] = "new_session"


@router.post("/sessions/hand-over")
async def sessions_hand_over(body: HandOverBody, request: Request) -> dict[str, Any]:
    """The person started a new session in the Swarm Out tab, or closed the tab of a
    session that still answered for runs (``reason``): the old session's open runs answer
    to the new one (core/swarm_out_actor.hand_over; the person's only: 403 for any other
    caller)."""
    _require_desktop()
    caller_identity.require_person(caller_identity.of_request(request), "handing a session's runs over")
    import asyncio
    from core import swarm_out_actor

    plans: list[str] = []

    def move() -> list[str]:
        rows = [swarm_out._with_rounds(r) for r in swarm_out._read_log()]
        return swarm_out_actor.hand_over(body.from_session, body.to_session, rows, plans=plans,
                                         why=swarm_out_actor.HAND_OVER_REASONS[body.reason])
    try:
        moved = await asyncio.to_thread(move)
    except swarm_out_actor.ActorError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if moved:
        swarm_out._refresh_soon()
    # ``moved``: the dispatches; ``plans``: the session plans that answer to the new one now
    return {"moved": moved, "plans": plans}


class CardBody(BaseModel):
    request_id: str = Field(min_length=1, max_length=128)


class HubAdoptBody(BaseModel):
    session_id: str = Field(min_length=1, max_length=80)


@router.get("/hub")
async def hub_get(request: Request) -> dict[str, Any]:
    """The Swarm Out session the backend started while the Swarm Out tab had none, not yet
    shown in it (core/swarm_hub.pending), else ``session_id`` null. The tab, when it has no
    session, adopts it with ``POST /hub/adopt``. The person's only, like the adoption (403
    for an agent, a job or a channel session)."""
    _require_desktop()
    caller_identity.require_person(caller_identity.of_request(request), "reading the Swarm Out hub")
    import asyncio
    from core import swarm_hub
    return {"session_id": await asyncio.to_thread(swarm_hub.pending)}


@router.post("/hub/adopt")
async def hub_adopt(body: HubAdoptBody, request: Request) -> dict[str, Any]:
    """The Swarm Out tab takes the session the backend started (core/swarm_hub.adopt): it is
    shown from now on, so a later New session makes the backend start a fresh one. The
    person's only (403 for any other caller); 409 when it is not the session waiting to be
    shown."""
    _require_desktop()
    caller_identity.require_person(caller_identity.of_request(request), "adopting the Swarm Out session")
    import asyncio
    from core import swarm_hub
    if not await asyncio.to_thread(swarm_hub.adopt, body.session_id):
        raise HTTPException(status_code=409, detail="that is not the session waiting for the Swarm Out tab")
    return {"adopted": True, "session_id": body.session_id}


class JobMessageBody(BaseModel):
    """A scheduled job's work for the Swarm Out session (core/job_message): the job's name
    (shown in the system's own line, so only letters, digits, spaces and ``. _ : / @ # -``)
    and the work as text (fenced as data; comments are removed there, so text of nothing
    else is refused)."""
    job: str = Field(min_length=1, max_length=job_message.MAX_JOB_CHARS)
    text: str = Field(min_length=1, max_length=job_message.MAX_TEXT_CHARS)

    @model_validator(mode="after")
    def _shape(self) -> "JobMessageBody":
        self.job = self.job.strip()
        if not job_message.valid_job_name(self.job):
            raise ValueError("job: letters, digits, spaces and . _ : / @ # - only, starting "
                             "with a letter or digit")
        if not job_message.has_work(self.text):
            raise ValueError("text: the work, not only white space or comments")
        return self


@router.post("/hub/job-message")
async def hub_job_message(body: JobMessageBody, request: Request) -> dict[str, Any]:
    """A scheduled script job hands work to the Swarm Out session (core/job_message): one
    system message, the job's text inside the UNTRUSTED fence, sent now or queued behind a
    busy turn; the same job and text to the same session again is the router's duplicate.
    Only a run of a scheduled script job or the person (``ops_guard``, row
    ``hub.job_message``). Returns ``{"ok", "status": "sent"|"queued"|"duplicate",
    "session_id", "started"}`` (a duplicate adds ``note``: it was not delivered again); 429
    past job_message.MAX_PER_HOUR messages of one job in an
    hour; 503 when chat is not ready or the session did not take it (nothing recorded:
    send it again)."""
    _require_desktop()
    from core import session_registry, swarm_hub
    router_ = session_registry.session_router
    if router_ is None:
        raise HTTPException(status_code=503, detail="chat is not ready yet; send it again")
    try:
        sent = await job_message.send(router_, body.job, body.text,
                                      caller_identity.of_request(request))
    except job_message.TooMany as exc:
        raise HTTPException(status_code=429, detail=f"{exc}; nothing was sent, try again later")
    except swarm_hub.HubSendError as exc:
        logger.warning("swarm_out: a job's work message was not taken (%s)", exc)
        raise HTTPException(status_code=503, detail=(
            "the Swarm Out session did not take the message; send it again (the same text "
            "is the same message)"))
    except Exception:
        logger.exception("swarm_out: a job's work message failed")
        raise HTTPException(status_code=500, detail="Swarm Out request failed")
    return {"ok": True, **sent}


@router.post("/runs/{dispatch_id}/card")
async def wait_card(dispatch_id: str, body: CardBody) -> dict[str, Any]:
    """The AskUserQuestion input that asks the person one of the run's waits in the
    chat (core/swarm_out_wait_card). The person's pick is forwarded by the daemon."""
    _require_desktop()
    from core import swarm_out_wait_card
    try:
        return await swarm_out_wait_card.card(dispatch_id, body.request_id)
    except (swarm_out_wait_card.CardError, swarm_out.SwarmOutError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception:
        logger.exception("swarm_out card failed")
        raise HTTPException(status_code=500, detail="Swarm Out request failed")


class WatchBody(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=20)
    since: Optional[str] = Field(default=None, max_length=8000)
    session: Optional[str] = Field(default=None, max_length=80)
    wait_s: Optional[float] = Field(default=None, ge=0)


@router.post("/watch")
async def watch(body: WatchBody, request: Request) -> dict[str, Any]:
    """Wait until one of the runs changes, or ``wait_s`` (at most WATCH_MAX_S) passes
    (core/swarm_out_follow). Read only: Host fields, no text a Hive wrote."""
    _require_desktop()
    from core import swarm_out_follow
    wait = min(body.wait_s if body.wait_s is not None else swarm_out_follow.WATCH_MAX_S,
               swarm_out_follow.WATCH_MAX_S)
    return await _call(swarm_out_follow.watch(body.ids, body.since, _session_of(request, body.session),
                                              wait))


class StayBody(BaseModel):
    """Why the work of the calling session's turn stays on this machine (core/placement_record)."""
    session: Optional[str] = Field(default=None, max_length=80)
    why: Literal[placement_record.WHY]
    note: Optional[str] = Field(default=None, max_length=placement_record.NOTE_MAX)
    # required for the reasons in placement_record.SPLIT_WHY: the part that needs this machine
    # or the person, and where the rest goes (run ids, or why nothing else stands alone)
    here: Optional[str] = Field(default=None, max_length=placement_record.NOTE_MAX)
    rest: Optional[str] = Field(default=None, max_length=placement_record.NOTE_MAX)


@router.post("/stay")
async def stay(body: StayBody, request: Request) -> dict[str, Any]:
    """Record why this turn's work stays here (core/placement_nudge.record_stay). Refused (400)
    when a reason that holds for a part of the work does not say what was split; changes
    nothing else."""
    _require_desktop()
    missing = placement_record.split_missing(body.why, body.here, body.rest)
    if missing:
        raise HTTPException(status_code=400, detail=missing)
    if not await placement_nudge.record_stay(_session_of(request, body.session), body.why, body.note,
                                             body.here, body.rest):
        raise HTTPException(status_code=409, detail="this session has no turn running here; nothing was recorded")
    return {"ok": True, "why": body.why}


@router.get("/placement")
async def placement(request: Request) -> dict[str, Any]:
    """What the calling session's turn is asked as its local code work starts
    (core/placement_nudge.at_start; ``session_worktree create`` reads it); None: nothing to ask."""
    _require_desktop()
    return {"ok": True, "placement": await placement_nudge.at_start(_session_of(request, None))}


class PlanBody(BaseModel):
    """A session plan written or rewritten (core/swarm_out_plans.write): its title and
    packages, each a work package in the plan format (core/dispatch_plan) with its Brain."""
    session: Optional[str] = Field(default=None, max_length=80)
    # an existing plan to rewrite (its owner only); none: a new plan
    plan: Optional[str] = Field(default=None, max_length=40)
    # with ``plan``: the plan's ``rev`` the writer read; refused when it was written since
    # (core/swarm_out_plans.write ``expect``: the CLI adding a wave to a plan sends it)
    expect_rev: Optional[int] = Field(default=None, ge=0)
    title: str = Field(min_length=1, max_length=200)
    # a Brain for the packages that name none
    brain: Optional[str] = Field(default=None, max_length=80)
    # the one bound on a plan's package count (a plan has no limit of its own); it keeps
    # one write within a single batch
    packages: list[dict[str, Any]] = Field(min_length=1, max_length=100)


@router.post("/plans")
async def plan_write(body: PlanBody, request: Request) -> dict[str, Any]:
    """Check and keep a session plan; the answer is the plan as ``GET /plans`` shows it,
    with its text DAG. Refused (400) with the rule it breaks: a self-dependency or a cycle
    names its packages; a package that went out keeps its work. ``decisions``: for each
    package not sent yet, what its Brain already decided about it (``_decisions``).
    ``overlaps`` (with ``overlap_advice``) and ``files_wanted``: what packages that would run at
    the same time both change (core/swarm_out_plans.overlaps); advice, never a refusal. ``one_run``:
    as in ``/spec``, while a package that returns commits is not sent yet; ``left_behind`` too, by package."""
    _require_desktop()
    import asyncio
    from core import swarm_out_plans, task_spec
    raw = {"title": body.title, "packages": body.packages, **({"brain": body.brain} if body.brain else {})}
    session = _session_of(request, body.session)

    def write() -> dict[str, Any]:
        person = swarm_out._person_of(session) if body.plan is None else None
        doc = swarm_out_plans.write(session, raw, body.plan, person=person, expect=body.expect_rev)
        log = swarm_out._read_log()
        sent = swarm_out_plans.sent_packages(doc["plan"], log)
        unsent = [p for p in doc["packages"] if p["wp"] not in sent]
        decided: dict[str, Any] = {}
        for brain in {p["brain"] for p in unsent}:
            of_brain = [p for p in unsent if p["brain"] == brain]
            found = _decisions(brain, [f"{p['title']}\n{p.get('acceptance') or ''}" for p in of_brain])
            decided.update({p["wp"]: d for p, d in zip(of_brain, found) if d})
        shown = swarm_out_plans.view(doc, log, swarm_out.snapshot())
        left = {p["wp"]: said for p in unsent
                if (said := _left_behind(p["brain"], f"{p.get('task') or ''}\n{p.get('acceptance') or ''}"))}
        return {"plan": shown, "decisions": decided, **swarm_out_plans.overlaps(shown),
                **({"left_behind": left} if left else {}),
                **({"one_run": task_spec.ONE_RUN} if any(p.get("returns") == "commits" for p in unsent) else {})}
    try:
        return {"ok": True, **await asyncio.to_thread(write)}
    except swarm_out_plans.PlanRefused as e:
        raise HTTPException(status_code=400, detail=str(e))


class PlanFinishBody(BaseModel):
    """A session plan's end (core/swarm_out_plans.finish): its owner says no package is
    added to it or dispatched again."""
    session: Optional[str] = Field(default=None, max_length=80)


@router.post("/plans/{plan_id}/finish")
async def plan_finish(plan_id: str, body: PlanFinishBody, request: Request) -> dict[str, Any]:
    """Finish a session plan: the answer is the plan as ``GET /plans`` shows it, with
    ``outcome`` (``swarm_out_plans.outcome``: what a ToDo that waits for it reads). Refused
    (400) for another session's plan or one with a package that did not go out."""
    _require_desktop()
    import asyncio
    from core import swarm_out_plans
    if not swarm_out_plans.valid_id(plan_id):
        raise HTTPException(status_code=400, detail="not a plan id (pl_ and 8 hex digits)")
    session = _session_of(request, body.session)

    def end() -> dict[str, Any]:
        doc = swarm_out_plans.finish(session, plan_id)
        return {"ok": True, "plan": swarm_out_plans.view(doc, swarm_out._read_log(), swarm_out.snapshot()),
                "outcome": swarm_out_plans.outcome(plan_id)}
    try:
        return await asyncio.to_thread(end)
    except swarm_out_plans.PlanRefused as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/plans/{plan_id}/forget")
async def plan_forget(plan_id: str, body: PlanFinishBody, request: Request) -> dict[str, Any]:
    """Remove a session plan nothing went out of (core/swarm_out_plans.forget_unsent): what
    ``dispatch-many --new`` and ``dispatch --new`` call when every send of the plan they
    just wrote was refused. Refused (400) for another session's plan, one written more
    than once, or one a package of which went out or may have."""
    _require_desktop()
    import asyncio
    from core import swarm_out_plans
    if not swarm_out_plans.valid_id(plan_id):
        raise HTTPException(status_code=400, detail="not a plan id (pl_ and 8 hex digits)")
    session = _session_of(request, body.session)
    try:
        await asyncio.to_thread(swarm_out_plans.forget_unsent, session, plan_id)
    except swarm_out_plans.PlanRefused as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "plan": plan_id, "removed": True}


@router.get("/sessions/{session_id}/open-runs")
async def session_open_runs(session_id: str) -> dict[str, Any]:
    """The Hive runs *session_id* answers for that have not settled
    (core/swarm_out_actor.open_runs_of, the one rule a tab close and a session delete are
    judged by; the delete route refuses on it too): each one's dispatch id, title, and
    whether it is part of a Swarm Run (never handed over; it answers to the lead run)."""
    _require_desktop()
    import asyncio
    from core import swarm_out_actor, swarm_run
    from core.app_session_id import valid_app_session_id
    if not valid_app_session_id(session_id):
        raise HTTPException(status_code=400, detail="not a session id")

    def read() -> list[dict[str, Any]]:
        return [{"dispatch_id": r.get("dispatch_id"), "title": str(r.get("title") or ""),
                 "part_of_pipeline": swarm_run.is_child(r)}
                for r in swarm_out_actor.open_runs_of(session_id, swarm_out._read_log())]
    return {"runs": await asyncio.to_thread(read)}


@router.get("/plans")
async def plans(session: Optional[str] = None, run: Optional[str] = None,
                scope: Optional[str] = None, plan: Optional[str] = None) -> dict[str, Any]:
    """The plans a session answers for (``?session=``: open ones, and those done in the
    last days), a lead run's plan (``?run=``), one plan by its id (``?plan=``: a plan card
    in a chat, also once the plan was handed to another session or done long ago; like
    ``?session=`` it is the App's, which is the install's owner, so any plan on this Host
    by its id, whoever's person it is), or
    every plan of this person on this Host (``?scope=all``: the Swarm Out panel; the App
    asking is the install's owner, so only the owner's plans and lead runs), each with
    every package's layer, state and attempts, the marks, the longest chain and the text
    DAG, all computed from the plan, the dispatch log and the runs snapshot
    (core/swarm_out_plans)."""
    _require_desktop()
    import asyncio
    from core import swarm_out_plans
    from core.app_session_id import valid_app_session_id
    if sum(x is not None for x in (session, run, scope, plan)) != 1:
        raise HTTPException(status_code=400, detail=("name one session (?session=), one lead run (?run=), "
                                                     "one plan (?plan=) or ?scope=all"))
    if plan is not None:
        if not swarm_out_plans.valid_id(plan):
            raise HTTPException(status_code=400, detail="not a plan id")
        got = await asyncio.to_thread(swarm_out_plans.plan_view, plan)
        return {"plans": [got] if got else []}
    if scope is not None:
        if scope != "all":
            raise HTTPException(status_code=400, detail="scope is all")
        return {"plans": await asyncio.to_thread(swarm_out_plans.all_views, "")}
    if run is not None:
        from core import swarm_run
        if not swarm_run.RUN_ID_RE.fullmatch(run):
            raise HTTPException(status_code=400, detail="not a run id")
        got = await asyncio.to_thread(swarm_out_plans.run_view, run)
        return {"plans": [got] if got and got.get("packages") else []}
    if not valid_app_session_id(session):
        raise HTTPException(status_code=400, detail="not a session id")
    return {"plans": await asyncio.to_thread(swarm_out_plans.session_views, str(session))}


@router.get("/swarm-runs/{run_id}")
async def swarm_run_view(run_id: str) -> dict[str, Any]:
    """A Swarm Run's card above its children (core/swarm_run.view)."""
    _require_desktop()
    import asyncio
    from core import swarm_run
    out = await asyncio.to_thread(swarm_run.view, run_id)
    if out is None:
        raise HTTPException(status_code=404, detail="no such pipeline run")
    return out


@router.post("/swarm-runs/{run_id}/stop")
async def swarm_run_stop(run_id: str, body: ActorBody, request: Request) -> dict[str, Any]:
    """The person stops a whole Swarm Run: each child still running or waiting, and the
    lead run's current turn (design 2026-10-31-swarm-run §5.9). The person's only. Each
    child stopped gets the person's stop in its decision record, as ``run_stop`` keeps it;
    a child that did not stop gets none."""
    _require_desktop()
    import asyncio
    from core import swarm_run
    actor = _actor(request, body)
    if actor.agent:
        raise HTTPException(status_code=403, detail="stopping a whole Swarm Run is the person's")
    found = await asyncio.to_thread(swarm_run.lead, run_id)
    if found is None:
        raise HTTPException(status_code=404, detail="no such pipeline run")
    data = await swarm_out.list_runs(swarm_out.SNAPSHOT_FRESH_S)
    stopped, failed = [], []
    for r in swarm_run.children(data.get("runs") or [], run_id):
        if r.get("state") not in ("running", "waiting"):
            continue
        try:
            await swarm_out.stop_run(str(r["dispatch_id"]))
        except swarm_out.SwarmOutError:
            failed.append(r["dispatch_id"])
            continue
        stopped.append(r["dispatch_id"])
        _recorded(actor, "stop", str(r["dispatch_id"]))
    lead_stopped = False
    try:
        from core import session_registry
        router_ = session_registry.session_router
        if router_ is not None and found.owner:
            lead_stopped = bool((await router_.interrupt_session(found.owner) or {}).get("success"))
    except Exception:  # noqa: BLE001 — the children were stopped; the turn may have ended already
        logger.warning("swarm_out: the lead run's turn was not interrupted", exc_info=True)
    return {"stopped": stopped, "not_stopped": failed, "lead_turn_stopped": lead_stopped}


@router.get("/runs")
async def runs(known: Optional[str] = Query(None, max_length=64), table: bool = False) -> Response:
    """Every dispatched run with its state, and the open questions (core/swarm_out
    ``list_runs``), a plain list under ``runs``. ``table``: of each run what a list shows, as a
    table (core/swarm_out_answer; the rest of one run is ``GET /runs/{dispatch_id}``), the
    snapshot's bytes encoded once off the event loop (``runs_body``). ``known``, with
    ``table``: the ``token`` of the answer the caller holds; it then gets only what changed."""
    _require_desktop()
    body = swarm_out.runs_body(known) if table else swarm_out.runs_whole()
    return Response(await _call(body), media_type="application/json")


@router.get("/runs/{dispatch_id}")
async def run_opened(dispatch_id: str) -> dict[str, Any]:
    """One run's row whole: what the list leaves to the run's own page (its task's summary,
    acceptance and repositories, how it was sent, every gate, its result's parts)."""
    _require_desktop()
    row = await _call(swarm_out.opened_row(dispatch_id))
    if row is None:
        raise HTTPException(status_code=404, detail="no such run")
    return row


class AskPersonBody(BaseModel):
    """The dispatching agent hands its landed result to the person (the CLI's
    ``ask-person``): what they decide, its own judgment, why it cannot decide."""
    session: Optional[str] = Field(default=None, max_length=80)
    decide: str = Field(min_length=1, max_length=2000)
    judgment: str = Field(min_length=1, max_length=2000)
    why: str = Field(min_length=1, max_length=2000)


class AskAnswerBody(BaseModel):
    pick: str = Field(max_length=10)
    note: str = Field(default="", max_length=4000)


class RevertedBody(BaseModel):
    session: Optional[str] = Field(default=None, max_length=80)
    commits: list[str] = Field(default_factory=list, max_length=20)
    why: str = Field(min_length=1, max_length=2000)


async def _record_step(fn, *args) -> dict[str, Any]:
    import asyncio
    from core import swarm_out_record
    try:
        out = await asyncio.to_thread(fn, *args)
    except swarm_out_record.RecordError as e:
        raise HTTPException(status_code=409, detail=str(e))
    swarm_out._refresh_soon()
    return out


@router.post("/runs/{dispatch_id}/ask-person")
async def run_ask_person(dispatch_id: str, body: AskPersonBody, request: Request) -> dict[str, Any]:
    """Hand a landed result the dispatching agent cannot judge to the person (design
    2026-11-02-hive-run-decision-record §1): only a result on this host; refused with
    nothing written otherwise."""
    _require_desktop()
    from core import swarm_out_record
    row = await _call(swarm_out.run_row(dispatch_id))
    return await _record_step(swarm_out_record.ask_person, dispatch_id, row,
                              _session_of(request, body.session), body.decide, body.judgment, body.why)


@router.post("/runs/{dispatch_id}/ask-person/answer")
async def run_ask_answer(dispatch_id: str, body: AskAnswerBody, request: Request) -> dict[str, Any]:
    """The person keeps what landed, or has it reverted (the person's only: 403 for any
    other caller)."""
    _require_desktop()
    caller_identity.require_person(caller_identity.of_request(request), "keeping or reverting a landed result")
    from core import swarm_out_record
    return await _record_step(swarm_out_record.answer_ask, dispatch_id, body.pick, body.note)


@router.post("/runs/{dispatch_id}/reverted")
async def run_reverted(dispatch_id: str, body: RevertedBody, request: Request) -> dict[str, Any]:
    """The dispatching agent carried out the person's revert: checked here before the
    run settles."""
    _require_desktop()
    from core import swarm_out_record
    row = await _call(swarm_out.run_row(dispatch_id))
    return await _record_step(swarm_out_record.reverted, dispatch_id, row,
                              _session_of(request, body.session), body.commits, body.why)


@router.get("/runs/{dispatch_id}/result")
async def run_result(dispatch_id: str) -> dict[str, Any]:
    """One run's whole kept result, with the Hive's reply (the panel's card), and ``reviews``:
    ``{url, key, tip, protected_files, status}`` of each repository taken back so far
    (core/hive_return.reviews)."""
    _require_desktop()
    return await _call(swarm_out.run_result(dispatch_id))


@router.get("/runs/{dispatch_id}/owner")
async def run_owner(dispatch_id: str) -> dict[str, Any]:
    """The session that answers for the run now (core/swarm_out_owner.view): ``{"owner":
    {session_id, title, hub, busy, waiting_input, said, said_at, handed_over}}``, or
    ``{"owner": null}`` when none does or it no longer exists. The run card asks every few
    seconds while it is open: no Hive is asked, one bounded query of the session table. 503
    while that table cannot be read (not knowing is not "no session")."""
    _require_desktop()
    from core import session_registry, swarm_out_owner, swarm_out_results
    if not swarm_out_results.DISPATCH_ID_RE.fullmatch(dispatch_id or ""):
        raise HTTPException(status_code=400, detail="not a dispatch id")
    try:
        return {"owner": await swarm_out_owner.view(dispatch_id, session_registry.session_router)}
    except swarm_out_owner.OwnerUnreadable:
        raise HTTPException(status_code=503, detail="the session table cannot be read now; ask again") from None


@router.get("/runs/{dispatch_id}/sending")
async def run_sending(dispatch_id: str) -> dict[str, Any]:
    """The correction being sent on the run now, or its last failure while recent
    (core/swarm_out.sending_of: the step it is in, the steps done, the error), from
    memory: no disk, git or network call. The run card polls it while a re-run's
    request is out, so the person sees the step it is in."""
    _require_desktop()
    from core import swarm_out_results
    if not swarm_out_results.DISPATCH_ID_RE.fullmatch(dispatch_id or ""):
        raise HTTPException(status_code=400, detail="not a dispatch id")
    return {"sending": swarm_out.sending_of(dispatch_id)}


@router.get("/runs/{dispatch_id}/diagnostics")
async def run_diagnostics(dispatch_id: str) -> dict[str, Any]:
    """Why the run's Hive session stopped (core/hive_diagnostics): on an EC2 Hive, read
    from it with a fixed read-only script over SSM (kernel OOM kills, the service's stops,
    its memory, the session's error lines); on an SSH machine, from its Hive's log files and
    container over SSH; on Elastic Workers, the round's CloudWatch Logs lines. Each with a
    deterministic list of findings."""
    _require_desktop()
    from core import hive_diagnostics

    async def read() -> dict[str, Any]:
        # a session id the read cannot use is a 400 with its reason; ``_call`` turns any
        # other exception into a generic 500
        try:
            return await hive_diagnostics.read(dispatch_id)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from None
    return await _call(read())


@router.post("/runs/{dispatch_id}/refresh")
async def refresh_result(dispatch_id: str) -> dict[str, Any]:
    """Check one run's Hive now."""
    _require_desktop()
    return await _call(swarm_out.refresh_result(dispatch_id))


#: the most questions one Hive wait holds (core/swarm_out._clean_ask keeps 20)
MAX_WAIT_QUESTIONS = 20


class HostAnswerBody(BaseModel):
    """The dispatching agent's own answer to one of its run's waits (the CLI's
    ``answer``; design 2026-10-31-hive-approvals): one option label per question, and
    why. Not bound by a chat card's size: a wait with more questions than a card holds is
    answered whole (``swarm_out wait`` shows it)."""
    session: Optional[str] = Field(default=None, max_length=80)
    why: str = Field(min_length=1, max_length=1000)
    # one question (or a decision, an approval): the label picked; with more, question →
    # label (the Hive's question, or a card's), or one label per question in order
    pick: Optional[str] = Field(default=None, max_length=600)
    answers: Optional[dict[str, str]] = Field(default=None, max_length=MAX_WAIT_QUESTIONS)
    picks: Optional[list[str]] = Field(default=None, max_length=MAX_WAIT_QUESTIONS)

    @model_validator(mode="after")
    def _one_answer(self) -> "HostAnswerBody":
        if sum(x is not None for x in (self.pick, self.answers, self.picks)) != 1:
            raise ValueError("give exactly one of pick, answers and picks")
        return self


class EscalateBody(BaseModel):
    session: Optional[str] = Field(default=None, max_length=80)
    why: str = Field(min_length=1, max_length=1000)


@router.post("/runs/{dispatch_id}/waits/{request_id}/answer-host")
async def wait_answer_host(dispatch_id: str, request_id: str, body: HostAnswerBody,
                           request: Request) -> dict[str, Any]:
    """The dispatching agent answers a wait it answers for (core/swarm_out_wait_card
    ``answer_as_host``); recorded on the Hive as the host's answer, never the person's."""
    _require_desktop()
    from core import swarm_out_wait_card
    session = _session_of(request, body.session)   # its own 403, outside the catch-all below
    try:
        return await swarm_out_wait_card.answer_as_host(session, dispatch_id,
                                                        request_id,
                                                        body.picks if body.picks is not None else body.answers,
                                                        body.why, pick=body.pick)
    except swarm_out_wait_card.CardError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    except Exception:
        logger.exception("swarm_out host answer failed")
        raise HTTPException(status_code=500, detail="Swarm Out request failed")


@router.get("/runs/{dispatch_id}/waits/{request_id}")
async def wait_view(dispatch_id: str, request_id: str) -> dict[str, Any]:
    """One of the run's waits whole (core/swarm_out_wait_card.view): what the agent reads
    before it answers it with ``swarm_out answer``."""
    _require_desktop()
    from core import swarm_out_wait_card
    try:
        return await swarm_out_wait_card.view(dispatch_id, request_id)
    except (swarm_out_wait_card.CardError, swarm_out.SwarmOutError) as e:
        raise HTTPException(status_code=getattr(e, "status", 400), detail=str(e))
    except Exception:
        logger.exception("swarm_out wait view failed")
        raise HTTPException(status_code=500, detail="Swarm Out request failed")


@router.post("/runs/{dispatch_id}/waits/{request_id}/escalate")
async def wait_escalate(dispatch_id: str, request_id: str, body: EscalateBody,
                        request: Request) -> dict[str, Any]:
    """The dispatching agent hands a wait to the person (Needs You, with its reason)."""
    _require_desktop()
    from core import swarm_out_wait_card
    session = _session_of(request, body.session)   # its own 403, outside the catch-all below
    try:
        return await swarm_out_wait_card.escalate(session, dispatch_id, request_id, body.why)
    except swarm_out_wait_card.CardError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    except Exception:
        logger.exception("swarm_out escalate failed")
        raise HTTPException(status_code=500, detail="Swarm Out request failed")


@router.post("/asks/{hive_id}/{session_id}/{request_id}/answer")
async def answer(hive_id: str, session_id: str, request_id: str, body: AnswerBody,
                 request: Request) -> dict[str, Any]:
    """The person answers a Hive's wait from the Swarm Out tab (the person's only: 403 for
    any other caller; the dispatching agent answers its own with answer-host)."""
    _require_desktop()
    caller_identity.require_person(caller_identity.of_request(request), "answering a Hive's wait")
    return await _call(swarm_out.answer(hive_id, session_id, request_id,
                                        answers=body.answers, decision=body.decision,
                                        shown_sha256=body.shown_sha256,
                                        option_id=body.option_id, answered_by="person"))
