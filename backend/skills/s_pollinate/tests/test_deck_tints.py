"""A tinted surface reads as the colour it is tinted with.

From the third clean-room trial: blue-professional's cards and callouts were cobalt at 4 % and
8 % alpha over its cream slide, and they rendered as flat grey (the cream's yellow cancels the
little blue there is), not as pale blue. So every Theme CSS rule that fills an element with a
translucent colour is rendered in Chromium over its system's slide colour, and the pixel it
draws is judged: its hue lies within HUE_TOL degrees of the colour's own hue and its chroma is
at least MIN_CHROMA (CIE LCh). A translucent grey (a shadow, an overlay) has no hue to keep and
is not judged. Real browser: the composite is what a reader sees, not what the numbers say.
"""
from __future__ import annotations

import io
import math
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_deck_starting_point import SYSTEMS, _design, _theme_blocks  # noqa: E402
from test_work_common import need_browser, work_render  # noqa: E402

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import craft_checks as cc  # noqa: E402
import render_style_thumbnails as rt  # noqa: E402

HUE_TOL = 30.0      # degrees of CIE LCh hue: about one named colour step (blue vs violet)
MIN_CHROMA = 6.0    # below this a pale surface reads as a grey (the trial's cards: 5.2 and 0.7)
SOURCE_CHROMA = 15.0  # a source colour under this is a grey: nothing to keep

_RGBA = re.compile(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*([\d.]+)\s*\)")


def _lch(rgb):
    L, a, b = cc._hex_to_lab("#%02x%02x%02x" % tuple(rgb))
    return L, math.hypot(a, b), math.degrees(math.atan2(b, a)) % 360


def _hue_diff(h1, h2):
    d = abs(h1 - h2) % 360
    return min(d, 360 - d)


def translucent_fills(slug: str) -> list:
    """(selector, the declared value, (r, g, b, alpha)) of each Theme CSS rule whose
    background-color is a translucent colour (directly or through its variables)."""
    css = _theme_blocks(_design(slug))[0]
    code = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    variables = rt.theme_vars(code)
    out = []
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", code):
        m = re.search(r"background-color\s*:\s*([^;]+)", body)
        if not m:
            continue
        value = m.group(1).strip()
        v = re.fullmatch(r"var\((--[a-z0-9-]+)\)", value)
        resolved = variables.get(v.group(1), "") if v else value
        c = _RGBA.fullmatch(resolved.strip())
        if c and float(c.group(4)) < 1:
            out.append((sel.strip(), value, tuple(int(c.group(i)) for i in (1, 2, 3)) + (float(c.group(4)),)))
    return out


def _cases():
    out = []
    for slug in SYSTEMS:
        bg = rt.theme_inputs(slug)["bg"]
        for sel, value, rgba in translucent_fills(slug):
            if _lch(rgba[:3])[1] >= SOURCE_CHROMA:
                out.append((slug, bg, sel, value, rgba))
    return out


def _render(cases) -> list:
    """The colour Chromium draws for each case: a swatch filled with the value over a square of
    the system's slide colour."""
    cells = "".join(
        f'<div style="position:absolute;left:{(i % 20) * 60}px;top:{(i // 20) * 60}px;width:60px;height:60px;'
        f'background-color:{bg}"><div style="width:100%;height:100%;background-color:rgba{rgba}"></div></div>'
        for i, (_slug, bg, _sel, _value, rgba) in enumerate(cases))
    html = f'<!doctype html><html><body style="margin:0;background:#fff">{cells}</body></html>'
    tmp = Path(__import__("tempfile").mkdtemp(prefix="pollinate-tints-"))
    (tmp / "t.html").write_text(html, encoding="utf-8")
    browser = work_render._Browser()
    try:
        url = (tmp / "t.html").resolve().as_uri()
        page = browser.open(1200, 60 * (len(cases) // 20 + 1), url, {url})
        png = page.screenshot()
        page.close()
    finally:
        browser._stop(kill=True)
    from PIL import Image
    img = Image.open(io.BytesIO(png)).convert("RGB")
    return [img.getpixel(((i % 20) * 60 + 30, (i // 20) * 60 + 30)) for i in range(len(cases))]


def tint_problems(cases, drawn) -> list:
    out = []
    for (slug, bg, sel, value, rgba), px in zip(cases, drawn):
        _L, chroma, hue = _lch(px)
        _Ls, _Cs, src_hue = _lch(rgba[:3])
        if chroma < MIN_CHROMA or _hue_diff(hue, src_hue) > HUE_TOL:
            out.append(f"{slug}: {sel} ({value}) draws #%02x%02x%02x over {bg}: chroma {chroma:.1f}, "
                       f"hue {hue:.0f} against its colour's {src_hue:.0f}" % px)
    return out


def test_tinted_surfaces_read_as_their_colour():
    need_browser()
    cases = _cases()
    problems = tint_problems(cases, _render(cases)) if cases else []
    assert not problems, "a tinted surface does not read as its colour:\n  " + "\n  ".join(problems)


def test_the_judge_refuses_the_trials_grey_cards():
    """The check itself, on the trial's values: cobalt at 4 % and 8 % over the cream render grey."""
    need_browser()
    cases = [("trial", "#fdfae7", "deck-stage .card", "var(--c-card-bg)", (30, 43, 250, 0.04)),
             ("trial", "#fdfae7", "deck-stage .tag", "var(--c-accent-light)", (30, 43, 250, 0.08)),
             ("control", "#ffffff", "deck-stage .x", "rgba(30, 43, 250, 0.12)", (30, 43, 250, 0.12))]
    problems = tint_problems(cases, _render(cases))
    assert len(problems) == 2 and all(p.startswith("trial") for p in problems), problems


def test_blue_professional_fills_are_opaque_cobalt_tints():
    """blue-professional's card, tag and callout fills are pale cobalt, not translucent."""
    css = _theme_blocks(_design("blue-professional"))[0]
    v = rt.theme_vars(css)
    for name in ("--c-card-bg", "--c-accent-light"):
        assert re.fullmatch(r"#[0-9a-fA-F]{6}", v[name]), (name, v[name])
        rgb = tuple(int(v[name][i:i + 2], 16) for i in (1, 3, 5))
        _L, chroma, hue = _lch(rgb)
        assert chroma >= MIN_CHROMA and _hue_diff(hue, _lch((30, 43, 250))[2]) <= HUE_TOL, (name, chroma, hue)
