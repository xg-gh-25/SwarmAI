"""Identify every request's caller and refuse a write that has none (pure ASGI).

For each HTTP and WebSocket request this middleware resolves a :class:`Caller`
(``core/caller_identity.py``) and puts it in the scope state, so a route reads it as
``request.state.caller``:

1. an ``X-Swarm-Caller-Key`` this daemon issued -> ``person`` / ``agent:<session>`` /
   ``job:<id>``;
2. else, on a Hive, the class of the Basic user ``HiveAuthMiddleware`` verified
   (``hive_caller`` in the scope state: ``hive`` for the Host's key, ``person`` for a
   person's web login);
3. else ``none``. A key this daemon did not issue is ``none`` too, counted as ``bad_key``.

It answers a request itself in two cases, before any route runs (and before a body is read):

- **401**: an unsafe-method request (POST / PUT / PATCH / DELETE) whose caller is ``none``,
  on any path but the two that are legitimate without a key: ``POST /api/caller/claim``
  (how the app gets the person key) and the Bedrock thinking gateway ``/bedrock-gw/...``
  (the Claude CLI calls it and cannot add a header; it checks each request's SigV4
  signature itself). Reads need no credential: a cross-site page cannot read an answer
  (CORS) and the Host checks stop DNS rebinding.
- **403**: a restricted agent (a non-owner channel session) on the owner's Swarm Out, Hive
  or AWS-account routes, whatever the method: dispatching sends the owner's code out and
  spends their money, and the runs list shows their dispatches.

Everything else goes on, and every request is counted (``core/caller_log.py``: per route
template, method and caller kind, no key material). Decisions only the person makes are
checked where they are made (``core.caller_identity.require_person``), not here.

DESIGN NOTES
------------
* **Pure ASGI, not ``BaseHTTPMiddleware``**: the base class buffers ``StreamingResponse``
  and would break the SSE routes (``middleware/hive_auth.py`` header).
* **Inside ``HiveAuthMiddleware``** (``backend/main.py`` adds it first, so it is the
  innermost of the four): on a Hive it sees only verified requests and their login class.
* **Hot path**: one HMAC over the presented key and one dict lookup on the way in, one
  dict increment on the way out; no I/O on the event loop (the counts are written by a
  lifespan task on the ``io`` pool). Measured in ``tests/test_caller_identity.py``. The
  refusals add a method comparison and, for a restricted agent only, a prefix check.
* The route template comes from ``scope["route"]``, which FastAPI's router writes into the
  same scope dict while routing, so it is read after the inner app returns.
"""
from __future__ import annotations

import json
import logging

from starlette.types import ASGIApp, Receive, Scope, Send

from core import caller_identity
from core.caller_identity import Caller
from core.caller_log import UNMATCHED, caller_log

logger = logging.getLogger(__name__)

#: Scope-state key HiveAuthMiddleware writes the verified login's caller kind under.
HIVE_CALLER_STATE = "hive_caller"

#: methods that change something: refused without a credential
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
#: the paths a write may reach with no credential (docs/design/2026-11-30-caller-inventory.md
#: section e): the claim that hands the app its key, and the Bedrock thinking gateway
#: (SigV4-signed by the Claude CLI, which cannot send a header of ours)
OPEN_WRITE_PATHS = frozenset({"/api/caller/claim"})
OPEN_WRITE_PREFIXES = ("/bedrock-gw/",)
#: the owner's routes a restricted (non-owner channel) agent never reaches, any method
OWNER_ONLY_PREFIXES = ("/api/swarm-out", "/api/hive", "/api/aws-account", "/api/system/auth-method",
                       "/api/human-settings")


def _under(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix.rstrip("/") + "/")


def refusal(method: str, path: str, caller: Caller) -> "tuple[int, str] | None":
    """``(status, detail)`` when this middleware answers the request itself, else None."""
    if caller.kind == "none" and method in UNSAFE_METHODS and path not in OPEN_WRITE_PATHS \
            and not path.startswith(OPEN_WRITE_PREFIXES):
        return 401, ("This request changes something and carries no caller credential "
                     f"({caller_identity.HEADER}). SwarmAI's CLIs send it from "
                     f"{caller_identity.ENV}; the desktop app sends its own.")
    if caller.restricted and any(_under(path, p) for p in OWNER_ONLY_PREFIXES):
        return 403, ("Swarm Out, the Hives, the AWS account and the person's settings are only "
                     "available to the owner")
    return None


async def _answer(send: Send, status: int, detail: str) -> None:
    body = json.dumps({"detail": detail}).encode("utf-8")
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode("ascii"))]})
    await send({"type": "http.response.body", "body": body})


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
    """Set ``scope["state"]["caller"]`` and count it; answer :func:`refusal`'s requests
    itself, pass every other request on unchanged."""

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
        method = scope.get("method", "GET") if kind == "http" else "WS"
        refused = refusal(method, str(scope.get("path") or ""), caller)
        if refused is not None:
            try:
                caller_log.count(method, UNMATCHED, caller.kind, bad_key)
            except Exception:  # noqa: BLE001 — counting never fails a request
                logger.debug("caller identity: count failed", exc_info=True)
            if kind == "websocket":
                # a restricted agent's WebSocket to an owner route: closed before it opens
                await send({"type": "websocket.close", "code": 1008})
            else:
                await _answer(send, *refused)
            return
        try:
            await self.app(scope, receive, send)
        finally:
            try:
                caller_log.count(method, _route_of(scope), caller.kind, bad_key)
            except Exception:  # noqa: BLE001 — counting never fails a request
                logger.debug("caller identity: count failed", exc_info=True)
