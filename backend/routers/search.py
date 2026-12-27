"""Search API: ``GET /api/search/sessions`` — full-text search over what was SAID in the
chats, returning the chats that match (the search of All Chats).

Each row is the chat's list row (id/title/agent/timestamps) and ``match``, the one sentence
that holds the words (core/message_sentences). The sent-filter and the workspace scope are
applied by core/session_recall.

Requirements: 31.7, 38.10
"""
import logging
from typing import Optional, List

from fastapi import APIRouter, Query, Request

from schemas.message import SessionSearchResponse

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/sessions", response_model=List[SessionSearchResponse])
async def search_sessions(
    request: Request,
    query: str = Query(..., min_length=1, max_length=512, description="Search query string"),
    workspace_id: Optional[str] = Query(
        None,
        description="Optional workspace scope. Omit for app-wide (as the session list is).",
    ),
    limit: int = Query(50, ge=1, le=100, description="Max sessions to return."),
):
    """The chats in which somebody said the words, best first; a chat whose short title
    holds every word comes before them.

    ``match`` is the sentence that holds the words, cut from the message's own text at
    sentence ends; None when only the name or a tool step matched, and for an agent that
    may not read that chat (core/session_summaries ``readable_by``). Unsent drafts are
    never found. A search that failed answers 500, never an empty list.
    """
    from core import caller_identity, executors
    from core.session_manager import session_openings
    from core.session_recall import SessionRecall
    from core.session_summaries import readable_by
    from database import db

    caller = caller_identity.of_request(request)
    # the name a list shows is the model's, not words of the chat: found by it too, first
    rows = await db.sessions_named(query.split()[:8], limit, workspace_id)
    said = await executors.run_nav(
        lambda: SessionRecall(db_path=db.db_path).search_session_list(query, limit=limit, workspace_id=workspace_id))
    match = {r["id"]: r["match"] for r in said if readable_by(caller, r["id"])}
    named = {r["id"] for r in rows}
    rows += [r for r in said if r["id"] not in named]
    rows = rows[:limit]
    openings = await session_openings([r["id"] for r in rows])
    # Map DB column `last_accessed` → response field `last_accessed_at`
    # (same mapping list_sessions does — do NOT `**row`).
    return [
        SessionSearchResponse(
            id=r["id"],
            agent_id=r["agent_id"] or "",
            title=openings[r["id"]].title if r["id"] in openings else r["title"] or "",
            created_at=r["created_at"] or "",
            last_accessed_at=r["last_accessed"] or "",
            unattended=r["id"] in openings and openings[r["id"]].unattended,
            short_title=openings[r["id"]].short if r["id"] in openings else None,
            match=match.get(r["id"]),
        )
        for r in rows
    ]
