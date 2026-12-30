"""The person's calendar as a Bot input (design docs/design/2026-11-27-bots.md §19).

``CalendarAdapter`` (kind ``calendar``, registered by ``bot_plugins.inbox.bot_input.install``
where the Inbox runs) reads today's and tomorrow's events through the calendar connector
of the person's Outlook mail source (``bot_plugins.inbox.outlook_calendar``), in the backend. No
model is called and no event text goes anywhere but the person's own digest line:

- it is a **structured** input (``STRUCTURED = True``, ``core.bots.inputs``): the runner
  never gives its threads to the reader, research or the executor;
- ``pending(bot_id, cursor)``: one ``BotThread`` per event of today and tomorrow (local
  time, cancelled ones left out) that is new or whose facts changed since the cursor
  (``{thread id: facts sha}``, the new cursor being today's and tomorrow's). Its facts:
  ``start``, ``end``, ``organiser``, ``attendees``, ``response``, ``accepted``,
  ``location`` (kind), ``thread`` (the mail conversation id, or ''), ``source``. The title
  stays in ``BotThread.title`` and never in the facts (so never in the ledger);
- ``must_handle(limit)`` (§8.2 A): the events that need the person, ranked
  (``DigestItem.rank``): a meeting the person did not decline, starting within ``SOON``
  (2 hours), that has an attendee (or organiser) other than the person with an open Inbox
  REPLY item, or whose mail conversation has one on the Outlook mail source: priority 0; an invitation the person has not answered
  (``response == "none"``): priority 1 today, 2 tomorrow. An event that already started,
  that the person organised or answered with nobody waiting, or whose response the server
  did not say, is not one. Each item is the event's local start time (``HH:MM``, or
  ``MM-DD HH:MM`` tomorrow) and title only;
- ``connect()``: one read of today's and tomorrow's events; ``outstanding(bot_id,
  cursor)``: how many of those events are new or changed since the cursor, the same
  comparison as ``pending`` (0 while Outlook cannot be read: see below);
- ``personal_facts`` gives none; ``draft_reply`` and ``close_item`` do nothing (an event
  has no reply or Inbox item here).

The events of one read are kept ``CACHE_S`` seconds, so one wake's ``pending`` and
``must_handle`` share one call to Outlook. When Outlook cannot be read (the server is
down, the login expired) the input has nothing this time (``pending`` keeps the cursor
it was given) and the reason is logged: the
mail source on the same access already shows the person what to fix on its card, so a
calendar outage never makes the Bot fail (and reach Needs You) by itself. With no Outlook
mail source there is nothing pending and nothing to handle.

Public: ``CalendarAdapter``, ``event_thread_id``, ``INPUT``, ``SOON``, ``CACHE_S``.
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable, Optional

from core.bots.inputs import BotThread, DigestItem, Participant, PersonalFact
from core.messages.owners import INBOX

logger = logging.getLogger(__name__)

INPUT = "calendar"
SOON = timedelta(hours=2)
CACHE_S = 60.0
#: what an unreadable Outlook is (anything else is a bug and fails the wake)
_UNREADABLE: tuple[type[BaseException], ...] = (OSError, TimeoutError)


def _unreadable() -> tuple[type[BaseException], ...]:
    from core.messages.sources.base import SourceAuthError
    from core.messages.sources.common import SourceUnavailable
    from core.mcp_stdio_client import McpError
    return (*_UNREADABLE, SourceAuthError, SourceUnavailable, McpError)


def event_thread_id(event_id: str) -> str:
    """The Bot's id of an event: the same on every wake."""
    return "cal-" + hashlib.sha256(event_id.encode("utf-8")).hexdigest()[:16]


def _local(dt: datetime) -> datetime:
    return dt.astimezone()


class CalendarAdapter:
    """The calendar's side of the Bot input contract (module docstring). *open_calendar*
    returns the connector (``OutlookCalendar`` or a fake with ``events``, ``owner``,
    ``source_id`` and ``close``) or None; *clock* returns the aware local now."""

    STRUCTURED = True

    def __init__(self, open_calendar: Optional[Callable[[], Awaitable[Any]]] = None,
                 clock: Optional[Callable[[], datetime]] = None) -> None:
        self._open = open_calendar
        self._clock = clock or (lambda: datetime.now().astimezone())
        self._cache: Optional[tuple[float, str, list, frozenset, str]] = None

    async def _connector(self) -> Any:
        if self._open is not None:
            return await self._open()
        from bot_plugins.inbox.outlook_calendar import open_outlook_calendar
        return await open_outlook_calendar()

    async def _events(self) -> Optional[tuple[list, frozenset, str]]:
        """(events of today and tomorrow, the person's addresses, the source id); None
        when Outlook cannot be read now."""
        now = self._clock()
        today = _local(now).date()
        if self._cache and time.monotonic() - self._cache[0] < CACHE_S and self._cache[1] == today.isoformat():
            return self._cache[2], self._cache[3], self._cache[4]
        cal = await self._connector()
        if cal is None:
            return [], frozenset(), ""
        try:
            found = await cal.events(today, today + timedelta(days=1))
        except _unreadable() as exc:
            logger.info("bots: the calendar cannot be read now (%s)", type(exc).__name__)
            return None
        finally:
            try:
                await cal.close()
            except Exception:  # noqa: BLE001
                logger.debug("bots: calendar close failed", exc_info=True)
        days = {today, today + timedelta(days=1)}
        events = sorted((e for e in found if not e.cancelled and _local(e.start).date() in days),
                        key=lambda e: (e.start, e.id))
        owner = frozenset(getattr(cal, "owner", frozenset()) or ())
        source = str(getattr(cal, "source_id", "") or "")
        self._cache = (time.monotonic(), today.isoformat(), events, owner, source)
        return events, owner, source

    @staticmethod
    def _facts(ev, source: str) -> dict:
        return {"start": ev.start.isoformat(), "end": ev.end.isoformat() if ev.end else "",
                "organiser": ev.organiser, "attendees": list(ev.attendees),
                "response": ev.response, "accepted": ev.response in ("accepted", "organiser"),
                "location": ev.location, "thread": ev.conversation, "source": source}

    async def connect(self) -> None:
        """One read of the events (module docstring). An Outlook that cannot be read is
        the mail source's to report, never the calendar input's."""
        self._cache = None
        await self._events()

    def _changed(self, events: list, source: str, cursor: Any) -> tuple[list, dict[str, str]]:
        """``(the events new or changed since *cursor*, with their facts and thread id),
        {thread id: facts sha} of every event now``."""
        seen = cursor if isinstance(cursor, dict) else {}
        current: dict[str, str] = {}
        out = []
        for ev in events:
            tid = event_thread_id(ev.id)
            facts = self._facts(ev, source)
            sha = hashlib.sha256(json.dumps(facts, sort_keys=True).encode("utf-8")).hexdigest()[:12]
            current[tid] = sha
            if seen.get(tid) != sha:
                out.append((ev, tid, facts))
        return out, current

    async def outstanding(self, bot_id: str, cursor: Any) -> int:
        """How many events are new or changed since *cursor* (module docstring); 0 while
        Outlook cannot be read (the next readable check compares with the same cursor)."""
        read = await self._events()
        if read is None:
            return 0
        events, _owner, source = read
        return len(self._changed(events, source, cursor)[0])

    async def pending(self, bot_id: str, cursor: Any) -> tuple[list[BotThread], Any]:
        read = await self._events()
        if read is None:
            return [], cursor       # nothing seen: the next readable wake compares with the old cursor
        events, owner, source = read
        changed, current = self._changed(events, source, cursor)
        threads = []
        for ev, tid, facts in changed:
            people = [Participant(id=a, external=False) for a in
                      dict.fromkeys([ev.organiser, *ev.attendees]) if a and a not in owner]
            threads.append(BotThread(
                id=tid, input=INPUT, title=ev.title,
                participants=(Participant(id=next(iter(sorted(owner)), "me"), is_owner=True), *people),
                ref={"event": ev.id, "source_id": source}, facts=facts))
        return threads, current

    async def personal_facts(self, thread: BotThread, kinds: tuple[str, ...]) -> list[PersonalFact]:
        return []

    async def draft_reply(self, thread: BotThread, notes: list) -> str:
        return "not done: a calendar event has no reply here"

    async def close_item(self, thread: BotThread) -> str:
        return "not done: a calendar event is not an Inbox item"

    @staticmethod
    async def _waiting() -> tuple[set[str], set[tuple[str, str]]]:
        """(the authors, the ``(source id, thread key)`` pairs) of the open Inbox REPLY
        items."""
        from database import db
        authors, keys = set(), set()
        for r in await db.inbox_open_waiting_items(owner=INBOX):
            if r["lane"] != "reply":
                continue
            if r.get("author_id"):
                authors.add(str(r["author_id"]).casefold())
            if r.get("thread_key"):
                keys.add((str(r["source_id"]), str(r["thread_key"])))
        return authors, keys

    @staticmethod
    def _mail_thread_key(conversation: str) -> str:
        """The Inbox thread key of the mail conversation an event came from (the mail
        source's ``ThreadRef`` without its message id)."""
        from core.messages.models import ThreadRef
        return ThreadRef("mail", {"conversation_id": conversation}).key()

    async def must_handle(self, limit: int) -> list[DigestItem]:
        read = await self._events()
        if not read or not read[0]:
            return []
        events, owner, source = read
        now = self._clock()
        today = _local(now).date()
        authors, keys = await self._waiting()
        owner_cf = {o.casefold() for o in owner}
        ranked = []
        for ev in events:
            if ev.start < now:
                continue        # started or over: nothing to do before it any more
            start = _local(ev.start)
            others = {a.casefold() for a in (ev.organiser, *ev.attendees) if a} - owner_cf
            waiting = bool(others & authors) or bool(
                ev.conversation and (source, self._mail_thread_key(ev.conversation)) in keys)
            if ev.start - now <= SOON and waiting and ev.response != "declined":
                priority = 0
            elif ev.response == "none" and not (ev.organiser and ev.organiser.casefold() in owner_cf):
                priority = 1 if start.date() == today else 2
            else:
                continue
            at = start.strftime("%H:%M") if start.date() == today else start.strftime("%m-%d %H:%M")
            rank = (priority, 0, start.strftime("%Y-%m-%dT%H:%M"), 0, "", ev.id)
            ranked.append(DigestItem(thread=event_thread_id(ev.id), who="", reason="", due="",
                                     action="", rank=rank, at=at, title=ev.title))
        ranked.sort(key=lambda it: it.rank)
        return ranked[:max(0, int(limit))]
