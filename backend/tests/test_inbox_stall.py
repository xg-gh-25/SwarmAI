"""A source that silently stopped pulling reaches the owner (core/inbox/health.py; design
2026-11-20-inbox §9).

Invariants under test:

- an enabled conversation source with health ``error`` whose run of failed pulls covers more
  than max(3 x interval, 30 min) of pull-window time is exactly one BLOCKING Needs You item
  ``inbox:<id>``, carrying the fix the runner kept; the next successful pull ends it;
- a shorter failure, time outside the pull window, a gap when nobody pulled (one failure
  after a quiet weekend), a rate limit, a feed / disabled / healthy / read-only source give
  none;
- the row (``store.source_out``) says since when it has not been read and its error in plain
  words;
- an ``mcp:<server>`` failure that most likely means an expired sign-in (an ``McpTimeout``,
  an auth-like text) keeps a fix read from that server's MCP configuration: the Midway
  sign-in for a Midway-authenticated server, its credential env variable by name (never its
  value), else signing the server in again; any other failure keeps no fix;
- an error with no message keeps its class and code, never a token-like code.
"""
from __future__ import annotations

import json
from datetime import datetime, time as dtime, timedelta
from pathlib import Path

import pytest

from core import attention_authority as aa
from core import mcp_stdio_client
from core.inbox import health, runner, store
from core.inbox.sources import common
from core.inbox.sources.common import SourceUnavailable
from core.mcp_stdio_client import McpServerSpec, McpTimeout, McpUnavailable
from schemas.inbox import SourceOut
from tests import inbox_fakes as fx

ALL_DAY = (dtime(0, 0), dtime(23, 59, 59, 999999))
WINDOW = (dtime(7, 0), dtime(22, 0))
SERVER = "work-slack"


def _spec(command: str = "/opt/bin/slack-mcp", env: dict | None = None,
          args: tuple = ()) -> McpServerSpec:
    return McpServerSpec(id=SERVER, command=command, args=args, env=dict(env or {}))


@pytest.fixture
async def env(monkeypatch, tmp_path):
    """A fake conversation source ``s1`` behind ``mcp:work-slack`` (interval 150 s), the
    runner's window all day, and the server's MCP configuration a Midway-authenticated
    toolbox server on a machine with a Midway sign-in."""
    from database import db
    await fx.clear()
    fake = fx.install(fx.FakeSource())
    stamp = store.ts(store.now())
    await db.inbox_put_source({
        "id": "s1", "kind": "fake", "backend": f"mcp:{SERVER}", "category": "conversation",
        "config": "{}", "enabled": 1, "interval_s": 150, "cursor": None,
        "me": store.identity_to_json(fx.ME), "can_send": 1, "health": "ok", "fix": "",
        "last_pull_at": None, "last_attempt_at": None, "last_error": "",
        "created_at": stamp, "updated_at": stamp})
    monkeypatch.setattr(runner, "pull_window", lambda: ALL_DAY)
    toolbox = tmp_path / ".toolbox" / "bin"
    toolbox.mkdir(parents=True)
    (tmp_path / ".midway").mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(mcp_stdio_client, "resolve_server",
                        lambda server_id, workspace=None: _spec(str(toolbox / "slack-mcp")))
    yield fake


async def _row() -> dict:
    from database import db
    return await db.inbox_get_source("s1")


def _items(row: dict) -> list:
    return [i for i in aa._inbox_source_items([row]) if i.id == f"inbox:{row['id']}"]


async def _pull(at: datetime) -> str:
    return await runner.pull_source(await _row(), at=at)


async def _fail_times(fake, start: datetime, times: list[datetime], exc: BaseException) -> None:
    """A successful pull at *start*, then a failed pull at each of *times*."""
    fake.pull_error = None
    assert await _pull(start) == "ok"
    fake.pull_error = exc
    for t in times:
        assert await _pull(t) == "error"


def _every(start: datetime, step_min: float, n: int) -> list[datetime]:
    return [start + timedelta(minutes=step_min * k) for k in range(1, n + 1)]


def _timeout() -> McpTimeout:
    return McpTimeout(f"{SERVER}: no answer to tools/call within 30.0s")


# ── Needs You ────────────────────────────────────────────────────────────────

async def test_mcp_timeouts_past_threshold_make_one_blocking_item_with_fix(env):
    t0 = store.now()
    # failures every 2.5 min (the interval): the 15th covers 35 min of failing
    await _fail_times(env, t0, _every(t0, 2.5, 15), _timeout())
    row = await _row()
    assert row["health"] == "error" and row["last_error"].startswith("McpTimeout: ")
    assert row["failing_s"] == pytest.approx(35 * 60)
    assert row["fix"] == common.source_text(
        "mcp_likely_signin", server=SERVER, fix=common.source_text("mcp_mwinit"))
    items = aa._inbox_source_items([row])
    assert len(items) == 1
    item = items[0]
    assert (item.id, item.source, item.tier, item.brain) == ("inbox:s1", "inbox", aa.TIER_BLOCKING, None)
    since = store.parse_ts(row["last_pull_at"])
    when = since.astimezone().strftime("%Y-%m-%d %H:%M")
    assert f"has not been read since {when}" in item.title
    assert common.source_text("mcp_mwinit") in item.title
    assert common.source_text("mcp_mwinit") in item.dispatch["message"]
    assert item.detail == f'MCP server "{SERVER}" did not answer in time'
    assert item.since == since.isoformat()
    assert aa.handler_of(item) == aa.HANDLER_AGENT   # a stalled channel is Swarm's to fix


async def test_next_successful_pull_clears_the_item(env):
    t0 = store.now()
    times = _every(t0, 2.5, 15)
    await _fail_times(env, t0, times, _timeout())
    assert len(_items(await _row())) == 1
    env.pull_error = None
    assert await _pull(times[-1] + timedelta(minutes=2.5)) == "ok"
    row = await _row()
    assert _items(row) == [] and row["failing_s"] == 0 and row["fix"] == ""
    assert store.source_out(row)["stalled_since"] is None
    # a new failure starts a new streak: one failure is no stall
    env.pull_error = _timeout()
    assert await _pull(times[-1] + timedelta(minutes=5)) == "error"
    assert _items(await _row()) == []


async def test_failing_less_than_threshold_gives_none(env):
    t0 = store.now()
    await _fail_times(env, t0, _every(t0, 2.5, 12), _timeout())   # 27.5 min of failing
    row = await _row()
    assert row["failing_s"] == pytest.approx(27.5 * 60) and _items(row) == [], "30 minutes at the least"
    # a longer interval: 3 intervals (45 min at 900 s), not 30 minutes, is the threshold
    assert _items({**row, "interval_s": 900, "failing_s": 40 * 60}) == []
    assert len(_items({**row, "interval_s": 900, "failing_s": 46 * 60})) == 1


def _local(day: int, hour: int, minute: int) -> datetime:
    return datetime(2026, 11, day, hour, minute).astimezone()


async def test_one_failure_after_a_quiet_weekend_is_not_a_stall(env, monkeypatch):
    """The last success on Friday evening, the machine asleep until Monday: the first
    failures on Monday morning count from Monday, not from Friday."""
    monkeypatch.setattr(runner, "pull_window", lambda: WINDOW)
    await _fail_times(env, _local(27, 18, 0), [_local(30, 9, 0), _local(30, 9, 2)], _timeout())
    row = await _row()
    assert row["failing_s"] == pytest.approx(120) and _items(row) == []
    # failing before the weekend too: the gap adds at most two intervals, never the weekend
    await _fail_times(env, _local(27, 21, 40), [_local(27, 21, 50), _local(30, 7, 0)], _timeout())
    row = await _row()
    assert row["failing_s"] == pytest.approx(2 * 150) and _items(row) == []


async def test_time_outside_the_pull_window_is_not_counted(env, monkeypatch):
    from database import db
    monkeypatch.setattr(runner, "pull_window", lambda: WINDOW)
    await db.inbox_update_source("s1", store.ts(store.now()), interval_s=1800)   # threshold 90 min
    # 21:30 -> 07:59 the next day: 10.5 h of wall clock, 59 min inside 07:00-22:00
    fails = [_local(27, 21, 30), _local(27, 21, 59), _local(28, 7, 29), _local(28, 7, 59)]
    await _fail_times(env, _local(27, 21, 0), fails, _timeout())
    row = await _row()
    assert row["failing_s"] == pytest.approx(89 * 60) and _items(row) == []
    assert await _pull(_local(28, 8, 29)) == "error"
    assert len(_items(await _row())) == 1
    assert health.window_seconds(_local(27, 21, 50), _local(28, 7, 10), WINDOW) == 20 * 60


def _stall_row(**over) -> dict:
    row = {"id": "s1", "kind": "slack", "backend": f"mcp:{SERVER}", "category": "conversation",
           "enabled": 1, "interval_s": 150, "health": "error", "fix": "", "failing_s": 3600.0,
           "last_error": f"McpTimeout: {SERVER}: no answer to tools/call within 30.0s",
           "last_pull_at": store.ts(_local(20, 9, 0)), "last_attempt_at": None, "created_at": None}
    row.update(over)
    return row


def test_feed_disabled_and_healthy_sources_give_none():
    assert len(_items(_stall_row())) == 1
    for over in ({"category": "feed"}, {"enabled": 0}, {"health": "ok"}, {"health": "read_only"},
                 {"failing_s": None}):
        assert _items(_stall_row(**over)) == [], over
    # never pulled: since it was added; no readable time at all gives nothing
    assert len(_items(_stall_row(last_pull_at=None, created_at=store.ts(_local(20, 9, 0))))) == 1
    assert _items(_stall_row(last_pull_at=None, created_at="t")) == []


async def test_a_rate_limit_ends_the_streak(env):
    from core.inbox.sources.common import RateLimited
    t0 = store.now()
    times = _every(t0, 2.5, 15)
    await _fail_times(env, t0, times, _timeout())
    env.pull_error = RateLimited("slow down", retry_after=60)
    await _pull(times[-1] + timedelta(minutes=2.5))
    row = await _row()
    assert row["failing_s"] == 0 and row["health"] == "ok" and _items(row) == []


def test_auth_failed_keeps_its_own_single_item():
    items = _items(_stall_row(health="auth_failed", fix="gh auth login"))
    assert len(items) == 1 and "needs signing in again — gh auth login" in items[0].title


async def test_stalled_row_shows_since_and_problem(env):
    t0 = store.now()
    await _fail_times(env, t0, _every(t0, 2.5, 15), _timeout())
    row = await _row()
    out = store.source_out(row)
    assert out["stalled_since"] == row["last_pull_at"]
    assert out["problem"] == f'MCP server "{SERVER}" did not answer in time'
    assert out["fix"] == row["fix"] and out["last_pull_at"] == row["last_pull_at"]
    SourceOut(**out)
    assert store.source_out({**row, "failing_s": 600})["stalled_since"] is None
    other = {**row, "backend": "gh", "last_error": "RuntimeError: network down"}
    assert health.plain_problem(other) == "network down"


async def test_collector_reads_error_rows_from_the_database():
    """The real collector over data.db: a long streak is one item, a short one none."""
    import sqlite3
    from config import get_app_data_dir
    from database.sqlite import SQLiteDatabase, close_all_pools
    path = Path(get_app_data_dir()) / "data.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    await SQLiteDatabase(db_path=str(path)).initialize()
    await close_all_pools()
    old, fresh = store.ts(store.now() - timedelta(days=2)), store.ts(store.now())
    conn = sqlite3.connect(path)
    for sid, streak in (("long", 4000.0), ("short", 100.0)):
        conn.execute(
            "INSERT INTO inbox_sources (id, kind, backend, category, config, enabled, interval_s, "
            "health, fix, last_error, last_pull_at, last_attempt_at, failing_s, created_at, "
            "updated_at) VALUES (?, 'slack', 'mcp:x', 'conversation', '{}', 1, 150, 'error', "
            "'renew it', 'McpTimeout: x: no answer', ?, ?, ?, ?, ?)",
            (sid, old, fresh, streak, old, fresh))
    conn.commit()
    conn.close()
    items = aa._collect_inbox_sources()
    assert [(i.id, i.tier) for i in items] == [("inbox:long", aa.TIER_BLOCKING)]
    assert "renew it" in items[0].title


# ── the fix line, from the MCP configuration ─────────────────────────────────

def test_midway_config_gives_mwinit_fix(monkeypatch, tmp_path):
    midway_fix = common.source_text("mcp_mwinit")
    toolbox = tmp_path / ".toolbox" / "bin" / "slack-mcp"
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

    def configured(spec):
        monkeypatch.setattr(mcp_stdio_client, "resolve_server", lambda sid, workspace=None: spec)
        return common.likely_signin_fix(SERVER)

    # a toolbox command counts only on a machine with a Midway sign-in
    assert midway_fix not in configured(_spec(str(toolbox)))
    (tmp_path / ".midway").mkdir()
    line = configured(_spec(str(toolbox)))
    assert line == common.source_text("mcp_likely_signin", server=SERVER, fix=midway_fix)
    # the configuration naming Midway (here in its args) counts anywhere
    assert midway_fix in configured(_spec("/opt/bin/slack-mcp", args=("--auth", "midway")))


def test_other_config_names_the_key_never_its_value_nor_mwinit(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    fake_value = "xo" + "xp-" + "1" * 10 + "-" + "a" * 16   # built here: no literal token in the source
    monkeypatch.setattr(mcp_stdio_client, "resolve_server", lambda sid, workspace=None: _spec(
        "npx", env={"SLACK_TOKEN": fake_value, "LOG_LEVEL": "info"}))
    line = common.likely_signin_fix(SERVER)
    assert "SLACK_TOKEN" in line and fake_value not in line and "LOG_LEVEL" not in line
    assert common.source_text("mcp_mwinit") not in line
    monkeypatch.setattr(mcp_stdio_client, "resolve_server", lambda sid, workspace=None: _spec("npx"))
    assert common.likely_signin_fix(SERVER) == common.source_text(
        "mcp_likely_signin", server=SERVER, fix=common.source_text("mcp_relogin", server=SERVER))


def test_unreadable_config_gives_the_generic_line(monkeypatch):
    def missing(sid, workspace=None):
        raise McpUnavailable("no enabled MCP server")
    monkeypatch.setattr(mcp_stdio_client, "resolve_server", missing)
    assert common.likely_signin_fix(SERVER) == common.source_text(
        "mcp_likely_signin", server=SERVER, fix=common.source_text("mcp_relogin", server=SERVER))


async def test_non_mcp_or_other_error_keeps_fix_empty(env):
    env.pull_error = RuntimeError("boom")
    assert await runner.pull_source(await _row()) == "error"
    assert (await _row())["fix"] == "", "not a sign-in-like failure"
    env.pull_error = _timeout()
    row = {**await _row(), "backend": "test"}
    assert await runner.pull_source(row) == "error"
    assert (await _row())["fix"] == "", "not an MCP-backed source"


async def test_auth_like_text_and_a_wrapped_timeout_also_get_the_fix(env):
    env.pull_error = SourceUnavailable("search: HTTP 401 Unauthorized")
    assert await runner.pull_source(await _row()) == "error"
    assert common.source_text("mcp_mwinit") in (await _row())["fix"]
    try:
        raise SourceUnavailable("search failed") from _timeout()
    except SourceUnavailable as exc:
        env.pull_error = exc
    await runner.pull_source(await _row())
    assert common.source_text("mcp_mwinit") in (await _row())["fix"]


# ── an error with no message ─────────────────────────────────────────────────

class _Coded(Exception):
    def __init__(self, code):
        super().__init__()
        self.code = code


async def test_error_without_message_keeps_class_and_code(env):
    env.pull_error = _Coded(503)
    await runner.pull_source(await _row())
    assert (await _row())["last_error"] == "_Coded (code 503)"
    try:
        raise SourceUnavailable() from ConnectionResetError()
    except SourceUnavailable as exc:
        env.pull_error = exc
    await runner.pull_source(await _row())
    assert (await _row())["last_error"] == "SourceUnavailable from ConnectionResetError"
    token_like = "gh" + "p_" + "abcdefghijklmnopqrstuvwxyz0123456789"
    env.pull_error = _Coded(token_like)
    await runner.pull_source(await _row())
    row = await _row()
    assert row["last_error"] == "_Coded" and token_like not in json.dumps(row)


async def test_a_fix_that_cannot_be_worked_out_never_loses_the_error(env, monkeypatch):
    def broken(server_id):
        raise RuntimeError("pool is shut down")
    monkeypatch.setattr(common, "likely_signin_fix", broken)
    env.pull_error = _timeout()
    assert await runner.pull_source(await _row()) == "error"
    row = await _row()
    assert row["health"] == "error" and row["last_error"].startswith("McpTimeout: ") and row["fix"] == ""
