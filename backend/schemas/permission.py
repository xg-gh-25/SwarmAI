"""Permission request/response schemas for Human-in-the-Loop approval."""

from pydantic import BaseModel, Field
from typing import Literal, Optional


class PermissionResponseRequest(BaseModel):
    """User's decision on a permission request."""
    session_id: str = Field(..., description="Chat session ID")
    request_id: str = Field(..., description="ID of the permission request being responded to")
    decision: Literal["approve", "deny"] = Field(..., description="User's decision")
    feedback: Optional[str] = Field(default=None, description="Optional user feedback")
    remember: bool = Field(default=False, description=(
        "With an approve: also remember it for this tool, so it is not asked again. "
        "Honoured only for a request whose card offered it (an MCP tool nothing declares)."))
