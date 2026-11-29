"""POST /api/inbox/items/{id}/draft/shown: the desktop UI records that it displayed a draft
(routers/inbox.py; design docs/design/2026-11-27-bots.md §18 item 8, §22).

Questions:
- does the route record shown_at / shown_sha only for the desktop UI (the user-action
  header and the caller check, exactly as /send), only for the item's own draft and only
  with the sha256 of that draft's text, keeping the first time?
- does reading the draft (GET /draft, which has no caller check and makes the draft on
  its first read) or making one ever mark it shown?
"""
from __future__ import annotations

import pytest

from core.inbox import caller, drafts
from core.inbox.slack_button import seen, text_sha
from schemas import inbox as contract
from tests import inbox_fakes as fx


@pytest.fixture
async def env(monkeypatch):
    await fx.clear()
    fx.install(fx.FakeSource())
    await fx.add_source()
    monkeypatch.setattr(caller, "check_caller", lambda client, server: 4242)

    async def make_draft(thread, me, history):
        return drafts.DraftText(text="Thursday works for me.", lang="en", note="")

    monkeypatch.setattr(drafts, "make_draft", make_draft)
    async with fx.client() as http:
        yield http


async def _draft_row(draft_id: str) -> dict:
    from database import db
    return await db.inbox_get_draft(draft_id)


def _url(item_id: str) -> str:
    return f"/api/inbox/items/{item_id}/draft/shown"


def _refuse(client, server):
    raise caller.CallerRefused("backend_descendant")


async def test_get_draft_never_marks_shown(env):
    http = env
    item = await fx.add_item()
    first = (await http.get(f"/api/inbox/items/{item['id']}/draft")).json()   # makes the draft
    again = (await http.get(f"/api/inbox/items/{item['id']}/draft")).json()
    assert first["id"] == again["id"]
    row = await _draft_row(first["id"])
    assert row["shown_at"] is None and row["shown_sha"] == "" and not seen(row)
    redrafted = (await http.post(f"/api/inbox/items/{item['id']}/redraft", headers=fx.UA)).json()
    assert not seen(await _draft_row(redrafted["id"]))


async def test_route_records_shown_once_and_keeps_the_first_time(env):
    http = env
    item = await fx.add_item()
    d = (await http.get(f"/api/inbox/items/{item['id']}/draft")).json()
    body = {"draft_id": d["id"], "text_sha": text_sha(d["text"])}
    r = await http.post(_url(item["id"]), headers=fx.UA, json=body)
    assert r.status_code == 200, r.text
    out = contract.DraftShownOut(**r.json())
    row = await _draft_row(d["id"])
    assert out.draft_id == d["id"] and row["shown_at"] == out.shown_at
    assert row["shown_sha"] == text_sha(d["text"]) and seen(row)
    r2 = await http.post(_url(item["id"]), headers=fx.UA, json=body)
    assert r2.status_code == 200 and r2.json()["shown_at"] == out.shown_at, "first time kept"


async def test_route_refuses_backend_caller_and_missing_header(env, monkeypatch):
    http = env
    item = await fx.add_item()
    d = (await http.get(f"/api/inbox/items/{item['id']}/draft")).json()
    body = {"draft_id": d["id"], "text_sha": text_sha(d["text"])}
    no_header = await http.post(_url(item["id"]), json=body)
    assert no_header.status_code == 403
    assert contract.SendRefusalBody(**no_header.json()).detail.code == "forbidden"
    monkeypatch.setattr(caller, "check_caller", _refuse)
    backend = await http.post(_url(item["id"]), headers=fx.UA, json=body)
    detail = contract.SendRefusalBody(**backend.json()).detail
    assert backend.status_code == 403 and detail.code == "forbidden"
    assert detail.reason == "backend_descendant"
    assert not seen(await _draft_row(d["id"])), "nothing recorded"


async def test_route_refuses_other_items_draft_and_wrong_sha(env):
    http = env
    a = await fx.add_item("s1", "a")
    b = await fx.add_item("s1", "b", thread=2)
    da = (await http.get(f"/api/inbox/items/{a['id']}/draft")).json()
    other = await http.post(_url(b["id"]), headers=fx.UA,
                            json={"draft_id": da["id"], "text_sha": text_sha(da["text"])})
    assert other.status_code == 409
    assert contract.SendRefusalBody(**other.json()).detail.code == "draft_mismatch"
    unknown = await http.post(_url(a["id"]), headers=fx.UA,
                              json={"draft_id": "drf_nope", "text_sha": text_sha(da["text"])})
    assert unknown.status_code == 409
    wrong = await http.post(_url(a["id"]), headers=fx.UA,
                            json={"draft_id": da["id"], "text_sha": text_sha(da["text"] + " edited")})
    assert wrong.status_code == 409
    assert contract.SendRefusalBody(**wrong.json()).detail.code == "text_mismatch"
    assert (await http.post(_url("nope"), headers=fx.UA,
                            json={"draft_id": da["id"], "text_sha": text_sha(da["text"])})).status_code == 404
    assert not seen(await _draft_row(da["id"])), "nothing recorded"


def test_route_is_in_the_contract():
    from routers.inbox import router
    served = {(m, r.path): r for r in router.routes for m in r.methods}
    route = served[("POST", "/api/inbox/items/{item_id}/draft/shown")]
    assert route.response_model is contract.DraftShownOut
    assert route.responses[403]["model"] is contract.SendRefusalBody
    assert "POST /api/inbox/items/{id}/draft/shown" in contract.__doc__
