"""The Inbox as a Bot input (bot_plugins/inbox/bot_input.py, design 2026-11-27-bots §8, B3).

R1: pending gives one thread per Inbox thread with the Inbox's own facts; draft_reply
stores an ordinary Inbox draft (the overlay's route returns it) with the research notes
as evidence; close_item closes only aware items past due or answered elsewhere; the
reader cannot downgrade an Inbox thread that waits on a reply. R5: a Brain's
intake.aliases add it to a thread's projects as whole words only.
"""
from __future__ import annotations

import asyncio
from datetime import date

from core.bots import ledger, runner
from core.bots.inputs import BotMessage, BotThread, Participant
from core.bots.research import _alias_in, alias_matches
from bot_plugins.inbox import bot_input
from core.messages.drafts import ResearchNote
from tests import bots_fixtures as bf
from tests import inbox_bot_fixtures as ib
from tests import inbox_fakes as fx

TODAY = date(2026, 11, 29)


async def _setup(monkeypatch, fake=None):
    await fx.clear()
    ib.install_slack(monkeypatch, fake or ib.FakeSlack())
    return await ib.add_slack_source()


async def test_pending_returns_threads_with_input_facts(monkeypatch):
    await _setup(monkeypatch)
    reply = await ib.add_item("e1", lane="reply", priority=1)
    await ib.add_item("e2", lane="reply", channel="D0PRIYA01")       # same thread
    await ib.add_item("e3", lane="aware", channel="C0TEAM001", author="U0SAM0003", name="Sam")
    await ib.add_item("e4", lane="reply", channel="D0GONE001", state="replied")   # answered
    adapter = bot_input.InboxAdapter()
    threads, cursor = await adapter.pending("inbox", None)
    by_kind = {t.facts["lane"]: t for t in threads}
    assert len(threads) == 2, "one thread per Inbox thread; an answered one is not pending"
    dm = by_kind["reply"]
    assert dm.input == "inbox" and dm.id == bot_input.thread_id("slack-1", reply["thread_key"])
    assert dm.facts["needs_reply"] is True and dm.facts["who"] == [ib.PRIYA]
    assert dm.facts["items"] == 2 and dm.facts["thread"] == reply["thread_key"]
    assert dm.facts["received"] >= reply["received_at"]
    assert [p.id for p in dm.participants if p.is_owner] == [ib.OWNER]
    assert by_kind["aware"].facts["needs_reply"] is False
    # the cursor moves past what was seen: nothing again until something new is stored
    again, cursor2 = await adapter.pending("inbox", cursor)
    assert again == [] and cursor2 == cursor
    await ib.add_item("e5", lane="reply", channel="D0NEW0001", author="U0LEE0004", name="Lee")
    fresh, _ = await adapter.pending("inbox", cursor)
    assert [t.facts["who"] for t in fresh] == [["U0LEE0004"]]


async def test_draft_reply_stores_normal_inbox_draft_with_evidence(monkeypatch):
    from database import db
    from tests.inbox_fakes import client
    fake = ib.FakeSlack(thread_messages=[ib.message("e1")])
    await _setup(monkeypatch, fake)
    item = await ib.add_item("e1", lane="reply")
    prompts = ib.fake_drafter(monkeypatch)
    adapter = bot_input.InboxAdapter()
    (thread,), _ = await adapter.pending("inbox", None)
    notes = [ResearchNote(text="The Alpha rollout starts 12 Dec.", brain="Alpha", unit="u-roll")]
    assert (await adapter.draft_reply(thread, notes)).startswith("draft prepared")
    assert "The Alpha rollout starts 12 Dec." in prompts[-1], "the notes reach the drafter"
    assert await db.inbox_item_draft_models(item["id"]) == ["bots:inbox"]
    # the overlay's route answers it as the item's draft, with its evidence, and makes none
    async with client() as c:
        r = await c.get(f"/api/inbox/items/{item['id']}/draft")
    assert r.status_code == 200
    body = r.json()
    assert body["text"] == ib.DRAFT_TEXT
    assert body["evidence"] == [{"text": "The Alpha rollout starts 12 Dec.", "brain": "Alpha",
                                 "unit": "u-roll"}]
    assert len(prompts) == 1, "opening the item made no second draft"
    # a second wake on the same item does not draft again
    assert await adapter.draft_reply(thread, notes) == "already prepared"


async def test_close_item_refuses_aware_item_not_due_nor_answered(monkeypatch):
    from database import db
    await _setup(monkeypatch)
    item = await ib.add_item("e1", lane="aware", due="2999-01-01")
    adapter = bot_input.InboxAdapter()
    (thread,), _ = await adapter.pending("inbox", None)
    result = await adapter.close_item(thread)
    assert result.startswith("not done")
    assert (await db.inbox_get_item(item["id"]))["state"] == "open"


async def test_close_item_closes_past_due_aware_item(monkeypatch):
    from database import db
    await _setup(monkeypatch)
    past = await ib.add_item("e1", lane="aware", due="2020-01-01")
    answered = await ib.add_item("e2", lane="aware", answered=True)
    keep = await ib.add_item("e3", lane="aware", due="2999-01-01")
    adapter = bot_input.InboxAdapter()
    (thread,), _ = await adapter.pending("inbox", None)
    assert await adapter.close_item(thread) == "closed 2 item(s)"
    states = {i: (await db.inbox_get_item(i))["state"] for i in (past["id"], answered["id"], keep["id"])}
    assert states == {past["id"]: "done", answered["id"]: "done", keep["id"]: "open"}


def _wake(ws):
    return asyncio.run(runner.wake(ib.BOT, {"kind": "input", "value": "inbox"}, workspace=ws,
                                   today=TODAY))


def test_reader_cannot_downgrade_needs_reply(tmp_path, monkeypatch):
    ws = ib.make_workspace(tmp_path, monkeypatch)
    ib.ready_inbox_bot(ws)
    thread = BotThread(id="t1", input="inbox", title="Launch",
                       messages=(BotMessage(author_id="u-p", text="Thoughts?", at=ib.utc(2026, 11, 29)),),
                       participants=(Participant(id="u-me", is_owner=True), Participant(id="u-p", name="Priya")),
                       facts={"lane": "reply", "needs_reply": True})
    bf.install_adapter(monkeypatch, bf.FakeAdapter(threads=[thread]))
    bf.install_reader(monkeypatch, {"projects": [], "people": [], "ask_kind": "notice", "due": "",
                                    "needs_reply": False, "commitments": []})
    bf.install_recall(monkeypatch, {})
    bf.install_research(monkeypatch, bf.actions_block([]))
    assert _wake(ws) == "done"
    rec = [r for r in ledger.read_ledger(ib.BOT) if r["kind"] == "wake"][-1]
    assert rec["facts"]["t1"]["needs_reply"] is True
    assert rec["facts"]["t1"]["input"] == {"lane": "reply", "needs_reply": True}


def _thread(text: str, title: str = "") -> BotThread:
    return BotThread(id="t1", input="inbox", title=title,
                     messages=(BotMessage(author_id="u-p", text=text, at=ib.utc(2026, 11, 29)),),
                     participants=(Participant(id="u-p", name="Priya Chen"),))


def test_alias_adds_brain_as_whole_word(tmp_path, monkeypatch):
    from core.bots import research
    ws = ib.make_workspace(tmp_path, monkeypatch, aliases={"Alpha": ["ACME Corp", "绿洲"],
                                                           "Beta": ["Priya Chen"]})
    aliases = research.brain_aliases(ws)
    assert aliases == {"Alpha": ["ACME Corp", "绿洲"], "Beta": ["Priya Chen"]}
    assert alias_matches(_thread("The acme corp renewal is due."), aliases) == ["Alpha", "Beta"]
    assert alias_matches(_thread("绿洲项目下周上线"), {"Alpha": ["绿洲"]}) == ["Alpha"]
    # through a wake: the alias Brain is next to the reader's choice, and recorded as such
    ib.ready_inbox_bot(ws)
    bf.install_adapter(monkeypatch, bf.FakeAdapter(threads=[_thread("ACME Corp asks for the SLA.")]))
    bf.install_reader(monkeypatch, {"projects": [], "people": [], "ask_kind": "question", "due": "",
                                    "needs_reply": True, "commitments": []})
    bf.install_recall(monkeypatch, {})
    bf.install_research(monkeypatch, bf.actions_block([]))
    assert _wake(ws) == "done"
    rec = [r for r in ledger.read_ledger(ib.BOT) if r["kind"] == "wake"][-1]
    assert rec["facts"]["t1"]["projects"] == ["Alpha", "Beta"]
    assert rec["facts"]["t1"]["alias_projects"] == ["Alpha", "Beta"]


def test_alias_inside_longer_word_does_not_match():
    assert not _alias_in("ACME", "the ACMEX deal")
    assert not _alias_in("ACME", "subACME")
    assert _alias_in("ACME", "(ACME) and more")
    assert alias_matches(_thread("Our acmes are fine"), {"Alpha": ["ACME"]}) == []


def test_redraft_keeps_the_persons_aliases(tmp_path):
    """intake.aliases is the person's list: a redraft of project-agent.yaml keeps it, and
    the definition says when it is not a list of names."""
    from core.project_agent import validate
    from core.project_agent_draft import _merge
    mode = {"id": "default", "when": "any change"}
    doc = {"schema": 2, "modes": [dict(mode)], "default_mode": "default"}
    old = {"schema": 2, "intake": {"aliases": ["ACME Corp"]}, "modes": [dict(mode)],
           "default_mode": "default"}
    _merge(doc, old, {}, tmp_path)
    assert doc["intake"]["aliases"] == ["ACME Corp"]
    assert "intake.aliases is a list of names" in validate({**old, "intake": {"aliases": "ACME"}})
    assert "intake.aliases is a list of names" not in validate(old)


async def test_retriaged_item_is_seen_again(monkeypatch):
    """Review: an item a later triage raises to REPLY comes back to the Bot."""
    from core.messages import store
    from database import db
    await _setup(monkeypatch)
    item = await ib.add_item("e1", lane="aware")
    adapter = bot_input.InboxAdapter()
    (first,), cursor = await adapter.pending("inbox", None)
    assert first.facts["needs_reply"] is False
    assert (await adapter.pending("inbox", cursor))[0] == []
    await db.inbox_update_item(item["id"], store.ts(store.now()), lane="reply",
                               triaged_at=store.ts(store.now()))
    (again,), _ = await adapter.pending("inbox", cursor)
    assert again.id == first.id and again.facts["needs_reply"] is True


async def test_outside_authors_are_external(monkeypatch):
    """Review: a Slack Connect author, a shared channel, and mail with nothing to compare
    with are outside the organisation."""
    from core.messages import store
    from core.messages.models import Lane
    from core.messages.sources.base import SourceConfig
    from core.messages.sources.slack import SlackMcpSource
    from database import db
    src = SlackMcpSource(SourceConfig(id="slack-1", kind="slack", backend="mcp:slack-mcp"))

    async def call(tool, args, *, write=False):
        assert tool == "search" and not write
        return {"messages": [{"user": "U0OWNER01", "team": "E0COMPANY", "user_team": "T0MINE", "ts": "1764300000.000100"}]}
    src._call = call
    await src.whoami()
    assert src._team_id == "T0MINE", "the person's own workspace, from their own message"
    # a Slack Connect author: Slack names their own workspace on the message
    raw = {"ts": "1764400000.000100", "channel": "D0EXT0001", "user": "U0EXT0009", "text": "hi",
           "team": "T0OTHER", "user_team": "T0OTHER", "source_team": "T0OTHER"}
    assert src._to_message(raw, "D0EXT0001", is_dm=True).extra["external"] is True
    for same in ({**raw, "team": "T0MINE", "user_team": "T0MINE", "source_team": "T0MINE"},
                 {k: v for k, v in raw.items() if k not in ("team", "user_team", "source_team")}):
        assert src._to_message(same, "D0EXT0001", is_dm=True).extra["external"] is False
    shared = {**raw, "channel": {"id": "C0SHARED1", "is_ext_shared": True}, "team": "T0MINE",
              "user_team": "T0MINE", "source_team": "T0MINE"}
    assert src._to_message(shared, None).extra["external"] is True
    # the person's own workspace unknown (their message named none): the message itself
    # still tells, when it names both workspaces and they differ
    blind = SlackMcpSource(SourceConfig(id="slack-2", kind="slack", backend="mcp:slack-mcp"))
    assert blind._team_id == ""
    connect = {**raw, "team": "T0MINE", "user_team": "T0OTHER"}
    del connect["source_team"]
    assert blind._to_message(connect, "D0EXT0001", is_dm=True).extra["external"] is True
    assert blind._to_message({**connect, "user_team": "T0MINE"}, "D0EXT0001", is_dm=True).extra["external"] is False
    await _setup(monkeypatch)
    msg = src._to_message(raw, "D0EXT0001", is_dm=True)
    await db.inbox_insert_items([store.message_to_item_row("slack-1", msg, Lane.REPLY, None)])
    (thread,), _ = await bot_input.InboxAdapter().pending("inbox", None)
    assert thread.external is True
    # another workspace that nothing says is the company's: research treats it as outside
    from dataclasses import replace
    unsure = replace(msg, external_id="D0EXT0002:1", author_id="U0EXT0010", extra={**msg.extra, "external": False, "maybe_external": True},
                     thread=type(msg.thread)("slack", {"channel": "D0EXT0002"}))
    await db.inbox_insert_items([store.message_to_item_row("slack-1", unsure, Lane.REPLY, None)])
    threads, _ = await bot_input.InboxAdapter().pending("inbox", None)
    assert [t.external for t in threads] == [True, True]
    assert bot_input._external("a@other.example", set()) is True, "no address of the person's to compare"
    assert bot_input._external("a@mine.example", {"mine.example"}) is False
    assert bot_input._external("U0COLLEAG", set()) is False


async def test_web_slack_knows_the_persons_workspace():
    from core.messages.sources.base import SourceConfig
    from core.messages.sources.slack import SlackWebSource
    src = SlackWebSource(SourceConfig(id="slack-1", kind="slack", backend="slack-web"),
                         token_reader=lambda: "xoxp-test")

    async def api(method, params, *, write=False):
        assert method == "auth.test"
        return {"ok": True, "user_id": "U0OWNER01", "user": "owner", "team_id": "T0MINE"}
    src._api = api
    await src.whoami()
    assert src._team_id == "T0MINE"
    assert src._from_outside({"user_team": "T0OTHER"}) is True
    assert src._from_outside({"team": "T0MINE"}) is False
