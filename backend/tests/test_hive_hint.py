"""``pipeline-v1 create`` on this machine names a running Hive (AGENT R1).

Questions: (1) with a running Hive in the list the local daemon serves, does the create
output carry ``hive_hint`` naming it, with the s_swarm-out dispatch step for the run's
profile, while the run is still created; (2) with no running Hive, or a list that cannot
be read (no daemon, a refusal, a reply that is not JSON), is there no hint and the run
created all the same; (3) inside a Hive, is there no hint even with a running Hive listed.

The Hive list is served by a real HTTP server on loopback (``SWARMAI_PORT``), the route
``swarm_out hives`` reads, so the test goes through the same client the command uses.
"""
from __future__ import annotations

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from tests.pipeline_v1_rig import PROJECT, SESSION, Rig


class _Daemon:
    """A loopback server answering GET /api/swarm-out/hives with *body* (bytes) and *status*."""

    def __init__(self, body: bytes, status: int = 200):
        outer = self
        self.calls: list[str] = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 — http.server's name
                outer.calls.append(self.path)
                code, data = (status, body) if self.path == "/api/swarm-out/hives" else (404, b"{}")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def _hives(*rows: tuple) -> bytes:
    """Rows of (name, status) or (name, status, carrier); the carrier defaults to ec2."""
    rows = tuple((r[0], r[1], r[2] if len(r) > 2 else "ec2") for r in rows)
    return json.dumps({"hives": [{"id": f"h-{n}", "name": n, "status": s, "region": "us-east-1",
                                  "carrier": c} for n, s, c in rows],
                       "running": sum(1 for _, s, _c in rows if s == "running")}).encode()


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def local(monkeypatch):
    """This process is the person's own machine, not a Hive."""
    monkeypatch.delenv("SWARMAI_MODE", raising=False)


def _create(tmp_path, monkeypatch, port: int, profile: str = "direct") -> dict:
    from core.run_protocol import cli_commands, request_ctx
    monkeypatch.setenv("SWARMAI_PORT", str(port))
    r = Rig(tmp_path / "case", monkeypatch, profile=profile)
    argv = ["create", "--project", PROJECT, "--profile", profile, "--repo", f"app={r.repo}",
            "--requirement", "fix the adder"]
    args = cli_commands.parser().parse_args(argv)
    with request_ctx.active(request_ctx.Request(session_id=SESSION, session_source="host")):
        out, rc = cli_commands.run(args)
    assert rc == 0 and out.get("ok") and out.get("pipeline_id"), out   # created all the same
    return out


def test_a_running_hive_is_named_with_the_dispatch_step(tmp_path, monkeypatch, local):
    daemon = _Daemon(_hives(("alpha", "stopped"), ("bravo", "running")))
    try:
        out = _create(tmp_path, monkeypatch, daemon.port)
    finally:
        daemon.close()
    hint = out.get("hive_hint")
    assert hint and hint["hives"] == ["bravo"], out          # the stopped one is not named
    text = hint["instruction"]
    assert "bravo" in text and "s_swarm-out" in text
    assert "--execution pipeline:direct --returns commits" in text
    assert f"abandon --project {PROJECT} --run-id {out['pipeline_id']}" in text
    assert "keep this run local" in text
    # R1: a run that leans to a Hive is dispatched, not proposed to the person first
    assert "without waiting for an answer" in text and "accepts" not in text


@pytest.mark.parametrize("rows,named", [
    ((("elastic", "ready", "agentcore"),), ["elastic"]),    # Elastic Workers on standby
    ((("box", "ready", "ec2"),), None),                     # only an agentcore "ready" counts
])
def test_elastic_workers_on_standby_can_take_the_run(tmp_path, monkeypatch, local, rows, named):
    """Placement takes Elastic Workers (status ready, carrier agentcore) when no SSH machine has
    room, so a person whose only Hive is Elastic Workers gets the hint too."""
    daemon = _Daemon(_hives(*rows))
    try:
        out = _create(tmp_path, monkeypatch, daemon.port)
    finally:
        daemon.close()
    hint = out.get("hive_hint")
    assert (hint["hives"] if hint else None) == named, out


def test_a_research_run_returns_a_document(tmp_path, monkeypatch, local):
    daemon = _Daemon(_hives(("bravo", "running")))
    try:
        out = _create(tmp_path, monkeypatch, daemon.port, profile="research")
    finally:
        daemon.close()
    assert "--execution pipeline:research --returns document" in out["hive_hint"]["instruction"]


@pytest.mark.parametrize("body,status", [
    (_hives(("alpha", "stopped")), 200),                     # no running Hive
    (_hives(), 200),                                         # no Hive at all
    (b'{"detail": "Swarm Out is not available on a Hive"}', 403),   # a refusal
    (b"<html>not json</html>", 200),                         # a reply that is not JSON
])
def test_no_running_hive_or_an_unreadable_list_gives_no_hint(tmp_path, monkeypatch, local,
                                                            body, status):
    daemon = _Daemon(body, status)
    try:
        out = _create(tmp_path, monkeypatch, daemon.port)
    finally:
        daemon.close()
    assert daemon.calls == ["/api/swarm-out/hives"]          # the list was asked for
    assert "hive_hint" not in out, out


def test_no_daemon_gives_no_hint(tmp_path, monkeypatch, local):
    out = _create(tmp_path, monkeypatch, _free_port())
    assert "hive_hint" not in out, out


def test_inside_a_hive_there_is_no_hint(tmp_path, monkeypatch):
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    daemon = _Daemon(_hives(("bravo", "running")))
    try:
        out = _create(tmp_path, monkeypatch, daemon.port)
    finally:
        daemon.close()
    assert "hive_hint" not in out, out
    assert daemon.calls == []                                # a Hive does not even ask
