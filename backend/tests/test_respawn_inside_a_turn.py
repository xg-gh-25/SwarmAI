"""What a turn keeps when its CLI process is replaced while it runs.

The real ``SessionUnit.send`` and retry loop, with the CLI replaced at its two seams
(``_spawn`` and ``StreamingOrchestrator.stream_query``) and the process kill stubbed.

Questions:
- is the context after a restart in mid turn still measured against the turn's own model
  (a 1M window), not the 200K of an unknown one?
- when ``--resume`` is given up after two timeouts, does the blank respawn get the
  conversation so far in front of the message, sized for that model?
- does a restart that keeps ``--resume`` send the person's message as they wrote it (the
  resumed transcript holds the rest)?
"""
from __future__ import annotations

import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from core.session_unit import SessionState, SessionUnit

MODEL = "claude-opus-4-8"
TIMEOUT = "Streaming timeout (streaming): no SDK response for 300s"
KILLED = "Command failed with exit code -9 (exit code: -9)"


@pytest.fixture
def chat(monkeypatch):
    """``run(failures)``: one send whose first streams fail with *failures*, in order; the
    queries the CLI got and the options each process was started with."""
    # the module the code under test imports: another test file may have loaded it anew,
    # and ``from core import ...`` would then name the old copy
    context_injector = importlib.import_module("core.context_injector")
    from core.resource_monitor import resource_monitor
    unit = SessionUnit(session_id="s-respawn", agent_id="default")
    unit._sdk_session_id = "sdk-1"
    unit.RETRY_BACKOFF_SECONDS = 0
    queries, spawned = [], []

    async def spawn(options, config=None):
        spawned.append(getattr(options, "resume", None))
        unit._client = MagicMock()
        unit._transition(SessionState.IDLE)
    monkeypatch.setattr(unit, "_spawn", spawn)
    monkeypatch.setattr(unit, "_credential_preflight", AsyncMock(return_value=None))
    monkeypatch.setattr(unit, "_force_kill", AsyncMock())
    monkeypatch.setattr(unit, "_build_retry_options",
                        lambda options, resume: SimpleNamespace(**{**vars(options), "resume": resume}))
    monkeypatch.setattr("core.retry_manager.asyncio.sleep", AsyncMock())
    monkeypatch.setattr("core.session_unit._oom_cooldown_until", 0)
    monkeypatch.setattr(resource_monitor, "spawn_budget",
                        lambda **k: SimpleNamespace(can_spawn=True, reason=""))
    monkeypatch.setattr(resource_monitor, "system_memory",
                        lambda: SimpleNamespace(pressure_level="ok", percent_used=10.0))
    history = AsyncMock(return_value="THE CONVERSATION SO FAR")
    monkeypatch.setattr(context_injector, "build_resume_context", history)

    async def run(*failures):
        left = list(failures)

        async def stream(query):
            queries.append(query)
            if left:
                raise RuntimeError(left.pop(0))
            yield {"type": "result"}
            unit._transition(SessionState.IDLE)        # as the turn's result does
        monkeypatch.setattr(unit._streaming_orchestrator, "stream_query", stream)
        options = SimpleNamespace(model=MODEL, cwd=None, resume=None)
        return [e async for e in unit.send("fix the parser", options, app_session_id="s-respawn")]
    return SimpleNamespace(unit=unit, run=run, queries=queries, spawned=spawned, history=history)


@pytest.mark.asyncio
async def test_the_context_is_measured_against_the_turns_model_after_a_restart(chat):
    await chat.run(KILLED)
    assert len(chat.spawned) == 2                      # the process was replaced in mid turn
    snap = chat.unit._record_context_usage(300_000, basis="request")
    assert snap["window"] == 1_000_000 and snap["pct"] == 30


@pytest.mark.asyncio
async def test_a_restart_that_resumes_sends_the_message_as_written(chat):
    await chat.run(KILLED)
    assert chat.spawned == ["sdk-1", "sdk-1"]
    assert chat.queries == ["fix the parser", "fix the parser"]
    chat.history.assert_not_called()


@pytest.mark.asyncio
async def test_giving_up_resume_after_two_timeouts_hands_the_conversation_over(chat):
    await chat.run(TIMEOUT, TIMEOUT)
    assert chat.spawned == ["sdk-1", "sdk-1", None]    # the third process starts blank
    assert chat.queries[1] == "fix the parser"
    assert "THE CONVERSATION SO FAR" in chat.queries[2] and chat.queries[2].endswith("fix the parser")
    assert chat.history.await_args.kwargs["model_context_window"] == 1_000_000


@pytest.mark.asyncio
async def test_a_message_after_an_unclean_turn_goes_to_the_fresh_process_as_written(chat):
    """The poison-guard recycle once put "pick up exactly where you left off, just continue
    working" in front of whatever the person now asks."""
    await chat.run()
    chat.unit._last_turn_clean = False
    chat.queries.clear()
    await chat.run()
    assert len(chat.spawned) == 2 and chat.queries == ["fix the parser"]
