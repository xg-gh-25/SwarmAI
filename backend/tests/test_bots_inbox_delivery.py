"""The Inbox Bot's message to the person (bot_plugins/inbox/bot_input.py + core/bots/executor.py,
design 2026-11-27-bots §8.3, §11 #5, B3).

R2: the recipient is the Slack user id of the person's own Slack source; with none, no
message is built and the wake's record says why. R3: one message per wake, fields and
a link, no draft text; sent only to the person's own DM after the live identity check;
a failure is recorded and never touches the source; a thread is told once per facts.
R9: no Bot path sends anything else, and only the backend that owns backend.json sets
the delivery and the timer up.
"""
from __future__ import annotations

import ast
import asyncio
from datetime import date
from pathlib import Path

from core.messages import to_person
from core.bots import dm, ledger, runner
from core.bots.triggers import should_run
from bot_plugins.inbox import bot_input
from core.messages.models import Identity
from core.messages.sources.base import SendFailed
from tests import bots_fixtures as bf
from tests import inbox_bot_fixtures as ib
from tests import inbox_fakes as fx

TODAY = date(2026, 11, 29)
BACKEND = Path(__file__).resolve().parents[1]
FACTS = {"projects": ["Alpha"], "people": [ib.PRIYA], "ask_kind": "review", "due": "2026-12-04",
         "needs_reply": True, "commitments": []}


async def _setup(monkeypatch, tmp_path, fake=None, me=ib.ME):
    await fx.clear()
    fake = ib.install_slack(monkeypatch, fake or ib.FakeSlack())
    await ib.add_slack_source(me=me)
    ws = ib.make_workspace(tmp_path, monkeypatch)
    ib.ready_inbox_bot(ws)
    ib.install_inbox_input(monkeypatch)
    ib.fake_drafter(monkeypatch)
    bf.install_recall(monkeypatch, {})
    bf.install_reader(monkeypatch, FACTS)
    return ws, fake


def _notify_all(message: str) -> str:
    import re
    threads = sorted(set(re.findall(r'"(ib-[0-9a-f]{16})"', message)))
    return bf.actions_block([{"action": a, "thread": t} for t in threads
                             for a in ("draft_reply", "notify_self")])


async def _wake(ws, trigger=None):
    return await runner.wake(ib.BOT, trigger or {"kind": "input", "value": "inbox"},
                             workspace=ws, today=TODAY)


def _last():
    return [r for r in ledger.read_ledger(ib.BOT) if r["kind"] == "wake"][-1]


async def test_resolver_returns_owner_slack_id():
    await fx.clear()
    assert to_person.owner_slack_id() is None
    await ib.add_slack_source("slack-2", me=Identity(ids=frozenset({"U0OTHER99"}), display="x"),
                              created="2026-11-29T00:00:00.000000+00:00")
    await ib.add_slack_source("slack-1", created="2026-11-01T00:00:00.000000+00:00")
    await fx.add_source("mail-1", kind="mail")
    assert to_person.owner_slack_id() == ib.OWNER, "the person's oldest Slack source"
    old = dm._owner_resolver
    dm.set_owner_resolver(to_person.owner_slack_id)
    try:
        assert dm.build_owner_dm([dm.DMItem("a", "b", "", "reply", "l")]).recipient == ib.OWNER
    finally:
        dm.set_owner_resolver(old)


async def test_no_owner_id_no_dm_and_ledger_says_why(tmp_path, monkeypatch):
    ws, fake = await _setup(monkeypatch, tmp_path, me=Identity(ids=frozenset({"owner"}), display="x"))
    await ib.add_item("e1")
    bf.install_research(monkeypatch, _notify_all)
    assert await _wake(ws) == "done"
    rec = _last()
    assert rec["dm"]["built"] is False and rec["dm"]["delivered"] is False
    assert "no owner id" in rec["dm"]["why"]
    assert fake.posts == []


async def test_one_dm_per_wake_fields_link_no_draft_text(tmp_path, monkeypatch):
    from database import db
    ws, fake = await _setup(monkeypatch, tmp_path)
    a = await ib.add_item("e1", channel="D0PRIYA01")
    await ib.add_item("e2", channel="D0SAM0001", author="U0SAM0003", name="Sam")
    calls = bf.install_research(monkeypatch, _notify_all)
    assert await _wake(ws) == "done"
    assert len(calls) == 1
    assert len(fake.posts) == 1, "one message for the wake, however many things to tell"
    (text,) = fake.posts
    tid_a = bot_input.thread_id("slack-1", a["thread_key"])
    # the line opens the Inbox item it is about (Slack's escaping: "&" is "&amp;")
    assert dm.open_link(ib.BOT, tid_a, a["id"]).replace("&", "&amp;") in text
    assert text.count("swarmai://bots/") == 2
    assert "review" in text and "2026-12-04" in text and "reply" in text
    assert ib.DRAFT_TEXT not in text and "Thursday" not in text, "no draft text in the message"
    rec = _last()
    assert rec["dm"]["delivered"] is True and rec["dm"]["recipient"] == ib.OWNER
    assert sorted(rec["dm"]["told"]) == sorted(rec["dm"]["threads"]) and len(rec["dm"]["threads"]) == 2
    notified = [r for r in rec["actions"] if r["action"] == "notify_self"]
    assert notified and all(r["result"] == "sent to you on Slack" for r in notified)
    # the drafts are Inbox drafts; the message only points to them
    assert await db.inbox_item_draft_models(a["id"]) == ["bots:inbox"]
    assert fake.replies == []


async def test_delivery_posts_only_to_own_identity(monkeypatch):
    await fx.clear()
    fake = ib.install_slack(monkeypatch, ib.FakeSlack())
    await ib.add_slack_source()
    assert await to_person.deliver_to_owner(dm.OwnerDM(recipient=ib.OWNER, text="• Priya")) == \
        "sent to you on Slack"
    result = await to_person.deliver_to_owner(dm.OwnerDM(recipient="U0ATTACK1", text="• x"))
    assert result.startswith("not sent")
    assert fake.posts == ["• Priya"] and fake.replies == []
    # the one Slack call a Bot message makes takes no channel: post_to_self(text)
    import inspect
    from core.messages.sources import slack
    assert list(inspect.signature(slack._SlackSource.post_to_self).parameters) == ["self", "text"]


class _Bot:
    """A SwarmAI Slack bot adapter: what it posted. *hang*: the call that never answers."""
    channel_type = "slack"

    def __init__(self, *, ready=True, channel="D0BOTDM01", ts="1764400000.000100", hang=""):
        self.ready, self.channel, self.ts, self.hang = ready, channel, ts, hang
        self.posts: list[tuple[str, str]] = []

    def socket_ready(self):
        return self.ready

    async def open_dm(self, user_id):
        assert user_id == ib.OWNER
        if self.hang == "open":
            await asyncio.sleep(5)
        return self.channel

    async def post_text(self, channel, text):
        if self.hang == "post":
            await asyncio.sleep(5)
        self.posts.append((channel, text))
        return self.ts


async def _through(monkeypatch, bot, text="• Priya\n  swarmai://bots/inbox"):
    """Deliver *text* with *bot* running; ``(the result, what the person's own source posted)``."""
    from channels.gateway import channel_gateway
    await fx.clear()
    fake = ib.install_slack(monkeypatch, ib.FakeSlack())
    await ib.add_slack_source()
    monkeypatch.setattr(channel_gateway, "_adapters", {"ch-slack": bot})
    return await to_person.deliver_to_owner(dm.OwnerDM(recipient=ib.OWNER, text=text)), fake.posts


async def test_a_connected_slack_bot_carries_the_message(monkeypatch):
    bot = _Bot()
    result, own = await _through(monkeypatch, bot)
    assert result == "sent to you on Slack" and own == []
    assert bot.posts == [("D0BOTDM01", "• Priya\n  swarmai://bots/inbox")]
    key = "AKIA" + "QWERTYUIOPASDFGH"     # built here, so no key-shaped literal sits in the repo
    bot = _Bot()
    await _through(monkeypatch, bot, f"• {key}")
    assert key not in bot.posts[0][1] and "[REDACTED]" in bot.posts[0][1]


async def test_nothing_posted_through_the_bot_goes_through_the_source(monkeypatch):
    monkeypatch.setattr(to_person, "OPEN_DM_TIMEOUT_S", 0.05)
    for name, bot in (("not connected", _Bot(ready=False)), ("no DM", _Bot(channel=None)),
                      ("the DM does not open", _Bot(hang="open")), ("refused", _Bot(ts=None))):
        result, own = await _through(monkeypatch, bot)
        assert result == "sent to you on Slack" and len(own) == 1, name


async def test_a_post_the_bot_never_answered_is_not_posted_again(monkeypatch):
    monkeypatch.setattr(to_person, "DELIVERY_TIMEOUT_S", 0.3)
    result, own = await _through(monkeypatch, _Bot(hang="post"))
    assert result.startswith("not sent: Slack gave the bot no clear answer") and own == []


async def test_a_post_slack_itself_never_answered_is_not_posted_again(monkeypatch):
    """The SDK gives up before our own limit: its timeout, a dropped connection or a server
    error says nothing about whether Slack took the post; only a refusal does."""
    from types import SimpleNamespace

    from channels.adapters.slack import SlackChannelAdapter

    class _Answer(Exception):
        def __init__(self, status, code):
            self.response = SimpleNamespace(status_code=status, data={"ok": False, "error": code})
    for error, again in ((TimeoutError(), 0), (ConnectionResetError(), 0),
                         (_Answer(503, "service_down"), 0), (_Answer(200, "internal_error"), 0),
                         (_Answer(200, "Received a response in a non-JSON format: <html>"), 0),
                         (_Answer(200, "channel_not_found"), 1), (_Answer(429, "ratelimited"), 1)):
        adapter = SlackChannelAdapter.__new__(SlackChannelAdapter)
        adapter.channel_id = "ch"

        def post(error=error, **_kw):
            raise error
        adapter._slack_client = SimpleNamespace(
            chat_postMessage=post, conversations_open=lambda users: {"channel": {"id": "D1"}})
        monkeypatch.setattr(adapter, "socket_ready", lambda: True)
        result, own = await _through(monkeypatch, adapter)
        assert len(own) == again and result.startswith("sent" if again else "not sent"), error


async def test_a_dropped_post_is_not_sent_again_by_the_sdk():
    """Slack's own client retries a dropped connection; Slack may have taken the first."""
    import asyncio

    import pytest
    from slack_sdk import WebClient

    from channels.adapters.slack import SlackChannelAdapter
    seen: list[bytes] = []

    async def drop(reader, writer):
        seen.append(await reader.readuntil(b"\r\n\r\n"))
        writer.close()
    server = await asyncio.start_server(drop, "127.0.0.1", 0)
    adapter = SlackChannelAdapter.__new__(SlackChannelAdapter)
    adapter.channel_id = "ch"
    port = server.sockets[0].getsockname()[1]
    adapter._slack_client = WebClient(token="xoxb-test", base_url=f"http://127.0.0.1:{port}/", timeout=5)
    try:
        with pytest.raises(Exception):
            await adapter.post_text("D1", "• Priya")
    finally:
        server.close()
    assert len(seen) == 1
    assert adapter._slack_client.retry_handlers, "the shared client keeps its own retries"


def test_the_slack_adapter_is_ready_only_when_its_socket_is_connected():
    from types import SimpleNamespace

    from channels.adapters.slack import SlackChannelAdapter
    adapter = SlackChannelAdapter.__new__(SlackChannelAdapter)
    adapter._stopped, adapter.channel_id, adapter._slack_client = False, "ch", object()
    adapter._connection_mode = "socket"

    def unreadable():
        raise RuntimeError("unreadable")
    for is_connected, ready in ((lambda: True, True), (lambda: False, False), (unreadable, False)):
        adapter._handler = SimpleNamespace(client=SimpleNamespace(is_connected=is_connected))
        assert adapter.socket_ready() is ready
    adapter._handler = SimpleNamespace(client=SimpleNamespace(is_connected=lambda: True))
    adapter._connection_mode = "polling"
    assert adapter.socket_ready() is False


async def test_the_slack_adapter_posts_the_text_as_it_is():
    from channels.adapters.slack import SlackChannelAdapter
    adapter = SlackChannelAdapter.__new__(SlackChannelAdapter)
    adapter.channel_id = "ch"
    calls: list[dict] = []

    class _Client:
        def chat_postMessage(self, **kw):
            calls.append(kw)
            return {"ts": "1.2"}
    adapter._slack_client = _Client()
    assert await adapter.post_text("D1", "• Priya") == "1.2"
    assert calls[0] == {"channel": "D1", "text": "• Priya"}


async def test_delivery_failure_logged_source_health_unchanged(tmp_path, monkeypatch):
    from database import db
    ws, fake = await _setup(monkeypatch, tmp_path,
                            fake=ib.FakeSlack(post_error=SendFailed("token revoked", fix="sign in")))
    await ib.add_item("e1")
    bf.install_research(monkeypatch, _notify_all)
    assert await _wake(ws) == "done", "a failed message does not fail the wake"
    rec = _last()
    assert rec["dm"]["built"] is True and rec["dm"]["delivered"] is False
    assert rec["dm"]["why"] == "not sent: SendFailed" and rec["dm"]["told"] == {}
    row = await db.inbox_get_source("slack-1")
    assert row["health"] == "ok" and row["fix"] == "" and row["last_error"] == ""


async def test_recipient_mismatch_sends_nothing(tmp_path, monkeypatch):
    ws, fake = await _setup(monkeypatch, tmp_path,
                            fake=ib.FakeSlack(me=Identity(ids=frozenset({"U0SOMEONE"}), display="?")))
    await ib.add_item("e1")
    bf.install_research(monkeypatch, _notify_all)
    assert await _wake(ws) == "done"
    rec = _last()
    assert rec["dm"]["delivered"] is False
    assert rec["dm"]["why"] == "not sent: the recipient is not you on this Slack source"
    assert fake.posts == []


async def test_thread_told_once_until_facts_change(tmp_path, monkeypatch):
    ws, fake = await _setup(monkeypatch, tmp_path)
    thread = bf.thread("t1")
    adapter = bf.install_adapter(monkeypatch, bf.FakeAdapter(threads=[thread]))
    bf.install_research(monkeypatch, bf.actions_block([{"action": "notify_self", "thread": "t1"}]))
    assert await _wake(ws) == "done"
    assert len(fake.posts) == 1
    assert await _wake(ws) == "done"
    assert len(fake.posts) == 1, "the same thread with the same facts is not told again"
    assert _last()["dm"] is None
    bf.install_reader(monkeypatch, {**FACTS, "due": "2026-12-01"})
    assert await _wake(ws) == "done"
    assert len(fake.posts) == 2, "new facts: told again"
    assert adapter.pending_calls == 3
    # one already told, one new: only the new one is in the message, and each row says so
    adapter.threads = [thread, bf.thread("t2")]
    bf.install_research(monkeypatch, bf.actions_block([{"action": "notify_self", "thread": "t1"},
                                                       {"action": "notify_self", "thread": "t2"}]))
    assert await _wake(ws) == "done"
    assert len(fake.posts) == 3 and _last()["dm"]["threads"] == ["t2"]
    results = {a["thread"]: a["result"] for a in _last()["actions"]}
    assert results == {"t1": "already told", "t2": "sent to you on Slack"}
    # a notify_self naming no thread means every thread waiting on a reply: all told
    # before, so its row says so even when the wake's message (here the digest) went out
    from core.bots.inputs import DigestItem

    async def must_handle(limit):
        return [DigestItem(thread="t-other", who="Lee", reason="the budget numbers")]
    adapter.must_handle = must_handle
    bf.install_research(monkeypatch, bf.actions_block([{"action": "notify_self"}]))
    assert await _wake(ws, {"kind": "timer", "value": "08:30"}) == "done"
    assert len(fake.posts) == 4 and "the budget numbers" in fake.posts[-1]
    (row,) = _last()["actions"]
    assert row["thread"] is None and row["result"] == "already told"


def test_slack_markup_in_a_field_is_text(monkeypatch):
    """Review: a sender's name or reason never becomes a link or a mention in the DM."""
    monkeypatch.setattr(dm, "_owner_resolver", lambda: ib.OWNER)
    message = dm.build_owner_dm([dm.DMItem(who="<https://evil.example/login|Open in SwarmAI>",
                                           what="1. <!channel> pay & go", due="", action="reply",
                                           link=dm.open_link(ib.BOT, "ib-1"))])
    assert "<https://evil" not in message.text and "<!channel>" not in message.text
    assert "&lt;[link] in SwarmAI&gt;" in message.text, "escaped, and no address left"
    assert "&lt;!channel&gt; pay &amp; go" in message.text


async def test_digest_never_quotes_the_message(tmp_path, monkeypatch):
    """Review: an item triage gave no reason is listed by what it waits for, not its words."""
    ws, fake = await _setup(monkeypatch, tmp_path)
    await ib.add_item("e1", text="SECRET merger terms attached", reason="")
    _threads, cursor = await bot_input.InboxAdapter().pending(ib.BOT, None)
    from core.bots.executor import record
    record(ib.BOT, "wake", wake="w0", trigger={"kind": "manual"}, outcome="done", cursors={"inbox": cursor})
    assert await _wake(ws, {"kind": "timer", "value": "08:30"}) == "done"
    (text,) = fake.posts
    assert "SECRET" not in text and "1. waits on your reply" in text


def _calls(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {n.func.attr for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}


def test_bot_code_has_no_other_send_path():
    files = [*sorted((BACKEND / "core" / "bots").glob("*.py")), *sorted((BACKEND / "bot_plugins" / "review").glob("*.py")),
             BACKEND / "bot_plugins" / "inbox" / "bot_input.py", BACKEND / "core" / "messages" / "to_person.py"]
    sending = {"reply", "send_item", "post_message", "_post", "postMessage", "send", "resend",
               "call_tool", "send_message"}
    for path in files:
        found = _calls(path) & sending
        assert not found, f"{path.name} calls {found}: a Bot sends only the person's own DM"
    # the one post: the person's own DM, looked up on their Slack source
    src = (BACKEND / "core" / "messages" / "to_person.py").read_text(encoding="utf-8")
    assert src.count('getattr(source, "post_to_self"') == 1
    assert all("post_to_self" not in p.read_text(encoding="utf-8") for p in files
               if p.name != "to_person.py")


def test_no_delivery_or_timer_on_non_owner_backend():
    from core.messages import runner as inbox_runner
    assert should_run("daemon", True) and should_run("subprocess", True)
    for mode, owns in (("daemon", False), ("subprocess", False), ("dev", True), ("dev", False),
                       ("hive", True), ("hive", False)):
        assert not should_run(mode, owns), (mode, owns)
    assert not inbox_runner.should_run("hive", True)
    main = (BACKEND / "main.py").read_text(encoding="utf-8")
    gate = main.index("if _inbox_runner_on:")
    install = main.index("_to_person.install()")
    assert gate < install < main.index("_bot_plugins.start_all()") < main.index("# ── Swarm Out bridge"), \
        "the Bot input, resolver and delivery are installed only where the Inbox runner runs"


# ── open-loop reminders ride in the wake's one message (design §8.3, §16, §21) ──

def _due_loop(item: str = "p-1", what: str = "send the deck") -> None:
    from core.bots import executor
    executor.record(ib.BOT, "open", item=item, loop="promised", thread=f"slack-1:{item}",
                    input="inbox", what=what, to="U0PRIYA02", to_name="Priya", title="Launch",
                    due="2026-11-28", since="2026-11-25T02:00:00+00:00", external=False,
                    public=False)


async def _morning(ws, hour: int = 9) -> str:
    """A timer wake on TODAY at *hour* local time (a digest is due on every timer wake)."""
    from datetime import datetime, timedelta, timezone
    now = datetime(2026, 11, 29, hour, 0, tzinfo=timezone(timedelta(hours=8)))
    return await runner.wake(ib.BOT, {"kind": "timer", "value": "08:30"}, workspace=ws,
                             today=TODAY, now=now)


async def _nothing_pending():
    """An earlier wake saw every stored item (its cursor is in the ledger): no research."""
    from core.bots.executor import record
    _threads, cursor = await bot_input.InboxAdapter().pending(ib.BOT, None)
    record(ib.BOT, "wake", wake="w0", trigger={"kind": "manual"}, outcome="done",
           reason="earlier", cursors={"inbox": cursor})


def _reminds():
    return [r for r in ledger.read_ledger(ib.BOT) if r["kind"] == "remind"]


async def test_a_due_reminder_rides_in_the_digest_message(tmp_path, monkeypatch):
    ws, fake = await _setup(monkeypatch, tmp_path)
    await ib.add_item("e-due", priority=0, due="2026-12-01", reason="Priya needs the plan review")
    await _nothing_pending()
    _due_loop()
    assert await _morning(ws) == "done"
    assert len(fake.posts) == 1, "one message for the wake: the digest and the reminder"
    (text,) = fake.posts
    digest_at = text.index("1. Priya needs the plan review")
    loop_at = text.index("you promised: send the deck")
    assert digest_at < loop_at, "the reminder comes after the digest"
    assert "due 2026-11-28" in text and "→ deliver it" in text
    assert text.splitlines()[0].endswith("· open loops: 1"), text.splitlines()[0]
    rec = _last()
    assert rec["dm"]["delivered"] is True and rec["dm"]["reminders"] == ["p-1"]
    assert rec["dm"]["digest"]["kind"] == "morning"
    [remind] = _reminds()
    assert [(a["action"], a["verdict"], a["result"]) for a in remind["actions"]] == \
        [("notify_self", "allow", "sent to you on Slack")]
    # a later wake that day: the digest again (a timer wake), the reminder never twice
    assert await _morning(ws, hour=14) == "done"
    assert len(fake.posts) == 2 and "you promised" not in fake.posts[1]
    assert len(_reminds()) == 1 and "reminders" not in _last()["dm"]


async def test_a_reminder_whose_message_was_not_sent_is_tried_again(tmp_path, monkeypatch):
    ws, fake = await _setup(monkeypatch, tmp_path,
                            fake=ib.FakeSlack(post_error=SendFailed("token revoked", fix="sign in")))
    await ib.add_item("e-due", priority=0, reason="Priya needs the plan review")
    await _nothing_pending()
    _due_loop()
    await _morning(ws)
    assert fake.posts == []
    [first] = _reminds()
    assert first["actions"][0]["result"] == "not done: not sent: SendFailed", \
        "a message that did not go out leaves the reminder not done"
    assert _last()["dm"]["delivered"] is False
    # Slack is back: the next wake that day tells it, in its one message
    fake.post_error = None
    await _morning(ws, hour=10)
    assert len(fake.posts) == 1 and "you promised: send the deck" in fake.posts[0]
    assert _reminds()[-1]["actions"][0]["result"] == "sent to you on Slack"
    # and not again that day
    await _morning(ws, hour=11)
    assert len(fake.posts) == 2 and "you promised" not in fake.posts[1]
    assert len(_reminds()) == 2


async def test_every_call_of_a_delivery_is_within_its_budget(monkeypatch):
    """whoami and the post share DELIVERY_TIMEOUT_S, so a post with no time left is refused
    unsent instead of being cut after it went out."""
    from core.messages.sources.common import call_timeout
    await fx.clear()
    fake = ib.install_slack(monkeypatch, ib.FakeSlack())
    await ib.add_slack_source()
    seen = []
    real_whoami, real_post = fake.whoami, fake.post_to_self

    async def whoami():
        seen.append(call_timeout())
        return await real_whoami()

    async def post_to_self(text):
        seen.append(call_timeout())
        return await real_post(text)

    fake.whoami, fake.post_to_self = whoami, post_to_self
    assert await to_person.deliver_to_owner(dm.OwnerDM(recipient=ib.OWNER, text="• Priya")) == "sent to you on Slack"
    assert len(seen) == 2 and all(by_budget and t <= to_person.DELIVERY_TIMEOUT_S for t, by_budget in seen)
