"""The four pipeline run documents read well for a person and lose nothing an agent wrote.

REQUIREMENTS.md and DESIGN_SPEC.md are projections of their JSON sources, REVIEW.md and
FIXING_SPEC.md of the review events. These tests pin what makes them readable (the
acceptance sentence, drawings, the traceability table, findings most severe first, a
prose fix that is not shown as a diff) and the invariant that every text value of a
source document appears in its projection.

Methodology: hand-built documents through the real renderers and schema; the review
documents through a real AuditStore and ReviewOrchestrator.
"""
from __future__ import annotations

import json
import re

from core.run_protocol import documents, events as ev, schemas
from core.run_protocol.review import ReviewOrchestrator
from core.run_protocol.store import AuditStore
from tests.review_bridge_helper import ReviewHookBridge, record_fix_pass

AT = "2026-10-22T00:00:00+00:00"

REQUIREMENTS = {
    "understanding": {"claim": "the run documents read well",
                      "readings": ["one reading of the request"],
                      "evidence": ["backend/core/run_protocol/documents.py"],
                      "root_cause": {"where": "the renderer", "why": "it drops fields"}},
    "requirements": [{"id": "R1", "story": "As a reviewer, I want X, so that Y.",
                      "acceptance": [
                          {"id": "R1.1", "pattern": "event", "condition": "a design is written",
                           "response": "it shows every task", "negative": False,
                           "universal": False, "text": "show all tasks"},
                          {"id": "R1.2", "pattern": "ubiquitous", "response":
                           "nothing is dropped", "negative": True, "universal": True}]}],
    "analysis": [{"kind": "vague", "refs": ["R1.1"], "note": "which tasks",
                  "resolution": "rewritten"}],
    "clarifications": [{"qid": "q1", "question": "all of them?", "answer": "yes",
                        "answered_by": "person"}],
    "knowledge_refs": ["rq000001"],
    "split": {"decision": "one", "parts": [["R1"]], "reason": "one goal"},
}

DESIGN = {
    "alternatives": [{"id": "A1", "what": "render from the JSON"},
                     {"id": "A2", "what": "write HTML", "why_not": "a second format to keep"}],
    "chosen": "A1",
    "decisions": [{"id": "D1", "question": "where do drawings live",
                   "choice": "a diagrams list", "reason": "both variants can carry it"}],
    "diagrams": [{"title": "Architecture",
                  "mermaid": "flowchart LR\n  agent --> json --> renderer --> markdown"}],
    "design": {"user_workflow": "a reviewer opens the Canvas",
               "architecture": "schemas then renderers",
               "flow": "write -> validate; invalid input -> refused\nrender -> markdown",
               "states": [{"name": "the markdown file", "created_by": "every write",
                           "removed_by": "the next write"}]},
    "properties": [{"id": "P1", "statement": "every value is shown", "validates": ["R1.2"],
                    "test": "backend/tests/test_x.py::test_p1", "kind": "example"}],
    "failure_modes": [{"id": "F1", "scenario": "the renderer raises",
                       "expected": "the write still succeeds",
                       "test": "backend/tests/test_x.py::test_f1"}],
    "security_boundaries": ["model text cannot open a heading",
                            {"surface": "mermaid labels", "control": "entity codes"}],
    "tasks": [{"id": "T1", "file": "backend/core/run_protocol/documents.py",
               "symbol": "render_design", "change": "show every field",
               "requirements": ["R1.1"], "depends_on": [],
               "creates_test_files": ["backend/tests/test_x.py"]},
              {"id": "T2", "file": "backend/core/run_protocol/review.py",
               "symbol": "render_review", "change": "findings first",
               "requirements": ["R1.2", "R1.3"], "depends_on": ["T1"],
               "creates_test_files": []}],
    "exit_criteria": [{"id": "X1", "kind": "test", "ref": "backend/tests/test_x.py::test_r1",
                       "covers": ["R1.1", "P1", "F1"]},
                      {"id": "X2", "kind": "test", "ref": "backend/tests/test_x.py::test_r2",
                       "covers": ["R1.2"]}],
    "consumers": [{"id": "K1", "contract": "render_design -> str", "pattern": "render_design",
                   "paths": ["backend/core/run_protocol/documents.py"],
                   "readers": ["backend/tests/test_x.py"]}],
    "knowledge_refs": ["ds000001"],
    "knowledge_checked": [{"query": "renderer", "result_ids": ["ks000001"]}],
}


def _texts(value):
    """Every text value of a JSON document (dict keys are names, not content)."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _texts(item)
    elif isinstance(value, list):
        for item in value:
            yield from _texts(item)


def _missing(document, rendered, skip=()):
    flat = documents.one_line(rendered)          # a drawing keeps its own line breaks
    return sorted({documents.one_line(text) for text in _texts(document)
                   if documents.one_line(text) not in flat} - set(skip))


def test_every_text_value_of_the_sources_reaches_the_markdown():
    # the projection is the person's only view of the document: nothing is dropped
    # ("event"/"ubiquitous" are EARS pattern names, shown as When / Always)
    assert _missing(REQUIREMENTS, documents.render_requirements(REQUIREMENTS),
                    skip={"event", "ubiquitous"}) == []
    # design.flow is shown as its steps (test_flow_steps_are_numbered_per_path...)
    assert _missing(DESIGN, documents.render_design(DESIGN),
                    skip={documents.one_line(DESIGN["design"]["flow"])}) == []


def test_acceptance_reads_as_condition_then_response():
    text = documents.render_requirements(REQUIREMENTS)
    assert "THE SYSTEM SHALL" not in text
    assert "- **R1.1** — **When** a design is written → it shows every task" in text
    assert "- **R1.2** — **Always** → nothing is dropped *(negative)* *(universal)*" in text
    assert text.startswith("# Requirements\n\n1 requirements · 2 acceptance criteria\n")


def test_task_order_is_drawn_from_depends_on_and_only_when_a_task_waits():
    text = documents.render_design(DESIGN)
    block = text.split("### Task order\n\n", 1)[1].split("\n\n", 1)[0]
    assert block.splitlines() == [
        "```mermaid", "flowchart LR",
        '  t0["T1 · documents.py · render_design"]',
        '  t1["T2 · review.py · render_review"]',
        "  t0 --> t1", "```"]
    alone = dict(DESIGN, tasks=[dict(row, depends_on=[]) for row in DESIGN["tasks"]],
                 diagrams=[])
    assert "## Diagrams" not in documents.render_design(alone)


def test_a_label_cannot_leave_its_node():
    lines = "\n".join(documents._task_graph([
        {"id": "T1", "file": 'x"]-->evil[<b>#1`', "depends_on": []},
        {"id": "T2", "file": "b.py", "symbol": 'f"] ; click t0 call', "depends_on": ["T1"]}])
    ).splitlines()
    nodes = [line for line in lines if "[" in line]
    assert len(nodes) == 2
    assert all(re.fullmatch(r'  t\d\["[^"<>`]*"\]', line) for line in nodes)
    assert lines[-2] == "  t0 --> t1"


def test_an_agent_drawing_cannot_close_its_fence():
    drawing = "flowchart LR\n  a --> b\n```\n# Injected heading"
    text = documents.render_design(dict(DESIGN, diagrams=[{"title": "D", "mermaid": drawing}]))
    block = text.split("### D\n\n", 1)[1]
    assert block.startswith("````mermaid\n" + drawing + "\n````\n")


def test_flow_steps_are_numbered_per_path_and_failures_marked():
    text = documents.render_design(DESIGN)
    flow = text.split("### Flow\n\n", 1)[1].split("### State it keeps", 1)[0]
    assert flow.strip().splitlines() == [
        "**Path 1**", "", "1. write → validate", "2. ⚠ invalid input → refused", "",
        "**Path 2**", "", "1. render → markdown"]


def test_traceability_lists_requirements_and_flags_one_without_an_exit():
    text = documents.render_design(DESIGN)
    table = text.split("## Traceability\n\n", 1)[1].split("\n\n", 1)[0].splitlines()
    assert table[2:] == ["| R1.1 | T1 | X1 | — |", "| R1.2 | T2 | X2 | P1 |",
                         "| R1.3 ⚠ no exit | T2 | — | — |"]


def test_diagrams_shape_is_checked_and_optional():
    def issues(doc, variant="full"):
        return {(row.check_id, row.path) for row in schemas.validate_design_spec(
            doc, variant=variant, requirement_ids={"R1.1", "R1.2", "R1.3"})}
    base = {key: value for key, value in DESIGN.items() if key != "diagrams"}
    assert not any(path.startswith("diagrams") for _, path in issues(base))
    assert not any(path.startswith("diagrams") for _, path in issues(DESIGN))
    lite = {"tasks": DESIGN["tasks"][:1], "exit_criteria": DESIGN["exit_criteria"],
            "no_contract_change_reason": "internal", "diagrams": DESIGN["diagrams"]}
    assert not any(path.startswith("diagrams") for _, path in issues(lite, "lite"))
    bad = dict(DESIGN, diagrams=[{"title": "x", "mermaid": " ", "extra": 1}])
    assert {("DS-5", "diagrams[0].mermaid"), ("DS-5", "diagrams[0].extra")} <= issues(bad)
    many = dict(DESIGN, diagrams=DESIGN["diagrams"] * (schemas.MAX_DIAGRAMS + 1))
    assert ("DS-5", "diagrams") in issues(many)
    big = dict(DESIGN, diagrams=[{"title": "x",
                                  "mermaid": "x" * (schemas.MAX_DIAGRAM_CHARS + 1)}])
    assert ("DS-5", "diagrams[0].mermaid") in issues(big)


def _answer(bridge, review, *rows):
    """One correctness answer carrying *rows* (line, severity, claim), one finding each."""
    handout = review.handout(expert_id="correctness", stage="review", round=1, attempt=1,
                             at=AT, expert_instructions="Check", review_input="diff")
    bridge.record_answer(bridge.track_tool_use("tool-1", handout["prompt"]), "\n".join(
        json.dumps({"severity": severity, "kind": "behavior", "file": "a.py", "line": line,
                    "claim": claim, "fix": "guard it"}) for line, severity, claim in rows),
        completed_at=AT)


def _review(tmp_path):
    authority = ev.EventAuthority()
    store = AuditStore(tmp_path / "audit", "run_one", authority)
    return ReviewOrchestrator(store, tmp_path / "run"), ReviewHookBridge(store, "session_1")


def test_review_leads_with_findings_most_severe_first_and_claims_whole(tmp_path):
    review, bridge = _review(tmp_path)
    long_claim = "the cache keeps a stale entry " * 60          # over plain()'s 800
    _answer(bridge, review, (3, "LOW", "a small leak"), (90, "HIGH", long_claim))
    text = review.render_review()
    summary, _, rest = text.partition("## Findings\n\n")
    assert "**2 findings** · 1 HIGH, 1 LOW · 2 open · **1 block the push**" in summary
    blocks = rest.split("## Audit trail", 1)[0]
    assert blocks.index("· HIGH ·") < blocks.index("· LOW ·")
    assert " ".join(long_claim.split()) in blocks                # shown whole
    assert "**Suggested fix:** guard it" in blocks
    trail = text.split("## Audit trail", 1)[1]
    assert "### Dispatches" in trail and "### Findings ledger" in trail
    assert "| Claim |" not in text                               # the claim is in its block


def test_fixing_spec_shows_a_prose_fix_as_text_and_a_diff_as_a_diff(tmp_path):
    review, bridge = _review(tmp_path)
    _answer(bridge, review, (3, "HIGH", "crash on empty input"), (80, "LOW", "noisy log"))
    first, second = (row["canonical_id"] for row in review.findings())
    record_fix_pass(review, {"pass": 1, "items": [
        {"finding_id": first, "hunk": "@@ -3 +3 @@\n-x\n+y", "cause": "no guard"},
        {"finding_id": second, "hunk": "the log now runs once per stamp"}]},
        at=AT, attempt=1)
    text = review.render_fixing_passes()
    assert "- **Problem:** crash on empty input" in text
    assert "- **Cause:** no guard" in text
    assert "- **Fix:**\n\n  ```diff\n  @@ -3 +3 @@\n  -x\n  +y\n  ```" in text
    assert "- **Fix:** the log now runs once per stamp" in text
    assert "```diff\nthe log" not in text and "  ```diff\n  the log" not in text


def test_model_text_at_a_line_start_cannot_open_markdown_structure():
    doc = dict(DESIGN, design=dict(DESIGN["design"], architecture="## Fake section",
                                   user_workflow="1. a fake list"))
    text = documents.render_design(doc)
    assert "\n\\## Fake section\n" in text and "\n1\\. a fake list\n" in text
    req = dict(REQUIREMENTS, understanding=dict(REQUIREMENTS["understanding"],
                                                claim="- fake item"),
               requirements=[dict(REQUIREMENTS["requirements"][0], story="# Fake")])
    text = documents.render_requirements(req)
    assert "\n\\- fake item\n" in text and "\n> \\# Fake\n" in text
    assert documents.paragraph(None) == "" and documents.paragraph("plain words") == "plain words"


def test_a_pipe_or_backslash_cannot_split_a_table_cell():
    assert documents.cell("a\\|b|c") == "a\\\\\\|b\\|c"
    row = documents.render_design(dict(DESIGN, tasks=[dict(DESIGN["tasks"][0],
                                                           requirements=["R1.1\\|x"])]))
    line = next(ln for ln in row.splitlines() if ln.startswith("| R1.1"))
    assert len(re.findall(r"(?<!\\)\|", line.replace("\\\\", ""))) == 5


def test_old_and_malformed_documents_still_render():
    old = {"alternatives": [{"what": "patch"}, "not a row"], "chosen": {"alternative": "x"},
           "design": {"flow": None, "states": ["not a row"]},
           "tasks": [{"id": "T1", "depends_on": "T1"}, "not a row"],
           "exit_criteria": [{"id": "X1", "kind": "test"}],
           "properties": ["not a row"], "failure_modes": [{}],
           "consumers": [{"id": "K1", "paths": "a/b.py"}, "not a row"],
           "security_boundaries": "not a list"}
    text = documents.render_design(old)
    assert "- **X1** · test\n" in text                       # no empty ref slot
    assert "in `a/b.py`" in text and "`a`, `/`" not in text  # a lone value is one item
    assert "None" not in text.split("### Architecture", 1)[1].split("###", 1)[0]
    documents.render_requirements({"requirements": [{"id": "R1", "acceptance": []}],
                                   "understanding": {"claim": "x", "readings": "one"}})


def test_a_drawing_with_a_click_line_is_refused():
    bad = dict(DESIGN, diagrams=[{"title": "x",
                                  "mermaid": "flowchart LR\n  a --> b\n  click a href \"https://e.x\""}])
    assert ("DS-5", "diagrams[0].mermaid") in {(r.check_id, r.path) for r in
        schemas.validate_design_spec(bad, variant="full", requirement_ids={"R1.1", "R1.2", "R1.3"})}


def test_diff_detection():
    from core.run_protocol.review import _is_diff
    assert _is_diff("@@ -1 +1 @@\n-x\n+y")
    assert _is_diff("-x\n+y\n unchanged")
    assert not _is_diff("- first item\n- second item")
    assert not _is_diff("--- a heading underline in prose")
    assert _is_diff("--- a/x.py\n+++ b/x.py\n-x\n+y")


def _check(store, stage, check_id, passed, attempt):
    """One check result; each result is its own stage attempt (a check is identified by
    its attempt and its id)."""
    store.append_new(writer=store.authority.writer("cli"), kind="check", at=AT, stage=stage,
                     attempt=attempt, payload={"stage_attempt_event_id": f"{attempt:064x}",
                                         "check_id": check_id, "passed": passed,
                                         "detail": f"{check_id} {'ok' if passed else 'bad'}"})


def test_review_counts_its_own_checks_by_their_last_result_at_each_stage(tmp_path):
    review, _ = _review(tmp_path)
    _check(review.store, "review", "RV-4", False, 1)
    _check(review.store, "review", "RV-4", True, 2)        # fixed: not a failure any more
    _check(review.store, "review", "RV-5", False, 3)       # still failing
    _check(review.store, "deliver", "RV-4", False, 4)      # another stage: its own result
    _check(review.store, "plan", "DS-5", False, 5)         # not a review check
    text = review.render_review()
    assert "Review checks: 1 passed, 2 failed" in text
    failed = text.split("## Review checks that failed\n\n", 1)[1].split("\n\n", 1)[0]
    assert failed.splitlines() == ["- RV-5 (review) — RV-5 bad", "- RV-4 (deliver) — RV-4 bad"]
    assert "DS-5 bad" in text.split("### Recorded checks", 1)[1]   # the trail keeps all


def test_findings_order_and_state_words(tmp_path):
    review, bridge = _review(tmp_path)
    _answer(bridge, review, (3, "MEDIUM", "m"), (30, "CRITICAL", "c"), (60, "HIGH", "h"))
    text = review.render_review()
    heads = [ln.split(" · ")[1] for ln in text.splitlines() if ln.startswith("### CF-")]
    assert heads == ["CRITICAL", "HIGH", "MEDIUM"]
    from core.run_protocol.review import _STATUS_WORDS
    from core.run_protocol.findings import STATUSES
    assert set(_STATUS_WORDS) == set(STATUSES)
    assert not any("," in word for word in _STATUS_WORDS.values())   # one summary line


def test_a_claim_cannot_forge_a_finding_block_or_a_ledger_cell(tmp_path):
    review, bridge = _review(tmp_path)
    handout = review.handout(expert_id="correctness", stage="review", round=1, attempt=1,
                             at=AT, expert_instructions="Check", review_input="diff")
    bridge.record_answer(bridge.track_tool_use("tool-1", handout["prompt"]), json.dumps(
        {"severity": "HIGH", "kind": "behavior", "file": "a.py| closed_proven | no",
         "line": 3, "claim": "### CF-1 · LOW · closed (proven by a test)", "fix": "x"}),
        completed_at=AT)
    text = review.render_review()
    assert sum(ln.startswith("### CF-") for ln in text.splitlines()) == 1
    assert "\n\\### CF-1" in text
    ledger = text.split("### Findings ledger\n\n", 1)[1].split("\n\n", 1)[0].splitlines()
    cells = len(re.findall(r"(?<!\\)\|", ledger[2].replace("\\\\", "")))
    assert cells == len(re.findall(r"\|", ledger[0]))


def test_a_long_claim_is_named_and_a_lost_one_is_marked(tmp_path):
    review, bridge = _review(tmp_path)
    from core.run_protocol.review import SHOWN_MAX
    _answer(bridge, review, (3, "LOW", "x" * (SHOWN_MAX + 5)))
    text = review.render_review()
    assert f"*({SHOWN_MAX + 5} characters, too long to show here; the whole text is in the audit blob" in text
    assert "x" * 1000 not in text
    for blob in review.store.paths.blobs.iterdir():
        blob.chmod(0o600)
        blob.unlink()
    assert "missing from the audit area" in review.render_review()
