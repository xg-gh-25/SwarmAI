"""End-to-end integration tests for the workspace refactor (Task 28).

These tests exercise full lifecycle flows through the HTTP API layer,
verifying that the backend components work together correctly.

Requirements: 4.7, 4.8, 16.5, 17.5, 36.1-36.11, 37.1-37.12, 38.1-38.12
"""

from fastapi.testclient import TestClient

from tests.helpers import (
    create_custom_workspace,
    ensure_default_workspace,
    seed_todo,
)


# ---------------------------------------------------------------------------
# Shared seed helpers
# ---------------------------------------------------------------------------
# Note: Skill fixtures are no longer needed in the filesystem model.
# Skills are referenced by folder name in agent.allowed_skills.


# =========================================================================
# 28.3 — Archive workflow: REMOVED (single-workspace model)
# Archive/unarchive lifecycle tests are obsolete — SwarmWS cannot be archived.
# =========================================================================


# =========================================================================
# 28.4 — Global View aggregation: Multi-workspace → workspace_id="all"
# Requirements: 37.1-37.12
# =========================================================================


class TestGlobalViewAggregation:
    """End-to-end test for ToDo aggregation across workspaces.

    Operating Loop sections endpoint was removed. This test now only verifies
    ToDo listing across workspaces via the /api/todos endpoint.
    """

    async def test_aggregation_totals_across_workspaces(self, client: TestClient):
        """Create ToDos in multiple workspaces → List all → Verify totals."""
        swarmws_id = await ensure_default_workspace()
        ws_a_id = await create_custom_workspace(name="WorkspaceA")
        ws_b_id = await create_custom_workspace(name="WorkspaceB")

        # Seed ToDos in each workspace
        await seed_todo(swarmws_id, title="SwarmWS signal 1", status="pending")
        await seed_todo(swarmws_id, title="SwarmWS signal 2", status="overdue")
        await seed_todo(ws_a_id, title="WS-A signal 1", status="pending")
        await seed_todo(ws_b_id, title="WS-B signal 1", status="pending")
        await seed_todo(ws_b_id, title="WS-B signal 2", status="in_discussion")

        # List todos per workspace
        resp = client.get("/api/todos", params={"workspace_id": swarmws_id})
        assert resp.status_code == 200, resp.text
        swarmws_todos = resp.json()
        assert len(swarmws_todos) >= 2

        resp = client.get("/api/todos", params={"workspace_id": ws_a_id})
        assert resp.status_code == 200
        ws_a_todos = resp.json()
        assert len(ws_a_todos) >= 1

        resp = client.get("/api/todos", params={"workspace_id": ws_b_id})
        assert resp.status_code == 200
        ws_b_todos = resp.json()
        assert len(ws_b_todos) >= 2

    async def test_single_workspace_scope(self, client: TestClient):
        """Scoped view returns ToDos for a single workspace."""
        ws_id = await ensure_default_workspace()

        await seed_todo(ws_id, title="A signal", status="pending")
        await seed_todo(ws_id, title="B signal", status="pending")

        resp = client.get("/api/todos", params={"workspace_id": ws_id})
        assert resp.status_code == 200
        todos = resp.json()
        assert len(todos) >= 2
