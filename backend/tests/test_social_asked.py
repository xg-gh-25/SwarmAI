"""A chat's change of the Social Bot's settings, approved on its card (bot_plugins/social/asked.py, core/approved_change).

What is tested: over the real routes, a chat's change writes nothing until it is approved, then all of it at once, and
exactly what the card said; one that is stale by then, or half of which cannot be written, writes nothing; a change is
refused before any card with the field that cannot be; who may not ask gets the refusal of the page's routes, which
name the command to a chat; the card has the page's own names (the desktop's locale files) and every text whole; a
list given without ids keeps the ids posts and topics hang on; a platform that was never set up is only turned on when
that is said.
Method: a set-up Bot in a tmp workspace (tests/social_fakes.py), a bare app with the caller given, and the gate's
approval made as the gate makes it.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from bot_plugins.social import asked, cli, posts, service, store as store_module
from core import approved_change, restatement_gate, session_registry, ui_language
from core.bots import model_gate
from core.caller_identity import Caller
from tests import social_fakes as fakes
from tests.caller_helpers import AGENT, JOB, NOT_PERSON, PERSON, with_caller

API = "/api/social"
LONG = "先说没做成的。\n每个词第一次出现时讲清楚。" * 30
LOCALES = Path(__file__).resolve().parents[2] / "desktop/src/i18n/locales"


@pytest.fixture
def social(tmp_path, monkeypatch):
    monkeypatch.setenv("SWARM_WORKSPACE", str(tmp_path / "ws"))
    monkeypatch.setattr(model_gate, "blocked", lambda: "")
    monkeypatch.setattr(approved_change, "_kept", {})
    monkeypatch.setattr(ui_language, "ui_language", lambda: "zh")
    fakes.install_channels(monkeypatch, tmp_path / "books")
    fakes.fresh_service(monkeypatch)
    return fakes.set_up(tmp_path, on=("xiaohongshu",))


@pytest.fixture
def client(social, monkeypatch):
    from bot_plugins.social.routes import router
    from routers.approved_changes import router as carried
    ctx = {approved_change.PERSONS_TURN_KEY: True}
    units = {AGENT.id: SimpleNamespace(_hook_session_context=ctx)}

    async def no(_ctx):
        return False
    monkeypatch.setattr(restatement_gate, "_carries_a_run", no)
    monkeypatch.setattr(session_registry, "session_router", SimpleNamespace(get_unit=units.get))
    app = FastAPI()
    app.include_router(router)
    app.include_router(carried)
    holder = with_caller(app, AGENT)
    c = TestClient(app)
    c.holder, c.ctx = holder, ctx
    return c


def ask(client, **body):
    return client.post(f"{API}/settings/change", json=body)


def card(answer):
    return approved_change.asked_by(answer.json()["ask"], AGENT.id)


def approve(client, answer):
    change = card(answer)
    approved_change.approve(change)
    return client.post(f"/api/approved-changes/{change.id}", json={})


def field(r):
    return r.status_code, r.json()["detail"].get("field")


def test_several_settings_are_one_card_and_written_together(social, client):
    before = fakes.files(social.root)
    r = ask(client, shared={"stance": LONG}, channels={"xiaohongshu": {"voice": "像跟同事说话"}, "x": {"on": True}})
    assert r.status_code == 200 and r.json()["written"] is False, r.text
    assert fakes.files(social.root) == before
    change = card(r)
    assert [(p.group, p.name, p.before, p.after) for p in change.parts] == [
        ("所有平台共用", "不管发哪里都要守住的", "还没写", LONG), ("X", "给 X 写", "关着", "开着"), ("小红书", "怎么说", "还没写", "像跟同事说话")]
    assert change.title == "社交 Bot 的设置 · 所有平台共用：不管发哪里都要守住的；X：给 X 写；小红书：怎么说"
    old = social.settings()
    assert approve(client, r).json()["written"] is True
    assert social.settings() == {**old, "stance": LONG}
    assert social.channel_settings("xiaohongshu")["voice"] == "像跟同事说话" and social.on() == ["x", "xiaohongshu"]
    after = fakes.files(social.root)
    assert client.post(f"/api/approved-changes/{change.id}", json={}).status_code == 409 and fakes.files(social.root) == after


@pytest.mark.parametrize("meanwhile", [
    lambda s: s.save_settings({"notify": False}, first=False), lambda s: s.save_channel("xiaohongshu", {"voice": "另一种"})])
def test_a_change_made_after_the_card_refuses_the_approval(social, client, meanwhile):
    r = ask(client, shared={"stance": "a"}, channels={"xiaohongshu": {"voice": "b"}})
    meanwhile(social)
    before = fakes.files(social.root)
    got = approve(client, r)
    assert got.status_code == 409 and got.json()["detail"]["code"] == "edited" and "Not written" in got.json()["detail"]["message"]
    assert fakes.files(social.root) == before


def test_one_that_cannot_be_written_leaves_none_written(social, client, monkeypatch):
    r = ask(client, shared={"stance": "a", "at": "00:00"}, channels={"x": {"on": True}, "xiaohongshu": {"voice": "b"}})
    social.set_timer_day("2026-01-01")
    before, real = fakes.files(social.root), store_module._write

    def full(path, data):
        if "xiaohongshu" in str(path) and data["voice"] == "b":
            raise OSError("the disk is full")
        real(path, data)
    monkeypatch.setattr(store_module, "_write", full)
    with pytest.raises(OSError):
        approve(client, r)
    now = fakes.files(social.root)
    assert {k: json.loads(v) for k, v in now.items() if k.endswith(".json")} == {k: json.loads(v) for k, v in before.items() if k.endswith(".json")}


def test_one_file_that_cannot_be_put_back_stops_no_other(social, client, monkeypatch):
    r = ask(client, shared={"stance": "a"}, channels={"x": {"on": True}, "xiaohongshu": {"voice": "b"}})
    real = store_module._write

    def full(path, data):
        if path.name == "settings.json" and data["stance"] == "" or "xiaohongshu" in str(path):
            raise OSError("the disk is full")
        real(path, data)
    monkeypatch.setattr(store_module, "_write", full)
    with pytest.raises(OSError):
        approve(client, r)
    assert not social.channel_settings("x", unset=True)["on"] and social.settings()["stance"] == "a"


@pytest.mark.parametrize("body, where", [
    ({"shared": {"stance": "x" * 8001}}, "stance"), ({"shared": {"tone": "x"}}, "tone"), ({"channels": {"xiaohongshu": {"tone": "x"}}}, "channels.xiaohongshu.tone"),
    ({"channels": {"myspace": {"on": True}}}, "channels.myspace"), ({"channels": {"x": {"window": True}}}, "channels.x.window"),
    ({"shared": {"lines": [{"name": "A", "abuot": "x"}]}}, "lines[0].abuot"), ({"shared": {"lines": [{"id": "other", "name": "A"}]}}, "lines[0].id"),
    ({"shared": {"lines": ["A"]}}, "lines[0]"), ({"shared": {"stance": "  "}}, "settings"), ({}, "settings")])
def test_what_cannot_be_is_refused_at_once_with_its_field(client, body, where):
    assert field(ask(client, **body)) == (422, where)
    assert not approved_change._kept


def test_a_word_beside_the_two_parts_is_refused(client):
    assert ask(client, stance="x").status_code == 422 and not approved_change._kept


def test_who_may_not_ask_gets_the_refusal_of_the_page(client):
    for caller in (*(c for c in NOT_PERSON if c != AGENT), PERSON, Caller("agent", AGENT.id, restricted=True), Caller("agent", "gone")):
        client.holder["caller"] = caller
        r = ask(client, shared={"stance": "a"})
        assert r.status_code == 403 and "is the person's decision" in r.text and "settings change" not in r.text, caller
    client.holder["caller"], client.ctx[approved_change.PERSONS_TURN_KEY] = AGENT, False
    assert ask(client, shared={"stance": "a"}).status_code == 403 and not approved_change._kept


def test_the_pages_own_routes_name_the_command_to_a_chat_alone(social, client):
    before = fakes.files(social.root)
    for path in (f"{API}/settings", f"{API}/x/settings"):
        client.holder["caller"] = AGENT
        r = client.put(path, json={"stance": "a"})
        assert r.status_code == 403 and "is the person's decision" in r.text and "bot_plugins.social.cli settings change" in r.text
        for caller in (JOB, Caller("agent", "peer", restricted=True)):
            client.holder["caller"] = caller
            r = client.put(path, json={"stance": "a"})
            assert r.status_code == 403 and "settings change" not in r.text
    assert fakes.files(social.root) == before
    client.holder["caller"] = PERSON
    assert client.put(f"{API}/settings", json={"stance": "a"}).json()["stance"] == "a"


def test_where_the_bot_does_not_run_nothing_is_kept_or_written(client, monkeypatch):
    r = ask(client, shared={"stance": "a"})
    fakes.fresh_service(monkeypatch, here=False)
    assert ask(client, shared={"stance": "b"}).json()["detail"]["code"] == "not_here"
    assert approve(client, r).json()["detail"]["code"] == "not_here"


def test_a_list_without_ids_keeps_them(social, client):
    old = social.settings()
    source = old["sources"][0]
    r = ask(client, shared={"lines": [{"name": "People", "about": "who does it"}, {"name": "Craft", "about": "how it is made"}, {"name": "New"}],
                            "sources": [{"path": source["path"], "pattern": "*.txt"}]})
    parts = {p.name: (p.before, p.after) for p in card(r).parts}
    assert parts["主线"] == ("Craft：how it is made\nPeople", "People：who does it\nCraft：how it is made\nNew")
    assert parts["从哪里取材"] == (f"{source['path']} (*.md)", f"{source['path']} (*.txt)")
    approve(client, r)
    new = social.settings()
    assert [x["id"] for x in new["lines"][:2]] == ["people", "craft"] and new["sources"][0]["id"] == source["id"]
    assert ask(client, shared={"lines": [{k: v for k, v in x.items() if k != "id"} for x in new["lines"]]}).status_code == 422, "no change"


def test_a_platform_that_was_never_set_up_stays_off_unless_it_is_said(social, client):
    r = ask(client, channels={"x": {"voice": "short"}})
    assert [p.name for p in card(r).parts] == ["怎么说"]
    approve(client, r)
    assert social.channel_settings("x")["on"] is False and social.on() == ["xiaohongshu"]


def test_a_line_that_goes_is_said_and_a_new_name_with_its_id_is_a_new_name(social, client):
    lines = social.settings()["lines"]
    (renamed,) = card(ask(client, shared={"lines": [{**lines[0], "name": "Handwork"}, lines[1]]})).parts
    assert renamed.note == "" and renamed.after.startswith("Handwork")
    (left,) = card(ask(client, shared={"lines": [{"name": "Handwork"}, lines[1]]})).parts
    assert left.note.startswith("「Craft」去掉以后")
    swapped = [{**lines[0], "id": lines[1]["id"]}, {**lines[1], "id": lines[0]["id"]}]
    assert field(ask(client, shared={"lines": swapped})) == (422, "lines[0].id"), "the card would show no change"


def test_two_lines_of_one_name_keep_an_id_each(social, client):
    social.save_settings({"lines": [{"id": "a", "name": "Same", "about": "1"}, {"id": "b", "name": "Same", "about": "2"}]}, first=False)
    approve(client, ask(client, shared={"lines": [{"name": "Same", "about": "3"}, {"name": "Same", "about": "4"}]}))
    assert [(x["id"], x["about"]) for x in social.settings()["lines"]] == [("a", "3"), ("b", "4")]
    swapped = [{"id": "b", "name": "Same", "about": "3"}, {"id": "a", "name": "Same", "about": "4"}]
    assert field(ask(client, shared={"lines": [*swapped, {"name": "New"}]})) == (422, "lines[0].id"), "the card would not show it"
    approve(client, ask(client, shared={"lines": [{"name": "Same", "about": "5"}, {"id": "a", "name": "Same", "about": "6"}]}))
    assert [(x["id"], x["about"]) for x in social.settings()["lines"]] == [("b", "5"), ("a", "6")], "an id named by another row is not given again"


def test_a_window_that_cannot_be_let_go_is_said_beside_what_is_saved(social, client, monkeypatch):
    social.save_channel("xiaohongshu", {"window": True})

    async def let_go(_store):
        raise store_module.Refused("state", "the post is gone")
    monkeypatch.setattr(posts, "let_go", let_go)
    monkeypatch.setattr(posts, "window_state", lambda _s: {"busy": False, "for": None, "filled": False})
    got = approve(client, ask(client, channels={"xiaohongshu": {"window": False}})).json()
    assert got["written"] is True and "could not be taken back" in got["but"]
    assert social.channel_settings("xiaohongshu")["window"] is False


async def test_a_window_turned_off_is_let_go_and_a_busy_one_refuses(social, monkeypatch):
    social.save_channel("xiaohongshu", {"window": True})
    ahead, left = social.look_ahead({"stance": "a"}, {"xiaohongshu": {"window": False}}), []

    async def let_go(store):
        left.append(store.channel.id)
    monkeypatch.setattr(posts, "let_go", let_go)
    monkeypatch.setattr(posts, "window_state", lambda _s: {"busy": True, "for": "read", "filled": False})
    with pytest.raises(store_module.Refused, match="being used"):
        await service.save_ahead(social, ahead)
    assert social.settings()["stance"] == "" and not left
    monkeypatch.setattr(posts, "window_state", lambda _s: {"busy": False, "for": None, "filled": False})
    await service.save_ahead(social, ahead)
    assert social.channel_settings("xiaohongshu")["window"] is False and left == ["xiaohongshu"]


def test_turning_the_window_on_says_what_the_page_says(social):
    for lang in ("en", "zh"):
        (on,) = asked.parts(social.look_ahead(None, {"xiaohongshu": {"window": True}}), lang)
        assert on.note == page(lang)["windowWhy"].replace(" {{name}} ", " Xiaohongshu " if lang == "en" else "小红书")
    social.save_channel("xiaohongshu", {"window": True})
    (off,) = asked.parts(social.look_ahead(None, {"xiaohongshu": {"window": False}}), "zh")
    assert off.note == ""


def page(lang: str) -> dict:
    return json.loads((LOCALES / lang / "ui/Social.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("lang, table", [("en", asked._EN), ("zh", asked._ZH)])
def test_the_names_are_the_pages_own(lang, table):
    assert {k: table[k] for k in asked.PAGE} == {k: re.sub(r"{{(\w+)}}", r"{\1}", page(lang)[k]) for k in asked.PAGE}


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_every_setting_has_a_name_and_words_and_no_code_name(social, tmp_path, lang):
    (tmp_path / "more").mkdir()
    ahead = social.look_ahead(
        {"lines": [{"name": "One"}], "sources": [{"path": str(tmp_path / "more")}], "use_signals": False, "banned": ["miracle"], "stance": "s",
         "links": ["https://example.org"], "at": "13:30", "enabled": False, "notify": False, "min_score": 9, "language": "zh"},
        {"xiaohongshu": {"on": False, "days": [0, 4], "reader": "r", "voice": "v", "language": "en", "account": "a", "window": True}})
    shown = asked.parts(ahead, lang)
    assert len(shown) == len(store_module.SHARED) + len(store_module.CHANNEL)
    said = " ".join(f"{p.group} {p.name} {p.before} {p.after} {p.note}" for p in shown) + asked._title(shown, lang)
    assert not re.search(r"stance|channel|渠道|min_score|use_signals|[{}]", said, re.I)
    days = next(p for p in shown if p.name == page(lang)["days"])
    assert (days.before, days.after) == (("every day", "Mon, Fri") if lang == "en" else ("每天", "周一、周五"))


def test_the_commands_of_a_chat(social, client, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(cli, "_call", lambda method, path, body=None: client.request(method, API + path, json=body).json())
    file = tmp_path / "change.json"
    file.write_text(json.dumps({"shared": {"stance": "a"}}))
    assert cli.main(["settings", "show"]) == 0
    got = json.loads(capsys.readouterr().out)
    assert got["shared"] == social.settings() and got["channels"]["xiaohongshu"]["on"] is True and got["channels"]["x"] is None
    assert cli.main(["settings", "change", "--file", str(file)]) == 0
    assert "core.approved_change ask " in json.loads(capsys.readouterr().out)["ask"]
