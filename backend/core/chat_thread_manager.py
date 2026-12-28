"""ChatThread manager for conversation thread management.

This module provides the ``ChatThreadManager`` class for listing and binding
ChatThread rows (DB-canonical: stored in the database, not the filesystem).

Key public symbols:

- ``ChatThreadManager``       — Main manager class (singleton at module level)
- ``chat_thread_manager``     — Global instance for import convenience

Manager capabilities:

- ``list_threads_by_project`` — List threads scoped to a project UUID
- ``list_global_threads``     — List threads with ``project_id IS NULL``
- ``bind_thread``             — Mid-session task/todo binding with cross-project guardrail

Requirements: 26.1, 26.4, 35.1-35.6, 38.3
"""
import logging
from datetime import datetime, timezone
from typing import List, Optional

from database import db
from schemas.chat_thread import ChatThreadResponse

logger = logging.getLogger(__name__)


class ChatThreadManager:
    """Lists and binds ChatThread rows.

    ChatThreads represent conversation threads bound to a workspace and
    optionally to a Task or ToDo.

    Key Features:
    - Project-scoped thread listing (``list_threads_by_project``)
    - Global (unassociated) thread listing (``list_global_threads``)
    - Mid-session thread binding with cross-project guardrail (``bind_thread``)

    Requirements: 26.1, 26.4, 35.1-35.6, 38.3
    """

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _parse_datetime(self, value: Optional[str]) -> Optional[datetime]:
        """Parse a datetime string to datetime object."""
        if not value:
            return None
        try:
            if value.endswith("Z"):
                value = value[:-1] + "+00:00"
            dt = datetime.fromisoformat(value)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        except (ValueError, TypeError):
            return None

    def _thread_to_response(self, data: dict) -> ChatThreadResponse:
        """Convert a database dict to ChatThreadResponse."""
        return ChatThreadResponse(
            id=data["id"],
            workspace_id=data["workspace_id"],
            agent_id=data["agent_id"],
            project_id=data.get("project_id"),
            task_id=data.get("task_id"),
            todo_id=data.get("todo_id"),
            mode=data["mode"],
            title=data["title"],
            context_version=data.get("context_version", 0),
            created_at=self._parse_datetime(data["created_at"]) or datetime.now(timezone.utc),
            updated_at=self._parse_datetime(data["updated_at"]) or datetime.now(timezone.utc),
        )

    # ------------------------------------------------------------------
    # ChatThread listing and binding
    # ------------------------------------------------------------------

    async def list_threads_by_project(
        self, project_id: str
    ) -> List[ChatThreadResponse]:
        """List all ChatThreads associated with a specific project.

        Delegates to ``db.chat_threads.list_by_project()`` which queries
        threads WHERE ``project_id = ?``.

        Args:
            project_id: The project UUID to filter by.

        Returns:
            List of ChatThreadResponse objects ordered by updated_at DESC.

        Validates: Requirements 26.1
        """
        results = await db.chat_threads.list_by_project(project_id)
        return [self._thread_to_response(r) for r in results]

    async def list_global_threads(self) -> List[ChatThreadResponse]:
        """List all ChatThreads not associated with any project.

        Returns threads where ``project_id IS NULL``, representing global
        SwarmWS chats not bound to a specific project.

        Returns:
            List of ChatThreadResponse objects ordered by updated_at DESC.

        Validates: Requirements 26.4
        """
        results = await db.chat_threads.list_global()
        return [self._thread_to_response(r) for r in results]

    async def bind_thread(
        self,
        thread_id: str,
        task_id: Optional[str] = None,
        todo_id: Optional[str] = None,
        mode: str = "replace",
        force: bool = False,
    ) -> dict:
        """Bind or rebind a thread to a task/todo mid-session.

        Implements the cross-project guardrail: if ``force`` is False and
        the task's project differs from the thread's project, returns an
        error dict with a 409-style conflict message.

        Args:
            thread_id: The thread to bind.
            task_id: Task ID to bind (or None).
            todo_id: ToDo ID to bind (or None).
            mode: ``'replace'`` overwrites existing bindings;
                  ``'add'`` only sets fields that are currently NULL.
            force: If True, bypass the cross-project guardrail.

        Returns:
            On success: dict with ``thread_id``, ``task_id``, ``todo_id``,
            ``context_version``.
            On conflict: dict with ``error`` key and ``status`` = 409.

        Validates: Requirements 35.1, 35.2, 35.3, 35.4, 35.5, 35.6, 38.3
        """
        # Fetch the thread to check existence and project_id
        thread = await db.chat_threads.get(thread_id)
        if not thread:
            logger.warning("Bind attempt on non-existent thread %s", thread_id)
            return {"error": f"Thread {thread_id} not found", "status": 404}

        thread_project_id = thread.get("project_id")

        # Cross-project guardrail (PE Enhancement C)
        if not force and task_id:
            task = await db.tasks.get(task_id)
            if task:
                # Tasks use workspace_id; check if the thread's project
                # context differs from the task's workspace context.
                # If the thread has a project_id, we compare it against
                # the task's workspace_id as a proxy for project ownership.
                task_workspace_id = task.get("workspace_id")
                if (
                    thread_project_id is not None
                    and task_workspace_id is not None
                    and thread_project_id != task_workspace_id
                ):
                    logger.debug(
                        "Cross-project binding blocked: thread=%s "
                        "thread_project=%s task_workspace=%s mode=%s",
                        thread_id, thread_project_id, task_workspace_id, mode,
                    )
                    return {
                        "error": (
                            f"Task belongs to workspace '{task_workspace_id}'. "
                            f"Thread is associated with project '{thread_project_id}'. "
                            "Binding cross-project tasks may cause context confusion. "
                            "Re-send with force=true to override."
                        ),
                        "status": 409,
                    }

        # Delegate to DB layer
        updated = await db.chat_threads.bind_thread(
            thread_id, task_id, todo_id, mode
        )
        if not updated:
            logger.warning("Bind failed — thread %s not found in DB", thread_id)
            return {"error": f"Thread {thread_id} not found", "status": 404}

        context_version = updated.get("context_version", 0)

        logger.debug(
            "Binding change: thread=%s task=%s todo=%s mode=%s "
            "context_version=%d",
            thread_id, task_id, todo_id, mode, context_version,
        )

        return {
            "thread_id": thread_id,
            "task_id": updated.get("task_id"),
            "todo_id": updated.get("todo_id"),
            "context_version": context_version,
        }


# Global instance
chat_thread_manager = ChatThreadManager()
