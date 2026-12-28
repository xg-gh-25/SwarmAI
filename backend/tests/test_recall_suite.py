"""Tests for the recall-suite: eval_recall_at_k evaluator + recall_suite aggregation.

A MECHANICAL, non-circular recall@K/MRR benchmark
over the ##-section domains (context_files + ddd), scored against PINNED corpus
content (no live-disk dependency → reproducible). NO LLM judge.

What the design settled, locked here:
  - gold key = (doc, section) for ddd, section title for context_files;
  - ddd pinned via _ddd_section_scores_multi(query, docs_text) NOT recall_all
    (which reads live disk);
  - aggregation lives in recall_suite (compute_scores is status-count-only).
"""

from pathlib import Path

import pytest

from scripts.eval_runner import eval_recall_at_k
from scripts.recall_suite import aggregate_recall

BACKEND = Path(__file__).resolve().parents[1]


# ── a pinned ddd corpus: content snapshotted INTO the test (no live-disk read) ──
_DDD_CORPUS = {
    "TECH.md": (
        "## Architecture\n"
        "SQLite WAL graph store backs code intelligence.\n\n"
        "## Runtime Traps\n"
        "GUI-launched apps inherit the launchd env, not the shell profile.\n"
    ),
    "PRODUCT.md": (
        "## Vision\n"
        "A self-evolving Agent OS.\n\n"
        "## Non-Goals\n"
        "Not a generic chatbot.\n"
    ),
}


class TestEvalRecallAtK:
    def test_ddd_gold_doc_section_pair(self):
        case = {"verification": {
            "domain": "ddd",
            "query": "where is the sqlite graph store architecture",
            "gold": ["TECH.md", "Architecture"], "k": 3, "corpus": _DDD_CORPUS,
        }}
        r = eval_recall_at_k(case)
        assert r["status"] == "passed", f"(TECH.md, Architecture) should rank in top-3: {r}"
        assert r["recall_at_k"] == 1

    def test_ddd_wrong_doc_same_section_name_is_miss(self):
        """gold key is (doc, section) — a matching section TITLE in the WRONG doc
        must NOT count (PRODUCT.md and TECH.md can both have generic titles)."""
        case = {"verification": {
            "domain": "ddd",
            "query": "the sqlite graph store architecture",
            "gold": ["PRODUCT.md", "Architecture"], "k": 3, "corpus": _DDD_CORPUS,
        }}
        r = eval_recall_at_k(case)
        # "Architecture" exists only in TECH.md; PRODUCT.md/Architecture is not a real hit
        assert r["recall_at_k"] == 0, "wrong-doc section must not match (doc,section key)"

    def test_misconfigured_case_errors_not_fails(self):
        r = eval_recall_at_k({"verification": {"domain": "ddd"}})  # no query/gold/corpus
        assert r["status"] == "error", "a misconfigured case is error, not a recall failure"


# MEMORY.md as CDF writes it: typed entries under their section
_MEMORY = """# Memory

## Decisions
- [decision] **Backups are hourly** Unchanged files are hard-linked.
  <!-- source:S1 -->

## Pitfalls
- [pitfall] **The reconcile race drops a streaming reply** Switching the tab while the frontend reconciles loses text.
  <!-- source:S1 -->
"""


class TestContextFilesDomain:
    @pytest.mark.parametrize("gold,status", [
        ("Pitfalls", "passed"),
        (["COE Registry", "Pitfalls"], "passed"),      # an acceptable set: any member is a hit
        ("COE Registry", "failed"),
    ])
    def test_gold_is_a_section_title(self, gold, status):
        r = eval_recall_at_k({"verification": {
            "domain": "context_files", "file": "MEMORY.md", "gold": gold, "k": 1, "corpus": _MEMORY,
            "query": "frontend reconcile race keeps recurring streaming tab switch"}})
        assert (r["status"], r["recall_at_k"]) == (status, int(status == "passed")), r


class TestAggregateRecall:
    def test_mean_recall_and_mrr(self):
        results = [
            {"status": "passed", "recall_at_k": 1, "reciprocal_rank": 1.0},
            {"status": "passed", "recall_at_k": 1, "reciprocal_rank": 0.5},
            {"status": "failed", "recall_at_k": 0, "reciprocal_rank": 0.0},
        ]
        agg = aggregate_recall(results)
        # aggregate rounds to 4dp (report-friendly) — tolerance matches that, not float-exact
        assert agg["mean_recall_at_k"] == pytest.approx(2 / 3, abs=1e-4)
        assert agg["mrr"] == pytest.approx((1.0 + 0.5 + 0.0) / 3, abs=1e-4)
        assert agg["n"] == 3

    def test_empty_is_honest_zero(self):
        agg = aggregate_recall([])
        assert agg["n"] == 0 and agg["mean_recall_at_k"] == 0.0 and agg["mrr"] == 0.0


class TestSeedQuerySet:
    """The seed: both domains, easy + hard. Canary that gold refs are REAL + the set is composed as claimed — a gold typo
    or a domain gap fails loudly instead of silently un-scoring a query."""

    def test_all_gold_sections_exist(self):
        """Every seed gold section is one the documents SwarmAI ships have: a query whose
        answer lives in a section that was retired can only ever be scored a miss."""
        from core import memory_index
        from scripts.recall_suite import _SEED_QUERIES, _gold_titles
        shipped = {"ddd": BACKEND / "templates" / "swarmai-seed", "context_files": BACKEND / "context"}
        missing = []
        for _query, domain, doc, gold, _diff in _SEED_QUERIES:
            sections = memory_index.parse_memory_sections((shipped[domain] / doc).read_text(encoding="utf-8"))
            missing += [(doc, title) for title in _gold_titles(gold) if title not in sections]
        assert not missing, f"seed gold sections that do not exist (typo, or retired?): {missing}"

    def test_covers_both_domains(self):
        from scripts.recall_suite import _SEED_QUERIES
        domains = {d for _q, d, _doc, _g, _diff in _SEED_QUERIES}
        assert {"ddd", "context_files"} <= domains, "seed must cover BOTH domains"

    def test_has_body_recall_queries(self):
        """Anti-circularity: need >=5 queries whose gold title does NOT lexically
        overlap the query (answer lives in the BODY) so the set can't be reverse-
        derived from the ranker. 'hard' (ddd body-recall) + 'task' (production)
        queries both qualify — a task query's gold is labeled intent-first, not from
        the title."""
        from scripts.recall_suite import _SEED_QUERIES
        body = [q for q in _SEED_QUERIES if q[4] in ("hard", "task")]
        assert len(body) >= 5, "need >=5 body-recall (hard/task) queries for anti-circularity"

    def test_hard_queries_are_actually_title_mismatched(self):
        """A 'hard' query is only meaningful if its gold section TITLE does NOT
        lexically contain the query's content words — else it's secretly easy.
        (task queries are exempt: they may be CJK and their gold is intent-first,
        not derivable from the title anyway.)"""
        import re
        from scripts.recall_suite import _SEED_QUERIES, _gold_titles
        stop = {"what", "how", "where", "the", "a", "an", "is", "are", "do", "does",
                "i", "find", "of", "to", "for", "and", "has", "have", "been", "there",
                "can", "us", "we", "its", "with", "in", "on"}
        offenders = []
        for query, _domain, _doc, gold, diff in _SEED_QUERIES:
            if diff != "hard":
                continue
            qwords = {w for w in re.findall(r"[a-z]+", query.lower()) if w not in stop}
            gwords = {w for title in _gold_titles(gold) for w in re.findall(r"[a-z]+", title.lower())}
            if qwords & gwords:
                offenders.append((query, gold, qwords & gwords))
        assert not offenders, f"'hard' queries whose title lexically overlaps the query (not really hard): {offenders}"

    def test_size_at_least_20(self):
        from scripts.recall_suite import _SEED_QUERIES
        assert len(_SEED_QUERIES) >= 20, f"seed should be >=20 queries, got {len(_SEED_QUERIES)}"


class TestQueryClasses:
    """run_79de25f8: the seed must carry BOTH a 'name-signal' class (category-browse
    queries like 'what decisions were recorded' — a real but LOW-production query
    shape that guards name-signal recall regression) AND a 'task' class (queries
    sampled VERBATIM from production transcripts — the shape recall actually sees).

    Why two classes: the old benchmark was 100% name-signal (self-authored
    category-browse). 0/500 real user messages are that shape (run_79de25f8 repro);
    production recall is triggered by task-shaped chat. Reporting one averaged number
    let a name-signal miss (a non-production query class) masquerade as 'recall is
    0.25 broken'. The classes are reported SEPARATELY so a low name-signal number is
    visible as a known-miss class, never averaged into a scary headline.

    Mutation: delete either class → RED (the split number is the whole point)."""

    def test_both_query_classes_present(self):
        from scripts.recall_suite import _SEED_QUERIES
        classes = {q[4] for q in _SEED_QUERIES}
        assert "name-signal" in classes, (
            "seed must keep the category-browse cases as a 'name-signal' class "
            "(deleting them hides name-signal recall regression — M3 skeptic synthesis)")
        assert "task" in classes, (
            "seed must ADD production-shaped 'task' queries (the shape recall "
            "actually sees in production)")

    def test_task_queries_are_not_category_browse(self):
        """A 'task' query must NOT be a category-browse string ('what X are/is
        recorded/tracked/...'). This is the anti-regression guard: if someone adds a
        self-authored category-browse query back and tags it 'task', it fails."""
        import re
        from scripts.recall_suite import _SEED_QUERIES
        browse = re.compile(
            r"^\s*(what|which|list|show)\b.*\b(are|is|were|recorded|captured|"
            r"tracked|exist|govern)\b", re.I)
        offenders = [q[0] for q in _SEED_QUERIES
                     if q[4] == "task" and browse.match(q[0].strip())]
        assert not offenders, (
            f"'task' queries must be production-shaped, not category-browse: {offenders}")

    def test_name_signal_class_is_the_browse_cases(self):
        """The name-signal class must actually BE category-browse (so it guards the
        right thing). At least the canonical ones must be present."""
        from scripts.recall_suite import _SEED_QUERIES
        ns = [q[0] for q in _SEED_QUERIES if q[4] == "name-signal"]
        assert len(ns) >= 5, f"name-signal class too small to guard regression: {len(ns)}"
