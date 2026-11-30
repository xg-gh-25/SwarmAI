"""The redesigned Cognition flow tab's backend (flow_view, queries.item_detail, entry_ids),
against a seeded ingestion.db and a temporary workspace.

Each test answers one question the tab puts in front of the person:
- can every written entry still in its file be withdrawn, from the list and the opened row,
  and nothing else; does the anchor the list gives really withdraw it through the route;
- is an entry already taken out marked so, and not offered again;
- does an Evolution entry show its number, and a class entry the numbers it holds;
- does a search for a number find the entry that has it;
- do the bars split by source add up to what was learned per bucket;
- does a scope (a file, a Brain) list its entries whatever their age, and only a scope;
- are the workspace's Brains named, so one that learned nothing can be shown.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from core import project_registry
from core.ingestion import entry_ids, flow_view, queries
from routers import ingestion

EVOLUTION = {"store": "EVOLUTION", "relative_path": ".context/EVOLUTION.md",
             "section": "Corrections Captured"}
IMPROVEMENT = {"store": "DDD", "project": "SwarmAI",
               "relative_path": "Projects/SwarmAI/2-understanding/IMPROVEMENT.md",
               "section": "What Worked"}

EVOLUTION_MD = """# Evolution

## Corrections Captured

### C200 | 2026-11-20
- **Correction**: **Old written correction** body
<!-- cand:c1.unit -->

### C081 | 2026-10-31
- **Correction**: **Reply in the user's language** Chinese in, Chinese out. **Holds:** C079, C081, C115
- C120 (2026-11-24): Keep the language after a continuation prompt <!-- cand:c5.unit -->
<!-- cand:c4.unit -->

### C225 | 2026-11-27
- **Correction**: **Write every reply in the user's language** even after tool output
<!-- cand:c3.unit -->

## Competence Learned

### K012 | 2026-11-20
- **Competence**: **Read the shard first** body
<!-- cand:c7.unit -->
"""


def iso(delta: timedelta = timedelta()) -> str:
    return (datetime.now(timezone.utc) + delta).isoformat()


def _seed(conn: sqlite3.Connection, n: int, source: str, state: str, reason: str | None,
          title: str, destination: dict | None, *, age: timedelta = timedelta(),
          source_ref: str = "session-1", write: str | None = None) -> None:
    cid = f"c{n}"
    claim = {"kind": "cognition", "type": "correction", "title": title, "what": f"{title} body"}
    conn.execute("""INSERT INTO ingestion_inbox
        (id,idem_key,source,source_ref,lane,payload,payload_schema,content_hash,envelope,
         project_snapshot,project_candidates,state,versions,created_at,source_v2)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (cid, f"idem{n}", source, source_ref, "session", json.dumps(claim), "cognition:v2",
         f"h{n}", "{}", "{}", "[]", "done", "{}", iso(-age), source))
    conn.execute("""INSERT INTO ingestion_units
        (unit_id,candidate_id,claim_group,decision,destination,reason,state,updated_at)
        VALUES(?,?,?,?,?,?,?,?)""",
        (f"{cid}.unit", cid, json.dumps(claim), json.dumps({"version_vector": {"basis": "user"}}),
         json.dumps(destination) if destination else None, reason, state, iso()))
    if write:
        conn.execute("""INSERT INTO ingestion_writes
            (op_id,op_kind,unit_id,target_path,step,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?)""",
            (f"ingestion:{cid}.unit", "ingestion_unit", f"{cid}.unit", write, "done", iso(), iso()))


def _withdrawal(conn: sqlite3.Connection, unit: str, original: str, status: str = "withdrawn") -> None:
    anchor = f".context/EVOLUTION.md#Corrections Captured#cand:{unit}"
    conn.execute("""INSERT INTO ingestion_writes
        (op_id,op_kind,unit_id,target_path,anchors_absent,relations,step,created_at,updated_at)
        VALUES(?,?,NULL,?,?,?,?,?,?)""",
        (f"user-redact:{unit}:{status}", "user_redact", ".context/EVOLUTION.md", json.dumps([original]),
         json.dumps([{"redact_anchor": anchor, "reason": "wrong", "status": status, "actor": "user"}]),
         "done", iso(), iso()))


@pytest.fixture
def ws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    workspace = tmp_path / "ws"
    (workspace / ".context").mkdir(parents=True)
    (workspace / ".context" / "EVOLUTION.md").write_text(EVOLUTION_MD, encoding="utf-8")
    for name in ("SwarmAI", "AIDLC"):
        (workspace / "Projects" / name / "2-understanding").mkdir(parents=True)
        (workspace / "Projects" / name / "2-understanding" / "TECH.md").write_text("# TECH\n", encoding="utf-8")
    (workspace / "Knowledge/Notes").mkdir(parents=True)
    (workspace / "Knowledge/Notes/a-note.md").write_text("- **A knowledge note** <!-- cand:c12.unit -->\n", encoding="utf-8")
    (workspace / IMPROVEMENT["relative_path"]).write_text(
        "# IMPROVEMENT\n\n## What Worked\n\n- [pitfall] **Project lesson** body <!-- cand:c10.unit -->\n",
        encoding="utf-8")
    path = tmp_path / "ingestion.db"
    from core.ingestion.store import _create
    _create(path, 1000).close()
    conn = sqlite3.connect(path)
    _seed(conn, 1, "S7", "written", "new", "Old written correction", EVOLUTION,
          age=timedelta(days=3), write=".context/EVOLUTION.md")
    _seed(conn, 2, "S7", "rejected", "already_exists", "Rejected one", EVOLUTION)
    _seed(conn, 3, "S7", "written", "new", "Write every reply in the user's language", EVOLUTION,
          write=".context/EVOLUTION.md")
    _seed(conn, 4, "S7", "written", "new", "Reply in the user's language", EVOLUTION,
          write=".context/EVOLUTION.md")
    _seed(conn, 5, "S7", "written", "adds", "Keep the language after a continuation prompt", EVOLUTION,
          write=".context/EVOLUTION.md")
    _seed(conn, 6, "S7", "written", "new", "Taken out by the person", EVOLUTION,
          write=".context/EVOLUTION.md")
    _withdrawal(conn, "c6.unit", "### C226 | 2026-11-28\n- **Correction**: **Taken out** body\n<!-- cand:c6.unit -->")
    _seed(conn, 8, "S4", "reinforced", "reinforced", "Reinforced one", IMPROVEMENT)
    # a reference written as a document of its own (writer._target_path)
    _seed(conn, 9, "S6", "written", "new", "A reference note",
          {"store": "KNOWLEDGE", "relative_path": "Knowledge/Library", "section": ""},
          write="Knowledge/Library/a-reference-note-c9.md")
    _seed(conn, 10, "S4", "written", "new", "Project lesson", IMPROVEMENT,
          write=IMPROVEMENT["relative_path"])
    # a Knowledge file outside Links/ is written as the block alone (writer._compose_intended)
    _seed(conn, 12, "S6", "written", "new", "A knowledge note",
          {"store": "KNOWLEDGE", "relative_path": "Knowledge/Notes/a-note.md", "section": ""},
          write="Knowledge/Notes/a-note.md")
    # written, then consolidated out of its file by hand: no entry is left to withdraw
    _seed(conn, 11, "S7", "written", "new", "Merged away", EVOLUTION, write=".context/EVOLUTION.md")
    conn.commit()
    conn.close()

    def ro() -> sqlite3.Connection:
        value = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        value.execute("PRAGMA query_only=ON")
        return value

    monkeypatch.setattr(queries, "connect_ro", ro)
    monkeypatch.setattr(queries, "ingestion_db_path", lambda: path)
    monkeypatch.setattr(flow_view, "get_swarmws", lambda: workspace)
    monkeypatch.setattr(project_registry, "get_projects_dir", lambda: workspace / "Projects")
    workspace.joinpath(".db").write_text(str(path))
    return workspace


def _db(ws: Path) -> Path:
    return Path(ws.joinpath(".db").read_text())


def _rows(**filters) -> dict[str, dict]:
    page = flow_view.list_units({"window": "7d", "page_size": 50, **filters})
    return {item["unit_id"]: item for item in page["items"]}


def test_written_evolution_unit_can_be_withdrawn_and_a_rejected_one_cannot(ws: Path):
    rows = _rows()
    written, rejected = rows["c1.unit"], rows["c2.unit"]
    # an after-session review unit three days old: not only a recent "you said it" one
    assert written["can_redact"] is True
    assert written["redaction_anchor"] == ".context/EVOLUTION.md#Corrections Captured#cand:c1.unit"
    assert rejected["can_redact"] is False and rejected["redaction_anchor"] is None
    assert rows["c8.unit"]["can_redact"] is False                      # reinforced: nothing written
    assert rows["c5.unit"]["can_redact"] is True                       # folded into a class: its own line
    assert rows["c11.unit"]["can_redact"] is False                     # no longer in its file
    assert rows["c11.unit"]["redaction_anchor"] is None
    assert rows["c10.unit"]["redaction_anchor"] == f"{IMPROVEMENT['relative_path']}#What Worked#cand:c10.unit"

    detail = queries.item_detail("c1", ws)
    assert detail["units"][0]["can_redact"] is True
    assert detail["units"][0]["redaction_anchor"] == written["redaction_anchor"]
    refused = queries.item_detail("c2", ws)["units"][0]
    assert refused["can_redact"] is False and "redaction_anchor" not in refused

    app = FastAPI()
    app.include_router(ingestion.router)
    body = TestClient(app).get("/api/ingestion/units?window=7d&page_size=50").json()
    by_id = {item["unit_id"]: item for item in body["items"]}
    assert by_id["c1.unit"]["can_redact"] is True and by_id["c2.unit"]["redaction_anchor"] is None


def test_a_reference_written_as_its_own_document_offers_no_withdraw(ws: Path):
    """governed_edit.withdraw refuses a whole document, so no button is offered for it."""
    assert _rows()["c9.unit"]["can_redact"] is False
    assert queries.item_detail("c9", ws)["units"][0]["can_redact"] is False
    # a Knowledge file outside Links/ holds the unit's block alone: a whole document too
    assert _rows()["c12.unit"]["can_redact"] is False
    assert queries.item_detail("c12", ws)["units"][0]["can_redact"] is False


def test_a_withdrawn_entry_is_marked_and_offers_no_withdraw(ws: Path):
    gone = _rows()["c6.unit"]
    assert gone["withdrawn_as"] == "withdrawn"
    assert gone["can_redact"] is False and gone["redaction_anchor"] is None
    assert gone["entry_id"] == "C226"                     # read from the withdrawal's original
    detail = queries.item_detail("c6", ws)["units"][0]
    assert detail["withdrawn_as"] == "withdrawn" and detail["can_redact"] is False


def test_entry_id_from_heading_and_holds_line(ws: Path):
    ids = entry_ids.evolution_ids(EVOLUTION_MD)
    assert ids["c3.unit"] == {"entry_id": "C225", "holds": []}
    assert ids["c4.unit"] == {"entry_id": "C081", "holds": ["C079", "C081", "C115"]}
    assert ids["c5.unit"] == {"entry_id": "C120", "holds": []}        # folded into C081
    assert ids["c7.unit"]["entry_id"] == "K012"
    rows = _rows()
    assert (rows["c3.unit"]["entry_id"], rows["c3.unit"]["holds"]) == ("C225", [])
    assert (rows["c4.unit"]["entry_id"], rows["c4.unit"]["holds"]) == ("C081", ["C079", "C081", "C115"])
    assert rows["c10.unit"]["entry_id"] is None                       # a Brain entry has no number
    assert rows["c1.unit"]["entry_id"] == "C200"
    assert rows["c11.unit"]["entry_id"] is None                       # its marker is not in the file
    # no file: no numbers, and the list still answers
    (ws / ".context" / "EVOLUTION.md").unlink()
    assert entry_ids.read_evolution_ids(ws) == {}
    assert _rows()["c3.unit"]["entry_id"] is None


def test_search_matches_an_evolution_id(ws: Path):
    def found(keyword: str) -> set[str]:
        return set(_rows(keyword=keyword))
    assert found("C225") == {"c3.unit"}
    assert found("c225") == {"c3.unit"}
    assert found("C079") == {"c4.unit"}                   # the class entry that holds it
    assert found("C120") == {"c5.unit"}
    assert found("C999") == set()
    assert found("continuation") == {"c5.unit"}           # text still matches


def test_per_source_series_sums_to_the_learned_series(ws: Path):
    conn = sqlite3.connect(_db(ws))
    for n, source in enumerate(("S0", "S1", "S2", "S3", "S5", "S6", "S6"), start=20):
        _seed(conn, n, source, "written", "new", f"From {source} {n}", IMPROVEMENT,
              age=timedelta(hours=n - 20), source_ref=f"ref-{source}")
    conn.commit()
    conn.close()
    for window in ("24h", "7d", "30d"):
        view = flow_view.landed_overview(window)
        for point in view["series"]:
            assert sum(point["learned_by_source"].values()) == point["learned"], (window, point)
        assert sum(view["learned_sources"].values()) == view["totals"]["new"] + view["totals"]["adds"]
    week = flow_view.landed_overview("7d")
    assert week["learned_sources"]["other"] == 3                       # S0, S2, S5
    assert week["learned_sources"]["S6"] == 4                          # c9, c12 and two more
    assert week["learned_refs"]["S6"] == 2                             # session-1 and ref-S6
    # S0, S2 and S5 each came from its own ref here; one ref shared by two of them counts once
    assert week["learned_refs"]["other"] == 3
    conn = sqlite3.connect(_db(ws))
    _seed(conn, 30, "S2", "written", "new", "Shares a ref", IMPROVEMENT, source_ref="ref-S0")
    conn.commit()
    conn.close()
    assert flow_view.landed_overview("7d")["learned_refs"]["other"] == 3
    assert set(week["learned_sources"]) == {"S1", "S3", "S4", "S6", "S7", "other"}


def test_scoped_list_reaches_past_30_days_and_unscoped_all_is_refused(ws: Path):
    conn = sqlite3.connect(_db(ws))
    _seed(conn, 40, "S7", "written", "new", "Forty-five days old", EVOLUTION, age=timedelta(days=45),
          write=".context/EVOLUTION.md")
    conn.commit()
    conn.close()
    scoped = flow_view.list_units({"window": "all", "path": ".context/EVOLUTION.md", "page_size": 50})
    assert "c40.unit" in {item["unit_id"] for item in scoped["items"]}
    assert "c40.unit" not in _rows(window="30d", path=".context/EVOLUTION.md")
    assert "c10.unit" not in {item["unit_id"] for item in scoped["items"]}    # only that file
    with pytest.raises(ValueError):
        flow_view.list_units({"window": "all"})

    app = FastAPI()
    app.include_router(ingestion.router)
    client = TestClient(app)
    assert client.get("/api/ingestion/units?window=all").status_code == 422
    brain = client.get("/api/ingestion/units?window=all&path_prefix=Projects/SwarmAI/")
    assert brain.status_code == 200
    assert {item["unit_id"] for item in brain.json()["items"]} == {"c8.unit", "c10.unit"}
    assert client.get("/api/ingestion/landed?window=all").status_code == 422   # /landed keeps its windows


def test_brains_lists_the_workspace_projects(ws: Path):
    view = flow_view.landed_overview("7d")
    assert view["brains"] == ["AIDLC", "SwarmAI"]
    app = FastAPI()
    app.include_router(ingestion.router)
    assert TestClient(app).get("/api/ingestion/landed?window=7d").json()["brains"] == ["AIDLC", "SwarmAI"]


def test_a_listed_anchor_withdraws_the_entry_through_the_route(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """The anchor the list gives, sent by the person's click, takes the entry out of a
    project Brain file, Evolution, a General Brain document and a Knowledge links file
    (the last two also re-sync the Knowledge index); the list then shows it withdrawn,
    with its number."""
    from core.ingestion.store import connect_rw
    from routers import ingestion_redact
    workspace = tmp_path / "SwarmWS"
    monkeypatch.setenv("SWARM_WORKSPACE", str(workspace))
    brain = workspace / "Projects/P/2-understanding"
    brain.mkdir(parents=True)
    (workspace / "Projects/P/.project.json").write_text('{"name":"P"}', encoding="utf-8")
    doc = "Projects/P/2-understanding/IMPROVEMENT.md"
    (workspace / doc).write_text(
        "# IMPROVEMENT\n\n## What Worked\n\n- [pitfall] **Keep it** The body of one. <!-- cand:cand-k.unit -->\n"
        "  <!-- source:S7 -->\n\n- [pitfall] **Wrong one** The body of two. <!-- cand:cand-w.unit -->\n"
        "  <!-- source:S7 -->\n", encoding="utf-8")
    (workspace / ".context").mkdir()
    (workspace / ".context/EVOLUTION.md").write_text(
        "# Evolution\n\n## Corrections Captured\n\n### C224 | 2026-11-26\n- **Correction**: **Kept** body\n"
        "<!-- cand:cand-c.unit -->\n\n### C225 | 2026-11-27\n- **Correction**: **Wrong** body\n"
        "<!-- cand:cand-e.unit -->\n", encoding="utf-8")
    general = "Knowledge/Library/taskei.md"
    links = "Knowledge/Library/Links/example.md"
    (workspace / "Knowledge/Library/Links").mkdir(parents=True)
    (workspace / general).write_text(
        "# Taskei\n\n## Pitfalls\n\n- [pitfall] **Stays** The body of one. <!-- cand:cand-s.unit -->\n"
        "  <!-- source:S7 -->\n\n- [pitfall] **Goes** The body of two. <!-- cand:cand-g.unit -->\n"
        "  <!-- source:S7 -->\n", encoding="utf-8")
    (workspace / links).write_text(
        "# Links from example\n\n- [link] **Kept link** <https://example.com/a>\n"
        "  <!-- cand:cand-a.unit | source:S6 | summary:\"a\" | taint:external -->\n\n"
        "- [link] **Wrong link** <https://example.com/b>\n"
        "  <!-- cand:cand-l.unit | source:S6 | summary:\"b\" | taint:external -->\n", encoding="utf-8")
    conn = connect_rw()
    conn.execute("INSERT OR REPLACE INTO ingestion_owner(id,epoch,pid,started_at) VALUES(1,1,1,'t')")
    places = {"cand-w.unit": {"store": "DDD", "project": "P", "relative_path": doc, "section": "What Worked"},
              "cand-e.unit": EVOLUTION,
              "cand-g.unit": {"store": "COMMON_DDD", "project": "Taskei", "relative_path": general, "section": "Pitfalls"},
              "cand-l.unit": {"store": "KNOWLEDGE", "relative_path": links, "section": ""}}
    for unit, destination in places.items():
        cid = unit.removesuffix(".unit")
        conn.execute("INSERT INTO ingestion_inbox(id,idem_key,source,source_ref,lane,payload,payload_schema,"
                     "content_hash,envelope,project_snapshot,created_at,source_v2) VALUES(?,?,'S7','sess-1','session',"
                     "?,'v2','h','{}','{}',?,'S7')", (cid, cid, json.dumps({"title": unit}), iso()))
        conn.execute("INSERT INTO ingestion_units(unit_id,candidate_id,claim_group,destination,state,owner_epoch,updated_at)"
                     " VALUES(?,?,?,?,'written',1,?)", (unit, cid, json.dumps({"title": unit}), json.dumps(destination), iso()))
        conn.execute("INSERT INTO ingestion_writes(op_id,op_kind,unit_id,target_path,step,created_at,updated_at)"
                     " VALUES(?, 'ingestion_unit', ?, ?, 'done', ?, ?)",
                     (f"ingestion:{unit}", unit, destination["relative_path"], iso(), iso()))
    conn.commit()
    conn.close()

    rows = {item["unit_id"]: item for item in flow_view.list_units({"window": "7d"})["items"]}
    assert rows["cand-w.unit"]["can_redact"] and rows["cand-e.unit"]["entry_id"] == "C225"
    from tests.caller_helpers import with_caller
    app = FastAPI()
    app.include_router(ingestion_redact.router)
    with_caller(app)                                    # the person's click
    client = TestClient(app)
    assert rows["cand-g.unit"]["can_redact"] and rows["cand-l.unit"]["can_redact"]
    for unit in places:
        response = client.post("/api/ingestion/redact", json={"anchor": rows[unit]["redaction_anchor"], "reason": "wrong"})
        assert response.status_code == 200, response.text
    assert "cand-w.unit" not in (workspace / doc).read_text(encoding="utf-8")
    assert "cand-k.unit" in (workspace / doc).read_text(encoding="utf-8")
    evolution = (workspace / ".context/EVOLUTION.md").read_text(encoding="utf-8")
    assert "cand-e.unit" not in evolution and "cand-c.unit" in evolution
    assert "cand-g.unit" not in (workspace / general).read_text(encoding="utf-8")
    assert "cand-s.unit" in (workspace / general).read_text(encoding="utf-8")
    assert "cand-l.unit" not in (workspace / links).read_text(encoding="utf-8")
    assert "cand-a.unit" in (workspace / links).read_text(encoding="utf-8")
    after = {item["unit_id"]: item for item in flow_view.list_units({"window": "7d"})["items"]}
    for unit in places:
        assert after[unit]["withdrawn_as"] == "withdrawn" and after[unit]["can_redact"] is False
    assert after["cand-e.unit"]["entry_id"] == "C225"                 # read from the withdrawal record
