"""The one mid-turn reminder to judge again where work runs (core/placement_nudge).

Questions: does it come once per turn, on the first sub-agent that can write or after 20 minutes, also with
parallel calls and a steered message; not on a wake, a sub-agent's call, a worker, a session
nobody watches or a run's session; not when the turn dispatched, is dispatching or recorded
``stay``; are the sub-agents that only read not counted; does an answered
question leave the 20 minutes running; is the turn's end recorded once; does an error in the hook
never touch the tool call; and is a person without a Hive never reminded?
"""
from __future__ import annotations

import asyncio
import json
import time
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from claude_agent_sdk import TextBlock, ToolUseBlock

from core import placement_nudge as pn, placement_record, placement_state as ps, swarm_out
from core import swarm_out_dispatch_index as index
from core.awake_clock import awake_time
from core.parallel_nudge import NUDGE
from core.placement_state import Machine
from core.restatement_gate import ledger_for
from core.session_unit import SessionState, SessionUnit

SID = "11111111-2222-4333-8444-000000000001"


@pytest.fixture(autouse=True)
def world(monkeypatch):
    """A Hive has room; the session carries no run and sent nothing."""
    monkeypatch.setattr(ps, "_FACTS", ps.Facts(
        time.time(), (Machine("elastic", "agentcore", False), Machine("desk-1", "ssh", True)), 0, True))
    monkeypatch.setattr(pn, "_has_a_run", _no_run)
    index._reset()
    swarm_out._SENDING.clear()
    yield
    index._reset()
    swarm_out._SENDING.clear()


async def _no_run(ctx):
    return False


class Turn:
    """A session's hook context with its real ledger and the two hooks."""

    def __init__(self, person="M1", minutes=0.0, audience=True):
        self.ctx = {"sdk_session_id": SID, pn.AUDIENCE_KEY: audience}
        self.count, self.remind = pn.create_placement_nudge_hooks(self.ctx)
        self.n = 0
        self.begin("t1", person, minutes)

    def begin(self, turn, person, minutes=0.0):
        self.ctx.update(_turn_id=turn, _turn_started_at=awake_time() - minutes * 60,
                        _turn_started_wall=time.time() - minutes * 60)
        ledger_for(self.ctx).start(person)

    def use(self, tool="Read", **tool_input):
        """The CLI's stream shows a call: its hook input."""
        self.n += 1
        ledger_for(self.ctx).observe(SimpleNamespace(content=[
            TextBlock("on it"), ToolUseBlock(id=f"u{self.n}", name=tool, input=tool_input)]))
        return {"tool_name": tool, "tool_use_id": f"u{self.n}", "tool_input": tool_input}

    async def call(self, tool="Read", agent_id=None, **tool_input):
        """One whole call; the text it was given, or None."""
        call = {**self.use(tool, **tool_input), **({"agent_id": agent_id} if agent_id else {})}
        assert await self.count(call, call["tool_use_id"], None) == {}
        return _text(await self.remind(call, call["tool_use_id"], None))


def _text(out):
    assert "decision" not in out and "permissionDecision" not in (out.get("hookSpecificOutput") or {})
    return (out.get("hookSpecificOutput") or {}).get("additionalContext")


def _flush():
    """Wait for the rows queued on the pool: each of its threads takes one of these."""
    from core import executors
    for f in [executors.get_pool("io").submit(time.sleep, 0.01) for _ in range(12)]:
        f.result()


def _events():
    _flush()
    return [(r["event"], r["turn"]) for r in placement_record.rows()]


# ── when it comes ────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_the_first_sub_agent_that_can_write_brings_one_reminder():
    t = Turn()
    text = await t.call("Task", prompt="x")
    assert "has started a sub-agent that can write" in text and "elastic; desk-1 (private network)" in text
    assert "AGENT R1" in text and "swarm_out stay --why person|local|private|small|finishing|other" in text
    assert "Name the parts" in text and "--here" in text and "--rest" in text
    assert "often right" not in text
    assert len(text.split()) <= 80
    assert await t.call("Agent") is None and await t.call() is None
    _flush()
    [row] = placement_record.rows()
    assert (row["session"], row["turn"], row["event"], row["trigger"], row["machines"]) == (
        SID, "t1", "reminded", "subagents", ["elastic", "desk-1"])


@pytest.mark.asyncio
async def test_a_foreground_agents_start_is_enough():
    """A foreground agent that has not ended: only its start is known when the next result
    comes."""
    t = Turn()
    call = t.use("Agent", subagent_type="general-purpose")
    await t.count(call, call["tool_use_id"], None)
    assert "a sub-agent that can write" in await t.call("Read")


@pytest.mark.asyncio
async def test_twenty_minutes_bring_it():
    assert await Turn(minutes=19).call() is None
    text = await Turn(minutes=21).call()
    assert "over 20 minutes" in text
    _flush()
    assert placement_record.rows()[0]["trigger"] == "long"


@pytest.mark.asyncio
async def test_parallel_calls_and_a_steered_message_give_one(monkeypatch):
    async def slow(ctx):
        await asyncio.sleep(0.02)
        return False
    monkeypatch.setattr(pn, "_has_a_run", slow)
    t = Turn(minutes=30)
    calls = [t.use() for _ in range(5)]
    got = [_text(o) for o in await asyncio.gather(*(t.remind(c, c["tool_use_id"], None) for c in calls))]
    assert sum(x is not None for x in got) == 1
    ledger_for(t.ctx).start("M2")                       # the person steers into the same turn
    assert await t.call() is None
    assert _events() == [("reminded", "t1")]
    t.begin("t2", "M3", minutes=30)                     # their next turn may be reminded again
    assert await t.call() is not None


@pytest.mark.asyncio
async def test_a_system_note_read_mid_turn_does_not_undo_whose_turn_it_is():
    t = Turn()
    assert await t.call() is None
    ledger_for(t.ctx).start(None)
    assert await t.call("Agent") is not None


# ── when it does not ─────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_not_on_a_turn_the_person_did_not_start_nor_a_sub_agents_call():
    assert await Turn(person=None, minutes=30).call() is None            # a wake, a job, a CLI turn
    t = Turn(minutes=30)
    assert await t.call(agent_id="a1") is None
    t = Turn()
    for _ in range(3):
        assert await t.call("Agent", agent_id="a1") is None              # a sub-agent's own agents
    assert await t.call() is None
    assert _events() == []


@pytest.mark.asyncio
async def test_not_where_the_hive_line_may_not_go():
    assert await Turn(minutes=30, audience=False).call() is None
    t = Turn(minutes=30)
    del t.ctx[pn.AUDIENCE_KEY]
    assert await t.call() is None


@pytest.mark.asyncio
async def test_sub_agents_that_only_read_are_not_counted():
    t = Turn()
    for kind in ("pipeline-expert", "Explore", "Plan", "Explore"):
        assert await t.call("Agent", subagent_type=kind) is None
    assert await t.call("Agent", subagent_type="fork") is not None
    t.begin("t2", "M2")                                  # an earlier turn's writer is not this turn's
    assert await t.call() is None


@pytest.mark.asyncio
async def test_not_when_no_machine_has_room_or_none_is_known(monkeypatch):
    t = Turn(minutes=30)
    monkeypatch.setattr(ps, "_FACTS", None)
    assert await t.call() is None
    ps.note({"hives": [], "open_runs": 0})
    assert await t.call() is None
    assert _events() == []
    ps.note({"hives": [{"name": "h1", "status": "running", "carrier": "ec2"}]})
    assert "h1" in await t.call()                       # nothing was used up: one has room now


def _sent(at, session=SID):
    index.record({"dispatched_from": session, "dispatch_id": f"so_{uuid.uuid4().hex[:12]}",
                  "sent_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(at))})


@pytest.mark.asyncio
async def test_not_when_the_turn_dispatched():
    t = Turn(minutes=30)
    _sent(time.time() - 60)
    assert await t.call() is None
    index._reset()
    _sent(time.time() - 45 * 60)                        # an earlier turn's run
    _sent(time.time() - 60, session="another-session")
    assert await t.call() is not None


@pytest.mark.asyncio
async def test_not_while_a_dispatch_of_it_is_on_its_way(monkeypatch):
    from routers import swarm_out as routes
    from tests.test_swarm_out_plans import _as
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    t = Turn(minutes=30)
    seen = []

    async def during(*a, **k):
        seen.append(await t.call())
        return {"ok": True}

    async def batch(items):
        return [await during()]
    monkeypatch.setattr(swarm_out, "dispatch_spec", during)
    monkeypatch.setattr(swarm_out, "dispatch_batch", batch)
    item = {"title": "t", "task": "x", "brain": "B", "revision": "r"}
    await routes.dispatch(routes.DispatchBody(**item), _as(SID))
    await routes.dispatch_batch(routes.BatchBody(items=[item]), _as(SID))
    assert seen == [None, None] and swarm_out._SENDING == {}
    assert await t.call() is not None                   # both failed to leave a row: still undecided


@pytest.mark.asyncio
async def test_not_after_stay_in_that_turn(monkeypatch):
    from core import session_registry
    t = Turn(minutes=30)
    monkeypatch.setattr(session_registry, "session_router", SimpleNamespace(
        get_unit=lambda s: SimpleNamespace(_hook_session_context=t.ctx, state=SessionState.STREAMING)
        if s == SID else None))

    def full(*a, **k):
        raise OSError("disk full")
    with monkeypatch.context() as m:
        m.setattr(placement_record, "append", full)
        with pytest.raises(OSError):
            await pn.record_stay(SID, "local")          # not recorded: it does not count
    assert pn._STAYED not in t.ctx
    assert await pn.record_stay(SID, "local") is True
    assert await t.call() is None
    t.begin("t2", "M2", minutes=30)
    assert await t.call() is not None


@pytest.mark.asyncio
async def test_not_in_a_session_that_carries_or_drives_a_run(monkeypatch):
    from core import pipeline_human, project_agent_session
    from core.session_router import TASK_ENV_KEY
    monkeypatch.undo()                                  # the real _has_a_run
    monkeypatch.setattr(ps, "_FACTS", ps.Facts(time.time(), (Machine("elastic", "agentcore", False),), 0, True))
    pin, owned = {"v": None}, {"v": []}

    async def current_pin(ctx):
        return pin["v"]
    monkeypatch.setattr(project_agent_session, "current_pin", current_pin)
    monkeypatch.setattr(pipeline_human, "owned_runs", lambda sid: owned["v"] if sid == SID else [])
    monkeypatch.setattr(placement_record, "append", lambda *a, **k: None)
    owned["v"] = ["run_1"]
    assert await Turn(minutes=30).call() is None
    owned["v"], pin["v"] = [], {"brain": "B"}
    assert await Turn(minutes=30).call() is None
    pin["v"] = None
    t = Turn(minutes=30)
    t.ctx[TASK_ENV_KEY] = {"X": "1"}
    assert await t.call() is None
    assert await Turn(minutes=30).call() is not None


# ── it never touches the call ────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_an_error_gives_an_empty_answer(monkeypatch):
    async def boom(ctx):
        raise RuntimeError("store")
    t = Turn(minutes=30)
    monkeypatch.setattr(pn, "_has_a_run", boom)
    assert await t.call() is None
    count, remind = pn.create_placement_nudge_hooks(None)
    for bad in (None, {}, {"tool_name": "Agent", "tool_input": "?"}):
        assert await count(bad, None, None) == {} and await remind(bad, None, None) == {}


@pytest.mark.asyncio
async def test_a_record_that_cannot_be_written_does_not_hold_the_reminder(monkeypatch):
    def full(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(placement_record, "append", full)
    assert await Turn(minutes=30).call() is not None
    _flush()


@pytest.mark.asyncio
async def test_a_check_cut_short_by_the_chains_time_gives_the_reminder_back_once(monkeypatch):
    async def hang(ctx):
        await asyncio.sleep(30)
    monkeypatch.setattr(pn, "_has_a_run", hang)
    t = Turn(minutes=30)

    async def cut():
        call = t.use()
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(t.remind(call, call["tool_use_id"], None), 0.02)
    await cut()
    assert _events() == []                              # nothing recorded that the agent never saw
    monkeypatch.setattr(pn, "_has_a_run", _no_run)
    assert await t.call() is not None                   # the next result brings it
    t.begin("t2", "M2", minutes=30)
    monkeypatch.setattr(pn, "_has_a_run", hang)
    await cut()
    await cut()
    assert await t.call() is None                       # twice too slow: no call waits a third time


@pytest.mark.asyncio
async def test_a_turn_that_ends_during_the_check_is_not_reminded(monkeypatch):
    t = Turn(minutes=30)

    async def stopped(ctx):
        pn.turn_ended(t.ctx)
        return False
    monkeypatch.setattr(pn, "_has_a_run", stopped)
    assert await t.call() is None
    assert _events() == [] and pn._OPEN not in t.ctx


@pytest.mark.asyncio
async def test_the_late_end_of_one_turn_does_not_end_the_next():
    """The end of a turn is told after its last rows are written; a channel message can have
    begun the next one by then."""
    from tests.test_placement import _router, _turn
    t = Turn(minutes=30)
    assert await t.call() is not None
    pn.turn_ended(t.ctx, "t0")
    assert _events() == [("reminded", "t1")] and pn._ENDED not in t.ctx
    pn.turn_ended(t.ctx, "t1")
    assert _events() == [("reminded", "t1"), ("ended", "t1")]
    router, sid = _router(), f"place-{uuid.uuid4()}"

    def next_begins(unit):
        unit._hook_session_context.update({"_turn_id": "next", pn._OPEN: "next"})
    await _turn(router, sid, "go", during=next_begins)
    assert router.get_unit(sid)._hook_session_context[pn._OPEN] == "next"
    assert len(_events()) == 2


@pytest.mark.asyncio
async def test_a_dispatch_that_is_refused_during_the_check_leaves_the_reminder(monkeypatch):
    t = Turn(minutes=30)
    mark = swarm_out.sending(SID)

    async def dispatching(ctx):
        mark.__enter__()
        return False
    monkeypatch.setattr(pn, "_has_a_run", dispatching)
    assert await t.call() is None
    mark.__exit__(None, None, None)
    monkeypatch.setattr(pn, "_has_a_run", _no_run)
    assert await t.call() is not None


# ── in the real hook chain ───────────────────────────────────────────────────

async def _hooks(ctx, **config):
    from core.hook_builder import build_hooks
    hooks, _, _ = await build_hooks(
        agent_config={"global_user_mode": True, **config}, enable_skills=False, enable_mcp=False,
        resume_session_id=None, session_context=ctx, permission_manager=MagicMock())
    return {e: [fn for m in hooks[e] if m.matcher is None for fn in m.hooks] for e in ("PreToolUse", "PostToolUse")}


async def _run(hooks, event, call):
    got = [await fn({"hook_event_name": event, "session_id": "x", **call}, call["tool_use_id"], None) for fn in hooks[event]]
    return [g for g in got if g]


@pytest.mark.asyncio
async def test_a_refused_start_is_not_counted():
    """The restatement gate refuses the first call of a turn that has no text: no sub-agent
    started. The same call made again starts one."""
    t = Turn()
    hooks = await _hooks(t.ctx)
    ledger = ledger_for(t.ctx)
    for tid in ("a1", "a2"):
        ledger.observe(SimpleNamespace(content=[ToolUseBlock(id=tid, name="Agent", input={})]))
        got = await _run(hooks, "PreToolUse", {"tool_name": "Agent", "tool_use_id": tid, "tool_input": {}})
        refused = any((g.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny" for g in got)
        assert refused is (tid == "a1")
        assert t.ctx.get(pn._WRITER) == (None if refused else "t1")


@pytest.mark.asyncio
async def test_a_person_without_a_hive_gets_the_hooks_output_of_before(monkeypatch):
    monkeypatch.setattr(ps, "_FACTS", None)
    ps.note({"hives": [], "open_runs": 0})
    t = Turn(minutes=60)
    hooks = await _hooks(t.ctx)
    call = t.use()
    assert await _run(hooks, "PostToolUse", call) == [
        {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": NUDGE}}]
    assert await _run(hooks, "PostToolUse", call) == []


@pytest.mark.asyncio
async def test_with_a_hive_the_chain_delivers_both():
    t = Turn(minutes=60)
    [out] = await _run(await _hooks(t.ctx), "PostToolUse", t.use())
    text = _text(out)
    assert text.startswith(NUDGE) and "[Placement]" in text


@pytest.mark.asyncio
@pytest.mark.parametrize("config,mode", [({"unattended": True}, None), ({}, "hive")])
async def test_not_registered_for_a_worker_or_a_session_nobody_watches(monkeypatch, config, mode):
    if mode:
        monkeypatch.setenv("SWARMAI_MODE", mode)
    t = Turn(minutes=60)
    got = await _run(await _hooks(t.ctx, **config), "PostToolUse", t.use())
    assert "[Placement]" not in json.dumps(got)


# ── the turn's clock and its end ─────────────────────────────────────────────

def _unit(ctx=None):
    unit = SessionUnit(session_id=SID, agent_id="default")
    unit._hook_session_context = ctx if ctx is not None else {"sdk_session_id": SID}
    return unit


@pytest.mark.asyncio
async def test_an_answered_question_does_not_restart_the_twenty_minutes(monkeypatch):
    from core import session_unit
    clock = {"now": awake_time()}
    monkeypatch.setattr(session_unit, "awake_time", lambda: clock["now"])
    monkeypatch.setattr(pn, "awake_time", lambda: clock["now"])
    t = Turn()
    unit = _unit(t.ctx)
    unit._transition(SessionState.IDLE)
    unit._reset_turn_state()
    ledger_for(t.ctx).start("M1")
    unit._transition(SessionState.STREAMING)
    began = clock["now"]
    clock["now"] += 15 * 60
    assert await t.call() is None
    unit._transition(SessionState.WAITING_INPUT)
    unit._transition(SessionState.STREAMING)            # answered: the stream's clock starts again
    clock["now"] += 6 * 60
    assert unit._streaming_start_time > began == t.ctx["_turn_started_at"]
    assert "over 20 minutes" in await t.call()
    unit._reset_turn_state()                            # a new turn starts a new one
    assert t.ctx["_turn_started_at"] == clock["now"]


@pytest.mark.asyncio
async def test_a_reminded_turns_end_is_recorded_once_and_a_question_is_not_its_end():
    from tests.test_placement import _router, _turn
    router = _router()
    sid = f"place-{uuid.uuid4()}"

    def remind(unit):
        unit._hook_session_context[pn._OPEN] = unit._hook_session_context["_turn_id"]
    await _turn(router, sid, "go", during=remind)
    first = router.get_unit(sid)._hook_session_context["_turn_id"]
    assert _events() == [("ended", first)]
    await _turn(router, sid, "short one")               # not reminded: no row
    await _turn(router, sid, "ask me", during=remind, ends_in=SessionState.WAITING_INPUT)
    unit = router.get_unit(sid)
    asked = unit._hook_session_context["_turn_id"]
    assert _events() == [("ended", first)]              # it waits for an answer
    unit._reset_turn_state()                            # stopped there; another turn begins
    assert _events() == [("ended", first), ("ended", asked)]


# ── before local code work starts (session_worktree create) ──────────────────

def _runs(monkeypatch, t, state=SessionState.STREAMING):
    from core import session_registry
    monkeypatch.setattr(session_registry, "session_router", SimpleNamespace(
        get_unit=lambda s: SimpleNamespace(_hook_session_context=t.ctx, state=state) if s == SID else None))


@pytest.mark.asyncio
async def test_a_turn_that_starts_code_is_asked_where_its_parts_run(monkeypatch):
    t = Turn()
    _runs(monkeypatch, t)
    got = await pn.at_start(SID)
    assert got["machines"] == ["elastic", "desk-1"]
    for said in ("Before the first line is written", "elastic; desk-1 (private network)", "Name the parts",
                 "send out now what stands alone", "record what stays", "swarm_out stay --why"):
        assert said in got["instruction"], said
    assert await pn.at_start(SID) == got and _events() == []         # nothing recorded, nothing used up
    assert await t.call("Agent") is not None                          # the reminder on the way still comes


@pytest.mark.asyncio
async def test_nothing_is_asked_at_the_start_when_it_was_said_or_may_not_be_told(monkeypatch):
    t = Turn()
    _runs(monkeypatch, t)
    assert await pn.at_start(None) is None and await pn.at_start("another-session") is None
    assert await pn.record_stay(SID, "small") and await pn.at_start(SID) is None          # a stay of this turn
    t.begin("t2", "M2")
    assert await pn.at_start(SID) is not None
    _sent(time.time())
    assert await pn.at_start(SID) is None                             # it dispatched
    index._reset()
    monkeypatch.setattr(ps, "_FACTS", ps.Facts(time.time(), (), 0, True))
    assert await pn.at_start(SID) is None                             # none has room
    monkeypatch.setattr(ps, "_FACTS", None)
    assert await pn.at_start(SID) is None                             # not known
    ps.note({"hives": [{"name": "h1", "status": "running", "carrier": "ec2"}]})
    assert (await pn.at_start(SID))["machines"] == ["h1"]
    t.ctx[pn.AUDIENCE_KEY] = False                                    # a channel's, or one nobody watches
    assert await pn.at_start(SID) is None
    t.ctx[pn.AUDIENCE_KEY] = True
    _runs(monkeypatch, t, SessionState.IDLE)
    assert await pn.at_start(SID) is None
    _runs(monkeypatch, t)

    async def a_run(ctx):
        return True
    monkeypatch.setattr(pn, "_has_a_run", a_run)
    assert await pn.at_start(SID) is None
