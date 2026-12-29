"""Regression tests for subprocess-recycle-on-interrupt (PIT01 zombie fix).

WHAT IS TESTED
--------------
A user Stop calls ``SessionUnit.interrupt(autonomous=False)``. The PRE-FIX
behavior left the Claude SDK subprocess alive + IDLE ("warm") so the next
``send()`` reused it. But a soft interrupt leaves the CLI in a corrupt
turn-state, so the reused subprocess returns an INSTANT empty
``error_during_execution`` → the zombie detector kills + respawns. Every
zombie in the daemon log is preceded by a user Stop on the same session.

THE FIX (lazy recycle, user-Stop only)
---------------------------------------
``interrupt(autonomous=False)`` success now recycles the poisoned subprocess
eagerly via the BLESSED kill path ``_crash_to_cold_async(clear_identity=False)``
(real kill + FD cleanup, preserves ``_sdk_session_id`` for --resume). State
ends at COLD with ``_client is None`` → the next ``send()`` (line 1615/1617)
spawns fresh with --resume. No poisoned process is ever reused.

KEY INVARIANTS
--------------
1. USER Stop (autonomous=False) → state COLD, _client None, resume id preserved.
2. AUTONOMOUS interrupt (autonomous=True: the tool-hang watchdog ONLY) keeps the
   subprocess WARM (IDLE) — the watchdog interrupts but does NOT return, letting
   the model reroute mid-stream. (Compaction calls interrupt() WITHOUT autonomous
   → it recycles, which is correct: compaction returns immediately = turn ends =
   the subprocess is poisoned and must not be reused. Only the still-streaming
   watchdog stays warm.)
3. The recycle uses the existing _crash_to_cold_async path (no new kill path);
   _sdk_session_id survives so context is restored on the next send via --resume.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock

from core.session_unit import SessionUnit, SessionState


def _streaming_unit(session_id: str) -> SessionUnit:
    """A SessionUnit driven to STREAMING with a mock SDK client."""
    unit = SessionUnit(session_id=session_id, agent_id="default")
    unit._transition(SessionState.IDLE)      # COLD→IDLE
    unit._transition(SessionState.STREAMING)  # IDLE→STREAMING
    mock_client = AsyncMock()
    mock_client.interrupt = AsyncMock()
    mock_wrapper = MagicMock()
    mock_wrapper.pid = 99999
    unit._client = mock_client
    unit._wrapper = mock_wrapper
    return unit


@pytest.mark.asyncio
async def test_user_stop_recycles_subprocess_to_cold():
    """User Stop (autonomous=False) recycles the poisoned subprocess → COLD.

    PRE-FIX: state stayed IDLE, _client warm (poisoned, reused next send).
    POST-FIX: state COLD, _client None — next send respawns clean via --resume.
    """
    unit = _streaming_unit("test-user-stop-recycle")
    unit._sdk_session_id = "resume-abc123"  # context identity must survive

    result = await unit.interrupt(timeout=5.0, autonomous=False)

    # Interrupt "succeeded" — the turn was stopped.
    assert result is True
    # The poisoned subprocess is recycled, NOT left warm for reuse.
    assert unit.state == SessionState.COLD, (
        "user Stop must recycle the poisoned subprocess to COLD, not leave it "
        "warm (IDLE) for the next send() to reuse into a zombie"
    )
    assert unit._client is None, "recycled subprocess client must be cleared"
    # Resume identity preserved → next send() restores context via --resume.
    assert unit._sdk_session_id == "resume-abc123", (
        "recycle must preserve _sdk_session_id (clear_identity=False) so the "
        "next send resumes the conversation"
    )


@pytest.mark.asyncio
async def test_default_interrupt_recycles_like_compaction():
    """interrupt() with DEFAULT args (how compaction calls it) recycles → COLD.

    Adversarial Gate-2 caught that the compaction escalation
    (streaming_orchestrator.py ~754) calls `interrupt()` with NO autonomous arg.
    This test pins the REAL call signature the compaction path uses (not the
    autonomous=True a watchdog uses), proving compaction's poisoned subprocess
    is recycled, not reused into a zombie.
    """
    unit = _streaming_unit("test-compaction-default")
    unit._sdk_session_id = "resume-compaction"

    # Exactly how compaction calls it: positional/default, no autonomous kwarg.
    result = await unit.interrupt()

    assert result is True
    assert unit.state == SessionState.COLD, (
        "default interrupt() (compaction's call signature) must recycle the "
        "poisoned subprocess — compaction returns after interrupt, ending the "
        "turn, so the process must not be reused"
    )
    assert unit._client is None
    assert unit._sdk_session_id == "resume-compaction"


@pytest.mark.asyncio
async def test_autonomous_interrupt_keeps_subprocess_warm():
    """Autonomous interrupt (tool-hang watchdog ONLY) keeps the subprocess WARM.

    The watchdog interrupts a wedged tool but does NOT return — it lets the
    model reroute mid-stream, so the process must stay warm. Recycling here
    would collapse the warm base rung into the escalated kill rung.

    (Compaction is NOT autonomous — it returns after interrupting, ending the
    turn, so its poisoned subprocess IS recycled. See module docstring.)
    """
    unit = _streaming_unit("test-autonomous-warm")

    result = await unit.interrupt(timeout=5.0, autonomous=True)

    assert result is True
    assert unit.state == SessionState.IDLE, (
        "autonomous interrupt must keep the subprocess warm (IDLE) — the "
        "watchdog/compaction ladder relies on warm reroute, not kill"
    )
    assert unit._client is not None, "autonomous interrupt must not clear client"


# ── the stopped turn's result ────────────────────────────────────────────────
#
# The CLI acknowledges the interrupt, then sends the turn's result: the only record of what
# the turn spent. The real reader and the real accounting call, the CLI's frames scripted.

TURN = "00000000-0000-4000-8000-0000000000a1"
STEER = "00000000-0000-4000-8000-0000000000b1"
INIT = {"type": "system", "subtype": "init", "session_id": "resume-abc123"}


def _result(subtype="error_during_execution", is_error=True):
    return {"type": "result", "subtype": subtype, "duration_ms": 1, "duration_api_ms": 1, "is_error": is_error,
            "num_turns": 1, "session_id": "resume-abc123", "result": "done",
            "usage": {"input_tokens": 10, "output_tokens": 7}}


@pytest.fixture
def stopping(monkeypatch):
    """``await start(*frames)``: a streaming unit whose turn is open and whose CLI sends
    *frames* 12 ms after it acknowledged the interrupt; what was recorded as spent, and the
    steer events."""
    import asyncio
    from types import SimpleNamespace
    from core import usage_accounting
    from core.cli_stream_reader import CliStreamReader
    from tests.test_cli_stream_reader import FakeClient, _settle
    spent, steers = [], []
    monkeypatch.setattr(usage_accounting.cli_results, "rows", lambda m, **k: [(m.usage["output_tokens"], k["pid"])])
    monkeypatch.setattr(usage_accounting, "record_sync", spent.extend)

    async def start(*frames):
        unit, client = _streaming_unit("stop-usage"), FakeClient()
        unit._sdk_session_id = "resume-abc123"
        reader = CliStreamReader(client, unit.session_id,
                                 on_steer_echo=lambda uuid, outcome: steers.append(("echo", uuid)),
                                 on_steer_end=lambda uuid, outcome, seen: steers.append(("end", uuid, seen)))
        unit._stream_reader, unit._turn_stream = reader, reader.claim(TURN)
        reader.start()
        client.feed([INIT, {"type": "user", "uuid": TURN, "session_id": "resume-abc123",
                            "parent_tool_use_id": None, "message": {"role": "user", "content": "go"}}])
        await _settle(client)

        async def acknowledge():
            asyncio.get_running_loop().call_later(0.012, client.feed, list(frames))
        unit._client.interrupt = acknowledge
        return SimpleNamespace(unit=unit, reader=reader, turn=unit._turn_stream, client=client)
    return SimpleNamespace(start=start, spent=spent, steers=steers)


@pytest.mark.asyncio
async def test_a_stop_records_what_the_turn_spent_before_the_kill(stopping):
    """Nobody reads the turn here, as after a question or when its own loop asked for the
    stop; whoever reads the result later does not count it again."""
    from claude_agent_sdk import ResultMessage
    s = await stopping.start(_result())
    assert await s.unit.interrupt(timeout=5.0) is True
    assert s.unit.state == SessionState.COLD
    assert stopping.spent == [(7, 99999)]                 # under the process that spent it
    [last] = [m async for m in s.turn if isinstance(m, ResultMessage)]
    s.unit._streaming_orchestrator._record_token_usage_bg(last)
    assert stopping.spent == [(7, 99999)]


@pytest.mark.asyncio
async def test_a_stop_waits_for_the_stopped_turn_only_and_a_steer_goes_back_unread(stopping):
    """After an interrupt the CLI opens a round for a waiting steer. The Stop once waited on
    that round too: the steer was marked read, then its process was killed."""
    import time
    s = await stopping.start(_result(), INIT, {
        "type": "user", "uuid": STEER, "session_id": "resume-abc123", "parent_tool_use_id": None,
        "message": {"role": "user", "content": "and this"}})
    s.reader.claim(STEER, kind="steer")
    started = time.monotonic()
    assert await s.unit.interrupt(timeout=5.0) is True
    assert time.monotonic() - started < 1.0
    assert stopping.steers == [("end", STEER, False)]     # unread: its row is queued again
    assert stopping.spent == [(7, 99999)]


@pytest.mark.asyncio
async def test_a_stop_does_not_wait_for_a_result_that_never_comes(stopping, monkeypatch):
    monkeypatch.setattr(SessionUnit, "STOPPED_RESULT_WAIT_S", 0.1)
    s = await stopping.start()
    assert await s.unit.interrupt(timeout=5.0) is True
    assert s.unit.state == SessionState.COLD and stopping.spent == []


@pytest.mark.asyncio
@pytest.mark.parametrize("subtype", ["success", "error_max_turns"])
async def test_a_turn_that_finishes_as_it_is_stopped_ends_without_an_error(stopping, subtype):
    """The process is recycled while the turn's loop still handles its result: the loop
    then moved a dead unit to IDLE, which raised, and send() dropped the resume id."""
    s = await stopping.start()
    s.client.feed([{"type": "assistant", "session_id": "resume-abc123", "parent_tool_use_id": None,
                    "message": {"role": "assistant", "model": "m", "id": "x", "type": "message",
                                "content": [{"type": "text", "text": "done"}]}},
                   _result(subtype, is_error=subtype != "success")])
    events = []
    async for event in s.unit._streaming_orchestrator._read_formatted_response():
        events.append(event["type"])
        if event["type"] in ("result", "turn_limit_reached"):
            await s.unit._crash_to_cold_async(clear_identity=False, graceful=False)
    assert {"result", "turn_limit_reached"} & set(events)
    assert s.unit.state == SessionState.COLD and s.unit._sdk_session_id == "resume-abc123"
    assert s.unit._last_turn_clean is False
