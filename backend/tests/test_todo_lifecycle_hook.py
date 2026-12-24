"""Tests for TodoLifecycleHook — what a session bound to a ToDo does to it when it ends.

Verifies (design docs/design/2026-12-24-todo-admission-and-close-judge.md §7, §9 row 7;
docs/design/2026-10-25-landings-consumers.md D3: the session's own records, never a git
time window):
- the bound ToDo's ``in_discussion`` returns to ``pending`` when the session ends, by one
  conditional write, and nothing else moves (no unbound ToDo is ever put in_discussion);
- a recorded outcome (landings, written files) is a claim for the close judge with that
  evidence; the hook itself never closes, reviews or sets handled;
- no record, a deleted session or an error: no claim, nothing raised;
- the note's counts ("N recorded files", "at least" when a part is capped or unreadable).
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest

from hooks.todo_lifecycle_hook import TodoLifecycleHook, _note, evidence_of
from core.session_hooks import HookContext


def _make_context(session_id: str = "test-session-1", message_count: int = 5) -> HookContext:
    return HookContext(
        session_id=session_id, agent_id="default", message_count=message_count,
        session_start_time=(datetime.now() - timedelta(hours=1)).isoformat(),
        session_title="Test session")


def _session(todo_id=None):
    meta = json.dumps({"todo_id": todo_id}) if todo_id else "{}"
    return {"id": "test-session-1", "metadata": meta, "created_at": "2026-10-25T10:00:00"}


def _row(path, root="/r/proj", **kw):
    return {"path": path, "absolutePath": f"{root}/{path}", "gitRoot": root, **kw}


def _landing(*paths, root="/r/proj", subjects=("fix: one",)):
    return {"repo": "proj", "gitRoot": root, "dest": "main", "branch": "session/k-x",
            "count": len(subjects),
            "subjects": [{"sha": f"abc123{i}", "subject": s} for i, s in enumerate(subjects)],
            "files": [_row(p, root) for p in paths]}


def _records(cards=(), outputs=(), landings=(), *, working="/r/proj", cards_partial=False,
             outputs_partial=False, landings_partial=False):
    """Patch the hook's three record readers (each runs on its own pool)."""
    import hooks.todo_lifecycle_hook as mod
    return [
        patch.object(mod, "_card_part", lambda sid, db_path: {
            "rows": list(cards), "working": working, "partial": cards_partial}),
        patch.object(mod, "_output_part", lambda sid: {
            "rows": list(outputs), "partial": outputs_partial}),
        patch.object(mod, "_landing_part", lambda sid: {
            "landings": list(landings), "partial": landings_partial}),
    ]


async def _run(ctx, session, *records):
    from contextlib import ExitStack
    with ExitStack() as st:
        for r in records:
            st.enter_context(r)
        mock_db = st.enter_context(patch("hooks.todo_lifecycle_hook.db"))
        claim = st.enter_context(patch("core.todo_close_judge.claim", new=AsyncMock(
            return_value={"judging": True})))
        run = st.enter_context(patch("subprocess.run", side_effect=AssertionError("no git")))
        mock_db.sessions.get = AsyncMock(return_value=session)
        mock_db.todos.update_if = AsyncMock(return_value=True)
        await TodoLifecycleHook().execute(ctx)
        assert not run.called
        return mock_db, claim


@pytest.mark.asyncio
async def test_a_recorded_outcome_is_a_claim_for_the_close_judge_never_a_close():
    land = _landing("a.py", subjects=("fix: the thing", "feat: more"))
    db_, claim = await _run(_make_context(), _session("todo-abc"),
                            *_records(cards=[_row("a.py")], landings=[land],
                                      outputs=[{"path": "Knowledge/n.md",
                                                "absolutePath": "/ws/Knowledge/n.md"}]))
    (args, kw), = [(c.args, c.kwargs) for c in claim.call_args_list]
    assert args[0] == "todo-abc" and kw["claimant"] == "hook_explicit"
    assert args[1] == ["commit:abc1230@/r/proj", "commit:abc1231@/r/proj", "file:/ws/Knowledge/n.md"]
    # the only write the hook makes itself is the release of in_discussion
    for call in db_.todos.update_if.call_args_list:
        assert call.args[1] == {"status": "pending"}


@pytest.mark.asyncio
async def test_no_record_releases_and_claims_nothing():
    db_, claim = await _run(_make_context(), _session("todo-xyz"), *_records())
    claim.assert_not_called()
    args, kw = db_.todos.update_if.call_args
    assert args == ("todo-xyz", {"status": "pending"})
    assert kw == {"status_in": ("in_discussion",), "review_state_null": True}


@pytest.mark.asyncio
async def test_a_card_row_alone_is_no_evidence():
    """A file the turn cards name is shown in the note but is no evidence the judge can
    resolve (no commit, no file written): nothing is claimed."""
    _db, claim = await _run(_make_context(), _session("todo-abc"), *_records(cards=[_row("a.py")]))
    claim.assert_not_called()


@pytest.mark.asyncio
async def test_a_deleted_session_changes_no_todo():
    import dataclasses
    ctx = dataclasses.replace(_make_context(), deleting=True)
    db_, claim = await _run(ctx, _session("todo-abc"), *_records(landings=[_landing("a.py")]))
    db_.sessions.get.assert_not_called()
    db_.todos.update_if.assert_not_called()
    claim.assert_not_called()


@pytest.mark.asyncio
async def test_an_unbound_session_moves_no_todo():
    """No implicit file matching: a session with no bound ToDo never puts one in_discussion."""
    db_, claim = await _run(_make_context(), _session(), *_records(landings=[_landing("a.py")]))
    db_.todos.update_if.assert_not_called()
    claim.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("metadata", ["{}", {}, None, "", "not json", '{"task_repos": []}', {"todo_id": None}])
async def test_a_session_with_no_bound_todo_computes_no_outcome(metadata):
    """Its outcome (turn cards, outputs, landings: seconds of git) has no reader."""
    import hooks.todo_lifecycle_hook as mod
    read = AsyncMock(return_value={"entries": set(), "landings": [], "partial": False})
    with patch.object(mod, "_outcome", new=read):
        await _run(_make_context(), {**_session(), "metadata": metadata})
        read.assert_not_called()
        await _run(_make_context(), _session("todo-abc"))      # bound: it is read
        read.assert_awaited_once()


@pytest.mark.asyncio
async def test_a_refused_claim_is_logged_not_raised():
    from core import todo_close_judge
    from contextlib import ExitStack
    with ExitStack() as st:
        for r in _records(landings=[_landing("a.py")]):
            st.enter_context(r)
        mock_db = st.enter_context(patch("hooks.todo_lifecycle_hook.db"))
        st.enter_context(patch("core.todo_close_judge.claim", new=AsyncMock(
            side_effect=todo_close_judge.ClaimRefused("closed"))))
        mock_db.sessions.get = AsyncMock(return_value=_session("t"))
        mock_db.todos.update_if = AsyncMock(return_value=False)
        await TodoLifecycleHook().execute(_make_context())          # never raises


@pytest.mark.asyncio
async def test_hook_error_isolation():
    with patch("hooks.todo_lifecycle_hook.db") as mock_db:
        mock_db.sessions.get = AsyncMock(side_effect=RuntimeError("DB down"))
        await TodoLifecycleHook().execute(_make_context())       # never raises


def test_note_counts_files_once_and_says_at_least_when_partial():
    out = {"entries": {("repo", "/r", "a.py"), ("file", "/ws/n.md")},
           "landings": [_landing("a.py", subjects=("fix: the thing",))], "partial": False}
    text = _note(out)
    assert "2 recorded files" in text and "at least" not in text
    assert "session/k-x → main" in text and "fix: the thing" in text
    assert "at least 2 recorded files" in _note({**out, "partial": True})


def test_evidence_is_capped_and_unique():
    out = {"entries": {("file", f"/ws/f{i}.md") for i in range(20)},
           "landings": [_landing(subjects=("a",)), _landing(subjects=("a",))], "partial": False}
    ev = evidence_of(out)
    assert len(ev) == 10 and ev[0] == "commit:abc1230@/r/proj" and len(set(ev)) == len(ev)


@pytest.mark.asyncio
async def test_bound_session_end_returns_in_discussion_to_pending(tmp_path, monkeypatch):
    """§9 row 7, on a real table: the bound ToDo in_discussion is pending once its session
    ended; one in review, a closed one and an unbound one are left as they are."""
    from database.sqlite import SQLiteDatabase
    import hooks.todo_lifecycle_hook as mod
    d = SQLiteDatabase(db_path=str(tmp_path / "t.db"))
    await d.initialize()
    now = "2026-10-25T00:00:00"
    base = {"workspace_id": "swarmws", "title": "t", "source_type": "chat", "priority": "low",
            "created_at": now, "updated_at": now, "linked_context": "{}"}
    for tid, status, review in (("bound", "in_discussion", None), ("review", "in_discussion", "completed"),
                                ("closed", "handled", None), ("other", "in_discussion", None)):
        await d.todos.put({"id": tid, "status": status, "review_state": review, **base})
    monkeypatch.setattr(mod, "db", d)
    empty = {"entries": set(), "landings": [], "partial": False}
    for tid in ("bound", "review", "closed"):
        await TodoLifecycleHook()._handle_explicit_binding(tid, empty)
    assert (await d.todos.get("bound"))["status"] == "pending"
    assert (await d.todos.get("review"))["status"] == "in_discussion"
    assert (await d.todos.get("closed"))["status"] == "handled"
    assert (await d.todos.get("other"))["status"] == "in_discussion"


@pytest.mark.asyncio
async def test_update_if_is_one_conditional_write(tmp_path):
    from database.sqlite import SQLiteDatabase
    d = SQLiteDatabase(db_path=str(tmp_path / "t.db"))
    await d.initialize()
    now = "2026-10-25T00:00:00"
    base = {"workspace_id": "swarmws", "title": "t", "source_type": "manual", "priority": "none",
            "created_at": now, "updated_at": now}
    for tid, status, review in (("a", "pending", None), ("b", "handled", None),
                                ("c", "pending", "completed")):
        await d.todos.put({"id": tid, "status": status, "review_state": review, **base})
    act = ("pending", "overdue", "in_discussion")
    upd = {"review_state": "completed", "completed_at": now}
    assert await d.todos.update_if("a", dict(upd), status_in=act, review_state_null=True) is True
    assert await d.todos.update_if("b", dict(upd), status_in=act, review_state_null=True) is False
    assert await d.todos.update_if("c", {"status": "in_discussion"}, status_in=act,
                                   review_state_null=True) is False
    assert (await d.todos.get("a"))["review_state"] == "completed"
    assert (await d.todos.get("b"))["review_state"] is None
    assert (await d.todos.get("c"))["status"] == "pending"
