"""A run gets two review rounds, never more (design docs/design/2026-10-31-pipeline-review-
close-and-landing-route.md, note of 2026-12-28).

What is tested, through real runs (``tests/pipeline_v1_rig.py``: CLI + hooks), each driven
to its landing with ``_two_rounds`` checking the handouts and that no visit was reopened:

- findings fixed in R2; a LOW left open; code changed in TEST; an edit after round 2 while
  still in REVIEW; a HIGH open after R2, fixed with a test and left without one; a HIGH the
  R2 itself raised;
- what no reviewer saw and what stayed open is named in the REPORT, the audit and the
  block a Hive's dispatching agent reads, however long the list;
- ``next`` and ``findings`` say the same while the pass is still to come and once it is not;
- a log an older version wrote, with one or two reopened visits, folds as before and ends;
- a first-round answer that could not be read is asked again once, before REVIEW can
  complete, with the parser's reasons; never a third time.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.pipeline_v1_rig import Rig

pytestmark = pytest.mark.timeout(300)

TEST_CMD = "python -m pytest backend/tests/test_x.py"
BIG = "def add(a, b):\n    return b + a\n" + "".join(
    f"\n\ndef f{i}():\n    return {i}\n" for i in range(15))       # >= 50 lines


def _finding(severity: str, line: int, claim: str) -> str:
    return json.dumps({"severity": severity, "kind": "behavior", "file": "backend/core/mod.py",
                       "line": line, "claim": claim, "fix": "fix it"})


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


def _r1(r: Rig, answer: str) -> list[str]:
    """Create, drive to REVIEW, answer the first handout with *answer*."""
    r.CHANGE = {"backend/core/mod.py": BIG}
    r.create()
    r.drive(until="review")
    started = r.v1("review-start")
    for i, handout in enumerate(started["handouts"]):
        r.spawn_reviewer(handout["prompt"], answer if i == 0 else "NO FINDINGS", f"r1-{i}")
    return [row["canonical_id"] for row in _rows(r)]


def _rows(r: Rig) -> list[dict]:
    from core.run_protocol import review
    engine = r.engine()
    return review.ReviewOrchestrator(engine.store, engine.run_dir).findings()


def _fix_and_address(r: Rig, ids: list[str], marker: str) -> dict:
    r.edit({"backend/core/mod.py": BIG.replace("b + a", f"a + b  # {marker}")})
    r.v1("report-tests", "--artifact", r.artifact(f"rep-{marker}", r.report()))
    return r.v1("review-address", "--artifact", r.artifact(f"addr-{marker}", {
        "pass": 1, "items": [{"finding_id": cid, "hunk": "@@ -2 +2 @@ return a + b",
                              "proof": {"evidence_type": "reported_test",
                                        "command": TEST_CMD,
                                        "no_mutation": "fixture: the fix is not mutation-checked here"}} for cid in ids]}))


def _r2(r: Rig, out: dict, statuses: dict[str, str], extra: str = "", tag: str = "r2") -> None:
    lines = [json.dumps({"finding_id": cid, "status": word, "note": "n"})
             for cid, word in statuses.items()]
    for i, handout in enumerate(out["handouts"]):
        r.spawn_reviewer(handout["prompt"], "\n".join(lines + ([extra] if extra else [])),
                         f"{tag}-{i}")


def _findings(r: Rig) -> dict[str, str]:
    out = r.v1("findings")
    return {row["id"]: row["close_with"] for row in out["findings"]}


def test_a_second_pass_before_the_first_r2_answers_is_refused(rig):
    r = rig()
    (low,) = _r1(r, _finding("LOW", 2, "nit"))
    out = _fix_and_address(r, [low], "one")
    assert out.get("ok") is True, out
    again = _fix_and_address(r, [low], "two")
    assert again.get("ok") is False and "has not answered yet" in again["error"], again


BROKEN = ('Two problems.\n{"finding_id":"CF-00000000","status":"RESOLVED","note":"x"}\n'
          + _finding("MEDIUM", 2, "lost in the first answer"))


def test_an_unreadable_answer_is_asked_again_before_review_completes(rig):
    r = rig()
    assert _r1(r, BROKEN) == []                  # nothing of it was recorded
    step = r.v1("status")["next"]
    assert "review-start" in step["command"] and "asks it once more" in step["why"], step
    again = r.v1("review-start")
    (handout,) = again["handouts"]
    text = Path(handout["path"]).read_text(encoding="utf-8")
    assert "COULD NOT BE READ" in text and "status row is only valid in R2" in text
    assert "INCREMENTAL REVIEW" not in text and "backend/core/mod.py" in text
    r.spawn_reviewer(handout["prompt"], _finding("MEDIUM", 2, "lost in the first answer"),
                     "r1-again")
    assert [row["severity"] for row in _rows(r)] == ["MEDIUM"]


def test_an_answer_unreadable_twice_is_not_asked_a_third_time(rig):
    r = rig()
    _r1(r, BROKEN)
    again = r.v1("review-start")
    r.spawn_reviewer(again["handouts"][0]["prompt"], BROKEN, "r1-again")
    step = r.v1("status")["next"]
    assert "stage-complete" in step["command"], step
    third = r.v1("review-start")
    assert not third.get("handouts"), third


# ── two rounds, then the run ends whatever is open or changes ─────────────────────
def _two_rounds(r: Rig) -> None:
    """At most one first review and one R2 per expert, and no reopened visit."""
    seen: dict[tuple, int] = {}
    for e in r.events():
        assert e["kind"] != "review_reopen", "a review visit was reopened"
        if e["kind"] == "handout" and e.get("stage") == "review" \
                and not e["payload"].get("reask_of") and not e["payload"].get("redispatch_of"):
            key = (e["payload"]["expert_id"], e["round"])
            seen[key] = seen.get(key, 0) + 1
    assert seen and max(seen.values()) == 1 and {n for _e, n in seen} <= {1, 2}, seen


def _landed(r: Rig) -> dict:
    """Drive the run to its end; it landed in two rounds. Returns its audit's details."""
    state = r.drive()
    assert state["status"] == "completed" and state["landing"] == "landed", state
    _two_rounds(r)
    return json.loads((r.engine().run_dir / "run_audit.json").read_text())


def _after_r2(r: Rig, r1: str, verdict: str, extra: str = "") -> str:
    """R1 raises *r1*, the pass fixes it, R2 answers *verdict* (and *extra*)."""
    (cid,) = _r1(r, r1)
    out = _fix_and_address(r, [cid], "one")
    assert out.get("ok") is True, out
    _r2(r, out, {cid: verdict}, extra)
    return cid


def test_findings_fixed_in_r2_land_in_two_rounds(rig):
    r = rig()
    (low,) = _r1(r, _finding("LOW", 2, "nit"))
    # next and findings agree: the pass is still to come
    step = r.v1("status")["next"]
    assert "review-address" in step["command"], step
    assert step["findings"][0]["close_with"].startswith("fix it"), step
    out = _fix_and_address(r, [low], "one")
    _r2(r, out, {low: "ADEQUATE"})
    assert "stage-complete" in r.v1("status")["next"]["command"]
    audit = _landed(r)
    assert audit["details"]["open_findings"] == [], audit["details"]["open_findings"]
    assert "no review saw it" not in r.run_report()


def test_a_small_finding_left_open_is_listed_or_fixed_with_a_test(rig):
    """After round two, before the final checks: one that affects use is fixed and its test
    closes it, no third round; the other is left as it is and the REPORT lists it."""
    r = rig()
    low = _after_r2(r, _finding("LOW", 2, "the order is surprising"), "TEST_INADEQUATE",
                    _finding("MEDIUM", 30, "a new default"))
    step = r.v1("status")["next"]
    assert "stage-complete" in step["command"] and "in one pass before TEST's final checks" in step["why"], step
    lines = _findings(r)
    assert len(lines) == 2 and all("When it affects use, fix it" in t and "review-proof" in t for t in lines.values()), lines
    late = _late_proof(r, low, "unchanged")                       # nothing was fixed yet
    assert late.get("ok") is False and "change them first" in late["error"], late
    refused = _fix_and_address(r, [low], "two")
    assert refused.get("ok") is False and "no fixing pass is left" in refused["error"], refused
    assert r.v1("stage-complete").get("ok") is True
    step = r.v1("status")["next"]
    assert step["stage"] == "test" and {row["id"] for row in step["findings"]} == set(lines), step
    assert "first fix, in one pass, the findings still open that affect use" in step["why"], step
    r.edit({"backend/core/mod.py": BIG.replace("b + a", "a + b  # fixed for good")})
    assert _late_proof(r, low, "low").get("ok") is True
    assert _findings(r)[low] == "" and not r.v1("review-start").get("handouts")
    audit = _landed(r)
    assert [row["severity"] for row in audit["details"]["open_findings"]] == ["MEDIUM"]
    assert [row["id"] for row in audit["details"]["closed_after_rounds"]] == [low]
    report = r.run_report()
    section = report.split("## Findings left open", 1)[1].split("\n## ", 1)[0]
    assert "a new default" in section and "the order is surprising" not in section
    assert "Changed after the last review round" in report


def test_code_changed_in_test_lands_named_without_another_review(rig):
    r = rig()
    _after_r2(r, _finding("LOW", 2, "nit"), "ADEQUATE")
    assert r.v1("stage-complete").get("ok") is True
    r.edit({"backend/core/mod.py": BIG.replace("b + a", "a + b  # one").replace(
        "    return 7\n", "    return 7  # for a failing check\n")})
    out = r.report_and_complete()
    assert out.get("ok") is True and r.state()["stage"] == "deliver", out
    assert not r.v1("review-start").get("handouts")
    audit = _landed(r)
    (row,) = audit["details"]["changed_after_review"]["rows"]
    line = BIG.splitlines().index("    return 7") + 1
    assert row == {"repo": "repo", "path": "backend/core/mod.py", "doc": False,
                   "lines": [str(line)], "added": 1, "deleted": 1, "dropped": 0}, row
    assert "landed a difference no review saw" in audit["summary"]["quality"]["open"]
    assert f"backend/core/mod.py lines {line} (+1 -1)" in r.run_report().replace("\\", "")
    # what a Hive's dispatching agent is given: the same rows, from the run's end block
    from core import pipeline_stage_events as pse
    block = pse.summary_block(r.run_id, {"status": "completed", "landing": "landed",
                                         "profile": "direct",
                                         "run_dir": str(r.engine().run_dir)}, "now")
    assert block["unreviewed"] == [{k: v for k, v in row.items() if k != "doc"}], block
    assert block["openFindings"] == []


def test_an_edit_in_review_after_r2_needs_no_restore_and_is_named(rig):
    """The fix of a failing check or an open HIGH may be made before REVIEW completes too:
    the completion records the code the last round saw, so the landing still names it."""
    r = rig()
    _after_r2(r, _finding("LOW", 2, "nit"), "ADEQUATE")
    reviewed = [e for e in r.events() if e["kind"] == "handout"][-1]["payload"]["code_trees"]
    r.edit({"backend/core/mod.py": BIG.replace("b + a", "a + b  # later")})
    assert "stage-complete" in r.v1("status")["next"]["command"]
    assert r.v1("stage-complete").get("ok") is True
    done = [e for e in r.events() if e["kind"] == "stage_complete" and e["stage"] == "review"]
    assert done[-1]["payload"]["code_trees"] == reviewed
    audit = _landed(r)
    assert [row["path"] for row in audit["details"]["changed_after_review"]["rows"]] == [
        "backend/core/mod.py"]


def _late_proof(r: Rig, cid: str, tag: str) -> dict:
    r.v1("report-tests", "--artifact", r.artifact(f"rep-{tag}", r.report()))
    return r.v1("review-proof", "--artifact", r.artifact(f"proof-{tag}", {
        "pass": 1, "proofs": [{"finding_id": cid, "evidence_type": "reported_test",
                               "command": TEST_CMD, "no_mutation": "fixture: not checked"}]}))


@pytest.mark.parametrize("stage", ["review", "test"])
def test_a_high_open_after_r2_is_closed_by_its_test_alone(rig, stage):
    r = rig()
    high = _after_r2(r, _finding("HIGH", 2, "operands swapped"), "TEST_INADEQUATE")
    assert "review-proof" in _findings(r)[high], _findings(r)
    assert "stage-complete" in r.v1("status")["next"]["command"]
    again = _fix_and_address(r, [high], "two")
    assert again.get("ok") is False and "no fixing pass is left" in again["error"], again
    if stage == "test":
        assert r.v1("stage-complete").get("ok") is True
        step = r.v1("status")["next"]
        assert [row["id"] for row in step["findings"]] == [high], step
        assert "HIGH still open" in step["why"], step
    r.edit({"backend/core/mod.py": BIG.replace("b + a", "a + b  # fixed for good")})
    out = _late_proof(r, high, "late")
    assert out.get("ok") is True, out
    assert _findings(r)[high] == "", _findings(r)
    audit = _landed(r)
    assert audit["details"]["open_findings"] == [] and not audit["details"]["unclosed_high"]
    assert [row["id"] for row in audit["details"]["closed_after_rounds"]] == [high]
    assert "no expert judged the test" in r.run_report()
    assert audit["summary"]["quality"]["verdict"] == "WARN"
    assert "1 finding(s) closed by a test no expert judged" in audit["summary"]["quality"]["open"]
    from core import pipeline_stage_events as pse
    block = pse.summary_block(r.run_id, {"status": "completed", "profile": "direct",
                                         "run_dir": str(r.engine().run_dir)}, "now")
    assert [f["severity"] for f in block["closedUnjudged"]] == ["HIGH"] and not block["openFindings"]


def test_a_high_open_after_r2_without_a_test_lands_named(rig):
    r = rig()
    # raised by the R2 itself: no round is left for it either
    _after_r2(r, _finding("LOW", 40, "nit"), "ADEQUATE", _finding("HIGH", 2, "kills the caller"))
    audit = _landed(r)
    (row,) = audit["details"]["open_findings"]
    assert row["severity"] == "HIGH" and row["claim"] == "kills the caller", row
    assert "1 HIGH finding open" in audit["summary"]["quality"]["open"]
    assert "HIGH · behavior" in r.run_report()
    from core import pipeline_stage_events as pse
    block = pse.summary_block(r.run_id, {"status": "completed", "profile": "direct",
                                         "run_dir": str(r.engine().run_dir)}, "now")
    assert [(f["severity"], f["claim"]) for f in block["openFindings"]] == [
        ("HIGH", "kills the caller")], block


def test_a_high_is_not_proven_around_a_round_still_to_come(rig):
    """The test-only way opens after the rounds: before them R2 judges the test."""
    r = rig()
    (high,) = _r1(r, _finding("HIGH", 2, "operands swapped"))
    out = _late_proof(r, high, "early")
    assert out.get("ok") is False and "a review round is still to come" in out["error"], out


def test_the_evidence_r2_rejected_does_not_close_a_high(rig):
    """Nothing changed since the last round: the same tree is the same evidence."""
    r = rig()
    high = _after_r2(r, _finding("HIGH", 2, "operands swapped"), "TEST_INADEQUATE")
    out = _late_proof(r, high, "same")
    assert out.get("ok") is False and "still what the last review round saw" in out["error"], out
    # a document changes the tree, not the evidence; nor does main moving under the run
    r.edit({"README.md": "a note\n"})
    out = _late_proof(r, high, "document")
    assert out.get("ok") is False and "still what the last review round saw" in out["error"], out
    assert _findings(r)[high], "still open"


def test_completing_review_does_not_skip_round_two_for_a_high(rig):
    """A HIGH the fixing pass never took up stays open: its test alone does not close it."""
    r = rig()
    (high,) = _r1(r, _finding("HIGH", 2, "operands swapped"))
    assert r.v1("stage-complete").get("ok") is True
    r.edit({"backend/core/mod.py": BIG.replace("b + a", "a + b")})
    out = _late_proof(r, high, "skipped")
    assert out.get("ok") is False and "R2 never judged" in out["error"], out
    step = r.v1("status")["next"]
    assert "R2 never judged" in step["findings"][0]["close_with"], step
    audit = _landed(r)
    assert audit["details"]["unclosed_high"] == [high]


@pytest.mark.parametrize("stage", ["review", "test"])
def test_a_high_r2_refuted_is_closed_without_code_wherever_the_run_is(rig, stage):
    r = rig()
    policy = json.dumps({"severity": "HIGH", "kind": "security_policy", "line": 2,
                         "file": "backend/core/mod.py", "claim": "no check", "fix": "add it"})
    (high,) = _r1(r, policy)
    out = r.v1("review-address", "--artifact", r.artifact("addr", {"pass": 1, "items": [
        {"finding_id": high, "hunk": "none: backend/core/mod.py:1 checks it"}]}))
    assert out.get("ok") is True, out
    _r2(r, out, {high: "REFUTED"})
    why = r.v1("status")["next"]["why"]
    assert high in why and "review-proof first" in why, why
    if stage == "test":
        assert r.v1("stage-complete").get("ok") is True
        assert r.v1("status")["next"]["findings"][0]["close_with"].startswith("review-proof refuted")
    closed = r.v1("review-proof", "--artifact", r.artifact("refute", {"pass": 1, "proofs": [
        {"finding_id": high, "evidence_type": "refuted", "refs": ["backend/core/mod.py:1"]}]}))
    assert closed.get("ok") is True, closed
    assert _landed(r)["details"]["open_findings"] == []


def test_a_gate0_high_stays_a_persons_to_accept():
    """The framing's findings are about the requirements: no test of the code closes one."""
    from core.run_protocol import findings as fd, review
    row = {"canonical_id": "CF-1", "expert": fd.GATE0_EXPERT, "severity": "HIGH",
           "kind": "behavior", "status": "open", "r2_status": None, "answer_event_id": "a"}
    assert review.late_proof_refusal([], row) == review.GATE0_CLOSES
    event = {"event_id": "p", "producer": "cli", "payload": {
        "evidence_type": "reported_test", "result": "proven", "code_tree": "a" * 40,
        "after_rounds": True}}
    with pytest.raises(fd.FindingError, match="after the review rounds"):
        fd._proof(dict(row), event, {})


def test_a_run_no_review_saw_says_so(rig):
    r = rig()
    r.create()
    r.edit(Rig.CHANGE)
    for _ in range(3):
        r.v1("stage-complete")                       # no report: BUILD ends the run
    state = r.drive()
    assert state["landing"] == "not_landed", state
    audit = json.loads((r.engine().run_dir / "run_audit.json").read_text())
    assert "no review round of this run saw its code" in \
        audit["details"]["changed_after_review"]["reason"]
    assert "Not reviewed: no review round" in r.run_report()


def test_a_repo_no_review_saw_is_never_documents_only(rig):
    """A repo whose tree no review recorded is wholly unreviewed, whatever else changed."""
    r = rig()
    r.create()
    r.drive(until="test")
    engine = r.engine()
    repos = engine.effective_repos()
    _repos, trees, bases, _existing, _changed = engine._current_code(["repo"])
    events = [{"kind": "stage_complete", "stage": "review",
               "payload": {"code_trees": {"other": "f" * 40}, "patch_ids": {}}}]
    facts = engine._review_facts(events, repos, trees, bases)
    assert facts["unreviewed"] == {"repo": ["backend/core/mod.py"]}, facts


def test_a_reviewed_hunk_the_landing_lost_is_said(tmp_path):
    from core.run_protocol import unreviewed
    from tests.pipeline_v1_rig import _git, write
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    lines = "".join(f"line {i}\n" for i in range(40))
    write(repo, {"a.py": lines})
    _git(repo, "add", "-A"); _git(repo, "commit", "-qm", "base")
    base1 = _git(repo, "rev-parse", "HEAD")

    def tree(text: str) -> str:
        write(repo, {"a.py": text})
        _git(repo, "add", "-A")
        return _git(repo, "write-tree")
    reviewed = tree(lines.replace("line 3\n", "line 3 run\n").replace("line 9\n", "line 9 run\n"))
    _git(repo, "reset", "-q", "--hard", base1)
    moved = lines.replace("line 35\n", "line 35 main\n")
    tree(moved); _git(repo, "commit", "-qm", "main")
    base2 = _git(repo, "rev-parse", "HEAD")
    lost = tree(moved.replace("line 3\n", "line 3 run\n"))
    (row,) = unreviewed.changed_rows(str(repo), base1, reviewed, base2, lost, ["a.py"])
    assert (row["lines"], row["added"], row["dropped"]) == ([], 0, 1), row
    assert "1 reviewed hunk(s) replaced or gone" in unreviewed.shown({"repo": "r", **row})
    same = {"repo": "r", "path": "a.py", "lines": [], "added": 0, "deleted": 0, "dropped": 0}
    assert "no line of the run's own change differs" in unreviewed.shown(same)


def test_a_late_proof_is_only_for_an_open_finding_a_test_closes(rig):
    r = rig()
    design = json.dumps({"severity": "HIGH", "kind": "design", "file": "backend/core/mod.py",
                         "line": 30, "claim": "wrong owner", "fix": "move it"})
    low = _after_r2(r, _finding("LOW", 2, "nit"), "TEST_INADEQUATE", design)
    (high,) = [cid for cid in _findings(r) if cid != low]
    assert "a person accepts it" in _findings(r)[high], _findings(r)
    out = _late_proof(r, high, "design")
    assert out.get("ok") is False and "no test closes it (it is a design finding)" in out["error"], out
    # the log refuses it too, whatever wrote it
    from core.run_protocol import review
    from core.run_protocol.findings import FindingError
    engine = r.engine()
    report = [e for e in r.events() if e["kind"] == "validation_report"][-1]
    with pytest.raises(FindingError, match="is closed by"):
        review.ReviewOrchestrator(engine.store, engine.run_dir).record_cli_proofs(
            {"pass": 1, "proofs": [{
                "finding_id": high, "evidence_type": "reported_test", "result": "proven",
                "after_rounds": True, "code_tree": report["payload"]["code_tree"],
                "repo": "repo", "command": TEST_CMD, "report_event_id": report["event_id"],
                "n_tests_changed": 1}]}, at="2026-12-28T00:00:00+00:00", attempt=99)


def test_an_r2_asked_again_for_a_wrong_word_reviews_no_new_code(rig):
    r = rig()
    low = _after_r2(r, _finding("LOW", 2, "nit"), "RESOLVED")     # not a word for a test
    r.edit({"backend/core/mod.py": BIG.replace("b + a", "a + b  # meanwhile")})
    assert "R2 is out" in r.v1("stage-complete")["next"]["why"] or \
        "re-dispatch" in r.v1("status")["next"]["why"]
    out = r.v1("review-address", "--artifact", r.artifact("again", {"pass": 1, "items": []}))
    assert out.get("ok") is True and out["handouts"], out
    _r2(r, out, {low: "ADEQUATE"}, tag="r2-again")
    audit = _landed(r)
    assert [row["path"] for row in audit["details"]["changed_after_review"]["rows"]] == [
        "backend/core/mod.py"]


def test_an_edit_while_a_round_is_to_come_goes_through_the_pass(rig):
    r = rig()
    _r1(r, _finding("LOW", 2, "nit"))
    r.edit({"backend/core/mod.py": BIG.replace("b + a", "a + b  # not addressed")})
    out = r.v1("stage-complete")
    assert out.get("ok") is False and "RV-4" in str(out.get("checks")), out
    assert "review-address" in out["next"]["command"], out["next"]
    assert r.v1("review-start").get("ok") is False


def test_every_changed_file_is_named_however_long_the_list(rig):
    """LG-1's detail names what fits an event line; the landing's own list has them all."""
    r = rig()
    r.create()
    r.drive(until="test")
    names = [f"backend/core/a_rather_long_module_name_number_{i:03}.py" for i in range(60)]
    r.edit({name: "x = 1\n" for name in names})
    audit = _landed(r)
    assert [row["path"] for row in audit["details"]["changed_after_review"]["rows"]] == names
    assert "landed a difference no review saw" in audit["summary"]["quality"]["open"]
    lg1 = [e["payload"] for e in r.events() if e["kind"] == "check"
           and e["payload"].get("check_id") == "LG-1"][-1]
    assert isinstance(lg1["detail"], str) and "more file(s)" in lg1["detail"], lg1
    assert all(name in r.run_report().replace("\\", "") for name in names)


# ── a log an older version wrote ──────────────────────────────────────────────────
def _reopen(r: Rig, **payload) -> None:
    """What an engine before 2026-12-28 appended when the code changed after REVIEW."""
    from core.run_protocol.store import NEXT
    engine = r.engine()
    engine.store.append_new(writer=engine.authority.writer("cli"), kind="review_reopen",
                            at="2026-12-27T00:00:00+00:00", ordinal=NEXT,
                            payload={"reason": "the code changed in TEST", **payload})
    engine._settle()
    engine.write_projection()


def _no_new_round(r: Rig, before: int) -> None:
    now = [e for e in r.events() if e["kind"] == "handout" and e.get("stage") == "review"]
    assert len(now) == before, "a reopened visit got a new review round"


def test_an_old_log_with_two_visits_ends_without_a_new_round(rig):
    r = rig()
    low = _after_r2(r, _finding("LOW", 2, "nit"), "TEST_INADEQUATE")
    assert r.v1("stage-complete").get("ok") is True
    handouts = len([e for e in r.events() if e["kind"] == "handout"])
    for i in range(2):                               # two visits, neither reviewed yet
        r.edit({"backend/core/mod.py": BIG.replace("b + a", f"a + b  # visit {i}")})
        _reopen(r)
        state = r.state()
        assert (state["stage"], state["review_reopens"]) == ("review", i + 1), state
        step = r.v1("status")["next"]
        assert "stage-complete" in step["command"], step
        started = r.v1("review-start")
        assert started.get("ok") is True and not started["handouts"], started
        assert _findings(r)[low].startswith("left open"), _findings(r)
        assert r.v1("stage-complete").get("ok") is True
    state = r.drive()
    assert state["landing"] == "landed", state
    _no_new_round(r, handouts)
    audit = json.loads((r.engine().run_dir / "run_audit.json").read_text())
    assert [row["path"] for row in audit["details"]["changed_after_review"]["rows"]] == [
        "backend/core/mod.py"]


def test_a_visit_already_handed_out_by_an_older_version_is_finished_then_over(rig):
    """The new version starts while the reopened visit's review is out: its answer is
    taken, its finding gets no fixing pass, and the run lands."""
    r = rig()
    r.create()
    r.drive(until="test")
    r.edit({"backend/core/mod.py": BIG})
    _reopen(r)
    engine = r.engine()
    context = engine.check_context()
    from core.run_protocol import review
    handout = engine._review_orchestrator().handout(
        expert_id="correctness", stage="review", round=1, attempt=2, at="2026-12-27T00:00:01+00:00",
        expert_instructions=review.expert_prompt("correctness"), review_input="INCREMENTAL REVIEW",
        code_trees=context.run["code_trees"], bases=context.run["run_bases"],
        incremental_from=context.run["last_reviewed_trees"])
    step = r.v1("status")["next"]
    assert step["action"] == "wait", step
    r.spawn_reviewer(handout["prompt"], _finding("LOW", 2, "regressed"), "old-inc")
    before = len([e for e in r.events() if e["kind"] == "handout"])
    (low,) = [row["canonical_id"] for row in _rows(r)]
    assert _findings(r)[low].startswith("left open"), _findings(r)
    assert "stage-complete" in r.v1("status")["next"]["command"]
    state = r.drive()
    assert state["landing"] == "landed", state
    _no_new_round(r, before)
    assert "no review saw it" not in r.run_report()      # that visit's review saw the change


def test_an_unreadable_answer_of_an_old_visit_is_still_asked_again_once(rig):
    r = rig()
    r.create()
    r.drive(until="test")
    r.edit({"backend/core/mod.py": BIG})
    _reopen(r)
    engine = r.engine()
    context = engine.check_context()
    from core.run_protocol import review
    handout = engine._review_orchestrator().handout(
        expert_id="correctness", stage="review", round=1, attempt=2, at="2026-12-27T00:00:01+00:00",
        expert_instructions=review.expert_prompt("correctness"), review_input="INCREMENTAL REVIEW",
        code_trees=context.run["code_trees"], bases=context.run["run_bases"])
    r.spawn_reviewer(handout["prompt"], BROKEN, "old-inc")
    again = r.v1("review-start")
    assert len(again["handouts"]) == 1, again
    r.spawn_reviewer(again["handouts"][0]["prompt"], "NO FINDINGS", "old-inc-again")
    assert r.drive()["landing"] == "landed"
