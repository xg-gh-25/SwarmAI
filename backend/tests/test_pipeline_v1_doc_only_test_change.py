"""A document changed after REVIEW needs no review (design 2026-10-26-pipeline-review-
closure-and-visibility §5.2 point 1; since 2026-12-28 no visit is reopened for it either).

What is tested, through real runs (``tests/pipeline_v1_rig.py``):
- TEST changes only a ``.md``: TEST completes on the report it was given, no event sends the
  run back, and it lands; the Run Audit and the REPORT list the document, and nothing says
  an unreviewed change landed.
"""
from __future__ import annotations

import json

import pytest

from tests.pipeline_v1_rig import Rig

pytestmark = pytest.mark.timeout(600)


@pytest.fixture
def rig(tmp_path, monkeypatch):
    r = Rig(tmp_path / "case", monkeypatch, profile="direct")
    yield r
    if r.run_id:
        assert r.v1("status").get("ok") is True, "the event log no longer folds"
    r.close()


def test_a_doc_only_change_in_test_lands_and_is_listed(rig):
    r = rig
    r.create()
    r.drive(until="test")
    r.edit({"NOTES.md": "a release note\n"})
    out = r.report_and_complete()
    assert out.get("ok") is True and r.state()["stage"] == "deliver", out
    state = r.drive()
    assert state["status"] == "completed" and state.get("landing") == "landed", state
    assert "review_reopen" not in r.kinds()
    audit = json.loads((r.engine().run_dir / "run_audit.json").read_text())
    assert audit["details"]["doc_paths_not_reviewed"] == {"repo": ["NOTES.md"]}, audit["details"]
    assert "landed a difference no review saw" not in audit["summary"]["quality"]["open"]
    report = r.run_report()
    assert "NOTES.md" in report and "no review saw it" not in report
