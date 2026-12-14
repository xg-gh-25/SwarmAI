"""The Inbox as a Bot input (design docs/design/2026-11-27-bots.md §8, B3).

``install()`` (called in ``main``'s lifespan only where the Inbox runner runs: the
backend that owns backend.json, never a Hive) registers three things with the Bot core
(and, next to the Inbox input, the calendar input: ``core.inbox.calendar_input``):

1. **The input adapter** (``core.bots.inputs``, kind ``inbox``), ``InboxAdapter``:

   - ``connect()``: one read of the Inbox's store (the Inbox runner keeps its channels
     connected and shows their health on their own cards);
   - ``outstanding(bot_id, cursor)``: how many stored items are past the cursor, from the
     items' ids and positions only (no excerpt, no model call): what wakes the Bot, so an
     item a wake did not finish (it failed, or a restart killed it) wakes it again;
   - ``pending(bot_id, cursor)``: the threads with an item stored since the cursor (a
     ``{"at", "id"}`` position in the items' stored order; the first time, the last
     ``FIRST_LOOKBACK``), at most ``MAX_THREADS`` per wake, one ``BotThread`` per
     ``(source, thread)`` that still has an open item. The position is when an item was
     stored or last triaged, so an item triage raised to REPLY at a later pull is seen
     again. Its messages are the items'
     stored excerpts (the person's own messages are never stored); its facts are the
     Inbox's own: who, the thread, when the newest item came, the lane and
     ``needs_reply`` (an open REPLY item waits). ``ref`` names the item a reply goes
     to: the newest open REPLY item, else the newest open one;
   - ``personal_facts``: ``counterpart-history`` only (whether the person replied to
     that participant on that source in the last 30 days); ``org-chart`` has no source;
   - ``draft_reply(thread, notes)``: ``core.inbox.drafting.prepare_draft`` with the
     research notes, made by ``bots:<bot id>``: an ordinary Inbox draft of ``ref``'s
     item, which the overlay opens and the send path sends from unchanged. Once per
     item: a second wake on the same item does not draft again;
   - ``close_item(thread)``: marks done the thread's open AWARE items that are past
     their due date or that the person answered elsewhere (``answered_at``); any other
     item stays as it is, whatever was proposed;
   - ``measures(bot_id)`` (§8.5, the last ``MEASURE_DAYS`` days): ``handled_by_hand_share``
     (of the threads the person replied to, the share with no Bot-prepared draft; the
     Bot's own automatic replies are not the person's),
     ``misrouted`` (items replied to while in AWARE), ``stored_p90_s`` /
     ``draft_ready_p90_s`` (``store.latency_overall``), ``sent_unedited_share`` (of the
     replies the person sent from a Bot draft, the share sent as drafted; the Bot's own
     automatic sends are not the person's and are left out). None where there is no
     sample;
   - the reply classes (§6.3, B5, ``core.bots.ladder``): ``reply_evidence(bot_id)`` (each
     draft the Bot prepared in the last ``EVIDENCE_DAYS`` days, with its class and how it
     ended, from ``inbox_drafts`` and ``inbox_sends``), ``reply_class(thread, draft_id)``
     (the class of a reply from that draft: the item's source and author, the item's
     ``is_direct``, whether the author is outside the organisation (the rule below), and
     ``public`` and the recipients of the target recorded on the draft, or of the target
     the send went to (for Slack the channel, whichever thread of it; ``_audience_ids``);
     None when there is no target) and ``auto_send(thread, draft_id,
     origin)`` (that draft through ``core.inbox.send.send_prepared``: the send path's
     checks, bound to the draft's target sha; an outcome the source left unknown is
     ``maybe sent``: it is never resent and may have gone out). It is sent only while
     the newest message by someone else in the thread, fetched fresh, is by the class
     counterpart (the item's author): in a channel thread or a group DM anyone else
     posting last holds the draft for the person (``held``);
   - ``follow_up_draft(thread, notes, loop_item)``: an open loop's follow-up (core.bots.loops):
     the thread's newest item by ``(source_id, thread_key)`` in any state, opened again
     when the person's own reply closed it, made by ``bots:<bot>:follow-up:<loop item>``
     (not the Bot's reply-class evidence), once per loop; ``loop_thread_id(loop)``: a loop's
     thread id from its handle (``thread_id``: loops recorded with the older
     ``<source>:<thread>`` id are read with this one);
   - ``must_handle(limit)`` (§8.2 A): the open REPLY items and the AWARE items that need
     an action, one per thread, across sources, ranked by triage priority, then due date
     (dated first, earliest first), then REPLY first, then oldest first (that order is
     each item's ``rank``, merged by the runner with the other inputs'), each with
     triage's reason (none: the digest says what it waits for; never the message's own
     words). No model call.

   A participant is outside the organisation (research then uses only ``internal-ok``
   Brains, design §4) when the source marked them (``meta.external``: on Slack, an author
   whose workspace differs from the person's own, or an externally shared channel), or for mail
   when their domain is none of the person's own, or the person has no address to
   compare with. A thread reaches outside (``BotThread.audience_external``) also when a
   stored mail of it went to such an address (To, Cc or Reply-To: ``meta.recipients``,
   ``_recipients_external``), or when who it went to is unknown (a mail stored before
   recipients were kept, none listed, too many to keep, or an address too long to keep
   whole). A mail thread stored before recipients were kept is therefore external until
   such rows leave its newest ``THREAD_MESSAGES``, and the drafts made on them count as
   evidence of the external variant of their class. Slack and GitHub have no
   per-message recipients: a reply reaches the channel or the repository, decided by the
   marks above and ``public``. The reply class's ``external`` follows the same rule
   (``_draft_class``), with the target's recipients too.

   The loop guard of ``auto_send``: an automatic reply is never sent to a message a
   machine wrote (``is_bot`` or ``automatic`` on the item, or on the newest message by
   someone else in the thread fetched fresh: a Slack bot, an auto-reply, list mail), nor
   when an automatic send already went into the thread after the newest message by someone
   else that a person wrote (``_loop_held``). Not a count of sends: two automatic senders
   answering each other stop at the first automatic message, and the person decides.

2. **The owner resolver** (``core.bots.dm.set_owner_resolver``), ``owner_slack_id``: the
   Slack user id in the stored identity (``store.identity_from_row``) of the person's own
   Slack source (enabled, the oldest first). None: no message is built, and the wake's
   record says why. It runs on the Bots pool (``executor.send_wake_message``): one
   read-only query of ``data.db``.

3. **The delivery** (``core.bots.dm.set_delivery``), ``deliver_to_owner``: only when the
   message's recipient is one of the ids that Slack source's live ``whoami`` gives. When a
   SwarmAI Slack bot is connected in Socket Mode (``slack_button.interactive_adapter``),
   the message goes through that bot into its DM with the person, with a Send button under
   each line that has a prepared draft (``slack_button.deliver``, design 2026-11-27-bots
   §18); otherwise, or when nothing was posted through the bot, it goes through the source's
   ``post_to_self`` (its own user id, no channel argument), link-only, after the outbound
   redactor once more. A result starting ``sent`` is a delivery; anything else says why
   nothing was sent. A failure is the wake's record only: it never changes the source's
   health, and nothing is ever sent to anyone but the person.

``confirm_owner(user_id)``: whether *user_id* is the person by that source's live
``whoami`` (the Send button's owner check).

Public: ``InboxAdapter``, ``thread_id``, ``owner_slack_id``, ``deliver_to_owner``,
``confirm_owner``, ``install``, ``MAX_THREADS``, ``FIRST_LOOKBACK``, ``MEASURE_DAYS``, ``EVIDENCE_DAYS``,
``SLACK_USER_ID``.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import sqlite3
from datetime import datetime, timedelta
from typing import Any, Optional

from core.bots.inputs import BotMessage, BotThread, DigestItem, Participant, PersonalFact
from core.inbox import drafting, store
from core.inbox.models import SendOrigin

logger = logging.getLogger(__name__)

INPUT = "inbox"
MAX_THREADS = 30
FIRST_LOOKBACK = timedelta(hours=24)
THREAD_MESSAGES = 20
PENDING_ROWS = 500
MEASURE_DAYS = 7
EVIDENCE_DAYS = 90
COUNTERPART_DAYS = 30
DELIVERY_TIMEOUT_S = 60.0
SLACK_USER_ID = re.compile(r"[UW][A-Z0-9]{2,}")
_OPEN = ("open", "snoozed")


def thread_id(source_id: str, thread_key: str) -> str:
    """The Bot's id of an Inbox thread: the same for every item of it, on every wake."""
    return "ib-" + hashlib.sha256(f"{source_id}\n{thread_key}".encode("utf-8")).hexdigest()[:16]


def _meta(row: dict) -> dict:
    try:
        meta = json.loads(row.get("meta") or "{}")
    except ValueError:
        return {}
    return meta if isinstance(meta, dict) else {}


def _read_cursor(cursor: Any) -> tuple[Optional[str], str]:
    if isinstance(cursor, dict) and isinstance(cursor.get("at"), str):
        return cursor["at"], str(cursor.get("id") or "")
    return None, ""


def _owner_participant(me) -> Participant:
    ids = sorted(me.ids) if me else []
    slack = [i for i in ids if SLACK_USER_ID.fullmatch(i)]
    return Participant(id=(slack or ids or ["me"])[0], name=(me.display if me else "") or "",
                       is_owner=True)


def _domains(me) -> set[str]:
    return {i.rsplit("@", 1)[1].lower() for i in (me.ids if me else ()) if "@" in i}


def _external(author_id: str, own_domains: set[str], marked: bool = False) -> bool:
    """Whether research must treat this author as outside the organisation: the source
    marked them (``meta.external``: a Slack Connect user, a shared channel), or a mail
    author outside every domain of the person's own addresses, or any mail author when
    the person has no address to compare with (unknown is outside)."""
    if marked:
        return True
    if "@" not in author_id:
        return False
    return not own_domains or author_id.rsplit("@", 1)[1].lower() not in own_domains


def _recipients_external(row: dict, own_domains: set[str]) -> bool:
    """Whether a stored message of a thread went to someone outside the organisation, or
    to people nobody can tell: for mail, any To, Cc or Reply-To address outside the
    person's own domains (``_external``; an address that is not one is unknown), or no
    recorded list (stored before recipients were kept, or too long to keep), or an empty
    one. Other sources reach their channel or repository (module docstring): False. A row a
    producer submitted (``origin`` ``submit:<producer>``: its own draft or recorded reply) is
    no message anyone received: False."""
    if str(row.get("source_kind") or "").split(":", 1)[0] != "mail":
        return False
    if str(row.get("origin") or "").startswith("submit:"):
        return False
    recipients = _meta(row).get("recipients")
    if not isinstance(recipients, list) or not recipients:
        return True
    return any(not isinstance(a, str) or "@" not in a or _external(a, own_domains)
               for a in recipients)


def _automatic(meta: dict) -> bool:
    """Whether the source marked a message as written by a machine (module docstring)."""
    return bool(meta.get("is_bot") or meta.get("automatic"))


class InboxAdapter:
    """The Inbox's side of the Bot input contract (module docstring)."""

    async def connect(self) -> None:
        """One read of the Inbox's store (module docstring); raises when it cannot be read."""
        from database import db
        await db.inbox_items_seen_after(store.ts(store.now()), "", 1)

    @staticmethod
    def _position(cursor: Any) -> tuple[str, str]:
        """Where the Bot's cursor stands: its saved position, or ``FIRST_LOOKBACK`` back."""
        after_at, after_id = _read_cursor(cursor)
        if after_at is None:
            return store.ts(store.now() - FIRST_LOOKBACK), ""
        return after_at, after_id

    async def outstanding(self, bot_id: str, cursor: Any) -> int:
        """How many items are past the Bot's cursor (module docstring)."""
        from database import db
        after_at, after_id = self._position(cursor)
        return len(await db.inbox_items_seen_after(after_at, after_id, PENDING_ROWS))

    async def pending(self, bot_id: str, cursor: Any) -> tuple[list[BotThread], Any]:
        from database import db
        after_at, after_id = self._position(cursor)
        rows = await db.inbox_items_seen_after(after_at, after_id, PENDING_ROWS)
        keys: list[tuple[str, str]] = []
        last: Optional[dict] = None
        for r in rows:
            key = (r["source_id"], r["thread_key"])
            if key not in keys:
                if len(keys) >= MAX_THREADS:
                    break           # the rest is the next wake's: the cursor stops here
                keys.append(key)
            last = r
        new_cursor = {"at": last["seen_at"], "id": last["id"]} if last else cursor
        sources: dict[str, Optional[dict]] = {}
        threads = []
        for sid, tk in keys:
            if sid not in sources:
                sources[sid] = await db.inbox_get_source(sid)
            thread = await self._thread(bot_id, sources[sid], sid, tk)
            if thread is not None:
                threads.append(thread)
        return threads, new_cursor

    async def _thread(self, bot_id: str, source_row: Optional[dict], sid: str,
                      tk: str) -> Optional[BotThread]:
        from database import db
        rows = await db.inbox_thread_rows(sid, tk, THREAD_MESSAGES)
        open_rows = [r for r in rows if r["state"] in _OPEN and r["lane"] in ("reply", "aware")]
        if not open_rows or source_row is None:
            return None     # answered or done meanwhile, or its source was removed
        replies = [r for r in open_rows if r["lane"] == "reply"]
        target = max(replies or open_rows, key=lambda r: (r["received_at"], r["id"]))
        me = store.identity_from_row(source_row)
        own_domains = _domains(me)
        owner = _owner_participant(me)
        people: dict[str, Participant] = {}
        messages = []
        audience_external = False
        for r in rows:
            audience_external = audience_external or _recipients_external(r, own_domains)
            author = r["author_id"] or r["author"] or ""
            marked = bool(_meta(r).get("external"))
            if author and (author not in people or (marked and not people[author].external)):
                people[author] = Participant(id=author, name=r["author"] or "",
                                             external=_external(author, own_domains, marked))
            messages.append(BotMessage(author_id=author, text=r["excerpt"] or "",
                                       at=store.parse_ts(r["received_at"]) or store.now(),
                                       author_name=r["author"] or ""))
        newest = max(open_rows, key=lambda r: (r["received_at"], r["id"]))
        facts = {"who": list(people), "who_names": [p.name for p in people.values()],
                 "thread": tk, "received": newest["received_at"],
                 "lane": "reply" if replies else newest["lane"], "needs_reply": bool(replies),
                 "source": sid, "source_kind": newest["source_kind"], "items": len(open_rows)}
        return BotThread(
            id=thread_id(sid, tk), input=INPUT, title=target["title"] or "",
            messages=tuple(messages), participants=(owner, *people.values()),
            public=newest["source_kind"].split(":", 1)[0] == "github",
            ref={"bot": bot_id, "source_id": sid, "thread_key": tk, "item_id": target["id"]},
            facts=facts, audience_external=audience_external)

    async def personal_facts(self, thread: BotThread, kinds: tuple[str, ...]) -> list[PersonalFact]:
        from database import db
        if "counterpart-history" not in kinds:
            return []
        sid = thread.ref.get("source_id")
        since = store.ts(store.now() - timedelta(days=COUNTERPART_DAYS))
        out = []
        for p in thread.participants:
            if p.is_owner or not p.id or not sid:
                continue
            replied = await db.inbox_replied_authors(sid, [p.id], since)
            who = p.name or p.id
            text = (f"You replied to {who} on this channel in the last {COUNTERPART_DAYS} days."
                    if replied else
                    f"No reply of yours to {who} on this channel in the last {COUNTERPART_DAYS} days.")
            out.append(PersonalFact(kind="counterpart-history", ref=p.id, text=text))
        return out

    async def draft_reply(self, thread: BotThread, notes: list) -> str:
        from database import db
        item = await db.inbox_get_item(str(thread.ref.get("item_id") or ""))
        if item is None or item["state"] not in _OPEN:
            return "not done: the item is no longer open"
        if any(str(m or "").startswith(drafting.BOT_MAKER_PREFIX)
               for m in await db.inbox_item_draft_models(item["id"])):
            return "already prepared"
        bot = str(thread.ref.get("bot") or "bot")
        try:
            row = await drafting.prepare_draft(item, notes=notes,
                                               by=f"{drafting.BOT_MAKER_PREFIX}{bot}")
        except drafting.DraftUnavailable as exc:
            return f"not done: {exc.code} ({exc.message})"[:200]
        return f"draft prepared ({row['id']})"

    async def close_item(self, thread: BotThread) -> str:
        from database import db
        sid, tk = thread.ref.get("source_id"), thread.ref.get("thread_key")
        if not sid or not tk:
            return "not done: not an Inbox thread"
        today = datetime.now().astimezone().date().isoformat()
        stamp = store.ts(store.now())
        closed = 0
        for r in await db.inbox_thread_rows(sid, tk, 200):
            if r["lane"] != "aware" or r["state"] != "open":
                continue
            due = store._due(_meta(r).get("due"))
            if (due and due < today) or r.get("answered_at"):
                closed += bool(await db.inbox_update_item(r["id"], stamp, expect_state="open",
                                                          state="done", snooze_until=None))
        if not closed:
            return "not done: nothing in this thread is past due or answered elsewhere"
        return f"closed {closed} item(s)"

    async def measures(self, bot_id: str) -> dict:
        from database import db
        since = store.ts(store.now() - timedelta(days=MEASURE_DAYS))
        replied: dict[tuple[str, str], bool] = {}
        misrouted = 0
        for row in await db.inbox_owner_feedback_since(since):
            if row["action"] != "replied":
                continue
            try:
                facts = json.loads(row["facts"] or "{}")
            except ValueError:
                facts = {}
            if facts.get("origin") == "auto":
                continue            # the Bot's own automatic reply: not the person's
            key = (row["source_id"], row["thread_key"])
            replied[key] = replied.get(key, False) or bool(facts.get("bot_draft"))
            misrouted += facts.get("lane") == "aware"
        latency = await store.latency_overall(MEASURE_DAYS)
        bot_sends = [s for s in await db.inbox_sent_with_drafts(since)
                     if str(s["model"] or "").startswith(drafting.BOT_MAKER_PREFIX)
                     and s["origin"] == "click"]

        def share(n: int, of: int) -> Optional[float]:
            return round(n / of, 3) if of else None
        return {
            "handled_by_hand_share": share(sum(1 for b in replied.values() if not b), len(replied)),
            "misrouted": misrouted,
            "stored_p90_s": latency["stored_p90_s"],
            "draft_ready_p90_s": latency["draft_p90_s"],
            "sent_unedited_share": share(sum(1 for s in bot_sends if s["unedited"]), len(bot_sends)),
        }

    # ── reply classes (core.bots.ladder) ─────────────────────────────────────

    async def reply_evidence(self, bot_id: str) -> list:
        from core.bots.ladder import Evidence
        from database import db
        since = store.ts(store.now() - timedelta(days=EVIDENCE_DAYS))
        out = []
        domains: dict[str, set[str]] = {}
        for d in await db.inbox_drafts_by_maker(f"{drafting.BOT_MAKER_PREFIX}{bot_id}", since):
            outcome, send = _outcome(d)
            if d["source_id"] not in domains:
                domains[d["source_id"]] = await _own_domains(d["source_id"])
            out.append(Evidence(draft=d["id"], item=d["item_id"], created_at=d["created_at"],
                                cls=_draft_class(d, send, domains[d["source_id"]]), outcome=outcome,
                                who=d["author"] or d["author_id"] or "",
                                send=send["id"] if send else None,
                                sent_at=send.get("sent_at") if send else None))
        return out

    async def reply_class(self, thread: BotThread, draft_id: str):
        from database import db
        item = await db.inbox_get_item(str(thread.ref.get("item_id") or ""))
        draft = await db.inbox_get_draft(draft_id)
        if item is None or draft is None or draft["item_id"] != item["id"]:
            return None
        return _draft_class({**item, "target": draft.get("target")}, None,
                            await _own_domains(item["source_id"]))

    async def auto_send(self, thread: BotThread, draft_id: str, origin: str) -> dict:
        from core.inbox import send as inbox_send
        from database import db
        item_id = str(thread.ref.get("item_id") or "")
        item = await db.inbox_get_item(item_id)
        if item is None:
            return {"held": "the item cannot be read again: kept for you", "result": "", "send": None}
        # the loop guard (module docstring): never an automatic answer to a machine
        if _automatic(_meta(item)):
            return {"held": "the message was written by a machine (a bot or an auto-reply): "
                            "kept for you", "result": "", "send": None}
        try:
            auto_sends = await db.inbox_thread_auto_sends(item["source_id"], item["thread_key"])
        except Exception as exc:  # noqa: BLE001 — cannot check: held
            return {"held": f"the thread's automatic sends cannot be read ({type(exc).__name__}): "
                            "kept for you", "result": "", "send": None}
        # the class answers its counterpart (the item's author): it goes only while they
        # are the newest to write in the thread as it is now -- in a channel thread or a
        # group DM anyone else posting last keeps the draft for the person (a 1:1 DM
        # always passes: nobody else writes there)
        held = await _newest_other_is(item, str(item.get("author_id") or ""), auto_sends)
        if held:
            return {"held": held, "result": "", "send": None}
        try:
            out = await inbox_send.send_prepared(item_id, draft_id, origin=origin)
        except inbox_send.SendRefused as exc:
            return {"result": f"not sent: {exc.code}", "send": None}
        status = out.get("status")
        if status == "sent":
            return {"result": f"sent ({out.get('to_label') or 'the thread'})", "send": out["id"]}
        if status in ("unknown", "reserved"):
            # never resent; the source may have taken it (core.inbox.send): told and demotable
            return {"result": "maybe sent: the outcome is unknown", "send": out.get("id")}
        return {"result": f"not sent: {status}" + (f" ({out.get('error')})" if out.get("error") else ""),
                "send": out.get("id")}

    async def follow_up_draft(self, thread: BotThread, notes: list, loop_item: str) -> str:
        """A follow-up draft for an open loop waiting on someone (``core.bots.loops``):
        on the thread's newest item, found by ``(source_id, thread_key)`` in any state --
        the person's own message, the one that waits, closed the item they answered --
        made by ``bots:<bot>:follow-up:<loop item>``, once per loop. An item that is not
        open is opened again, so the person can send the follow-up from the app; one they
        dismissed is not. Never a send."""
        from database import db
        sid, tk = str(thread.ref.get("source_id") or ""), str(thread.ref.get("thread_key") or "")
        if not sid or not tk:
            return "not done: not an Inbox thread"
        rows = await db.inbox_thread_rows(sid, tk, 1)
        if not rows:
            return "not done: no item of this thread is stored"
        item = rows[-1]
        maker = f"{drafting.BOT_MAKER_PREFIX}{thread.ref.get('bot') or 'bot'}:follow-up:{loop_item}"
        if maker in await db.inbox_item_draft_models(item["id"]):
            return "already prepared"
        if item["state"] == "dismissed":
            return "not done: you dismissed this thread in the Inbox"
        if item["state"] not in _OPEN:
            stamp = store.ts(store.now())
            if not await db.inbox_update_item(item["id"], stamp, expect_state=item["state"],
                                              state="open", snooze_until=None):
                return "not done: the item changed meanwhile"
            item = await db.inbox_get_item(item["id"]) or item
        try:
            row = await drafting.prepare_draft(item, notes=notes, by=maker)
        except drafting.DraftUnavailable as exc:
            return f"not done: {exc.code} ({exc.message})"[:200]
        return f"draft prepared ({row['id']})"

    def loop_thread_id(self, loop: dict) -> Optional[str]:
        """The thread id of an open loop as this input names threads now (``thread_id``),
        from the loop's own handle; None when the handle names no Inbox thread."""
        ref = loop.get("ref") if isinstance(loop.get("ref"), dict) else {}
        sid, tk = ref.get("source_id"), ref.get("thread_key")
        return thread_id(str(sid), str(tk)) if sid and tk else None

    async def must_handle(self, limit: int) -> list[DigestItem]:
        from database import db
        seen: set[tuple[str, str]] = set()
        ranked = []
        for r in await db.inbox_open_waiting_items():
            key = (r["source_id"], r["thread_key"])
            meta = _meta(r)
            if key in seen or (r["lane"] == "aware" and not meta.get("needs_action")):
                continue
            seen.add(key)       # newest first: the thread's row is its newest waiting item
            due = store._due(meta.get("due")) or ""
            rank = (int(r["priority"]), 0 if due else 1, due or "9999-12-31",
                    0 if r["lane"] == "reply" else 1, r["received_at"], r["id"])
            # triage's one-line reason; none (triage stores the subject then): the digest says
            # what it waits for, never the message's own words
            reason = r["reason"] or ""
            subject = " ".join((r["title"] or "").split())
            if reason and subject and (subject.startswith(reason) or reason.startswith(subject)):
                # an item triaged before triage stopped copying the subject into the reason:
                # the subject, whole or cut (the reason to 300, the subject to 500 unspaced)
                reason = ""
            ranked.append((rank, DigestItem(thread=thread_id(*key), who=r["author"] or r["author_id"],
                                            reason=reason, due=due,
                                            action="reply" if r["lane"] == "reply" else "look",
                                            reply_item=r["id"], rank=rank)))
        ranked.sort(key=lambda x: x[0])
        return [it for _, it in ranked[:max(0, int(limit))]]


async def _newest_other_is(item: dict, counterpart: str, auto_sends: list[dict]) -> str:
    """'' when the newest message not by the person in *item*'s thread, fetched fresh
    from its source, is by *counterpart*, a person wrote it (not ``is_bot`` nor
    ``automatic``), and none of *auto_sends* (the thread's automatic sends) went out at or
    after it; else why the automatic reply is held (the loop guard, module docstring)."""
    from database import db
    source_row = await db.inbox_get_source(item["source_id"])
    if source_row is None or not counterpart:
        return "the thread's counterpart cannot be checked: kept for you"
    try:
        source = await store.open_source(source_row)
    except Exception as exc:  # noqa: BLE001 — cannot check: held
        return f"the thread could not be read again ({type(exc).__name__}): kept for you"
    try:
        me = store.identity_from_row(source_row) or await source.whoami()
        thread = await asyncio.wait_for(source.thread(store.ref_from_json(item["thread_ref"])),
                                        DELIVERY_TIMEOUT_S)
        others = [m for m in thread.messages if not me.is_me(m.author_id)]
    except Exception as exc:  # noqa: BLE001 — cannot check: held
        return f"the thread could not be read again ({type(exc).__name__}): kept for you"
    finally:
        try:
            await source.close()
        except Exception:  # noqa: BLE001
            logger.debug("bots: source close failed", exc_info=True)
    if not others:
        return "nobody but you wrote in the thread: kept for you"
    newest = max(others, key=lambda m: m.received_at)
    if newest.is_bot or newest.extra.get("automatic"):
        return "the newest message in the thread was written by a machine: kept for you"
    if newest.author_id != counterpart:
        return "the newest message in the thread is not from the person this class answers: kept for you"
    newest_at = newest.received_at if newest.received_at.tzinfo else newest.received_at.astimezone()
    for send in auto_sends:
        try:
            at = store.parse_ts(send.get("sent_at") or send.get("created_at"))
        except ValueError:
            at = None       # when it went is unknown: as if after
        if at is None or at >= newest_at:
            return ("an automatic reply already went into this thread after the newest message "
                    "a person wrote: kept for you")
    return ""


def _json(raw: Any) -> dict:
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _outcome(draft: dict) -> tuple[str, Optional[dict]]:
    """How a Bot draft ended (``core.bots.ladder`` outcomes) and the send it rests on."""
    from core.bots import ladder
    sends = draft.get("sends") or []
    auto = [x for x in sends if str(x.get("origin") or "").startswith("auto")]
    if auto:
        return ladder.AUTO, auto[-1]
    failed = [x for x in sends if x.get("status") in ("failed", "unknown")]
    if failed:
        return ladder.FAILED, failed[-1]
    sent = [x for x in sends if x.get("status") == "sent"]
    if sent:
        last = sent[-1]
        if last.get("origin") == SendOrigin.SLACK_BUTTON.value:
            return ladder.SENT_UNREAD, last     # sent from Slack, where the text is not shown
        return (ladder.UNEDITED if last.get("text") == draft.get("text") else ladder.EDITED), last
    if sends or draft.get("state") in _OPEN:
        return ladder.PENDING, None          # a send in flight, or the item still waits
    return ladder.NOT_SENT, None


async def _own_domains(source_id: str) -> set[str]:
    """The mail domains of the person's own identity on a source (``_external``)."""
    from database import db
    row = await db.inbox_get_source(source_id)
    return _domains(store.identity_from_row(row)) if row else set()


def _draft_class(row: dict, send: Optional[dict], own_domains: set[str]):
    """The reply class of a draft's item (``core.bots.ladder.class_of``): ``public`` and
    the audience from the target the send went to, else the target the draft was made
    for (None without one: an older draft); ``external`` by the same rule as a thread's
    participant (``_external``) and recipients (``_recipients_external``: the item's To,
    Cc and Reply-To, unknown counting as outside), a mail target's recipient outside the
    person's domains, or a public target."""
    from core.bots.ladder import audience_of, class_of
    target = _json(send.get("target")) if send else {}
    if not target:
        target = _json(row.get("target"))
    if not target:
        return None
    public = bool(target.get("public"))
    author = row.get("author_id") or ""
    kind = str(row.get("source_kind") or "").split(":", 1)[0]
    to = target.get("recipients") if isinstance(target.get("recipients"), list) else []
    external = public or _external(author, own_domains, bool(_meta(row).get("external"))) \
        or _recipients_external(row, own_domains) \
        or (kind == "mail" and any(not isinstance(a, str) or _external(a, own_domains) or "@" not in a
                                   for a in to))
    return class_of(row.get("source_id"), author, bool(_meta(row).get("is_direct")), public,
                    external, audience_of(_audience_ids(target, row.get("source_kind") or "")))


def _audience_ids(target: dict, source_kind: str) -> list:
    """Who a reply reaches, as ids: the target's recipients, except that a Slack reply
    in a thread (``<channel>:<thread ts>``) reaches the channel's members, the same for
    every thread of the channel (the thread itself stays bound by the target sha)."""
    recipients = target.get("recipients") if isinstance(target.get("recipients"), list) else []
    if str(source_kind).split(":", 1)[0] == "slack":
        return [str(r).split(":", 1)[0] for r in recipients]
    return list(recipients)


# ── the owner and the delivery ───────────────────────────────────────────────

def _slack_rows_sql() -> str:
    return ("SELECT id, me FROM inbox_sources WHERE kind = 'slack' AND enabled = 1 "
            "AND category = 'conversation' ORDER BY created_at, id")


def _slack_id(me_json: Optional[str]) -> Optional[str]:
    me = store.identity_from_row({"me": me_json})
    ids = sorted(i for i in (me.ids if me else ()) if SLACK_USER_ID.fullmatch(i))
    return ids[0] if ids else None


def owner_slack_id() -> Optional[str]:
    """The person's own Slack user id (module docstring), None when no Slack source has
    one. Blocking: one read-only query; run it off the event loop."""
    from database import db
    try:
        conn = sqlite3.connect(f"file:{db.db_path}?mode=ro", uri=True, timeout=5)
    except sqlite3.Error as exc:
        logger.info("bots: the Inbox sources cannot be read (%s)", type(exc).__name__)
        return None
    try:
        rows = conn.execute(_slack_rows_sql()).fetchall()
    except sqlite3.Error as exc:
        logger.info("bots: the Inbox sources cannot be read (%s)", type(exc).__name__)
        return None
    finally:
        conn.close()
    for _sid, me_json in rows:
        found = _slack_id(me_json)
        if found:
            return found
    return None


async def _own_slack_row(user_id: str) -> Optional[dict]:
    """The person's own Slack source whose stored Slack id is *user_id* (oldest first)."""
    from database import db
    rows = [r for r in await db.inbox_list_sources()
            if r["kind"] == "slack" and r["enabled"] and r["category"] == "conversation"]
    rows.sort(key=lambda r: (r["created_at"], r["id"]))
    return next((r for r in rows if _slack_id(r.get("me")) == user_id), None)


async def confirm_owner(user_id: str, *, timeout: float = DELIVERY_TIMEOUT_S) -> bool:
    """Whether *user_id* is the person: the Slack source that stores it as the person's id
    says so in its live ``whoami``. False on any doubt (no source, it cannot be opened, it
    does not answer in *timeout* s)."""
    if not user_id:
        return False
    row = await _own_slack_row(user_id)
    if row is None:
        return False
    try:
        source = await store.open_source(row)
    except Exception as exc:  # noqa: BLE001 — cannot confirm: not the person
        logger.info("bots: the Slack source cannot be opened (%s)", type(exc).__name__)
        return False
    try:
        me = await asyncio.wait_for(source.whoami(), timeout)
        return user_id in me.ids
    except Exception as exc:  # noqa: BLE001 — cannot confirm: not the person
        logger.info("bots: the Slack source did not confirm the person (%s)", type(exc).__name__)
        return False
    finally:
        try:
            await source.close()
        except Exception:  # noqa: BLE001
            logger.debug("bots: source close failed", exc_info=True)


async def deliver_to_owner(dm) -> str:
    """Send the Bot's message to the person's own Slack DM (module docstring). A short
    result line; ``sent ...`` only when Slack took it."""
    from channels.egress_redactor import redact_text
    row = await _own_slack_row(dm.recipient)
    if row is None:
        return "not sent: no Slack source of yours has that id"
    try:
        source = await store.open_source(row)
    except Exception as exc:  # noqa: BLE001 — not sent; the source's health is not touched
        return f"not sent: the Slack source cannot be opened ({type(exc).__name__})"
    try:
        me = await source.whoami()
        if dm.recipient not in me.ids:
            return "not sent: the recipient is not you on this Slack source"
        from core.inbox import slack_button
        bot = slack_button.interactive_adapter()
        if bot is not None:
            result = await slack_button.deliver(bot, dm)
            if result is not None:
                return result       # posted through the bot, or why not
            # None: nothing was posted through the bot: link-only, below
        post = getattr(source, "post_to_self", None)
        if not callable(post):
            return "not sent: this Slack source cannot post to you"
        await asyncio.wait_for(post(redact_text(dm.text)), DELIVERY_TIMEOUT_S)
        return "sent to you on Slack"
    except asyncio.TimeoutError:
        return f"not sent: Slack did not answer in {int(DELIVERY_TIMEOUT_S)} s"
    except Exception as exc:  # noqa: BLE001 — recorded in the wake; never marks the source
        logger.info("bots: the message to the person was not sent (%s)", type(exc).__name__)
        return f"not sent: {type(exc).__name__}"
    finally:
        try:
            await source.close()
        except Exception:  # noqa: BLE001
            logger.debug("bots: source close failed", exc_info=True)


def install() -> None:
    """Register the Inbox input, the calendar input, the owner resolver and the delivery,
    and turn the Send button's click path on (module docstring)."""
    from core.bots import dm, inputs
    from core.inbox import slack_button
    from core.inbox.calendar_input import INPUT as CALENDAR, CalendarAdapter
    inputs.register(INPUT, InboxAdapter())
    inputs.register(CALENDAR, CalendarAdapter())
    dm.set_owner_resolver(owner_slack_id)
    dm.set_delivery(deliver_to_owner)
    slack_button.enable()
