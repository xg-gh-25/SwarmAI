"""Slide numbers made at render time, and the slides a shared change re-renders.

From a clean-room trial: a design system wrote "02 / 10" into each slide's markup, so
splitting one slide changed every slide's source; the scope had to be the whole deck and
the guard proved nothing. A deck now marks where the numbers go
(``data-slide-number`` / ``data-slide-total``) and the renderer writes them into the
rendered deck, so inserting a slide changes only that slide's source. A revision that
changes a shared file (``--shared``) names the out-of-scope slides whose picture changed
(their looks, without the generated numbers, compared with the base version's).

Real scripts and the real browser (the renderer's pinned Chromium); the built-in probe.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_work_common import env, meta, need_browser, run, version, work_render  # noqa: E402

__all__ = ["env"]

COUNTER = '<p class="n"><span data-slide-number="2"></span> / <span data-slide-total="2"></span></p>'
CSS = ("body{margin:0}section{width:320px;height:180px;position:relative;background:#eef;"
       "font:14px sans-serif}h2{margin:0;padding:12px;font-size:20px}"
       ".n{position:absolute;right:10px;bottom:6px;margin:0}.foot{position:absolute;left:10px;bottom:6px;"
       "margin:0;color:#333}\n")


def _deck(d: Path, titles: list, foot_on=()) -> list:
    src = d / "src"
    src.mkdir(parents=True)
    (src / "shared.css").write_text(CSS, encoding="utf-8")
    body = "".join(
        f'<section>\n  <h2>{t}</h2>\n  {COUNTER}\n'
        + ('  <p class="foot">footer</p>\n' if i in foot_on else "") + "</section>\n"
        for i, t in enumerate(titles))
    (src / "deck.html").write_text(
        '<!doctype html>\n<html><head><meta charset="utf-8"><title>N</title>\n'
        f'<link rel="stylesheet" href="shared.css"></head>\n<body>\n{body}</body></html>\n', encoding="utf-8")
    return d


def _numbers(html: str) -> list:
    """The (number, total) each top-level section of a rendered deck shows."""
    return re.findall(r'<span data-slide-number="2">(\d*)</span> / <span data-slide-total="2">(\d*)</span>', html)


def test_number_slides_fills_markers_in_slide_order():
    text = ('<section><b data-slide-number="2">x</b>/<b data-slide-total></b></section>'
            '<section><section><i data-slide-number></i></section></section>'
            '<p data-slide-number="2">outside</p><span data-slide-total="3"/>')
    out = work_render.number_slides(text)
    assert '<b data-slide-number="2">01</b>/<b data-slide-total>2</b>' in out
    assert '<i data-slide-number>2</i>' in out                # a nested section is part of slide 2
    assert '<p data-slide-number="2">outside</p>' in out      # outside every slide: left alone
    assert work_render.number_slides("<section>no markers</section>") == "<section>no markers</section>"


def test_insert_changes_only_the_new_slide(env, capsys):
    need_browser()
    d = _deck(env["tmp"] / "deck", ["Alpha", "Bravo", "Charlie"])
    code, out = run(["adopt", "--dir", str(d), "--kind", "deck", "--size", "320x180"], capsys)
    assert code == 0, out
    ids = out["slides"]
    code, opened = run(["open", "--dir", str(d), "--scope", "", "--add", "1"], capsys)
    draft = Path(opened["edit"])
    text = draft.read_text(encoding="utf-8")
    first_end = text.index("</section>\n") + len("</section>\n")
    draft.write_text(text[:first_end] + f"<section>\n  <h2>Inserted</h2>\n  {COUNTER}\n</section>\n"
                     + text[first_end:], encoding="utf-8")
    code, out = run(["cut", "--dir", str(d), "--formats", "html,png"], capsys)
    assert code == 0, out
    assert out["guard"]["ok"] and out["guard"]["violations"] == []
    v1, v2 = version(d, "v001"), version(d, "v002")
    assert [s for s in v2["slides"] if s not in ids] == out["ids_added"]
    assert all(v2["hashes"][s] == v1["hashes"][s] for s in ids)      # no other slide's source changed
    html = (d / "out" / "deck.html").read_text(encoding="utf-8")
    assert _numbers(html) == [("01", "04"), ("02", "04"), ("03", "04"), ("04", "04")]
    # the person's source keeps empty markers: the numbers exist only in the render
    assert _numbers((d / "src" / "deck.html").read_text(encoding="utf-8")) == [("", "")] * 4
    # the looks (pictures without the numbers) of the slides that moved are unchanged
    assert "render_changed" not in out
    assert "render_changed" not in meta(d)["versions"][-1].get("outputs", {})


def _cut_twice(d: Path, capsys, ids: list):
    """v002 by the agent (so the base has looks stored), then an open with --shared."""
    run(["open", "--dir", str(d), "--scope", ids[0]], capsys)
    draft = d / ".pollinate-draft" / "deck.html"
    draft.write_text(draft.read_text(encoding="utf-8").replace("<h2>Alpha</h2>", "<h2>Alpha two</h2>"),
                     encoding="utf-8")
    code, out = run(["cut", "--dir", str(d), "--formats", "png"], capsys)
    assert code == 0, out
    assert version(d, "v002")["outputs"]["looks"]


def test_shared_change_names_rerendered_slides(env, capsys):
    need_browser()
    d = _deck(env["tmp"] / "deck", ["Alpha", "Bravo", "Charlie", "Delta"], foot_on=(1, 2))
    ids = run(["adopt", "--dir", str(d), "--kind", "deck", "--size", "320x180"], capsys)[1]["slides"]
    run(["open", "--dir", str(d), "--scope", ids[0], "--shared"], capsys)
    css = d / ".pollinate-draft" / "shared.css"
    css.write_text(css.read_text(encoding="utf-8").replace("color:#333", "color:#c00;font-weight:700"),
                   encoding="utf-8")
    code, out = run(["cut", "--dir", str(d), "--formats", "png"], capsys)
    assert code == 0, out
    # the footer is on slides 2 and 3: they look different, though their source did not change
    assert out["render_changed"] == [{"slide": ids[1], "page": 2}, {"slide": ids[2], "page": 3}]
    assert any("look different" in n for n in out["guard"]["notes"])


def test_a_wider_total_moves_nothing_in_the_looks(env, capsys):
    """Unpadded markers: from 9 to 10 slides the total gets wider. The looks take the
    markers out of the layout, so the text beside them does not count as a change."""
    need_browser()
    d = env["tmp"] / "deck"
    src = d / "src"
    src.mkdir(parents=True)
    # left-aligned, so a wider number would push the words after it
    (src / "shared.css").write_text(CSS + ".n{right:auto;left:10px}\n", encoding="utf-8")
    tail = '<p class="n"><span data-slide-total></span> slides in all</p>'
    body = "".join(f"<section>\n  <h2>S{i}</h2>\n  {tail}\n</section>\n" for i in range(9))
    (src / "deck.html").write_text('<!doctype html>\n<html><head><meta charset="utf-8"><title>N</title>\n'
                                   f'<link rel="stylesheet" href="shared.css"></head>\n<body>\n{body}</body></html>\n',
                                   encoding="utf-8")
    ids = run(["adopt", "--dir", str(d), "--kind", "deck", "--size", "320x180"], capsys)[1]["slides"]
    run(["open", "--dir", str(d), "--scope", ids[0]], capsys)
    draft = d / ".pollinate-draft" / "deck.html"
    draft.write_text(draft.read_text(encoding="utf-8").replace("<h2>S0</h2>", "<h2>S0 two</h2>"), encoding="utf-8")
    assert run(["cut", "--dir", str(d), "--formats", "png"], capsys)[0] == 0
    run(["open", "--dir", str(d), "--scope", "", "--add", "1"], capsys)
    draft.write_text(draft.read_text(encoding="utf-8").replace(
        "</body>", f"<section>\n  <h2>S9</h2>\n  {tail}\n</section>\n</body>"), encoding="utf-8")
    code, out = run(["cut", "--dir", str(d), "--formats", "png"], capsys)
    assert code == 0, out
    assert "render_changed" not in out, out


def test_insert_after_an_agent_version_is_not_a_render_change(env, capsys):
    """With looks stored on the base, every cut compares them: an insert moves the slide
    numbers of the later slides, which the looks leave out."""
    need_browser()
    d = _deck(env["tmp"] / "deck", ["Alpha", "Bravo", "Charlie"])
    ids = run(["adopt", "--dir", str(d), "--kind", "deck", "--size", "320x180"], capsys)[1]["slides"]
    _cut_twice(d, capsys, ids)
    run(["open", "--dir", str(d), "--scope", "", "--add", "1"], capsys)
    draft = d / ".pollinate-draft" / "deck.html"
    text = draft.read_text(encoding="utf-8")
    draft.write_text(text.replace("</body>", f"<section>\n  <h2>New</h2>\n  {COUNTER}\n</section>\n</body>"),
                     encoding="utf-8")
    text = draft.read_text(encoding="utf-8")
    first_end = text.index("</section>\n") + len("</section>\n")
    draft.write_text(text[:first_end] + f"<section>\n  <h2>Second</h2>\n  {COUNTER}\n</section>\n"
                     + text[first_end:], encoding="utf-8")
    code, out = run(["open", "--dir", str(d), "--scope", "", "--add", "2"], capsys)
    code, out = run(["cut", "--dir", str(d), "--formats", "png"], capsys)
    assert code == 0, out
    assert "render_changed" not in out, out
