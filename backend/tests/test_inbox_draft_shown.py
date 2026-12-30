"""POST /api/inbox/items/{id}/draft/shown: the desktop UI records that it displayed a draft
(routers/inbox.py; design docs/design/2026-11-27-bots.md §18 item 8, §22).

Questions:
- does the route record shown_at / shown_sha only for the person (``require_person``,
  exactly as /send), only for the item's own draft and only
  with the sha256 of that draft's text, keeping the first time?
- does reading the draft (GET /draft, which has no caller check and makes the draft on
  its first read) or making one ever mark it shown?
"""
from __future__ import annotations

import hashlib

import pytest

from core.messages import drafts
from schemas import inbox as contract
from tests import inbox_fakes as fx
from tests.caller_helpers import NOT_PERSON


def text_sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def seen(row: dict) -> bool:
    """*row* is recorded as shown with the text it has now."""
    return bool(row["shown_at"]) and row["shown_sha"] == text_sha(row["text"])


@pytest.fixture
async def env(monkeypatch):
    await fx.clear()
    fx.install(fx.FakeSource())
    await fx.add_source()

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


async def test_get_draft_never_marks_shown(env):
    http = env
    item = await fx.add_item()
    first = (await http.get(f"/api/inbox/items/{item['id']}/draft")).json()   # makes the draft
    again = (await http.get(f"/api/inbox/items/{item['id']}/draft")).json()
    assert first["id"] == again["id"]
    row = await _draft_row(first["id"])
    assert row["shown_at"] is None and row["shown_sha"] == "" and not seen(row)
    redrafted = (await http.post(f"/api/inbox/items/{item['id']}/redraft")).json()
    assert not seen(await _draft_row(redrafted["id"]))


async def test_route_records_shown_once_and_keeps_the_first_time(env):
    http = env
    item = await fx.add_item()
    d = (await http.get(f"/api/inbox/items/{item['id']}/draft")).json()
    body = {"draft_id": d["id"], "text_sha": text_sha(d["text"])}
    r = await http.post(_url(item["id"]), json=body)
    assert r.status_code == 200, r.text
    out = contract.DraftShownOut(**r.json())
    row = await _draft_row(d["id"])
    assert out.draft_id == d["id"] and row["shown_at"] == out.shown_at
    assert row["shown_sha"] == text_sha(d["text"]) and seen(row)
    r2 = await http.post(_url(item["id"]), json=body)
    assert r2.status_code == 200 and r2.json()["shown_at"] == out.shown_at, "first time kept"


@pytest.mark.parametrize("who", NOT_PERSON, ids=lambda c: c.kind)
async def test_route_refuses_every_caller_but_the_person(env, who):
    http = env
    item = await fx.add_item()
    d = (await http.get(f"/api/inbox/items/{item['id']}/draft")).json()
    body = {"draft_id": d["id"], "text_sha": text_sha(d["text"])}
    http.caller["caller"] = who
    refused = await http.post(_url(item["id"]), json=body)
    assert refused.status_code == 403 and refused.json()["code"] == "not_the_person"
    assert not seen(await _draft_row(d["id"])), "nothing recorded"


async def test_route_refuses_other_items_draft_and_wrong_sha(env):
    http = env
    a = await fx.add_item("s1", "a")
    b = await fx.add_item("s1", "b", thread=2)
    da = (await http.get(f"/api/inbox/items/{a['id']}/draft")).json()
    other = await http.post(_url(b["id"]), json={"draft_id": da["id"], "text_sha": text_sha(da["text"])})
    assert other.status_code == 409
    assert contract.SendRefusalBody(**other.json()).detail.code == "draft_mismatch"
    unknown = await http.post(_url(a["id"]), json={"draft_id": "drf_nope", "text_sha": text_sha(da["text"])})
    assert unknown.status_code == 409
    wrong = await http.post(_url(a["id"]), json={"draft_id": da["id"], "text_sha": text_sha(da["text"] + " edited")})
    assert wrong.status_code == 409
    assert contract.SendRefusalBody(**wrong.json()).detail.code == "text_mismatch"
    assert (await http.post(_url("nope"), json={"draft_id": da["id"], "text_sha": text_sha(da["text"])})).status_code == 404
    assert not seen(await _draft_row(da["id"])), "nothing recorded"


def test_route_is_in_the_contract():
    from routers.inbox import router
    served = {(m, r.path): r for r in router.routes for m in r.methods}
    route = served[("POST", "/api/inbox/items/{item_id}/draft/shown")]
    assert route.response_model is contract.DraftShownOut
    assert route.responses[409]["model"] is contract.SendRefusalBody
    assert "POST /api/inbox/items/{id}/draft/shown" in contract.__doc__
