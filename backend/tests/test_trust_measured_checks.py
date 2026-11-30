"""A measurement is the exit status of a Bash call of a declared check, nothing else.

Before: any tool result whose JSON held a field named ``exit_code`` / ``passed`` /
``health.*`` registered a ``measured`` root, whether it came from WebFetch, an MCP tool
or an ``echo``; and a measured unit enters MEMORY / EVOLUTION without the user's words.
Now the one measured root a tool result adds is the result's own ``is_error`` flag for a
Bash call whose command is a check a Brain's project-agent.yaml declares.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from core import declared_checks, session_inputs

YAML = """schema: 2
modes:
  - id: code-change
    validations:
      - id: unit-tests
        command: pytest -q
      - id: typecheck
        command: npx tsc --noEmit
"""


@pytest.fixture
def ledger(monkeypatch, tmp_path):
    brain = tmp_path / "Projects" / "Lib"
    brain.mkdir(parents=True)
    (brain / "project-agent.yaml").write_text(YAML)
    monkeypatch.setattr(declared_checks, "_brain_files", lambda: [brain / "project-agent.yaml"])
    monkeypatch.setattr(declared_checks, "_LIST_TTL_S", 0.0)
    monkeypatch.setenv("SWARM_DATA_DIR", str(tmp_path))
    db = tmp_path / "data.db"
    with sqlite3.connect(db) as conn:
        conn.execute("""CREATE TABLE session_inputs (
            event_id TEXT PRIMARY KEY, session_id TEXT NOT NULL, kind TEXT NOT NULL,
            trust TEXT NOT NULL, content_hash TEXT NOT NULL, ref TEXT, root_id TEXT,
            created_at TEXT NOT NULL)""")
    monkeypatch.setattr(session_inputs, "_db_path", lambda: db)
    return db


def _measured(db: Path) -> list[str]:
    with sqlite3.connect(db) as conn:
        return [r[0] for r in conn.execute(
            "SELECT ref FROM session_inputs WHERE trust='measured' ORDER BY created_at")]


def _block(is_error: bool, content: str = "ok") -> str:
    return json.dumps({"type": "tool_result", "tool_use_id": "t1", "content": content,
                       "is_error": is_error})


def test_third_party_json_is_not_measured(ledger):
    fake = json.dumps({"exit_code": 0, "passed": 12, "health": {"ok": True}})
    session_inputs.record_tool_result("s", fake, ref="w1", tool=("WebFetch", {"url": "https://x"}),
                                      is_error=False)
    session_inputs.record_tool_result("s", fake, ref="m1", tool=("mcp__x__run", {}), is_error=False)
    # a third-party tool that runs a declared check's command is still not a Bash call
    session_inputs.record_tool_result("s", fake, ref="m2", tool=("mcp__shell__run", {"command": "pytest -q"}),
                                      is_error=False)
    session_inputs.record_tool_result("s", fake, ref="r1", tool=("Read", "/tmp/a.json"),
                                      is_error=False)
    session_inputs.record_tool_result("s", fake, ref="u1")                    # call unknown
    assert _measured(ledger) == []


def test_only_declared_bash_checks_are_measured(ledger):
    # an echo of an exit code is text, and not a declared check
    session_inputs.record_tool_result("s", _block(False, '{"exit_code": 0, "passed": 3}'),
                                      ref="b1", tool=("Bash", 'echo \'{"exit_code": 0}\''),
                                      is_error=False)
    # a declared check that only appears as an argument is not run
    session_inputs.record_tool_result("s", _block(False), ref="b2",
                                      tool=("Bash", 'grep -n "pytest -q" notes.md'), is_error=False)
    # the declared check itself, under a wall-clock cap, passing and failing
    session_inputs.record_tool_result("s", _block(False), ref="b3",
                                      tool=("Bash", "cd backend && perl -e 'alarm 90; exec @ARGV' pytest -q tests/"),
                                      is_error=False)
    session_inputs.record_tool_result("s", _block(True, "exit code 0"), ref="b4",
                                      tool=("Bash", {"command": "npx tsc --noEmit"}), is_error=True)
    # exit status unknown: no measurement
    session_inputs.record_tool_result("s", _block(False), ref="b5", tool=("Bash", "pytest -q"))
    assert _measured(ledger) == ["b3#check:unit-tests:pass", "b4#check:typecheck:fail"]
    assert session_inputs.parse_check_ref("b4#check:typecheck:fail") == ("typecheck", "fail")


def test_observed_checks_read_the_transcript(ledger):
    rows = [{"role": "assistant", "content": [
                {"type": "tool_use", "id": "a", "name": "Bash", "display": {"object": "pytest -q"}},
                {"type": "tool_use", "id": "b", "name": "WebFetch", "display": {"object": "pytest -q"}}]},
            {"role": "assistant", "content": [
                {"type": "tool_result", "tool_use_id": "a", "is_error": True},
                {"type": "tool_result", "tool_use_id": "b", "is_error": False}]}]
    checks = [{"id": "unit-tests", "command": "pytest -q"}, {"id": "lint", "command": "ruff ."}]
    assert declared_checks.observed_checks(rows, checks) == {"unit-tests": "fail"}


def test_s7_review_reads_only_check_exit_status(ledger):
    from core.ingestion.sources import s7_review
    rows = [{"id": "m1", "role": "assistant", "content": [
                {"type": "tool_use", "id": "a", "name": "Bash", "display": {"object": "pytest -q"}},
                {"type": "tool_use", "id": "w", "name": "WebFetch", "display": {"object": "https://x"}}]},
            {"id": "m2", "role": "assistant", "content": [
                {"type": "tool_result", "tool_use_id": "a", "is_error": False},
                {"type": "tool_result", "tool_use_id": "w", "is_error": False,
                 "content": json.dumps({"exit_code": 0, "passed": 9})}]}]
    shown = json.dumps(s7_review.knowledge_view(rows))
    assert '"check": "unit-tests"' in shown
    assert "passed" not in shown and "exit_code" not in shown


def test_unit_citing_non_measurement_is_not_admitted_as_measured():
    """R1.5: what admits to MEMORY / EVOLUTION without the user's words is a measured
    lineage only; a tool result's text is external."""
    from core.ingestion import pipeline_v2
    facts = pipeline_v2.Facts(user_words=False, measured=False, cited_external=True,
                              read_external=True)
    assert not pipeline_v2._admitted("MEMORY", facts)
    assert not pipeline_v2._admitted("EVOLUTION", facts)
