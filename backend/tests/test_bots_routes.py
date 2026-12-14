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


@pytest.fixture(autouse=True)
def _no_home_checks_from_other_tests(monkeypatch):
    bf.reset_home_checks(monkeypatch)



@pytest.fixture
def client(tmp_path, monkeypatch):
    ws = bf.make_workspace(tmp_path, monkeypatch, measures=("handled_share",))
    app = FastAPI()
    app.include_router(bots_router.router)
    tc = TestClient(app)
    tc.caller = with_caller(app)          # the person; a test may change it
    return tc, ws


CHANGES = [
    ("put", f"/api/bots/{BOT}/policy", {"policy": bf.POLICY}),
    ("put", f"/api/bots/{BOT}/goal", {"said": "Nobody who needs my reply is missed."}),
    ("put", f"/api/bots/{BOT}/watch", {"people": ["Sam"], "projects": []}),
    ("post", f"/api/bots/{BOT}/accept", {}),
    ("post", f"/api/bots/{BOT}/pause", None),
    ("post", f"/api/bots/{BOT}/resume", None),
    ("put", "/api/bots/brain-visibility/Alpha", {"visibility": "internal-ok"}),
    ("post", f"/api/bots/{BOT}/inputs/calendar", None),
    ("post", f"/api/bots/{BOT}/escalations/e-ask/close", {}),
    ("post", f"/api/bots/{BOT}/loops/i-1/close", {}),
    ("post", f"/api/bots/{BOT}/reply-classes/approve", {"escalation": "ac-1"}),
    ("post", f"/api/bots/{BOT}/reply-classes/c-1/demote", {}),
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
    assert store.get_policy(BOT) is None and store.get_goal(BOT) is None
    assert store.get_accepted(BOT) == {} and store.all_visibility() == {}
    assert not store.is_paused(BOT)


def test_the_person_changes_a_bot_and_reads_its_page(client):
    c, ws = client
    assert c.put(f"/api/bots/{BOT}/policy", json={"policy": bf.POLICY}).status_code == 200
    bad = c.put(f"/api/bots/{BOT}/policy", json={"policy": {"act": {"send_reply": "auto"}}})
    assert bad.status_code == 422
    assert c.put(f"/api/bots/{BOT}/goal", json={"said": "短"}).status_code == 422
    assert c.put(f"/api/bots/{BOT}/goal", json={"said": "Nobody who needs my reply is missed."}).status_code == 200
    # Accept sends the hashes of the SOP and scripts the page showed (``current``)
    now = c.get(f"/api/bots/{BOT}").json()["current"]
    r = c.post(f"/api/bots/{BOT}/accept", json={
        "sop_sha": now["sop"]["sha"], "scripts": {x["measure"]: x["sha"] for x in now["scripts"]}})
    assert r.status_code == 200 and set(r.json()["scripts"]) == {"handled_share"}
    executor.record(BOT, "wake", wake="w1", outcome="done", measures={"handled_share": 0.4})
    page = c.get(f"/api/bots/{BOT}").json()
    assert page["status"] == "idle" and page["runtime"] == "local"
    assert page["goal"]["said"].startswith("Nobody") and page["policy"]["act"]["send_reply"] == "person"
    assert page["summary"]["measures"]["handled_share"][0]["value"] == 0.4
    assert page["summary"]["last_wakes"][0]["wake"] == "w1"
    assert c.post(f"/api/bots/{BOT}/pause").json()["status"] == "paused"
    assert c.post(f"/api/bots/{BOT}/resume").json()["status"] == "idle"
    assert c.get("/api/bots").json()[0]["id"] == BOT
    assert c.get("/api/bots/no-such").status_code == 404
    # Brain visibility, default owner-only
    assert c.get("/api/bots/brain-visibility").json()["brains"] == {"Alpha": "owner-only",
                                                                    "Beta": "owner-only"}
    assert c.put("/api/bots/brain-visibility/Alpha", json={"visibility": "internal-ok"}).status_code == 200
    assert c.get("/api/bots/brain-visibility").json()["brains"]["Alpha"] == "internal-ok"
    assert c.put("/api/bots/brain-visibility/Nope", json={"visibility": "internal-ok"}).status_code == 404
    assert c.put("/api/bots/brain-visibility/Alpha", json={"visibility": "public"}).status_code == 422


def test_resuming_a_bot_wakes_it_once_on_each_input_it_wakes_on(client, monkeypatch):
    """What came in while a Bot was paused or stopped was reported by its inputs then and
    is not reported again: resuming wakes it once per input it wakes on, pausing never."""
    from core.bots import triggers
    from core.bots.definition import load_bot
    c, ws = client
    woken = []
    monkeypatch.setattr(triggers, "request_wake", lambda bot_id, trigger, hosted=False: woken.append((bot_id, trigger)))
    defn = load_bot(ws, BOT)
    expected = [(BOT, {"kind": "input", "value": k}) for k in defn.inputs if defn.wakes_on_input(k)]
    assert expected, "the fixture Bot wakes on an input"
    assert c.post(f"/api/bots/{BOT}/pause").status_code == 200
    assert woken == []
    assert c.post(f"/api/bots/{BOT}/resume").status_code == 200
    assert woken == expected
    # a wake that cannot be requested leaves the resume standing
    def broken(*_a, **_k):
        raise RuntimeError("no loop")
    monkeypatch.setattr(triggers, "request_wake", broken)
    c.post(f"/api/bots/{BOT}/pause")
    assert c.post(f"/api/bots/{BOT}/resume").status_code == 200 and not store.is_paused(BOT)


def test_a_non_local_bot_page_says_why(tmp_path, monkeypatch):
    bf.make_workspace(tmp_path, monkeypatch, runtime="cloud-desktop:office")
    app = FastAPI()
    app.include_router(bots_router.router)
    page = TestClient(app).get(f"/api/bots/{BOT}").json()
    assert page["status"] == "not_started" and page["runtime"] == "cloud-desktop:office"
    # no such machine here: the home check says so in words (core/bots/runtime)
    assert page["home"]["accepted"] is False
    assert page["home"]["reasons"] == ["Swarm Out has no Cloud Desktop office"]


def test_a_page_read_checks_a_machine_home_again_for_new_needs(tmp_path, monkeypatch):
    """A fresh check made for other needs (the policy changed) does not count: the page
    checks again instead of showing the Bot as not checked."""
    from core.bots import runtime
    ws = bf.make_workspace(tmp_path, monkeypatch, runtime="cloud-desktop:office")
    bf.ready_bot(ws)
    calls = []

    async def check_home(bot_id, defn, policy):
        calls.append(policy.personal)
        got = runtime.check("cloud-desktop:office", runtime.bot_needs(defn, policy), [], {})
        runtime._CHECKS[bot_id] = got
        return got
    monkeypatch.setattr(runtime, "check_home", check_home)
    import asyncio
    app = FastAPI()
    app.include_router(bots_router.router)
    with TestClient(app) as c:
        c.get(f"/api/bots/{BOT}")
        c.portal.call(asyncio.sleep, 0.05)      # the check runs in the background
        c.get(f"/api/bots/{BOT}")
        assert calls == [("counterpart-history",)], "a fresh check for the same needs is reused"
        store.set_policy(BOT, {**bf.POLICY, "read": {"brains": "all", "personal": []}})
        page = c.get(f"/api/bots/{BOT}").json()
        c.portal.call(asyncio.sleep, 0.05)
        assert calls == [("counterpart-history",), ()]
        assert page["home_checking"] is True, "the read did not wait for the new check"
        page = c.get(f"/api/bots/{BOT}").json()
    assert page["home"] is not None and page["home"]["reasons"] == ["Swarm Out has no Cloud Desktop office"]


def test_a_slow_home_check_is_never_waited_for_nor_started_twice(tmp_path, monkeypatch):
    """The page never waits for a machine that does not answer: it shows the Bot as not
    checked yet (``home_checking``), and a second read while that check runs starts no
    other one; a check for other needs (the policy changed) is started anew, and one past
    CHECK_DEADLINE_S is ended so the next read checks again."""
    import asyncio
    import time
    from core.bots import runtime
    ws = bf.make_workspace(tmp_path, monkeypatch, runtime="cloud-desktop:office")
    bf.ready_bot(ws)
    started = []

    async def never_answers(bot_id, defn, policy):
        started.append(policy.personal)
        await asyncio.Event().wait()
    monkeypatch.setattr(runtime, "check_home", never_answers)
    monkeypatch.setattr(bots_router, "_CHECKING", {})
    app = FastAPI()
    app.include_router(bots_router.router)
    with TestClient(app) as c:
        t0 = time.monotonic()
        page = c.get(f"/api/bots/{BOT}").json()
        assert time.monotonic() - t0 < 1
        assert page["home"] is None and page["status_reason"].startswith("checking whether")
        assert page["home_checking"] is True and page["status_code"] == "home_checking"
        assert c.get("/api/bots").status_code == 200
        c.portal.call(asyncio.sleep, 0.05)
        assert started == [("counterpart-history",)], "the running check is left running, not started again"
        first = bots_router._CHECKING[BOT][0]
        store.set_policy(BOT, {**bf.POLICY, "read": {"brains": "all", "personal": []}})
        c.get(f"/api/bots/{BOT}")
        c.portal.call(asyncio.sleep, 0.05)
        assert started == [("counterpart-history",), ()], "a check for other needs is started anew"
        # the check for the old needs is cancelled: its late answer never overwrites the new one
        assert c.portal.call(lambda: first.cancelled()) is True
        monkeypatch.setattr(bots_router, "CHECK_DEADLINE_S", 0.05)
        store.set_policy(BOT, bf.POLICY)
        c.get(f"/api/bots/{BOT}")                         # started with the short deadline
        time.sleep(0.3)
        c.get(f"/api/bots/{BOT}")
        c.portal.call(asyncio.sleep, 0.05)
        assert started[-2:] == [("counterpart-history",), ("counterpart-history",)], \
            "a check past its deadline was ended: the next read checks again"
        for task, _key in list(bots_router._CHECKING.values()):
            c.portal.call(lambda t=task: t.cancel())


def test_the_homes_of_several_bots_are_checked_at_once_and_late_failures_logged(tmp_path, monkeypatch, caplog):
    import asyncio
    import logging
    import shutil
    import time
    from core.bots import runtime
    ws = bf.make_workspace(tmp_path, monkeypatch, runtime="cloud-desktop:office")
    shutil.copytree(ws / "Bots" / BOT, ws / "Bots" / "mail-bot")
    started = []

    async def slow_then_fails(bot_id, defn, policy):
        started.append(bot_id)
        await asyncio.sleep(0.4)
        raise RuntimeError("the machine went away")
    monkeypatch.setattr(runtime, "check_home", slow_then_fails)
    app = FastAPI()
    app.include_router(bots_router.router)
    with TestClient(app) as c, caplog.at_level(logging.WARNING, logger="routers.bots"):
        t0 = time.monotonic()
        cards = c.get("/api/bots").json()
        took = time.monotonic() - t0
        assert took < 0.3, f"the list did not wait for the checks ({took:.2f}s)"
        assert [x["home_checking"] for x in cards] == [True, True]
        c.portal.call(asyncio.sleep, 0.6)
        assert sorted(started) == [BOT, "mail-bot"]
        assert not any(t.done() is False for t, _k in bots_router._CHECKING.values()), \
            "both checks ran at once: done within one check's time"
        # a check that fails after the page answered is logged, not left unread
        bots_router._CHECKING.clear()
        caplog.clear()
        c.get(f"/api/bots/{BOT}")
        assert not any("home check" in r.getMessage() for r in caplog.records), "it had not failed yet"
        c.portal.call(asyncio.sleep, 0.6)
    assert any("the home check of inbox-bot failed (RuntimeError)" in r.getMessage() for r in caplog.records)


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
        d["measure_sandbox"] = None     # this machine's sandbox: not the fixture's to pin
    assert page == fixture


def test_a_proposal_is_shown_whole_and_accepting_it_answers_its_escalation(client, monkeypatch):
    from core import attention_authority as authority
    c, ws = client
    bf.ready_bot(ws)
    pid = store.add_proposal(BOT, "# SOP v2\nAlso watch #launch.\n")
    executor.record(BOT, "escalation", escalation="e-sop", asks="policy-change-request",
                    summary="a new SOP to accept", proposal=pid)
    executor.record(BOT, "escalation", escalation="e-ask", asks="only-person-can-decide",
                    summary="Acme wants a discount")
    page = c.get(f"/api/bots/{BOT}").json()
    (prop,) = page["proposals"]
    assert prop["text"] == "# SOP v2\nAlso watch #launch.\n" and len(prop["sha"]) == 64
    # the scripts the page showed go with it (test_bots_page_fixes has the refusals)
    scripts = {x["measure"]: x["sha"] for x in page["current"]["scripts"]}
    bad = c.post(f"/api/bots/{BOT}/accept", json={"proposal_id": pid, "proposal_sha": "0" * 64, "scripts": scripts})
    assert bad.status_code == 409
    ok = c.post(f"/api/bots/{BOT}/accept", json={"proposal_id": pid, "proposal_sha": prop["sha"], "scripts": scripts})
    assert ok.status_code == 200
    assert [i.id for i in authority._collect_bots(ws)] == [f"bot:{BOT}:review"], "one still open"
    c.caller["caller"] = AGENT
    assert c.post(f"/api/bots/{BOT}/escalations/e-ask/close", json={"why": "answered"}).status_code == 403
    c.caller["caller"] = PERSON
    assert c.post(f"/api/bots/{BOT}/escalations/e-ask/close", json={"why": "answered"}).status_code == 200
    assert authority._collect_bots(ws) == []
    assert c.post(f"/api/bots/{BOT}/escalations/e-ask/close", json={}).status_code == 404
