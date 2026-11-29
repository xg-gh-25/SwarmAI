"""The Bots API (routers/bots.py): reads for the page; every change refused unless the
caller is the desktop UI (a process outside the backend's tree, core/inbox/caller.py) and
the request says it is a user action (design §3, §11 #2)."""
from __future__ import annotations

import os

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.bots import executor, store
from core.inbox import caller
from routers import bots as bots_router
from tests import bots_fixtures as bf
from tests.bots_fixtures import BOT

UA = {"X-Swarm-User-Action": "bots-change"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    ws = bf.make_workspace(tmp_path, monkeypatch, measures=("handled_share",))
    app = FastAPI()
    app.include_router(bots_router.router)
    return TestClient(app), ws


def _desktop(monkeypatch):
    monkeypatch.setattr(caller, "check_caller", lambda client, server: 4242)


CHANGES = [
    ("put", f"/api/bots/{BOT}/policy", {"policy": bf.POLICY}),
    ("put", f"/api/bots/{BOT}/goal", {"said": "Nobody who needs my reply is missed."}),
    ("put", f"/api/bots/{BOT}/watch", {"people": ["Sam"], "projects": []}),
    ("post", f"/api/bots/{BOT}/accept", {}),
    ("post", f"/api/bots/{BOT}/pause", None),
    ("post", f"/api/bots/{BOT}/resume", None),
    ("put", "/api/bots/brain-visibility/Alpha", {"visibility": "internal-ok"}),
]


def test_routes_refuse_backend_callers(client, monkeypatch):
    c, ws = client
    # 1. no user-action header
    for method, url, body in CHANGES:
        r = getattr(c, method)(url, json=body) if body is not None else getattr(c, method)(url)
        assert r.status_code == 403, url
    # 2. a process SwarmAI started: here the backend process itself (the real tree walk)
    real_check = caller.check_caller

    def backend_peer(client_addr, server_addr):
        reason = caller.in_backend_tree(os.getpid())
        raise caller.CallerRefused(reason)
    monkeypatch.setattr(caller, "check_caller", backend_peer)
    for method, url, body in CHANGES:
        kw = {"headers": UA, **({"json": body} if body is not None else {})}
        r = getattr(c, method)(url, **kw)
        assert r.status_code == 403 and r.json()["detail"]["reason"] == "backend_process", url
    # 3. the real check: the test client's peer is not a process it can find
    monkeypatch.setattr(caller, "check_caller", real_check)
    r = c.put(f"/api/bots/{BOT}/policy", json={"policy": bf.POLICY}, headers=UA)
    assert r.status_code == 403 and r.json()["detail"]["reason"] == "no_peer"
    # nothing was written by any refused call
    assert store.get_policy(BOT) is None and store.get_goal(BOT) is None
    assert store.get_accepted(BOT) == {} and store.all_visibility() == {}


def test_the_desktop_ui_changes_a_bot_and_reads_its_page(client, monkeypatch):
    c, ws = client
    _desktop(monkeypatch)
    assert c.put(f"/api/bots/{BOT}/policy", json={"policy": bf.POLICY}, headers=UA).status_code == 200
    bad = c.put(f"/api/bots/{BOT}/policy", json={"policy": {"act": {"send_reply": "auto"}}}, headers=UA)
    assert bad.status_code == 422
    assert c.put(f"/api/bots/{BOT}/goal", json={"said": "短"}, headers=UA).status_code == 422
    assert c.put(f"/api/bots/{BOT}/goal", json={"said": "Nobody who needs my reply is missed."},
                 headers=UA).status_code == 200
    r = c.post(f"/api/bots/{BOT}/accept", json={}, headers=UA)
    assert r.status_code == 200 and set(r.json()["scripts"]) == {"handled_share"}
    executor.record(BOT, "wake", wake="w1", outcome="done", measures={"handled_share": 0.4})
    page = c.get(f"/api/bots/{BOT}").json()
    assert page["status"] == "idle" and page["runtime"] == "local"
    assert page["goal"]["said"].startswith("Nobody") and page["policy"]["act"]["send_reply"] == "person"
    assert page["summary"]["measures"]["handled_share"][0]["value"] == 0.4
    assert page["summary"]["last_wakes"][0]["wake"] == "w1"
    assert c.post(f"/api/bots/{BOT}/pause", headers=UA).json()["status"] == "paused"
    assert c.post(f"/api/bots/{BOT}/resume", headers=UA).json()["status"] == "idle"
    assert c.get("/api/bots").json()[0]["id"] == BOT
    assert c.get("/api/bots/no-such").status_code == 404
    # Brain visibility, default owner-only
    assert c.get("/api/bots/brain-visibility").json()["brains"] == {"Alpha": "owner-only",
                                                                    "Beta": "owner-only"}
    assert c.put("/api/bots/brain-visibility/Alpha", json={"visibility": "internal-ok"},
                 headers=UA).status_code == 200
    assert c.get("/api/bots/brain-visibility").json()["brains"]["Alpha"] == "internal-ok"
    assert c.put("/api/bots/brain-visibility/Nope", json={"visibility": "internal-ok"},
                 headers=UA).status_code == 404
    assert c.put("/api/bots/brain-visibility/Alpha", json={"visibility": "public"},
                 headers=UA).status_code == 422


def test_a_non_local_bot_page_says_why(tmp_path, monkeypatch):
    bf.make_workspace(tmp_path, monkeypatch, runtime="cloud-desktop:office")
    app = FastAPI()
    app.include_router(bots_router.router)
    page = TestClient(app).get(f"/api/bots/{BOT}").json()
    assert page["status"] == "not_started" and "cloud-desktop:office" in page["status_reason"]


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
    _desktop(monkeypatch)
    bf.ready_bot(ws)
    pid = store.add_proposal(BOT, "# SOP v2\nAlso watch #launch.\n")
    executor.record(BOT, "escalation", escalation="e-sop", asks="policy-change-request",
                    summary="a new SOP to accept", proposal=pid)
    executor.record(BOT, "escalation", escalation="e-ask", asks="only-person-can-decide",
                    summary="Acme wants a discount")
    page = c.get(f"/api/bots/{BOT}").json()
    (prop,) = page["proposals"]
    assert prop["text"] == "# SOP v2\nAlso watch #launch.\n" and len(prop["sha"]) == 64
    bad = c.post(f"/api/bots/{BOT}/accept", json={"proposal_id": pid, "proposal_sha": "0" * 64}, headers=UA)
    assert bad.status_code == 422
    ok = c.post(f"/api/bots/{BOT}/accept", json={"proposal_id": pid, "proposal_sha": prop["sha"]}, headers=UA)
    assert ok.status_code == 200
    assert [i.id for i in authority._collect_bots(ws)] == [f"bot:{BOT}:review"], "one still open"
    assert c.post(f"/api/bots/{BOT}/escalations/e-ask/close", json={"why": "answered"}).status_code == 403
    assert c.post(f"/api/bots/{BOT}/escalations/e-ask/close", json={"why": "answered"},
                  headers=UA).status_code == 200
    assert authority._collect_bots(ws) == []
    assert c.post(f"/api/bots/{BOT}/escalations/e-ask/close", json={}, headers=UA).status_code == 404
