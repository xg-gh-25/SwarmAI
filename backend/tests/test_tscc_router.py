"""Unit tests for the TSCC FastAPI router endpoints.

Tests the TSCC API endpoints defined in ``routers/tscc.py``:

- ``GET  /api/chat/{session_id}/system-prompt``      — get system prompt metadata

Testing methodology: unit tests against the in-memory session registry.

Key invariants verified:
- 200 responses for valid resources
- a default result for a missing session
- All response field names are snake_case
"""

import re

from fastapi.testclient import TestClient


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

SNAKE_CASE_RE = re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$")


def _all_keys_snake_case(obj) -> bool:
    """Recursively check that every key in a JSON-like object is snake_case."""
    if isinstance(obj, dict):
        for key in obj:
            if not SNAKE_CASE_RE.match(key):
                return False
            if not _all_keys_snake_case(obj[key]):
                return False
    elif isinstance(obj, list):
        for item in obj:
            if not _all_keys_snake_case(item):
                return False
    return True


# ---------------------------------------------------------------------------
# GET /api/chat/{session_id}/system-prompt
# ---------------------------------------------------------------------------

class TestGetSystemPrompt:
    """Tests for the GET system prompt metadata endpoint."""

    def test_returns_200_with_valid_metadata(self, client: TestClient):
        from core import session_registry
        session_registry.system_prompt_metadata["session-123"] = {
            "files": [
                {"filename": "SWARMAI.md", "tokens": 500},
                {"filename": "IDENTITY.md", "tokens": 300},
            ],
            "total_tokens": 800,
            "full_text": "## SwarmAI\nHello\n\n## Identity\nWorld",
        }
        try:
            resp = client.get("/api/chat/session-123/system-prompt")
            assert resp.status_code == 200
            body = resp.json()
            assert len(body["files"]) == 2
            assert body["total_tokens"] == 800
            assert body["files"][0]["filename"] == "SWARMAI.md"
            assert "full_text" in body
        finally:
            session_registry.system_prompt_metadata.pop("session-123", None)

    def test_returns_default_for_missing_session(self, client: TestClient):
        """Missing session returns 200 with empty metadata (not 404).

        The router returns an empty SystemPromptMetadata for sessions
        without cached metadata to avoid frontend errors.
        """
        resp = client.get("/api/chat/nonexistent-session/system-prompt")
        assert resp.status_code == 200
        body = resp.json()
        assert body["total_tokens"] == 0
        assert body["files"] == []

    def test_response_fields_are_snake_case(self, client: TestClient):
        from core import session_registry
        session_registry.system_prompt_metadata["session-sc"] = {
            "files": [{"filename": "SOUL.md", "tokens": 100}],
            "total_tokens": 100,
            "full_text": "test",
        }
        try:
            resp = client.get("/api/chat/session-sc/system-prompt")
            assert resp.status_code == 200
            assert _all_keys_snake_case(resp.json())
        finally:
            session_registry.system_prompt_metadata.pop("session-sc", None)
