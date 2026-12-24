"""Run the radar skill's CLI (``todo_db.py``) against the real app in a test.

The CLI reads data.db straight from ``SWARM_DATA_DIR`` and sends every write to the
daemon at ``127.0.0.1:$SWARM_BACKEND_PORT``. ``daemon(client, tmp_path)`` gives it both:
a data dir whose ``data.db`` is the test app's own database, and a small HTTP server
that hands each request to the test app (``client``, the conftest TestClient) with the
CLI's own caller key, so the app's checks decide exactly as they do for a real session.
"""
from __future__ import annotations

import contextlib
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "s_radar-todo" / "scripts" / "todo_db.py"


@contextlib.contextmanager
def daemon(client, tmp_path: Path):
    """``(data_dir, port)`` of a stand-in daemon for the CLI (module docstring)."""
    from database import db
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "data.db").symlink_to(Path(db.db_path).resolve())
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):          # quiet
            pass

        def _forward(self, method: str) -> None:
            size = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(size) if size else None
            headers = {"Content-Type": "application/json"}
            for key, value in self.headers.items():
                if key.lower().startswith("x-swarm"):
                    headers[key] = value
            with lock:
                got = client.request(method, self.path, content=body, headers=headers)
            self.send_response(got.status_code)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(got.content)

        def do_GET(self):  # noqa: N802
            self._forward("GET")

        def do_POST(self):  # noqa: N802
            self._forward("POST")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield data_dir, server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(10)


def agent_key(session: str = "radar-cli-test-session") -> str:
    from core import caller_identity
    return caller_identity.agent_key(session)


def cli(data_dir: Path, port: "int | None", *args: str, key: str = "") -> subprocess.CompletedProcess:
    """Run ``todo_db.py`` as an agent session would (``SWARM_CALLER_KEY`` = *key*)."""
    env = {"SWARM_DATA_DIR": str(data_dir), "PATH": "/usr/bin:/bin",
           "SWARM_BACKEND_PORT": str(port or 9), "SWARM_CALLER_KEY": key}
    return subprocess.run([sys.executable, str(SCRIPT), *args], env=env, capture_output=True,
                          text=True, timeout=60)
