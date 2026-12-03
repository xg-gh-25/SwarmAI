"""overwrite_preserve_hook: a file tool overwriting an existing governed workspace file
saves it first and goes ahead; nothing else is saved; a failed save still writes.

Real files under a tmp workspace (SWARMWS), the real hook and core.preserve; the
gate decision log points at a tmp file. Invariants:
  - Write / Edit / MultiEdit / NotebookEdit over an existing file under Projects/,
    Knowledge/Library/ or .context/ → approved, the file's bytes are saved BEFORE the
    call (restore brings them back), the agent gets the restore command;
  - a new file, a file outside those stores, a governance context file (staged by
    governance_file_gate) → plain approve, nothing saved;
  - a save that fails (a limit, an error, a timeout) → still approved, the agent is
    told it was not saved, and one gate_decisions.jsonl row says so.
"""
from __future__ import annotations

import asyncio
import json
import time

import pytest

from core import overwrite_preserve_hook as oph
from core import preserve


@pytest.fixture
def ws(tmp_path, monkeypatch):
    w = tmp_path / "ws"
    for d in ("Projects/P/2-understanding", "Knowledge/Library", "Knowledge/Notes", ".context"):
        (w / d).mkdir(parents=True)
    monkeypatch.setenv("SWARMWS", str(w))
    monkeypatch.delenv("SWARM_WORKSPACE", raising=False)
    monkeypatch.setenv("SWARM_PRESERVE_DIR", str(tmp_path / "store"))
    monkeypatch.setenv("SWARM_GATE_LOG", str(tmp_path / "gate.jsonl"))
    return w


def _call(tool, path, cwd=""):
    key = "notebook_path" if tool == "NotebookEdit" else "file_path"
    return asyncio.run(oph.create_overwrite_preserve_hook()(
        {"tool_name": tool, "tool_input": {key: str(path)}, "cwd": str(cwd), "session_id": "s1"},
        "tu-1", None))


def _note(result) -> str:
    return (result.get("hookSpecificOutput") or {}).get("additionalContext", "")


def _rows(log, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:     # the row is written on a worker thread
        if log.exists() and log.read_text().strip():
            return [json.loads(x) for x in log.read_text().splitlines()]
        time.sleep(0.05)
    return []


@pytest.mark.parametrize("tool", ["Write", "Edit", "MultiEdit", "NotebookEdit"])
@pytest.mark.parametrize("rel", ["Projects/P/2-understanding/TECH.md",
                                 "Knowledge/Library/ref.md", ".context/notes-extra.md"])
def test_an_overwrite_of_an_existing_governed_file_is_saved_first(ws, tool, rel):
    f = ws / rel
    f.write_text("before\n")
    result = _call(tool, f)
    assert result["decision"] == "approve"
    entries = preserve.list_entries()
    assert len(entries) == 1 and entries[0]["target"] == str(f.resolve())
    assert preserve.restore_command(entries[0]["id"]) in _note(result)
    f.write_text("after the tool wrote\n")         # what the tool then does
    preserve.restore(entries[0]["id"])
    assert f.read_text() == "before\n"


def test_relative_path_and_symlink_are_resolved(ws, tmp_path):
    f = ws / "Projects/P/x.md"
    f.write_text("x\n")
    assert _call("Edit", "x.md", cwd=ws / "Projects/P")["decision"] == "approve"
    link = tmp_path / "outside-link.md"
    link.symlink_to(f)
    f.write_text("y\n")
    _call("Write", link)                            # the write lands in the project file
    targets = {m["target"] for m in preserve.list_entries()}
    assert targets == {str(f.resolve())} and len(preserve.list_entries()) == 2


@pytest.mark.parametrize("make", [
    lambda w: w / "Projects/P/new-file.md",              # does not exist yet
    lambda w: w / "Knowledge/Notes/n.md",                # outside the governed stores
    lambda w: w / "Projects",                            # a directory
])
def test_nothing_to_lose_is_not_saved(ws, make):
    p = make(ws)
    if p.name == "n.md":
        p.write_text("n\n")
    assert _call("Write", p) == {"decision": "approve"}
    assert preserve.list_entries() == []


def test_a_governance_file_is_left_to_its_gate(ws):
    f = ws / ".context" / "MEMORY.md"
    f.write_text("memory\n")
    assert _call("Edit", f) == {"decision": "approve"}
    assert preserve.list_entries() == []


def test_other_tools_pass(ws):
    f = ws / "Projects/P/x.md"
    f.write_text("x")
    assert _call("Read", f) == {"decision": "approve"}
    assert preserve.list_entries() == []


@pytest.mark.parametrize("break_it", ["limit", "error", "timeout"])
def test_a_failed_save_still_writes_says_so_and_is_logged(ws, tmp_path, monkeypatch,
                                                          break_it):
    f = ws / "Projects/P/big.md"
    f.write_text("0123456789" * 10)
    if break_it == "limit":
        monkeypatch.setattr(preserve, "MAX_FILE_BYTES", 10)
    elif break_it == "error":
        def boom(*a, **k):
            raise OSError("disk on fire")
        monkeypatch.setattr(preserve, "preserve_file", boom)
    else:
        monkeypatch.setattr(oph, "_TIMEOUT_S", 0.05)
        monkeypatch.setattr(preserve, "preserve_file", lambda *a, **k: time.sleep(0.5))
    result = _call("Write", f)
    assert result["decision"] == "approve"
    assert "could not save" in _note(result) and "unsaved" in _note(result)
    rows = _rows(tmp_path / "gate.jsonl")
    assert len(rows) == 1
    row = rows[0]
    assert row["gate"] == "overwrite_preserve_hook" and row["decision"] == "unpreserved"
    assert row["source"] == "gate" and row["decided_by"] == "gate" and row["prompted"] is False
    assert row["match"] == str(f.resolve())


def test_build_hooks_registers_it_solo_on_the_file_tools(monkeypatch):
    """Registered by build_hooks, under a matcher string no other hook uses (so it is
    never cut by another group's 5 s chain), naming the four file tools."""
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
        permission_manager=permission_manager,
    ))
    mine = [(e, m) for e, n, m in recorded if n == "overwrite_preserve_hook"]
    assert mine == [("PreToolUse", oph.MATCHER)]
    assert set(oph.MATCHER.split("|")) == {"Write", "Edit", "MultiEdit", "NotebookEdit"}
    assert [n for e, n, m in recorded if m == oph.MATCHER] == ["overwrite_preserve_hook"]
