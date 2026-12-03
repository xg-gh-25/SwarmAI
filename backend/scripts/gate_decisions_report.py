#!/usr/bin/env python3
"""Count gate decisions per rule, by where each came from and whether anyone was asked.

Reads ``gate_decisions.jsonl`` (``core.gate_decision_log``, the same file and loader
``scripts/gate_audit.py`` uses) and prints one row per (gate, rule): the decisions by
``source`` (person, host, timeout, no_decider, dispatched_task, approval_disabled,
gate), how many
of them prompted someone, and the split of answers. ``gate_audit.py`` answers "is a
gate firing, and how often per day"; this one answers "who decides each rule's waits,
and how many denials nobody was asked about". Rows written before ``source`` existed
count as ``source=unrecorded``.

Usage: python scripts/gate_decisions_report.py [--since YYYY-MM-DD] [--gate NAME] [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core.gate_decision_log import log_path  # noqa: E402
from scripts.gate_audit import load  # noqa: E402


def summarize(records) -> dict:
    """``{(gate, rule): {"total", "prompted", "source": Counter, "decision": Counter,
    "decided_by": Counter}}`` over *records* (force bypasses left out)."""
    out: dict = defaultdict(lambda: {"total": 0, "prompted": 0, "source": Counter(),
                                     "decision": Counter(), "decided_by": Counter()})
    for rec in records:
        if rec.get("decision") == "force_bypass":
            continue
        key = (str(rec.get("gate", "?")), str(rec.get("rule") or "-"))
        row = out[key]
        row["total"] += 1
        row["prompted"] += 1 if rec.get("prompted") else 0
        row["source"][str(rec.get("source") or "unrecorded")] += 1
        row["decision"][str(rec.get("decision", "?"))] += 1
        row["decided_by"][str(rec.get("decided_by"))] += 1
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--since")
    ap.add_argument("--gate")
    ap.add_argument("--json", action="store_true", help="print the counts as JSON")
    ns = ap.parse_args(argv)
    records = (r for r in load(log_path(), ns.since)
               if not ns.gate or r.get("gate") == ns.gate)
    rows = summarize(records)
    if ns.json:
        print(json.dumps([{"gate": g, "rule": r, "total": v["total"], "prompted": v["prompted"],
                           "source": dict(v["source"]), "decision": dict(v["decision"]),
                           "decided_by": dict(v["decided_by"])}
                          for (g, r), v in sorted(rows.items())], indent=1))
        return 0
    if not rows:
        print(f"no decisions in {log_path()}")
        return 0
    for (gate, rule), v in sorted(rows.items(), key=lambda kv: (kv[0][0], -kv[1]["total"])):
        sources = " ".join(f"{k}:{n}" for k, n in sorted(v["source"].items()))
        answers = " ".join(f"{k}:{n}" for k, n in sorted(v["decision"].items()))
        print(f"{gate:28} {rule:34} total={v['total']:5} prompted={v['prompted']:5}  "
              f"[{sources}]  [{answers}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
