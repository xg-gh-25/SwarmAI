"""The Bot weekly report (core/bots/report.py rows / baseline / week_due, the executor's
weekly lines; design docs/design/2026-12-01-bot-weekly-report.md §6).

Pure tests over hand-built ledger records (no I/O) for the table and the due rule, and
runner wakes on the Inbox Bot fixtures for the message: the report rides in the wake's one
message once a week, is recorded only when delivered and shown whole, and never before the
Bot is a week old.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from core.bots import ledger, report, runner
from tests import bots_fixtures as bf
from tests import inbox_bot_fixtures as ib
from tests import inbox_fakes as fx

TZ = timezone(timedelta(hours=8))
MON = datetime(2026, 11, 30, 9, 0, tzinfo=TZ)          # a Monday, after 08:30


def _wake(at: datetime, **measures) -> dict:
    return {"kind": "wake", "at": at.isoformat(), "measures": measures}


# ── the table ────────────────────────────────────────────────────────────────

def test_the_baseline_is_the_first_wake_and_never_moves():
    t0 = MON - timedelta(days=14)
    recs = [_wake(t0, misrouted=22, handled_by_hand_share=0.93)]
    first = {r["measure"]: r["baseline"] for r in report.rows(recs)}
    recs += [_wake(t0 + timedelta(days=d), misrouted=22 - d, handled_by_hand_share=0.9 - d / 50)
             for d in range(1, 15)]
    later = {r["measure"]: r["baseline"] for r in report.rows(recs)}
    assert first == later == {"misrouted": 22, "handled_by_hand_share": 0.93}


def test_an_older_versions_script_reading_is_no_row():
    """Nothing reads it again: its last value would be every week's."""
    recs = [_wake(MON - timedelta(days=60), brief_ready=0.9, misrouted=5), _wake(MON, misrouted=3)]
    assert [r["measure"] for r in report.rows(recs)] == ["misrouted"]


def test_an_action_before_the_first_wake_means_no_baseline():
    recs = [{"kind": "open", "at": (MON - timedelta(days=9)).isoformat()},
            _wake(MON - timedelta(days=8), misrouted=5), _wake(MON, misrouted=3)]
    (row,) = report.rows(recs)
    assert report.baseline(recs) is None
    assert row["baseline"] is None and row["compare"] == "last_week"
    # an action of another wake (or of none) before the first wake record: still none
    other = [{"kind": "open", "wake": "w-old", "at": (MON - timedelta(days=9)).isoformat()},
             {**_wake(MON - timedelta(days=8), misrouted=5), "wake": "w1"}]
    assert report.baseline(other) is None


def test_the_first_wakes_own_actions_keep_its_baseline():
    """Review: a wake records its actions before its own wake record (executor ctx.record,
    runner's final record), so the first wake's actions come first in the ledger."""
    at = (MON - timedelta(days=8)).isoformat()
    recs = [{"kind": "open", "wake": "w1", "at": at}, {"kind": "escalation", "wake": "w1", "at": at},
            {**_wake(MON - timedelta(days=8), misrouted=5), "wake": "w1"}]
    assert report.baseline(recs) == {"misrouted": 5}


def test_a_measure_without_a_sample_in_the_first_wake_compares_with_last_week():
    recs = [_wake(MON - timedelta(days=14), misrouted=22, draft_ready_p90_s=None),
            _wake(MON - timedelta(days=7), misrouted=6, draft_ready_p90_s=660),
            _wake(MON, misrouted=3, draft_ready_p90_s=840)]
    rows = {r["measure"]: r for r in report.rows(recs)}
    d = rows["draft_ready_p90_s"]
    assert d["baseline"] is None and d["compare"] == "last_week" and d["delta"] == 180
    assert d["trend"] == "worse"
    m = rows["misrouted"]
    assert (m["baseline"], m["last_week"], m["this_week"], m["delta"], m["trend"]) == \
        (22, 6, 3, -19, "better")


def test_last_week_is_the_reading_nearest_seven_days_back_within_a_day():
    recs = [_wake(MON - timedelta(days=10), misrouted=9),
            _wake(MON - timedelta(days=7, hours=5), misrouted=7),
            _wake(MON, misrouted=4)]
    assert report.rows(recs)[0]["last_week"] == 7
    far = [_wake(MON - timedelta(days=10), misrouted=9), _wake(MON, misrouted=4)]
    assert report.rows(far)[0]["last_week"] is None


def test_direction_and_the_same_band():
    def trend(name, base, now_):
        recs = [_wake(MON - timedelta(days=8), **{name: base}), _wake(MON, **{name: now_})]
        return report.rows(recs)[0]["trend"]
    assert trend("misrouted", 5, 3) == "better"
    assert trend("misrouted", 5, 5) == "same"
    assert trend("sent_unedited_share", 0.6, 0.5) == "worse"
    assert trend("sent_unedited_share", 0.60, 0.64) == "same", "4 points is within the band"
    assert trend("stored_p90_s", 900, 880) == "same", "2% of the baseline"
    assert trend("stored_p90_s", 0, 30) == "worse"


def test_the_definitions_measures_come_first():
    recs = [_wake(MON, misrouted=1, stored_p90_s=2)]
    assert [r["measure"] for r in report.rows(recs, ("stored_p90_s",))] == ["stored_p90_s", "misrouted"]


# ── when it is due ───────────────────────────────────────────────────────────

def _old(days: int = 14) -> list[dict]:
    return [_wake(MON - timedelta(days=days), misrouted=22)]


def test_due_from_monday_0830_once_a_week():
    assert report.week_due(_old(), MON) == "2026-W49"
    assert report.week_due(_old(), MON.replace(hour=8, minute=0)) is None, "before 08:30"
    assert report.week_due(_old(), MON + timedelta(days=2)) == "2026-W49", "a later wake that week"
    sent = _old() + [{"kind": "wake", "at": MON.isoformat(),
                      "dm": {"delivered": True, "report_week": "2026-W49"}}]
    assert report.week_due(sent, MON + timedelta(hours=3)) is None
    assert report.week_due(sent, MON + timedelta(days=7)) == "2026-W50"


def test_not_recorded_unless_delivered_and_not_for_none_or_a_young_bot():
    failed = _old() + [{"kind": "wake", "at": MON.isoformat(),
                        "dm": {"delivered": False, "report_week": "2026-W49"}}]
    assert report.week_due(failed, MON + timedelta(hours=1)) == "2026-W49"
    assert report.week_due(_old(), MON, "none") is None
    assert report.week_due(_old(days=3), MON) is None, "a Bot younger than a week"
    assert report.week_due([], MON) is None


# ── the message ──────────────────────────────────────────────────────────────

async def _bot(monkeypatch, tmp_path, fake=None):
    await fx.clear()
    fake = ib.install_slack(monkeypatch, fake or ib.FakeSlack())
    await ib.add_slack_source()
    ws = ib.make_workspace(tmp_path, monkeypatch)
    ib.ready_inbox_bot(ws)
    ib.install_inbox_input(monkeypatch)
    ib.fake_drafter(monkeypatch)
    bf.install_recall(monkeypatch, {})
    bf.install_reader(monkeypatch, {})
    import json
    from bot_plugins.inbox import bot_input
    _threads, cursor = await bot_input.InboxAdapter().pending(ib.BOT, None)
    # the Bot's first wake, two weeks ago (append_record stamps "now", so the line is
    # written as the ledger stores one): its readings are the baseline
    path = ledger.ledger_path(ib.BOT)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"wake": "w0", "trigger": {"kind": "manual"}, "outcome": "done",
                                "reason": "first", "measures": {"misrouted": 22},
                                "cursors": {"inbox": cursor}, "v": ledger.VERSION,
                                "at": (MON - timedelta(days=14)).isoformat(), "bot": ib.BOT,
                                "kind": "wake"}) + "\n", encoding="utf-8")
    return ws, fake


async def _wake_at(ws, at: datetime) -> str:
    return await runner.wake(ib.BOT, {"kind": "timer", "value": "08:30"}, workspace=ws,
                             today=at.date(), now=at)


def _wakes():
    return [r for r in ledger.read_ledger(ib.BOT) if r["kind"] == "wake"]


async def test_the_report_rides_in_the_wake_message_once_a_week(tmp_path, monkeypatch):
    ws, fake = await _bot(monkeypatch, tmp_path)
    await _wake_at(ws, MON)
    (text,) = [p for p in fake.posts if "this week" in p or "本周" in p]
    assert "swarmai://bots/" in text and "page=report" in text
    assert _wakes()[-1]["dm"]["report_week"] == "2026-W49"
    n = len(fake.posts)
    await _wake_at(ws, MON + timedelta(hours=4))
    assert not any("page=report" in p for p in fake.posts[n:]), "once a week"


async def test_a_report_not_delivered_goes_with_the_next_wake(tmp_path, monkeypatch):
    from core.messages.sources.base import SendFailed
    ws, fake = await _bot(monkeypatch, tmp_path,
                          fake=ib.FakeSlack(post_error=SendFailed("token revoked", fix="sign in")))
    await _wake_at(ws, MON)
    assert "report_week" not in (_wakes()[-1]["dm"] or {})
    fake.post_error = None
    await _wake_at(ws, MON + timedelta(hours=1))
    assert any("page=report" in p for p in fake.posts)
    assert _wakes()[-1]["dm"]["report_week"] == "2026-W49"


def test_a_report_that_does_not_fit_is_not_recorded(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from core.bots import dm, executor
    from core.bots.definition import BotDefinition
    sent = []

    async def deliver(message):
        sent.append(message)
        return "sent to you on Slack"
    monkeypatch.setattr(dm, "_owner_resolver", lambda: "U0OWNER")
    monkeypatch.setattr(dm, "_delivery", deliver)
    monkeypatch.setattr(executor, "_digest_items", lambda ctx: [
        dm.DMItem(f"p{i}", "x", "", "look", "l") for i in range(dm.MAX_ITEMS)])
    rows = [{"measure": "misrouted", "unit": "count", "baseline": 22, "this_week": 3,
             "compare": "baseline", "delta": -19}]
    ctx = executor.WakeContext(bot_id=ib.BOT, definition=BotDefinition(id=ib.BOT, name="Inbox Bot"),
                               workspace=None, wake_id="w", today=date(2026, 11, 30),
                               digest={"kind": "morning", "items": [SimpleNamespace(thread="t")]},
                               weekly={"week": "2026-W49", "rows": rows})
    entry = asyncio.run(executor.send_wake_message(ctx))
    assert entry["delivered"] is True and entry["weekly_shown"] is False
    assert "report_week" not in entry
    # review: a report longer than one message, alone in it, can never fit; it is told
    # (its link opens the whole table) rather than sent again on every wake of the week
    monkeypatch.setattr(executor, "_digest_items", lambda ctx: [])
    many = [{**rows[0], "measure": f"m{i}", "unit": None} for i in range(dm.MAX_ITEMS + 2)]
    alone = executor.WakeContext(bot_id=ib.BOT, definition=BotDefinition(id=ib.BOT, name="Inbox Bot"),
                                 workspace=None, wake_id="w2",
                                 today=date(2026, 11, 30), weekly={"week": "2026-W49", "rows": many})
    entry = asyncio.run(executor.send_wake_message(alone))
    assert entry["delivered"] is True and entry["report_week"] == "2026-W49"


async def test_a_quiet_input_wake_still_carries_the_report(tmp_path, monkeypatch):
    """A wake with nothing new and no digest (an input event, not the timer) sends the
    report alone, and the wake counts as done."""
    ws, fake = await _bot(monkeypatch, tmp_path)
    outcome = await runner.wake(ib.BOT, {"kind": "input", "value": "inbox"}, workspace=ws,
                                today=MON.date(), now=MON)
    assert outcome == "done"
    (text,) = fake.posts
    assert "page=report" in text and "misrouted" in text
    assert _wakes()[-1]["dm"]["report_week"] == "2026-W49"


async def test_a_reminder_wake_that_carries_the_report_is_done(tmp_path, monkeypatch):
    """Review: the open-loop path (a reminder due, nothing to read) that sends the week's
    report counts the wake as done and says so, like the quiet path."""
    from core.bots import executor, loops
    ws, fake = await _bot(monkeypatch, tmp_path)
    monkeypatch.setattr(loops, "reminders_due", lambda *a, **k: [{"item": "i1"}])
    monkeypatch.setattr(executor, "remind_loops", lambda *a, **k: None)
    outcome = await runner.wake(ib.BOT, {"kind": "input", "value": "inbox"}, workspace=ws,
                                today=MON.date(), now=MON)
    (text,) = fake.posts
    assert "page=report" in text
    last = _wakes()[-1]
    assert last["dm"]["report_week"] == "2026-W49"
    assert outcome == "done" and last["reason"] == "the week's report"
