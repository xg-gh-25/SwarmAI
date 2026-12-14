"""Escalation Protocol API endpoints.

Provides REST endpoints for managing escalations:

- ``GET  /api/escalations/{project}``          — list open escalations
- ``POST /api/escalations/{project}/{id}/resolve`` — resolve an escalation (any caller;
  who resolved it is the caller's identity: the person, or the agent session that relays
  the person's answer from chat)
- ``POST /api/escalations/{project}/{id}/decide``  — the person picks one of its options on
  the Needs You card (``{option}``: the option's index); the person's only (403)
- ``GET  /api/escalations/{project}/{id}``     — get a single escalation

Requirements: escalation-protocol-v2
"""
from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from jobs.paths import SWARMWS
from core.escalation import (
    build_sse_event,
    get_open_escalations,
    load_escalation,
    resolve,
    resolve_expired,
    save_escalation,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/escalations", tags=["escalations"])


def _get_workspace_root() -> Path:
    """Resolve SwarmWS path. Function (not constant) for testability."""
    return SWARMWS


class DecideRequest(BaseModel):
    """The person's pick on the Needs You card: the option's index in the escalation's
    options (``attention_authority._escalation_options``). The resolution recorded is the
    stored option's label, never text from the request."""
    option: str = Field(min_length=1, max_length=8)


class ResolveRequest(BaseModel):
    """Request body for resolving an escalation. Who resolved it is the caller's
    (``request.state.caller``), never the body's."""
    resolution: str


def _validate_project(project: str) -> str:
    """Validate project name to prevent path traversal.

    Rejects names containing path separators, parent references,
    or null bytes. Returns the validated name or raises HTTPException.
    """
    if not project or ".." in project or "/" in project or "\\" in project or "\0" in project:
        raise HTTPException(status_code=400, detail=f"Invalid project name: {project!r}")
    return project


@router.get("/{project}")
async def list_open(project: str):
    """List all open escalations for a project.

    Also runs timeout resolution for expired L1 CONSULTs.
    """
    project = _validate_project(project)
    # Auto-resolve expired L1s first (idempotent)
    auto_resolved = resolve_expired(_get_workspace_root(), project)
    if auto_resolved:
        logger.info(
            "escalation.auto_resolved %d expired L1 consultations for project %s",
            len(auto_resolved), project,
        )

    open_escs = get_open_escalations(_get_workspace_root(), project)
    return {
        "project": project,
        "open": [build_sse_event(e) for e in open_escs],
        "auto_resolved": [build_sse_event(e) for e in auto_resolved],
    }


@router.get("/{project}/{escalation_id}")
async def get_escalation(project: str, escalation_id: str):
    """Get a single escalation by ID."""
    project = _validate_project(project)
    esc = load_escalation(_get_workspace_root(), project, escalation_id)
    if esc is None:
        raise HTTPException(status_code=404, detail=f"Escalation {escalation_id} not found")
    return build_sse_event(esc)


@router.post("/{project}/{escalation_id}/resolve")
async def resolve_escalation(project: str, escalation_id: str, body: ResolveRequest,
                             http: Request):
    """Resolve an open escalation with the human's decision.

    Also marks the associated Radar todo as handled.
    """
    project = _validate_project(project)
    esc = load_escalation(_get_workspace_root(), project, escalation_id)
    if esc is None:
        raise HTTPException(status_code=404, detail=f"Escalation {escalation_id} not found")

    if esc.status != "open":
        raise HTTPException(
            status_code=409,
            detail=f"Escalation {escalation_id} is already {esc.status}",
        )

    from core import caller_identity
    resolved_by = caller_identity.journal_actor(caller_identity.of_request(http))
    resolved_esc = resolve(esc, resolution=body.resolution, resolved_by=resolved_by)
    save_escalation(_get_workspace_root(), resolved_esc)

    logger.info(
        "escalation.resolved id=%s resolution=%s resolved_by=%s project=%s",
        escalation_id, body.resolution, resolved_by, project,
    )

    return {
        "status": "resolved",
        "escalation": build_sse_event(resolved_esc),
    }


@router.post("/{project}/{escalation_id}/decide")
async def decide_escalation(project: str, escalation_id: str, body: DecideRequest,
                            http: Request):
    """The person answers an open escalation on its Needs You card with one of its own
    options. The person's only (``caller_identity.require_person``: 403 for an agent, a
    job or the system, checked before anything is read); ``/resolve`` stays the path an
    agent uses to record an answer the person gave in chat."""
    from core import caller_identity
    caller = caller_identity.of_request(http)
    caller_identity.require_person(caller, "answering an escalation")
    project = _validate_project(project)
    if not escalation_id or not all(c.isalnum() or c in "_-" for c in escalation_id):
        raise HTTPException(status_code=400, detail="Invalid escalation id")
    esc = load_escalation(_get_workspace_root(), project, escalation_id)
    if esc is None:
        raise HTTPException(status_code=404, detail=f"Escalation {escalation_id} not found")
    if esc.status != "open":
        raise HTTPException(status_code=409, detail=f"Escalation {escalation_id} is already {esc.status}")
    options = list(esc.options or [])
    if not (body.option.isascii() and body.option.isdigit()) or int(body.option) >= len(options) \
            or not getattr(options[int(body.option)], "label", ""):
        raise HTTPException(status_code=422, detail="That option is not one of this question's options")
    label = options[int(body.option)].label
    resolved_esc = resolve(esc, resolution=label, resolved_by=caller_identity.journal_actor(caller))
    save_escalation(_get_workspace_root(), resolved_esc)
    logger.info("escalation.decided id=%s option=%s project=%s", escalation_id, body.option, project)
    return {"status": "resolved", "escalation": build_sse_event(resolved_esc)}
