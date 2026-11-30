"""Test helpers for routes that read ``request.state.caller`` (core/caller_identity.py).

``with_caller(app, caller)``: *app* with the caller every request carries (what
``CallerIdentityMiddleware`` would have put there) and the 403 handler for
``CallerRefused`` (``middleware/error_handler.caller_refused_handler``). Use it for a router
mounted on a bare FastAPI app; a test of the full ``main.app`` sends a real key instead
(``caller_identity.start_person()`` / ``agent_key(sid)`` in ``X-Swarm-Caller-Key``).
"""
from __future__ import annotations

from core.caller_identity import NONE, PERSON, SYSTEM, Caller, CallerRefused  # noqa: F401


class _SetCaller:
    def __init__(self, app, holder: dict) -> None:
        self.app = app
        self.holder = holder

    async def __call__(self, scope, receive, send):
        if scope.get("type") in ("http", "websocket"):
            scope.setdefault("state", {})["caller"] = self.holder["caller"]
        await self.app(scope, receive, send)


def with_caller(app, caller: Caller = PERSON):
    """Install the caller middleware and the 403 handler on *app*; returns a dict whose
    ``"caller"`` a test may change between requests."""
    from middleware.error_handler import caller_refused_handler
    holder = {"caller": caller}
    app.add_middleware(_SetCaller, holder=holder)
    app.add_exception_handler(CallerRefused, caller_refused_handler)
    return holder


AGENT = Caller("agent", "sess-test-agent")
JOB = Caller("job", "job-test")
#: every caller that is not the person, for parametrised refusals
NOT_PERSON = (AGENT, JOB, SYSTEM, NONE)
