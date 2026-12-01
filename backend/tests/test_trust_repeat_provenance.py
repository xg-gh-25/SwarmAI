"""Who wrote an earlier entry is read from CDF's own records, never from a marker.

Before: every baseline entry without a CDF unit id was registered as the user's own words
(raising the strength of whatever cited it). Markers are comments in files an agent can
write. Now an entry counts as a person's only with the writer's record that a person's
edit introduced it; unknown origin is recorded as ``unknown`` and raises nothing.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest


PLAIN = ("- [correction] **Called a constant dead after grepping only production code** "
         "a test imported it.")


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
