"""Pipeline REFLECT v2 five-part report tests.

Old lesson routing, annotation, and direct writers are intentionally absent. CDF S3
owns extraction and the writer owns all governed persistence.
"""
from __future__ import annotations

import pytest

from core.run_protocol.reflect import ReflectError, prepare_lenient

ANCHOR = "run_event:event-1"


def _report():
    return {"delivered": [{
        "kind": "event", "when": "2026-10-27", "scope": "project:P",
        "title": "Run delivered", "what": "The run delivered the source migration.",
        "outcome": "CDF now owns source writes.", "evidence": [ANCHOR]}],
        "decisions": [], "corrections": [], "practices": [], "open_work": []}


def test_foreign_anchor_and_wrong_section_are_rejected():
    result = prepare_lenient(_report(), allowed_anchors={"run_event:other"})
    assert result["sections"]["delivered"] == []
    [row] = result["dropped"]
    assert "outside this run" in row["reason"]
    report = _report(); report["open_work"] = report["delivered"]
    result = prepare_lenient(report, allowed_anchors={ANCHOR})
    assert result["sections"]["open_work"] == []
    [row] = result["dropped"]
    assert row["section"] == "open_work" and "wrong unit" in row["reason"]


# --- lenient REFLECT (design 2026-11-01-pipeline-delivery-friction E1) ---

def test_lenient_keeps_valid_units_and_names_each_dropped_one():
    report = _report()
    good = report["delivered"][0]
    report["delivered"] = [good, {"kind": "event", "title": "no what"}, good]
    report["open_work"] = [good]                  # an event is not a todo
    report.pop("practices")                       # a missing section is empty
    report["lessons"] = []                        # an unknown key is dropped
    result = prepare_lenient(report, allowed_anchors={ANCHOR})
    assert len(result["sections"]["delivered"]) == 2
    assert result["sections"]["practices"] == [] and result["sections"]["open_work"] == []
    where = [(row["section"], row["index"]) for row in result["dropped"]]
    assert where == [("lessons", None), ("delivered", 1), ("open_work", 0)]


def test_lenient_still_refuses_the_old_lesson_list():
    with pytest.raises(ReflectError):
        prepare_lenient({"lessons": []}, allowed_anchors=set())
    with pytest.raises(ReflectError):
        prepare_lenient([], allowed_anchors=set())
