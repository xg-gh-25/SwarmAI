"""``python-backend api`` (core/daemon_api.py): a skill's call to the local daemon.

Questions answered:
1. Does a call carry the caller key from the environment as the header, and the JSON body?
2. Is a path naming a scheme/host, or one outside /api/, refused before any call?
3. Does the key stay out of argv and of the command's output?
4. Exit codes: 2xx -> 0 (body on stdout), other status -> 1 (one line on stderr),
   no daemon -> 2; and the port resolution order.
"""
from __future__ import annotations

import http.server
import json
import socket
import threading

import pytest

from core import daemon_api

KEY = "k" * 43   # a test key: the CLI only forwards it


class _Stub(http.server.BaseHTTPRequestHandler):
    seen: list = []
    reply: "tuple[int, dict]" = (200, {"ok": True})

    def _answer(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        type(self).seen.append({
            "method": self.command, "path": self.path, "body": body,
            "key": self.headers.get("X-Swarm-Caller-Key"),
            "type": self.headers.get("Content-Type"),
        })
        code, reply = type(self).reply
        data = json.dumps(reply).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _answer  # noqa: N815

    def log_message(self, *a):
        pass


@pytest.fixture
def stub(monkeypatch, tmp_path):
    srv = http.server.HTTPServer(("127.0.0.1", 0), _Stub)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    _Stub.seen = []
    _Stub.reply = (200, {"ok": True})
    monkeypatch.setenv("SWARM_BACKEND_PORT", str(srv.server_address[1]))
    monkeypatch.setenv("SWARM_CALLER_KEY", KEY)
    monkeypatch.setenv("SWARM_DATA_DIR", str(tmp_path / "data"))
    yield _Stub
    srv.shutdown()
    srv.server_close()


def test_api_cli_sends_key_from_env(stub, capsys):
    argv = ["POST", "/api/projects", "--json", '{"name": "Demo"}', "--query", "dry=1"]
    assert daemon_api.main(argv) == 0
    [seen] = stub.seen
    assert seen["method"] == "POST" and seen["path"] == "/api/projects?dry=1"
    assert seen["key"] == KEY
    assert json.loads(seen["body"]) == {"name": "Demo"}
    assert seen["type"] == "application/json"
    out = capsys.readouterr()
    assert json.loads(out.out) == {"ok": True}
    # the key is never on the command line nor in the output
    assert KEY not in " ".join(argv)
    assert KEY not in out.out and KEY not in out.err


def test_a_get_sends_no_body_and_no_content_type(stub, capsys):
    assert daemon_api.main(["get", "/api/jobs/"]) == 0
    [seen] = stub.seen
    assert seen["method"] == "GET" and seen["body"] == b"" and seen["type"] is None
    assert seen["key"] == KEY


def test_json_file_and_stdin_body(stub, tmp_path, monkeypatch, capsys):
    f = tmp_path / "b.json"
    f.write_text('{"a": 1}')
    assert daemon_api.main(["PUT", "/api/x", "--json-file", str(f)]) == 0
    import io
    monkeypatch.setattr("sys.stdin", io.StringIO('{"b": 2}'))
    assert daemon_api.main(["PATCH", "/api/x", "--json-file", "-"]) == 0
    assert [json.loads(s["body"]) for s in stub.seen] == [{"a": 1}, {"b": 2}]


@pytest.mark.parametrize("path", [
    "http://127.0.0.1:1/api/x",
    "http://evil.example/api/x",
    "//evil.example/api/x",
    "api/x",
    "/static/x",
    "/apix",
    "/api/../admin",
    "/api/x?y=1",
    "/api/x y",
])
def test_a_path_with_a_host_or_outside_api_is_refused(stub, capsys, path):
    assert daemon_api.main(["GET", path]) == 64
    assert stub.seen == []
    assert "api:" in capsys.readouterr().err


def test_health_is_allowed(stub, capsys):
    assert daemon_api.main(["GET", "/health"]) == 0
    assert stub.seen[0]["path"] == "/health"


def test_bad_usage_is_refused(stub, capsys):
    assert daemon_api.main(["FETCH", "/api/x"]) == 64
    assert daemon_api.main(["POST", "/api/x", "--json", "{not json"]) == 64
    assert daemon_api.main(["POST", "/api/x", "--json", "{}", "--json", "{}"]) == 64
    assert daemon_api.main(["POST"]) == 64
    assert stub.seen == []


def test_an_error_status_exits_1_with_one_line(stub, capsys):
    stub.reply = (401, {"detail": "a write needs a caller credential"})
    assert daemon_api.main(["DELETE", "/api/projects/abc"]) == 1
    out = capsys.readouterr()
    assert out.out == ""
    assert out.err.strip() == "HTTP 401: a write needs a caller credential"
    assert KEY not in out.err


def test_no_daemon_exits_2(monkeypatch, capsys):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()  # nothing listens there now
    monkeypatch.setenv("SWARM_BACKEND_PORT", str(port))
    monkeypatch.setenv("SWARM_CALLER_KEY", KEY)
    assert daemon_api.main(["GET", "/api/jobs/"]) == 2
    out = capsys.readouterr()
    assert "cannot reach" in out.err and KEY not in out.err + out.out


def test_port_resolution(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("SWARM_DATA_DIR", str(data))
    env = {}
    assert daemon_api.resolve_port(env) == daemon_api.DEFAULT_PORT
    (data / "backend.json").write_text(json.dumps({"port": 40001}))
    assert daemon_api.resolve_port(env) == 40001
    assert daemon_api.resolve_port({**env, "SWARMAI_PORT": "40002"}) == 40002
    assert daemon_api.resolve_port({**env, "SWARMAI_PORT": "40002",
                                    "SWARM_BACKEND_PORT": "40003"}) == 40003
    assert daemon_api.resolve_port({**env, "SWARM_BACKEND_PORT": "nope"}) == 40001


def test_the_subcommand_is_registered(stub, capsys):
    from desktop_main import main
    assert main(["api", "GET", "/api/jobs/"]) == 0
    assert stub.seen[0]["key"] == KEY
