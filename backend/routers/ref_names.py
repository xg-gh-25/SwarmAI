"""``POST /api/swarm-out/names``: what the ids in an assistant's reply stand for.

``{"ids": [up to 50]}`` -> ``{"names": {id: {kind, title, ...}}}`` (core/ref_names). It only
reads: a POST because fifty ids do not fit a URL. An id that is unknown, ambiguous or
malformed is absent; more than fifty is a 422. A commit hash is looked up only because it
was asked for: the chat asks for one when the person points at it.

Mounted under Swarm Out's prefix because most of what it answers is the runs list's: the
same callers may read it (``run.list``: core/swarm_out_ops ``ref.names``, and the owner-only
prefix of middleware/caller_identity). Unlike the dispatch routes it answers on a Hive too:
it sends nothing and reads no credential, and a Hive's web chat names its own runs.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from core import executors, ref_names
from core.caller_policy import ops_guard

router = APIRouter(dependencies=[Depends(ops_guard)])


class NamesBody(BaseModel):
    ids: list[str] = Field(max_length=ref_names.MAX_IDS)


@router.post("")
async def names(body: NamesBody) -> dict[str, Any]:
    return {"names": await executors.run_in("io", ref_names.lookup, body.ids)}
