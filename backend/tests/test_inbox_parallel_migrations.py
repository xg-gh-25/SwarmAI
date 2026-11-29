"""Migrations v26 (Inbox Bot), v27 (inbox_sources.failing_s), v28 (inbox_send_buttons),
v29 (inbox_drafts.target, target_sha: the Bots ladder), built in parallel and first
numbered 26, 26, 27 and 27, and v30 (inbox_drafts.shown_at, shown_sha: a draft the app
displayed, which a Slack Send button needs).

Question: from a store at v25, at main's v26 (owner feedback, draft evidence), at the v26
an earlier build of the stalled-source change stamped (failing_s only), at the Send-button
build's v27, at the ladder build's v27 (draft target only), at v28 and at v29, does opening
it end at the current version with every addition, its rows unchanged and no draft shown?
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


_TARGET = (("inbox_drafts", "target"), ("inbox_drafts", "target_sha"))
_SHOWN = (("inbox_drafts", "shown_at"), ("inbox_drafts", "shown_sha"))


@pytest.mark.parametrize("drop_table, drop_cols, buttons, version", [
    (True, (("inbox_drafts", "evidence"), ("inbox_sources", "failing_s"), *_TARGET, *_SHOWN), False, 25),
    (False, (("inbox_sources", "failing_s"), *_TARGET, *_SHOWN), False, 26),  # main's v26
    (True, (("inbox_drafts", "evidence"), *_TARGET, *_SHOWN), False, 26),     # the earlier build's v26
    (False, (("inbox_sources", "failing_s"), *_TARGET, *_SHOWN), True, 27),   # the Send-button build's v27
    (False, (("inbox_sources", "failing_s"), *_SHOWN), False, 27),            # the ladder build's v27
    (False, (*_TARGET, *_SHOWN), True, 28),                                   # main's v28
    (False, _SHOWN, True, 29),                                                # main's v29
])
def test_migrations_end_with_every_addition(tmp_path, drop_table, drop_cols, buttons, version):
    db = tmp_path / "data.db"
    _open(db)
    with sqlite3.connect(db) as c:
        c.execute("INSERT INTO inbox_sources (id, kind, backend, category, interval_s, created_at, updated_at) "
                  "VALUES ('s1', 'slack', 'mcp:x', 'conversation', 300, '2026-11-29', '2026-11-29')")
        c.execute("INSERT INTO inbox_drafts (id, item_id, text, created_at) VALUES ('d1', 'i1', 'hi', 'x')")
        if drop_table:
            c.execute("DROP TABLE inbox_owner_feedback")
        if not buttons:
            c.execute("DROP TABLE inbox_send_buttons")
        for table, col in drop_cols:
            c.execute(f"ALTER TABLE {table} DROP COLUMN {col}")
        c.execute(f"PRAGMA user_version = {version}")
    _open(db)
    with sqlite3.connect(db) as c:
        assert c.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION >= 30
        assert {"target", "target_sha", "shown_at", "shown_sha"} <= _cols(c, "inbox_drafts")
        assert c.execute("SELECT id, text, target, target_sha, shown_at, shown_sha "
                         "FROM inbox_drafts").fetchall() == [("d1", "hi", "{}", "", None, "")]
        assert "failing_s" in _cols(c, "inbox_sources")
        assert "evidence" in _cols(c, "inbox_drafts")
        assert _cols(c, "inbox_owner_feedback")
        assert _cols(c, "inbox_send_buttons")
        assert c.execute("SELECT id, kind FROM inbox_sources").fetchall() == [("s1", "slack")]
