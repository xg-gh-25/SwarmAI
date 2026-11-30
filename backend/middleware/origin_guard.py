"""Refuse state-changing requests that a web page on another site sends (pure ASGI).

WHY THIS EXISTS
---------------
The daemon cannot tell who calls it, and CORS does not stop a request from being sent:
it only stops a page from reading the answer. A page on any site the person visits can
send a POST with no Content-Type or ``text/plain`` (no preflight), FastAPI parses such a
body as JSON, and the request runs. On a Hive the browser attaches its cached Basic
credentials to that cross-site request, so the same page can write to a Hive the person
is logged in to. A browser always sends ``Origin`` on such a request; the CLIs, the
scheduled jobs and Hive dispatch never do.

THE RULE
--------
A request whose method is not GET, HEAD or OPTIONS and that carries an ``Origin`` header
is refused with 403 unless every ``Origin`` value is allowed:

* an App origin (``allowed``, the same list CORS uses: ``core/app_origins.py``);
* on a Hive only, an origin naming the very host the request was sent to (``Host``): the
  Hive's web UI is served on the Hive's own name (CloudFront forwards the browser's Host,
  Caddy passes it on), and ``HIVE_DOMAIN`` is not set there. A page cannot set ``Host``.
  Off a Hive that host is the daemon itself, whose pages an agent writes, so it is not
  allowed. On a Hive, a route that serves an agent-written page on the Hive's own origin
  must sandbox it (CSP ``sandbox``: the raw file route, the eval reports), so the page
  sends ``Origin: null``.

``Origin: null`` (sandboxed frames such as the Canvas HTML preview, ``file://`` pages,
cross-origin redirects) is never allowed, even when configured. ``*`` is not a wildcard
here. No ``Origin`` passes. GET / HEAD / OPTIONS pass, so the CORS preflight still works;
reads are a later step.

DESIGN NOTES
------------
* **Pure ASGI, not ``BaseHTTPMiddleware``**: the base class buffers ``StreamingResponse``
  and would break the SSE routes (``middleware/hive_auth.py`` header).
* **Active in every mode**, unlike ``LoopbackHostMiddleware``, which passes everything on
  a Hive. ``SWARMAI_MODE`` is read per request, like that middleware.
* **Outside CORS and Hive auth** (``backend/main.py``): a forged request is refused before
  any credential is looked at or any route runs. The 403 carries no CORS headers: the
  page that sent it is not allowed to read it.
* WebSocket handshakes are GET and pass (a later step, with GET).
"""

from __future__ import annotations

import logging
import os
from typing import Iterable

from starlette.types import ASGIApp, Receive, Scope, Send

logger = logging.getLogger(__name__)

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_BODY = b'{"detail":"Cross-site request refused.","code":"FOREIGN_ORIGIN"}'


def _norm(origin: str) -> str:
    return origin.strip().rstrip("/").lower()


def _same_host(origin: str, host: "str | None") -> bool:
    """True when *origin* is ``http(s)://<host>`` for the request's own Host."""
    if not host:
        return False
    scheme, sep, authority = origin.partition("://")
    return bool(sep) and scheme in ("http", "https") and authority == host.strip().lower()


class OriginGuardMiddleware:
    """403 for an unsafe-method request whose Origin is foreign or ``null`` (module docstring)."""

    def __init__(self, app: ASGIApp, allowed: Iterable[str] = ()) -> None:
        self.app = app
        # compared literally: "*" matches only an Origin that is "*", which no browser sends
        self._allowed = frozenset(_norm(o) for o in allowed)

    def _allowed_origin(self, origin: str, host: "str | None") -> bool:
        if origin == "null":
            return False
        if origin in self._allowed:
            return True
        return os.environ.get("SWARMAI_MODE") == "hive" and _same_host(origin, host)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method", "GET").upper() in SAFE_METHODS:
            await self.app(scope, receive, send)
            return
        origins: list[str] = []
        host = None
        for key, value in scope.get("headers") or []:
            if key == b"origin":
                origins.append(_norm(value.decode("latin-1")))
            elif key == b"host":
                host = value.decode("latin-1")
        if all(self._allowed_origin(o, host) for o in origins):
            await self.app(scope, receive, send)
            return
        logger.warning("origin_guard.refused origin=%r method=%s path=%s",
                       ",".join(origins)[:200], scope.get("method"), scope.get("path", ""))
        await send({"type": "http.response.start", "status": 403,
                    "headers": [(b"content-type", b"application/json"),
                                (b"content-length", str(len(_BODY)).encode())]})
        await send({"type": "http.response.body", "body": _BODY})
