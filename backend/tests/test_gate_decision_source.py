"""gate_decisions.jsonl says where each decision came from (source), who made it
(decided_by) and whether anyone was asked (prompted).

The real dangerous_command_gate / external_approval_gate / with_decision_log write to a
tmp log. Invariants:
  - a dispatched task's denial of a person-class command: source dispatched_task,
    decided_by gate, prompted false (nobody was asked);
  - a session with human approval off: source approval_disabled, prompted false;
  - an answered prompt: source = who answered (person / host), prompted true; a
    timeout: source timeout, decided_by null;
  - a gate's own denial logged by the wrapper: source gate, decided_by gate;
  - scripts/gate_decisions_report.py counts rules by source and prompted.
"""
from __future__ import annotations

import asyncio
import json
import time

import pytest

#: on the approval list (design 2026-12-16 §3.1 item 6): deleting a whole Brain
STORE_RM = "mv Projects/X /tmp/x"


@pytest.fixture
def log(tmp_path, monkeypatch):
    p = tmp_path / "gate.jsonl"
    monkeypatch.setenv("SWARM_GATE_LOG", str(p))
    h = tmp_path / "home"
    (h / ".swarm-ai/SwarmWS/Projects/X").mkdir(parents=True)
    (h / ".swarm-ai/SwarmWS/Projects/X/y").write_text("y")
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setattr("core.security_hooks.get_app_data_dir", lambda: tmp_path / "appdata")
    (tmp_path / "appdata").mkdir()
    return p


def _rows(p, n=1, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if p.exists():
            rows = [json.loads(x) for x in p.read_text().splitlines() if x.strip()]
            if len(rows) >= n:
                return rows
        time.sleep(0.05)
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def _gate(answer="deny", by="person", approval=True):
    from core.permission_manager import PermissionManager
    from core.security_hooks import create_dangerous_command_gate
    pm = PermissionManager()

    async def _wait(request_id, timeout=300):
        return answer
    pm.wait_for_permission_decision = _wait  # type: ignore[method-assign]
    pm.pop_decided_by = lambda request_id: by  # type: ignore[method-assign]
    return create_dangerous_command_gate({"sdk_session_id": "s"}, "s", pm,
                                         enable_human_approval=approval)


def _call(gate, command):
    return asyncio.run(gate({"tool_name": "Bash", "cwd": "/", "session_id": "s",
                             "tool_input": {"command": command}}, "tu-1", None))


def _pin(monkeypatch):
    import core.project_agent_session as pas

    async def _current_pin(ctx):
        return {"reserved": [], "broken": False}
    monkeypatch.setattr(pas, "current_pin", _current_pin)


def test_dispatched_task_denial_is_not_a_prompt(log, monkeypatch):
    _pin(monkeypatch)
    out = _call(_gate(), STORE_RM)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    row = _rows(log)[0]
    assert row["decision"] == "deny" and row["rule"] == "store_root"
    assert row["source"] == "dispatched_task" and row["decided_by"] == "gate"
    assert row["prompted"] is False


def test_approval_disabled_denial_is_not_a_prompt(log):
    _call(_gate(approval=False), STORE_RM)
    row = _rows(log)[0]
    assert row["source"] == "approval_disabled" and row["prompted"] is False
    assert row["decided_by"] == "gate"


@pytest.mark.parametrize("answer, by, source, decided_by, decision", [
    ("deny", "person", "person", "person", "deny"),
    ("approve", "person", "person", "person", "approve"),
    ("approve", "host", "host", "host", "approve"),
    ("timeout", None, "timeout", None, "timeout"),
])
def test_an_answered_prompt_says_who_answered(log, answer, by, source, decided_by, decision):
    _call(_gate(answer=answer, by=by), STORE_RM)
    row = _rows(log)[0]
    assert row["prompted"] is True and row["source"] == source
    assert row["decided_by"] == decided_by and row["decision"] == decision


def test_external_gate_dispatched_denial_is_logged_unprompted(log, monkeypatch):
    from core.permission_manager import PermissionManager
    from core.security_hooks import create_external_approval_gate
    _pin(monkeypatch)
    gate = create_external_approval_gate({"sdk_session_id": "s"}, "s", PermissionManager())
    out = asyncio.run(gate({"tool_name": "mcp__slack__send_message", "tool_input": {}},
                           "tu-1", None))
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    row = _rows(log)[0]
    assert row["gate"] == "external_approval_gate" and row["source"] == "dispatched_task"
    assert row["prompted"] is False


def test_wrapper_rows_are_the_gates_own(log):
    from core.gate_decision_log import with_decision_log

    async def deny(i, t, c):
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                       "permissionDecision": "deny",
                                       "permissionDecisionReason": "no"}}
    asyncio.run(with_decision_log("g", deny)({"tool_name": "Bash",
                                               "tool_input": {"command": "x"}}, None, None))
    row = _rows(log)[0]
    assert row["source"] == "gate" and row["decided_by"] == "gate" and row["prompted"] is False


def test_report_counts_by_source(log, monkeypatch, capsys):
    import scripts.gate_decisions_report as rep
    recs = [{"gate": "dangerous_command_gate", "rule": "irreplaceable_store",
             "decision": "deny", "source": "dispatched_task", "prompted": False,
             "decided_by": "gate"},
            {"gate": "dangerous_command_gate", "rule": "irreplaceable_store",
             "decision": "approve", "source": "person", "prompted": True,
             "decided_by": "person"},
            {"gate": "dangerous_command_gate", "rule": "irreplaceable_store",
             "decision": "deny", "prompted": True},              # an old row
            {"gate": "x", "decision": "force_bypass"}]
    log.write_text("".join(json.dumps(r) + "\n" for r in recs))
    rows = rep.summarize(recs)
    row = rows[("dangerous_command_gate", "irreplaceable_store")]
    assert row["total"] == 3 and row["prompted"] == 2
    assert row["source"] == {"dispatched_task": 1, "person": 1, "unrecorded": 1}
    assert ("x", "-") not in rows
    assert rep.main(["--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out[0]["source"]["dispatched_task"] == 1
    assert rep.main([]) == 0
    assert "prompted=    2" in capsys.readouterr().out
