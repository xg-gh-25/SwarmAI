"""Who wrote an earlier entry is read from CDF's own records, never from a marker.

Before: an earlier correction without a ``cand:`` marker counted as written by another
conversation or by the person (a "repeat" that opens EVOLUTION), a marker CDF had no
record of counted too, and every baseline entry without a CDF unit id was registered as
the user's own words (raising the strength of whatever cited it). Markers are comments
in files an agent can write. Now an earlier entry counts only with a CDF inbox record or
the writer's record that a person's edit introduced it; unknown origin is recorded as
``unknown`` and raises nothing.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_cdf_lesson_compounding import GENERAL, _earlier, _general, _repeat, inbox  # noqa: F401
from tests.test_cdf_refactor import _ws, user_check_agrees  # noqa: F401

PLAIN = ("- [correction] **Called a constant dead after grepping only production code** "
         "a test imported it.")


def _plain_general(ws: Path) -> None:
    """The earlier correction written without a CDF unit id (by hand, or by a command)."""
    _general(ws)
    path = ws / GENERAL
    text = path.read_text(encoding="utf-8")
    text = text.replace(" <!-- cand:cand-111111111111111111111111.unit -->", "")
    # another entry CDF wrote keeps the document one CDF writes into (the pool's rule)
    text += ("- [correction] **Pushed without running the build** the release broke. "
             "<!-- cand:cand-333333333333333333333333.unit -->\n")
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def manifest(tmp_path, monkeypatch):
    from core.ingestion import writer
    path = tmp_path / "state" / "baseline.json"
    path.parent.mkdir(parents=True)
    monkeypatch.setattr(writer, "baseline_path", lambda: path)

    def record(anchor: str, origin: str) -> None:
        file_path, _, rest = anchor.partition("#")
        section, _, identity = rest.rpartition("#")
        path.write_text(json.dumps({"version": 1, "files": {file_path: {"file_hash": "x", "units": [
            {"section": section, "identity": identity, "byte_hash": "0" * 64,
             "origin": origin, "trust": "user"}]}}}), encoding="utf-8")
    return record


def test_unknown_origin_does_not_open_evolution(tmp_path, inbox, manifest):
    ws = _ws(tmp_path)
    _plain_general(ws)
    earlier = _earlier(ws)
    assert "cand:" not in earlier.text
    got = _repeat(ws, repeats=earlier.shown())
    assert got.destination.relative_path == GENERAL, got        # no record: not a repeat
    manifest(earlier.anchor, "unknown")
    assert _repeat(ws, repeats=earlier.shown()).destination.relative_path == GENERAL


def test_a_person_source_counts(tmp_path, inbox, manifest):
    ws = _ws(tmp_path)
    _plain_general(ws)
    earlier = _earlier(ws)
    manifest(earlier.anchor, "person")
    got = _repeat(ws, repeats=earlier.shown())
    assert got.destination.store == "EVOLUTION", got
    assert got.version_vector["admitted_by"] == "repeat"


def test_a_marker_cdf_has_no_record_of_does_not_count(tmp_path, inbox):
    ws = _ws(tmp_path)
    _general(ws)
    earlier = _earlier(ws)
    import sqlite3
    from core.ingestion import store
    with store.connect_ro() as conn:                  # the fixture's db, read-only
        db = conn.execute("PRAGMA database_list").fetchone()[2]
    with sqlite3.connect(db) as conn:
        conn.execute("DELETE FROM ingestion_inbox")
    assert _repeat(ws, repeats=earlier.shown()).destination.relative_path == GENERAL


def test_baseline_records_origin_and_trusts_only_a_person(tmp_path, monkeypatch):
    from core.ingestion import writer
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setattr(writer, "_workspace", lambda: ws)
    doc = ws / "MEMORY.md"
    doc.write_text("# Memory\n\n## Decisions\n\n" + PLAIN + "\n", encoding="utf-8")
    plain = writer._manifest_entry(doc)["units"]
    assert plain and all(u["origin"] == "unknown" and u["trust"] == "inferred" for u in plain)
    by_person = writer._manifest_entry(doc, previous=None, person=True)["units"]
    assert all(u["origin"] == "person" and u["trust"] == "user" for u in by_person)
    # a unit already in the file keeps its recorded origin across a person's later edit
    kept = writer._manifest_entry(doc, previous={"units": plain}, person=True)["units"]
    assert all(u["origin"] == "unknown" and u["trust"] == "inferred" for u in kept)
    assert writer.person_actor("user:person:staged-change") and not writer.person_actor("user")
    # a manifest row from before origins were recorded
    assert writer.registered_trust({"identity": "abc", "trust": "user"}) == "inferred"
    assert writer.registered_trust({"identity": "cand:x", "trust": "user"}) == "user"


def test_a_corpus_root_of_unknown_origin_raises_no_strength(tmp_path, monkeypatch, manifest):
    monkeypatch.setenv("SWARM_DATA_DIR", str(tmp_path))
    from core.ingestion.api_v2 import resolve_evidence
    from core.ingestion.provenance import register_corpus_root
    locator = "MEMORY.md#Decisions#" + "a" * 64
    register_corpus_root(locator, "b" * 64, "user")           # registered as the user's
    weak = resolve_evidence([f"unit:{locator}"], session_id="s", run_id=None)
    assert weak.strength != "user_explicit", weak
    manifest(locator, "person")
    strong = resolve_evidence([f"unit:{locator}"], session_id="s", run_id=None)
    assert strong.strength == "user_explicit", strong


def test_only_a_reviewed_person_edit_is_a_person_and_only_for_what_it_added(tmp_path, monkeypatch):
    """``user:governance`` (a program rewriting EVOLUTION.md after a person's click) is
    no person; a person's adoption introduces only the units the file did not already
    hold on disk, even ones the baseline never saw (another writer put them there)."""
    from core.ingestion import writer
    from core.ingestion.units import parse_units
    assert writer.person_actor("user:person:staged-change")
    assert not writer.person_actor("user:governance") and not writer.person_actor("user")
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setattr(writer, "_workspace", lambda: ws)
    doc = ws / "MEMORY.md"
    doc.write_text("# Memory\n\n## Decisions\n\n" + PLAIN + "\n", encoding="utf-8")
    planted = [str(u.identity) for u in parse_units(doc, root=ws)]     # appended out of band
    doc.write_text(doc.read_text(encoding="utf-8") + "- [decision] **Mine** said by me.\n",
                   encoding="utf-8")
    rows = writer._manifest_entry(doc, previous=None, person=True, before=planted)["units"]
    origin = {r["identity"]: r["origin"] for r in rows}
    assert origin[planted[0]] == "unknown"
    assert [o for i, o in origin.items() if i not in planted] == ["person"]
