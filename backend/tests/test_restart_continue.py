"""A chat that worked when SwarmAI stopped goes on by itself (core/restart_continue).

Never a live daemon: each test writes the rows (and the state file) a dead process leaves,
then does what a start does: a new SessionRouter, ``plan``, ``run``. Real SQLite, the real
router and hub; only the CLI (``SessionUnit.send``) is scripted.

Questions:
- a turn cut mid-tool, on a permission prompt, before its first word, or started by the CLI
  itself is closed as ``daemon_stopped`` and continued once, as a system row; a second
  start does nothing more;
- background work alone continues a session whose turn had ended; a state file from an
  older version loads and names none;
- a graceful shutdown leaves ``daemon_stopped`` (not a Stop, an ending of its own or an
  order), and the next start continues it;
- each exclusion (module doc of core/restart_continue) keeps its session quiet;
- the sends go one after another, leave room for the person, hold a Swarm Out wake, and a
  failed one is not retried.
"""
from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any, Optional
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

import core.session_manager  # noqa: F401 — binds db at import, before any patch
import routers.chat  # noqa: F401
from core import hive_boot, restart_continue as rc, session_inputs, swarm_hub
from core.session_router import SessionRouter
from core.session_unit import SessionState, SessionUnit

TOOL = {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "make"}}
PROMPT = {"type": "cmd_permission_request", "requestId": "r1", "command": "git push"}


def T(text: str) -> dict:
    return {"type": "text", "text": text}


def out(ended: str, at: Optional[datetime] = None, **kw: Any) -> dict:
    return {"type": "turn_outcome", "ended": ended,
            "at": (at or datetime.now() - timedelta(minutes=5)).astimezone().isoformat(), **kw}


class World:
    """One data dir: what a dead process left, and the starts after it."""

    def __init__(self, data_dir, monkeypatch):
        self.dir, self.mp = data_dir, monkeypatch
        self.tabs: Optional[set] = set()
        self.sent: list[dict] = []         # every message the CLI was sent
        self.script: Any = None            # a test's own CLI
        self.router: Any = None

    async def session(self, *rows: tuple, person: bool = True, tab: bool = True, minutes: float = 10,
                      sid: str = "") -> str:
        """*rows*: (role, blocks, metadata), a few seconds apart, the first *minutes* ago."""
        from database import db
        sid = sid or f"s-{uuid4().hex[:12]}"
        await core.session_manager.session_manager.store_session(sid, "default", "My chat")
        at = datetime.now() - timedelta(minutes=minutes)
        for i, (role, blocks, meta) in enumerate(rows):
            await self.row(sid, role, blocks, at + timedelta(seconds=i), meta)
        if person:
            session_inputs.record_user_input_parts(sid, "do it", None, f"{sid}-first", origin="person")
        if tab:
            self.tabs.add(sid)
        self.save_tabs()
        return sid

    async def row(self, sid: str, role: str, blocks: list, at: Optional[datetime] = None,
                  meta: Optional[dict] = None) -> str:
        from database import db
        rid = uuid4().hex
        await db.messages.put({"id": rid, "session_id": sid, "role": role, "content": blocks,
                               "model": None, "created_at": (at or datetime.now()).isoformat(),
                               **({"metadata": meta} if meta else {})})
        async with db.messages._get_connection() as conn:   # put() stamps the write as now
            await conn.execute("UPDATE messages SET updated_at = created_at WHERE id = ?", (rid,))
            await conn.commit()
        return rid

    def save_tabs(self) -> None:
        (self.dir / "open_tabs.json").write_text(json.dumps(
            {"tabs": [{"id": f"t{i}", "sessionId": s} for i, s in enumerate(sorted(self.tabs))]}))

    def state_file(self, **sessions: dict) -> None:
        (self.dir / "session_state.json").write_text(json.dumps(
            {"_persisted_at": datetime.now().timestamp(), **sessions}))

    def new_router(self) -> SessionRouter:
        pb = MagicMock()
        pb.build_options = AsyncMock(return_value=MagicMock(model="test", system_prompt="test"))
        self.router = SessionRouter(prompt_builder=pb, config=MagicMock())
        return self.router

    async def boot(self, looked_before: bool = True) -> SessionRouter:
        """The first half of a start: the process begins now, a new router, the plan."""
        await asyncio.sleep(0.002)
        self.mp.setattr(hive_boot, "STARTED_AT", datetime.now())
        if looked_before and not (self.dir / rc.STATE_FILE).exists():
            rc._save_boot(datetime.now() - timedelta(days=2))
        router = self.new_router()
        await rc.plan(router)
        return router

    async def start(self, **kw: Any) -> int:
        """A whole start; how many sessions it continued, their turns run to the end."""
        router = await self.boot(**kw)
        n = await rc.run(router, _yes)
        await self.settle()
        return n

    async def settle(self) -> None:
        while swarm_hub._DRAINS:
            await asyncio.gather(*list(swarm_hub._DRAINS))

    async def send(self, **kwargs: Any):
        """The scripted CLI: it says something and finishes."""
        self.sent.append(kwargs)
        sid = kwargs.get("app_session_id")
        if self.script is not None:
            async for ev in self.script(sid):
                yield ev
            return
        yield {"type": "session_start", "sessionId": sid}
        yield {"type": "assistant", "model": "m", "content": [T("going on")]}
        yield {"type": "result", "subtype": "success"}

    async def outcomes(self, sid: str) -> list[str]:
        from database import db
        return [b["ended"] for r in await db.messages.list_by_session(sid)
                for b in r["content"] if b.get("type") == "turn_outcome"]

    async def continuations(self, sid: str) -> list[dict]:
        from database import db
        return [r for r in await db.messages.list_by_session(sid)
                if isinstance(r.get("metadata"), dict) and r["metadata"].get("origin") == "restart"]


async def _yes() -> bool:
    return True


@pytest.fixture
def world(tmp_path, monkeypatch):
    import database
    from core import pipeline_human, project_registry
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("SWARM_DATA_DIR", str(data))
    monkeypatch.setattr("jobs.paths.APP_DATA_DIR", data)
    os.symlink(database.db.db_path, data / "data.db")     # the readers that open it themselves
    monkeypatch.setattr(project_registry, "get_swarmws", lambda: tmp_path)
    monkeypatch.setattr(pipeline_human, "pending_decisions", lambda: [])
    monkeypatch.setattr(rc, "_leaves_room", lambda router: True)
    w = World(data, monkeypatch)

    async def send(self, **kwargs):
        async for ev in w.send(**kwargs):
            yield ev
    monkeypatch.setattr(SessionUnit, "send", send)
    yield w
    rc._WAITING.clear()


MID_TOOL = (("user", [T("build it")], {"client_id": "local-1"}),
            ("assistant", [T("on it"), TOOL], {"client_id": "local-1-asst"}))


# ── A + B: closed truthfully, continued once ────────────────────────────────

@pytest.mark.asyncio
async def test_a_turn_cut_mid_tool_is_closed_and_continued_once(world):
    from database import db
    sid = await world.session(*MID_TOOL)
    assert await world.start() == 1
    assert await world.outcomes(sid) == ["daemon_stopped", "completed"]
    [row] = await world.continuations(sid)
    text = row["content"][0]["text"]
    assert row["role"] == "user" and row["metadata"]["restart"] == {"kind": "turn"}
    assert row["metadata"]["client_id"].startswith("restart-continue-")
    assert text.startswith(rc.MARKER)
    for part in ("while you were working", "already done before you repeat", "marked interrupted",
                 "Background agents and commands", "question or an approval that was open is gone"):
        assert part in text
    assert session_inputs.person_message_ids(sid, [row["id"]]) == frozenset(), "never the person's words"
    assert (await db.sessions.get(sid))["title"] == "My chat", "a continuation does not rename the chat"
    # another start: the turn ended, nothing more happens
    assert await world.start() == 0
    assert len(await world.continuations(sid)) == 1 and len(world.sent) == 1


@pytest.mark.asyncio
async def test_the_session_resumes_with_its_own_cli_conversation(world):
    sid = await world.session(*MID_TOOL)
    world.state_file(**{sid: {"sdk_session_id": "sdk-7"}})
    router = await world.boot()
    await rc.run(router, _yes)
    await world.settle()
    assert router._prompt_builder.build_options.await_args.kwargs["resume_session_id"] == "sdk-7"


@pytest.mark.asyncio
async def test_a_turn_cut_on_a_permission_prompt_is_continued(world):
    sid = await world.session(("user", [T("push it")], None), ("assistant", [T("asking"), PROMPT], None),
                              ("assistant", [out("paused")], None))
    assert await world.start() == 1
    assert await world.outcomes(sid) == ["paused", "daemon_stopped", "completed"]


@pytest.mark.asyncio
async def test_a_turn_that_waits_on_a_pipeline_decision_is_left_waiting(world):
    from core import pipeline_human
    sid = await world.session(("user", [T("run it")], None), ("assistant", [T("which?"), PROMPT], None),
                              ("assistant", [out("paused")], None))
    world.mp.setattr(pipeline_human, "pending_decisions", lambda: [{"session_id": sid}])
    assert await world.start() == 0
    assert await world.outcomes(sid) == ["paused"]
    # and so when the decisions cannot be read
    world.mp.setattr(pipeline_human, "pending_decisions", MagicMock(side_effect=OSError("disk")))
    assert await world.start() == 0
    assert await world.outcomes(sid) == ["paused"]


@pytest.mark.asyncio
async def test_a_turn_cut_before_its_first_word_is_continued(world):
    sid = await world.session(("user", [T("hello")], {"client_id": "local-1"}))
    assert await world.start() == 1
    assert await world.outcomes(sid) == ["daemon_stopped", "completed"]


@pytest.mark.asyncio
async def test_a_turn_the_cli_started_itself_is_closed_and_continued(world):
    """It answers a finished background agent: no user row, after a turn that ended."""
    done = ("assistant", [T("started an agent"), out("completed")], {"client_id": "local-1-asst"})
    sid = await world.session(MID_TOOL[0], done,
                              ("assistant", [T("the agent found"), TOOL], {"client_id": "injected-9-asst"}))
    assert await world.start() == 1
    assert await world.outcomes(sid) == ["completed", "daemon_stopped", "completed"]


@pytest.mark.asyncio
async def test_a_reply_that_had_gone_on_when_the_network_came_back_is_continued(world):
    """core/model_wait's turn has no user row and starts after an error outcome; its wait
    was taken, so nothing else goes on with it."""
    refused = ("assistant", [out("error", code="MODEL_REGION_BLOCKED")], {"client_id": "local-1-asst"})
    sid = await world.session(MID_TOOL[0], refused,
                              ("assistant", [T("going on"), TOOL], {"client_id": "resume-9-asst"}))
    assert await world.start() == 1
    assert await world.outcomes(sid) == ["error", "daemon_stopped", "completed"]


@pytest.mark.asyncio
async def test_a_continuation_that_cannot_reach_the_model_waits_for_it(world, monkeypatch):
    """Right after a start the network may not be back: the chat waits, as the person's own
    turn does, and only the wait continues it from there."""
    from core import model_wait
    from core.session_utils import _build_error_event
    from database import db
    waits = model_wait.ModelWaits(probe=lambda: "region")
    monkeypatch.setattr(model_wait, "_WAITS", waits)
    sid = await world.session(*MID_TOOL)

    async def refused(s):
        yield {"type": "session_start", "sessionId": s}
        yield _build_error_event(code="MODEL_REGION_BLOCKED", message="refused", terminal=True)
        yield {"type": "result", "subtype": "sdk_error"}
    world.script = refused
    try:
        assert await world.start() == 1
        assert [r["session_id"] for r in await db.list_model_waits()] == [sid]
        assert await world.outcomes(sid) == ["daemon_stopped", "error"]
        assert await world.start() == 0
        assert [r["session_id"] for r in await db.list_model_waits()] == [sid]
    finally:
        waits.close()
        await db.delete_model_wait(sid)


@pytest.mark.asyncio
async def test_a_start_that_died_before_its_send_is_made_good_by_the_next(world):
    sid = await world.session(*MID_TOOL)
    await world.boot()                                    # closed and picked, then killed
    assert await world.outcomes(sid) == ["daemon_stopped"] and world.sent == []
    first = rc._WAITING[sid].client_id
    await world.boot()
    assert rc._WAITING[sid].client_id == first, "the same cut turn is the same send"
    assert await rc.run(world.router, _yes) == 1


@pytest.mark.asyncio
async def test_only_what_the_last_process_left_is_looked_at(world):
    """A turn left open over a weekend is closed (not continued: too old); one from before
    the last boot that looked is not touched."""
    weekend = await world.session(*MID_TOOL, minutes=60 * 40)
    older = await world.session(*MID_TOOL, minutes=60 * 24 * 5)
    assert await world.start() == 0
    assert await world.outcomes(weekend) == ["daemon_stopped"]
    assert await world.outcomes(older) == []


# ── C: background work ──────────────────────────────────────────────────────

ENDED = (MID_TOOL[0], ("assistant", [T("an agent works on it"), out("completed")], None))


@pytest.mark.asyncio
async def test_background_work_alone_continues_the_session_once(world):
    sid = await world.session(*ENDED)
    world.state_file(**{sid: {"sdk_session_id": "sdk-1", "background": True}})
    assert await world.start() == 1
    [row] = await world.continuations(sid)
    assert row["metadata"]["restart"] == {"kind": "background"}
    assert "background work you had started" in row["content"][0]["text"]
    assert await world.outcomes(sid) == ["completed", "completed"], "its turn was not cut"
    world.state_file(**{sid: {"sdk_session_id": "sdk-1", "background": True}})
    assert await world.start() == 0, "the last turn is the continuation: once"


@pytest.mark.asyncio
async def test_a_state_file_of_an_older_version_loads_and_continues_nothing(world):
    sid = await world.session(*ENDED)
    world.state_file(**{sid: {"sdk_session_id": "sdk-1", "turn_count": 3, "last_used": 1.0}})
    router = await world.boot()
    assert router.persisted_sdk_session_id(sid) == "sdk-1" and router.persisted_background == {}
    assert await rc.run(router, _yes) == 0


@pytest.mark.asyncio
async def test_background_work_does_not_continue_a_turn_that_failed(world):
    sid = await world.session(MID_TOOL[0], ("assistant", [T("x"), out("error", code="MODEL_ERROR")], None))
    world.state_file(**{sid: {"sdk_session_id": "sdk-1", "background": True}})
    assert await world.start() == 0


def test_the_state_file_says_which_sessions_have_background_work(world):
    router = world.new_router()

    def unit(alive):
        return SimpleNamespace(state=SessionState.IDLE, _sdk_session_id="sdk", last_used=0,
                               _health_sensor=None, has_background_work=alive,
                               background_sign_at=lambda: 1234.5)
    router._units = {"bg": unit(True), "quiet": unit(False)}
    router._note_background("bg")            # the turn ended with an agent alive: saved now
    saved = json.loads((world.dir / "session_state.json").read_text())
    assert (saved["bg"]["background"], saved["bg"]["background_at"]) == (True, 1234.5)
    assert "background" not in saved["quiet"]
    router._units["bg"].has_background_work = False
    router._note_background("bg")            # and when it ends
    assert "background" not in json.loads((world.dir / "session_state.json").read_text())["bg"]
    # one not opened again keeps the fact through another restart
    router._persisted_sdk_ids, router.persisted_background = {"later": "sdk-l", "plain": "sdk-p"}, {"later": 7.0}
    router.save_session_state()
    saved = json.loads((world.dir / "session_state.json").read_text())
    assert saved["later"]["background_at"] == 7.0 and "background" not in saved["plain"]
    assert world.new_router().persisted_background == {"later": 7.0}


@pytest.mark.asyncio
async def test_a_unit_going_idle_or_reporting_idle_saves_the_fact(world):
    router = world.new_router()
    unit = router.get_or_create_unit("s-note", "default")
    with patch.object(router, "_note_background") as note:
        router._on_unit_state_change("s-note", SessionState.STREAMING, SessionState.IDLE)
        router._on_unit_cli_event("s-note", "idle")
        router._on_unit_state_change("s-note", SessionState.IDLE, SessionState.STREAMING)
    assert note.call_count == 2 and unit is not None


# ── a graceful shutdown ─────────────────────────────────────────────────────

async def _running_turn(world, sid: str, tail: tuple = ()) -> "tuple[asyncio.Task, asyncio.Event]":
    """A turn of the person's, running in the old process until the event is set."""
    reached, release = asyncio.Event(), asyncio.Event()

    async def cli(s):
        yield {"type": "session_start", "sessionId": s}
        yield {"type": "assistant", "model": "m", "content": [T("on it"), TOOL]}
        for ev in tail:
            yield ev
        reached.set()
        await release.wait()
    world.script = cli
    router = world.new_router()

    async def turn():
        async for _ in router.run_conversation(agent_id="default", user_message="build it", session_id=sid,
                                               client_id=f"local-{sid}", input_origin="person"):
            pass
    task = asyncio.create_task(turn())
    await reached.wait()
    return task, release


@pytest.mark.asyncio
async def test_a_graceful_shutdown_records_the_cut_and_the_next_start_continues(world):
    sid = "s-graceful-1"
    task, release = await _running_turn(world, sid)
    world.tabs.add(sid)
    world.save_tabs()
    await world.router.disconnect_all()
    release.set()                                          # its CLI is gone: the stream ends
    await task
    assert await world.outcomes(sid) == ["daemon_stopped"]
    world.script = None
    assert await world.start() == 1
    assert await world.outcomes(sid) == ["daemon_stopped", "completed"]


@pytest.mark.asyncio
@pytest.mark.parametrize("tail,ended", [
    (({"type": "error", "code": "MODEL_ERROR", "message": "refused"},), "error"),
    (({"type": "result", "subtype": "success"},), "completed"),
])
async def test_a_shutdown_keeps_the_ending_a_turn_already_had(world, tail, ended):
    sid = f"s-graceful-{ended}"
    task, release = await _running_turn(world, sid, tail)
    await world.router.disconnect_all()
    release.set()
    await task
    assert await world.outcomes(sid) == [ended]


@pytest.mark.asyncio
async def test_a_shutdown_leaves_an_orders_turn_as_it_was(world):
    sid = "s-graceful-order"
    task, release = await _running_turn(world, sid)
    world.mp.setenv("SWARMAI_MODE", "hive")
    world.mp.setattr(hive_boot, "order_sessions", lambda ws: [sid])
    await world.router.disconnect_all()
    world.mp.delenv("SWARMAI_MODE")
    release.set()
    await task
    assert await world.outcomes(sid) == ["none"]


@pytest.mark.asyncio
async def test_a_second_disconnect_keeps_what_the_first_saved(world):
    """Subprocess mode runs it twice (/shutdown, then the teardown): by the second every
    unit is killed, and a second save replaced the identities with the unopened ones."""
    router = world.new_router()
    router._persisted_sdk_ids = {"unopened": "sdk-u"}
    unit = router.get_or_create_unit("s-live", "default")
    unit._sdk_session_id = "sdk-live"
    unit._transition(SessionState.IDLE)
    await router.disconnect_all()
    await router.disconnect_all()
    saved = json.loads((world.dir / "session_state.json").read_text())
    assert saved["s-live"]["sdk_session_id"] == "sdk-live" and "unopened" in saved
    assert router.save_session_state() == 0, "the periodic save does not write over it"
    # a session that started in between is saved beside them, not instead of them
    late = router.get_or_create_unit("s-late", "default")
    late._sdk_session_id = "sdk-late"
    late._transition(SessionState.IDLE)
    assert router.shutting_down, "a new session does not end the shutdown"
    await router.disconnect_all()
    saved = json.loads((world.dir / "session_state.json").read_text())
    assert {k: v["sdk_session_id"] for k, v in saved.items() if k != "_persisted_at"} == {
        "s-live": "sdk-live", "unopened": "sdk-u", "s-late": "sdk-late"}


@pytest.mark.asyncio
async def test_a_shutdown_sends_no_queued_message_into_the_ending_process(world):
    """The turn it cuts ends by kicking the queue; the message waits for the next start."""
    from core import session_pending
    world.mp.setattr(session_pending, "_db_path_override", str(world.dir / "data.db"))
    sid = "s-queued-behind"
    task, release = await _running_turn(world, sid)
    router = world.router
    async for _ in router.run_conversation(agent_id="default", user_message="and this", session_id=sid,
                                           client_id="local-behind", input_origin="person", steer=False):
        pass
    assert await session_pending.count_pending(sid) == 1
    await router.disconnect_all()
    release.set()
    await task
    await asyncio.sleep(0.05)
    assert len(world.sent) == 1 and router._drain_worker_task is None
    assert await session_pending.count_pending(sid) == 1
    world.tabs.add(sid)
    world.save_tabs()
    world.script, world.sent = None, []
    assert await world.start() == 1
    assert "and this" in str(world.sent[0]["query_content"]), "it rides the continuation"


@pytest.mark.asyncio
async def test_after_a_shutdown_in_dev_the_router_works_again(world):
    router = world.new_router()
    unit = router.get_or_create_unit("s-dev", "default")
    unit._sdk_session_id = "sdk-dev"
    unit._transition(SessionState.IDLE)
    router._drain_enqueued.add("s-dev")                      # its worker had not taken it yet
    await router.disconnect_all()
    assert router._persisted_sdk_ids == {"s-dev": "sdk-dev"}
    drained = asyncio.Event()

    async def drain(sid):
        drained.set()
    with patch.object(router, "drain_pending", drain):
        router.reopen()
        await asyncio.wait_for(drained.wait(), 5)
    router._drain_worker_task.cancel()
    assert not router.shutting_down
    assert router._persisted_sdk_ids == {} and router.persisted_background == {}, "its unit knows better"


# ── D: when not ─────────────────────────────────────────────────────────────

async def _quiet(world, sid: str, *, closed: bool = True) -> None:
    """The start continued nothing; a cut turn is still closed and keeps its Continue."""
    before = len(await world.continuations(sid))
    assert await world.start() == 0
    assert world.sent == [] and len(await world.continuations(sid)) == before
    if closed:
        assert (await world.outcomes(sid))[-1] == "daemon_stopped"


@pytest.mark.asyncio
async def test_not_when_the_person_wrote_first(world):
    sid = await world.session(*MID_TOOL)
    router = await world.boot()
    await world.row(sid, "user", [T("continue")], meta={"client_id": "local-2"})
    assert await rc.run(router, _yes) == 0 and world.sent == []


@pytest.mark.asyncio
async def test_not_when_the_persons_message_is_queued_or_their_turn_starts(world):
    from core import session_pending
    queued = await world.session(*MID_TOOL)
    busy = await world.session(*MID_TOOL)
    router = await world.boot()
    rid = await world.row(queued, "user", [T("wait")])
    world.mp.setattr(session_pending, "_db_path_override", str(world.dir / "data.db"))
    await session_pending.mark_pending_by_id(queued, rid)
    world.mp.setattr(router, "is_busy", lambda s: s == busy)
    assert await rc.run(router, _yes) == 0 and world.sent == []


@pytest.mark.asyncio
async def test_not_when_the_person_stopped_the_turn(world):
    stop = {"type": "turn_stop", "calls": [], "agents": []}
    sid = await world.session(*MID_TOOL, ("assistant", [stop], None))      # killed before its outcome
    await _quiet(world, sid)


@pytest.mark.asyncio
async def test_a_turn_stopped_on_its_question_is_not_called_cut(world):
    stop = {"type": "turn_stop", "calls": [], "agents": []}
    sid = await world.session(MID_TOOL[0], ("assistant", [PROMPT, out("paused")], None), ("assistant", [stop], None))
    await _quiet(world, sid, closed=False)
    assert await world.outcomes(sid) == ["paused"]


@pytest.mark.asyncio
async def test_not_when_the_session_was_closed_or_deleted(world):
    from database import db
    closed = await world.session(*MID_TOOL, tab=False)
    await _quiet(world, closed)
    later, gone = await world.session(*MID_TOOL), await world.session(*MID_TOOL)
    router = await world.boot()
    assert set(rc._WAITING) == {later, gone}
    world.tabs.discard(later)                               # closed after the plan
    world.save_tabs()
    await db.sessions.delete(gone)
    assert await rc.run(router, _yes) == 0 and world.sent == []


@pytest.mark.asyncio
async def test_a_tab_list_that_cannot_be_read_closes_nothing(world):
    await world.session(*MID_TOOL)
    (world.dir / "open_tabs.json").unlink()
    assert await world.start() == 1


@pytest.mark.asyncio
async def test_a_continuation_that_is_cut_is_not_continued_again(world):
    sid = await world.session(*MID_TOOL)

    async def dies(s):
        yield {"type": "session_start", "sessionId": s}
        yield {"type": "assistant", "model": "m", "content": [TOOL]}
        await asyncio.Event().wait()
    world.script = dies
    router = await world.boot()
    assert await rc.run(router, _yes) == 1
    # a SIGKILL: the turn's end never runs
    with patch.object(SessionRouter, "_write_turn_outcome", AsyncMock(return_value=None)):
        for t in list(swarm_hub._DRAINS):
            t.cancel()
        await asyncio.gather(*list(swarm_hub._DRAINS), return_exceptions=True)
    assert await world.start() == 0
    assert await world.outcomes(sid) == ["daemon_stopped", "daemon_stopped"], "it stays stopped"
    assert len(await world.continuations(sid)) == 1
    # the person goes on: their new message has a continuation of its own
    world.script = None
    await world.row(sid, "user", [T("go on")], meta={"client_id": "local-9"})
    await world.row(sid, "assistant", [TOOL], meta={"client_id": "local-9-asst"})
    assert await world.start() == 1


@pytest.mark.asyncio
async def test_a_wake_after_a_continuation_does_not_open_a_new_one(world):
    sid = await world.session(
        ("user", [T(rc.MARKER)], {"origin": "restart"}), ("assistant", [T("ok"), out("completed")], None),
        ("user", [T("[Swarm Out auto-continue] x")], {"origin": "wake"}), ("assistant", [TOOL], None))
    await _quiet(world, sid)


@pytest.mark.parametrize("kind", swarm_hub.OWN_WORK_KINDS)
@pytest.mark.parametrize("continued_before", [False, True])
@pytest.mark.asyncio
async def test_work_the_backend_put_in_is_continued_like_a_message(world, kind, continued_before):
    """A job's or a Needs You item's message is no wake about runs: the turn it started,
    first in the session or after an earlier continuation, goes on."""
    before = [("user", [T(rc.MARKER)], {"origin": "restart"}), ("assistant", [T("ok"), out("completed")], None)]
    sid = await world.session(*(before if continued_before else []),
                              ("user", [T("[Job work] x")], swarm_hub.system_row(kind, "nightly")),
                              ("assistant", [TOOL], None), person=False)
    (world.dir / "open_tabs.json").write_text(json.dumps(
        {"tabs": [{"id": swarm_hub.SWARM_OUT_TAB_ID, "sessionId": sid}]}))
    assert await world.start() == 1


@pytest.mark.asyncio
async def test_a_long_continuation_is_still_seen_as_one(world):
    """Its message is further back than the rows a turn is read from."""
    from core import hive_records
    world.mp.setattr(hive_records, "TURN_ROWS", 5)
    sid = await world.session(("user", [T(rc.MARKER)], {"origin": "restart"}),
                              *[("assistant", [TOOL], None)] * 8)
    await _quiet(world, sid)


@pytest.mark.asyncio
async def test_not_when_it_last_wrote_more_than_an_hour_before(world):
    old = await world.session(*MID_TOOL, minutes=62)
    await _quiet(world, old)
    recent = await world.session(*MID_TOOL, minutes=55)
    assert await world.start() == 1 and len(await world.continuations(recent)) == 1


@pytest.mark.asyncio
async def test_background_work_is_as_old_as_its_last_sign_of_life(world):
    """The turn ended long ago in both: a server silent beside an idle chat does not start
    it; an agent that was busy when SwarmAI stopped does."""
    long_ago = datetime.now() - timedelta(minutes=95)
    rows = (("user", [T("go")], None), ("assistant", [T("x"), out("completed", long_ago)], None))
    silent, busy = await world.session(*rows, minutes=95), await world.session(*rows, minutes=95)
    now = datetime.now().timestamp()
    world.state_file(**{silent: {"sdk_session_id": "s1", "background": True, "background_at": now - 5600},
                        busy: {"sdk_session_id": "s2", "background": True, "background_at": now - 60}})
    assert await world.start() == 1
    assert len(await world.continuations(busy)) == 1 and await world.continuations(silent) == []


def test_the_sign_of_life_is_the_newest_live_tasks(monkeypatch):
    from core import cli_stream_reader as csr, session_unit
    monkeypatch.setattr(csr, "awake_time", lambda: 1000.0)
    monkeypatch.setattr(session_unit, "awake_time", lambda: 1000.0)
    monkeypatch.setattr(session_unit.time, "time", lambda: 50_000.0)
    reader = csr.CliStreamReader(MagicMock(), "s1")
    unit = SessionUnit(session_id="s1", agent_id="default")
    unit._stream_reader = reader
    assert unit.background_sign_at() == 50_000.0             # one just finished: now
    reader._bg = {"a": csr._BgTask("local_agent", "t1", 970.0), "b": csr._BgTask("local_bash", None, 400.0)}
    assert unit.has_background_work and unit.background_sign_at() == 50_000.0 - 30.0
    reader._notif_count, reader._notif_at = 1, 999.0         # an agent ended beside them
    assert reader.turn_pending and unit.background_sign_at() == 50_000.0


@pytest.mark.asyncio
@pytest.mark.parametrize("ended", ["error", "crashed", "none", "turn_limit", "completed"])
async def test_not_when_the_turn_has_an_ending_of_its_own(world, ended):
    sid = await world.session(MID_TOOL[0], ("assistant", [T("x"), out(ended)], None),
                              ("assistant", [{"type": "turn_changes", "files": []}], None))
    await _quiet(world, sid, closed=False)
    assert await world.outcomes(sid) == [ended]


@pytest.mark.asyncio
async def test_a_message_that_failed_before_its_turn_started_is_not_a_cut_one(world):
    """The real path: the send ends in an error before session_start, which writes no
    outcome; its row says so and the next start leaves it."""
    from database import db

    async def no_sign_in(s):
        yield {"type": "error", "code": "CREDENTIALS_EXPIRED", "message": "sign in"}
    world.script = no_sign_in
    sid = "s-no-signin"
    router = world.new_router()
    async for _ in router.run_conversation(agent_id="default", user_message="hi", session_id=sid,
                                           client_id="local-x", input_origin="person"):
        pass
    world.tabs.add(sid)
    world.save_tabs()
    [row] = [r for r in await db.messages.list_by_session(sid) if r["role"] == "user"]
    assert row["metadata"] == {"client_id": "local-x", "not_started": True}
    world.script, world.sent = None, []
    await _quiet(world, sid, closed=False)
    assert await world.outcomes(sid) == []


@pytest.mark.asyncio
async def test_a_message_put_back_in_the_queue_is_cut_like_any_when_its_turn_comes(world):
    """A resume whose CLI conversation is gone ends before the turn starts and queues the
    message again; it is delivered, and that turn is the one the crash cuts."""
    from core import session_pending
    from database import db
    world.mp.setattr(session_pending, "_db_path_override", str(world.dir / "data.db"))
    delivered = asyncio.Event()

    async def cli(s):
        if len(world.sent) == 1:
            yield {"type": "error", "code": "SESSION_RECOVERING", "message": "again", "history_dropped": True}
            return
        yield {"type": "session_start", "sessionId": s}
        yield {"type": "assistant", "model": "m", "content": [T("on it"), TOOL]}
        delivered.set()
        await asyncio.Event().wait()
    world.script = cli
    sid = "s-requeued"
    router = world.new_router()
    async for _ in router.run_conversation(agent_id="default", user_message="hi", session_id=sid,
                                           client_id="local-q", input_origin="person"):
        pass
    await asyncio.wait_for(delivered.wait(), 20)
    [row] = [r for r in await db.messages.list_by_session(sid) if r["role"] == "user"]
    assert "not_started" not in row["metadata"]
    with patch.object(SessionRouter, "_write_turn_outcome", AsyncMock(return_value=None)):   # SIGKILL
        router._drain_worker_task.cancel()
        await asyncio.gather(router._drain_worker_task, return_exceptions=True)
    world.tabs.add(sid)
    world.save_tabs()
    world.script, world.sent = None, []
    assert await world.start() == 1


@pytest.mark.asyncio
async def test_a_stop_before_the_turn_started_is_not_a_cut(world):
    """The person stopped it while its process was being retried: the send just ends, with
    no event and no receipt."""
    async def stopped(s):
        return
        yield                                                # an async generator
    world.script = stopped
    sid = "s-stopped-early"
    router = world.new_router()
    async for _ in router.run_conversation(agent_id="default", user_message="hi", session_id=sid,
                                           client_id="local-e", input_origin="person"):
        pass
    world.tabs.add(sid)
    world.save_tabs()
    world.script, world.sent = None, []
    await _quiet(world, sid, closed=False)


@pytest.mark.asyncio
async def test_a_turn_a_shutdown_ended_before_it_started_is_a_cut_one(world):
    from database import db
    waiting_for_cli, killed = asyncio.Event(), asyncio.Event()

    async def cli(s):
        waiting_for_cli.set()
        await killed.wait()
        yield {"type": "error", "code": "SPAWN_FAILED", "message": "killed"}
    world.script = cli
    sid = "s-shut-early"
    router = world.new_router()

    async def turn():
        async for _ in router.run_conversation(agent_id="default", user_message="hi", session_id=sid,
                                               client_id="local-z", input_origin="person"):
            pass
    task = asyncio.create_task(turn())
    await waiting_for_cli.wait()
    await router.disconnect_all()
    killed.set()
    await task
    [row] = [r for r in await db.messages.list_by_session(sid) if r["role"] == "user"]
    assert "not_started" not in row["metadata"]
    world.tabs.add(sid)
    world.save_tabs()
    world.script, world.sent = None, []
    assert await world.start() == 1


@pytest.mark.asyncio
async def test_not_when_the_person_stopped_its_computer_use(world):
    """That Stop ends no turn, so no receipt says it; it holds until they write there."""
    from core import computer_use
    world.mp.setattr("core.computer_use.backends.default_backend", MagicMock())
    sid, other = await world.session(*MID_TOOL), await world.session(*MID_TOOL)
    world.mp.setattr(computer_use, "_CONTROLLER", None)
    computer_use.controller()
    assert await computer_use.user_stop(sid) == sid and await computer_use.user_stop(other) == other
    world.mp.setattr(computer_use, "_CONTROLLER", None)      # the process that knew is gone
    await _quiet(world, sid)
    # their message comes before anything made the controller, and lifts this one only
    computer_use.on_person_message(sid)
    controller = computer_use.controller()
    assert not controller._state(sid).stopped and controller._state(other).stopped
    await controller.on_turn_end(sid)
    assert not controller._state(sid).stopped, "lifted for good, not for one turn"
    # the refusal itself, in the process that never saw the Stop
    assert controller._refused_after_stop(other) and controller._refused_after_stop(sid) is None


@pytest.fixture
def slow_disk(world):
    """The Stop's marker is being written until ``release`` is set."""
    import threading
    from core import computer_use
    writing, release, real = threading.Event(), threading.Event(), computer_use._keep_stop

    def keep(session_id):
        writing.set()
        release.wait(10)
        real(session_id)
    world.mp.setattr(computer_use, "_keep_stop", keep)
    world.mp.setattr("core.computer_use.backends.default_backend", MagicMock())
    world.mp.setattr(computer_use, "_CONTROLLER", None)
    yield SimpleNamespace(cu=computer_use, controller=computer_use.controller(), release=release,
                          written=lambda: asyncio.to_thread(writing.wait, 10))
    release.set()


@pytest.mark.asyncio
async def test_a_computer_use_stop_never_waits_for_the_disk(slow_disk):
    stop = asyncio.create_task(slow_disk.cu.user_stop("s-1"))
    await slow_disk.written()
    assert slow_disk.controller._refused_after_stop("s-1"), "in force while the marker is written"
    slow_disk.release.set()
    assert await stop == "s-1" and slow_disk.cu.is_stopped("s-1")


@pytest.mark.asyncio
async def test_a_message_while_the_stop_is_written_lifts_it(slow_disk):
    stop = asyncio.create_task(slow_disk.cu.user_stop("s-1"))
    await slow_disk.written()
    slow_disk.cu.on_person_message("s-1")
    slow_disk.release.set()
    await stop
    assert not slow_disk.cu.is_stopped("s-1") and slow_disk.controller._refused_after_stop("s-1") is None


@pytest.mark.asyncio
async def test_a_stop_that_names_no_session_is_the_holders_even_if_the_lease_moves(slow_disk):
    lease = {"now": SimpleNamespace(session_id="s-a", app="x")}
    slow_disk.controller.lease_holder = lambda: lease["now"]
    slow_disk.controller.keeper = SimpleNamespace(end=AsyncMock(), lease=None)
    slow_disk.controller._end = AsyncMock()
    stop = asyncio.create_task(slow_disk.cu.user_stop())
    await slow_disk.written()
    lease["now"] = SimpleNamespace(session_id="s-b", app="x")
    slow_disk.release.set()
    assert await stop == "s-a"
    assert slow_disk.cu.is_stopped("s-a") and slow_disk.controller._refused_after_stop("s-a")
    assert not slow_disk.cu.is_stopped("s-b") and slow_disk.controller._refused_after_stop("s-b") is None
    lease["now"] = None
    assert await slow_disk.cu.user_stop() is None


@pytest.mark.asyncio
async def test_a_computer_use_stop_that_cannot_be_checked_holds(world):
    from core import computer_use
    sid = await world.session(*MID_TOOL)
    marker = MagicMock()
    marker.exists.side_effect = PermissionError("denied")
    world.mp.setattr(computer_use, "_stop_marker", lambda s: marker)
    await _quiet(world, sid)


def test_no_agent_lifts_a_computer_use_stop(world):
    from core import computer_use, mcp_declarations as md
    marker = computer_use._stop_marker("s-1")
    assert marker.parent / "**" in md.person_only_paths()
    for command in (f"rm {marker}", f"rm -rf {marker.parent}", f"mv {marker.parent} /tmp/x"):
        assert md.names_person_only_store(command), command
    assert computer_use._stop_marker("../computer_use_switch.json") is None


@pytest.mark.asyncio
async def test_the_first_start_with_this_leaves_a_message_with_no_answer(world):
    """An older version did not record that a message failed before its turn started."""
    sid = await world.session(("user", [T("hello")], None))
    cut = await world.session(*MID_TOOL)
    assert await world.start(looked_before=False) == 1
    assert await world.outcomes(sid) == [] and len(await world.continuations(cut)) == 1


@pytest.mark.asyncio
async def test_not_a_session_the_person_never_wrote_in(world):
    """A Bot, a job, a hidden or judge session: only system messages, or sealed."""
    from core import unattended
    bot = await world.session(*MID_TOOL, person=False)
    session_inputs.record_user_input_parts(bot, "[Bot research] ...", None, "x", origin="system")
    await _quiet(world, bot)
    sealed = await world.session(*MID_TOOL)
    unattended.seal(sealed)
    await _quiet(world, sealed)


@pytest.mark.asyncio
async def test_the_swarm_out_session_is_continued_though_only_the_system_wrote(world):
    """The ToDo the person dispatched there arrives as a system message."""
    sid = await world.session(*MID_TOOL, person=False)
    (world.dir / "open_tabs.json").write_text(json.dumps(
        {"tabs": [{"id": swarm_hub.SWARM_OUT_TAB_ID, "sessionId": sid}]}))
    assert await world.start() == 1


@pytest.mark.asyncio
async def test_not_a_channel_session(world):
    from database import db
    now = await world.session(*MID_TOOL)
    async with db.messages._get_connection() as conn:
        await conn.execute("PRAGMA foreign_keys=OFF")
        await conn.execute(
            "INSERT INTO channel_sessions (id, channel_id, external_chat_id, session_id, agent_id, "
            "created_at, updated_at) VALUES ('cs1', 'c1', 'x', ?, 'default', '2026', '2026')", (now,))
        await conn.commit()
    await _quiet(world, now)
    # one the channel moved on from: its turns still carry the channel's client id
    rotated = await world.session(("user", [T("hi")], {"client_id": "channel:slack:c1:x:1"}), MID_TOOL[1])
    await _quiet(world, rotated)
    peer = await world.session(*MID_TOOL)
    await db.sessions.update(peer, {"user_id": "someone-else"})
    await _quiet(world, peer)


@pytest.mark.asyncio
async def test_a_hives_order_is_not_touched(world):
    order, chat = await world.session(*MID_TOOL), await world.session(*MID_TOOL)
    world.mp.setattr(hive_boot, "order_sessions", lambda ws: [order])
    assert await world.start() == 1
    assert await world.outcomes(order) == [], "core/hive_boot closes it and its dispatcher decides"
    assert len(await world.continuations(chat)) == 1


@pytest.mark.asyncio
async def test_an_order_is_known_by_its_sessions_own_record_too(world):
    """The process died before the order was bound to its session."""
    from database import db
    world.mp.setenv("SWARMAI_MODE", "hive")
    world.mp.setattr("core.hive_workspace._orders", lambda: [])
    for meta in ({"task_repos": [{"url": "https://github.com/o/r"}]}, {"project_agent": {"brain": "B"}}):
        sid = await world.session(*MID_TOOL)
        await db.sessions.update(sid, {"metadata": meta})
        assert await world.start() == 0 and await world.outcomes(sid) == []


@pytest.mark.asyncio
async def test_a_hive_with_an_order_that_does_not_read_continues_nothing(world):
    from core import hive_workspace
    sid = await world.session(*MID_TOOL)
    world.mp.setenv("SWARMAI_MODE", "hive")
    world.mp.setattr(hive_workspace, "_orders", lambda: ["so_1"])
    world.mp.setattr(hive_workspace, "load", lambda ws, wid: None)
    assert await world.start() == 0 and await world.outcomes(sid) == []
    world.mp.setattr(hive_workspace, "load", lambda ws, wid: {"work_id": wid, "session_id": None})
    assert await world.start() == 1, "looked at again once it reads"


def test_only_the_launched_owner_of_the_data_dir_runs():
    ok = {"SWARMAI_MODE": "daemon"}
    assert rc.should_run(True, ok) and rc.should_run(True, {"SWARMAI_MODE": "subprocess"})
    assert not rc.should_run(False, ok), "a second backend would close the live one's turns"
    assert not rc.should_run(True, {})
    assert not rc.should_run(True, {**ok, "SWARMAI_VERIFY_BUILD": "1"})
    assert not rc.should_run(True, {**ok, "SWARMAI_NO_CLI_SWEEP": "1"})


# ── how they are sent ───────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_one_after_another_and_never_without_room_for_the_person(world):
    old = await world.session(*MID_TOOL, minutes=30)
    new = await world.session(*MID_TOOL, minutes=5)
    up, end = {old: asyncio.Event(), new: asyncio.Event()}, {old: asyncio.Event(), new: asyncio.Event()}

    async def slow(s):
        await up[s].wait()                                 # its process starts
        yield {"type": "session_start", "sessionId": s}
        await end[s].wait()
        yield {"type": "result", "subtype": "success"}
    world.script = slow
    room = {"yes": True}
    world.mp.setattr(rc, "_leaves_room", lambda router: room["yes"])
    router = await world.boot()
    task = asyncio.create_task(rc.run(router, _yes))

    async def sent_to() -> list:
        for _ in range(40):
            await asyncio.sleep(0.01)
        return [k["app_session_id"] for k in world.sent]
    assert await sent_to() == [new], "the latest first; there is room, and the next waits for its process"
    room["yes"] = False
    up[new].set()
    assert await sent_to() == [new], "no room for one more after it: it waits for an end"
    end[new].set()
    assert await sent_to() == [new, old]
    up[old].set()
    end[old].set()
    assert await task == 2
    await world.settle()


def test_room_is_one_more_session_than_would_run(monkeypatch):
    from core.resource_monitor import resource_monitor
    asked = []

    def budget(alive_count=0):
        asked.append(alive_count)
        return SimpleNamespace(can_spawn=alive_count < 4)
    monkeypatch.setattr(resource_monitor, "spawn_budget", budget)
    assert rc._leaves_room(SimpleNamespace(alive_count=2)) and not rc._leaves_room(SimpleNamespace(alive_count=3))
    assert asked == [3, 4]


@pytest.mark.asyncio
async def test_a_shutdown_during_the_first_leaves_the_rest_to_the_next_start(world):
    """``/shutdown`` ends what runs while the task is still there: the next one is not sent
    into the ending process, and the state file keeps the identities it saved."""
    first = await world.session(*MID_TOOL, minutes=5)
    second = await world.session(*MID_TOOL, minutes=9)
    going, killed = asyncio.Event(), asyncio.Event()

    async def cli(s):
        going.set()
        await killed.wait()
        return
        yield
    world.script = cli
    router = await world.boot()
    task = asyncio.create_task(rc.run(router, _yes))
    await going.wait()
    unit = router.get_unit(first)
    unit._sdk_session_id = "sdk-first"
    unit._transition(SessionState.IDLE)
    await router.disconnect_all()
    killed.set()
    assert await task == 1
    await world.settle()
    await router.disconnect_all()
    assert json.loads((world.dir / "session_state.json").read_text())[first]["sdk_session_id"] == "sdk-first"
    assert [k["app_session_id"] for k in world.sent] == [first]
    world.script, world.sent = None, []
    assert await world.start() == 1 and world.sent[0]["app_session_id"] == second


@pytest.mark.asyncio
async def test_nothing_is_sent_when_the_server_never_answers(world):
    sid = await world.session(*MID_TOOL)
    router = await world.boot()

    async def never():
        return False
    assert await rc.run(router, never) == 0
    assert world.sent == [] and not rc.waiting(sid)


@pytest.mark.asyncio
async def test_a_failed_send_is_logged_and_not_retried(world, caplog):
    bad, good = await world.session(*MID_TOOL, minutes=5), await world.session(*MID_TOOL, minutes=9)
    real, calls = swarm_hub.send_message, []

    async def send(router, sid, text, **kw):
        calls.append(sid)
        if sid == bad:
            raise swarm_hub.HubSendError("not taken")
        return await real(router, sid, text, **kw)
    world.mp.setattr(swarm_hub, "send_message", send)
    assert await world.start() == 1
    assert calls == [bad, good] and "stays stopped" in caplog.text
    assert await world.outcomes(bad) == ["daemon_stopped"] and not rc.waiting(bad)


@pytest.mark.asyncio
async def test_a_wake_waits_for_the_continuation(world):
    from core import session_pending, swarm_out_wake
    world.mp.setattr(session_pending, "_db_path_override", str(world.dir / "data.db"))
    sid = await world.session(*MID_TOOL)
    router = await world.boot()
    assert await swarm_out_wake._idle(router, sid) is False, "one restart, one turn"
    await rc.run(router, _yes)
    await world.settle()
    assert await swarm_out_wake._idle(router, sid) is True


@pytest.mark.asyncio
async def test_messages_queued_before_the_restart_ride_the_continuation(world):
    from core import session_pending
    world.mp.setattr(session_pending, "_db_path_override", str(world.dir / "data.db"))
    sid = await world.session(*MID_TOOL)
    rid = await world.row(sid, "user", [T("and test it")], datetime.now() - timedelta(minutes=9))
    await session_pending.mark_pending_by_id(sid, rid)
    assert await world.start() == 1
    query = str(world.sent[0]["query_content"])
    assert query.index("and test it") < query.index(rc.MARKER) and rc.QUEUED_NOTE.strip() in query
    assert len(world.sent) == 1 and await session_pending.count_pending(sid) == 0


def test_the_lifespan_plans_before_any_turn_and_sends_once_the_server_answers():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
    plan = src.index("await _restart_continue.plan(")
    assert src.index("_bjson_written = write_backend_json(") < plan
    assert src.index("_restart_continue.should_run(bool(_bjson_written))") < plan
    for starter in ("_deferred_services_startup())", "            _run_inprocess_scheduler(),", "_swarm_out_refresh_loop()",
                    "_attention_auto_loop(", "_bots_timer_loop(", "run_bridge_loop()"):
        assert plan < src.index(starter), starter
    assert "_restart_continue.run(session_registry.session_router, _server_answers)" in src
    assert "_restart_continue_task.cancel()" in src
