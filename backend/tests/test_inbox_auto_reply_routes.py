"""The routes of automatic replies (bot_plugins/inbox/routes.py): only the person turns them on, stops,
judges or takes back; what the page is given; and what the Slack source says of people and places
over each backend."""
from __future__ import annotations


import httpx
import pytest

from bot_plugins.inbox.auto_reply import directory, engine, settings as person
from core.messages.models import ThreadRef
from core.messages.sources.base import SendFailed, SourceConfig
from core.messages.sources.slack import SlackWebSource
from tests import inbox_auto_world as w
from tests.caller_helpers import NOT_PERSON, with_caller


@pytest.fixture
async def co(monkeypatch, tmp_path):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from routers.inbox import router as inbox
    from bot_plugins.inbox.routes import router
    company = await w.open_company(monkeypatch, tmp_path)
    app = FastAPI()
    app.include_router(inbox)
    app.include_router(router)
    company.caller = with_caller(app)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1:18321") as http:
        company.http = http
        yield company


async def call(co, method: str, path: str = "", body: dict | None = None, status: int = 200) -> dict:
    r = await co.http.request(method, f"/api/inbox/auto{path}", json=body)
    assert r.status_code == status, r.text
    return r.json()


WRITES = [("PUT", "/settings", {"mode": "on"}), ("GET", "/held-back", None), ("POST", "/ar_1/stop", None),
          ("POST", "/ar_1/now", None), ("POST", "/ar_1/mark", {"mark": "right"}), ("POST", "/ar_1/writer", {"who": "colleague"}),
          ("POST", "/ar_1/take-back", {"confirm": True})]


@pytest.mark.parametrize("who", NOT_PERSON, ids=lambda c: c.kind)
async def test_only_the_person(co, who):
    before = person.load()
    co.caller["caller"] = who
    for method, path, body in WRITES:
        assert (await call(co, method, path, body, 403))["code"] == "not_the_person", path
    assert person.load() == before


async def test_a_new_install_reads_off(monkeypatch, tmp_path, co):
    from core.bots import record_hashes
    person._path().unlink()
    assert (await call(co, "GET"))["outside"] == "changed", "a removed file is not a new install"
    monkeypatch.setattr(record_hashes, "_latest", lambda *a: {})
    got = await call(co, "GET")
    assert got["outside"] == ""
    assert got["settings"]["mode"] == got["mode_now"] == "off" and got["settings"]["sign"] is True
    assert got["waiting"] == got["trial"] == got["answered"] == [] and got["marks"] == {"right": 0, "wrong": 0}


async def test_the_setting_keeps_what_is_not_named_and_refuses_what_it_does_not_know(co):
    got = await call(co, "PUT", "/settings", {"ask_for": ["@Kim ", "kim", ""], "mode": "trial"})
    assert got["settings"]["ask_for"] == ["kim"] and got["settings"]["mode"] == "trial"
    since = got["settings"]["since"]
    got = await call(co, "PUT", "/settings", {"mode": "on"})
    assert got["settings"]["ask_for"] == ["kim"] and got["settings"]["since"] == since, "Trial to On counts on"
    assert (await call(co, "PUT", "/settings", {"brains": ["Nobody"]}, 409))["detail"]["code"] == "no_such_brain"
    assert (await call(co, "PUT", "/settings", {"assistants": [{"account": "ana", "name": "7"}]}, 409))["detail"]["code"] == "assistant_name"
    await call(co, "PUT", "/settings", {"since": "2020-01-01"}, 422)


async def test_off_while_the_bot_is_paused_or_gone(co, tmp_path):
    from core.bots import store as bots
    bots.set_paused("inbox", True)
    got = await call(co, "GET")
    assert got["settings"]["mode"] == "on" and got["mode_now"] == "off"
    bots.set_paused("inbox", False)
    assert (await call(co, "GET"))["mode_now"] == "on"
    (tmp_path / "ws" / "Bots" / "inbox" / "bot.yaml").unlink()
    assert (await call(co, "GET"))["mode_now"] == "off"


async def test_what_waits_is_shown_and_stopped(co):
    row = await co.waiting()
    (shown,) = (await call(co, "GET"))["waiting"]
    assert shown["due_at"] and shown["author"] and shown["text"] == w.REPLY
    (item,) = (await co.http.get("/api/inbox/items?lane=reply&bot=inbox")).json()
    assert item["auto"]["state"] == "waiting" and item["auto"]["id"] == row["id"]
    got = await call(co, "POST", f"/{row['id']}/stop")
    assert got["waiting"] == []
    assert (await call(co, "POST", f"/{row['id']}/stop", status=409))["detail"]["code"] == "not_waiting"
    await call(co, "POST", "/ar_none/stop", status=404)


async def test_turning_it_off_stops_what_waits(co):
    await co.waiting()
    assert (await call(co, "PUT", "/settings", {"mode": "off"}))["waiting"] == []
    await engine.send_due()
    assert co.world.posted == []


async def test_a_held_reply_says_which_rule_held_it(co):
    co.people["me"]["chain"] = ["lou", "ana"]
    await co.decided(await co.ask())
    (item,) = (await co.http.get("/api/inbox/items?lane=reply&bot=inbox")).json()
    assert (item["auto"]["line"], item["auto"]["reason"], item["auto"]["params"]) == ("2", "chain", {"height": 2})


async def test_answered_for_you(co):
    row = await co.time_is_up(await co.waiting())
    (shown,) = (await call(co, "GET"))["answered"]
    assert shown["state"] == "sent" and shown["url"] and shown["sources"][0]["text"] == w.FACT and shown["can_take_back"]
    assert (await call(co, "POST", f"/{row['id']}/mark", {"mark": "right"}))["marks"] == {"right": 1, "wrong": 0}
    assert (await call(co, "POST", f"/{row['id']}/take-back", {"confirm": True}, 409))["detail"]["code"] == "look_first"
    assert (await call(co, "POST", f"/{row['id']}/take-back", {}))["done"] is False
    assert (await call(co, "POST", f"/{row['id']}/take-back", {"confirm": True}))["done"] is True
    assert (await call(co, "GET"))["answered"][0]["state"] == "taken_back"


async def test_who_the_rule_holds_back_now(co, monkeypatch):
    from datetime import timedelta
    from core.messages import store
    co.world.person("U0MAX", "max")
    co.world.dm("D0MAX", "U0MAX")
    co.people["max"] = {"found": True, "level": 8, "chain": ["lou"]}
    await co.ask("Hi", channel="D0MAX", who="U0MAX")
    await co.ask(ago=0.05)
    asked = co.asked_directory()
    got = await call(co, "GET", "/held-back")
    assert got["people"] == [{"name": "kim", "rule": "chain", "height": 1}, {"name": "lou", "rule": "chain", "height": 2},
                             {"name": "max", "rule": "level", "height": 0}]
    assert got["at"] and got["problem"] == ""
    await call(co, "GET", "/held-back")
    assert co.asked_directory() == asked + 1, "the page's answer is kept"
    await call(co, "GET", "/held-back?again=true")
    assert co.asked_directory() == asked + 2
    at, names, people = directory._page
    monkeypatch.setattr(directory, "_page", (at - timedelta(days=1, minutes=1), names, people))
    await call(co, "GET", "/held-back")
    assert co.asked_directory() == asked + 3 and store, "never older than a day"
    del co.people["max"]
    co.answer(co.people)
    got = await call(co, "GET", "/held-back?again=true")
    assert {"name": "max", "rule": "directory_sender", "height": 0} in got["people"], "nobody the directory does not know"
    co.answer("broken")
    assert (await call(co, "GET", "/held-back?again=true"))["problem"] == "directory_silent"
    (co.bin.parent / "toolkit.toml").write_text("")
    assert (await call(co, "GET", "/held-back"))["problem"] == "no_directory"


def test_the_directory_is_asked_for_names_only(co, monkeypatch):
    monkeypatch.setattr(directory, "_page", None)
    directory.lookup(["ana", "--all", "../x", "a b", "$(id)", "ANA"])
    assert (co.bin / "asked").read_text().splitlines()[-1] == "ana"


# ── the Slack Web API ────────────────────────────────────────────────────────

def web(answers: dict) -> tuple[SlackWebSource, list]:
    calls: list = []

    def handle(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        calls.append((method, dict(httpx.QueryParams(request.content.decode()))))
        return httpx.Response(200, json=answers.get(method, {"ok": False, "error": "missing_scope"}))
    source = SlackWebSource(SourceConfig("s1", "slack", "slack-web"), transport=httpx.MockTransport(handle),
                            token_reader=lambda: "xoxp-1")
    return source, calls


ME_IS = {"auth.test": {"ok": True, "user_id": "U0ME", "user": "me", "team_id": "T1"}}
REF = ThreadRef("slack", {"channel": "C0OPS", "thread_ts": "1.0"})


async def test_the_web_api_says_who_somebody_is():
    user = {"id": "U0ANA", "name": "ana", "team_id": "T1", "is_bot": False, "is_restricted": False, "is_ultra_restricted": False}
    source, _ = web({**ME_IS, "users.info": {"ok": True, "user": user}})
    got = await source.who("U0ANA")
    assert (got.handle, got.same_workspace, got.is_bot, got.is_guest) == ("ana", True, False, False)
    source, _ = web({**ME_IS, "users.info": {"ok": True, "user": {**user, "team_id": "T2", "is_ultra_restricted": True}}})
    got = await source.who("U0ANA")
    assert got.same_workspace is False and got.is_guest is True
    source, _ = web({**ME_IS, "users.info": {"ok": True, "user": {"id": "U0BO", "name": "bo"}}})
    got = await source.who("U0ANA")         # somebody else's answer is no answer
    assert (got.handle, got.same_workspace, got.is_guest) == ("", None, None)


@pytest.mark.parametrize("org, same", [("E1", True), ("E2", False), (None, None)])
async def test_a_colleague_of_a_sister_workspace_is_of_the_same_company(org, same):
    me = {"auth.test": {**ME_IS["auth.test"], "enterprise_id": "E1"}}
    user = {"id": "U0ANA", "name": "ana", "team_id": "T2", **({"enterprise_user": {"enterprise_id": org}} if org else {})}
    source, _ = web({**me, "users.info": {"ok": True, "user": user}})
    assert (await source.who("U0ANA")).same_workspace is same


@pytest.mark.parametrize("info, shared, public", [
    ({"is_ext_shared": False, "is_private": False}, False, True), ({"is_ext_shared": True, "is_private": False}, True, True),
    ({"is_ext_shared": False, "is_pending_ext_shared": True}, True, False), ({}, None, False),
    ({"isShared": False}, False, False), ({"isShared": True}, None, False), ({"is_ext_shared": False, "is_shared": True}, False, False)])
async def test_the_web_api_says_who_reads_along(info, shared, public):
    source, _ = web({**ME_IS, "conversations.info": {"ok": True, "channel": {"id": "C0OPS", **info}}})
    got = await source.place(REF)
    assert (got.shared, got.public) == (shared, public)


@pytest.mark.parametrize("answer, token", [
    ({"preview": "Our id is 11111111-2222-3333-4444-555555555555", "token": "t-1"}, "t-1"),
    ({"preview": "Our id is 11111111-2222-3333-4444-555555555555",
      "next": "confirm with 99999999-2222-3333-4444-555555555555"}, "99999999-2222-3333-4444-555555555555"),
    ("Confirm with 99999999-2222-3333-4444-555555555555", "99999999-2222-3333-4444-555555555555"),
    ({"preview": "Our id is 11111111-2222-3333-4444-555555555555"}, None)])
async def test_the_token_is_never_taken_from_the_message(co, answer, token):
    from core.messages import store
    from database import db
    co.world.mcp.handlers["delete_message"] = lambda a: answer
    source = await store.open_source(await db.inbox_get_source("s1"))
    if token is None:
        with pytest.raises(SendFailed):
            await source.taking_back(f"{w.DM}:1.5")
    else:
        assert (await source.taking_back(f"{w.DM}:1.5"))[1] == token


async def test_the_web_api_takes_back_only_that_message():
    source, calls = web({**ME_IS, "chat.delete": {"ok": True}})
    _, token = await source.taking_back("C0OPS:1.5")
    assert calls == [], "looking deletes nothing"
    await source.take_back("C0OPS:1.5", token)
    assert calls == [("chat.delete", {"channel": "C0OPS", "ts": "1.5"})]
    source, _ = web(ME_IS)
    with pytest.raises(SendFailed):
        await source.take_back("C0OPS:1.5", token)


async def test_searching_ones_own_words_takes_no_operator_from_a_message():
    hits = [{"ts": "5.0", "user": "U0ME", "text": "x", "channel": {"id": cid, "name": "n", "is_private": private, **more}}
            for cid, private, more in (("C1", False, {}), ("C2", True, {}), ("C3", False, {"is_ext_shared": True}), ("D4", False, {}))]
    hits.append({"ts": "6.0", "user": "U0BO", "text": "x", "channel": {"id": "C1", "name": "n", "is_private": False}})
    source, calls = web({**ME_IS, "search.messages": {"ok": True, "messages": {"matches": hits}}})
    got = await source.own_public('region in:#secret from:@bo "x"')
    assert [m.external_id for m in got] == ["C1:5.0"]
    assert calls[-1][1]["query"] == "from:<@U0ME> region in secret from bo x"
    assert await source.own_public(":!@") == []
