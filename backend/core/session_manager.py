"""Session management for chat conversations.

A session is named once, by its first message, and keeps that name: a later message never
renames it. ``session_openings`` is what History shows: the first words the person sent
(read from the messages, so a session stored before this rule is named right too) and
whether SwarmAI started the session by itself.

@exports SessionInfo, SessionManager, session_manager, Opening, session_openings
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, Sequence

from database import db


@dataclass
class SessionInfo:
    """Information about a conversation session."""

    session_id: str
    agent_id: str
    title: str = "New Chat"
    user_id: Optional[str] = None
    work_dir: Optional[str] = None  # Working directory for session continuity
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    last_accessed: str = field(default_factory=lambda: datetime.now().isoformat())

    def to_dict(self) -> dict:
        """Convert to dictionary for storage."""
        return {
            "id": self.session_id,
            "agent_id": self.agent_id,
            "title": self.title,
            "user_id": self.user_id,
            "work_dir": self.work_dir,
            "created_at": self.created_at,
            "last_accessed": self.last_accessed,
        }

    @classmethod
    def from_dict(cls, data: dict) -> SessionInfo:
        """Create from dictionary."""
        return cls(
            session_id=data.get("id", data.get("session_id", "")),
            agent_id=data.get("agent_id", ""),
            title=data.get("title", "New Chat"),
            user_id=data.get("user_id"),
            work_dir=data.get("work_dir"),
            created_at=data.get("created_at", datetime.now().isoformat()),
            last_accessed=data.get("last_accessed", datetime.now().isoformat()),
        )


#: a title that says nothing: the next message names the session
UNNAMED = frozenset({"", "New Chat", "Chat"})
TITLE_MAX = 80
#: how the first message of a session SwarmAI started by itself began before the session
#: row recorded it (``store_session(unattended=True)``)
_UNATTENDED_STARTS = ("[Bot research", "[Bot review]", "[Automatic run]",
                      "You are the close judge of a ToDo.")


@dataclass(frozen=True)
class Opening:
    title: str
    unattended: bool
    #: the first words the person said, longer than the title; "" when there are none
    said: str = ""
    #: the few words its tab shows (core/session_titles), None until it is named
    short: Optional[str] = None


async def session_openings(session_ids: Optional[Sequence[str]] = None) -> dict[str, Opening]:
    """``{session id: Opening}`` of these sessions (None: all of them)."""
    out = {}
    short = await db.session_short_titles(session_ids)
    for sid, stored, marked, first in await db.session_first_messages(session_ids):
        words = " ".join((first or "").split())
        # one recorded as SwarmAI's own was named by what started it; its first message is
        # a fixed instruction, the same for all of them
        title = stored if marked and stored not in UNNAMED else words[:TITLE_MAX]
        out[sid] = Opening(title=title or stored or "New Chat",
                           unattended=bool(marked) or words.startswith(_UNATTENDED_STARTS),
                           said=words, short=short.get(sid))
    return out


class SessionManager:
    """Manages conversation sessions with database persistence."""

    def __init__(self):
        # In-memory cache for performance
        self._cache: dict[str, SessionInfo] = {}

    async def store_session(
        self,
        session_id: str,
        agent_id: str,
        title: str = "New Chat",
        user_id: Optional[str] = None,
        work_dir: Optional[str] = None,
        unattended: bool = False,
    ) -> SessionInfo:
        """Store session information in database. An existing session keeps its title
        (one that has none yet takes *title*). *unattended*: SwarmAI starts this session by
        itself (core/unattended); recorded when it is created."""
        now = datetime.now().isoformat()

        # Check if session exists
        existing = await db.sessions.get(session_id)
        if existing:
            # Update last_accessed
            updates = {"last_accessed": now}
            if (existing.get("title") or "") in UNNAMED and title not in UNNAMED:
                updates["title"] = title
            # Update work_dir if provided (don't overwrite with None)
            if work_dir is not None:
                updates["work_dir"] = work_dir
            await db.sessions.update(session_id, updates)
            existing.update(updates)
            session_info = SessionInfo.from_dict(existing)
        else:
            # Create new session
            session_data = {
                "id": session_id,
                "agent_id": agent_id,
                "title": title,
                "user_id": user_id,
                "work_dir": work_dir,
                "created_at": now,
                "last_accessed": now,
                **({"metadata": {"unattended": True}} if unattended else {}),
            }
            await db.sessions.put(session_data)
            session_info = SessionInfo.from_dict(session_data)

        # Update cache
        self._cache[session_id] = session_info
        return session_info


    async def get_session(self, session_id: str) -> Optional[SessionInfo]:
        """Get session information."""
        # Check cache first
        if session_id in self._cache:
            return self._cache[session_id]

        # Fetch from database
        session_data = await db.sessions.get(session_id)
        if session_data:
            session_info = SessionInfo.from_dict(session_data)
            self._cache[session_id] = session_info
            return session_info
        return None

    async def delete_session(self, session_id: str) -> bool:
        """Delete session."""
        deleted = await db.sessions.delete(session_id)
        if session_id in self._cache:
            del self._cache[session_id]
        # the session is gone for good: its caller key stops naming it (core/caller_identity)
        from core import caller_identity
        caller_identity.revoke_agent(session_id)
        return deleted

    async def list_sessions(
        self,
        agent_id: Optional[str] = None,
        user_id: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> list[SessionInfo]:
        """List sessions, optionally filtered by agent_id or user_id.

        Args:
            agent_id: Filter sessions by agent ID (applied in-memory).
            user_id: Filter sessions by user ID (pushed to SQL layer).
            limit: Maximum number of sessions to return. Applied after
                   in-memory agent_id filtering and sorting.

        Returns:
            Sessions sorted by last_accessed DESC, created_at DESC.
        """
        # Fetch from database with user_id filter if provided
        sessions_data = await db.sessions.list(user_id=user_id)

        # Convert to SessionInfo objects
        sessions = [SessionInfo.from_dict(s) for s in sessions_data]

        # Filter by agent_id if provided
        if agent_id:
            sessions = [s for s in sessions if s.agent_id == agent_id]

        # Sort by last_accessed DESC, then created_at DESC for deterministic ordering
        sessions = sorted(
            sessions,
            key=lambda s: (s.last_accessed, s.created_at),
            reverse=True,
        )

        # Apply limit after sorting and agent_id filtering
        if limit is not None:
            sessions = sessions[:limit]

        return sessions


# Global instance
session_manager = SessionManager()
