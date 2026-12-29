"""What was said lately in the groups the person is in: one entry a conversation.

Design: ``docs/design/2026-11-20-inbox.md`` §11.6. In a channel, a room or a group DM only a
message that names the person can wait for their reply (``triage.rule_lane``). Every other one
is stored as SKIP, in no list, and its conversation has one entry here: its name, who spoke, how
many messages, 2 to 4 lines on the last day of it, when, and a link.

An entry is an ``inbox_items`` row of origin ``group`` in lane SKIP, so no lane, count, Bot or
notice ever holds it; ``GET /api/inbox/groups`` lists them. ``title`` is the name, ``excerpt``
the lines, ``received_at`` the newest message, meta ``group`` the facts. The person puts it away
("seen", state done): it is back with the next message that comes in (by when it was stored, so
one that came late counts), counting from there. It leaves by itself a week after its last
message (``store.ITEM_TTL_DAYS``).

``update`` runs after every pull. The facts are written again whenever there are new messages,
without a model. The lines are, too, but at most ``SUMMARIES`` conversations a pull in one
question, those asked about longest ago first, and one conversation at most every
``SUMMARY_EVERY``, answered or not: a busy channel, or one no answer comes for, would otherwise
cost a call at each pull. ``summary_until`` says how far they reach. A failed question leaves the
lines as they were.

``resort`` puts right what an older version stored: a group DM was taken for a direct message,
so what anyone said there waited for a reply.

Public: ``update``, ``resort``, ``SUMMARIES``, ``SUMMARY_EVERY``.
"""
from __future__ import annotations

import json
import logging
from datetime import timedelta
from typing import Any

from core.inbox import assistants, store
from core.inbox.ask import ask, plain, said
from core.inbox.models import ItemState, Lane, ThreadRef
from core.inbox.prompts import GROUPS_SYSTEM, with_profile

logger = logging.getLogger(__name__)

FEATURE = "inbox.groups"            # the usage ledger's name for these calls
ORIGIN = "group"
WINDOW = timedelta(hours=24)        # an entry is about the day up to its newest message
SUMMARIES = 5                       # conversations summarised a pull
SUMMARY_EVERY = timedelta(minutes=15)
SHOWN = 60                          # messages of a conversation in the question: the latest
TEXT_LIMIT = 800                    # characters of each
LINES = 4
PEOPLE = 12                         # names an entry keeps


async def resort(row: dict, source: Any) -> int:
    """Sort the open items an older version stored by today's rules (``source.facts_of``), once
    each. A group message that does not name the person waits for nobody: it joins its group's
    entry, its text and time kept. Returns how many did."""
    from database import db
    facts_of = getattr(source, "facts_of", None)
    if not callable(facts_of):
        return 0
    moved = 0
    for item in await db.inbox_unsorted_items(row["id"]):
        m = facts_of(store.item_message(item))
        stamp = store.ts(store.now())
        values: dict = {"is_direct": m.is_direct, "is_group": m.is_group, "mentions_me": m.mentions_me}
        fields: dict = {}
        if m.is_group:
            values.update(group_name=m.extra.get("channel_name") or "", group_dm=bool(m.extra.get("group_dm")))
            if not m.mentions_me:
                values.update(due=None, needs_action=None)
                fields = {"lane": Lane.SKIP.value, "state": ItemState.OPEN.value, "snooze_until": None,
                          "triaged_at": item["triaged_at"] or stamp}
            else:
                ref = store.item_ref(m)
                await db.inbox_set_thread_key(item["id"], ref.key(), store.ref_to_json(ref))
        done = await db.inbox_patch_meta(item["id"], stamp, values, expect_state=item["state"], **fields)
        moved += bool(done and fields)
    if moved:
        logger.info("inbox: %d open items of %s were group talk, not messages to the person", moved, row["id"])
    return moved


async def update(row: dict, *, profile: str = "") -> int:
    """Bring the group entries of a source up to its stored messages, then write the lines of
    those that need them (module docstring). Returns how many were summarised."""
    from database import db
    sid = row["id"]
    week_ago = store.ts(store.now() - timedelta(days=store.ITEM_TTL_DAYS))
    newest = await db.inbox_group_newest(sid, week_ago)
    if not newest:
        return 0
    entries = {e["external_id"]: e for e in await db.inbox_group_entries(source_id=sid)}
    for channel, (sent, stored) in newest.items():
        old = entries.get(f"{ORIGIN}:{channel}")
        if old is None or stored > str(_group(old).get("stored") or ""):
            await _write(row, channel, sent, stored, old)
    due = []
    for e in await db.inbox_group_entries(source_id=sid, state=ItemState.OPEN.value, since=week_ago):
        asked = store.parse_ts(_group(e).get("asked_at"))
        if _group(e).get("summed") != _group(e).get("stored") \
                and (asked is None or store.now() - asked >= SUMMARY_EVERY):
            due.append(e)
    due.sort(key=lambda e: str(_group(e).get("asked_at") or ""))     # stable: the newest first among equals
    return await _summarise(sid, due[:SUMMARIES], profile) if due else 0


def _group(entry: dict) -> dict:
    return json.loads(entry["meta"] or "{}").get("group") or {}


async def _talk(sid: str, channel: str, sent: str, group: dict) -> list[dict]:
    """The messages an entry is about: the day up to its newest one, without those that were
    there when the person put it away."""
    from database import db
    day = store.ts((store.parse_ts(sent) or store.now()) - WINDOW)
    return await db.inbox_group_talk(sid, channel, day, str(group.get("seen") or ""))


async def _write(row: dict, channel: str, sent: str, stored: str, old: dict | None) -> None:
    from database import db
    group, lines = {}, ""
    if old is not None and old["state"] == ItemState.OPEN.value:
        group, lines = _group(old), old["excerpt"]
    elif old is not None:
        group = {"seen": _group(old).get("stored")}      # put away: it starts again with what came after
    talk = await _talk(row["id"], channel, sent, group)
    if not talk:
        return
    last = json.loads(talk[-1]["meta"] or "{}")
    named = await assistants.load()
    people = list(dict.fromkeys(t["author"] for t in map(named.row, reversed(talk)) if t["author"]))
    name = store.group_label(last) or ", ".join(people[:3])
    group.update(people=people[:PEOPLE], messages=int(talk[-1]["total"]), stored=stored)
    stamp = store.ts(store.now())
    ref = ThreadRef(row["kind"], {"group": channel})
    await db.inbox_put_group({
        "id": store.new_id("ig"), "source_id": row["id"], "external_id": f"{ORIGIN}:{channel}",
        "source_kind": row["kind"], "thread_key": ref.key(), "thread_ref": store.ref_to_json(ref),
        "origin": ORIGIN, "author": "", "author_id": "", "received_at": talk[-1]["received_at"],
        "title": name[:200], "excerpt": lines, "url": talk[-1]["url"], "lane": Lane.SKIP.value,
        "rule_lane": Lane.SKIP.value, "floor": Lane.SKIP.value, "priority": 3, "reason": "",
        "state": ItemState.OPEN.value, "triaged_at": stamp, "created_at": stamp, "updated_at": stamp,
        "meta": json.dumps({"is_group": True, "group": group}, ensure_ascii=False)})


async def _summarise(sid: str, due: list[dict], profile: str) -> int:
    from database import db
    asked_at = store.ts(store.now())
    talks, blocks = {}, []
    named = await assistants.load()
    for e in due:
        await db.inbox_patch_meta(e["id"], asked_at, {"group.asked_at": asked_at})
        talk = (await _talk(sid, e["external_id"].partition(":")[2], e["received_at"], _group(e)))[-SHOWN:]
        if talk:
            talks[e["id"]] = (e, talk)
            blocks.append((e["id"], "\n".join([f"name: {plain(e['title'])}", *[
                said(r["author"] or r["author_id"], r["received_at"], r["excerpt"], limit=TEXT_LIMIT) for r in map(named.row, talk)]])))
    if not blocks:
        return 0
    answers = await ask(
        with_profile(GROUPS_SYSTEM, profile), "Summarise each conversation (an item is one conversation).", blocks,
        {"summary": {"type": "string", "description": "2 to 4 short lines, separated by line breaks."}},
        "what was said in groups", feature=FEATURE, tokens=400)
    done = 0
    for a in answers or []:
        lines = [" ".join(line.split()) for line in str(a.get("summary") or "").splitlines()]
        text = "\n".join([line for line in lines if line][:LINES])
        if not text:
            continue
        e, talk = talks[a["id"]]
        done += bool(await db.inbox_patch_meta(e["id"], store.ts(store.now()), {
            "group.summed": _group(e).get("stored"), "group.summary_until": talk[-1]["received_at"]}, excerpt=text))
    return done
