"""The radar skill's direct-SQLite CLI writes no ai_detected ToDo (design
docs/design/2026-10-31-continue-lookback-todo.md D2): a model-written ToDo goes
through the backend's create gate, which this CLI cannot apply."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "s_radar-todo" / "scripts" / "todo_db.py"


def test_add_refuses_ai_detected_and_writes_nothing(tmp_path):
    import sqlite3
    db = tmp_path / "data.db"
    sqlite3.connect(db).close()                       # the CLI refuses a missing store
    env = {"SWARM_DATA_DIR": str(tmp_path), "PATH": "/usr/bin:/bin"}
    out = subprocess.run([sys.executable, str(SCRIPT), "add", "--title", "x",
                          "--source-type", "ai_detected"], env=env, capture_output=True,
                         text=True, timeout=60)
    assert out.returncode != 0 and "invalid choice" in out.stderr
    tables = sqlite3.connect(db).execute("SELECT name FROM sqlite_master").fetchall()
    assert tables == []                               # nothing was written


def _store(tmp_path):
    """A data.db with the daemon's own schema (the CLI writes into it directly). Made on a
    thread of its own, so this test's thread keeps its event loop (RP62)."""
    import asyncio
    import threading
    from database.sqlite import SQLiteDatabase
    worker = threading.Thread(target=lambda: asyncio.run(
        SQLiteDatabase(db_path=str(tmp_path / "data.db")).initialize()))
    worker.start()
    worker.join(60)
    return tmp_path / "data.db"


def _cli(tmp_path, *args):
    env = {"SWARM_DATA_DIR": str(tmp_path), "PATH": "/usr/bin:/bin"}
    return subprocess.run([sys.executable, str(SCRIPT), *args], env=env, capture_output=True,
                          text=True, timeout=60)


def test_add_keeps_one_open_todo_per_source_ref_and_stores_conditions(tmp_path):
    import json
    import sqlite3
    db = _store(tmp_path)
    first = _cli(tmp_path, "add", "--title", "Reminder: review 7", "--source-type", "email",
                 "--source-ref", "https://X.test/review/7/", "--expires", "2999-12-20")
    assert first.returncode == 0, first.stderr
    again = _cli(tmp_path, "add", "--title", "Second reminder, other words", "--source-type",
                 "email", "--source-ref", "https://x.test/review/7#top")
    assert again.returncode == 0 and "Already on Radar" in again.stdout
    rows = sqlite3.connect(db).execute(
        "SELECT title, source_ref, done_when FROM todos").fetchall()
    assert len(rows) == 1
    assert rows[0][1] == "https://x.test/review/7"
    assert json.loads(rows[0][2]) == {"kind": "date", "at": "2999-12-20", "then": "expire"}
    todo_id = sqlite3.connect(db).execute("SELECT id FROM todos").fetchone()[0]
    cond = '{"kind": "swarm_out_run", "ref": "so_0123456789ab"}'
    assert _cli(tmp_path, "update", todo_id[:8], "--done-when", cond).returncode == 0
    stored = sqlite3.connect(db).execute("SELECT done_when FROM todos").fetchone()[0]
    assert json.loads(stored)["kind"] == "swarm_out_run"
    assert _cli(tmp_path, "update", todo_id[:8], "--done-when", "clear").returncode == 0
    assert sqlite3.connect(db).execute("SELECT done_when FROM todos").fetchone()[0] is None
    bad = _cli(tmp_path, "add", "--title", "x", "--done-when", '{"kind": "review"}')
    assert bad.returncode != 0 and "ref" in bad.stderr
    assert sqlite3.connect(db).execute("SELECT COUNT(*) FROM todos").fetchone()[0] == 1


def test_add_refuses_a_condition_the_daemon_would_refuse(tmp_path):
    """The CLI writes data.db itself, so it checks a condition with the daemon's rules: one
    the sweep could never use, or a date already past, is refused and nothing is written."""
    import sqlite3
    db = _store(tmp_path)
    for bad in ('{"kind": "swarm_out_run", "ref": "x", "states": ["merged"]}',
                '{"kind": "review", "ref": "r1"}', '{"kind": "review", "ref": "a b", "states": ["merged"]}',
                '{"kind": "date", "at": "2020-01-01"}', '{"kind": "date", "at": "2999-01-01", "x": 1}'):
        out = _cli(tmp_path, "add", "--title", "x", "--done-when", bad)
        assert out.returncode != 0, bad
    assert _cli(tmp_path, "add", "--title", "x", "--expires", "2020-01-01").returncode != 0
    assert sqlite3.connect(db).execute("SELECT COUNT(*) FROM todos").fetchone()[0] == 0


def test_add_on_a_database_an_older_daemon_has_not_migrated(tmp_path):
    """Without the new columns a plain add still works; one that needs them says what to do."""
    import sqlite3
    db = tmp_path / "data.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE todos (id TEXT PRIMARY KEY, workspace_id TEXT, title TEXT, "
                 "description TEXT, source TEXT, source_type TEXT, status TEXT, priority TEXT, "
                 "due_date TEXT, linked_context TEXT, task_id TEXT, review_state TEXT, "
                 "created_at TEXT, updated_at TEXT)")
    conn.commit()
    conn.close()
    assert _cli(tmp_path, "add", "--title", "plain").returncode == 0
    out = _cli(tmp_path, "add", "--title", "about", "--source-ref", "https://x.test/r/1")
    assert out.returncode != 0 and "restart SwarmAI" in out.stderr
    assert sqlite3.connect(db).execute("SELECT COUNT(*) FROM todos").fetchone()[0] == 1


def test_a_date_is_given_only_when_the_todo_is_made(tmp_path):
    import sqlite3
    db = _store(tmp_path)
    assert _cli(tmp_path, "add", "--title", "n", "--expires", "2999-01-01").returncode == 0
    todo_id = sqlite3.connect(db).execute("SELECT id FROM todos").fetchone()[0]
    out = _cli(tmp_path, "update", todo_id[:8], "--done-when", '{"kind": "date", "at": "2999-02-01"}')
    assert out.returncode != 0 and "when the ToDo is made" in out.stderr
    assert _cli(tmp_path, "update", todo_id[:8], "--expires", "2999-02-01").returncode != 0
    assert _cli(tmp_path, "add", "--title", "x", "--done-when",
                '{"kind": "date", "at": "2999-01-01", "then": "done"}').returncode != 0


def test_update_sets_no_review_mark(tmp_path):
    import json
    import sqlite3
    db = _store(tmp_path)
    assert _cli(tmp_path, "add", "--title", "n").returncode == 0
    todo_id = sqlite3.connect(db).execute("SELECT id FROM todos").fetchone()[0]
    assert _cli(tmp_path, "update", todo_id[:8], "--linked-context",
                '{"notes": "x", "review_suggested_then": "expire"}').returncode == 0
    ctx = json.loads(sqlite3.connect(db).execute("SELECT linked_context FROM todos").fetchone()[0])
    assert ctx == {"notes": "x"}
