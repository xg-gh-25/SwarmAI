"""restatement_gate: a person's turn opens with a sentence, not a tool call.

What is tested (core/restatement_gate.py, AGENT.md § Assumptions / Plan):
- the first tool call of a turn the person typed, with no non-empty text before it
  (thinking and blank text do not count), is refused with the reason; text first passes;
- the second call of the turn passes, and a person message is refused at most once
  (keyed by its id, so a retry of the same message is not refused again);
- a turn the person did not type (a wake or App note send, a continuation, a turn the
  CLI started), a sub-agent's call, a run's session and a tool the reader never shows
  are passed;
- a person's steer starts its own segment;
- the router hands the person's message id to the claim (send and steer), and the
  hook is registered first in the groups whose gates put a card before the person.

Methodology: a real CliStreamReader over the fake SDK client of the reader tests, fed
the frames the real CLI writes (measured: the text block's frame and the tool_use's come
before the PreToolUse request); the real hook reads the ledger the reader fed.
"""
from __future__ import annotations

import asyncio
import time

import pytest

from core import restatement_gate as rg
from core.cli_stream_reader import CliStreamReader
from tests.test_cli_stream_reader import FakeClient, _settle
from tests.test_cli_stream_reader_steer import _echo, _init, _state, _text, _tool_result, _tool_use

U1 = "00000000-0000-4000-8000-0000000000e1"
U2 = "00000000-0000-4000-8000-0000000000e2"
U3 = "00000000-0000-4000-8000-0000000000e3"


def _thinking_then_blank(tid):
    return {"type": "assistant", "session_id": "S", "parent_tool_use_id": None,
            "message": {"role": "assistant", "model": "m", "content": [
                {"type": "thinking", "thinking": "I should run ls", "signature": "x"},
                {"type": "text", "text": "  \n "}]}}


def _sub_agent_tool_use(tid, parent="agent-call"):
    f = _tool_use(tid)
    f["parent_tool_use_id"] = parent
    return f


class _Session:
    """A hook context with its ledger, a reader feeding it, and the gate."""

    def __init__(self, skip_tools=()):
        self.ctx = {"sdk_session_id": "s-restate"}
        self.client = FakeClient()
        self.reader = CliStreamReader(self.client, "s-restate", ledger=rg.ledger_for(self.ctx))
        self.reader.start()
        self.gate = rg.create_restatement_gate(self.ctx, skip_tools=skip_tools)

    async def feed(self, *frames):
        self.client.feed(list(frames))
        await _settle(self.client)

    async def call(self, tid, tool="Bash", **extra):
        return await self.gate({"tool_name": tool, "tool_use_id": tid, "tool_input": {}, **extra},
                               tid, {"signal": None})

    def close(self):
        self.reader.close()


def _denied(out) -> bool:
    return (out.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny"


@pytest.fixture(autouse=True)
def _no_run(monkeypatch):
    async def _plain(ctx):
        return False
    monkeypatch.setattr(rg, "_carries_a_run", _plain)


async def _person_turn(s, key="M1", uuid=U1):
    s.reader.claim(uuid, "human", person_key=key)
    await s.feed(_state("running"), _init(), _echo(uuid))


# ── the person's turn ─────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_first_tool_call_without_text_in_a_person_turn_is_refused():
    s = _Session()
    await _person_turn(s)
    await s.feed(_tool_use("T1"))
    out = await s.call("T1")
    assert _denied(out)
    reason = out["hookSpecificOutput"]["permissionDecisionReason"]
    assert "how you" in reason and "understand" in reason and "user's language" in reason
    s.close()


@pytest.mark.asyncio
async def test_text_before_the_first_call_passes():
    s = _Session()
    await _person_turn(s)
    await s.feed(_text("You want the files listed."), _tool_use("T1"))
    assert await s.call("T1") == {}
    s.close()


@pytest.mark.asyncio
async def test_thinking_and_blank_text_do_not_count_as_text():
    s = _Session()
    await _person_turn(s)
    await s.feed(_thinking_then_blank("T1"), _tool_use("T1"))
    assert _denied(await s.call("T1"))
    s.close()


@pytest.mark.asyncio
async def test_the_second_call_of_the_turn_passes_with_or_without_text():
    s = _Session()
    await _person_turn(s)
    await s.feed(_tool_use("T1"))
    assert _denied(await s.call("T1"))
    # the model calls again at once, still without a sentence: it goes through
    await s.feed(_tool_result("T1"), _tool_use("T2"))
    assert await s.call("T2") == {}
    s.close()


@pytest.mark.asyncio
async def test_a_call_that_is_not_the_first_passes_even_when_nothing_was_refused():
    """The second call passes whatever happened to the first (its hook may never have
    decided it, e.g. it failed open)."""
    s = _Session()
    await _person_turn(s)
    await s.feed(_tool_use("T1"), _tool_result("T1"), _tool_use("T2"))
    assert await s.call("T2") == {}
    s.close()


@pytest.mark.asyncio
async def test_a_parallel_second_call_in_the_same_message_passes():
    s = _Session()
    await _person_turn(s)
    await s.feed(_tool_use("T1"), _tool_use("T2"))
    first, second = await asyncio.gather(s.call("T1"), s.call("T2"))
    assert _denied(first) and second == {}
    s.close()


@pytest.mark.asyncio
async def test_a_person_message_is_refused_once_even_when_it_is_written_again():
    """A retry writes the same message under a new claim: not refused a second time."""
    s = _Session()
    await _person_turn(s, key="M1", uuid=U1)
    await s.feed(_tool_use("T1"))
    assert _denied(await s.call("T1"))
    await _person_turn(s, key="M1", uuid=U2)
    await s.feed(_tool_use("T2"))
    assert await s.call("T2") == {}
    # the person's next message is checked again
    await _person_turn(s, key="M2", uuid=U3)
    await s.feed(_tool_use("T3"))
    assert _denied(await s.call("T3"))
    s.close()


# ── turns, calls and sessions it never checks ────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["human", "leak", "api_retry", "compact"])
async def test_a_message_the_person_did_not_type_is_never_checked(kind):
    """A wake / App note send (human claim, no person key) and the continuations."""
    s = _Session()
    s.reader.claim(U1, kind)
    await s.feed(_state("running"), _init(), _echo(U1), _tool_use("T1"))
    assert await s.call("T1") == {}
    s.close()


@pytest.mark.asyncio
async def test_a_turn_the_cli_started_itself_is_never_checked():
    s = _Session()
    await s.feed(_state("running"), _init(), _tool_use("T1"))
    assert await s.call("T1") == {}
    s.close()


@pytest.mark.asyncio
async def test_a_turn_the_cli_starts_after_a_person_turn_is_its_own():
    """A person turn that ended with no text and no call, then a turn the CLI started
    (a background task finished): its first call is not the person's."""
    s = _Session()
    await _person_turn(s)
    from tests.test_cli_stream_reader_steer import _result
    await s.feed(_thinking_then_blank("x"), _result(), _state("idle"))
    await s.feed(_state("running"), _init(), _tool_use("T1"))
    assert await s.call("T1") == {}
    s.close()


@pytest.mark.asyncio
async def test_a_sub_agent_call_passes_without_waiting():
    s = _Session()
    await _person_turn(s)
    await s.feed(_sub_agent_tool_use("ST1"))
    t0 = time.monotonic()
    out = await s.call("ST1", agent_id="a1", agent_type="general-purpose")
    assert out == {} and time.monotonic() - t0 < 0.5
    # the sub-agent's call did not use up the person's first call either
    await s.feed(_tool_use("T1"))
    assert _denied(await s.call("T1"))
    s.close()


@pytest.mark.asyncio
async def test_a_tool_the_reader_never_shows_passes_after_the_bound(monkeypatch):
    monkeypatch.setattr(rg, "SEEN_WAIT_S", 0.05)
    s = _Session()
    await _person_turn(s)
    assert await s.call("NEVER") == {}
    s.close()


@pytest.mark.asyncio
async def test_no_ledger_passes_at_once():
    gate = rg.create_restatement_gate({"sdk_session_id": "x"})
    assert await gate({"tool_name": "Read", "tool_use_id": "T1"}, "T1", None) == {}


@pytest.mark.asyncio
async def test_the_catch_all_instance_leaves_bash_and_ask_to_their_own():
    s = _Session(skip_tools=("Bash", "AskUserQuestion"))
    await _person_turn(s)
    await s.feed(_tool_use("T1"))
    assert await s.call("T1", tool="Bash") == {}
    s.close()


@pytest.mark.asyncio
async def test_a_session_that_carries_a_run_is_never_checked(monkeypatch):
    monkeypatch.undo()   # the real _carries_a_run
    from core.project_agent_session import set_pin
    from core.session_router import TASK_ENV_KEY

    async def _refused(ctx_update):
        s = _Session()
        ctx_update(s.ctx)
        await _person_turn(s)
        await s.feed(_tool_use("T1"))
        out = await s.call("T1")
        s.close()
        return _denied(out)

    assert not await _refused(lambda c: c.update({TASK_ENV_KEY: {"CLAUDE_ENV_FILE": "/x"}}))
    assert not await _refused(lambda c: set_pin(c, {"brain": "B", "mode": "code-change"}))
    # the same turn in a plain session is refused (the two above passed for their marker)
    assert await _refused(lambda c: set_pin(c, None))


# ── steer: a person's message written into a running turn ───────────────────

@pytest.mark.asyncio
async def test_a_person_steer_starts_its_own_segment_and_another_steer_does_not():
    s = _Session()
    await _person_turn(s)
    await s.feed(_text("Listing them."), _tool_use("T1"))
    assert await s.call("T1") == {}
    s.reader.claim(U2, "steer", client_id="c2", person_key="M2")
    await s.feed(_tool_result("T1"), _echo(U2), _tool_use("T2"))
    assert _denied(await s.call("T2"))
    s.reader.claim(U3, "steer", client_id="c3")       # not the person's words
    await s.feed(_tool_result("T2"), _echo(U3), _tool_use("T3"))
    assert await s.call("T3") == {}
    s.close()


# ── the person's message id reaches the claim ────────────────────────────────

@pytest.mark.asyncio
async def test_a_send_claims_with_the_person_key_and_a_continuation_without():
    from core.session_router import SessionRouter
    from core.streaming_orchestrator import write_user_message
    from tests.test_steer_send import _SDK, _router
    router: SessionRouter = _router()
    unit = router.get_or_create_unit("s-restate-send", "default")
    sdk = _SDK()
    unit._client = sdk
    unit._start_stream_reader(sdk)
    unit._turn_person_key = "M1"
    human = await write_user_message(unit, "list the files", kind="human")
    leak = await write_user_message(unit, "continue", kind="leak")
    assert human.person_key == "M1" and leak.person_key is None
    unit._stream_reader.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("origin,refused", [("person", True), ("system", False)])
async def test_the_router_marks_a_person_steer_and_no_other(origin, refused):
    from tests.test_steer_send import _Busy
    b = _Busy(f"s-restate-steer-{origin}")
    # the router creates the hook context before the first spawn starts the reader
    b.reader.close()
    b.unit._hook_session_context = {"sdk_session_id": b.sid}
    b.unit._start_stream_reader(b.sdk)
    b.reader = b.unit._stream_reader
    b.unit._turn_stream = b.reader.claim("00000000-0000-4000-8000-0000000000c1", "human")
    await b.open_turn()
    events = await b.send(input_origin=origin)
    assert events and events[0].get("steer") is True
    (msg,) = b.sdk.written
    b.sdk.feed([_tool_result("t1"), _echo(msg["uuid"]), _tool_use("T9")])
    await _settle(b.sdk)
    gate = rg.create_restatement_gate(b.unit._hook_session_context)
    out = await gate({"tool_name": "Bash", "tool_use_id": "T9"}, "T9", None)
    assert _denied(out) is refused
    b.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("origin,expect_key,drained", [
    ("person", True, None), ("system", False, None), ("system", True, "q-drained")])
async def test_the_router_send_carries_the_person_key_only_for_the_person(
        monkeypatch, origin, expect_key, drained):
    from core.session_unit import SessionUnit
    from tests.test_steer_send import _router
    seen = {}

    async def _send(self, query_content, options, app_session_id=None, config=None, sender_key=None):
        seen["key"] = self._turn_person_key
        yield {"type": "result", "subtype": "success"}

    monkeypatch.setattr(SessionUnit, "send", _send)
    router = _router()
    sid = f"s-restate-route-{origin}-{drained}"
    out = []
    extra = {"_drained_pending": True, "_drained_person_key": drained} if drained else {}
    async for ev in router.run_conversation(agent_id="default", user_message="list the files",
                                            session_id=sid, client_id=f"c-{sid}",
                                            input_origin=origin, **extra):
        out.append(ev)
    assert "key" in seen, out
    assert (seen["key"] is not None) is expect_key
    if drained:
        assert seen["key"] == drained
    unit = router._units.get(sid)
    assert unit is None or unit._turn_person_key is None     # cleared after the send


# ── registration ─────────────────────────────────────────────────────────────

def _registrations(monkeypatch, agent_config):
    from core import hook_builder
    from core.permission_manager import permission_manager
    recorded = []
    original = hook_builder.HookRegistry.register

    def _spy(self, event, hook, name, matcher=None, no_timeout=False):
        recorded.append((event, matcher, name))
        return original(self, event, hook, name, matcher=matcher, no_timeout=no_timeout)

    monkeypatch.setattr(hook_builder.HookRegistry, "register", _spy)
    asyncio.run(hook_builder.build_hooks(
        agent_config=agent_config, enable_skills=False, enable_mcp=False,
        resume_session_id="restate-sess", session_context={"sdk_session_id": "restate-sess"},
        permission_manager=permission_manager,
    ))
    return recorded


def _group(recorded, matcher):
    return [n for e, m, n in recorded if e == "PreToolUse" and m == matcher]


def test_registered_first_where_a_gate_would_ask_the_person(monkeypatch):
    rec = _registrations(monkeypatch, {"id": "default"})
    bash, ask, any_tool = _group(rec, "Bash"), _group(rec, "AskUserQuestion"), _group(rec, None)
    assert bash[0] == "restatement_gate_bash" and "dangerous_command_gate" in bash
    assert ask[0] == "restatement_gate_ask" and "ask_question_gate" in ask
    assert any_tool.index("restatement_gate") < any_tool.index("external_approval_gate")


def test_not_registered_in_a_session_nobody_watches(monkeypatch):
    rec = _registrations(monkeypatch, {"id": "default", "unattended": True})
    assert not [n for _e, _m, n in rec if n.startswith("restatement_gate")]


# ── a queued message of the person's (drained later, or coalesced into a send) ──

def test_person_message_ids_names_only_rows_the_person_wrote(tmp_path, monkeypatch):
    """The kinds record_user_input_parts writes: user_message for the person's send,
    system_prompt for any other (both under the row id as ref)."""
    import sqlite3
    from core import session_inputs
    data = tmp_path / "data.db"
    with sqlite3.connect(data) as conn:
        conn.execute("""CREATE TABLE session_inputs (
            event_id TEXT PRIMARY KEY, session_id TEXT NOT NULL, kind TEXT NOT NULL,
            trust TEXT NOT NULL, content_hash TEXT NOT NULL, ref TEXT, root_id TEXT,
            created_at TEXT NOT NULL)""")
        conn.executemany("INSERT INTO session_inputs VALUES(?,?,?,?,?,?,?,?)", [
            ("e1", "s1", "user_message", "user", "h", "row-person", "r", "t"),
            ("e2", "s1", "system_prompt", "external", "h", "row-wake", "r", "t"),
            ("e3", "s2", "user_message", "user", "h", "row-other-session", "r", "t"),
        ])
    monkeypatch.setattr(session_inputs, "_db_path", lambda: data)
    got = session_inputs.person_message_ids(
        "s1", ["row-person", "row-wake", "row-none", "row-other-session"])
    assert got == frozenset({"row-person"})


@pytest.mark.asyncio
@pytest.mark.parametrize("person_rows,expect", [({"q2"}, "q2"), (set(), None)])
async def test_the_drain_carries_the_first_person_row_to_the_turn(monkeypatch, person_rows, expect):
    from unittest.mock import MagicMock
    from core import session_inputs, session_pending
    from core.session_pending import PendingMessage
    from core.session_router import SessionRouter
    from core.session_unit import SessionState
    sid = "s-restate-drain"
    rows = [PendingMessage(id=i, session_id=sid, pending_seq=n, user_message=t, content=None,
                           created_at="2026-01-01")
            for n, (i, t) in enumerate([("q1", "[App note] stop"), ("q2", "and the tests"),
                                        ("q3", "x")], 1)]

    async def _claim(_sid):
        return rows

    async def _noop(*_a, **_k):
        return None
    monkeypatch.setattr(session_pending, "claim_pending_batch", _claim)
    monkeypatch.setattr(session_pending, "mark_sent_batch", _noop)
    monkeypatch.setattr(session_pending, "rollback_claim_batch", _noop)
    monkeypatch.setattr(session_inputs, "person_message_ids",
                        lambda s, ids: frozenset(i for i in ids if i in person_rows))
    router = SessionRouter(prompt_builder=MagicMock())
    unit = MagicMock()
    unit.session_id, unit.agent_id, unit.is_alive = sid, "agent-1", True
    unit.state, unit.has_outstanding_tool_use, unit._last_drained_seqs = SessionState.IDLE, False, []
    unit.cli_quiescent = True
    router._units[sid] = unit
    monkeypatch.setattr(router, "is_busy", lambda _sid: False)
    calls: list[dict] = []

    def _run(**kwargs):
        calls.append(kwargs)

        async def _agen():
            yield {"type": "result", "sessionId": sid}
        return _agen()
    router.run_conversation = _run  # type: ignore[assignment]
    try:
        await router.drain_pending(sid)
    finally:
        task = router._drain_worker_task
        if task is not None and not task.done():
            task.cancel()
    assert len(calls) == 1 and calls[0]["_drained_person_key"] == expect


@pytest.mark.asyncio
async def test_a_send_that_coalesces_a_queued_person_row_is_the_persons(monkeypatch):
    from core import session_inputs
    from core.session_pending import PendingMessage
    from core.session_router import SessionRouter
    from core.session_unit import SessionUnit
    from tests.test_steer_send import _router
    seen = {}

    async def _send(self, query_content, options, app_session_id=None, config=None, sender_key=None):
        seen["key"] = self._turn_person_key
        yield {"type": "result", "subtype": "success"}

    async def _claimed(self, unit, session_id):
        return [PendingMessage(id="q-person", session_id=session_id, pending_seq=1,
                               user_message="also run the tests", content=None,
                               created_at="2026-01-01")]

    monkeypatch.setattr(SessionUnit, "send", _send)
    monkeypatch.setattr(SessionRouter, "_claim_cold_spawn_pending", _claimed)
    monkeypatch.setattr(session_inputs, "person_message_ids",
                        lambda s, ids: frozenset(i for i in ids if i == "q-person"))
    router = _router()
    sid = "s-restate-coalesce"
    async for _ev in router.run_conversation(agent_id="default", user_message="[Swarm Out auto-continue] go",
                                             session_id=sid, client_id=f"c-{sid}"):
        pass
    assert seen.get("key") == "q-person"


@pytest.mark.asyncio
@pytest.mark.parametrize("end", ["result", "idle"])
async def test_a_turn_end_closes_the_persons_segment(end):
    """A frame of a turn the CLI starts without an init after a person turn that wrote
    no text and called nothing (ended by its result, or abandoned by an idle) is not
    that person's first call."""
    from tests.test_cli_stream_reader_steer import _result
    s = _Session()
    await _person_turn(s)
    await s.feed(_thinking_then_blank("x"), *([_result()] if end == "result" else []),
                 _state("idle"))
    await s.feed(_tool_use("T1"))
    assert await s.call("T1") == {}
    s.close()


@pytest.mark.asyncio
async def test_a_person_turn_that_opens_on_a_tool_use_refuses_that_first_call():
    """No init before the turn's first frame: the frame opens the claimant's turn and
    is that turn's first call; the second call passes."""
    s = _Session()
    s.reader.claim(U1, "human", person_key="M1")
    await s.feed(_state("running"), _tool_use("T1"), _tool_use("T2"))
    first, second = await s.call("T1"), await s.call("T2")
    assert _denied(first) and second == {}
    s.close()


@pytest.mark.asyncio
async def test_a_frame_whose_routing_failed_is_still_recorded(monkeypatch):
    monkeypatch.setattr(rg, "SEEN_WAIT_S", 0.05)
    s = _Session()
    await _person_turn(s)

    def _broken(msg):
        raise RuntimeError("routing failed")
    s.reader._dispatch = _broken
    await s.feed(_tool_use("T1"))
    assert _denied(await s.call("T1"))
    s.close()
