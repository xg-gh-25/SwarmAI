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
- the re-admission script: does its dry run change no file and no row and call no model;
  does it refuse to write without a verified backup; does a quoted correction that passes
  today's check reach EVOLUTION (a world correction MEMORY) through the S7 relation turn
  and run_unit_v2, its DDD entry kept and its re-admission recorded, a second run changing
  nothing; does a denied check write nothing; does a check that did not answer record
  nothing?
Methodology: the real CDF store, session inputs, unit pipeline and writer in a temp
workspace (tests.test_cdf_v2_e2e.cdf_env); the store is filled by the live pipeline with
user_check refusing, then the check's conclusion is removed from the decisions, as a unit
judged before the check existed has none. Only user_check's and the relation turn's model
calls are stubbed.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
import uuid
from pathlib import Path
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


# ── the re-admission ────────────────────────────────────────────────────────

def _snapshot(env) -> dict[str, str]:
    out = {}
    for path in sorted(p for p in env["workspace"].rglob("*") if p.is_file()):
        out[str(path.relative_to(env["workspace"]))] = hashlib.sha256(path.read_bytes()).hexdigest()
    for name in ("ingestion.db", "data.db"):
        out[name] = hashlib.sha256((env["data"] / name).read_bytes()).hexdigest()
    state = env["data"] / "state"
    if state.is_dir():
        for path in sorted(p for p in state.rglob("*") if p.is_file()):
            out[f"state/{path.name}"] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


class Relations:
    """The relation turn's model, stubbed: answers *answer* for unit 1 and keeps each prompt."""

    def __init__(self, answer: dict | None = None):
        self.prompts: list[str] = []
        self.answer = answer or {"unit": 1, "relation": "new"}

    def __call__(self, resume, cwd, prompt, schema, *, fork=False, model=None):
        self.prompts.append(prompt)
        return {"relations": [dict(self.answer)]}, None


def _run(env, *, apply: bool, runner=None):
    from scripts.readmit_rerouted_corrections import run
    return run(env["workspace"], apply=apply, runner=runner or Relations())


def _events() -> list[dict]:
    from core.ingestion.store import connect_rw
    conn = connect_rw()
    try:
        return [json.loads(r[0]) for r in conn.execute(
            "SELECT detail FROM ingestion_events WHERE kind='readmit_rerouted' ORDER BY id")]
    finally:
        conn.close()


def test_readmit_dry_run_writes_nothing(before, capsys):
    from scripts import readmit_rerouted_corrections as readmit
    snapshot = _snapshot(before)
    assert readmit.main(["--dry-run"]) == 0                       # the command the person runs
    out = capsys.readouterr().out
    assert out.startswith("DRY RUN") and AGENT_TITLE in out and "skipped (no_user_quote): 1" in out
    runner = Relations()
    report = _run(before, apply=False, runner=runner)
    assert sorted(u["title"] for u in report["readmit"]) == [WORLD_TITLE, AGENT_TITLE]
    assert {u["declared_for"] for u in report["readmit"]} == {"EVOLUTION", "MEMORY"}
    skipped = {u["unit_id"]: u["reason"] for u in report["skipped"]}
    assert skipped[before["ids"][UNQUOTED_TITLE]] == "no_user_quote"
    assert before["ids"][PROJECT_TITLE] not in skipped             # not rerouted: not a candidate
    assert _snapshot(before) == snapshot                           # no file and no row changed
    assert before["asked"]["claims"] == [] and runner.prompts == []   # no model call
    assert not (before["data"] / "backups").exists()


def test_readmit_backs_up_before_writing(before, monkeypatch):
    from scripts import readmit_rerouted_corrections as readmit
    snapshot = _snapshot(before)
    runner = Relations()
    # a backup that says it was taken but is not there
    monkeypatch.setattr(readmit, "take_backups", lambda *a, **k: {
        "dir": str(before["data"] / "backups" / "missing"),
        "databases": [{"path": str(before["data"] / "backups" / "missing" / "ingestion.db"), "tables": 1}],
        "files": [".context/EVOLUTION.md"]})
    with pytest.raises(readmit.BackupFailed):
        _run(before, apply=True, runner=runner)
    assert _snapshot(before) == snapshot
    assert before["asked"]["claims"] == [] and runner.prompts == []


def test_readmitted_quoted_correction_reaches_evolution(before):
    workspace = before["workspace"]
    improvement_before = (workspace / IMPROVEMENT).read_text(encoding="utf-8")
    runner = Relations()
    report = _run(before, apply=True, runner=runner)
    outcomes = {u["title"]: u["outcome"] for u in report["readmit"]}
    assert outcomes[AGENT_TITLE].startswith("written to EVOLUTION"), outcomes
    assert outcomes[WORLD_TITLE].startswith("written to MEMORY"), outcomes
    evolution = (workspace / ".context/EVOLUTION.md").read_text(encoding="utf-8")
    memory = (workspace / ".context/MEMORY.md").read_text(encoding="utf-8")
    assert AGENT_TITLE in evolution and WORLD_TITLE in memory
    assert "Answered from memory instead of the file" in evolution        # nothing replaced
    # the DDD entries stay as they were
    assert (workspace / IMPROVEMENT).read_text(encoding="utf-8") == improvement_before
    # the relation turn saw the class entries of the file it goes to, never its own copy
    prompt = next(p for p in runner.prompts if AGENT_TITLE in p)
    assert "Answered from memory instead of the file" in prompt
    assert before["ids"][AGENT_TITLE] not in prompt and IMPROVEMENT not in prompt
    # the re-admission is recorded against each old unit, with a verified backup first
    recorded = {e["unit_id"]: e for e in _events()}
    assert set(recorded) == {before["ids"][AGENT_TITLE], before["ids"][WORLD_TITLE]}
    backup = Path(report["backup"]["dir"])
    with sqlite3.connect(backup / "ingestion.db") as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert {".context/EVOLUTION.md", ".context/MEMORY.md"} <= set(report["backup"]["files"])
    assert AGENT_TITLE not in (backup / "files/.context/EVOLUTION.md").read_text(encoding="utf-8")
    # what the every-turn files took rests on the person's words
    from core.ingestion.store import connect_rw
    conn = connect_rw()
    try:
        bases = {r[0] for r in conn.execute(
            "SELECT b.basis FROM unit_basis b JOIN ingestion_units u ON u.unit_id=b.unit_id "
            "WHERE json_extract(u.destination,'$.store') IN ('EVOLUTION','MEMORY')")}
    finally:
        conn.close()
    assert bases == {"user"}
    # a second run asks nothing and writes nothing
    snapshot, asked = _snapshot(before), len(before["asked"]["claims"])
    again = _run(before, apply=True, runner=Relations())
    assert again["readmit"] == [] and "backup" not in again
    assert _snapshot(before) == snapshot and len(before["asked"]["claims"]) == asked


def test_readmit_joins_a_class_it_adds_to(before):
    """An ``adds`` the relation turn declares against an EVOLUTION class entry is kept;
    an overrides or repeats declaration is dropped (re-admission retires nothing)."""
    from core.ingestion.relations_v2 import pool
    cls = next(e for e in pool(before["workspace"], None) if "Answered from memory" in e.text)
    runner = Relations({"unit": 1, "relation": "adds", "target": cls.shown(),
                        "overrides": [cls.shown()], "repeats": cls.shown()})
    report = _run(before, apply=True, runner=runner)
    agent = next(u for u in report["readmit"] if u["title"] == AGENT_TITLE)
    assert agent["outcome"].startswith("written to EVOLUTION"), agent
    from core.ingestion.store import connect_rw
    conn = connect_rw()
    try:
        vector = json.loads(conn.execute("SELECT decision FROM ingestion_units WHERE unit_id=?",
                                         (agent["new_unit_id"],)).fetchone()[0])["version_vector"]
    finally:
        conn.close()
    assert "repeats" not in vector and "overrides" not in vector
    assert {"predicate": "derived_from", "object_anchor": cls.anchor} in vector["relation_hints"]
    assert "Answered from memory instead of the file" in (
        before["workspace"] / ".context/EVOLUTION.md").read_text(encoding="utf-8")


def test_readmit_writes_nothing_when_the_check_denies(before):
    """Denied, a unit goes back where its evidence keeps it: the same as its own copy (it
    is reinforced), or, its copy edited since, a new DDD entry, which is not written."""
    workspace = before["workspace"]
    improvement = workspace / IMPROVEMENT
    text = improvement.read_text(encoding="utf-8")
    edited = "Before changing anything, read the current state instead of memory."
    assert edited in text
    improvement.write_text(text.replace(edited, "Read the current state first, as it was edited."),
                           encoding="utf-8")
    files = {n: (workspace / n).read_bytes() for n in (".context/EVOLUTION.md", ".context/MEMORY.md", IMPROVEMENT)}
    before["asked"]["deny"] = [AGENT_TITLE, WORLD_TITLE]
    report = _run(before, apply=True)
    outcomes = {u["title"]: u["outcome"] for u in report["readmit"]}
    assert outcomes[AGENT_TITLE].startswith("stays: write"), outcomes
    assert all(o.startswith("stays") for o in outcomes.values()), outcomes
    assert {n: (workspace / n).read_bytes() for n in files} == files
    assert {e["unit_id"] for e in _events()} == {before["ids"][AGENT_TITLE], before["ids"][WORLD_TITLE]}
    # an answer recorded is never asked again
    asked = len(before["asked"]["claims"])
    before["asked"]["deny"] = []
    assert _run(before, apply=True)["readmit"] == []
    assert len(before["asked"]["claims"]) == asked


def test_readmit_records_nothing_when_the_check_does_not_answer(before):
    workspace = before["workspace"]
    evolution = (workspace / ".context/EVOLUTION.md").read_bytes()
    before["asked"]["fail"] = True
    report = _run(before, apply=True)
    assert report["unanswered"] == 2 and _events() == []
    assert (workspace / ".context/EVOLUTION.md").read_bytes() == evolution
    before["asked"]["fail"] = False                 # the next run asks again
    again = _run(before, apply=True)
    assert {u["title"] for u in again["readmit"]} == {AGENT_TITLE, WORLD_TITLE}
    assert AGENT_TITLE in (workspace / ".context/EVOLUTION.md").read_text(encoding="utf-8")


def _set_check(unit_id: str, check: dict) -> None:
    from core.ingestion.store import connect_rw
    conn = connect_rw()
    try:
        conn.execute("UPDATE ingestion_units SET decision=json_set(decision,'$.version_vector.user_check',"
                     "json(?)) WHERE unit_id=?", (json.dumps(check), unit_id))
        conn.commit()
    finally:
        conn.close()


def test_readmit_asks_again_after_a_check_that_failed_at_judgment(before):
    """A check that did not answer when the unit was judged ("check failed: …", the model
    unreachable) is no conclusion: the unit is re-admitted. One that answered is not."""
    _set_check(before["ids"][AGENT_TITLE], {"holds": False, "reason": "check failed: Timeout", "version": "v"})
    _set_check(before["ids"][WORLD_TITLE], {"holds": False, "reason": "not said", "version": "v"})
    report = _run(before, apply=False)
    assert [u["title"] for u in report["readmit"]] == [AGENT_TITLE]
    skipped = {u["unit_id"]: u["reason"] for u in report["skipped"]}
    assert skipped[before["ids"][WORLD_TITLE]] == "checked_when_judged"


def test_readmit_lists_a_deferred_unit_apart(before, monkeypatch):
    """A decision that waits for a missing section records nothing, is no outage (the
    other units go on) and is listed apart."""
    from core.ingestion import pipeline_v2
    real = pipeline_v2._section_exists
    monkeypatch.setattr(pipeline_v2, "_section_exists",
                        lambda root, d: False if d.store == "EVOLUTION" else real(root, d))
    report = _run(before, apply=True)
    outcomes = {u["title"]: u["outcome"] for u in report["readmit"]}
    assert outcomes[AGENT_TITLE].startswith("deferred: missing_section"), outcomes
    assert outcomes[WORLD_TITLE].startswith("written to MEMORY"), outcomes
    assert (report["deferred"], report["unanswered"]) == (1, 0)
    assert {e["unit_id"] for e in _events()} == {before["ids"][WORLD_TITLE]}
