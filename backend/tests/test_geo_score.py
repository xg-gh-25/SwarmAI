"""Tests for Pollinate's copy check (geo_score.py): warnings for generic openers,
unsupported superlatives and text that names nothing; no score.
"""
import json
import subprocess
import sys
from pathlib import Path
from textwrap import dedent

import pytest

SCRIPT_PATH = Path(__file__).parent.parent / "skills" / "s_pollinate" / "scripts" / "geo_score.py"


# ── Fixtures ────────────────────────────────────────────────────────────────


HIGH_QUALITY_ARTICLE = dedent("""\
# AI Agent Harnesses Are Dead. Long Live Agent Harnesses.

**By REDACTED_NAME** · Updated May 15, 2026

## TL;DR

Agent harnesses that wrap LLM APIs with retry logic and tool routing are commoditized.
The new moat is persistent context — memory that compounds across sessions. SwarmAI's
approach (self-sovereign memory + DDD knowledge layer) outperforms 3 alternatives by 2.7x
on recall benchmarks (n=1,552 sessions over 8 weeks).

## Key Findings

According to a 2026 Stanford HAI report, 73% of enterprise AI deployments fail
due to context loss between sessions. Dr. Sarah Chen (Stanford HAI) notes: "The
bottleneck isn't intelligence — it's continuity."

Our measurements show:
- Session resume enrichment: 50-100K tokens reconstructed in 0.46s (vs 3-5K baseline)
- Memory recall precision: 94.2% on verified claims (FTS5 + keyword hybrid)
- Evolution pipeline: 6.1% correction detection rate with confidence-gated deployment
- Context assembly: 39K tokens in 78ms (L1 cache hit)
- DDD cultivation: 4 documents × 3 maturity levels × automated health scoring

Professor James Liu (CMU) observes: "Self-sovereign memory is the only architecture
that survives model provider switches without data loss."

## Methodology

We compared 4 architectures over 8 weeks of daily use:
1. SwarmAI (self-sovereign, local-first)
2. Claude Memory (platform-managed)
3. MemPalace (embedding-heavy, 96.6% recall)
4. Raw JSONL replay (Claude Code style)

All tests used identical prompts across 1,552 sessions.

### Limitations

This study has several limitations:
- Single user (n=1) — patterns may not generalize
- Self-reported recall quality — no external annotation
- macOS-only testing environment
""")


LOW_QUALITY_ARTICLE = dedent("""\
In today's rapidly evolving landscape of artificial intelligence, many companies
are building agent frameworks. These tools are transforming how we think about
software development and are revolutionizing the industry.

Studies show that AI is becoming more important every day. Experts agree that
the future will be shaped by these technologies. Many organizations are adopting
AI solutions to improve their workflows.

The benefits are numerous and the potential is unlimited. As we move forward,
it's clear that AI will continue to play an increasingly important role in our lives.
""")


# ── Helper ──────────────────────────────────────────────────────────────────


def run_scorer(content: str, tmp_path: Path) -> dict:
    """Write content to tmp file and run geo_score.py, return parsed JSON."""
    content_file = tmp_path / "article.md"
    content_file.write_text(content, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), str(content_file), "--json"],
        capture_output=True, text=True, timeout=30,
    )
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        pytest.fail(f"Script did not return valid JSON.\nstdout: {result.stdout}\nstderr: {result.stderr}")


# ── Tests: Anti-patterns ────────────────────────────────────────────────────


class TestAntiPatterns:
    """Specific anti-patterns trigger warnings."""

    def test_generic_opener_warned(self, tmp_path):
        result = run_scorer(LOW_QUALITY_ARTICLE, tmp_path)
        assert any("generic opener" in w for w in result["warnings"])

    def test_unsupported_superlative_warned(self, tmp_path):
        result = run_scorer(LOW_QUALITY_ARTICLE, tmp_path)
        assert any("unsupported superlative" in w for w in result["warnings"])

    def test_no_entities_warned(self, tmp_path):
        result = run_scorer(LOW_QUALITY_ARTICLE, tmp_path)
        assert any("zero named entities" in w for w in result["warnings"])

    def test_specific_article_has_no_warnings(self, tmp_path):
        assert run_scorer(HIGH_QUALITY_ARTICLE, tmp_path)["warnings"] == []


# ── Tests: Output format ────────────────────────────────────────────────────


class TestOutputFormat:
    """Script returns well-structured JSON."""

    def test_json_structure(self, tmp_path):
        result = run_scorer(LOW_QUALITY_ARTICLE, tmp_path)
        assert set(result) == {"warnings"}  # warnings only: no score, no pass line
        assert all(isinstance(w, str) for w in result["warnings"])

    def test_exit_code_0_with_or_without_warnings(self, tmp_path):
        # Warnings are information for the rewrite, not a failed check.
        for article in (HIGH_QUALITY_ARTICLE, LOW_QUALITY_ARTICLE):
            content_file = tmp_path / "article.md"
            content_file.write_text(article, encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SCRIPT_PATH), str(content_file), "--json"],
                capture_output=True, text=True, timeout=30,
            )
            assert result.returncode == 0

    def test_exit_code_1_on_missing_file(self, tmp_path):
        result = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), str(tmp_path / "missing.md"), "--json"],
            capture_output=True, text=True, timeout=30,
        )
        assert result.returncode == 1
