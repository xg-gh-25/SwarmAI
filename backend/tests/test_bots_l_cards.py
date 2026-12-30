"""What a Bot's row in the Bots list says beside its status (core/bots/cards; design
docs/design/2026-12-01-bots-entry-closeout.md §5.3, §6.2): how many things wait for the
person (``attention_count``), from the facts one ``GET /api/bots`` read.
"""
from __future__ import annotations

import shutil

from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.bots import cards, ledger, store
from routers import bots as bots_router
from tests import bots_fixtures as bf
from tests.bots_fixtures import BOT
from tests.caller_helpers import with_caller


ESC = [{"escalation": "e-plain", "asks": "only-person-can-decide"},
       {"escalation": "e-p1", "asks": "sop-change-request", "proposal": "p1"},
       {"escalation": "e-old", "asks": "sop-change-request", "proposal": "p-declined"}]


def _facts(**kw):
    args = dict(open_escalations=ESC, waiting=frozenset(), proposals=["p1", "p2"],
                draft=False, changed=False)
    args.update(kw)
    return cards.card_facts("inbox", **args)


def test_attention_count():
    replies = frozenset({"reply:ib-a", "reply:ib-b"})
    # an SOP proposal and the escalation asking for it are one decision (one row on the
    # page): proposal:p1 only; an escalation about a proposal no longer waiting is an ask
    assert _facts(waiting=replies)["attention_count"] == 2 + 2 + 2
    assert _facts(waiting=replies, changed=True)["attention_count"] == 7, "records:<bot> once"
    # different user actions add up even on one thread; the same key counts once
    same_thread = [{"escalation": "e-x", "thread": "ib-a"}, {"escalation": "e-x", "thread": "ib-a"}]
    assert _facts(waiting=frozenset({"reply:ib-a"}), open_escalations=same_thread,
                  proposals=[])["attention_count"] == 2
    # several open escalations about one thread (an older version recorded one per rewording
    # of the same ask) are one thing to do; an SOP proposal is told apart by its text
    reworded = [{"escalation": f"e-{n}", "asks": "only-person-can-decide", "thread": "ib-a",
                 "summary": f"wording {n}"} for n in range(8)]
    assert _facts(open_escalations=reworded, proposals=[])["attention_count"] == 1
    assert _facts(open_escalations=reworded + [{"escalation": "e-b", "asks": "only-person-can-decide",
                                                "thread": "ib-b"}], proposals=[])["attention_count"] == 2
    sops = [{"escalation": "s1", "asks": "sop-change-request", "text_sha": "aa"},
            {"escalation": "s2", "asks": "sop-change-request", "text_sha": "bb"}]
    assert _facts(open_escalations=sops, proposals=[])["attention_count"] == 2
    # a draft is one thing to do, whatever old records say
    assert _facts(draft=True, changed=None, proposals=None, waiting=None) == {"attention_count": 1, "waits": {"draft": 1}}
    # nothing waits
    assert _facts(open_escalations=[], proposals=[])["attention_count"] == 0
    # a source that could not be read: no partial sum
    assert _facts(waiting=None)["attention_count"] is None
    assert _facts(proposals=None)["attention_count"] is None
    assert _facts(changed=None)["attention_count"] is None
    assert _facts(open_escalations=None)["attention_count"] is None


def _inbox_bot(ws):
    """An enabled Bot ``inbox`` (the Inbox Bot) next to the fixture's Bot."""
    from bot_plugins.inbox.template import INBOX_BOT
    shutil.copytree(ws / "Bots" / BOT, ws / "Bots" / INBOX_BOT)
    store.set_goal(INBOX_BOT, "Nobody who needs my reply is missed.")
    store.accept(ws, INBOX_BOT)
    return INBOX_BOT


def test_list_route_one_read_each(tmp_path, monkeypatch):
    from database import db
    ws = bf.make_workspace(tmp_path, monkeypatch)
    bf.ready_bot(ws)
    inbox = _inbox_bot(ws)
    for bot in (BOT, inbox):
        ledger.append_record(bot, "wake", wake="w0", outcome="quiet",
                             measures={"handled_by_hand_share": 0.9})
        ledger.append_record(bot, "escalation", escalation=f"e-{bot}", asks="only-person-can-decide",
                             summary="decide", thread="t1", proposal=None)
    reads: list[str] = []
    real = ledger._records

    def counting(bot_id):
        reads.append(bot_id)
        return real(bot_id)
    monkeypatch.setattr(ledger, "_records", counting)
    replies: list[int] = []

    async def reply_threads(owner):
        replies.append(1)
        return [("slack-1", "D1:1"), ("slack-1", "D2:2")]
    monkeypatch.setattr(db, "inbox_reply_threads", reply_threads, raising=False)
    app = FastAPI()
    from core.bots.plugins import include_routes
    include_routes(app)
    app.include_router(bots_router.router)
    c = TestClient(app)
    with_caller(app)
    cards_ = {card["id"]: card for card in c.get("/api/bots").json()}
    assert sorted(reads) == sorted([BOT, inbox]), "each Bot's ledger once"
    assert replies == [1], "the Inbox's reply threads once for the whole list"
    assert cards_[inbox]["attention_count"] == 2 + 1, "two threads wait on a reply, one escalation"
    assert cards_[BOT]["attention_count"] == 1, "another Bot: no Inbox replies"
    # the Inbox Bot's own page counts the same as its card in the list
    replies.clear()
    page = c.get(f"/api/bots/{inbox}").json()
    assert page["attention_count"] == cards_[inbox]["attention_count"] == 3 and replies == [1]
    assert c.get(f"/api/bots/{BOT}").json()["attention_count"] == 1
    # so does the card pause and resume answer with
    assert c.post(f"/api/bots/{inbox}/pause").json()["attention_count"] == 3
    assert c.post(f"/api/bots/{inbox}/resume").json()["attention_count"] == 3

    # the Inbox cannot be read: the Inbox Bot's count is unknown, the list still answers
    async def broken(owner):
        raise RuntimeError("db locked")
    monkeypatch.setattr(db, "inbox_reply_threads", broken, raising=False)
    cards_ = {card["id"]: card for card in c.get("/api/bots").json()}
    assert cards_[inbox]["attention_count"] is None and cards_[BOT]["attention_count"] == 1


def test_a_list_of_many_bots_parses_no_unchanged_ledger(tmp_path, monkeypatch):
    """More Bots than the ledger cache keeps records of (``MAX_CACHED``): a second read of
    the list parses nothing when no ledger changed, and a changed one is parsed again."""
    from database import db
    ws = bf.make_workspace(tmp_path, monkeypatch)
    bots = [BOT] + [f"bot-{i}" for i in range(ledger.MAX_CACHED + 2)]
    for bot in bots[1:]:
        shutil.copytree(ws / "Bots" / BOT, ws / "Bots" / bot)
    for bot in bots:
        for i in range(30):
            ledger.append_record(bot, "wake", wake=f"w{i}", outcome="quiet", measures={"m": i})

    async def none(owner):
        return []
    monkeypatch.setattr(db, "inbox_reply_threads", none, raising=False)
    app = FastAPI()
    from core.bots.plugins import include_routes
    include_routes(app)
    app.include_router(bots_router.router)
    c = TestClient(app)
    with_caller(app)
    assert len(c.get("/api/bots").json()) == len(bots)
    parsed: list[int] = []
    real = ledger._parse_lines

    def counting(text):
        parsed.append(text.count("\n"))
        return real(text)
    monkeypatch.setattr(ledger, "_parse_lines", counting)
    first = c.get("/api/bots").json()
    assert parsed == [], "no ledger changed: none is parsed again"
    ledger.append_record(bots[2], "escalation", escalation="e1", asks="only-person-can-decide",
                         summary="decide", thread="t1", proposal=None)
    again = {card["id"]: card for card in c.get("/api/bots").json()}
    assert len(parsed) == 1, "only the changed ledger"
    assert again[bots[2]]["open_escalations"] == 1
    assert {card["id"]: card["open_escalations"] for card in first} == \
        {b: (0 if b != bots[2] else 0) for b in bots}
    # a rewording of the same ask about t1 (an older version recorded one each) is one
    ledger.append_record(bots[2], "escalation", escalation="e2", asks="only-person-can-decide",
                         summary="please decide", thread="t1", proposal=None)
    card = {c_["id"]: c_ for c_ in c.get("/api/bots").json()}[bots[2]]
    assert (card["open_escalations"], card["attention_count"]) == (1, 1)
