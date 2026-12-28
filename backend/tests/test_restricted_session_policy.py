"""A non-owner channel session is confined by mechanisms the CLI enforces, not by text
matching (core/prompt_builder.restricted_session_policy / restricted_tool_gate; design
2026-10-31-swarmai-aws-account §5.3).

Questions answered:
1. does the session get no Bash, and are the owner's credential stores read-denied in the
   CLI's permission-rule path syntax (a bare absolute path denies nothing: measured)?
2. does the PreToolUse gate (which the CLI runs in bypassPermissions and for subagents,
   where can_use_tool is never called) let through only allowed paths and tools, resolve
   relative paths against the session's folder, and deny on its own error?
3. does build_options put the gate first, drop add_dirs, Bash, setting sources and skill
   shell, only for a non-owner? (``~`` paths and the CLI's own config files in the folder
   are denied: the CLI expands ``~`` itself, and project settings could add hooks.)
4. are the account's work-doing POSTs refused without a caller credential, and to a
   non-owner channel session's key?
5. does WebFetch reach only public web addresses (never the daemon on loopback, the local
   network, cloud metadata, or a public name that resolves to any of them)?

Measured 2026-10-31 with the real CLI in bypassPermissions: before, a Read outside the
session's folder went through and a sandboxed Bash wrote ~/.swarm-ai, printed a planted
*_API_KEY and queried the keychain; with this gate, Reads outside the folder (also from a
subagent) and an absolute Glob pattern are denied, a Read inside works, Bash is absent.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from core.prompt_builder import (_reaches_this_machine, restricted_session_policy,
                                 restricted_tool_gate)
from core.protected_paths import rule_path as _rule_path
from core.security_hooks import create_file_access_permission_handler


def test_no_bash_and_the_owners_credential_stores_are_read_denied():
    pol = restricted_session_policy()
    assert pol["disallow"] == ["Bash"]
    deny = pol["deny_read"]
    from config import get_app_data_dir
    assert _rule_path(Path(get_app_data_dir()) / "aws") + "/**" in deny  # the token file
    for want in ("~/.aws/**", "~/.ada/**", "~/.midway/**", "~/.ssh/**", "~/.config/**"):
        assert want in deny, want
    assert any(d.endswith("secrets.json") for d in deny)
    assert all(d.startswith(("~/", "//")) for d in deny), deny


def test_rule_paths_use_the_cli_syntax():
    assert _rule_path(Path.home() / ".swarm-ai" / "aws") == "~/.swarm-ai/aws"
    assert _rule_path(Path("/opt/swarm/secrets.json")) == "//opt/swarm/secrets.json"


def _gate(tmp_path):
    sender = tmp_path / "sender"
    sender.mkdir()
    (sender / "mine.txt").write_text("x")
    return restricted_tool_gate(create_file_access_permission_handler([str(sender)]),
                                str(sender)), sender


def _decide(gate, tool, tool_input, **extra):
    res = asyncio.run(gate({"tool_name": tool, "tool_input": tool_input, **extra}, None, None))
    return (res.get("hookSpecificOutput") or {}).get("permissionDecision") or "allow"


@pytest.mark.parametrize("tool,inp,want", [
    ("Read", {"file_path": "{s}/mine.txt"}, "allow"),
    ("Read", {"file_path": "mine.txt"}, "allow"),                     # relative to the folder
    ("Read", {"file_path": "{o}/secret.txt"}, "deny"),
    ("Read", {"file_path": "../outside/secret.txt"}, "deny"),
    ("Write", {"file_path": "{o}/x.txt", "content": "x"}, "deny"),
    ("Edit", {"file_path": "{o}/x.txt", "old_string": "a", "new_string": "b"}, "deny"),
    ("NotebookEdit", {"notebook_path": "{o}/n.ipynb", "new_source": ""}, "deny"),
    ("Glob", {"pattern": "*.txt"}, "allow"),                          # no path: the folder
    ("Glob", {"pattern": "/tmp/**"}, "deny"),
    ("Glob", {"pattern": "../**"}, "deny"),
    ("Glob", {"pattern": "*", "path": "{o}"}, "deny"),
    ("Grep", {"pattern": r"\.\./x"}, "allow"),                        # a regex, not a path
    ("Grep", {"pattern": "x", "glob": "/etc/*"}, "deny"),
    ("Grep", {"pattern": "x", "path": "{o}"}, "deny"),
    ("Read", {"file_path": "~/.zshrc"}, "deny"),                      # the CLI expands ~
    ("Write", {"file_path": "~/.zshrc", "content": "x"}, "deny"),
    ("Grep", {"pattern": "x", "path": "~"}, "deny"),
    ("Glob", {"pattern": "*", "path": "~/.swarm-ai"}, "deny"),
    ("Glob", {"pattern": "{..,a}/x"}, "deny"),
    ("Write", {"file_path": ".claude/settings.json", "content": "{}"}, "deny"),
    ("Write", {"file_path": "{s}/.Claude/skills/x/SKILL.md", "content": ""}, "deny"),
    ("Edit", {"file_path": "CLAUDE.md", "old_string": "a", "new_string": "b"}, "deny"),
    ("Write", {"file_path": "AGENTS.md", "content": ""}, "deny"),
    ("Write", {"file_path": ".mcp.json", "content": "{}"}, "deny"),
    ("Write", {"file_path": "notes/report.md", "content": "x"}, "allow"),
    ("Read", {"file_path": ".claude/settings.json"}, "allow"),          # reading is harmless
    ("Bash", {"command": "echo hi"}, "deny"),
    ("BashOutput", {"bash_id": "1"}, "deny"),
    ("SomeFutureTool", {}, "deny"),
    ("WebFetch", {"url": "https://example.com", "prompt": "x"}, "allow"),
    ("WebFetch", {"url": "http://127.0.0.1:18321/api/hive/accounts", "prompt": "x"}, "deny"),
    ("WebFetch", {"url": "http://169.254.169.254/latest/meta-data/", "prompt": "x"}, "deny"),
    ("WebFetch", {"url": "https://intranet.internal/x", "prompt": "x"}, "deny"),
    ("Skill", {"skill": "x"}, "deny"),
    ("mcp__slack__post", {}, "allow"),                                # filtered by tier earlier
    ("Agent", {"prompt": "x"}, "allow"),
])
def test_gate_decides(tmp_path, monkeypatch, tool, inp, want):
    import socket
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *a, **k: [
        (2, 1, 6, "", ("93.184.215.14", 0))])  # a public address, no network in tests
    gate, sender = _gate(tmp_path)
    (tmp_path / "outside").mkdir()
    o = str(tmp_path / "outside")
    inp = {k: v.replace("{s}", str(sender)).replace("{o}", o) if isinstance(v, str) else v
           for k, v in inp.items()}
    assert _decide(gate, tool, inp) == want


def test_a_subagents_call_is_checked_the_same(tmp_path):
    gate, _sender = _gate(tmp_path)
    assert _decide(gate, "Read", {"file_path": "/etc/hosts"}, agent_id="a1") == "deny"


def test_the_gate_denies_on_its_own_error(tmp_path):
    async def broken(*_a):
        raise RuntimeError("boom")
    gate = restricted_tool_gate(broken, str(tmp_path))
    assert _decide(gate, "Read", {"file_path": str(tmp_path / "x")}) == "deny"


def test_work_doing_posts_need_a_caller_and_refuse_a_channel_session(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from main import app
    from core import caller_identity
    from core.app_config_manager import AppConfigManager
    monkeypatch.setattr(AppConfigManager, "_instance",
                        AppConfigManager(config_path=tmp_path / "config.json"))
    client = TestClient(app)
    channel = {caller_identity.HEADER: caller_identity.agent_key("sess-restricted-policy", restricted=True)}
    for path in ("/api/aws-account/verify", "/api/aws-account/check"):
        assert client.post(path).status_code == 401, path                    # no credential
        assert client.post(path, headers=channel).status_code == 403, path   # a channel session
    ok = client.post("/api/aws-account/verify",
                     headers={caller_identity.HEADER: caller_identity.start_person()})
    assert ok.status_code == 200 and ok.json()["state"] == "unconnected"


@pytest.mark.asyncio
@pytest.mark.parametrize("tier,restricted", [("public", True), ("trusted", True), ("owner", False)])
async def test_build_options_confines_only_a_non_owner_channel(tier, restricted, tmp_path, monkeypatch):
    import json
    from tests.test_knowledge_restricted_channel import _options
    ctx = {"channel_id": "c1", "channel_type": "slack",
           "sender_identity": {"permission_tier": tier, "external_id": "u1"}}
    opts = await _options(ctx, tmp_path, monkeypatch)
    settings = json.loads(opts.settings)
    first = (opts.hooks or {}).get("PreToolUse", [None])[0]
    if restricted:
        assert first.matcher is None
        gate = first.hooks[0]
        assert (await gate({"tool_name": "Read", "tool_input": {"file_path": "/etc/hosts"}},
                           None, None))["hookSpecificOutput"]["permissionDecision"] == "deny"
        assert "Bash" in opts.disallowed_tools
        assert not opts.add_dirs
        assert "Read(~/.aws/**)" in settings["permissions"]["deny"]
        assert settings["disableSkillShellExecution"] is True
        assert opts.setting_sources == []  # files in its folder never configure the CLI
    else:
        # an owner session reads freely: its only deny rules are the protected-path
        # Edit denies every session carries (core/protected_paths)
        assert not [r for r in settings.get("permissions", {}).get("deny", [])
                    if not r.startswith("Edit(")]
        assert "Bash" not in opts.disallowed_tools
        assert opts.setting_sources == ["project"]
        assert all(getattr(m.hooks[0], "__name__", "") != "gate"
                   for m in (opts.hooks or {}).get("PreToolUse", []))


@pytest.mark.parametrize("url,addrs,want", [
    ("https://example.com/a", ["93.184.215.14"], False),
    ("http://127.0.0.1:18321/", None, True),           # the daemon
    ("http://[::1]:18321/", None, True),
    ("http://169.254.169.254/", None, True),          # cloud metadata
    ("http://10.0.0.5/", None, True),
    ("http://localhost:18321/", None, True),
    ("http://swarm.localhost/", None, True),
    ("http://printer.local/", None, True),
    ("http://intranet/", None, True),                 # no dot: a local name
    ("https://rebind.example/", ["127.0.0.1"], True),  # a public name resolving here
    ("https://mixed.example/", ["93.184.215.14", "192.168.1.2"], True),
    ("https://gone.example/", OSError, True),          # unresolvable: fail closed
    ("file:///etc/hosts", None, True),
    # read differently by the CLI's URL parser: the host it would fetch is not the one checked
    ("http://127.0.0.1:18321\\@example.com/health", None, True),
    ("https://10.0.0.1\\@example.com/admin", None, True),
    ("http://evil@example.com/", None, True),
    ("http://example.com\t.evil/", None, True),
    ("https://example.com/a@b", ["93.184.215.14"], False),  # @ in the path is fine
    # IPv4 inside IPv6
    ("http://[::ffff:127.0.0.1]/", None, True),
    ("http://[::127.0.0.1]/", None, True),
    ("http://[64:ff9b::7f00:1]/", None, True),
    ("http://[2002:7f00:1::]/", None, True),
    ("https://v6.example/", ["2606:4700::6810:84e5"], False),
    ("ftp://example.com/", None, True),
])
def test_what_counts_as_this_machine(monkeypatch, url, addrs, want):
    import socket

    def fake(host, *_a, **_k):
        if addrs is OSError:
            raise OSError("no such host")
        assert addrs is not None, f"{host} should be decided without DNS"
        return [(2, 1, 6, "", (a, 0)) for a in addrs]
    monkeypatch.setattr(socket, "getaddrinfo", fake)
    assert _reaches_this_machine(url) is want
