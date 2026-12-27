"""Withdrawing many entries of one file at once, and a withdrawal carried out for the person
with status ``closed`` (design docs/design/2026-11-30-cdf-gaps-out-of-ddd.md §3.2, §3.4).

``withdraw_many`` rewrites the file once and journals each entry on its own, with the
same permission checks as ``withdraw``; a crash between its journal rows is finished by
recovery. ``closed`` is history a recurrence may repeat: a pitfall that restates a
closed withdrawal is written again.
"""
from __future__ import annotations

import json
import re

import pytest

from tests.test_cdf_v2_e2e import cdf_env  # noqa: F401 -- the fixture

REL = "Projects/P/2-understanding/IMPROVEMENT.md"
SAID = "授权 1229 个 gap 全部撤出归档"


def _entry(title: str, cand: str, kind: str = "risk") -> str:
    return (f"- [guideline] **{title}** {title} is a weak point that stays until fixed. "
            f"**How:** fix {title}. **Applies when:** gap kind: {kind} <!-- cand:{cand}.unit -->\n"
            "  <!-- source:S7 -->\n")


@pytest.fixture
def three(cdf_env):
    path = cdf_env["workspace"] / REL
    path.write_text(
        "# Improvement\n\n## What Worked\n\n## What Failed\n\n## What to Watch For\n\n"
        + _entry("Alpha", "cand-a1") + _entry("Beta", "cand-b2") + _entry("Gamma", "cand-c3")
        + "\n## Known Issues\n", encoding="utf-8")
    return path


def _anchor(cand: str) -> str:
    return f"{REL}#What to Watch For#cand:{cand}.unit"


def _records():
    from core.ingestion import withdrawn
    from core.ingestion.api import connect_rw
    conn = connect_rw()
    try:
        recs = withdrawn.records(conn)
        rows = [json.loads(r[0])[0] for r in conn.execute(
            "SELECT relations FROM ingestion_writes WHERE op_kind='user_redact' AND step='done'")]
    finally:
        conn.close()
    return recs, rows


def test_withdraw_many_rewrites_once(three, monkeypatch) -> None:
    from core.ingestion import governed_edit, materializer
    writes = []
    real = materializer._Materializer.write_bytes

    def counted(self, target, data, **kw):
        writes.append(str(target))
        return real(self, target, data, **kw)

    monkeypatch.setattr(materializer._Materializer, "write_bytes", counted)
    governed_edit.withdraw_many([_anchor("cand-a1"), _anchor("cand-c3")], "plan A: gaps leave the DDD (A-risk)",
                                actor="user", status="closed", carried_by="agent", said=SAID)
    assert len(writes) == 1
    text = three.read_text(encoding="utf-8")
    assert "Alpha" not in text and "Gamma" not in text and "Beta" in text
    assert text.count("<!-- source:S7 -->") == 1                 # each entry's metadata line left with it
    recs, rows = _records()
    assert sorted(r.status for r in recs) == ["closed", "closed"] and len({r.op_id for r in recs}) == 2
    assert sorted(r.text.split("**")[1] for r in recs) == ["Alpha", "Gamma"]
    assert all(row["carried_by"] == "agent" and row["said"] == SAID and row["actor"] == "user" for row in rows)


def test_a_withdrawal_carried_out_for_the_person_may_be_closed(three) -> None:
    from core.ingestion import governed_edit
    governed_edit.withdraw(_anchor("cand-b2"), "plan A", actor="user", status="closed",
                           carried_by="agent", said=SAID)
    recs, rows = _records()
    assert [r.status for r in recs] == ["closed"] and rows[0]["said"] == SAID
    for status in ("done", "overridden"):
        with pytest.raises(PermissionError):
            governed_edit.withdraw(_anchor("cand-a1"), "x", actor="user", status=status,
                                   carried_by="agent", said=SAID)
    with pytest.raises(PermissionError):
        governed_edit.withdraw(_anchor("cand-a1"), "x", actor="user", status="closed",
                               carried_by="agent", said=" ")


def test_withdraw_many_has_the_same_checks(three, cdf_env) -> None:
    from core.ingestion import governed_edit
    before = three.read_bytes()
    other = "Projects/P/2-understanding/TECH.md#Conventions#cand:cand-x.unit"
    with pytest.raises(ValueError, match="one file"):
        governed_edit.withdraw_many([_anchor("cand-a1"), other], "r", actor="user", status="closed")
    with pytest.raises(PermissionError):
        governed_edit.withdraw_many([_anchor("cand-a1")], "r", actor="cdf:x", status="withdrawn")
    with pytest.raises(PermissionError):
        governed_edit.withdraw_many([_anchor("cand-a1")], "r", actor="user", status="done",
                                    carried_by="agent", said=SAID)
    with pytest.raises(ValueError):
        governed_edit.withdraw_many([_anchor("cand-a1"), _anchor("cand-nope")], "r", actor="user",
                                    status="closed")
    assert three.read_bytes() == before and _records() == ([], [])


def test_a_crash_inside_withdraw_many_is_finished_by_recovery(three, monkeypatch) -> None:
    """R28: the process stops after the file is rewritten and before the other entries'
    journal rows are finished; recovery finishes every one of them."""
    from core.ingestion import governed_edit, writer
    from core.ingestion.api import connect_rw
    from core.ingestion.owner import acquire

    class Crash(BaseException):
        pass

    real = governed_edit.recover_redact_plan
    calls = []

    def once_then_crash(conn, plan):
        calls.append(plan["op_id"])
        if len(calls) == 2:
            raise Crash()
        return real(conn, plan)

    monkeypatch.setattr(governed_edit, "recover_redact_plan", once_then_crash)
    with pytest.raises(Crash):
        governed_edit.withdraw_many([_anchor("cand-a1"), _anchor("cand-b2"), _anchor("cand-c3")],
                                    "plan A", actor="user", status="closed", carried_by="agent", said=SAID)
    monkeypatch.setattr(governed_edit, "recover_redact_plan", real)
    assert len(_records()[0]) == 1
    owner = acquire()
    try:
        conn = connect_rw()
        owner.adopt(conn)
        writer.recover(conn)
        conn.close()
    finally:
        owner.release()
    recs, _rows = _records()
    assert sorted(r.text.split("**")[1] for r in recs) == ["Alpha", "Beta", "Gamma"]
    text = three.read_text(encoding="utf-8")
    assert not any(t in text for t in ("Alpha", "Beta", "Gamma"))


@pytest.mark.parametrize("marked", [True, False])
def test_a_batch_stopped_after_its_lead_is_finished_though_the_file_was_saved_since(three, monkeypatch,
                                                                                    marked) -> None:
    """R28: the lead is done and keeps no file bytes; the second row was about to say the
    file is written, and someone saved the file before recovery."""
    from core.ingestion import governed_edit, writer
    from core.ingestion.api import connect_rw
    from core.ingestion.owner import acquire
    from core.ingestion.units import parse_units
    if not marked:
        three.write_text(re.sub(r" <!-- cand:[^>]*-->", "", three.read_text(encoding="utf-8")), encoding="utf-8")
    anchors = [u.anchor for u in parse_units(three, root=three.parents[3]) if "Alpha" in u.text or "Beta" in u.text]
    assert len(anchors) == 2

    class Crash(BaseException):
        pass

    real, applied = governed_edit._advance, []

    def advance(conn, op_id, old, new, epoch):
        if new == "target_applied":
            applied.append(op_id)
            if len(applied) == 2:
                raise Crash()
        return real(conn, op_id, old, new, epoch)

    monkeypatch.setattr(governed_edit, "_advance", advance)
    with pytest.raises(Crash):
        governed_edit.withdraw_many(anchors, "plan A", actor="user", status="closed", carried_by="agent", said=SAID)
    monkeypatch.setattr(governed_edit, "_advance", real)
    three.write_text(three.read_text(encoding="utf-8") + "\n- [guideline] **Saved since** x\n", encoding="utf-8")
    owner = acquire()
    try:
        conn = connect_rw()
        owner.adopt(conn)
        writer.recover(conn)
        conn.close()
    finally:
        owner.release()
    assert sorted(r.text.split("**")[1] for r in _records()[0]) == ["Alpha", "Beta"]
    assert "Saved since" in three.read_text(encoding="utf-8")


def test_a_pitfall_restating_a_closed_withdrawal_is_written(three, cdf_env) -> None:
    """The weak point comes back later as a pitfall with the same words: it is a
    recurrence, written as new, not 'already_exists' and not refused."""
    from core.ingestion import governed_edit
    from core.ingestion.pipeline_v2 import run_unit_v2
    from tests.test_cdf_todo_contract import _row
    governed_edit.withdraw_many([_anchor("cand-b2")], "plan A", actor="user", status="closed",
                                carried_by="agent", said=SAID)
    unit = {"kind": "cognition", "type": "pitfall", "scope": "project:P", "topic": "lesson",
            "title": "Beta", "what": "Beta is a weak point that stays until fixed.",
            "applicability": "When Beta is touched.", "evidence": ["run_event:e1"]}
    decision = run_unit_v2(_row(unit), cdf_env["workspace"])
    assert (decision.decision, decision.reason) == ("write", "new"), decision.reason
    # written into the same file the closed entry left: the restated check reads that file
    assert decision.destination.relative_path == REL


def test_recovery_of_a_batch_row_before_its_lead_writes_the_file(three, monkeypatch) -> None:
    """R28: the process stops before any row is applied, and recovery reaches a row of the
    batch before its lead: that row writes the file with the lead's bytes, and every
    row is finished."""
    from core.ingestion import governed_edit, writer
    from core.ingestion.api import connect_rw
    from core.ingestion.owner import acquire

    class Crash(BaseException):
        pass

    def crash(conn, plan):
        raise Crash()

    real = governed_edit.recover_redact_plan
    monkeypatch.setattr(governed_edit, "recover_redact_plan", crash)
    with pytest.raises(Crash):
        governed_edit.withdraw_many([_anchor("cand-a1"), _anchor("cand-b2")], "plan A", actor="user",
                                    status="closed", carried_by="agent", said=SAID)
    monkeypatch.setattr(governed_edit, "recover_redact_plan", real)
    conn = connect_rw()
    rows = conn.execute("SELECT op_id, intended_bytes IS NOT NULL FROM ingestion_writes "
                        "WHERE op_kind='user_redact' ORDER BY created_at").fetchall()
    assert sum(has for _op, has in rows) == 1        # one row carries the file's new bytes
    lead = next(op for op, has in rows if has)
    # the lead last: recovery meets a row without the file bytes first
    conn.execute("UPDATE ingestion_writes SET created_at='9999' WHERE op_id=?", (lead,))
    conn.commit()
    conn.close()
    assert "Alpha" in three.read_text(encoding="utf-8")
    owner = acquire()
    try:
        conn = connect_rw()
        owner.adopt(conn)
        writer.recover(conn)
        conn.close()
    finally:
        owner.release()
    recs, _rows = _records()
    assert sorted(r.text.split("**")[1] for r in recs) == ["Alpha", "Beta"]
    text = three.read_text(encoding="utf-8")
    assert "Alpha" not in text and "Beta" not in text and "Gamma" in text


def test_a_concurrent_edit_abandons_every_row_of_the_batch(three, monkeypatch) -> None:
    """The file changes between the batch's read and its write: nothing is withdrawn and
    no row of the batch is left for recovery to apply later."""
    from core.ingestion import governed_edit
    from core.ingestion.api import StaleRevision, connect_rw
    real = governed_edit.recover_redact_plan

    def edited_meanwhile(conn, plan):
        three.write_text(three.read_text(encoding="utf-8") + "\n- [guideline] **Saved meanwhile** x\n",
                         encoding="utf-8")
        monkeypatch.setattr(governed_edit, "recover_redact_plan", real)
        return real(conn, plan)

    monkeypatch.setattr(governed_edit, "recover_redact_plan", edited_meanwhile)
    with pytest.raises(StaleRevision):
        governed_edit.withdraw_many([_anchor("cand-a1"), _anchor("cand-b2")], "plan A", actor="user",
                                    status="closed", carried_by="agent", said=SAID)
    conn = connect_rw()
    try:
        steps = [r[0] for r in conn.execute("SELECT step FROM ingestion_writes WHERE op_kind='user_redact'")]
    finally:
        conn.close()
    assert steps == ["abandoned", "abandoned"]
    text = three.read_text(encoding="utf-8")
    assert "Alpha" in text and "Beta" in text and "Saved meanwhile" in text


@pytest.mark.parametrize("many", [False, True])
def test_an_entry_of_a_file_with_windows_line_ends_leaves_whole_and_alone(three, many) -> None:
    """Its place is counted in the file's own bytes: counted in the text, one byte a line
    short, the end of the entry before it was cut off instead."""
    from core.ingestion import governed_edit
    text = three.read_text(encoding="utf-8")
    three.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
    if many:
        governed_edit.withdraw_many([_anchor("cand-b2")], "done", actor="cdf:t", status="closed")
    else:
        governed_edit.withdraw(_anchor("cand-b2"), "done", actor="cdf:t", status="closed")
    assert three.read_bytes().decode("utf-8") == text.replace(
        _entry("Beta", "cand-b2"), "").replace("\n", "\r\n")
