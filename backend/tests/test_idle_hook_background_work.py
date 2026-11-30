"""A session whose turn ended while the CLI still works in the background keeps its
record open and its Elastic Workers state ``running``.

Three long pipeline runs on an Elastic Hive ended with no result: their turn ended while
expert sub-agents ran in the background, and 120 s later the idle sweep
(``LifecycleManager._fire_idle_hooks``) fired the session's hooks anyway. On a Hive the
review hook asks for the session review with no delay (core/hive_review), its end seals
``closed`` (core/hive_records ``seal_end``), and core/hive_agentcore then writes state.json
``ended`` at the first pass where nothing reads busy, for example between a background
task's end and the turn the CLI starts for it. The Host ends the round.

Questions each test answers:
- does a unit with a live background sub-agent keep its hooks unfired, its record open
  and its state ``running`` well past the idle grace, and does it close as before once the
  background work ends?
- does a finished background task count as background work until the CLI reports idle
  again (the CLI is about to start its own turn), and stop counting when the reader dies?
- does a unit with no background work still get its hooks at the grace, once?

A real SessionUnit, SessionRouter, LifecycleManager and stream reader; the CLI is a fake
client fed its frames; S3 is a fake client; the review job is the hook's request, ended
at once as a finished job ends it.
"""
from __future__ import annotations

import asyncio
import json
from unittest.mock import MagicMock

from core.session_unit import SessionState
# the fixtures and helpers of the stopped-session hook tests: the reader teardown, the
# lifecycle clock, the router/manager pair, a unit with a live fake CLI
from tests.test_stopped_session_hooks import (  # noqa: F401 — fixtures used by name
    GRACE, FakeClient, SDK_ID, _assistant, _init, _live_unit, _no_reader_outlives_the_test,
    _pair, _result, _sys, _until, clock)
# the AgentCore Hive fixtures: the mode's environment, a fake S3 client, the prompt board
from tests.test_hive_agentcore_mode import AC_SID, ac, pm  # noqa: F401 — fixtures used by name

SID = "sess_bg_work_record_1"     # a session id the record accepts (hive_records.SESSION_RE)
TASK = "agent-task-1"
TOOL = "toolu_agent_1"


def _task(subtype: str, **kw) -> dict:
    """A CLI task frame with the fields the SDK's parser requires of its subtype."""
    need = {"task_started": {"description": "a background task"},
            "task_notification": {"output_file": "", "summary": ""}}.get(subtype, {})
    return {"type": "system", "subtype": subtype, "uuid": f"u-{subtype}", "session_id": SDK_ID,
            "task_id": TASK, **need, **kw}


class BackgroundClient(FakeClient):
    """A CLI whose turn starts a background sub-agent and ends while it runs, as the
    pipeline's REVIEW does with its experts."""

    async def query(self, prompt, session_id="default"):
        if not isinstance(prompt, str):
            async for _ in prompt:
                pass
        self.queries += 1
        for f in (_sys("running"), _init(), _assistant("experts launched, waiting for them"),
                  _task("task_started", description="expert review", tool_use_id=TOOL,
                        task_type="local_agent"),
                  _result(), _sys("idle")):
            self.q.put_nowait(f)


class HookRunner:
    """The hook executor: keeps each context enqueued, so a test can run the session's
    review hook on it as the executor's worker would."""

    def __init__(self) -> None:
        self.fired: list = []

    def fire(self, ctx) -> None:
        self.fired.append(ctx)


def _hive_review_world(ac, monkeypatch) -> list:
    """The review job: s2_jobs.request records the ask and ends the job at once, so its end
    seals the lessons and ``closed`` exactly as a finished job does. No job stays open and
    no pipeline decision waits."""
    from core import hive_records, hive_review
    from core.ingestion import s2_jobs
    asked: list = []

    def request(sid, reason, **kw):
        asked.append(sid)
        hive_records.on_session_job_end(sid, "done")
        return "queued"
    monkeypatch.setattr(s2_jobs, "request", request)
    monkeypatch.setattr(s2_jobs, "open_jobs", lambda sid=None, **kw: 0)
    monkeypatch.setattr(hive_review, "decision_waits", lambda sid: False)
    return asked


async def _run_hooks(runner: HookRunner) -> None:
    from core.ingestion.sources.s2_session import SessionExtractionHook
    while runner.fired:
        await SessionExtractionHook().execute(runner.fired.pop(0))


def _closed(ac) -> bool:
    return ac.mod._closed(ac.ws, SID)


async def _state(ac, router, pm) -> str:
    await ac.mod.sync_pass(router=router, pm=pm, workspace=ac.ws)
    return json.loads(ac.s3.objects[f"bridge/{AC_SID}/state.json"])["state"]


async def _turn(unit) -> None:
    async for _ in unit.send("review the change", MagicMock(), app_session_id="app-1"):
        pass


def _pair_with(runner):
    router, mgr, _rec = _pair()
    mgr._hook_executor = runner
    return router, mgr


async def test_background_subagent_keeps_the_record_open_past_the_grace(ac, pm, clock, monkeypatch):
    from core import hive_records
    asked = _hive_review_world(ac, monkeypatch)
    runner = HookRunner()
    router, mgr = _pair_with(runner)
    unit, _ = _live_unit(router, SID)
    client = BackgroundClient(complete=True)
    unit._client = client
    unit._start_stream_reader(client)
    hive_records.append(ac.ws, SID, "turn", data=b'{"rows": []}')     # the turn's sealed entry

    await asyncio.wait_for(_turn(unit), timeout=5)
    assert unit.state == SessionState.IDLE
    assert unit.has_background_work, "the expert sub-agent still runs after the turn ended"

    # well past the idle grace, sweep after sweep: no hook, no review, no closed, running
    for skew in (GRACE + 1, GRACE * 5, GRACE * 30):
        clock["skew"] = skew
        await mgr._fire_idle_hooks()
        await _run_hooks(runner)
        assert asked == [] and not _closed(ac)
        assert unit._hooks_enqueued is False
        assert await _state(ac, router, pm) == "running"

    # the sub-agent ends: the CLI is about to answer it with a turn of its own, so the
    # session is still busy until the CLI reports idle again
    client.q.put_nowait(_task("task_notification", status="completed", tool_use_id=TOOL,
                              output_file="", summary="review done"))
    await _until(lambda: not unit.background_task_ids)
    assert unit.has_background_work
    await mgr._fire_idle_hooks()
    await _run_hooks(runner)
    assert asked == [] and not _closed(ac)
    assert await _state(ac, router, pm) == "running"

    # the CLI goes idle: nothing runs any more, and the session closes as it always did
    client.q.put_nowait(_sys("idle"))
    await _until(lambda: not unit.has_background_work)
    await mgr._fire_idle_hooks()
    await _run_hooks(runner)
    assert asked == [SID] and _closed(ac)
    assert await _state(ac, router, pm) == "ended"
    await mgr._fire_idle_hooks()                   # once per quiet period
    assert runner.fired == []


async def test_a_finished_task_keeps_the_session_busy_until_the_cli_reports_idle(clock):
    """The real CLI's order (tests/fixtures/cli_stream/idle_notification.jsonl): idle, then
    a terminal task_updated, the task_notification, running and the CLI's own init. Between
    the task's end and that init no task runs and no turn is queued, yet the CLI is about
    to run one."""
    runner = HookRunner()
    router, mgr = _pair_with(runner)
    unit, client = _live_unit(router, SID)
    for f in (_task("task_started", task_type="local_bash", tool_use_id=TOOL), _sys("idle")):
        client.q.put_nowait(f)
    await _until(lambda: bool(unit.background_task_ids) and unit._stream_reader._idle)
    assert unit.has_background_work

    client.q.put_nowait(_task("task_updated", patch={"status": "completed"}))
    await _until(lambda: not unit.background_task_ids)
    assert unit.has_background_work, "a finished task: the CLI's own turn is coming"
    clock["skew"] = GRACE * 5
    await mgr._fire_idle_hooks()
    assert runner.fired == []

    client.q.put_nowait(_sys("idle"))
    await _until(lambda: not unit.has_background_work)
    await mgr._fire_idle_hooks()
    assert [c.session_id for c in runner.fired] == [SID]


async def test_a_dead_reader_reports_no_pending_turn(clock):
    """A CLI that died cannot start its turn: its session is not held for it."""
    runner = HookRunner()
    router, mgr = _pair_with(runner)
    unit, client = _live_unit(router, SID)
    for f in (_sys("idle"), _task("task_started", task_type="local_bash"),
              _task("task_notification", status="completed")):
        client.q.put_nowait(f)
    await _until(lambda: unit._stream_reader._notif_count == 1)
    assert unit.has_background_work
    client.q.put_nowait(None)                      # the stream ends: the CLI exited
    await _until(lambda: unit._stream_reader.dead)
    assert not unit.has_background_work


async def test_a_quiet_unit_gets_its_hooks_at_the_grace_once(clock):
    runner = HookRunner()
    router, mgr = _pair_with(runner)
    unit, _ = _live_unit(router, SID)
    client = FakeClient(complete=True)
    unit._client = client
    unit._start_stream_reader(client)
    await asyncio.wait_for(_turn(unit), timeout=5)
    assert not unit.has_background_work
    clock["skew"] = GRACE - 5
    await mgr._fire_idle_hooks()
    assert runner.fired == []
    clock["skew"] = GRACE + 1
    await mgr._fire_idle_hooks()
    await mgr._fire_idle_hooks()
    assert [c.session_id for c in runner.fired] == [SID]


async def test_a_pending_turn_the_cli_never_starts_stops_holding_after_its_cap(clock, monkeypatch, caplog):
    """A CLI that reported a task's end but neither starts its turn nor reports idle (alive,
    silent) holds its session only until PENDING_TURN_CAP_S, like a stale task its cap."""
    import core.cli_stream_reader as csr
    skew = {"s": 0.0}
    real = csr.awake_time
    monkeypatch.setattr(csr, "awake_time", lambda: real() + skew["s"])
    runner = HookRunner()
    router, mgr = _pair_with(runner)
    unit, client = _live_unit(router, SID)
    for f in (_sys("idle"), _task("task_started", task_type="local_bash"),
              _task("task_notification", status="completed")):
        client.q.put_nowait(f)
    await _until(lambda: unit._stream_reader._notif_count == 1)
    clock["skew"] = GRACE * 5
    skew["s"] = csr.PENDING_TURN_CAP_S - 5
    assert unit.has_background_work
    await mgr._fire_idle_hooks()
    assert runner.fired == []
    skew["s"] = csr.PENDING_TURN_CAP_S + 5
    with caplog.at_level("WARNING", logger="core.cli_stream_reader"):
        assert not unit.has_background_work
        assert not unit.has_background_work
    assert sum("pending_turn_stale" in r.getMessage() for r in caplog.records) == 1
    await mgr._fire_idle_hooks()
    assert [c.session_id for c in runner.fired] == [SID]
