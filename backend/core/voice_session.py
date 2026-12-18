"""The fixed Voice session: where every push-to-talk transcript goes (design 2026-12-18-computer-use §3.5).

The desktop's voice entry sends each transcript as a user message to one session, so every
voice task can be looked at again in one place and no tab the person is using is taken over.
A chat session gets its id from its first turn (``POST /api/chat/stream`` without a session id
answers with ``session_start``), so the desktop makes the session on first use and records its
id here; later transcripts reuse it. A recorded id whose session no longer exists (the person
deleted it) reads as none, so the next transcript makes a new one.

Stored in ``<app data>/voice_session.json`` (``{"session_id": ...}``), written in one step.

Public API:
    get_session_id()     — the recorded id whose session still exists, or None
    set_session_id(sid)  — record *sid* (an existing session); raises ValueError otherwise
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import uuid
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

FILE_NAME = "voice_session.json"
_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")


def _path() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / FILE_NAME


def _read() -> Optional[str]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        logger.warning("voice session: %s cannot be read (%s); a new session is made on next use", FILE_NAME, exc)
        return None
    sid = data.get("session_id") if isinstance(data, dict) else None
    return sid if isinstance(sid, str) and _ID_RE.match(sid) else None


async def _exists(session_id: str) -> bool:
    from database import db
    return await db.sessions.get(session_id) is not None


def _write(session_id: str) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{FILE_NAME}.{uuid.uuid4().hex}")
    tmp.write_text(json.dumps({"session_id": session_id}), encoding="utf-8")
    os.replace(tmp, path)


async def get_session_id() -> Optional[str]:
    sid = await asyncio.to_thread(_read)
    if sid is None or not await _exists(sid):
        return None
    return sid


async def set_session_id(session_id: str) -> str:
    if not isinstance(session_id, str) or not _ID_RE.match(session_id):
        raise ValueError("session_id is not a session id")
    if not await _exists(session_id):
        raise ValueError("no session of that id")
    await asyncio.to_thread(_write, session_id)
    return session_id
