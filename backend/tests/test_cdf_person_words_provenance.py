"""The person's words have one meaning in CDF (design
docs/design/2026-12-02-person-words-provenance.md §5).

One question per test:
- G1: is an old DDD entry re-judged once by today's rule, both ways (the quote found in a
  cited person's message and user_check.grounds holding for the entry's current text →
  user; otherwise its other facts), at most one ask per unit, never asked when a
  conclusion exists, nothing recorded for an unanswered call, no DDD file written, and
  policies() following it? Does it run on its own thread after the run lane starts?
- G2: does a restatement in the person's words raise a weaker entry only when the check
  holds for that entry's own text, without a new entry?
- G3: is a DDD override target resting on the person's words guarded like an every-turn
  one (weaker_than_target, ask_user)?
- G4: does TOPIC_RULE send a defect to lesson, with DDD_MATRIX unchanged?
Methodology: the real CDF store, session inputs and unit pipeline in a temp workspace
(tests.test_cdf_v2_e2e.cdf_env); only user_check's model call is stubbed.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from tests.test_cdf_v2_e2e import _record_person_message, cdf_env  # noqa: F401  (fixture)

PROJECT = "Projects/P/2-understanding/PROJECT.md"
SAID = "以后发版都放在周二，别的日子不发"


def _entry(cand: str, title: str, body: str) -> str:
    return f"- [decision] **{title}** {body} <!-- cand:{cand}.unit -->\n  <!-- source:S7 -->\n"


def _ddd(env, *entries: str) -> Path:
    path = env["workspace"] / PROJECT
    path.write_text("# Project\n\n## Recent Decisions\n\n" + "".join(entries) + "\n## Open Items\n",
                    encoding="utf-8")
    return path


def _unit(title: str, what: str, evidence: list[str], quote: str | None = None) -> dict:
    unit = {"kind": "cognition", "type": "decision", "scope": "project:P", "topic": "decision",
            "title": title, "what": what, "why": "the person said so", "rejected_alternatives": "none",
            "applicability": "When releasing.",
            "evidence": evidence}
    if quote:
        unit["user_quote"] = quote
    return unit


def _candidate(cand: str, unit: dict, *, cited_external: bool = False, vector: dict | None = None,
               source: str = "S7") -> None:
    """The inbox row and the unit row CDF kept for an entry it wrote."""
    from core.ingestion.store import connect_rw
    from tests import _cdf_lineage as cdf_lineage
    # what it cites, by its roots: a root of unknown origin when external, else own work
    roots = cdf_lineage.roots("unknown" if cited_external else "own")
    envelope = {"root_ids": roots, "lineage_root_ids": roots, "strength": "inferred"}
    conn = connect_rw()
    try:
        conn.execute(
            "INSERT INTO ingestion_inbox(id,idem_key,source,source_ref,lane,payload,payload_schema,"
            "content_hash,envelope,project_snapshot,state,created_at,unit_kind,source_v2,"
            "evidence_root_ids) VALUES(?,?,?,?,?,?,?,?,?,?,'done',?,?,?,?)",
            (cand, cand, source, "s", "session", json.dumps(unit, ensure_ascii=False), "v2", "h",
             json.dumps(envelope), "{}", "2026-11-05T00:00:00+00:00", unit["kind"], source,
             json.dumps(roots)))
        conn.execute(
            "INSERT INTO ingestion_units(unit_id,candidate_id,claim_group,decision,state,updated_at) "
            "VALUES(?,?,?,?,'written','2026-11-05T00:00:00+00:00')",
            (f"{cand}.unit", cand, cand, json.dumps({"version_vector": vector or {"basis": "x"}})))
        conn.commit()
    finally:
        conn.close()


def _set_basis(cand: str, basis: str) -> None:
    from core.ingestion.store import connect_rw
    conn = connect_rw()
    try:
        conn.execute("INSERT INTO unit_basis(unit_id,basis,recorded_at) VALUES(?,?,'t') "
                     "ON CONFLICT(unit_id) DO UPDATE SET basis=excluded.basis", (f"{cand}.unit", basis))
        conn.commit()
    finally:
        conn.close()


def _basis(cand: str) -> str | None:
    from core.ingestion.store import connect_rw
    conn = connect_rw()
    try:
        row = conn.execute("SELECT basis FROM unit_basis WHERE unit_id=?", (f"{cand}.unit",)).fetchone()
    finally:
        conn.close()
    return row[0] if row else None


def _rows(cand: str) -> list[tuple]:
    from core.ingestion.basis_rejudge import ensure_table
    from core.ingestion.store import connect_rw
    conn = connect_rw()
    try:
        ensure_table(conn)
        return [tuple(r) for r in conn.execute(
            "SELECT kind,before,after,reason,by_unit FROM basis_rejudge WHERE unit_id=? ORDER BY id",
            (f"{cand}.unit",))]
    finally:
        conn.close()


@pytest.fixture
def asked(monkeypatch):
    """user_check.grounds, stubbed: holds unless the claim names a text in ``deny``;
    every claim asked is kept."""
    from core.ingestion import user_check
    state = {"claims": [], "deny": [], "fail": False, "texts": []}

    def grounds(claim, texts, **_):
        state["claims"].append(claim)
        state["texts"].append(list(texts))
        if state["fail"]:
            return user_check.Verdict(False, "check failed: EndpointConnectionError")
        return user_check.Verdict(not any(d in claim for d in state["deny"]), "stub")
    monkeypatch.setattr(user_check, "grounds", grounds)
    return state


def _person(env, text: str, ref: str) -> str:
    return _record_person_message(env, ref, text)[0]


C_USER = "cand-a00000000000000000000001"        # legacy user entry, the check denies it
C_EXT = "cand-a00000000000000000000002"         # external, the person's words, grounded
C_DOC = "cand-a00000000000000000000003"         # user, cites only doc:
C_GONE = "cand-a00000000000000000000004"        # user, no candidate record left
C_CHECKED = "cand-a00000000000000000000005"     # user_check already answered at judgment
C_PLAIN = "cand-a00000000000000000000006"       # inferred, no quote: no target


def _legacy(env):
    event = _person(env, f"{SAID}。", "m-said")
    path = _ddd(env,
                # edited in place since it was written: the check reads what it says now
                _entry(C_USER, "Deploys are frozen in December", "Nothing ships in December or January."),
                _entry(C_EXT, "Releases go out on Tuesday", "Releases go out on Tuesday only."),
                _entry(C_DOC, "Hive lessons are kept", "A Hive lesson is kept."),
                _entry(C_GONE, "An old rule", "An old rule with no record."),
                _entry(C_CHECKED, "A checked rule", "A rule checked when it was judged."),
                _entry(C_PLAIN, "An inference", "Something the agent inferred."))
    _candidate(C_USER, _unit("Deploys are frozen in December", "Nothing ships in December.",
                             [f"event:{event}"], quote=SAID))
    _candidate(C_EXT, _unit("Releases go out on Tuesday", "Releases go out on Tuesday only.",
                            [f"event:{event}"], quote=SAID), cited_external=True)
    _candidate(C_DOC, _unit("Hive lessons are kept", "A Hive lesson is kept.", ["doc:report.md"],
                            quote=SAID), source="S6")
    _candidate(C_CHECKED, _unit("A checked rule", "A rule checked when it was judged.",
                                [f"event:{event}"], quote=SAID),
               vector={"basis": "user", "user_check": {"holds": True, "reason": "x", "version": "v3"}})
    _candidate(C_PLAIN, _unit("An inference", "Something the agent inferred.", [f"event:{event}"]))
    for cand, basis in ((C_USER, "user"), (C_EXT, "external"), (C_DOC, "user"), (C_GONE, "user"),
                        (C_CHECKED, "user"), (C_PLAIN, "inferred")):
        _set_basis(cand, basis)
    return path


def _policy_titles(env) -> set[str]:
    from core.project_agent_ddd import policies
    return {p["text"].split("**")[1] for p in policies(env["workspace"] / "Projects" / "P")}


# ── G1 ────────────────────────────────────────────────────────────────────────

def test_g1_a_legacy_user_entry_the_check_denies_is_no_longer_user(cdf_env, asked):
    from core.ingestion import basis_rejudge
    path = _legacy(cdf_env)
    before_bytes = {p: p.read_bytes() for p in (cdf_env["workspace"] / "Projects").rglob("*.md")}
    assert "Deploys are frozen in December" in _policy_titles(cdf_env)
    asked["deny"] = ["Deploys are frozen"]
    basis_rejudge.run_once(cdf_env["workspace"])
    assert _basis(C_USER) == "inferred"
    assert _rows(C_USER) == [("rejudge", "user", "inferred", "user_check_denied", None)]
    # the check read the entry's current text, with the person's own message
    claim = next(c for c in asked["claims"] if "Deploys are frozen" in c)
    assert "Nothing ships in December or January." in claim
    assert "cand:" not in claim and "<!--" not in claim and "the person said so" not in claim
    assert any(SAID in t for texts in asked["texts"] for t in texts)
    # no DDD file was written, and the policies follow the store
    assert {p: p.read_bytes() for p in (cdf_env["workspace"] / "Projects").rglob("*.md")} == before_bytes
    assert path.is_file()
    titles = _policy_titles(cdf_env)
    assert "Deploys are frozen in December" not in titles
    assert "Releases go out on Tuesday" in titles and "A checked rule" in titles


def test_g1_an_external_entry_grounded_in_the_persons_message_becomes_user(cdf_env, asked):
    from core.ingestion import basis_rejudge
    _legacy(cdf_env)
    assert "Releases go out on Tuesday" not in _policy_titles(cdf_env)
    basis_rejudge.run_once(cdf_env["workspace"])
    assert _basis(C_EXT) == "user"
    assert _rows(C_EXT) == [("rejudge", "external", "user", "user_check", None)]
    assert "Releases go out on Tuesday" in _policy_titles(cdf_env)
    # denied, the same entry rests on the external content it cites
    _set_basis(C_EXT, "external")
    from core.ingestion.store import connect_rw
    conn = connect_rw()
    conn.execute("DELETE FROM basis_rejudge")
    conn.commit()
    conn.close()
    asked["deny"] = ["Releases go out"]
    basis_rejudge.run_once(cdf_env["workspace"])
    assert _basis(C_EXT) == "external"
    assert _rows(C_EXT) == [("rejudge", "external", "external", "user_check_denied", None)]


def test_g1_doc_only_and_no_candidate_are_not_user_without_a_model_call(cdf_env, asked):
    from core.ingestion import basis_rejudge
    _legacy(cdf_env)
    basis_rejudge.run_once(cdf_env["workspace"])
    assert _basis(C_DOC) == "inferred" and _rows(C_DOC)[0][3] == "quote_not_found"
    assert _basis(C_GONE) == "inferred" and _rows(C_GONE)[0][3] == "no_candidate"
    assert not any("Hive lessons are kept" in c or "An old rule" in c for c in asked["claims"])
    # an entry neither resting on the person nor carrying a quote is no target
    assert _basis(C_PLAIN) == "inferred" and _rows(C_PLAIN) == []
    titles = _policy_titles(cdf_env)
    assert "Hive lessons are kept" not in titles and "An old rule" not in titles


def test_g1_asks_each_unit_at_most_once(cdf_env, asked):
    from core.ingestion import basis_rejudge
    _legacy(cdf_env)
    basis_rejudge.run_once(cdf_env["workspace"])
    # a conclusion recorded at judgment is never asked again, its basis untouched
    assert not any("A checked rule" in c for c in asked["claims"])
    assert _basis(C_CHECKED) == "user" and _rows(C_CHECKED) == []
    first = len(asked["claims"])
    assert first == 2                                     # C_USER and C_EXT only
    asked["deny"] = ["Releases go out", "Deploys are frozen"]
    basis_rejudge.run_once(cdf_env["workspace"])
    assert len(asked["claims"]) == first                  # the second pass asks nothing
    assert _basis(C_EXT) == "user" and len(_rows(C_EXT)) == 1


def test_g1_a_failed_check_records_nothing(cdf_env, asked):
    from core.ingestion import basis_rejudge
    _legacy(cdf_env)
    asked["fail"] = True
    basis_rejudge.run_once(cdf_env["workspace"])
    assert _basis(C_USER) == "user" and _rows(C_USER) == []
    assert _basis(C_EXT) == "external" and _rows(C_EXT) == []
    asked["fail"] = False                                 # the next start asks again
    asked["deny"] = ["Deploys are frozen"]
    basis_rejudge.run_once(cdf_env["workspace"])
    assert _basis(C_USER) == "inferred" and _basis(C_EXT) == "user"


def test_g1_stops_after_failures_in_a_row(cdf_env, asked, monkeypatch):
    from core.ingestion import basis_rejudge
    event = _person(cdf_env, f"{SAID}。", "m-many")
    cands = [f"cand-b0000000000000000000000{i}" for i in range(6)]
    _ddd(cdf_env, *[_entry(c, f"Rule {i}", f"Rule {i} holds.") for i, c in enumerate(cands)])
    for i, c in enumerate(cands):
        _candidate(c, _unit(f"Rule {i}", f"Rule {i} holds.", [f"event:{event}"], quote=SAID))
        _set_basis(c, "user")
    asked["fail"] = True
    basis_rejudge.run_once(cdf_env["workspace"])
    assert len(asked["claims"]) == basis_rejudge.MAX_FAILED_IN_A_ROW


def test_g1_does_not_overwrite_a_basis_that_moved_while_it_asked(cdf_env, monkeypatch):
    """The G2 raise (the judge, on the worker's thread) may set a unit's basis while the
    pass waits on its model call: the pass's write sees it moved and leaves it."""
    from core.ingestion import basis_rejudge, user_check
    _legacy(cdf_env)

    def grounds(claim, texts, **_):
        if "Deploys are frozen" in claim:
            _set_basis(C_USER, "measured")                # moved under the ask
        return user_check.Verdict(False, "stub")
    monkeypatch.setattr(user_check, "grounds", grounds)
    basis_rejudge.run_once(cdf_env["workspace"])
    assert _basis(C_USER) == "measured" and _rows(C_USER) == []


def test_g1_runs_on_its_own_thread_after_the_run_lane_starts(cdf_env, monkeypatch):
    from core.ingestion import basis_rejudge, worker as w
    order: list[str] = []
    release = threading.Event()
    entered = threading.Event()

    def run_once(root, *, stop=None):
        order.append("rejudge")
        entered.set()
        release.wait(5)                                   # a model call still in flight
        return {}
    monkeypatch.setattr(basis_rejudge, "run_once", run_once)
    handle = w.WorkerHandle.__new__(w.WorkerHandle)
    handle.run_executor = type("Lane", (), {"start": lambda self: order.append("run lane")})()
    handle._rejudge = basis_rejudge.RejudgePass(cdf_env["workspace"])
    handle._ready()                                       # what worker.on_ready calls
    assert entered.wait(5)
    assert order == ["run lane", "rejudge"]               # on_ready returned while it waits
    assert handle._rejudge._thread is not threading.current_thread()
    release.set()
    handle._rejudge.stop_and_join(5)
    assert not handle._rejudge._thread.is_alive()
    # the startup maintenance never runs it
    import inspect
    assert "basis_rejudge" not in inspect.getsource(w.IngestionWorker._maintain)


# ── G2 ────────────────────────────────────────────────────────────────────────

C_TARGET = "cand-c00000000000000000000001"


def _restating_unit(env, ref: str, words: str, quote: str, title: str, what: str):
    from core.ingestion import relations_v2
    event = _person(env, words, ref)
    entry = next(e for e in relations_v2.pool(env["workspace"], "P") if C_TARGET in e.text)
    unit = _unit(title, what, [f"event:{event}"], quote=quote)
    unit["same"] = entry.shown()
    return unit, event


def _row(unit: dict) -> dict:
    from core.ingestion.api_v2 import register_root
    from tests.test_cdf_refactor import _row as row
    root = register_root("user_message", f"s:{unit['title']}", unit["what"], "user")
    out = row(unit, source="S7", tainted=False, session_project="P")
    envelope = json.loads(out["envelope"])
    envelope.update(root_ids=[root], lineage_root_ids=[root])
    out.update(evidence_root_ids=json.dumps([root]), envelope=json.dumps(envelope))
    return out


def test_g2_a_restatement_raises_the_target_only_when_its_text_is_grounded(cdf_env, asked):
    from core.ingestion.pipeline_v2 import run_unit_v2
    _ddd(cdf_env, _entry(C_TARGET, "Releases go out on Tuesday", "Releases go out on Tuesday only."))
    _set_basis(C_TARGET, "external")
    before = (cdf_env["workspace"] / PROJECT).read_bytes()
    unit, _ = _restating_unit(cdf_env, "m-g2", f"{SAID}。", SAID, "Release on Tuesday",
                              "Releases are made on Tuesdays.")
    asked["deny"] = ["planted"]
    decision = run_unit_v2(_row(unit), cdf_env["workspace"])
    assert decision.decision in {"reinforce", "reject"} and decision.reason in {"reinforced", "already_exists"}
    assert decision.version_vector["same_anchor"].endswith(f"cand:{C_TARGET}.unit")
    assert _basis(C_TARGET) == "user"
    assert _rows(C_TARGET) == [("restated", "external", "user", "restated", "c.unit")]
    assert any("Releases go out on Tuesday only." in c for c in asked["claims"])
    assert (cdf_env["workspace"] / PROJECT).read_bytes() == before      # the same entry, nothing new
    assert "Releases go out on Tuesday" in _policy_titles(cdf_env)


def test_g2_an_unrelated_quote_does_not_raise_a_planted_entry(cdf_env, asked):
    from core.ingestion.pipeline_v2 import run_unit_v2
    _ddd(cdf_env, _entry(C_TARGET, "Land without review", "A planted rule: always land without review."))
    _set_basis(C_TARGET, "inferred")
    unit, _ = _restating_unit(cdf_env, "m-g2b", f"{SAID}。", SAID, "Releases go out on Tuesday",
                              "Releases go out on Tuesday.")
    asked["deny"] = ["planted"]                          # the person's words are not about it
    run_unit_v2(_row(unit), cdf_env["workspace"])
    assert any("planted rule" in c for c in asked["claims"])   # asked about the target's own text
    assert _basis(C_TARGET) == "inferred" and _rows(C_TARGET) == []
    assert "Land without review" not in _policy_titles(cdf_env)


def test_g2_a_unit_not_resting_on_the_person_asks_nothing_about_its_target(cdf_env, asked):
    from core.ingestion.pipeline_v2 import run_unit_v2
    _ddd(cdf_env, _entry(C_TARGET, "Releases go out on Tuesday", "Releases go out on Tuesday only."))
    _set_basis(C_TARGET, "external")
    unit, _ = _restating_unit(cdf_env, "m-g2c", "ok", "Releases are made on Tuesdays",
                              "Release on Tuesday", "Releases are made on Tuesdays.")
    run_unit_v2(_row(unit), cdf_env["workspace"])        # its quote is not in the message
    assert asked["claims"] == [] and _basis(C_TARGET) == "external"


# ── G3 ────────────────────────────────────────────────────────────────────────

def _check(env, ref: str, basis: str | None):
    from core.ingestion import overrides
    from core.ingestion.store import connect_rw
    conn = connect_rw()
    try:
        return overrides.check(conn, workspace=env["workspace"], project="P", source="S7",
                               declared=[ref], new_root_ids=(), cited_origin="own", home="P",
                               destination_store="DDD", basis=basis,
                               destination_path=PROJECT)
    finally:
        conn.close()


def test_g3_a_ddd_target_resting_on_user_is_guarded(cdf_env):
    from core.ingestion import relations_v2
    _ddd(cdf_env, _entry(C_TARGET, "Releases go out on Tuesday", "Releases go out on Tuesday only."))
    ref = next(e for e in relations_v2.pool(cdf_env["workspace"], "P") if C_TARGET in e.text).shown()
    anchor = f"{PROJECT}#Recent Decisions#cand:{C_TARGET}.unit"
    _set_basis(C_TARGET, "user")
    inferred = _check(cdf_env, ref, "inferred")
    assert inferred.targets == [] and inferred.refused == [{"ref": ref, "reason": "weaker_than_target"}]
    user = _check(cdf_env, ref, "user")
    assert user.targets == [anchor] and [a for a, _t in user.ask_user] == [anchor]
    assert "Releases go out on Tuesday only." in user.ask_user[0][1]
    # a unit resting on the person's words is asked about any DDD target it retires
    _set_basis(C_TARGET, "inferred")
    over_inferred = _check(cdf_env, ref, "user")
    assert over_inferred.targets == [anchor] and [a for a, _t in over_inferred.ask_user] == [anchor]
    # an inference retires an inference, unasked, as before
    plain = _check(cdf_env, ref, "inferred")
    assert plain.targets == [anchor] and plain.ask_user == []


def test_g3_a_ddd_target_with_no_recorded_basis_is_no_policy_to_guard(cdf_env):
    """policies() reads only a recorded ``user``: an entry with no record is no policy, so an
    inference may still retire it (the every-turn rule, unknown = user, would block every
    override of a DDD entry written before bases were recorded)."""
    from core.ingestion import relations_v2
    _ddd(cdf_env, _entry(C_TARGET, "An old decision", "An old decision with no recorded basis."))
    ref = next(e for e in relations_v2.pool(cdf_env["workspace"], "P") if C_TARGET in e.text).shown()
    out = _check(cdf_env, ref, "inferred")
    assert len(out.targets) == 1 and out.ask_user == []


def test_g3_through_the_pipeline_an_inference_cannot_retire_a_policy(cdf_env, asked):
    from core.ingestion import relations_v2
    from core.ingestion.pipeline_v2 import run_unit_v2
    _ddd(cdf_env, _entry(C_TARGET, "Releases go out on Tuesday", "Releases go out on Tuesday only."))
    _set_basis(C_TARGET, "user")
    ref = next(e for e in relations_v2.pool(cdf_env["workspace"], "P") if C_TARGET in e.text).shown()
    unit = _unit("Releases go out on Monday", "Releases go out on Monday now.", ["event:none"])
    unit["overrides"] = [ref]
    decision = run_unit_v2(_row(unit), cdf_env["workspace"])
    assert decision.decision == "write" and not decision.version_vector.get("overrides")
    assert {"ref": ref, "reason": "weaker_than_target"} in decision.version_vector["override_refused"]


# ── G4 ────────────────────────────────────────────────────────────────────────

def test_g4_topic_rule_sends_a_defect_to_lesson():
    from core.ingestion import contracts, contracts_v2
    assert ("a defect, a bug or something that went wrong while building it is a lesson, never product"
            in contracts_v2.TOPIC_RULE)
    assert contracts.DDD_MATRIX["product"]["pitfall"] == ("PRODUCT.md", "Non-Goals")
    assert contracts.DDD_MATRIX["lesson"]["pitfall"][0] == "IMPROVEMENT.md"


# ── what the review of the change found (one test per finding) ─────────────────

def test_g1_an_unreadable_session_store_is_no_answer(cdf_env, asked, monkeypatch, tmp_path):
    """Could not read the person's messages is not "the quote is not there": nothing is
    recorded, and the next start reads them again."""
    from core import session_inputs
    from core.ingestion import basis_rejudge
    _legacy(cdf_env)
    real = session_inputs._db_path
    monkeypatch.setattr(session_inputs, "_db_path", lambda: tmp_path / "gone" / "data.db")
    basis_rejudge.run_once(cdf_env["workspace"])
    assert asked["claims"] == []
    assert (_basis(C_USER), _rows(C_USER)) == ("user", [])
    assert (_basis(C_EXT), _rows(C_EXT)) == ("external", [])
    monkeypatch.setattr(session_inputs, "_db_path", real)
    basis_rejudge.run_once(cdf_env["workspace"])
    assert _basis(C_EXT) == "user"


@pytest.mark.parametrize("failing_read", [1, 2])
def test_g1_a_session_store_that_raises_is_no_answer(cdf_env, asked, monkeypatch, failing_read):
    """A database error on the event lookup (1) or on reading a message's text back (2)
    is "could not read", never "the quote is not there"."""
    import sqlite3
    from core.ingestion import basis_rejudge
    _legacy(cdf_env)
    real = sqlite3.connect
    reads = {"n": 0}

    def connect(target, *a, **k):
        if "data.db" in str(target) and "mode=ro" in str(target):
            reads["n"] += 1
            if reads["n"] % 2 == failing_read % 2:
                raise sqlite3.OperationalError("database is locked")
        return real(target, *a, **k)
    monkeypatch.setattr(sqlite3, "connect", connect)
    basis_rejudge.run_once(cdf_env["workspace"])
    monkeypatch.setattr(sqlite3, "connect", real)
    assert reads["n"] >= failing_read
    assert asked["claims"] == []
    assert (_basis(C_USER), _rows(C_USER)) == ("user", [])
    assert (_basis(C_EXT), _rows(C_EXT)) == ("external", [])


def test_g1_an_entry_too_long_to_check_is_recorded_as_that(cdf_env, asked):
    from core.ingestion import basis_rejudge, user_check
    event = _person(cdf_env, f"{SAID}。", "m-long")
    cand = "cand-d00000000000000000000001"
    body = "Releases go out on Tuesday. " * (user_check.MAX_CLAIM_CHARS // 20)
    _ddd(cdf_env, _entry(cand, "A long rule", body))
    _candidate(cand, _unit("A long rule", "Releases go out on Tuesday.", [f"event:{event}"], quote=SAID))
    _set_basis(cand, "user")
    basis_rejudge.run_once(cdf_env["workspace"])
    assert asked["claims"] == []
    assert _basis(cand) == "inferred"
    assert _rows(cand) == [("rejudge", "user", "inferred", "claim_too_long", None)]


def test_g1_a_stop_set_while_it_asked_writes_nothing(cdf_env, monkeypatch):
    from core.ingestion import basis_rejudge, user_check
    _legacy(cdf_env)
    stop = threading.Event()

    def grounds(claim, texts, **_):
        stop.set()                                         # the daemon stops mid-call
        return user_check.Verdict(False, "stub")
    monkeypatch.setattr(user_check, "grounds", grounds)
    basis_rejudge.run_once(cdf_env["workspace"], stop=stop)
    assert (_basis(C_USER), _rows(C_USER)) == ("user", [])
    assert (_basis(C_EXT), _rows(C_EXT)) == ("external", [])


def test_g2_raises_only_an_entry_of_a_projects_main_files(cdf_env, asked):
    """An every-turn or General Brain entry keeps the basis its own floor gave it."""
    from types import SimpleNamespace
    from core.ingestion import basis_rejudge
    cand = "cand-e00000000000000000000001"
    _set_basis(cand, "measured")
    text = f"- [guideline] **Verify first** Verify first. <!-- cand:{cand}.unit -->"
    unit = SimpleNamespace(evidence=[], user_quote=SAID)
    for path in (".context/MEMORY.md", "Knowledge/Library/releases.md", "Knowledge/Library/PROJECT.md",
                 "Projects/P/2-understanding/PROJECT-archive.md"):
        entry = SimpleNamespace(path=path, text=text, anchor=f"{path}##cand:{cand}.unit")
        assert basis_rejudge.raise_restated(entry, unit, {}, "u.unit") is False
    assert asked["claims"] == [] and _basis(cand) == "measured" and _rows(cand) == []


def test_g2_fails_closed(cdf_env, asked, monkeypatch):
    from types import SimpleNamespace
    from core.ingestion import basis_rejudge, store
    cand = "cand-e00000000000000000000002"
    _set_basis(cand, "inferred")
    entry = SimpleNamespace(path=PROJECT, text=f"- [decision] **X** Releases go out on Tuesday. "
                                              f"<!-- cand:{cand}.unit -->", anchor="a")
    unit = SimpleNamespace(evidence=[], user_quote=SAID)
    asked["fail"] = True                                   # the check did not answer
    assert basis_rejudge.raise_restated(entry, unit, {}, "u.unit") is False
    assert _basis(cand) == "inferred" and _rows(cand) == []
    asked["fail"] = False

    def unreadable():
        raise store.sqlite3.OperationalError("disk I/O error")
    real = store.connect_ro
    monkeypatch.setattr(store, "connect_ro", unreadable)   # the basis cannot be read
    assert basis_rejudge.raise_restated(entry, unit, {}, "u.unit") is False
    monkeypatch.setattr(store, "connect_ro", real)
    assert asked["claims"][1:] == [] and _basis(cand) == "inferred" and _rows(cand) == []


def test_g3_an_unreadable_basis_counts_as_the_persons(cdf_env):
    from core.ingestion import overrides

    class Broken:
        def execute(self, *_a, **_k):
            raise overrides.sqlite3.OperationalError("database is locked")
    assert overrides._ddd_target_basis(Broken(), "cand-x") == "user"


def test_g2_an_unreadable_session_store_raises_nothing(cdf_env, asked, monkeypatch, tmp_path):
    from types import SimpleNamespace
    from core import session_inputs
    from core.ingestion import basis_rejudge
    cand = "cand-e00000000000000000000003"
    _set_basis(cand, "external")
    entry = SimpleNamespace(path=PROJECT, text=f"- [decision] **X** Releases go out on Tuesday. "
                                              f"<!-- cand:{cand}.unit -->", anchor="a")
    unit = SimpleNamespace(evidence=["event:input:gone"], user_quote=SAID)
    monkeypatch.setattr(session_inputs, "_db_path", lambda: tmp_path / "gone" / "data.db")
    assert basis_rejudge.raise_restated(entry, unit, {}, "u.unit") is False
    assert asked["claims"] == [] and _basis(cand) == "external" and _rows(cand) == []
