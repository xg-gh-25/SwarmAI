"""Send from a Bot's Slack DM: an owner-only, single-use Send button (design
``docs/design/2026-11-27-bots.md`` §18, the §8.3 follow-up).

The Inbox send route refuses every caller in the backend's process tree (``caller.py``,
inbox design §8), and a Slack button click arrives inside the backend. So this is a second,
explicit send path for one case only: the person presses Send under a line of a Bot's DM to
them that has a prepared draft. It has no HTTP route: the only way in is a ``block_actions``
payload Slack delivered over a SwarmAI Slack bot's Socket Mode connection.

**Where the button can be.** Slack sends a click to the app that posted the message. The
self-DM (``bot_input.deliver_to_owner`` → the Inbox Slack source's ``post_to_self``) is
posted by slack-mcp or a user token of some other app, so a click there never reaches
SwarmAI. A button is therefore only possible when a SwarmAI Slack bot channel is running in
Socket Mode and its connection says it is connected (``interactive_adapter``:
``channels.gateway.channel_gateway.interactive_slack_adapter``). Then ``deliver`` posts the
wake's message through that bot into its DM with the person. With no such bot, or whenever
nothing was posted through it (it cannot open that DM, a step before the post fails, Slack
refuses the post), the message goes to the self-DM, link-only, as before. A post Slack
does not answer within ``POST_TIMEOUT_S`` may have gone out: it is reported not sent and
not posted again elsewhere (as the self-DM path does).

**The button** (``deliver``). A line gets one when its ``reply_item`` is an open Inbox item
whose latest draft has text and was **shown** to the person in the SwarmAI app with that
same text (``seen``), and whose reply target, fetched fresh (``send.target_for``), can send.
"Shown" is the record the desktop UI writes when it displays the draft
(``POST /api/inbox/items/{id}/draft/shown``: caller-checked like the send route, the only
writer of ``inbox_drafts.shown_at`` / ``shown_sha``); reading the draft
(``GET /items/{id}/draft``, which any local process can call and whose first read makes the
draft) never counts. A redraft is a new row, so it has to be shown again. Its value is ``<id>.<secret>``: a random secret only Slack holds; the row in
``inbox_send_buttons`` keeps its sha256 with what the line was built for: the Bot, the item,
the draft id, the draft text's sha256, the ``target_sha``, the person's Slack id and the
channel, then the message ts once posted. It expires after ``TOKEN_TTL`` and is used once.
The button says only ``Send the prepared reply``: the target's label is made of names the
sender chose (a mail's From name), so it never reaches the button; the line above names who,
escaped, and the token binds the target's sha. The draft is never in Slack.

**The click** (``dispatch_click`` → ``handle_click``), in order:

1. the Inbox delivery is installed on this backend (``enable``), else ignored;
2. the id names a row, the secret's sha256 matches it (constant time) and the click is on
   the message the row was posted in; else ignored, nothing used up;
3. the row is used up by one UPDATE (unused and unexpired): a second click finds it used
   and the line shows the first click's outcome; an expired one is marked ``expired``;
4. the clicker: the payload's ``user.id`` (authenticated by Slack) must be the row's
   recipient, the Slack id stored for the person's own Inbox Slack source
   (``bot_input.owner_slack_id``) and one of the ids that source's live ``whoami`` gives
   (``bot_input.confirm_owner``) -> else ``not_owner``;
5. the item's latest draft is still the row's draft with the same text sha -> else
   ``draft_changed``; it was shown in the app with that text (``seen``) -> else
   ``not_seen`` (the line says to open the reply in SwarmAI first); no send of the item is
   in flight -> else ``in_flight``;
6. ``send.send_item(..., origin=slack_button)`` with the row's ``target_sha``: send.py
   fetches the recipients again (``target_changed``), checks the item, the source and the
   redactor, reserves and records the send exactly as for a click in the app.

Every outcome is written on the row and shown in the DM: the clicked line's button becomes a
line saying what happened, with the open-in-SwarmAI link. Updates of one message are taken
one at a time and start from the blocks last written for it, so two clicks on different
lines do not undo each other. Every text sent to Slack goes through the outbound redactor.

What this does not stop (design §18 item 8): the person was shown that draft, which is not
proof they read it; the draft was written from a message that may carry an injection.

Public: ``ACTION_SEND``, ``TOKEN_TTL``, ``enable``, ``interactive_adapter``, ``text_sha``,
``seen``, ``deliver``, ``dispatch_click``, ``handle_click``.
"""
from __future__ import annotations

import asyncio
import copy
import hashlib
import hmac
import logging
import secrets
from collections import OrderedDict
from datetime import datetime, timedelta
from typing import Any, Optional

logger = logging.getLogger(__name__)

ACTION_SEND = "swarm_inbox_send"
TOKEN_TTL = timedelta(hours=24)
#: a used or expired row is kept this long past its expiry, then pruned at the next issue
KEEP_AFTER_EXPIRY = timedelta(days=7)
#: the time all lines of one message may spend resolving their reply targets
OFFERS_BUDGET_S = 60.0
TARGET_TIMEOUT_S = 30.0
#: opening the bot's DM with the person, and posting the message (a delivery is bounded by
#: OPEN_TIMEOUT_S + OFFERS_BUDGET_S + POST_TIMEOUT_S)
OPEN_TIMEOUT_S = 20.0
POST_TIMEOUT_S = 60.0
OWNER_CHECK_TIMEOUT_S = 30.0
LABEL_CHARS = 75            # Slack's limit for a button's text
_BLOCK_SEND = "swarm_send:"
_BLOCK_DONE = "swarm_done:"
_KEEP_MESSAGES = 200

_enabled = False
_IN_FLIGHT: set[asyncio.Task] = set()
#: the blocks last written for a message, ``(channel, ts)`` -> blocks (newest last)
_LAST_BLOCKS: "OrderedDict[tuple[str, str], list]" = OrderedDict()
_LOCKS: dict[tuple[str, str], asyncio.Lock] = {}


def enable(on: bool = True) -> None:
    """Turn the button path on (``bot_input.install``: only where the Inbox runs)."""
    global _enabled
    _enabled = bool(on)


def _now() -> datetime:
    from core.inbox import store
    return store.now()


def _ts(at: datetime) -> str:
    from core.inbox import store
    return store.ts(at)


def _sha(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def text_sha(text: str) -> str:
    """The sha256 (hex) of a draft's UTF-8 text: what the desktop UI reports as shown."""
    return _sha(text)


def seen(draft: Optional[dict]) -> bool:
    """*draft* (an ``inbox_drafts`` row) was shown to the person in the app with the text
    it has now (module docstring)."""
    return bool(draft and draft.get("shown_at") and draft.get("shown_sha")
                and hmac.compare_digest(str(draft["shown_sha"]), _sha(draft["text"])))


def interactive_adapter() -> Optional[Any]:
    """The SwarmAI Slack bot a click can reach now (module docstring), or None."""
    if not _enabled:
        return None
    try:
        from channels.gateway import channel_gateway
        return channel_gateway.interactive_slack_adapter()
    except Exception as exc:  # noqa: BLE001 — no gateway: no button
        logger.debug("slack_button: no channel gateway (%s)", type(exc).__name__)
        return None


# ── texts ────────────────────────────────────────────────────────────────────

_LABEL_EN = {"send_neutral": "Send the prepared reply"}
_LABEL_ZH = {"send_neutral": "发送备好的回复"}

_OUTCOME_EN = {
    "sent": "✓ Sent",
    "failed": "Not sent: the channel refused it. Open in SwarmAI to try again",
    "unknown": "Not confirmed that it went out. Check in SwarmAI",
    "in_flight": "Already being sent from SwarmAI",
    "checking": "Being handled",
    "expired": "This button expired. Open in SwarmAI to send",
    "not_owner": "Not sent: only you can send this reply",
    "draft_changed": "Not sent: the draft changed since this message. Open in SwarmAI to review it",
    "not_seen": "Not sent: you have not seen this reply in SwarmAI yet. Open it in SwarmAI first",
    "target_changed": "Not sent: the recipients changed since this message. Open in SwarmAI to review",
    "not_open": "Not sent: the item is already answered or closed",
    "cannot_send": "Not sent: the channel cannot send now. Open in SwarmAI",
    "redacted": "Not sent: the draft looks like it holds a credential. Open in SwarmAI to edit it",
    "source_unavailable": "Not sent: the channel could not be reached. Open in SwarmAI",
    "source_removed": "Not sent: the channel was removed",
    "not_found": "Not sent: the item no longer exists",
    "refused": "Not sent. Open in SwarmAI",
    "error": "Not sent: something went wrong. Open in SwarmAI",
}
_OUTCOME_ZH = {
    "sent": "✓ 已发送",
    "failed": "没发出去：渠道拒绝了。在 SwarmAI 里打开再试",
    "unknown": "还不确定发出去了没有，在 SwarmAI 里看",
    "in_flight": "SwarmAI 里正在发送这一条",
    "checking": "正在处理",
    "expired": "这个按钮过期了，在 SwarmAI 里打开发送",
    "not_owner": "没发：只有你本人能发这条回复",
    "draft_changed": "没发：这条消息之后草稿变了，在 SwarmAI 里打开看看",
    "not_seen": "没发：这份回复你还没在 SwarmAI 里看过，先在 SwarmAI 里打开",
    "target_changed": "没发：这条消息之后收件对象变了，在 SwarmAI 里打开看看",
    "not_open": "没发：这一条已经回过或关掉了",
    "cannot_send": "没发：渠道现在发不了，在 SwarmAI 里打开",
    "redacted": "没发：草稿里像是有凭据，在 SwarmAI 里打开改",
    "source_unavailable": "没发：连不上渠道，在 SwarmAI 里打开",
    "source_removed": "没发：渠道已经删掉了",
    "not_found": "没发：这一条已经不在了",
    "refused": "没发，在 SwarmAI 里打开",
    "error": "没发：出了点问题，在 SwarmAI 里打开",
}


def _button_text(label: str) -> str:
    """The button's words: what it does, never who it goes to. The target's label is
    made of names the sender chose (a mail's From name, a Slack display name), so it never
    reaches the button; the line above it names who, escaped (``core.bots.dm``), and the
    target is bound by its sha (*label* is kept on the token row only)."""
    from channels.egress_redactor import redact_text
    from core.ui_language import text
    return redact_text(text(_LABEL_EN, _LABEL_ZH, "send_neutral")[:LABEL_CHARS])


def _outcome_text(outcome: str, link: str) -> str:
    from core.ui_language import text
    key = outcome if outcome in _OUTCOME_EN else "refused"
    said = text(_OUTCOME_EN, _OUTCOME_ZH, key)
    return f"{said} · {link}" if link else said


# ── blocks ───────────────────────────────────────────────────────────────────

def _section(text: str) -> dict:
    return {"type": "section", "text": {"type": "mrkdwn", "text": text[:3000]}}


def _redact_blocks(value: Any) -> Any:
    """Every ``text`` string in *value* through the outbound redactor (a button's ``value``,
    the token, is not text and is left as it is)."""
    from channels.egress_redactor import redact_text
    if isinstance(value, list):
        return [_redact_blocks(v) for v in value]
    if isinstance(value, dict):
        return {k: (redact_text(v) if k == "text" and isinstance(v, str) else _redact_blocks(v))
                for k, v in value.items()}
    return value


def _blocks(dm, buttons: dict[int, tuple[str, str, str]]) -> list:
    blocks: list = []
    if dm.title:
        blocks.append(_section(dm.title))
    for i, line in enumerate(dm.lines):
        blocks.append(_section(line.text))
        if i in buttons:
            button_id, value, label = buttons[i]
            blocks.append({"type": "actions", "block_id": _BLOCK_SEND + button_id, "elements": [{
                "type": "button", "action_id": ACTION_SEND, "value": value,
                "text": {"type": "plain_text", "text": label, "emoji": False}}]})
    if not dm.lines:
        blocks.append(_section(dm.text))
    return _redact_blocks(blocks)


def _lock_free(lock: asyncio.Lock) -> bool:
    """Nobody holds *lock* or waits for it. A lock reads unlocked between its release and
    the woken waiter running; that waiter is still in ``_waiters`` until its ``acquire``
    returns, so a lock with one is not free."""
    return not lock.locked() and not getattr(lock, "_waiters", None)


def _remember(key: tuple[str, str], blocks: list) -> None:
    _LAST_BLOCKS[key] = blocks
    _LAST_BLOCKS.move_to_end(key)
    while len(_LAST_BLOCKS) > _KEEP_MESSAGES:
        old, _ = _LAST_BLOCKS.popitem(last=False)
        lock = _LOCKS.get(old)
        if lock is not None and _lock_free(lock):
            _LOCKS.pop(old, None)


# ── the message with buttons ─────────────────────────────────────────────────

async def _offer(item_id: str, deadline: float) -> Optional[dict]:
    """What a button for *item_id* binds, or None when the line gets no button."""
    from core.inbox import send
    from database import db
    item = await db.inbox_get_item(item_id)
    if item is None or item["state"] != "open":
        return None
    draft = await db.inbox_latest_draft(item_id)
    if draft is None or not (draft["text"] or "").strip() or not seen(draft):
        return None
    left = deadline - asyncio.get_running_loop().time()
    if left <= 0:
        return None
    try:
        target = await asyncio.wait_for(send.target_for(item_id), min(TARGET_TIMEOUT_S, left))
    except send.SendRefused:
        return None
    except asyncio.TimeoutError:
        logger.info("slack_button: the reply target of %s did not resolve in time", item_id)
        return None
    except Exception as exc:  # noqa: BLE001 — no target: no button
        logger.info("slack_button: no reply target for %s (%s)", item_id, type(exc).__name__)
        return None
    if not target.get("can_send") or not target.get("target_sha"):
        return None
    return {"draft_id": draft["id"], "text_sha": _sha(draft["text"]),
            "target_sha": target["target_sha"],
            "label": target.get("label") or item.get("author") or ""}


async def deliver(adapter: Any, dm) -> Optional[str]:
    """Post *dm* (``core.bots.dm.OwnerDM``) through *adapter* into its DM with the person,
    with a Send button under each line that can have one (module docstring). None when
    nothing was posted through the bot (the caller then posts link-only); otherwise a
    result line, ``sent ...`` only when Slack took the message."""
    from channels.egress_redactor import redact_text
    from database import db
    try:
        channel = await asyncio.wait_for(adapter.open_dm(dm.recipient), OPEN_TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001 — a timeout too: nothing posted, link-only
        logger.info("slack_button: the bot's DM with the person did not open (%s)",
                    type(exc).__name__)
        return None
    if not channel:
        return None
    ids: list[str] = []
    try:
        now = _now()
        await db.inbox_prune_buttons(_ts(now - KEEP_AFTER_EXPIRY))
        deadline = asyncio.get_running_loop().time() + OFFERS_BUDGET_S
        buttons: dict[int, tuple[str, str, str]] = {}
        seen: set[str] = set()
        for i, line in enumerate(dm.lines):
            if not line.reply_item or line.reply_item in seen:
                continue
            seen.add(line.reply_item)
            offer = await _offer(line.reply_item, deadline)
            if offer is None:
                continue
            button_id, secret = secrets.token_hex(8), secrets.token_urlsafe(24)
            stamp = _ts(_now())
            await db.inbox_insert_button({
                "id": button_id, "secret_sha": _sha(secret), "bot_id": dm.bot or "",
                "item_id": line.reply_item, "draft_id": offer["draft_id"],
                "text_sha": offer["text_sha"], "target_sha": offer["target_sha"],
                "recipient": dm.recipient, "label": offer["label"][:200], "link": line.link,
                "channel": channel, "message_ts": None, "created_at": stamp,
                "expires_at": _ts(now + TOKEN_TTL), "consumed_at": None, "outcome": "",
                "send_id": None, "updated_at": stamp})
            ids.append(button_id)
            buttons[i] = (button_id, f"{button_id}.{secret}", _button_text(offer["label"]))
        blocks = _blocks(dm, buttons)
    except Exception:  # noqa: BLE001 — nothing posted yet: link-only, no button left behind
        logger.warning("slack_button: the message with buttons was not built", exc_info=True)
        await _drop(ids)
        return None
    try:
        ts = await asyncio.wait_for(adapter.post_blocks(channel, blocks, redact_text(dm.text)),
                                    POST_TIMEOUT_S)
    except asyncio.TimeoutError:
        # Slack may have taken it: not posted again; its buttons still check their channel
        return f"not sent: the Slack bot did not answer in {int(POST_TIMEOUT_S)} s"
    except Exception as exc:  # noqa: BLE001 — post_blocks reports failure as None
        logger.info("slack_button: the bot's post failed (%s)", type(exc).__name__)
        ts = None
    if not ts:
        await _drop(ids)
        return None         # Slack did not take it: link-only
    try:
        await db.inbox_bind_buttons(ids, ts, _ts(_now()))
    except Exception:  # noqa: BLE001 — posted: an unbound button still checks its channel
        logger.warning("slack_button: posted, but the buttons were not bound to it", exc_info=True)
    _remember((channel, ts), blocks)
    if ids:
        return f"sent to you on Slack ({len(ids)} with a Send button)"
    return "sent to you on Slack"


async def _drop(ids: list[str]) -> None:
    from database import db
    try:
        await db.inbox_delete_buttons(ids)
    except Exception:  # noqa: BLE001 — unbound rows expire and are pruned
        logger.warning("slack_button: unposted buttons not removed", exc_info=True)


# ── the click ────────────────────────────────────────────────────────────────

def dispatch_click(adapter: Any, body: dict) -> None:
    """Start ``handle_click`` on the running loop (the adapter calls this from its Socket
    Mode thread through ``call_soon_threadsafe``); the task is kept until it ends."""
    task = asyncio.get_running_loop().create_task(handle_click(adapter, body))
    _IN_FLIGHT.add(task)
    task.add_done_callback(_IN_FLIGHT.discard)


def _click_parts(body: dict) -> tuple[str, str, str, str]:
    """(value, clicker, channel, message ts) of a block_actions payload."""
    action = next((a for a in body.get("actions") or () if isinstance(a, dict)
                   and a.get("action_id") == ACTION_SEND), {})
    container = body.get("container") or {}
    channel = str((body.get("channel") or {}).get("id") or container.get("channel_id") or "")
    ts = str(container.get("message_ts") or (body.get("message") or {}).get("ts") or "")
    clicker = str((body.get("user") or {}).get("id") or "")
    return str(action.get("value") or ""), clicker, channel, ts


async def handle_click(adapter: Any, body: dict) -> str:
    """One press of a Send button (module docstring). Returns what it did: ``ignored`` /
    ``rejected`` (nothing used up), ``used`` (a second click), or the outcome written on
    the row. Never raises."""
    try:
        return await _handle(adapter, body)
    except Exception:  # noqa: BLE001 — a click never takes the adapter down
        logger.warning("slack_button: a Send click failed", exc_info=True)
        return "error"


async def _handle(adapter: Any, body: dict) -> str:
    from database import db
    if not _enabled:
        logger.info("slack_button: a Send click on a backend without the Inbox delivery; ignored")
        return "ignored"
    value, clicker, channel, ts = _click_parts(body)
    button_id, _, secret = value.partition(".")
    row = await db.inbox_get_button(button_id) if button_id and secret else None
    if row is None or not hmac.compare_digest(row["secret_sha"], _sha(secret)):
        logger.warning("slack_button: a Send click with an unknown button; ignored")
        return "rejected"
    if channel != row["channel"] or (row["message_ts"] and ts != row["message_ts"]):
        logger.warning("slack_button: button %s clicked outside its own message; ignored", button_id)
        return "rejected"
    stamp = _ts(_now())
    if not await db.inbox_consume_button(button_id, stamp):
        if await db.inbox_expire_button(button_id, stamp):
            await _show(adapter, body, row, "expired")
            return "expired"
        await _show(adapter, body, row, None)    # what the row says, read under the lock
        return "used"
    outcome, send_id = await _decide_and_send(row, clicker)
    await db.inbox_settle_button(button_id, outcome, send_id, _ts(_now()))
    logger.info("slack_button: button %s item %s -> %s", button_id, row["item_id"], outcome)
    await _show(adapter, body, row, outcome)
    return outcome


async def _decide_and_send(row: dict, clicker: str) -> tuple[str, Optional[str]]:
    from core.inbox import send
    from core.inbox.models import SendOrigin
    from database import db
    try:
        if not await _is_owner(clicker, row["recipient"]):
            return "not_owner", None
        draft = await db.inbox_latest_draft(row["item_id"])
        if draft is None or draft["id"] != row["draft_id"] or _sha(draft["text"]) != row["text_sha"]:
            return "draft_changed", None
        if not seen(draft):
            return "not_seen", None
        if await db.inbox_open_send(row["item_id"]) is not None:
            return "in_flight", None
        out = await send.send_item(row["item_id"], draft["text"], row["target_sha"],
                                   draft_id=row["draft_id"], origin=SendOrigin.SLACK_BUTTON)
    except send.SendRefused as exc:
        return (exc.code if exc.code in _OUTCOME_EN else "refused"), None
    except Exception:  # noqa: BLE001 — not sent by this path; recorded as an error
        logger.warning("slack_button: the send failed before an outcome", exc_info=True)
        return "error", None
    status = str(out.get("status") or "")
    outcome = status if status in ("sent", "failed", "unknown") else "in_flight"
    return outcome, out.get("id")


async def _is_owner(clicker: str, recipient: str) -> bool:
    """The clicker is the person: the button's recipient, the Slack id stored for their
    own Inbox Slack source, and an id that source's live whoami gives."""
    from core import executors
    from core.inbox import bot_input
    if not clicker or not bot_input.SLACK_USER_ID.fullmatch(clicker) or clicker != recipient:
        return False
    if await executors.run_in("bots", bot_input.owner_slack_id) != clicker:
        return False
    return await bot_input.confirm_owner(clicker, timeout=OWNER_CHECK_TIMEOUT_S)


def _lock_for(key: tuple[str, str]) -> asyncio.Lock:
    """The lock of one message's updates. Bounded: past twice ``_KEEP_MESSAGES`` the free
    locks (``_lock_free``) of messages no longer remembered are dropped."""
    lock = _LOCKS.get(key)
    if lock is None:
        if len(_LOCKS) >= 2 * _KEEP_MESSAGES:
            for old in [k for k, v in _LOCKS.items() if k not in _LAST_BLOCKS and _lock_free(v)]:
                _LOCKS.pop(old, None)
        lock = _LOCKS[key] = asyncio.Lock()
    return lock


async def _show(adapter: Any, body: dict, row: dict, outcome: Optional[str]) -> None:
    """The clicked line's button becomes a line saying *outcome* (module docstring). None:
    a second click, which shows what the row says now, read under the message's lock; a
    line already showing an outcome is never put back to ``checking``."""
    from channels.egress_redactor import redact_text
    from database import db
    message = body.get("message") or {}
    key = (row["channel"], row["message_ts"] or _click_parts(body)[3])
    if not key[1]:
        return
    async with _lock_for(key):
        if outcome is None:
            outcome = (await db.inbox_get_button(row["id"]) or row)["outcome"] or "checking"
        blocks = copy.deepcopy(_LAST_BLOCKS.get(key) or message.get("blocks") or [])
        status = {"type": "context", "block_id": _BLOCK_DONE + row["id"],
                  "elements": [{"type": "mrkdwn", "text": _outcome_text(outcome, row["link"])}]}
        ids = {_BLOCK_SEND + row["id"], _BLOCK_DONE + row["id"]}
        at = next((i for i, b in enumerate(blocks) if isinstance(b, dict) and b.get("block_id") in ids), None)
        if at is None:
            blocks.append(status)
        elif outcome == "checking" and blocks[at].get("block_id") == _BLOCK_DONE + row["id"]:
            return
        else:
            blocks[at] = status
        blocks = _redact_blocks(blocks)
        if await adapter.update_blocks(key[0], key[1], blocks,
                                       redact_text(str(message.get("text") or ""))):
            _remember(key, blocks)
