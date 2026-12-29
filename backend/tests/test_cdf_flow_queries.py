"""CDF Flow query and route tests against a seeded temporary ingestion.db.

The tests build the store's current schema, patch only the read-only connection factory,
and assert bounds, redaction, complete audit detail, and no database mutation.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sqlite3

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from core.ingestion import queries
from routers import ingestion

_REDACTABLE = "AKIA" + "ABCDEFGHIJKLMNOP"
_REDACTABLE_REASON = "pass" + "word='very-secret-value'"


def iso(delta: timedelta = timedelta()) -> str:
    return (datetime.now(timezone.utc) + delta).isoformat().replace("+00:00", "Z")


@pytest.fixture
def seeded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db = tmp_path / "ingestion.db"
    from core.ingestion.store import _create
    conn = _create(db, 5000)                     # the current schema, as the store makes it
    payload = {"text": "keep this", "secret": _REDACTABLE}
    conn.execute("""INSERT INTO ingestion_inbox
        (id,idem_key,source,source_ref,lane,payload,payload_schema,content_hash,envelope,
         project_snapshot,project_candidates,state,versions,created_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        ("c1", "idem", "remember", "session-1", "immediate", json.dumps(payload), "remember.v1",
         "hash", json.dumps({"source_event_ids": ["e1"], "tainted": False}), "{}", "[]", "done", "{}", iso()))
    decision = {"card0": {"passed": True}, "card1": {"shape": "UserCross"},
                "rules": [{"rule": "C2", "passed": True}], "card3": {"status": "OK_EMPTY"}}
    conn.execute("""INSERT INTO ingestion_units
        (unit_id,candidate_id,claim_group,decision,destination,action,reason,state,updated_at)
        VALUES(?,?,?,?,?,?,?,?,?)""",
        ("c1.lesson", "c1", json.dumps({"text": "keep this"}), json.dumps(decision),
         json.dumps({"store": "MEMORY", "relative_path": ".context/MEMORY.md"}),
         "append", _REDACTABLE_REASON, "written", iso()))
    conn.execute("""INSERT INTO ingestion_writes
        (op_id,op_kind,unit_id,target_path,anchors_present,anchors_absent,relations,step,created_at,updated_at)
        VALUES(?,?,?,?,?,?,?,?,?,?)""",
        ("w1", "ingestion_unit", "c1.lesson", ".context/MEMORY.md", "[]", "[]", "[]", "done", iso(), iso()))
    conn.execute("""INSERT INTO ingestion_daily_stats
        (utc_day,source,lane,store,state,reason,rules_digest,candidates,units,bytes_written)
        VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (datetime.now(timezone.utc).date().isoformat(), "remember", "immediate", "MEMORY", "written", "-", "v1", 1, 1, 10))
    conn.execute("""INSERT INTO ingestion_llm_usage(utc_day,source,calls,input_tokens,output_tokens)
        VALUES(?,?,?,?,?)""", (datetime.now(timezone.utc).date().isoformat(), "S2", 3, 2400, 310))
    conn.commit()
    conn.close()

    def ro() -> sqlite3.Connection:
        value = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        value.execute("PRAGMA query_only=ON")
        return value

    monkeypatch.setattr(queries, "connect_ro", ro)
    monkeypatch.setattr(queries, "ingestion_db_path", lambda: db)
    monkeypatch.setattr(ingestion.queries, "connect_ro", ro)
    monkeypatch.setattr(ingestion.queries, "ingestion_db_path", lambda: db)
    return db


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_overview_stats_and_health_queries(seeded: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    workspace = tmp_path / "ws"
    (workspace / ".context").mkdir(parents=True)
    (workspace / ".context" / "MEMORY.md").write_text("memory")
    (workspace / ".context" / "EVOLUTION.md").write_text("evolution")
    monkeypatch.setattr(queries, "get_swarmws", lambda: workspace)
    overview = queries.flow_overview("24h")
    assert overview["total_units"] == 1
    assert overview["outcomes"]["written"] == 1
    assert sum(overview["outcomes"].values()) == 1
    assert queries.daily_stats(30)["rows"][0]["units"] == 1
    health = queries.health()
    assert health["memory_bytes"] == 6
    assert health["llm_by_source"] == [{
        "utc_day": datetime.now(timezone.utc).date().isoformat(),
        "source": "S2", "calls": 3, "input_tokens": 2400, "output_tokens": 310,
    }]
    assert "recurrence" not in health   # replaced by the correction ledger


def test_detail_is_capped_redacted_complete_and_path_confined(seeded: Path, tmp_path: Path):
    conn = sqlite3.connect(seeded)
    huge = "x" * (20 * 1024)
    conn.execute("UPDATE ingestion_inbox SET payload=? WHERE id='c1'", (json.dumps({"body": huge, "key": _REDACTABLE}),))
    conn.execute("UPDATE ingestion_units SET reason=? WHERE unit_id='c1.lesson'", (huge,))
    conn.execute("UPDATE ingestion_writes SET archive_path=? WHERE op_id='w1'", ("../../outside",))
    conn.commit(); conn.close()
    detail = queries.item_detail("c1", tmp_path)
    assert detail is not None
    assert _REDACTABLE not in json.dumps(detail)
    body_page = detail["candidate"]["payload"]["body"]
    reason_page = detail["units"][0]["reason"]
    assert body_page["total_bytes"] == len(huge.encode())
    assert reason_page["total_bytes"] == len(huge.encode())
    assert detail["has_more"] and detail["next_offset"] == 16 * 1024
    second = queries.item_detail("c1", tmp_path, detail["next_offset"])
    assert second is not None
    assert body_page["text"] + second["candidate"]["payload"]["body"]["text"] == huge
    assert reason_page["text"] + second["units"][0]["reason"]["text"] == huge
    assert detail["units"][0]["decision"]["card0"]["passed"] is True
    assert detail["writes"][0]["open_file"].startswith(str(tmp_path.resolve()))
    assert detail["writes"][0]["open_archive"] is None


@pytest.mark.parametrize("text", ["汉" * 20_000, "a" + "汉" * 20_000, "ab" + "😀" * 12_000, "é" * 30_000],
                         ids=["chinese", "chinese_shifted", "emoji", "accents"])
def test_a_long_text_of_wide_characters_comes_whole_page_by_page(seeded: Path, tmp_path: Path, text: str):
    """A page starts where the one before ended, also when the fixed offset falls inside a
    character: such a page once came back empty and the text after it was never shown."""
    conn = sqlite3.connect(seeded)
    conn.execute("UPDATE ingestion_units SET claim_group=? WHERE unit_id='c1.lesson'", (json.dumps({"text": text}),))
    conn.commit(); conn.close()
    parts, offset = [], 0
    while offset is not None:
        page = queries.item_detail("c1", tmp_path, offset)
        piece = page["units"][0]["claim_group"]["text"]
        assert piece["offset"] == len("".join(parts).encode())
        parts.append(piece["text"])
        assert page["has_more"] is (page["next_offset"] is not None)
        offset = page["next_offset"]
    assert all(parts)
    assert "".join(parts) == text


def test_every_query_preserves_database_bytes(seeded: Path, tmp_path: Path):
    before = digest(seeded)
    queries.flow_overview("7d")
    queries.item_detail("c1", tmp_path)
    queries.daily_stats(30)
    queries.health()
    assert digest(seeded) == before


def test_routes_have_response_models_and_run_successfully(seeded: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setattr(ingestion, "get_swarmws", lambda: tmp_path)
    app = FastAPI(); app.include_router(ingestion.router)
    client = TestClient(app)
    assert client.get("/api/ingestion/flow?window=24h").status_code == 200
    assert client.get("/api/ingestion/items/c1").json()["candidate"]["id"] == "c1"
    assert client.get("/api/ingestion/stats?range=30").status_code == 200
    assert client.get("/api/ingestion/health").status_code == 200
    assert client.get("/api/ingestion/items/missing").status_code == 404
    schema = app.openapi()["paths"]
    for path in ("/api/ingestion/flow", "/api/ingestion/items/{item_id}", "/api/ingestion/stats", "/api/ingestion/health"):
        assert schema[path]["get"]["responses"]["200"]["content"]["application/json"]["schema"]


def test_redaction_route_is_the_persons_only(monkeypatch: pytest.MonkeyPatch):
    from routers import ingestion_redact
    from tests.caller_helpers import NOT_PERSON, PERSON, with_caller
    calls = []
    monkeypatch.setattr(ingestion_redact, "redact", lambda anchor, reason, *, caller: calls.append(
        (anchor, reason, caller)) or "revision")
    app = FastAPI(); app.include_router(ingestion_redact.router)
    holder = with_caller(app)
    client = TestClient(app)
    payload = {"anchor": "Knowledge/x.md#S#cand:u", "reason": "Incorrect fact"}
    for caller in NOT_PERSON:
        holder["caller"] = caller
        assert client.post("/api/ingestion/redact", json=payload).status_code == 403, caller
    assert calls == []
    holder["caller"] = PERSON
    response = client.post("/api/ingestion/redact", json=payload)
    assert response.status_code == 200
    assert response.json() == {"revision": "revision"}
    assert calls == [(payload["anchor"], payload["reason"], PERSON)]
