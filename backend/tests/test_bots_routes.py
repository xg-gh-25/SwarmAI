"""The Bots API (routers/bots.py): reads for the page; every change refused (403) unless
the caller is the person (``caller_identity.require_person``, design §3, §11 #2)."""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.bots import executor, store
from routers import bots as bots_router
from tests import bots_fixtures as bf
from tests.bots_fixtures import BOT
from tests.caller_helpers import AGENT, NOT_PERSON, PERSON, with_caller



@pytest.fixture
def client(tmp_path, monkeypatch):
    ws = bf.make_workspace(tmp_path, monkeypatch)
    app = FastAPI()
    app.include_router(bots_router.router)
    tc = TestClient(app)
    tc.caller = with_caller(app)          # the person; a test may change it
    return tc, ws


CHANGES = [
    ("put", f"/api/bots/{BOT}/goal", {"said": "Nobody who needs my reply is missed."}),
    ("put", f"/api/bots/{BOT}/watch", {"people": ["Sam"], "projects": []}),
    ("post", f"/api/bots/{BOT}/accept", {}),
    ("post", f"/api/bots/{BOT}/pause", None),
    ("post", f"/api/bots/{BOT}/resume", None),
    ("post", f"/api/bots/{BOT}/inputs/calendar", None),
    ("post", f"/api/bots/{BOT}/escalations/e-ask/close", {}),
    ("post", f"/api/bots/{BOT}/loops/i-1/close", {}),
]


@pytest.mark.parametrize("who", NOT_PERSON, ids=lambda c: c.kind)
def test_every_change_is_the_persons(client, who):
    """An agent, a job, the system or a keyless caller changes nothing: 403 naming the
    decision, before anything is read or written."""
    c, ws = client
    c.caller["caller"] = who
    for method, url, body in CHANGES:
        r = getattr(c, method)(url, json=body) if body is not None else getattr(c, method)(url)
        assert r.status_code == 403, url
        assert "the person's decision" in r.json()["detail"] and who.kind in r.json()["detail"], url
    # nothing was written by any refused call
    assert store.get_goal(BOT) is None and store.get_accepted(BOT) == {}
    assert not store.is_paused(BOT)


def test_the_person_changes_a_bot_and_reads_its_page(client):
    c, ws = client
    assert c.put(f"/api/bots/{BOT}/goal", json={"said": "短"}).status_code == 422
    assert c.put(f"/api/bots/{BOT}/goal", json={"said": "Nobody who needs my reply is missed."}).status_code == 200
    # Accept sends the hash of the SOP the page showed (``current``)
    now = c.get(f"/api/bots/{BOT}").json()["current"]
    r = c.post(f"/api/bots/{BOT}/accept", json={
        "sop_sha": now["sop"]["sha"]})
    assert r.status_code == 200 and r.json()["sop_sha"] == now["sop"]["sha"]
    executor.record(BOT, "wake", wake="w1", outcome="done", measures={"handled_share": 0.4})
    page = c.get(f"/api/bots/{BOT}").json()
    assert page["status"] == "online"
    assert page["goal"]["said"].startswith("Nobody")
    assert page["summary"]["measures"]["handled_share"][0]["value"] == 0.4
    assert page["summary"]["last_wakes"][0]["wake"] == "w1"
    assert c.post(f"/api/bots/{BOT}/pause").json()["status"] == "paused"
    assert c.post(f"/api/bots/{BOT}/resume").json()["status"] == "online"
    assert c.get("/api/bots").json()[0]["id"] == BOT
    assert c.get("/api/bots/no-such").status_code == 404


def test_resuming_a_bot_asks_the_runtime_to_check_it_now(client, monkeypatch):
    """What came in while a Bot was paused is past its cursor: resuming asks the runtime to
    check that Bot at once (a hint; its next check finds the same work), pausing never."""
    from core.bots import triggers
    c, ws = client
    asked = []
    monkeypatch.setattr(triggers, "check_now", lambda kind=None, bot_id=None: asked.append((kind, bot_id)))
    assert c.post(f"/api/bots/{BOT}/pause").status_code == 200
    assert asked == []
    assert c.post(f"/api/bots/{BOT}/resume").status_code == 200
    assert asked == [(None, BOT)]
    # a check that cannot be asked for leaves the resume standing
    def broken(*_a, **_k):
        raise RuntimeError("no loop")
    monkeypatch.setattr(triggers, "check_now", broken)
    c.post(f"/api/bots/{BOT}/pause")
    assert c.post(f"/api/bots/{BOT}/resume").status_code == 200 and not store.is_paused(BOT)


def test_the_page_of_the_fixture_ledger_is_the_desktop_fixture(client, monkeypatch):
    """The Bots card's test renders desktop/.../__fixtures__/bot-page.json: this keeps it the
    page this API answers for the fixture ledger (tests/fixtures/bots/ledger.jsonl)."""
    import json
    import shutil
    from pathlib import Path
    from core.bots import ledger
    c, ws = client
    bf.ready_bot(ws)
    here = Path(__file__).resolve().parent
    shutil.copy(here / "fixtures" / "bots" / "ledger.jsonl", ledger.ledger_path(BOT))
    page = c.get(f"/api/bots/{BOT}").json()
    fixture = json.loads((here.parents[1] / "desktop" / "src" / "components" / "layout"
                          / "__fixtures__" / "bot-page.json").read_text(encoding="utf-8"))
    for d in (page, fixture):
        d["goal"]["at"] = None
        d["accepted"]["at"] = None
        d["report"] = None      # the last 7 days counted from now: shown, not pinned here
    assert page == fixture


def test_a_proposal_is_shown_whole_and_accepting_it_answers_its_escalation(client, monkeypatch):
    from core import attention_authority as authority
    c, ws = client
    bf.ready_bot(ws)
    pid = store.add_proposal(BOT, "# SOP v2\nAlso watch #launch.\n")
    executor.record(BOT, "escalation", escalation="e-sop", asks="sop-change-request",
                    summary="a new SOP to accept", proposal=pid)
    executor.record(BOT, "escalation", escalation="e-ask", asks="only-person-can-decide",
                    summary="Acme wants a discount")
    page = c.get(f"/api/bots/{BOT}").json()
    (prop,) = page["proposals"]
    assert prop["text"] == "# SOP v2\nAlso watch #launch.\n" and len(prop["sha"]) == 64
    # the proposal and its escalation are one decision; the ask another (core/bots/cards)
    assert page["attention_count"] == 2
    bad = c.post(f"/api/bots/{BOT}/accept", json={"proposal_id": pid, "proposal_sha": "0" * 64})
    assert bad.status_code == 409
    ok = c.post(f"/api/bots/{BOT}/accept", json={"proposal_id": pid, "proposal_sha": prop["sha"]})
    assert ok.status_code == 200
    assert c.get(f"/api/bots/{BOT}").json()["attention_count"] == 1, "one still open"
    assert authority._collect_bots(ws) == [], "counted on the Bots page, never in Needs You"
    c.caller["caller"] = AGENT
    assert c.post(f"/api/bots/{BOT}/escalations/e-ask/close", json={"why": "answered"}).status_code == 403
    c.caller["caller"] = PERSON
    assert c.post(f"/api/bots/{BOT}/escalations/e-ask/close", json={"why": "answered"}).status_code == 200
    assert c.get(f"/api/bots/{BOT}").json()["attention_count"] == 0
    assert authority._collect_bots(ws) == []
    assert c.post(f"/api/bots/{BOT}/escalations/e-ask/close", json={}).status_code == 404
