"""Which Bot a source belongs to (core/inbox/owners.py): the Inbox Bot's channels, GitHub and
the feeds are apart in every list, count and wake (docs/design/2026-12-27-bots-redesign.md).

Methodology: one source of each kind with items in every lane, stored as a pull stores
them; every read is asked for each owner. What must hold: an item is in exactly one Bot,
the three together are what the reads without an owner give (nothing of the past is lost),
the Inbox Bot's input never sees GitHub or a feed, and the SQL rule and ``owner_of`` agree
on kinds that only look alike. The roster's channel Bots come from the same rows. No
network, no model.
"""
from __future__ import annotations

from dataclasses import replace

import pytest

from core.bots import roster
from core.inbox import bot_input, connect, owners, runner, store
from core.inbox.models import ItemState, Lane, SourceCategory
from tests import inbox_fakes as fx

SOURCES = {"slack-1": "slack", "mail-1": "mail", "github-1": "github", "feed": "feed"}
KINDS = {"slack-1": "slack", "mail-1": "mail", "github-1": "github", "feed": "feed:rss"}


async def _item(source_id: str, ext: str, lane: str, thread: int, origin: str = "pull") -> str:
    from database import db
    row = store.message_to_item_row(source_id, fx.msg(ext, thread=thread), Lane(lane), None,
                                    state=ItemState("open"))
    row = {**row, "source_kind": KINDS[source_id], "origin": origin, "received_at": store.ts(store.now())}
    stored = await db.inbox_insert_items([row])
    return stored[ext][0]


@pytest.fixture
async def world(monkeypatch):
    await fx.clear()
    fx.install(fx.FakeSource())

    async def feeds_as_they_are():
        return 1
    monkeypatch.setattr(store, "sync_feed_source", feeds_as_they_are)
    for sid, kind in SOURCES.items():
        await fx.add_source(sid, kind, category="feed" if kind == "feed" else "conversation")
    ids = {}
    n = 0
    for sid in SOURCES:
        for lane in ("reply", "proposed", "aware", "trend"):
            n += 1
            ids[(sid, lane)] = await _item(sid, f"e{n}", lane, n,
                                           "submit:job" if lane == "proposed" else "pull")
    return ids


def test_the_rule_and_its_sql_agree_on_every_kind():
    import sqlite3
    kinds = ["slack", "mail", "github", "github:issue", "githubx", "feed", "feed:rss", "feeder",
             "FEED", "", "x:github", "_eed:rss"]
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE t (source_kind TEXT NOT NULL)")
    conn.executemany("INSERT INTO t VALUES (?)", [(k,) for k in kinds])
    seen = []
    for owner in owners.OWNERS:
        condition, params = owners.where(owner)
        got = {k for (k,) in conn.execute(f"SELECT source_kind FROM t WHERE {condition}", params)}
        assert got == {k for k in kinds if owners.owner_of(k) == owner}, owner
        seen += got
    assert sorted(seen) == sorted(kinds), "each kind has exactly one owner"
    with pytest.raises(ValueError):
        owners.where("someone")


async def test_every_item_is_in_exactly_one_bot_and_the_three_are_everything(world):
    from database import db
    for lane in ("reply", "proposed", "aware", "trend"):
        everything = [r["id"] for r in await db.inbox_list_items(lane)]
        parts = [r["id"] for o in owners.OWNERS for r in await db.inbox_list_items(lane, owner=o)]
        assert sorted(parts) == sorted(everything) and len(everything) == 4
    whole = await store.counts()
    each = [await store.counts(o) for o in owners.OWNERS]
    for key in ("reply", "proposed", "aware", "trend", "sends_need_you", "skipped"):
        assert whole[key] == sum(c[key] for c in each), key
    assert [c["reply"] for c in each] == [2, 1, 1]


async def test_the_reads_of_the_page_take_a_bot_and_say_whose_each_item_is(world):
    async with fx.client() as http:
        rows = (await http.get("/api/inbox/items?lane=aware&bot=github")).json()
        assert [(r["source_id"], r["bot"]) for r in rows] == [("github-1", "github")]
        assert (await http.get("/api/inbox/counts?bot=signals")).json()["trend"] == 1
        assert (await http.get("/api/inbox/counts?bot=nobody")).status_code == 422
        bots = {s["id"]: s["bot"] for s in (await http.get("/api/inbox/sources")).json()}
        assert bots == {"slack-1": "inbox", "mail-1": "inbox", "github-1": "github", "feed": "signals"}


async def test_the_sent_page_of_a_bot_holds_its_own_sends(world):
    from database import db
    for sid in ("slack-1", "github-1"):
        await db.inbox_insert_send(_send_row(db, sid, world))
    async with fx.client() as http:
        got = {b: [s["id"] for s in (await http.get(f"/api/inbox/sends?bot={b}")).json()["sent"]]
               for b in owners.OWNERS}
        total = (await http.get("/api/inbox/sends?bot=github")).json()["total_7d"]
    assert got == {"inbox": ["send-slack-1"], "github": ["send-github-1"], "signals": []} and total == 1


def _send_row(db, sid, world) -> dict:
    values = {"id": f"send-{sid}", "item_id": world[(sid, "reply")], "source_id": sid,
              "status": "sent", "origin": "click", "text": "t", "external_msg_id": f"m-{sid}",
              "created_at": store.ts(store.now()), "updated_at": store.ts(store.now()),
              "sent_at": store.ts(store.now()), "target": "{}", "target_sha": "", "url": "", "error": ""}
    return {c: values.get(c) for c in db.INBOX_SEND_COLS}


async def test_the_inbox_bots_input_reads_only_its_own_channels(world):
    adapter = bot_input.InboxAdapter()
    threads, _cursor = await adapter.pending("inbox", None)
    assert {t.facts["source"] for t in threads} == {"slack-1", "mail-1"}
    assert await adapter.outstanding("inbox", None) == 4
    assert len(await adapter.must_handle(10)) == 2, "GitHub's reply is not in the morning message"
    from database import db
    assert {s for s, _k in await db.inbox_reply_threads(owners.INBOX)} == {"slack-1", "mail-1"}


@pytest.mark.parametrize("kind, told", [("slack", True), ("github", False)])
async def test_only_an_inbox_channels_pull_reaches_the_inbox_bot(world, monkeypatch, kind, told):
    from core.bots import triggers
    from core.inbox import open_loops
    from database import db
    checks, handed = [], []

    async def hand_off(sid, me, own, others):
        handed.append(bool(own))
        return 0
    monkeypatch.setattr(triggers, "check_now", checks.append)
    monkeypatch.setattr(open_loops, "hand_off", hand_off)

    async def no_triage(*a, **k):
        return 0
    monkeypatch.setattr(runner, "_triage", no_triage)
    row = await db.inbox_get_source(f"{kind}-1")
    got = await runner.ingest(row, fx.ME, SourceCategory.CONVERSATION, [fx.msg("new", thread=77),
                                                                          fx.msg("mine", thread=77, author="U_ME")])
    assert got["stored"] == 1
    # another Bot's source tells only that someone wrote, never what the person wrote
    assert (checks == ["inbox"], handed) == (told, [told])


async def test_the_inbox_bot_is_made_for_a_work_channel_only(monkeypatch):
    made = []

    async def seed():
        made.append(1)
    monkeypatch.setattr(connect, "seed_inbox_bot", seed)
    await fx.clear()
    await fx.add_source("github-1", "github")
    await connect.seed_if_connected()
    assert made == []
    await fx.add_source("mail-1", "mail")
    await connect.seed_if_connected()
    assert made == [1]


async def test_the_days_pick_is_made_from_the_feeds_only(world, monkeypatch):
    from core.inbox import trends
    given = []

    async def summarize(items, profile):
        given.extend(m.external_id for m in items)
        return []
    monkeypatch.setattr(trends, "summarize", summarize)

    class Morning(runner.datetime):
        @classmethod
        def now(cls, tz=None):
            return super().now(tz).astimezone().replace(hour=9)
    monkeypatch.setattr(runner, "datetime", Morning)
    from database import db
    assert await runner.maybe_summarize_trends() is True
    feed = await db.inbox_get_item(world[("feed", "trend")])
    assert given == [feed["external_id"]]


async def test_the_roster_lists_a_channel_bot_per_connected_source_and_never_counts_it(world):
    from database import db
    stamp = store.ts(store.now())
    await db.inbox_update_source("github-1", stamp, health="auth_failed", fix="gh auth login",
                                 last_error="401")
    got = {r["id"]: r for r in await roster.channel_bots()}
    assert list(got) == ["github", "signals"]
    github, signals = got["github"], got["signals"]
    assert (github["status"], github["status_params"]["sources"][0]["fix"]) == ("offline", "gh auth login")
    assert (github["waiting"], github["fresh"], signals["waiting"]) == (2, 1, 0)
    assert {r["attention_count"] for r in got.values()} == {0}
    assert signals["status"] == "connecting"
    await db.inbox_update_source("feed", stamp, last_pull_at=stamp)
    assert (await roster.channel_bots())[1]["status"] == "online"
    await db.inbox_update_source("feed", stamp, enabled=0)
    assert (await roster.channel_bots())[1]["status"] == "paused"
    await fx.clear()
    assert await roster.channel_bots() == [], "nothing connected: no channel Bot"


async def test_the_inbox_bots_figures_and_its_calendar_leave_the_other_bots_out(world, monkeypatch):
    from core.inbox import feedback
    from core.inbox.calendar_input import CalendarAdapter
    from database import db
    for sid in ("slack-1", "github-1"):         # the person answered a thread told only to know
        await feedback.record(await db.inbox_get_item(world[(sid, "aware")]), "replied", origin="elsewhere")
    assert (await bot_input.InboxAdapter().measures("inbox"))["misrouted"] == 1

    async def samples(since):
        return [{"source_id": "slack-1", "stored_s": 10.0, "draft_s": None},
                {"source_id": "github-1", "stored_s": 9000.0, "draft_s": None}]
    monkeypatch.setattr(db, "inbox_latency_samples", samples)
    assert (await store.latency_overall())["stored_p90_s"] == 10
    _authors, keys = await CalendarAdapter._waiting()
    assert {source for source, _key in keys} == {"slack-1", "mail-1"}


async def test_a_channel_added_makes_the_inbox_bot_only_when_it_is_its_own(world, monkeypatch):
    made = []

    async def seed():
        made.append(1)
    monkeypatch.setattr(connect, "seed_inbox_bot", seed)
    monkeypatch.setattr(runner, "wake", lambda: None)
    base_kinds = {"github": 0, "mail": 1}
    for kind, expected in base_kinds.items():
        source = fx.FakeSource(me=replace(fx.ME, ids=frozenset({f"someone-{kind}"})))
        fx.install(source, kind)
        await connect.add(kind, "other", {}, {})
        assert len(made) == expected, kind


async def test_the_page_offers_the_inbox_for_a_work_channel_only(monkeypatch):
    from routers import bots as bots_router
    await fx.clear()
    await fx.add_source("github-1", "github")
    assert "inbox" not in await bots_router._ready_kinds()
    await fx.add_source("slack-1", "slack")
    assert "inbox" in await bots_router._ready_kinds()
    assert await bots_router._reply_threads() == frozenset()
    await _item("slack-1", "e1", "reply", 1)
    await _item("github-1", "e2", "reply", 2)
    assert len(await bots_router._reply_threads()) == 1


def test_the_sources_page_says_a_work_channel_only_feeds_the_inbox_bot():
    from core.bots.input_sources import input_map
    rows = [{"id": "slack-1", "kind": "slack"}, {"id": "github-1", "kind": "github"}, {"id": "feed", "kind": "feed"}]
    got = {s["id"]: s for s in input_map(rows, {"inbox": ["inbox"]})["sources"]}
    assert got["slack-1"]["bots"] == ["inbox"] and got["github-1"] == {"id": "github-1", "serves": [], "bots": []}
    assert got["feed"]["serves"] == []
