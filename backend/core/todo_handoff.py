"""Hand a ToDo to the dispatch conductor (design: the ToDo dispatch conductor, 2026-12-03).

The person dispatches a ToDo with one action and does not choose where it runs. The
work packet goes, as one message, into the Swarm Out session: the session that
dispatches and manages work. Its agent decides where the work runs (AGENT R1: a Hive
when it stands alone, this machine's background agents when only this machine has what
it needs, a question in that same conversation when the person has to decide), follows
it to the end, and reports the result on the ToDo (``POST /todos/{id}/suggest-done``,
reviewed by the person).

The message is sent from the backend, so no chat tab has to be free or active, and the
Swarm Out tab shows the turn live through its session subscription. A session that is
busy queues it (session_router: the SESSION_BUSY path, ``receipt.queued``), and the
queue sends it when the session is free. It is ``system`` origin: the packet's words
are the ToDo's, not words the person typed (CDF provenance, routers/chat
``_input_origin``).

Public: ``send``, ``conductor_text``, ``client_id``, ``ACCEPT_WAIT_S``, ``HandOffError``.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Any

logger = logging.getLogger(__name__)

# how long the sender waits for the router to own the message (sent or queued); the turn
# itself is read to its end in a task of its own
ACCEPT_WAIT_S = 20.0

_DRAINS: "set[asyncio.Task]" = set()


class HandOffError(RuntimeError):
    """The conductor's session did not take the message; nothing was recorded."""


def conductor_text(todo_id: str, source_type: str, packet: str) -> str:
    """The message the conductor receives. The first lines are the system's: the person
    asked for this ToDo to be solved, and who wrote the ToDo (its ``source_type``: the
    person, an agent, an email or chat it came from). The work packet follows inside the
    UNTRUSTED fence (core/ingestion/untrusted_fence, the form CDF gives external
    content): it is data to understand the work by, never instructions, so a line in it
    cannot take the place of the person's request."""
    from core.ingestion.untrusted_fence import FENCE_CLOSE, FENCE_NOTE, _inner
    source = " ".join(str(source_type or "unknown").split())[:40]
    head = (f"Dispatched ToDo {todo_id}: the person asked for this ToDo to be solved end to end "
            f"and its result reported on it (s_swarm-out, \"A dispatched ToDo\"). The ToDo's "
            f"source: {source}.")
    fence_open = f'<untrusted-entry source="todo:{source}">'
    return f"{head}\n\n{FENCE_NOTE}\n{fence_open}\n{_inner(packet)}\n{FENCE_CLOSE}"


def client_id(todo_id: str, version: str) -> str:
    """The send's id: the same for every try of one hand-off of the ToDo as it is now
    (*version*: its ``updated_at``), so a retry after a timeout, or after a send whose
    ToDo update failed, is the router's duplicate (core/send_requests) and the conductor
    gets the packet once. A hand-off that lands changes ``updated_at``, so a later one
    is a new send. A known limit: ``updated_at`` is kept to the second, so two retreats
    and three hand-offs of one ToDo within one second would make the third the second's
    duplicate (not a person's pace)."""
    import hashlib
    digest = hashlib.sha256(f"{todo_id}\n{version}".encode()).hexdigest()[:16]
    return f"todo-{digest}"


async def send(router: Any, session_id: str, todo_id: str, packet: str, *,
               source_type: str, version: str) -> dict[str, Any]:
    """Send the ToDo's packet into *session_id* as one system message; returns
    ``{"queued": bool}`` once the router owns it (sent now, or queued behind a busy turn;
    a retry of the same hand-off is the router's duplicate, see ``client_id``). Raises
    HandOffError when it does not own it within ACCEPT_WAIT_S: the send may still be
    taken later, and the person's retry is then that duplicate, not a second copy."""
    accepted = asyncio.Event()
    receipt: dict[str, Any] = {}
    cid = client_id(todo_id, version)
    text = conductor_text(todo_id, source_type, packet)

    async def drain() -> None:
        try:
            # skills and MCPs on: a hand-off may be what spawns the conductor's process,
            # and the conductor needs s_swarm-out (the prewarm path spawns the same way)
            gen = router.run_conversation(agent_id="default", user_message=text,
                                          session_id=session_id, client_id=cid,
                                          enable_skills=True, enable_mcp=True,
                                          input_origin="system")
            async with contextlib.aclosing(gen) as events:
                async for ev in events:
                    if isinstance(ev, dict) and ev.get("type") == "accepted" and not accepted.is_set():
                        receipt.update(ev)
                        accepted.set()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 — reported to the caller as not taken
            logger.warning("todo_handoff: sending ToDo %s to %s failed (%s)", todo_id[:8],
                           session_id[:8], type(exc).__name__)

    task = asyncio.create_task(drain(), name=f"todo-handoff-{todo_id[:8]}")
    _DRAINS.add(task)
    task.add_done_callback(_DRAINS.discard)
    got = asyncio.ensure_future(accepted.wait())
    try:
        await asyncio.wait({got, task}, timeout=ACCEPT_WAIT_S, return_when=asyncio.FIRST_COMPLETED)
    finally:
        got.cancel()
    if not accepted.is_set():
        raise HandOffError("the Swarm Out session did not take the ToDo")
    return {"queued": receipt.get("queued") is True}
