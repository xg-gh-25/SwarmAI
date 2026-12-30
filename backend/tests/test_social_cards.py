"""The pages of a note (bot_plugins/publishing/cards).

What is tested: what a card may hold and that every text of it is shown as text; and, on the
pinned browser when this machine has it (nothing here installs it), that pages are really
drawn at the platform's size, that a text past the smallest type and a character without a font are
refused, and that nothing is left behind then.
"""
from __future__ import annotations

import pytest
from PIL import Image

from core.feature_map import runtime
from bot_plugins.publishing import cards
from bot_plugins.publishing.platforms import PLATFORMS
from tests.social_fakes import COVER, PAGE, PLATFORM as PLATFORM_ID, installed_runtime

PLATFORM = PLATFORMS[PLATFORM_ID]

EVERY = [COVER, PAGE,
         {"type": "number", "tag": "对比", "a_label": "写", "a_num": "-60%", "a_note": "看起来很快了", "b_label": "等", "b_num": "3x", "b_note": "没人算过"},
         {"type": "compare", "tag": "两种", "title": "提速之后\n先改哪", "left": "工具", "right": "流程", "rows": [["更快", "更稳"], ["多", "少"]]},
         {"type": "list", "title": "周一就能查", "items": [{"head": "看合并", "text": "写下时间"}, {"head": "看等待", "text": "分开算"}]},
         {"type": "steps", "title": "怎么走", "items": [{"head": "写目标", "text": "只写结果"}, {"head": "人判断", "text": "值不值得"}]}]


def refused(card: dict) -> str:
    with pytest.raises(cards.CardProblem) as err:
        cards.clean(card, 4)
    assert err.value.params["card"] == 4
    return err.value.code


def test_every_type_passes_and_only_its_own_fields_stay():
    assert [cards.clean(c, 1) for c in EVERY] == EVERY
    assert cards.clean({**COVER, "html": "<b>", "rows": 3}, 1) == COVER


@pytest.mark.parametrize("change, code", [
    ({"type": "rank"}, "card_invalid"), ({"type": ["text"]}, "card_invalid"), ({"title": ""}, "card_invalid"),
    ({"title": {"a": 1}}, "card_invalid"), ({"title": "一\n二\n三"}, "card_invalid"), ({"paras": []}, "card_invalid"),
    ({"paras": ["好"] * 5}, "card_invalid"), ({"title": "长" * 27}, "card_too_long"), ({"paras": ["长" * 100] * 2}, "card_too_long")])
def test_a_card_outside_its_limits_is_refused(change, code):
    assert refused({**PAGE, **change}) == code


@pytest.mark.parametrize("text, wide", [
    ("自主", 2), ("Autonomous Factory", 9), ("AI 原生", 4), ("abc", 2), ("2026", 2), ("café", 2), ("cafe\u0301", 2),
    ("“说”，…", 5), ("ＡＢ", 2), ("🙂", 1), ("", 0)])
def test_what_is_drawn_narrow_is_half_a_character(text, wide):
    assert cards.width(text) == wide


def test_an_english_card_holds_twice_the_letters_and_says_by_how_much_it_is_over():
    page = {**PAGE, "tag": "Autonomous Factory", "title": "A" * 52, "paras": ["b" * 380]}
    assert cards.clean(page, 1) == page
    for change, over in (({"tag": "x" * 25}, (13, 12)), ({"title": "A" * 53}, (27, 26)), ({"paras": ["b" * 200] * 2}, (200, 190))):
        with pytest.raises(cards.CardProblem) as err:
            cards.clean({**page, **change}, 1)
        assert err.value.params == {"card": 1, "n": over[0], "max": over[1]}


def test_a_text_of_a_card_never_becomes_html():
    evil = "<img src=x>&\"'"
    for card in EVERY:
        def put(value):
            if isinstance(value, dict):
                return {k: v if k == "type" else put(v) for k, v in value.items()}
            return [put(v) for v in value] if isinstance(value, list) else evil
        html = cards.page_html(put(card), 1, 2, height=480, language='zh"><img>', name=evil)
        assert "<img" not in html
        assert html.count("&lt;img src=x&gt;&amp;&quot;&#x27;") >= len(cards.texts(card))


# ── on the real browser ──────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def installed_browser() -> str:     # module scope: before conftest pins the app data folder
    return installed_runtime() or pytest.skip("the pinned browser is not installed on this machine")


@pytest.fixture
def browser(installed_browser, monkeypatch):
    monkeypatch.setenv("SWARM_FEATURE_MAP_RUNTIME", installed_browser)


def number(a_num, a_note, b_num, b_note):
    return {"type": "number", "tag": "同一个团队", "a_label": "长" * 12, "a_num": a_num, "a_note": a_note, "b_label": "长" * 12, "b_num": b_num, "b_note": b_note}


def long(kind, count, most):
    head = {"type": kind, "tag": "长" * 12, "title": "长" * 26}
    if kind == "compare":
        return {**head, "title": "长" * 24, "left": "长" * 8, "right": "长" * 8, "rows": [["长" * most] * 2] * count, "note": "长" * 40}
    return {**head, "items": [{"head": "长" * 14, "text": "长" * most}] * count}


def draw(new, out, **kw):
    return cards.draw(new, out, platform=PLATFORM, language="zh", **kw)


def test_real_runtime_draws_one_page_a_card_at_the_platforms_size(browser, tmp_path):
    made = draw(EVERY, tmp_path / "pages", name="@someone")
    assert [p.name for p in made] == [f"0{n}.png" for n in range(1, 7)]
    assert sorted(p.name for p in tmp_path.rglob("*")) == ["01.png", "02.png", "03.png", "04.png", "05.png", "06.png", "pages"]
    for path in made:
        with Image.open(path) as im:
            assert im.size == PLATFORM.page_px
            assert len(im.convert("RGB").getcolors(1 << 24)) > 50, "a page without letters"


def test_real_runtime_draws_what_the_writer_is_told_a_page_holds(browser, tmp_path):
    full = [number("60%", "看起来快", "3x", "没人算过"), number("3天", "很快", "85倍", "没人算"), number("长" * 6, "长" * 9, "长" * 6, "长" * 9),
            {"type": "big", "tag": "长" * 12, "lines": ["长" * 7] * 4, "note": "长" * 60},
            {"type": "text", "tag": "长" * 12, "title": "长" * 26, "paras": ["长" * 48, "长" * 47, "长" * 48, "长" * 47]},
            long("compare", 4, 18), long("compare", 2, 40)]
    items = [long(kind, count, most) for kind in ("list", "steps") for count, most in ((5, 18), (4, 30), (3, 45))]
    assert "4 rows with up to 18" in cards.ROOM["compare"] and "2 rows with up to 40" in cards.ROOM["compare"]
    assert cards.ROOM["list"] == cards.ROOM["steps"] == "5 items with a text of up to 18 characters, 4 with 30, or 3 with 45"
    draw(full, tmp_path / "a")
    draw(items, tmp_path / "b")


def test_real_runtime_shows_html_as_text(browser, tmp_path):
    """Drawn as markup these letters would make a red page; drawn as text they are ink on it."""
    red = {**PAGE, "paras": ["<style>.c{background:red!important}</style>"]}
    with Image.open(draw([red], tmp_path / "pages")[0]) as im:
        assert im.convert("RGB").getpixel((5, 5)) == (0xFF, 0xFD, 0xF8)


@pytest.mark.parametrize("card, code", [
    ({"type": "compare", "tag": "长", "title": "长" * 24, "left": "左", "right": "右", "rows": [["长" * 40, "长" * 40]] * 5}, "card_too_long"),
    ({**PAGE, "title": "有一个\U0010FFFE字"}, "glyph_missing")])
def test_real_runtime_refuses_what_it_cannot_show(browser, tmp_path, card, code):
    with pytest.raises(cards.CardProblem) as err:
        draw([COVER, card], tmp_path / "pages")
    assert (err.value.code, err.value.params) == (code, {"card": 2})
    assert list(tmp_path.iterdir()) == []


def test_real_runtime_refuses_chinese_on_a_machine_without_a_chinese_font(browser, tmp_path, monkeypatch):
    (tmp_path / "none").mkdir()
    conf = tmp_path / "fonts.conf"
    conf.write_text(f'<?xml version="1.0"?><fontconfig><dir>{tmp_path}/none</dir><cachedir>{tmp_path}/none</cachedir></fontconfig>')
    monkeypatch.setenv("FONTCONFIG_FILE", str(conf))
    if runtime._platform()[0] != "linux":
        pytest.skip("only Linux takes its fonts from fontconfig")
    with pytest.raises(cards.CardProblem) as err:
        draw([PAGE], tmp_path / "pages")
    assert err.value.code == "glyph_missing"


def test_a_machine_that_cannot_draw_says_so_and_leaves_nothing(tmp_path, monkeypatch):
    def none(**_kw):
        raise runtime.RuntimeUnavailable("no network")
    monkeypatch.setattr(runtime, "ensure", none)
    with pytest.raises(cards.DrawFailed) as err:
        draw([PAGE], tmp_path / "pages")
    assert (err.value.code, err.value.params) == ("runtime_missing", {"detail": "no network"})
    assert list(tmp_path.iterdir()) == []
