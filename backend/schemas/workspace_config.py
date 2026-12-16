"""Workspace schemas: the workspace filesystem tree node and the singleton SwarmWS
workspace configuration.

Key public symbols:

- ``TreeNodeResponse``              — Recursive model for workspace filesystem tree nodes
- ``WorkspaceConfigResponse``       — Singleton SwarmWS workspace configuration response

Requirements: 10.1, 15.1, 19.2, 19.4, 19.5
"""
from typing import Literal, Optional
from pydantic import BaseModel, Field


# ============================================================================
# Workspace Filesystem Tree
# ============================================================================

class TreeNodeResponse(BaseModel):
    """A single node in the workspace filesystem tree.

    Used by ``GET /api/workspace/tree`` to return the SwarmWS directory
    structure as nested JSON.  All files are user-manageable — no lock
    badges or system-managed restrictions.

    Requirements: 10.1, 15.1
    """

    name: str
    path: str                          # relative to workspace root
    type: Literal["file", "directory"]
    children: Optional[list["TreeNodeResponse"]] = None


# ============================================================================
# Singleton Workspace Configuration (SwarmWS Foundation)
# ============================================================================

class WorkspaceConfigResponse(BaseModel):
    """Response model for the singleton SwarmWS workspace configuration.

    The workspace_config table always has exactly one row with id='swarmws'.
    Requirements: 19.2, 19.4, 19.5
    """

    id: str = Field(..., description="Always 'swarmws'")
    name: str = Field(..., description="Always 'SwarmWS'")
    file_path: str = Field(..., description="Absolute path to workspace root")
    icon: Optional[str] = Field(None, description="Workspace icon emoji")
    context: Optional[str] = Field(None, description="Workspace-level context text")
    created_at: str = Field(..., description="ISO timestamp of creation")
    updated_at: str = Field(..., description="ISO timestamp of last update")
