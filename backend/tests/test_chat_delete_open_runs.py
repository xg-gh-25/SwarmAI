"""DELETE /api/chat/sessions/{id} while the session answers for Hive runs that have not
landed: refused (409 SESSION_HAS_OPEN_RUNS) and nothing is deleted, since whoever sent a
run lands it and a deleted session can land nothing (routers/chat.delete_session). A run
log that cannot be read does not hold the person's delete."""
from __future__ import annotations

from unittest.mock import AsyncMock

from core import swarm_out, swarm_out_actor
from routers import chat as chat_route

SID = "s-open-runs-1"


def test_delete_of_a_session_with_open_runs_is_refused_and_deletes_nothing(client, monkeypatch):
    monkeypatch.setattr(swarm_out, "_read_log", lambda: [{"dispatch_id": "so_aaaaaaaaaaaa"}])
    monkeypatch.setattr(swarm_out_actor, "open_runs_of",
                        lambda session, rows: [{"dispatch_id": "so_aaaaaaaaaaaa"}] if session == SID else [])
    deleted = AsyncMock(return_value=True)
    wiped = AsyncMock()
    monkeypatch.setattr(chat_route.session_manager, "delete_session", deleted)
    monkeypatch.setattr(chat_route.db.messages, "delete_by_session", wiped)

    r = client.delete(f"/api/chat/sessions/{SID}")

    assert r.status_code == 409
    assert r.json()["code"] == "SESSION_HAS_OPEN_RUNS"
    assert deleted.await_count == 0 and wiped.await_count == 0


def test_an_unreadable_run_log_does_not_hold_the_delete(client, monkeypatch):
    def broken():
        raise OSError("disk")
    monkeypatch.setattr(swarm_out, "_read_log", broken)
    deleted = AsyncMock(return_value=True)
    monkeypatch.setattr(chat_route.session_manager, "delete_session", deleted)
    monkeypatch.setattr(chat_route.db.messages, "delete_by_session", AsyncMock())

    r = client.delete(f"/api/chat/sessions/{SID}")

    assert r.status_code == 204
    assert deleted.await_count == 1


def test_open_runs_of_a_session_are_read_by_the_rule_the_delete_refuses_on(client, monkeypatch):
    """The desktop judges a close or a delete by this list, so it is open_runs_of itself,
    with each run's title and whether it is part of a Swarm Run."""
    sid = "11111111-2222-3333-4444-555555555555"
    rows = [{"dispatch_id": "so_aaaaaaaaaaaa", "title": "fix it"},
            {"dispatch_id": "so_bbbbbbbbbbbb", "title": "part", "parent_run": "run_0123456789ab"}]
    monkeypatch.setattr(swarm_out, "_read_log", lambda: rows)
    seen = []
    monkeypatch.setattr(swarm_out_actor, "open_runs_of", lambda session, rs: seen.append(session) or rs)

    r = client.get(f"/api/swarm-out/sessions/{sid}/open-runs")

    assert r.status_code == 200, r.text
    assert seen == [sid]
    assert r.json() == {"runs": [
        {"dispatch_id": "so_aaaaaaaaaaaa", "title": "fix it", "part_of_pipeline": False},
        {"dispatch_id": "so_bbbbbbbbbbbb", "title": "part", "part_of_pipeline": True}]}
    assert client.get("/api/swarm-out/sessions/..%2Fetc/open-runs").status_code in (400, 404)
