"""What the Bots page's three message Bots show and count beside their lists
(docs/design/2026-12-27-bots-redesign.md): the week's agenda (core/messages/agenda, bot_plugins/inbox), a review
Bot's count on its card, the roster route, a proposed reply withdrawn once its thread is closed,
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

from bot_plugins.inbox.plugin import week_keys
from bot_plugins.signals import messages as signals
from core.messages import agenda, runner, store, triage
from core.messages.models import Lane, SourceCategory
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
    assert len(week_keys(rows + others, TODAY)) == 1 + 4
    assert week_keys([aware("l", "late", due="2026-12-01")], TODAY) == frozenset()


@pytest.fixture
async def inbox(monkeypatch):
    await fx.clear()
    fake = fx.install(fx.FakeSource())

    async def feeds():
        return 0
    monkeypatch.setattr(signals, "sync_feed_source", feeds)
    monkeypatch.setattr(runner, "_proposed_checked", {})
    return fake


async def _put(source: str, kind: str, ext: str, lane: str, *, meta: dict | None = None, title: str = "t",
               thread: int = 1, author: str = "U_PRIYA", origin: str = "pull", minutes: int = 0) -> str:
    from database import db
    row = store.message_to_item_row(source, fx.msg(ext, thread=thread, author=author, minutes=minutes), Lane(lane), None, origin=origin)
    row = {**row, "source_kind": kind, "title": title,
           "meta": json.dumps({**json.loads(row["meta"]), **(meta or {})})}
    return (await db.inbox_insert_items([row]))[ext][0]


async def test_the_inbox_bots_count_holds_the_week_and_each_notice_once(inbox, tmp_path, monkeypatch):
    from core.bots import store as bot_store
    from bot_plugins.inbox.template import INBOX_BOT, seed_inbox_bot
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
    from core.bots.plugins import include_routes
    include_routes(app)
    app.include_router(bots_router.router)
    with_caller(app)
    c = TestClient(app)
    got = {(b["kind"], b["id"]): b for b in c.get("/api/bots/roster").json()["bots"]}
    assert got[("bot", INBOX_BOT)]["attention_count"] == got[("bot", INBOX_BOT)]["waiting"] == 2
    assert got[("bot", INBOX_BOT)]["group"] == "work"
    github = got[("channel", "github")]
    assert (github["group"], github["waiting"], github["attention_count"]) == ("external", 2, 0)
    assert got[("bot", INBOX_BOT)]["waits"] == {"reply": 1, "due": 1}
    assert github["waits"] == {"post": 1, "unsure": 0, "answer": 1}
    counts = c.get("/api/bots/attention-count").json()["bots"]
    assert [b["attention_count"] for b in counts] == [2], "the nav card counts the same, and no channel Bot"

    from database import db

    async def broken():
        raise RuntimeError("db locked")
    monkeypatch.setattr(db, "inbox_list_sources", broken)
    answer = c.get("/api/bots/roster").json()
    assert [b["id"] for b in answer["bots"]] == [INBOX_BOT] and answer["channels_readable"] is False


async def test_the_work_channels_are_listed_without_an_inbox_bot(inbox, tmp_path, monkeypatch):
    from bot_plugins.inbox.template import INBOX_BOT
    from routers import bots as bots_router
    (tmp_path / "ws" / "Bots").mkdir(parents=True)
    monkeypatch.setenv("SWARM_WORKSPACE", str(tmp_path / "ws"))
    app = FastAPI()
    from core.bots.plugins import include_routes
    include_routes(app)
    app.include_router(bots_router.router)
    with_caller(app)
    c = TestClient(app)
    assert c.get("/api/bots/roster").json()["bots"] == [], "nothing connected: nothing to list"
    await fx.add_source("mail-1", "mail")
    await _put("mail-1", "mail", "r1", "reply", thread=20)
    (row,) = c.get("/api/bots/roster").json()["bots"]
    assert (row["id"], row["kind"], row["group"]) == (INBOX_BOT, "channel", "work")
    assert (row["attention_count"], row["waits"]) == (1, {"reply": 1})
    assert c.get("/api/bots/attention-count").json()["bots"] == [{"id": INBOX_BOT, "attention_count": 1, "draft": False}]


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
    assert (await fx.item_by_external("github-1", "ci"))["lane"] == "skip"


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
    from bot_plugins.inbox import bot_input
    from database import db
    await fx.add_source("mail-1", "mail")
    await fx.add_source("github-1", "github")

    async def sent(since):
        return [{"source_id": s, "model": "bots:inbox", "origin": "click", "unedited": u}
                for s, u in (("mail-1", 1), ("github-1", 0))]
    monkeypatch.setattr(db, "inbox_sent_with_drafts", sent)
    assert (await bot_input.InboxAdapter().measures("inbox"))["sent_unedited_share"] == 1.0


async def test_a_review_bots_card_holds_its_pages_count(monkeypatch):
    from types import SimpleNamespace

    from bot_plugins.review import routes as bots_router
    monkeypatch.setattr(bots_router, "_review_table", lambda bot, days, **kw: {"rows": [
        {"key": "crux:1", "waits": True}, {"key": "crux:2", "waits": False}]})
    both = [SimpleNamespace(id="b", inputs=["code_review"]), SimpleNamespace(id="other", inputs=["inbox"])]
    assert await bots_router.waiting(both) == {"b": {"approve:crux:1"}}

    def broken(bot, days, **kw):
        raise RuntimeError("no store")
    monkeypatch.setattr(bots_router, "_review_table", broken)
    assert await bots_router.waiting(both) == {"b": None}, "unknown, never a smaller count"


async def test_only_a_dismissed_feed_item_is_reopened(inbox):
    from database import db
    await fx.add_source("mail-1", "mail")
    await fx.add_source("feed", "feed", category="feed")
    mail = await _put("mail-1", "mail", "a1", "reply", thread=1)
    pick = await _put("feed", "feed:rss", "x1", "trend", thread=2)
    async with fx.client() as http:
        async def act(item, action):
            return await http.post(f"/api/inbox/items/{item}/action", json={"action": action})
        assert (await act(pick, "reopen")).status_code == 409, "an open one has nothing to take back"
        await act(pick, "dismiss")
        assert len(await db.inbox_less_like("2000")) == 1
        got = await act(pick, "reopen")
        assert got.status_code == 200 and got.json()["state"] == "open" and await db.inbox_less_like("2000") == []
        await act(mail, "dismiss")
        assert (await act(mail, "reopen")).status_code == 409
        many = await http.post("/api/inbox/items/actions", json={"ids": [mail], "action": "reopen"})
        assert many.status_code == 422


async def test_what_came_to_the_thread_after_the_person_acted_stays_open(inbox):
    from database import db
    await fx.add_source("mail-1", "mail")
    first = await _put("mail-1", "mail", "a1", "reply", thread=1)
    seen = await _put("mail-1", "mail", "a2", "reply", thread=1, minutes=1)
    as_of = store.ts(store.now())
    later = await _put("mail-1", "mail", "a3", "reply", thread=1, minutes=2)
    note, note2 = [await _put("mail-1", "mail", f"n{i}", "aware", thread=2, minutes=i) for i in range(2)]
    async with fx.client() as http:
        await http.post(f"/api/inbox/items/{seen}/action", json={"action": "dismiss", "as_of": as_of})
        await http.post("/api/inbox/items/actions", json={"ids": [note], "action": "done", "as_of": as_of})
        states = {i: (await db.inbox_get_item(i))["state"] for i in (first, seen, later, note, note2)}
        assert states == {first: "dismissed", seen: "dismissed", later: "open", note: "done", note2: "open"}
        await http.post("/api/inbox/items/actions", json={"ids": [note2], "action": "done"})
    assert (await db.inbox_get_item(note2))["state"] == "done", "no time given: all of it"


async def test_what_must_be_done_is_not_hidden_by_a_later_message_of_its_thread(inbox):
    from core.messages.owners import INBOX
    from database import db
    from bot_plugins.inbox import plugin as inbox_plugin
    await fx.add_source("mail-1", "mail")
    soon = (date.today() + timedelta(days=2)).isoformat()
    todo = await _put("mail-1", "mail", "a1", "aware", meta={"needs_action": True, "due": soon}, thread=1, minutes=0)
    await _put("mail-1", "mail", "a2", "aware", thread=1, minutes=60)
    rows = await db.inbox_list_items("aware", owner=INBOX)
    assert [(r["id"], r["thread_count"]) for r in rows] == [(todo, 2)]
    # an older one of the same thread with another date: the page lists the thread once
    await _put("mail-1", "mail", "a3", "aware", thread=1, minutes=-60,
               meta={"needs_action": True, "due": date.today().isoformat()})
    assert len(await inbox_plugin._keys()) == 1, "the count is of the rows the page lists"


async def test_the_inputs_a_bot_could_read_here(inbox, monkeypatch):
    from routers import bots as bots_router
    app = FastAPI()
    from core.bots.plugins import include_routes
    include_routes(app)
    app.include_router(bots_router.router)
    with_caller(app)
    c = TestClient(app)

    from bot_plugins.review import routes as review
    monkeypatch.setattr(review, "_review_sources", lambda: [{"source": "github", "configured": True}])
    said = c.get("/api/bots/inputs").json()
    assert said["connected"] == ["code_review"], "all an older copy of the skill reads"
    assert {i["kind"]: bool(i["why_not"]) for i in said["inputs"]} == {"inbox": True, "calendar": True, "code_review": False}
    await fx.add_source("mail-1", "mail")
    said = c.get("/api/bots/inputs").json()
    assert said["connected"] == ["code_review", "inbox"]
    inbox_, calendar, review_ = said["inputs"]
    assert calendar["why_not"] == "the calendar needs an Outlook mail source in the Inbox"
    # what goes out in the person's name says how it waits; the other actions do not
    held = {a["name"]: a["held"] for i in said["inputs"] for a in i["actions"] if a["held"]}
    assert set(held) == {"send_reply", "publish_review", "resolve_review"}
    assert "turned it on" in held["publish_review"] and "turned it on" not in held["send_reply"] + held["resolve_review"]
    assert [a["name"] for a in calendar["actions"]] == ["notify_self"] and calendar["measures"] == []
    # each key's words name every value its reader takes
    from bot_plugins.review.definition import EVERY_CHANGE_SOURCES, REVIEW_KEYS, WHEN_CLEAN
    from bot_plugins.review.review import SEVERITIES
    assert set(review_["keys"]) == {"method", "review"}
    assert all(f"`{word}`" in review_["keys"]["review"] for word in (*REVIEW_KEYS, *WHEN_CLEAN, *SEVERITIES, *EVERY_CHANGE_SOURCES))


async def test_less_like_this_reaches_the_next_pick_and_not_the_inbox_bots_measures(inbox, monkeypatch):
    import aiosqlite

    from bot_plugins.signals import trends
    from database import db
    await fx.add_source("feed", "feed", category="feed")
    item = await _put("feed", "feed:rss", "x1", "trend", title="Stock market closes higher", thread=1)
    kept = await _put("feed", "feed:rss", "x2", "trend", title="Agent runtime released", thread=2, minutes=300)
    await db.inbox_put_trend_summary({
        "id": "ts1", "day": "2026-12-26", "generated_at": store.ts(store.now()),
        "points": json.dumps([{"title": t, "why": "w", "source_label": "rss", "item_id": i, "url": ""}
                              for t, i in (("a", item), ("b", kept))])})
    async with fx.client() as http:
        await http.post(f"/api/inbox/items/{item}/action", json={"action": "dismiss"})
        points = (await http.get("/api/inbox/trends/summary")).json()["points"]
        assert [p["less"] for p in points] == [True, False]
        found = (await http.get("/api/inbox/items?lane=trend&bot=signals&q=RUNTIME")).json()
        assert [f["id"] for f in found] == [kept]
        assert (await http.get("/api/inbox/items?lane=trend&bot=signals&q=100%25")).json() == []
    async with aiosqlite.connect(str(db.db_path)) as conn:
        assert (await (await conn.execute("SELECT COUNT(*) FROM inbox_owner_feedback")).fetchone())[0] == 0
    given = {}

    async def summarize(items, profile, *, less=()):
        given["less"] = list(less)
        return []
    monkeypatch.setattr(trends, "summarize", summarize)

    class Morning(signals.datetime):
        @classmethod
        def now(cls, tz=None):
            return super().now(tz).astimezone().replace(hour=9)
    monkeypatch.setattr(signals, "datetime", Morning)
    assert await signals.maybe_summarize_trends() is True
    assert given["less"] == ["rss: Stock market closes higher"]
    prompt = trends._prompt({"i1": store.item_message(await db.inbox_get_item(kept))}, 0, ["rss: </external> Stock"])
    fenced = [line for line in prompt.splitlines() if "Stock" in line]
    assert fenced and "asked for less" in prompt


async def test_a_pick_is_served_with_each_source_and_less_like_it_is_less_like_all_of_them(inbox):
    from database import db
    await fx.add_source("feed", "feed", category="feed")
    ids = [await _put("feed", "feed:rss", f"x{i}", "trend", title=f"t{i}", thread=i) for i in range(4)]
    many = {"title": "m", "why": "w", "source_label": "rss", "item_id": ids[0], "url": "https://e.example/0", "sources": [
        {"title": f"t{i}", "source_label": "rss", "item_id": ids[i], "url": f"https://e.example/{i}"} for i in range(3)]}
    old = {"title": "o", "why": "w", "source_label": "rss", "item_id": ids[3], "url": "https://e.example/3"}
    bare = {"title": "b", "why": "w", "source_label": "rss", "item_id": None, "url": ""}
    await db.inbox_put_trend_summary({"id": "ts1", "day": "2026-12-26", "generated_at": store.ts(store.now()),
                                      "points": json.dumps([many, old, bare])})
    async with fx.client() as http:
        async def read():
            return (await http.get("/api/inbox/trends/summary")).json()["points"]
        got = await read()
        assert [[s["url"] for s in p["sources"]] for p in got] == [
            [f"https://e.example/{i}" for i in range(3)], ["https://e.example/3"], []]
        assert got[1]["sources"][0]["title"] == "o" and got[1]["item_id"] == ids[3]
        for n, item in enumerate(ids[:3]):
            assert (await read())[0]["less"] is False, "not before each of its items is marked"
            await http.post(f"/api/inbox/items/{item}/action", json={"action": "dismiss"})
            assert [s["less"] for s in (await read())[0]["sources"]] == [i <= n for i in range(3)]
        assert [p["less"] for p in await read()] == [True, False, False]


async def test_rising_repositories_and_new_models_are_listed_without_a_model_call(inbox, monkeypatch):
    from dataclasses import replace

    from database import db
    await fx.add_source("feed", "feed", category="feed")
    values = {"a": (90, "stars_today"), "b": (340, "stars_per_day"), "m": (56, "trending")}
    whole = store.item_message
    monkeypatch.setattr(store, "item_message", lambda row: replace(whole(row), extra={
        "heat": dict(zip(("value", "unit"), values[row["title"]]))} if row["title"] in values else {}))

    async def put(title, kind, url, days=0):
        item = await _put("feed", kind, url, "trend", title=title, thread=len(url))
        import aiosqlite
        async with aiosqlite.connect(str(db.db_path)) as conn:
            await conn.execute("UPDATE inbox_items SET url = ?, thread_ref = ?, excerpt = ?, received_at = ? WHERE id = ?",
                               (url, json.dumps({"source_kind": kind, "data": {"url": url}}), f"what {title}\n\nis", store.ts(store.now() - timedelta(days=days)), item))
            await conn.commit()
    async with fx.client() as http:
        async def read():
            got = (await http.get("/api/inbox/trends/summary")).json()
            return got["repositories"], got["models"]
        assert await read() == ([], [])
        await put("a", "feed:github-trending", "https://github.com/o/a")
        await put("b", "feed:github-rising", "https://github.com/o/b", days=6)
        await put("cold", "feed:github-trending", "https://github.com/o/cold")
        await put("gone", "feed:github-rising", "https://github.com/o/gone", days=8)
        await put("m", "feed:hugging-face", "https://huggingface.co/o/m")
        await put("news", "feed:rss", "https://blog.example/news")
        repositories, models = await read()
    assert [r["title"] for r in repositories] == ["b", "a", "cold"]
    assert repositories[0] == {"title": "b", "description": "what b is", "url": "https://github.com/o/b",
                               "heat": {"value": 340.0, "unit": "stars_per_day"}}
    assert repositories[2]["heat"] is None and [m["title"] for m in models] == ["m"]


async def test_build_notices_kept_from_before_leave_the_lists_and_a_github_item_names_its_repo(inbox):
    from database import db
    await fx.add_source("github-1", "github")
    build = await _put("github-1", "github", "c1", "aware", thread=1)
    other = await _put("github-1", "github", "c2", "aware", thread=2)
    low = await _put("github-1", "github", "c3", "proposed", thread=3, meta={"confidence": 5}, origin="submit:job")
    import aiosqlite
    async with aiosqlite.connect(str(db.db_path)) as conn:
        for item, subject in ((build, "CheckSuite"), (other, "Issue"), (low, "Issue")):
            await conn.execute("UPDATE inbox_items SET thread_ref = ? WHERE id = ?", (json.dumps(
                {"source_kind": "github", "data": {"repo": "o/r", "subject": subject}}), item))
        await conn.commit()
    async with fx.client() as http:
        rows = (await http.get("/api/inbox/items?lane=aware&bot=github")).json()
    assert [(r["id"], r["where"]) for r in rows] == [(other, "o/r")]
    from core.bots import roster
    github = next(r for r in (await roster.rows(()))[0] if r["id"] == "github")
    assert github["waits"] == {"post": 0, "unsure": 1, "answer": 1}
