"""Identify every request's caller (pure ASGI). Step 1 of the trust boundary: log only.

For each HTTP and WebSocket request this middleware resolves a :class:`Caller`
(``core/caller_identity.py``) and puts it in the scope state, so a route reads it as
``request.state.caller``:

1. an ``X-Swarm-Caller-Key`` this daemon issued -> ``person`` / ``agent:<session>`` /
   ``job:<id>``;
2. else, on a Hive, the class of the Basic user ``HiveAuthMiddleware`` verified
   (``hive_caller`` in the scope state: ``hive`` for the Host's key, ``person`` for a
   person's web login);
3. else ``none``. A key this daemon did not issue is ``none`` too, counted as ``bad_key``.

It NEVER answers a request itself and never refuses one: enforcement is a later step,
which reads the counts this middleware keeps (``core/caller_log.py``: per route template,
method and caller kind, no key material) to see who calls what before blocking anything.

DESIGN NOTES
------------
* **Pure ASGI, not ``BaseHTTPMiddleware``**: the base class buffers ``StreamingResponse``
  and would break the SSE routes (``middleware/hive_auth.py`` header).
* **Inside ``HiveAuthMiddleware``** (``backend/main.py`` adds it first, so it is the
  innermost of the four): on a Hive it sees only verified requests and their login class.
* **Hot path**: one HMAC over the presented key and one dict lookup on the way in, one
  dict increment on the way out; no I/O on the event loop (the counts are written by a
  lifespan task on the ``io`` pool). Measured in ``tests/test_caller_identity.py``.
* The route template comes from ``scope["route"]``, which FastAPI's router writes into the
  same scope dict while routing, so it is read after the inner app returns.
"""
from __future__ import annotations

import logging

from starlette.types import ASGIApp, Receive, Scope, Send

from core import caller_identity
from core.caller_identity import Caller
from core.caller_log import UNMATCHED, caller_log

logger = logging.getLogger(__name__)

#: Scope-state key HiveAuthMiddleware writes the verified login's caller kind under.
HIVE_CALLER_STATE = "hive_caller"


def _presented_key(scope: Scope) -> "bytes | None":
    for name, value in scope.get("headers", []):
        if name == caller_identity.HEADER_BYTES:
            return value
    return None


def resolve_scope(scope: Scope) -> tuple[Caller, bool]:
    """(the caller, whether a key was presented that this daemon did not issue)."""
    presented = _presented_key(scope)
    if presented:
        caller = caller_identity.resolve(presented)
        if caller is not None:
            return caller, False
    state = scope.get("state") or {}
    hive_kind = state.get(HIVE_CALLER_STATE) if isinstance(state, dict) else None
    if hive_kind == "hive":
        return caller_identity.HIVE, bool(presented)
    if hive_kind == "person":
        return caller_identity.PERSON, bool(presented)
    return caller_identity.NONE, bool(presented)


def _route_of(scope: Scope) -> str:
    route = scope.get("route")
    path = getattr(route, "path", None)
    return path if isinstance(path, str) and path else UNMATCHED


class CallerIdentityMiddleware:
    """Set ``scope["state"]["caller"]`` and count it; pass every request on unchanged."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        kind = scope.get("type")
        if kind not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        try:
            caller, bad_key = resolve_scope(scope)
        except Exception:  # noqa: BLE001 — identification never stops a request
            logger.debug("caller identity: resolve failed", exc_info=True)
            caller, bad_key = caller_identity.NONE, False
        # the same dict Starlette's request.state reads (and lifespan state lives in)
        scope.setdefault("state", {})["caller"] = caller
        try:
            await self.app(scope, receive, send)
        finally:
            try:
                method = scope.get("method", "GET") if kind == "http" else "WS"
                caller_log.count(method, _route_of(scope), caller.kind, bad_key)
            except Exception:  # noqa: BLE001 — counting never fails a request
                logger.debug("caller identity: count failed", exc_info=True)
