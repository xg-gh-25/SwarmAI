"""the wake loop does what the design says (design 2026-11-27-bots §8.2, §16, §21).

- a waiting loop's follow-up draft is made with the real Inbox adapter, on the thread's
  newest item even when the person's own reply closed it, and the loops' thread id is the
  Inbox input's;
- a queued timer is never replaced by a later trigger, and a morning timer missed while
  the backend was down is made up that day;
- a due tracked item is reminded once a day and starts no research; it can be closed;
- a wake that crashes or is cancelled records a failure, and repeated crashes reach
  ``failing`` and Needs You, and a failing Bot is still woken; a re-run wake does not
  write the same escalation twice;
- a wake whose message did not go out is not recorded as done for it.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from core.bots import dm, executor, hosting, ledger, loops, runner, triggers
from core.bots.inputs import DigestItem
from tests import bots_fixtures as bf
from tests import inbox_bot_fixtures as ib
from tests import inbox_fakes as fx
from tests.bots_fixtures import BOT

LOCAL = timezone(timedelta(hours=8))
TUE_9 = datetime(2026, 12, 1, 9, 0, tzinfo=LOCAL)


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    loops.clear()
    bf.reset_home_checks(monkeypatch)
    monkeypatch.setattr(triggers, "_again", {})
    monkeypatch.setattr(triggers, "_running", {})
    yield
    loops.clear()


@pytest.fixture
def bot(tmp_path, monkeypatch):
    """A ready Bot on a fake input, a delivery that records, and no model or research."""
    from core import unattended
    from jobs import bedrock
    ws = bf.make_workspace(tmp_path, monkeypatch)
    bf.ready_bot(ws)
    adapter = bf.install_adapter(monkeypatch, bf.FakeAdapter(threads=[]))
    sent: list = []

    async def deliver(message):
        sent.append(message)
        return "sent to you"
    monkeypatch.setattr(dm, "_owner_resolver", lambda: "U_ME")
    monkeypatch.setattr(dm, "_delivery", deliver)

    def no_call(*a, **k):
        raise AssertionError("a model was called")

    async def no_session(*a, **k):
        raise AssertionError("a research session was started")
    monkeypatch.setattr(bedrock, "_call", no_call)
    monkeypatch.setattr(unattended, "run_unattended", no_session)
    return ws, adapter, sent


def _records(kind: str, bot_id: str = BOT) -> list[dict]:
    return [r for r in ledger.read_ledger(bot_id) if r["kind"] == kind]


# ── R7: follow-up drafts with the real Inbox adapter ────────────────────────

async def test_waiting_loop_follow_up_draft_real_adapter(tmp_path, monkeypatch):
    from core.inbox import bot_input
    from database import db
    await fx.clear()
    ib.install_slack(monkeypatch, ib.FakeSlack(thread_messages=[ib.message("m0")]))
    await ib.add_slack_source()
    ws = ib.make_workspace(tmp_path, monkeypatch)
    ib.ready_inbox_bot(ws)
    ib.install_inbox_input(monkeypatch)
    ib.no_unexpected_models(monkeypatch)
    prompts = ib.fake_drafter(monkeypatch)
    # the person asked Priya something; their own reply closed the Inbox item
    item = await ib.add_item("m1", state="replied")
    tid = bot_input.thread_id(item["source_id"], item["thread_key"])
    since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    executor.record(ib.BOT, "open", item="w-1", loop="waiting", thread=tid, input="inbox",
                    owner=ib.OWNER, since=since, title="Launch", what="whether the plan is approved",
                    due="", ask_kind="question", to=ib.PRIYA, to_name="Priya", external=False,
                    public=False, ref={"source_id": item["source_id"], "thread_key": item["thread_key"],
                                       "thread_ref": item["thread_ref"]})
    assert await runner.wake(ib.BOT, {"kind": "manual", "value": ""}, workspace=ws) == "done"
    (remind,) = _records("remind", ib.BOT)
    draft_row = next(a for a in remind["actions"] if a["action"] == "draft_reply")
    assert draft_row["verdict"] == "allow" and draft_row["result"].startswith("draft prepared"), draft_row
    draft = await db.inbox_latest_draft(item["id"])
    assert draft is not None and draft["model"] == f"bots:{ib.BOT}:follow-up:w-1"
    assert "whether the plan is approved" in prompts[-1], "the follow-up note reached the drafter"
    assert (await db.inbox_get_item(item["id"]))["state"] == "open", "reopened: the person can send it"
    # once per loop: asking again prepares no second follow-up
    loop = loops.loop_items(ledger.summary(ib.BOT)["open_items"])[0]
    thread = loops.loop_thread(loop)
    thread = replace(thread, ref={**thread.ref, "bot": ib.BOT})
    again = await bot_input.InboxAdapter().follow_up_draft(thread, [], "w-1")
    assert again == "already prepared"


def test_open_loops_thread_id_matches_bot_input():
    from core.inbox import bot_input, open_loops
    assert open_loops.thread_id("slack-1", "D0PRIYA01") == bot_input.thread_id("slack-1", "D0PRIYA01")
    # a loop recorded with the old id is read with the Inbox input's
    adapter = bot_input.InboxAdapter()
    old = {"item": "w-9", "loop": "waiting", "input": "inbox", "thread": "slack-1:D0PRIYA01",
           "ref": {"source_id": "slack-1", "thread_key": "D0PRIYA01"}}
    assert adapter.loop_thread_id(old) == bot_input.thread_id("slack-1", "D0PRIYA01")


# ── R8: triggers ────────────────────────────────────────────────────────────

async def test_queued_timer_kept_when_input_arrives(monkeypatch):
    calls: list[dict] = []
    gate = asyncio.Event()

    async def fake_wake(bot_id, trigger, **kw):
        calls.append(dict(trigger))
        if len(calls) == 1:
            await gate.wait()
        return "done"
    monkeypatch.setattr(runner, "wake", fake_wake)
    task = triggers.request_wake("b1", {"kind": "input", "value": "inbox"})
    await asyncio.sleep(0)
    assert triggers.request_wake("b1", {"kind": "timer", "value": "08:30"}) is None
    assert triggers.request_wake("b1", {"kind": "input", "value": "inbox"}) is None
    gate.set()
    await task
    assert [c["kind"] for c in calls] == ["input", "timer"], calls
    assert calls[1]["value"] == "08:30"
    assert {"kind": "input", "value": "inbox"} in calls[1]["also"]


async def test_missed_morning_timer_made_up(tmp_path, monkeypatch):
    ws = bf.make_workspace(tmp_path, monkeypatch)          # its timer is 08:00
    bf.ready_bot(ws)
    woke: list = []
    monkeypatch.setattr(triggers, "request_wake",
                        lambda b, t, hosted=False: woke.append((b, dict(t))))

    async def no_sync(*a, **k):
        return []
    monkeypatch.setattr(hosting, "sync_all", no_sync)

    async def tick(now: datetime) -> None:
        loop = asyncio.create_task(triggers.run_timer_loop(clock=lambda: now))
        for _ in range(100):
            await asyncio.sleep(0.02)
            if woke:
                break
        await asyncio.sleep(0.05)
        loop.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await loop

    await tick(datetime(2026, 12, 1, 10, 0))
    assert woke == [(BOT, {"kind": "timer", "value": "08:00", "made_up": True})]
    # a day whose timer wake is in the ledger already: nothing made up
    woke.clear()
    at = datetime(2026, 12, 2, 8, 0, 30).astimezone().isoformat()
    with ledger.ledger_path(BOT).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"v": 1, "at": at, "bot": BOT, "kind": "wake", "wake": "w0",
                             "trigger": {"kind": "timer", "value": "08:00"}, "outcome": "done"}) + "\n")
    await tick(datetime(2026, 12, 2, 10, 0))
    assert woke == []
    # before the timer's time nothing is due yet
    await tick(datetime(2026, 12, 3, 7, 0))
    assert woke == []


# ── R9: due tracked items ───────────────────────────────────────────────────

def test_due_tracked_item_reminded_once_no_research(bot):
    ws, _adapter, sent = bot
    executor.record(BOT, "open", item="i-1", thread="t1", what="send Priya the budget", due="2026-11-30")
    out = asyncio.run(runner.wake(BOT, {"kind": "input", "value": "inbox"}, workspace=ws, now=TUE_9))
    assert out == "done", _records("wake")[-1].get("reason")
    [message] = sent
    assert "send Priya the budget" in message.text
    (remind,) = _records("remind")
    assert remind["item"] == "i-1" and remind["actions"][0]["result"] == "sent to you"
    # a later wake that day: no research, no second reminder
    out = asyncio.run(runner.wake(BOT, {"kind": "input", "value": "inbox"}, workspace=ws,
                                  now=TUE_9 + timedelta(hours=2)))
    assert out == "quiet" and len(sent) == 1 and len(_records("remind")) == 1
    # the next day it is reminded again, once
    asyncio.run(runner.wake(BOT, {"kind": "input", "value": "inbox"}, workspace=ws,
                            now=TUE_9 + timedelta(days=1)))
    assert len(sent) == 2 and len(_records("remind")) == 2


def test_close_tracked_item(bot):
    executor.record(BOT, "open", item="i-2", thread="t1", what="book the room", due="")
    executor.record(BOT, "open", item="w-2", loop="waiting", thread="t2", input="inbox",
                    what="an answer", due="", since="2026-11-30T02:00:00+00:00")
    assert executor.close_tracked(BOT, "i-2", "done", by="person") is True
    assert executor.close_tracked(BOT, "i-2", "done", by="person") is False, "not open any more"
    assert executor.close_tracked(BOT, "w-2", "done", by="person") is False, "a loop closes as a loop"
    (close,) = _records("close")
    assert close["item"] == "i-2" and close["by"] == "person" and close["why"] == "done"
    assert {i["item"] for i in ledger.summary(BOT)["open_items"]} == {"w-2"}


# ── R10: crashed and cancelled wakes ─────────────────────────────────────────

def _crash(monkeypatch) -> None:
    async def boom(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(runner, "_digest", boom)


def test_crashed_wake_records_failure(bot, monkeypatch):
    ws, _adapter, _sent = bot
    _crash(monkeypatch)
    assert asyncio.run(runner.wake(BOT, {"kind": "input", "value": "inbox"}, workspace=ws)) == "failed"
    (rec,) = _records("wake")
    assert rec["outcome"] == "failed" and "RuntimeError" in rec["reason"]


def test_a_cancelled_wake_is_killed_not_failed(bot, monkeypatch):
    """A wake cancelled in the middle (the backend stopping) writes nothing more: its
    started record stands, it is neither a failure nor a success, and the ledger says it
    was interrupted (design 2026-12-14-bots-restart-reconcile R2)."""
    ws, _adapter, _sent = bot

    async def hang(*a, **k):
        await asyncio.Event().wait()
    monkeypatch.setattr(runner, "_digest", hang)

    async def run():
        task = asyncio.create_task(runner.wake(BOT, {"kind": "input", "value": "inbox"}, workspace=ws))
        await asyncio.sleep(0.3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(run())
    assert _records("wake") == []
    (started,) = _records("started")
    summary = ledger.summary(BOT)
    assert summary["interrupted"]["wake"] == started["wake"] and summary["failure_streak"] == 0
    assert runner.bot_status(ws, BOT).state == runner.ONLINE and "failed" not in runner.bot_status(ws, BOT).params


def test_cancel_while_the_record_is_written_records_one_wake(bot, monkeypatch):
    """A cancellation that comes while the pool writes the wake's own record leaves that
    record alone: no second, failed record for the same wake."""
    import threading
    import time
    ws, _adapter, _sent = bot
    started = threading.Event()
    real = executor.record

    def slow(bot_id, kind, **fields):
        if kind == "wake":
            started.set()
            time.sleep(0.4)
        return real(bot_id, kind, **fields)
    monkeypatch.setattr(executor, "record", slow)

    async def run():
        task = asyncio.create_task(runner.wake(BOT, {"kind": "input", "value": "inbox"}, workspace=ws))
        while not started.is_set():
            await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.sleep(0.6)          # the pool thread finishes its write
    asyncio.run(run())
    (rec,) = _records("wake")
    assert rec["outcome"] == "quiet", "the wake's own record, and only it"


def test_a_wake_record_that_cannot_be_written_still_records_a_failure(bot, monkeypatch):
    """The wake's own record fails to write (a full disk, a value that does not
    serialize): the crash record is still written, so such wakes count toward failing."""
    ws, _adapter, _sent = bot
    real, failed = executor.record, []

    def flaky(bot_id, kind, **fields):
        if kind == "wake" and not failed:
            failed.append(kind)
            raise OSError("No space left on device")
        return real(bot_id, kind, **fields)
    monkeypatch.setattr(executor, "record", flaky)
    assert asyncio.run(runner.wake(BOT, {"kind": "input", "value": "inbox"}, workspace=ws)) == "failed"
    (rec,) = _records("wake")
    assert rec["outcome"] == "failed" and "could not be written (OSError)" in rec["reason"]


def test_a_failed_wake_record_keeps_what_its_message_told(bot, monkeypatch):
    """The message went out, then the wake's record could not be written: the failure
    record carries the message, so the morning digest is not sent again."""
    ws, adapter, sent = bot

    async def must_handle(limit):
        return [DigestItem(thread="t1", who="Priya", reason="the budget", rank=(0, 1, "9999-12-31"))]
    adapter.must_handle = must_handle
    real, failed = executor.record, []

    def flaky(bot_id, kind, **fields):
        if kind == "wake" and not failed:
            failed.append(kind)
            raise OSError("No space left on device")
        return real(bot_id, kind, **fields)
    monkeypatch.setattr(executor, "record", flaky)
    assert asyncio.run(runner.wake(BOT, {"kind": "timer", "value": "08:00"}, workspace=ws, now=TUE_9)) == "failed"
    assert len(sent) == 1
    (rec,) = _records("wake")
    assert rec["dm"]["delivered"] is True
    assert ledger.summary(BOT)["last_digest"]["day"] == TUE_9.date().isoformat()
    asyncio.run(runner.wake(BOT, {"kind": "input", "value": "inbox"}, workspace=ws, now=TUE_9))
    assert len(sent) == 1, "the day's digest is not sent twice"


def test_repeated_crash_reaches_failing_on_its_status(bot, monkeypatch):
    """A failure streak is a fact on the Bot's status, shown on the Bots page; the Bot is
    not stopped and keeps waking; Needs You does not repeat it (one home per object)."""
    from core import attention_authority
    ws, _adapter, _sent = bot
    _crash(monkeypatch)
    for _ in range(ledger.FAILURE_STREAK):
        asyncio.run(runner.wake(BOT, {"kind": "input", "value": "inbox"}, workspace=ws))
    status = runner.bot_status(ws, BOT)
    assert status.params["failed"] == ledger.FAILURE_STREAK and status.params["last_reason"]
    assert status.code not in ("paused", "changed", "draft")
    # Swarm's to find (its list), never the person's
    [item] = [i for i in attention_authority._collect_bots(ws) if i.source == "bot"]
    assert attention_authority.handler_of(item) == attention_authority.HANDLER_AGENT
    # still woken: the next wake crashes again and is recorded as failed
    n = ledger.summary(BOT)["failure_streak"]
    asyncio.run(runner.wake(BOT, {"kind": "input", "value": "inbox"}, workspace=ws))
    assert ledger.summary(BOT)["failure_streak"] == n + 1


def test_escalation_not_duplicated_on_rerun(bot, monkeypatch):
    ws, adapter, _sent = bot
    adapter.threads = [bf.thread("t1")]
    bf.install_reader(monkeypatch, {"projects": [], "people": [], "ask_kind": "decision", "due": "",
                                    "needs_reply": True, "commitments": []})
    bf.install_research(monkeypatch, bf.actions_block([
        {"action": "escalate", "thread": "t1", "args": {"summary": "Only you can approve the budget"}}]))
    for _ in range(2):
        asyncio.run(runner.wake(BOT, {"kind": "input", "value": "inbox"}, workspace=ws, now=TUE_9))
    assert len(ledger.summary(BOT)["open_escalations"]) == 1
    assert len(_records("escalation")) == 1


def test_escalation_is_keyed_on_its_thread_not_the_models_wording(bot, monkeypatch):
    ws, adapter, _sent = bot
    adapter.threads = [bf.thread("t1")]
    bf.install_reader(monkeypatch, {"projects": [], "people": [], "ask_kind": "decision", "due": "",
                                    "needs_reply": True, "commitments": []})
    # an older version's open escalation on the thread, keyed on its summary too
    executor.record(BOT, "escalation", escalation="0ld0ld0ld0ld", asks="only-person-can-decide",
                    summary="Approve the budget?", thread="t1", proposal=None, wake="w-old")
    for wording in ("Only you can approve the budget", "Please decide on the Q3 budget"):
        bf.install_research(monkeypatch, bf.actions_block([
            {"action": "escalate", "thread": "t1", "args": {"summary": wording}}]))
        asyncio.run(runner.wake(BOT, {"kind": "input", "value": "inbox"}, workspace=ws, now=TUE_9))
    assert [e["escalation"] for e in ledger.summary(BOT)["open_escalations"]] == ["0ld0ld0ld0ld"]
    results = [a["result"] for w in _records("wake") for a in w.get("actions") or []
               if a["action"] == "escalate"]
    assert results and all(r == "already waiting for the person (0ld0ld0ld0ld)" for r in results), results


def test_closing_one_reworded_escalation_closes_its_subject(bot):
    for n in range(3):
        executor.record(BOT, "escalation", escalation=f"old{n}", asks="only-person-can-decide",
                        summary=f"wording {n}", thread="t1", proposal=None, wake=f"w{n}")
    executor.record(BOT, "escalation", escalation="other", asks="only-person-can-decide",
                    summary="another thread", thread="t2", proposal=None, wake="w9")
    assert executor.close_escalation(BOT, "old1", "answered") is True
    assert [e["escalation"] for e in ledger.summary(BOT)["open_escalations"]] == ["other"]
    assert executor.close_escalation(BOT, "old0", "answered") is False, "already closed"


async def test_an_older_sop_proposal_of_the_same_text_is_not_asked_again(bot, monkeypatch):
    from core import executors
    from core.bots import store as bot_store
    pid = bot_store.add_proposal(BOT, "Reply to Priya within a day")
    old = {"kind": "escalation", "escalation": "0ldsop0ldsop", "asks": "sop-change-request",
           "summary": "a new SOP", "thread": None, "proposal": pid}

    async def run_in(_pool, fn, *args):
        return fn(*args)
    monkeypatch.setattr(executors, "run_in", run_in)
    recorded = []
    from datetime import date
    from core.bots.definition import BotDefinition
    ctx = executor.WakeContext(bot_id=BOT, definition=BotDefinition(id=BOT), workspace=bot[0],
                               wake_id="w-2", today=date(2026, 12, 1), open_escalations=[old],
                               record_fn=lambda b, kind, **f: recorded.append(f) or {"kind": kind, **f},
                               proposal_fn=lambda b, text, w: "p-new")
    same = await executor._escalate(ctx, {"action": "propose_sop_change", "thread": None,
                                          "args": {"summary": "reworded", "text": "Reply to Priya within a day"}})
    assert same == "already waiting for the person (0ldsop0ldsop)" and recorded == []
    other = await executor._escalate(ctx, {"action": "propose_sop_change", "thread": None,
                                           "args": {"summary": "x", "text": "Another SOP"}})
    assert other.startswith("waiting for the person") and len(recorded) == 1


async def test_escalation_keys_by_subject(monkeypatch):
    from core import executors

    class Ctx:
        wake_id = "w-1"

        def __init__(self):
            self.open_escalations, self.records, self.proposals = [], [], []

        async def arecord(self, kind, **fields):
            rec = {"kind": kind, **fields}
            self.records.append(rec)
            return rec

        def add_proposal(self, text):
            self.proposals.append(text)
            return f"p{len(self.proposals)}"

    async def run_in(_pool, fn, *args):
        return fn(*args)
    monkeypatch.setattr(executors, "run_in", run_in)
    ctx = Ctx()

    async def ask(action, thread=None, **args):
        return await executor._escalate(ctx, {"action": action, "thread": thread, "args": args})

    first = await ask("escalate", "t1", summary="Approve the budget?")
    assert first.startswith("waiting for the person")
    assert (await ask("escalate", "t1", summary="Decide on the budget")).startswith("already waiting")
    assert (await ask("escalate", "t2", summary="Approve the budget?")).startswith("waiting"), \
        "another thread is another ask"
    # an SOP proposal: the same text is one ask, another text another
    assert (await ask("propose_sop_change", summary="a", text="SOP one")).startswith("waiting")
    assert (await ask("propose_sop_change", summary="b", text="SOP one")).startswith("already waiting")
    assert (await ask("propose_sop_change", summary="a", text="SOP two")).startswith("waiting")
    # an ask about no thread keeps its words: two different questions are two asks
    assert (await ask("escalate", summary="Which vendor?")).startswith("waiting")
    assert (await ask("escalate", summary="Which region?")).startswith("waiting")
    assert len(ctx.records) == 6 and ctx.proposals == ["SOP one", "SOP two"]
    sop = [r for r in ctx.records if r["asks"] == "sop-change-request"]
    assert all(r["text_sha"] for r in sop)
    # the id is what it is about: a fresh wake rewording the ask about t1 gets the same id
    again = Ctx()
    await executor._escalate(again, {"action": "escalate", "thread": "t1",
                                     "args": {"summary": "Decide on the budget"}})
    assert again.records[0]["escalation"] == ctx.records[0]["escalation"]


# ── R12: a message that did not go out ──────────────────────────────────────

def test_undelivered_digest_not_done(bot, monkeypatch):
    ws, adapter, _sent = bot

    async def must_handle(limit):
        return [DigestItem(thread="t1", who="Priya", reason="the budget", rank=(0, 1, "9999-12-31"))]
    adapter.must_handle = must_handle

    async def down(message):
        return "not sent: Slack did not answer"
    monkeypatch.setattr(dm, "_delivery", down)
    out = asyncio.run(runner.wake(BOT, {"kind": "timer", "value": "08:00"}, workspace=ws, now=TUE_9))
    rec = _records("wake")[-1]
    assert rec["dm"]["built"] is True and rec["dm"]["delivered"] is False
    assert out == "quiet" and rec["outcome"] == "quiet", rec["reason"]
    assert "digest" not in rec["reason"]
    assert ledger.summary(BOT)["last_digest"] is None, "the next wake sends it again"
