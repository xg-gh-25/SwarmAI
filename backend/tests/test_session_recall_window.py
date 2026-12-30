"""SessionRecall reads the messages it shows, not the whole session.

- Equivalence: on a generated database, the outward walk returns exactly what
  loading the whole session returned (kept here as ``_whole_session_window``).
- Cost: the rows parsed (and read) for a 5,000-row session follow the number of
  matches, not the length of the session.

The database has the product's own schema (``SQLiteDatabase.initialize``), so the
indexes the walk relies on are the real ones.
"""
from __future__ import annotations

import asyncio
import json
import random
import sqlite3
from pathlib import Path

import pytest

from core import message_search_text as mst
from core.session_recall import SessionRecall

LONG = "long"
TIED = "tied"
LONG_ROWS = 5000


def _whole_session_window(conn, session_id, match_rowids, window=3):
    """The reference: read the whole session, then cut the windows out of it."""
    rows = conn.execute("""
        SELECT rowid, id, role, content, created_at
        FROM messages
        WHERE session_id = ?
          AND (sent IS NULL OR sent != 0)
        ORDER BY created_at
    """, (session_id,)).fetchall()
    texts = [mst.message_search_text(r["content"]).strip() for r in rows]
    keep = [i for i, t in enumerate(texts) if t]
    rows = [rows[i] for i in keep]
    texts = [texts[i] for i in keep]
    rowid_to_pos = {r["rowid"]: i for i, r in enumerate(rows)}
    include: set[int] = set()
    for rid in match_rowids:
        pos = rowid_to_pos.get(rid)
        if pos is not None:
            include.update(range(max(0, pos - window), min(len(rows), pos + window + 1)))
    return [{"id": rows[i]["id"], "role": rows[i]["role"], "content": texts[i],
             "created_at": rows[i]["created_at"], "hit": rows[i]["rowid"] in match_rowids}
            for i in sorted(include)]


def _content(rng: random.Random, n: int) -> str:
    """One row's stored content: most rows of an agent session have no text."""
    kind = rng.random()
    if kind < 0.40:
        block = {"type": "tool_result", "tool_use_id": f"t{n}", "content": f"needle output {n}"}
    elif kind < 0.55:
        block = {"type": "thinking", "thinking": f"needle thought {n}"}
    elif kind < 0.62:
        block = {"type": "tool_use", "input": {"command": f"ls {n}"}}  # no summary, no name
    elif kind < 0.72:
        block = {"type": "tool_use", "name": "Bash", "summary": f"Running: step {n}"}
    elif kind < 0.75:
        return f"plain string {n}"
    else:
        word = " needle" if rng.random() < 0.05 else ""
        block = {"type": "text", "text": f"  message {n}{word} 重启 "}
    return json.dumps([block], ensure_ascii=False)


@pytest.fixture(scope="module")
def db_path(tmp_path_factory) -> Path:
    from database.sqlite import SQLiteDatabase

    path = tmp_path_factory.mktemp("recall") / "data.db"
    asyncio.run(SQLiteDatabase(db_path=str(path)).initialize())

    rng = random.Random(20261224)
    left = {LONG: LONG_ROWS, TIED: 3000, "empty-text": 12,
            **{f"small-{i}": rng.randint(1, 60) for i in range(25)}}
    clock = dict.fromkeys(left, 0)
    rows = []
    n = 0
    while left:
        # Sessions interleave, so a session's rowids are not consecutive.
        sid = rng.choice(list(left))
        left[sid] -= 1
        if not left[sid]:
            del left[sid]
        n += 1
        # A third of the rows share the previous timestamp; now and then the
        # clock steps back, so rowid order and time order differ. TIED never moves.
        if sid != TIED and rng.random() > 0.33:
            clock[sid] += -40 if rng.random() < 0.02 else rng.randint(1, 5)
        content = _content(rng, n)
        if sid == "empty-text":
            content = json.dumps([{"type": "tool_result", "content": "needle"}])
        ts = f"2026-01-01T{100000 + clock[sid]}"
        rows.append((f"m{n}", sid, rng.choice(["user", "assistant"]), content,
                     mst.message_content_seg(content), ts, ts, 0 if rng.random() < 0.04 else 1))
    conn = sqlite3.connect(path)
    conn.executemany(
        "INSERT INTO messages (id, session_id, role, content, content_seg, created_at, "
        "updated_at, sent) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def conn(db_path: Path):
    c = sqlite3.connect(db_path)
    c.row_factory = sqlite3.Row
    yield c
    c.close()


@pytest.fixture
def recall(db_path: Path) -> SessionRecall:
    return SessionRecall(db_path=db_path)


@pytest.fixture
def parsed(monkeypatch) -> list:
    """Every content value whose JSON is parsed, in order."""
    seen: list = []
    real = mst.message_search_text
    monkeypatch.setattr(mst, "message_search_text", lambda c: (seen.append(c), real(c))[1])
    return seen


def _keys(conn, session_id) -> list[tuple[str, int]]:
    """(created_at, rowid) of a session's sent rows, in session order."""
    return [(r["created_at"], r["rowid"]) for r in conn.execute(
        "SELECT rowid, created_at FROM messages WHERE session_id = ? AND sent != 0 "
        "ORDER BY created_at, rowid", (session_id,))]


def _text_keys(conn, session_id) -> list[tuple[str, int]]:
    has_text = {r["rowid"] for r in conn.execute(
        "SELECT rowid, content FROM messages WHERE session_id = ?", (session_id,))
        if mst.message_search_text(r["content"]).strip()}
    return [k for k in _keys(conn, session_id) if k[1] in has_text]


def _assert_same(recall, conn, session_id, keys, window=3):
    got = recall._load_context_window(conn, session_id, keys, window)
    want = _whole_session_window(conn, session_id, [k[1] for k in keys], window)
    assert got == want, f"{session_id} window={window} matches={keys}"
    return got


# ---------------------------------------------------------------------------
# Equivalence
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("session_id", [LONG, TIED])
@pytest.mark.parametrize("positions", [
    [0], [1], [-1], [-2], [0, -1],            # start and end
    [400, 401], [400, 403], [400, 406],       # close: windows overlap
    [400, 407], [400, 408],                   # windows touch, one row between
    [10, 300, 301, 305, 700, -3],             # far apart and close, together
    [700, 10, 300],                           # not in session order
], ids=str)
def test_same_messages_for_chosen_text_rows(recall, conn, session_id, positions):
    keys = _text_keys(conn, session_id)
    assert _assert_same(recall, conn, session_id, [keys[p] for p in positions])


def test_same_messages_for_random_matches(recall, conn):
    """Any row can be a match here, with text or without (an index built before
    content_seg held only text can match a tool_result)."""
    rng = random.Random(7)
    sessions = [r[0] for r in conn.execute("SELECT DISTINCT session_id FROM messages")]
    shown = 0
    for sid in sessions:
        keys = _keys(conn, sid)
        if not keys:
            continue
        for _ in range(12):
            matches = rng.sample(keys, min(len(keys), rng.choice([1, 2, 3, 8, 40])))
            shown += len(_assert_same(recall, conn, sid, matches, rng.choice([0, 1, 3, 5])))
    assert shown > 1000


def test_same_messages_when_every_row_matches(recall, conn):
    _assert_same(recall, conn, LONG, _keys(conn, LONG))


def test_no_matches_and_no_text(recall, conn):
    assert recall._load_context_window(conn, LONG, []) == []
    assert _assert_same(recall, conn, "empty-text", _keys(conn, "empty-text")) == []


@pytest.mark.parametrize("query", ["needle", "重启", "needle 重启", "step plain"])
def test_recall_output_is_unchanged(recall, monkeypatch, query):
    """The whole path: same sessions, same messages, same rendered text."""
    new = recall.search(query), recall.recall_about_hits(query)
    assert new[0].sessions and new[1]
    monkeypatch.setattr(recall, "_load_context_window", lambda conn, sid, keys:
                        _whole_session_window(conn, sid, [k[1] for k in keys]))
    assert new == (recall.search(query), recall.recall_about_hits(query))


# ---------------------------------------------------------------------------
# Cost
# ---------------------------------------------------------------------------

def test_rows_parsed_follow_the_matches_not_the_session(recall, conn, parsed):
    keys = _text_keys(conn, LONG)
    matches = [keys[0], keys[400], keys[402], keys[900], keys[-1]]
    parsed.clear()
    shown = recall._load_context_window(conn, LONG, matches)
    assert shown
    # 5 windows of 7 text rows at about one text row in three.
    assert len(parsed) < 200, f"{len(parsed)} of {LONG_ROWS} rows parsed"


def test_no_row_is_parsed_again_for_a_neighbouring_match(recall, conn, parsed):
    """Up to 500 matches can fall in one session; their windows share rows."""
    keys = _text_keys(conn, LONG)[:500]
    parsed.clear()
    recall._load_context_window(conn, LONG, keys)
    assert len(parsed) == len(set(parsed))


def test_equal_timestamps_are_not_stepped_through(recall, conn):
    """3,000 rows share one timestamp: a walk from the middle seeks to its row."""
    keys = _text_keys(conn, TIED)
    steps = [0]

    def _count() -> int:
        steps[0] += 1
        return 0

    conn.set_progress_handler(_count, 1)
    try:
        assert recall._load_context_window(conn, TIED, [keys[len(keys) // 2]])
    finally:
        conn.set_progress_handler(None, 0)
    # Stepping through half of the tied rows takes 30,000 and more.
    assert steps[0] < 5000, steps[0]


def test_search_does_not_fetch_matched_content(recall, monkeypatch):
    """The FTS query ranks up to 500 rows of which most are never shown."""
    statements: list[str] = []
    real_open = recall._open_conn

    def _open():
        c = real_open()
        c.set_trace_callback(statements.append)
        return c

    monkeypatch.setattr(recall, "_open_conn", _open)
    assert recall.search("needle").sessions
    # FTS5 runs statements of its own on the same connection ("-- " prefixed).
    fts = [s for s in statements if "MATCH" in s and not s.startswith("--")]
    columns = fts[0].split("FROM")[0]
    # created_at is stored after content: reading it reads past the content too.
    assert len(fts) == 1 and "content" not in columns and "created_at" not in columns


def test_a_row_restamped_during_the_search_is_shown_once(tmp_path, monkeypatch):
    """Another connection moves the match and a neighbour in time between the
    match query and the reads around it: the search sees one state."""
    from database.sqlite import SQLiteDatabase

    path = tmp_path / "data.db"
    asyncio.run(SQLiteDatabase(db_path=str(path)).initialize())
    writer = sqlite3.connect(path)
    for i in range(9):
        text = "needle" if i == 4 else f"msg {i}"
        writer.execute(
            "INSERT INTO messages (id, session_id, role, content, content_seg, created_at, "
            "updated_at) VALUES (?, 's', 'user', ?, ?, ?, '')",
            (f"m{i}", text, text, f"2026-01-01T00:00:0{i}"))
    writer.commit()

    recall = SessionRecall(db_path=path)
    load = recall._load_context_window

    def _restamp_then_load(*args):
        writer.execute("UPDATE messages SET created_at = '2026-01-01T00:01:00' "
                       "WHERE id IN ('m3', 'm4')")
        writer.commit()
        return load(*args)

    monkeypatch.setattr(recall, "_load_context_window", _restamp_then_load)
    shown = [m["content"] for m in recall.search("needle").sessions[0].key_messages]
    writer.close()
    assert shown == ["msg 1", "msg 2", "msg 3", "needle", "msg 5", "msg 6", "msg 7"]
