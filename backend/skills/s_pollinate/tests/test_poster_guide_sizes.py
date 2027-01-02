"""The poster guide and the craft checks agree on small text and on the margin.

A poster made with the guide must pass `cut`: the real font_floor check, on a 1080x1440
poster, accepts every text size the guide's templates, type table and directions name. A
template text without a label or caption mark is judged as body text, as the probe may do.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))

import craft_checks  # noqa: E402

GUIDE = (SKILL / "brand" / "poster_design_system.md").read_text(encoding="utf-8")


def _too_small(texts: list[tuple[int, str]]) -> list[str]:
    """What font_floor says about texts of (px, role) on a 1080x1440 poster."""
    measure = {"slide": "main", "w": 1080, "h": 1440, "blocks": [], "images": [], "texts": [
        {"text": f"{role} {px}", "role": role, "font_px": px, "lines": 1, "nowrap": False,
         "box": [100, 100 + i, 400, px], "container": [0, 0, 1080, 1440], "chars": 9}
        for i, (px, role) in enumerate(texts)]}
    return [f["where"] for f in craft_checks.evaluate(measure, {"w": 1080, "h": 1440}) if f["check"] == "font_floor"]


def test_the_check_still_fails_what_the_guide_used_to_ask_for():
    assert _too_small([(13, "caption"), (18, "body")])


def test_every_template_text_passes_the_font_floor():
    texts = []
    for tag in re.findall(r"<(?:span|div|p)\b[^>]*font-size:[^>]*>", GUIDE):
        mark = re.search(r'data-role="(label|caption)"', tag)
        texts.append((int(re.search(r"font-size:\s*(\d+)px", tag)[1]), mark[1] if mark else "body"))
    assert len(texts) == 5
    assert _too_small(texts) == []


def test_the_watermark_template_stays_inside_the_safe_area():
    pad = re.search(r'<div style="padding: (\d+)px (\d+)px (\d+)px; text-align: right;">', GUIDE)
    right, bottom = int(pad[2]), int(pad[3])
    measure = {"slide": "main", "w": 1080, "h": 1440, "blocks": [], "images": [], "texts": [
        {"text": "made by someone", "role": "caption", "font_px": 18, "lines": 1, "nowrap": False,
         "box": [1080 - right - 150, 1440 - bottom - 22, 150, 22], "container": [0, 0, 1080, 1440], "chars": 13}]}
    found = craft_checks.evaluate(measure, {"w": 1080, "h": 1440})
    assert [f["msg"] for f in found if f["check"] == "safe_area"] == []


def test_the_type_scale_and_the_directions_name_no_smaller_size():
    table = GUIDE[GUIDE.index("| Role | Size |"):GUIDE.index("**Rules:**")]
    texts = []
    for role, size in re.findall(r"^\| ([^|]+) \| ([^|]+) \|", table, re.M):
        if m := re.search(r"(\d+)(?:-\d+)?px", size):
            small = re.match(r"Eyebrow|Caption", role)
            texts.append((int(m[1]), "label" if small else "body"))
    assert len(texts) == 8
    for f in sorted((SKILL / "brand" / "directions").glob("*.yaml")):
        texts += [(int(px), "label") for px in
                  re.findall(r"monospace, text-muted, (\d+)px", f.read_text(encoding="utf-8"))]
    assert len(texts) == 9
    assert _too_small(texts) == []
