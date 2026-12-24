"""Needs You shows only the person's stale ToDos (attention_authority._collect_stale_todos,
design docs/design/2026-12-24-todo-admission-and-close-judge.md §5, §9 row 8): a ToDo of
Swarm's left untouched is Swarm's own matter, whether its owner is stored or read from
where it came from."""
from __future__ import annotations

import sqlite3

from core import attention_authority as aa

OLD = "2026-01-01T00:00:00"


def _store(data_dir, rows, *, owner_column=True):
    cols = "id TEXT, title TEXT, status TEXT, review_state TEXT, source_type TEXT, source TEXT, " \
           "created_at TEXT, updated_at TEXT" + (", owner TEXT" if owner_column else "")
    conn = sqlite3.connect(data_dir / "data.db")
    conn.execute(f"CREATE TABLE todos ({cols})")
    for r in rows:
        keys = ["id", "title", "status", "review_state", "source_type", "source", "created_at",
                "updated_at"] + (["owner"] if owner_column else [])
        conn.execute(f"INSERT INTO todos ({', '.join(keys)}) VALUES ({', '.join('?' for _ in keys)})",
                     [r.get(k) for k in keys])
    conn.commit()
    conn.close()


def _row(tid, owner=None, source_type="chat", source=None, status="pending"):
    return {"id": tid, "title": f"title {tid}", "status": status, "review_state": None,
            "source_type": source_type, "source": source, "created_at": OLD, "updated_at": OLD,
            "owner": owner}


def _stale(monkeypatch, data_dir):
    monkeypatch.setattr(aa, "get_app_data_dir", lambda: str(data_dir))
    return aa._collect_stale_todos()


def test_stale_todos_count_only_person_owned(tmp_path, monkeypatch):
    _store(tmp_path, [_row("p1", owner="person"), _row("s1", owner="swarm", source_type="manual"),
                      _row("legacy-chat"), _row("legacy-cdf", source_type="ai_detected", source="cdf:u"),
                      _row("legacy-bot", source_type="ai_detected", source="Bot Inbox Bot"),
                      _row("legacy-manual", source_type="manual"),
                      _row("o1", owner="person", status="overdue"),
                      _row("o2", owner="swarm", status="overdue")])
    items = {i.id: i for i in _stale(monkeypatch, tmp_path)}
    pending = items["todo:stale_pending"]
    for tid in ("p1", "legacy-bot", "legacy-manual"):
        assert f"title {tid}" in pending.dispatch["message"]
    for tid in ("s1", "legacy-chat", "legacy-cdf"):
        assert f"title {tid}" not in pending.dispatch["message"]
    overdue = items["todo:stale_overdue"]
    assert "title o1" in overdue.dispatch["message"] and "title o2" not in overdue.dispatch["message"]


def test_only_swarms_stale_todos_make_no_item(tmp_path, monkeypatch):
    _store(tmp_path, [_row("s1", owner="swarm"), _row("legacy-chat")])
    assert _stale(monkeypatch, tmp_path) == []


def test_a_store_without_the_owner_column(tmp_path, monkeypatch):
    _store(tmp_path, [_row("legacy-chat"), _row("legacy-manual", source_type="manual")], owner_column=False)
    (item,) = _stale(monkeypatch, tmp_path)
    assert "title legacy-manual" in item.dispatch["message"] and "title legacy-chat" not in item.dispatch["message"]
