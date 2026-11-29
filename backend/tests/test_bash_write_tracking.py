"""Tests for shell writes that bypassed governance and change tracking.

What is tested
--------------
1. Parsers (``core.file_change_classifier``): ``sed -i`` targets and interpreter
   heredoc write CANDIDATES (``python3 - <<'PY' … open(p,'w')``), incl. ``cd`` anchoring
   and the negatives (read-only scripts, ``sed -n``, non-interpreter heredocs).
2. ``governance_file_gate`` advises on Bash commands that write a statutory file
   (sed -i / redirect / heredoc patch) and stays silent otherwise; a Bash write to an
   injected context file is denied (tests/test_context_staging.py).
3. The live emit: a heredoc script's path literals are never reported as writes
   (only explicit write targets are; a literal may be one the script only reads).

Key invariants
--------------
- INV1: heredoc literals are never proof of a write — not by content, not by a timestamp.
- INV2: the statutory tier always approves (advisory); a parse error there never blocks.
"""
from __future__ import annotations

import asyncio
import os

import pytest

from core.file_change_classifier import (
    parse_bash_heredoc_write_candidates,
    parse_bash_write_targets,
)

PATCH = (
    "cd /repo/backend && python3 - <<'PY'\n"
    "p='core/x.py'; s=open(p).read()\n"
    "cfg=open('core/settings.json').read()\n"
    "open(p,'w').write(s)\n"
    "PY"
)


# ── 1. parsers ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("cmd,expected", [
    ("sed -i '' 's/a/b/' backend/context/AGENT.md && cat x.md", ["backend/context/AGENT.md"]),
    ("sed -i.bak -e 's/a/b/' f1.py f2.py", ["f1.py", "f2.py"]),
    ("sed --in-place 's/a/b/' f.py", ["f.py"]),
])
def test_sed_in_place_targets(cmd, expected):
    assert parse_bash_write_targets(cmd) == expected


@pytest.mark.parametrize("cmd", ["sed -n '1,20p' f.py", "sed 's/a/b/' f.py > /dev/null"])
def test_sed_without_in_place_is_not_a_write(cmd):
    assert parse_bash_write_targets(cmd) == []


def test_heredoc_candidates_are_cd_anchored():
    assert parse_bash_heredoc_write_candidates(PATCH) == [
        "/repo/backend/core/x.py", "/repo/backend/core/settings.json",
    ]


@pytest.mark.parametrize("cmd", [
    "python3 - <<'PY'\nimport json; print(json.load(open('a.json')))\nPY",  # read only
    "cat > x.py <<'EOF'\nopen('y.py','w')\nEOF",  # not an interpreter (redirect parser owns it)
    "python3 -c \"open('a.py','w')\"",  # no heredoc
    "",
])
def test_heredoc_negatives(cmd):
    assert parse_bash_heredoc_write_candidates(cmd) == []


def test_heredoc_absolute_path_and_path_write_text():
    cmd = "source .venv/bin/activate && python - <<EOF\nfrom pathlib import Path\nPath('/tmp/out.md').write_text('hi')\nEOF"
    assert parse_bash_heredoc_write_candidates(cmd) == ["/tmp/out.md"]


# ── 2. governance gate on Bash ──────────────────────────────────────────────

async def _gate(cmd):
    from core.security_hooks import create_governance_file_gate

    return await create_governance_file_gate()(
        {"tool_name": "Bash", "tool_input": {"command": cmd}}, None, None
    )


@pytest.mark.parametrize("cmd,label", [
    ("sed -i '' 's/a/b/' backend/context/STEERING.md", "STATUTORY"),
    ("echo x >> /r/backend/skills/s_autonomous-pipeline/stages/build.md", "STATUTORY"),
    ("python3 - <<'PY'\np='backend/context/STEERING.md'\nopen(p,'w').write('x')\nPY", "STATUTORY"),
])
async def test_gate_advises_on_bash_governance_write(cmd, label):
    r = await _gate(cmd)
    assert r["decision"] == "approve"
    assert label in r.get("additionalContext", "")


@pytest.mark.parametrize("cmd", [
    "cat backend/context/SOUL.md",
    "sed -n '1,40p' backend/context/AGENT.md",
    "cat backend/context/STEERING.md",
    "sed -i '' 's/a/b/' backend/core/x.py",
    "",
])
async def test_gate_silent_on_bash_reads_and_other_files(cmd):
    r = await _gate(cmd)
    assert r == {"decision": "approve"}


async def test_gate_never_blocks_on_parser_error(monkeypatch):
    def _boom(_c):
        raise RuntimeError("parser bug")

    monkeypatch.setattr("core.file_change_classifier.parse_bash_write_targets", _boom)
    # a statutory file only gets a reminder, so a parser error there approves (a command
    # naming an injected context file fails closed instead: tests/test_context_staging.py)
    cmd = "sed -i '' 's/a/b/' backend/skills/s_autonomous-pipeline/stages/build.md"
    assert await _gate(cmd) == {"decision": "approve"}


def test_gate_registered_for_bash():
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "core" / "hook_builder.py").read_text()
    assert '"governance_file_gate", matcher="Write|Edit|MultiEdit|NotebookEdit|Bash"' in src


# ── 3. live emit: content confirms the candidate ────────────────────────────

def _drive_tool_call(orch, use, on_tool_run, final):
    """Drive the orchestrator: tool_use → (the tool runs: on_tool_run()) →
    tool_result → final ResultMessage. The tool's side effect happens AFTER the
    tool_use was consumed, as in production."""
    from claude_agent_sdk import ToolResultBlock, UserMessage

    tool_id = use.content[0].id

    class _Client:
        async def query(self, prompt):
            pass

        def receive_response(self):
            async def _gen():
                yield use
                on_tool_run()
                yield UserMessage(content=[
                    ToolResultBlock(tool_use_id=tool_id, content="ok", is_error=False),
                ])
                yield final
            return _gen()

    orch._parent._client = _Client()

    async def _run():
        events = []
        async for ev in orch._read_formatted_response():
            events.append(ev)
        return events

    return asyncio.run(_run())


def test_a_heredoc_literal_is_never_reported_as_a_write(tmp_path, monkeypatch):
    """Heredoc path literals are not tracked as writes: the script really wrote x.py,
    but only explicit write targets (Write/Edit, redirects, sed -i) surface."""
    from claude_agent_sdk import AssistantMessage, ToolUseBlock

    from core.permission_manager import permission_manager
    from tests.test_orchestrator_surface_wiring import _patch_boundaries
    from tests.test_tool_call_leak_guard import _make_orchestrator, _make_result_message

    permission_manager.clear_session("sess-test")
    _patch_boundaries(monkeypatch, review_worthy=True, kind="source")
    monkeypatch.setattr(
        "routers.workspace_api.resolve_path_to_physical",
        lambda raw, _ws: {"relative": os.path.basename(raw), "absolute": raw},
    )
    written = tmp_path / "x.py"
    written.write_text("old")
    cmd = f"cd {tmp_path} && python3 - <<'PY'\nopen('x.py','w').write('n')\nPY"
    use = AssistantMessage(content=[ToolUseBlock(id="tu-0", name="Bash", input={"command": cmd})], model="m")
    orch = _make_orchestrator()
    try:
        events = _drive_tool_call(orch, use, lambda: written.write_text("new"), _make_result_message())
    finally:
        permission_manager.clear_session("sess-test")
    assert not [e for e in events if e.get("type") == "file_changed"]


def test_no_heredoc_snapshot_hook():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "core" / "hook_builder.py").read_text()
    assert "heredoc_write_snapshot" not in src
    assert not (Path(__file__).resolve().parents[1] / "core" / "write_snapshot.py").exists()
