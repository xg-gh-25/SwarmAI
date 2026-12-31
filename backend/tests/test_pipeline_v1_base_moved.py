"""Main moving does not use up the run's own landing attempts (design 2026-10-26-
pipeline-review-closure-and-visibility §5.2 point 2, step 11).

Before: the third failed LG-1 / LG-4 made the run final_stale (not landed), whether the
run was at fault or main had moved under it three times while the TEST report was fresh.

What is tested:
- lifecycle: a ``base_moved:`` LG-1 failure counts apart (cap 10 → base_kept_moving,
  a Quality BLOCK reason mapped to the cap ``base_moved``); other LG-1 / LG-4 failures
  still make final_stale / land_conflict at 3, not counting the base-moved ones;
- through real runs: main moves while the TEST report is fresh → the detail starts with
  ``base_moved:`` and names the last TEST command, when the run's change is no longer the
  one they ran on (main made a part of it itself); three such moves, then the run lands on the fourth attempt; a run that changed its own
  code after TEST gets no prefix (its report was stale before the sync);
- design 2026-11-01-pipeline-delivery-friction E2, as of 2026-12-31: a move under a change
  that is still the same change (core/task_upstream ``carried``), whatever files main changed
  too, carries the TEST report over, and the run lands without testing again; an edit, or a
  conflict resolved to another change, does not.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from core.run_protocol import lifecycle
from tests.pipeline_v1_rig import SWARM, Rig

pytestmark = pytest.mark.timeout(600)


def _run() -> dict:
    return {"open_attempt": None, "pending_landing": None, "reason": None,
            "base_moved_failures": 0, "attempt_base": {}, "stages": {}, "stage": "deliver"}


def _fail_land(run: dict, number: int, details: dict, causes: dict | None = None) -> None:
    run["open_attempt"] = {"stage": "land", "attempt": number, "details": details,
                           "causes": causes or {}}
    lifecycle._failed_stage(run, {"event_id": f"e{number}"}, set(details))


# what the fold holds for a detail that was moved into a blob (str of the event's value)
BLOB = "{'blob': '" + "0" * 64 + "'}"


def test_a_long_base_moved_detail_counts_apart_by_its_recorded_cause():
    """Bugfix: the base-moved note names every TEST command, so in a real run it passes
    the inline limit and is stored as a blob; the fold read the prefix out of the blob
    reference, found none, and ended the run final_stale at the third move."""
    run = _run()
    for n in range(1, 6):
        _fail_land(run, n, {"LG-1": BLOB, "LG-4": BLOB},
                   {"LG-1": "base_moved", "LG-4": "not_evaluated"})
    assert run["pending_landing"] is None and run["base_moved_failures"] == 5, run


def test_a_long_merge_conflict_detail_ends_land_conflict_by_its_recorded_cause():
    """A conflict left unresolved is the run's own failure: three end land_conflict."""
    run = _run()
    for n in (1, 2, 3):
        _fail_land(run, n, {"LG-1": BLOB, "LG-4": BLOB}, {"LG-4": "conflict_unresolved"})
    assert run["pending_landing"]["reason"] == "land_conflict", run


def test_a_new_merge_conflict_counts_with_main_moves():
    """design 2026-11-01-pipeline-delivery-friction N1: main moving into a conflict with
    the run is not one of the run's three landing failures."""
    run = _run()
    for n in (1, 2, 3, 4):
        _fail_land(run, n, {"LG-1": BLOB, "LG-4": BLOB}, {"LG-4": "merge_conflict"})
    assert run["pending_landing"] is None and run["base_moved_failures"] == 4, run


def test_an_older_event_without_a_cause_is_classified_by_its_inline_prefix():
    run = _run()
    _fail_land(run, 1, {"LG-1": "base_moved: main moved", "LG-4": "not evaluated: x"})
    assert run["base_moved_failures"] == 1 and run["pending_landing"] is None, run


def test_base_moved_failures_count_apart_up_to_their_cap():
    run = _run()
    for n in range(1, lifecycle.BASE_MOVED_CAP):
        _fail_land(run, n, {"LG-1": "base_moved: main moved", "LG-4": "not evaluated: x"})
        assert run["pending_landing"] is None, (n, run)
    _fail_land(run, lifecycle.BASE_MOVED_CAP, {"LG-1": "base_moved: main moved"})
    assert run["pending_landing"]["reason"] == "base_kept_moving"
    assert "base_kept_moving" in lifecycle.QUALITY_BLOCK_REASONS
    assert lifecycle.REASON_CAPS["base_kept_moving"] == "base_moved" in lifecycle.CAPS


def test_own_failures_still_end_at_three_not_counting_base_moves():
    run = _run()
    for n in (1, 2):
        _fail_land(run, n, {"LG-1": "base_moved: main moved"})
    _fail_land(run, 3, {"LG-1": "no TEST report on the final tree"})
    _fail_land(run, 4, {"LG-4": "merge_conflict: x"}, {"LG-4": "conflict_unresolved"})
    assert run["pending_landing"] is None, run
    _fail_land(run, 5, {"LG-1": "no TEST report on the final tree"})
    assert run["pending_landing"]["reason"] == "final_stale"


def _pre_n1_log(*, land_attempts: int):
    """The event log of run_3fe60e51 (2026-11-01, written before N1), in its shape: a
    direct run whose landing failed on its own (LG-4, no cause), on a new merge conflict,
    went back to REVIEW once from DELIVER, then hit a new merge conflict again; its writer
    counted the conflicts as the run's own three, so it recorded cap_exceeded.land_attempt
    and took the not-landed path: the REPORT render, DV-1, then REFLECT."""
    from core.run_protocol import checks, events as ev
    authority, rows = ev.EventAuthority(), []
    at = "2026-11-01T07:07:31+00:00"

    def add(kind, payload, *, stage=None, attempt=None, ordinal=None):
        producer = ev.EVENT_SPECS[kind].producer
        event, _ = ev.make_event(
            writer=authority.writer(producer if isinstance(producer, str) else producer[0]),
            run_id="run_one", kind=kind, at=at, payload=payload, stage=stage,
            attempt=attempt, ordinal=ordinal,
            prev_hash=ev.event_digest(rows[-1]) if rows else None)
        rows.append(event)
        state = lifecycle.fold(rows, authority, allow_pending_transition=True)
        if state.get("expected_transition"):
            add("transition", state["expected_transition"])
        return event

    def attempt(stage, number, results, *, complete=False):
        opened = add("stage_attempt", {"check_ids": sorted(results)}, stage=stage,
                     attempt=number)
        for check_id, (passed, detail, cause) in results.items():
            add("check", {"stage_attempt_event_id": opened["event_id"], "check_id": check_id,
                          "passed": passed, "detail": detail,
                          **({"cause": cause} if cause else {})}, stage=stage, attempt=number)
        if complete:
            add("stage_complete", {"stage_attempt_event_id": opened["event_id"]},
                stage=stage, attempt=number)

    def passing(stage):
        return {c.check_id: (True, "passed", None) for c in checks.stage_checks("direct", stage)}

    def land(number, lg1, lg4):
        attempt("land", number, {"LG-1": lg1, "LG-4": lg4,
                                 "DV-1": (False, "not evaluated", "not_evaluated"),
                                 "LG-3": (False, "not evaluated", "not_evaluated")})

    stale = (False, "swarmai: the test report is for tree 8afac0e55255, the code is now "
                    "0f8221576bf3; test again and report", None)
    conflict = (False, "merge_conflict: swarmai: base sync failed: rebase onto the latest "
                       "integration branch conflicts", "merge_conflict")
    not_evaluated = (False, "not evaluated", "not_evaluated")
    add("run_create", {"run_id": "run_one", "profile": "direct", "decision_cap": 2})
    for stage in ("build", "review", "test"):
        attempt(stage, 1, passing(stage), complete=True)
    attempt("deliver", 1, {cid: (True, "passed", None) for cid in sorted(lifecycle.RF_CHECKS)})
    land(1, (True, "passed", None),
         (False, "swarmai: base sync failed: worktree HEAD is not the run's base", None))
    if land_attempts >= 2:
        land(2, stale, conflict)
    if land_attempts >= 3:
        land(3, (False, "the change at landing is not the reviewed one", "review_reopened"),
             not_evaluated)
        add("review_reopen", {"from": "deliver", "reason": "the change at landing is not "
                              "the one REVIEW saw"}, ordinal=len(rows) + 1)
        for stage in ("review", "test"):
            attempt(stage, 2, passing(stage), complete=True)
    if land_attempts >= 4:
        land(4, stale, conflict)
        add("metric", {"name": "cap_exceeded.land_attempt", "value": 1,
                       "cap": "land_attempt"}, stage="deliver", attempt=1)
    return authority, rows, add, attempt


def test_a_log_written_before_n1_still_folds_to_its_not_landed_outcome():
    """Bugfix: N1 (b005ee2d5) made a new merge conflict count apart, so the fold re-read
    run_3fe60e51's landing failures as two of main's moves and refused the not-landed
    REPORT its writer rendered ("REPORT render is not bound to current land_intent"):
    the run became unreadable and the worktree sweep kept it, with a traceback on every
    daemon start. The log reads by the rule it was written under."""
    authority, rows, add, attempt = _pre_n1_log(land_attempts=4)
    assert lifecycle.fold(rows, authority)["pending_landing"] is None    # today's reading
    add("render", {"document": "REPORT", "blob_sha": "c" * 40}, stage="deliver", attempt=2)
    attempt("deliver", 2, {"DV-1": (True, "passed", None)}, complete=True)
    add("reflect_complete", {}, ordinal=len(rows) + 1)
    state = lifecycle.fold(rows, authority)
    assert (state["status"], state["landing"], state["reason"]) == \
        ("completed", "not_landed", "land_conflict"), state


def test_a_not_landed_report_is_still_refused_where_no_rule_ended_the_landing():
    """The reading is for that history only: before the third own failure under either
    rule, a REPORT render with nothing pending stays refused."""
    authority, rows, add, _attempt = _pre_n1_log(land_attempts=2)
    with pytest.raises(lifecycle.LifecycleError, match="REPORT render is not bound"):
        add("render", {"document": "REPORT", "blob_sha": "c" * 40}, stage="deliver",
            attempt=2)


BIG = "".join(f"value_{i} = {i}\n" for i in range(40))
#: the lines of big.py the run changes; main later makes some of these edits itself
OWN = (1, 6, 11, 16)
LIST = "walks.yaml"
UNION = {".gitattributes": f"{LIST} merge=union\n", LIST: "walks:\n- one\n"}


def _own(*lines: int, text: str = BIG) -> str:
    for n in lines:
        text = text.replace(f"value_{n} = {n}\n", f"value_{n} = {n * 10}\n")
    return text


@pytest.fixture
def rig(tmp_path, monkeypatch):
    r = Rig(tmp_path / "case", monkeypatch, profile="direct",
            extra={"backend/core/big.py": BIG, **UNION})
    r.CHANGE = {**Rig.CHANGE, "backend/core/big.py": _own(*OWN), LIST: UNION[LIST] + "- mine\n"}
    yield r
    if r.run_id:
        assert r.v1("status").get("ok") is True, "the event log no longer folds"
    r.close()


def _main_big(i: int) -> str:
    """big.py as main has it after its i-th move: lines far from the run's own edit, so
    the rebase is clean, but the file is one the run changed."""
    text = BIG
    for j in range(i + 1):
        text = text.replace(f"value_{30 + j} = {30 + j}", f"value_{30 + j} = {300 + j}")
    return text


def _land(r: Rig) -> dict:
    return r.v1("land", "--message", "fix: swap the operands" + SWARM)


def _lg1(out: dict) -> str:
    return str((out.get("failed") or {}).get("LG-1") or "")


def test_main_moving_three_times_then_the_run_lands(rig):
    r = rig
    r.create()
    r.drive(until="deliver")
    r.v1("reflect-prepare", "--artifact", r.artifact("reflect", {"delivered": [], "decisions": [], "corrections": [], "practices": [], "open_work": []}))
    for i in range(3):
        # main makes one more of the run's own edits itself: the rebase is clean, the run's
        # change is a smaller one, so the run tests again
        r.commit_on_main({f"other{i}.py": f"x = {i}\n", "backend/core/big.py": _own(*OWN[:i + 1])})
        out = _land(r)
        assert out.get("ok") is False and _lg1(out).startswith("base_moved:"), out
        assert "python -m pytest backend/tests/test_x.py" in _lg1(out), out
        assert r.state()["status"] == "active" and r.state().get("pending_landing") is None
        assert "report-tests" in json.dumps(r.v1("status")["next"])
        r.v1("report-tests", "--artifact", r.artifact(f"t{i}", r.report()))
    out = _land(r)
    assert out.get("ok") is True or r.state().get("landing") == "landed", out


def test_an_edit_after_test_and_a_moved_main_is_tested_again(rig):
    r = rig
    r.create()
    r.drive(until="deliver")
    r.v1("reflect-prepare", "--artifact", r.artifact("reflect", {"delivered": [], "decisions": [], "corrections": [], "practices": [], "open_work": []}))
    r.edit({"backend/core/other.py": "def other():\n    return 2\n"})   # after TEST
    r.commit_on_main({"elsewhere.py": "y = 1\n"})
    out = _land(r)
    # the landing rebased the run, so the synced tree needs its tests either way: it counts
    # with main's moves (N1), and the edit no review saw does not send the run back
    lg1 = [e["payload"] for e in r.events() if e["kind"] == "check"
           and e["payload"].get("check_id") == "LG-1"][-1]
    assert out.get("ok") is False and "test the synced tree again" in str(lg1["detail"]), out
    assert lg1.get("cause") == "base_moved" and r.state()["stage"] == "deliver", lg1


def test_a_failing_report_before_the_sync_gets_no_prefix(rig):
    """Review fix: a TEST report with a failed command is not fresh evidence."""
    r = rig
    r.create()
    r.drive(until="deliver")
    r.v1("reflect-prepare", "--artifact", r.artifact("reflect", {"delivered": [], "decisions": [], "corrections": [], "practices": [], "open_work": []}))
    r.v1("report-tests", "--artifact", r.artifact("red", r.report("fail")))
    r.commit_on_main({"elsewhere.py": "y = 1\n"})
    out = _land(r)
    assert out.get("ok") is False and _lg1(out) and not _lg1(out).startswith("base_moved"), out


def test_main_moving_three_times_with_long_test_commands_still_lands(rig):
    """The same three moves with a TEST report whose commands make the base-moved note
    longer than an event keeps inline (every real run's): the run still lands."""
    r = rig
    r.create()
    r.drive(until="deliver")
    r.v1("reflect-prepare", "--artifact", r.artifact("reflect", {"delivered": [], "decisions": [], "corrections": [], "practices": [], "open_work": []}))

    def long_report() -> dict:
        report = r.report()
        report["reports"][0]["commands"][0]["command"] = (
            "python -m pytest backend/tests/test_x.py " + " ".join(
                f"backend/tests/test_x.py::test_case_{i}" for i in range(40)))
        return report

    r.v1("report-tests", "--artifact", r.artifact("long0", long_report()))
    for i in range(3):
        r.commit_on_main({f"other{i}.py": f"x = {i}\n", "backend/core/big.py": _own(*OWN[:i + 1])})
        out = _land(r)
        assert out.get("ok") is False and _lg1(out).startswith("base_moved:"), out
        assert len(_lg1(out).encode()) > 1024, len(_lg1(out))
        assert r.state()["status"] == "active" and r.state().get("pending_landing") is None
        r.v1("report-tests", "--artifact", r.artifact(f"long{i + 1}", long_report()))
    out = _land(r)
    assert out.get("ok") is True or r.state().get("landing") == "landed", out


def test_main_moving_by_unrelated_commits_lands_without_testing_again(rig):
    """design 2026-11-01-pipeline-delivery-friction E2: main moves by commits that change
    none of the run's files, the rebase is clean: the TEST report from before the sync
    stands, the run lands on that attempt, and the REPORT says the tests were not run
    again."""
    r = rig
    r.create()
    r.drive(until="deliver")
    r.v1("reflect-prepare", "--artifact", r.artifact("reflect", {"delivered": [], "decisions": [], "corrections": [], "practices": [], "open_work": []}))
    r.commit_on_main({"elsewhere.py": "y = 1\n"})
    out = _land(r)
    assert r.state().get("landing") == "landed", out
    lg1 = [e["payload"] for e in r.events() if e["kind"] == "check"
           and e["payload"].get("check_id") == "LG-1"][-1]
    assert lg1["passed"] and "tests carried over a main move" in str(lg1["detail"]), lg1
    report = (r.engine().run_dir / "REPORT.md").read_text()
    assert "Tests were not run again after main moved" in report
    quality = next(line for line in report.splitlines() if line.startswith("| Quality |"))
    assert quality.startswith("| Quality | WARN |"), quality
    import json
    audit = json.loads((r.engine().run_dir / "run_audit.json").read_text())
    opened = audit["summary"]["quality"]["open"]
    assert "tests not run again after main moved" in opened, audit["summary"]["quality"]
    # one fact, one line: TS-1's "not on the final code" is the carry itself
    assert "test report not on the final code" not in opened, opened
    assert "tests not run again after main moved" in quality and "+1 more" not in quality, quality


EMPTY = {"delivered": [], "decisions": [], "corrections": [], "practices": [], "open_work": []}


def _to_deliver(r: Rig) -> None:
    r.create()
    r.drive(until="deliver")
    r.v1("reflect-prepare", "--artifact", r.artifact("reflect", EMPTY))


def _last_lg1(r: Rig) -> dict:
    return [e["payload"] for e in r.events() if e["kind"] == "check" and e["payload"].get("check_id") == "LG-1"][-1]


@pytest.mark.parametrize("theirs", [
    {"backend/core/big.py": _main_big(0)},                       # other lines of a file of the run
    {"backend/core/big.py": BIG.replace("value_3 = 3\n", "value_3 = 33\n")},          # right beside
    {LIST: UNION[LIST] + "- theirs\n"},                          # both appended: a union merge
], ids=["code", "code beside it", "a list both appended to"])
def test_a_file_main_changed_too_lands_without_testing_again(rig, theirs):
    r = rig
    _to_deliver(r)
    r.commit_on_main(theirs)
    out = _land(r)
    assert r.state().get("landing") == "landed", out
    detail = str(_last_lg1(r)["detail"])
    assert "tests carried over a main move" in detail and "the run's change is the same change" in detail, detail
    # nor does the REPORT say a reviewer missed something: the change is the reviewed one
    assert "landed without review of" not in detail and "no review saw it" not in r.run_report()


@pytest.mark.parametrize("resolved, stands", [
    ("value_1 = 10\nvalue_2 = 2\n", True), ("value_1 = 12\nvalue_2 = 2\n", False),
    ("value_2 = 2\nvalue_1 = 10\n", False)], ids=["the same change", "another change", "the line moved"])
def test_a_resolved_conflict_is_judged_by_what_it_became(rig, resolved, stands):
    r = rig
    _to_deliver(r)
    above = "value_0 = 0\nvalue_00 = 0\n"                         # main adds a line right above the run's
    r.commit_on_main({"backend/core/big.py": BIG.replace("value_0 = 0\n", above)})
    out = _land(r)
    assert out.get("ok") is False and "merge_conflict" in str(out["failed"].get("LG-4")), out
    wt = Path(r.worktree)
    (wt / "backend/core/big.py").write_text(
        _own(*OWN).replace("value_0 = 0\n", above).replace("value_1 = 10\nvalue_2 = 2\n", resolved))
    subprocess.run(["git", "-C", str(wt), "add", "backend/core/big.py"], check=True)
    out = _land(r)
    if stands:
        assert r.state().get("landing") == "landed", out
        return
    lg1 = _last_lg1(r)
    assert not lg1["passed"] and lg1["cause"] == "base_moved" and "test the synced tree again" in str(lg1["detail"])
    r.v1("report-tests", "--artifact", r.artifact("again", r.report()))
    assert _land(r).get("ok") is True and r.state().get("landing") == "landed"
    assert "landed without review of: repo:backend/core/big.py" in str(_last_lg1(r)["detail"]), _last_lg1(r)


def test_a_whitespace_only_edit_after_test_is_another_change(rig):
    r = rig
    _to_deliver(r)
    r.edit({"backend/core/big.py": _own(*OWN).replace("value_1 = 10\n", "value_1 =  10\n")})
    r.commit_on_main({"elsewhere.py": "y = 1\n"})
    out = _land(r)
    assert out.get("ok") is False and r.state().get("landing") is None and not _last_lg1(r)["passed"], out


def test_a_carried_report_needs_the_report_on_the_tree_before_the_sync(rig):
    """A TEST report already stale before the sync is not carried: the run goes back to
    TEST, exactly as before E2."""
    r = rig
    r.create()
    r.drive(until="deliver")
    r.v1("reflect-prepare", "--artifact", r.artifact("reflect", {"delivered": [], "decisions": [], "corrections": [], "practices": [], "open_work": []}))
    r.v1("report-tests", "--artifact", r.artifact("red", r.report("fail")))
    r.commit_on_main({"elsewhere.py": "y = 1\n"})
    out = _land(r)
    assert out.get("ok") is False and r.state().get("landing") is None, out


def test_next_names_main_s_commits_that_touch_the_run_before_deliver(rig):
    """N2: while the run is still in REVIEW / TEST, next says which of the run's files
    main's new commits changed; nothing when main moved elsewhere."""
    r = rig
    r.create()
    r.drive(until="test")
    r.commit_on_main({"elsewhere.py": "y = 1\n"})
    assert "main_overlap" not in r.v1("status")["next"]
    r.commit_on_main({"backend/core/big.py": _main_big(0)})
    step = r.v1("status")["next"]
    assert step["main_overlap"] == {"repo": ["backend/core/big.py"]}, step
    assert "Main moved since the run's base" in step["why"] and step["action"] == "write_artifact"
