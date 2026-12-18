"""Computer use routes (design 2026-12-18-computer-use §3.1, §3.6).

- ``POST /api/computer/stop`` ``{session_id?}`` — the person's Stop (the desktop's stop
  key and the overlay's Stop button): the running action returns "stopped" at once, the
  foreground lease ends (the person's app comes back, ``computer_lease`` ``ended`` is
  emitted) and the session's input tools stay refused until the person's next message.
  Without ``session_id``: the session holding the lease. Needs a caller credential (the
  caller-identity middleware refuses a write without one, 401): the person stops any
  session, an agent only its own (403 otherwise).
- ``POST /api/computer/install`` — the person's install from Capabilities: the pinned
  peekaboo is downloaded and checked (``core.computer_use.backends.peekaboo.ensure``), then
  the Screen Recording and Accessibility panes of System Settings are opened so the person
  can grant them. macOS desktop only (409 elsewhere). Installing turns nothing on: the
  person's switch is set where the entry is turned on (``routers/mcp.py``).
- ``GET /api/computer/status`` — whether this machine can run it, whether it is installed,
  and (for the person, or the session holding it) who holds the lease.
"""
from __future__ import annotations

import logging
import subprocess
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from core import caller_identity, executors

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/computer", tags=["computer"])

#: the System Settings panes computer use needs (Privacy & Security), opened by ``open``
SETTINGS_PANES = (
    ("screen_recording", "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"),
    ("accessibility", "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"),
)


class StopRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: Optional[str] = Field(default=None, max_length=200)


@router.post("/stop")
async def stop_computer_use(request: Request, body: Optional[StopRequest] = None) -> dict:
    """End the current lease and every running computer-use call of the session."""
    caller = caller_identity.of_request(request)
    sid = body.session_id if body is not None else None
    if not caller_identity.speaks_for_person(caller):
        if caller.kind != "agent" or not caller.id or (sid is not None and sid != caller.id):
            raise HTTPException(status_code=403,
                                detail="Only the person, or the session itself, can stop its computer use")
        sid = caller.id
    from core import computer_use
    stopped = await computer_use.user_stop(sid)
    return {"stopped": stopped is not None, "session_id": stopped}


def _open_panes() -> list[str]:
    opened = []
    for name, url in SETTINGS_PANES:
        try:
            subprocess.run(["/usr/bin/open", url], check=True, timeout=20,  # noqa: S603 — constant argv # lifetime: /usr/bin/open hands the URL to the system and exits
                           capture_output=True)
            opened.append(name)
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("computer_use: could not open the %s pane: %s", name, exc)
    return opened


@router.post("/install")
async def install_computer_use(request: Request) -> dict:
    """Install the pinned peekaboo and open the permission panes (the person only)."""
    caller_identity.require_person(caller_identity.of_request(request), "installing computer use")
    from core import computer_use
    if not computer_use.available_here():
        raise HTTPException(status_code=409, detail="Computer use is not available on your system")
    from core.computer_use.backends.peekaboo import VERSION, ComputerUseUnavailable, ensure
    try:
        await executors.run_in("subprocess", ensure)
    except ComputerUseUnavailable as exc:
        logger.warning("computer_use: install failed: %s", exc)
        raise HTTPException(status_code=502, detail="Computer use could not be installed; check the network and try again") from exc
    opened = await executors.run_in("subprocess", _open_panes)
    return {"installed": True, "version": VERSION, "opened": opened}


@router.get("/status")
async def computer_use_status(request: Request) -> dict:
    """Whether computer use runs here and is installed; the lease (which app, which
    session) only for the person or the session that holds it."""
    from core import computer_use
    from core.computer_use.backends.peekaboo import VERSION, installed
    caller = caller_identity.of_request(request)
    holder = computer_use.lease_holder()
    if holder is not None and not caller_identity.speaks_for_person(caller) \
            and not (caller.kind == "agent" and caller.id == holder.session_id):
        holder = None
    is_installed = await executors.run_in("io", installed)
    return {
        "available": computer_use.available_here(),
        "installed": is_installed is not None,
        "version": VERSION,
        "lease": ({"app": holder.app, "session_id": holder.session_id} if holder else None),
    }
