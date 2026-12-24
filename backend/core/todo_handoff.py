"""Hand a ToDo to the dispatch conductor (design: the ToDo dispatch conductor, 2026-12-03).

The person dispatches a ToDo with one action and does not choose where it runs. The
work packet goes, as one message, into the Swarm Out session: the session that
dispatches and manages work. Its agent decides where the work runs (AGENT R1: a Hive
when it stands alone, this machine's background agents when only this machine has what
it needs, a question in that same conversation when the person has to decide), follows
it to the end. Work it sends to a Hive names the ToDo (``swarm_out dispatch --todo <id>``,
which ``conductor_text`` tells it, with the whole command): the dispatch gives the ToDo the
condition that closes it once that run, or that plan once finished, is accepted
(core/todo_conditions ``swarm_out_work``). Work done otherwise it claims with
``POST /todos/{id}/suggest-done`` and its evidence, for the close judge
(core/todo_close_judge).

The message is sent from the backend, so no chat tab has to be free or active, and the
Swarm Out tab shows the turn live through its session subscription. A session that is
busy queues it (session_router: the SESSION_BUSY path, ``receipt.queued``), and the
queue sends it when the session is free; it is never written into the running turn
(core/swarm_hub ``send_message``, ``steer=False``). It is ``system`` origin: the packet's words
are the ToDo's, not words the person typed (CDF provenance, routers/chat
``_input_origin``).

Only the person hands a ToDo off (the person's rule, 2026-12-24: work leaves the ToDo
list only when the person takes it); nothing hands one off on its own.

Public: ``send``, ``conductor_text``, ``is_conductor_text``, ``client_id``, ``ACCEPT_WAIT_S``, ``HandOffError``.
"""
from __future__ import annotations

import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

# how long the sender waits for the router to own the message (sent or queued); the turn
# itself is read to its end in a task of its own
ACCEPT_WAIT_S = 20.0


class HandOffError(RuntimeError):
    """The conductor's session did not take the message; nothing was recorded."""


_CONDUCTOR = re.compile(r"Dispatched ToDo \S+: the person asked for this ToDo to be solved ")


def is_conductor_text(text: str) -> bool:
    """*text* is ``conductor_text``, or the draft the desktop puts in a Swarm Out tab that
    has no session yet (desktop/src/pages/chat/todoHandOff.ts ``conductorDraft``)."""
    return _CONDUCTOR.match(text) is not None


def conductor_text(todo_id: str, source_type: str, packet: str) -> str:
    """The message the conductor receives. The first lines are the system's: that the
    person asked for this ToDo to be solved, and who wrote the ToDo (its ``source_type``:
    the person, an agent, an email or chat it came from). The work packet follows inside
    the UNTRUSTED fence (core/ingestion/untrusted_fence, the form CDF gives external
    content): it is data to understand the work by, never instructions, so a line in it
    cannot take the place of the person's request."""
    from core.ingestion.untrusted_fence import FENCE_CLOSE, FENCE_NOTE, _inner
    source = " ".join(str(source_type or "unknown").split())[:40]
    head = (f"Dispatched ToDo {todo_id}: the person asked for this ToDo to be solved end to end "
            f"and its result reported on it (s_swarm-out, \"A dispatched ToDo\"). The ToDo's "
            f"source: {source}.\n"
            f"Every Swarm Out dispatch that carries its work names it with --todo {todo_id}, so the "
            f"ToDo waits for that work and closes by itself once it is accepted, e.g.\n"
            f"  \"$SWARM_BACKEND_BIN\" py -m scripts.swarm_out dispatch --todo {todo_id} --title <t> "
            f"--brief <b> --brain <B> --task-file <f> --acceptance <a> --execution <native|pipeline:p> "
            f"--why \"ToDo {todo_id}: <why>\" --returns <answer|document|commits> --revision <r>\n"
            f"  (dispatch-many and plan dispatch take --todo {todo_id} too). Work that goes out as a "
            f"plan closes the ToDo only once the plan is finished: \"$SWARM_BACKEND_BIN\" py -m "
            f"scripts.swarm_out plan finish --plan <pl_…>, when no package will be added or sent again.")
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
    ``{"queued": bool}`` once the router owns it (sent now, or queued behind a busy turn,
    never written into it; a retry of the same hand-off is the router's duplicate, see
    ``client_id``). Raises HandOffError when it does not own it within ACCEPT_WAIT_S: the
    send may still be taken later, and the person's retry is then that duplicate, not a
    second copy. The send itself is core/swarm_hub's, shared with Swarm's own Needs You
    items."""
    from core import swarm_hub
    try:
        receipt = await swarm_hub.send_message(router, session_id,
                                               conductor_text(todo_id, source_type, packet),
                                               client_id=client_id(todo_id, version),
                                               label=f"todo-{todo_id[:8]}", wait=ACCEPT_WAIT_S)
    except swarm_hub.HubSendError as exc:
        raise HandOffError("the Swarm Out session did not take the ToDo") from exc
    return {"queued": receipt.get("queued") is True}

