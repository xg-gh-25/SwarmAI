"""Inbox source health as the person reads it: a stalled source and its problem in plain words.

Design: ``docs/design/2026-11-20-inbox.md`` §9. A conversation source can fail for days without
ever answering "sign in again": an MCP server whose company sign-in expired often hangs instead
of refusing (measured: a Slack MCP source failed every pull for two days with ``McpTimeout`` and
showed only "error"). So a source is also judged by how long it has gone without a successful
pull, counted in time the runner was allowed to pull.

- **Stalled** (``stalled_since``): an enabled conversation source with health ``error`` whose
  current run of failed pulls covers more than ``stall_threshold_s``
  (``max(STALL_INTERVALS x interval_s, STALL_MIN_S)``) of pull-window time. The runner keeps
  that time in ``inbox_sources.failing_s`` (``streak_seconds``): each failed pull adds the
  pull-window time since the previous attempt, at most ``STREAK_GAP_INTERVALS`` intervals (a
  longer gap means nobody was pulling: the app closed, the machine asleep, the source off),
  the first failure after a success or another health starts it at 0, and any pull that is
  not an ``error`` resets it. So one failure after a quiet weekend is not a stall, time
  outside the window is never counted, and the next successful pull ends it. The item and
  the row say since when the channel has not been read: ``last_pull_at`` (``created_at``
  when it never pulled). ``auth_failed`` has its own Needs You item; ``ok`` / ``read_only``
  (a rate-limited source keeps those) never stall. Readers: ``store.source_out`` (the
  channel row) and ``attention_authority._inbox_source_items`` (one BLOCKING Needs You item
  per source).
- **Problem in plain words** (``plain_problem``): the row's ``last_error`` (already redacted by the
  runner) as a sentence: an MCP timeout, a server that could not start, a server that gave no
  usable answer, else the error text without its exception class.
- **An error with no message** (``describe_error``): its class, its integer or short identifier
  code (``code`` / ``errno`` / ``status_code``), and the class of its cause, never a body.

Pure functions; nothing here does I/O.

Public: ``STALL_INTERVALS``, ``STALL_MIN_S``, ``STREAK_GAP_INTERVALS``, ``stall_threshold_s``,
``window_seconds``, ``streak_seconds``, ``stalled_since``, ``plain_problem``, ``describe_error``.
"""
from __future__ import annotations

import re
from datetime import datetime, time as dtime, timedelta
from typing import Any, Optional

from core.inbox.models import SourceCategory, SourceHealth

STALL_INTERVALS = 3
STALL_MIN_S = 1800.0
#: the most one failed pull adds to a streak, in intervals since the previous attempt
STREAK_GAP_INTERVALS = 2

_CODE_RE = re.compile(r"^[A-Za-z0-9_.-]{1,32}$")
_CLASS_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*): ?(.*)$", re.S)

_TEXT_EN = {
    "mcp_timeout": 'MCP server "{server}" did not answer in time',
    "mcp_unavailable": 'MCP server "{server}" could not be started',
    "mcp_protocol": 'MCP server "{server}" stopped or gave no usable answer',
}
_TEXT_ZH = {
    "mcp_timeout": "MCP server「{server}」没有按时回应",
    "mcp_unavailable": "MCP server「{server}」启动不了",
    "mcp_protocol": "MCP server「{server}」中途退出或没给出能用的回答",
}
_PROBLEM_KEYS = {"McpTimeout": "mcp_timeout", "McpUnavailable": "mcp_unavailable",
                 "McpProtocolError": "mcp_protocol"}


def _t(key: str, **fmt: object) -> str:
    from core.ui_language import text
    return text(_TEXT_EN, _TEXT_ZH, key, **fmt)


def _interval(interval_s: Any) -> float:
    try:
        return max(0.0, float(interval_s or 0))
    except (TypeError, ValueError):
        return 0.0


def stall_threshold_s(interval_s: Any) -> float:
    return max(STALL_INTERVALS * _interval(interval_s), STALL_MIN_S)


def _local(dt: datetime) -> datetime:
    return dt.astimezone()   # aware -> local; a naive time is local time


def window_seconds(start: datetime, end: datetime, window: tuple[dtime, dtime],
                   *, enough: Optional[float] = None) -> float:
    """Seconds of [start, end) that fall inside the daily local *window*. Counted from *end*
    backwards; stops once *enough* seconds are found (a source stalled for months costs a few
    steps, not one per day of it)."""
    s, e = _local(start), _local(end)
    if e <= s:
        return 0.0
    total = 0.0
    day = e.date()
    while day >= s.date():
        # naive local wall times -> aware local times (DST of that day)
        opens = datetime.combine(day, window[0]).astimezone()
        closes = datetime.combine(day, window[1]).astimezone()
        lo, hi = max(opens, s), min(closes, e)
        if hi > lo:
            total += (hi - lo).total_seconds()
            if enough is not None and total > enough:
                return total
        day -= timedelta(days=1)
    return total


def _parse(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.astimezone()


def streak_seconds(row: dict, attempt: datetime, window: tuple[dtime, dtime]) -> float:
    """``failing_s`` after a failed pull at *attempt*, from the source's row as it was before
    that pull: 0 when the previous pull was not an ``error`` (the streak starts here), else
    the row's ``failing_s`` plus the pull-window time since its previous attempt, at most
    ``STREAK_GAP_INTERVALS`` intervals."""
    previous = _parse(row.get("last_attempt_at"))
    if row.get("health") != SourceHealth.ERROR.value or previous is None:
        return 0.0
    try:
        streak = max(0.0, float(row.get("failing_s") or 0))
    except (TypeError, ValueError):
        streak = 0.0
    cap = STREAK_GAP_INTERVALS * _interval(row.get("interval_s"))
    return streak + min(window_seconds(previous, attempt, window, enough=cap), cap)


def stalled_since(row: dict) -> Optional[datetime]:
    """When the source last pulled successfully, if it is stalled; else None."""
    if not row.get("enabled") or row.get("health") != SourceHealth.ERROR.value:
        return None
    if row.get("category", SourceCategory.CONVERSATION.value) != SourceCategory.CONVERSATION.value:
        return None
    try:
        streak = float(row.get("failing_s") or 0)
    except (TypeError, ValueError):
        return None
    if streak <= stall_threshold_s(row.get("interval_s")):
        return None
    return _parse(row.get("last_pull_at")) or _parse(row.get("created_at"))


def _server(backend: Any) -> str:
    text = str(backend or "")
    return text.split(":", 1)[1] if text.startswith("mcp:") else text


def plain_problem(row: dict) -> str:
    """The row's last error as the person reads it ('' when the source is not failing)."""
    if row.get("health") not in (SourceHealth.ERROR.value, SourceHealth.AUTH_FAILED.value):
        return ""
    error = " ".join(str(row.get("last_error") or "").split())
    if not error:
        return ""
    m = _CLASS_RE.match(error)
    if m is None:
        return error
    cls, rest = m.group(1), m.group(2).strip()
    key = _PROBLEM_KEYS.get(cls)
    if key and str(row.get("backend") or "").startswith("mcp:"):
        return _t(key, server=_server(row.get("backend")))
    return rest or error


def _code(exc: BaseException) -> str:
    for attr in ("code", "errno", "status_code"):
        value = getattr(exc, attr, None)
        if isinstance(value, bool) or value is None:
            continue
        if isinstance(value, int):
            return str(value)
        if isinstance(value, str) and _CODE_RE.fullmatch(value):
            return value
    return ""


def describe_error(exc: BaseException) -> str:
    """``<Class>: <message>``; for an exception with no message, its class, its code and its
    cause's class (``TimeoutError (code 110) from OSError``), never a body or a token."""
    message = str(exc).strip()
    if message:
        return f"{type(exc).__name__}: {message}"
    parts = [type(exc).__name__]
    code = _code(exc)
    if code:
        parts.append(f"(code {code})")
    cause = exc.__cause__ or exc.__context__
    if cause is not None and cause is not exc:
        parts.append(f"from {type(cause).__name__}")
        cause_code = _code(cause)
        if cause_code:
            parts.append(f"(code {cause_code})")
    return " ".join(parts)
