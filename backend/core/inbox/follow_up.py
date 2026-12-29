"""What happens to an open item after it arrived: answered, moved on, or as it was.

Design: ``docs/design/2026-11-20-inbox.md`` §11.6. ``runner.pull_source`` calls ``run`` after
each pull of the Inbox Bot's own conversation sources (``core.inbox.owners``), once the pull is
recorded, for the open items that wait on the person: REPLY, PROPOSED, and AWARE with a due date.

**Closed by rule**, no model:

- the person wrote later in the same thread (``answered_by``, which ``runner.ingest`` calls for
  each message of theirs a pull brings), or anywhere in the same 1:1 DM, or under the message
  itself. ``run`` looks for these among ``own_recent`` and the conversations it reads, so an
  answer a pull missed is found;
- the person put a reaction on the message: that message, no other.

**Closed by a model's yes** (``_elsewhere``): what the person wrote later to the same people
in another place, that is their 1:1 DM with whoever asked, or the top level of the same group.
One question a pull, over the messages not asked about before (meta ``asked_of``: by id, a search
shows some of them late). The model
may only pick one of the messages it was shown for that item.

**Made again** (``_stands``): others wrote on in the conversation. The item's sentence and due
date are written from the conversation as it is now, and a draft that has not read what they
wrote is out of date (meta ``moved_at``, ``store.draft_outdated``). When somebody else answered
it or whoever asked took it back, it goes to AWARE with that as its reason; the model has to
name the message that settled it, and one that takes it back must be by somebody who asked.
Each conversation is a question of its own, so nobody's text decides about another's item.

How it was answered is kept in meta ``answered`` and shown with a way back
(``db.inbox_take_back``): an item the person took back (meta ``still_open_at``) is closed only
by something they did after that, and reactions that were there then (``reactions_seen``) no
longer count.

Bounds: ``LOOKS`` conversations read a pull, those tried longest ago first (``tried_at``, set
before the read, so one that cannot be read never keeps the others waiting), the newest first
among equals. ``checked_at`` is set only on an item whose conversation was read. ``STANDS``
items a pull are asked how they stand, each at most every ``STANDS_EVERY``. A question about the
same messages that gets no usable answer ``TRIES`` times is let go; a model that cannot be
reached counts for nothing. A read that fails changes nothing on the item, and nothing here
changes the source's health or its next pull: a rate limit stops these reads for ``LOOK_PAUSE``
(or as long as the backend says), not the reading of new messages.

Every message is data in the prompts (``core.inbox.ask``); the model can close or reword an item
of the person's own list, nothing else.

Public: ``run``, ``answered_by``, ``LOOKS``, ``ASKED``, ``STANDS``, ``STANDS_EVERY``.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from datetime import datetime, timedelta
from typing import Any, Iterable

from core.inbox import agenda, assistants, feedback, store
from core.inbox.ask import ask, plain, said
from core.inbox.models import Identity, Lane, Look, Message
from core.inbox.prompts import ANSWERED_SYSTEM, STANDS_SYSTEM, with_profile
from core.inbox.sources.base import SourceAuthError
from core.inbox.sources.common import BudgetExhausted, RateLimited

logger = logging.getLogger(__name__)

FEATURE = "inbox.follow_up"     # the usage ledger's name for these calls
LOOKS = 8                       # conversations read again a pull
LOOK_PAUSE = timedelta(minutes=15)   # no such read after a rate limit
ASKED = 10                      # items in the question about answers elsewhere
CANDIDATES = 8                  # of the person's later messages shown with an item
ASKED_KEPT = 200                # ids of those an item remembers, more than its week brings
STANDS = 4                      # items asked how they stand a pull
STANDS_EVERY = timedelta(minutes=15)
TRIES = 3                       # questions about the same messages without a usable answer
ASKS = 5                        # messages of one row shown: the latest
SHOWN = 20                      # messages of a conversation shown: the latest

#: source id -> no conversation of it is read again before this (this process)
_paused: dict[str, datetime] = {}


# ── facts of an item ─────────────────────────────────────────────────────────

def _meta(row: dict) -> dict:
    try:
        meta = json.loads(row.get("meta") or "{}")
    except ValueError:
        return {}
    return meta if isinstance(meta, dict) else {}


def _open_since(row: dict) -> datetime:
    """Only what the person did after this can answer the item: its arrival, or when they (or a
    Bot's follow-up) opened it again."""
    received = store.parse_ts(row["received_at"]) or store.now()
    return max(received, store.parse_ts(_meta(row).get("still_open_at")) or received)


def _ts_of(msg_id: str) -> str:
    """The part of a message id after its conversation: what a thread under it is named by."""
    return msg_id.partition(":")[2]


def _evidence(m: Message, how: str = "") -> dict:
    how = how or ("mail" if m.thread.source_kind == "mail" else "chat" if m.is_direct else "thread")
    meta = {"group_name": m.extra.get("channel_name"), "group_dm": m.extra.get("group_dm")}
    return {"how": how, "id": m.external_id, "at": store.ts(m.received_at), "url": m.url,
            "where": store.group_label(meta) if m.is_group else ""}


async def _close(source_id: str, thread_key: str, m: Message, how: str = "", *, waiting_only: bool = True) -> int:
    """The person's message *m* answers what waits in one thread, as it stood then."""
    from database import db
    at = store.ts(m.received_at)
    await feedback.record_thread_replied(source_id, thread_key, at, waiting_only=waiting_only)
    return await db.inbox_close_thread(source_id, thread_key, at, store.ts(store.now()), said_at=at,
                                       answered=json.dumps(_evidence(m, how), ensure_ascii=False))


async def answered_by(source_id: str, m: Message) -> int:
    """The person wrote *m*: close what waits in its thread. Returns how many."""
    return await _close(source_id, m.thread.key(), m, waiting_only=False)


# ── one pull ─────────────────────────────────────────────────────────────────

async def run(row: dict, source: Any, me: Identity, *, profile: str = "") -> dict:
    """Follow the source's open items once (module docstring). Returns counts for the log and
    tests: ``closed``, ``looked``, ``changed``."""
    from database import db
    sid = row["id"]
    out = {"closed": 0, "looked": 0, "changed": 0}
    items = await db.inbox_follow_items(sid)
    own = {m.external_id: m for m in getattr(source, "own_recent", ()) or () if me.is_me(m.author_id)}
    items, out["closed"] = await _by_rule(sid, items, own.values())

    moved: list[tuple[dict, list[Message], str]] = []
    for item in _to_look(sid, items):
        await db.inbox_patch_meta(item["id"], store.ts(store.now()), {"tried_at": store.ts(store.now())})
        try:
            look = await _look(source, item)
        except RateLimited as exc:
            _paused[sid] = store.now() + max(LOOK_PAUSE, timedelta(seconds=exc.retry_after or 0))
            break
        except (BudgetExhausted, SourceAuthError):
            break               # the next pull says what is wrong with the source, if anything is
        except Exception as exc:  # noqa: BLE001 — nothing changes on this item; its turn comes again
            logger.info("inbox: the conversation of an open item could not be read (%s)", type(exc).__name__)
            continue
        out["looked"] += 1
        mine = [m for m in look.messages if me.is_me(m.author_id)]
        own.update((m.external_id, m) for m in mine)
        left, closed = await _by_rule(sid, [item], mine)
        out["closed"] += closed
        reacted = await _reacted(item, look) if left else 0
        out["closed"] += reacted
        if reacted or not left:
            items = [i for i in items if i["id"] != item["id"]]
            continue
        others = await _seen(item, look, me, may_ask=len(moved) < STANDS)
        if others:
            moved.append((item, list(look.messages), others))
    named = await assistants.load()
    if moved:
        out["changed"] = sum(await asyncio.gather(*(_stands(i, ms, d, me, profile, named) for i, ms, d in moved)))
        items = await db.inbox_follow_items(sid)
    out["closed"] += await _elsewhere(sid, items, list(own.values()), named)
    if any(out.values()):
        logger.info("inbox: open items of %s: %d read again, %d answered, %d changed",
                    sid, out["looked"], out["closed"], out["changed"])
    return out


async def _by_rule(sid: str, items: list[dict], own: Iterable[Message]) -> tuple[list[dict], int]:
    """Close the items one of the person's messages answers by rule (module docstring).
    Returns those left."""
    by_place: dict[str, list[Message]] = {}
    for m in sorted(own, key=lambda m: m.received_at):
        by_place.setdefault(m.thread.conversation(), []).append(m)
    left, closed = [], 0
    for item in items:
        ref, since = store.ref_from_json(item["thread_ref"]), _open_since(item)
        said_there = [m for m in by_place.get(ref.conversation(), ())
                      if (m.is_direct and m.thread.data.get("channel")) or m.thread.key() == ref.key()
                      or m.thread.data.get("thread_ts") == _ts_of(item["external_id"])]
        m = next((m for m in said_there if m.received_at > since), None)
        if m is None:
            left.append(item)
            # this one came after what the person wrote; earlier ones of its row did not
            oldest = store.parse_ts(item.get("oldest"))
            m = next((m for m in reversed(said_there) if oldest is not None and m.received_at > oldest), None)
        if m is not None:
            closed += await _close(sid, item["thread_key"], m)
    return left, closed


def _to_look(sid: str, items: list[dict]) -> list[dict]:
    """The items whose conversation is read this pull: tried longest ago first, the newest
    first among those (*items* come newest first)."""
    if _paused.get(sid, store.now()) > store.now():
        return []
    return sorted(items, key=lambda i: str(_meta(i).get("tried_at") or ""))[:LOOKS]


async def _look(source: Any, item: dict) -> Look:
    ref = store.ref_from_json(item["thread_ref"])
    look = getattr(source, "look", None)
    if callable(look):
        return await look(ref, item["external_id"])
    return Look(messages=tuple((await source.thread(ref)).messages))


async def _reacted(item: dict, look: Look) -> int:
    """Close the item when the person reacted to its message. The reactions found at the first
    look after they took it back are only noted, unless it was a reaction that had closed it
    (then those of that moment are known)."""
    from database import db
    if look.reactions is None:
        return 0
    meta = _meta(item)
    seen = meta.get("reactions_seen")
    now = store.ts(store.now())
    if meta.get("still_open_at") and seen is None:
        await db.inbox_patch_meta(item["id"], now, {"reactions_seen": list(look.reactions)})
        return 0
    name = next((r for r in look.reactions if r not in (seen or ())), None)
    if name is None:
        return 0
    await feedback.record(item, "replied", origin="elsewhere")
    return int(await db.inbox_patch_meta(item["id"], now, {"answered": {
        "how": "reaction", "id": f"reaction:{item['external_id']}:{name}", "at": now, "url": item["url"],
        "emoji": name, "all": list(look.reactions)}}, state="replied", snooze_until=None))


def _later(item: dict, messages: Iterable[Message]) -> list[Message]:
    received = store.parse_ts(item["received_at"]) or store.now()
    return [m for m in messages if m.received_at > received and m.external_id != item["external_id"]]


async def _seen(item: dict, look: Look, me: Identity, *, may_ask: bool) -> str:
    """Note that the item's conversation was read. When others wrote on, what they wrote (by
    ids, never by a time a sender can set) is returned as one value if it is to be asked about
    now (*may_ask*: this pull has a question left), else ""; a draft that has not read it is out of date from here on, whatever a model
    says of the rest. A proposed reply keeps its producer's words."""
    from database import db
    meta, now = _meta(item), store.now()
    others = [m for m in _later(item, look.messages) if not me.is_me(m.author_id)]
    values: dict = {"checked_at": store.ts(now)}
    if not others or item["lane"] == Lane.PROPOSED.value:
        await db.inbox_patch_meta(item["id"], store.ts(now), values)
        return ""
    ids = "\n".join(sorted(m.external_id for m in others[-SHOWN:]))
    digest = hashlib.sha256(ids.encode("utf-8")).hexdigest()[:16]
    if digest != meta.get("moved_by"):
        # never ahead of this machine's clock: a draft made from now on has read it. A mail's
        # own time is not when it came, so a mail counts from now
        came = now if item["source_kind"] == "mail" else min(now, max(m.received_at for m in others))
        values.update(moved_at=store.ts(came), moved_by=digest)
    stands = meta.get("stands") or {}
    asked_at = store.parse_ts(stands.get("at"))
    tries = int(stands.get("tries") or 0) if stands.get("of") == digest else 0
    ask_now = (may_ask and digest != stands.get("read") and tries < TRIES
               and (asked_at is None or now - asked_at >= STANDS_EVERY))
    if ask_now:
        values["stands"] = {**stands, "at": store.ts(now), "of": digest, "tries": tries + 1}
    await db.inbox_patch_meta(item["id"], store.ts(now), values)
    return digest if ask_now else ""


# ── the two questions ────────────────────────────────────────────────────────

async def _asked(item: dict) -> list[dict]:
    """What one row of a list stands for: the open items of its thread in its lane, oldest
    first (a proposed reply is only itself)."""
    from database import db
    if item["lane"] == Lane.PROPOSED.value:
        return [item]
    rows = await db.inbox_thread_items(item["source_id"], item["thread_key"], item["lane"])
    return list(reversed([r for r in rows if r["received_at"] <= item["received_at"]])) or [item]


def _asked_lines(rows: list[dict], named: assistants.Named) -> list[str]:
    more = [f"[{len(rows) - ASKS} earlier ones not shown]"] if len(rows) > ASKS else []
    return ["asked of the person:", *more,
            *[said(r["author"] or r["author_id"], r["received_at"], r["excerpt"]) for r in map(named.row, rows[-ASKS:])]]


async def _stands(item: dict, messages: list[Message], digest: str, me: Identity, profile: str,
                  named: assistants.Named) -> int:
    """Read again how one item stands after others wrote on. Returns the rows changed."""
    from database import db
    asked, later = await _asked(item), _later(item, messages)
    others = [m for m in later if not me.is_me(m.author_id)][-SHOWN:]
    shown = sorted([*others, *[m for m in later if me.is_me(m.author_id)][-SHOWN:]], key=lambda m: m.received_at)
    numbered = {f"m{n}": m for n, m in enumerate(others, 1)}
    names = {m.external_id: n for n, m in numbered.items()}
    answers = await ask(
        with_profile(STANDS_SYSTEM, profile), "Say how this item stands now.", [(item["id"], "\n".join([
            f"due as known: {_meta(item).get('due') or 'none'}", *_asked_lines(asked, named), "written after it:",
            *[said(m.author_name or m.author_id, m.received_at, m.text, person=me.is_me(m.author_id),
                   note=f"message {names[m.external_id]}" if m.external_id in names else "") for m in map(named.message, shown)]]))],
        {"standing": {"type": "string", "enum": ["waiting", "answered_by_other", "withdrawn"]},
         "message": {"type": "string"}, "reason": {"type": "string"}, "due": {"type": "string"}},
        "how an open item stands after others wrote on", feature=FEATURE)
    stands = {**(_meta(item).get("stands") or {}), "of": digest, "at": store.ts(store.now())}
    if answers is None:         # no model: this was no try
        before = _meta(item).get("stands") or {}
        stands["tries"] = int(before.get("tries") or 0) if before.get("of") == digest else 0
        await db.inbox_patch_meta(item["id"], stands["at"], {"stands": stands})
        return 0
    if not answers:
        return 0
    a = answers[0]
    reason = " ".join(str(a.get("reason") or "").split())[:300]
    settled = a["standing"] != "waiting"
    by = numbered.get(str(a.get("message") or "").strip())
    askers = {str(r["author_id"] or "").strip().lower() for r in asked} - {""}
    if not reason or (settled and by is None) or (
            a["standing"] == "withdrawn" and by.author_id.strip().lower() not in askers):
        return 0                # settled by nobody we can name, or a change nobody could read
    stamp = store.ts(store.now())
    values: dict = {"stands": {**stands, "read": digest, "tries": 0}}
    fields: dict = {"reason": reason}
    rows = [item]
    if not settled:
        # a date known before stays when the answer names none: never lost by an omission
        values["due"] = agenda.local_due(a.get("due") or "") or str(_meta(item).get("due") or "")
        if item["lane"] == Lane.REPLY.value and item["triaged_at"]:
            fields["triaged_at"] = stamp        # a Bot on the Inbox reads it again
    else:
        values.update(due="", needs_action=False, settled=a["standing"])
        fields.update(lane=Lane.AWARE.value, triaged_at=stamp)
        rows = asked
    changed = 0
    for r in rows:
        changed += bool(await db.inbox_patch_meta(r["id"], stamp, values, **fields))
    return changed


def _maybe(item: dict, asked: list[dict], own: list[Message]) -> list[Message]:
    """The person's later messages that may answer *item* from another place (module
    docstring), not asked about yet, oldest first."""
    meta, ref = _meta(item), store.ref_from_json(item["thread_ref"])
    after, before = _open_since(item), set(meta.get("asked_of") or ())
    askers = {str(r.get("author_id") or "").strip().lower() for r in asked} - {""}

    def there(m: Message) -> bool:
        if m.is_direct:
            return str(m.extra.get("peer") or "").strip().lower() in askers
        top = m.extra.get("thread_ts") in (None, "", _ts_of(m.external_id))
        return top and m.thread.conversation() == ref.conversation()
    return [m for m in sorted(own, key=lambda m: m.received_at)
            if m.received_at > after and m.external_id not in before and there(m)][:CANDIDATES]


async def _elsewhere(sid: str, items: list[dict], own: list[Message], named: assistants.Named) -> int:
    """Ask once whether the person answered in another place. Returns the items closed."""
    from database import db
    shown: dict[str, tuple[dict, dict[str, Message]]] = {}
    blocks, n = [], 0
    for item in items:
        if len(shown) >= ASKED:
            break
        if not _meta(item).get("is_group") or not own:
            continue
        asked = await _asked(item)
        numbered: dict[str, Message] = {}
        lines = []
        for m in _maybe(item, asked, own):
            n += 1              # a number stands for one message of one item in the whole question
            numbered[f"m{n}"] = m
            to = next((r["author"] for r in asked if str(r["author_id"]).lower() == str(m.extra.get("peer") or "").lower()), "")
            lines.append(said("", m.received_at, m.text, person=True, note=(
                f"message m{n} " + (f"to {plain(to) or 'whoever asked'} in private" if m.is_direct else "in the same group"))))
        if numbered:
            shown[item["id"]] = (item, numbered)
            blocks.append((item["id"], "\n".join([*_asked_lines(asked, named), "what the person wrote later:", *lines])))
    if not blocks:
        return 0
    answers = await ask(ANSWERED_SYSTEM, "For each item: did the person answer it?", blocks,
                        {"answered": {"type": "boolean"}, "message": {"type": "string"}},
                        "whether open items were answered elsewhere", feature=FEATURE)
    if answers is None:
        return 0
    by_id = {a["id"]: a for a in answers}
    closed = 0
    for item_id, (item, numbered) in shown.items():
        a = by_id.get(item_id) or {}
        m = numbered.get(str(a.get("message") or "").strip())
        if a.get("answered") is True and m is not None:
            done = await _close(sid, item["thread_key"], m, "" if m.is_direct else "group")
            closed += done
            if done:
                continue
        usable = a.get("answered") is False or m is not None
        tries = 0 if usable else int(_meta(item).get("asked_tries") or 0) + 1
        ids = [*(_meta(item).get("asked_of") or ()), *(m.external_id for m in numbered.values())][-ASKED_KEPT:]
        await db.inbox_patch_meta(item_id, store.ts(store.now()), (
            {"asked_of": ids, "asked_tries": 0} if usable or tries >= TRIES else {"asked_tries": tries}))
    return closed
