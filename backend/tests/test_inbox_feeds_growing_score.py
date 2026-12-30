"""Feeds whose items qualify by a score that grows (``bot_plugins.signals.feeds.GROWING_SCORE``).

The pull tests drive the real path: config.yaml -> ``runner.pull_source`` -> the feed source
-> the fetcher -> the store. Only the HTTP hosts are faked, with an ``httpx`` transport that
answers from the request's own parameters, and the model triage, which changes nothing.
"""
from __future__ import annotations

import json
import re
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import yaml

from bot_plugins.signals import messages as signals
from core.messages import runner, store, triage
from bot_plugins.signals.feeds import ADAPTER_MAP, GROWING_SCORE, github_rising, github_trending, hacker_news, hugging_face
from core.messages.models import Lane, Message, ThreadRef, TriageResult
from core.messages.sources.base import SourceConfig
from bot_plugins.signals.source import AllFeedsSource
from jobs.models import DEFAULT_MEMBERS, Feed, FeedType, RawSignal
from tests import inbox_fakes as fx

NOW = datetime.now(timezone.utc)
HN = {"id": "hn", "name": "HN", "type": "hacker-news", "enabled": True,
      "config": {"keywords": ["model"], "min_score": 50, "max_stories": 15}}


def serve(monkeypatch, module, handler) -> list[httpx.Request]:
    """*module*'s HTTP client answers from *handler*; returns the requests it gets. Its clock
    stands at NOW: a repository's age is measured from there, however long the suite ran."""
    if hasattr(module, "datetime"):
        monkeypatch.setattr(module, "datetime", type("At", (datetime,), {"now": classmethod(lambda cls, tz=None: NOW)}))
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    @contextmanager
    def client(timeout=15, **kwargs):
        with httpx.Client(transport=httpx.MockTransport(handle), **kwargs) as c:
            yield c

    monkeypatch.setattr(module, "safe_client", client)
    return seen


# ── Hacker News through a real pull ──────────────────────────────────────────

class FakeHN:
    """The Algolia search: its filters and page size, in its own (relevance) order."""

    def __init__(self) -> None:
        self.stories: list[dict] = []

    def add(self, n: int, points: int, hours_ago: float, url: str = "") -> dict:
        self.stories.append({
            "objectID": str(n), "title": f"Story {n}", "url": url or f"https://news.example/{n}",
            "points": points, "num_comments": 3,
            "created_at_i": int((NOW - timedelta(hours=hours_ago)).timestamp())})
        return self.stories[-1]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        q = request.url.params
        low, since = re.fullmatch(r"points>=(\d+),created_at_i>=(\d+)", q["numericFilters"]).groups()
        hits = [s for s in self.stories if s["points"] >= int(low) and s["created_at_i"] >= int(since)]
        return httpx.Response(200, json={"hits": hits[:int(q["hitsPerPage"])]})


@pytest.fixture
async def inbox(tmp_path, monkeypatch):
    """An empty Inbox and a config.yaml; ``await inbox(feeds)`` writes it, pulls once and
    returns the stored items by URL."""
    import jobs.config_io
    import jobs.paths
    path = tmp_path / "config.yaml"
    monkeypatch.setattr(jobs.config_io, "CONFIG_FILE", path)
    monkeypatch.setattr(jobs.paths, "CONFIG_FILE", path)

    async def keep(candidates, context):
        return [TriageResult(id=c.id, lane=c.rule_lane, priority=2, reason="r", reply_expected=False)
                for c in candidates]

    monkeypatch.setattr(triage, "triage", keep)
    await fx.clear()

    async def pull(*feeds: dict) -> dict[str, dict]:
        from database import db
        path.write_text(yaml.safe_dump({"feeds": list(feeds)}), encoding="utf-8")
        if not await signals.sync_feed_source():
            return {}
        assert await runner.pull_source(await db.inbox_get_source(signals.FEED_SOURCE_ID)) == "ok"
        rows = await db._inbox_fetch(f"SELECT {', '.join(db.INBOX_ITEM_COLS)} FROM inbox_items", (), db.INBOX_ITEM_COLS)
        return {r["url"]: r for r in rows}

    yield pull
    await fx.clear()


async def test_a_story_that_becomes_hot_after_an_earlier_pull_is_taken(inbox, monkeypatch):
    hn = FakeHN()
    serve(monkeypatch, hacker_news, hn)
    hn.add(1, points=300, hours_ago=1)            # taken first: the cursor is now after story 2
    late = hn.add(2, points=5, hours_ago=30)
    assert set(await inbox(HN)) == {"https://news.example/1"}

    late["points"] = 800
    items = await inbox(HN)
    assert set(items) == {"https://news.example/1", "https://news.example/2"}
    # received when it was taken, so the day's trend pick (the last 24 hours) sees it
    from database import db
    recent = await db.inbox_items_since(Lane.TREND.value, store.ts(store.now() - timedelta(hours=24)))
    assert "https://news.example/2" in {r["url"] for r in recent}


async def test_a_dismissed_item_stays_dismissed_and_only_its_heat_rises(inbox, monkeypatch):
    from database import db
    hn = FakeHN()
    serve(monkeypatch, hacker_news, hn)
    story = hn.add(1, points=100, hours_ago=2)
    first = (await inbox(HN))["https://news.example/1"]
    assert store.item_message(first).extra["heat"] == {"value": 100, "unit": "points"}
    await db.inbox_update_item(first["id"], store.ts(store.now()), state="dismissed")
    before = await db.inbox_get_item(first["id"])

    story["points"], story["title"] = 900, "Another title"
    items = await inbox(HN)
    after = items["https://news.example/1"]
    assert len(items) == 1 and after["state"] == "dismissed"
    assert store.item_message(after).extra == {"heat": {"value": 900, "unit": "points"}}
    meta_before, meta_after = json.loads(before.pop("meta")), json.loads(after.pop("meta"))
    assert meta_before.pop("heat") and meta_after.pop("heat")
    assert (after, meta_after) == (before, meta_before)      # nothing else changed

    story["points"] = 60                                     # a lower heat is not taken over
    again = (await inbox(HN))["https://news.example/1"]
    assert store.item_message(again).extra["heat"]["value"] == 900


def test_hacker_news_keeps_the_stories_with_the_most_points(monkeypatch):
    hn = FakeHN()
    for n in range(1, 31):                                   # the newest, all low
        hn.add(n, points=50 + n % 5, hours_ago=n / 10)
    hn.add(99, points=1700, hours_ago=40)                    # old, last in the API's order
    serve(monkeypatch, hacker_news, hn)
    got = ADAPTER_MAP[FeedType.HACKER_NEWS](Feed(**HN), max_age_hours=48)
    assert len(got) == 15 and got[0].title == "Story 99"
    assert (got[0].heat, got[0].heat_unit) == (1700, "points")
    assert [s.heat for s in got] == sorted((s.heat for s in got), reverse=True)


@pytest.mark.parametrize("config, hours", [({}, 48), ({"window_hours": 72}, 72), ({"window_hours": 9999}, 168),
                                           ({"window_hours": "soon"}, 48)])
async def test_a_growing_feed_reads_its_whole_window_at_every_pull(config, hours):
    asked = []

    def fetch(feed, max_age_hours):
        asked.append(max_age_hours)
        return []

    src = AllFeedsSource(SourceConfig(id="feed", kind="feed", backend="feed",
                                      options={"feeds": [{**HN, "config": config}]}),
                         fetchers={FeedType.HACKER_NEWS: fetch})
    await src.pull(json.dumps({"hn": (NOW - timedelta(minutes=30)).isoformat()}))
    assert asked == [hours]


def test_only_the_scored_feeds_ignore_the_cursor():
    assert GROWING_SCORE == {FeedType.HACKER_NEWS, FeedType.GITHUB_TRENDING, FeedType.GITHUB_RISING,
                             FeedType.HUGGING_FACE}


# ── heat ─────────────────────────────────────────────────────────────────────

def _row(url: str, heat=None) -> dict:
    return store.message_to_item_row(signals.FEED_SOURCE_ID, Message(
        external_id=url, thread=ThreadRef("feed:x", {"url": url}), author_id="a", author_name="a",
        received_at=NOW, text="t", url=url, title="t", extra={} if heat is None else {"heat": heat}), Lane.TREND, None)


@pytest.mark.parametrize("first, second, kept", [
    (None, {"value": 10.5, "unit": "upvotes"}, {"value": 10.5, "unit": "upvotes"}),    # known without a heat
    ({"value": 10, "unit": "points"}, {"value": 11, "unit": "points"}, {"value": 11, "unit": "points"}),
    ({"value": 10, "unit": "points"}, {"value": 9, "unit": "points"}, {"value": 10, "unit": "points"}),
    # the same repository in two feeds: stars today and stars per day do not compare
    ({"value": 10, "unit": "stars_today"}, {"value": 900, "unit": "stars_per_day"}, {"value": 10, "unit": "stars_today"}),
    ({"value": 10, "unit": "points"}, None, {"value": 10, "unit": "points"}),
    (None, None, None),
])
async def test_a_repeat_keeps_the_higher_heat_of_one_unit(first, second, kept):
    from database import db
    await fx.clear()
    url = "https://github.com/acme/tool"
    item_id, inserted = (await db.inbox_insert_items([_row(url, first)]))[url]
    assert inserted
    assert (await db.inbox_insert_items([_row(url, second)]))[url] == (item_id, False)
    message = store.item_message(await db.inbox_get_item(item_id))
    assert message.extra == ({} if kept is None else {"heat": kept})
    await fx.clear()


@pytest.mark.parametrize("bad", [{"value": float("nan"), "unit": "points"}, {"value": float("inf"), "unit": "points"},
                                 {"value": True, "unit": "points"}, {"value": "9", "unit": "points"},
                                 {"value": 9, "unit": ""}, {"value": 9}, "hot"])
def test_a_heat_that_is_no_number_with_a_unit_is_not_stored(bad):
    assert "heat" not in json.loads(_row("https://e.example/1", bad)["meta"])


async def test_an_item_without_a_heat_carries_none():
    src = AllFeedsSource(
        SourceConfig(id="feed", kind="feed", backend="feed",
                     options={"feeds": [{"id": "blog", "name": "Blog", "type": "rss"}]}),
        fetchers={FeedType.RSS: lambda feed, max_age_hours: [RawSignal(
            title="Post", url="https://b.example/1", published=NOW)]})
    (message,) = (await src.pull(None)).messages
    assert "heat" not in message.extra and message.received_at == NOW


@pytest.mark.parametrize("period, heat, unit", [("today", 1234.0, "stars_today"), ("this week", None, "")])
def test_github_trending_heat_is_the_stars_of_today(monkeypatch, period, heat, unit):
    page = ('<article class="Box-row"><h2><a href="/acme/tool" class="Link">acme / tool</a></h2>'
            f'<span>1,234 stars {period}</span></article>')
    serve(monkeypatch, github_trending, lambda request: httpx.Response(200, text=page))
    (sig,) = github_trending.fetch_github_trending(Feed(id="t", name="T", type="github-trending"))
    assert (sig.heat, sig.heat_unit) == (heat, unit)


# ── GitHub Rising ────────────────────────────────────────────────────────────

def repo(slug: str, stars: int, days: float, **over) -> dict:
    """The fields of one search result the fetcher reads, as the API sends them."""
    return {"full_name": slug, "html_url": f"https://github.com/{slug}", "description": f"About {slug}",
            "stargazers_count": stars, "forks_count": stars // 10, "language": "Rust", "fork": False,
            "created_at": f"{NOW - timedelta(days=days):%Y-%m-%dT%H:%M:%SZ}", **over}


def rising(**config) -> Feed:
    return Feed(id="rising", name="Rising", type="github-rising", config=config)


def answer(*repos: dict, total: int | None = None) -> httpx.Response:
    return httpx.Response(200, json={"total_count": len(repos) if total is None else total,
                                     "incomplete_results": False, "items": list(repos)})


def test_rising_ranks_by_stars_per_day_and_says_the_facts(monkeypatch):
    seen = serve(monkeypatch, github_rising, lambda request: answer(
        repo("old/giant", 9000, 29.5), repo("new/rocket", 4000, 4.1), repo("today/spark", 500, 0.1, language=None)))
    got = github_rising.fetch_github_rising(rising(queries=["agent"], top_n=2))
    assert [s.title for s in got] == ["new/rocket", "today/spark"]     # 976 and 500 a day; 305 is cut
    rocket, spark = got
    assert rocket.url == "https://github.com/new/rocket" and rocket.heat_unit == "stars_per_day"
    assert rocket.heat == pytest.approx(4000 / 4.1, rel=0.01)
    assert rocket.summary == "About new/rocket\n4,000 stars · 976 stars a day · 4 days old · Rust"
    assert spark.heat == 500 and spark.summary.endswith("500 stars · 500 stars a day · 1 day old")
    q = seen[0].url.params
    assert str(seen[0].url).startswith("https://api.github.com/search/repositories?")
    assert q["q"] == f"agent created:>={NOW - timedelta(days=30):%Y-%m-%d} stars:>=300" and q["sort"] == "stars"
    assert "authorization" not in seen[0].headers


def test_rising_leaves_out_repositories_whose_stars_look_bought(monkeypatch):
    serve(monkeypatch, github_rising, lambda request: answer(
        repo("farm/links", 3147, 4, forks_count=5), repo("licence/only", 25661, 9, forks_count=733), repo("real/tool", 900, 9)))
    assert [s.title for s in github_rising.fetch_github_rising(rising(queries=["ai"]))] == ["licence/only", "real/tool"]


def test_rising_asks_again_for_the_newest_when_one_search_cannot_hold_all(monkeypatch):
    def handler(request):
        if f"created:>={NOW - timedelta(days=3):%Y-%m-%d}" in request.url.params["q"]:
            return answer(repo("day/old", 400, 1))
        return answer(repo("big/one", 3000, 30), total=250)

    seen = serve(monkeypatch, github_rising, handler)
    got = github_rising.fetch_github_rising(rising(queries=["model"]))
    assert [s.title for s in got] == ["day/old", "big/one"] and len(seen) == 2


def test_rising_stays_within_the_searches_of_one_minute(monkeypatch):
    seen = serve(monkeypatch, github_rising, lambda request: answer(repo("a/b", 900, 3), total=999))
    github_rising.fetch_github_rising(rising(queries=[f"w{i}" for i in range(8)]))
    assert len(seen) == github_rising.SEARCHES_PER_MINUTE


def test_one_failing_query_does_not_stop_the_others(monkeypatch):
    def handler(request):
        word = request.url.params["q"].split()[0]
        if word == "bad:":
            return httpx.Response(422, json={"message": "Validation Failed"})
        if word == "odd":
            return answer({"full_name": "no/stars"}, repo("not a slug", 900, 1), repo("ok/odd", 700, 7))
        return answer(repo(f"ok/{word}", 600, 3))

    serve(monkeypatch, github_rising, handler)
    got = github_rising.fetch_github_rising(rising(queries=["bad:", "odd", "llm"]))
    assert [s.title for s in got] == ["ok/llm", "ok/odd"]


@pytest.mark.parametrize("status", [403, 429])
def test_a_rate_limit_keeps_what_was_found_and_never_waits(monkeypatch, status):
    """A pull holds the Inbox's one pull lock: a wait here would hold up mail and Slack."""
    import time
    monkeypatch.setattr(time, "sleep", lambda s: pytest.fail("waited"))

    def handler(request):
        if request.url.params["q"].startswith("one "):
            return answer(repo("a/one", 900, 3))
        return httpx.Response(status, headers={"Retry-After": "60"})

    seen = serve(monkeypatch, github_rising, handler)
    got = github_rising.fetch_github_rising(rising(queries=["one", "two", "three"]))
    assert [s.title for s in got] == ["a/one"] and len(seen) == 2      # "three" is not asked
    seen = serve(monkeypatch, github_trending, handler=lambda request: httpx.Response(status))
    assert github_trending.fetch_github_trending(Feed(id="t", name="T", type="github-trending")) == [] and len(seen) == 1


def test_every_word_gets_its_turn_when_there_are_more_than_a_minute_allows(monkeypatch):
    seen = serve(monkeypatch, github_rising, lambda request: answer())
    words = [f"w{i}" for i in range(25)]
    for _ in range(60):                 # a word is left out of all 60 pulls once in 10**13
        before = len(seen)
        github_rising.fetch_github_rising(rising(queries=words))
        assert len(seen) - before == github_rising.SEARCHES_PER_MINUTE
    assert {r.url.params["q"].split()[0] for r in seen} == set(words)


def test_rising_without_words_asks_the_default_ones_and_an_empty_list_asks_nothing(monkeypatch):
    seen = serve(monkeypatch, github_rising, lambda request: answer())
    assert github_rising.fetch_github_rising(rising(queries=[])) == [] and not seen
    github_rising.fetch_github_rising(rising())
    assert [r.url.params["q"].split()[0] for r in seen] == list(DEFAULT_MEMBERS[FeedType.GITHUB_RISING])


# ── Hugging Face ─────────────────────────────────────────────────────────────

def model(model_id: str, score: float, tags=(), **over) -> dict:
    return {"id": model_id, "modelId": model_id, "likes": 1108, "trendingScore": score, "downloads": 14124,
            "tags": ["safetensors", *tags], "pipeline_tag": "text-generation",
            "createdAt": "2026-12-01T12:44:53.000Z", **over}


MODELS = [
    model("lab/small", 100),
    model("lab/big", 899),
    model("copier/big-GGUF", 700, ["gguf", "base_model:lab/big", "base_model:quantized:lab/big"]),
    model("copier/big-mini", 650, ["base_model:quantized:lab/big"]),
    model("lab/other-AWQ", 640), model("lab/third-4bit", 630, ["gptq"]),
    model("lab/voice", 300, ["gguf"]),                                      # its own weights, also as GGUF
    model("lab/tuned", 200, ["base_model:lab/big", "base_model:finetune:lab/big"]),
    model("../evil?x", 999), {"id": "lab/no-score"},
]
PAPERS = [
    {"paper": {"id": "2612.41291", "title": "A  Benchmark\nfor Agents", "summary": "We test agents.", "upvotes": 239}},
    {"paper": {"id": "2612.00001", "title": "Quiet", "summary": "s", "upvotes": 19}},
    {"paper": {"id": "2612.00002", "title": "Known", "summary": "s", "upvotes": 20}},
    {"title": "no paper"},
]


def hub(models=None, papers=None):
    def handler(request):
        assert request.url.host == "huggingface.co"
        if request.url.path == "/api/models":
            assert request.url.params["sort"] == "trendingScore"
            return models or httpx.Response(200, json=MODELS)
        assert request.url.path == "/api/daily_papers"
        return papers or httpx.Response(200, json=PAPERS)
    return handler


def hf(**config) -> Feed:
    return Feed(id="hf", name="HF", type="hugging-face", config=config)


def test_hugging_face_leaves_out_repackaged_models(monkeypatch):
    seen = serve(monkeypatch, hugging_face, hub())
    got = hugging_face.fetch_hugging_face(hf())
    assert [s.title for s in got] == ["lab/big", "lab/voice", "lab/tuned", "lab/small"]
    assert got[0].url == "https://huggingface.co/lab/big" and (got[0].heat, got[0].heat_unit) == (899, "trending")
    assert got[0].summary == ("Trending model: text-generation · 1,108 likes · 14,124 downloads · created 2026-12-01")
    assert [r.url.path for r in seen] == ["/api/models"]                    # papers only when asked for
    assert [s.title for s in hugging_face.fetch_hugging_face(hf(top_n=1))] == ["lab/big"]


def test_hugging_face_papers_need_their_upvotes(monkeypatch):
    serve(monkeypatch, hugging_face, hub())
    got = [s for s in hugging_face.fetch_hugging_face(hf(papers=True)) if s.heat_unit == "upvotes"]
    assert [(s.title, s.heat) for s in got] == [("A Benchmark for Agents", 239), ("Known", 20)]
    assert got[0].url == "https://huggingface.co/papers/2612.41291"
    assert got[0].summary == "Paper: 239 upvotes\nWe test agents."


@pytest.mark.parametrize("broken, units", [({"models": httpx.Response(429)}, {"upvotes"}),
                                           ({"papers": httpx.Response(500)}, {"trending"}),
                                           ({"papers": httpx.Response(200, text="<html>")}, {"trending"})])
def test_one_failing_hugging_face_list_keeps_the_other(monkeypatch, broken, units):
    serve(monkeypatch, hugging_face, hub(**broken))
    assert {s.heat_unit for s in hugging_face.fetch_hugging_face(hf(papers=True))} == units


# ── a new workspace, and the settings ────────────────────────────────────────

def test_a_new_workspace_watches_both_and_an_existing_config_is_kept(tmp_path):
    from bot_plugins.signals.feeds.config import parse_sources
    from core.swarm_workspace_manager import SwarmWorkspaceManager
    provision = SwarmWorkspaceManager()._provision_job_system
    path = tmp_path / "Services" / "swarm-jobs" / "config.yaml"
    provision(tmp_path)
    rows = {r["type"]: r for r in parse_sources(path)}
    assert rows["github-rising"]["members"] == list(DEFAULT_MEMBERS[FeedType.GITHUB_RISING])
    assert rows["github-rising"]["member_kind"] == "queries" and rows["hugging-face"]["member_kind"] is None
    feeds = {f["type"]: Feed(**f) for f in yaml.safe_load(path.read_text(encoding="utf-8"))["feeds"]}
    assert feeds["hugging-face"].enabled and feeds["github-rising"].enabled

    mine = "# mine\nfeeds:\n- {id: hn, name: HN, type: hacker-news, config: {max_stories: 5}}\n"
    path.write_text(mine, encoding="utf-8")
    provision(tmp_path)
    assert path.read_text(encoding="utf-8") == mine


async def test_a_feed_made_in_the_settings_keeps_its_first_words_when_one_is_added(inbox):
    await inbox()                               # an empty config.yaml
    async with fx.client() as http:
        for feed_id, kind in (("rising", "github-rising"), ("hn", "hacker-news"), ("hf", "hugging-face")):
            made = await http.post("/api/inbox/feeds", json={"id": feed_id, "name": feed_id, "type": kind})
            assert made.status_code == 200
        assert (await http.post("/api/inbox/feeds/rising/members", json={"value": "rust"})).status_code == 200
        rows = {r["id"]: r["members"] for r in (await http.get("/api/inbox/feeds")).json()["sources"]}
    assert rows == {"rising": [*DEFAULT_MEMBERS[FeedType.GITHUB_RISING], "rust"], "hn": ["AI", "LLM"], "hf": []}
