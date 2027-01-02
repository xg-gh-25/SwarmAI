"""What the agent said before it asked reaches the person before the card does.

The prompt comes from a hook, the text from the CLI's stream. The read loop used to show an open
prompt before the messages already waiting in the turn's stream: they went out only after the
person had answered, so the sentence that explains the card was missing while it waited.
"""
from __future__ import annotations

import asyncio

import pytest
from claude_agent_sdk import AssistantMessage, TextBlock

from core.ask_question_manager import ask_question_manager as aqm
from core.cli_stream_reader import TurnStream
from core.permission_manager import permission_manager as pm
from tests.test_orchestrator_tool_free_extend import _ExtendedMarker, _make_orchestrator

SID = "orch-tf"


def _said(text: str) -> AssistantMessage:
    return AssistantMessage(content=[TextBlock(text=text)], model="m")


def _stream(orch, *frames) -> TurnStream:
    ts = TurnStream("human")
    for f in frames:
        ts._put(f)
    orch._turn_iter = lambda: ts.__aiter__()
    return ts


def _result():
    from claude_agent_sdk import ResultMessage
    return ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1,
                         session_id=SID, total_cost_usd=0.0, usage={}, result="ok")


@pytest.fixture(params=["permission", "question"])
def prompt(request):
    if request.param == "permission":
        pm.publish_prompt(SID, {"sessionId": SID, "requestId": "p-said", "toolName": "Bash",
                                "toolInput": {"command": "x"}, "reason": "r", "options": ["approve", "deny"]})
    else:
        aqm.register_waiter("q-said")
        pm.publish_prompt(SID, {"kind": "ask_user_question", "tool_use_id": "q-said", "questions": []})
    yield "cmd_permission_request" if request.param == "permission" else "ask_user_question"
    pm._prompts.pop(SID, None)
    pm._permission_events.pop("p-said", None)
    aqm.discard_waiter("q-said")


async def _until_card(orch, each=lambda: None):
    seen = []
    async for ev in orch._read_formatted_response():
        each()
        seen += [b["text"] for b in ev.get("content") or [] if b.get("type") == "text"] or [ev["type"]]
    return seen


@pytest.mark.asyncio
async def test_what_arrived_before_the_prompt_goes_out_before_it(prompt):
    orch, _ = _make_orchestrator("working", timeout_s=5)
    _stream(orch, _said("First."), _said("Please deny this one."))
    assert await asyncio.wait_for(_until_card(orch), 10) == ["First.", "Please deny this one.", prompt]


@pytest.mark.asyncio
async def test_what_keeps_coming_does_not_hold_the_prompt_back(prompt):
    orch, _ = _make_orchestrator("working", timeout_s=5)
    ts = _stream(orch, _said("Said."))
    seen = await asyncio.wait_for(_until_card(orch, lambda: ts._put(_said("from a background agent"))), 10)
    assert seen == ["Said.", prompt]


@pytest.mark.asyncio
async def test_the_turns_end_still_waits_behind_the_prompt(prompt):
    orch, _ = _make_orchestrator("working", timeout_s=5)
    _stream(orch, _said("Said."), _result())
    assert await asyncio.wait_for(_until_card(orch), 10) == ["Said.", prompt]


@pytest.mark.asyncio
async def test_a_prompt_answered_while_the_loop_waits_is_not_shown():
    orch, parent = _make_orchestrator("working", timeout_s=5)
    _stream(orch, _said("Said."), _ExtendedMarker())     # the stream's end, told by its own error
    hook = asyncio.ensure_future(pm.request_decision(SID, {"sessionId": SID, "requestId": "p-gone", "toolName": "Bash",
                                                           "toolInput": {"command": "x"}, "reason": "r", "options": []}))
    await asyncio.sleep(0)
    real, waits = orch._reads_on, []

    async def answered_meanwhile(read):
        waits.append(read)
        if len(waits) == 2:         # the read that brings the end
            asyncio.get_running_loop().call_soon(lambda: pm.set_permission_decision("p-gone", "approve", "person"))
        return await real(read)
    orch._reads_on = answered_meanwhile
    with pytest.raises(_ExtendedMarker):        # read on to the end: no card came up
        await asyncio.wait_for(_until_card(orch), 10)
    assert len(waits) == 2
    assert await hook == "approve" and parent._pending_tool_use_id is None


def test_no_restart_under_an_open_prompt(prompt):
    orch, parent = _make_orchestrator("working")
    parent._leak_restart_eligible, parent._sdk_session_id = True, "sdk"
    assert orch._should_restart_for_glitch() is False
    pm._prompts.pop(SID, None)
    assert orch._should_restart_for_glitch() is True
