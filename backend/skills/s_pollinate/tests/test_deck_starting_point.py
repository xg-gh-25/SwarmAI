"""The deck starting point: one consistent path from kinds/deck.md to a design system's CSS.

Reads the real documents and CSS on disk (no network, no browser):
  - shared/html-template.md and kinds/deck.md describe the same deck: a <deck-stage> with
    direct <section> slides, shared.css, the inlined deck-stage.js; none of the shared files
    still carries the retired architecture (SlidePresentation, .slide.active toggling, inline
    editing, a Phase 1 Q&A, "do not localize" fonts);
  - viewport-base.css is a usable start of shared.css: a margin reset, the variable contract,
    no slide show/hide;
  - every systems/<id>/design.md has one Theme CSS block that sets the contract in stage
    pixels at or above the craft font floors, and names only Simplified Chinese families its
    own font links load;
  - no system or shared document carries a hard-coded slide counter; the marker is
    the renderer's (work_render SLIDE_NUMBER_ATTR / SLIDE_TOTAL_ATTR) inside the styling span:
    <span data-slide-counter><span data-slide-number="2"></span> / <span data-slide-total="2"></span></span>.
The network and browser half (the links answer, the glyphs are Simplified) is
test_deck_fonts_online.py.
"""
from __future__ import annotations

import html.parser
import re
import sys
import urllib.parse
from pathlib import Path

import pytest
import yaml

SKILL = Path(__file__).resolve().parent.parent
DECK = SKILL / "templates" / "html-deck"
SHARED = DECK / "shared"
SYSTEMS = sorted(p.parent.name for p in (DECK / "systems").glob("*/design.md"))
KIND = SKILL / "kinds" / "deck.md"
sys.path.insert(0, str(SKILL / "scripts"))   # work_render, for the counter marker attributes

# The variables viewport-base.css reads and every Theme CSS sets.
CONTRACT = ("--slide-bg", "--ink", "--ink-muted", "--accent", "--rule",
            "--font-display", "--font-body", "--font-label",
            "--size-display", "--size-title", "--size-subtitle", "--size-body",
            "--size-label", "--size-caption")

# The Simplified Chinese families a design system may name, and where each is loaded.
# "google": a family of Google Fonts' chinese-simplified subset, loaded by a css2 link.
# Otherwise: the one stylesheet URL that serves it. Each one was checked through the
# product's renderer to draw 真 unlike 眞 (a Traditional cut draws them the same) and to
# cover common Simplified-only characters; test_deck_fonts_online.py repeats that check.
SC_FAMILIES = {
    "Noto Sans SC": "google",
    "Noto Serif SC": "google",
    "ZCOOL XiaoWei": "google",
    "ZCOOL KuaiLe": "google",
    "ZCOOL QingKe HuangYou": "google",
    "Ma Shan Zheng": "google",
    "Long Cang": "google",
    "Zhi Mang Xing": "google",
    "Liu Jian Mao Cao": "google",
    "LXGW WenKai": "https://cdn.jsdelivr.net/npm/lxgw-wenkai-webfont@1.7.0/lxgwwenkai-regular.css",
    "Smiley Sans Oblique": "https://cdn.jsdelivr.net/npm/cn-fontsource-smiley-sans-oblique-regular@1.0.1/font.css",
}
# Fonts some systems name on purpose without loading them (kinds/deck.md § Fonts).
SYSTEM_FONTS = {"MS Sans Serif", "Segoe UI", "Tahoma", "Geneva", "Verdana", "Helvetica",
                "Helvetica Neue", "Arial", "Georgia", "Menlo", "Courier New", "Garamond"}
GENERIC = {"serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui",
           "ui-monospace", "ui-serif", "ui-sans-serif", "-apple-system"}
CJK_NAME = re.compile(r"\b(SC|TC|HK|JP|KR|CJK)\b|ZCOOL|LXGW|Ma Shan Zheng|Long Cang|Zhi Mang Xing|"
                      r"Liu Jian Mao Cao|Smiley|Yozai|WenKai")
# Fonts that must not be used: a Traditional cut (draws 真 as 眞), a family Google Fonts
# does not serve, a font with faces that fail to load, and CDN addresses that are gone.
RETIRED_FONTS = ("LXGW WenKai TC", "LXGW+WenKai+TC", "Noto Sans Mono CJK", "Yozai",
                 "chinese-fonts-cdn.deno.dev", "cn-fontsource-lxgw-wen-kai-regular",
                 "cn-fontsource-smiley-sans-oblique/font.min.css")
COUNTER = re.compile(r"NN ?/ ?NN|\b0\d ?/ ?\d\d\b")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _fenced(text: str, lang: str) -> list:
    return re.findall(rf"^```{lang}\n(.*?)\n```", text, re.M | re.S)


def _theme_blocks(text: str) -> list:
    return re.findall(r"^## Theme CSS\s*\n+```css\n(.*?)\n```", text, re.M | re.S)


def _root_vars(css: str) -> dict:
    m = re.search(r":root\s*\{(.*?)\}", css, re.S)
    return dict(re.findall(r"(--[a-z0-9-]+)\s*:\s*([^;]+);", m.group(1))) if m else {}


def _stacks(css: str) -> list:
    """Every font-family list of a block: the --font-* variables and font-family declarations."""
    out = []
    for m in re.finditer(r"(?:--font-[a-z-]+|font-family)\s*:\s*([^;]+);", css):
        fams = [f.strip().strip("'\"") for f in m.group(1).split(",")]
        if not any(f.startswith("var(") for f in fams):
            out.append(fams)
        else:
            out.append([f for f in fams if not f.startswith("var(")])
    return out


def _loading_links(text: str) -> list:
    sec = text[text.index("### Loading"):]
    block = _fenced(sec, "html")[0]
    return [u for u in re.findall(r'<link href="(https://[^"]+)" rel="stylesheet">', block)]


def _google_families(links: list) -> set:
    fams = set()
    for url in links:
        if url.startswith("https://fonts.googleapis.com/css2?"):
            for part in urllib.parse.urlsplit(url).query.split("&"):
                if part.startswith("family="):
                    fams.add(urllib.parse.unquote_plus(part[len("family="):].split(":")[0]))
    return fams


def _px(value: str) -> float:
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)px\s*", value)
    assert m, f"not a stage px size: {value!r}"
    return float(m.group(1))


def _design(slug: str) -> str:
    return _read(DECK / "systems" / slug / "design.md")


# ---------- R1: the template and the kind page describe one deck ----------

class _Sections(html.parser.HTMLParser):
    """Each <section>: its parent tag and attributes; the <deck-stage> attributes."""

    def __init__(self):
        super().__init__()
        self.stack, self.sections, self.stages, self.scripts = [], [], [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "section":
            self.sections.append((self.stack[-1] if self.stack else None, a))
        if tag == "deck-stage":
            self.stages.append(a)
        if tag == "script":
            self.scripts.append(a)
        if tag not in ("meta", "link", "br", "img"):
            self.stack.append(tag)

    def handle_endtag(self, tag):
        while self.stack:
            if self.stack.pop() == tag:
                break


def _template_html() -> str:
    blocks = _fenced(_read(SHARED / "html-template.md"), "html")
    assert len(blocks) == 1, "html-template.md must show exactly one deck.html"
    return blocks[0]


def test_template_matches_kind_page():
    kind = _read(KIND)
    tpl = _template_html()
    # the kind page sends the agent to this template and names the same stage element
    assert "templates/html-deck/shared/html-template.md" in kind
    stage = re.search(r'<deck-stage width="(\d+)" height="(\d+)">', kind)
    assert stage, "kinds/deck.md no longer names the deck stage"
    p = _Sections()
    p.feed(tpl)
    assert p.stages == [{"width": stage.group(1), "height": stage.group(2)}], p.stages
    assert len(p.sections) >= 2
    for parent, attrs in p.sections:
        assert parent == "deck-stage", f"a template slide is not a direct child of deck-stage: {attrs}"
        assert re.fullmatch(r"s-[0-9a-f]{4,8}", attrs.get("data-slide-id", "")), attrs
        assert attrs.get("data-label"), attrs
    ids = [a["data-slide-id"] for _, a in p.sections]
    assert len(ids) == len(set(ids))
    # shared.css as work.py's skeleton links it; the runtime inlined, not loaded
    skeleton = re.search(r"<link rel=\"stylesheet\" href=\"shared\.css\">", _read(SKILL / "scripts" / "work.py"))
    assert skeleton, "work.py's deck skeleton no longer links shared.css"
    assert skeleton.group(0) in tpl
    assert p.scripts == [{}], "deck-stage.js must be inlined in one <script> with no src"
    assert "data-layout=" in tpl and "data-nowrap" in tpl


RETIRED_ARCH = ("SlidePresentation", ".slide.active", "slide.visible", 'class="deck-stage"',
                "Inline Editing", "inline editing", "Phase 1", "Do NOT localize", "localStorage",
                "IntersectionObserver", "scroll-snap", "classList.toggle('active'")


@pytest.mark.parametrize("name", ["html-template.md", "viewport-base.css", "animation-patterns.md"])
def test_shared_files_carry_no_retired_architecture(name):
    text = _read(SHARED / name)
    found = [p for p in RETIRED_ARCH if p in text]
    assert not found, f"shared/{name} still describes the retired deck architecture: {found}"


def test_viewport_base_is_the_start_of_shared_css():
    css = _read(SHARED / "viewport-base.css")
    code = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    reset = re.search(r"\*\s*,\s*\*::before\s*,\s*\*::after\s*\{([^}]*)\}", code)
    assert reset and re.search(r"margin:\s*0", reset.group(1)), "no margin reset on every element"
    assert not re.search(r"\.slide(?![\w-])|\.active(?![\w-])|visibility:\s*hidden|display:\s*none", code), \
        "viewport-base.css shows or hides slides (the deck stage does that)"
    assert not re.search(r"\d(?:vw|vh)\b|clamp\(", code), "stage CSS must use stage px"
    assert "deck-stage > section" in code
    defined = _root_vars(code)
    missing = [v for v in CONTRACT if v not in defined]
    assert not missing, f"viewport-base.css does not define {missing}"
    for name in ("animation-patterns.md",):
        assert "data-deck-active" in _read(SHARED / name)


def test_kind_page_promises_what_design_md_holds():
    kind = _read(KIND)
    para = kind[kind.index("## Pick the idea and its design system"):kind.index("2. Map the brief")]
    assert "Theme CSS" in para and "§ Loading" in para
    assert "font link, theme CSS and layouts" not in kind
    for slug in SYSTEMS:
        text = _design(slug)
        assert len(_theme_blocks(text)) == 1 and "### Loading" in text, slug


# ---------- R2: every system has a usable Theme CSS block ----------

@pytest.mark.parametrize("slug", SYSTEMS)
def test_every_system_has_theme_css(slug):
    text = _design(slug)
    blocks = _theme_blocks(text)
    assert len(blocks) == 1, f"{slug}: expected one '## Theme CSS' css block, found {len(blocks)}"
    css = blocks[0]
    code = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    v = _root_vars(code)
    missing = [k for k in CONTRACT if k not in v]
    assert not missing, f"{slug}: Theme CSS does not set {missing}"
    assert not re.search(r"\d(?:vw|vh)\b|clamp\(|\d\s*rem\b", code), f"{slug}: viewport units in the Theme CSS"
    assert not re.search(r"visibility:\s*hidden|\.active(?![\w-])|\.slide(?![\w-])|display:\s*none", code), \
        f"{slug}: the Theme CSS shows or hides slides"
    s = {k: _px(v[f"--size-{k}"]) for k in ("display", "title", "subtitle", "body", "label", "caption")}
    # the craft font floors (craft_checks DEFAULTS font_canvas_ratio / font_anchor_ratio)
    assert s["body"] >= 28, f"{slug}: body {s['body']}px"
    assert s["label"] >= 20 and s["caption"] >= 20, f"{slug}: label/caption {s}"
    assert s["subtitle"] >= 0.2 * s["display"], f"{slug}: subtitle under 1/5 of the display size"
    assert min(s["label"], s["caption"]) >= 0.15 * s["display"], f"{slug}: label under 0.15 of the display size"
    assert s["body"] >= 0.2 * s["title"], f"{slug}: body under 1/5 of the title size"
    # every variable the block uses is defined (here or in viewport-base.css)
    base = _root_vars(re.sub(r"/\*.*?\*/", "", _read(SHARED / "viewport-base.css"), flags=re.S))
    defined = set(v) | set(base) | set(re.findall(r"(--[a-z0-9-]+)\s*:", code))
    used = set(re.findall(r"var\((--[a-z0-9-]+)", code))
    assert not (used - defined), f"{slug}: Theme CSS uses undefined variables {sorted(used - defined)}"
    # the palette tokens are CSS variables
    fm = yaml.safe_load(text.split("\n---", 1)[0].lstrip("-\n"))
    for name in (fm.get("colors") or {}):
        assert f"--c-{name}" in v, f"{slug}: colour token {name} has no --c-{name}"


# ---------- R3: Chinese families are Simplified and loaded by the system's own links ----------

@pytest.mark.parametrize("slug", SYSTEMS)
def test_cjk_families_are_simplified_and_linked(slug):
    text = _design(slug)
    css = _theme_blocks(text)[0]
    links = _loading_links(text)
    google = _google_families(links)
    assert any(u.startswith("https://fonts.googleapis.com/css2?") for u in links), slug
    for fams in _stacks(css):
        named = [f for f in fams if f not in GENERIC]
        first_generic = next((i for i, f in enumerate(fams) if f in GENERIC), len(fams))
        for i, fam in enumerate(fams):
            if fam in GENERIC:
                continue
            if fam in SC_FAMILIES or CJK_NAME.search(fam):
                assert fam in SC_FAMILIES, f"{slug}: {fam!r} is not a listed Simplified Chinese family"
                where = SC_FAMILIES[fam]
                assert (fam in google) if where == "google" else (where in links), \
                    f"{slug}: {fam!r} is named but its font link is missing from § Loading"
                assert i < first_generic, f"{slug}: {fam!r} comes after a generic family in {fams}"
            elif fam not in SYSTEM_FONTS:
                assert fam in google, f"{slug}: {fam!r} is named but not in the Google Fonts link"
        if named:
            assert named[0] in google or named[0] in SYSTEM_FONTS or named[0] in SC_FAMILIES, (slug, fams)
    # every link is https; a jsDelivr npm package is pinned to an exact version (an
    # unpinned one can change under the font cache, which is keyed by URL)
    for url in links:
        assert url.startswith("https://"), url
        m = re.match(r"https://cdn\.jsdelivr\.net/npm/([^/]+)/", url)
        if m:
            assert re.search(r"@\d+\.\d+\.\d+$", m.group(1)), f"{slug}: unpinned package in {url}"


@pytest.mark.parametrize("slug", SYSTEMS)
def test_no_traditional_or_unserved_cjk_fonts(slug):
    text = _design(slug)
    found = [f for f in RETIRED_FONTS if f in text]
    assert not found, f"{slug}: design.md still names {found}"


# ---------- R5: slide numbers are a marker the deck runtime fills ----------

@pytest.mark.parametrize("path", [f"systems/{s}/design.md" for s in SYSTEMS]
                         + ["shared/html-template.md", "shared/viewport-base.css", "shared/animation-patterns.md"])
def test_no_hard_coded_counters(path):
    text = _read(DECK / path)
    hits = [m.group(0) for m in COUNTER.finditer(text)]
    assert not hits, f"{path}: hard-coded slide counter {hits}"
    assert not re.search(r"<span data-slide-(?:counter|number|total)[^>]*>[^<]", text), \
        f"{path}: a counter marker holds a number"


MARKER = ('<span data-slide-counter><span data-slide-number="2"></span> / '
          '<span data-slide-total="2"></span></span>')


def test_counter_marker_is_the_documented_convention():
    from work_render import SLIDE_NUMBER_ATTR, SLIDE_TOTAL_ATTR
    assert SLIDE_NUMBER_ATTR in MARKER and SLIDE_TOTAL_ATTR in MARKER   # the renderer fills this
    tpl = _read(SHARED / "html-template.md")
    assert MARKER in tpl
    assert "[data-slide-counter]" in _read(SHARED / "viewport-base.css")
    for slug in SYSTEMS:
        assert MARKER in _design(slug), slug


# ---------- the template teaches several layouts, each with its CSS in one place ----------

# The content layouts the template teaches (viewport-base.css § 5, kinds/deck.md § Layouts).
LAYOUTS = ("statement", "split", "steps", "compare", "quote", "metric", "cards")
SPARSE = ("cover", "section", "closing")


def _layout_rules(css: str) -> set:
    code = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return set(re.findall(r'\[data-layout="([a-z-]+)"\]', code))


def test_template_teaches_layouts():
    tpl = _template_html()
    p = _Sections()
    p.feed(tpl)
    used = [a.get("data-layout") for _, a in p.sections]
    assert all(used), f"every template slide names its layout: {used}"
    content = [u for u in used if u not in SPARSE]
    assert set(content) == set(LAYOUTS), f"the template shows {sorted(set(content))}, not {LAYOUTS}"
    assert content.count("cards") == 1, "cards is one layout among several, not the default"
    # each layout's CSS lives in viewport-base.css and nowhere else
    base = _read(SHARED / "viewport-base.css")
    rules = _layout_rules(base)
    missing = [L for L in LAYOUTS if L not in rules and not (L == "cards" and "deck-stage .cards" in base)]
    assert not missing, f"viewport-base.css has no rules for {missing}"
    for slug in SYSTEMS:
        css = _theme_blocks(_design(slug))[0]
        assert not _layout_rules(css), f"{slug}: a Theme CSS restyles a layout (data-layout rules belong in viewport-base.css)"
    slide_css = "\n".join(_fenced(_read(SHARED / "html-template.md"), "css"))
    assert not _layout_rules(slide_css), "html-template.md's slide CSS redefines a layout"
    # kinds/deck.md says when each one fits, and sends the agent to the template for them
    kind = _read(KIND)
    sec = kind[kind.index("## Layouts"):kind.index("## Slide craft")]
    for L in LAYOUTS:
        assert re.search(rf"^- `{L}`: \S", sec, re.M), f"kinds/deck.md § Layouts does not say when `{L}` fits"
    assert "html-template.md" in sec and "viewport-base.css" in sec
    # every slide counter in the template is the documented marker (its attribute values are
    # the digit count, not the slide's position)
    counters = re.findall(r"<span data-slide-counter>.*?</span></span>", tpl)
    assert counters and all(c == MARKER for c in counters), set(counters) - {MARKER}


def _visible_text(fragment: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", fragment)).strip()


def test_template_slides_carry_real_content():
    """Each content slide of the template is a whole slide of text, not a title over empty
    boxes: no placeholder wording, and its text outside the title runs to several lines."""
    tpl = _template_html()
    slides = re.findall(r'<section [^>]*data-layout="([a-z-]+)"[^>]*>(.*?)</section>', tpl, re.S)
    assert len(slides) >= len(LAYOUTS) + 2
    for layout, body in slides:
        text = _visible_text(body)
        assert not re.search(r"lorem|ipsum|placeholder|TODO|\.\.\.|…", text, re.I), (layout, text[:80])
        if layout in SPARSE:
            continue
        rest = _visible_text(re.sub(r"<h2.*?</h2>", "", body, flags=re.S))
        assert len(rest) >= 140, f"the {layout} example has only {len(rest)} characters besides its title"


def test_template_lang_line_matches_init():
    """The template says what work.py init writes into <html lang>, not the old fixed `en`."""
    work = _read(SKILL / "scripts" / "work.py")
    assert re.search(r'replace\(\'<html lang="en">\', f\'<html lang="\{lang_of\(args\.title\)\}">\'\)', work), \
        "work.py init no longer writes lang from the title; update html-template.md's Language line"
    tpl = _read(SHARED / "html-template.md")
    lang = tpl[tpl.index("- **Language.**"):]
    lang = lang[:lang.index("\n- **", 5)]
    assert "skeleton writes `en`" not in lang
    assert "init" in lang and "from the title" in lang, lang


def test_metric_number_and_breakdown_take_the_spare_height():
    """The metric grid's free row (1fr) is the one the number and the breakdown sit on, so the
    slide's spare height spreads them, not the space under the title."""
    code = re.sub(r"/\*.*?\*/", "", _read(SHARED / "viewport-base.css"), flags=re.S)
    rules = {sel.strip(): body for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", code)}
    base = 'deck-stage > section[data-layout="metric"]'
    rows = re.search(r"grid-template-rows:\s*([^;]+);", rules[base]).group(1).split()
    for part in (".figure-block", ".breakdown"):
        row = int(re.search(r"grid-row:\s*(\d+)", rules[f"{base} > {part}"]).group(1))
        assert rows[row - 1] == "1fr", f"{part} sits on row {row} ({rows[row - 1]}) of {rows}"
    for part, row in (("h2", 2), (".slide-foot", 4)):
        assert re.search(rf"grid-row:\s*{row}\b", rules[f"{base} > {part}"]), part


# ---------- the cards row, the gallery and the language line say one thing ----------

def _rules_of(css: str) -> list:
    code = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return [(sel.strip(), body) for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", code)]


def test_cards_row_sizes_to_its_content():
    """From the third trial: a row of 3-5 cards took the slide's leftover height (flex: 1, rows
    of 1fr), so each card was stretched and showed a 100-160px empty band under its text. The
    row is as tall as its content: no flex growth, no fr row, rows aligned to the start."""
    rules = [(s, b) for s, b in _rules_of(_read(SHARED / "viewport-base.css"))
             if re.fullmatch(r"deck-stage \.cards", s)]
    assert rules, "viewport-base.css has no deck-stage .cards rule"
    body = " ".join(b for _, b in rules)
    assert not re.search(r"(?<![-\w])flex(?:-grow)?\s*:\s*[1-9]", body), body
    rows = re.findall(r"grid-template-rows\s*:\s*([^;]+);", body)
    assert rows and not any("fr" in r for r in rows), rows
    assert re.search(r"align-content\s*:\s*start", body), body
    cards = " ".join(b for s, b in _rules_of(_read(SHARED / "viewport-base.css")) if ".card" in s)
    assert not re.search(r"align-self\s*:\s*end", cards), "a card part is pushed down a stretched row"


def test_gallery_rides_in_the_one_ask():
    """kinds/deck.md's three ideas and the brief's "ask at most once" agree: the pick rides in the
    brief's one message, or is decided and shown when there is nothing to ask; never a second
    question."""
    kind = _read(KIND)
    sec = kind[kind.index("## Pick the idea and its design system"):kind.index("## Write the source")]
    flat = " ".join(sec.split())
    assert "Ask at most once" in flat and "never a second round" in flat
    assert "take the first idea" in flat and "no second question" in flat
    for stale in ("When the person picks", "ask after each batch", "If the person does not want to choose"):
        assert stale not in flat, stale
    brief = " ".join(_read(SKILL / "cards" / "brief.md").split())
    assert "Ask the person **once**" in brief and "the one message of step 2" in brief
    assert "(kinds/deck.md § Pick the idea and its design system)" in brief
    rules = " ".join(_read(SKILL / "INSTRUCTIONS.md").split())
    assert "**Ask at most once.**" in rules


def test_cjk_lang_comment_matches_init():
    """viewport-base.css names the lang value work.py init writes for a Chinese title."""
    sys.path.insert(0, str(SKILL / "scripts"))
    import work
    lang = work.lang_of("AI 辅助编码的正确用法")
    base = _read(SHARED / "viewport-base.css")
    named = set(re.findall(r'<html lang="([^"]+)"', base))
    assert named == {lang}, (named, lang)
    tpl = _read(SHARED / "html-template.md")
    assert f'lang="{lang}"' in tpl and "zh-CN" not in tpl + base
