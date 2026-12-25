"""placement_nudge — one reminder in a turn that grew long, to judge again where its work runs.

AGENT.md R1 judges placement when a task arrives, but work becomes long on the way. When a turn
the person started has begun its second sub-agent or has run for ``LONG_S`` while one of their
Hives has room, the next tool result carries one short note: which machines have room, judge
again by R1, and record why with ``swarm_out stay`` for what stays. It never says the work is
wrong or must go out.

Inject-only: never denies, never blocks, ``{}`` on any error. At most once per turn, keyed on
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
``pipeline-expert`` is not counted: a review of one's own change stays here by design.

Public: ``AUDIENCE_KEY``, ``LONG_S``, ``create_placement_nudge_hooks``, ``turn_ended``,
``record_stay``.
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
#: the reviewer of one's own change (core/pipeline_expert_agent)
_NOT_COUNTED = "pipeline-expert"

# keys of the session's hook context; each value but AUDIENCE_KEY's names the ``_turn_id`` it is for
AUDIENCE_KEY = "_placement_audience"    # bool, for the send that runs now
_AGENTS = "_placement_agents"           # (turn, sub-agents started in it)
_PERSON = "_placement_person_turn"
_CLAIMED = "_placement_claimed_turn"
_STAYED = "_placement_stayed_turn"
_OPEN = "_placement_reminded_turn"      # reminded and not ended yet
_ENDED = "_placement_ended_turn"
_RETRIED = "_placement_retried_turn"    # its check was cut short once

_WHAT = {"subagents": "has started several sub-agents", "long": "has run for over 20 minutes"}


def reminder(trigger: str, machines: tuple) -> str:
    return (f"[Placement] This turn {_WHAT[trigger]}, and these Hives have room: "
            f"{placement_state.words(machines)}. Judge again by AGENT R1 what stands alone and send that "
            "out (s_swarm-out). For what stays here, record why: `\"$SWARM_BACKEND_BIN\" py -m "
            f"scripts.swarm_out stay --why {'|'.join(placement_record.WHY)}`. Staying is often right.")


def _started(ctx: dict, turn: Any) -> int:
    held = ctx.get(_AGENTS)
    return held[1] if held and held[0] == turn else 0


def _decided(ctx: dict, session: Any, turn: str) -> bool:
    """Whether the turn already said where its work runs. Memory only: the dispatch log's rows
    are indexed as they are written (core/swarm_out_dispatch_index)."""
    from core import swarm_out, swarm_out_dispatch_index
    return (ctx.get(_STAYED) == turn or swarm_out.is_sending(session)
            or swarm_out_dispatch_index.sent_since(session, ctx.get("_turn_started_wall") or 0.0))


def _due(ctx: dict, turn: str) -> Optional[tuple[str, tuple]]:
    """(trigger, machines with room) when this turn is to be reminded now, else None."""
    if ctx.get(_CLAIMED) == turn or ctx.get(_PERSON) != turn or ctx.get(AUDIENCE_KEY) is not True:
        return None
    began = ctx.get("_turn_started_at")
    if _started(ctx, turn) >= 2:
        trigger = "subagents"
    elif isinstance(began, (int, float)) and awake_time() - began >= LONG_S:
        trigger = "long"
    else:
        return None
    facts = placement_state.current()
    if facts is None or not facts.machines or _decided(ctx, ctx.get("sdk_session_id"), turn):
        return None
    return trigger, facts.machines


async def _has_a_run(ctx: dict) -> bool:
    """The session carries a run, or drives a local pipeline run that is not over."""
    from core import executors, pipeline_human
    from core.restatement_gate import _carries_a_run
    return await _carries_a_run(ctx) or bool(
        await executors.run_in("gate", pipeline_human.owned_runs, ctx.get("sdk_session_id") or ""))


def create_placement_nudge_hooks(ctx: dict) -> tuple[Any, Any]:
    """(the PreToolUse hook that counts sub-agent starts, the PostToolUse hook that reminds)."""

    async def count(input_data: Any, tool_use_id: Any, context: Any) -> dict:
        try:
            if input_data.get("tool_name") in ("Agent", "Task") and not input_data.get("agent_id") \
                    and (input_data.get("tool_input") or {}).get("subagent_type") != _NOT_COUNTED:
                turn = ctx.get("_turn_id")
                ctx[_AGENTS] = (turn, _started(ctx, turn) + 1)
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


async def record_stay(session: Optional[str], why: str, note: Optional[str] = None) -> bool:
    """Record why the work of the turn *session* runs now stays here (``swarm_out stay``);
    that turn is not reminded any more. False when the session runs no turn in this process."""
    from core import session_registry
    from core.session_unit import SessionState
    router = session_registry.session_router
    unit = router.get_unit(session) if router is not None and session else None
    ctx = getattr(unit, "_hook_session_context", None)
    turn = ctx.get("_turn_id") if isinstance(ctx, dict) else None
    if not turn or unit.state not in (SessionState.STREAMING, SessionState.WAITING_INPUT):
        return False
    note = " ".join((note or "").split())
    await asyncio.to_thread(placement_record.append, "stayed", session, turn, why=why,
                            **({"note": note} if note else {}))
    ctx[_STAYED] = turn
    return True
