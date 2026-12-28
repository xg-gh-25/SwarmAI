"""Property-based tests for System Status API.

Uses Hypothesis to verify universal properties across all valid inputs.

**Feature: swarm-init-status-display**
"""
from unittest.mock import patch, AsyncMock, MagicMock
from hypothesis import given, strategies as st
from fastapi.testclient import TestClient
from tests.helpers import PROPERTY_SETTINGS



# Suppress function-scoped fixture warning since we're testing with mocked
# component states across iterations



class TestComponentStates:
    """Each component's own state is reported as it is, in every combination."""

    @given(
        db_healthy=st.booleans(),
        agent_ready=st.booleans(),
        gateway_running=st.booleans(),
        workspace_ready=st.booleans()
    )
    @PROPERTY_SETTINGS
    def test_every_component_state_is_reported(
        self,
        client: TestClient,
        db_healthy: bool,
        agent_ready: bool,
        gateway_running: bool,
        workspace_ready: bool
    ):
        # Mock the database health check
        async def mock_health_check():
            return db_healthy

        # Mock the swarm workspace
        async def mock_get_default_workspace():
            if workspace_ready:
                return {
                    "name": "SwarmWS",
                    "file_path": "{app_data_dir}/swarm-workspaces/SwarmWS"
                }
            return None

        # Mock the agent retrieval
        async def mock_build_agent_config(_agent_id=None):
            if agent_ready:
                return {
                    "name": "SwarmAgent",
                    "allowed_skills": ["skill-1", "skill-2"],
                    "mcp_ids": ["mcp-1"]
                }
            return None

        # Mock the channel gateway
        mock_gateway = MagicMock()
        mock_gateway._shutting_down = not gateway_running
        mock_gateway.startup_state = "started"

        # Create mock db with proper async methods
        mock_db = MagicMock()
        mock_db.health_check = mock_health_check
        mock_db.workspace_config.get_config = mock_get_default_workspace
        mock_db.app_settings.get = AsyncMock(return_value=None)

        with patch("routers.system.db", mock_db), \
             patch("routers.system.build_agent_config", mock_build_agent_config), \
             patch("routers.system.channel_gateway", mock_gateway):

            response = client.get("/api/system/status")

            assert response.status_code == 200
            data = response.json()

            assert data["database"]["healthy"] == db_healthy
            assert data["agent"]["ready"] == agent_ready
            assert data["channel_gateway"]["running"] == gateway_running
            assert data["swarm_workspace"]["ready"] == workspace_ready
