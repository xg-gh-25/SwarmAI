"""Workspace schemas: the singleton SwarmWS workspace configuration.

Key public symbols:

- ``WorkspaceConfigResponse``       — Singleton SwarmWS workspace configuration response

Requirements: 19.2, 19.4, 19.5
"""
from typing import Optional
from pydantic import BaseModel, Field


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
