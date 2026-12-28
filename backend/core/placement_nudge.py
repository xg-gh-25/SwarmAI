"""placement_nudge — asks a chat where its work runs: before local code work starts, and again as
what it executed on this machine adds up.

AGENT.md R1: a chat conducts, Hives execute, and the whole piece of work is judged, never one step.

**At the start** (``at_start``): ``session_worktree create`` is the moment local code work begins,
so its answer carries which machines have room and one instruction: name the parts, send the work
out, record the part that stays. The CLI asks the daemon (``GET /api/swarm-out/placement``).

**As it adds up**: when what the session executed since it last sent work out
(core/placement_count) passes ``REMIND_S`` while one of the person's Hives has room, the next tool
result carries one short note: how long, on what, which Hives have room, and to send the rest out.
Again after each further ``AGAIN_S``. A dispatch begins the count again, a stay does not stop it, so
neither silences it. While no Hive has room, or the facts are not known, it waits: nothing is used up.

The note is inject-only: never denies, never blocks, ``{}`` on any error. A call that brings no note
costs memory reads only. The next mark is set before anything is awaited, so parallel calls give one
note; when the check after it does not answer within ``CHECK_S``, the note comes ``RETRY_S`` of
execution later. The record is written behind the note, never waited for.

Not told: a session the Hives may not be named in (``AUDIENCE_KEY``), a sub-agent's own call, a
session that carries a run or drives a local pipeline run (it was told when that run began, and a
run stays where it is; looked at again at the next mark), and while a dispatch is on its way.

Public: ``REMIND_S``, ``AGAIN_S``, ``at_start``, ``create_placement_nudge_hook``, ``record_stay``.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

from core import placement_count, placement_record, placement_state
from core.placement_count import AUDIENCE_KEY, Count

logger = logging.getLogger(__name__)

#: a chat is reminded once it executed this many seconds here, and again after each further
#: AGAIN_S. Both are a choice, not a measurement: longer than quick work takes, and seldom enough
#: to be read
REMIND_S = 10 * 60
AGAIN_S = 20 * 60
#: the longest the check for a run may hold the one tool result that brings the note
CHECK_S = 2.0
#: how much more it executes before a check that did not answer is tried again
RETRY_S = 60

_STAYED = "_placement_stayed_turn"      # hook context: the ``_turn_id`` that recorded a stay

_STAY = ("`\"$SWARM_BACKEND_BIN\" py -m scripts.swarm_out stay --why "
         f"{'|'.join(placement_record.WHY)}` ({' and '.join(placement_record.SPLIT_WHY)} also take --here "
         "\"<the part that needs it>\" --rest \"<where the rest goes>\").")


def _minutes(seconds: float) -> str:
    n = round(seconds / 60)
    return f"{n} {'minute' if n == 1 else 'minutes'}"


def reminder(count: Count, machines: tuple) -> str:
    since = "since it last sent work out" if count.sent_at is not None else "in this piece of work"
    if count.stayed is not None:
        since += f", {_minutes(count.seconds - count.stayed)} of it since it recorded why work stays"
    on = " and ".join(f"`{label}` ({_minutes(s)})" for label, s in count.longest())
    return (f"[Placement] This chat has executed for {_minutes(count.seconds)} on this machine {since}, longest on "
            f"{on}. These Hives have room: {placement_state.words(machines)}. Send the rest of it out "
            f"(AGENT R1, s_swarm-out); what has to stay: {_STAY}")


async def _has_a_run(ctx: dict) -> bool:
    """The session carries a run, or drives a local pipeline run that is not over."""
    from core import executors, pipeline_human
    from core.restatement_gate import _carries_a_run
    return await _carries_a_run(ctx) or bool(
        await executors.run_in("gate", pipeline_human.owned_runs, ctx.get("sdk_session_id") or ""))


def create_placement_nudge_hook(ctx: dict, event: str = "PostToolUse") -> Any:
    """The hook on *event* (PostToolUse, or PostToolUseFailure: how a command that exits non-zero
    arrives) that counts the call and reminds when it is due. Both share the session's count."""

    async def remind(input_data: Any, tool_use_id: Any, context: Any) -> dict:
        try:
            if ctx.get(AUDIENCE_KEY) is not True:
                return {}
            placement_count.call_ended(ctx, input_data)
            if input_data.get("agent_id"):
                return {}
            count = placement_count.of(ctx)
            if count.seconds < (REMIND_S if count.due is None else count.due):
                return {}
            from core import swarm_out
            facts, session = placement_state.current(), ctx.get("sdk_session_id")
            if facts is None or not facts.machines or swarm_out.is_sending(session):
                return {}
            count.due = count.seconds + AGAIN_S     # before anything is awaited: parallel calls give one note
            try:
                has_run = await asyncio.wait_for(_has_a_run(ctx), CHECK_S)
            except BaseException:                   # too slow, cancelled or unreadable
                count.due = count.seconds + RETRY_S
                raise
            if has_run or placement_count.of(ctx) is not count:     # it sent work out meanwhile
                return {}
            placement_count.record("reminded", session, ctx.get("_turn_id"), minutes=round(count.seconds / 60),
                                   machines=[m.name for m in facts.machines])
            return {"hookSpecificOutput": {"hookEventName": event,
                                           "additionalContext": reminder(count, facts.machines)}}
        except Exception:  # noqa: BLE001 — inject-only: an error means no reminder
            logger.debug("placement_nudge failed open", exc_info=True)
            return {}

    return remind


def _running(session: Optional[str]) -> tuple[Optional[dict], Optional[str]]:
    """(the hook context, the turn id) of the turn *session* runs now in this process, or
    (None, None)."""
    from core import session_registry
    from core.session_unit import SessionState
    router = session_registry.session_router
    unit = router.get_unit(session) if router is not None and session else None
    ctx = getattr(unit, "_hook_session_context", None)
    turn = ctx.get("_turn_id") if isinstance(ctx, dict) else None
    if not turn or unit.state not in (SessionState.STREAMING, SessionState.WAITING_INPUT):
        return None, None
    return ctx, turn


def _decided(ctx: dict, turn: str) -> bool:
    """Whether the turn already said where its work runs. Memory only: the dispatch log's rows
    are indexed as they are written (core/swarm_out_dispatch_index)."""
    from core import swarm_out, swarm_out_dispatch_index
    session = ctx.get("sdk_session_id")
    return (ctx.get(_STAYED) == turn or swarm_out.is_sending(session)
            or swarm_out_dispatch_index.sent_since(session, ctx.get("_turn_started_wall") or 0.0))


async def at_start(session: Optional[str]) -> Optional[dict[str, Any]]:
    """What the turn *session* runs now is asked as its local code work starts
    (``session_worktree create``): ``{"machines": [names], "instruction"}``, or None when no Hive
    has room, the turn already said where its work runs, the session may not be told
    (``AUDIENCE_KEY``) or it carries or drives a run. Nothing is recorded, and the note still
    comes as execution adds up."""
    ctx, turn = _running(session)
    facts = placement_state.current()
    if ctx is None or ctx.get(AUDIENCE_KEY) is not True or facts is None or not facts.machines \
            or _decided(ctx, turn) or await _has_a_run(ctx) or ctx.get("_turn_id") != turn:
        return None
    return {"machines": [m.name for m in facts.machines],
            "instruction": f"Before the first line is written: these Hives have room: "
                           f"{placement_state.words(facts.machines)}. A chat conducts, Hives execute (AGENT R1): "
                           "name the parts of the work, send it out now (s_swarm-out), whatever its size, and "
                           f"record the part that has to stay: {_STAY}"}


async def record_stay(session: Optional[str], why: str, note: Optional[str] = None,
                      here: Optional[str] = None, rest: Optional[str] = None) -> bool:
    """Record why the work of the turn *session* runs now stays here (``swarm_out stay``), with
    the part that needs this machine or the person and where the rest goes (the caller checked
    ``placement_record.split_missing``). That turn is not asked at the start any more; the count
    goes on. False when the session runs no turn in this process."""
    ctx, turn = _running(session)
    if ctx is None:
        return False
    said = {k: " ".join((v or "").split()) for k, v in (("note", note), ("here", here), ("rest", rest))}
    await asyncio.to_thread(placement_record.append, "stayed", session, turn, why=why,
                            **{k: v for k, v in said.items() if v})
    ctx[_STAYED] = turn
    placement_count.stayed(ctx)
    return True
