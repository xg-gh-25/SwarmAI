"""OriginGuardMiddleware: a state-changing request a web page on another site sends is refused.

Question each test answers: can a page on a foreign site (or an agent-written page in a
sandboxed frame, which sends ``Origin: null``) make the daemon or a Hive change anything,
on any route the app has, while the App, the Hive UI, the CLIs and jobs keep working?

The route-table tests run against the real app's middleware stack (``main.app.user_middleware``)
and the real route table (``main.app.routes``), with every handler replaced by a stub that
answers ``REACHED``. A new route is covered automatically, and a broken guard reaches a stub,
never a real handler (no test here can run a command or write data).
"""

from __future__ import annotations

import os
import re

import pytest
from starlette.applications import Starlette
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

import main
from config import settings
from core import caller_identity
from core.app_origins import app_origins, dev_mode
from middleware.origin_guard import OriginGuardMiddleware

PORT = 18321
BASE = f"http://127.0.0.1:{PORT}"
REACHED = "REACHED"
SAFE = {"GET", "HEAD", "OPTIONS"}
FOREIGN = ("https://evil.example", "null")


async def _reached(request):  # noqa: ANN001
    return PlainTextResponse(REACHED)


def _unsafe_routes() -> "list[tuple[str, str]]":
    out = []
    for route in main.app.routes:
        for method in sorted(getattr(route, "methods", None) or ()):
            if method not in SAFE:
                out.append((method, route.path))
    return out


UNSAFE_ROUTES = _unsafe_routes()


def _stub_app() -> Starlette:
    """The real middleware stack over the real route table, every handler a stub."""
    routes = [Route(r.path, _reached, methods=sorted(r.methods))
              for r in main.app.routes if getattr(r, "methods", None)]
    return Starlette(routes=routes, middleware=list(main.app.user_middleware))


_STUB = _stub_app()


def _client() -> TestClient:
    return TestClient(_STUB, base_url=BASE)


def _person() -> "dict[str, str]":
    """The App's caller credential: a write with none is refused (401) by
    CallerIdentityMiddleware, inside this guard."""
    return {caller_identity.HEADER: caller_identity.start_person()}


def _url(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "x", path)


def _refused_by_guard(r) -> bool:  # noqa: ANN001
    return r.status_code == 403 and "FOREIGN_ORIGIN" in r.text


MODES = ("local", "hive")


def _set_mode(monkeypatch, mode: str) -> None:  # noqa: ANN001
    if mode == "hive":
        monkeypatch.setenv("SWARMAI_MODE", "hive")
    else:
        monkeypatch.delenv("SWARMAI_MODE", raising=False)


@pytest.fixture(params=MODES)
def mode(request, monkeypatch):
    _set_mode(monkeypatch, request.param)
    return request.param


def test_route_table_is_not_empty():
    """The parametrized tests below would be vacuous over an empty table."""
    assert len(UNSAFE_ROUTES) > 100
    assert {m for m, _ in UNSAFE_ROUTES} >= {"POST", "PUT", "PATCH", "DELETE"}
    assert ("POST", "/api/tasks") in UNSAFE_ROUTES
    assert ("POST", "/api/chat/stream") in UNSAFE_ROUTES


@pytest.mark.parametrize("method,path", UNSAFE_ROUTES,
                         ids=[f"{m} {p}" for m, p in UNSAFE_ROUTES])
def test_foreign_origin_refused_on_every_unsafe_route(monkeypatch, method, path):
    c = _client()
    for mode in MODES:
        _set_mode(monkeypatch, mode)
        for origin in FOREIGN:
            # a body with no Content-Type: the shape that slipped past CORS
            r = c.request(method, _url(path), headers={"Origin": origin},
                          content=b'{"type":"script"}')
            assert r.text != REACHED, f"{mode}: {method} {path} reached its handler from {origin}"
            assert _refused_by_guard(r), f"{mode}: {method} {path} from {origin}: {r.status_code}"


@pytest.mark.parametrize("method,path", UNSAFE_ROUTES,
                         ids=[f"{m} {p}" for m, p in UNSAFE_ROUTES])
def test_no_origin_and_app_origins_pass_every_unsafe_route(monkeypatch, method, path):
    c = _client()
    for mode in MODES:
        _set_mode(monkeypatch, mode)
        for headers in [{}] + [{"Origin": o} for o in main.cors_origins]:
            r = c.request(method, _url(path), headers={**headers, **_person()})
            assert not _refused_by_guard(r), f"{mode}: {method} {path} {headers} refused"
            if mode == "local":   # off a Hive nothing else stands between it and the stub
                assert r.text == REACHED, f"{method} {path} {headers}: {r.status_code}"


def test_safe_methods_pass_and_preflight_gets_cors_headers(mode):
    c = _client()
    for method in ("GET", "HEAD"):
        r = c.request(method, "/api/tasks", headers={"Origin": "https://evil.example"})
        assert not _refused_by_guard(r)
        if mode == "local":
            assert r.status_code == 200
    for origin in main.cors_origins:
        r = c.options("/api/chat/stream", headers={
            "Origin": origin, "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type"})
        assert r.status_code == 200, (origin, r.status_code, r.text)
        assert r.headers.get("access-control-allow-origin") == origin
    r = c.options("/api/chat/stream", headers={
        "Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in r.headers


def test_daemon_and_content_origins_refused_locally(monkeypatch):
    """The daemon's own origin and the content-origin listener (port + 1) serve agent
    pages: they are not the App."""
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    c = _client()
    for origin in (f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}",
                   f"http://127.0.0.1:{PORT + 1}", f"http://localhost:{PORT + 1}"):
        r = c.post("/api/tasks", headers={"Origin": origin}, json={"message": "x"})
        assert _refused_by_guard(r), (origin, r.status_code)


def test_hive_own_host_origin_passes_only_in_hive_mode(monkeypatch):
    """A Hive's web UI is served on the Hive's own name (CloudFront forwards the browser's
    Host); HIVE_DOMAIN is not set there. Off a Hive the same rule would let the daemon's
    own origin (agent pages) through."""
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    c = _client()
    host = "d1234abcd.cloudfront.net"
    r = c.post("/api/tasks", headers={"Host": host, "Origin": f"https://{host}"}, json={})
    assert not _refused_by_guard(r), r.status_code
    for origin in ("https://evil.example", f"https://{host}.evil.example", "null",
                   f"https://evil.{host}"):
        r = c.post("/api/tasks", headers={"Host": host, "Origin": origin}, json={})
        assert _refused_by_guard(r), (origin, r.status_code)
    monkeypatch.delenv("SWARMAI_MODE")
    r = c.post("/api/tasks", headers={"Origin": BASE}, json={})
    assert _refused_by_guard(r), r.status_code


def test_hive_domain_is_an_app_origin():
    assert "https://hive.example.com" in app_origins([], dev=False, hive_domain="hive.example.com")
    assert not any("hive" in o for o in app_origins([], dev=False, hive_domain=""))


def test_cors_and_guard_share_one_allowlist():
    by_cls = {m.cls: m for m in main.app.user_middleware}
    cors, guard = by_cls[CORSMiddleware], by_cls[OriginGuardMiddleware]
    assert list(cors.kwargs["allow_origins"]) == list(guard.kwargs["allowed"]) == list(main.cors_origins)
    assert list(main.cors_origins) == list(app_origins(
        settings.cors_origins, dev=dev_mode(settings.debug),
        hive_domain=os.environ.get("HIVE_DOMAIN", "")))
    # outermost first: the guard answers before CORS, Hive auth and every route
    order = [m.cls for m in main.app.user_middleware]
    assert order.index(OriginGuardMiddleware) < order.index(CORSMiddleware)


def _unit_client(allowed) -> TestClient:  # noqa: ANN001
    app = Starlette(routes=[Route("/w", _reached, methods=["POST", "GET"])],
                    middleware=[])
    app.add_middleware(OriginGuardMiddleware, allowed=allowed)
    return TestClient(app, base_url=BASE)


def test_null_origin_refused_even_when_configured(monkeypatch):
    """``null`` comes from sandboxed frames and file:// pages; a CORS_ORIGINS that lists it
    must not open the daemon to them."""
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    c = _unit_client(["null", "tauri://localhost"])
    for value in ("null", "NULL", " null "):
        assert _refused_by_guard(c.post("/w", headers={"Origin": value}))
    assert c.post("/w", headers={"Origin": "tauri://localhost"}).text == REACHED


def test_wildcard_and_duplicate_origins_do_not_open_the_guard(monkeypatch):
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    c = _unit_client(["*", "tauri://localhost"])
    assert _refused_by_guard(c.post("/w", headers={"Origin": "https://evil.example"}))
    r = c.post("/w", headers=[("Origin", "tauri://localhost"), ("Origin", "https://evil.example")])
    assert _refused_by_guard(r)
    assert c.post("/w", headers={"Origin": "TAURI://LOCALHOST/"}).text == REACHED


def test_eval_report_is_sandboxed(tmp_path, monkeypatch):
    """An eval report opens as a page in the backend's own origin; on a Hive that origin is
    trusted, so the page must be an opaque origin (it would send Origin: null)."""
    from core.initialization_manager import initialization_manager
    reports = tmp_path / "Eval" / "EvalHistory"
    reports.mkdir(parents=True)
    (reports / "r.html").write_text("<html><script>fetch('/api/x',{method:'POST'})</script></html>")
    monkeypatch.setattr(initialization_manager, "get_cached_workspace_path", lambda: str(tmp_path))
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    r = TestClient(main.app, base_url=BASE).get("/api/eval/reports/r.html")
    assert r.status_code == 200, r.text
    csp = r.headers.get("content-security-policy", "")
    assert csp.startswith("sandbox") and "allow-same-origin" not in csp, csp
