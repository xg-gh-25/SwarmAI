"""Agent read API endpoints.

The default agent config is **file-based** (``default-agent.json`` + ``config.json``).
API endpoints use ``build_agent_config`` to return fresh runtime config, never the
stale DB marker row. Custom agents (rows an older install created) are read from the
database; nothing here creates, changes or deletes an agent.
"""
import logging
from fastapi import APIRouter

from pydantic import BaseModel
from schemas.agent import AgentResponse
from database import db
from core.exceptions import AgentNotFoundException
from core.agent_defaults import (
    DEFAULT_AGENT_ID,
    build_agent_config,
)


class WorkingDirectoryResponse(BaseModel):
    """Response model for agent working directory."""
    path: str
    is_global_mode: bool

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("", response_model=list[AgentResponse])
async def list_agents():
    """List all agents including the default agent.

    The default agent is returned from file-based config (always fresh),
    custom agents from the database.
    """
    agents = await db.agents.list()
    # Replace the stale DB marker for the default agent with fresh file-based config
    fresh_default = await build_agent_config(DEFAULT_AGENT_ID)
    result = []
    for agent in agents:
        if agent.get("id") == DEFAULT_AGENT_ID:
            if fresh_default:
                result.append(fresh_default)
        else:
            result.append(agent)
    return result


@router.get("/default", response_model=AgentResponse)
async def get_default_agent():
    """Get the default system agent (file-based, always fresh)."""
    agent = await build_agent_config(DEFAULT_AGENT_ID)
    if not agent:
        raise AgentNotFoundException(
            detail="Default agent configuration is missing",
            suggested_action="Check that default-agent.json exists in resources"
        )
    return agent


@router.get("/{agent_id}", response_model=AgentResponse)
async def get_agent(agent_id: str):
    """Get a specific agent by ID.

    Default agent: returns file-based config (fresh).
    Custom agents: returns DB record.
    """
    agent = await build_agent_config(agent_id)
    if not agent:
        raise AgentNotFoundException(
            detail=f"Agent with ID '{agent_id}' does not exist",
            suggested_action="Please check the agent ID and try again"
        )
    return agent


@router.get("/{agent_id}/working-directory", response_model=WorkingDirectoryResponse)
async def get_agent_working_directory(agent_id: str):
    """Get the effective working directory for an agent.

    Returns the agent's working directory based on its configuration:
    - Global User Mode: Returns home directory (~/)
    - Isolated Mode: Returns the per-agent workspace directory

    Note: If a session-level workDir is set (from "work in a folder"),
    that should override this on the frontend.
    """
    agent = await build_agent_config(agent_id)
    if not agent:
        raise AgentNotFoundException(
            detail=f"Agent with ID '{agent_id}' does not exist",
            suggested_action="Please check the agent ID and try again"
        )

    global_user_mode = agent.get("global_user_mode", True)

    # All agents use the single SwarmWorkspace path
    from config import get_swarmws
    working_dir = str(get_swarmws())

    return WorkingDirectoryResponse(
        path=working_dir,
        is_global_mode=global_user_mode
    )
