"""Tests for core/pipeline_expert_agent.py: the pipeline-expert sub-agent type and its gate.

- the agent definition: read-only tools, effort medium, maxTurns the one counter, in the
  session's ClaudeAgentOptions
- expert_type_gate: an EXPERT-ID spawn not typed pipeline-expert is denied (main thread
  only); a correct spawn, a non-expert spawn, a spawn inside a sub-agent, FORCE pass
- maxTurns is the one counter of an expert's loop: build_hooks registers the type gate
  and no gate that counts an expert's tool calls
"""
import asyncio

import pytest

from core import pipeline_expert_agent as pea

EXPERT_PROMPT = "EXPERT-ID: correctness\nAdversarially review this changeset: read /x/correctness.md first; follow it."


def _run(gate, data):
    return asyncio.run(gate(data, "tu", None))


def _spawn(subagent_type, prompt=EXPERT_PROMPT, **extra):
    return {"tool_name": "Agent", "tool_input": {"prompt": prompt, "subagent_type": subagent_type,
                                                  "description": "d"}, **extra}


def _denied(res):
    return (res.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny"


def test_definition_is_read_only_medium_effort_with_a_turn_backstop():
    d = pea.agent_definitions()[pea.PIPELINE_EXPERT]
    assert d.tools == ["Read", "Grep", "Glob", "Bash"]
    assert d.effort == "medium" and d.model == "inherit" and d.maxTurns == pea.EXPERT_MAX_TURNS
    assert "UNCHECKED" in d.prompt and "refused" not in d.prompt


def test_type_gate_denies_an_expert_spawned_as_general_purpose():
    g = pea.create_expert_type_gate()
    res = _run(g, _spawn("general-purpose"))
    assert _denied(res)
    reason = res["hookSpecificOutput"]["permissionDecisionReason"]
    assert 'subagent_type: "pipeline-expert"' in reason and "correctness" in reason
    assert _denied(_run(g, _spawn(None)))           # no type at all = general-purpose


@pytest.mark.parametrize("data", [
    _spawn("pipeline-expert"),
    _spawn("Explore", prompt="Find where the config is loaded"),   # not an expert
    _spawn("general-purpose", agent_id="a1"),                      # inside a sub-agent
    {"tool_name": "Bash", "tool_input": {"command": "ls"}},
])
def test_type_gate_passes_everything_else(data):
    assert _run(pea.create_expert_type_gate(), data) == {}


def test_type_gate_force(monkeypatch):
    monkeypatch.setenv("SWARM_GATE_FORCE", "expert_gate")
    assert _run(pea.create_expert_type_gate(), _spawn("general-purpose")) == {}


def test_type_gate_is_off_when_the_agent_cannot_be_defined(monkeypatch):
    def boom():
        raise ImportError("no sdk")
    monkeypatch.setattr(pea, "agent_definitions", boom)
    assert _run(pea.create_expert_type_gate(), _spawn("general-purpose")) == {}


def test_build_hooks_registers_the_type_gate_and_no_call_counter(monkeypatch):
    from core import hook_builder
    from core.permission_manager import permission_manager
    recorded = []
    original = hook_builder.HookRegistry.register

    def _spy(self, event, hook, name, matcher=None, no_timeout=False):
        recorded.append((event, name, matcher))
        return original(self, event, hook, name, matcher=matcher, no_timeout=no_timeout)

    monkeypatch.setattr(hook_builder.HookRegistry, "register", _spy)
    asyncio.run(hook_builder.build_hooks(
        agent_config={"id": "default"}, enable_skills=False, enable_mcp=False,
        resume_session_id="test-sess", session_context={"sdk_session_id": "test-sess"},
        permission_manager=permission_manager))
    assert ("PreToolUse", "expert_type_gate", "Agent|Task") in recorded
    assert not [r for r in recorded if "expert" in r[1] and r[1] != "expert_type_gate"]
    assert not [r for r in recorded if r[0] == "PreToolUse" and r[2] == "Read|Grep|Glob|Bash"]


def test_session_options_carry_the_agent():
    from core.prompt_builder import _pipeline_expert_agents
    assert list(_pipeline_expert_agents()) == [pea.PIPELINE_EXPERT]
