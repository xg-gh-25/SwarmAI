"""Ship loop routes: the owner's commands on a red CI line (core/ship_ci; design
docs/design/2026-12-01-ship-loop.md §4.3, §5.2 floor 6). On the Host, and on the person's
private SSH machine Hive that holds their grants synced from the Host (core/host_sync;
design docs/design/2026-12-18-ssh-hive-parity.md D4); refused (403) on any other Hive.

Mounted at ``/api/swarm-out/ship``; the Swarm Out CLI calls them (``swarm_out ship
status|rerun|fixed|reverted``). Who acts is the caller credential's
(``request.state.caller``, core/caller_identity), as for every Swarm Out command: the
person, or the agent of the session in its key. A job, a non-owner channel session or a
request without a key is refused here; core/ship_ci then refuses an agent that neither owns
a landing in the red's range nor is its steward (403). Every route's work runs on the
``ship_io`` pool, never on the event loop or a pool the chat path waits on. Errors the
caller can act on come back as 400/403 with core/ship_ci's safe message; anything else is a
generic 500.
"""
from __future__ import annotations

import functools
import logging
import os
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import caller_identity
from core.caller_policy import ops_guard

logger = logging.getLogger(__name__)
# who may call each route: core/swarm_out_ops (ship.*), checked from the caller credential
router = APIRouter(dependencies=[Depends(ops_guard)])


class RerunBody(BaseModel):
    red: str = Field(min_length=7, max_length=64)
    repo: Optional[str] = Field(default=None, max_length=1000)
    why: Optional[str] = Field(default=None, max_length=1000)


class FixedBody(BaseModel):
    # a red commit's sha (at least 7 digits, core/ship_ci checks), or the run id of a watched
    # workflow's red, which needs no landing
    red: str = Field(min_length=1, max_length=64)
    landing: Optional[str] = Field(default=None, min_length=1, max_length=40)
    why: str = Field(min_length=1, max_length=1000)
    repo: Optional[str] = Field(default=None, max_length=1000)


class RevertedBody(BaseModel):
    red: str = Field(min_length=7, max_length=64)
    commit: str = Field(min_length=7, max_length=64)
    why: str = Field(min_length=1, max_length=1000)
    repo: Optional[str] = Field(default=None, max_length=1000)


def _who(request: Request) -> "tuple[Optional[str], bool]":
    """(the agent's app session id, whether the caller is the person)."""
    if os.environ.get("SWARMAI_MODE") == "hive":
        # the person's private SSH machine Hive delivers under the grants synced from the
        # Host (core/host_sync, core/ship_policy); every other Hive ships nothing
        from core import host_sync
        if not host_sync.active():
            raise HTTPException(status_code=403, detail=(
                "the ship loop runs on the Host, or on the person's own SSH machine Hive "
                "that holds their grants; not on this Hive"))
    caller = caller_identity.of_request(request)
    if caller_identity.speaks_for_person(caller):
        return None, True
    if caller.kind == "agent" and caller.id and not caller.restricted:
        return caller.id, False
    raise HTTPException(status_code=403, detail=(
        "ship commands are given by the agent of a session that owns the red or is its steward, "
        "or by the person"))


async def _run(fn, *args: Any, **kwargs: Any) -> Any:
    from core import executors, ship_ci, ship_ledger
    try:
        return await executors.run_in("ship_io", functools.partial(fn, *args, **kwargs))
    except ship_ci.ShipRefused as e:
        raise HTTPException(status_code=403, detail=str(e))
    except (ship_ci.ShipError, ship_ledger.LedgerError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception:
        logger.exception("ship route failed")
        raise HTTPException(status_code=500, detail="the ship command failed")


@router.get("/status")
async def ship_status(request: Request, repo: Optional[str] = None):
    """The bound repos' ledgers, open reds and what the caller may do (core/ship_ci.status)."""
    from core import ship_ci
    session, person = _who(request)
    if repo is not None and len(repo) > 1000:
        raise HTTPException(status_code=400, detail="repo path too long")
    return await _run(ship_ci.status, repo, session=session, person=person)


@router.post("/rerun")
async def ship_rerun(request: Request, body: RerunBody):
    """Rerun a red's failed jobs once (``gh run rerun <id> --failed``)."""
    from core import ship_ci
    session, person = _who(request)
    return await _run(ship_ci.rerun, body.red, session=session, person=person, why=body.why,
                      repo=body.repo)


@router.post("/fixed")
async def ship_fixed(request: Request, body: FixedBody):
    """Record that a landing is a red's fix (one fix round per red landing it counts on), or
    close a watched workflow's red run: a fix landed, or none is needed."""
    from core import ship_ci
    session, person = _who(request)
    return await _run(ship_ci.fixed, body.red, body.landing, session=session, person=person,
                      why=body.why, repo=body.repo)


@router.post("/reverted")
async def ship_reverted(request: Request, body: RevertedBody):
    """Record a revert commit of a red."""
    from core import ship_ci
    session, person = _who(request)
    return await _run(ship_ci.reverted, body.red, body.commit, session=session, person=person,
                      why=body.why, repo=body.repo)
