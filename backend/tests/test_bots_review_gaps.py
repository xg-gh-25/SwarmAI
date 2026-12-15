"""Gaps an independent review of the Bots send gate found (design 2026-11-27-bots §4, §6.3,
§15.10; closeout §5.6), each checked against the real Bots and Inbox modules with the
repo's fakes for Slack, mail and the models:

1. who a reply reaches decides whether a thread is external, not only who wrote in it: a
   mail an internal colleague sent with an outsider in Cc, or one whose recipients are not
   known, makes the thread external;
2. Accept is refused while a protected record (a ``bot.yaml`` a session rewrote) changed
   outside the Bots page, naming it, so the person confirms it first;
3. a mail a machine wrote (an auto-reply) is marked as a bot's; list mail stays bulk.
"""
from __future__ import annotations

import json
from datetime import timedelta

import pytest

from core.bots import record_hashes, store
from core.inbox import bot_input, store as inbox_store
from core.inbox.models import Identity, ItemState, Lane, Message, ThreadRef
from tests import bots_fixtures as bf
from tests import inbox_bot_fixtures as ib
from tests import inbox_fakes as fx

ME = "owner@corp.example"
PRIYA_MAIL = "priya@corp.example"
VENDOR = "sam@vendor.example"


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


# ── 2. Accept refuses records changed outside the Bots page ─────────────────

def _accepted_bot(tmp_path, monkeypatch):
    ws = bf.make_workspace(tmp_path, monkeypatch, measures=("handled_share",))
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


# ── 3. a machine's mail ─────────────────────────────────────────────────────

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
