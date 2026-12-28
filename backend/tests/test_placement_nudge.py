"""How long a chat executed here, and the note that says so (core/placement_count, core/placement_nudge).

Questions: does the note come once a chat executed 10 minutes and again after each further 20, across
turns, whoever started them, also when short commands add up, a command failed or parallel calls end at
once; does a dispatch begin the count again and a stay leave it running, so that neither silences it;
are conducting commands, waiting for the person, a sub-agent's own calls, another person's channel
session, a worker and a session nobody watches left out; does it wait while no Hive has room; does an
error or a slow check never touch the call; and is the record written for a person with a Hive only?
"""
from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections import deque
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from core import placement_count as pc, placement_nudge as pn, placement_record, placement_state as ps, swarm_out
from core import swarm_out_dispatch_index as index
from core.awake_clock import awake_time
from core.parallel_nudge import NUDGE
from core.permission_manager import permission_manager
from core.placement_state import Machine
from core.session_unit import SessionState, SessionUnit

SID = "11111111-2222-4333-8444-000000000001"
TESTS = "npm test"


@pytest.fixture(autouse=True)
def world(monkeypatch):
    """A Hive has room; the session carries no run and sent nothing."""
    monkeypatch.setattr(ps, "_FACTS", ps.Facts(
        time.time(), (Machine("elastic", "agentcore", False), Machine("desk-1", "ssh", True)), 0, True))
    monkeypatch.setattr(pn, "_has_a_run", _no_run)
    monkeypatch.setattr(pc, "_unwritten", 0.0)
    permission_manager._waits.clear()
    index._reset()
    swarm_out._SENDING.clear()
    yield
    permission_manager._waits.clear()
    index._reset()
    swarm_out._SENDING.clear()


async def _no_run(ctx):
    return False


class Chat:
    """A session's hook context with the hooks of both events. Its turn began long ago, so that
    a command's time is its own."""

    def __init__(self, audience=True):
        self.ctx = {"sdk_session_id": SID, pn.AUDIENCE_KEY: audience}
        self.hooks = {e: pn.create_placement_nudge_hook(self.ctx, e) for e in ("PostToolUse", "PostToolUseFailure")}
        self.n = 0
        self.begin("t1")

    def begin(self, turn, minutes=600.0):
        self.ctx.update(_turn_id=turn, _turn_started_at=awake_time() - minutes * 60,
                        _turn_started_wall=time.time() - 1)

    def use(self, minutes=0.0, command=TESTS, tool="Bash", **more):
        self.n += 1
        said = {"command": command} if tool == "Bash" else more.pop("said", {})
        return {"tool_name": tool, "tool_use_id": f"u{self.n}", "tool_input": said,
                "duration_ms": round(minutes * 60_000), **more}

    async def ran(self, minutes=0.0, command=TESTS, event="PostToolUse", **more):
        """One whole call that took *minutes*; the note it was given, or None."""
        return _text(await self.hooks[event](self.use(minutes, command, **more), f"u{self.n}", None), event)


def _text(out, event="PostToolUse"):
    assert "decision" not in out and "permissionDecision" not in (out.get("hookSpecificOutput") or {})
    if out:
        assert out["hookSpecificOutput"]["hookEventName"] == event
    return (out.get("hookSpecificOutput") or {}).get("additionalContext")


def _flush():
    """Wait for the rows queued on the pool: each of its threads takes one of these."""
    from core import executors
    for f in [executors.get_pool("io").submit(time.sleep, 0.01) for _ in range(12)]:
        f.result()


def _rows(event):
    _flush()
    return [r for r in placement_record.rows() if r["event"] == event]


def _sent(at, session=SID):
    index.record({"dispatched_from": session, "dispatch_id": f"so_{uuid.uuid4().hex[:12]}",
                  "sent_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(at))})


def _ago(monkeypatch, minutes):
    """The rest of the test runs *minutes* later on the wall clock (the facts stay fresh)."""
    now = time.time() + minutes * 60
    monkeypatch.setattr(pc.time, "time", lambda: now)
    monkeypatch.setattr(ps, "_FACTS", ps.Facts(now, ps._FACTS.machines, 0, True))


# ── when it comes ────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_it_comes_at_ten_minutes_and_after_each_further_twenty():
    c = Chat()
    assert await c.ran(9) is None
    text = await c.ran(2, "cargo build --release")
    for said in ("executed for 11 minutes on this machine in this piece of work", "`npm test` (9 minutes)",
                 "`cargo build --release` (2 minutes)", "elastic; desk-1 (private network)", "Send the rest of it out",
                 "AGENT R1", "swarm_out stay --why person|local|private|small|other`", "--here", "--rest"):
        assert said in text, said
    assert len(text.split()) <= 90
    assert await c.ran(19) is None
    assert "for 31 minutes" in await c.ran(1)
    assert await c.ran(19) is None
    assert "for 51 minutes" in await c.ran(1)
    assert [(r["session"], r["turn"], r["minutes"], r["machines"]) for r in _rows("reminded")] == [
        (SID, "t1", n, ["elastic", "desk-1"]) for n in (11, 31, 51)]


@pytest.mark.asyncio
async def test_after_a_dispatch_it_counts_again_and_comes_again(monkeypatch):
    """The chat that sent packages out and then ran everything else here."""
    c = Chat()
    assert await c.ran(8) is None
    _sent(time.time())
    assert await c.ran() is None
    _ago(monkeypatch, 60)
    text = await c.ran(11)
    assert "for 11 minutes on this machine since it last sent work out" in text and "8 minutes" not in text
    assert await c.ran(19) is None
    assert "for 31 minutes on this machine since it last sent work out" in await c.ran(1)
    _sent(time.time())                                  # it sends the rest out: the count begins again
    assert await c.ran(0.01) is None and pc.of(c.ctx).seconds < 2


@pytest.mark.asyncio
async def test_what_ran_before_the_dispatch_is_not_counted_since(monkeypatch):
    c = Chat()
    _sent(time.time())
    _ago(monkeypatch, 4)
    assert await c.ran(15) is None                      # 11 of its 15 minutes were before
    assert 239 <= pc.of(c.ctx).seconds <= 241


@pytest.mark.asyncio
async def test_another_sessions_dispatch_changes_nothing():
    c = Chat()
    await c.ran(9)
    _sent(time.time(), session="another-session")
    assert "11 minutes" in await c.ran(2)


@pytest.mark.asyncio
async def test_a_stay_does_not_silence_it(monkeypatch):
    c = Chat()
    _runs(monkeypatch, c)

    def full(*a, **k):
        raise OSError("disk full")
    assert await c.ran(11) is not None
    with monkeypatch.context() as m:
        m.setattr(placement_record, "append", full)
        with pytest.raises(OSError):
            await pn.record_stay(SID, "small")          # not recorded: it does not count
    assert pc.of(c.ctx).stayed is None and pn._STAYED not in c.ctx
    assert await pn.record_stay(SID, "small") is True
    assert await c.ran(19) is None
    assert "for 31 minutes on this machine in this piece of work, 20 minutes of it since it recorded why" in await c.ran(1)


@pytest.mark.asyncio
async def test_short_commands_add_up_across_turns_whoever_started_them():
    c = Chat()
    for i in range(119):
        c.begin(f"t{i}")
        assert await c.ran(5 / 60, "grep -rn x src") is None
    c.begin("woken")
    assert "for 10 minutes" in await c.ran(5 / 60, "grep -rn x src")


@pytest.mark.asyncio
async def test_a_command_that_failed_counts_and_can_bring_it():
    c = Chat()
    assert await c.ran(6, event="PostToolUseFailure") is None
    assert "12 minutes" in await c.ran(6, event="PostToolUseFailure")


@pytest.mark.asyncio
async def test_parallel_calls_give_one(monkeypatch):
    async def slow(ctx):
        await asyncio.sleep(0.02)
        return False
    monkeypatch.setattr(pn, "_has_a_run", slow)
    c = Chat()
    got = await asyncio.gather(*(c.hooks["PostToolUse"](c.use(3), None, None) for _ in range(5)))
    assert sum(bool(x) for x in got) == 1
    assert pc.of(c.ctx).seconds == 15 * 60


@pytest.mark.asyncio
async def test_it_waits_while_no_machine_has_room_or_none_is_known(monkeypatch):
    c = Chat()
    monkeypatch.setattr(ps, "_FACTS", None)
    assert await c.ran(15) is None
    ps.note({"hives": [{"name": "h1", "status": "stopped", "carrier": "ec2"}], "open_runs": 0})
    assert await c.ran() is None and _rows("reminded") == []
    ps.note({"hives": [{"name": "h1", "status": "running", "carrier": "ec2"}]})
    assert "h1" in await c.ran()                        # nothing was used up: one has room now


# ── sub-agents ───────────────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["general-purpose", "pipeline-expert", "Explore"])
async def test_a_sub_agents_whole_time_counts_the_ones_that_only_read_too(kind):
    c = Chat()
    said = {"subagent_type": kind, "description": "review the change"}
    text = await c.ran(11, tool="Agent", said=said)
    assert "`sub-agent review the change` (11 minutes)" in text
    c = Chat()
    assert await c.ran(30, agent_id="a1") is None       # its own command: inside its time
    assert await c.ran() is None and pc.of(c.ctx).seconds == 0


@pytest.mark.asyncio
async def test_a_background_sub_agent_counts_when_it_ends(monkeypatch):
    c = Chat()
    unit = _unit(c.ctx)
    unit._emit_cli_event = lambda *a: None
    clock = {"now": awake_time()}
    monkeypatch.setattr(pc, "awake_time", lambda: clock["now"])
    unit.background_agents.launch("bg1", "page walk")
    unit.background_agents.task_started("task1", "bg1")
    assert await c.ran() is None
    clock["now"] += 12 * 60
    unit.background_agents.task_finished("task1", "completed", tool_use_id="bg1", usage={"duration_ms": 40 * 60_000})
    assert "`sub-agent page walk` (12 minutes)" in await c.ran()     # 28 of its 40 the machine slept
    assert c.ctx[pc._AGENTS] == {}
    unit.background_agents.launch("bg2", "lost one")
    clock["now"] += 60
    unit.background_agents._agents["bg2"]["startedAt"] -= 60_000
    unit.background_agents.lose_all()                   # the CLI went away: what it ran, ran here
    assert round(pc.of(c.ctx).by["sub-agent lost one"]) == 60
    pc.agent_changed(None, {}), pc.agent_changed(c.ctx, {"status": "failed", "durationMs": "?"})     # never raises


@pytest.mark.asyncio
async def test_waiting_for_the_person_is_no_execution():
    """A sub-agent's commands waited half an hour for approvals; another's wait is not its own."""
    now = time.time()
    permission_manager._waits[SID] = deque(
        [(now - 32 * 60, now - 10 * 60, "a1"), (now - 20 * 60, now - 2 * 60, "a1"), (now - 90 * 60, now - 50 * 60, "a1"),
         (now - 35 * 60, now, "a2")])
    c = Chat()
    said = {"description": "x"}
    assert await c.ran(35, tool="Agent", said=said, tool_response={"agentId": "a1"}) is None
    assert 4.9 * 60 < pc.of(c.ctx).seconds < 5.1 * 60
    assert "`sub-agent x` (39 minutes)" in await c.ran(34, tool="Agent", said=said, tool_response={"agentId": "a3"})


@pytest.mark.asyncio
async def test_a_background_sub_agents_own_waits_are_found_by_its_id():
    c = Chat()
    unit = _unit(c.ctx)
    unit._emit_cli_event = lambda *a: None
    unit.background_agents.launch("bg1", "x")
    unit.background_agents.task_started("a1", "bg1")
    c.ctx[pc._AGENTS]["bg1"] -= 20 * 60
    now = time.time()
    permission_manager._waits[SID] = deque([(now - 15 * 60, now - 60, "a1"), (now - 19 * 60, now, "a2")])
    unit.background_agents.task_finished("a1", "completed", tool_use_id="bg1", usage={"duration_ms": 20 * 60_000})
    assert 5.9 * 60 < pc.of(c.ctx).seconds < 6.1 * 60


@pytest.mark.asyncio
async def test_a_sub_agents_commands_on_a_hive_are_no_execution_here():
    """Of its own commands only the ones run on a Hive are taken off its time, once."""
    remote = '"$SWARM_BACKEND_BIN" py -m scripts.swarm_out exec -- npm test | tail -5'
    c = Chat()
    for minutes, command, agent in ((9, remote, "a1"), (6, remote, "a1"), (3, TESTS, "a1"), (8, remote, "a2")):
        assert await c.ran(minutes, command, agent_id=agent) is None
    said = {"description": "x"}
    assert await c.ran(20, tool="Agent", said=said, tool_response={"agentId": "a1"}) is None
    assert pc.of(c.ctx).seconds == 5 * 60
    unit = _unit(c.ctx)
    unit._emit_cli_event = lambda *a: None
    unit.background_agents.launch("bg2", "y")
    unit.background_agents.task_started("a2", "bg2")
    c.ctx[pc._AGENTS]["bg2"] -= 10 * 60
    unit.background_agents.task_finished("a2", "completed", tool_use_id="bg2", usage={"duration_ms": 10 * 60_000})
    assert round(pc.of(c.ctx).by["sub-agent y"]) == 2 * 60 and c.ctx[pc._ON_HIVES] == {}


@pytest.mark.asyncio
async def test_a_sub_agent_that_failed_is_known_by_its_call():
    """A failed call brings no answer, so no agent id: the frame that started it named it."""
    c = Chat()
    unit = _unit(c.ctx)
    unit._on_reader_task("task_started", SimpleNamespace(task_id="a1", tool_use_id="u2"))
    unit._on_reader_task("task_started", SimpleNamespace(data={}))      # names nothing
    await c.ran(9, '"$SWARM_BACKEND_BIN" py -m scripts.swarm_out exec -- npm test', agent_id="a1")
    assert await c.ran(10, tool="Agent", said={"description": "x"}, event="PostToolUseFailure") is None
    assert c.n == 2 and pc.of(c.ctx).seconds == 60 and c.ctx[pc._NAMED] == {} == c.ctx[pc._ON_HIVES]


@pytest.mark.asyncio
async def test_a_background_sub_agents_command_on_a_hive_goes_on_into_the_next_turn():
    c = Chat()
    c.ctx[pc._AGENTS] = {"bg1": awake_time() - 20 * 60}
    c.begin("t2", minutes=1)
    await c.ran(15, '"$SWARM_BACKEND_BIN" py -m scripts.swarm_out exec -- npm test', agent_id="a1")
    pc.agent_changed(c.ctx, {"toolUseId": "bg1", "status": "completed", "durationMs": 20 * 60_000}, "a1")
    assert round(pc.of(c.ctx).seconds) == 5 * 60


@pytest.mark.asyncio
async def test_a_sub_agents_wait_for_a_decision_is_kept_with_its_id(tmp_path):
    from core.permission_manager import PermissionManager
    pm = PermissionManager(tmp_path / "pending.json")
    began = time.time()

    async def ask(rid, **who):
        asking = asyncio.create_task(pm.request_decision(SID, {"requestId": rid, "toolUseId": "u", **who}))
        await asyncio.sleep(0.05)
        pm.set_permission_decision(rid, "approve", "person")
        assert await asking == "approve"
    await ask("perm_1", subAgentId="a1")
    between = time.time()
    await ask("perm_2")                                 # the chat's own
    now = time.time()
    assert pm.waited(SID, "a1", began, now) == pm.waited(SID, "a1", began, between) > 0.04
    assert pm.waited("another", "a1", began, now) == pm.waited(SID, "a2", began, now) == pm.waited(SID, None, began, now) == 0
    assert pm.waited(SID, "a1", began - 10, began) == 0
    pm.clear_session(SID)
    assert pm.waited(SID, "a1", began, now) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("agent", [{}, {"agent_id": "a1"}])
@pytest.mark.parametrize("gate,call", [
    ("create_dangerous_command_gate", {"tool_name": "Bash", "tool_input": {"command": "sudo true"}}),
    ("create_external_approval_gate", {"tool_name": "mcp__nobody-declared__send", "tool_input": {"to": "x"}}),
])
async def test_each_gate_names_the_sub_agent_that_waits(gate, call, agent, tmp_path):
    from core import security_hooks
    from tests.test_gate_suggestions import StrictPermissions
    pm = StrictPermissions(tmp_path / "pending.json")
    await getattr(security_hooks, gate)({"sdk_session_id": SID}, SID, pm)({**call, **agent}, "u1", None)
    assert [i.get("subAgentId") for i in pm.asked] == [agent.get("agent_id")]


@pytest.mark.asyncio
async def test_the_machines_sleep_is_no_execution():
    c = Chat()
    c.begin("t1", minutes=5)                            # the turn was awake for 5 minutes
    assert await c.ran(8 * 60) is None
    assert 299 <= pc.of(c.ctx).seconds <= 301


# ── what is not counted ──────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("command", [
    '"$SWARM_BACKEND_BIN" py -m scripts.swarm_out watch so_1 --wait 600',
    'export SWARM_TURN_ID=x; "$SWARM_BACKEND_BIN" py -m scripts.session_worktree land /w | tail -5',
    'cd /repo && W=$("$SWARM_BACKEND_BIN" py -m scripts.session_worktree create .) && echo $W',
    '"$SWARM_BACKEND_BIN" ship now',
    "/opt/app/python-backend py -m scripts.swarm_out ship status",
    'for r in a b; do "$SWARM_BACKEND_BIN" py -m scripts.swarm_out runs; done',
    'cd /w && git add -A && git commit -m "a; make b" && "$SWARM_BACKEND_BIN" ship now',
    'S=$(cat x); "$SWARM_BACKEND_BIN" py -m scripts.swarm_out watch $S | python3 -c "import json; print(1)"',
    'git -C w status | wc -l && "$SWARM_BACKEND_BIN" py -m scripts.session_worktree land w',
    "sleep 600", "cd /repo", "wait", "",
    "sleep 600; tail -5 log", "sleep 300 && git status", "until grep -q done log; do sleep 5; done",
    'cat > /tmp/t <<EOF\nnpm test\nEOF\n"$SWARM_BACKEND_BIN" ship now',
    "cat > t <<'E' && \"$SWARM_BACKEND_BIN\" py -m scripts.swarm_out dispatch --task-file t\nmake; make\nE",
    '"$SWARM_BACKEND_BIN" py -m scripts.swarm_out dispatch --task-file - <<EOF\nnpm test\nEOF',
    '"$SWARM_BACKEND_BIN" py -m scripts.swarm_out exec -- npm test',
    'cd /repo && "$SWARM_BACKEND_BIN" py -m scripts.swarm_out exec --minutes 30 --fetch a.png -- '
    'sh -c "make build && make check; npm test" > log 2>&1; echo exit=$?; tail -5 log',
    '"$SWARM_BACKEND_BIN" py -m scripts.capped 100 -- "$SWARM_BACKEND_BIN" py -m scripts.swarm_out exec -- go test ./...',
    '"$SWARM_BACKEND_BIN" py -m scripts.swarm_out exec --attach ex_0123456789ab',
    '"$SWARM_BACKEND_BIN" py -m scripts.swarm_out exec -- npm test > log; python3 parse.py log && make check',
    'out=$("$SWARM_BACKEND_BIN" py -m scripts.swarm_out exec -- npm test); python3 parse.py "$out"',
    'source env/activate && "$SWARM_BACKEND_BIN" py -m scripts.swarm_out \\\n  exec --minutes 5 \\\n  -- tool --help',
])
async def test_conducting_and_waiting_do_not_count(command):
    c = Chat()
    assert await c.ran(45, command) is None
    assert pc.of(c.ctx).seconds == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("command,label", [
    ("cd /repo && TOKEN=abc make check", "make check"),
    ('make check && "$SWARM_BACKEND_BIN" py -m scripts.session_worktree land /w', "make check"),
    ("grep -rn scripts.swarm_out src", "grep -rn scripts.swarm_out src"),
    ('"$SWARM_BACKEND_BIN" py -m scripts.capped 100 -- go test ./...', "go test ./..."),
    ("run " + "word " * 40, "run" + " word" * 11),
    ("pytest 'open", "pytest 'open"), ("cat a | sort", "cat a"), ("git fetch origin", "git fetch origin"),
    ('"$SWARM_BACKEND_BIN" py -m scripts.swarm_out runs; npm test', "npm test"),
    ('"$SWARM_BACKEND_BIN" py -m scripts.swarm_out watch exec; npm test', "npm test"),
    ('"$SWARM_BACKEND_BIN" py -m scripts.swarm_out exec --stop ex_0123456789ab; npm test', "npm test"),
    ('grep "scripts.swarm_out exec" log; make check', "grep scripts.swarm_out exec log"),
    ("sleep 5; npm test", "npm test"), ("sleep 5 <<E\nx\nE\nnpm test", "npm test"),
    ("npm test <<< yes; ls", "npm test"), ("python3 - <<E\nsleep 5\nE", "python3 -"),
    ('git add -A && make check\n"$SWARM_BACKEND_BIN" ship now', "make check"),
])
async def test_any_other_command_counts_by_its_first_words(command, label):
    c = Chat()
    await c.ran(11, command)
    assert list(pc.of(c.ctx).by) == [label]


@pytest.mark.asyncio
async def test_other_tools_and_calls_without_a_time_do_not_count():
    c = Chat()
    for call in (c.use(45, tool="Read"), c.use(45, tool="AskUserQuestion"), {"tool_name": "Bash"},
                 {**c.use(), "duration_ms": "9"}, {**c.use(), "duration_ms": -5}):
        assert await c.hooks["PostToolUse"](call, None, None) == {}
    assert pc.of(c.ctx).seconds == 0


@pytest.mark.asyncio
async def test_not_in_a_session_the_hives_may_not_be_named_in():
    """Another person's channel session: neither counted, recorded nor told."""
    c = Chat(audience=False)
    assert await c.ran(45) is None
    pc.agent_changed(c.ctx, {"toolUseId": "b", "status": "completed", "durationMs": 45 * 60_000})
    del c.ctx[pn.AUDIENCE_KEY]
    assert await c.ran(45) is None
    c.ctx[pn.AUDIENCE_KEY] = True
    assert await c.ran() is None and _rows("executed") == [] == _rows("reminded")


@pytest.mark.asyncio
async def test_a_note_that_is_due_goes_to_the_persons_own_chat_only(monkeypatch):
    c = Chat()
    room = ps._FACTS
    monkeypatch.setattr(ps, "_FACTS", ps.Facts(time.time(), (), 0, True))
    assert await c.ran(15) is None                      # due, and no Hive has room yet
    monkeypatch.setattr(ps, "_FACTS", room)
    assert await c.ran(agent_id="a1") is None           # a sub-agent's call: it cannot send work out
    c.ctx[pn.AUDIENCE_KEY] = False                      # this message came from another person's channel
    assert await c.ran() is None
    c.ctx[pn.AUDIENCE_KEY] = True
    assert "15 minutes" in await c.ran()


@pytest.mark.asyncio
async def test_not_while_a_dispatch_of_it_is_on_its_way(monkeypatch):
    from routers import swarm_out as routes
    from tests.test_swarm_out_plans import _as
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    c = Chat()
    await c.ran(9)
    seen = []

    async def during(*a, **k):
        seen.append(await c.ran(2))
        return {"ok": True}

    async def batch(items):
        return [await during()]
    monkeypatch.setattr(swarm_out, "dispatch_spec", during)
    monkeypatch.setattr(swarm_out, "dispatch_batch", batch)
    item = {"title": "t", "task": "x", "brain": "B", "revision": "r"}
    await routes.dispatch(routes.DispatchBody(**item), _as(SID))
    await routes.dispatch_batch(routes.BatchBody(items=[item]), _as(SID))
    assert seen == [None, None] and swarm_out._SENDING == {}
    assert await c.ran() is not None                    # both failed to leave a row: still here


@pytest.mark.asyncio
async def test_a_dispatch_during_the_check_takes_the_note_back(monkeypatch):
    c = Chat()

    async def sends(ctx):
        _sent(time.time())
        return False
    monkeypatch.setattr(pn, "_has_a_run", sends)
    assert await c.ran(11) is None and _rows("reminded") == []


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
    driving = Chat()
    assert await driving.ran(11) is None
    owned["v"], pin["v"] = [], {"brain": "B"}
    assert await driving.ran(19) is None
    assert await Chat().ran(11) is None
    pin["v"] = None
    assert "31 minutes" in await driving.ran(1)         # its run is over: looked at again at the next mark
    c = Chat()
    c.ctx[TASK_ENV_KEY] = {"X": "1"}
    assert await c.ran(11) is None
    assert await Chat().ran(11) is not None


# ── it never touches the call ────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_an_error_gives_an_empty_answer(monkeypatch):
    async def boom(ctx):
        raise RuntimeError("store")
    c = Chat()
    monkeypatch.setattr(pn, "_has_a_run", boom)
    assert await c.ran(11) is None
    monkeypatch.setattr(pn, "_has_a_run", _no_run)
    assert await c.ran(0.5) is None and await c.ran(0.5) is not None       # a minute of execution later
    monkeypatch.setattr(pc, "call_ended", boom)
    assert await c.ran(60) is None
    for hook in (pn.create_placement_nudge_hook(None), c.hooks["PostToolUse"]):
        for bad in (None, {}, {"tool_name": "Bash", "tool_input": "?", "duration_ms": 5}):
            assert await hook(bad, None, None) == {}


@pytest.mark.asyncio
async def test_a_slow_check_holds_one_result_briefly_and_is_tried_again_later(monkeypatch):
    async def hang(ctx):
        await asyncio.sleep(30)
    monkeypatch.setattr(pn, "_has_a_run", hang)
    monkeypatch.setattr(pn, "CHECK_S", 0.02)
    c = Chat()
    began = time.monotonic()
    assert await c.ran(11) is None and await c.ran() is None
    assert time.monotonic() - began < 1
    monkeypatch.setattr(pn, "CHECK_S", 5)
    with pytest.raises(asyncio.TimeoutError):           # the hook chain's own limit
        await asyncio.wait_for(c.hooks["PostToolUse"](c.use(1), None, None), 0.02)
    assert _rows("reminded") == []
    monkeypatch.setattr(pn, "_has_a_run", _no_run)
    assert await c.ran() is None and await c.ran(1) is not None


@pytest.mark.asyncio
async def test_a_call_that_brings_no_note_reads_memory_only(monkeypatch):
    import builtins
    import socket
    import sqlite3
    c = Chat()
    await c.ran(0.01)                                   # imports done

    def refuse(*a, **k):
        raise AssertionError("a read while a tool result waits")
    seen = []
    monkeypatch.setattr(pn.logger, "debug", lambda *a, **k: seen.append(a))
    long_line = "cat " + "a-long-path/" * 330
    with monkeypatch.context() as m:
        for owner, name in ((sqlite3, "connect"), (builtins, "open"), (socket.socket, "connect")):
            m.setattr(owner, name, refuse)
        began = time.perf_counter()
        for _ in range(200):
            assert await c.ran(0.001, long_line) is None
        each_ms = (time.perf_counter() - began) * 1000 / 200
    assert seen == [] and each_ms < 20                  # the longest line read; 1-2 ms here


# ── the record ───────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_all_chats_together_make_a_row_a_minute():
    a, b = Chat(), Chat()
    b.ctx["sdk_session_id"] = "another"
    await a.ran(0.5)
    assert _rows("executed") == []
    await b.ran(0.75)
    await b.ran(3)
    assert [(r["seconds"], r["session"], r["turn"]) for r in _rows("executed")] == [(75, None, None), (180, None, None)]


@pytest.mark.asyncio
async def test_the_record_keeps_the_whole_time_when_a_dispatch_cut_the_count(monkeypatch):
    c = Chat()
    _sent(time.time())
    _ago(monkeypatch, 1)
    await c.ran(15)
    assert [r["seconds"] for r in _rows("executed")] == [900]


@pytest.mark.asyncio
async def test_a_record_that_cannot_be_written_does_not_hold_the_note(monkeypatch):
    def full(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(placement_record, "append", full)
    assert await Chat().ran(11) is not None
    _flush()


@pytest.mark.asyncio
async def test_nothing_is_recorded_for_a_person_without_a_hive_and_kept_until_it_is_known(monkeypatch):
    c = Chat()
    monkeypatch.setattr(ps, "_FACTS", None)
    await c.ran(5)
    assert _rows("executed") == []                      # not known yet
    ps.note({"hives": [], "open_runs": 0})
    await c.ran(5)
    assert _rows("executed") == [] and pc._unwritten == 0
    monkeypatch.setattr(ps, "_FACTS", None)
    await c.ran(5)
    ps.note({"hives": [{"name": "h1", "status": "stopped", "carrier": "ec2"}]})
    await c.ran(1)
    assert [r["seconds"] for r in _rows("executed")] == [360]


# ── in the real hook chain ───────────────────────────────────────────────────

async def _hooks(ctx, **config):
    from core.hook_builder import build_hooks
    hooks, _, _ = await build_hooks(
        agent_config={"global_user_mode": True, **config}, enable_skills=False, enable_mcp=False,
        resume_session_id=None, session_context=ctx, permission_manager=MagicMock())
    return {e: [fn for m in hooks.get(e, []) if m.matcher is None for fn in m.hooks]
            for e in ("PostToolUse", "PostToolUseFailure")}


async def _run(hooks, event, call):
    got = [await fn({"hook_event_name": event, "session_id": "x", **call}, call["tool_use_id"], None) for fn in hooks[event]]
    return [g for g in got if g]


@pytest.mark.asyncio
async def test_a_person_without_a_hive_gets_the_hooks_output_of_before(monkeypatch):
    monkeypatch.setattr(ps, "_FACTS", None)
    ps.note({"hives": [], "open_runs": 0})
    c = Chat()
    hooks = await _hooks(c.ctx)
    assert await _run(hooks, "PostToolUse", c.use(60)) == [
        {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": NUDGE}}]
    assert await _run(hooks, "PostToolUse", c.use(60)) == [] == await _run(hooks, "PostToolUseFailure", c.use(60))


@pytest.mark.asyncio
async def test_with_a_hive_the_chain_delivers_both_on_either_event():
    c = Chat()
    [out] = await _run(await _hooks(c.ctx), "PostToolUse", c.use(60))
    text = _text(out)
    assert text.startswith(NUDGE) and "[Placement]" in text
    c = Chat()
    [out] = await _run(await _hooks(c.ctx), "PostToolUseFailure", c.use(60))
    assert "[Placement]" in _text(out, "PostToolUseFailure")


@pytest.mark.asyncio
@pytest.mark.parametrize("config,mode", [({"unattended": True}, None), ({}, "hive")])
async def test_not_registered_for_a_worker_or_a_session_nobody_watches(monkeypatch, config, mode):
    if mode:
        monkeypatch.setenv("SWARMAI_MODE", mode)
    c = Chat()
    hooks = await _hooks(c.ctx, **config)
    for event in ("PostToolUse", "PostToolUseFailure"):
        assert "[Placement]" not in json.dumps(await _run(hooks, event, c.use(60)))
    assert pc._COUNT not in c.ctx


def _unit(ctx=None):
    unit = SessionUnit(session_id=SID, agent_id="default")
    unit._hook_session_context = ctx if ctx is not None else {"sdk_session_id": SID}
    return unit


# ── before local code work starts (session_worktree create) ──────────────────

def _runs(monkeypatch, t, state=SessionState.STREAMING):
    from core import session_registry
    monkeypatch.setattr(session_registry, "session_router", SimpleNamespace(
        get_unit=lambda s: SimpleNamespace(_hook_session_context=t.ctx, state=state) if s == SID else None))


@pytest.mark.asyncio
async def test_a_turn_that_starts_code_is_asked_where_its_parts_run(monkeypatch):
    t = Chat()
    _runs(monkeypatch, t)
    got = await pn.at_start(SID)
    assert got["machines"] == ["elastic", "desk-1"]
    for said in ("Before the first line is written", "elastic; desk-1 (private network)",
                 "A chat conducts, Hives execute (AGENT R1)", "name the parts", "send it out now",
                 "record the part that has to stay", "swarm_out stay --why"):
        assert said in got["instruction"], said
    assert await pn.at_start(SID) == got and _rows("reminded") == []  # nothing recorded, nothing used up
    assert await t.ran(11) is not None                                # the note still comes as it adds up


@pytest.mark.asyncio
async def test_nothing_is_asked_at_the_start_when_it_was_said_or_may_not_be_told(monkeypatch):
    t = Chat()
    _runs(monkeypatch, t)
    assert await pn.at_start(None) is None and await pn.at_start("another-session") is None
    assert await pn.record_stay(SID, "small") and await pn.at_start(SID) is None          # a stay of this turn
    t.begin("t2")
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
