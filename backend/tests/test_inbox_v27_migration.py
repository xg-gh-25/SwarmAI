"""Migrations v26 (Inbox Bot), v27 (inbox_sources.failing_s) and v28 (inbox_send_buttons),
built in parallel and first numbered 26, 26 and 27.

Question: from a store at v25, at main's v26 (owner feedback, draft evidence) and at the
v26 an earlier build of the stalled-source change stamped (failing_s only), does opening
it end at the current version with all three additions and its rows unchanged?
"""
from __future__ import annotations

import asyncio
import sqlite3

import pytest

from database.sqlite import CURRENT_SCHEMA_VERSION, SQLiteDatabase


def _open(path) -> None:
    asyncio.run(SQLiteDatabase(path).initialize())


def _cols(c, table) -> set:
    return {r[1] for r in c.execute(f"PRAGMA table_info({table})")}


@pytest.mark.parametrize("drop_table, drop_cols, version", [
    (True, (("inbox_drafts", "evidence"), ("inbox_sources", "failing_s")), 25),
    (False, (("inbox_sources", "failing_s"),), 26),                  # main's v26
    (True, (("inbox_drafts", "evidence"),), 26),                     # the earlier build's v26
    (False, (("inbox_sources", "failing_s"),), 27),                  # the Send-button build's v27
])
def test_v27_ends_with_every_addition(tmp_path, drop_table, drop_cols, version):
    db = tmp_path / "data.db"
    _open(db)
    with sqlite3.connect(db) as c:
        c.execute("INSERT INTO inbox_sources (id, kind, backend, category, interval_s, created_at, updated_at) "
                  "VALUES ('s1', 'slack', 'mcp:x', 'conversation', 300, '2026-11-29', '2026-11-29')")
        if drop_table:
            c.execute("DROP TABLE inbox_owner_feedback")
        c.execute("DROP TABLE inbox_send_buttons")
        for table, col in drop_cols:
            c.execute(f"ALTER TABLE {table} DROP COLUMN {col}")
        c.execute(f"PRAGMA user_version = {version}")
    _open(db)
    with sqlite3.connect(db) as c:
        assert c.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION >= 28
        assert "failing_s" in _cols(c, "inbox_sources")
        assert "evidence" in _cols(c, "inbox_drafts")
        assert _cols(c, "inbox_owner_feedback")
        assert _cols(c, "inbox_send_buttons")
        assert c.execute("SELECT id, kind FROM inbox_sources").fetchall() == [("s1", "slack")]
