"""fill judges emptiness by what a reader sees: text, images and graphics.

From a clean-room trial of a 10-slide Chinese deck: fill counted a box with a background,
border or shadow as content, so cards 40-85 % empty passed (a probe slide of three cards
holding only 「卡片/内容」 passed; a reviewer's top finding). A box's own empty interior is
empty space: the slide is measured over texts, images, graphics (boxes that hold no text
or image) and rule lines, and each box that holds content by its largest empty band.

The calibration deck (fixtures/craft/cards.html) is a dense card deck that must pass (cards
filled with text, a 2x2 grid, a picture and text, a chart, stat cards, a table with row
backgrounds, a list with row rules, a dark panel next to text, a declared quote panel) and
two slides of half-empty cards that must fail with the card named. Real browser.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_work_common import need_browser, work_render  # noqa: E402

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import craft_checks as cc  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "craft"
DENSE = ["d-cards", "d-grid", "d-media", "d-quote", "d-chart", "s-stats", "s-table", "s-rules", "s-split"]
HALF_EMPTY = ["s-probe", "s-half"]


@pytest.fixture(scope="module")
def measures():
    need_browser()
    browser = work_render._Browser()
    url = (FIX / "cards.html").resolve().as_uri()
    page = browser.open(1920, 1080, url, {url})
    try:
        yield {sid: page.evaluate(cc.PROBE_JS, sid) for sid in DENSE + HALF_EMPTY}
    finally:
        page.close()
        browser._stop(kill=True)


def _fill(m):
    return [f for f in cc.evaluate(m, None) if f["check"] == "fill"]


def test_half_empty_cards_fail_and_dense_cards_pass(measures):
    for sid in DENSE:
        assert _fill(measures[sid]) == [], (sid, _fill(measures[sid]))
    for sid in HALF_EMPTY:
        found = _fill(measures[sid])
        cards = [f for f in found if f.get("cards")]
        assert cards and cards[0]["level"] == "fail", (sid, found)
        f = cards[0]
        assert f["count"] == 3, f                       # each of the three cards
        assert "卡片" in f["msg"] or "记忆" in f["msg"], f["msg"]   # the card is named by its text
        assert f["where"].startswith("card ["), f["where"]
    # the probe's three cards also leave the slide as a whole empty below their text
    assert any(not f.get("cards") for f in _fill(measures["s-probe"]))


def test_the_probe_reports_the_boxes_and_rules_a_reader_sees(measures):
    probe = measures["s-probe"]
    assert len(probe["boxes"]) == 3 and all(b["text"].startswith("卡片") for b in probe["boxes"])
    rules = measures["s-rules"]
    assert rules["boxes"] == [] and len(rules["lines"]) == 8      # one rule under each list row
    # a table's zebra rows are boxes, but short ones: their padding is not a half-empty card
    table = measures["s-table"]
    assert len(table["boxes"]) >= 3 and _fill(table) == []


def _t(text, box, role="body"):
    return {"text": text, "role": role, "font_px": 40, "lines": 1, "nowrap": False, "box": box,
            "container": [0, 0, 1920, 1080], "chars": len(text)}


def _slide(texts, boxes=(), lines=(), images=()):
    return {"slide": "s-0001", "w": 1920, "h": 1080, "texts": list(texts), "blocks": [],
            "images": list(images), "boxes": list(boxes), "lines": list(lines), "layout": None}


def test_a_box_holding_nothing_is_a_graphic_and_a_card_is_judged_inside():
    title = _t("Title", [100, 60, 1700, 90], "title")
    # a panel with no text in it is a graphic the reader sees: it fills the lower half
    panel = {"box": [100, 200, 1720, 820], "text": ""}
    assert _fill(_slide([title], [panel])) == []
    # the same panel with one short line at its top is a card whose interior is empty
    line = _t("Only this", [140, 230, 400, 50])
    found = _fill(_slide([title, line], [dict(panel, text="Only this")]))
    card = [f for f in found if f.get("cards")]
    assert card and "Only this" in card[0]["msg"] and card[0]["count"] == 1, found
    # a short box (a table row) is not judged by its padding
    row = {"box": [100, 300, 1720, 80], "text": "a row"}
    cell = _t("a row", [120, 320, 300, 40])
    assert not [f for f in _fill(_slide([title, cell], [row])) if f.get("cards")]


def test_an_old_measure_without_boxes_is_judged():
    good = json.loads((FIX / "good.json").read_text(encoding="utf-8"))
    assert "boxes" not in good and _fill(good) == []
    bad = json.loads((FIX / "bad_fill.json").read_text(encoding="utf-8"))
    assert len(_fill(bad)) == 1
