"""canvas_turn — what the end of a turn does for the session's Canvas.

``turn_ended`` is called by the router once the turn's ``turn_end`` went out
(session_router._published_events). It schedules one task and returns: nothing of the turn,
of its stream or of the next turn waits for it, and nothing it does can fail them. In the
task, on the single-worker ``canvas_session`` pool:

1. which batches of comments the turn, or one before it, READ: the message was delivered
   (``sent``) and entered the conversation by the turn's end. A message queued behind the
   turn has ``sent = 0`` or, once a later turn took it, a later time; one steered into the
   turn is delivered when the CLI read it. A turn in which the model wrote nothing (no
   sign-in, a Stop before the first word) read nothing: the batch waits for the turn that
   does. Such a turn, and one before it, are settled by the next one that ran;
2. a version of each listed file whose content changed (core/output_versions), marked as
   the answer to those comments;
3. the outcome of those comments (core/canvas_comments). A batch whose message is not there
   (any more) is taken back: no turn will ever read it.

Each file, each repository asked and each comparison is a job of its own, so a Canvas
refresh or a person's save waits for one of them at most.

The backend can hear late that a batch left (a turn of a second, a request sent again). The
file may hold the agent's work by then, so the batch is about what the file was when its
message was READ (``read_at``, output_versions.version_at), whatever runs now; and when no
turn is left to settle it, ``comments_left`` does at once.

The app reads the versions and the comments once, when it hears that the turn ended, which
is before this task is done: those reads wait for it (``passed``).

Public: ``turn_ended``, ``passed``, ``read_at``, ``comments_left``, ``taken_back``, ``gone``.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Iterable, Optional

logger = logging.getLogger(__name__)

_TASKS: dict = {}          # the running task of a turn's end -> its session
#: how long a read waits for the end of the session's turn; past it, it answers with what is there
PASS_WAIT_S = 20


def turn_ended(session_id: str, *, wrote: bool, after: Iterable[asyncio.Future] = ()) -> None:
    """The turn of *session_id* is over. *wrote*: the model wrote something in it. *after*:
    the router's writes about steered messages still on their way to the database. Never
    raises, never waits."""
    try:
        task = asyncio.get_running_loop().create_task(
            _after_turn(session_id, datetime.now(), wrote, tuple(after)))
        _TASKS[task] = session_id
        task.add_done_callback(lambda done: _TASKS.pop(done, None))
    except Exception:  # noqa: BLE001 — a display aid never breaks a turn's end
        logger.warning("canvas_turn: not scheduled for %s", session_id, exc_info=True)


async def passed(session_id: str) -> None:
    """Wait until what the ended turns of *session_id* left to do here is done."""
    running = [task for task, sid in _TASKS.items() if sid == session_id]
    if running:
        await asyncio.wait(running, timeout=PASS_WAIT_S)


async def pooled(fn, *args):
    from core import executors
    return await executors.run_in("canvas_session", fn, *args)


async def read_at(session_id: str, client_id: str) -> Optional[datetime]:
    """When the message *client_id* entered the conversation; None while it waits."""
    from database import db
    at, _answered = await db.messages.read_at(session_id, client_id)
    return datetime.fromisoformat(at) if at else None


async def comments_left(session_id: str, client_id: str) -> None:
    """The batch *client_id* was just recorded: settle it when its message was answered and
    no turn runs, whose end would."""
    from core import session_registry
    from database import db
    router = session_registry.session_router
    if router is not None and router.is_busy(session_id):
        return
    if (await db.messages.read_at(session_id, client_id))[1]:
        await _settle(session_id, [client_id])


async def taken_back(session_id: str, client_id: str) -> None:
    """The message *client_id* was removed before any turn read it (a cancel, a hand-back
    to the app): its comments are pending again. Never raises."""
    from core import canvas_comments
    try:
        await pooled(canvas_comments.take_back, session_id, client_id)
    except Exception:  # noqa: BLE001 — the message is gone either way
        logger.warning("canvas_turn: comments of %s not taken back", session_id, exc_info=True)


async def gone(session_id: str, client_id: str) -> bool:
    """There is no message *client_id*: its comments are pending again, and True."""
    from database import db
    if await db.messages.send_state(session_id, client_id) != "none":
        return False
    await taken_back(session_id, client_id)
    return True


async def _settle(session_id: str, read: list) -> None:
    from core import canvas_comments
    hunks = {vid: await pooled(canvas_comments.changed_lines, vid)
             for vid in await pooled(canvas_comments.to_compare, session_id, read)}
    await pooled(canvas_comments.settle, session_id, read, hunks)


async def _after_turn(session_id: str, ended: datetime, wrote: bool, after: tuple) -> None:
    from core import canvas_comments, output_versions

    read: list = []
    counts: dict = {}
    try:
        if wrote:
            if after:
                await asyncio.wait(after, timeout=5)
            waiting = await pooled(canvas_comments.waiting, session_id,
                                   ended.astimezone(timezone.utc).isoformat())
            if waiting:
                from database import db
                # the messages table keeps local time
                read = await db.messages.delivered_client_ids(session_id, waiting, ended.isoformat())
                counts = await pooled(canvas_comments.counts, session_id, read)
                for client_id in set(waiting) - set(read):
                    await gone(session_id, client_id)
    except Exception:  # noqa: BLE001 — the next turn's end settles them
        logger.warning("canvas_turn: comments of %s not read", session_id, exc_info=True)
        read = []
    try:
        files, code = await pooled(output_versions.changed_outputs, session_id)
        for root, found in code.items():
            files += await pooled(output_versions.untracked, root, found)
        for path in files:
            try:
                await pooled(output_versions.save_after_turn, path, counts.get(path, 0))
            except Exception:  # noqa: BLE001 — one file never costs the others theirs
                logger.warning("canvas_turn: no version of %s", path, exc_info=True)
    except Exception:  # noqa: BLE001
        logger.warning("canvas_turn: the outputs of %s were not looked into", session_id, exc_info=True)
    try:
        if read:
            await _settle(session_id, read)
    except Exception:  # noqa: BLE001 — the next turn's end settles them
        logger.warning("canvas_turn: comments of %s not settled", session_id, exc_info=True)
