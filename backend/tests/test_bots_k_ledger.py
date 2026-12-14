"""a Bot's ledger is read incrementally and written off the event loop
(design 2026-11-27-bots §3: the executor is its one writer, append-only).

- a read after an append parses only the new tail, and gives exactly what a full parse
  of the file gives; a file truncated or rewritten in place is parsed whole again; a
  torn last line is left until it is whole;
- a wake writes its records and scans its ledger on the ``bots`` pool, never on the
  event loop's thread.
"""
from __future__ import annotations

import asyncio
import json
import threading

from core.bots import ledger, loops, runner
from tests import bots_fixtures as bf
from tests.bots_fixtures import BOT


def _full(bot_id: str) -> list[dict]:
    """What a parse of the whole file gives, without the cache."""
    out = []
    for line in ledger.ledger_path(bot_id).read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("v") == ledger.VERSION and row.get("kind") in ledger.KINDS:
            out.append(row)
    return out


def test_incremental_read_equals_full(tmp_path, monkeypatch):
    bf.make_workspace(tmp_path, monkeypatch)
    for i in range(50):
        ledger.append_record(BOT, "wake", wake=f"w{i}", outcome="quiet", reason="nothing new")
    assert ledger.read_ledger(BOT) == _full(BOT)
    parsed: list[int] = []
    real = ledger._parse_lines

    def counting(text):
        rows = real(text)
        parsed.append(text.count("\n"))
        return rows
    monkeypatch.setattr(ledger, "_parse_lines", counting)
    ledger.append_record(BOT, "open", item="i1", thread="t1", what="x", due="")
    ledger.append_record(BOT, "close", item="i1")
    got = ledger.read_ledger(BOT)
    assert parsed == [2], "only the two new lines were parsed"
    assert got == _full(BOT) and len(got) == 52
    assert ledger.read_ledger(BOT, kinds=("open",))[0]["item"] == "i1"
    parsed.clear()
    assert ledger.read_ledger(BOT) == got and parsed == [], "nothing new: nothing parsed"

    # a torn last line (a write in progress) is left until it is whole
    path = ledger.ledger_path(BOT)
    line = json.dumps({"v": 1, "at": "2026-12-01T00:00:00+00:00", "bot": BOT, "kind": "wake",
                       "wake": "torn", "outcome": "quiet"}) + "\n"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line[:20])
    assert ledger.read_ledger(BOT) == got
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line[20:])
    assert ledger.read_ledger(BOT)[-1]["wake"] == "torn"

    # truncated, then rewritten in place with the same size: parsed whole again
    rows = path.read_text(encoding="utf-8").splitlines(keepends=True)
    path.write_text("".join(rows[:10]), encoding="utf-8")
    assert ledger.read_ledger(BOT) == _full(BOT) and len(ledger.read_ledger(BOT)) == 10
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace('"w1"', '"x1"'), encoding="utf-8")
    assert ledger.read_ledger(BOT) == _full(BOT)
    assert any(r.get("wake") == "x1" for r in ledger.read_ledger(BOT))
    # the summary follows the file too
    assert ledger.summary(BOT)["last_wakes"][0]["wake"] == _full(BOT)[-1]["wake"]


def test_wake_writes_off_event_loop(tmp_path, monkeypatch):
    loops.clear()           # no open-loop activity another test queued
    ws = bf.make_workspace(tmp_path, monkeypatch)
    bf.ready_bot(ws)
    bf.reset_home_checks(monkeypatch)
    adapter = bf.install_adapter(monkeypatch, bf.FakeAdapter(threads=[bf.thread("t1")]))
    bf.install_reader(monkeypatch, {"projects": ["Alpha"], "people": [], "ask_kind": "question",
                                    "due": "", "needs_reply": True, "commitments": []})
    bf.install_recall(monkeypatch, {})
    bf.install_research(monkeypatch, bf.actions_block([
        {"action": "track_item", "thread": "t1", "args": {"what": "the Alpha plan", "due": ""}}]))
    threads: dict[str, set] = {"append": set(), "scan": set()}
    real_append, real_due = ledger.append_record, loops.reminders_due

    def append(*a, **k):
        threads["append"].add(threading.get_ident())
        return real_append(*a, **k)

    def due(*a, **k):
        threads["scan"].add(threading.get_ident())
        return real_due(*a, **k)
    monkeypatch.setattr(ledger, "append_record", append)
    monkeypatch.setattr(loops, "reminders_due", due)

    async def run():
        loop_thread = threading.get_ident()
        out = await runner.wake(BOT, {"kind": "input", "value": "inbox"}, workspace=ws)
        return loop_thread, out
    loop_thread, out = asyncio.run(run())
    assert out == "done" and adapter.pending_calls == 1
    assert len(threads["append"]) >= 1 and loop_thread not in threads["append"], \
        "every ledger record is written off the event loop"
    assert threads["scan"] and loop_thread not in threads["scan"], "the wake's scans too"
    kinds = [r["kind"] for r in ledger.read_ledger(BOT)]
    assert kinds == ["started", "open", "wake"], "the wake's started record first"



def test_only_the_most_recent_ledgers_are_kept(tmp_path, monkeypatch):
    bf.make_workspace(tmp_path, monkeypatch)
    ids = [f"bot-{n}" for n in range(ledger.MAX_CACHED + 2)]
    for b in ids:
        ledger.append_record(b, "wake", wake="w", outcome="quiet")
        assert len(ledger.read_ledger(b)) == 1
    kept = [k for k in ledger._CACHE if any(k.endswith(f"/{b}/ledger.jsonl") for b in ids)]
    assert len(kept) == ledger.MAX_CACHED and not any(k.endswith("/bot-0/ledger.jsonl") for k in kept)
    assert len(ledger.read_ledger("bot-0")) == 1, "an evicted ledger is read again whole"

