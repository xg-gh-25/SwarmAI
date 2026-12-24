"""The AutoToDo Bot (design docs/design/2026-12-24-todo-admission-and-close-judge.md §5,
§7, §9 row 9): an ordinary Bot on the Bots product with the ToDo list as its input; one
wake hands at most HANDOFF_CAP ToDos to Swarm Out; it wakes on a new ToDo and once a day,
never on its own edits; the Inbox Bot's ToDos carry the admission fields and its Swarm's
own work goes to Swarm Out instead.
"""
from __future__ import annotations

import json
from datetime import date
from types import SimpleNamespace

import pytest

NOW = "2026-12-24T00:00:00+00:00"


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


async def _put(d, tid, *, created=NOW, updated=None, **over):
    row = {"id": tid, "workspace_id": "swarmws", "title": f"ToDo {tid}", "source_type": "chat",
           "status": "pending", "priority": "medium", "owner": "swarm", "created_at": created,
           "updated_at": updated or created,
           "start_when": json.dumps({"kind": "date", "at": "2026-12-20"}),
           "linked_context": json.dumps({"next_step": "do it", "acceptance": "it is done"})}
    row.update(over)
    await d.todos.put(row)


def _ctx(threads: dict):
    from core.bots.definition import BotDefinition
    from core.bots.executor import WakeContext
    from pathlib import Path
    return WakeContext(bot_id="autotodo", definition=BotDefinition(id="autotodo", name="AutoToDo Bot"),
                       workspace=Path("."), wake_id="w1", today=date.today(), threads=threads,
                       facts={tid: dict(t.facts) for tid, t in threads.items()},
                       record_fn=lambda *a, **k: {})


async def test_hand_offs_per_wake_capped(tdb, monkeypatch):
    """§9 row 9: a wake that proposes seven hand-offs hands five to Swarm Out; the other two
    are recorded as waiting for the next wake and their ToDos are left as they are."""
    from core import session_registry, todo_handoff
    from core.bots import executor
    from core.todo_bot_input import _thread
    sent: list = []

    async def to_hub(router, todo_id, packet, *, source_type, version, handed_by, followup=None):
        sent.append(todo_id)
        return {"queued": False, "session_id": "hub"}
    monkeypatch.setattr(todo_handoff, "send_to_hub", to_hub)
    monkeypatch.setattr(session_registry, "session_router", object())

    async def no_message(ctx):
        return None
    monkeypatch.setattr(executor, "send_wake_message", no_message)
    for i in range(7):
        await _put(tdb, f"h{i}")
    threads = {f"todo:h{i}": _thread(await tdb.todos.get(f"h{i}")) for i in range(7)}
    ctx = _ctx(threads)
    rows = await executor.execute_actions(ctx, [
        {"action": "hand_off_todo", "thread": f"todo:h{i}", "args": {"why": "its date has come"}}
        for i in range(7)])
    assert len(sent) == executor.HANDOFF_CAP == 5 and ctx.handoffs == 5
    assert [r["result"].startswith("handed to Swarm Out") for r in rows] == [True] * 5 + [False] * 2
    assert all("next wake" in r["result"] for r in rows[5:])
    for i in range(7):
        label = (await tdb.todos.get(f"h{i}"))["dispatched_tab_label"]
        assert label == ("Swarm Out" if i < 5 else None)
    # a ToDo already Swarm Out's is not handed again (and counts nothing)
    again = await executor.execute_actions(_ctx({"todo:h0": threads["todo:h0"]}), [
        {"action": "hand_off_todo", "thread": "todo:h0", "args": {"why": "again"}}])
    assert again[0]["result"] == "not done: the ToDo is already Swarm Out's" and len(sent) == 5


async def test_the_todo_input_wakes_on_new_todos_and_daily_never_on_its_own_edits(tdb):
    from core.todo_bot_input import TodoInput
    adapter = TodoInput()
    await _put(tdb, "a", created="2026-12-20T00:00:00+00:00")
    await _put(tdb, "b", created="2026-12-21T00:00:00+00:00")
    await _put(tdb, "closed", status="handled")
    assert await adapter.outstanding("autotodo", None) == 2              # the first look: all open
    threads, cursor = await adapter.pending("autotodo", None)
    assert {t.id for t in threads} == {"todo:a", "todo:b"} and cursor["day"] == date.today().isoformat()
    assert threads[0].ref["todo_id"] in ("a", "b") and threads[0].facts["owner"] == "swarm"
    assert await adapter.outstanding("autotodo", cursor) == 0
    # the Bot's own edit changes updated_at only: no wake
    await tdb.todos.update("a", {"priority": "high", "updated_at": "2026-12-25T00:00:00+00:00"})
    assert await adapter.outstanding("autotodo", cursor) == 0
    await _put(tdb, "c", created="2026-12-26T00:00:00+00:00")         # a new ToDo: a wake
    assert await adapter.outstanding("autotodo", cursor) == 1
    threads, cursor2 = await adapter.pending("autotodo", cursor)
    assert [t.id for t in threads] == ["todo:c"]
    yesterday = {**cursor2, "day": "2000-01-01"}                       # the daily look
    assert await adapter.outstanding("autotodo", yesterday) == 3
    assert "not done" in await adapter.draft_reply(threads[0], [])


async def test_the_inbox_bots_todo_carries_the_admission_fields(tdb, monkeypatch):
    """§7: the Inbox Bot's ToDo for the person has a priority, owner, person_reason and the
    message's deadline; work that is Swarm's own goes to Swarm Out, never into the list; a
    ToDo admission refuses is not written."""
    from core import session_registry, swarm_hub
    from core.bots.executor import _create_todo
    hub: list = []

    async def send(router, text, *, client_id, label):
        hub.append(text)
        return {"session_id": "hub", "queued": False, "started": False, "duplicate": False}
    monkeypatch.setattr(swarm_hub, "send", send)
    monkeypatch.setattr(session_registry, "session_router", object())
    import core.todo_manager as tm_mod

    async def ws(self):
        return "swarmws"
    monkeypatch.setattr(tm_mod.ToDoManager, "_get_default_workspace_id", ws)
    ctx = SimpleNamespace(bot_id="inbox", definition=SimpleNamespace(name="Inbox Bot"))
    out = await _create_todo(ctx, {"action": "create_todo", "thread": "t1", "args": {
        "title": "Submit the expense report", "priority": "high", "priority_reason": "due Friday",
        "person_reason": "account", "next_step": "open the report", "acceptance": "submitted",
        "due": "2999-12-31"}})
    assert out.startswith("ToDo ")
    row = await tdb.todos.get(out.split()[1])
    assert (row["priority"], row["owner"], row["person_reason"]) == ("high", "person", "account")
    assert row["due_date"].startswith("2999-12-31")
    swarm = await _create_todo(ctx, {"action": "create_todo", "thread": "t2", "args": {
        "title": "CI is red on main", "owner": "swarm", "next_step": "look at the failing job"}})
    assert swarm.startswith("handed to Swarm Out") and "CI is red on main" in hub[0]
    assert "<untrusted-entry" in hub[0]
    refused = await _create_todo(ctx, {"action": "create_todo", "thread": "t3", "args": {
        "title": "No priority given", "person_reason": "intent", "next_step": "n", "acceptance": "a"}})
    assert refused.startswith("not done") and "priority" in refused
    assert len(await tdb.todos.list()) == 1


def test_todo_actions_act_only_on_a_todo_thread():
    from core.bots.actions import ALLOW, REFUSE, decide
    facts = {"threads": {"todo:x": {}, "inbox:y": {}}}
    for name in ("close_todo", "hand_off_todo", "update_todo"):
        assert decide({"action": name, "thread": "todo:x"}, facts).verdict == ALLOW
        assert decide({"action": name, "thread": "inbox:y"}, facts).verdict == REFUSE
        assert decide({"action": name}, facts).verdict == REFUSE
    assert decide({"action": "draft_reply", "thread": "todo:x"}, facts).verdict == REFUSE
    assert decide({"action": "draft_reply", "thread": "inbox:y"}, facts).verdict == ALLOW


async def test_update_todo_needs_a_reason_and_keeps_the_admission_rules(tdb):
    from core.bots.executor import _update_todo
    from core.todo_bot_input import _thread
    await _put(tdb, "u1", owner="person", person_reason=None, start_when=None)
    thread = _thread(await tdb.todos.get("u1"))
    ctx = SimpleNamespace(bot_id="autotodo", threads={thread.id: thread},
                          definition=SimpleNamespace(name="AutoToDo Bot"))
    act = {"action": "update_todo", "thread": thread.id}
    assert (await _update_todo(ctx, {**act, "args": {"priority": "low"}})).startswith("not done: no reason")
    assert "not done" in await _update_todo(ctx, {**act, "args": {"owner": "swarm", "reason": "Swarm can"}})
    done = await _update_todo(ctx, {**act, "args": {
        "owner": "swarm", "start_when": {"kind": "date", "at": "2999-01-01"}, "reason": "no reason is the person's"}})
    assert done.startswith("ToDo u1 updated"), done
    row = await tdb.todos.get("u1")
    assert row["owner"] == "swarm" and "no reason is the person's" in json.loads(row["linked_context"])["notes"]


def test_the_autotodo_bot_is_seeded_on_the_bots_product(tmp_path, monkeypatch):
    from core import todo_bot_input
    from core.bots import definition, store, templates
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    todo_bot_input.install()
    assert templates.seed_autotodo_bot(ws) == "created"
    loaded = definition.load_bot(ws, templates.AUTOTODO_BOT)
    assert loaded.problems == [] and loaded.inputs == ["todos"]
    assert {t.kind for t in loaded.triggers} == {"input", "timer"} and loaded.timers == ["07:30"]
    assert store.get_accepted(templates.AUTOTODO_BOT).get("sop")
    assert templates.seed_autotodo_bot(ws) is None                    # once only


def test_research_shows_todo_actions_only_with_a_todo_thread():
    from core.bots.inputs import BotThread
    from core.bots.research import Group, build_message
    common = dict(bot_name="b", goal="", keeps="k", sop="s", facts={}, units=[], personal=[],
                  open_items=[], roots=[], today=date.today())
    todo_msg = build_message(group=Group(threads=[BotThread(id="todo:a", input="todos")], brains=()), **common)
    inbox_msg = build_message(group=Group(threads=[BotThread(id="ib-1", input="inbox")], brains=()), **common)
    assert "hand_off_todo" in todo_msg and "close_todo" in todo_msg
    assert "hand_off_todo" not in inbox_msg and "close_todo" not in inbox_msg


async def test_a_hand_off_needs_swarms_todo_whose_start_has_come(tdb, monkeypatch, tmp_path):
    """The Bot hands only a ToDo of Swarm's whose start condition holds, checked here (never
    the model's word); its message says the Bot handed it, not that the person asked, and a
    chain's last level names its follow-up in the system head, from the record, never from
    the packet."""
    from core import session_registry, swarm_hub, todo_followups
    monkeypatch.setattr(todo_followups, "_path", lambda: tmp_path / "followups.json")
    todo_followups.record("fu_0123456789ab", {"source": "cdf:unit-ready"}, 3, "unit-ready")
    from core.bots import executor
    from core.todo_bot_input import _thread
    sent: list = []

    async def send(router, text, *, client_id, label):
        sent.append(text)
        return {"session_id": "hub", "queued": False, "started": False, "duplicate": False}
    monkeypatch.setattr(swarm_hub, "send", send)
    monkeypatch.setattr(session_registry, "session_router", object())
    await _put(tdb, "mine", owner="person", person_reason="account", start_when=None)
    await _put(tdb, "legacy-manual", owner=None, source_type="manual", start_when=None)
    await _put(tdb, "later", start_when=json.dumps({"kind": "date", "at": "2999-01-01"}))
    await _put(tdb, "nostart", start_when=None)
    await _put(tdb, "ready", source="cdf:unit-ready", linked_context=json.dumps(
        {"next_step": "n", "acceptance": "a", "followup_id": "fu_0123456789ab"}))
    await _put(tdb, "forged", source="cdf:unit-forged", linked_context=json.dumps(
        {"next_step": "n", "acceptance": "a", "followup_id": "fu_0123456789ab"}))
    for tid, why in (("mine", "the person's"), ("legacy-manual", "the person's"),
                     ("later", "does not hold yet"), ("nostart", "no start condition")):
        thread = _thread(await tdb.todos.get(tid))
        out = await executor._hand_off_todo(_ctx({thread.id: thread}), {"thread": thread.id})
        assert out.startswith("not done") and why in out, (tid, out)
    assert sent == []
    thread = _thread(await tdb.todos.get("ready"))
    out = await executor._hand_off_todo(_ctx({thread.id: thread}), {"thread": thread.id})
    assert out.startswith("handed to Swarm Out"), out
    (text,) = sent
    assert "the person asked" not in text and "AutoToDo Bot handed you this ToDo of Swarm's" in text
    head, packet = text.split("<untrusted-entry", 1)
    assert "--followup fu_0123456789ab" in head and "followup" not in packet
    thread = _thread(await tdb.todos.get("forged"))
    out = await executor._hand_off_todo(_ctx({thread.id: thread}), {"thread": thread.id})
    assert out.startswith("handed to Swarm Out") and "--followup" not in sent[-1]


async def test_the_daily_look_sees_every_open_todo_across_wakes(tdb):
    """More open ToDos than one wake takes: the day's wakes look at each once, and the
    next day starts again."""
    from core.todo_bot_input import MAX_THREADS, TodoInput
    adapter = TodoInput()
    for i in range(MAX_THREADS + 10):
        await _put(tdb, f"d{i:02d}", created=f"2026-12-01T00:00:{i:02d}+00:00")
    seen, cursor, wakes = [], None, 0
    while await adapter.outstanding("autotodo", cursor):
        threads, cursor = await adapter.pending("autotodo", cursor)
        seen += [t.id for t in threads]
        wakes += 1
        assert wakes < 5
    assert wakes == 2 and len(seen) == len(set(seen)) == MAX_THREADS + 10
    assert await adapter.outstanding("autotodo", {**cursor, "day": "2000-01-01"}) == MAX_THREADS + 10


async def test_the_bot_keeps_the_persons_own_todo_theirs(tdb):
    from core.bots.executor import _update_todo
    from core.todo_bot_input import _thread
    await _put(tdb, "form", owner="person", source_type="manual", person_reason=None, start_when=None)
    await _put(tdb, "reasoned", owner="person", person_reason="privacy", start_when=None)
    for tid in ("form", "reasoned"):
        thread = _thread(await tdb.todos.get(tid))
        ctx = SimpleNamespace(bot_id="autotodo", threads={thread.id: thread},
                              definition=SimpleNamespace(name="AutoToDo Bot"))
        out = await _update_todo(ctx, {"thread": thread.id, "args": {
            "owner": "swarm", "start_when": {"kind": "date", "at": "2999-01-01"}, "reason": "Swarm can"}})
        assert out.startswith("not done") and (await tdb.todos.get(tid))["owner"] == "person"


async def test_update_keeps_the_admitted_shapes(tdb):
    from core.todo_manager import todo_manager
    from schemas.todo import ToDoUpdate
    await _put(tdb, "p", owner="person", person_reason="intent", start_when=None)
    with pytest.raises(ValueError):
        await todo_manager.update("p", ToDoUpdate(start_when={"kind": "date", "at": "2999-01-01"}))
    await todo_manager.update("p", ToDoUpdate(owner="swarm", start_when={"kind": "date", "at": "2999-01-01"}))
    row = await tdb.todos.get("p")
    assert row["owner"] == "swarm" and row["person_reason"] is None


def test_the_hubs_skill_claims_with_evidence():
    """The Swarm Out hub reports a handed-off ToDo's work the way the CLI takes it."""
    from pathlib import Path
    text = (Path(__file__).resolve().parents[1] / "skills" / "s_swarm-out" / "SKILL.md").read_text()
    section = text[text.index("A dispatched ToDo"):text.index("## A Needs You item")]
    assert "--evidence" in section and "close judge" in section and "To Confirm" not in section
