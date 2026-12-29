"""The five-dimension audit reads the agent's own validation reports (design
2026-10-24-swarmai-usable-by-anyone.md §3.3.4), for any language's commands.

What is tested:
- the REPORT lists the lessons kept in the run, escaped, as plain text;
- the trace matrix has no result column (no runner, no pass semantics); the audit
  details and the REPORT list each TEST report's commands and results;
- Quality counts a finding closed by a reported test as closed only when R2 judged
  the test ADEQUATE, and reports how many were confirmed by review;
- a TEST report whose blob cannot be read is shown as unreadable, never raised.

``_audit`` builds a minimal audit; other audit tests import it.
"""
from __future__ import annotations

from core.run_protocol import trace
from core.run_protocol.audit import build, render


def _audit(**kw):
    projection = {"run_id": "run_x", "status": "completed", "landing": "landed",
                  "reason": None, "human_decisions": 0}
    contract = {"run_id": "run_x", "mode": "isolated", "expected_repos": ["repo"]}
    events = [{"kind": "run_create", "at": "2026-10-22T00:00:00+00:00", "payload": {}},
              {"kind": "validation_report", "at": "2026-10-22T00:00:20+00:00",
               "payload": {"stage": "test", "repo": "repo", "code_tree": "1" * 40,
                           "n_pass": 1, "n_fail": 1, "n_not_run": 0}}]
    return build(run_id="run_x", projection=projection, events=events, repos_isolated=1,
                 contract=contract, open_checks={},
                 audit_through="COMPLETED", commits={"repo": "a" * 40}, **kw)


def test_report_lists_kept_lessons_as_plain_text():
    lessons = [{"id": "L1", "statement": "Use a [link](http://x) *never*",
                "outcome": {"status": "kept_in_run", "result": "kept_in_run"}},
               {"id": "L2", "statement": "applied one", "outcome": {"status": "applied"}}]
    report = render(_audit(findings=[], lessons=lessons), fmt="report")
    section = report.split("## Lessons kept in this run")[1]
    assert "L1" in section and "L2" not in section
    assert "[link](http://x)" not in section and "\\[link\\]" in section


def test_trace_matrix_has_no_result_and_reports_list_commands():
    design = {"exit_criteria": [{"id": "X1", "kind": "test", "ref": "pkg/a_test.go TestA",
                                 "covers": ["R1.1"]}], "tasks": []}
    m = trace.matrix(design)
    assert "results" not in m["rows"]["R1.1"]["exits"][0]
    reports = {"repo": {"commands": [{"command": "go test ./pkg", "result": "pass"},
                                     {"command": "go vet ./...", "result": "fail",
                                      "reason": "shadowed err"}]}}
    audit = _audit(findings=[], design=design, test_reports=reports)
    assert audit["details"]["test_reports"]["repo"][1]["result"] == "fail"
    report = render(audit, fmt="report")
    assert "go test ./pkg" in report and "go vet ./..." in report and "shadowed err" in report


def test_quality_counts_a_reported_test_closure_only_when_review_confirmed_it():
    base = {"kind": "behavior", "severity": "HIGH", "file": "a.go", "line": 1,
            "claim": "c", "expert": "correctness"}
    confirmed = {**base, "canonical_id": "CF-1", "status": "closed_proven", "r2_status": "ADEQUATE"}
    pending = {**base, "file": "b.go", "canonical_id": "CF-2", "status": "closed_proven", "r2_status": None}
    q = _audit(findings=[confirmed, pending])["summary"]["quality"]
    assert (q["findings_closed"], q["findings_confirmed"], q["findings_total"]) == (1, 1, 2)
    assert q["verdict"] == "WARN"


def test_an_unreadable_test_report_blob_does_not_break_the_completed_audit(tmp_path):
    """The audit refresh runs after reflect_complete is logged: a TEST report whose
    blob cannot be read must show as unreadable, not raise (that left run.json,
    REPORT.md and the card stale behind a completed log)."""
    from core.run_protocol import engine as eng
    from core.run_protocol.store import BlobUnreadable

    class Store:
        def read_blob(self, digest):
            raise BlobUnreadable("blob gone")

    fake = type("E", (), {"store": Store(), "run_id": "run_x"})()
    event = {"kind": "validation_report",
             "payload": {"stage": "test", "repo": "repo",
                         "report_json": {"blob": "a" * 64}}}
    reports = eng.RunEngine._test_reports(fake, [event])
    assert reports["repo"].get("unreadable"), reports
    audit = _audit(findings=[], test_reports=reports)
    report = render(audit, fmt="report")
    assert "repo" in report and "could not be read" in report
