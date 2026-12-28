"""The replay browser carries the sandbox's caller key only to the sandbox's own services.

A SwarmAI backend in a replay refuses a write without a caller key. The browser and the
Playwright request fixture never hold the key: they reach loopback through the sandbox's
own proxy (``core.feature_map.key_proxy``), which adds it to a request only when the
request's URL passes the predicate the curl setup lines use (``sandbox.sandbox_url``: http(s),
a loopback host named explicitly, a port of this sandbox). Every hop of a redirect is a
new request through the proxy, judged again, so a sandbox service that redirects to
another loopback port cannot hand the key on.

The proxy tests run anywhere (stdlib sockets). The replay test runs the real pinned
runtime, like tests/test_feature_map_replay.py.
"""
from __future__ import annotations

import http.server
import json
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from core.feature_map.sandbox import CALLER_KEY_HEADER, Sandbox, curl_key_refusal
from tests.feature_map_fixtures import app_data, pinned_runtime, runtime_env  # noqa: F401

KEY = "sandbox-key-for-the-proxy-test-0123456789"


class _Recorder(http.server.BaseHTTPRequestHandler):
    """Records ``(port, method, path, caller key or None)``; ``/redirect?to=<port>``
    answers 302 to that port; ``/stream`` sends one chunk, then another 0.5 s later."""
    seen: list = []
    protocol_version = "HTTP/1.1"

    def _answer(self):
        type(self).seen.append((self.server.server_address[1], self.command, self.path,
                                self.headers.get(CALLER_KEY_HEADER)))
        if self.path.startswith("/redirect"):
            to = self.path.split("to=", 1)[1]
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{to}/landed")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path == "/stream":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(b"data: one\n\n")
            self.wfile.flush()
            time.sleep(0.5)
            self.wfile.write(b"data: two\n\n")
            self.wfile.flush()
            self.close_connection = True
            return
        body = b"ok"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_PUT = do_POST = do_DELETE = _answer

    def log_message(self, *_a):
        pass


def _server():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Recorder)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _sandbox(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    return Sandbox(root)


def _via(proxy_url: str, method: str, url: str, *, extra: str = "") -> bytes:
    """Send one absolute-form request to the proxy; the whole answer (b"" when the
    proxy closed the connection without one)."""
    host, port = proxy_url.rsplit("/", 1)[-1].rsplit(":", 1)
    with socket.create_connection((host, int(port)), timeout=10) as s:
        s.sendall(f"{method} {url} HTTP/1.1\r\nHost: x\r\nProxy-Connection: keep-alive\r\n"
                  f"{extra}Content-Length: 0\r\n\r\n".encode())
        out = b""
        while True:
            try:
                chunk = s.recv(65536)
            except ConnectionResetError:
                break
            if not chunk:
                break
            out += chunk
    return out


def test_the_proxy_keys_only_the_sandbox_ports(tmp_path):
    ours, theirs = _server(), _server()
    _Recorder.seen = []
    try:
        with _sandbox(tmp_path) as sb:
            key = sb.person_key
            sb.ports["api"] = ours.server_address[1]
            proxy = sb.browser_proxy()
            o, t = ours.server_address[1], theirs.server_address[1]
            for method in ("GET", "POST", "DELETE"):
                assert _via(proxy, method, f"http://127.0.0.1:{o}/api/x").startswith(b"HTTP/1.")
                assert _via(proxy, method, f"http://127.0.0.1:{t}/api/x").startswith(b"HTTP/1.")
            # localhost names the sandbox port too
            assert _via(proxy, "GET", f"http://localhost:{o}/named").startswith(b"HTTP/1.")
            # a request with a key of its own is left as it is (as a curl line that sends one)
            for port in (o, t):
                assert _via(proxy, "GET", f"http://127.0.0.1:{port}/sent",
                            extra=f"{CALLER_KEY_HEADER}: page-chosen\r\n").startswith(b"HTTP/1.")
        seen = _Recorder.seen
        assert [k for p, _m, path, k in seen if p == o and path != "/sent"] == [key] * 4, seen
        assert [k for p, _m, path, k in seen if p == t and path != "/sent"] == [None] * 3, seen
        assert [k for _p, _m, path, k in seen if path == "/sent"] == ["page-chosen"] * 2, seen
        assert all(key != k for p, *_r, k in seen if p == t), seen
    finally:
        ours.shutdown()
        theirs.shutdown()


def test_the_proxy_refuses_other_hosts_and_itself(tmp_path, monkeypatch):
    ours = _server()
    _Recorder.seen = []
    try:
        with _sandbox(tmp_path) as sb:
            sb.ports["api"] = ours.server_address[1]
            proxy = sb.browser_proxy()
            own = int(proxy.rsplit(":", 1)[1])
            for url in ("http://example.com/", "http://1.1.1.1/", "http://169.254.169.254/latest/",
                        f"http://127.0.0.2:{ours.server_address[1]}/", f"http://127.0.0.1:{own}/loop",
                        f"https://127.0.0.1:{ours.server_address[1]}/", "not-a-url"):
                assert _via(proxy, "GET", url) == b"", url
            assert _via(proxy, "CONNECT", "example.com:443") == b""
            assert _via(proxy, "CONNECT", f"127.0.0.1:{own}") == b""
            # a localhost that resolves elsewhere is not loopback
            import core.feature_map.key_proxy as kp
            monkeypatch.setattr(kp, "_resolve",
                                lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", 80))])
            assert _via(proxy, "GET", f"http://localhost:{ours.server_address[1]}/") == b""
        assert _Recorder.seen == []
    finally:
        ours.shutdown()


def test_the_proxy_streams_as_the_service_sends(tmp_path):
    ours = _server()
    try:
        with _sandbox(tmp_path) as sb:
            sb.ports["api"] = ours.server_address[1]
            host, port = sb.browser_proxy().rsplit("/", 1)[-1].rsplit(":", 1)
            with socket.create_connection((host, int(port)), timeout=10) as s:
                s.sendall(f"GET http://127.0.0.1:{ours.server_address[1]}/stream HTTP/1.1\r\n"
                          "Host: x\r\n\r\n".encode())
                started, got = time.monotonic(), b""
                while b"data: one" not in got:
                    got += s.recv(65536)
                first = time.monotonic() - started
                assert b"data: two" not in got      # the first event arrived on its own
                while b"data: two" not in got:
                    chunk = s.recv(65536)
                    assert chunk
                    got += chunk
            assert first < 0.4, first
    finally:
        ours.shutdown()


@pytest.mark.parametrize("url", [
    "http://127.0.0.1:41001/api/x", "http://localhost:41001/a", "http://[::1]:41001/a",
    "https://127.0.0.1:41001/a", "http://127.0.0.1:41002/a", "http://127.0.0.1/a",
    "http://example.com:41001/a", "http://127.0.0.2:41001/a", "ftp://127.0.0.1:41001/a",
])
def test_curl_and_browser_decide_through_one_predicate(tmp_path, url, monkeypatch):
    """The browser's proxy is handed the curl path's predicate over the sandbox's ports, so
    the two agree on every URL."""
    from core.feature_map import key_proxy, sandbox
    with _sandbox(tmp_path) as sb:
        sb.ports["api"] = 41001
        made = {}
        real = key_proxy.KeyProxy

        def spy(goes_to, header, port_map=None):
            made["goes_to"] = goes_to
            return real(goes_to, header, port_map=port_map)
        monkeypatch.setattr(sandbox, "KeyProxy", spy)
        sb.browser_proxy()
        curl_gets_it = curl_key_refusal(["curl", "-sf", url], {41001}) == ""
        assert made["goes_to"](url) is curl_gets_it is sandbox.sandbox_url(url, {41001})


# ---- the real replay: browser and request fixture ------------------------------------

REPLAY_SVC = """\
import http.server, json, sys, time
port, log = int(sys.argv[1]), sys.argv[2]


class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _answer(self):
        with open(log, "a") as f:
            if "Python-urllib" not in (self.headers.get("User-Agent") or ""):   # not the readiness probe
                f.write(json.dumps([self.command, self.path, self.headers.get("X-Swarm-Caller-Key")]) + "\\n")
        if self.path.startswith("/redirect"):
            to = self.path.split("to=", 1)[1]
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{to}/landed")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path == "/stream":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(b"data: one\\n\\n")
            self.wfile.flush()
            time.sleep(30)          # an open stream: the page must not wait for its end
            return
        body = b"<!doctype html><h1 data-testid='title'>Hello</h1>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = do_DELETE = _answer

    def log_message(self, *a):
        pass


http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
"""

REPLAY_TARGET = """\
id: web
kind: web
root: site/
services:
  - id: ui
    argv: [python3, "{checkout}/svc.py", "{port.ui}", "{sandbox}/sandbox-seen.jsonl"]
    ready: "http://127.0.0.1:{port.ui}/"
base_url: "http://127.0.0.1:{port.ui}/"
env: {OUTSIDE_PORT: "%d"}
"""

REPLAY_FEATURES = """\
schema: 1
features:
  - {id: key-k1, title: Key goes only to the sandbox, target: web, spec: specs/key.spec.ts}
"""

REPLAY_SPEC = """\
import { test, expect } from '@playwright/test';
test('key', async ({ page, request }) => {
  const out = process.env.OUTSIDE_PORT;
  await page.goto('/');
  await expect(page.getByTestId('title')).toHaveText('Hello');
  // the page itself: a write to the sandbox, a fetch to another loopback port, a fetch
  // the sandbox redirects there
  await page.evaluate(async (o) => {
    await fetch('/write', { method: 'POST', body: 'x' });
    await fetch(`http://127.0.0.1:${o}/direct-fetch`, { mode: 'no-cors' }).catch(() => {});
    await fetch(`/redirect-fetch?to=${o}`, { mode: 'no-cors' }).catch(() => {});
  }, out);
  // an open event stream: its first event arrives while the stream is still open
  const first = await page.evaluate(() => new Promise((res) => {
    const es = new EventSource('/stream');
    es.onmessage = (e) => { es.close(); res(e.data); };
    setTimeout(() => res('nothing in 10 s'), 10000);
  }));
  expect(first).toBe('one');
  // a navigation the sandbox redirects to another port
  await page.goto(`/redirect-nav?to=${out}`);
  // the request fixture: the sandbox, another port, a redirect there
  expect((await request.delete('/reset')).ok()).toBe(true);
  await request.get(`http://127.0.0.1:${out}/direct-request`);
  await request.get(`/redirect-request?to=${out}`);
  // the runner holds no key a spec could send itself
  expect(process.env.FEATURE_MAP_PERSON_KEY).toBeUndefined();
  expect(process.env.SWARM_CALLER_KEY).toBeUndefined();
});
"""


@pytest.mark.skipif(sys.platform == "win32", reason="the test page server is POSIX")
def test_replay_sends_the_key_only_to_the_sandbox(tmp_path, app_data, runtime_env):  # noqa: F811
    from core.feature_map import files
    from core.feature_map.replay import Selection, replay
    from tests.feature_map_fixtures import make_repo

    outside = _server()
    _Recorder.seen = []
    try:
        root = make_repo(tmp_path / "r", specs={"key.spec.ts": REPLAY_SPEC},
                         features=REPLAY_FEATURES,
                         target=REPLAY_TARGET % outside.server_address[1],
                         extra={"svc.py": REPLAY_SVC})
        fmap = files.load_folder(root / ".swarmai/features")
        results, sbdir = replay(fmap, root, Selection(list(fmap.features)))
        try:
            key = (Path(sbdir) / "caller-key.header").read_text().split(": ", 1)[1].strip()
            inside = [json.loads(line) for line in
                      (Path(sbdir) / "sandbox-seen.jsonl").read_text().splitlines()]
        finally:
            shutil.rmtree(sbdir, ignore_errors=True)
    finally:
        outside.shutdown()
    # the other loopback port: reached, directly and through each redirect, never keyed
    reached = {p for _port, _m, p, _k in _Recorder.seen}
    assert {"/direct-fetch", "/direct-request", "/landed"} <= reached, _Recorder.seen
    assert len([p for *_x, p, _k in _Recorder.seen if p == "/landed"]) >= 2, _Recorder.seen
    assert all(k is None for *_x, k in _Recorder.seen), _Recorder.seen
    # the sandbox's own service: the key on the page, the write, the stream, the fixture
    keyed = {(m, p.split("?")[0]) for m, p, k in inside if k == key}
    for want in (("GET", "/"), ("POST", "/write"), ("GET", "/stream"), ("DELETE", "/reset"),
                 ("GET", "/redirect-nav"), ("GET", "/redirect-request")):
        assert want in keyed, (want, [r.get("error") for r in results], inside)
    assert all(k == key for _m, _p, k in inside), inside
    assert results and all(r["result"] == "pass" for r in results), results



# ---- the proxy's other doors (no browser needed) --------------------------------------

def _connect_via(proxy_url: str, authority: str, first: bytes) -> bytes:
    """``CONNECT authority`` through the proxy, then *first* inside the tunnel; every
    byte the proxy sends back (b"" when it closed without answering the CONNECT)."""
    host, port = proxy_url.rsplit("/", 1)[-1].rsplit(":", 1)
    with socket.create_connection((host, int(port)), timeout=10) as s:
        s.sendall(f"CONNECT {authority} HTTP/1.1\r\nHost: {authority}\r\n\r\n".encode())
        s.sendall(first)
        out = b""
        while True:
            try:
                chunk = s.recv(65536)
            except (ConnectionResetError, socket.timeout):
                break
            if not chunk:
                break
            out += chunk
    return out


def test_a_plain_http_tunnel_is_judged_like_a_request(tmp_path):
    """Playwright's request fixture tunnels every proxied request (CONNECT, then plain
    HTTP): the tunnel's first request gets the key for a sandbox port, none for another."""
    ours, theirs = _server(), _server()
    _Recorder.seen = []
    try:
        with _sandbox(tmp_path) as sb:
            key = sb.person_key
            sb.ports["api"] = ours.server_address[1]
            proxy = sb.browser_proxy()
            for port in (ours.server_address[1], theirs.server_address[1]):
                got = _connect_via(proxy, f"127.0.0.1:{port}",
                                   b"DELETE /tunnelled HTTP/1.1\r\nHost: x\r\nContent-Length: 0\r\n\r\n")
                assert got.startswith(b"HTTP/1.1 200 Connection Established\r\n\r\nHTTP/1."), got
                assert b"Connection: close" in got          # the next request opens a new tunnel
        assert (ours.server_address[1], "DELETE", "/tunnelled", key) in _Recorder.seen
        assert (theirs.server_address[1], "DELETE", "/tunnelled", None) in _Recorder.seen
    finally:
        ours.shutdown()
        theirs.shutdown()


def test_a_tls_tunnel_goes_through_as_it_is_without_the_key(tmp_path):
    received: list[bytes] = []
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def accept():
        conn, _ = srv.accept()
        with conn:
            conn.settimeout(5)
            received.append(conn.recv(65536))
    t = threading.Thread(target=accept, daemon=True)
    t.start()
    try:
        with _sandbox(tmp_path) as sb:
            sb.ports["api"] = srv.getsockname()[1]
            hello = b"\x16\x03\x01\x00\x05hello"
            _connect_via(sb.browser_proxy(), f"127.0.0.1:{srv.getsockname()[1]}", hello)
            t.join(10)
        assert received == [hello]                       # byte for byte, nothing added
    finally:
        srv.close()


def test_the_answer_closes_the_connection(tmp_path):
    """The client is told the connection closes, so it never sends a second request
    (perhaps for another origin) on a connection the proxy already judged."""
    ours = _server()
    try:
        with _sandbox(tmp_path) as sb:
            sb.ports["api"] = ours.server_address[1]
            got = _via(sb.browser_proxy(), "GET", f"http://127.0.0.1:{ours.server_address[1]}/x")
        head = got.split(b"\r\n\r\n", 1)[0].lower()
        assert b"connection: close" in head and b"proxy-connection: close" in head, got
        assert b"keep-alive" not in head, got
    finally:
        ours.shutdown()


def test_localhost_falls_back_to_the_next_loopback_address(tmp_path, monkeypatch):
    """A localhost that resolves to ::1 first (macOS) still reaches a service bound to
    127.0.0.1 only, and with the key."""
    import core.feature_map.key_proxy as kp
    ours = _server()                                # 127.0.0.1 only
    _Recorder.seen = []
    try:
        with _sandbox(tmp_path) as sb:
            sb.ports["api"] = port = ours.server_address[1]
            monkeypatch.setattr(kp, "_resolve", lambda *a, **k: [
                (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::1", port, 0, 0)),
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))])
            assert _via(sb.browser_proxy(), "GET", f"http://localhost:{port}/named").startswith(b"HTTP/1.")
            key = sb.person_key
        assert (port, "GET", "/named", key) in _Recorder.seen
    finally:
        ours.shutdown()


def test_a_large_upload_is_relayed_while_the_answer_waits(tmp_path):
    """The request body keeps flowing while the proxy waits for the answer's head."""
    class Sink(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_POST(self):
            n = len(self.rfile.read(int(self.headers["Content-Length"])))
            body = str(n).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Sink)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with _sandbox(tmp_path) as sb:
            sb.ports["api"] = srv.server_address[1]
            host, port = sb.browser_proxy().rsplit("/", 1)[-1].rsplit(":", 1)
            body = b"x" * (2 * 1024 * 1024)
            with socket.create_connection((host, int(port)), timeout=20) as s:
                s.sendall(f"POST http://127.0.0.1:{srv.server_address[1]}/up HTTP/1.1\r\nHost: x\r\n"
                          f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
                got = b""
                while not got.endswith(str(len(body)).encode()):
                    chunk = s.recv(65536)
                    assert chunk, got
                    got += chunk
    finally:
        srv.shutdown()


def test_the_playwright_runner_gets_no_key_in_its_environment(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from core.feature_map import replay
    from core.feature_map.files import Target
    seen = {}

    class Proc:
        args, returncode = [], 0

        def communicate(self, timeout=None):
            return "", ""
    with _sandbox(tmp_path) as sb:
        monkeypatch.setattr(sb, "popen", lambda argv, **kw: seen.update(kw["env"]) or Proc())
        rt = SimpleNamespace(env=lambda: {}, node=Path("/usr/bin/node"), playwright_cli=Path("cli.js"))
        replay._pw(rt, sb, Target(id="web", kind="web"), ["--version"], sb.dir)
        assert sb.env(Target(id="web", kind="web"))["FEATURE_MAP_PERSON_KEY"] == sb.person_key
    assert seen and "FEATURE_MAP_PERSON_KEY" not in seen and "SWARM_CALLER_KEY" not in seen
