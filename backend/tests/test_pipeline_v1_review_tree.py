"""S6-2: review binds the code it saw (design usable-by-anyone §3.3.3, r14).

What is tested, through real runs (``tests/pipeline_v1_rig.py``: CLI + hooks):

- REVIEW's completion records the code trees and patch ids it signed off on;
- (code changed after the review: test_pipeline_v1_two_rounds, _deliver_change)
- reported_test: a finding's fix proven by a passing command of a validation report on
  the current code (report-tests in REVIEW records one); R2 ADEQUATE closes it,
  TEST_INADEQUATE reopens it as invalid_test.
"""
from __future__ import annotations

import pytest

from tests.pipeline_v1_rig import Rig

pytestmark = pytest.mark.timeout(300)


@pytest.fixture
def rig(tmp_path, monkeypatch):
    rigs: list[Rig] = []

    def make(profile: str = "direct", **kwargs) -> Rig:
        r = Rig(tmp_path / f"case{len(rigs)}", monkeypatch, profile=profile, **kwargs)
        rigs.append(r)
        return r
    yield make
    for r in rigs:
        if r.run_id:
            assert r.v1("status").get("ok") is True, "the event log no longer folds"
        r.close()


def _review_completions(r: Rig) -> list[dict]:
    return [e["payload"] for e in r.events()
            if e["kind"] == "stage_complete" and e.get("stage") == "review"]


def test_review_completion_records_the_code_it_signed_off_on(rig):
    r = rig()
    r.create()
    r.drive(until="test")
    (done,) = _review_completions(r)
    assert set(done["code_trees"]) == {"repo"} and set(done["patch_ids"]) == {"repo"}
    assert done["code_trees"]["repo"] == r.engine().check_context().run["code_trees"]["repo"]


# ── reported_test: a finding closed by a test the agent ran and reported ─────────
FINDING = ('{"severity":"HIGH","kind":"behavior","file":"backend/core/mod.py","line":2,'
           '"claim":"operands swapped","fix":"restore order"}')
TEST_CMD = "python -m pytest backend/tests/test_x.py"


def _finding_at_review(r: Rig) -> str:
    r.CHANGE = {"backend/core/mod.py": "def add(a, b):\n    return b + a\n" + "".join(
        f"\n\ndef f{i}():\n    return {i}\n" for i in range(15))}  # >= 50 lines: an expert
    r.create()
    r.drive(until="review")
    started = r.v1("review-start")
    for i, handout in enumerate(started["handouts"]):
        r.spawn_reviewer(handout["prompt"], FINDING if i == 0 else "NO FINDINGS", f"r1-{i}")
    from core.run_protocol import review
    engine = r.engine()
    return review.ReviewOrchestrator(engine.store, engine.run_dir).findings()[0]["canonical_id"]


def _address(r: Rig, finding_id: str, command: str = TEST_CMD) -> dict:
    return r.v1("review-address", "--artifact", r.artifact("address", {"pass": 1, "items": [
        {"finding_id": finding_id, "hunk": "@@ -2 +2 @@ return a + b",
         "proof": {"evidence_type": "reported_test", "command": command,
                   "no_mutation": "fixture: the fix is not mutation-checked here"}}]}))


def _status(r: Rig, finding_id: str) -> str:
    from core.run_protocol import review
    engine = r.engine()
    rows = review.ReviewOrchestrator(engine.store, engine.run_dir).findings()
    return next(row["status"] for row in rows if row["canonical_id"] == finding_id)


def test_reported_test_needs_a_passing_command_on_the_current_code(rig):
    r = rig()
    finding_id = _finding_at_review(r)
    r.edit({"backend/core/mod.py": r.CHANGE["backend/core/mod.py"].replace("b + a", "a + b")})
    out = _address(r, finding_id)                  # the BUILD report is for the old code
    assert out.get("ok") is False and "report-tests" in out.get("error", ""), out
    assert not [e for e in r.events() if e["kind"] == "address"], "no partial pass"
    r.v1("report-tests", "--artifact", r.artifact("fix", r.report()))
    assert _address(r, finding_id, "pytest -k other").get("ok") is False
    out = _address(r, finding_id)
    assert out.get("ok") is True, out
    proof = next(e for e in r.events() if e["kind"] == "proof")["payload"]
    assert proof["evidence_type"] == "reported_test" and proof["command"] == TEST_CMD
    # proven, waiting for R2 to judge the test (below); not closed until ADEQUATE
    # (review-closure invariant 3: waiting never shows it as open)
    assert _status(r, finding_id) == "closed_proven"
    (handout,) = out["handouts"]
    full = __import__("pathlib").Path(handout["path"]).read_text(encoding="utf-8")
    assert TEST_CMD in full and "test_x fails before" in full


@pytest.mark.parametrize("verdict,expected", [("ADEQUATE", "closed_proven"),
                                              ("TEST_INADEQUATE", "invalid_test")])
def test_r2_decides_whether_the_reported_test_shows_the_fix(rig, verdict, expected):
    import json
    r = rig()
    finding_id = _finding_at_review(r)
    r.edit({"backend/core/mod.py": r.CHANGE["backend/core/mod.py"].replace("b + a", "a + b")})
    r.v1("report-tests", "--artifact", r.artifact("fix", r.report()))
    out = _address(r, finding_id)
    status = json.dumps({"finding_id": finding_id, "status": verdict, "note": "n"})
    r.spawn_reviewer(out["handouts"][0]["prompt"], status, "r2-0")
    assert _status(r, finding_id) == expected
