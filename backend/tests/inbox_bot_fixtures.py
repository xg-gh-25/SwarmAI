"""Shared fakes for the Inbox Bot tests (B3, design 2026-11-27-bots §8): a Slack source
the person signed into (in memory), a workspace with Brains and the Inbox Bot made from its
product template, Inbox items written as a pull would, and the Inbox input installed the
way ``main`` installs it. Model calls are fakes (``bots_fixtures`` for the reader and
research, ``fake_drafter`` for the drafter); no Slack, mail or Bedrock is reached."""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from core.messages import to_person
from core.messages import store
from core.messages.models import (
    Identity,
    ItemState,
    Lane,
    Message,
    PullResult,
    ReplyTarget,
    SendReceipt,
    SourceCategory,
    Thread,
    ThreadRef,
)
from core.messages.sources import base

OWNER = "U0OWNER01"
ME = Identity(ids=frozenset({OWNER, "owner"}), display="Owner")
PRIYA = "U0PRIYA02"
BOT = "inbox"
GOAL = "Nobody who needs my reply is missed."


def dm_ref(channel: str = "D0PRIYA01") -> ThreadRef:
    return ThreadRef("slack", {"channel": channel})


def message(external_id: str, *, author: str = PRIYA, name: str = "Priya",
            text: str = "Can you review the Alpha launch plan by Friday?",
            channel: str = "D0PRIYA01", at: Optional[datetime] = None, direct: bool = True) -> Message:
    return Message(external_id=external_id, thread=dm_ref(channel), author_id=author,
                   author_name=name, received_at=at or store.now() - timedelta(minutes=3),
                   text=text, title="", is_direct=direct)


@dataclass
class FakeSlack:
    """The person's Slack source: ``whoami`` is them, ``thread`` answers the stored
    thread, ``post_to_self`` records what was posted (or raises ``post_error``)."""
    kind = "slack"
    category = SourceCategory.CONVERSATION
    READ_TOOLS = frozenset({"read"})

    me: Identity = ME
    thread_messages: list = field(default_factory=list)
    posts: list = field(default_factory=list)
    replies: list = field(default_factory=list)
    post_error: Optional[BaseException] = None

    async def whoami(self) -> Identity:
        return self.me

    async def pull(self, cursor):
        return PullResult(messages=(), cursor=cursor)

    async def thread(self, ref: ThreadRef) -> Thread:
        return Thread(ref=ref, messages=tuple(self.thread_messages),
                      target=ReplyTarget(label="Priya", recipients=(ref.data.get("channel", ""),)))

    async def can_send(self) -> bool:
        return True

    async def reply(self, ref: ThreadRef, text: str) -> SendReceipt:
        self.replies.append((ref, text))
        raise AssertionError("a Bot never replies to a thread")

    async def find_sent(self, ref, after, text):
        return None

    async def post_to_self(self, text: str) -> SendReceipt:
        if self.post_error is not None:
            raise self.post_error
        self.posts.append(text)
        return SendReceipt(external_msg_id=f"{OWNER}:{len(self.posts)}")

    async def close(self) -> None:
        return None


def install_slack(monkeypatch, fake: FakeSlack) -> FakeSlack:
    """The fake as the ``slack`` source factory for this test only (the real Slack
    connector's factory comes back after it)."""
    monkeypatch.setattr(store, "_modules", [])
    monkeypatch.setitem(base._REGISTRY, "slack", lambda cfg: fake)
    return fake


async def add_slack_source(source_id: str = "slack-1", *, me: Optional[Identity] = ME,
                           created: Optional[str] = None) -> dict:
    from database import db
    stamp = created or store.ts(store.now() - timedelta(days=10))
    await db.inbox_put_source({
        "id": source_id, "kind": "slack", "backend": "mcp:slack-mcp", "category": "conversation",
        "config": "{}", "enabled": 1, "interval_s": 150, "cursor": None,
        "me": store.identity_to_json(me) if me else None, "can_send": 1, "health": "ok", "fix": "",
        "last_pull_at": None, "last_attempt_at": None, "last_error": "", "created_at": stamp,
        "updated_at": stamp})
    return await db.inbox_get_source(source_id)


async def add_item(external_id: str, *, source_id: str = "slack-1", lane: str = "reply",
                   state: str = "open", priority: int = 3, reason: str = "", due: str = "",
                   needs_action: bool = False, channel: str = "D0PRIYA01", author: str = PRIYA,
                   name: str = "Priya", text: str = "Can you review the Alpha launch plan?",
                   hours_ago: float = 0.1, answered: bool = False, title: str = "") -> dict:
    """One stored, triaged item, as a pull and triage would leave it."""
    from database import db
    msg = message(external_id, author=author, name=name, text=text, channel=channel,
                  at=store.now() - timedelta(hours=hours_ago))
    if title:
        msg = Message(**{**msg.__dict__, "title": title})
    row = store.message_to_item_row(source_id, msg, Lane(lane), None, state=ItemState(state))
    meta = json.loads(row["meta"])
    meta.update(due=due, needs_action=needs_action)
    row.update(meta=json.dumps(meta), priority=priority, reason=reason,
               triaged_at=store.ts(store.now()))
    if answered:
        row["answered_at"] = store.ts(store.now())
    stored = await db.inbox_insert_items([row])
    return await db.inbox_get_item(stored[external_id][0])


def make_workspace(tmp_path: Path, monkeypatch, brains: tuple[str, ...] = ("Alpha", "Beta"),
                   aliases: Optional[dict[str, list[str]]] = None) -> Path:
    """A workspace with Brains (Projects/<b>), optionally with ``intake.aliases``."""
    ws = tmp_path / "ws"
    for b in brains:
        d = ws / "Projects" / b / "2-understanding"
        d.mkdir(parents=True)
        (d / "PRODUCT.md").write_text(f"# {b}\n\nThe {b} product.\n", encoding="utf-8")
        if aliases and b in aliases:
            doc = {"schema": 2, "identity": {"summary": f"The {b} product"},
                   "intake": {"aliases": aliases[b]},
                   "modes": [{"id": "default", "when": "any change"}], "default_mode": "default"}
            (ws / "Projects" / b / "project-agent.yaml").write_text(json.dumps(doc), encoding="utf-8")
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    return ws


def ready_inbox_bot(ws: Path) -> None:
    """The Inbox Bot from its template, with the person's goal written on the Bot page."""
    from core.bots import store as bot_store
    from bot_plugins.inbox.template import seed_inbox_bot
    assert seed_inbox_bot(ws) == "created"
    bot_store.set_goal(BOT, GOAL)


def install_inbox_input(monkeypatch):
    """What ``bot_plugins.inbox.bot_input.install`` registers, undone after the test."""
    from core.bots import dm, inputs
    from bot_plugins.inbox import bot_input
    monkeypatch.setitem(inputs._ADAPTERS, "inbox", bot_input.InboxAdapter())
    monkeypatch.setattr(dm, "_owner_resolver", to_person.owner_slack_id)
    monkeypatch.setattr(dm, "_delivery", to_person.deliver_to_owner)


DRAFT_TEXT = "Hi Priya, I can review the Alpha launch plan on Thursday; the rollout starts 12 Dec."


def fake_drafter(monkeypatch, text: str = DRAFT_TEXT) -> list[str]:
    """The drafter's one model call (``core.messages.drafts._ask``); returns the prompts."""
    from core.messages import drafts
    prompts: list[str] = []

    def ask(prompt):
        prompts.append(prompt)
        return "LANG: en\n" + text
    monkeypatch.setattr(drafts, "_ask", ask)
    return prompts


def no_unexpected_models(monkeypatch) -> None:
    """Any Bedrock call other than the fakes fails the test."""
    from jobs import bedrock

    def no_call(*a, **k):
        raise AssertionError("an unexpected model call")
    monkeypatch.setattr(bedrock, "_call", no_call)


async def settle() -> None:
    """Wait for every Bot wake the triggers started."""
    from core.bots import triggers
    for _ in range(50):
        pending = [t for t in list(triggers._tasks) if not t.done()]
        if not pending:
            return
        await asyncio.gather(*pending, return_exceptions=True)
    raise AssertionError("Bot wakes did not settle")


def utc(*args) -> datetime:
    return datetime(*args, tzinfo=timezone.utc)
