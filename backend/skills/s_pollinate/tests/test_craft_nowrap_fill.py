"""The one-line rule and the fill rule, as INSTRUCTIONS says them.

From a clean-room trial of a 12-slide Chinese deck:
- nowrap failed a statement slide's two-line headline (balanced, as the design system's own
  thumbnail has it) and a list's first bullet and a column's first paragraph, which the
  subtitle guess had taken for subtitles. A text declared one-line and a subtitle the
  markup names must stay on one line; a title may wrap to a balanced second line; a guessed
  subtitle is not held to one line, and the guess no longer takes list or column text.
- fill passed slides whose content ended at 40-64 % of the height (the content's bounding
  box spans the width): the largest empty rectangle a reader sees is now measured too.
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_work_common import need_browser, work_render  # noqa: E402

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import craft_checks as cc  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "craft"


def _text(text, role, box, lines=1, widths=None, nowrap=False, guessed=False, px=40):
    t = {"text": text, "role": role, "font_px": px, "lines": lines, "nowrap": nowrap,
         "box": box, "container": [0, 0, 1920, 1080], "chars": len(text)}
    if widths is not None:
        t["line_widths"] = widths
    if guessed:
        t["role_guessed"] = True
    return t


def _slide(*texts, layout=None, images=()):
    return {"slide": "s-0001", "w": 1920, "h": 1080, "texts": list(texts), "blocks": [],
            "images": list(images), "layout": layout}


def _checks(m, check):
    return [f for f in cc.evaluate(m, None) if f["check"] == check]


# a full slide under the text, so only the rule under test speaks
_BODY = _text("Body text", "body", [160, 400, 1600, 600], px=36)


def test_a_balanced_two_line_title_passes_and_a_widow_fails():
    balanced = _text("记忆不是存储，而是让下一次判断更准的能力", "title", [160, 120, 1500, 260], lines=2,
                     widths=[1430, 620], px=110)
    assert _checks(_slide(balanced, _BODY), "nowrap") == []
    widow = copy.deepcopy(balanced)
    widow["line_widths"] = [1597, 365]
    [f] = _checks(_slide(widow, _BODY), "nowrap")
    assert "short last line" in f["msg"]
    three = dict(balanced, lines=3, line_widths=[1400, 1300, 900])
    assert len(_checks(_slide(three, _BODY), "nowrap")) == 1
    # a work that asks for one-line titles keeps the strict rule
    strict = [f for f in cc.evaluate(_slide(balanced, _BODY), None, {"nowrap_roles": ["title", "subtitle"]})
              if f["check"] == "nowrap"]
    assert len(strict) == 1


def test_declared_and_marked_texts_stay_on_one_line_a_guessed_subtitle_may_wrap():
    title = _text("Title", "title", [160, 100, 800, 90], px=72)
    declared = _text("Kept whole", "body", [160, 220, 800, 100], lines=2, nowrap=True, px=36)
    marked = _text("Marked subtitle", "subtitle", [160, 220, 800, 100], lines=2, px=36)
    guessed = _text("A lead paragraph after the title", "subtitle", [160, 220, 800, 100], lines=2,
                    guessed=True, px=36)
    assert len(_checks(_slide(title, declared, _BODY), "nowrap")) == 1
    assert len(_checks(_slide(title, marked, _BODY), "nowrap")) == 1
    assert _checks(_slide(title, guessed, _BODY), "nowrap") == []


def test_a_slide_whose_content_ends_at_64_percent_fails_fill():
    title = _text("Title", "title", [160, 120, 1600, 86], px=72)
    body = _text("Body", "body", [160, 230, 1600, 461], px=36)       # ends at 691 px = 64 %
    [f] = _checks(_slide(title, body), "fill")
    assert "half empty" in f["msg"] and f["where"].startswith("empty [96, 691")
    # filled to 85 %: passes; declared sparse: not measured
    full = dict(body, box=[160, 230, 1600, 690])
    assert _checks(_slide(title, full), "fill") == []
    assert _checks(_slide(title, body, layout="statement"), "fill") == []


def test_the_fixtures_good_slide_still_passes_fill():
    import json
    good = json.loads((FIX / "good.json").read_text(encoding="utf-8"))
    assert [f for f in cc.evaluate(good, None) if f["check"] == "fill"] == []
    bad = json.loads((FIX / "bad_fill.json").read_text(encoding="utf-8"))
    assert [f["check"] for f in cc.evaluate(bad, None)].count("fill") == 1


_PAGE = """<!doctype html><html><head><meta charset="utf-8"><style>
body{margin:0;font-family:monospace}
section{width:1920px;height:1080px;position:relative;box-sizing:border-box;padding:100px 160px}
h1{font-size:100px;line-height:1.2;margin:0 0 30px}
h2{font-size:64px;margin:0 0 30px}
p,li{font-size:40px;margin:0 0 20px}
.cols{display:flex;gap:60px}.cols>div{flex:1;font-size:36px}
.cards,.bare{display:flex;gap:40px;height:640px}.cards>div,.bare>div{flex:1;font-size:40px;padding:30px}
.cards>div{background:#e8ecf4}
.clip{display:flex;gap:40px;height:640px}.clip>div{flex:1;font-size:40px;padding:30px;overflow:hidden}
</style></head><body>
<section data-slide-id="s-list"><h2>Three things</h2><ul><li>First bullet</li><li>Second bullet</li></ul></section>
<section data-slide-id="s-one"><h2>One thing</h2><ul><li>The only bullet</li></ul></section>
<section data-slide-id="s-cols"><h2>Two columns</h2><div class="cols"><div>Left column text</div><div>Right column text</div></div></section>
<section data-slide-id="s-lead"><h2>A title</h2><p>A short lead line</p><p>Then a body paragraph</p></section>
<section data-slide-id="s-cards"><h2>Three cards</h2><div class="cards"><div>One</div><div>Two</div><div>Three</div></div></section>
<section data-slide-id="s-clip"><h2>Three clips</h2><div class="clip"><div>One</div><div>Two</div><div>Three</div></div></section>
<section data-slide-id="s-bare"><h2>Three lines</h2><div class="bare"><div>One</div><div>Two</div><div>Three</div></div></section>
<section data-slide-id="s-bal"><h1>aaaaaaaaaa<br>bbbbbbbb</h1></section>
<section data-slide-id="s-widow"><h1>aaaaaaaaaa<br>b</h1></section>
</body></html>
"""


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    need_browser()
    f = tmp_path_factory.mktemp("probe") / "probe.html"
    f.write_text(_PAGE, encoding="utf-8")
    browser = work_render._Browser()
    url = f.resolve().as_uri()
    p = browser.open(1920, 1080, url, {url})
    yield p
    p.close()
    browser._stop(kill=True)


def _by(m, text):
    return next(t for t in m["texts"] if t["text"] == text)


def test_the_subtitle_guess_skips_list_and_column_text(page):
    lst = page.evaluate(cc.PROBE_JS, "s-list")
    assert _by(lst, "First bullet")["role"] == "body"
    one = page.evaluate(cc.PROBE_JS, "s-one")
    assert _by(one, "The only bullet")["role"] == "body"
    cols = page.evaluate(cc.PROBE_JS, "s-cols")
    assert _by(cols, "Left column text")["role"] == "body"
    lead = page.evaluate(cc.PROBE_JS, "s-lead")
    assert _by(lead, "A short lead line")["role"] == "subtitle"
    assert _by(lead, "A short lead line")["role_guessed"] is True
    assert _by(lead, "Then a body paragraph")["role"] == "body"


def test_a_card_does_not_fill_the_slide_its_empty_inside_is_empty(page):
    """A card (a box with a background) holding one short word is not filled space: the
    card's empty inside is empty, so the slide fails, and the card is named. The same short
    texts with no card, or in boxes that only clip, leave the slide's lower half bare too."""
    cards = page.evaluate(cc.PROBE_JS, "s-cards")
    found = [f for f in cc.evaluate(cards, None) if f["check"] == "fill"]
    assert any(f.get("cards") for f in found) and any(not f.get("cards") for f in found), found
    for sid in ("s-bare", "s-clip"):        # a box that only clips is not seen
        m = page.evaluate(cc.PROBE_JS, sid)
        assert [f["check"] for f in cc.evaluate(m, None) if f["check"] == "fill"] == ["fill"], sid


def test_the_probe_measures_each_line_of_a_title(page):
    bal = page.evaluate(cc.PROBE_JS, "s-bal")
    title = _by(bal, "aaaaaaaaaa bbbbbbbb") if any(t["text"] == "aaaaaaaaaa bbbbbbbb" for t in bal["texts"]) \
        else bal["texts"][0]
    assert title["lines"] == 2 and len(title["line_widths"]) == 2
    assert title["line_widths"][1] / title["line_widths"][0] == pytest.approx(0.8, abs=0.02)
    assert [f for f in cc.evaluate(bal, None) if f["check"] == "nowrap"] == []
    widow = page.evaluate(cc.PROBE_JS, "s-widow")
    assert [f["check"] for f in cc.evaluate(widow, None) if f["check"] == "nowrap"] == ["nowrap"]
