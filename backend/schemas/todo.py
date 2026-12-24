"""ToDo/Signal schemas for incoming work item management.

This module defines the Pydantic models for ToDo entities, which represent
incoming work signals in the Daily Work Operating Loop. In the UI, these
are displayed as "Signals" but the technical entity name is "ToDo".

Key public symbols:

- ``ToDoStatus``       — Enum of lifecycle states (pending, overdue, …, deleted)
- ``ToDoSourceType``   — Enum of origin types (manual, email, …, chat, ai_detected)
- ``Priority``         — Enum of priority levels (high, medium, low, none; ``none`` is
                         never written by a create: core/todo_admission)
- ``ToDoOwner``        — Enum of who must act on a ToDo (person, swarm)
- ``PersonReason``     — Enum of the fixed reasons a model-written ToDo is the person's
- ``ToDoCreate``       — Request model for creating a ToDo (includes linked_context)
- ``ToDoUpdate``       — Request model for partial updates (includes linked_context)
- ``ToDoResponse``     — Response model with all stored fields (includes linked_context)
- ``CONTEXT_REQUIREMENTS`` — Required context fields per source_type
- ``validate_linked_context`` — Enforce minimum context bar (warn, never block)
- ``TODO_LIFECYCLE``   — Configurable lifecycle TTL/purge settings

Requirements: 4.1, 4.2, 4.3, 4.4, 5.1, 5.2, 5.3, 5.5
"""
import logging
from datetime import datetime
from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class ToDoStatus(str, Enum):
    """ToDo status values.
    
    Requirement 4.2: THE System SHALL support ToDo status values:
    pending, overdue, in_discussion, handled, cancelled, deleted.
    """
    PENDING = "pending"
    OVERDUE = "overdue"
    IN_DISCUSSION = "in_discussion"
    HANDLED = "handled"
    CANCELLED = "cancelled"
    DELETED = "deleted"


class ToDoSourceType(str, Enum):
    """ToDo source type values.
    
    Requirement 4.3: THE System SHALL support ToDo source_type values:
    manual, email, slack, meeting, integration.
    Requirement 5.1: Extended with chat and ai_detected source types.
    """
    MANUAL = "manual"
    EMAIL = "email"
    SLACK = "slack"
    MEETING = "meeting"
    INTEGRATION = "integration"
    CHAT = "chat"
    AI_DETECTED = "ai_detected"


class Priority(str, Enum):
    """Priority values for ToDos and other entities.
    
    Requirement 4.4: THE System SHALL support ToDo priority values:
    high, medium, low, none.
    """
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    NONE = "none"


class ToDoOwner(str, Enum):
    """Who must act on a ToDo (design 2026-12-24-todo-admission-and-close-judge §3.1).
    ``person``: only the person can do it; ``swarm``: Swarm's own work, written down only
    while it waits for a start condition (``start_when``)."""
    PERSON = "person"
    SWARM = "swarm"


class PersonReason(str, Enum):
    """Why a ToDo a model wrote is the person's (design §3.2, the four reasons of AGENT.md
    § Escalation, Needs You admission)."""
    INTENT = "intent"
    IRREVERSIBLE = "irreversible"
    PRIVACY = "privacy"
    ACCOUNT = "account"


class ToDoCreate(BaseModel):
    """Request model for creating a new ToDo.
    
    Requirement 4.1: THE System SHALL store ToDo entities in the database
    (DB-canonical) with fields: id, workspace_id, title, description, source,
    source_type, status, priority, due_date, created_at, updated_at.
    """
    workspace_id: str = Field(..., description="ID of the workspace this ToDo belongs to")
    title: str = Field(..., min_length=1, max_length=500, description="Title of the ToDo")
    description: Optional[str] = Field(None, max_length=10000, description="Detailed description")
    source: Optional[str] = Field(None, max_length=1000, description="Source reference (e.g., email subject, meeting name)")
    source_type: ToDoSourceType = Field(
        default=ToDoSourceType.MANUAL,
        description="Type of source where this ToDo originated"
    )
    priority: Priority = Field(
        default=Priority.NONE,
        description="Priority level of the ToDo: high, medium or low (create refuses none, "
                    "core/todo_admission)"
    )
    owner: Optional[ToDoOwner] = Field(
        None, description="Who must act on it: person or swarm (required by create)")
    person_reason: Optional[PersonReason] = Field(
        None, description="Why it is the person's (required for a model-written owner=person ToDo)")
    start_when: Optional[dict] = Field(
        None, description="owner=swarm: the machine-checkable condition, not yet met, under which "
                          "Swarm starts the work (core/todo_admission.parse_start)")
    priority_reason: Optional[str] = Field(
        None, max_length=500, description="One sentence: why this priority (required for a "
                                          "model-written ToDo)")
    due_date: Optional[datetime] = Field(None, description="Due date for the ToDo")
    linked_context: Optional[str] = Field(
        None,
        max_length=10000,
        description="JSON string with reference metadata, e.g. "
                    '{"type": "thread", "thread_id": "abc123"}'
    )
    source_ref: Optional[str] = Field(
        None, max_length=1000,
        description="The external object this ToDo is about (a URL or <kind>:<id>): an open "
                    "ToDo with the same one is returned instead of a new one "
                    "(core/todo_conditions.normalize_source_ref)")
    done_when: Optional[dict] = Field(
        None, description="A machine-checkable completion condition (core/todo_conditions)")


class ToDoUpdate(BaseModel):
    """Request model for updating an existing ToDo.
    
    All fields are optional - only provided fields will be updated.
    """
    title: Optional[str] = Field(None, min_length=1, max_length=500, description="Title of the ToDo")
    description: Optional[str] = Field(None, max_length=10000, description="Detailed description")
    source: Optional[str] = Field(None, max_length=1000, description="Source reference")
    source_type: Optional[ToDoSourceType] = Field(None, description="Type of source")
    status: Optional[ToDoStatus] = Field(None, description="Current status of the ToDo")
    priority: Optional[Priority] = Field(None, description="Priority level")
    owner: Optional[ToDoOwner] = Field(None, description="Who must act on it")
    person_reason: Optional[PersonReason] = Field(None, description="Why it is the person's")
    priority_reason: Optional[str] = Field(None, max_length=500, description="Why this priority")
    start_when: Optional[dict] = Field(None, description="When Swarm starts it (owner=swarm)")
    due_date: Optional[datetime] = Field(None, description="Due date for the ToDo")
    linked_context: Optional[str] = Field(
        None,
        max_length=10000,
        description="JSON string with reference metadata"
    )
    done_when: Optional[dict] = Field(
        None, description="A machine-checkable completion condition (core/todo_conditions); "
                          "omitted = unchanged")


class ToDoResponse(BaseModel):
    """Response model for ToDo entities.
    
    Requirement 4.1: THE System SHALL store ToDo entities in the database
    (DB-canonical) with fields: id, workspace_id, title, description, source,
    source_type, status, priority, due_date, created_at, updated_at.
    
    Additional field task_id is included for tracking conversion to Task
    (Requirements 4.7, 4.8).
    """
    id: str = Field(..., description="Unique identifier for the ToDo")
    workspace_id: str = Field(..., description="ID of the workspace this ToDo belongs to")
    title: str = Field(..., description="Title of the ToDo")
    description: Optional[str] = Field(None, description="Detailed description")
    source: Optional[str] = Field(None, description="Source reference")
    source_type: ToDoSourceType = Field(..., description="Type of source where this ToDo originated")
    status: ToDoStatus = Field(..., description="Current status of the ToDo")
    priority: Priority = Field(..., description="Priority level of the ToDo")
    owner: ToDoOwner = Field(..., description="Who must act on it (a ToDo written before the field "
                                              "existed: its effective owner, core/todo_admission)")
    person_reason: Optional[str] = Field(None, description="Why it is the person's")
    start_when: Optional[dict] = Field(None, description="When Swarm starts it (owner=swarm)")
    priority_reason: Optional[str] = Field(None, description="Why this priority")
    due_date: Optional[datetime] = Field(None, description="Due date for the ToDo")
    linked_context: Optional[str] = Field(
        None,
        description="JSON string with reference metadata"
    )
    task_id: Optional[str] = Field(None, description="ID of the Task if this ToDo was converted")
    # ToDo flow-closure fields (run_d28de5fd) — review dimension is ORTHOGONAL to status.
    review_state: Optional[str] = Field(None, description="Review dimension: completed (awaiting review) / confirmed / rejected. NULL = not yet in review.")
    review_kind: Optional[str] = Field(None, description="How the review resolved: manual (the person's Confirm), or auto (a met completion condition closed a ToDo Swarm made, or an older version's 7-day auto-confirm).")
    dispatched_session_id: Optional[str] = Field(None, description="Dead snapshot of the chat session this todo was dispatched to (one-way link, never a live ref).")
    dispatched_tab_label: Optional[str] = Field(None, description="Display-only tab label at dispatch time (e.g. 'Tab 3').")
    dispatched_at: Optional[datetime] = Field(None, description="When the todo was dispatched to a tab.")
    completed_at: Optional[datetime] = Field(None, description="When the AI reply marked it completed (via sweep).")
    reviewed_at: Optional[datetime] = Field(None, description="When the review resolved (confirm/reject/auto).")
    source_ref: Optional[str] = Field(None, description="The normalized external object this ToDo is about.")
    done_when: Optional[dict] = Field(None, description="Its completion condition (core/todo_conditions).")
    closed_by: Optional[dict] = Field(None, description="What Swarm closed it on: a fact (core/todo_conditions.evidence_of) or the close judge's record (core/todo_close_judge: by, verdict, evidence, judge_session, at); null when not closed that way.")
    created_at: datetime = Field(..., description="Timestamp when the ToDo was created")
    updated_at: datetime = Field(..., description="Timestamp when the ToDo was last updated")


# ── Context Requirements per Source Type ─────────────────────────────

# Required context fields per source_type.
# Universal fields (next_step, created_by) are always required on top.
CONTEXT_REQUIREMENTS: dict[str, list[str]] = {
    "email": [
        "email_subject", "email_from", "email_date",
        "email_snippet", "suggested_action",
    ],
    "slack": [
        "channel_name", "sender", "message_snippet", "thread_url",
    ],
    "chat": [
        "session_id", "user_intent",
    ],
    "ai_detected": [
        "detection_reason", "files",
    ],
    "meeting": [
        "meeting_title", "meeting_date", "attendees", "action_item",
    ],
    # manual and integration only need universal fields
}

# Universal fields required for ALL source types
_UNIVERSAL_REQUIRED = ["next_step"]


def validate_linked_context(source_type: str, ctx: dict) -> dict:
    """Enforce minimum context fields per source_type.

    Validates that the linked_context dict contains required fields for the
    given source_type. Logs warnings on missing fields but NEVER blocks
    creation — tags ``_missing_fields`` in the returned dict.

    Args:
        source_type: The todo's source_type (email, slack, chat, etc.)
        ctx: The linked_context dict to validate.

    Returns:
        The same dict, potentially with ``_missing_fields`` key added.
    """
    required = list(_UNIVERSAL_REQUIRED)
    required.extend(CONTEXT_REQUIREMENTS.get(source_type, []))

    missing = [f for f in required if not ctx.get(f)]
    if missing:
        logger.warning(
            "ToDo [%s] missing context fields: %s", source_type, missing,
        )
        ctx["_missing_fields"] = missing
    return ctx


# ── Lifecycle Configuration ──────────────────────────────────────────

TODO_LIFECYCLE = {
    # an open ToDo untouched this long is shown in Needs You (never closed on a timer)
    "stale_pending_days": 30,
    "stale_overdue_days": 14,
    "purge_retention_days": 14,   # terminal → hard delete
    "archive_before_purge": True, # dump to JSONL before delete
}
