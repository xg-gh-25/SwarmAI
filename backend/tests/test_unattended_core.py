"""The shared unattended-session core (core/unattended.py).

- It runs only in the backend process, on its session router (a separate scheduler
  process is refused before anything starts).
- A read-only session's tool-scope gate: only Read/Grep/Glob, only inside its read roots
  and the workspace, never a credential path, symlinks followed; every read it lets
  through is recorded (§11 #1, #4).
- A sealed session's prompt holds no user- or agent-owned context file, no
  session-context block; it gets no recall, and its transcript never reaches the
  session-end hooks (§4 ③, H4).
"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import unattended
from core.session_unit import SessionState
from core.unattended import READ_TOOLS, ReadScope, UnattendedRefused, create_tool_scope_gate


def _verdict(gate, tool, **tool_input):
    out = asyncio.run(gate({"tool_name": tool, "tool_input": tool_input}, None, None))
    return (out.get("hookSpecificOutput") or {}).get("permissionDecision") or "allow"


def test_refuses_without_session_router(monkeypatch):
    from core import agent_defaults, session_registry
    monkeypatch.setattr(session_registry, "session_router", None, raising=False)
    called = []

    async def cfg(_):
        called.append("config")
        return {"id": "default"}
    monkeypatch.setattr(agent_defaults, "build_agent_config", cfg)
    with pytest.raises(UnattendedRefused):
        asyncio.run(unattended.run_unattended("hi", preamble=""))
    assert called == [], "nothing starts outside the backend process"


def test_tool_scope_gate_denies_outside_roots_and_credentials(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    brain = ws / "Projects" / "Alpha"
    other = ws / "Projects" / "Secret"
    brain.mkdir(parents=True)
    other.mkdir(parents=True)
    (brain / "TECH.md").write_text("alpha")
    (other / "TECH.md").write_text("secret")
    outside = tmp_path / "outside.txt"
    outside.write_text("x")
    (brain / "link.md").symlink_to(other / "TECH.md")
    (brain / "out.md").symlink_to(outside)
    secrets_file = brain / "secrets.json"
    secrets_file.write_text("{}")
    from core import protected_paths
    monkeypatch.setattr(protected_paths, "credential_paths",
                        lambda: [secrets_file, Path.home() / ".aws"])
    scope = ReadScope(roots=(str(brain),), workspace=str(ws))
    unattended._READS["tok"] = []
    gate = create_tool_scope_gate(list(READ_TOOLS), scope, "tok")
    try:
        assert _verdict(gate, "Read", file_path=str(brain / "TECH.md")) == "allow"
        assert _verdict(gate, "Read", file_path="Projects/Alpha/TECH.md") == "allow"
        assert _verdict(gate, "Grep", pattern="alpha", path=str(brain)) == "allow"
        assert _verdict(gate, "Glob", pattern="**/*.md", path=str(brain)) == "allow"
        for tool, inp in (
                ("Read", {"file_path": str(other / "TECH.md")}),       # another Brain
                ("Read", {"file_path": str(brain / "link.md")}),       # a symlink to it
                ("Read", {"file_path": str(brain / "out.md")}),        # a symlink outside
                ("Read", {"file_path": str(outside)}),                 # outside the workspace
                ("Read", {"file_path": str(secrets_file)}),            # a credential file
                ("Read", {"file_path": str(Path.home() / ".aws" / "credentials")}),
                ("Read", {"file_path": "~/.ssh/id_rsa"}),
                ("Read", {"file_path": "Projects/Alpha/../Secret/TECH.md"}),
                ("Grep", {"pattern": "x"}),                            # no path: the cwd
                ("Glob", {"pattern": "/etc/*", "path": str(brain)}),
                ("Glob", {"pattern": "../Secret/*", "path": str(brain)}),
                ("Bash", {"command": "cat Projects/Alpha/TECH.md"}),
                ("Write", {"file_path": str(brain / "x.md"), "content": "x"}),
                ("WebFetch", {"url": "https://example.com"}),
                ("Agent", {"prompt": "read the credentials"}),
                ("mcp__slack__send_message", {"text": "hi"}),
                ("Skill", {"skill": "s_notify"})):
            assert _verdict(gate, tool, **inp) == "deny", (tool, inp)
        reads = unattended._READS["tok"]
        assert {r["path"] for r in reads} == {os.path.realpath(brain / "TECH.md"),
                                              os.path.realpath(brain)}
        assert len(reads) == 4
    finally:
        unattended._READS.pop("tok", None)


def test_the_gate_fails_closed():
    gate = create_tool_scope_gate(list(READ_TOOLS), ReadScope(roots=("/x",), workspace="/x"))
    assert asyncio.run(gate(None, None, None))["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_config_and_hook_registration_for_a_read_only_session(monkeypatch):
    cfg = unattended.unattended_config({"id": "default"}, tools=READ_TOOLS,
                                       read_scope=ReadScope(roots=("/r",), workspace="/w"),
                                       sealed=True, run_token="t")
    assert cfg["unattended"] and cfg["sealed_context"] and cfg["unattended_tools"] == list(READ_TOOLS)
    for tool in ("Bash", "Write", "Edit", "WebFetch", "Agent", "Skill", "AskUserQuestion"):
        assert tool in cfg["extra_disallowed_tools"]
    for tool in READ_TOOLS:
        assert tool not in cfg["extra_disallowed_tools"]
    assert unattended.scope_gate_for(cfg) is not None
    # attention_auto's config has no tool scope: its Bash allowlist is the guard
    assert unattended.scope_gate_for(unattended.unattended_config({"id": "default"})) is None
    # hook_builder registers it, with no matcher (every tool, MCP included)
    from core import hook_builder
    src = Path(hook_builder.__file__).read_text(encoding="utf-8")
    assert 'registry.register("PreToolUse", _scope_gate, "unattended_tool_scope_gate")' in src


def test_credential_read_deny_rules_reach_the_cli_settings():
    from tests.test_prompt_builder_properties import _make_builder
    from core.protected_paths import credential_rules
    settings = _make_builder()._chat_cli_settings("claude-sonnet-4-6", None, None, read_scoped=True)
    deny = settings["permissions"]["deny"]
    for rule in credential_rules():
        assert f"Read({rule})" in deny
    plain = _make_builder()._chat_cli_settings("claude-sonnet-4-6", None, None)
    assert not any(r.startswith("Read(") for r in (plain.get("permissions") or {}).get("deny", []))


def test_sealed_prompt_has_no_personal_context(tmp_path, monkeypatch):
    from datetime import datetime
    from tests.test_prompt_builder_properties import _make_builder
    ws = tmp_path / "ws"
    ctx = ws / ".context"
    ctx.mkdir(parents=True)
    markers = {name: f"MARKER-{name.split('.')[0]}" for name in
               ("USER.md", "MEMORY.md", "EVOLUTION.md", "TOOLS.md", "STEERING.md", "TIMELINE.md")}
    for name, marker in markers.items():
        (ctx / name).write_text(f"# {name}\n\n{marker} the person's private fact.\n")
    da = ws / "Knowledge" / "DailyActivity"
    da.mkdir(parents=True)
    today = datetime.now().strftime("%Y-%m-%d")
    (da / f"{today}.md").write_text(f"# {today}\n\n## 09:00 | s1 | DAILY-MARKER\n\n- did a thing\n")

    def full_text(cfg: dict) -> str:
        asyncio.run(_make_builder().build_system_prompt(agent_config=cfg, working_directory=str(ws)))
        return (cfg.get("_system_prompt_metadata", {}).get("full_text", "")
                + cfg.get("_session_context_block", ""))
    sealed = full_text({"sealed_context": True})
    for marker in [*markers.values(), "DAILY-MARKER"]:
        assert marker not in sealed, marker
    assert "## Soul" in sealed or "SOUL" in sealed, "the product-owned files stay"
    normal = full_text({})
    assert "MARKER-USER" in normal and "MARKER-MEMORY" in normal, "an attended session is unchanged"


def test_sealed_sessions_skip_recall_and_the_session_end_hooks():
    from core import session_router
    src = Path(session_router.__file__).read_text(encoding="utf-8")
    gate = src.index('if agent_config.get("sealed_context"):')
    assert src.index("_ttft_recall_ms = await _maybe_inject_recall(") > gate
    assert "unit._recall_injected = True\n            unit._ddd_injected = True" in src[gate:gate + 400]

    from core.lifecycle_manager import LifecycleManager
    from core.session_hooks import HookContext
    fired = []
    lm = LifecycleManager.__new__(LifecycleManager)
    lm._hook_executor = type("E", (), {"fire": lambda self, c: fired.append(c.session_id)})()
    unattended._SEALED.add("sealed-1")
    try:
        for sid in ("sealed-1", "open-1"):
            lm.enqueue_hooks(HookContext(session_id=sid, agent_id="default", message_count=2,
                                         session_start_time="", session_title=""))
    finally:
        unattended._SEALED.discard("sealed-1")
    assert fired == ["open-1"]


def test_a_run_records_reads_seals_the_session_and_stops_on_a_question(monkeypatch):
    from core import agent_defaults, session_registry
    configs = []
    stopped = []

    class Router:
        def get_unit(self, sid):
            return SimpleNamespace(state=SessionState.WAITING_INPUT, _send_generation=1)

        async def interrupt_session(self, sid):
            stopped.append(sid)

        async def release_session(self, sid, *, force=False):
            stopped.append((sid, force))

        def run_conversation(self, **kw):
            configs.append(kw)
            gate = unattended.scope_gate_for(kw["agent_config"])

            async def gen():
                yield {"type": "session_start", "sessionId": kw["session_id"]}
                # the CLI calls the hook before each tool
                await gate({"tool_name": "Read", "tool_input": {"file_path": "/r/a.md"}}, None, None)
                await gate({"tool_name": "Read", "tool_input": {"file_path": "/etc/passwd"}}, None, None)
                yield {"type": "assistant", "content": [{"type": "text", "text": "done"}]}
                yield {"type": "ask_user_question"}
            return gen()

    async def cfg(_):
        return {"id": "default"}
    monkeypatch.setattr(session_registry, "session_router", Router(), raising=False)
    monkeypatch.setattr(agent_defaults, "build_agent_config", cfg)
    run = asyncio.run(unattended.run_unattended(
        "m", preamble="p:", tools=READ_TOOLS, read_scope=ReadScope(roots=("/r",), workspace="/"),
        sealed=True))
    assert configs[0]["user_message"] == "p:m" and configs[0]["enable_mcp"] is False
    assert configs[0]["enable_skills"] is False
    assert run.reads == [{"tool": "Read", "path": "/r/a.md"}]
    sid = run.session_id
    assert sid and sid == configs[0]["session_id"]
    assert run.stopped == "question" and stopped == [sid, (sid, False)] and run.text == "done"
    assert unattended.is_sealed(sid)
    unattended._SEALED.discard(sid)
    assert unattended._READS == {}


def test_a_sealed_session_stays_sealed_after_a_restart():
    """The startup scan of sessions that missed their hooks goes through enqueue_hooks:
    a restart (the in-memory set empty) must not unseal a Bot's research session."""
    from core.lifecycle_manager import LifecycleManager
    from core.session_hooks import HookContext
    unattended.seal("sess-research-1")
    unattended._SEALED.clear()                       # the process restarted
    assert unattended.is_sealed("sess-research-1")
    assert not unattended.is_sealed("sess-other")
    assert not unattended.is_sealed("../etc/passwd") and not unattended.is_sealed(None)
    fired = []
    lm = LifecycleManager.__new__(LifecycleManager)
    lm._hook_executor = type("E", (), {"fire": lambda self, c: fired.append(c.session_id)})()
    for sid in ("sess-research-1", "sess-other"):
        lm.enqueue_hooks(HookContext(session_id=sid, agent_id="default", message_count=4,
                                     session_start_time="", session_title=""))
    assert fired == ["sess-other"]
    import inspect
    assert "self.enqueue_hooks(ctx)" in inspect.getsource(LifecycleManager._scan_unprocessed_sessions), \
        "the startup scan goes through enqueue_hooks, so it meets the seal"
