"""Tests for SessionRecall.search_session_list — FTS5 session-content search
returning session-list rows (the History-overlay backend).

Distinct from test_session_recall.py (which covers the recall-tuned ``search()``
that returns context windows). This method powers ``GET /api/search/sessions``:
it FTS-searches message CONTENT, joins ``sessions`` for the display row, filters
unsent drafts, and optionally scopes by workspace.

Key behaviors verified:
- content hit: a query word present in a message body (NOT the session title)
  surfaces that session — proves it is content search, not title search.
- sent filter: an unsent (sent=0) draft never surfaces (P3 phantom guard).
- workspace scope: default (None) is app-wide; a workspace_id filters to it.
- dedup: a session with N matching messages appears ONCE (not N rows).
"""
from __future__ import annotations

import sqlite3
import pytest
from pathlib import Path
from datetime import datetime
from uuid import uuid4

from core.session_recall import SessionRecall


# ---------------------------------------------------------------------------
# Fixture — messages + sessions + messages_fts (production-shaped)
# ---------------------------------------------------------------------------

@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "test.db"
    conn = sqlite3.connect(str(path))
    conn.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            model TEXT,
            metadata TEXT DEFAULT '{}',
            expires_at INTEGER,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            sent INTEGER NOT NULL DEFAULT 1,
            pending_seq INTEGER,
            claimed_at TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sessions (
            id TEXT PRIMARY KEY,
            agent_id TEXT,
            user_id TEXT,
            title TEXT,
            status TEXT DEFAULT 'active',
            metadata TEXT DEFAULT '{}',
            work_dir TEXT,
            workspace_id TEXT,
            last_accessed TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_session_id ON messages(session_id)")
    # Mirrors production schema v10: messages_fts indexes the CJK-SEGMENTED
    # `content_seg` column, not raw `content`. Keeping the old raw shape here
    # would make this fixture test a contract that no longer exists.
    conn.execute("ALTER TABLE messages ADD COLUMN content_seg TEXT")
    conn.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
            content_seg, content=messages, content_rowid=rowid
        )
    """)
    conn.execute("""
        CREATE TRIGGER IF NOT EXISTS messages_fts_insert AFTER INSERT ON messages BEGIN
            INSERT INTO messages_fts(rowid, content_seg) VALUES (new.rowid, new.content_seg);
        END
    """)
    conn.execute("""
        CREATE TRIGGER IF NOT EXISTS messages_fts_delete AFTER DELETE ON messages BEGIN
            INSERT INTO messages_fts(messages_fts, rowid, content_seg)
            VALUES('delete', old.rowid, old.content_seg);
        END
    """)
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def recall(db_path: Path) -> SessionRecall:
    return SessionRecall(db_path=db_path)


def _insert_session(db_path: Path, session_id: str, title: str,
                    agent_id: str = "agent-1", workspace_id: str | None = None,
                    last_accessed: str | None = None) -> None:
    conn = sqlite3.connect(str(db_path))
    now = last_accessed or datetime.now().isoformat()
    conn.execute(
        "INSERT INTO sessions (id, agent_id, title, workspace_id, last_accessed, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (session_id, agent_id, title, workspace_id, now, now, now),
    )
    conn.commit()
    conn.close()


def _insert_message(db_path: Path, session_id: str, role: str, content: str,
                    sent: int = 1) -> None:
    # content_seg is what messages_fts indexes (schema v10): a 2-char Chinese word
    # is unfindable under any FTS5 built-in tokenizer, so the text is segmented in
    # Python. A raw INSERT that omits it stores the row and leaves it invisible to
    # search, so this helper populates it exactly as the production writers do.
    from core.cjk_index import expand_cjk

    conn = sqlite3.connect(str(db_path))
    now = datetime.now().isoformat()
    conn.execute(
        "INSERT INTO messages (id, session_id, role, content, content_seg, "
        "created_at, updated_at, sent) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (str(uuid4()), session_id, role, content, expand_cjk(content),
         now, now, sent),
    )
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# AC3 — content search (the core: title cannot match, content does)
# ---------------------------------------------------------------------------

def test_search_session_list_matches_message_content_not_title(db_path: Path, recall: SessionRecall):
    """A word present only in a message BODY (title does not contain it) must
    surface the session — proving this is content search, not title search."""
    _insert_session(db_path, "sess-1", title="Untitled conversation")
    _insert_message(db_path, "sess-1", "user", "how do I configure kubernetes ingress?")

    rows = recall.search_session_list("kubernetes")

    assert len(rows) == 1
    assert rows[0]["id"] == "sess-1"
    # title does NOT contain the query word — this is the whole point
    assert "kubernetes" not in rows[0]["title"].lower()
    # return shape carries the display fields
    assert rows[0]["agent_id"] == "agent-1"
    assert "last_accessed" in rows[0]
    assert "created_at" in rows[0]


def test_search_session_list_dedups_multiple_matches_per_session(db_path: Path, recall: SessionRecall):
    """A session with several matching messages appears exactly ONCE."""
    _insert_session(db_path, "sess-1", title="Docker chat")
    _insert_message(db_path, "sess-1", "user", "docker compose up")
    _insert_message(db_path, "sess-1", "assistant", "docker networking explained")
    _insert_message(db_path, "sess-1", "user", "docker volumes")

    rows = recall.search_session_list("docker")

    assert [r["id"] for r in rows] == ["sess-1"]


def test_search_session_list_empty_query_returns_empty(recall: SessionRecall):
    """A blank query returns [] (the frontend falls back to the grouped list)."""
    assert recall.search_session_list("   ") == []


# ---------------------------------------------------------------------------
# AC4 — sent filter + workspace scope
# ---------------------------------------------------------------------------

def test_search_session_list_excludes_unsent_drafts(db_path: Path, recall: SessionRecall):
    """An unsent (sent=0) message must never surface its session (P3 guard)."""
    _insert_session(db_path, "sess-draft", title="Draft session")
    _insert_message(db_path, "sess-draft", "user", "topsecret unsent draft", sent=0)

    rows = recall.search_session_list("topsecret")

    assert rows == []


def test_search_session_list_default_scope_is_app_wide(db_path: Path, recall: SessionRecall):
    """No workspace_id → returns sessions from every workspace (matches the
    workspace-blind list_sessions the empty-query fallback uses)."""
    _insert_session(db_path, "sess-a", title="A", workspace_id="ws-1")
    _insert_session(db_path, "sess-b", title="B", workspace_id="ws-2")
    _insert_message(db_path, "sess-a", "user", "elephant in ws-1")
    _insert_message(db_path, "sess-b", "user", "elephant in ws-2")

    rows = recall.search_session_list("elephant")

    assert {r["id"] for r in rows} == {"sess-a", "sess-b"}


def test_search_session_list_workspace_filter_scopes(db_path: Path, recall: SessionRecall):
    """A workspace_id filters results to that workspace only."""
    _insert_session(db_path, "sess-a", title="A", workspace_id="ws-1")
    _insert_session(db_path, "sess-b", title="B", workspace_id="ws-2")
    _insert_message(db_path, "sess-a", "user", "giraffe in ws-1")
    _insert_message(db_path, "sess-b", "user", "giraffe in ws-2")

    rows = recall.search_session_list("giraffe", workspace_id="ws-1")

    assert [r["id"] for r in rows] == ["sess-a"]


# ---------------------------------------------------------------------------
# AC3 (endpoint) — GET /api/search/sessions through the real ASGI stack
# ---------------------------------------------------------------------------

class TestSearchSessionsEndpoint:
    """Drive GET /api/search/sessions through the FastAPI app against the test DB."""

    def test_endpoint_finds_session_by_message_content(self, client):
        """A word in a message body (not the title) surfaces the session, 200,
        response is a ChatSession-shaped list (camelCase via response_model)."""
        import sqlite3
        from uuid import uuid4
        from datetime import datetime
        from database import db

        sid = f"sess-ep-{uuid4().hex[:8]}"
        now = datetime.now().isoformat()
        conn = sqlite3.connect(str(db.db_path))
        conn.execute(
            "INSERT INTO sessions (id, agent_id, title, last_accessed, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (sid, "agent-ep", "Untitled", now, now, now),
        )
        from core.cjk_index import expand_cjk
        _body = "the aardvark migration plan"
        conn.execute(
            "INSERT INTO messages (id, session_id, role, content, content_seg, "
            "created_at, updated_at, sent) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 1)",
            (str(uuid4()), sid, "user", _body, expand_cjk(_body), now, now),
        )
        conn.commit()
        conn.close()

        resp = client.get("/api/search/sessions", params={"query": "aardvark"})
        assert resp.status_code == 200
        data = resp.json()
        ids = [d["id"] for d in data]
        assert sid in ids
        hit = next(d for d in data if d["id"] == sid)
        # response_model=ChatSessionResponse → snake_case last_accessed_at present
        assert "last_accessed_at" in hit
        assert hit["agent_id"] == "agent-ep"

    def test_endpoint_requires_query(self, client):
        """Missing query → rejected (app error-handler maps validation → 400)."""
        resp = client.get("/api/search/sessions")
        assert resp.status_code in (400, 422)


# ---------------------------------------------------------------------------
# The sentence that matched
# ---------------------------------------------------------------------------

def _blocks(*blocks: dict) -> str:
    import json
    return json.dumps(blocks, ensure_ascii=False)


def _said(text: str) -> str:
    return _blocks({"type": "text", "text": text})


def _insert_real(db_path: Path, session_id: str, role: str, content: str, sent: int = 1) -> None:
    """As the writers store it: the index holds what core/message_search_text says."""
    from core.message_search_text import message_content_seg
    now = datetime.now().isoformat()
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute("INSERT INTO messages (id, session_id, role, content, content_seg, created_at, updated_at, sent) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (str(uuid4()), session_id, role, content, message_content_seg(content), now, now, sent))


@pytest.mark.parametrize("query, role, text", [
    ("性能瓶颈", "user", "找出我们系统的三个性能瓶颈。"),
    ("header", "assistant", "The parser reads the header twice."),
    ("parser twice", "assistant", "The parser reads the header twice."),      # on both sides of a line break
    ("canvas 整体", "user", "看一下我们现在的 Canvas，我想整体优化下。"),
])
def test_a_found_chat_shows_the_sentence_that_was_said(db_path: Path, recall: SessionRecall, query, role, text):
    _insert_session(db_path, "s", title="x")
    _insert_real(db_path, "s", "user", _said("找出我们系统的三个性能瓶颈。只看代码。"))
    _insert_real(db_path, "s", "user", _said("看一下我们现在的 Canvas，我想整体优化下。先给样稿"))
    _insert_real(db_path, "s", "assistant", _said("## Findings\n\nI looked. The **parser** reads\nthe header twice. Fix it?"))
    assert recall.search_session_list(query)[0]["match"] == {"role": role, "text": text}


def test_a_tool_step_is_found_but_not_shown_as_said(db_path: Path, recall: SessionRecall):
    step = {"type": "tool_use", "id": "t", "name": "Bash", "summary": "Run the walrus census", "input": {}}
    _insert_session(db_path, "tool", title="x")
    _insert_real(db_path, "tool", "assistant", _blocks({"type": "text", "text": "Looking at it."}, step))
    _insert_session(db_path, "both", title="x")
    _insert_real(db_path, "both", "assistant", _blocks(step))
    _insert_real(db_path, "both", "user", _said("How many animals are there in total? " * 5 + "Count every walrus too."))
    got = {r["id"]: r["match"] for r in recall.search_session_list("walrus")}
    assert got == {"tool": None, "both": {"role": "user", "text": "Count every walrus too."}}


def test_a_search_that_fails_says_so(db_path: Path, recall: SessionRecall):
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute("DROP TABLE messages_fts")
    with pytest.raises(sqlite3.Error):
        recall.search_session_list("anything")


@pytest.mark.asyncio
async def test_the_route_gives_the_sentence_and_keeps_it_from_a_channel_agent():
    from fastapi import FastAPI, Request
    from httpx import ASGITransport, AsyncClient
    from core.caller_identity import Caller, PERSON
    from core.session_manager import SessionManager
    from database import db
    from routers import search

    for sid in ("fm-1", "fm-2"):
        await SessionManager().store_session(sid, "default", "x")
        await db.messages.put({"session_id": sid, "role": "user", "content": [{"type": "text", "text": "Hi. 数一数 quokka 的数量。"}]})
    await db.set_session_short_title("fm-2", "Quokka census")     # found by its name first, and it was said too
    app, who = FastAPI(), {"caller": PERSON}

    @app.middleware("http")
    async def _caller(request: Request, call_next):
        request.state.caller = who["caller"]
        return await call_next(request)
    app.include_router(search.router, prefix="/search")
    said = {"role": "user", "text": "数一数 quokka 的数量。"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        async def found():
            return [(r["id"], r["match"]) for r in (await c.get("/search/sessions", params={"query": "quokka"})).json()]
        assert await found() == [("fm-2", said), ("fm-1", said)]
        who["caller"] = Caller("agent", "fm-1", restricted=True)
        assert await found() == [("fm-2", None), ("fm-1", said)]
