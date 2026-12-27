"""ToDo/Signal manager for incoming work item management.

This module provides the ToDoManager class for managing ToDo entities,
which represent incoming work signals in the Daily Work Operating Loop.
In the UI, these are displayed as "Signals" but the technical entity
name is "ToDo".

Requirements: 4.1-4.9, 6.1-6.8
"""
import json
import logging
from datetime import datetime, timezone, timedelta
from typing import Optional
from uuid import uuid4

from database import db
from schemas.todo import (
    ToDoCreate,
    ToDoUpdate,
    ToDoResponse,
    ToDoStatus,
    validate_linked_context,
)

logger = logging.getLogger(__name__)

#: the statuses an automatic write may change (handled / cancelled / deleted are final)
ACTIVE_STATUSES = ("pending", "overdue", "in_discussion")


class AutomaticToDoRefused(ValueError):
    """A model tried to create a ToDo on its own (``ai_detected``): never written."""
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


#: the work-packet keys only the product writes (to_review; the close judge's record,
#: core/todo_close_judge); confirm and the judge read them, so no edit sets or drops one
REVIEW_MARKS = ("review_suggested_by", "review_suggested_then", "close_judge")


def _keep_review_marks(incoming: Optional[str], stored: Optional[str]) -> Optional[str]:
    """*incoming* (an edit's work packet) with the review marks as *stored* holds them: an
    edit neither adds, changes nor drops one. Text that is not a JSON object is kept as it
    is (it holds no marks)."""
    try:
        new = json.loads(incoming) if incoming else None
    except (json.JSONDecodeError, TypeError):
        return incoming
    if not isinstance(new, dict):
        return incoming
    try:
        old = json.loads(stored) if stored else {}
    except (json.JSONDecodeError, TypeError):
        old = {}
    old = old if isinstance(old, dict) else {}
    for key in REVIEW_MARKS:
        new.pop(key, None)
        if key in old:
            new[key] = old[key]
    return json.dumps(new, ensure_ascii=False)


def _stored_object(value) -> Optional[dict]:
    """A stored JSON-object column (the table read may already have parsed it) as a dict."""
    from core.todo_conditions import loads_stored
    return loads_stored(value)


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

    async def create(self, data: ToDoCreate, *, by_person: bool = False) -> ToDoResponse:
        """Create a new ToDo.

        Args:
            data: ToDoCreate schema with ToDo details.
                  If workspace_id is not provided, defaults to SwarmWS.
            by_person: the person writes it themselves (``POST /api/todos`` with the
                  person's caller: the app's form, a click); any other caller is a model.

        Every create passes the admission checks first (core/todo_admission: a priority,
        an owner, a start condition for Swarm's, and for a model's ToDo the reasons and
        the work packet), whatever its source: AdmissionError (a ValueError) and nothing
        is written.

        No ToDo is made by a model on its own (the person's rule, 2026-12-24): an
        ``ai_detected`` create (CDF, a Bot, any unattended writer) is refused with
        ``AutomaticToDoRefused`` (a ValueError) and nothing is written. A ToDo comes only
        from the person (the app's form, a click) or from an agent the person asked for one.

        Returns:
            ToDoResponse: The created ToDo (or existing if deduplicated).

        Validates: Requirements 1.3, 4.1, 6.2
        """
        import asyncio as _asyncio
        from core import todo_admission
        if data.source_type.value == "ai_detected":
            raise AutomaticToDoRefused(
                "no ToDo is created automatically: a ToDo is made only when the person asks for one")
        admitted = await _asyncio.to_thread(todo_admission.check, data, by_person=by_person)

        # Default workspace_id to SwarmWS if not provided
        workspace_id = data.workspace_id
        if not workspace_id:
            workspace_id = await self._get_default_workspace_id()
            logger.debug(f"Defaulting workspace_id to SwarmWS: {workspace_id}")

        from core.credential_patterns import redact_credentials
        from core.todo_conditions import dumps, normalize_source_ref, parse
        # a completion condition is checked before anything is written (ConditionError is
        # a ValueError: POST answers 400); a new one cannot already have passed its date
        done_when = dumps(parse(data.done_when, new=True)) if data.done_when is not None else None
        # stored, shown and compared without a credential a link may carry (every source)
        source_ref = normalize_source_ref(redact_credentials(data.source_ref)
                                          if data.source_ref else None)

        # Dedup gate. A ToDo about an external object (source_ref) is that object's one
        # open ToDo, whatever its title (an email or Slack triage words the same reminder
        # differently each time); two objects sharing a title are two ToDos. One waiting in
        # review takes no new work (the person would confirm it and lose the new request).
        # Otherwise an open ToDo with the same title(+source) is returned instead of a
        # duplicate.
        if source_ref:
            existing = await db.todos.find_open_by_source_ref(
                source_ref, status_in=ACTIVE_STATUSES, review_state_null=True)
            if existing:
                logger.debug("Dedup gate: todo %s is open for the same source object", existing["id"][:8])
                return self._dict_to_response(existing)
        elif data.title:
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
            "source_ref": source_ref,
            "done_when": done_when,
            **admitted,
            "created_at": now,
            "updated_at": now,
        }

        result = await db.todos.put(todo_dict)
        logger.info(f"Created ToDo {todo_id} in workspace {workspace_id}")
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
        """The gate for a ToDo a model wrote (``ai_detected``): no new one is created
        (``create`` refuses it, ``AutomaticToDoRefused``), so this guards an edit of one
        made before 2026-12-24 (PUT /api/todos, ``update``): credentials redacted (in the title, the description and every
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
                                       "linked_context": _redact_context(data.linked_context),
                                       "source_ref": redact_credentials(data.source_ref)
                                       if data.source_ref else data.source_ref})

    async def list_all(self) -> "list[dict]":
        """Every ToDo row, any status (single-workspace model)."""
        return list(await db.todos.list())

    async def to_review(self, todo_id: str, note: str, *, source: str,
                        suggested: bool = False, marks: Optional[dict] = None) -> bool:
        """Put an active ToDo with no review state into review (``review_state=
        'completed'``, status unchanged; the person's Confirm sets ``handled``, and a ToDo
        Swarm made is also closed when its completion condition holds: ``close_on_fact``),
        appending *note* to its ``linked_context.notes`` in the same write. ONE
        conditional write per try (``db.todos.update_if``, only while the row is as
        read), so a Confirm, Reject or edit made meanwhile wins. True when it moved.

        ``suggested``: something other than the person said the work is done (a model,
        or a met condition on the person's own ToDo); the mark ``review_suggested_by``
        records who said so. Only the person confirms it. *marks*: more keys for the work
        packet in the same write (a condition's suggestion records ``review_suggested_then``,
        which ``confirm`` reads)."""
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
            ctx.pop("review_suggested_then", None)    # each review carries its own marks
            ctx.update(marks or {})
            if await db.todos.update_if(
                    todo_id, {"review_state": "completed", "completed_at": now,
                              "linked_context": json.dumps(ctx, ensure_ascii=False)},
                    status_in=ACTIVE_STATUSES, review_state_null=True,
                    where_eq={"updated_at": row.get("updated_at")}):
                logger.info("ToDo %s: to review (source=%s)", todo_id[:8], source)
                return True
        logger.info("ToDo %s: changed meanwhile or not active; left as it is", todo_id[:8])
        return False

    async def attach_condition(self, todo_id: str, cond: dict, note: str) -> bool:
        """Give an open ToDo the completion condition *cond* (already parsed:
        core/todo_conditions.parse) and append *note* (what was done; redacted) to its work
        packet's notes, in ONE conditional write on the row as read (a concurrent edit or
        close wins after the retries). True when it was written."""
        from core.credential_patterns import redact_credentials
        from core.todo_conditions import dumps
        note = redact_credentials(note)
        for _ in range(_CAS_TRIES):
            row = await db.todos.get(todo_id)
            if not row or row.get("status") not in ACTIVE_STATUSES:
                return False
            try:
                ctx = json.loads(row.get("linked_context") or "{}")
            except (json.JSONDecodeError, TypeError):
                ctx = {}
            ctx = ctx if isinstance(ctx, dict) else {}
            existing = ctx.get("notes") or ""
            ctx["notes"] = f"{existing}\n{note}".strip() if existing else note
            if await db.todos.update_if(
                    todo_id, {"done_when": dumps(cond),
                              "linked_context": json.dumps(ctx, ensure_ascii=False)},
                    status_in=ACTIVE_STATUSES, where_eq={"updated_at": row.get("updated_at")}):
                return True
        return False

    async def attach_on_dispatch(self, todo_id: str, member: str) -> dict:
        """A Swarm Out dispatch that carries this ToDo's work went out as the run or plan
        *member* (``so_…`` / ``pl_…``; ``swarm_out ... --todo``): give the ToDo the
        condition that waits for it (core/todo_conditions.add_dispatch decides: attached,
        added to the dispatch's own condition, already there, or skipped with the reason)
        and a note saying so, in ONE conditional write on the row as read (an edit, a
        close or another dispatch meanwhile is read again, up to the retries). Returns
        ``{"result", "attached": bool, "reason", "done_when"}``; ``result`` is
        ``attached | added | already | skipped | removed`` (``removed``: the dispatch's
        condition would have grown past what one condition holds, so it was removed and
        the ToDo is open work again). Never raises for the ToDo's state: the dispatch has
        gone out whatever this answers."""
        import asyncio as _asyncio
        from core.credential_patterns import redact_credentials
        from core.todo_conditions import add_dispatch, describe_condition, dumps
        for _ in range(_CAS_TRIES):
            row = await db.todos.get(todo_id)
            if not row:
                return {"result": "skipped", "attached": False, "reason": f"there is no ToDo {todo_id}"}
            if row.get("status") not in ACTIVE_STATUSES:
                return {"result": "skipped", "attached": False,
                        "reason": f"the ToDo is closed ({row.get('status')}); left as it is"}
            if row.get("review_state"):
                return {"result": "skipped", "attached": False,
                        "reason": "the ToDo waits for the person's confirmation; left as it is"}
            try:
                ctx = json.loads(row.get("linked_context") or "{}")
            except (json.JSONDecodeError, TypeError):
                ctx = {}
            ctx = ctx if isinstance(ctx, dict) else {}
            cond, result, reason = await _asyncio.to_thread(add_dispatch, row.get("done_when"), member,
                                                            ctx.get("dispatch_rejoin"))
            if result in ("skipped", "already"):
                return {"result": result, "attached": result == "already", "reason": reason,
                        "done_when": _stored_object(row.get("done_when"))}
            ctx.pop("dispatch_rejoin", None)        # taken into this condition, or dropped with it
            stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
            if result == "full":
                note = f"[{stamp}] Dispatched again as {member}, but {reason}. It is open work again."
                updates = {"done_when": None}
            else:
                note = (f"[{stamp}] Dispatched to Swarm Out as {member}: it now waits for "
                        f"{describe_condition(cond)} (attached by the dispatch) and closes once "
                        "that is accepted (a plan: once it is finished and every package is).")
                updates = {"done_when": dumps(cond)}
            existing = ctx.get("notes") or ""
            note = redact_credentials(note)
            ctx["notes"] = f"{existing}\n{note}".strip() if existing else note
            updates["linked_context"] = json.dumps(ctx, ensure_ascii=False)
            if await db.todos.update_if(todo_id, updates, status_in=ACTIVE_STATUSES, review_state_null=True,
                                        where_eq={"updated_at": row.get("updated_at")}):
                logger.info("ToDo %s: dispatch %s %s", todo_id[:8], member, result)
                if result == "full":
                    return {"result": "removed", "attached": False, "reason": reason, "done_when": None}
                return {"result": result, "attached": True, "reason": "", "done_when": cond}
        return {"result": "skipped", "attached": False,
                "reason": "the ToDo kept changing while the condition was written; left as it is"}

    async def close_on_fact(self, row: dict, evidence: dict) -> bool:
        """Close a ToDo Swarm made because its completion condition holds
        (core/todo_conditions): ``then: done`` -> ``handled``, review ``confirmed`` of kind
        ``auto``; ``then: expire`` -> ``cancelled`` (a review suggestion it had is dropped).
        *evidence* goes into ``closed_by``; nothing else of the ToDo changes. ONE
        conditional write on *row* as read (still open, unchanged since, still Swarm's), so a
        person's edit, Confirm or close made meanwhile wins. Never for the person's own ToDo
        (``todo_conditions.owner_is_person``: only their Confirm closes it). True when it
        was closed."""
        from core.todo_conditions import owner_is_person
        if owner_is_person(row):
            return False
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
        closed_by = json.dumps(evidence, ensure_ascii=False, sort_keys=True)
        if evidence.get("then") == "expire":
            updates = {"status": ToDoStatus.CANCELLED.value, "review_state": None,
                       "closed_by": closed_by}
        else:
            updates = {"status": ToDoStatus.HANDLED.value, "review_state": "confirmed",
                       "review_kind": "auto", "reviewed_at": now,
                       "completed_at": row.get("completed_at") or now, "closed_by": closed_by}
        moved = await db.todos.update_if(
            row["id"], updates, status_in=ACTIVE_STATUSES,
            where_eq={"updated_at": row.get("updated_at"), "source_type": row.get("source_type")})
        if moved:
            logger.info("ToDo %s: closed by Swarm (%s, %s)", row["id"][:8],
                        updates["status"], evidence.get("source"))
        return moved

    async def confirm(self, todo_id: str) -> bool:
        """The person confirms a ToDo waiting in review (open, ``review_state='completed'``):
        ``handled``, review ``confirmed`` of kind ``manual``; ``cancelled`` instead when what
        it waits on is a lapse (a date condition with ``then: expire`` suggested it:
        ``review_suggested_then``). One conditional write on the row as read: True when it
        was in review and is now closed."""
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
        row = await db.todos.get(todo_id)
        if not row or row.get("status") not in ACTIVE_STATUSES or row.get("review_state") != "completed":
            return False
        try:
            ctx = json.loads(row.get("linked_context") or "{}")
        except (json.JSONDecodeError, TypeError):
            ctx = None
        updates: dict = {"review_state": "confirmed", "review_kind": "manual", "reviewed_at": now}
        lapsed = False
        if isinstance(ctx, dict) and "review_suggested_then" in ctx:
            # the mark is this review's only: cleared with it (a work packet that holds
            # none, or is not a JSON object, is not written)
            lapsed = ctx.pop("review_suggested_then") == "expire"
            updates["linked_context"] = json.dumps(ctx, ensure_ascii=False)
        status = ToDoStatus.CANCELLED.value if lapsed else ToDoStatus.HANDLED.value
        moved = await db.todos.update_if(
            todo_id, {"status": status, **updates},
            status_in=ACTIVE_STATUSES,
            where_eq={"review_state": "completed", "updated_at": row.get("updated_at")})
        if moved:
            logger.info("ToDo %s: confirmed by the person (%s)", todo_id[:8], status)
        return moved

    async def detach_condition(self, row: dict, evidence: Optional[dict], *,
                               why: str = "", keep: "Optional[list[str]]" = None) -> bool:
        """The fact *row*'s condition waits for can no longer come (the Swarm Out run it
        names ended without being accepted, a toolkit state that is final; *evidence* says
        what was seen), or the stored condition cannot be checked at all (*evidence* None,
        *why* the reason): the condition is removed and a note says so, so the ToDo is plain
        open work again instead of waiting forever. *keep*: the runs and plans of a
        dispatch's condition that can still be accepted, kept in the work packet
        (``dispatch_rejoin``) for the ToDo's next dispatch to wait for too. One conditional
        write on the row as read. True when written."""
        from core.todo_conditions import describe
        try:
            ctx = json.loads(row.get("linked_context") or "{}")
        except (json.JSONDecodeError, TypeError):
            ctx = {}
        ctx = ctx if isinstance(ctx, dict) else {}
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
        if evidence is not None:
            note = (f"[{stamp}] What it waited for ended otherwise: {describe(evidence)}. "
                    "It is open work again.")
        else:
            note = (f"[{stamp}] Its completion condition could not be checked ({why[:200]}) "
                    "and was removed. It is open work again.")
        ctx.pop("dispatch_rejoin", None)
        if keep:
            ctx["dispatch_rejoin"] = ",".join(keep)
            note += (f" The rest of its work ({', '.join(keep)}) is still counted: the next dispatch "
                     "of this ToDo waits for it too.")
        existing = ctx.get("notes") or ""
        ctx["notes"] = f"{existing}\n{note}".strip() if existing else note
        moved = await db.todos.update_if(
            row["id"], {"done_when": None, "linked_context": json.dumps(ctx, ensure_ascii=False)},
            status_in=ACTIVE_STATUSES, where_eq={"updated_at": row.get("updated_at")})
        if moved:
            logger.info("ToDo %s: its condition ended otherwise; open work again", row["id"][:8])
        return moved

    async def reopen(self, todo_id: str) -> bool:
        """The person reopens a ToDo: one waiting in review goes back to open work (its review,
        suggestion and ``done_when`` cleared); one that is closed (``handled`` / ``cancelled``, by Swarm or
        anyone) goes back to ``pending`` with its review, dispatch, ``closed_by`` and
        ``done_when`` cleared, so the fact it was closed on does not close it again. A note in
        its work packet says so (and why Swarm had closed it). One conditional write per try
        on the row as read. The close judge's record (``linked_context.close_judge``) is
        removed in either case. True when it was reopened."""
        from core.todo_conditions import describe, loads_stored
        for _ in range(_CAS_TRIES):
            row = await db.todos.get(todo_id)
            if not row:
                return False
            status = row.get("status")
            try:
                ctx = json.loads(row.get("linked_context") or "{}")
            except (json.JSONDecodeError, TypeError):
                ctx = {}
            ctx = ctx if isinstance(ctx, dict) else {}
            stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
            # the close judge's record and its count go with what it judged (design §4)
            ctx.pop("close_judge", None)
            if status in ACTIVE_STATUSES and row.get("review_state") == "completed":
                by = ctx.pop("review_suggested_by", None)
                ctx.pop("review_suggested_then", None)
                note = f"[{stamp}] Reopened by the person: not done yet."
                if by == "condition" or row.get("done_when"):
                    note += (" Its completion condition was removed so the same fact does not "
                             "send it back for confirmation.")
                updates = {"review_state": None, "review_kind": None, "completed_at": None,
                           "reviewed_at": None, "done_when": None}
                status_in: tuple = ACTIVE_STATUSES
            elif status in (ToDoStatus.HANDLED.value, ToDoStatus.CANCELLED.value):
                ctx.pop("dispatch_rejoin", None)    # its work is not carried into a new one
                ctx.pop("review_suggested_by", None)
                ctx.pop("review_suggested_then", None)
                evidence = loads_stored(row.get("closed_by"))
                note = f"[{stamp}] Reopened by the person."
                if evidence and evidence.get("by") == "close_judge":
                    note += (" Swarm had closed it on the close judge's verdict; the record was "
                             "removed.")
                elif evidence:
                    note += (f" Swarm had closed it because {describe(evidence)}; its completion "
                             "condition was removed so the same fact does not close it again.")
                updates = {"status": ToDoStatus.PENDING.value, "review_state": None,
                           "review_kind": None, "completed_at": None, "reviewed_at": None,
                           "closed_by": None, "done_when": None, "dispatched_session_id": None,
                           "dispatched_tab_label": None, "dispatched_at": None}
                status_in = (ToDoStatus.HANDLED.value, ToDoStatus.CANCELLED.value)
            else:
                return False
            existing = ctx.get("notes") or ""
            ctx["notes"] = f"{existing}\n{note}".strip() if existing else note
            updates["linked_context"] = json.dumps(ctx, ensure_ascii=False)
            if await db.todos.update_if(todo_id, updates, status_in=status_in,
                                        where_eq={"updated_at": row.get("updated_at")}):
                logger.info("ToDo %s: reopened by the person (was %s)", todo_id[:8], status)
                return True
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

        logger.info("ToDo %s: %s -> %s (source=%s)", todo_id[:8], current, new_status, source)
        return True

    async def update(self, todo_id: str, data: ToDoUpdate, *,
                     as_read: Optional[dict] = None) -> Optional[ToDoResponse]:
        """Update an existing ToDo.

        Args:
            todo_id: The ID of the ToDo to update.
            data: ToDoUpdate schema with fields to update.
            as_read: an automatic write's row as it read it: the update is then ONE
                conditional write, applied only while the ToDo is open, out of review
                and unchanged since that read (its ``updated_at``), so a person's
                close, Confirm or edit made meanwhile wins (``db.todos.update_if``).

        Returns:
            Updated ToDoResponse if found (and, with *as_read*, written), None otherwise.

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
            if data.priority.value not in ("high", "medium", "low"):
                raise ValueError("a ToDo's priority is high, medium or low (none is not written)")
            updates["priority"] = data.priority.value
        if data.priority_reason is not None:
            updates["priority_reason"] = " ".join(data.priority_reason.split()) or None
        if data.owner is not None or data.person_reason is not None or data.start_when is not None:
            from core.todo_admission import effective_owner, parse_start
            owner = data.owner.value if data.owner is not None else effective_owner(existing)
            if data.owner is not None:
                updates["owner"] = owner
            if data.person_reason is not None:
                updates["person_reason"] = data.person_reason.value
            if data.start_when is not None:
                import asyncio as _asyncio
                updates["start_when"] = json.dumps(await _asyncio.to_thread(parse_start, data.start_when),
                                                   ensure_ascii=False, sort_keys=True)
            # the shapes create admits: Swarm's own ToDo has a start condition and no
            # person_reason; the person's has no start condition
            if owner == "swarm":
                if not (updates.get("start_when") or existing.get("start_when")):
                    from core.todo_admission import NO_START
                    raise ValueError(NO_START)
                if data.person_reason is not None:
                    raise ValueError("person_reason is for a ToDo of the person's")
                updates["person_reason"] = None
            elif data.start_when is not None:
                raise ValueError("start_when is for a ToDo of Swarm's (owner=swarm)")
            elif data.owner is not None:
                updates["start_when"] = None
        if data.due_date is not None:
            updates["due_date"] = data.due_date.isoformat()
        elif "due_date" in data.model_fields_set:
            updates["due_date"] = None      # sent as null: the person took the date off
        if ("due_date" in updates and "status" not in updates
                and existing.get("status") == ToDoStatus.OVERDUE.value):
            # overdue only by the day it had: with another, or none, it is open work again
            due = self._parse_datetime(updates["due_date"])
            if due is None or due > datetime.now(timezone.utc):
                updates["status"] = ToDoStatus.PENDING.value
        if data.linked_context is not None:
            # Persist the work-packet / attachment-refs JSON on edit. Historically
            # dropped here: the schema accepted linked_context (ToDoUpdate) but this
            # method never wrote it, so PUT silently discarded a user's edit to the
            # work packet (next_step, notes, etc.). We store the caller-provided
            # string verbatim (the caller is responsible for read-merge-preserving
            # the full packet — see the frontend edit path); unlike create() we do
            # NOT re-run validate_linked_context (which injects _missing_fields) —
            # a manual edit must not have machinery fields forced onto it. The review
            # marks the product writes (who suggested the ToDo done, whether it is a
            # lapse) stay as stored: confirm reads them, so no edit sets or forges them.
            updates["linked_context"] = _keep_review_marks(data.linked_context,
                                                           existing.get("linked_context"))

        if data.done_when is not None:
            from core.todo_conditions import attachable, dumps, parse
            cond = parse(data.done_when, new=True)
            attachable(cond)
            updates["done_when"] = dumps(cond)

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

        if as_read is not None:
            if not await db.todos.update_if(
                    todo_id, updates, status_in=ACTIVE_STATUSES, review_state_null=True,
                    where_eq={"updated_at": as_read.get("updated_at")}):
                logger.info("ToDo %s: changed meanwhile or not open; left as it is", todo_id[:8])
                return None
            result = await db.todos.get(todo_id)
        else:
            result = await db.todos.update(todo_id, updates)
        if not result:
            return None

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

        return True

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
        from core.todo_admission import effective_owner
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
            source_ref=data.get("source_ref"),
            done_when=_stored_object(data.get("done_when")),
            closed_by=_stored_object(data.get("closed_by")),
            owner=effective_owner(data),
            person_reason=data.get("person_reason"),
            start_when=_stored_object(data.get("start_when")),
            priority_reason=data.get("priority_reason"),
            created_at=self._parse_datetime(data["created_at"]) or datetime.now(timezone.utc),
            updated_at=self._parse_datetime(data["updated_at"]) or datetime.now(timezone.utc),
        )


# Global instance
todo_manager = ToDoManager()
