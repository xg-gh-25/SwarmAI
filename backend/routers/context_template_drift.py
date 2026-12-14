"""A product-owned context file behind its template (core.context_template_drift): the
person's Needs You card reads the change and decides it.

    GET  /api/context-template-drift/{file}          → {file, kind, template_sha256, diff} | 404
    POST /api/context-template-drift/{file}/apply    → take the new version (an untouched copy)
    POST /api/context-template-drift/{file}/replace  {template_sha256}
                                                     → take the new version over the person's
                                                       edits (theirs goes to the Trash first)
    POST /api/context-template-drift/{file}/resolve  → keep the person's version

The three POSTs are the person's (``caller_identity.require_person``: 403 for an agent, a
job or the system, checked before anything is read); an agent acting on the person's yes
in chat runs the module's CLI instead. A refusal (nothing pending, the file was edited,
a newer template) is 409 with the module's own message. The diff holds the person's own
file and product text: the card shows it as plain text only.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from core import caller_identity, context_template_drift as ctd, executors

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/context-template-drift", tags=["context-template-drift"])


class ReplaceBody(BaseModel):
    template_sha256: str = Field(min_length=64, max_length=64)


def _context_dir():
    return ctd._default_context_dir()


def _known(filename: str) -> str:
    if filename not in ctd.tracked_files():
        raise HTTPException(status_code=404, detail="Not a product-owned context file")
    return filename


@router.get("/{filename}")
async def get_drift(filename: str):
    filename = _known(filename)
    view = await executors.run_nav(ctd.card_view, _context_dir(), filename)
    if view is None:
        raise HTTPException(status_code=404, detail=f"{filename}: nothing pending")
    return view


async def _decide(request: Request, what: str, fn, *args) -> dict:
    caller_identity.require_person(caller_identity.of_request(request), what)
    try:
        ok, message = await executors.run_nav(fn, *args)
    except Exception:
        logger.warning("context_template_drift: %s failed", what, exc_info=True)
        raise HTTPException(status_code=500, detail="The context file could not be updated")
    if not ok:
        raise HTTPException(status_code=409, detail=message)
    return {"ok": True, "message": message}


@router.post("/{filename}/apply")
async def apply_drift(filename: str, request: Request):
    return await _decide(request, "taking a context file's new version", ctd.apply,
                         _context_dir(), _known(filename))


@router.post("/{filename}/replace")
async def replace_drift(filename: str, body: ReplaceBody, request: Request):
    return await _decide(request, "replacing your context file with the new version",
                         ctd.replace_with_template, _context_dir(), _known(filename),
                         body.template_sha256)


@router.post("/{filename}/resolve")
async def resolve_drift(filename: str, request: Request):
    return await _decide(request, "keeping your version of a context file", ctd.resolve,
                         _context_dir(), _known(filename))
