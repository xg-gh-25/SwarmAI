"""backend/scripts/newuser_smoke_e2e.sh starts its throwaway backend as a replay-style
backend with its own person key (the daemon refuses a write without a caller key).

Questions answered:
1. Does the backend it starts see FEATURE_MAP_SANDBOX, HOME = <sandbox>/home and a person
   key that ``core.resource_monitor.replay_person_key`` honours there?
2. Do its writes carry that key as the header, and is the key never on a command line?
3. Does it still end GREEN (exit 0) and remove its throwaway folder?
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
SCRIPT = BACKEND / "scripts" / "newuser_smoke_e2e.sh"

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="a bash script")

# A stand-in for the packaged binary: answers the script's phases, records what it saw.
FAKE = r'''#!{python}
import http.server, json, os, sys
sys.path.insert(0, {backend!r})
from core.resource_monitor import in_replay_backend, replay_person_key
port = int(sys.argv[sys.argv.index("--port") + 1])
record = {{"argv": sys.argv, "env": dict(os.environ), "in_replay": in_replay_backend(),
          "person_key": replay_person_key(), "writes": []}}
state = {{"onboarded": False}}
out = {out!r}

def save():
    with open(out, "w") as fh:
        json.dump(record, fh)

class H(http.server.BaseHTTPRequestHandler):
    def _json(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def do_GET(self):
        if self.path == "/health":
            return self._json(200, {{"status": "healthy"}})
        return self._json(200, {{"onboarding_complete": state["onboarded"],
                                 "swarm_workspace": {{"ready": True}}}})
    def do_PUT(self):
        key = self.headers.get("X-Swarm-Caller-Key")
        record["writes"].append([self.command, self.path, key])
        save()
        if not key or key != record["person_key"]:
            return self._json(401, {{"detail": "no caller credential"}})
        state["onboarded"] = True
        return self._json(200, {{"status": "ok"}})
    def log_message(self, *a):
        pass

save()
http.server.HTTPServer(("127.0.0.1", port), H).serve_forever()
'''


def test_the_smoke_backend_gets_a_person_key_and_writes_send_it(tmp_path):
    home = tmp_path / "person"
    bin_dir = home / ".swarm-ai" / "daemon"
    bin_dir.mkdir(parents=True)
    out = tmp_path / "seen.json"
    fake = bin_dir / "python-backend"
    fake.write_text(FAKE.format(python=sys.executable, backend=str(BACKEND), out=str(out)))
    fake.chmod(0o755)
    tmpdir = tmp_path / "t"
    tmpdir.mkdir()
    env = {"HOME": str(home), "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
           "TMPDIR": str(tmpdir)}
    proc = subprocess.run(["bash", str(SCRIPT), "--fast"], env=env, capture_output=True,
                          text=True, timeout=120)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "E2E_VERDICT=GREEN" in proc.stdout
    seen = json.loads(out.read_text())
    sandbox = Path(seen["env"]["FEATURE_MAP_SANDBOX"])
    assert Path(seen["env"]["HOME"]) == sandbox / "home"
    assert seen["in_replay"] is True
    key = seen["person_key"]
    assert key and seen["env"]["FEATURE_MAP_PERSON_KEY"] == key
    assert "FM_KEY_FILE" not in seen["env"]
    assert seen["writes"] == [["PUT", "/api/system/onboarding-complete", key]]
    assert key not in " ".join(seen["argv"])               # never on a command line
    assert key not in proc.stdout + proc.stderr
    assert not sandbox.exists()                             # the throwaway folder is gone
