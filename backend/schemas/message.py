"""Message and Chat-related Pydantic models."""
from pydantic import BaseModel, Field, field_validator
from typing import Literal, Any
from datetime import datetime


# Multimodal content block types for file attachments
class ImageSourceBase64(BaseModel):
    """Base64 image source."""
    type: Literal["base64"] = "base64"
    media_type: str  # "image/png", "image/jpeg", "image/gif", "image/webp"
    data: str  # Base64 encoded image data


class ImageContent(BaseModel):
    """Image content block for multimodal messages."""
    type: Literal["image"] = "image"
    source: ImageSourceBase64


class DocumentSourceBase64(BaseModel):
    """Base64 document source."""
    type: Literal["base64"] = "base64"
    media_type: str  # "application/pdf"
    data: str  # Base64 encoded document data


class DocumentContent(BaseModel):
    """Document content block for multimodal messages (PDF)."""
    type: Literal["document"] = "document"
    source: DocumentSourceBase64


def _clip(v: object, n: int) -> object:
    """Truncate an over-long string instead of rejecting the whole chat request."""
    return v[:n] if isinstance(v, str) else v


class CanvasFileState(BaseModel):
    """The file shown in Canvas (canvas-proprioception.md §3.1)."""

    path: str = ""
    name: str = ""
    opened_by: str = "user"  # user | canvas
    dirty: bool = False
    view: str | None = None  # preview | edit | changes
    review: bool = False
    page_failed: str | None = None  # script | refused: an HTML page whose script failed on load
    page_error: str | None = None  # the error's own words, written by the page: data

    @field_validator("path", "name", "opened_by", "view", "page_failed", mode="before")
    @classmethod
    def _short(cls, v: object) -> object:
        return _clip(v, 1024)

    @field_validator("page_error", mode="before")
    @classmethod
    def _short_error(cls, v: object) -> object:
        return _clip(v, 300)


class CanvasOutputState(BaseModel):
    """One listed output row (newest first)."""

    path: str = ""
    kind: str | None = None
    new: bool = False

    @field_validator("path", "kind", mode="before")
    @classmethod
    def _short(cls, v: object) -> object:
        return _clip(v, 1024)


class CanvasCommandState(BaseModel):
    """What happened to one of the agent's Canvas commands since the last send."""

    cmd: str = ""
    result: str = ""  # applied | ignored | pending
    reason: str | None = None

    @field_validator("cmd", "result", "reason", mode="before")
    @classmethod
    def _short(cls, v: object) -> object:
        return _clip(v, 200)


class CanvasState(BaseModel):
    """Snapshot of the Canvas (output panel) UI state at request time.

    All fields default-valued so a partial/legacy payload never fails validation,
    and over-long values are TRUNCATED (never a 422 on the chat request): an
    untrusted UI snapshot must not be able to break sending. `open` / `output_count`
    / `pinned` are the original fields; `muted` / `collapsed` are kept for old
    clients (the current one no longer sends them). The rest is the
    canvas-proprioception.md §3.1 snapshot; `visible` present = new client.
    """

    open: bool = False
    output_count: int = 0
    pinned: bool = False
    muted: bool = False
    collapsed: bool = False
    visible: str | None = None  # hidden | rail | open
    tab: str | None = None  # artifacts | changes | runs
    list_folded: bool = False
    file: CanvasFileState | None = None
    pending_open: str | None = None
    outputs: list[CanvasOutputState] = Field(default_factory=list)
    commands: list[CanvasCommandState] = Field(default_factory=list)

    @field_validator("visible", "tab", "pending_open", mode="before")
    @classmethod
    def _short(cls, v: object) -> object:
        return _clip(v, 1024)

    @field_validator("outputs", mode="before")
    @classmethod
    def _cap_outputs(cls, v: object) -> object:
        return v[:8] if isinstance(v, list) else v

    @field_validator("commands", mode="before")
    @classmethod
    def _cap_commands(cls, v: object) -> object:
        return v[-3:] if isinstance(v, list) else v


class EditorContext(BaseModel):
    """Request-time snapshot of the agent's own UI state (proprioception, SENSE).

    Superset of the original "currently open file" descriptor — kept the class
    name + `editor_context` wire field for backward-compat. A legacy client that
    sends only {file_path, file_name} still validates unchanged; a newer client
    adds `canvas` + `active_overlay`. `file_path`/`file_name` default to "" so a
    canvas/overlay-only payload (Canvas open with no file) also validates.
    `active_overlay` is the `swarm:show-*` event id of the fullscreen nav overlay
    currently open (None = no overlay open, i.e. chat/Canvas view).
    """

    file_path: str = Field("", max_length=1024)
    file_name: str = Field("", max_length=256)
    canvas: CanvasState | None = None
    active_overlay: str | None = Field(None, max_length=128)


class TerminalContext(BaseModel):
    """Read-only view of an integrated terminal the user explicitly attached (P2).

    Single direction: terminal → session. Lets the agent see recent terminal
    output (e.g. a build log) without copy-paste. buffer_tail is capped to keep
    the injected context bounded.
    """

    buffer_tail: str = Field(..., max_length=16000)
    cwd: str = Field("", max_length=1024)


class ChatRequest(BaseModel):
    """Request model for chat.

    Supports both simple text messages and multimodal content with attachments.
    - For simple text: use `message` field
    - For multimodal: use `content` field with array of content blocks
    """

    agent_id: str
    message: str | None = None  # Optional if content is provided
    content: list[dict[str, Any]] | None = None  # Multimodal content array
    session_id: str | None = None
    enable_skills: bool = False
    enable_mcp: bool = False
    editor_context: EditorContext | None = None  # Currently open file in editor panel
    terminal_context: TerminalContext | None = None  # Attached terminal output (P2)
    client_id: str | None = None  # Correlation ID for optimistic message dedup
    # Swarm Out: the repositories a dispatched task works on ([{url, ref}], core/task_repos).
    # Recorded on a NEW session only; ignored when session_id names an existing one.
    task_repos: list[dict[str, Any]] | None = None
    # Swarm Out: the work order the Hive prepared for this task (POST /api/hive/work,
    # core/hive_workspace); its repositories replace ``task_repos``. NEW session only.
    work_id: str | None = Field(default=None, max_length=40)
    # who sent a message into a Hive session: "host" when it is the Host's agent (a
    # Swarm Run lead run's correction), never the person (design 2026-10-31-swarm-run §5.10)
    origin: Literal["host"] | None = None
    # Project Agent: {brain, mode?, revision?} — a NEW session works under that Brain's
    # Project Agent (core/project_agent_session); ignored for an existing session.
    project_agent: dict[str, Any] | None = None


class AnswerQuestionRequest(BaseModel):
    """Request model for answering AskUserQuestion."""

    agent_id: str
    session_id: str
    tool_use_id: str
    answers: dict[str, str]
    enable_skills: bool = False
    enable_mcp: bool = False


class TextContent(BaseModel):
    """Text content block."""

    type: Literal["text"] = "text"
    text: str


class ToolUseContent(BaseModel):
    """Tool use content block."""

    type: Literal["tool_use"] = "tool_use"
    id: str
    name: str
    input: dict[str, Any]


class ToolResultContent(BaseModel):
    """Tool result content block."""

    type: Literal["tool_result"] = "tool_result"
    tool_use_id: str
    content: str | None = None
    is_error: bool = False


ContentBlock = TextContent | ToolUseContent | ToolResultContent


class AssistantMessageResponse(BaseModel):
    """Response model for assistant message."""

    type: Literal["assistant"] = "assistant"
    content: list[dict[str, Any]]
    model: str | None = None


class ResultMessageResponse(BaseModel):
    """Response model for result message."""

    type: Literal["result"] = "result"
    session_id: str
    duration_ms: int
    total_cost_usd: float | None = None
    num_turns: int
    is_error: bool = False


class ChatSession(BaseModel):
    """Chat session model."""

    id: str
    agent_id: str
    title: str
    created_at: datetime
    last_accessed_at: datetime


class ChatSessionResponse(BaseModel):
    """Response model for chat session."""

    id: str
    agent_id: str
    title: str
    created_at: str
    last_accessed_at: str
    work_dir: str | None = None
    # SwarmAI started it by itself, with nobody watching (a Bot's review, an automatic
    # run): History lists these apart from the person's own chats
    unattended: bool = False
    # the few words its tab shows (core/session_titles); None: not named yet
    short_title: str | None = None


class SessionMatch(BaseModel):
    """The sentence of a chat that holds the searched words, whole, and who said it."""

    role: str  # 'user' or 'assistant'
    text: str


class SessionSearchResponse(ChatSessionResponse):
    """A chat a search found. ``match`` is None when only its name or a tool step matched."""

    match: SessionMatch | None = None


class ChatMessageResponse(BaseModel):
    """Response model for chat message."""

    id: str
    session_id: str
    role: str  # 'user' or 'assistant'
    content: list[dict[str, Any]]
    model: str | None = None
    created_at: str
