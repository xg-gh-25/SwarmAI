"""An Inbox Bot that answers by itself (bot_plugins/inbox/auto_reply), for the walk that stops a reply
and marks another wrong (start state ``inbox-auto``, targets/app.yaml). The Bot from its template,
automatic replies on for two people named (there is no people directory), one Slack channel, and
one message in each place a decision can be: about to go out, held, answered, in the trial.

Run from backend/ by the start state, once the backend runs: nothing is due before the person
acts, and the channel names an MCP server that does not exist here, so nothing can be read or
sent. The people and texts are made up; the rows are written through the backend's own store.
"""
from __future__ import annotations

import asyncio
import json
from datetime import timedelta


async def seed() -> None:
    from config import get_swarmws
    from bot_plugins.inbox.template import seed_inbox_bot
    from core.messages import send, store
    from bot_plugins.inbox.auto_reply import settings as person
    from core.messages.models import Identity, ItemState, Lane, Message, ThreadRef
    from database import db
    from database.sqlite import close_all_pools
    await db.initialize()
    ws = get_swarmws()
    ws.mkdir(parents=True, exist_ok=True)
    assert seed_inbox_bot(ws, calendar=False) == "created"
    person.save(only_some=True, only_for=["ana", "tomas"], mode="on", assistants=[{"account": "tomas", "name": "Nova"}])
    now = store.now()
    stamp = store.ts(now)
    await db.inbox_put_source({
        "id": "slack-1", "kind": "slack", "backend": "mcp:slack-mcp", "category": "conversation", "config": "{}",
        "enabled": 1, "interval_s": 86_400, "cursor": None, "me": store.identity_to_json(Identity(frozenset({"U0ME"}), "me")),
        "can_send": 1, "health": "ok", "fix": "", "last_pull_at": stamp, "last_attempt_at": stamp, "last_error": "",
        "created_at": stamp, "updated_at": stamp})

    async def message(n: int, who: str, text: str, minutes: float, reason: str, state=ItemState.OPEN) -> dict:
        channel, ts = f"D0{who.upper()}01", f"17{n:08}.000100"
        row = store.message_to_item_row("slack-1", Message(
            external_id=f"{channel}:{ts}", thread=ThreadRef("slack", {"channel": channel}), author_id=f"U0{who.upper()}01",
            author_name=who, received_at=now - timedelta(minutes=minutes), text=text, is_direct=True,
            extra={"handle": who.lower()},
            url=f"https://acme.slack.example/archives/{channel}/p{n}"), Lane.REPLY, None, state=state, reason=reason, triaged=True)
        await db.inbox_insert_items([row])
        return row

    async def decided(item: dict, state: str, *, mode: str = "on", answer: str = "", said: str = "", minutes: float = 0, **more) -> dict:
        at = store.ts(now - timedelta(minutes=minutes))
        facts = {"asked": {"reasoning": "One plain fact, already written to this colleague."}, **more.pop("facts", {})}
        row = {"id": store.new_id("ar"), "item_id": item["id"], "source_id": "slack-1", "mode": mode, "state": state, "line": "",
               "reason": "", "text": f"{answer}\n(sent automatically)" if answer else "", "facts": json.dumps(facts),
               "sources": json.dumps([{"kind": "said", "text": said, "label": "", "url": "https://acme.slack.example/archives/x/p9",
                                       "ref": {}}] if said else []), "created_at": at, "updated_at": at, **more}
        await db.inbox_auto_insert(row)
        return row

    ana = await message(1, "Ana", "Which region does the staging cluster run in?", 1, "Say where the staging cluster runs")
    await decided(ana, "waiting", answer="The staging cluster runs in eu-west-1.", said="FYI: the staging cluster runs in eu-west-1.",
                  due_at=store.ts(now + timedelta(minutes=12)))
    kim = await message(2, "Kim", "Can we move the launch to Friday?", 40, "Decide whether the launch moves to Friday")
    await decided(kim, "held", line="2", reason="not_on_your_list")
    tomas = await message(3, "Tomas", ":sparkles: Nova：which port does the preview use?", 90, "", ItemState.REPLIED)
    await db.inbox_insert_send({
        "id": "snd_1", "item_id": tomas["id"], "source_id": "slack-1", "origin": send.automatic("inbox-reply"), "target_sha": "", "status": "sent",
        "target": json.dumps({"label": "Tomas", "recipients": ["D0TOMAS01"]}), "text": "Nova, the preview uses port 4173.\n(sent automatically)",
        "external_msg_id": "D0TOMAS01:1.1", "url": "https://acme.slack.example/archives/D0TOMAS01/p11", "error": "",
        "created_at": store.ts(now - timedelta(minutes=87)), "sent_at": store.ts(now - timedelta(minutes=87)), "updated_at": stamp})
    await decided(tomas, "done", answer="Nova, the preview uses port 4173.", said="The preview uses port 4173.", minutes=89, send_id="snd_1",
                  facts={"writer": {"who": "assistant", "name": "Nova", "why": "marked"}})
    bo = await message(4, "Bo", "Where is the style guide?", 3000, "", ItemState.DONE)
    await decided(bo, "would_send", mode="trial", answer="The style guide is in the wiki under Design.",
                  said="The style guide is in the wiki under Design.", minutes=3000, mark="right")
    await close_all_pools()     # else its threads keep this process running


if __name__ == "__main__":
    asyncio.run(seed())
