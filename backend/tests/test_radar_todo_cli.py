"""The radar skill's CLI (todo_db.py): reads from data.db, every write that makes or
closes a ToDo through the daemon (design docs/design/2026-12-24-todo-admission-and-close-
judge.md §3.1, §4), so the admission checks and the close judge bind it as they bind
every other writer; it writes no ai_detected and no manual ToDo."""
from __future__ import annotations

import json
import sqlite3

from tests.radar_cli_helpers import agent_key, cli, daemon

#: the fields every ToDo an agent adds carries (core/todo_admission)
_ADMITTED = ("--priority", "medium", "--priority-reason", "the person asked for it today",
             "--owner", "person", "--person-reason", "intent", "--next-step", "reply to the review",
             "--acceptance", "the review has the person's answer")


def _rows(data_dir, where="1=1", *params):
    conn = sqlite3.connect(data_dir / "data.db")
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(f"SELECT * FROM todos WHERE {where}", params)]
    finally:
        conn.close()


def test_add_refuses_ai_detected_and_manual_and_writes_nothing(tmp_path):
    (tmp_path / "data.db").touch()                    # the CLI refuses a missing store
    for source_type in ("ai_detected", "manual"):
        out = cli(tmp_path, None, "add", "--title", "x", "--source-type", source_type, *_ADMITTED)
        assert out.returncode != 0 and "invalid choice" in out.stderr
    out = cli(tmp_path, None, "add", "--title", "x", "--priority", "none", "--owner", "person",
              "--priority-reason", "r")
    assert out.returncode != 0 and "invalid choice" in out.stderr     # none is never written
    out = cli(tmp_path, None, "add", "--title", "x", "--priority", "low", "--priority-reason", "r")
    assert out.returncode != 0 and "--owner" in out.stderr
    assert (tmp_path / "data.db").stat().st_size == 0                  # nothing was written


def test_add_with_no_daemon_writes_nothing(tmp_path, client):
    with daemon(client, tmp_path) as (data_dir, _port):
        before = len(_rows(data_dir))
        out = cli(data_dir, 9, "add", "--title", "nobody answers", *_ADMITTED, key=agent_key())
        assert out.returncode != 0 and "daemon did not answer" in out.stderr
        assert len(_rows(data_dir)) == before


def test_add_keeps_one_open_todo_per_source_ref_and_stores_conditions(tmp_path, client):
    with daemon(client, tmp_path) as (data_dir, port):
        key = agent_key()
        first = cli(data_dir, port, "add", "--title", "Reminder: review 7", "--source-type", "email",
                    "--source-ref", "https://X.test/review/7/", "--expires", "2999-12-20", *_ADMITTED,
                    key=key)
        assert first.returncode == 0, first.stderr
        again = cli(data_dir, port, "add", "--title", "Second reminder, other words", "--source-type",
                    "email", "--source-ref", "https://x.test/review/7#top", *_ADMITTED, key=key)
        assert again.returncode == 0, again.stderr
        rows = _rows(data_dir, "source_ref = ?", "https://x.test/review/7")
        assert len(rows) == 1
        assert json.loads(rows[0]["done_when"]) == {"kind": "date", "at": "2999-12-20", "then": "expire"}
        assert rows[0]["owner"] == "person" and rows[0]["person_reason"] == "intent"
        assert rows[0]["priority"] == "medium" and rows[0]["source_type"] == "email"
        todo_id = rows[0]["id"]
        cond = '{"kind": "swarm_out_run", "ref": "so_0123456789ab"}'
        assert cli(data_dir, port, "update", todo_id[:8], "--done-when", cond).returncode == 0
        assert json.loads(_rows(data_dir, "id = ?", todo_id)[0]["done_when"])["kind"] == "swarm_out_run"
        assert cli(data_dir, port, "update", todo_id[:8], "--done-when", "clear").returncode == 0
        assert _rows(data_dir, "id = ?", todo_id)[0]["done_when"] is None
        bad = cli(data_dir, port, "add", "--title", "x", "--done-when", '{"kind": "review"}', *_ADMITTED,
                  key=key)
        assert bad.returncode != 0 and "ref" in bad.stderr


def test_add_refuses_a_condition_the_daemon_would_refuse(tmp_path):
    """The condition is checked with the daemon's own rules before anything is sent: one the
    sweep could never use, or a date already past, is refused."""
    (tmp_path / "data.db").touch()
    for bad in ('{"kind": "swarm_out_run", "ref": "x", "states": ["merged"]}',
                '{"kind": "review", "ref": "r1"}', '{"kind": "review", "ref": "a b", "states": ["merged"]}',
                '{"kind": "date", "at": "2020-01-01"}', '{"kind": "date", "at": "2999-01-01", "x": 1}'):
        out = cli(tmp_path, None, "add", "--title", "x", "--done-when", bad, *_ADMITTED)
        assert out.returncode != 0, bad
        assert "daemon did not answer" not in out.stderr, bad          # refused before any send
    assert cli(tmp_path, None, "add", "--title", "x", "--expires", "2020-01-01", *_ADMITTED).returncode != 0


def test_a_date_is_given_only_when_the_todo_is_made(tmp_path, client):
    with daemon(client, tmp_path) as (data_dir, port):
        made = cli(data_dir, port, "add", "--title", "date only on add", "--expires", "2999-01-01",
                   *_ADMITTED, key=agent_key())
        assert made.returncode == 0, made.stderr
        todo_id = _rows(data_dir, "title = ?", "date only on add")[0]["id"]
        out = cli(data_dir, port, "update", todo_id[:8], "--done-when",
                  '{"kind": "date", "at": "2999-02-01"}')
        assert out.returncode != 0 and "when the ToDo is made" in out.stderr
        assert cli(data_dir, port, "update", todo_id[:8], "--expires", "2999-02-01").returncode != 0
        assert cli(data_dir, port, "add", "--title", "x", "--done-when",
                   '{"kind": "date", "at": "2999-01-01", "then": "done"}', *_ADMITTED).returncode != 0


def test_update_sets_no_review_mark(tmp_path, client):
    with daemon(client, tmp_path) as (data_dir, port):
        made = cli(data_dir, port, "add", "--title", "no review mark", *_ADMITTED, key=agent_key())
        assert made.returncode == 0, made.stderr
        todo_id = _rows(data_dir, "title = ?", "no review mark")[0]["id"]
        assert cli(data_dir, port, "update", todo_id[:8], "--linked-context",
                   '{"notes": "x", "review_suggested_then": "expire", "close_judge": {"rounds": 0}}'
                   ).returncode == 0
        ctx = json.loads(_rows(data_dir, "id = ?", todo_id)[0]["linked_context"])
        assert ctx["notes"] == "x" and "review_suggested_then" not in ctx and "close_judge" not in ctx
