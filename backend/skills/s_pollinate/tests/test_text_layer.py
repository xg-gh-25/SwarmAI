"""The text layer of a real render (work_render.TEXT_LAYER_JS) and its editable PPTX.

The fixture deck (fixtures/text-layer/deck.html, 1920x1080) has Chinese and English text,
a bold and a red word inside a sentence, a right-aligned number with letter spacing and a text shadow, a
label rotated -90 degrees, a wrapping paragraph, a pill (text on a coloured box), a list
(bullets drawn by the browser), gradient text and SVG text, a pill in the middle of a line,
an inline picture inside a wrapping paragraph, text items of a flex row, text cut off by a
card, a transition on the rotated label's transform, and on its second slide a title
centred by flexbox. Every position the tests expect comes from the fixture's CSS,
never from a render.

What must hold:
  * each block's measured box is where the CSS puts it (within 1 px), with its runs,
    alignment, rotation and line height;
  * the background picture has no text inside any block's lines, but keeps the pill's
    colour and the bullets; gradient and SVG text stay in it (kept_as_picture);
  * after the capture the page is as before: the slide pictures and the PDF are the same
    with and without the text layer;
  * export_pptx.py puts every block on its slide as editable text at that box.
"""
from __future__ import annotations

import json
import shutil
import sys
from collections import Counter
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_work_common import need_browser, work_render  # noqa: E402

pptx = pytest.importorskip("pptx")
import export_pptx  # noqa: E402  (test_work_common put scripts/ on the path)
from pptx import Presentation  # noqa: E402
from pptx.enum.text import PP_ALIGN  # noqa: E402

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "text-layer"
SIZE = {"w": 1920, "h": 1080}
PX = 6350          # EMU per pixel on the 1920 px wide slide


@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    need_browser()
    out = tmp_path_factory.mktemp("text-layer") / "out"
    res = work_render.render(FIXTURE, "deck.html", "deck", SIZE, out, None, ["png", "pdf", "pptx"],
                             text_layer=True)
    assert not [f for f in res["findings"] if f["level"] == "fail"], res["findings"]
    layers = [json.loads(p.read_text(encoding="utf-8"))
              for p in sorted((out / "text-layer").glob("*.json"))]
    return {"out": out, "layers": layers}


def by_text(layer: dict) -> dict:
    return {b["text"]: b for b in layer["blocks"]}


def near(got, want, tol=1.0) -> bool:
    return all(abs(g - w) <= tol for g, w in zip(got, want))


def test_layer_measures_blocks_at_css_positions(rendered):
    first, second = rendered["layers"]
    assert (first["slide"], first["w"], first["h"]) == ("s-0001", 1920, 1080)
    blocks = by_text(first)
    assert set(blocks) == {"季度业绩回顾 Q3 Review", "Revenue grew 32% in 2026, 收入增长 显著.",
                           "A longer paragraph that has to wrap over more than one line in a box "
                           "that is six hundred pixels wide.", "1,234", "side label", "NEW 新",
                           "First point", "第二点", "Status:", "NEW", "shipped today",
                           "Left", "Mid", "Right", "Top", "Middle", "Bottom",
                           "Status: NEW shipped", "Plain words bold and more words", "REVEAL"}

    title = blocks["季度业绩回顾 Q3 Review"]
    assert near(title["box"], [120, 96, 1680, 88])
    assert title["align"] == "left" and title["wrap"] is False and title["rot"] == 0
    assert title["line_height_px"] == 88
    assert [(r["font_px"], r["weight"]) for r in title["runs"]] == [(72, 700)]
    assert title["runs"][0]["family"].startswith("Inter")

    lead = blocks["Revenue grew 32% in 2026, 收入增长 显著."]
    assert near(lead["box"], [120, 260, 900, 56])
    styled = [(r["text"], r["weight"], r["color"][:3]) for r in lead["runs"]]
    assert ("32%", 700, [51, 51, 51]) in styled
    assert ("显著", 400, [208, 2, 27]) in styled
    assert "".join(r["text"] for r in lead["runs"]) == lead["text"]

    para = blocks["A longer paragraph that has to wrap over more than one line in a box that is "
                  "six hundred pixels wide."]
    assert para["wrap"] is True and len(para["lines"]) >= 2
    assert near(para["box"], [120, 400, 600, 44 * len(para["lines"])])
    assert " ".join(line["text"] for line in para["lines"]) == para["text"]

    number = blocks["1,234"]
    assert near(number["box"], [1400, 600, 400, 112]) and number["align"] == "right"
    assert number["runs"][0]["letter_spacing_px"] == 2
    assert number["runs"][0]["color"] == [11, 92, 173, 1]
    assert number["runs"][0]["shadow"] == {"color": [158, 203, 255, 1], "x": 3, "y": 3, "blur": 0}

    side = blocks["side label"]
    assert side["rot"] == 270
    # its transform has a 5 s transition: the box is not read mid-way
    assert near(side["box"], [60, 700, 300, 60]), "the unrotated box around the same centre"
    assert side["runs"][0]["caps"] == "all" and side["runs"][0]["weight"] == 600

    pill = blocks["NEW 新"]
    assert near(pill["box"][:2], [140, 908]), "inside the pill's padding"
    assert pill["runs"][0]["color"][:3] == [255, 255, 255]
    assert near(blocks["First point"]["box"][:2], [1148, 260])
    assert near(blocks["第二点"]["box"][:2], [1148, 310])

    # a pill in the middle of a line: the words around it are boxes of their own, where
    # the page draws them, so PowerPoint does not draw them packed over the pill
    status, tag, shipped = blocks["Status:"], blocks["NEW"], blocks["shipped today"]
    assert near(status["box"][:2], [500, 620])
    assert status["box"][0] + status["box"][2] < tag["box"][0] - 12
    assert shipped["box"][0] > tag["box"][0] + tag["box"][2] + 16 + 12 - 1
    assert near([shipped["box"][1]], [620])
    # text items of a flex row with a 40 px gap: each where the page puts it
    left, mid, right = blocks["Left"], blocks["Mid"], blocks["Right"]
    assert near(left["box"][:2], [500, 820])
    assert abs(mid["box"][0] - (left["box"][0] + left["box"][2] + 40)) <= 1
    assert abs(right["box"][0] - (mid["box"][0] + mid["box"][2] + 40)) <= 1
    # a newline in the source draws a space, not a gap: one box (also with wide spaces)
    mono = blocks["Status: NEW shipped"]
    assert near(mono["box"][:2], [500, 960]) and len(mono["lines"]) == 1
    assert [r["text"] for r in mono["runs"] if r["weight"] >= 600] == ["NEW"]
    assert blocks["Plain words bold and more words"]["wrap"] is True
    # a heading at line-height 1 in an overflow:hidden wrapper loses no glyph: editable
    assert near(blocks["REVEAL"]["box"], [1100, 420, blocks["REVEAL"]["box"][2], 96])
    # and of a flex column: stacked, each one line high
    top, middle, bottom = blocks["Top"], blocks["Middle"], blocks["Bottom"]
    assert [b["box"][1] for b in (top, middle, bottom)] == pytest.approx([760, 806, 852], abs=1)
    assert all(len(b["lines"]) == 1 and b["box"][3] == 36 for b in (top, middle, bottom))

    # a title that is the anonymous flex item of a centred container: its own text box
    (centre,) = second["blocks"]
    x, y, w, h = centre["box"]
    assert centre["text"] == "Thank you 谢谢"
    assert abs(x + w / 2 - 960) <= 1 and abs(y + h / 2 - 540) <= 1 and h == 96
    # the box is the text's own width, so a left-aligned text box starts where the text does
    (line,) = centre["lines"]
    assert abs(line["box"][0]) <= 1 and abs(line["box"][2] - w) <= 1 and w < 1000


def _line_boxes(block):
    x0, y0 = block["box"][:2]
    for line in block["lines"]:
        lx, ly, lw, lh = line["box"]
        yield (int(x0 + lx), int(y0 + ly), int(x0 + lx + lw + 0.999), int(y0 + ly + lh + 0.999))


def test_background_has_no_text_pixels_in_text_boxes(rendered):
    out = rendered["out"]
    layer = rendered["layers"][0]
    full = Image.open(next((out / "slides").glob("01-*.png"))).convert("RGB")
    bg = Image.open(out / "text-layer" / "01-s-0001.png").convert("RGB")
    assert bg.size == (1920, 1080)
    for block in layer["blocks"]:
        for area in _line_boxes(block):
            # flat fills only: anti-aliased text leaves many colours. A line box may be taller than an
            # inline-block's own background (the line height is the font's, which differs by platform), so
            # the paper above and below the tag can be a second flat colour.
            colours = Counter(bg.crop(area).getdata())
            total = sum(colours.values())
            assert len(colours) <= 2 and min(colours.values()) >= 0.05 * total, \
                f"text pixels left in '{block['text']}' at {area}: {colours.most_common(4)}"
            assert len(set(full.crop(area).getdata())) > 2, "the full render has the text there"
    # what is not text stays: the pill's colour, the list bullets, the slide background
    assert bg.getpixel((130, 905)) == (0, 170, 119)
    assert bg.getpixel((1124, 285))[0] > 180 and bg.getpixel((1124, 285))[1] < 60
    assert bg.getpixel((1000, 700)) == (246, 244, 239)


def test_unreproducible_text_stays_in_picture(rendered):
    out = rendered["out"]
    kept = {k["text"]: k["reason"] for k in rendered["layers"][0]["kept_as_picture"]}
    assert kept == {"Gradient": "transparent or gradient text fill", "SVG 42": "SVG text",
                    "Words before and many more words after it that wrap":
                        "text flows around an inline box or picture",
                    "Clipped text that runs past the edge": "text cut off by its box",
                    "ROTATED CLIP": "text cut off by its box"}
    bg = Image.open(out / "text-layer" / "01-s-0001.png").convert("RGB")
    assert len(set(bg.crop((1100, 900, 1360, 980)).getdata())) > 20, "gradient text is drawn"
    assert len(set(bg.crop((1500, 40, 1800, 140)).getdata())) > 2, "SVG text is drawn"


def test_page_restored_after_layer_capture(rendered, tmp_path):
    out2 = tmp_path / "plain"
    res = work_render.render(FIXTURE, "deck.html", "deck", SIZE, out2, None, ["png", "pdf"])
    assert not (out2 / "text-layer").exists()
    a = sorted((rendered["out"] / "slides").glob("*.png"))
    b = sorted((out2 / "slides").glob("*.png"))
    assert [p.name for p in a] == [p.name for p in b]
    for x, y in zip(a, b):
        assert x.read_bytes() == y.read_bytes(), f"{x.name} changed by the text layer capture"
    from pypdf import PdfReader
    pages = [[pg.extract_text() for pg in PdfReader(str(d / "deck.pdf")).pages]
             for d in (rendered["out"], out2)]
    assert pages[0] == pages[1] and len(pages[0]) == 2
    assert res["outputs"]["slides"].keys() == {"s-0001", "s-0002"}


def test_fixture_deck_exports_editable_text(rendered, tmp_path):
    out = rendered["out"]
    deck = tmp_path / "deck.pptx"
    assert export_pptx.main(["--slides", str(out / "slides"), "--out", str(deck)]) == 0
    prs = Presentation(str(deck))
    for slide, layer in zip(prs.slides, rendered["layers"]):
        shapes = {s.name: s for s in slide.shapes}
        for n, block in enumerate(layer["blocks"], 1):
            shape = shapes[f"Pollinate text {n}"]
            assert shape.text_frame.text.replace("\v", "\n") == block["text"]
            got = (shape.left / PX, shape.top / PX, shape.width / PX, shape.height / PX)
            assert near(got, block["box"]), (block["text"], got, block["box"])
            assert shape.rotation == block["rot"]
    shapes = {s.text_frame.text: s for s in prs.slides[0].shapes if s.has_text_frame}
    title = shapes["季度业绩回顾 Q3 Review"].text_frame.paragraphs[0].runs
    a = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    assert {(r.font.name, r._r.find(f"{a}rPr").find(f"{a}ea").get("typeface")) for r in title} \
        == {("Inter", "Noto Sans SC")}
    assert all(r.font.bold for r in title)
    lead = shapes["Revenue grew 32% in 2026, 收入增长 显著."].text_frame.paragraphs[0].runs
    assert [r.text for r in lead if r.font.bold] == ["32%"]
    assert [r.text for r in lead if str(r.font.color.rgb) == "D0021B"] == ["显著"]
    number = shapes["1,234"]
    assert number.text_frame.paragraphs[0].alignment == PP_ALIGN.RIGHT
    shadow = number.text_frame.paragraphs[0].runs[0]._r.find(f"{a}rPr").find(f"{a}effectLst")
    assert shadow is not None and shadow.find(f"{a}outerShdw").get("dist") == str(round(3 * 2 ** 0.5 * PX))
    side = shapes["side label"]
    assert side.rotation == 270
    assert side.text_frame.paragraphs[0].runs[0]._r.find(f"{a}rPr").get("cap") == "all"


class _Page:
    """Stands in for a driver page: records the scripts it runs; the screenshot can fail."""

    def __init__(self, fails: str):
        self.calls, self.fails = [], fails

    def evaluate(self, js, arg=None):
        self.calls.append("restore" if js is work_render.TEXT_LAYER_RESTORE_JS else "measure")
        if self.fails == "measure" and self.calls[-1] == "measure":
            raise work_render.RenderError("the script failed after hiding the text")
        return {"schema": 1, "w": 10, "h": 10, "blocks": []}

    def screenshot(self, sel):
        self.calls.append("shot")
        if self.fails == "shot":
            raise work_render.RenderError("the screenshot failed")
        return b"png"


@pytest.mark.parametrize("fails,calls", [("", ["measure", "shot", "restore"]),
                                         ("shot", ["measure", "shot", "restore"]),
                                         ("measure", ["measure", "restore"])])
def test_capture_restores_page_even_when_screenshot_fails(tmp_path, fails, calls):
    """The text is shown again after the background shot, whatever happens to the shot or
    to the measuring script (it may fail after hiding), so the later slides and the PDF are
    rendered from the page as it was."""
    page, findings = _Page(fails), []
    work_render._capture_text_layer(page, "sel", "s-1", tmp_path / "01-s-1", findings)
    assert page.calls == calls
    assert bool(findings) is bool(fails)
    assert (tmp_path / "01-s-1.json").is_file() is not bool(fails)


def test_layer_scripts_leave_the_page_as_it_was():
    """Measuring, hiding and restoring leave the page's DOM as it was: no highlight, no
    style element, no attribute, and every style attribute as written (the rotated label's
    inline transition-duration included)."""
    need_browser()
    url = (FIXTURE / "deck.html").resolve().as_uri()
    browser = work_render._Browser()
    try:
        page = browser.open(1920, 1080, url, {url})
        page.evaluate(work_render._SETTLE_JS)
        state = "() => [document.documentElement.outerHTML, CSS.highlights.size]"
        before = page.evaluate(state)
        layer = page.evaluate(work_render.TEXT_LAYER_JS, "s-0001")
        assert layer["blocks"]
        hidden = page.evaluate(state)
        page.evaluate(work_render.TEXT_LAYER_RESTORE_JS)
        after = page.evaluate(state)
        page.close()
    finally:
        browser._stop(kill=True)
    assert hidden != before
    assert after == before
    assert 'style="transition-duration: 5s"' in after[0]


def test_text_layer_cleared_on_next_render(rendered, tmp_path):
    out = tmp_path / "again"
    shutil.copytree(rendered["out"], out)
    work_render.render(FIXTURE, "deck.html", "deck", SIZE, out, None, ["png"])
    assert not (out / "text-layer").exists(), "a stale text layer would export old text"
