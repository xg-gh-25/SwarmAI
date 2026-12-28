"""When the audit folds TS-1 into the carry line (design docs/design/2026-11-01-pipeline-
delivery-friction.md E2).

Question the test answers: is TS-1 folded into the carry line only when every TS-1 problem is
a stale tree and LG-1 is not open, and kept when it names a failed command or a missing report?
"""
from __future__ import annotations

from core.run_protocol import audit

STALE = "r: the test report is for tree aaaa, the code is now bbbb; test again and report"


def test_ts1_is_folded_into_the_carry_only_when_it_is_the_carry():
    carried = "tests carried over a main move: r (main x->y)"
    assert "TS-1" not in audit._merged_into_carry({"TS-1": STALE, "RV-6": "x"}, carried)
    assert "TS-1" not in audit._merged_into_carry({"TS-1": STALE + "; " + STALE.replace("r:", "s:")}, carried)
    # no carry: TS-1 is its own line
    assert "TS-1" in audit._merged_into_carry({"TS-1": STALE}, None)
    # a failed command or a missing report is another fact: kept
    failed = STALE + "; r: the TEST report has 2 failed command(s); fix them and report again"
    assert "TS-1" in audit._merged_into_carry({"TS-1": failed}, carried)
    missing = "s: no test validation report; run your tests"
    assert "TS-1" in audit._merged_into_carry({"TS-1": missing}, carried)
    # LG-1 open too: the carry no longer describes the landing
    assert "TS-1" in audit._merged_into_carry({"TS-1": STALE, "LG-1": "x"}, carried)
