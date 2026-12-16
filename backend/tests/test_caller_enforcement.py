"""Trust boundary step 2: a write needs a caller credential, a restricted agent stays off
the owner's routes, a job cannot write through the daemon what its sandbox may not, and
the checks this replaced are gone (core/caller_identity.py, middleware/caller_identity.py,
core/caller_policy.py; docs/design/2026-11-30-caller-inventory.md).

Questions answered:
1. does every unsafe-method route of the app answer 401 to a request with no credential,
   except POST /api/caller/claim and the Bedrock thinking gateway, while a read passes?
2. is a restricted (non-owner channel) agent refused the owner's prefixes, any method?
3. is a job caller refused a protected path and the install routes, and an agent not?
4. are the replaced checks (X-Swarm-User-Action, the command-text person-only gates,
   owner_command_denial, the file secrets, rate limiting, the JWT routes) gone, and does
   the webview have its CSP?
5. do the callers that wrote without a key still get through (the app's key, an agent's,
   a job's; the replay backend's person key; the daemon's own jobs in process)?
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.routing import Match

from core import caller_identity
from core.caller_identity import HEADER, Caller, CallerRefused
from middleware.caller_identity import CallerIdentityMiddleware, refusal

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
UNSAFE = ("POST", "PUT", "PATCH", "DELETE")
EXEMPT_EXACT = {("POST", "/api/caller/claim")}


def _concrete(path: str) -> str:
    """A path that the route's template matches: each parameter a plain segment."""
    path = re.sub(r"\{[^}]+:path\}", "x/y", path)
    return re.sub(r"\{[^}]+\}", "x1", path)


def _write_routes() -> "list[tuple[str, str]]":
    from main import app
    out = []
    for r in app.routes:
        path = getattr(r, "path", "")
        for m in sorted(getattr(r, "methods", None) or ()):
            if m in UNSAFE and path:
                out.append((m, path))
    return sorted(set(out))


@pytest.fixture(scope="module")
def app_client():
    from main import app
    # no lifespan: the middleware answers before any route (or any startup state) is reached
    return TestClient(app, base_url="http://127.0.0.1:18321", raise_server_exceptions=False)


def test_every_write_route_without_credential_is_401(app_client):
    routes = _write_routes()
    assert len(routes) > 100, "the route table was not read"
    exempt_seen = []
    for method, template in routes:
        path = _concrete(template)
        r = app_client.request(method, path)
        if (method, template) in EXEMPT_EXACT or template.startswith("/bedrock-gw/"):
            exempt_seen.append(template)
            assert r.status_code != 401 or "X-Swarm-Caller-Key" not in r.text, (method, template)
            continue
        assert r.status_code == 401, (method, template, r.status_code, r.text[:200])
        assert HEADER in r.json()["detail"]
    assert "/api/caller/claim" in exempt_seen
    assert any(t.startswith("/bedrock-gw/") for t in exempt_seen)
    # a key this daemon did not issue is no credential
    assert app_client.post("/api/projects", headers={HEADER: "not-a-key"}).status_code == 401
    # reads need no credential
    assert app_client.get("/health").status_code != 401


def test_refusal_rules():
    agent = Caller("agent", "s1")
    restricted = Caller("agent", "s2", restricted=True)
    assert refusal("POST", "/api/projects", caller_identity.NONE)[0] == 401
    assert refusal("DELETE", "/api/projects/x", caller_identity.NONE)[0] == 401
    assert refusal("GET", "/api/projects", caller_identity.NONE) is None
    assert refusal("POST", "/api/caller/claim", caller_identity.NONE) is None
    assert refusal("POST", "/bedrock-gw/model/m/invoke", caller_identity.NONE) is None
    assert refusal("POST", "/bedrock-gwx/model", caller_identity.NONE)[0] == 401
    assert refusal("POST", "/api/projects", agent) is None
    for kind in ("person", "job", "hive", "system"):
        assert refusal("PUT", "/api/settings", Caller(kind)) is None


def test_restricted_agent_refused_owner_routes(app_client):
    for method, path in [("POST", "/api/swarm-out/dispatch"), ("GET", "/api/swarm-out/runs"),
                         ("GET", "/api/hive/instances"), ("DELETE", "/api/hive/instances/i1"),
                         ("GET", "/api/aws-account"), ("GET", "/api/aws-account/credentials"),
                         ("POST", "/api/system/auth-method")]:
        assert refusal(method, path, Caller("agent", "s", restricted=True))[0] == 403, path
        assert refusal(method, path, Caller("agent", "s")) is None, path
    assert refusal("GET", "/api/hivemind", Caller("agent", "s", restricted=True)) is None
    assert refusal("GET", "/api/projects", Caller("agent", "s", restricted=True)) is None
    # end to end: the key of a restricted session is refused on the owner's routes
    key = caller_identity.agent_key("sess-restricted-e2e", restricted=True)
    try:
        r = app_client.post("/api/swarm-out/dispatch", headers={HEADER: key}, json={})
        assert r.status_code == 403 and "owner" in r.json()["detail"]
        assert app_client.get("/api/swarm-out/runs", headers={HEADER: key}).status_code == 403
        # a later spawn of the same session cannot lift the restriction
        assert caller_identity.agent_key("sess-restricted-e2e") == key
        assert caller_identity.resolve(key).restricted is True
    finally:
        caller_identity.revoke_agent("sess-restricted-e2e")


def test_restricted_key_follows_a_prewarmed_unit_into_its_session():
    key = caller_identity.agent_key("prewarm-restricted-x", restricted=True)
    caller_identity.rebind_agent("prewarm-restricted-x", "real-restricted-x")
    try:
        assert caller_identity.resolve(key) == Caller("agent", "real-restricted-x", True)
    finally:
        caller_identity.revoke_agent("real-restricted-x")


def test_prompt_builder_restricts_only_non_owner_channel_keys():
    from core.prompt_builder import with_caller_key
    own = with_caller_key({}, {"sdk_session_id": "sess-own-k"})
    chan = with_caller_key({}, {"sdk_session_id": "sess-chan-k"}, restricted=True)
    try:
        assert caller_identity.resolve(own[caller_identity.ENV]).restricted is False
        assert caller_identity.resolve(chan[caller_identity.ENV]).restricted is True
    finally:
        caller_identity.revoke_agent("sess-own-k")
        caller_identity.revoke_agent("sess-chan-k")


def test_job_caller_refused_protected_writes(tmp_path, monkeypatch):
    from core import caller_policy, protected_paths
    ws = tmp_path / "SwarmWS"
    (ws / ".claude" / "skills").mkdir(parents=True)
    monkeypatch.setattr(protected_paths, "_workspace", lambda: ws)
    job = Caller("job", "j1")
    agent = Caller("agent", "a1")
    for denied in (ws / ".claude" / "skills" / "evil" / "SKILL.md", ws / ".context" / "SOUL.md",
                   ws / "Services" / "swarm-jobs" / "user-jobs.yaml",
                   ws / "Projects" / "P" / "4-capabilities" / "x.sh",
                   ws / "repo" / ".git" / "hooks" / "pre-commit", ws / "Bots" / "b" / "SOP.md",
                   Path.home() / ".ssh" / "authorized_keys", Path.home() / ".zshrc"):
        assert protected_paths.job_denied(denied), denied
        with pytest.raises(CallerRefused):
            caller_policy.refuse_job_path(job, denied)
        caller_policy.refuse_job_path(agent, denied)        # an agent's write is its own
    for allowed in (ws / "Knowledge" / "Notes" / "n.md", ws / "Projects" / "P" / "2-understanding" / "TECH.md",
                    ws / "Bots" / "b" / "notes.md"):
        assert not protected_paths.job_denied(allowed), allowed
        caller_policy.refuse_job_path(job, allowed)
    # a link into a denied place is denied
    link = ws / "Knowledge" / "link"
    (ws / "Knowledge").mkdir()
    link.symlink_to(ws / ".claude")
    assert protected_paths.job_denied(link / "skills" / "x.md")
    with pytest.raises(CallerRefused):
        caller_policy.refuse_job(job, "install a skill")
    caller_policy.refuse_job(agent, "install a skill")
    with pytest.raises(TypeError):
        caller_policy.refuse_job_path("job", ws / "x")


def test_mcp_router_refuses_a_job_and_workspace_writes_check_it(tmp_path, monkeypatch):
    from core.caller_policy import refuse_job_writes
    from routers import mcp
    monkeypatch.setattr(mcp, "_get_workspace_path", lambda: tmp_path)
    assert any(d.dependency is refuse_job_writes for d in mcp.router.dependencies)
    app = FastAPI()
    app.include_router(mcp.router, prefix="/api/mcp")
    from tests.caller_helpers import with_caller
    holder = with_caller(app, Caller("job", "j2"))
    client = TestClient(app, raise_server_exceptions=False)
    assert client.put("/api/mcp/dev/anything", json={}).status_code == 403
    assert client.patch("/api/mcp/catalog/anything", json={}).status_code == 403
    holder["caller"] = caller_identity.PERSON
    assert client.put("/api/mcp/dev/anything", json={}).status_code != 403


def test_workspace_write_actor_checks_the_caller(tmp_path, monkeypatch):
    from core import protected_paths
    from routers.workspace_api import write_actor
    ws = tmp_path / "SwarmWS"
    (ws / ".context").mkdir(parents=True)
    monkeypatch.setattr(protected_paths, "_workspace", lambda: ws)

    class Req:
        def __init__(self, caller):
            self.state = type("S", (), {"caller": caller})()

    soul = ws / ".context" / "SOUL.md"
    note = ws / "Knowledge" / "Notes" / "n.md"
    assert write_actor(Req(caller_identity.PERSON), soul) == "user"
    assert write_actor(Req(Caller("agent", "a9")), note) == "agent:a9"
    for who in (Caller("agent", "a9"), Caller("job", "j9"), caller_identity.SYSTEM, caller_identity.NONE):
        with pytest.raises(CallerRefused):
            write_actor(Req(who), soul)
    # a folder that holds a context file is the person's too
    with pytest.raises(CallerRefused):
        write_actor(Req(Caller("agent", "a9")), ws / ".context")
    with pytest.raises(CallerRefused):
        write_actor(Req(Caller("job", "j9")), ws / ".claude" / "skills" / "x" / "SKILL.md")


def _source_files(root: Path, suffixes: "tuple[str, ...]") -> "list[Path]":
    out = []
    for p in root.rglob("*"):
        rel = p.relative_to(root).as_posix()
        if any(part in ("node_modules", ".venv", "__pycache__", "target", "dist") for part in p.parts):
            continue
        if "/tests/" in f"/{rel}" or "__tests__" in rel or rel.endswith((".test.ts", ".test.tsx")):
            continue
        if p.is_file() and p.suffix in suffixes:
            out.append(p)
    return out


def test_replaced_checks_are_gone():
    backend_py = _source_files(BACKEND, (".py",))
    desktop = _source_files(REPO / "desktop" / "src", (".ts", ".tsx")) + \
        _source_files(REPO / "desktop" / "src-tauri" / "src", (".rs",))
    for p in backend_py + desktop:
        text = p.read_text(encoding="utf-8", errors="replace")
        assert "x-swarm-user-action" not in text.lower(), p
        for gone in ("X-Swarm-Credentials-Token", "X-Swarm-Wake", "owner_command_denial",
                     "person_only_match", "_HUMAN_ONLY_API_RE", "_USER_ONLY_REDACT_RE",
                     "_USER_ONLY_CHAT_ANSWER_RE", "_staging_decision_denial"):
            assert gone not in text, (gone, p)
    # the process-tree check is used only inside the person-key claim
    users = {p.relative_to(BACKEND).as_posix() for p in backend_py
             if re.search(r"\bcheck_caller\b|core\.inbox import caller|core\.inbox\.caller import",
                          p.read_text(encoding="utf-8", errors="replace"))}
    assert users <= {"core/caller_claim.py", "core/inbox/caller.py", "routers/caller.py"}, users
    for deleted in ("routers/auth.py", "middleware/auth.py", "schemas/auth.py", "middleware/rate_limit.py"):
        assert not (BACKEND / deleted).exists(), deleted
    from core import aws_account
    assert not hasattr(aws_account, "token_ok")
    from core.ingestion import wake
    assert not hasattr(wake, "authenticate") and not hasattr(wake, "key_path")
    # the loopback-peer checks of the replaced routes
    for rel in ("routers/ingestion_redact.py", "routers/cognition_health.py", "routers/eval.py",
                "core/ingestion/wake.py"):
        text = (BACKEND / rel).read_text(encoding="utf-8")
        assert "is_loopback" not in text and "_json_body" not in text, rel
    conf = json.loads((REPO / "desktop" / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
    csp = conf["app"]["security"]["csp"]
    assert "script-src 'self'" in csp and "object-src 'none'" in csp and "frame-src" in csp


def test_existing_callers_still_work():
    # the app's key, an agent's and a job's pass the write rule; nothing else does
    app = FastAPI()

    @app.post("/w")
    async def w(request: Request):
        return {"kind": request.state.caller.kind}

    app.add_middleware(CallerIdentityMiddleware)
    client = TestClient(app)
    person = caller_identity.start_person()
    agent = caller_identity.agent_key("sess-still-works")
    job = caller_identity.issue_job("job-still-works")
    try:
        for key, kind in ((person, "person"), (agent, "agent"), (job, "job")):
            r = client.post("/w", headers={HEADER: key})
            assert r.status_code == 200 and r.json() == {"kind": kind}
        assert client.post("/w").status_code == 401
    finally:
        caller_identity.revoke(job)
        caller_identity.revoke_agent("sess-still-works")


def test_replay_backend_person_key_only_there(tmp_path, monkeypatch):
    from core import resource_monitor
    from core.caller_identity import KeyRegistry
    # a normal daemon: no variable gives it a person key
    monkeypatch.setenv("FEATURE_MAP_PERSON_KEY", "k" * 43)
    monkeypatch.delenv("FEATURE_MAP_SANDBOX", raising=False)
    assert resource_monitor.replay_person_key() is None
    # a key handed in is the registry's person key, and resolves to the person
    reg = KeyRegistry()
    assert reg.start_person("r" * 43) == "r" * 43
    assert reg.resolve("r" * 43) == caller_identity.PERSON
    assert reg.start_person("other") == "r" * 43          # once per process


def test_daemon_jobs_call_in_process(monkeypatch):
    """The daemon's own jobs reach the code path, not the daemon's HTTP routes: the weekly
    cleanup calls apply_action in-process (it only moves old logs into Archives/, so
    nothing is journaled for an actor)."""
    for rel in ("jobs/handlers/brain_setup_resume.py", "jobs/handlers/eval_scheduled.py"):
        text = (BACKEND / rel).read_text(encoding="utf-8")
        assert "/api/chat/stream" not in text and "/api/eval/reload" not in text, rel
    from core import library_health
    seen = {}

    def fake(kdir, kind, paths, now=None):
        seen["call"] = (kind, list(paths))
        return {"applied": 0, "bytes": 0, "errors": []}

    monkeypatch.setattr(library_health, "apply_action", fake)
    monkeypatch.setattr(library_health, "scan_library_health",
                        lambda *_a, **_k: {"findings": [{"kind": "archive_old_logs", "paths": ["a"]}]})
    library_health.auto_archive(Path("/nonexistent"), now=0)
    assert seen["call"] == ("archive_old_logs", ["a"])


def test_bedrock_gateway_still_checks_sigv4(app_client):
    r = app_client.post("/bedrock-gw/model/anthropic.claude/invoke", content=b"{}")
    assert r.status_code != 401 or HEADER not in r.text
    assert r.status_code in (400, 403, 404, 502, 503)


def test_routes_are_matched_by_their_template():
    """_concrete builds a path each write route's own template matches (the 401 test
    reaches every route, not a 404 of a path nobody serves)."""
    from main import app
    for method, template in _write_routes():
        path = _concrete(template)
        scope = {"type": "http", "path": path, "method": method, "root_path": "", "query_string": b"",
                 "headers": []}
        assert any(r.matches(scope)[0] != Match.NONE for r in app.routes
                   if getattr(r, "path", None) == template), (method, template)
