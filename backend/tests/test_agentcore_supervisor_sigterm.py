"""A SIGTERM stops the Elastic Workers backend cleanly (hive/agentcore/supervisor.py ``main``).

The image runs the supervisor under the reaping init (hive/init.py), which passes a SIGTERM on
to it. The questions: does that SIGTERM reach the backend (in a session of its own, so only the
supervisor can send it), is the stop no crash (no rescue, no restart), and does the init end
with the supervisor's outcome (128 + SIGTERM)? Does a SIGTERM during a rescue let the rescue
finish before the backend is stopped, and is nothing restarted or started once a stop began?

The supervisor runs for real, under the real init, in processes of their own; its backend is a
shell in its own session that writes a mark when SIGTERM reaches it. Its HTTP server listens on
a free loopback port.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from tests.test_agentcore_supervisor import SID, START, sup  # noqa: F401
from tests.test_agentcore_supervisor_crash import started  # noqa: F401

REPO = Path(__file__).resolve().parents[2]
INIT = REPO / "hive" / "init.py"
SUPERVISOR = REPO / "hive" / "agentcore" / "supervisor.py"

_HARNESS = textwrap.dedent("""
    import importlib.util, subprocess, sys, threading, time
    mark, mode = sys.argv[2], sys.argv[3]
    spec = importlib.util.spec_from_file_location("supervisor_under_test", sys.argv[1])
    sup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sup)
    backend = subprocess.Popen(
        ["sh", "-c", 'trap "echo TERM >> \\\\"$0\\\\"; exit 0" TERM; while :; do sleep 0.1; done', mark],
        start_new_session=True)
    sup.STATE["proc"] = backend
    sup.STATE["started_at"] = __import__("time").time()
    sup.WATCH_S = 0.05
    def crashed(*a, **k):
        print("CRASHED", flush=True)
        return False
    sup._crashed = crashed
    sup.start_watch()
    if mode == "rescuing":          # a rescue runs when the SIGTERM comes; it ends 1.5 s in
        sup.STATE["rescuing"] = True
        def rescue():
            time.sleep(1.5)
            with open(mark, "a") as f:
                f.write("RESCUED\\n")
            sup.STATE["rescuing"] = False
        threading.Thread(target=rescue, daemon=True).start()
    serve = sup.serve
    def ready(host, port):
        server = serve(host, port)
        print("ready", backend.pid, flush=True)      # main() installed its handler before this
        return server
    sup.serve = ready
    sup.main("127.0.0.1", 0)
""")


linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the image's processes are Linux ones")


def _run(tmp_path, mode: str):
    harness = tmp_path / "harness.py"
    harness.write_text(_HARNESS)
    mark = tmp_path / "backend-got"
    return mark, subprocess.Popen([sys.executable, "-I", str(INIT), "--", sys.executable, str(harness),
                                   str(SUPERVISOR), str(mark), mode],
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


@linux
@pytest.mark.parametrize("mode,order", [("running", ["TERM"]), ("rescuing", ["RESCUED", "TERM"])])
def test_sigterm_stops_the_backend_cleanly_and_is_no_crash(tmp_path, mode, order):
    mark, p = _run(tmp_path, mode)
    backend = None
    try:
        line = p.stdout.readline().split()
        assert line[:1] == ["ready"], line
        backend = int(line[1])
        time.sleep(0.3)                     # the watcher has looked at the running backend
        p.send_signal(signal.SIGTERM)       # to the init, as docker or the platform would
        out, _ = p.communicate(timeout=60)
        assert p.returncode == 128 + signal.SIGTERM, out
        assert mark.read_text().split() == order, out
        assert "supervisor: SIGTERM; stopping the backend" in out
        assert "CRASHED" not in out
        with pytest.raises(ProcessLookupError):
            os.kill(backend, 0)
    finally:
        if p.poll() is None:
            p.kill()
            p.communicate(timeout=10)
        if backend:
            try:
                os.killpg(backend, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass


def test_a_crash_during_a_stop_is_rescued_and_not_restarted(started):  # noqa: F811
    """The SIGTERM came while the watcher rescued a dead backend: the rescue ends, nothing
    starts again."""
    sup, helpers, popens = started
    helpers.on_rescue = lambda: sup.STATE.__setitem__("stopping", True)
    popens[0].code = -9
    assert sup.watch_once() is False
    assert helpers.order == ["rescue", "put state.json"]
    assert helpers.state()["restarting"] is False and len(popens) == 1


def test_a_start_after_a_stop_began_starts_nothing(sup, monkeypatch):  # noqa: F811
    def refused(*a, **k):
        raise AssertionError("nothing may run")
    monkeypatch.setattr(sup.subprocess, "run", refused)
    monkeypatch.setattr(sup.subprocess, "Popen", refused)
    sup.STATE["stopping"] = True
    assert sup.start(dict(START), platform_sid=SID) == {"started": False, "why": "stopping"}
    assert sup.STATE["marked"] is False and sup.STATE["starting"] is False


def test_a_crash_is_marked_rescuing_before_its_rescue_starts(started, monkeypatch):  # noqa: F811
    """watch_once marks the rescue under the stop request's lock before it calls _crashed, so a
    SIGTERM in between sees it and waits instead of ending the supervisor mid-rescue."""
    sup, _helpers, popens = started
    seen = []
    monkeypatch.setattr(sup, "_crashed", lambda code, restart=True: seen.append(sup.STATE["rescuing"]) or False)
    popens[0].code = 1
    assert sup.watch_once() is False
    assert seen == [True]


def test_a_stop_while_the_seal_asks_busy_seals_nothing(started, monkeypatch):  # noqa: F811
    """Past the pre-limit time a SIGTERM comes while busy() still asks the backend: the stop
    owns the end, so the seal neither stops nor rescues, and the watcher ends."""
    sup, helpers, popens = started
    def busy():
        sup.STATE["stopping"] = True                    # the handler ran meanwhile
        return True
    monkeypatch.setattr(sup, "busy", busy)
    monkeypatch.setattr(sup.time, "time",
                        lambda: sup.STATE["started_at"] + sup.MAX_LIFETIME_S - sup.PRE_LIMIT_MARGIN_S)
    assert sup.watch_once() is False
    assert helpers.order == [] and popens[0].code is None and sup.STATE["rescuing"] is False
