"""A PLAN the schema refuses, and where the run goes.

A run once had its PLAN refused three times by DS-6 (then a failure-word list on the
flow, removed in cleanup 2026-12-16 D4-18). The third refusal ended the run not
landed without BUILD, REVIEW and TEST, and the change could not land. These tests
hold:

- a third refused PLAN degrades PLAN and opens BUILD, so the change still goes through
  REVIEW and TEST before landing (the audit says the PLAN was refused);
- a log written before that rule (no ``on_exhausted`` on the attempt) still folds to
  not_landed(checks_exhausted), and no other stage may carry the rule;
- LG-1 says when no REVIEW of the run completed at all.
"""
from __future__ import annotations

import copy
import json
from types import SimpleNamespace

import pytest

from core.run_protocol import checks, lifecycle as lc
from tests.test_run_protocol_lifecycle import Stream
from tests.pipeline_v1_e2e_common import _main, rig  # noqa: F401  (rig is a fixture)

pytestmark = pytest.mark.timeout(300)

# ── the fold: a third refused PLAN ─────────────────────────────────────────

def _plan_attempt(stream: Stream, *, rule: bool) -> None:
    """One PLAN attempt whose DS-6 fails, as documents.complete_stage records it
    (*rule*: with ``on_exhausted``, as the engine writes it since the rule)."""
    roster = stream.roster("plan")
    number = stream.projection()["stage_attempts"].get("plan", 0) + 1
    payload = {"check_ids": roster, **({"on_exhausted": "continue"} if rule else {})}
    opened = stream.add("stage_attempt", payload, stage="plan", attempt=number,
                        transition=False)
    for check_id in roster:
        stream.add("check", {"stage_attempt_event_id": opened["event_id"],
                             "check_id": check_id, "passed": check_id != "DS-6",
                             "detail": "deterministic result"})


def test_a_third_refused_plan_opens_build_and_sets_no_not_landed_outcome():
    stream = Stream("bugfix")
    stream.to_stage("plan")
    for _ in range(2):
        _plan_attempt(stream, rule=True)
    assert stream.projection()["stage"] == "plan"
    _plan_attempt(stream, rule=True)
    run = stream.projection()
    assert run["status"] == "active" and run["stage"] == "build", run
    assert run["stages"]["plan"] == "degraded" and run["stages"]["build"] == "open"
    assert run["pending_landing"] is None and run["reason"] is None
    # BUILD, REVIEW and TEST follow as in any run
    for stage in ("build", "review", "test"):
        assert stream.projection()["stage"] == stage
        stream.complete_stage()
    assert stream.projection()["stage"] == "deliver"
    assert stream.projection()["pending_landing"] is None


def test_a_log_written_before_the_rule_still_ends_not_landed():
    stream = Stream("bugfix")
    stream.to_stage("plan")
    for _ in range(3):
        _plan_attempt(stream, rule=False)
    run = stream.projection()
    assert run["stage"] == "deliver" and run["stages"]["plan"] == "degraded"
    assert run["pending_landing"]["reason"] == "checks_exhausted"
    assert run["stages"]["review"] == "pending" and run["stages"]["test"] == "pending"


def test_no_other_stage_may_carry_the_rule():
    stream = Stream("bugfix")
    stream.add("stage_attempt", {"check_ids": stream.roster("evaluate"),
                                 "on_exhausted": "continue"},
               stage="evaluate", attempt=1, transition=False)
    with pytest.raises(lc.LifecycleError, match="on_exhausted"):
        stream.projection()


# ── LG-1: a change no REVIEW saw ───────────────────────────────────────────

def test_lg1_says_no_review_completed_when_none_did():
    context = SimpleNamespace(run={"patch_ids": {"repo": "p1"}, "reviewed_patches": []})
    problems = checks._unreviewed_landing(context, ["repo"])
    assert problems == [checks.NEVER_REVIEWED + ": no REVIEW of this run completed; "
                        "it cannot land"]
    assert "changed after REVIEW" not in problems[0]
    context = SimpleNamespace(run={"patch_ids": {"repo": "p2"},
                                   "reviewed_patches": [{"repo": "p1"}]})
    assert "changed after REVIEW" in checks._unreviewed_landing(context, ["repo"])[0]


# ── end to end: the run lands only through REVIEW and TEST ─────────────────

def test_a_run_whose_plan_keeps_failing_lands_only_through_review_and_test(rig):
    from core.run_protocol.audit import PLAN_REFUSED
    from tests.pipeline_v1_rig import _git
    r = rig("bugfix")
    for key, value in (("user.name", "Swarm"), ("user.email", "swarm@swarmai.dev")):
        _git(r.repo, "config", key, value)      # the landing commits; a bare host has none
    r.create()
    base = _main(r)
    r.drive(until="plan")
    r.edit(r.CHANGE)
    refused = copy.deepcopy(r.documents()["plan"])
    refused["design"]["states"] = []             # DS-6 refuses an empty states list
    outs = [r.v1("stage-complete", "--artifact", r.artifact(f"design-{i}", refused))
            for i in range(3)]
    assert all(out.get("ok") is False and "DS-6" in out["error"] for out in outs), outs
    assert "goes on to BUILD" in outs[-1].get("note", ""), outs[-1]
    assert outs[-1]["next"]["stage"] == "build", outs[-1]["next"]
    state = r.drive()
    assert state["status"] == "completed" and state["landing"] == "landed", state
    assert state["stages"]["plan"] == "degraded"
    for stage in ("build", "review", "test", "deliver"):
        assert state["stages"][stage] == "completed", state["stages"]
    kinds = [(e["kind"], e.get("stage")) for e in r.events()]
    assert kinds.index(("stage_complete", "review")) < kinds.index(("stage_complete", "test")) \
        < next(i for i, k in enumerate(kinds) if k[0] == "land")
    assert _main(r) != base
    # the engine writes the rule on PLAN's attempts only
    rules = {(e.get("stage"), e["payload"].get("on_exhausted")) for e in r.events()
             if e["kind"] == "stage_attempt"}
    assert ("plan", "continue") in rules and ("plan", None) not in rules, rules
    assert all(rule is None for stage, rule in rules if stage != "plan"), rules
    audit = json.loads((r.engine().run_dir / "run_audit.json").read_text())
    assert PLAN_REFUSED in audit["summary"]["quality"]["open"], audit["summary"]
    assert audit["summary"]["quality"]["verdict"] == "WARN"
