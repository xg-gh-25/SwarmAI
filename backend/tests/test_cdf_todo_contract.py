"""The CDF contract carries a todo kind and no gap kind (design
docs/design/2026-11-30-cdf-gaps-out-of-ddd.md §2.1, §2.2, §2.5, §6).

Open work an agent at the end of its work decides to leave is a ``todo`` unit, written as
a ToDo; a lasting weak point is a ``pitfall``; a state of the moment is not written. The
``gap`` kind is gone from the contract: an inbox payload of it is refused before
validation (``gap_retired``), so it is never retried or poisoned.
"""
from __future__ import annotations

import json
import re
from typing import Any

import pytest

from tests.test_cdf_v2_e2e import _drain, cdf_env  # noqa: F401 -- the fixture


def todo(**over: Any) -> dict[str, Any]:
    unit = {"kind": "todo", "scope": "project:P", "title": "Add a recovery test for the run lane",
            "what": "The run lane's recovery path has no test that forces it to run.",
            "next_step": "Write a test that stops the lane after its claim and runs recover.",
            "acceptance": "A test forces the recovery path and passes.",
            "priority": "medium", "priority_reason": "An untested recovery path can lose a run.",
            "left_because": "needs_person", "person_reason": "intent",
            "evidence": ["run_event:e1"]}
    unit.update(over)
    return unit


def _row(unit: dict, *, source: str = "S3", source_ref: str = "run_abc", project_hint=None) -> dict:
    return {"id": "c", "unit_id": "c.unit", "unit_kind": unit.get("kind"), "source_v2": source,
            "source": source, "source_ref": source_ref, "extraction_pass": "main",
            "payload": json.dumps(unit, ensure_ascii=False),
            "evidence_root_ids": json.dumps(["root-1"]),
            "envelope": json.dumps({"root_ids": ["root-1"], "lineage_root_ids": ["root-1"],
                                    "strength": "inferred"}),
            "project_candidates": "[]", "project_hint": project_hint,
            "project_snapshot": json.dumps({"project": "P"} if source == "S3" else {})}


def test_contract_has_todo_and_no_gap() -> None:
    from core.ingestion import contracts_v2 as c
    unit = c.SOURCE_UNIT.validate_python(todo())
    assert unit.kind == "todo" and unit.next_step.startswith("Write a test")
    assert not hasattr(c, "GapUnit") and not hasattr(c, "GapKind")
    assert "gap" not in c.UNIT_RULES and "gap" not in c.SEMANTIC_FIELDS
    assert c.SEMANTIC_FIELDS["todo"] == ("title", "what", "why", "next_step", "acceptance",
                                         "priority_reason")
    with pytest.raises(ValueError):
        c.SOURCE_UNIT.validate_python({"kind": "gap", "gap_kind": "risk", "scope": "project:P",
                                       "title": "t", "what": "w", "proposed_next": "n",
                                       "evidence": ["run_event:e1"]})
    for bad in ({"scope": "world"}, {"scope": "user"}, {"title": "x" * 501}, {"next_step": ""}):
        with pytest.raises(ValueError):
            c.SOURCE_UNIT.validate_python(todo(**bad))
    destination = c.route_unit(unit, "P")
    assert destination.store == "TODO" and destination.project == "P"
    assert destination.injectable is False
    with pytest.raises(ValueError, match="todo_without_project"):
        c.route_unit(unit, None)
    # an event no longer carries closes; a stored payload that still has the key keeps
    # the event valid (the key is dropped)
    assert "closes" not in c.EventUnit.model_fields
    event = c.SOURCE_UNIT.validate_python({
        "kind": "event", "when": "2026-11-30", "title": "Gaps left the DDD", "what": "w",
        "outcome": "o", "closes": ["cand-0123456789abcdef"], "evidence": ["run_event:e1"]})
    assert event.kind == "event"
    assert not hasattr(c, "GAP_ID_RE") and not hasattr(c, "GAP_LIST_TOP")


def test_gap_payload_rejected_before_validation(cdf_env) -> None:
    """A gap candidate left in the inbox when the contract changed is refused once,
    with its reason, and is never retried."""
    from core.ingestion.pipeline_v2 import run_unit_v2
    from core.ingestion.store import connect_rw
    gap = {"kind": "gap", "gap_kind": "risk", "scope": "project:P", "title": "An old gap",
           "what": "Left in the inbox.", "proposed_next": "Nothing.", "evidence": ["run_event:e1"]}
    decision = run_unit_v2(_row(gap), cdf_env["workspace"])
    assert decision.decision == "reject" and decision.reason == "gap_retired"
    conn = connect_rw()
    try:
        conn.execute(
            "INSERT INTO ingestion_inbox(id,idem_key,source,source_ref,lane,payload,payload_schema,"
            "content_hash,envelope,project_snapshot,created_at,unit_kind,source_v2,extraction_pass,"
            "evidence_root_ids,dedup_key) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("cand-old", "k-old", "S7", "sess", "session", json.dumps(gap), "x:v2", "h", "{}", "{}",
             "2026-11-29T00:00:00+00:00", "gap", "S7", "main", "[]", "d"))
        conn.commit()
    finally:
        conn.close()
    rows = _drain(cdf_env)
    assert [(r["state"], r["reason"], r["attempts"]) for r in rows] == [("rejected", "gap_retired", 0)]
    assert "An old gap" not in (cdf_env["ddd"] / "IMPROVEMENT.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("source,source_ref,allowed", [
    ("S3", "run_abc", True),
    ("S6", "hive:so_cccccccccccc", True),
    ("S6", "web:example", False),
    ("S7", "sess", False),
    ("S4", "commit:abc", False),
    ("S2", "sess", False),
])
def test_only_a_run_report_or_a_hive_lesson_produces_a_todo(cdf_env, source, source_ref, allowed) -> None:
    from core.ingestion.pipeline_v2 import run_unit_v2
    hint = "P" if source == "S6" else None
    decision = run_unit_v2(_row(todo(), source=source, source_ref=source_ref, project_hint=hint),
                           cdf_env["workspace"])
    if allowed:
        assert decision.decision == "write" and decision.destination.store == "TODO", decision.reason
    else:
        assert (decision.decision, decision.reason) == ("reject", "todo_source")


def test_a_todo_needs_an_existing_project(cdf_env) -> None:
    """No General Brain home for a todo: a ToDo says which Brain's work it is."""
    from core.ingestion.pipeline_v2 import run_unit_v2
    row = _row(todo(scope="project:NoSuchProject"))
    row["project_snapshot"] = "{}"
    decision = run_unit_v2(row, cdf_env["workspace"])
    assert (decision.decision, decision.reason) == ("reject", "todo_without_project")


def test_s1_refuses_a_todo(cdf_env, monkeypatch) -> None:
    """A person who wants a ToDo creates it; a directive is not a todo source."""
    from core.ingestion.sources import s1_user
    from tests.test_cdf_v2_e2e import SESSION, _record_person_message
    event = _record_person_message(cdf_env, "m-todo", "Please remember to add a recovery test.")[0]
    out = s1_user.submit_units([todo(evidence=[])], session_id=SESSION, evidence=f"event:{event}",
                               turn_kind="user")
    assert out[0].status == "rejected" and "todo" in (out[0].detail or "")
    from core.ingestion.store import connect_ro
    conn = connect_ro()
    try:
        assert conn.execute("SELECT COUNT(*) FROM ingestion_inbox").fetchone()[0] == 0
    finally:
        conn.close()


def test_the_knowledge_standard_has_three_choices_and_no_gap() -> None:
    from core import knowledge_standard as ks
    text = " ".join(ks.sentences())
    assert not re.search(r"\bgaps?\b", text, re.I)
    assert "todo" in text and "pitfall" in text
    assert re.search(r"release step", text) and "deploy" in text


def test_a_bootstrap_gap_entry_is_written_as_a_guideline() -> None:
    """The New Brain's "no evidence yet" entries are written as guidelines by bootstrap
    itself; the renderer no longer maps a gap type."""
    from core.brain_bootstrap import apply as ap
    from core.ddd_entry_lifecycle import render_ddd_unit
    entry = {"kind": "gap", "section": "What to Watch For", "title": "Vision: no evidence yet",
             "what": "No source states the vision.", "proposed_next": "ask the maintainer"}
    assert ap.validate(entry, ap.Evidence({}))["render"]["type"] == "guideline"
    assert ap.check_entry(entry, ap.Evidence({}), "2026-11-30")["block"].startswith("- [guideline]")
    with pytest.raises(ValueError, match="unknown entry type"):
        render_ddd_unit({"type": "gap", "title": "t", "what": "w"}, date_str="2026-11-30")
