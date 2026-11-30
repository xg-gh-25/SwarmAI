"""The landing summary says who produced each claim: the system or the agent.

Before: "Landing checks passed" stood next to test results (``report-tests``, the
BUILD / TEST reports) and review answers without saying those are the agent's own
word. Now each claim is labelled: the landing checks (git trees, event log) and the
declared checks whose Bash calls the run made (their exit status, as the daemon
recorded it) are system-observed; test reports and review answers are agent-reported.
Labels only: nothing blocks on them.
"""
from __future__ import annotations

from types import SimpleNamespace

from core.run_protocol import audit
from core.run_protocol.engine import RunEngine


def _audit(details, landing="landed", through="COMPLETED"):
    return {"run_id": "run_x", "audit_through": through, "outcome": {"landing": landing},
            "details": {"requirement": "swap the operands", **details}}


def test_claims_are_labelled():
    text = audit._conclusion(_audit({"validation": ["TEST repo: 2 pass, 0 fail"],
                                     "reports_reviewed": False, "review_answers": 2,
                                     "observed_checks": {"unit-tests": "pass", "lint": "fail"}}))
    assert "landing checks passed (system-observed: the run's git trees and event log)" in text
    assert "Declared checks (system-observed: the exit status of the run's own Bash calls): " \
           "lint fail, unit-tests pass." in text
    assert "Test results (agent-reported): not checked by a review expert." in text
    assert "Review answers (agent-reported): the experts' own words." in text


def test_agent_reports_alone_are_never_called_observed():
    text = audit._conclusion(_audit({"validation": ["TEST repo: 2 pass"],
                                     "reports_reviewed": True, "review_answers": 1},
                                    landing=None, through="DELIVER"))
    assert text.startswith("Delivered: swap the operands. Landing checks passed (system-observed")
    assert "Test results (agent-reported): read by a review expert, not rerun." in text
    assert "Declared checks" not in text
    # a label, never a verdict: a failing declared check still reads as delivered
    failed = audit._conclusion(_audit({"observed_checks": {"unit-tests": "fail"}}))
    assert failed.startswith("Delivered: swap the operands. Landed (")


def test_review_answers_are_counted_from_the_events():
    projection = {"run_id": "run_x", "status": "completed", "landing": "landed",
                  "reason": None, "human_decisions": 0}
    contract = {"run_id": "run_x", "mode": "isolated", "expected_repos": ["repo"]}
    events = [{"kind": "answer", "stage": "review", "at": "2026-11-30T00:00:00+00:00",
               "payload": {}}]
    value = audit.build(run_id="run_x", projection=projection, events=events, findings=[],
                        contract=contract, open_checks={}, audit_through="COMPLETED",
                        repos_isolated=1, observed_checks={"unit-tests": "pass"})
    assert value["details"]["review_answers"] == 1
    assert value["details"]["observed_checks"] == {"unit-tests": "pass"}
    assert "unit-tests pass" in audit.render(value, fmt="report")


def test_observed_checks_come_from_the_runs_bash_calls(monkeypatch):
    from core.ingestion.sources import s2_session
    rows = {
        "s1": [{"created_at": "2026-11-29T00:00:00+00:00", "role": "assistant", "content": [
                    {"type": "tool_use", "id": "old", "name": "Bash", "input": {"command": "pytest -q"}},
                    {"type": "tool_result", "tool_use_id": "old", "is_error": False}]},
               {"created_at": "2026-11-30T01:00:00+00:00", "role": "assistant", "content": [
                    {"type": "tool_use", "id": "a", "name": "Bash", "input": {"command": "pytest -q"}},
                    {"type": "tool_result", "tool_use_id": "a", "is_error": True}]}],
        "s2": [{"created_at": "2026-11-30T02:00:00+00:00", "role": "assistant", "content": [
                    {"type": "tool_use", "id": "b", "name": "Bash", "input": {"command": "npm run build"}},
                    {"type": "tool_result", "tool_use_id": "b", "is_error": False},
                    {"type": "tool_use", "id": "c", "name": "mcp__x__run", "input": {"command": "ruff ."}},
                    {"type": "tool_result", "tool_use_id": "c", "is_error": False}]}],
    }
    monkeypatch.setattr(s2_session, "_transcript_sync", lambda sid: rows.get(sid, []))
    fake = SimpleNamespace(
        run_id="run_x", contract={"session_id": "s1"},
        brain_checks=lambda: [{"id": "tests", "command": "pytest -q"},
                              {"id": "build", "command": "npm run build"},
                              {"id": "lint", "command": "ruff ."}])
    events = [{"kind": "run_create", "at": "2026-11-30T00:00:00+00:00", "payload": {}},
              {"kind": "owner_transfer", "payload": {"from_session": "s1", "to_session": "s2"}}]
    assert RunEngine._observed_checks(fake, events) == {"tests": "fail", "build": "pass"}
