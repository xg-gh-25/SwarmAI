"""How often the Inbox pulls a source and how long its messages take (design
docs/design/2026-11-27-bots.md §8.4, B-1).

- A rate limit (``common.RateLimited``: Slack's 429 / ``ratelimited``, a slack-mcp tool
  error) delays the next pull of that source by at least its Retry-After; without one the
  backoff doubles from ``BACKOFF_BASE_S`` up to ``BACKOFF_CAP_S``; a clean pull ends it. The
  health is left as it was: a rate limit is not the person's to fix (no Needs You).
- Both Slack backends turn a rate limit into ``RateLimited`` with the Retry-After seconds;
  a rate limit mid-pull ends the pull with what it collected and its old position.
- A new conversation source pulls every 150 s (mail 900 s, the feed source 21,600 s); an
  existing row keeps its own interval; the person can choose 150 s.
- One pull's budget is never longer than the source's interval.
- ``GET /api/inbox/sources`` gives each source p50 / p90 of arrival -> stored and arrival
  -> first draft over the last 7 days, leaving out the first pull's look back.
- GitHub's rate limit backs its pull off too; its reply path still reads it as an API error.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import timedelta

import httpx
import pytest

from core.inbox import connect, runner, store
from core.inbox.models import Lane
from core.inbox.sources import base
from core.inbox.sources.base import SendFailed, SourceAuthError
from core.inbox.sources.common import RateLimited, parse_retry_after, rate_limit_from_text
from core.inbox.sources.slack import SlackMcpSource, SlackWebSource
from tests import inbox_fakes as fx
from tests.inbox_source_fakes import FakeMcp, mcp_error
from tests.test_inbox_source_slack import CURSOR, SlackApi, _config, _mcp_handlers


@pytest.fixture
async def env(monkeypatch):
    await fx.clear()
    runner._backoff.clear()
    fake = fx.install(RateLimitedSource())
    await fx.add_source(interval_s=150)

    async def no_triage(candidates, context):
        return []

    monkeypatch.setattr(runner.triage, "triage", no_triage)
    monkeypatch.setattr(runner, "_user_profile", lambda: "")
    yield fake
    runner._backoff.clear()


@dataclass
class RateLimitedSource(fx.FakeSource):
    """A fake source whose pull can raise a rate limit, or end early with one left on
    ``rate_limited`` (as the Slack pull does)."""

    pull_limit: object = None       # a RateLimited to raise from pull
    partial_limit: object = None    # a RateLimited to leave on rate_limited after pulling

    async def pull(self, cursor):
        self.rate_limited = None
        if self.pull_limit is not None:
            raise self.pull_limit
        result = await super().pull(cursor)
        self.rate_limited = self.partial_limit
        return result


async def _row():
    from database import db
    return await db.inbox_get_source("s1")


def _due(row, at) -> bool:
    return bool(runner.due_sources([row], at))


# ── backoff ──────────────────────────────────────────────────────────────────

async def test_retry_after_delays_the_next_pull_by_at_least_n(env):
    t0 = store.now()
    env.pull_limit = RateLimited("search: rate limited", retry_after=600)
    await runner.pull_source(await _row(), t0)
    row = await _row()
    assert _due(row, t0 + timedelta(seconds=151)) is False, "the interval alone would pull again"
    assert _due(row, t0 + timedelta(seconds=599)) is False
    assert _due(row, t0 + timedelta(seconds=600)) is True
    window = (runner.dtime(0, 0), runner.dtime(23, 59, 59))
    assert runner.next_delay([row], t0 + timedelta(seconds=1), window) >= min(599, runner.MAX_SLEEP_S)
    assert "rate limited" in row["last_error"]

    # a pull that ends early with what it read: its messages are stored, the backoff holds
    from database import db
    runner._backoff.clear()
    env.pull_limit = None
    env.partial_limit = RateLimited("get_thread: ratelimited", retry_after=45)
    env.messages = [fx.msg("e1")]
    await runner.pull_source(await _row(), t0)
    assert await db.inbox_get_item_by_external("s1", "e1") is not None
    assert runner.backoff_of("s1") == t0 + timedelta(seconds=45)
    assert _due(await _row(), t0 + timedelta(seconds=150)) is True, "the interval is still the floor"


async def test_backoff_without_header_grows_is_capped_and_clears(env):
    t0 = store.now()
    env.pull_limit = RateLimited("ratelimited")
    waits = []
    for _ in range(6):
        await runner.pull_source(await _row(), t0)
        waits.append((runner.backoff_of("s1") - t0).total_seconds())
    assert waits == [300, 600, 1200, 1800, 1800, 1800], "doubles from the base, capped"
    assert runner.backoff_delay(0, None) == runner.BACKOFF_BASE_S
    assert runner.backoff_delay(10_000, None) == runner.BACKOFF_CAP_S
    assert runner.backoff_delay(1800, 30) == 30, "a Retry-After is honoured as given"
    assert runner.backoff_delay(0, 10 ** 6) == runner.RETRY_AFTER_CAP_S

    env.pull_limit = None
    await runner.pull_source(await _row(), t0)
    assert runner.backoff_of("s1") is None, "a pull without a rate limit ends the backoff"
    assert (await _row())["last_error"] == ""
    env.pull_limit = RateLimited("ratelimited")
    await runner.pull_source(await _row(), t0)
    assert (runner.backoff_of("s1") - t0).total_seconds() == 300, "and starts again from the base"


async def test_a_rate_limit_is_not_an_error_health(env):
    await runner.pull_source(await _row())                       # ok first
    env.pull_limit = RateLimited("ratelimited", retry_after=60)
    assert await runner.pull_source(await _row()) == "ok"
    row = await _row()
    assert row["health"] == "ok" and row["fix"] == ""
    assert "s1" not in (await store.counts())["unhealthy_sources"], "nothing for Needs You"
    from database import db
    await db.inbox_update_source("s1", store.ts(store.now()), health="read_only", fix="sending is off")
    assert await runner.pull_source(await _row()) == "read_only", "the health is left as it was"


async def test_a_rate_limit_ends_an_earlier_error_but_not_an_expired_login(env):
    from database import db
    env.pull_error = RuntimeError("boom")
    assert await runner.pull_source(await _row()) == "error"
    env.pull_error = None
    env.pull_limit = RateLimited("ratelimited")
    assert await runner.pull_source(await _row()) == "ok", "the backend answered: no longer an error"
    assert "s1" not in (await store.counts())["unhealthy_sources"]
    await db.inbox_update_source("s1", store.ts(store.now()), health="error", can_send=0)
    assert await runner.pull_source(await _row()) == "read_only", "a source that cannot send is read only"
    await db.inbox_update_source("s1", store.ts(store.now()), health="auth_failed", fix="run mwinit -f")
    assert await runner.pull_source(await _row()) == "auth_failed", "an expired login still needs the person"
    assert (await _row())["fix"] == "run mwinit -f"


async def test_removing_a_source_drops_its_backoff(env):
    env.pull_limit = RateLimited("ratelimited")
    await runner.pull_source(await _row())
    assert runner.backoff_of("s1") is not None
    await runner.remove_source("s1")
    assert runner.backoff_of("s1") is None


# ── the Slack backends ───────────────────────────────────────────────────────

class LimitedApi(SlackApi):
    """The fake Web API, answering one method with a rate limit."""

    def __init__(self, method, response):
        super().__init__()
        self.method, self.response = method, response

    def __call__(self, request):
        if request.url.path.rsplit("/", 1)[-1] == self.method:
            return self.response
        return super().__call__(request)


def _web(api):
    cfg = base.SourceConfig(id="w", kind="slack", backend="slack-web", options={})
    return SlackWebSource(cfg, transport=httpx.MockTransport(api), token_reader=lambda: "xoxp-1")  # pragma: allowlist secret


async def test_slack_web_429_and_mcp_rate_limit_end_the_pull_with_retry_after():
    # Web API: HTTP 429 with Retry-After, mid-pull: the pull ends with its old position
    src = _web(LimitedApi("search.messages", httpx.Response(429, headers={"Retry-After": "42"})))
    result = await src.pull(CURSOR)
    assert isinstance(src.rate_limited, RateLimited) and src.rate_limited.retry_after == 42
    assert "ping" in {m.text for m in result.messages}, "the DM read before the limit is kept"
    assert json.loads(result.cursor)["ts"] == CURSOR
    # Web API: ok:false "ratelimited", and a Retry-After that is not a number: no value
    src = _web(LimitedApi("search.messages", httpx.Response(
        200, headers={"Retry-After": "soon"}, json={"ok": False, "error": "ratelimited"})))
    await src.pull(CURSOR)
    assert isinstance(src.rate_limited, RateLimited) and src.rate_limited.retry_after is None
    # Web API: rate limited before the pull starts (who am I): raised for the runner
    src = _web(LimitedApi("auth.test", httpx.Response(429, headers={"Retry-After": "7"})))
    with pytest.raises(RateLimited) as info:
        await src.pull(CURSOR)
    assert info.value.retry_after == 7
    # a clean pull clears what an earlier one left
    src = _web(SlackApi())
    await src.pull(CURSOR)
    assert src.rate_limited is None

    # slack-mcp: the tool error says it was rate limited, with or without the seconds
    for text, seconds in (("Slack API error: ratelimited (retry after 30 seconds)", 30),
                          ("An API error occurred: ratelimited", None)):
        mcp = FakeMcp(_mcp_handlers(get_thread=lambda a, t=text: mcp_error(t)))
        src = SlackMcpSource(_config(), client=mcp)
        result = await src.pull(CURSOR)
        assert isinstance(src.rate_limited, RateLimited) and src.rate_limited.retry_after == seconds
        assert json.loads(result.cursor)["ts"] == CURSOR
    # an expired login is still an auth failure, not a rate limit, even when the text has a 429
    assert rate_limit_from_text("Midway session expired; run mwinit") is None
    expired = FakeMcp(_mcp_handlers(search=lambda a: mcp_error("Midway session expired (HTTP 429); run mwinit")))
    with pytest.raises(SourceAuthError):
        await SlackMcpSource(_config(), client=expired).pull(CURSOR)
    # a bare 429 in an id or a timestamp is not a rate limit; a status is
    assert rate_limit_from_text("channel_not_found: C0429ABC at 1732080429.000100 (id 429)") is None
    assert rate_limit_from_text("HTTP 429 Too Many Requests; Retry-After: 12").retry_after == 12
    assert rate_limit_from_text("upstream status: 429") is not None
    assert parse_retry_after("nan") is None and parse_retry_after("-3") is None and parse_retry_after(None) is None


async def test_github_rate_limit_backs_off_the_pull_and_still_fails_a_reply_cleanly():
    from core.inbox.models import ThreadRef
    from tests.test_inbox_source_github import _routes, _source
    limited = (1, "gh: API rate limit exceeded for user ID 4242. (HTTP 403)")
    src = _source(_routes({("GET", "notifications?all=true"): limited}))
    with pytest.raises(RateLimited):
        await src.pull(None)
    secondary = _source(_routes({("POST", "repos/acme/widgets/issues/7/comments"): (1, "gh: You have exceeded a secondary rate limit (HTTP 403)")}))
    issue = ThreadRef("github", {"host": "", "repo": "acme/widgets", "subject": "Issue", "number": 7, "kind": "issue"})
    with pytest.raises(SendFailed):
        await secondary.reply(issue, "on it")   # the send path is unchanged: GitHub answered, nothing posted


# ── intervals and the pull budget ────────────────────────────────────────────

async def test_new_conversation_sources_default_to_150_and_existing_rows_keep_theirs(env, monkeypatch):
    from pydantic import ValidationError
    from database import db
    from schemas.inbox import SourcePatchRequest
    assert store.default_interval_s("slack") == 150
    assert store.default_interval_s("github") == 150
    assert store.default_interval_s("mail") == 900, "mail stays at 15 minutes"
    assert store.default_interval_s("feed", "feed") == 21_600

    monkeypatch.setattr(store, "_enabled_feeds", lambda: [])
    await fx.add_source("old", interval_s=900)                  # the person's existing source
    await runner.pull_source(await db.inbox_get_source("old"))
    await connect.update("old", enabled=True)
    await store.sync_feed_source()
    assert (await db.inbox_get_source("old"))["interval_s"] == 900, "no silent rewrite"

    assert SourcePatchRequest(interval_s=150).interval_s == 150
    with pytest.raises(ValidationError):
        SourcePatchRequest(interval_s=30)
    await connect.update("old", interval_s=150)                 # what the settings select sends
    assert (await db.inbox_get_source("old"))["interval_s"] == 150


async def test_pull_budget_never_exceeds_the_interval(env):
    seen: list[dict] = []
    base.register_source("budget", lambda cfg: seen.append(dict(cfg.options)) or env)
    for interval, options, budget in ((60, {}, 60), (150, {}, 120), (900, {}, 120),
                                      (150, {"pull_budget_s": 30}, 30), (150, {"pull_budget_s": 600}, 150)):
        await store.open_source({"id": "b", "kind": "budget", "backend": "x", "interval_s": interval,
                                 "config": json.dumps(options)})
        assert seen[-1]["pull_budget_s"] == budget, (interval, options)
    import core.inbox.sources.slack  # noqa: F401 — the real Slack source reads the capped option
    src = await store.open_source({"id": "s", "kind": "slack", "backend": "mcp:slack-mcp",
                                   "interval_s": 90, "config": "{}"})
    assert src._budget_s == 90


# ── latency ──────────────────────────────────────────────────────────────────

async def _stored(source_id: str, ext: str, *, stored_after_s: float, origin: str = "pull",
                  created_days_ago: float = 0.0) -> str:
    """An item that arrived *stored_after_s* seconds before it was stored."""
    from dataclasses import replace
    from database import db
    created = store.now() - timedelta(days=created_days_ago)
    msg = replace(fx.msg(ext), received_at=created - timedelta(seconds=stored_after_s))
    row = store.message_to_item_row(source_id, msg, Lane.REPLY, Lane.AWARE, origin=origin)
    row["created_at"] = store.ts(created)
    return (await db.inbox_insert_items([row]))[ext][0]


async def _draft(item_id: str, after_arrival_s: float) -> None:
    from database import db
    item = await db.inbox_get_item(item_id)
    at = store.parse_ts(item["received_at"]) + timedelta(seconds=after_arrival_s)
    for extra in (0, 3600):     # only the first draft counts
        await db.inbox_insert_draft({"id": store.new_id("dr"), "item_id": item_id, "text": "ok",
                                     "lang": "en", "note": "", "model": "m",
                                     "created_at": store.ts(at + timedelta(seconds=extra))})


async def test_sources_endpoint_reports_latency_percentiles(env, monkeypatch):
    import aiosqlite
    from database import db
    from database.sqlite import close_all_pools
    monkeypatch.setattr(store, "_enabled_feeds", lambda: [])
    await close_all_pools()
    async with aiosqlite.connect(str(db.db_path)) as conn:     # connected a day ago
        await conn.execute("UPDATE inbox_sources SET created_at = ? WHERE id = 's1'",
                           (store.ts(store.now() - timedelta(days=1)),))
        await conn.commit()
    await fx.add_source("quiet-source")
    ids = [await _stored("s1", f"e{k}", stored_after_s=10 * k) for k in range(1, 11)]
    await _draft(ids[0], 120)
    await _draft(ids[1], 600)
    await _stored("s1", "old", stored_after_s=99_999, created_days_ago=8)       # outside 7 days
    await _stored("s1", "sub", stored_after_s=99_999, origin="submit")          # not a pulled message
    await _stored("s1", "backfill", stored_after_s=2 * 86400)                   # arrived before connecting
    async with fx.client() as http:
        sources = {s["id"]: s for s in (await http.get("/api/inbox/sources")).json()}
    lat = sources["s1"]["latency"]
    assert (lat["stored_p50_s"], lat["stored_p90_s"], lat["stored_n"]) == (50, 90, 10)
    assert (lat["draft_p50_s"], lat["draft_p90_s"], lat["draft_n"]) == (120, 600, 2)
    assert lat["days"] == 7
    assert sources["quiet-source"]["latency"] is None, "no item stored: no figures"


async def test_a_failing_latency_query_still_lists_the_sources(env, monkeypatch):
    from database import db
    monkeypatch.setattr(store, "_enabled_feeds", lambda: [])

    async def broken(*_a, **_k):
        raise RuntimeError("disk")

    monkeypatch.setattr(db, "inbox_latency_samples", broken)
    async with fx.client() as http:
        r = await http.get("/api/inbox/sources")
    assert r.status_code == 200 and r.json()[0]["latency"] is None
