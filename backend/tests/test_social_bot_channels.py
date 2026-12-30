"""The channels of the Social Bot: handbooks, counting and addresses (bot_plugins/social/channels.py), its manifest
and its codes (docs/design/2026-12-31-social-bot.md).

What is tested: every handbook that ships is complete, each limit and red line with its source and the day it
was checked; one that lacks something is refused by its name; a limit that only advises stops nothing; X's count of
a link, of Chinese and of an emoji of several code points; the address of X's window with every character that
could end it; only the link of a post on X is one; the id a Bot had before stays taken; the parts raise only codes of
the closed lists.
"""
from __future__ import annotations

import ast
import json
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from bot_plugins.publishing.platforms import PLATFORMS
from bot_plugins.social import channels, codes, manifest
from core.bots import manifest as manifests
from tests import social_bot_fakes as fakes

BACKEND = Path(__file__).resolve().parents[1]
SHIPPED = BACKEND / "bot_plugins" / "social" / "handbooks"


@pytest.mark.parametrize("cid", ["x", "xiaohongshu"])
def test_a_handbook_that_ships_is_complete(cid):
    if not (SHIPPED / cid).is_dir():
        pytest.skip(f"handbooks/{cid} is not there yet")
    channel, doc = channels.read(SHIPPED / cid), json.loads((SHIPPED / cid / "handbook.json").read_text("utf-8"))
    rules = {**{f"limits.{k}": v for k, v in doc["limits"].items()}, "ai_label": doc["ai_label"],
             **{f"red_lines[{i}]": r for i, r in enumerate(doc["red_lines"])}}
    for name, rule in rules.items():
        assert rule["source"].startswith("https://") and date.fromisoformat(rule["checked"]) <= date.today() + timedelta(days=1), name       # where it was written it may be tomorrow
    assert channel.id == cid and channel.checked == min(r["checked"] for r in rules.values())
    got = channels.handbook(cid)
    assert len(got["guide"]) > 500 and 3 <= len(got["template_ids"]) <= 5, got["template_ids"]


def test_every_folder_of_a_handbook_is_a_channel():
    folders = {p.name for p in SHIPPED.iterdir() if p.is_dir()} if SHIPPED.is_dir() else set()
    assert folders == set(channels.CHANNELS)


def test_a_handbook_is_read(tmp_path, monkeypatch):
    fakes.install_channels(monkeypatch, tmp_path)
    x, red = channels.get("x"), channels.get("xiaohongshu")
    assert (x.kinds, x.ways, x.way, x.links, x.checked) == (("posts",), ("intent", "by_hand"), "intent", "own", "2026-12-30")
    assert red.ways == ("by_hand", "window") and red.way == "by_hand", "its window is a declaration in code, and off by itself"
    assert red.checked == "2026-11-02", "the oldest day of all of it"
    assert red.platform.profile == PLATFORMS["xiaohongshu"].profile and red.platform.title_max == 20
    assert red.platform.body_min == 0, "it only advises: the checks stop nothing for it"
    assert red.platform.tags_min == PLATFORMS["xiaohongshu"].tags_min, "what the handbook does not say is the code's"
    assert channels.handbook("x")["template_ids"] == ["failure-first", "one-number"]
    with pytest.raises(KeyError):
        channels.get("nowhere")


RULE = fakes.RULE


@pytest.mark.parametrize("cid, change, named", [
    ("x", {"names": {"en": "X"}}, "names"), ("x", {"kinds": ["smell"]}, "kinds"), ("x", {"ways": ["window"]}, "ways"),
    ("x", {"ways": ["window", "by_hand"]}, "ways"), ("x", {"count": "words"}, "count"), ("x", {"links": "all"}, "links"),
    ("x", {"limits": {"text_max": {"value": 280, "stops": True, "checked": "2026-12-30"}}}, "limits.text_max.source"),
    ("x", {"limits": {"text_max": {"value": 280, "stops": True, **RULE, "checked": "soon"}}}, "limits.text_max.checked"),
    ("x", {"limits": {"text_max": {"value": 280, **RULE}}}, "limits.text_max"),
    ("x", {"limits": {"title_max": {"value": "20", "stops": True, **RULE}}}, "limits.title_max"),
    ("x", {"red_lines": [{"text": {"en": "a", "zh": "b"}, "source": "http://example.org", "checked": "2026-12-30"}]}, "red_lines[0].source"),
    ("x", {"red_lines": []}, "red_lines"), ("x", {"ai_label": {"must": True, **RULE}}, "ai_label.say"),
    ("x", {"numbers": ["claps"]}, "numbers"), ("x", {"publish_url": "http://x.com"}, "publish_url"), ("shared", {}, "folder's name")])
def test_a_handbook_that_lacks_something_is_refused_by_its_name(tmp_path, cid, change, named):
    with pytest.raises(channels.HandbookError, match=named.replace("[", r"\[")):
        channels.read(fakes.book(tmp_path, cid, **change))


@pytest.mark.parametrize("text, n", [
    ("", 0), ("hello", 5), ("a\nb", 3), ("“quoted” — so", 13), ("中文字", 6), ("中 a", 4), ("ｗ", 2),
    ("see https://example.org/a/very/long/path?with=many&parts=1#here now", 4 + 23 + 4), ("https://a.io.", 24), ("example.com", 23),
    ("me@example.com", 14), ("3.5 of 4.2", 10), ("asp.net", 23), ("🙂", 2), ("👩‍👩‍👧‍👦", 2), ("👍🏽", 2), ("🇨🇭", 2), ("🏴󠁧󠁢󠁥󠁮󠁧󠁿", 2), ("1️⃣", 2), ("❤️", 2),
    ("👩‍💻👩‍💻", 4), ("cafe\u0301", 4)])
def test_a_text_is_as_long_as_x_counts_it(tmp_path, monkeypatch, text, n):
    fakes.install_channels(monkeypatch, tmp_path)
    assert channels.length("x", text) == n
    assert channels.length(channels.get("clips"), text) == len(text)


def test_a_long_text_does_not_take_long(tmp_path, monkeypatch):
    import time
    fakes.install_channels(monkeypatch, tmp_path)
    began = time.monotonic()
    for text in ("https://" + "!" * 20_000, "a." * 10_000, "-" * 20_000 + ".", "🙂\u200d" * 10_000):
        channels.length("x", text)
    assert time.monotonic() - began < 2


def test_the_address_of_xs_window_holds_the_text_whole(tmp_path, monkeypatch):
    fakes.install_channels(monkeypatch, tmp_path)
    text = 'Ready & "done"? #1 = 50 % + \'more\'\nSecond line; 中文 🙂 &in_reply_to=1#x'
    url = channels.address("x", "intent", text=text)
    parts = urlsplit(url)
    assert (parts.scheme, parts.netloc, parts.path, parts.fragment) == ("https", "x.com", "/intent/tweet", "")
    assert parse_qs(parts.query, strict_parsing=True) == {"text": [text]} and "%0A" in url and not set(url) & set("\"' \n")
    answer = channels.address("x", "intent", text="b", reply_to="https://x.com/somebody/status/123456?s=20")
    assert parse_qs(urlsplit(answer).query) == {"text": ["b"], "in_reply_to": ["123456"]}
    assert channels.address("x", "intent", text="b", reply_to="99").endswith("&in_reply_to=99")
    assert channels.address("x", "publish") == "https://x.com/compose/post"
    assert channels.address("xiaohongshu", "home") == "https://creator.xiaohongshu.com/new/home"
    for wrong in (lambda: channels.address("x", "intent", text="b", reply_to="https://example.org/1"),
                  lambda: channels.address("xiaohongshu", "intent", text="b"), lambda: channels.address("x", "elsewhere")):
        with pytest.raises(ValueError):
            wrong()


@pytest.mark.parametrize("url, digits", [
    ("https://x.com/somebody/status/123", "123"), ("https://twitter.com/some_body/status/123?s=20&t=a", "123"),
    (" https://www.x.com/i/web/status/123 ", "123"), ("https://mobile.twitter.com/a/status/123/photo/1", "123"),
    ("https://x.com/somebody", None), ("https://x.com/somebody/status/", None), ("https://x.com/somebody/status/12a", None),
    ("https://x.com.evil.example/a/status/123", None), ("https://evil.example/x.com/a/status/123", None), ("https://x.com@evil.example/a/status/123", None),
    ("javascript:https://x.com/a/status/123", None), ("https://x.com/a/status/123\nhttps://evil.example", None), ("", None), (None, None)])
def test_only_the_link_of_a_post_on_x_is_one(url, digits):
    assert channels.status_id(url) == digits
    assert channels.status_url(url) == (None if digits is None else f"https://x.com/{'i' if '/i/' in url else url.split('/')[3]}/status/{digits}")


# ── the manifest, and the codes ──

def test_the_id_it_had_before_stays_taken(monkeypatch):
    got = manifests.read("social", manifest)
    assert (got.ids, dict(got.former)) == (("social",), {"xiaohongshu": "social"})
    said = {"IDS": ("new-one",), "FORMER": {"old-one": "new-one"}}
    good = manifests.read("a", SimpleNamespace(**said))
    for wrong in ({"FORMER": {"old-one": "nobody"}}, {"FORMER": ("old-one",)}, {"FORMER": {"Old": "new-one"}}):
        with pytest.raises(manifests.ManifestError):
            manifests.read("a", SimpleNamespace(**{**said, **wrong}))
    for other in ({"IDS": ("old-one",)}, {"IDS": ("b",), "FORMER": {"old-one": "b"}}):
        with pytest.raises(manifests.ManifestError):
            manifests.check_all([good, manifests.read("b", SimpleNamespace(**other))])


def test_a_former_id_is_no_id_of_a_bot_of_the_persons(monkeypatch):
    import runpy

    from core.bots import definition, plugins
    assert definition.valid_bot_id("old-one") and plugins.former() == {}, "nobody has one before the switch"
    monkeypatch.setattr(plugins, "former", lambda: {"old-one": "new-one"})
    assert not runpy.run_module("core.bots.definition")["valid_bot_id"]("old-one")


RAISED = {"Refused": codes.REFUSALS, "NotFound": codes.REFUSALS, "Invalid": (*codes.REFUSALS, *codes.PROBLEMS)}


def test_no_part_gives_a_code_outside_the_lists():
    found = []
    for file in sorted((BACKEND / "bot_plugins/social").glob("*.py")):
        for node in ast.walk(ast.parse(file.read_text("utf-8"))):
            name = getattr(getattr(node, "func", None), "id", None) if isinstance(node, ast.Call) else None
            if name in RAISED and node.args:
                values = [node.args[0].body, node.args[0].orelse] if isinstance(node.args[0], ast.IfExp) else [node.args[0]]
                found += [(file.name, v.value, name) for v in values if isinstance(v, ast.Constant)]
    assert {"window_off", "not_moved", "published", "cannot_open", "edited"} <= {c for _, c, _ in found}
    assert [f for f in found if f[1] not in RAISED[f[2]]] == []


def test_every_reason_a_run_gives_is_in_the_list():
    given = set()
    for file in (BACKEND / "bot_plugins/social").glob("*.py"):
        for node in ast.walk(ast.parse(file.read_text("utf-8"))):
            first = node.args[1] if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "End" and len(node.args) > 1 else \
                node.values[0] if isinstance(node, ast.Dict) and [getattr(k, "value", "") for k in node.keys] == ["code", "params"] else None
            given |= {first.value} if isinstance(first, ast.Constant) else set()
    assert len(given) > 10 and given <= {*codes.RUN_REASONS, *codes.PROBLEMS}


def test_a_message_says_every_reason_in_both_languages():
    for language in ("en", "zh-CN"):
        for code in codes.RUN_REASONS:
            assert codes.say(language, code) != code, (language, code)
    assert codes.say("zh", "question", text="几天？") == "写之前要问你一件事：几天？"
