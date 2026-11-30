"""Caller credentials: the key registry, the identity middleware, the counts.

Questions these tests answer:

- does every credential class resolve to its own Caller, and nothing else (unknown,
  malformed, too long, revoked) resolve at all?
- does CallerIdentityMiddleware put the right Caller in ``request.state.caller`` for each
  class and ``none`` without one, and answer a write with no credential itself (401)?
- are requests counted per route template, method and kind, with no key material, and do
  the counts survive a failed write?
- does the report list the unsafe-method routes reached with no credential?
- what does identification cost per request (measured, bounded)?
"""
from __future__ import annotations

import asyncio
import json
import time

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from core import caller_identity
from core.caller_identity import HEADER, Caller, KeyRegistry
from core.caller_log import BAD_KEY, CallerLog, caller_log, read_counts
from middleware.caller_identity import CallerIdentityMiddleware, resolve_scope


# -- the registry ---------------------------------------------------------------------------

def test_each_class_resolves_to_its_own_caller():
    reg = KeyRegistry()
    person = reg.start_person()
    a1, a2 = reg.agent_key("s-1"), reg.agent_key("s-2")
    job = reg.issue_job("daily")
    assert len({person, a1, a2, job}) == 4
    assert reg.agent_key("s-1") == a1  # the same session gets the same key again
    assert reg.start_person() == person  # one person key per process
    assert reg.resolve(person) == Caller("person")
    assert reg.resolve(a1) == Caller("agent", "s-1")
    assert reg.resolve(a2.encode()) == Caller("agent", "s-2")
    assert reg.resolve(job) == Caller("job", "daily")


@pytest.mark.parametrize("presented", [None, "", "  ", "x" * 43, "x" * 5000, b"\xff\xfe"])
def test_unknown_or_malformed_keys_resolve_to_nothing(presented):
    reg = KeyRegistry()
    reg.start_person()
    assert reg.resolve(presented) is None


def test_another_registrys_key_is_unknown():
    """A key from another daemon (or a test double) is not ours."""
    assert KeyRegistry().resolve(KeyRegistry().start_person()) is None


def test_revoke_and_rebind():
    reg = KeyRegistry()
    job = reg.issue_job("j")
    reg.revoke(job)
    assert reg.resolve(job) is None
    warm = reg.agent_key("prewarm-1")
    reg.rebind_agent("prewarm-1", "real-1")
    assert reg.resolve(warm) == Caller("agent", "real-1")
    assert reg.agent_key("real-1") == warm
    assert reg.agent_key("prewarm-1") != warm  # the prewarm id no longer owns it
    reg.rebind_agent("never-issued", "x")  # nothing to move: no error


def test_revoke_agent_on_session_end():
    reg = KeyRegistry()
    key = reg.agent_key("s-end")
    reg.revoke_agent("s-end")
    assert reg.resolve(key) is None
    assert reg.agent_key("s-end") != key  # a respawn gets a new key
    reg.revoke_agent("never")  # nothing to revoke: no error


async def test_dead_unit_keeps_its_key_for_a_retry():
    """A retry after a crash reuses the options (and so the key) built for the first spawn:
    the unit's DEAD transition must not revoke it."""
    from unittest.mock import MagicMock
    from core.session_router import SessionRouter
    from core.session_unit import SessionState
    router = SessionRouter(prompt_builder=MagicMock())
    key = caller_identity.agent_key("sess-dead-1")
    router._on_unit_state_change("sess-dead-1", SessionState.STREAMING, SessionState.DEAD)
    assert caller_identity.resolve(key) == Caller("agent", "sess-dead-1")
    assert caller_identity.agent_key("sess-dead-1") == key  # the respawn's key


async def test_deleted_session_loses_its_key(monkeypatch):
    from core import session_manager as sm_mod

    async def fake_delete(session_id):  # noqa: ANN001
        return True

    monkeypatch.setattr(sm_mod.db.sessions, "delete", fake_delete)
    key = caller_identity.agent_key("sess-del-1")
    manager = sm_mod.SessionManager.__new__(sm_mod.SessionManager)
    manager._cache = {}
    assert await manager.delete_session("sess-del-1") is True
    assert caller_identity.resolve(key) is None


def test_rebind_onto_a_session_with_a_key_drops_the_old_one():
    reg = KeyRegistry()
    k_old = reg.agent_key("S")  # an earlier unit of S died; its key was kept
    k_warm = reg.agent_key("prewarm-P")
    reg.rebind_agent("prewarm-P", "S")
    assert reg.resolve(k_old) is None
    assert reg.resolve(k_warm) == Caller("agent", "S")
    reg.revoke_agent("S")
    assert reg.resolve(k_warm) is None


def test_a_key_in_use_is_not_the_one_evicted(monkeypatch):
    from core import caller_identity as ci
    monkeypatch.setattr(ci, "_MAX_SESSIONS", 2)
    reg = KeyRegistry()
    live = reg.agent_key("live")
    other = reg.agent_key("other")
    assert reg.resolve(live) == Caller("agent", "live")  # its CLI called the daemon
    reg.agent_key("new")
    assert reg.resolve(live) == Caller("agent", "live")
    assert reg.resolve(other) is None


async def test_unadopted_prewarm_unit_loses_its_key_when_it_dies():
    from unittest.mock import MagicMock
    from core.session_router import PREWARM_SESSION_PREFIX, SessionRouter
    from core.session_unit import SessionState
    router = SessionRouter(prompt_builder=MagicMock())
    warm = PREWARM_SESSION_PREFIX + "dies"
    key = caller_identity.agent_key(warm)
    router._on_unit_state_change(warm, SessionState.IDLE, SessionState.DEAD)
    assert caller_identity.resolve(key) is None


def test_session_keys_are_bounded_least_recent_first(monkeypatch):
    from core import caller_identity as ci
    monkeypatch.setattr(ci, "_MAX_SESSIONS", 3)
    reg = KeyRegistry()
    k1, k2, k3 = reg.agent_key("a"), reg.agent_key("b"), reg.agent_key("c")
    reg.agent_key("a")  # used again: now the most recent
    reg.agent_key("d")  # "b" is the least recent and loses its key
    assert reg.resolve(k2) is None
    assert reg.resolve(k1) == Caller("agent", "a") and reg.resolve(k3) == Caller("agent", "c")


def test_caller_label_and_str_hold_no_key():
    reg = KeyRegistry()
    key = reg.agent_key("s-9")
    caller = reg.resolve(key)
    assert caller.label == "agent:s-9" and str(caller) == "agent:s-9"
    assert key not in repr(caller)


def test_client_headers_come_from_the_environment():
    assert caller_identity.client_headers({}) == {}
    assert caller_identity.client_headers({"SWARM_CALLER_KEY": " "}) == {}
    assert caller_identity.client_headers({"SWARM_CALLER_KEY": "k1"}) == {HEADER: "k1"}


# -- the middleware -------------------------------------------------------------------------

class _HiveLogin:
    """Stands in for HiveAuthMiddleware: writes the verified login's class into state."""

    def __init__(self, app, kind):  # noqa: ANN001
        self.app, self.kind = app, kind

    async def __call__(self, scope, receive, send):  # noqa: ANN001
        if scope["type"] == "http" and self.kind:
            scope.setdefault("state", {})["hive_caller"] = self.kind
        await self.app(scope, receive, send)


def _app(hive_kind=None) -> FastAPI:  # noqa: ANN001
    app = FastAPI()

    @app.api_route("/w/{item}", methods=["GET", "POST", "DELETE"])
    async def w(item: str, request: Request):
        c = request.state.caller
        return {"kind": c.kind, "id": c.id}

    @app.post("/boom")
    async def boom():
        return JSONResponse(status_code=418, content={"route": "answered"})

    app.add_middleware(CallerIdentityMiddleware)
    if hive_kind:
        app.add_middleware(_HiveLogin, kind=hive_kind)
    return app


@pytest.fixture()
def fresh_log(monkeypatch):
    log = CallerLog()
    monkeypatch.setattr("middleware.caller_identity.caller_log", log)
    return log


def test_middleware_sets_caller_per_class_and_refuses_keyless_writes(fresh_log):
    person = caller_identity.start_person()
    agent = caller_identity.agent_key("sess-A")
    job = caller_identity.issue_job("job-7")
    try:
        client = TestClient(_app())
        cases = [
            ({HEADER: person}, {"kind": "person", "id": None}),
            ({HEADER: agent}, {"kind": "agent", "id": "sess-A"}),
            ({HEADER: job}, {"kind": "job", "id": "job-7"}),
            ({}, {"kind": "none", "id": None}),
            ({HEADER: "forged-" + person[7:]}, {"kind": "none", "id": None}),
            ({HEADER: "x" * 9000}, {"kind": "none", "id": None}),
        ]
        for headers, want in cases:
            for method in ("GET", "POST", "DELETE"):
                r = client.request(method, "/w/1", headers=headers)
                if want["kind"] == "none" and method != "GET":
                    # a write with no credential (or a key this daemon did not issue)
                    assert r.status_code == 401, (method, headers.keys(), r.text)
                    assert HEADER in r.json()["detail"]
                    continue
                assert r.status_code == 200, (method, headers.keys(), r.text)
                assert r.json() == want
        # a route's own answer is passed on untouched
        r = client.post("/boom", headers={HEADER: agent})
        assert r.status_code == 418 and r.json() == {"route": "answered"}
        # a 404 is the router's, counted under one bucket
        assert client.post("/missing", headers={HEADER: agent}).status_code == 404
    finally:
        caller_identity.revoke(job)
    snap = fresh_log.snapshot()
    assert snap["POST /w/{item}"]["person"] == 1
    assert snap["POST /w/{item}"]["agent"] == 1
    assert snap["GET /w/{item}"]["none"] == 3
    assert snap["GET /w/{item}"][BAD_KEY] == 2
    # refused before routing: counted under the unmatched bucket, with the bad keys
    assert snap["DELETE <unmatched>"] == {"none": 3, BAD_KEY: 2}
    assert snap["POST /boom"] == {"agent": 1}
    assert snap["POST <unmatched>"]["agent"] == 1
    dumped = json.dumps(snap)
    for key in (person, agent, job):
        assert key not in dumped


@pytest.mark.parametrize("hive_kind,want", [("hive", "hive"), ("person", "person")])
def test_hive_login_class_is_used_when_no_key(fresh_log, hive_kind, want):
    client = TestClient(_app(hive_kind=hive_kind))
    assert client.post("/w/1").json()["kind"] == want
    # a caller key this daemon issued still names the caller precisely
    agent = caller_identity.agent_key("sess-H")
    assert client.post("/w/1", headers={HEADER: agent}).json() == {"kind": "agent", "id": "sess-H"}


def test_hive_state_without_verification_is_none():
    """Only the values HiveAuth writes count; anything else in state is none."""
    scope = {"type": "http", "headers": [], "state": {"hive_caller": "admin"}}
    assert resolve_scope(scope)[0].kind == "none"


async def test_middleware_passes_receive_and_send_unwrapped():
    """Pure ASGI: the inner app gets the very send callable (nothing buffers SSE)."""
    seen = {}

    async def inner(scope, receive, send):  # noqa: ANN001
        if scope["type"] != "http":
            return
        seen["send"], seen["receive"] = send, receive
        seen["caller"] = scope["state"]["caller"]
        seen["kept"] = scope["state"]["x"]  # lifespan state in the same dict is kept

    async def receive():
        return {"type": "http.request"}

    async def send(message):  # noqa: ANN001
        pass

    mw = CallerIdentityMiddleware(inner)
    await mw({"type": "http", "method": "GET", "path": "/", "headers": [], "state": {"x": 1}},
             receive, send)
    assert seen["send"] is send and seen["receive"] is receive
    assert seen["caller"].kind == "none" and seen["kept"] == 1
    # lifespan passes straight through, untouched
    lifespan_scope = {"type": "lifespan"}
    await mw(lifespan_scope, receive, send)
    assert "state" not in lifespan_scope


def test_identification_cost_per_request_is_small():
    """Measured: resolving a presented key (HMAC + dict) and an absent one. The bound is
    generous (a loaded CI machine); the printed numbers are the measurement."""
    key = caller_identity.agent_key("sess-T")
    with_key = {"type": "http", "headers": [(b"host", b"x"), (b"x-swarm-caller-key", key.encode())]}
    without = {"type": "http", "headers": [(b"host", b"x")]}
    n = 20000
    timings = {}
    for name, scope in (("with_key", with_key), ("without_key", without)):
        t0 = time.perf_counter()
        for _ in range(n):
            resolve_scope(scope)
        timings[name] = (time.perf_counter() - t0) / n * 1e6
    print(f"caller identity cost per request (µs): {timings}")
    assert timings["with_key"] < 100 and timings["without_key"] < 100


# -- the counts file and the report ---------------------------------------------------------

def test_flush_merges_into_the_file(tmp_path):
    path = tmp_path / "state" / "caller_counts.json"
    log = CallerLog()
    log.count("POST", "/a", "none")
    log.count("POST", "/a", "none", bad_key=True)
    assert asyncio.run(log.flush(path)) is True
    log.count("POST", "/a", "person")
    assert asyncio.run(log.flush(path)) is True
    assert asyncio.run(log.flush(path)) is False  # nothing pending
    data = read_counts(path)
    assert data["routes"]["POST /a"] == {"none": 2, BAD_KEY: 1, "person": 1}
    assert data["version"] == 1 and data["since"] and data["updated"]


def test_concurrent_writes_never_lose_counts(tmp_path, monkeypatch):
    """A flush still running on its pool thread at shutdown and the final flush merge the
    same file one after the other (each read is slowed so unlocked merges would overlap)."""
    import threading
    import time as _time
    from core import caller_log as cl
    path = tmp_path / "c.json"
    real_read = cl.read_counts

    def slow_read(p=None):  # noqa: ANN001
        data = real_read(p)
        _time.sleep(0.2)
        return data

    monkeypatch.setattr(cl, "read_counts", slow_read)
    threads = [threading.Thread(target=CallerLog.write, args=({"POST /a": {"none": 1}}, None, path))
               for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert real_read(path)["routes"]["POST /a"]["none"] == 3


def test_made_up_methods_share_one_bucket():
    log = CallerLog()
    for i in range(50):
        log.count(f"FOO{i}", "<unmatched>", "none")
    log.count("POST", "/a", "none")
    assert log.snapshot() == {"OTHER <unmatched>": {"none": 50}, "POST /a": {"none": 1}}


def test_flush_failure_keeps_counts(tmp_path, monkeypatch):
    log = CallerLog()
    log.count("PUT", "/b", "agent")

    def broken(*a, **k):  # noqa: ANN002, ANN003
        raise OSError("disk full")

    monkeypatch.setattr(CallerLog, "write", staticmethod(broken))
    assert asyncio.run(log.flush(tmp_path / "c.json")) is False
    assert log.snapshot() == {"PUT /b": {"agent": 1}}


def test_report_lists_unsafe_routes_reached_without_credential(tmp_path, capsys):
    from scripts import caller_report
    path = tmp_path / "caller_counts.json"
    CallerLog.write({"POST /api/x": {"none": 3, BAD_KEY: 1, "person": 2},
                     "GET /api/y": {"none": 5},
                     "DELETE /api/z/{id}": {"agent": 1}}, None, path)
    assert caller_report.main(["--file", str(path)]) == 0
    out = capsys.readouterr().out
    assert "POST /api/x: 3, 1 with an unknown key" in out
    assert "GET /api/y:" not in out  # reads are not in the unsafe list
    assert "DELETE /api/z/{id}:" not in out
    assert caller_report.main(["--file", str(path), "--json"]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["totals"] == {"none": 8, "person": 2, "agent": 1}
    assert summary["unsafe_none"] == [{"method": "POST", "route": "/api/x", "none": 3, BAD_KEY: 1}]


# -- the real app's wiring ------------------------------------------------------------------

def test_main_app_wires_identity_inside_hive_auth_and_allows_the_header():
    import main
    from fastapi.middleware.cors import CORSMiddleware
    from middleware.hive_auth import HiveAuthMiddleware
    order = [m.cls for m in main.app.user_middleware]  # outermost first
    assert order.index(HiveAuthMiddleware) < order.index(CallerIdentityMiddleware)
    assert order[-1] is CallerIdentityMiddleware  # innermost: sees every verified request
    cors = next(m for m in main.app.user_middleware if m.cls is CORSMiddleware)
    assert HEADER in cors.kwargs["allow_headers"]
    assert any(getattr(r, "path", "") == "/api/caller/claim" and "POST" in r.methods
               for r in main.app.routes)
