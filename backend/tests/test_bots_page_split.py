"""What the Bots page's three message Bots show and count beside their lists
(docs/design/2026-12-27-bots-redesign.md): the week's agenda (core/inbox/agenda), a review
Bot's waiting count, the roster route, a proposed reply withdrawn once its thread is closed,
build notices kept out, a loop on another Bot's source, and the days' picks.

Methodology: rows as a pull stores them in the suite's database, a fake source, the real
routes through an app with only their router. No network, no model.
"""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.bots import review_table
from core.inbox import agenda, runner, store, triage
from core.inbox.models import Lane, SourceCategory
from tests import bots_fixtures as bf
from tests import inbox_fakes as fx
from tests.caller_helpers import with_caller

TODAY = date(2026, 12, 27)


def aware(ext: str, title: str = "", *, due: str = "", action: bool = True, author: str = "aws",
          source: str = "mail-1") -> dict:
    return {"id": ext, "source_id": source, "author_id": author, "title": title, "lane": "aware",
            "meta": json.dumps({"needs_action": action, "due": due})}


def test_what_must_be_done_is_placed_by_its_due_date():
    def when(due, **kw):
        return agenda.when(aware("a", due=due, **kw), TODAY)
    assert [when(d) for d in ("2026-12-26", "2026-12-27", "2027-01-03", "2027-01-04", "", "soon")] == \
        ["late", "week", "week", "later", "later", "later"]
    assert when("2026-12-28", action=False) == "", "it asks nothing"
    assert agenda.when({**aware("a", due="2026-12-28"), "lane": "reply"}, TODAY) == ""


def test_the_same_notice_for_several_accounts_is_one_thing_to_do():
    subject = "[Notification] Upcoming retirement of your tasks [AWS Account: {}] [US-WEST-2]"
    rows = [aware(str(i), subject.format(n), due="2026-12-30") for i, n in enumerate((869694, 210347, 53191))]
    others = [aware("x", subject.format(1), due="2026-12-31"),
              aware("y", subject.format(1), due="2026-12-30", author="someone"),
              aware("z", "", due="2026-12-30"), aware("w", "", due="2026-12-30")]
    assert len({agenda.batch(r) for r in rows}) == 1
    assert len(agenda.week_keys(rows + others, TODAY)) == 1 + 4
    assert agenda.week_keys([aware("l", "late", due="2026-12-01")], TODAY) == frozenset()


def test_a_review_bot_counts_what_its_page_puts_first():
    def f(item, state="open", kind="blocking", choice=None):
        return {"item": item, "state": state, "kind": kind, "choice": choice}
    rows = [{"key": "crux:1", "advice": "approve", "can_approve": True, "findings": []},
            {"key": "crux:2", "advice": "approve", "can_approve": False, "findings": []},
            {"key": "crux:3", "advice": "fix_after_merge", "can_approve": False, "findings": [
                f("a"), f("b", "fixed"), f("c", choice="no_follow"), f("d", kind="summary"), f("e", "unknown")]},
            {"key": "crux:4", "advice": "wait", "can_approve": False, "findings": [f("g")]}]
    assert review_table.waiting(rows) == ["approve:crux:1", "unfixed:a", "unfixed:e"]


@pytest.fixture
async def inbox(monkeypatch):
    await fx.clear()
    fake = fx.install(fx.FakeSource())

    async def feeds():
        return 0
    monkeypatch.setattr(store, "sync_feed_source", feeds)
    monkeypatch.setattr(runner, "_proposed_checked", {})
    return fake


async def _put(source: str, kind: str, ext: str, lane: str, *, meta: dict | None = None, title: str = "t",
               thread: int = 1, author: str = "U_PRIYA", origin: str = "pull") -> str:
    from database import db
    row = store.message_to_item_row(source, fx.msg(ext, thread=thread, author=author), Lane(lane), None, origin=origin)
    row = {**row, "source_kind": kind, "title": title,
           "meta": json.dumps({**json.loads(row["meta"]), **(meta or {})})}
    return (await db.inbox_insert_items([row]))[ext][0]


async def test_the_inbox_bots_count_holds_the_week_and_each_notice_once(inbox, tmp_path, monkeypatch):
    from core.bots import store as bot_store
    from core.bots.templates import INBOX_BOT, seed_inbox_bot
    from routers import bots as bots_router
    ws = tmp_path / "ws"
    (ws / "Bots").mkdir(parents=True)
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    seed_inbox_bot(ws, calendar=False)
    assert bot_store.has_records(INBOX_BOT)
    await fx.add_source("mail-1", "mail")
    await fx.add_source("github-1", "github")
    soon = (date.today() + timedelta(days=3)).isoformat()
    for i in range(3):
        await _put("mail-1", "mail", f"n{i}", "aware", meta={"needs_action": True, "due": soon},
                   title=f"Retirement of account {i}", thread=10 + i)
    await _put("mail-1", "mail", "r1", "reply", thread=20)
    await _put("github-1", "github", "g1", "reply", thread=21)
    await _put("github-1", "github", "p1", "proposed", thread=22, origin="submit:job")
    app = FastAPI()
    app.include_router(bots_router.router)
    with_caller(app)
    c = TestClient(app)
    got = {(b["kind"], b["id"]): b for b in c.get("/api/bots/roster").json()["bots"]}
    assert got[("bot", INBOX_BOT)]["attention_count"] == got[("bot", INBOX_BOT)]["waiting"] == 2
    assert got[("bot", INBOX_BOT)]["group"] == "work"
    github = got[("channel", "github")]
    assert (github["group"], github["waiting"], github["attention_count"]) == ("external", 2, 0)
    counts = c.get("/api/bots/attention-count").json()["bots"]
    assert [b["attention_count"] for b in counts] == [2], "the nav card counts the same, and no channel Bot"

    from core.bots import roster

    async def broken():
        raise RuntimeError("db locked")
    monkeypatch.setattr(roster, "channel_bots", broken)
    answer = c.get("/api/bots/roster").json()
    assert [b["id"] for b in answer["bots"]] == [INBOX_BOT] and answer["channels_readable"] is False


async def test_items_say_when_they_are_due_and_how_sure_a_proposal_is(inbox):
    from database import db
    await fx.add_source("github-1", "github")
    old = await _put("github-1", "github", "p1", "proposed", thread=1, origin="submit:job")
    await db.inbox_update_item(old, store.ts(store.now()), reason="Post this comment? (confidence 7/10)")
    await _put("github-1", "github", "p2", "proposed", thread=2, origin="submit:job", meta={"confidence": 5})
    await _put("github-1", "github", "p3", "proposed", thread=3, origin="submit:job")
    async with fx.client() as http:
        rows = (await http.get("/api/inbox/items?lane=proposed&bot=github")).json()
    assert sorted((r["confidence"] or 0) for r in rows) == [0, 5, 7]


async def test_a_proposed_reply_is_withdrawn_when_its_thread_is_closed(inbox, monkeypatch):
    from database import db
    row = await fx.add_source("github-1", "github")
    ids = {n: await _put("github-1", "github", f"p{n}", "proposed", thread=n, title="", origin="submit:job")
           for n in (1, 2, 3)}
    states = {1: {"closed": True, "title": "done"}, 2: {"closed": False, "title": "Still open"}}
    asked = []

    class Source:
        async def thread_state(self, ref):
            n = int(ref.data["thread"][1:])
            asked.append(n)
            if n == 3:
                raise RuntimeError("not now")
            return states[n]
    assert await runner._check_proposed(row, Source()) == 1
    got = {n: await db.inbox_get_item(i) for n, i in ids.items()}
    assert [got[n]["state"] for n in (1, 2, 3)] == ["dismissed", "open", "open"]
    assert json.loads(got[1]["meta"])["thread_closed"] and got[2]["title"] == "Still open"
    assert await runner._check_proposed(row, Source()) == 0 and sorted(asked) == [1, 2, 3], "not asked again at once"
    later = store.now() + timedelta(hours=7)
    monkeypatch.setattr(runner.store, "now", lambda: later)
    states[2] = {"closed": True, "title": ""}
    assert await runner._check_proposed(row, Source()) == 1
    assert await runner._check_proposed(row, object()) == 0, "a source that cannot say is left alone"


async def test_a_build_notice_is_stored_out_of_sight_and_never_sent_to_the_model(inbox, monkeypatch):
    from database import db
    row = await fx.add_source("github-1", "github")
    given = []

    async def fake(candidates, context):
        given.extend(c.message.external_id for c in candidates)
        return []
    monkeypatch.setattr(triage, "triage", fake)
    build = fx.msg("ci", thread=5)
    build.extra["reason"] = "ci_activity"
    await runner.ingest(row, fx.ME, SourceCategory.CONVERSATION, [build, fx.msg("human", thread=6)])
    await runner.ingest(row, fx.ME, SourceCategory.CONVERSATION, [])
    assert set(given) == {"human"}
    assert (await db.inbox_get_item_by_external("github-1", "ci"))["lane"] == "skip"


async def test_another_bots_source_closes_a_loop_kept_from_before_and_opens_none(inbox, monkeypatch):
    from core.bots import loops
    loops.clear()

    async def fake(candidates, context):
        return []
    monkeypatch.setattr(triage, "triage", fake)
    row = await fx.add_source("github-1", "github")
    await runner.ingest(row, fx.ME, SourceCategory.CONVERSATION,
                        [fx.msg("theirs", thread=1), fx.msg("mine", thread=1, author="U_ME", minutes=1)])
    queued = [a for _s, a in loops.pending("inbox", ["inbox"])]
    assert [(a.own, a.text) for a in queued] == [(False, "")], "only that someone wrote"
    loops.clear()


async def test_the_days_before_are_read_with_todays_pick(inbox):
    from database import db
    for day, title in (("2026-12-24", "c"), ("2026-12-25", "b"), ("2026-12-27", "a"), ("2026-12-23", "d")):
        await db.inbox_put_trend_summary({"id": day, "day": day, "generated_at": f"{day}T07:00:00+00:00",
                                          "points": json.dumps([{"title": title, "why": "w", "source_label": "s",
                                                                 "item_id": None, "url": ""}])})
    async with fx.client() as http:
        got = (await http.get("/api/inbox/trends/summary")).json()
    assert (got["day"], got["points"][0]["title"]) == ("2026-12-27", "a")
    assert [(d["day"], d["points"][0]["title"]) for d in got["earlier"]] == [("2026-12-25", "b"), ("2026-12-24", "c")]


async def test_the_share_sent_unedited_is_the_inbox_bots_own(inbox, monkeypatch):
    from core.inbox import bot_input
    from database import db
    await fx.add_source("mail-1", "mail")
    await fx.add_source("github-1", "github")

    async def sent(since):
        return [{"source_id": s, "model": "bots:inbox", "origin": "click", "unedited": u}
                for s, u in (("mail-1", 1), ("github-1", 0))]
    monkeypatch.setattr(db, "inbox_sent_with_drafts", sent)
    assert (await bot_input.InboxAdapter().measures("inbox"))["sent_unedited_share"] == 1.0


def test_a_review_bots_card_holds_its_pages_count(monkeypatch):
    from types import SimpleNamespace

    from routers import bots as bots_router
    monkeypatch.setattr(bots_router, "_review_table", lambda bot, days: {"rows": [
        {"key": "crux:1", "advice": "approve", "can_approve": True, "findings": []}]})
    reviews, other = SimpleNamespace(inputs=["code_review"]), SimpleNamespace(inputs=["inbox"])
    assert bots_router._review_keys("b", reviews) == {"approve:crux:1"}
    assert bots_router._review_keys("b", other) == frozenset()

    def broken(bot, days):
        raise RuntimeError("no store")
    monkeypatch.setattr(bots_router, "_review_table", broken)
    assert bots_router._review_keys("b", reviews) is None, "unknown, never a smaller count"
