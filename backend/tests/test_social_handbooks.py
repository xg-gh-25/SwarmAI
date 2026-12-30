"""The handbooks of the Social Bot (bot_plugins/social/handbooks/<channel>/, design
docs/design/2026-12-31-social-bot.md, "A channel is a handbook"), read as files.

What is tested, for every handbook there is: it has all fields of the design; each limit, red line and
label carries a source and a day; each template can be written by alone, since a writer is given only
its own section; and what it says of a platform that is declared in code is what the code holds.
Methodology: each check is one function over the files, so a new channel is held to it without a new test.
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from pathlib import Path

import pytest

from bot_plugins.publishing.platforms import PLATFORMS
from bot_plugins.publishing.store import COUNTS

BOOKS = Path(__file__).resolve().parents[1] / "bot_plugins/social/handbooks"
FIELDS = {"names", "language", "kinds", "ways", "count", "limits", "ai_label", "links", "publish_url", "home_url", "numbers", "red_lines"}
#: the limits code asks for by name, and which a kind cannot do without
LIMITS, NEEDED = {"title_max", "body_max", "page_max", "text_max"}, {"posts": {"text_max"}, "pages": {"page_max"}}
PARTS = ("**When:**", "**Structure:**", "**Opens**", "**Ends**", "**Length:**", "**Fails when**", "**Example:**")


@pytest.fixture(params=sorted(p.name for p in BOOKS.iterdir() if p.is_dir()))
def folder(request) -> Path:
    return BOOKS / request.param


def _sourced(row: dict) -> bool:
    # a day ahead: where the person lives it may be tomorrow already
    return row["source"].startswith("https://") and date.fromisoformat(row["checked"]) <= date.today() + timedelta(days=1)


def _both(text: dict) -> bool:
    return set(text) == {"en", "zh"} and all(isinstance(t, str) and t.strip() for t in text.values())


def test_the_first_two_channels_are_there():
    assert {"x", "xiaohongshu"} <= {p.name for p in BOOKS.iterdir()}


def test_a_handbook_is_complete_and_every_rule_has_its_source_and_day(folder):
    book = json.loads((folder / "handbook.json").read_text("utf-8"))
    assert set(book) == FIELDS and _both(book["names"])
    assert set(book["kinds"]) <= {"pages", "posts", "film"} and set(book["ways"]) <= {"intent", "by_hand", "window"}
    assert book["kinds"] and "by_hand" in book["ways"]                 # what the person can always do
    assert book["count"] in ("each", "x") and book["links"] in ("none", "own")
    assert set(book["numbers"]) <= {*COUNTS, "cover_rate"}
    assert all(book[k].startswith("https://") for k in ("publish_url", "home_url"))
    assert isinstance(book["language"], str) and book["language"]
    assert set().union(*(NEEDED.get(k, set()) for k in book["kinds"])) <= set(book["limits"]) <= LIMITS
    for name, limit in book["limits"].items():
        assert set(limit) == {"value", "stops", "source", "checked"}, name
        assert type(limit["value"]) is int and limit["value"] > 0 and type(limit["stops"]) is bool and _sourced(limit), name
    label = book["ai_label"]
    assert set(label) == {"must", "say", "source", "checked"} and type(label["must"]) is bool and _both(label["say"]) and _sourced(label)
    assert book["red_lines"]
    for line in book["red_lines"]:
        assert set(line) == {"text", "source", "checked"} and _both(line["text"]) and _sourced(line), line


def test_what_a_handbook_says_is_what_the_checks_hold(folder):
    """The writer reads the handbook, the checks the declaration in code: one rule, not two."""
    if (platform := PLATFORMS.get(folder.name)) is None:
        pytest.skip("declared by its handbook alone")
    book = json.loads((folder / "handbook.json").read_text("utf-8"))
    assert {k: v["value"] for k, v in book["limits"].items()} == {k: getattr(platform, k) for k in book["limits"]}
    assert (book["names"], book["publish_url"], book["home_url"]) == (platform.names, platform.publish_url, platform.home_url)
    assert all(platform.ai_label in text for text in book["ai_label"]["say"].values())


def test_each_template_can_be_written_by_alone(folder):
    head, *rest = re.split(r"^## ", (folder / "templates.md").read_text("utf-8"), flags=re.M)
    ids = [t.split("\n", 1)[0] for t in rest]
    assert 3 <= len(ids) <= 5 and len(set(ids)) == len(ids)
    for name, text in zip(ids, rest):
        assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name), name            # a heading is the id and nothing else
        assert [p for p in PARTS if p not in text] == [], name
        assert re.search(r"^1\. ", text, re.M) and re.search(r"https?://", text.split("**Example:**")[1]), name


def test_the_guide_keeps_measured_and_believed_apart(folder):
    guide = (folder / "guide.md").read_text("utf-8")
    measured, believed = guide.find("**Measured"), guide.find("**Believed, not measured")
    assert 0 < measured < believed, "a guide says what is measured (or that nothing is), then what is only believed"
