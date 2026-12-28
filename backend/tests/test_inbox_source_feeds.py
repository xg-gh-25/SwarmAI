"""Feed Inbox sources: one kind per ADAPTER_MAP fetcher, read only, cursor by publication time."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from core.inbox.models import SourceCategory, ThreadRef
from core.inbox.sources.base import SendFailed, SourceConfig
from core.inbox.sources.feeds import FEED_SOURCE_CLASSES, create
from core.inbox.feeds import ADAPTER_MAP
from jobs.models import RawSignal

NOW = datetime.now(timezone.utc)
FEED = {"id": "hn-ai", "name": "Hacker News AI", "type": "hacker-news", "config": {"keywords": ["agents"]}}


def _signals(feed, max_age_hours):
    _signals.calls.append((feed.id, max_age_hours))
    return [
        RawSignal(feed_id=feed.id, title="New agent OS", url="https://news.example/1", summary="s1",
                  published=NOW - timedelta(minutes=30), source="HN"),
        RawSignal(feed_id=feed.id, title="Same story again", url="https://news.example/1", published=NOW - timedelta(minutes=30)),
        RawSignal(feed_id=feed.id, title="Old", url="https://news.example/2", published=NOW - timedelta(hours=5)),
        RawSignal(feed_id=feed.id, title="No link", url="", published=NOW),
    ]


_signals.calls = []


def _source(feed=FEED):
    cfg = SourceConfig(id="feed-x", kind=f"feed:{feed['type']}", backend="feed", options={"feed": feed})
    src = create(cfg)
    src._fetcher = _signals
    return src


def test_every_adapter_map_fetcher_is_a_feed_kind():
    assert set(FEED_SOURCE_CLASSES) == {f"feed:{t.value}" for t in ADAPTER_MAP}
    for kind, cls in FEED_SOURCE_CLASSES.items():
        assert cls.category is SourceCategory.FEED
        assert cls.READ_TOOLS == frozenset({f"fetch:{kind.split(':', 1)[1]}"})


async def test_pull_wraps_the_fetcher_and_filters_by_cursor():
    _signals.calls.clear()
    result = await _source({**FEED, "id": "blog", "type": "rss"}).pull((NOW - timedelta(hours=1)).isoformat())
    assert [m.external_id for m in result.messages] == ["https://news.example/1"]  # deduped, old and link-less dropped
    m = result.messages[0]
    assert m.title == "New agent OS" and m.author_name == "HN" and m.thread == ThreadRef("feed:rss", {"url": m.url})
    assert _signals.calls == [("blog", 2)]  # the window follows the cursor
    assert result.cursor == m.received_at.isoformat()


async def test_feeds_are_read_only():
    src = _source()
    assert not await src.can_send()
    with pytest.raises(SendFailed):
        await src.reply(ThreadRef("feed:hacker-news", {"url": "https://news.example/1"}), "hi")
    assert await src.find_sent(ThreadRef("feed:hacker-news", {"url": "u"}), NOW, "hi") is None
    assert (await src.thread(ThreadRef("feed:hacker-news", {"url": "u"}))).target is None


async def test_feed_of_another_type_is_refused():
    cfg = SourceConfig(id="f", kind="feed:rss", backend="feed", options={"feed": FEED})
    with pytest.raises(Exception, match="not rss"):
        await create(cfg).pull(None)


# The store keeps ONE source row for every enabled feed: id and kind "feed", with the feeds
# of config.yaml in options["feeds"] (core/inbox/store.open_source). It must resolve to a
# registered source that pulls each feed with its own cursor.

from jobs.models import FeedType  # noqa: E402
from core.inbox.sources.base import create_source  # noqa: E402
from core.inbox.sources.feeds import AllFeedsSource  # noqa: E402

RSS = {"id": "blog", "name": "A blog", "type": "rss", "config": {"url": "https://blog.example/feed"}}
COMMUNITY = {"id": "gh-tier1", "name": "Community tier 1", "type": "github-community", "config": {}}


def _rss(feed, max_age_hours):
    return [RawSignal(feed_id=feed.id, title="Post", url="https://blog.example/p1", published=NOW - timedelta(minutes=5))]


def _broken(feed, max_age_hours):
    raise RuntimeError("feed host down")


def _all(feeds, fetchers):
    return AllFeedsSource(SourceConfig(id="feed", kind="feed", backend="feed", options={"feeds": feeds}), fetchers=fetchers)


def test_the_store_feed_row_resolves_to_a_registered_source():
    src = create_source(SourceConfig(id="feed", kind="feed", backend="feed", options={"feeds": []}))
    assert isinstance(src, AllFeedsSource) and src.category is SourceCategory.FEED


@pytest.mark.asyncio
async def test_all_feeds_pull_each_feed_with_its_own_cursor_and_label():
    _signals.calls.clear()
    src = _all([FEED, RSS, COMMUNITY], {FeedType.HACKER_NEWS: _signals, FeedType.RSS: _rss})
    result = await src.pull(None)
    labels = {m.url: m.extra["source_label"] for m in result.messages}
    assert labels == {"https://news.example/1": "Hacker News AI", "https://news.example/2": "Hacker News AI",
                      "https://blog.example/p1": "A blog"}
    import json
    cursors = json.loads(result.cursor)
    assert set(cursors) == {"hn-ai", "blog"}          # the community feed has no fetcher: skipped
    again = await src.pull(result.cursor)             # each feed resumes from its own cursor
    # the blog has nothing new; Hacker News is read whole again (tests of the growing scores)
    assert {m.extra["feed_id"] for m in again.messages} == {"hn-ai"}


@pytest.mark.asyncio
async def test_one_broken_feed_does_not_stop_the_others():
    src = _all([RSS, {**FEED, "id": "hn-broken"}], {FeedType.RSS: _rss, FeedType.HACKER_NEWS: _broken})
    result = await src.pull(None)
    assert [m.url for m in result.messages] == ["https://blog.example/p1"]
    import json
    assert set(json.loads(result.cursor)) == {"blog"}


def test_rss_item_with_an_overflowing_date_keeps_the_feed(monkeypatch):
    """A third-party pubDate with an absurd year raises OverflowError in the date parser;
    it costs that item its date, never the other items of the feed."""
    from core.inbox.feeds import rss
    from jobs.models import Feed
    xml = (b"<rss><channel><title>T</title>"
           b"<item><title>Bad</title><link>https://a.example/1</link>"
           b"<pubDate>Mon, 01 Jan 99999999999999999999999 00:00:00 +0000</pubDate></item>"
           b"<item><title>Good</title><link>https://a.example/2</link>"
           b"<pubDate>Tue, 10 Jun 2025 04:00:00 GMT</pubDate></item>"
           b"</channel></rss>")

    class _Resp:
        status_code = 200
        content = xml
        text = xml.decode()

        def raise_for_status(self):
            return None

    monkeypatch.setattr(rss, "safe_get", lambda *a, **k: _Resp())
    assert rss._parse_date("Mon, 01 Jan 99999999999999999999999 00:00:00 +0000") is None
    feed = Feed(id="f", name="F", type="rss", config={"urls": ["https://a.example/feed"]})
    titles = [s.title for s in rss.fetch_rss(feed, max_age_hours=24 * 365 * 100)]
    assert "Good" in titles


# A feed type can be removed from the product while a person's config.yaml still lists a
# feed of it. "eastmoney-market" and "web-search" were removed; the third is any other.
RETIRED_TYPES = ("eastmoney-market", "web-search", "a-type-removed-later")
SAVED_CONFIG = """\
# my own note, kept as I wrote it
feeds:
- {id: stocks, name: Stocks, type: eastmoney-market, tier: aggregate, enabled: true, config: {concept_keywords: [AI]}}
- {id: search, name: Search, type: web-search, tier: engineering, enabled: true, config: {queries: [agents]}}
- {id: later, name: Later, type: a-type-removed-later, tier: engineering, enabled: true}
- {id: blog, name: A blog, type: rss, tier: leaders, enabled: true, config: {urls: ["https://blog.example/feed"]}}
- {id: hn-ai, name: Hacker News AI, type: hacker-news, tier: aggregate, enabled: true, config: {keywords: [agents]}}
"""


@pytest.fixture
async def saved_config(tmp_path, monkeypatch):
    """A config.yaml on disk, read by every reader of the feeds; an empty Inbox database."""
    import jobs.config_io
    import jobs.paths
    from tests import inbox_fakes as fx
    path = tmp_path / "config.yaml"
    path.write_text(SAVED_CONFIG, encoding="utf-8")
    monkeypatch.setattr(jobs.config_io, "CONFIG_FILE", path)
    monkeypatch.setattr(jobs.paths, "CONFIG_FILE", path)
    await fx.clear()
    yield path
    await fx.clear()


async def test_a_saved_feed_of_a_removed_type_leaves_the_others_working(saved_config, monkeypatch):
    """The path of a real pull (config.yaml -> the store's feed row -> the source -> the
    fetchers): the retired feeds, listed first, fetch nothing and raise nothing; every other
    feed is pulled; the file is not rewritten."""
    import json
    from core.inbox import store
    from database import db
    assert not {t.value for t in FeedType} & set(RETIRED_TYPES)
    monkeypatch.setitem(ADAPTER_MAP, FeedType.RSS, _rss)
    monkeypatch.setitem(ADAPTER_MAP, FeedType.HACKER_NEWS, _signals)

    await store.sync_feed_source()
    source = await store.open_source(await db.inbox_get_source(store.FEED_SOURCE_ID))
    result = await source.pull(json.dumps({"stocks": NOW.isoformat()}))   # a cursor of before the removal

    assert {m.extra["feed_id"] for m in result.messages} == {"blog", "hn-ai"}
    assert {"blog", "hn-ai"} <= set(json.loads(result.cursor))
    assert saved_config.read_text(encoding="utf-8") == SAVED_CONFIG


async def test_the_feed_settings_list_a_removed_type_and_can_delete_it(saved_config):
    """GET lists every saved feed (a retired one without editable members) and writes
    nothing; deleting one retired feed keeps every other feed as it was."""
    import yaml
    from tests import inbox_fakes as fx
    before = yaml.safe_load(SAVED_CONFIG)["feeds"]
    async with fx.client() as http:
        got = (await http.get("/api/inbox/feeds")).json()["sources"]
        assert [(f["id"], f["type"], f["member_kind"]) for f in got] == [
            ("stocks", "eastmoney-market", None), ("search", "web-search", None),
            ("later", "a-type-removed-later", None), ("blog", "rss", "urls"), ("hn-ai", "hacker-news", "keywords")]
        assert (await http.get("/api/inbox/sources")).status_code == 200
        assert saved_config.read_text(encoding="utf-8") == SAVED_CONFIG
        for retired in RETIRED_TYPES:
            made = await http.post("/api/inbox/feeds", json={"id": "new", "name": "New", "type": retired})
            assert made.status_code == 422
        assert (await http.delete("/api/inbox/feeds/stocks")).json()["removed"] is True
    assert yaml.safe_load(saved_config.read_text(encoding="utf-8"))["feeds"] == before[1:]


def test_the_job_config_check_skips_a_removed_type():
    import yaml
    from jobs.scheduler import load_feeds
    assert [f.id for f in load_feeds(yaml.safe_load(SAVED_CONFIG))] == ["blog", "hn-ai"]


async def test_a_stored_item_of_a_removed_type_still_shows(saved_config):
    from core.inbox import store
    from core.inbox.models import Lane, Message
    from database import db
    from tests import inbox_fakes as fx
    url = "https://quote.eastmoney.com/301151.html"
    await store.sync_feed_source()
    await db.inbox_insert_items([store.message_to_item_row(store.FEED_SOURCE_ID, Message(
        external_id=url, thread=ThreadRef("feed:eastmoney-market", {"url": url}), author_id="s", author_name="s",
        received_at=NOW - timedelta(hours=2), text="Change: +5%", url=url, title="Some share +5%",
        extra={"feed_id": "stocks", "source_label": "Stocks"}), Lane.TREND, None)])
    async with fx.client() as http:
        items = (await http.get("/api/inbox/items?lane=trend&bot=signals")).json()
        assert [(i["source_kind"], i["url"], i["state"]) for i in items] == [("feed:eastmoney-market", url, "open")]
        assert "Some share +5%" in items[0]["ask"] + items[0]["excerpt"]
        target = await http.get(f"/api/inbox/items/{items[0]['id']}/target")
        assert target.status_code < 500
