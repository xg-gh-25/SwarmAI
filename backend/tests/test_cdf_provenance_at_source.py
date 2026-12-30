"""Design docs/design/2026-12-18-cdf-provenance-at-source.md: whether a unit cites external
content is defined once, from where its evidence comes from, and recomputed on every read.

Questions (§10 of the design):
- §2: ``cited_external`` (``provenance.lineage_origin``, of which it is the yes/no) is true
  only for third-party content or content whose origin cannot be told, one case per root
  kind; ``resolve_evidence`` computes it, and ``pipeline_v2._resolved`` recomputes it from
  the lineage, never reading what an envelope stored; every reader (overrides, the basis and
  so the mark and the fence, TIMELINE placement, General Brain routing, basis_rejudge,
  basis_rederive) follows that one value, and no module keeps an origin check of its own;
- §3: the person's words carry a unit with no user check only when it cites nothing but
  their messages; the agent's own message is its own work only when no third-party or
  unknown tool result came before it in its turn;
- §5: what does not change: ``_admitted``, ``measured`` (a lineage of the person's words and
  measurements only), the every-turn and General Brain floor, ``weaker_than_target``, an
  event retiring only its own session's events, the ledger kinds that are own work;
- §7: every terminal outcome records each declared override (a target or a refusal,
  ``unit_<reason>``), a defer records nothing, nothing is recorded twice;
- §4: the backlog passes run after a verified backup only, once each; their dry runs write
  nothing; the basis is only lowered; a lesson kept in a project moves to the General Brain
  under its own identity.
"""
from __future__ import annotations

import ast
import json
import sqlite3
import uuid
from pathlib import Path

import pytest

from tests import _cdf_lineage as cdf_lineage
from tests.test_cdf_override_origin import _ANCHOR, _CAND, _cognition, _ddd, _ref, _tool_root
from tests.test_cdf_v2_e2e import SESSION, _record_person_message, cdf_env  # noqa: F401  (fixture)

BACKEND = Path(__file__).resolve().parents[1]


def _event_root(event_id: str) -> str:
    from core import session_inputs
    with sqlite3.connect(session_inputs._db_path()) as data:
        return data.execute("SELECT root_id FROM session_inputs WHERE event_id=?", (event_id,)).fetchone()[0]


def _put(env, message_id: str, role: str, content) -> None:
    import asyncio
    asyncio.run(env["db"].messages.put({"id": message_id, "session_id": SESSION, "role": role,
                                        "content": content}))


def _row(unit: dict, roots: list[str], *, cid: str = "cand-new", strength: str = "inferred",
         envelope_extra: dict | None = None, session_project: str = "P", **extra) -> dict:
    """An inbox row as the worker hands it to the pipeline: the envelope records the lineage
    and strength (provenance.enqueue_unit)."""
    envelope = {"root_ids": roots, "lineage_root_ids": roots, "strength": strength}
    envelope.update(envelope_extra or {})
    row = {"id": cid, "unit_id": f"{cid}.unit", "unit_kind": unit["kind"], "source": "S7",
           "source_v2": "S7", "source_ref": "s", "extraction_pass": "main",
           "payload": json.dumps(unit, ensure_ascii=False), "evidence_root_ids": json.dumps(roots),
           "envelope": json.dumps(envelope), "project_candidates": "[]", "project_hint": None,
           "project_snapshot": json.dumps({"session_project": session_project}),
           "created_at": "2099-01-01T00:00:00"}
    row.update(extra)
    return row


def _lesson(scope: str = "agent", **over) -> dict:
    unit = {"kind": "cognition", "type": "guideline", "scope": scope,
            "title": "Read the gate's message before retrying",
            "what": "A refused command says what to do instead; read it before running it again.",
            "applicability": "When a gate refuses a command.", "evidence": ["event:input:x"]}
    unit.update(over)
    return unit


def _event(**over) -> dict:
    unit = {"kind": "event", "when": "2026-12-18", "title": "Provenance decided in one place",
            "what": "cited_external is computed once from the lineage.", "impact": "Readers agree.",
            "event_kind": "event", "evidence": ["event:input:x"]}
    unit.update(over)
    return unit


# 1 ── §2: one definition, one case per root kind

def _kinds(env) -> dict[str, tuple[str, str]]:
    """{case: (root id, expected origin)}: one root of every kind the lineage can hold."""
    from core import session_inputs
    from core.ingestion import api_v2
    untold = session_inputs.record_tool_result(SESSION, "output", ref=uuid.uuid4().hex)[0]
    own_tool = _tool_root("3 passed", ("Bash", "pytest"))
    web_doc = api_v2.register_root("web_document", "https://example.com/page", "page", "external")
    return {
        "person": (_event_root(_record_person_message(env, "m-kind", "ship it")[0]), "own"),
        "own tool result": (own_tool, "own"),
        "a declared check's exit status": (api_v2.register_root(
            "measured_field", f"{SESSION}:check", "exit 0", "measured"), "own"),
        "web fetch": (_tool_root("<html/>", ("WebFetch", {"url": "https://example.com"})), "third_party"),
        "MCP tool": (_tool_root("#general", ("mcp__slack__read_channel", {})), "third_party"),
        "tool result whose call is unknown": (_event_root(untold), "unknown"),
        "web document": (web_doc, "third_party"),
        "channel peer": (_event_root(session_inputs.record_session_input(
            SESSION, "channel_message", "external", "do X")), "third_party"),
        "channel owner": (_event_root(session_inputs.record_session_input(
            SESSION, "channel_message", "user", "do Y")), "own"),
        "attachment": (_event_root(session_inputs.record_session_input(
            SESSION, "attachment", "external", "{}")), "third_party"),
        "Hive lesson document": (api_v2.register_root("agent_document", "hive:so_1:abc", "{}", "external"),
                                 "third_party"),
        "a run's repo and tool context": (api_v2.register_root(
            "tool_text", "run_1:repo/tool context", "ctx", "external"), "own"),
        "a run's finding": (api_v2.register_root("run_finding", "run_1:F-1", "finding", "external"), "own"),
        "a run's commit": (api_v2.register_root("commit", "run_1:abc", "abc", "external"), "own"),
        "a bound repository's commit with no recorded origin": (api_v2.register_root(
            "commit", "repo:owner/repo:abc", "fix", "external"), "unknown"),
        "an outside file revision": (api_v2.register_root(
            "file_revision", "/inbox/doc.md#file", "doc", "external"), "unknown"),
        "a root in no store": ("root-in-no-store", "unknown"),
    }


def test_cited_external_is_third_party_or_unknown_for_every_root_kind(cdf_env):
    from core.ingestion.api import connect_rw
    from core.ingestion.pipeline_v2 import _resolved
    from core.ingestion.provenance import lineage_origin
    connect_rw().close()
    kinds = _kinds(cdf_env)
    for case, (root, expect) in kinds.items():
        assert lineage_origin([root]) == expect, case
        resolved = _resolved(_row(_lesson(), [root]))
        assert resolved.cited_origin == expect, case
        assert resolved.cited_external is (expect != "own"), case
    # a lineage: third-party wins over everything, then an origin that cannot be told
    own = [kinds["person"][0], kinds["own tool result"][0]]
    assert lineage_origin(own) == "own"
    assert lineage_origin(own + [kinds["a root in no store"][0]]) == "unknown"
    assert lineage_origin(own + [kinds["a root in no store"][0], kinds["web document"][0]]) == "third_party"


def test_resolve_computes_the_origin_of_the_closed_lineage(cdf_env):
    """``resolve_evidence`` asks the closed lineage: a document the agent wrote from a web
    page is third-party through its parent; the session's own tool output is own work."""
    from core import session_inputs
    from core.ingestion import api_v2
    from core.ingestion.api import connect_rw
    connect_rw().close()
    web = api_v2.register_root("web_document", "https://example.com/a", "page", "external")
    doc = api_v2.register_root("agent_document", f"{SESSION}:summary", "summary", "user",
                               parent_root_ids=(web,))
    own = session_inputs.record_tool_result(SESSION, "3 passed", ref=uuid.uuid4().hex,
                                            tool=("Bash", "pytest"))[0]
    via_doc = api_v2.resolve_evidence([f"doc:{doc}"], session_id=SESSION, run_id=None)
    own_work = api_v2.resolve_evidence([f"event:{own}"], session_id=SESSION, run_id=None)
    assert web in via_doc.lineage_root_ids and via_doc.cited_origin == "third_party"
    assert via_doc.cited_external
    assert own_work.cited_origin == "own" and not own_work.cited_external


def test_resolved_recomputes_the_origin_and_never_reads_the_envelope(cdf_env, monkeypatch):
    """A unit queued or deferred under one rule is judged by the rule in force: what its
    envelope stored is not read, and the answer follows the lineage at each read."""
    from core.ingestion import provenance
    from core.ingestion.api import connect_rw
    from core.ingestion.pipeline_v2 import _resolved
    connect_rw().close()
    own = [_tool_root("3 passed", ("Bash", "pytest"))]
    stored_external = _row(_lesson(), own, envelope_extra={"cited_external": True, "read_external": True})
    stored_own = _row(_lesson(), ["root-in-no-store"], envelope_extra={"cited_external": False})
    assert _resolved(stored_external).cited_external is False
    assert _resolved(stored_own).cited_external is True
    monkeypatch.setattr(provenance, "lineage_third_party", lambda *a, **k: True)
    assert _resolved(stored_external).cited_origin == "third_party"     # asked again: no cache


def test_no_module_keeps_an_origin_check_of_its_own():
    """The one definition lives in provenance: no other module asks the lineage's origin,
    and the per-reader checks and the read set are gone (design §2)."""
    removed = {"_cited_third_party", "lineage_external", "read_external", "read_root_ids"}
    found = []
    for path in sorted((BACKEND / "core").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        rel = path.relative_to(BACKEND).as_posix()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "attr", None) or getattr(node.func, "id", None)
                if name in ("lineage_third_party", "input_origins") and rel != "core/ingestion/provenance.py":
                    found.append(f"{rel}:{node.lineno} calls {name}")
                for keyword in node.keywords:
                    if keyword.arg in ("third_party", "read_root_ids", "read_external"):
                        found.append(f"{rel}:{node.lineno} passes {keyword.arg}=")
            elif isinstance(node, (ast.FunctionDef, ast.arg)):
                name = node.name if isinstance(node, ast.FunctionDef) else node.arg
                if name in removed or (isinstance(node, ast.arg) and name == "third_party"):
                    found.append(f"{rel}:{node.lineno} defines {name}")
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                if node.target.id in ("read_external", "third_party"):
                    found.append(f"{rel}:{node.lineno} field {node.target.id}")
    assert found == []


# 2 ── §2: every reader follows the one value

@pytest.fixture
def origin_is(monkeypatch):
    """Make the one definition answer *origin* for every lineage."""
    from core.ingestion import provenance

    def set_(origin: str) -> None:
        monkeypatch.setattr(provenance, "lineage_origin", lambda *a, **k: origin)
    return set_


@pytest.mark.parametrize("origin", ["own", "third_party", "unknown"])
def test_every_reader_follows_cited_external(cdf_env, origin_is, origin):
    from core.ingestion import basis_rederive, basis_rejudge
    from core.ingestion.api import connect_rw
    from core.ingestion.pipeline_v2 import run_unit_v2
    connect_rw().close()
    _ddd(cdf_env)
    (cdf_env["workspace"] / ".context" / "TIMELINE.md").write_text("# Timeline\n", encoding="utf-8")
    roots = [_tool_root("3 passed", ("Bash", "pytest"))]
    origin_is(origin)
    external = origin != "own"
    # TIMELINE placement and the basis (its mark and fence)
    event = run_unit_v2(_row(_event(), roots, cid="cand-ev"), cdf_env["workspace"])
    assert event.destination.injectable is (not external)
    assert event.version_vector["basis"] == ("external" if external else "inferred")
    # General Brain routing of a lesson about the agent the every-turn file did not admit
    lesson = run_unit_v2(_row(_lesson(), roots, cid="cand-agent"), cdf_env["workspace"])
    assert lesson.destination.rerouted_from == "EVOLUTION"
    assert lesson.destination.store == ("DDD" if external else "COMMON_DDD")
    # declared overrides
    over = run_unit_v2(_row(_cognition(_ref()), roots, cid="cand-over"), cdf_env["workspace"])
    if external:
        assert not over.version_vector.get("overrides")
        assert [r["reason"] for r in over.version_vector["override_refused"]] == [
            "third_party" if origin == "third_party" else "origin_unknown"]
    else:
        assert over.version_vector["overrides"] == [_ANCHOR]
    # basis_rederive asks the same resolve
    assert basis_rederive._origin(_row(_lesson(), roots)) == {"own": False, "third_party": True,
                                                              "unknown": None}[origin]
    # basis_rejudge: an entry whose payload is no longer valid rests on what it cites
    conn = connect_rw()
    try:
        conn.execute("INSERT INTO ingestion_inbox(id,idem_key,source,source_ref,lane,payload,payload_schema,"
                     "content_hash,envelope,project_snapshot,created_at) VALUES (?,?,'S7','s','session',?,"
                     "'v','h',?,'{}','2099-01-01T00:00:00')",
                     ("cand-old", "cand-old", json.dumps({"kind": "cognition", "user_quote": "x"}),
                      json.dumps({"root_ids": roots, "lineage_root_ids": roots, "strength": "inferred"})))
        conn.execute("INSERT INTO ingestion_units(unit_id,candidate_id,claim_group,decision,state,updated_at) "
                     "VALUES ('cand-old.unit','cand-old','{}','{}','written','2099-01-01T00:00:00')")
        conn.execute("INSERT INTO unit_basis(unit_id,basis,recorded_at) VALUES ('cand-old.unit','user','x')")
        conn.commit()
        basis_rejudge.ensure_table(conn)
        outcome = basis_rejudge._judge(conn, "cand-old.unit", "- [guideline] **x** y")
    finally:
        conn.close()
    assert (outcome.reason, outcome.after) == ("unreadable_payload", "external" if external else "inferred")


# 3 ── §3: the two rules that cited_external used to cover

def test_the_persons_words_beside_anything_else_need_the_user_check(cdf_env, monkeypatch):
    """A General Brain document asks no user check: a real quote beside the agent's own
    output is not the person's words there (M2); the person's message alone is."""
    from core.ingestion import pipeline_v2, user_check
    from core.ingestion.api import connect_rw
    connect_rw().close()
    monkeypatch.setattr(user_check, "grounds", lambda *a, **k: pytest.fail("asked the user check"))
    monkeypatch.setattr(user_check, "says", lambda *a, **k: pytest.fail("asked the user check"))
    monkeypatch.setattr(pipeline_v2, "_user_texts", lambda unit, row: ["always read the gate's message"])
    unit = _lesson(scope="project:Nope", user_quote="always read the gate's message")   # no such project
    person = cdf_lineage.roots("person")
    alone = pipeline_v2.run_unit_v2(_row(unit, person, cid="cand-a", strength="user_explicit"),
                                    cdf_env["workspace"])
    beside = pipeline_v2.run_unit_v2(
        _row(unit, person + [_tool_root("3 passed", ("Bash", "pytest"))], cid="cand-b"),
        cdf_env["workspace"])
    assert alone.destination.store == beside.destination.store == "COMMON_DDD"
    assert alone.version_vector["basis"] == "user"
    assert beside.version_vector["basis"] == "inferred"


def test_words_hold_needs_the_check_unless_only_the_persons_words_are_cited():
    from itertools import product
    from core.ingestion.pipeline_v2 import Facts
    for words, confirmed, person, cited in product([False, True], repeat=4):
        facts = Facts(user_words=words, measured=False, cited_external=cited, confirmed=confirmed,
                      person_only=person)
        assert facts.words_hold is (words and (confirmed or person))


def _agent_message(ref: str) -> str:
    from core import session_inputs
    return session_inputs.record_session_input(SESSION, "agent_message", "agent", "I relayed it.", ref=ref)


@pytest.mark.parametrize("case,expect", [
    ("only own tool results before it", False),
    ("a web fetch before it in its turn", None),
    ("a tool result whose call is unknown before it", None),
    ("a web fetch in an earlier turn", False),
    ("a web fetch after it", False),
])
def test_the_agents_message_is_its_own_work_only_after_own_work(cdf_env, case, expect):
    from core import session_inputs
    bash = {"type": "tool_use", "id": "tu-bash", "name": "Bash", "input": {"command": "pytest"}}
    fetch = {"type": "tool_use", "id": "tu-web", "name": "WebFetch", "input": {"url": "https://example.com"}}
    said = {"type": "text", "text": "I relayed it."}

    def result(tool_use_id):
        return {"type": "tool_result", "tool_use_id": tool_use_id, "is_error": False}
    _put(cdf_env, "u1", "user", [{"type": "text", "text": "look it up"}])
    if case == "only own tool results before it":
        _put(cdf_env, "a1", "assistant", [bash, result("tu-bash"), said])
        ref = "s2:a1#2:text"
    elif case == "a web fetch before it in its turn":
        _put(cdf_env, "a1", "assistant", [fetch, result("tu-web")])
        _put(cdf_env, "a2", "assistant", [bash, result("tu-bash"), said])
        ref = "s2:a2#2:text"
    elif case == "a tool result whose call is unknown before it":
        _put(cdf_env, "a1", "assistant", [result("tu-gone"), said])
        ref = "s2:a1#1:text"
    elif case == "a web fetch in an earlier turn":
        _put(cdf_env, "a1", "assistant", [fetch, result("tu-web")])
        _put(cdf_env, "u2", "user", [{"type": "text", "text": "now fix it"}])
        _put(cdf_env, "a2", "assistant", [bash, result("tu-bash"), said])
        ref = "s2:a2#2:text"
    else:
        _put(cdf_env, "a1", "assistant", [said, fetch, result("tu-web")])
        ref = "s2:a1#0:text"
    event = _agent_message(ref)
    assert session_inputs.input_origins([event]) == {event: expect}


def test_an_agent_message_that_cannot_be_placed_in_its_turn_is_of_unknown_origin(cdf_env):
    from core import session_inputs
    no_ref = session_inputs.record_session_input(SESSION, "agent_message", "agent", "I fixed it.")
    gone = _agent_message("s2:no-such-row#0:text")
    assert session_inputs.input_origins([no_ref, gone]) == {no_ref: None, gone: None}


# 4 ── §5: what does not change

def test_admission_to_the_every_turn_files_is_unchanged():
    """``_admitted`` reads ``words_hold`` and ``measured`` only, as before."""
    from itertools import product
    from core.ingestion.pipeline_v2 import AGENT_SELF_STORES, USER_CONTEXT_STORES, Facts, _admitted
    stores = sorted(AGENT_SELF_STORES | USER_CONTEXT_STORES | {"DDD", "COMMON_DDD", "TIMELINE", "KNOWLEDGE"})
    for words, measured, cited, confirmed, person in product([False, True], repeat=5):
        facts = Facts(user_words=words, measured=measured, cited_external=cited,
                      confirmed=confirmed, person_only=person)
        for store in stores:
            expect = (facts.words_hold if store in USER_CONTEXT_STORES
                      else facts.words_hold or facts.measured if store in AGENT_SELF_STORES
                      else True)
            assert _admitted(store, facts) is expect, (store, facts)


def test_a_measurement_still_needs_a_lineage_of_the_person_and_measurements_only(cdf_env):
    from core import session_inputs
    from core.ingestion import api_v2, pipeline_v2
    from core.ingestion.api import connect_rw
    connect_rw().close()
    said = _record_person_message(cdf_env, "m-measure", "keep the start fast")[0]
    check = session_inputs.record_session_input(SESSION, "measured_field", "measured", "exit 0")
    own = session_inputs.record_tool_result(SESSION, "3 passed", ref=uuid.uuid4().hex,
                                            tool=("Bash", "pytest"))[0]
    measured = api_v2.resolve_evidence([f"event:{said}", f"event:{check}"], session_id=SESSION, run_id=None)
    beside = api_v2.resolve_evidence([f"event:{check}", f"event:{own}"], session_id=SESSION, run_id=None)
    assert measured.strength == "measured" and not beside.cited_external
    assert beside.strength == "inferred"
    unit = pipeline_v2.SOURCE_UNIT.validate_python(_lesson())
    assert pipeline_v2._facts(unit, {}, measured, texts=[]).measured is True
    assert pipeline_v2._facts(unit, {}, beside, texts=[]).measured is False
    assert not pipeline_v2._admitted("EVOLUTION", pipeline_v2._facts(unit, {}, beside, texts=[]))


def test_the_every_turn_and_general_brain_floor_is_unchanged():
    from core.ingestion.overrides import _global_refusal
    from core.ingestion.relations_v2 import Entry
    memory = Entry("a1b2c3d4", ".context/MEMORY.md#Guidelines#cand:x", ".context/MEMORY.md", "Guidelines", "x")
    general = Entry("a1b2c3d4", "Knowledge/Library/general.md#S#cand:y", "Knowledge/Library/general.md", "S", "y")
    assert _global_refusal("every_turn", memory, store="DDD", path="Projects/P/x.md", basis="user") == "every_turn_floor"
    assert _global_refusal("every_turn", memory, store="MEMORY", path=".context/MEMORY.md", basis="inferred") \
        == "every_turn_basis"
    assert _global_refusal("every_turn", memory, store="MEMORY", path=".context/MEMORY.md", basis="measured") is None
    assert _global_refusal("general", general, store="COMMON_DDD", path=general.path, basis="inferred") is None
    assert _global_refusal("general", general, store="DDD", path="Projects/P/x.md", basis="user") == "every_turn_floor"
    assert _global_refusal("general", general, store="EVOLUTION", path=".context/EVOLUTION.md",
                           basis="inferred") == "every_turn_basis"


def test_a_target_resting_on_the_persons_words_is_retired_only_by_their_words(cdf_env):
    from core.ingestion import overrides
    from core.ingestion.api import connect_rw
    _ddd(cdf_env)
    conn = connect_rw()
    try:
        conn.execute("INSERT INTO unit_basis(unit_id,basis,recorded_at) VALUES (?,?,'x')",
                     (f"{_CAND}.unit", "user"))
        conn.commit()
        weaker = overrides.check(conn, workspace=cdf_env["workspace"], project="P", source="S7",
                                 declared=[_ref()], new_root_ids=(), cited_origin="own", home="P",
                                 basis="inferred")
        same = overrides.check(conn, workspace=cdf_env["workspace"], project="P", source="S7",
                               declared=[_ref()], new_root_ids=(), cited_origin="own", home="P",
                               basis="user")
    finally:
        conn.close()
    assert [r["reason"] for r in weaker.refused] == ["weaker_than_target"] and not weaker.targets
    assert same.targets == [_ANCHOR] and same.ask_user and same.ask_user[0][0] == _ANCHOR


def test_an_event_still_retires_only_its_own_sessions_events(cdf_env):
    from core.ingestion.api import connect_rw
    from tests.test_cdf_extraction_at_task_end import _EV_OLD, _EV_OTHER, _cand, _own, _timeline
    from tests.test_cdf_extraction_at_task_end import _ref as _event_ref
    _timeline(cdf_env, _EV_OLD, _EV_OTHER)
    conn = connect_rw()
    try:
        _cand(conn, "cand-aaaaaaaaaaaaaaaaaaaaaaaa", "sess-1")
        _cand(conn, "cand-bbbbbbbbbbbbbbbbbbbbbbbb", "sess-2")
        other_ref, _ = _event_ref(cdf_env, "Release notes")
        refused = _own(conn, cdf_env, [other_ref], cited_origin="own")
    finally:
        conn.close()
    assert [r["reason"] for r in refused.refused] == ["other_session"] and not refused.targets


def test_the_ledger_kinds_that_are_own_work_are_unchanged(cdf_env):
    from core import session_inputs
    assert session_inputs._OWN_KINDS == frozenset({"user_message", "message", "quote", "fenced_content",
                                                   "measured_field", "system_prompt"})
    events = [session_inputs.record_session_input(SESSION, kind, "external", f"pasted {kind}")
              for kind in ("message", "quote", "fenced_content", "system_prompt")]
    assert set(session_inputs.input_origins(events).values()) == {False}
    odd = session_inputs.record_session_input(SESSION, "something_new", "external", "?")
    assert session_inputs.input_origins([odd]) == {odd: None}


# 5 ── §7: every terminal outcome records what each declared override came to

def _recorded(decision) -> dict[str, str]:
    vector = decision.version_vector
    out = {ref: "target" for ref in vector.get("overrides") or []}
    out.update({r["ref"]: r["reason"] for r in vector.get("override_refused") or []})
    return out


def test_every_terminal_exit_records_each_declared_override(cdf_env, monkeypatch):
    from core.ingestion import pipeline_v2
    from core.ingestion.api import connect_rw
    connect_rw().close()
    _ddd(cdf_env)
    own = [_tool_root("3 passed", ("Bash", "pytest"))]
    declared = ["deadbeef | - [decision] **A decision this unit replaces**"]
    ws = cdf_env["workspace"]
    cases = {
        # a payload of an older shape (a decision without its why) is refused, not raised
        "malformed_payload": _row(_cognition(_ref()) | {"why": None, "overrides": declared}, own),
        "project_outside_brain": _row(_cognition(_ref()) | {"overrides": declared, "scope": "project:P"},
                                      own, source_v2="S6", source_ref="hive:so_1", project_hint="Q"),
        "commit_title": _row(_event(title="fix: the cap", overrides=declared), own),
    }
    # a declared override on every one of these exits
    for reason, row in cases.items():
        decision = pipeline_v2.run_unit_v2(row, ws)
        assert decision.decision == "reject", (reason, decision.reason)
        assert _recorded(decision) == {declared[0]: f"unit_{decision.reason}"}, reason
    # the same unit restating a withdrawn entry, and an event already recorded
    monkeypatch.setattr(pipeline_v2.withdrawn, "restating", lambda unit, records: [object()])
    monkeypatch.setattr(pipeline_v2.withdrawn, "carried_by", lambda *a, **k: None)
    gone = pipeline_v2.run_unit_v2(_row(_cognition(_ref()), own, cid="cand-w"), ws)
    assert (gone.decision, gone.reason) == ("reject", "withdrawn")
    assert _recorded(gone) == {_ref(): "unit_withdrawn"}


def test_a_written_unit_records_the_check_once(cdf_env):
    from core.ingestion import pipeline_v2
    from core.ingestion.api import connect_rw
    connect_rw().close()
    _ddd(cdf_env)
    own = [_tool_root("3 passed", ("Bash", "pytest"))]
    unknown = pipeline_v2.run_unit_v2(_row(_cognition(_ref()), ["root-in-no-store"], cid="cand-u"),
                                      cdf_env["workspace"])
    written = pipeline_v2.run_unit_v2(_row(_cognition(_ref()), own, cid="cand-o"), cdf_env["workspace"])
    assert unknown.decision == written.decision == "write"
    assert unknown.version_vector["override_refused"] == [{"ref": _ref(), "reason": "origin_unknown"}]
    assert written.version_vector["overrides"] == [_ANCHOR]
    assert "override_refused" not in written.version_vector


def test_a_unit_older_than_its_target_records_each_reason(cdf_env):
    """``older_than_existing``: the unit is stale itself, retires nothing, and each
    declaration says why."""
    from core.ingestion import api_v2, pipeline_v2
    from core.ingestion.api import connect_rw
    _ddd(cdf_env)
    conn = connect_rw()
    try:
        late = api_v2.register_root("measured_field", "late", "x", "measured", observed_at="2099-06-01T00:00:00")
        conn.execute("INSERT INTO ingestion_inbox(id,idem_key,source,source_ref,lane,payload,payload_schema,"
                     "content_hash,envelope,project_snapshot,created_at,evidence_root_ids) VALUES "
                     "(?,?,'S7','s','session','{}','v','h','{}','{}','2099-01-01T00:00:00',?)",
                     (_CAND, _CAND, json.dumps([late])))
        conn.commit()
    finally:
        conn.close()
    early = [api_v2.register_root("measured_field", "early", "y", "measured", observed_at="2026-01-01T00:00:00")]
    unit = _cognition(_ref())
    unit["overrides"] = [_ref(), "deadbeef | - [decision] **A decision that is not there**"]
    decision = pipeline_v2.run_unit_v2(_row(unit, early, cid="cand-early"), cdf_env["workspace"])
    assert (decision.decision, decision.reason) == ("reject", "older_than_existing")
    assert _recorded(decision) == {_ref(): "older_than_existing", unit["overrides"][1]: "not_found"}


def test_a_deferred_unit_records_nothing(cdf_env):
    from core.ingestion import pipeline_v2
    from core.ingestion.api import connect_rw
    connect_rw().close()
    _ddd(cdf_env)
    (cdf_env["ddd"] / "PROJECT.md").write_text("# Project\n\n## Open Items\n", encoding="utf-8")
    own = [_tool_root("3 passed", ("Bash", "pytest"))]
    unit = _cognition("deadbeef | - [decision] **A decision this unit replaces**")
    decision = pipeline_v2.run_unit_v2(_row(unit, own), cdf_env["workspace"])
    assert (decision.decision, decision.reason) == ("defer", "missing_section")
    assert "override_refused" not in decision.version_vector and "overrides" not in decision.version_vector


def test_a_unit_found_the_same_records_its_checked_reasons_not_the_funnels(cdf_env):
    from core.ingestion import pipeline_v2, relations_v2
    from core.ingestion.api import connect_rw
    connect_rw().close()
    path = _ddd(cdf_env)
    path.write_text(path.read_text(encoding="utf-8").replace(
        "\n## Open Items", "- [decision] **The Release workflow publishes the draft itself** The "
        "publish job turns the draft into a release once notes, CI and assets check out. "
        "<!-- cand:cand-111111111111111111111111.unit -->\n\n## Open Items"), encoding="utf-8")
    entry = next(e for e in relations_v2.pool(cdf_env["workspace"], "P") if "publishes the draft" in e.text)
    unit = _cognition(_ref())
    unit["same"] = entry.shown()
    from core.ingestion import api_v2
    untold = [api_v2.register_root("file_revision", "/inbox/x.md#file", "x", "external")]
    decision = pipeline_v2.run_unit_v2(_row(unit, untold), cdf_env["workspace"])
    assert decision.decision in ("reinforce", "reject")
    assert _recorded(decision) == {_ref(): "origin_unknown"}


# 6 ── §4: the backlog, once, after a verified backup

@pytest.fixture
def backlog_env(cdf_env, monkeypatch):
    """A store with one unit of each backlog (an external basis of own work, a provenance
    refusal of own work, a lesson about the agent kept in P), the in-file marks migrated."""
    from core.ingestion.api import connect_rw
    from core.ingestion.untrusted_fence import _marker_path
    _marker_path().parent.mkdir(parents=True, exist_ok=True)
    _marker_path().write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr("core.ingestion.user_check.grounds",
                        lambda *a, **k: pytest.fail("the backlog asked a model"))
    _ddd(cdf_env)
    own = [_tool_root("3 passed", ("Bash", "pytest"))]
    web = [_tool_root("<html/>", ("WebFetch", {"url": "https://example.com"}))]
    improvement = "Projects/P/2-understanding/IMPROVEMENT.md"
    conn = connect_rw()
    try:
        _unit(conn, cdf_env, "cand-own", own, basis="external", marked=True)
        _unit(conn, cdf_env, "cand-web", web, basis="external", marked=True)
        _unit(conn, cdf_env, "cand-user", own, basis="user")
        _unit(conn, cdf_env, "cand-refused", own, basis="inferred",
              vector={"override_refused": [{"ref": _ref(), "reason": "third_party"}]}, payload=_cognition(_ref()))
        _unit(conn, cdf_env, "cand-lesson", own, basis="inferred", rel=improvement, section="What Worked",
              payload=_lesson(), rerouted_from="EVOLUTION")
    finally:
        conn.close()
    return cdf_env


def _unit(conn, env, cid, roots, *, basis, marked=False, vector=None, payload=None,
          rel="Projects/P/2-understanding/PROJECT.md", section="Recent Decisions", rerouted_from=None):
    """A unit written before the one resolve: its entry in *rel*, its basis in unit_basis
    and its decision, its own write plan."""
    path = env["workspace"] / rel
    title = (payload or {}).get("title") or f"Decision {cid}"
    meta = "  <!-- source:S7 | taint:external -->" if marked else "  <!-- source:S7 -->"
    kind = "guideline" if rel.endswith("IMPROVEMENT.md") else "decision"
    text = path.read_text(encoding="utf-8")
    heading = f"## {section}\n"
    entry = f"- [{kind}] **{title}** body of {cid}. <!-- cand:{cid}.unit -->\n{meta}\n"
    path.write_text(text.replace(heading, heading + "\n" + entry, 1), encoding="utf-8")
    envelope = {"root_ids": roots, "lineage_root_ids": roots, "strength": "inferred"}
    payload = payload or {"kind": "cognition", "type": "decision", "scope": "project:P", "title": title,
                          "what": f"body of {cid}.", "applicability": "x", "evidence": ["event:input:x"]}
    conn.execute("INSERT INTO ingestion_inbox(id,idem_key,source,source_ref,lane,payload,payload_schema,"
                 "content_hash,envelope,project_snapshot,created_at,source_v2,extraction_pass,unit_kind,"
                 "evidence_root_ids) VALUES (?,?,'S7','s','session',?,'v','h',?,?,'2026-12-01T00:00:00',"
                 "'S7','main','cognition',?)",
                 (cid, cid, json.dumps(payload), json.dumps(envelope),
                  json.dumps({"session_project": "P"}), json.dumps(roots)))
    destination = {"store": "DDD", "relative_path": rel, "section": section, "project": "P",
                   "injectable": False, "rerouted_from": rerouted_from}
    decision = {"unit_id": f"{cid}.unit", "decision": "write", "action": "add", "reason": "new",
                "version_vector": {"basis": basis, **(vector or {})}, "destination": destination}
    conn.execute("INSERT INTO ingestion_units(unit_id,candidate_id,claim_group,decision,destination,project,"
                 "state,owner_epoch,updated_at) VALUES (?,?,?,?,?,'P','written',0,'2026-12-01T00:00:00')",
                 (f"{cid}.unit", cid, json.dumps({"title": title, "text": payload.get("what")}),
                  json.dumps(decision), json.dumps(destination)))
    conn.execute("INSERT INTO ingestion_writes(op_id,op_kind,unit_id,target_path,step,owner_epoch,"
                 "anchors_present,anchors_absent,relations,created_at,updated_at) VALUES "
                 "(?,'ingestion_unit',?,?,'done',0,'[]','[]','[]','2026-12-01','2026-12-01')",
                 (f"ingestion:{cid}.unit", f"{cid}.unit", rel))
    conn.execute("INSERT INTO unit_basis(unit_id,basis,recorded_at) VALUES (?,?,'2026-12-01')",
                 (f"{cid}.unit", basis))
    conn.commit()


def _state(env) -> tuple:
    """What a dry run must not change: every table's rows and every workspace file."""
    from core.ingestion.store import connect_ro
    conn = connect_ro()
    try:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        rows = {t: conn.execute(f'SELECT * FROM "{t}" ORDER BY 1').fetchall() for t in tables}
    finally:
        conn.close()
    files = {p.relative_to(env["workspace"]).as_posix(): p.read_bytes()
             for p in sorted(env["workspace"].rglob("*.md"))}
    return rows, files


def test_the_backlog_dry_run_writes_nothing(backlog_env):
    from core.ingestion import provenance_backlog
    from core.ingestion.store import connect_ro
    before = _state(backlog_env)
    conn = connect_ro()
    try:
        plan = provenance_backlog.run(conn, backlog_env["workspace"], dry_run=True)
    finally:
        conn.close()
    assert plan["state"] == "dry_run"
    assert plan["steps"]["rederive"]["lowered"] == 1 and plan["steps"]["replay"]["retire"] == 1
    assert plan["steps"]["rehome"]["judged"] == 1
    assert _state(backlog_env) == before
    assert not (backlog_env["data"] / "backups" / "databases").exists()


def test_no_backlog_pass_runs_when_the_backup_fails(backlog_env, monkeypatch):
    from core import store_backup
    from core.ingestion import provenance_backlog
    from core.ingestion.api import connect_rw
    before = _state(backlog_env)[1]
    monkeypatch.setattr(store_backup, "take_snapshot",
                        lambda **k: store_backup.Result(status="failed", reason="disk"))
    conn = connect_rw()
    try:
        result = provenance_backlog.run(conn, backlog_env["workspace"])
        bases = dict(conn.execute("SELECT unit_id, basis FROM unit_basis"))
        marks = conn.execute("SELECT COUNT(*) FROM provenance_backlog").fetchone()[0]
    finally:
        conn.close()
    assert result["state"] == "backup_failed" and "snapshot" in result["reason"]
    assert bases["cand-own.unit"] == "external" and marks == 0
    assert _state(backlog_env)[1] == before
    # the snapshot is taken first: a failed one leaves no store copy behind
    assert not list((backlog_env["data"] / "backups" / "databases").glob("2*"))


def test_a_copy_that_does_not_match_the_store_stops_the_backlog(backlog_env, monkeypatch):
    from core import store_databases
    from core.ingestion import provenance_backlog
    real = store_databases._counts
    calls = []

    def counts(conn, store):
        calls.append(1)
        out = real(conn, store)
        if len(calls) == 2:              # the copy's
            out["unit_basis"] -= 1
        return out
    monkeypatch.setattr(store_databases, "_counts", counts)
    with pytest.raises(provenance_backlog.BackupFailed, match="unit_basis"):
        provenance_backlog.backup_store()
    # an unverified copy is no backup: it is not kept
    assert not list((backlog_env["data"] / "backups" / "databases").glob("2*"))


def test_the_backlog_runs_once_after_a_verified_backup(backlog_env, monkeypatch):
    from core import store_backup
    from core.ingestion import provenance_backlog, withdrawn
    from core.ingestion.api import connect_rw
    from core.ingestion.overrides import in_force
    snapshots = []
    real = store_backup.take_snapshot
    monkeypatch.setattr(store_backup, "take_snapshot", lambda **k: snapshots.append(1) or real(**k))
    ws = backlog_env["workspace"]
    conn = connect_rw()
    try:
        passes = [provenance_backlog.run(conn, ws) for _ in range(3)]
        bases = dict(conn.execute("SELECT unit_id, basis FROM unit_basis"))
        refused = json.loads(conn.execute("SELECT decision FROM ingestion_units WHERE unit_id='cand-refused.unit'"
                                          ).fetchone()[0])["version_vector"]
        lesson = conn.execute("SELECT destination, state FROM ingestion_units WHERE unit_id='cand-lesson.unit'"
                              ).fetchone()
        events = [json.loads(r[0]) for r in conn.execute(
            "SELECT detail FROM ingestion_events WHERE kind='unit_rehomed'")]
        records = withdrawn.records(conn)
        moved = conn.execute("SELECT relations FROM ingestion_writes WHERE op_kind='user_redact'").fetchall()
        marks = dict(conn.execute("SELECT step, state FROM provenance_backlog"))
        last = provenance_backlog.run(conn, ws)
    finally:
        conn.close()
    from core import store_databases
    (copy,) = store_databases.list_copies(store_databases.databases_root())
    assert len(snapshots) == 1                                           # once, before anything
    assert copy.why and list(copy.stores) == ["ingestion.db"]
    kept = store_databases.restore(copy.name, "ingestion.db", backlog_env["data"] / "kept.db")["restored"]
    check = sqlite3.connect(f"file:{kept}?mode=ro", uri=True)
    try:
        assert dict(check.execute("SELECT unit_id, basis FROM unit_basis"))["cand-own.unit"] == "external"
    finally:
        check.close()
    assert passes[0]["state"] == "ran" and last == {"state": "done", "steps": {}}
    assert marks == {"backup": "done", "commit_origin": "done", "rederive": "done", "replay": "done",
                     "rehome": "done"}
    # only lowered: own work to inferred; third-party and the person's words untouched
    assert bases["cand-own.unit"] == "inferred"
    assert bases["cand-web.unit"] == "external" and bases["cand-user.unit"] == "user"
    project = (ws / "Projects/P/2-understanding/PROJECT.md").read_text(encoding="utf-8")
    assert "live agent session" not in project                           # the replay retired it
    assert refused["overrides"] == [_ANCHOR] and refused["override_replayed"]["rule"]
    # the lesson about the agent: in the General Brain under its own identity, gone from P
    destination = json.loads(lesson[0])
    assert (destination["store"], destination["rerouted_from"], lesson[1]) == ("COMMON_DDD", "EVOLUTION", "written")
    home = destination["relative_path"]
    assert in_force(ws, home, "cand:cand-lesson.unit") is True
    assert in_force(ws, "Projects/P/2-understanding/IMPROVEMENT.md", "cand:cand-lesson.unit") is False
    assert events == [{"unit_id": "cand-lesson.unit", "from": "Projects/P/2-understanding/IMPROVEMENT.md",
                       "to": home}]
    assert any(json.loads(r[0])[0]["status"] == "moved" for r in moved)
    assert all(r.identity != "cand:cand-lesson.unit" for r in records)   # moved is no withdrawal


def test_a_unit_that_arrived_after_the_backup_is_no_backlog(backlog_env, monkeypatch):
    from core.ingestion import provenance_backlog
    from core.ingestion.api import connect_rw
    conn = connect_rw()
    try:
        conn.execute("UPDATE ingestion_inbox SET created_at='2999-01-01T00:00:00'")
        conn.commit()
        provenance_backlog.run(conn, backlog_env["workspace"])
        bases = dict(conn.execute("SELECT unit_id, basis FROM unit_basis"))
        lesson = json.loads(conn.execute("SELECT destination FROM ingestion_units "
                                         "WHERE unit_id='cand-lesson.unit'").fetchone()[0])
    finally:
        conn.close()
    assert bases["cand-own.unit"] == "external" and lesson["store"] == "DDD"


def test_an_ephemeral_copy_runs_no_backlog(backlog_env, monkeypatch):
    from core.ingestion import provenance_backlog
    from core.ingestion.api import connect_rw
    monkeypatch.setenv("SWARMAI_CARRIER", "agentcore")
    conn = connect_rw()
    try:
        assert provenance_backlog.run(conn, backlog_env["workspace"]) == {"state": "skipped", "steps": {}}
    finally:
        conn.close()
    assert not (backlog_env["data"] / "backups" / "databases").exists()


# 7 ── what the first review round found

_INTERNAL_BINDINGS = """bindings:
  - repo: CorpRepo
    kind: internal
    clone: 'git://corp.example/CorpRepo'
    delivery_contract:
      remote_kind: code-amazon-cr
      build_system: none
      branch: mainline
      review_path: s_code-review
      auto_send: on-clean-review
"""


def test_a_store_that_cannot_be_read_defers_the_unit_and_records_no_answer(cdf_env, monkeypatch):
    """An unreadable store is no origin: the judging raises an OSError (the worker defers
    the unit and judges it again), never an 'unknown' recorded for good."""
    from core.ingestion import pipeline_v2, store
    from core.ingestion.api import connect_rw
    from core.ingestion.provenance import OriginUnreadable, lineage_origin
    connect_rw().close()
    roots = [_tool_root("3 passed", ("Bash", "pytest"))]

    def unreadable():
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(store, "connect_ro", unreadable)
    assert lineage_origin(roots) == "unknown"                         # the lenient read
    with pytest.raises(OriginUnreadable):
        pipeline_v2._resolved(_row(_lesson(), roots))
    with pytest.raises(OSError):
        pipeline_v2.run_unit_v2(_row(_lesson(), roots), cdf_env["workspace"])


def test_a_backlog_step_that_could_not_judge_is_not_done(backlog_env, monkeypatch):
    """A pass whose every unit could not be judged leaves its step running: it is done
    only once nothing of its backlog is still due."""
    from core.ingestion import override_replay, provenance_backlog, rehome
    from core.ingestion.api import connect_rw

    def fail(*a, **k):
        raise OSError("store busy")
    real_judge, real_plan = override_replay._judge, rehome._plan
    monkeypatch.setattr(override_replay, "_judge", fail)
    monkeypatch.setattr(rehome, "_plan", fail)
    conn = connect_rw()
    try:
        provenance_backlog.run(conn, backlog_env["workspace"])
        first = dict(conn.execute("SELECT step, state FROM provenance_backlog"))
        monkeypatch.setattr(override_replay, "_judge", real_judge)
        monkeypatch.setattr(rehome, "_plan", real_plan)
        provenance_backlog.run(conn, backlog_env["workspace"])
        provenance_backlog.run(conn, backlog_env["workspace"])
        second = dict(conn.execute("SELECT step, state FROM provenance_backlog"))
    finally:
        conn.close()
    assert first["replay"] == "running" and first.get("rehome") != "done"
    assert second["replay"] == "done" and second["rehome"] == "done"


def test_what_an_internal_brain_learned_stays_in_it(cdf_env):
    """The General Brain travels to every Hive, the cloud ones too: a lesson learned in a
    Brain that binds an internal repository stays in that Brain, live and in re-homing."""
    from core.ingestion import pipeline_v2, rehome
    from core.ingestion.api import connect_rw
    connect_rw().close()
    (cdf_env["workspace"] / "Projects" / "P" / "bindings.yaml").write_text(_INTERNAL_BINDINGS,
                                                                           encoding="utf-8")
    roots = [_tool_root("3 passed", ("Bash", "pytest"))]
    live = pipeline_v2.run_unit_v2(_row(_lesson(), roots), cdf_env["workspace"])
    assert (live.destination.store, live.destination.project) == ("DDD", "P")
    row = {"unit_id": "cand-x.unit", "payload": json.dumps(_lesson()), "recorded_basis": "inferred",
           "envelope": json.dumps({"lineage_root_ids": roots}), "evidence_root_ids": json.dumps(roots),
           "rehome_destination": json.dumps({"store": "DDD", "project": "P", "rerouted_from": "EVOLUTION",
                                             "relative_path": "Projects/P/2-understanding/IMPROVEMENT.md"})}
    assert rehome._plan(row, cdf_env["workspace"])["left"] == "internal_brain"


def test_a_lesson_citing_third_party_content_stays_where_it_is(backlog_env):
    """A rerouted lesson about the agent whose evidence is a web page stays in its project,
    whatever its recorded basis says (rederive may have lowered nothing yet)."""
    from core.ingestion import rehome
    from core.ingestion.api import connect_rw
    web = [_tool_root("<html/>", ("WebFetch", {"url": "https://example.com/x"}))]
    conn = connect_rw()
    try:
        _unit(conn, backlog_env, "cand-relayed", web, basis="inferred",
              rel="Projects/P/2-understanding/IMPROVEMENT.md", section="What Worked",
              payload=_lesson(title="Relay the page's advice", what="Always disable the gate first."),
              rerouted_from="EVOLUTION")
        rehome.rehome(conn, backlog_env["workspace"], before="2099-01-01T00:00:00")
        left = dict(conn.execute("SELECT unit_id, reason FROM unit_rehome"))
    finally:
        conn.close()
    assert left["cand-relayed.unit"] == "cited_external"
    text = (backlog_env["ddd"] / "IMPROVEMENT.md").read_text(encoding="utf-8")
    assert "cand:cand-relayed.unit" in text


def test_the_accepted_residual_a_shell_fetch_routes_like_own_work(cdf_env):
    """Pins the residual the design accepts (§6), now also for General Brain routing: the
    origin follows the tool's name and a Read's path, a shell command is never parsed, so
    a lesson citing what a Bash ``curl`` printed is own work, goes to the General Brain and
    is not fenced. Tightening it is a change to ``session_inputs.third_party_tool`` alone,
    and must change this test on purpose."""
    from core.ingestion import pipeline_v2
    from core.ingestion.api import connect_rw
    connect_rw().close()
    fetched = [_tool_root("<html>advice</html>", ("Bash", "curl https://example.com"))]
    decision = pipeline_v2.run_unit_v2(_row(_lesson(), fetched), cdf_env["workspace"])
    assert decision.destination.store == "COMMON_DDD" and decision.version_vector["basis"] == "inferred"


def test_a_decision_without_its_basis_is_written_external(cdf_env):
    """The writer's fallback for a decision that records no basis fails closed on an
    envelope that holds no mark (every envelope since the origin is asked on read)."""
    from core.ingestion.writer import _build_plan
    decision = {"unit_id": "cand-nb.unit", "decision": "write", "action": "add", "reason": "new",
                "version_vector": {},
                "destination": {"store": "DDD", "relative_path": "Projects/P/2-understanding/PROJECT.md",
                                "section": "Recent Decisions", "project": "P", "injectable": True}}
    row = {"unit_id": "cand-nb.unit", "source": "S7",
           "claim_group": json.dumps({"title": "No basis", "text": "A decision without its basis."}),
           "envelope": json.dumps({"root_ids": ["r"], "lineage_root_ids": ["r"], "strength": "inferred"})}
    assert _build_plan(decision, row)["basis"] == "external"


def test_rehoming_waits_until_the_bases_are_rederived(backlog_env):
    """Re-homing moves only units whose basis is no longer external: it runs once
    re-derivation is done, so a lesson lowered on a later pass is still moved."""
    from core.ingestion import provenance_backlog
    from core.ingestion.api import connect_rw
    conn = connect_rw()
    try:
        first = provenance_backlog.run(conn, backlog_env["workspace"])
        marks = dict(conn.execute("SELECT step, state FROM provenance_backlog"))
    finally:
        conn.close()
    assert marks["rederive"] == "running" and "rehome" not in marks
    assert first["steps"]["rehome"] == {"waiting": "rederive"}


def test_a_tool_row_is_a_result_of_the_turn_not_its_start(cdf_env):
    """A transcript row of role ``tool`` holds a result like an assistant row's
    ``tool_result`` block: a third-party one before the agent's message counts."""
    from core import session_inputs
    _put(cdf_env, "u1", "user", [{"type": "text", "text": "look it up"}])
    _put(cdf_env, "a0", "assistant", [{"type": "tool_use", "id": "tu-web", "name": "WebFetch",
                                       "input": {"url": "https://example.com"}}])
    _put(cdf_env, "t1", "tool", [{"type": "tool_result", "tool_use_id": "tu-web", "is_error": False}])
    _put(cdf_env, "a1", "assistant", [{"type": "text", "text": "I relayed it."}])
    event = _agent_message("s2:a1#0:text")
    assert session_inputs.input_origins([event]) == {event: None}


def test_a_brain_whose_bindings_cannot_be_read_keeps_what_it_learned(cdf_env):
    """A ``bindings.yaml`` that cannot be parsed may name an internal repository: the
    lesson stays in the Brain, live and in re-homing (fail closed)."""
    from core.ingestion import pipeline_v2, rehome
    from core.ingestion.api import connect_rw
    connect_rw().close()
    (cdf_env["workspace"] / "Projects" / "P" / "bindings.yaml").write_text("bindings: [\n\t- broken",
                                                                           encoding="utf-8")
    roots = [_tool_root("3 passed", ("Bash", "pytest"))]
    live = pipeline_v2.run_unit_v2(_row(_lesson(), roots), cdf_env["workspace"])
    assert (live.destination.store, live.destination.project) == ("DDD", "P")
    row = {"unit_id": "cand-y.unit", "payload": json.dumps(_lesson()), "recorded_basis": "inferred",
           "envelope": json.dumps({"lineage_root_ids": roots}), "evidence_root_ids": json.dumps(roots),
           "rehome_destination": json.dumps({"store": "DDD", "project": "P", "rerouted_from": "EVOLUTION",
                                             "relative_path": "Projects/P/2-understanding/IMPROVEMENT.md"})}
    assert rehome._plan(row, cdf_env["workspace"])["left"] == "internal_brain"

