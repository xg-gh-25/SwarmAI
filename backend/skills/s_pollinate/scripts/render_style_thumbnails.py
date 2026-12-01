#!/usr/bin/env python3
"""Draw the style thumbnails of the chat gallery: one 1280x720 PNG per deck design system.

Each thumbnail is the system's own Theme CSS (systems/<id>/design.md § Theme CSS) on top of
shared/viewport-base.css, drawn on the deck stage with one neutral sample cover, so every
picture shows the system's own colours (--slide-bg, --ink, --accent) and its own display and
body fonts, and the 34 compare fairly. Fonts: the Latin families of the system's own Google
Fonts link (its Chinese families are left out: the sample is Latin, and a CJK family is
hundreds of font files), downloaded once into the Pollinate font cache and inlined
(work_render.Inliner). Screenshot with the renderer's browser (work_render: the pinned
Chromium of SwarmAI's browser runtime, every network request blocked)
→ Knowledge/assets/deck-styles/<slug>.png.

A Chinese brief gets Chinese thumbnails (--lang zh): the same cover with one more line in
Chinese, set in the system's own Simplified Chinese family (its whole font link, CJK families
included; only the faces the line draws are inlined), drawn to <slug>.zh.png. The person then
sees how the system sets their language, not only Latin.

Usage: render_style_thumbnails.py [--only <slug>,<slug>] [--force] [--lang zh]
  --only   draw just these systems (the recommender's make_thumbnails names the missing ones)
  --force  redraw even when a system's inputs did not change
  --lang   zh: the Chinese thumbnails (<slug>.zh.png); default: the Latin ones (<slug>.png)

Exit 1 when a design.md has no usable Theme CSS block (or --only names an unknown system),
2 when the browser cannot run or a browser request fails.
Idempotent: a thumbnail whose inputs (Theme CSS, font link, base files) are unchanged since
the last run is not redrawn (headless font rendering is not byte-deterministic, so the inputs
are compared, not the pixels).
"""
import hashlib
import html as _html
import json
import os
import re
import sys
import urllib.parse
from pathlib import Path


def _swarmws() -> Path:
    """The SwarmWS root, resolved exactly as backend config.get_swarmws (a skill script
    cannot import backend config): SWARM_WORKSPACE, then SWARMWS, then
    $SWARM_DATA_DIR/SwarmWS, then ~/.swarm-ai/SwarmWS."""
    for var in ("SWARM_WORKSPACE", "SWARMWS"):
        value = os.environ.get(var, "").strip()
        if value:
            return Path(os.path.expanduser(value))
    return Path(os.environ.get("SWARM_DATA_DIR") or Path.home() / ".swarm-ai") / "SwarmWS"


DECK = Path(__file__).resolve().parent.parent / "templates" / "html-deck"
SYSTEMS = DECK / "systems"
OUT = _swarmws() / "Knowledge" / "assets" / "deck-styles"
_GOOGLE_CSS2 = re.compile(r'https://fonts\.googleapis\.com/css2\?[^"\s<>]+')
_THEME_BLOCK = re.compile(r"^## Theme CSS\s*\n+```css\n(.*?)\n```", re.M | re.S)
_ROOT_RULE = re.compile(r":root\s*\{(.*?)\}", re.S)
_DECL = re.compile(r"(--[a-z0-9-]+)\s*:\s*([^;]+);")
# Families whose name marks them as Chinese, Japanese or Korean: left out of the thumbnail link.
_CJK_NAME = re.compile(r"\b(SC|TC|HK|JP|KR|CJK)\b|ZCOOL|Ma Shan Zheng|Long Cang|Zhi Mang Xing|"
                       r"Liu Jian Mao Cao|LXGW|Smiley")


class ThemeError(Exception):
    """A design.md has no usable Theme CSS block."""


def systems() -> list:
    return sorted(p.parent.name for p in SYSTEMS.glob("*/design.md"))


def design_text(slug: str) -> str:
    return (SYSTEMS / slug / "design.md").read_text(encoding="utf-8")


def theme_css(slug: str, text: str = None) -> str:
    """The Theme CSS block of a system's design.md (raises ThemeError when absent)."""
    m = _THEME_BLOCK.search(text if text is not None else design_text(slug))
    if not m or not _ROOT_RULE.search(m.group(1)):
        raise ThemeError(f"{slug}: design.md has no '## Theme CSS' block with a :root rule")
    return m.group(1) + "\n"


def theme_vars(css: str) -> dict:
    """The custom properties of the block's first :root rule, var(--x) references resolved."""
    raw = dict(_DECL.findall(_ROOT_RULE.search(css).group(1)))

    def resolve(value, depth=0):
        m = re.fullmatch(r"\s*var\((--[a-z0-9-]+)\)\s*", value)
        if m and depth < 8 and m.group(1) in raw:
            return resolve(raw[m.group(1)], depth + 1)
        return value.strip()

    return {k: resolve(v) for k, v in raw.items()}


def first_family(stack: str) -> str:
    return stack.split(",")[0].strip().strip("'\"")


def theme_inputs(slug: str) -> dict:
    """What a thumbnail shows of a system: its slide colour, ink, accent and fonts."""
    v = theme_vars(theme_css(slug))
    missing = [k for k in ("--slide-bg", "--ink", "--accent", "--font-display", "--font-body") if k not in v]
    if missing:
        raise ThemeError(f"{slug}: Theme CSS does not set {', '.join(missing)}")
    return {"bg": v["--slide-bg"], "ink": v["--ink"], "accent": v["--accent"],
            "display": first_family(v["--font-display"]), "body": first_family(v["--font-body"])}


def latin_link(slug: str, text: str = None) -> str:
    """The system's Google Fonts link without its CJK families ("" when it has none)."""
    text = text if text is not None else design_text(slug)
    loading = text[text.find("### Loading"):] if "### Loading" in text else text
    m = _GOOGLE_CSS2.search(loading)
    if not m:
        return ""
    url = _html.unescape(m.group(0))
    keep = [part for part in urllib.parse.urlsplit(url).query.split("&")
            if part.startswith("family=")
            and not _CJK_NAME.search(urllib.parse.unquote_plus(part[len("family="):].split(":")[0]))]
    if not keep:
        return ""
    return "https://fonts.googleapis.com/css2?" + "&".join(keep) + "&display=swap"


def all_links(slug: str, text: str = None) -> list:
    """Every font stylesheet of the system's § Loading, CJK families included (a Chinese
    thumbnail sets its Chinese line in the system's own Chinese family)."""
    text = text if text is not None else design_text(slug)
    loading = text[text.find("### Loading"):] if "### Loading" in text else text
    return [_html.unescape(u) for u in re.findall(r'<link href="(https://[^"]+)" rel="stylesheet">', loading)]


LANGS = ("en", "zh")
#: the Chinese line of a zh thumbnail: common Simplified characters, a full-width comma
CJK_LINE = "让对的人，看见对的内容"


def png_name(slug: str, lang: str = "en") -> str:
    """The thumbnail file of a system in a language: <slug>.png, or <slug>.zh.png."""
    return f"{slug}.png" if lang == "en" else f"{slug}.{lang}.png"


def sig_key(slug: str, lang: str = "en") -> str:
    return slug if lang == "en" else f"{slug}.{lang}"


def display_name(slug: str, text: str) -> str:
    m = re.search(r"^name:\s*(.+)$", text, re.M)
    return m.group(1).strip().strip("'\"") if m else slug


THUMB_CSS = """
deck-stage > section.thumb { justify-content: center; padding: 120px 140px; gap: 0; }
.thumb .eyebrow { margin-bottom: 34px; }
.thumb h1 { font-size: 150px; line-height: 0.95; }
.thumb .thumb-rule { width: 200px; height: 8px; margin: 44px 0; background-color: var(--accent); }
.thumb .thumb-row { display: flex; align-items: baseline; gap: 40px; }
.thumb .thumb-stat { font-family: var(--font-display); font-size: 120px; font-weight: var(--weight-display);
  line-height: 1; color: var(--accent); }
.thumb .thumb-stat-label { font-family: var(--font-label); font-size: 28px; color: var(--ink-muted);
  text-transform: uppercase; letter-spacing: 0.1em; }
.thumb .subtitle { margin-top: 30px; font-size: 40px; }
.thumb .thumb-cjk { margin-top: 36px; font-family: var(--font-display); font-size: 72px;
  font-weight: var(--weight-display); line-height: 1.2; letter-spacing: 0; color: var(--ink); }
"""


def build_html(slug: str, name: str, css: str, link, vp: str, deck_js: str, lang: str = "en") -> str:
    """The thumbnail page. ``link``: one stylesheet URL or a list of them; with ``lang`` zh
    the cover carries CJK_LINE in the system's display stack (its Chinese family draws it)."""
    links = [link] if isinstance(link, str) else list(link or [])
    head_link = "".join(f'<link href="{_html.escape(u, quote=True)}" rel="stylesheet">' for u in links if u)
    title = _html.escape(name)
    cjk = f'<p class="thumb-cjk" lang="zh">{CJK_LINE}</p>' if lang == "zh" else ""
    return f"""<!DOCTYPE html><html lang="{'zh' if lang == 'zh' else 'en'}"><head><meta charset="utf-8">{head_link}<style>
{vp}
{css}
{THUMB_CSS}
</style></head><body>
<deck-stage width="1920" height="1080"><section class="thumb" data-layout="cover" data-label="{title}">
<p class="eyebrow">◆ {title}</p>
<h1>Your message,<br>their attention.</h1>
<div class="thumb-rule"></div>
<div class="thumb-row"><span class="thumb-stat">1</span><span class="thumb-stat-label">builder<br>+ AI = a team</span></div>
<p class="subtitle">The right format for the right audience: this is the {title} design system.</p>
{cjk}</section></deck-stage><script>{deck_js}</script></body></html>"""


SIDECAR = ".thumb-inputs.json"


def _base_files() -> tuple:
    return ((DECK / "shared" / "viewport-base.css").read_text(encoding="utf-8"),
            (DECK / "shared" / "deck-stage.js").read_text(encoding="utf-8"))


def thumb_links(slug: str, text: str = None, lang: str = "en") -> list:
    """The font stylesheets a thumbnail loads: the Latin families only, or, for zh, every
    stylesheet of the system (its Chinese families draw the Chinese line)."""
    if lang == "zh":
        return all_links(slug, text)
    link = latin_link(slug, text)
    return [link] if link else []


def thumb_sig(slug: str, text: str = None, base: tuple = None, lang: str = "en") -> str:
    """The fingerprint of everything a system's thumbnail is drawn from: its Theme CSS, font
    links and name, the language and the shared base files. A thumbnail recorded with another
    fingerprint is stale (the recommender treats it as missing)."""
    text = text if text is not None else design_text(slug)
    vp, deck_js = base or _base_files()
    base_sig = hashlib.md5((vp + deck_js + THUMB_CSS).encode(), usedforsecurity=False).hexdigest()
    css, name = theme_css(slug, text), display_name(slug, text)
    links = "|".join(thumb_links(slug, text, lang))
    extra = f"{lang}{CJK_LINE}" if lang != "en" else ""
    return hashlib.md5(f"{base_sig}{css}{links}{name}{extra}".encode(), usedforsecurity=False).hexdigest()[:12]


def recorded_sigs() -> dict:
    """{slug: fingerprint} of the thumbnails drawn so far ({} when none)."""
    try:
        return json.loads((OUT / SIDECAR).read_text())
    except (OSError, ValueError):
        return {}


# The deck stage's own controls (slide count, reset) are not part of a design system.
_HIDE_CHROME_JS = ("() => document.querySelectorAll('deck-stage').forEach(d => d.shadowRoot && "
                   "d.shadowRoot.querySelectorAll('.overlay, .tapzones').forEach(e => e.remove()))")


def _args(argv: list):
    force = "--force" in argv
    only = None
    if "--only" in argv:
        i = argv.index("--only")
        if i + 1 >= len(argv):
            raise ThemeError("--only needs a comma-separated list of system ids")
        only = [s.strip() for s in argv[i + 1].split(",") if s.strip()]
    lang = "en"
    if "--lang" in argv:
        i = argv.index("--lang")
        if i + 1 >= len(argv) or argv[i + 1] not in LANGS:
            raise ThemeError(f"--lang needs one of {', '.join(LANGS)}")
        lang = argv[i + 1]
    return force, only, lang


def main(argv: list) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import work_render
    force, only, lang = _args(argv)
    known = systems()
    if only is not None:
        unknown = [s for s in only if s not in known]
        if unknown:
            raise ThemeError(f"unknown design system: {', '.join(unknown)}")
    slugs = only if only is not None else known
    vp, deck_js = _base_files()
    jobs = []
    for slug in slugs:                      # read every input first: a broken block stops the run
        text = design_text(slug)
        jobs.append((slug, display_name(slug, text), theme_css(slug, text), thumb_links(slug, text, lang),
                     theme_inputs(slug), thumb_sig(slug, text, (vp, deck_js), lang)))
    OUT.mkdir(parents=True, exist_ok=True)
    sidecar = OUT / SIDECAR
    prev = recorded_sigs()
    cur = dict(prev)
    rendered = skipped = 0
    browser = None                          # started when the first thumbnail needs drawing
    try:
        for slug, name, css, links, inputs, sig in jobs:
            png = OUT / png_name(slug, lang)
            key = sig_key(slug, lang)
            if not force and png.exists() and prev.get(key) == sig:
                skipped += 1
                continue
            html = build_html(slug, name, css, links, vp, deck_js, lang)
            problems = []
            # fonts from the cache, inlined; only the faces whose unicode-range the page draws
            # (a Chinese family is hundreds of faces, the line needs a handful)
            points = sorted({ord(c) for c in html} | {ord(c) for c in html.upper()})
            html = work_render.Inliner(OUT, problems, points=points).html(html, OUT)
            for f in problems:
                print(f"  {slug}: {f['msg']}", file=sys.stderr)
            hp = OUT / f"_{key}.html"
            hp.write_text(html, encoding="utf-8")
            try:
                if browser is None:
                    browser = work_render._Browser()
                url = hp.resolve().as_uri()
                pg = browser.open(1280, 720, url, {url})
                try:
                    pg.evaluate(work_render._SETTLE_JS)
                    pg.evaluate("() => new Promise(r => setTimeout(r, 300))")  # deck-stage scales
                    pg.evaluate(_HIDE_CHROME_JS)
                    png.write_bytes(pg.screenshot())
                finally:
                    pg.close()
            finally:
                hp.unlink(missing_ok=True)  # keep only PNGs
            cur[key] = sig
            rendered += 1
            print(f"  {slug:20} bg={inputs['bg']} ink={inputs['ink']} accent={inputs['accent']} "
                  f"display={inputs['display']} body={inputs['body']}")
        if browser is not None:
            browser.close()
    finally:
        if browser is not None:
            browser._stop(kill=True)
        sidecar.write_text(json.dumps(cur, indent=2, sort_keys=True))
    print(f"thumbnails: {rendered} rendered, {skipped} unchanged-skipped → {OUT}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except ThemeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
    except Exception as exc:  # noqa: BLE001
        if type(exc).__name__ not in ("RenderEnvError", "RenderError"):
            raise
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(2)
