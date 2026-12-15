"""When a Bot wakes (core/bots/triggers.py, the one Bot runtime): on work outstanding past
its cursor (checked on every tick, at once when the Inbox runner hints after storing new
items) and at its local-time timer; one wake per Bot at a time, a trigger during a wake
running it once more after (design §4; 2026-12-14-bots-restart-reconcile R1)."""
from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path

import pytest

from core.bots import loops, runner, triggers
from tests import bots_fixtures as bf
from tests.bots_fixtures import BOT


@pytest.fixture(autouse=True)
def _no_thread_activity_from_other_tests():
    """The open loops' queue is in memory: activity another test module queued would be
    outstanding work here."""
    loops.clear()
    yield
    loops.clear()


def test_a_hint_checks_the_bots_on_that_input_and_wakes_those_with_work(tmp_path, monkeypatch):
    ws = bf.make_workspace(tmp_path, monkeypatch)
    bf.ready_bot(ws)
    adapter = bf.install_adapter(monkeypatch, bf.FakeAdapter(threads=[bf.thread()]))
    monkeypatch.setitem(triggers._state, "ready", True)
    monkeypatch.setattr(triggers, "_checked", {})
    woken = []

    async def wake(bot_id, trigger, **kw):
        woken.append((bot_id, trigger))
        return "quiet"
    monkeypatch.setattr(runner, "wake", wake)

    async def scenario():
        task = triggers.check_now("inbox")
        await task
        await asyncio.gather(*list(triggers._tasks - {task}))
    asyncio.run(scenario())
    assert woken == [(BOT, {"kind": "input", "value": "inbox"})]
    # nothing past the Bot's cursor: the hint wakes nobody (it is never the record)
    from core.bots import executor
    executor.record(BOT, "wake", wake="w1", outcome="done", cursors={"inbox": adapter.cursor})
    woken.clear()
    asyncio.run(scenario())
    assert woken == []
    assert triggers.check_now("inbox") is None, "no running loop: nothing, never an error"


def test_one_wake_at_a_time_and_a_trigger_during_it_runs_once_more(monkeypatch):
    calls = []
    gate = asyncio.Event()

    async def wake(bot_id, trigger, **kw):
        calls.append(trigger["value"])
        if len(calls) == 1:
            await gate.wait()
        return "done"
    monkeypatch.setattr(runner, "wake", wake)

    async def scenario():
        first = triggers.request_wake(BOT, {"kind": "input", "value": "a"})
        await asyncio.sleep(0)
        assert triggers.request_wake(BOT, {"kind": "input", "value": "b"}) is None
        assert triggers.request_wake(BOT, {"kind": "input", "value": "c"}) is None
        gate.set()
        await first
    asyncio.run(scenario())
    assert calls == ["a", "c"], "never two at once; the triggers during it make one more wake"


def test_timers_fire_once_per_day_in_local_time(tmp_path, monkeypatch):
    bf.make_workspace(tmp_path, monkeypatch)
    fired: set = set()
    before, at = datetime(2026, 11, 27, 7, 59, 50), datetime(2026, 11, 27, 8, 0, 20)
    assert triggers.due_timers(before, at, fired) == [(BOT, "08:00")]
    fired.add((BOT, "2026-11-27", "08:00"))
    assert triggers.due_timers(before, at, fired) == []
    assert triggers.due_timers(at, datetime(2026, 11, 27, 8, 0, 50), set()) == [], \
        "the minute already covered by the tick before"
    # a late tick (the pool was busy for minutes) still fires the minute it skipped
    assert triggers.due_timers(datetime(2026, 11, 27, 7, 59, 30), datetime(2026, 11, 27, 8, 3), set()) \
        == [(BOT, "08:00")]
    # a new day starts from midnight
    assert triggers.due_timers(datetime(2026, 11, 27, 23, 59), datetime(2026, 11, 28, 8, 0), fired) \
        == [(BOT, "08:00")]


def test_the_timer_loop_wakes_through_request_wake(tmp_path, monkeypatch):
    bf.make_workspace(tmp_path, monkeypatch)
    from core.bots import hosting
    woken, synced = [], []
    monkeypatch.setattr(triggers, "request_wake", lambda b, t, hosted=False: woken.append((b, t, hosted)))
    monkeypatch.setattr(triggers, "TIMER_TICK_S", 0)

    async def sync_all():
        synced.append(True)
        return []
    monkeypatch.setattr(hosting, "sync_all", sync_all)
    ticks = iter([datetime(2026, 11, 27, 7, 59, 45), datetime(2026, 11, 27, 8, 0, 1),
                  datetime(2026, 11, 27, 8, 0, 31)])

    def clock():
        try:
            return next(ticks)
        except StopIteration:
            raise asyncio.CancelledError
    try:
        asyncio.run(triggers.run_timer_loop(clock))
    except asyncio.CancelledError:
        pass
    assert woken == [(BOT, {"kind": "timer", "value": "08:00"}, False)]
    # the Bots whose home is another machine are synced from the same loop, once a minute
    assert synced == [True]


def test_the_inbox_runner_calls_the_hook_after_storing_and_main_starts_the_timer():
    src = (Path(__file__).resolve().parents[1] / "core" / "inbox" / "runner.py").read_text()
    store_at = src.index("stored = await db.inbox_insert_items(")
    hook_at = src.index('check_now("inbox")')
    assert hook_at > store_at
    main = (Path(__file__).resolve().parents[1] / "main.py").read_text()
    start = main.index("from core.bots.triggers import run_timer_loop")
    # only the backend that owns backend.json: on the person's machine (B3: no second
    # backend sends the person's messages), and on a Hive that keeps Bots for its Host
    # (B4; never on an Elastic Workers microVM, where nothing stays)
    assert 'if _bots_should_run(backend_mode, _bjson_written, os.environ.get("SWARMAI_CARRIER")):' \
        in main[start - 300:start]
    assert "_bots_timer_loop(hosted=_bots_hosted_mode(backend_mode))" in main[start:start + 300]
    assert "_bots_timer_task.cancel()" in main


@pytest.mark.parametrize("mode,owner,carrier,expected", [
    ("daemon", True, None, True),           # the person's machine, the owner backend
    ("subprocess", True, None, True),
    ("daemon", False, None, False),         # a second backend on the same data dir
    ("subprocess", False, None, False),
    ("dev", True, None, False),             # a dev backend never acts as the person
    ("dev", False, None, False),
    ("hive", True, "ssh", True),            # a Hive that stays: its hosted Bots only
    ("hive", True, "ec2", True),
    ("hive", True, None, True),
    ("hive", True, "agentcore", False),     # an Elastic Workers microVM keeps nothing
    ("hive", False, "ssh", False),          # not the Hive's owner backend
])
def test_should_run_only_on_an_owner_backend(mode, owner, carrier, expected):
    assert triggers.should_run(mode, owner, carrier) is expected
    # the carrier never lets a backend on the person's machine run where it may not
    assert triggers.should_run(mode, owner, "ssh" if mode != "hive" else carrier) is expected


def test_only_a_hive_wakes_hosted_bots():
    assert triggers.hosted_mode("hive") is True
    for mode in ("daemon", "subprocess", "dev"):
        assert triggers.hosted_mode(mode) is False


async def test_ingest_hints_the_inbox_bots(monkeypatch):
    from core.bots import triggers as trig
    from core.inbox import runner as inbox_runner, triage
    from core.inbox.models import Identity, Lane, SourceCategory
    from database import db
    from tests import inbox_fakes as fx
    await fx.clear()
    fx.install(fx.FakeSource())
    await fx.add_source()
    events = []
    monkeypatch.setattr(trig, "check_now", lambda kind: events.append(kind))
    monkeypatch.setattr(triage, "rule_lane",
                        lambda msg, me, category, quiet=frozenset(): triage.RuleVerdict(Lane.REPLY, None))

    async def fake_triage(candidates, context):
        return []
    monkeypatch.setattr(triage, "triage", fake_triage)
    row = await db.inbox_get_source("s1")
    me = Identity(ids=frozenset({"me@example.com"}))
    await inbox_runner.ingest(row, me, SourceCategory.CONVERSATION, [fx.msg("e9")])
    assert events == ["inbox"]
    await inbox_runner.ingest(row, me, SourceCategory.CONVERSATION, [fx.msg("e9")])
    assert events == ["inbox"], "nothing new stored: no hint"
