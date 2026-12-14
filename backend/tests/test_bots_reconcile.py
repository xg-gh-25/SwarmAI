"""The one Bot runtime: Bots online from the start, and back on their own after a restart
(design 2026-12-14-bots-restart-reconcile, its check and the task's tests).

What is tested, each through the real runtime (core/bots/triggers), runner, ledger and
status (core/bots/runner.bot_status):
- a review wake cancelled after two of five reviews (a restart), then a new start: the
  other three are reviewed, the Bot never shows a failure, and nothing is reviewed twice;
- right after a start, before the inputs answer, every Bot reads ``connecting``; then
  ``online``, or ``offline`` with the fix when a source cannot be read (a sign-in that
  expired, or one that never answers within the start's connect time);
- the Inbox Bot is woken at the next start by an Inbox item past its cursor after a wake
  of it was killed, and nothing outstanding wakes it after;
- a new kind of input that implements only the contract (``connect``, ``outstanding``,
  ``pending``) gets the online status, the wake on outstanding work and the restart resume
  with no code of its own;
- a Bot with no goal of the person's runs to its definition's ``keeps`` line (its prompt
  says so, never as the person's words); once the person sets a goal, that one is used;
- a Bot the person paused stays paused through a start.
(A change that arrived while a wake failed being reviewed at the next healthy check:
tests/test_bots_review.py ``test_10b``.)
Methodology: the fake review source, review session and workspace of
tests/test_bots_review.py, the fake Inbox of tests/inbox_fakes.py with the real Inbox
adapter, a fake new input kind; no network, no model. A "restart" is a new event loop with
the in-memory state a new backend has (no health reports, no running wakes).
"""
from __future__ import annotations

import asyncio
import textwrap
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import pytest

from core.bots import inputs, ledger, research, runner, store, triggers
from core.bots.inputs import BotMessage, BotThread, Participant
from core.inbox.sources.base import SourceAuthError
from tests import bots_fixtures as bf
from tests.test_bots_review import (  # noqa: F401 — fixtures used by name
    BOT, FakeReview, _clean, change, install, make_workspace, ready, recall, reviews, session,
)

TICKETS = "tickets"
TBOT = "ticket-bot"


@pytest.fixture(autouse=True)
def _fresh_runtime(monkeypatch):
    """Each test starts as a new backend does: no runtime state, no health reports."""
    monkeypatch.setattr(triggers, "_state", {"running": False, "ready": False, "holds": False})
    monkeypatch.setattr(triggers, "_checked", {})
    monkeypatch.setattr(triggers, "_reconnected", {})
    monkeypatch.setattr(triggers, "_held", {})
    monkeypatch.setattr(triggers, "_running", {})
    monkeypatch.setattr(triggers, "_again", {})
    monkeypatch.setattr(inputs, "_HEALTH", {})
    monkeypatch.setattr(runner, "_PROGRESS", {})
    # a new input kind is declared for the tests that need one, and forgotten after
    monkeypatch.setattr(inputs, "INPUT_KINDS", inputs.INPUT_KINDS)
    monkeypatch.setattr(inputs, "READS_AS_OWNER", inputs.READS_AS_OWNER)
    monkeypatch.setattr(inputs, "INPUT_WORDS", dict(inputs.INPUT_WORDS))


def restart(monkeypatch) -> None:
    """What a new backend has in memory: nothing of the old one."""
    monkeypatch.setattr(triggers, "_state", {"running": False, "ready": False, "holds": False})
    monkeypatch.setattr(triggers, "_checked", {})
    monkeypatch.setattr(triggers, "_held", {})
    monkeypatch.setattr(triggers, "_running", {})
    monkeypatch.setattr(triggers, "_again", {})
    monkeypatch.setattr(inputs, "_HEALTH", {})
    monkeypatch.setattr(runner, "_PROGRESS", {})


async def settle() -> None:
    for _ in range(100):
        pending = [t for t in list(triggers._tasks) if not t.done()]
        if not pending:
            return
        await asyncio.gather(*pending, return_exceptions=True)
    raise AssertionError("the runtime's tasks did not settle")


async def stop_backend() -> None:
    """The backend stopping: every task of the runtime is cancelled."""
    for t in list(triggers._tasks):
        t.cancel()
    await asyncio.gather(*list(triggers._tasks), return_exceptions=True)


def never_failing(ws: Path, bot_id: str = BOT) -> runner.Status:
    status = runner.bot_status(ws, bot_id)
    assert "failed" not in status.params and status.state in runner.RUNNABLE, status
    return status


# ── a review killed in the middle ────────────────────────────────────────────

def test_a_review_wake_killed_after_two_of_five_resumes_the_other_three(
        tmp_path, monkeypatch, session, recall):
    ws = make_workspace(tmp_path, monkeypatch)
    ready(ws)
    changes = [change(f"CR-{n}", 1) for n in range(1, 6)]
    src = install(monkeypatch, FakeReview(threads=list(changes)))
    plain = session.answer
    gate: dict[str, Any] = {}

    def answer(message: str) -> str:
        # the third review hangs (the backend is stopped while it runs)
        if len(session.calls) == 3 and "hang" in gate:
            raise _Hang()
        return plain(message)
    session.answer = answer
    from core import unattended
    real_run = unattended.run_unattended

    async def run(message, **kwargs):
        try:
            return await real_run(message, **kwargs)
        except _Hang:
            gate["hung"] = asyncio.get_running_loop().create_future()
            await gate["hung"]          # never set: only the stop ends it
    monkeypatch.setattr(unattended, "run_unattended", run)
    gate["hang"] = True

    async def first_start():
        await triggers.reconcile_at_start()
        for _ in range(200):
            if "hung" in gate:
                break
            await asyncio.sleep(0.01)
        assert "hung" in gate, "the third review is running"
        assert never_failing(ws).state == runner.WORKING
        await stop_backend()
    asyncio.run(first_start())
    done = [r["thread"] for r in reviews() if r["outcome"] == "done"]
    assert done == ["crux:CR-1@1", "crux:CR-2@1"]
    assert [r for r in ledger.read_ledger(BOT) if r["kind"] == "wake"] == [], "killed: no end record"
    summary = ledger.summary_for(BOT)
    assert summary["interrupted"] is not None and summary["failure_streak"] == 0
    never_failing(ws)

    # a new start: the killed wake is resumed and does only the rest
    restart(monkeypatch)
    gate.pop("hang")

    async def second_start():
        await triggers.reconcile_at_start()
        await settle()
    asyncio.run(second_start())
    done = [r["thread"] for r in reviews() if r["outcome"] == "done"]
    assert sorted(done) == [t.id for t in changes], "every change reviewed"
    assert len(done) == len(set(done)), "nothing reviewed twice"
    wakes = [r for r in ledger.read_ledger(BOT) if r["kind"] == "wake"]
    assert wakes[0]["trigger"]["kind"] == "resume" and wakes[0]["outcome"] == "done"
    assert all(w["outcome"] != "failed" for w in wakes)
    assert ledger.summary_for(BOT)["interrupted"] is None
    assert never_failing(ws).state != runner.WORKING
    # nothing is outstanding now: a check wakes nobody
    woken: list = []
    monkeypatch.setattr(triggers, "request_wake", lambda *a, **k: woken.append(a))
    assert asyncio.run(triggers.check(force=True)) == {} and woken == []
    assert src.posted and len({tid for tid, _c in src.posted}) == len(src.posted)


class _Hang(Exception):
    pass


# ── connecting, then online or offline ───────────────────────────────────────

@dataclass
class Tickets:
    """A new kind of input that implements only the contract (core.bots.inputs)."""
    items: dict = field(default_factory=dict)          # ticket id -> version
    gate: Optional[asyncio.Event] = None
    connect_error: Optional[BaseException] = None
    connects: int = 0
    pending_calls: int = 0

    async def connect(self):
        self.connects += 1
        if self.gate is not None:
            await self.gate.wait()
        if self.connect_error is not None:
            raise self.connect_error

    async def outstanding(self, bot_id, cursor):
        if self.connect_error is not None:      # a sign-in that expired fails every read
            raise self.connect_error
        seen = cursor if isinstance(cursor, dict) else {}
        return sum(1 for i, v in self.items.items() if seen.get(i) != v)

    async def pending(self, bot_id, cursor):
        self.pending_calls += 1
        seen = cursor if isinstance(cursor, dict) else {}
        at = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc)
        threads = [BotThread(id=f"tk-{i}", input=TICKETS, title=f"Ticket {i}",
                             messages=(BotMessage(author_id="u-priya", author_name="Priya",
                                                  text="Can you look at this ticket?", at=at),),
                             participants=(Participant(id="u-me", is_owner=True),
                                           Participant(id="u-priya", name="Priya")))
                   for i, v in sorted(self.items.items()) if seen.get(i) != v]
        return threads, dict(self.items)

    async def personal_facts(self, thread, kinds):
        return []

    async def draft_reply(self, thread, notes):
        return "draft prepared"

    async def close_item(self, thread):
        return "closed"


def add_ticket_bot(ws: Path, adapter: Tickets, *, keeps: str = "every ticket gets an answer") -> None:
    inputs.declare_kind(TICKETS, "your tickets")
    inputs.register(TICKETS, adapter)
    bot = ws / "Bots" / TBOT
    bot.mkdir(parents=True)
    (bot / "bot.yaml").write_text(textwrap.dedent(f"""\
        name: Ticket Bot
        keeps: {keeps}
        inputs: [{TICKETS}]
        triggers:
          - input: {TICKETS}
        runtime:
          home: local
        """), encoding="utf-8")
    (bot / "SOP.md").write_text("# SOP\n\nAnswer each ticket.\n", encoding="utf-8")
    store.set_policy(TBOT, bf.POLICY)
    store.accept(ws, TBOT, inputs=[TICKETS])


async def _run_loop_until(cond, timeout: float = 5.0) -> None:
    for _ in range(int(timeout / 0.01)):
        if cond():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("not reached in time")


def test_right_after_a_start_every_bot_reads_connecting_then_online_or_offline(tmp_path, monkeypatch):
    from core.bots import hosting

    async def no_sync(*a, **k):
        return []
    monkeypatch.setattr(hosting, "sync_all", no_sync)
    monkeypatch.setattr(triggers, "TIMER_TICK_S", 0.01)
    ws = make_workspace(tmp_path, monkeypatch)
    ready(ws)

    class SlowReview(FakeReview):
        async def connect(self):
            await self.gate.wait()
    review_src = install(monkeypatch, SlowReview(threads=[]))
    tickets = Tickets()
    add_ticket_bot(ws, tickets)
    monkeypatch.setattr(inputs, "_ADAPTERS", {**inputs._ADAPTERS})      # undone after the test

    async def scenario():
        review_src.gate = tickets.gate = asyncio.Event()
        tickets.connect_error = SourceAuthError("the session expired", fix="sign in to tickets again")
        loop = asyncio.create_task(triggers.run_timer_loop())
        await _run_loop_until(lambda: tickets.connects == 1)
        # the inputs have not answered yet: connecting, never a failure or the past
        for bot_id in (BOT, TBOT):
            s = runner.bot_status(ws, bot_id)
            assert s.state == runner.CONNECTING and s.code == "connecting", (bot_id, s)
        review_src.gate.set()
        await _run_loop_until(lambda: triggers._state["ready"])
        review = runner.bot_status(ws, BOT)
        ticket = runner.bot_status(ws, TBOT)
        loop.cancel()
        await asyncio.gather(loop, return_exceptions=True)
        await stop_backend()
        return review, ticket
    review, ticket = asyncio.run(scenario())
    assert review.state == runner.ONLINE and review.code == "online"
    assert ticket.state == runner.OFFLINE and ticket.code == "offline"
    (source,) = ticket.params["sources"]
    assert source["kind"] == TICKETS and source["fix"] == "sign in to tickets again"
    assert "sign in to tickets again" in ticket.reason
    # the runtime does not run in this backend any more: the live part is not claimed
    assert runner.bot_status(ws, TBOT).state == runner.ONLINE


def test_a_source_that_never_answers_is_offline_within_the_connect_time(tmp_path, monkeypatch):
    ws = make_workspace(tmp_path, monkeypatch)
    tickets = Tickets()
    monkeypatch.setattr(inputs, "_ADAPTERS", {**inputs._ADAPTERS})
    add_ticket_bot(ws, tickets)

    async def scenario():
        tickets.gate = asyncio.Event()           # never set: a hang
        monkeypatch.setitem(triggers._state, "running", True)
        assert runner.bot_status(ws, TBOT).state == runner.CONNECTING
        assert await triggers.connect_inputs(timeout=0.05) == []
        return runner.bot_status(ws, TBOT)
    status = asyncio.run(scenario())
    assert status.state == runner.OFFLINE and "did not answer in" in status.params["sources"][0]["why"]


# ── the Inbox Bot after a killed wake ────────────────────────────────────────

async def test_the_inbox_bot_is_woken_by_an_item_past_its_cursor_after_a_killed_wake(tmp_path, monkeypatch):
    from core import unattended
    from core.inbox import bot_input
    from tests import inbox_bot_fixtures as ib
    from tests import inbox_fakes as fx
    await fx.clear()
    await ib.add_slack_source()
    item = await ib.add_item("1765700000.000100", text="Can you review the Alpha launch plan?")
    ws = ib.make_workspace(tmp_path, monkeypatch)
    ib.ready_inbox_bot(ws)
    ib.install_inbox_input(monkeypatch)
    ib.no_unexpected_models(monkeypatch)
    bf.install_reader(monkeypatch, {"projects": [], "people": [ib.PRIYA], "ask_kind": "review",
                                    "due": "", "needs_reply": True, "commitments": []})
    bf.install_recall(monkeypatch, {})
    calls: list[str] = []
    hang: dict[str, Any] = {"on": True}

    async def run(message, **kwargs):
        calls.append(message)
        if hang["on"]:
            hang["future"] = asyncio.get_running_loop().create_future()
            await hang["future"]                 # only the stop ends it
        return unattended.UnattendedRun(text=bf.actions_block([]), session_id=f"s{len(calls)}")
    monkeypatch.setattr(unattended, "run_unattended", run)
    tid = bot_input.thread_id("slack-1", item["thread_key"])

    # the first start: the item is outstanding, the Bot wakes, and the stop kills the wake
    await triggers.reconcile_at_start()
    for _ in range(300):
        if "future" in hang:
            break
        await asyncio.sleep(0.01)
    assert "future" in hang and runner.bot_status(ws, ib.BOT).state == runner.WORKING
    await stop_backend()
    assert [r for r in ledger.read_ledger(ib.BOT) if r["kind"] == "wake"] == []
    assert ledger.summary_for(ib.BOT)["interrupted"]["trigger"] == {"kind": "input", "value": "inbox"}

    # the next start: no new item, and the Bot is woken for the one still past its cursor
    restart(monkeypatch)
    hang["on"] = False
    await triggers.reconcile_at_start()
    await settle()
    wakes = [r for r in ledger.read_ledger(ib.BOT) if r["kind"] == "wake"]
    assert wakes and wakes[0]["trigger"]["kind"] == "resume"
    assert [t["thread"] for t in wakes[0]["threads"]] == [tid] and wakes[0]["outcome"] == "done"
    assert len(calls) == 2 and all(w["outcome"] != "failed" for w in wakes)
    assert "failed" not in runner.bot_status(ws, ib.BOT).params
    # its cursor is past the item now: nothing is outstanding, a check wakes nobody
    adapter = inputs.adapter_for("inbox")
    assert await adapter.outstanding(ib.BOT, ledger.summary_for(ib.BOT)["cursors"].get("inbox")) == 0
    assert await triggers.check(force=True) == {}


# ── a new kind of input, with no code of its own ─────────────────────────────

def test_a_new_input_kind_gets_online_status_the_outstanding_wake_and_restart_resume(tmp_path, monkeypatch):
    from core import unattended
    ws = make_workspace(tmp_path, monkeypatch)
    monkeypatch.setattr(inputs, "_ADAPTERS", {**inputs._ADAPTERS})
    tickets = Tickets(items={"T-1": 1, "T-2": 1})
    add_ticket_bot(ws, tickets)
    bf.install_reader(monkeypatch, {"projects": [], "people": ["u-priya"], "ask_kind": "decision",
                                    "due": "", "needs_reply": True, "commitments": []})
    bf.install_recall(monkeypatch, {})
    hang: dict[str, Any] = {"on": True}
    messages: list[str] = []

    async def run(message, **kwargs):
        messages.append(message)
        if hang["on"]:
            hang["future"] = asyncio.get_running_loop().create_future()
            await hang["future"]
        return unattended.UnattendedRun(text=bf.actions_block([]), session_id=f"s{len(messages)}")
    monkeypatch.setattr(unattended, "run_unattended", run)

    async def first_start():
        monkeypatch.setitem(triggers._state, "running", True)
        assert runner.bot_status(ws, TBOT).state == runner.CONNECTING
        await triggers.reconcile_at_start()
        for _ in range(300):
            if "future" in hang:
                break
            await asyncio.sleep(0.01)
        assert "future" in hang, "its outstanding tickets woke it"
        status = runner.bot_status(ws, TBOT)
        assert status.state == runner.WORKING and status.params["total"] == 2
        await stop_backend()
    asyncio.run(first_start())
    assert tickets.connects == 1 and tickets.pending_calls == 1
    assert ledger.summary_for(TBOT)["interrupted"] is not None

    restart(monkeypatch)
    hang["on"] = False

    async def second_start():
        monkeypatch.setitem(triggers._state, "running", True)
        await triggers.reconcile_at_start()
        await settle()
        return runner.bot_status(ws, TBOT)
    status = asyncio.run(second_start())
    assert status.state == runner.ONLINE and "failed" not in status.params
    wakes = [r for r in ledger.read_ledger(TBOT) if r["kind"] == "wake"]
    assert wakes[0]["trigger"]["kind"] == "resume" and wakes[0]["outcome"] == "done"
    assert sorted(t["thread"] for t in wakes[0]["threads"]) == ["tk-T-1", "tk-T-2"]
    assert ledger.summary_for(TBOT)["cursors"][TICKETS] == {"T-1": 1, "T-2": 1}
    # nothing outstanding: no wake; a new version of one ticket is outstanding again
    woken: list = []
    monkeypatch.setattr(triggers, "request_wake", lambda *a, **k: woken.append(a))
    assert asyncio.run(triggers.check(force=True)) == {}
    tickets.items["T-2"] = 2
    assert asyncio.run(triggers.check(force=True)) == {TBOT: {"kind": "input", "value": TICKETS}}
    # with no goal of the person's it worked to its definition's keeps line, as data
    assert research.DEFAULT_GOAL_LINE in messages[-1] and "every ticket gets an answer" in messages[-1]
    assert "in the person's words" not in messages[-1]


# ── the default goal, and the person's goal ──────────────────────────────────

def test_a_bot_without_the_persons_goal_runs_to_its_keeps_line_until_they_set_one(
        tmp_path, monkeypatch, session, recall):
    ws = make_workspace(tmp_path, monkeypatch)
    ready(ws)
    (store.bot_store_dir(BOT) / "goal.jsonl").unlink()         # the person set none
    from core.bots import record_hashes
    record_hashes.confirm(BOT)
    assert store.get_goal(BOT) is None and runner.bot_status(ws, BOT).state == runner.ONLINE
    install(monkeypatch, FakeReview(threads=[change("CR-1", 1)]))
    assert asyncio.run(runner.wake(BOT, {"kind": "input", "value": "code_review"}, workspace=ws)) == "done"
    first = session.calls[-1][0]
    assert research.DEFAULT_GOAL_LINE in first
    assert "every change I am asked to review gets a careful first look" in first
    assert "in the person's words" not in first
    store.set_goal(BOT, "Every change I review gets my full attention before lunch.")
    install(monkeypatch, FakeReview(threads=[change("CR-1", 1), change("CR-2", 1)]))
    asyncio.run(runner.wake(BOT, {"kind": "input", "value": "code_review"}, workspace=ws))
    last = session.calls[-1][0]
    assert "Its goal, in the person's words: Every change I review gets my full attention before lunch." in last
    assert research.DEFAULT_GOAL_LINE not in last


# ── a paused Bot stays paused through a start ────────────────────────────────

def test_a_paused_bot_stays_paused_through_a_start(tmp_path, monkeypatch, session, recall):
    ws = make_workspace(tmp_path, monkeypatch)
    ready(ws)
    src = install(monkeypatch, FakeReview(threads=[change("CR-1", 1)]))
    store.set_paused(BOT, True)
    # even with a killed wake on its ledger
    from core.bots import executor
    executor.record(BOT, "started", wake="w-killed", trigger={"kind": "input", "value": "code_review"})

    async def start():
        await triggers.reconcile_at_start()
        await settle()
    asyncio.run(start())
    assert runner.bot_status(ws, BOT).state == runner.PAUSED
    assert reviews() == [] and src.fetched == [] and session.calls == []
    assert [r for r in ledger.read_ledger(BOT) if r["kind"] == "wake"] == []


# ── the ledger's facts ───────────────────────────────────────────────────────

def test_a_killed_wake_is_neither_a_failure_nor_a_success_in_the_streak():
    def wake(i, outcome, reason=""):
        return {"kind": "wake", "wake": f"w{i}", "outcome": outcome, "reason": reason,
                "at": f"2026-12-14T0{i}:00:00+00:00"}
    killed = ledger.KILLED_REASON          # what an earlier build wrote for a killed wake
    records = [wake(1, "done"), wake(2, "failed", "boom"), wake(3, "failed", killed),
               wake(4, "failed", "boom")]
    assert ledger.summary("b", records=records)["failure_streak"] == 2, "skipped, not the end"
    assert ledger.summary("b", records=[wake(1, "failed", killed)] * 3)["failure_streak"] == 0
    assert runner.failure_params(ledger.summary("b", records=[*records, wake(5, "failed", "x")])) \
        == {"failed": 3, "last_reason": "x"}


def test_interrupted_is_the_newest_started_record_without_its_end():
    started = {"kind": "started", "wake": "w2", "trigger": {"kind": "timer", "value": "08:00"}}
    ended = {"kind": "wake", "wake": "w1", "outcome": "done"}
    assert ledger.summary("b", records=[ended, started])["interrupted"] == started
    assert ledger.summary("b", records=[started, {**ended, "wake": "w2"}])["interrupted"] is None
    # a wake that ended after it (whatever its id) means the killed one's work was checked since
    assert ledger.summary("b", records=[started, ended])["interrupted"] is None
    assert ledger.summary("b", records=[])["interrupted"] is None


# ── what a wake leaves never wakes the Bot again; a running wake is not a killed one ─

def test_a_follow_up_no_wake_will_review_is_not_outstanding(monkeypatch):
    """A follow-up out of tries, or left on purpose by a wake, is not counted: otherwise
    the runtime would wake the Bot for it at every check, forever."""
    from core.bots import review
    follow = {"crux:CR-1": {"source": "crux", "change": "CR-1", "revision": 2, "refs": ["r2p1"],
                            "answered": [], "next": 1, "url": ""}}
    monkeypatch.setattr(review, "following", lambda records: dict(follow))
    records: list = []
    assert review.handled_follow(records) == follow
    tid = review.follow_up_id("crux", "CR-1", 2, follow["crux:CR-1"]["next"])
    # out of tries: three failed follow-up reviews in wakes where another review was done
    failed = []
    for i in range(review.REVIEW_TRIES):
        failed += [{"kind": "review", "stage": "done", "outcome": "failed", "thread": tid, "follow": 1,
                    "key": "crux:CR-1", "revision": 2, "wake": f"f{i}", "at": f"2026-12-14T0{2 + i}:00:00+00:00"},
                   {"kind": "review", "stage": "done", "outcome": "done", "thread": f"crux:CR-{9 + i}@1",
                    "key": f"crux:CR-{9 + i}", "revision": 1, "wake": f"f{i}", "at": f"2026-12-14T0{2 + i}:00:00+00:00"}]
    assert "crux:CR-1" not in review.handled_follow([*records, *failed])
    # left on purpose by a wake: not counted, until the person resumes or accepts it again
    left = {"kind": "wake", "wake": "w2", "outcome": "quiet", review.LEFT_FOLLOW: [tid],
            "at": "2026-12-14T05:00:00+00:00"}
    assert review.handled_follow([*records, left]) == {}
    assert review.handled_follow([*records, left], since="2026-12-14T06:00:00+00:00") == follow
    assert review.left_follow_ups([BotThread(id=tid, input="code_review", ref={"follow": 1})], []) == [tid]
    # the review input's cursor is built from it: what the runtime asks the sources about
    view = inputs.BotView(bot_id=BOT, definition=None, records=[*records, left], summary={})
    assert inputs.REVIEW_SOURCES.cursor_of(view)["follow"] == {}


def test_a_check_and_a_start_leave_a_bot_with_a_running_wake_alone(tmp_path, monkeypatch, session, recall):
    ws = make_workspace(tmp_path, monkeypatch)
    ready(ws)
    install(monkeypatch, FakeReview(threads=[change("CR-1", 1)]))
    from core.bots import executor
    executor.record(BOT, "started", wake="w-now", trigger={"kind": "timer", "value": "08:00"})
    woken: list = []
    monkeypatch.setattr(triggers, "request_wake", lambda *a, **k: woken.append(a))

    async def scenario():
        running = asyncio.get_running_loop().create_future()
        triggers._running[BOT] = asyncio.ensure_future(running)     # a wake of it runs now
        assert await triggers.check(force=True) == {}
        assert await triggers.resume_interrupted() == []
        triggers._running.pop(BOT).cancel()
        # once it ended, the same check and start find the work
        assert await triggers.check(force=True) == {BOT: {"kind": "input", "value": "code_review"}}
        assert await triggers.resume_interrupted() == [BOT]
    asyncio.run(scenario())
    assert len(woken) == 2


def test_a_wake_killed_twice_in_a_row_is_not_resumed_again_and_counts_as_failed(tmp_path, monkeypatch):
    ws = make_workspace(tmp_path, monkeypatch)
    ready(ws)
    install(monkeypatch, FakeReview(threads=[]))
    from core.bots import executor
    executor.record(BOT, "started", wake="w1", trigger={"kind": "input", "value": "code_review"})
    woken: list = []
    monkeypatch.setattr(triggers, "request_wake", lambda *a, **k: woken.append(a))
    assert asyncio.run(triggers.resume_interrupted()) == [BOT], "killed once: resumed"
    executor.record(BOT, "started", wake="w2", trigger={"kind": "resume", "of": {}})
    assert ledger.killed_in_a_row(ledger.read_ledger(BOT)) == 2
    assert asyncio.run(triggers.resume_interrupted()) == [], "its resume was killed too: not again"
    (end,) = [r for r in ledger.read_ledger(BOT) if r["kind"] == "wake"]
    assert end["wake"] == "w2" and end["outcome"] == "failed" and "2 times in a row" in end["reason"]
    summary = ledger.summary_for(BOT)
    assert summary["interrupted"] is None and summary["failure_streak"] == 1
    assert len(woken) == 1


def test_a_loop_stopped_during_its_start_sequence_stays_stopped(tmp_path, monkeypatch):
    make_workspace(tmp_path, monkeypatch)
    tickets = Tickets()
    monkeypatch.setattr(inputs, "_ADAPTERS", {**inputs._ADAPTERS})
    add_ticket_bot(tmp_path / "ws", tickets)
    from core.bots import hosting

    async def no_sync(*a, **k):
        return []
    monkeypatch.setattr(hosting, "sync_all", no_sync)

    async def scenario():
        tickets.gate = asyncio.Event()                  # the start sequence hangs on connect
        loop = asyncio.create_task(triggers.run_timer_loop())
        await _run_loop_until(lambda: tickets.connects == 1)
        loop.cancel()
        await asyncio.gather(loop, return_exceptions=True)
        await stop_backend()
    asyncio.run(scenario())
    assert triggers._state == {"running": False, "ready": False, "holds": False}
    assert triggers.check_now("inbox") is None


def test_a_check_reads_a_bots_state_only_when_one_of_its_checks_is_due(tmp_path, monkeypatch):
    ws = make_workspace(tmp_path, monkeypatch)
    ready(ws)
    install(monkeypatch, FakeReview(threads=[]))
    reads: list = []
    real = triggers._view
    monkeypatch.setattr(triggers, "_view", lambda b, h: reads.append(b) or real(b, h))
    asyncio.run(triggers.check(now=0.0))
    assert reads == [BOT]
    asyncio.run(triggers.check(now=30.0))               # nothing due 30 s later: no read
    assert reads == [BOT]
    asyncio.run(triggers.check(now=301.0))              # the input's interval passed
    assert reads == [BOT, BOT]


def test_a_start_that_gave_up_resuming_a_wake_does_not_wake_that_bot_at_all(tmp_path, monkeypatch):
    """A wake killed twice in a row may be what stops the backend: the start that gives up
    on it wakes the Bot neither to resume it nor for its outstanding work; the Bot's
    inputs are asked again one interval later (it is not stopped: no pause of the person's)."""
    ws = make_workspace(tmp_path, monkeypatch)
    ready(ws)
    install(monkeypatch, FakeReview(threads=[change("CR-1", 1)]))      # outstanding work
    from core.bots import executor
    executor.record(BOT, "started", wake="w1", trigger={"kind": "input", "value": "code_review"})
    executor.record(BOT, "started", wake="w2", trigger={"kind": "resume", "of": {}})
    woken: list = []
    monkeypatch.setattr(triggers, "request_wake", lambda *a, **k: woken.append(a))

    async def scenario():
        await triggers.reconcile_at_start()
        assert woken == [], "neither resumed nor woken for its work at this start"
        start = triggers._checked[(BOT, "code_review")]
        assert await triggers.check(now=start + 30) == {} and woken == []
        assert await triggers.check(now=start + 301) == {BOT: {"kind": "input", "value": "code_review"}}
    asyncio.run(scenario())
    (end,) = [r for r in ledger.read_ledger(BOT) if r["kind"] == "wake"]
    assert end["outcome"] == "failed" and ledger.summary_for(BOT)["failure_streak"] == 1


def test_a_bot_that_cannot_wake_or_has_an_input_not_accepted_is_read_once_per_interval(tmp_path, monkeypatch):
    ws = make_workspace(tmp_path, monkeypatch)
    ready(ws)
    install(monkeypatch, FakeReview(threads=[]))
    reads: list = []
    real = triggers._view
    monkeypatch.setattr(triggers, "_view", lambda b, h: reads.append(b) or real(b, h))
    store.set_paused(BOT, True)
    for t in (0.0, 30.0, 59.0):
        asyncio.run(triggers.check(now=t))
    assert reads == [BOT], "a paused Bot: read once, then again only NOT_READY_RECHECK_S later"
    asyncio.run(triggers.check(now=61.0))
    assert reads == [BOT, BOT], "one that cannot wake is asked again soon: it may be set up meanwhile"
    store.set_paused(BOT, False)
    # an input it names but the person did not accept: read once in its interval
    monkeypatch.setattr(store, "get_accepted", lambda b: {"inputs": []})
    reads.clear()
    for t in (400.0, 430.0, 459.0):
        asyncio.run(triggers.check(now=t))
    assert reads == [BOT]


def test_a_held_bot_is_woken_by_nothing_automatic_until_its_interval_or_the_persons_resume(tmp_path, monkeypatch):
    """After a start gave up resuming its wake: no hint, forced check, timer or made-up
    timer wakes it during the hold; the person resuming it ends the hold at once."""
    ws = make_workspace(tmp_path, monkeypatch)
    ready(ws)
    install(monkeypatch, FakeReview(threads=[change("CR-1", 1)]))
    from core.bots import executor
    executor.record(BOT, "started", wake="w1", trigger={"kind": "input", "value": "code_review"})
    executor.record(BOT, "started", wake="w2", trigger={"kind": "resume", "of": {}})
    started: list = []

    async def wake(bot_id, trigger, **kw):
        started.append(trigger)
        return "quiet"
    monkeypatch.setattr(runner, "wake", wake)

    async def scenario():
        await triggers.reconcile_at_start()
        monkeypatch.setitem(triggers._state, "ready", True)
        hint = triggers.check_now("code_review")             # a hint forces a check
        await hint
        assert await triggers.check(force=True) == {}, "held: not woken, so not reported as woken"
        assert triggers.request_wake(BOT, {"kind": "timer", "value": "08:00"}) is None
        await settle()
        assert started == [], "nothing automatic wakes it while it is held"
        # the person resumes it: the hold ends and it is checked at once
        task = triggers.check_now(bot_id=BOT)
        await task
        await settle()
        assert started == [{"kind": "input", "value": "code_review"}]
    asyncio.run(scenario())


def test_timers_missed_before_the_start_are_made_up_after_the_resume(tmp_path, monkeypatch):
    from datetime import datetime as _dt
    ws = make_workspace(tmp_path, monkeypatch)
    ready(ws)
    install(monkeypatch, FakeReview(threads=[]))
    path = ws / "Bots" / BOT / "bot.yaml"
    path.write_text(path.read_text().replace("  - input: code_review\n", '  - input: code_review\n  - timer: "08:00"\n'))
    from core.bots import executor, record_hashes
    record_hashes.confirm(BOT)
    executor.record(BOT, "started", wake="w1", trigger={"kind": "input", "value": "code_review"})
    order: list = []
    monkeypatch.setattr(triggers, "request_wake", lambda b, t, hosted=False: order.append(t["kind"]))
    asyncio.run(triggers.reconcile_at_start(made_up_until=_dt.now().replace(hour=9, minute=0)))
    assert order == ["resume", "timer"], "the killed wake is resumed before a made-up timer is asked for"


def test_a_restart_during_a_hold_keeps_it_from_the_ledger(tmp_path, monkeypatch):
    """The give-up record is the hold's fact: a backend started again during the hold
    wakes the Bot neither for its work nor otherwise; the person's resume ends it."""
    ws = make_workspace(tmp_path, monkeypatch)
    ready(ws)
    install(monkeypatch, FakeReview(threads=[change("CR-1", 1)]))
    from core.bots import executor
    executor.record(BOT, "started", wake="w1", trigger={"kind": "input", "value": "code_review"})
    executor.record(BOT, "started", wake="w2", trigger={"kind": "resume", "of": {}})
    woken: list = []
    real = triggers.request_wake

    def record(bot_id, trigger, hosted=False):
        out = real(bot_id, trigger, hosted)
        if out is not None:
            woken.append(trigger)
            out.cancel()
        return out
    monkeypatch.setattr(triggers, "request_wake", record)

    async def start():
        await triggers.reconcile_at_start()
        await settle()
    asyncio.run(start())
    (gave_up,) = [r for r in ledger.read_ledger(BOT) if r["kind"] == "wake"]
    assert gave_up["gave_up"] is True and woken == []
    restart(monkeypatch)                                   # the app relaunched during the hold
    asyncio.run(start())
    assert woken == [], "the hold is read from the ledger: the work does not wake it at this start"
    assert BOT in triggers._held
    # the person resumes it: the next start (or check) wakes it on its work
    store.set_paused(BOT, True)
    store.set_paused(BOT, False)
    restart(monkeypatch)
    asyncio.run(start())
    assert woken == [{"kind": "input", "value": "code_review"}]


def test_no_timer_fires_before_the_start_applied_its_holds(tmp_path, monkeypatch):
    from datetime import datetime as _dt, timedelta as _td
    from core.bots import hosting

    async def no_sync(*a, **k):
        return []
    monkeypatch.setattr(hosting, "sync_all", no_sync)
    monkeypatch.setattr(triggers, "TIMER_TICK_S", 0.01)
    ws = make_workspace(tmp_path, monkeypatch)
    monkeypatch.setattr(inputs, "_ADAPTERS", {**inputs._ADAPTERS})
    tickets = Tickets()
    add_ticket_bot(ws, tickets)
    path = ws / "Bots" / TBOT / "bot.yaml"
    soon = (_dt.now() + _td(minutes=1)).strftime("%H:%M")
    path.write_text(path.read_text().replace(f"  - input: {TICKETS}\n", f'  - input: {TICKETS}\n  - timer: "{soon}"\n'))
    from core.bots import record_hashes
    record_hashes.confirm(TBOT)
    timers: list = []
    real = triggers.request_wake

    def record(bot_id, trigger, hosted=False):
        if trigger.get("kind") == "timer":
            timers.append((trigger["value"], triggers._state["ready"]))
            return None
        return real(bot_id, trigger, hosted)
    monkeypatch.setattr(triggers, "request_wake", record)
    clock_at = {"t": _dt.now()}

    async def scenario():
        tickets.gate = asyncio.Event()                     # the start hangs on connect
        loop = asyncio.create_task(triggers.run_timer_loop(clock=lambda: clock_at["t"]))
        await _run_loop_until(lambda: tickets.connects == 1)
        clock_at["t"] = clock_at["t"] + _td(minutes=2)     # the timer's minute passes meanwhile
        await asyncio.sleep(0.2)
        assert timers == [], "no timer fires before the start applied its holds"
        tickets.gate.set()
        await _run_loop_until(lambda: bool(timers))
        loop.cancel()
        await asyncio.gather(loop, return_exceptions=True)
        await stop_backend()
    asyncio.run(scenario())
    assert timers == [(soon, True)], "it fires right after, the minute not skipped"


def test_a_timer_fires_while_the_starts_check_waits_on_a_slow_input(tmp_path, monkeypatch):
    """The timers wait only for the holds, never for the start's check: an input that is
    slow to answer what is outstanding never holds a timer back."""
    from datetime import datetime as _dt, timedelta as _td
    from core.bots import hosting

    async def no_sync(*a, **k):
        return []
    monkeypatch.setattr(hosting, "sync_all", no_sync)
    monkeypatch.setattr(triggers, "TIMER_TICK_S", 0.01)
    ws = make_workspace(tmp_path, monkeypatch)
    monkeypatch.setattr(inputs, "_ADAPTERS", {**inputs._ADAPTERS})
    slow = asyncio.Event()

    class SlowTickets(Tickets):
        async def outstanding(self, bot_id, cursor):
            await slow.wait()           # the start's check waits here
            return 0
    tickets = SlowTickets()
    add_ticket_bot(ws, tickets)
    path = ws / "Bots" / TBOT / "bot.yaml"
    soon = (_dt.now() + _td(minutes=1)).strftime("%H:%M")
    path.write_text(path.read_text().replace(f"  - input: {TICKETS}\n", f'  - input: {TICKETS}\n  - timer: "{soon}"\n'))
    from core.bots import record_hashes
    record_hashes.confirm(TBOT)
    timers: list = []
    monkeypatch.setattr(triggers, "request_wake",
                        lambda b, t, hosted=False: timers.append(t["value"]) if t.get("kind") == "timer" else None)
    clock_at = {"t": _dt.now()}

    async def scenario():
        loop = asyncio.create_task(triggers.run_timer_loop(clock=lambda: clock_at["t"]))
        await _run_loop_until(lambda: triggers._state["holds"])
        clock_at["t"] = clock_at["t"] + _td(minutes=2)
        await _run_loop_until(lambda: bool(timers))
        assert not triggers._state["ready"], "the start's check still waits on the input"
        slow.set()
        loop.cancel()
        await asyncio.gather(loop, return_exceptions=True)
        await stop_backend()
    asyncio.run(scenario())
    assert timers == [soon]


def test_a_hold_that_cannot_be_read_never_stops_another_bots_resume(tmp_path, monkeypatch):
    ws = make_workspace(tmp_path, monkeypatch)
    ready(ws)
    install(monkeypatch, FakeReview(threads=[]))
    from core.bots import executor
    executor.record(BOT, "started", wake="w1", trigger={"kind": "input", "value": "code_review"})
    monkeypatch.setattr(inputs, "_ADAPTERS", {**inputs._ADAPTERS})
    add_ticket_bot(ws, Tickets())
    executor.record(TBOT, "started", wake="t1", trigger={"kind": "input", "value": TICKETS})
    real = triggers._still_held

    def broken(state, bot_id, hosted):
        if bot_id == BOT:
            raise TypeError("a record of another shape")
        return real(state, bot_id, hosted)
    monkeypatch.setattr(triggers, "_still_held", broken)
    monkeypatch.setattr(triggers, "request_wake", lambda *a, **k: None)
    assert sorted(asyncio.run(triggers.resume_interrupted())) == sorted([BOT, TBOT])

