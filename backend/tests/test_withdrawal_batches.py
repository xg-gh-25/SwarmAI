"""Recovery of the withdrawals of many entries at once that older installs journaled, and a
withdrawal carried out for the person with status ``closed`` (design
docs/design/2026-11-30-cdf-gaps-out-of-ddd.md §3.2, §3.4).

A batch rewrote its file once: its first row (the lead) holds the file's new bytes, every
other row names it (``batch_lead``) and holds none. Nothing writes a batch any more; one
stopped half way is still finished by recovery. ``closed`` is history a recurrence may
repeat: a pitfall that restates a closed withdrawal is written again.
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


def _batch(path, anchors) -> list[str]:
    """The journal rows of one batch over *anchors*, as an older install left them before
    any was applied; their op ids, the lead's first."""
    from core.ingestion import governed_edit
    data = path.read_bytes()
    units = {u.anchor: u for u in governed_edit._units_in(data, path)}
    spans = [(units[a].byte_start, governed_edit._entry_end(data, units[a].byte_end), a) for a in anchors]
    intended = data
    for start, end, _anchor_ in sorted(spans, reverse=True):
        intended = governed_edit._without(intended, start, end)
    conn = governed_edit._connection()
    try:
        ops = [governed_edit._insert_redact_plan(
            conn, anchor=a, reason="plan A", target=path, vault=governed_edit._redacted_path(a),
            original=data[start:end], intended=intended, identity=units[a].identity, actor="user",
            status="closed", carried_by="agent", said=SAID)["op_id"] for start, end, a in spans]
        for op in ops[1:]:
            conn.execute("UPDATE ingestion_writes SET intended_bytes=NULL, tree_manifest=? WHERE op_id=?",
                         (json.dumps({"batch_lead": ops[0]}), op))
        conn.commit()
    finally:
        conn.close()
    return ops


def _apply(op_id: str) -> None:
    """One row of a batch, applied as the install that wrote it did."""
    from core.ingestion import governed_edit
    from core.ingestion.writer import _load_plan
    conn = governed_edit._connection()
    try:
        plan = _load_plan(conn.execute("SELECT * FROM ingestion_writes WHERE op_id=?", (op_id,)).fetchone())
        governed_edit.recover_redact_plan(conn, plan)
    finally:
        conn.close()


def _recover() -> None:
    from core.ingestion import writer
    from core.ingestion.api import connect_rw
    from core.ingestion.owner import acquire
    owner = acquire()
    try:
        conn = connect_rw()
        owner.adopt(conn)
        writer.recover(conn)
        conn.close()
    finally:
        owner.release()


class Crash(BaseException):
    pass


def test_a_batch_stopped_between_its_rows_is_finished_by_recovery(three) -> None:
    """R28: the process stopped after the file was rewritten and before the other entries'
    journal rows were finished; recovery finishes every one of them."""
    ops = _batch(three, [_anchor("cand-a1"), _anchor("cand-b2"), _anchor("cand-c3")])
    _apply(ops[0])
    assert len(_records()[0]) == 1
    _recover()
    recs, _rows = _records()
    assert sorted(r.text.split("**")[1] for r in recs) == ["Alpha", "Beta", "Gamma"]
    text = three.read_text(encoding="utf-8")
    assert not any(t in text for t in ("Alpha", "Beta", "Gamma"))


@pytest.mark.parametrize("marked", [True, False])
def test_a_batch_stopped_after_its_lead_is_finished_though_the_file_was_saved_since(three, monkeypatch,
                                                                                    marked) -> None:
    """R28: the lead is done and keeps no file bytes; the second row was about to say the
    file is written, and someone saved the file before recovery."""
    from core.ingestion import governed_edit
    from core.ingestion.units import parse_units
    if not marked:
        three.write_text(re.sub(r" <!-- cand:[^>]*-->", "", three.read_text(encoding="utf-8")), encoding="utf-8")
    anchors = [u.anchor for u in parse_units(three, root=three.parents[3]) if "Alpha" in u.text or "Beta" in u.text]
    assert len(anchors) == 2
    lead, second = _batch(three, anchors)
    _apply(lead)
    real = governed_edit._advance

    def advance(conn, op_id, old, new, epoch):
        if new == "target_applied":
            raise Crash()
        return real(conn, op_id, old, new, epoch)

    monkeypatch.setattr(governed_edit, "_advance", advance)
    with pytest.raises(Crash):
        _apply(second)
    monkeypatch.setattr(governed_edit, "_advance", real)
    three.write_text(three.read_text(encoding="utf-8") + "\n- [guideline] **Saved since** x\n", encoding="utf-8")
    _recover()
    assert sorted(r.text.split("**")[1] for r in _records()[0]) == ["Alpha", "Beta"]
    assert "Saved since" in three.read_text(encoding="utf-8")


def test_recovery_of_a_batch_row_before_its_lead_writes_the_file(three) -> None:
    """R28: the process stopped before any row was applied, and recovery reaches a row of the
    batch before its lead: that row writes the file with the lead's bytes, and every
    row is finished."""
    from core.ingestion.api import connect_rw
    lead, _second = _batch(three, [_anchor("cand-a1"), _anchor("cand-b2")])
    conn = connect_rw()
    # the lead last: recovery meets a row without the file bytes first
    conn.execute("UPDATE ingestion_writes SET created_at='9999' WHERE op_id=?", (lead,))
    conn.commit()
    conn.close()
    assert "Alpha" in three.read_text(encoding="utf-8")
    _recover()
    recs, _rows = _records()
    assert sorted(r.text.split("**")[1] for r in recs) == ["Alpha", "Beta"]
    text = three.read_text(encoding="utf-8")
    assert "Alpha" not in text and "Beta" not in text and "Gamma" in text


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


def test_a_pitfall_restating_a_closed_withdrawal_is_written(three, cdf_env) -> None:
    """The weak point comes back later as a pitfall with the same words: it is a
    recurrence, written as new, not 'already_exists' and not refused."""
    from core.ingestion import governed_edit
    from core.ingestion.pipeline_v2 import run_unit_v2
    from tests.test_cdf_todo_contract import _row
    governed_edit.withdraw(_anchor("cand-b2"), "plan A", actor="user", status="closed",
                           carried_by="agent", said=SAID)
    unit = {"kind": "cognition", "type": "pitfall", "scope": "project:P", "topic": "lesson",
            "title": "Beta", "what": "Beta is a weak point that stays until fixed.",
            "applicability": "When Beta is touched.", "evidence": ["run_event:e1"]}
    decision = run_unit_v2(_row(unit), cdf_env["workspace"])
    assert (decision.decision, decision.reason) == ("write", "new"), decision.reason
    # written into the same file the closed entry left: the restated check reads that file
    assert decision.destination.relative_path == REL


def test_an_entry_of_a_file_with_windows_line_ends_leaves_whole_and_alone(three) -> None:
    """Its place is counted in the file's own bytes: counted in the text, one byte a line
    short, the end of the entry before it was cut off instead."""
    from core.ingestion import governed_edit
    text = three.read_text(encoding="utf-8")
    three.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
    governed_edit.withdraw(_anchor("cand-b2"), "done", actor="cdf:t", status="closed")
    assert three.read_bytes().decode("utf-8") == text.replace(
        _entry("Beta", "cand-b2"), "").replace("\n", "\r\n")
