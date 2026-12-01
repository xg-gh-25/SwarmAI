"""deck.html carries each font cut to the glyphs the deck draws.

From a clean-room trial: an 11-slide Chinese deck's deck.html was 11.4 MB, because each
font was inlined as whole Google unicode-range slices (Noto Sans SC and Noto Serif SC:
10.9 MB). Each inlined font file is now cut to the glyphs of the deck's characters in its
range (fontTools), in the same format, so the deck draws the same pixels; without
fontTools, or for a file it cannot read, the face is inlined whole as before.

Real renderer and browser, the committed test font served by the test's own font server.
"""
from __future__ import annotations

import base64
import re
import sys
from io import BytesIO
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_work_common import FONT, FONT_CSS_URL, env, need_browser, work_render  # noqa: E402

__all__ = ["env"]

# Lower-case source text a CSS rule draws in capitals: the capitals must be in the subset.
DECK = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><title>t</title>'
        f'<link href="{FONT_CSS_URL}" rel="stylesheet">'
        "<style>section{width:640px;height:360px;font:40px/1.3 'Pollinate Test Blocks',serif;color:#123}"
        ".up{text-transform:uppercase}</style></head><body>"
        '<section data-slide-id="s-0001"><p>deck one</p><p class="up">shout</p></section>'
        '<section data-slide-id="s-0002"><p>two (2)</p></section></body></html>')
SIZE = {"w": 640, "h": 360}


def _render(root: Path, name: str) -> Path:
    src = root / "src"
    src.mkdir(exist_ok=True)
    (src / "deck.html").write_text(DECK, encoding="utf-8")
    out = root / name
    res = work_render.render(src, "deck.html", "deck", SIZE, out, None, ["html", "png", "pdf"])
    assert not [f for f in res["findings"] if f.get("level") == "fail" and f.get("check") != "overflow"], res
    return out


def _font_of(html: str) -> bytes:
    [b64] = re.findall(r"data:font/ttf;base64,([A-Za-z0-9+/=]+)", html)
    return base64.b64decode(b64)


def test_subset_fonts_render_the_same_and_are_smaller(env, monkeypatch):
    need_browser()
    from fontTools.ttLib import TTFont
    from PIL import Image, ImageChops
    from pypdf import PdfReader

    cut = _render(env["tmp"], "cut")
    monkeypatch.setattr(work_render, "subset_font", lambda data, points: None)
    whole = _render(env["tmp"], "whole")

    cut_html = (cut / "deck.html").read_text(encoding="utf-8")
    whole_html = (whole / "deck.html").read_text(encoding="utf-8")
    assert _font_of(whole_html) == FONT
    font = TTFont(BytesIO(_font_of(cut_html)))
    cmap = set(font.getBestCmap())
    assert {ord(c) for c in "deckonetw(2)SHOUTshout"} <= cmap      # the text, and its capitals
    assert ord("Z") in cmap and ord("z") in cmap                    # printable ASCII is always kept
    # the test font has only printable ASCII, all of which is kept, so the saving here is in
    # the tables; a CJK slice keeps a few of its hundreds of glyphs
    assert len(_font_of(cut_html)) < len(FONT) and len(cut_html) < len(whole_html)

    pngs = sorted(p.name for p in (cut / "slides").glob("*.png"))
    assert pngs and pngs == sorted(p.name for p in (whole / "slides").glob("*.png"))
    for name in pngs:
        a = Image.open(cut / "slides" / name).convert("RGBA")
        b = Image.open(whole / "slides" / name).convert("RGBA")
        assert a.size == b.size and ImageChops.difference(a, b).getbbox() is None, name
    pa, pb = PdfReader(cut / "deck.pdf"), PdfReader(whole / "deck.pdf")
    assert len(pa.pages) == len(pb.pages) == 2
    assert [p.extract_text() for p in pa.pages] == [p.extract_text() for p in pb.pages]


def test_without_fonttools_faces_are_inlined_whole(env, monkeypatch):
    need_browser()
    monkeypatch.setitem(sys.modules, "fontTools", None)       # import fontTools fails
    out = _render(env["tmp"], "plain")
    assert _font_of((out / "deck.html").read_text(encoding="utf-8")) == FONT
    assert not (work_render.font_cache_dir() / work_render.SUBSET_DIR).exists()


def test_an_unreadable_font_is_inlined_whole(env):
    assert work_render.subset_font(b"not a font", [65]) is None
    assert work_render.subset_font(FONT, [0x4E00]) is None     # it has none of the characters
    uri = work_render.data_uri(b"not a font", "font/woff2")
    assert work_render._subset_uri(uri, [65]) == uri


def test_a_cut_is_cached_by_font_and_characters(env):
    from fontTools.ttLib import TTFont
    a = work_render.subset_font(FONT, [ord("A")])
    assert a is not None and len(a) < len(FONT)
    assert set(TTFont(BytesIO(a)).getBestCmap()) == {ord("A")}
    cached = list((work_render.font_cache_dir() / work_render.SUBSET_DIR).iterdir())
    assert len(cached) == 1 and cached[0].read_bytes() == a
    assert work_render.subset_font(FONT, [ord("A")]) == a
    assert work_render.subset_font(FONT, [ord("B")]) != a


def test_characters_css_may_draw_in_another_case_are_kept(tmp_path):
    """text-transform draws a character the source does not hold: É for é, Ǆ and ǅ for ǆ.
    A face that covers only those (a Latin Extended slice) is kept, and its glyphs too."""
    src = tmp_path / "w"
    src.mkdir()
    (src / "deck.html").write_text("<p style='text-transform:uppercase'>é ǆ</p>", encoding="utf-8")
    pts = work_render.used_code_points(src, src / "deck.html", (src / "deck.html").read_text(encoding="utf-8"))
    assert {0xE9, 0xC9, 0x1C6, 0x1C4, 0x1C5} <= set(pts)
    css = "@font-face{font-family:x;src:url(a.woff2);unicode-range:U+01C4-01C5}"
    assert "font-family:x" in work_render.drop_unused_faces(css, pts)


def test_the_cache_key_carries_the_options_version(env, monkeypatch):
    a = work_render.subset_font(FONT, [ord("A")])
    monkeypatch.setattr(work_render, "SUBSET_OPTIONS_VERSION", "test-next")
    assert work_render.subset_font(FONT, [ord("A")]) == a
    assert len(list((work_render.font_cache_dir() / work_render.SUBSET_DIR).iterdir())) == 2


def _woff2(font: bytes) -> bytes:
    from fontTools.ttLib import TTFont
    f = TTFont(BytesIO(font))
    f.flavor = "woff2"
    out = BytesIO()
    f.save(out)
    return out.getvalue()


def test_a_woff2_that_says_it_unpacks_too_large_is_not_unpacked(env, monkeypatch):
    """A web font is untrusted: one whose header declares more than SUBSET_MAX_SFNT unpacked
    is inlined whole, never decompressed here (fontTools stops at the declared size)."""
    data = _woff2(FONT)
    assert data[:4] == b"wOF2"
    cut = work_render.subset_font(data, [ord("A")])
    assert cut is not None and cut[:4] == b"wOF2" and len(cut) < len(data)
    declared = int.from_bytes(data[16:20], "big")
    monkeypatch.setattr(work_render, "SUBSET_MAX_SFNT", declared - 1)
    monkeypatch.setattr(work_render, "SUBSET_OPTIONS_VERSION", "test-cap")   # no cache hit
    assert work_render.subset_font(data, [ord("A")]) is None
