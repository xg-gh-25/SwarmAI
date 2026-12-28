"""Agent-related Pydantic models."""
import json

from pydantic import BaseModel, Field, field_validator


class AgentResponse(BaseModel):
    """Response model for agent."""

    id: str
    name: str
    description: str | None = None

    @field_validator('description', mode='before')
    @classmethod
    def coerce_description(cls, v):
        """Coerce non-string values to str to handle SQLite JSON-parse artifacts."""
        if v is not None and not isinstance(v, str):
            return json.dumps(v) if isinstance(v, (dict, list)) else str(v)
        return v
    model: str | None = None
    plugin_ids: list[str] = Field(default_factory=list)
    allowed_skills: list[str] = Field(default_factory=list, description="List of skill folder names this agent can access")
    allow_all_skills: bool = False
    created_at: str = ""
    updated_at: str = ""
