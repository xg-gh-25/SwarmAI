"""placement_nudge — asks a turn where its work runs: before local code work starts, and once when
it grew without an answer.

**At the start** (``at_start``): ``session_worktree create`` is the moment local code work begins,
so its answer carries which machines have room and one instruction: name the parts, send out what
stands alone, record what stays. The CLI asks the daemon (``GET /api/swarm-out/placement``).

**On the way**: AGENT.md R1 judges placement when a task arrives, but work becomes long on the
way. When a turn the person started has begun a sub-agent that can write or has run for
``LONG_S`` while one of their Hives has room, the next tool result carries one short note that
says the same. It never says the work is wrong or must go out.

The reminder is inject-only: never denies, never blocks, ``{}`` on any error. At most once per turn, keyed on
``_turn_id`` and claimed before anything is awaited, so parallel calls give one note. The claim
is given back when the check after it settled nothing: the hook chain's time ran out on it (once
per turn), or a dispatch was on its way and may still be refused. The record is written behind
the note, never waited for, so a turn recorded as reminded was given the note.

Who is reminded: a turn that answers a message the person typed (the restatement ledger's
``person_key``, seen once in the turn), in a session the Hive line may be shown to
(``AUDIENCE_KEY``, set by the router for each send: core/session_router
``_placement_audience``). Not a sub-agent's call, not a session that carries a run or drives a
local pipeline run (it was told when that run began), and not a turn that dispatched, is
dispatching, or recorded ``stay``. Known gap: a turn the CLI starts itself when a background
agent ends has no person key and is not reminded.

Sub-agents are counted when they start (PreToolUse: a foreground agent's PostToolUse comes only
when it ends), behind the gates of the same hook chain, so a refused call is not a start.
Those that only read (``_READ_ONLY``: the reviewer of one's own change, ``Explore``, ``Plan``) are
not counted.

Public: ``AUDIENCE_KEY``, ``LONG_S``, ``at_start``, ``create_placement_nudge_hooks``,
``turn_ended``, ``record_stay``.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

from core import placement_record, placement_state
from core.awake_clock import awake_time

logger = logging.getLogger(__name__)

#: a turn is long after this many seconds (the awake clock: the machine's sleep is not work)
LONG_S = 20 * 60
#: agent types that only read: the reviewer of one's own change (core/pipeline_expert_agent) and
#: the CLI's own two
_READ_ONLY = frozenset({"pipeline-expert", "Explore", "Plan"})

# keys of the session's hook context; each value but AUDIENCE_KEY's names the ``_turn_id`` it is for
AUDIENCE_KEY = "_placement_audience"    # bool, for the send that runs now
_WRITER = "_placement_writer_turn"      # a sub-agent that can write started in it
_PERSON = "_placement_person_turn"
_CLAIMED = "_placement_claimed_turn"
_STAYED = "_placement_stayed_turn"
_OPEN = "_placement_reminded_turn"      # reminded and not ended yet
_ENDED = "_placement_ended_turn"
_RETRIED = "_placement_retried_turn"    # its check was cut short once

_WHAT = {"subagents": "has started a sub-agent that can write", "long": "has run for over 20 minutes"}


#: what a turn is asked, at its start and on the way
_ASK = ("Name the parts of the work; send out now what stands alone (AGENT R1, s_swarm-out); record what "
        "stays: `\"$SWARM_BACKEND_BIN\" py -m scripts.swarm_out stay --why "
        f"{'|'.join(placement_record.WHY)}` ({' and '.join(placement_record.SPLIT_WHY)} also take --here "
        "\"<the part that needs it>\" --rest \"<where the rest goes>\").")


def reminder(trigger: str, machines: tuple) -> str:
    return (f"[Placement] This turn {_WHAT[trigger]}, and these Hives have room: "
            f"{placement_state.words(machines)}. {_ASK}")


def _decided(ctx: dict, session: Any, turn: str) -> bool:
    """Whether the turn already said where its work runs. Memory only: the dispatch log's rows
    are indexed as they are written (core/swarm_out_dispatch_index)."""
    from core import swarm_out, swarm_out_dispatch_index
    return (ctx.get(_STAYED) == turn or swarm_out.is_sending(session)
            or swarm_out_dispatch_index.sent_since(session, ctx.get("_turn_started_wall") or 0.0))


def _due(ctx: dict, turn: str) -> Optional[tuple[str, tuple]]:
    """(trigger, machines with room) when this turn is to be reminded now, else None."""
    if ctx.get(_CLAIMED) == turn or ctx.get(_PERSON) != turn:
        return None
    began = ctx.get("_turn_started_at")
    if ctx.get(_WRITER) == turn:
        trigger = "subagents"
    elif isinstance(began, (int, float)) and awake_time() - began >= LONG_S:
        trigger = "long"
    else:
        return None
    machines = _room(ctx, turn)
    return (trigger, machines) if machines else None


def _room(ctx: dict, turn: str) -> tuple:
    """The machines with room, when the session may be told of them and *turn* has not said where
    its work runs; else (). Memory only."""
    if ctx.get(AUDIENCE_KEY) is not True:
        return ()
    facts = placement_state.current()
    if facts is None or _decided(ctx, ctx.get("sdk_session_id"), turn):
        return ()
    return facts.machines


async def _has_a_run(ctx: dict) -> bool:
    """The session carries a run, or drives a local pipeline run that is not over."""
    from core import executors, pipeline_human
    from core.restatement_gate import _carries_a_run
    return await _carries_a_run(ctx) or bool(
        await executors.run_in("gate", pipeline_human.owned_runs, ctx.get("sdk_session_id") or ""))


def create_placement_nudge_hooks(ctx: dict) -> tuple[Any, Any]:
    """(the PreToolUse hook that notes a writing sub-agent's start, the PostToolUse hook that
    reminds)."""

    async def count(input_data: Any, tool_use_id: Any, context: Any) -> dict:
        try:
            if input_data.get("tool_name") in ("Agent", "Task") and not input_data.get("agent_id") \
                    and (input_data.get("tool_input") or {}).get("subagent_type") not in _READ_ONLY:
                ctx[_WRITER] = ctx.get("_turn_id")
        except Exception:  # noqa: BLE001 — inject-only: an error means no reminder
            logger.debug("placement_nudge: count failed open", exc_info=True)
        return {}

    async def remind(input_data: Any, tool_use_id: Any, context: Any) -> dict:
        try:
            turn = ctx.get("_turn_id")
            if not turn or input_data.get("agent_id"):
                return {}
            from core.restatement_gate import LEDGER_KEY
            ledger = ctx.get(LEDGER_KEY)
            seen = ledger.peek(input_data.get("tool_use_id") or tool_use_id) if ledger is not None else None
            if seen is not None and seen.person_key is not None:
                ctx[_PERSON] = turn
            due = _due(ctx, turn)
            if due is None:
                return {}
            ctx[_CLAIMED] = turn        # before anything is awaited: parallel calls give one note
            session = ctx.get("sdk_session_id")
            try:
                has_run = await _has_a_run(ctx)
            except asyncio.CancelledError:      # the hook chain's time ran out on it
                if ctx.get(_RETRIED) != turn and ctx.get(_CLAIMED) == turn:
                    ctx[_RETRIED] = turn
                    del ctx[_CLAIMED]
                raise
            if has_run or ctx.get("_turn_id") != turn or ctx.get(_ENDED) == turn:
                return {}
            if _decided(ctx, session, turn):
                del ctx[_CLAIMED]       # a dispatch on its way may still be refused
                return {}
            trigger, machines = due
            ctx[_OPEN] = turn
            _record("reminded", session, turn, trigger=trigger, machines=[m.name for m in machines])
            return {"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                           "additionalContext": reminder(trigger, machines)}}
        except Exception:  # noqa: BLE001 — inject-only: an error means no reminder
            logger.debug("placement_nudge failed open", exc_info=True)
            return {}

    return count, remind


def turn_ended(ctx: Any, turn_id: Optional[str] = None) -> None:
    """The session's turn is over: a reminded one gets its ``ended`` row, once, and one whose
    check still runs is not reminded any more. *turn_id*: the turn meant, when the next may have
    begun already (its start closed this one); none: the one open now. Never waits, never
    raises."""
    if not isinstance(ctx, dict) or (turn_id is not None and turn_id != ctx.get("_turn_id")):
        return
    ctx[_ENDED] = ctx.get("_turn_id")
    turn = ctx.pop(_OPEN, None)
    if turn is not None:
        _record("ended", ctx.get("sdk_session_id"), turn)


def _record(event: str, session: Any, turn: str, **fields: Any) -> None:
    """Write a row on a pool thread, stamped now. Never waits, never raises: a row that cannot
    be written is logged (without an ``ended`` the measure closes the turn by itself)."""
    at = placement_record.stamp()

    def write() -> None:
        try:
            placement_record.append(event, session, turn, at, **fields)
        except Exception:  # noqa: BLE001 — a record, never the turn's problem
            logger.warning("placement_nudge: %s not recorded", event, exc_info=True)
    try:
        from core import executors
        executors.get_pool("io").submit(write)
    except RuntimeError:        # shutting down
        logger.debug("placement_nudge: %s not recorded", event, exc_info=True)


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


async def at_start(session: Optional[str]) -> Optional[dict[str, Any]]:
    """What the turn *session* runs now is asked as its local code work starts
    (``session_worktree create``): ``{"machines": [names], "instruction"}``, or None when no Hive
    has room, the turn already said where its work runs, the session may not be told
    (``AUDIENCE_KEY``) or it carries or drives a run. Nothing is recorded, and the reminder on
    the way still comes when the turn answers nothing."""
    ctx, turn = _running(session)
    machines = _room(ctx, turn) if ctx is not None else ()
    if not machines or await _has_a_run(ctx) or ctx.get("_turn_id") != turn:
        return None
    return {"machines": [m.name for m in machines],
            "instruction": f"Before the first line is written: these Hives have room: "
                           f"{placement_state.words(machines)}. {_ASK}"}


async def record_stay(session: Optional[str], why: str, note: Optional[str] = None,
                      here: Optional[str] = None, rest: Optional[str] = None) -> bool:
    """Record why the work of the turn *session* runs now stays here (``swarm_out stay``), with
    the part that needs this machine or the person and where the rest goes (the caller checked
    ``placement_record.split_missing``); that turn is not reminded any more. False when the
    session runs no turn in this process."""
    ctx, turn = _running(session)
    if ctx is None:
        return False
    said = {k: " ".join((v or "").split()) for k, v in (("note", note), ("here", here), ("rest", rest))}
    await asyncio.to_thread(placement_record.append, "stayed", session, turn, why=why,
                            **{k: v for k, v in said.items() if v})
    ctx[_STAYED] = turn
    return True
