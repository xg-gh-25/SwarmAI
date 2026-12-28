"""`./dev.sh channel ...` reaches the daemon with the caller key its writes need.

The daemon answers 401 to a write without `X-Swarm-Caller-Key` (middleware/caller_identity.py);
the script's own curl sent none, so `channel restart` and `channel stop` never worked.

Questions answered (the real script, against a loopback server that refuses as the daemon does):
- stop, restart and restart-all send the session's key, and list / status work;
- without a key the command fails and says why, and the key is never printed;
- a key the daemon does not know is refused as such, and `bash -x` prints none;
- a daemon that is down is a failure, not "No channels found".
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from core.caller_identity import ENV, HEADER, NONE
from middleware.caller_identity import refusal

REPO = Path(__file__).resolve().parents[2]
KEY = "k-test-session"


@pytest.fixture
def daemon():
    seen: list[tuple[str, str]] = []

    class Handler(BaseHTTPRequestHandler):
        def _answer(self) -> None:
            seen.append((self.command, self.path))
            refused = None if self.headers.get(HEADER) == KEY else refusal(self.command, self.path, NONE)
            if refused:
                status, body = refused[0], {"detail": refused[1]}
            elif self.path == "/api/channels":      # the route is "/": FastAPI redirects
                self.send_response(307)
                self.send_header("Location", "/api/channels/")
                self.end_headers()
                return
            elif self.path == "/api/channels/":
                status, body = 200, [{"id": "c1"}, {"id": "c2"}]
            else:
                status, body = 200, {"channel_id": self.path.split("/")[3], "status": "done"}
            raw = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        do_GET = do_POST = _answer

        def log_message(self, *args) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server.server_port, seen
    server.shutdown()
    server.server_close()
    thread.join(5)


def _dev(tmp_path: Path, port: int, *args: str, key: "str | None" = KEY,
         bash: "tuple[str, ...]" = ("bash",)) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != ENV}
    env |= {"HOME": str(tmp_path), "SWARM_DATA_DIR": str(tmp_path / "data"),
            "SWARM_BACKEND_PORT": str(port)}
    if key:
        env[ENV] = key
    return subprocess.run([*bash, str(REPO / "dev.sh"), "channel", *args], env=env,
                          capture_output=True, text=True, timeout=60)


@pytest.mark.parametrize("args,writes", [
    (("stop", "c1"), [("POST", "/api/channels/c1/stop")]),
    (("restart", "c1"), [("POST", "/api/channels/c1/restart")]),
    (("restart",), [("POST", "/api/channels/c1/restart"), ("POST", "/api/channels/c2/restart")]),
])
def test_a_write_carries_the_sessions_key(tmp_path, daemon, args, writes):
    port, seen = daemon
    out = _dev(tmp_path, port, *args)
    assert out.returncode == 0, out.stdout + out.stderr
    assert [s for s in seen if s[0] == "POST"] == writes
    assert '"status": "done"' in out.stdout
    assert KEY not in out.stdout + out.stderr


@pytest.mark.parametrize("args,shown", [(("list",), '"id": "c1"'), (("status", "c1"), '"status": "done"')])
def test_the_reads_need_no_key(tmp_path, daemon, args, shown):
    out = _dev(tmp_path, daemon[0], *args, key=None)
    assert out.returncode == 0 and shown in out.stdout, out.stdout + out.stderr


def test_a_write_without_a_key_fails_and_says_why(tmp_path, daemon):
    out = _dev(tmp_path, daemon[0], "restart", key=None)
    assert out.returncode != 0
    assert "All channels restarted" not in out.stdout
    assert "HTTP 401" in out.stderr and "run it from a SwarmAI session" in out.stderr


def test_a_refused_key_is_not_called_a_daemon_that_is_down_and_a_trace_shows_no_key(tmp_path, daemon):
    out = _dev(tmp_path, daemon[0], "stop", "c1", key="k-from-before-a-restart", bash=("bash", "-x"))
    assert out.returncode != 0 and "HTTP 401" in out.stderr
    assert "Is daemon running" not in out.stderr and "k-from-before-a-restart" not in out.stderr


def test_a_daemon_that_is_down_is_a_failure_not_no_channels(tmp_path, daemon):
    server = HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    port = server.server_port
    server.server_close()
    out = _dev(tmp_path, port, "restart")
    assert out.returncode != 0
    assert "No channels found" not in out.stdout and "cannot reach the daemon" in out.stderr
