"""Inbox daily trend summary (design 2026-11-20-inbox §6.5, 2026-12-27-bots-redesign): 3-5
points, each citing 1-5 items that were passed in, over the last 24 hours only; what the
model reads is every feed's hottest items in fair shares."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import pytest

from core.messages.models import Message, ThreadRef
from bot_plugins.signals.trends import SummaryRejected, summarize
from tests.inbox_model_fake import FakeBedrock, tool_reply

NOW = datetime.now(timezone.utc)


def item(eid: str, hours: float = 1, kind: str = "feed:rss", **kw) -> Message:
    return Message(external_id=eid, thread=ThreadRef(kind, {"id": eid}), author_id="feed",
                   author_name="feed", received_at=NOW - timedelta(hours=hours),
                   text=f"body of {eid}", title=f"Title {eid}", url=f"https://news.example.org/{eid}", **kw)


def shown_ids(call: dict) -> dict[str, str]:
    """What the model was shown: an item's own id (its title here) -> its short id in this call."""
    text = "".join(part["text"] for part in call["messages"][0]["content"])
    return {own: short for short, own in re.findall(r"^id: (i\d+)$.*?^title: Title (\S+)$", text, re.M | re.S)}


def answer(picks: list[tuple[list[str], str, str]]):
    """A model that cites items by the short ids it was shown (an unknown one as it is)."""
    def reply(call: dict) -> dict:
        ids = shown_ids(call)
        return tool_reply({"points": [{"items": [ids.get(c, c) for c in cited], "title": title, "why": why}
                                      for cited, title, why in picks]})
    return reply


def points(*ids):
    """One point per entry: an id, or a tuple of the ids it cites."""
    cited = [[i] if isinstance(i, str) else list(i) for i in ids]
    return answer([(c, f"T {c[0]}", f"why {c[0]}") for c in cited])


def hot(value, unit: str = "points") -> dict:
    return {"extra": {"heat": {"value": value, "unit": unit}}}


def cites(out) -> list[list[str]]:
    return [[s.external_id for s in p.sources] for p in out]


async def test_summarize_returns_3_to_5_points_referencing_real_items(monkeypatch):
    items = [item(f"e{i}") for i in range(6)] + [item("old", hours=30)]
    items[0] = item("e0", extra={"source_label": "GitHub Trending"})
    fake = FakeBedrock(monkeypatch, points("e2", "e0", "e2", "e5", "e1"))
    out = await summarize(items, "I build agent runtimes.")
    assert cites(out) == [["e2"], ["e0"], ["e5"], ["e1"]]      # the repeat is dropped
    assert {s.source_label for p in out for s in p.sources} == {"GitHub Trending", "rss"}
    assert all(p.why and p.title for p in out)
    enum = fake.tool_config["tools"][0]["toolSpec"]["inputSchema"]["json"]["properties"]["points"]["items"]["properties"]["items"]["items"]["enum"]
    ids = shown_ids(fake.calls[0])
    assert set(ids) == {f"e{i}" for i in range(6)} and set(enum) == set(ids.values())
    assert fake.calls[0]["feature"] == "inbox.trends"
    assert "body of e3" not in fake.system and "I build agent runtimes." in fake.system


async def test_summarize_keeps_at_most_five_points(monkeypatch):
    FakeBedrock(monkeypatch, points(*[f"e{i}" for i in range(7)]))
    out = await summarize([item(f"e{i}") for i in range(7)], "")
    assert len(out) == 5


@pytest.mark.parametrize("ids", [("e0", "e1", "nope"), ("e0", "e1", ("e2", "nope")), ("e0", "e0", "e1")],
                         ids=["unknown", "unknown-beside-a-known-one", "too-few"])
async def test_summarize_rejects_unknown_item(monkeypatch, ids):
    FakeBedrock(monkeypatch, points(*ids))
    with pytest.raises(SummaryRejected):
        await summarize([item(f"e{i}") for i in range(4)], "")


async def test_summarize_without_recent_items_makes_no_call(monkeypatch):
    fake = FakeBedrock(monkeypatch, points("x"))
    assert await summarize([item("old", hours=25)], "") == []
    assert await summarize([], "") == []
    assert fake.calls == []


async def test_summarize_drops_points_without_a_why(monkeypatch):
    FakeBedrock(monkeypatch, answer([(["e0"], "T", "  "), *[([f"e{i}"], "T", "matters") for i in (1, 2, 3)]]))
    out = await summarize([item(f"e{i}") for i in range(4)], "")
    assert cites(out) == [["e1"], ["e2"], ["e3"]]


async def test_one_point_names_a_movement_and_cites_each_item_that_shows_it(monkeypatch):
    fake = FakeBedrock(monkeypatch, points(("e3", "e0", "e3", "e1"), ("e1", "e4"), "e5", ("e3", "e0")))
    out = await summarize([item(f"e{i}") for i in range(7)], "")
    # an item counts for the first point that cites it; a point left with none is no point
    assert cites(out) == [["e3", "e0", "e1"], ["e4"], ["e5"]]
    assert [s.title for s in out[0].sources] == ["Title e3", "Title e0", "Title e1"]
    assert "same movement in several places" in " ".join(fake.system.split())


async def test_a_point_cites_at_most_five_items(monkeypatch):
    FakeBedrock(monkeypatch, points(tuple(f"e{i}" for i in range(7)), "e5", "e6"))
    assert cites(await summarize([item(f"e{i}") for i in range(8)], "")) == [[f"e{i}" for i in range(5)], ["e5"], ["e6"]]


async def test_a_quiet_day_that_is_all_one_movement_is_one_point(monkeypatch):
    FakeBedrock(monkeypatch, points(("e0", "e1", "e2")))
    assert cites(await summarize([item(f"e{i}") for i in range(3)], "")) == [["e0", "e1", "e2"]]


async def test_a_loud_feed_leaves_every_other_feed_its_hottest_items(monkeypatch):
    loud = [item(f"loud{i}", hours=0.5, kind="feed:trending") for i in range(300)]
    hn = [item(f"hn{i}", hours=20, kind="feed:hacker-news", **hot(i + 1)) for i in range(60)]
    blog = [item(f"blog{i}", hours=22) for i in range(3)]
    repos = [item(f"repo{i}", hours=23, kind="feed:github-rising", **hot(i + 1, "stars_per_day")) for i in range(37)]
    fake = FakeBedrock(monkeypatch, points("hn59", "blog0", "repo36"))
    await summarize([*loud, *hn, *blog, *repos], "")
    shown = list(shown_ids(fake.calls[0]))
    of = lambda name: [i for i in shown if i.startswith(name)]  # noqa: E731
    assert len(shown) == 200 and len(of("blog")) == 3 and len(of("repo")) == 37
    assert len(of("hn")) == 60 and len(of("loud")) == 100, "what the small feeds leave is shared by the others"
    assert of("hn")[0] == "hn59" and of("repo")[0] == "repo36", "hottest first"
    assert "(200 more items of the same day are not shown" in fake.user_turn
    assert "heat: 60 points" in fake.user_turn and "heat: 37 stars a day" in fake.user_turn


async def test_a_feed_with_more_than_its_share_is_cut_at_its_coldest(monkeypatch):
    many = [item(f"{k}{i}", kind=f"feed:{k}", **hot(i + 1)) for k in ("a", "b") for i in range(150)]
    fake = FakeBedrock(monkeypatch, points("a149", "b149", "a148"))
    await summarize(many, "")
    for k in ("a", "b"):
        assert f"title: Title {k}50\n" in fake.user_turn and f"title: Title {k}49\n" not in fake.user_turn


async def test_the_model_is_told_which_rss_feed_an_item_is_from(monkeypatch):
    from dataclasses import replace
    fake = FakeBedrock(monkeypatch, points("e0", "e1", "e2"))
    await summarize([replace(item(f"e{i}"), author_name=f"Blog {i}") for i in range(3)], "")
    assert "from: Blog 0\n" in fake.user_turn and "heat:" not in fake.user_turn


async def test_the_model_never_copies_a_web_address_back(monkeypatch):
    # measured on a real day: the model wrote "&" for the "&amp;" of an address used as id,
    # and the whole answer was refused, three times out of three
    from dataclasses import replace
    urls = [f"https://news.example.org/topic?id={i}&amp;name=%E7%89%B9" for i in range(3)]
    fake = FakeBedrock(monkeypatch, points("e0", "e1", "e2"))
    out = await summarize([replace(item(f"e{i}"), external_id=u) for i, u in enumerate(urls)], "")
    assert cites(out) == [[u] for u in urls]
    schema = fake.tool_config["tools"][0]["toolSpec"]["inputSchema"]["json"]
    assert "example.org" not in str(schema)
