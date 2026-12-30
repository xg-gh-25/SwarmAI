"""Corrections the router moved out of EVOLUTION / MEMORY into a project DDD have one home
(design docs/design/2026-12-02-correction-loop-gaps.md §3, §5).

Before 2026-11-24 a quoted correction citing the session's tool output was rerouted from
EVOLUTION to the session project's DDD without user_check ever running. One question per
test:
- G1 (basis_rejudge.run_once): is such a correction left alone (no model call, no row, its
  basis unchanged), while a genuine project requirement with the person's words is still
  raised to user and rendered as a policy?
- policies(): is a rerouted correction no policy even when it rests on user?
- G2 (raise_restated): is a rerouted entry never raised?
Methodology: the real CDF store, session inputs, unit pipeline and writer in a temp
workspace (tests.test_cdf_v2_e2e.cdf_env); the store is filled by the live pipeline with
user_check refusing, then the check's conclusion is removed from the decisions, as a unit
judged before the check existed has none. Only user_check's and the relation turn's model
calls are stubbed.
"""
from __future__ import annotations

import asyncio
import json
import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from tests.test_cdf_v2_e2e import SESSION, _drain, _record_person_message, cdf_env  # noqa: F401

SAID = "不对，改之前先看当前状态"
AGENT_TITLE = "Read the current state before editing"
WORLD_TITLE = "Package registries cache old versions"
PROJECT_TITLE = "Releases go out on Tuesday"
UNQUOTED_TITLE = "An unquoted lesson"
IMPROVEMENT = "Projects/P/2-understanding/IMPROVEMENT.md"
CLASS_ENTRY = ("### C001 | 2026-11-01\n- **Correction**: **Answered from memory instead of the file** "
               "The agent quoted a stale value. <!-- cand:cand-c00000000000000000000001.unit -->\n")


def _enqueue(unit: dict[str, Any]) -> None:
    from core.ingestion import api_v2
    from core.ingestion.contracts_v2 import SOURCE_UNIT
    result = api_v2.enqueue_unit("S7", SESSION, SOURCE_UNIT.validate_python(unit), session_id=SESSION,
                                 run_id=None, project_snapshot={"session_project": "P"},
                                 attempt_id=f"attempt:{uuid.uuid4().hex}")
    assert result.status == "queued", result


def _correction(scope: str, title: str, what: str, evidence: list[str], quote: str | None) -> dict:
    unit = {"kind": "cognition", "type": "correction", "scope": scope, "title": title, "what": what,
            "applicability": "Before any edit.", "evidence": evidence}
    if quote:
        unit["user_quote"] = quote
    return unit


@pytest.fixture
def before(cdf_env):
    """A store as the pipeline wrote it before user_check existed: two quoted corrections
    (agent, world) and an unquoted one rerouted to P's DDD, and a quoted project decision,
    none with a user_check conclusion in its decision."""
    from core import session_inputs
    from core.ingestion import provenance, user_check
    user = _record_person_message(cdf_env, "m1", SAID)[0]
    asyncio.run(cdf_env["db"].messages.put({"id": "a1", "session_id": SESSION, "role": "assistant", "content": [
        {"type": "tool_use", "id": "tu-bash", "name": "Bash", "display": {"object": "git log -3"}}]}))
    tool = session_inputs.record_tool_result(SESSION, "commit 4c77b68 test", ref="tu-bash")[0]
    evolution = cdf_env["workspace"] / ".context/EVOLUTION.md"
    evolution.write_text("# Evolution\n\n## Corrections Captured\n\n" + CLASS_ENTRY
                         + "\n## Competence Learned\n", encoding="utf-8")
    # an internal project still keeps such units, as every project did then
    (cdf_env["workspace"] / "Projects/P/.project.json").write_text('{"name": "P", "level": "internal"}')
    old = pytest.MonkeyPatch()                # the pipeline as it decided before the check
    old.setattr(user_check, "grounds", lambda c, t, **_: user_check.Verdict(False, "old rule"))
    old.setattr(provenance, "lineage_third_party", lambda *a, **k: None)
    _enqueue(_correction("agent", AGENT_TITLE,
                         "Before changing anything, read the current state instead of memory.",
                         [f"event:{user}", f"event:{tool}"], "改之前先看当前状态"))
    _enqueue(_correction("world", WORLD_TITLE,
                         "A registry can serve an old version for a while after a publish.",
                         [f"event:{user}", f"event:{tool}"], "改之前先看当前状态"))
    _enqueue(_correction("agent", UNQUOTED_TITLE, "Something the agent concluded from the log.",
                         [f"event:{tool}"], None))
    _enqueue({"kind": "cognition", "type": "decision", "scope": "project:P", "topic": "decision",
              "title": PROJECT_TITLE, "what": "Before changing anything, releases go out on Tuesday only.",
              "why": "the person said so", "rejected_alternatives": "none",
              "applicability": "When releasing.", "evidence": [f"event:{user}", f"event:{tool}"],
              "user_quote": "改之前先看当前状态"})
    try:
        rows = _drain(cdf_env)
    finally:
        old.undo()
    assert [r["state"] for r in rows] == ["written"] * 4, [(r["state"], r["reason"]) for r in rows]
    from core.ingestion.store import connect_rw
    conn = connect_rw()
    try:
        # judged before user_check existed: no conclusion in the decision
        conn.execute("UPDATE ingestion_units SET decision=json_remove(decision,'$.version_vector.user_check')")
        conn.commit()
        units = {json.loads(p)["title"]: (u, json.loads(d or "{}")) for u, p, d in conn.execute(
            "SELECT u.unit_id, i.payload, u.destination FROM ingestion_units u "
            "JOIN ingestion_inbox i ON i.id=u.candidate_id")}
    finally:
        conn.close()
    assert units[AGENT_TITLE][1]["rerouted_from"] == "EVOLUTION", units[AGENT_TITLE]
    assert units[WORLD_TITLE][1]["rerouted_from"] == "MEMORY", units[WORLD_TITLE]
    assert not units[PROJECT_TITLE][1].get("rerouted_from")
    improvement = (cdf_env["workspace"] / IMPROVEMENT).read_text(encoding="utf-8")
    assert AGENT_TITLE in improvement and WORLD_TITLE in improvement
    state = {"claims": [], "deny": [], "fail": False}

    def grounds(claim, texts, **_):
        state["claims"].append(claim)
        if state["fail"]:
            return user_check.Verdict(False, "check failed: EndpointConnectionError")
        return user_check.Verdict(not any(d in claim for d in state["deny"]), "said")
    mp = pytest.MonkeyPatch()
    mp.setattr(user_check, "grounds", grounds)
    yield {**cdf_env, "asked": state, "ids": {t: u for t, (u, _d) in units.items()}}
    mp.undo()


def _basis(unit_id: str) -> str | None:
    from core.ingestion.store import connect_rw
    conn = connect_rw()
    try:
        row = conn.execute("SELECT basis FROM unit_basis WHERE unit_id=?", (unit_id,)).fetchone()
    finally:
        conn.close()
    return row[0] if row else None


def _set_basis(unit_id: str, basis: str) -> None:
    from core.ingestion.store import connect_rw
    conn = connect_rw()
    try:
        conn.execute("INSERT INTO unit_basis(unit_id,basis,recorded_at) VALUES(?,?,'t') "
                     "ON CONFLICT(unit_id) DO UPDATE SET basis=excluded.basis", (unit_id, basis))
        conn.commit()
    finally:
        conn.close()


def _rejudged(unit_id: str) -> list[tuple]:
    from core.ingestion.basis_rejudge import ensure_table
    from core.ingestion.store import connect_rw
    conn = connect_rw()
    try:
        ensure_table(conn)
        return [tuple(r) for r in conn.execute(
            "SELECT before,after,reason FROM basis_rejudge WHERE unit_id=?", (unit_id,))]
    finally:
        conn.close()


def _policy_titles(env) -> set[str]:
    from core.project_agent_ddd import policies
    return {p["text"].split("**")[1] for p in policies(env["workspace"] / "Projects" / "P")}


# ── one home ────────────────────────────────────────────────────────────────

def test_g1_does_not_raise_a_rerouted_correction(before):
    from core.ingestion import basis_rejudge
    agent, project = before["ids"][AGENT_TITLE], before["ids"][PROJECT_TITLE]
    was = _basis(agent)
    assert was != "user"
    basis_rejudge.run_once(before["workspace"])
    # the rerouted correction: never asked, no row, its basis as it was
    assert not any(AGENT_TITLE in c or WORLD_TITLE in c for c in before["asked"]["claims"])
    assert _basis(agent) == was and _rejudged(agent) == []
    # a genuine project requirement in the person's words is still raised and rendered
    assert any(PROJECT_TITLE in c for c in before["asked"]["claims"])
    assert _basis(project) == "user"
    titles = _policy_titles(before)
    assert PROJECT_TITLE in titles and AGENT_TITLE not in titles


def test_a_rerouted_correction_is_no_policy(before):
    agent, world, project = (before["ids"][t] for t in (AGENT_TITLE, WORLD_TITLE, PROJECT_TITLE))
    for unit_id in (agent, world, project):
        _set_basis(unit_id, "user")           # e.g. raised before this rule existed
    titles = _policy_titles(before)
    assert PROJECT_TITLE in titles
    assert AGENT_TITLE not in titles and WORLD_TITLE not in titles


def test_g2_does_not_raise_a_rerouted_entry(before):
    from core.ingestion import basis_rejudge
    from core.ingestion.contracts_v2 import SOURCE_UNIT
    from core.ingestion.units import parse_units
    path = before["workspace"] / IMPROVEMENT
    project_path = before["workspace"] / "Projects/P/2-understanding/PROJECT.md"
    entries = {u.text.split("**")[1]: u for p in (path, project_path)
               for u in parse_units(p, root=before["workspace"]) if "**" in u.text}
    user = _record_person_message(before, "m2", SAID)[0]
    unit = SOURCE_UNIT.validate_python(_correction("agent", "Said again", "Read the current state.",
                                                   [f"event:{user}"], "改之前先看当前状态"))
    row = {"source_v2": "S7", "envelope": "{}"}

    def entry(title, rel):
        return SimpleNamespace(path=rel, text=entries[title].text)
    assert not basis_rejudge.raise_restated(entry(AGENT_TITLE, IMPROVEMENT), unit, row, "cand-x.unit")
    assert before["asked"]["claims"] == []                       # asked nothing
    assert _basis(before["ids"][AGENT_TITLE]) != "user"
    # the same restatement of a genuine project entry is raised
    assert basis_rejudge.raise_restated(entry(PROJECT_TITLE, "Projects/P/2-understanding/PROJECT.md"),
                                        unit, row, "cand-x.unit")
    assert _basis(before["ids"][PROJECT_TITLE]) == "user"
