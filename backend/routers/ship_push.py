"""SHIP (core/ship_engine; design docs/design/2026-12-01-ship-loop.md §5): the person's
grant, and an owner's hold, release and ``ship now``.

    GET  /api/ship/status?repo=<path>   → the grant, the CI reader command, the scanners
                                         check, the last pass, the unshipped landings
                                         (person or agent session)
    PUT  /api/ship/grant                {repo, ship: auto|off, url}  the person only (403);
                                         url: the ship_url the person was shown, required
                                         for auto (409 without it, or when origin is
                                         another by then)
    PUT  /api/ship/ci-command           {repo, command: str|null} the person only (403)
    PUT  /api/ship/delivery             {repo, method: push|command, deliver_command,
                                         readback_command}        the person only (403)
    POST /api/ship/now                  {repo}                   person or agent session
    POST /api/ship/hold                 {repo, landing, why}     the landing's owner or the person
    POST /api/ship/release              {repo, landing}          the session that holds it or the person
    POST /api/ship/release/person       {repo, landing}          the person only (403): the hold's
                                                                 Needs You card
    POST /api/ship/delivered            {repo, landings: [id], review?, undo?}  the landings'
                                                                 owner session or the person:
                                                                 it delivered them itself, or
                                                                 (undo) withdraws that record
                                                                 (ship_engine ``owner_delivered``)
    POST /api/ship/close                {repo, landing, commits: [sha]}  the person or an agent
                                                                 session: a landing that left the
                                                                 branch reached origin as these
                                                                 commits (ship_engine ``owner_close``)

``repo`` is any checkout or worktree of a bound repository (the same origin). The grant
and the CI reader command (the command core/ship_ci reads each pushed sha with; a
``[ship] ci`` command is never run) are the person's decisions
(``caller_identity.require_person``, checked before anything is read); status adds
``ci_command`` (the stored command or null), ``delivery`` (how landings leave: ``push``,
``command`` with its two commands, or ``invalid`` and why: core/ship_policy ``delivery``;
the commands are the person's setting, never a repository's), ``delivery_source``
(``person`` / ``toolkit`` / ``default``: ship_policy ``delivery_source``) and
``delivery_toolkit`` (a toolkit profile delivers it by command, so clearing the person's
own delivery hands it back to the toolkit), ``scanners`` (``{ok, missing: [names]}``:
whether the programs the repository's scans name can start on this daemon) and ``pass``
(``{queued, running_since, last_ended, last_error, last_explicit}``: the passes in this
daemon, ship_engine ``_PASSES``); status runs on the ``nav`` pool, so it answers while a
pass runs; a job, the system or a non-owner channel session is
refused the rest. A fix of a red CI line is recorded with ``swarm_out ship fixed``
(routers/ship.py, core/ship_ci), which writes the ledger field floor 5 reads. Every write runs on the ``ship_ledger`` pool, one at a time with the
refresh loop's passes, so a hold never lands in the middle of a pass. A ``ship_engine``
refusal is 409 with its message; an unknown repository or landing is 404.

The CLI is ``SwarmAI-Agent ship ...`` (core/ship_cli.py). Part E of the design draws the
grant's question and the hold's Needs You card on top of these routes.
"""
from __future__ import annotations

import logging
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from core import caller_identity, executors, ship_engine, ship_ledger, ship_policy

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ship", tags=["ship"])


class RepoBody(BaseModel):
    repo: str = Field(min_length=1, max_length=4096)


class GrantBody(RepoBody):
    ship: Literal["auto", "off"]
    # the URL the person was shown (human settings' ``ship_url``): an auto grant for an
    # origin that changed since is refused (core/ship_policy ``set_grant``)
    url: Optional[str] = Field(default=None, max_length=4096)


class LandingBody(RepoBody):
    landing: str = Field(min_length=1, max_length=64)


class CiCommandBody(RepoBody):
    # required, and null clears it; blank clears it too (core/ship_policy)
    command: Optional[str] = Field(max_length=ship_policy.MAX_CI_COMMAND)


class DeliveryBody(RepoBody):
    # "default" clears the person's setting: the internal toolkit's delivery applies again
    # where a code host profile declares one, else push (core/ship_policy CLEAR_DELIVERY)
    method: Literal["push", "command", "default"]
    # both required for command; ignored (and cleared) for push (core/ship_policy)
    deliver_command: Optional[str] = Field(default=None, max_length=ship_policy.MAX_CI_COMMAND)
    readback_command: Optional[str] = Field(default=None, max_length=ship_policy.MAX_CI_COMMAND)


class DeliveredBody(RepoBody):
    landings: list[str] = Field(min_length=1, max_length=ship_engine.MAX_HAND_LANDINGS)
    review: Optional[str] = Field(default=None, max_length=200)
    # withdraw the hand-delivery marks instead (a mistaken record, an abandoned review)
    undo: bool = False


class CloseBody(LandingBody):
    # the origin commits the landing's change reached origin as
    commits: list[str] = Field(min_length=1, max_length=ship_engine.MAX_CLOSE_COMMITS)


class HoldBody(LandingBody):
    why: str = Field(min_length=1, max_length=ship_ledger.MAX_WHY_CHARS)


async def _run(fn, *args, pool: str = "ship_ledger"):
    # a client that stops waiting does not cancel the call, even one still queued for the
    # pool's one thread (uvicorn does not cancel a handler on disconnect; proven by
    # tests/test_ship_engine.py test_cli_ship_now_timeout_leaves_the_daemon_pass_running)
    try:
        return await executors.run_in(pool, fn, *args)
    except caller_identity.CallerRefused:
        raise
    except ship_engine.ShipError as exc:
        msg = str(exc)
        status = 404 if ("not a repository bound" in msg or msg.startswith("no landing")) else 409
        raise HTTPException(status_code=status, detail=msg)
    except (ship_ledger.LedgerError, ship_policy.PolicyError) as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.get("/status")
async def ship_status(request: Request, repo: Optional[str] = None):
    # the landings' owners and the hold questions: the person's or an agent session's
    ship_engine._person_or_agent(caller_identity.of_request(request), "ship status")
    if not repo:
        raise HTTPException(status_code=422, detail="repo is required")
    return await _run(ship_engine.status, repo, pool="nav")


def _push_to_hives() -> None:
    """The person's change reaches their SSH machine Hives now, not at the next dispatch
    (core/host_sync ``push_all``: pushed to each that reaches the private network)."""
    from core import host_sync
    host_sync.push_all_soon()


@router.put("/grant")
async def ship_grant(body: GrantBody, request: Request):
    caller = caller_identity.of_request(request)
    caller_identity.require_person(caller, "granting automatic pushes")
    out = await _run(ship_engine.set_grant, caller, body.repo, body.ship, body.url)
    _push_to_hives()
    return out


@router.put("/ci-command")
async def ship_ci_command(body: CiCommandBody, request: Request):
    caller = caller_identity.of_request(request)
    caller_identity.require_person(caller, "setting a repository's CI reader command")
    out = await _run(ship_engine.set_ci_command, caller, body.repo, body.command)
    _push_to_hives()
    return out


@router.put("/delivery")
async def ship_delivery(body: DeliveryBody, request: Request):
    caller = caller_identity.of_request(request)
    caller_identity.require_person(caller, "setting how a repository's landings are delivered")
    out = await _run(ship_engine.set_delivery, caller, body.repo, body.method,
                     body.deliver_command, body.readback_command)
    _push_to_hives()
    return out


@router.post("/now")
async def ship_now(body: RepoBody, request: Request):
    caller = caller_identity.of_request(request)
    # counted as waiting before it queues (``ship status`` shows it), on the nav pool so a
    # request never waits behind a running pass to be counted
    queued = await _run(ship_engine.queue_now, caller, body.repo, pool="nav")
    return await _run(ship_engine.ship_now, caller, body.repo, queued)


@router.post("/hold")
async def ship_hold(body: HoldBody, request: Request):
    return await _run(ship_engine.owner_hold, caller_identity.of_request(request), body.repo,
                      body.landing, body.why)


@router.post("/release")
async def ship_release(body: LandingBody, request: Request):
    return await _run(ship_engine.owner_release, caller_identity.of_request(request), body.repo,
                      body.landing)



@router.post("/delivered")
async def ship_delivered(body: DeliveredBody, request: Request):
    """The owner session (or the person) delivered these landings itself: SHIP never
    delivers them again."""
    return await _run(ship_engine.owner_delivered, caller_identity.of_request(request), body.repo,
                      body.landings, body.review, body.undo)


@router.post("/close")
async def ship_close(body: CloseBody, request: Request):
    """A landing whose commits left the branch reached origin as these commits, in an edited
    form SHIP's own check cannot match: its record closes (nothing is sent)."""
    return await _run(ship_engine.owner_close, caller_identity.of_request(request), body.repo,
                      body.landing, body.commits)


@router.post("/release/person")
async def ship_release_by_person(body: LandingBody, request: Request):
    """The person lets a held landing be pushed, from the hold's Needs You card. The
    person's only (``require_person``, before anything is read); ``/release`` stays the
    route the holding session's CLI uses."""
    caller = caller_identity.of_request(request)
    caller_identity.require_person(caller, "releasing a held landing")
    return await _run(ship_engine.owner_release, caller, body.repo, body.landing)
