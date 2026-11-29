"""The Send button on a Bot's Slack DM (core/inbox/slack_button.py, design
2026-11-27-bots §18).

R1: a line gets a button only when a SwarmAI Slack bot is connected in Socket Mode and its
item has a prepared draft, shown to the person in the app with its current text (§18 item
8: a draft never shown, or redrafted since, gets none), whose target resolves; the token is stored server-side, bound and
expiring. R2: a fresh owner click sends exactly once through send.py (origin slack_button);
a second click, an expired token, another user, a changed draft, a draft not shown with its
current text (``not_seen``) or changed recipients send nothing and update the DM; a forged token or a backend without the Inbox delivery uses
nothing up. R3: no draft text in any Slack payload. R4: such a send reads as the person's
click. The Slack adapter routes the action to this path.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Optional

import pytest

from core.bots import dm
from core.inbox import bot_input, slack_button, store
from core.inbox.models import Identity, ReplyTarget, SendReceipt, Thread, ThreadRef
from tests import inbox_bot_fixtures as ib
from tests import inbox_fakes as fx

REPO = Path(__file__).resolve().parents[2]
BOT_DM = "D0BOTDM01"
TS = "1764400000.000100"
DRAFT = ib.DRAFT_TEXT


@dataclass
class SendingSlack(ib.FakeSlack):
    """The person's Slack source, which also sends a reply (the button's send)."""
    recipients: tuple = ("D0PRIYA01",)
    sent: list = field(default_factory=list)

    async def thread(self, ref: ThreadRef) -> Thread:
        return Thread(ref=ref, messages=(), target=ReplyTarget(label="DM · Priya",
                                                               recipients=self.recipients))

    async def reply(self, ref: ThreadRef, text: str) -> SendReceipt:
        self.sent.append((ref, text))
        return SendReceipt(external_msg_id=f"D0PRIYA01:{len(self.sent)}.0", url="https://x/s")


class FakeBot:
    """A SwarmAI Slack bot adapter: what it posted and updated, as Slack would get it."""
    channel_type = "slack"

    def __init__(self, *, ready: bool = True, dm_channel: Optional[str] = BOT_DM,
                 post_ts: Optional[str] = TS) -> None:
        self.ready, self.dm_channel, self.post_ts = ready, dm_channel, post_ts
        self.posts: list[dict] = []
        self.updates: list[dict] = []
        self.opened: list[str] = []

    def interactive_ready(self) -> bool:
        return self.ready

    async def open_dm(self, user_id: str) -> Optional[str]:
        self.opened.append(user_id)
        return self.dm_channel

    async def post_blocks(self, channel, blocks, text):
        self.posts.append({"channel": channel, "blocks": blocks, "text": text})
        return self.post_ts

    async def update_blocks(self, channel, ts, blocks, text):
        self.updates.append({"channel": channel, "ts": ts, "blocks": blocks, "text": text})
        return True

    def payloads(self) -> str:
        return json.dumps(self.posts + self.updates, ensure_ascii=False)


async def _setup(monkeypatch, *, bot: Optional[FakeBot] = None, fake: Optional[SendingSlack] = None):
    from channels.gateway import channel_gateway
    await fx.clear()
    fake = ib.install_slack(monkeypatch, fake or SendingSlack())
    await ib.add_slack_source()
    monkeypatch.setattr(slack_button, "_enabled", True)
    monkeypatch.setattr(slack_button, "_LAST_BLOCKS", type(slack_button._LAST_BLOCKS)())
    monkeypatch.setattr(dm, "_owner_resolver", bot_input.owner_slack_id)
    monkeypatch.setattr(channel_gateway, "_adapters", {"ch-slack": bot} if bot is not None else {})
    return fake


async def _draft(item_id: str, text: str = DRAFT, *, at=None, draft_id: Optional[str] = None,
                 shown: bool = True) -> str:
    """A draft of *item_id*; *shown*: also recorded as shown in the app with its text (what
    ``POST /items/{id}/draft/shown`` writes; tested through the route below)."""
    from database import db
    did = draft_id or store.new_id("drf")
    await db.inbox_insert_draft({"id": did, "item_id": item_id, "text": text, "lang": "en",
                                 "note": "", "model": "bots:inbox",
                                 "created_at": store.ts(at or store.now())})
    if shown:
        assert await db.inbox_mark_draft_shown(did, item_id, slack_button.text_sha(text),
                                               store.ts(store.now()))
    return did


async def _set_shown(draft_id: str, shown_at, shown_sha: str) -> None:
    from database import db
    from database.sqlite import _get_pool
    async with _get_pool(str(db.db_path)).borrow(readonly=False) as conn:
        await conn.execute("UPDATE inbox_drafts SET shown_at = ?, shown_sha = ? WHERE id = ?",
                           (shown_at, shown_sha, draft_id))
        await conn.commit()


def _message(*item_ids: str) -> dm.OwnerDM:
    items = [dm.DMItem(who="Priya", what=f"{n}. waits on your reply", due="", action="reply",
                       link=dm.open_link(ib.BOT, f"ib-{n}"), reply_item=i)
             for n, i in enumerate(item_ids, start=1)]
    return dm.build_owner_dm(items, title="Inbox · today, 1 need you", bot=ib.BOT)


def _buttons(post: dict) -> list[dict]:
    return [e for b in post["blocks"] if b.get("type") == "actions" for e in b["elements"]]


def _click(value: str, *, user: str = ib.OWNER, channel: str = BOT_DM, ts: str = TS,
           blocks: Optional[list] = None) -> dict:
    return {"type": "block_actions", "user": {"id": user, "team_id": "T1"},
            "api_app_id": "A1", "channel": {"id": channel},
            "container": {"type": "message", "channel_id": channel, "message_ts": ts},
            "message": {"ts": ts, "text": "Inbox · today", "blocks": blocks or []},
            "actions": [{"action_id": slack_button.ACTION_SEND, "value": value,
                         "block_id": "x", "type": "button"}]}


def _line_status(update: dict, button_id: str) -> str:
    (block,) = [b for b in update["blocks"] if b.get("block_id") == f"swarm_done:{button_id}"]
    return block["elements"][0]["text"]


async def _sends(item_id: str) -> list[dict]:
    from database import db
    rows = await db.inbox_sends(("reserved", "sent", "failed", "unknown"))
    return [r for r in rows if r["item_id"] == item_id]


async def _delivered(monkeypatch, bot: FakeBot, **kw):
    fake = await _setup(monkeypatch, bot=bot, **kw)
    item = await ib.add_item("e1")
    draft_id = await _draft(item["id"])
    result = await bot_input.deliver_to_owner(_message(item["id"]))
    (button,) = _buttons(bot.posts[-1])
    return fake, item, draft_id, result, button


async def test_owner_click_fresh_token_sends_once(monkeypatch):
    from database import db
    bot = FakeBot()
    fake, item, draft_id, result, button = await _delivered(monkeypatch, bot)
    assert result == "sent to you on Slack (1 with a Send button)"
    assert fake.posts == [], "with a connected bot the message goes through the bot, not the self-DM"
    assert bot.opened == [ib.OWNER] and bot.posts[0]["channel"] == BOT_DM
    assert button["action_id"] == slack_button.ACTION_SEND
    assert button["text"]["text"] == "Send prepared reply to DM · Priya"
    button_id, secret = button["value"].split(".", 1)
    row = await db.inbox_get_button(button_id)
    target = await __import__("core.inbox.send", fromlist=["x"]).target_for(item["id"])
    assert row["secret_sha"] == slack_button._sha(secret) and secret not in json.dumps(row)
    assert (row["bot_id"], row["item_id"], row["draft_id"], row["recipient"]) == \
        (ib.BOT, item["id"], draft_id, ib.OWNER)
    assert row["text_sha"] == slack_button._sha(DRAFT) and row["target_sha"] == target["target_sha"]
    assert (row["channel"], row["message_ts"], row["consumed_at"]) == (BOT_DM, TS, None)
    created, expires = store.parse_ts(row["created_at"]), store.parse_ts(row["expires_at"])
    assert timedelta(hours=23, minutes=59) < expires - created <= timedelta(hours=24)

    assert await slack_button.handle_click(bot, _click(button["value"])) == "sent"
    assert fake.sent == [(store.ref_from_json(item["thread_ref"]), DRAFT)], "sent exactly once"
    (send_row,) = await _sends(item["id"])
    assert (send_row["origin"], send_row["status"], send_row["draft_id"]) == \
        ("slack_button", "sent", draft_id)
    assert (await db.inbox_get_item(item["id"]))["state"] == "replied"
    row = await db.inbox_get_button(button_id)
    assert row["consumed_at"] and row["outcome"] == "sent" and row["send_id"] == send_row["id"]
    (update,) = bot.updates
    assert (update["channel"], update["ts"]) == (BOT_DM, TS)
    assert _line_status(update, button_id).startswith("✓ Sent")
    assert not [b for b in update["blocks"] if b.get("type") == "actions"], "the button is gone"


async def test_second_click_sends_nothing_and_shows_first_outcome(monkeypatch):
    bot = FakeBot()
    fake, item, _d, _r, button = await _delivered(monkeypatch, bot)
    assert await slack_button.handle_click(bot, _click(button["value"])) == "sent"
    stale = bot.posts[0]["blocks"]          # the second click's payload still has the button
    assert await slack_button.handle_click(bot, _click(button["value"], blocks=stale)) == "used"
    assert len(fake.sent) == 1 and len(await _sends(item["id"])) == 1
    assert len(bot.updates) == 2
    button_id = button["value"].split(".", 1)[0]
    assert _line_status(bot.updates[1], button_id).startswith("✓ Sent")


async def test_expired_token_sends_nothing(monkeypatch):
    from database import db
    bot = FakeBot()
    fake, item, _d, _r, button = await _delivered(monkeypatch, bot)
    later = store.now() + slack_button.TOKEN_TTL + timedelta(seconds=1)
    monkeypatch.setattr(slack_button, "_now", lambda: later)
    assert await slack_button.handle_click(bot, _click(button["value"])) == "expired"
    assert fake.sent == [] and await _sends(item["id"]) == []
    button_id = button["value"].split(".", 1)[0]
    assert (await db.inbox_get_button(button_id))["outcome"] == "expired"
    status = _line_status(bot.updates[-1], button_id)
    assert "expired" in status and dm.open_link(ib.BOT, "ib-1") in status
    # clicked again: still expired, still nothing sent
    assert await slack_button.handle_click(bot, _click(button["value"])) == "used"
    assert fake.sent == [] and "expired" in _line_status(bot.updates[-1], button_id)


async def test_other_user_click_sends_nothing(monkeypatch):
    bot = FakeBot()
    fake = await _setup(monkeypatch, bot=bot)
    a = await ib.add_item("e1")
    b = await ib.add_item("e2", channel="D0SAM0001", author="U0SAM0003", name="Sam")
    await _draft(a["id"])
    await _draft(b["id"])
    await bot_input.deliver_to_owner(_message(a["id"], b["id"]))
    first, second = _buttons(bot.posts[0])
    assert await slack_button.handle_click(bot, _click(first["value"], user="U0ATTACK1")) == "not_owner"
    status = _line_status(bot.updates[-1], first["value"].split(".", 1)[0])
    assert "only you" in status and dm.open_link(ib.BOT, "ib-1") in status
    # the clicker is the stored owner id, but the source's live whoami does not say so
    fake.me = Identity(ids=frozenset({"U0SOMEONE"}), display="?")
    assert await slack_button.handle_click(bot, _click(second["value"])) == "not_owner"
    assert fake.sent == [] and await _sends(a["id"]) == [] and await _sends(b["id"]) == []
    assert len(bot.updates) == 2


async def test_changed_draft_sends_nothing(monkeypatch):
    from database import db
    bot = FakeBot()
    fake, item, _d, _r, button = await _delivered(monkeypatch, bot)
    await _draft(item["id"], "Hi Priya, a different reply.", at=store.now() + timedelta(seconds=5))
    assert await slack_button.handle_click(bot, _click(button["value"])) == "draft_changed"
    assert fake.sent == [] and await _sends(item["id"]) == []
    assert "draft changed" in _line_status(bot.updates[-1], button["value"].split(".", 1)[0])
    # the same draft id with other text (sha differs) is a change too
    fake2, item2, draft_id, _r, button2 = await _delivered(monkeypatch, FakeBot())
    async with __import__("database.sqlite", fromlist=["x"])._get_pool(str(db.db_path)).borrow(
            readonly=False) as conn:
        await conn.execute("UPDATE inbox_drafts SET text = ? WHERE id = ?", ("edited", draft_id))
        await conn.commit()
    bot2 = FakeBot()
    assert await slack_button.handle_click(bot2, _click(button2["value"])) == "draft_changed"
    assert fake2.sent == [] and bot2.updates


async def test_changed_recipients_sends_nothing(monkeypatch):
    bot = FakeBot()
    fake, item, _d, _r, button = await _delivered(monkeypatch, bot)
    fake.recipients = ("D0PRIYA01", "U0MALLORY")      # fetched fresh at the click
    assert await slack_button.handle_click(bot, _click(button["value"])) == "target_changed"
    assert fake.sent == [] and await _sends(item["id"]) == []
    assert "recipients changed" in _line_status(bot.updates[-1], button["value"].split(".", 1)[0])


async def test_unknown_token_or_not_installed_consumes_nothing(monkeypatch):
    from database import db
    bot = FakeBot()
    fake, item, _d, _r, button = await _delivered(monkeypatch, bot)
    button_id, secret = button["value"].split(".", 1)
    for value in (f"{button_id}.wrong-secret", "nosuch.secret", button_id, ""):
        assert await slack_button.handle_click(bot, _click(value)) == "rejected"
    assert await slack_button.handle_click(bot, _click(button["value"], ts="1.000")) == "rejected"
    assert await slack_button.handle_click(bot, _click(button["value"], channel="D0OTHER01")) == "rejected"
    monkeypatch.setattr(slack_button, "_enabled", False)
    assert await slack_button.handle_click(bot, _click(button["value"])) == "ignored"
    assert (await db.inbox_get_button(button_id))["consumed_at"] is None, "nothing used up"
    assert fake.sent == [] and bot.updates == []
    monkeypatch.setattr(slack_button, "_enabled", True)
    assert await slack_button.handle_click(bot, _click(button["value"])) == "sent"
    assert len(fake.sent) == 1


async def test_no_draft_text_in_any_slack_payload(monkeypatch):
    bot = FakeBot()
    fake = await _setup(monkeypatch, bot=bot)
    items = [await ib.add_item(f"e{n}", channel=f"D0CHAN00{n}") for n in range(1, 5)]
    for it in items:
        await _draft(it["id"])
    await bot_input.deliver_to_owner(_message(*[it["id"] for it in items]))
    buttons = _buttons(bot.posts[0])
    assert len(buttons) == 4
    await _draft(items[1]["id"], DRAFT + " (v2)", at=store.now() + timedelta(seconds=5))
    # quick clicks: each payload still carries the message as first posted (a stale copy)
    stale = bot.posts[0]["blocks"]
    assert await slack_button.handle_click(bot, _click(buttons[0]["value"], blocks=stale)) == "sent"
    assert await slack_button.handle_click(bot, _click(buttons[0]["value"], blocks=stale)) == "used"
    assert await slack_button.handle_click(bot, _click(buttons[1]["value"], blocks=stale)) == "draft_changed"
    assert await slack_button.handle_click(bot, _click(buttons[2]["value"], user="U0X0X0X0X",
                                                       blocks=stale)) == "not_owner"
    assert len(bot.updates) == 4
    payloads = bot.payloads()
    for piece in (DRAFT, "Thursday", "rollout starts"):
        assert piece not in payloads, "the draft never goes to Slack"
    # one message, and every line's outcome kept: the later updates did not undo the first
    last = bot.updates[-1]["blocks"]
    done = [b for b in last if str(b.get("block_id", "")).startswith("swarm_done:")]
    assert len(done) == 3 and len([b for b in last if b.get("type") == "actions"]) == 1


async def test_no_button_without_interactive_integration(monkeypatch):
    from database import db
    for bot in (None, FakeBot(ready=False), FakeBot(dm_channel=None)):
        fake = await _setup(monkeypatch, bot=bot)
        item = await ib.add_item("e1")
        await _draft(item["id"])
        assert await bot_input.deliver_to_owner(_message(item["id"])) == "sent to you on Slack"
        (text,) = fake.posts
        assert "swarmai://bots/" in text and DRAFT not in text
        assert bot is None or bot.posts == []
        assert await db.inbox_get_button("x") is None
        from database.sqlite import _get_pool
        async with _get_pool(str(db.db_path)).borrow(readonly=True) as conn:
            (n,) = await (await conn.execute("SELECT COUNT(*) FROM inbox_send_buttons")).fetchone()
        assert n == 0, "no token without a bot that can receive the click"
    # a bot that is ready but no Inbox delivery on this backend: link-only too
    fake = await _setup(monkeypatch, bot=FakeBot())
    monkeypatch.setattr(slack_button, "_enabled", False)
    item = await ib.add_item("e1")
    await _draft(item["id"])
    assert await bot_input.deliver_to_owner(_message(item["id"])) == "sent to you on Slack"
    assert len(fake.posts) == 1


async def test_lines_without_draft_get_no_button(monkeypatch):
    from database import db
    bot = FakeBot()
    fake = await _setup(monkeypatch, bot=bot)
    no_draft = await ib.add_item("e1")
    closed = await ib.add_item("e2", channel="D0SAM0001", state="done")
    await _draft(closed["id"])
    cannot = await ib.add_item("e3", channel="D0LEE0001")
    await _draft(cannot["id"])
    await db.inbox_update_source("slack-1", store.ts(store.now()), health="auth_failed")
    result = await bot_input.deliver_to_owner(_message(no_draft["id"], closed["id"], cannot["id"], ""))
    assert result == "sent to you on Slack"
    assert _buttons(bot.posts[0]) == [] and fake.posts == []
    assert len([b for b in bot.posts[0]["blocks"] if b["type"] == "section"]) == 5  # title + 4 lines


async def _button_rows() -> int:
    from database import db
    from database.sqlite import _get_pool
    async with _get_pool(str(db.db_path)).borrow(readonly=True) as conn:
        (n,) = await (await conn.execute("SELECT COUNT(*) FROM inbox_send_buttons")).fetchone()
    return n


class _HangingBot(FakeBot):
    def __init__(self, *, hang_open: bool = False, hang_post: bool = False) -> None:
        super().__init__()
        self.hang_open, self.hang_post = hang_open, hang_post

    async def open_dm(self, user_id):
        if self.hang_open:
            import asyncio
            await asyncio.sleep(2)
        return await super().open_dm(user_id)

    async def post_blocks(self, channel, blocks, text):
        if self.hang_post:
            import asyncio
            await asyncio.sleep(2)
        return await super().post_blocks(channel, blocks, text)


async def test_nothing_posted_through_the_bot_falls_back_link_only(monkeypatch):
    """Review: a bot post Slack refuses, a step that fails before it, or a DM that does not
    open in time leaves the wake's message link-only in the self-DM, no button left."""
    from database import db
    monkeypatch.setattr(slack_button, "OPEN_TIMEOUT_S", 0.05)
    monkeypatch.setattr(slack_button, "POST_TIMEOUT_S", 0.05)

    async def broken_insert(row):
        raise RuntimeError("disk")

    cases = [("refused", FakeBot(post_ts=None), None), ("hang_open", _HangingBot(hang_open=True), None),
             ("insert_fails", FakeBot(), broken_insert)]
    for name, bot, insert in cases:
        fake = await _setup(monkeypatch, bot=bot)
        item = await ib.add_item("e1")
        await _draft(item["id"])
        with monkeypatch.context() as m:
            if insert is not None:
                m.setattr(db, "inbox_insert_button", insert)
            assert await bot_input.deliver_to_owner(_message(item["id"])) == "sent to you on Slack", name
        assert len(fake.posts) == 1 and await _button_rows() == 0, name
    # a post Slack does not answer may have gone out: reported, not posted again
    fake = await _setup(monkeypatch, bot=_HangingBot(hang_post=True))
    item = await ib.add_item("e1")
    await _draft(item["id"])
    result = await bot_input.deliver_to_owner(_message(item["id"]))
    assert result.startswith("not sent: the Slack bot did not answer") and fake.posts == []


async def test_payload_text_is_redacted(monkeypatch):
    """Review: every text the path sends to Slack goes through the outbound redactor, the
    blocks it builds and the blocks a click's payload hands back."""
    key = "AKIA" + "QWERTYUIOPASDFGH"     # built here, so no key-shaped literal sits in the repo
    bot = FakeBot()
    await _setup(monkeypatch, bot=bot)
    item = await ib.add_item("e1")
    await _draft(item["id"])
    message = dm.OwnerDM(recipient=ib.OWNER, text="Inbox", title=f"Inbox {key}", bot=ib.BOT,
                         lines=(dm.DMLine(text=f"• Priya {key}", link="swarmai://bots/inbox",
                                          reply_item=item["id"]),))
    assert (await bot_input.deliver_to_owner(message)).startswith("sent to you on Slack (1")
    (button,) = _buttons(bot.posts[0])
    slack_button._LAST_BLOCKS.clear()       # after a restart: the payload's blocks are used
    echoed = bot.posts[0]["blocks"] + [_section_with(f"stray {key}")]
    assert await slack_button.handle_click(bot, _click(button["value"], blocks=echoed)) == "sent"
    assert key not in bot.payloads() and "[REDACTED]" in bot.payloads()


def _section_with(text: str) -> dict:
    return {"type": "section", "text": {"type": "mrkdwn", "text": text}}


async def test_settled_line_is_never_put_back_to_checking(monkeypatch):
    """Review: a second click while the first is still being handled never overwrites the
    line the first click already settled."""
    from database import db
    bot = FakeBot()
    fake, item, _d, _r, button = await _delivered(monkeypatch, bot)
    button_id = button["value"].split(".", 1)[0]
    assert await slack_button.handle_click(bot, _click(button["value"])) == "sent"
    # the row read as still being handled (a click that never reached its outcome)
    from database.sqlite import _get_pool
    async with _get_pool(str(db.db_path)).borrow(readonly=False) as conn:
        await conn.execute("UPDATE inbox_send_buttons SET outcome = 'checking' WHERE id = ?",
                           (button_id,))
        await conn.commit()
    assert await slack_button.handle_click(bot, _click(button["value"])) == "used"
    assert len(bot.updates) == 1, "the settled line is left as it is"
    assert len(fake.sent) == 1


async def test_lock_table_is_bounded(monkeypatch):
    import asyncio
    monkeypatch.setattr(slack_button, "_LOCKS", {})
    monkeypatch.setattr(slack_button, "_LAST_BLOCKS", type(slack_button._LAST_BLOCKS)())
    # a lock just released while a click waits on it: it reads unlocked, and must stay
    busy = slack_button._lock_for(("D1", "busy"))
    await busy.acquire()
    waiter = asyncio.ensure_future(busy.acquire())
    await asyncio.sleep(0)
    busy.release()
    assert not busy.locked()
    for n in range(5 * slack_button._KEEP_MESSAGES):
        slack_button._lock_for(("D1", str(n)))
    assert len(slack_button._LOCKS) <= 2 * slack_button._KEEP_MESSAGES
    assert slack_button._LOCKS.get(("D1", "busy")) is busy, "a lock with a waiter is kept"
    await waiter
    busy.release()
    # the same when the message leaves the remembered blocks (_remember's eviction)
    held = slack_button._lock_for(("D1", "held"))
    slack_button._remember(("D1", "held"), [])
    await held.acquire()
    waiter = asyncio.ensure_future(held.acquire())
    await asyncio.sleep(0)
    held.release()
    for n in range(slack_button._KEEP_MESSAGES + 1):
        slack_button._remember(("D2", str(n)), [])
    assert ("D1", "held") not in slack_button._LAST_BLOCKS
    assert slack_button._LOCKS.get(("D1", "held")) is held, "evicted, but a waiter keeps its lock"
    await waiter
    held.release()


async def test_slack_button_send_counts_as_click(monkeypatch):
    from database import db
    bot = FakeBot()
    _fake, item, _d, _r, button = await _delivered(monkeypatch, bot)
    assert await slack_button.handle_click(bot, _click(button["value"])) == "sent"
    clicks = await db.inbox_sends(("sent",), origin="click")
    assert [r["item_id"] for r in clicks] == [item["id"]]
    assert await db.inbox_sends(("sent",), origin="auto") == []
    out = await store.send_out(clicks[0])
    assert out["origin"] == "click" and out["producer"] is None
    # the person's origins, named: the click filter lists exactly send.py's set
    from core.inbox import send
    assert {o.value for o in send._PERSON_ORIGINS} == {"click", "slack_button"}
    src = (REPO / "backend" / "database" / "sqlite.py").read_text(encoding="utf-8")
    assert "origin IN ('click', 'slack_button')" in src


async def test_send_item_refuses_an_origin_that_is_not_the_persons():
    from core.inbox import send
    with pytest.raises(ValueError):
        await send.send_item("i", "t", "s", origin="auto")


def test_adapter_routes_inbox_send_action(monkeypatch):
    from channels.adapters.slack import SlackChannelAdapter
    from channels.slack_approval import ACTION_ALLOW, ACTION_DENY
    handlers = {}

    class _FakeBolt:
        def event(self, name):
            return lambda fn: fn

        def action(self, name):
            return lambda fn: handlers.setdefault(name, fn)

    adapter = SlackChannelAdapter.__new__(SlackChannelAdapter)
    adapter._register_handlers(_FakeBolt())
    assert handlers[slack_button.ACTION_SEND] == adapter._handle_inbox_send
    assert handlers[ACTION_ALLOW] == handlers[ACTION_DENY] == adapter._handle_block_action

    scheduled, acked = [], []

    class _Loop:
        def is_closed(self):
            return False

        def call_soon_threadsafe(self, fn, *args):
            scheduled.append((fn, args))

    adapter._stopped, adapter._loop, adapter.channel_id = False, _Loop(), "ch"
    approvals = []
    adapter._on_approval = lambda *a: approvals.append(a)
    body = _click("b.s")
    adapter._handle_inbox_send(body, ack=lambda: acked.append(1))
    assert acked == [1] and scheduled == [(slack_button.dispatch_click, (adapter, body))]
    assert approvals == [], "never the approval callback"

    class _Client:
        def __init__(self, connected):
            self.connected = connected

        def is_connected(self):
            if self.connected is None:
                raise RuntimeError("unreadable")
            return self.connected

    class _Handler:
        def __init__(self, connected):
            self.client = _Client(connected)

    adapter._slack_client, adapter._connection_mode = object(), "socket"
    for connected, ready in ((True, True), (False, False), (None, False)):
        adapter._handler = _Handler(connected)
        assert adapter.interactive_ready() is ready
    adapter._handler, adapter._connection_mode = _Handler(True), "polling"
    assert adapter.interactive_ready() is False, "polling receives no clicks"


def test_gateway_finds_a_ready_slack_adapter(monkeypatch):
    from channels.gateway import channel_gateway
    ready, not_ready = FakeBot(), FakeBot(ready=False)
    monkeypatch.setattr(channel_gateway, "_adapters", {"b": ready, "a": not_ready})
    assert channel_gateway.interactive_slack_adapter() is ready
    monkeypatch.setattr(channel_gateway, "_adapters", {"a": not_ready})
    assert channel_gateway.interactive_slack_adapter() is None


async def test_v28_adds_the_button_table(tmp_path):
    import sqlite3
    from database.sqlite import CURRENT_SCHEMA_VERSION, SQLiteDatabase, close_all_pools
    path = tmp_path / "data.db"
    await SQLiteDatabase(db_path=str(path)).initialize()
    await close_all_pools()
    conn = sqlite3.connect(path)
    conn.execute("DROP TABLE inbox_send_buttons")
    conn.execute("PRAGMA user_version = 26")
    conn.commit()
    conn.close()
    await SQLiteDatabase(db_path=str(path)).initialize()
    await close_all_pools()
    conn = sqlite3.connect(path)
    try:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
        assert "inbox_send_buttons" in names
        assert conn.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION >= 28
    finally:
        conn.close()


def test_design_doc_records_button_path_and_scheme():
    doc = (REPO / "docs" / "design" / "2026-11-27-bots.md").read_text(encoding="utf-8")
    section = doc.split("## 18.", 1)[1]
    assert "slack_button" in section and "origin=slack_button" in section.replace("`", "")
    assert "swarmai://" in section and "tauri-plugin-deep-link" in section
    item8 = section.split("8. **", 1)[1].split("9. **", 1)[0]
    assert "显示过" in item8 and "draft/shown" in item8
    note = doc.split("## 22.", 1)[1]
    assert "not_seen" in note and "v30" in note and "draft_mismatch" in note


# ── a button only for a draft the person has seen in the app (§18 item 8, §22) ──

async def test_unseen_draft_gets_no_button(monkeypatch):
    bot = FakeBot()
    fake = await _setup(monkeypatch, bot=bot)
    item = await ib.add_item("e1")
    await _draft(item["id"], shown=False)
    assert await bot_input.deliver_to_owner(_message(item["id"])) == "sent to you on Slack"
    assert _buttons(bot.posts[0]) == [] and await _button_rows() == 0
    assert fake.posts == []      # still through the bot, link-only line


async def test_draft_shown_through_the_route_gets_a_button(monkeypatch):
    from core.inbox import caller
    bot = FakeBot()
    await _setup(monkeypatch, bot=bot)
    item = await ib.add_item("e1")
    draft_id = await _draft(item["id"], shown=False)
    monkeypatch.setattr(caller, "check_caller", lambda client, server: 4242)
    async with fx.client() as http:
        r = await http.post(f"/api/inbox/items/{item['id']}/draft/shown", headers=fx.UA,
                            json={"draft_id": draft_id, "text_sha": slack_button.text_sha(DRAFT)})
    assert r.status_code == 200, r.text
    assert await bot_input.deliver_to_owner(_message(item["id"])) == \
        "sent to you on Slack (1 with a Send button)"
    (button,) = _buttons(bot.posts[0])
    assert DRAFT not in bot.payloads()


async def test_redrafted_item_needs_the_new_draft_shown(monkeypatch):
    from database import db
    bot = FakeBot()
    await _setup(monkeypatch, bot=bot)
    item = await ib.add_item("e1")
    await _draft(item["id"])                                   # shown
    new = await _draft(item["id"], DRAFT + " (v2)", at=store.now() + timedelta(seconds=5),
                       shown=False)
    await bot_input.deliver_to_owner(_message(item["id"]))
    assert _buttons(bot.posts[-1]) == [], "the earlier draft's shown record does not carry over"
    assert await db.inbox_mark_draft_shown(new, item["id"], slack_button.text_sha(DRAFT + " (v2)"),
                                           store.ts(store.now()))
    await bot_input.deliver_to_owner(_message(item["id"]))
    assert len(_buttons(bot.posts[-1])) == 1


async def test_shown_with_other_text_gets_no_button(monkeypatch):
    bot = FakeBot()
    await _setup(monkeypatch, bot=bot)
    item = await ib.add_item("e1")
    draft_id = await _draft(item["id"])
    await _set_shown(draft_id, store.ts(store.now()), slack_button.text_sha("an older text"))
    await bot_input.deliver_to_owner(_message(item["id"]))
    assert _buttons(bot.posts[-1]) == []


@pytest.mark.parametrize("shown_at, shown_sha", [
    (None, ""),                                          # a button issued before it was required
    ("2026-11-29T10:00:00+00:00", "0" * 64),             # shown, then its text changed
])
async def test_click_on_unseen_draft_sends_nothing(monkeypatch, shown_at, shown_sha):
    from database import db
    bot = FakeBot()
    fake, item, draft_id, _r, button = await _delivered(monkeypatch, bot)
    await _set_shown(draft_id, shown_at, shown_sha)
    assert await slack_button.handle_click(bot, _click(button["value"])) == "not_seen"
    assert fake.sent == [] and await _sends(item["id"]) == []
    button_id = button["value"].split(".", 1)[0]
    assert (await db.inbox_get_button(button_id))["outcome"] == "not_seen"
    line = _line_status(bot.updates[-1], button_id)
    assert "not seen this reply in SwarmAI" in line and "Open it in SwarmAI first" in line
    # used up: a second click shows the same outcome and still sends nothing
    assert await slack_button.handle_click(bot, _click(button["value"])) == "used"
    assert fake.sent == []
