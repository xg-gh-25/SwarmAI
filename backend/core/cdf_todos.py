"""The ToDos CDF made (core/ingestion/writer, store TODO; design
docs/design/2026-11-30-cdf-gaps-out-of-ddd.md §2.3), read synchronously and read-only.

The CDF threads (the writer, before it creates one) and the pipeline CLI (its ``events``
command) read them; the chat path never does. Each one carries the source
``cdf:<unit id>`` and, in its linked_context, the project it is the work of. ToDos are
written only by ``todo_manager``, through its ai_detected gate.

Public: ``CDF_SOURCE_PREFIX``, ``normalize_title``, ``find_by_source_sync``,
``open_cdf_todos_sync``.
"""
from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from typing import Optional

CDF_SOURCE_PREFIX = "cdf:"
#: open: the statuses an automatic write may still change (todo_manager.ACTIVE_STATUSES)
_OPEN = ("pending", "overdue", "in_discussion")


def _data_db_ro() -> "sqlite3.Connection | None":
    """A read-only connection to the daemon's data.db, or None when there is none."""
    from config import get_app_data_dir
    path = get_app_data_dir() / "data.db"
    if not path.is_file():
        return None
    return sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True, timeout=5.0)


def normalize_title(title: str) -> str:
    """A title compared for the same work: NFKC, case-folded, without spaces or
    punctuation."""
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", title or "").casefold())


def find_by_source_sync(source: str) -> Optional[dict]:
    """The ToDo whose source is exactly *source*, in any status, or None. A store that
    cannot be read raises (sqlite3.Error): the caller must not take it as "none"."""
    conn = _data_db_ro()
    if conn is None:
        return None
    try:
        row = conn.execute("SELECT id, status, title FROM todos WHERE source = ? "
                           "ORDER BY created_at LIMIT 1", (source,)).fetchone()
    finally:
        conn.close()
    return {"id": row[0], "status": row[1], "title": row[2]} if row else None


def open_cdf_todos_sync(project: str) -> list[dict]:
    """The open ToDos CDF made for *project* (``id``, ``title``), oldest first."""
    conn = _data_db_ro()
    if conn is None:
        return []
    marks = ",".join("?" for _ in _OPEN)
    try:
        rows = conn.execute(
            f"SELECT id, title, linked_context FROM todos WHERE status IN ({marks}) "
            "AND substr(source, 1, ?) = ? ORDER BY created_at",
            (*_OPEN, len(CDF_SOURCE_PREFIX), CDF_SOURCE_PREFIX)).fetchall()
    finally:
        conn.close()
    out = []
    for todo_id, title, linked in rows:
        try:
            ctx = json.loads(linked or "{}")
        except (TypeError, ValueError):
            continue
        if isinstance(ctx, dict) and ctx.get("project") == project:
            out.append({"id": todo_id, "title": title})
    return out


__all__ = ["CDF_SOURCE_PREFIX", "find_by_source_sync", "normalize_title", "open_cdf_todos_sync"]
