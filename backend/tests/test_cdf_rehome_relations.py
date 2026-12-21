"""A re-homed unit's relations follow it (core/ingestion/rehome.py, writer._write_relations).

When the re-home moves a unit from a project's DDD to the General Brain, every active
relation naming it, as subject or as object, names its new place; a relation recorded
later that names its old place (a replayed decision carries the anchors its first review
declared) is recorded at its current place; ``follow_moves`` brings the rows recorded
before that rule to the current place. Health check C7 (no dangling endpoint) stays a
real check and passes.
"""
from __future__ import annotations

import pytest

from tests.test_cdf_override_origin import _ddd, _tool_root
from tests.test_cdf_provenance_at_source import _lesson, _unit
from tests.test_cdf_v2_e2e import cdf_env  # noqa: F401  (fixture)

IMPROVEMENT = "Projects/P/2-understanding/IMPROVEMENT.md"


def _old(cid: str) -> str:
    return f"{IMPROVEMENT}#What Worked#cand:{cid}.unit"


@pytest.fixture
def moved_env(cdf_env, monkeypatch):
    """Two lessons about the agent kept in P's IMPROVEMENT.md, both due to move: ``cand-a``,
    and ``cand-b`` whose decision declares it derived from ``cand-a`` at its old place. A
    decision of P (staying) is derived from ``cand-a``; ``cand-a`` from that decision."""
    from core.ingestion.api import connect_rw
    from core.ingestion.untrusted_fence import _marker_path
    _marker_path().parent.mkdir(parents=True, exist_ok=True)
    _marker_path().write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr("core.ingestion.user_check.grounds",
                        lambda *a, **k: pytest.fail("the re-home asked a model"))
    _ddd(cdf_env)
    own = [_tool_root("3 passed", ("Bash", "pytest"))]
    hint = {"relation_hints": [{"predicate": "derived_from", "object_anchor": _old("cand-a")}]}
    conn = connect_rw()
    try:
        _unit(conn, cdf_env, "cand-a", own, basis="inferred", rel=IMPROVEMENT, section="What Worked",
              payload=_lesson(title="Read the gate's message first"), rerouted_from="EVOLUTION")
        _unit(conn, cdf_env, "cand-b", own, basis="inferred", rel=IMPROVEMENT, section="What Worked",
              payload=_lesson(title="Check the live state before naming a blocker",
                              what="Look at the change request before saying who blocks it."),
              rerouted_from="EVOLUTION", vector=hint)
        _unit(conn, cdf_env, "cand-stay", own, basis="inferred")
        stay = "Projects/P/2-understanding/PROJECT.md#Recent Decisions#cand:cand-stay.unit"
        for subject, obj in ((stay, _old("cand-a")), (_old("cand-a"), stay), (_old("cand-b"), _old("cand-a"))):
            conn.execute("INSERT INTO ingestion_relations(subject_anchor,predicate,object_anchor,created,"
                         "inactive) VALUES (?,'derived_from',?,'2026-12-01',0)", (subject, obj))
        conn.commit()
    finally:
        conn.close()
    cdf_env["stay"] = stay
    return cdf_env


def _active(conn) -> set[tuple[str, str]]:
    return {(s, o) for s, o in conn.execute(
        "SELECT subject_anchor, object_anchor FROM ingestion_relations WHERE inactive=0")}


def _new(conn, ws, cid: str) -> str:
    from core.ingestion.overrides import _cdf_anchor
    to_path = conn.execute("SELECT to_path FROM unit_rehome WHERE unit_id=? AND state='moved'",
                           (f"{cid}.unit",)).fetchone()[0]
    anchor = _cdf_anchor(ws, str(ws / to_path), cid)
    assert anchor and not anchor.startswith(IMPROVEMENT)
    return anchor


def _c7(conn, ws) -> dict:
    from core.ingestion import health
    return health._dangling(conn, ws)


def test_a_moved_units_relations_follow_it_as_subject_and_object(moved_env):
    """A unit moved, then its relations read: what named it at its old place, and what it
    was recorded as derived from, name it at its new place; nothing names the old one."""
    from core.ingestion import rehome
    from core.ingestion.api import connect_rw
    ws = moved_env["workspace"]
    conn = connect_rw()
    try:
        rehome.rehome(conn, ws, before="2099-01-01T00:00:00")
        a, b, stay = _new(conn, ws, "cand-a"), _new(conn, ws, "cand-b"), moved_env["stay"]
        active = _active(conn)
        c7 = _c7(conn, ws)
    finally:
        conn.close()
    assert (stay, a) in active           # as object
    assert (a, stay) in active           # as subject
    assert (b, a) in active
    assert not [r for r in active if IMPROVEMENT in r[0] or IMPROVEMENT in r[1]]
    assert c7["status"] == "pass" and c7["value"]["dangling"] == 0, c7


def test_a_relation_declared_to_a_moved_units_old_place_is_recorded_at_its_current_place(moved_env):
    """A relation written after the unit moved that names its old place: a replay, and any
    later write, record it at the unit's current place; C7 finds nothing dangling."""
    from core.ingestion import rehome, writer
    from core.ingestion.api import connect_rw
    ws = moved_env["workspace"]
    conn = connect_rw()
    try:
        # cand-a moves first; cand-b's replay declares it derived from cand-a's old place
        rehome.rehome(conn, ws, before="2099-01-01T00:00:00")
        a, b = _new(conn, ws, "cand-a"), _new(conn, ws, "cand-b")
        assert (b, a) in _active(conn)
        conn.execute("DELETE FROM ingestion_relations")
        conn.commit()
        plan = {"op_id": "t", "relations": [{"subject_anchor": moved_env["stay"],
                                             "predicate": "derived_from", "object_anchor": _old("cand-a")}]}
        assert not writer._relations_postcondition(conn, plan)
        writer._write_relations(conn, plan)
        conn.commit()
        assert writer._relations_postcondition(conn, plan)
        active = _active(conn)
        c7 = _c7(conn, ws)
    finally:
        conn.close()
    assert active == {(moved_env["stay"], a)}
    assert c7["status"] == "pass" and c7["value"]["dangling"] == 0, c7


def test_follow_moves_brings_rows_recorded_at_an_old_place_to_the_current_one(moved_env):
    """The repair: rows recorded at a moved unit's old place before relations followed it
    are made to name its current place; a dry run changes nothing; nothing else changes."""
    from core.ingestion import rehome
    from core.ingestion.api import connect_rw
    ws = moved_env["workspace"]
    conn = connect_rw()
    try:
        rehome.rehome(conn, ws, before="2099-01-01T00:00:00")
        a, b, stay = _new(conn, ws, "cand-a"), _new(conn, ws, "cand-b"), moved_env["stay"]
        conn.execute("DELETE FROM ingestion_relations")
        conn.executemany("INSERT INTO ingestion_relations(subject_anchor,predicate,object_anchor,created,"
                         "inactive) VALUES (?,'derived_from',?,'2026-12-20',?)",
                         [(b, _old("cand-a"), 0), (_old("cand-a"), stay, 0), (stay, b, 0),
                          (stay, _old("cand-b"), 1)])
        conn.commit()
        before = sorted(map(tuple, conn.execute("SELECT * FROM ingestion_relations")))
        plan = rehome.follow_moves(conn, ws, dry_run=True)
        assert sorted(map(tuple, conn.execute("SELECT * FROM ingestion_relations"))) == before
        assert _c7(conn, ws)["value"]["dangling"] == 2
        done = rehome.follow_moves(conn, ws)
        rows = sorted(map(tuple, conn.execute(
            "SELECT subject_anchor, object_anchor, inactive FROM ingestion_relations")))
        again = rehome.follow_moves(conn, ws)
        c7 = _c7(conn, ws)
    finally:
        conn.close()
    assert [(r["from"], r["to"], r["action"]) for r in plan] == [(r["from"], r["to"], r["action"]) for r in done]
    assert {(r["column"], r["action"]) for r in done} == {("subject_anchor", "followed"),
                                                           ("object_anchor", "followed")}
    assert rows == sorted([(b, a, 0), (a, stay, 0), (stay, b, 0), (stay, _old("cand-b"), 1)])
    assert again == []
    assert c7["status"] == "pass" and c7["value"]["dangling"] == 0, c7
