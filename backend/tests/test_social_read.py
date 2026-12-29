"""Numbers and comments out of a data page's JSON (core/social/read.py).

What is tested: numbers in every form the platform writes them, what is missing stays None,
notes are found at any depth and under either spelling of a field, a list that is no list of
notes gives nothing, and a found note goes to the right one of two with the same title.

Method: made-up payloads; no page was seen signed in. No browser, no file.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from core.social import read

ZONE = timezone(timedelta(hours=8))
URL = "https://creator.example/api/list"


def pay(body, url=URL):
    return [{"url": url, "body": body}]


@pytest.mark.parametrize("raw,want", [
    (0, 0), (12, 12), (12.6, 13), ("12", 12), ("1,234", 1234), ("1,234,567", 1234567), ("1 234", 1234),
    ("1.2万", 12000), ("1.2w", 12000), ("3千", 3000), ("2.5k", 2500), ("1.05亿", 105000000), ("999+", 999),
    (" １２ ", 12), ("1.2 万+", 12000),
    (None, None), ("", None), ("-", None), ("--", None), ("1,2", None), ("<10", None), ("12 likes", None),
    (True, None), (-3, None), ("-3", None), (float("nan"), None), (float("inf"), None), (10**400, None),
    ([], None), ({}, None)])
def test_a_number_is_read_as_written_and_nothing_is_guessed(raw, want):
    assert read.number(raw) == want


@pytest.mark.parametrize("raw,want", [
    ("12.3%", 0.123), ("12.3", 0.123), (12.3, 0.123), ("0.5%", 0.005), ("", None), ("120%", None), (None, None)])
def test_a_rate_is_a_share_of_one(raw, want):
    assert read.rate(raw) == want


ANALYZE = {"code": 0, "data": {"note_infos": [
    {"id": "n1", "title": "One claim", "post_time": 1798345200000, "imp_count": "1.2万", "read_count": "1,640",
     "coverClickRate": "13.7%", "like_count": 31, "fav_count": "58", "comment_count": 0,
     "share_count": None, "increase_fans_count": 9},
    {"id": "n2", "title": "Another", "post_time": 1798258800, "read_count": 5, "like_count": 1}], "total": 2}}


def test_the_known_list_becomes_notes_with_none_for_the_unknown():
    one, two = read.notes_from_payloads(None, pay(ANALYZE))
    assert one == {"title": "One claim", "platform_id": "n1", "published_at": one["published_at"],
                   "shown": 12000, "cover_rate": 0.137, "views": 1640, "likes": 31, "collects": 58,
                   "comments": 0, "shares": None, "follows": 9}
    assert datetime.fromisoformat(one["published_at"]).timestamp() == 1798345200
    assert two["shown"] is None and two["cover_rate"] is None and two["follows"] is None
    assert set(read.NUMBERS) <= set(two)


def test_counts_in_an_object_inside_and_a_list_deep_down():
    body = {"a": [{"b": {"list": [
        {"noteInfo": {"noteId": "n1", "displayTitle": "Deep", "time": "2026-12-28 09:30"},
         "author": {"id": "someone"}, "stats": {"viewCount": "7", "likedCount": "2"}}]}}]}
    [one] = read.notes_from_payloads(None, pay(body))
    assert (one["title"], one["platform_id"], one["views"], one["likes"]) == ("Deep", "n1", 7, 2)
    assert one["published_at"] == "2026-12-28T09:30:00+08:00"


def test_a_bare_rate_is_read_by_the_list_it_stands_in():
    def rates(*values):
        return [n["cover_rate"] for n in read.notes_from_payloads(None, pay({"l": [
            {"id": str(i), "title": "t", "read_count": 1, "like_count": 1, "cover_click_rate": v}
            for i, v in enumerate(values)]}))]
    assert rates(0.12, 0.9) == [0.12, 0.9]
    assert rates(12, 0.9) == [0.12, 0.009]


@pytest.mark.parametrize("body", [
    None, [], {}, "text", 5, {"data": {"list": []}}, {"l": [1, "a", None]},
    {"topics": [{"title": "A topic", "view_count": 900}]},            # one count: no note
    {"notes": [{"name": "x", "read_count": 1, "like_count": 1}]},     # no title
    {"notes": [{"title": {"a": 1}, "read_count": 1, "like_count": 1}]}])
def test_an_unknown_shape_gives_nothing(body):
    assert read.notes_from_payloads(None, pay(body)) == []
    assert read.comments_from_payloads(None, pay(body)) == []


def test_a_new_note_whose_counts_are_all_empty_is_still_a_note():
    [one] = read.notes_from_payloads(None, pay([{"title": "New", "read_count": None, "like_count": "-"}]))
    assert one["views"] is None and one["likes"] is None


def test_one_note_in_two_answers_is_one_with_the_larger_counts():
    other = {"notes": [{"id": "n1", "display_title": "One claim", "view_count": 1700, "likes": 30, "shared_count": 4}]}
    for payloads in (pay(ANALYZE) + pay(other), pay(other) + pay(ANALYZE)):
        one = next(n for n in read.notes_from_payloads(None, payloads) if n["platform_id"] == "n1")
        assert (one["views"], one["likes"], one["shares"], one["collects"]) == (1700, 31, 4, 58)


def test_an_id_that_is_not_the_note_s_never_makes_two_notes_one():
    me = {"id": "me", "name": "x"}
    rows = [{"title": "A", "read_count": 10, "like_count": 2, "user": me},
            {"title": "B", "read_count": 900, "like_count": 1, "user": me}]
    found = read.notes_from_payloads(None, pay(rows) + pay(rows))
    assert [(n["title"], n["views"], n["platform_id"]) for n in found] == [("A", 10, None), ("B", 900, None)]
    twins = [{"title": "Same", "read_count": 1, "like_count": 1}, {"title": "Same", "read_count": 5, "like_count": 0}]
    assert [n["views"] for n in read.notes_from_payloads(None, pay(twins))] == [1, 5]
    inside = [{"id": 7, "note": {"id": "n1", "title": "C", "user": me}, "data": {"views": 1, "likes": 1}}]
    assert read.notes_from_payloads(None, pay(inside))[0]["platform_id"] == "n1"


def test_a_body_nested_without_end_does_not_break_the_read():
    deep: dict = {}
    at = deep
    for _ in range(400):
        at["x"] = {}
        at = at["x"]
    assert read.notes_from_payloads(None, pay([deep] + ANALYZE["data"]["note_infos"]))


# ── which note ─────────────────────────────────────────────────────────────

def mine(id_, title, at, state="published", platform_id=None):
    return {"id": id_, "title": title, "state": state, "published_at": at, "platform_id": platform_id}


def theirs(title, at, platform_id=None, views=1):
    return {"title": title, "published_at": at, "platform_id": platform_id, "views": views}


NOW = datetime(2026, 12, 30, 12, tzinfo=ZONE)


def ids(pairs):
    return [(id_, one["views"]) for id_, one in pairs]


def test_two_notes_with_one_title_go_by_the_day():
    notes = [mine("old", "Same", "2026-12-20T12:05:00+08:00"), mine("new", "Same", "2026-12-28T12:05:00+08:00")]
    found = [theirs("Same", "2026-12-28T12:00:00+08:00", "p2", 2), theirs(" same", "2026-12-20T12:00:00+08:00", "p1", 1)]
    assert sorted(ids(read.match(notes, found, NOW))) == [("new", 2), ("old", 1)]
    assert ids(read.match(notes, found[:1], NOW)) == [("new", 2)]


def test_two_notes_with_one_title_on_neighbouring_days_go_to_the_nearest():
    notes = [mine("a", "Same", "2026-12-27T20:00:00+08:00"), mine("b", "Same", "2026-12-28T12:00:00+08:00")]
    assert ids(read.match(notes, [theirs("Same", "2026-12-28T11:59:00+08:00")], NOW)) == [("b", 1)]


def test_without_a_time_two_notes_with_one_title_get_nothing():
    notes = [mine("a", "Same", "2026-12-20T12:00:00+08:00"), mine("b", "Same", None)]
    assert read.match(notes, [theirs("Same", None)], NOW) == []
    assert ids(read.match(notes[:1], [theirs("Same", None)], NOW)) == [("a", 1)]


def test_only_published_notes_of_the_same_day_and_the_known_id_first():
    at = "2026-12-28T12:00:00+08:00"
    assert read.match([mine("a", "T", at, state="ready")], [theirs("T", at)], NOW) == []
    assert read.match([mine("a", "T", at)], [theirs("T", "2026-12-25T12:00:00+08:00")], NOW) == []
    renamed = [mine("a", "Old title", at, platform_id="p1"), mine("b", "New title", at)]
    assert ids(read.match(renamed, [theirs("New title", at, "p1")], NOW)) == [("a", 1)]
    assert read.match([mine("a", "T", at, platform_id="p1")], [theirs("T", at, "p2")], NOW) == []


@pytest.mark.parametrize("at,day", [
    ("2026-12-30T11:00:00+08:00", 1), ("2026-12-29T12:01:00+08:00", 1), ("2026-12-29T12:00:00+08:00", 2),
    ("2026-12-27T04:00:00+00:00", 4), ("2026-12-31T00:00:00+08:00", 1), (None, None), ("soon", None)])
def test_the_day_counts_from_the_publishing_time(at, day):
    assert read.day_of(at, NOW) == day


def test_a_match_carries_its_day_from_the_platform_s_time_or_else_ours():
    ours = [mine("a", "T", "2026-12-28T11:00:00+08:00")]
    assert read.match(ours, [theirs("T", "2026-12-27T13:00:00+08:00")], NOW)[0][1]["day"] == 3
    assert read.match(ours, [theirs("T", None)], NOW)[0][1]["day"] == 3


# ── comments ───────────────────────────────────────────────────────────────

def test_comments_name_their_note_themselves_or_through_what_holds_them():
    body = {"data": {"note_id": "n1", "comments": [
        {"id": "c1", "content": "Why? <script>", "create_time": 1798345200, "user": {"id": "u", "name": "x"},
         "sub_comments": [{"id": "c2", "content": "Because."}]},
        {"id": "c3", "content": "  "}, {"id": "c4", "content": ["no text"]}]}}
    found = read.comments_from_payloads(None, pay(body))
    assert [(c["platform_id"], c["text"]) for c in found] == [("n1", "Why? <script>"), ("n1", "Because.")]
    assert found[0]["at"].startswith("2026-12-") and found[1]["at"] is None

    message = {"list": [{"id": "c1", "comment_info": {"content": "Nice"}, "note_info": {"id": "n2", "title": "T"}}]}
    assert read.comments_from_payloads(None, pay(message, "https://x/api/comment/list")) == [
        {"platform_id": "n2", "title": "T", "text": "Nice", "at": None}]
    assert read.comments_from_payloads(None, pay(message)) == [], "no list of comments"
    assert read.comments_from_payloads(None, pay({"comments": [{"content": "whose?"}]})) == []
