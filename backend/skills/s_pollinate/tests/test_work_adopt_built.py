"""adopt on a deck whose slides a script builds (here into shadow DOM): a static copy.

The fixture ``fixtures/work/built`` has no <section> in deck.html: deck.js builds three
slides into the shadow root of <deck-view> when the page loads, shows only the first, and
names its images in JavaScript strings (an <img> src and a CSS background set from a
string). Document rules (``h1 {color: lime}``, ``p {text-transform: uppercase}``) never reach the shadow
content, so the static copy must not carry them; a
web font from a local stylesheet is used inside it.

* adopt writes deck.static.html with three static sections that render as the page does
  (the per-slide difference is reported and below the threshold), the images are inlined
  by render and nothing is blocked; deck.html is unchanged and recorded as the origin;
* a slide that differs (a font a script adds through the FontFace API) refuses the adopt,
  naming the slide, and leaves the folder as it was;
* a built slide using a file outside the work refuses the adopt, naming the file;
* a deck with static sections, with or without a script, and a deck with neither, adopt
  exactly as before: no browser, ids added and nothing else.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_work_common import FIXTURES, FONT, env, meta, need_browser, run, work, work_render  # noqa: E402

__all__ = ["env"]

BUILT = FIXTURES / "built"
ADOPT = ["--kind", "deck", "--src", "deck.html", "--size", "640x360"]


def copy_built(dest: Path) -> Path:
    """The fixture deck with its font and two generated pictures."""
    shutil.copytree(BUILT, dest)
    (dest / "fonts").mkdir()
    (dest / "fonts" / "blocks.ttf").write_bytes(FONT)
    (dest / "assets").mkdir()
    im = Image.new("RGB", (320, 180), "#335577")
    ImageDraw.Draw(im).ellipse((40, 20, 200, 160), fill="#ffcc00")
    im.save(dest / "assets" / "photo.png")
    im = Image.new("RGB", (64, 64), "#aa3344")
    ImageDraw.Draw(im).rectangle((0, 0, 31, 31), fill="#ffffff")
    im.save(dest / "assets" / "texture.png")
    return dest


def folder_state(d: Path) -> dict:
    return {p.relative_to(d).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(d.rglob("*")) if p.is_file()}


def test_shadow_dom_deck_adopts_into_static_sections(env, capsys):
    need_browser()
    d = copy_built(env["tmp"] / "built")
    original = (d / "deck.html").read_bytes()
    code, out = run(["adopt", "--dir", str(d), *ADOPT], capsys)
    assert code == 0, out
    norm = out["normalised"]
    assert norm["from"] == "deck.html" and norm["source"] == "deck.static.html"
    assert [s["slide"] for s in norm["slides"]] == [1, 2, 3]
    assert all(s["diff"] <= norm["threshold"] for s in norm["slides"]), norm["slides"]
    assert norm["threshold"] <= 0.002
    assert norm["blocked"] == [] and norm["render_findings"] == []
    # the original is untouched and recorded
    assert (d / "deck.html").read_bytes() == original
    m = meta(d)
    assert m["src"] == "deck.static.html"
    assert m["origin"]["src"] == "deck.html"
    assert m["origin"]["sha256"] == hashlib.sha256(original).hexdigest()
    # a static-section source: one section per built slide, no script, work-relative assets
    text = (d / "deck.static.html").read_text(encoding="utf-8")
    slides = work.parse_slides(text)
    assert [s["id"] for s in slides] == m["slides"] == out["slides"] and len(slides) == 3
    assert "<script" not in text and "file:" not in text and "lime" not in text
    assert 'src="assets/photo.png"' in text and "assets/texture.png" in text
    assert '<link rel="stylesheet" href="fonts.css">' in text
    # it renders like any deck: the pictures inlined, nothing blocked, every check passes
    code, res = run(["render", "--dir", str(d), "--formats", "html,png"], capsys)
    assert code == 0, res
    assert res["failed_checks"] == []
    preview = d / "review" / work.RENDER_DIR      # render's preview; out/ is only for cut
    html_out = (preview / "deck.html").read_text(encoding="utf-8")
    assert html_out.count("data:image/png;base64,") >= 3     # photo twice, texture once
    assert "data:font/ttf;base64," in html_out
    first = Image.open(sorted((preview / "slides").glob("*.png"))[0]).convert("RGB")
    assert first.size == (640, 360)
    assert first.getpixel((96, 200)) == (255, 204, 0)            # the photo's yellow disc
    assert env["http"].calls == []


def _variant(d: Path, old: str, new: str) -> None:
    js = (d / "deck.js").read_text(encoding="utf-8")
    assert old in js
    (d / "deck.js").write_text(js.replace(old, new), encoding="utf-8")


def test_slide_that_differs_refuses_the_adopt(env, capsys):
    """Slide 2's title uses a font a script adds through the FontFace API: the static copy
    cannot carry it, so the slide renders differently and the adopt is refused."""
    need_browser()
    d = copy_built(env["tmp"] / "fontface")
    _variant(d, "class DeckView extends HTMLElement {",
             "const face = new FontFace('Script Only', 'url(fonts/blocks.ttf)');\n"
             "document.fonts.add(face);\nface.load();\n\nclass DeckView extends HTMLElement {")
    _variant(d, "sec.innerHTML = `<h1>${s.title}</h1>",
             "sec.innerHTML = `<h1${i === 1 ? \" style='font: 110px \\\"Script Only\\\", serif'\" : ''}>${s.title}</h1>")
    before = folder_state(d)
    code, out = run(["adopt", "--dir", str(d), *ADOPT], capsys)
    assert code == 1
    assert "slide 2 (" in out["error"] and "slide 1 (" not in out["error"]
    assert "more than 0.20%" in out["error"]      # shown precisely enough not to contradict itself
    diffs = {s["slide"]: s["diff"] for s in out["normalise"]["slides"]}
    assert diffs[2] > out["normalise"]["threshold"] >= max(diffs[1], diffs[3])
    assert folder_state(d) == before                         # no work.json, no static copy


def test_transparent_slides_keep_the_stage_colour(env, capsys):
    """Slides with no background of their own show the stage element's colour on the page;
    the static copy carries that colour, so it renders the same."""
    need_browser()
    d = copy_built(env["tmp"] / "stage")
    _variant(d, "sec.style.background = s.tone;", "")
    _variant(d, "overflow: hidden; }", "overflow: hidden; background: #123456; }")
    code, out = run(["adopt", "--dir", str(d), *ADOPT], capsys)
    assert code == 0, out
    assert all(s["diff"] <= out["normalised"]["threshold"] for s in out["normalised"]["slides"])
    assert "background-color:rgb(18, 52, 86)" in (d / "deck.static.html").read_text(encoding="utf-8")


def test_file_outside_the_work_refuses_the_adopt(env, capsys):
    need_browser()
    outside = env["tmp"] / "elsewhere.png"
    Image.new("RGB", (8, 8), "#00ff00").save(outside)
    d = copy_built(env["tmp"] / "outside")
    _variant(d, "image: 'assets/photo.png'", "image: '../elsewhere.png'")
    before = folder_state(d)
    code, out = run(["adopt", "--dir", str(d), *ADOPT], capsys)
    assert code == 1
    assert "outside the work folder" in out["error"] and str(outside) in out["error"]
    assert folder_state(d) == before


def test_static_deck_with_script_adopts_as_before(env, capsys, monkeypatch):
    """Static sections (with a script too) and a deck with neither: no browser runs, only
    the missing ids are inserted, and work.json has no origin."""
    def no_browser(*a, **k):
        raise AssertionError("adopt of a static deck must not start a browser")

    monkeypatch.setattr(work_render, "_Browser", no_browser)
    cases = {
        "static": ('<!doctype html><html><head><title>S</title></head><body>\n'
                   '<section><h2>One</h2></section>\n<section data-slide-id="keep-me"><h2>Two</h2></section>\n'
                   '<script>document.body.classList.add("ready")</script>\n</body></html>\n'),
        "empty": '<!doctype html>\n<html><head><title>E</title></head>\n<body>\n</body>\n</html>\n',
    }
    for name, text in cases.items():
        d = env["tmp"] / name
        (d / "src").mkdir(parents=True)
        (d / "src" / "deck.html").write_text(text, encoding="utf-8")
        code, out = run(["adopt", "--dir", str(d), "--kind", "deck", "--size", "320x180"], capsys)
        assert code == 0, out
        assert "normalised" not in out
        after = (d / "src" / "deck.html").read_text(encoding="utf-8")
        assert re.sub(r' data-slide-id="s-[0-9a-f]+"', "", after) == text
        assert list((d / "src").iterdir()) == [d / "src" / "deck.html"]
        m = meta(d)
        assert "origin" not in m and m["src"] == "src/deck.html"
        assert len(out["ids_added"]) == (1 if name == "static" else 0)
        assert json.loads((d / "work.json").read_text())["slides"] == out["slides"]


def test_slides_built_over_time_are_all_taken(env, capsys):
    """A script that adds a slide a while after the others (an image loaded, a timer): adopt
    waits until the number of slides has stayed the same, so none is left out."""
    need_browser()
    d = copy_built(env["tmp"] / "later")
    _variant(d, "      root.appendChild(sec);\n",
             "      if (i === 2) setTimeout(() => root.appendChild(sec), 400); else root.appendChild(sec);\n")
    code, out = run(["adopt", "--dir", str(d), *ADOPT], capsys)
    assert code == 0, out
    assert len(out["slides"]) == 3 and len(out["normalised"]["slides"]) == 3


def test_page_still_adding_slides_refuses_the_adopt(env, capsys, monkeypatch):
    need_browser()
    monkeypatch.setattr(work.work_normalise, "BUILD_WAIT_MS", 2000)
    d = copy_built(env["tmp"] / "endless")
    _variant(d, "customElements.define('deck-view', DeckView);",
             "customElements.define('deck-view', DeckView);\n"
             "setInterval(() => document.querySelector('deck-view').shadowRoot"
             ".appendChild(document.createElement('section')), 300);")
    before = folder_state(d)
    code, out = run(["adopt", "--dir", str(d), *ADOPT], capsys)
    assert code == 1 and "still adding slides" in out["error"]
    assert folder_state(d) == before


def test_adopt_that_fails_after_the_copy_leaves_nothing(env, capsys):
    """Built slides carrying the same data-slide-id: the copy renders, but adopt cannot store
    it (repeated id); the copy it wrote is removed, so the folder is as it was."""
    need_browser()
    d = copy_built(env["tmp"] / "dup")
    _variant(d, "const sec = document.createElement('section');",
             "const sec = document.createElement('section');\n      sec.setAttribute('data-slide-id', 'same');")
    before = folder_state(d)
    code, out = run(["adopt", "--dir", str(d), *ADOPT], capsys)
    assert code == 2
    assert folder_state(d) == before
    assert not (d / ".versions").exists()


def test_static_copy_is_never_written_through_a_symlink(env, capsys, tmp_path, monkeypatch):
    """A deck.static.html that is a symlink (even to nothing) refuses the adopt before any
    browser runs; nothing is written where it points."""
    def no_browser(*a, **k):
        raise AssertionError("the symlink must be refused before the page is opened")

    monkeypatch.setattr(work_render, "_Browser", no_browser)
    d = copy_built(env["tmp"] / "link")
    target = tmp_path / "elsewhere" / "planted.txt"
    target.parent.mkdir()
    (d / "deck.static.html").symlink_to(target)
    code, out = run(["adopt", "--dir", str(d), *ADOPT], capsys)
    assert code == 1 and "already exists" in out["error"]
    assert not target.exists() and not (d / "work.json").exists()


def test_new_file_is_never_written_through_a_symlink(tmp_path):
    target = tmp_path / "planted.txt"
    link = tmp_path / "deck.static.html"
    link.symlink_to(target)
    with pytest.raises(work.work_normalise.NormaliseError):
        work.work_normalise._write_new(link, b"x")
    assert not target.exists()


def test_file_name_cannot_close_the_note_comment(env, capsys):
    """The static copy's note names the original file without '<' or '>', so a name with
    '--->' cannot end the comment and put markup into the head."""
    need_browser()
    d = copy_built(env["tmp"] / "name")
    (d / "deck.html").rename(d / "deck---><b>.html")
    code, out = run(["adopt", "--dir", str(d), "--kind", "deck", "--src", "deck---><b>.html",
                     "--size", "640x360"], capsys)
    assert code == 0, out
    text = (d / "deck---><b>.static.html").read_text(encoding="utf-8")
    head = text.split("</head>", 1)[0]
    assert "<b>" not in head and head.count("-->") == 1


def test_rendered_slides_pair_in_slide_order():
    names = ["100-c.png", "11-b.png", "02-a.png", "99-z.png"]
    import tempfile as _t
    with _t.TemporaryDirectory() as tmp:
        for n in names:
            (Path(tmp) / n).write_bytes(b"")
        order = [p.name for p in work.work_normalise.rendered_in_order(Path(tmp))]
    assert order == ["02-a.png", "11-b.png", "99-z.png", "100-c.png"]


@pytest.mark.parametrize("where", ["stage", "slide"])
def test_a_stage_scaled_to_the_window_adopts_at_the_slides_own_size(env, capsys, where):
    """a deck runtime that scales its stage to fit the window (here 0.94, as real slide-tool
    exports do), or each slide, is captured at the slides' authored size, and with no --size
    the adopt takes that size as the canvas"""
    need_browser()
    d = copy_built(env["tmp"] / f"scaled-{where}")
    if where == "stage":
        _variant(d, "const root = this.attachShadow({ mode: 'open' });",
                 "const root = this.attachShadow({ mode: 'open' });\n"
                 "    this.style.transform = 'scale(0.94)'; this.style.transformOrigin = '0 0';")
    else:
        _variant(d, "sec.style.background = s.tone;",
                 "sec.style.background = s.tone; sec.style.scale = '0.94'; sec.style.transformOrigin = '0 0';")
    code, out = run(["adopt", "--dir", str(d), "--kind", "deck", "--src", "deck.html"], capsys)
    assert code == 0, out
    norm = out["normalised"]
    assert norm["size"] == {"w": 640, "h": 360}
    assert all(s["diff"] <= norm["threshold"] for s in norm["slides"]), norm["slides"]
    assert meta(d)["size"] == {"w": 640, "h": 360}


def test_absolutely_placed_parts_keep_their_place_in_a_bordered_slide(env, capsys):
    """a slide with a border whose parts are placed absolutely (a corner logo, an edge bar)
    stays their containing block in the static copy, so nothing moves by the border's width"""
    need_browser()
    d = copy_built(env["tmp"] / "placed")
    _variant(d, "section { position: absolute; inset: 0;",
             ".mark { position: absolute; top: 10px; right: 12px; width: 30px; height: 30px; background: #111; }\n"
             "      .bar { position: absolute; top: 0; bottom: 0; right: 0; width: 6px; background: #c0392b; }\n"
             "      section { position: absolute; inset: 0; border: 3px solid #555;")
    _variant(d, "sec.innerHTML = `<h1>", "sec.innerHTML = `<i class=\"mark\"></i><i class=\"bar\"></i><h1>")
    code, out = run(["adopt", "--dir", str(d), *ADOPT], capsys)
    assert code == 0, out
    assert all(s["diff"] <= out["normalised"]["threshold"] for s in out["normalised"]["slides"]), out
