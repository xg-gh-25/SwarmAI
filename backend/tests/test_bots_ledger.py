"""The Bot ledger (core/bots/ledger.py): record shape, tolerant reader, summary, and its
single writer (design §3: only the executor writes it)."""
from __future__ import annotations

import ast
import json
from pathlib import Path

from core.bots import executor, ledger
from tests.bots_fixtures import BOT


def test_records_have_the_shape_and_read_back():
    executor.record(BOT, "wake", wake="w1", trigger={"kind": "timer", "value": "08:00"},
                    outcome="quiet", reason="nothing new", measures={"m": 1.5}, cursors={"inbox": "c1"})
    executor.record(BOT, "open", item="i1", thread="t1", what="send the deck", due="2026-11-28")
    rows = ledger.read_ledger(BOT)
    assert [r["kind"] for r in rows] == ["wake", "open"]
    assert rows[0]["v"] == ledger.VERSION and rows[0]["bot"] == BOT and rows[0]["at"]
    assert rows[0]["wake"] == "w1" and rows[0]["outcome"] == "quiet"
    assert ledger.read_ledger(BOT, kinds=("open",))[0]["item"] == "i1"


def test_reader_skips_bad_lines():
    executor.record(BOT, "wake", wake="w1", outcome="done")
    path = ledger.ledger_path(BOT)
    with path.open("a", encoding="utf-8") as fh:
        fh.write('{"v": 1, "kind": "wake", "outco')          # torn
        fh.write("\nnot json\n[1, 2]\n")
        fh.write(json.dumps({"v": 99, "kind": "wake"}) + "\n")
        fh.write(json.dumps({"v": 1, "kind": "gossip"}) + "\n")
    executor.record(BOT, "wake", wake="w2", outcome="failed", reason="x")
    assert [r["wake"] for r in ledger.read_ledger(BOT)] == ["w1", "w2"]
    assert ledger.read_ledger("no-such-bot") == []


def test_summary_streak_series_open_items_and_cursors():
    for i, outcome in enumerate(["done", "failed", "failed", "failed"]):
        executor.record(BOT, "wake", wake=f"w{i}", outcome=outcome, measures={"m": i},
                        cursors={"inbox": f"c{i}"} if outcome == "done" else None)
    executor.record(BOT, "open", item="a", thread="t", what="x", due="")
    executor.record(BOT, "open", item="b", thread="t", what="y", due="")
    executor.record(BOT, "close", item="a")
    executor.record(BOT, "escalation", escalation="e1", asks="only-person-can-decide", summary="s")
    s = ledger.summary(BOT)
    assert s["failure_streak"] == 3
    assert [p["value"] for p in s["measures"]["m"]] == [0, 1, 2, 3]
    assert [i["item"] for i in s["open_items"]] == ["b"]
    assert [e["escalation"] for e in s["open_escalations"]] == ["e1"]
    assert s["cursors"] == {"inbox": "c0"}, "a failed wake's cursor is never saved"
    assert s["last_wakes"][0]["wake"] == "w3"


def test_append_record_is_called_only_by_the_executor():
    root = Path(__file__).resolve().parents[1]
    callers = []
    for path in root.rglob("*.py"):
        rel = path.relative_to(root).as_posix()
        if rel.startswith(("tests/", ".venv/")) or "/site-packages/" in rel:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr == "append_record":
                callers.append(rel)
            elif isinstance(node, ast.Name) and node.id == "append_record":
                callers.append(rel)
    assert set(callers) == {"core/bots/executor.py"}, callers
