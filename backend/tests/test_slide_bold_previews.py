"""Validation for the bold-template preview cards in s_frontend-design/data/slide_bold_previews/.

s_pollinate's recommend_systems.py ranks the html-deck design systems from these cards
(it reads the "- Field: value" lines of each card), so every system needs a real card.

Tested:
  - every design system under s_pollinate/templates/html-deck/systems/ has a matching
    slide_bold_previews/<id>.md card, and every card names a system (no orphans either way).
  - each card is non-empty and is a REAL card (contains the "Selection Metadata" +
    "Preview Ingredients" markers), NOT a 404 page.

Methodology: filesystem + content-marker validation. A silently-stored GitHub
404 page would have neither marker, so it is caught. Cross-checks the card set against
the systems directory so the two stay in sync.
"""
from pathlib import Path

SKILLS = Path(__file__).resolve().parent.parent / "skills"
PREVIEWS = SKILLS / "s_frontend-design" / "data" / "slide_bold_previews"
SYSTEMS = SKILLS / "s_pollinate" / "templates" / "html-deck" / "systems"


def _system_ids():
    return sorted(p.name for p in SYSTEMS.iterdir() if p.is_dir())


def test_every_system_has_a_preview_card():
    ids = _system_ids()
    assert ids, f"no design systems found under {SYSTEMS}"
    missing = [i for i in ids if not (PREVIEWS / f"{i}.md").exists()]
    assert not missing, f"missing preview cards: {missing}"


def test_each_preview_is_real_card():
    for i in _system_ids():
        text = (PREVIEWS / f"{i}.md").read_text(encoding="utf-8")
        assert len(text) > 500, f"{i}.md suspiciously small ({len(text)} bytes), possibly a 404"
        assert "Selection Metadata" in text, f"{i}.md missing 'Selection Metadata', not a real card"
        assert "Preview Ingredients" in text, f"{i}.md missing 'Preview Ingredients', not a real card"
        # 404 pages from GitHub start with HTML; real cards don't
        assert not text.lstrip().startswith("<"), f"{i}.md starts with HTML, likely an error page"


def test_previews_map_one_to_one_with_systems():
    ids = set(_system_ids())
    on_disk = {p.stem for p in PREVIEWS.glob("*.md")}
    assert not on_disk - ids, f"preview cards with no design system: {on_disk - ids}"
    assert not ids - on_disk, f"design systems with no preview card: {ids - on_disk}"
