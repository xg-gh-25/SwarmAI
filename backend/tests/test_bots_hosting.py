"""A Bot whose home is another machine (core/bots/hosting.py, the Host; core/bots/hosted.py
and routers/hive_bots.py, the machine; design docs/design/2026-11-27-bots.md §7, B4).

Questions: (1) does the Host push the Bot's package through the Hive API, the machine keep
it, run the wake there and keep its records in its outbox, and the Host pull them into its
own ledger (the only writer), proposals stored here, nothing taken twice, and the package
removed once the Bot no longer runs there; (2) is a Bot whose home is elsewhere never
woken here; (3) is a pulled record that may not be taken skipped; (4) does a package past
its lease, or paused, not wake, while a failing one still wakes; (5) do the machine's routes serve only a Hive that stays
and keep only a valid package?
"""
from __future__ import annotations

import asyncio
import time
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.bots import hosted, hosting, ledger, record_hashes, runner, runtime, store
from core.bots.inputs import PersonalFact
from core.carriers.base import SSH, TIER_WARM, Offer
from core.caller_identity import HIVE, CallerRefused
from routers import hive_bots
from tests.caller_helpers import with_caller
from tests import bots_fixtures as bf
from tests.bots_fixtures import BOT, FakeUnit

TODAY = date(2026, 11, 27)
HOME = "cloud-desktop:dev"
MACHINE = Offer(SSH, "id-dev", "dev", TIER_WARM, reaches_private=True, personal_channels=("inbox",),
                private_context=True, always_on=True)


@pytest.fixture(autouse=True)
def _no_home_checks_from_other_tests(monkeypatch):
    bf.reset_home_checks(monkeypatch)



def _hive_app(caller=HIVE) -> FastAPI:
    """The machine's Hive API; every request is the Host's (*caller* ``hive``: the
    hive.serve.bot_* routes are the Host's call, core/caller_policy), or, with
    *caller* None, whoever the test's own middleware identifies."""
    app = FastAPI()
    if caller is not None:
        with_caller(app, caller)
    app.include_router(hive_bots.router, prefix="/api/hive")
    return app


@pytest.fixture
def machine(tmp_path, monkeypatch):
    """A Host workspace whose Bot lives on Cloud Desktop dev; the machine's Hive API is
    served in process (the same app data dir holds both sides: they use different folders)."""
    from core.carriers import registry
    monkeypatch.setenv("SWARMAI_MODE", "hive")         # the routes: served by a Hive
    monkeypatch.delenv("SWARMAI_CARRIER", raising=False)
    ws = bf.make_workspace(tmp_path, monkeypatch, runtime=HOME, measures=("handled_share",))
    bf.ready_bot(ws)
    state = {"offers": [MACHINE], "calls": []}

    async def carrier_offers(kind):
        return list(state["offers"]) if kind == SSH else []

    async def answers(offers):
        return {o.location_id: 1 for o in offers}

    async def record(carrier, location_id):
        assert (carrier, location_id) == (SSH, "id-dev")
        return {"id": "id-dev", "name": "dev"}

    app = _hive_app()

    def client_for(inst, timeout=None):
        async def log(request):
            state["calls"].append((request.method, request.url.path))
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://dev",
                                 event_hooks={"request": [log]})
    monkeypatch.setattr(runtime, "_carrier_offers", carrier_offers)
    monkeypatch.setattr(runtime, "_hosting", answers)
    monkeypatch.setattr(hosting, "_record", record)
    monkeypatch.setattr(registry, "client_for", client_for)
    return ws, state


def _remote_wake(ws, monkeypatch, research_text):
    adapter = bf.install_adapter(monkeypatch, bf.FakeAdapter(
        threads=[bf.thread("t1")], personal=[PersonalFact("counterpart-history", "u-priya", "6 mails")]))
    bf.install_recall(monkeypatch, {"Alpha": [FakeUnit("a1a1a1a1", "Projects/Alpha/TECH.md", 3, "Alpha.")]})
    bf.install_reader(monkeypatch, {"projects": ["Alpha"], "people": ["u-priya"], "ask_kind": "review",
                                    "due": "2026-11-28", "needs_reply": True, "commitments": []})
    bf.install_research(monkeypatch, research_text)
    out = asyncio.run(runner.wake(BOT, {"kind": "timer", "value": "08:00"}, workspace=ws, today=TODAY,
                                  hosted=True))
    return out, adapter


def test_push_wake_pull_roundtrip(machine, monkeypatch):
    ws, state = machine
    # 1. the Host pushes the package; the machine keeps it; nothing is in this ledger
    asyncio.run(hosting.sync_all(ws))
    pkg = hosted.get_package(BOT)
    assert pkg["policy"]["read"]["personal"] == ["counterpart-history"]
    assert pkg["goal"] == "Nobody who needs my reply is missed." and pkg["sop"].startswith("# SOP")
    assert pkg["lease_until"] > time.time() + 6 * 24 * 3600 and pkg["after"] == 0
    assert hosting.read_hosting(BOT)["location_id"] == "id-dev"
    assert ("PUT", f"/api/hive/bots/{BOT}") in state["calls"]

    # 2. the Bot wakes there: the records go to its outbox, never to a ledger
    text = bf.actions_block([{"action": "draft_reply", "thread": "t1", "args": {}},
                             {"action": "track_item", "thread": "t1", "args": {"what": "send the plan", "due": "2026-11-29"}},
                             {"action": "propose_sop_change", "thread": None,
                              "args": {"text": "# SOP v2\nAlso watch #launch.", "summary": "watch #launch"}}],
                            [{"thread": "t1", "text": "Alpha.", "brain": "Alpha", "unit": "a1a1a1a1"}])
    out, adapter = _remote_wake(ws, monkeypatch, text)
    assert out == "done" and adapter.drafts and adapter.drafts[0][0] == "t1"
    assert ledger.read_ledger(BOT) == []
    assert [r["kind"] for r in hosted.records_after(BOT, 0)] == ["started", "open", "escalation", "wake"]

    # 3. the Host pulls them into its own ledger, marked with where they ran
    asyncio.run(hosting.sync_all(ws))
    rows = ledger.read_ledger(BOT)
    assert [r["kind"] for r in rows] == ["open", "escalation", "wake"]
    assert all(r["ran_at"] == HOME and r["remote"]["location"] == "id-dev" for r in rows)
    wake = rows[-1]
    assert wake["research_at"] == [{"group": 0, "ran_at": HOME}]
    assert wake["measures"] == {"handled_share": 0.5}, "the measures run here, on the Host"
    (proposal,) = store.list_proposals(BOT)
    assert proposal["text"] == "# SOP v2\nAlso watch #launch." and rows[1]["proposal"] == proposal["id"]
    assert "proposal_text" not in rows[1]
    summary = ledger.summary_for(BOT)
    assert [i["what"] for i in summary["open_items"]] == ["send the plan"]
    # the next push told the machine what the Host has: its outbox keeps none of them
    # the machine's own started record is never taken; the three after it are
    assert hosted.records_after(BOT, 0) == [] and hosted.get_package(BOT)["after"] == 4
    assert hosted.get_package(BOT)["state"]["open_items"][0]["what"] == "send the plan"

    # 4. a sync with nothing new takes nothing twice
    asyncio.run(hosting.sync_all(ws))
    assert len(ledger.read_ledger(BOT)) == 3

    # 5. the Bot comes home after one more wake there: what that wake wrote is pulled
    #    first, then the package is removed from the machine
    out, _ = _remote_wake(ws, monkeypatch, bf.actions_block(
        [{"action": "track_item", "thread": "t1", "args": {"what": "ask Priya again"}}]))
    # (the item tracked there is due: its one reminder of the day is a record there too)
    assert out == "done" and [r["kind"] for r in hosted.records_after(BOT, 4)] == \
        ["started", "open", "remind", "wake"]
    yaml_path = ws / "Bots" / BOT / "bot.yaml"
    yaml_path.write_text(yaml_path.read_text().replace(f"home: {HOME}", "home: local"))
    record_hashes.confirm(BOT)          # the person changed its home and confirms it
    asyncio.run(hosting.sync_all(ws))
    assert hosted.get_package(BOT) is None and hosting.read_hosting(BOT) is None
    assert ("DELETE", f"/api/hive/bots/{BOT}") in state["calls"]
    assert [(r["kind"], r["remote"]["seq"]) for r in ledger.read_ledger(BOT)][3:] == \
        [("open", 6), ("remind", 7), ("wake", 8)]

    # 6. hosted there again: its numbering goes on above what this ledger has, so the
    #    records of its next wake are taken
    yaml_path.write_text(yaml_path.read_text().replace("home: local", f"home: {HOME}"))
    record_hashes.confirm(BOT)
    asyncio.run(hosting.sync_all(ws))
    assert hosted.get_package(BOT)["after"] == 8
    out, _ = _remote_wake(ws, monkeypatch, bf.actions_block([]))
    # the due item's reminder is tried again (no message can be built there: not done)
    assert out == "done" and [r["kind"] for r in hosted.records_after(BOT, 8)] == ["started", "remind", "wake"]
    asyncio.run(hosting.sync_all(ws))
    assert [r["remote"]["seq"] for r in ledger.read_ledger(BOT)][-1] == 11


def test_a_check_that_cannot_be_made_now_leaves_the_bot_there(machine, monkeypatch):
    ws, state = machine
    asyncio.run(hosting.sync_all(ws))
    out, _ = _remote_wake(ws, monkeypatch, bf.actions_block(
        [{"action": "track_item", "thread": "t1", "args": {"what": "send the plan"}}]))
    assert out == "done"

    async def no_answer(offers):
        return {o.location_id: None for o in offers}
    monkeypatch.setattr(runtime, "_hosting", no_answer)
    state["calls"].clear()
    (got,) = asyncio.run(hosting.sync_all(ws))
    assert got.get("held") is True and state["calls"] == []
    assert hosted.get_package(BOT) is not None and hosted.records_after(BOT, 0), "nothing lost there"
    assert hosting.read_hosting(BOT) is not None


def test_a_home_that_stops_meeting_the_needs_is_removed_there(machine):
    ws, state = machine
    asyncio.run(hosting.sync_all(ws))
    assert hosted.get_package(BOT) is not None
    # the person turned private context off for that machine: the Bot cannot run there now
    state["offers"] = [Offer(SSH, "id-dev", "dev", TIER_WARM, personal_channels=("inbox",), always_on=True)]
    asyncio.run(hosting.sync_all(ws))
    assert hosted.get_package(BOT) is None and hosting.read_hosting(BOT) is None
    assert runner.bot_status(ws, BOT).state == runner.NOT_STARTED


def test_a_bot_whose_records_changed_is_taken_back_from_its_machine(machine):
    """2026-12-01-bots-entry §4A.2 B: a policy written outside the Bots page stops the Bot
    wherever it runs: the next sync takes its package back (after pulling what it wrote)."""
    from core.bots import record_hashes, store
    ws, _state = machine
    asyncio.run(hosting.sync_all(ws))
    assert hosted.get_package(BOT) is not None
    path = record_hashes.record_path(BOT, "policy")
    path.write_text(path.read_text(encoding="utf-8") + " ", encoding="utf-8")
    assert runner.bot_status(ws, BOT).state == runner.CHANGED
    asyncio.run(hosting.sync_all(ws))
    assert hosted.get_package(BOT) is None and hosting.read_hosting(BOT) is None
    # confirmed on the Bots page: it goes back there
    record_hashes.confirm(BOT)
    assert store.get_policy(BOT) is not None
    asyncio.run(hosting.sync_all(ws))
    assert hosted.get_package(BOT) is not None


def test_a_removal_whose_pull_fails_keeps_the_package(machine, monkeypatch):
    ws, state = machine
    asyncio.run(hosting.sync_all(ws))
    _remote_wake(ws, monkeypatch, bf.actions_block([]))

    async def broken_pull(inst, bot_id, after):
        raise RuntimeError("records answered HTTP 502")
    monkeypatch.setattr(hosting, "_pull", broken_pull)
    state["offers"] = [Offer(SSH, "id-dev", "dev", TIER_WARM, personal_channels=("inbox",), always_on=True)]
    (got,) = asyncio.run(hosting.sync_all(ws))
    assert "not removed" in got["error"]
    assert hosted.get_package(BOT) is not None and hosted.records_after(BOT, 0)
    assert ("DELETE", f"/api/hive/bots/{BOT}") not in state["calls"]


def test_a_removal_takes_every_page_and_never_a_record_written_since(machine, monkeypatch):
    ws, state = machine
    monkeypatch.setattr(hosted, "READ_PAGE", 2)
    asyncio.run(hosting.sync_all(ws))
    for i in range(5):                                    # more than two pages there
        hosted.append(BOT, "open", item=f"i{i}", thread="t1", what=f"thing {i}", due="", wake="w")
    real_remove = hosting._remove
    written = []

    async def remove_after_a_late_record(prev, bot_id, upto):
        if not written:                                   # a wake there writes between pull and delete
            written.append(hosted.append(BOT, "close", item="i0", wake="w2"))
        return await real_remove(prev, bot_id, upto)
    monkeypatch.setattr(hosting, "_remove", remove_after_a_late_record)
    state["offers"] = [Offer(SSH, "id-dev", "dev", TIER_WARM, personal_channels=("inbox",), always_on=True)]
    (got,) = asyncio.run(hosting.sync_all(ws))
    assert [r["remote"]["seq"] for r in ledger.read_ledger(BOT)] == [1, 2, 3, 4, 5], "every page taken"
    assert "not removed" in got["error"] and hosted.get_package(BOT) is not None, "the late record keeps it"
    (got,) = asyncio.run(hosting.sync_all(ws))
    assert got.get("removed") == "id-dev" and hosted.get_package(BOT) is None
    assert [r["kind"] for r in ledger.read_ledger(BOT)][-1] == "close"
    assert len(ledger.read_ledger(BOT)) == 6


def test_a_record_that_may_not_be_taken_never_holds_a_removal(machine, monkeypatch):
    ws, state = machine
    asyncio.run(hosting.sync_all(ws))
    hosted.append(BOT, "open", item="i1", thread="t1", what="x" * (hosting.MAX_RECORD_BYTES + 10), due="", wake="w")
    state["offers"] = [Offer(SSH, "id-dev", "dev", TIER_WARM, personal_channels=("inbox",), always_on=True)]
    (got,) = asyncio.run(hosting.sync_all(ws))
    assert got.get("removed") == "id-dev" and hosted.get_package(BOT) is None
    assert ledger.read_ledger(BOT) == [], "the oversized record was read and not taken"


def test_the_routes_are_behind_the_hive_credential(tmp_path, monkeypatch):
    import base64
    import bcrypt
    from config import settings
    from middleware import hive_auth
    ws = bf.make_workspace(tmp_path, monkeypatch)
    bf.ready_bot(ws)
    pkg = hosting.package(ws, BOT, 0, time.time() + 3600)
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    monkeypatch.delenv("SWARMAI_CARRIER", raising=False)
    monkeypatch.setattr(hive_auth, "ACCESS_LIST_PATH", str(tmp_path / "no-access-list"))
    monkeypatch.setattr(settings, "hive_user", "host", raising=False)
    monkeypatch.setattr(settings, "hive_pass_hash",
                        bcrypt.hashpw(b"host-pw", bcrypt.gensalt(4)).decode(), raising=False)
    from middleware.caller_identity import CallerIdentityMiddleware
    from middleware.error_handler import caller_refused_handler
    app = _hive_app(caller=None)
    # as main.py: the caller is the class of the login HiveAuth verified
    app.add_middleware(CallerIdentityMiddleware)
    app.add_middleware(hive_auth.HiveAuthMiddleware)
    app.add_exception_handler(CallerRefused, caller_refused_handler)
    c = TestClient(app)
    good = {"Authorization": "Basic " + base64.b64encode(b"host:host-pw").decode()}
    bad = {"Authorization": "Basic " + base64.b64encode(b"host:guess").decode()}
    for headers in ({}, bad):
        assert c.put(f"/api/hive/bots/{BOT}", json=pkg, headers=headers).status_code == 401
        assert c.get(f"/api/hive/bots/{BOT}/records", headers=headers).status_code == 401
        assert c.delete(f"/api/hive/bots/{BOT}", headers=headers).status_code == 401
    assert hosted.get_package(BOT) is None
    assert c.put(f"/api/hive/bots/{BOT}", json=pkg, headers=good).status_code == 200
    # the main app serves them under /api/hive, where every request on a Hive passes this check
    main_src = (Path(hive_bots.__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
    assert 'app.include_router(hive_bots_router, prefix="/api/hive"' in main_src
    assert "HiveAuthMiddleware" in main_src


def test_remote_home_not_woken_here(machine, monkeypatch):
    ws, _state = machine
    defn = __import__("core.bots.definition", fromlist=["load_bot"]).load_bot(ws, BOT)
    asyncio.run(runtime.check_home(BOT, defn, store.get_policy(BOT)))
    adapter = bf.install_adapter(monkeypatch, bf.FakeAdapter(threads=[bf.thread("t1")]))
    out = asyncio.run(runner.wake(BOT, {"kind": "input", "value": "inbox"}, workspace=ws, today=TODAY))
    assert out == runner.ELSEWHERE
    assert adapter.pending_calls == 0 and ledger.read_ledger(BOT) == []


def test_pull_rejects_bad_records(tmp_path, monkeypatch):
    ws = bf.make_workspace(tmp_path, monkeypatch, runtime=HOME)
    bf.ready_bot(ws)
    good = {"seq": 2, "kind": "open", "item": "i1", "thread": "t1", "what": "x", "due": "", "bot_id": "other"}
    assert hosting.clean_record(good, 1)[:2] == (2, "open")
    assert "bot_id" not in hosting.clean_record(good, 1)[2]
    for bad in ({"seq": 3, "kind": "escalation_closed", "escalation": "e1"},     # only the person closes
                {"seq": 3, "kind": "goal"}, {"seq": 1, "kind": "open", "item": "i"},  # unknown; already taken
                {"seq": True, "kind": "open", "item": "i"}, "not a record",
                {"seq": 4, "kind": "open"},                                       # no item
                {"seq": 5, "kind": "wake", "reason": "x" * (hosting.MAX_RECORD_BYTES + 1)}):
        assert hosting.clean_record(bad, 1) is None, bad
    top = hosting._append_pulled(ws, BOT, [{"seq": 3, "kind": "escalation_closed", "escalation": "e1"}, good,
                                           {"seq": 2, "kind": "close", "item": "i1"}], 1, "id-dev", HOME)
    assert top == 2
    assert [(r["kind"], r["remote"]["seq"]) for r in ledger.read_ledger(BOT)] == [("open", 2)]


def test_lease_expired_or_paused_not_woken_and_failing_woken(tmp_path, monkeypatch):
    ws = bf.make_workspace(tmp_path, monkeypatch)
    bf.ready_bot(ws)
    pkg = hosting.package(ws, BOT, 0, time.time() - 1)
    hosted.store_package(BOT, pkg)
    adapter = bf.install_adapter(monkeypatch, bf.FakeAdapter(threads=[bf.thread("t1")]))
    out = asyncio.run(runner.wake(BOT, {"kind": "timer", "value": "08:00"}, workspace=ws, hosted=True))
    assert out == runner.NOT_STARTED and adapter.pending_calls == 0
    hosted.store_package(BOT, {**pkg, "lease_until": time.time() + 3600, "paused": True})
    out = asyncio.run(runner.wake(BOT, {"kind": "timer", "value": "08:00"}, workspace=ws, hosted=True))
    assert out == runner.PAUSED and adapter.pending_calls == 0
    assert hosted.records_after(BOT, 0) == []
    # failing on its Host: still woken here, and its status names the failed wakes
    hosted.store_package(BOT, {**pkg, "lease_until": time.time() + 3600, "failing": True})
    adapter.threads = []        # nothing new: the wake is quiet, a success
    state = hosted.load_state(ws, BOT)
    assert state.status.state == runner.ONLINE and state.status.params["failed"] >= ledger.FAILURE_STREAK
    out = asyncio.run(runner.wake(BOT, {"kind": "timer", "value": "08:00"}, workspace=ws, hosted=True))
    assert out not in (runner.PAUSED, runner.NOT_STARTED) and adapter.pending_calls == 1
    adapter.pending_calls = 0
    # that wake succeeded here: no longer failing, though the package still says so
    assert [r["outcome"] for r in hosted.records_after(BOT, 0) if r["kind"] == "wake"][-1] != "failed"
    assert hosted.load_state(ws, BOT).status.state == runner.ONLINE
    # this machine's own failed wakes, not yet taken by the Host, add to the Host's streak
    hosted.append(BOT, "wake", wake="f1", outcome="failed", reason="boom")
    assert hosted.load_state(ws, BOT).status.state == runner.ONLINE, "one failure after a success"
    pkg_after = hosted.records_after(BOT, 0)[-1]["seq"]
    hosted.store_package(BOT, {**pkg, "lease_until": time.time() + 3600, "failing": True, "after": pkg_after})
    hosted.append(BOT, "wake", wake="f2", outcome="failed", reason="boom again")
    st = hosted.load_state(ws, BOT).status
    assert st.state == runner.ONLINE and st.params == {"failed": 4, "last_reason": "boom again"}
    # a hosted Bot's timers come from its package
    from datetime import datetime
    hosted.store_package(BOT, {**pkg, "lease_until": time.time() + 3600})
    assert hosted.due_timers(datetime(2026, 11, 27, 7, 59), datetime(2026, 11, 27, 8, 0, 5), set()) == \
        [(BOT, "08:00")]
    assert hosted.wakes_on_input("inbox") == [BOT]


def test_hive_routes_validate_package(tmp_path, monkeypatch):
    ws = bf.make_workspace(tmp_path, monkeypatch)
    bf.ready_bot(ws)
    pkg = hosting.package(ws, BOT, 0, time.time() + 3600)
    c = TestClient(_hive_app())
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    assert c.put(f"/api/hive/bots/{BOT}", json=pkg).status_code == 404           # a desktop serves none
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    monkeypatch.setenv("SWARMAI_CARRIER", "agentcore")
    assert c.put(f"/api/hive/bots/{BOT}", json=pkg).status_code == 404           # nothing stays there
    monkeypatch.delenv("SWARMAI_CARRIER")
    for bad in ({**pkg, "bot": "other-bot"}, {**pkg, "v": 2},
                {**pkg, "policy": {"act": {"send_reply": "auto"}}},
                {**pkg, "lease_until": time.time() + 30 * 24 * 3600},
                {**pkg, "definition": {**pkg["definition"], "inputs": ["calendar"]}}):
        r = c.put(f"/api/hive/bots/{BOT}", json=bad)
        assert r.status_code == 422, bad
    assert c.put(f"/api/hive/bots/{BOT}", content=b"not json",
                 headers={"content-type": "application/json"}).status_code == 422
    assert hosted.get_package(BOT) is None, "nothing kept"
    assert c.put(f"/api/hive/bots/{BOT}", json=pkg).status_code == 200
    assert c.get(f"/api/hive/bots/{BOT}/records", params={"after": 0}).json() == {"records": []}
    assert c.get(f"/api/hive/bots/{BOT}/records", params={"after": -1}).status_code == 422
    hosted.append(BOT, "open", item="i1", thread="t1", what="x", due="", wake="w")
    assert c.delete(f"/api/hive/bots/{BOT}").status_code == 409, "a record the Host has not taken"
    assert c.delete(f"/api/hive/bots/{BOT}", params={"upto": 1}).status_code == 200
    assert c.delete(f"/api/hive/bots/{BOT}").status_code == 404
    assert c.put("/api/hive/bots/Not An Id", json=pkg).status_code == 404


def test_a_hosted_wake_reminds_open_loops_once_a_day_wherever_it_wakes(tmp_path, monkeypatch):
    """Merged B3c + B4: a hosted wake runs the open-loop step of a wake at home. The
    package carries the Host's open loops and its recent reminders; the hosted wake's
    ``remind`` record goes to the outbox (never a ledger there) and is taken by the Host;
    a loop the Host already reminded today is not reminded again there."""
    from datetime import date, datetime, timedelta, timezone
    from core.bots import executor, loops
    loops.clear()
    local = timezone(timedelta(hours=8))
    # today: the package carries the reminders of the last days by the real clock
    # (hosting._recent_reminds), so the wake's day must be today's, never a fixed date
    today = date.today()
    now = datetime(today.year, today.month, today.day, 10, 0, tzinfo=local)
    day = today.isoformat()
    ws = bf.make_workspace(tmp_path, monkeypatch)
    bf.ready_bot(ws)
    bf.install_adapter(monkeypatch, bf.FakeAdapter(threads=[]))
    executor.record(BOT, "open", item="p-1", loop="promised", thread="s1:t1", input="inbox",
                    what="send the deck", to="U_PRIYA", to_name="Priya", title="Launch",
                    due=day, since=(now - timedelta(days=4)).isoformat(), external=False, public=False)
    pkg = hosting.package(ws, BOT, 0, time.time() + 3600)
    assert [i["item"] for i in pkg["state"]["open_items"]] == ["p-1"] and pkg["state"]["reminds"] == []
    hosted.store_package(BOT, pkg)
    out = asyncio.run(runner.wake(BOT, {"kind": "timer", "value": "08:00"}, workspace=ws, now=now,
                                  hosted=True))
    # no owner id on a Hive: the wake's message (with the reminder) is not built there, and
    # the reminder is tried again
    assert out == "quiet"
    kinds = [r["kind"] for r in hosted.records_after(BOT, 0)]
    assert kinds == ["started", "remind", "wake"], kinds
    (remind,) = [r for r in hosted.records_after(BOT, 0) if r["kind"] == "remind"]
    assert remind["item"] == "p-1" and remind["day"] == day
    assert remind["actions"][0]["result"].startswith("not done")
    assert [r["kind"] for r in ledger.read_ledger(BOT)] == ["open"], "nothing is written to a ledger there"
    # the Host takes the remind record
    taken = hosting.clean_record(remind, 0)
    assert taken is not None and taken[1] == "remind"
    # the Host reminded it today (delivered): the next package says so, and there it is not again
    executor.record(BOT, "remind", item="p-1", day=day, why="due",
                    actions=[{"action": "notify_self", "verdict": "allow", "result": "sent"}])
    pkg = hosting.package(ws, BOT, 3, time.time() + 3600)
    assert [r["item"] for r in pkg["state"]["reminds"]] == ["p-1"]
    hosted.store_package(BOT, pkg)
    out = asyncio.run(runner.wake(BOT, {"kind": "timer", "value": "08:00"}, workspace=ws, now=now,
                                  hosted=True))
    assert out == "quiet"
    assert [r["kind"] for r in hosted.records_after(BOT, 3)] == ["started", "wake"]
    loops.clear()


# ── the permission ladder stays home (design §20) ───────────────────────────

from dataclasses import dataclass, field  # noqa: E402

from core.bots import executor, ladder  # noqa: E402
from core.bots.ladder import ReplyClass  # noqa: E402

_CLS = {"source": "slack-1", "counterpart": "u-priya", "kind": "dm", "public": False,
        "external": False, "audience": ladder.audience_of(["D0PRIYA01"])}


@dataclass
class _LadderAdapter(bf.FakeAdapter):
    calls: list = field(default_factory=list)

    async def draft_reply(self, thread, notes):
        self.drafts.append((thread.id, list(notes)))
        return "draft prepared (dr_1)"

    async def reply_evidence(self, bot_id):
        self.calls.append("evidence")
        return []

    async def reply_class(self, thread, draft_id):
        self.calls.append("class")
        return ReplyClass(**_CLS)

    async def auto_send(self, thread, draft_id, origin):
        self.calls.append("send")
        return {"result": "sent", "send": "snd_1"}


@pytest.mark.parametrize("hosted_wake", [False, True])
def test_the_permission_ladder_runs_only_on_the_bots_own_machine(tmp_path, monkeypatch,
                                                                  hosted_wake):
    """At home the wake reads the reply evidence, judges the draft's class and closes a
    proposal whose evidence broke; a wake hosted elsewhere does none of it (that evidence,
    the approved classes and the automatic send are the Host's), writes no
    ``escalation_closed`` and leaves the Host's open proposal open."""
    ws = bf.make_workspace(tmp_path, monkeypatch)
    cid = ReplyClass(**_CLS).id
    bf.ready_bot(ws)
    store.add_auto_class(BOT, dict(_CLS))         # as the approve route does
    executor.record(BOT, "escalation", escalation="ac-1", asks="policy-change-request",
                    summary="Send replies to Priya automatically?", thread=None, proposal=None,
                    auto_class={**_CLS, "id": cid}, sends=[], wake="w0")
    if hosted_wake:
        hosted.store_package(BOT, hosting.package(ws, BOT, 0, time.time() + 3600))
    adapter = bf.install_adapter(monkeypatch, _LadderAdapter(threads=[bf.thread("t1")]))
    bf.install_recall(monkeypatch, {"Alpha": [FakeUnit("a1a1a1a1", "Projects/Alpha/TECH.md", 3, "Alpha.")]})
    bf.install_reader(monkeypatch, {"projects": ["Alpha"], "people": ["u-priya"], "ask_kind": "review",
                                    "due": "2026-11-28", "needs_reply": True, "commitments": []})
    bf.install_research(monkeypatch, bf.actions_block(
        [{"action": "draft_reply", "thread": "t1", "args": {}}],
        [{"thread": "t1", "text": "Alpha.", "brain": "Alpha", "unit": "a1a1a1a1"}]))
    out = asyncio.run(runner.wake(BOT, {"kind": "timer", "value": "08:00"}, workspace=ws,
                                  today=TODAY, hosted=hosted_wake))
    assert out == "done" and adapter.drafts and adapter.drafts[0][0] == "t1"
    closed = [r for r in ledger.read_ledger(BOT) if r["kind"] == "escalation_closed"]
    if hosted_wake:
        assert adapter.calls == []
        assert closed == [] and [r["kind"] for r in hosted.records_after(BOT, 0)] == ["started", "wake"]
        assert [e["escalation"] for e in ledger.summary_for(BOT)["open_escalations"]] == ["ac-1"]
    else:
        assert "evidence" in adapter.calls and "class" in adapter.calls
        assert [r["escalation"] for r in closed] == ["ac-1"], "no evidence holds it now"


def test_a_pulled_record_never_carries_the_permission_ladder():
    """Only the Host's own wake runs the ladder: a reply-class proposal from the machine is
    not taken, and a pulled wake keeps no ladder rows and no automatic replies."""
    cid = ReplyClass(**_CLS).id
    forged = {"seq": 2, "kind": "escalation", "escalation": "ac-x", "asks": "policy-change-request",
              "summary": "Send replies to Priya automatically?", "auto_class": {**_CLS, "id": cid},
              "sends": []}
    assert hosting.clean_record(forged, 1) is None
    sop = {"seq": 2, "kind": "escalation", "escalation": "e1", "asks": "sop-change",
           "summary": "watch #launch", "proposal_text": "# SOP v2"}
    assert hosting.clean_record(sop, 1)[1] == "escalation", "an SOP proposal is still taken"
    wake = {"seq": 3, "kind": "wake", "outcome": "done",
            "ladder": [{"class": cid, "change": "proposed", "escalation": "ac-y"}],
            "actions": [{"action": "draft_reply", "thread": "t1", "verdict": "allow"},
                        {"action": "auto_send", "thread": "t1", "verdict": "allow",
                         "class": cid, "result": "sent", "send": "snd_1"}]}
    _, kind, fields, _ = hosting.clean_record(wake, 1)
    assert kind == "wake" and "ladder" not in fields
    assert [a["action"] for a in fields["actions"]] == ["draft_reply"]


def test_the_persons_resume_ends_a_starts_hold_on_a_hosted_bot(tmp_path, monkeypatch):
    """A Bot kept for a Host has no resume record on the Hive: the Host's package carries
    when the person last resumed it, and a newer one ends a start's hold there (at once,
    and at a later start, which reads the hold from the give-up record)."""
    from datetime import datetime, timezone
    from core.bots import triggers
    ws = bf.make_workspace(tmp_path, monkeypatch)
    bf.ready_bot(ws)
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    monkeypatch.delenv("SWARMAI_CARRIER", raising=False)
    monkeypatch.setattr(triggers, "_held", {})
    store.set_paused(BOT, True)
    store.set_paused(BOT, False)
    pkg = hosting.package(ws, BOT, 0, time.time() + 3600)
    assert pkg["resumed_at"] and pkg["resumed_at"] == store.resumed_at(BOT), "the Host sends it"
    c = TestClient(_hive_app())
    assert c.put(f"/api/hive/bots/{BOT}", json={**pkg, "resumed_at": ""}).status_code == 200
    hosted.append(BOT, "wake", wake="w2", outcome="failed", gave_up=True,
                  reason="the wake was stopped 2 times in a row before it ended: not resumed again")
    assert triggers._still_held(hosted.load_state(ws, BOT), BOT, True) is not None
    triggers._held[BOT] = 10 ** 12
    r = c.put(f"/api/hive/bots/{BOT}", json={**pkg, "resumed_at": ""})
    assert r.status_code == 200 and "resumed" not in r.json()
    assert BOT in triggers._held, "a package that brings no new resume keeps the hold"
    resumed = datetime.now(timezone.utc).isoformat()
    assert c.put(f"/api/hive/bots/{BOT}", json={**pkg, "resumed_at": resumed}).status_code == 200
    assert BOT not in triggers._held, "the person's resume ends the hold at once"
    assert triggers._still_held(hosted.load_state(ws, BOT), BOT, True) is None, \
        "and a later start reads no hold either"
    triggers._held[BOT] = 10 ** 12
    assert c.put(f"/api/hive/bots/{BOT}", json={**pkg, "resumed_at": resumed}).status_code == 200
    assert BOT in triggers._held, "the same resume sent again is no new one"
