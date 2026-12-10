"""A Bot setting change from chat, approved by the person on one card
(core/bots/chat_change.py, core/bot_change_gate.py, ``POST /api/bots/chat-change``).

What is tested (each safety rule has a test that fails without it):
- ``build_change`` lists every setting with its current value and the requested one and
  writes nothing; invalid arguments and values already set are refused before any card;
- the gate shows ONE card listing every change, one line each, values escaped so no value
  forges a line; an unwatched session (Hive, dispatched task, unattended, approval off,
  channel, no desktop unit) is denied at once with no card published and a
  ``prompted: false`` row in gate_decisions.jsonl;
- approving applies all three settings through the page's writers (record hashes noted:
  the Bot reads as unchanged), as the person's decision; denying applies none;
- the daemon refuses: no approval, a different change, a replayed approval, an approval
  from another session, an expired one, and a before that changed since the card; a
  failed crux read applies nothing;
- only a person's decision records an approval: a host answer, an answer with no decider
  and any other ``by`` record none, and nothing but the gate calls ``record_approval``;
- the page routes keep refusing an agent; the command says a refusal and exits 1; the
  s_bot-builder instructions say how to propose a change.
Methodology: a workspace with two Brains and one Bot (tests.bots_fixtures), the crux options
in a temporary directory with the queue read stubbed at ``validate_identity`` (the real
``set_alias`` writes), a fake permission manager standing in for the person's click, the
router on a bare app with a caller (tests.caller_helpers), and for the command a local
HTTP server on a free port. No network.
"""
from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.bots import chat_change, record_hashes, store
from core.bots.review_sources import crux
from core.caller_identity import Caller
from tests.bots_fixtures import BOT, POLICY, make_workspace
from tests.caller_helpers import with_caller

SESSION = "sess-chat-A"
OTHER = "sess-chat-B"
CMD = ('"$SWARM_BACKEND_BIN" bots change inbox-bot --brain SecDLC=internal-ok '
       '--read-brain +SecDLC --own-changes on')
ARGV = ["inbox-bot", "--brain", "SecDLC=internal-ok", "--read-brain", "+SecDLC", "--own-changes", "on"]


# ── fixtures ─────────────────────────────────────────────────────────────────────────

@pytest.fixture
def ws(tmp_path, monkeypatch):
    ws = make_workspace(tmp_path, monkeypatch, brains=("AF", "SecDLC"))
    store.set_policy(BOT, {**POLICY, "read": {"brains": ["AF"], "personal": []}})
    state = tmp_path / "crux"
    monkeypatch.setattr(crux, "_default_state_dir", lambda: state)
    crux._write_json(state / "crux-options.json", {"alias": "tester", "host": "review.example.test"})

    async def queue_read_works(self, alias, host):
        return alias, host
    monkeypatch.setattr(crux.CruxReviewSource, "validate_identity", queue_read_works)
    monkeypatch.setattr(chat_change, "_clock", lambda: 1000.0)
    chat_change._clear()
    yield ws
    chat_change._clear()


@pytest.fixture
def rows(monkeypatch, tmp_path):
    """gate_decisions.jsonl rows, written at once (not on the worker pool)."""
    from core import gate_decision_log
    log = tmp_path / "gate_decisions.jsonl"
    monkeypatch.setenv("SWARM_GATE_LOG", str(log))
    monkeypatch.setattr(gate_decision_log, "record_decision_soon", gate_decision_log.record_decision)

    def read() -> list[dict]:
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    return read


class Unit:
    def __init__(self, channel: bool = False) -> None:
        self._has_channel_context = channel


class Router:
    def __init__(self, units: dict) -> None:
        self.units = units

    def get_unit(self, sid):
        return self.units.get(sid)


@pytest.fixture
def desktop(monkeypatch):
    """Two attended desktop sessions, no pin, not a Hive."""
    from core import project_agent_session, session_registry
    monkeypatch.delenv("SWARMAI_MODE", raising=False)

    async def no_pin(ctx):
        return None
    monkeypatch.setattr(project_agent_session, "current_pin", no_pin)
    router = Router({SESSION: Unit(), OTHER: Unit()})
    monkeypatch.setattr(session_registry, "session_router", router)
    return router


class Person:
    """The permission manager with the person's answer already decided."""

    def __init__(self, decision: str = "approve", by="person") -> None:
        self.decision, self.by = decision, by
        self.published: list[dict] = []
        self.stored: list[dict] = []

    def store_pending_request(self, request):
        self.stored.append(request)

    async def request_decision(self, session_id, item):
        self.published.append({"session": session_id, **item})
        return self.decision

    def pop_decided_by(self, request_id):
        return self.by

    def remove_pending_request(self, request_id):
        pass


def _gate(pm, session=SESSION, **kw):
    from core.bot_change_gate import create_bot_change_gate
    return create_bot_change_gate({"sdk_session_id": session}, session, pm, **kw)


def _run(gate, command=CMD):
    return asyncio.run(gate({"tool_name": "Bash", "tool_input": {"command": command}}, "tu-1", None))


def _denied(result) -> bool:
    return (result.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny"


@pytest.fixture
def client():
    app = FastAPI()
    from routers import bots as bots_router
    app.include_router(bots_router.router)
    holder = with_caller(app, Caller("agent", SESSION))
    c = TestClient(app)
    c.holder = holder
    return c


def _settings() -> tuple:
    return (store.brain_visibility("SecDLC"), store.get_policy(BOT).brains,
            crux.load_options().get("own_changes") is True)


BEFORE = ("owner-only", ("AF",), False)
AFTER = ("internal-ok", ("AF", "SecDLC"), True)


# ── the change ───────────────────────────────────────────────────────────────────────

def test_build_change_lists_before_after_and_writes_nothing(ws):
    files = sorted(p for p in store.bots_root().rglob("*") if p.is_file())
    stamp = {p: p.read_bytes() for p in files}
    change = chat_change.build_change(ws, chat_change.parse_args(ARGV))
    assert [c["setting"] for c in change["changes"]] == [chat_change.BRAIN, chat_change.POLICY,
                                                         chat_change.OWN_CHANGES]
    vis, pol, own = change["changes"]
    assert (vis["brain"], vis["before"], vis["after"]) == ("SecDLC", "owner-only", "internal-ok")
    assert pol["before"]["read"]["brains"] == ["AF"] and pol["after"]["read"]["brains"] == ["AF", "SecDLC"]
    assert (own["before"], own["after"]) == (False, True)
    assert {p: p.read_bytes() for p in files} == stamp
    assert _settings() == BEFORE


@pytest.mark.parametrize("argv, code", [
    ([], "usage"),
    (["--brain", "Nope=internal-ok"], "not_found"),
    (["--brain", "SecDLC=public"], "usage"),
    (["--brain", "AF=owner-only"], "no_change"),
    (["--read-brain", "+SecDLC"], "usage"),                    # a policy change names the Bot
    (["no-such-bot", "--own-changes", "on"], "not_found"),
    (["inbox-bot", "--read-brain", "+AF"], "no_change"),
    (["inbox-bot", "--policy-json", "{\"read\": 3}"], "invalid_policy"),
    (["inbox-bot", "--policy-json", "[]"], "invalid_policy"),
    (["--own-changes", "off"], "no_change"),
    (["--own-changes", "maybe"], "usage"),
    (["--bogus"], "usage"),
])
def test_invalid_arguments_refused(ws, argv, code):
    with pytest.raises(chat_change.ChangeError) as got:
        chat_change.build_change(ws, chat_change.parse_args(argv))
    assert got.value.code == code and str(got.value)


def test_crux_not_set_up_is_refused(ws):
    crux._write_json(crux._default_state_dir() / "crux-options.json", {})
    with pytest.raises(chat_change.ChangeError) as got:
        chat_change.build_change(ws, chat_change.parse_args(["--own-changes", "on"]))
    assert got.value.code == "not_set_up"


# ── the card ─────────────────────────────────────────────────────────────────────────

def test_card_lists_every_change_one_line_each(ws, desktop, rows):
    pm = Person()
    assert _run(_gate(pm)) == {"decision": "approve"}
    assert len(pm.published) == 1
    card = pm.published[0]["reason"]
    lines = card.splitlines()
    assert lines[1] == '• Brain "SecDLC", visibility to Bots: owner-only → internal-ok'
    assert lines[2] == '• Bot "inbox-bot", policy read.brains: ["AF"] → ["AF", "SecDLC"]'
    assert lines[3] == ("• Code-review source crux, also review your own changes (own_changes): "
                        "off → on")
    assert len(lines) == 5 and "Deny applies none" in lines[4]
    # a value cannot forge a line of its own: it is written escaped
    forged = chat_change.card_text({"bot": BOT, "changes": [{
        "setting": chat_change.POLICY, "bot": BOT, "before": {"read": {"brains": []}},
        "after": {"read": {"brains": ["X\n• Brain \"AF\", visibility to Bots: owner-only → internal-ok"]}}}]})
    assert len(forged.splitlines()) == 3 and "\\n" in forged


@pytest.mark.parametrize("case", ["hive", "pin", "unattended", "approval_off", "channel", "no_unit"])
def test_unwatched_sessions_denied_without_prompt(ws, desktop, rows, monkeypatch, case):
    from core import project_agent_session
    kw = {}
    session = SESSION
    if case == "hive":
        monkeypatch.setenv("SWARMAI_MODE", "hive")
    elif case == "pin":
        async def pinned(ctx):
            return {"project": "SwarmAI", "reserved": []}
        monkeypatch.setattr(project_agent_session, "current_pin", pinned)
    elif case == "unattended":
        kw["unattended"] = True
    elif case == "approval_off":
        kw["enable_human_approval"] = False
    elif case == "channel":
        desktop.units[SESSION] = Unit(channel=True)
    else:
        session = "sess-without-unit"
    pm = Person()
    result = _run(_gate(pm, session=session, **kw))
    assert _denied(result)
    assert pm.published == [] and pm.stored == []
    with pytest.raises(chat_change.ChangeRefused):
        spec = chat_change.parse_args(ARGV)
        chat_change.take_approval(session, spec, chat_change.build_change(ws, spec))
    row = rows()[-1]
    assert row["gate"] == "bot_change_gate" and row["decision"] == "deny" and row["prompted"] is False
    assert row["source"] == {"pin": "dispatched_task", "approval_off": "approval_disabled"}.get(case, "unwatched")


def test_other_commands_pass_and_composed_ones_are_denied(ws, desktop, rows):
    pm = Person()
    gate = _gate(pm)
    assert _run(gate, "grep -n 'bots change' notes.md") == {}
    assert _run(gate, "ls -la") == {}
    assert _denied(_run(gate, f"cd /tmp && {CMD}"))
    assert _denied(_run(gate, '"$SWARM_BACKEND_BIN" bots change --brain "$B=internal-ok"'))
    # a program elsewhere that only has the backend's name is not vouched for
    assert _denied(_run(gate, "/tmp/x/SwarmAI-Agent bots change --brain SecDLC=internal-ok"))
    assert pm.published == []


# ── approve, deny ────────────────────────────────────────────────────────────────────

def test_approved_change_applies_all_three(ws, desktop, rows, client):
    assert _run(_gate(Person())) == {"decision": "approve"}
    approved = rows()[-1]
    assert (approved["decision"], approved["source"], approved["decided_by"]) == ("approve", "person", "person")
    assert approved["prompted"] is True and len(approved["change_sha"]) == 64
    r = client.post("/api/bots/chat-change", json={"argv": ARGV})
    assert r.status_code == 200, r.text
    assert r.json()["decided_by"] == "person" and r.json()["change"] == approved["change_sha"]
    assert len(r.json()["applied"]) == 3
    assert _settings() == AFTER
    # written as a page save writes: the record hashes know these files
    assert record_hashes.changed(BOT) == []
    applied = rows()[-1]
    assert (applied["gate"], applied["decision"], applied["decided_by"]) == ("bot_change_apply", "applied", "person")


def test_denied_card_applies_nothing(ws, desktop, rows, client):
    for answer in ("deny", "timeout"):
        result = _run(_gate(Person(answer, by="person" if answer == "deny" else None)))
        assert _denied(result)
        r = client.post("/api/bots/chat-change", json={"argv": ARGV})
        assert r.status_code == 409 and r.json()["detail"]["code"] == "no_approval"
        assert _settings() == BEFORE
    assert [row["decision"] for row in rows() if row["gate"] == "bot_change_gate"] == ["deny", "timeout"]


# ── refusals ─────────────────────────────────────────────────────────────────────────

def _code(r) -> str:
    return r.json()["detail"]["code"]


def test_apply_refusals(ws, desktop, rows, client, monkeypatch):
    post = lambda argv=ARGV: client.post("/api/bots/chat-change", json={"argv": argv})  # noqa: E731
    # no approval at all
    assert _code(post()) == "no_approval"
    # a different change than the one approved
    assert _run(_gate(Person())) == {"decision": "approve"}
    assert _code(post(["--brain", "AF=internal-ok"])) == "different_change"
    # the approval of another session
    client.holder["caller"] = Caller("agent", OTHER)
    assert _code(post()) == "other_session"
    client.holder["caller"] = Caller("agent", SESSION)
    # too old
    monkeypatch.setattr(chat_change, "_clock", lambda: 1000.0 + chat_change.APPROVAL_TTL_S + 1)
    assert _code(post()) == "expired"
    monkeypatch.setattr(chat_change, "_clock", lambda: 2000.0)
    assert _settings() == BEFORE
    # a before that changed since the card: someone saved the policy meanwhile
    assert _run(_gate(Person())) == {"decision": "approve"}
    store.set_policy(BOT, {**POLICY, "read": {"brains": ["AF", "Beta"], "personal": []}})
    r = post()
    assert r.status_code == 409 and _code(r) == "stale" and "policy" in r.json()["detail"]["message"]
    assert store.brain_visibility("SecDLC") == "owner-only"
    store.set_policy(BOT, {**POLICY, "read": {"brains": ["AF"], "personal": []}})
    # replayed: one approval applies once
    assert _run(_gate(Person())) == {"decision": "approve"}
    assert post().status_code == 200
    assert _settings() == AFTER
    store.set_brain_visibility(ws, "SecDLC", "owner-only")
    assert _code(post()) == "used"
    assert store.brain_visibility("SecDLC") == "owner-only"
    assert {row["decision"] for row in rows() if row["gate"] == "bot_change_apply"} == {"refused", "applied"}


def test_crux_failure_applies_nothing(ws, desktop, rows, client, monkeypatch):
    from core.inbox.sources.common import SourceUnavailable

    async def queue_read_fails(self, alias, host):
        raise SourceUnavailable("crux: the queue could not be read")
    monkeypatch.setattr(crux.CruxReviewSource, "validate_identity", queue_read_fails)
    assert _run(_gate(Person())) == {"decision": "approve"}
    r = client.post("/api/bots/chat-change", json={"argv": ARGV})
    assert r.status_code == 422 and _code(r) == "not_saved"
    assert "the queue could not be read" in r.json()["detail"]["message"]
    assert r.json()["detail"]["applied"] == []
    assert _settings() == BEFORE


# ── who may approve ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("by", ["host", None])
def test_only_a_person_decision_records_an_approval(ws, desktop, rows, client, by):
    result = _run(_gate(Person("approve", by=by)))
    assert _denied(result)
    r = client.post("/api/bots/chat-change", json={"argv": ARGV})
    assert _code(r) == "no_approval" and _settings() == BEFORE
    spec = chat_change.parse_args(ARGV)
    change = chat_change.build_change(ws, spec)
    for who in ("host", "agent", "auto", "gate", ""):
        with pytest.raises(ValueError):
            chat_change.record_approval(SESSION, spec, change, by=who)


def test_only_the_gate_records_approvals():
    """No route, CLI or other module can make an approval: the gate is the one caller."""
    import re
    call = re.compile(r"(?<![\w.])(?:chat_change\.)?record_approval\(")
    root = Path(__file__).resolve().parents[1]
    callers = sorted(str(p.relative_to(root)) for p in root.rglob("*.py")
                     if ".venv" not in p.parts and "tests" not in p.parts
                     and call.search(p.read_text(encoding="utf-8", errors="replace")))
    assert callers == ["core/bot_change_gate.py", "core/bots/chat_change.py"]
    gate_src = (root / "core" / "bot_change_gate.py").read_text(encoding="utf-8")
    assert len(call.findall(gate_src)) == 1


def test_a_non_agent_caller_cannot_apply(ws, client):
    for caller in (Caller("person"), Caller("job", "j1"), Caller("none"),
                   Caller("agent", SESSION, restricted=True)):
        client.holder["caller"] = caller
        assert client.post("/api/bots/chat-change", json={"argv": ARGV}).status_code == 403


def test_page_routes_still_refuse_an_agent(ws, client):
    client.holder["caller"] = Caller("agent", SESSION)
    assert client.put("/api/bots/brain-visibility/SecDLC", json={"visibility": "internal-ok"}).status_code == 403
    assert client.put(f"/api/bots/{BOT}/policy", json={"policy": POLICY}).status_code == 403
    assert client.put("/api/bots/review-sources/crux", json={
        "alias": "tester", "host": "review.example.test", "own_changes": True}).status_code == 403
    assert _settings() == BEFORE


# ── the command and the skill ────────────────────────────────────────────────────────

class _Refuses(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802 — the stdlib's name
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        body = json.dumps({"detail": {"code": "no_approval", "message": "the person has not approved "
                                      "this change", "applied": []}}).encode()
        self.send_response(409)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def test_cli_says_the_refusal_and_exits_non_zero(monkeypatch, capsys):
    server = HTTPServer(("127.0.0.1", 0), _Refuses)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setenv("SWARM_BACKEND_PORT", str(server.server_address[1]))
        code = chat_change.main(["change", "--brain", "SecDLC=internal-ok"])
    finally:
        server.shutdown()
    assert code == 1
    err = capsys.readouterr().err
    assert "not applied" in err and "the person has not approved this change" in err
    assert chat_change.main(["change", "--brain"]) == 64


class _Slow(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        import time
        time.sleep(2)

    def log_message(self, *args):
        pass


def test_cli_says_a_slow_apply_may_still_happen(monkeypatch, capsys):
    server = HTTPServer(("127.0.0.1", 0), _Slow)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        monkeypatch.setenv("SWARM_BACKEND_PORT", str(server.server_address[1]))
        monkeypatch.setattr(chat_change, "TIMEOUT_S", 0.3)
        code = chat_change.main(["change", "--brain", "SecDLC=internal-ok"])
    finally:
        server.shutdown()
    assert code == 2
    err = capsys.readouterr().err
    assert "may still apply the change" in err and "cannot reach" not in err


def test_skill_says_how_to_propose_a_change():
    root = Path(__file__).resolve().parents[1]
    text = (root / "skills" / "s_bot-builder" / "INSTRUCTIONS.md").read_text(encoding="utf-8")
    assert '"$SWARM_BACKEND_BIN" bots change' in text
    for word in ("--brain", "--read-brain", "--policy-json", "--own-changes", "approval card"):
        assert word in text


def test_apply_checks_every_before_first_and_again_under_the_lock(ws, monkeypatch):
    """A value that moved before the apply stops it before the crux option is written; one
    that moves while the crux read runs (a page save meanwhile) stops the local writes."""
    from core.bots import settings
    spec = chat_change.parse_args(ARGV)
    change = chat_change.build_change(ws, spec)
    store.set_brain_visibility(ws, "SecDLC", "internal-ok")
    with pytest.raises(chat_change.ChangeRefused) as got:
        asyncio.run(chat_change.apply_change(ws, change))
    assert got.value.code == "stale" and got.value.applied == []
    assert crux.load_options().get("own_changes") is not True
    store.set_brain_visibility(ws, "SecDLC", "owner-only")
    real = settings.set_crux_source

    async def page_save_meanwhile(alias, host, own):
        out = await real(alias, host, own)
        store.set_policy(BOT, {**POLICY, "read": {"brains": ["AF", "Beta"], "personal": []}})
        return out
    monkeypatch.setattr(settings, "set_crux_source", page_save_meanwhile)
    with pytest.raises(chat_change.ChangeRefused) as got:
        asyncio.run(chat_change.apply_change(ws, change))
    # all or none: the crux option written during the read is put back
    assert got.value.code == "stale" and got.value.applied == []
    assert "own_changes was put back" in str(got.value)
    assert crux.load_options().get("own_changes") is False
    assert store.brain_visibility("SecDLC") == "owner-only"
    assert store.get_policy(BOT).brains == ("AF", "Beta")


def test_a_brain_removed_after_the_approval_applies_nothing(ws, monkeypatch):
    import shutil
    from core.bots import settings
    spec = chat_change.parse_args(ARGV)
    change = chat_change.build_change(ws, spec)
    real = settings.set_crux_source

    async def brain_removed_meanwhile(alias, host, own):
        out = await real(alias, host, own)
        shutil.rmtree(ws / "Projects" / "SecDLC", ignore_errors=True)
        return out
    monkeypatch.setattr(settings, "set_crux_source", brain_removed_meanwhile)
    with pytest.raises(chat_change.ChangeRefused) as got:
        asyncio.run(chat_change.apply_change(ws, change))
    assert got.value.code == "not_found" and got.value.status == 422 and got.value.applied == []
    assert crux.load_options().get("own_changes") is False
    assert store.get_policy(BOT).brains == ("AF",)
    # removed before the apply: refused before anything is written
    monkeypatch.setattr(settings, "set_crux_source", real)
    with pytest.raises(chat_change.ChangeRefused) as got:
        asyncio.run(chat_change.apply_change(ws, change))
    assert got.value.code == "not_found" and "nothing was applied" in str(got.value)
    assert crux.load_options().get("own_changes") is False


def test_a_write_that_fails_puts_back_what_was_written(ws, monkeypatch):
    spec = chat_change.parse_args(["inbox-bot", "--brain", "SecDLC=internal-ok", "--read-brain", "+SecDLC"])
    change = chat_change.build_change(ws, spec)

    def disk_full(*args, **kwargs):
        raise OSError("No space left on device: /private/path")
    monkeypatch.setattr(store, "set_brain_visibility", disk_full)
    with pytest.raises(chat_change.ChangeRefused) as got:
        asyncio.run(chat_change.apply_change(ws, change))
    assert got.value.code == "not_saved" and got.value.applied == []
    assert "/private/path" not in str(got.value)        # fixed words, never the error's text
    assert store.get_policy(BOT).brains == ("AF",)


def test_an_approval_binds_the_exact_change(ws):
    """The same command, made into another change by a value that moved, is refused by the
    approval itself (its sha), before anything is applied."""
    spec = chat_change.parse_args(ARGV)
    chat_change.record_approval(SESSION, spec, chat_change.build_change(ws, spec), by="person")
    store.set_policy(BOT, {**POLICY, "read": {"brains": ["AF", "Beta"], "personal": []}})
    now = chat_change.build_change(ws, spec, allow_noop=True)
    with pytest.raises(chat_change.ChangeRefused) as got:
        chat_change.take_approval(SESSION, spec, now)
    assert got.value.code == "stale"
    assert 'Bot "inbox-bot" policy is now' in str(got.value)


def test_the_real_prompt_path_carries_the_person_click(ws, desktop, rows, client, tmp_path):
    """The card goes on the session's prompt board of the real PermissionManager; the
    person's click (``set_permission_decision(..., by="person")``, what the chat route does
    for the person's caller) is what lets the change apply."""
    from core.permission_manager import PermissionManager
    pm = PermissionManager(persist_path=tmp_path / "pending.json")

    async def scenario():
        gate = _gate(pm)
        task = asyncio.ensure_future(gate({"tool_name": "Bash", "tool_input": {"command": CMD}},
                                          "tu-9", None))
        for _ in range(200):
            board = pm.open_prompts(SESSION)
            if board:
                break
            await asyncio.sleep(0.01)
        assert len(board) == 1 and board[0]["reason"].count("\n•") == 3
        pm.set_permission_decision(board[0]["requestId"], "approve", "person")
        return await task
    assert asyncio.run(scenario()) == {"decision": "approve"}
    r = client.post("/api/bots/chat-change", json={"argv": ARGV})
    assert r.status_code == 200 and _settings() == AFTER
