"""Where a run's leftover work goes (core/todo_followups, design
docs/design/2026-12-24-todo-admission-and-close-judge.md §6, §9 row 6).

A Hive's open_work no longer becomes a ToDo by itself: scope / capability / review_cap
work goes to the Swarm Out hub as a follow-up task with its chain level, and the third
level becomes a ToDo of Swarm's that starts the next day; waits_on is a ToDo of Swarm's
with its start condition, needs_person one of the person's.
"""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from tests.test_cdf_todo_contract import todo
from tests.test_cdf_todo_writer import _enqueue, _todos, _unit, main_loop  # noqa: F401 -- fixture
from tests.test_cdf_v2_e2e import _drain, cdf_env  # noqa: F401 -- the fixture

DISPATCH = "so_aaaaaaaaaaaa"


@pytest.fixture
def hub(monkeypatch):
    """The Swarm Out hub: a session router is there, and each send is recorded."""
    from core import session_registry, swarm_hub
    sent: list = []

    async def send(router, text, *, client_id, label):
        sent.append({"text": text, "client_id": client_id(swarm_hub.target()) if callable(client_id)
                     else client_id})
        return {"session_id": "hub-session", "queued": False, "started": False, "duplicate": False}
    monkeypatch.setattr(session_registry, "session_router", object())
    monkeypatch.setattr(swarm_hub, "send", send)
    return sent


def _left(lb: str, title: str, **extra) -> dict:
    unit = todo(title=title, left_because=lb, person_reason=None)
    unit.update(extra)
    return unit


def test_scope_unit_goes_to_hub_not_todo(cdf_env, main_loop, hub) -> None:
    """§9 row 6: scope, capability and review_cap work of a Hive run is handed to the hub
    (no ToDo); its level is one more than its dispatch's; the third level is a ToDo of
    Swarm's starting the next day."""
    from core import todo_followups
    ids = [_enqueue(_left(lb, f"Left for {lb}"), source="S6", ref=f"hive:{DISPATCH}")
           for lb in todo_followups.FOLLOWUP_KINDS]
    _drain(cdf_env, run_lane=True)
    assert _todos(cdf_env) == [], "no Hive open_work becomes a ToDo directly"
    assert len(hub) == 3
    records = todo_followups.load()
    for unit_id in ids:
        row = _unit(unit_id)
        assert row["state"] == "written", row
        [plan] = row["plans"]
        fid = todo_followups.followup_id(unit_id)
        assert json.loads(plan["anchors_present"]) == [f"followup:{fid}"]
        assert records[fid]["level"] == 1 and records[fid]["origin"] == DISPATCH
    assert all("chain level 1 of at most 2" in s["text"] and "--followup fu_" in s["text"] for s in hub)
    # the hub dispatched the first follow-up: what that run leaves is level 2, still the hub's
    first = todo_followups.followup_id(ids[0])
    assert todo_followups.link(first, "so_bbbbbbbbbbbb") == {"ok": True, "level": 1}
    level2 = _enqueue(_left("capability", "Still no review tool"), source="S6", ref="hive:so_bbbbbbbbbbbb")
    _drain(cdf_env, run_lane=True)
    assert _todos(cdf_env) == [] and len(hub) == 4 and "chain level 2" in hub[-1]["text"]
    assert todo_followups.link(todo_followups.followup_id(level2), "so_cccccccccccc")["level"] == 2
    # the third level is not dispatched again: a ToDo of Swarm's, from tomorrow
    _enqueue(_left("review_cap", "Review rounds ran out again"), source="S6", ref="hive:so_cccccccccccc")
    _drain(cdf_env, run_lane=True)
    assert len(hub) == 4
    [made] = _todos(cdf_env)
    assert made["owner"] == "swarm" and made["source_type"] == "ai_detected"
    start = json.loads(made["start_when"])
    assert start["kind"] == "date" and start["at"] == (date.today() + timedelta(days=1)).isoformat()
    ctx = json.loads(made["linked_context"])
    assert ctx["followup_level"] == 3 and todo_followups.load()[ctx["followup_id"]]["level"] == 3


def test_waits_on_and_needs_person_become_todos(cdf_env, main_loop, hub) -> None:
    waits = _left("waits_on", "Merge after the release",
                  start_when=json.dumps({"kind": "date", "at": "2999-03-01"}))
    mine = todo(title="Sign the travel claim", left_because="needs_person", person_reason="account")
    _enqueue(waits, source="S6", ref=f"hive:{DISPATCH}")
    _enqueue(mine, source="S6", ref=f"hive:{DISPATCH}")
    _drain(cdf_env, run_lane=True)
    assert hub == []
    rows = {r["title"]: r for r in _todos(cdf_env)}
    assert rows["Merge after the release"]["owner"] == "swarm"
    assert json.loads(rows["Merge after the release"]["start_when"]) == {"kind": "date", "at": "2999-03-01"}
    assert rows["Sign the travel claim"]["owner"] == "person"
    assert rows["Sign the travel claim"]["person_reason"] == "account"
    assert {r["priority"] for r in rows.values()} == {"medium"}


def test_no_router_raises_for_retry(cdf_env, main_loop, monkeypatch) -> None:
    """With no hub here the follow-up is not lost and not turned into a ToDo: the unit is
    tried again later."""
    from core import session_registry
    monkeypatch.setattr(session_registry, "session_router", None)
    unit_id = _enqueue(_left("scope", "Out of scope here"), source="S6", ref=f"hive:{DISPATCH}")
    _drain(cdf_env, run_lane=True)
    assert _todos(cdf_env) == []
    row = _unit(unit_id)
    assert row["state"] != "written" and all(p["step"] != "done" for p in row["plans"])


def test_route_by_left_because(monkeypatch, tmp_path):
    from core import todo_followups as fu
    monkeypatch.setattr(fu, "_path", lambda: tmp_path / "followups.json")
    assert fu.route({"left_because": "scope"}) == {"to": "followup", "level": 1}
    assert fu.route({"left_because": "capability", "dispatch_id": DISPATCH}) == {"to": "followup", "level": 1}
    assert fu.route({"left_because": None})["to"] == "refuse"
    assert fu.route({"left_because": "needs_person", "person_reason": "intent"})["owner"] == "person"
    waits = fu.route({"left_because": "waits_on", "start_when": '{"kind": "date", "at": "2999-01-01"}'})
    assert waits["owner"] == "swarm" and waits["start_when"] == {"kind": "date", "at": "2999-01-01"}
    fu._save({"fu_000000000001": {"level": 2, "dispatches": [DISPATCH]}})
    third = fu.route({"left_because": "review_cap", "dispatch_id": DISPATCH})
    assert third["to"] == "todo" and third["owner"] == "swarm" and third["level"] == 3
    assert fu.link("not-an-id", DISPATCH)["ok"] is False


def test_the_chain_level_survives_a_redispatch_and_a_local_run(monkeypatch, tmp_path):
    """A follow-up dispatched again after a failed dispatch keeps its level on the second
    dispatch's leftovers, and a dispatch that ran as a pipeline run on this machine (its
    leftovers name the run, not the dispatch) keeps it too: the chain never restarts."""
    from core import todo_followups as fu
    from core.swarm_out import pipeline_run_id
    monkeypatch.setattr(fu, "_path", lambda: tmp_path / "followups.json")
    fu._save({"fu_000000000002": {"level": 2, "dispatches": []}})
    assert fu.link("fu_000000000002", DISPATCH) == {"ok": True, "level": 2}
    assert fu.link("fu_000000000002", "so_bbbbbbbbbbbb") == {"ok": True, "level": 2}
    assert fu.link("fu_000000000002", "so_bbbbbbbbbbbb") == {"ok": True, "level": 2}
    assert fu.load()["fu_000000000002"]["dispatches"] == [DISPATCH, "so_bbbbbbbbbbbb"]
    assert fu.route({"left_because": "scope", "dispatch_id": "so_bbbbbbbbbbbb"})["level"] == 3
    assert fu.route({"left_because": "scope", "run_id": pipeline_run_id(DISPATCH)})["level"] == 3
    assert fu.route({"left_because": "scope", "run_id": pipeline_run_id(DISPATCH, 1)})["level"] == 3
    assert fu.route({"left_because": "scope", "run_id": "run_00000000"}) == {"to": "followup", "level": 1}
    for i in range(fu.MAX_DISPATCHES - 2):
        assert fu.link("fu_000000000002", f"so_{i:012x}")["ok"] is True
    assert fu.link("fu_000000000002", "so_ffffffffffff")["ok"] is False
