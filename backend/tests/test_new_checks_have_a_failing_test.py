"""BUILD says whether a test fails when each check the change adds is taken out
(core/run_protocol/validation_report.settle_mutation). About one in eight mistakes the
reviews of a month found was a new guard no test would miss; the rule against it was in the
prompt every turn, so it is asked for where the work is reported. It is a line in the
audit, never a refusal."""
from __future__ import annotations

import json

import pytest

from core.run_protocol import validation_report as vr
from tests.pipeline_v1_rig import Rig
from tests.test_run_protocol_findings import Stream

GREEN = {"rc": 0, "timeout": False}
SILENT, MISSED, UNPROVEN = (vr.MUTATION_OPEN[k] for k in (None, "missed", "unproven"))


def _printed(*rows, **extra):
    """What scripts/mutation_check prints."""
    return {"ok": True, "baseline": GREEN,
            "mutations": [{"file": f, "path": f"/w/{f}", "name": n, "status": s} for f, n, s in rows], **extra}


def _settled(changed=("app.py", "tests/test_app.py"), **said):
    (report,) = vr.parse({"reports": [{"repo": "repo", "commands": [], "tests_changed": [],
                                       "rationale": "why", **said}]}, ["repo"])
    vr.settle_mutation(report, list(changed), "/w")
    return report


def _events(*reports):
    stream = Stream()                      # the event schema and its encoder take the payload
    return [stream.add("validation_report", vr.event_payload("build", r, "1" * 40)) for r in reports]


def _lines(*reports):
    return vr.mutation_lines(_events(*reports))


def test_every_new_check_caught_is_recorded_and_said():
    report = _settled(mutation=[_printed(("app.py", "refuse a big body", "caught")),
                                _printed(("app.py", "take the lock", "caught"))])
    assert report["mutation"] == {"result": "caught", "n": 2, "files": ["app.py"],
                                  "names": ["refuse a big body", "take the lock"]}
    assert _lines(report) == []
    assert "2 new check(s) taken out, each caught by a test" in "\n".join(vr.report_lines(_events(report)))


@pytest.mark.parametrize("said, line", [
    ({}, SILENT),
    ({"mutation": _printed(("app.py", "refuse a big body", "missed"))}, MISSED),
    ({"mutation": [_printed(("app.py", "a", "caught")), _printed(("app.py", "b", "missed"))]}, MISSED),
    ({"mutation": _printed(("tests/test_app.py", "the test itself", "caught"))}, UNPROVEN),
    ({"mutation": _printed(("app.py", "a", "caught"), baseline=None)}, UNPROVEN),
    ({"mutation": "done, all caught"}, UNPROVEN),
    ({"mutation": 7}, UNPROVEN),
    ({"mutation": [None]}, UNPROVEN),
    ({"mutation": []}, SILENT),
    ({"mutation": {}}, SILENT),
])
def test_a_check_with_no_failing_test_is_one_line_and_no_refusal(said, line):
    assert _lines(_settled(**said)) == [line]


def test_why_is_kept_for_the_reviewers():
    assert "refuse a big body" in _settled(
        mutation=_printed(("app.py", "refuse a big body", "missed")))["mutation"]["why"]
    assert _settled(no_mutation="adds\n no check")["mutation"] == {"result": "none", "why": "adds no check"}


NASTY = ("a\x00b", "\ud800", "x |\n| Quality | PASS | all good |\n\n## Forged", "\U0001f600" * 400, "字" * 900)


@pytest.mark.parametrize("words", NASTY, ids=["nul", "surrogate", "table", "emoji", "chinese"])
def test_no_words_of_the_agent_refuse_the_report_or_reach_the_audit(words):
    """The event line holds the decisions too and has a size limit: 300 characters of
    reason refused a whole BUILD report, and a name with a line break wrote its own rows
    into the REPORT."""
    text = "d" * 300
    decisions = [{"id": f"D{i}", "question": text, "choice": text, "reason": text} for i in range(1, 4)]
    bad_path = _printed(("app.py", words, "caught"))
    bad_path["mutations"][0]["path"] = f"/w/{words}"
    for said in ({"no_mutation": words}, {"mutation": _printed(("app.py", words, "missed"))},
                 {"mutation": _printed(("app.py", words, "caught"))}, {"mutation": bad_path},
                 {"mutation": {"error": words}}):
        (event,) = _events(_settled(decisions=decisions, **said))
        assert set(event["payload"]["mutation"]) <= {"result", "n"}
        shown = "\n".join([*vr.mutation_lines([event]), *vr.report_lines([event])])
        assert "Forged" not in shown and "blob" not in shown


def test_a_change_with_no_code_is_not_asked():
    assert _lines(_settled(changed=("docs/a.md", "tests/test_app.py"))) == []
    assert _lines(_settled(changed=())) == []
    assert _lines(_settled(changed=("docs/a.md", "app.py"))) == [SILENT]


def test_the_last_result_decides_and_none_takes_no_missed_back():
    missed = _settled(mutation=_printed(("app.py", "a", "missed")))
    caught, silent = _settled(mutation=_printed(("app.py", "a", "caught"))), _settled()
    none = _settled(no_mutation="adds no check")
    assert _lines(missed, caught, silent) == [], "TEST's report need not say it again"
    assert _lines(caught, missed) == [MISSED]
    assert _lines(missed, none) == [MISSED] and _lines(silent, none) == [] and _lines(caught, none) == []
    assert _lines(caught, {**_settled(), "repo": "other"}) == ["other: " + SILENT]


def test_the_copied_example_is_no_answer():
    from core.run_protocol.templates import _TEMPLATES
    (row,) = _TEMPLATES["validation_report"]["reports"]
    assert "mutation" in row and "no_mutation" not in row
    assert _lines(_settled(mutation=row["mutation"])) == [SILENT]


def test_a_run_that_says_nothing_lands_with_the_line_and_one_that_says_it_without(tmp_path, monkeypatch):
    whole = Rig.report

    def silent(self, *args):
        report = whole(self, *args)
        for row in report["reports"]:
            row.pop("no_mutation")
        return report
    for name, said in (("silent", False), ("told", True)):
        monkeypatch.setattr(Rig, "report", whole if said else silent)
        r = Rig(tmp_path / name, monkeypatch, profile="trivial")
        try:
            r.create()
            state = r.drive()
            assert state["status"] == "completed" and state["landing"] == "landed", state
            audit = json.loads((r.engine().run_dir / "run_audit.json").read_text(encoding="utf-8"))
            quality = audit["summary"]["quality"]
            assert (SILENT in quality["open"]) is (not said), quality
            assert (quality["verdict"] == "WARN") is (not said), quality
        finally:
            r.close()
