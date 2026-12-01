"""Gaps an independent review of the Bots send gate found (design 2026-11-27-bots §4, §6.3,
§15.10; closeout §5.6), each checked against the real Bots and Inbox modules with the
repo's fakes for Slack, mail and the models:

1. who a reply reaches decides whether a thread is external, not only who wrote in it: a
   mail an internal colleague sent with an outsider in Cc, or one whose recipients are not
   known, makes the thread (and the reply class) external;
2. the person's own facts given to research count as owner-only content toward an
   outsider: an automatic send that used them on an external thread is held;
3. Accept is refused while a protected record (a ``bot.yaml`` a session rewrote) changed
   outside the Bots page, naming it, so the person confirms it first;
4. the loop guard: a Bot never answers a message a machine wrote on its own, nor sends a
   second automatic reply when no person wrote in the thread since its last one.
"""
from __future__ import annotations

import json
from datetime import timedelta

import pytest

from core.bots import ladder, ledger, record_hashes, store
from core.bots.ladder import ReplyClass
from core.bots.policy import ALLOW, HOLD, REFUSE, decide, parse_policy
from core.inbox import bot_input, store as inbox_store
from core.inbox.models import Identity, ItemState, Lane, Message, ThreadRef
from tests import bots_fixtures as bf
from tests import inbox_bot_fixtures as ib
from tests import inbox_fakes as fx
from tests import test_bots_ladder as lt

ME = "owner@corp.example"
PRIYA_MAIL = "priya@corp.example"
VENDOR = "sam@vendor.example"
PERSONAL = [{"kind": "counterpart-history", "ref": ib.PRIYA, "thread": "t1"}]


# ── 1. external from every recipient ────────────────────────────────────────

@pytest.fixture
async def clean_inbox():
    """The Inbox empty before and after: a connected mail source never outlives its test."""
    await fx.clear()
    yield
    await fx.clear()


async def _mail_source(source_id: str = "mail-1") -> dict:
    from database import db
    stamp = inbox_store.ts(inbox_store.now() - timedelta(days=10))
    await db.inbox_put_source({
        "id": source_id, "kind": "mail", "backend": "mcp:aws-outlook-mcp",
        "category": "conversation", "config": "{}", "enabled": 1, "interval_s": 900,
        "cursor": None, "me": inbox_store.identity_to_json(Identity(ids=frozenset({ME}), display="Me")),
        "can_send": 1, "health": "ok", "fix": "", "last_pull_at": None, "last_attempt_at": None,
        "last_error": "", "created_at": stamp, "updated_at": stamp})
    return await db.inbox_get_source(source_id)


def _mail(external_id: str, *, author: str = PRIYA_MAIL, to=(ME,), cc=(), reply_to=(),
          extra: dict | None = None) -> Message:
    return Message(external_id=external_id, thread=ThreadRef("mail", {"conversation": "CONV-1"}),
                   author_id=author, author_name="Priya",
                   received_at=inbox_store.now() - timedelta(minutes=5), text="Can you approve?",
                   title="Budget", is_direct=True,
                   extra=extra if extra is not None else
                   {"to": list(to), "cc": list(cc), "reply_to": list(reply_to), "conversation": "CONV-1"})


async def _store_mail(msg: Message, *, meta_update: dict | None = None,
                      drop_recipients: bool = False) -> dict:
    from database import db
    row = inbox_store.message_to_item_row("mail-1", msg, Lane.REPLY, None, state=ItemState.OPEN,
                                          triaged=True)
    meta = json.loads(row["meta"])
    if drop_recipients:
        meta.pop("recipients", None)        # as an item stored before recipients were kept
    meta.update(meta_update or {})
    row["meta"] = json.dumps(meta)
    stored = await db.inbox_insert_items([row])
    return await db.inbox_get_item(stored[msg.external_id][0])


async def _only_thread():
    threads, _ = await bot_input.InboxAdapter().pending("inbox", None)
    (thread,) = threads
    return thread


async def test_mail_recipients_are_stored_in_meta():
    row = inbox_store.message_to_item_row(
        "mail-1", _mail("<m1@x>", to=(ME, "team@corp.example"), cc=(VENDOR,), reply_to=("b@corp.example",)),
        Lane.REPLY, None)
    meta = json.loads(row["meta"])
    assert meta["recipients"] == [ME, "team@corp.example", VENDOR, "b@corp.example"]
    # a source with no recipients (Slack) records none; a list too long to keep is unknown
    slack = inbox_store.message_to_item_row("slack-1", ib.message("s1"), Lane.REPLY, None)
    assert "recipients" not in json.loads(slack["meta"])
    many = [f"p{i}@corp.example" for i in range(inbox_store.MAX_RECIPIENTS + 1)]
    long_row = inbox_store.message_to_item_row("mail-1", _mail("<m2@x>", to=many), Lane.REPLY, None)
    assert "recipients" not in json.loads(long_row["meta"])
    # an address longer than an item keeps is never stored cut (it could end in your domain)
    cut = "x" * 190 + "@vendor.example" + "@corp.example"
    cut_row = inbox_store.message_to_item_row("mail-1", _mail("<m3@x>", cc=(cut,)), Lane.REPLY, None)
    assert "recipients" not in json.loads(cut_row["meta"])


async def test_submitted_row_does_not_make_a_mail_thread_external(clean_inbox):
    """A producer's own row on a mail thread (a submitted draft) has no recipients: it is
    no message anyone received, so it leaves an internal thread internal."""
    from database import db
    await _mail_source()
    msg = _mail("<m1@corp>")
    await _store_mail(msg)
    row = inbox_store.message_to_item_row("mail-1", Message(**{**_mail("<sub@x>").__dict__, "extra": {}}),
                                          Lane.PROPOSED, None, origin="submit:digest", producer="digest")
    await db.inbox_insert_items([row])
    assert not (await _only_thread()).external


async def test_internal_author_with_outside_cc_is_external(clean_inbox):
    await _mail_source()
    await _store_mail(_mail("<m1@corp>", cc=(VENDOR,)))
    thread = await _only_thread()
    assert all(not p.external for p in thread.participants), "every author is internal"
    assert thread.external, "the reply's thread reaches an outsider in Cc"


async def test_unknown_mail_recipients_are_external(clean_inbox):
    await _mail_source()
    await _store_mail(_mail("<m1@corp>"), drop_recipients=True)
    assert (await _only_thread()).external, "an item stored without its recipients: unknown"
    await fx.clear()
    await _mail_source()
    await _store_mail(_mail("<m2@corp>", to=(), cc=()))
    assert (await _only_thread()).external, "no To and no Cc: who got it is unknown"


async def test_all_internal_mail_thread_stays_internal(clean_inbox):
    await _mail_source()
    await _store_mail(_mail("<m1@corp>", to=(ME, "team@corp.example"), cc=("lee@corp.example",)))
    assert not (await _only_thread()).external


async def test_reply_class_is_external_with_outside_cc(clean_inbox):
    await _mail_source()
    item = await _store_mail(_mail("<m1@corp>", cc=(VENDOR,)))
    target = json.dumps({"label": "Priya", "recipients": [PRIYA_MAIL], "public": False})
    cls = bot_input._draft_class({**item, "target": target}, None, {"corp.example"})
    assert cls is not None and cls.external, "the item's Cc reaches outside"
    # a Reply-To outside the organisation (the reply goes there) is external too
    plain = await _store_mail(_mail("<m2@corp>"))
    elsewhere = json.dumps({"label": "x", "recipients": [VENDOR], "public": False})
    assert bot_input._draft_class({**plain, "target": elsewhere}, None, {"corp.example"}).external
    inside = bot_input._draft_class({**plain, "target": target}, None, {"corp.example"})
    assert inside is not None and not inside.external


# ── 2. personal facts are owner-only toward an outsider ─────────────────────

def _policy(**extra):
    return parse_policy({**bf.POLICY, **extra})


def test_personal_facts_hold_auto_send_on_external_thread():
    outside = {**lt.PRIYA_CLASS, "external": True}
    policy = _policy(auto_classes=[outside])
    record = {"units": [], "brains": [], "reads": [], "personal": PERSONAL}
    held = ladder.auto_decision(ReplyClass(**outside), "question", record, policy, thread_external=True)
    assert held.verdict == HOLD and "your own facts" in held.reason
    clean = {**record, "personal": []}
    assert ladder.auto_decision(ReplyClass(**outside), "question", clean, policy,
                                thread_external=True).verdict == ALLOW


def test_personal_facts_on_internal_thread_still_auto_send():
    policy = _policy(auto_classes=[lt.PRIYA_CLASS])
    record = {"units": [], "brains": [], "reads": [], "personal": PERSONAL}
    assert ladder.auto_decision(ReplyClass(**lt.PRIYA_CLASS), "question", record,
                                policy).verdict == ALLOW


def test_decide_refuses_personal_facts_on_external_thread():
    policy = _policy()
    action = {"action": "draft_reply", "thread": "t1"}
    record = {"units": [], "brains": [], "reads": [], "personal": PERSONAL}
    external = {"threads": {"t1": {"external": True}}}
    assert decide(action, external, record, policy).verdict == REFUSE
    assert decide(action, external, {**record, "personal": []}, policy).verdict == ALLOW
    assert decide(action, {"threads": {"t1": {"external": False}}}, record, policy).verdict == ALLOW


async def test_context_record_lists_personal_facts_without_text(tmp_path, monkeypatch):
    from core.bots import executor
    ws, _fake = await lt._env(tmp_path, monkeypatch)
    store.set_brain_visibility(ws, "Alpha", "internal-ok")
    lt._research_drafts(monkeypatch, ["Alpha"])
    seen: list[dict] = []
    real = executor.decide

    def spy(action, facts, record, policy):
        seen.append(record)
        return real(action, facts, record, policy)
    monkeypatch.setattr(executor, "decide", spy)
    item = await ib.add_item("pf-1", hours_ago=0)
    assert await lt._wake(ws) == "done"
    tid = bot_input.thread_id("slack-1", item["thread_key"])
    (record,) = [r for r in seen if r.get("brains")]
    assert record["personal"] == [{"kind": "counterpart-history", "ref": ib.PRIYA, "thread": tid}]
    assert all("text" not in p for p in record["personal"]), "the record never holds the text"


# ── 3. Accept refuses records changed outside the Bots page ─────────────────

def _accepted_bot(tmp_path, monkeypatch):
    ws = bf.make_workspace(tmp_path, monkeypatch, measures=("handled_share",))
    store.set_policy(bf.BOT, bf.POLICY)
    store.accept(ws, bf.BOT)
    assert record_hashes.changed(bf.BOT) == []
    return ws


def _rewrite_definition(ws) -> None:
    from core.bots.definition import DEFINITION_FILE, bot_dir
    path = bot_dir(ws, bf.BOT) / DEFINITION_FILE
    path.write_bytes(path.read_bytes() + b"\n# a session's edit\n")


def test_accept_refused_when_bot_yaml_changed(tmp_path, monkeypatch):
    ws = _accepted_bot(tmp_path, monkeypatch)
    before = store.get_accepted(bf.BOT)
    _rewrite_definition(ws)
    with pytest.raises(store.RecordsChanged) as exc:
        store.accept(ws, bf.BOT)
    assert exc.value.kinds == ["definition"] and "bot.yaml" in str(exc.value)
    assert store.get_accepted(bf.BOT) == before, "nothing recorded"
    assert record_hashes.changed(bf.BOT) == ["definition"], "the edit still waits for the confirm"
    # once the person confirms the change on the Bots page, Accept records again
    assert record_hashes.confirm(bf.BOT) == ["definition"]
    store.accept(ws, bf.BOT)


def test_accept_with_unchanged_records_still_records(tmp_path, monkeypatch):
    ws = _accepted_bot(tmp_path, monkeypatch)
    first = store.get_accepted(bf.BOT)["at"]
    record = store.accept(ws, bf.BOT)
    assert record["at"] >= first and record_hashes.changed(bf.BOT) == []


def test_accept_route_answers_409_naming_bot_yaml(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routers import bots as bots_router
    from tests.caller_helpers import with_caller
    bf.reset_home_checks(monkeypatch)
    ws = _accepted_bot(tmp_path, monkeypatch)
    app = FastAPI()
    app.include_router(bots_router.router)
    c = TestClient(app)
    with_caller(app)
    _rewrite_definition(ws)
    protected = record_hashes._latest(record_hashes._connect(), bf.BOT)["definition"]
    now = c.get(f"/api/bots/{bf.BOT}").json()["current"]
    r = c.post(f"/api/bots/{bf.BOT}/accept", json={
        "sop_sha": now["sop"]["sha"], "scripts": {x["measure"]: x["sha"] for x in now["scripts"]}})
    assert r.status_code == 409
    detail = r.json()["detail"]
    assert detail["code"] == "records_changed" and "bot.yaml" in detail["message"]
    assert detail["kinds"] == ["definition"]
    assert record_hashes._latest(record_hashes._connect(), bf.BOT)["definition"] == protected


# ── 4. the loop guard ───────────────────────────────────────────────────────

def _dm(external_id: str, *, minutes_ago: float = 0.0, is_bot: bool = False,
        text: str = "Can we move our 1:1 to 3pm?") -> Message:
    return Message(external_id=external_id, thread=ib.dm_ref(), author_id=ib.PRIYA, author_name="Priya",
                   received_at=inbox_store.now() - timedelta(minutes=minutes_ago), text=text,
                   is_direct=True, is_bot=is_bot)


async def _store_dm(msg: Message, lane: str = "reply") -> dict:
    from database import db
    row = inbox_store.message_to_item_row("slack-1", msg, Lane(lane), None, state=ItemState.OPEN,
                                          triaged=True)
    stored = await db.inbox_insert_items([row])
    return await db.inbox_get_item(stored[msg.external_id][0])


async def _auto_env(tmp_path, monkeypatch):
    ws, fake = await lt._env(tmp_path, monkeypatch)
    await lt._approved(ws, monkeypatch)
    store.set_brain_visibility(ws, "Alpha", "internal-ok")
    lt._research_drafts(monkeypatch, ["Alpha"])
    return ws, fake


async def _auto_sends() -> list[dict]:
    from database import db
    return await db.inbox_sends(("reserved", "sent", "unknown"), origin="auto")


async def test_auto_send_held_when_answering_an_automatic_message(tmp_path, monkeypatch):
    """The reproduction: the counterpart's auto-responder answers each automatic reply
    (a Slack message its bot posted as them); without the guard every answer is answered
    again, wake after wake."""
    ws, fake = await _auto_env(tmp_path, monkeypatch)
    first = _dm("loop-0")
    fake.thread_messages = [first]
    await _store_dm(first)
    assert await lt._wake(ws) == "done"
    assert len(await _auto_sends()) == 1, "the first, human-written message is answered"
    for i in range(1, 4):
        auto = _dm(f"loop-{i}", is_bot=True, text="I am away until Monday. This is an automatic reply.")
        fake.thread_messages = [*fake.thread_messages, auto]
        # triage may raise an automated message to AWARE (its ceiling), which a Bot reads
        await _store_dm(auto, lane="aware")
        assert await lt._wake(ws) == "done"
    assert len(await _auto_sends()) == 1, "no automatic message is ever answered automatically"
    rows = [a for r in ledger.read_ledger(ib.BOT) if r["kind"] == "wake"
            for a in r.get("actions") or () if a["action"] == "auto_send"]
    assert [r["verdict"] for r in rows[-3:]] == [HOLD, HOLD, HOLD]
    assert all("machine" in r["reason"] for r in rows[-3:])


async def test_auto_send_held_after_an_earlier_automatic_send(tmp_path, monkeypatch):
    """A message Priya wrote before the Bot's automatic reply, stored after it (Slack's
    ingest lag): the reply already went after it, so a second one waits for the person."""
    ws, fake = await _auto_env(tmp_path, monkeypatch)
    first = _dm("late-0", minutes_ago=3)
    fake.thread_messages = [first]
    await _store_dm(first)
    assert await lt._wake(ws) == "done"
    assert len(await _auto_sends()) == 1
    late = _dm("late-1", minutes_ago=2, text="Also, can you bring the budget?")
    fake.thread_messages = [first, late]
    await _store_dm(late)
    assert await lt._wake(ws) == "done"
    assert len(await _auto_sends()) == 1, "no person wrote since the automatic reply"
    (row,) = [a for a in lt._last_wake()["actions"] if a["action"] == "auto_send"]
    assert row["verdict"] == HOLD and "already went" in row["reason"]


async def test_human_reply_after_auto_send_still_sends(tmp_path, monkeypatch):
    ws, fake = await _auto_env(tmp_path, monkeypatch)
    first = _dm("hum-0", minutes_ago=3)
    fake.thread_messages = [first]
    await _store_dm(first)
    assert await lt._wake(ws) == "done"
    assert len(await _auto_sends()) == 1
    nxt = _dm("hum-1", minutes_ago=-0.05, text="Great, and can we also move Friday's?")
    fake.thread_messages = [first, nxt]
    await _store_dm(nxt)
    assert await lt._wake(ws) == "done"
    assert len(await _auto_sends()) == 2, "a person wrote after the automatic reply"


def test_mail_auto_reply_markers_set_is_bot():
    from core.inbox.sources import mail
    from tests.test_inbox_source_mail import _cfg, _outlook
    src = mail.OutlookMcpSource(_cfg(), client=_outlook())
    me = Identity(ids=frozenset({ME}))
    base = {"itemId": "IT-1", "internetMessageId": "<m1@x>", "subject": "Re: Budget",
            "from": {"name": "Priya", "address": PRIYA_MAIL}, "toRecipients": [{"address": ME}],
            "receivedDateTime": "2026-11-20T01:00:00Z", "body": "Away."}

    def msg(**extra):
        return src._to_message(mail._record({**base, **extra}, "C"), me)
    assert not msg().is_bot
    for headers in ({"X-Autoreply": "yes"}, {"X-Autorespond": "yes"}, {"Precedence": "auto_reply"}):
        m = msg(headers=headers)
        assert m.is_bot and m.extra["automatic"], headers
    oof = msg(itemClass="IPM.Note.Rules.OofTemplate.Microsoft")
    assert oof.is_bot and oof.extra["automatic"]
    for headers in ({"Precedence": "bulk"}, {"List-Id": "<team.corp.example>"},
                    {"List-Unsubscribe": "<mailto:leave@corp.example>"}):
        listy = msg(headers=headers)
        assert listy.extra["automatic"] and not listy.is_bot, "list mail stays bulk for triage"


async def test_stored_automatic_item_alone_holds(tmp_path, monkeypatch):
    """The item a draft answers was stored as written by a machine (list mail, an
    auto-reply); the fresh thread looks human: still held."""
    ws, fake = await _auto_env(tmp_path, monkeypatch)
    msg = _dm("st-0")
    fake.thread_messages = [msg]
    from dataclasses import replace
    await _store_dm(replace(msg, extra={"automatic": True}))
    assert await lt._wake(ws) == "done"
    assert await _auto_sends() == []
    (row,) = [a for a in lt._last_wake()["actions"] if a["action"] == "auto_send"]
    assert row["verdict"] == HOLD and "machine" in row["reason"]


async def test_fresh_automatic_newest_alone_holds(tmp_path, monkeypatch):
    """The stored item carries no mark, the thread fetched fresh says its newest message
    is a bot's: held."""
    ws, fake = await _auto_env(tmp_path, monkeypatch)
    msg = _dm("fr-0")
    fake.thread_messages = [_dm("fr-0", is_bot=True)]
    await _store_dm(msg)
    assert await lt._wake(ws) == "done"
    assert await _auto_sends() == []
    (row,) = [a for a in lt._last_wake()["actions"] if a["action"] == "auto_send"]
    assert row["verdict"] == HOLD and "machine" in row["reason"]
