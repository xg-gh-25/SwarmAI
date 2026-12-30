"""The Inbox feed settings: config.yaml ``feeds:`` read by bot_plugins.signals.feeds.config and
written by the /api/inbox/feeds handlers of routers/inbox.py (moved from the deleted
Community page with the same behaviour).

Methodology: tmp config.yaml fixtures that mirror the real on-disk shapes (config.yaml
feeds often lack managed_by); the handlers write through jobs.config_io.mutate_config,
whose default CONFIG_FILE is monkeypatched, so no test touches the real workspace.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from bot_plugins.signals.feeds.config import parse_sources

# ── Sources (config.yaml feeds) ──────────────────────────────────────────────

_CONFIG_YAML = """\
feeds:
  - id: ai-engineering
    name: AI Engineering Blogs
    type: rss
    tier: engineering
    enabled: true
    config:
      urls: [https://a.com/feed, https://b.com/feed]
    tags: [ai, engineering]
  - id: github-trending
    name: GitHub Trending
    type: github_trending
    tier: engineering
    enabled: true
    managed_by: self-tune
    config:
      spoken_language: en
  - id: hn-ai
    name: Hacker News
    type: hacker_news
    tier: aggregate
    enabled: false
    managed_by: user
    config: {}
defaults:
  max_active_feeds: 15
user_context: {}
"""


@pytest.fixture
def config_file(tmp_path: Path) -> Path:
    p = tmp_path / "config.yaml"
    p.write_text(_CONFIG_YAML)
    return p


def test_parse_sources_returns_all_feeds(config_file: Path) -> None:
    sources = parse_sources(config_file)
    assert len(sources) == 3
    ids = [s["id"] for s in sources]
    assert ids == ["ai-engineering", "github-trending", "hn-ai"]


def test_parse_sources_defaults_managed_by_to_manual(config_file: Path) -> None:
    # The REAL config.yaml feeds have NO managed_by key (verified live in PLAN).
    # A feed without it must default to "manual", never KeyError.
    sources = parse_sources(config_file)
    by_id = {s["id"]: s for s in sources}
    assert by_id["ai-engineering"]["managed_by"] == "manual"  # absent -> manual
    assert by_id["github-trending"]["managed_by"] == "self-tune"
    assert by_id["hn-ai"]["managed_by"] == "user"


def test_parse_sources_carries_core_fields(config_file: Path) -> None:
    sources = parse_sources(config_file)
    s = sources[0]
    assert s["name"] == "AI Engineering Blogs"
    assert s["type"] == "rss"
    assert "tier" not in s and "tags" not in s   # an older config's keys, read by nothing
    assert s["enabled"] is True
    # member_count is the accurate per-type count (rss → urls) — replaced the old
    # urls-only source_count field (deleted: 0 readers, misleading for non-rss feeds).
    assert s["member_count"] == 2
    assert s["member_kind"] == "urls"
    assert "source_count" not in s  # dead field removed


def test_parse_sources_disabled_feed(config_file: Path) -> None:
    sources = parse_sources(config_file)
    by_id = {s["id"]: s for s in sources}
    assert by_id["hn-ai"]["enabled"] is False


def test_parse_sources_emits_members_and_accurate_count(tmp_path: Path) -> None:
    # B1: each source emits its editable string members + an ACCURATE member_count
    # (per the per-type MEMBER_KEY), replacing the urls-only source_count (deleted).
    p = tmp_path / "c.yaml"
    p.write_text(
        "feeds:\n"
        "  - id: rss1\n    name: RSS1\n    type: rss\n    config:\n      urls: [https://a.com/f, https://b.com/f]\n"
        "  - id: hn1\n    name: HN1\n    type: hacker-news\n    config:\n      keywords: [llm, agent, rag]\n"
        "  - id: gh1\n    name: GH1\n    type: github-releases\n    config:\n      repos: [a/b, c/d, e/f, g/h]\n"
    )
    by_id = {s["id"]: s for s in parse_sources(p)}
    # rss: members are the urls
    assert by_id["rss1"]["members"] == ["https://a.com/f", "https://b.com/f"]
    assert by_id["rss1"]["member_count"] == 2
    assert by_id["rss1"]["member_kind"] == "urls"
    assert "source_count" not in by_id["rss1"]  # dead field removed
    # hacker-news: members are the keywords (the old source_count would have been 0)
    assert by_id["hn1"]["members"] == ["llm", "agent", "rag"]
    assert by_id["hn1"]["member_count"] == 3
    assert by_id["hn1"]["member_kind"] == "keywords"
    # github-releases: members are the repos, member_count=4 (old source_count was 0)
    assert by_id["gh1"]["member_count"] == 4
    assert by_id["gh1"]["member_kind"] == "repos"


def test_parse_sources_no_member_type_has_null_kind(tmp_path: Path) -> None:
    # A feed type with no editable string members (github-trending) → member_kind None,
    # members [], member_count 0 — the UI shows a "no editable members" state.
    p = tmp_path / "c.yaml"
    p.write_text(
        "feeds:\n  - id: gt\n    name: GT\n    type: github-trending\n    config:\n      spoken_language: en\n"
    )
    s = parse_sources(p)[0]
    assert s["member_kind"] is None
    assert s["members"] == []
    assert s["member_count"] == 0


def test_parse_sources_members_truncated_flag(tmp_path: Path) -> None:
    # A very long member list is capped in the payload with an honest truncated flag.
    from bot_plugins.signals.feeds.config import MEMBER_CAP as _MEMBER_CAP

    urls = [f"https://x{i}.com/f" for i in range(_MEMBER_CAP + 5)]
    p = tmp_path / "c.yaml"
    p.write_text(
        "feeds:\n  - id: big\n    name: Big\n    type: rss\n    config:\n      urls: ["
        + ", ".join(urls) + "]\n"
    )
    s = parse_sources(p)[0]
    assert len(s["members"]) == _MEMBER_CAP
    assert s["members_truncated"] is True
    assert s["member_count"] == _MEMBER_CAP + 5  # count is the TRUE total, not the capped len


def test_parse_sources_missing_file_returns_empty(tmp_path: Path) -> None:
    # A missing config.yaml must return [] (fresh install), never crash.
    assert parse_sources(tmp_path / "nope.yaml") == []


def test_parse_sources_empty_feeds(tmp_path: Path) -> None:
    p = tmp_path / "c.yaml"
    p.write_text("feeds: []\ndefaults: {}\n")
    assert parse_sources(p) == []


def test_parse_sources_normalizes_managed_by_case(tmp_path: Path) -> None:
    # A config value is lower-cased ("Self-Tune", a value older configs carry, reads
    # as "self-tune") so the settings page shows one spelling.
    p = tmp_path / "c.yaml"
    p.write_text(
        "feeds:\n  - id: f1\n    name: F1\n    type: rss\n    managed_by: Self-Tune\n"
    )
    assert parse_sources(p)[0]["managed_by"] == "self-tune"


def test_parse_sources_skips_blank_id(tmp_path: Path) -> None:
    # A feed with an empty/blank id would break frontend keying — skip it.
    p = tmp_path / "c.yaml"
    p.write_text(
        "feeds:\n  - id: ''\n    name: Blank\n  - id: good\n    name: Good\n"
    )
    ids = [s["id"] for s in parse_sources(p)]
    assert ids == ["good"]


# ── Phase-2: Sources CRUD write endpoints ────────────────────────────────────


import asyncio

import jobs.config_io as config_io
from bot_plugins.signals.routes import (
    NewFeed, FeedPatch, add_feed, update_feed, delete_feed,
)
from fastapi import HTTPException
from types import SimpleNamespace

from tests.caller_helpers import PERSON

#: the request a handler called directly reads its caller from (``caller_identity.of_request``)
_PERSON_REQ = SimpleNamespace(state=SimpleNamespace(caller=PERSON))


@pytest.fixture
def tmp_config_members(tmp_path: Path, monkeypatch) -> Path:
    """A tmp config.yaml with feeds carrying string members, for member-CRUD tests."""
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        config_io.CONFIG_HEADER
        + yaml.dump({"feeds": [
            {"id": "rssf", "name": "RSS", "type": "rss", "tier": "leaders", "enabled": True,
             "config": {"urls": ["https://a.com/feed", "https://b.com/feed"]}},
            {"id": "gtf", "name": "GT", "type": "github-trending", "enabled": True,
             "config": {"spoken_language": "en"}},
        ], "defaults": {}}, sort_keys=False)
    )
    monkeypatch.setattr(config_io, "CONFIG_FILE", cfg)
    return cfg


@pytest.fixture
def tmp_config(tmp_path: Path, monkeypatch) -> Path:
    """A tmp config.yaml that the write endpoints target (monkeypatch the module
    default CONFIG_FILE that mutate_config uses when no path is passed)."""
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        config_io.CONFIG_HEADER
        + yaml.dump({"feeds": [
            {"id": "existing", "name": "Existing", "type": "rss", "tier": "no-such-tier",
             "tags": ["ai"], "enabled": True},
        ], "defaults": {}}, sort_keys=False)
    )
    monkeypatch.setattr(config_io, "CONFIG_FILE", cfg)
    return cfg


def _run(coro):
    # Leave the thread's current loop exactly as found. set_event_loop(None) here
    # used to clear the pytest-asyncio session loop, so every later async test on
    # the same worker raised "There is no current event loop" (test_chat_scenarios_e2e
    # under xdist); several other files carried workarounds for it.
    try:
        prev_loop = asyncio.get_event_loop_policy().get_event_loop()
    except RuntimeError:
        prev_loop = None
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()
        asyncio.set_event_loop(prev_loop)


def test_add_feed_writes_managed_by_user(tmp_config: Path) -> None:
    _run(add_feed(NewFeed(id="new1", name="New", type="rss"), _PERSON_REQ))
    data = yaml.safe_load(tmp_config.read_text())
    new = next(f for f in data["feeds"] if f["id"] == "new1")
    assert new["managed_by"] == "user"  # an edit made in the Inbox feed settings
    assert new["enabled"] is True
    assert set(new) == {"id", "name", "type", "config", "enabled", "managed_by"}


def test_add_feed_rejects_invalid_type(tmp_config: Path) -> None:
    with pytest.raises(HTTPException) as ei:
        _run(add_feed(NewFeed(id="x", name="X", type="not-a-real-type"), _PERSON_REQ))
    assert ei.value.status_code == 422


def test_add_feed_rejects_duplicate_id(tmp_config: Path) -> None:
    with pytest.raises(HTTPException) as ei:
        _run(add_feed(NewFeed(id="existing", name="Dup", type="rss"), _PERSON_REQ))
    assert ei.value.status_code == 409  # feeds is a list — no silent dup


def test_update_feed_toggle_leaves_the_other_keys(tmp_config: Path) -> None:
    """``tier`` and ``tags`` were settings once: what a config still carries stays as it is,
    a value no version knew included, and an older client that sends them is not refused."""
    before = yaml.safe_load(tmp_config.read_text())["feeds"][0]
    assert before["tier"] == "no-such-tier" and before["tags"] == ["ai"]
    _run(update_feed("existing", FeedPatch(**{"enabled": False, "tier": "frontier"}), _PERSON_REQ))
    data = yaml.safe_load(tmp_config.read_text())
    f = next(x for x in data["feeds"] if x["id"] == "existing")
    assert f == {**before, "enabled": False, "managed_by": "user"}  # edit takes ownership


# ── F4: add_feed must apply the SAME url validation as add_member ─────────────
# The member route SSRF-checks config.urls (_validate_member); add_feed wrote
# config verbatim → a private/metadata/non-http(s) URL could be persisted via the
# feed route, bypassing the guard (run_36d8ba1c). Both write paths must agree.

def test_add_feed_rejects_ssrf_metadata_url_in_config(tmp_config: Path) -> None:
    # The exact bypass payload: an AWS metadata IP as an rss url in the config blob.
    with pytest.raises(HTTPException) as ei:
        _run(add_feed(NewFeed(id="ssrf", name="S", type="rss",
                              config={"urls": ["http://169.254.169.254/latest/meta-data/"]}), _PERSON_REQ))
    assert ei.value.status_code == 422
    # and it must NOT have been written
    data = yaml.safe_load(tmp_config.read_text())
    assert all(f["id"] != "ssrf" for f in data["feeds"])


def test_add_feed_rejects_non_http_scheme_url(tmp_config: Path) -> None:
    with pytest.raises(HTTPException) as ei:
        _run(add_feed(NewFeed(id="fileurl", name="F", type="rss",
                              config={"urls": ["file:///etc/passwd"]}), _PERSON_REQ))
    assert ei.value.status_code == 422


def test_add_feed_accepts_valid_public_urls(tmp_config: Path) -> None:
    _run(add_feed(NewFeed(id="okurls", name="OK", type="rss",
                          config={"urls": ["https://example.com/feed.xml"]}), _PERSON_REQ))
    data = yaml.safe_load(tmp_config.read_text())
    f = next(x for x in data["feeds"] if x["id"] == "okurls")
    assert f["config"]["urls"] == ["https://example.com/feed.xml"]


def test_add_feed_no_urls_key_unaffected(tmp_config: Path) -> None:
    # A non-url feed (keywords) or a feed with no urls key must still succeed.
    _run(add_feed(NewFeed(id="kw", name="KW", type="hacker-news",
                          config={"keywords": ["agent"]}), _PERSON_REQ))
    data = yaml.safe_load(tmp_config.read_text())
    assert any(f["id"] == "kw" for f in data["feeds"])


def test_add_feed_non_list_urls_does_not_crash(tmp_config: Path) -> None:
    # Defensive: a malformed config where urls is not a list must not crash the
    # validator (it should skip url validation, letting the value through as-is).
    _run(add_feed(NewFeed(id="weird", name="W", type="rss", config={"urls": "notalist"}), _PERSON_REQ))
    data = yaml.safe_load(tmp_config.read_text())
    assert any(f["id"] == "weird" for f in data["feeds"])


def test_update_feed_404_missing(tmp_config: Path) -> None:
    with pytest.raises(HTTPException) as ei:
        _run(update_feed("ghost", FeedPatch(enabled=False), _PERSON_REQ))
    assert ei.value.status_code == 404


def test_a_patch_that_changes_nothing_is_refused() -> None:
    """An older client that changes only the level must not hear that it was saved."""
    with pytest.raises(ValidationError):
        FeedPatch(**{"tier": "frontier"})


def test_delete_feed_removes(tmp_config: Path) -> None:
    res = _run(delete_feed("existing", _PERSON_REQ))
    assert res["removed"] is True
    data = yaml.safe_load(tmp_config.read_text())
    assert all(f["id"] != "existing" for f in data["feeds"])


def test_delete_feed_idempotent_missing(tmp_config: Path) -> None:
    # deleting a missing id is a 200 no-op, NOT a 500 — safe double-click/retry
    res = _run(delete_feed("ghost", _PERSON_REQ))
    assert res["ok"] is True
    assert res["removed"] is False


def test_add_feed_yaml_special_chars_roundtrip(tmp_config: Path) -> None:
    # A feed id/name with YAML-special chars (colon, braces) must round-trip through
    # yaml.dump→safe_load without corrupting the file or the id (Gate-2 chaos).
    _run(add_feed(NewFeed(id="my:feed{1}", name="A: B [c]", type="rss"), _PERSON_REQ))
    data = yaml.safe_load(tmp_config.read_text())
    f = next(x for x in data["feeds"] if x["id"] == "my:feed{1}")
    assert f["name"] == "A: B [c]"  # exact round-trip, not truncated at the colon


def test_config_io_write_if_skips_noop(tmp_path: Path) -> None:
    # write_if=False must SKIP the write (no mtime churn on a no-op tune).
    from jobs.config_io import mutate_config, CONFIG_HEADER

    cfg = tmp_path / "config.yaml"
    cfg.write_text(CONFIG_HEADER + yaml.dump({"feeds": [{"id": "a"}]}, sort_keys=False))
    import os
    mtime_before = os.stat(cfg).st_mtime_ns
    # a no-op mutator gated to NOT write
    mutate_config(lambda c: None, config_path=cfg, write_if=lambda _c, _r: False)
    assert os.stat(cfg).st_mtime_ns == mtime_before  # file untouched


# ── Phase-3: MEMBER_KEY map (B5 — every FeedType mapped, no drift) ───────────


def test_member_key_covers_every_feed_type() -> None:
    """B5: MEMBER_KEY must map EVERY FeedType member (to a config key or None).
    Adding a FeedType without a MEMBER_KEY entry FAILS here — prevents the
    silent parallel-enumeration drift Gate-1 warned about (run_b8306bd8)."""
    from jobs.models import FeedType, MEMBER_KEY

    assert set(MEMBER_KEY.keys()) == set(FeedType), (
        "MEMBER_KEY out of sync with FeedType: "
        f"missing={set(FeedType) - set(MEMBER_KEY)}, extra={set(MEMBER_KEY) - set(FeedType)}"
    )


def test_member_key_edits_the_same_list_the_adapter_reads() -> None:
    """The member editor must edit the SAME list the fetch adapter consumes — proven by
    a ROUND-TRIP, not a hardcoded key string (the prior version hardcoded is-None and
    LOCKED the github-community bug; C044 test-theater). For each feed type, we assert
    `feed_members(cfg, type)` returns exactly the string list an adapter reads from that
    type's documented config key. A wrong MEMBER_KEY (e.g. github-community=None) makes
    feed_members return [] for a feed that HAS members → RED.

    `EDITABLE` = the config key each reader actually reads members from (github-releases
    fetcher and the GitHub community engine → config.repos; rss → config.urls;
    hacker_news/weibo → config.keywords).
    `NON_EDITABLE` = types with no flat-string member list (github-trending: only
    scalars; trending: platforms are {id,name} DICTS — editing as strings would corrupt
    the list + crash the adapter's .get()). NOTE: we do NOT construct a RawSignal here —
    feed_members only needs the config dict.
    """
    from jobs.models import FeedType, MEMBER_KEY
    from bot_plugins.signals.feeds.config import feed_members

    EDITABLE = {
        FeedType.RSS: "urls",
        FeedType.HACKER_NEWS: "keywords",
        FeedType.GITHUB_RELEASES: "repos",
        FeedType.GITHUB_COMMUNITY: "repos",   # #1: repos is a flat str list, same as github-releases
        FeedType.WEIBO_TRENDING: "keywords",
        FeedType.GITHUB_RISING: "queries",
    }
    NON_EDITABLE = {FeedType.GITHUB_TRENDING, FeedType.TRENDING, FeedType.HUGGING_FACE}

    sample = ["alpha", "beta/gamma"]
    for ftype, key in EDITABLE.items():
        # MEMBER_KEY must name this adapter's real member key...
        assert MEMBER_KEY[ftype] == key, f"{ftype.value}: MEMBER_KEY={MEMBER_KEY[ftype]!r}, adapter reads config.{key!r}"
        # ...and feed_members must round-trip the list the adapter would read.
        assert feed_members({key: list(sample)}, ftype.value) == sample, (
            f"{ftype.value}: member editor does NOT edit the list the adapter reads"
        )
    for ftype in NON_EDITABLE:
        assert MEMBER_KEY[ftype] is None, f"{ftype.value} should have no editable string members"
        assert feed_members({"anything": ["x"]}, ftype.value) == []


# ── Phase-3: member-level CRUD endpoints (B2) ────────────────────────────────


def test_add_member_appends_and_stamps_user(tmp_config_members: Path) -> None:
    from bot_plugins.signals.routes import add_member, MemberBody

    _run(add_member("rssf", MemberBody(value="https://c.com/feed"), _PERSON_REQ))
    data = yaml.safe_load(tmp_config_members.read_text())
    f = next(x for x in data["feeds"] if x["id"] == "rssf")
    assert "https://c.com/feed" in f["config"]["urls"]
    assert f["managed_by"] == "user"  # editing a member takes ownership


def test_add_member_rejects_invalid_url_for_rss(tmp_config_members: Path) -> None:
    # #8 strict: an rss feed's members are urls — a non-URL value ("hello world") would
    # land in config.urls and silently fail at fetch time. Reject 422 up front.
    from bot_plugins.signals.routes import add_member, MemberBody

    with pytest.raises(HTTPException) as ei:
        _run(add_member("rssf", MemberBody(value="hello world"), _PERSON_REQ))
    assert ei.value.status_code == 422


def test_add_member_accepts_valid_url_for_rss(tmp_config_members: Path) -> None:
    from bot_plugins.signals.routes import add_member, MemberBody

    _run(add_member("rssf", MemberBody(value="https://valid.com/feed.xml"), _PERSON_REQ))
    data = yaml.safe_load(tmp_config_members.read_text())
    f = next(x for x in data["feeds"] if x["id"] == "rssf")
    assert "https://valid.com/feed.xml" in f["config"]["urls"]


def test_add_member_rejects_invalid_repo_shape(tmp_config_members: Path, monkeypatch) -> None:
    # #8: a github-releases/github-community member must be owner/repo shape.
    import jobs.config_io as cio
    cfg = tmp_config_members
    data = yaml.safe_load(cfg.read_text())
    data["feeds"].append({"id": "ghr", "name": "GHR", "type": "github-releases", "enabled": True, "config": {"repos": ["a/b"]}})
    cfg.write_text(cio.CONFIG_HEADER + yaml.dump(data, sort_keys=False))
    from bot_plugins.signals.routes import add_member, MemberBody

    with pytest.raises(HTTPException) as ei:
        _run(add_member("ghr", MemberBody(value="noslash"), _PERSON_REQ))
    assert ei.value.status_code == 422
    with pytest.raises(HTTPException) as ei2:
        _run(add_member("ghr", MemberBody(value="too/many/slashes"), _PERSON_REQ))
    assert ei2.value.status_code == 422


def test_add_member_accepts_valid_repo(tmp_config_members: Path) -> None:
    data = yaml.safe_load(tmp_config_members.read_text())
    import jobs.config_io as cio
    data["feeds"].append({"id": "ghr2", "name": "GHR2", "type": "github-releases", "enabled": True, "config": {"repos": []}})
    tmp_config_members.write_text(cio.CONFIG_HEADER + yaml.dump(data, sort_keys=False))
    from bot_plugins.signals.routes import add_member, MemberBody

    _run(add_member("ghr2", MemberBody(value="owner/repo"), _PERSON_REQ))
    got = yaml.safe_load(tmp_config_members.read_text())
    f = next(x for x in got["feeds"] if x["id"] == "ghr2")
    assert "owner/repo" in f["config"]["repos"]


def test_add_member_keyword_is_free_text(tmp_config_members: Path) -> None:
    # #8: keywords are free-text — any non-empty value is valid (no URL/shape rule).
    data = yaml.safe_load(tmp_config_members.read_text())
    import jobs.config_io as cio
    data["feeds"].append({"id": "hnf", "name": "HN", "type": "hacker-news", "enabled": True, "config": {"keywords": []}})
    tmp_config_members.write_text(cio.CONFIG_HEADER + yaml.dump(data, sort_keys=False))
    from bot_plugins.signals.routes import add_member, MemberBody

    _run(add_member("hnf", MemberBody(value="context engineering"), _PERSON_REQ))  # spaces OK for keywords
    got = yaml.safe_load(tmp_config_members.read_text())
    f = next(x for x in got["feeds"] if x["id"] == "hnf")
    assert "context engineering" in f["config"]["keywords"]


def test_add_member_rejects_empty(tmp_config_members: Path) -> None:
    from bot_plugins.signals.routes import add_member, MemberBody

    with pytest.raises(HTTPException) as ei:
        _run(add_member("rssf", MemberBody(value="   "), _PERSON_REQ))
    assert ei.value.status_code == 422


def test_add_member_rejects_duplicate(tmp_config_members: Path) -> None:
    from bot_plugins.signals.routes import add_member, MemberBody

    with pytest.raises(HTTPException) as ei:
        _run(add_member("rssf", MemberBody(value="https://a.com/feed"), _PERSON_REQ))
    assert ei.value.status_code == 409


def test_add_member_rejects_no_member_type(tmp_config_members: Path) -> None:
    # github-trending has no editable string members → 422, never a silent crash.
    from bot_plugins.signals.routes import add_member, MemberBody

    with pytest.raises(HTTPException) as ei:
        _run(add_member("gtf", MemberBody(value="anything"), _PERSON_REQ))
    assert ei.value.status_code == 422


def test_add_member_missing_feed_404(tmp_config_members: Path) -> None:
    from bot_plugins.signals.routes import add_member, MemberBody

    with pytest.raises(HTTPException) as ei:
        _run(add_member("ghost", MemberBody(value="x"), _PERSON_REQ))
    assert ei.value.status_code == 404


def test_delete_member_removes(tmp_config_members: Path) -> None:
    from bot_plugins.signals.routes import delete_member, MemberBody

    res = _run(delete_member("rssf", MemberBody(value="https://a.com/feed"), _PERSON_REQ))
    assert res["removed"] is True
    data = yaml.safe_load(tmp_config_members.read_text())
    f = next(x for x in data["feeds"] if x["id"] == "rssf")
    assert "https://a.com/feed" not in f["config"]["urls"]
    assert f["managed_by"] == "user"


def test_delete_member_idempotent_missing(tmp_config_members: Path) -> None:
    # deleting an absent member is a 200 no-op (not 500) — safe double-click.
    from bot_plugins.signals.routes import delete_member, MemberBody

    res = _run(delete_member("rssf", MemberBody(value="https://not-there.com"), _PERSON_REQ))
    assert res["ok"] is True
    assert res["removed"] is False


def test_add_member_slash_value_roundtrips(tmp_config_members: Path) -> None:
    # A member value with slashes (URL) round-trips (body param, not path param).
    from bot_plugins.signals.routes import add_member, MemberBody

    _run(add_member("rssf", MemberBody(value="https://x.com/a/b/c?d=e"), _PERSON_REQ))
    data = yaml.safe_load(tmp_config_members.read_text())
    f = next(x for x in data["feeds"] if x["id"] == "rssf")
    assert "https://x.com/a/b/c?d=e" in f["config"]["urls"]


def test_delete_member_body_arrives_over_http(tmp_config_members: Path) -> None:
    # MED (Gate-2): the value travels in the DELETE BODY (axios api.delete(url,{data})).
    # The direct-handler tests above bypass HTTP — this proves the body actually arrives
    # through the real ASGI stack (a stack/proxy that drops DELETE bodies would 422 here,
    # not silently no-op, since MemberBody is required). Guards the value-in-body contract.
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from bot_plugins.signals.routes import router

    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    resp = client.request("DELETE", "/api/inbox/feeds/rssf/members", json={"value": "https://a.com/feed"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["removed"] is True and body["value"] == "https://a.com/feed"
    data = yaml.safe_load(tmp_config_members.read_text())
    f = next(x for x in data["feeds"] if x["id"] == "rssf")
    assert "https://a.com/feed" not in f["config"]["urls"]


def test_member_writes_serialize_on_the_config_lock(tmp_config_members: Path) -> None:
    # B3: concurrent member writes all persist (shared sidecar flock). This is the
    # mutation-target — disabling the flock makes concurrent adds clobber (RED).
    import threading
    from bot_plugins.signals.routes import add_member, MemberBody

    def _add(i: int) -> None:
        _run(add_member("rssf", MemberBody(value=f"https://feed{i}.com/f"), _PERSON_REQ))

    threads = [threading.Thread(target=_add, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    data = yaml.safe_load(tmp_config_members.read_text())
    f = next(x for x in data["feeds"] if x["id"] == "rssf")
    for i in range(8):
        assert f"https://feed{i}.com/f" in f["config"]["urls"], f"member {i} clobbered — lock not serializing"


# ── SSRF hygiene: _validate_member must reject private/link-local/metadata IPs (③) ──
# The urls-branch of _validate_member previously accepted ANY http(s) URL with a
# netloc — so http://169.254.169.254/ (AWS/GCP metadata) or http://10.0.0.1/ landed
# in config.yaml `urls:`. The downstream RSS fetch (core.http_client) already
# egress-guards, so this is write-time hygiene / defense-in-depth. The check must use
# urlparse().hostname (NOT .netloc) — .netloc keeps :port/[ipv6]/user@ and fails the
# IP parse, letting http://169.254.169.254:8080/ SLIP THROUGH (Gate-1 finding).

@pytest.mark.parametrize("bad_url", [
    "http://169.254.169.254/latest/meta-data/",   # link-local metadata (bare)
    "http://169.254.169.254:8080/latest/",        # link-local + PORT (the .netloc bypass)
    "https://10.0.0.1/feed.xml",                   # private class-A
    "http://192.168.1.1/rss",                      # private class-C
    "http://127.0.0.1:9000/feed",                  # loopback + port
    "http://user:pw@10.0.0.1/x",                   # userinfo-prefixed private
    "http://[fd00::1]/feed",                        # private IPv6
])
def test_add_member_rejects_ssrf_ip_url_for_rss(tmp_config_members: Path, bad_url: str) -> None:
    from bot_plugins.signals.routes import add_member, MemberBody

    with pytest.raises(HTTPException) as ei:
        _run(add_member("rssf", MemberBody(value=bad_url), _PERSON_REQ))
    assert ei.value.status_code == 422, f"{bad_url} should be rejected 422"


@pytest.mark.parametrize("ok_url", [
    "https://example.com/feed.xml",       # public hostname
    "https://blog.aws.amazon.com/rss",    # public hostname (https — http would dead-fetch)
    "https://8.8.8.8/feed",                # public IP literal (must still pass)
])
def test_add_member_accepts_public_url_for_rss(tmp_config_members: Path, ok_url: str) -> None:
    # The SSRF guard must NOT over-reach — public hosts + public IP literals still validate.
    from bot_plugins.signals.routes import add_member, MemberBody
    _run(add_member("rssf", MemberBody(value=ok_url), _PERSON_REQ))
    data = yaml.safe_load(tmp_config_members.read_text())
    f = next(x for x in data["feeds"] if x["id"] == "rssf")
    assert ok_url in f["config"]["urls"]


def test_add_member_rejects_http_url_for_rss(tmp_config_members: Path) -> None:
    # http:// must be rejected at write time: the RSS egress guard is https-ONLY
    # (core.http_client._validate_egress), so an http URL passes no fetch — it
    # would be a dead subscription silently failing forever. Align write-gate ↔ fetch.
    from bot_plugins.signals.routes import add_member, MemberBody

    with pytest.raises(HTTPException) as ei:
        _run(add_member("rssf", MemberBody(value="http://blog.aws.amazon.com/rss"), _PERSON_REQ))
    assert ei.value.status_code == 422
    assert "https" in str(ei.value.detail).lower()


