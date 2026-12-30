"""Helpers every Inbox source shares: the read-only tool gate, text matching, addresses.

- ``ToolGate``: every call a source makes to its backend (an MCP tool, a Web API method,
  a ``gh api`` endpoint, an IMAP command) passes ``check`` first. A name outside the
  source's ``READ_TOOLS`` is refused; a write is refused unless it is in the source's
  write list **and** the caller is inside ``allow_writes`` (only ``reply`` enters it).
  A gate with argument lists (``allowed_args``) lets a tool receive only the argument
  names on its list, and a tool without a list none at all, so a side-effecting argument
  (``email_read(markAs=...)``, extra recipients on a reply) never reaches the server; a
  gate built with ``require_args=True`` refuses to exist while any of its tools lacks a
  list. A gate without lists (IMAP, ``gh``, feeds: no argument dicts) checks tool names
  only. So ``pull``/``thread``/``find_sent`` cannot write, whatever a mapping or a bug
  asks for.
- ``normalize_text`` / ``matches_sent``: the comparison ``find_sent`` uses. Formatting is
  removed first (Slack mrkdwn and its ``<url|label>`` links, Markdown, HTML entities, mail
  quoting, "On ... wrote:" history and the signature), then whitespace is collapsed and
  case folded; two texts match when their first 80 characters are equal.
- ``Deadline``: one monotonic budget for a whole pull, so a serial chain of calls cannot
  add up past it; each call gets what is left of it, bounded only by the product's hang
  guard (``call_timeout``, ``mcp_stdio_client.MCP_HANG_S``): no source sets a tighter cap of
  its own, so a slow answer inside the budget is an answer, not a failure.
  ``operation_budget(seconds)`` sets the budget of a whole operation for every call made
  inside it, also outside a source's own pull (the runner's ``whoami``/``can_send``/pull/
  ``find_sent`` round, ``send``'s reply): ``call_timeout`` takes the nearer of the two ends.
  ``write_timeout()`` is a write's time: what is left of the operation, ``SendFailed`` (not
  sent) when nothing is. A source's budget is its
  ``pull_budget_s`` option (``DEFAULT_PULL_BUDGET_S``), which ``store.open_source`` caps at
  the source's interval, so one pull never runs past the next one's start.
- ``RateLimited``: the backend asked the source to slow down (an HTTP 429, Slack's
  ``ratelimited``, an MCP tool error saying so), with the seconds it asked for when it said
  (``retry_after``, from Retry-After). The runner waits at least that long, or backs off
  when no value came (``runner.backoff_delay``); ``rate_limit_from_text`` reads one from an
  error text, ``parse_retry_after`` from a header value.
- Address helpers for mail: ``parse_address``, ``domain_of``.
- MCP-backed sources (mail, Slack, calendar): ``mcp_client`` opens the server's client
  (each source caches its own), ``mcp_auth_error`` turns an expired-login text into
  ``SourceAuthError``.
- Sign-in hints for MCP-backed sources: ``auth_fix_for`` (from the server's own error text);
  ``signin_like`` / ``likely_signin_fix`` for failures that most likely mean an expired
  sign-in without saying so (an ``McpTimeout``: a server whose company sign-in expired often
  hangs), read from the server's own MCP configuration.

Key public symbols: ``ReadToolRefused``, ``ToolGate``, ``Deadline``, ``BudgetExhausted``,
``operation_budget``, ``call_timeout``, ``write_timeout``, ``normalize_text``, ``matches_sent``, ``strip_mail_quotes``, ``parse_address``,
``domain_of``, ``parse_time``, ``SourceUnavailable``, ``RateLimited``, ``rate_limit_from_text``,
``parse_retry_after``, ``DEFAULT_PULL_BUDGET_S``, ``auth_fix_for``, ``signin_like``,
``likely_signin_fix``, ``mcp_client``, ``mcp_auth_error``,
``source_text`` (the sources' card text in the app's language).
"""
from __future__ import annotations

import html
import logging
import re
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from email.utils import parseaddr, parsedate_to_datetime
from typing import Any, Iterator, Mapping, Optional

from core.mcp_stdio_client import MCP_HANG_S

logger = logging.getLogger(__name__)

MATCH_CHARS = 80
DEFAULT_PULL_BUDGET_S = 120.0   # one pull's time budget when the source's options set none


class ReadToolRefused(PermissionError):
    """A source tried a call outside its read list, or a write outside ``reply``."""


class SourceUnavailable(RuntimeError):
    """The source cannot work as configured (no server, no mapping, unreadable output)."""


class ItemUnreadable(SourceUnavailable):
    """One item cannot be read, and never will be as it is (a page larger than one reply of
    the reading tool): the item's own fault, not the source's. A caller stops trying it at
    once instead of counting tries."""


class BudgetExhausted(TimeoutError):
    """The operation's time budget (a pull's, a send's) ran out before every call was made."""


class RateLimited(SourceUnavailable):
    """The backend asked the source to slow down. ``retry_after`` is the seconds it asked
    for (its Retry-After), None when it did not say."""

    def __init__(self, message: str, retry_after: Optional[float] = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


def parse_retry_after(value: Any) -> Optional[float]:
    """A Retry-After value in seconds (``"30"``, ``30``, ``"1.5"``); None when it is absent,
    not a number or not positive. The HTTP-date form is not used by Slack and reads as None."""
    try:
        seconds = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return seconds if seconds > 0 and seconds == seconds and seconds != float("inf") else None


# "429" counts only as a status (``HTTP 429``, ``status: 429``, ``(429)``), never as a bare
# number in an id or a timestamp
_RATE_LIMIT = re.compile(r"rate[ _-]?limit|ratelimited|too many requests|(?:http|status|code)\D{0,5}429\b|\(429\)", re.I)
_RETRY_AFTER = re.compile(r"retry[ _-]?after\D{0,20}?(\d+(?:\.\d+)?)", re.I)


def rate_limit_from_text(text: str) -> Optional[RateLimited]:
    """A ``RateLimited`` when an error text says the backend rate-limited the call (an MCP
    server passing Slack's ``ratelimited`` / a 429 on), with the Retry-After seconds when
    the text names them; None otherwise. Callers check for an auth failure first: a text
    that says the login expired is that, whatever else it mentions."""
    if not text or not _RATE_LIMIT.search(text):
        return None
    found = _RETRY_AFTER.search(text)
    return RateLimited(" ".join(text.split())[:200], parse_retry_after(found.group(1)) if found else None)


# (gate token, tool) pairs the current task may write with; set only inside ToolGate.allow_writes.
_WRITES: ContextVar[frozenset] = ContextVar("inbox_source_writes", default=frozenset())


class ToolGate:
    """The fixed lists of what one source may call."""

    def __init__(
        self,
        source: str,
        read_tools: frozenset[str],
        write_tools: frozenset[str] = frozenset(),
        allowed_args: Optional[Mapping[str, frozenset[str]]] = None,
        *,
        require_args: bool = False,
    ) -> None:
        self.source = source
        self.read_tools = frozenset(read_tools)
        self.write_tools = frozenset(write_tools)
        self.allowed_args = dict(allowed_args or {})
        if require_args:
            missing = sorted((self.read_tools | self.write_tools) - set(self.allowed_args))
            if missing:
                raise ValueError(f"{source}: no argument list for {missing}")
        self._token = object()  # identifies this gate's write permissions; never reused

    def check(self, tool: str, args: Optional[Mapping[str, Any]] = None, *, write: bool = False) -> None:
        if write:
            if tool not in self.write_tools or (self._token, tool) not in _WRITES.get():
                raise ReadToolRefused(f"{self.source}: write {tool!r} refused outside reply")
        elif tool not in self.read_tools:
            raise ReadToolRefused(f"{self.source}: {tool!r} is not in READ_TOOLS")
        # A gate with argument lists refuses every argument of a tool it has no list for.
        allowed = self.allowed_args.get(tool, frozenset()) if self.allowed_args else None
        if allowed is not None:
            extra = set(args or ()) - allowed
            if extra:
                raise ReadToolRefused(f"{self.source}: {tool!r} refused with argument(s) {sorted(extra)}")

    @contextmanager
    def allow_writes(self, *tools: str) -> Iterator[None]:
        """Let the current task (and threads it starts with ``asyncio.to_thread``) make
        these writes until the block ends."""
        unknown = set(tools) - self.write_tools
        if unknown:
            raise ReadToolRefused(f"{self.source}: {sorted(unknown)} are not write tools")
        token = _WRITES.set(_WRITES.get() | {(self._token, t) for t in tools})
        try:
            yield
        finally:
            _WRITES.reset(token)


class Deadline:
    """A monotonic time budget shared by every call of one operation."""

    def __init__(self, seconds: float) -> None:
        self._end = time.monotonic() + max(seconds, 0.0)

    def remaining(self) -> float:
        return self._end - time.monotonic()

    def timeout(self, cap: float) -> float:
        left = self.remaining()
        if left <= 0:
            raise BudgetExhausted("the operation's time budget is spent")
        return min(cap, left)


#: the budget of the operation the current task runs in (``operation_budget``)
_OPERATION: ContextVar[Optional[Deadline]] = ContextVar("inbox_operation_deadline", default=None)


@contextmanager
def operation_budget(seconds: float) -> Iterator[Deadline]:
    """Every call made inside the block (and in the tasks and threads it starts) gets at
    most what is left of *seconds*, through ``call_timeout``."""
    deadline = Deadline(seconds)
    token = _OPERATION.set(deadline)
    try:
        yield deadline
    finally:
        _OPERATION.reset(token)


def call_timeout(deadline: Optional[Deadline] = None, cap: float = MCP_HANG_S) -> tuple[float, bool]:
    """The timeout for one call, and whether a budget (not *cap*) set it: what is left of
    the nearer of *deadline* (a source's pull) and the current ``operation_budget``. *cap*
    is the hang guard (a call with no answer in this long is hung), never a speed limit.
    ``BudgetExhausted`` when a budget is already spent. A call that times out on a
    budget-set timeout ends the pull as ``BudgetExhausted`` (keep what was collected), not
    as a failed pull."""
    ends = [d for d in (deadline, _OPERATION.get()) if d is not None]
    if not ends:
        return cap, False
    timeout = min(d.timeout(cap) for d in ends)
    return timeout, timeout < cap


def write_timeout() -> float:
    """The time a write (a reply) may take: what is left of the current operation's
    budget, the hang guard at most. ``SendFailed`` when nothing is left: the write is never
    sent, so it is safe to send again."""
    from core.messages.sources.base import SendFailed
    try:
        return call_timeout()[0]
    except BudgetExhausted as exc:
        raise SendFailed("not sent: the send's time ran out before the message went out") from exc


# ---------------------------------------------------------------------------
# Text normalisation for find_sent
# ---------------------------------------------------------------------------

_SLACK_LINK = re.compile(r"<((?:https?|mailto):[^>|]+)\|([^>]+)>")
_SLACK_BARE = re.compile(r"<((?:https?|mailto):[^>|]+)>")
_SLACK_USER = re.compile(r"<@([A-Z0-9]+)(?:\|[^>]*)?>")
_SLACK_CHANNEL = re.compile(r"<#([A-Z0-9]+)\|([^>]*)>")
_SLACK_SPECIAL = re.compile(r"<!(here|channel|everyone)(?:\|[^>]*)?>")
_MD_LINK = re.compile(r"\[([^\]]+)\]\((?:[^)]+)\)")
_HTML_TAG = re.compile(r"</?[A-Za-z][^>\n]{0,200}>")
_FENCE = re.compile(r"```")
_EMPHASIS = re.compile(r"(?<![\w*_~`])[*_~`]+|[*_~`]+(?![\w*_~`])")
_WS = re.compile(r"\s+")

# Lines that start the quoted history of a reply.
_QUOTE_HEADERS = (
    re.compile(r"^\s*On .{3,200}wrote:\s*$", re.I),
    re.compile(r"^\s*-{2,}\s*Original Message\s*-{2,}\s*$", re.I),
    re.compile(r"^\s*_{8,}\s*$"),  # Outlook's separator line
    re.compile(r"^\s*(在|于).{2,200}(写道|寫道)[:：]\s*$"),
    re.compile(r"^\s*-----\s*原始邮件\s*-----\s*$"),
)
_SIGNATURE = re.compile(r"^-- ?$")
# the sender may be on the same line or, in a text rendering of Outlook's header, the next
_FROM_LINE = re.compile(r"^\s*(From|发件人|寄件者)\s*[:：]", re.I)
_SENT_LINE = re.compile(r"^\s*(Sent|Date|发送时间|日期|寄件日期)\s*[:：]", re.I)


def strip_mail_quotes(text: str) -> str:
    """The new part of a mail body: before the quoted history and the signature, without
    ``>``-quoted lines."""
    kept: list[str] = []
    lines = (text or "").replace("\r\n", "\n").split("\n")
    for i, line in enumerate(lines):
        if _SIGNATURE.match(line) or any(p.match(line) for p in _QUOTE_HEADERS):
            break
        if _FROM_LINE.match(line) and any(_SENT_LINE.match(n) for n in lines[i + 1:i + 7]):
            break  # Outlook's header block of the quoted mail: From: ... Sent:/Date: ...
        if line.lstrip().startswith(">"):
            continue
        kept.append(line)
    return "\n".join(kept).strip()


def normalize_text(text: str) -> str:
    """Text without formatting, quoting or signature, whitespace collapsed, case folded."""
    t = html.unescape(strip_mail_quotes(text or ""))
    t = _SLACK_LINK.sub(r"\2", t)
    t = _SLACK_BARE.sub(r"\1", t)
    t = _SLACK_USER.sub(r"@\1", t)
    t = _SLACK_CHANNEL.sub(r"#\2", t)
    t = _SLACK_SPECIAL.sub(r"@\1", t)
    t = _MD_LINK.sub(r"\1", t)
    t = _HTML_TAG.sub(" ", t)
    t = _FENCE.sub(" ", t)
    t = _EMPHASIS.sub("", t)
    return _WS.sub(" ", t).strip().casefold()


def matches_sent(candidate: str, sent: str, chars: int = MATCH_CHARS) -> bool:
    """True when the two texts' first ``chars`` characters agree once formatting is gone."""
    want = normalize_text(sent)[:chars]
    return bool(want) and normalize_text(candidate)[:chars] == want


# ---------------------------------------------------------------------------
# Addresses and times
# ---------------------------------------------------------------------------


def parse_address(value: Any) -> tuple[str, str]:
    """``(name, address)`` from ``"Name <a@b>"``, a bare address, or a dict in the Graph
    (``{"emailAddress": {"name", "address"}}``), EWS (``{"Name", "EmailAddress"}``) or plain
    (``{"name", "address"|"email"}``) shape. The address is lower-cased; ``("", "")`` when
    nothing usable is there."""
    if isinstance(value, Mapping):
        inner = value.get("emailAddress") if isinstance(value.get("emailAddress"), Mapping) else value
        name = inner.get("name") or inner.get("Name") or inner.get("displayName") or ""
        addr = (
            inner.get("address") or inner.get("email") or inner.get("EmailAddress")
            or inner.get("emailAddress") or inner.get("smtp") or ""
        )
        if isinstance(addr, str) and "<" in addr:
            n2, addr = parseaddr(addr)
            name = name or n2
        return str(name).strip(), str(addr).strip().lower() if isinstance(addr, str) else ""
    if isinstance(value, str):
        name, addr = parseaddr(value)
        return name.strip(), addr.strip().lower()
    return "", ""


def parse_addresses(value: Any) -> list[tuple[str, str]]:
    """Every address in a list, a comma-separated header, or a single value."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        out = [parse_address(v) for v in value]
    elif isinstance(value, str) and "," in value:
        from email.utils import getaddresses

        out = [(n.strip(), a.strip().lower()) for n, a in getaddresses([value])]
    else:
        out = [parse_address(value)]
    return [(n, a) for n, a in out if a]


def domain_of(address: str) -> str:
    return address.rsplit("@", 1)[-1].lower() if "@" in address else ""


def parse_time(value: Any) -> Optional[datetime]:
    """An aware datetime from ISO-8601, an RFC 2822 date, a Slack ts or epoch seconds."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(float(value), tz=timezone.utc)
    text = str(value).strip()
    if re.fullmatch(r"\d{9,11}(\.\d+)?", text):
        return datetime.fromtimestamp(float(text), tz=timezone.utc)
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(text)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError, IndexError):
        return None


_HTTP_401 = re.compile(r"\b(?:http|status|code|error)\W{0,3}401\b", re.I)
# words of an expired Midway sign-in in an MCP server's own error (auth_fix_for)
_MIDWAY_WORDS = ("mwinit", "midway")
_AUTH_MARKERS = (
    "unauthorized", "unauthenticated", "not authenticated", "authentication failed",
    "invalid_auth", "not_authed", "token_expired", "token_revoked", "token expired",
    "expired token", "credentials have expired", "session expired", "login required",
    "please log in", "please login", *_MIDWAY_WORDS, "bad credentials", "re-authenticate",
)


def looks_like_auth_failure(text: str) -> bool:
    low = (text or "").lower()
    return any(marker in low for marker in _AUTH_MARKERS) or bool(_HTTP_401.search(low))


# What the sources tell the person on a channel's card (a fix, why it cannot send, where
# a reply goes), in the app's language (core/ui_language).
_TEXT_EN = {
    "mcp_mwinit": "Run mwinit -f; the Inbox then reads it again by itself",
    "mcp_relogin": 'Sign in to MCP server "{server}" again, then click Retry',
    "mcp_renew_env": 'Put a new {keys} in the MCP configuration of "{server}", then click Retry',
    "mcp_likely_signin": 'Most likely the sign-in of MCP server "{server}" expired. {fix}',
    "gh_install": "Install the GitHub CLI (gh) and run gh auth login",
    "gh_feed_only": ("This GitHub token cannot read notifications (a fine-grained PAT or a GitHub "
                     "App token), so only trends are shown; sign in with gh auth login (classic "
                     "login) to get @mentions and review requests"),
    "gh_review_thread": "{repo}#{number} review thread",
    "mail_tools_unreadable": ('Cannot read the tool list of MCP server "{server}" ({error}); '
                              "sending is off for now"),
    "mail_no_reply_tool": 'MCP server "{server}" has no email_reply tool: it can receive but not send',
    "mail_send_off": ('Sending is off: {env} of MCP server "{server}" is not true; set it to true '
                      "in its MCP config, then click Retry"),
    "mail_login": ("Enter the mail password again in the Inbox channel settings (an app password "
                   "for Gmail and similar), then click Retry"),
    "mail_no_smtp": ("No SMTP server is set: it can receive but not send; add SMTP in the channel "
                     "settings, then click Retry"),
    "slack_dm": "DM · {who}",
    "slack_thread": "#{channel} thread",
    "slack_self": "yourself",
    "slack_token": "Enter the Slack user token (xoxp-…) again in the Inbox channel settings, then click Retry",
}
_TEXT_ZH = {
    "mcp_mwinit": "运行 mwinit -f，之后 Inbox 会自己恢复读取",
    "mcp_relogin": "重新登录 MCP server「{server}」后点重试",
    "mcp_renew_env": "在 MCP server「{server}」的配置里换上新的 {keys} 后点重试",
    "mcp_likely_signin": "最可能是 MCP server「{server}」的登录过期了。{fix}",
    "gh_install": "安装 GitHub CLI（gh）并运行 gh auth login",
    "gh_feed_only": ("这个 GitHub token 读不了通知（fine-grained PAT 或 GitHub App token），只能看趋势；"
                     "用 gh auth login 换成经典登录后才能收到 @ 和 review 请求"),
    "gh_review_thread": "{repo}#{number} 的 review thread",
    "mail_tools_unreadable": "读不到 MCP server「{server}」的工具列表（{error}），先不能发送",
    "mail_no_reply_tool": "MCP server「{server}」没有 email_reply 工具，只能收不能发",
    "mail_send_off": "发送没开：MCP server「{server}」的 {env} 不是 true；在它的 MCP 配置里设成 true 后点重试",
    "mail_login": "在 Inbox 渠道设置里重新填邮箱密码（Gmail 等用应用专用密码）后点重试",
    "mail_no_smtp": "没填 SMTP 服务器，只能收不能发；在渠道设置里加上 SMTP 后点重试",
    "slack_dm": "私信 · {who}",
    "slack_thread": "#{channel} 的 thread",
    "slack_self": "自己",
    "slack_token": "在 Inbox 渠道设置里重新填 Slack user token（xoxp-…）后点重试",
}


def source_text(key: str, **fmt: object) -> str:
    """The sources' text *key* in the app's language, formatted with *fmt*."""
    from core.ui_language import text
    return text(_TEXT_EN, _TEXT_ZH, key, **fmt)


def auth_fix_for(text: str, server_id: str) -> str:
    """The action to show for an expired login of an MCP server. ``mwinit`` is named only
    when the server's own error names mwinit or Midway: how an MCP server signs in is its
    own, whatever SwarmAI's AWS account uses. Any other expired login: sign the MCP server
    in again."""
    low = (text or "").lower()
    if any(word in low for word in _MIDWAY_WORDS):
        return source_text("mcp_mwinit")
    return source_text("mcp_relogin", server=server_id)


async def mcp_client(server_id: str) -> Any:
    """The stdio client of MCP server *server_id*, opened off the event loop;
    ``SourceUnavailable`` when it cannot be started."""
    import asyncio

    from core.mcp_stdio_client import McpStdioClient, McpUnavailable
    try:
        return await asyncio.to_thread(McpStdioClient.from_server_id, server_id)
    except McpUnavailable as exc:
        raise SourceUnavailable(str(exc)) from exc


def mcp_auth_error(text: str, server_id: str) -> Any:
    """``SourceAuthError`` (with the fix to show) when *text* says the MCP server's login
    expired; else None."""
    if not looks_like_auth_failure(text):
        return None
    from core.messages.sources.base import SourceAuthError
    return SourceAuthError(f"MCP server {server_id}: login expired", fix=auth_fix_for(text, server_id))


def signin_like(exc: BaseException, text: str = "") -> bool:
    """A failure an expired sign-in of an MCP server most likely explains: an ``McpTimeout``
    in the exception or its cause chain (a server whose company sign-in expired often hangs
    instead of refusing), or an error text ``looks_like_auth_failure``."""
    from core.mcp_stdio_client import McpTimeout
    seen: set[int] = set()
    cur: Optional[BaseException] = exc
    while cur is not None and id(cur) not in seen and len(seen) < 8:
        if isinstance(cur, McpTimeout):
            return True
        seen.add(id(cur))
        cur = cur.__cause__ or cur.__context__
    return looks_like_auth_failure(text or str(exc))


# an env name that holds a credential the person renews by hand (shown by name, never its value)
_CREDENTIAL_ENV = re.compile(r"(TOKEN|COOKIE|SECRET|PASSWORD|PASSWD|API_?KEY|CREDENTIAL|SESSION)", re.I)


def _signs_in_with_midway(spec: Any) -> bool:
    """The server's own configuration says it signs in with Midway: its command's name, its
    args or its env (names and values; never shown) name it, or its command lives in a Builder Toolbox
    install (a ``.toolbox`` directory) on a machine with a Midway sign-in (``~/.midway``).
    ``.toolbox`` alone is a generic directory name, so it counts only with ``~/.midway``."""
    import shutil
    from pathlib import Path
    words = [Path(spec.command).name, *spec.args, *spec.env.keys(), *spec.env.values()]
    if any(w in str(part).lower() for part in words for w in _MIDWAY_WORDS):
        return True
    command = shutil.which(spec.command) or spec.command
    try:
        in_toolbox = ".toolbox" in Path(command).expanduser().parts
        return in_toolbox and (Path.home() / ".midway").is_dir()
    except (OSError, RuntimeError, ValueError):
        return False


def likely_signin_fix(server_id: str) -> str:
    """The line for an MCP-backed source whose pulls time out or look like a refused sign-in:
    the most likely cause is an expired sign-in of that server, and how to renew it, read from
    the server's own MCP configuration (``mcp_stdio_client.resolve_server``): run the Midway
    sign-in for a Midway-authenticated server, put in a new value of its credential env
    variable(s) when it has any (named, never shown), else sign the server in again.
    Blocking (reads the MCP configuration files): call it on the Inbox pool. Never raises."""
    renew = source_text("mcp_relogin", server=server_id)
    try:
        from core.mcp_stdio_client import resolve_server
        spec = resolve_server(server_id)
        if _signs_in_with_midway(spec):
            renew = source_text("mcp_mwinit")
        else:
            keys = sorted(k for k in spec.env if _CREDENTIAL_ENV.search(k))[:3]
            if keys:
                renew = source_text("mcp_renew_env", keys=", ".join(keys), server=server_id)
    except Exception as exc:  # noqa: BLE001 — no configuration to read: the general line
        logger.debug("inbox: MCP configuration of %s unreadable (%s)", server_id, type(exc).__name__)
    return source_text("mcp_likely_signin", server=server_id, fix=renew)[:300]
