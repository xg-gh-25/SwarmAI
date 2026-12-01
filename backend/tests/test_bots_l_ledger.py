"""The ledger cache keeps what its readers use (core/bots/ledger; the Bots K package's
hand-off: a busy Bot's parsed year held well over a hundred megabytes).

A wake older than the newest ``LAST_WAKES`` is kept without what no reader of an old wake
reads (its research context, where research ran, measure notes, loops, Brains, notes; of
its facts only each thread's ``ask_kind``); the newest wakes, and every record after the
oldest of them, stay whole. Every reader of the records gives the same answer from the
cache as from the whole file: the summary, the weekly report (table, history, due rule),
the permission ladder's readers, the open-loop reminders, the Host's recent reminders and
the waiting proposals.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from core.bots import ladder, ledger, loops, report
from tests import bots_fixtures as bf
from tests.bots_fixtures import BOT

T0 = datetime(2026, 9, 1, 9, 0, tzinfo=timezone.utc)


def _full(bot_id: str) -> list[dict]:
    out = []
    for line in ledger.ledger_path(bot_id).read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if isinstance(row, dict) and row.get("v") == ledger.VERSION and row.get("kind") in ledger.KINDS:
            out.append(row)
    return out


def _line(kind: str, at: datetime, **fields) -> str:
    return json.dumps({**fields, "v": ledger.VERSION, "at": at.isoformat(), "bot": BOT, "kind": kind}) + "\n"


def _busy_ledger(n: int) -> list[str]:
    """*n* wakes of every shape the readers look at, with the other kinds between them."""
    lines = []
    for i in range(n):
        at = T0 + timedelta(hours=6 * i)
        tid = f"ib-{i:016x}"
        if i % 3:
            lines.append(_line("wake", at, wake=f"w{i}", trigger={"kind": "input", "value": "inbox"},
                               outcome="quiet", reason="nothing new", measure_notes={},
                               measures={"misrouted": i % 5, "stored_p90_s": 600.0 + i},
                               cursors={"inbox": {"at": at.isoformat(), "id": f"it{i}"}}, dm=None,
                               ran_at="local"))
            continue
        dm = {"built": True, "delivered": i % 2 == 0, "why": "", "result": "sent", "threads": [tid],
              "told": {tid: f"sha{i}"}, "digest": {"kind": "morning", "day": at.date().isoformat(),
                                                   "threads": [tid]} if i % 4 == 0 else None}
        if i % 9 == 0:
            week = f"{at.isocalendar()[0]}-W{at.isocalendar()[1]:02d}"
            dm.update(report_week=week, report_snapshot={"v": 1, "week": week, "since": at.isoformat(),
                                                          "until": at.isoformat(), "rows": [{"measure": "misrouted"}]})
        lines.append(_line(
            "wake", at, wake=f"w{i}", trigger={"kind": "timer" if i % 2 else "input", "value": "08:30"},
            outcome="failed" if i % 7 == 0 else "done", reason=f"{i} thread(s)",
            threads=[{"thread": tid, "input": "inbox", "external": False}],
            facts={tid: {"ask_kind": "question", "needs_reply": True, "projects": ["Alpha"],
                         "input": {"lane": "reply", "who": ["U1"]}}},
            context={"units": [{"brain": "Alpha", "unit": f"u{k}", "path": "x/TECH.md", "line": k,
                                "visibility": "owner-only", "group": 0} for k in range(8)],
                     "reads": [{"tool": "Read", "path": f"/ws/f{k}.md"} for k in range(10)]},
            brains=["Alpha"], notes=2, loops=[], research_at=[{"group": 0, "ran_at": "local"}],
            actions=[{"action": "draft_reply", "thread": tid, "verdict": "allow",
                      "reason": "the policy allows it", "result": "draft prepared (dr1)", "draft": f"dr{i}"},
                     {"action": "auto_send", "thread": tid, "verdict": "allow", "reason": "approved class",
                      "result": "sent automatically", "class": "c1", "draft": f"dr{i}", "send": f"s{i}",
                      "who": "Priya"}],
            measures={"misrouted": i % 5, "handled_by_hand_share": 0.5 + (i % 10) / 100},
            cursors={"inbox": {"at": at.isoformat(), "id": f"it{i}"}}, input_errors={"calendar": "Err"} if i % 7 == 0 else None,
            dm=dm, ran_at="local", remote={"location": "hive:h1", "seq": i} if i % 5 == 0 else None))
        lines.append(_line("open", at, item=f"i{i}", thread=tid, what="x", due=""))
        if i % 2:
            lines.append(_line("close", at, item=f"i{i - 3}"))
        lines.append(_line("remind", at, item=f"i{i}", day=at.date().isoformat(), why="due",
                           actions=[{"action": "notify_self", "verdict": "allow", "result": "told"}]))
        lines.append(_line("escalation", at, escalation=f"e{i}", asks="policy-change-request",
                           summary="decide", thread=tid, proposal=f"p{i}" if i % 2 else None,
                           auto_class={"id": "c1"} if i % 4 == 0 else None))
        if i % 4 == 0:
            lines.append(_line("escalation_closed", at, escalation=f"e{i - 4}", why="dismissed"))
            lines.append(_line("class_change", at, **{"class": "c1", "change": "demoted", "why": "x",
                                                      "by": "person"}))
    return lines


def _readers(records: list[dict], now: datetime) -> dict:
    from core.bots import hosting
    from routers import bots as bots_router
    return {
        "summary": ledger.summary(BOT, records),
        "summary_since": ledger.summary(BOT, records, since=(T0 + timedelta(days=5)).isoformat()),
        "rows": report.rows(records, ("misrouted",)),
        "weekly": report.weekly_report(BOT, records=records, now=now),
        "baseline": report.baseline(records),
        "week_due": report.week_due(records, now),
        "markers": ladder.class_markers(records),
        "ask_kinds": ladder.draft_ask_kinds(records),
        "auto_sends": ladder.auto_sends(records),
        "done_today": loops.done_today(records, now.date().isoformat()),
        "reminders": loops.reminders_due(records, ledger.summary(BOT, records)["open_items"], now),
        "reminds": hosting._recent_reminds(records),
        "waiting": bots_router._waiting_proposals(BOT, records),
        "opened": sorted(r["item"] for r in records if r["kind"] == "open"),
        "remote": max((r.get("remote") or {}).get("seq", -1) for r in records),
    }


def test_slim_cache_same_results(tmp_path, monkeypatch):
    from core.bots import store
    bf.make_workspace(tmp_path, monkeypatch)
    # SOP proposals, so the waiting ones are read from the escalations asking for them
    monkeypatch.setattr(store, "list_proposals", lambda bot_id: [
        {"id": f"p{i}", "kind": "sop", "text": "x", "sha": "s"} for i in range(1, 120, 2)])
    path = ledger.ledger_path(BOT)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = _busy_ledger(120)
    path.write_text("".join(lines[:300]), encoding="utf-8")
    ledger.read_ledger(BOT)                      # a first read, then the rest appended
    with path.open("a", encoding="utf-8") as fh:
        fh.write("".join(lines[300:]))
    cached, full = ledger.read_ledger(BOT), _full(BOT)
    assert len(cached) == len(full)
    now = T0 + timedelta(hours=6 * 120)
    assert _readers(cached, now) == _readers(full, now)
    assert ledger.summary(BOT) == ledger.summary(BOT, full), "the cached summary too"


def test_old_wakes_are_slim_and_the_newest_whole(tmp_path, monkeypatch):
    bf.make_workspace(tmp_path, monkeypatch)
    path = ledger.ledger_path(BOT)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(_busy_ledger(90)), encoding="utf-8")
    cached, full = ledger.read_ledger(BOT), _full(BOT)
    wakes = [i for i, r in enumerate(full) if r["kind"] == "wake"]
    first_whole = wakes[-ledger.LAST_WAKES]
    assert cached[first_whole:] == full[first_whole:], "the newest wakes, and all after them, whole"
    old = [r for r in cached[:first_whole] if r["kind"] == "wake"]
    assert old and not any(k in r for r in old for k in ("context", "research_at", "brains", "notes", "loops"))
    assert all(set(f) <= {"ask_kind"} for r in old for f in (r.get("facts") or {}).values())
    assert [r for r in cached[:first_whole] if r["kind"] != "wake"] == \
        [r for r in full[:first_whole] if r["kind"] != "wake"], "other records are kept whole"
    # what the cache holds of an old wake that did something is far smaller than the file's
    busy = [i for i in range(first_whole) if full[i]["kind"] == "wake" and "context" in full[i]]
    size = lambda rows: sum(len(json.dumps(rows[i])) for i in busy)  # noqa: E731
    assert busy and size(cached) < 0.5 * size(full)

    # appending more wakes slims those that fall behind the newest, nothing else changes
    more = _busy_ledger(130)[len(_busy_ledger(90)):]
    with path.open("a", encoding="utf-8") as fh:
        fh.write("".join(more))
    cached, full = ledger.read_ledger(BOT), _full(BOT)
    wakes = [i for i, r in enumerate(full) if r["kind"] == "wake"]
    first_whole = wakes[-ledger.LAST_WAKES]
    assert cached[first_whole:] == full[first_whole:]
    assert not any("context" in r for r in cached[:first_whole])
    assert ledger.summary(BOT)["last_wakes"] == list(reversed([full[i] for i in wakes[-ledger.LAST_WAKES:]]))
