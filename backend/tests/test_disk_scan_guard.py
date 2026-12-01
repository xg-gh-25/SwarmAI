"""disk_scan_guard: a recursive search or listing rooted at the whole disk or a home folder.

Questions these tests answer: does the guard deny every listed command (find, grep -r and
its spellings, rg, ag, ls -R, du, tree) on every listed root (/, ~, $HOME, ${HOME},
/Users, /Users/<name>, /Volumes, /System/Volumes/Data, with or without a trailing slash),
including the two recorded incident commands; does it let through everything else (the
same commands on a repository or any deeper folder, find / -maxdepth 1, grep -r foo .,
ls /, a grep whose pattern is "/"); does the operator switch let a call through; does it
fail open; and is it registered on the Bash matcher beside background_command_guard.
The hook is called the way the SDK calls it.
"""
from __future__ import annotations

import asyncio

import pytest

from core.disk_scan_guard import disk_scan_guard, scan_root

ROOTS = ["/", "~", "$HOME", "${HOME}", "/Users", "/Users/alice", "/Volumes",
         "/System/Volumes/Data",
         "~/", "$HOME/", "${HOME}/", "/Users/", "/Users/alice/", "/Volumes/",
         "/System/Volumes/Data/", '"$HOME"', "'/'",
         # every entry of a root, or the root written with a trailing dot
         "~/*", "/*", "$HOME/*", "/Users/alice/*", "~/.", "/.", "~/.*", "/*/", "$HOME/.*",
         # Linux homes
         "/home", "/home/bob", "/home/bob/"]

COMMANDS = [
    "find {r} -name '*.py'",
    "find {r} -type f",
    "grep -r foo {r}",
    "grep -R foo {r}",
    "grep -rl foo {r}",
    "grep -rln foo --include=writer.py {r}",
    "grep --recursive foo {r}",
    "egrep -r foo {r}",
    "rg foo {r}",
    "rg --files {r}",
    "ag foo {r}",
    "ls -R {r}",
    "ls -laR {r}",
    "du -sh {r}",
    "tree {r}",
]


def _call(command: str, tool: str = "Bash") -> dict:
    return asyncio.run(disk_scan_guard(
        {"tool_name": tool, "tool_input": {"command": command}, "cwd": "/tmp"}, None, None))


def _denied(command: str) -> bool:
    out = _call(command).get("hookSpecificOutput") or {}
    return out.get("permissionDecision") == "deny"


@pytest.mark.parametrize("root", ROOTS)
@pytest.mark.parametrize("template", COMMANDS)
def test_root_scans_are_denied(template, root):
    assert _denied(template.format(r=root)), template.format(r=root)


@pytest.mark.parametrize("command", [
    # the two commands recorded on 2026-11-30 (a review expert looking for its worktree)
    'git worktree list | head; grep -rln "_folded_span" --include=governed_edit.py / '
    '2>/dev/null | head -5',
    'grep -rln "_unmark_holds" --include=writer.py / 2>/dev/null | head -5',
    # wrappers and chains are seen through
    "timeout 60 find / -name x",
    "sudo du -sh /Users/alice",
    "cd /tmp && find ~ -name '*.log'",
    "find -L / -name x",
    "grep -d recurse foo /",
    "rg -g '*.py' foo ~",
    "find / -maxdepth 3 -name x",
    "grep -r foo src /",
])
def test_recorded_and_wrapped_forms_are_denied(command):
    assert _denied(command)


def test_the_denial_says_why_and_what_to_do_instead():
    out = _call("find / -name x")["hookSpecificOutput"]
    reason = out["permissionDecisionReason"]
    assert "Photos" in reason and "minutes" in reason
    assert "git worktree list" in reason and "mdfind -onlyin" in reason
    assert out["hookEventName"] == "PreToolUse"


@pytest.mark.parametrize("command", [
    # the same commands on a repository or a deeper folder
    "find /Users/alice/code/repo -name '*.py'",
    "find ~/code/repo -name x",
    "find $HOME/code -name x",
    "find /Users/alice/Library/Logs -name x",
    "grep -rn foo /Users/alice/code/repo",
    "grep -rn foo ~/code",
    "rg foo /Users/alice/code/repo",
    "rg foo backend/core",
    "ag foo ./src",
    "ls -R ./desktop/src",
    "du -sh node_modules",
    "du -sh /Users/alice/code",
    "tree backend/core",
    "find /Volumes/External/photos -name x",
    "find /System/Volumes/Data/tmp -name x",
    # shallow or not recursive at all
    "find / -maxdepth 1 -name x",
    "find / -maxdepth 0",
    "find ~ -maxdepth 1 -name '.zshrc'",
    "tree -L 1 /",
    "ls /",
    "ls -la ~",
    "ls /Users",
    "grep foo /etc/hosts",
    "grep -r foo .",
    "grep -r foo",
    "find . -name x",
    # the pattern is "/", not the start directory
    "grep -r / src",
    "rg / src",
    "grep -rn -e foo src",
    # a long option that only starts like --file / --regexp does not give the pattern
    "grep -r --files-with-matches / src",
    "rg --files-with-matches / src",
    "find /home/bob/code -name x",
    "du -sh ./*",
    "ls -d /*",
    # not a scan
    "echo find /",
    "git grep foo",
    "mdfind -onlyin ~/code name",
    "cat /Users/alice/.zshrc",
    "",
])
def test_allowed(command):
    assert not _denied(command), command


def test_other_tools_are_ignored():
    assert _call("find / -name x", tool="Read") == {"decision": "approve"}


def test_the_operator_switch_lets_it_through(monkeypatch):
    import core.gate_force as gf
    recorded = []
    monkeypatch.setattr(gf, "record_force_bypass", lambda *a: recorded.append(a))
    monkeypatch.setenv("SWARM_GATE_FORCE", "disk_scan_guard")
    assert not _denied("find / -name x")
    assert recorded and recorded[0][0] == "disk_scan_guard"


def test_fail_open(monkeypatch):
    # an unparseable command and an error inside the guard both let the command run
    assert not _denied("find / -name 'unterminated")
    import core.disk_scan_guard as mod
    monkeypatch.setattr(mod, "scan_root", lambda *a: (_ for _ in ()).throw(RuntimeError("x")))
    assert not _denied("find / -name x")


def test_scan_root_names_the_root():
    assert scan_root("grep -rln x --include=a.py / 2>/dev/null | head") == ("grep", "/")
    assert scan_root("find /Users/alice/ -name x") == ("find", "/Users/alice/")
    assert scan_root("find /Users/alice/code -name x") is None


def test_the_backends_own_home_folder_is_a_root(monkeypatch, tmp_path):
    home = tmp_path / "home" / "someone"
    home.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    assert _denied(f"find {home} -name x")
    assert not _denied(f"find {home}/code -name x")


def test_it_is_registered_on_the_bash_matcher_after_background_command_guard(monkeypatch):
    from core import hook_builder
    from core.permission_manager import permission_manager
    recorded = []
    original = hook_builder.HookRegistry.register

    def _spy(self, event, hook, name, matcher=None, no_timeout=False):
        recorded.append((event, name, matcher, hook))
        return original(self, event, hook, name, matcher=matcher, no_timeout=no_timeout)

    monkeypatch.setattr(hook_builder.HookRegistry, "register", _spy)
    asyncio.run(hook_builder.build_hooks(
        agent_config={"id": "default"}, enable_skills=False, enable_mcp=False,
        resume_session_id="s", session_context={"sdk_session_id": "s"},
        permission_manager=permission_manager))
    bash = [(name, hook) for event, name, matcher, hook in recorded
            if event == "PreToolUse" and matcher == "Bash"]
    names = [name for name, _ in bash]
    assert names.index("disk_scan_guard") == names.index("background_command_guard") + 1
    assert dict(bash)["disk_scan_guard"] is disk_scan_guard


def test_the_shipped_shell_rule_names_root_and_home():
    from pathlib import Path
    text = (Path(__file__).resolve().parents[1] / "context" / "AGENT.md").read_text()
    line = next(l for l in text.split("\n- ") if l.startswith("**Shell:**"))
    assert "`find .` / `grep -r .`" in line and "`/`" in line and "`~`" in line
