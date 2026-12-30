"""The native expert-review skill (backend/skills/s_expert-review; design
2026-10-24-swarmai-usable-by-anyone.md §3.5).

- CATALOG.md equals what gen_expert_catalog.render() produces from the experts'
  frontmatter (drift check: adding an expert = add its file + re-run the generator);
- every public expert is listed, and each listed prompt path resolves from the skill dir
  (the same relative layout holds in the packaged bundle: _internal/skills, _internal/experts);
- the skill passes the repo's skill linter;
- the three content experts are listed under their own domain, and the pipeline's code
  review roster never picks them.
"""
import importlib.util
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
SKILL = BACKEND / "skills" / "s_expert-review"


def _gen():
    spec = importlib.util.spec_from_file_location(
        "gen_expert_catalog", BACKEND / "scripts" / "gen_expert_catalog.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_catalog_is_current():
    assert (SKILL / "CATALOG.md").read_text(encoding="utf-8") == _gen().render(), \
        "run python backend/scripts/gen_expert_catalog.py"


def test_every_listed_prompt_file_resolves_and_every_public_expert_is_listed():
    from core.expert_manager import ExpertManager
    text = (SKILL / "CATALOG.md").read_text(encoding="utf-8")
    experts = ExpertManager(BACKEND / "experts").scan_experts()
    public = {e for e, i in experts.items()
              if str(getattr(i, "visibility", "public")).lower() == "public"}
    assert public and all(f"| `{e}` |" in text for e in public)
    for line in text.splitlines():
        if line.startswith("| `") and "../../experts/" in line:
            rel = line.rsplit("`", 2)[-2]
            assert (SKILL / rel).resolve().is_file(), rel


def test_skill_lints_clean():
    root = BACKEND.parent
    r = subprocess.run([sys.executable, str(root / "scripts" / "lint_skills.py")],
                       capture_output=True, text=True, cwd=str(root), timeout=60)
    assert "s_expert-review" not in (r.stdout + r.stderr), r.stdout + r.stderr


CONTENT = {"content-accuracy", "content-visual", "content-copy"}


def test_content_experts_are_listed_under_the_content_domain():
    from core.expert_manager import ExpertManager
    experts = ExpertManager(BACKEND / "experts").scan_experts()
    content = {e for e, i in experts.items() if i.domain == "content"}
    assert content == CONTENT
    assert all(experts[e].is_valid and experts[e].visibility == "public" for e in CONTENT)
    text = (SKILL / "CATALOG.md").read_text(encoding="utf-8")
    for e in CONTENT:
        assert f"| `{e}` |" in text and f"`../../experts/content/{e}.md`" in text, e
    # the native skill tells the agent when to call each of them
    instructions = (SKILL / "INSTRUCTIONS.md").read_text(encoding="utf-8")
    assert all(f"`{e}`" in instructions for e in CONTENT)


def test_pipeline_code_review_never_picks_a_content_expert():
    """Adding a domain does not change how code experts are chosen: the pipeline's
    roster comes from reviewers() and its prompts from experts/code only."""
    import pytest
    from core.run_protocol.review import expert_prompt, reviewers
    changed = [{"path": "backend/skills/s_pollinate/SKILL.md", "insertions": 200,
                "deletions": 0},
               {"path": "backend/core/auth.py", "insertions": 80, "deletions": 0}]
    ids = {row["id"] for row in reviewers(changed=changed, security=["declared"])}
    assert not ids & CONTENT, ids
    with pytest.raises(FileNotFoundError):
        expert_prompt("content-copy")


def test_native_review_hands_over_before_the_minor_findings():
    """The step that handles findings sorts them first: what blocks the hand-over is fixed in
    one pass, the rest follows as its own change, so nobody waits for minor findings."""
    text = " ".join((BACKEND / "skills" / "s_expert-review" / "INSTRUCTIONS.md").read_text(
        encoding="utf-8").split())
    step = text.split("## 3. Handle findings", 1)[1].split("## 4.", 1)[0]
    order = [step.index(w) for w in ("Sort the real ones before you fix any", "**Before the hand-over:** "
                                     "CRITICAL and HIGH", "**Then hand over**", "**After it:**")]
    assert order == sorted(order)
    assert "- Fix what is real," not in step


def test_a_repro_the_review_asks_for_is_one_the_expert_may_write():
    """The prompt asks for proven and unproven findings, each proof a run; the expert agent's
    own rules allow the one file that takes (a repro in a temporary folder) and no other."""
    from core.pipeline_expert_agent import _SYSTEM_PROMPT
    text = (SKILL / "INSTRUCTIONS.md").read_text(encoding="utf-8")
    example = text.split("Example prompt:", 1)[1].split("```", 2)[1]
    assert "\nPROVEN: " in example and "\nUNPROVEN: " in example
    assert "mktemp -d" in example and "outside the repository" in example
    assert "never edit" in _SYSTEM_PROMPT
    allowed = _SYSTEM_PROMPT.split("The one exception: ", 1)[1].split(". ", 1)[0]
    assert "mktemp -d" in allowed and "outside the repository" in allowed


def test_the_ux_expert_looks_at_the_page_before_the_code():
    """The page's look is judged from screenshots by someone who does not know what it meant to
    say: the first-look checks come before the interaction checks, and the review skill
    asks for the pictures without the author's explanation."""
    ux = " ".join((BACKEND / "experts" / "code" / "ux.md").read_text(encoding="utf-8").split())
    assert ux.index("### First look") < ux.index("### UX Review")
    assert "Read the screenshots BEFORE any code or description" in ux
    for n, check in enumerate(("Why the person came", "Where to look first", "What can be clicked",
                               "Navigation or content", "The number it grows to", "Its own product",
                               "Nothing lost, nothing moved"), 1):
        assert f"| FL{n} | **{check}**" in ux
    skill = " ".join((SKILL / "INSTRUCTIONS.md").read_text(encoding="utf-8").split())
    # what went missing shows only beside today's page and the person's own words
    assert "today's own screenshots in the same states" in skill and "in their own words" in skill
    assert "For `ux`, add screenshots" in skill and "Do not describe the layout" in skill
    judgment = (BACKEND / "skills" / "s_frontend-design" / "data" / "design-judgment.md").read_text(encoding="utf-8")
    assert "about twenty entries" in judgment and "`ux` expert (s_expert-review)" in judgment
