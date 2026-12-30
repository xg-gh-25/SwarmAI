"""The review Bots' own routes, beside those every Bot has (``routers/bots.py``).

- ``GET /api/bots/review-sources``: each code-review source, whether it is set up here and its last health
  report, never an option or a secret. ``PUT /api/bots/review-sources/crux``: the internal review
  system's alias and host, and whether the person's own changes are read too (``own_changes``),
  saved by ``crux.set_alias`` only after one queue read with them works; a refused value or a
  failed read is 422 with the reason. Each save is logged, and so is its refusal, so a save that never arrived can be told
  from one that was refused.
- ``GET /api/bots/{id}/reviews?days=7``: the reviewed changes with their state as the Bot runtime keeps it
  fresh in the background with the person's own logins (``bot_plugins.review.review_live``), never read from the source
  when the page opens; the advice and the person's choices (``bot_plugins.review.review_table``). Only the person's: 403
  for anyone else.
- ``POST /api/bots/{id}/reviews/refresh``: read the reviewed changes' state now, in the background: it returns
  at once. ``POST /api/bots/{id}/reviews/choice``: the person's choice about one problem of the page.
- ``PUT /api/bots/{id}/publish``: whether the Bot publishes its comments once a review is done or leaves them as
  drafts (the choice ``publish``, ``core.bots.store.chosen``); 409 for a draft or a Bot that reviews nothing.

Every change is the person's decision (``core.caller_identity.require_person``: 403 for anyone else). Every
file read and write runs on the ``nav`` pool.

Public: ``router``, ``ready``, ``waiting``.
"""
from __future__ import annotations

import logging
from typing import Literal, Mapping, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, StrictBool

from bot_plugins.review import sources as review_inputs
from routers.bots import _bot_or_404, _nav, _the_person, _workspace

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/bots", tags=["bots"])


class PublishIn(BaseModel):
    publish: StrictBool


class ReviewChoiceIn(BaseModel):
    #: the item id the table gave (``bot_plugins.review.review_table``, choices)
    item: str = Field(..., min_length=1, max_length=400)
    choice: Literal["no_follow", "handed", "fixed", "not_fixed"]


class CruxSourceIn(BaseModel):
    #: checked by ``crux.set_alias`` (its own shapes); the bounds only keep a body small
    alias: str = Field(..., max_length=200)
    host: str = Field(..., max_length=300)
    #: also read the person's own queue page (``crux`` module docstring, Queue); off
    #: until the person turns it on, and a body without it keeps the saved choice
    own_changes: Optional[bool] = None


def _review_sources() -> list[dict]:
    """Each registered review source, whether it is set up here and its last health
    report (``inputs.health``: whether it could be read, the fix and why), and for the
    crux source whether it reads the person's own changes too (``own_changes``, so the
    page's checkbox starts as saved). No other option, no alias, no host, no secret.
    Blocking (a source's ``configured`` may look at the disk)."""
    from core.bots import inputs
    from bot_plugins.review.review_sources.crux import CruxReviewSource
    reports = {h["source"]: h for h in inputs.health() if h["kind"] == review_inputs.CODE_REVIEW}
    out = []
    for source, adapter in sorted(review_inputs.review_sources().items()):
        report = reports.get(source)
        row = {"source": source, "configured": inputs.source_configured(adapter),
               "health": {k: report[k] for k in ("ok", "fix", "why", "at")} if report else None}
        if isinstance(adapter, CruxReviewSource):
            row["own_changes"] = adapter.own_changes
        out.append(row)
    return out


@router.get("/review-sources")
async def list_review_sources_route() -> list[dict]:
    """The code-review sources for a review Bot's settings and the Add page (design 2026-12-08-bots-review §4)."""
    return await _nav(_review_sources)


@router.put("/review-sources/crux")
async def put_crux_review_source(body: CruxSourceIn, request: Request) -> dict:
    """The person sets the internal review system's alias and host, and whether their own
    changes are read too (design 2026-12-08-bots-review §4): ``crux.set_alias`` saves them
    only after one read of the queue with them succeeds (both pages when ``own_changes``
    is on), and the live source takes them at once. A refused value or a read
    that fails is 422 with the reason; nothing is saved then."""
    _the_person(request, "setting up the code-review source")
    from bot_plugins.review import settings
    try:
        options = await settings.set_crux_source(body.alias, body.host, body.own_changes)
    except Exception as exc:  # noqa: BLE001 — any failure is a refusal the page says, never a 500
        logger.info("bots: the crux set-up was refused (%s: %s)", type(exc).__name__, exc,
                    exc_info=not isinstance(exc, (ValueError, PermissionError, RuntimeError)))
        raise HTTPException(status_code=422, detail={"code": "not_saved",
                                                     "message": settings.crux_refusal(exc)})
    logger.info("bots: the crux source was saved on the page (own_changes %s)",
                options.get("own_changes") is True)
    return {"alias": options["alias"], "host": options["host"],
            "own_changes": options.get("own_changes") is True, "configured": True}


def _review_table(bot_id: str, days: int, *, why: bool = True) -> dict:
    """*why*: with the reason of each change the Bot did not review; a count needs none."""
    from bot_plugins.review import review_live, review_table
    from core.bots import ledger, store
    bot: dict = {}
    if why:
        from core.bots.definition import load_bot
        from core.bots.runner import WORKING, bot_status, tries_since_of
        ws = _workspace()
        defn, accepted = load_bot(ws, bot_id), store.get_accepted(bot_id)
        status, scope = bot_status(ws, bot_id, defn), accepted.get("review_scope")
        bot = {"scope": scope if isinstance(scope, list) else None, "every": review_live.every_since(bot_id),
               "since": tries_since_of(bot_id, accepted), "stable_after_s": defn.review.stable_after_s,
               "working": status.state == WORKING, "stops": review_table.stops_of(status)}
    return review_table.rows(ledger.read_ledger(bot_id), review_live.load(bot_id), days=days,
                             stale_s=review_live.stale_after_s(), late_s=review_live.late_after_s(),
                             bot=bot, queues=review_live.queues(bot_id))


@router.get("/{bot_id}/reviews")
async def reviewed_changes(bot_id: str, request: Request, days: int = 7) -> dict:
    """A review Bot's page (``bot_plugins.review.review_table``): one row per change of the last
    *days* days (1-30), reviewed or in the person's review queue, as the Bot runtime last
    read it (``bot_plugins.review.review_live``: kept fresh in the background; this read never calls
    a review site), with what waits, the advice computed by rule and the person's choices.
    ``refreshing``: a refresh of the store runs now. Only the person: it was read with the
    person's own review-system logins."""
    _the_person(request, "reading a Bot's reviewed changes")
    await _nav(_bot_or_404, bot_id)
    from bot_plugins.review import review_live
    table = await _nav(_review_table, bot_id, days)
    table["refreshing"] = review_live.refreshing(bot_id)
    return table


@router.post("/{bot_id}/reviews/refresh")
async def refresh_reviewed_changes(bot_id: str, request: Request, look: bool = False) -> dict:
    """The person asks for the state of the reviewed changes now: one refresh round of the
    store starts (or the one running is it) and this returns at once; the page reads the
    table again while ``refreshing`` says so (``bot_plugins.review.review_live.start``). *look*: they
    opened the page or came back to it: a round starts only when the last read is older than
    a minute (``review_live.look``)."""
    _the_person(request, "refreshing a Bot's reviewed changes")
    await _nav(_bot_or_404, bot_id)
    from bot_plugins.review import review_live
    if look:
        if not await _nav(review_live.look, bot_id):
            return {"refreshing": False}
        review_live.start(bot_id)
    else:
        review_live.start(bot_id, asked=True)
    return {"refreshing": True}


@router.post("/{bot_id}/reviews/choice")
async def review_choice(bot_id: str, body: ReviewChoiceIn, request: Request) -> dict:
    """The person's choice about one problem of the page (not followed up, a chat started to
    follow it up, fixed or not fixed since), recorded in the Bot's ledger
    (``work.record_choice``). 404 for a problem the table does not show."""
    by = _the_person(request, "recording a choice on a Bot's reviewed changes")
    await _nav(_bot_or_404, bot_id)
    from bot_plugins.review.work import record_choice
    rec = await _nav(lambda: record_choice(bot_id, body.item, body.choice, by=by))
    if rec is None:
        raise HTTPException(status_code=404, detail={"code": "not_found",
                                                     "message": "no such item for that choice"})
    return {"item": body.item, "choice": body.choice}


def _set_publish(bot_id: str, publish: bool) -> Optional[bool]:
    """Record the choice; None for a Bot it means nothing for (a draft, or one that reviews
    nothing). Blocking."""
    from core.bots import drafts, store
    from core.bots.definition import load_bot
    from bot_plugins.review.sources import CODE_REVIEW
    ws = _workspace()
    if drafts.is_draft(ws, bot_id) or CODE_REVIEW not in load_bot(ws, bot_id).inputs:
        return None
    return store.set_choice(bot_id, "publish", publish)


@router.put("/{bot_id}/publish")
async def put_publish(bot_id: str, body: PublishIn, request: Request) -> dict:
    _the_person(request, "choosing whether a Bot publishes its review comments")
    await _nav(_bot_or_404, bot_id)
    chosen = await _nav(_set_publish, bot_id, body.publish)
    if chosen is None:
        raise HTTPException(status_code=409, detail={"code": "not_a_review_bot",
                                                     "message": "this Bot reviews no changes"})
    logger.info("bots: %s %s its review comments from now on", bot_id, "publishes" if chosen else "drafts")
    return {"publish": chosen}


def _keys(bot_id: str) -> Optional[frozenset]:
    """What waits for the person on a review Bot's page (``review_table.waiting``), as
    attention keys (``core.bots.cards``): ``approve:<change>``, a change that waits for the person's review
    and approval. None when its table cannot be computed."""
    from bot_plugins.review import review_table
    try:
        return frozenset(review_table.waiting(_review_table(bot_id, review_table.DAYS, why=False)["rows"]))
    except Exception as exc:  # noqa: BLE001 — unknown, never a smaller count
        logger.info("bots: the reviewed changes of %s cannot be read (%s)", bot_id, type(exc).__name__)
        return None


async def waiting(definitions: list) -> Mapping[str, Optional[frozenset]]:
    mine = [d.id for d in definitions if "code_review" in d.inputs]
    return await _nav(lambda: {b: _keys(b) for b in mine}) if mine else {}


async def ready() -> Mapping[str, str]:
    there = any(s["configured"] for s in await _nav(_review_sources))
    return {"code_review": "" if there else "no code-review source is set up here"}
