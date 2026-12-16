"""Recall Engine — FTS5+BM25 keyword search over Knowledge Library for prompt injection.

Pure keyword recall (the sqlite-vec vector leg was removed 2026-08-14 — see PRI11:
FTS5-only, zero-embedding is the intended architecture). Retrieves relevant knowledge
chunks from the indexed Library with their provenance (source file + heading); the
unified recall path (``core.recall_multi``) renders them.

Public symbols:

- ``RecallEngine``       — FTS5+BM25 search over a KnowledgeStore
"""

import hashlib
import logging

logger = logging.getLogger(__name__)

# ── Constants ─────────────────────────────────────────────────────────

# Floor for the min-max-normalized FTS5/BM25 score: the worst keyword match in a
# multi-hit set would otherwise score 0.0, as if it had not matched at all.
FTS_SCORE_FLOOR = 0.3


# ── RecallEngine ──────────────────────────────────────────────────────


class RecallEngine:
    """Keyword search engine over the Knowledge Library.

    Pure FTS5+BM25 keyword search (the sqlite-vec vector leg was removed
    2026-08-14 — see the module docstring).
    """

    def __init__(self, store: "KnowledgeStore"):
        """
        Args:
            store: KnowledgeStore instance with tables already ensured.
        """
        self._store = store

    def search(
        self,
        query: str,
        top_k: int = 20,
        bind_project: str | None = None,
    ) -> list[dict]:
        """Pure FTS5+BM25 keyword search, deduplicated and ranked.

        Recall is keyword-only (the vector leg was removed 2026-08-14 — see PRI11:
        FTS5-only, zero-embedding is the intended architecture).

        Args:
            query: Natural language query string.
            top_k: Max results.
            bind_project: None searches the knowledge namespaces and never returns a
                project's repo documents; a project name searches ONLY that project's
                repo documents (``KnowledgeStore.fts5_search``).

        Returns:
            List of result dicts with keys: id, source_file, heading,
            content, recall_score, fts_score.
        """
        if not query or not query.strip():
            return []

        all_stores = [self._store]
        fts_scored: dict[str, dict] = {}  # keyed by "storeidx:rowid"

        # Per-leg failure tracking (run_4d06640b Gate-2 HIGH-2): RecallEngine used
        # to swallow per-leg errors to [] and return an empty list that was
        # INDISTINGUISHABLE from a genuine no-match → silent dead recall. We count
        # leg failures + expose them via ``last_search_errors`` so the caller can
        # tell "degraded" (errored) apart from "no match" (clean empty).
        self.last_search_errors: list[str] = []

        for store_idx, store in enumerate(all_stores):
            prefix = f"s{store_idx}:"
            try:
                fts_results = store.fts5_search(query, limit=top_k, bind_project=bind_project)
            except Exception as exc:  # noqa: BLE001 — surfaced via last_search_errors
                fts_results = []
                self.last_search_errors.append(f"fts[{store_idx}]:{type(exc).__name__}")

            if fts_results:
                min_rank = min(r["fts_rank"] for r in fts_results)
                max_rank = max(r["fts_rank"] for r in fts_results)
                rank_range = max_rank - min_rank if max_rank != min_rank else 1.0

                for r in fts_results:
                    norm = 1.0 - (r["fts_rank"] - min_rank) / rank_range if rank_range else 1.0
                    # Floor the normalized score so the WORST keyword match is not
                    # zeroed: map [0,1] → [FTS_SCORE_FLOOR,1]. (run_bbd79e84 Gate-2)
                    score = FTS_SCORE_FLOOR + (1.0 - FTS_SCORE_FLOOR) * norm
                    key = f"{prefix}{r['id']}"
                    fts_scored[key] = {**r, "fts_score": score}

        # Dedup by content (keyword-only → recall_score == fts_score).
        merged: list[dict] = []
        seen_content: set[str] = set()
        for key, entry in fts_scored.items():
            recall_score = entry.get("fts_score", 0.0)
            content = entry.get("content", "")
            content_key = hashlib.sha256(content.encode()).hexdigest()
            if content_key in seen_content:
                continue
            seen_content.add(content_key)
            merged.append({
                "id": entry.get("id", 0),
                "source_file": entry.get("source_file", ""),
                "heading": entry.get("heading", ""),
                "content": content,
                "recall_score": recall_score,
                "fts_score": recall_score,
            })

        merged.sort(key=lambda r: r["recall_score"], reverse=True)
        return merged
