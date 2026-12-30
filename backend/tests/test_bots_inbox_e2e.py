"""The Inbox Bot end to end with fake models (design 2026-11-27-bots §8, B3: "done when").

An Inbox ingest of a direct message from a colleague the person has answered before wakes
the Inbox Bot (made from its product template, the person's goal set). With a fake reader,
recall, research session and drafter, the wake stores an ordinary Inbox draft with the
research notes as its evidence, records the wake and the measures in the ledger, and
sends exactly one message: to the person's own Slack id, with who, what, due, the action
and the open-in-SwarmAI link, and no draft text. Nothing is sent to anyone else.
"""
from __future__ import annotations

import json
import re
from datetime import timedelta

from core.bots import ledger
from core.bots.dm import open_link
from bot_plugins.inbox import bot_input
from core.messages import runner as inbox_runner, store, triage
from core.messages.models import ItemState, Lane, SourceCategory, TriageResult
from tests import bots_fixtures as bf
from tests import inbox_bot_fixtures as ib
from tests import inbox_fakes as fx
from tests.bots_fixtures import FakeUnit

NOTE = "The Alpha rollout starts on 12 Dec; the plan is in the launch doc."
REASON = "Priya asks you to review the Alpha launch plan by Friday"


async def test_dm_from_colleague_wakes_bot_drafts_and_sends_one_self_dm(tmp_path, monkeypatch):
    from database import db
    await fx.clear()
    colleague_msg = ib.message("1764400000.000100", text="Can you review the Alpha launch plan by Friday?")
    fake = ib.install_slack(monkeypatch, ib.FakeSlack(thread_messages=[colleague_msg]))
    row = await ib.add_slack_source()
    # a known colleague: the person answered Priya on this channel last week
    earlier = store.message_to_item_row("slack-1", ib.message("1763800000.000100",
                                        at=store.now() - timedelta(days=6)), Lane.REPLY, None,
                                        state=ItemState.REPLIED)
    await db.inbox_insert_items([earlier])
    ws = ib.make_workspace(tmp_path, monkeypatch)
    ib.ready_inbox_bot(ws)
    ib.install_inbox_input(monkeypatch)
    ib.no_unexpected_models(monkeypatch)

    async def fake_triage(candidates, context):
        assert [c.floor for c in candidates] == [Lane.REPLY], "a colleague's DM: the reply floor"
        return [TriageResult(id=c.id, lane=Lane.REPLY, priority=1, reason=REASON,
                             reply_expected=True, due="2026-12-04") for c in candidates]
    monkeypatch.setattr(triage, "triage", fake_triage)
    reader_prompts = bf.install_reader(monkeypatch, {
        "projects": ["Alpha"], "people": [ib.PRIYA], "ask_kind": "review", "due": "2026-12-04",
        "needs_reply": True, "commitments": []})
    recall_calls = bf.install_recall(monkeypatch, {"Alpha": [FakeUnit("u-roll", "Projects/Alpha/x.md", 3, NOTE)]})

    def research(message: str) -> str:
        (tid,) = sorted(set(re.findall(r'"(ib-[0-9a-f]{16})"', message)))
        return bf.actions_block(
            [{"action": "draft_reply", "thread": tid}, {"action": "notify_self", "thread": tid},
             {"action": "send_reply", "thread": tid}],
            [{"thread": tid, "text": NOTE, "brain": "Alpha", "unit": "u-roll"}])
    research_calls = bf.install_research(monkeypatch, research)
    drafter_prompts = ib.fake_drafter(monkeypatch)

    # the pull stores the DM: with the Bot runtime up, its hint checks the Inbox Bot, whose
    # cursor the new item is past, and the Bot wakes on its own
    from core.bots import triggers
    monkeypatch.setitem(triggers._state, "ready", True)
    monkeypatch.setattr(triggers, "_checked", {})
    counts = await inbox_runner.ingest(row, ib.ME, SourceCategory.CONVERSATION, [colleague_msg])
    assert counts["stored"] == 1
    await ib.settle()

    item = await fx.item_by_external("slack-1", colleague_msg.external_id)
    tid = bot_input.thread_id("slack-1", item["thread_key"])
    assert item["lane"] == "reply" and item["state"] == "open", "nothing was sent: it still waits"
    assert len(reader_prompts) == 1 and len(research_calls) == 1
    assert recall_calls and all(p == "Alpha" for p, _q in recall_calls)

    # a draft with research notes, stored as the item's ordinary Inbox draft
    draft = await db.inbox_latest_draft(item["id"])
    assert draft["model"] == "bots:inbox" and draft["text"] == ib.DRAFT_TEXT
    assert json.loads(draft["evidence"]) == [{"text": NOTE, "brain": "Alpha", "unit": "u-roll"}]
    assert NOTE in drafter_prompts[-1] and "Brain Alpha, unit u-roll" in drafter_prompts[-1]

    # the wake and the measures in the ledger
    wakes = [r for r in ledger.read_ledger(ib.BOT) if r["kind"] == "wake"]
    assert len(wakes) == 1
    (wake,) = wakes
    assert wake["trigger"] == {"kind": "input", "value": "inbox"} and wake["outcome"] == "done"
    assert {"handled_by_hand_share", "misrouted", "stored_p90_s", "draft_ready_p90_s",
            "sent_unedited_share"} <= set(wake["measures"])
    # the measures are read at the pre-check (before this wake's draft): the next reading
    # has the draft ready ahead of the person
    assert (await bot_input.InboxAdapter().measures(ib.BOT))["draft_ready_p90_s"] is not None
    assert wake["facts"][tid]["input"]["needs_reply"] is True
    assert [u["unit"] for u in wake["context"]["units"]] == ["u-roll"]
    verdicts = {a["action"]: (a["verdict"], a["result"]) for a in wake["actions"]}
    assert verdicts["draft_reply"][0] == "allow" and verdicts["draft_reply"][1].startswith("draft prepared")
    assert verdicts["notify_self"] == ("allow", "sent to you on Slack")
    assert verdicts["send_reply"] == ("hold", "prepared for the person")

    # exactly one message, to the person, fields and a link, no draft text
    (text,) = fake.posts
    assert wake["dm"]["recipient"] == ib.OWNER and wake["dm"]["delivered"] is True
    assert wake["dm"]["threads"] == [tid] and wake["dm"]["lines"] == 1
    assert "Priya" in text and "review" in text and "Alpha" in text and "due 2026-12-04" in text
    # the line opens the Inbox item it is about (Slack's escaping: "&" is "&amp;")
    item_id = wake["facts"][tid]["input"].get("item") or ""
    assert "→ reply" in text and f"thread={tid}" in text and "page=work&amp;item=it_" in text
    if item_id:
        assert open_link(ib.BOT, tid, item_id).replace("&", "&amp;") in text
    assert ib.DRAFT_TEXT not in text and "Thursday" not in text and "12 Dec" not in text
    # nothing sent to anyone but the person
    assert fake.replies == []
    assert await db.inbox_sends(("reserved", "sent", "failed", "unknown")) == []
