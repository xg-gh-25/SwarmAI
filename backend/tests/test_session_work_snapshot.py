"""What a session's state says about work that goes on with no turn open
(core/session_state ``work_snapshot``).

Questions: does the push that says a turn ended carry, in the same envelope, whether
background work goes on and its tasks by title (a tab must never call the turn finished on
an older answer); when a task that finished within the turn holds the session until the
CLI reports idle, is its end pushed then, once; does the poll's entry say the same; are the rows the reader's own live
tasks, with the title the CLI gave them.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from core import session_events, session_state
from core.session_unit import SessionState, SessionUnit

ROW = {"id": "t1", "tool_use_id": "toolu_1", "title": "npm run build", "kind": "local_bash"}


@pytest.fixture
def hub(monkeypatch):
    h = session_events.SessionEventHub(buffer_size=100, queue_size=100)
    monkeypatch.setattr(session_events, "_hub", h)
    return h


def _unit(rows, *, pending=False) -> SessionUnit:
    """A real unit whose reader reports these background tasks."""
    unit = SessionUnit(session_id="S-work", agent_id="default")
    unit._transition(SessionState.IDLE)
    unit._stream_reader = SimpleNamespace(background_tasks=frozenset(r["id"] for r in rows),
                                          background_task_rows=lambda: list(rows), turn_pending=pending, _claims={})
    return unit


def _activity(h) -> list[dict]:
    log = h._logs.get("S-work")
    return [e for e in (log.buf if log else []) if e["type"] == "session_activity"]


def test_the_turns_end_says_whether_work_goes_on(hub):
    unit = _unit([ROW])
    unit.state = SessionState.STREAMING
    session_state.refresh_activity("S-work", unit)
    unit.state = SessionState.IDLE
    session_state.refresh_activity("S-work", unit)
    last = _activity(hub)[-1]
    assert last["activity"] == "idle"
    assert last["background_work"] is True and last["background_tasks"] == [ROW]


def test_a_quiet_session_says_nothing_runs(hub):
    unit = _unit([])
    unit.state = SessionState.STREAMING
    session_state.refresh_activity("S-work", unit)
    unit.state = SessionState.IDLE
    session_state.refresh_activity("S-work", unit)
    assert (_activity(hub)[-1]["background_work"], _activity(hub)[-1]["background_tasks"]) == (False, [])
    assert session_state.work_snapshot(None) == {"background_work": False, "background_tasks": []}


def test_a_turn_about_to_start_is_work_without_a_task():
    assert session_state.work_snapshot(_unit([], pending=True)) == {"background_work": True, "background_tasks": []}


@pytest.mark.asyncio
async def test_the_polls_entry_says_the_same(hub):
    entry = await session_state.session_state_entry(_unit([ROW]))
    assert entry["background_work"] is True and entry["background_tasks"] == [ROW]


def test_the_clis_idle_report_ends_the_work_the_last_push_named(hub):
    unit = _unit([], pending=True)               # the turn is over, the CLI has not said idle yet
    unit.state = SessionState.STREAMING
    session_state.refresh_activity("S-work", unit)
    unit.state = SessionState.IDLE
    session_state.refresh_activity("S-work", unit)
    said = _activity(hub)
    assert said[-1]["background_work"] is True
    session_state.refresh_work("S-work", unit)   # nothing changed: nothing said
    assert len(_activity(hub)) == len(said)
    unit._stream_reader.turn_pending = False
    session_state.refresh_work("S-work", unit)
    last = _activity(hub)[-1]
    assert (last["background_work"], last["activity"], last["activity_seq"]) == (False, "idle", said[-1]["activity_seq"])
    session_state.forget("S-work")
    session_state.refresh_work("S-work", unit)   # never pushed since: nothing to correct
    assert len(_activity(hub)) == len(said) + 1


def test_the_routers_idle_event_refreshes_the_work(monkeypatch):
    from unittest.mock import MagicMock
    from core.session_router import SessionRouter
    r = SessionRouter(prompt_builder=MagicMock())
    seen = []
    monkeypatch.setattr(session_state, "refresh_work", lambda sid, unit: seen.append(sid))
    monkeypatch.setattr(r, "enqueue_drain", lambda sid: None)
    r._on_unit_cli_event("S-work", "idle")
    assert seen == ["S-work"]
