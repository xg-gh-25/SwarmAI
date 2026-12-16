"""Tests for the filesystem-based skills API (``routers/skills.py``):

- ``GET  /api/skills``                     — List all skills (no content)

Testing methodology: unit tests via FastAPI TestClient.

Key invariant: GET /api/skills returns 200 with a list.
"""
from fastapi.testclient import TestClient


class TestSkillsList:
    """Tests for GET /api/skills endpoint."""

    def test_list_skills_success(self, client: TestClient):
        """Test listing skills returns 200 and list."""
        response = client.get("/api/skills")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
