"""The Brain page's search over everything and its week (core/brain_find, GET /ddd/brain/search
and /ddd/brain/recent; docs/design/2026-12-27-places.md, "Brain").

Questions, one per test:
- does one search find an entry of a Brain, of memory, a correction and a Library document,
  each whole, with where it is, its line and its day, best first?
- is an entry that also stands in an archive shown once, as the one in force?
- does a path outside the workspace's Brains never leave (a mounted folder, a repository)?
- can only an entry that a withdrawal resolves carry an anchor?
- are there at most 40, and is nothing cut?
- does a store that fails get named, and the others still answer? is an index that cannot
  be read told from one that holds nothing?
- does a file that did not change stay parsed, and a changed one get read again?
- does a search in one Brain find only what that Brain holds?
- are the week's decisions and corrections newest first, at most 20 of each, a folded
  correction included, and one that was replaced, retired or is older left out?
- does one Brain answer with its last decisions whenever they were made, and with what each
  of its documents got this week?
- does a worker Hive read neither memory nor corrections?
- do the routes answer off the event loop, refuse an unknown Brain, and count the search?
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import brain_find, cognition

NOW = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
TECH = "Projects/P/2-understanding/TECH.md"
PROJECT = "Projects/Q/2-understanding/PROJECT.md"


def _entry(kind, title, unit, body="The quokka body of it. **Why:** because."):
    return f"- [{kind}] **{title}** {body} <!-- cand:{unit} -->\n  <!-- source:S7 -->\n"


def _record(conn, unit, at, target=TECH):
    cid = unit.removesuffix(".unit")
    conn.execute("INSERT INTO ingestion_inbox(id,idem_key,source,source_ref,lane,payload,payload_schema,"
                 "content_hash,envelope,project_snapshot,created_at,source_v2) VALUES(?,?,'S7','sess-1','session',"
                 "'{}','v2','h','{}','{}',?,'S7')", (cid, cid, at.isoformat()))
    conn.execute("INSERT INTO ingestion_units(unit_id,candidate_id,claim_group,state,owner_epoch,updated_at)"
                 " VALUES(?,?,?,'written',1,?)", (unit, cid, json.dumps({"title": unit}), at.isoformat()))
    conn.execute("INSERT INTO ingestion_writes(op_id,op_kind,unit_id,target_path,step,created_at,updated_at)"
                 " VALUES(?, 'ingestion_unit', ?, ?, 'done', ?, ?)",
                 (f"ingestion:{unit}", unit, target, at.isoformat(), at.isoformat()))


@pytest.fixture
def ws(tmp_path, monkeypatch):
    ws = tmp_path / "SwarmWS"
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    monkeypatch.setattr(brain_find, "_kept", {})
    for name, doc, text in (
        ("P", "TECH.md", "# TECH\n\n## Architecture\n\n" + _entry("decision", "Quokka gateway", "cand-a1.unit") + "\n"
         + _entry("decision", "Replaced quokka", "cand-a2.unit") + "\n" + _entry("decision", "Old quokka", "cand-a3.unit")
         + "\n- [guideline] **Hand written quokka** no marker here.\n"),
        ("Q", "PROJECT.md", "# PROJECT\n\n## Recent Decisions\n\n" + _entry("decision", "Newer quokka", "cand-b1.unit")
         + "\n" + _entry("correction", "A quokka is no rat", "cand-b2.unit")),
    ):
        und = ws / "Projects" / name / "2-understanding"
        und.mkdir(parents=True)
        (ws / "Projects" / name / ".project.json").write_text(json.dumps({"name": name}), encoding="utf-8")
        (und / doc).write_text(text, encoding="utf-8")
    # the same entry, retired once: the one in force stands for both
    (ws / "Projects/P/2-understanding/TECH-archive.md").write_text(
        "# TECH archive\n\n## Architecture\n\n" + _entry("decision", "Quokka gateway", "cand-a1.unit"), encoding="utf-8")
    lib = ws / "Knowledge/Library"
    lib.mkdir(parents=True)
    (lib / "animals.md").write_text("# Animals\n\n## Models\n\n" + _entry("model", "Quokka habitat", "cand-g1.unit"), encoding="utf-8")
    notes = ws / "Knowledge/Notes"
    notes.mkdir()
    (notes / "trip.md").write_text("# Trip\n\nintro\n\n## Quokka island\n\nWe saw one.\n", encoding="utf-8")
    ctx = ws / ".context"
    ctx.mkdir()
    (ctx / "MEMORY.md").write_text("# Memory\n\n## Memory Rules\n\n1. A quokka rule about this file.\n\n## Principles\n\n"
                                   "- [principle] **Quokkas first** — ask the quokka. (2026-11-02) <!-- cand:cand-m1.unit -->\n",
                                   encoding="utf-8")
    (ctx / "EVOLUTION.md").write_text(
        "# Evolution\n\n## Entry Format\n\nA quokka template.\n\n## Corrections Captured\n\n"
        "### C001 | 2026-12-26\n- **Correction**: **Ask the quokka before the wombat** It was asked last. **Why:** habit. "
        "**Holds:** C001, C002\n- C002 (2026-12-27): Folded quokka <!-- cand:cand-e2.unit -->\n<!-- cand:cand-e1.unit -->\n\n"
        "### C000 | 2026-10-01\n- **Correction**: **Long ago** Old. \n<!-- cand:cand-e0.unit -->\n", encoding="utf-8")
    (ctx / "EVOLUTION-archive-2026-12.md").write_text(
        "# EVOLUTION Archive\n\n## Folded into class entries\n\n### C002 | 2026-12-27\n- **Correction**: **Folded quokka** "
        "Its whole words.\n<!-- cand:cand-e2.unit -->\n\n## Retired\n\n### C003 | 2026-12-27\n- **Correction**: "
        "**Retired quokka** gone.\n<!-- cand:cand-e3.unit -->\n", encoding="utf-8")
    from core.ingestion.store import connect_rw
    conn = connect_rw()
    conn.execute("INSERT OR REPLACE INTO ingestion_owner(id,epoch,pid,started_at) VALUES(1,1,1,'t')")
    for unit, ago in (("cand-a1.unit", 2), ("cand-a2.unit", 2), ("cand-a3.unit", 9), ("cand-b1.unit", 1), ("cand-b2.unit", 3)):
        _record(conn, unit, NOW - timedelta(days=ago))
    a = f"{TECH}#Architecture#cand:"
    conn.execute("INSERT INTO ingestion_relations VALUES(?,?,?,'t',0)", (a + "cand-a1.unit", "supersedes", a + "cand-a2.unit"))
    conn.commit()
    conn.close()
    return ws


@pytest.fixture
def library(ws):
    """The full-text index as the app fills it: ``Knowledge/``, a mounted folder, and the
    documents of the repositories of two Brains."""
    from core.knowledge_store import KnowledgeStore, index_text_items, sync_knowledge_index
    from core.vec_db import open_vec_db
    with open_vec_db() as conn:
        store = KnowledgeStore(conn)
        store.ensure_tables()
        sync_knowledge_index(store, ws / "Knowledge")
        index_text_items(store, "mount:abc/", [("Quokka.pdf", "A quokka from a mounted folder.")])
        index_text_items(store, "bind:P/", [("app/docs/quokka.md", "## Quokka design\n\nIts plan.")])
        index_text_items(store, "bind:Q/", [("app/docs/x.md", "## Quokka\n\nnot P's quokka")])
        conn.commit()


def _by_title(out):
    return {i["title"]: i for i in out["items"]}


def test_one_search_finds_whole_entries_everywhere_with_where_they_are(ws, library):
    out = brain_find.search(ws, "quokka")
    hits = _by_title(out)
    assert out["unread"] == []
    gate = hits["Quokka gateway"]
    assert (gate["store"], gate["brain"], gate["type"], gate["path"], gate["line"]) == ("brain", "P", "decision", TECH, 5)
    assert gate["text"] == "The quokka body of it. **Why:** because."
    assert gate["date"] == (NOW - timedelta(days=2)).isoformat()
    memory = hits["Quokkas first"]
    assert (memory["store"], memory["path"], memory["date"]) == ("memory", ".context/MEMORY.md", "2026-11-02")
    told = hits["Ask the quokka before the wombat"]
    assert (told["store"], told["type"], told["date"], told["path"]) == ("corrections", "correction", "2026-12-26", ".context/EVOLUTION.md")
    assert told["text"] == "It was asked last. **Why:** habit.\n- 2026-12-27: Folded quokka"      # no entry numbers
    general = hits["Quokka habitat"]
    assert (general["brain"], general["path"]) == ("General", "Knowledge/Library/animals.md")
    trip = hits["Quokka island"]
    assert (trip["store"], trip["path"], trip["line"], trip["text"]) == ("library", "Knowledge/Notes/trip.md", 5, "We saw one.")
    # what stands in two stores is found in one: an archived correction is no document too
    assert {i["store"] for i in out["items"] if "Retired quokka" in i["title"] + i["text"]} == {"corrections"}
    # how the files are kept is no knowledge
    assert not any("template" in i["text"] or "quokka rule" in i["text"] for i in out["items"])


def test_best_first_across_the_stores(ws, library):
    first = brain_find.search(ws, "ask before the wombat")["items"][0]
    assert first["title"] == "Ask the quokka before the wombat"


def test_an_entry_and_its_archived_copy_are_one_the_one_in_force(ws, library):
    same = [i for i in brain_find.search(ws, "gateway")["items"] if i["title"] == "Quokka gateway"]
    assert [(i["path"], i["archived"]) for i in same] == [(TECH, False)]


def test_a_path_outside_the_brains_never_leaves(ws, library):
    out = brain_find.search(ws, "quokka mounted folder")
    mounted = next(i for i in out["items"] if "mounted folder" in i["text"])
    assert mounted["path"] is None and mounted["line"] is None
    assert all(i["path"] is None or i["path"].startswith(("Projects/", "Knowledge/", ".context/")) for i in out["items"])
    assert str(ws) not in json.dumps(out)


def test_only_what_a_withdrawal_resolves_has_an_anchor(ws, library):
    from core.ingestion.units import parse_units
    hits = _by_title(brain_find.search(ws, "quokka"))
    for title, path in (("Quokka gateway", TECH), ("Quokkas first", ".context/MEMORY.md"),
                        ("Ask the quokka before the wombat", ".context/EVOLUTION.md")):
        assert hits[title]["anchor"] in {u.anchor for u in parse_units(ws / path, root=ws)}
    assert hits["Hand written quokka"]["anchor"] is None
    assert hits["Quokka island"]["anchor"] is None


def test_an_entry_whose_marker_names_another_one_too_is_not_withdrawn_by_it(ws, library):
    """A line copied by hand keeps the marker of what it was copied from: with it, "this is not
    right" about the copy took out the original. Nowhere is it offered, and the withdrawal
    itself refuses."""
    from core import brain_knowledge
    from core.ingestion.governed_edit import AmbiguousEntry, _redaction_span
    text = (ws / TECH).read_text(encoding="utf-8")
    (ws / TECH).write_text(text + "\n" + _entry("decision", "Quokka copied", "cand-a1.unit"), encoding="utf-8")
    hits = _by_title(brain_find.search(ws, "quokka"))
    assert hits["Quokka copied"]["anchor"] is None and hits["Quokka gateway"]["anchor"] is None
    items = [i for layer in brain_knowledge.knowledge(ws, "P", "all")["layers"] for i in layer["items"]]
    assert {i["anchor"] for i in items if i["title"] == "Quokka copied"} == {None}
    assert all(d["anchor"] is None for d in brain_find.of_brain(ws, "P")["decisions"] if d["title"].startswith("Quokka"))
    with pytest.raises(AmbiguousEntry):
        _redaction_span((ws / TECH).read_bytes(), ws / TECH, f"{TECH}#Architecture#cand:cand-a1.unit")


def test_a_class_entry_is_not_named_by_what_is_folded_into_it(ws, library):
    evolution = ws / ".context/EVOLUTION.md"
    evolution.write_text("# E\n\n## Corrections Captured\n\n### C010 | 2026-12-26\n- **Correction**: **Numbat class** its words.\n"
                         "- C011 (2026-12-27): Folded numbat <!-- cand:cand-f9.unit -->\n", encoding="utf-8")
    hit = _by_title(brain_find.search(ws, "numbat"))["Numbat class"]
    assert hit["anchor"] is None


def test_at_most_forty_and_none_is_cut(ws, library):
    body = "quokka " + "long words " * 300
    (ws / TECH).write_text("# TECH\n\n## Architecture\n\n" + "\n".join(
        _entry("pitfall", f"Quokka {i}", f"cand-{i:04x}.unit", body) for i in range(90)), encoding="utf-8")
    out = brain_find.search(ws, "quokka")
    assert len(out["items"]) == brain_find.MAX_HITS
    assert all(i["text"] == body.strip() for i in out["items"] if i["title"].startswith("Quokka ") and i["type"] == "pitfall")


def test_one_plain_word_finds_every_document_not_only_what_a_prompt_has_room_for(ws):
    notes = ws / "Knowledge/Notes"
    for i in range(12):
        (notes / f"n{i}.md").write_text(f"# N{i}\n\n## Numbat {i}\n\n" + f"A numbat, seen on day {i}. " * 60, encoding="utf-8")
    for i in range(12):                      # the General Brain's own, best matches of the index
        (ws / f"Knowledge/Library/l{i}.md").write_text(f"# L{i}\n\n## Models\n\n" + _entry("model", f"Numbat numbat {i}", f"cand-c{i:x}.unit", "numbat"), encoding="utf-8")
    _index(ws)
    out = brain_find.search(ws, "numbat")
    assert out["unread"] == []
    assert len({i["path"] for i in out["items"] if i["store"] == "library"}) == 12
    assert len([i for i in out["items"] if i["brain"] == "General"]) == 12      # each once


@pytest.mark.parametrize("how", ["cannot be opened", "is broken inside", "fails while it is searched"])
def test_an_index_that_cannot_be_read_is_named_and_the_others_answer(ws, library, monkeypatch, how):
    from core import vec_db
    if how == "cannot be opened":
        def broken(**_kw):
            raise OSError("disk")
        monkeypatch.setattr(vec_db, "open_vec_db", broken)
    elif how == "fails while it is searched":
        import sqlite3

        from core.knowledge_store import KnowledgeStore
        def malformed(*_a, **_kw):
            raise sqlite3.DatabaseError("malformed")
        monkeypatch.setattr(KnowledgeStore, "fts5_search", malformed)
    else:
        with vec_db.open_vec_db() as conn:
            conn.execute("DROP TABLE knowledge_chunks")
            conn.commit()
    out = brain_find.search(ws, "gateway")
    assert out["unread"] == ["library"]
    assert out["items"][0]["title"] == "Quokka gateway"
    assert brain_find.search(ws, "quokka", "P")["unread"] == ["repository"]


def _index(ws):
    from core.knowledge_store import KnowledgeStore, sync_knowledge_index
    from core.vec_db import open_vec_db
    with open_vec_db() as conn:
        store = KnowledgeStore(conn)
        store.ensure_tables()
        sync_knowledge_index(store, ws / "Knowledge")


def test_an_entry_in_the_internal_folder_says_where_it_is(ws):
    (ws / "Knowledge/Internal").mkdir()
    (ws / "Knowledge/Internal/dig.md").write_text("# D\n\n## Models\n\n" + _entry("model", "Wombat hole", "cand-i1.unit", "A bandicoot digs."), encoding="utf-8")
    _index(ws)
    (hit,) = brain_find.search(ws, "bandicoot")["items"]
    assert (hit["brain"], hit["path"], hit["title"]) == ("General", "Knowledge/Internal/dig.md", "Wombat hole")


def test_a_heading_that_stands_twice_shows_the_section_that_matched(ws):
    (ws / "Knowledge/Notes/days.md").write_text("# Days\n\n## Monday\n\n### Notes\n\nA bilby, one.\n\n## Tuesday\n\n### Notes\n\nA numbat, two.\n\nAnd more.\n", encoding="utf-8")
    _index(ws)
    (hit,) = brain_find.search(ws, "numbat")["items"]
    assert (hit["title"], hit["text"], hit["line"]) == ("Notes", "A numbat, two.\n\nAnd more.", 11)


def test_a_very_long_one_does_not_push_out_the_others(ws):
    (ws / "Knowledge/Notes/talk.md").write_text("# Talk\n\n## Transcript\n\n" + "Nothing of note.\n\n" * 26_000 + "A wombat spoke.\n\nThen more.\n", encoding="utf-8")
    (ws / PROJECT).write_text("# PROJECT\n\n## Recent Decisions\n\n" + "\n".join((
        _entry("decision", "Endless", "cand-d1.unit", "wombat yodel " * 40_000),
        _entry("decision", "Endless too", "cand-d3.unit", "wombat yodel " * 40_000),
        _entry("decision", "Short one", "cand-d2.unit", "A wombat and much else."))), encoding="utf-8")
    _index(ws)
    out = brain_find.search(ws, "wombat yodel")
    assert len([i for i in out["items"] if i["title"].startswith("Endless")]) == 1      # the best one, however long
    hits = _by_title(out)
    assert hits["Short one"]["text"] == "A wombat and much else."
    assert hits["Transcript"]["text"] == "A wombat spoke.\n\nThen more."        # the passage, its paragraphs whole


def test_no_index_yet_is_nothing_to_search_not_a_failure(ws):
    assert brain_find.search(ws, "gateway")["unread"] == []


def test_a_code_search_that_fails_is_named(ws, library, monkeypatch):
    from core import recall_multi
    monkeypatch.setattr(recall_multi, "_codeintel_recall", lambda *_a, **_k: 1 / 0)
    assert brain_find.search(ws, "quokka", "P")["unread"] == ["code"]


def test_a_brain_with_only_documents_of_its_own_is_searched(ws, library):
    deep = ws / "Projects/R/2-understanding/knowledge/designs"
    deep.mkdir(parents=True)
    (deep / "d.md").write_text("# D\n\n## Bilby burrow\n\nIt floods.\n", encoding="utf-8")
    assert _by_title(brain_find.search(ws, "bilby"))["Bilby burrow"]["brain"] == "R"


def test_nothing_is_asked_for_an_empty_query(ws, monkeypatch):
    monkeypatch.setattr(brain_find, "_names", lambda: 1 / 0)
    assert brain_find.search(ws, "   ") == {"query": "", "items": [], "unread": []}


def test_a_file_is_parsed_again_only_when_it_changed(ws, library, monkeypatch):
    from core import addressing
    read = []
    real = addressing.ddd_units
    monkeypatch.setattr(addressing, "ddd_units", lambda n: read.append(n) or real(n))
    brain_find.search(ws, "quokka")
    brain_find.search(ws, "gateway")
    assert sorted(read) == ["General", "P", "Q"]
    (ws / PROJECT).write_text("# PROJECT\n\n## Recent Decisions\n\n" + _entry("decision", "Numbat now", "cand-b9.unit"), encoding="utf-8")
    assert _by_title(brain_find.search(ws, "numbat"))["Numbat now"]["brain"] == "Q"
    assert read[3:] == ["Q"]


def test_a_search_in_one_brain_finds_what_it_holds(ws, library, monkeypatch):
    from core import recall_multi
    monkeypatch.setattr(recall_multi, "_codeintel_recall", lambda q, project, refresh: [
        {"name": "Quokka", "file_path": "src/q.ts", "repo": "app", "line": 7, "signature": "class Quokka"}])
    out = brain_find.search(ws, "quokka", "P")
    assert {i["brain"] for i in out["items"]} == {"P"}
    doc = _by_title(out)["Quokka design"]
    assert (doc["store"], doc["doc"], doc["path"], doc["text"]) == ("repository", "app/docs/quokka.md", None, "Its plan.")
    code = out["items"][-1]                    # code comes after what was written down
    assert (code["store"], code["doc"], code["line"], code["text"]) == ("code", "app/src/q.ts", 7, "class Quokka")
    assert {i["brain"] for i in brain_find.search(ws, "quokka", "General")["items"]} == {"General"}


def test_this_week_newest_first(ws):
    out = brain_find.recent(ws, now=NOW)
    # replaced (a2) and older than a week (a3) are not there
    assert [(d["title"], d["brain"]) for d in out["decisions"]] == [("Newer quokka", "Q"), ("Quokka gateway", "P")]
    assert out["decisions"][0]["text"] == "The quokka body of it. **Why:** because."
    # a folded one with its whole words; a retired one and an old one are not
    assert [c["title"] for c in out["corrections"]] == ["Folded quokka", "Ask the quokka before the wombat", "A quokka is no rat"]
    folded = out["corrections"][0]
    assert folded["text"] == "Its whole words."
    assert "unit_id" not in folded
    from core.ingestion.governed_edit import _folded_span
    main = ws / ".context/EVOLUTION.md"
    assert _folded_span(main, main.read_bytes(), folded["anchor"].rsplit("#", 1)[-1]) is not None


def test_a_correction_with_a_known_time_is_compared_by_it_not_by_its_day(ws):
    evo = ws / ".context/EVOLUTION.md"
    evo.write_text(evo.read_text(encoding="utf-8") + "\n### C004 | 2026-12-20\n- **Correction**: **Eight days old** Nearly. \n"
                   "<!-- cand:cand-e4.unit -->\n\n### C005 | 2026-12-20\n- **Correction**: **Just in time** Yes. \n<!-- cand:cand-e5.unit -->\n", encoding="utf-8")
    from core.ingestion.store import connect_rw
    conn = connect_rw()
    _record(conn, "cand-e4.unit", NOW - timedelta(days=7, hours=1), ".context/EVOLUTION.md")
    _record(conn, "cand-e5.unit", NOW - timedelta(days=7) + timedelta(hours=1), ".context/EVOLUTION.md")
    conn.commit()
    conn.close()
    titles = [c["title"] for c in brain_find.recent(ws, now=NOW)["corrections"]]
    assert "Just in time" in titles and "Eight days old" not in titles


def test_one_brain_its_last_decisions_whenever_and_its_documents_this_week(ws):
    out = brain_find.of_brain(ws, "P", now=NOW)
    assert [d["title"] for d in out["decisions"]] == ["Quokka gateway", "Old quokka"]      # nine days old
    assert out["week_by_doc"] == {"TECH.md": 1}                                            # neither the old nor the replaced


def test_at_most_twenty_of_each(ws):
    from core.ingestion.store import connect_rw
    units = [f"cand-{i:04x}.unit" for i in range(30)]
    (ws / TECH).write_text("# TECH\n\n## Architecture\n\n" + "\n".join(_entry("decision", f"D{i}", u) for i, u in enumerate(units)), encoding="utf-8")
    conn = connect_rw()
    for i, u in enumerate(units):
        _record(conn, u, NOW - timedelta(hours=i))
    conn.commit(); conn.close()
    got = [d["title"] for d in brain_find.recent(ws, now=NOW)["decisions"]]
    assert got == [f"D{i}" for i in range(20)]


def test_an_archive_not_touched_this_week_is_not_read(ws, monkeypatch):
    shard = ws / ".context/EVOLUTION-archive-2026-12.md"
    old = (NOW - timedelta(days=30)).timestamp()
    os.utime(shard, (old, old))
    read = []
    real = cognition.file_units
    monkeypatch.setattr(cognition, "file_units", lambda s, p: read.append(p.name) or real(s, p))
    brain_find.recent(ws, now=NOW)
    assert read == ["EVOLUTION.md"]


def test_a_worker_hive_reads_neither_memory_nor_corrections(ws, library, monkeypatch):
    from core import app_role
    monkeypatch.setattr(app_role, "is_worker", lambda: True)
    assert {i["store"] for i in brain_find.search(ws, "quokka")["items"]} == {"brain"}
    assert {c["store"] for c in brain_find.recent(ws, now=NOW)["corrections"]} == {"brain"}


# ── the routes ───────────────────────────────────────────────────────────────

@pytest.fixture
def client(ws, library, monkeypatch):
    import routers.ddd_brain as m
    monkeypatch.setattr(m, "_workspace_root", lambda: ws)
    app = FastAPI()
    app.include_router(m.router, prefix="/api/ddd")
    return TestClient(app)


def test_the_search_route_counts_itself_and_refuses_an_unknown_brain(client):
    from core import recall_metrics
    recall_metrics.reset_for_test()
    assert client.get("/api/ddd/brain/search?q=").json() == {"query": "", "items": [], "unread": [], "further": False}
    body = client.get("/api/ddd/brain/search", params={"q": "gateway"}).json()
    assert body["items"][0]["title"] == "Quokka gateway"
    assert client.get("/api/ddd/brain/search", params={"q": "quokka", "brain": "general"}).json()["items"][0]["brain"] == "General"
    for outside in ("Nope", "../..", "P/2-understanding"):
        assert client.get("/api/ddd/brain/search", params={"q": "x", "brain": outside}).status_code == 404
    counted = [s for s in recall_metrics.drain_samples() if s["context"] == "brainhub_overlay"]
    assert [s["hit_count"] for s in counted] == [len(body["items"]), 1]          # the empty one is no search


def test_the_routes_run_off_the_event_loop(client, monkeypatch):
    ran = []
    monkeypatch.setattr(brain_find, "search", lambda *a: ran.append(threading.current_thread().name) or {"query": "", "items": [], "unread": []})
    monkeypatch.setattr(brain_find, "recent", lambda *a: ran.append(threading.current_thread().name) or {"decisions": [], "corrections": []})
    client.get("/api/ddd/brain/search?q=a")
    assert client.get("/api/ddd/brain/recent").json() == {"decisions": [], "corrections": []}
    # a search never holds a thread the other pages are read on
    assert ["brain_search" in ran[0], "nav" in ran[1]] == [True, True]


def test_the_recent_route_for_one_brain(client):
    assert set(client.get("/api/ddd/brain/recent", params={"brain": "P"}).json()) == {"decisions", "week_by_doc"}
    assert client.get("/api/ddd/brain/recent", params={"brain": "../P"}).status_code == 404


def test_the_general_brain_says_how_many_entries_it_has(client):
    general = client.get("/api/ddd/brains").json()["general"]
    assert general["entries"] == 1


def test_the_recent_route_is_not_taken_for_a_brain(client):
    body = client.get("/api/ddd/brain/recent")
    assert body.status_code == 200 and set(body.json()) == {"decisions", "corrections"}
