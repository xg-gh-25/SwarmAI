"""The Bots page's fixes of 2026-12-01 (Bots J): what the page needs from the API.

What is tested:
- reserved Bot ids: ``inputs``, ``templates``, ``review-sources`` are
  routes of the Bots API, never Bot ids (``definition.valid_bot_id``);
- every status carries a code and its parameters next to the English reason
  (``runner.bot_status``), and the card and the page send them (``status_code``,
  ``status_params``) so the page can say it in the person's language;
- a home whose every unmet code is transient (the machine is off, does not answer) is
  ``home_unavailable``: the runner keeps the Bot ``not_started`` (it is not woken) and the
  card says ``cant_run``; a home that can never run it is ``home_cannot``;
- the list and the page answer at once with the last known home check, marked
  ``home_checking``, while the machines are checked in the background; the time of a cold
  read with a home that does not answer is printed (the run's measure);
- inputs: any input kind whose source is ready can be added again after it was taken away,
  also one ``bot.yaml`` names but was never accepted; an unknown kind or one whose source is
  missing is refused; the page offers every ready kind the Bot does not read; the Inbox
  Bot's ``inbox`` input is never taken away;
- SOP proposals: declining is the person's, marks the proposal declined and closes the
  escalation that asked for it; a proposal accepted, declined, or whose escalation the
  person closed is no longer listed;
- accepting: the page carries the SOP and scripts as they are now with their hashes;
  ``POST /accept`` needs the hashes of what the page showed and refuses others (409).
Methodology: the Bots fixtures (tests/bots_fixtures), the Inbox Bot fixtures for the inputs,
the real store, runner and router on a bare FastAPI app with the person as the caller.
"""
from __future__ import annotations

import asyncio
import hashlib
import os
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient

from core.bots import executor, ledger, runner, runtime, store
from core.bots.definition import valid_bot_id
from routers import bots as bots_router
from tests import bots_fixtures as bf
from tests.bots_fixtures import BOT
from tests.caller_helpers import AGENT, PERSON, with_caller


@pytest.fixture(autouse=True)
def _no_home_checks_from_other_tests(monkeypatch):
    bf.reset_home_checks(monkeypatch)


def _app():
    app = FastAPI()
    app.include_router(bots_router.router)
    return app, with_caller(app)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ── ids ──────────────────────────────────────────────────────────────────────

def test_the_route_words_are_not_bot_ids():
    for word in ("inputs", "templates", "review-sources"):
        assert not valid_bot_id(word), word
    assert valid_bot_id("inbox") and valid_bot_id("inputs-bot")


# ── status codes ─────────────────────────────────────────────────────────────

def test_every_status_carries_a_code_and_its_parameters(tmp_path, monkeypatch):
    ws = bf.make_workspace(tmp_path, monkeypatch)
    codes = []

    def code():
        s = runner.bot_status(ws, BOT)
        codes.append(s.code)
        assert s.reason, "the English words stay, as the fallback"
        return s
    assert code().params == {}
    store.set_goal(BOT, "Nobody who needs my reply is missed.")
    code()
    store.accept(ws, BOT)
    assert code().state == runner.ONLINE
    store.set_paused(BOT, True)
    code()
    store.set_paused(BOT, False)
    for i in range(ledger.FAILURE_STREAK):
        executor.record(BOT, "wake", wake=f"w{i}", outcome="failed", reason="x")
    failing = code()
    # failed wakes are a fact under the state, never a state of their own
    assert failing.state == runner.ONLINE
    assert failing.params == {"failed": ledger.FAILURE_STREAK, "last_reason": "x"}
    # no goal of the person's is no missing setting: it works to its default goal
    assert codes == ["no_sop", "no_sop", "online", "paused", "online"]
    # a record changed outside the page names its kinds
    (store.bot_store_dir(BOT) / "goal.jsonl").write_text("", encoding="utf-8")
    changed = runner.bot_status(ws, BOT)
    assert changed.state == runner.CHANGED and changed.code == "changed"
    assert changed.params == {"kinds": ["goal"]}
    # a definition with problems lists them
    (ws / "Bots" / BOT / "bot.yaml").write_text("name: x\n", encoding="utf-8")
    broken = runner.bot_status(ws, BOT)
    assert broken.code == "definition_problems" and broken.params["problems"]


def test_the_card_and_the_page_send_the_code(tmp_path, monkeypatch):
    bf.make_workspace(tmp_path, monkeypatch)
    app, _who = _app()
    c = TestClient(app)
    card = c.get("/api/bots").json()[0]
    assert card["status"] == "not_started" and card["status_code"] == "no_sop"
    assert card["status_params"] == {} and card["status_reason"].startswith("its SOP is not accepted")
    assert card["home_checking"] is False
    page = c.get(f"/api/bots/{BOT}").json()
    assert page["status_code"] == "no_sop" and page["home_checking"] is False


def test_the_card_and_the_page_name_a_failing_bots_last_reason(tmp_path, monkeypatch):
    ws = bf.make_workspace(tmp_path, monkeypatch)
    bf.ready_bot(ws)
    for i in range(ledger.FAILURE_STREAK):
        executor.record(BOT, "wake", wake=f"w{i}", outcome="failed", reason=f"the model was unreachable {i}")
    app, _who = _app()
    c = TestClient(app)
    want = {"failed": ledger.FAILURE_STREAK, "last_reason": f"the model was unreachable {ledger.FAILURE_STREAK - 1}"}
    card = c.get("/api/bots").json()[0]
    assert card["status"] == "online" and card["status_code"] == "online" and card["status_params"] == want
    assert "tries again" in card["status_reason"]
    page = c.get(f"/api/bots/{BOT}").json()
    assert page["status_code"] == "online" and page["status_params"] == want


# ── a home that cannot run the Bot now ───────────────────────────────────────

def _home(defn_ws, unmet):
    defn = runner.load_bot(defn_ws, BOT)
    needs = runtime.bot_needs(defn)
    return runtime.HomeCheck(home=defn.runtime_home, accepted=False, unmet=tuple(unmet),
                             reasons=tuple(runtime.words(u, defn.runtime_home) for u in unmet),
                             needs=needs, at=time.time())


def test_a_home_that_does_not_answer_is_cant_run_and_not_woken(tmp_path, monkeypatch):
    ws = bf.make_workspace(tmp_path, monkeypatch, runtime="cloud-desktop:office")
    bf.ready_bot(ws)        # goal and the acceptance
    adapter = bf.install_adapter(monkeypatch, bf.FakeAdapter(threads=[bf.thread()]))
    runtime._CHECKS[BOT] = _home(ws, [runtime.NO_ANSWER])
    status = runner.bot_status(ws, BOT)
    assert status.state == runner.NOT_STARTED, "the runner does not wake it"
    assert status.code == "home_unavailable"
    assert status.params["place"] == "cloud-desktop:office"
    assert status.params["unmet"] == [runtime.NO_ANSWER]
    assert status.params["reasons"] == ["Cloud Desktop office does not answer now"]
    assert asyncio.run(runner.wake(BOT, {"kind": "manual"}, workspace=ws)) == runner.NOT_STARTED
    assert adapter.pending_calls == 0
    app, _who = _app()
    card = TestClient(app).get("/api/bots").json()[0]
    assert card["status"] == "cant_run" and card["status_code"] == "home_unavailable"
    # a stopped Hive too; a need it can never meet is not "can't run now"
    runtime._CHECKS[BOT] = _home(ws, [runtime.STOPPED, runtime.NO_ANSWER])
    assert runner.bot_status(ws, BOT).code == "home_unavailable"
    runtime._CHECKS[BOT] = _home(ws, [runtime.NO_ANSWER, "private"])
    assert runner.bot_status(ws, BOT).code == "home_cannot"
    assert TestClient(app).get("/api/bots").json()[0]["status"] == "not_started"


class _OffMachine:
    """A Swarm Out carrier whose machine is off: its offers take *wait* seconds (a probe
    of a machine that does not answer), then the machine is unreachable."""

    def __init__(self, wait: float) -> None:
        self.wait = wait

    async def offers(self, needs):
        from core.carriers.base import SSH, TIER_WARM, Offer
        await asyncio.sleep(self.wait)
        return [Offer(carrier=SSH, location_id="loc-office", name="office", tier=TIER_WARM,
                      blocked="unreachable", personal_channels=("inbox",), private_context=True)]


def test_the_list_answers_at_once_with_the_last_known_home_while_checking(tmp_path, monkeypatch, capsys):
    """Cold open with a Bot whose machine is off: the list and the page answer without
    waiting for the check (BOTS_MEASURE_PROBE_S: how long the machine's probe takes, the
    real bound being runtime.OFFERS_TIMEOUT_S); the check finishes in the background and a
    later read shows its result."""
    from core.carriers import registry
    probe = float(os.environ.get("BOTS_MEASURE_PROBE_S", "1.5"))
    ws = bf.make_workspace(tmp_path, monkeypatch, runtime="cloud-desktop:office")
    bf.ready_bot(ws)        # goal and the acceptance
    monkeypatch.setattr(registry, "carrier", lambda kind: _OffMachine(probe))
    app, _who = _app()
    with TestClient(app) as c:
        t0 = time.monotonic()
        cards = c.get("/api/bots").json()
        list_s = time.monotonic() - t0
        t0 = time.monotonic()
        page = c.get(f"/api/bots/{BOT}").json()
        page_s = time.monotonic() - t0
        print(f"\nMEASURE cold open, home probe {probe:.1f}s: GET /api/bots {list_s * 1000:.0f} ms, "
              f"GET /api/bots/{BOT} {page_s * 1000:.0f} ms")
        assert list_s < 1.0 and page_s < 1.0, (list_s, page_s)
        (card,) = cards
        assert card["home"] is None and card["home_checking"] is True
        assert card["status_code"] == "home_checking" and page["home_checking"] is True
        c.portal.call(asyncio.sleep, probe + 0.5)
        card = c.get("/api/bots").json()[0]
        assert card["home"] is not None and card["home"]["unmet"] == [runtime.NO_ANSWER]
        assert card["status"] == "cant_run"
        # the last known answer is shown at once while the next check runs
        monkeypatch.setattr(bots_router, "CHECK_FRESH_S", 0)
        t0 = time.monotonic()
        card = c.get("/api/bots").json()[0]
        assert time.monotonic() - t0 < 1.0
        assert card["status"] == "cant_run" and card["home_checking"] is True
        for task, _key in list(bots_router._CHECKING.values()):
            c.portal.call(lambda t=task: t.cancel())


# ── inputs ───────────────────────────────────────────────────────────────────

async def _inbox_bot(monkeypatch, tmp_path, outlook=True):
    from tests.test_bots_calendar_input import _setup
    ws, _slack = await _setup(monkeypatch, tmp_path, outlook=outlook)
    return ws


@pytest.fixture
async def _clean_inbox():
    """The Inbox sources these tests connect are removed after each (the database is the
    process's, and a later test reads which sources are connected)."""
    from tests import inbox_fakes as fx
    yield
    await fx.clear()


async def test_an_input_taken_away_can_be_added_again(tmp_path, monkeypatch, _clean_inbox):
    from core.bots.templates import INBOX_BOT
    ws = await _inbox_bot(monkeypatch, tmp_path)
    assert store.get_accepted(INBOX_BOT)["inputs"] == ["inbox", "calendar"]
    app, who = _app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1") as c:
        r = await c.delete(f"/api/bots/{INBOX_BOT}/inputs/calendar")
        assert r.status_code == 200 and r.json()["inputs"] == ["inbox"]
        page = (await c.get(f"/api/bots/{INBOX_BOT}")).json()
        assert page["offers"] == ["calendar"], "a ready input it does not read is offered"
        r = await c.post(f"/api/bots/{INBOX_BOT}/inputs/calendar")
        assert r.status_code == 200 and r.json()["inputs"] == ["inbox", "calendar"]
        # unknown kinds are refused
        assert (await c.post(f"/api/bots/{INBOX_BOT}/inputs/slack")).status_code == 422
        who["caller"] = AGENT
        assert (await c.post(f"/api/bots/{INBOX_BOT}/inputs/calendar")).status_code == 403


async def test_an_input_bot_yaml_names_but_never_accepted_can_be_added(tmp_path, monkeypatch, _clean_inbox):
    from core.bots.templates import INBOX_BOT
    from tests.test_bots_calendar_input import add_outlook_source
    ws = await _inbox_bot(monkeypatch, tmp_path, outlook=False)
    await add_outlook_source()
    path = ws / "Bots" / INBOX_BOT / "bot.yaml"
    # a session wrote the calendar into bot.yaml: the person never accepted it
    path.write_text(path.read_text(encoding="utf-8").replace("inputs: [inbox]", "inputs: [inbox, calendar]"),
                    encoding="utf-8")
    app, _who = _app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1") as c:
        page = (await c.get(f"/api/bots/{INBOX_BOT}")).json()
        assert page["definition"]["inputs"] == ["inbox", "calendar"]
        assert page["accepted"]["inputs"] == ["inbox"] and page["offers"] == ["calendar"]
        r = await c.post(f"/api/bots/{INBOX_BOT}/inputs/calendar")
        assert r.status_code == 200 and r.json()["inputs"] == ["inbox", "calendar"]


async def test_an_input_whose_source_is_missing_is_not_added(tmp_path, monkeypatch, _clean_inbox):
    """The checks the seed makes: the calendar needs an Outlook mail source, the Inbox a
    conversation source."""
    from database import db
    from core.bots.templates import INBOX_BOT
    ws = await _inbox_bot(monkeypatch, tmp_path, outlook=False)
    app, _who = _app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1") as c:
        assert (await c.post(f"/api/bots/{INBOX_BOT}/inputs/calendar")).status_code == 422
        assert (await c.get(f"/api/bots/{INBOX_BOT}")).json()["offers"] == []
        # another Bot reading only the calendar: the Inbox is offered while a conversation
        # source is connected, and refused once none is
        other = ws / "Bots" / "meet"
        (other / "scripts").mkdir(parents=True)
        (other / "bot.yaml").write_text("name: Meet\nkeeps: meetings\ninputs: [calendar]\ntriggers:\n"
                                        "  - timer: \"07:45\"\nruntime:\n  home: local\n", encoding="utf-8")
        (other / "SOP.md").write_text("# SOP\n", encoding="utf-8")
        store.accept(ws, "meet", inputs=["calendar"])
        assert (await c.get("/api/bots/meet")).json()["offers"] == ["inbox"]
        for row in await db.inbox_list_sources():
            await db.inbox_delete_source(row["id"])
        assert (await c.get("/api/bots/meet")).json()["offers"] == []
        assert (await c.post("/api/bots/meet/inputs/inbox")).status_code == 422
        assert store.get_accepted("meet")["inputs"] == ["calendar"]


async def test_the_inbox_bots_inbox_input_is_never_taken_away(tmp_path, monkeypatch, _clean_inbox):
    from core.bots.templates import INBOX_BOT
    ws = await _inbox_bot(monkeypatch, tmp_path)
    before = (ws / "Bots" / INBOX_BOT / "bot.yaml").read_text(encoding="utf-8")
    app, _who = _app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1") as c:
        r = await c.delete(f"/api/bots/{INBOX_BOT}/inputs/inbox")
    assert r.status_code == 422
    assert store.get_accepted(INBOX_BOT)["inputs"] == ["inbox", "calendar"]
    assert (ws / "Bots" / INBOX_BOT / "bot.yaml").read_text(encoding="utf-8") == before


# ── SOP proposals ────────────────────────────────────────────────────────────

def _proposal(text="# SOP v2\nAlso watch #launch.\n", esc="e-sop"):
    pid = store.add_proposal(BOT, text)
    executor.record(BOT, "escalation", escalation=esc, asks="sop-change-request",
                    summary="a new SOP to accept", proposal=pid)
    return pid


def test_decline_is_the_persons_and_closes_its_escalation(tmp_path, monkeypatch):
    from core import attention_authority as authority
    ws = bf.make_workspace(tmp_path, monkeypatch)
    bf.ready_bot(ws)        # goal and the acceptance
    pid = _proposal()
    app, who = _app()
    c = TestClient(app)
    who["caller"] = AGENT
    assert c.post(f"/api/bots/{BOT}/proposals/{pid}/decline").status_code == 403
    assert len(store.list_proposals(BOT)) == 1 and ledger.summary(BOT)["open_escalations"]
    who["caller"] = PERSON
    assert c.post(f"/api/bots/{BOT}/proposals/nosuch/decline").status_code == 404
    r = c.post(f"/api/bots/{BOT}/proposals/{pid}/decline")
    assert r.status_code == 200 and r.json() == {"declined": pid, "closed": 1}
    assert ledger.summary(BOT)["open_escalations"] == []
    closed = [x for x in ledger.read_ledger(BOT) if x["kind"] == "escalation_closed"]
    assert closed[-1]["why"] == "declined"
    assert c.get(f"/api/bots/{BOT}").json()["proposals"] == []
    assert authority._collect_bots(ws) == []
    assert c.post(f"/api/bots/{BOT}/proposals/{pid}/decline").status_code == 404, "decided already"
    # the SOP did not change
    assert "v2" not in (ws / "Bots" / BOT / "SOP.md").read_text(encoding="utf-8")


def test_decline_counts_every_escalation_it_closed(tmp_path, monkeypatch):
    """Two open escalations asking for the same proposal are both closed
    (executor.close_escalations_for_proposal matches on the proposal): the answer counts both."""
    ws = bf.make_workspace(tmp_path, monkeypatch)
    bf.ready_bot(ws)
    pid = store.add_proposal(BOT, "# SOP v3\n")
    for esc in ("e-a", "e-b"):
        executor.record(BOT, "escalation", escalation=esc, asks="sop-change-request",
                        summary=f"asked as {esc}", proposal=pid, text_sha=_sha("# SOP v3\n"))
    app, who = _app()
    who["caller"] = PERSON
    r = TestClient(app).post(f"/api/bots/{BOT}/proposals/{pid}/decline")
    assert r.status_code == 200 and r.json() == {"declined": pid, "closed": 2}
    assert ledger.summary(BOT)["open_escalations"] == []


def test_decline_leaves_another_pending_proposal_of_the_same_text(tmp_path, monkeypatch):
    """An older version could leave two pending proposals of one text, each with its own
    escalation: declining one closes only its own, as accepting does."""
    ws = bf.make_workspace(tmp_path, monkeypatch)
    bf.ready_bot(ws)
    p1, p2 = store.add_proposal(BOT, "# SOP v4\n"), store.add_proposal(BOT, "# SOP v4\n")
    for esc, pid in (("e-1", p1), ("e-2", p2)):
        executor.record(BOT, "escalation", escalation=esc, asks="sop-change-request",
                        summary="a new SOP", proposal=pid, text_sha=_sha("# SOP v4\n"))
    app, who = _app()
    who["caller"] = PERSON
    r = TestClient(app).post(f"/api/bots/{BOT}/proposals/{p1}/decline")
    assert r.status_code == 200 and r.json() == {"declined": p1, "closed": 1}
    assert [e["escalation"] for e in ledger.summary(BOT)["open_escalations"]] == ["e-2"]


def test_store_decline_marks_only_a_pending_proposal():
    pid = store.add_proposal(BOT, "# v3\n")
    assert store.decline_proposal(BOT, pid) is True
    assert store.decline_proposal(BOT, pid) is False
    assert store.decline_proposal(BOT, "nosuch") is False
    (listed,) = store.list_proposals(BOT)
    assert listed["id"] == pid and listed["declined_at"], "kept on disk, marked declined"


def test_a_decided_proposal_is_not_listed(tmp_path, monkeypatch):
    ws = bf.make_workspace(tmp_path, monkeypatch)
    bf.ready_bot(ws)        # goal and the acceptance
    app, _who = _app()
    c = TestClient(app)
    done = _proposal("# done with Done\n", esc="e-done")
    # before this fix the page offered Done on the escalation alone: that decided it
    assert executor.close_escalation(BOT, "e-done", "answered")
    waiting = _proposal("# still waiting\n", esc="e-wait")
    alone = store.add_proposal(BOT, "# a proposal no escalation names\n")
    listed = [p["id"] for p in c.get(f"/api/bots/{BOT}").json()["proposals"]]
    assert done not in listed and set(listed) == {waiting, alone}


# ── accepting what the page showed ───────────────────────────────────────────

def test_accept_needs_the_shas_of_what_the_page_showed(tmp_path, monkeypatch):
    ws = bf.make_workspace(tmp_path, monkeypatch, measures=("handled_share",))
    app, _who = _app()
    c = TestClient(app)
    page = c.get(f"/api/bots/{BOT}").json()
    sop = (ws / "Bots" / BOT / "SOP.md").read_text(encoding="utf-8")
    code = (ws / "Bots" / BOT / "scripts" / "handled_share.py").read_text(encoding="utf-8")
    assert page["current"]["sop"] == {"text": sop, "sha": _sha(sop)}
    assert page["current"]["scripts"] == [{"measure": "handled_share", "code": code, "sha": _sha(code)}]
    shown = {"sop_sha": _sha(sop), "scripts": {"handled_share": _sha(code)}}
    assert c.post(f"/api/bots/{BOT}/accept", json={}).status_code == 422, "nothing shown"
    # the SOP changed after the page was read
    (ws / "Bots" / BOT / "SOP.md").write_text("# changed by a session\n", encoding="utf-8")
    r = c.post(f"/api/bots/{BOT}/accept", json=shown)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "changed"
    assert store.get_accepted(BOT) == {}
    (ws / "Bots" / BOT / "SOP.md").write_text(sop, encoding="utf-8")
    bad = {**shown, "scripts": {"handled_share": "0" * 64}}
    assert c.post(f"/api/bots/{BOT}/accept", json=bad).status_code == 409
    assert store.get_accepted(BOT) == {}
    r = c.post(f"/api/bots/{BOT}/accept", json=shown)
    assert r.status_code == 200 and r.json()["sop_sha"] == _sha(sop)
    # a proposal is accepted with the scripts shown too, and only the text shown
    pid = _proposal("# SOP v2\n")
    prop = c.get(f"/api/bots/{BOT}").json()["proposals"][0]
    before = store.get_accepted(BOT)
    r = c.post(f"/api/bots/{BOT}/accept", json={"proposal_id": pid, "proposal_sha": prop["sha"]})
    assert r.status_code == 422, "no scripts: nothing shown"
    r = c.post(f"/api/bots/{BOT}/accept", json={"proposal_id": pid, "proposal_sha": prop["sha"],
                                                "scripts": {"handled_share": "0" * 64}})
    assert r.status_code == 409
    r = c.post(f"/api/bots/{BOT}/accept", json={"proposal_id": pid, "proposal_sha": "0" * 64,
                                                "scripts": shown["scripts"]})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "changed"
    assert store.get_accepted(BOT) == before
    assert (ws / "Bots" / BOT / "SOP.md").read_text(encoding="utf-8") == sop, "a refused accept writes nothing"
    r = c.post(f"/api/bots/{BOT}/accept", json={"proposal_id": pid, "proposal_sha": prop["sha"],
                                                "scripts": shown["scripts"]})
    assert r.status_code == 200 and store.get_accepted(BOT)["sop"]["text"] == "# SOP v2\n"

