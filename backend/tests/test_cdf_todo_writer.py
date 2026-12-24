"""The CDF writer's TODO destination (design docs/design/2026-11-30-cdf-gaps-out-of-ddd.md
§2.3, §6; the person's rule of 2026-12-24).

A judged ``todo`` unit makes no ToDo and hands its work nowhere: its plan (an
``ingestion_unit`` journal row whose target is TODO) ends the unit rejected ``todo_off``.
A ToDo an earlier version already made from the unit (source ``cdf:<unit id>``, in any
status) is kept as the unit's result, so a retried or recovered plan never ends twice. A
store that cannot be read is an infrastructure failure, retried with backoff.
"""
from __future__ import annotations

from tests.helpers import admitted_create
import asyncio
import json
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any

import pytest

from tests.test_cdf_v2_e2e import _drain, cdf_env  # noqa: F401 -- the fixture
from tests.test_cdf_todo_contract import todo


@pytest.fixture
def main_loop(cdf_env, monkeypatch):
    """The daemon's main loop, on a thread of its own, with the workspace config the
    ToDo manager defaults to."""
    from core.ingestion import main_loop as bridge
    monkeypatch.setattr("core.todo_manager.db", cdf_env["db"])
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, name="daemon-main", daemon=True)
    thread.start()
    now = datetime.now(timezone.utc).isoformat()
    asyncio.run_coroutine_threadsafe(cdf_env["db"].workspace_config.put({
        "id": "swarmws", "name": "SwarmWS", "file_path": str(cdf_env["workspace"]), "icon": "x",
        "context": "test", "created_at": now, "updated_at": now}), loop).result(10)
    bridge.set_loop(loop)
    yield loop
    bridge.set_loop(None)
    loop.call_soon_threadsafe(loop.stop)
    thread.join(10)


def _todos(env) -> list[dict[str, Any]]:
    conn = sqlite3.connect(env["data"] / "data.db")
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM todos ORDER BY created_at")]
    finally:
        conn.close()


def _enqueue(unit: dict, *, source: str = "S3", ref: str = "run_abc") -> str:
    """Queue *unit* the way its source does: S3 for a run's report (project fixed by
    the run), S6 hive:<dispatch> for a Hive lesson."""
    import uuid
    from core.ingestion import api_v2, contracts_v2
    root = api_v2.register_root("agent_document", f"{ref}:{uuid.uuid4().hex}", json.dumps(unit),
                                "external")
    typed = contracts_v2.SOURCE_UNIT.validate_python({**unit, "evidence": [f"doc:{root}"]})
    snapshot = {"project": "P"} if source == "S3" else {"explicit_project": "P"}
    res = api_v2.enqueue_unit(source, ref, typed, session_id=None,
                              run_id=ref if source == "S3" else None,
                              project_snapshot=snapshot, attempt_id="attempt:t")
    assert res.status == "queued", res
    return f"{res.candidate_id}.unit"


def _unit(unit_id: str) -> dict[str, Any]:
    from core.ingestion.store import connect_ro
    conn = connect_ro()
    try:
        row = conn.execute("SELECT * FROM ingestion_units WHERE unit_id=?", (unit_id,)).fetchone()
        plans = [dict(r) for r in conn.execute(
            "SELECT op_kind,target_path,step,anchors_present,tree_manifest FROM ingestion_writes "
            "WHERE unit_id=?", (unit_id,))]
        return {**dict(row), "plans": plans}
    finally:
        conn.close()


def _no_hand_off(monkeypatch) -> list[str]:
    """Record every way work could leave for the Swarm Out hub, or a ToDo be made."""
    from core import swarm_hub, todo_handoff
    from core.todo_manager import todo_manager
    calls: list[str] = []

    def record(name):
        async def called(*_a, **_k):
            calls.append(name)
            raise AssertionError(f"{name} was called for a todo unit")
        return called

    monkeypatch.setattr(swarm_hub, "send", record("swarm_hub.send"))
    monkeypatch.setattr(swarm_hub, "send_message", record("swarm_hub.send_message"))
    monkeypatch.setattr(todo_handoff, "send", record("todo_handoff.send"))
    monkeypatch.setattr(todo_manager, "create", record("todo_manager.create"))
    return calls


def test_a_todo_unit_makes_no_todo_and_starts_no_hand_off(cdf_env, main_loop, monkeypatch) -> None:
    """Whatever the unit says (a run's leftover, a Hive's), it ends rejected ``todo_off``:
    no ToDo, nothing handed to the hub, nothing written to the Brain."""
    calls = _no_hand_off(monkeypatch)
    before = (cdf_env["ddd"] / "IMPROVEMENT.md").read_bytes()
    units = [_enqueue(todo(why="An untested recovery path is the one that fails in production.")),
             _enqueue(todo(title="From a Hive", left_because="scope", person_reason=None),
                      source="S6", ref="hive:so_cccccccccccc"),
             _enqueue(todo(title="Waits for a date", left_because="waits_on", person_reason=None,
                           start_when='{"kind": "date", "at": "2999-01-01"}'), ref="run_def")]
    _drain(cdf_env, run_lane=True)
    _drain(cdf_env)
    for unit_id in units:
        row = _unit(unit_id)
        assert (row["state"], row["reason"]) == ("rejected", "todo_off"), row
        assert [(p["target_path"], p["step"]) for p in row["plans"]] == [("TODO", "abandoned")]
    assert _todos(cdf_env) == [] and calls == []
    assert (cdf_env["ddd"] / "IMPROVEMENT.md").read_bytes() == before


def test_no_main_loop_is_needed(cdf_env, main_loop) -> None:
    """The writer runs nothing on the daemon's loop for a todo unit: without one it still
    ends the unit, at once."""
    from core.ingestion import main_loop as bridge
    bridge.set_loop(None)
    unit_id = _enqueue(todo())
    _drain(cdf_env, run_lane=True)
    row = _unit(unit_id)
    assert (row["state"], row["reason"]) == ("rejected", "todo_off"), row
    assert _todos(cdf_env) == []


class _Crash(BaseException):
    pass


def _crash_after_intent(monkeypatch) -> None:
    """The process stops right after the plan's intent is recorded."""
    def crash(*_a, **_k):
        raise _Crash()
    monkeypatch.setattr("core.cdf_todos.find_by_source_sync", crash)


def _recover() -> dict:
    from core.ingestion import api, writer
    from core.ingestion.owner import acquire
    owner = acquire()
    try:
        conn = api.connect_rw()
        owner.adopt(conn)
        counts = writer.recover(conn)
        writer.recover(conn)                         # a second pass changes nothing
        conn.close()
    finally:
        owner.release()
    return counts


def test_recover_after_intent_finds_a_todo_an_earlier_version_made(cdf_env, main_loop, monkeypatch) -> None:
    """R28: the process stopped right after the intent, and an earlier version had made the
    ToDo (the person already handled it): recovery ends the unit on that ToDo, makes no
    second one."""
    from core import cdf_todos
    real = cdf_todos.find_by_source_sync
    unit_id = _enqueue(todo())
    _crash_after_intent(monkeypatch)
    with pytest.raises(_Crash):
        _drain(cdf_env, run_lane=True)
    monkeypatch.setattr(cdf_todos, "find_by_source_sync", real)
    row = _unit(unit_id)
    assert row["state"] == "writing" and [p["step"] for p in row["plans"]] == ["planned"]
    from core.todo_manager import todo_manager
    from database import db
    from schemas.todo import ToDoSourceType, ToDoStatus, ToDoUpdate
    made = asyncio.run_coroutine_threadsafe(todo_manager.create(admitted_create(
        workspace_id="", title="Add a recovery test for the run lane", source=f"cdf:{unit_id}",
        source_type=ToDoSourceType.CHAT)), main_loop).result(10)
    asyncio.run_coroutine_threadsafe(db.todos.update(made.id, {"source_type": "ai_detected"}),
                                     main_loop).result(10)
    asyncio.run_coroutine_threadsafe(todo_manager.update(made.id, ToDoUpdate(
        status=ToDoStatus.HANDLED)), main_loop).result(10)
    assert _recover()["recovered"] == 1
    row = _unit(unit_id)
    assert row["state"] == "written" and [p["step"] for p in row["plans"]] == ["done"]
    assert json.loads(row["plans"][0]["anchors_present"]) == [f"todo:{made.id}"]
    assert [t["id"] for t in _todos(cdf_env)] == [made.id]


def test_recover_after_intent_makes_no_todo(cdf_env, main_loop, monkeypatch) -> None:
    """The process stopped after the intent, and no ToDo exists: recovery ends the unit
    rejected ``todo_off``, once, and creates nothing."""
    from core import cdf_todos
    real = cdf_todos.find_by_source_sync
    calls = _no_hand_off(monkeypatch)
    unit_id = _enqueue(todo())
    _crash_after_intent(monkeypatch)
    with pytest.raises(_Crash):
        _drain(cdf_env, run_lane=True)
    monkeypatch.setattr(cdf_todos, "find_by_source_sync", real)
    _recover()
    row = _unit(unit_id)
    assert (row["state"], row["reason"]) == ("rejected", "todo_off")
    assert _todos(cdf_env) == [] and calls == []


def test_a_credential_in_the_next_step_is_stored_nowhere(cdf_env, main_loop) -> None:
    """A todo whose next step carries a token is refused at the door
    (``provenance.check_unit``: the memory guard finds a secret in the unit's text), so it
    reaches neither the inbox nor a ToDo (whose description and linked_context a
    dispatched agent's prompt would carry)."""
    import uuid
    from core.ingestion import api_v2, contracts_v2
    from core.ingestion.store import connect_ro
    leaked = "".join(("ghp", "_", "abcdefghijklmnopqrstuvwxyz0123456789"))  # no literal token in the tree
    unit = todo(next_step=f"Retry the push with the token {leaked} once the remote is back.")
    root = api_v2.register_root("agent_document", f"run_abc:{uuid.uuid4().hex}", json.dumps(unit),
                                "external")
    typed = contracts_v2.SOURCE_UNIT.validate_python({**unit, "evidence": [f"doc:{root}"]})
    res = api_v2.enqueue_unit("S3", "run_abc", typed, session_id=None, run_id="run_abc",
                              project_snapshot={"project": "P"}, attempt_id="attempt:t")
    assert (res.status, res.detail) == ("rejected", "unsafe")
    _drain(cdf_env, run_lane=True)
    assert _todos(cdf_env) == []
    conn = connect_ro()
    try:
        stored = [r[0] for r in conn.execute("SELECT payload FROM ingestion_inbox")]
    finally:
        conn.close()
    assert not any(leaked in (p or "") for p in stored)


def test_a_todo_plan_that_fails_in_recovery_is_counted_and_deferred(cdf_env, main_loop, monkeypatch) -> None:
    """R28: recovery runs a TODO plan whose store read fails again: the plan is abandoned,
    counted, and its unit deferred with a backoff (not requeued at once)."""
    from core.ingestion import api, writer
    from core.ingestion.owner import acquire

    def fails(*_a, **_k):
        raise sqlite3.OperationalError("database is locked")

    unit_id = _enqueue(todo())
    _crash_after_intent(monkeypatch)
    with pytest.raises(_Crash):
        _drain(cdf_env, run_lane=True)
    monkeypatch.setattr("core.cdf_todos.find_by_source_sync", fails)
    owner = acquire()
    try:
        conn = api.connect_rw()
        owner.adopt(conn)
        counts = writer.recover(conn)
        conn.close()
    finally:
        owner.release()
    assert counts["abandoned"] == 1 and counts["requeued"] == 0, counts
    row = _unit(unit_id)
    assert row["state"] == "deferred" and row["next_attempt_at"], row
    assert [p["step"] for p in row["plans"]] == ["abandoned"] and _todos(cdf_env) == []


def test_a_cdf_todo_is_no_change_to_the_brain(cdf_env, main_loop) -> None:
    """A todo unit is not a brain entry: the brain's change list (the monthly audit reads it
    with no project) leaves the TODO plans out."""
    from core.ingestion.queries import brain_changes
    from core.ingestion.store import connect_ro
    _enqueue(todo())
    _drain(cdf_env, run_lane=True)
    assert _todos(cdf_env) == []
    conn = connect_ro()
    try:
        changes = brain_changes(conn, since="2000-01-01T00:00:00+00:00")
    finally:
        conn.close()
    assert [c for c in changes if c["path"] == "TODO"] == []


def test_a_cdf_todo_is_not_an_entry_of_the_used_rate(cdf_env, main_loop) -> None:
    """The written-then-used rate counts entries CDF wrote; a todo unit is none."""
    from core.ingestion.status import north_star
    from core.ingestion.store import connect_ro
    _enqueue(todo())
    _drain(cdf_env, run_lane=True)
    conn = connect_ro()
    try:
        rate = north_star(conn)
    finally:
        conn.close()
    assert rate["young_written"] == 0 and rate["mature_written"] == 0, rate
