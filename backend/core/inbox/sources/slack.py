"""The Slack source (``kind="slack"``): the person's DMs, mentions, threads and watched channels.

Design: ``docs/design/2026-11-20-inbox.md`` §4. Two backends, picked by ``SourceConfig.backend``:

- ``mcp:<server id>``: a Slack MCP server the person configured, called through
  ``core.mcp_stdio_client`` with the tool mapping of its server family. The mapping for
  the ``slack-mcp`` family ships here (``SlackMcpSource``); another family is a subclass
  with its own ``READ_TOOLS`` and calls, registered in ``MCP_FAMILIES``. The family is
  ``options["tool_family"]``, or the server id when it names a known family.
- ``slack-web``: the Slack Web API with the person's user token (``xoxp-``), read from the
  OS credential store under ``<source id>:user_token`` (``credentials.py``).

Pull, since the cursor:

1. DMs with new messages (``list_dms`` / ``conversations.list``). Each DM keeps its own
   position in the cursor, so a DM is never skipped past: DMs whose backend says they
   were active since their position are read, and DMs whose activity is unknown are read
   ``max_dms`` per pull, least recently checked first. A DM's history has no reply that stands
   in a thread, so one search for what was written to the person (``to:me``) finds those,
   under the colleague's own message too. One page of it, never more: Slack limits this account;
2. messages that mention the person (search for ``<@me>``);
3. new replies in threads the person took part in (search for the person's own messages of
   the last ``thread_lookback_days``, then each thread's replies). Those own messages are kept
   on ``own_recent``, whatever their age against the cursor (a search result lags behind
   posting): ``core.inbox.follow_up`` finds the answers to open items among them;
4. messages in ``options["watched_channels"]`` (names or ids), marked ``watched``.

Histories and searches are read page by page (``max_pages``), so a busy channel is not cut
at the first 100 messages; what is still beyond the last page is logged. Search results
lag behind posting, so the search legs look ``SEARCH_OVERLAP_S`` behind the cursor; repeats
are harmless (one item per external id ``<channel>:<ts>``). The whole pull shares one time
budget (``pull_budget_s``, within the runner's ``common.operation_budget``), and each call
waits for what is left of it (bounded only by the hang guard ``mcp_stdio_client.MCP_HANG_S``,
never a tighter cap: a slow search on a slow network is an answer); a post takes what is left
of the send's budget (``common.write_timeout``: refused unsent when nothing is). When the
pull's budget runs out (a call cut short by it included, ``budget_cut``) the pull
returns what it has, keeps its overall position and saves the DMs it finished. A rate limit
(the Web API's HTTP 429 or ``ratelimited``, a slack-mcp tool error saying it was rate
limited) ends the pull the same way, and the pull leaves it on ``self.rate_limited``
(``common.RateLimited``, with the Retry-After seconds when Slack sent them): the runner then
waits at least that long before the next pull of this source (``runner.pull_source``).

**A group is not a direct message.** ``is_direct`` is true for a 1:1 DM only (its id starts
with D); a group DM, though the backend lists it among the DMs, a channel or a room is
``is_group``. ``mentions_me`` is an @mention of the person by name (``<@id>`` in the text, or a
hit of the mention search whose text names no @here, @channel or user group instead).

``look(ref, external_id)`` reads one open item's conversation from its message on: its thread;
in a 1:1 DM, and for a group DM's message outside a thread, the DM since then with the replies
under the message; and the
person's own reactions on it, from the message as Slack returns it, else (slack-mcp) from the
read-only tool ``get_reactions`` when the server offers it, with the argument names its own
schema gives. Reactions that cannot be read are None, never "none"; a server that refuses the
sign-in for them, or cannot give them for ``REACTIONS_FAILS`` messages, is asked again after
``REACTIONS_RETRY_S``. A DM is read one page deep.

The cursor is ``{"v": 2, "ts": <newest ts>, "dm": {<dm id>: [<ts read up to>, <checked
at>]}}`` as JSON; a bare ts from an older pull is read as ``ts``.

``reply`` posts into the thread (``thread_ts``); a DM message outside a thread is answered
in the DM. The reply target of a channel (not a DM or group DM) is ``public``: every member
reads it, and Slack does not say on every backend whether the channel is private. A post Slack refuses for the token (expired, revoked) raises ``SendFailed`` with
the fix, so the send path marks the source ``auth_failed``.

Who is outside (``extra["external"]``, kept in the item's meta) is said by the conversation, when
a search hit's channel is externally shared or about to be (``is_ext_shared``,
``is_pending_ext_shared``: exact; what one hit says of a channel holds for its other messages of
this pull), and by the author's own workspace (``user_team`` / ``source_team``) when that is of
another company than the person's. "Shared" alone says nothing: a company-wide Slack shares its
channels among its own workspaces. A message's bare ``team`` is not the author's: slack-mcp puts
the workspace (T…) or the organisation (E…) of the *conversation* there, so it is not read. The
Web API does not document it as the author's either; there it is compared all the same, because
another company's id on a message means that company is in the conversation, whichever of the two
it names. A T… and an E… id cannot be compared, and two workspaces of one organisation are one
company: another id that may be a sister's or a stranger's is ``extra["maybe_external"]``, unless
the conversation is said not to be shared outside. When Slack says nothing, neither is set.

``post_to_self(text)`` posts into the person's own DM (the channel is their own user id,
from ``whoami``): the only message a Bot sends, to the person themself.

``own_messages_to(thread)``: for a thread in a 1:1 DM (the only place a reply reaches just
that one person), the person's own messages of the last ``history_days`` (30) in that DM,
for drafting in the person's voice; the other person's messages are dropped here. A
channel thread or a group DM gets none: its reply reaches others, so another
conversation's words must not be drafted into it. Identity comes from the backend: ``auth.test`` for the Web API; for slack-mcp,
which has no "who am I" tool, the author of the person's own latest message (search
``from:me``).

For automatic replies (``core.inbox.auto_reply``): ``who`` (users.info; slack-mcp's
``lookup_user``), ``place`` (conversations.info; ``get_channel``), ``since``, ``again``,
``own_public`` and ``taking_back`` / ``take_back`` (chat.delete; slack-mcp's ``delete_message``
gives a preview and a token, ``confirm_message`` deletes: the person sees that preview
first). What Slack does not say is None, never guessed: slack-mcp names no team (the mail domain of
the same company says it instead) and no guest. Its ``isShared`` is true too for what only the
company's own workspaces share, so where it is, ``place`` asks one search for that channel, whose
hit says ``is_ext_shared``; no hit of exactly that channel, or none that says it: unknown. A message with a file or a forwarded
message has ``extra["attached"]``: its text is not all it says.

Options: ``watched_channels``, ``tool_family`` (mcp), ``max_dms`` (50), ``max_threads``
(20), ``max_pages`` (5), ``thread_lookback_days`` (7), ``first_pull_hours`` (24),
``pull_budget_s`` (120), ``history_days`` (30).

Key public symbols: ``SlackMcpSource``, ``SlackWebSource``, ``MCP_FAMILIES``, ``create``.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Any, ClassVar, Optional
from urllib.parse import parse_qs, urlparse

from core.inbox.models import (
    Author,
    Identity,
    Look,
    Message,
    Place,
    PullResult,
    ReplyTarget,
    SendReceipt,
    SourceCategory,
    Thread,
    ThreadRef,
)
from core.inbox.sources.base import SendFailed, SourceAuthError, SourceConfig, register_source
from core.inbox.sources.common import (
    DEFAULT_PULL_BUDGET_S,
    BudgetExhausted,
    Deadline,
    RateLimited,
    SourceUnavailable,
    ToolGate,
    call_timeout,
    matches_sent,
    mcp_auth_error,
    mcp_client,
    parse_retry_after,
    rate_limit_from_text,
    source_text,
    write_timeout,
)

logger = logging.getLogger(__name__)

KIND = "slack"
REACTIONS_RETRY_S = 1800.0       # an MCP server whose reactions cannot be read is asked again after this
REACTIONS_FAILS = 3              # different messages in a row: the server's fault, not a message's
SEARCH_OVERLAP_S = 600.0
DM_THREADS = 5                   # threads of a 1:1 DM read besides its history
_PAGE = 100
_CHANNEL_ID = re.compile(r"^[CDG][A-Z0-9]{6,}$")
#: a message that calls everyone, or a user group: no mention of the person
_BROADCAST = re.compile(r"<!(?:here|channel|everyone)\b|<!subteam\^|(?<!\S)@(?:here|channel|everyone)\b")
_GROUP_DM_NAME = re.compile(r"\Ampdm-(.+?)(?:-\d+)?\Z")
_ARCHIVE_LINK = re.compile(r"\A(https://[^/\s]+)/archives/")


def _ts(value: Any) -> float:
    """A Slack timestamp as seconds: the numeric ``"1732080000.123456"`` form, or an ISO
    time (``get_messages`` of the slack-mcp family returns ``timestamp`` that way); 0 when
    it is neither."""
    try:
        return float(value)
    except (TypeError, ValueError):
        pass
    if isinstance(value, str) and value:
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return 0.0
        return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()
    return 0.0


_LINK_TS_RE = re.compile(r"/p(\d{10})(\d{6})(?![0-9])")


def _slack_ts(raw: dict) -> Optional[str]:
    """The message's own Slack ts (``seconds.micros``), which a thread reply must name:
    the numeric ``ts`` when the answer has one, else the one in its permalink
    (``…/p1732080000123456``), else its ISO ``timestamp`` turned into seconds (good for
    order and the cursor, not for replying)."""
    value = _first(raw, "ts", "messageTs", "message_ts")
    if value is not None:
        try:
            float(value)
            return str(value)
        except (TypeError, ValueError):
            pass
    link = raw.get("permalink")
    if isinstance(link, str):
        found = _LINK_TS_RE.search(link)
        if found:
            return f"{found.group(1)}.{found.group(2)}"
    seconds = _ts(_first(raw, "ts", "timestamp", "messageTs", "message_ts"))
    return f"{seconds:.6f}" if seconds > 0 else None


_WRAPPED_RE = re.compile(r"\A<slack-user-content(?:\s[^>]*)?>\n?((?:(?!</?slack-user-content).)*?)\n?</slack-user-content>\s*\Z", re.S)
_MARK = "\ue000"


def _plain_text(value: Any) -> str:
    """A message's own text. ``slack-mcp`` hands every text back as one
    ``<slack-user-content author=… ts=…>…</slack-user-content>`` block with each space
    of the body replaced by U+E000 (its marking of untrusted text): that block is undone
    here, so triage, drafts, the screen and the sent-reply match see what the person
    wrote. Inbox fences external text with its own nonce before any model reads it.
    Text that is not exactly one such block is returned as it came."""
    text = str(value or "")
    found = _WRAPPED_RE.match(text)
    if found is None:
        return text
    return found.group(1).replace(_MARK, " ")


def _first(d: dict, *names: str) -> Any:
    for name in names:
        value = d.get(name)
        if value not in (None, "", [], {}):
            return value
    return None


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _author_team(raw: dict) -> str:
    """The workspace of a message's author as Slack names it (``user_team``, then
    ``source_team``, or the user object's ``team_id``), '' when it says none. Never the bare
    ``team``, which may be the conversation's (module docstring)."""
    user = raw.get("user") if isinstance(raw.get("user"), dict) else {}
    return str(_first(raw, "user_team", "userTeam", "source_team", "sourceTeam")
               or _first(user, "team_id", "teamId", "team") or "")


def _handle(raw: dict) -> str:
    """The author's user name in the workspace, '' when the answer has none (a display name is
    not one, and an app may show any)."""
    if raw.get("bot_id") or raw.get("subtype") == "bot_message":
        return ""
    user = raw.get("user") if isinstance(raw.get("user"), dict) else {}
    profile = raw.get("user_profile") if isinstance(raw.get("user_profile"), dict) else {}
    return str(user.get("name") or raw.get("username") or profile.get("name") or "")


def _ext_shared(channel: dict) -> Optional[bool]:
    """Whether people of another company are, or are invited, in *channel*; None: it does not say."""
    now = _says(channel, "is_ext_shared", "isExtShared")
    soon = _says(channel, "is_pending_ext_shared", "isPendingExtShared")
    return True if now or soon else now


def _reactions_in(data: Any, depth: int = 3) -> Optional[list[dict]]:
    """The list under ``reactions`` in a Slack-shaped answer; None when it holds none."""
    if not isinstance(data, dict) or depth < 0:
        return None
    if isinstance(data.get("reactions"), list):
        return [r for r in data["reactions"] if isinstance(r, dict)]
    for value in data.values():
        found = _reactions_in(value, depth - 1)
        if found is not None:
            return found
    return None


def _reacted_by(reactions: list[dict], me: Identity) -> tuple[str, ...]:
    """The names of the reactions *me* put there."""
    out = []
    for r in reactions:
        users = _first(r, "users", "user", "userId", "user_id") or []
        users = users if isinstance(users, list) else [users]
        ids = [str((u.get("id") if isinstance(u, dict) else u) or "") for u in users]
        name = str(_first(r, "name", "emoji", "reaction") or "").strip(":")
        if name and any(i and me.is_me(i) for i in ids):
            out.append(name)
    return tuple(out)


#: mail providers anyone can have an address at: the same one says nothing of a company
_PUBLIC_MAIL = frozenset("""gmail.com googlemail.com outlook.com hotmail.com live.com msn.com yahoo.com icloud.com me.com
aol.com proton.me protonmail.com gmx.com gmx.de gmx.net web.de mail.com mail.ru yandex.ru yandex.com qq.com foxmail.com
163.com 126.com sina.com naver.com daum.net zoho.com""".split())


def _company(user: dict) -> str:
    """The company mail domain of a person; "" when there is none to tell."""
    _, at, domain = str(user.get("email") or (user.get("profile") or {}).get("email") or "").strip().lower().rpartition("@")
    return domain if at and domain not in _PUBLIC_MAIL else ""


def _says(d: dict, *names: str) -> Optional[bool]:
    """The first of *names* that is true or false in *d*; None: it says none."""
    return next((d[n] for n in names if isinstance(d.get(n), bool)), None)


def _attached(raw: dict) -> bool:
    """Whether the message carries more than its text: a file, a forwarded message. The preview
    of a link in the text is not more."""
    cards = [a for a in raw.get("attachments") or () if isinstance(a, dict)]
    return bool(raw.get("files") or raw.get("sharedMessages")
                or any(a.get("is_share") or not (a.get("from_url") or a.get("original_url")) for a in cards))


def _day_before(ts: float) -> str:
    """The day to put after ``after:`` in a search, which leaves that day itself out."""
    return (datetime.fromtimestamp(ts, tz=timezone.utc) - timedelta(days=1)).date().isoformat()


def _as_aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def messages_in(data: Any) -> list[dict]:
    """The message dicts in a Slack-shaped answer: a list, or a dict holding one under
    ``messages`` / ``matches`` / ``replies`` / ``results`` / ``items`` / ``data`` (nested,
    as in ``search.messages``), plus a thread's ``parent``/``root`` message."""
    if isinstance(data, list):
        return [d for d in data if isinstance(d, dict)]
    if not isinstance(data, dict):
        return []
    found: list[dict] = []
    for key in ("parent", "root", "parentMessage"):
        if isinstance(data.get(key), dict):
            found.append(data[key])
    for key in ("messages", "matches", "replies", "results", "items", "data"):
        value = data.get(key)
        if isinstance(value, list):
            return found + [d for d in value if isinstance(d, dict)]
        if isinstance(value, dict):
            inner = messages_in(value)
            if inner:
                return found + inner
    if not found and "ts" in data:
        return [data]
    return found


class _SlackSource:
    """Pull / thread / reply / find_sent over five backend operations the subclasses implement."""

    kind: ClassVar[str] = KIND
    category: ClassVar[SourceCategory] = SourceCategory.CONVERSATION
    READ_TOOLS: ClassVar[frozenset[str]] = frozenset()
    WRITE_TOOLS: ClassVar[frozenset[str]] = frozenset()
    ALLOWED_ARGS: ClassVar[dict[str, frozenset[str]]] = {}

    def __init__(self, config: SourceConfig) -> None:
        self.config = config
        opts = config.options or {}
        # every Slack backend passes argument dicts: each tool must have its argument list
        self._gate = ToolGate(f"slack:{config.id}", self.READ_TOOLS, self.WRITE_TOOLS, self.ALLOWED_ARGS, require_args=True)
        self._watched = [str(c).strip() for c in opts.get("watched_channels") or () if str(c).strip()]
        self._max_dms = int(opts.get("max_dms", 50))
        self._max_threads = int(opts.get("max_threads", 20))
        self._max_pages = max(1, int(opts.get("max_pages", 5)))
        self._thread_lookback_s = float(opts.get("thread_lookback_days", 7)) * 86400
        self._first_pull_s = float(opts.get("first_pull_hours", 24)) * 3600
        self._budget_s = float(opts.get("pull_budget_s", DEFAULT_PULL_BUDGET_S))
        self._history_s = float(opts.get("history_days", 30)) * 86400
        self._deadline: Optional[Deadline] = None
        self._me: Optional[Identity] = None
        self._me_id = ""
        #: the person's own workspace id, when the backend says it (``_auth``)
        self._team_id = ""
        #: the organisation (E…) that workspace belongs to; "": none; None: the backend does not say
        self._enterprise_id: Optional[str] = None
        #: channel -> whether it is externally shared, as far as a message's channel said so
        self._outside: dict[str, bool] = {}
        #: what the backend said about the conversations it named: their names, the other
        #: person of a 1:1 DM, which ids its DM list holds (1:1 and group)
        self._names: dict[str, str] = {}
        self._peers: dict[str, str] = {}
        self._dms: set[str] = set()
        #: the workspace's address, for a link to a message that came without one
        self._site = ""
        #: the person's own messages of the last ``thread_lookback_days`` (after a pull)
        self.own_recent: list[Message] = []
        #: the rate limit that ended the last pull early, None when it ran to the end
        self.rate_limited: Optional[RateLimited] = None
        #: why the last pull ended at its time budget before every read (the runner notes it)
        self.budget_cut: Optional[BudgetExhausted] = None

    # -- backend operations (subclasses) ------------------------------------

    async def _auth(self) -> tuple[str, str]:
        raise NotImplementedError

    async def _list_dms(self) -> list[tuple[str, Optional[float]]]:
        raise NotImplementedError

    async def _dm_peer(self, channel: str) -> Optional[tuple[str, str]]:
        """The other member of DM ``channel`` as ``(user id, name)`` (the name may be
        empty), or ``None`` when the backend does not list it."""
        return None

    async def _history_page(
        self, channel: str, oldest: float, latest: Optional[str], limit: int, *, with_replies: bool = False
    ) -> list[dict]:
        """At most ``limit`` messages of ``channel`` after ``oldest`` (and before ``latest``,
        a ts, when given), newest first."""
        raise NotImplementedError

    async def _search_page(self, query: str, count: int, page: int) -> list[dict]:
        raise NotImplementedError

    async def _replies(self, channel: str, thread_ts: str, oldest: Optional[str] = None) -> list[dict]:
        """A thread's messages; ``oldest`` (a ts): only from there on, where the backend can."""
        raise NotImplementedError

    async def _read_reactions(self, channel: str, ts: str, *, known: bool) -> Optional[list[dict]]:
        """The reactions on one message whose own answer (*known*: there was one) did not hold
        them; None: unknown."""
        return None

    async def _post(self, channel: str, text: str, thread_ts: Optional[str]) -> tuple[str, str]:
        raise NotImplementedError

    async def _resolve_channel(self, name: str) -> Optional[str]:
        return name

    async def _user(self, user_id: str) -> dict:
        """What the backend knows of a person; {} when it names nobody or somebody else."""
        raise NotImplementedError

    async def _channel(self, channel: str) -> dict:
        raise NotImplementedError

    async def taking_back(self, external_msg_id: str) -> tuple[str, str]:
        raise NotImplementedError

    async def take_back(self, external_msg_id: str, token: str) -> None:
        raise NotImplementedError

    def _know_dm(self, channel: str, peer: str, name: str) -> None:
        """Keep what the DM list says of a conversation."""
        if peer and channel.startswith("D"):
            self._peers[channel] = peer
        if name:
            self._names[channel] = name

    #: whether a message's bare ``team`` of another company says that somebody outside is there
    TEAM_TELLS: ClassVar[bool] = True

    def _my_company(self, team: str) -> Optional[bool]:
        """Whether the workspace or organisation *team* is of the person's own company; None:
        that cannot be told (nothing known of one of them, a T… beside an E…, or two workspaces
        while the person's is in an organisation)."""
        mine = {t for t in (self._team_id, self._enterprise_id) if t}
        if not team or not mine:
            return None
        if team in mine:
            return True
        same_kind = any(t[:1] == team[:1] for t in mine)
        if team.startswith("E"):
            return False if same_kind or self._enterprise_id == "" else None
        return False if same_kind and not self._enterprise_id else None

    def _from_outside(self, raw: dict) -> Optional[bool]:
        """Whether the author's workspace is of another company (module docstring); None: another
        workspace that may be of the same one. False: no sign of it."""
        author, bare = _author_team(raw), str(raw.get("team") or "")
        if not self._team_id:       # the person's own is unknown: the message's two, when it names both
            if not author or not bare or author == bare:
                return False
            return True if author[:1] == bare[:1] else None
        team = author or (bare if self.TEAM_TELLS else "")
        same = self._my_company(team)
        return None if team and same is None else same is False

    def _timeout(self) -> tuple[float, bool]:
        return call_timeout(self._deadline)

    async def _history(self, channel: str, oldest: float, *, with_replies: bool = False) -> list[dict]:
        """Every message of ``channel`` after ``oldest``, page by page (newest first)."""
        out: list[dict] = []
        seen: set[str] = set()
        latest: Optional[str] = None
        for _ in range(self._max_pages):
            batch = await self._history_page(channel, oldest, latest, _PAGE, with_replies=with_replies)
            fresh = [r for r in batch if str(_first(r, "ts", "timestamp") or "") not in seen]
            out.extend(fresh)
            seen.update(str(_first(r, "ts", "timestamp") or "") for r in fresh)
            stamps = [_ts(_first(r, "ts", "timestamp")) for r in batch if _ts(_first(r, "ts", "timestamp")) > 0]
            if len(batch) < _PAGE or not fresh or not stamps or min(stamps) <= oldest:
                return out
            latest = f"{min(stamps):.6f}"
        logger.warning(
            "slack source %s: there may be more than %d messages since the cursor in %s; older ones are not read this pull",
            self.config.id, self._max_pages * _PAGE, channel,
        )
        return out

    async def _search(self, query: str, after: float) -> list[dict]:
        """Search results newer than ``after``, page by page (sorted newest first)."""
        out: list[dict] = []
        for page in range(1, self._max_pages + 1):
            batch = await self._search_page(query, _PAGE, page)
            out.extend(batch)
            stamps = [_ts(_first(r, "ts", "timestamp")) for r in batch]
            if len(batch) < _PAGE or not stamps or min(stamps) <= after:
                return out
        logger.warning(
            "slack source %s: a search may have more than %d results since the cursor; older ones are not read",
            self.config.id, self._max_pages * _PAGE,
        )
        return out

    async def _written_to_me(self, after: float) -> list[dict]:
        """The newest messages in the person's DMs and group DMs, thread replies included: one
        search, one page (module docstring)."""
        hits = await self._search_page(f"to:me after:{_day_before(after)}", _PAGE, 1)
        stamps = [_ts(_first(r, "ts", "timestamp")) for r in hits]
        if len(hits) >= _PAGE and min(stamps) > after:
            logger.warning("slack source %s: more than %d direct messages since the last pull; replies in threads "
                           "older than those are not read", self.config.id, _PAGE)
        return hits

    # -- Source protocol ------------------------------------------------------

    async def whoami(self) -> Identity:
        if self._me is None:
            user_id, name = await self._auth()
            if not user_id:
                raise SourceUnavailable(f"{self.config.id}: Slack did not say who you are")
            self._me_id = user_id
            self._me = Identity(ids=frozenset({user_id} | ({name} if name else set())), display=name or user_id)
        return self._me

    async def can_send(self) -> bool:
        await self.whoami()
        return True

    @staticmethod
    def _read_cursor(cursor: Optional[str]) -> tuple[Optional[float], dict[str, list]]:
        if not cursor:
            return None, {}
        if cursor.lstrip().startswith("{"):
            try:
                data = json.loads(cursor)
            except ValueError:
                return None, {}
            dms = {str(k): list(v) for k, v in (data.get("dm") or {}).items() if isinstance(v, (list, tuple)) and len(v) == 2}
            return (_ts(data.get("ts")) or None), dms
        return (_ts(cursor) or None), {}

    async def pull(self, cursor: Optional[str]) -> PullResult:
        await self.whoami()
        since_old, dm_state = self._read_cursor(cursor)
        since = since_old or time.time() - self._first_pull_s
        collected: dict[str, Message] = {}
        complete = True
        self.rate_limited = None
        self._deadline = Deadline(self._budget_s)
        own: dict[str, Message] = {}
        try:
            dms = await self._list_dms()
            listed = self._dms = {d for d, _ in dms}
            dm_state = {d: v for d, v in dm_state.items() if d in listed}
            for d in listed:
                dm_state.setdefault(d, [f"{since:.6f}", 0.0])  # a DM first seen keeps this position
            known = sorted(((d, l) for d, l in dms if l is not None), key=lambda x: x[1], reverse=True)
            to_read = [d for d, latest in known if latest > _ts(dm_state[d][0])]
            unknown = [d for d, l in dms if l is None]
            unknown.sort(key=lambda d: float(dm_state[d][1] or 0.0))
            to_read += unknown[: self._max_dms]
            for channel in to_read:
                dm_since = _ts(dm_state[channel][0])
                newest = dm_since
                for raw in await self._history(channel, dm_since):
                    m = self._collect(collected, raw, channel, dm_since, is_dm=True)
                    if m is not None:
                        newest = max(newest, _ts(m.extra.get("ts")))
                dm_state[channel] = [f"{newest:.6f}", time.time()]

            search_since = since - SEARCH_OVERLAP_S
            for raw in await self._written_to_me(search_since):
                self._collect(collected, raw, None, search_since)

            for raw in await self._search(f"<@{self._me_id}>", search_since):
                self._collect(collected, raw, None, search_since, mention=True)

            after = _day_before(since - self._thread_lookback_s)
            threads: list[tuple[str, str]] = []
            for raw in await self._search(f"from:<@{self._me_id}> after:{after}", since - self._thread_lookback_s):
                m = self._to_message(raw, None)
                if m is not None and self._me.is_me(m.author_id):
                    own[m.external_id] = m
                key = self._thread_of(raw)
                if key and key not in threads:
                    threads.append(key)
            for channel, thread_ts in threads[: self._max_threads]:
                for raw in await self._replies(channel, thread_ts):
                    self._collect(collected, raw, channel, since)

            for name in self._watched:
                channel = await self._resolve_channel(name)
                if not channel:
                    logger.warning("slack source %s: watched channel %r not found", self.config.id, name)
                    continue
                for raw in await self._history(channel, since, with_replies=True):
                    self._collect(collected, raw, channel, since, watched=True)
        except BudgetExhausted as exc:
            complete = False
            self.budget_cut = exc
            logger.warning("slack source %s: pull budget of %.0fs spent; keeping the old position", self.config.id, self._budget_s)
        except RateLimited as exc:
            complete = False
            self.rate_limited = exc
            logger.warning("slack source %s: rate limited by Slack (retry after %s s); keeping the old position",
                           self.config.id, exc.retry_after if exc.retry_after is not None else "?")
        finally:
            self._deadline = None
        messages = tuple(sorted(map(self._known_outside, collected.values()), key=lambda m: m.received_at))
        own.update((m.external_id, m) for m in messages if self._me.is_me(m.author_id))
        self.own_recent = sorted(own.values(), key=lambda m: m.received_at)
        newest_all = max([since] + [_ts(m.extra.get("ts")) for m in messages])
        position = newest_all if complete else since_old
        out = {"v": 2, "ts": f"{position:.6f}" if position else None, "dm": dm_state}
        return PullResult(messages, json.dumps(out, sort_keys=True))

    def _known_outside(self, m: Message) -> Message:
        """*m* with what any hit of this pull said of its channel, also one read after it."""
        shared = self._outside.get(str(m.thread.data.get("channel") or ""))
        if shared is None:
            return m
        external = m.extra["external"] or shared
        return replace(m, extra={**m.extra, "external": external, "maybe_external": False})

    async def thread(self, ref: ThreadRef) -> Thread:
        messages = await self._thread_messages(ref, time.time() - 7 * 86400)
        return Thread(ref=ref, messages=messages, target=await self._target(ref, messages))

    async def look(self, ref: ThreadRef, external_id: str) -> Look:
        """The item's conversation from its message on, and the person's reactions on it
        (module docstring)."""
        me = await self.whoami()
        channel, thread_ts = self._ref_parts(ref)
        ts = external_id.partition(":")[2]
        raws = await self._replies(channel, thread_ts, oldest=ts) if thread_ts else []
        if not thread_ts or channel.startswith("D"):    # a 1:1 DM is one talk, threads or not
            raws = [*raws, *await self._history_page(channel, _ts(ts) - 1, None, _PAGE)]
        raw = next((r for r in raws if _slack_ts(r) == ts), None)
        if not thread_ts and raw is not None and _first(raw, "reply_count", "replyCount"):
            raws = [*raws, *await self._replies(channel, ts)]
        found = _reactions_in(raw, 0) if raw is not None else None
        if found is None:
            found = await self._read_reactions(channel, ts, known=raw is not None)
        out: dict[str, Message] = {}
        for r in raws:
            m = self._to_message(r, channel)
            if m is not None and _ts(m.extra.get("ts")) >= _ts(ts):
                out.setdefault(m.external_id, m)
        return Look(messages=tuple(sorted(out.values(), key=lambda m: m.received_at)),
                    reactions=None if found is None else _reacted_by(found, me))

    def facts_of(self, msg: Message) -> Message:
        """A stored message by today's rules (an older version took a group DM for a direct
        message); call it after ``whoami``."""
        channel = str(msg.thread.data.get("channel") or "")
        direct = channel.startswith("D")
        return replace(msg, is_direct=direct, is_group=not direct,
                       mentions_me=self._mentioned(msg.text, msg.mentions_me),
                       extra={**msg.extra, **self._about(channel, "")})

    async def reply(self, ref: ThreadRef, text: str) -> SendReceipt:
        channel, thread_ts = self._ref_parts(ref)
        ts, url = await self._post(channel, text, thread_ts)
        return SendReceipt(
            external_msg_id=f"{channel}:{ts}" if ts else "",
            url=url,
            sent_at=datetime.fromtimestamp(_ts(ts), tz=timezone.utc) if ts else datetime.now(timezone.utc),
        )

    async def post_to_self(self, text: str) -> SendReceipt:
        """Post *text* to the person's own direct message: the channel is the Slack user id
        ``whoami`` found, never an argument. A Bot's notice to the person goes only here
        (``core.inbox.bot_input``, design 2026-11-27-bots §8.3). A post Slack refuses raises
        ``SendFailed``."""
        await self.whoami()
        if not self._me_id:
            raise SendFailed("Slack did not say who you are")
        ts, url = await self._post(self._me_id, text, None)
        return SendReceipt(
            external_msg_id=f"{self._me_id}:{ts}" if ts else "",
            url=url,
            sent_at=datetime.fromtimestamp(_ts(ts), tz=timezone.utc) if ts else datetime.now(timezone.utc),
        )

    async def find_sent(self, ref: ThreadRef, after: datetime, text: str) -> Optional[SendReceipt]:
        me = await self.whoami()
        after = _as_aware(after)
        for m in await self._thread_messages(ref, after.timestamp()):
            if me.is_me(m.author_id) and m.received_at > after and matches_sent(m.text, text):
                return SendReceipt(external_msg_id=m.external_id, url=m.url, sent_at=m.received_at)
        return None

    async def own_messages_to(self, thread: Thread, limit: int = 10) -> list[Message]:
        """The person's own latest messages in the 1:1 DM ``thread`` is in, oldest first;
        none for a channel thread or a group DM (a reply there reaches others). Only the
        person's messages: the other side's are dropped."""
        me = await self.whoami()
        channel, _thread_ts = self._ref_parts(thread.ref)
        if not channel.startswith("D") or not limit:
            return []
        own = [m for m in (self._to_message(raw, channel, is_dm=True)
                           for raw in await self._history(channel, time.time() - self._history_s))
               if m is not None and me.is_me(m.author_id)]
        own.sort(key=lambda m: m.received_at)
        return own[-int(limit):]

    # -- what an automatic reply asks (core.inbox.auto_reply) -------------------

    async def who(self, author_id: str) -> Author:
        await self.whoami()
        user = await self._user(author_id)
        if not user:
            return Author(id=author_id)
        team = str(_first(user, "team_id", "teamId", "team") or "")
        same = self._my_company(team)
        org = user.get("enterprise_user") if isinstance(user.get("enterprise_user"), dict) else {}
        if same is None and org:
            same = self._my_company(str(org.get("enterprise_id") or ""))
        if not team and _company(user):
            # slack-mcp names no team: the mail address of the same company says it instead
            mine = _company(user if author_id == self._me_id else await self._user(self._me_id))
            same = True if mine == _company(user) else None
        if _says(user, "is_stranger", "isStranger"):
            same = False
        guest = [_says(user, a, b) for a, b in (("is_restricted", "isRestricted"),
                                                ("is_ultra_restricted", "isUltraRestricted"))]
        return Author(id=author_id, handle=str(user.get("name") or ""),
                      name=str(_first(user, "real_name", "realName", "display_name", "displayName") or ""),
                      same_workspace=same, is_bot=_says(user, "is_bot", "isBot"),
                      is_guest=True if True in guest else None if None in guest else False)

    async def place(self, ref: ThreadRef) -> Place:
        channel, _ = self._ref_parts(ref)
        info = await self._channel(channel)
        shared, marked = _ext_shared(info), _says(info, "is_shared", "isShared")
        if shared is None and marked is False:
            shared = False
        elif shared is None and marked and not channel.startswith("D"):
            # it may be shared only among the company's own workspaces. (Who is in a 1:1 DM is
            # its sender, asked for apart: no search for one)
            shared = await self._shared_outside(channel, str(info.get("name") or ""))
        private = _says(info, "is_private", "isPrivate")
        return Place(shared=shared,
                     public=channel.startswith("C") and private is False)

    async def _shared_outside(self, channel: str, name: str) -> Optional[bool]:
        """Whether people outside the company are in *channel*, where ``_channel`` does not say."""
        return None

    async def since(self, ref: ThreadRef, after: datetime) -> tuple[Message, ...]:
        after = _as_aware(after)
        channel, thread_ts = self._ref_parts(ref)
        found = {} if channel.startswith("D") and not thread_ts else {
            m.external_id: m for m in await self._thread_messages(ref, after.timestamp())}
        if channel.startswith("D"):         # a 1:1 DM is one talk, threads or not
            found = {**await self._whole_dm(channel, after.timestamp()), **found}
        return tuple(sorted((m for m in found.values() if m.received_at >= after), key=lambda m: m.received_at))

    async def _whole_dm(self, channel: str, after: float) -> dict[str, Message]:
        """A 1:1 DM with what was said in its threads. Where the history does not bring all replies,
        those of the threads somebody wrote in during the last day are read, the latest ``DM_THREADS``."""
        await self.whoami()
        raws = await self._history(channel, after, with_replies=True)
        read: dict[str, float] = {}     # thread -> its newest reply the history brought (one also
        for r in raws:                  # sent to the channel comes alone: the others are still to read)
            under = str(_first(r, "thread_ts", "threadTs") or "")
            if under and under != _slack_ts(r):
                read[under] = max(read.get(under, 0.0), _ts(_slack_ts(r)))
        last = {_slack_ts(r): _ts(_first(r, "latest_reply", "latestReply")) for r in raws}
        lively = [t for t in sorted(last, key=lambda t: -last[t]) if t and last[t] > max(time.time() - 86_400, read.get(t, 0.0))]
        for ts in lively[:DM_THREADS]:
            raws = [*raws, *await self._replies(channel, ts)]
        out: dict[str, Message] = {}
        for m in (self._to_message(r, channel, is_dm=True) for r in raws):
            if m is not None:
                out.setdefault(m.external_id, m)
        return out

    async def again(self, ref: ThreadRef, external_id: str) -> Optional[Message]:
        await self.whoami()
        channel, thread_ts = self._ref_parts(ref)
        ts = external_id.partition(":")[2]
        raws = (await self._replies(channel, thread_ts, oldest=ts) if thread_ts
                else await self._history_page(channel, _ts(ts) - 1, f"{_ts(ts) + 1:.6f}", _PAGE))
        return next((m for m in (self._to_message(r, channel) for r in raws)
                     if m is not None and m.external_id == external_id), None)

    async def own_public(self, words: str, limit: int = 5) -> list[Message]:
        me = await self.whoami()
        # plain words only: the search's own operators (from:, in:) are never taken from a message
        plain = " ".join(re.findall(r"\w+", words))
        if not plain:
            return []
        out = []
        for raw in await self._search_page(f"from:<@{self._me_id}> {plain}", 20, 1):
            channel = raw.get("channel") if isinstance(raw.get("channel"), dict) else {}
            if (_says(channel, "is_private", "isPrivate") is not False or not str(channel.get("id") or "").startswith("C")
                    or channel.get("is_im") or channel.get("is_mpim") or _ext_shared(channel)):
                continue
            m = self._to_message(raw, None)
            if m is not None and me.is_me(m.author_id):
                out.append(m)
        return out[:limit]

    async def close(self) -> None:
        return None

    # -- helpers ---------------------------------------------------------------

    @staticmethod
    def _ref_parts(ref: ThreadRef) -> tuple[str, Optional[str]]:
        channel = str(ref.data.get("channel") or "")
        if not channel:
            raise SendFailed("the thread reference names no channel")
        thread_ts = ref.data.get("thread_ts")
        return channel, (str(thread_ts) if thread_ts else None)

    async def _thread_messages(self, ref: ThreadRef, oldest: float) -> tuple[Message, ...]:
        await self.whoami()
        channel, thread_ts = self._ref_parts(ref)
        raws = await self._replies(channel, thread_ts) if thread_ts else await self._history(channel, oldest)
        out: dict[str, Message] = {}
        for raw in raws:
            m = self._to_message(raw, channel, is_dm=channel.startswith("D"))
            if m is not None:
                out.setdefault(m.external_id, m)
        return tuple(sorted(out.values(), key=lambda m: m.received_at))

    async def _target(self, ref: ThreadRef, messages: tuple[Message, ...]) -> ReplyTarget:
        me = await self.whoami()
        channel, thread_ts = self._ref_parts(ref)
        others = [m.author_name for m in messages if not me.is_me(m.author_id) and m.author_name]
        channel_name = next((m.extra.get("channel_name") for m in messages if m.extra.get("channel_name")), "")
        group_dm = next((m for m in messages if m.extra.get("group_dm")), None)
        # by what Slack says of the conversation, never by its name: a channel can be called anything
        direct = channel.startswith("D") or any(m.extra.get("listed_dm") for m in messages)
        if channel.startswith("D"):
            who = others[-1] if others else await self._dm_peer_label(channel, me)
            label = source_text("slack_dm", who=who)
        elif group_dm is not None and channel_name:
            label = source_text("slack_dm", who=channel_name)
        else:
            label = source_text("slack_thread", channel=channel_name or channel)
        recipient = f"{channel}:{thread_ts}" if thread_ts else channel
        # a reply in a channel reaches every member, and Slack does not say on every
        # backend whether the channel is private: a channel counts as public (the safe
        # side, as an unknown recipient counts as outside); a DM or group DM does not
        return ReplyTarget(label=label, recipients=(recipient,), public=not direct)

    async def _dm_peer_label(self, channel: str, me: Identity) -> str:
        """Who a DM whose messages are all the person's own goes to: 自己 for the person's
        own DM ("yourself" in the app's language), else the member the backend lists, else the
        channel id."""
        peer = await self._dm_peer(channel)
        if peer is None:
            return channel
        user_id, name = peer
        if user_id and me.is_me(user_id):
            return source_text("slack_self")
        return name or user_id or channel

    def _thread_of(self, raw: dict) -> Optional[tuple[str, str]]:
        channel = raw.get("channel")
        channel_id = channel.get("id") if isinstance(channel, dict) else channel
        channel_id = channel_id or _first(raw, "channel_id", "channelId")
        thread_ts = _first(raw, "thread_ts", "threadTs") or self._thread_ts_from_link(raw) or _first(raw, "ts")
        if not channel_id or not thread_ts:
            return None
        return str(channel_id), str(thread_ts)

    @staticmethod
    def _thread_ts_from_link(raw: dict) -> Optional[str]:
        link = raw.get("permalink") or ""
        if not isinstance(link, str) or "thread_ts" not in link:
            return None
        values = parse_qs(urlparse(link).query).get("thread_ts")
        return values[0] if values else None

    def _mentioned(self, text: str, searched: bool) -> bool:
        """Whether *text* names the person. *searched*: the mention search found it (its text
        may show the name instead of the id), which counts unless the text calls everyone or a
        user group."""
        if self._me_id and re.search(rf"<@{re.escape(self._me_id)}(?:\|[^>]*)?>", text or ""):
            return True
        return searched and not _BROADCAST.search(text or "")

    def _about(self, channel: str, name: str, group_dm: bool = False) -> dict:
        """What is known of a conversation, for a message's ``extra``: its name as people read
        it (a group DM's is its members, without the person), whether it is a group DM, and the
        other person's id of a 1:1 DM."""
        name = name or self._names.get(channel, "")
        if channel.startswith("D"):
            peer = self._peers.get(channel) or (name if re.fullmatch(r"[UW][A-Z0-9]{2,}", name) else "")
            return {"channel_name": "" if peer == name else name, "group_dm": False, "peer": peer}
        found = _GROUP_DM_NAME.match(name)
        if found:
            me = self._me.ids if self._me else frozenset()
            name = ", ".join(h for h in found.group(1).split("--") if h and h not in me)
        listed = bool(group_dm or channel in self._dms)
        return {"channel_name": name, "group_dm": listed or bool(found), "listed_dm": listed}

    def _link(self, raw: dict, channel: str, ts: str) -> str:
        link = str(raw.get("permalink") or "")
        found = _ARCHIVE_LINK.match(link)
        if found:
            self._site = self._site or found.group(1)
        return link or (f"{self._site}/archives/{channel}/p{ts.replace('.', '')}" if self._site else "")

    def _to_message(self, raw: dict, channel_hint: Optional[str], *, is_dm: bool = False) -> Optional[Message]:
        """*is_dm*: the backend's DM list holds the conversation (1:1 or a group DM)."""
        ts = _slack_ts(raw)
        channel = raw.get("channel")
        channel_name = ""
        shared: Optional[bool] = True if raw.get("is_ext_shared_channel") else None
        one_to_one = bool(raw.get("is_im"))
        if isinstance(channel, dict):
            channel_name = str(channel.get("name") or "")
            one_to_one = one_to_one or bool(channel.get("is_im"))
            is_dm = is_dm or one_to_one or bool(channel.get("is_mpim"))
            shared = shared or _ext_shared(channel)
            channel = channel.get("id")
        channel = channel or _first(raw, "channel_id", "channelId") or channel_hint
        channel_name = channel_name or str(_first(raw, "channel_name", "channelName") or "")
        if not ts or not channel or _ts(ts) <= 0:
            return None
        ts, channel = str(ts), str(channel)
        if shared is not None:
            self._outside[channel] = shared
        shared = self._outside.get(channel)
        other = self._from_outside(raw)
        user = raw.get("user")
        user_name = ""
        is_bot = bool(raw.get("bot_id")) or raw.get("subtype") == "bot_message"
        if isinstance(user, dict):
            # Slack Web API keys and slack-mcp's camelCase ones (an app's user has an empty
            # ``name`` and only ``realName``)
            user_name = str(_first(user, "real_name", "realName", "display_name", "displayName", "name") or "")
            is_bot = is_bot or bool(user.get("is_bot") or user.get("isBot"))
            user = user.get("id")
        user_id = str(user or _first(raw, "user_id", "userId", "bot_id") or "")
        profile = raw.get("user_profile") if isinstance(raw.get("user_profile"), dict) else {}
        user_name = user_name or str(
            _first(raw, "user_name", "userName", "real_name", "realName", "username", "display_name", "author")
            or _first(profile, "real_name", "display_name", "name")
            or user_id
        )
        text = _plain_text(raw.get("text"))
        if channel_name:
            self._names.setdefault(channel, channel_name)
        one_to_one = one_to_one or channel.startswith("D")
        is_dm = is_dm or one_to_one or channel in self._dms
        thread_ts = _first(raw, "thread_ts", "threadTs") or self._thread_ts_from_link(raw)
        thread_ts = str(thread_ts) if thread_ts else None
        ref = ThreadRef(KIND, {"channel": channel, "thread_ts": thread_ts or (None if is_dm else ts)})
        return Message(
            external_id=f"{channel}:{ts}",
            thread=ref,
            author_id=user_id,
            author_name=user_name,
            received_at=datetime.fromtimestamp(_ts(ts), tz=timezone.utc),
            text=text,
            url=self._link(raw, channel, ts),
            is_direct=one_to_one,
            is_group=not one_to_one,
            mentions_me=self._mentioned(text, False),
            is_bot=is_bot,
            extra={"ts": ts, "thread_ts": thread_ts, "attached": _attached(raw), "handle": "" if is_bot else _handle(raw),
                   "external": bool(shared or other), "maybe_external": other is None and shared is None,
                   **self._about(channel, channel_name, is_dm and not one_to_one)},
        )

    def _collect(
        self,
        collected: dict[str, Message],
        raw: dict,
        channel_hint: Optional[str],
        after: float,
        *,
        is_dm: bool = False,
        mention: bool = False,
        watched: bool = False,
    ) -> Optional[Message]:
        m = self._to_message(raw, channel_hint, is_dm=is_dm)
        if m is None or _ts(m.extra.get("ts")) <= after:
            return None
        if mention or watched:
            m = replace(m, mentions_me=self._mentioned(m.text, mention), watched=m.watched or watched)
        old = collected.get(m.external_id)
        if old is not None:
            m = replace(
                old,
                is_direct=old.is_direct or m.is_direct,
                is_group=old.is_group and m.is_group,
                mentions_me=old.mentions_me or m.mentions_me,
                watched=old.watched or m.watched,
                url=old.url or m.url,
                extra={**old.extra, "external": old.extra["external"] or m.extra["external"],
                       "maybe_external": old.extra["maybe_external"] or m.extra["maybe_external"]},
            )
        collected[m.external_id] = m
        return m


# ---------------------------------------------------------------------------
# Backend: a Slack MCP server of the slack-mcp family
# ---------------------------------------------------------------------------


#: per MCP server: ``get_reactions``' own names of (channel, message ts), () while it cannot be
#: used, and until when that is not tried again (monotonic; this process)
_reaction_args: dict[str, tuple[tuple[str, ...], float]] = {}
#: per MCP server: the messages whose reactions could not be read since the last that could
_reaction_fails: dict[str, set[str]] = {}


class SlackMcpSource(_SlackSource):
    """The ``slack-mcp`` tool mapping: search, list_dms, get_messages, get_thread,
    get_reactions (when the server has it), post_message."""

    FAMILY: ClassVar[str] = "slack-mcp"
    TEAM_TELLS: ClassVar[bool] = False      # it is the conversation's, at random a T… or an E…
    READ_TOOLS: ClassVar[frozenset[str]] = frozenset({
        "search", "list_dms", "get_messages", "get_thread", "get_reactions", "lookup_user", "get_channel"})
    OPTIONAL_TOOLS: ClassVar[frozenset[str]] = frozenset({"get_reactions", "lookup_user", "get_channel"})
    WRITE_TOOLS: ClassVar[frozenset[str]] = frozenset({"post_message", "delete_message", "confirm_message"})
    ALLOWED_ARGS: ClassVar[dict[str, frozenset[str]]] = {
        "search": frozenset({"query", "sort", "sort_dir", "count", "scope", "page"}),
        "list_dms": frozenset({"limit"}),
        "get_messages": frozenset({"channel", "since", "until", "limit", "includeThreadReplies", "maxThreadsToFetch"}),
        "get_thread": frozenset({"channel", "threadTs", "limit"}),
        "get_reactions": frozenset({"channel", "channelId", "channel_id",
                                    "timestamp", "ts", "messageTs", "message_ts"}),
        "lookup_user": frozenset({"query"}),
        "get_channel": frozenset({"channel"}),
        "post_message": frozenset({"channel", "text", "asUser", "replyTo", "reply_broadcast"}),
        "delete_message": frozenset({"channel", "messageTs"}),
        "confirm_message": frozenset({"token"}),
    }

    def __init__(self, config: SourceConfig, *, client: Any = None) -> None:
        super().__init__(config)
        self.server_id = config.backend.split(":", 1)[1] if config.backend.startswith("mcp:") else config.backend
        self._client = client

    async def _get_client(self) -> Any:
        if self._client is None:
            self._client = await mcp_client(self.server_id)
        return self._client

    def _auth_error(self, text: str) -> Optional[SourceAuthError]:
        return mcp_auth_error(text, self.server_id)

    async def _call(self, tool: str, args: dict, *, write: bool = False) -> Any:
        from core.mcp_stdio_client import McpError, McpTimeout, McpToolError, parse_tool_result

        self._gate.check(tool, args, write=write)
        client = await self._get_client()
        timeout, by_budget = self._timeout()
        try:
            result = await client.call_tool(tool, args, timeout=timeout)
        except McpTimeout as exc:
            if by_budget:
                raise BudgetExhausted(f"{tool} cut short by the time budget") from exc
            raise
        except McpToolError as exc:
            raise (self._auth_error(str(exc)) or rate_limit_from_text(str(exc))
                   or SourceUnavailable(f"{tool}: {exc}")) from exc
        except McpError as exc:
            detail = f"{exc}\n{getattr(client, 'stderr_tail', '')}"
            raise (self._auth_error(detail) or rate_limit_from_text(str(exc))
                   or SourceUnavailable(f"{tool}: {exc}")) from exc
        data = parse_tool_result(result)
        if isinstance(data, str):
            # Not JSON: reading it as "no messages" would move the cursor past real ones.
            raise SourceUnavailable(f"{tool}: the answer is not in a shape the {self.FAMILY} mapping reads")
        return data

    async def _auth(self) -> tuple[str, str]:
        data = await self._call(
            "search", {"query": "from:me", "sort": "timestamp", "sort_dir": "desc", "count": 1, "scope": "messages"}
        )
        for raw in messages_in(data):
            self._team_id = self._team_id or _author_team(raw)    # the person's own message
            user = raw.get("user")
            if isinstance(user, dict):
                return str(user.get("id") or ""), str(_first(user, "name", "display_name", "real_name") or "")
            if user or raw.get("user_id") or raw.get("userId"):
                return str(user or raw.get("user_id") or raw.get("userId")), str(
                    _first(raw, "username", "user_name", "userName", "real_name") or ""
                )
        raise SourceUnavailable(
            f"MCP server {self.server_id}: cannot tell who you are (no message of yours found); "
            "post one Slack message, then retry"
        )

    async def _list_dms(self) -> list[tuple[str, Optional[float]]]:
        data = await self._call("list_dms", {"limit": max(1, min(self._max_dms, 500))})
        items = data if isinstance(data, list) else next(
            (data.get(k) for k in ("dms", "conversations", "channels", "items", "results") if isinstance(data, dict) and isinstance(data.get(k), list)),
            [],
        )
        out: list[tuple[str, Optional[float]]] = []
        for item in items or ():
            if not isinstance(item, dict):
                continue
            channel = _first(item, "id", "channel", "channelId", "channel_id")
            if isinstance(channel, dict):
                channel = channel.get("id")
            if not channel:
                continue
            self._know_dm(str(channel), str(_first(item, "userId", "user", "user_id") or ""),
                          str(_first(item, "name", "channelName", "channel_name") or ""))
            out.append((str(channel), _latest_of(item)))
        return out

    async def _read_reactions(self, channel: str, ts: str, *, known: bool) -> Optional[list[dict]]:
        from core.mcp_stdio_client import McpError

        if not known:
            return None         # the message was not there: deleted, or beyond the page read
        names, until = _reaction_args.get(self.server_id, (None, 0.0))
        if names is None or (not names and time.monotonic() >= until):
            names = await self._reaction_arg_names()
            _reaction_args[self.server_id] = (names, time.monotonic() + REACTIONS_RETRY_S)
        if not names:
            return None
        try:
            data = await self._call("get_reactions", {names[0]: channel, names[1]: ts})
        except RateLimited:
            raise
        except (SourceAuthError, SourceUnavailable, BudgetExhausted, McpError) as exc:
            logger.info("slack source %s: reactions cannot be read (%s)", self.config.id, type(exc).__name__)
            failed = _reaction_fails.setdefault(self.server_id, set())
            failed.add(f"{channel}:{ts}")
            if isinstance(exc, SourceAuthError) or len(failed) >= REACTIONS_FAILS:
                failed.clear()
                _reaction_args[self.server_id] = ((), time.monotonic() + REACTIONS_RETRY_S)
            return None
        _reaction_fails.pop(self.server_id, None)
        return _reactions_in(data) or []

    async def _reaction_arg_names(self) -> tuple[str, ...]:
        """How this server's ``get_reactions`` names the channel and the message, from its own
        schema; () when it has no such tool or names them otherwise."""
        timeout, _ = self._timeout()
        try:
            tools = await (await self._get_client()).list_tools(timeout=timeout)
        except Exception as exc:  # noqa: BLE001 — an unreadable tool list: reactions stay unknown
            logger.info("slack source %s: tool list unreadable (%s)", self.config.id, type(exc).__name__)
            return ()
        tool = next((t for t in tools if isinstance(t, dict) and t.get("name") == "get_reactions"), {})
        props = (tool.get("inputSchema") or {}).get("properties") or {}
        channel = next((n for n in ("channel", "channelId", "channel_id") if n in props), None)
        ts = next((n for n in ("timestamp", "ts", "messageTs", "message_ts") if n in props), None)
        return (channel, ts) if channel and ts else ()

    async def _dm_peer(self, channel: str) -> Optional[tuple[str, str]]:
        data = await self._call("list_dms", {"limit": max(1, min(self._max_dms, 500))})
        items = data if isinstance(data, list) else next(
            (data.get(k) for k in ("dms", "conversations", "channels", "items", "results") if isinstance(data, dict) and isinstance(data.get(k), list)),
            [],
        )
        for item in items or ():
            if not isinstance(item, dict):
                continue
            cid = _first(item, "id", "channel", "channelId", "channel_id")
            if isinstance(cid, dict):
                cid = cid.get("id")
            if str(cid or "") == channel:
                return (str(_first(item, "userId", "user", "user_id") or ""),
                        str(_first(item, "name", "userName", "user_name", "realName", "real_name") or ""))
        return None

    async def _history_page(
        self, channel: str, oldest: float, latest: Optional[str], limit: int, *, with_replies: bool = False
    ) -> list[dict]:
        args: dict[str, Any] = {"channel": channel, "since": _iso(oldest), "limit": limit, "includeThreadReplies": with_replies}
        if latest:
            args["until"] = _iso(_ts(latest) + 1)  # whole seconds: overlap by one, repeats are dropped
        if with_replies:
            args["maxThreadsToFetch"] = 10
        return messages_in(await self._call("get_messages", args))

    async def _search_page(self, query: str, count: int, page: int) -> list[dict]:
        args = {"query": query, "sort": "timestamp", "sort_dir": "desc", "count": count, "scope": "messages", "page": page}
        return messages_in(await self._call("search", args))

    async def _replies(self, channel: str, thread_ts: str, oldest: Optional[str] = None) -> list[dict]:
        # get_thread has no "since": the whole thread comes back
        return messages_in(await self._call("get_thread", {"channel": channel, "threadTs": thread_ts, "limit": 200}))

    async def _post(self, channel: str, text: str, thread_ts: Optional[str]) -> tuple[str, str]:
        from core.mcp_stdio_client import (
            McpError, McpNotSent, McpTimeout, McpToolError, McpToolRefused, McpUnavailable, parse_tool_result,
        )

        args: dict[str, Any] = {"channel": channel, "text": text, "asUser": True}
        if thread_ts:
            args["replyTo"] = thread_ts
            args["reply_broadcast"] = False
        try:  # start the server first: nothing is sent yet, so any failure is "not sent"
            client = await self._get_client()
            await client.start(timeout=call_timeout()[0])
        except (SourceUnavailable, McpError, BudgetExhausted) as exc:
            raise SendFailed(f"MCP server {self.server_id} did not start: {exc}") from exc
        with self._gate.allow_writes("post_message"):
            self._gate.check("post_message", args, write=True)
            try:
                result = await client.call_tool("post_message", args, timeout=write_timeout())
            except McpNotSent as exc:
                raise SendFailed(f"not sent: {exc}") from exc
            except McpTimeout:
                raise
            except (McpToolError, McpToolRefused, McpUnavailable) as exc:
                auth = self._auth_error(str(exc))
                raise SendFailed(str(exc), fix=auth.fix if auth else "") from exc
        data = parse_tool_result(result)
        ts, url = "", ""
        if isinstance(data, dict):
            message = data.get("message") if isinstance(data.get("message"), dict) else {}
            ts = str(_first(data, "ts", "messageTs", "message_ts") or _first(message, "ts") or "")
            url = str(_first(data, "permalink", "url") or "")
        return ts, url

    async def _user(self, user_id: str) -> dict:
        data = await self._call("lookup_user", {"query": user_id})
        user = data.get("user") if isinstance(data, dict) and isinstance(data.get("user"), dict) else data
        return user if isinstance(user, dict) and str(user.get("id") or "") == user_id else {}

    async def _channel(self, channel: str) -> dict:
        data = await self._call("get_channel", {"channel": channel})
        info = data.get("channel") if isinstance(data, dict) and isinstance(data.get("channel"), dict) else data
        return info if isinstance(info, dict) and str(info.get("id") or "") == channel else {}

    async def _shared_outside(self, channel: str, name: str) -> Optional[bool]:
        # ``in:<name>`` is the form Slack documents; only a hit of this very channel counts, so a
        # channel of the same name elsewhere tells nothing
        where = f"#{name}" if re.fullmatch(r"[^\s\"<>:]+", name) else f"<#{channel}>"
        said = [_ext_shared(c) for c in (r.get("channel") for r in await self._search_page(f"in:{where}", 20, 1))
                if isinstance(c, dict) and str(c.get("id") or "") == channel]
        return True if True in said else False if False in said else None

    async def _write(self, tool: str, args: dict) -> Any:
        from core.mcp_stdio_client import McpError, parse_tool_result

        client = await self._get_client()
        with self._gate.allow_writes(tool):
            self._gate.check(tool, args, write=True)
            try:
                return parse_tool_result(await client.call_tool(tool, args, timeout=write_timeout()))
            except McpError as exc:
                raise SendFailed(str(exc)) from exc

    async def taking_back(self, external_msg_id: str) -> tuple[str, str]:
        channel, _, ts = external_msg_id.partition(":")
        data = await self._write("delete_message", {"channel": channel, "messageTs": ts})
        fields = data if isinstance(data, dict) else {}
        preview = fields.get("preview") if isinstance(fields.get("preview"), str) else ""
        token = str(_first(fields, "token", "confirmationToken", "confirmation_token") or "")
        if not token:
            # never one in the preview: that is the message's own text
            rest = {k: v for k, v in fields.items() if k != "preview"} if fields else data
            found = _TOKEN.search(rest if isinstance(rest, str) else json.dumps(rest, ensure_ascii=False))
            token = found.group(0) if found else ""
        if not token:
            raise SendFailed("Slack did not offer to delete this message")
        return preview, token

    async def take_back(self, external_msg_id: str, token: str) -> None:
        await self._write("confirm_message", {"token": token})

    async def close(self) -> None:
        if self._client is not None:
            await self._client.close()


#: the single-use token of a slack-mcp write preview
_TOKEN = re.compile(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", re.I)


def _latest_of(item: dict) -> Optional[float]:
    latest = item.get("latest")
    if isinstance(latest, dict):
        latest = latest.get("ts")
    value = latest or _first(item, "last_activity", "lastActivity", "last_message_ts", "lastMessageTs", "latest_ts", "updated")
    if value in (None, ""):
        return None
    if isinstance(value, str) and not re.fullmatch(r"\d+(\.\d+)?", value):
        from core.inbox.sources.common import parse_time

        dt = parse_time(value)
        return dt.timestamp() if dt else None
    number = _ts(value)
    return number / 1000.0 if number > 1e11 else number  # ``updated`` is in milliseconds


# ---------------------------------------------------------------------------
# Backend: the Slack Web API with the person's user token
# ---------------------------------------------------------------------------

_AUTH_ERRORS = frozenset({
    "invalid_auth", "not_authed", "token_revoked", "token_expired", "account_inactive",
    "no_permission", "missing_scope", "not_allowed_token_type", "ekm_access_denied", "org_login_required",
})


class SlackApiError(RuntimeError):
    def __init__(self, method: str, code: str) -> None:
        super().__init__(f"{method}: {code}")
        self.code = code


class SlackWebSource(_SlackSource):
    """Slack Web API over httpx with a user token from the OS credential store."""

    API_BASE: ClassVar[str] = "https://slack.com/api/"
    SECRET_NAMES: ClassVar[frozenset[str]] = frozenset({"user_token"})
    READ_TOOLS: ClassVar[frozenset[str]] = frozenset({
        "auth.test", "conversations.list", "conversations.history", "conversations.replies",
        "search.messages", "chat.getPermalink", "users.info", "conversations.info",
    })
    WRITE_TOOLS: ClassVar[frozenset[str]] = frozenset({"chat.postMessage", "chat.delete"})
    ALLOWED_ARGS: ClassVar[dict[str, frozenset[str]]] = {
        "auth.test": frozenset(),
        "conversations.list": frozenset({"types", "exclude_archived", "limit", "cursor"}),
        "conversations.history": frozenset({"channel", "oldest", "latest", "limit", "inclusive"}),
        "conversations.replies": frozenset({"channel", "ts", "limit", "oldest", "inclusive"}),
        "search.messages": frozenset({"query", "sort", "sort_dir", "count", "page"}),
        "chat.getPermalink": frozenset({"channel", "message_ts"}),
        "users.info": frozenset({"user"}),
        "conversations.info": frozenset({"channel"}),
        "chat.postMessage": frozenset({"channel", "text", "thread_ts"}),
        "chat.delete": frozenset({"channel", "ts"}),
    }

    def __init__(self, config: SourceConfig, *, transport: Any = None, token_reader: Any = None) -> None:
        super().__init__(config)
        self._transport = transport
        self._token_reader = token_reader
        self._http: Any = None
        self._channel_ids: Optional[dict[str, str]] = None

    async def _token(self) -> str:
        if self._token_reader is not None:
            token = self._token_reader()
        else:
            from core.inbox.sources.credentials import read_secret

            token = await asyncio.to_thread(read_secret, self.config.id, "user_token")
        if not token:
            raise SourceAuthError("no Slack user token stored for this source", fix=source_text("slack_token"))
        if token.startswith("xoxb-"):
            raise SourceAuthError("a bot token cannot read your own messages; a user token is needed", fix=source_text("slack_token"))
        return token

    async def _api(self, method: str, params: dict, *, write: bool = False) -> dict:
        import httpx

        self._gate.check(method, params, write=write)
        token = await self._token()
        if self._http is None:
            self._http = httpx.AsyncClient(base_url=self.API_BASE, transport=self._transport, timeout=httpx.Timeout(20.0))
        form = {k: (str(v).lower() if isinstance(v, bool) else str(v)) for k, v in params.items() if v is not None}
        timeout, by_budget = self._timeout() if not write else (write_timeout(), False)
        try:
            # wait_for bounds the whole request; httpx's own timeout bounds each read only
            response = await asyncio.wait_for(
                self._http.post(method, data=form, headers={"Authorization": f"Bearer {token}"}),
                timeout=timeout,
            )
        except asyncio.TimeoutError as exc:
            if by_budget:
                raise BudgetExhausted(f"{method} cut short by the time budget") from exc
            raise
        except httpx.TransportError as exc:
            raise SourceUnavailable(f"{method}: {type(exc).__name__}") from exc
        if response.status_code in (401, 403):
            raise SourceAuthError(f"Slack refused the token ({response.status_code})", fix=source_text("slack_token"))
        if response.status_code == 429:
            raise RateLimited(f"{method}: rate limited by Slack",
                              parse_retry_after(response.headers.get("Retry-After")))
        if response.status_code >= 400:
            raise SlackApiError(method, f"http_{response.status_code}")
        try:
            data = response.json()
        except ValueError as exc:
            raise SourceUnavailable(f"{method}: Slack answered with something that is not JSON") from exc
        if not data.get("ok"):
            code = str(data.get("error") or "unknown_error")
            if code == "ratelimited":
                raise RateLimited(f"{method}: rate limited by Slack",
                                  parse_retry_after(response.headers.get("Retry-After")))
            if code in _AUTH_ERRORS:
                raise SourceAuthError(f"Slack: {code}", fix=source_text("slack_token"))
            raise SlackApiError(method, code)
        return data

    async def _auth(self) -> tuple[str, str]:
        data = await self._api("auth.test", {})
        self._team_id = str(data.get("team_id") or "")
        self._enterprise_id = str(data.get("enterprise_id") or "")
        self._site = str(data.get("url") or "").rstrip("/")
        return str(data.get("user_id") or ""), str(data.get("user") or "")

    async def _paged_list(self, types: str, pages: int = 5) -> list[dict]:
        out: list[dict] = []
        cursor = None
        for _ in range(pages):
            data = await self._api(
                "conversations.list", {"types": types, "exclude_archived": True, "limit": 200, "cursor": cursor}
            )
            out.extend(c for c in data.get("channels") or () if isinstance(c, dict))
            cursor = (data.get("response_metadata") or {}).get("next_cursor")
            if not cursor:
                break
        return out

    async def _list_dms(self) -> list[tuple[str, Optional[float]]]:
        # conversations.list does not say when a DM last had a message (its ``updated`` is
        # a metadata change), so every DM's activity is "unknown": read in rotation.
        found = [c for c in await self._paged_list("im,mpim") if c.get("id")]
        for c in found:
            self._know_dm(str(c["id"]), str(c.get("user") or ""), str(c.get("name") or ""))
        return [(str(c["id"]), None) for c in found]

    async def _dm_peer(self, channel: str) -> Optional[tuple[str, str]]:
        found = next((c for c in await self._paged_list("im") if str(c.get("id") or "") == channel), None)
        return None if found is None else (str(found.get("user") or ""), "")

    async def _history_page(
        self, channel: str, oldest: float, latest: Optional[str], limit: int, *, with_replies: bool = False
    ) -> list[dict]:
        params: dict[str, Any] = {"channel": channel, "oldest": f"{oldest:.6f}", "limit": limit}
        if latest:
            params["latest"] = latest
            params["inclusive"] = False
        return messages_in(await self._api("conversations.history", params))

    async def _search_page(self, query: str, count: int, page: int) -> list[dict]:
        data = await self._api(
            "search.messages", {"query": query, "sort": "timestamp", "sort_dir": "desc", "count": count, "page": page}
        )
        return messages_in(data)

    async def _read_reactions(self, channel: str, ts: str, *, known: bool) -> Optional[list[dict]]:
        return [] if known else None    # Slack puts a message's reactions on the message

    async def _replies(self, channel: str, thread_ts: str, oldest: Optional[str] = None) -> list[dict]:
        params: dict[str, Any] = {"channel": channel, "ts": thread_ts, "limit": 200}
        if oldest:
            params.update(oldest=oldest, inclusive=True)
        return messages_in(await self._api("conversations.replies", params))

    async def _resolve_channel(self, name: str) -> Optional[str]:
        bare = name.lstrip("#")
        if _CHANNEL_ID.match(bare):
            return bare
        if self._channel_ids is None:
            self._channel_ids = {
                str(c.get("name")): str(c.get("id"))
                for c in await self._paged_list("public_channel,private_channel", pages=10)
                if c.get("name") and c.get("id")
            }
        return self._channel_ids.get(bare)

    async def _post(self, channel: str, text: str, thread_ts: Optional[str]) -> tuple[str, str]:
        params: dict[str, Any] = {"channel": channel, "text": text}
        if thread_ts:
            params["thread_ts"] = thread_ts
        with self._gate.allow_writes("chat.postMessage"):
            try:
                data = await self._api("chat.postMessage", params, write=True)
            except SourceAuthError as exc:
                raise SendFailed(str(exc), fix=exc.fix) from exc  # Slack refused the token: nothing was posted
            except SlackApiError as exc:
                raise SendFailed(str(exc)) from exc  # Slack answered: nothing was posted
        ts = str(data.get("ts") or "")
        url = ""
        if ts:
            try:
                url = str((await self._api("chat.getPermalink", {"channel": channel, "message_ts": ts})).get("permalink") or "")
            except Exception as exc:  # noqa: BLE001 - the message is posted; a missing link is not a failure
                logger.info("slack source %s: posted, but no permalink: %s", self.config.id, type(exc).__name__)
                url = ""
        return ts, url

    async def _user(self, user_id: str) -> dict:
        user = (await self._api("users.info", {"user": user_id})).get("user")
        return user if isinstance(user, dict) and str(user.get("id") or "") == user_id else {}

    async def _channel(self, channel: str) -> dict:
        info = (await self._api("conversations.info", {"channel": channel})).get("channel")
        return info if isinstance(info, dict) and str(info.get("id") or "") == channel else {}

    async def taking_back(self, external_msg_id: str) -> tuple[str, str]:
        return "", external_msg_id      # Slack shows no preview; the caller has the text

    async def take_back(self, external_msg_id: str, token: str) -> None:
        channel, _, ts = external_msg_id.partition(":")
        with self._gate.allow_writes("chat.delete"):
            try:
                await self._api("chat.delete", {"channel": channel, "ts": ts}, write=True)
            except (SourceAuthError, SlackApiError) as exc:
                raise SendFailed(str(exc)) from exc

    async def close(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None


MCP_FAMILIES: dict[str, type[SlackMcpSource]] = {SlackMcpSource.FAMILY: SlackMcpSource}


def create(config: SourceConfig) -> _SlackSource:
    backend = config.backend or ""
    if backend.startswith("mcp:"):
        family = str((config.options or {}).get("tool_family") or backend.split(":", 1)[1])
        cls = MCP_FAMILIES.get(family)
        if cls is None:
            raise ValueError(
                f"no Slack tool mapping for MCP server family {family!r}; set options.tool_family to one of {sorted(MCP_FAMILIES)}"
            )
        return cls(config)
    if backend == "slack-web":
        return SlackWebSource(config)
    raise ValueError(f"unknown Slack backend {backend!r} (mcp:<server id> or slack-web)")


register_source(KIND, create)
