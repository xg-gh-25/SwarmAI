"""Unit tests for System Status API endpoints.

Tests specific examples and edge cases for the /api/system/status endpoint.

**Validates: Requirements 1.6, 1.7**
"""
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient


class TestSystemStatusEndpoint:
    """Tests for GET /api/system/status endpoint."""

    def test_endpoint_returns_200_status_code(self, client: TestClient):
        """Test that the endpoint returns 200 status code.

        **Validates: Requirements 1.1**
        """
        response = client.get("/api/system/status")
        assert response.status_code == 200

    def test_response_contains_all_required_fields(self, client: TestClient):
        """Test that response contains all required fields.

        **Validates: Requirements 2.1, 2.2, 2.3, 2.4, 2.5**
        """
        response = client.get("/api/system/status")
        assert response.status_code == 200
        data = response.json()

        # Verify top-level fields exist
        assert "database" in data
        assert "agent" in data
        assert "channel_gateway" in data

        # Verify database object structure
        assert "healthy" in data["database"]
        assert isinstance(data["database"]["healthy"], bool)

        # Verify agent object structure
        assert "ready" in data["agent"]
        assert isinstance(data["agent"]["ready"], bool)

        # Verify channel_gateway object structure
        assert "running" in data["channel_gateway"]
        assert isinstance(data["channel_gateway"]["running"], bool)


class TestDatabaseErrorHandling:
    """Tests for database error handling scenarios.

    **Validates: Requirements 1.6**
    """

    def test_database_failure_returns_healthy_false(self, client: TestClient):
        """Test that database failure returns healthy=false.

        **Validates: Requirements 1.6**
        """
        async def mock_health_check_failure():
            return False

        with patch("routers.system.db") as mock_db:
            mock_db.health_check = mock_health_check_failure

            response = client.get("/api/system/status")

            assert response.status_code == 200
            data = response.json()
            assert data["database"]["healthy"] is False

    def test_database_exception_returns_healthy_false_with_error(
        self, client: TestClient
    ):
        """Test that database exception returns healthy=false with error message.

        **Validates: Requirements 1.6**
        """
        async def mock_health_check_exception():
            raise Exception("Database connection failed")

        with patch("routers.system.db") as mock_db:
            mock_db.health_check = mock_health_check_exception

            response = client.get("/api/system/status")

            assert response.status_code == 200
            data = response.json()
            assert data["database"]["healthy"] is False
            assert data["database"]["error"] is not None
            assert "Database connection failed" in data["database"]["error"]


class TestMissingAgentHandling:
    """Tests for missing agent handling scenarios.

    **Validates: Requirements 1.7**
    """

    def test_missing_agent_returns_ready_false(self, client: TestClient):
        """Test that missing agent returns ready=false.

        **Validates: Requirements 1.7**
        """
        async def mock_build_agent_config(agent_id=None):
            return None

        with patch("routers.system.build_agent_config", mock_build_agent_config):
            response = client.get("/api/system/status")

            assert response.status_code == 200
            data = response.json()
            assert data["agent"]["ready"] is False

    def test_agent_exception_returns_ready_false(self, client: TestClient):
        """Test that agent retrieval exception returns ready=false.

        **Validates: Requirements 1.7**
        """
        async def mock_build_agent_config(agent_id=None):
            raise Exception("Agent retrieval failed")

        with patch("routers.system.build_agent_config", mock_build_agent_config):
            response = client.get("/api/system/status")

            assert response.status_code == 200
            data = response.json()
            assert data["agent"]["ready"] is False


class TestChannelGatewayStatus:
    """Tests for channel gateway status reporting."""

    def test_gateway_not_running_returns_running_false(self, client: TestClient):
        """Test that stopped gateway returns running=false."""
        mock_gateway = MagicMock()
        mock_gateway._shutting_down = True
        mock_gateway.startup_state = "started"

        with patch("routers.system.channel_gateway", mock_gateway):
            response = client.get("/api/system/status")

            assert response.status_code == 200
            data = response.json()
            assert data["channel_gateway"]["running"] is False

    def test_gateway_running_returns_running_true(self, client: TestClient):
        """Test that running gateway returns running=true."""
        mock_gateway = MagicMock()
        mock_gateway._shutting_down = False
        mock_gateway.startup_state = "started"

        with patch("routers.system.channel_gateway", mock_gateway):
            response = client.get("/api/system/status")

            assert response.status_code == 200
            data = response.json()
            assert data["channel_gateway"]["running"] is True
