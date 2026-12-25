"""restatement_gate — a person's turn opens with a sentence, not a tool call.

AGENT.md § Assumptions / Plan: before the first tool call of a task, the agent says in
one plain sentence, in the user's language, how it reads the request (the chat shows
that sentence as "Understanding"). This PreToolUse hook makes the rule deterministic:
when the first tool call of a turn the person typed comes with no non-empty text
before it (thinking does not count), the call is refused once with the reason; the
agent writes the sentence and calls again. Each person message is refused at most
once (keyed by that message's id), and only its first tool call is looked at, so the
second call of the turn always goes through.

Where the facts come from (measured against the real Claude CLI, 2.1.301):

- The transcript file is NOT a source: when PreToolUse fires, neither the text block
  nor the tool_use of the assistant message being run is in the JSONL yet.
- The CLI's stdout is: the text block's assistant frame and then the tool_use frame
  are written before the hook's control request. ``CliStreamReader`` is the one
  in-order consumer of those frames (core/cli_stream_reader.py), so it feeds a
  ``TurnTextLedger``: per segment (from the last user message the CLI consumed),
  whether a non-empty main-agent text block arrived, and, for every main-agent
  tool_use, what was true when it arrived. The hook waits (bounded by
  ``SEEN_WAIT_S``) until the reader has seen its own tool_use id: the reader task and
  the hook run on one event loop, and the SDK's stdout loop puts the frames into the
  reader's stream before it reads the hook request after them.

Whose turn it is comes from existing markers, never from the message text:

- ``input_origin == "person"`` (routers/chat.py ``_input_origin``): the router gives
  the message's id to the claim (``person_key``), on a send and on a steer; a queued
  message of the person's, delivered later by the drain or coalesced into another
  send, is found by its row id in the provenance its send recorded
  (``session_inputs.person_message_ids``). Every other message (a Swarm Out wake, an
  App note, a Bot, a job, a channel turn, an api-error or leak continuation, compact, a
  turn the CLI started itself) carries no key, so its tool calls are never looked at.
- A sub-agent's call carries ``agent_id`` in the hook input (measured); it is passed.
- A session nobody watches (``agent_config["unattended"]``) gets no hook; a session
  that carries a run (a Project Agent pin, a Hive work order's task environment) is
  passed.

Fails open: any error, an unseen tool id after the wait, or no ledger approves.
"""
from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Callable, Optional

from claude_agent_sdk import TextBlock, ToolUseBlock

logger = logging.getLogger(__name__)

LEDGER_KEY = "_turn_text_ledger"
#: How long the hook waits for the reader to show it its own tool_use. The frame is
#: already in the SDK's stream when the hook is asked; this bounds a reader that died.
SEEN_WAIT_S = 2.0
_KEEP = 256  # tool ids / refused messages remembered (one session's recent turns)

REASON = (
    "Not run. This is the first tool call of the user's turn and you have not written "
    "any text yet. First say in one sentence, in the user's language, how you "
    "understand their request; then call the tool again. (AGENT.md § Assumptions / "
    "Plan, checked by restatement_gate; it refuses once per user message.)"
)


@dataclass(frozen=True)
class ToolSeen:
    """What held when the reader saw one main-agent tool_use."""
    person_key: Optional[str]  # the person's message this segment answers, else None
    text_before: bool  # a non-empty text block came before it in the segment
    first: bool  # no tool_use came before it in the segment


class TurnTextLedger:
    """Fed by the stream reader (its task), read by the hook (same event loop)."""

    def __init__(self) -> None:
        self._key: Optional[str] = None
        self._text = False
        self._tools = 0
        self._seen: "OrderedDict[str, ToolSeen]" = OrderedDict()
        self._waiters: dict[str, asyncio.Event] = {}
        self._refused: "OrderedDict[str, None]" = OrderedDict()

    # ── reader side ───────────────────────────────────────────────────

    def start(self, person_key: Optional[str]) -> None:
        """The CLI consumed a user message (or opened a turn of its own): a new
        segment begins. A message written again (a retry) starts one too; its key
        keeps it from being refused twice."""
        self._key = person_key
        self._text = False
        self._tools = 0

    def observe(self, msg: Any) -> None:
        """A main-agent assistant frame, in stream order."""
        for block in getattr(msg, "content", None) or []:
            if isinstance(block, TextBlock):
                if isinstance(block.text, str) and block.text.strip():
                    self._text = True
            elif isinstance(block, ToolUseBlock):
                tid = block.id
                if not isinstance(tid, str) or not tid:
                    continue
                self._seen[tid] = ToolSeen(self._key, self._text, self._tools == 0)
                self._tools += 1
                while len(self._seen) > _KEEP:
                    self._seen.popitem(last=False)
                ev = self._waiters.pop(tid, None)
                if ev is not None:
                    ev.set()

    # ── hook side ─────────────────────────────────────────────────────

    def peek(self, tool_use_id: Any) -> Optional[ToolSeen]:
        """The record of *tool_use_id* when the reader has seen it, else None. Never waits
        (core/placement_nudge reads it after the tool ran)."""
        return self._seen.get(tool_use_id)

    async def seen(self, tool_use_id: str, wait: Optional[float] = None) -> Optional[ToolSeen]:
        """The record of *tool_use_id*, waiting up to *wait* s for the reader to get
        to it; None if it never does."""
        got = self._seen.get(tool_use_id)
        if got is not None:
            return got
        ev = self._waiters.setdefault(tool_use_id, asyncio.Event())
        try:
            await asyncio.wait_for(ev.wait(), timeout=SEEN_WAIT_S if wait is None else wait)
        except asyncio.TimeoutError:
            return None
        finally:
            if self._waiters.get(tool_use_id) is ev and not ev.is_set():
                del self._waiters[tool_use_id]
        return self._seen.get(tool_use_id)

    def refuse_once(self, person_key: str) -> bool:
        """True the first time for *person_key* (and records it), False after."""
        if person_key in self._refused:
            return False
        self._refused[person_key] = None
        while len(self._refused) > _KEEP:
            self._refused.popitem(last=False)
        return True


def ledger_for(session_context: Any) -> Optional[TurnTextLedger]:
    """The session's ledger (created on first use); None without a hook context."""
    if not isinstance(session_context, dict):
        return None
    led = session_context.get(LEDGER_KEY)
    if not isinstance(led, TurnTextLedger):
        led = TurnTextLedger()
        session_context[LEDGER_KEY] = led
    return led


async def _carries_a_run(session_context: dict) -> bool:
    """A session started for a run: a Hive work order's (its task environment) or one
    pinned to a Project Agent (a dispatched task, whose pipeline run exists first)."""
    from core.session_router import TASK_ENV_KEY
    if session_context.get(TASK_ENV_KEY):
        return True
    from core.project_agent_session import current_pin
    return await current_pin(session_context) is not None


def create_restatement_gate(
    session_context: dict, skip_tools: tuple[str, ...] = (),
) -> Callable[..., Any]:
    """Factory: the PreToolUse hook. *skip_tools*: tools another registration of the
    same hook decides (each call is decided by exactly one)."""

    async def restatement_gate(input_data: dict[str, Any], tool_use_id: Optional[str],
                               context: Any) -> dict[str, Any]:
        try:
            if not isinstance(input_data, dict) or input_data.get("agent_id"):
                return {}
            if input_data.get("tool_name") in skip_tools:
                return {}
            led = session_context.get(LEDGER_KEY)
            if not isinstance(led, TurnTextLedger):
                return {}
            tid = input_data.get("tool_use_id") or tool_use_id
            if not isinstance(tid, str) or not tid:
                return {}
            seen = await led.seen(tid)
            if seen is None:
                logger.info("[RESTATE] tool_use %s not seen by the stream reader; passed", tid[:24])
                return {}
            if seen.person_key is None or seen.text_before or not seen.first:
                return {}
            if await _carries_a_run(session_context):
                return {}
            if not led.refuse_once(seen.person_key):
                return {}
            logger.info("[RESTATE] first tool call of a person turn with no text: refused once")
            return {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": REASON,
                }
            }
        except Exception:  # noqa: BLE001 — a guard that breaks never blocks the user
            logger.exception("restatement_gate failed; passed")
            return {}

    return restatement_gate
