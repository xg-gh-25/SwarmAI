"""Workspace schemas: the singleton SwarmWS workspace configuration.

Key public symbols:

- ``WorkspaceConfigResponse``       — Singleton SwarmWS workspace configuration response

Requirements: 19.2, 19.4, 19.5
"""
from pydantic import BaseModel, Field


# ============================================================================
# Singleton Workspace Configuration (SwarmWS Foundation)
# ============================================================================

class WorkspaceConfigResponse(BaseModel):
    """Response model for the singleton SwarmWS workspace configuration.

    The workspace_config table always has exactly one row with id='swarmws'.
    Requirements: 19.2, 19.4, 19.5
    """

    file_path: str = Field(..., description="Absolute path to workspace root")
