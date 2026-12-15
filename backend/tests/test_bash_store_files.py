"""Bash writes to store files are decided without asking (design
docs/design/2026-12-16-approval-model-redesign.md §3.2, invariant 6 of §7).

Real files under a tmp workspace (SWARMWS), the real gate and core.preserve. Invariants:
  - a Bash cp / tee / truncate / rm / mv over an ordinary DDD file whose target the text
    fixes (written out, or a variable the command pins) saves the file first and runs,
    leaving the same saved copy a Write over that file leaves (overwrite_preserve_hook),
    and nobody is asked;
  - a target the text does not fix (an unpinned variable, a glob, a relative path with no
    ``cd`` the command states) is refused, with the way through; nothing is saved;
  - a Bash write to a governance file (a context file read into every prompt) is refused,
    pointing to Edit;
  - a whole Brain or store root is the approval list's (§3.1 item 6): asked, and nothing
    is saved before the person answers;
  - what passed before still passes (a new file, a store file as a copy's source, mkdir).
"""
from __future__ import annotations

import asyncio

import pytest

from core import preserve


@pytest.fixture
def ws(tmp_path, monkeypatch):
    w = tmp_path / "ws"
    doc = w / "Projects" / "X" / "doc.md"
    doc.parent.mkdir(parents=True)
    doc.write_text("irreplaceable\n")
    (w / ".context").mkdir()
    (w / ".context" / "MEMORY.md").write_text("memory\n")
    (w / "Knowledge" / "Library").mkdir(parents=True)
    (tmp_path / "new.md").write_text("new\n")
    monkeypatch.setenv("SWARMWS", str(w))
    monkeypatch.delenv("SWARM_WORKSPACE", raising=False)
    monkeypatch.setenv("SWARM_PRESERVE_DIR", str(tmp_path / "store"))
    monkeypatch.setenv("SWARM_GATE_LOG", str(tmp_path / "gate.jsonl"))
    monkeypatch.setattr("core.security_hooks.get_app_data_dir", lambda: tmp_path / "appdata")
    (tmp_path / "appdata").mkdir()
    return w


def _run(command, cwd, asked=None, answer="deny"):
    from core.permission_manager import PermissionManager
    from core.security_hooks import create_dangerous_command_gate
    pm = PermissionManager()

    async def _wait(request_id, timeout=300):
        if asked is not None:
            asked.append(request_id)
        pm._decided_by[request_id] = "person"
        return answer
    pm.wait_for_permission_decision = _wait  # type: ignore[method-assign]
    gate = create_dangerous_command_gate({"sdk_session_id": "s"}, "s", pm,
                                         enable_human_approval=True)
    return asyncio.run(gate({"tool_name": "Bash", "cwd": str(cwd),
                             "tool_input": {"command": command}}, "tu-1", None))


def _reason(result) -> str:
    return (result.get("hookSpecificOutput") or {}).get("permissionDecisionReason", "")


def _denied(result) -> bool:
    return (result.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny"


def _file_entries():
    return [m for m in preserve.list_entries() if m.get("kind") == "file"]


@pytest.mark.parametrize("cmd", [
    "cp {tmp}/new.md {doc}",
    "D={ws}/Projects/X; cp {tmp}/new.md $D/doc.md",
    "cd {ws} && cp {tmp}/new.md Projects/X/doc.md",
    "tee {doc} < {tmp}/new.md",
    "truncate -s0 {doc}",
    "rm {doc}",
    "mv {doc} {tmp}/moved.md",
])
def test_a_fixed_store_target_is_saved_first_and_runs_unasked(ws, tmp_path, cmd):
    doc = ws / "Projects" / "X" / "doc.md"
    asked: list = []
    result = _run(cmd.format(tmp=tmp_path, doc=doc, ws=ws), tmp_path, asked)
    assert result["decision"] == "approve" and asked == []
    entries = _file_entries()
    assert len(entries) == 1 and entries[0]["target"] == str(doc.resolve())
    assert "SwarmAI saved" in result["hookSpecificOutput"]["additionalContext"]
    # the saved copy brings the original back
    doc.unlink()
    preserve.restore(entries[0]["id"])
    assert doc.read_text() == "irreplaceable\n"


def test_bash_cp_and_write_leave_the_same_saved_copy(ws, tmp_path, monkeypatch):
    """The same file overwritten by Bash cp and by Write: one saved copy each, of the same
    original bytes, by the same function (core.preserve.preserve_file)."""
    from core import overwrite_preserve_hook as oph
    doc = ws / "Projects" / "X" / "doc.md"
    _run(f"cp {tmp_path}/new.md {doc}", tmp_path)
    bash_copy = _file_entries()
    monkeypatch.setenv("SWARM_PRESERVE_DIR", str(tmp_path / "store-write"))
    asyncio.run(oph.create_overwrite_preserve_hook()(
        {"tool_name": "Write", "tool_input": {"file_path": str(doc)}, "cwd": "",
         "session_id": "s"}, "tu-2", None))
    write_copy = _file_entries()
    assert len(bash_copy) == len(write_copy) == 1
    for key in ("kind", "target", "sha256"):
        assert bash_copy[0][key] == write_copy[0][key]


@pytest.mark.parametrize("cmd", [
    "cp {tmp}/new.md $D/Projects/X/doc.md",      # a variable the command does not pin
    "cp {tmp}/new.md Projects/X/doc.md",         # relative, no cd the command states
    "rm {ws}/Projects/X/*.md",                   # a glob
])
def test_an_unfixed_store_target_is_refused_with_the_way_through(ws, tmp_path, cmd):
    asked: list = []
    result = _run(cmd.format(tmp=tmp_path, ws=ws), ws, asked)
    assert _denied(result) and asked == []
    assert "absolute path" in _reason(result) and "Write / Edit" in _reason(result)
    assert preserve.list_entries() == []
    assert (ws / "Projects" / "X" / "doc.md").read_text() == "irreplaceable\n"


@pytest.mark.parametrize("cmd", [
    "cp {tmp}/new.md {ws}/.context/MEMORY.md",
    "rm .context/MEMORY.md",
    "tee -a {ws}/.context/MEMORY.md < /dev/null; cp {tmp}/new.md {ws}/.context/MEMORY.md",
])
def test_a_bash_write_to_a_governance_file_is_refused_pointing_to_edit(ws, tmp_path, cmd):
    asked: list = []
    result = _run(cmd.format(tmp=tmp_path, ws=ws), ws, asked)
    assert _denied(result) and asked == []
    assert "Use Edit" in _reason(result) and "[rule: governance_file]" in _reason(result)
    assert preserve.list_entries() == []


@pytest.mark.parametrize("cmd", [
    "rm -rf {ws}/Projects/X",
    "mv {ws}/Projects/X /tmp/elsewhere",
    "rm -rf Projects/X",
    "rm -rf {ws}/Knowledge/Library",
    "mv .context /tmp/ctx",
    "rm -rf Projects/X  # it's unparseable: the signature in the text counts",
])
def test_a_whole_brain_or_store_root_is_asked_and_not_saved(ws, tmp_path, cmd):
    asked: list = []
    result = _run(cmd.format(ws=ws), ws, asked)
    assert _denied(result) and len(asked) == 1
    assert "User denied" in _reason(result) and "[rule: store_root]" in _reason(result)
    assert preserve.list_entries() == []
    assert (ws / "Projects" / "X" / "doc.md").exists()


def test_an_approved_brain_delete_lets_the_rm_shim_delete_that_path(ws, tmp_path):
    """After the person approves deleting a Brain, the rm shim's approval file names it
    (core/exec_shims.approve_deletes), and only it."""
    from core import exec_shims
    asked: list = []
    result = _run(f"rm -rf {ws}/Projects/X", ws, asked, answer="approve")
    assert result["decision"] == "approve" and len(asked) == 1
    approved = (exec_shims.shim_root() / exec_shims.APPROVED_FILE).read_text().split()
    # <expiry> <the session that approved> <the real path>
    assert approved[1:] == ["s", str((ws / "Projects" / "X").resolve())]


@pytest.mark.parametrize("cmd", [
    "rm -rf /tmp/swarm-build-xyz",
    "cp {tmp}/new.md {ws}/Projects/X/new-file",           # a new file: nothing lost
    "cp {ws}/Projects/X/doc.md /tmp/backup-y",            # the store as a source
    "mkdir -p {ws}/Projects/X/sub",
])
def test_what_passed_before_still_passes(ws, tmp_path, cmd):
    assert _run(cmd.format(tmp=tmp_path, ws=ws), ws) == {"decision": "approve"}
    assert preserve.list_entries() == []


def test_store_actions_per_verb(ws):
    """dd trips its own pattern rule first, so its store action is checked directly."""
    from core.security_hooks import _irreplaceable_store_actions as acts
    p = f"{ws}/Projects/X"
    assert acts(f"dd if=/dev/zero of={p}/doc.md") == {"overwrite"}
    assert acts(f"tee {p}/doc.md < /dev/null") == {"overwrite"}
    assert acts(f"tee -a {p}/doc.md < /dev/null") == set()
    assert acts(f"mv /tmp/a {p}/doc.md") == {"overwrite"}
    assert acts(f"mv {p}/doc.md /tmp/q") == {"move"}
    assert acts(f"find {p} -delete") == {"delete"}
    assert acts(f"cp {p}/doc.md /tmp/q") == set()
