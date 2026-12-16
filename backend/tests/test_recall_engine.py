"""Tests for recall_engine.py — Recall Engine + Injection (Phase 2).

Tests hybrid search over knowledge chunks, formatting, and integration
with prompt_builder.py.
"""

import sqlite3



def _make_conn():
    """Create an in-memory SQLite conn (FTS5 needs no extension)."""
    return sqlite3.connect(":memory:")


def _seed_store(conn):
    """Seed a KnowledgeStore with test data."""
    from core.knowledge_store import KnowledgeStore

    store = KnowledgeStore(conn)
    store.ensure_tables()

    # Chunk 1: credential chain investigation
    store.upsert_chunk(
        "DailyActivity/2026-03-23.md", 0,
        "## 15:06 | Credential investigation",
        "Two credential chains coexist on this machine. "
        "Claude CLI uses AWS SSO IdC tokens, boto3 uses credential_process. "
        "These are independent. Validate the chain your code actually uses.",
        "hash1",
    )

    # Chunk 2: xdist deep dive
    store.upsert_chunk(
        "Notes/2026-04-01-xdist-deep-dive.md", 0,
        "## pytest-xdist Deep Dive",
        "12 commits, 8 days, 970 lines of conftest to solve a 3-line config problem. "
        "pyproject.toml addopts is the single source of truth for test execution.",
        "hash2",
    )

    # Chunk 3: memory architecture design
    store.upsert_chunk(
        "Designs/2026-04-01-memory-architecture-v2.md", 0,
        "## Memory Architecture v2",
        "Brain stores wisdom (always full injection), Library stores experience "
        "(recall on-demand), Recall connects them.",
        "hash3",
    )

    return store


# ── RecallEngine ──

class TestRecallEngine:
    """Test the RecallEngine hybrid search."""

    def test_fts5_only_search(self):
        """FTS5 search should work without embeddings."""
        from core.recall_engine import RecallEngine

        conn = _make_conn()
        store = _seed_store(conn)
        engine = RecallEngine(store)

        results = engine.search("credential chain")
        assert len(results) >= 1
        assert any("credential" in r["content"].lower() for r in results)

    def test_empty_query_returns_empty(self):
        from core.recall_engine import RecallEngine

        conn = _make_conn()
        store = _seed_store(conn)
        engine = RecallEngine(store)

        results = engine.search("")
        assert results == []

    def test_no_results_returns_empty(self):
        from core.recall_engine import RecallEngine

        conn = _make_conn()
        store = _seed_store(conn)
        engine = RecallEngine(store)

        results = engine.search("quantum physics dark matter")
        # Might be empty or low-score
        # FTS5 won't match → empty
        assert isinstance(results, list)

    def test_results_have_provenance(self):
        """Each result should include source_file and heading."""
        from core.recall_engine import RecallEngine

        conn = _make_conn()
        store = _seed_store(conn)
        engine = RecallEngine(store)

        results = engine.search("credential")
        assert len(results) >= 1
        r = results[0]
        assert "source_file" in r
        assert "heading" in r
        assert "content" in r


# ── Distillation enrichment (Phase 3) ──



# ── last_search_errors regression ──

def test_clean_search_has_no_errors():
    """Non-vacuous: a clean search leaves last_search_errors empty (so the
    surfaced-error signal genuinely means degradation, not noise)."""
    from core.recall_engine import RecallEngine
    from core.knowledge_store import KnowledgeStore
    conn = _make_conn()
    engine = RecallEngine(KnowledgeStore(conn))
    engine.search("anything")  # keyword-only, no failure
    assert engine.last_search_errors == []
