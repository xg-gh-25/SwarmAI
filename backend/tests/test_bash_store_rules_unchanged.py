"""Bash rm / cp / mv / … keep their approval prompt: nothing is saved and allowed.

The save-first change covers only file-tool overwrites and git discards, whose targets
are facts (the tool's file_path; the whole repository). What a Bash rm/cp/mv/tee/dd/
truncate/shred/find -delete destroys can only be guessed from its text, and the shapes
below are the ones where a guess went wrong in an earlier attempt. Invariants:
  - each of them is still asked (the approval wait is faked to "deny"), under its
    rule, and nothing is saved;
  - what the rules let through before still goes through (rm in /tmp, a new file
    copied into a project, a project file copied out as a backup);
  - the irreplaceable_store reason says what the command does: deletes, overwrites
    or moves.
"""
from __future__ import annotations

import pytest

from core import preserve


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    proj = h / ".swarm-ai" / "SwarmWS" / "Projects" / "X"
    proj.mkdir(parents=True)
    (proj / "y").write_text("irreplaceable\n")
    (h / "a").write_text("a\n")
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("SWARM_PRESERVE_DIR", str(tmp_path / "store"))
    monkeypatch.setattr("core.security_hooks.get_app_data_dir", lambda: tmp_path / "appdata")
    (tmp_path / "appdata").mkdir()
    return h


async def _run(command, cwd):
    from core.permission_manager import PermissionManager
    from core.security_hooks import create_dangerous_command_gate
    pm = PermissionManager()

    async def _deny(request_id, timeout=300):
        return "deny"
    pm.wait_for_permission_decision = _deny  # type: ignore[method-assign]
    gate = create_dangerous_command_gate({"sdk_session_id": "s"}, "s", pm,
                                         enable_human_approval=True)
    return await gate({"tool_name": "Bash", "cwd": str(cwd),
                       "tool_input": {"command": command}}, "tu-1", None)


def _reason(result) -> str:
    return (result.get("hookSpecificOutput") or {}).get("permissionDecisionReason", "")


@pytest.mark.asyncio
@pytest.mark.parametrize("cmd, rule", [
    ("rm -rf ~/x(#q:h)", "rm_unresolved_target"),
    ("printf -v HOME %s /x; rm -rf ~/y", "rm_unresolved_target"),
    ("rm -rf $D", "rm_unresolved_target"),
    ("cp a ~/.swarm-ai/SwarmWS/Projects/X/y", "irreplaceable_store"),
    ("mv ~/.swarm-ai/SwarmWS/Projects/X /tmp/elsewhere", "irreplaceable_store"),
    ("rm ~/.swarm-ai/SwarmWS/Projects/X/y", "irreplaceable_store"),
    ("tee ~/.swarm-ai/SwarmWS/Projects/X/y < /dev/null", "irreplaceable_store"),
    ("truncate -s0 ~/.swarm-ai/SwarmWS/Projects/X/y", "irreplaceable_store"),
    ("find ~/.swarm-ai/SwarmWS/Projects/X -name '*' -delete", "irreplaceable_store"),
])
async def test_bash_destroys_are_still_asked_and_not_saved(home, cmd, rule):
    result = await _run(cmd, home)
    assert (result.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny"
    assert "User denied" in _reason(result) and f"[rule: {rule}]" in _reason(result)
    assert preserve.list_entries() == []
    assert (home / ".swarm-ai/SwarmWS/Projects/X/y").read_text() == "irreplaceable\n"


@pytest.mark.asyncio
@pytest.mark.parametrize("cmd", [
    "rm -rf /tmp/swarm-build-xyz",
    "cp a ~/.swarm-ai/SwarmWS/Projects/X/new-file",          # a new file: nothing lost
    "cp ~/.swarm-ai/SwarmWS/Projects/X/y /tmp/backup-y",      # the store as a source
    "mkdir -p ~/.swarm-ai/SwarmWS/Projects/X/sub",
])
async def test_what_passed_before_still_passes(home, cmd):
    assert await _run(cmd, home) == {"decision": "approve"}
    assert preserve.list_entries() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("cmd, words", [
    ("rm ~/.swarm-ai/SwarmWS/Projects/X/y", "deletes an irreplaceable store"),
    ("shred -u ~/.swarm-ai/SwarmWS/Projects/X/y", "deletes an irreplaceable store"),
    ("cp a ~/.swarm-ai/SwarmWS/Projects/X/y", "overwrites an irreplaceable store"),
    ("truncate -s0 ~/.swarm-ai/SwarmWS/Projects/X/y", "overwrites an irreplaceable store"),
    ("shred ~/.swarm-ai/SwarmWS/Projects/X/y", "overwrites an irreplaceable store"),
    ("mv ~/.swarm-ai/SwarmWS/Projects/X /tmp/elsewhere", "moves an irreplaceable store"),
    ("rm ~/.swarm-ai/SwarmWS/Projects/X/y; mv ~/.swarm-ai/SwarmWS/Projects/X /tmp/z",
     "deletes and moves an irreplaceable store"),
])
async def test_the_store_reason_says_what_the_command_does(home, cmd, words):
    reason = _reason(await _run(cmd, home))
    assert words in reason
    assert "deletes or moves" not in reason


def test_store_actions_per_verb(home):
    """dd trips its own pattern rule first, so its store action is checked directly."""
    from core.security_hooks import _irreplaceable_store_actions as acts
    p = "~/.swarm-ai/SwarmWS/Projects/X"
    assert acts(f"dd if=/dev/zero of={p}/y") == {"overwrite"}
    assert acts(f"tee {p}/y < /dev/null") == {"overwrite"}
    assert acts(f"tee -a {p}/y < /dev/null") == set()
    assert acts(f"mv a {p}/y") == {"overwrite"}
    assert acts(f"mv {p}/y /tmp/q") == {"move"}
    assert acts(f"find {p} -delete") == {"delete"}
    assert acts(f"cp {p}/y /tmp/q") == set()
