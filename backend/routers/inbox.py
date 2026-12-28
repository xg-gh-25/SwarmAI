"""Inbox API (``/api/inbox``): the routes of ``schemas/inbox.py``.

Design: ``docs/design/2026-11-20-inbox.md`` §7-§8. The route list and the shapes are the
contract in ``schemas/inbox.py``; the domain work is in ``core/inbox/`` (store, runner,
send, caller).

- The routes that send or unlock a send (``/items/{id}/send``, ``/sends/{id}/not-sent``,
  ``/sends/{id}/resend``) are the person's decision: ``core.caller_identity.require_person``
  on the request's caller, 403 for an agent, a job, the system or a keyless caller. The
  other writes (``/redraft``, ``/action``, ``/items/actions``, ``/sources/{id}/retry``,
  ``/refresh``) need only a caller credential, which ``middleware/caller_identity.py``
  requires of every write (401 without one).
- ``POST /items/{id}/draft/shown`` records that the desktop UI displayed a draft to the
  person (design ``docs/design/2026-11-27-bots.md`` §18 item 8, §22): the person's decision
  like ``/send``, then the draft must be that item's and the sha the sha256 of its text,
  else 409 and nothing is recorded. It is the only writer of a draft's ``shown_at`` /
  ``shown_sha``. ``GET /items/{id}/draft`` has no caller check and
  makes the draft on its first read, so it never counts as the draft being shown.
- Their 409 answers carry ``detail`` = ``schemas.inbox.SendRefusalOut``:
  ``target_changed`` (with the fresh ``target``), ``redacted`` (with ``spans``),
  ``not_open``, ``cannot_send``, ``not_unknown``, ``not_failed``, ``source_removed``. A
  caller refused is 403 ``{"detail": "<what> is the person's decision ...", "code":
  "not_the_person"}``. A refused
  source write carries ``SourceRefusalOut`` (with the source's ``fix`` when its ``whoami``
  failed); adding, changing and removing sources is ``core/inbox/connect.py``.
- The source writes (add, change, remove, store a secret) are the person's decision too:
  they decide whose messages are read and whose credentials are used. Listing what can be
  connected is a read (it starts the configured MCP servers to list their tools).
- The draft's history is the person's own messages of the thread plus, when the source
  offers ``own_messages_to(thread)``, their recent messages to the one person a reply to
  this thread reaches (the source returns none when a reply reaches anyone else: a channel
  thread, a Reply-To elsewhere); any message by someone else is dropped before drafting.
- Feed configuration (``/api/inbox/feeds``, moved from the deleted Community page): its
  bodies, validation and status codes are the old ones, every write goes through the one
  write path ``jobs.config_io.mutate_config``. A feed is fetched by a scheduled job, so a
  job's caller may not write one (``core.caller_policy.refuse_job``, 403); any other caller
  with a credential may.
- Blocking work (config.yaml reads and writes) runs on ``executors.run_nav``; nothing
  blocks the event loop.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from datetime import datetime, time as dtime, timedelta
from typing import Literal, Optional, Union

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from core import caller_identity, caller_policy, executors
from core.inbox import connect, drafting, feedback, groups, heat, runner, send, store
from core.inbox.auto_reply import views as auto_reply
from core.inbox.models import ItemState, Lane, Message, SendStatus, SourceHealth
from schemas.inbox import (
    AvailableSourceOut,
    DraftOut,
    DraftShownOut,
    DraftShownRequest,
    FeedOut,
    FeedsOut,
    GroupOut,
    InboxCounts,
    ItemActionRequest,
    ItemBrief,
    ItemHeat,
    ItemOut,
    ItemsActionOut,
    ItemsActionRequest,
    RisingItem,
    SecretRequest,
    SendOut,
    SendRefusalBody,
    SendRefusalOut,
    SendRequest,
    SendsOut,
    SourceCreateRequest,
    SourceDeletedOut,
    SourceOut,
    SourcePatchRequest,
    SourceRefusalBody,
    SourceRefusalOut,
    TargetOut,
    TrendDay,
    TrendPoint,
    TrendSource,
    TrendSummaryOut,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/inbox", tags=["inbox"])

SNOOZE_S = 3 * 3600
#: 403 of a person-only route: ``{"detail": "<what> is the person's decision (asked by: <kind>)"}``
_NOT_THE_PERSON = {"description": "the caller is not the person (caller_identity.NotThePerson)"}
_SEND_ERRORS = {403: _NOT_THE_PERSON, 409: {"model": SendRefusalBody}}
_SOURCE_ERRORS = {400: {"model": SourceRefusalBody}, 403: _NOT_THE_PERSON,
                  404: {"model": SourceRefusalBody}, 409: {"model": SourceRefusalBody},
                  422: {"model": SourceRefusalBody}}


#: whose items, sends or counts a read asks for (core.inbox.owners); absent: every source's
BotName = Literal["inbox", "github", "signals"]


def _the_person(request: Request, what: str) -> None:
    """Design §8 step 0: only the person may send, record a draft as shown, or change a
    source (``caller_identity.require_person``: 403 for any other caller)."""
    caller_identity.require_person(caller_identity.of_request(request), what)


def _no_job(request: Request) -> None:
    """A feed write creates or changes a scheduled job: a job may not (403)."""
    caller_policy.refuse_job(caller_identity.of_request(request), "create or change a feed's job")


def _refused(exc: send.SendRefused) -> HTTPException:
    extra = exc.extra
    return HTTPException(status_code=exc.status, detail=SendRefusalOut(
        code=exc.code, message=exc.message, spans=extra.get("spans") or [],
        target=extra.get("target")).model_dump())


async def _item(item_id: str) -> dict:
    from database import db
    row = await db.inbox_get_item(item_id)
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "no such item"})
    return row


# ── counts and items ─────────────────────────────────────────────────────────

@router.get("/counts", response_model=InboxCounts)
async def get_counts(bot: Optional[BotName] = None) -> InboxCounts:
    return InboxCounts(**await store.counts(bot))


@router.get("/items", response_model=Union[list[ItemOut], list[ItemBrief]])
async def list_items(lane: Literal["reply", "proposed", "aware", "trend"] = Query(...),
                     bot: Optional[BotName] = None,
                     q: str = Query("", max_length=200),
                     brief: bool = False) -> list[ItemOut] | list[ItemBrief]:
    """The open items of a lane. ``brief``: only what a row shows before it is opened."""
    from database import db
    await store.settle_items()   # snoozed items due again woken, old items swept
    sources = {s["id"]: s for s in await db.inbox_list_sources()}
    rows = await db.inbox_list_items(lane, owner=bot, query=q.strip())
    auto = await auto_reply.for_items([r["id"] for r in rows]) if lane == "reply" and bot == "inbox" else {}
    out = ItemBrief if brief else ItemOut
    return [out(**store.item_out(r, sources.get(r["source_id"]), auto.get(r["id"]))) for r in rows]


def _week_ago() -> str:
    return store.ts(store.now() - timedelta(days=store.ITEM_TTL_DAYS))


@router.get("/answered", response_model=list[ItemOut])
async def list_answered(bot: Optional[BotName] = None) -> list[ItemOut]:
    """What the person answered outside the app in the last week, newest first."""
    from database import db
    return [ItemOut(**store.item_out(r)) for r in await db.inbox_answered(_week_ago(), bot)]


@router.get("/groups", response_model=list[GroupOut])
async def list_groups(bot: Optional[BotName] = None) -> list[GroupOut]:
    """What groups said lately without naming the person, one entry a group."""
    from database import db
    sources = {s["id"]: s for s in await db.inbox_list_sources()}
    rows = await db.inbox_group_entries(state=ItemState.OPEN.value, since=_week_ago(), owner=bot)
    return [GroupOut(**store.group_out(r, sources.get(r["source_id"]))) for r in rows]


@router.get("/items/{item_id}", response_model=ItemOut)
async def get_item(item_id: str) -> ItemOut:
    """One item whole: what a row of a ``brief`` list says once it is opened."""
    from database import db
    item = await _item(item_id)
    return ItemOut(**store.item_out(item, await db.inbox_get_source(item["source_id"])))


@router.get("/items/{item_id}/target", response_model=TargetOut)
async def get_target(item_id: str) -> TargetOut:
    try:
        return TargetOut(**await send.target_for(item_id))
    except send.SendRefused as exc:
        raise _refused(exc)


_draft_locks: dict[tuple[int, str], asyncio.Lock] = {}


def _evidence(raw: object) -> list[dict]:
    """A draft row's ``evidence`` JSON as DraftOut rows; anything unreadable is none."""
    try:
        rows = json.loads(raw) if isinstance(raw, str) and raw else []
    except ValueError:
        return []
    return [{"text": str(r.get("text") or ""), "brain": str(r.get("brain") or ""),
             "unit": str(r.get("unit") or "")}
            for r in rows if isinstance(r, dict) and r.get("text")] if isinstance(rows, list) else []


#: signed out, or connected to read only
_SENDS_NOTHING = (SourceHealth.AUTH_FAILED.value, SourceHealth.READ_ONLY.value)


async def _known_target(row: dict, item: dict) -> Optional[TargetOut]:
    """The recipient a draft was written for (``drafting.prepare_draft`` keeps it), without
    asking the source. ``can_send`` is false when the source is known to send nothing now."""
    from database import db
    if not row.get("target_sha"):
        return None
    try:
        kept = json.loads(row.get("target") or "{}")
        source = await db.inbox_get_source(item["source_id"])
        return TargetOut(**kept, target_sha=row["target_sha"],
                         can_send=source is not None and source["health"] not in _SENDS_NOTHING)
    except (ValueError, TypeError):     # another version's: the source is asked, as without one
        return None


async def _draft_out(row: dict) -> DraftOut:
    from database import db
    item = await db.inbox_get_item(row["item_id"]) or {}
    return DraftOut(id=row["id"], item_id=row["item_id"], text=row["text"], lang=row["lang"] or "",
                    note=row["note"] or "", created_at=row["created_at"],
                    evidence=_evidence(row.get("evidence")), read_at=store.draft_read_at(item, row),
                    target=await _known_target(row, item) if item else None)


async def _make_draft(item: dict) -> dict:
    """One draft from the thread fetched fresh (``core.inbox.drafting.prepare_draft``:
    the only context is that thread and the person's own messages, design §6.3)."""
    try:
        return await drafting.prepare_draft(item)
    except drafting.DraftUnavailable as exc:
        raise HTTPException(status_code=exc.status, detail={"code": exc.code,
                                                            "message": exc.message}) from None


@router.get("/items/{item_id}/draft", response_model=DraftOut)
async def get_draft(item_id: str) -> DraftOut:
    """The latest draft; the first read makes one (one at a time per item), and so does one
    after others wrote on in the conversation: a draft from before is never offered."""
    from database import db
    item = await _item(item_id)
    lock = _draft_locks.setdefault((id(asyncio.get_running_loop()), item_id), asyncio.Lock())
    async with lock:
        latest = await db.inbox_latest_draft(item_id)
        if latest is not None and store.draft_outdated(item, latest):
            latest = None
        return await _draft_out(latest or await _make_draft(item))


@router.post("/items/{item_id}/redraft", response_model=DraftOut)
async def redraft(item_id: str) -> DraftOut:
    return await _draft_out(await _make_draft(await _item(item_id)))


def _text_sha(text: str) -> str:
    """The sha256 (hex) of a draft's UTF-8 text: what the desktop UI reports as shown."""
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


@router.post("/items/{item_id}/draft/shown", response_model=DraftShownOut, responses=_SEND_ERRORS)
async def mark_draft_shown(item_id: str, body: DraftShownRequest, request: Request) -> DraftShownOut:
    """The desktop UI displayed this draft to the person (module docstring). Only the
    person; the draft must be the item's and the sha its text's; the first time is
    kept."""
    from database import db
    _the_person(request, "recording a draft as shown")
    await _item(item_id)
    draft = await db.inbox_get_draft(body.draft_id)
    if draft is None or draft["item_id"] != item_id:
        raise HTTPException(status_code=409, detail=SendRefusalOut(
            code="draft_mismatch", message="not a draft of this item").model_dump())
    if body.text_sha != _text_sha(draft["text"]):
        raise HTTPException(status_code=409, detail=SendRefusalOut(
            code="text_mismatch", message="the text shown is not this draft's text").model_dump())
    shown_at = await db.inbox_mark_draft_shown(draft["id"], item_id, body.text_sha,
                                               store.ts(store.now()))
    if shown_at is None:        # deleted between the read and the write
        raise HTTPException(status_code=409, detail=SendRefusalOut(
            code="draft_mismatch", message="not a draft of this item").model_dump())
    return DraftShownOut(draft_id=draft["id"], shown_at=shown_at)


@router.post("/items/{item_id}/send", response_model=SendOut, responses=_SEND_ERRORS)
async def send_reply(item_id: str, body: SendRequest, request: Request) -> SendOut:
    """The person's click (design §8). An automatic reply goes out from no route
    (``core.inbox.auto_reply``)."""
    _the_person(request, "sending a message")
    try:
        return SendOut(**await send.send_item(item_id, body.text, body.target_sha, body.draft_id))
    except send.SendRefused as exc:
        raise _refused(exc)


@router.post("/items/{item_id}/action", response_model=ItemOut)
async def item_action(item_id: str, body: ItemActionRequest) -> ItemOut:
    """One action on a row of a list, applied to every item of its thread in the same lane
    and state (the list shows one row per thread; a PROPOSED draft is only itself).

    - ``later``: snoozed until ``until`` (3 hours, tomorrow 9:00 or next Monday 9:00 local).
    - ``dismiss``: handled elsewhere / not sending; recorded as feedback for triage.
    - ``done``: seen (需要知道).
    - ``to_aware`` (REPLY only): no reply expected; moved to AWARE and recorded as a relane,
      which the next triage of the source reads as an example.
    - ``mute_sender`` (REPLY only): ``to_aware``, plus the sender joins the source's
      ``quiet_senders`` and every open or snoozed REPLY item of that sender moves to AWARE.
    - ``reopen``: a dismissed TREND item, taken back (below); or a ``replied`` item the
      person answered outside the app, still open after all: with it the items of its thread
      closed by the same answer, which closes none of them again (``db.inbox_take_back``).

    A dismissed feed item asks for less like it: the next day's pick reads it
    (``trends.summarize``), and it is no measure of the Inbox Bot's. Any other action has no
    way back here: the page writes it once its own undo is over."""
    from database import db
    item = await _item(item_id)
    stamp = store.now()
    if body.action == "reopen" and item["state"] == ItemState.REPLIED.value:
        if not await db.inbox_take_back(item_id, store.ts(stamp)):
            raise HTTPException(status_code=409, detail={
                "code": "not_answered", "message": "the reply went out from the app"})
        return ItemOut(**store.item_out(await db.inbox_get_item(item_id)))
    if body.action == "reopen":
        if item["lane"] != Lane.TREND.value or not await db.inbox_update_item(
                item_id, store.ts(stamp), expect_state=ItemState.DISMISSED.value, state=ItemState.OPEN.value):
            raise HTTPException(status_code=409, detail={
                "code": "not_dismissed", "message": f"not a dismissed feed item ({item['state']})"})
        await db.inbox_forget_dismissal(item_id)
        return ItemOut(**store.item_out(await db.inbox_get_item(item_id)))
    if item["state"] not in (ItemState.OPEN.value, ItemState.SNOOZED.value):
        raise HTTPException(status_code=409, detail={"code": "not_open",
                                                     "message": f"the item is {item['state']}"})
    if body.action in ("to_aware", "mute_sender") and item["lane"] != Lane.REPLY.value:
        raise HTTPException(status_code=409, detail={"code": "not_reply",
                                                     "message": "only an item waiting on a reply can move"})
    if body.action == "later":
        fields = {"state": ItemState.SNOOZED.value,
                  "snooze_until": store.ts(snooze_until(body.until or "3h", stamp))}
    elif body.action == "dismiss":
        fields = {"state": ItemState.DISMISSED.value, "snooze_until": None}
    elif body.action == "done":
        fields = {"state": ItemState.DONE.value, "snooze_until": None}
    else:
        fields = {"lane": Lane.AWARE.value, "state": ItemState.OPEN.value, "snooze_until": None}
    reopens = fields["state"] == ItemState.OPEN.value

    def _fields(row: dict) -> dict:
        # a snoozed item opened again: its age counts from now (store.ITEM_TTL_DAYS)
        if reopens and row["state"] == ItemState.SNOOZED.value:
            return {**fields, "meta": store.woken_meta(row, stamp)}
        return fields
    if body.action == "dismiss" and item["lane"] != Lane.TREND.value:
        # what the person did, for the Inbox Bot's measures (core.inbox.feedback)
        await feedback.record(item, "dismissed")
    if body.action in ("dismiss", "to_aware", "mute_sender"):
        await db.inbox_insert_feedback({
            "id": store.new_id("fb"), "item_id": item_id, "source_id": item["source_id"],
            "action": "dismiss" if body.action == "dismiss" else "relane",
            "from_lane": item["lane"],
            "to_lane": None if body.action == "dismiss" else Lane.AWARE.value,
            "created_at": store.ts(stamp)})
    if not await db.inbox_update_item(item_id, store.ts(stamp), expect_state=item["state"], **_fields(item)):
        raise HTTPException(status_code=409, detail={"code": "not_open",
                                                     "message": "the item changed meanwhile"})
    # a list row is its thread, except a PROPOSED draft: each is its own decision
    rest = [] if item["lane"] == Lane.PROPOSED.value else [
        r for r in await db.inbox_thread_items(item["source_id"], item["thread_key"],
                                               item["lane"], item["state"])
        if r["id"] != item_id and _there(r, body.as_of)]
    if body.action == "mute_sender" and await _mute_sender(item):
        for state in (ItemState.OPEN.value, ItemState.SNOOZED.value):
            rest += await db.inbox_sender_items(item["source_id"], item["author_id"],
                                                Lane.REPLY.value, state)
    done: set[str] = {item_id}
    for row in rest:
        if row["id"] in done:
            continue
        done.add(row["id"])
        await db.inbox_update_item(row["id"], store.ts(stamp), expect_state=row["state"], **_fields(row))
    return ItemOut(**store.item_out(await db.inbox_get_item(item_id)))


def _there(row: dict, as_of: Optional[datetime]) -> bool:
    """*row* was here when the person acted (*as_of*; None: act on all). The page writes an
    action once its undo is over, so a message can come to the thread in between."""
    return as_of is None or (store.parse_ts(row["created_at"]) or as_of) <= as_of


MAX_QUIET_SENDERS = 500


async def _mute_sender(item: dict) -> bool:
    """Add the item's sender to its source's ``quiet_senders`` (lowercased, once). False
    when the item names no sender (a GitHub notice, a Slack message without a user id):
    nothing is remembered and no other item moves."""
    from database import db
    sender = str(item.get("author_id") or "").strip().lower()
    source = await db.inbox_get_source(item["source_id"])
    if not sender or source is None:
        return False
    options = json.loads(source.get("config") or "{}")
    if not isinstance(options, dict):
        options = {}
    quiet = [str(v) for v in options.get("quiet_senders") or []]
    if sender in quiet:
        return True
    options["quiet_senders"] = (quiet + [sender])[-MAX_QUIET_SENDERS:]
    await db.inbox_update_source(item["source_id"], store.ts(store.now()),
                                 config=json.dumps(options, ensure_ascii=False))
    return True


def snooze_until(until: str, now: datetime) -> datetime:
    """When a snoozed item comes back: ``3h`` from now, ``tomorrow`` at 9:00 local time,
    ``next_week`` on the next Monday at 9:00 local time (a week on when today is Monday)."""
    if until == "3h":
        return now + timedelta(seconds=SNOOZE_S)
    local = now.astimezone()
    days = 1 if until == "tomorrow" else (7 - local.weekday()) or 7
    day = (local + timedelta(days=days)).date()
    # a naive local 9:00 resolved by the system zone on that day, so a DST change in between
    # still lands on 9:00
    return datetime.combine(day, dtime(9, 0)).astimezone()


@router.post("/items/actions", response_model=ItemsActionOut)
async def items_action(body: ItemsActionRequest) -> ItemsActionOut:
    """``done`` for many rows at once ("这一天的都知道了"): each row and the open items of
    its thread in the same lane. A row that is not open is skipped."""
    from database import db
    stamp = store.ts(store.now())
    handled: set[str] = set()
    for item_id in dict.fromkeys(body.ids):
        item = await db.inbox_get_item(item_id)
        if item is None or item["state"] != ItemState.OPEN.value or item_id in handled:
            continue
        if item["origin"] == groups.ORIGIN and body.as_of is not None \
                and (store.parse_ts(item["updated_at"]) or body.as_of) > body.as_of:
            continue        # the group said more, or its lines were made, after the press: not seen yet
        rows = [item] if item["lane"] == Lane.PROPOSED.value else [item] + await db.inbox_thread_items(
            item["source_id"], item["thread_key"], item["lane"], ItemState.OPEN.value)
        for row in rows:
            if row["id"] in handled or (row["id"] != item_id and not _there(row, body.as_of)):
                continue
            if await db.inbox_update_item(row["id"], stamp, expect_state=ItemState.OPEN.value,
                                          state=ItemState.DONE.value, snooze_until=None):
                handled.add(row["id"])
    return ItemsActionOut(handled=len(handled))


# ── sends ────────────────────────────────────────────────────────────────────

@router.get("/sends", response_model=SendsOut)
async def list_sends(filter: Literal["all", "mine", "auto"] = "all",
                     bot: Optional[BotName] = None) -> SendsOut:
    from database import db
    origin = {"all": None, "mine": "click", "auto": "auto"}[filter]
    need = await db.inbox_sends((SendStatus.FAILED.value, SendStatus.UNKNOWN.value), origin=origin,
                                open_items_only=True, owner=bot)
    sent = await db.inbox_sends((SendStatus.SENT.value,), origin=origin,
                                since=store.ts(store.now() - timedelta(days=30)), owner=bot)
    sources = {s["id"]: s for s in await db.inbox_list_sources()}
    counts = await db.inbox_send_counts(store.ts(store.now() - timedelta(days=7)), bot)

    async def out(rows: list[dict]) -> list[SendOut]:
        return [SendOut(**await store.send_out(r, source=sources.get(r["source_id"], {})))
                for r in rows]

    return SendsOut(need_you=await out(need), sent=await out(sent),
                    total_7d=counts["sent"], auto_7d=counts["auto"])


@router.post("/sends/{send_id}/not-sent", response_model=SendOut, responses=_SEND_ERRORS)
async def mark_not_sent(send_id: str, request: Request) -> SendOut:
    _the_person(request, "marking a send as not sent")
    try:
        return SendOut(**await send.not_sent(send_id))
    except send.SendRefused as exc:
        raise _refused(exc)


@router.post("/sends/{send_id}/resend", response_model=SendOut, responses=_SEND_ERRORS)
async def resend(send_id: str, request: Request) -> SendOut:
    _the_person(request, "sending a message again")
    try:
        return SendOut(**await send.resend(send_id))
    except send.SendRefused as exc:
        raise _refused(exc)


# ── trends, sources, refresh ─────────────────────────────────────────────────

def _enabled_feed_count() -> int:
    from jobs.config_io import read_config
    return sum(1 for f in read_config().get("feeds") or []
               if isinstance(f, dict) and f.get("enabled", True) is not False)


#: how many earlier days' picks the External Signals page shows under today's
EARLIER_DAYS = 2
#: how far back its lists of repositories and models go
RISING_DAYS = 7


def _trend_point(stored: dict, less: set[str]) -> TrendPoint:
    """A stored pick. One written before a pick could cite several items names its one item
    itself, and has that as its only source."""
    p = TrendPoint(**stored)
    if not p.sources and (p.item_id or p.url):
        p.sources = [TrendSource(title=p.title, source_label=p.source_label, item_id=p.item_id, url=p.url)]
    for s in p.sources:
        s.less = s.item_id in less
    marked = [s.less for s in p.sources if s.item_id]
    p.less = bool(marked) and all(marked)
    return p


async def _rising() -> tuple[list[RisingItem], list[RisingItem]]:
    """The repositories and the models of the last ``RISING_DAYS`` days, without a model."""
    from database import db
    rows = await db.inbox_items_since(Lane.TREND.value, store.ts(store.now() - timedelta(days=RISING_DAYS)),
                                      5_000, kinds=(*heat.REPOSITORY_KINDS, *heat.MODEL_KINDS))
    items = [store.item_message(r) for r in rows]

    def out(m: Message) -> RisingItem:
        hot = heat.heat_of(m)
        return RisingItem(title=" ".join(m.title.split()) or m.url, description=" ".join(m.text.split())[:300],
                          url=m.url, heat=ItemHeat(value=hot.value, unit=hot.unit) if hot else None)
    return [out(m) for m in heat.repositories(items)], [out(m) for m in heat.models(items)]


@router.get("/trends/summary", response_model=TrendSummaryOut)
async def trend_summary() -> TrendSummaryOut:
    from database import db
    latest = await db.inbox_latest_trend_summary()
    feeds = await executors.run_nav(_enabled_feed_count)
    watched = 0
    for s in await db.inbox_list_sources():
        repos = json.loads(s["config"] or "{}").get("watched_repos")
        if s["enabled"] and isinstance(repos, list):
            watched += len(repos)
    less = {r["id"] for r in await db.inbox_less_like(
        store.ts(store.now() - timedelta(days=EARLIER_DAYS + 7)), 1_000)}
    days = [(d["day"], [_trend_point(p, less) for p in json.loads(d["points"])])
            for d in await db.inbox_trend_summaries(1 + EARLIER_DAYS)]
    repositories, models = await _rising()
    read_from = await db.inbox_count_since("trend", store.ts(store.now() - timedelta(hours=24)), "signals")
    return TrendSummaryOut(generated_at=latest["generated_at"] if latest else None,
                           points=days[0][1] if days else [], day=days[0][0] if days else "",
                           feeds=feeds, watched_repos=watched, read_from=read_from,
                           earlier=[TrendDay(day=day, points=points) for day, points in days[1:]],
                           repositories=repositories, models=models)


async def _sources_out() -> list[SourceOut]:
    from database import db
    feeds = await store.sync_feed_source()
    try:
        latency = await store.latency_by_source()
    except Exception as exc:  # noqa: BLE001 — the channels still list, without the figures
        logger.warning("inbox: latency figures unavailable (%s)", type(exc).__name__)
        latency = {}
    return [SourceOut(**store.source_out(r, feeds=feeds, latency=latency.get(r["id"])))
            for r in await db.inbox_list_sources()]


@router.get("/sources", response_model=list[SourceOut])
async def list_sources() -> list[SourceOut]:
    return await _sources_out()


def _source_refused(exc: connect.ConnectRefused) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=SourceRefusalOut(**exc.detail()).model_dump())


async def _source_out(source_id: str) -> SourceOut:
    for out in await _sources_out():
        if out.id == source_id:
            return out
    raise HTTPException(status_code=404, detail=SourceRefusalOut(
        code="not_found", message="no such source").model_dump())


@router.post("/sources/available", response_model=list[AvailableSourceOut], responses=_SOURCE_ERRORS)
async def available_sources(refresh: bool = False) -> list[AvailableSourceOut]:
    """What this machine can connect without typing anything (``core/inbox/connect.py``;
    it starts the configured MCP servers to list their tools, bounded and cached there).
    A POST although it reads: starting the servers is a side effect, so it needs what every
    write needs (a caller credential, an Origin of the app), which a GET would not."""
    return [AvailableSourceOut(**a) for a in await connect.available(refresh=refresh)]


@router.post("/sources", response_model=SourceOut, responses=_SOURCE_ERRORS)
async def add_source(body: SourceCreateRequest, request: Request) -> SourceOut:
    """Add a conversation source; stored only after its ``whoami`` succeeded."""
    _the_person(request, "adding an Inbox source")
    secrets = {name: value.get_secret_value() for name, value in body.secrets.items()}
    try:
        row = await connect.add(body.kind, body.backend, body.options, secrets)
    except connect.ConnectRefused as exc:
        raise _source_refused(exc)
    return await _source_out(row["id"])


@router.patch("/sources/{source_id}", response_model=SourceOut, responses=_SOURCE_ERRORS)
async def update_source(source_id: str, body: SourcePatchRequest, request: Request) -> SourceOut:
    _the_person(request, "changing an Inbox source")
    try:
        await connect.update(source_id, enabled=body.enabled, interval_s=body.interval_s,
                             lists={"watched_channels": body.watched_channels,
                                    "extra_addresses": body.extra_addresses,
                                    "quiet_senders": body.quiet_senders})
    except connect.ConnectRefused as exc:
        raise _source_refused(exc)
    return await _source_out(source_id)


@router.delete("/sources/{source_id}", response_model=SourceDeletedOut, responses=_SOURCE_ERRORS)
async def delete_source(source_id: str, request: Request) -> SourceDeletedOut:
    _the_person(request, "removing an Inbox source")
    try:
        return SourceDeletedOut(**await connect.remove(source_id))
    except connect.ConnectRefused as exc:
        raise _source_refused(exc)


@router.post("/sources/{source_id}/secret", response_model=SourceOut, responses=_SOURCE_ERRORS)
async def set_source_secret(source_id: str, body: SecretRequest, request: Request) -> SourceOut:
    """Store a token or password of the source; the value is never returned or logged."""
    _the_person(request, "setting an Inbox source's secret")
    try:
        await connect.set_secret(source_id, body.name, body.value.get_secret_value())
    except connect.ConnectRefused as exc:
        raise _source_refused(exc)
    return await _source_out(source_id)


@router.post("/sources/{source_id}/retry", response_model=SourceOut)
async def retry_source(source_id: str) -> SourceOut:
    from database import db
    if await db.inbox_get_source(source_id) is None:
        await store.sync_feed_source()
        if await db.inbox_get_source(source_id) is None:
            raise HTTPException(status_code=404, detail={"code": "not_found",
                                                         "message": "no such source"})
    await runner.pull_now([source_id])
    for out in await _sources_out():
        if out.id == source_id:
            return out
    raise HTTPException(status_code=404, detail={"code": "not_found", "message": "no such source"})


@router.post("/refresh", response_model=InboxCounts)
async def refresh() -> InboxCounts:
    """Pull every enabled source now (the person's click: interval and window ignored)."""
    await runner.pull_now()
    return InboxCounts(**await store.counts())


# ── feed configuration (config.yaml ``feeds:``, read by core.inbox.feeds.config) ──

def _config_path():
    from jobs.paths import CONFIG_FILE
    return CONFIG_FILE


@router.get("/feeds", response_model=FeedsOut)
async def list_feeds() -> FeedsOut:
    """Configured feeds (a view of config.yaml ``feeds:``)."""
    from core.inbox.feeds.config import parse_sources
    sources = await executors.run_nav(parse_sources, _config_path())
    return FeedsOut(count=len(sources), sources=[FeedOut(**s) for s in sources])


class NewFeed(BaseModel):
    id: str
    name: str
    type: str
    tier: str = "engineering"
    config: dict = {}
    tags: list[str] = []


class FeedPatch(BaseModel):
    enabled: bool | None = None
    tier: str | None = None


class MemberBody(BaseModel):
    """One editable member of a feed (a URL / keyword / repo / login), in the body (member
    values contain slashes)."""
    value: str


class _InvalidMember(Exception):
    """A member value that fails its kind's format rule."""


def _valid_type(t: str) -> bool:
    from jobs.models import FeedType
    try:
        FeedType(t)
        return True
    except ValueError:
        return False


def _valid_tier(t: str) -> bool:
    from jobs.models import TierType
    try:
        TierType(t)
        return True
    except ValueError:
        return False


def _member_key_for_type(feed_type: str) -> str | None:
    """The config key holding this feed type's editable string members, or None."""
    from core.inbox.feeds.config import member_key
    return member_key(feed_type)


def _validate_member(key: str, value: str) -> None:
    """Per-kind validation (raise _InvalidMember -> 422): urls https-only and not a
    private/link-local/metadata IP literal; repos ``owner/repo``; logins a valid GitHub
    login; keywords free text."""
    if key == "urls":
        from urllib.parse import urlparse
        p = urlparse(value)
        if p.scheme != "https" or not p.netloc:
            raise _InvalidMember("must be an https:// URL")
        from core.http_client import is_blocked_ip_literal
        if is_blocked_ip_literal(p.hostname):
            raise _InvalidMember("must not be a private/link-local/metadata IP")
    elif key == "repos":
        parts = value.split("/")
        if len(parts) != 2 or not parts[0] or not parts[1] or any(c.isspace() for c in value):
            raise _InvalidMember("must be 'owner/repo'")
    elif key == "logins":
        import re as _re
        if not _re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}", value):
            raise _InvalidMember("must be a valid GitHub login (alphanumeric + hyphens, ≤39 chars)")


@router.post("/feeds")
async def add_feed(feed: NewFeed, request: Request) -> dict:
    """Add a feed (managed_by:user). 422 on an empty id, an unknown type or tier, or an
    invalid url in config.urls; 409 on a duplicate id. A feed sent without its members starts
    with its type's own (``jobs.models.DEFAULT_MEMBERS``)."""
    _no_job(request)
    if not feed.id.strip():
        raise HTTPException(status_code=422, detail="Feed id cannot be empty")
    if not _valid_type(feed.type):
        raise HTTPException(status_code=422, detail=f"Invalid feed type '{feed.type}'")
    if not _valid_tier(feed.tier):
        raise HTTPException(status_code=422, detail=f"Invalid tier '{feed.tier}'")
    urls = feed.config.get("urls") if isinstance(feed.config, dict) else None
    if isinstance(urls, list):
        for u in urls:
            if not isinstance(u, str) or not u.strip():
                continue
            try:
                _validate_member("urls", u.strip())
            except _InvalidMember as e:
                raise HTTPException(status_code=422, detail=f"Invalid url '{u}': {e}")

    from jobs.config_io import mutate_config
    from jobs.models import DEFAULT_MEMBERS, FeedType

    feed_config, members = feed.config, DEFAULT_MEMBERS.get(FeedType(feed.type))
    if members and (key := _member_key_for_type(feed.type)) not in feed_config:
        feed_config = {**feed_config, key: list(members)}

    class _Dup(Exception):
        pass

    def _mutator(config: dict) -> None:
        feeds = config.setdefault("feeds", [])
        if any(isinstance(f, dict) and f.get("id") == feed.id for f in feeds):
            raise _Dup()
        feeds.append({
            "id": feed.id, "name": feed.name, "type": feed.type, "tier": feed.tier,
            "config": feed_config, "tags": feed.tags, "enabled": True, "managed_by": "user",
        })

    try:
        await executors.run_nav(mutate_config, _mutator)
    except _Dup:
        raise HTTPException(status_code=409, detail=f"Feed id '{feed.id}' already exists")
    runner.wake()
    return {"ok": True, "id": feed.id}


@router.put("/feeds/{feed_id}")
async def update_feed(feed_id: str, patch: FeedPatch, request: Request) -> dict:
    """Toggle enabled and/or change tier. 404 if absent, 422 on an invalid tier; the edit
    stamps managed_by:user."""
    _no_job(request)
    if patch.tier is not None and not _valid_tier(patch.tier):
        raise HTTPException(status_code=422, detail=f"Invalid tier '{patch.tier}'")

    from jobs.config_io import mutate_config

    class _NotFound(Exception):
        pass

    def _mutator(config: dict) -> None:
        for f in config.get("feeds", []):
            if isinstance(f, dict) and f.get("id") == feed_id:
                if patch.enabled is not None:
                    f["enabled"] = patch.enabled
                if patch.tier is not None:
                    f["tier"] = patch.tier
                f["managed_by"] = "user"
                return
        raise _NotFound()

    try:
        await executors.run_nav(mutate_config, _mutator)
    except _NotFound:
        raise HTTPException(status_code=404, detail=f"Feed '{feed_id}' not found")
    runner.wake()
    return {"ok": True, "id": feed_id}


@router.delete("/feeds/{feed_id}")
async def delete_feed(feed_id: str, request: Request) -> dict:
    """Remove a feed. Idempotent: a missing id is a 200 with removed=false."""
    _no_job(request)
    from jobs.config_io import mutate_config

    def _mutator(config: dict) -> bool:
        feeds = config.get("feeds", [])
        kept = [f for f in feeds if not (isinstance(f, dict) and f.get("id") == feed_id)]
        removed = len(kept) != len(feeds)
        config["feeds"] = kept
        return removed

    removed = await executors.run_nav(mutate_config, _mutator)
    runner.wake()
    return {"ok": True, "id": feed_id, "removed": bool(removed)}


@router.post("/feeds/{feed_id}/members")
async def add_member(feed_id: str, body: MemberBody, request: Request) -> dict:
    """Add a string member to a feed. 422 empty / no editable members / invalid for its
    kind, 409 duplicate, 404 missing feed; stamps managed_by:user."""
    _no_job(request)
    value = body.value.strip()
    if not value:
        raise HTTPException(status_code=422, detail="Member value cannot be empty")

    from jobs.config_io import mutate_config

    class _NotFound(Exception):
        pass

    class _NoMemberType(Exception):
        pass

    class _Dup(Exception):
        pass

    def _mutator(config: dict) -> None:
        for f in config.get("feeds", []):
            if isinstance(f, dict) and f.get("id") == feed_id:
                key = _member_key_for_type(f.get("type", ""))
                if key is None:
                    raise _NoMemberType()
                _validate_member(key, value)
                cfg = f.get("config")
                if not isinstance(cfg, dict):
                    cfg = {}
                    f["config"] = cfg
                members = cfg.get(key)
                if not isinstance(members, list):
                    members = []
                    cfg[key] = members
                if value in members:
                    raise _Dup()
                members.append(value)
                f["managed_by"] = "user"
                return
        raise _NotFound()

    try:
        await executors.run_nav(mutate_config, _mutator)
    except _NotFound:
        raise HTTPException(status_code=404, detail=f"Feed '{feed_id}' not found")
    except _NoMemberType:
        raise HTTPException(status_code=422, detail=f"Feed '{feed_id}' has no editable members")
    except _InvalidMember as e:
        raise HTTPException(status_code=422, detail=f"Invalid member for '{feed_id}': {e}")
    except _Dup:
        raise HTTPException(status_code=409, detail=f"Member already exists in '{feed_id}'")
    runner.wake()
    return {"ok": True, "id": feed_id, "value": value}


@router.delete("/feeds/{feed_id}/members")
async def delete_member(feed_id: str, body: MemberBody, request: Request) -> dict:
    """Remove a string member. Idempotent: an absent member is a 200 with removed=false."""
    _no_job(request)
    value = body.value.strip()

    from jobs.config_io import mutate_config

    def _mutator(config: dict) -> bool:
        for f in config.get("feeds", []):
            if isinstance(f, dict) and f.get("id") == feed_id:
                key = _member_key_for_type(f.get("type", ""))
                if key is None:
                    return False
                cfg = f.get("config")
                if not isinstance(cfg, dict):
                    return False
                members = cfg.get(key)
                if not isinstance(members, list) or value not in members:
                    return False
                cfg[key] = [m for m in members if m != value]
                f["managed_by"] = "user"
                return True
        return False

    removed = await executors.run_nav(mutate_config, _mutator)
    runner.wake()
    return {"ok": True, "id": feed_id, "value": value, "removed": bool(removed)}
