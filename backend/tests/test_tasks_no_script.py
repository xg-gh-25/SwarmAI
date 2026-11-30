"""/api/tasks has no path that runs a shell command.

Question each test answers: can a request to /api/tasks still start a subprocess (the
``type: script`` branch ran ``shell=True`` with the caller's command), and does the agent
task path still behave as before?
"""

from __future__ import annotations

import asyncio
import json
import subprocess

import pytest
from pydantic import ValidationError
from starlette.testclient import TestClient

import main
from core import caller_identity
from core import task_manager as task_manager_module
from schemas.task import TaskCreate

BASE = "http://127.0.0.1:18321"


def _client() -> TestClient:
    """The app with the person key (a write without a caller credential is a 401 before
    any route runs). No `with`: the lifespan is not run."""
    return TestClient(main.app, base_url=BASE,
                      headers={caller_identity.HEADER: caller_identity.start_person()})


@pytest.fixture
def spawned(monkeypatch):
    """Every way the old branch could start a process, recorded instead of run."""
    calls = []

    def _record(*a, **k):
        calls.append((a, k))
        raise AssertionError("a subprocess was started")

    monkeypatch.setattr(subprocess, "Popen", _record)
    monkeypatch.setattr(asyncio, "create_subprocess_shell", _record)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", _record)
    return calls


def test_script_task_refused_without_subprocess(spawned, monkeypatch):
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    c = _client()
    body = {"type": "script", "command": "touch /tmp/swarm-should-not-exist", "cwd": "/tmp"}
    for r in (c.post("/api/tasks", json=body),
              # no Content-Type: FastAPI still parses the body as JSON
              c.post("/api/tasks", content=json.dumps(body).encode())):
        # a validation refusal of body.type: the app answers it with 400 VALIDATION_FAILED
        # (middleware/error_handler.py); FastAPI's own default would be 422
        assert r.status_code in (400, 422), r.text
        assert "body.type" in r.text or "'type'" in r.text, r.text
    assert spawned == []
    # the route itself is still there: the refusal is the schema's, not a missing route
    assert any(getattr(rt, "path", "") == "/api/tasks" and "POST" in rt.methods
               for rt in main.app.routes if getattr(rt, "methods", None))


def test_script_code_removed():
    tm = task_manager_module.TaskManager
    for name in ("create_script_task", "_run_script_task"):
        assert not hasattr(tm, name), name
    for name in ("_script_semaphore", "_script_executor", "_MAX_CONCURRENT_SCRIPTS"):
        assert not hasattr(task_manager_module, name), name
    assert not hasattr(task_manager_module.task_manager, "_script_pids")
    with pytest.raises(ValidationError):
        TaskCreate(type="script")
    for field in ("command", "cwd", "timeout"):
        assert field not in TaskCreate.model_fields, field
    paths = {getattr(r, "path", "") for r in main.app.routes}
    assert "/api/tasks/{task_id}/logs" not in paths


def test_agent_task_path_unchanged(monkeypatch):
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    c = _client()
    assert TaskCreate().type == "agent"
    for body in ({"message": "hi"}, {"type": "agent", "message": "hi"}):
        r = c.post("/api/tasks", json=body)
        assert r.status_code == 400, r.text
        assert "agent_id" in r.text
