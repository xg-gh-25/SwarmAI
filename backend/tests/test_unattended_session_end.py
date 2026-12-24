"""However an unattended run ends, its session ends with it (core/unattended.py).

``run_unattended`` used to leave ``SessionRouter.run_conversation`` at the turn's
``result`` (or ``error``) event. The turn moves its unit STREAMING → IDLE after that
event, so the unit stayed STREAMING with its CLI alive until the output-liveness watchdog
killed it 600 s later. Each test forces one ending and checks the same thing: the unit is
COLD and its CLI process is gone when the run returns.

Real: the router, the SessionUnit, the stream reader, the orchestrator, the prompt board
and a child process standing in for the CLI (``cat``: it exits when its stdin closes, as
the CLI does). Fake: the SDK client that feeds the CLI's frames.
"""
from __future__ import annotations

import asyncio
import os
import threading
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio
from claude_agent_sdk import ClaudeAgentOptions
from claude_agent_sdk._internal.message_parser import parse_message

from core import session_events, session_registry, unattended
from core.permission_manager import permission_manager
from core.session_router import SessionRouter
from core.session_unit import SessionState, SessionUnit
from core.unattended import READ_TOOLS, ReadScope

SDK_ID = "sdk-unattended-1"
#: hang guard of a test: far below the watchdog's 600 s, so a run that needs it fails here
PROMPT_S = 20


def _sys(state: str) -> dict:
    return {"type": "system", "subtype": "session_state_changed", "state": state,
            "session_id": SDK_ID}


def _init() -> dict:
    return {"type": "system", "subtype": "init", "session_id": SDK_ID, "cwd": "/",
            "tools": [], "mcp_servers": [], "model": "m", "permissionMode": "default"}


def _assistant(text: str) -> dict:
    return {"type": "assistant", "parent_tool_use_id": None, "session_id": SDK_ID,
            "message": {"role": "assistant", "content": [{"type": "text", "text": text}],
                        "model": "m"}}


def _result(subtype: str = "success", is_error: bool = False, text: str = "") -> dict:
    return {"type": "result", "subtype": subtype, "is_error": is_error,
            "duration_ms": 10, "duration_api_ms": 5, "num_turns": 1,
            "session_id": SDK_ID, "total_cost_usd": 0.01, "result": text,
            "usage": {"input_tokens": 7, "output_tokens": 3}}


OPENING = [_sys("running"), _init(), _assistant("the answer")]
FRAMES = {
    "result": [*OPENING, _result(), _sys("idle")],
    "error": [*OPENING, _result("error_during_execution", True,
                                "API Error: 400 invalid_request_error: not allowed"), _sys("idle")],
    "hang": OPENING,       # the model never finishes
    "silent": [_sys("running")],
    "not taken": [_sys("running"), _sys("idle")],
    "question": OPENING,   # then a prompt opens on the board
    "approval": OPENING,
}


class FakeClient:
    """The SDK client over a queue of CLI frames; *how* says what the turn does."""

    def __init__(self, cli: "FakeCli", proc) -> None:
        self.q: asyncio.Queue = asyncio.Queue()
        self.cli = cli
        # what a graceful close reaches for (SessionUnit._close_cli_gracefully)
        self._transport = SimpleNamespace(_process=proc, end_input=self._end_input)
        self.proc = proc

    async def _end_input(self) -> None:
        self.proc.stdin.close()

    async def receive_messages(self):
        while True:
            item = await self.q.get()
            msg = parse_message(item)
            if msg is not None:
                yield msg

    async def query(self, prompt, session_id="default"):
        if not isinstance(prompt, str):
            async for _ in prompt:
                pass
        for f in FRAMES[self.cli.how]:
            self.q.put_nowait(f)
        if self.cli.how in ("question", "approval"):
            self.cli.open_prompt()
        self.cli.asked.set()

    async def interrupt(self):
        self.cli.interrupts += 1
        if self.cli.interrupt_fails:
            raise RuntimeError("the control channel is gone")
        for f in (_result("error_during_execution", True), _sys("idle")):
            self.q.put_nowait(f)


class FakeCli:
    """``_ClaudeClientWrapper`` at the subprocess boundary: each spawn is a real child
    process with a FakeClient in front of it."""

    def __init__(self, router: SessionRouter) -> None:
        self.router = router
        self.how = "result"
        self.interrupts = 0
        self.interrupt_fails = False
        self.procs: list = []
        self.asked = asyncio.Event()
        self.waiters: list[asyncio.Task] = []

    def __call__(self, options=None):
        wrapper = SimpleNamespace(pid=None, client=None)

        async def enter():
            proc = await asyncio.create_subprocess_exec(
                "cat", stdin=asyncio.subprocess.PIPE, start_new_session=True)
            self.procs.append(proc)
            wrapper.pid = proc.pid
            wrapper.client = FakeClient(self, proc)
            return wrapper.client
        wrapper.__aenter__ = enter

        async def leave(*_exc):             # the SDK's close: stdin EOF
            wrapper.client.proc.stdin.close()
        wrapper.__aexit__ = leave
        return wrapper

    @property
    def unit(self) -> SessionUnit:
        (unit,) = self.router._units.values()
        return unit

    def open_prompt(self) -> None:
        """What the ask-question gate and the approval gate do: publish and wait."""
        sid = self.unit.session_id
        if self.how == "question":
            from core.ask_question_manager import ask_question_manager
            item = {"kind": "ask_user_question", "tool_use_id": "tu-1",
                    "questions": [{"question": "Which one?", "options": []}]}
            wait = ask_question_manager.wait_for_answer("tu-1")
        else:
            item = {"requestId": "req-1", "sessionId": sid, "toolName": "Bash",
                    "toolInput": {"command": "sudo true"}, "reason": "r"}
            permission_manager.store_pending_request(
                {"id": "req-1", "session_id": sid, "status": "pending"})
            wait = permission_manager.wait_for_permission_decision("req-1")
        self.waiters.append(asyncio.ensure_future(wait))

        async def publish():
            while not self.unit._content_emitted:   # the model called the tool after its text
                await asyncio.sleep(0.01)
            permission_manager.publish_prompt(sid, item)
        self.waiters.append(asyncio.ensure_future(publish()))

    def assert_ended(self) -> None:
        assert self.unit.state == SessionState.COLD, self.unit.state
        assert self.unit.pid is None
        for proc in self.procs:
            with pytest.raises(ProcessLookupError):
                os.kill(proc.pid, 0)
        assert not self.router.is_busy(self.unit.session_id)


@pytest_asyncio.fixture(loop_scope="function")
async def cli(monkeypatch):
    pb = MagicMock()

    async def options(**_kw):
        opts = ClaudeAgentOptions()
        opts.system_prompt = "test"
        return opts
    pb.build_options = options
    router = SessionRouter(prompt_builder=pb, config=None)
    fake = FakeCli(router)

    async def cfg(_agent_id):
        return {"id": "default", "model": "m"}
    monkeypatch.setattr("core.agent_defaults.build_agent_config", cfg)
    monkeypatch.setattr("core.claude_environment._ClaudeClientWrapper", fake)
    monkeypatch.setattr("core.resource_monitor.resource_monitor.spawn_budget",
                        lambda **_k: SimpleNamespace(can_spawn=True))
    monkeypatch.setattr(session_registry, "session_router", router, raising=False)
    yield fake
    for unit in router._units.values():
        reader = getattr(unit, "_stream_reader", None)
        if reader is not None:
            reader.close()
        await unit.kill()
    await router.disconnect_all()
    for proc in fake.procs:
        if proc.returncode is None:
            proc.kill()
        await proc.wait()
    for t in fake.waiters:
        t.cancel()
    await asyncio.gather(*fake.waiters, return_exceptions=True)
    # the state publishes (core/session_state.publish) read the DB in tasks of their own
    pubs = [t for t in asyncio.all_tasks()
            if not t.done() and "publish" in getattr(t.get_coro(), "__qualname__", "")]
    if pubs:
        await asyncio.wait(pubs, timeout=2)
    from database.sqlite import close_loop_pools
    await close_loop_pools()


async def _run(**kw):
    return await asyncio.wait_for(unattended.run_unattended("do it", preamble="", **kw), PROMPT_S)


async def test_a_finished_run_closes_its_session_with_its_whole_record(cli, monkeypatch):
    from core import usage_accounting
    from database import db
    spent: list = []
    monkeypatch.setattr(usage_accounting, "record_sync", lambda rows: spent.extend(rows))
    run = await _run()
    assert run.stopped is None and run.text == "the answer"
    cli.assert_ended()
    assert cli.interrupts == 0, "a turn that ended on its own is not stopped"
    assert cli.procs[0].returncode == 0, "an idle CLI is closed, not killed"
    assert [r["session_id"] if isinstance(r, dict) else r.session_id for r in spent] == [run.session_id]
    rows = await db.messages.list_by_session_paginated(run.session_id, limit=20)
    blocks = [b.get("type") for r in rows if r["role"] == "assistant" for b in r["content"]]
    assert "turn_outcome" in blocks and "turn_stop" not in blocks, blocks


async def test_an_errored_run_closes_its_session(cli):
    cli.how = "error"
    run = await _run()
    assert run.stopped == "error" and run.detail
    assert run.text == "the answer"
    cli.assert_ended()
    assert cli.interrupts == 0


@pytest.mark.parametrize("how", ["question", "approval"])
async def test_a_run_that_waits_on_a_person_closes_its_session(cli, how):
    cli.how = how
    run = await _run()
    assert run.stopped == how and run.text == "the answer"
    cli.assert_ended()
    assert permission_manager.open_prompts(run.session_id) == []


@pytest.mark.parametrize("interrupt_fails", [False, True])
async def test_the_callers_own_timeout_closes_the_session(cli, interrupt_fails):
    cli.how = "hang"
    cli.interrupt_fails = interrupt_fails
    began = time.monotonic()
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(unattended.run_unattended("do it", preamble=""), 1.0)
    assert time.monotonic() - began < PROMPT_S
    assert cli.interrupts == 1
    cli.assert_ended()


async def test_a_cancelled_run_closes_its_session(cli):
    cli.how = "hang"
    task = asyncio.create_task(unattended.run_unattended(
        "do it", preamble="", tools=READ_TOOLS, sealed=True,
        read_scope=ReadScope(roots=("/r",), workspace="/")))
    await asyncio.wait_for(cli.asked.wait(), PROMPT_S)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    cli.assert_ended()
    assert unattended.is_sealed(cli.unit.session_id)
    assert unattended._READS == {}


async def test_a_second_cancel_does_not_stop_the_close(cli):
    cli.how = "hang"
    task = asyncio.create_task(unattended.run_unattended("do it", preamble=""))
    await asyncio.wait_for(cli.asked.wait(), PROMPT_S)
    task.cancel()
    for _ in range(500):
        if unattended._CLOSING:
            break
        await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.wait_for(asyncio.gather(*unattended._CLOSING), PROMPT_S)
    cli.assert_ended()


async def test_a_callers_failing_callback_closes_the_session(cli):
    cli.how = "hang"

    def boom(_sid):
        raise RuntimeError("the record could not be written")
    with pytest.raises(RuntimeError, match="record could not"):
        await _run(on_session=boom)
    cli.assert_ended()


async def test_a_stop_that_raises_still_closes_the_session(cli, monkeypatch):
    cli.how = "hang"

    async def boom(_self, _sid):
        raise RuntimeError("the receipt could not be written")
    monkeypatch.setattr(SessionRouter, "interrupt_session", boom)
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(unattended.run_unattended("do it", preamble=""), 1.0)
    cli.assert_ended()


async def test_a_failure_after_the_result_keeps_the_answer(cli, monkeypatch):
    real = SessionRouter.run_conversation

    async def then_fails(self, **kw):
        async for ev in real(self, **kw):
            yield ev
            if ev.get("type") == "result":
                raise RuntimeError("the turn's bookkeeping failed")
    monkeypatch.setattr(SessionRouter, "run_conversation", then_fails)
    run = await _run()
    assert run.stopped is None and run.text == "the answer"
    cli.assert_ended()


async def test_a_run_that_got_no_slot_does_not_start_later(cli, monkeypatch):
    """A message that times out waiting for a slot is queued, and the next free slot
    delivers it, on the default agent's config. A run's is not: its tools, scope and seal
    are on the config it carries, and nobody would read the turn."""
    from database import db

    async def full(_self, _unit):
        return "timeout"
    monkeypatch.setattr(SessionRouter, "_acquire_slot", full)
    run = await _run()
    assert run.stopped == "error"
    assert await db.messages.list_by_session_paginated(run.session_id, limit=5) == []
    assert run.session_id not in cli.router._awaiting_slot
    assert cli.procs == []
    cli.assert_ended()


async def test_a_message_the_person_queued_meanwhile_is_answered(cli, monkeypatch):
    """The person opens the running session and writes: the message waits for the run's
    turn, and the end of the run neither drops it nor leaves it unanswered."""
    from core import session_pending
    cli.how = "hang"
    task = asyncio.create_task(unattended.run_unattended("do it", preamble=""))
    await asyncio.wait_for(cli.asked.wait(), PROMPT_S)
    sid, client = cli.unit.session_id, cli.unit._client
    got = [ev async for ev in cli.router.run_conversation(
        agent_id="default", user_message="and this?", session_id=sid, steer=False,
        input_origin="person", client_id="person-1")]
    assert any(ev.get("queued") for ev in got), got
    hub = session_events.hub()
    dropped_under: list = []
    drop = hub.drop_session
    monkeypatch.setattr(hub, "drop_session", lambda s: (
        dropped_under.append(hub.open_turn_id(s)), drop(s)))
    cli.asked.clear()
    cli.how = "result"
    for f in (_result(), _sys("idle")):       # the run's own turn ends
        client.q.put_nowait(f)
    run = await asyncio.wait_for(task, PROMPT_S)
    assert run.stopped is None and run.text == "the answer"
    assert cli.interrupts == 0
    await asyncio.wait_for(cli.asked.wait(), PROMPT_S)
    for _ in range(500):
        if await session_pending.count_pending(sid) == 0 and not cli.router.is_busy(sid):
            break
        await asyncio.sleep(0.01)
    assert await session_pending.count_pending(sid) == 0
    assert cli.unit.state == SessionState.IDLE, "their turn ran to its end"
    assert [t for t in dropped_under if t] == [], "their turn's claim was dropped under it"


async def test_a_turn_the_person_started_is_not_ended_with_a_cancelled_run(cli, monkeypatch):
    """The run is cancelled in its turn's bookkeeping, when the turn is over; the person's
    turn is running by the time the session is closed."""
    booking = asyncio.Event()

    async def slow_outcome(self, *_a):
        booking.set()
        await asyncio.sleep(PROMPT_S)
    monkeypatch.setattr(SessionRouter, "_write_turn_outcome", slow_outcome)

    asked = unattended._open_turn

    def then_their_turn_starts(router, sid):
        found = asked(router, sid)
        cli.unit._transition(SessionState.STREAMING)
        return found
    monkeypatch.setattr(unattended, "_open_turn", then_their_turn_starts)
    task = asyncio.create_task(unattended.run_unattended("do it", preamble=""))
    await asyncio.wait_for(booking.wait(), PROMPT_S)
    monkeypatch.setattr(SessionRouter, "_write_turn_outcome", AsyncMock(return_value=None))
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert cli.interrupts == 0
    assert cli.unit.state == SessionState.STREAMING and cli.procs[0].returncode is None


@pytest.mark.parametrize("cancelled", [False, True])
async def test_a_message_the_cli_did_not_take_does_not_start_later(cli, monkeypatch, cancelled):
    """The CLI goes idle without taking the message. A chat message is queued then and the
    turn's own end delivers it at once; a run's is not, also when the run is cancelled as
    the router hands it back."""
    from core import session_pending
    cli.how = "not taken"
    turns: list = []
    real = cli.router.run_conversation

    def run_conversation(**kw):
        turns.append(kw)
        return real(**kw)
    cli.router.run_conversation = run_conversation
    task = asyncio.create_task(_run())
    if cancelled:
        back = asyncio.Event()

        async def slow(self, *_a, **_k):
            back.set()
            await asyncio.sleep(PROMPT_S)
        monkeypatch.setattr(SessionRouter, "_hand_back_send", slow)
        await asyncio.wait_for(back.wait(), PROMPT_S)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    else:
        assert (await task).stopped == "error"
    await asyncio.sleep(0.5)                       # what the drain needs to start it
    assert len(turns) == 1, turns[1:]
    assert await session_pending.count_pending(cli.unit.session_id) == 0
    cli.assert_ended()


async def test_a_cancel_inside_a_teardown_leaves_no_process(cli, monkeypatch):
    """The unit is DEAD and its CLI not killed yet when the cancel lands."""
    cli.how = "hang"
    dead = asyncio.Event()
    real = SessionUnit._force_kill

    async def slow(self, graceful=False):
        if not dead.is_set():
            dead.set()
            await asyncio.sleep(PROMPT_S)
        await real(self, graceful=graceful)
    monkeypatch.setattr(SessionUnit, "_force_kill", slow)

    async def retried(self, _content):
        await self._parent._crash_to_cold_async()
        yield {}
    from core.streaming_orchestrator import StreamingOrchestrator
    monkeypatch.setattr(StreamingOrchestrator, "stream_query", retried)
    task = asyncio.create_task(unattended.run_unattended("do it", preamble=""))
    await asyncio.wait_for(dead.wait(), PROMPT_S)
    assert cli.unit.state == SessionState.DEAD and cli.procs[0].returncode is None
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    cli.assert_ended()


async def test_a_cancel_inside_an_adoption_leaves_no_process(cli, monkeypatch):
    """A resumed spawn writes its provenance after the unit took the CLI."""
    adopting, go_on = asyncio.Event(), threading.Event()
    loop = asyncio.get_running_loop()

    def slow(_sid, kind, *_a, **_k):
        if kind != "resume":
            return
        loop.call_soon_threadsafe(adopting.set)
        go_on.wait(PROMPT_S)
    monkeypatch.setattr("core.session_inputs.record_session_input", slow)

    async def options(**_kw):
        return ClaudeAgentOptions(system_prompt="test", resume="sdk-before")
    cli.router._prompt_builder.build_options = options
    task = asyncio.create_task(unattended.run_unattended("do it", preamble=""))
    try:
        await asyncio.wait_for(adopting.wait(), PROMPT_S)
        assert cli.procs[0].returncode is None
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        go_on.set()
    cli.assert_ended()


@pytest.mark.early_spawn
async def test_a_cancel_before_the_send_closes_the_early_cli(cli, monkeypatch):
    """The CLI starts while the turn's recall runs; the cancel lands in the recall, so no
    send ever adopts it (its own window would close it after 60 s)."""
    recalling = asyncio.Event()

    async def slow(*_a, **_k):
        while not cli.procs:
            await asyncio.sleep(0.01)
        recalling.set()
        await asyncio.sleep(PROMPT_S)
    monkeypatch.setattr("core.session_router._maybe_inject_recall", slow)
    task = asyncio.create_task(unattended.run_unattended("do it", preamble=""))
    await asyncio.wait_for(recalling.wait(), PROMPT_S)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.wait_for(cli.procs[0].wait(), 5)
    cli.assert_ended()


async def test_a_run_whose_message_could_not_be_stored_is_closed_too(cli, monkeypatch):
    """No receipt names the session then; the run knows its id without one."""
    from database import db

    async def boom(*_a, **_k):
        raise RuntimeError("disk full")
    monkeypatch.setattr(db.messages, "put", boom)
    cli.how = "silent"
    task = asyncio.create_task(unattended.run_unattended("do it", preamble=""))
    await asyncio.wait_for(cli.asked.wait(), PROMPT_S)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    cli.assert_ended()


async def test_the_shutdown_closes_a_unit_whose_teardown_was_cut_short(cli):
    """DEAD with its CLI still running: the shutdown goes by the process, not the state."""
    cli.how = "hang"
    turn = asyncio.create_task(unattended.run_unattended("do it", preamble=""))
    await asyncio.wait_for(cli.asked.wait(), PROMPT_S)
    cli.unit._transition(SessionState.DEAD)
    await cli.router.disconnect_all()
    await asyncio.wait_for(cli.procs[0].wait(), 5)
    await asyncio.wait_for(asyncio.gather(turn, return_exceptions=True), PROMPT_S)
    cli.assert_ended()
