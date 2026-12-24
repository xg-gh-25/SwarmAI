"""ToDo admission (core/todo_admission, design
docs/design/2026-12-24-todo-admission-and-close-judge.md §3, §9 rows 1 and 2).

Every create, whatever its source_type and whoever writes it, needs a priority (never
none) and an owner; Swarm's own ToDo needs a start condition that does not hold yet; a
ToDo a model gives the person needs one of the four reasons; a model's ToDo needs the
priority's reason, a next step and an acceptance. The radar CLI creates through the
same route.
"""
from __future__ import annotations

import json

import pytest

from schemas.todo import ToDoCreate, ToDoSourceType

#: every source type a create may carry: an ai_detected one is never created
#: (``test_no_model_creates_a_todo_on_its_own``)
SOURCE_TYPES = [t.value for t in ToDoSourceType if t is not ToDoSourceType.AI_DETECTED]
_PACKET = json.dumps({"next_step": "open the review", "acceptance": "the review has an answer"})


@pytest.fixture
async def tdb(tmp_path, monkeypatch):
    import database
    import core.todo_manager as tm_mod
    from database.sqlite import SQLiteDatabase
    d = SQLiteDatabase(db_path=str(tmp_path / "t.db"))
    await d.initialize()
    monkeypatch.setattr(database, "db", d)
    monkeypatch.setattr(tm_mod, "db", d)
    return d


def _data(**over) -> ToDoCreate:
    base = {"workspace_id": "swarmws", "title": "Answer the review", "priority": "medium",
            "priority_reason": "the reviewer waits", "owner": "person", "person_reason": "intent",
            "linked_context": _PACKET}
    return ToDoCreate(**{**base, **over})


async def _count(d) -> int:
    return len(await d.todos.list())


@pytest.mark.parametrize("source_type", SOURCE_TYPES)
@pytest.mark.parametrize("by_person", [True, False])
async def test_create_refuses_none_priority_and_missing_owner_for_every_source(tdb, source_type, by_person):
    """§9 row 1: priority none, or no owner, is refused for every source type and writer;
    nothing is written."""
    from core.todo_admission import AdmissionError
    from core.todo_manager import todo_manager
    for bad in ({"priority": "none"}, {"owner": None}, {"priority": "none", "owner": None}):
        with pytest.raises(AdmissionError):
            await todo_manager.create(_data(source_type=source_type, title=f"t {source_type} {bad}", **bad),
                                      by_person=by_person)
    assert await _count(tdb) == 0
    made = await todo_manager.create(_data(source_type=source_type), by_person=by_person)
    assert made.priority.value == "medium" and made.owner.value == "person"
    row = await tdb.todos.get(made.id)
    assert row["owner"] == "person" and row["priority_reason"] == "the reviewer waits"


async def test_swarm_owner_needs_start_when(tdb, monkeypatch):
    """§9 row 2: Swarm's own ToDo without a start condition is refused (it is work to hand to
    Swarm Out now); one whose condition already holds is refused too; a date still to come,
    or a run not yet accepted, is admitted and stored."""
    from core import swarm_out_settle
    from core.todo_admission import AdmissionError, NO_START
    from core.todo_manager import todo_manager
    monkeypatch.setattr(swarm_out_settle, "load",
                        lambda did: {"settled": {"outcome": "passed"}} if did == "so_aaaaaaaaaaaa" else {})
    for by_person in (True, False):
        with pytest.raises(AdmissionError, match="Swarm Out"):
            await todo_manager.create(_data(owner="swarm", person_reason=None), by_person=by_person)
    for start in ({"kind": "date", "at": "2020-01-01"},               # already passed
                  {"kind": "swarm_out_run", "ref": "so_aaaaaaaaaaaa"},  # already accepted
                  {"kind": "nobody_checks_this", "ref": "x", "states": ["done"]},
                  {"kind": "date", "at": "2999-01-01", "then": "expire"}):
        with pytest.raises(AdmissionError):
            await todo_manager.create(_data(owner="swarm", person_reason=None, start_when=start,
                                            title=f"bad start {start}"))
    assert await _count(tdb) == 0
    made = await todo_manager.create(_data(owner="swarm", person_reason=None, title="waits for a date",
                                           start_when={"kind": "date", "at": "2999-01-01",
                                                       "note": "after the release"}))
    assert made.owner.value == "swarm" and made.start_when == {"kind": "date", "at": "2999-01-01",
                                                               "note": "after the release"}
    waits = await todo_manager.create(_data(owner="swarm", person_reason=None, title="waits for a run",
                                            start_when={"kind": "swarm_out_run", "ref": "so_bbbbbbbbbbbb"}))
    assert waits.start_when == {"kind": "swarm_out_run", "ref": "so_bbbbbbbbbbbb", "states": ["accepted"]}
    with pytest.raises(AdmissionError, match="owner=swarm"):
        await todo_manager.create(_data(start_when={"kind": "date", "at": "2999-01-01"}, title="person+start"))
    assert "Swarm Out" in NO_START


async def test_model_written_person_owner_needs_reason(tdb):
    """§9 row 2: a model's ToDo for the person without a valid person_reason is refused, as is
    one without priority_reason, next_step or acceptance; the person's own form needs none."""
    from pydantic import ValidationError
    from core.todo_admission import AdmissionError
    from core.todo_manager import todo_manager
    for bad in ({"person_reason": None}, {"priority_reason": None}, {"priority_reason": "  "},
                {"linked_context": json.dumps({"next_step": "x"})},
                {"linked_context": json.dumps({"acceptance": "y"})}, {"linked_context": None}):
        with pytest.raises(AdmissionError):
            await todo_manager.create(_data(source_type="chat", title=f"model {bad}", **bad))
    with pytest.raises(ValidationError):
        _data(person_reason="because")                  # not one of the four
    assert await _count(tdb) == 0
    mine = await todo_manager.create(ToDoCreate(workspace_id="swarmws", title="my own", priority="low",
                                                owner="person"), by_person=True)
    assert mine.person_reason is None and mine.owner.value == "person"
    for reason in ("intent", "irreversible", "privacy", "account"):
        made = await todo_manager.create(_data(source_type="chat", person_reason=reason,
                                               title=f"reason {reason}"))
        assert made.person_reason == reason


@pytest.mark.parametrize("by_person", [True, False])
async def test_no_model_creates_a_todo_on_its_own(tdb, by_person):
    """The person's rule, 2026-12-24: an ``ai_detected`` create (CDF, a Bot, any unattended
    writer) is refused, however complete and clean, before any other check, and nothing
    is written."""
    from core.todo_manager import AutomaticToDoRefused, todo_manager
    for data in (_data(source_type="ai_detected"),
                 _data(source_type="ai_detected", owner="swarm", person_reason=None,
                       start_when={"kind": "date", "at": "2999-01-01"}),
                 _data(source_type="ai_detected", priority="none")):
        with pytest.raises(AutomaticToDoRefused):
            await todo_manager.create(data, by_person=by_person)
    assert issubclass(AutomaticToDoRefused, ValueError)      # the route answers 400
    assert await _count(tdb) == 0


def test_effective_owner_of_a_todo_written_before_the_field():
    """§8: a stored ToDo without owner reads chat -> swarm, a Bot's -> person, the person's
    form and messages -> person, CDF's -> swarm; owner_sql says the same over the table."""
    import sqlite3
    from core.todo_admission import effective_owner, owner_sql
    rows = [("a", None, "chat", None, "swarm"), ("b", None, "ai_detected", "Bot Inbox Bot", "person"),
            ("c", None, "ai_detected", "cdf:u1", "swarm"), ("d", None, "manual", None, "person"),
            ("e", None, "email", None, "person"), ("f", "swarm", "manual", None, "swarm"),
            ("g", "person", "chat", None, "person"), ("h", None, "integration", None, "swarm")]
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE todos (id TEXT, owner TEXT, source_type TEXT, source TEXT)")
    conn.executemany("INSERT INTO todos VALUES (?,?,?,?)", [r[:4] for r in rows])
    by_sql = dict(conn.execute(f"SELECT id, {owner_sql({'owner', 'source_type', 'source'})} FROM todos"))
    for tid, owner, st, source, want in rows:
        assert effective_owner({"owner": owner, "source_type": st, "source": source}) == want, tid
        assert by_sql[tid] == want, tid
    legacy = sqlite3.connect(":memory:")
    legacy.execute("CREATE TABLE todos (id TEXT, source_type TEXT, source TEXT)")
    legacy.execute("INSERT INTO todos VALUES ('x', 'chat', NULL)")
    assert legacy.execute(f"SELECT {owner_sql({'source_type', 'source'})} FROM todos").fetchone()[0] == "swarm"


def test_cli_add_goes_through_the_daemon(tmp_path, client):
    """§9 row 1/2 for the radar CLI: its add is a POST to the daemon as the agent, so a ToDo
    the admission refuses is not written, and one it takes is."""
    from tests.radar_cli_helpers import agent_key, cli, daemon
    with daemon(client, tmp_path) as (data_dir, port):
        import sqlite3
        conn = sqlite3.connect(data_dir / "data.db")
        before = conn.execute("SELECT COUNT(*) FROM todos").fetchone()[0]
        conn.close()
        key = agent_key()
        base = ("add", "--title", "CLI through the daemon", "--priority", "high",
                "--priority-reason", "a reviewer waits", "--next-step", "answer", "--acceptance", "answered")
        refused = cli(data_dir, port, *base, "--owner", "person", key=key)     # no person_reason
        assert refused.returncode != 0 and "person_reason" in refused.stderr
        refused = cli(data_dir, port, *base, "--owner", "swarm", key=key)      # no start_when
        assert refused.returncode != 0 and "Swarm Out" in refused.stderr
        made = cli(data_dir, port, *base, "--owner", "swarm", "--start-when",
                   '{"kind": "date", "at": "2999-06-01"}', key=key)
        assert made.returncode == 0, made.stderr
        conn = sqlite3.connect(data_dir / "data.db")
        rows = conn.execute("SELECT owner, priority, start_when, source_type FROM todos "
                            "WHERE title = 'CLI through the daemon'").fetchall()
        after = conn.execute("SELECT COUNT(*) FROM todos").fetchone()[0]
        conn.close()
        assert after == before + 1
        assert rows == [("swarm", "high", json.dumps({"at": "2999-06-01", "kind": "date"}), "chat")]


def test_the_form_s_own_create_is_the_person_s(client):
    """The app's form (the person's caller) needs only a priority and an owner."""
    import asyncio
    from tests.helpers import ensure_default_workspace
    asyncio.run(ensure_default_workspace())
    resp = client.post("/api/todos", json={"workspace_id": "swarmws", "title": "from the form",
                                           "priority": "high", "owner": "person"})
    assert resp.status_code == 201, resp.text
    resp = client.post("/api/todos", json={"workspace_id": "swarmws", "title": "from the form 2",
                                           "owner": "person"})
    assert resp.status_code == 400 and "priority" in resp.text
