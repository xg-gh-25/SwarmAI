"""The feature_map skill gives the writing standard, and s_qa replays features (R8.1, R8.2)."""
from __future__ import annotations

from pathlib import Path

SKILLS = Path(__file__).resolve().parents[1] / "skills"


def test_skill_texts_carry_the_standard():
    fm = (SKILLS / "s_feature-map" / "INSTRUCTIONS.md").read_text(encoding="utf-8")
    for must in ("toBeInViewport({ ratio: 1 })", "@start:", "waitForTimeout", "getByRole",
                 "getByTestId", "scripts.feature_map verify", "replay --affected", "--run",
                 "Never capture a stub from a live call", "does not contain"):
        assert must in fm, must
    qa = (SKILLS / "s_qa" / "INSTRUCTIONS.md").read_text(encoding="utf-8")
    assert "scripts.feature_map affected" in qa and "scripts.feature_map replay --affected" in qa
    assert "Take screenshots of each affected page" not in qa, "the eyeball-only step is gone"


def test_the_skills_say_the_smallest_set():
    """The author of a walk, whoever replays it, and whoever sends a page's change to a Hive."""
    flat = {s: " ".join((SKILLS / s / f).read_text(encoding="utf-8").split())
            for s, f in (("s_feature-map", "INSTRUCTIONS.md"), ("s_qa", "INSTRUCTIONS.md"), ("s_swarm-out", "SKILL.md"))}
    for skill, parts in {
            "s_feature-map": ("**A walk goes the feature's main way once.** No loop over theme, zoom, language or window",
                              "once, on the smallest thing that shows it", "Never two variations crossed",
                              "**`@small` only where the window's size is the question**",
                              "what `replay --affected` picks, once, after the last edit",
                              "each further variation needs the question it answers", "every feature, both windows"),
            "s_qa": ("Once, after the last edit, and nothing beyond what it picks",),
            "s_swarm-out": ("name in such a task the one or two cases worth looking at",
                            "never a table of windows, themes, zooms and languages")}.items():
        for part in parts:
            assert part in flat[skill], (skill, part)


def test_the_skill_states_how_to_write_ignore_and_owns():
    # R7.1: the writing standard for the two narrowing declarations and their fallbacks
    fm = (SKILLS / "s_feature-map" / "INSTRUCTIONS.md").read_text(encoding="utf-8")
    flat = " ".join(fm.split())
    for must in ("schema: 2", "**`ignore`** names files the target does not build or serve",
                 "**`owns`** names what is this feature's alone", "Never shared code",
                 "a path no feature owns replays the target's core (below), or every feature of the "
                 "target when it has none",
                 'put `"**"` (whatever no other feature owns) in the `owns`',
                 "treated as not declared", "When in doubt, leave a path unowned"):
        assert must in flat, must
