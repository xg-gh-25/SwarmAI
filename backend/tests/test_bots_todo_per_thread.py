"""A Bot keeps one open ToDo per thread (core/bots/executor._create_todo).

The same work is named by the Bot's id and the thread's id, never by the title: the
model words the title anew on every wake, so a title match never finds the ToDo it made
on the wake before. Seen: one Inbox Bot made 14 open ToDos for one Slack thread in four
days, each titled differently.
"""
from types import SimpleNamespace

from database import db
from schemas.todo import ToDoStatus, ToDoUpdate, Priority
from tests.helpers import ensure_default_workspace


def _ctx(bot_id="inbox-bot", name="Inbox Bot"):
    return SimpleNamespace(bot_id=bot_id, definition=SimpleNamespace(name=name))


#: what a Bot gives every ToDo it makes for the person (core/todo_admission)
ADMITTED = {"priority": "medium", "priority_reason": "the thread waits on the person",
            "person_reason": "intent", "next_step": "read the thread", "acceptance": "the person answered"}


def _action(title, thread="ib-37c02a7ae21d4371", **args):
    return {"action": "create_todo", "thread": thread, "args": {**ADMITTED, "title": title, **ADMITTED, **args}}


async def _todos():
    return await db.todos.list()


def _open(rows):
    return [r for r in rows if r["status"] in ("pending", "overdue", "in_discussion")]


def _id(result: str) -> str:
    return result.split()[1]


async def test_same_bot_same_thread_keeps_one_open_todo_with_the_new_title():
    from core.bots.executor import _create_todo
    await ensure_default_workspace()
    first = await _create_todo(_ctx(), _action("Review the pending CRUX code-review requests (19)"))
    before = (await _todos())[0]
    second = await _create_todo(_ctx(), _action("Go through the 17 CRUX notifications in Slack"))
    rows = _open(await _todos())
    assert len(rows) == 1
    assert rows[0]["id"] == _id(first) == _id(second)
    assert rows[0]["title"] == "Go through the 17 CRUX notifications in Slack"
    assert rows[0]["created_at"] == before["created_at"]
    assert "already open" in second


async def test_the_same_title_again_changes_nothing():
    from core.bots.executor import _create_todo
    await ensure_default_workspace()
    first = await _create_todo(_ctx(), _action("Review the CRUX requests"))
    again = await _create_todo(_ctx(), _action("Review the CRUX requests"))
    assert _id(first) == _id(again) and len(await _todos()) == 1


async def test_a_retitle_keeps_what_the_person_changed():
    from core.bots.executor import _create_todo
    from core.todo_manager import todo_manager
    await ensure_default_workspace()
    todo_id = _id(await _create_todo(_ctx(), _action("Review the CRUX requests")))
    await todo_manager.update(todo_id, ToDoUpdate(
        description="my notes", priority=Priority.HIGH, status=ToDoStatus.IN_DISCUSSION))
    await _create_todo(_ctx(), _action("Go through the CRUX notifications"))
    row = await db.todos.get(todo_id)
    assert (row["title"], row["description"], row["priority"], row["status"]) == (
        "Go through the CRUX notifications", "my notes", "high", "in_discussion")
    assert len(await _todos()) == 1


async def test_each_thread_and_each_bot_has_its_own_todo():
    from core.bots.executor import _create_todo
    await ensure_default_workspace()
    a = await _create_todo(_ctx(), _action("Review the CRUX requests", thread="t-a"))
    b = await _create_todo(_ctx(), _action("Answer Priya about the margin", thread="t-b"))
    c = await _create_todo(_ctx("other-bot", "Other"), _action("Look at the CRUX thread", thread="t-a"))
    assert len({_id(a), _id(b), _id(c)}) == 3 and len(_open(await _todos())) == 3


async def test_a_closed_todo_for_the_thread_does_not_stop_a_new_one():
    from core.bots.executor import _create_todo
    from core.todo_manager import todo_manager
    await ensure_default_workspace()
    for final in (ToDoStatus.HANDLED, ToDoStatus.CANCELLED):
        old = _id(await _create_todo(_ctx(), _action(f"Review the CRUX requests {final.value}")))
        await todo_manager.update(old, ToDoUpdate(status=final))
        new = _id(await _create_todo(_ctx(), _action("Go through the CRUX notifications")))
        assert new != old
        assert (await db.todos.get(old))["status"] == final.value
        await todo_manager.update(new, ToDoUpdate(status=final))
    assert len(await _todos()) == 4


async def test_without_a_thread_the_title_decides_as_before():
    from core.bots.executor import _create_todo
    await ensure_default_workspace()
    a = await _create_todo(_ctx(), _action("Review the CRUX requests", thread=None))
    b = await _create_todo(_ctx(), _action("Go through the CRUX notifications", thread=""))
    same = await _create_todo(_ctx(), _action("Review the CRUX requests", thread=None))
    assert _id(a) != _id(b) and _id(same) == _id(a)
    assert len(_open(await _todos())) == 2


async def test_the_lookup_matches_every_key_and_skips_text_that_is_not_json():
    await ensure_default_workspace()
    base = {"workspace_id": "swarmws", "source_type": "ai_detected", "priority": "medium",
            "created_at": "2026-12-20T00:00:00+00:00", "updated_at": "2026-12-20T00:00:00+00:00"}
    await db.todos.put({**base, "id": "a", "title": "a", "status": "pending",
                        "linked_context": '{"type": "bot", "bot": "b1", "thread": "t1"}'})
    await db.todos.put({**base, "id": "b", "title": "b", "status": "pending",
                        "linked_context": "not json {"})
    await db.todos.put({**base, "id": "c", "title": "c", "status": "pending",
                        "linked_context": '{"type": "bot", "bot": "b2", "thread": "t1"}'})
    await db.todos.put({**base, "id": "d", "title": "d", "status": "handled",
                        "linked_context": '{"type": "bot", "bot": "b1", "thread": "t1"}'})
    found = await db.todos.list_by_linked_context(
        {"type": "bot", "bot": "b1", "thread": "t1"}, status_in=("pending", "overdue"))
    assert [r["id"] for r in found] == ["a"]
    assert await db.todos.list_by_linked_context({}, status_in=("pending",)) == []


async def test_a_todo_in_review_does_not_take_new_work():
    """A ToDo waiting for the person's Confirm is closed when they confirm: new work on
    the thread gets a ToDo of its own."""
    from core.bots.executor import _create_todo
    from core.todo_manager import todo_manager
    await ensure_default_workspace()
    old = _id(await _create_todo(_ctx(), _action("Review the CRUX requests")))
    assert await todo_manager.to_review(old, "done, I think", source="test")
    result = await _create_todo(_ctx(), _action("Go through the new CRUX notifications"))
    assert result.startswith("ToDo ") and "already open" not in result
    new = _id(result)
    assert new != old
    assert (await db.todos.get(new))["status"] == "pending"
    assert (await db.todos.get(old))["title"] == "Review the CRUX requests"


async def test_a_title_the_person_changed_stays_theirs():
    from core.bots.executor import _create_todo
    from core.todo_manager import todo_manager
    await ensure_default_workspace()
    todo_id = _id(await _create_todo(_ctx(), _action("Review the CRUX requests")))
    await todo_manager.update(todo_id, ToDoUpdate(title="CRUX: my own wording"))
    result = await _create_todo(_ctx(), _action("Go through the CRUX notifications"))
    assert _id(result) == todo_id and "person's title kept" in result
    assert (await db.todos.get(todo_id))["title"] == "CRUX: my own wording"
    assert len(await _todos()) == 1


async def test_a_todo_made_before_bot_title_is_still_retitled():
    """The open ToDos made before this fix carry no ``bot_title``: their title is the
    Bot's, so the next wake retitles the oldest instead of adding one more."""
    from core.bots.executor import _create_todo
    await ensure_default_workspace()
    await db.todos.put({
        "id": "legacy", "workspace_id": "swarmws", "title": "Review the 19 CRUX notifications",
        "source": "Bot Inbox Bot", "source_type": "ai_detected", "status": "pending",
        "priority": "medium", "created_at": "2026-12-17T00:00:00+00:00",
        "updated_at": "2026-12-17T00:00:00+00:00",
        "linked_context": '{"type": "bot", "bot": "inbox-bot", "thread": "ib-37c02a7ae21d4371"}'})
    result = await _create_todo(_ctx(), _action("Go through the 17 CRUX notifications"))
    assert _id(result) == "legacy" and "retitled" in result
    assert (await db.todos.get("legacy"))["title"] == "Go through the 17 CRUX notifications"
    assert len(await _todos()) == 1


async def test_a_title_the_gate_redacts_counts_as_unchanged():
    from core.bots.executor import _create_todo
    await ensure_default_workspace()
    key = "AKIA" + "IOSFODNN7EXAMPLE"   # built from parts: no key literal in the source
    title = f"Rotate key {key} in the CRUX config"
    first = _id(await _create_todo(_ctx(), _action(title)))
    before = await db.todos.get(first)
    again = await _create_todo(_ctx(), _action(title))
    assert again == f"ToDo {first} (already open)"
    assert (await db.todos.get(first))["updated_at"] == before["updated_at"]


async def test_a_close_made_between_the_lookup_and_the_retitle_wins(monkeypatch):
    """The person closes the ToDo after the Bot read it: the retitle is not written on
    the closed ToDo, and the new work gets an open ToDo of its own."""
    from core.bots.executor import _create_todo
    from core.todo_manager import todo_manager
    await ensure_default_workspace()
    old = _id(await _create_todo(_ctx(), _action("Review the CRUX requests")))
    real = db.todos.list_by_linked_context
    calls = []

    async def lookup_then_person_closes(*args, **kwargs):
        rows = await real(*args, **kwargs)
        calls.append(len(rows))
        if len(calls) == 1:
            await todo_manager.update(old, ToDoUpdate(status=ToDoStatus.HANDLED))
        return rows
    monkeypatch.setattr(db.todos, "list_by_linked_context", lookup_then_person_closes)
    new = _id(await _create_todo(_ctx(), _action("Go through the CRUX notifications")))
    row = await db.todos.get(old)
    assert (row["status"], row["title"]) == ("handled", "Review the CRUX requests")
    assert new != old and calls == [1, 0]
    assert (await db.todos.get(new))["status"] == "pending"


async def test_the_same_title_on_another_thread_or_after_review_is_new_work():
    """With a thread, the title never names the work: the title dedup of create does not
    hand back another thread's ToDo, nor one waiting for the person's Confirm."""
    from core.bots.executor import _create_todo
    from core.todo_manager import todo_manager
    await ensure_default_workspace()
    a = _id(await _create_todo(_ctx(), _action("Reply to Priya", thread="t-a")))
    b = _id(await _create_todo(_ctx(), _action("Reply to Priya", thread="t-b")))
    assert a != b
    assert json_thread(await db.todos.get(b)) == "t-b"
    assert await todo_manager.to_review(a, "replied", source="test")
    again = _id(await _create_todo(_ctx(), _action("Reply to Priya", thread="t-a")))
    assert again not in (a, b) and (await db.todos.get(again))["status"] == "pending"


def json_thread(row):
    import json
    return json.loads(row["linked_context"])["thread"]


async def test_a_todo_that_keeps_changing_is_left_as_it_is(monkeypatch):
    """Both conditional writes lose (the row changed after each read): nothing is
    written and no second ToDo is made."""
    from core.bots.executor import _create_todo
    from core.todo_manager import todo_manager
    await ensure_default_workspace()
    old = _id(await _create_todo(_ctx(), _action("Review the CRUX requests")))
    real = db.todos.list_by_linked_context
    edits = []

    async def lookup_then_person_edits(*args, **kwargs):
        rows = await real(*args, **kwargs)
        edits.append(1)
        await todo_manager.update(old, ToDoUpdate(description=f"note {len(edits)}"))
        return rows
    monkeypatch.setattr(db.todos, "list_by_linked_context", lookup_then_person_edits)
    result = await _create_todo(_ctx(), _action("Go through the CRUX notifications"))
    assert result.startswith("not done") and len(edits) == 2
    assert (await db.todos.get(old))["title"] == "Review the CRUX requests"
    assert len(await _todos()) == 1


async def test_about_names_the_object_across_threads_and_expires_lapses():
    """A reminder about the same object arrives on a new thread each time (a mail per day):
    ``about`` makes it the object's one open ToDo, whatever the thread or the title; an
    ``expires`` date gives the ToDo a date condition that lapses it."""
    from core.bots.executor import _create_todo
    await ensure_default_workspace()
    a = {"action": "create_todo", "thread": "mail-1",
         "args": {**ADMITTED, "title": "Review waiting: change 12", "about": "https://code.example.test/r/12/",
                  "expires": "2999-12-20"}}
    b = {"action": "create_todo", "thread": "mail-2",
         "args": {**ADMITTED, "title": "Reminder (2nd): please review", "about": "HTTPS://code.example.test/r/12"}}
    first = await _create_todo(_ctx(), a)
    second = await _create_todo(_ctx(), b)
    rows = _open(await _todos())
    assert len(rows) == 1 and _id(first) == _id(second)
    assert "already open for the same object" in second
    assert rows[0]["source_ref"] == "https://code.example.test/r/12"
    assert rows[0]["done_when"] == {"kind": "date", "at": "2999-12-20", "then": "expire"}
    other = await _create_todo(_ctx(), {"action": "create_todo", "thread": "mail-3",
                                        "args": {**ADMITTED, "title": "Review waiting: change 13",
                                                 "about": "https://code.example.test/r/13"}})
    assert _id(other) != _id(first)
    # an expiry already past (a hostile or stale message) gives no condition
    past = await _create_todo(_ctx(), {"action": "create_todo", "thread": "mail-4",
                                       "args": {**ADMITTED, "title": "Old notice", "about": "ticket:77",
                                                "expires": "2020-01-01"}})
    row = next(r for r in await _todos() if r["id"] == _id(past))
    assert row["done_when"] is None
