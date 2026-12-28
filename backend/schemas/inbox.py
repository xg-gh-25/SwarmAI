"""Inbox HTTP API contract (``/api/inbox``), shared by the router and the desktop client.

Automatic replies have routes and shapes of their own (``schemas/inbox_auto.py``).

Design: ``docs/design/2026-11-20-inbox.md`` §7-§8; the desktop mirror of these shapes is
``desktop/src/services/inbox.ts``. Every route below is served by ``routers/inbox.py``.

Routes:

- ``GET  /api/inbox/counts``                    -> ``InboxCounts``   (tab counts and the nav badge)
- ``GET  /api/inbox/items?lane=reply|proposed|aware|trend`` -> ``list[ItemOut]`` (open items, one row per
  thread (its newest open item, ``thread_count`` = the open items of the thread in that lane), newest first)
  With ``brief=1`` -> ``list[ItemBrief]``: what a row shows before it is opened
- ``GET  /api/inbox/items/{id}``                -> ``ItemOut``       (one item whole)
- ``GET  /api/inbox/answered``                  -> ``list[ItemOut]`` (closed in the last week because the
  person answered outside the app: ``answered`` says how; ``reopen`` takes it back)
- ``GET  /api/inbox/groups``                    -> ``list[GroupOut]`` (what groups said lately without naming
  the person, one entry a group, newest first; in no lane and no count)
- ``GET  /api/inbox/items/{id}/target``         -> ``TargetOut``     (resolved fresh from the source)
- ``GET  /api/inbox/items/{id}/draft``          -> ``DraftOut``      (the latest draft, with the recipient it was
  written for; made on first read, and again when others wrote on in the conversation since)
- ``POST /api/inbox/items/{id}/redraft``        -> ``DraftOut``
- ``POST /api/inbox/items/{id}/draft/shown`` ``DraftShownRequest`` -> ``DraftShownOut`` (the desktop UI
  displayed that draft with that text; 403 caller is not the person, 409 ``draft_mismatch`` /
  ``text_mismatch``; the only writer of a draft's shown record)
- ``POST /api/inbox/items/{id}/send``  ``SendRequest`` -> ``SendOut`` (403 caller is not the person;
  409 ``target_changed`` / ``redacted`` / ``not_open``; the only route that sends what it is given)
- ``POST /api/inbox/items/{id}/action`` ``ItemActionRequest`` -> ``ItemOut`` (later / dismiss / done /
  to_aware / mute_sender; applies to every open item of the thread in the item's lane)
- ``POST /api/inbox/items/actions`` ``ItemsActionRequest`` -> ``ItemsActionOut`` (``done`` for many rows at
  once: "这一天的都知道了")
- ``GET  /api/inbox/sends?filter=all|mine|auto`` -> ``SendsOut``     (needs-you first, then sent by day)
- ``POST /api/inbox/sends/{id}/not-sent``       -> ``SendOut``       (the person confirms an unknown send failed)
- ``POST /api/inbox/sends/{id}/resend``         -> ``SendOut``       (only a failed send whose source can send)
- ``GET  /api/inbox/trends/summary``            -> ``TrendSummaryOut``
- ``GET  /api/inbox/sources``                   -> ``list[SourceOut]`` (each with its ``latency``:
  arrival -> stored and arrival -> first draft, p50 / p90 over the last 7 days)
- ``POST /api/inbox/sources/available``         -> ``list[AvailableSourceOut]`` (what this machine can
  connect without typing anything: a configured MCP server whose tool list matches a shipped
  mapping, ``gh`` when it is logged in; ``?refresh=true`` probes again)
- ``POST /api/inbox/sources``  ``SourceCreateRequest`` -> ``SourceOut`` (stored only after the
  source's ``whoami`` succeeded; 400 ``whoami_failed`` with ``fix``, 409 ``already_added``,
  422 ``invalid_source``: ``SourceRefusalOut``, nothing stored)
- ``PATCH /api/inbox/sources/{id}`` ``SourcePatchRequest`` -> ``SourceOut``
- ``DELETE /api/inbox/sources/{id}``            -> ``SourceDeletedOut`` (the row, its items, drafts,
  sends, feedback and secrets; 409 ``send_in_flight``, 422 ``feed_source``)
- ``POST /api/inbox/sources/{id}/secret`` ``SecretRequest`` -> ``SourceOut`` (``slack-web`` /
  ``imap``; the value is never returned or logged)
- ``POST /api/inbox/sources/{id}/retry``        -> ``SourceOut``
- ``POST /api/inbox/refresh``                   -> ``InboxCounts`` (pull every due source now)
- feed configuration (moved from the deleted Community page, same shapes):
  ``GET/POST /api/inbox/feeds``, ``PUT/DELETE /api/inbox/feeds/{id}``,
  ``POST/DELETE /api/inbox/feeds/{id}/members``. ``GET /api/inbox/feeds`` -> ``FeedsOut``.

**Writes carry a caller credential.** Every POST, PUT, PATCH and DELETE above, the feed
routes included, is refused with 401 without one (``middleware/caller_identity.py``). The
three routes that send or unlock a send, ``/draft/shown``, and the source writes (add,
change, remove, store a secret) are the person's decision
(``core.caller_identity.require_person``: 403 ``{"detail": "<what> is the person's
decision ...", "code": "not_the_person"}`` for any other caller); a feed write is refused
(403, ``"code": "caller_refused"``) to a job's caller, since a feed is fetched by a
scheduled job.

**Errors** use FastAPI's envelope ``{"detail": ...}``. The 409 of ``/send``,
``/not-sent``, ``/resend`` and ``/draft/shown`` is ``SendRefusalBody`` (``detail`` is a ``SendRefusalOut``);
a refused source write is ``SourceRefusalBody``.

Times are ISO-8601 strings with offset. Ids are strings.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import AwareDatetime, BaseModel, Field, SecretStr

LaneName = Literal["reply", "proposed", "aware", "trend"]
SendStatusName = Literal["reserved", "sent", "failed", "unknown"]
SourceHealthName = Literal["ok", "auth_failed", "error", "read_only"]


class InboxCounts(BaseModel):
    # reply / proposed / aware count THREADS with an open item in the lane (the rows a list shows)
    reply: int = 0               # the nav badge and the first tab's count
    proposed: int = 0
    aware: int = 0
    trend: int = 0
    sends_need_you: int = 0      # failed + unknown sends: the red dot on the 已发 tab
    skipped: int = 0             # SKIP items in the last 24 h ("另有 N 条没显示")
    unhealthy_sources: list[str] = Field(default_factory=list)  # source ids not ok
    updated_at: Optional[str] = None  # the latest successful pull of any source


class AnsweredOut(BaseModel):
    """How the person answered outside the app (``core/inbox/follow_up.py``)."""
    # chat: in their 1:1 DM with the author · thread: in the same thread · group: at the top
    # level of the same group · mail: by mail · reaction: they reacted to the message
    how: Literal["chat", "thread", "group", "mail", "reaction"]
    at: str
    url: str = ""
    where: str = ""              # the group's name (thread, group)
    emoji: str = ""              # the reaction's name


class ItemOut(BaseModel):
    id: str
    lane: LaneName
    state: Literal["open", "replied", "done", "dismissed", "snoozed"]
    source_id: str
    source_kind: str             # slack | mail | github | feed:<type>: picks the channel colour
    bot: str = "inbox"           # whose it is: inbox | github | signals (core.inbox.owners)
    channel_label: str           # "Slack", "邮件", "GitHub", "信息流": the channel pill text
    author: str
    author_id: str = ""          # the sender's id in the source (an address, a user id); "" for a notice
    author_role: str = ""        # "你的经理", a repo, an address: the detail header
    where: str = ""              # "Slack 私信", "邮件 · To 你", "#team-leads"
    received_at: str
    late: bool = False           # waiting longer than two days
    ask: str = ""                # the one sentence: what the person is asked (the detail headline)
    ask_sub: str = ""
    excerpt: str = ""            # the message text, first 2,000 characters
    url: str = ""
    priority: int = 3
    producer: Optional[str] = None   # PROPOSED items: who submitted it ("github-outreach")
    needs_action: bool = False   # AWARE items: the person must do something (approve, renew, fill in), no reply
    due: Optional[str] = None    # YYYY-MM-DD the action is due by, when the message names one
    due_passed: bool = False     # the message named an hour, and it is behind us
    thread_count: int = 1        # open items of this thread in this lane, this one included
    # why triage could not lower it: "replied_recently" = the person replied to this author
    # on this channel in the last 30 days, so a direct message or mention stays in 等你回复
    floor_reason: str = ""
    # AWARE items that need an action, by due date: late | week | later ("" asks nothing);
    # `batch`: notices with the same value are one thing to do (core.inbox.agenda)
    when: str = ""
    batch: str = ""
    confidence: Optional[int] = None  # PROPOSED items: how sure their producer is, 0-10
    checked_at: str = ""         # when its conversation was last read (its arrival until then)
    source_down: bool = False    # its source cannot be read now: it may have changed since `checked_at`
    moved_at: Optional[str] = None  # others wrote on then: a draft with an earlier `read_at` is out of date
    answered: Optional[AnsweredOut] = None  # a `replied` item the person answered outside the app
    auto: Optional["AutoStateOut"] = None  # why it was not answered by itself, or that it is about to be


class AutoStateOut(BaseModel):
    """How an item stands with automatic replies (``schemas.inbox_auto``)."""
    id: str
    state: str
    line: str = ""               # the condition that stopped it: "1" .. "7", "2a"
    reason: str = ""
    params: dict[str, str | int] = Field(default_factory=dict)


class GroupOut(BaseModel):
    """What one group said lately without naming the person (``core/inbox/groups.py``).
    ``POST /items/actions`` ``done`` with its id puts it away until something new is said."""
    id: str
    source_id: str
    source_kind: str
    channel_label: str
    name: str                    # "#team", or the members of a group DM
    people: list[str] = Field(default_factory=list)  # who spoke, the latest first
    messages: int = 0            # in the day up to the newest, those already seen left out
    summary: str = ""            # 2 to 4 lines; "" until it is made
    summary_until: Optional[str] = None  # the newest message the lines are about
    received_at: str             # the newest message
    url: str = ""
    source_down: bool = False


class ItemBrief(BaseModel):
    """A row of a quiet list ("only to know", "to do later"): what it shows closed. What it
    says when opened is the item's own read (``GET /items/{id}``)."""
    id: str
    lane: LaneName
    source_kind: str
    channel_label: str
    author: str
    received_at: str
    ask: str = ""
    needs_action: bool = False
    due: Optional[str] = None
    due_passed: bool = False
    thread_count: int = 1
    when: str = ""
    batch: str = ""


class TargetOut(BaseModel):
    label: str                    # after "回复到"
    recipients: list[str]
    public: bool = False
    flags: list[str] = Field(default_factory=list)  # red warnings above the draft
    target_sha: str
    can_send: bool


class DraftEvidence(BaseModel):
    """A fact a Bot's research found for this reply, and the Brain unit it came from
    (both empty when it has no Brain source)."""
    text: str
    brain: str = ""
    unit: str = ""


class DraftOut(BaseModel):
    id: str
    item_id: str
    text: str
    lang: str = ""
    note: str = ""               # "参考了你和周琳的 6 条往来"
    created_at: str
    #: the research notes of a draft a Bot prepared ahead (design 2026-11-27-bots §8.2 B)
    evidence: list[DraftEvidence] = []
    read_at: str = ""            # when the conversation was read for it (against ItemOut.moved_at)
    #: who a reply would have reached when the draft was written: shown at once, while the
    #: source is asked only once the person writes or sends (a send always resolves it again and
    #: refuses a changed one); None: that draft kept none
    target: Optional[TargetOut] = None


class DraftShownRequest(BaseModel):
    """The draft the desktop UI displayed and the sha256 (hex, of its UTF-8 text) of the
    text it displayed."""
    draft_id: str = Field(min_length=1)
    text_sha: str = Field(min_length=1, max_length=128)


class DraftShownOut(BaseModel):
    draft_id: str
    shown_at: str                # the first time it was shown (kept on later calls)


class SendRequest(BaseModel):
    draft_id: Optional[str] = None
    text: str = Field(min_length=1)
    target_sha: str


class SendOut(BaseModel):
    id: str
    item_id: str
    origin: Literal["click", "auto"]
    producer: Optional[str] = None
    status: SendStatusName
    to_label: str
    source_kind: str
    channel_label: str
    text: str
    url: str = ""
    created_at: str
    sent_at: Optional[str] = None
    error: str = ""
    blocked_by_source: bool = False  # failed because the source is unhealthy: resend disabled
    has_reply: bool = False          # a later message in the thread came back as an item
    reply_item_id: Optional[str] = None


class SendsOut(BaseModel):
    need_you: list[SendOut]      # failed + unknown, newest first
    sent: list[SendOut]          # status sent, newest first (the client groups by day)
    total_7d: int = 0
    auto_7d: int = 0


class ItemActionRequest(BaseModel):
    # later: snooze (``until``, default 3h) · dismiss: handled elsewhere / not sending ·
    # done: seen (需要知道) · to_aware: no reply expected, keep it in 需要知道 ·
    # mute_sender: this sender never waits on a reply again (the source's ``quiet_senders``)
    # reopen: a dismissed feed item (less like it is not asked for any more), or an item closed
    # because the person answered outside the app (it is still open)
    action: Literal["later", "dismiss", "done", "to_aware", "mute_sender", "reopen"]
    until: Optional[Literal["3h", "tomorrow", "next_week"]] = None
    # when the person pressed it: what came to its thread after that is not theirs to close yet
    as_of: Optional[AwareDatetime] = None


class ItemsActionRequest(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=500)
    action: Literal["done"]
    as_of: Optional[AwareDatetime] = None      # as in ItemActionRequest


class ItemsActionOut(BaseModel):
    handled: int                 # items set to done (open threads of the given rows included)


class TrendSource(BaseModel):
    """One feed item a pick cites."""
    title: str = ""
    source_label: str = ""
    item_id: Optional[str] = None
    url: str = ""
    less: bool = False            # the person asked for less like it


class TrendPoint(BaseModel):
    """One pick: what is moving and why it matters to the person. ``source_label``,
    ``item_id`` and ``url`` are its first source's."""
    title: str
    why: str
    source_label: str
    item_id: Optional[str] = None
    url: str = ""
    sources: list[TrendSource] = Field(default_factory=list)
    less: bool = False            # the person asked for less like it: like each of its sources


class ItemHeat(BaseModel):
    """How hot an item is where it was found; comparable inside one unit only."""
    value: float
    unit: Literal["points", "stars_per_day", "stars_today", "trending", "upvotes"]


class RisingItem(BaseModel):
    """One row of the page's lists: a repository or a model."""
    title: str
    description: str = ""         # one line
    url: str = ""
    heat: Optional[ItemHeat] = None


class TrendSummaryOut(BaseModel):
    generated_at: Optional[str] = None
    points: list[TrendPoint] = Field(default_factory=list)
    feeds: int = 0
    watched_repos: int = 0
    day: str = ""                 # the day `points` were picked, YYYY-MM-DD local
    read_from: int = 0            # how many feed items arrived in the last 24 h
    earlier: list[TrendDay] = Field(default_factory=list)   # the days before, newest first
    repositories: list[RisingItem] = Field(default_factory=list)   # last 7 days, hottest first
    models: list[RisingItem] = Field(default_factory=list)         # last 7 days, hottest first


class TrendDay(BaseModel):
    """One earlier day's pick of the feeds."""
    day: str                      # YYYY-MM-DD, local
    points: list[TrendPoint] = Field(default_factory=list)


class SourceLatency(BaseModel):
    """How long messages of a source took, over the pulled items stored in the last ``days``
    days (``store.latency_by_source``): arrival -> stored in the Inbox, and arrival -> the
    item's first draft. Seconds; None when no item has that figure."""
    stored_p50_s: Optional[int] = None
    stored_p90_s: Optional[int] = None
    stored_n: int = 0
    draft_p50_s: Optional[int] = None
    draft_p90_s: Optional[int] = None
    draft_n: int = 0
    days: int = 7


class SourceOut(BaseModel):
    id: str
    kind: str
    bot: str = "inbox"           # whose it is: inbox | github | signals (core.inbox.owners)
    channel_label: str
    backend: str                 # "mcp:slack-mcp", "slack-web", "imap", "gh", "feed"
    identity: str = ""           # "@xg", an address, a login
    interval_s: int
    health: SourceHealthName
    fix: str = ""                # the action shown for auth_failed ("运行 mwinit -f")
    last_pull_at: Optional[str] = None
    last_error: str = ""
    # a failing conversation source that has not pulled for long (core/inbox/health.py): its
    # last successful pull; None when it is not stalled
    stalled_since: Optional[str] = None
    problem: str = ""            # last_error in plain words ("MCP server "x" did not answer in time")
    can_send: bool = False
    detail: str = ""             # "关注 3 个频道", "22 个 feed"
    status_detail: str = ""      # why sending is off (read_only): "邮件发送没开：…"
    enabled: bool = True
    options: dict = Field(default_factory=dict)  # watched_channels, extra_addresses, ... (never a secret)
    latency: Optional[SourceLatency] = None      # None: no item stored in the last 7 days


class RedactionSpan(BaseModel):
    start: int                   # [start, end) in code points of the text sent
    end: int
    replacement: str = ""


class SendRefusalOut(BaseModel):
    """Why a send was not attempted: ``target_changed`` (with the fresh ``target``),
    ``redacted`` (with ``spans``), ``not_open``, ``cannot_send``, ``not_unknown``,
    ``not_failed``, ``source_removed`` (409); from ``/draft/shown``: ``draft_mismatch`` (the draft
    is not that item's) and ``text_mismatch`` (the sha is not that draft's text) (409)."""
    code: str
    message: str = ""
    spans: list[RedactionSpan] = Field(default_factory=list)
    target: Optional[TargetOut] = None
    reason: str = ""             # unused since the caller check is the person's (kept for clients)


class SendRefusalBody(BaseModel):
    detail: SendRefusalOut


class FeedOut(BaseModel):
    """One feed of config.yaml ``feeds:`` (``core.inbox.feeds.config.parse_sources``)."""
    id: str
    name: str
    type: str
    tier: str = "engineering"
    enabled: bool = True
    managed_by: str = "manual"
    member_kind: Optional[str] = None
    member_count: int = 0
    members: list[str] = Field(default_factory=list)
    members_truncated: bool = False
    tags: list[str] = Field(default_factory=list)


class FeedsOut(BaseModel):
    count: int
    sources: list[FeedOut]


class AvailableSourceOut(BaseModel):
    """A source this machine can connect with one click (``POST /api/inbox/sources`` with
    ``kind``, ``backend`` and ``options`` as given)."""
    kind: str                    # slack | mail | github
    backend: str                 # "mcp:<server id>", "gh"
    channel_label: str
    label: str                   # what the row shows: the server id, "GitHub CLI"
    options: dict = Field(default_factory=dict)  # e.g. {"tool_family": "slack-mcp"}
    identity: str = ""           # known before adding (gh: the login); MCP: found on 接入
    detail: str = ""             # e.g. the reason a GitHub login can only read trends
    added: bool = False
    source_id: Optional[str] = None  # the row it was added as


class SourceCreateRequest(BaseModel):
    kind: str = Field(min_length=1, max_length=40)
    backend: str = Field(min_length=1, max_length=200)
    options: dict = Field(default_factory=dict)
    # slack-web: user_token; imap: password (and smtp_password): stored in the OS
    # credential store before whoami, deleted again when it fails; never in options
    secrets: dict[str, SecretStr] = Field(default_factory=dict)


class SourcePatchRequest(BaseModel):
    enabled: Optional[bool] = None
    interval_s: Optional[int] = Field(default=None, ge=60, le=604_800)
    watched_channels: Optional[list[str]] = Field(default=None, max_length=50)   # slack
    extra_addresses: Optional[list[str]] = Field(default=None, max_length=50)    # mail
    quiet_senders: Optional[list[str]] = Field(default=None, max_length=500)     # any conversation source


class SecretRequest(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    value: SecretStr


class SourceRefusalOut(BaseModel):
    """A refused source write: ``whoami_failed`` (400, with the source's ``fix``),
    ``already_added`` / ``send_in_flight`` / ``pull_running`` (409), ``invalid_source`` / ``feed_source`` /
    ``invalid_secret`` (422), ``not_found`` (404)."""
    code: str
    message: str = ""
    fix: str = ""


class SourceRefusalBody(BaseModel):
    detail: SourceRefusalOut


class SourceDeletedOut(BaseModel):
    id: str
    items: int = 0
    drafts: int = 0
    sends: int = 0
