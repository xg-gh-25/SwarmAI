"""Tests for chat API endpoints."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient

from core import caller_identity
from database import db


# The app's requests carry the person key (core/caller_identity.py): a write without a
# caller credential is refused 401 before any route runs.
@pytest.fixture
def client():
    from main import app
    with TestClient(app, headers={caller_identity.HEADER: caller_identity.start_person()}) as c:
        yield c


@pytest.fixture
async def async_client():
    from main import app
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test",
                           headers={caller_identity.HEADER: caller_identity.start_person()}) as ac:
        yield ac


class TestChatStream:
    """Tests for POST /api/chat/stream endpoint."""

    def test_chat_stream_invalid_agent(self, client: TestClient, invalid_agent_id: str):
        """Test streaming with invalid agent returns 404."""
        response = client.post(
            "/api/chat/stream",
            json={
                "agent_id": invalid_agent_id,
                "message": "Hello",
            }
        )
        assert response.status_code == 404
        data = response.json()
        assert data["code"] == "AGENT_NOT_FOUND"

    def test_chat_stream_invalid_json(self, client: TestClient):
        """Test streaming with invalid JSON returns error."""
        response = client.post(
            "/api/chat/stream",
            content="not json",
            headers={"Content-Type": "application/json"}
        )
        assert response.status_code in [400, 422]

    def test_chat_stream_missing_message(self, client: TestClient):
        """Test streaming without explicit message still succeeds (message is optional)."""
        response = client.post(
            "/api/chat/stream",
            json={
                "agent_id": "default",
                # message is optional per ChatRequest schema
            }
        )
        # message field is Optional[str], so this is a valid request
        assert response.status_code == 200


class TestChatSessions:
    """Tests for chat session endpoints."""

    def test_list_sessions_success(self, client: TestClient):
        """Test listing sessions returns 200."""
        response = client.get("/api/chat/sessions")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)

    def test_list_sessions_filter_by_agent(self, client: TestClient):
        """Test filtering sessions by agent_id."""
        response = client.get("/api/chat/sessions?agent_id=default")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)

    def test_list_sessions_with_limit(self, client: TestClient):
        """Test listing sessions with a valid limit param."""
        response = client.get("/api/chat/sessions?limit=5")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)

    def test_list_sessions_limit_zero_rejected(self, client: TestClient):
        """Test that limit=0 is rejected with 422."""
        response = client.get("/api/chat/sessions?limit=0")
        assert response.status_code == 422

    def test_list_sessions_limit_negative_rejected(self, client: TestClient):
        """Test that negative limit is rejected with 422."""
        response = client.get("/api/chat/sessions?limit=-1")
        assert response.status_code == 422

    def test_list_sessions_limit_caps_at_100(self, client: TestClient):
        """Test that limit > 100 is silently capped (no error)."""
        response = client.get("/api/chat/sessions?limit=200")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)

    def test_list_sessions_without_limit_returns_all(self, client: TestClient):
        """Test that omitting limit returns all sessions (backward compat)."""
        response = client.get("/api/chat/sessions")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)

    def test_delete_session_not_found(self, client: TestClient, invalid_session_id: str):
        """Test deleting non-existent session returns 404."""
        response = client.delete(f"/api/chat/sessions/{invalid_session_id}")
        assert response.status_code == 404
        data = response.json()
        assert data["code"] == "SESSION_NOT_FOUND"


@pytest.mark.asyncio
class TestChatSessionsLimit:
    """Tests for the limit query param on GET /api/chat/sessions.

    Seeds sessions into the DB and verifies that limit constrains the
    result count, ordering is deterministic (last_accessed DESC,
    created_at DESC), and backward compatibility is preserved.
    """

    async def _seed_sessions(self, count: int = 5):
        """Seed N sessions with staggered timestamps for ordering tests."""
        import uuid
        sessions = []
        for i in range(count):
            ts = f"2025-01-{10 + i:02d}T12:00:00"
            sid = str(uuid.uuid4())
            await db.sessions.put({
                "id": sid,
                "agent_id": "default",
                "title": f"Session {i}",
                "user_id": None,
                "work_dir": None,
                "created_at": ts,
                "last_accessed": ts,
            })
            sessions.append(sid)
        return sessions

    async def test_limit_constrains_result_count(self, async_client: AsyncClient):
        """Seeding 5 sessions and requesting limit=2 returns exactly 2."""
        await self._seed_sessions(5)
        response = await async_client.get("/api/chat/sessions?limit=2")
        assert response.status_code == 200
        data = response.json()
        assert len(data) == 2

    async def test_limit_returns_most_recent_first(self, async_client: AsyncClient):
        """Sessions are ordered by last_accessed DESC."""
        await self._seed_sessions(5)
        response = await async_client.get("/api/chat/sessions?limit=3")
        assert response.status_code == 200
        data = response.json()
        assert len(data) == 3
        # Verify descending order by last_accessed_at
        timestamps = [s["last_accessed_at"] for s in data]
        assert timestamps == sorted(timestamps, reverse=True)

    async def test_no_limit_returns_all(self, async_client: AsyncClient):
        """Omitting limit returns all seeded sessions."""
        await self._seed_sessions(5)
        response = await async_client.get("/api/chat/sessions")
        assert response.status_code == 200
        data = response.json()
        assert len(data) == 5

    async def test_limit_larger_than_count_returns_all(self, async_client: AsyncClient):
        """limit=100 with only 3 sessions returns all 3."""
        await self._seed_sessions(3)
        response = await async_client.get("/api/chat/sessions?limit=100")
        assert response.status_code == 200
        data = response.json()
        assert len(data) == 3


@pytest.mark.asyncio
class TestChatStreamAsync:
    """Async tests for chat streaming functionality."""

    async def test_chat_stream_format(self, async_client: AsyncClient, monkeypatch):
        """The stream endpoint is routed and streams each conversation message as an
        SSE ``data:`` line. The conversation itself is stubbed: a real one spawns the
        AI CLI (present on a dev machine), which then outlived the test and kept its
        loop from closing."""
        import json
        from routers import chat as chat_router

        class _Router:
            async def run_conversation(self, **kw):
                assert kw["agent_id"] == "default" and kw["user_message"] == "Say hello"
                yield {"type": "session_start", "sessionId": "s-stub"}
                yield {"type": "result", "sessionId": "s-stub"}

        monkeypatch.setattr(chat_router, "_get_router", lambda: _Router())
        response = await async_client.post("/api/chat/stream", json={"agent_id": "default", "message": "Say hello"})
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        events = [json.loads(line[len("data: "):]) for line in response.text.splitlines()
                  if line.startswith("data: ") and line[len("data: "):].startswith("{")]
        assert [e.get("type") for e in events][:2] == ["session_start", "result"]


class TestChatOrigin:
    async def test_whose_words_a_message_is_comes_from_the_caller(self, async_client: AsyncClient,
                                                                  monkeypatch):
        """The person's message reaches the router as the person's whatever its body says
        (``origin: host`` counts only from the Host); an agent's message is ``system``."""
        from routers import chat as chat_router
        seen = []

        class _Router:
            async def run_conversation(self, **kw):
                seen.append(kw["input_origin"])
                yield {"type": "result", "sessionId": "s-stub"}

        monkeypatch.setattr(chat_router, "_get_router", lambda: _Router())
        agent = {caller_identity.HEADER: caller_identity.agent_key("sess-origin-agent")}
        for body, headers in (({"origin": "host"}, None), ({}, None), ({}, agent)):
            r = await async_client.post("/api/chat/stream", headers=headers,
                                        json={"agent_id": "default", "message": "x", **body})
            assert r.status_code == 200
        assert seen == ["person", "person", "system"]

    def test_on_a_hive_the_hosts_correction_is_the_hosts(self, monkeypatch):
        """A message the Host's agent sends into a Hive session (``origin: host``, a
        Swarm Run lead run's correction, design 2026-10-31-swarm-run §5.10) is the host's;
        any other message the Host forwards is the person's. Off a Hive the ``hive`` caller
        does not speak for the person."""
        from routers import chat as chat_router
        from schemas.message import ChatRequest
        host = SimpleNamespace(state=SimpleNamespace(caller=caller_identity.HIVE))

        def origin(**body):
            return chat_router._input_origin(host, ChatRequest(agent_id="default", message="x", **body))

        monkeypatch.setenv("SWARMAI_MODE", "hive")
        assert origin(origin="host") == "host"
        assert origin() == "person"
        monkeypatch.setenv("SWARMAI_MODE", "daemon")
        assert origin(origin="host") == "system"


class TestChatErrorHandling:
    """Tests for chat error handling."""

    def test_chat_stream_validation_error_format(self, client: TestClient):
        """Test validation errors have correct format."""
        response = client.post(
            "/api/chat/stream",
            json={}  # Missing required fields
        )
        assert response.status_code in [400, 422]
        data = response.json()
        assert "code" in data
        assert "message" in data

    def test_chat_stream_agent_not_found_format(self, client: TestClient, invalid_agent_id: str):
        """Test agent not found error has correct format."""
        response = client.post(
            "/api/chat/stream",
            json={
                "agent_id": invalid_agent_id,
                "message": "Hello",
            }
        )
        assert response.status_code == 404
        data = response.json()
        assert data["code"] == "AGENT_NOT_FOUND"
        assert "message" in data
        assert "suggested_action" in data
