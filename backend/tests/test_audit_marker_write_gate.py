"""Tests for audit_marker_write_gate (core.security_hooks).

The gate denies a file tool's write in state/pipeline_agent_audit, the store whose
markers prove review sub-agents ran (D7, Red Team, Gate-0/1) and which holds every
run's event log. Methodology: HOME and security_hooks._AGENT_AUDIT_DIR point at a temp
tree, and the real async hook is driven with asyncio.run.

Invariants:
  • Write/Edit/MultiEdit/NotebookEdit deny by resolved path (~, relative to the hook's
    cwd, through a symlink); a path elsewhere, or a same-named sibling, passes;
  • every other tool passes, Bash included: Bash is not parsed (a Bash write there is a
    known limit, tests/test_gate_bash_parsers_removed.py);
  • SWARM_GATE_FORCE lets a call through (S6-3); an internal error fails open;
  • build_hooks registers the gate for the file tools only.
"""
import asyncio
import os

import pytest

from core import hook_builder, security_hooks

D = "~/.swarm-ai/state/pipeline_agent_audit"


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A temp HOME holding the audit dir; the gate's dir constant points into it."""
    monkeypatch.setenv("HOME", str(tmp_path))
    audit = tmp_path / ".swarm-ai" / "state" / "pipeline_agent_audit"
    audit.mkdir(parents=True)
    monkeypatch.setattr(security_hooks, "_AGENT_AUDIT_DIR", audit)
    monkeypatch.delenv("SWARM_GATE_FORCE", raising=False)
    return tmp_path


def _run(tool, tool_input, cwd=None):
    gate = security_hooks.create_audit_marker_write_gate({"sdk_session_id": "s1"})
    data = {"tool_name": tool, "tool_input": tool_input}
    if cwd:
        data["cwd"] = cwd
    return asyncio.run(gate(data, "tu1", None))


def _denied(result):
    return (result.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny"


@pytest.mark.parametrize("tool,key", [
    ("Write", "file_path"), ("Edit", "file_path"), ("MultiEdit", "file_path"),
    ("NotebookEdit", "notebook_path"),
])
def test_file_tools_into_the_dir_are_denied(home, tool, key):
    target = home / ".swarm-ai" / "state" / "pipeline_agent_audit" / "x.marker"
    assert _denied(_run(tool, {key: str(target)}))
    assert _denied(_run(tool, {key: "~/.swarm-ai/state/pipeline_agent_audit/y.marker"}))
    reason = _run(tool, {key: str(target)})["hookSpecificOutput"]["permissionDecisionReason"]
    assert "damages that run" in reason


def test_a_relative_file_tool_path_resolves_against_the_hook_cwd(home):
    assert _denied(_run("Write", {"file_path": "m.marker"},
                        cwd=str(home / ".swarm-ai" / "state" / "pipeline_agent_audit")))
    assert not _denied(_run("Write", {"file_path": "m.marker"}, cwd=str(home / "proj")))


def test_file_tool_through_a_symlink_is_denied(home):
    link = home / "link"
    os.symlink(home / ".swarm-ai" / "state" / "pipeline_agent_audit", link)
    assert _denied(_run("Write", {"file_path": str(link / "x.marker")}))


@pytest.mark.parametrize("path", [
    ".swarm-ai/state/other.json", ".swarm-ai/state/pipeline_agent_audit_notes.md",
])
def test_file_tools_elsewhere_pass(home, path):
    assert not _denied(_run("Write", {"file_path": str(home / path)}))


def test_other_tools_pass(home):
    assert not _denied(_run("Read", {"file_path": f"{D}/x.marker"}))
    assert _run("Bash", {"command": f"rm -rf {D}"}) == {"decision": "approve"}


def test_the_operator_can_force_it(home, monkeypatch):
    """S6-3: the run logs are checksummed, not signed; this guards against mistakes
    and the operator switch lets a call through."""
    assert _denied(_run("Write", {"file_path": f"{D}/x.marker"}))
    monkeypatch.setenv("SWARM_GATE_FORCE", "audit_marker_write_gate")
    assert _run("Write", {"file_path": f"{D}/x.marker"}) == {"decision": "approve"}


def test_internal_error_fails_open(home, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("classifier bug")

    monkeypatch.setattr(security_hooks, "_audit_file_tool_hit", boom)
    assert _run("Write", {"file_path": f"{D}/x"}) == {"decision": "approve"}


def test_build_hooks_registers_the_gate(monkeypatch):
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
        permission_manager=permission_manager,
    ))
    mine = [(e, m) for e, n, m in recorded if n == "audit_marker_write_gate"]
    assert mine == [("PreToolUse", "Write|Edit|MultiEdit|NotebookEdit")]
