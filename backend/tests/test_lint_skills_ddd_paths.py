"""The skill linter's DDD path rules (knowledge addressing §2.2, §6.3 test 3).

Prose that names DDD files drifted twice: after the 2026-07-21 renumbering a skill kept
reading ``Projects/<project>/TECH.md`` (gone for every migrated DDD), and skills named
one machine's projects. The linter now flags (1) a pre-numbering DDD path in any
shipped text, by the layout's own rule (``ddd_paths.stale_layout_refs``), and (2) a path
to a concrete project's DDD in a skill.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import lint_skills  # noqa: E402


def _lint(tmp_path, text, rel="backend/skills/s_x/INSTRUCTIONS.md"):
    p = tmp_path / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return lint_skills.lint_body(p)


def test_the_old_s_qa_wording_is_red(tmp_path):
    out = _lint(tmp_path, "Read `Projects/<project>/TECH.md`:\nRead `Projects/<project>/IMPROVEMENT.md`:\n")
    assert len(out) == 2 and all("before the numbered layout" in f for f in out)


def test_the_numbered_layout_and_placeholders_pass(tmp_path):
    assert _lint(tmp_path, "write to `Projects/<X>/2-understanding/<doc>` or Projects/<P>/2-understanding/TECH.md\n") == []


def test_a_marked_example_of_the_wrong_path_passes(tmp_path):
    assert _lint(tmp_path, "`Projects/<X>/TECH.md` <!-- layout-example --> creates an orphan\n") == []


def test_a_concrete_project_in_a_skill_is_red_but_not_elsewhere(tmp_path):
    line = "see `Projects/AIDLC/2-understanding/knowledge/x.md`\n"
    assert any("one machine's project" in f for f in _lint(tmp_path, line))
    assert _lint(tmp_path, line, rel="backend/context/NOTES.md") == []


def test_the_shipped_skills_are_clean():
    from lint_skills import corpus_files
    findings = [f for p in corpus_files() for f in lint_skills.lint_body(p)
                if "numbered layout" in f or "one machine's project" in f]
    assert findings == []


def test_a_doc_right_under_a_placeholder_dir_is_red(tmp_path):
    """``$dir/PRODUCT.md`` in a shell loop over Projects/* reported every migrated DDD as
    "no DDD" (correctness review, round 2); the literal-only rule could not see it."""
    for line in ('if [ -f "$dir/PRODUCT.md" ]', "--file <ddd>/IMPROVEMENT.md", "{root}/TECH.md",
                 "${DDD}/PROJECT.md"):
        assert any("numbered layout" in f for f in _lint(tmp_path, line + "\n")), line
    assert _lint(tmp_path, 'if [ -f "$dir/2-understanding/PRODUCT.md" ]\n') == []


def test_project_name_rule_boundaries(tmp_path):
    assert any("one machine's project" in f
               for f in _lint(tmp_path, "--project-dir /abs/path/to/Projects/Globex\n"))
    assert _lint(tmp_path, "see SideProjects/foo/bar.md\n") == []


def test_s_project_manager_names_the_folders_a_ddd_gets():
    """It told the agent to put gates in `gates/` and skills in `skills/s_<name>/`, folders no
    DDD has: what CREATE makes is swarm_workspace_manager.SECTION_DIRS. The path rule above
    sees only names under `Projects/<X>/`. (The DDD skills an export carries name no numbered
    folder on purpose: core/ddd_packager refuses one.)"""
    from core.swarm_workspace_manager import SECTION_DIRS
    text = (ROOT / "backend/skills/s_project-manager/SKILL.md").read_text(encoding="utf-8")
    assert re.findall(r"`(?:(?:gates|Knowledge)/|skills/(?:s_<|`)).*", text) == []
    assert [d for d in SECTION_DIRS if f"`{d}/" not in text] == []
