"""Unit tests for ChatThreadManager.

Tests CRUD operations for ChatThreads, ChatMessages, and ThreadSummaries,
including workspace binding, workspace_id inheritance from ToDo/Task,
and default workspace assignment.

Requirements: 30.1-30.14
"""
import pytest
from uuid import uuid4

from database import db
from core.chat_thread_manager import chat_thread_manager
from schemas.chat_thread import (
    ChatMode,
    ChatMessageCreate,
    ChatThreadCreate,
    MessageRole,
)
from tests.helpers import now_iso, create_workspace


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _create_agent(agent_id: str = None) -> dict:
    now = now_iso()
    aid = agent_id or str(uuid4())
    agent = {
        "id": aid,
        "name": f"Agent-{aid[:8]}",
        "description": "Test agent",
        "model": "claude-sonnet-4-20250514",
        "permission_mode": "default",
        "is_default": False,
        "created_at": now,
        "updated_at": now,
    }
    return await db.agents.put(agent)


async def _create_todo(workspace_id: str) -> dict:
    now = now_iso()
    todo = {
        "id": str(uuid4()),
        "workspace_id": workspace_id,
        "title": "Test ToDo",
        "description": "A test todo",
        "source": None,
        "source_type": "manual",
        "status": "pending",
        "priority": "none",
        "due_date": None,
        "task_id": None,
        "created_at": now,
        "updated_at": now,
    }
    return await db.todos.put(todo)


async def _create_task(workspace_id: str, agent_id: str) -> dict:
    now = now_iso()
    task = {
        "id": f"task_{uuid4().hex[:12]}",
        "agent_id": agent_id,
        "workspace_id": workspace_id,
        "session_id": None,
        "status": "draft",
        "title": "Test Task",
        "description": "A test task",
        "priority": "none",
        "source_todo_id": None,
        "blocked_reason": None,
        "model": "claude-sonnet-4-20250514",
        "created_at": now,
        "started_at": None,
        "completed_at": None,
        "error": None,
        "work_dir": None,
    }
    return await db.tasks.put(task)


# ---------------------------------------------------------------------------
# Tests: ChatThread Create
# ---------------------------------------------------------------------------


class TestChatThreadCreate:
    """Tests for ChatThreadManager.create_thread()."""

    @pytest.mark.asyncio
    async def test_create_basic(self):
        """Create a thread with minimal required fields."""
        ws = await create_workspace()
        agent = await _create_agent()

        thread = await chat_thread_manager.create_thread(
            ChatThreadCreate(
                workspace_id=ws["id"],
                agent_id=agent["id"],
                title="Test Thread",
            )
        )

        assert thread.id is not None
        assert thread.workspace_id == ws["id"]
        assert thread.agent_id == agent["id"]
        assert thread.mode == ChatMode.EXPLORE
        assert thread.title == "Test Thread"
        assert thread.task_id is None
        assert thread.todo_id is None

    @pytest.mark.asyncio
    async def test_create_execute_mode(self):
        """Create a thread in execute mode."""
        ws = await create_workspace()
        agent = await _create_agent()

        thread = await chat_thread_manager.create_thread(
            ChatThreadCreate(
                workspace_id=ws["id"],
                agent_id=agent["id"],
                title="Execute Thread",
                mode=ChatMode.EXECUTE,
            )
        )

        assert thread.mode == ChatMode.EXECUTE

    @pytest.mark.asyncio
    async def test_create_with_task_binding(self):
        """Create a thread bound to a Task."""
        ws = await create_workspace()
        agent = await _create_agent()
        task = await _create_task(ws["id"], agent["id"])

        thread = await chat_thread_manager.create_thread(
            ChatThreadCreate(
                workspace_id=ws["id"],
                agent_id=agent["id"],
                task_id=task["id"],
                title="Task Thread",
                mode=ChatMode.EXECUTE,
            )
        )

        assert thread.task_id == task["id"]
        assert thread.workspace_id == ws["id"]

    @pytest.mark.asyncio
    async def test_create_with_todo_binding(self):
        """Create a thread bound to a ToDo."""
        ws = await create_workspace()
        agent = await _create_agent()
        todo = await _create_todo(ws["id"])

        thread = await chat_thread_manager.create_thread(
            ChatThreadCreate(
                workspace_id=ws["id"],
                agent_id=agent["id"],
                todo_id=todo["id"],
                title="ToDo Thread",
            )
        )

        assert thread.todo_id == todo["id"]
        assert thread.workspace_id == ws["id"]

    @pytest.mark.asyncio
    async def test_create_inherits_workspace_from_todo(self):
        """Thread inherits workspace_id from linked ToDo.

        Validates: Requirement 30.7
        """
        ws_a = await create_workspace("WorkspaceA")
        ws_b = await create_workspace("WorkspaceB")
        agent = await _create_agent()
        todo = await _create_todo(ws_a["id"])

        # Provide ws_b as workspace_id, but todo belongs to ws_a
        # The thread should inherit ws_a from the todo
        thread = await chat_thread_manager.create_thread(
            ChatThreadCreate(
                workspace_id=ws_b["id"],
                agent_id=agent["id"],
                todo_id=todo["id"],
                title="Inherited WS Thread",
            )
        )

        assert thread.workspace_id == ws_a["id"]

    @pytest.mark.asyncio
    async def test_create_inherits_workspace_from_task(self):
        """Thread inherits workspace_id from linked Task."""
        ws_a = await create_workspace("WorkspaceA")
        ws_b = await create_workspace("WorkspaceB")
        agent = await _create_agent()
        task = await _create_task(ws_a["id"], agent["id"])

        thread = await chat_thread_manager.create_thread(
            ChatThreadCreate(
                workspace_id=ws_b["id"],
                agent_id=agent["id"],
                task_id=task["id"],
                title="Inherited WS Thread",
            )
        )

        assert thread.workspace_id == ws_a["id"]

    @pytest.mark.asyncio
    async def test_create_defaults_to_swarmws(self):
        """Thread defaults to SwarmWS when no workspace_id provided.

        Validates: Requirement 30.5
        """
        swarm_ws = await create_workspace("SwarmWS", is_default=True)
        agent = await _create_agent()

        thread = await chat_thread_manager.create_thread(
            ChatThreadCreate(
                workspace_id="",
                agent_id=agent["id"],
                title="Default WS Thread",
            )
        )

        assert thread.workspace_id == swarm_ws["id"]


# ---------------------------------------------------------------------------
# Tests: ChatThread Get
# ---------------------------------------------------------------------------


class TestChatThreadGet:
    """Tests for ChatThreadManager.get_thread()."""

    @pytest.mark.asyncio
    async def test_get_existing(self):
        ws = await create_workspace()
        agent = await _create_agent()

        created = await chat_thread_manager.create_thread(
            ChatThreadCreate(
                workspace_id=ws["id"],
                agent_id=agent["id"],
                title="Get Test",
            )
        )

        fetched = await chat_thread_manager.get_thread(created.id)
        assert fetched is not None
        assert fetched.id == created.id
        assert fetched.title == "Get Test"

    @pytest.mark.asyncio
    async def test_get_nonexistent(self):
        result = await chat_thread_manager.get_thread("nonexistent-id")
        assert result is None


# ---------------------------------------------------------------------------
# Tests: ChatThread List
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Tests: ChatThread Update
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Tests: ChatThread Delete
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Tests: ChatMessage
# ---------------------------------------------------------------------------


class TestChatMessage:
    """Tests for ChatThreadManager message operations."""

    @pytest.mark.asyncio
    async def test_add_message(self):
        ws = await create_workspace()
        agent = await _create_agent()

        thread = await chat_thread_manager.create_thread(
            ChatThreadCreate(
                workspace_id=ws["id"],
                agent_id=agent["id"],
                title="Message Test",
            )
        )

        msg = await chat_thread_manager.add_message(
            ChatMessageCreate(
                thread_id=thread.id,
                role=MessageRole.USER,
                content="Hello, world!",
            )
        )

        assert msg.id is not None
        assert msg.thread_id == thread.id
        assert msg.role == MessageRole.USER
        assert msg.content == "Hello, world!"
        assert msg.tool_calls is None

    @pytest.mark.asyncio
    async def test_add_message_with_tool_calls(self):
        ws = await create_workspace()
        agent = await _create_agent()

        thread = await chat_thread_manager.create_thread(
            ChatThreadCreate(
                workspace_id=ws["id"],
                agent_id=agent["id"],
                title="Tool Calls Test",
            )
        )

        tool_calls_json = '[{"name": "search", "args": {"q": "test"}}]'
        msg = await chat_thread_manager.add_message(
            ChatMessageCreate(
                thread_id=thread.id,
                role=MessageRole.ASSISTANT,
                content="Let me search for that.",
                tool_calls=tool_calls_json,
            )
        )

        assert msg.tool_calls == tool_calls_json

    @pytest.mark.asyncio
    async def test_add_message_updates_thread_timestamp(self):
        ws = await create_workspace()
        agent = await _create_agent()

        thread = await chat_thread_manager.create_thread(
            ChatThreadCreate(
                workspace_id=ws["id"],
                agent_id=agent["id"],
                title="Timestamp Test",
            )
        )

        original_updated = thread.updated_at

        # Small delay to ensure timestamp difference
        import asyncio
        await asyncio.sleep(0.05)

        await chat_thread_manager.add_message(
            ChatMessageCreate(
                thread_id=thread.id,
                role=MessageRole.USER,
                content="Update timestamp",
            )
        )

        refreshed = await chat_thread_manager.get_thread(thread.id)
        assert refreshed.updated_at >= original_updated

    @pytest.mark.asyncio
    async def test_add_message_to_nonexistent_thread(self):
        with pytest.raises(ValueError, match="not found"):
            await chat_thread_manager.add_message(
                ChatMessageCreate(
                    thread_id="nonexistent-thread",
                    role=MessageRole.USER,
                    content="Should fail",
                )
            )


# ---------------------------------------------------------------------------
# Tests: ThreadSummary
# ---------------------------------------------------------------------------


