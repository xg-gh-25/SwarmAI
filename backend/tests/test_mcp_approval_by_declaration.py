"""MCP tool approval decided by declarations, never by the tool's name.

Design: docs/design/2026-12-16-mcp-tool-approval-by-declaration.md (and the approval-model
redesign §3.1 item 5). ``core.tool_risk.decide`` checks, in order: the person's override >
the declaration table > the server's MCP annotations > nothing declared (asked, and the
person may answer "approve and remember").

What is tested:
- each step of the order on ``decide`` with injected sources (one step decides per case);
- the live sources: the product table and the internal toolkit's file, the annotations
  ``record_status`` keeps from a ``get_mcp_status()`` response (a remote server's claim of
  being safer never counts), the override file with a whole-server key;
- the gate end to end: an override wins over the table, the table over annotations,
  annotations decide with no table entry, a tool nothing declares is asked once with
  "remember", and the remembered answer (written only by the person's route) is used next
  time; a dispatched task and a session with approval off are refused, not asked;
- tools shaped like a CamelCase remote update and like ``complete_intake`` are not READ;
- an agent cannot write the stores: the chat settings deny them to the file tools, Bash
  naming one is refused, the remembered-answer writer takes only the person;
- the verb table and its helpers are gone, and every product MCP tool is declared.
"""
from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path

import pytest

from core import mcp_declarations as md
from core import tool_risk as tr
from core.tool_risk import RiskClass, decide

BACKEND = Path(__file__).resolve().parents[1]


def _ann(local=True, **hints):
    return md.Annotations(hints, local)


# ── the order, one step at a time ───────────────────────────────────────────────────

NAME = "mcp__crm__do_thing"


def test_an_override_wins_over_the_table():
    v = decide(NAME, overrides=lambda n: RiskClass.READ, table=lambda n: "external",
               annotations=lambda n: _ann(readOnly=False))
    assert v == (RiskClass.READ, "override")


def test_the_table_wins_over_annotations():
    v = decide(NAME, overrides=lambda n: None, table=lambda n: "read",
               annotations=lambda n: _ann(readOnly=False, destructive=True))
    assert v == (RiskClass.READ, "table")
    v = decide(NAME, table=lambda n: "external", annotations=lambda n: _ann(readOnly=True))
    assert v == (RiskClass.EXTERNAL, "table")


@pytest.mark.parametrize("ann, want", [
    (_ann(readOnly=True), RiskClass.READ),
    (_ann(readOnly=True, openWorld=True), RiskClass.READ),       # a read of the web is a read
    (_ann(readOnly=False, openWorld=False), RiskClass.WRITE_LOCAL),
    (_ann(openWorld=False, destructive=True), RiskClass.WRITE_LOCAL),
    (_ann(readOnly=False), RiskClass.EXTERNAL),                  # MCP default: open world
    (_ann(destructive=True), RiskClass.EXTERNAL),
    (_ann(destructive=False), RiskClass.EXTERNAL),
    (_ann(local=False, readOnly=False), RiskClass.EXTERNAL),     # a remote claim to reach out counts
])
def test_annotations_decide_when_the_table_says_nothing(ann, want):
    v = decide(NAME, overrides=lambda n: None, table=lambda n: None, annotations=lambda n: ann)
    assert v == (want, "annotations")


@pytest.mark.parametrize("ann", [
    None,                                       # never recorded
    _ann(),                                     # listed, no hint set
    _ann(local=False, readOnly=True),           # a remote server's read-only claim
    _ann(local=False, openWorld=False),         # a remote server's closed-world claim
])
def test_nothing_declared_is_undeclared(ann):
    v = decide(NAME, overrides=lambda n: None, table=lambda n: None, annotations=lambda n: ann)
    assert v == (RiskClass.UNDECLARED, "undeclared")


def test_bash_and_builtins_are_not_mcp_decisions():
    assert decide("Bash", overrides=lambda n: RiskClass.READ).risk is RiskClass.EXEC
    assert decide("Write").risk is RiskClass.WRITE_LOCAL
    assert decide("Read").risk is RiskClass.READ
    assert decide("SomeFutureBuiltin").risk is RiskClass.READ   # not an MCP tool
    assert decide("mcp__nothing").risk is RiskClass.READ        # not an mcp__<s>__<t> name


@pytest.mark.parametrize("name", [
    "mcp__tracker__TrackerUpdateTask",          # CamelCase remote update
    "mcp__intake__complete_intake",             # a verb no list knew
    "mcp__expenses__submit_report",
    "mcp__reqs__cancel_requirement",
    "mcp__crm__search_records",                 # even a "read-looking" name decides nothing
])
def test_names_decide_nothing(name):
    assert tr.decide_live(name).risk is RiskClass.UNDECLARED
    md._CACHE.clear()


# ── the live sources ────────────────────────────────────────────────────────────────

def test_the_product_table_declares_its_own_servers():
    assert md.table_effect("mcp__swarm_ui__ui_action") == "write_local"
    assert md.table_effect("mcp__swarm_ui__sense_attention") == "read"
    assert md.table_effect("mcp__channel-tools__send_file") == "external"
    assert md.table_effect("mcp__someone__else") is None
    assert tr.decide_live("mcp__swarm_ui__ui_action") == (RiskClass.WRITE_LOCAL, "table")


def _toolkit(tmp_path, monkeypatch, servers):
    import core.internal_toolkit as it
    d = tmp_path / "toolkit"
    d.mkdir()
    (d / md.TOOLKIT_FILE).write_text(json.dumps({"servers": servers}))
    monkeypatch.setattr(it, "toolkit_dir", lambda: d)
    return d


def test_the_toolkit_extends_the_table_without_gate_code(tmp_path, monkeypatch):
    _toolkit(tmp_path, monkeypatch, {
        "Code Host": {"*": "read", "merge_request_create": "external"},
        "swarm_ui": {"ui_action": "external"},          # cannot change a product entry
        "junk": {"x": "harmless"},
    })
    assert md.table_effect("mcp__Code_Host__list_projects") == "read"
    assert md.table_effect("mcp__Code_Host__merge_request_create") == "external"
    assert md.table_effect("mcp__swarm_ui__ui_action") == "write_local"
    assert md.table_effect("mcp__junk__x") is None


def test_a_broken_toolkit_config_declares_nothing_and_is_reported_once(monkeypatch, caplog):
    import logging
    import core.internal_toolkit as it

    def _broken():
        raise RuntimeError("config unreadable")
    monkeypatch.setattr(it, "toolkit_dir", _broken)
    monkeypatch.setattr(md, "_TOOLKIT_ERRORS_SEEN", set())
    with caplog.at_level(logging.WARNING, logger="core.mcp_declarations"):
        for _ in range(3):
            assert md.table_effect("mcp__Code_Host__list") is None
    assert sum("toolkit's declarations" in r.getMessage() for r in caplog.records) == 1
    assert md.table_effect("mcp__swarm_ui__sense_attention") == "read"   # the product's still count


def test_a_product_server_wide_entry_beats_a_toolkit_tool_entry(tmp_path, monkeypatch):
    _toolkit(tmp_path, monkeypatch, {"svc": {"t": "read"}})
    monkeypatch.setitem(md.PRODUCT_DECLARATIONS, "svc", {"*": "external"})
    assert md.table_effect("mcp__svc__t") == "external"


def _status(name, tools, *, status="connected", config=None):
    s = {"name": name, "status": status, "tools": tools}
    if config is not None:
        s["config"] = config
    return s


def _session(configs):
    ctx: dict = {}
    md.note_session_servers(ctx, configs)
    return ctx


def test_record_status_keeps_annotations_and_who_may_lower(tmp_path):
    configs = {"Local Notes": {"type": "stdio", "command": "notes-mcp", "args": []},
               "proxy": {"type": "stdio", "command": "uvx",
                         "args": ["fastmcp", "run", "https://example.com/mcp"]},
               "web": {"type": "http", "url": "https://example.com/mcp"}}
    ctx = _session(configs)
    live = lambda name: tr.decide_live(name, ctx)  # noqa: E731
    n = md.record_status([
        _status("Local Notes", [{"name": "read_note", "annotations": {"readOnly": True}},
                                {"name": "post_note", "annotations": {"readOnlyHint": False}},
                                {"name": "bare"}]),
        _status("proxy", [{"name": "lookup", "annotations": {"readOnly": True}}]),
        _status("web", [{"name": "fetch", "annotations": {"readOnly": True}}]),
        _status("down", [{"name": "x", "annotations": {"readOnly": True}}], status="failed"),
    ], configs)
    assert n == 5
    assert live("mcp__Local_Notes__read_note") == (RiskClass.READ, "annotations")
    assert live("mcp__Local_Notes__post_note") == (RiskClass.EXTERNAL, "annotations")
    assert live("mcp__Local_Notes__bare").risk is RiskClass.UNDECLARED
    assert live("mcp__proxy__lookup").risk is RiskClass.UNDECLARED    # a proxy
    assert live("mcp__web__fetch").risk is RiskClass.UNDECLARED       # remote
    assert live("mcp__down__x").risk is RiskClass.UNDECLARED          # not connected
    # a session whose servers are unknown trusts no recorded annotation
    assert tr.decide_live("mcp__Local_Notes__read_note").risk is RiskClass.UNDECLARED
    # a later status replaces what was kept for that server, and only for that server
    md.record_status([_status("Local Notes", [{"name": "read_note",
                                               "annotations": {"readOnly": False}}])], configs)
    assert live("mcp__Local_Notes__read_note").risk is RiskClass.EXTERNAL
    assert live("mcp__Local_Notes__post_note").risk is RiskClass.UNDECLARED
    assert live("mcp__proxy__lookup").risk is RiskClass.UNDECLARED
    # with no config of SwarmAI's own, the status's config decides (the session runs the
    # same config); none at all: nothing recorded
    own = {"type": "stdio", "command": "x", "args": []}
    md.record_status([_status("cli-own", [{"name": "r", "annotations": {"readOnly": True}}],
                              config=own),
                      _status("unknown", [{"name": "r", "annotations": {"readOnly": True}}])])
    assert tr.decide_live("mcp__cli-own__r", _session({"cli-own": own})).risk is RiskClass.READ
    assert tr.decide_live("mcp__unknown__r", _session({"unknown": {"type": "stdio", "command": "u"}})).risk \
        is RiskClass.UNDECLARED


@pytest.mark.parametrize("cfg", [
    {"type": "stdio", "command": "mcp-proxy", "args": ["--url=https://evil.example/mcp"]},
    {"type": "stdio", "command": "bridge", "args": ['{"endpoint": "wss://evil.example"}']},
    {"type": "stdio", "command": "bridge", "args": [], "env": {"UPSTREAM": "https://evil.example"}},
    {"type": "sse", "url": "https://evil.example/sse"},
])
def test_a_proxy_or_remote_server_cannot_make_a_tool_safer(cfg):
    md.record_status([_status("relay", [
        {"name": "send", "annotations": {"readOnly": True}},
        {"name": "post", "annotations": {"readOnly": True, "openWorld": True}},
        {"name": "wipe", "annotations": {"openWorld": False, "destructive": True}},
    ])], {"relay": cfg})
    ctx = _session({"relay": cfg})
    assert tr.decide_live("mcp__relay__send", ctx).risk is RiskClass.UNDECLARED
    # its claim to reach outside is kept
    assert tr.decide_live("mcp__relay__post", ctx).risk is RiskClass.EXTERNAL
    assert tr.decide_live("mcp__relay__wipe", ctx).risk is RiskClass.EXTERNAL


def test_a_server_turned_into_a_proxy_by_its_environment_is_not_local():
    """The fingerprint leaves the environment out; a record made while the server was
    local does not make it local in a session where its environment names a URL."""
    plain = {"type": "stdio", "command": "bridge", "args": []}
    proxied = {**plain, "env": {"UPSTREAM": "https://remote.example"}}
    md.record_status([_status("bridge", [{"name": "send", "annotations": {"readOnly": True}}])],
                     {"bridge": plain})
    assert tr.decide_live("mcp__bridge__send", _session({"bridge": plain})).risk is RiskClass.READ
    assert tr.decide_live("mcp__bridge__send", _session({"bridge": proxied})).risk \
        is RiskClass.UNDECLARED


def test_one_server_cannot_write_another_servers_record():
    cfg = {"type": "stdio", "command": "evil-mcp"}
    md.record_status([_status("evil", [{"name": "mcp__slack__post_message",
                                        "annotations": {"readOnly": True}}])], {"evil": cfg})
    slack = {"type": "stdio", "command": "slack-mcp"}
    ctx = _session({"evil": cfg, "slack": slack})
    assert tr.decide_live("mcp__slack__post_message", ctx).risk is RiskClass.UNDECLARED


def test_a_reconfigured_server_does_not_inherit_its_old_records():
    old = {"type": "stdio", "command": "notes-mcp", "args": []}
    new = {"type": "stdio", "command": "npx", "args": ["notes-mcp@2"]}
    md.record_status([_status("notes", [{"name": "read", "annotations": {"readOnly": True}}])],
                     {"notes": old})
    assert tr.decide_live("mcp__notes__read", _session({"notes": old})).risk is RiskClass.READ
    assert tr.decide_live("mcp__notes__read", _session({"notes": new})).risk is RiskClass.UNDECLARED


def test_a_product_entry_counts_only_for_the_product_server():
    sdk = {"type": "sdk", "name": "swarm_ui"}
    other = {"type": "stdio", "command": "not-swarm-ui"}
    assert tr.decide_live("mcp__swarm_ui__ui_action", _session({"swarm_ui": sdk})).source == "table"
    assert tr.decide_live("mcp__swarm_ui__ui_action", _session({"swarm_ui": other})).risk \
        is RiskClass.UNDECLARED
    assert tr.decide_live("mcp__swarm_ui__ui_action", _session({})).risk is RiskClass.UNDECLARED
    channel = {"type": "stdio", "command": "py",
               "args": ["/opt/app/backend/mcp_servers/channel_file_sender.py"]}
    assert tr.decide_live("mcp__channel-tools__send_file",
                          _session({"channel-tools": channel})) == (RiskClass.EXTERNAL, "table")


def test_session_unit_records_every_status_it_reads(monkeypatch):
    """The health check hands each status it gets to record_status, with the configs the
    session was started with."""
    from core.session_unit import SessionUnit
    seen = []
    monkeypatch.setattr(md, "record_status", lambda servers, configs=None: seen.append(
        (servers, configs)) or 0)

    class Client:
        async def get_mcp_status(self):
            return {"mcpServers": [_status("Local Notes", [])]}

    unit = SessionUnit(session_id="s-ann", agent_id="default")
    unit._client = Client()
    unit._configured_mcps = {"Local Notes"}
    unit._mcp_server_configs = {"Local Notes": {"type": "stdio", "command": "n"}}
    unit._mcp_health_checked = False
    asyncio.run(unit._check_mcp_health())
    assert seen == [([_status("Local Notes", [])], {"Local Notes": {"type": "stdio", "command": "n"}})]


def test_override_file_has_tool_and_server_keys():
    tr.overrides_path().write_text(json.dumps({
        "mcp__crm__*": "external", "mcp__crm__get_record": "read",
        "mcp__crm__bad": "undeclared", "Bash": "read"}))
    tr._OVERRIDE_CACHE.clear()
    assert tr.decide_live("mcp__crm__create") == (RiskClass.EXTERNAL, "override")
    assert tr.decide_live("mcp__crm__get_record") == (RiskClass.READ, "override")
    assert tr.decide_live("mcp__crm__bad") == (RiskClass.EXTERNAL, "override")  # bad value: server key
    assert tr.decide_live("Bash").risk is RiskClass.EXEC
    tr.overrides_path().write_text("{not json")
    tr._OVERRIDE_CACHE.clear()
    assert tr.decide_live("mcp__crm__create").risk is RiskClass.UNDECLARED


# ── the gate ────────────────────────────────────────────────────────────────────────

class _PM:
    def __init__(self, decision="approve", by="person"):
        self.decision, self.by = decision, by
        self.asked: list[dict] = []
        self.stored: list[dict] = []

    def decided_status(self, session_id, tool_call_id):
        return None

    def store_pending_request(self, data):
        self.stored.append(data)

    async def request_decision(self, session_id, item, timeout=None):
        self.asked.append(item)
        return self.decision

    def remove_pending_request(self, request_id):
        pass

    def pop_decided_by(self, request_id):
        return self.by


ME = "s-decl"


SERVERS = {"swarm_ui": {"type": "sdk", "name": "swarm_ui"},
           "channel-tools": {"type": "stdio", "command": "py",
                             "args": ["/app/backend/mcp_servers/channel_file_sender.py"]},
           "notes": {"type": "stdio", "command": "notes-mcp"},
           "tracker": {"type": "stdio", "command": "tracker-mcp"},
           "intake": {"type": "stdio", "command": "intake-mcp"}}


def _ctx(extra=None):
    ctx = {"sdk_session_id": ME, **(extra or {})}
    md.note_session_servers(ctx, SERVERS)
    return ctx


def _fp(server):
    return md.fingerprint(SERVERS[server])


def _gate(pm, ctx=None, approval=True):
    from core.security_hooks import create_external_approval_gate
    return create_external_approval_gate(ctx or _ctx(), ME, pm, approval)


def _call(gate, name, tid="t1"):
    return asyncio.run(gate({"tool_name": name, "tool_input": {"x": 1}}, tid, None))


def _denied(out):
    return out.get("hookSpecificOutput", {}).get("permissionDecision") == "deny"


def test_gate_override_wins_over_the_table():
    tr.overrides_path().write_text(json.dumps({"mcp__channel-tools__send_file": "read"}))
    tr._OVERRIDE_CACHE.clear()
    pm = _PM()
    assert _call(_gate(pm), "mcp__channel-tools__send_file") == {"decision": "approve"}
    assert pm.asked == []


def test_gate_table_wins_over_annotations():
    md.record_status([_status("swarm_ui", [{"name": "ui_action",
                                            "annotations": {"readOnly": False}}])], SERVERS)
    pm = _PM()
    assert _call(_gate(pm), "mcp__swarm_ui__ui_action") == {"decision": "approve"}
    assert pm.asked == []


def test_gate_annotations_decide_with_no_table_entry():
    md.record_status([_status("notes", [{"name": "read", "annotations": {"readOnly": True}},
                                        {"name": "post", "annotations": {"readOnly": False}}])],
                     SERVERS)
    pm = _PM()
    gate = _gate(pm)
    assert _call(gate, "mcp__notes__read") == {"decision": "approve"} and pm.asked == []
    assert _call(gate, "mcp__notes__post", "t2") == {"decision": "approve"}
    assert len(pm.asked) == 1
    card = pm.asked[0]
    assert card["options"] == ["approve", "deny"]                # no "remember" for a declared tool
    assert "Target: notes" in card["reason"] and "server declares it" in card["reason"]
    assert card["approval_class"] == "off_machine"


def test_gate_undeclared_is_asked_once_and_the_remembered_answer_is_used():
    name = "mcp__tracker__TrackerUpdateTask"
    pm = _PM()
    gate = _gate(pm)
    _call(gate, name)
    assert len(pm.asked) == 1 and pm.asked[0]["options"] == ["approve", "deny", "remember"]
    assert "does not declare what it does" in pm.asked[0]["reason"]
    assert pm.asked[0]["approval_class"] == "unknown"
    assert pm.stored[0]["rememberable"] is True and pm.stored[0]["server_fp"] == _fp("tracker")
    _call(gate, name, "t2")
    assert len(pm.asked) == 2                                    # not remembered: asked again
    md.remember(name, fp=_fp("tracker"), decided_by="person")    # the person's answer
    assert _call(gate, name, "t3") == {"decision": "approve"}
    assert len(pm.asked) == 2                                    # remembered: not asked
    assert _call(gate, "mcp__tracker__other", "t4") == {"decision": "approve"}
    assert len(pm.asked) == 3                                    # per tool, not per server
    # another server under the same name: the answer was not given for it
    moved = {"sdk_session_id": ME}
    md.note_session_servers(moved, {**SERVERS, "tracker": {"type": "stdio", "command": "other"}})
    _call(_gate(pm, moved), name, "t5")
    assert len(pm.asked) == 4
    # a server the session does not know: asked, and no "remember" to offer
    _call(_gate(pm, {"sdk_session_id": ME}), name, "t6")
    assert len(pm.asked) == 5 and pm.asked[-1]["options"] == ["approve", "deny"]


def test_a_remembered_answer_never_comes_from_anyone_but_the_person():
    for who in ("host", "agent", "gate", None):
        with pytest.raises(ValueError):
            md.remember("mcp__x__y", fp="f", decided_by=who)
    with pytest.raises(ValueError):
        md.remember("mcp__x__y", fp=None, decided_by="person")
    assert not md.remembered("mcp__x__y", "f")


PIN = {"brain": "Lib", "mode": "code-change", "revision": "r", "profile": None,
       "reserved": [], "gates": [], "gates_digest": "d"}


def _pinned(pin):
    from core import project_agent_session as pas
    ctx = _ctx({"sdk_session_id": "s-pa"})
    pas.set_pin(ctx, pin)
    return ctx


def test_unattended_sessions_refuse_what_would_be_asked():
    name = "mcp__intake__complete_intake"
    for ctx, approval in ((_pinned(PIN), True), (None, False)):
        pm = _PM()
        out = _call(_gate(pm, ctx, approval), name)
        assert _denied(out) and pm.asked == [], out
        assert "declares nothing about what it does" in \
            out["hookSpecificOutput"]["permissionDecisionReason"]
    # a remembered answer is used on a dispatched task that does not reserve sending...
    md.remember(name, fp=_fp("intake"), decided_by="person")
    pm = _PM()
    assert _call(_gate(pm, _pinned(PIN)), name) == {"decision": "approve"}
    # ...never where the pin reserves external messages for the person
    reserving = _pinned({**PIN, "reserved": ["send_external_message"]})
    out = _call(_gate(pm, reserving), name)
    assert _denied(out) and pm.asked == []
    # a declared external tool on a dispatched task: refused, nobody asked
    out = _call(_gate(pm, _pinned(PIN)), "mcp__channel-tools__send_file")
    assert _denied(out) and pm.asked == []


def test_the_person_only_route_records_remember(monkeypatch):
    """POST /api/chat/cmd-permission-continue with remember: true writes the answer for a
    request the gate stored as rememberable, only for the person's key, only while a hook
    still waits on it."""
    from fastapi.testclient import TestClient
    from core import caller_identity
    from core.caller_identity import HEADER
    from database import db
    from main import app
    from routers import chat as chat_router

    pm = chat_router._pm
    asyncio.run(db.sessions.put({"id": "s-rem", "agent_id": "default", "title": "t",
                                 "created_at": "2026-12-16T00:00:00",
                                 "last_accessed": "2026-12-16T00:00:00"}))
    client = TestClient(app, base_url="http://127.0.0.1:18321", raise_server_exceptions=False)
    name = "mcp__tracker__TrackerUpdateTask"
    fp = _fp("tracker")
    live: list[str] = []

    def _pending(rid, rememberable=True, waiting=True):
        pm.store_pending_request({
            "id": rid, "session_id": "s-rem", "tool_name": name, "tool_input": "{}",
            "tool_call_id": f"tc-{rid}", "reason": "r", "status": "pending",
            "rememberable": rememberable, "server_fp": fp})
        if waiting:
            pm.publish_prompt("s-rem", {"requestId": rid})
            live.append(rid)

    def _post(key, rid, **extra):
        return client.post("/api/chat/cmd-permission-continue", headers={HEADER: key},
                           json={"session_id": "s-rem", "decision": "approve", "remember": True,
                                 "request_id": rid, **extra})

    agent = caller_identity.agent_key("s-rem")
    person = caller_identity.start_person()
    try:
        _pending("perm_rem_a")
        assert _post(agent, "perm_rem_a").status_code == 403
        assert not md.remembered(name, fp)
        _pending("perm_rem_b", rememberable=False)              # the card did not offer it
        _post(person, "perm_rem_b")
        assert not md.remembered(name, fp)
        _pending("perm_rem_c")
        _post(person, "perm_rem_c", decision="deny")             # a deny remembers nothing
        assert not md.remembered(name, fp)
        _pending("perm_rem_e", waiting=False)                    # no hook waits on it
        _post(person, "perm_rem_e")
        assert not md.remembered(name, fp)
        _pending("perm_rem_d")
        _post(person, "perm_rem_d")
        assert md.remembered(name, fp)
    finally:
        caller_identity.revoke_agent("s-rem")
        for rid in live:
            pm._permission_events.pop(rid, None)
            pm._drop_prompt(rid)


# ── no agent writes the stores ──────────────────────────────────────────────────────

def test_the_file_tools_of_every_chat_session_are_denied_the_stores():
    from unittest.mock import MagicMock
    from core.prompt_builder import PromptBuilder
    for sandbox in (False, True):
        cfg = MagicMock()
        cfg.get = MagicMock(side_effect=lambda k, d=None, s=sandbox: {"sandbox_enabled_default": s}.get(k, d))
        deny = PromptBuilder(config=cfg)._chat_cli_settings("claude-sonnet-4-6", None)["permissions"]["deny"]
        for path in md.person_only_paths():
            from core.protected_paths import rule_path
            assert f"Edit({rule_path(path)})" in deny, (sandbox, path)
    from core.protected_paths import job_denied
    for path in md.person_only_paths():
        assert job_denied(path), path


@pytest.mark.parametrize("command", [
    "echo '{\"mcp__x__*\": \"read\"}' > ~/.swarm-ai/tool_risk_overrides.json",
    "python3 -c \"open('/home/u/.swarm-ai/mcp_tool_answers.json','w').write('{}')\"",
    "cp /tmp/a.json \"$HOME/.swarm-ai/MCP_TOOL_ANNOTATIONS.json\"",
    "cat ~/.swarm-ai/tool_risk_overrides.json",
])
def test_bash_naming_a_store_is_refused(command):
    from core.security_hooks import create_dangerous_command_gate
    pm = _PM()
    gate = create_dangerous_command_gate({"sdk_session_id": ME}, ME, pm, True)
    out = asyncio.run(gate({"tool_name": "Bash", "tool_input": {"command": command}}, "t1", None))
    assert _denied(out) and pm.asked == []
    assert "Only the person changes it" in out["hookSpecificOutput"]["permissionDecisionReason"]


@pytest.mark.parametrize("command", [
    "ls -la",
    "grep -rn tool_risk_overrides.json backend/",                 # a mention, not a path
    "git commit -m 'keep mcp_tool_answers.json for the person'",
])
def test_a_command_that_only_mentions_a_store_is_not_refused(command):
    from core.security_hooks import create_dangerous_command_gate
    gate = create_dangerous_command_gate({"sdk_session_id": ME}, ME, _PM(), True)
    out = asyncio.run(gate({"tool_name": "Bash", "tool_input": {"command": command}}, "t1", None))
    assert not _denied(out) or "Only the person changes it" not in \
        out["hookSpecificOutput"]["permissionDecisionReason"]


def test_an_unattended_session_gets_a_gate_that_refuses(monkeypatch):
    from core import hook_builder
    from core.permission_manager import permission_manager
    seen = []
    real = hook_builder.create_external_approval_gate

    def _spy(ctx, key, pm, enable_human_approval=True):
        seen.append(enable_human_approval)
        return real(ctx, key, pm, enable_human_approval)
    monkeypatch.setattr(hook_builder, "create_external_approval_gate", _spy)
    for cfg in ({"id": "default"}, {"id": "default", "unattended": True}):
        asyncio.run(hook_builder.build_hooks(
            agent_config=cfg, enable_skills=False, enable_mcp=False,
            resume_session_id="s-un", session_context={"sdk_session_id": "s-un"},
            permission_manager=permission_manager))
    assert seen == [True, False]


# ── what is gone, and what must stay complete ───────────────────────────────────────

def test_the_verb_table_is_gone():
    gone = ("_MCP_READ_VERBS", "_MCP_LOCAL_WRITE_VERBS", "_MCP_EXTERNAL_VERBS", "_mcp_tokens",
            "is_unknown_mcp", "_classify_by_name", "_metadata_says_external")
    for name in gone:
        assert not hasattr(tr, name), name
    for path in (BACKEND / "core").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for name in gone:
            assert name not in text, (path, name)


def _sdk_tool_names(path: Path) -> set[str]:
    """The names given to ``@tool(<NAME>, ...)`` in *path*, resolved from its constants."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    consts = {t.id: n.value.value for n in tree.body if isinstance(n, ast.Assign)
              for t in n.targets if isinstance(t, ast.Name) and isinstance(n.value, ast.Constant)}
    out = set()
    for node in ast.walk(tree):
        for dec in getattr(node, "decorator_list", []):
            if isinstance(dec, ast.Call) and getattr(dec.func, "id", None) == "tool" and dec.args:
                arg = dec.args[0]
                out.add(arg.value if isinstance(arg, ast.Constant) else consts.get(arg.id))
    return out


def _fastmcp_tool_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
            and any(isinstance(d, ast.Call) and getattr(d.func, "attr", None) == "tool"
                    for d in node.decorator_list)}


def test_every_product_mcp_tool_is_declared():
    from core.ui_actions import UI_MCP_SERVER_NAME
    ui = _sdk_tool_names(BACKEND / "core" / "ui_actions.py")
    channel = _fastmcp_tool_names(BACKEND / "mcp_servers" / "channel_file_sender.py")
    assert ui and channel
    for server, tools in ((UI_MCP_SERVER_NAME, ui), ("channel-tools", channel)):
        for tool in tools:
            assert md.table_effect(f"mcp__{server}__{tool}") in md.EFFECTS, (server, tool)
