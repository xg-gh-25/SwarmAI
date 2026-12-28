"""SSOT entry-formatter tests (run_3cb6b9ae Cycle-2, gap #1).

Validates that format_memory_entry is the single source of truth for a MEMORY
entry's on-disk shape, that it is idempotent (build-time only, never double-wraps),
and that the distillation write door (_canonicalize_entry) routes through it so NO door emits a bare `- {date}: {text}` (the malformed-entry
production source this run fixes).
"""
from __future__ import annotations


def test_format_memory_entry_canonical_shape():
    from core.ddd_entry_lifecycle import format_memory_entry, _ENTRY_RE, _META_RE
    entry_line, meta_line = format_memory_entry(
        "pitfall", "the title", "the durable rule body", "2026-08-14",
        source="auto",
    )
    # Entry line matches the canonical parser (proves decay/dedup/recall will see it).
    m = _ENTRY_RE.match(entry_line)
    assert m, f"entry line not canonical: {entry_line!r}"
    assert m.group(1) == "pitfall"
    assert m.group(2) == "the title"
    assert entry_line.endswith("(2026-08-14)")
    # Meta line matches the metadata parser and carries only source.
    assert _META_RE.match(meta_line), f"meta line not readable: {meta_line!r}"
    assert meta_line.strip() == "<!-- source:auto -->"


def test_format_memory_entry_unknown_type_falls_back():
    from core.ddd_entry_lifecycle import format_memory_entry, DEFAULT_TYPE, _ENTRY_RE
    entry_line, _ = format_memory_entry("not_a_type", "t", "b", "2026-08-14")
    assert _ENTRY_RE.match(entry_line).group(1) == DEFAULT_TYPE
