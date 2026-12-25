"""Post-session hooks run once per message, not again at every restart.

A finished hook chain is recorded on its session with how far it covered it
(``db.record_hooks``); the startup scan queues only what a record does not cover. The
real database, scan and executor run here; only the hooks are stand-ins.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from core.lifecycle_manager import LifecycleManager
from core.session_hooks import BackgroundHookExecutor, HookContext, SessionLifecycleHookManager


class Hook:
    """Records the sessions it ran for; ``during`` runs inside it."""

    def __init__(self, name, log, *, wide=False, during=None):
        self.name, self._log, self._during = name, log, during
        if wide:
            self.workspace_wide = True

    async def execute(self, context):
        if self._during:
            await self._during(context)
        self._log.append((self.name, context.session_id))


@pytest.fixture()
def workspace(tmp_path, monkeypatch):
    monkeypatch.setattr("config.get_swarmws", lambda: tmp_path)
    monkeypatch.setattr("core.session_inputs.session_input_ids", lambda sid: ())
    monkeypatch.delenv("SWARM_APP_ROLE", raising=False)
    days = tmp_path / "Knowledge" / "DailyActivity"
    days.mkdir(parents=True)
    return days


def _executor(*hooks):
    manager = SessionLifecycleHookManager()
    for hook in hooks:
        manager.register(hook)
    return BackgroundHookExecutor(manager)


def _manager(executor, units=None):
    units = units or {}
    return LifecycleManager(SimpleNamespace(get_unit=units.get, list_units=lambda: list(units.values()),
                                            is_busy=lambda sid: False), executor)


async def _say(sid, *ids, **extra):
    from database import db
    for mid in ids:
        await db.messages.put({"id": f"{sid}-{mid}", "session_id": sid, "role": "user",
                               "content": [{"type": "text", "text": mid}], **extra})


async def _session(sid, *, age_h=1.0, used_h=None, messages=("a", "b"), metadata=None):
    from database import db
    at = (datetime.now() - timedelta(hours=age_h)).isoformat()
    used = (datetime.now() - timedelta(hours=age_h if used_h is None else used_h)).isoformat()
    await db.sessions.put({"id": sid, "agent_id": "default", "title": sid, "created_at": at,
                           "last_accessed": used, **({"metadata": metadata} if metadata is not None else {})})
    await _say(sid, *messages)


def _ctx(sid, **kw):
    return HookContext(session_id=sid, agent_id="default", message_count=2, session_start_time="",
                       session_title=sid, **kw)


async def _run(executor, *contexts):
    for ctx in contexts:
        executor.fire(ctx)
    await executor.drain(timeout=10)


async def _scan(units=None):
    """What the next startup would queue."""
    queued = []
    await _manager(SimpleNamespace(fire=queued.append), units)._scan_unprocessed_sessions()
    return sorted(ctx.session_id for ctx in queued)


def _summary(days, sid, *, days_ago):
    day = (datetime.now() - timedelta(days=days_ago)).date().isoformat()
    with (days / f"{day}.md").open("a", encoding="utf-8") as f:
        f.write(f"<!-- da:summary:{sid} -->\n## x\n<!-- /da -->\n")


# ── the restart scan ─────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_a_session_whose_hooks_ran_is_not_queued_though_they_wrote_no_summary(workspace):
    """The noise case: DailyActivity rightly wrote nothing, so no day file names it."""
    await _session("noise")
    assert await _scan() == ["noise"]                       # no hooks yet
    await _run(_executor(Hook("own", [])), _ctx("noise"))
    assert await _scan() == []


@pytest.mark.asyncio
async def test_a_message_after_the_record_queues_it_again_whatever_its_age(workspace):
    await _session("s", age_h=90)
    await _run(_executor(Hook("own", [])), _ctx("s"))
    assert await _scan() == []
    await _say("s", "c")
    assert await _scan() == ["s"]


@pytest.mark.asyncio
async def test_a_queued_message_not_sent_yet_does_not_count_until_it_is(workspace):
    from database import db
    await _session("s")
    await _run(_executor(Hook("own", [])), _ctx("s"))
    await _say("s", "later", sent=0, pending_seq=1)
    assert await _scan() == []
    await db.messages.update("s-later", {"sent": 1})
    assert await _scan() == ["s"]


@pytest.mark.asyncio
async def test_a_last_message_finished_after_the_chain_began_is_not_covered(workspace):
    """The turn was still writing it when the hooks read the session: same id, more text."""
    async def rest_of_the_turn(ctx):
        await _say("s", "b")                                # the same row, written again
    await _session("s")
    await _run(_executor(Hook("own", [], during=rest_of_the_turn)), _ctx("s"))
    assert await _scan() == ["s"]


@pytest.mark.asyncio
async def test_a_chain_cut_in_the_middle_is_queued_again(workspace):
    from database import db
    started = asyncio.Event()

    async def hang(ctx):
        started.set()
        await asyncio.sleep(3600)
    await _session("cut")
    ex = _executor(Hook("first", []), Hook("second", [], during=hang))
    ex.fire(_ctx("cut"))
    await asyncio.wait_for(started.wait(), 5)
    ex._worker_task.cancel()                                # the shutdown's cut (drain)
    await asyncio.wait([ex._worker_task], timeout=1)
    ex._worker_task.cancel()
    assert await db.hooks_covered() == {}
    assert await _scan() == ["cut"]


@pytest.mark.asyncio
async def test_a_failed_or_timed_out_hook_does_not_unfinish_the_chain(workspace):
    async def fail(ctx):
        raise RuntimeError("boom")

    async def slow(ctx):
        await asyncio.sleep(5)
    late = Hook("slow", [], during=slow)
    late.timeout_seconds = 0.05
    ran = []
    await _session("s")
    await _run(_executor(Hook("bad", [], during=fail), late, Hook("last", ran)), _ctx("s"))
    assert ran == [("last", "s")] and await _scan() == []


@pytest.mark.asyncio
async def test_a_session_without_a_record_follows_the_day_files_once(workspace):
    await _session("today", messages=("a", "b"))
    await _session("yesterday", age_h=20)
    await _session("neither", age_h=20)
    await _session("older", age_h=30)
    await _session("in-use", age_h=200, used_h=2)           # a long session, used today
    await _session("one-message", messages=("a",))
    _summary(workspace, "today", days_ago=0)
    _summary(workspace, "yesterday", days_ago=1)
    log = []
    ex = _executor(Hook("own", log))
    await _manager(ex)._scan_unprocessed_sessions()
    await ex.drain(timeout=10)
    assert sorted(s for _, s in log) == ["in-use", "neither"]
    assert await _scan() == []                              # once


@pytest.mark.asyncio
async def test_a_queued_session_is_not_lost_when_its_window_passes_before_its_turn(workspace):
    """Queued at 23 h of age, the backend stopped before its turn came and started again
    two days later: past the 24-hour window, and still queued."""
    from database import db
    await _session("waiting", age_h=23)
    assert await _scan() == ["waiting"]                     # queued, never run
    old = (datetime.now() - timedelta(hours=71)).isoformat()
    await db.sessions.update("waiting", {"created_at": old, "last_accessed": old})
    assert await _scan() == ["waiting"]
    await _run(_executor(Hook("own", [])), _ctx("waiting"))
    assert await _scan() == []


@pytest.mark.asyncio
async def test_a_live_sessions_first_chain_is_owed_before_it_is_queued(workspace):
    """Its chain is cut by the shutdown and the backend stays down for days."""
    from database import db
    unit = SimpleNamespace(session_id="live", agent_id="default", _hooks_enqueued=False)
    await _session("live", age_h=100)
    assert await _scan() == []                              # no record, past the window
    await _manager(SimpleNamespace(fire=lambda ctx: None)).enqueue_hooks_for_unit(unit)
    assert await db.hooks_covered() == {"live": False}
    assert await _scan() == ["live"]


@pytest.mark.asyncio
async def test_a_session_running_in_this_backend_is_left_to_its_own_hooks(workspace):
    await _session("running")
    assert await _scan({"running": SimpleNamespace(_ran_turn=True)}) == []
    assert await _scan({"running": SimpleNamespace(_ran_turn=False)}) == ["running"]   # restored


@pytest.mark.asyncio
async def test_a_sealed_session_is_neither_queued_nor_noted(workspace, monkeypatch):
    from database import db
    monkeypatch.setattr("core.unattended.is_sealed", lambda sid: sid == "sealed")
    await _session("sealed")
    await _session("open")
    assert await _scan() == ["open"]
    assert await db.hooks_covered() == {"open": False}


@pytest.mark.asyncio
async def test_the_scan_reports_only_the_sessions_it_queued(workspace, monkeypatch, caplog):
    """Sealed sessions get no hooks: counted, the line said 95 queued when none was."""
    monkeypatch.setattr("core.unattended.is_sealed", lambda sid: sid.startswith("sealed"))
    await _session("sealed-1")
    await _session("sealed-2")
    with caplog.at_level("INFO", logger="core.lifecycle_manager"):
        assert await _scan() == []
        assert "enqueued hooks" not in caplog.text
        await _session("chat")
        assert await _scan() == ["chat"]
    assert "enqueued hooks for 1 unprocessed" in caplog.text


@pytest.mark.asyncio
async def test_unreadable_records_fall_back_to_the_day_files(workspace, monkeypatch):
    from database import db

    async def broken():
        raise RuntimeError("locked")
    await _session("s")
    await _run(_executor(Hook("own", [])), _ctx("s"))
    monkeypatch.setattr(db, "hooks_covered", broken)
    assert await _scan() == ["s"]                           # once too often, never dropped


# ── the record ───────────────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("metadata,kept", [({"todo_id": "t1", "名": "值"}, {"todo_id": "t1", "名": "值"}),
                                           ("", {}), (None, {})])
async def test_the_record_keeps_the_rest_of_the_metadata(metadata, kept):
    from database import db
    await _session("m", metadata=metadata)
    await db.owe_hooks(["m"])
    assert (await db.sessions.get("m"))["metadata"] == {**kept, "hooks_rev": -1}
    rev = await db.last_message_rev("m")
    await db.record_hooks("m", rev)
    await db.owe_hooks(["m"])                               # a record is never set back
    meta = (await db.sessions.get("m"))["metadata"]
    assert meta == {**kept, "hooks_rev": rev} and rev > 0


@pytest.mark.asyncio
async def test_metadata_that_is_not_json_is_left_alone():
    from database import db
    await _session("bad", metadata="not json")
    await _session("good")
    await db.record_hooks("bad", 2)
    await db.record_hooks("good", 2)
    assert (await db.sessions.get("bad"))["metadata"] == "not json"
    assert await db.hooks_covered() == {"good": True}


@pytest.mark.asyncio
async def test_a_deleted_session_is_not_recorded():
    from database import db
    log = []
    await _session("gone")
    await _run(_executor(Hook("own", log)), _ctx("gone", deleting=True))
    assert log == [("own", "gone")] and await db.hooks_covered() == {}
    assert await db.last_message_rev("no-such-session") is None


# ── a backlog ────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_a_backlog_runs_each_sessions_hooks_and_the_workspace_ones_once_at_its_end(workspace):
    log = []
    for i in range(5):
        await _session(f"s{i}")
    ex = _executor(Hook("own", log), Hook("commit", log, wide=True), Hook("health", log, wide=True),
                   Hook("last", log))
    manager = _manager(ex)
    await manager._scan_unprocessed_sessions()
    ex.fire(_ctx("live"))                                   # a live session ends meanwhile
    await ex.drain(timeout=10)
    backlog, live = log[:-4], log[-4:]
    assert [n for n, _ in backlog] == ["own", "last"] * 5 + ["commit", "health"]
    assert len({s for _, s in backlog[:10]}) == 5
    assert live == [("own", "live"), ("commit", "live"), ("health", "live"), ("last", "live")]
    assert await _scan() == []


def test_the_products_workspace_hooks_say_so():
    from hooks.auto_commit_hook import WorkspaceAutoCommitHook
    from hooks.context_health_hook import ContextHealthHook
    from core.session_hooks import register_default_hooks
    manager = SessionLifecycleHookManager()
    register_default_hooks(manager, git_lock=None, summarization_pipeline=None, compliance_tracker=None)
    assert {type(h) for h in manager._hooks if getattr(h, "workspace_wide", False)} == {
        WorkspaceAutoCommitHook, ContextHealthHook}
