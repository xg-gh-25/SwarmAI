"""Ledger timings and memory for a year of wakes (design docs/design/2026-11-27-bots.md §23
item 11): read_ledger, summary, and a repeated read after one more record, as the Bot page,
a wake and Needs You do them, and the memory the ledger cache holds for the Bot.

Run from backend/: ``python scripts/bench_bot_ledger.py <empty tmp dir>``. Builds a
synthetic ledger of 365 days x 100 wakes (80% quiet, 20% with facts, context and actions)
plus open/close records under that dir's app data (``SWARM_DATA_DIR``), prints one JSON
line of timings (seconds, best of three where repeated) and ``cache_mb``: what the cache
holds after a cold read and five page summaries (tracemalloc, in a pass of its own so it
does not slow the timings)."""
from __future__ import annotations

import gc
import json
import os
import random
import sys
import time
import tracemalloc
from pathlib import Path

tmp = Path(sys.argv[1])
os.environ["SWARM_DATA_DIR"] = str(tmp / "data")
sys.path.insert(0, os.getcwd())

from core.bots import ledger  # noqa: E402

BOT = "bench-bot"
path = ledger.ledger_path(BOT)
path.parent.mkdir(parents=True, exist_ok=True)
rnd = random.Random(7)
lines = []
for day in range(365):
    for i in range(100):
        at = f"2026-{1 + day // 31 % 12:02d}-{1 + day % 28:02d}T{i % 24:02d}:{i % 60:02d}:00+00:00"
        if rnd.random() < 0.8:
            rec = {"wake": f"w{day}-{i}", "trigger": {"kind": "input", "value": "inbox"}, "ran_at": "local",
                   "outcome": "quiet", "reason": "nothing new", "measures": {"misrouted": 1, "stored_p90_s": 600.0},
                   "measure_notes": {}, "cursors": {"inbox": {"at": at, "id": f"it{i}"}}, "dm": None}
        else:
            tid = f"ib-{day:04d}{i:04d}abcdef01"
            facts = {tid: {"projects": ["Alpha"], "people": ["U1"], "ask_kind": "question", "due": "",
                           "needs_reply": True, "commitments": [], "input": {"lane": "reply", "who": ["U1"],
                           "received": at, "thread": "D1:1", "source": "slack-1"}}}
            rec = {"wake": f"w{day}-{i}", "trigger": {"kind": "input", "value": "inbox"}, "ran_at": "local",
                   "outcome": "done", "reason": "1 thread(s), 0 due item(s)",
                   "threads": [{"thread": tid, "input": "inbox", "external": False}], "facts": facts,
                   "brains": ["Alpha"], "context": {"units": [{"brain": "Alpha", "unit": f"u{k}", "path": "x/TECH.md",
                   "line": k, "visibility": "owner-only", "group": 0} for k in range(8)],
                   "personal": [], "cognition": [{"brain": "Alpha", "query_sha": "abc", "units": [f"u{k}" for k in range(8)]}],
                   "reads": [{"tool": "Read", "path": f"/ws/Projects/Alpha/f{k}.md"} for k in range(10)],
                   "sessions": ["s1"]},
                   "notes": 2, "actions": [{"action": "draft_reply", "thread": tid, "verdict": "allow",
                   "reason": "the policy allows it", "result": "draft prepared (dr1)", "draft": "dr1"}],
                   "loops": [], "research_at": [{"group": 0, "ran_at": "local"}],
                   "measures": {"misrouted": 1}, "measure_notes": {}, "cursors": {"inbox": {"at": at, "id": "x"}},
                   "dm": {"built": True, "delivered": True, "why": "", "result": "sent to you on Slack",
                          "threads": [tid], "told": {tid: "abc"}, "digest": None}}
        lines.append(json.dumps({**rec, "v": 1, "at": at, "bot": BOT, "kind": "wake"}) + "\n")
    lines.append(json.dumps({"v": 1, "at": f"2026-01-01T00:00:{day % 60:02d}+00:00", "bot": BOT, "kind": "open",
                             "item": f"i{day}", "thread": "t", "what": "x", "due": ""}) + "\n")
    if day % 2:
        lines.append(json.dumps({"v": 1, "at": "2026-01-01T00:00:00+00:00", "bot": BOT, "kind": "close",
                                 "item": f"i{day - 1}"}) + "\n")
path.write_text("".join(lines), encoding="utf-8")
size = path.stat().st_size
del lines


def timed(fn, n=3):
    best = None
    for _ in range(n):
        t = time.perf_counter()
        out = fn()
        d = time.perf_counter() - t
        best = d if best is None else min(best, d)
    return best, out


first_t, recs = timed(lambda: ledger.read_ledger(BOT), 1)
again_t, _ = timed(lambda: ledger.read_ledger(BOT))
summ_t, _ = timed(lambda: ledger.summary(BOT))
with path.open("a", encoding="utf-8") as fh:     # one more record, as the executor appends it
    fh.write(json.dumps({"wake": "new", "outcome": "quiet", "reason": "nothing new", "v": 1,
                         "at": "2026-12-31T23:59:00+00:00", "bot": BOT, "kind": "wake"}) + "\n")
tail_t, recs2 = timed(lambda: ledger.read_ledger(BOT), 1)
assert len(recs2) == len(recs) + 1
page_t, _ = timed(lambda: [ledger.summary_for(BOT) for _ in range(5)], 1)
count = len(recs2)

# memory: a cold read and the page's summaries, with nothing else of this script held
del recs, recs2
ledger._CACHE.clear()
ledger._SUMMARIES.clear()
gc.collect()
tracemalloc.start()
ledger.read_ledger(BOT)
for _ in range(5):
    ledger.summary_for(BOT)
gc.collect()
held, _peak = tracemalloc.get_traced_memory()
tracemalloc.stop()
print(json.dumps({"records": count, "bytes": size, "read_first_s": round(first_t, 4),
                  "read_again_s": round(again_t, 4), "read_after_append_s": round(tail_t, 4),
                  "summary_s": round(summ_t, 4), "five_summaries_s": round(page_t, 4),
                  "cache_mb": round(held / 1e6, 1)}))
