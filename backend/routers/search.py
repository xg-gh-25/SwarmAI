"""Search API: ``GET /api/search/sessions`` — full-text search over chat MESSAGE
CONTENT, returning matching chat sessions (powers the History overlay).

It FTS-searches the raw message content and returns only session metadata
(id/title/agent/timestamps), never message bodies, and applies the sent-filter +
workspace scope.

Requirements: 31.7, 38.10
"""
import logging
from typing import Optional, List

from fastapi import APIRouter, Query

from schemas.message import ChatSessionResponse

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/sessions", response_model=List[ChatSessionResponse])
async def search_sessions(
    query: str = Query(..., min_length=1, max_length=512, description="Search query string"),
    workspace_id: Optional[str] = Query(
        None,
        description="Optional workspace scope. Omit for app-wide (matches the "
                    "workspace-blind session list the History empty-query view uses).",
    ),
    limit: int = Query(50, ge=1, le=100, description="Max sessions to return."),
):
    """Full-text search over chat MESSAGE CONTENT, returning matching sessions.

    Powers the History overlay's search box. It searches the raw message content
    via FTS5, so a
    session whose *title* doesn't contain the term still surfaces when its
    conversation body does. A session whose short title holds every word comes first.

    Returns session metadata only (id/agent/title/timestamps) — never message
    bodies. Unsent drafts are excluded and results are workspace-scoped by the
    underlying SessionRecall.search_session_list (which JOINs sessions).
    """
    from database import db
    from core.session_manager import session_openings
    from core.session_recall import SessionRecall

    recall = SessionRecall(db_path=db.db_path)
    # the name a list shows is the model's, not words of the chat: found by it too, first
    rows = await db.sessions_named(query.split()[:8], limit, workspace_id)
    named = {r["id"] for r in rows}
    rows += [r for r in recall.search_session_list(query, limit=limit, workspace_id=workspace_id)
             if r["id"] not in named]
    rows = rows[:limit]
    openings = await session_openings([r["id"] for r in rows])
    # Map DB column `last_accessed` → response field `last_accessed_at`
    # (same mapping list_sessions does — do NOT `**row`).
    return [
        ChatSessionResponse(
            id=r["id"],
            agent_id=r["agent_id"] or "",
            title=openings[r["id"]].title if r["id"] in openings else r["title"] or "",
            created_at=r["created_at"] or "",
            last_accessed_at=r["last_accessed"] or "",
            unattended=r["id"] in openings and openings[r["id"]].unattended,
            short_title=openings[r["id"]].short if r["id"] in openings else None,
        )
        for r in rows
    ]
