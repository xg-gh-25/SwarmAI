"""Tests for agent API endpoints."""
from fastapi.testclient import TestClient


class TestAgentsList:
    """Tests for GET /api/agents endpoint."""

    def test_list_agents_success(self, client: TestClient):
        """Test listing agents returns 200 and list."""
        response = client.get("/api/agents")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)

    def test_list_agents_includes_default(self, client: TestClient):
        """Test that default agent is included in list."""
        response = client.get("/api/agents")
        assert response.status_code == 200
        data = response.json()
        agent_ids = [agent["id"] for agent in data]
        assert "default" in agent_ids


class TestGetDefaultAgent:
    """Tests for GET /api/agents/default endpoint."""

    def test_get_default_agent_success(self, client: TestClient):
        """Test getting default agent returns 200."""
        response = client.get("/api/agents/default")
        assert response.status_code == 200
        data = response.json()
        assert data["id"] == "default"
        assert "name" in data

    def test_get_default_agent_has_required_fields(self, client: TestClient):
        """Test default agent response contains all required fields.

        Validates: Requirements 4.1
        """
        response = client.get("/api/agents/default")
        assert response.status_code == 200
        data = response.json()

        # Verify required fields are present
        assert data["id"] == "default"
        assert "name" in data
        assert "description" in data
        assert "model" in data
        assert "created_at" in data
        assert "updated_at" in data


class TestDefaultAgentMaxTurns:
    """AC1 regression guard: default agent must NOT pin max_turns.

    The original bug: default-agent.json hardcoded ``max_turns: 100``, so
    ``base.get("max_turns")`` returned 100 instead of None. prompt_builder's
    ``if max_turns is None`` branch (which applies DEFAULT_MAX_TURNS)
    never fired, and the CLI ran every session at 100 turns. The fix deletes
    the JSON key so build_agent_config returns None → prompt_builder applies the
    correct platform default. This test locks that contract.
    """

    async def test_default_agent_max_turns_is_none(self):
        """build_agent_config(default) must yield max_turns=None (→ platform default)."""
        from core.agent_defaults import DEFAULT_AGENT_ID, build_agent_config

        cfg = await build_agent_config(DEFAULT_AGENT_ID)
        assert cfg is not None
        assert cfg["max_turns"] is None, (
            "default-agent.json must not pin max_turns — prompt_builder applies "
            "the platform default (500 desktop / 100 channel). A non-None value "
            "here re-introduces the propagation bug (CLI capped at that value)."
        )

    def test_default_agent_json_has_no_max_turns_key(self):
        """The resource file itself must not contain a max_turns key."""
        import json
        from core.agent_defaults import _get_resources_dir

        path = _get_resources_dir() / "default-agent.json"
        data = json.loads(path.read_text())
        assert "max_turns" not in data


class TestGetAgent:
    """Tests for GET /api/agents/{agent_id} endpoint."""

    def test_get_agent_success(self, client: TestClient):
        """Test getting an existing agent (a row an older install created) returns 200."""
        import asyncio
        from datetime import datetime
        from database import db
        now = datetime.now().isoformat()
        agent_id = "custom-agent-test"
        asyncio.run(db.agents.put({
            "id": agent_id, "name": "Test Agent", "description": "Test description",
            "model": "claude-sonnet-4-20250514", "permission_mode": "default",
            "is_default": False, "is_system_agent": False, "allowed_skills": [],
            "mcp_ids": [], "created_at": now, "updated_at": now,
        }))

    async def test_agent_stored_by_an_older_version_is_still_read(self, client: TestClient):
        """An agent an older version created through the removed write API keeps
        being served from its stored row."""
        from database import db

        await db.agents.put({"id": "old-custom-agent", "name": "Old Agent",
                             "description": "made before the editor was removed"})
        response = client.get("/api/agents/old-custom-agent")
        assert response.status_code == 200
        data = response.json()
        assert data["id"] == "old-custom-agent"
        assert data["name"] == "Old Agent"
        ids = [a["id"] for a in client.get("/api/agents").json()]
        assert "old-custom-agent" in ids

    def test_get_agent_not_found(self, client: TestClient, invalid_agent_id: str):
        """Test getting non-existent agent returns 404."""
        response = client.get(f"/api/agents/{invalid_agent_id}")
        assert response.status_code == 404
        data = response.json()
        assert data["code"] == "AGENT_NOT_FOUND"
        assert "suggested_action" in data
