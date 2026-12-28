"""Acceptance tests: MEMORY.md / EVOLUTION.md are changed whole entries at a time.

Design: docs/design/2026-10-25-memory-write-entry-dedup.md (v4), §6.

Each test names the symptom (S1-S8) or invariant it pins. Tests marked RED were
written before the fix and fail on main; tests marked PIN pass on main and guard
behaviour the fix must keep. All work on synthetic files under tmp_path; nothing
reads the live workspace.

Invariant: every write, sweep or removal adds, replaces or removes whole entry
spans (lead bullet + continuation + metadata + indented tail, or a whole ``###``
block); duplicates are judged only by the sweep, by one signature.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from core.ddd_entry_lifecycle import format_memory_entry, parse_entries


def _entry(etype: str, title: str, body: str, d: str, run_id: str | None = None) -> str:
    lead, meta = format_memory_entry(etype, title, body, d, run_id)
    return f"{lead}\n{meta}"


def _memory(tmp_path: Path, body_by_section: dict[str, str]) -> Path:
    ctx = tmp_path / ".context"
    ctx.mkdir(parents=True, exist_ok=True)
    parts = ["# MEMORY", ""]
    for sec, body in body_by_section.items():
        parts += [f"## {sec}", body, ""]
    p = ctx / "MEMORY.md"
    p.write_text("\n".join(parts), encoding="utf-8")
    return p


# ── Sweeps remove whole spans (S5, S7) and judge duplicates by one signature ─

def _duplicates(path: Path) -> list[str]:
    from core.ddd_entry_lifecycle import reclaim_duplicate_entries
    return reclaim_duplicate_entries(path.read_text(encoding="utf-8")).candidates


@pytest.mark.parametrize("etype,sections", [
    ("decision", ("Decisions", "Principles")),          # PIN (protected on main)
    ("guideline", ("Guidelines", "Standing Preferences")),  # RED (main groups file-wide)
])
def test_same_entry_in_two_sections_is_kept(tmp_path, etype, sections):
    """Section-scoped: a deliberate cross-section repeat is not a duplicate."""
    e = _entry(etype, "Cross reference", "identical body text here", "2026-10-24")
    mem = _memory(tmp_path, {sections[0]: e, sections[1]: e})
    assert _duplicates(mem) == []


# ── Pins: what must not change ─────────────────────────────────────────────

def test_pin_parse_entries_default_reads_bullets_inside_h3():
    """PIN. Default parse_entries on a DDD doc with ### E001 headers is unchanged."""
    doc = "## Notes\n\n### E001 | 2026-10-01\n- **Name**: first item\n- **What**: detail line\n"
    titles = [e.title for e in parse_entries(doc)]
    assert titles == ["Name", "What"]
