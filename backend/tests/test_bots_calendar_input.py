"""The calendar as a Bot input (bot_plugins/inbox/calendar_input.py, design 2026-11-27-bots §19).

R2-R5: ``pending`` gives today's and tomorrow's new or changed events as fact threads; the
morning digest lists, ranked across inputs, a meeting within 2 hours whose attendee waits
on a reply and today's unanswered invitation, each as time and title only, and not an
accepted meeting nobody waits on; no event text reaches the reader or research; the Inbox
Bot template lists calendar only with an Outlook mail source; an existing Bot gets it only
from the Bot page (the person), and an input the person never accepted is not read; the
input is registered in the backend. Live Outlook is not reachable here: the connector is
a fake.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Optional

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from core.bots import inputs, ledger, record_hashes, runner, store
from core.bots.definition import load_bot
from core.bots.executor import record
from bot_plugins.inbox.template import INBOX_BOT, seed_inbox_bot
from core.bots.templates import template_dirs
from bot_plugins.inbox import bot_input
from core.messages import store as inbox_store
from bot_plugins.inbox.calendar_input import CalendarAdapter, event_thread_id
from core.messages.models import Identity
from bot_plugins.inbox.outlook_calendar import CalendarEvent
from core.messages.sources.common import SourceUnavailable
from tests import bots_fixtures as bf
from tests import inbox_bot_fixtures as ib
from tests import inbox_fakes as fx
from tests.caller_helpers import AGENT, PERSON, with_caller

TODAY = date(2026, 11, 29)
NOW = datetime(2026, 11, 29, 8, 30).astimezone()
OWNER_MAIL = "owner@corp.example"
LEE = "lee@corp.example"


def _at(hour: int, minute: int = 0, day: int = 29) -> datetime:
    return datetime(2026, 11, day, hour, minute).astimezone()


MEETING = CalendarEvent(id="ev-meet", start=_at(10), end=_at(10, 30), title="Budget sync",
                        organiser="pat@corp.example", attendees=(OWNER_MAIL, LEE),
                        response="accepted", location="online")
INVITE = CalendarEvent(id="ev-invite", start=_at(15), end=_at(16), title="Roadmap review",
                       organiser="kim@corp.example", attendees=(OWNER_MAIL,), response="none",
                       location="room")
LUNCH = CalendarEvent(id="ev-lunch", start=_at(9, 30), end=_at(10, 30), title="Team lunch",
                      organiser="sam@corp.example", attendees=(OWNER_MAIL, "sam@corp.example"),
                      response="accepted", location="room")
TITLES = ("Budget sync", "Roadmap review", "Team lunch")


@dataclass
class FakeCalendar:
    """The connector of the person's Outlook mail source, in memory."""
    events_list: list = field(default_factory=lambda: [MEETING, INVITE, LUNCH])
    owner: frozenset = frozenset({OWNER_MAIL})
    source_id: str = "mail-1"
    calls: list = field(default_factory=list)
    error: Optional[BaseException] = None

    async def events(self, first, last):
        self.calls.append((first, last))
        if self.error is not None:
            raise self.error
        return list(self.events_list)

    async def close(self):
        return None


def install_calendar(monkeypatch, fake: FakeCalendar) -> CalendarAdapter:
    async def opener():
        return fake
    adapter = CalendarAdapter(open_calendar=opener, clock=lambda: NOW)
    monkeypatch.setitem(inputs._ADAPTERS, "calendar", adapter)
    return adapter


async def add_outlook_source(source_id: str = "mail-1") -> None:
    from database import db
    me = Identity(ids=frozenset({OWNER_MAIL}), display="Owner")
    stamp = "2026-11-20T00:00:00.000000+00:00"
    await db.inbox_put_source({
        "id": source_id, "kind": "mail", "backend": "mcp:aws-outlook-mcp", "category": "conversation",
        "config": "{}", "enabled": 1, "interval_s": 300, "cursor": None,
        "me": inbox_store.identity_to_json(me), "can_send": 0, "health": "ok", "fix": "",
        "last_pull_at": None, "last_attempt_at": None, "last_error": "", "created_at": stamp,
        "updated_at": stamp})


async def _setup(monkeypatch, tmp_path, *, outlook: bool = True):
    await fx.clear()
    fake = ib.install_slack(monkeypatch, ib.FakeSlack())
    await ib.add_slack_source()
    if outlook:
        await add_outlook_source()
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
    from core.bots import reader

    def no_reader(prompt, schema):
        raise AssertionError("the reader was called")
    monkeypatch.setattr(reader, "_ask", no_reader)


async def _seen_so_far():
    """An earlier wake saw every stored Inbox item: its cursor is in the ledger."""
    _threads, cursor = await bot_input.InboxAdapter().pending(ib.BOT, None)
    record(ib.BOT, "wake", wake="w0", trigger={"kind": "manual"}, outcome="done", reason="earlier",
           cursors={"inbox": cursor})


async def _wake(ws, trigger):
    return await runner.wake(ib.BOT, trigger, workspace=ws, today=TODAY, now=NOW)


def _last():
    return [r for r in ledger.read_ledger(ib.BOT) if r["kind"] == "wake"][-1]


def _lines(text: str) -> list[str]:
    return re.findall(r"^• (.*)$", text, re.MULTILINE)


async def test_pending_gives_new_or_changed_events_without_model(monkeypatch):
    from bot_plugins.inbox import calendar_input
    monkeypatch.setattr(calendar_input, "CACHE_S", 0.0)
    ib.no_unexpected_models(monkeypatch)
    fake = FakeCalendar(events_list=[MEETING, INVITE, LUNCH, replace(LUNCH, id="ev-x", cancelled=True),
                                     replace(INVITE, id="ev-later", start=_at(9, day=1).replace(month=12))])
    adapter = CalendarAdapter(open_calendar=_opener(fake), clock=lambda: NOW)
    assert adapter.STRUCTURED is True and inputs.is_structured(adapter)
    threads, cursor = await adapter.pending("inbox", None)
    assert [t.title for t in threads] == ["Team lunch", "Budget sync", "Roadmap review"], \
        "today's and tomorrow's events, by start; a cancelled one and a later one left out"
    assert fake.calls == [(TODAY, TODAY + timedelta(days=1))]
    meet = threads[1]
    assert meet.id == event_thread_id("ev-meet") and meet.input == "calendar" and meet.messages == ()
    assert set(meet.facts) == {"start", "end", "organiser", "attendees", "response", "accepted",
                               "location", "thread", "source"}
    assert meet.facts["accepted"] is True and meet.facts["location"] == "online"
    assert not any(title in repr(t.facts) for t in threads for title in TITLES), "no title in the facts"
    assert set(cursor) == {t.id for t in threads}
    again, cursor2 = await adapter.pending("inbox", cursor)
    assert again == [] and cursor2 == cursor
    fake.events_list = [MEETING, replace(INVITE, response="accepted"), LUNCH]
    changed, _ = await adapter.pending("inbox", cursor)
    assert [t.title for t in changed] == ["Roadmap review"]


async def test_unreadable_outlook_keeps_the_cursor(monkeypatch):
    from bot_plugins.inbox import calendar_input
    monkeypatch.setattr(calendar_input, "CACHE_S", 0.0)
    fake = FakeCalendar()
    adapter = CalendarAdapter(open_calendar=_opener(fake), clock=lambda: NOW)
    threads, cursor = await adapter.pending("inbox", None)
    assert len(threads) == 3
    fake.error = SourceUnavailable("calendar_view: busy")
    assert await adapter.pending("inbox", cursor) == ([], cursor)
    assert await adapter.must_handle(5) == []
    fake.error = None
    assert (await adapter.pending("inbox", cursor))[0] == [], "nothing changed: nothing is new again"


def _opener(fake):
    async def opener():
        return fake
    return opener


async def test_morning_digest_ranks_invitation_and_waiting_meeting(tmp_path, monkeypatch):
    ws, slack = await _setup(monkeypatch, tmp_path)
    assert load_bot(ws, INBOX_BOT).inputs == ["inbox", "calendar"]
    # Lee, an attendee of the 10:00 meeting, waits on the person's reply in the Inbox
    await ib.add_item("e-lee", priority=1, reason="Lee asks for the budget numbers",
                      channel="D0LEE0001", author=LEE, name="Lee", hours_ago=3)
    await _seen_so_far()
    cal = FakeCalendar()
    install_calendar(monkeypatch, cal)
    _no_model(monkeypatch)
    assert await _wake(ws, {"kind": "timer", "value": "08:30"}) == "done"
    (text,) = slack.posts
    lines = _lines(text)
    assert lines[0] == "1. 10:00 Budget sync", "the waiting meeting first: time and title only"
    assert lines[1] == "2. 15:00 Roadmap review", "today's unanswered invitation next"
    assert lines[2].startswith("Lee · 3. Lee asks for the budget numbers")
    assert len(lines) == 3 and "Team lunch" not in text
    rec = _last()
    assert rec["dm"]["digest"]["threads"][:2] == [event_thread_id("ev-meet"), event_thread_id("ev-invite")]
    assert len(cal.calls) == 1, "one read of Outlook for the wake's pending and digest"


async def test_accepted_meeting_without_waiting_thread_is_not_in_digest(tmp_path, monkeypatch):
    await _setup(monkeypatch, tmp_path)
    adapter = install_calendar(monkeypatch, FakeCalendar(events_list=[
        LUNCH,                                                  # accepted, nobody waits
        replace(LUNCH, id="ev-own", organiser=OWNER_MAIL, response="organiser"),
        replace(INVITE, id="ev-unsaid", response=""),           # the server did not say
        replace(MEETING, id="ev-past", start=_at(8), end=_at(9)),  # already started
        replace(MEETING, id="ev-declined", response="declined"),  # Lee waits, but the person declined
    ]))
    await ib.add_item("e-lee", priority=1, reason="Lee asks", author=LEE, name="Lee")
    assert await adapter.must_handle(5) == []
    # the same meeting with Lee on it: now it needs the person
    adapter2 = install_calendar(monkeypatch, FakeCalendar(events_list=[replace(LUNCH, attendees=(LEE,))]))
    (item,) = await adapter2.must_handle(5)
    assert (item.at, item.title, item.who, item.reason, item.action) == ("09:30", "Team lunch", "", "", "")
    assert item.rank[:3] == (0, 0, "2026-11-29T09:30")
    # a meeting from a mail conversation whose Inbox item waits on the person's reply
    from core.messages.models import Lane, Message, ThreadRef
    from database import db
    ref = ThreadRef("mail", {"conversation_id": "conv-9", "message_id": "<m1@corp.example>"})
    msg = Message(external_id="<m1@corp.example>", thread=ref, author_id="ana@other.example",
                  author_name="Ana", received_at=inbox_store.now() - timedelta(hours=1),
                  text="Before the call: can you confirm?", title="Planning", is_direct=True)
    row = inbox_store.message_to_item_row("mail-1", msg, Lane("reply"), None)
    await db.inbox_insert_items([row])
    by_thread = install_calendar(monkeypatch, FakeCalendar(events_list=[
        replace(LUNCH, id="ev-conv", conversation="conv-9"),
        replace(LUNCH, id="ev-other-conv", conversation="conv-10", start=_at(9, 45))]))
    assert [i.thread for i in await by_thread.must_handle(5)] == [event_thread_id("ev-conv")]
    # tomorrow's unanswered invitation ranks after today's
    adapter3 = install_calendar(monkeypatch, FakeCalendar(events_list=[
        replace(INVITE, id="ev-tom", start=_at(9, day=30)), INVITE]))
    assert [(i.at, i.rank[0]) for i in await adapter3.must_handle(5)] == [("15:00", 1), ("11-30 09:00", 2)]


async def test_event_text_never_reaches_reader_or_research(tmp_path, monkeypatch):
    ws, _slack = await _setup(monkeypatch, tmp_path)
    await ib.add_item("e-lee", priority=1, reason="Lee asks for the budget numbers",
                      channel="D0LEE0001", author=LEE, name="Lee")
    install_calendar(monkeypatch, FakeCalendar())
    ib.no_unexpected_models(monkeypatch)
    prompts = bf.install_reader(monkeypatch, {"projects": [], "people": [], "ask_kind": "question",
                                              "due": "", "needs_reply": True, "commitments": []})
    bf.install_recall(monkeypatch, {})
    calls = bf.install_research(monkeypatch, bf.actions_block([]))
    assert await _wake(ws, {"kind": "input", "value": "inbox"}) == "done"
    assert len(prompts) == 1 and len(calls) == 1, "the Inbox thread is read and researched"
    seen = "\n".join(prompts) + "\n".join(f"{c.message}\n{c.kwargs!r}" for c in calls)
    event_ids = [event_thread_id(e) for e in ("ev-meet", "ev-invite", "ev-lunch")]
    for secret in (*TITLES, *event_ids, "kim@corp.example", "pat@corp.example"):
        assert secret not in seen, f"{secret} reached the reader or research"
    rec = _last()
    assert {e["thread"] for e in rec["events"]} == set(event_ids)
    assert all(t["input"] == "inbox" for t in rec["threads"])
    assert not set(rec["facts"]) & set(event_ids)
    assert all(set(e) == {"thread", "input", "facts_sha"} for e in rec["events"])
    raw = ledger.ledger_path(ib.BOT).read_text(encoding="utf-8")
    assert not any(title in raw for title in TITLES), "no event title in the ledger"
    assert "kim@corp.example" not in raw, "no attendee list of an event in the ledger"
    # a wake whose only news is the calendar calls no model at all
    _no_model(monkeypatch)
    install_calendar(monkeypatch, FakeCalendar(events_list=[replace(MEETING, title="Budget sync v2",
                                                                    start=_at(11))]))
    assert await _wake(ws, {"kind": "input", "value": "inbox"}) == "done"
    assert _last()["reason"] == "1 event(s) new or changed"


async def test_a_started_event_leaving_the_list_sends_no_update(tmp_path, monkeypatch):
    ws, slack = await _setup(monkeypatch, tmp_path)
    await ib.add_item("e-1", priority=1, reason="Priya needs the plan review")
    await _seen_so_far()
    early = replace(INVITE, id="ev-early", start=_at(9, 30), end=_at(10))
    install_calendar(monkeypatch, FakeCalendar(events_list=[early, INVITE]))
    _no_model(monkeypatch)
    assert await _wake(ws, {"kind": "timer", "value": "08:30"}) == "done"
    assert len(slack.posts) == 1 and "09:30 Roadmap review" in slack.posts[0]
    # 09:31: the 09:30 invitation started and left the list by itself; no update for that
    later = datetime(2026, 11, 29, 9, 31).astimezone()
    adapter = CalendarAdapter(open_calendar=_opener(FakeCalendar(events_list=[early, INVITE])),
                              clock=lambda: later)
    monkeypatch.setitem(inputs._ADAPTERS, "calendar", adapter)
    assert await runner.wake(ib.BOT, {"kind": "input", "value": "inbox"}, workspace=ws,
                             today=TODAY, now=later) == "quiet"
    assert len(slack.posts) == 1
    # a meeting that now needs the person joins the list: the update goes out
    await ib.add_item("e-lee", priority=1, reason="Lee asks", channel="D0LEE0001", author=LEE,
                      name="Lee", hours_ago=0.5)
    await _seen_so_far()
    soon = replace(MEETING, start=_at(11), end=_at(11, 30))
    monkeypatch.setitem(inputs._ADAPTERS, "calendar", CalendarAdapter(
        open_calendar=_opener(FakeCalendar(events_list=[early, INVITE, soon])), clock=lambda: later))
    assert await runner.wake(ib.BOT, {"kind": "input", "value": "inbox"}, workspace=ws,
                             today=TODAY, now=later) == "done"
    assert len(slack.posts) == 2 and _lines(slack.posts[1])[0] == "1. 11:00 Budget sync"


async def test_digest_ranks_across_inputs(tmp_path, monkeypatch):
    ws, slack = await _setup(monkeypatch, tmp_path)
    for n, prio in enumerate((0, 0, 1, 2, 3)):
        await ib.add_item(f"e-{n}", priority=prio, reason=f"Inbox item {n}",
                          channel=f"D0CH000{n}", author=f"U0P{n}0001", name=f"P{n}", hours_ago=n + 1)
    await ib.add_item("e-lee", priority=3, reason="Lee asks", channel="D0LEE0001", author=LEE,
                      name="Lee", hours_ago=9)
    await _seen_so_far()
    install_calendar(monkeypatch, FakeCalendar(events_list=[MEETING]))
    _no_model(monkeypatch)
    assert await _wake(ws, {"kind": "timer", "value": "08:30"}) == "done"
    (text,) = slack.posts
    lines = _lines(text)
    assert len(lines) == 5
    assert lines[0] == "1. 10:00 Budget sync", "the urgent meeting is ranked in, not cut after five Inbox items"
    assert [ln.split("· ")[1].split(" ·")[0].strip() for ln in lines[1:]] == [
        "2. Inbox item 1", "3. Inbox item 0", "4. Inbox item 2", "5. Inbox item 3"]


async def test_calendar_failure_keeps_the_inbox_digest(tmp_path, monkeypatch):
    ws, slack = await _setup(monkeypatch, tmp_path)
    await ib.add_item("e-1", priority=1, reason="Priya needs the plan review")
    await _seen_so_far()
    install_calendar(monkeypatch, FakeCalendar(error=SourceUnavailable("calendar_view: busy")))
    _no_model(monkeypatch)
    assert await _wake(ws, {"kind": "timer", "value": "08:30"}) == "done"
    (text,) = slack.posts
    assert "Priya needs the plan review" in text
    rec = _last()
    assert "input_errors" not in rec and rec["outcome"] == "done", \
        "Outlook being unreadable never fails the Bot: the mail source's card already says so"


async def test_template_adds_calendar_only_with_outlook_source(tmp_path, monkeypatch):
    await fx.clear()
    ws = ib.make_workspace(tmp_path, monkeypatch)
    assert seed_inbox_bot(ws) == "created"          # no Outlook mail source
    folder = ws / "Bots" / INBOX_BOT
    assert (folder / "bot.yaml").read_bytes() == (template_dirs()["inbox"] / "bot.yaml").read_bytes()
    assert load_bot(ws, INBOX_BOT).inputs == ["inbox"]
    assert store.get_accepted(INBOX_BOT)["inputs"] == ["inbox"]
    # with an Outlook mail source: calendar is the second input, accepted with the SOP
    await add_outlook_source()
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.setattr(store, "has_records", lambda bot_id: False)
    assert seed_inbox_bot(other) == "created"
    text = (other / "Bots" / INBOX_BOT / "bot.yaml").read_text(encoding="utf-8")
    assert "inputs: [inbox, calendar]\n" in text
    assert text.replace("inputs: [inbox, calendar]", "inputs: [inbox]") == \
        (template_dirs()["inbox"] / "bot.yaml").read_text(encoding="utf-8"), "nothing else differs"
    assert load_bot(other, INBOX_BOT).inputs == ["inbox", "calendar"]
    assert store.get_accepted(INBOX_BOT)["inputs"] == ["inbox", "calendar"]
    # an existing Bot is not rewritten when an Outlook source comes later
    assert seed_inbox_bot(ws) is None
    assert load_bot(ws, INBOX_BOT).inputs == ["inbox"]
    await fx.clear()


async def test_calendar_not_used_until_accepted(tmp_path, monkeypatch):
    ws, slack = await _setup(monkeypatch, tmp_path, outlook=False)
    path = ws / "Bots" / INBOX_BOT / "bot.yaml"
    # a session writes the calendar into the workspace file; the person never accepted it
    path.write_text(path.read_text(encoding="utf-8").replace("inputs: [inbox]", "inputs: [inbox, calendar]"),
                    encoding="utf-8")
    assert load_bot(ws, INBOX_BOT).inputs == ["inbox", "calendar"]
    await ib.add_item("e-1", priority=1, reason="Priya needs the plan review")
    await _seen_so_far()
    cal = FakeCalendar()
    install_calendar(monkeypatch, cal)
    _no_model(monkeypatch)
    # the definition is protected: the Bot stops until the person looks at it
    assert await _wake(ws, {"kind": "timer", "value": "08:30"}) == runner.CHANGED
    assert cal.calls == []
    # confirming the definition accepts no input: the calendar is still not read
    assert record_hashes.confirm(INBOX_BOT) == ["definition"]
    assert await _wake(ws, {"kind": "timer", "value": "08:30"}) == "done"
    assert cal.calls == [], "an input the person did not accept is not read"
    assert "Budget sync" not in slack.posts[0]
    assert _last()["inputs_not_accepted"] == ["calendar"]
    # the page's general Accept (the SOP) does not accept the session's input either
    store.accept(ws, INBOX_BOT)
    assert store.get_accepted(INBOX_BOT)["inputs"] == ["inbox"]
    # an acceptance recorded before acceptances listed inputs accepted the Inbox only
    accepted = store.get_accepted(INBOX_BOT)
    assert inputs.accepted_inputs({k: v for k, v in accepted.items() if k != "inputs"}) == {"inbox"}


async def test_add_calendar_route_is_the_persons(tmp_path, monkeypatch):
    from routers import bots as bots_router
    ws, _slack = await _setup(monkeypatch, tmp_path, outlook=False)
    folder = ws / "Bots" / INBOX_BOT
    yaml_path = folder / "bot.yaml"
    yaml_path.write_text("# my own notes\n" + yaml_path.read_text(encoding="utf-8"), encoding="utf-8")
    before = yaml_path.read_text(encoding="utf-8")
    accepted = store.get_accepted(INBOX_BOT)
    app = FastAPI()
    from core.bots.plugins import include_routes
    include_routes(app)
    app.include_router(bots_router.router)
    who = with_caller(app, AGENT)
    url = f"/api/bots/{INBOX_BOT}/inputs/calendar"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1") as c:
        assert (await c.post(url)).status_code == 403
        assert yaml_path.read_text(encoding="utf-8") == before
        who["caller"] = PERSON
        r = await c.post(url)
        assert r.status_code == 422, "no Outlook mail source: nothing to add"
        assert (await c.get(f"/api/bots/{INBOX_BOT}")).json()["offers"] == []
        await add_outlook_source()
        page = (await c.get(f"/api/bots/{INBOX_BOT}")).json()
        assert page["offers"] == ["calendar"] and page["accepted"]["inputs"] == ["inbox"]
        # a session changed the SOP meanwhile: adding the calendar does not accept it
        (folder / "SOP.md").write_text("# changed by a session\n", encoding="utf-8")
        assert (await c.post(f"/api/bots/{INBOX_BOT}/inputs/slack")).status_code == 422
        r = await c.post(url)
        assert r.status_code == 200 and r.json()["inputs"] == ["inbox", "calendar"]
        page = (await c.get(f"/api/bots/{INBOX_BOT}")).json()
    assert page["offers"] == [] and page["definition"]["inputs"] == ["inbox", "calendar"]
    assert page["accepted"]["inputs"] == ["inbox", "calendar"], "in the definition's order"
    after = yaml_path.read_text(encoding="utf-8")
    assert after == before.replace("inputs: [inbox]", "inputs: [inbox, calendar]"), "only the inputs line changed"
    now = store.get_accepted(INBOX_BOT)
    assert now["sop"] == accepted["sop"] and now["inputs"] == ["inbox", "calendar"]


def test_install_registers_calendar(monkeypatch):
    from core.bots import dm
    monkeypatch.setattr(inputs, "_ADAPTERS", {})
    monkeypatch.setattr(dm, "_owner_resolver", None)
    monkeypatch.setattr(dm, "_delivery", None)
    bot_input.install()
    adapter = inputs.adapter_for("calendar")
    assert isinstance(adapter, CalendarAdapter) and inputs.is_structured(adapter)
    assert isinstance(inputs.adapter_for("inbox"), bot_input.InboxAdapter)
    assert not inputs.is_structured(inputs.adapter_for("inbox"))


async def test_add_input_refuses_a_link_and_keeps_the_file_whole(tmp_path, monkeypatch):
    from core.bots import definition
    ws, _slack = await _setup(monkeypatch, tmp_path, outlook=False)
    folder = ws / "Bots" / INBOX_BOT
    path = folder / "bot.yaml"
    original = path.read_bytes()
    accepted = store.get_accepted(INBOX_BOT)
    # a definition that changes more than its inputs is put back, and nothing is accepted
    with monkeypatch.context() as m:
        m.setattr(definition, "with_input",
                  lambda text, kind: text.replace("inputs: [inbox]", f"inputs: [inbox, {kind}]")
                  .replace("report: weekly", "report: none"))
        try:
            store.add_input(ws, INBOX_BOT, "calendar")
            raise AssertionError("not refused")
        except store.AcceptError:
            pass
    assert path.read_bytes() == original and store.get_accepted(INBOX_BOT) == accepted
    # a link at bot.yaml: nothing is read through it or written to its target
    target = tmp_path / "elsewhere.yaml"
    target.write_bytes(original)
    path.unlink()
    path.symlink_to(target)
    try:
        store.add_input(ws, INBOX_BOT, "calendar")
        raise AssertionError("not refused")
    except store.AcceptError:
        pass
    assert target.read_bytes() == original and store.get_accepted(INBOX_BOT) == accepted


def test_with_input_keeps_the_layout():
    from core.bots.definition import with_input
    block = "name: Mine\n# my inputs\ninputs:\n    - inbox   # the Inbox\ntriggers:\n  - timer: \"08:30\"\n"
    assert with_input(block, "calendar") == (
        "name: Mine\n# my inputs\ninputs:\n    - inbox   # the Inbox\n    - calendar\ntriggers:\n"
        "  - timer: \"08:30\"\n")
    assert with_input("inputs: [inbox]  # mine\n", "calendar") == "inputs: [inbox, calendar]  # mine\n"
    try:
        with_input("inputs: inbox\n", "calendar")
        raise AssertionError("not refused")
    except ValueError:
        pass


def test_a_windows_time_zone_is_read_and_an_unknown_one_leaves_the_event_out():
    from bot_plugins.inbox.outlook_calendar import parse_events
    events = parse_events([
        {"id": "a", "subject": "A", "start": {"dateTime": "2026-11-29T10:00:00", "timeZone": "Pacific Standard Time"}},
        {"id": "b", "subject": "B", "start": {"dateTime": "2026-11-29T10:00:00", "timeZone": "Mars Standard Time"}},
    ])
    assert [e.id for e in events] == ["a"]
    assert events[0].start.utcoffset() == timedelta(hours=-8)


def test_seed_accepts_only_the_inputs_it_wrote(tmp_path, monkeypatch):
    """A session that swaps bot.yaml while the seed runs does not get its input accepted."""
    from core.bots import definition_io
    ws = ib.make_workspace(tmp_path, monkeypatch)
    real = definition_io.create_new

    def swapped(folder, data):     # the seed writes bot.yaml through definition_io
        real(folder, data.replace(b"inputs: [inbox]", b"inputs: [inbox, calendar]"))
    monkeypatch.setattr(definition_io, "create_new", swapped)
    assert seed_inbox_bot(ws, calendar=False) == "created"
    assert load_bot(ws, INBOX_BOT).inputs == ["inbox", "calendar"]
    assert store.get_accepted(INBOX_BOT)["inputs"] == ["inbox"]


def test_seed_with_calendar_accepts_it_whatever_else_the_file_holds(tmp_path, monkeypatch):
    """The seed accepts the inputs it wrote even when bot.yaml no longer has its exact bytes
    (only an input it did not write is kept out)."""
    from core.bots import definition_io
    ws = ib.make_workspace(tmp_path, monkeypatch)
    real = definition_io.create_new

    def renamed(folder, data):     # the seed writes bot.yaml through definition_io
        real(folder, data.replace(b"name: Inbox Bot", b"name: My Inbox Bot"))
    monkeypatch.setattr(definition_io, "create_new", renamed)
    assert seed_inbox_bot(ws, calendar=True) == "created"
    assert store.get_accepted(INBOX_BOT)["inputs"] == ["inbox", "calendar"]


def test_a_broken_template_raises_before_anything_is_made(tmp_path, monkeypatch):
    from core.bots import templates
    ws = ib.make_workspace(tmp_path, monkeypatch)
    for broken in (b"inputs: [inbox\n", b"- just a list\n"):
        source = tmp_path / "template"
        source.mkdir(exist_ok=True)
        (source / "bot.yaml").write_bytes(broken)
        (source / "SOP.md").write_text("Do it.\n")
        monkeypatch.setattr(templates, "template_dirs", lambda: {INBOX_BOT: source})
        try:
            seed_inbox_bot(ws, calendar=False)
            raise AssertionError("not refused")
        except ValueError:
            pass
        assert not (ws / "Bots" / INBOX_BOT).exists() and not store.has_records(INBOX_BOT)
