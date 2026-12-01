"""The design systems' fonts through the product's own font path, and a deck from the template.

Needs the network (Google Fonts, jsDelivr) and, for the glyph and render tests, the pinned
browser runtime; marked slow, and skipped when either is missing unless
POLLINATE_REQUIRE_NETWORK=1 (then a missing one fails). Run on demand:
  python -m pytest skills/s_pollinate/tests/test_deck_fonts_online.py -m slow
  - every font link of every system answers through work_render.http_get (the fetcher the
    renderer uses), and every family it asks for comes back with @font-face rules; each
    Simplified Chinese family covers a sample of Simplified-only characters;
  - each listed Simplified family, loaded through the renderer's Inliner into the pinned
    Chromium, draws 真 differently from 眞 (a Traditional cut such as LXGW WenKai TC draws
    them the same: the negative control) and draws the sample itself, with no face failing;
  - a deck built from shared/html-template.md with a professional system and a Chinese title
    cuts with work.py with no failed check;
  - the template as it stands cuts with no failed check, one PNG per slide, in every design
    system: the first cut of a new deck passes whichever system the person picks.
"""
from __future__ import annotations

import json
import os
import re
import socket
import sys
import tempfile
import urllib.parse
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_deck_starting_point import (  # noqa: E402
    DECK, SC_FAMILIES, SHARED, SYSTEMS, _design, _fenced, _loading_links, _template_html,
    _theme_blocks,
)
from test_work_common import browser_problem, work, work_render  # noqa: E402

pytestmark = pytest.mark.slow
# Characters whose Simplified form has its own code point (这 vs 這, 们 vs 們 ...).
SIMPLIFIED_ONLY = "这们说时发会对过为学国个来"
GOOGLE = "https://fonts.googleapis.com/css2?family="


def _require(problem):
    if problem:
        if os.environ.get("POLLINATE_REQUIRE_NETWORK") == "1":
            pytest.fail(problem)
        pytest.skip(problem)


def _network_problem():
    for host in ("fonts.googleapis.com", "cdn.jsdelivr.net"):
        try:
            socket.create_connection((host, 443), timeout=5).close()
        except OSError as exc:
            return f"{host} is not reachable: {exc}"
    return None


def _faces(css: str) -> dict:
    """family -> the code points its @font-face rules cover."""
    out: dict = {}
    for face in re.findall(r"@font-face\s*\{(.*?)\}", css, re.S):
        fam = re.search(r"font-family:\s*['\"]?([^;'\"]+)", face)
        if not fam:
            continue
        cover = out.setdefault(fam.group(1).strip(), set())
        rng = re.search(r"unicode-range:\s*([^;]+);", face)
        if not rng:
            cover.add(None)              # no unicode-range: the face covers everything it has
            continue
        for part in rng.group(1).split(","):
            lo, _, hi = part.strip()[2:].partition("-")
            lo = lo.replace("?", "0")
            hi = (hi or part.strip()[2:]).replace("?", "F")
            cover.add((int(lo, 16), int(hi, 16)))
    return out


def _covers(ranges: set, ch: str) -> bool:
    cp = ord(ch)
    return None in ranges or any(r and r[0] <= cp <= r[1] for r in ranges)


def _families_of(url: str) -> list:
    if not url.startswith("https://fonts.googleapis.com/css2?"):
        return [f for f, where in SC_FAMILIES.items() if where == url]
    return [urllib.parse.unquote_plus(p[len("family="):].split(":")[0])
            for p in urllib.parse.urlsplit(url).query.split("&") if p.startswith("family=")]


@pytest.mark.parametrize("slug", SYSTEMS)
def test_system_font_links_load(slug):
    _require(_network_problem())
    for url in _loading_links(_design(slug)):
        css = work_render.http_get(url).decode("utf-8", "replace")
        faces = _faces(css)
        for fam in _families_of(url):
            assert fam in faces, f"{slug}: {url} returns no @font-face for {fam!r}"
            if fam in SC_FAMILIES:
                missing = [c for c in SIMPLIFIED_ONLY if not _covers(faces[fam], c)]
                assert not missing, f"{slug}: {fam} does not cover {''.join(missing)}"


GLYPH_JS = r"""
async (fams) => {
  const out = {};
  const draw = (font, ch) => { const c = document.createElement('canvas'); c.width = 96; c.height = 96;
    const x = c.getContext('2d'); x.fillStyle = '#fff'; x.fillRect(0, 0, 96, 96); x.fillStyle = '#000';
    x.font = font; x.textBaseline = 'top'; x.fillText(ch, 8, 8); return x.getImageData(0, 0, 96, 96).data; };
  const diff = (a, b) => { let n = 0; for (let i = 0; i < a.length; i += 4) if (Math.abs(a[i] - b[i]) > 64) n++;
    return n / (a.length / 4); };
  for (const f of fams) {
    const spec = `64px "${f}"`;
    try { await document.fonts.load(spec, '真眞' + SAMPLE); } catch (e) {}
    const own = {};
    // drawn by the family itself: the same pixels whichever generic it would fall back to
    for (const ch of '真' + SAMPLE) own[ch] = diff(draw(`${spec}, serif`, ch), draw(`${spec}, monospace`, ch)) < 0.002;
    out[f] = { own, trad: diff(draw(`${spec}, serif`, '真'), draw(`${spec}, serif`, '眞')) };
  }
  return out;
}
"""


def _glyphs(families: dict) -> tuple:
    """Load families ({name: stylesheet url}) through the Inliner; measure them in Chromium."""
    links = "".join(f'<link rel="stylesheet" href="{u}">' for u in dict.fromkeys(families.values()))
    page = f'<!doctype html><html><head><meta charset="utf-8">{links}</head><body><p>真眞</p></body></html>'
    d = Path(tempfile.mkdtemp(prefix="pollinate-glyphs-"))
    findings: list = []
    page = work_render.Inliner(d, findings).html(page, d)
    (d / "g.html").write_text(page, encoding="utf-8")
    b = work_render._Browser()
    try:
        url = (d / "g.html").resolve().as_uri()
        pg = b.open(800, 400, url, {url})
        failed = pg.evaluate(work_render._SETTLE_JS)
        res = pg.evaluate(GLYPH_JS.replace("SAMPLE", json.dumps(SIMPLIFIED_ONLY)), list(families))
        pg.close()
        b.close()
    finally:
        b._stop(kill=True)
    return findings, failed, res


def _url_of(fam: str) -> str:
    where = SC_FAMILIES[fam]
    return GOOGLE + fam.replace(" ", "+") + "&display=swap" if where == "google" else where


def test_simplified_families_draw_simplified_forms():
    _require(_network_problem() or browser_problem())
    used = sorted({f for s in SYSTEMS for f in SC_FAMILIES if f"'{f}'" in _theme_blocks(_design(s))[0]})
    fams = {f: _url_of(f) for f in used}
    fams["LXGW WenKai TC"] = GOOGLE + "LXGW+WenKai+TC&display=swap"   # negative control
    findings, failed, res = _glyphs(fams)
    assert not findings, findings
    assert not failed, f"font faces failed to load: {failed}"
    assert res["LXGW WenKai TC"]["trad"] < 0.01, "control: a Traditional cut should draw 真 as 眞"
    for fam in used:
        r = res[fam]
        assert r["trad"] > 0.02, f"{fam} draws 真 like 眞 (Traditional form)"
        missing = [c for c, ok in r["own"].items() if not ok]
        assert not missing, f"{fam} does not draw {''.join(missing)} itself"


def _sample_deck(slug: str, title_html: str | None = None) -> tuple:
    """src/deck.html and src/shared.css built as html-template.md says, for one system: its font
    links, viewport-base.css, the system's Theme CSS and the template's own slide CSS. With
    ``title_html`` the cover title is replaced."""
    tpl = _template_html()
    text = _design(slug)
    links = "\n".join(f'<link rel="stylesheet" href="{u}">' for u in _loading_links(text))
    tpl = re.sub(r'<link rel="stylesheet" href="https://fonts\.googleapis\.com/css2\?family=\.\.\.&display=swap">',
                 links, tpl)
    if title_html is not None:
        tpl = re.sub(r"<h1 data-nowrap>.*?</h1>", f"<h1 data-nowrap>{title_html}</h1>", tpl, count=1)
    tpl = tpl.replace("/* shared/deck-stage.js, pasted here whole (no external src) */",
                      (SHARED / "deck-stage.js").read_text(encoding="utf-8"))
    slide_css = _fenced((SHARED / "html-template.md").read_text(encoding="utf-8"), "css")
    assert len(slide_css) == 1, "html-template.md must show exactly one slide CSS block"
    css = "\n".join([(SHARED / "viewport-base.css").read_text(encoding="utf-8"), _theme_blocks(text)[0],
                     slide_css[0]]) + "\n"
    return tpl, css


def _cut_template(slug, title_html, formats, tmp_path, monkeypatch, capsys, edit=None) -> tuple:
    """Init a deck work with ``slug``, write the template deck (through ``edit``, when given)
    into it and cut it.
    Returns (exit code, the fail-level findings, the slide PNGs, the deck html, the work dir).
    A cut that fails lists its findings under failed_checks; one that passes under findings."""
    _require(_network_problem() or browser_problem())
    monkeypatch.setenv("SWARM_WORKSPACE", str(tmp_path / "ws"))
    monkeypatch.delenv("SWARM_APP_SESSION_ID", raising=False)
    monkeypatch.setenv("POLLINATE_BRAND_FILE", str(tmp_path / "brand.yaml"))
    d = tmp_path / "deck"
    assert work.main(["init", "--dir", str(d), "--kind", "deck", "--title", "Sample", "--style", slug]) == 0
    html_text, css = _sample_deck(slug, title_html)
    if edit:
        html_text = edit(html_text)
    (d / "src" / "deck.html").write_text(html_text, encoding="utf-8")
    (d / "src" / "shared.css").write_text(css, encoding="utf-8")
    capsys.readouterr()
    code = work.main(["cut", "--dir", str(d), "--formats", formats])
    out = capsys.readouterr().out
    res = json.loads(out) if out.strip() else {}
    fails = [f for f in res.get("findings", []) + res.get("failed_checks", []) if f.get("level") == "fail"]
    if code != 0 and not fails:
        fails = [{"check": "cut", "msg": out[-2000:]}]
    slides = sorted((d / "out" / "slides").glob("*.png"))
    keep = os.environ.get("POLLINATE_SAMPLE_OUT")
    if keep:                      # for a person to look at the contact sheet
        import shutil
        if (d / "out").is_dir():
            shutil.copytree(d / "out", Path(keep) / slug, dirs_exist_ok=True)
        for sheet in (d / "review").rglob("sheet.jpg"):
            shutil.copyfile(sheet, Path(keep) / f"{slug}-sheet.jpg")
    return code, fails, slides, html_text, d


def _findings_text(fails: list) -> str:
    return "\n".join(f"{f.get('slide', '')} {f.get('check')}: {f.get('msg')} | {f.get('where', '')}" for f in fails)


@pytest.mark.parametrize("slug,title", [("blue-professional", "AI 辅助编码的正确用法"),
                                         ("editorial-forest", "真正的工程判断")])
def test_template_deck_cuts_clean(slug, title, tmp_path, monkeypatch, capsys):
    code, fails, slides, html_text, _ = _cut_template(slug, title, "html,pdf,png", tmp_path, monkeypatch, capsys)
    assert code == 0 and not fails, _findings_text(fails)
    # one PNG per template slide (the inlined deck-stage.js shows <section> in a comment)
    assert len(slides) == html_text.count("<section data-slide-id=")
    # the deck stage's controls (drawn bottom centre) are not in a captured slide
    from PIL import Image
    for png in slides:
        img = Image.open(png).convert("L")
        w, h = img.size
        strip = img.crop((w // 2 - 80, h - 50, w // 2 + 80, h - 20))
        assert strip.getextrema()[0] > 60, f"{png.name}: the deck-stage controls overlay is in the slide"


@pytest.mark.parametrize("slug", SYSTEMS)
def test_template_cuts_clean_in_every_system(slug, tmp_path, monkeypatch, capsys):
    """The template a new deck copies passes its first cut in whichever system is picked: no
    fail-level finding (fill, font_floor, nowrap, overlap, safe_area, local_file ...) and one PNG
    per template slide."""
    code, fails, slides, html_text, _ = _cut_template(slug, None, "png", tmp_path, monkeypatch, capsys)
    assert code == 0 and not fails, f"{slug}: the template does not cut clean\n{_findings_text(fails)}"
    assert len(slides) == html_text.count("<section data-slide-id="), f"{slug}: {len(slides)} PNGs"


FOUR_CARDS = "".join(
    f'<div class="card"><p class="card-figure">{fig}</p><h3>{head}</h3><p>{line}</p>'
    f'<p class="caption">{owner}</p></div>'
    for fig, head, line, owner in [("2+ days", "Default", "Every change over two days starts with a design.", "Engineering leads"),
                                   ("2 h", "Rota", "One reviewer from another team, each week.", "Team managers"),
                                   ("Q1", "Measure", "Rework, time to merge and review hours.", "Analytics"),
                                   ("Q2", "Report", "The results go to the engineering leads.", "Platform")])


def _four_cards(html_text: str) -> str:
    """The template with four cards on its cards slide (kinds/deck.md allows two to four),
    each short enough that the slide stays under the density cap and long enough to fill its
    card: cards take their content's height, so four one-line cards leave the slide half empty
    (the fill check says so)."""
    m = re.search(r'(<div class="cards">)(.*?)(\n    </div>\n    <footer)', html_text, re.S)
    assert m and m.group(2).count('<div class="card">') == 3
    return html_text[:m.start(2)] + FOUR_CARDS + html_text[m.end(2):]


@pytest.mark.parametrize("slug", ["8-bit-orbit", "blue-professional", "cobalt-grid", "long-table", "raw-grid"])
def test_template_four_cards_cut_clean(slug, tmp_path, monkeypatch, capsys):
    """Four cards sit in one row, four columns of the same height whose parts line up, and the
    slide still cuts clean."""
    code, fails, slides, html_text, d = _cut_template(slug, None, "png", tmp_path, monkeypatch, capsys,
                                                      edit=_four_cards)
    assert code == 0 and not fails, f"{slug}: four cards do not cut clean\n{_findings_text(fails)}"
    measure = max(d.rglob("measure.json"), key=lambda q: q.stat().st_mtime)
    data = json.loads(measure.read_text(encoding="utf-8"))
    slide = next(sl for sl in data["slides"] if sl["slide"] == "s-e5f6")
    cards = [b["box"] for b in slide["boxes"] if b["text"].startswith(("2+ days", "2 h", "Q1", "Q2"))]
    assert len(cards) == 4, slide["boxes"]
    assert len({round(c[1]) for c in cards}) == 1 and len({round(c[3]) for c in cards}) == 1, cards
    heads = sorted((t["box"] for t in slide["texts"] if t["text"] in ("Default", "Rota", "Measure", "Report")),
                   key=lambda b: b[0])
    assert len(heads) == 4 and max(h[1] for h in heads) - min(h[1] for h in heads) <= 2, heads


def _three_part_cards(html_text: str) -> str:
    """The template's cards without their sentence: a figure, a heading and a last line."""
    out = re.sub(r'(<div class="card"><p class="card-figure">[^<]*</p><h3>[^<]*</h3>)<p>[^<]*</p>', r"\1",
                 html_text)
    assert out.count('<div class="card">') == 3 and out != html_text
    return out


def test_template_card_of_three_parts_keeps_its_last_line_at_the_foot(tmp_path, monkeypatch, capsys):
    """Only a card of the four parts takes the shared rows; a card of three keeps the flex column,
    so its last line still sits at the card's foot (the cut itself may judge it too empty)."""
    _, _, _, _, d = _cut_template("blue-professional", None, "png", tmp_path, monkeypatch, capsys,
                                  edit=_three_part_cards)
    measure = max(d.rglob("measure.json"), key=lambda q: q.stat().st_mtime)
    slide = next(sl for sl in json.loads(measure.read_text(encoding="utf-8"))["slides"] if sl["slide"] == "s-e5f6")
    cards = [b["box"] for b in slide["boxes"] if b["text"].startswith(("2+ days", "2 h a week", "Q1"))]
    lasts = [t["box"] for t in slide["texts"] if t["text"].startswith(("Decision:", "Owner:"))]
    assert len(cards) == 3 and len(lasts) == 3, (cards, lasts)
    for card, last in zip(sorted(cards), sorted(lasts)):
        gap = (card[1] + card[3]) - (last[1] + last[3])
        assert 0 <= gap <= 60, f"the last line is {gap:.0f}px above its card's foot: {last} in {card}"


ZH_CARDS = {
    3: [("01", "先说清问题", "把需求、约束和不做什么写成三五行，再交给 AI。", "负责人：作者"),
        ("02", "给足上下文", "贴上相关代码、接口和报错，不要让它凭空猜。", "来源：团队实践"),
        ("03", "小步提问", "一次只要一个函数或一处修改，便于逐段审查。", "来源：评审记录")],
    5: [("1", "密钥", "不要把密钥贴进对话。", "安全"), ("2", "生产数据", "不要上传客户数据。", "合规"),
        ("3", "架构决定", "方案由人来定夺。", "评审"), ("4", "安全检查", "不要放宽权限检查。", "安全"),
        ("5", "最终负责", "提交的人负责到底。", "作者")],
}


def _zh_cards(n):
    def edit(html_text: str) -> str:
        m = re.search(r'(<div class="cards">)(.*?)(\n    </div>\n    <footer)', html_text, re.S)
        cards = "".join(f'<div class="card"><p class="card-figure">{f}</p><h3>{h}</h3><p>{s}</p>'
                        f'<p class="caption">{c}</p></div>' for f, h, s, c in ZH_CARDS[n])
        out = html_text[:m.start(2)] + cards + html_text[m.end(2):]
        return out.replace('<html lang="en">', '<html lang="zh">')
    return edit


@pytest.mark.parametrize("n", [3, 5])
def test_cards_size_to_their_content(n, tmp_path, monkeypatch, capsys):
    """From the third trial: a row of 3-5 Chinese cards in blue-professional was stretched to
    the slide's leftover height, each card 618px tall with a 106-173px empty band (17-28 %).
    Cards now take their content's height: the largest empty band of each is its padding and a
    gap or so, under 15 % of the card and under 72px."""
    code, fails, _slides, _html, d = _cut_template("blue-professional", None, "png", tmp_path, monkeypatch,
                                                   capsys, edit=_zh_cards(n))
    measure = max(d.rglob("measure.json"), key=lambda q: q.stat().st_mtime)
    slide = next(sl for sl in json.loads(measure.read_text(encoding="utf-8"))["slides"] if sl["slide"] == "s-e5f6")
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    import craft_checks as cc
    s = cc._Slide(slide, 1920, 1080, cc.merge_config(None))
    _content, cards = s.seen()
    assert len(cards) == n, [c[1] for c in cards]
    bands = [(cc._largest_band(box, inner)[1], box[3], text) for box, text, inner in cards]
    for band, height, text in bands:
        assert band < 0.15 * height and band < 72, f"{text!r}: an empty band of {band:.0f}px in {height:.0f}px"
    assert code == 0 and not fails, _findings_text(fails)
