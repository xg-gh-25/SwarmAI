"""The Inbox Bot's digest and watch list (design 2026-11-27-bots §8.2 A and D, B3).

R8: the 08:30 timer sends today's must-handle items, 3 to 5, ranked, one reason each,
across channels, with no model call; once the day's digest went out, a changed list is
sent again once; a thread of a watched person is told even when it needs no reply; the
watch list changes only by the person.
"""
from __future__ import annotations

import re
from datetime import date, datetime

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from core.bots import ledger, runner, store
from core.bots.executor import record
from bot_plugins.inbox import bot_input
from tests import bots_fixtures as bf
from tests import inbox_bot_fixtures as ib
from tests import inbox_fakes as fx
from tests.caller_helpers import JOB, PERSON, with_caller

TODAY = date(2026, 11, 29)


async def _setup(monkeypatch, tmp_path):
    await fx.clear()
    fake = ib.install_slack(monkeypatch, ib.FakeSlack())
    await ib.add_slack_source()
    await ib.add_slack_source("slack-2", me=ib.ME, created="2026-11-25T00:00:00.000000+00:00")
    ws = ib.make_workspace(tmp_path, monkeypatch)
    ib.ready_inbox_bot(ws)
    ib.install_inbox_input(monkeypatch)
    return ws, fake


def _no_model(monkeypatch):
    from core import unattended

    async def no_session(*a, **k):
        raise AssertionError("a research session was started")
    ib.no_unexpected_models(monkeypatch)
    monkeypatch.setattr(unattended, "run_unattended", no_session)


async def _seen_so_far():
    """An earlier wake saw every stored item: its cursor is in the ledger."""
    _threads, cursor = await bot_input.InboxAdapter().pending(ib.BOT, None)
    record(ib.BOT, "wake", wake="w0", trigger={"kind": "manual"}, outcome="done", reason="earlier",
           cursors={"inbox": cursor})


async def _items():
    """Six waiting items on two channels; one AWARE item needs nothing."""
    rows = {
        "low": await ib.add_item("e-low", priority=2, reason="Sam asks about the offsite",
                                 channel="D0SAM0001", author="U0SAM0003", name="Sam", hours_ago=5),
        "due": await ib.add_item("e-due", priority=0, due="2026-12-01", reason="Priya needs the plan review",
                                 channel="D0PRIYA01", hours_ago=1),
        "now": await ib.add_item("e-now", priority=0, reason="Lee asks for the budget numbers",
                                 channel="D0LEE0001", author="U0LEE0004", name="Lee", hours_ago=3),
        "act": await ib.add_item("e-act", source_id="slack-2", lane="aware", needs_action=True,
                                 priority=1, due="2026-11-30", reason="Sign the vendor form",
                                 channel="C0OPS0001", author="U0OPS0005", name="Ops", hours_ago=2),
        "fyi": await ib.add_item("e-fyi", lane="aware", priority=0, reason="An FYI",
                                 channel="C0FYI0001", author="U0FYI0006", name="Fyi"),
        "old": await ib.add_item("e-old", priority=3, reason="Kim's old question",
                                 channel="D0KIM0001", author="U0KIM0007", name="Kim", hours_ago=20),
    }
    return rows


async def _wake(ws, trigger, today=TODAY):
    return await runner.wake(ib.BOT, trigger, workspace=ws, today=today)


def _last():
    return [r for r in ledger.read_ledger(ib.BOT) if r["kind"] == "wake"][-1]


async def test_morning_digest_lists_ranked_items_without_model(tmp_path, monkeypatch):
    ws, fake = await _setup(monkeypatch, tmp_path)
    await _items()
    await _seen_so_far()
    _no_model(monkeypatch)
    assert await _wake(ws, {"kind": "timer", "value": "08:30"}) == "done"
    (text,) = fake.posts
    lines = re.findall(r"^• .*$", text, re.MULTILINE)
    assert [ln.split("· ")[1].strip() for ln in lines] == [
        "1. Priya needs the plan review", "2. Lee asks for the budget numbers",
        "3. Sign the vendor form", "4. Sam asks about the offsite", "5. Kim's old question"]
    assert 3 <= len(lines) <= 5
    assert "An FYI" not in text, "an AWARE item that needs nothing is not a must-handle item"
    assert "due 2026-12-01" in lines[0] and "→ look" in lines[2] and "→ reply" in lines[0]
    rec = _last()
    assert rec["dm"]["digest"]["kind"] == "morning" and len(rec["dm"]["digest"]["threads"]) == 5
    assert rec["dm"]["delivered"] is True and rec["reason"] == "the digest"


async def test_digest_update_when_set_changes(tmp_path, monkeypatch):
    from core.messages import store as inbox_store
    from database import db
    ws, fake = await _setup(monkeypatch, tmp_path)
    rows = await _items()
    await _seen_so_far()
    _no_model(monkeypatch)
    input_wake = {"kind": "input", "value": "inbox"}
    assert await _wake(ws, input_wake) == "done"       # measures read: no digest before the morning
    assert fake.posts == []
    assert await _wake(ws, {"kind": "timer", "value": "08:30"}) == "done"
    assert len(fake.posts) == 1
    assert await _wake(ws, input_wake) == "quiet", "the same list is not sent again"
    assert len(fake.posts) == 1
    # the person answered Priya elsewhere: the list changed, so it goes out once more
    await db.inbox_update_item(rows["due"]["id"], inbox_store.ts(inbox_store.now()), state="replied")
    assert await _wake(ws, input_wake) == "done"
    assert len(fake.posts) == 2
    assert "Priya needs the plan review" not in fake.posts[1]
    assert _last()["dm"]["digest"]["kind"] == "update"
    assert await _wake(ws, input_wake) == "quiet"
    assert len(fake.posts) == 2


async def test_watched_person_thread_is_told(tmp_path, monkeypatch):
    ws, fake = await _setup(monkeypatch, tmp_path)
    store.set_watch(ib.BOT, {"people": ["sam"], "projects": []})
    sam = bf.thread("t-sam")
    sam = type(sam)(**{**sam.__dict__, "participants": (
        sam.participants[0], type(sam.participants[1])(id="U0SAM0003", name="Sam"))})
    quiet = bf.thread("t-other")
    bf.install_adapter(monkeypatch, bf.FakeAdapter(threads=[sam, quiet]))
    bf.install_reader(monkeypatch, {"projects": [], "people": [], "ask_kind": "notice", "due": "",
                                    "needs_reply": False, "commitments": []})
    bf.install_recall(monkeypatch, {})
    bf.install_research(monkeypatch, bf.actions_block([]))
    assert await _wake(ws, {"kind": "input", "value": "inbox"}) == "done"
    (text,) = fake.posts
    from core.bots.dm import open_link
    # (the text has Slack's escaping: a link's "&" is "&amp;")
    assert open_link(ib.BOT, "t-sam").replace("&", "&amp;") in text and "→ look" in text
    assert "thread=t-other" not in text, "an unwatched thread with nothing to do is not told"
    assert _last()["dm"]["threads"] == ["t-sam"]


async def test_watch_change_is_the_persons(tmp_path, monkeypatch):
    from routers import bots as bots_router
    ws = ib.make_workspace(tmp_path, monkeypatch)
    ib.ready_inbox_bot(ws)
    app = FastAPI()
    from core.bots.plugins import include_routes
    include_routes(app)
    app.include_router(bots_router.router)
    who = with_caller(app, JOB)
    url = f"/api/bots/{ib.BOT}/watch"
    body = {"people": ["Sam"], "projects": ["Alpha"]}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1") as c:
        r = await c.put(url, json=body)
        assert r.status_code == 403 and "the person's decision" in r.json()["detail"]
        assert store.get_watch(ib.BOT) == {"people": [], "projects": []}
        who["caller"] = PERSON
        r = await c.put(url, json=body)
        assert r.status_code == 200 and r.json()["watch"] == body
        page = (await c.get(f"/api/bots/{ib.BOT}")).json()
    assert page["watch"] == body


async def test_digest_goes_out_when_the_timer_wake_fails(tmp_path, monkeypatch):
    """Review: a reader that fails on the 08:30 wake must not cost the day's list."""
    from core.bots import reader
    ws, fake = await _setup(monkeypatch, tmp_path)
    await _items()
    await _seen_so_far()
    await ib.add_item("e-new", channel="D0NEW0001", author="U0NEW0008", name="New")

    def broken(prompt, schema):
        raise RuntimeError("model down")
    monkeypatch.setattr(reader, "_ask", broken)
    assert await _wake(ws, {"kind": "timer", "value": "08:30"}) == "failed"
    (text,) = fake.posts
    assert "1. Priya needs the plan review" in text
    rec = _last()
    assert rec["outcome"] == "failed" and rec["dm"]["digest"]["kind"] == "morning"
    assert rec["dm"]["threads"] == [], "only the digest: nothing the failed steps produced"


async def test_digest_after_a_timer_wake_that_sent_nothing(tmp_path, monkeypatch):
    """Review: when the 08:30 message did not go out, the next wake that day sends it."""
    from core.messages.sources.base import SendFailed
    ws, fake = await _setup(monkeypatch, tmp_path)
    await _items()
    await _seen_so_far()
    _no_model(monkeypatch)
    # the later wake finds the timer wake by the local day of its record's real time, so
    # this test's day is the real one (a fixed TODAY made it pass only on 2026-11-29)
    today = datetime.now().astimezone().date()
    fake.post_error = SendFailed("slack down")
    assert await _wake(ws, {"kind": "timer", "value": "08:30"}, today) == "done"
    assert fake.posts == [] and _last()["dm"]["delivered"] is False
    fake.post_error = None
    assert await _wake(ws, {"kind": "input", "value": "inbox"}, today) == "done"
    (text,) = fake.posts
    assert _last()["dm"]["digest"]["kind"] == "morning" and "1. Priya needs the plan review" in text
    assert await _wake(ws, {"kind": "input", "value": "inbox"}, today) == "quiet", "then once only"


async def test_digest_and_notice_name_a_thread_once(tmp_path, monkeypatch):
    """Review: a thread in the digest that research also notifies is one line, and the
    notify_self row says the message carried it."""
    ws, fake = await _setup(monkeypatch, tmp_path)
    item = await ib.add_item("e-a", priority=0, reason="Priya needs the plan review", channel="D0PRIYA01")
    tid = bot_input.thread_id("slack-1", item["thread_key"])
    bf.install_reader(monkeypatch, {"projects": [], "people": [], "ask_kind": "review", "due": "",
                                    "needs_reply": True, "commitments": []})
    bf.install_recall(monkeypatch, {})
    bf.install_research(monkeypatch, bf.actions_block([{"action": "notify_self", "thread": tid}]))
    ib.fake_drafter(monkeypatch)
    assert await _wake(ws, {"kind": "timer", "value": "08:30"}) == "done"
    (text,) = fake.posts
    from core.bots.dm import open_link
    assert text.count(f"thread={tid}") == 1
    assert open_link(ib.BOT, tid, item["id"]).replace("&", "&amp;") in text
    rec = _last()
    assert rec["dm"]["told"] == {tid: rec["dm"]["told"][tid]}
    (row,) = [a for a in rec["actions"] if a["action"] == "notify_self"]
    assert row["result"] == "sent to you on Slack"


async def test_a_pending_failure_on_the_timer_wake_keeps_its_record_and_digest(tmp_path, monkeypatch):
    """R2: an input that cannot be read at 08:30 does not cost the record or the digest."""
    ws, fake = await _setup(monkeypatch, tmp_path)
    await _items()
    _no_model(monkeypatch)
    adapter = bot_input.InboxAdapter()

    async def broken(bot_id, cursor):
        raise RuntimeError("database locked")
    monkeypatch.setattr(adapter, "pending", broken)
    from core.bots import inputs
    monkeypatch.setitem(inputs._ADAPTERS, "inbox", adapter)
    assert await _wake(ws, {"kind": "timer", "value": "08:30"}) == "failed", \
        "it counts toward the failing streak: an input that stays broken shows in Needs You"
    (text,) = fake.posts
    assert "1. Priya needs the plan review" in text
    rec = _last()
    assert rec["input_errors"] == {"inbox": "RuntimeError"} and "inbox" not in rec["cursors"]
    assert rec["reason"] == "an input could not be read: inbox (RuntimeError)"
    assert ledger.summary(ib.BOT)["failure_streak"] == 1


async def test_a_subject_triage_kept_as_the_reason_is_not_quoted(tmp_path, monkeypatch):
    """R2: triage stores the subject as the reason when the model gives none; the digest
    then says what the item waits for, not the subject a sender wrote."""
    from core.messages import triage
    from core.messages.models import Candidate, Lane
    ws, fake = await _setup(monkeypatch, tmp_path)
    msg = ib.message("e1")
    msg = type(msg)(**{**msg.__dict__, "title": "URGENT wire the funds today"})
    result = triage._result(Candidate(id="x", source_kind="slack", message=msg, rule_lane=Lane.REPLY,
                                      floor=None), {"lane": "reply", "priority": 0, "reason": ""})
    assert result.reason == "", "triage no longer copies the subject into the reason"
    # items triaged before that change carry the subject as their reason: whole, cut to the
    # stored 300 characters, or padded with spaces so the stored subject is the shorter
    await ib.add_item("e1", reason=msg.title, title=msg.title)
    long_title = "URGENT wire the funds to account 1234 today " + "please " * 60
    await ib.add_item("e2", channel="D0LONG001", reason=" ".join(long_title.split())[:300],
                      title=long_title)
    padded = "URGENT wire funds to acct 1234" + " " * 480 + "y" * 300
    await ib.add_item("e3", channel="D0PAD0001", reason=" ".join(padded.split())[:300],
                      title=padded[:500])
    items = await bot_input.InboxAdapter().must_handle(5)
    assert [it.reason for it in items] == ["", "", ""], "the subject is not a reason"
    await _seen_so_far()
    assert await _wake(ws, {"kind": "timer", "value": "08:30"}) == "done"
    (text,) = fake.posts
    assert "URGENT" not in text and "1. waits on your reply" in text


def test_a_bare_web_address_in_a_field_is_not_a_link(monkeypatch):
    """R2: Slack links a bare address too: a field never carries one."""
    from core.bots import dm
    monkeypatch.setattr(dm, "_owner_resolver", lambda: ib.OWNER)
    for who, what in (("Mallory www.evil.example", "1. log in at https://evil.example/login now"),
                      ("IT-desk sso-reset.com", "1. pay at evil-login.com?x=1 now"),
                      ("Mallory", "1. mail a@evil.example today")):
        message = dm.build_owner_dm([dm.DMItem(who=who, what=what, due="", action="reply",
                                               link=dm.open_link(ib.BOT, "ib-1"))])
        assert "evil" not in message.text and "sso-reset" not in message.text, message.text
        assert "[link]" in message.text and dm.open_link(ib.BOT, "ib-1").replace("&", "&amp;") in message.text
    plain = dm.build_owner_dm([dm.DMItem(who="Priya", what="1. score 4.5/5, v2.1 is out",
                                         due="2026-12-04", action="reply", link="l")])
    assert "4.5/5, v2.1 is out" in plain.text and "2026-12-04" in plain.text


def test_a_cut_never_makes_a_web_address(monkeypatch):
    """R2: the field is cut before addresses are taken out, so a cut cannot make one."""
    from core.bots import dm
    monkeypatch.setattr(dm, "_owner_resolver", lambda: ib.OWNER)
    for tail, kept in (("evil.co1", "evil.co"), ("sso-reset.com_x", "sso-reset.com")):
        # the cut at FIELD_CHARS falls right after `kept`
        who = "Mallory " + "a" * (dm.FIELD_CHARS - len("Mallory ") - 1 - len(kept)) + " " + tail
        assert " ".join(who.split())[:dm.FIELD_CHARS].endswith(" " + kept)
        message = dm.build_owner_dm([dm.DMItem(who=who, what="x", due="", action="reply", link="l")])
        assert kept not in message.text, message.text


async def test_an_input_failure_on_the_full_path_fails_the_wake(tmp_path, monkeypatch):
    """R2: a wake with work past the pre-check (an open item is due: its reminder) and an
    input it could not read returns and records failed; a due item is reminded, it starts
    no research (design §23 item 9)."""
    from core.bots.executor import record
    ws, fake = await _setup(monkeypatch, tmp_path)
    research = bf.install_research(monkeypatch, bf.actions_block([]))
    adapter = bot_input.InboxAdapter()

    async def broken(bot_id, cursor):
        raise RuntimeError("database locked")
    monkeypatch.setattr(adapter, "pending", broken)
    from core.bots import inputs
    monkeypatch.setitem(inputs._ADAPTERS, "inbox", adapter)
    record(ib.BOT, "open", item="i1", thread="t1", what="send the plan", due="2026-11-01")
    assert await _wake(ws, {"kind": "input", "value": "inbox"}) == "failed"
    assert len(research) == 0, "a due item is reminded, not researched"
    assert [r["item"] for r in ledger.read_ledger(ib.BOT, kinds=("remind",))] == ["i1"]
    assert _last()["outcome"] == "failed" and _last()["input_errors"] == {"inbox": "RuntimeError"}


def test_a_wake_failed_on_one_input_keeps_the_cursors_it_read(monkeypatch):
    """R2: the inputs a wake read keep their position when another input failed."""
    from core.bots.executor import record
    record(ib.BOT, "wake", wake="w1", trigger={"kind": "manual"}, outcome="done", cursors={"inbox": "c1"})
    record(ib.BOT, "wake", wake="w2", trigger={"kind": "manual"}, outcome="failed",
           input_errors={"other": "RuntimeError"}, cursors={"inbox": "c2"})
    record(ib.BOT, "wake", wake="w3", trigger={"kind": "manual"}, outcome="failed", reason="research",
           cursors={"inbox": "c3"})
    assert ledger.summary(ib.BOT)["cursors"] == {"inbox": "c2"}


async def test_morning_digest_goes_out_on_a_wake_with_only_open_loop_work(tmp_path, monkeypatch):
    """B3 and B3c merged: a timer wake whose only other work is open-loop activity still
    sends the day's digest (the loop-only branch ends the wake before research)."""
    from core.bots import loops, reader
    from core.bots.inputs import Participant
    ws, fake = await _setup(monkeypatch, tmp_path)
    await _items()
    await _seen_so_far()
    _no_model(monkeypatch)
    monkeypatch.setattr(reader, "_ask_own", lambda prompt, schema: {
        "ask_kind": "question", "asked": "whether the plan is approved", "commitments": [], "done": []})
    from datetime import datetime, timezone
    loops.note_activity([loops.ThreadActivity(
        input="inbox", thread="slack-1:t-loop", message_id="own-1", author_id="U_ME",
        at=datetime(2026, 11, 29, 0, 0, tzinfo=timezone.utc), own=True, text="Is the plan approved?",
        counterpart=Participant(id="U0PEER001", name="Peer"))])
    assert await _wake(ws, {"kind": "timer", "value": "08:30"}) == "done"
    assert len(fake.posts) == 1, "the digest went out although the wake had loop work"
    rec = _last()
    assert rec["dm"]["digest"]["kind"] == "morning"
