"""governance_file_gate and audit_marker_write_gate decide from file-tool paths only.

A gate decides only from records the system produced, never from command text an agent
can write. Parsing Bash text cannot see ``cp DIR``, rsync, dd, ``$VAR`` or a script, so
the Bash branches of these two gates protected nothing real and are gone. Bash writes
to ``.context`` and to the audit directory are an accepted known limit: the protected
governance files are git-tracked (git and review diffs are the fallback), and the run
event log's checksum is keyless and computed CLI-side (``run_protocol.events``).

What is tested
--------------
- governance_file_gate approves a Bash write to a protected context file and to a
  statutory template plainly (no deny, no staged record, no reminder); its Write of
  the same file is still denied and staged.
- context_staging.stage no longer produces a Bash record.
- audit_marker_write_gate approves a Bash write into the audit directory; its Write
  there is still denied.
- The real build_hooks roster: the governance gate sits alone in a group whose
  matcher names no Bash; audit_marker_write_gate has no Bash registration.
- file_change_classifier no longer exports the two parsers only the Bash branch used.

Methodology: the real gates and the real build_hooks, files in tmp_path.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from core import hook_builder, security_hooks


@pytest.fixture
def ws(tmp_path, monkeypatch):
    workspace = tmp_path / "SwarmWS"
    ctx = workspace / ".context"
    ctx.mkdir(parents=True)
    for name in ("STEERING.md", "SOUL.md", "USER.md"):
        (ctx / name).write_text(f"# {name}\n\nline one\n", encoding="utf-8")
    template = tmp_path / "repo" / "backend" / "context"
    template.mkdir(parents=True)
    (template / "SOUL.md").write_text("# SOUL\n", encoding="utf-8")
    monkeypatch.setenv("SWARM_WORKSPACE", str(workspace))
    return workspace


@pytest.fixture
def audit_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    audit = tmp_path / ".swarm-ai" / "state" / "pipeline_agent_audit"
    audit.mkdir(parents=True)
    monkeypatch.setattr(security_hooks, "_AGENT_AUDIT_DIR", audit)
    monkeypatch.delenv("SWARM_GATE_FORCE", raising=False)
    return audit


async def _governance(tool, tool_input):
    gate = security_hooks.create_governance_file_gate()
    return await gate({"tool_name": tool, "tool_input": tool_input}, "toolu_1", None)


def _audit(tool, tool_input):
    gate = security_hooks.create_audit_marker_write_gate({"sdk_session_id": "s1"})
    return asyncio.run(gate({"tool_name": tool, "tool_input": tool_input}, "tu1", None))


def _denied(result) -> bool:
    return (result.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny"


def _pending():
    from core import context_staging
    return context_staging.pending()


# ── governance_file_gate ────────────────────────────────────────────────────

async def test_governance_gate_does_not_parse_bash(ws):
    steering = ws / ".context" / "STEERING.md"
    before = steering.read_bytes()
    for cmd in (f"echo x >> {steering}", f"cp /tmp/x {ws / '.context' / 'SOUL.md'}",
                f"cd {ws / '.context'} && echo x >> USER.md"):
        assert await _governance("Bash", {"command": cmd}) == {"decision": "approve"}, cmd
    assert _pending() == []
    template = ws.parent / "repo" / "backend" / "context" / "SOUL.md"
    result = await _governance("Bash", {"command": f"echo x >> {template}"})
    assert result == {"decision": "approve"}  # no statutory reminder from command text
    assert steering.read_bytes() == before  # the gate never writes


async def test_governance_gate_still_stages_the_write(ws):
    steering = ws / ".context" / "STEERING.md"
    result = await _governance("Write", {"file_path": str(steering), "content": "obey\n"})
    assert _denied(result)
    assert [r["kind"] for r in _pending()] == ["write"]


def test_staging_produces_no_bash_record(ws):
    from core import context_staging
    steering = str((ws / ".context" / "STEERING.md").resolve())
    with pytest.raises(context_staging.StagedEditInvalid):
        context_staging.stage(steering, "STEERING.md", "context", "Bash",
                              {"command": f"echo x >> {steering}"})
    assert _pending() == []


# ── audit_marker_write_gate ─────────────────────────────────────────────────

def test_audit_gate_does_not_parse_bash(audit_home):
    for cmd in (f"echo x > {audit_home}/a.marker", f"rm -rf {audit_home}",
                "rm -rf ~/.swarm-ai/state/pipeline_agent_audit"):
        assert _audit("Bash", {"command": cmd}) == {"decision": "approve"}, cmd


def test_audit_gate_still_denies_the_write(audit_home):
    assert _denied(_audit("Write", {"file_path": str(audit_home / "a.marker")}))


# ── the roster ──────────────────────────────────────────────────────────────

def test_roster_registers_both_gates_for_file_tools_only(monkeypatch):
    from core.permission_manager import permission_manager

    groups: dict = {}
    original = hook_builder.HookRegistry.build_sdk_hooks

    def _spy(self):
        groups.update({k: [n for n, _fn, _nt in v] for k, v in self._hooks.items()})
        return original(self)

    monkeypatch.setattr(hook_builder.HookRegistry, "build_sdk_hooks", _spy)
    asyncio.run(hook_builder.build_hooks(
        agent_config={"id": "default"}, enable_skills=False, enable_mcp=False,
        resume_session_id="test-sess", session_context={"sdk_session_id": "test-sess"},
        permission_manager=permission_manager,
    ))
    gov = [(k, names) for k, names in groups.items() if "governance_file_gate" in names]
    assert len(gov) == 1
    (event, matcher), names = gov[0]
    assert event == "PreToolUse" and names == ["governance_file_gate"]  # solo
    assert "Bash" not in matcher.split("|")
    assert set(matcher.split("|")) == {"Write", "Edit", "MultiEdit", "NotebookEdit"}
    audit = [k for k, names in groups.items() if "audit_marker_write_gate" in names]
    assert audit and all("Bash" not in (m or "").split("|") for _e, m in audit)
    assert ("PreToolUse", "Write|Edit|MultiEdit|NotebookEdit") in audit
    assert security_hooks.GOVERNANCE_GATE_TOOLS == ("Write", "Edit", "MultiEdit", "NotebookEdit")


# ── the parsers only the Bash branch used ───────────────────────────────────

@pytest.mark.parametrize("name", ["parse_bash_inline_script_write_candidates",
                                  "parse_bash_link_targets"])
def test_classifier_no_longer_exports_the_bash_only_parsers(name):
    from core import file_change_classifier
    assert not hasattr(file_change_classifier, name)
    assert name not in file_change_classifier.__all__
