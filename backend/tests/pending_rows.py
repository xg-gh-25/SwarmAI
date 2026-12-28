"""A queued message, made the way the send path makes one: the row is stored first
(``db.messages.put``), then turned into a pending row (``mark_pending_by_id``)."""
from __future__ import annotations

from uuid import uuid4


async def queue_message(session_id, *, user_message=None, content=None, agent_id=None,
                        client_id=None):
    """The row's id and pending_seq as a ``PendingMessage`` with its payload."""
    from core import session_pending as sp
    from database.sqlite import SQLiteMessagesTable

    row_id = str(uuid4())
    table = SQLiteMessagesTable("messages", sp._get_db_path())
    await table.put({"id": row_id, "session_id": session_id, "role": "user",
                     "content": content or [{"type": "text", "text": user_message}],
                     "metadata": {"client_id": client_id} if client_id else {}})
    seq = await sp.mark_pending_by_id(session_id, row_id)
    return sp.PendingMessage(id=row_id, pending_seq=seq, user_message=user_message, content=content)
