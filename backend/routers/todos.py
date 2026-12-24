"""ToDo/Signal API endpoints for incoming work item management.

This module provides CRUD endpoints for ToDo entities (displayed as "Signals"
in the UI). ToDos represent incoming work items in the Daily Work Operating Loop.

Includes lifecycle management endpoints:
- Quick-action ``/mark-handled`` and ``/mark-cancelled`` for frontend buttons
- Session binding ``/bind-todo`` for drag-to-chat auto-completion

Requirements: 6.1-6.8
"""
import json
from core import executors
import logging
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from schemas.todo import (
    ToDoCreate,
    ToDoUpdate,
    ToDoResponse,
    ToDoStatus,
)
from core.todo_manager import todo_manager
from database import db  # Still needed for session metadata update in bind-session

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("", response_model=list[ToDoResponse])
async def list_todos(
    workspace_id: Optional[str] = Query(None, description="Filter by workspace ID"),
    status: Optional[ToDoStatus] = Query(None, description="Filter by status"),
    limit: int = Query(50, ge=1, le=1000, description="Maximum number of results (cap aligned to todo_manager.list's min(limit,1000) authority; the Flow board fetches 500 to derive zones client-side)"),
    offset: int = Query(0, ge=0, description="Number of results to skip"),
):
    """List all ToDos with optional filtering and pagination.

    Requirement 6.1: GET /api/todos with workspace_id and status filters.
    Requirement 6.8: Support pagination with limit/offset parameters.
    """
    todos = await todo_manager.list(
        workspace_id=workspace_id,
        status=status,
        limit=limit,
        offset=offset,
    )
    return todos


@router.post("", response_model=ToDoResponse, status_code=201)
async def create_todo(data: ToDoCreate, request: Request):
    """Create a new ToDo.

    Requirement 6.2: POST /api/todos to create a new ToDo. Every create passes the
    admission checks (core/todo_admission; 400 with what is missing): the person's own
    (the app's form, a click: ``caller_identity.speaks_for_person``) needs a priority and
    an owner; any other caller writes as a model (the radar skill's CLI included) and also
    gives the reasons and the work packet.
    """
    from core import caller_identity
    by_person = caller_identity.speaks_for_person(caller_identity.of_request(request))
    try:
        todo = await todo_manager.create(data, by_person=by_person)
        return todo
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ── ToDo flow-closure History (run_d28de5fd) ────────────────────────────────
# NOTE: these STATIC paths MUST be declared BEFORE the dynamic /{todo_id} route,
# or FastAPI matches "history" as a todo_id. Order is load-bearing.

def _load_archive_rows() -> list[dict]:
    """Read cold rows from todo-archive.jsonl (written by purge before hard-delete).
    Sync file I/O — callers wrap in asyncio.to_thread. Missing file → []."""
    import json as _json
    from jobs.paths import SWARMWS
    archive = SWARMWS / "Knowledge" / "Archives" / "todo-archive.jsonl"
    if not archive.exists():
        return []
    rows: list[dict] = []
    try:
        for line in archive.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                try:
                    rows.append(_json.loads(line))
                except _json.JSONDecodeError:
                    continue
    except OSError:
        return []
    return rows


@router.get("/history")
async def list_todo_history(
    limit: int = Query(500, ge=1, le=2000),
    window_days: Optional[int] = Query(None, ge=1, le=3650),
    include_archive: bool = Query(True),
):
    """History view — DB recent rows (bypassing the list() soft-filter) merged with
    cold archive rows. Most-recent-first, absolute timestamps (Gate-1 E)."""
    import asyncio
    db_rows = await db.todos.list_history(limit=limit, window_days=window_days)
    archive_rows = (
        await executors.run_nav(_load_archive_rows) if include_archive else []
    )
    # Dedup by id (DB is authoritative over an older archived copy)
    seen = {r["id"] for r in db_rows if r.get("id")}
    merged = list(db_rows) + [r for r in archive_rows if r.get("id") not in seen]
    merged.sort(key=lambda r: r.get("updated_at") or "", reverse=True)
    return {"todos": merged[:limit], "count": len(merged)}


class FollowupDispatched(BaseModel):
    dispatch_id: str = Field(..., pattern=r"^so_[0-9a-f]{12}$")


@router.post("/followups/{followup_id}/dispatched")
async def followup_dispatched(followup_id: str, body: FollowupDispatched, request: Request):
    """A Swarm Out dispatch carries follow-up *followup_id* (``swarm_out dispatch
    --followup``): its chain level is recorded on the dispatch (core/todo_followups.link),
    so work that run leaves again comes back one level higher. Any session but a restricted
    one; ``ok: false`` with the reason for an unknown follow-up or one already dispatched
    ``MAX_DISPATCHES`` times (each new dispatch of a follow-up is recorded)."""
    import asyncio
    from core import caller_identity, todo_followups
    caller = caller_identity.of_request(request)
    if caller.restricted:
        raise HTTPException(status_code=403, detail="a restricted session cannot link a follow-up")
    return await asyncio.to_thread(todo_followups.link, followup_id, body.dispatch_id)


#: what only the person changes through PUT: closing or reopening (status), who a ToDo
#: belongs to (source_type decides whether Swarm may close it on a fact, owner who must act
#: on it) and what closes it
_PERSON_FIELDS = ("status", "source_type", "done_when", "owner")


@router.put("/{todo_id}", response_model=ToDoResponse)
async def update_todo(todo_id: str, data: ToDoUpdate, request: Request):
    """Update an existing ToDo.

    Requirement 6.4: PUT /api/todos/{id} to update a ToDo. A change of ``status``,
    ``source_type`` or ``done_when`` is the person's only (403 for anyone else): an agent
    reports work done through ``/suggest-done``, which attaches a condition. A date
    condition is given when the ToDo is made, never by PUT (400).
    """
    from core import caller_identity
    if any(getattr(data, f) is not None for f in _PERSON_FIELDS):
        caller_identity.require_person(caller_identity.of_request(request),
                                       "changing a ToDo's status, owner or condition")
    try:
        todo = await todo_manager.update(todo_id, data)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not todo:
        raise HTTPException(status_code=404, detail=f"ToDo {todo_id} not found")
    return todo


class SuggestDoneRequest(BaseModel):
    note: str = Field(..., min_length=1, max_length=2000)
    #: the fact the work waits for (core/todo_conditions): checked now and by the sweep
    done_when: Optional[dict] = None
    #: what shows the work is done (core/todo_close_judge.parse_evidence), for the judge
    evidence: Optional[list[str]] = Field(default=None, max_length=12)


@router.post("/{todo_id}/suggest-done")
async def suggest_done(todo_id: str, request: SuggestDoneRequest, http: Request):
    """Something other than the person (an agent, the dispatch conductor) says this ToDo's
    work is done.

    Without ``done_when`` it is a claim for the close judge (core/todo_close_judge.claim):
    its ``evidence`` (commit, Swarm Out run, file, or a ToDo it duplicates) must resolve,
    then an independent sealed session judges it against the ToDo's acceptance and the
    deterministic shell closes it only on a ``close`` verdict whose evidence resolves
    again; ``not_done`` and ``needs_person`` are recorded on the ToDo. Answers ``{"judging":
    true}`` at once; ``GET /{id}/close-judge`` reads the result. 400 for evidence that is
    missing or does not resolve, 409 for a ToDo that is closed, in review, being judged or
    judged not done too often, 404 for none, 403 for a restricted session (one a non-owner
    drives) or no caller. A model's word never closes a ToDo.

    With ``done_when`` (a completion condition, core/todo_conditions) the note is kept and
    the condition is attached and checked at once: when the fact already holds, a ToDo Swarm
    made is closed with the evidence (``closed``) and the person's own goes to their review
    (``moved``); otherwise the ToDo waits for the fact (``waiting``), which the ToDo sweep
    checks from then on. No judge runs: a fact is no agent's word. 400 for a condition that
    cannot be used, or a date (a date only lapses a ToDo, and is given when it is made)."""
    from core import caller_identity, todo_close_judge, todo_conditions
    caller = caller_identity.of_request(http)
    if caller.restricted or caller.kind == "none":
        # a session someone else drives (a channel's non-owner) or no caller: it cannot
        # claim the person's ToDo done, nor attach what closes it
        raise HTTPException(status_code=403, detail="this caller cannot report a ToDo done")
    if not await todo_manager.get(todo_id):
        raise HTTPException(status_code=404, detail=f"ToDo {todo_id} not found")
    if request.done_when is None:
        claimant = f"{caller.kind}:{caller.id or ''}"
        try:
            out = await todo_close_judge.claim(todo_id, request.evidence or [], request.note,
                                               claimant=claimant)
        except todo_close_judge.ClaimRefused as e:
            raise HTTPException(status_code=e.status, detail=str(e)) from None
        return {"todo_id": todo_id, "moved": False, **out}
    try:
        cond = todo_conditions.parse(request.done_when, new=True)
        todo_conditions.attachable(cond)
    except todo_conditions.ConditionError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not await todo_manager.attach_condition(todo_id, cond, request.note):
        return {"todo_id": todo_id, "moved": False}
    result = await todo_conditions.check_one(todo_id)
    return {"todo_id": todo_id, "moved": result in ("closed", "suggested"),
            "closed": result == "closed", "waiting": result not in ("closed", "suggested"),
            "done_when": cond}


@router.get("/{todo_id}/close-judge")
async def close_judge_state(todo_id: str):
    """The close judge's record of a ToDo (core/todo_close_judge.state_of): ``state``
    (``judging`` while a judgment runs, ``done`` after), ``rounds`` and the ``last`` verdict;
    with the ToDo's status, review state and ``closed_by``."""
    from core import todo_close_judge
    row = await db.todos.get(todo_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"ToDo {todo_id} not found")
    from core.todo_conditions import loads_stored
    return {"todo_id": todo_id, "status": row.get("status"), "review_state": row.get("review_state"),
            "closed_by": loads_stored(row.get("closed_by")), **todo_close_judge.state_of(row)}


class CloseOnWordsRequest(BaseModel):
    """An agent cancels or deletes a ToDo because the person said so this turn."""
    status: str = Field(..., pattern=r"^(cancelled|deleted)$")
    said: str = Field(..., min_length=1, max_length=600)


@router.post("/{todo_id}/close-on-words")
async def close_on_words(todo_id: str, body: CloseOnWordsRequest, request: Request):
    """Cancel or delete a ToDo on the person's own words of this turn (design §4: a delete
    or the person's close only when their words ask for it): ``said`` must be whole
    sentences of the latest message the person wrote in the calling session
    (core/person_words, as ``knowledge_withdraw`` checks them). Only an agent session
    that is not restricted may ask (403 otherwise; the person uses the app's own buttons);
    400 for words that are not theirs; 404 for no ToDo; 409 for one already closed."""
    from core import caller_identity, person_words
    caller = caller_identity.of_request(request)
    if caller.kind != "agent" or not caller.id or caller.restricted:
        raise HTTPException(status_code=403, detail="only an agent session asks with the person's words")
    said = body.said.strip()
    if not person_words.long_enough(said):
        raise HTTPException(status_code=400, detail="said needs the person's whole sentence")
    try:
        _event, text = person_words.persons_words(caller.id)
    except person_words.RuleError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None
    from core.ingestion.withdraw_on_words import typed_text
    if not person_words.whole_sentences(said, typed_text(text)):
        raise HTTPException(status_code=400, detail="these words are not a whole sentence of the "
                                                    "person's message of this turn")
    if not await todo_manager.get(todo_id):
        raise HTTPException(status_code=404, detail=f"ToDo {todo_id} not found")
    if body.status == "deleted":
        await todo_manager.delete(todo_id)
        return {"todo_id": todo_id, "status": "deleted"}
    if not await todo_manager.transition_status(todo_id, "cancelled", source="person_words"):
        raise HTTPException(status_code=409, detail="the ToDo is already cancelled or deleted")
    return {"todo_id": todo_id, "status": "cancelled"}


class AwaitDispatchRequest(BaseModel):
    """The Swarm Out work a dispatch of this ToDo went out as: its run, or its plan."""
    dispatch_id: Optional[str] = Field(default=None, pattern=r"^so_[0-9a-f]{12}$")
    plan: Optional[str] = Field(default=None, pattern=r"^pl_[0-9a-f]{8}$")


@router.post("/{todo_id}/await-dispatch")
async def await_dispatch(todo_id: str, body: AwaitDispatchRequest, request: Request):
    """A Swarm Out dispatch carrying this ToDo's work went out (``swarm_out dispatch
    --todo``): the ToDo waits for that run or plan to be accepted
    (todo_manager.attach_on_dispatch, core/todo_conditions ``swarm_out_work``). The
    condition is marked as the dispatch's, so only the session that answers for that run
    (``swarm_run.owner_of``) or plan (``swarm_out_plans.owner``) may name it; the person
    may name any (403 for another agent session or any other caller). Always 200 for the
    ToDo's own state (gone, closed, in review, or with a condition no dispatch attached:
    ``attached: false`` and the reason), since the dispatch has gone out either way; 400
    when neither or both are named, 404 for a run or plan this machine does not know."""
    import asyncio
    from core import caller_identity, swarm_out, swarm_out_plans, swarm_run
    if (body.dispatch_id is None) == (body.plan is None):
        raise HTTPException(status_code=400, detail="name the dispatch_id or the plan, one of them")
    caller = caller_identity.of_request(request)
    if caller_identity.speaks_for_person(caller):
        session = None                      # the person names any of their runs or plans
    elif caller.kind == "agent" and caller.id and not caller.restricted:
        session = caller.id
    else:
        raise HTTPException(status_code=403, detail="only the session that dispatched the work names it")
    if body.dispatch_id is not None:
        did = body.dispatch_id
        row = await asyncio.to_thread(
            lambda: next((r for r in swarm_out._read_log() if r.get("dispatch_id") == did), None))
        if row is None:
            raise HTTPException(status_code=404, detail=f"no Swarm Out run {did} on this machine")
        owner = await asyncio.to_thread(swarm_run.owner_of, row)
        member = did
    else:
        doc = await asyncio.to_thread(swarm_out_plans.load, body.plan)
        if doc is None:
            raise HTTPException(status_code=404, detail=f"no Swarm Out plan {body.plan} on this machine")
        owner = await asyncio.to_thread(swarm_out_plans.owner, doc)
        member = str(body.plan)
    if session is not None and owner != session:
        raise HTTPException(status_code=403, detail=f"{member} is not this session's: only the session "
                                                    "that answers for it names it")
    return {"todo_id": todo_id, **await todo_manager.attach_on_dispatch(todo_id, member)}


@router.post("/{todo_id}/confirm")
async def confirm_todo(todo_id: str, request: Request):
    """The person confirms a ToDo waiting for them (To Confirm): it is closed as done.
    The person's only (``caller_identity.require_person``: 403 for anyone else); 409 when it
    is not waiting in review."""
    from core import caller_identity
    caller_identity.require_person(caller_identity.of_request(request), "confirming a ToDo")
    if not await todo_manager.get(todo_id):
        raise HTTPException(status_code=404, detail=f"ToDo {todo_id} not found")
    if not await todo_manager.confirm(todo_id):
        raise HTTPException(status_code=409, detail="this ToDo is not waiting for confirmation")
    return await todo_manager.get(todo_id)


@router.post("/{todo_id}/reopen")
async def reopen_todo(todo_id: str, request: Request):
    """The person reopens a ToDo: one waiting for confirmation, or one that is closed (by
    Swarm on a fact, or by anyone), goes back to open work (todo_manager.reopen; a closed one
    loses its completion condition, so the same fact does not close it again). The person's
    only (403 for anyone else); 409 when it is neither."""
    from core import caller_identity
    caller_identity.require_person(caller_identity.of_request(request), "reopening a ToDo")
    if not await todo_manager.get(todo_id):
        raise HTTPException(status_code=404, detail=f"ToDo {todo_id} not found")
    if not await todo_manager.reopen(todo_id):
        raise HTTPException(status_code=409, detail="this ToDo is neither closed nor waiting for confirmation")
    return await todo_manager.get(todo_id)


@router.delete("/{todo_id}")
async def delete_todo(todo_id: str, request: Request):
    """Soft-delete a ToDo by setting status to 'deleted'.

    Requirement 6.5: DELETE /api/todos/{id} to soft-delete a ToDo. The person's only
    (403 for anyone else): an agent deletes one on the person's words of this turn
    (``/close-on-words``).
    """
    from core import caller_identity
    caller_identity.require_person(caller_identity.of_request(request), "deleting a ToDo")
    deleted = await todo_manager.delete(todo_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"ToDo {todo_id} not found")
    return {"status": "deleted", "todo_id": todo_id}


# ---------------------------------------------------------------------------
# Lifecycle quick-actions (frontend buttons)
# ---------------------------------------------------------------------------

@router.post("/{todo_id}/mark-handled")
async def mark_todo_handled(todo_id: str, request: Request):
    """Mark a ToDo as handled (completed).

    The person's only (the ToDo drawer's status control; ``caller_identity.require_person``:
    403 for anyone else), as Confirm and Cancel are. An agent reports work done through
    ``/suggest-done``.
    """
    from core import caller_identity
    caller_identity.require_person(caller_identity.of_request(request), "closing a ToDo")
    transitioned = await todo_manager.transition_status(
        todo_id, "handled", source="manual",
    )
    if transitioned is None:
        raise HTTPException(status_code=404, detail=f"ToDo {todo_id} not found")
    return {"status": "handled", "todo_id": todo_id}


@router.post("/{todo_id}/mark-cancelled")
async def mark_todo_cancelled(todo_id: str, request: Request):
    """Mark a ToDo as cancelled (dismissed).

    The person's only (the ToDo overlay's and the stale-ToDo Needs You card's button;
    ``caller_identity.require_person``: 403 for anyone else). An agent reports work done
    through ``/suggest-done`` (the close judge) and cancels on the person's words through
    ``/close-on-words``, never this route.
    """
    from core import caller_identity
    caller_identity.require_person(caller_identity.of_request(request), "cancelling a ToDo")
    transitioned = await todo_manager.transition_status(
        todo_id, "cancelled", source="manual",
    )
    if transitioned is None:
        raise HTTPException(status_code=404, detail=f"ToDo {todo_id} not found")
    return {"status": "cancelled", "todo_id": todo_id}


class DispatchTodoRequest(BaseModel):
    """Request body for dispatching a todo ①→② into a chat tab (run_5088b841, A2)."""
    tab_label: str
    session_id: str | None = None  # optional — backfilled at the tab's first send


@router.post("/{todo_id}/dispatch")
async def dispatch_todo(todo_id: str, request: DispatchTodoRequest):
    """Dispatch ①→②: record the dead snapshot on the todo so the A1 sweep can
    later auto-complete it. Writes dispatched_tab_label + dispatched_at (always
    known at dispatch) and, if the target tab's session already exists,
    dispatched_session_id too. A NEW tab has no session_id until first send, so
    the frontend calls this again (or PUT) to backfill it then.

    CRITICAL: status STAYS 'pending' — dispatch does NOT
    set 'in_discussion' (that's the separate drag-to-chat bind-session concern).
    A dispatched todo is derived into ② by (dispatched_session_id OR
    dispatched_tab_label) non-null AND review_state NULL.
    """
    todo = await todo_manager.get(todo_id)
    if not todo:
        raise HTTPException(status_code=404, detail=f"ToDo {todo_id} not found")

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    patch: dict = {
        "dispatched_tab_label": request.tab_label,
        "dispatched_at": now,
        "updated_at": now,
    }
    if request.session_id:
        patch["dispatched_session_id"] = request.session_id
    await db.todos.update(todo_id, patch)
    updated = await todo_manager.get(todo_id)
    return updated


class HandOffRequest(BaseModel):
    """Hand a ToDo to the dispatch conductor (core/todo_handoff): the Swarm Out tab's
    session and the work packet as the app built it."""
    session_id: str = Field(..., min_length=1, max_length=80)
    packet: str = Field(..., min_length=1, max_length=40_000)


# the states a ToDo may be dispatched from (any other is closed, now or added later)
_OPEN_STATUSES = frozenset({"pending", "overdue", "in_discussion"})


@router.post("/{todo_id}/hand-off")
async def hand_off_todo(todo_id: str, body: HandOffRequest, request: Request):
    """Dispatch ①→② through the conductor: the packet goes into the Swarm Out session as
    one message (sent now, or queued while that session is busy), and the ToDo records
    ``dispatched_tab_label = "Swarm Out"``. It records no ``dispatched_session_id``: the
    conductor's next reply is not the ToDo's result; the conductor reports the result
    itself (``/suggest-done``).

    Only the person may hand off (an agent's request could otherwise put words into
    another session). Refused, nothing written: a closed ToDo, one in review or one
    already handed to Swarm Out (409; a ToDo dispatched to a chat tab may be handed on),
    an unknown session (404), a session that did not take the message in time (503; a
    retry is the same send, ``todo_handoff.client_id``). A ToDo that is the last level of a
    follow-up chain has its follow-up named in the message's system head
    (``todo_followups.of_todo``, from this machine's record, never the packet)."""
    import asyncio
    from core import caller_identity, session_registry, todo_followups, todo_handoff
    if not caller_identity.speaks_for_person(caller_identity.of_request(request)):
        raise HTTPException(status_code=403, detail="only the person dispatches a ToDo")
    todo = await todo_manager.get(todo_id)
    if not todo:
        raise HTTPException(status_code=404, detail=f"ToDo {todo_id} not found")
    status = getattr(todo, "status", None)
    if getattr(status, "value", status) not in _OPEN_STATUSES or todo.review_state:
        raise HTTPException(status_code=409, detail="this ToDo is closed or in review")
    if todo.dispatched_tab_label == "Swarm Out":
        # already the conductor's (a reply that never reached the app, another window):
        # sending it again would give the conductor the work twice. Retreat it first.
        raise HTTPException(status_code=409, detail="already dispatched to Swarm Out")
    if not await db.sessions.get(body.session_id):
        raise HTTPException(status_code=404, detail="the Swarm Out session was not found")
    router_ = session_registry.session_router
    if router_ is None:
        raise HTTPException(status_code=503, detail="chat is not ready yet")
    try:
        source = getattr(todo.source_type, "value", todo.source_type)
        row = await db.todos.get(todo_id) or {}
        sent = await todo_handoff.send(router_, body.session_id, todo_id, body.packet,
                                       source_type=str(source or "unknown"),
                                       version=str(todo.updated_at),
                                       followup=await asyncio.to_thread(todo_followups.of_todo, row))
    except todo_handoff.HandOffError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    await db.todos.update(todo_id, {"dispatched_tab_label": "Swarm Out", "dispatched_at": now,
                                    "dispatched_session_id": None, "updated_at": now})
    # a new hand-off is a new round of work: the close judge's count starts again
    from core import todo_close_judge
    await todo_close_judge.reset_rounds(todo_id)
    return {"todo": await todo_manager.get(todo_id), "queued": sent["queued"]}


@router.post("/{todo_id}/retreat")
async def retreat_todo(todo_id: str):
    """↩ Retreat ②→①: return an In-Progress todo to the To Do zone. Clears the
    dispatch snapshot AND, if the todo reached ② via drag-to-chat (status set to
    'in_discussion' by bind-session, WITHOUT a dispatched_* snapshot), resets status
    back to 'pending'. Without the status reset, deriveStatus still keys In Progress
    off status=='in_discussion' (todoTable.ts) → retreat would be a silent no-op for
    that path (adversarial run: reworked-status-dropdown, 2026-08-10).

    Two ways a todo is In Progress, both handled here:
      • dispatched_* set (job/tab inject, status stays 'pending') → clear snapshot.
      • status=='in_discussion' (bind-session) → reset to 'pending'.
    Terminal todos (handled/cancelled) are left untouched — status is only reset
    from the in_discussion progress state, never resurrected from a terminal one."""
    todo = await todo_manager.get(todo_id)
    if not todo:
        raise HTTPException(status_code=404, detail=f"ToDo {todo_id} not found")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    patch: dict = {
        "dispatched_session_id": None,
        "dispatched_tab_label": None,
        "dispatched_at": None,
        "updated_at": now,
    }
    if todo.status == ToDoStatus.IN_DISCUSSION.value:
        patch["status"] = ToDoStatus.PENDING.value
    await db.todos.update(todo_id, patch)
    return await todo_manager.get(todo_id)


# ---------------------------------------------------------------------------
# Session ↔ ToDo binding (drag-to-chat)
# ---------------------------------------------------------------------------

class BindTodoRequest(BaseModel):
    """Request body for binding a todo to a session."""
    todo_id: str


@router.post("/bind-session/{session_id}")
async def bind_todo_to_session(session_id: str, request: BindTodoRequest):
    """Bind a ToDo to a chat session.

    Called when user drags a todo into a chat tab.  Stores the todo_id
    in the session's metadata JSON so the post-session TodoLifecycleHook
    can auto-complete it.  Also transitions the todo to ``in_discussion``.
    """
    # Validate todo exists
    todo = await todo_manager.get(request.todo_id)
    if not todo:
        raise HTTPException(status_code=404, detail=f"ToDo {request.todo_id} not found")

    # Validate session exists
    session = await db.sessions.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")

    # Update session metadata with todo_id
    metadata = session.get("metadata") or "{}"
    if isinstance(metadata, str):
        try:
            metadata = json.loads(metadata)
        except (json.JSONDecodeError, TypeError):
            metadata = {}

    metadata["todo_id"] = request.todo_id
    await db.sessions.update(session_id, {
        "metadata": json.dumps(metadata),
        "updated_at": datetime.now().isoformat(),
    })

    # Transition todo to in_discussion if pending
    transitioned = await todo_manager.transition_status(
        request.todo_id, "in_discussion", source="drag_to_chat",
    )
    new_status = "in_discussion" if transitioned else todo.status
    logger.info(
        "ToDo %s bound to session %s (status=%s)",
        request.todo_id[:8], session_id[:8], new_status,
    )

    return {
        "session_id": session_id,
        "todo_id": request.todo_id,
        "todo_status": new_status,
    }


# ── ToDo Attachments (run_162b8817) ──────────────────────────────────
# User-uploaded files attached to a ToDo. Metadata → todo_attachments table;
# the file itself → <workspace>/Attachments/todos/<todo_id>/<safe_name>.
# NO size/type limit (STEERING #2 — cost/limits are not added unilaterally).

_UUID_SEG_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _attachments_root_for(todo_id: str) -> Path:
    """Resolve (and path-traversal-guard) the on-disk dir for a todo's attachments.

    Raises HTTPException(400) if todo_id is not a single safe path segment — a
    crafted id ('..', a separator, an absolute path) must never escape the
    Attachments/todos/ tree.
    """
    if not _UUID_SEG_RE.match(todo_id) or todo_id in (".", ".."):
        raise HTTPException(status_code=400, detail="Invalid todo_id")
    from config import get_swarmws
    ws = str(get_swarmws())
    base = (Path(ws) / "Attachments" / "todos").resolve()
    target = (base / todo_id).resolve()
    # Defense-in-depth: the resolved dir MUST stay under the attachments base.
    if not (target == base / todo_id and str(target).startswith(str(base))):
        raise HTTPException(status_code=400, detail="Invalid todo_id path")
    return target


@router.get("/{todo_id}/attachments")
async def list_todo_attachments(todo_id: str):
    """List a todo's attachments (metadata rows), newest first."""
    from database import db
    async with db.todo_attachments._get_connection(readonly=True) as conn:
        import aiosqlite
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM todo_attachments WHERE todo_id = ? ORDER BY created_at DESC",
            (todo_id,),
        ) as cur:
            rows = await cur.fetchall()
    return {"attachments": [dict(r) for r in rows]}


@router.post("/{todo_id}/attachments", status_code=201)
async def upload_todo_attachment(todo_id: str, request: Request):
    """Attach an uploaded file to a ToDo (multipart form, field name ``file``).

    Writes the file to <workspace>/Attachments/todos/<todo_id>/<safe_name> and
    records a metadata row. No size/type restriction. Returns the metadata row.
    """
    from starlette.datastructures import UploadFile as StarletteUploadFile
    from database import db

    # The todo must exist (avoid orphan attachment dirs for a bad id).
    existing = await todo_manager.get(todo_id)
    if not existing:
        raise HTTPException(status_code=404, detail="ToDo not found")

    target_dir = _attachments_root_for(todo_id)
    form = await request.form()
    try:
        file_field = form.get("file")
        if not isinstance(file_field, StarletteUploadFile):
            raise HTTPException(status_code=400, detail="'file' field must be a file upload")
        data = await file_field.read()
        if not data:
            raise HTTPException(status_code=400, detail="Empty file")
        # Filename: only the basename survives (strip any path the client sent).
        safe_name = Path(file_field.filename or "attachment").name or "attachment"

        def _write() -> int:
            target_dir.mkdir(parents=True, exist_ok=True)
            dest = target_dir / safe_name
            # Collision: suffix -1, -2, … so a second same-named upload doesn't clobber.
            if dest.exists():
                stem, suf = dest.stem, dest.suffix
                i = 1
                while (target_dir / f"{stem}-{i}{suf}").exists():
                    i += 1
                dest = target_dir / f"{stem}-{i}{suf}"
            dest.write_bytes(data)
            return dest.stat().st_size, dest.name  # type: ignore[return-value]

        import asyncio
        size, final_name = await executors.run_nav(_write)

        from jobs.paths import SWARMWS
        rel_path = str((target_dir / final_name).relative_to(SWARMWS)) \
            if str(target_dir).startswith(str(SWARMWS)) else f"Attachments/todos/{todo_id}/{final_name}"

        row = {
            "id": str(uuid.uuid4()),
            "todo_id": todo_id,
            "filename": final_name,
            "rel_path": rel_path,
            "size": size,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        await db.todo_attachments.put(row)
        logger.info("ToDo %s attachment saved: %s (%d bytes)", todo_id[:8], final_name, size)
        return row
    finally:
        await form.close()


@router.delete("/{todo_id}/attachments/{attachment_id}")
async def delete_todo_attachment(todo_id: str, attachment_id: str):
    """Delete one attachment: remove the metadata row AND the on-disk file.

    The file path is re-derived from the guarded attachments root (never trusts a
    stored path directly), so a tampered rel_path cannot delete outside the tree.
    """
    from database import db
    row = await db.todo_attachments.get(attachment_id)
    if not row or row.get("todo_id") != todo_id:
        raise HTTPException(status_code=404, detail="Attachment not found")

    target_dir = _attachments_root_for(todo_id)
    fname = Path(str(row.get("filename") or "")).name
    if fname:
        dest = (target_dir / fname).resolve()
        # Only unlink a file that truly lives inside this todo's attachment dir.
        if str(dest).startswith(str(target_dir)) and dest.is_file():
            def _rm():
                dest.unlink(missing_ok=True)
            import asyncio
            await executors.run_nav(_rm)
    await db.todo_attachments.delete(attachment_id)
    logger.info("ToDo %s attachment %s deleted", todo_id[:8], attachment_id[:8])
    return {"deleted": True, "attachment_id": attachment_id}
