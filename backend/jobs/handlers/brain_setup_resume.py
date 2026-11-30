"""Brain setup resume — the periodic job body (job type ``brain_setup_resume``).

A New Brain is set up by the agent of the chat that created it (s_project-manager
P0..P6). When that session ends first, the Brain stays ``setting-up``; nothing should
wait for the person to click "Continue setup" (design 2026-11-01-brain-to-hive-zero-touch
§1). This finds the oldest Brain whose setup files have not changed for a while
(``core.ddd_setup_state.stalled``) and starts an ordinary chat session in this daemon
(its session router, in process: the job runs on the in-process scheduler's thread)
with the continue-setup prompt, recorded as a system turn. The session runs with every
hook a chat session has (dangerous commands, off-machine calls), never as a headless
job agent, since the setup reads repository content it did not write. Each start is counted
(``record_resume``): a setup is continued at most ``MAX_RESUMES`` times, a day apart.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import logging
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

#: hang guard for the daemon to name the new session (it names it within seconds)
SESSION_WAIT_S = 60


def next_resume(projects_dir: Path, now: Optional[float] = None) -> Optional[dict[str, Any]]:
    """``{"brain", "dir", "prompt"}`` for the oldest stalled setup, or None."""
    from core.ddd_setup_state import resume_prompt, stalled
    found = stalled(Path(projects_dir), now)
    if not found:
        return None
    return {"brain": found[0].name, "dir": found[0], "prompt": resume_prompt(found[0].name)}


def _daemon_loop() -> Optional[asyncio.AbstractEventLoop]:
    """The daemon's running event loop, or None outside the daemon. The lifecycle manager
    binds it on the cultivation dispatcher when the daemon starts (the loop the
    thread-safe emitters reach, ``core.cultivation_dispatcher``). None as well when this
    thread IS that loop's thread: waiting on it from there would deadlock."""
    try:
        from core.cultivation_dispatcher import get_dispatcher
        loop = get_dispatcher().loop
    except Exception:  # noqa: BLE001 — no dispatcher: not inside the daemon
        return None
    if loop is None or loop.is_closed() or not loop.is_running():
        return None
    try:
        if asyncio.get_running_loop() is loop:
            return None
    except RuntimeError:
        pass  # a worker thread: no loop of its own, as expected
    return loop


# The turns started here, kept referenced until they end (a bare task can be collected).
_TURNS: "set[asyncio.Task]" = set()


async def _start_turn(prompt: str) -> Optional[str]:
    """Start the turn on the daemon's session router (on its loop) and return the new
    session's id once the turn names it. The turn then runs to completion in a task of
    its own: in process there is no HTTP stream whose close would end it."""
    from routers.chat import _get_router
    stream = _get_router().run_conversation(agent_id="default", user_message=prompt,
                                            session_id=None)  # input_origin "system"
    named: "asyncio.Future[Optional[str]]" = asyncio.get_running_loop().create_future()

    async def consume() -> None:
        try:
            async for msg in stream:
                if named.done() or not isinstance(msg, dict):
                    continue
                sid = msg.get("sessionId") or msg.get("session_id")
                if isinstance(sid, str) and sid:
                    named.set_result(sid)
        except Exception as exc:  # noqa: BLE001 — the turn failed; the job reports it
            logger.warning("brain setup resume: the turn failed: %s", exc)
        finally:
            try:
                await stream.aclose()
            finally:
                if not named.done():
                    named.set_result(None)

    task = asyncio.get_running_loop().create_task(consume(), name="brain-setup-resume-turn")
    _TURNS.add(task)
    task.add_done_callback(_TURNS.discard)
    try:
        return await asyncio.wait_for(asyncio.shield(named), SESSION_WAIT_S)
    except asyncio.TimeoutError:
        task.cancel()  # never named: end it, as the old stream close did
        return None


def start_session(prompt: str) -> Optional[str]:
    """Start a chat session in this daemon with *prompt*; its id, or None when the daemon
    did not take it (or this runs outside the daemon). Called from the scheduler's worker
    thread: the turn runs on the daemon's loop through the session router, never over the
    daemon's own HTTP API, so it is recorded as a system turn, not the person's words.
    Waits only until the session is named; the turn keeps running after."""
    loop = _daemon_loop()
    if loop is None:
        logger.warning("brain setup resume: no running daemon event loop; nothing started")
        return None
    future = asyncio.run_coroutine_threadsafe(_start_turn(prompt), loop)
    try:
        return future.result(timeout=SESSION_WAIT_S + 10)
    except concurrent.futures.TimeoutError:
        future.cancel()
        return None
    except Exception as exc:  # noqa: BLE001 — the router refused the turn
        logger.warning("brain setup resume: the session did not start: %s", exc)
        return None


def run(projects_dir: Path, now: Optional[float] = None) -> dict[str, Any]:
    """One tick: continue the oldest stalled setup, if any."""
    from core.ddd_setup_state import record_resume
    task = next_resume(projects_dir, now)
    if task is None:
        return {"status": "success", "summary": "no stalled Brain setup"}
    if _daemon_loop() is None:               # outside the daemon: not an attempt, not counted
        return {"status": "failed",
                "summary": f"{task['brain']}: not running inside the daemon; nothing started"}
    record_resume(task["dir"], now)          # counted before it starts: a failure counts too
    sid = start_session(task["prompt"])
    if sid is None:
        return {"status": "failed", "summary": f"{task['brain']}: the daemon did not start the session"}
    return {"status": "success", "summary": f"{task['brain']}: continued in session {sid}"}
