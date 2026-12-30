"""Pictures a Hive took while it checked a code change are evidence of that change, not
finished work (core/hive_files.acceptance_pictures; design
docs/design/2026-10-26-artifacts-one-rule.md §2c).

Questions: (1) does a session that answers for a code run list its report under Artifacts and
its pictures under Changes, with the task's title; (2) does a run without commits, or one that
returns a document, keep every file in Artifacts; (3) does the note beside the files answer
when the run's record is gone or cannot be read, and a file without one stay in Artifacts; (4) do the Outputs page and All Chats give the same
answer; (5) do rows recorded before the rule, and a restart, read the same; (6) does another
session never see them.

Methodology: a real sealed record on the Hive side, pulled by the real host code into a
throwaway workspace (the fixtures of test_hive_records / test_hive_files); the Canvas is read
through core/canvas_session and its route.
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
from types import SimpleNamespace

import pytest

from tests.test_hive_files import _host_ws, _rows_listing, _write
from tests.test_hive_records import DID, ROW, SID, host, hive_ws  # noqa: F401 — fixtures

OUT = f"Outputs/{DID}"
HERE = f"Projects/P/deliverables/hive/2026-10-30-{DID}/{OUT}"
PICTURES = ("after/canvas-regular.png", "before/canvas-regular.png")


@pytest.fixture
def run(tmp_path, monkeypatch, host, hive_ws):
    """``back(*names, commits=)``: the run returns those files (and a bundle), as a real pull
    brings them; ``artifacts`` / ``changes`` (session): that session's Canvas."""
    import database
    from core import attention_authority, canvas_session, hive_records as hr, session_changes, session_outputs
    from core import swarm_out
    from database.sqlite import _TRANSCRIPT_REV_DDL
    ws = _host_ws(tmp_path, monkeypatch)
    monkeypatch.setattr(attention_authority, "session_person", lambda s: (True, ""))
    monkeypatch.setattr(session_outputs, "store_dir", lambda: tmp_path / "canvas")
    monkeypatch.setattr(session_changes, "_unmerged", lambda _s: {"unmerged": [], "unmergedUnknown": []})
    monkeypatch.setattr(session_changes, "_landed", lambda _s: {
        "landed": [], "landedTruncated": False, "unverified": 0, "unknown": []})
    monkeypatch.setattr(session_changes, "_feature_checks", lambda _s, _d: [])
    db_path = tmp_path / "data.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute("CREATE TABLE messages (id TEXT PRIMARY KEY, session_id TEXT, role TEXT, content TEXT, "
                     "sent INTEGER NOT NULL DEFAULT 1, metadata TEXT DEFAULT '{}', created_at TEXT)")
        conn.execute("CREATE TABLE compactions (id TEXT PRIMARY KEY, session_id TEXT, summary TEXT)")
        for stmt in _TRANSCRIPT_REV_DDL:
            conn.execute(stmt)

    async def _blocks(_sid, _needles):
        return []

    async def _get(sid):
        return {"id": sid}
    monkeypatch.setattr(database, "db", SimpleNamespace(
        db_path=db_path, messages=SimpleNamespace(list_session_blocks=_blocks), sessions=SimpleNamespace(get=_get)))
    row = {**ROW, "sent_at": "2026-10-30T03:00:00Z", "dispatched_from": "chat-1", "title": "Canvas: show what is not merged"}

    def log(**over):
        swarm_out._log_path().parent.mkdir(parents=True, exist_ok=True)
        swarm_out._log_path().write_text(json.dumps({**row, **over}) + "\n", encoding="utf-8")
    log()

    def back(*names, commits=True, i="a"):
        if commits:
            tmp = hr.tmp_path(hive_ws, SID, "0" * 16)
            tmp.write_bytes(b"bundle bytes")
            hr.append(hive_ws, SID, "bundle", src=tmp, key="0" * 16)
        paths = [_write(hive_ws / OUT / n, f"bytes of {n}") for n in names]
        hr.seal_turn(hive_ws, SID, _rows_listing(*paths, i=i))
        got = asyncio.run(hr.pull(row, {"id": "h"}))
        assert got["error"] is None

    def read(sid, part):
        return asyncio.run(canvas_session.build(sid, part))[part]
    return SimpleNamespace(
        ws=ws, row=row, log=log, back=back,
        artifacts=lambda s="chat-1": sorted(r["path"].removeprefix(f"{HERE}/") for r in read(s, "artifacts")),
        changes=lambda s="chat-1": read(s, "changes"))


def _shown(changes):
    return [(g["title"], sorted(p["path"] for p in g["pictures"])) for g in changes["acceptance"]]


def test_a_code_runs_pictures_are_under_changes_and_its_report_under_artifacts(run):
    run.back(*PICTURES, "report.html")
    assert run.artifacts() == ["report.html"]
    changes = run.changes()
    assert _shown(changes) == [("Canvas: show what is not merged", sorted(PICTURES))]
    (group,) = changes["acceptance"]
    assert group["merged"] is False and group["at"]
    assert {p["absolutePath"] for p in group["pictures"]} == {str(run.ws / HERE / n) for n in PICTURES}
    # nothing else in Changes: the count of changed files has nothing of them
    assert changes["turns"] == changes["unmerged"] == changes["landed"] == []


def test_the_route_gives_both_parts(run):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routers import canvas_changes
    run.back(*PICTURES, "report.html")
    app = FastAPI()
    app.include_router(canvas_changes.router)
    body = TestClient(app).get("/api/canvas/session/chat-1").json()
    assert [r["path"] for r in body["artifacts"]] == [f"{HERE}/report.html"]
    assert _shown(body["changes"]) == [("Canvas: show what is not merged", sorted(PICTURES))]


def test_a_run_without_commits_keeps_all_in_artifacts(run):
    run.back(*PICTURES, "report.html", commits=False)
    assert run.artifacts() == sorted([*PICTURES, "report.html"])
    assert run.changes()["acceptance"] == []


def test_a_run_that_returns_a_document_keeps_its_pictures_though_it_committed_where_it_worked(run):
    run.log(project_agent={**ROW["project_agent"], "returns": "document"})
    run.back(*PICTURES)
    assert run.artifacts() == sorted(PICTURES)
    assert run.changes()["acceptance"] == []


def test_a_document_a_page_or_a_film_of_a_code_run_is_no_picture(run):
    kept = ["deck.pptx", "film.mp4", "notes.pdf", "page.html"]
    run.back(*kept, "shot.webp")
    assert run.artifacts() == kept
    assert _shown(run.changes()) == [(run.row["title"], ["shot.webp"])]


@pytest.mark.parametrize("damage", ["gone", "unreadable"])
@pytest.mark.parametrize("noted", [True, False])
def test_without_a_readable_record_the_note_beside_the_files_speaks_for_them(run, damage, noted):
    """A run's record is removed after 30 days, its files stay (core/hive_evidence)."""
    import shutil
    from core import hive_evidence, hive_records as hr
    run.back(*PICTURES)
    assert run.artifacts() == []
    if damage == "gone":
        shutil.rmtree(hr.local_dir(DID))
    else:
        (hr.local_dir(DID) / hr.MANIFEST).write_bytes(b"\xff\xfe\x00")
    if not noted:
        (run.ws / HERE.removesuffix(f"/{OUT}") / hive_evidence.NOTE).unlink()
    assert run.artifacts() == ([] if noted else sorted(PICTURES))
    assert _shown(run.changes()) == ([(run.row["title"], sorted(PICTURES))] if noted else [])


def test_commits_of_an_earlier_round_count(run):
    """A correction on Elastic Workers moves the earlier round's record aside, bundle and all."""
    from core import hive_records as hr
    run.back(*PICTURES)
    d = hr.local_dir(DID)
    aside = d / hr.ROUNDS_DIR / "1"
    aside.mkdir(parents=True)
    (d / hr.MANIFEST).rename(aside / hr.MANIFEST)
    (d / hr.ROUND_MARK).write_text('{"round": 2}')
    assert run.artifacts() == []
    assert len(run.changes()["acceptance"][0]["pictures"]) == 2


def test_a_row_recorded_before_the_rule_reads_the_same(run, tmp_path):
    from core import session_outputs
    run.back(*PICTURES, "report.html")
    record = tmp_path / "canvas" / "chat-1.json"
    before = record.read_text()
    assert set(json.loads(before)["rows"]) == {str(run.ws / HERE / n) for n in (*PICTURES, "report.html")}
    run.artifacts(), run.changes()
    assert set(json.loads(record.read_text())["rows"]) == set(json.loads(before)["rows"])   # nothing moved
    assert len(session_outputs.read("chat-1")["rows"]) == 3


def test_another_session_never_sees_them(run):
    run.back(*PICTURES)
    assert run.artifacts("chat-2") == [] and run.changes("chat-2")["acceptance"] == []


def test_a_picture_no_longer_there_is_not_listed(run):
    run.back(*PICTURES)
    (run.ws / HERE / PICTURES[0]).unlink()
    assert _shown(run.changes()) == [(run.row["title"], [PICTURES[1]])]
    (run.ws / HERE / PICTURES[1]).unlink()
    assert run.changes()["acceptance"] == []


def test_a_landed_run_says_merged_and_one_taken_back_does_not(run):
    from core import swarm_out_settle
    run.back(*PICTURES)

    def settle(**rec):
        p = swarm_out_settle._path(DID)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rec))
        return run.changes()["acceptance"][0]["merged"]
    assert settle(code_landed_at="2026-10-30T05:00:00Z") is True
    assert settle(manual_landed_at="2026-10-30T05:00:00Z") is True
    assert settle(code_landed_at="2026-10-30T05:00:00Z",
                  settled={"outcome": "reverted"}) is False
    # reverted, and not settled yet
    assert settle(code_landed_at="2026-10-30T05:00:00Z", ask_person={"state": "reverted"}) is False
    # one repository landed, the other's commits rejected
    from core import hive_return
    hive_return._save(DID, "0" * 16, {"status": "rejected"})
    assert settle(code_landed_at="2026-10-30T05:00:00Z") is False


@pytest.mark.parametrize("log", [None, b"\xff\xfe\x00"])
def test_a_run_the_log_cannot_name_keeps_its_pictures_in_artifacts(run, log):
    """What the run was sent for is not known then: a picture may be what was asked for."""
    from core import hive_evidence, swarm_out
    run.back(*PICTURES)
    (run.ws / HERE.removesuffix(f"/{OUT}") / hive_evidence.NOTE).unlink()        # a run from before the note
    swarm_out._log_path().unlink()
    if log:
        swarm_out._log_path().write_bytes(log)
    assert run.artifacts() == sorted(PICTURES)
    assert run.changes()["acceptance"] == []


def test_a_picture_from_before_stands_next_to_the_one_from_after(run):
    run.back("after/a.png", "after/b.png", "before/a.png", "before/b.png")
    assert [p["path"] for p in run.changes()["acceptance"][0]["pictures"]] == [
        "after/a.png", "before/a.png", "after/b.png", "before/b.png"]


def test_many_pictures_do_not_push_a_report_out_of_artifacts(run, monkeypatch):
    from core import canvas_session, session_outputs
    monkeypatch.setattr(canvas_session, "MAX_FILES", 2)
    run.back("report.html", "a.png", "b.png", "c.png")
    session_outputs.record("chat-1", [{"path": n, "absolutePath": str(run.ws / HERE / n), "kind": "content"}
                                      for n in ("a.png", "b.png", "c.png")])      # newer than the report
    assert run.artifacts() == ["report.html"]


def test_outputs_and_all_chats_give_the_same_answer(run, tmp_path):
    from core.product_registry import ProductRegistry
    from core.session_summaries import _outputs
    run.back(*PICTURES, "report.html")
    reg = ProductRegistry(run.ws)
    paths = [str(run.ws / HERE / n) for n in (*PICTURES, "report.html")]
    reg.register_batch(paths)                                       # as the watcher does
    stored = {p["path"]: p["last_touched"] for p in reg._read()["products"]}
    assert len(stored) == 3
    assert [p.path for p in reg.list_products()] == [f"{HERE}/report.html"]
    assert {k: v["product"] for k, v in reg.lookup(paths).items()} == {
        paths[0]: False, paths[1]: False, paths[2]: True}
    assert [rel for rel, _full in _outputs(["chat-1"], str(run.ws))["chat-1"]] == [f"{HERE}/report.html"]


def test_a_picture_the_person_starred_is_theirs_to_find_everywhere(run):
    """A favorite is permanent (ProductRegistry): one answer again, on the other side."""
    from core.product_registry import ProductRegistry
    run.back(*PICTURES)
    reg = ProductRegistry(run.ws)
    reg.register_batch([str(run.ws / HERE / n) for n in PICTURES])
    assert reg.set_starred(f"{HERE}/{PICTURES[0]}", True)
    assert [p.path for p in reg.list_products()] == [f"{HERE}/{PICTURES[0]}"]
    assert run.artifacts() == [PICTURES[0]]
    assert _shown(run.changes()) == [(run.row["title"], [PICTURES[1]])]


def test_the_scan_of_old_files_leaves_a_hidden_row_as_it_is(run):
    from core.product_registry import ProductRegistry
    run.back(*PICTURES)
    reg = ProductRegistry(run.ws)
    reg.register_batch([str(run.ws / HERE / PICTURES[0])], {str(run.ws / HERE / PICTURES[0]): "2026-10-30T04:00:00+00:00"})
    reg.scan_product_dirs()
    kept = {p["path"]: p["last_touched"] for p in reg._read()["products"]}
    assert kept[f"{HERE}/{PICTURES[0]}"] == "2026-10-30T04:00:00+00:00"
