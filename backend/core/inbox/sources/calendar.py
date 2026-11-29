"""The person's Outlook calendar, read for the Bots' ``calendar`` input (design
docs/design/2026-11-27-bots.md §19).

Not an Inbox source: it stores no items and registers no source kind. It reaches Outlook
through **the MCP server of the person's Outlook mail source** (``mail.OutlookMcpSource``:
a ``mail`` row whose backend is ``mcp:<server id>`` of the ``aws-outlook-mcp`` family),
with the same ``McpStdioClient.from_server_id`` the mail source uses: the access the person
already configured, no new credential, server or MCP configuration. It runs in the
backend, like the Inbox sources; no session loads an MCP for it.

- **One tool**: ``calendar_view``, behind a ``ToolGate`` with a fixed argument list (a
  start and an end date, and ``view``), so nothing else ever reaches the server. Which of
  those names the server takes is read from the tool's input schema in ``tools/list``
  (``startDate`` / ``start_date`` / ``start``, ``endDate`` / ``end_date`` / ``end``):
  the dates are sent as ``MM-DD-YYYY`` when the schema's text says so, else
  ``YYYY-MM-DD``. A server without ``calendar_view`` is ``SourceUnavailable``. Errors are
  read as the mail mapping reads them (``mail.server_error``; an expired login is
  ``SourceAuthError``).
- **Facts only** (``CalendarEvent``): the event id, start, end, title, organiser, the
  attendees' addresses, the person's response (``organiser`` / ``accepted`` /
  ``tentative`` / ``declined`` / ``none`` = not answered / ``""`` = not said), the
  location's kind (``online`` / ``room`` / ``""``, never the location's text), the mail
  conversation id when the event came from a mail thread, and whether it is cancelled.
  The answer's body, location text and every other field are dropped as it is parsed.
  The answer is parsed loosely (Graph, EWS and flat shapes), the way the mail mapping
  reads mail: neither the calendar tool's arguments nor its answer could be checked
  against a live server when this was written.

``outlook_mail_row(rows)`` picks the Outlook mail source (enabled, the oldest first);
``has_outlook_source()`` says whether there is one (blocking: one read-only query of
``data.db``); ``open_outlook_calendar()`` builds the connector for it, None when there is
none.

Public: ``CalendarEvent``, ``OutlookCalendar``, ``outlook_mail_row``,
``has_outlook_source``, ``open_outlook_calendar``, ``VIEW_TOOL``, ``RESPONSES``.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Iterable, Optional

from core.inbox.sources.common import (
    SourceUnavailable,
    ToolGate,
    auth_fix_for,
    looks_like_auth_failure,
    parse_address,
    parse_addresses,
)
from core.inbox.sources.base import SourceAuthError

logger = logging.getLogger(__name__)

VIEW_TOOL = "calendar_view"
_CALL_CAP_S = 60.0
_START_ARGS = ("startDate", "start_date", "start")
_END_ARGS = ("endDate", "end_date", "end")
_ALLOWED = frozenset({"view", *_START_ARGS, *_END_ARGS})
#: the person's response to an event, as ``CalendarEvent.response`` holds it
RESPONSES = ("organiser", "accepted", "tentative", "declined", "none", "")
_RESPONSE_WORDS = {
    "organizer": "organiser", "organiser": "organiser",
    "accept": "accepted", "accepted": "accepted",
    "tentative": "tentative", "tentativelyaccepted": "tentative", "tentativeaccepted": "tentative",
    "decline": "declined", "declined": "declined",
    "notresponded": "none", "none": "none", "noresponsereceived": "none",
    "needsaction": "none", "notanswered": "none",
}
_ONLINE_WORDS = re.compile(r"(?i)://|\b(chime|teams|zoom|webex|meet)\b")
_CANCELLED_PREFIX = re.compile(r"(?i)^\s*(canceled|cancelled)\s*:")


@dataclass(frozen=True)
class CalendarEvent:
    """One event, as facts (module docstring). ``start`` / ``end`` are aware."""
    id: str
    start: datetime
    end: Optional[datetime]
    title: str
    organiser: str = ""
    attendees: tuple[str, ...] = ()
    response: str = ""
    location: str = ""
    conversation: str = ""
    cancelled: bool = False


def _get(d: dict, *names: str) -> Any:
    for n in names:
        if n in d and d[n] not in (None, ""):
            return d[n]
    return None


#: Windows zone names (what EWS-style answers give) of the common zones, as IANA names;
#: from CLDR's windowsZones (the "001" territory of each)
_WINDOWS_ZONES = {
    "Dateline Standard Time": "Etc/GMT+12", "Hawaiian Standard Time": "Pacific/Honolulu",
    "Alaskan Standard Time": "America/Anchorage", "Pacific Standard Time": "America/Los_Angeles",
    "US Mountain Standard Time": "America/Phoenix", "Mountain Standard Time": "America/Denver",
    "Central Standard Time": "America/Chicago", "Eastern Standard Time": "America/New_York",
    "Atlantic Standard Time": "America/Halifax", "Newfoundland Standard Time": "America/St_Johns",
    "E. South America Standard Time": "America/Sao_Paulo", "SA Pacific Standard Time": "America/Bogota",
    "Central Standard Time (Mexico)": "America/Mexico_City", "UTC": "Etc/UTC",
    "GMT Standard Time": "Europe/London", "Greenwich Standard Time": "Atlantic/Reykjavik",
    "W. Europe Standard Time": "Europe/Berlin", "Romance Standard Time": "Europe/Paris",
    "Central Europe Standard Time": "Europe/Budapest", "Central European Standard Time": "Europe/Warsaw",
    "E. Europe Standard Time": "Europe/Chisinau", "GTB Standard Time": "Europe/Bucharest",
    "FLE Standard Time": "Europe/Kiev", "Israel Standard Time": "Asia/Jerusalem",
    "South Africa Standard Time": "Africa/Johannesburg", "Russian Standard Time": "Europe/Moscow",
    "Turkey Standard Time": "Europe/Istanbul", "Arabian Standard Time": "Asia/Dubai",
    "Pakistan Standard Time": "Asia/Karachi", "India Standard Time": "Asia/Kolkata",
    "SE Asia Standard Time": "Asia/Bangkok", "China Standard Time": "Asia/Shanghai",
    "Singapore Standard Time": "Asia/Singapore", "Taipei Standard Time": "Asia/Taipei",
    "W. Australia Standard Time": "Australia/Perth", "Tokyo Standard Time": "Asia/Tokyo",
    "Korea Standard Time": "Asia/Seoul", "AUS Eastern Standard Time": "Australia/Sydney",
    "New Zealand Standard Time": "Pacific/Auckland",
}


def _zone(name: str):
    """The zone *name* (IANA or a Windows name of ``_WINDOWS_ZONES``) means, or None."""
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    for candidate in (name, _WINDOWS_ZONES.get(name)):
        if not candidate:
            continue
        try:
            return ZoneInfo(candidate)
        except (ZoneInfoNotFoundError, ValueError, OSError):
            continue        # not a zone name this machine knows (a Windows name: the map)
    return None


def _time(value: Any) -> Optional[datetime]:
    """An aware datetime from an ISO text or a ``{"dateTime", "timeZone"}`` dict. A time
    with no offset is in the zone the dict names (an IANA name, or a Windows name the
    common ones of which ``_WINDOWS_ZONES`` maps), UTC when it says UTC or names none
    (Graph and EWS give UTC unless asked otherwise). A zone it names that is not known:
    None (the event is left out rather than shown at a wrong time)."""
    zone = None
    if isinstance(value, dict):
        zone = _get(value, "timeZone", "timezone", "tz")
        value = _get(value, "dateTime", "datetime", "date", "value")
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is not None:
        return dt
    tz: Any = timezone.utc
    if isinstance(zone, str) and zone.strip() and zone.strip().upper() not in ("UTC", "Z"):
        tz = _zone(zone.strip())
        if tz is None:
            logger.info("calendar: an event in an unknown time zone is left out")
            return None
    return dt.replace(tzinfo=tz)


def _response(d: dict) -> str:
    if d.get("isOrganizer") is True:
        return "organiser"
    value = _get(d, "myResponseType", "responseType", "myResponse", "response", "responseStatus")
    if isinstance(value, dict):
        value = _get(value, "response", "type", "value")
    if not isinstance(value, str):
        return ""
    return _RESPONSE_WORDS.get(re.sub(r"[\s_-]", "", value).lower(), "")


def _location_kind(d: dict) -> str:
    """``online``, ``room`` or ``""``: only the kind; the location's text is not kept."""
    if any(d.get(k) for k in ("isOnlineMeeting", "onlineMeeting", "onlineMeetingUrl", "joinUrl")):
        return "online"
    provider = d.get("onlineMeetingProvider")
    if isinstance(provider, str) and provider.strip().lower() not in ("", "unknown", "none"):
        return "online"
    loc = d.get("location")
    if isinstance(loc, dict):
        loc = _get(loc, "displayName", "DisplayName", "name")
    names = [loc] if isinstance(loc, str) else []
    for extra in d.get("locations") or []:
        if isinstance(extra, dict):
            extra = _get(extra, "displayName", "DisplayName", "name")
        if isinstance(extra, str):
            names.append(extra)
    names = [n for n in names if n.strip()]
    if not names:
        return ""
    return "online" if any(_ONLINE_WORDS.search(n) for n in names) else "room"


def _addresses(d: dict, *names: str) -> list[str]:
    out: list[str] = []
    for name in names:
        for _n, addr in parse_addresses(d.get(name)):
            if addr not in out:
                out.append(addr)
    return out


def _looks_like_event(d: dict) -> bool:
    return isinstance(d, dict) and _get(d, "start", "startTime", "Start") is not None and \
        _get(d, "subject", "title", "Subject") is not None


def _event(d: dict) -> Optional[CalendarEvent]:
    start = _time(_get(d, "start", "startTime", "Start"))
    if start is None:
        return None
    end = _time(_get(d, "end", "endTime", "End"))
    title = " ".join(str(_get(d, "subject", "title", "Subject") or "").split())
    _name, organiser = parse_address(_get(d, "organizer", "organiser", "organizerEmail", "Organizer"))
    attendees = _addresses(d, "requiredAttendees", "optionalAttendees", "attendees",
                           "RequiredAttendees", "OptionalAttendees")
    conversation = _get(d, "conversationId", "threadId", "ConversationId")
    ev_id = _get(d, "id", "itemId", "eventId", "ItemId", "iCalUId", "uid")
    if not isinstance(ev_id, str):
        ev_id = "h-" + hashlib.sha256(f"{start.isoformat()}\n{title}\n{organiser}".encode("utf-8")).hexdigest()[:16]
    cancelled = bool(d.get("isCancelled") or d.get("cancelled")) or bool(_CANCELLED_PREFIX.match(title))
    return CalendarEvent(id=ev_id, start=start, end=end, title=title, organiser=organiser,
                         attendees=tuple(attendees), response=_response(d),
                         location=_location_kind(d),
                         conversation=conversation if isinstance(conversation, str) else "",
                         cancelled=cancelled)


def parse_events(data: Any) -> list[CalendarEvent]:
    """Every event anywhere in a ``calendar_view`` answer (module docstring)."""
    out: list[CalendarEvent] = []
    seen: set[str] = set()

    def walk(obj: Any) -> None:
        if isinstance(obj, list):
            for item in obj:
                walk(item)
        elif isinstance(obj, dict):
            if _looks_like_event(obj):
                ev = _event(obj)
                if ev is not None and ev.id not in seen:
                    seen.add(ev.id)
                    out.append(ev)
                return
            for value in obj.values():
                if isinstance(value, (list, dict)):
                    walk(value)
    walk(data)
    return out


def _date_format(prop: Any) -> str:
    text = json.dumps(prop, ensure_ascii=False).upper() if prop is not None else ""
    return "%m-%d-%Y" if "MM-DD-YYYY" in text or "MM/DD/YYYY" in text else "%Y-%m-%d"


def view_arguments(schema: Any, first: date, last: date) -> dict:
    """The arguments of a ``calendar_view`` call for the days *first* .. *last*, under the
    names the tool's input schema has (module docstring)."""
    props = schema.get("properties") if isinstance(schema, dict) else None
    props = props if isinstance(props, dict) else {}
    args: dict = {}
    start_name = next((n for n in _START_ARGS if n in props), None)
    end_name = next((n for n in _END_ARGS if n in props), None)
    if start_name:
        args[start_name] = first.strftime(_date_format(props[start_name]))
    if end_name:
        args[end_name] = last.strftime(_date_format(props[end_name]))
    if "view" in props:
        enum = props["view"].get("enum") if isinstance(props["view"], dict) else None
        if not enum or "week" in enum:
            args["view"] = "week"
    return args


class OutlookCalendar:
    """The calendar behind one Outlook mail source's MCP server (module docstring).
    *owner*: the person's own addresses (the mail source's stored identity)."""

    def __init__(self, server_id: str, *, owner: Iterable[str] = (), source_id: str = "",
                 client: Any = None) -> None:
        self.server_id = server_id
        self.source_id = source_id
        self.owner = frozenset(a.lower() for a in owner if isinstance(a, str) and "@" in a)
        self._client = client
        self._gate = ToolGate(f"calendar:{server_id}", frozenset({VIEW_TOOL}),
                              allowed_args={VIEW_TOOL: _ALLOWED}, require_args=True)

    async def _get_client(self) -> Any:
        if self._client is None:
            import asyncio

            from core.mcp_stdio_client import McpStdioClient, McpUnavailable
            try:
                self._client = await asyncio.to_thread(McpStdioClient.from_server_id, self.server_id)
            except McpUnavailable as exc:
                raise SourceUnavailable(str(exc)) from exc
        return self._client

    def _auth_error(self, text: str) -> Optional[SourceAuthError]:
        if looks_like_auth_failure(text):
            return SourceAuthError(f"MCP server {self.server_id}: login expired",
                                   fix=auth_fix_for(text, self.server_id))
        return None

    async def events(self, first: date, last: date) -> list[CalendarEvent]:
        """The events of the days *first* .. *last* as the server gives them (the caller
        keeps the ones in its window). Raises SourceUnavailable / SourceAuthError."""
        from core.inbox.sources.mail import ServerError, server_error
        from core.mcp_stdio_client import McpError, McpToolError, parse_tool_result
        client = await self._get_client()
        try:
            tools = await client.list_tools(timeout=_CALL_CAP_S)
        except McpError as exc:
            raise self._auth_error(f"{exc}\n{getattr(client, 'stderr_tail', '')}") or \
                SourceUnavailable(f"tools/list: {exc}") from exc
        tool = next((t for t in tools if isinstance(t, dict) and t.get("name") == VIEW_TOOL), None)
        if tool is None:
            raise SourceUnavailable(f"MCP server {self.server_id} offers no {VIEW_TOOL}")
        args = view_arguments(tool.get("inputSchema"), first, last)
        self._gate.check(VIEW_TOOL, args)
        try:
            result = await client.call_tool(VIEW_TOOL, args, timeout=_CALL_CAP_S)
        except McpToolError as exc:
            raise self._auth_error(str(exc)) or SourceUnavailable(f"{VIEW_TOOL}: {exc}") from exc
        except McpError as exc:
            detail = f"{exc}\n{getattr(client, 'stderr_tail', '')}"
            raise self._auth_error(detail) or SourceUnavailable(f"{VIEW_TOOL}: {exc}") from exc
        data = parse_tool_result(result)
        error = server_error(data if data is not None else result)
        if error is not None:
            text, code = error
            raise self._auth_error(text) or ServerError(f"{VIEW_TOOL}: {text}", code)
        if isinstance(data, str):
            raise SourceUnavailable(f"{VIEW_TOOL}: the answer is not in a shape this mapping reads")
        return parse_events(data)

    async def close(self) -> None:
        if self._client is not None:
            await self._client.close()


# ── which mail source ────────────────────────────────────────────────────────

def _options(row: dict) -> dict:
    try:
        options = json.loads(row.get("config") or "{}")
    except (TypeError, ValueError):
        return {}
    return options if isinstance(options, dict) else {}


def _server_id(row: dict) -> Optional[str]:
    """The MCP server id of a mail row reached through an ``aws-outlook-mcp`` server (the
    family the mail source's ``create`` picks), None for any other mail row."""
    from core.inbox.sources.mail import MCP_FAMILIES, OutlookMcpSource
    backend = str(row.get("backend") or "")
    if row.get("kind") != "mail" or not backend.startswith("mcp:"):
        return None
    server = backend.split(":", 1)[1]
    family = str(_options(row).get("tool_family") or server)
    return server if server and MCP_FAMILIES.get(family) is OutlookMcpSource else None


def outlook_mail_row(rows: Iterable[dict]) -> Optional[dict]:
    """The person's Outlook mail source: enabled, reached through an Outlook MCP server,
    the oldest first."""
    found = [r for r in rows if r.get("enabled") and _server_id(r)]
    found.sort(key=lambda r: (str(r.get("created_at") or ""), str(r.get("id") or "")))
    return found[0] if found else None


def has_outlook_source() -> bool:
    """Whether the person has an Outlook mail source. Blocking: one read-only query."""
    from database import db
    try:
        conn = sqlite3.connect(f"file:{db.db_path}?mode=ro", uri=True, timeout=5)
    except sqlite3.Error as exc:
        logger.info("calendar: the Inbox sources cannot be read (%s)", type(exc).__name__)
        return False
    try:
        conn.row_factory = sqlite3.Row
        rows = [dict(r) for r in conn.execute(
            "SELECT id, kind, backend, config, enabled, created_at FROM inbox_sources "
            "WHERE kind = 'mail' AND enabled = 1")]
    except sqlite3.Error as exc:
        logger.info("calendar: the Inbox sources cannot be read (%s)", type(exc).__name__)
        return False
    finally:
        conn.close()
    return outlook_mail_row(rows) is not None


async def open_outlook_calendar() -> Optional[OutlookCalendar]:
    """The connector for the person's Outlook mail source, None when there is none."""
    from core.inbox import store
    from database import db
    row = outlook_mail_row(await db.inbox_list_sources())
    if row is None:
        return None
    me = store.identity_from_row(row)
    return OutlookCalendar(str(_server_id(row)), owner=me.ids if me else (),
                           source_id=str(row["id"]))
