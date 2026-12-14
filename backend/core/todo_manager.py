"""ToDo/Signal manager for incoming work item management.

This module provides the ToDoManager class for managing ToDo entities,
which represent incoming work signals in the Daily Work Operating Loop.
In the UI, these are displayed as "Signals" but the technical entity
name is "ToDo".

Increments the context snapshot cache ``todo_version`` counter whenever
todos are created, updated, or deleted so that the context assembly
cache is properly invalidated (Requirement 34.2).

Requirements: 4.1-4.9, 6.1-6.8, 34.2
"""
import json
import logging
from datetime import datetime, timezone, timedelta
from typing import Optional
from uuid import uuid4

from database import db
from core.agent_defaults import resolve_default_model
from schemas.todo import (
    ToDoCreate,
    ToDoUpdate,
    ToDoResponse,
    ToDoStatus,
    ToDoConvertToTaskRequest,
    Priority,
    validate_linked_context,
)

logger = logging.getLogger(__name__)

#: the statuses an automatic write may change (handled / cancelled / deleted are final)
ACTIVE_STATUSES = ("pending", "overdue", "in_discussion")
#: a write that lost to a concurrent edit is retried on a fresh read this many times
_CAS_TRIES = 2


def _redact_context(linked_context: Optional[str]) -> Optional[str]:
    """*linked_context* (a JSON text) with credentials redacted in every text it holds;
    a text that is not JSON is redacted whole."""
    from core.credential_patterns import redact_credentials
    if not linked_context:
        return linked_context
    try:
        value = json.loads(linked_context)
    except (json.JSONDecodeError, TypeError):
        return redact_credentials(linked_context)

    def clean(item):
        if isinstance(item, str):
            return redact_credentials(item)
        if isinstance(item, dict):
            return {key: clean(v) for key, v in item.items()}
        if isinstance(item, list):
            return [clean(v) for v in item]
        return item
    return json.dumps(clean(value), ensure_ascii=False)


class ToDoManager:
    """Manages ToDo entities (Signals) in the Daily Work Operating Loop.

    ToDos represent incoming work items that can be triaged, discussed,
    and converted to Tasks for execution. This manager provides CRUD
    operations and lifecycle management for ToDos.

    Key Features:
    - CRUD operations for ToDos
    - Default workspace assignment to SwarmWS
    - Convert ToDo to Task with proper linking
    - Background job for overdue detection

    Requirements: 4.1-4.9, 6.1-6.8
    """

    async def _get_default_workspace_id(self) -> str:
        """Get the default workspace (SwarmWS) ID.

        Returns:
            str: The ID of the default workspace (SwarmWS).

        Raises:
            ValueError: If no default workspace exists.

        Validates: Requirements 1.3, 1.4
        """
        default_workspace = await db.workspace_config.get_config()
        if not default_workspace:
            raise ValueError("SwarmWS workspace config not found. Please initialize the application first.")
        return default_workspace["id"]

    async def _check_workspace_not_archived(self, workspace_id: str) -> None:
        """Raise PermissionError if the workspace is archived.

        In the single-workspace model, SwarmWS is never archived.
        This method is kept for backward compatibility but is now a no-op
        since the archive concept no longer applies.

        Args:
            workspace_id: The workspace ID to check.

        Validates: Requirements 36.6, 36.7
        """
        # In single-workspace model, SwarmWS is never archived
        pass


    async def create(self, data: ToDoCreate) -> ToDoResponse:
        """Create a new ToDo.

        Args:
            data: ToDoCreate schema with ToDo details.
                  If workspace_id is not provided, defaults to SwarmWS.

        Returns:
            ToDoResponse: The created ToDo (or existing if deduplicated).

        Validates: Requirements 1.3, 4.1, 6.2
        """
        if data.source_type.value == "ai_detected":
            data = self.gate_ai_detected(data)

        # Default workspace_id to SwarmWS if not provided
        workspace_id = data.workspace_id
        if not workspace_id:
            workspace_id = await self._get_default_workspace_id()
            logger.debug(f"Defaulting workspace_id to SwarmWS: {workspace_id}")

        # Enforce archived workspace read-only (Requirement 36.6)
        await self._check_workspace_not_archived(workspace_id)

        # Dedup gate: if a pending/in_discussion todo with same title(+source)
        # already exists, return it instead of creating a duplicate.
        if data.title:
            existing = await self._find_duplicate(workspace_id, data.title, data.source)
            if existing:
                logger.debug("Dedup gate: returning existing todo %s", existing["id"][:8])
                return self._dict_to_response(existing)

        now = datetime.now(timezone.utc).isoformat()
        todo_id = str(uuid4())

        # Validate linked_context against source-specific requirements
        linked_context_str = data.linked_context
        if linked_context_str:
            try:
                import json
                ctx = json.loads(linked_context_str)
                if isinstance(ctx, dict):
                    ctx = validate_linked_context(data.source_type.value, ctx)
                    linked_context_str = json.dumps(ctx)
            except (json.JSONDecodeError, TypeError):
                pass  # Invalid JSON — store as-is, don't block

        todo_dict = {
            "id": todo_id,
            "workspace_id": workspace_id,
            "title": data.title,
            "description": data.description,
            "source": data.source,
            "source_type": data.source_type.value,
            "status": ToDoStatus.PENDING.value,
            "priority": data.priority.value,
            "due_date": data.due_date.isoformat() if data.due_date else None,
            "linked_context": linked_context_str,
            "task_id": None,
            "created_at": now,
            "updated_at": now,
        }

        result = await db.todos.put(todo_dict)
        logger.info(f"Created ToDo {todo_id} in workspace {workspace_id}")

        # Increment todo_version for context cache invalidation (Req 34.2)

        return self._dict_to_response(result)

    async def get(self, todo_id: str) -> Optional[ToDoResponse]:
        """Get a ToDo by ID.

        Args:
            todo_id: The ID of the ToDo to retrieve.

        Returns:
            ToDoResponse if found, None otherwise.

        Validates: Requirements 6.3
        """
        result = await db.todos.get(todo_id)
        if not result:
            return None

        # Secondary mechanism: Check for overdue status on read
        # Requirement 4.6: WHEN reading a ToDo where due_date has passed but
        # status is still "pending", THE API MAY temporarily mark it as "overdue"
        result = await self._check_and_update_overdue_single(result)

        return self._dict_to_response(result)

    async def list(
        self,
        workspace_id: Optional[str] = None,
        status: Optional[ToDoStatus] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[ToDoResponse]:
        """List ToDos with optional filtering.

        Args:
            workspace_id: Filter by workspace ID. If None, returns all ToDos.
            status: Filter by status.
            limit: Maximum number of results (default 50).
            offset: Number of results to skip for pagination.

        Returns:
            List of ToDoResponse objects.

        Validates: Requirements 6.1, 6.8
        """
        # Validate pagination parameters
        limit = max(1, min(limit, 1000))
        offset = max(0, offset)

        if workspace_id:
            status_value = status.value if status else None
            results = await db.todos.list_by_workspace(workspace_id, status_value)
        elif status:
            results = await db.todos.list_by_status(status.value)
        else:
            results = await db.todos.list()

        # Auto-purge: exclude handled/cancelled todos older than 7 days
        cutoff_dt = datetime.now(timezone.utc) - timedelta(days=7)
        terminal_statuses = (ToDoStatus.HANDLED.value, ToDoStatus.CANCELLED.value)
        results = [
            r for r in results
            if not self._is_stale_terminal(r, terminal_statuses, cutoff_dt)
        ]

        # Apply pagination
        paginated = results[offset:offset + limit]

        # Check for overdue status on each item (secondary mechanism)
        checked_results = []
        for result in paginated:
            checked = await self._check_and_update_overdue_single(result)
            checked_results.append(self._dict_to_response(checked))

        return checked_results

    async def list_open(self) -> "list[dict]":
        """Every open ToDo (pending / overdue / in_discussion), oldest first: the work
        still to do, as one list (design 2026-10-31-continue-lookback-todo D2)."""
        rows: list[dict] = []
        for status in ACTIVE_STATUSES:
            rows.extend(await db.todos.list_by_status(status))
        return sorted(rows, key=lambda r: str(r.get("created_at") or ""))

    @staticmethod
    def gate_ai_detected(data: ToDoCreate) -> ToDoCreate:
        """The gate for a ToDo a model wrote (``ai_detected``): every write of one goes
        through this manager (the session summary, the migration, CDF's todo units, POST
        and PUT /api/todos, a review's re-created copy; the radar skill's CLI writes no
        ai_detected ToDo): credentials redacted (in the title, the description and every
        text of linked_context, which is shown and put into a dispatched agent's
        prompt), and refused
        (ValueError) when the injection scanner flags the title or a sentence of the
        description, or cannot load. The text came from a transcript that may hold
        fetched content, and a ToDo is read back into an agent's context."""
        from core.credential_patterns import redact_credentials
        try:
            from core.injection_patterns import scan_text
        except Exception as exc:  # noqa: BLE001 -- fail closed: nothing unchecked is written
            raise ValueError("injection scanner unavailable; ai_detected ToDo not written") from exc
        title = redact_credentials(data.title)
        description = redact_credentials(data.description) if data.description else data.description
        if scan_text(title) or scan_text(description or "", sentence_split=True):
            raise ValueError("ai_detected ToDo refused: injection pattern")
        return data.model_copy(update={"title": title, "description": description,
                                       "linked_context": _redact_context(data.linked_context)})

    async def list_all(self) -> "list[dict]":
        """Every ToDo row, any status (single-workspace model)."""
        return list(await db.todos.list())

    async def to_review(self, todo_id: str, note: str, *, source: str,
                        suggested: bool = False) -> bool:
        """Put an active ToDo with no review state into review (``review_state=
        'completed'``, status unchanged; only a person's Confirm sets ``handled``),
        appending *note* to its ``linked_context.notes`` in the same write. ONE
        conditional write per try (``db.todos.update_if``, only while the row is as
        read), so a Confirm, Reject or edit made meanwhile wins. True when it moved.

        ``suggested``: a model said the work is done (not a recorded outcome); the
        mark ``review_suggested_by`` keeps the 7-day auto-confirm off it, so only a
        person closes it (lifecycle_manager._sweep_auto_confirm_todos)."""
        from core.credential_patterns import redact_credentials
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
        for _ in range(_CAS_TRIES):
            row = await db.todos.get(todo_id)
            if not row:
                return False
            try:
                ctx = json.loads(row.get("linked_context") or "{}")
            except (json.JSONDecodeError, TypeError):
                ctx = {}
            if not isinstance(ctx, dict):
                ctx = {}
            existing = ctx.get("notes") or ""
            note = redact_credentials(note)     # often a model's words, read back into prompts
            ctx["notes"] = f"{existing}\n{note}".strip() if existing else note
            if suggested:
                ctx["review_suggested_by"] = source
            if await db.todos.update_if(
                    todo_id, {"review_state": "completed", "completed_at": now,
                              "linked_context": json.dumps(ctx, ensure_ascii=False)},
                    status_in=ACTIVE_STATUSES, review_state_null=True,
                    where_eq={"updated_at": row.get("updated_at")}):
                logger.info("ToDo %s: to review (source=%s)", todo_id[:8], source)
                return True
        logger.info("ToDo %s: changed meanwhile or not active; left as it is", todo_id[:8])
        return False

    async def transition_status(
        self,
        todo_id: str,
        new_status: str,
        *,
        source: str = "manual",
    ) -> bool:
        """Transition a ToDo to a new lifecycle status.

        Lightweight path for status-only updates (mark handled, cancelled,
        in_discussion).  Validates the todo exists and isn't already in a
        terminal state.  Skips Pydantic schema overhead.

        Args:
            todo_id: The ToDo ID.
            new_status: Target status value (must be a valid ToDoStatus).
            source: Who triggered ("manual", "hook", "implicit_match").

        Returns:
            True if transitioned, False if todo not found or already terminal.
        """
        existing = await db.todos.get(todo_id)
        if not existing:
            return False

        current = existing.get("status", "")
        if current in (ToDoStatus.DELETED.value, new_status):
            return False

        await db.todos.update(todo_id, {
            "status": new_status,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })

        # Increment todo_version for context cache invalidation (Req 34.2)

        logger.info("ToDo %s: %s -> %s (source=%s)", todo_id[:8], current, new_status, source)
        return True

    async def keep(self, todo_id: str) -> Optional[bool]:
        """The person keeps an open ToDo nobody touched for long (its Needs You card):
        ``updated_at`` becomes now, so it is no longer stale (attention_authority
        ``_collect_stale_todos``); nothing else changes. None when it does not exist,
        False when it is not open (pending or overdue)."""
        existing = await db.todos.get(todo_id)
        if not existing:
            return None
        if existing.get("status") not in (ToDoStatus.PENDING.value, ToDoStatus.OVERDUE.value):
            return False
        await db.todos.update(todo_id, {"updated_at": datetime.now(timezone.utc).isoformat()})
        logger.info("ToDo %s kept by the person (touched)", todo_id[:8])
        return True

    async def update(self, todo_id: str, data: ToDoUpdate) -> Optional[ToDoResponse]:
        """Update an existing ToDo.

        Args:
            todo_id: The ID of the ToDo to update.
            data: ToDoUpdate schema with fields to update.

        Returns:
            Updated ToDoResponse if found, None otherwise.

        Validates: Requirements 6.4
        """
        existing = await db.todos.get(todo_id)
        if not existing:
            return None

        # Build update dict with only provided fields
        updates = {}
        if data.title is not None:
            updates["title"] = data.title
        if data.description is not None:
            updates["description"] = data.description
        if data.source is not None:
            updates["source"] = data.source
        if data.source_type is not None:
            updates["source_type"] = data.source_type.value
        if data.status is not None:
            updates["status"] = data.status.value
        if data.priority is not None:
            updates["priority"] = data.priority.value
        if data.due_date is not None:
            updates["due_date"] = data.due_date.isoformat()
        if data.linked_context is not None:
            # Persist the work-packet / attachment-refs JSON on edit. Historically
            # dropped here: the schema accepted linked_context (ToDoUpdate) but this
            # method never wrote it, so PUT silently discarded a user's edit to the
            # work packet (next_step, notes, etc.). We store the caller-provided
            # string verbatim (the caller is responsible for read-merge-preserving
            # the full packet — see the frontend edit path); unlike create() we do
            # NOT re-run validate_linked_context (which injects _missing_fields) —
            # a manual edit must not have machinery fields forced onto it.
            updates["linked_context"] = data.linked_context

        if not updates:
            return self._dict_to_response(existing)

        # an edit that leaves a model-written ToDo (or makes one) passes the same gate
        # as its creation: otherwise PUT could put back what create refused
        # model-written before the edit or after it: a request relabelling it is no way around
        model_written = "ai_detected" in (updates.get("source_type"), existing.get("source_type"))
        if model_written and {"title", "description", "source_type"} & updates.keys():
            gated = self.gate_ai_detected(ToDoCreate(
                workspace_id=str(existing.get("workspace_id") or ""),
                title=updates.get("title", existing.get("title") or "-"),
                description=updates.get("description", existing.get("description")),
                source_type="ai_detected"))
            if "title" in updates:
                updates["title"] = gated.title
            if "description" in updates:
                updates["description"] = gated.description
        if "linked_context" in updates and model_written:
            # the work packet of a model-written ToDo is redacted as on creation (it is
            # shown, and put into a dispatched agent's prompt)
            updates["linked_context"] = _redact_context(updates["linked_context"])

        result = await db.todos.update(todo_id, updates)
        if not result:
            return None

        # Increment todo_version for context cache invalidation (Req 34.2)

        logger.info(f"Updated ToDo {todo_id}")
        return self._dict_to_response(result)

    async def delete(self, todo_id: str) -> bool:
        """Soft-delete a ToDo by setting status to 'deleted'.

        Args:
            todo_id: The ID of the ToDo to delete.

        Returns:
            True if deleted, False if not found.

        Validates: Requirements 6.5
        """
        existing = await db.todos.get(todo_id)
        if not existing:
            return False

        await db.todos.update(todo_id, {"status": ToDoStatus.DELETED.value})
        logger.info(f"Soft-deleted ToDo {todo_id}")

        # Increment todo_version for context cache invalidation (Req 34.2)

        return True

    async def convert_to_task(
        self,
        todo_id: str,
        task_data: ToDoConvertToTaskRequest,
    ) -> Optional[dict]:
        """Convert a ToDo to a Task.

        This creates a new Task linked to the ToDo and updates the ToDo
        status to 'handled' with the task_id reference.

        Args:
            todo_id: The ID of the ToDo to convert.
            task_data: ToDoConvertToTaskRequest with task configuration.

        Returns:
            The created Task dict if successful, None if ToDo not found.

        Validates: Requirements 4.7, 4.8, 5.6, 6.6
        """
        todo = await db.todos.get(todo_id)
        if not todo:
            return None

        # Get agent config — file-based for default agent, DB for custom agents
        from core.agent_defaults import build_agent_config
        agent_config = await build_agent_config(task_data.agent_id)
        if not agent_config:
            raise ValueError(f"Agent {task_data.agent_id} not found")

        # Create task with ToDo data
        now = datetime.now(timezone.utc).isoformat()
        task_id = f"task_{uuid4().hex[:12]}"

        task = {
            "id": task_id,
            "agent_id": task_data.agent_id,
            "workspace_id": todo["workspace_id"],
            "session_id": None,
            "status": "draft",  # New tasks start as draft
            "title": task_data.title or todo["title"],
            "description": task_data.description or todo.get("description"),
            "priority": (task_data.priority.value if task_data.priority else todo.get("priority", Priority.NONE.value)),
            "source_todo_id": todo_id,
            "blocked_reason": None,
            "model": agent_config.get("model") or resolve_default_model(),
            "created_at": now,
            "started_at": None,
            "completed_at": None,
            "error": None,
            "work_dir": None,
        }

        # Store task
        await db.tasks.put(task)

        # Update ToDo: set status to handled and link to task
        # Validates: Requirements 4.7, 4.8
        await db.todos.update(todo_id, {
            "status": ToDoStatus.HANDLED.value,
            "task_id": task_id,
        })

        logger.info(f"Converted ToDo {todo_id} to Task {task_id}")
        return task

    async def check_overdue(self) -> int:
        """Background job to check and update overdue ToDos.

        This method scans all ToDos where due_date has passed and status
        is "pending", updating their status to "overdue".

        This is the PRIMARY mechanism for overdue detection (hourly scan).

        Returns:
            Number of ToDos updated to overdue status.

        Validates: Requirements 4.5
        """
        now = datetime.now(timezone.utc)
        updated_count = 0

        # Get all pending ToDos
        pending_todos = await db.todos.list_by_status(ToDoStatus.PENDING.value)

        for todo in pending_todos:
            if todo.get("due_date"):
                due_date = self._parse_datetime(todo["due_date"])
                if due_date and due_date < now:
                    # Re-check status to avoid race with _check_and_update_overdue_single
                    current = await db.todos.get(todo["id"])
                    if current and current.get("status") == ToDoStatus.PENDING.value:
                        await db.todos.update(todo["id"], {
                            "status": ToDoStatus.OVERDUE.value
                        })
                        updated_count += 1
                        logger.debug(f"Marked ToDo {todo['id']} as overdue")

        if updated_count > 0:
            logger.info(f"Overdue check completed: {updated_count} ToDos marked as overdue")

        return updated_count

    async def _check_and_update_overdue_single(self, todo: dict) -> dict:
        """Check and update overdue status for a single ToDo.

        This is the SECONDARY mechanism for overdue detection (on read).

        Args:
            todo: The ToDo dict to check.

        Returns:
            The ToDo dict, potentially with updated status.

        Validates: Requirements 4.6
        """
        if todo.get("status") != ToDoStatus.PENDING.value:
            return todo

        if not todo.get("due_date"):
            return todo

        due_date = self._parse_datetime(todo["due_date"])
        if not due_date:
            return todo

        now = datetime.now(timezone.utc)
        if due_date < now:
            # Guard: re-fetch to avoid race with background check_overdue job
            current = await db.todos.get(todo["id"])
            if current and current.get("status") == ToDoStatus.PENDING.value:
                await db.todos.update(todo["id"], {
                    "status": ToDoStatus.OVERDUE.value
                })
            # Return updated status in response
            todo["status"] = ToDoStatus.OVERDUE.value
            logger.debug(f"Marked ToDo {todo['id']} as overdue (on read)")

        return todo

    async def _find_duplicate(
        self, workspace_id: str, title: str, source: Optional[str]
    ) -> Optional[dict]:
        """Check if an active (pending / overdue / in_discussion) todo with the same
        title+source exists.

        Returns the existing todo dict if found, None otherwise. Handled / cancelled
        todos do NOT block re-creation; an overdue one is still open work, so it does.

        When source is None, matches on title-only (any source).
        When source is provided, requires exact title+source match.
        """
        active_statuses = ACTIVE_STATUSES
        all_todos = await db.todos.list_by_workspace(workspace_id)
        for todo in all_todos:
            if todo.get("status") not in active_statuses:
                continue
            if todo.get("title") != title:
                continue
            # If source provided, require exact match; if None, match any
            if source is not None and todo.get("source") != source:
                continue
            return todo
        return None

    def _is_stale_terminal(self, todo: dict, terminal_statuses: tuple, cutoff_dt: datetime) -> bool:
        """Check if a todo is in terminal state AND older than cutoff.

        Returns False (keep) if updated_at is missing — don't purge items
        without timestamps.
        """
        if todo.get("status") not in terminal_statuses:
            return False
        updated_str = todo.get("updated_at")
        if not updated_str:
            return False  # No timestamp = keep (don't purge unknowns)
        updated_dt = self._parse_datetime(updated_str)
        if not updated_dt:
            return False  # Unparseable = keep
        return updated_dt < cutoff_dt

    def _parse_datetime(self, value: Optional[str]) -> Optional[datetime]:
        """Parse a datetime string to datetime object.

        Args:
            value: ISO format datetime string or None.

        Returns:
            datetime object or None if parsing fails.
        """
        if not value:
            return None
        try:
            # Handle ISO format with or without timezone
            if value.endswith("Z"):
                value = value[:-1] + "+00:00"
            dt = datetime.fromisoformat(value)
            # Ensure timezone-aware
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        except (ValueError, TypeError):
            return None

    def _dict_to_response(self, data: dict) -> ToDoResponse:
        """Convert a database dict to ToDoResponse.

        Args:
            data: Database row dict.

        Returns:
            ToDoResponse Pydantic model.
        """
        return ToDoResponse(
            id=data["id"],
            workspace_id=data["workspace_id"],
            title=data["title"],
            description=data.get("description"),
            source=data.get("source"),
            source_type=data["source_type"],
            status=data["status"],
            priority=data["priority"],
            due_date=self._parse_datetime(data.get("due_date")),
            linked_context=data.get("linked_context"),
            task_id=data.get("task_id"),
            # ToDo flow-closure fields (run_d28de5fd) — Gate-1 C: _dict_to_response is an
            # EXPLICIT field map, so new columns MUST be threaded here or they silently
            # return None in every API response. (linked_context above was a pre-existing
            # drop of the same class, fixed in the same edit.)
            review_state=data.get("review_state"),
            review_kind=data.get("review_kind"),
            dispatched_session_id=data.get("dispatched_session_id"),
            dispatched_tab_label=data.get("dispatched_tab_label"),
            dispatched_at=self._parse_datetime(data.get("dispatched_at")),
            completed_at=self._parse_datetime(data.get("completed_at")),
            reviewed_at=self._parse_datetime(data.get("reviewed_at")),
            created_at=self._parse_datetime(data["created_at"]) or datetime.now(timezone.utc),
            updated_at=self._parse_datetime(data["updated_at"]) or datetime.now(timezone.utc),
        )


# Global instance
todo_manager = ToDoManager()
