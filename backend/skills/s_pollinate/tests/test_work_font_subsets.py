"""deck.html inlines only the font faces whose unicode-range the deck uses.

From a clean-room trial: a 10-slide Chinese deck's deck.html was 36.8 MB, because every
subset of every CJK weight the web-font CSS lists was inlined. A face whose range covers
no character of the deck is never used to draw, so it is left out (a 12-slide Chinese
deck with three Noto Sans SC weights: 18.7 MB before, 2.9 MB after).

Real scripts and browser; the test's own font server (no network).
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_work_common import FONT, env, need_browser, run, work_render  # noqa: E402

__all__ = ["env"]

CSS_URL = "https://fonts.example.test/css2?family=Pollinate+Split"


def _serve(monkeypatch):
    css = ("@font-face{font-family:'Split';src:url(/latin.ttf) format('truetype');unicode-range:U+0000-00FF}\n"
           "@font-face{font-family:'Split';src:url(/han-a.ttf) format('truetype');unicode-range:U+4E00-4E0F,U+4E8C}\n"
           "@font-face{font-family:'Split';src:url(/han-b.ttf) format('truetype');unicode-range:U+9F??}\n"
           "@font-face{font-family:'Split';src:url(/any.ttf) format('truetype')}\n")
    calls = []

    def fake(url):
        calls.append(url)
        if url == CSS_URL:
            return css.encode()
        if url.endswith(".ttf"):
            return FONT
        raise work_render.FetchError(f"no {url}")
    monkeypatch.setattr(work_render, "http_get", fake)
    return calls


def test_only_the_used_subsets_are_inlined(env, capsys, monkeypatch):
    need_browser()
    _serve(monkeypatch)
    d = env["tmp"] / "deck"
    (d / "src").mkdir(parents=True)
    (d / "src" / "deck.html").write_text(
        '<!doctype html><html lang="zh"><head><meta charset="utf-8"><title>中文</title>'
        f'<link href="{CSS_URL}" rel="stylesheet">'
        "<style>section{width:320px;height:180px;font-family:'Split',sans-serif}</style></head><body>"
        "<section><h2>一二 slides</h2></section></body></html>", encoding="utf-8")
    run(["adopt", "--dir", str(d), "--kind", "deck", "--size", "320x180"], capsys)
    run(["open", "--dir", str(d), "--scope", ""], capsys)
    code, out = run(["cut", "--dir", str(d), "--formats", "html,png"], capsys)
    assert code == 0, out
    html = (d / "out" / "deck.html").read_text(encoding="utf-8")
    assert "U+0000-00FF" in html and "U+4E00-4E0F" in html     # Latin and the subset with 一 and 二
    assert "U+9F??" not in html                                # no character of the deck in it
    assert html.count("data:font/ttf;base64,") == 3            # latin, han-a, and the face with no range


def test_characters_written_as_escapes_keep_their_faces(env, capsys, monkeypatch, tmp_path):
    """An HTML character reference, a CSS escape or a JavaScript escape still draws its
    character: the face that covers it stays."""
    src = tmp_path / "w"
    src.mkdir()
    (src / "deck.html").write_text('<p>&#x9F00;</p><link rel="stylesheet" href="a.css">', encoding="utf-8")
    (src / "a.css").write_text('p::after{content:"\\4E8C"}', encoding="utf-8")
    pts = work_render.used_code_points(src, src / "deck.html", (src / "deck.html").read_text(encoding="utf-8"))
    assert 0x9F00 in pts and 0x4E8C in pts
    assert 0x1F600 in work_render.used_code_points(src, src / "deck.html", "s='\\u{1F600}'")
    # a character above U+FFFF as a UTF-16 pair, and a named reference
    pair = work_render.used_code_points(src, src / "deck.html", "s='\\ud840\\udc00' &mdash;")
    assert 0x20000 in pair and 0x2014 in pair


def test_drop_unused_faces_reads_ranges_and_wildcards():
    css = ("@font-face{font-family:a;unicode-range:U+26??}"
           "@font-face{font-family:b;unicode-range: U+30-39 , U+4E00}"
           "@font-face{font-family:c}")
    points = sorted(map(ord, "☃"))           # U+2603
    out = work_render.drop_unused_faces(css, points)
    assert "font-family:a" in out and "font-family:b" not in out and "font-family:c" in out
