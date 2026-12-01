"""The weekly reports a Bot actually sent, kept for looking back (design
docs/design/2026-12-01-bots-entry-closeout.md §5.4, §6.3).

- the wake whose message carried the week's report, delivered and shown whole, has in its
  one ``dm`` entry both ``report_week`` and ``report_snapshot`` (the rows that went out,
  the window they cover); a message not delivered, or one whose report was cut off, has
  neither;
- ``weekly_report`` returns ``history``: at most 12 of them, newest first, the first one of
  each week, each with its saved rows (never computed again); a malformed one is skipped.
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from core.bots import dm, executor, report
from core.bots.definition import BotDefinition

ROWS = [{"measure": "misrouted", "unit": "count", "direction": "down", "baseline": 22,
         "last_week": 5, "this_week": 3, "compare": "baseline", "delta": -19, "trend": "better"}]
UNTIL = "2026-11-30T09:00:00+08:00"


@pytest.fixture
def owner(monkeypatch):
    monkeypatch.setattr(dm, "_owner_resolver", lambda: "U0OWNER")
    sent: list = []

    async def deliver(message):
        sent.append(message)
        return "sent to you on Slack"
    monkeypatch.setattr(dm, "_delivery", deliver)
    return sent


def _ctx(**kw) -> executor.WakeContext:
    return executor.WakeContext(bot_id="inbox", definition=BotDefinition(id="inbox", name="Inbox Bot"),
                                policy=SimpleNamespace(), workspace=None, wake_id="w",
                                today=date(2026, 11, 30), **kw)


def _weekly(rows=ROWS) -> dict:
    return {"week": "2026-W49", "rows": rows, "until": UNTIL,
            "since": (datetime.fromisoformat(UNTIL) - timedelta(days=7)).isoformat()}


def test_snapshot_only_when_delivered_whole(owner, monkeypatch):
    entry = asyncio.run(executor.send_wake_message(_ctx(weekly=_weekly())))
    assert entry["delivered"] is True and entry["report_week"] == "2026-W49"
    assert entry["report_snapshot"] == {"v": 1, "week": "2026-W49", "until": UNTIL,
                                        "since": "2026-11-23T09:00:00+08:00", "rows": ROWS}

    # cut off: the message's own news filled it, the report folded into "+N more"
    monkeypatch.setattr(executor, "_digest_items", lambda ctx: [
        dm.DMItem(f"p{i}", "x", "", "look", "l") for i in range(dm.MAX_ITEMS)])
    cut = asyncio.run(executor.send_wake_message(_ctx(
        weekly=_weekly(), digest={"kind": "morning", "items": [SimpleNamespace(thread="t")]})))
    assert cut["delivered"] is True and cut["weekly_shown"] is False
    assert "report_week" not in cut and "report_snapshot" not in cut

    # not delivered
    monkeypatch.setattr(executor, "_digest_items", lambda ctx: [])

    async def fails(message):
        return "not sent: token revoked"
    monkeypatch.setattr(dm, "_delivery", fails)
    failed = asyncio.run(executor.send_wake_message(_ctx(weekly=_weekly())))
    assert failed["delivered"] is False
    assert "report_week" not in failed and "report_snapshot" not in failed

    # no report due and nothing else to tell: no message, so no snapshot either
    assert asyncio.run(executor.send_wake_message(_ctx(weekly=None))) is None


def _sent_wake(week: str, at: str, rows=ROWS, *, delivered=True, snapshot=True, **extra) -> dict:
    snap = {"v": 1, "week": week, "since": at, "until": at, "rows": rows}
    dm_ = {"delivered": delivered, "report_week": week, **({"report_snapshot": snap} if snapshot else {})}
    return {"kind": "wake", "at": at, "dm": dm_, **extra}


def test_history_order_and_cap(caplog):
    base = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)
    records = [{"kind": "wake", "at": base.isoformat(), "measures": {"misrouted": 10}}]
    for i in range(15):
        at = (base + timedelta(days=7 * (i + 1))).isoformat()
        records.append(_sent_wake(f"2026-W{i + 3:02d}", at, rows=[{**ROWS[0], "this_week": i}]))
    # a second snapshot of a week already sent: the first one stays
    records.append(_sent_wake("2026-W17", (base + timedelta(days=106)).isoformat(),
                              rows=[{**ROWS[0], "this_week": 999}]))
    # before snapshots existed: a report_week with no snapshot, never shown
    records.insert(1, _sent_wake("2026-W02", base.isoformat(), snapshot=False))
    # a message not delivered carries none (a forged one is ignored too)
    records.append(_sent_wake("2026-W30", (base + timedelta(days=200)).isoformat(), delivered=False))
    # a malformed one is skipped, and the warning carries no rows
    bad = _sent_wake("2026-W31", (base + timedelta(days=210)).isoformat())
    bad["dm"]["report_snapshot"] = {"v": 1, "week": "2026-W31", "rows": "SECRET-ROWS"}
    records.append(bad)
    with caplog.at_level("WARNING", logger="core.bots.report"):
        got = report.weekly_report("inbox", records=records,
                                   now=base + timedelta(days=250))["history"]
    assert len(got) == report.HISTORY_MAX == 12
    weeks = [h["week"] for h in got]
    assert weeks == [f"2026-W{n:02d}" for n in range(17, 5, -1)], "newest first, at most 12"
    assert got[0]["rows"][0]["this_week"] == 14, "the first snapshot of its week, never the later one"
    assert set(got[0]) == {"week", "since", "until", "rows"}
    assert "SECRET-ROWS" not in caplog.text and "2026-W31" not in weeks

    # the saved rows are what is shown: records added since, and the direction constants,
    # change nothing in them
    later = records + [{"kind": "wake", "at": (base + timedelta(days=260)).isoformat(),
                        "measures": {"misrouted": 1}}]
    again = report.weekly_report("inbox", records=later, now=base + timedelta(days=261))["history"]
    assert again == got


def test_runner_weekly_names_its_window():
    """The table the wake sends says which window it covers (until: the wake's time)."""
    from core.bots import runner
    tz = timezone(timedelta(hours=8))
    now = datetime(2026, 11, 30, 9, 0, tzinfo=tz)
    records = [{"kind": "wake", "at": (now - timedelta(days=14)).isoformat(), "measures": {"misrouted": 22}}]
    defn = BotDefinition(id="inbox", name="Inbox Bot")
    weekly = runner._weekly(records, {"misrouted": 3}, defn, now)
    assert weekly["week"] == "2026-W49" and weekly["until"] == now.isoformat()
    assert weekly["since"] == (now - timedelta(days=7)).isoformat()
