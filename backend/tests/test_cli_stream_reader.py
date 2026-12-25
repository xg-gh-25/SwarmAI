"""Tests for core.cli_stream_reader: one consumer of the CLI's SDK stream per subprocess.

The fixtures under tests/fixtures/cli_stream/ are frames recorded from the real Claude
CLI through the SDK (bare client, replay-user-messages on, session-state events on),
reduced to the fields the reader reads. ``_marker`` lines record the moment the
recording client wrote its second user message; tests register the claim at that
point. Frames are parsed with the SDK's own parser, so the reader sees exactly the
Message objects a live session produces.

Properties covered (design: Knowledge/Designs/2026-10-20-continuous-cli-stream-reader-design.md):
- the reader consumes the stream with no turn in progress, so a later control
  request is never blocked behind unconsumed frames (I1);
- a claimed turn yields only its own frames and ends at its own ResultMessage (I2);
- a turn nobody claimed goes to the injected callback;
- a claim that a task notification raced is transferred at its echo;
- quiescence follows the CLI's session state (I3); the reader's end or error
  reaches the open turn and every later claim (I4);
- a background task with no end frame stops counting past its silence cap, while
  one that keeps showing signs of life keeps counting (B1, settable awake clock);
  the end-status list is the registry's (B2).
"""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import pytest
from claude_agent_sdk import ResultMessage, SystemMessage, UserMessage
from claude_agent_sdk._internal.message_parser import parse_message

from core.cli_stream_reader import (
    CliStreamEnded, CliStreamReader, MessageNotConsumed, TurnAbandoned, is_turn_abandoned,
)

FIX = Path(__file__).parent / "fixtures" / "cli_stream"
U1 = "00000000-0000-4000-8000-000000000001"
U2 = "00000000-0000-4000-8000-000000000002"
U3 = "00000000-0000-4000-8000-000000000003"


def _frames(name: str) -> list[dict]:
    return [json.loads(ln) for ln in (FIX / f"{name}.jsonl").read_text().splitlines() if ln.strip()]


class FakeClient:
    """receive_messages() over a queue the test feeds (None = end of stream)."""

    def __init__(self) -> None:
        self.q: asyncio.Queue = asyncio.Queue()
        self.consumed = 0

    async def receive_messages(self):
        while True:
            item = await self.q.get()
            if item is None:
                return
            if isinstance(item, BaseException):
                raise item
            self.consumed += 1
            msg = parse_message(item)
            if msg is not None:
                yield msg

    def feed(self, frames: list[dict]) -> None:
        for f in frames:
            if "_marker" not in f:
                self.q.put_nowait(f)


async def _settle(client: FakeClient) -> None:
    """Wait until the reader has taken every fed frame (bounded by wall time, not
    a tick count: a loaded test machine schedules the reader late)."""
    deadline = asyncio.get_running_loop().time() + 2.0
    while not client.q.empty() and asyncio.get_running_loop().time() < deadline:
        await asyncio.sleep(0.005)
    for _ in range(5):
        await asyncio.sleep(0)


def _split(frames: list[dict]) -> tuple[list[dict], list[dict]]:
    """Frames before and after the first ``_marker`` line."""
    for i, f in enumerate(frames):
        if "_marker" in f:
            return frames[:i], frames[i + 1:]
    return frames, []


def _until_result(frames: list[dict]) -> list[dict]:
    """Frames up to and including the first ResultMessage."""
    i = next(i for i, f in enumerate(frames) if f.get("type") == "result")
    return frames[:i + 1]


def _split_at_first_idle(frames: list[dict]) -> tuple[list[dict], list[dict]]:
    """Frames up to the CLI's first idle report, and the rest: the moment the send gate
    opens, before the background task's notification (the real race)."""
    i = next(i for i, f in enumerate(frames)
             if f.get("subtype") == "session_state_changed" and f.get("state") == "idle")
    rest = [f for f in frames[i + 1:] if "_marker" not in f]
    return frames[:i + 1], rest


async def _drain(ts) -> list:
    out = []
    async for m in ts:
        out.append(m)
    return out


def _texts(msgs) -> list[str]:
    out = []
    for m in msgs:
        for b in getattr(m, "content", None) or []:
            t = getattr(b, "text", None)
            if t:
                out.append(t)
    return out


def _reader(client, injected=None, idle=None):
    return CliStreamReader(
        client, "sess-1",
        on_injected=(injected.append if injected is not None else None),
        on_idle=(lambda: idle.append(1)) if idle is not None else None,
    )


# ── I1: consumed with no turn in progress ─────────────────────────────────


async def test_stream_is_consumed_with_no_turn_in_progress():
    """All 59 frames of a session with a CLI-initiated turn are read although no
    claim exists for the second turn: nothing parks in the SDK buffer (the stall)."""
    c = FakeClient()
    injected: list = []
    r = _reader(c, injected)
    r.start()
    first = r.claim(U1, "human")
    frames = _frames("idle_notification")
    c.feed(frames)
    await _settle(c)
    assert c.consumed == len(frames)
    got = await asyncio.wait_for(_drain(first), 1)
    assert isinstance(got[-1], ResultMessage) and got[-1].result == "STARTED"
    assert len(injected) == 1
    inj = await asyncio.wait_for(_drain(injected[0]), 1)
    assert isinstance(inj[-1], ResultMessage) and inj[-1].result == "NOTIFIED"
    assert inj[-1].origin["kind"] == "task-notification"
    r.close()


async def test_more_than_100_frames_with_no_consumer_are_all_read():
    """The SDK buffer holds 100 frames; the reader must keep reading past it while
    the injected stream has no consumer yet (its frames wait in the stream)."""
    c = FakeClient()
    injected: list = []
    r = _reader(c, injected)
    r.start()
    c.feed([{"type": "system", "subtype": "init", "session_id": "S", "cwd": "/", "tools": [],
             "mcp_servers": [], "model": "m", "permissionMode": "default"}])
    c.feed([{"type": "system", "subtype": "thinking_tokens", "session_id": "S"}] * 150)
    await _settle(c)
    assert c.consumed == 151
    assert len(injected) == 1
    r.close()


# ── I2: a claimed turn gets only its own frames ───────────────────────────


async def test_claimed_turn_ends_at_its_own_result_not_an_injected_one():
    """A CLI-initiated text-only turn finishing before the user's next turn must not
    end that next turn (the stale-result shift of receive_response)."""
    c = FakeClient()
    injected: list = []
    idle: list = []
    r = _reader(c, injected, idle)
    r.start()
    first = r.claim(U1, "human")
    c.feed(_frames("idle_notification"))
    await _settle(c)
    await asyncio.wait_for(_drain(first), 1)
    assert r.quiescent
    second = r.claim(U2, "human")
    assert not r.quiescent  # a claim is waiting: the CLI is about to run it
    c.feed([
        {"type": "system", "subtype": "session_state_changed", "state": "running", "session_id": "S"},
        {"type": "system", "subtype": "init", "session_id": "S", "cwd": "/", "tools": [],
         "mcp_servers": [], "model": "m", "permissionMode": "default"},
        {"type": "user", "uuid": U2, "session_id": "S", "parent_tool_use_id": None,
         "message": {"role": "user", "content": "two"}},
        {"type": "assistant", "session_id": "S", "parent_tool_use_id": None,
         "message": {"role": "assistant", "model": "m", "content": [{"type": "text", "text": "TWO"}]}},
        {"type": "result", "subtype": "success", "session_id": "S", "is_error": False, "num_turns": 1,
         "result": "TWO", "duration_ms": 1, "duration_api_ms": 1, "total_cost_usd": 0},
        {"type": "system", "subtype": "session_state_changed", "state": "idle", "session_id": "S"},
    ])
    got = await asyncio.wait_for(_drain(second), 1)
    assert _texts(got) == ["TWO"]
    assert not any(isinstance(m, UserMessage) and m.uuid == U2 for m in got)  # echo swallowed
    assert any(isinstance(m, SystemMessage) and m.subtype == "init" for m in got)
    assert r.quiescent and idle
    r.close()


async def test_compact_claim_owns_its_turn_although_the_echo_comes_last():
    c = FakeClient()
    r = _reader(c, [])
    r.start()
    before, after = _split(_frames("compact"))
    first = r.claim(U1, "human")
    c.feed(before)
    await _settle(c)
    await asyncio.wait_for(_drain(first), 1)
    comp = r.claim(U3, "compact")
    c.feed(after)
    got = await asyncio.wait_for(_drain(comp), 1)
    assert any(isinstance(m, SystemMessage) and m.subtype == "compact_boundary" for m in got)
    assert isinstance(got[-1], ResultMessage)
    r.close()


async def test_notification_inside_a_user_turn_stays_in_that_turn():
    """agent_in_turn: the background agent finished while the user turn was still
    running; the CLI folded the notification into that turn (one result)."""
    c = FakeClient()
    injected: list = []
    r = _reader(c, injected)
    r.start()
    first = r.claim(U1, "human")
    c.feed(_frames("agent_in_turn"))
    got = await asyncio.wait_for(_drain(first), 1)
    assert "STARTED\n\nAGENTDONE" in _texts(got)
    assert injected == []
    assert r.background_tasks == frozenset()
    r.close()


# ── the notification race: transfer at the echo ──────────────────────────


async def test_raced_claim_is_transferred_at_its_echo():
    """race_fold: the user message was written after the task notification; the CLI
    folded it into the injected turn. The turn opens provisional (injected), and the
    echo hands it — buffered frames included — to the claimant."""
    c = FakeClient()
    injected: list = []
    r = _reader(c, injected)
    r.start()
    before, after = _split_at_first_idle(_frames("race_fold"))
    first = r.claim(U1, "human")
    c.feed(before)
    await _settle(c)
    await asyncio.wait_for(_drain(first), 1)
    assert r.quiescent  # the send gate is open: the notification has not arrived yet
    second = r.claim(U2, "human")
    c.feed(after)
    got = await asyncio.wait_for(_drain(second), 1)
    assert isinstance(got[-1], ResultMessage)
    assert "NOTIFIED\n\nHUMAN2" in _texts(got)
    assert any(isinstance(m, SystemMessage) and m.subtype == "init" for m in got)
    assert len(injected) == 1 and injected[0].transferred
    assert await asyncio.wait_for(_drain(injected[0]), 1) == []
    r.close()


async def test_echo_after_the_sink_started_is_shared_not_stolen():
    c = FakeClient()
    injected: list = []
    r = _reader(c, injected)
    r.start()
    before, after = _split_at_first_idle(_frames("race_fold"))
    first = r.claim(U1, "human")
    c.feed(before)
    await _settle(c)
    await asyncio.wait_for(_drain(first), 1)
    assert r.quiescent  # the send gate is open: the notification has not arrived yet
    second = r.claim(U2, "human")
    # feed up to (not including) the echo, start the sink, then the rest
    cut = next(i for i, f in enumerate(after) if f.get("uuid") == U2)
    c.feed(after[:cut])
    await _settle(c)
    assert len(injected) == 1 and r.start_sink(injected[0])
    c.feed(after[cut:])
    sink, mine = await asyncio.wait_for(asyncio.gather(_drain(injected[0]), _drain(second)), 1)
    assert isinstance(sink[-1], ResultMessage) and isinstance(mine[-1], ResultMessage)
    assert sink[-1] is mine[-1]
    assert "NOTIFIED\n\nHUMAN2" in _texts(mine)
    r.close()


async def test_start_sink_refuses_a_transferred_stream():
    c = FakeClient()
    injected: list = []
    r = _reader(c, injected)
    r.start()
    before, after = _split_at_first_idle(_frames("race_fold"))
    first = r.claim(U1, "human")
    c.feed(before)
    await _settle(c)
    await asyncio.wait_for(_drain(first), 1)
    assert r.quiescent  # the send gate is open: the notification has not arrived yet
    second = r.claim(U2, "human")
    c.feed(after)
    await asyncio.wait_for(_drain(second), 1)
    assert r.start_sink(injected[0]) is False
    r.close()


# ── I3: quiescence ────────────────────────────────────────────────────────


async def test_task_notification_makes_the_cli_not_quiescent_until_idle():
    c = FakeClient()
    r = _reader(c, [])
    r.start()
    first = r.claim(U1, "human")
    frames = _frames("idle_notification")
    # the terminal task_updated is the first sign the task finished (it precedes the
    # task_notification); a non-terminal update must not end quiescence
    cut = next(i for i, f in enumerate(frames) if f.get("subtype") == "task_updated")
    assert frames[cut]["patch"]["status"] == "completed"
    c.feed(frames[:cut])
    c.feed([{**frames[cut], "patch": {"status": "running"}}])
    await _settle(c)
    await asyncio.wait_for(_drain(first), 1)
    assert r.quiescent
    assert r.background_tasks  # the background sleep is still running
    c.feed(frames[cut:cut + 1])
    await _settle(c)
    assert not r.quiescent
    assert r.background_tasks == frozenset()
    c.feed(frames[cut + 1:])
    await _settle(c)
    assert r.quiescent
    r.close()


async def test_without_session_state_frames_a_result_counts_as_idle():
    """An older CLI that never emits session_state_changed: the result is all there is."""
    c = FakeClient()
    r = _reader(c, [])
    r.start()
    first = r.claim(U1, "human")
    c.feed([f for f in _until_result(_frames("compact")) if f.get("subtype") != "session_state_changed"])
    await asyncio.wait_for(_drain(first), 1)
    await _settle(c)
    assert r.quiescent
    r.close()


# ── I4: no claim or open turn outlives the stream ─────────────────────────


async def test_stream_error_reaches_the_open_turn_and_later_claims():
    c = FakeClient()
    r = _reader(c, [])
    r.start()
    first = r.claim(U1, "human")
    c.feed(_frames("compact")[:7])
    await _settle(c)
    c.q.put_nowait(RuntimeError("cli died"))
    with pytest.raises(RuntimeError, match="cli died"):
        await asyncio.wait_for(_drain(first), 1)
    with pytest.raises(RuntimeError, match="cli died"):
        r.claim(U2, "human")


async def test_end_of_stream_ends_a_waiting_claim_as_an_ended_stream():
    """EOF = the subprocess is gone: the claim ends like receive_response did (no
    result, no exception), so the orchestrator's end-of-stream / retry path runs; the
    reader is dead, quiescent, reports it once and refuses later claims."""
    c = FakeClient()
    errors: list = []
    r = CliStreamReader(c, "sess-1", on_error=lambda: errors.append(1))
    r.start()
    waiting = r.claim(U1, "human")
    c.q.put_nowait(None)
    assert await asyncio.wait_for(_drain(waiting), 1) == []
    assert r.dead and r.quiescent and errors == [1]
    assert not is_turn_abandoned(r.error)
    with pytest.raises(CliStreamEnded):
        r.claim(U2, "human")


async def test_a_dead_stream_drops_its_background_tasks():
    c = FakeClient()
    r = _reader(c, [])
    r.start()
    started = next(f for f in _frames("idle_notification") if f.get("subtype") == "task_started")
    c.feed([started])
    await _settle(c)
    assert r.background_tasks
    c.q.put_nowait(None)
    await _settle(c)
    await asyncio.sleep(0.01)
    assert r.dead and r.background_tasks == frozenset()


async def test_close_is_not_a_dead_stream():
    c = FakeClient()
    errors: list = []
    r = CliStreamReader(c, "sess-1", on_error=lambda: errors.append(1))
    r.start()
    await _settle(c)
    r.close()
    await asyncio.sleep(0.01)
    assert not r.dead and errors == []
    assert is_turn_abandoned(r.error)


async def test_a_claim_marked_at_the_gate_does_not_take_a_later_notification_turn():
    """A task finished between the gate and the write: the CLI's own turn goes to the
    sink, and the claim keeps waiting for its own (or its echo)."""
    c = FakeClient()
    injected: list = []
    r = _reader(c, injected)
    r.start()
    mark = r.notif_count  # what the gate saw
    notif = next(f for f in _frames("idle_notification") if f.get("subtype") == "task_notification")
    c.feed([notif])
    await _settle(c)
    claim = r.claim(U2, "human", notif_mark=mark)
    c.feed([{"type": "system", "subtype": "init", "session_id": "S", "cwd": "/", "tools": [],
             "mcp_servers": [], "model": "m", "permissionMode": "default"}])
    await _settle(c)
    assert len(injected) == 1 and not claim.closed


async def test_idle_after_a_cli_turn_keeps_a_claim_the_cli_takes_next():
    """The CLI ran its own turn first and went idle before reading our message: the
    claim must survive that idle and own the turn the CLI runs for it next."""
    c = FakeClient()
    injected: list = []
    r = _reader(c, injected)
    r.start()
    notif = next(f for f in _frames("idle_notification") if f.get("subtype") == "task_notification")
    c.feed([notif])
    await _settle(c)
    claim = r.claim(U2, "human", notif_mark=0)  # gate saw no notification
    init = {"type": "system", "subtype": "init", "session_id": "S", "cwd": "/", "tools": [],
            "mcp_servers": [], "model": "m", "permissionMode": "default"}
    result = next(f for f in _frames("compact") if f.get("type") == "result")
    c.feed([
        {"type": "system", "subtype": "session_state_changed", "state": "running", "session_id": "S"},
        init, result,  # the CLI's own turn
        {"type": "system", "subtype": "session_state_changed", "state": "idle", "session_id": "S"},
    ])
    await _settle(c)
    assert len(injected) == 1 and not claim.closed
    echo = {"type": "user", "uuid": U2, "session_id": "S", "parent_tool_use_id": None,
            "message": {"role": "user", "content": "two"}}
    c.feed([{"type": "system", "subtype": "session_state_changed", "state": "running", "session_id": "S"},
            init, echo, {**result, "result": "MINE"}])
    got = await asyncio.wait_for(_drain(claim), 1)
    # the claim survived the idle; its echo hands it the turn the CLI ran for it
    assert isinstance(got[-1], ResultMessage) and got[-1].result == "MINE"
    r.close()


async def test_a_claim_the_cli_skipped_raises_message_not_consumed():
    c = FakeClient()
    r = _reader(c, [])
    r.start()
    waiting = r.claim(U1, "human")
    c.feed([{"type": "system", "subtype": "session_state_changed", "state": "running", "session_id": "S"},
            {"type": "system", "subtype": "session_state_changed", "state": "idle", "session_id": "S"}])
    with pytest.raises(MessageNotConsumed):
        await asyncio.wait_for(_drain(waiting), 1)
    r.close()


async def test_a_turn_records_when_its_first_frame_arrived():
    c = FakeClient()
    r = _reader(c, [])
    r.start()
    claim = r.claim(U1, "human")
    before, _ = _split(_frames("compact"))
    c.feed(before)
    await asyncio.wait_for(_drain(claim), 1)
    assert claim.opened_at is not None
    r.close()


async def test_idle_while_a_turn_is_open_abandons_it():
    c = FakeClient()
    r = _reader(c, [])
    r.start()
    first = r.claim(U1, "human")
    c.feed(_frames("compact")[:7])  # init + echo, no result
    c.feed([{"type": "system", "subtype": "session_state_changed", "state": "idle", "session_id": "S"}])
    with pytest.raises(TurnAbandoned):
        await asyncio.wait_for(_drain(first), 1)
    r.close()


async def test_idle_after_running_abandons_a_claim_the_cli_never_took():
    """The CLI ran (running), went idle and never consumed the written message:
    the claim must end with TurnAbandoned, not wait forever."""
    c = FakeClient()
    r = _reader(c, [])
    r.start()
    waiting = r.claim(U1, "human")
    c.feed([
        {"type": "system", "subtype": "session_state_changed", "state": "running", "session_id": "S"},
        {"type": "system", "subtype": "session_state_changed", "state": "idle", "session_id": "S"},
    ])
    with pytest.raises(TurnAbandoned):
        await asyncio.wait_for(_drain(waiting), 1)
    assert r.quiescent
    r.close()


async def test_an_idle_already_in_flight_does_not_abandon_a_fresh_claim():
    """A leak continuation is written right after a result: the idle that follows
    was emitted before the CLI read it, so the claim must survive and own the
    next turn."""
    c = FakeClient()
    r = _reader(c, [])
    r.start()
    claim = r.claim(U2, "leak")
    c.feed([{"type": "system", "subtype": "session_state_changed", "state": "idle", "session_id": "S"}])
    await _settle(c)
    assert not claim.closed
    _, after = _split(_frames("compact"))
    turn = [f for f in after if f.get("uuid") != U3]
    c.feed(turn)
    got = await asyncio.wait_for(_drain(claim), 1)
    assert isinstance(got[-1], ResultMessage)
    r.close()


async def test_a_stray_result_opens_no_turn_and_ends_no_claim():
    """An interrupt sent to an idle CLI can produce a result with no turn: it must
    not become the first frame of the next user turn (it would end it at once)."""
    c = FakeClient()
    injected: list = []
    r = _reader(c, injected)
    r.start()
    stray = next(f for f in _frames("compact") if f.get("type") == "result")
    claim = r.claim(U1, "human")
    c.feed([stray])
    await _settle(c)
    assert not claim.closed and injected == []
    before, _ = _split(_frames("compact"))
    c.feed(before)
    got = await asyncio.wait_for(_drain(claim), 1)
    assert any(isinstance(m, SystemMessage) and m.subtype == "init" for m in got)
    assert got[-1].result == "ONE"
    r.close()


async def test_close_fails_open_streams_and_stops_reading():
    c = FakeClient()
    injected: list = []
    r = _reader(c, injected)
    r.start()
    waiting = r.claim(U1, "human")
    r.close()
    with pytest.raises(TurnAbandoned):
        await asyncio.wait_for(_drain(waiting), 1)
    with pytest.raises(TurnAbandoned):
        r.claim(U2, "human")


async def test_claimant_turn_without_its_echo_ends_at_result_and_logs(caplog):
    c = FakeClient()
    r = _reader(c, [])
    r.start()
    first = r.claim(U1, "human")
    c.feed([f for f in _until_result(_frames("compact")) if f.get("uuid") != U1])
    got = await asyncio.wait_for(_drain(first), 1)
    assert isinstance(got[-1], ResultMessage)
    assert "turn_owner_mismatch" in caplog.text
    r.close()


# ── wiring: the options the reader relies on ───────────────────────────


def test_spawn_options_enable_replay_and_session_state():
    """Both CLI outputs the reader routes by are switched on per subprocess, and
    options the caller already set are kept."""
    from types import SimpleNamespace
    from core.session_unit import _enable_stream_reader_options
    from core import exec_shims
    shims = {"CLAUDE_ENV_FILE": str(exec_shims.shim_root() / "env.sh")}   # every spawn's Bash
    opts = SimpleNamespace(extra_args={"thinking-display": "summarized"}, env={"A": "1"})
    _enable_stream_reader_options(opts)
    assert opts.extra_args == {"thinking-display": "summarized", "replay-user-messages": None}
    assert opts.env == {"A": "1", "CLAUDE_CODE_EMIT_SESSION_STATE_EVENTS": "1", **shims}
    bare = SimpleNamespace(extra_args=None, env=None)
    _enable_stream_reader_options(bare)
    assert bare.extra_args == {"replay-user-messages": None}
    assert bare.env == {"CLAUDE_CODE_EMIT_SESSION_STATE_EVENTS": "1", **shims}


async def test_drop_claim_restores_quiescence_and_ends_the_stream():
    c = FakeClient()
    r = _reader(c, [])
    r.start()
    ts = r.claim(U1, "human")
    assert not r.quiescent
    r.drop_claim(U1)
    assert r.quiescent
    with pytest.raises(TurnAbandoned):
        await asyncio.wait_for(_drain(ts), 1)
    r.close()


# ── a background sub-agent after its turn ended ───────────────────────────


def _subagent_frames(parent: str = "toolu_bg_agent") -> list[dict]:
    """A background sub-agent's own call and result, as the CLI streams them after
    the turn that started it ended (each frame carries its Agent's tool_use id)."""
    return [
        {"type": "assistant", "parent_tool_use_id": parent, "uuid": "a-sub-1", "session_id": "S",
         "message": {"role": "assistant", "model": "m", "content": [
             {"type": "tool_use", "id": "toolu_sub_bash", "name": "Bash", "input": {"command": "ls"}}]}},
        {"type": "user", "parent_tool_use_id": parent, "uuid": "u-sub-1", "session_id": "S",
         "message": {"role": "user", "content": [
             {"type": "tool_result", "tool_use_id": "toolu_sub_bash", "content": "ok"}]}},
        {"type": "stream_event", "uuid": "e-sub-1", "session_id": "S", "parent_tool_use_id": parent,
         "event": {"type": "content_block_start"}},
    ]


async def test_background_subagent_frames_open_no_turn():
    """A background sub-agent's frames after its turn ended belong to its Agent: they
    open no injected turn (the session would show an empty reply streaming until the
    agent finished), and the CLI stays quiescent."""
    c = FakeClient()
    injected: list = []
    r = _reader(c, injected)
    r.start()
    c.feed(_until_result(_split(_frames("compact"))[0]))
    await _settle(c)
    injected.clear()
    c.feed(_subagent_frames())
    await _settle(c)
    assert injected == []
    assert r._open is None
    r.close()


async def test_background_subagent_frames_are_offered_to_on_bg_frame_with_or_without_a_turn():
    """Its progress must reach the session either way (2026-10-24: 100 frames of a
    running background agent were dropped and its row never moved, so the user took
    it as finished). Delivery is unchanged: no turn opens, an open turn still gets
    the frames it got before."""
    c = FakeClient()
    injected: list = []
    seen: list = []
    r = CliStreamReader(c, "sess-1", on_injected=injected.append,
                        on_bg_frame=lambda parent, msg: seen.append((parent, type(msg).__name__)))
    r.start()
    c.feed(_until_result(_split(_frames("compact"))[0]))
    await _settle(c)
    injected.clear()
    c.feed(_subagent_frames())
    await _settle(c)
    assert injected == [] and r._open is None
    assert [p for p, _ in seen] == ["toolu_bg_agent"] * 3
    seen.clear()
    # a turn open (here a CLI-initiated one): the frames are offered too
    first, _rest = _split(_frames("compact"))
    c.feed([f for f in _until_result(first) if f.get("type") != "result"])
    await _settle(c)
    assert r._open is not None
    c.feed(_subagent_frames("toolu_other"))
    await _settle(c)
    assert [p for p, _ in seen] == ["toolu_other"] * 3
    r.close()


async def test_background_subagent_frames_do_not_become_a_waiting_claims_turn():
    """A user message waiting for its turn is not handed a sub-agent frame as its
    first frame: the claim opens on the CLI's init and ends on its own result."""
    c = FakeClient()
    injected: list = []
    r = _reader(c, injected)
    r.start()
    claim = r.claim(U1, "human")
    c.feed(_subagent_frames())
    await _settle(c)
    assert not claim.closed and injected == []
    before, _ = _split(_frames("compact"))
    c.feed(before)
    got = await asyncio.wait_for(_drain(claim), 1)
    assert isinstance(got[0], SystemMessage) and got[0].subtype == "init"
    assert not any(getattr(m, "parent_tool_use_id", None) == "toolu_bg_agent" for m in got)
    assert got[-1].result == "ONE"
    r.close()


# ── B1: a background task without an end frame is capped ─────────────────


class _Clock:
    """A settable awake_time() for the reader (the cap is measured in awake time)."""

    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


def _agent_started(tool: str = "toolu_bg_agent", task: str = "agent-task-1") -> dict:
    return {"type": "system", "subtype": "task_started", "task_id": task, "tool_use_id": tool,
            "description": "bg agent", "task_type": "local_agent", "uuid": "ts-" + task,
            "session_id": "S"}


async def test_a_task_that_never_ends_stops_counting_past_its_cap(monkeypatch, caplog):
    """A background Bash (no frames until it ends) whose end frame never comes holds
    the session for BG_SILENT_TASK_CAP_S, then no longer counts: logged once, and a
    late end frame is still handled."""
    import core.cli_stream_reader as csr
    clock = _Clock()
    monkeypatch.setattr(csr, "awake_time", clock)
    c = FakeClient()
    r = _reader(c, [])
    r.start()
    started = next(f for f in _frames("idle_notification") if f.get("subtype") == "task_started")
    assert started["task_type"] == "local_bash"
    c.feed([started])
    await _settle(c)
    clock.t += csr.BG_SILENT_TASK_CAP_S - 60
    assert r.background_tasks == {started["task_id"]}
    [row] = r.background_task_rows()
    assert abs(row.pop("started_at") - time.time() * 1000) < 60_000
    assert [row] == [{      # as a tab names it: the CLI's own description
        "id": started["task_id"], "tool_use_id": started["tool_use_id"],
        "title": started["description"], "kind": "local_bash"}]
    clock.t += 120
    with caplog.at_level("WARNING", logger="core.cli_stream_reader"):
        assert r.background_tasks == frozenset()
        assert r.background_tasks == frozenset()
    assert r.background_task_rows() == []     # the same count: past its cap it is not named either
    assert sum("bg_task_stale" in rec.message for rec in caplog.records) == 1
    assert started["task_id"] in caplog.text and "local_bash" in caplog.text
    notified = r.notif_count
    c.feed([next(f for f in _frames("idle_notification") if f.get("subtype") == "task_notification")])
    await _settle(c)
    assert r.notif_count == notified + 1 and r._bg == {}
    r.close()


async def test_what_a_running_agent_does_itself_is_not_one_more_task():
    """The CLI starts a task for a sub-agent's own command too: a tab names the agent
    once, and a command it left running once the agent ended."""
    def call(parent: str, tool: str) -> dict:
        return {"type": "assistant", "parent_tool_use_id": parent, "session_id": "S", "uuid": f"a-{tool}",
                "message": {"role": "assistant", "model": "m", "content": [
                    {"type": "tool_use", "id": tool, "name": "Bash", "input": {"command": "sleep 60"}}]}}

    def bash(task: str, tool: str) -> dict:
        return {"type": "system", "subtype": "task_started", "task_id": task, "tool_use_id": tool,
                "task_type": "local_bash", "description": task, "uuid": f"s-{task}", "session_id": "S"}

    c = FakeClient()
    r = _reader(c, [])
    r.start()
    ids = lambda: [t["id"] for t in r.background_task_rows()]  # noqa: E731
    # its own call, one of an agent it started itself, and a command of the main reply
    c.feed([_agent_started(), call("toolu_bg_agent", "own"), bash("own-task", "own"),
            call("own", "nested"), bash("nested-task", "nested"), bash("mine", "main-call")])
    await _settle(c)
    assert ids() == ["agent-task-1", "mine"]
    assert r.background_tasks == {"agent-task-1", "own-task", "nested-task", "mine"}   # all still run
    c.feed([{"type": "system", "subtype": "task_updated", "task_id": "agent-task-1", "uuid": "end",
             "session_id": "S", "patch": {"status": "completed"}}])
    await _settle(c)
    assert ids() == ["own-task", "nested-task", "mine"]
    r.close()


async def test_a_working_background_agent_keeps_counting(monkeypatch, caplog):
    """A background agent that keeps producing frames (its sub-agent's calls, a
    task_progress, a non-terminal task_updated) keeps counting however long it runs;
    only BG_AGENT_SILENCE_CAP_S of silence makes it stale, and a frame after that
    makes it count again."""
    import core.cli_stream_reader as csr
    clock = _Clock()
    monkeypatch.setattr(csr, "awake_time", clock)
    c = FakeClient()
    r = _reader(c, [])
    r.start()
    c.feed([_agent_started()])
    await _settle(c)
    step = csr.BG_AGENT_SILENCE_CAP_S - 60
    signs = [
        _subagent_frames(),
        [{"type": "system", "subtype": "task_progress", "task_id": "agent-task-1",
          "tool_use_id": "toolu_bg_agent", "description": "bg agent", "uuid": "tp-1",
          "session_id": "S", "usage": {"total_tokens": 1, "tool_uses": 1, "duration_ms": 1}}],
        [{"type": "system", "subtype": "task_updated", "task_id": "agent-task-1",
          "uuid": "tu-1", "session_id": "S", "patch": {"status": "running"}}],
    ]
    for frames in signs:  # 3 near-cap silences: far past the cap since start
        clock.t += step
        assert r.background_tasks == {"agent-task-1"}
        c.feed(frames)
        await _settle(c)
    clock.t += step
    assert r.background_tasks == {"agent-task-1"}
    clock.t += 120
    with caplog.at_level("INFO", logger="core.cli_stream_reader"):
        assert r.background_tasks == frozenset()
        c.feed(_subagent_frames())
        await _settle(c)
        assert r.background_tasks == {"agent-task-1"}
    assert "bg_task_stale" in caplog.text and "bg_task_alive_again" in caplog.text
    # a foreign sub-agent's frames are no sign of life for this task
    clock.t += csr.BG_AGENT_SILENCE_CAP_S + 1
    c.feed(_subagent_frames("toolu_other"))
    await _settle(c)
    assert r.background_tasks == frozenset()
    r.close()


async def test_terminal_status_list_is_the_registrys(monkeypatch):
    """B2: the reader ends a task on exactly the statuses the registry ends an agent
    on (one list): a 'cancelled' task_updated ends it in both; an unknown
    task_updated status ends it in neither; an unknown task_notification status
    ends it (a notification is an end) and is logged."""
    from core.background_agents import normalize_status
    c = FakeClient()
    r = _reader(c, [])
    r.start()
    for i, status in enumerate(("cancelled", "timed_out")):
        tid = f"t{i}"
        c.feed([_agent_started(f"toolu_{i}", tid),
                {"type": "system", "subtype": "task_updated", "task_id": tid,
                 "uuid": f"u{i}", "session_id": "S", "patch": {"status": status}}])
        await _settle(c)
        assert (tid in r.background_tasks) == (normalize_status(status) is None)
    assert r.background_tasks == {"t1"}
    c.feed([{"type": "system", "subtype": "task_notification", "task_id": "t1",
             "tool_use_id": "toolu_1", "status": "timed_out", "summary": "", "uuid": "n1",
             "session_id": "S", "output_file": "/tmp/x"}])
    await _settle(c)
    assert r.background_tasks == frozenset() and r._bg_tool == {}
    r.close()


async def test_an_ended_task_does_not_drop_another_tasks_sign_of_life(monkeypatch):
    """Two tasks under one Agent call id: the first one's end keeps the second's
    mapping, so its sub-agent frames still keep it counting; a repeated
    task_started under a new id leaves no mapping behind."""
    import core.cli_stream_reader as csr
    clock = _Clock()
    monkeypatch.setattr(csr, "awake_time", clock)
    c = FakeClient()
    r = _reader(c, [])
    r.start()
    c.feed([_agent_started("toolu_bg_agent", "a"), _agent_started("toolu_bg_agent", "b"),
            {"type": "system", "subtype": "task_notification", "task_id": "a",
             "tool_use_id": "toolu_bg_agent", "status": "completed", "summary": "",
             "uuid": "na", "session_id": "S", "output_file": "/tmp/x"}])
    await _settle(c)
    assert r._bg_tool == {"toolu_bg_agent": "b"}
    clock.t += csr.BG_AGENT_SILENCE_CAP_S - 60
    c.feed(_subagent_frames())
    await _settle(c)
    clock.t += 120
    assert r.background_tasks == {"b"}
    c.feed([_agent_started("toolu_new", "b")])
    await _settle(c)
    assert r._bg_tool == {"toolu_new": "b"}
    r.close()
