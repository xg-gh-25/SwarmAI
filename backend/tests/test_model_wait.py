"""core/model_wait: a chat turn that could not reach the model waits and continues once.

Real path: conftest's SQLite, the real ``SessionRouter.run_conversation`` with its hub,
writer and outcome; the unit's ``send`` is replaced by a model that is refused until told
otherwise (its error event is the one the orchestrator builds for the CLI's result:
tests/test_model_unreachable_chat.py), and the probe asks the same switch.

What is tested:
- blocked → reachable → continued once, from the saved conversation, with no user row, with
  the tools of the original turn; the wait shows in the session's state and leaves it;
- several waiting sessions share one probe; the loop ends when nothing waits;
- a message, Stop, Stop waiting and a delete end the wait; Stop cancels a continuation that
  has not begun to stream; a message that races the continuation runs, never both twice;
- a restart while waiting: the wait is loaded and continued once; one after the
  continuation started: nothing runs again;
- a busy session, no slot, a lost CLI transcript keep the wait; refused continuations pause
  and then stop; a turn stopped by the person does not wait;
- a turn of the system, a channel's or a Hive task's never waits, and a system message in a
  waiting session leaves the person's wait; another error never waits.
"""
from __future__ import annotations

import asyncio
import time
from datetime import datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
import pytest_asyncio

import core.session_manager  # noqa: F401 — binds db at import
import routers.chat  # noqa: F401
from core import model_wait, session_events, session_state
from core.session_router import SessionRouter
from core.session_unit import SessionState
from core.session_utils import _build_error_event, _sanitize_sdk_error, sdk_error_code
from tests.test_model_unreachable_chat import CREDENTIALS, REGION

LOOP = pytest.mark.asyncio(loop_scope="session")


class World:
    """A backend whose model is refused until ``reachable``. ``sent``: every query the
    CLI got, per session; ``probes``: how often the probe ran."""

    def __init__(self) -> None:
        self.reachable = False
        self.error = REGION
        self.sent: list[tuple[str, str]] = []
        self.probes = 0
        self.before_reply: Any = None            # an async hook, once the CLI has the query
        self.cli_refused = None                  # None: the CLI is refused as the probe is
        self.work_first = False
        self.waits = model_wait.ModelWaits(probe=self.probe)
        self.router = self.new_router()

    def new_router(self) -> SessionRouter:
        builder = MagicMock()
        builder.build_options = AsyncMock(return_value=MagicMock(model="test", system_prompt="test"))
        self.options = builder.build_options
        self.router = SessionRouter(prompt_builder=builder, config=MagicMock())
        return self.router

    def probe(self) -> str:
        self.probes += 1
        return "" if self.reachable else "region"

    async def send(self, **kwargs: Any):
        sid = kwargs["app_session_id"]
        self.sent.append((sid, str(kwargs["query_content"])))
        yield {"type": "session_start", "sessionId": sid}
        if self.before_reply is not None:
            await self.before_reply()
        if self.work_first:
            yield {"type": "assistant", "model": "t", "content": [{"type": "text", "text": "working"}]}
        refused = not self.reachable if self.cli_refused is None else self.cli_refused
        if refused:
            message, action = _sanitize_sdk_error(self.error)
            yield _build_error_event(code=sdk_error_code(self.error), message=message,
                                     suggested_action=action, detail=self.error, terminal=True)
            yield {"type": "result", "subtype": "sdk_error", "stop_reason": "error"}
            return
        yield {"type": "assistant", "model": "t", "content": [{"type": "text", "text": "the answer"}]}
        yield {"type": "result", "subtype": "success", "sessionId": sid}

    async def say(self, sid: str, text: str = "hello", **kwargs: Any) -> list[dict]:
        kwargs.setdefault("input_origin", "person")
        return [e async for e in self.router.run_conversation(
            agent_id="default", user_message=text, session_id=sid, client_id=f"c-{uuid4().hex}", **kwargs)]

    def queries(self, sid: str) -> list[str]:
        return [q for s, q in self.sent if s == sid]


async def _until(pred, secs: float = 5.0) -> bool:
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if pred():
            return True
        await asyncio.sleep(0.01)
    return bool(pred())


async def _rows(sid: str) -> list[dict]:
    from database import db
    return await db.messages.list_by_session_paginated(sid, limit=50)


async def _last_outcome(sid: str) -> dict:
    return [b for m in await _rows(sid) for b in m["content"] if b.get("type") == "turn_outcome"][-1]


async def _stored() -> list[str]:
    from database import db
    return [r["session_id"] for r in await db.list_model_waits()]


@pytest_asyncio.fixture(loop_scope="session")
async def world(monkeypatch):
    from database import db
    for row in await db.list_model_waits():
        await db.delete_model_wait(row["session_id"])
    monkeypatch.setattr(session_events, "_hub", session_events.SessionEventHub(buffer_size=500, queue_size=500))
    monkeypatch.setattr(model_wait, "PROBE_PAUSES", (0.03,))
    w = World()
    monkeypatch.setattr(model_wait, "_WAITS", w.waits)
    await w.waits.start(w.router)                                # as main.py does
    with patch("core.agent_defaults.build_agent_config", new_callable=AsyncMock, return_value={"model": "test"}), \
            patch("core.session_unit.SessionUnit.send", side_effect=w.send, autospec=False):
        yield w
        w.waits.close()
        for task in list(w.waits._running.values()):
            task.cancel()
        await asyncio.sleep(0.05)
        drain = w.router._drain_worker_task
        if drain is not None:
            drain.cancel()
        for row in await db.list_model_waits():        # the next file starts with none
            await db.delete_model_wait(row["session_id"])


def _sid() -> str:
    return f"mw-{uuid4().hex[:12]}"


# ── blocked, reachable, continued once ────────────────────────────────────────

@LOOP
async def test_blocked_then_reachable_continues_once(world):
    sid = _sid()
    await world.say(sid, "what is new?", enable_skills=True, enable_mcp=True)
    unit = world.router.get_unit(sid)
    state = await session_state.session_state_entry(unit, world.router)
    outcome = [b for m in await _rows(sid) for b in m["content"] if b.get("type") == "turn_outcome"][-1]
    assert state["model_wait"] == {"kind": "region", "outcome_at": outcome["at"]}
    assert await _until(lambda: world.probes >= 2) and len(world.queries(sid)) == 1, "probed, not sent again"

    world.reachable = True
    assert await _until(lambda: len(world.queries(sid)) == 2 and not world.waits._running)
    await asyncio.sleep(0.15)                                  # several more rounds' time
    assert len(world.queries(sid)) == 2, "continued once"
    assert model_wait.PROMPT in world.queries(sid)[1] and "what is new?" not in world.queries(sid)[1]
    rows = await _rows(sid)
    assert [m["role"] for m in rows if m["role"] == "user"] == ["user"], "no message of the person's was added"
    assert not any(model_wait.PROMPT in str(m["content"]) for m in rows)
    assert "the answer" in str(rows[-1]["content"])
    last = world.options.await_args.kwargs
    assert last["enable_skills"] is True and last["enable_mcp"] is True
    assert "model_wait" not in await session_state.session_state_entry(unit, world.router)
    assert await _stored() == []


@LOOP
async def test_the_hooks_are_told_whether_somebody_typed_the_turn(world):
    """A continuation speaks for SwarmAI, so its English does not set the reply's language
    (runtime_hooks._turn_language); the next message of the person's does again. Only a turn
    the person sent from the app may show them an approval card for a change it prepared
    (core/approved_change), also once they write into one of another sender."""
    sid = _sid()
    seen, persons = [], []

    async def note():
        ctx = world.router.get_unit(sid)._hook_session_context
        seen.append(ctx["_turn_typed"])
        persons.append(ctx["_persons_turn"])
    world.before_reply = note
    await world.say(sid, "有什么新消息")
    world.reachable = True
    assert await _until(lambda: len(seen) == 2 and not world.waits._running)
    await world.say(sid, "再看一下")
    await world.say(sid, "a Host agent's message", input_origin="host")
    await world.say(sid, "from a channel", input_origin="channel")
    assert seen == [True, False, True, False, True]
    assert persons == [True, False, True, False, False]
    joined = []

    async def joins():
        if not joined:
            joined.append(asyncio.ensure_future(world.say(sid, "do it")))
            ctx = world.router.get_unit(sid)._hook_session_context
            assert ctx["_persons_turn"] is False
            assert await _until(lambda: ctx["_persons_turn"] is True)
    world.before_reply = joins
    await world.say(sid, "a wake", input_origin="system")
    assert await _until(lambda: joined[0].done())


@LOOP
async def test_waiting_sessions_share_one_probe_and_the_loop_ends(world):
    sids = [_sid() for _ in range(3)]
    for sid in sids:
        await world.say(sid)

    async def one_round():
        before = world.probes
        await asyncio.gather(*(world.waits.probe() for _ in range(5)))
        return world.probes - before
    assert await one_round() == 1, "askers at the same time share the running probe"
    world.reachable = True
    assert await _until(lambda: all(len(world.queries(s)) == 2 for s in sids) and not world.waits._running)
    assert await _until(lambda: world.waits._loop_task.done()), "nothing waits: the loop ends"
    n = world.probes
    await asyncio.sleep(0.15)
    assert world.probes == n


@LOOP
async def test_try_now(world, monkeypatch):
    monkeypatch.setattr(model_wait, "PROBE_PAUSES", (60.0,))    # only the person asks
    sid = _sid()
    assert await world.waits.try_now(sid) == {"waiting": False, "reachable": None} and world.probes == 0
    await world.say(sid)
    assert await world.waits.try_now(sid) == {"waiting": True, "reachable": False}
    assert len(world.queries(sid)) == 1 and world.waits.waiting(sid)
    world.reachable = True
    first, second = await asyncio.gather(world.waits.try_now(sid), world.waits.try_now(sid))
    assert first["reachable"] and second["reachable"]
    assert await _until(lambda: not world.waits._running)
    assert len(world.queries(sid)) == 2, "two clicks, one continuation"


# ── what ends a wait ──────────────────────────────────────────────────────────

@LOOP
async def test_a_message_while_blocked_ends_the_wait(world):
    sid = _sid()
    await world.say(sid, "first")
    world.reachable = True
    # before any probe round could pass
    await world.say(sid, "second")
    assert not world.waits.waiting(sid) and await _stored() == []
    await asyncio.sleep(0.15)
    assert len(world.queries(sid)) == 2 and "second" in world.queries(sid)[1]


@LOOP
async def test_a_message_that_is_blocked_too_leaves_one_wait(world):
    sid = _sid()
    await world.say(sid, "first")
    await world.say(sid, "second")
    assert await _stored() == [sid]
    world.reachable = True
    assert await _until(lambda: len(world.queries(sid)) == 3 and not world.waits._running)
    await asyncio.sleep(0.15)
    assert len(world.queries(sid)) == 3, "one continuation answers both"


@LOOP
@pytest.mark.parametrize("how", ["stop", "stop waiting", "delete"])
async def test_stopped_while_waiting_is_never_continued(world, how, monkeypatch):
    from routers import chat
    sid = _sid()
    await world.say(sid)
    if how == "stop":
        await world.router.interrupt_session(sid)
    elif how == "stop waiting":
        assert await chat.stop_model_wait(sid) == {"stopped": True}
        assert await chat.stop_model_wait(sid) == {"stopped": False}
    else:
        monkeypatch.setattr(chat, "_get_router", lambda: world.router)
        monkeypatch.setattr(chat, "_pipeline_session_signal", AsyncMock())
        await chat.delete_session(sid)
    assert await _stored() == []
    world.reachable = True
    await asyncio.sleep(0.15)
    assert len(world.queries(sid)) == 1


@LOOP
async def test_a_message_during_the_continuations_start_runs_once_and_after_it(world):
    """The person writes when the continuation already holds the session: it is the
    running turn, their message is queued behind it, and each is sent once."""
    sid = _sid()
    await world.say(sid, "first")
    gate = asyncio.Event()
    world.before_reply = gate.wait
    world.reachable = True
    assert await _until(lambda: len(world.queries(sid)) == 2)
    await world.say(sid, "second", steer=False)
    world.before_reply = None
    gate.set()
    assert await _until(lambda: len(world.queries(sid)) == 3)
    await asyncio.sleep(0.15)
    assert ["second" in q for q in world.queries(sid)] == [False, False, True]


@LOOP
async def test_a_message_between_the_claim_and_the_take_wins(world, monkeypatch):
    """The continuation claimed the session and waits for a slot when the person writes:
    it finds its wait gone and runs nothing; the message is delivered once."""
    sid = _sid()
    await world.say(sid, "first")
    at_slot, go = asyncio.Event(), asyncio.Event()
    real = world.router._acquire_slot

    async def slot(unit):
        if not at_slot.is_set():
            at_slot.set()
            await go.wait()
        return await real(unit)
    monkeypatch.setattr(world.router, "_acquire_slot", slot)
    world.reachable = True
    await asyncio.wait_for(at_slot.wait(), 5)
    await world.say(sid, "second")
    go.set()
    assert await _until(lambda: len(world.queries(sid)) == 2)
    await asyncio.sleep(0.15)
    assert len(world.queries(sid)) == 2 and "second" in world.queries(sid)[1]


@LOOP
@pytest.mark.parametrize("how", ["stop", "delete"])
async def test_stop_cancels_a_continuation_that_has_not_started_streaming(world, monkeypatch, how):
    """And leaves no trace: the refused turn's card stays the last one (with Continue)."""
    from routers import chat
    sid = _sid()
    await world.say(sid)
    refused = await _last_outcome(sid)
    in_build, go = asyncio.Event(), asyncio.Event()

    async def build(**_kw):
        in_build.set()
        await go.wait()
        return MagicMock(model="test", system_prompt="test")
    world.options.side_effect = build
    world.reachable = True
    await asyncio.wait_for(in_build.wait(), 5)                  # its wait is taken by now
    assert await _stored() == []
    if how == "stop":
        await world.router.interrupt_session(sid)
    else:
        monkeypatch.setattr(chat, "_get_router", lambda: world.router)
        monkeypatch.setattr(chat, "_pipeline_session_signal", AsyncMock())
        await chat.delete_session(sid)
    go.set()
    assert await _until(lambda: not world.waits._running)
    assert len(world.queries(sid)) == 1 and not world.router.is_busy(sid)
    if how == "stop":
        assert await _last_outcome(sid) == refused and await _stored() == []
    else:
        assert await _rows(sid) == [], "nothing is written into a deleted session"


# ── restart ───────────────────────────────────────────────────────────────────

async def _restart(world) -> None:
    """The process is gone: a new router and new waits read what is stored."""
    world.waits.close()
    world.waits = model_wait.ModelWaits(probe=world.probe)
    model_wait._WAITS = world.waits
    session_events._hub = session_events.SessionEventHub(buffer_size=500, queue_size=500)
    world.new_router()
    await world.waits.start(world.router)


@LOOP
async def test_restart_while_waiting_continues_once(world):
    sid = _sid()
    await world.say(sid)
    await _restart(world)
    unit = world.router.get_unit(sid)
    assert unit is not None and "model_wait" in await session_state.session_state_entry(unit, world.router)
    world.reachable = True
    assert await _until(lambda: len(world.queries(sid)) == 2 and not world.waits._running)
    await _restart(world)
    await asyncio.sleep(0.15)
    assert len(world.queries(sid)) == 2


@LOOP
async def test_restart_in_the_middle_of_a_continuation_does_not_run_it_again(world):
    sid = _sid()
    await world.say(sid)
    world.before_reply = asyncio.Event().wait                   # it hangs until the process dies
    world.reachable = True
    assert await _until(lambda: len(world.queries(sid)) == 2)
    assert await _stored() == []
    dying = world.waits._running[sid]
    await _restart(world)
    await asyncio.sleep(0.15)
    assert len(world.queries(sid)) == 2
    dying.cancel()
    await asyncio.wait({dying})


@LOOP
async def test_a_message_before_the_waits_are_loaded_ends_the_stored_one(world):
    sid = _sid()
    await world.say(sid)
    world.waits.close()
    fresh = model_wait.ModelWaits(probe=world.probe)            # start() has not run yet
    assert await fresh.end(sid, "message") is True
    assert await _stored() == []


@LOOP
async def test_the_wait_of_a_deleted_session_is_dropped_at_start(world):
    from database import db
    await db.put_model_wait({"session_id": "gone", "wait_id": "w", "kind": "region", "outcome_at": "",
                             "attempts": 0, "not_before": 0.0, "enable_skills": False, "enable_mcp": False,
                             "created_at": datetime.now().isoformat()})
    await _restart(world)
    assert await _stored() == [] and not world.waits.waiting("gone")


# ── a wait that cannot continue now ───────────────────────────────────────────

@LOOP
async def test_busy_session_keeps_its_wait(world):
    sid = _sid()
    await world.say(sid)
    assert session_events.hub().try_claim_turn(sid, "other")
    world.reachable = True
    n = world.probes
    await asyncio.sleep(0.15)
    assert world.waits.waiting(sid) and len(world.queries(sid)) == 1
    assert world.probes == n, "no session to continue: nothing to ask for"
    session_events.hub().release_claim(sid, "other")
    assert await _until(lambda: len(world.queries(sid)) == 2)


@LOOP
async def test_no_slot_keeps_the_wait(world, monkeypatch):
    sid = _sid()
    await world.say(sid)
    real, refused = world.router._acquire_slot, []

    async def slot(unit):
        if not refused:
            refused.append(1)
            return "timeout"
        return await real(unit)
    monkeypatch.setattr(world.router, "_acquire_slot", slot)
    world.reachable = True
    assert await _until(lambda: len(world.queries(sid)) == 2)
    assert refused


@LOOP
async def test_a_lost_transcript_keeps_the_wait(world, monkeypatch):
    """The failed start is not shown as an error of its own: the card goes on waiting."""
    monkeypatch.setattr(model_wait, "PAUSES", (0.0, 0.3, 0.3))
    sid = _sid()
    await world.say(sid)
    lost = []

    async def send(**kwargs):
        if not lost:
            lost.append(1)                                       # before any session_start
            yield {"type": "error", "code": "SESSION_RECOVERING", "message": "…", "history_dropped": True}
            yield {"_abort": True}
            return
        async for event in world.send(**kwargs):
            yield event
    with patch("core.session_unit.SessionUnit.send", side_effect=send, autospec=False):
        world.reachable = True
        assert await _until(lambda: lost and world.waits.waiting(sid) and not world.waits._running)
        last = await _last_outcome(sid)
        assert last["code"] == "MODEL_REGION_BLOCKED"
        assert world.waits.entry(sid)["outcome_at"] == last["at"]
        assert await _until(lambda: len(world.queries(sid)) == 2)
        await asyncio.sleep(0.15)
    assert len(world.queries(sid)) == 2 and not world.waits.waiting(sid)


@LOOP
@pytest.mark.parametrize("raised", [True, False])
async def test_a_unit_that_is_busy_after_all_keeps_the_wait(world, monkeypatch, raised):
    """Raised by send(), or yielded by it when the unit changed under it."""
    from core.exceptions import SessionBusyError
    monkeypatch.setattr(model_wait, "PAUSES", (0.0, 0.05, 0.05))
    sid = _sid()
    await world.say(sid)
    busy = []

    async def send(**kwargs):
        if not busy:
            busy.append(1)
            if raised:
                raise SessionBusyError(detail="busy")
            yield _build_error_event(code="SESSION_BUSY", message="busy")
            yield {"_abort": True}
            return
        async for event in world.send(**kwargs):
            yield event
    with patch("core.session_unit.SessionUnit.send", side_effect=send, autospec=False):
        world.reachable = True
        assert await _until(lambda: len(world.queries(sid)) == 2)
    assert busy


@LOOP
async def test_a_continuation_that_fails_to_start_shows_why(world):
    """Another error, before the CLI said anything: the card says it, nothing is retried."""
    sid = _sid()
    await world.say(sid)

    async def send(**_kwargs):
        yield _build_error_event(code="SPAWN_FAILED", message="It did not start.")
        yield {"_abort": True}
    with patch("core.session_unit.SessionUnit.send", side_effect=send, autospec=False):
        world.reachable = True
        assert await _until(lambda: not world.waits.waiting(sid) and not world.waits._running)
    last = await _last_outcome(sid)
    assert (last["ended"], last["code"]) == ("error", "SPAWN_FAILED")
    assert await _stored() == []


@LOOP
async def test_an_exception_before_the_wait_is_taken_changes_nothing(world, monkeypatch, caplog):
    """It is tried in the next rounds, and no round leaves an error in the chat; the log
    has each one, with what broke."""
    sid = _sid()
    await world.say(sid)
    refused, real, broke = await _last_outcome(sid), world.router._acquire_slot, []

    async def slot(unit):
        if len(broke) < 3:
            broke.append(1)
            raise RuntimeError("no slot could be read")
        return await real(unit)
    monkeypatch.setattr(world.router, "_acquire_slot", slot)
    world.reachable = True
    assert await _until(lambda: len(broke) == 3)
    assert await _last_outcome(sid) == refused
    logged = [r for r in caplog.records if "continue_failed" in r.getMessage()]
    assert logged and "no slot could be read" in str(logged[0].exc_info[1])
    assert await _until(lambda: len(world.queries(sid)) == 2 and not world.waits._running)
    outcomes = [b["ended"] for m in await _rows(sid) for b in m["content"] if b.get("type") == "turn_outcome"]
    assert outcomes == ["error", "completed"]


@LOOP
async def test_a_message_and_then_an_exception_before_the_take_shows_no_error(world, monkeypatch):
    """The person wrote while the continuation waited for its slot, and that wait broke:
    only their message runs."""
    sid = _sid()
    await world.say(sid, "first")
    at_slot, go, real = asyncio.Event(), asyncio.Event(), world.router._acquire_slot

    async def slot(unit):
        if not at_slot.is_set():
            at_slot.set()
            await go.wait()
            raise RuntimeError("no slot could be read")
        return await real(unit)
    monkeypatch.setattr(world.router, "_acquire_slot", slot)
    world.reachable = True
    await asyncio.wait_for(at_slot.wait(), 5)
    await world.say(sid, "second")
    go.set()
    assert await _until(lambda: len(world.queries(sid)) == 2 and not world.router.is_busy(sid))
    outcomes = [b["ended"] for m in await _rows(sid) for b in m["content"] if b.get("type") == "turn_outcome"]
    assert outcomes == ["error", "completed"] and "second" in world.queries(sid)[1]


@LOOP
async def test_a_continuation_that_breaks_shows_an_error(world):
    """An exception has no request to report it to: the turn's own card says it."""
    sid = _sid()
    await world.say(sid)
    world.options.side_effect = RuntimeError("the prompt could not be built")
    world.reachable = True
    assert await _until(lambda: not world.waits.waiting(sid) and not world.waits._running)
    last = await _last_outcome(sid)
    assert (last["ended"], last["code"]) == ("error", "CONVERSATION_ERROR")
    assert last["message"] == "the prompt could not be built"
    assert await _stored() == [] and len(world.queries(sid)) == 1


@LOOP
async def test_fruitless_continuations_stop(world, monkeypatch):
    """The probe gets through and the CLI does not: a bounded number of tries."""
    monkeypatch.setattr(model_wait, "PAUSES", (0.0, 0.05, 0.1))
    sid = _sid()
    await world.say(sid)
    world.reachable, world.cli_refused = True, True
    assert await _until(lambda: len(world.queries(sid)) == 1 + model_wait.MAX_FRUITLESS
                        and not world.waits._running)
    await asyncio.sleep(0.25)
    assert len(world.queries(sid)) == 1 + model_wait.MAX_FRUITLESS
    assert not world.waits.waiting(sid) and await _stored() == []


@LOOP
async def test_a_refused_continuation_pauses_and_one_that_worked_starts_anew(world):
    sid = _sid()
    await world.say(sid)
    world.reachable, world.cli_refused = True, True
    assert await _until(lambda: len(world.queries(sid)) == 2 and not world.waits._running)
    wait = world.waits._waits[sid]
    assert wait.attempts == 1 and wait.not_before > time.time() + 30
    world.work_first = True                                     # now it gets somewhere first
    assert (await world.waits.try_now(sid))["reachable"]
    assert await _until(lambda: len(world.queries(sid)) == 3 and not world.waits._running)
    assert world.waits._waits.get(sid) is None or world.waits._waits[sid].attempts == 0


# ── who waits ─────────────────────────────────────────────────────────────────

@LOOP
async def test_a_turn_the_person_did_not_start_never_waits(world):
    system, channel = _sid(), _sid()
    await world.say(system, input_origin="system")
    await world.say(channel, channel_context={"channel_type": "slack", "is_owner": True})
    assert await _stored() == []
    world.reachable = True
    await asyncio.sleep(0.1)
    assert (len(world.queries(system)), len(world.queries(channel)), world.probes) == (1, 1, 0)


@LOOP
@pytest.mark.parametrize("text", ["WAKE_TEXT", "REWAKE_TEXT", "SHIP_WAKE_TEXT"])
async def test_word_that_a_run_needs_the_session_waits_and_goes_on_once(world, text):
    """A run ended while the network was refused: both wakes failed and the finished work
    stood still for hours. While it waits, nothing more is sent to the session."""
    from core import swarm_out_wake
    sid = _sid()
    await world.say(sid, getattr(swarm_out_wake, text), input_origin="system")
    assert await _stored() == [sid] and not await swarm_out_wake._idle(world.router, sid)
    world.reachable = True
    assert await _until(lambda: len(world.queries(sid)) == 2 and not world.waits._running)
    await asyncio.sleep(0.1)
    assert model_wait.PROMPT in world.queries(sid)[1] and len(world.queries(sid)) == 2
    assert await _stored() == [] and await swarm_out_wake._idle(world.router, sid)


@LOOP
async def test_a_task_dispatched_to_a_hive_never_waits(world, monkeypatch):
    from core import hive_review
    monkeypatch.setattr(hive_review, "immediate", lambda sid: True)
    await world.say(_sid())
    assert await _stored() == []


@LOOP
async def test_a_system_message_leaves_the_persons_wait(world):
    sid = _sid()
    await world.say(sid, "mine")
    await world.say(sid, "[wake]", input_origin="system")
    assert await _stored() == [sid]
    world.reachable = True
    assert await _until(lambda: len(world.queries(sid)) == 3)


@LOOP
async def test_a_queued_message_of_the_persons_waits_too(world, monkeypatch):
    from core import session_inputs
    # the provenance ledger of the test database has no table: the queued row is theirs
    monkeypatch.setattr(session_inputs, "person_message_ids", lambda sid, ids: frozenset(ids))
    sid = _sid()
    gate = asyncio.Event()
    world.before_reply = gate.wait
    running = asyncio.create_task(world.say(sid, "first", input_origin="system"))
    assert await _until(lambda: len(world.queries(sid)) == 1)
    await world.say(sid, "queued one", steer=False)
    world.before_reply = None
    gate.set()
    await running
    assert await _until(lambda: world.waits.waiting(sid))
    world.reachable = True
    assert await _until(lambda: len(world.queries(sid)) == 3 and not world.waits._running)
    await asyncio.sleep(0.15)
    assert [("queued one" in q) for q in world.queries(sid)] == [False, True, False], "sent once"


@LOOP
async def test_another_error_never_waits(world):
    world.error = "API Error: 400 The scripted model refused this request."
    sid = _sid()
    await world.say(sid)
    assert await _stored() == [] and world.probes == 0


@LOOP
async def test_missing_credentials_wait_as_credentials(world):
    world.error = CREDENTIALS
    sid = _sid()
    await world.say(sid)
    assert world.waits.entry(sid)["kind"] == "credentials"


@LOOP
async def test_a_turn_the_person_stopped_does_not_wait(world):
    sid = _sid()

    async def stopped():
        world.router.get_unit(sid)._user_stopped_current_turn = True
    world.before_reply = stopped
    await world.say(sid)
    assert await _stored() == []


@LOOP
@pytest.mark.parametrize("where", ["the outcome is written", "the wait is about to be stored",
                                   "the row is being written"])
async def test_a_stop_while_the_refused_turn_is_closing_is_not_lost(world, monkeypatch, where):
    """The refusal made the unit idle: Stop finds nothing to interrupt and no wait yet."""
    from core import hive_review
    sid = _sid()
    held, go = asyncio.Event(), asyncio.Event()
    if where == "the outcome is written":
        real = world.router._write_turn_outcome

        async def write(*args):
            held.set()
            await go.wait()
            return await real(*args)
        monkeypatch.setattr(world.router, "_write_turn_outcome", write)
    elif where == "the row is being written":
        from database import db
        store = db.put_model_wait

        async def put(row):
            held.set()
            await go.wait()
            await store(row)
        monkeypatch.setattr(db, "put_model_wait", put)
    else:
        loop = asyncio.get_running_loop()

        def immediate(_sid):
            loop.call_soon_threadsafe(held.set)
            asyncio.run_coroutine_threadsafe(go.wait(), loop).result(5)
            return False
        monkeypatch.setattr(hive_review, "immediate", immediate)
    turn = asyncio.create_task(world.say(sid))
    await asyncio.wait_for(held.wait(), 5)
    stop = asyncio.create_task(world.router.interrupt_session(sid))
    await asyncio.sleep(0.05)
    go.set()
    await asyncio.gather(turn, stop)
    assert await _stored() == [] and not world.waits.waiting(sid)
    assert world.waits._stopped == {}, "the mark ends with its turn"


@LOOP
async def test_a_stop_of_an_earlier_turn_does_not_reach_the_next(world):
    sid = _sid()
    await world.router.interrupt_session(sid)                    # nothing runs
    world.waits._stopped[sid] = "a turn that crashed"            # left by one that never ended here
    await world.say(sid)
    assert world.waits.waiting(sid)


@LOOP
async def test_only_what_the_model_wrote_is_progress(world, monkeypatch):
    """A line of the app's own (the CLI was restarted) does not reset the count."""
    from core.turn_notice import turn_notice_event
    sid = _sid()
    await world.say(sid)

    async def send(**kwargs):
        events = world.send(**kwargs)
        yield await events.__anext__()                           # session_start
        yield turn_notice_event("restarted", "crash")
        async for event in events:
            yield event
    with patch("core.session_unit.SessionUnit.send", side_effect=send, autospec=False):
        world.reachable, world.cli_refused = True, True
        assert await _until(lambda: len(world.queries(sid)) == 2 and not world.waits._running)
    assert world.waits._waits[sid].attempts == 1


@LOOP
async def test_a_later_turn_does_not_inherit_the_count(world):
    """A background report after a continuation, refused: a wait of its own."""
    sid = _sid()
    await world.say(sid)
    unit = world.router.get_unit(sid)
    unit._model_wait = model_wait.TurnWait(fruitless=2)
    outcome = {"ended": "error", "code": "MODEL_REGION_BLOCKED", "at": "t"}
    await world.waits.turn_ended(world.router, sid, unit, outcome, source="injected", produced=False)
    assert world.waits._waits[sid].attempts == 0


@LOOP
async def test_a_waiting_session_is_not_purged(world):
    from core.lifecycle_manager import LifecycleManager
    sid = _sid()
    await world.say(sid)
    unit = world.router.get_unit(sid)
    if unit.state != SessionState.COLD:
        unit._transition(SessionState.COLD)
    unit.last_used = 0.0
    await LifecycleManager(router=world.router)._purge_stale_cold()
    assert world.router.get_unit(sid) is unit
