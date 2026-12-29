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
     item, and again when others wrote on after it (``store.draft_outdated``): a second wake
     on the same item does not draft again;
   - ``close_item(thread)``: marks done the thread's open AWARE items that are past
     their due date or that the person answered elsewhere (``answered_at``); any other
     item stays as it is, whatever was proposed;
   - ``answered()`` / ``answered_told(ids)``: the automatic replies the person's daily message
     has one line on (``core.inbox.auto_reply``);
   - ``measures(bot_id)`` (§8.5, the last ``MEASURE_DAYS`` days): ``handled_by_hand_share``
     (of the threads the person replied to, the share with no Bot-prepared draft; the
     Bot's own automatic replies are not the person's),
     ``misrouted`` (items replied to while in AWARE), ``stored_p90_s`` /
     ``draft_ready_p90_s`` (``store.latency_overall``), ``sent_unedited_share`` (of the
     replies the person sent from a Bot draft, the share sent as drafted; the Bot's own
     automatic sends are not the person's and are left out). None where there is no
     sample;
   - ``follow_up_draft(thread, notes, loop_item)``: an open loop's follow-up (core.bots.loops):
     the thread's newest item by ``(source_id, thread_key)`` in any state, opened again
     when the person's own reply closed it, made by ``bots:<bot>:follow-up:<loop item>``
     once per loop; ``loop_thread_id(loop)``: a loop's
     thread id from its handle (``thread_id``: loops recorded with the older
     ``<source>:<thread>`` id are read with this one);
   - ``must_handle(limit)`` (§8.2 A): the open REPLY items and the AWARE items that need
     an action, one per thread, across sources, ranked by triage priority, then due date
     (dated first, earliest first), then REPLY first, then oldest first (that order is
     each item's ``rank``, merged by the runner with the other inputs'), each with
     triage's reason (none: the digest says what it waits for; never the message's own
     words). No model call.

   A participant is outside the organisation (research is told the thread reaches outside,
   ``BotThread.external``) when the source marked them (``meta.external``: on Slack, an author
   of another company's workspace, or an externally shared channel; ``meta.maybe_external``: of
   a workspace that Slack does not say is the company's), or for mail
   when their domain is none of the person's own, or the person has no address to
   compare with. A thread reaches outside (``BotThread.audience_external``) also when a
   stored mail of it went to such an address (To, Cc or Reply-To: ``meta.recipients``,
   ``_recipients_external``), or when who it went to is unknown (a mail stored before
   recipients were kept, none listed, too many to keep, or an address too long to keep
   whole). A mail thread stored before recipients were kept is therefore external until
   such rows leave its newest ``THREAD_MESSAGES``. Slack and GitHub have no per-message
   recipients: a reply reaches the channel or the repository, decided by the marks above
   and ``public``.

2. **The owner resolver** (``core.bots.dm.set_owner_resolver``), ``owner_slack_id``: the
   Slack user id in the stored identity (``store.identity_from_row``) of the person's own
   Slack source (enabled, the oldest first). None: no message is built, and the wake's
   record says why. It runs on the Bots pool (``executor.send_wake_message``): one
   read-only query of ``data.db``.

3. **The delivery** (``core.bots.dm.set_delivery``), ``deliver_to_owner``: only when the
   message's recipient is one of the ids that Slack source's live ``whoami`` gives. When a
   SwarmAI Slack bot is connected (``channel_gateway.connected_slack_adapter``), the message
   goes through that bot into its DM with the person (``_post_through_bot``); otherwise, or
   when nothing was posted through the bot, it goes through the source's ``post_to_self``
   (its own user id, no channel argument). Both post the same text, links only, after the
   outbound redactor once more. A result starting ``sent`` is a delivery; anything else says
   why nothing was sent. A failure is the wake's record only: it never changes the source's
   health, and nothing is ever sent to anyone but the person.

Public: ``InboxAdapter``, ``thread_id``, ``owner_slack_id``, ``deliver_to_owner``,
``install``, ``MAX_THREADS``, ``FIRST_LOOKBACK``, ``MEASURE_DAYS``, ``SLACK_USER_ID``.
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
from core.inbox import assistants, drafting, store
from core.inbox.owners import INBOX, owner_of
from core.inbox.sources.common import operation_budget

logger = logging.getLogger(__name__)

INPUT = "inbox"
MAX_THREADS = 30
FIRST_LOOKBACK = timedelta(hours=24)
THREAD_MESSAGES = 20
PENDING_ROWS = 500
MEASURE_DAYS = 7
COUNTERPART_DAYS = 30
DELIVERY_TIMEOUT_S = 60.0
#: opening the bot's DM with the person
OPEN_DM_TIMEOUT_S = 20.0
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


class InboxAdapter:
    """The Inbox's side of the Bot input contract (module docstring)."""

    async def connect(self) -> None:
        """One read of the Inbox's store (module docstring); raises when it cannot be read."""
        from database import db
        await db.inbox_items_seen_after(store.ts(store.now()), "", 1, owner=INBOX)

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
        return len(await db.inbox_items_seen_after(after_at, after_id, PENDING_ROWS, owner=INBOX))

    async def pending(self, bot_id: str, cursor: Any) -> tuple[list[BotThread], Any]:
        from database import db
        after_at, after_id = self._position(cursor)
        rows = await db.inbox_items_seen_after(after_at, after_id, PENDING_ROWS, owner=INBOX)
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
        named = await assistants.load()
        for sid, tk in keys:
            if sid not in sources:
                sources[sid] = await db.inbox_get_source(sid)
            thread = await self._thread(bot_id, sources[sid], sid, tk, named)
            if thread is not None:
                threads.append(thread)
        return threads, new_cursor

    async def _thread(self, bot_id: str, source_row: Optional[dict], sid: str,
                      tk: str, named: assistants.Named) -> Optional[BotThread]:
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
            meta = _meta(r)
            marked = bool(meta.get("external") or meta.get("maybe_external"))      # unknown is outside
            if author and (author not in people or (marked and not people[author].external)):
                people[author] = Participant(id=author, name=r["author"] or "",
                                             external=_external(author, own_domains, marked))
            shown = named.row(r)
            messages.append(BotMessage(author_id=author, text=shown["excerpt"] or "",
                                       at=store.parse_ts(r["received_at"]) or store.now(),
                                       author_name=shown["author"] or ""))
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
        latest = await db.inbox_latest_draft(item["id"])
        if latest is not None and not store.draft_outdated(item, latest) and any(
                str(m or "").startswith(drafting.BOT_MAKER_PREFIX)
                for m in await db.inbox_item_draft_models(item["id"])):
            return "already prepared"
        bot = str(thread.ref.get("bot") or "bot")
        try:
            row = await drafting.prepare_draft(item, notes=notes,
                                               by=f"{drafting.BOT_MAKER_PREFIX}{bot}")
        except drafting.DraftUnavailable as exc:
            return f"not done: {exc.code} ({exc.message})"[:200]
        return f"draft prepared ({row['id']})"

    async def answered(self) -> list[str]:
        """The automatic replies the person was not told of yet (core.inbox.auto_reply)."""
        from core.inbox.auto_reply import engine
        return await engine.untold()

    async def answered_told(self, ids: list[str]) -> None:
        from core.inbox.auto_reply import engine
        await engine.told(ids)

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
            if owner_of(facts.get("source_kind") or "") != INBOX:
                continue            # another Bot's source (core.inbox.owners)
            if facts.get("origin") == "auto":
                continue            # the Bot's own automatic reply: not the person's
            key = (row["source_id"], row["thread_key"])
            replied[key] = replied.get(key, False) or bool(facts.get("bot_draft"))
            misrouted += facts.get("lane") == "aware"
        latency = await store.latency_overall(MEASURE_DAYS)
        mine = {r["id"] for r in await db.inbox_list_sources() if owner_of(r["kind"]) == INBOX}
        bot_sends = [s for s in await db.inbox_sent_with_drafts(since) if s["source_id"] in mine
                     and str(s["model"] or "").startswith(drafting.BOT_MAKER_PREFIX)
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

    async def follow_up_draft(self, thread: BotThread, notes: list, loop_item: str) -> str:
        """A follow-up draft for an open loop waiting on someone (``core.bots.loops``):
        on the thread's newest item, found by ``(source_id, thread_key)`` in any state --
        the person's own message, the one that waits, closed the item they answered --
        made by ``bots:<bot>:follow-up:<loop item>``, once per loop. An item that is not
        open is opened again (meta ``woken_at``: its one-week age counts from then), so the
        person can send the follow-up from the app; one they dismissed is not, while one
        the one-week window dismissed (meta ``expired_at``, ``store.sweep_items``) is.
        A group conversation nobody named the person in gets none (its messages are in no
        list, ``core.inbox.groups``). Never a send."""
        from database import db
        sid, tk = str(thread.ref.get("source_id") or ""), str(thread.ref.get("thread_key") or "")
        if not sid or not tk:
            return "not done: not an Inbox thread"
        rows = await db.inbox_thread_rows(sid, tk, 1)
        item = rows[-1] if rows and rows[-1]["lane"] != "skip" else (
            await db.inbox_group_item(sid, tk) or (rows[-1] if rows else None))
        if item is None:
            return "not done: no item of this thread is stored"
        if item["lane"] == "skip" and _meta(item).get("is_group"):
            return "not done: a group conversation that does not name you gets no draft"
        maker = f"{drafting.BOT_MAKER_PREFIX}{thread.ref.get('bot') or 'bot'}:follow-up:{loop_item}"
        if maker in await db.inbox_item_draft_models(item["id"]):
            return "already prepared"
        if item["state"] == "dismissed" and not _meta(item).get("expired_at"):
            return "not done: you dismissed this thread in the Inbox"
        if item["state"] not in _OPEN:
            at = store.now()
            if not await db.inbox_update_item(item["id"], store.ts(at), expect_state=item["state"],
                                              state="open", snooze_until=None,
                                              meta=store.woken_meta(item, at)):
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
        named = await assistants.load()
        for r in await db.inbox_open_waiting_items(owner=INBOX):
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
            ranked.append((rank, DigestItem(thread=thread_id(*key), who=named.row(r)["author"] or r["author_id"],
                                            reason=reason, due=due,
                                            action="reply" if r["lane"] == "reply" else "look",
                                            reply_item=r["id"], rank=rank)))
        ranked.sort(key=lambda x: x[0])
        return [it for _, it in ranked[:max(0, int(limit))]]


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


async def deliver_to_owner(dm) -> str:
    """Send the Bot's message to the person's own Slack DM (module docstring). A short
    result line; ``sent ...`` only when Slack took it. Every call of the delivery shares
    one ``common.operation_budget`` of ``DELIVERY_TIMEOUT_S``: a post with no time left is
    refused unsent, never cut after it went out."""
    from channels.egress_redactor import redact_text
    row = await _own_slack_row(dm.recipient)
    if row is None:
        return "not sent: no Slack source of yours has that id"
    try:
        source = await store.open_source(row)
    except Exception as exc:  # noqa: BLE001 — not sent; the source's health is not touched
        return f"not sent: the Slack source cannot be opened ({type(exc).__name__})"
    try:
        with operation_budget(DELIVERY_TIMEOUT_S):
            me = await source.whoami()
            if dm.recipient not in me.ids:
                return "not sent: the recipient is not you on this Slack source"
            bot = _connected_bot()
            if bot is not None:
                # the bot's own ids first: what it posts into this DM is pulled back by this
                # source, and is never an item (store.delivery_bot_ids)
                await _remember_bot(row["id"], bot)
                result = await _post_through_bot(bot, dm)
                if result is not None:
                    return result       # posted through the bot, or why not
                # None: nothing was posted through the bot: the source posts it, below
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


def _connected_bot() -> Optional[Any]:
    """The SwarmAI Slack bot connected now, or None."""
    try:
        from channels.gateway import channel_gateway
        return channel_gateway.connected_slack_adapter()
    except Exception as exc:  # noqa: BLE001 — no gateway: the source posts it
        logger.debug("bots: no channel gateway (%s)", type(exc).__name__)
        return None


async def _post_through_bot(bot: Any, dm) -> Optional[str]:
    """Post *dm*'s text into *bot*'s own DM with the person. None when nothing was posted
    (the DM did not open, Slack refused the post), so the caller posts it another way; else
    a result line, ``sent ...`` only when Slack took it. A post with no clear answer may
    have gone out: it is reported not sent and never posted again elsewhere."""
    from channels.egress_redactor import redact_text
    try:
        channel = await asyncio.wait_for(bot.open_dm(dm.recipient), OPEN_DM_TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001 — a timeout too: nothing posted
        logger.info("bots: the bot's DM with the person did not open (%s)", type(exc).__name__)
        return None
    if not channel:
        return None
    try:
        ts = await asyncio.wait_for(bot.post_text(channel, redact_text(dm.text)), DELIVERY_TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001 — a timeout too; a refused post is None
        logger.info("bots: the bot's post got no clear answer (%s)", type(exc).__name__)
        return f"not sent: Slack gave the bot no clear answer ({type(exc).__name__})"
    return "sent to you on Slack" if ts else None


async def _remember_bot(source_id: str, bot) -> None:
    """Keep the delivery bot's Slack ids on the person's Slack source
    (``store.remember_delivery_bot``); a failure is logged, the delivery goes on."""
    ids = getattr(bot, "own_ids", None)
    try:
        ids = tuple(ids() if callable(ids) else ids or ())
        if ids:
            await store.remember_delivery_bot(source_id, ids)
    except Exception as exc:  # noqa: BLE001 — the next delivery records it again
        logger.info("bots: the delivery bot's id was not kept (%s)", type(exc).__name__)


def install() -> None:
    """Register the Inbox input, the calendar input, the owner resolver and the delivery
    (module docstring)."""
    from core.bots import dm, inputs
    from core.inbox.calendar_input import INPUT as CALENDAR, CalendarAdapter
    inputs.register(INPUT, InboxAdapter())
    inputs.register(CALENDAR, CalendarAdapter())
    dm.set_owner_resolver(owner_slack_id)
    dm.set_delivery(deliver_to_owner)
