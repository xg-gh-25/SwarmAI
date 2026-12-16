"""Workspace schemas for file browser API."""

from pydantic import BaseModel


class WorkspaceFileResponse(BaseModel):
    """Response containing file content."""

    content: str  # UTF-8 text or base64 encoded binary
    encoding: str  # "utf-8" or "base64"
    size: int
    mime_type: str
    revision: str = ""
