"""The links a Bot's message carries (core/bots/dm.py; design
docs/design/2026-12-01-bots-entry-closeout.md §5.2): ``swarmai://bots/<bot>?page=...``,
with the Inbox item a line is about when there is one, so the desktop app opens that Bot,
page and item. The old ``tab=`` and thread-only forms are read by the app, never written.
"""
from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import date
from types import SimpleNamespace

import pytest

from core.bots import dm, executor
from core.bots.definition import load_bot
from core.bots.policy import parse_policy
from tests.bots_fixtures import BOT, POLICY, make_workspace, thread


def test_open_link_forms():
    assert dm.open_link("inbox", "ib-0123456789abcdef", "it_0123456789abcdef") == (
        "swarmai://bots/inbox?page=work&item=it_0123456789abcdef&thread=ib-0123456789abcdef")
    assert dm.open_link("inbox", "ib-1") == "swarmai://bots/inbox?page=work&thread=ib-1"
    assert dm.open_link("inbox", "ib-1", "") == "swarmai://bots/inbox?page=work&thread=ib-1"
    assert dm.report_link("inbox") == "swarmai://bots/inbox?page=report"
    # every value is percent-encoded: a thread id with ':' or '&' cannot add a query key
    assert dm.open_link("my-bot", "slack:C1&x=1", "a/b") == (
        "swarmai://bots/my-bot?page=work&item=a%2Fb&thread=slack%3AC1%26x%3D1")
    for link in (dm.open_link("inbox", "t", "i"), dm.open_link("inbox", "t"), dm.report_link("inbox")):
        assert "tab=" not in link


@pytest.fixture
def owner(monkeypatch):
    monkeypatch.setattr(dm, "_owner_resolver", lambda: "U-OWNER")
    sent: list = []

    async def deliver(message):
        sent.append(message)
        return "sent to the person"
    monkeypatch.setattr(dm, "_delivery", deliver)
    return sent


def test_wake_message_links_carry_item(tmp_path, monkeypatch, owner):
    ws = make_workspace(tmp_path, monkeypatch)
    with_item = replace(thread("t1"), ref={"item_id": "it_00000000000000a1"})
    without = thread("t2")
    # only to know (no reply waits): its item is not where the app would look for it
    to_know = replace(thread("t4"), ref={"item_id": "it_00000000000000c3"})
    # the Bot replied itself: sent, nothing waits in the Inbox
    auto = replace(thread("t5"), ref={"item_id": "it_00000000000000d4"})
    ctx = executor.WakeContext(
        bot_id=BOT, definition=load_bot(ws, BOT), policy=parse_policy(POLICY), workspace=ws,
        wake_id="w1", today=date(2026, 11, 27),
        threads={"t1": with_item, "t2": without, "t4": to_know, "t5": auto},
        facts={"t1": {"needs_reply": True, "ask_kind": "review"},
               "t2": {"needs_reply": True, "ask_kind": "question"},
               "t4": {"needs_reply": False, "ask_kind": "fyi"}},
        notify=["t1", "t2", "t4"], auto_sent=["t5"],
        digest={"kind": "morning", "day": "2026-11-27",
                "items": [SimpleNamespace(thread="t3", who="Sam", reason="", due="", action="reply",
                                          reply_item="it_00000000000000b2", title="", at=""),
                          SimpleNamespace(thread="t6", who="Ann", reason="", due="", action="look",
                                          reply_item="it_00000000000000e5", title="", at="")]})
    entry = asyncio.run(executor.send_wake_message(ctx))
    assert entry["delivered"] is True
    (message,) = owner
    # a line's link is kept as the message shows it: Slack's escaping (& as &amp;)
    links = [line.link.replace("&amp;", "&") for line in message.lines if line.link]
    assert dm.open_link(BOT, "t3", "it_00000000000000b2") in links, "the digest's reply item"
    assert dm.open_link(BOT, "t1", "it_00000000000000a1") in links, "the thread's Inbox item"
    assert dm.open_link(BOT, "t2") in links, "no item: the thread only"
    # a line about no waiting reply opens the Bot's work page, never an item
    assert dm.open_link(BOT, "t4") in links, "only to know"
    assert dm.open_link(BOT, "t5") in links, "replied automatically: sent already"
    assert dm.open_link(BOT, "t6") in links, "a digest line to look at"
    assert not any(i in " ".join(links) for i in ("it_00000000000000c3", "it_00000000000000d4", "it_00000000000000e5"))
    assert "page=work&item=it_00000000000000a1" in message.text.replace("&amp;", "&")
