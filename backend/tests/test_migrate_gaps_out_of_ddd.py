"""The one-time retirement of CDF gaps (scripts/migrate_gaps_out_of_ddd.py; design
docs/design/2026-11-30-cdf-gaps-out-of-ddd.md §3).

Every entry with a ``gap kind:`` and CDF's ``cand`` marker, in a project's IMPROVEMENT
"What to Watch For" or a General Brain document's "Open Gaps", leaves its main file with
status ``closed`` and its text in an archive document; nothing else is touched. The dry
run, the default, changes nothing. ``--apply`` needs a verified backup and the person's
own words of this turn; a second run changes nothing. All on a fixture workspace.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tests.test_cdf_v2_e2e import SESSION, _record_person_message, cdf_env  # noqa: F401

SAID = "授权 1229 个 gap 全部撤出归档"


def _gap(title: str, cand: str, kind: str) -> str:
    return (f"- [guideline] **{title}** {title} stays open until someone fixes it. **How:** fix "
            f"{title}. **Applies when:** gap kind: {kind} <!-- cand:{cand}.unit -->\n"
            "  <!-- source:S6 | taint:external -->\n")


@pytest.fixture
def ws(cdf_env):
    imp = cdf_env["ddd"] / "IMPROVEMENT.md"
    imp.write_text(
        "# Improvement\n\n## What Worked\n\n"
        "- [guideline] **Keep the worktree** A worked practice. <!-- cand:cand-w0.unit -->\n\n"
        "## What Failed\n\n## What to Watch For\n\n"
        + _gap("Risk one", "cand-r1", "risk") + _gap("Debt one", "cand-d1", "debt")
        + _gap("Deferred one", "cand-f1", "deferred_finding")
        + "- [guideline] **Written by hand** A person's watch item.\n"
        + "- [guideline] **Hand-written gap** Looks like one, no CDF marker. gap kind: risk\n"
        + "- [guideline] **A watch guideline** CDF wrote it, no gap. <!-- cand:cand-g0.unit -->\n"
        + "\n## Known Issues\n", encoding="utf-8")
    lib = cdf_env["workspace"] / "Knowledge" / "Library" / "general-knowledge.md"
    lib.write_text("# General Knowledge\n\n## Pitfalls\n\n## Open Gaps\n\n"
                   + _gap("General process", "cand-p1", "process_issue"), encoding="utf-8")
    return cdf_env


def _state(env) -> dict[str, str]:
    files = [*env["workspace"].rglob("*.md"), env["data"] / "ingestion.db"]
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in files if p.is_file()}


def _run(env, tmp_path, *args: str) -> dict:
    from scripts import migrate_gaps_out_of_ddd as m
    out = tmp_path / "out"
    return m.main(["--workspace", str(env["workspace"]), "--out", str(out),
                   "--backup-root", str(tmp_path / "backups"), "--record", str(tmp_path / "record.jsonl"),
                   *args], session_id=SESSION)


def test_the_dry_run_changes_nothing_and_reports_every_gap(ws, tmp_path) -> None:
    before = _state(ws)
    report = _run(ws, tmp_path)
    assert _state(ws) == before
    assert report["dry_run"] is True and report["total"] == 4
    assert report["by_class"] == {"A-risk": 1, "A-debt": 1, "A-deferred": 1, "A-process": 1}
    assert report["by_project"] == {"P": 3, "General Brain": 1}
    assert sorted(report["ids"]) == ["cand-d1", "cand-f1", "cand-p1", "cand-r1"]
    written = json.loads((tmp_path / "out" / "migrate-gaps-dry-run.json").read_text(encoding="utf-8"))
    assert written["total"] == 4 and (tmp_path / "out" / "migrate-gaps-dry-run.md").is_file()
    assert "closed_before" in report


def test_apply_refuses_without_verified_backup(ws, tmp_path, monkeypatch) -> None:
    from scripts import migrate_gaps_out_of_ddd as m
    _record_person_message(ws, "m-ok", SAID)
    before = _state(ws)

    def broken(*_a, **_k):
        raise m.BackupFailed("the copy does not open")

    monkeypatch.setattr(m, "_verify_db_copy", broken)
    with pytest.raises(m.BackupFailed):
        _run(ws, tmp_path, "--apply", "--said", SAID)
    assert _state(ws) == before
    assert not (ws["workspace"] / "Knowledge" / "Archives").exists()


def test_apply_refuses_words_that_are_not_the_persons(ws, tmp_path) -> None:
    from scripts import migrate_gaps_out_of_ddd as m
    _record_person_message(ws, "m-other", "先看一下 dry run 的数字。")
    before = _state(ws)
    with pytest.raises(m.WithdrawError):
        _run(ws, tmp_path, "--apply", "--said", SAID)
    with pytest.raises(m.WithdrawError):
        _run(ws, tmp_path, "--apply", "--said", "dry run")          # part of a sentence
    assert _state(ws) == before


def test_apply_retires_every_gap_as_closed_once(ws, tmp_path) -> None:
    from core.ingestion import withdrawn
    from core.ingestion.api import connect_ro
    _record_person_message(ws, "m-ok", SAID)
    report = _run(ws, tmp_path, "--apply", "--said", SAID)
    assert report["withdrawn"] == 4 and report["left"] == 0
    improvement = (ws["ddd"] / "IMPROVEMENT.md").read_text(encoding="utf-8")
    assert "gap kind:" not in improvement.replace("no CDF marker. gap kind: risk", "")
    for kept in ("Keep the worktree", "Written by hand", "Hand-written gap", "A watch guideline"):
        assert kept in improvement
    library = (ws["workspace"] / "Knowledge/Library/general-knowledge.md").read_text(encoding="utf-8")
    assert "gap kind:" not in library
    archives = sorted((ws["workspace"] / "Knowledge" / "Archives").glob("*-retired-gaps.md"))
    assert [p.name.split("-", 3)[3] for p in archives] == ["general-brain-retired-gaps.md", "p-retired-gaps.md"]
    text = "".join(p.read_text(encoding="utf-8") for p in archives)
    for cand in ("cand-r1", "cand-d1", "cand-f1", "cand-p1"):
        assert f"cand:{cand}.unit" in text
    assert text.count("[retired gap ") == 4
    conn = connect_ro()
    try:
        recs = withdrawn.records(conn)
        rows = [json.loads(r[0])[0] for r in conn.execute(
            "SELECT relations FROM ingestion_writes WHERE op_kind='user_redact' AND step='done'")]
    finally:
        conn.close()
    assert sorted(r.status for r in recs) == ["closed"] * 4
    assert {(row["actor"], row["carried_by"], row["said"]) for row in rows} == {("user", "agent", SAID)}
    assert all(row["reason"].startswith("plan A: gaps leave the DDD (A-") for row in rows)
    backups = list((tmp_path / "backups").rglob("*"))
    assert any(p.name.endswith(".tar.gz") for p in backups) and any(p.name.endswith(".db") for p in backups)
    lines = [json.loads(line) for line in (tmp_path / "record.jsonl").read_text(encoding="utf-8").splitlines()]
    assert sorted(line["cand"] for line in lines) == ["cand-d1", "cand-f1", "cand-p1", "cand-r1"]
    # a second run changes nothing
    after = _state(ws)
    again = _run(ws, tmp_path, "--apply", "--said", SAID)
    assert again["withdrawn"] == 0 and again["total"] == 0
    assert {k: v for k, v in _state(ws).items() if "ingestion.db" not in k} == \
        {k: v for k, v in after.items() if "ingestion.db" not in k}
    # the same weak point, said again later as a pitfall, is written: closed is history
    from core.ingestion.pipeline_v2 import run_unit_v2
    from tests.test_cdf_todo_contract import _row
    unit = {"kind": "cognition", "type": "pitfall", "scope": "project:P", "topic": "lesson",
            "title": "Risk one", "what": "Risk one stays open until someone fixes it.",
            "applicability": "When Risk one is touched.", "evidence": ["run_event:e1"]}
    decision = run_unit_v2(_row(unit), ws["workspace"])
    assert (decision.decision, decision.reason) == ("write", "new")


def test_one_class_can_be_retired_on_its_own(ws, tmp_path) -> None:
    _record_person_message(ws, "m-ok", SAID)
    report = _run(ws, tmp_path, "--apply", "--said", SAID, "--classes", "A-risk")
    assert report["withdrawn"] == 1 and report["left"] == 3
    improvement = (ws["ddd"] / "IMPROVEMENT.md").read_text(encoding="utf-8")
    assert "Risk one" not in improvement and "Debt one" in improvement
