"""A managed service (``Services/<name>/service.json``) gets a caller key of its own.

The daemon refuses a write without a caller credential (``middleware/caller_identity.py``).
A managed service is unattended user automation, like a job, so ``ServiceManager`` gives
each started process a fresh ``job:service:<name>`` key in its environment
(``SWARM_CALLER_KEY``), never on its command line, and revokes it when that process ends.
"""
import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import caller_identity
from core.service_manager import ServiceManager

# The service writes its environment and argv to a file, then waits.
_DUMP = ("import json, os, sys, time; "
         "open(sys.argv[1], 'w').write(json.dumps({'env': dict(os.environ), 'argv': sys.argv})); "
         "time.sleep(60)")


def _service(root: Path, name: str, dump: Path, env: dict | None = None,
             code: str = _DUMP) -> None:
    d = root / "Services" / name
    d.mkdir(parents=True)
    cfg = {"name": name, "command": [sys.executable, "-c", code, str(dump)],
           "enabled": True, "restart_policy": "never"}
    if env is not None:
        cfg["env"] = env
    (d / "service.json").write_text(json.dumps(cfg))


def _wait_for(path: Path, timeout: float = 10.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.is_file() and path.stat().st_size:
            try:
                return json.loads(path.read_text())
            except ValueError:
                pass
        time.sleep(0.05)
    raise AssertionError(f"{path} was never written")


@pytest.mark.asyncio
async def test_a_started_service_gets_its_own_job_key(tmp_path, monkeypatch):
    # the daemon's own environment may hold another key (a daemon started from an agent
    # session): the service gets its own, and service.json cannot choose it either
    monkeypatch.setenv("SWARM_CALLER_KEY", "the-daemons-inherited-key-0123456789")
    dump = tmp_path / "dump.json"
    _service(tmp_path, "slack-bot", dump, env={"SWARM_CALLER_KEY": "configured-key-0123456789"})
    mgr = ServiceManager()
    await mgr.start_all(str(tmp_path), 9999, owns_data_dir=True)
    try:
        seen = _wait_for(dump)
        key = seen["env"].get("SWARM_CALLER_KEY")
        assert key and key not in ("the-daemons-inherited-key-0123456789",
                                   "configured-key-0123456789")
        caller = caller_identity.resolve(key)
        assert caller is not None and (caller.kind, caller.id) == ("job", "service:slack-bot")
        assert not any(key in a for a in seen["argv"])      # never on the command line
        assert seen["env"]["SWARM_BACKEND_URL"] == "http://127.0.0.1:9999"
    finally:
        await mgr.stop_all(still_owner=False)


@pytest.mark.asyncio
async def test_the_key_is_revoked_when_the_service_stops_or_exits(tmp_path):
    dump = tmp_path / "dump.json"
    _service(tmp_path, "worker", dump)
    mgr = ServiceManager()
    await mgr.start_all(str(tmp_path), 9999, owns_data_dir=True)
    svc = mgr._services[0]
    first = _wait_for(dump)["env"]["SWARM_CALLER_KEY"]
    assert caller_identity.resolve(first) is not None

    # the process dies on its own; the next start gives the new process a new key and the
    # old one no longer resolves
    svc.process.kill()
    svc.process.wait(timeout=5)
    dump.unlink()
    svc.crash_count = 0
    assert mgr._start_service(svc)
    second = _wait_for(dump)["env"]["SWARM_CALLER_KEY"]
    assert second != first
    assert caller_identity.resolve(first) is None
    assert caller_identity.resolve(second) is not None

    await mgr.stop_all(still_owner=False)
    assert caller_identity.resolve(second) is None


@pytest.mark.asyncio
async def test_the_health_monitor_revokes_the_key_of_an_exited_service(tmp_path, monkeypatch):
    import core.service_manager as sm
    dump = tmp_path / "dump.json"
    _service(tmp_path, "oneshot", dump,
             code="import json, os, sys; open(sys.argv[1], 'w').write(json.dumps({'env': dict(os.environ), 'argv': sys.argv}))")
    monkeypatch.setattr(sm, "_HEALTH_CHECK_INTERVAL", 0.05)
    mgr = ServiceManager()
    await mgr.start_all(str(tmp_path), 9999, owns_data_dir=True)   # restart_policy never
    try:
        key = _wait_for(dump)["env"]["SWARM_CALLER_KEY"]
        mgr._services[0].process.wait(timeout=5)
        # the monitor finds it exited; this exit is its last allowed crash, so it is
        # given up, not restarted: the key it ran with must stop resolving
        mgr._services[0].restart_policy = "always"
        mgr._services[0].crash_count = sm._MAX_CRASH_COUNT - 1
        deadline = time.monotonic() + 5
        while caller_identity.resolve(key) is not None and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        assert caller_identity.resolve(key) is None
        assert mgr._services[0].enabled is False
    finally:
        await mgr.stop_all(still_owner=False)


def test_a_failed_start_leaves_no_key(tmp_path, monkeypatch):
    issued: list[str] = []
    real_issue = caller_identity.issue_job

    def issue(job_id):
        key = real_issue(job_id)
        issued.append(key)
        return key

    def boom(*_a, **_k):
        raise OSError("no such program")

    monkeypatch.setattr(caller_identity, "issue_job", issue)
    monkeypatch.setattr(subprocess, "Popen", boom)
    mgr = ServiceManager()
    mgr._backend_port = 9999
    cfg = tmp_path / "Services" / "broken" / "service.json"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(json.dumps({"name": "broken", "command": ["/nonexistent/x"]}))
    svc = mgr._load_service(cfg)
    assert mgr._start_service(svc) is False
    assert issued and all(caller_identity.resolve(k) is None for k in issued)
