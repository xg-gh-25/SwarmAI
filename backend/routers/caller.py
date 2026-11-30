"""``POST /api/caller/claim``: the desktop app claims the person key.

The Rust shell (``desktop/src-tauri/src/lib.rs``) calls it at app start and again after the
daemon restarted, and gives the key to its main window over IPC; the webview sends it on
its writes (``desktop/src/services/callerKey.ts``). Who may claim: ``core/caller_claim.py``
(the installed app binary, outside the daemon's process tree). This is the only place the
caller credentials refuse anything in this step: a peer that is not the app gets 403 and
no key.

- 415: not a JSON request (the shell sends ``{}``; a cross-site page cannot send JSON
  without a preflight).
- 403 ``no_person``: this daemon has no person key (a Hive, where the person is the Hive
  web login; or startup has not made it yet).
- 403 ``no_peer`` / ``backend_process`` / ``backend_descendant`` / ``not_app``: the peer is
  not the app.
- 503: more than ``MAX_WAITING`` claims are being decided (each walks the machine's sockets).
- 200 ``{"key": ...}`` with ``Cache-Control: no-store``. The key is never logged.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from core import caller_claim, caller_identity, executors
from core.inbox.caller import CallerRefused

logger = logging.getLogger(__name__)

router = APIRouter()

#: Claims decided at once (each walks every socket of the machine on its pool thread).
MAX_WAITING = 4
_waiting = 0

#: The dedicated pool the peer lookup runs on (never the event loop, never a pool the chat
#: path waits on; core/executors.py).
_POOL = "caller_claim"


def _refused(reason: str) -> JSONResponse:
    return JSONResponse(status_code=403, content={"detail": "only the SwarmAI app may claim this",
                                                  "reason": reason},
                        headers={"Cache-Control": "no-store"})


@router.post("/claim")
async def claim_person_key(request: Request) -> JSONResponse:
    global _waiting
    ctype = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if ctype != "application/json":
        return JSONResponse(status_code=415, content={"detail": "send a JSON body"})
    key = caller_identity.person_key()
    if key is None:
        return _refused("no_person")
    if _waiting >= MAX_WAITING:
        return JSONResponse(status_code=503, content={"detail": "busy, retry shortly"},
                            headers={"Retry-After": "2"})
    client = (request.client.host, request.client.port) if request.client else None
    server = request.scope.get("server")
    _waiting += 1
    try:
        await executors.run_in(_POOL, caller_claim.check_claim, client,
                               tuple(server) if server else None)
    except CallerRefused as exc:
        logger.warning("caller: person key claim refused (%s)", exc.reason)
        return _refused(exc.reason)
    finally:
        _waiting -= 1
    logger.info("caller: person key handed to the app")
    return JSONResponse(content={"key": key}, headers={"Cache-Control": "no-store"})
