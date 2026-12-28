"""ChatThread schemas for the Chat Thread Model.

This module defines the Pydantic models for ChatThread and ChatMessage entities.
ChatThreads bind conversations to the Agent → Task/ToDo
→ Workspace relationship, enabling properly scoped and retrievable chat context.

ChatThreads and ChatMessages are DB-canonical (stored in database, not filesystem).

Requirements: 30.1, 30.2, 30.3, 30.4
"""
from datetime import datetime
from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field


class ChatMode(str, Enum):
    """Chat mode values.
    
    Requirement 30.2: THE System SHALL support ChatThread mode values:
    explore, execute.
    
    - explore: Lightweight conversation mode for exploration and discovery
    - execute: Structured mode for task execution with agent orchestration
    """
    EXPLORE = "explore"
    EXECUTE = "execute"


class MessageRole(str, Enum):
    """Chat message role values.
    
    Requirement 30.4: THE System SHALL support ChatMessage role values:
    user, assistant, tool, system.
    """
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"
    SYSTEM = "system"


class ChatThreadCreate(BaseModel):
    """Request model for creating a new ChatThread.
    
    Requirement 30.1: THE System SHALL store ChatThread entities in the database
    (DB-canonical) with fields: id, workspace_id, agent_id, task_id (nullable),
    todo_id (nullable), mode, title, created_at, updated_at.
    
    Requirement 26.5: Threads reference a ``project_id`` (UUID from
    ``.project.json``) instead of relying solely on ``workspace_id``.
    Threads not associated with any project have ``project_id`` set to
    ``None`` (NULL), indicating a global SwarmWS chat.
    """
    workspace_id: str = Field(..., description="ID of the workspace this ChatThread belongs to")
    agent_id: str = Field(..., description="ID of the agent associated with this thread")
    project_id: Optional[str] = Field(None, description="Project UUID, NULL for global chats")
    task_id: Optional[str] = Field(None, description="ID of the Task this thread is bound to")
    todo_id: Optional[str] = Field(None, description="ID of the ToDo this thread is bound to")
    mode: ChatMode = Field(
        default=ChatMode.EXPLORE,
        description="Mode of the chat thread (explore or execute)"
    )
    title: str = Field(..., min_length=1, max_length=500, description="Title of the chat thread")


class ChatThreadResponse(BaseModel):
    """Response model for ChatThread entities.
    
    Requirement 30.1: THE System SHALL store ChatThread entities in the database
    (DB-canonical) with fields: id, workspace_id, agent_id, task_id (nullable),
    todo_id (nullable), mode, title, created_at, updated_at.
    
    Requirement 26.5: Includes ``project_id`` referencing the project UUID from
    ``.project.json``.  A ``None`` value indicates a global SwarmWS chat not
    associated with any specific project.
    
    Requirement 26.6: ``context_version`` is a lightweight integer counter
    incremented whenever bindings or context-affecting state changes occur.
    Used for cache invalidation in the context snapshot cache.
    """
    id: str = Field(..., description="Unique identifier for the ChatThread")
    workspace_id: str = Field(..., description="ID of the workspace this ChatThread belongs to")
    agent_id: str = Field(..., description="ID of the agent associated with this thread")
    project_id: Optional[str] = Field(None, description="Project UUID, NULL for global chats")
    task_id: Optional[str] = Field(None, description="ID of the Task this thread is bound to")
    todo_id: Optional[str] = Field(None, description="ID of the ToDo this thread is bound to")
    mode: ChatMode = Field(..., description="Mode of the chat thread (explore or execute)")
    title: str = Field(..., description="Title of the chat thread")
    context_version: int = Field(0, description="Version counter for cache invalidation")
    created_at: datetime = Field(..., description="Timestamp when the ChatThread was created")
    updated_at: datetime = Field(..., description="Timestamp when the ChatThread was last updated")


class ChatMessageCreate(BaseModel):
    """Request model for creating a new ChatMessage.
    
    Requirement 30.3: THE System SHALL store ChatMessage entities in the database
    with fields: id, thread_id, role, content, tool_calls (nullable), created_at.
    """
    thread_id: str = Field(..., description="ID of the ChatThread this message belongs to")
    role: MessageRole = Field(..., description="Role of the message sender")
    content: str = Field(..., description="Content of the message")
    tool_calls: Optional[str] = Field(None, description="JSON-encoded tool calls (for assistant messages)")


class ChatMessageResponse(BaseModel):
    """Response model for ChatMessage entities.
    
    Requirement 30.3: THE System SHALL store ChatMessage entities in the database
    with fields: id, thread_id, role, content, tool_calls (nullable), created_at.
    """
    id: str = Field(..., description="Unique identifier for the ChatMessage")
    thread_id: str = Field(..., description="ID of the ChatThread this message belongs to")
    role: MessageRole = Field(..., description="Role of the message sender")
    content: str = Field(..., description="Content of the message")
    tool_calls: Optional[str] = Field(None, description="JSON-encoded tool calls (for assistant messages)")
    created_at: datetime = Field(..., description="Timestamp when the ChatMessage was created")
