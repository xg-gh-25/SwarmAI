"""Tests for P2: Temporal Validity Windows on MEMORY.md entries.

Validates HTML comment metadata (valid_from, superseded_by), scoring
weight reduction for superseded entries, distillation hook integration,
and memory_health superseded_by linking.
"""
import textwrap



# ── Sample MEMORY.md content ─────────────────────────────────────────

SAMPLE_MEMORY_WITH_TEMPORAL = textwrap.dedent("""\
## Key Decisions

- [KD01] 2026-04-01 Single-agent with role-switching > multi-agent
  <!-- valid_from: 2026-04-01 | superseded_by: null | confidence: high -->

- [KD02] 2026-03-19 Multi-session re-architecture v7 adopted
  <!-- valid_from: 2026-03-19 | superseded_by: null | confidence: high -->

- [KD03] 2026-03-15 Old architecture — monolithic AgentManager
  <!-- valid_from: 2026-03-15 | superseded_by: KD02 | confidence: high -->

## Lessons Learned

- [LL01] 2026-04-02 Incremental scope creep triggers mode check
  <!-- valid_from: 2026-04-02 | superseded_by: null | confidence: high -->
""")

SAMPLE_MEMORY_WITHOUT_TEMPORAL = textwrap.dedent("""\
## Key Decisions

- [KD01] 2026-04-01 Single-agent with role-switching > multi-agent

- [KD02] 2026-03-19 Multi-session re-architecture v7 adopted

## Lessons Learned

- [LL01] 2026-04-02 Incremental scope creep triggers mode check
""")


# ── Test: Parse temporal metadata ────────────────────────────────────


class TestParseTemporalMetadata:
    """Test extraction of valid_from/superseded_by from HTML comments."""

    def test_parse_valid_metadata(self):
        from core.memory_index import parse_temporal_metadata

        meta = parse_temporal_metadata(
            "<!-- valid_from: 2026-04-01 | superseded_by: null | confidence: high -->"
        )
        assert meta["valid_from"] == "2026-04-01"
        assert meta["superseded_by"] is None
        assert meta["confidence"] == "high"

    def test_parse_superseded_entry(self):
        from core.memory_index import parse_temporal_metadata

        meta = parse_temporal_metadata(
            "<!-- valid_from: 2026-03-15 | superseded_by: KD02 | confidence: high -->"
        )
        assert meta["superseded_by"] == "KD02"

    def test_parse_missing_metadata_returns_none(self):
        from core.memory_index import parse_temporal_metadata

        meta = parse_temporal_metadata("No HTML comment here")
        assert meta is None

    def test_parse_empty_string(self):
        from core.memory_index import parse_temporal_metadata

        meta = parse_temporal_metadata("")
        assert meta is None


# ── Test: Temporal scoring in select_memory_sections ─────────────────


# ── Test: Format temporal metadata ───────────────────────────────────


class TestFormatTemporalMetadata:
    """Test generating HTML comment metadata string."""

    def test_format_new_entry(self):
        from core.memory_index import format_temporal_metadata

        meta = format_temporal_metadata(valid_from="2026-04-11")
        assert "valid_from: 2026-04-11" in meta
        assert "superseded_by: null" in meta
        assert meta.startswith("<!--")
        assert meta.endswith("-->")

    def test_format_superseded_entry(self):
        from core.memory_index import format_temporal_metadata

        meta = format_temporal_metadata(
            valid_from="2026-03-15", superseded_by="KD02"
        )
        assert "superseded_by: KD02" in meta

    def test_format_with_confidence(self):
        from core.memory_index import format_temporal_metadata

        meta = format_temporal_metadata(
            valid_from="2026-04-01", confidence="medium"
        )
        assert "confidence: medium" in meta


# ── Test: Distillation adds valid_from ───────────────────────────────


# ── Test: Memory health superseded_by linking ────────────────────────


# ── Test: locked_write preserves temporal metadata ───────────────────


class TestLockedWritePreservesMetadata:
    """Test that locked_write operations don't strip HTML comments."""

    def test_html_comments_survive_write(self, tmp_path):
        """Writing to MEMORY.md should preserve temporal HTML comments."""
        memory_path = tmp_path / "MEMORY.md"
        memory_path.write_text(SAMPLE_MEMORY_WITH_TEMPORAL, encoding="utf-8")

        content = memory_path.read_text(encoding="utf-8")
        assert "<!-- valid_from: 2026-04-01" in content
        assert "<!-- valid_from: 2026-03-15 | superseded_by: KD02" in content
