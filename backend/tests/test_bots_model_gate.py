"""The model out of reach (core/bots/model_gate): the Bots wait for it instead of failing.

What is tested, through the real runtime, runner, ledger and status, with the fake input,
reader and research session of tests/bots_fixtures:
- a sign-in known to have ended: no wake starts, nothing is recorded, the status says
  ``no_model``; signed in again, the next tick wakes the Bot at once;
- a wake whose reader, research or review meets the region block (or no sign-in): one record with
  ``blocked``, which the failure streak and the week's report skip and which saves no
  cursor; no second wake until the probe answers, then the same thread is handled;
- a timer wake while blocked sends its message and leaves the threads and the queue of the
  open loops alone, and a reminder due still wakes the Bot;
- the person's own messages waiting to be read (open loops): the outage is noted there too,
  no attempt is used up and nothing is dropped;
- a wake that fails again right after the probe answered makes the next probe wait longer;
- any other failure is a failure as before;
- a change whose review met it uses up no try, and the changes after it are left.
No network, no model: the probe and the sign-in record are faked.
"""
from __future__ import annotations

import asyncio
from datetime import date

import pytest

from core.aws_account import NeedsLogin
from bot_plugins.review import review
from core.bots import ledger, model_gate, reader, report, runner, triggers
from tests import bots_fixtures as bf
from tests.bots_fixtures import BOT

TODAY = date(2026, 11, 27)
FACTS = {"people": ["u-priya"], "projects": ["Alpha"], "ask_kind": "review", "due": "",
         "needs_reply": True, "commitments": []}


def region_error() -> Exception:
    from botocore.exceptions import ClientError
    return ClientError({"Error": {"Code": "ValidationException", "Message":
                                  "Access to Anthropic models is not allowed from unsupported "
                                  "countries, regions, or territories."}}, "Converse")


@pytest.fixture(autouse=True)
def world(monkeypatch):
    """A new backend whose runtime runs; ``world["probe"]`` is what the probe finds and
    ``world["lost"]`` whether the sign-in has ended."""
    from core import aws_account, model_wait
    monkeypatch.setattr(model_gate, "_state", {"kind": "", "since": "", "ask_at": 0.0,
                                               "held": False, "back_at": None})
    monkeypatch.setattr(triggers, "_state", {"running": True, "ready": True, "holds": True})
    for name in ("_checked", "_reconnected", "_held", "_running", "_again"):
        monkeypatch.setattr(triggers, name, {})
    w = {"probe": "", "lost": False, "probes": 0}
    CLOCK.now = 0.0
    monkeypatch.setattr(model_gate, "time", CLOCK)

    def probe():
        w["probes"] += 1
        return w["probe"]
    monkeypatch.setattr(model_wait, "probe_model", probe)
    monkeypatch.setattr(aws_account, "sign_in_lost", lambda: w["lost"])
    monkeypatch.setattr(aws_account, "get_chat_via", lambda *a: "bedrock")
    return w


def _setup(tmp_path, monkeypatch, *threads):
    ws = bf.make_workspace(tmp_path, monkeypatch)
    bf.ready_bot(ws)
    adapter = bf.install_adapter(monkeypatch, bf.FakeAdapter(threads=list(threads or [bf.thread()])))
    bf.install_recall(monkeypatch, {})
    prompts = bf.install_reader(monkeypatch, FACTS)
    bf.install_research(monkeypatch, bf.actions_block([]))
    return ws, adapter, prompts


class _Clock:
    """The gate's clock, which ``_tick`` moves with the made-up loop time."""
    now = 0.0

    def monotonic(self) -> float:
        return self.now


CLOCK = _Clock()


async def _tick(now: float) -> None:
    CLOCK.now = float(now)
    await triggers._tick(now, triggers.datetime.now)
    while triggers._running:
        await asyncio.gather(*list(triggers._running.values()))
        await asyncio.sleep(0)


def _wakes():
    return [r for r in ledger.read_ledger(BOT) if r["kind"] == "wake"]


def test_no_wake_starts_while_the_sign_in_has_ended_and_it_goes_on_once_it_is_back(
        tmp_path, monkeypatch, world):
    ws, _adapter, prompts = _setup(tmp_path, monkeypatch)
    world["lost"] = True

    async def go():
        for now in (0, 400, 800, 1200):
            await _tick(now)
        assert ledger.read_ledger(BOT) == [] and prompts == []
        status = runner.bot_status(ws, BOT)
        assert (status.state, status.code, status.params["kind"]) == (runner.OFFLINE, "no_model", "credentials")
        assert status.params["since"]
        world["lost"] = False
        await _tick(1230)           # well inside the input's own interval
        assert [w["outcome"] for w in _wakes()] == ["done"] and len(prompts) == 1
    asyncio.run(go())
    assert world["probes"] == 0, "the record told, no call was made"
    assert runner.bot_status(ws, BOT).code == "online"


@pytest.mark.parametrize("error, kind", [(region_error(), "region"),
                                         (NeedsLogin("sign in again"), "credentials")])
def test_a_reader_that_cannot_reach_the_model_is_one_blocked_wake_then_the_work_goes_on(
        tmp_path, monkeypatch, world, error, kind):
    ws, _adapter, _ = _setup(tmp_path, monkeypatch)
    world["probe"] = kind

    def refuse(prompt, schema):
        raise error
    monkeypatch.setattr(reader, "_ask", refuse)

    async def go():
        for now in (0, 400, 800, 1200, 1600):
            await _tick(now)
        [wake] = _wakes()
        assert (wake["outcome"], wake["blocked"]) == ("failed", kind)
        summary = ledger.summary(BOT)
        assert summary["failure_streak"] == 0 and summary["cursors"] == {}
        assert runner.failure_params({**summary, "failure_streak": 3})["last_reason"] == ""
        assert report.weekly_report(BOT)["wakes"] == {"quiet": 0, "done": 0, "failed": 0}
        assert runner.bot_status(ws, BOT).params["kind"] == kind
        world["probe"] = ""
        bf.install_reader(monkeypatch, FACTS)
        await _tick(2000)
        assert [w["outcome"] for w in _wakes()] == ["failed", "done"]
    asyncio.run(go())
    assert runner.bot_status(ws, BOT).code == "online"


def test_a_research_session_that_cannot_reach_the_model_is_blocked_not_failed(tmp_path, monkeypatch, world):
    from core import unattended
    from core.session_utils import MODEL_BLOCKED_CODES
    ws, _adapter, _ = _setup(tmp_path, monkeypatch)

    async def run(message, **kwargs):
        return unattended.UnattendedRun(stopped="error", detail="...", code=MODEL_BLOCKED_CODES["region"])
    monkeypatch.setattr(unattended, "run_unattended", run)
    assert asyncio.run(runner.wake(BOT, {"kind": "input", "value": "inbox"}, workspace=ws, today=TODAY)) == "failed"
    [wake] = _wakes()
    assert wake["blocked"] == "region" and ledger.summary(BOT)["failure_streak"] == 0


def test_a_timer_wake_while_blocked_takes_no_thread_and_saves_no_cursor(tmp_path, monkeypatch, world):
    ws, adapter, prompts = _setup(tmp_path, monkeypatch)
    world["lost"] = True
    got = asyncio.run(runner.wake(BOT, {"kind": "timer", "value": "08:00"}, workspace=ws, today=TODAY))
    [wake] = _wakes()
    assert got == "failed" and wake["blocked"] == "credentials" and prompts == []
    assert adapter.pending_calls == 1 and "inbox" not in (wake.get("cursors") or {})
    assert ledger.summary(BOT)["cursors"] == {}
    # nothing new: it needs no model, so the wake is as any other
    adapter.threads = []
    assert asyncio.run(runner.wake(BOT, {"kind": "timer", "value": "08:00"}, workspace=ws, today=TODAY)) == "quiet"
    assert "blocked" not in _wakes()[-1]


def test_a_wake_that_fails_right_after_the_probe_answered_makes_the_next_one_wait(world):
    async def go():
        model_gate.note("region", 0.0)
        assert await model_gate.came_back(1.0) is True          # the probe answers
        model_gate.note("region", 30.0)                         # and a wake fails all the same
        assert await model_gate.came_back(200.0) is False
        model_gate.ask_soon()                                   # the person resumed a Bot
        assert await model_gate.came_back(201.0) is True
        assert await model_gate.came_back(202.0) is False, "said once"
        model_gate.note("connection", 5000.0)                   # another outage, much later
        world["probe"] = "connection"
        assert await model_gate.came_back(5001.0) is False and world["probes"] == 3
        assert await model_gate.came_back(5060.0) is False and world["probes"] == 3
        world["probe"] = ""
        assert await model_gate.came_back(5122.0) is True
    asyncio.run(go())


def test_once_signed_in_again_nothing_waits_for_a_pause(world):
    async def go():
        model_gate.note("credentials", 0.0)
        assert await model_gate.came_back(1.0) is True
        model_gate.note("credentials", 2.0)
        world["lost"] = True
        assert await model_gate.came_back(3.0) is False
        world["lost"] = False
        assert await model_gate.came_back(33.0) is True
    asyncio.run(go())


def test_any_other_failure_is_a_failure_and_holds_nothing(tmp_path, monkeypatch, world):
    ws, _adapter, _ = _setup(tmp_path, monkeypatch)

    def broken(prompt, schema):
        raise ValueError("no such field")
    monkeypatch.setattr(reader, "_ask", broken)
    for _ in range(3):
        asyncio.run(runner.wake(BOT, {"kind": "input", "value": "inbox"}, workspace=ws, today=TODAY))
    assert ledger.summary(BOT)["failure_streak"] == 3 and not any(w.get("blocked") for w in _wakes())
    assert model_gate.blocked() == ""


def test_a_blocked_review_uses_up_no_try():
    def rec(wake, outcome, **more):
        return {"kind": "review", "thread": "t", "stage": "done", "wake": wake, "outcome": outcome,
                "at": "2026-11-27T09:00:00+00:00", **more}
    done = [{**rec(str(i), "done"), "thread": "other"} for i in range(3)]
    blocked = [rec(str(i), "failed", blocked="region") for i in range(3)]
    assert review.failed_tries(done + blocked, "t") == 0
    assert review.failed_tries(done + [rec(str(i), "failed") for i in range(3)], "t") == 3
    rows = [{"outcome": "done", "thread": "other"}, {"outcome": "failed", "thread": "t", "blocked": "region"}]
    assert review.given_up(rows, done + [rec(str(i), "failed") for i in range(3)]) == []


def test_a_review_that_cannot_reach_the_model_stops_the_round_and_costs_no_change_a_try(
        tmp_path, monkeypatch, world):
    from core import unattended
    from core.session_utils import MODEL_BLOCKED_CODES
    from tests import test_bots_review as tr
    ws = tr.make_workspace(tmp_path, monkeypatch)
    tr.ready(ws)
    tr.install(monkeypatch, tr.FakeReview(threads=[tr.change("CR-1"), tr.change("CR-2"), tr.change("CR-3")]))
    bf.install_recall(monkeypatch, {})
    calls = []

    async def run(message, **kwargs):
        calls.append(message)
        if len(calls) == 1:
            return unattended.UnattendedRun(text=tr.block(tr.finding()))
        return unattended.UnattendedRun(stopped="error", detail="...", code=MODEL_BLOCKED_CODES["region"])
    monkeypatch.setattr(unattended, "run_unattended", run)
    monkeypatch.setattr(review, "AT_ONCE", 1)
    assert tr.wake(ws) == "failed" and len(calls) == 2, "the third is not started"
    rec = tr.last_wake()
    assert rec["blocked"] == "region" and ledger.summary(tr.BOT)["failure_streak"] == 0
    records = ledger.read_ledger(tr.BOT)
    assert review.failed_tries(records, "crux:CR-2@2") == 0
    assert review.cursor(records) == {"crux:CR-1": 2}, "the other two stay outstanding"


def _own_message(thread: str = "s1:t1") -> None:
    from datetime import datetime, timezone

    from core.bots import loops
    from core.bots.inputs import Participant
    loops.note_activity([loops.ThreadActivity(
        input="inbox", thread=thread, message_id="m-" + thread, author_id="U_ME",
        at=datetime(2026, 11, 27, 9, 0, tzinfo=timezone.utc), own=True, text="I'll send it by Friday",
        title="Launch", counterpart=Participant(id="u-priya", name="Priya"),
        ref={"source_id": "s1", "thread_key": thread})])


@pytest.fixture
def queue():
    from core.bots import loops
    loops.clear()
    yield loops
    loops.clear()


def test_an_outage_met_reading_the_persons_own_messages_drops_none_of_them(
        tmp_path, monkeypatch, world, queue):
    ws, adapter, _ = _setup(tmp_path, monkeypatch)
    adapter.threads = []
    world["probe"] = "region"
    _own_message("s1:t1")
    _own_message("s1:t2")
    asked = []

    def refuse(prompt, schema):
        asked.append(1)
        raise region_error()
    monkeypatch.setattr(reader, "_ask_own", refuse)

    async def go():
        for now in range(0, 2400, 400):         # more checks than a message has attempts
            await _tick(now)
        [wake] = _wakes()
        assert (wake["outcome"], wake["blocked"], len(asked)) == ("failed", "region", 1)
        assert len(queue.pending(BOT, ["inbox"])) == 2
        world["probe"] = ""
        monkeypatch.setattr(reader, "_ask_own", lambda p, s: {
            "commitments": [], "ask_kind": "none", "asked": "", "done": []})
        await _tick(2400)
        assert queue.pending(BOT, ["inbox"]) == [] and "blocked" not in _wakes()[-1]
    asyncio.run(go())


def test_a_timer_wake_while_blocked_leaves_the_queue_of_own_messages(tmp_path, monkeypatch, world, queue):
    ws, adapter, _ = _setup(tmp_path, monkeypatch)
    adapter.threads = []
    world["lost"] = True
    _own_message()
    asyncio.run(runner.wake(BOT, {"kind": "timer", "value": "08:00"}, workspace=ws, today=TODAY))
    assert _wakes()[-1]["blocked"] == "credentials" and len(queue.pending(BOT, ["inbox"])) == 1


def test_a_reminder_due_wakes_the_bot_while_blocked(tmp_path, monkeypatch, world, queue):
    from core.bots import executor
    ws, adapter, _ = _setup(tmp_path, monkeypatch)
    world["lost"] = True
    executor.record(BOT, "open", item="p-1", loop="promised", thread="s1:t9", input="inbox", owner="U_ME",
                    to="u-priya", to_name="Priya", what="send the deck", due="2026-01-05",
                    since="2026-01-01T09:00:00+00:00", title="Launch", ref={}, external=False, public=False)

    async def go():
        await _tick(0)
        [wake] = _wakes()
        assert wake["trigger"]["kind"] == "loops" and wake["blocked"] == "credentials"
        assert [r["item"] for r in ledger.read_ledger(BOT) if r["kind"] == "remind"] == ["p-1"]
    asyncio.run(go())


def test_what_a_blocked_wake_did_handle_keeps_its_cursor():
    def wake(**more):
        return {"kind": "wake", "at": "2026-11-27T09:00:00+00:00", "cursors": {"calendar": "c2"}, **more}
    assert ledger.summary(BOT, [wake(outcome="failed", blocked="region")])["cursors"] == {"calendar": "c2"}
    assert ledger.summary(BOT, [wake(outcome="failed")])["cursors"] == {}


def test_a_failure_of_its_own_is_never_hidden_behind_the_outage(tmp_path, monkeypatch, world):
    from core.bots import inputs
    ws, adapter, _ = _setup(tmp_path, monkeypatch)

    class Broken(bf.FakeAdapter):
        async def pending(self, bot_id, cursor):
            raise RuntimeError("the calendar did not answer")
    monkeypatch.setitem(inputs._ADAPTERS, "calendar", Broken())
    from core.bots import record_hashes, store
    path = ws / "Bots" / BOT / "bot.yaml"
    path.write_text(path.read_text().replace("inputs: [inbox]", "inputs: [inbox, calendar]"))
    record_hashes.confirm(BOT)
    store.accept(ws, BOT, inputs=["inbox", "calendar"])
    world["lost"] = True
    asyncio.run(runner.wake(BOT, {"kind": "timer", "value": "08:00"}, workspace=ws, today=TODAY))
    [wake] = _wakes()
    assert "input could not be read" in wake["reason"] and "blocked" not in wake
    assert ledger.summary(BOT)["failure_streak"] == 1 and "inbox" not in ledger.summary(BOT)["cursors"]


def test_an_outage_found_reading_never_hides_an_input_that_could_not_be_read(tmp_path, monkeypatch, world):
    from core.bots import inputs, record_hashes, store
    ws, _adapter, _ = _setup(tmp_path, monkeypatch)

    class Broken(bf.FakeAdapter):
        async def pending(self, bot_id, cursor):
            raise RuntimeError("the calendar did not answer")
    monkeypatch.setitem(inputs._ADAPTERS, "calendar", Broken())
    path = ws / "Bots" / BOT / "bot.yaml"
    path.write_text(path.read_text().replace("inputs: [inbox]", "inputs: [inbox, calendar]"))
    record_hashes.confirm(BOT)
    store.accept(ws, BOT, inputs=["inbox", "calendar"])

    def refuse(prompt, schema):
        raise region_error()
    monkeypatch.setattr(reader, "_ask", refuse)
    asyncio.run(runner.wake(BOT, {"kind": "input", "value": "inbox"}, workspace=ws, today=TODAY))
    [wake] = _wakes()
    assert "input could not be read" in wake["reason"] and "blocked" not in wake
    assert model_gate.blocked() == "region", "the outage is known all the same"
