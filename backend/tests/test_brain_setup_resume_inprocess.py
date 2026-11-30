"""brain_setup_resume starts its session in process (jobs/handlers/brain_setup_resume.py).

Questions answered:
1. Is the turn started on the daemon's loop through the session router, as a system turn
   (no input_origin override), with no HTTP call at all?
2. Does the turn keep running after the session is named, to its end?
3. Outside the daemon (no reachable loop): a failure result, nothing started, nothing
   counted, and no HTTP fallback?
"""
from __future__ import annotations

import asyncio
import os
import threading
import time

import pytest

from jobs.handlers import brain_setup_resume as job


@pytest.fixture
def no_http(monkeypatch):
    import httpx
    import urllib.request

    def refuse(*a, **k):
        raise AssertionError("brain_setup_resume must not call the daemon over HTTP")

    monkeypatch.setattr(httpx.Client, "send", refuse)
    monkeypatch.setattr(httpx.AsyncClient, "send", refuse)
    monkeypatch.setattr(urllib.request, "urlopen", refuse)


@pytest.fixture
def daemon_loop(monkeypatch):
    """A running loop on its own thread, as the daemon's is for the scheduler's worker."""
    loop = asyncio.new_event_loop()
    t = threading.Thread(target=loop.run_forever, daemon=True)
    t.start()
    from core.cultivation_dispatcher import get_dispatcher
    monkeypatch.setattr(get_dispatcher(), "loop", loop)
    yield loop
    loop.call_soon_threadsafe(loop.stop)
    t.join(5)
    loop.close()


class _Router:
    def __init__(self, events, *, raise_at_start=False):
        self.calls: list = []
        self.events = events
        self.done = threading.Event()
        self.raise_at_start = raise_at_start

    def run_conversation(self, **kwargs):
        self.calls.append(kwargs)
        router = self

        async def gen():
            if router.raise_at_start:
                raise RuntimeError("agent missing")
            try:
                for ev in router.events:
                    await asyncio.sleep(0.01)
                    yield ev
            finally:
                router.done.set()
        return gen()


def _patch_router(monkeypatch, router):
    import routers.chat as chat
    monkeypatch.setattr(chat, "_get_router", lambda: router)


def test_the_session_starts_in_process_and_runs_to_its_end(daemon_loop, monkeypatch, no_http):
    router = _Router([{"type": "session_start", "sessionId": "s-1"},
                      {"type": "assistant"}, {"type": "assistant"}, {"type": "turn_end"}])
    _patch_router(monkeypatch, router)
    assert job.start_session("continue the setup of Notes") == "s-1"
    [call] = router.calls
    assert call == {"agent_id": "default", "user_message": "continue the setup of Notes",
                    "session_id": None}          # input_origin left at its "system" default
    assert router.done.wait(5), "the turn must keep running after the session is named"


def test_a_turn_that_fails_before_it_is_named_is_a_failure(daemon_loop, monkeypatch, no_http):
    router = _Router([], raise_at_start=True)
    _patch_router(monkeypatch, router)
    assert job.start_session("p") is None


def test_outside_the_daemon_nothing_starts_and_nothing_is_counted(tmp_path, monkeypatch, no_http):
    from core.cultivation_dispatcher import get_dispatcher
    from core.ddd_setup_state import write_setup_state
    monkeypatch.setattr(get_dispatcher(), "loop", None)
    router = _Router([{"sessionId": "s-x"}])
    _patch_router(monkeypatch, router)
    assert job.start_session("p") is None
    b = tmp_path / "Projects" / "Notes"
    b.mkdir(parents=True)
    write_setup_state(b, "setting-up")
    old = time.time() - 3 * 3600
    os.utime(b / ".artifacts" / "setup.json", (old, old))
    before = (b / ".artifacts" / "setup.json").read_text()
    out = job.run(tmp_path / "Projects", time.time())
    assert out["status"] == "failed" and "not running inside the daemon" in out["summary"]
    assert router.calls == []
    assert (b / ".artifacts" / "setup.json").read_text() == before   # not counted


def test_the_daemon_loop_is_not_used_from_its_own_thread(daemon_loop):
    async def probe():
        return job._daemon_loop()
    fut = asyncio.run_coroutine_threadsafe(probe(), daemon_loop)
    assert fut.result(5) is None          # waiting on it from there would deadlock
    assert job._daemon_loop() is daemon_loop
