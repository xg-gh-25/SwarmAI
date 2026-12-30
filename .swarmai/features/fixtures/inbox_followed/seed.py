"""An Inbox whose items were followed (bot_plugins/inbox/follow_up, groups), for the walk that takes an
answered one back (start state ``inbox-followed``, targets/app.yaml): one Slack channel, a
question that waits, one the person answered in a chat, one due, and two groups. Run from
backend/ by the start state. The people and texts are made up; the rows are written through
the backend's own store.

The channel was pulled just now and names an MCP server that does not exist here, so the runner
reads nothing within the walk; its health is as seeded.
"""
from __future__ import annotations

import asyncio
import json
from datetime import timedelta


async def seed() -> None:
    from core.messages import store
    from core.messages.models import Identity, ItemState, Lane, Message, ThreadRef
    from database import db
    from database.sqlite import close_all_pools
    await db.initialize()
    now = store.now()
    stamp = store.ts(now)

    def ago(minutes: float) -> str:
        return store.ts(now - timedelta(minutes=minutes))

    await db.inbox_put_source({
        "id": "slack-1", "kind": "slack", "backend": "mcp:slack-mcp", "category": "conversation", "config": "{}",
        "enabled": 1, "interval_s": 86_400, "cursor": None, "me": store.identity_to_json(Identity(frozenset({"U0ME"}), "me")),
        "can_send": 1, "health": "ok", "fix": "", "last_pull_at": stamp, "last_attempt_at": stamp, "last_error": "",
        "created_at": ago(9000), "updated_at": stamp})

    def item(n: int, who: str, text: str, minutes: float, lane: Lane, reason: str, *, channel: str = "", state=ItemState.OPEN, **meta) -> dict:
        channel = channel or f"D0{who.upper()}01"
        group = not channel.startswith("D")
        ts = f"17{n:08}.000100"
        row = store.message_to_item_row("slack-1", Message(
            external_id=f"{channel}:{ts}", thread=ThreadRef("slack", {"channel": channel, "thread_ts": ts if group else None}),
            author_id=f"U0{who.upper()}01", author_name=who, received_at=now - timedelta(minutes=minutes), text=text,
            url=f"https://acme.slack.example/archives/{channel}/p{ts.replace('.', '')}", is_direct=not group, is_group=group,
            mentions_me=group, extra={"channel_name": "launch"} if group else {}), lane, None, state=state, reason=reason, triaged=True)
        row["meta"] = json.dumps({**json.loads(row["meta"]), "checked_at": ago(2), **meta})
        return row

    day = (now.astimezone() + timedelta(days=3)).date().isoformat()
    await db.inbox_insert_items([
        item(1, "Priya", "Could you look at the rollout plan before I send it out?", 95, Lane.REPLY,
             "Look at the rollout plan before Priya sends it out"),
        item(2, "Tomas", "Which region do we launch in first?", 260, Lane.REPLY, "Say which region launches first",
             channel="C0LAUNCH1", state=ItemState.REPLIED, answered={
                 "how": "chat", "id": "D0TOMAS01:1700000009.000100", "at": ago(180), "where": "", "emoji": "",
                 "url": "https://acme.slack.example/archives/D0TOMAS01/p1700000009000100"}),
        item(3, "Mei", "The security form is due on Thursday.", 400, Lane.AWARE, "Fill in the security form",
             needs_action=True, due=day)])
    for channel, name, people, count, lines, minutes in (
            ("C0LAUNCH1", "#launch", ["Bo", "Ana", "Tomas"], 14, "The launch moves to Tuesday; Bo tells the partners.\n"
             "Ana found two broken links on the start page and fixes them today.\nStill open: who answers the press list.", 12),
            ("C0TRIO001", "Ana, Bo", ["Ana"], 2, "Ana shared the notes of the design review.", 340)):
        ref = ThreadRef("slack", {"group": channel})
        await db.inbox_put_group({
            "id": store.new_id("ig"), "source_id": "slack-1", "external_id": f"group:{channel}", "source_kind": "slack",
            "thread_key": ref.key(), "thread_ref": store.ref_to_json(ref), "origin": "group", "author": "", "author_id": "",
            "received_at": ago(minutes), "title": name, "excerpt": lines,
            "url": f"https://acme.slack.example/archives/{channel}/p1700000010000100", "lane": "skip", "rule_lane": "skip",
            "floor": "skip", "priority": 3, "reason": "", "state": "open", "triaged_at": stamp, "created_at": stamp,
            "updated_at": stamp, "meta": json.dumps({"is_group": True, "group": {
                "people": people, "messages": count, "summary_at": stamp, "summary_until": ago(minutes)}})})
    await db.inbox_insert_draft({"id": "dr_seed1", "item_id": (await db.inbox_list_items("reply"))[0]["id"],
                                 "text": "Yes, I will read it this afternoon and send you my notes.", "lang": "en",
                                 "note": "", "model": "drafts.make_draft", "created_at": stamp})
    await close_all_pools()     # else its threads keep this process running


if __name__ == "__main__":
    asyncio.run(seed())
