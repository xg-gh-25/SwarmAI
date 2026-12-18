"""A cognition unit found the same as an existing entry Y (declared ``same``, or its text
written again) keeps its declared overrides: they are checked by the same
``pipeline_v2._check_overrides`` a written unit's are, recorded on its decision
(``version_vector.overrides`` / ``override_refused``) on both the reinforce and the
``already_exists`` outcome, and the admitted targets are retired by ``overrides.apply``
while Y is still in force. Y itself is never one of its own targets (``same_entry``).
The declarations such units dropped before are judged once by ``override_replay``, and
health check C11 counts the ones never checked.
"""
from __future__ import annotations

import json
from datetime import timedelta

import pytest

from tests.test_cdf_override_origin import (  # noqa: F401  (fixture)
    _ANCHOR, _NOW, _OLD, _c11, _cognition, _ref, _roots, _row, _vector, cdf_env,
)

_Y_CAND = "cand-feedfacefeedfacefeedface"
_Y_HEAD = ("- [decision] **The Release run publishes itself once notes are committed and "
           "assets verify**")
_Y = f"{_Y_HEAD} The publish job turns the draft into a release. <!-- cand:{_Y_CAND}.unit -->\n"
_Y_ANCHOR = f"Projects/P/2-understanding/PROJECT.md#Recent Decisions#cand:{_Y_CAND}.unit"


def _ddd(env, extra=""):
    path = env["ddd"] / "PROJECT.md"
    path.write_text("# Project\n\n## Recent Decisions\n\n" + _OLD + _Y + extra + "\n## Open Items\n",
                    encoding="utf-8")
    return path


def _y_ref():
    from core.ingestion import relations_v2
    from config import get_swarmws
    from pathlib import Path
    entry = next(e for e in relations_v2.pool(Path(get_swarmws()), "P") if _Y_CAND in e.text)
    return entry.shown()


def _same_unit(overrides):
    unit = _cognition(overrides[0])
    unit.update(title="The Release run publishes itself",
                what="It publishes once the notes are committed and the assets verify.",
                same=_y_ref(), overrides=list(overrides))
    return unit


def _known(conn, roots):
    """Every root already supports Y: the unit adds nothing, so it is ``already_exists``."""
    for root in roots:
        conn.execute("INSERT INTO claim_support(claim_anchor,root_id,source_unit_id,weight,polarity,"
                     "created_at) VALUES (?,?,'earlier',0.5,'support','2026-01-01T00:00:00')",
                     (_Y_ANCHOR, root))
    conn.commit()


def _store(conn, row, decision, state, reason):
    conn.execute("INSERT INTO ingestion_inbox(id,idem_key,source,source_ref,lane,payload,payload_schema,"
                 "content_hash,envelope,project_snapshot,created_at,source_v2,extraction_pass,unit_kind,"
                 "evidence_root_ids) VALUES (?,?,'S7','s','session',?,'v','h',?,?,?,'S7','main','cognition',?)",
                 (row["id"], row["id"], row["payload"], row["envelope"], row["project_snapshot"],
                  row["created_at"], row["evidence_root_ids"]))
    conn.execute("INSERT INTO ingestion_units(unit_id,candidate_id,claim_group,decision,destination,project,"
                 "reason,state,updated_at) VALUES (?,?,'{}',?,?,'P',?,?,'2099-01-01T00:00:00')",
                 (row["unit_id"], row["id"], decision, None, reason, state))
    conn.commit()


def _judge_and_apply(env, outcome, kind, overrides, extra=""):
    """Run the pipeline on a unit the same as Y, store its decision as the worker does,
    then apply; returns (decision, retired, PROJECT.md text)."""
    from core.ingestion import overrides as ov
    from core.ingestion.api import connect_rw
    from core.ingestion.pipeline_v2 import run_unit_v2
    connect_rw().close()
    path = _ddd(env, extra)
    roots = _roots(kind)
    row = _row(_same_unit(overrides), roots)
    conn = connect_rw()
    try:
        if outcome == "already_exists":
            _known(conn, roots)
        decision = run_unit_v2(row, env["workspace"])
        state = "reinforced" if decision.decision == "reinforce" else "rejected"
        _store(conn, row, decision.model_dump_json(), state, decision.reason)
        retired = ov.apply(conn, row["unit_id"])
    finally:
        conn.close()
    return decision, retired, path.read_text(encoding="utf-8")


_EXPECTED = {"reinforced": "reinforce", "already_exists": "reject"}


# 1 ── the pipeline checks and records them, apply retires the admitted ones

@pytest.mark.parametrize("outcome", ["reinforced", "already_exists"])
def test_a_same_unit_retires_its_declared_target_on_own_work(cdf_env, outcome):
    _ddd(cdf_env)
    decision, retired, text = _judge_and_apply(cdf_env, outcome, "own", [_ref()])
    assert (decision.decision, decision.reason) == (_EXPECTED[outcome], outcome)
    vector = decision.version_vector
    assert vector["same_anchor"] == _Y_ANCHOR
    assert vector.get("overrides") == [_ANCHOR] and not vector.get("override_refused")
    assert retired == 1
    assert "live agent session" not in text           # X retired
    assert _Y_HEAD in text                            # Y stays


@pytest.mark.parametrize("outcome", ["reinforced", "already_exists"])
def test_a_same_unit_citing_third_party_content_retires_nothing(cdf_env, outcome):
    _ddd(cdf_env)
    decision, retired, text = _judge_and_apply(cdf_env, outcome, "web", [_ref()])
    assert (decision.decision, decision.reason) == (_EXPECTED[outcome], outcome)
    vector = decision.version_vector
    assert not vector.get("overrides")
    assert [r["reason"] for r in vector["override_refused"]] == ["third_party"]
    assert retired == 0
    assert "live agent session" in text and _Y_HEAD in text


@pytest.mark.parametrize("outcome", ["reinforced", "already_exists"])
def test_a_same_unit_never_retires_the_entry_it_is_the_same_as(cdf_env, outcome):
    from core.ingestion.api import connect_rw
    connect_rw().close()
    _ddd(cdf_env)
    decision, retired, text = _judge_and_apply(cdf_env, outcome, "own", [_y_ref()])
    vector = decision.version_vector
    assert not vector.get("overrides")
    assert [r["reason"] for r in vector["override_refused"]] == ["same_entry"]
    assert retired == 0
    assert _Y_HEAD in text and "live agent session" in text


def test_the_same_entry_is_refused_as_such_whatever_it_rests_on(cdf_env):
    """Y rests on the person's words and the unit on less: it is refused as the entry the
    unit is the same as, never judged as a target (that would say ``weaker_than_target``)."""
    from core.ingestion.api import connect_rw
    connect_rw().close()
    _ddd(cdf_env)
    conn = connect_rw()
    try:
        conn.execute("INSERT INTO unit_basis(unit_id,basis,recorded_at) VALUES (?,?,?)",
                     (f"{_Y_CAND}.unit", "user", "2026-01-01T00:00:00"))
        conn.commit()
    finally:
        conn.close()
    decision, retired, text = _judge_and_apply(cdf_env, "reinforced", "own", [_y_ref(), _ref()])
    vector = decision.version_vector
    assert [r["reason"] for r in vector["override_refused"]] == ["same_entry"]
    assert vector.get("overrides") == [_ANCHOR] and retired == 1
    assert _Y_HEAD in text and "live agent session" not in text


def test_a_same_unit_said_before_one_target_retires_none(cdf_env):
    """As on the written path, where such a unit is not written: a unit said earlier than one
    of its targets is stale, so it retires none of them, the other one included."""
    from core import addressing
    from core.ingestion.api import connect_rw
    connect_rw().close()
    newer = ("- [decision] **Release notes live in the wiki, decided 2099-01-01** "
             "<!-- cand:cand-abcabcabcabcabcabcabcabc.unit -->\n")
    _ddd(cdf_env, newer)
    uid = next(u.id for u in addressing.ddd_units("P").units if "in the wiki" in u.text)
    later = f"{uid} | - [decision] **Release notes live in the wiki, decided 2099-01-01**"
    decision, retired, text = _judge_and_apply(cdf_env, "reinforced", "own", [_ref(), later], newer)
    vector = decision.version_vector
    assert decision.decision == "reinforce" and not vector.get("overrides")
    assert sorted(r["reason"] for r in vector["override_refused"]) == [
        "older_than_existing", "older_than_existing"]
    assert retired == 0
    assert "live agent session" in text and "in the wiki" in text


_MEM_X = ("- [guideline] **Run the full suite before every commit** Always. "
          "<!-- cand:cand-111111111111111111111111.unit -->\n")
_MEM_Y = ("- [guideline] **Run the tests of what the change touched before a commit** "
          "The full suite is CI's. <!-- cand:cand-222222222222222222222222.unit -->\n")


def _floor_check(env, same_text):
    """``_check_same_overrides`` for a unit routed to MEMORY (measured) that declares it
    overrides MEMORY entry X and is the same as the entry holding *same_text*."""
    from pathlib import Path
    from core.ingestion import pipeline_v2, relations_v2
    from core.ingestion.api import connect_rw
    from core.ingestion.contracts_v2 import CognitionUnit, DestinationV2
    conn = connect_rw()
    try:   # X rests on a measurement: a unit resting on one may replace it
        conn.execute("INSERT OR IGNORE INTO unit_basis(unit_id,basis,recorded_at) VALUES (?,?,?)",
                     ("cand-111111111111111111111111.unit", "measured", "2026-01-01T00:00:00"))
        conn.commit()
    finally:
        conn.close()
    _ddd(env)
    memory = Path(env["workspace"]) / ".context" / "MEMORY.md"
    memory.write_text("# Memory\n\n## Guidelines\n\n" + _MEM_X + _MEM_Y + "\n## Corrections\n",
                      encoding="utf-8")
    pool = relations_v2.pool(Path(env["workspace"]), "P")
    x = next(e for e in pool if "full suite before every commit" in e.text)
    same = next(e for e in pool if same_text in e.text)
    unit = CognitionUnit.model_validate({**_cognition(x.shown()), "scope": "agent"})
    row = _row(unit.model_dump(mode="json"), _roots("own"))
    routed = DestinationV2(store="MEMORY", relative_path=".context/MEMORY.md", section="Guidelines")
    checked = pipeline_v2._check_same_overrides(
        unit, row, env["workspace"], routed, "P", pipeline_v2._resolved(row), "P",
        basis="measured", same=same)
    return checked, x


def test_the_every_turn_floor_is_judged_where_the_statement_lives(cdf_env):
    """Same as a DDD entry: the statement is not in MEMORY, so a MEMORY entry stays; same as
    a MEMORY entry: it may replace one there, as a unit written to MEMORY may."""
    in_ddd, _x = _floor_check(cdf_env, "The Release run publishes itself")
    assert not in_ddd.targets
    assert [r["reason"] for r in in_ddd.refused] == ["every_turn_floor"]
    in_memory, x = _floor_check(cdf_env, "tests of what the change touched")
    assert in_memory.targets == [x.anchor] and not in_memory.refused


def test_a_same_units_target_waits_for_the_user_check(cdf_env, monkeypatch):
    """A unit resting on the person's words is asked whether those words replace the
    target, on the same path as on the written one; a no keeps the target."""
    from core.ingestion import pipeline_v2, user_check
    from core.ingestion.contracts_v2 import CognitionUnit, route_unit
    _ddd(cdf_env)
    asked = []
    monkeypatch.setattr(pipeline_v2, "_user_texts", lambda unit, row: ["publish it from the workflow"])
    monkeypatch.setattr(user_check, "grounds",
                        lambda claim, texts, **_: asked.append(claim) or user_check.Verdict(False, "no"))
    unit = CognitionUnit.model_validate(_same_unit([_ref()]))
    row = _row(unit.model_dump(mode="json"), _roots("own"))
    from core.ingestion import relations_v2
    from pathlib import Path
    same = next(e for e in relations_v2.pool(Path(cdf_env["workspace"]), "P") if _Y_CAND in e.text)
    checked = pipeline_v2._check_same_overrides(
        unit, row, cdf_env["workspace"], route_unit(unit, "P"), "P", pipeline_v2._resolved(row),
        "P", basis="user", same=same)
    assert len(asked) == 1 and not checked.targets
    assert [r["reason"] for r in checked.refused] == ["user_check"]


def test_apply_retires_nothing_once_the_same_entry_left(cdf_env):
    """The person withdrew Y before the retirement ran: X stays, recorded once, not retried."""
    from core.ingestion import overrides as ov
    from core.ingestion.api import connect_rw
    from core.ingestion.pipeline_v2 import run_unit_v2
    connect_rw().close()
    path = _ddd(cdf_env)
    row = _row(_same_unit([_ref()]), _roots("own"))
    decision = run_unit_v2(row, cdf_env["workspace"])
    assert decision.version_vector.get("overrides") == [_ANCHOR]
    path.write_text(path.read_text(encoding="utf-8").replace(_Y, ""), encoding="utf-8")
    conn = connect_rw()
    try:
        _store(conn, row, decision.model_dump_json(), "reinforced", "reinforced")
        assert ov.apply(conn, row["unit_id"]) == 0
        results = [json.loads(d)["result"] for (d,) in conn.execute(
            "SELECT detail FROM ingestion_events WHERE kind=?", (ov.APPLIED_EVENT,))]
        assert ov.apply(conn) == 0
        again = conn.execute("SELECT COUNT(*) FROM ingestion_events WHERE kind=?",
                             (ov.APPLIED_EVENT,)).fetchone()[0]
    finally:
        conn.close()
    assert results == ["same_not_in_force"] and again == 1
    assert "live agent session" in path.read_text(encoding="utf-8")


def test_the_worker_retires_a_reinforced_units_target(cdf_env):
    """The real worker: the reinforced unit's declaration is applied right after its decision."""
    from tests.test_cdf_v2_e2e import _drain
    from core.ingestion.api import connect_rw
    connect_rw().close()
    path = _ddd(cdf_env)
    row = _row(_same_unit([_ref()]), _roots("own"))
    conn = connect_rw()
    try:
        conn.execute("INSERT INTO ingestion_inbox(id,idem_key,source,source_ref,lane,payload,payload_schema,"
                     "content_hash,envelope,project_snapshot,created_at,source_v2,extraction_pass,unit_kind,"
                     "evidence_root_ids) VALUES (?,?,'S7','s','session',?,'v','h',?,?,?,'S7','main',"
                     "'cognition',?)",
                     (row["id"], row["id"], row["payload"], row["envelope"], row["project_snapshot"],
                      "2026-12-18T00:00:00+00:00", row["evidence_root_ids"]))
        conn.commit()
    finally:
        conn.close()
    rows = _drain(cdf_env)
    unit = next(r for r in rows if r["unit_id"] == row["unit_id"])
    assert unit["state"] == "reinforced", (unit["state"], unit["reason"])
    text = path.read_text(encoding="utf-8")
    assert "live agent session" not in text and _Y_HEAD in text


# 2 ── the declarations dropped before are replayed once

def _dropped(conn, env, outcome, kind="own", cid="cand-dropped"):
    """A unit judged before the fix: the same as Y, its declaration never checked."""
    roots = _roots(kind)
    row = _row(_same_unit([_ref()]), roots, cid=cid)
    vector = {"same_anchor": _Y_ANCHOR, "same_path": "Projects/P/2-understanding/PROJECT.md"}
    decision = {"unit_id": row["unit_id"], "decision": _EXPECTED[outcome], "action": _EXPECTED[outcome],
                "reason": outcome, "version_vector": vector,
                "destination": {"store": "DDD", "relative_path": "Projects/P/2-understanding/PROJECT.md",
                                "section": "Recent Decisions", "project": "P", "injectable": True}}
    _store(conn, row, json.dumps(decision), "reinforced" if outcome == "reinforced" else "rejected",
           outcome)
    return row["unit_id"]


@pytest.mark.parametrize("outcome", ["reinforced", "already_exists"])
def test_replay_judges_a_dropped_declaration_once_and_dry_run_writes_nothing(cdf_env, outcome):
    from core.ingestion import override_replay, overrides as ov
    from core.ingestion.api import connect_rw
    connect_rw().close()
    path = _ddd(cdf_env)
    conn = connect_rw()
    try:
        unit = _dropped(conn, cdf_env, outcome)
        before = _vector(conn, unit)
        dry = override_replay.replay(conn, cdf_env["workspace"], dry_run=True)
        assert [(p["unit_id"], p["retire"]) for p in dry] == [(unit, [_ANCHOR])]
        assert _vector(conn, unit) == before
        assert conn.execute("SELECT COUNT(*) FROM ingestion_events").fetchone()[0] == 0
        assert "live agent session" in path.read_text(encoding="utf-8")

        live = override_replay.replay(conn, cdf_env["workspace"])
        assert [(p["unit_id"], p["retire"]) for p in live] == [(unit, [_ANCHOR])]
        vector = _vector(conn, unit)
        assert vector["overrides"] == [_ANCHOR] and vector[override_replay.REPLAYED_KEY]
        applied = conn.execute("SELECT COUNT(*) FROM ingestion_events WHERE kind=?",
                               (ov.APPLIED_EVENT,)).fetchone()[0]
        assert applied == 1
        assert override_replay.replay(conn, cdf_env["workspace"]) == []      # once only
    finally:
        conn.close()
    text = path.read_text(encoding="utf-8")
    assert "live agent session" not in text and _Y_HEAD in text


def test_replay_of_a_dropped_declaration_keeps_the_third_party_refusal(cdf_env):
    from core.ingestion import override_replay
    from core.ingestion.api import connect_rw
    connect_rw().close()
    path = _ddd(cdf_env)
    conn = connect_rw()
    try:
        unit = _dropped(conn, cdf_env, "reinforced", kind="web")
        plan = override_replay.replay(conn, cdf_env["workspace"])
        vector = _vector(conn, unit)
    finally:
        conn.close()
    assert [(p["unit_id"], p["retire"]) for p in plan] == [(unit, [])]
    assert [r["reason"] for r in vector["override_refused"]] == ["third_party"]
    assert "live agent session" in path.read_text(encoding="utf-8")


def test_replay_retires_nothing_when_the_same_entry_left(cdf_env):
    from core.ingestion import override_replay
    from core.ingestion.api import connect_rw
    connect_rw().close()
    path = _ddd(cdf_env)
    conn = connect_rw()
    try:
        unit = _dropped(conn, cdf_env, "reinforced")
        path.write_text(path.read_text(encoding="utf-8").replace(_Y, ""), encoding="utf-8")
        plan = override_replay.replay(conn, cdf_env["workspace"])
        vector = _vector(conn, unit)
    finally:
        conn.close()
    assert [(p["unit_id"], p["retire"]) for p in plan] == [(unit, [])]
    assert [r["reason"] for r in vector["override_refused"]] == ["unit_not_in_force"]
    assert "live agent session" in path.read_text(encoding="utf-8")


# 3 ── C11 counts the declarations never checked

def test_c11_fails_on_a_declaration_a_same_unit_dropped(cdf_env):
    from core.ingestion.api import connect_rw
    connect_rw().close()
    _ddd(cdf_env)
    conn = connect_rw()
    try:
        unit = _dropped(conn, cdf_env, "already_exists")
        conn.execute("UPDATE ingestion_inbox SET created_at=? WHERE id=?",
                     ((_NOW - timedelta(days=1)).isoformat(), unit[:-len(".unit")]))
        conn.commit()
        dropped = _c11(cdf_env)
        from core.ingestion import override_replay
        override_replay.replay(conn, cdf_env["workspace"])
        replayed = _c11(cdf_env)
    finally:
        conn.close()
    assert dropped["status"] == "fail"
    assert dropped["value"] == {"declared": 1, "refused_provenance": 0, "unchecked": 1}
    assert replayed["status"] == "no_data"                 # checked now, below MIN_OVERRIDES
    assert replayed["value"] == {"declared": 1, "refused_provenance": 0, "unchecked": 0}
