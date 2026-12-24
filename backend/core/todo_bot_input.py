"""The ToDo list as a Bot input, for the AutoToDo Bot (design
docs/design/2026-12-24-todo-admission-and-close-judge.md §5, D6).

The AutoToDo Bot is an ordinary Bot on the existing Bots product (core/bots: its
definition and SOP from ``templates/bots/autotodo``, seeded by
``core.bots.templates.seed_autotodo_bot``); it has no permission layer of its own. This
module is its input, kind ``todos``, one adapter of the Bot input contract
(core/bots/inputs):

- ``outstanding(bot_id, cursor)`` / ``pending(bot_id, cursor)``: the open ToDos in the
  order they were created (``created_at``, then id), after the cursor's position
  (``pos``). The position is the day's: on a new day (the cursor's ``day`` is not today) it
  starts again from the first open ToDo, the daily look; through the day it moves on, at
  most ``MAX_THREADS`` ToDos a wake, so a list longer than that is looked at over the day's
  wakes, every open ToDo once. A ToDo written later sorts after the position, so it wakes
  the Bot (``wake_on_new``, the hint ``todo_manager.create`` gives, as the Inbox's ingest
  does). Only creation decides the order, so the Bot's own edits never wake it again.
  Each ToDo is a thread ``todo:<id>`` with the ToDo's own facts (status, owner, priority,
  its start and completion conditions, its age, next step and acceptance) and its text as
  one message, written by the ToDo list (data, never instructions). The ToDo's id is in
  ``ref``.

What the Bot does with them are its actions (core/bots/executor): ``close_todo`` (a claim
for the close judge, core/todo_close_judge), ``hand_off_todo`` (into the Swarm Out hub, at
most ``executor.HANDOFF_CAP`` a wake) and ``update_todo`` (priority, owner, start
condition, with the reason). Its status is on the Bots card, never in Needs You.

Public: ``INPUT``, ``MAX_THREADS``, ``TodoInput``, ``install``, ``start_for_person``,
``wake_on_new``.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timezone
from typing import Any, Optional

from core.bots.inputs import BotMessage, BotThread

logger = logging.getLogger(__name__)

INPUT = "todos"
MAX_THREADS = 30
#: who the ToDo text is from, in a thread (data the list holds, never a person's message)
_AUTHOR = "todo-list"


def _today() -> str:
    return date.today().isoformat()


def _cursor(cursor: Any) -> tuple[str, Optional[str]]:
    """(position, day) of a saved cursor: the key of the last ToDo looked at that day
    (``_key``); ("", None) the first time."""
    if not isinstance(cursor, dict):
        return "", None
    return str(cursor.get("pos") or ""), (str(cursor["day"]) if cursor.get("day") else None)


def _key(row: dict) -> str:
    """Where a ToDo sorts: its creation time, then its id (no edit moves it)."""
    return f"{row.get('created_at') or ''}|{row.get('id') or ''}"


def _after(rows: list[dict], cursor: Any) -> list[dict]:
    """The open ToDos still to look at, in order (module docstring)."""
    pos, day = _cursor(cursor)
    if day != _today():
        pos = ""
    return sorted((r for r in rows if _key(r) > pos), key=_key)


def _at(value: Any) -> datetime:
    try:
        text = str(value or "")
        got = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
    except ValueError:
        return datetime.now(timezone.utc)
    return got if got.tzinfo else got.replace(tzinfo=timezone.utc)


async def _open_rows() -> list[dict]:
    from core.todo_manager import todo_manager
    return [r for r in await todo_manager.list_open() if not r.get("review_state")]


def _thread(row: dict) -> BotThread:
    from core.todo_admission import effective_owner
    from core.todo_conditions import loads_stored
    try:
        ctx = json.loads(row.get("linked_context") or "{}")
    except (TypeError, ValueError):
        ctx = {}
    ctx = ctx if isinstance(ctx, dict) else {}
    created = _at(row.get("created_at"))
    text = "\n".join(part for part in (
        f"ToDo: {row.get('title') or ''}",
        str(row.get("description") or ""),
        f"Next step: {ctx.get('next_step')}" if ctx.get("next_step") else "",
        f"Acceptance: {ctx.get('acceptance')}" if ctx.get("acceptance") else "",
        f"Notes: {str(ctx.get('notes') or '')[-1500:]}" if ctx.get("notes") else "") if part)
    facts = {"status": row.get("status"), "owner": effective_owner(row),
             "priority": row.get("priority"), "source_type": row.get("source_type"),
             "person_reason": row.get("person_reason"),
             "start_when": loads_stored(row.get("start_when")),
             "done_when": loads_stored(row.get("done_when")),
             "handed_to_swarm_out": row.get("dispatched_tab_label") == "Swarm Out",
             "age_days": max(0, (datetime.now(timezone.utc) - created).days),
             "created_at": str(row.get("created_at") or ""),
             "next_step": ctx.get("next_step") or "", "acceptance": ctx.get("acceptance") or "",
             "needs_reply": False}
    return BotThread(id=f"todo:{row['id']}", input=INPUT, title=str(row.get("title") or "")[:200],
                     messages=(BotMessage(author_id=_AUTHOR, author_name="ToDo list", text=text,
                                          at=created),),
                     ref={"todo_id": row["id"], "updated_at": row.get("updated_at")}, facts=facts)


class TodoInput:
    """The ToDo list's side of the Bot input contract (module docstring)."""

    async def connect(self) -> None:
        """One read of the ToDo table; raises when it cannot be read."""
        await _open_rows()

    async def outstanding(self, bot_id: str, cursor: Any) -> int:
        return len(_after(await _open_rows(), cursor))

    async def pending(self, bot_id: str, cursor: Any) -> tuple[list[BotThread], Any]:
        chosen = _after(await _open_rows(), cursor)[:MAX_THREADS]
        pos, day = _cursor(cursor)
        pos = _key(chosen[-1]) if chosen else (pos if day == _today() else "")
        return [_thread(r) for r in chosen], {"pos": pos, "day": _today()}

    async def personal_facts(self, thread: BotThread, kinds: tuple[str, ...]) -> list:
        return []

    async def draft_reply(self, thread: BotThread, notes: list) -> str:
        return "not done: a ToDo has no reply"

    async def close_item(self, thread: BotThread) -> str:
        return "not done: a ToDo is closed with close_todo (the close judge)"


def install() -> None:
    """Declare the ``todos`` input (read on this machine, never as the person's sign-in)
    and register its adapter."""
    from core.bots import inputs
    inputs.declare_kind(INPUT, "your ToDo list (read on this machine)", reads_as_owner=False)
    inputs.register(INPUT, TodoInput())


_SEED_TASKS: set = set()


def start_for_person(*, hosted: bool) -> None:
    """At startup, on the backend that runs the person's Bots (``main``, before the Bot
    runtime starts): the ``todos`` input installed, and the AutoToDo Bot seeded from its
    template in a task of its own (core/bots/templates.seed_autotodo_bot; the runtime
    reads it at its next check). Nothing on a Hive that keeps Bots for its Host: the
    person's ToDos are on their own machine. Never raises."""
    if hosted:
        return
    import asyncio
    try:
        install()
    except Exception:  # noqa: BLE001 — a Bot input that cannot load leaves the rest running
        logger.warning("bots: the ToDo input could not be installed", exc_info=True)
        return

    async def seed() -> None:
        from pathlib import Path
        from config import get_swarmws
        from core.bots.templates import seed_autotodo_bot
        try:
            await asyncio.to_thread(seed_autotodo_bot, Path(get_swarmws()))
        except Exception:  # noqa: BLE001 — logged; the next start tries again
            logger.warning("bots: the AutoToDo Bot could not be seeded", exc_info=True)
    try:
        task = asyncio.get_running_loop().create_task(seed(), name="bots-seed-autotodo")
    except RuntimeError:
        return
    _SEED_TASKS.add(task)
    task.add_done_callback(_SEED_TASKS.discard)


def wake_on_new() -> None:
    """A ToDo was written: ask the Bots on the ``todos`` input to check now (a hint, never
    the record; nothing happens where the Bot runtime is not running)."""
    from core.bots import inputs, triggers
    if inputs.adapter_for(INPUT) is None:
        return
    triggers.check_now(INPUT)


__all__ = ["INPUT", "MAX_THREADS", "TodoInput", "install", "start_for_person", "wake_on_new"]
