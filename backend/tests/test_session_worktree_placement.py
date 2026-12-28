"""``session_worktree create`` asks where the work runs before the first line is written.

Questions: does its answer carry the daemon's ``placement`` when there is one; is it silent, the
worktree made all the same, when the daemon says nothing, refuses, answers no JSON or does not
answer; and is the daemon never asked on a Hive, in another person's channel session, without a
session, or by ``land``?

The daemon is a real HTTP server on loopback, so the call goes through the CLI's own client.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from tests.test_session_worktree_land_stop import _cli, _g, _iso  # noqa: F401 — the isolation fixture

ASK = {"machines": ["desk"], "instruction": "name the parts"}


class _Daemon:
    def __init__(self, body: bytes, status: int = 200, wait: float = 0):
        self.calls: list[str] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 — http.server's name
                outer.calls.append(self.path)
                time.sleep(wait)
                try:
                    self.send_response(status)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except OSError:
                    pass                    # the client gave up

            def log_message(self, *a):
                pass
        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def create(tmp_path, monkeypatch):
    from core.knowledge_cli import RESTRICTED_ENV
    repo = tmp_path / "proj"
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    (repo / "a.py").write_text("a = 1\n")
    _g(repo, "add", "-A")
    _g(repo, "commit", "-qm", "init")
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    monkeypatch.delenv(RESTRICTED_ENV, raising=False)
    monkeypatch.setenv("SWARM_APP_SESSION_ID", "sess-a")
    servers = []

    def run(body, status=200, wait=0.0):
        d = _Daemon(body if isinstance(body, bytes) else json.dumps(body).encode(), status, wait)
        servers.append(d)
        monkeypatch.setenv("SWARM_BACKEND_PORT", str(d.server.server_address[1]))
        rc, out = _cli("create", str(repo), "--name", f"n{len(servers)}")
        assert rc == 0 and out["ok"] and os.path.isfile(os.path.join(out["path"], "a.py")), out
        return out, d
    yield run
    for d in servers:
        d.server.shutdown()
        d.server.server_close()


def test_the_answer_carries_what_the_daemon_asks(create):
    out, d = create({"ok": True, "placement": ASK})
    assert out["placement"] == ASK and d.calls == ["/api/swarm-out/placement"]
    from core import swarm_out_ops
    assert swarm_out_ops.OWNER in swarm_out_ops.match("GET", d.calls[0]).callers     # the agent's call
    rc, landed = _cli("land", out["path"])
    assert rc == 0 and "placement" not in landed and len(d.calls) == 1


@pytest.mark.parametrize("body,status", [
    ({"ok": True, "placement": None}, 200), ({"detail": "Swarm Out is not available on a Hive"}, 403),
    ({"detail": "Not Found"}, 404), (b"<html>", 200), ([1], 200), ({"placement": "x"}, 200)])
def test_an_answer_that_asks_nothing_leaves_the_field_out(create, body, status):
    out, d = create(body, status)
    assert "placement" not in out and len(d.calls) == 1


def test_a_daemon_that_does_not_answer_never_holds_the_worktree(create, monkeypatch):
    from scripts import session_worktree as sw
    monkeypatch.setattr(sw, "PLACEMENT_TIMEOUT_S", 0.1)
    out, _d = create({"ok": True, "placement": ASK}, wait=0.5)
    assert "placement" not in out


@pytest.mark.parametrize("env", [("SWARMAI_MODE", "hive"), ("SWARM_KNOWLEDGE_RESTRICTED", "1"),
                                 ("SWARM_APP_SESSION_ID", "")])
def test_the_daemon_is_not_asked(create, monkeypatch, env):
    monkeypatch.setenv(*env)
    out, d = create({"ok": True, "placement": ASK})
    assert "placement" not in out and d.calls == []
