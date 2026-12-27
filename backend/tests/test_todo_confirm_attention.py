"""A ToDo waiting for the person's confirmation is one Needs You item, so the nav's number,
the page's number and what the page lists are the same read
(attention_authority._collect_todo_confirms; docs/design/2026-12-27-places.md, Needs You)."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from core import attention_authority as aa

AT = "2026-12-20T08:00:00+00:00"


def _store(data_dir: Path, rows, *, review=True):
    cols = "id TEXT, title TEXT, status TEXT, completed_at TEXT, updated_at TEXT" + (
        ", review_state TEXT" if review else "")
    conn = sqlite3.connect(data_dir / "data.db")
    conn.execute(f"CREATE TABLE todos ({cols})")
    for tid, status, state in rows:
        values = [tid, f"title {tid}", status, AT, AT] + ([state] if review else [])
        conn.execute(f"INSERT INTO todos VALUES ({', '.join('?' for _ in values)})", values)
    conn.commit()
    conn.close()


def _items(monkeypatch, data_dir):
    monkeypatch.setattr(aa, "get_app_data_dir", lambda: str(data_dir))
    return aa._collect_todo_confirms()


def test_one_item_per_open_todo_in_review_and_none_for_the_rest(tmp_path, monkeypatch):
    _store(tmp_path, [("a", "pending", "completed"), ("b", "overdue", "completed"),
                      ("c", "in_discussion", "completed"), ("open", "pending", None),
                      ("closed", "handled", "confirmed"), ("was", "handled", "completed"),
                      ("gone", "deleted", "completed"), ("no", "cancelled", "rejected")])
    items = _items(monkeypatch, tmp_path)
    assert [i.id for i in items] == ["todo:confirm_a", "todo:confirm_b", "todo:confirm_c"]
    first = items[0]
    assert "title a" in first.title and first.since == AT     # a headline reads titles only
    assert first.dispatch["context"] == {"kind": "todo_confirm", "todo_id": "a", "name": "title a", "wait": "done"}
    assert all(aa.handler_of(i) == aa.HANDLER_PERSON for i in items)
    assert aa.person_reason(first) == aa.REASON_INTENT


@pytest.mark.parametrize("packet,wait,missing", [
    (None, "done", ""), ("not json", "done", ""), ("[1]", "done", ""),
    ({"review_suggested_by": "condition", "review_suggested_then": "done"}, "done", ""),
    ({"review_suggested_by": "condition", "review_suggested_then": "expire"}, "lapsed", ""),
    ({"review_suggested_by": "close_judge", "close_judge": {"last": {"missing": "your\nsignature"}}}, "yours", "your signature"),
    ({"review_suggested_by": "close_judge", "close_judge": "odd"}, "yours", ""),
])
def test_it_says_why_it_waits(packet, wait, missing):
    assert aa._todo_wait(json.dumps(packet) if isinstance(packet, dict) else packet) == (wait, missing)


def test_the_person_count_holds_them(tmp_path, monkeypatch):
    _store(tmp_path, [("a", "pending", "completed"), ("b", "pending", "completed")])
    for name in [n for n in dir(aa) if n.startswith("_collect_") and n != "_collect_todo_confirms"]:
        monkeypatch.setattr(aa, name, lambda *a, **k: [])
    monkeypatch.setattr(aa, "get_app_data_dir", lambda: str(tmp_path))
    result = aa.collect(tmp_path)
    assert result.counts["person"] == len(result.items) == 2


def test_no_database_and_one_not_migrated_yet_are_silent(tmp_path, monkeypatch):
    assert _items(monkeypatch, tmp_path) == []
    _store(tmp_path, [("a", "pending", None)], review=False)
    assert _items(monkeypatch, tmp_path) == []
