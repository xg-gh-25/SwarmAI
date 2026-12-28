"""Tests for GET /api/eval/context-health/lite — the thin first-paint endpoint.

Testing methodology: FastAPI TestClient (same pattern as test_hook_health_endpoint.py).
It exists so the Brain page's first paint is instant: it returns the calibrated
token_block, a governance count and the north star readings, nothing else.

Key properties verified:
  - lite returns exactly {token_block, governance_pending_count, north_star} (AC1)
  - token_block matches build_context_token_block (AC3)
  - governance_pending_count == get_pending_governance()["total"] (AC5)
  - fail-soft: no workspace / read error -> 200 with safe defaults, never 500 (AC6)
"""

import pytest
from fastapi.testclient import TestClient

LITE = "/api/eval/context-health/lite"
LITE_KEYS = {"token_block", "governance_pending_count", "north_star"}


@pytest.fixture
def client():
    from main import app
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


class TestContextHealthLiteShape:
    def test_lite_returns_200_with_exactly_the_three_keys(self, client):
        """AC1: lite returns {token_block, governance_pending_count, north_star}."""
        r = client.get(LITE)
        assert r.status_code == 200
        body = r.json()
        assert set(body.keys()) == LITE_KEYS, f"unexpected keys: {set(body.keys())}"

    def test_governance_count_is_int(self, client):
        """AC5 (shape): governance_pending_count is an int, not a list/None."""
        body = client.get(LITE).json()
        assert isinstance(body["governance_pending_count"], int)

    def test_north_star_comes_from_the_snapshot_file(self, client, monkeypatch):
        """The rail's north star readings: measures_for_ui, as read from its file."""
        import core.north_star as N
        monkeypatch.setattr(N, "measures_for_ui",
                            lambda: {"at": "2026-11-01T06:00:00+00:00", "measures": {"cdf": {"useful_rate": 0.8}}})
        assert client.get(LITE).json()["north_star"]["measures"]["cdf"]["useful_rate"] == 0.8

    def test_an_unreadable_north_star_is_null_not_500(self, client, monkeypatch):
        import core.north_star as N
        def boom():
            raise RuntimeError("x")
        monkeypatch.setattr(N, "measures_for_ui", boom)
        r = client.get(LITE)
        assert r.status_code == 200 and r.json()["north_star"] is None


class TestContextHealthLiteMatchesSources:
    def test_governance_count_matches_service_total(self, client):
        """AC5: governance_pending_count == get_pending_governance()['total']."""
        from core.eval_service import get_eval_service
        expected = get_eval_service().get_pending_governance()["total"]
        body = client.get(LITE).json()
        assert body["governance_pending_count"] == expected

    def test_token_block_matches_builder_when_workspace_present(self, client, monkeypatch):
        """AC3: token_block equals build_context_token_block output (same total_tokens)."""
        from config import get_swarmws
        from core.context_brain import build_context_token_block
        expected = build_context_token_block(get_swarmws() / ".context")
        body = client.get(LITE).json()
        assert body["token_block"] is not None
        assert body["token_block"]["total_tokens"] == expected["total_tokens"]
        assert len(body["token_block"]["per_file"]) == len(expected["per_file"])

class TestContextHealthLiteFailSoft:
    def test_builder_error_fails_soft_to_null_not_500(self, client, monkeypatch):
        """AC6: if build_context_token_block raises, token_block is null and status is 200."""
        import routers.eval as eval_mod
        def _boom(*a, **k):
            raise RuntimeError("simulated token block failure")
        monkeypatch.setattr(eval_mod, "build_context_token_block", _boom, raising=False)
        r = client.get(LITE)
        assert r.status_code == 200
        assert r.json()["token_block"] is None

    def test_governance_missing_total_key_fails_soft_to_zero(self, client, monkeypatch):
        """AC6 (Gate-2 Gap-3): a malformed governance dict (no 'total') → count 0, 200."""
        from core.eval_service import get_eval_service
        svc = get_eval_service()
        monkeypatch.setattr(svc, "get_pending_governance", lambda: {"proposals": []})
        r = client.get(LITE)
        assert r.status_code == 200
        assert r.json()["governance_pending_count"] == 0

    def test_governance_count_is_read_off_the_event_loop(self, client, monkeypatch):
        """An anchored GC row's count is read from the CDF store: the lite endpoint asks
        for it on the nav pool, never on the event loop."""
        import threading
        from core.eval_service import get_eval_service
        svc = get_eval_service()
        seen = []
        monkeypatch.setattr(svc, "get_pending_governance",
                            lambda: seen.append(threading.current_thread().name) or {"total": 2})
        r = client.get(LITE)
        assert r.status_code == 200 and r.json()["governance_pending_count"] == 2
        assert seen and seen[0].startswith("swarm-nav")
