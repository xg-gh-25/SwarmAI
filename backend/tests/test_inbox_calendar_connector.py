"""The Outlook calendar connector (bot_plugins/inbox/outlook_calendar.py, design 2026-11-27-bots §19).

R1: it reads the calendar through the Outlook mail source's own MCP server, calls only
``calendar_view`` with date arguments named as the tool's schema names them, keeps facts
only (no body, no location text), and there is no connector without an Outlook mail
source. Live Outlook is not reachable here: the MCP client is a fake.
"""
from __future__ import annotations

import dataclasses
import json
from datetime import date, timedelta, timezone

import pytest

from core.messages import store
from core.messages.models import Identity
from bot_plugins.inbox import outlook_calendar as cal
from core.messages.sources.common import ReadToolRefused, SourceUnavailable
from tests import inbox_fakes as fx

BODY = "Please paste the payroll export here before the call"
ROOM_TEXT = "Building 7 / Room 4.12 (ask Dana for the key)"


class FakeMcp:
    """An MCP client of the aws-outlook-mcp family: ``tools/list`` with a schema, and a
    ``calendar_view`` answer in the Graph shape."""

    def __init__(self, schema: dict, answer, tools=("email_read", "calendar_view")):
        self.schema = schema
        self.answer = answer
        self.tools = tools
        self.calls: list[tuple[str, dict]] = []
        self.closed = False

    async def list_tools(self, *, timeout=None):
        return [{"name": n, "inputSchema": self.schema if n == "calendar_view" else {}}
                for n in self.tools]

    async def call_tool(self, name, args, *, timeout=None):
        self.calls.append((name, dict(args)))
        return {"content": [{"type": "text", "text": json.dumps(self.answer)}]}

    async def close(self):
        self.closed = True


GRAPH = {"value": [
    {"id": "ev-1", "subject": "Budget sync", "body": {"content": BODY},
     "start": {"dateTime": "2026-11-29T10:00:00", "timeZone": "UTC"},
     "end": {"dateTime": "2026-11-29T10:30:00", "timeZone": "UTC"},
     "organizer": {"emailAddress": {"name": "Lee", "address": "Lee@corp.example"}},
     "attendees": [{"emailAddress": {"address": "owner@corp.example"}},
                   {"emailAddress": {"name": "Kim", "address": "kim@corp.example"}}],
     "responseStatus": {"response": "accepted"}, "isOnlineMeeting": True,
     "location": {"displayName": "Microsoft Teams Meeting"}, "conversationId": "conv-9"},
    {"itemId": "ev-2", "subject": "Roadmap review", "bodyPreview": BODY,
     "start": "2026-11-29T15:00:00Z", "end": "2026-11-29T16:00:00Z",
     "organizer": "Kim <kim@corp.example>", "requiredAttendees": ["owner@corp.example"],
     "myResponseType": "NotResponded", "location": ROOM_TEXT},
    {"id": "ev-3", "subject": "Canceled: Old sync", "start": "2026-11-29T12:00:00Z"},
]}


async def test_events_keep_facts_only():
    client = FakeMcp({"properties": {"startDate": {"type": "string"}, "endDate": {"type": "string"}}}, GRAPH)
    conn = cal.OutlookCalendar("aws-outlook-mcp", owner={"owner@corp.example"}, client=client)
    events = await conn.events(date(2026, 11, 29), date(2026, 11, 30))
    assert [e.id for e in events] == ["ev-1", "ev-2", "ev-3"]
    meet, invite, old = events
    assert meet.start == meet.start.replace(tzinfo=timezone.utc) and meet.start.hour == 10
    assert meet.end - meet.start == timedelta(minutes=30)
    assert (meet.title, meet.organiser, meet.attendees) == (
        "Budget sync", "lee@corp.example", ("owner@corp.example", "kim@corp.example"))
    assert (meet.response, meet.location, meet.conversation) == ("accepted", "online", "conv-9")
    assert (invite.response, invite.location, invite.organiser) == ("none", "room", "kim@corp.example")
    assert old.cancelled and not meet.cancelled
    # facts only: no field for a body or a location text, and neither is kept anywhere
    assert {f.name for f in dataclasses.fields(cal.CalendarEvent)} == {
        "id", "start", "end", "title", "organiser", "attendees", "response", "location",
        "conversation", "cancelled"}
    text = repr(events)
    assert BODY not in text and "Room 4.12" not in text and "Teams" not in text
    assert client.calls[0][0] == "calendar_view"


async def test_only_calendar_view_is_called_with_schema_arguments():
    snake = {"properties": {"view": {"enum": ["day", "week", "month"]},
                            "start_date": {"type": "string", "description": "Start date (MM-DD-YYYY)"},
                            "end_date": {"type": "string", "description": "End date (MM-DD-YYYY)"}}}
    client = FakeMcp(snake, {"events": []})
    conn = cal.OutlookCalendar("aws-outlook-mcp", client=client)
    assert await conn.events(date(2026, 11, 29), date(2026, 11, 30)) == []
    assert client.calls == [("calendar_view", {"start_date": "11-29-2026", "end_date": "11-30-2026",
                                               "view": "week"})]
    camel = FakeMcp({"properties": {"startDate": {"type": "string"}, "endDate": {"type": "string"}}}, [])
    await cal.OutlookCalendar("aws-outlook-mcp", client=camel).events(date(2026, 11, 29), date(2026, 11, 30))
    assert camel.calls == [("calendar_view", {"startDate": "2026-11-29", "endDate": "2026-11-30"})]
    # no calendar tool on the server: unavailable, nothing called
    none = FakeMcp({}, [], tools=("email_read",))
    with pytest.raises(SourceUnavailable):
        await cal.OutlookCalendar("aws-outlook-mcp", client=none).events(date(2026, 11, 29), date(2026, 11, 30))
    assert none.calls == []
    # the gate: only calendar_view, only its date arguments
    gate = cal.OutlookCalendar("aws-outlook-mcp", client=none)._gate
    with pytest.raises(ReadToolRefused):
        gate.check("email_read", {})
    with pytest.raises(ReadToolRefused):
        gate.check("calendar_view", {"startDate": "x", "includeBody": True})
    # a failure the server reports inside a normal answer is an error, never "no events"
    failing = FakeMcp({}, {"success": False, "error": {"message": "Throttled", "code": "Busy"}})
    with pytest.raises(SourceUnavailable):
        await cal.OutlookCalendar("aws-outlook-mcp", client=failing).events(date(2026, 11, 29), date(2026, 11, 30))


async def _mail_source(source_id: str, backend: str, *, enabled: int = 1, config: str = "{}",
                       created: str = "2026-11-20T00:00:00.000000+00:00") -> None:
    from database import db
    me = Identity(ids=frozenset({"owner@corp.example"}), display="Owner")
    await db.inbox_put_source({
        "id": source_id, "kind": "mail", "backend": backend, "category": "conversation",
        "config": config, "enabled": enabled, "interval_s": 300, "cursor": None,
        "me": store.identity_to_json(me), "can_send": 0, "health": "ok", "fix": "",
        "last_pull_at": None, "last_attempt_at": None, "last_error": "", "created_at": created,
        "updated_at": created})


async def test_no_outlook_source_no_connector():
    await fx.clear()
    assert await cal.open_outlook_calendar() is None and cal.has_outlook_source() is False
    await _mail_source("imap-1", "imap")
    await _mail_source("off-1", "mcp:aws-outlook-mcp", enabled=0)
    await _mail_source("other-1", "mcp:some-mail-mcp")
    assert await cal.open_outlook_calendar() is None and cal.has_outlook_source() is False
    # an Outlook mail source (its server, or a server named otherwise with the family set)
    await _mail_source("mail-2", "mcp:outlook-2", config=json.dumps({"tool_family": "aws-outlook-mcp"}),
                       created="2026-11-25T00:00:00.000000+00:00")
    await _mail_source("mail-1", "mcp:aws-outlook-mcp")
    assert cal.has_outlook_source() is True
    conn = await cal.open_outlook_calendar()
    assert (conn.server_id, conn.source_id, conn.owner) == (
        "aws-outlook-mcp", "mail-1", frozenset({"owner@corp.example"}))
    await fx.clear()


async def test_a_slow_calendar_server_is_an_answer():
    """tools/list and calendar_view wait up to the hang guard, never a tighter cap: a server
    taking 90 s (simulated; past the 60 s cap these calls once had) still gives the events."""
    from tests.inbox_source_fakes import answers_within

    class Slow(FakeMcp):
        async def list_tools(self, *, timeout=None):
            assert answers_within(90, timeout), "tools/list cut before a slow server answered"
            return await super().list_tools(timeout=timeout)

        async def call_tool(self, name, args, *, timeout=None):
            assert answers_within(90, timeout), f"{name} cut before a slow server answered"
            return await super().call_tool(name, args, timeout=timeout)

    client = Slow({"properties": {"startDate": {"type": "string"}, "endDate": {"type": "string"}}}, GRAPH)
    events = await cal.OutlookCalendar("aws-outlook-mcp", client=client).events(date(2026, 11, 29), date(2026, 11, 30))
    assert [e.id for e in events] == ["ev-1", "ev-2", "ev-3"]
