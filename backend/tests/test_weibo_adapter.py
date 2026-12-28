"""
Tests for the Weibo signal adapter.

Verifies:
- Output shape: returns list[RawSignal] with correct fields
- Keyword filtering: only the person's own keywords filter; none configured keeps every item
- Graceful failure: returns empty list on API error, never raises
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import httpx
import pytest

from core.inbox.feeds.weibo_trending import (
    fetch_weibo_trending,
    _fetch_hot_search,
    _parse_mblog,
)
from jobs.models import Feed, FeedType, RawSignal


# ── Fixtures ──────────────────────────────────────────────────────────────

@pytest.fixture
def weibo_feed() -> Feed:
    return Feed(
        id="test-weibo",
        name="Test Weibo",
        type=FeedType.WEIBO_TRENDING,
        config={
            "keywords": ["AI", "云计算", "大模型"],
            "top_n": 30,
            "keyword_search": False,
        },
        tags=["test"],
    )


# ── Weibo Hot Search Tests ────────────────────────────────────────────────

MOCK_WEIBO_HOT_RESPONSE = {
    "data": {
        "realtime": [
            {"word": "AI大模型突破", "raw_hot": 2500000, "category": "科技"},
            {"word": "某明星离婚", "raw_hot": 5000000, "category": "娱乐"},
            {"word": "云计算降价", "raw_hot": 800000, "category": "科技"},
            {"word": "吃瓜第一名", "raw_hot": 9000000, "category": "娱乐"},
            {"word": "AWS发布新服务", "raw_hot": 600000, "category": "科技"},
        ]
    }
}


@patch("core.inbox.feeds.weibo_trending.safe_client")
def test_weibo_hot_search_filters_by_keyword(mock_client, weibo_feed):
    """Only signals matching business keywords are returned."""
    mock_response = MagicMock()
    mock_response.json.return_value = MOCK_WEIBO_HOT_RESPONSE
    mock_response.raise_for_status = MagicMock()

    mock_http = MagicMock()
    mock_http.get.return_value = mock_response
    mock_client.return_value.__enter__ = MagicMock(return_value=mock_http)
    mock_client.return_value.__exit__ = MagicMock(return_value=False)

    signals = _fetch_hot_search("test-weibo", ["AI", "云计算", "AWS"], 30)

    # Should filter out entertainment (某明星离婚, 吃瓜第一名)
    assert len(signals) == 3
    titles = [s.title for s in signals]
    assert "AI大模型突破" in titles
    assert "云计算降价" in titles
    assert "AWS发布新服务" in titles
    assert "某明星离婚" not in titles
    assert "吃瓜第一名" not in titles


@patch("core.inbox.feeds.weibo_trending.safe_client")
def test_weibo_hot_search_output_shape(mock_client, weibo_feed):
    """Each signal has correct RawSignal fields."""
    mock_response = MagicMock()
    mock_response.json.return_value = MOCK_WEIBO_HOT_RESPONSE
    mock_response.raise_for_status = MagicMock()

    mock_http = MagicMock()
    mock_http.get.return_value = mock_response
    mock_client.return_value.__enter__ = MagicMock(return_value=mock_http)
    mock_client.return_value.__exit__ = MagicMock(return_value=False)

    signals = _fetch_hot_search("test-weibo", ["AI"], 30)

    assert len(signals) >= 1
    sig = signals[0]
    assert isinstance(sig, RawSignal)
    assert sig.feed_id == "test-weibo"
    assert sig.title == "AI大模型突破"
    assert "weibo.com" in sig.url
    assert sig.source == "Weibo hot search"
    assert 0.0 <= sig.score <= 1.0
    assert sig.published is not None
    assert "weibo" in sig.tags


@patch("core.inbox.feeds.weibo_trending.safe_client")
def test_weibo_graceful_failure_on_api_error(mock_client, weibo_feed):
    """Returns empty list on HTTP error, never raises."""
    mock_http = MagicMock()
    mock_http.get.side_effect = httpx.ConnectError("Connection refused")
    mock_client.return_value.__enter__ = MagicMock(return_value=mock_http)
    mock_client.return_value.__exit__ = MagicMock(return_value=False)

    # Should not raise — returns empty list
    signals = fetch_weibo_trending(weibo_feed)
    assert signals == []


def test_weibo_parse_mblog():
    """_parse_mblog correctly extracts fields from mblog dict."""
    mblog = {
        "text": "<a href='#'>AI</a>最新进展：大模型在企业中落地",
        "mid": "12345678",
        "user": {"id": "9999"},
        "reposts_count": 100,
        "comments_count": 50,
    }
    signal = _parse_mblog("test-feed", mblog, "AI")
    assert signal is not None
    assert "AI" in signal.title
    assert "大模型" in signal.title
    assert signal.url == "https://m.weibo.cn/detail/12345678"
    assert "Reposts: 100" in signal.summary
    assert "Comments: 50" in signal.summary
    assert signal.source == "Weibo search" and signal.title.startswith("[Weibo] ")
    assert signal.score == min(150.0 / 1000.0, 1.0)  # (100+50)/1000


def test_weibo_parse_mblog_empty_text():
    """Returns None for empty text."""
    assert _parse_mblog("test", {"text": ""}, "AI") is None
    assert _parse_mblog("test", {"text": "<br/>"}, "AI") is None


# ── Integration: FeedType + ADAPTER_MAP ───────────────────────────────────

def test_feedtype_enum_has_weibo():
    assert FeedType.WEIBO_TRENDING == "weibo-trending"


def test_adapter_map_routes_weibo():
    """ADAPTER_MAP dispatches to the correct function."""
    from core.inbox.feeds import ADAPTER_MAP

    assert FeedType.WEIBO_TRENDING in ADAPTER_MAP
    assert ADAPTER_MAP[FeedType.WEIBO_TRENDING] is fetch_weibo_trending


# ── No built-in keywords: a feed without the person's own keywords is not filtered ──

def _client(mock_client, payload):
    mock_response = MagicMock()
    mock_response.json.return_value = payload
    mock_response.raise_for_status = MagicMock()
    mock_http = MagicMock()
    mock_http.get.return_value = mock_response
    mock_client.return_value.__enter__ = MagicMock(return_value=mock_http)
    mock_client.return_value.__exit__ = MagicMock(return_value=False)
    return mock_http


def test_default_keywords_are_empty():
    from core.inbox.feeds import weibo_trending
    assert weibo_trending.DEFAULT_KEYWORDS == []


@patch("core.inbox.feeds.weibo_trending.safe_client")
def test_no_keywords_keeps_every_item(mock_client):
    """Weibo: no keywords configured (or an empty list) keeps every hot-search item and
    runs no keyword search; the person's own keywords still filter."""
    http = _client(mock_client, MOCK_WEIBO_HOT_RESPONSE)
    for config in ({}, {"keywords": []}, {"keywords": [], "keyword_search": True}):
        feed = Feed(id="w", name="W", type=FeedType.WEIBO_TRENDING, config=config)
        http.get.reset_mock()
        signals = fetch_weibo_trending(feed)
        assert [s.title for s in signals] == [i["word"] for i in MOCK_WEIBO_HOT_RESPONSE["data"]["realtime"]]
        assert http.get.call_count == 1          # the hot search only
        assert all(s.source == "Weibo hot search" for s in signals)
    own = Feed(id="w", name="W", type=FeedType.WEIBO_TRENDING, config={"keywords": ["AWS"]})
    assert [s.title for s in fetch_weibo_trending(own)] == ["AWS发布新服务"]
