"""Agent sessions and jobs carry their own caller key, and SwarmAI's CLIs send it.

Questions these tests answer:

- does a session's CLI subprocess receive its own key (different from another session's
  and from the person key) through its environment, never its command line?
- is a prewarmed unit's key moved to the real session when the unit is adopted?
- does a job run get a ``job:<id>`` key in its environment that is revoked when it ends?
- does the model-access warm-up drop the key from the env it copies?
- do the swarm_out CLI, the pipeline's child calls, the ingestion wake and the followups
  migration send the key to the local daemon (and the migration never to another host)?
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from core import caller_identity
from core.caller_identity import ENV, HEADER, Caller


async def _options(sid, tmp_path, monkeypatch):
    from unittest.mock import MagicMock
    from core import initialization_manager as im
    from core.prompt_builder import PromptBuilder
    monkeypatch.setattr(im.initialization_manager, "get_cached_workspace_path",
                        lambda: str(tmp_path), raising=False)
    cfg = MagicMock()
    values = {"thinking_mode": "adaptive", "thinking_effort": "high"}
    cfg.get = MagicMock(side_effect=lambda k, d=None: values.get(k, d))
    cfg.get_model = MagicMock(return_value="claude-opus-5-5")
    return await PromptBuilder(cfg).build_options(
        agent_config={"model": "claude-opus-5-5"}, enable_skills=False, enable_mcp=False,
        resume_session_id=None, session_context={"sdk_session_id": sid},
        channel_context=None, editor_context=None, terminal_context=None,
        cached_system_prompt="CACHED")


@pytest.mark.asyncio
async def test_session_spawn_env_carries_own_key(tmp_path, monkeypatch):
    person = caller_identity.start_person()
    a = await _options("sess-env-a", tmp_path, monkeypatch)
    b = await _options("sess-env-b", tmp_path, monkeypatch)
    again = await _options("sess-env-a", tmp_path, monkeypatch)
    ka, kb = a.env[ENV], b.env[ENV]
    assert len({ka, kb, person}) == 3
    assert again.env[ENV] == ka  # a respawn of the same session keeps its key
    assert caller_identity.resolve(ka) == Caller("agent", "sess-env-a")
    assert caller_identity.resolve(kb) == Caller("agent", "sess-env-b")
    assert ENV not in os.environ  # per-subprocess env only
    # never on the command line the SDK builds
    assert all(ka not in str(v) for v in (a.extra_args or {}).values())
    assert ka not in (a.settings or "")
    # the CLI subprocess sees it (the SDK starts it with os.environ + options.env)
    out = subprocess.run(
        [sys.executable, "-c", f"import os; print(os.environ.get({ENV!r}, ''))"],
        env={**os.environ, **a.env}, capture_output=True, text=True, timeout=30)
    assert out.stdout.strip() == ka


def test_with_caller_key_without_session_gets_its_own_key():
    from core.prompt_builder import with_caller_key
    e1 = with_caller_key({"A": "1"}, None)
    e2 = with_caller_key(None, {})
    assert e1["A"] == "1" and e1[ENV] != e2[ENV]
    assert caller_identity.resolve(e1[ENV]).kind == "agent"


@pytest.mark.asyncio
async def test_prewarm_adoption_rebinds_the_key():
    from core.session_router import PREWARM_SESSION_PREFIX, SessionRouter
    from core.session_unit import SessionState
    warm_id = PREWARM_SESSION_PREFIX + "caller-test"
    key = caller_identity.agent_key(warm_id)
    router = SessionRouter.__new__(SessionRouter)
    router._slot_lock = asyncio.Lock()
    unit = SimpleNamespace(state=SessionState.IDLE, session_id=warm_id)
    router._units = {warm_id: unit}
    assert await router.adopt_prewarmed_unit(warm_id, "real-caller-test") is True
    assert caller_identity.resolve(key) == Caller("agent", "real-caller-test")


def test_job_run_gets_a_job_key_revoked_after(monkeypatch):
    from jobs import executor
    seen = {}

    def fake_run(cmd, **kw):  # noqa: ANN001, ANN003
        key = kw["env"][ENV]
        seen["key"], seen["caller"] = key, caller_identity.resolve(key)
        seen["cmd"] = cmd
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(executor.subprocess, "run", fake_run)
    job = SimpleNamespace(id="job-env-1", name="t", config={"command": "true", "output_mode": "none"},
                          safety=SimpleNamespace(timeout_seconds=30))
    executor._handle_script(job, SimpleNamespace())
    assert seen["caller"] == Caller("job", "job-env-1")
    assert seen["key"] not in str(seen["cmd"])
    assert caller_identity.resolve(seen["key"]) is None  # revoked when the run ended


def test_job_key_context_revokes_on_error():
    from jobs.executor import _job_caller_key
    env = {}
    with pytest.raises(RuntimeError):
        with _job_caller_key(env, "job-err"):
            assert caller_identity.resolve(env[ENV]) == Caller("job", "job-err")
            raise RuntimeError("boom")
    assert caller_identity.resolve(env[ENV]) is None


def test_warm_up_template_drops_the_key():
    from core.model_access_warmer import WarmTemplate
    opts = SimpleNamespace(model="m", settings="{}", setting_sources=["project"], cwd="/w",
                           cli_path=None, env={ENV: "k", "ANTHROPIC_BASE_URL": "http://x"})
    assert WarmTemplate.from_options(opts).env == {"ANTHROPIC_BASE_URL": "http://x"}


# -- SwarmAI's CLIs send the key ------------------------------------------------------------

@pytest.fixture()
def captured(monkeypatch):
    import urllib.request
    reqs = []

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):  # noqa: ANN002
            return False

        def read(self):
            return b"{}"

    def fake_urlopen(req, timeout=None):  # noqa: ANN001
        reqs.append(req)
        return Resp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setenv(ENV, "agent-key-xyz")
    return reqs


def _hdr(req) -> "str | None":  # noqa: ANN001
    return {k.lower(): v for k, v in req.header_items()}.get(HEADER.lower())


def test_swarm_out_cli_sends_the_key(captured, monkeypatch):
    from scripts import swarm_out
    monkeypatch.setattr(json, "load", lambda r: {"ok": True})
    swarm_out._json("GET", "/hives")
    swarm_out._call("GET", "/hives", reply=lambda out: 0)
    assert len(captured) == 2
    assert all(_hdr(r) == "agent-key-xyz" for r in captured)
    assert all(r.full_url.startswith("http://127.0.0.1:") for r in captured)


def test_child_cli_sends_the_key(captured, monkeypatch):
    from core.run_protocol import child_cli
    monkeypatch.setattr(json, "load", lambda r: {"ok": True})
    child_cli._http("GET", "/dispatches")
    assert _hdr(captured[0]) == "agent-key-xyz"


def test_ingestion_wake_sends_the_key(captured, monkeypatch, tmp_path):
    from core.ingestion import wake as wake_mod
    monkeypatch.setattr(wake_mod, "signal_local", lambda: False)
    monkeypatch.setattr(wake_mod, "get_app_data_dir", lambda: tmp_path)
    (tmp_path / "backend.json").write_text(json.dumps({"port": 18321}))
    wake_mod.wake()
    assert _hdr(captured[0]) == "agent-key-xyz"
    # the caller credential is the only one: no file secret travels with it
    assert {k.lower() for k, _ in captured[0].header_items()} == {HEADER.lower()}
    # a process with no credential does not call (the daemon would refuse it)
    monkeypatch.delenv(ENV)
    wake_mod.wake()
    assert len(captured) == 1


def test_followups_migration_sends_the_key_only_to_this_machine(captured, monkeypatch):
    from scripts import migrate_followups_to_todos as mig
    monkeypatch.setattr(json, "load", lambda r: {})
    cls = next(v for v in vars(mig).values()
               if isinstance(v, type) and hasattr(v, "_call") and hasattr(v, "_caller"))
    cls("http://127.0.0.1:18321")._call("GET", "/api/todos")
    cls("https://elsewhere.example")._call("GET", "/api/todos")
    assert _hdr(captured[0]) == "agent-key-xyz"
    assert _hdr(captured[1]) is None


def test_cli_without_a_key_sends_no_header(captured, monkeypatch):
    from scripts import swarm_out
    monkeypatch.delenv(ENV)
    monkeypatch.setattr(json, "load", lambda r: {"ok": True})
    swarm_out._json("GET", "/hives")
    assert _hdr(captured[0]) is None
