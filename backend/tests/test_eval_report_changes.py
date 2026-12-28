"""The eval report calls a run or a case good only when it passed.

Questions answered (reports rendered from run records in tmp_path; the rest of the report:
test_eval_report_render.py):
- "Changes since last run": which side of a change is green, for every kind of status;
- "Everything passed this run" and "consecutive clean runs" stop at a failure, an error and
  a timeout alike.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.eval_runner import generate_html_report


@pytest.mark.parametrize("before,now,icon", [
    ("passed", "failed", "🟢→🔴"), ("passed", "timeout", "🟢→🔴"), ("passed", "error", "🟢→🔴"),
    ("failed", "passed", "🔴→🟢"), ("timeout", "passed", "🔴→🟢"),
    ("failed", "timeout", "🔴→🔴"), ("error", "failed", "🔴→🔴"),
])
def test_a_change_is_green_only_when_the_case_passes(tmp_path, before, now, icon):
    """A pass that became a timeout or an error was listed as 🔴→🟢, and the same report
    said "Everything passed this run"."""
    def run(run_id, status, day):
        return {"run_id": run_id, "triggered_by": "canary", "total_cases": 1, "scored_count": 1,
                "triggered_at": f"2026-10-{day}T00:00:00+00:00", "duration_seconds": 1,
                "cases_passed": int(status == "passed"), "cases_failed": int(status == "failed"),
                "cases_error": int(status == "error"), "cases_timeout": int(status == "timeout"),
                "cases_skipped": 0,
                "cases": [{"id": "P1", "status": status, "eval_method": "programmatic", "notes": ""}]}

    history = tmp_path / "Eval" / "EvalHistory"
    history.mkdir(parents=True)
    (history / "r0.json").write_text(json.dumps(run("r0", before, 25)))
    case = {"id": "P1", "category": "recall", "dimension": "capability", "tier": "stable",
            "evaluators": ["canary_pass"], "eval_method": "programmatic"}
    html = Path(generate_html_report(run("r1", now, 26), {"cases": [case]}, tmp_path)).read_text()
    assert f"{icon} <code>P1</code> {before} → {now}" in html
    assert ("did not pass this run" in html) == (now != "passed")
    if now != "passed":
        assert "Everything passed this run" not in html


@pytest.mark.parametrize("problem", ["cases_failed", "cases_error", "cases_timeout"])
def test_a_run_with_a_timeout_or_an_error_is_no_clean_run(tmp_path, problem):
    """The header counted "consecutive clean runs" by failures alone."""
    def run(run_id, day, **counts):
        return {"run_id": run_id, "triggered_by": "biweekly", "total_cases": 100, "scored_count": 100,
                "triggered_at": f"2026-10-{day}T00:00:00+00:00", "duration_seconds": 1, "cases_passed": 99,
                "cases_failed": 0, "cases_error": 0, "cases_timeout": 0, "cases_skipped": 0,
                "cases": [], **counts}

    def header(root, *history):
        folder = root / "Eval" / "EvalHistory"
        folder.mkdir(parents=True)
        for r in history:
            (folder / f"{r['run_id']}.json").write_text(json.dumps(r))
        return Path(generate_html_report(run("now", 20), {"cases": []}, root)).read_text()

    clean = [run("r1", 11), run("r2", 12), run("r3", 13)]
    assert "4 consecutive clean runs" in header(tmp_path / "clean", *clean)
    clean[1][problem] = 1
    clean[1]["cases"] = [{"id": "SLOW", "status": problem.removeprefix("cases_")}]
    html = header(tmp_path / problem, *clean)
    assert "2 consecutive clean runs" in html and "Last failure: 2026-10-12: SLOW" in html
