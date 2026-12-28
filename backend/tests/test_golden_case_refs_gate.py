"""gate_refs (scripts/golden_case_validator.py) and the reference resolver it stands for
(eval_runner._resolve_reference): a golden case's dotted refs (MEMORY. / STEERING. / AGENT. /
SOUL. / EVOLUTION.) must resolve to text, or the judge is given nothing for them.

Questions answered, on a workspace built in tmp_path:
- an EVOLUTION entry as CDF writes it today (`### C012 | <date>`, rendered by the writer
  itself), one in the older `**C012**` form and a `### CLASS A` heading all resolve,
  and the gate accepts exactly what the resolver finds;
- an unknown id, or a longer id that only starts the same, resolves to nothing and is refused;
- file names, bare identifiers, paths and prose are out of the gate's scope.
"""
import pytest

from core.ingestion.writer import render_unit
from scripts import eval_runner
from scripts import golden_case_validator as gcv


def _evolution_entry(number: int, title: str) -> str:
    text = render_unit({"destination": {"store": "EVOLUTION"}}, f"cand-{number}",
                       {"type": "correction", "title": title, "what": "What was corrected."})
    assert text.startswith("### C001 | "), text
    return text.replace("### C001", f"### C{number:03d}", 1)


@pytest.fixture
def root(tmp_path):
    ctx = tmp_path / ".context"
    ctx.mkdir()
    (ctx / "MEMORY.md").write_text(
        "## Decisions\n- [DEC39] **Memory is measured by RSS** Not by the virtual size.\n\n")
    (ctx / "AGENT.md").write_text("**R1. Small changes are native.** The rule text.\n\n")
    (ctx / "STEERING.md").write_text("## Standing Rules\n")
    (ctx / "EVOLUTION.md").write_text("\n\n".join([
        "## Classes\n### CLASS A′: the mirror\nNot this one.",
        "### CLASS BB: another\nNot B.",
        "### CLASS A: Confidence\nSkipping the process.",
        "## Corrections Captured\n- **C007** (05-12): an entry in the older form.",
        _evolution_entry(120, "A longer number") + "\n- repeats **C012** and **C099**",
        _evolution_entry(12, "Read before asserting"),
        "A later paragraph."]) + "\n")
    return tmp_path


@pytest.mark.parametrize("ref,has,has_not", [
    ("EVOLUTION.C012", ["### C012 | ", "Read before asserting", "What was corrected."],
     ["A longer number", "A later paragraph"]),
    ("EVOLUTION.C007", ["an entry in the older form"], ["C120"]),
    ("EVOLUTION.CLASS_A", ["Skipping the process."], ["Not this one."]),
    ("MEMORY.DEC39", ["Memory is measured by RSS"], []),
    ("AGENT.R1", ["Small changes are native."], []),
])
def test_a_ref_resolves_to_its_entry_and_the_gate_accepts_it(root, ref, has, has_not):
    text = eval_runner._resolve_reference(ref, root)
    assert all(h in text for h in has) and not any(h in text for h in has_not), text
    assert gcv.gate_refs(_case([ref]), root=root) == (True, [])


@pytest.mark.parametrize("ref", ["EVOLUTION.C999", "EVOLUTION.C01", "EVOLUTION.CLASS_Z",
                                 # only named by another entry; only the start of a longer name
                                 "EVOLUTION.C099", "EVOLUTION.CLASS_B",
                                 "MEMORY.DEC40", "STEERING.R1"])
def test_a_ref_to_nothing_resolves_empty_and_is_refused(root, ref):
    assert eval_runner._resolve_reference(ref, root) == ""
    ok, errs = gcv.gate_refs(_case([ref]), root=root)
    assert not ok and ref in errs[0]


def _case(refs, source="X"):
    return {
        "id": "GS_TEST", "category": "decision", "dimension": "judgment_quality",
        "eval_method": "llm", "evaluators": ["goal_success"],
        "affected_by": refs, "source": source,
    }


@pytest.mark.parametrize("refs", [
    # whole-file refs, not entry ids (the `.md` token once matched and was refused)
    ["MEMORY.md", "AGENT.md", "EVOLUTION.md", "STEERING.md", "SOUL.md"],
    ["GC12", "Pipeline Rule 23"],
    ["Projects/SwarmAI/TECH.md"],
])
def test_what_is_no_dotted_id_is_out_of_scope(root, refs):
    assert gcv.gate_refs(_case(refs), root=root) == (True, [])


def test_a_dotted_id_in_source_is_checked_and_prose_there_is_not(root):
    ok, errs = gcv.gate_refs(_case(["AGENT.R1"], source="seen in EVOLUTION.C999"), root=root)
    assert not ok and "EVOLUTION.C999" in errs[0]
    assert gcv.gate_refs(_case(["AGENT.R1"], source="MEMORY.DEC16-but-claims-RSS"), root=root)[0]


def test_without_context_files_nothing_can_be_judged(tmp_path):
    assert gcv.gate_refs(_case(["EVOLUTION.C999"]), root=tmp_path) == (True, [])
