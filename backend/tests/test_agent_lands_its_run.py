"""A run's own agent lands it with run-land (or records landed-as) without asking the
person, like a native commit; deleting a snapshot and accepting a finding still ask.
And a file written from a heredoc is not asked about for the text it holds.

Questions: does a one-command run-land of a landing request pass with no prompt and
leave the agent's authorization for the approved phase; do the other actions and a
composed line still ask; is a heredoc's body data, and what stands outside it judged?"""
from __future__ import annotations

import asyncio

import pytest

from core import security_hooks as sh
from core.worktree_write_gate import v1_command
from tests.test_project_agent_session import _PM

LAND = v1_command("run-land --project P --run-id run_aaaaaaaa --request land_abcdef0123456789 "
                  "--message 'fix: x\n\nCo-Authored-By: Swarm <swarm@swarmai.dev>'")


def _gate(pm):
    return sh.create_dangerous_command_gate({"sdk_session_id": "s"}, "s", pm, True)


def _run(gate, command, tool_use_id="t1", **extra):
    return asyncio.run(gate({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": "/tmp",
                             **extra}, tool_use_id, None))


@pytest.mark.parametrize("action", ["land", "confirm_landed"])
def test_the_runs_agent_lands_it_without_asking(monkeypatch, action):
    monkeypatch.setattr(sh, "_v1_request_action", lambda c: action)
    pm = _PM(decision="deny")
    assert _run(_gate(pm), LAND) == {"decision": "approve"}
    assert pm.asked == []
    assert sh.consume_land_approval("t1", LAND) == "host"       # the agent's, not the person's


# landing WITHOUT its tests is the person's (AGENT_AUTHORIZED_ACTIONS), never the run's agent's
@pytest.mark.parametrize("action", ["land_skip_tests", "discard_snapshot", "accept_finding", None])
def test_deleting_a_snapshot_or_accepting_a_finding_still_asks(monkeypatch, action):
    monkeypatch.setattr(sh, "_v1_request_action", lambda c: action)
    pm = _PM(decision="approve")
    _run(_gate(pm), LAND)
    assert len(pm.asked) == 1


def test_a_sub_agent_does_not_land_the_run(monkeypatch):
    monkeypatch.setattr(sh, "_v1_request_action", lambda c: "land")
    pm = _PM(decision="approve")
    _run(_gate(pm), LAND, agent_id="sub-1")
    assert len(pm.asked) == 1


def test_a_landing_is_the_agents_on_a_dispatched_task_and_with_approvals_off(monkeypatch):
    from core.project_agent_session import set_pin
    monkeypatch.setattr(sh, "_v1_request_action", lambda c: "land")
    ctx = {"sdk_session_id": "s"}
    set_pin(ctx, {"brain": "Lib", "mode": "code-change", "revision": "r", "profile": None,
                  "reserved": [], "gates": [], "gates_digest": "d"})
    pm = _PM(decision="deny")
    assert _run(sh.create_dangerous_command_gate(ctx, "s", pm, True), LAND) == {"decision": "approve"}
    assert _run(sh.create_dangerous_command_gate({"sdk_session_id": "s"}, "s", _PM(), False), LAND) \
        == {"decision": "approve"}
    assert pm.asked == []


def test_a_composed_line_is_not_one_landing(monkeypatch):
    from types import SimpleNamespace

    from core import pipeline_human
    from core.run_protocol import landing
    monkeypatch.setattr(pipeline_human, "load_engine", lambda run_id: SimpleNamespace(store=None))
    monkeypatch.setattr(landing, "request_event", lambda store, rid: {"request": {"action": "land"}})
    assert sh._v1_request_action(LAND) == "land"                     # the request is readable
    assert sh._v1_request_action(LAND + " && echo done") is None
    assert sh._v1_request_action(f"echo $(date) && {LAND}") is None
    assert sh._v1_request_action(LAND + " --request discard_0123456789abcdef") is None   # two ids


@pytest.mark.parametrize("command, asked", [
    ("cat > /tmp/t.py <<'EOF'\nkill -9 1; echo x > /etc/hosts\nEOF\npython3 /tmp/t.py", 0),
    ("tee notes.md <<'EOF'\nkill -9 1\nEOF", 0),
    ("cat > x.py <<'EOF'\nok\nEOF\nkill -9 1", 1),                         # outside the body
])
def test_a_file_written_from_a_heredoc_is_not_asked_about_its_text(command, asked):
    pm = _PM(decision="deny")
    _run(_gate(pm), command)
    assert len(pm.asked) == asked


@pytest.mark.parametrize("command", [
    "cat > n.md <<EOF\n$(cat x)\nEOF",          # unquoted: expanded
    "cat > n.md <<\\EOF\nplain\nEOF\n./run.sh",
])
def test_a_body_the_shell_expands_or_may_run_is_left_for_the_rules(command):
    """What a person's own pattern and the check of their approval stores read."""
    assert sh._command_as_run(command) == command
