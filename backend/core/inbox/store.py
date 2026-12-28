"""Inbox store: the domain side of the ``inbox_*`` tables (schema v20).

Design: ``docs/design/2026-11-20-inbox.md`` §5. ``database/sqlite.py`` holds the typed SQL;
this module maps rows to the shared models (``core/inbox/models.py``) and to the API shapes
(``schemas/inbox.py``), resolves which source object a row opens, and owns the Inbox's own
thread pool.

Rules this module keeps:

- **Identity comes from the source.** An item is one ``(source_id, external_id)``; the
  external id is the one the source assigned (or, for a submitted item, the one its
  producer gave). Nothing is keyed by text.
- **Private.** Items live only in ``data.db``. Nothing here writes a file, feeds a recall or
  Library index, or is listed in ``core/backup_manager.L2_TABLES``.
- **Feeds keep their configuration in ``config.yaml``.** There is one feed source row (id
  ``feed``): its cursor and health live in ``inbox_sources``; the feeds it pulls are read
  from ``Services/swarm-jobs/config.yaml`` ``feeds:`` (``jobs.config_io``) each time the
  source is opened, so a feed edit applies at the next pull.
- **Mail text is repaired on read.** ``item_out`` and ``item_message`` show a mail item's
  title and excerpt through ``mojibake.undo_latin1`` (bytes the mail server read as
  Latin-1); the stored row is never rewritten.
- **Times** are UTC ISO-8601 strings of one width (``ts``), so a string comparison in SQL is
  a time comparison.

- **A source's explanation of its health** lives in the ``fix`` column: the action for
  ``auth_failed`` (the source's ``fix``), for an ``error`` of an MCP server that most likely
  means an expired sign-in the renewal line the runner read from its MCP configuration
  (``sources.common.likely_signin_fix``), or, for ``read_only``, the source's
  ``status_detail()`` (why it cannot send). ``source_out`` shows the first two as ``fix`` and
  the last as ``status_detail``, plus ``stalled_since`` and ``problem``
  (``core/inbox/health.py``).
- **Removing a source** (``delete_source_rows``) removes its row, items, drafts, sends and
  feedback in one write; it refuses while a send of the source is ``reserved`` (the send
  would record its outcome on a removed row). All writes of this process share one write
  connection under one lock, so the check and the deletes see no send reserved between them.
- **Pull intervals** are each source row's own ``interval_s``, which the person changes in
  the channel settings. A new row gets ``default_interval_s``: 150 s for a conversation
  source (a Slack pull takes about 20 s, and Slack is where people wait), 900 s for mail,
  21,600 s for the feed source. An existing row is never rewritten. ``open_source`` caps the
  source's ``pull_budget_s`` at its interval (``pull_budget_s(row)``), and the runner makes
  every call of one pull (who the person is, whether sending works, the pull, settling
  unknown sends) within that budget, so one pull never runs into the next.
- **Latency** (``latency_by_source``): per source, p50 / p90 seconds of arrival -> stored
  (``received_at`` -> ``created_at``) and arrival -> first draft (-> the item's first
  ``inbox_drafts`` row) over the pulled items stored in the last ``LATENCY_DAYS`` days that
  arrived after the source was connected (not the first pull's look back). Computed on read from those columns; nothing extra is written. A draft is made when the
  person first opens an item, or ahead of them by a Bot (``core.inbox.bot_input``): for
  the items a Bot drafted, the second figure is when the draft was ready; for the rest it
  says when the item was opened. ``latency_overall`` pools them over the conversation
  sources (the Inbox Bot's measures).

- **An open item lives one week** (``ITEM_TTL_DAYS``, the person's decision). Its age
  counts from the later of its arrival and the last time it was opened again (meta
  ``woken_at``: a snooze that woke it, ``inbox_wake_snoozed`` clearing ``snooze_until``, or
  a reopen, ``woken_meta``). ``sweep_items`` dismisses an open item of a shown lane older
  than that, with meta ``expired_at``; a snoozed item is never swept. An expiry is not the
  person's action: it writes no ``inbox_owner_feedback`` row (the Inbox Bot's measures and
  triage examples never see it) and never touches ``inbox_sends``; an expired item may be
  opened again (``bot_input.follow_up_draft``), one the person dismissed may not. The
  runner sweeps every cycle, and ``settle_items`` before the list and the counts answer.
- **How it was answered, and since when it is known** (``core/inbox/follow_up.py``): an item
  closed because the person answered outside the app keeps how in its meta (``answered``:
  ``how``, ``at``, ``url``, ``where``, ``emoji``, ``id``), shown while it is ``replied``;
  ``checked_at`` is the last time its conversation was read (its arrival before that), and
  ``source_down`` says its source cannot be read now. ``moved_at``: others wrote on after it; a
  draft made before that is out of date (``draft_outdated``).
  ``draft_read`` is when the thread was read for the latest draft.
- **Each message to the person at the top level of a group is an item of its own**
  (``item_ref``): two people asking there are two rows, and answering one leaves the other.
- **A group's talk is one entry** (``core/inbox/groups.py``, ``group_out``): in no lane and in no
  count.
- **The product's own notices are never items.** The Inbox Bot posts through the SwarmAI
  Slack bot into its DM with the person, which the person's Slack source pulls back. The
  bot's ids are kept in that source's config (``delivery_bot_ids``, written by
  ``remember_delivery_bot`` when a delivery goes through it; never shown as an option); the
  runner stores their messages as SKIP with no triage candidate, and ``sweep_items``
  dismisses open items of theirs stored before (meta ``product_notice``). Decided by id,
  never by text.

Key public symbols: ``ts`` / ``parse_ts`` / ``now``, ``run_blocking``, ``channel_label``, ``pull_budget_s``,
``ensure_sources_loaded``, ``sync_feed_source``, ``open_source``, ``identity_from_row``,
``message_to_item_row``, ``item_message``, ``item_out``, ``quiet_senders``, ``send_out``, ``source_out``,
``counts``, ``settle_items``, ``sweep_items``, ``woken_meta``, ``delivery_bot_ids``,
``remember_delivery_bot``, ``group_out``, ``item_ref``, ``draft_outdated``, ``draft_read_at``, ``ITEM_TTL_DAYS``, ``mark_auth_failed``, ``delete_source_rows``,
``purge_send``, ``SendInFlight``,
``latency_by_source``, ``latency_overall``, ``FEED_SOURCE_ID``, ``DEFAULT_INTERVAL_S``, ``default_interval_s``.
"""
from __future__ import annotations

import asyncio
import importlib
import json
import logging
import math
import pkgutil
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional, TypeVar
from uuid import uuid4

from core.inbox.models import (
    Identity,
    ItemState,
    Lane,
    Message,
    SourceCategory,
    SourceHealth,
    ThreadRef,
)
from core.inbox import agenda
from core.inbox.mojibake import undo_latin1
from core.inbox.owners import INBOX, owner_of
from core.inbox.sources import base as sources_base

logger = logging.getLogger(__name__)
T = TypeVar("T")

FEED_SOURCE_ID = "feed"
DEFAULT_INTERVAL_S = {SourceCategory.CONVERSATION.value: 150, SourceCategory.FEED.value: 21_600}
#: a kind whose new rows get another interval than their category's
KIND_INTERVAL_S = {"mail": 900}
LATENCY_DAYS = 7
EXCERPT_CHARS = 2_000
LATE_AFTER = timedelta(days=2)
ITEM_TTL_DAYS = 7          # an open item older than this is dismissed (module docstring)
MAX_DELIVERY_BOT_IDS = 20  # the ids of the delivery bots a source keeps, newest last

_CHANNEL_LABELS = {"slack": "Slack", "github": "GitHub"}

# The Inbox's own words on cards and channel settings, in the app's language
# (core/ui_language): the frontend shows them as they are.
_TEXT_EN = {
    "mail": "Mail", "feed": "Feeds", "dm": "{label} DM", "mention": "{label} · @you",
    "feeds": "{n} feeds", "watched_channels": "watching {n} channels",
    "watched_repos": "watching {n} repos",
    "feeds_one": "1 feed", "watched_channels_one": "watching 1 channel",
    "watched_repos_one": "watching 1 repo",
}
_TEXT_ZH = {
    "mail": "邮件", "feed": "信息流", "dm": "{label} 私信", "mention": "{label} · @你",
    "feeds": "{n} 个 feed", "watched_channels": "关注 {n} 个频道",
    "watched_repos": "关注 {n} 个仓库",
    "feeds_one": "1 个 feed", "watched_channels_one": "关注 1 个频道",
    "watched_repos_one": "关注 1 个仓库",
}


def _t(key: str, **fmt: object) -> str:
    from core.ui_language import text
    return text(_TEXT_EN, _TEXT_ZH, key, **fmt)


def _count(key: str, n: int) -> str:
    """*key* for a count: its ``_one`` form for 1."""
    return _t(key + "_one") if n == 1 else _t(key, n=n)

#: the options ``source_out`` shows: an allowlist, so an option that should never have been
#: stored (a secret under an unexpected name) is never echoed back
SHOWN_OPTIONS = frozenset({
    "watched_channels", "extra_addresses", "watched_repos", "tool_family", "hostname",
    "host", "port", "username", "folder", "sent_folder", "smtp_host", "smtp_port", "smtp_security",
    "quiet_senders"})

# The Inbox's own threads: the caller check (a psutil scan of the machine's TCP
# connections) and its file reads. Not the default pool and none of the pools the chat
# path waits on (core/executors: spawn, gate, subprocess, turn_*); two threads so a slow
# caller check never waits behind a config read.
_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="swarm-inbox")


async def run_blocking(fn: Callable[..., T], *args: Any) -> T:
    return await asyncio.get_running_loop().run_in_executor(_POOL, fn, *args)


# ── time ─────────────────────────────────────────────────────────────────────

def now() -> datetime:
    return datetime.now(timezone.utc)


def ts(dt: datetime) -> str:
    """UTC, microseconds, one width: ``2026-11-20T03:00:00.000000+00:00``."""
    if dt.tzinfo is None:
        dt = dt.astimezone()   # a naive time is local time
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f+00:00")


def parse_ts(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.astimezone()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:16]}"


# ── sources ──────────────────────────────────────────────────────────────────

def default_interval_s(kind: str, category: str = SourceCategory.CONVERSATION.value) -> int:
    """The ``interval_s`` a new source row of *kind* gets (the person may change it)."""
    if category == SourceCategory.FEED.value:
        return DEFAULT_INTERVAL_S[SourceCategory.FEED.value]
    base = (kind or "").split(":", 1)[0]
    return KIND_INTERVAL_S.get(base, DEFAULT_INTERVAL_S[SourceCategory.CONVERSATION.value])


def channel_label(kind: str) -> str:
    base = (kind or "").split(":", 1)[0]
    if base in ("mail", "feed"):
        return _t(base)
    return _CHANNEL_LABELS.get(base, base or kind)


_loaded = False


def ensure_sources_loaded() -> None:
    """Import every module under ``core/inbox/sources`` once, so each registers its
    factory (``sources/base.register_source``). A module that fails to import is logged
    and skipped: the other sources still work."""
    global _loaded
    if _loaded:
        return
    _loaded = True
    import core.inbox.sources as pkg
    for info in pkgutil.iter_modules(pkg.__path__):
        if info.name == "base" or info.name.startswith("_"):
            continue
        try:
            importlib.import_module(f"core.inbox.sources.{info.name}")
        except Exception as exc:  # noqa: BLE001 — one broken connector must not stop the rest
            logger.warning("inbox: source module %s failed to import: %s", info.name,
                           type(exc).__name__)


def _enabled_feeds() -> list[dict]:
    """The enabled feeds of config.yaml (blocking: a file read)."""
    from jobs.config_io import read_config
    feeds = read_config().get("feeds") or []
    return [f for f in feeds if isinstance(f, dict) and f.get("enabled", True) is not False]


async def sync_feed_source() -> int:
    """Keep the one feed source row in step with config.yaml: enabled while at least one
    feed is enabled. Returns the number of enabled feeds."""
    from database import db
    feeds = await run_blocking(_enabled_feeds)
    row = await db.inbox_get_source(FEED_SOURCE_ID)
    stamp = ts(now())
    if row is None:
        if not feeds:
            return 0
        await db.inbox_put_source({
            "id": FEED_SOURCE_ID, "kind": "feed", "backend": "feed",
            "category": SourceCategory.FEED.value, "config": "{}", "enabled": 1,
            "interval_s": DEFAULT_INTERVAL_S[SourceCategory.FEED.value], "cursor": None,
            "me": None, "can_send": 0, "health": SourceHealth.OK.value, "fix": "",
            "last_pull_at": None, "last_attempt_at": None, "last_error": "",
            "created_at": stamp, "updated_at": stamp})
    elif bool(row["enabled"]) != bool(feeds):
        await db.inbox_update_source(FEED_SOURCE_ID, stamp, enabled=1 if feeds else 0)
    return len(feeds)


def pull_budget_s(row: dict) -> float:
    """The time budget of one pull of the source in *row*: its ``pull_budget_s`` option
    (``DEFAULT_PULL_BUDGET_S``), at most its interval, so one pull never takes longer than
    the interval and a slow pull cannot stack."""
    from core.inbox.sources.common import DEFAULT_PULL_BUDGET_S
    try:
        options = json.loads(row.get("config") or "{}")
        budget = float(options.get("pull_budget_s", DEFAULT_PULL_BUDGET_S))
    except (TypeError, ValueError, AttributeError):
        budget = DEFAULT_PULL_BUDGET_S
    interval = row.get("interval_s")
    return min(budget, float(interval)) if interval else budget


async def open_source(row: dict) -> sources_base.Source:
    """The source object for an ``inbox_sources`` row. Raises ``SourceNotFound`` when no
    connector of that kind is registered."""
    ensure_sources_loaded()
    options = json.loads(row.get("config") or "{}")
    if row["id"] == FEED_SOURCE_ID:
        options = {**options, "feeds": await run_blocking(_enabled_feeds)}
    if row.get("interval_s"):
        options = {**options, "pull_budget_s": pull_budget_s(row)}
    return sources_base.create_source(sources_base.SourceConfig(
        id=row["id"], kind=row["kind"], backend=row["backend"], options=options))


def identity_to_json(me: Identity) -> str:
    return json.dumps({"ids": sorted(me.ids), "display": me.display}, ensure_ascii=False)


def identity_from_row(row: dict) -> Optional[Identity]:
    try:
        data = json.loads(row.get("me") or "null")
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    return Identity(ids=frozenset(str(i) for i in data.get("ids") or []),
                    display=str(data.get("display") or ""))


def ref_to_json(ref: ThreadRef) -> str:
    return json.dumps({"source_kind": ref.source_kind, "data": ref.data},
                      sort_keys=True, ensure_ascii=False)


def ref_from_json(value: str) -> ThreadRef:
    data = json.loads(value)
    return ThreadRef(source_kind=str(data["source_kind"]), data=dict(data.get("data") or {}))


# ── items ────────────────────────────────────────────────────────────────────

def _short(value: Any, limit: int = 200) -> str:
    return str(value or "")[:limit]


#: the most recipient addresses an item keeps; a longer list is kept as unknown
MAX_RECIPIENTS = 200


def _recipients(extra: dict) -> Optional[list[str]]:
    """The addresses a message went to (To, Cc, Reply-To), for a source that gives them
    (mail); None for one that does not. A list longer than ``MAX_RECIPIENTS``, or an
    address longer than an item keeps, is None too: a reader then knows nothing of who got
    it (``core.inbox.bot_input`` counts that as outside the organisation), never a cut one."""
    if not any(k in extra for k in ("to", "cc", "reply_to")):
        return None
    out: list[str] = []
    seen: set[str] = set()
    for key in ("to", "cc", "reply_to"):
        for addr in extra.get(key) or ():
            addr = str(addr or "")
            if len(addr) > 200:
                return None
            if addr and addr not in seen:
                if len(out) >= MAX_RECIPIENTS:
                    return None
                seen.add(addr)
                out.append(addr)
    return out


def _heat(value: Any) -> Optional[dict]:
    """An item's heat ``{"value": number, "unit": str}`` when it is one, else None."""
    if not isinstance(value, dict):
        return None
    number, unit = value.get("value"), value.get("unit")
    if isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(number):
        return None
    return {"value": number, "unit": unit} if isinstance(unit, str) and unit else None


def item_ref(msg: Message) -> ThreadRef:
    """The thread an item of *msg* is grouped by and answered in (module docstring)."""
    data = msg.thread.data
    if msg.is_group and msg.mentions_me and data.get("channel") and not data.get("thread_ts"):
        return msg.thread.of_one(msg.external_id.partition(":")[2])
    return msg.thread


def message_to_item_row(source_id: str, msg: Message, lane: Lane, floor: Optional[Lane],
                        *, origin: str = "pull", state: ItemState = ItemState.OPEN,
                        reason: str = "", producer: Optional[str] = None,
                        triaged: bool = False, product_notice: bool = False,
                        confidence: Optional[int] = None) -> dict:
    """A new ``inbox_items`` row for one message. Only facts the UI shows are kept: the
    excerpt is the first 2,000 characters (drafts and sends fetch the thread again).
    ``product_notice``: written by the product's own Slack delivery bot (meta
    ``product_notice``)."""
    stamp, ref = ts(now()), item_ref(msg)
    meta = {"is_direct": msg.is_direct, "mentions_me": msg.mentions_me, "is_bot": msg.is_bot,
            "is_bulk": msg.is_bulk, "watched": msg.watched, "is_group": msg.is_group,
            "where": _short(msg.extra.get("where")), "author_role": _short(msg.extra.get("author_role"))}
    if msg.is_group:
        meta.update(group_name=_short(msg.extra.get("channel_name")), group_dm=bool(msg.extra.get("group_dm")))
    if msg.extra.get("external"):
        meta["external"] = True     # the source says the author is outside the organisation
    if msg.extra.get("automatic"):
        meta["automatic"] = True    # written by a machine (a Bot never answers it on its own)
    heat = _heat(msg.extra.get("heat"))
    if heat is not None:
        meta["heat"] = heat         # a repeat pull raises it (db.inbox_insert_items)
    recipients = _recipients(msg.extra)
    if recipients is not None:
        meta["recipients"] = recipients
    if producer:
        meta["producer"] = producer
    if confidence is not None:
        meta["confidence"] = confidence     # a proposed reply's, 0-10 (core.inbox.submit)
    if product_notice:
        meta["product_notice"] = True
    return {
        "id": new_id("it"), "source_id": source_id, "external_id": msg.external_id,
        "source_kind": ref.source_kind, "thread_key": ref.key(),
        "thread_ref": ref_to_json(ref), "origin": origin,
        "author": _short(msg.author_name or msg.author_id), "author_id": _short(msg.author_id),
        "received_at": ts(msg.received_at), "title": _short(msg.title, 500),
        "excerpt": (msg.text or "")[:EXCERPT_CHARS], "url": _short(msg.url, 2_000),
        "meta": json.dumps(meta, ensure_ascii=False), "lane": lane.value,
        "rule_lane": lane.value, "floor": floor.value if floor else None, "priority": 3,
        "reason": reason, "state": state.value, "snooze_until": None,
        "triaged_at": stamp if triaged else None, "answered_at": None,
        "created_at": stamp, "updated_at": stamp,
    }


async def rekey_threads() -> int:
    """Rows stored before a change to ``ThreadRef.key`` get the key their own
    ``thread_ref`` gives now (mail rows were keyed per message). Only the derived
    ``thread_key`` column changes; ``thread_ref``, the source of it, is kept. Returns the
    number of rows rekeyed."""
    from database import db
    changed = 0
    for row in await db.inbox_thread_keys():
        try:
            key = ref_from_json(row["thread_ref"]).key()
        except (ValueError, KeyError, TypeError):
            continue
        if key != row["thread_key"]:
            await db.inbox_set_thread_key(row["id"], key)
            changed += 1
    return changed


def _repaired(row: dict) -> dict:
    """A mail row with its title and excerpt decoded again when their bytes were read as
    Latin-1 (``core/inbox/mojibake.py``). Rows stored before a repair are not refetched, so
    it is applied on read; it changes nothing in clean text and nothing in the database."""
    if row.get("source_kind") != "mail":
        return row
    title, excerpt = row.get("title"), row.get("excerpt")
    fixed_title = undo_latin1(title) if title else title
    fixed_excerpt = undo_latin1(excerpt) if excerpt else excerpt
    if fixed_title == title and fixed_excerpt == excerpt:
        return row
    return {**row, "title": fixed_title, "excerpt": fixed_excerpt}


def item_message(row: dict) -> Message:
    """The stored part of an item as a ``Message`` (the excerpt, not the full text; of
    ``extra`` only the ``heat``, when the item has one)."""
    row = _repaired(row)
    meta = json.loads(row.get("meta") or "{}")
    heat = _heat(meta.get("heat"))
    return Message(
        external_id=row["external_id"], thread=ref_from_json(row["thread_ref"]),
        author_id=row["author_id"], author_name=row["author"],
        received_at=parse_ts(row["received_at"]) or now(), text=row["excerpt"],
        url=row["url"], title=row["title"], is_direct=bool(meta.get("is_direct")),
        mentions_me=bool(meta.get("mentions_me")), is_bot=bool(meta.get("is_bot")),
        is_bulk=bool(meta.get("is_bulk")), watched=bool(meta.get("watched")),
        is_group=bool(meta.get("is_group")),
        extra={"heat": heat} if heat is not None else {})


def _repo(row: dict) -> str:
    """The repository of a code host's item, from its thread; "" when it names none."""
    try:
        data = json.loads(row.get("thread_ref") or "{}").get("data") or {}
        return str(data.get("repo") or "")
    except (ValueError, AttributeError):
        return ""


def _where(row: dict, meta: dict) -> str:
    if meta.get("where"):
        return str(meta["where"])
    label = channel_label(row["source_kind"])
    if row["source_kind"] == "github" and (repo := _repo(row)):
        return repo
    if meta.get("is_direct"):
        return _t("dm", label=label)
    if meta.get("mentions_me"):
        return _t("mention", label=group_label(meta) or label)
    return label


def group_label(meta: dict) -> str:
    """A group as people name it: ``#channel``, or the members of a group DM; "" unknown."""
    name = str(meta.get("group_name") or "")
    return f"#{name}" if name and not meta.get("group_dm") and not name.startswith("#") else name


def source_down(source: Optional[dict]) -> bool:
    """Whether the source cannot be read now: what is stored of it may have changed since."""
    return bool(source) and source.get("health") in (SourceHealth.AUTH_FAILED.value, SourceHealth.ERROR.value)


def draft_outdated(item: dict, draft: dict) -> bool:
    """Whether others wrote on in the conversation after it was read for *draft* (``moved_at``)."""
    moved = str(json.loads(item.get("meta") or "{}").get("moved_at") or "")
    return bool(moved) and draft_read_at(item, draft) < moved


def draft_read_at(item: dict, draft: dict) -> str:
    """When the conversation was read for *draft*: kept for the latest one (meta
    ``draft_read``), else when the draft was stored."""
    read = json.loads(item.get("meta") or "{}").get("draft_read") or {}
    return str((read.get("at") if read.get("id") == draft.get("id") else "") or draft.get("created_at") or "")


def _answered(row: dict, meta: dict) -> Optional[dict]:
    answered = meta.get("answered")
    if row["state"] != ItemState.REPLIED.value or not isinstance(answered, dict):
        return None
    return {k: str(answered.get(k) or "") for k in ("how", "at", "url", "where", "emoji")}


def item_out(row: dict, source: Optional[dict] = None, auto: Optional[dict] = None) -> dict:
    """An item as ``schemas.inbox.ItemOut`` fields (a mail item's title and excerpt, and
    the ``ask`` made from them, repaired as in ``_repaired``). *source*: its source's row, for
    whether it can be read now; *auto*: its automatic reply (``auto_reply.views.for_items``)."""
    row = _repaired(row)
    meta = json.loads(row.get("meta") or "{}")
    received = parse_ts(row["received_at"]) or now()
    ask = row["reason"] or row["title"] or " ".join((row["excerpt"] or "").split())[:120]
    return {
        "id": row["id"], "lane": row["lane"], "state": row["state"],
        "source_id": row["source_id"], "source_kind": row["source_kind"],
        "bot": owner_of(row["source_kind"]),
        "channel_label": channel_label(row["source_kind"]), "author": row["author"],
        "author_id": row.get("author_id") or "",
        "author_role": str(meta.get("author_role") or ""), "where": _where(row, meta),
        "received_at": row["received_at"], "late": now() - received > LATE_AFTER,
        "ask": ask, "ask_sub": row["title"] if row["reason"] else "",
        "excerpt": row["excerpt"], "url": row["url"], "priority": int(row["priority"]),
        "producer": meta.get("producer"),
        "needs_action": bool(meta.get("needs_action")), "due": _due(meta.get("due")),
        "due_passed": agenda.passed(str(meta.get("due") or "")),
        "thread_count": max(1, int(row.get("thread_count") or 1)),
        "floor_reason": str(meta.get("floor_reason") or ""),
        "when": agenda.when(row), "batch": agenda.batch(row),
        "confidence": _confidence(row, meta),
        "checked_at": max(str(meta.get("checked_at") or ""), row["created_at"]),
        "source_down": source_down(source), "moved_at": meta.get("moved_at"),
        "answered": _answered(row, meta), "auto": auto,
    }


def group_out(row: dict, source: Optional[dict] = None) -> dict:
    """A group's entry (``core/inbox/groups.py``) as ``schemas.inbox.GroupOut`` fields."""
    group = json.loads(row.get("meta") or "{}").get("group") or {}
    return {"id": row["id"], "source_id": row["source_id"], "source_kind": row["source_kind"],
            "channel_label": channel_label(row["source_kind"]), "name": row["title"],
            "people": [str(p) for p in group.get("people") or []], "messages": int(group.get("messages") or 0),
            "summary": row["excerpt"], "summary_until": group.get("summary_until"),
            "received_at": row["received_at"], "url": row["url"], "source_down": source_down(source)}


#: a proposal's confidence as a producer wrote it into its question before submissions had a
#: field for it ("... 7/10 ...")
_CONFIDENCE_TEXT = re.compile(r"(?<!\d)(10|\d)/10(?!\d)")


def _confidence(row: dict, meta: dict) -> Optional[int]:
    """How sure the producer of a proposed reply is, 0-10; None when it did not say."""
    if row["lane"] != Lane.PROPOSED.value:
        return None
    value = meta.get("confidence")
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    found = _CONFIDENCE_TEXT.search(row["reason"] or "")
    return int(found.group(1)) if found else None


def _due(value: Any) -> Optional[str]:
    """A triage ``due`` date as YYYY-MM-DD, or None when it is not one."""
    text = str(value or "").strip()[:10]
    try:
        return datetime.strptime(text, "%Y-%m-%d").strftime("%Y-%m-%d") if text else None
    except ValueError:
        return None


def quiet_senders(row: dict) -> frozenset[str]:
    """The senders the person said never wait on a reply (the source's ``quiet_senders``
    option, lowercased): their messages are never put in REPLY."""
    try:
        options = json.loads(row.get("config") or "{}")
    except ValueError:
        return frozenset()
    values = options.get("quiet_senders") if isinstance(options, dict) else None
    return frozenset(str(v).strip().lower() for v in values or [] if str(v).strip())


def delivery_bot_ids(row: dict) -> frozenset[str]:
    """The Slack ids of the product's own delivery bot that posted into this source's DM
    with the person (the source's ``delivery_bot_ids``, lowercased): their messages are
    never items (module docstring)."""
    try:
        options = json.loads(row.get("config") or "{}")
    except ValueError:
        return frozenset()
    values = options.get("delivery_bot_ids") if isinstance(options, dict) else None
    if not isinstance(values, list):
        return frozenset()
    return frozenset(str(v).strip().lower() for v in values if str(v).strip())


async def remember_delivery_bot(source_id: str, ids: Any) -> bool:
    """Keep *ids* (the delivery bot's Slack user id, and its bot id when known) in the
    source's ``delivery_bot_ids``, once each, the newest ``MAX_DELIVERY_BOT_IDS``. True when
    the config changed. The other options are kept as they are."""
    from database import db
    wanted = [str(i).strip() for i in ids or () if str(i or "").strip()]
    row = await db.inbox_get_source(source_id)
    if not wanted or row is None:
        return False
    try:
        options = json.loads(row.get("config") or "{}")
    except ValueError:
        options = {}
    if not isinstance(options, dict):
        options = {}
    known = [str(v) for v in options.get("delivery_bot_ids") or [] if str(v).strip()] \
        if isinstance(options.get("delivery_bot_ids"), list) else []
    lowered = {k.lower() for k in known}
    added = [i for i in dict.fromkeys(wanted) if i.lower() not in lowered]
    if not added:
        return False
    options["delivery_bot_ids"] = (known + added)[-MAX_DELIVERY_BOT_IDS:]
    await db.inbox_update_source(source_id, ts(now()), config=json.dumps(options, ensure_ascii=False))
    return True


def woken_meta(row: dict, at: datetime) -> str:
    """The item's meta for opening it again at *at*: ``woken_at`` set (its age counts from
    then), ``still_open_at`` too (only what the person says after it answers it), and how it
    ended before (``expired_at``, ``answered``) removed."""
    try:
        meta = json.loads(row.get("meta") or "{}")
    except ValueError:
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    meta["woken_at"] = meta["still_open_at"] = ts(at)
    for ended in ("expired_at", "answered", "reactions_seen"):
        meta.pop(ended, None)
    return json.dumps(meta, ensure_ascii=False)


async def sweep_items(at: Optional[datetime] = None) -> dict:
    """Dismiss the open items older than ``ITEM_TTL_DAYS`` and the open items of a source's
    delivery bots (module docstring). Never the person's action: no owner feedback, no
    send. Returns ``{"expired", "notices"}``; a failure is logged and swept again next time."""
    from database import db
    current = at or now()
    out = {"expired": 0, "notices": 0}
    try:
        out["expired"] = await db.inbox_expire_items(
            ts(current - timedelta(days=ITEM_TTL_DAYS)), ts(current))
        for row in await db.inbox_list_sources():
            ids = delivery_bot_ids(row)
            if ids:
                out["notices"] += await db.inbox_dismiss_authors(row["id"], sorted(ids), ts(current))
    except Exception as exc:  # noqa: BLE001 — the list still answers; the next sweep tries again
        logger.warning("inbox: sweeping old items failed (%s)", type(exc).__name__)
    if out["expired"] or out["notices"]:
        logger.info("inbox: %d items expired, %d product notices dismissed",
                    out["expired"], out["notices"])
    return out


async def settle_items(at: Optional[datetime] = None) -> None:
    """Before a list or the counts answer: snoozed items due again are woken
    (``inbox_wake_snoozed``, which records ``woken_at``), build notices kept from before go
    out of the lists, then ``sweep_items``."""
    from database import db
    current = at or now()
    await db.inbox_wake_snoozed(ts(current))
    await db.inbox_skip_build_notices(ts(current))
    await sweep_items(current)


# ── sends ────────────────────────────────────────────────────────────────────

_UNHEALTHY = {SourceHealth.AUTH_FAILED.value, SourceHealth.ERROR.value, SourceHealth.READ_ONLY.value}


def split_origin(origin: str) -> tuple[str, Optional[str]]:
    """``click`` -> (click, None); ``auto:<producer>`` -> (auto, producer)."""
    kind, _, producer = (origin or "").partition(":")
    return ("auto", producer or None) if kind == "auto" else ("click", None)


async def send_out(row: dict, *, item: Optional[dict] = None,
                   source: Optional[dict] = None) -> dict:
    """A send as ``schemas.inbox.SendOut`` fields."""
    from database import db
    item = item or await db.inbox_get_item(row["item_id"]) or {}
    source = source if source is not None else (await db.inbox_get_source(row["source_id"]) or {})
    origin, producer = split_origin(row["origin"])
    target = json.loads(row.get("target") or "{}")
    kind = item.get("source_kind") or source.get("kind") or ""
    reply_item = None
    if row["status"] == "sent" and item:
        reply_item = await db.inbox_later_item(row["source_id"], item["thread_key"],
                                               row["sent_at"] or row["created_at"])
    return {
        "id": row["id"], "item_id": row["item_id"], "origin": origin, "producer": producer,
        "status": row["status"], "to_label": str(target.get("label") or ""),
        "source_kind": kind, "channel_label": channel_label(kind), "text": row["text"],
        "url": row["url"] or "", "created_at": row["created_at"], "sent_at": row["sent_at"],
        "error": row["error"] or "",
        "blocked_by_source": row["status"] == "failed" and (
            not source or source.get("health") in _UNHEALTHY or not source.get("can_send")),
        "has_reply": reply_item is not None, "reply_item_id": reply_item,
    }


# ── sources out, counts ──────────────────────────────────────────────────────

def source_out(row: dict, *, feeds: Optional[int] = None,
               latency: Optional[dict] = None) -> dict:
    """A source as ``schemas.inbox.SourceOut`` fields. ``fix`` is shown only for a source
    that needs signing in again or fails; for a read-only source the same column holds its
    ``status_detail``. ``latency``: the source's entry of ``latency_by_source``.
    ``stalled_since`` / ``problem``: when a failing conversation source last pulled, if it is
    stalled (``core/inbox/health.stalled_since``), and its last error in plain words
    (``health.plain_problem``)."""
    from core.inbox import health
    stalled = health.stalled_since(row)
    me = identity_from_row(row)
    identity = (me.display or (sorted(me.ids)[0] if me.ids else "")) if me else ""
    options = json.loads(row.get("config") or "{}")
    if row["id"] == FEED_SOURCE_ID:
        detail = _count("feeds", feeds) if feeds is not None else ""
    else:
        parts = []
        for key in ("watched_channels", "watched_repos"):
            if isinstance(options.get(key), list) and options[key]:
                parts.append(_count(key, len(options[key])))
        detail = " · ".join(parts)
    read_only = row["health"] == SourceHealth.READ_ONLY.value
    return {
        "id": row["id"], "kind": row["kind"], "bot": owner_of(row["kind"]),
        "channel_label": channel_label(row["kind"]),
        "backend": row["backend"], "identity": identity, "interval_s": int(row["interval_s"]),
        "health": row["health"], "fix": "" if read_only else (row["fix"] or ""),
        "last_pull_at": row["last_pull_at"],
        "last_error": row["last_error"] or "", "can_send": bool(row["can_send"]),
        "stalled_since": ts(stalled) if stalled is not None else None,
        "problem": health.plain_problem(row),
        "detail": detail, "status_detail": (row["fix"] or "") if read_only else "",
        "enabled": bool(row["enabled"]),
        "options": {k: v for k, v in options.items() if k in SHOWN_OPTIONS} if isinstance(options, dict) else {},
        "latency": latency,
    }


def _percentile(values: list[float], q: float) -> Optional[int]:
    """The nearest-rank *q* percentile of *values* in whole seconds, None when empty."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, -(-int(q * 100) * len(ordered) // 100))   # ceil(q * n), at least 1
    return int(round(ordered[min(rank, len(ordered)) - 1]))


async def latency_by_source(days: int = LATENCY_DAYS) -> dict[str, dict]:
    """Per source id: p50 / p90 seconds from arrival to stored and to the first draft, and
    how many items each is over, for the pulled items stored in the last *days* days
    (``schemas.inbox.SourceLatency`` fields). A source with no such item is absent."""
    from database import db
    samples = await db.inbox_latency_samples(ts(now() - timedelta(days=days)))
    stored: dict[str, list[float]] = {}
    drafted: dict[str, list[float]] = {}
    for r in samples:
        if r["stored_s"] is not None:
            stored.setdefault(r["source_id"], []).append(max(0.0, float(r["stored_s"])))
        if r["draft_s"] is not None:
            drafted.setdefault(r["source_id"], []).append(max(0.0, float(r["draft_s"])))
    out: dict[str, dict] = {}
    for sid in set(stored) | set(drafted):
        a, b = stored.get(sid, []), drafted.get(sid, [])
        out[sid] = {"stored_p50_s": _percentile(a, 0.5), "stored_p90_s": _percentile(a, 0.9),
                    "stored_n": len(a), "draft_p50_s": _percentile(b, 0.5),
                    "draft_p90_s": _percentile(b, 0.9), "draft_n": len(b), "days": days}
    return out


async def latency_overall(days: int = LATENCY_DAYS) -> dict:
    """``latency_by_source``'s figures pooled over the Inbox Bot's sources (Slack, mail:
    ``core.inbox.owners``): p90 seconds from arrival to stored and to the first
    draft, and how many items each is over. The Inbox Bot's measures (design
    2026-11-27-bots §8.5); once a Bot drafts ahead, the second is when a draft was ready."""
    from database import db
    samples = await db.inbox_latency_samples(ts(now() - timedelta(days=days)))
    conversation = {r["id"] for r in await db.inbox_list_sources()
                    if r["category"] == SourceCategory.CONVERSATION.value and owner_of(r["kind"]) == INBOX}
    stored = [max(0.0, float(r["stored_s"])) for r in samples
              if r["source_id"] in conversation and r["stored_s"] is not None]
    drafted = [max(0.0, float(r["draft_s"])) for r in samples
               if r["source_id"] in conversation and r["draft_s"] is not None]
    return {"stored_p90_s": _percentile(stored, 0.9), "stored_n": len(stored),
            "draft_p90_s": _percentile(drafted, 0.9), "draft_n": len(drafted), "days": days}


def status_detail_of(source: Any) -> str:
    """The source's optional ``status_detail()`` ('' when it has none or it fails)."""
    fn = getattr(source, "status_detail", None)
    if not callable(fn):
        return ""
    try:
        return str(fn() or "")[:300]
    except Exception as exc:  # noqa: BLE001 — an explanation that fails explains nothing
        logger.debug("inbox: status_detail failed (%s)", type(exc).__name__)
        return ""


async def mark_auth_failed(source_id: str, fix: str, error: str) -> None:
    """The source's credentials expired (a pull, or a send refused for them): Needs You
    shows ``fix``; the runner tries again at the next interval."""
    from database import db
    await db.inbox_update_source(source_id, ts(now()), health=SourceHealth.AUTH_FAILED.value,
                                 fix=str(fix or "")[:300], last_error=str(error or "")[:500])


class SendInFlight(Exception):
    """A send of the source is reserved: it is being sent now."""


async def delete_source_rows(source_id: str) -> Optional[dict]:
    """Remove a source with its items, drafts, sends and feedback, in one write
    (``db.inbox_delete_source``). Returns the counts removed, ``None`` when there is no
    such source; raises ``SendInFlight`` while one of its sends is reserved."""
    from database import db
    removed = await db.inbox_delete_source(source_id)
    if removed is not None and removed.get("in_flight"):
        raise SendInFlight(source_id)
    return removed


async def purge_send(send_id: str) -> None:
    """Remove one send row (a reservation made for a source removed meanwhile)."""
    from database import db
    await db.inbox_delete_send(send_id)


async def counts(owner: Optional[str] = None) -> dict:
    """``schemas.inbox.InboxCounts`` fields; *owner*: only that Bot's sources
    (``core.inbox.owners``). Snoozed items due again are woken and old items swept first
    (``settle_items``)."""
    from database import db
    current = now()
    await settle_items(current)
    items = await db.inbox_item_counts(ts(current - timedelta(hours=24)), owner)
    sends = await db.inbox_send_counts(ts(current - timedelta(days=7)), owner)
    sources = [s for s in await db.inbox_list_sources() if owner in (None, owner_of(s["kind"]))]
    pulls = [s["last_pull_at"] for s in sources if s["last_pull_at"]]
    return {
        "reply": items.get(Lane.REPLY.value, 0), "proposed": items.get(Lane.PROPOSED.value, 0),
        "aware": items.get(Lane.AWARE.value, 0), "trend": items.get(Lane.TREND.value, 0),
        "sends_need_you": sends["need_you"], "skipped": items.get("skipped", 0),
        "unhealthy_sources": [s["id"] for s in sources if s["enabled"]
                              and s["health"] in (SourceHealth.AUTH_FAILED.value,
                                                  SourceHealth.ERROR.value)],
        "updated_at": max(pulls) if pulls else None,
    }
