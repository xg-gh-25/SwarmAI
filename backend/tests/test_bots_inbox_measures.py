"""The Inbox Bot's measures and the owner actions they read (design 2026-11-27-bots §8.5, B3).

R6: every wake records the Inbox measures (handled by hand, misrouted, the two p90s,
sent unedited) next to the Bot's own; the Bot page shows every measure and a weekly
report. R7: what the person does (replied here or elsewhere, dismissed, sent an edited
draft, left a reply item two days) is one owner-feedback row with the item's facts, and
removing the source removes them.
"""
from __future__ import annotations

import json
from datetime import date, timedelta

from httpx import ASGITransport, AsyncClient

from core.bots import ledger, runner
from core.inbox import caller, feedback, runner as inbox_runner, store
from core.inbox.models import Identity, SourceCategory
from tests import inbox_bot_fixtures as ib
from tests import inbox_fakes as fx

TODAY = date(2026, 11, 29)
MEASURES = {"handled_by_hand_share", "misrouted", "stored_p90_s", "draft_ready_p90_s",
            "sent_unedited_share"}


async def _rows(action=None):
    from database import db
    rows = await db.inbox_owner_feedback_since("2000-01-01")
    return [dict(r, facts=json.loads(r["facts"])) for r in rows if action in (None, r["action"])]


async def _bot_draft(item: dict, text: str = "Sure, Thursday works.") -> dict:
    from database import db
    row = {"id": store.new_id("dr"), "item_id": item["id"], "text": text, "lang": "en", "note": "",
           "model": "bots:inbox", "created_at": store.ts(store.now()), "evidence": "[]"}
    await db.inbox_insert_draft(row)
    return row


async def test_wake_records_inbox_measures(tmp_path, monkeypatch):
    from database import db
    await fx.clear()
    ib.install_slack(monkeypatch, ib.FakeSlack())
    await ib.add_slack_source()
    ws = ib.make_workspace(tmp_path, monkeypatch)
    ib.ready_inbox_bot(ws)
    ib.install_inbox_input(monkeypatch)
    with_bot = await ib.add_item("e1", channel="D0AAAAAA1")
    by_hand = await ib.add_item("e2", channel="D0BBBBBB2")
    aware = await ib.add_item("e3", lane="aware", channel="C0CCCCCC3")
    draft = await _bot_draft(with_bot)
    # sent from the Bot's draft unchanged
    stamp = store.ts(store.now())
    await db.inbox_insert_send({"id": "snd1", "item_id": with_bot["id"], "source_id": "slack-1",
                                "draft_id": draft["id"], "origin": "click", "target": "{}",
                                "target_sha": "x", "text": draft["text"], "status": "sent",
                                "external_msg_id": "m1", "url": "", "error": "", "created_at": stamp,
                                "sent_at": stamp, "updated_at": stamp})
    for item in (with_bot, by_hand, aware):
        await feedback.record(item, "replied", origin="elsewhere")
        await db.inbox_update_item(item["id"], store.ts(store.now()), state="replied")
    ib.no_unexpected_models(monkeypatch)
    # nothing is open: the pre-check reads the measures, with no model call
    assert await runner.wake(ib.BOT, {"kind": "input", "value": "inbox"}, workspace=ws,
                             today=TODAY) == "done"
    rec = [r for r in ledger.read_ledger(ib.BOT) if r["kind"] == "wake"][-1]
    m = rec["measures"]
    assert MEASURES <= set(m)
    assert m["handled_by_hand_share"] == round(2 / 3, 3), "2 of 3 replied threads had no Bot draft"
    assert m["misrouted"] == 1, "one reply went to an item in AWARE"
    assert m["sent_unedited_share"] == 1.0
    assert isinstance(m["stored_p90_s"], int) and 300 <= m["stored_p90_s"] <= 420
    assert isinstance(m["draft_ready_p90_s"], int) and 300 <= m["draft_ready_p90_s"] <= 420
    assert ledger.summary(ib.BOT)["last_measures"]["misrouted"] == 1


async def test_bot_page_shows_report_and_all_measures(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from routers import bots as bots_router
    await test_wake_records_inbox_measures(tmp_path, monkeypatch)
    app = FastAPI()
    app.include_router(bots_router.router)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1") as c:
        page = (await c.get(f"/api/bots/{ib.BOT}")).json()
    assert MEASURES <= set(page["summary"]["last_measures"])
    assert {"misrouted", "handled_by_hand_share"} <= set(page["summary"]["measures"])
    report = page["report"]
    assert report["days"] == 7 and sum(report["wakes"].values()) == 1
    assert report["measures"]["misrouted"] == {"first": 1, "last": 1, "n": 1}
    assert page["watch"] == {"people": [], "projects": []}


async def test_owner_actions_write_feedback_with_facts(monkeypatch):
    from core.bots import triggers
    monkeypatch.setattr(triggers, "input_event", lambda kind: None)
    await fx.clear()
    fake = fx.install(fx.FakeSource())
    row = await fx.add_source()
    monkeypatch.setattr(caller, "check_caller", lambda client, server: 4242)
    # replied elsewhere: the person's own message seen at a pull
    answered = await fx.add_item(external_id="e1", thread=1)
    me = Identity(ids=frozenset({"U_ME"}))
    own = fx.msg("e-own", thread=1, author="U_ME", minutes=10_000)
    await inbox_runner.ingest(row, me, SourceCategory.CONVERSATION, [own])
    (replied,) = await _rows("replied")
    assert replied["item_id"] == answered["id"]
    assert replied["facts"] == {"who": "U_PRIYA", "who_name": "u_priya", "thread": answered["thread_key"],
                                "received": answered["received_at"], "lane": "reply",
                                "needs_reply": True, "source_kind": "fake", "is_direct": True,
                                "bot_draft": False, "origin": "elsewhere"}
    # dismissed in the Inbox
    gone = await fx.add_item(external_id="e2", thread=2)
    async with fx.client() as http:
        r = await http.post(f"/api/inbox/items/{gone['id']}/action", headers=fx.UA,
                            json={"action": "dismiss"})
        assert r.status_code == 200, r.text
        # an edited Bot draft sent from the Inbox
        sent = await fx.add_item(external_id="e3", thread=3)
        draft = await _bot_draft(sent)
        sha = (await http.get(f"/api/inbox/items/{sent['id']}/target")).json()["target_sha"]
        r = await http.post(f"/api/inbox/items/{sent['id']}/send", headers=fx.UA,
                            json={"text": "Sure, Friday works.", "target_sha": sha,
                                  "draft_id": draft["id"]})
        assert r.status_code == 200 and r.json()["status"] == "sent", r.text
    assert [r["item_id"] for r in await _rows("dismissed")] == [gone["id"]]
    (edited,) = await _rows("edited")
    assert edited["item_id"] == sent["id"] and edited["facts"]["bot_draft"] is True
    inbox_replies = [r for r in await _rows("replied") if r["facts"].get("origin") == "inbox"]
    assert [r["item_id"] for r in inbox_replies] == [sent["id"]]
    assert fake.calls["reply"] == 1
    # left unanswered for two days
    old = await fx.add_item(external_id="e4", thread=4)
    later = store.parse_ts(old["received_at"]) + timedelta(days=2, minutes=1)
    assert await feedback.sweep_ignored(later) == 1
    assert await feedback.sweep_ignored(later) == 0, "one row per item and action"
    (ignored,) = await _rows("ignored")
    assert ignored["item_id"] == old["id"] and ignored["facts"]["needs_reply"] is True


async def test_source_removal_removes_owner_feedback():
    await fx.clear()
    fx.install(fx.FakeSource())
    await fx.add_source()
    item = await fx.add_item()
    assert await feedback.record(item, "dismissed")
    assert len(await _rows()) == 1
    assert await store.delete_source_rows("s1") is not None
    assert await _rows() == []


async def test_v26_migration_adds_owner_feedback_and_draft_evidence(tmp_path):
    """A v25 database gets inbox_owner_feedback and inbox_drafts.evidence, keeps its drafts,
    and a second start changes nothing."""
    import sqlite3
    from database.sqlite import CURRENT_SCHEMA_VERSION, SQLiteDatabase, close_all_pools
    path = tmp_path / "data.db"
    await SQLiteDatabase(db_path=str(path)).initialize()
    await close_all_pools()
    conn = sqlite3.connect(path)
    conn.execute("DROP TABLE inbox_owner_feedback")
    conn.execute("ALTER TABLE inbox_drafts DROP COLUMN evidence")
    conn.execute("INSERT INTO inbox_drafts (id, item_id, text, created_at) VALUES ('d1', 'i1', 'hi', 'x')")
    conn.execute("PRAGMA user_version = 25")
    conn.commit()
    conn.close()
    for _ in range(2):
        await SQLiteDatabase(db_path=str(path)).initialize()
        await close_all_pools()
        conn = sqlite3.connect(path)
        # v26 added these; later versions (v27: the stalled-source fix) keep them
        assert conn.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION >= 26
        assert conn.execute("SELECT id, text, evidence FROM inbox_drafts").fetchall() == [("d1", "hi", "[]")]
        assert conn.execute("SELECT name FROM sqlite_master WHERE name = 'inbox_owner_feedback'").fetchone()
        conn.close()
