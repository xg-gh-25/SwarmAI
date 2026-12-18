"""A declared override is refused for provenance only when the unit is ``cited_external``
(its cited lineage third-party or of unknown origin, ``provenance.lineage_origin``), never because a
tool result is external trust: the session's own tool output (git, tests, CI of its own
commits) is its own work. The overrides refused under the old trust rule
(``cited_external``) are replayed once by the daily maintenance (``override_replay``),
and CDF health check C11 reports the share refused for provenance.
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path
from datetime import datetime, timedelta, timezone

import pytest

from tests.test_cdf_v2_e2e import SESSION, cdf_env  # noqa: F401  (fixture)

_CAND = "cand-0123456789abcdef01234567"
_OLD = ("- [decision] **Release drafts wait for a live agent session to publish** A session "
        f"flips the draft about an hour after the tag. <!-- cand:{_CAND}.unit -->\n")
_ANCHOR = f"Projects/P/2-understanding/PROJECT.md#Recent Decisions#cand:{_CAND}.unit"


def _ddd(env):
    path = env["ddd"] / "PROJECT.md"
    path.write_text("# Project\n\n## Recent Decisions\n\n" + _OLD + "\n## Open Items\n", encoding="utf-8")
    return path


def _ref():
    from core import addressing
    uid = next(u.id for u in addressing.ddd_units("P").units if "live agent session" in u.text)
    return f"{uid} | - [decision] **Release drafts wait for a live agent session to publish**"


def _tool_root(text, call):
    """The root of a tool result this session recorded (``call``: its tool name and input)."""
    import sqlite3
    from core import session_inputs
    event = session_inputs.record_tool_result(SESSION, text, ref=uuid.uuid4().hex, tool=call)[0]
    with sqlite3.connect(session_inputs._db_path()) as data:
        return data.execute("SELECT root_id FROM session_inputs WHERE event_id=?", (event,)).fetchone()[0]


def _roots(kind):
    """Cited roots: the session's own tool output, plus one of *kind*."""
    from core.ingestion import api_v2
    own = [_tool_root("3 files changed", ("Bash", "git diff")), _tool_root("12 passed", ("Bash", "pytest"))]
    if kind == "own":
        return own
    if kind == "web":
        return own + [api_v2.register_root("web_document", "https://example.com/a", "page", "external")]
    if kind == "mcp":
        return own + [_tool_root("#general: publish it", ("mcp__slack__read_channel", {}))]
    assert kind == "unknown"
    return own + [api_v2.register_root("file_revision", "/inbox/doc.md#file", "doc", "external")]


_EXPECT = {"own": None, "web": "third_party", "mcp": "third_party", "unknown": "origin_unknown"}


def _cognition(ref):
    return {"kind": "cognition", "type": "decision", "scope": "project:P", "topic": "decision",
            "title": "The Release workflow publishes the draft itself",
            "what": "The publish job turns the draft into a release once notes, CI and assets check out.",
            "why": "Drafts stalled whenever the flipping session died.",
            "rejected_alternatives": "a live agent session flips the draft",
            "applicability": "When changing the release workflow.",
            "evidence": ["event:input:x"], "overrides": [ref]}


def _row(unit, roots, *, cid="cand-new", source_ref="s"):
    """An inbox row as the worker hands it to the pipeline; its envelope records the
    lineage, as ``provenance.enqueue_unit`` does (its origin is asked again on read)."""
    return {"id": cid, "unit_id": f"{cid}.unit", "unit_kind": unit["kind"], "source": "S7",
            "source_v2": "S7", "source_ref": source_ref, "extraction_pass": "main",
            "payload": json.dumps(unit), "evidence_root_ids": json.dumps(roots),
            "envelope": json.dumps({"root_ids": roots, "lineage_root_ids": roots, "strength": "inferred"}),
            "project_candidates": "[]", "project_hint": None,
            "project_snapshot": json.dumps({"session_project": "P"}), "created_at": "2099-01-01T00:00:00"}


# 1 ── a cognition unit: the session's own tool output may retire an entry; third-party
#      or unknown-origin content may not

@pytest.mark.parametrize("kind", ["own", "web", "mcp", "unknown"])
def test_a_cognition_override_is_refused_only_for_third_party_or_unknown_origin(cdf_env, kind):
    from core.ingestion import overrides
    from core.ingestion.api import connect_rw
    from core.ingestion.pipeline_v2 import run_unit_v2
    connect_rw().close()
    path = _ddd(cdf_env)
    row = _row(_cognition(_ref()), _roots(kind))
    decision = run_unit_v2(row, cdf_env["workspace"])
    assert decision.decision == "write"
    vector = decision.version_vector
    if _EXPECT[kind] is None:
        assert vector.get("overrides") == [_ANCHOR] and not vector.get("override_refused")
    else:
        assert not vector.get("overrides")
        assert [r["reason"] for r in vector["override_refused"]] == [_EXPECT[kind]]
    # what the writer then does with the decision: retire exactly the admitted targets
    conn = connect_rw()
    try:
        conn.execute("INSERT INTO ingestion_inbox(id,idem_key,source,source_ref,lane,payload,payload_schema,"
                     "content_hash,envelope,project_snapshot,created_at,source_v2,extraction_pass) VALUES "
                     "(?,?,'S7','s','session',?,'v','h','{}','{}','2099-01-01T00:00:00','S7','main')",
                     (row["id"], row["id"], row["payload"]))
        conn.execute("INSERT INTO ingestion_units(unit_id,candidate_id,claim_group,decision,state,updated_at) "
                     "VALUES (?,?,'{}',?,'written','2099-01-01T00:00:00')",
                     (row["unit_id"], row["id"], decision.model_dump_json()))
        conn.commit()
        retired = overrides.apply(conn, row["unit_id"])
    finally:
        conn.close()
    text = path.read_text(encoding="utf-8")
    assert retired == (1 if _EXPECT[kind] is None else 0)
    assert ("live agent session" in text) is (_EXPECT[kind] is not None)


def test_the_accepted_residual_a_bash_fetch_counts_as_own_work(cdf_env):
    """Pins the residual overrides.py accepts by design: the origin follows the tool's name
    and a Read's path, a shell command is never parsed, so a Bash fetch (``gh issue view``)
    is the session's own work like its git and test output and may retire a CDF entry. A
    change to that boundary must change this test on purpose."""
    from core.ingestion.api import connect_rw
    from core.ingestion.pipeline_v2 import run_unit_v2
    connect_rw().close()
    _ddd(cdf_env)
    roots = [_tool_root("issue #12: the draft flips itself now", ("Bash", "gh issue view 12"))]
    decision = run_unit_v2(_row(_cognition(_ref()), roots), cdf_env["workspace"])
    assert decision.version_vector.get("overrides") == [_ANCHOR]


def test_a_mark_the_envelope_stored_is_never_read(cdf_env):
    """The origin is asked of the lineage on every read (``pipeline_v2._resolved``): an
    envelope that recorded ``cited_external: false`` at enqueue (an older rule's answer)
    changes nothing for a lineage whose origin cannot be told, nor ``true`` for own work."""
    from core.ingestion.api import connect_rw
    from core.ingestion.pipeline_v2 import run_unit_v2
    connect_rw().close()
    _ddd(cdf_env)
    for roots, stored, expect in ((["root-in-no-store"], False, "origin_unknown"),
                                  (_roots("own"), True, None)):
        row = _row(_cognition(_ref()), roots)
        envelope = json.loads(row["envelope"])
        envelope.update(cited_external=stored, read_external=stored)
        row["envelope"] = json.dumps(envelope)
        vector = run_unit_v2(row, cdf_env["workspace"]).version_vector
        if expect is None:
            assert vector.get("overrides") == [_ANCHOR] and not vector.get("override_refused")
        else:
            assert [r["reason"] for r in vector["override_refused"]] == [expect]


def test_check_refuses_by_origin_and_fails_closed(cdf_env):
    from core.ingestion import overrides
    from core.ingestion.api import connect_rw
    _ddd(cdf_env)
    conn = connect_rw()
    try:
        got = {origin: overrides.check(conn, workspace=cdf_env["workspace"], project="P", source="S7",
                                       declared=[_ref()], new_root_ids=(), cited_origin=origin, home="P")
               for origin in ("own", "third_party", "unknown")}
        default = overrides.check(conn, workspace=cdf_env["workspace"], project="P", source="S7",
                                  declared=[_ref()], new_root_ids=(), home="P")
    finally:
        conn.close()
    assert got["own"].targets == [_ANCHOR]
    assert [r["reason"] for r in got["third_party"].refused] == ["third_party"]
    assert not got["third_party"].targets
    assert [r["reason"] for r in got["unknown"].refused] == ["origin_unknown"]
    assert not got["unknown"].targets
    assert [r["reason"] for r in default.refused] == ["origin_unknown"]    # no answer: refused


# 2 ── an event retiring its own session's earlier event (check_session_own)

_EV_CAND = "cand-aaaaaaaaaaaaaaaaaaaaaaaa"
_EV_OLD = ("### 2026-10-31 Root cause found for the summary bug\n"
           "- what: The summary was cut at its cap.\n- impact: Rows lost.\n"
           f"<!-- cand:{_EV_CAND}.unit | event_key:k1 | source:S7 | event_kind:event -->\n")


@pytest.mark.parametrize("kind", ["own", "web", "unknown"])
def test_an_event_override_of_its_own_sessions_event_goes_by_origin(cdf_env, kind):
    from core.ingestion import pipeline_v2, relations_v2
    from core.ingestion.api import connect_rw
    from core.ingestion.contracts_v2 import EventUnit, route_unit
    (cdf_env["workspace"] / ".context" / "TIMELINE.md").write_text(
        "# Timeline\n\n## 2026-10\n\n" + _EV_OLD, encoding="utf-8")
    conn = connect_rw()
    try:
        conn.execute("INSERT INTO ingestion_inbox(id,idem_key,source,source_ref,lane,payload,payload_schema,"
                     "content_hash,envelope,project_snapshot,created_at,source_v2,extraction_pass,unit_kind) "
                     "VALUES (?,?,'S7','sess-1','session','{}','v','h','{}','{}','2026-10-31T00:00:00','S7',"
                     "'main','event')", (_EV_CAND, _EV_CAND))
        conn.commit()
    finally:
        conn.close()
    entry = next(e for e in relations_v2.timeline_entries(cdf_env["workspace"]) if "Root cause" in e.text)
    unit = EventUnit(when="2026-11-01", title="Summary bug fixed", what="The summary is no longer cut",
                     impact="rows whole", evidence=["event:input:x"], scope="project:P",
                     overrides=[entry.shown()])
    row = _row(unit.model_dump(mode="json"), _roots(kind), source_ref="sess-1")
    resolved = pipeline_v2._resolved(row)
    checked = pipeline_v2._check_overrides(unit, row, cdf_env["workspace"], route_unit(unit, "P"), "P",
                                           resolved, "P", basis="external")
    if _EXPECT[kind] is None:
        assert checked.targets == [entry.anchor] and not checked.refused
    else:
        assert not checked.targets and [r["reason"] for r in checked.refused] == [_EXPECT[kind]]


# 3 ── the overrides refused under the old rule are replayed once

def _written(conn, cid, roots, *, refused_reason="cited_external", decision_extra=None, in_force=True):
    """A unit written under the old rule: its override declaration refused for trust. Its own
    entry is in PROJECT.md unless *in_force* is False (the person withdrew it)."""
    row = _row(_cognition(_ref()), roots, cid=cid)
    if in_force:
        from config import get_swarmws
        path = Path(get_swarmws()) / "Projects/P/2-understanding/PROJECT.md"
        text = path.read_text(encoding="utf-8").replace(
            "\n## Open Items", f"- [decision] **The Release workflow publishes the draft itself ({cid})** "
            f"body <!-- cand:{cid}.unit -->\n\n## Open Items")
        path.write_text(text, encoding="utf-8")
    conn.execute("INSERT INTO ingestion_inbox(id,idem_key,source,source_ref,lane,payload,payload_schema,"
                 "content_hash,envelope,project_snapshot,created_at,source_v2,extraction_pass,unit_kind,"
                 "evidence_root_ids,project_hint) VALUES (?,?,'S7','s','session',?,'v','h',?,?,?,'S7','main',"
                 "'cognition',?,NULL)",
                 (cid, cid, row["payload"], row["envelope"], row["project_snapshot"], row["created_at"],
                  row["evidence_root_ids"]))
    vector = {"basis": "external", "override_refused": [{"ref": _ref(), "reason": refused_reason}]}
    vector.update(decision_extra or {})
    decision = {"unit_id": f"{cid}.unit", "decision": "write", "action": "add", "reason": "new",
                "version_vector": vector,
                "destination": {"store": "DDD", "relative_path": "Projects/P/2-understanding/PROJECT.md",
                                "section": "Recent Decisions", "project": "P", "injectable": True}}
    conn.execute("INSERT INTO ingestion_units(unit_id,candidate_id,claim_group,decision,destination,project,"
                 "state,updated_at) VALUES (?,?,'{}',?,?,'P','written','2099-01-01T00:00:00')",
                 (f"{cid}.unit", cid, json.dumps(decision), json.dumps(decision["destination"])))
    conn.commit()
    return f"{cid}.unit"


def _vector(conn, unit_id):
    return json.loads(conn.execute("SELECT decision FROM ingestion_units WHERE unit_id=?",
                                   (unit_id,)).fetchone()[0])["version_vector"]


def test_replay_retires_an_own_work_override_once_and_dry_run_writes_nothing(cdf_env):
    from core.ingestion import override_replay, overrides
    from core.ingestion.api import connect_rw
    path = _ddd(cdf_env)
    conn = connect_rw()
    try:
        own = _written(conn, "cand-own", _roots("own"))
        before = _vector(conn, own)
        dry = override_replay.replay(conn, cdf_env["workspace"], dry_run=True)
        assert [(p["unit_id"], p["retire"]) for p in dry] == [(own, [_ANCHOR])]
        assert _vector(conn, own) == before                       # the dry run wrote nothing
        assert "live agent session" in path.read_text(encoding="utf-8")
        assert conn.execute("SELECT COUNT(*) FROM ingestion_events").fetchone()[0] == 0

        live = override_replay.replay(conn, cdf_env["workspace"])
        assert [(p["unit_id"], p["retire"]) for p in live] == [(own, [_ANCHOR])]
        vector = _vector(conn, own)
        assert vector["overrides"] == [_ANCHOR]
        assert not vector.get("override_refused")
        assert vector[override_replay.REPLAYED_KEY]
        assert "live agent session" not in path.read_text(encoding="utf-8")
        applied = conn.execute("SELECT COUNT(*) FROM ingestion_events WHERE kind=?",
                               (overrides.APPLIED_EVENT,)).fetchone()[0]
        assert applied == 1
        assert override_replay.replay(conn, cdf_env["workspace"]) == []    # once only
    finally:
        conn.close()


def test_replay_keeps_a_third_party_refusal_with_its_new_reason(cdf_env):
    from core.ingestion import override_replay
    from core.ingestion.api import connect_rw
    path = _ddd(cdf_env)
    conn = connect_rw()
    try:
        web = _written(conn, "cand-web", _roots("web"))
        other = _written(conn, "cand-src", _roots("own"), refused_reason="not_found")   # not replayed
        plan = override_replay.replay(conn, cdf_env["workspace"])
        vector = _vector(conn, web)
        untouched = _vector(conn, other)
        assert override_replay.replay(conn, cdf_env["workspace"]) == []
    finally:
        conn.close()
    assert [(p["unit_id"], p["retire"]) for p in plan] == [(web, [])]
    assert [r["reason"] for r in vector["override_refused"]] == ["third_party"]
    assert not vector.get("overrides") and vector[override_replay.REPLAYED_KEY]
    assert override_replay.REPLAYED_KEY not in untouched
    assert "live agent session" in path.read_text(encoding="utf-8")


def test_replay_retires_nothing_for_a_unit_no_longer_in_force(cdf_env):
    """The person withdrew the newer entry and kept the old one: the replay must not take
    the old one out too."""
    from core.ingestion import override_replay
    from core.ingestion.api import connect_rw
    path = _ddd(cdf_env)
    conn = connect_rw()
    try:
        gone = _written(conn, "cand-gone", _roots("own"), in_force=False)
        plan = override_replay.replay(conn, cdf_env["workspace"])
        vector = _vector(conn, gone)
    finally:
        conn.close()
    assert [(p["unit_id"], p["retire"]) for p in plan] == [(gone, [])]
    assert [r["reason"] for r in vector["override_refused"]] == ["unit_not_in_force"]
    assert vector[override_replay.REPLAYED_KEY]
    assert "live agent session" in path.read_text(encoding="utf-8")


def test_a_destination_that_could_not_be_read_is_judged_again(cdf_env, monkeypatch):
    """A read error on the unit's own file is not proof the unit left it."""
    from core.ingestion import override_replay, units
    from core.ingestion.api import connect_rw
    path = _ddd(cdf_env)
    real = units.parse_units
    conn = connect_rw()
    try:
        own = _written(conn, "cand-own", _roots("own"))
        monkeypatch.setattr(units, "parse_units", lambda *a, **k: (_ for _ in ()).throw(OSError("busy")))
        first = override_replay.replay(conn, cdf_env["workspace"])
        vector = _vector(conn, own)
        monkeypatch.setattr(units, "parse_units", real)
        second = override_replay.replay(conn, cdf_env["workspace"])
    finally:
        conn.close()
    assert first[0]["final"] is False and override_replay.REPLAYED_KEY not in vector
    assert [r["reason"] for r in first[0]["refused"]] == ["store_unreadable"]
    assert second[0]["retire"] == [_ANCHOR]
    assert "live agent session" not in path.read_text(encoding="utf-8")


def test_an_origin_that_could_not_be_told_is_judged_again_until_max_tries(cdf_env, monkeypatch):
    """A busy store reads as an unknown origin: that is not a final answer."""
    from core.ingestion import override_replay, provenance
    from core.ingestion.api import connect_rw
    path = _ddd(cdf_env)
    real = provenance.lineage_third_party
    conn = connect_rw()
    try:
        own = _written(conn, "cand-own", _roots("own"))
        unknown_roots = _roots("own")
        other = _written(conn, "cand-unk", unknown_roots)
        monkeypatch.setattr(provenance, "lineage_third_party", lambda *a, **k: None)   # store busy
        first = override_replay.replay(conn, cdf_env["workspace"])
        assert [p["final"] for p in first] == [False, False]
        vector = _vector(conn, own)
        assert vector[override_replay.TRIES_KEY] == 1 and override_replay.REPLAYED_KEY not in vector
        assert [r["reason"] for r in vector["override_refused"]] == ["cited_external"]   # kept
        monkeypatch.setattr(provenance, "lineage_third_party", real)                   # store back
        conn.execute("UPDATE ingestion_units SET decision=REPLACE(decision, ?, ?) WHERE unit_id=?",
                     ('"override_replay_tries": 1', f'"override_replay_tries": {override_replay.MAX_TRIES - 1}',
                      other))
        conn.commit()
        monkeypatch.setattr(provenance, "lineage_third_party",
                            lambda ids, **k: None if set(ids) == set(unknown_roots) else real(ids, **k))
        second = override_replay.replay(conn, cdf_env["workspace"])
        other_vector = _vector(conn, other)
    finally:
        conn.close()
    by_unit = {p["unit_id"]: p for p in second}
    assert by_unit[own]["retire"] == [_ANCHOR] and by_unit[own]["final"]
    assert "live agent session" not in path.read_text(encoding="utf-8")
    assert by_unit[other]["final"] is True                  # its tries are spent: refused for good
    assert [r["reason"] for r in by_unit[other]["refused"]] == ["origin_unknown"]
    assert override_replay.REPLAYED_KEY in other_vector
    assert [r["reason"] for r in other_vector["override_refused"]] == ["origin_unknown"]


def test_a_pass_judges_at_most_its_limit(cdf_env):
    from core.ingestion import override_replay
    from core.ingestion.api import connect_rw
    _ddd(cdf_env)
    conn = connect_rw()
    try:
        _written(conn, "cand-a", _roots("web"))
        _written(conn, "cand-b", _roots("web"))
        first = override_replay.replay(conn, cdf_env["workspace"], limit=1)
        second = override_replay.replay(conn, cdf_env["workspace"], limit=1)
        third = override_replay.replay(conn, cdf_env["workspace"], limit=1)
    finally:
        conn.close()
    assert len(first) == len(second) == 1 and first[0]["unit_id"] != second[0]["unit_id"]
    assert third == []


def test_replay_asks_the_user_check_for_a_target_resting_on_the_persons_words(cdf_env, monkeypatch):
    from core.ingestion import override_replay, pipeline_v2, user_check
    from core.ingestion.api import connect_rw
    path = _ddd(cdf_env)
    asked = []
    monkeypatch.setattr(pipeline_v2, "_user_texts", lambda unit, row: ["publish it from the workflow"])
    monkeypatch.setattr(user_check, "grounds",
                        lambda claim, texts, **_: asked.append(claim) or user_check.Verdict(False, "not about it"))
    conn = connect_rw()
    try:
        conn.execute("INSERT INTO unit_basis(unit_id,basis,recorded_at) VALUES (?,?,?)",
                     (f"{_CAND}.unit", "user", "2026-01-01T00:00:00"))
        conn.commit()
        unit = _written(conn, "cand-user", _roots("own"), decision_extra={"basis": "user"})
        dry = override_replay.replay(conn, cdf_env["workspace"], dry_run=True)
        assert asked == [] and dry[0]["ask_user"] == [_ANCHOR]       # the dry run asks no model
        live = override_replay.replay(conn, cdf_env["workspace"])
        vector = _vector(conn, unit)
    finally:
        conn.close()
    assert len(asked) == 1
    assert live[0]["retire"] == [] and not vector.get("overrides")
    assert [r["reason"] for r in vector["override_refused"]] == ["user_check"]
    assert "live agent session" in path.read_text(encoding="utf-8")


def test_the_daily_maintenance_runs_the_replay(cdf_env, monkeypatch):
    from core.ingestion import override_replay, worker
    from core.ingestion.api import connect_rw
    seen = []
    monkeypatch.setattr(override_replay, "replay", lambda conn, root, **kw: seen.append(root) or [])
    w = worker.IngestionWorker.__new__(worker.IngestionWorker)
    w.workspace_root = cdf_env["workspace"]
    conn = connect_rw()
    try:
        w._maintain(conn)
    finally:
        conn.close()
    assert seen == [cdf_env["workspace"]]


def test_dry_run_entry_point_prints_and_writes_nothing(cdf_env, capsys):
    from core.ingestion import override_replay
    from core.ingestion.api import connect_rw
    _ddd(cdf_env)
    conn = connect_rw()
    try:
        own = _written(conn, "cand-own", _roots("own"))
        before = _vector(conn, own)
    finally:
        conn.close()
    assert override_replay.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert own in out and _ANCHOR in out
    conn = connect_rw()
    try:
        assert _vector(conn, own) == before
    finally:
        conn.close()


# 4 ── C11: the share of declared overrides refused for provenance

_NOW = datetime(2099, 1, 2, tzinfo=timezone.utc)


def _declared(conn, cid, *, admitted=0, refused=()):
    vector = {"overrides": [f"a#{cid}#{i}" for i in range(admitted)],
              "override_refused": [{"ref": f"r{i}", "reason": r} for i, r in enumerate(refused)]}
    created = (_NOW - timedelta(days=1)).isoformat()
    conn.execute("INSERT INTO ingestion_inbox(id,idem_key,source,source_ref,lane,payload,payload_schema,"
                 "content_hash,envelope,project_snapshot,created_at,source_v2) VALUES "
                 "(?,?,'S7','s','session','{}','v','h','{}','{}',?,'S7')", (cid, cid, created))
    conn.execute("INSERT INTO ingestion_units(unit_id,candidate_id,claim_group,decision,state,updated_at) "
                 "VALUES (?,?,'{}',?,'written',?)",
                 (f"{cid}.unit", cid, json.dumps({"version_vector": vector}), created))
    conn.commit()


def _c11(cdf_env):
    from core.ingestion import health
    ro = health._ingestion_ro()
    try:
        return next(c for c in health.run_checks(ro, None, cdf_env["workspace"], _NOW) if c["id"] == "C11")
    finally:
        ro.close()


def test_c11_has_no_data_passes_when_healthy_and_fails_when_most_are_refused_for_provenance(cdf_env):
    from core.ingestion import health
    from core.ingestion.api import connect_rw
    assert "C11" in health.CHECK_IDS and "C11" in health.CHECK_NAMES
    conn = connect_rw()
    try:
        assert _c11(cdf_env)["status"] == "no_data"
        for i in range(8):
            _declared(conn, f"ok{i}", admitted=1)
        _declared(conn, "web", refused=["third_party"])
        _declared(conn, "nf", refused=["not_found", "older_than_existing"])   # not provenance
        healthy = _c11(cdf_env)
        for i in range(12):
            _declared(conn, f"bad{i}", refused=["origin_unknown" if i % 2 else "cited_external"])
        broken = _c11(cdf_env)
    finally:
        conn.close()
    assert healthy["status"] == "pass"
    assert healthy["value"] == {"declared": 11, "refused_provenance": 1, "unchecked": 0}
    assert broken["status"] == "fail"
    assert broken["value"] == {"declared": 23, "refused_provenance": 13, "unchecked": 0}
