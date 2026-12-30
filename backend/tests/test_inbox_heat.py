"""What is chosen by heat (core/messages/heat.py): compared inside one unit only, every feed its
fair share, the two lists of the External Signals page, and all of it with no heat at all."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from bot_plugins.signals import rising
from core.messages import heat
from core.messages.models import Message, ThreadRef

NOW = datetime.now(timezone.utc)


def item(eid: str, kind: str, value=None, unit: str = "points", *, url: str = "", hours: float = 1,
         author: str = "feed") -> Message:
    return Message(external_id=eid, thread=ThreadRef(kind, {"id": eid}), author_id=author, author_name=author,
                   received_at=NOW - timedelta(hours=hours), text="", title=eid, url=url,
                   extra={} if value is None else {"heat": {"value": value, "unit": unit}})


def ids(items) -> list[str]:
    return [m.external_id for m in items]


@pytest.mark.parametrize("value, unit, words", [
    (812, "points", "812 points"), (340.4, "stars_per_day", "340 stars a day"), (2.5, "stars_per_day", "2.5 stars a day"),
    (3.0, "upvotes", "3 upvotes"), (1284, "stars_today", "1,284 stars today"), (56, "trending", "56 trending score")])
def test_heat_in_words(value, unit, words):
    assert heat.heat_of(item("a", "feed:x", value, unit)).words() == words


@pytest.mark.parametrize("extra", [{}, {"heat": None}, {"heat": 5}, {"heat": {"value": "9", "unit": "points"}},
                                   {"heat": {"value": True, "unit": "points"}}, {"heat": {"value": float("nan"), "unit": "points"}},
                                   {"heat": {"value": 0, "unit": "points"}}, {"heat": {"value": 5, "unit": "volts"}},
                                   {"heat": {"value": 5, "unit": ["points"]}}, {"heat": {"value": 5}}])
def test_what_is_no_heat_is_none(extra):
    assert heat.heat_of(Message("a", ThreadRef("feed:x", {}), "", "", NOW, "", extra=extra)) is None


def test_units_take_turns_and_items_without_a_heat_come_last_newest_first():
    got = heat.hottest_first([item("old", "f", hours=9), item("new", "f", hours=2), item("p1", "f", 900),
                              item("p2", "f", 800), item("s1", "f", 5, "stars_today"), item("p3", "f", 700)])
    assert ids(got) == ["p1", "s1", "p2", "p3", "new", "old"]


def test_two_rss_feeds_are_two_feeds_and_a_list_with_many_platforms_is_one():
    items = [item(f"a{i}", "feed:rss", author="A") for i in range(9)] + [item("b", "feed:rss", author="B", hours=9)]
    items += [item(f"t{i}", "feed:trending", author=f"platform {i}") for i in range(9)]
    got = ids(heat.fair_share(items, 5))
    assert "b" in got and len([i for i in got if i[0] == "a"]) == 2 and len([i for i in got if i[0] == "t"]) == 2


def test_a_repository_is_listed_once_whoever_found_it():
    new, trending = rising.REPOSITORY_KINDS
    got = rising.repositories([
        item("r1", new, 340, "stars_per_day", url="https://github.com/Acme/Kit"),
        item("r2", new, 500, "stars_per_day", url="https://github.com/acme/other"),
        item("t1", trending, 90, "stars_today", url="https://github.com/acme/kit/"),
        item("t2", trending, 40, "stars_today", url="https://github.com/acme/third"),
        item("t3", trending, url="https://github.com/acme/cold"),
        item("hn", "feed:hacker-news", 999, url="https://github.com/acme/elsewhere")])
    assert ids(got) == ["r2", "t1", "t2", "t3"]


def test_the_lists_hold_eight_and_models_are_models():
    hf = "https://huggingface.co/"
    got = rising.models([item(f"m{i}", "feed:hugging-face", i + 1, "trending", url=f"{hf}org/m{i}") for i in range(10)]
                      + [item("paper", "feed:hugging-face", 99, "upvotes", url=f"{hf}papers/2612.01234"),
                         item("arxiv", "feed:hugging-face", 98, "upvotes", url="https://arxiv.org/abs/2612.01234")])
    assert ids(got) == [f"m{i}" for i in range(9, 1, -1)]


def test_no_heat_anywhere_is_newest_first():
    kind = rising.REPOSITORY_KINDS[1]
    items = [item(f"r{i}", kind, url=f"https://github.com/o/r{i}", hours=i + 1) for i in range(3)]
    assert ids(rising.repositories(items[::-1])) == ids(heat.fair_share(items[::-1], 9)) == ["r0", "r1", "r2"]
    assert rising.repositories([]) == rising.models([]) == heat.fair_share([], 5) == []
