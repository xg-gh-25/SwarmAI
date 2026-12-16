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
    permission_mode: str = "default"
    max_turns: int | None = None
    allowed_tools: list[str] = Field(default_factory=list)
    plugin_ids: list[str] = Field(default_factory=list)
    allowed_skills: list[str] = Field(default_factory=list, description="List of skill folder names this agent can access")
    allow_all_skills: bool = False
    enable_bash_tool: bool = True
    enable_file_tools: bool = True
    enable_web_tools: bool = False
    enable_safety_checks: bool = True
    enable_file_access_control: bool = True
    allowed_directories: list[str] = Field(default_factory=list)
    global_user_mode: bool = True
    enable_human_approval: bool = True
    is_system_agent: bool = False
    created_at: str = ""
    updated_at: str = ""
