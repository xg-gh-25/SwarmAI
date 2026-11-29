"""The Bots permission ladder (design 2026-11-27-bots §6.3, B5), with fake Slack and models.

A reply class is (source, counterpart, DM or thread, target.public), never model output:
ask_kind can only narrow one. Ten unedited sends of one class make exactly one proposal
(the Bot's Needs You REVIEW); only the caller-checked approve route adds it to the policy;
a draft in an approved class is sent through the Inbox send path (fresh recipients, the
draft's target sha), origin ``auto:bot:<id>``, and the self-DM tells the person after; a
draft whose research held an owner-only Brain is held; a recall, or the counterpart's
correction, demotes the class at once and the next proposal needs fresh sends.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient

from core.bots import executor, ladder, ledger, runner, store
from core.bots.ladder import Evidence, ReplyClass
from core.bots.policy import ALLOW, HOLD, PolicyError, parse_policy
from core.inbox import bot_input, caller, drafting, send, store as inbox_store
from core.inbox.models import ReplyTarget, SendReceipt, Thread
from tests import bots_fixtures as bf
from tests import inbox_bot_fixtures as ib
from tests import inbox_fakes as fx
from tests.bots_fixtures import FakeUnit

UA = {"X-Swarm-User-Action": "bots-change"}
PRIYA_AUDIENCE = ladder.audience_of(["D0PRIYA01"])
PRIYA_CLASS = {"source": "slack-1", "counterpart": ib.PRIYA, "kind": "dm", "public": False,
               "external": False, "audience": PRIYA_AUDIENCE}
NOTE = "The Alpha rollout starts on 12 Dec."


# ── pure: classes and decisions ─────────────────────────────────────────────

def _policy(**extra) -> "parse_policy":
    return parse_policy({**bf.POLICY, **extra})


def test_class_id_only_from_deterministic_fields():
    au = ladder.audience_of(["D1"])
    a = ladder.class_of("slack-1", "U1", True, False, False, au)
    assert a == ReplyClass("slack-1", "U1", "dm", False, False, au)
    assert a.id == ladder.class_of("slack-1", "U1", True, False, False, au).id
    # each field makes another class; nothing else is an input
    others = {ladder.class_of("slack-2", "U1", True, False, False, au).id,
              ladder.class_of("slack-1", "U2", True, False, False, au).id,
              ladder.class_of("slack-1", "U1", False, False, False, au).id,
              ladder.class_of("slack-1", "U1", True, True, False, au).id,
              ladder.class_of("slack-1", "U1", True, False, True, au).id,
              ladder.class_of("slack-1", "U1", True, False, False, ladder.audience_of(["C9"])).id}
    assert a.id not in others and len(others) == 6
    assert ReplyClass.from_dict(a.to_dict()) == a
    # the audience is who the reply reaches, whatever the order or case of the recipients
    assert ladder.audience_of(["b@x.com", "A@x.com"]) == ladder.audience_of(["a@x.com", "B@x.com"])
    # an unknown source, counterpart or audience is no class at all (never automatic)
    assert ladder.class_of("", "U1", True, False, False, au) is None
    assert ladder.class_of("s", "", True, False, False, au) is None
    assert ladder.class_of("s", "U1", True, False, False, ladder.audience_of([])) is None


def test_ask_kind_cannot_widen_a_class():
    policy = _policy(auto_classes=[{**PRIYA_CLASS, "ask_kinds": ["scheduling"]}])
    other = ladder.class_of("slack-1", "U0SAM03", True, False, False, PRIYA_AUDIENCE)
    # the same ask_kind as the approved class, another counterpart: not automatic
    assert ladder.auto_decision(other, "scheduling", {"units": []}, policy) is None
    # a class named by ask_kinds alone, or missing any of its four fields, is refused
    for entry in ({"ask_kinds": ["scheduling"]},
                  {"source": "slack-1", "kind": "dm", "public": False, "ask_kinds": ["scheduling"]},
                  {**PRIYA_CLASS, "counterpart": ""}, {**PRIYA_CLASS, "kind": "any"},
                  {**PRIYA_CLASS, "public": "no"}, {**PRIYA_CLASS, "ask_kinds": []},
                  {**PRIYA_CLASS, "ask_kinds": ["correction"]}):
        with pytest.raises(PolicyError):
            _policy(auto_classes=[entry])


def test_ask_kind_narrows_an_auto_class():
    cls = ReplyClass(**PRIYA_CLASS)
    narrow = _policy(auto_classes=[{**PRIYA_CLASS, "ask_kinds": ["scheduling"]}])
    assert ladder.auto_decision(cls, "scheduling", {"units": []}, narrow).verdict == ALLOW
    assert ladder.auto_decision(cls, "decision", {"units": []}, narrow).verdict == HOLD
    whole = _policy(auto_classes=[PRIYA_CLASS])
    assert ladder.auto_decision(cls, "decision", {"units": []}, whole).verdict == ALLOW
    # a correction is never automatic, whatever the entry covers
    assert ladder.auto_decision(cls, "correction", {"units": []}, whole).verdict == HOLD


def test_owner_only_context_is_held_even_in_auto_class_pure():
    cls = ReplyClass(**PRIYA_CLASS)
    policy = _policy(auto_classes=[PRIYA_CLASS])
    units = {"units": [{"brain": "Beta", "unit": "u1", "visibility": "owner-only"}]}
    decision = ladder.auto_decision(cls, "question", units, policy)
    assert decision.verdict == HOLD and "owner-only" in decision.reason
    ok = {"units": [{"brain": "Alpha", "unit": "u1", "visibility": "internal-ok"}]}
    assert ladder.auto_decision(cls, "question", ok, policy).verdict == ALLOW


def test_external_thread_is_held_for_a_class_earned_inside():
    cls = ReplyClass(**PRIYA_CLASS)
    policy = _policy(auto_classes=[PRIYA_CLASS])
    held = ladder.auto_decision(cls, "question", {"units": []}, policy, thread_external=True)
    assert held.verdict == HOLD and "outside your organisation" in held.reason
    # a class earned with an outside audience is its own class, approved as such
    outside = {**PRIYA_CLASS, "external": True}
    assert ladder.auto_decision(ReplyClass(**outside), "question", {"units": []}, policy) is None
    both = _policy(auto_classes=[outside])
    assert ladder.auto_decision(ReplyClass(**outside), "question", {"units": []}, both,
                                thread_external=True).verdict == ALLOW


def _ev(i: int, outcome: str = ladder.UNEDITED, *, cls: dict = PRIYA_CLASS,
        base: datetime = datetime(2026, 11, 20, tzinfo=timezone.utc)) -> Evidence:
    at = (base + timedelta(minutes=i)).isoformat()
    return Evidence(draft=f"dr_{i:03d}", item=f"it_{i}", created_at=at, cls=ReplyClass(**cls),
                    outcome=outcome, who="Priya", send=f"snd_{i}", sent_at=at)


def test_edited_or_failed_send_makes_no_proposal():
    policy = _policy()
    assert len(ladder.proposals_due([_ev(i) for i in range(10)], [], [], policy)) == 1
    for bad in (ladder.EDITED, ladder.FAILED, ladder.NOT_SENT):
        rows = [_ev(i, bad if i == 4 else ladder.UNEDITED) for i in range(10)]
        assert ladder.proposals_due(rows, [], [], policy) == [], bad
    # pending drafts, the Bot's own sends and a press of Send on the Slack DM neither
    # count nor break the run
    rows = [_ev(i) for i in range(10)] + [_ev(20, ladder.PENDING), _ev(21, ladder.AUTO),
                                          _ev(22, ladder.SENT_UNREAD)]
    (due,) = ladder.proposals_due(rows, [], [], policy)
    assert [e.draft for e in due["sends"]] == [f"dr_{i:03d}" for i in range(10)]
    # N follows the policy
    assert len(ladder.proposals_due([_ev(i) for i in range(5)], [], [], _policy(auto_evidence=5))) == 1


def test_after_demotion_needs_fresh_sends():
    policy = _policy()
    cid = ReplyClass(**PRIYA_CLASS).id
    old = [_ev(i) for i in range(12)]
    demoted_at = datetime(2026, 11, 21, tzinfo=timezone.utc).isoformat()
    records = [{"kind": "class_change", "class": cid, "change": "demoted", "at": demoted_at}]
    assert ladder.proposals_due(old, records, [], policy) == []
    fresh = [_ev(i, base=datetime(2026, 11, 22, tzinfo=timezone.utc)) for i in range(100, 109)]
    assert ladder.proposals_due(old + fresh, records, [], policy) == [], "9 fresh are not 10"
    fresh.append(_ev(200, base=datetime(2026, 11, 22, tzinfo=timezone.utc)))
    assert len(ladder.proposals_due(old + fresh, records, [], policy)) == 1
    # a dismissed proposal is a marker too; an approved one is not a dismissal
    esc = {"kind": "escalation", "escalation": "ac-1", "auto_class": {"id": cid}, "at": demoted_at}
    closed = {"kind": "escalation_closed", "escalation": "ac-1", "why": "dismissed",
              "at": datetime(2026, 11, 23, tzinfo=timezone.utc).isoformat()}
    assert ladder.proposals_due(old + fresh, [esc, closed], [], policy) == []


# ── the Inbox, end to end with fakes ────────────────────────────────────────

@dataclass
class SendingSlack(ib.FakeSlack):
    """The person's Slack that can reply: ``targets`` are the reply targets ``thread``
    answers, in turn (the last one repeats), so a test can change the recipients between
    drafting and sending."""
    targets: list = field(default_factory=lambda: [ReplyTarget(label="Priya", recipients=("D0PRIYA01",))])
    thread_calls: int = 0

    async def thread(self, ref):
        self.thread_calls += 1
        target = self.targets[min(self.thread_calls - 1, len(self.targets) - 1)]
        return Thread(ref=ref, messages=tuple(self.thread_messages), target=target)

    async def reply(self, ref, text):
        self.replies.append((ref, text))
        return SendReceipt(external_msg_id=f"1764500000.{len(self.replies):06d}", url="")


async def _env(tmp_path, monkeypatch) -> tuple:
    await fx.clear()
    fake = ib.install_slack(monkeypatch, SendingSlack(thread_messages=[ib.message("m0")]))
    await ib.add_slack_source()
    ws = ib.make_workspace(tmp_path, monkeypatch)
    ib.ready_inbox_bot(ws)
    ib.install_inbox_input(monkeypatch)
    ib.no_unexpected_models(monkeypatch)
    ib.fake_drafter(monkeypatch)
    return ws, fake


_seq = iter(range(10_000))


async def _owner_sends_bot_draft(*, edit: bool = False) -> dict:
    """A message from Priya, a draft the Bot prepared for it, and the person's click on
    Send (the real click path, ``send.send_item``)."""
    item = await ib.add_item(f"pr{next(_seq)}", hours_ago=0)
    draft = await drafting.prepare_draft(item, by="bots:inbox")
    assert draft["target_sha"], "the draft records the target it was made for"
    text = draft["text"] + (" (edited)" if edit else "")
    out = await send.send_item(item["id"], text, draft["target_sha"], draft["id"])
    assert out["status"] == "sent" and out["origin"] == "click"
    return out


async def _wake(ws) -> str:
    return await runner.wake(ib.BOT, {"kind": "manual", "value": ""}, workspace=ws)


def _class_proposals() -> list[dict]:
    return [r for r in ledger.read_ledger(ib.BOT, kinds=("escalation",)) if r.get("auto_class")]


def _client():
    from fastapi import FastAPI
    from routers import bots as bots_router
    app = FastAPI()
    app.include_router(bots_router.router)
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1:18321")


def _desktop(monkeypatch):
    monkeypatch.setattr(caller, "check_caller", lambda client, server: 4242)


def _agent(monkeypatch):
    def refused(client, server):
        raise caller.CallerRefused("backend_descendant")
    monkeypatch.setattr(caller, "check_caller", refused)


async def _approved(ws, monkeypatch) -> str:
    for _ in range(10):
        await _owner_sends_bot_draft()
    assert await _wake(ws) == "done"
    (proposal,) = _class_proposals()
    _desktop(monkeypatch)
    async with _client() as c:
        r = await c.post(f"/api/bots/{ib.BOT}/reply-classes/approve",
                         json={"escalation": proposal["escalation"]}, headers=UA)
    assert r.status_code == 200, r.text
    return proposal["auto_class"]["id"]


def _research_drafts(monkeypatch, projects: list[str], ask_kind: str = "scheduling"):
    bf.install_reader(monkeypatch, {"projects": projects, "people": [ib.PRIYA],
                                    "ask_kind": ask_kind, "due": "", "needs_reply": True,
                                    "commitments": []})
    bf.install_recall(monkeypatch, {b: [FakeUnit(f"u-{b}", f"Projects/{b}/x.md", 3, NOTE)]
                                    for b in projects})

    def research(message: str) -> str:
        (tid,) = sorted(set(re.findall(r'"(ib-[0-9a-f]{16})"', message)))
        return bf.actions_block([{"action": "draft_reply", "thread": tid}],
                                [{"thread": tid, "text": NOTE, "brain": projects[0],
                                  "unit": f"u-{projects[0]}"}])
    return bf.install_research(monkeypatch, research)


def _demote_during_research(monkeypatch, cid: str):
    """Research that, while it runs, sees the person stop the class on the Bot page."""
    from core import unattended
    real = unattended.run_unattended

    async def run(message, **kwargs):
        assert store.remove_auto_class(ib.BOT, cid) is not None
        return await real(message, **kwargs)
    monkeypatch.setattr(unattended, "run_unattended", run)


def _last_wake() -> dict:
    return [r for r in ledger.read_ledger(ib.BOT) if r["kind"] == "wake"][-1]


async def test_ten_unedited_sends_make_exactly_one_proposal(tmp_path, monkeypatch):
    from core import attention_authority
    ws, _fake = await _env(tmp_path, monkeypatch)
    for _ in range(9):
        await _owner_sends_bot_draft()
    await _wake(ws)
    assert _class_proposals() == [], "nine sends are not ten"
    await _owner_sends_bot_draft()
    assert await _wake(ws) == "done"
    for _ in range(2):          # more sends and more wakes: still the one proposal
        await _owner_sends_bot_draft()
        await _wake(ws)
    (proposal,) = _class_proposals()
    assert proposal["asks"] == "policy-change-request"
    assert {k: proposal["auto_class"][k] for k in PRIYA_CLASS} == PRIYA_CLASS
    assert len(proposal["sends"]) == 10 and all(s["send"] for s in proposal["sends"])
    assert "Priya" in proposal["summary"] and "10" in proposal["summary"]
    # it is the Bot's one Needs You REVIEW item; nothing is automatic yet
    review = [i for i in attention_authority._collect_bots(ws) if i.id == f"bot:{ib.BOT}:review"]
    assert len(review) == 1
    assert store.get_policy(ib.BOT).auto_classes == ()


async def test_approve_route_adds_class_only_from_desktop(tmp_path, monkeypatch):
    ws, _fake = await _env(tmp_path, monkeypatch)
    for _ in range(10):
        await _owner_sends_bot_draft()
    await _wake(ws)
    (proposal,) = _class_proposals()
    url = f"/api/bots/{ib.BOT}/reply-classes/approve"
    body = {"escalation": proposal["escalation"]}
    async with _client() as c:
        assert (await c.post(url, json=body)).status_code == 403, "no user-action header"
        _agent(monkeypatch)
        r = await c.post(url, json=body, headers=UA)
        assert r.status_code == 403 and r.json()["detail"]["reason"] == "backend_descendant"
        assert store.get_policy(ib.BOT).auto_classes == ()
        # the executor writes no class itself, and a proposal id that is not open is refused
        _desktop(monkeypatch)
        assert (await c.post(url, json={"escalation": "ac-nope"}, headers=UA)).status_code == 404
        r = await c.post(url, json=body, headers=UA)
        assert r.status_code == 200
        assert (await c.post(url, json=body, headers=UA)).status_code == 404, "approved once"
        page = (await c.get(f"/api/bots/{ib.BOT}")).json()
    (entry,) = store.get_policy(ib.BOT).auto_classes
    assert {k: entry[k] for k in PRIYA_CLASS} == PRIYA_CLASS
    changes = ledger.read_ledger(ib.BOT, kinds=("class_change",))
    assert [(c["change"], c["by"]) for c in changes] == [("approved", "person")]
    assert ledger.summary(ib.BOT)["open_escalations"] == []
    (row,) = page["reply_classes"]
    assert row["automatic"] is True and row["who"] == "Priya" and row["needed"] == 10


async def test_policy_route_cannot_add_auto_classes(tmp_path, monkeypatch):
    ws, _fake = await _env(tmp_path, monkeypatch)
    _desktop(monkeypatch)
    policy = {**store.policy_to_dict(store.get_policy(ib.BOT)), "auto_classes": [PRIYA_CLASS]}
    async with _client() as c:
        r = await c.put(f"/api/bots/{ib.BOT}/policy", json={"policy": policy}, headers=UA)
    assert r.status_code == 422 and "approving a proposal" in r.json()["detail"]["message"]
    assert store.get_policy(ib.BOT).auto_classes == ()
    # once approved, a policy edit that leaves the list out keeps it
    cid = await _approved(ws, monkeypatch)
    plain = {k: v for k, v in policy.items() if k != "auto_classes"}
    async with _client() as c:
        r = await c.put(f"/api/bots/{ib.BOT}/policy", json={"policy": plain}, headers=UA)
    assert r.status_code == 200
    assert [ReplyClass.from_dict(e).id for e in store.get_policy(ib.BOT).auto_classes] == [cid]


async def test_auto_send_goes_through_send_path_marked_automatic(tmp_path, monkeypatch):
    from database import db
    ws, fake = await _env(tmp_path, monkeypatch)
    cid = await _approved(ws, monkeypatch)
    store.set_brain_visibility(ws, "Alpha", "internal-ok")
    _research_drafts(monkeypatch, ["Alpha"])
    item = await ib.add_item("next-1", hours_ago=0, text="Can we move our 1:1 to 3pm?")
    replies_before, calls_before = len(fake.replies), fake.thread_calls
    assert await _wake(ws) == "done"

    (auto,) = await db.inbox_sends(("sent",), origin="auto")
    draft = await db.inbox_latest_draft(item["id"])
    assert auto["origin"] == "auto:bot:inbox" and auto["item_id"] == item["id"]
    assert auto["draft_id"] == draft["id"] and auto["text"] == draft["text"]
    assert auto["target_sha"] == draft["target_sha"]
    # the recipients were fetched fresh for the send (after the one fetch drafting made)
    assert fake.thread_calls - calls_before == 2 and len(fake.replies) == replies_before + 1
    out = await inbox_store.send_out(auto)
    assert out["origin"] == "auto" and out["producer"] == "bot:inbox"
    assert (await db.inbox_get_item(item["id"]))["state"] == "replied"
    wake = _last_wake()
    (row,) = [a for a in wake["actions"] if a["action"] == "auto_send"]
    assert row["verdict"] == "allow" and row["class"] == cid and row["send"] == auto["id"]
    # the self-DM tells the person after, without the reply's text
    assert wake["dm"]["auto"] and wake["dm"]["delivered"] is True
    assert "automatically" in fake.posts[-1] and draft["text"] not in fake.posts[-1]
    # the Bot's own sends are not evidence, and not the person's unedited share
    evidence = await bot_input.InboxAdapter().reply_evidence(ib.BOT)
    assert [e.outcome for e in evidence if e.draft == draft["id"]] == [ladder.AUTO]


async def test_owner_only_context_is_held_even_in_auto_class(tmp_path, monkeypatch):
    from database import db
    ws, fake = await _env(tmp_path, monkeypatch)
    await _approved(ws, monkeypatch)
    _research_drafts(monkeypatch, ["Beta"])         # Beta is owner-only (no visibility set)
    item = await ib.add_item("next-2", hours_ago=0, text="Can we move our 1:1 to 3pm?")
    replies_before = len(fake.replies)
    assert await _wake(ws) == "done"
    assert await db.inbox_sends(("reserved", "sent", "failed", "unknown"), origin="auto") == []
    assert len(fake.replies) == replies_before
    assert (await db.inbox_get_item(item["id"]))["state"] == "open"
    (row,) = [a for a in _last_wake()["actions"] if a["action"] == "auto_send"]
    assert row["verdict"] == "hold" and "owner-only" in row["reason"]
    assert (await db.inbox_latest_draft(item["id"]))["model"] == "bots:inbox", "the draft waits"


async def test_auto_send_refused_when_target_changed(tmp_path, monkeypatch):
    from database import db
    ws, fake = await _env(tmp_path, monkeypatch)
    await _approved(ws, monkeypatch)
    store.set_brain_visibility(ws, "Alpha", "internal-ok")
    _research_drafts(monkeypatch, ["Alpha"])
    item = await ib.add_item("next-3", hours_ago=0)
    # drafting sees Priya's DM; by the send someone was added to the conversation
    fake.targets = [ReplyTarget(label="Priya", recipients=("D0PRIYA01",)),
                    ReplyTarget(label="Priya, Sam", recipients=("D0PRIYA01", "U0SAM03"))]
    fake.thread_calls = 0
    replies_before = len(fake.replies)
    assert await _wake(ws) == "done"
    assert await db.inbox_sends(("reserved", "sent", "failed", "unknown"), origin="auto") == []
    assert len(fake.replies) == replies_before
    assert (await db.inbox_get_item(item["id"]))["state"] == "open"
    (row,) = [a for a in _last_wake()["actions"] if a["action"] == "auto_send"]
    assert row["verdict"] == "allow" and row["result"] == "not sent: target_changed"
    assert _last_wake()["dm"] is None or not _last_wake()["dm"].get("auto")


async def test_recall_demotes_at_once(tmp_path, monkeypatch):
    from database import db
    ws, fake = await _env(tmp_path, monkeypatch)
    cid = await _approved(ws, monkeypatch)
    store.set_brain_visibility(ws, "Alpha", "internal-ok")
    _research_drafts(monkeypatch, ["Alpha"])
    await ib.add_item("next-4", hours_ago=0)
    await _wake(ws)
    (auto,) = await db.inbox_sends(("sent",), origin="auto")
    async with _client() as c:
        page = (await c.get(f"/api/bots/{ib.BOT}")).json()
        assert [s["send"] for s in page["auto_sends"]] == [auto["id"]]
        _agent(monkeypatch)
        r = await c.post(f"/api/bots/{ib.BOT}/reply-classes/{cid}/demote",
                         json={"why": "recalled", "send": auto["id"]}, headers=UA)
        assert r.status_code == 403 and len(store.get_policy(ib.BOT).auto_classes) == 1
        _desktop(monkeypatch)
        r = await c.post(f"/api/bots/{ib.BOT}/reply-classes/{cid}/demote",
                         json={"why": "recalled", "send": auto["id"]}, headers=UA)
        assert r.status_code == 200
        assert (await c.post(f"/api/bots/{ib.BOT}/reply-classes/{cid}/demote",
                             json={"why": "recalled"}, headers=UA)).status_code == 404
    assert store.get_policy(ib.BOT).auto_classes == ()
    change = ledger.read_ledger(ib.BOT, kinds=("class_change",))[-1]
    assert (change["change"], change["by"], change["send"]) == ("demoted", "person", auto["id"])
    assert "recalled" in change["why"]
    # the next message of that class waits for the person, and no new proposal comes from
    # the sends before the demotion
    item = await ib.add_item("next-5", hours_ago=0)
    await _wake(ws)
    assert len(await db.inbox_sends(("sent",), origin="auto")) == 1
    assert (await db.inbox_get_item(item["id"]))["state"] == "open"
    assert [p for p in _class_proposals() if p["at"] > change["at"]] == []


async def test_counterpart_correction_demotes(tmp_path, monkeypatch):
    from database import db
    ws, fake = await _env(tmp_path, monkeypatch)
    cid = await _approved(ws, monkeypatch)
    store.set_brain_visibility(ws, "Alpha", "internal-ok")
    _research_drafts(monkeypatch, ["Alpha"])
    await ib.add_item("next-6", hours_ago=0)
    await _wake(ws)
    assert len(await db.inbox_sends(("sent",), origin="auto")) == 1
    # Priya answers the automatic reply: "no, I meant Thursday"
    _research_drafts(monkeypatch, ["Alpha"], ask_kind="correction")
    item = await ib.add_item("next-7", hours_ago=0, text="No, I meant Thursday, not today.")
    await _wake(ws)
    assert store.get_policy(ib.BOT).auto_classes == ()
    change = ledger.read_ledger(ib.BOT, kinds=("class_change",))[-1]
    assert (change["change"], change["by"], change["class"]) == ("demoted", "bot", cid)
    assert "correction" in change["why"]
    assert len(await db.inbox_sends(("sent",), origin="auto")) == 1, "nothing more was sent"
    assert (await db.inbox_get_item(item["id"]))["state"] == "open"
    assert [r["change"] for r in _last_wake().get("ladder", [])] == ["demoted"]


async def test_v29_migration_adds_the_draft_target(tmp_path):
    """A v26 database gets inbox_drafts.target and target_sha, keeps its drafts (an older
    draft records no target: it is never sent automatically), and a second start changes
    nothing."""
    import sqlite3
    from database.sqlite import CURRENT_SCHEMA_VERSION, SQLiteDatabase, close_all_pools
    path = tmp_path / "data.db"
    await SQLiteDatabase(db_path=str(path)).initialize()
    await close_all_pools()
    conn = sqlite3.connect(path)
    conn.execute("ALTER TABLE inbox_drafts DROP COLUMN target")
    conn.execute("ALTER TABLE inbox_drafts DROP COLUMN target_sha")
    conn.execute("INSERT INTO inbox_drafts (id, item_id, text, created_at) VALUES ('d1', 'i1', 'hi', 'x')")
    conn.execute("PRAGMA user_version = 26")
    conn.commit()
    conn.close()
    for _ in range(2):
        await SQLiteDatabase(db_path=str(path)).initialize()
        await close_all_pools()
        conn = sqlite3.connect(path)
        assert conn.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION
        assert conn.execute("SELECT id, text, target, target_sha FROM inbox_drafts").fetchall() == [
            ("d1", "hi", "{}", "")]
        conn.close()


async def test_a_send_from_the_slack_button_is_not_evidence(tmp_path, monkeypatch):
    """A draft the person sent by pressing Send on the Bot's Slack DM (design §18), where
    its text is not shown, neither counts toward the run nor breaks it."""
    from core.inbox.models import SendOrigin
    ws, _fake = await _env(tmp_path, monkeypatch)
    for _ in range(9):
        await _owner_sends_bot_draft()
    item = await ib.add_item(f"pr{next(_seq)}", hours_ago=0)
    draft = await drafting.prepare_draft(item, by="bots:inbox")
    out = await send.send_item(item["id"], draft["text"], draft["target_sha"], draft["id"],
                               origin=SendOrigin.SLACK_BUTTON)
    assert out["status"] == "sent"
    await _wake(ws)
    assert _class_proposals() == [], "nine sends from the app and one from Slack are not ten"
    await _owner_sends_bot_draft()
    assert await _wake(ws) == "done"
    (proposal,) = _class_proposals()
    assert len(proposal["sends"]) == 10 and draft["id"] not in [s["draft"] for s in proposal["sends"]]


async def test_a_proposal_whose_fields_are_not_its_class_is_not_approved(tmp_path, monkeypatch):
    """The evidence is read by a proposal's class id and the policy is given the class its
    fields make: a proposal whose fields name another class (a public thread, say) is
    refused, and nothing is added to the policy."""
    ws, _fake = await _env(tmp_path, monkeypatch)
    for _ in range(10):
        await _owner_sends_bot_draft()
    assert await _wake(ws) == "done"
    (proposal,) = _class_proposals()
    real = proposal["auto_class"]["id"]
    wider = {**PRIYA_CLASS, "kind": "thread", "public": True, "external": True, "id": real}
    executor.record(ib.BOT, "escalation", escalation="ac-forged", asks="policy-change-request",
                    summary="Send replies to Priya automatically?", thread=None, proposal=None,
                    auto_class=wider, sends=proposal["sends"], wake="w-x")
    _desktop(monkeypatch)
    async with _client() as c:
        r = await c.post(f"/api/bots/{ib.BOT}/reply-classes/approve",
                         json={"escalation": "ac-forged"}, headers=UA)
    assert r.status_code == 404, r.text
    assert store.get_policy(ib.BOT).auto_classes == ()


async def test_send_prepared_takes_only_an_automatic_origin(tmp_path, monkeypatch):
    await _env(tmp_path, monkeypatch)
    item = await ib.add_item(f"pr{next(_seq)}", hours_ago=0)
    draft = await drafting.prepare_draft(item, by="bots:inbox")
    for origin in ("click", "slack_button", "auto"):
        with pytest.raises(ValueError):
            await send.send_prepared(item["id"], draft["id"], origin=origin)


async def test_policy_editor_without_classes_keeps_them(tmp_path, monkeypatch):
    ws, _fake = await _env(tmp_path, monkeypatch)
    cid = await _approved(ws, monkeypatch)
    policy = store.policy_to_dict(store.get_policy(ib.BOT))
    async with _client() as c:
        # fewer classes than stored (say one was demoted while the editor was open): kept
        r = await c.put(f"/api/bots/{ib.BOT}/policy", json={"policy": {**policy, "auto_classes": []}},
                        headers=UA)
    assert r.status_code == 200
    assert [ReplyClass.from_dict(e).id for e in store.get_policy(ib.BOT).auto_classes] == [cid]


async def test_another_audience_of_the_same_counterpart_is_not_automatic(tmp_path, monkeypatch):
    from database import db
    ws, fake = await _env(tmp_path, monkeypatch)
    await _approved(ws, monkeypatch)
    store.set_brain_visibility(ws, "Alpha", "internal-ok")
    _research_drafts(monkeypatch, ["Alpha"])
    # Priya asks in a shared channel: same counterpart, another audience
    fake.targets = [ReplyTarget(label="#launch-shared", recipients=("C0SHARED",))]
    fake.thread_calls = 0
    item = await ib.add_item("shared-1", hours_ago=0, channel="C0SHARED")
    replies_before = len(fake.replies)
    assert await _wake(ws) == "done"
    assert len(fake.replies) == replies_before
    assert await db.inbox_sends(("reserved", "sent", "failed", "unknown"), origin="auto") == []
    assert (await db.inbox_get_item(item["id"]))["state"] == "open"
    assert [a for a in _last_wake()["actions"] if a["action"] == "auto_send"] == []


async def test_a_class_stopped_while_the_wake_runs_is_not_sent(tmp_path, monkeypatch):
    from database import db
    ws, fake = await _env(tmp_path, monkeypatch)
    cid = await _approved(ws, monkeypatch)
    store.set_brain_visibility(ws, "Alpha", "internal-ok")
    _research_drafts(monkeypatch, ["Alpha"])
    _demote_during_research(monkeypatch, cid)
    item = await ib.add_item("next-8", hours_ago=0)
    replies_before = len(fake.replies)
    await _wake(ws)
    assert len(fake.replies) == replies_before
    assert await db.inbox_sends(("reserved", "sent", "failed", "unknown"), origin="auto") == []
    assert (await db.inbox_get_item(item["id"]))["state"] == "open"
    (row,) = [a for a in _last_wake()["actions"] if a["action"] == "auto_send"]
    assert row["verdict"] == "hold" and "stopped while" in row["reason"]


async def test_an_unknown_auto_send_is_told_and_demotable(tmp_path, monkeypatch):
    from database import db
    ws, fake = await _env(tmp_path, monkeypatch)
    cid = await _approved(ws, monkeypatch)
    store.set_brain_visibility(ws, "Alpha", "internal-ok")
    _research_drafts(monkeypatch, ["Alpha"])

    async def lost(ref, text):
        fake.replies.append((ref, text))
        raise RuntimeError("the connection dropped after the post")
    monkeypatch.setattr(fake, "reply", lost)
    await ib.add_item("next-9", hours_ago=0)
    await _wake(ws)
    (unknown,) = await db.inbox_sends(("unknown",), origin="auto")
    wake = _last_wake()
    (row,) = [a for a in wake["actions"] if a["action"] == "auto_send"]
    assert row["result"].startswith("maybe sent") and row["send"] == unknown["id"]
    assert wake["dm"]["auto"], "the person is told it may have gone out"
    assert [s["send"] for s in ladder.auto_sends(ledger.read_ledger(ib.BOT))] == [unknown["id"]]
    assert executor.demote_class(ib.BOT, cid, "you recalled an automatic reply", by="person",
                                 send=unknown["id"])


async def test_a_proposal_whose_evidence_broke_is_withdrawn(tmp_path, monkeypatch):
    ws, _fake = await _env(tmp_path, monkeypatch)
    for _ in range(10):
        await _owner_sends_bot_draft()
    await _wake(ws)
    (proposal,) = _class_proposals()
    await _owner_sends_bot_draft(edit=True)       # the person changed the next draft
    _desktop(monkeypatch)
    async with _client() as c:
        r = await c.post(f"/api/bots/{ib.BOT}/reply-classes/approve",
                         json={"escalation": proposal["escalation"]}, headers=UA)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "evidence_changed"
    assert store.get_policy(ib.BOT).auto_classes == ()
    await _wake(ws)
    closed = [r for r in ledger.read_ledger(ib.BOT, kinds=("escalation_closed",))
              if r["escalation"] == proposal["escalation"]]
    assert [c["why"] for c in closed] == ["evidence changed"]
    assert ledger.summary(ib.BOT)["open_escalations"] == []


async def test_resending_a_failed_auto_send_is_the_persons_click(tmp_path, monkeypatch):
    from core.inbox.sources.base import SendFailed
    from database import db
    ws, fake = await _env(tmp_path, monkeypatch)
    await _approved(ws, monkeypatch)
    store.set_brain_visibility(ws, "Alpha", "internal-ok")
    _research_drafts(monkeypatch, ["Alpha"])
    real_reply = SendingSlack.reply

    async def refused(ref, text):
        raise SendFailed("rate limited")
    monkeypatch.setattr(fake, "reply", refused)
    await ib.add_item("next-10", hours_ago=0)
    await _wake(ws)
    (failed,) = await db.inbox_sends(("failed",), origin="auto")
    monkeypatch.setattr(fake, "reply", lambda ref, text: real_reply(fake, ref, text))
    out = await send.resend(failed["id"])
    assert out["status"] == "sent" and out["origin"] == "click"
    assert (await db.inbox_get_send(failed["id"]))["origin"] == "click"


async def test_the_bots_own_replies_are_not_the_persons_in_the_measures(tmp_path, monkeypatch):
    from core.inbox import feedback
    ws, _fake = await _env(tmp_path, monkeypatch)
    item = await ib.add_item("auto-only", hours_ago=0, channel="D0OTHER01", author="U0LEI04", name="Lei")
    assert await feedback.record(item, "replied", origin="auto")
    measures = await bot_input.InboxAdapter().measures(ib.BOT)
    assert measures["handled_by_hand_share"] is None, "no reply of the person's own"


async def test_the_evidence_limit_keeps_every_send_of_a_draft(tmp_path, monkeypatch):
    """The limit picks drafts, then every send of each joins in (a draft is never cut
    between two of its sends)."""
    from database import db
    ws, _fake = await _env(tmp_path, monkeypatch)
    item = await ib.add_item("lim-1", hours_ago=0)
    old = await drafting.prepare_draft(item, by="bots:inbox")
    new = await drafting.prepare_draft(item, by="bots:inbox")
    for n, status in enumerate(("failed", "sent")):
        stamp = inbox_store.ts(inbox_store.now() + timedelta(seconds=n))
        assert await db.inbox_insert_send({
            "id": f"snd_lim{n}", "item_id": item["id"], "source_id": "slack-1",
            "draft_id": new["id"], "origin": "click", "target": new["target"],
            "target_sha": new["target_sha"], "text": new["text"], "status": status,
            "external_msg_id": None, "url": "", "error": "", "created_at": stamp,
            "sent_at": stamp if status == "sent" else None, "updated_at": stamp})
    (row,) = await db.inbox_drafts_by_maker("bots:inbox", "", limit=1)
    assert row["id"] == new["id"] and old["id"] != new["id"]
    assert [x["status"] for x in row["sends"]] == ["failed", "sent"]


def test_slack_threads_of_one_channel_are_one_audience():
    target = {"recipients": ["C0LAUNCH:1764400000.000100"], "public": False}
    other = {"recipients": ["C0LAUNCH:1764500000.000200"], "public": False}
    row = {"source_id": "slack-1", "author_id": ib.PRIYA, "source_kind": "slack", "meta": "{}"}
    a = bot_input._draft_class({**row, "target": json.dumps(target)}, None, set())
    b = bot_input._draft_class({**row, "target": json.dumps(other)}, None, set())
    c = bot_input._draft_class({**row, "target": json.dumps({"recipients": ["C0OTHER:1"]})}, None, set())
    assert a.kind == "thread" and a.id == b.id != c.id


async def test_approve_is_not_misreported_when_nothing_can_be_judged(tmp_path, monkeypatch):
    ws, _fake = await _env(tmp_path, monkeypatch)
    for _ in range(10):
        await _owner_sends_bot_draft()
    await _wake(ws)
    (proposal,) = _class_proposals()
    _desktop(monkeypatch)

    readable = bot_input.InboxAdapter.reply_evidence

    async def unreadable(self, bot_id):
        raise RuntimeError("database locked")
    monkeypatch.setattr(bot_input.InboxAdapter, "reply_evidence", unreadable)
    url = f"/api/bots/{ib.BOT}/reply-classes/approve"
    async with _client() as c:
        r = await c.post(url, json={"escalation": proposal["escalation"]}, headers=UA)
        assert r.status_code == 503 and r.json()["detail"]["code"] == "evidence_unavailable"
        # an escalation that is not a class proposal is answered as such, not as changed evidence
        executor.record(ib.BOT, "escalation", escalation="e-ask", asks="only-person-can-decide",
                        summary="Acme wants a discount")
        r = await c.post(url, json={"escalation": "e-ask"}, headers=UA)
        assert r.status_code == 404
        # an open proposal of a Bot whose policy is gone: refused, nothing added
        monkeypatch.setattr(bot_input.InboxAdapter, "reply_evidence", readable)
        policy_file = store.bot_store_dir(ib.BOT) / "policy.json"
        saved = policy_file.read_text(encoding="utf-8")
        policy_file.unlink()

        def never(*_a, **_k):
            raise AssertionError("the gate refuses before approve_class runs")
        monkeypatch.setattr(executor, "approve_class", never)
        r = await c.post(url, json={"escalation": proposal["escalation"]}, headers=UA)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "not_approved"
        assert not policy_file.exists()
        policy_file.write_text(saved, encoding="utf-8")
    assert store.get_policy(ib.BOT).auto_classes == ()


def test_a_stored_class_of_an_older_shape_is_dropped_not_the_policy(tmp_path, monkeypatch):
    bf.make_workspace(tmp_path, monkeypatch)
    old_shape = {"source": "slack-1", "counterpart": ib.PRIYA, "kind": "dm", "public": False}
    store._write_json(store.bot_store_dir(bf.BOT) / "policy.json",
                      {"policy": {**bf.POLICY, "auto_classes": [old_shape, PRIYA_CLASS]}})
    policy = store.get_policy(bf.BOT)
    assert policy is not None and policy.act == bf.POLICY["act"]
    assert [dict(e) for e in policy.auto_classes] == [PRIYA_CLASS]
