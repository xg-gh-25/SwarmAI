"""The prepare steps' way out of a replay's private network (core/feature_map/public_proxy.py).

Questions: is every address that is not public refused, however it is written; is a name that
resolves to one refused, after one lookup, and is the connection made to the address that was
checked; does a refusal answer 403 and connect nowhere; is a method other than CONNECT / GET /
HEAD refused; and after ``close()`` is a live connection cut and a new one refused at once?

Plain sockets on loopback: runs anywhere with unix sockets. The proxy inside a real replay is
in tests/test_feature_map_replay_ns.py.
"""
from __future__ import annotations

import http.server
import socket
import sys
import tempfile
import threading
from pathlib import Path

import pytest

from core.feature_map import public_proxy
from core.feature_map.public_proxy import PublicProxy, Relay, public_addresses, refusal

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="unix sockets")


@pytest.mark.parametrize("address", [
    "169.254.169.254", "169.254.170.2", "fd00:ec2::254", "fe80::1", "127.0.0.1", "127.8.8.8", "::1",
    "10.1.2.3", "172.17.0.1", "192.168.1.1", "100.100.100.200", "fc00::1", "0.0.0.0", "::",
    "224.0.0.1", "ff02::1", "240.0.0.1", "255.255.255.255", "168.63.129.16",
    "::ffff:169.254.169.254", "::ffff:127.0.0.1", "::ffff:10.0.0.1", "::169.254.169.254",
    "fec0::1", "4000::1", "64:ff9b::a9fe:a9fe", "64:ff9b::7f00:1", "2002:a9fe:a9fe::1", "2002:7f00:1::", "not-an-address"])
def test_an_address_that_is_not_public_is_refused(address):
    assert refusal(address), address


@pytest.mark.parametrize("address", ["1.1.1.1", "104.16.0.35", "2606:4700::6810:23",
                                     "::ffff:1.1.1.1", "64:ff9b::101:101"])
def test_a_public_address_is_not(address):
    assert refusal(address) == ""


def _answers(*addresses):
    calls = []

    def resolve(host, port, **_kw):
        calls.append(host)
        return [(socket.AF_INET6 if ":" in a else socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port))
                for a in addresses]
    return resolve, calls


@pytest.mark.parametrize("addresses", [["169.254.169.254"], ["127.0.0.1"], ["10.0.0.8"],
                                       ["1.1.1.1", "10.0.0.8"], ["1.1.1.1", "::1"]])
def test_a_name_that_resolves_to_a_private_address_is_refused(monkeypatch, addresses):
    resolve, calls = _answers(*addresses)
    monkeypatch.setattr(public_proxy, "_resolve", resolve)
    found, why = public_addresses("registry.example", 443)
    assert found == [] and "not a public address" in why and calls == ["registry.example"]


@pytest.mark.parametrize("host", ["2852039166", "0xA9FEA9FE", "169.254.43518", "localhost"])
def test_another_way_to_write_a_private_address_is_refused(host):
    """The system's own resolver reads these forms as addresses; what it answers is judged."""
    found, why = public_addresses(host, 80)
    assert found == [] and why


class _Upstream(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    seen: list = []

    def do_GET(self):
        type(self).seen.append(self.path)
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *_a):
        pass


@pytest.fixture
def upstream():
    _Upstream.seen = []
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Upstream)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


@pytest.fixture
def folder(tmp_path):
    """The socket's folder. Linux: a path longer than a unix socket's name may be, which the
    proxy gets round. Elsewhere it cannot (replay runs it on Linux only), and pytest's own
    folder is already too long on macOS: a short one."""
    if sys.platform.startswith("linux"):
        long = tmp_path / ("long-" * 20)
        long.mkdir()
        yield long
        return
    with tempfile.TemporaryDirectory(dir="/tmp") as short:
        yield Path(short)


@pytest.fixture
def proxy(folder):
    p = PublicProxy(folder / "proxy.sock")
    p.start()
    relay = Relay(p.path if not sys.platform.startswith("linux") else _short(folder))
    port = int(relay.start().rsplit(":", 1)[1])
    yield p, relay, port
    relay.close()
    p.close()


def _short(folder):
    import os
    return f"/proc/self/fd/{os.open(folder, os.O_RDONLY)}/proxy.sock"


def _ask(port: int, request: str) -> bytes:
    with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
        s.sendall(request.encode())
        data = b""
        try:
            while chunk := s.recv(4096):
                data += chunk
        except ConnectionResetError:
            pass
        return data


def _public(monkeypatch, *addresses):
    """The local upstream stands for a public host: every address passes the check, so what
    these tests see is what the proxy does with an address that passed."""
    resolve, calls = _answers(*addresses)
    monkeypatch.setattr(public_proxy, "_resolve", resolve)
    monkeypatch.setattr(public_proxy, "refusal", lambda _a: "")
    monkeypatch.setattr(PublicProxy, "_connect", public_proxy.KeyProxy._connect)
    return calls


def test_a_private_target_is_answered_403_and_never_connected(proxy, upstream):
    p, _relay, port = proxy
    for request in (f"GET http://127.0.0.1:{upstream}/x HTTP/1.1\r\nHost: x\r\n\r\n",
                    f"GET http://localhost:{upstream}/x HTTP/1.1\r\nHost: x\r\n\r\n",
                    f"CONNECT 127.0.0.1:{upstream} HTTP/1.1\r\n\r\n",
                    f"CONNECT [::ffff:127.0.0.1]:{upstream} HTTP/1.1\r\n\r\n",
                    "CONNECT 169.254.169.254:80 HTTP/1.1\r\n\r\n",
                    "GET http://169.254.169.254/latest/meta-data/ HTTP/1.1\r\nHost: x\r\n\r\n"):
        assert _ask(port, request).startswith(b"HTTP/1.1 403 "), request
    assert _Upstream.seen == []
    assert any("169.254.169.254" in r for r in p.refused)


def test_the_connection_goes_to_the_address_that_was_checked(proxy, upstream, monkeypatch):
    _p, _relay, port = proxy
    calls = _public(monkeypatch, "127.0.0.1")
    answer = _ask(port, f"GET http://registry.example:{upstream}/pkg HTTP/1.1\r\nHost: r\r\n\r\n")
    assert answer.startswith(b"HTTP/1.1 200 ") and answer.endswith(b"ok")
    tunnel = _ask(port, f"CONNECT registry.example:{upstream} HTTP/1.1\r\n\r\n"
                        "GET /in-tunnel HTTP/1.1\r\nHost: r\r\n\r\n")
    assert b"200 Connection Established" in tunnel and tunnel.endswith(b"ok")
    assert _Upstream.seen == ["/pkg", "/in-tunnel"]
    assert calls == ["registry.example"] * 2, "a request looked its name up more than once"


def test_this_machines_own_address_is_refused(proxy, upstream, monkeypatch):
    """A public address can be this machine's own, whose services listen on it."""
    _p, _relay, port = proxy
    connect = PublicProxy._connect
    _public(monkeypatch, "127.0.0.1")
    monkeypatch.setattr(PublicProxy, "_connect", connect)
    answer = _ask(port, f"GET http://me.example:{upstream}/ HTTP/1.1\r\nHost: r\r\n\r\n")
    assert answer.startswith(b"HTTP/1.1 502 ") and _Upstream.seen == []


def test_only_downloads_go_through(proxy, upstream, monkeypatch):
    _p, _relay, port = proxy
    _public(monkeypatch, "127.0.0.1")
    for method in ("POST", "PUT", "DELETE"):
        assert _ask(port, f"{method} http://r.example:{upstream}/ HTTP/1.1\r\nHost: r\r\n"
                          "Content-Length: 0\r\n\r\n") == b"", method
    assert _Upstream.seen == []


def test_close_cuts_a_live_connection_and_refuses_the_next(proxy, monkeypatch):
    p, relay, port = proxy
    _public(monkeypatch, "127.0.0.1")
    held = socket.create_server(("127.0.0.1", 0))
    s = socket.create_connection(("127.0.0.1", port), timeout=10)
    s.sendall(f"CONNECT r.example:{held.getsockname()[1]} HTTP/1.1\r\n\r\n".encode())
    assert b"200" in s.recv(4096)
    s.sendall(b"\x16live")
    far, _ = held.accept()
    far.settimeout(10)
    assert far.recv(64) == b"\x16live" and relay.reaches()
    p.close()
    assert not relay.reaches(), "the closed proxy still takes a connection"
    assert far.recv(64) == b"" and s.recv(64) == b"", "a live tunnel outlived the proxy"
    held.close()
