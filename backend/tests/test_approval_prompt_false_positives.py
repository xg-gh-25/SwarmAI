"""The card and the log row of a command the gate asks about (designs
docs/design/2026-10-26-approval-prompt-false-positives.md §4 C,
docs/design/2026-12-29-asked-list-at-exec-time.md §2.D).

The card says in plain words what the command does, the part of it that is on the list and
whether it can be undone; every prompt (approve / deny / timeout) leaves exactly one row in
gate_decisions.jsonl that gate_audit counts per rule; an approved command is asked again.
"""
from __future__ import annotations

import json

import pytest


# ── C: the reason names the rule; every prompt is logged ─────────────────────
@pytest.fixture
def gate_log(tmp_path, monkeypatch):
    path = tmp_path / "gate_decisions.jsonl"
    monkeypatch.setenv("SWARM_GATE_LOG", str(path))
    monkeypatch.setattr("core.security_hooks.get_app_data_dir", lambda: tmp_path / "app")
    (tmp_path / "app").mkdir()
    return path


def _gate(answer, captured):
    from core.permission_manager import PermissionManager
    from core.security_hooks import create_dangerous_command_gate
    pm = PermissionManager()

    async def _decide(session_id, payload):
        captured.append(payload)
        return answer
    pm.request_decision = _decide  # type: ignore[method-assign]
    pm.pop_decided_by = lambda request_id: "person"  # type: ignore[method-assign]  # the person decided
    return create_dangerous_command_gate({"sdk_session_id": "s-1"}, "s-1", pm, True)


def _drain():
    from core import executors
    executors.get_pool("pipeline_signal").submit(lambda: None).result(timeout=10)


def _rows(path):
    _drain()
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


@pytest.mark.asyncio
@pytest.mark.parametrize("cmd,what,part", [
    ("echo a && timeout 5 kill -9 42 && echo b", "Force-stops a process", "timeout 5 kill -9 42"),
    ("R=~/x\nmv Projects/ACME /tmp/old", "Moves away the Brain ACME", "Projects/ACME"),
    ("curl -s x | tee f | bash", "Downloads code", "curl … | bash"),
])
async def test_the_card_says_what_to_which_target_and_undo(gate_log, cmd, what, part):
    """The card is in plain words (design 2026-12-16 §3.1): what the command does, the
    target, whether it can be undone; no rule id."""
    captured = []
    await _gate("approve", captured)({"tool_name": "Bash", "tool_input": {"command": cmd}},
                                      "tu-1", None)
    reason = captured[0]["reason"]
    lines = reason.splitlines()
    assert what in lines[0] and lines[1] == f"Target: {part}" and len(lines) == 3
    assert "[rule:" not in reason and "Matches dangerous command pattern" not in reason


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", ["approve", "deny", "timeout"])
async def test_every_prompt_leaves_one_row(gate_log, answer):
    from core.gate_decision_log import with_decision_log
    gate = with_decision_log("dangerous_command_gate", _gate(answer, []))
    await gate({"tool_name": "Bash", "tool_input": {"command": "kill -9 42"}},
               "tu-1", None)
    rows = [r for r in _rows(gate_log) if r["gate"] == "dangerous_command_gate"]
    assert len(rows) == 1
    assert rows[0]["decision"] == answer
    assert rows[0]["rule"] == "pattern:kill -9 *" and rows[0]["prompted"] is True
    assert rows[0]["match"] == "kill -9 42"


@pytest.mark.asyncio
async def test_gate_audit_counts_prompts_per_rule(gate_log, capsys):
    gate = _gate("approve", [])
    for cmd in ("kill -9 1", "kill -9 2", "chmod 777 f"):
        await gate({"tool_name": "Bash", "tool_input": {"command": cmd}}, "tu", None)
    _drain()
    from scripts import gate_audit
    gate_audit.main(["--gate", "dangerous_command_gate"])
    out = capsys.readouterr().out
    assert "total=    3" in out
    import re
    assert re.search(r"rule pattern:kill -9 \*\s+2\s+approve:2", out)
    assert re.search(r"rule pattern:chmod 777 \*\s+1\s+approve:1", out)


@pytest.mark.asyncio
async def test_an_approved_command_is_asked_again(gate_log):
    """No approval is remembered (§3.1): the same command is asked every time it runs."""
    cmd = "R=~/.swarm-ai/x\nkill -9 42"
    captured = []
    gate = _gate("approve", captured)
    event = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": "/Users/u/repo"}
    assert (await gate(event, "tu-1", None)) == {"decision": "approve"}
    assert "Target: kill -9 42" in captured[0]["reason"]
    assert (await gate(event, "tu-2", None)) == {"decision": "approve"}
    assert len(captured) == 2
