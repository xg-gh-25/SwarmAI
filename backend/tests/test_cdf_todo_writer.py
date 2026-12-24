"""The CDF writer's TODO destination (design docs/design/2026-11-30-cdf-gaps-out-of-ddd.md
§2.3, §6).

A judged ``todo`` unit becomes one ``ai_detected`` ToDo through ``todo_manager.create``,
run on the daemon's main loop (``core.ingestion.main_loop``), never on the CDF thread's own
loop. The plan records the intent first; ``recover`` finds an existing ToDo by its source
``cdf:<unit id>`` in any status, so a crash after the intent never makes a second one.
The gate refusing it is a terminal ``todo_refused``; an unavailable loop, a timeout or a
database error is an infrastructure failure, retried with backoff.
"""
from __future__ import annotations

from tests.helpers import admitted_create
import asyncio
import json
import sqlite3
import statistics
import threading
import time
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


def test_a_todo_unit_becomes_one_ai_detected_todo(cdf_env, main_loop) -> None:
    before = (cdf_env["ddd"] / "IMPROVEMENT.md").read_bytes()
    unit_id = _enqueue(todo(why="An untested recovery path is the one that fails in production."))
    _drain(cdf_env, run_lane=True)
    row = _unit(unit_id)
    assert row["state"] == "written", row
    rows = _todos(cdf_env)
    assert len(rows) == 1
    made = rows[0]
    assert made["source"] == f"cdf:{unit_id}" and made["source_type"] == "ai_detected"
    assert made["status"] == "pending" and made["title"] == "Add a recovery test for the run lane"
    assert "no test that forces it to run" in made["description"]
    assert "run run_abc" in made["description"] and "Brain P" in made["description"]
    ctx = json.loads(made["linked_context"])
    assert ctx["type"] == "cdf" and ctx["unit_id"] == unit_id and ctx["project"] == "P"
    assert ctx["run_id"] == "run_abc" and ctx["next_step"].startswith("Write a test")
    [plan] = row["plans"]
    assert (plan["op_kind"], plan["target_path"], plan["step"]) == ("ingestion_unit", "TODO", "done")
    assert json.loads(plan["anchors_present"]) == [f"todo:{made['id']}"]
    assert (cdf_env["ddd"] / "IMPROVEMENT.md").read_bytes() == before


def test_gate_refusal_is_terminal(cdf_env, main_loop, monkeypatch) -> None:
    monkeypatch.setattr("core.injection_patterns.scan_text", lambda text, **_: bool(text))
    unit_id = _enqueue(todo())
    _drain(cdf_env, run_lane=True)
    row = _unit(unit_id)
    assert (row["state"], row["reason"]) == ("rejected", "todo_refused")
    assert _todos(cdf_env) == []
    assert [p["step"] for p in row["plans"]] == ["abandoned"]


def test_main_loop_unavailable_defers(cdf_env, main_loop) -> None:
    from core.ingestion import main_loop as bridge
    from core.ingestion.store import connect_rw
    bridge.set_loop(None)
    unit_id = _enqueue(todo())
    _drain(cdf_env, run_lane=True)
    row = _unit(unit_id)
    assert row["state"] == "deferred" and row["reason"].startswith("error:"), row
    assert row["attempts"] == 1 and _todos(cdf_env) == []
    assert all(p["step"] == "abandoned" for p in row["plans"])
    # the loop is back: the retry writes it, once
    bridge.set_loop(main_loop)
    conn = connect_rw()
    conn.execute("UPDATE ingestion_units SET next_attempt_at=? WHERE unit_id=?",
                 ("2000-01-01T00:00:00+00:00", unit_id))
    conn.execute("UPDATE ingestion_inbox SET state='queued'")
    conn.commit()
    conn.close()
    _drain(cdf_env, run_lane=True)
    assert _unit(unit_id)["state"] == "written" and len(_todos(cdf_env)) == 1


def test_create_runs_on_the_main_loop_from_both_cdf_threads(cdf_env, main_loop, monkeypatch) -> None:
    """The run lane has no loop of its own and the ingestion thread runs one: from either,
    the create runs on the daemon's loop, and no connection pool is made for another."""
    from core.todo_manager import todo_manager
    from database import sqlite as sqlite_module
    seen: list[int] = []
    real = todo_manager.create

    async def create(data):
        seen.append(id(asyncio.get_running_loop()))
        return await real(data)

    monkeypatch.setattr(todo_manager, "create", create)
    _enqueue(todo(title="From the run lane"))
    lane = threading.Thread(target=_drain, args=(cdf_env,), kwargs={"run_lane": True},
                            name="cdf-run-lane")
    lane.start()
    lane.join(60)
    other: list[int] = []

    def ingestion_thread() -> None:
        loop = asyncio.new_event_loop()
        other.append(id(loop))

        async def run() -> None:
            _drain(cdf_env)                 # the scheduler lane runs inside this loop
        try:
            loop.run_until_complete(run())
        finally:
            loop.close()

    _enqueue(todo(title="From the ingestion thread"), source="S6", ref="hive:so_cccccccccccc")
    worker = threading.Thread(target=ingestion_thread, name="cdf-ingestion")
    worker.start()
    worker.join(60)
    assert len(_todos(cdf_env)) == 2
    assert seen == [id(main_loop), id(main_loop)]
    assert not [key for key in sqlite_module._POOL_REGISTRY if key[1] in other]


def test_recover_after_intent_finds_handled_todo(cdf_env, main_loop, monkeypatch) -> None:
    """R28: the process stops right after the intent is recorded. The ToDo was created
    and the person already handled it: recovery finds it by its source and makes no
    second one."""
    from core.ingestion import api, writer
    from core.ingestion.owner import acquire

    class Crash(BaseException):
        pass

    def crash(*_a, **_k):
        raise Crash()

    unit_id = _enqueue(todo())
    real = writer._create_todo
    monkeypatch.setattr(writer, "_create_todo", crash)
    with pytest.raises(Crash):
        _drain(cdf_env, run_lane=True)
    monkeypatch.setattr(writer, "_create_todo", real)
    row = _unit(unit_id)
    assert row["state"] == "writing" and [p["step"] for p in row["plans"]] == ["planned"]
    # what the create did before the process stopped: the ToDo exists, and was handled
    from core.todo_manager import todo_manager
    from schemas.todo import ToDoCreate, ToDoSourceType, ToDoStatus, ToDoUpdate
    made = asyncio.run_coroutine_threadsafe(todo_manager.create(admitted_create(
        workspace_id="", title="Add a recovery test for the run lane", source=f"cdf:{unit_id}",
        source_type=ToDoSourceType.AI_DETECTED)), main_loop).result(10)
    asyncio.run_coroutine_threadsafe(todo_manager.update(made.id, ToDoUpdate(
        status=ToDoStatus.HANDLED)), main_loop).result(10)
    owner = acquire()
    try:
        conn = api.connect_rw()
        owner.adopt(conn)
        counts = writer.recover(conn)
        conn.close()
    finally:
        owner.release()
    assert counts["recovered"] == 1
    row = _unit(unit_id)
    assert row["state"] == "written" and [p["step"] for p in row["plans"]] == ["done"]
    assert json.loads(row["plans"][0]["anchors_present"]) == [f"todo:{made.id}"]
    assert [t["id"] for t in _todos(cdf_env)] == [made.id]


def test_recover_after_intent_creates_the_missing_todo(cdf_env, main_loop, monkeypatch) -> None:
    """The process stopped before the create: recovery creates it, once."""
    from core.ingestion import api, writer
    from core.ingestion.owner import acquire

    class Crash(BaseException):
        pass

    def crash(*_a, **_k):
        raise Crash()

    unit_id = _enqueue(todo())
    real = writer._create_todo
    monkeypatch.setattr(writer, "_create_todo", crash)
    with pytest.raises(Crash):
        _drain(cdf_env, run_lane=True)
    monkeypatch.setattr(writer, "_create_todo", real)
    owner = acquire()
    try:
        conn = api.connect_rw()
        owner.adopt(conn)
        writer.recover(conn)
        writer.recover(conn)                         # a second pass changes nothing
        conn.close()
    finally:
        owner.release()
    assert _unit(unit_id)["state"] == "written"
    assert [t["source"] for t in _todos(cdf_env)] == [f"cdf:{unit_id}"]


def test_same_title_open_cdf_todo_is_not_created_again(cdf_env, main_loop) -> None:
    first = _enqueue(todo(title="Add a recovery test for the run lane"))
    _drain(cdf_env, run_lane=True)
    [made] = _todos(cdf_env)
    again = _enqueue(todo(title="add a RECOVERY test, for the run-lane!",
                          what="Another session saw the same missing test."),
                     source="S6", ref="hive:so_cccccccccccc")
    _drain(cdf_env)
    row = _unit(again)
    assert (row["state"], row["reason"]) == ("rejected", "already_exists")
    assert json.loads(row["decision"])["version_vector"]["same_todo"] == made["id"]
    assert len(_todos(cdf_env)) == 1 and first != again


def test_a_declared_same_names_an_open_cdf_todo(cdf_env, main_loop) -> None:
    _enqueue(todo(title="Write the migration report"))
    _drain(cdf_env, run_lane=True)
    [made] = _todos(cdf_env)
    same = _enqueue(todo(title="Report what the migration did", same=made["id"]), ref="run_def")
    _drain(cdf_env, run_lane=True)
    assert (_unit(same)["state"], _unit(same)["reason"]) == ("rejected", "already_exists")
    # a declared id that names no open CDF ToDo of the project is no reason to skip it
    other = _enqueue(todo(title="Another piece of work", same="00000000-0000-4000-8000-000000000000"),
                     ref="run_ghi")
    _drain(cdf_env, run_lane=True)
    assert _unit(other)["state"] == "written" and len(_todos(cdf_env)) == 2


def test_bridge_timing_is_measured(cdf_env, main_loop) -> None:
    """The create through the bridge, measured (design §2.3: p50 / p95 in the test log)."""
    from core.ingestion import main_loop as bridge
    from core.todo_manager import todo_manager
    from schemas.todo import ToDoCreate, ToDoSourceType
    took = []
    for i in range(20):
        start = time.perf_counter()
        bridge.run(todo_manager.create(admitted_create(
            workspace_id="", title=f"timing {i}", source=f"cdf:timing-{i}",
            source_type=ToDoSourceType.AI_DETECTED)), timeout=30)
        took.append((time.perf_counter() - start) * 1000)
    took.sort()
    p50, p95 = statistics.median(took), took[int(len(took) * 0.95) - 1]
    print(f"todo create through the main-loop bridge: p50 {p50:.1f} ms, p95 {p95:.1f} ms")
    assert len(_todos(cdf_env)) == 20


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


def test_two_cdf_threads_with_the_same_work_make_one_todo(cdf_env, main_loop, monkeypatch) -> None:
    """The run lane and the ingestion thread write at once: the same-work check and the
    create are one step, so the second sees the first's ToDo."""
    from core.ingestion import api, writer
    from core.ingestion.owner import acquire
    from core.ingestion.worker import IngestionWorker, RunLaneExecutor
    entered = threading.Event()
    calls: list[str] = []
    real_same, real_create = writer._same_todo, writer._create_todo

    def same(spec):
        calls.append(threading.current_thread().name)
        if len(calls) > 1:
            entered.set()
        return real_same(spec)

    def create(data):
        entered.wait(3)                       # the other thread's check, if it can run now
        return real_create(data)

    monkeypatch.setattr(writer, "_same_todo", same)
    monkeypatch.setattr(writer, "_create_todo", create)
    _enqueue(todo(title="Add a recovery test for the run lane"))
    _enqueue(todo(title="add a recovery test for the run lane"), source="S6", ref="hive:so_dddddddddddd")
    owner = acquire()
    errors: list[BaseException] = []

    def lane() -> None:
        try:
            conn = api.connect_rw()
            owner.adopt(conn)
            RunLaneExecutor(owner, cdf_env["workspace"])._drain(conn)
            conn.close()
        except BaseException as exc:  # noqa: BLE001 -- reported below
            errors.append(exc)

    def ingestion() -> None:
        try:
            conn = api.connect_rw()
            owner.adopt(conn)
            worker = IngestionWorker(owner, cdf_env["workspace"])
            for _ in range(20):
                if not worker.run_once(conn):
                    break
            conn.close()
        except BaseException as exc:  # noqa: BLE001 -- reported below
            errors.append(exc)

    try:
        threads = [threading.Thread(target=lane, name="cdf-run-lane"),
                   threading.Thread(target=ingestion, name="cdf-ingestion")]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
    finally:
        owner.release()
    assert not errors, errors
    assert len({name for name in calls}) == 2, calls      # both threads checked
    assert len(_todos(cdf_env)) == 1, [t['title'] for t in _todos(cdf_env)]


def test_a_todo_plan_that_fails_in_recovery_is_counted_and_deferred(cdf_env, main_loop, monkeypatch) -> None:
    """R28: recovery runs a TODO plan whose create fails again: the plan is abandoned,
    counted, and its unit deferred with a backoff (not requeued at once)."""
    from core.ingestion import api, writer
    from core.ingestion.owner import acquire

    class Crash(BaseException):
        pass

    def crash(*_a, **_k):
        raise Crash()

    def fails(*_a, **_k):
        raise RuntimeError("the loop went away")

    unit_id = _enqueue(todo())
    monkeypatch.setattr(writer, "_create_todo", crash)
    with pytest.raises(Crash):
        _drain(cdf_env, run_lane=True)
    monkeypatch.setattr(writer, "_create_todo", fails)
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
    """A ToDo is not a brain entry: the brain's change list (the monthly audit reads it with
    no project) leaves the TODO plans out."""
    from core.ingestion.queries import brain_changes
    from core.ingestion.store import connect_ro
    _enqueue(todo())
    _drain(cdf_env, run_lane=True)
    assert len(_todos(cdf_env)) == 1
    conn = connect_ro()
    try:
        changes = brain_changes(conn, since="2000-01-01T00:00:00+00:00")
    finally:
        conn.close()
    assert [c for c in changes if c["path"] == "TODO"] == []


def test_a_cdf_todo_is_not_an_entry_of_the_used_rate(cdf_env, main_loop) -> None:
    """The written-then-used rate counts entries CDF wrote; a ToDo is none."""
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
