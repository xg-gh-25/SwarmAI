"""The Inbox's one-week window and the product's own Slack notices (core/messages/store.py
sweep_items / settle_items, core/messages/runner.py ingest and run_cycle, bot_plugins/inbox/bot_input.py).

- An open item of a shown lane older than ``store.ITEM_TTL_DAYS`` is dismissed with meta
  ``expired_at``, its reason kept; a younger one, a snoozed one and a SKIP item stay. Age
  counts from the later of arrival and a snooze's wake (``woken_at``, which
  ``inbox_wake_snoozed`` records because it clears ``snooze_until``).
- An expiry writes no owner feedback and never touches a send; it runs in ``run_cycle``
  and before the list and the counts answer.
- A Bot follow-up may reopen an expired item (and its age restarts), never one the person
  dismissed; a snoozed item the person moves to AWARE restarts its age too.
- The delivery bot's ids are kept on the person's Slack source when a delivery goes through
  it; its messages are stored as SKIP with no triage candidate, whatever the model answers,
  and the open items of it stored before are dismissed at the first sweep.
"""
from __future__ import annotations

import json
from datetime import timedelta
from typing import Optional

import pytest

from core.messages import to_person
from bot_plugins.signals import messages as signals
from core.bots import dm
from core.bots.inputs import BotThread
from bot_plugins.inbox import bot_input
from core.messages import runner, store, triage
from core.messages.models import Lane, TriageResult
from tests import inbox_bot_fixtures as ib
from tests import inbox_fakes as fx

DAY_H = 24.0
BOT_USER = "U0SWARMBOT"     # made-up ids of the product's own Slack bot
BOT_ID = "B0SWARMBOT"


async def _item(item_id: str) -> dict:
    from database import db
    return await db.inbox_get_item(item_id)


def _meta(row: dict) -> dict:
    return json.loads(row["meta"] or "{}")


async def _owner_feedback() -> list[dict]:
    from database import db
    return await db.inbox_owner_feedback_since("0000")


async def _snooze(item_id: str, until) -> None:
    from database import db
    assert await db.inbox_update_item(item_id, store.ts(store.now()), state="snoozed",
                                      snooze_until=store.ts(until))


@pytest.fixture
async def slack(monkeypatch):
    await fx.clear()
    fake = ib.install_slack(monkeypatch, ib.FakeSlack(thread_messages=[ib.message("m0")]))
    await ib.add_slack_source()
    return fake


# ── part 1: the one-week window ─────────────────────────────────────────────

async def test_an_open_item_older_than_a_week_is_dismissed_quietly(slack):
    from database import db
    old = {lane: await ib.add_item(f"old-{lane}", lane=lane, channel=f"D0{lane.upper()}",
                                   hours_ago=(store.ITEM_TTL_DAYS + 1) * DAY_H, reason=f"why {lane}")
           for lane in ("reply", "proposed", "aware", "trend")}
    young = await ib.add_item("young", lane="aware", channel="D0YOUNG", hours_ago=(store.ITEM_TTL_DAYS - 1) * DAY_H)
    skip = await ib.add_item("skip", lane="skip", channel="D0SKIP", hours_ago=30 * DAY_H)
    snoozed = await ib.add_item("snoozed", lane="reply", channel="D0SNOOZE", hours_ago=30 * DAY_H)
    await _snooze(snoozed["id"], store.now() + timedelta(hours=3))
    await db.inbox_insert_send({"id": "snd-1", "item_id": old["reply"]["id"], "source_id": "slack-1",
                                "draft_id": None, "origin": "click", "target": "{}", "target_sha": "x",
                                "text": "hi", "status": "failed", "external_msg_id": None, "url": None,
                                "created_at": store.ts(store.now()), "sent_at": None, "error": "e",
                                "updated_at": store.ts(store.now())})
    sends_before = await db.inbox_sends(("reserved", "sent", "failed", "unknown"))

    swept = await store.sweep_items()

    assert swept["expired"] == 4
    for lane, row in old.items():
        now_row = await _item(row["id"])
        assert now_row["state"] == "dismissed", lane
        assert _meta(now_row).get("expired_at"), lane
        assert now_row["reason"] == f"why {lane}", "the reason is kept"
        assert now_row["lane"] == lane
    assert (await _item(young["id"]))["state"] == "open"
    assert (await _item(skip["id"]))["state"] == "open", "SKIP is not a shown lane"
    assert (await _item(snoozed["id"]))["state"] == "snoozed", "a snoozed item is never swept"
    assert await _owner_feedback() == [], "an expiry is not the person's action"
    assert await db.inbox_sends(("reserved", "sent", "failed", "unknown")) == sends_before


async def test_age_counts_from_the_wake_of_a_snooze(slack):
    from database import db
    item = await ib.add_item("e1", lane="reply", hours_ago=10 * DAY_H)
    await _snooze(item["id"], store.now() - timedelta(minutes=1))   # due again now
    await store.settle_items()
    woken = await _item(item["id"])
    assert woken["state"] == "open" and woken["snooze_until"] is None
    assert _meta(woken)["woken_at"], "the wake time is kept: snooze_until is cleared"
    assert [r["id"] for r in await db.inbox_list_items("reply")] == [item["id"]], \
        "received 10 days ago, woken now: shown"
    # a week after the wake it expires like any other
    await store.sweep_items(store.now() + timedelta(days=store.ITEM_TTL_DAYS, hours=1))
    assert (await _item(item["id"]))["state"] == "dismissed"


async def test_list_and_counts_sweep_before_they_answer(slack):
    old = await ib.add_item("old", lane="aware", channel="D0OLD", hours_ago=9 * DAY_H)
    new = await ib.add_item("new", lane="aware", channel="D0NEW")
    async with fx.client() as http:
        assert (await http.get("/api/inbox/counts")).status_code == 200
        assert (await _item(old["id"]))["state"] == "dismissed", "the counts sweep"
        assert (await store.counts())["aware"] == 1
        await ib.add_item("old2", lane="aware", channel="D0OLD2", hours_ago=9 * DAY_H)
        listed = [r["id"] for r in (await http.get("/api/inbox/items", params={"lane": "aware"})).json()]
    assert listed == [new["id"]]
    assert (await _item(old["id"]))["state"] == "dismissed"


async def test_run_cycle_sweeps_after_the_ignored_sweep(slack, monkeypatch):
    from database import db
    order = []
    real_ignored, real_sweep = runner.feedback.sweep_ignored, store.sweep_items

    async def ignored(*a, **k):
        order.append("ignored")
        return await real_ignored(*a, **k)

    async def sweep(*a, **k):
        order.append("sweep")
        return await real_sweep(*a, **k)
    monkeypatch.setattr(runner.feedback, "sweep_ignored", ignored)
    monkeypatch.setattr(store, "sweep_items", sweep)
    monkeypatch.setattr(signals, "sync_feed_source", _nothing)
    await db.inbox_update_source("slack-1", store.ts(store.now()), enabled=0)
    item = await ib.add_item("e1", lane="reply", hours_ago=8 * DAY_H)
    await runner.run_cycle()
    assert order == ["ignored", "sweep"]
    assert (await _item(item["id"]))["state"] == "dismissed"
    assert [f["action"] for f in await _owner_feedback()] == ["ignored"], \
        "the two-day signal is written; the expiry adds nothing"


async def _nothing() -> int:
    return 0


def _thread(item: dict) -> BotThread:
    return BotThread(id=bot_input.thread_id(item["source_id"], item["thread_key"]), input="inbox",
                     ref={"source_id": item["source_id"], "thread_key": item["thread_key"],
                          "bot": ib.BOT})


async def test_a_follow_up_may_reopen_an_expired_item_never_a_dismissed_one(slack, monkeypatch):
    ib.fake_drafter(monkeypatch)
    expired = await ib.add_item("e1", lane="reply", channel="D0EXP", hours_ago=9 * DAY_H)
    mine = await ib.add_item("e2", lane="reply", channel="D0MINE", state="dismissed", hours_ago=9 * DAY_H)
    await store.sweep_items()
    assert (await _item(expired["id"]))["state"] == "dismissed"

    adapter = bot_input.InboxAdapter()
    assert (await adapter.follow_up_draft(_thread(mine), [], "w-mine")).startswith(
        "not done: you dismissed"), "the person's own dismissal stands"
    result = await adapter.follow_up_draft(_thread(expired), [], "w-exp")
    assert result.startswith("draft prepared"), result
    reopened = await _item(expired["id"])
    assert reopened["state"] == "open"
    meta = _meta(reopened)
    assert "expired_at" not in meta and meta["woken_at"]
    await store.sweep_items()
    assert (await _item(expired["id"]))["state"] == "open", "its age restarts when it is reopened"


async def test_a_snoozed_item_moved_to_aware_restarts_its_age(slack):
    item = await ib.add_item("e1", lane="reply", hours_ago=9 * DAY_H)
    await _snooze(item["id"], store.now() + timedelta(hours=3))
    async with fx.client() as http:
        r = await http.post(f"/api/inbox/items/{item['id']}/action", json={"action": "to_aware"})
        assert r.status_code == 200, r.text
    moved = await _item(item["id"])
    assert (moved["state"], moved["lane"]) == ("open", "aware") and _meta(moved)["woken_at"]
    await store.sweep_items()
    assert (await _item(item["id"]))["state"] == "open"


# ── part 2: the product's own Slack notices ─────────────────────────────────

class _Bot:
    """A SwarmAI Slack bot adapter that is connected and posts."""
    channel_type = "slack"

    def __init__(self, ids=(BOT_USER, BOT_ID)) -> None:
        self.ids = tuple(ids)
        self.posts: list = []

    def own_ids(self) -> tuple:
        return self.ids

    def socket_ready(self) -> bool:
        return True

    async def open_dm(self, user_id: str) -> Optional[str]:
        return "D0BOTDM01"

    async def post_text(self, channel, text):
        self.posts.append(text)
        return "1764400000.000100"


async def test_a_delivery_through_the_bot_keeps_its_ids_on_the_source(slack, monkeypatch):
    from channels.gateway import channel_gateway
    from database import db
    bot = _Bot()
    monkeypatch.setattr(channel_gateway, "_adapters", {"ch-slack": bot})
    await db.inbox_update_source("slack-1", store.ts(store.now()),
                                 config=json.dumps({"quiet_senders": ["u0quiet"]}))
    monkeypatch.setattr(dm, "_owner_resolver", to_person.owner_slack_id)
    message = dm.build_owner_dm([dm.DMItem(who="Priya", what="waits", due="", action="reply",
                                           link=dm.open_link(ib.BOT, "ib-1"))],
                                title="Inbox")
    result = await to_person.deliver_to_owner(message)
    assert result.startswith("sent to you on Slack") and bot.posts
    row = await db.inbox_get_source("slack-1")
    assert store.delivery_bot_ids(row) == {BOT_USER.lower(), BOT_ID.lower()}
    assert json.loads(row["config"])["quiet_senders"] == ["u0quiet"], "other options are kept"
    assert "delivery_bot_ids" not in store.source_out(row)["options"], "never shown as an option"
    # a second delivery adds nothing
    assert await store.remember_delivery_bot("slack-1", [BOT_USER]) is False


def test_the_slack_adapter_names_the_ids_it_posts_as():
    from channels.adapters.slack import SlackChannelAdapter
    adapter = SlackChannelAdapter.__new__(SlackChannelAdapter)
    adapter._bot_user_id, adapter._bot_id = BOT_USER, BOT_ID
    assert adapter.own_ids() == (BOT_USER, BOT_ID)
    adapter._bot_id = ""
    assert adapter.own_ids() == (BOT_USER,)


async def test_the_bots_messages_are_skip_and_never_a_candidate(slack, monkeypatch):
    from database import db
    await store.remember_delivery_bot("slack-1", [BOT_USER])
    offered: list = []

    async def model_says_reply(candidates, context):
        offered.extend(c.message.external_id for c in candidates)
        return [TriageResult(id=c.id, lane=Lane.REPLY, priority=0, reason="answer",
                             reply_expected=True) for c in candidates]
    monkeypatch.setattr(triage, "triage", model_says_reply)
    # one stored before the id was known and never triaged (a failed batch): not offered again
    earlier = store.message_to_item_row("slack-1", ib.message("n0", author=BOT_USER, channel="D0BOTDM01"),
                                        Lane.SKIP, None)
    await db.inbox_insert_items([earlier])
    notice = ib.message("n1", author=BOT_USER, name="SwarmAI", channel="D0BOTDM01",
                        text="Inbox · today, 2 need you")
    other = ib.message("p1", channel="D0PRIYA01")
    row = await db.inbox_get_source("slack-1")
    await runner.ingest(row, ib.ME, store.SourceCategory.CONVERSATION, [notice, other])
    stored = await fx.item_by_external("slack-1", "n1")
    assert stored["lane"] == "skip" and stored["triaged_at"] and _meta(stored)["product_notice"]
    assert offered == ["p1"], "no model answer can raise the product's own notice"
    assert (await fx.item_by_external("slack-1", "p1"))["lane"] == "reply"


async def test_the_bots_items_stored_before_are_dismissed_at_the_first_sweep(slack):
    from database import db
    before = await ib.add_item("n0", lane="aware", channel="D0BOTDM01", author=BOT_USER, name="SwarmAI")
    priya = await ib.add_item("p0", lane="aware", channel="D0PRIYA01")
    assert (await store.sweep_items())["notices"] == 0, "no id known yet: nothing is decided by text"
    await store.remember_delivery_bot("slack-1", [BOT_USER])
    assert (await store.sweep_items())["notices"] == 1
    gone = await _item(before["id"])
    assert gone["state"] == "dismissed" and _meta(gone)["product_notice"]
    assert (await _item(priya["id"]))["state"] == "open"
    assert await _owner_feedback() == []
    assert [r["id"] for r in await db.inbox_list_items("aware")] == [priya["id"]]
