"""Streaming Orchestrator — owns SDK response streaming and event formatting.

Extracted from session_unit.py as part of the strangler-fig refactoring.
This module contains the core streaming loop (~890 LOC):
- _stream_response(): sends query to SDK, reads response stream
- _read_formatted_response(): parses SDK messages into SSE events

Architecture:
- StreamingOrchestrator holds a parent reference to SessionUnit
- All SessionUnit state is accessed via self._parent.X
- SessionUnit retains a thin delegation method for _read_formatted_response
  (used by continue_with_permission and test files)
- Future: replace self._parent.X with typed callbacks for full decoupling

Design doc: Knowledge/Designs/2026-06-18-session-unit-strangler-fig-extraction-design.md
"""

from __future__ import annotations

import asyncio
import logging
import time
from core.awake_clock import awake_time  # liveness durations exclude sleep
import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any, AsyncIterator, Optional

from . import executors
from . import pipeline_stage_events as _pse
from . import prompt_parts
from . import swarm_out_card as _swarm_out_card
from . import swarm_out_plan_card as _swarm_out_plan_card
from . import turn_products as _turn_products
from .compaction_guard import EscalationLevel
from .process_compat import probe_pid
from .cli_stream_reader import SteerRead, TurnAbandoned
from .session_healing import get_process_rss_mb
from .stream_rate import StreamRateMeter
from .ui_actions import (
    build_ui_command_event,
    folder_refusal,
    UI_ACTION_FULL_TOOL_NAME,
)

if TYPE_CHECKING:
    from .session_unit import SessionUnit

logger = logging.getLogger(__name__)


def _is_blank_api_result(
    *,
    content_emitted: bool,
    is_error: bool,
    interrupted: bool,
    output_tokens: int,
    subtype: str,
) -> bool:
    """True when a non-error ResultMessage produced NOTHING renderable → retry.

    The "前端没渲染、后端正常" (blank turn) signature: the SDK returned a clean
    ResultMessage but no assistant content reached the user. By the time the
    orchestrator evaluates this, the error subtypes have already returned/raised
    upstream (``error_max_turns`` → turn_limit_reached; ``error_during_execution``
    / ``is_error`` → error path), so ``subtype`` here is only ever ``""`` or
    ``"success"`` — BOTH warrant a retry when empty.

    The original guard only fired on an empty subtype (``not subtype``), which let
    a ``subtype="success"`` envelope with 0 output tokens slip through silently.
    Observed live (run_7cf9da85 follow-up): session 2e87b27f, 2026-06-26 17:43 —
    a 68s turn returned input=0/output=0, subtype=success, no content; it passed
    both empty-guards, transitioned cleanly to IDLE, and the user saw a blank turn
    with no retry. This predicate is shared verbatim by the orchestrator guard and
    its regression test so the two can never drift (the project's recurring
    mirror-drift trap).

    Args mirror the orchestrator's locals at the result point. Returns True only
    for the blank-success/blank-empty case; any streamed content, any output
    tokens, an interrupt, an error, or an unrecognised subtype → False (do not
    retry).
    """
    return (
        not content_emitted
        and not is_error
        and not interrupted
        and output_tokens == 0
        and subtype in ("", "success")
    )


def _thought_ms(since: Optional[float], message: Any) -> dict:
    """``{"durationMs": n}``: how long the thought ending now took to write, from its
    block's start on the stream (stored with it, so a reload shows the same time). Empty
    for a sub-agent's thought or one whose start was not streamed."""
    if since is None or getattr(message, "parent_tool_use_id", None):
        return {}
    return {"durationMs": max(0, int((awake_time() - since) * 1000))}


def _is_injected_turn(unit: Any) -> bool:
    """True when the unit's current turn is CLI-initiated (the reader's
    ``injected`` stream, run by the session's sink), not a message we sent."""
    ts = getattr(unit, "_turn_stream", None)
    return getattr(ts, "kind", None) == "injected"


# What the read loop's SDK read returns when the turn's stream is exhausted.
_STREAM_END = object()


# ═══════════════════════════════════════════════════════════════════
# StreamingOrchestrator — Phase 2 (logic migrated, parent ref access)
# ═══════════════════════════════════════════════════════════════════


_TRANSIENT_API_ERROR_RE = __import__("re").compile(
    r"^\s*API Error:\s*(?:5\d\d|429)\b|overloaded|is unable to process your request|service.?unavailable",
    __import__("re").IGNORECASE)


async def _api_error_wait(seconds: float) -> None:
    """The backoff before an API-error continuation (a hook for tests)."""
    await asyncio.sleep(seconds)


_API_ERROR_LINE_RE = __import__("re").compile(r"^\s*API Error\b")


def _is_api_error_line(text: Any) -> bool:
    """The CLI's synthetic error line for a failed model request ("API Error: 400 ...",
    "API Error: Could not load AWS credentials")."""
    return isinstance(text, str) and bool(_API_ERROR_LINE_RE.match(text))


def _is_transient_api_error_text(text: Any) -> bool:
    """The CLI's error line for a transient model-service failure (5xx, 429,
    overloaded), e.g. "API Error: 503 Bedrock is unable to process your request"."""
    return isinstance(text, str) and bool(_TRANSIENT_API_ERROR_RE.search(text[:300]))


async def write_user_message(
    unit: Any, content: Any, *, kind: str, session_id: Optional[str] = None,
) -> Any:
    """Write one user message to the CLI and return the stream of its turn.

    The only place a user message reaches the CLI (a send, a leak
    continuation, compact). With a stream reader the turn is CLAIMED before
    the write, under a fresh server-side uuid the CLI echoes back, so the
    reader hands this caller exactly that turn's frames (I2), and the claim
    becomes the unit's ``_turn_stream`` (what ``_turn_iter`` reads, also after
    a WAITING_INPUT pause). Without one (a test fake set as ``_client``) it
    writes as before and returns ``client.receive_response()``.

    The quiescence gate (I3) is applied by the callers that START a turn
    (``send``, ``compact``); a leak continuation is written right after its own
    turn's result, inside the same user turn, and is not gated.
    """
    client = unit._client
    reader = getattr(unit, "_stream_reader", None)
    if reader is None:
        if isinstance(content, list):
            async def _multimodal_gen():
                yield {
                    "type": "user",
                    "message": {"role": "user", "content": content},
                    # Always None — the tool-result routing path was removed
                    # when continue_with_answer migrated to
                    # _read_formatted_response(). Kept for the SDK message shape.
                    "parent_tool_use_id": None,
                }
            await client.query(_multimodal_gen())
        elif session_id is not None:
            await client.query(prompt=content, session_id=session_id)
        else:
            await client.query(content)
        if kind == "human":
            prompt_parts.delivered(unit)
        return client.receive_response()

    msg_uuid = str(uuid.uuid4())
    notif_mark = None
    if kind in ("human", "compact"):
        # The gate that admitted this turn recorded what it saw; use it once, and
        # only if it is this reader's (a respawn or retry makes a new reader).
        gate = getattr(unit, "_gate_mark", None)
        unit._gate_mark = None
        if gate is not None and gate[0] is reader:
            notif_mark = gate[1]
    # a person's message carries its id to the reader (core/restatement_gate); only a
    # send is one: a continuation or compact in the person's turn is not their words
    person_key = getattr(unit, "_turn_person_key", None) if kind == "human" else None
    claim = reader.claim(msg_uuid, kind, notif_mark=notif_mark, person_key=person_key)
    message = {
        "type": "user",
        "message": {"role": "user", "content": content},
        "parent_tool_use_id": None,
        "uuid": msg_uuid,
    }
    if session_id is not None:
        message["session_id"] = session_id

    async def _one():
        yield message

    try:
        await client.query(_one())
    except BaseException:
        reader.drop_claim(msg_uuid)
        raise
    if kind == "human":
        prompt_parts.delivered(unit)      # "What Swarm sees": what the message carried is given now
    unit._turn_stream = claim
    return claim


def _ignored_product(abs_path: str, ws_root) -> bool:
    """ProductRegistry.is_ignored_product for the emit gates (blocking; run on io)."""
    from core.product_registry import ProductRegistry
    return ProductRegistry(ws_root).is_ignored_product(abs_path)


class StreamingOrchestrator:
    """Owns SDK response streaming and event formatting logic.

    Architecture:
    - Holds a reference to the parent SessionUnit
    - _stream_response() and _read_formatted_response() live here
    - All SessionUnit state accessed via self._parent.X
    - stream_query() is the public entry point

    Entry points:
    - stream_query(): called by SessionUnit.send(), _retry_with_resume(),
      _handle_buffer_overflow(), continue_with_answer()
    - _read_formatted_response(): called via SessionUnit delegation stub
      by continue_with_permission() and test files

    Future: replace self._parent.X with typed callbacks for full decoupling.
    """

    # No __slots__ — allows unittest.mock.patch.object() on instances.
    # Memory cost is negligible (one instance per session).

    # Leak dead-end continuation (see the ResultMessage branch). Consecutive
    # in-process retries allowed without a real tool_use: one corrective
    # message recovered ~90% of leaks in past transcripts, two ≈99%.
    _MAX_LEAK_CONTINUATIONS = 2
    # A transient API error (Bedrock 5xx / 429 / overloaded) that ends a turn the
    # model was already working on: continue it on the same CLI after a short wait,
    # instead of ending it with an error the user has to answer with "continue".
    _MAX_API_ERROR_CONTINUATIONS = 2
    _API_ERROR_BACKOFF_S = (5.0, 15.0)
    _API_ERROR_CONTINUATION_PROMPT = (
        "The last model request failed with a temporary server error, so your "
        "previous step was not completed. Continue the task from where you stopped."
    )
    # Descriptive only — it MUST NOT contain tool-call markup (that markup in
    # context is what primes the leak). Modeled on the CLI's own message for
    # the stop_reason=tool_use shape, which reliably gets a real tool_use.
    _LEAK_CONTINUATION_PROMPT = (
        "Your last tool call was written as plain text, so it was not "
        "executed. Retry it now as a real tool call and continue the task."
    )

    def __init__(self, parent: "SessionUnit") -> None:
        """Initialize with parent SessionUnit reference.

        Args:
            parent: The owning SessionUnit instance. All field accesses go
                through self._parent.X until Phase 3 decouples via callbacks.
        """
        self._parent = parent
        self._session_id = parent.session_id
        # Per-TURN tool bookkeeping (tool_use_id -> ...), carried across the
        # pause of a permission / AskUserQuestion: the tool_use arrives in the
        # send stream, its result in the continue stream (a second
        # _read_formatted_response call). As locals they were empty in the
        # continuation, so the approved call's result was dropped and the turn
        # rendered as "Stopped". Reset at a new query and at the turn's result.
        self._turn_carry: dict[str, dict] = self._new_turn_carry()
        # (iterator, future) of the read loop's one pending SDK read.
        self._sdk_read: "Optional[tuple[Any, asyncio.Future]]" = None

    @staticmethod
    def _new_turn_carry() -> dict[str, dict]:
        return {
            "pending_file_changes": {}, "pending_file_deletes": {},
            "tool_names": {}, "tool_parent": {},
            "task_parent": {}, "subagent_last": {}, "pending_stage_watch": {},
            "background_agents": {}, "agent_inputs": {}, "product_candidates": {},
            "pending_dispatch_watch": {}, "bash_since": {},
            # plan ids that have a plan card in this turn (its next card is compact)
            "plans_drawn": {},
        }

    def reset_turn_carry(self) -> None:
        """Forget the previous turn's unmatched tool ids (new turn starts), and a
        pending read of an earlier turn's stream."""
        self._turn_carry = self._new_turn_carry()
        self._discard_sdk_read()

    async def stream_query(
        self,
        query_content: Any,
    ) -> AsyncIterator[dict]:
        """Stream a query through the SDK and yield formatted SSE events.

        Public entry point — replaces direct SessionUnit._stream_response() calls.
        Delegates to self._stream_response() which owns the query send logic.

        Args:
            query_content: User message text (str) or multimodal blocks (list).

        Yields:
            Formatted SSE event dicts (text_delta, thinking_delta, tool_use, etc.)
        """
        async for event in self._stream_response(query_content):
            yield event

    # From this many leaks in one SDK session (counted since its transcript was
    # last cleaned) the history is treated as poisoned → clean + restart.
    _LEAK_RESTART_THRESHOLD = 2

    def _count_leak(self) -> None:
        """Count a leak against the CURRENT SDK session; a new SDK session id
        starts from zero (its history is a different transcript)."""
        parent = self._parent
        sid = parent._sdk_session_id
        if getattr(parent, "_leak_sid", None) != sid:
            parent._leak_sid = sid
            parent._leak_count = 0
        parent._leak_count = getattr(parent, "_leak_count", 0) + 1

    def _should_restart_for_leak(self, message: Any) -> bool:
        """True when this leaked message should trigger the clean restart."""
        from claude_agent_sdk import ToolUseBlock

        parent = self._parent
        if getattr(parent, "_leak_count", 0) < self._LEAK_RESTART_THRESHOLD:
            return False
        if not getattr(parent, "_leak_restart_eligible", False):
            return False  # not the primary send() stream, or already used
        if not parent._sdk_session_id:
            return False  # nothing to --resume
        if any(isinstance(b, ToolUseBlock) for b in message.content):
            return False  # a real call is in flight — never cut it off
        if parent._open_tool_uses:
            return False
        if parent._interrupted or getattr(parent, "_user_stopped_current_turn", False):
            return False
        return True

    # Continuation after a glitch-prefix restart. The tool call DID run, so this
    # must not say it failed. No tool-call markup and no glitch word in it.
    _GLITCH_CONTINUATION_PROMPT = "Continue the task where you left off."

    # Continuation after an overflow shed (core.transcript_media). The rejected
    # request never reached the model, so nothing of the step ran.
    _MEDIA_SHED_CONTINUATION_PROMPT = (
        "Your last request was rejected because the conversation was larger than the "
        "model's request size limit, so the previous step did not run. The oldest "
        "images and documents were removed from the history to make it fit; each is "
        "marked where it was, and the files themselves are unchanged. Tell the user "
        "in one sentence that older images were dropped from the conversation, then "
        "continue the task from where you stopped. Read an image again only if you "
        "still need it."
    )

    # Continuation after a damaged image was dropped (core.transcript_media).
    _UNREADABLE_MEDIA_CONTINUATION_PROMPT = (
        "Your last request was rejected because an image in the conversation was damaged, "
        "so the previous step did not run. That image was removed from the history and is "
        "marked where it was; the file itself is unchanged. Tell the user in one sentence, "
        "then continue the task from where you stopped. Read the image again only if you "
        "still need it."
    )

    def _should_restart_for_overflow(self) -> bool:
        """True when an overflow (or a damaged image) on this turn may shed media and resume once."""
        parent = self._parent
        if not getattr(parent, "_media_shed_eligible", False):
            return False  # not the primary send() stream, or already shed this message
        if not parent._sdk_session_id:
            return False  # nothing to --resume
        if parent._interrupted or getattr(parent, "_user_stopped_current_turn", False):
            return False
        return True

    def _should_restart_for_glitch(self) -> bool:
        """True at a tool-result boundary where the glitch restart is safe."""
        parent = self._parent
        if not getattr(parent, "_leak_restart_eligible", False):
            return False  # not the primary send() stream, or budget used
        if not parent._sdk_session_id:
            return False  # nothing to --resume
        if parent._open_tool_uses:
            return False  # a tool is still running — never cut it off
        if getattr(parent, "_pending_tool_use_id", None) is not None:
            return False  # an AskUserQuestion / approval is outstanding
        from core.permission_manager import permission_manager as pm
        if self._next_open_prompt(pm, self._board_keys()) is not None:
            return False  # one is open and about to be shown
        if parent._interrupted or getattr(parent, "_user_stopped_current_turn", False):
            return False
        return True

    def _turn_over(self) -> bool:
        """The turn's result was read: the unit goes IDLE. False when it is past the turn
        already: a Stop pressed just as the turn finished recycles the process while the
        result is still being handled, and the steer fallback left it COLD. Its state is
        then left alone (a transition from there would end the turn in an error and drop the
        id the conversation resumes with)."""
        from core.session_unit import SessionState
        if self._parent.state not in (SessionState.STREAMING, SessionState.WAITING_INPUT):
            return False
        self._parent._transition(SessionState.IDLE)
        return True

    def _record_token_usage_bg(self, message: Any) -> None:
        """Fire-and-forget usage accounting of one CLI result, on every path that sees
        one (the normal end, the turn limit, an SDK error, a leak continuation, a
        degeneration abort): its tokens were spent whether or not the result is
        forwarded. Writes the usage ledger (core/usage_accounting: per model, each
        result the increase over the previous result of the same process), the one
        record of spend every reader uses. The ledger reads
        the result itself (its ``model_usage``, which counts sub-agents too; the first
        result of a resumed process, whose totals include the restored history, is
        told apart by ``resumed``)."""
        # once per result, whichever paths see it (the result branch records it first)
        if getattr(message, "_swarm_usage_recorded", False):
            return
        try:
            message._swarm_usage_recorded = True
        except Exception as e:  # noqa: BLE001 — a result type that takes no attribute: record anyway
            logger.debug("usage-recorded mark not settable on %s: %s", type(message).__name__, e)
        parent = self._parent
        try:
            from core import usage_accounting
            usage_accounting.record_sync(usage_accounting.cli_results.rows(
                message, session_id=parent.session_id, pid=getattr(parent, "pid", None),
                surface="channel" if getattr(parent, "is_channel_session", False) else "chat",
                default_model=getattr(parent, "_model_name", None),
                resumed=bool(getattr(parent, "_spawned_with_resume", False))))
        except Exception:
            logger.debug("_record_token_usage_bg: usage ledger not written", exc_info=True)

    def _pipeline_stage_snapshot(self) -> dict:
        """Session-scoped ``run_id → last-seen stage state`` (pipeline_stage_events).

        The baseline every stage diff is taken against. Session-scoped (lazily on the
        parent SessionUnit) rather than per turn, so a
        pipeline that spans several turns never repeats a stage row, and two
        artifact_cli calls in one message that both see the same transition emit it
        once: the first result advances the snapshot, the second diffs against it."""
        snap = getattr(self._parent, "_pipeline_stage_snapshot_map", None)
        if snap is None:
            snap = {}
            self._parent._pipeline_stage_snapshot_map = snap
        return snap

    async def _watch_pipeline_stage_call(self, run_id: str) -> None:
        """Seed the snapshot for a run this session has not seen yet, at its tool_use
        — normally before the CLI has written run.json — so the first diff only shows
        what this call changed, not every stage the run finished earlier. (The CLI runs
        the tool on its own, so the order is not guaranteed; if the write wins, that one
        row is missed, never duplicated.) A run already in the snapshot needs no read.
        Fail-safe: any error leaves the run unseeded, and the result then only seeds
        (see _pipeline_stage_events) — a missing baseline never replays history."""
        snap = self._pipeline_stage_snapshot()
        if run_id in snap:
            return
        try:
            state = await executors.run_in("io", _pse.read_stage_state, run_id)
        except Exception as e:  # noqa: BLE001 — a display aid must never break the turn
            logger.warning("pipeline stage pre-read failed for %r: %s", run_id, e)
            return
        if state is not None:
            snap[run_id] = state

    async def _pipeline_stage_events(self, run_id: str) -> list[dict]:
        """After a SUCCESSFUL artifact_cli call: re-read run.json (the authority — the
        command string proves nothing), diff its stages against the session snapshot,
        advance the snapshot, and return one ``assistant`` event carrying a
        ``pipeline_stage`` block per newly finished stage ([] when nothing changed),
        plus one ``file_changed`` (kind=knowledge) per run document a finished stage
        wrote, and a ``pipeline_summary`` block when the run turned completed.

        The event goes through the normal assistant path, so session_router persists
        it as its own row and the chat shows it in place after a reload. Fail-safe:
        any error → [] and the turn continues."""
        try:
            after = await executors.run_in("io", _pse.read_stage_state, run_id)
            if after is None:
                return []
            snap = self._pipeline_stage_snapshot()
            before = snap.get(run_id)
            snap[run_id] = after
            at = datetime.now().astimezone().isoformat()
            blocks: list[dict] = []
            # The run's alignment (its requirement and plan), once per run per
            # TURN, the first time a call names a run still in progress: a turn
            # that continues a run (an answered question, "continue") shows what it
            # is working on and the plan its stages follow. send() admission resets
            # the set (SessionUnit._pipeline_runs_announced).
            announced = getattr(self._parent, "_pipeline_runs_announced", None)
            if announced is None:
                announced = self._parent._pipeline_runs_announced = set()
            if run_id not in announced and after.get("status") in (None, "running"):
                announced.add(run_id)
                rb = _pse.run_block(run_id, after, at)
                if rb:
                    blocks.append(rb)
            if before is not None:
                # No baseline (the pre-read failed or found no run.json): seed only.
                # Diffing against nothing would emit every stage already finished.
                # Off the event loop: it reads the evaluate/deliver artifacts (Gate 0/2 rows).
                blocks += await executors.run_in("io", _pse.new_stage_blocks, run_id, before, after, at)
            # What needs the user comes once the run's change has landed (attention_due):
            # a card built at DELIVER would be partial, and the landing can still be
            # refused after it.
            if before is not None and _pse.attention_due(before, after):
                ab = await executors.run_in("io", _pse.attention_block, run_id, after, at)
                if ab:
                    blocks.append(ab)
            # The stage's run documents (REQUIREMENTS / DESIGN_SPEC / REVIEW, FIXING_SPEC, REPORT) ride on its
            # row and opens in the Canvas as a knowledge file (pipeline_stage_events.STAGE_DOCS).
            docs = await executors.run_in("io", _pse.attach_stage_docs, blocks, after)
            # The run's execution summary, once, when run.json first reaches an end
            # status (however it ended; a direct run too). failed -> abandoned is not
            # a second ending.
            if (before is not None and before.get("status") not in _pse.RUN_END_STATUSES
                    and after.get("status") in _pse.RUN_END_STATUSES):
                sb = await executors.run_in("io", _pse.summary_block, run_id, after, at)
                if sb:
                    blocks.append(sb)
        except Exception as e:  # noqa: BLE001 — a display aid must never break the turn
            logger.warning("pipeline stage emit failed for %r: %s", run_id, e)
            return []
        if not blocks:
            return []
        # Not model output: _content_emitted (zombie/empty-turn detection) is left alone.
        events: list[dict] = [{"type": "assistant", "content": blocks, "model": None}]
        events += [{"type": "file_changed", "path": d["path"], "absolutePath": d["absolutePath"],
                    "operation": "written", "relevance": "deliverable", "kind": "knowledge"}
                   for d in docs]
        return events

    async def _bash_card_events(self, watch: Optional[tuple[str, float]], since: float,
                                content: Any) -> list[dict]:
        """The cards a Bash call's result draws, each one a persisted assistant event like
        a pipeline stage row. Which tasks the call sent is decided by the dispatch log
        rows this session sent while it ran (core/swarm_out_dispatch_index: their
        ``dispatch_id`` and ``dispatched_from``), whatever the command looked like, so a
        wrapper script's dispatches show like a literal one's.

        1. A literal call (*watch*: ``swarm_out_card.watched``) first gets its own cards:
           a plan call (``swarm_out_plan_card.watched``: ``plan write|dispatch``,
           ``dispatch-many``) its plan card (``swarm_out_plan_card.cards``: what went
           out checked in the log, each row claimed by id, then the plan's other rows
           of the call's window); a dispatch call (``swarm_out_card.dispatch_watched``)
           its dispatch cards (``swarm_out_card.cards``: its log row, or a refusal /
           "not sure"), each claiming its dispatch or run id; one an overlapping call
           already drew is dropped. A "not sure" card claims the rows it may stand for
           (its literal ``--title``), so the same task is not also drawn as sent.
        2. Every row of this session sent within ``[since - skew, now]`` that nothing
           claimed is claimed and drawn from the log (``swarm_out_card.cards_of_claimed``;
           a Swarm Run child's row draws its run's card once, a plan's rows one plan
           card). A session with no rows costs one dict lookup; the claim is an
           in-memory filter (no I/O); only drawing reads the log, off the event loop in
           the io pool.

        The second plan card of one plan in a turn is ``compact`` (its head line only:
        the graph is in the card above); the turn's ``plans_drawn`` remembers them.

        Fail-safe: an error -> the cards drawn so far (the turn goes on); what a failed
        draw claimed stays claimed and is drawn at the session's next Bash result
        (``swarm_out_dispatch_index.undrawn``)."""
        from . import swarm_out_dispatch_index as _index
        sid = self._session_id
        blocks: list[dict] = []
        if watch is not None and _swarm_out_plan_card.watched(watch[0]):
            try:
                from .turn_products import result_text
                blocks += await executors.run_in("io", _swarm_out_plan_card.cards, watch[0], result_text(content),
                                                 watch[1], sid)
            except Exception as e:  # noqa: BLE001 — a display aid must never break the turn
                logger.warning("plan card failed: %s", type(e).__name__)
        if watch is not None and _swarm_out_card.dispatch_watched(watch[0]):
            command, seen = watch
            try:
                from .turn_products import result_text
                got = await executors.run_in("io", _swarm_out_card.cards, command, result_text(content), seen,
                                             sid)
            except Exception as e:  # noqa: BLE001 — a display aid must never break the turn
                logger.warning("dispatch card failed: %s", type(e).__name__)
                got = []
            for block in got:
                key = block.get("dispatchId") if block.get("type") == _swarm_out_card.BLOCK_TYPE \
                    else block.get("runId")
                if key and not _index.mark(sid, key):
                    continue                  # an overlapping call drew this dispatch's card
                blocks.append(block)
                if block.get("type") == _swarm_out_card.BLOCK_TYPE and block.get("maybeSent"):
                    _index.claim(sid, seen, time.time(), title=_swarm_out_card.literal_title(command))
        if _index.has(sid):
            ids, runs, plans = _index.claim(sid, since, time.time())
            if ids or runs or plans:
                try:
                    blocks += await executors.run_in("io", _swarm_out_card.cards_of_claimed, ids, runs, plans)
                except Exception as e:  # noqa: BLE001 — a display aid must never break the turn
                    _index.undrawn(sid, ids, runs, plans)
                    logger.warning("dispatch card from the log failed: %s", type(e).__name__)
        drawn = self._turn_carry.setdefault("plans_drawn", {})
        for block in blocks:
            if block.get("type") == _swarm_out_plan_card.BLOCK_TYPE:
                if block.get("planId") in drawn:
                    block["compact"] = True
                drawn[block.get("planId")] = True
        return [{"type": "assistant", "content": [block], "model": None} for block in blocks]

    def _clear_completed_sub_agents(self, message: Any) -> None:
        """Remove tracking entries for sub-agents (Agent tool) that completed.

        Sub-agent (Agent tool) results are delivered by the SDK in a
        parent-level ``UserMessage`` (tool_result blocks live in user-typed
        turns per the Anthropic protocol), NOT in the ``AssistantMessage``
        that the main loop's ToolResultBlock branch handles. Because the loop
        had no UserMessage handler, ``_active_agent_tools`` entries were never
        popped — leaving ``count`` frozen, the elapsed timer climbing forever,
        and the progress label stale (the "Spec compliance review" bug).

        This is CLEANUP ONLY — it never yields events and never renders
        content. ``_active_agent_tools`` only ever holds **Agent-tool** ids
        (populated under ``block.name == "Agent"``), so ``pop(id, None)`` is a
        safe no-op for any unrelated tool_result (e.g. a parent's own
        Edit/Write result) — this helper leaves those untouched. NOTE: a
        parent's own Edit/Write result ALSO arrives via UserMessage (per the
        Anthropic protocol), and its ``file_changed`` emit is handled INLINE in
        the UserMessage branch of ``_read_formatted_response`` (guarded on
        ``_pending_file_changes`` membership), NOT here and NOT in the
        AssistantMessage branch (run_0520a394).

        Args:
            message: An SDK message (typically UserMessage). Its ``content``
                may be a plain string or a list of content blocks.
        """
        from claude_agent_sdk import ToolResultBlock

        content = getattr(message, "content", None)
        if not isinstance(content, list):
            return  # string content (or none) carries no tool_result blocks
        for block in content:
            if isinstance(block, ToolResultBlock):
                self._parent._active_agent_tools.pop(block.tool_use_id, None)
                # Agent-tool results arrive HERE (UserMessage), not in the
                # AssistantMessage ToolResultBlock branch (PIT03). Clear the
                # open-tool tracker on this path too, else a sub-agent id
                # lingers and could false-trip the tool-hang tier (run_fb6e94a9).
                self._parent._open_tool_uses.pop(block.tool_use_id, None)
                self._parent._tool_hang_interrupted = False
                # Clear the grace window too — it was armed for a specific
                # interrupt; unrelated tool completion must not keep the
                # destructive backstop suppressed (adversarial v1 MED).
                self._parent._tool_hang_interrupt_at = None
                # A completed tool = the session recovered + made progress, so
                # reset the escalation counter — it must count CONSECUTIVE
                # unrecovered wedges, not lifetime-separate ones (adversarial v2 MED).
                self._parent._tool_hang_episodes = 0

    # ═══════════════════════════════════════════════════════════════
    # Migrated from session_unit.py — _stream_response
    # ═══════════════════════════════════════════════════════════════

    def _turn_started_at(self) -> Optional[float]:
        """When the current turn started, for the fast-empty-turn guards: the unit's
        STREAMING start, or the turn's own first frame if that was earlier (a turn
        whose frames were buffered before its consumer began: a CLI-initiated turn
        the sink runs later, or a claim handed buffered frames by the echo)."""
        start = self._parent._streaming_start_time
        ts = getattr(self._parent, "_turn_stream", None)
        opened = getattr(ts, "opened_at", None) if ts is not None else None
        if opened is not None and (start is None or opened < start):
            return opened
        return start

    def _take_steer_stream(self) -> Any:
        """The stream of a steer written into this turn that nobody reads yet
        (D6), or None: no stream reader, no live client, or a user Stop."""
        parent = self._parent
        reader = getattr(parent, "_stream_reader", None)
        if reader is None or parent._client is None:
            return None
        if getattr(parent, "_user_stopped_current_turn", False) or getattr(parent, "_stopping", False):
            return None
        take = getattr(reader, "take_steer", None)
        return take() if callable(take) else None

    def _withdraw_awaited_steer(self) -> None:
        """The D6 fallback, before it recycles the process: withdraw the steer the
        turn waits on and report it unread, so its row goes back to the queue now
        and a late echo during the kill can no longer mark it read."""
        parent = self._parent
        ts = getattr(parent, "_turn_stream", None)
        reader = getattr(parent, "_stream_reader", None)
        if ts is None or reader is None or getattr(ts, "kind", None) != "steer" or ts.echo_seen:
            return
        if ts.uuid in getattr(reader, "_claims", {}):
            reader.drop_claim(ts.uuid)
            event = getattr(parent, "_steer_event", None)
            if callable(event):
                event("end", ts.uuid, "reader_closed", False)

    @staticmethod
    def _absorb_steer_round(acc: dict, result: Any) -> None:
        """Add a round's time and tokens to the turn's (its Result is not sent)."""
        acc["duration_ms"] += getattr(result, "duration_ms", 0) or 0
        for k, v in (getattr(result, "usage", None) or {}).items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                acc["usage"][k] = acc["usage"].get(k, 0) + v

    @staticmethod
    def _with_steer_rounds(acc: dict, event: dict) -> dict:
        """The turn's ``result`` event with the absorbed rounds added: one turn,
        one ending (D6, D7). Unchanged when no round was absorbed."""
        if not acc["duration_ms"] and not acc["usage"]:
            return event
        event["duration_ms"] = (event.get("duration_ms") or 0) + acc["duration_ms"]
        usage = event.get("usage") or {}
        for k, v in acc["usage"].items():
            if k in ("input_tokens", "output_tokens", "cache_read_input_tokens",
                     "cache_creation_input_tokens"):
                usage[k] = (usage.get(k) or 0) + v
        event["usage"] = usage or None
        return event

    def _turn_iter(self) -> Any:
        """The iterator the current turn reads: its claimed TurnStream (also for
        a continuation after WAITING_INPUT, and for a CLI-initiated turn), or
        ``client.receive_response()`` for a unit without a stream reader."""
        if getattr(self._parent, "_stream_reader", None) is not None:
            ts = getattr(self._parent, "_turn_stream", None)
            if ts is None:
                # Never fall back to a second reader of the stream (K1).
                raise RuntimeError(
                    f"no turn stream for session {self._parent.session_id}: a turn "
                    f"must be claimed (write_user_message) or begun "
                    f"(begin_injected_turn) before it is read")
            return ts.__aiter__()
        return self._parent._client.receive_response().__aiter__()

    async def _stream_response(
        self,
        query_content: Any,
    ) -> AsyncIterator[dict]:
        """Send query and yield raw SDK messages.

        Reads the turn's stream (``write_user_message``) and yields each
        message as-is.  Handles state transitions:

        - On ``result`` message → STREAMING → IDLE
        - On ``ask_user_question`` / ``cmd_permission_request`` →
          STREAMING → WAITING_INPUT
        - On error → raises exception for caller to handle

        The caller (``send()``) is responsible for retry logic and
        error event construction.

        Args:
            query_content: User message text (str) or multimodal blocks (list).
        """
        if self._parent._client is None:
            raise RuntimeError(
                f"No client available for session {self._parent.session_id}"
            )

        # ── Sanitize query content: strip null bytes ─────────────
        if isinstance(query_content, str) and "\x00" in query_content:
            logger.warning("session_unit: stripping null bytes from query_content")
            query_content = query_content.replace("\x00", "")
        elif isinstance(query_content, list):
            for block in query_content:
                if isinstance(block, dict) and isinstance(block.get("text"), str):
                    if "\x00" in block["text"]:
                        logger.warning("session_unit: stripping null bytes from content block")
                        block["text"] = block["text"].replace("\x00", "")

        # A new query is a new turn: drop the last turn's unmatched tool ids.
        self.reset_turn_carry()
        # Send the query (claims the turn first when a stream reader exists)
        await write_user_message(self._parent, query_content, kind="human")

        logger.info(
            "Query sent for session %s, reading response...",
            self._parent.session_id,
        )

        # Reset hang timer — stream just started; don't carry stale
        # _last_activity_time from a previous turn that ended 90s+ ago.
        self._parent._health_sensor.record_activity()

        # Read and format the SDK response stream
        async for event in self._read_formatted_response():
            yield event


    # run_cce6f4b9: event-driven WRITE surfacing is restored here as
    # _build_file_write_events (below), the symmetric twin of _build_file_delete_events.
    # It replaces the per-turn git sweep (sweep_turn_delta) that run_4de279ca had made
    # the sole authority — that sweep was the tab-isolation/trigger/cost regression root
    # cause. Both emits fire at the ToolResult(success) point (see stream loop).

    async def _build_file_write_events(
        self,
        raw_paths: list[str],
        resolve_cache: "dict[str, dict | None]",
    ) -> list[dict]:
        """Turn a tool's WRITTEN raw path(s) into unified file_changed(operation=written)
        events — the EVENT-DRIVEN live-surfacing emit (run_cce6f4b9, the symmetric twin
        of _build_file_delete_events). Restores the per-tool emit that run_4de279ca
        replaced with a per-turn global git sweep (the tab-isolation/trigger/cost
        regression root cause).

        For each raw path: resolve its PHYSICAL absolute path ONCE (per-turn cache),
        then classify via `needs_human_review` (the SOLE verdict authority — same one the
        delete path uses). Resolution runs off-loop (bare-name branch may os.walk) but
        ONLY for these deliverable-candidate writes — reads/greps never reach here.

        Two gates, both mirroring the delete twin:
          - Layer-1 emit gate (run_6ebe2d09): a WRITTEN path that fails to resolve is NOT
            a real file (a just-written deliverable always exists on disk), so resolve=None
            means garbage (e.g. a mis-parsed Bash `>` fragment) → DROP.
          - review-worthy gate: needs_human_review.review_worthy is False for machine
            noise (process / gitignored) → DROP. The TRUE `kind` (content/knowledge/source)
            is CARRIED on the event; the FRONTEND gates rail-vs-pop by kind (useReferencedFiles
            drops process/source from the rail; useCanvasAutoSurface pops only content/knowledge).
            The backend does NOT gate on kind — it emits every review-worthy write with its
            real kind, exactly as the pre-run_4de279ca emit did.

        Fail-safe: each path's work is independent (gather); one path's exception never
        sinks the batch. On a needs_human_review error, fall back to kind="content" so a
        resolved deliverable still surfaces (mirrors the pre-regression fallback).
        """
        from core.needs_human_review import needs_human_review
        from core.canvas_surface import is_canvas_surfaceable
        from core.project_registry import get_swarmws
        from routers.workspace_api import resolve_path_to_physical

        ws_root = get_swarmws()

        async def _resolve_one(raw: str) -> "dict | None":
            if raw in resolve_cache:
                return resolve_cache[raw]
            try:
                r = await executors.run_in("io", resolve_path_to_physical, raw, ws_root)
            except Exception:  # noqa: BLE001 — fail-safe: unresolvable → dropped below
                logger.debug("_resolve_one: suppressed exception on a fail-safe path", exc_info=True)
                r = None
            resolve_cache[raw] = r
            return r

        async def _build_one(raw: str) -> "dict | None":
            resolved = await _resolve_one(raw)
            # Layer-1 emit gate: unresolvable → not a real file → DROP.
            if not resolved:
                return None
            # Unified review verdict. needs_human_review does its own owning-tree
            # resolution on the ABSOLUTE path + a `git check-ignore` subprocess → off-loop
            # via to_thread. Fail-safe: on error, fall back to kind="content" (still
            # review-worthy) so a resolved deliverable is not silently dropped.
            try:
                verdict = await executors.run_in(
                    "io", needs_human_review, resolved["absolute"]
                )
                if not verdict.review_worthy and await executors.run_in(
                        "io", _ignored_product, resolved["absolute"], ws_root):
                    # A gitignored PRODUCT (a deck under Projects/*/assets): a fact of
                    # the turn like any other deliverable (design
                    # 2026-10-26-artifacts-one-rule.md §2.3).
                    verdict = type(verdict)(True, "content", verdict.repo)
                if not verdict.review_worthy:
                    # SwarmWS/bound-worktree machine-noise → never surface. BUT a file
                    # the session touched OUTSIDE every known tree (an external repo or
                    # plain FS) is declined by needs_human_review only because it's not
                    # git-commit material — it IS a Canvas-review-worthy activity
                    # (run_5d9178bf). Consult the Canvas-only predicate (a gitignored
                    # external secret still declines). off-loop (git subprocesses).
                    surf = await executors.run_in(
                        "io", is_canvas_surfaceable, resolved["absolute"]
                    )
                    if not surf.surfaceable:
                        return None  # machine noise / gitignored / inside-tree → never surface
                    # Record this external path as SURFACED for THIS session so the
                    # stateless render endpoint can allow rendering it (read-only)
                    # WITHOUT re-running the stateless predicate (which would leak
                    # /etc/passwd — the Gate-0 hole). run_c014a4f3.
                    from core import session_registry as _sr
                    _sid = self._parent.session_id
                    _sr.record_surfaced_path(_sid, resolved["absolute"])
                    ev: dict = {
                        "type": "file_changed",
                        "path": resolved["relative"],
                        "absolutePath": resolved["absolute"],
                        "kind": surf.kind,
                        "operation": "written",
                        # session_id rides the rail row so the render fetch can pass it
                        # back (the frontend has NO session_id prop — run_26aa6caa
                        # removed it; the row-carried id is the stateless carrier).
                        "sessionId": _sid,
                    }
                    if surf.base_ref:
                        ev["baseRef"] = surf.base_ref
                    return ev
                kind = verdict.kind
            except Exception as _verdict_err:  # noqa: BLE001
                # Fail-safe to kind="content" (a resolved deliverable still surfaces),
                # but LOG loudly — a silent demote would hide a real crash in
                # needs_human_review (_owning_tree / _classify_kind / git) behind a
                # plausible-looking content row (operational MED, run_cce6f4b9).
                logger.warning(
                    "file_write_events: needs_human_review errored for %s: %s — "
                    "surfacing as kind=content (fail-safe)",
                    resolved.get("absolute"), f"{type(_verdict_err).__name__}: {_verdict_err}",
                )
                kind = "content"
            return {
                "type": "file_changed",
                "path": resolved["relative"],
                "absolutePath": resolved["absolute"],
                "kind": kind,
                "operation": "written",
            }

        built = await asyncio.gather(
            *(_build_one(raw) for raw in raw_paths),
            return_exceptions=True,
        )
        # Drop None (unresolvable / not-review-worthy) AND any Exception (a single path's
        # failure must not sink the batch). gather preserves input order.
        return [ev for ev in built if isinstance(ev, dict)]

    async def _build_file_delete_events(
        self, raw_paths: list[str], resolve_cache: "dict[str, dict | None]"
    ) -> list[dict]:
        """Turn a tool's DELETED raw path(s) into unified file_changed(operation=deleted)
        events so the frontend can REMOVE stale rail rows (G1, run_5a7be540).

        Unlike a write, a deleted file no longer exists on disk, so
        resolve_path_to_physical (which requires is_file) usually returns None — a
        relative path or a plain-name delete can't be stat-relativized after the
        fact. That is fine: the delete event carries the BEST path form we have
        (resolved relative if the resolve happened to succeed — e.g. an absolute
        path still structurally under a Projects/ symlink — else the raw path for
        BOTH path and absolutePath). The FRONTEND removes conservatively (anchored
        match on path/absolutePath), so a delete that matches nothing is a harmless
        no-op (a stale row lingers == today's behavior; safe direction).

        run_4de279ca (Gate-2 F6/F7): the bookkeeping filter uses the SAME git-based
        authority as writes (`needs_human_review`), NOT the old hardcoded
        `_BOOKKEEPING_DIRS` denylist — so a delete and a write of the same path get
        the SAME verdict (no two-authority divergence). `needs_human_review` is
        PATH-based (git check-ignore matches path patterns; `.resolve()` works on a
        non-existent path) — it never stats the file, so a deleted (gone) path
        classifies fine. Only a review-worthy path emits a delete event (drops its
        stale rail row); machine noise never had a row to drop.
        """
        from core.needs_human_review import needs_human_review
        from core.canvas_surface import is_canvas_surfaceable
        from core.project_registry import get_swarmws
        from routers.workspace_api import resolve_path_to_physical

        ws_root = get_swarmws()
        events: list[dict] = []
        for raw in raw_paths:
            # needs_human_review runs a `git check-ignore` SUBPROCESS → off-loop via
            # to_thread (RP53: a sync subprocess here would block the daemon's shared
            # event loop for every deleted path — a `rm *.tmp` batch = N blocking spawns
            # freezing /health). Mirrors _build_file_write_events' off-loop verdict; a
            # verdict error fails-safe to "surface it" (a stale row lingering ==
            # pre-G1 behavior, the safe direction for a DELETE).
            try:
                _worthy = (await executors.run_in(
                    "io", needs_human_review, raw
                )).review_worthy
            except Exception:  # noqa: BLE001 — fail-safe: emit the delete (drop the row)
                logger.debug("_build_file_delete_events: suppressed exception on a fail-safe path", exc_info=True)
                _worthy = True
            # Resolve to a physical absolute path FIRST (shared with the emit below +
            # symmetric with the write gate, which consults is_canvas_surfaceable on
            # resolved["absolute"], not the raw path). A deleted file is usually gone,
            # so resolve often returns None — fall back to the raw path.
            if raw in resolve_cache:
                resolved = resolve_cache[raw]
            else:
                try:
                    resolved = await executors.run_in("io", resolve_path_to_physical, raw, ws_root)
                except Exception:
                    logger.debug("_build_file_delete_events: suppressed exception on a fail-safe path", exc_info=True)
                    resolved = None
                resolve_cache[raw] = resolved
            if not _worthy:
                try:
                    _worthy = await executors.run_in(
                        "io", _ignored_product, resolved["absolute"] if resolved else raw, ws_root)
                except Exception:  # noqa: BLE001 — fail-safe: fall to the external check
                    logger.debug("_build_file_delete_events: product check failed", exc_info=True)
            if not _worthy:
                # An OUTSIDE-tree file (external repo / plain FS) is declined by
                # needs_human_review, but if it WAS surfaced as an external row, its
                # delete must still mark that row (run_5d9178bf). Consult the Canvas
                # predicate on the RESOLVED ABSOLUTE path (symmetric with the write
                # gate) — a relative `rm notes.txt` in an external repo resolves to an
                # absolute path whose parent dir git-probes correctly. A gitignored
                # external secret never had a row → declines → nothing to mark.
                _ext_probe = resolved["absolute"] if resolved else raw
                try:
                    _ext_surf = (await executors.run_in(
                        "io", is_canvas_surfaceable, _ext_probe
                    )).surfaceable
                except Exception:  # noqa: BLE001 — fail-safe: don't emit a phantom delete
                    logger.debug("_build_file_delete_events: suppressed exception on a fail-safe path", exc_info=True)
                    _ext_surf = False
                if not _ext_surf:
                    continue
            path = resolved["relative"] if resolved else raw
            abs_path = resolved["absolute"] if resolved else raw
            events.append({
                "type": "file_changed",
                "path": path,
                "absolutePath": abs_path,
                "relevance": "incidental",
                "kind": "content",
                "operation": "deleted",
            })
        return events

    @staticmethod
    def _product_event(tool_use_id: Optional[str], file_events: list[dict], candidate: Optional[dict],
                       result: Any, parent: Optional[str]) -> Optional[dict]:
        """One ``assistant`` event carrying the ``turn_product`` blocks a SUCCESSFUL
        call made (core/turn_products), or None. Persisted as its own row, like a
        pipeline_stage row, so live and reload show the same. Not model output:
        ``_content_emitted`` is left alone. Never raises."""
        if not tool_use_id:
            return None
        try:
            blocks = _turn_products.blocks_for_result(tool_use_id, file_events, candidate, result, parent)
        except Exception:  # noqa: BLE001 — a display aid never breaks the turn
            logger.debug("turn_products: blocks failed", exc_info=True)
            return None
        return {"type": "assistant", "content": blocks, "model": None} if blocks else None

    @staticmethod
    def _notice_event(text: str) -> dict:
        """An in-conversation notice: an ``assistant`` text event, so it is
        persisted with the turn and rendered in the chat (the frontend keeps a
        confirmed text block that differs from earlier ones)."""
        return {"type": "assistant", "content": [{"type": "text", "text": text}], "model": None}

    def _compaction_events(self, subtype: str, data: Any) -> list[dict]:
        """Live SSE events for a CLI compaction, from its stream SystemMessages.

        Observed CLI sequence (probed 2026-10-17): ``status`` status=compacting
        → PreCompact hook → ``status`` status=None compact_result=success|… →
        ``compact_boundary`` with ``compact_metadata`` {trigger, pre_tokens,
        post_tokens, duration_ms}. These used to be dropped, so the user saw a
        silent 1-2 minute pause and the notice only after ``result``.

        * status=compacting → ``context_compacting`` (started).
        * status=None, compact_result not "success" → ``context_compacting``
          (failed).
        * compact_boundary → ``context_compacted`` with sizes; clears the
          PreCompact flag so the turn-end fallback notice does not repeat it, and
          activates the CompactionGuard on the REAL signal (not only the
          averaged-usage drop heuristic); followed by a ``context_warning``
          snapshot of the post-compaction size (``SessionUnit._record_compact_boundary``).
        """
        from .prompt_builder import PromptBuilder

        data = data if isinstance(data, dict) else {}
        parent = self._parent
        if subtype == "status":
            if data.get("status") == "compacting":
                parent._last_progress_time = awake_time()
                logger.info("session_unit.compaction_started session_id=%s",
                            parent.session_id)
                return [PromptBuilder.build_compacting_notice()]
            result = data.get("compact_result")
            if data.get("status") is None and result and result != "success":
                logger.warning("session_unit.compaction_failed session_id=%s result=%s",
                               parent.session_id, result)
                return [PromptBuilder.build_compacting_notice(failed=True)]
            return []
        if subtype == "compact_boundary":
            parent._last_progress_time = awake_time()
            parent.forget_told()
            md = data.get("compact_metadata")
            ctx = getattr(parent, "_hook_session_context", None)
            if isinstance(ctx, dict):
                ctx["_compact_notice_pending"] = False
            evt = PromptBuilder.build_compact_boundary_notice(md)
            # The compaction record (id, sizes, the PostCompact summary): the
            # frontend's divider + summary card, persisted by the read loop.
            from . import compact_summary as _cs
            record = _cs.build_record(md, _cs.take_summary(ctx))
            if not record["summary"]:
                _cs.mark_unsummarized(ctx, record["id"])
            evt["compaction"] = _cs.wire(record)
            logger.info(
                "session_unit.compaction_done session_id=%s trigger=%s pre=%s post=%s "
                "summary_chars=%d",
                parent.session_id, evt.get("trigger"),
                evt.get("preTokens"), evt.get("postTokens"), len(record["summary"]),
            )
            events = [evt]
            # The context snapshot follows the CLI's own post-compaction size, so
            # the ring shows it immediately instead of going empty until the next
            # request (or "none" when the CLI reported no size).
            try:
                events.append(parent._record_compact_boundary(md))
            except Exception:  # noqa: BLE001 — visibility must never break the stream
                logger.debug("context usage compact record failed", exc_info=True)
            return events
        return []

    @staticmethod
    def _tool_result_block(block: Any, tool_name: str) -> dict:
        """A UI tool_result block: truncated content + a one-line ``outcome``
        computed from the FULL result (e.g. "lines 1–240", "12 matches")."""
        from core.tool_summarizer import (
            summarize_tool_result, tool_result_text, truncate_tool_result,
        )

        is_error = bool(getattr(block, "is_error", False))
        text = tool_result_text(getattr(block, "content", None))
        truncated, was_truncated = truncate_tool_result(text)
        return {
            "type": "tool_result", "tool_use_id": block.tool_use_id,
            "content": truncated, "is_error": is_error, "truncated": was_truncated,
            "outcome": summarize_tool_result(tool_name, text, is_error),
        }

    @staticmethod
    def _subagent_progress_event(message: Any, task_parent: dict) -> "dict | None":
        """A live ``subagent_progress`` event from an SDK Task* system message.

        Without it a sub-agent run is silent in the chat: the main agent emits
        nothing until the Agent tool returns, so the user cannot tell anything is
        running (XG 2026-10-18: "不能把我的 chat experience 搞断流"). Keyed by
        ``parentToolUseId`` — the Agent tool_use the sub-agent runs under — so
        the UI nests it under that step. ``task_parent`` (task_id → parent id) is
        per-turn state: TaskUpdatedMessage carries no tool_use_id of its own.
        Not an ``assistant`` event, so it is never persisted.
        """
        from claude_agent_sdk import (
            TaskNotificationMessage, TaskProgressMessage, TaskStartedMessage, TaskUpdatedMessage,
        )

        if not isinstance(message, (TaskStartedMessage, TaskProgressMessage,
                                    TaskNotificationMessage, TaskUpdatedMessage)):
            return None
        task_id = getattr(message, "task_id", None)
        parent = getattr(message, "tool_use_id", None) or task_parent.get(task_id)
        if not parent:
            return None  # a background task not tied to a step in this turn
        if task_id:
            task_parent[task_id] = parent
        event: dict = {"type": "subagent_progress", "parentToolUseId": parent, "taskId": task_id}
        if isinstance(message, TaskUpdatedMessage):
            status = message.status or (message.patch or {}).get("status")
            if not status:
                return None
            event["status"] = "stopped" if status == "killed" else status
            return event
        from core.tool_summarizer import redact_display

        # Summary and description are shown on the Agent row (and the summary is
        # kept on its tool_result by _subagent_final): same redaction as every
        # other displayed tool string.
        if isinstance(message, TaskNotificationMessage):
            event["status"] = message.status
            if message.summary:
                event["summary"] = redact_display(message.summary, 300)
        else:
            event["status"] = "running"
        if getattr(message, "description", None):
            event["description"] = redact_display(message.description, 200)
        if getattr(message, "last_tool_name", None):
            event["lastToolName"] = message.last_tool_name
        usage = getattr(message, "usage", None) or {}
        if usage:
            event["toolUses"] = usage.get("tool_uses")
            event["durationMs"] = usage.get("duration_ms")
        return event

    _TERMINAL_TASK_STATUSES = frozenset({"completed", "failed", "stopped", "killed", "cancelled"})

    def _track_live_task(self, event: dict) -> None:
        """Keep the unit's stop_task allowlist (``_live_task_ids``) in step with the
        sub-agent's lifecycle: a running status adds its task id, a terminal one
        removes it. Only tasks tied to a step of this turn reach here (a task with no
        parent emits no event); a background one is stopped by its own registry
        (``SessionUnit.stop_task``)."""
        task_id, status = event.get("taskId"), event.get("status")
        if not task_id:
            return
        live = self._parent._live_task_ids
        if status in self._TERMINAL_TASK_STATUSES:
            live.discard(task_id)
        elif status == "running":
            live.add(task_id)

    @staticmethod
    def _note_subagent(last: dict, event: dict) -> None:
        """Fold one subagent_progress event into the Agent step's latest state."""
        parent = event.get("parentToolUseId")
        if not parent:
            return
        cur = last.setdefault(parent, {})
        for key in ("status", "toolUses", "durationMs", "summary"):
            if event.get(key) is not None:
                cur[key] = event[key]

    def _launch_background_agent(self, tool_use_id: str, tool_input: Any) -> None:
        """Record a top-level background Agent with the session's registry
        (core/background_agents.py), so its status outlives this turn."""
        reg = getattr(self._parent, "background_agents", None)
        if reg is None:
            return
        desc = tool_input.get("description") if isinstance(tool_input, dict) else None
        try:
            reg.launch(tool_use_id, desc or "")
        except Exception:  # noqa: BLE001 — a display aid never breaks the stream
            logger.exception("streaming_orchestrator.background_launch_failed")

    @staticmethod
    def _subagent_final(state: "dict | None", is_error: bool) -> "dict | None":
        """The sub-agent's outcome to keep on its Agent tool_result: its last
        status (a result that came back while it still said "running" means it
        finished: completed, or failed on an error result), tool count, duration
        and summary. None when the step had no sub-agent progress at all."""
        if not state:
            return None
        out = {k: v for k, v in state.items() if k in ("toolUses", "durationMs")
               and isinstance(v, (int, float))}
        status = state.get("status")
        if not isinstance(status, str) or status in ("running", "pending"):
            status = "failed" if is_error else "completed"
        out["status"] = status[:16]
        if isinstance(state.get("summary"), str) and state["summary"].strip():
            out["summary"] = state["summary"][:300]
        return out

    # Read-loop heartbeat tick (see _read_formatted_response); class attribute
    # so tests can drive the tick branch.
    _HEARTBEAT_POLL_S = 30.0

    def _board_keys(self) -> list[str]:
        """Session ids this unit's gates publish prompts under: the app session id,
        and the gate's ``sdk_session_id`` when it differs (logged: it should not)."""
        sid = self._parent.session_id
        keys = [sid]
        ctx = getattr(self._parent, "_hook_session_context", None) or {}
        gate_sid = ctx.get("sdk_session_id") if isinstance(ctx, dict) else None
        if gate_sid and gate_sid != sid:
            keys.append(gate_sid)
            logger.warning(
                "session_unit.permission_key_mismatch session_id=%s gate_key=%s "
                "— permission gates are not keyed by the app session id", sid, gate_sid)
        return keys

    def _next_open_prompt(self, pm: Any, keys: list[str]) -> Optional[dict]:
        """The oldest prompt a hook of this session is blocked on, unless it is the
        one this unit already surfaced (then it waits for the user, not for us)."""
        open_q = getattr(self._parent, "_pending_question", None) or {}
        shown = open_q.get("request_id") or open_q.get("tool_use_id")
        for key in keys:
            for item in pm.open_prompts(key):
                if (item.get("requestId") or item.get("tool_use_id")) != shown:
                    return item
        return None

    def _sdk_read_for(self, response_iter: Any) -> "asyncio.Future":
        """The ONE pending read of ``response_iter``: reused while it lives, new
        only after the previous read was taken. It is never cancelled while its
        stream lives -- a read cancelled after it took a message loses that
        message -- so it also outlives a stream that returns to WAITING_INPUT
        and is picked up by the continuation (same TurnStream). A read of a
        different (abandoned) iterator is discarded."""
        cur = getattr(self, "_sdk_read", None)
        if cur is not None and cur[0] is response_iter:
            return cur[1]
        self._discard_sdk_read()

        async def _next() -> Any:
            # A sentinel instead of StopAsyncIteration (which a Task would turn
            # into RuntimeError).
            try:
                return await response_iter.__anext__()
            except StopAsyncIteration:
                return _STREAM_END

        fut = asyncio.ensure_future(_next())
        # An unread failure of a discarded read must not log "never retrieved".
        fut.add_done_callback(lambda f: f.cancelled() or f.exception())
        self._sdk_read = (response_iter, fut)
        return fut

    def _take_sdk_read(self, fut: "asyncio.Future") -> Any:
        """Consume a finished read (its result, or its exception raised)."""
        cur = getattr(self, "_sdk_read", None)
        if cur is not None and cur[1] is fut:
            self._sdk_read = None
        return fut.result()

    @staticmethod
    def _arrived(response_iter: Any, sdk_read: "asyncio.Future") -> int:
        """How many messages of the turn came in and are not read yet."""
        waiting = getattr(response_iter, "arrived", None)   # a TurnStream; a bare client has none
        return int(sdk_read.done()) + (waiting() if callable(waiting) else 0)

    @staticmethod
    async def _reads_on(sdk_read: "asyncio.Future") -> bool:
        """Whether *sdk_read* brings a message that arrived and goes on with the turn. Its
        end (a Result, the stream's end, an error) is left for the read loop: an open
        prompt is shown before it."""
        from claude_agent_sdk import ResultMessage
        if not sdk_read.done():
            # it is in the queue: some loop steps away. The timeout is a hang guard only
            await asyncio.wait([sdk_read], timeout=1.0)
        if not sdk_read.done() or sdk_read.cancelled() or sdk_read.exception() is not None:
            return False
        message = sdk_read.result()
        return message is not _STREAM_END and not isinstance(message, ResultMessage)

    def _discard_sdk_read(self) -> None:
        """Cancel the pending read: only when its stream is over (teardown, turn
        timeout, a new turn)."""
        cur = getattr(self, "_sdk_read", None)
        self._sdk_read = None
        if cur is not None and not cur[1].done():
            cur[1].cancel()

    def _tool_hang_tier_owns_liveness(self) -> bool:
        """True if an open tool's liveness is really owned by the watchdog.

        The read-loop timeout defers to SessionUnit's tool-aware hang tier only
        when that tier can still end the turn: a tool is open, the unit is
        STREAMING and ``_pid_watchdog_task`` is alive. A dead/absent watchdog
        means nothing else would ever stop a wedged tool, so the caller falls
        back to its own probe/raise path. Never raises (any doubt → False).
        """
        from .session_unit import SessionState  # local: session_unit imports this module

        parent = self._parent
        try:
            open_tools = getattr(parent, "_open_tool_uses", None) or {}
            if not open_tools or parent.state != SessionState.STREAMING:
                return False
            wd = getattr(parent, "_pid_watchdog_task", None)
            if wd is None or wd.done():
                logger.warning(
                    "session_unit.tool_timeout_not_deferred session_id=%s — %d tool(s) "
                    "open but the PID watchdog is %s; the read timeout keeps liveness",
                    parent.session_id, len(open_tools),
                    "absent" if wd is None else "finished",
                )
                return False
            return True
        except Exception:  # noqa: BLE001 — fail toward the bounded probe/raise path
            logger.debug("_tool_hang_tier_owns_liveness: check failed", exc_info=True)
            return False

    def _stall_event(self, text: str) -> dict:
        """A no-progress notice as the in-tab ``still_working`` status — NOT an
        ``assistant`` event: it describes the stream, so it must not be
        persisted as something the model said, nor replace text still
        streaming in the UI."""
        start = self._parent._streaming_start_time
        return {
            "type": "still_working",
            "elapsedSeconds": int(awake_time() - start) if start else 0,
            "message": text,
            "stall": True,
        }

    async def _interrupt_draining(self, response_iter: Any) -> None:
        """Run the user-Stop interrupt while still reading the SDK stream.

        The SDK buffers at most 100 messages between its stdout reader and us;
        a looping model fills that fast, and a full buffer stops the reader
        from ever seeing the interrupt's control response (5s timeout, then a
        hard kill). A real user Stop never hits this because the stream keeps
        being consumed meanwhile — so do the same: read and discard until the
        interrupt returns. Messages read here belong to the aborted block —
        except the turn's ResultMessage, whose usage is still recorded (a loop
        near the output cap is the costliest turn there is).
        """
        from claude_agent_sdk import ResultMessage

        itask = asyncio.ensure_future(self._parent.interrupt())
        while not itask.done():
            # The loop's one read (never a second concurrent reader of the stream).
            ntask = self._sdk_read_for(response_iter)
            done, _ = await asyncio.wait({itask, ntask}, return_when=asyncio.FIRST_COMPLETED)
            if ntask not in done:
                self._discard_sdk_read()  # the turn is being torn down
                try:
                    await ntask
                except BaseException as exc:  # noqa: BLE001 — the stream is being torn down
                    logger.debug("output_degeneration drain: pending read cancelled (%s)", type(exc).__name__)
                break
            try:
                msg = self._take_sdk_read(ntask)
            except BaseException as exc:  # noqa: BLE001 — exhausted / closed: nothing left to drain
                logger.debug("output_degeneration drain: stream ended (%s)", type(exc).__name__)
                break
            if msg is _STREAM_END:
                break
            if isinstance(msg, ResultMessage):
                self._record_token_usage_bg(msg)
            elif isinstance(msg, SteerRead):
                # its row is confirmed by the echo itself; no segment starts here
                logger.info("session_unit.steer_read_while_aborting session_id=%s client_id=%s",
                            self._parent.session_id, msg.client_id)
        try:
            await itask
        except Exception as exc:  # noqa: BLE001 — the turn must still be closed for the user
            logger.error(
                "session_unit.output_degeneration_interrupt_failed session_id=%s: %s",
                self._parent.session_id, f"{type(exc).__name__}: {exc}",
            )

    async def _abort_on_degeneration(
        self, det: Any, parent_tool_use_id: Optional[str], response_iter: Any,
    ) -> list[dict]:
        """End the turn because a content block degenerated into a loop.

        Uses the user-Stop path — ``SessionUnit.interrupt()`` (non-autonomous:
        sets ``_user_stopped_current_turn``, recycles the poisoned subprocess
        to COLD keeping the --resume id), with the stream drained meanwhile
        (``_interrupt_draining``). Never retried: re-running the same context
        is likely to loop again. The caller ``return``s right after yielding
        these events, so nothing that handles a ResultMessage — leak
        continuation (``client.query``), leak/glitch restarts, retry guards —
        can run for this turn.

        Every per-turn parent field is read/written BEFORE the interrupt: once
        it reaches IDLE, the drain worker may already start the next send() on
        this unit, whose state must not be touched.

        Returns the events to yield: for a text block, its legit prefix (cut at
        the start of the repeated run, leak/glitch text stripped) plus the
        notice as an ``assistant`` event — it replaces the provisional streamed
        text in the UI and is what gets persisted — then a ``result`` that
        closes the turn. The CLI still writes the partial block to its own
        transcript; ``_transcript_poisoned`` makes the next send() clean it
        (``leak_transcript``) before --resume.
        """
        from .output_degeneration import (
            compress_ratio,
            degeneration_notice,
            find_degenerate_run,
        )
        from .session_utils import strip_glitch_prefix, strip_tool_call_leak

        text = det.text
        run = find_degenerate_run(text)
        cut = run[0] if run else len(text)
        logger.warning(
            "session_unit.output_degeneration session_id=%s block=%s tool=%s sidechain=%s "
            "chars=%d cut_at=%d ratio=%.1f sample=%r — interrupting turn (user-Stop path, no retry)",
            self._parent.session_id, det.kind, det.name or "-", bool(parent_tool_use_id),
            len(text), cut, compress_ratio(text[-2000:]), text[cut:cut + 80],
        )
        if det.kind == "tool_use":
            body = degeneration_notice(tool=det.name or "a tool")
        else:
            prefix = ""
            if not parent_tool_use_id and det.kind == "text":
                prefix = strip_glitch_prefix(strip_tool_call_leak(text[:cut])).rstrip()
            notice = degeneration_notice()
            body = f"{prefix}\n\n{notice}" if prefix else notice
        start = self._parent._streaming_start_time
        events = [
            self._notice_event(body),
            {
                "type": "result",
                "subtype": "output_degenerated",
                "stop_reason": "output_degenerated",
                "session_id": self._parent.session_id,
                "duration_ms": int((awake_time() - start) * 1000) if start else 0,
                "total_cost_usd": None,
                "num_turns": 1,
                "usage": None,
            },
        ]
        self._parent._transcript_poisoned = True
        self._parent._content_emitted = True
        await self._interrupt_draining(response_iter)
        return events

    # ═══════════════════════════════════════════════════════════════
    # Migrated from session_unit.py — _read_formatted_response
    # ═══════════════════════════════════════════════════════════════

    async def _read_formatted_response(self) -> AsyncIterator[dict]:
        """Read the turn's stream (``_read_formatted_response_body``). However this
        read ends (a result, a question, an error, the consumer closing it),
        ``unit._steer_accepting`` is False afterwards: a steer written from then on
        has no reader, so the write path queues it (design chat-steer D1/D6). A
        continuation (answer / permission) reads again and sets it again."""
        from contextlib import aclosing
        try:
            async with aclosing(self._read_formatted_response_body()) as body:
                async for event in body:
                    yield event
        finally:
            self._parent._steer_accepting = False

    async def _read_formatted_response_body(self) -> AsyncIterator[dict]:
        """Read SDK response stream and yield formatted SSE events.

        Shared by ``_stream_response`` (after query) and
        ``continue_with_permission`` / ``continue_with_answer``
        (resume after user input).

        Handles state transitions:
        - On result → STREAMING → IDLE
        - On ask_user_question → STREAMING → WAITING_INPUT
        - On error → raises for caller to handle
        """
        # Lazy import to avoid circular dependency (session_unit → streaming_orchestrator → session_unit)
        from .session_unit import SessionState  # noqa: F811

        from claude_agent_sdk import (
            AssistantMessage,
            ResultMessage,
            SystemMessage,
            TextBlock,
            ToolUseBlock,
            ToolResultBlock,
            UserMessage,
        )
        from claude_agent_sdk.types import StreamEvent, ThinkingBlock

        from core.tool_summarizer import summarize_tool_use, get_tool_category, tool_display, truncate_tool_result

        # ── Per-message timeout: structurally prevents hanging ─────
        # The SDK async iterator can hang forever if the subprocess
        # stops producing messages (no ResultMessage, no error, nothing).
        # Wrap each __anext__() call with a timeout so the stream
        # CANNOT stay stuck.  On timeout, we raise — the caller's
        # retry logic handles recovery with --resume.
        #
        # First message uses a shorter timeout because the subprocess
        # should send an init/system message quickly after spawn.
        # 180s accommodates cross-region Bedrock + --resume session restore.
        # Single timeout for both fresh and resume — simpler, fewer states.
        MESSAGE_TIMEOUT = self._parent._compute_message_timeout()  # Adaptive: scales with context
        # First-message timeout (run_4b74b764, Part B). Policy lives in ONE place
        # (_compute_init_timeout): resume sessions floor at the adaptive timeout
        # (heavy conversation replay before inference), fresh keep the fast 180s.
        is_resume = self._parent._sdk_session_id is not None
        INIT_TIMEOUT = self._parent._compute_init_timeout()
        # Poll interval for surfacing "still working" heartbeats during a
        # silent wait. Must be small enough to bubble a long/stuck step
        # promptly; the heartbeat itself throttles to one notice per
        # LONG_TURN_HEARTBEAT_S. Does NOT cancel the in-flight SDK read.
        HEARTBEAT_POLL_S = self._HEARTBEAT_POLL_S

        # (is_resume computed above for the adaptive INIT_TIMEOUT floor)
        is_first_message = True
        saw_assistant_message = False  # Track if LLM actually responded

        # ── Tool-call leak: live hiding + dead-end continuation ────
        # Per content-block index: text streamed so far, and whether a leak
        # onset was seen (later deltas for that block are not forwarded — the
        # authoritative `assistant` event replaces the provisional text).
        _delta_text_buf: dict[int, str] = {}
        # the main agent's model messages streamed so far: with a block's index it
        # names one streamed block (`block`), as an index alone is reused by every
        # message (design 2026-10-24-bg-agent-stop-livereload D4). `_stream_run` makes
        # it unique across invocations: a retry / continuation renders into the same
        # bubble and restarts the count at 1.
        _stream_msg = 0
        _stream_run = uuid.uuid4().hex[:8]
        # Output tokens / writing time of the main agent's calls (stream_rate.py);
        # logged once per result, observability only.
        _rate = StreamRateMeter()
        _delta_leak_hidden: set[int] = set()
        # True while the most recent text/tool output of this response is a
        # leaked tool call (cleared by any real tool_use or later real prose).
        # If the turn ENDS in that state the model's action never ran — the
        # CLI only self-retries when stop_reason=tool_use, not end_turn.
        _leak_tail = False
        # Consecutive continuations that produced no real tool_use. Bounds the
        # retry so a model that keeps leaking cannot loop.
        _leak_continuations = 0
        # Transient API errors continued in-process this turn (bounded), and the
        # CLI's synthetic "API Error: ..." text of the current one (not shown).
        _api_error_continuations = 0
        _api_error_text: Optional[str] = None
        # whether the model had produced anything before that error line
        _api_error_after_content = False
        # ── Steer (design docs/design/2026-10-24-chat-steer.md D6) ──
        # A round the CLI runs for a steer written into this turn is read as part
        # of the SAME turn: at the end of a CLI round, if a steer's stream is
        # still unread, this loop goes on reading it (no `result`, no reset of
        # the turn carry, no other continuation). _steer_accepting tells the
        # write path whether this loop will still look (it is cleared, before
        # any await, at the round end where it decides not to): a steer written
        # after that point is queued instead (D1).
        _awaiting_steer = False          # reading a steer's stream, no frame yet
        _held_result: Any = None         # the round's Result kept back meanwhile
        _steer_off = False               # no more steers in this read (a held Result finished)
        _held_state: tuple = (False, None, False)   # the held round's leak / API-error state
        # rounds absorbed this TURN (on the unit: a continuation after a question
        # reads on in a new call and its result carries them too)
        _steer_rounds = getattr(self._parent, "_turn_steer_rounds", None)
        if not isinstance(_steer_rounds, dict):
            _steer_rounds = {"duration_ms": 0, "usage": {}}
            self._parent._turn_steer_rounds = _steer_rounds
        self._parent._steer_accepting = True
        # True once a main-thread text block carried the glitch-prefix shape
        # ("core 跑测试…"). The word is stripped from what is shown/persisted,
        # but the CLI's in-memory history keeps it and the model copies it, so
        # the next safe boundary (tool results back, nothing open) hands off to
        # the clean+resume restart; if the turn ends first, the transcript is
        # flagged for cleaning before the next send() reuses it.
        _glitch_pending = False
        _thinking_since: Optional[float] = None  # when the thought being written began

        # ── Output degeneration + no-progress watch (core.output_degeneration) ──
        # One detector per streamed content block, keyed by (parent_tool_use_id,
        # index): a sub-agent's block can share an index with a main-thread one.
        # Fed by text_delta AND input_json_delta (a tool input can loop too). A
        # hit ends the turn through the user-Stop path (_abort_on_degeneration).
        # ProgressWatch only produces notices for invisible-thinking / silent
        # stalls — it never stops the turn.
        from .output_degeneration import DegenerationDetector, ProgressWatch

        _degen: dict[tuple, DegenerationDetector] = {}
        _progress = ProgressWatch(now=awake_time())

        # ── Prompt board watcher ──────────────────────────────────
        # A gate (dangerous command, external tool, AskUserQuestion) blocks
        # inside PreToolUse awaiting a human; while it blocks the SDK produces
        # nothing. Its prompt is on the session's board (PermissionManager), and
        # this loop waits on the SDK read AND on board changes. Neither wait can
        # lose anything: the SDK read is one persistent task that is never
        # cancelled while its stream lives (_sdk_read_for), and a board-change
        # future carries no data -- the board is re-read after it fires.
        from core.permission_manager import permission_manager as _pm
        _board_keys = self._board_keys()

        response_iter = self._turn_iter()
        _STREAM_EXHAUSTED = _STREAM_END  # Sentinel: iterator is done
        # tool_use_id → list[raw_path] WRITTEN by that tool (Write/Edit/NotebookEdit
        # file_path + Bash `>`/tee/cp/mv-DEST). Emits operation=written at the ToolResult
        # (success) point — the EVENT-DRIVEN live-surfacing emit (run_cce6f4b9), which
        # rides the WRITING session's own stream (so it is stamped with the correct
        # session → tab-isolation correct by construction, unlike the deleted global sweep).
        _pending_file_changes: dict[str, list[str]] = self._turn_carry["pending_file_changes"]
        # tool_use_id → list[raw_path] DELETED by that tool (Bash rm / mv-SRC). Emits
        # operation=deleted at the ToolResult point so the rail drops stale rows (G1,
        # run_5a7be540). Separate from _pending_file_changes because one Bash command
        # can both write and delete.
        _pending_file_deletes: dict[str, list[str]] = self._turn_carry["pending_file_deletes"]
        # tool_use_id → tool name, so a result can be summarized per tool.
        _tool_names: dict[str, str] = self._turn_carry["tool_names"]
        # tool_use_id → the Agent tool_use it ran under (sub-agent steps only).
        # Stamped on its live tool_result so the UI nests it under that step.
        _tool_parent: dict[str, str] = self._turn_carry["tool_parent"]
        # SDK task_id → parent Agent tool_use id (TaskUpdatedMessage lacks one).
        _task_parent: dict[str, str] = self._turn_carry["task_parent"]
        # Agent tool_use id → its sub-agent's latest progress (status, toolUses,
        # durationMs, summary). Rides the Agent's tool_result as `subagent`, so the
        # final status survives the stream (subagent_progress itself is not persisted).
        _subagent_last: dict[str, dict] = self._turn_carry["subagent_last"]
        # Agent tool_use ids started with run_in_background: their result comes back
        # at once (the agent was launched, it has not finished), so it is kept as
        # status "background", never "completed". Values unused (a dict for the carry).
        _background_agents: dict[str, bool] = self._turn_carry.setdefault("background_agents", {})
        # top-level Agent tool_use id → its description (for a launch seen only in its result)
        _agent_inputs: dict[str, dict] = self._turn_carry.setdefault("agent_inputs", {})
        # tool_use_id → the redacted remote product a listed call makes (core/
        # turn_products.remote_candidate, taken at the tool_use; raw input not kept).
        _product_candidates: dict[str, dict] = self._turn_carry.setdefault("product_candidates", {})
        # tool_use_id → run_id for ANY Bash `artifact_cli.py … --run-id <id>` call.
        # Its successful result re-reads run.json and yields a persisted
        # pipeline_stage block per newly finished stage (_pipeline_stage_events) —
        # stage progress shown by the backend, not left to the model writing it.
        _pending_stage_watch: dict[str, str] = self._turn_carry["pending_stage_watch"]
        # tool_use_id → (command, when seen) of a literal Bash `scripts.swarm_out dispatch`
        # call: its result (gone out, refused, or not sure) becomes persisted
        # swarm_out_dispatch cards (one per task a loop of dispatches sent) built from the
        # dispatch log (core/swarm_out_card.cards), not from what the model writes; of a
        # literal plan call (`plan write|dispatch`, `dispatch-many`): its plan card
        # (core/swarm_out_plan_card.cards).
        _pending_dispatch_watch: dict[str, tuple[str, float]] = self._turn_carry.setdefault("pending_dispatch_watch", {})
        # tool_use_id → when EVERY Bash call was seen: at its result, each dispatch log row
        # this session sent since then that has no card yet draws one, however the
        # command was written (a wrapper script; _bash_card_events).
        _bash_since: dict[str, float] = self._turn_carry.setdefault("bash_since", {})
        # Per-TURN resolution cache (perf directive): raw_path → resolved dict|None.
        # Turn-scoped (local to this method), so no cross-session leak; keyed by the
        # raw path string. Only deliverable-candidate writes are ever resolved —
        # reads/greps never reach here, so they never pay the os.walk bare-name cost.
        _resolve_cache: dict[str, "dict | None"] = {}

        # run_cce6f4b9: the per-turn git-snapshot live-surfacing path (turn-START
        # porcelain_snapshot baseline + turn-END sweep_turn_delta) was DELETED here — it
        # was the root cause of the Canvas tab-isolation leak (global tree diff, no session
        # scope), the non-progressive trigger (turn-end batch), and the per-turn full-tree
        # scan cost. Live WRITE surfacing is now event-driven: _build_file_write_events at
        # the ToolResult(success) point below (symmetric with the delete emit). Non-parent
        # writes (sub-agent/skill/CLI/hook — SDK-sidechain-filtered) are not surfaced
        # live; a v1 run's landed change shows in its summary card (pipeline_stage_events).

        # The open prompt, and how many messages came in before it was seen here: they
        # are what the agent said and did before it asked, so they go out before it.
        _prompt_seen: Optional[str] = None
        _before_prompt = 0

        while True:
            current_timeout = INIT_TIMEOUT if is_first_message else MESSAGE_TIMEOUT
            # Own deadline for this message instead of wait_for: a timeout must
            # never cancel the read (a read cancelled just after it took a
            # message loses it). The timeout branch below decides; an extension
            # simply keeps waiting on the same read.
            _deadline = awake_time() + current_timeout
            sdk_read = self._sdk_read_for(response_iter)
            perm_request: Optional[dict] = None
            timed_out = False

            try:
                # Heartbeat polling: wake at least every HEARTBEAT_POLL_S to
                # surface a "still working" notice during a long or stuck wait.
                # Only the tick timer and the board-change future (no data) are
                # re-armed; the SDK read persists.
                while True:
                    _remaining = _deadline - awake_time()
                    if _remaining <= 0 and not sdk_read.done():
                        timed_out = True
                        break
                    board_changed = _pm.wait_prompt_change(_board_keys[0])
                    _extra_changes = [_pm.wait_prompt_change(k) for k in _board_keys[1:]]
                    perm_request = self._next_open_prompt(_pm, _board_keys)
                    if perm_request is not None:
                        _asked = perm_request.get("requestId") or perm_request.get("tool_use_id")
                        if _asked != _prompt_seen:
                            # counted once: what background agents send on meanwhile
                            # never holds the prompt back
                            _prompt_seen, _before_prompt = _asked, self._arrived(response_iter, sdk_read)
                        if _before_prompt > 0:
                            _before_prompt -= 1
                            if await self._reads_on(sdk_read):
                                perm_request = None      # this message first
                            else:
                                _before_prompt = 0
                                if self._next_open_prompt(_pm, _board_keys) is not perm_request:
                                    # answered or withdrawn during that wait: nothing to show
                                    for f in (board_changed, *_extra_changes):
                                        f.cancel()
                                    continue
                    if perm_request is not None or sdk_read.done():
                        for f in (board_changed, *_extra_changes):
                            f.cancel()
                        break
                    tick_task = asyncio.ensure_future(
                        asyncio.sleep(max(0.0, min(HEARTBEAT_POLL_S, _remaining))))
                    try:
                        done, _pending = await asyncio.wait(
                            [sdk_read, board_changed, *_extra_changes, tick_task],
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                    finally:
                        tick_task.cancel()
                        for f in (board_changed, *_extra_changes):
                            f.cancel()
                    if sdk_read in done or tick_task not in done:
                        continue  # a message, or the board changed: re-check both
                    if _deadline - awake_time() <= 0:
                        continue  # the deadline branch above takes it
                    # A tick with nothing new: surface a heartbeat (throttled
                    # internally) and keep waiting on the SAME read.
                    _note = _progress.check(
                        awake_time(), tools_open=bool(self._parent._open_tool_uses)
                    )
                    if _note is not None:
                        yield self._stall_event(_note)
                    try:
                        hb = self._parent._maybe_build_elapsed_heartbeat()
                        if hb is not None:
                            # Only a reported stall is refreshed; a plain
                            # long turn sends no notice.
                            _stall = _progress.stall_note(awake_time())
                            if _stall is not None:
                                yield {**hb, "message": _stall, "stall": True}
                    except Exception as hb_exc:
                        logger.debug(
                            "streaming_orchestrator.heartbeat_failed session_id=%s: %s",
                            getattr(self._parent, "session_id", "?"),
                            f"{type(hb_exc).__name__}: {hb_exc}",
                        )
            except BaseException:
                # The consumer closed the stream (GeneratorExit / CancelledError at
                # a heartbeat yield) or the wait failed: this stream is over, so
                # its read is too.
                self._discard_sdk_read()
                raise

            # ── A prompt is open on the board: surface it ─────────
            # (What had arrived before it went out first, above: the person reads what
            # the agent said before they answer. A message that comes while the gate
            # blocks stays in the persistent read and is delivered first by whichever
            # stream reads on.)
            if perm_request is not None and _held_result is not None:
                # the steer's round asks before this loop read its first frame (the
                # reader runs ahead): the held round is part of the turn now
                self._record_token_usage_bg(_held_result)
                self._absorb_steer_round(_steer_rounds, _held_result)
                _held_result, _awaiting_steer = None, False
            if perm_request is not None:

                # ── AskUserQuestion item (kind-discriminated) ─────────
                # The ask_question_gate hook publishes {kind:"ask_user_question",
                # tool_use_id, questions} on the session's prompt board. It blocks
                # awaiting ask_question_manager.wait_for_answer(tool_use_id). Surface
                # the question to the frontend; the answer arrives via
                # continue_with_answer → set_answer(tool_use_id) which unblocks the
                # hook (the hook then injects answers via updatedInput).
                if perm_request.get("kind") == "ask_user_question":
                    # open_prompts returns only prompts whose waiter is live and
                    # unanswered, so nothing here can be answered into a void.
                    _tuid = perm_request.get("tool_use_id")
                    questions = perm_request.get("questions", [])
                    logger.info(
                        "session_unit.ask_question_surfaced session_id=%s "
                        "tool_use_id=%s questions=%d",
                        self._parent.session_id, _tuid, len(questions),
                    )
                    # Track the outstanding tool_use so the drain worker won't
                    # inject a turn while the question is open (keyed on block.id).
                    self._parent._pending_tool_use_id = _tuid
                    self._parent._pending_question = {
                        "tool_use_id": _tuid,
                        "questions": questions,
                    }
                    # WAITING_INPUT BEFORE the event leaves: an answer that comes
                    # back while this generator is still suspended at the yield
                    # must find the unit waiting on this question, so its
                    # continuation reads on (else nobody reads: a wedge).
                    self._parent._transition(SessionState.WAITING_INPUT)
                    self._parent.last_used = awake_time()
                    yield {
                        "type": "ask_user_question",
                        "toolUseId": _tuid,
                        "questions": questions,
                        "sessionId": self._parent.session_id,
                    }
                    return

                logger.info(
                    "session_unit.permission_surfaced session_id=%s "
                    "request_id=%s command=%s",
                    self._parent.session_id,
                    perm_request.get("requestId", "?"),
                    str(perm_request.get("toolInput", {}).get("command", ""))[:60],
                )
                # Root-1 SSOT Phase 2 (L4/F3): a permission prompt is also an
                # outstanding tool_use — track it so the drain worker won't inject
                # a turn while it's open. Keyed by requestId (the permission's id).
                self._parent._pending_tool_use_id = perm_request["requestId"]
                self._parent._pending_question = {
                    "tool_use_id": perm_request["requestId"],
                    "request_id": perm_request["requestId"],
                    # the gated call itself (the hook's tool_use_id): it has not run
                    "tool_call_id": perm_request.get("toolUseId"),
                    "tool_name": perm_request.get("toolName", "Bash"),
                    "tool_input": perm_request.get("toolInput", {}),
                    "reason": perm_request.get("reason", ""),
                    "options": perm_request.get("options", ["approve", "deny"]),
                }
                # WAITING_INPUT BEFORE the event leaves (see the question branch).
                self._parent._transition(SessionState.WAITING_INPUT)
                self._parent.last_used = awake_time()
                yield {
                    "type": "cmd_permission_request",
                    "requestId": perm_request["requestId"],
                    "sessionId": perm_request.get("sessionId", self._parent.session_id),
                    "toolName": perm_request.get("toolName", "Bash"),
                    "toolInput": perm_request.get("toolInput", {}),
                    "reason": perm_request.get("reason", ""),
                    "options": perm_request.get("options", ["approve", "deny"]),
                }
                return

            # ── The SDK read finished, or this message's deadline passed ──
            if not timed_out:
                try:
                    message = self._take_sdk_read(sdk_read)
                except TurnAbandoned:
                    # the reader ended this round without its Result (the CLI went
                    # idle first; or the steer we were waiting on was withdrawn): a
                    # steer still to read is read next (D6) ...
                    _steer_ts = None if _steer_off else self._take_steer_stream()
                    if _steer_ts is None:
                        if _held_result is None:
                            raise
                        # ... else the round whose Result we held is finished as if
                        # there had been no steer (the steer was never read)
                        message, _held_result = _held_result, None
                        _leak_tail, _api_error_text, _api_error_after_content = _held_state
                        _awaiting_steer, _steer_off = False, True
                    else:
                        logger.warning(
                            "session_unit.steer_continue session_id=%s uuid=%s after=abandoned_round",
                            self._parent.session_id, _steer_ts.uuid)
                        self._parent._turn_stream = _steer_ts
                        response_iter = self._turn_iter()
                        is_first_message = True
                        _awaiting_steer = True
                        continue
                if message is _STREAM_EXHAUSTED and _awaiting_steer and _held_result is not None:
                    # the steer's stream ended with no frame (folded elsewhere after it
                    # was handed out): finish the held round
                    message, _held_result = _held_result, None
                    _leak_tail, _api_error_text, _api_error_after_content = _held_state
                    _awaiting_steer, _steer_off = False, True
                if message is _STREAM_EXHAUSTED:
                    break
                is_first_message = False
                if _held_result is not None:
                    # the steer's round has begun: the held round is part of this
                    # turn now (its tokens were spent; its time and tokens join the
                    # turn's result)
                    self._record_token_usage_bg(_held_result)
                    self._absorb_steer_round(_steer_rounds, _held_result)
                    _held_result = None
                _awaiting_steer = False
            else:
                phase = "init" if is_first_message else "streaming"
                # ── Tool-FREE CPU-liveness gate (run_dcd668a6) ─────────
                # The wall-clock timeout fired, but that alone does NOT prove a
                # hang: a long tool-free inference (heavy extended-thinking on
                # large context) is SDK-silent yet CPU-BUSY. Before killing,
                # probe the subprocess tree CPU. If it's WORKING, extend the
                # deadline (bounded per attempt + hard-ceilinged) by looping
                # again on the SAME pending read (never cancelled). WEDGED or
                # UNKNOWN → raise as before (fail-safe: never hang forever on an
                # unmeasurable/dead process). Applies to init too — a large-
                # context cold-resume TTFT is the most common false-timeout.
                _parent = self._parent
                # A tool is open (Bash build, test run, Agent sub-agent): its
                # liveness belongs to SessionUnit's tool-aware hang tier
                # (_pid_watchdog — CPU-probes the tool tree and warm-interrupts
                # only a WEDGED tool). This timer killing it is the false kill of
                # 2026-10-17 20:12 (a CPU-busy 5-min fuzz run, force_kill_tree
                # tree_killed=3). Mirrors the watchdog backstop's `tool_open` skip.
                # Deferring is only safe while that tier can actually act: the
                # unit is STREAMING and its watchdog task is alive. Otherwise
                # nobody would ever end a wedged tool — fall through to the
                # probe/raise path below.
                if self._tool_hang_tier_owns_liveness():
                    logger.info(
                        "session_unit.%s_timeout_deferred session_id=%s — no SDK "
                        "message for %.0fs but %d tool(s) open — the tool-aware "
                        "hang tier owns liveness, NOT killing",
                        phase, _parent.session_id, current_timeout,
                        len(_parent._open_tool_uses),
                    )
                    continue  # same pending read, new deadline
                _pid = _parent.pid
                # A CPU-busy process is working, however long it is silent: only a
                # provable no-progress hang ends the turn (decisions 2026-12-16 §4,
                # D4-16; slow is normal, P4). No count of extensions, no ceiling.
                if _pid:
                    verdict = await _parent._tool_free_hang_verdict(_pid)
                    if verdict == "working":
                        logger.warning(
                            "session_unit.%s_timeout_extended session_id=%s — "
                            "no SDK message for %.0fs but subprocess CPU-busy "
                            "— extending, NOT killing",
                            phase, _parent.session_id, current_timeout,
                        )
                        # Reset the liveness clocks so the watchdog backstop
                        # doesn't immediately kill on the same stale silence.
                        _parent._last_event_time = awake_time()
                        continue  # same pending read, new deadline
                if _awaiting_steer:
                    # D6 fallback: the CLI never read the steer. Not a retriable
                    # raise (a retry would resend the turn's first message). The
                    # steer is withdrawn and queued again FIRST (so an echo arriving
                    # while the process is killed cannot mark it read: it would never
                    # be answered), then the process is recycled (E7: the unread
                    # message goes with it), then the held round is finished as if
                    # there had been no steer -- or, with none held (an abandoned
                    # round), the turn ends as abandoned, as it did before D6.
                    logger.error(
                        "session_unit.steer_never_read session_id=%s — no frame for "
                        "%.0fs after the round's end; recycling the process",
                        self._parent.session_id, current_timeout)
                    self._discard_sdk_read()
                    self._withdraw_awaited_steer()
                    await self._parent._crash_to_cold_async(clear_identity=False)
                    _awaiting_steer, _steer_off = False, True
                    if _held_result is None:
                        raise TurnAbandoned("the CLI never read the steer")
                    message, _held_result = _held_result, None
                    _leak_tail, _api_error_text, _api_error_after_content = _held_state
                else:
                    logger.error(
                        "session_unit.%s_timeout session_id=%s — "
                        "no SDK message for %.0fs (resume=%s), breaking stream",
                        phase, self._parent.session_id, current_timeout, is_resume,
                    )
                    self._discard_sdk_read()
                    raise RuntimeError(
                        f"Streaming timeout ({phase}): no SDK response for "
                        f"{current_timeout:.0f}s (session_id={self._parent.session_id}, "
                        f"resume={is_resume})"
                    )

            # ── Heartbeat: track liveness for diagnostics ──────────
            # Reset BOTH liveness timers on every SDK event:
            #  - _last_event_time → pid_watchdog output-liveness check
            #  - health_sensor.record_activity() → HealthSensor hang_detected
            # Without the record_activity() call, the hang timer only advanced
            # on per-tool record_turn(), so an active stream (tokens/thinking)
            # or a single long tool call could trip the 90s hang detector and
            # trigger a spurious self-heal mid-response.
            self._parent._last_event_time = awake_time()
            self._parent._health_sensor.record_activity()
            _progress.on_event(self._parent._last_event_time)

            # ── Long-turn tick (Root 2 / AC5) ─────────────────────
            # Once per interval of a long turn, refresh a stall notice that
            # ProgressWatch reported (a plain long turn sends nothing).
            # Never written to the system prompt.
            try:
                hb = self._parent._maybe_build_elapsed_heartbeat()
                if hb is not None:
                    _stall = _progress.stall_note(awake_time())
                    if _stall is not None:
                        yield {**hb, "message": _stall, "stall": True}
            except Exception as hb_exc:
                # Best-effort — never break the stream — but log so a
                # persistently-throwing heartbeat (e.g. an attribute rename) is
                # visible rather than silently swallowed for hours.
                logger.debug(
                    "streaming_orchestrator.heartbeat_failed session_id=%s: %s",
                    getattr(self._parent, "session_id", "?"),
                    f"{type(hb_exc).__name__}: {hb_exc}",
                )

            # ── Steer marker: where the CLI read a steer (D3, D4) ──
            if isinstance(message, SteerRead):
                yield {
                    "type": "user_steered",
                    "clientId": message.client_id,
                    "outcome": message.outcome,
                    "sessionId": self._parent.session_id,
                }
                continue

            # Capture SDK session ID from init message
            if hasattr(message, "session_id") and message.session_id:
                self._parent._sdk_session_id = message.session_id

            # ── SystemMessage: session init metadata ──────────────
            if isinstance(message, SystemMessage):
                if message.subtype == "thinking_tokens":
                    # The only progress signal of an invisible-thinking turn.
                    _data = getattr(message, "data", None) or {}
                    _progress.on_thinking_tokens(
                        awake_time(), _data.get("estimated_tokens_delta") or 0
                    )
                    _note = _progress.check(
                        awake_time(), tools_open=bool(self._parent._open_tool_uses)
                    )
                    if _note is not None:
                        yield self._stall_event(_note)
                    continue
                if message.subtype == "init":
                    self._parent._sdk_session_id = message.data.get("session_id")
                    yield {
                        "type": "session_start",
                        "sessionId": self._parent.session_id,
                    }
                elif message.subtype in ("status", "compact_boundary"):
                    for _cev in self._compaction_events(
                        message.subtype, getattr(message, "data", None)
                    ):
                        if _cev.get("type") == "context_compacted" and _cev.get("compaction"):
                            from .compact_summary import persist as _persist_compaction
                            await _persist_compaction(self._parent.session_id, _cev["compaction"])
                        yield _cev
                else:
                    # A sub-agent's lifecycle / progress: real work the user must see.
                    _sa_ev = self._subagent_progress_event(message, _task_parent)
                    if _sa_ev is not None:
                        self._note_subagent(_subagent_last, _sa_ev)
                        self._track_live_task(_sa_ev)
                        self._parent._last_progress_time = awake_time()
                        _progress.on_visible(self._parent._last_progress_time)
                        yield _sa_ev
                continue  # Don't forward other system messages

            # ── StreamEvent: token-by-token streaming ─────────────
            if isinstance(message, StreamEvent):
                event_data = message.event
                event_type = event_data.get("type", "")
                _dkey = (getattr(message, "parent_tool_use_id", None), event_data.get("index", 0))
                if _dkey[0] is None:  # main agent only: sub-agent calls overlap in time
                    if event_type == "message_start":
                        _rate.message_start()
                        if getattr(self._parent, "_first_call_cache_pending", False) is True:
                            self._parent._record_first_call_cache(event_data)
                    elif event_type == "content_block_start":
                        _rate.block_start(awake_time())
                    elif event_type == "message_delta":
                        _usage = event_data.get("usage")
                        _rate.output_so_far(
                            _usage.get("output_tokens") if isinstance(_usage, dict) else None)
                    elif event_type == "message_stop":
                        _rate.message_stop(awake_time())
                if event_type == "content_block_delta":
                    delta = event_data.get("delta", {})
                    if delta.get("type") == "text_delta" and delta.get("text"):
                        self._parent._content_emitted = True
                        self._parent._last_progress_time = awake_time()  # real content
                        _progress.on_visible(self._parent._last_progress_time)
                        _idx = event_data.get("index", 0)
                        _dtext = delta["text"]
                        _det = _degen.get(_dkey)
                        if _det is None:
                            _det = _degen[_dkey] = DegenerationDetector(kind="text")
                        if _det.feed(_dtext):
                            for _ev in await self._abort_on_degeneration(
                                _det, _dkey[0], response_iter
                            ):
                                yield _ev
                            return
                        if _dkey[0] is not None:
                            # A sub-agent's text is not the main reply: the frontend
                            # appends every text_delta to the main answer, and the
                            # leak buffers below are keyed by index alone.
                            continue
                        if _idx in _delta_leak_hidden:
                            continue  # rest of a leaked tool call — never shown
                        _prev = _delta_text_buf.get(_idx, "")
                        _buf = _prev + _dtext
                        _delta_text_buf[_idx] = _buf
                        # Only run the onset check when "‹invoke" can have just
                        # completed (cheap gate on the hot per-token path).
                        if "<invoke" in _buf[-(len(_dtext) + 7):]:
                            from .session_utils import find_stream_leak_onset
                            _onset = find_stream_leak_onset(_buf)
                            if _onset != -1:
                                _delta_leak_hidden.add(_idx)
                                _dtext = _dtext[: max(0, _onset - len(_prev))]
                                if not _dtext:
                                    continue
                        yield {"type": "text_delta", "text": _dtext, "index": _idx, "block": f"{_stream_run}.{_stream_msg}:{_idx}"}
                    elif delta.get("type") == "input_json_delta" and delta.get("partial_json"):
                        # A tool input streaming in is visible progress, and it
                        # can loop like text (e.g. a Write whose content repeats).
                        _progress.on_visible(awake_time())
                        _det = _degen.get(_dkey)
                        if _det is None:
                            _det = _degen[_dkey] = DegenerationDetector(kind="tool_use")
                        if _det.feed(delta["partial_json"]):
                            for _ev in await self._abort_on_degeneration(
                                _det, _dkey[0], response_iter
                            ):
                                yield _ev
                            return
                    elif delta.get("type") == "thinking_delta" and delta.get("thinking"):
                        self._parent._last_progress_time = awake_time()  # real thinking
                        _progress.on_visible(self._parent._last_progress_time)  # shown to the user
                        if _dkey[0] is None:  # a sub-agent's thinking is not the main turn's
                            yield {"type": "thinking_delta", "thinking": delta["thinking"], "index": event_data.get("index", 0),
                                   "block": f"{_stream_run}.{_stream_msg}:{event_data.get('index', 0)}"}
                elif event_type == "message_start":
                    if _dkey[0] is None:
                        _stream_msg += 1
                elif event_type == "content_block_start":
                    block = event_data.get("content_block", {})
                    # Fresh detector for EVERY block start (an index is reused by
                    # the next message's blocks, whatever their type).
                    _degen[_dkey] = DegenerationDetector(
                        kind=block.get("type", ""), name=block.get("name", "") or "",
                    )
                    if _dkey[0] is not None:
                        continue  # sub-agent block boundaries: nothing to show
                    if block.get("type") == "thinking":
                        _thinking_since = awake_time()
                        yield {"type": "thinking_start", "index": event_data.get("index", 0),
                               "block": f"{_stream_run}.{_stream_msg}:{event_data.get('index', 0)}"}
                    elif block.get("type") == "text":
                        # New text block at this index — fresh leak-hiding state.
                        _delta_text_buf.pop(event_data.get("index", 0), None)
                        _delta_leak_hidden.discard(event_data.get("index", 0))
                        yield {"type": "text_start", "index": event_data.get("index", 0),
                               "block": f"{_stream_run}.{_stream_msg}:{event_data.get('index', 0)}"}
                elif event_type == "content_block_stop":
                    _degen.pop(_dkey, None)  # block done — release its text
                    if _dkey[0] is None:
                        yield {"type": "content_block_stop", "index": event_data.get("index", 0)}
                continue

            # ── UserMessage: tool_result blocks (Anthropic protocol) ─
            # Per the Anthropic protocol a tool_result is carried by a role=user
            # turn, so the parent's own Edit/Write/Bash results AND sub-agent
            # (Agent) results both arrive HERE via UserMessage (the AssistantMessage
            # ToolResultBlock branch handles server/advisor tool results, not these
            # client-tool executions). Two disjoint jobs on this branch:
            #   (a) sub-agent cleanup — pop _active_agent_tools/_open_tool_uses so
            #       count/timer/label don't freeze (via _clear_completed_sub_agents).
            #   (b) file DELETE emit — a Bash rm/mv-SRC result lands here; emit
            #       operation=deleted so the rail drops the stale row. (run_4de279ca:
            #       the WRITE emit that used to live here is GONE — the turn-end git
            #       sweep is now the sole write-surfacing authority, author-agnostic.
            #       Deletes still need this explicit emit because a deleted path is
            #       skipped by the sweep, cf. run_5a7be540.)
            if isinstance(message, UserMessage):
                self._parent._last_progress_time = awake_time()  # sub-agent progress
                _progress.on_visible(self._parent._last_progress_time)  # tool results
                self._clear_completed_sub_agents(message)
                # (b) write + delete emit (run_cce6f4b9). List-guard mirrors
                # _clear_completed_sub_agents (string content carries no blocks). Parent
                # AND sub-agent tool results arrive here as UserMessage ToolResultBlocks;
                # emitting on success stamps the WRITING session (correct tab isolation).
                _um_content = getattr(message, "content", None)
                # (c) Live tool result → UI. The CLI's tool results arrive ONLY
                # here, and were never forwarded: every step stayed a spinner
                # until the turn ended and showed no outcome. A sub-agent's result
                # carries `parent_tool_use_id` (the Agent step it nests under).
                # Its own SSE type, NOT "assistant": the router persists only a
                # compact {tool_use_id, is_error, outcome} of it, never the content.
                _um_parents: dict[str, str] = {}
                if isinstance(_um_content, list):
                    _tr_blocks = []
                    for _blk in _um_content:
                        if isinstance(_blk, ToolResultBlock) and _blk.tool_use_id in _tool_names:
                            _tr_name = _tool_names.pop(_blk.tool_use_id)
                            _tr = self._tool_result_block(_blk, _tr_name)
                            if _tr_name == "Agent":
                                _sa_final = self._subagent_final(
                                    _subagent_last.pop(_blk.tool_use_id, None), _tr["is_error"])
                                _launched = _background_agents.pop(_blk.tool_use_id, None) or str(
                                    _tr.get("content") or "").lstrip().startswith("Async agent launched")
                                if _launched and _tr["is_error"]:
                                    reg = getattr(self._parent, "background_agents", None)
                                    if reg is not None:
                                        reg.launch_failed(_blk.tool_use_id)
                                if _launched and not _tr["is_error"]:
                                    # launched, still running: its outcome arrives later
                                    if _tool_parent.get(_blk.tool_use_id) is None:
                                        self._launch_background_agent(
                                            _blk.tool_use_id, _agent_inputs.pop(_blk.tool_use_id, None))
                                    _sa_final = {**(_sa_final or {}), "status": "background"}
                                if _sa_final:
                                    _tr["subagent"] = _sa_final
                            _parent_id = _tool_parent.pop(_blk.tool_use_id, None)
                            if _parent_id:
                                _tr["parent_tool_use_id"] = _parent_id
                                _um_parents[_blk.tool_use_id] = _parent_id
                            _tr_blocks.append(_tr)
                    if _tr_blocks:
                        yield {"type": "tool_result", "content": _tr_blocks}
                if isinstance(_um_content, list):
                    for _blk in _um_content:
                        if not isinstance(_blk, ToolResultBlock):
                            continue
                        _tuid = getattr(_blk, "tool_use_id", None)
                        # The main agent's results arrive here: the loop guard tells
                        # progress from a loop by them; a sub-agent's id is not its own
                        self._parent._compaction_guard.record_tool_result(
                            _tuid, _blk.content, getattr(_blk, "is_error", False))
                        if not getattr(_blk, "is_error", False):
                            _um_written: list[dict] = []
                            if _tuid in _pending_file_changes:
                                _um_writes = _pending_file_changes.pop(_tuid, None)
                                if _um_writes:
                                    _wr_events = await self._build_file_write_events(
                                        _um_writes, _resolve_cache
                                    )
                                    _um_written = _wr_events
                                    for _ev in _wr_events:
                                        yield _ev
                            # ── The call's products (core/turn_products), after its
                            #    file_changed: one persisted assistant event.
                            _um_prod = self._product_event(
                                _tuid, _um_written, _product_candidates.pop(_tuid, None),
                                getattr(_blk, "content", None), _um_parents.get(_tuid))
                            if _um_prod:
                                yield _um_prod
                            if _tuid in _pending_file_deletes:
                                _um_dels = _pending_file_deletes.pop(_tuid, None)
                                if _um_dels:
                                    _del_events = await self._build_file_delete_events(
                                        _um_dels, _resolve_cache
                                    )
                                    for _ev in _del_events:
                                        yield _ev
                            # ── Pipeline stage rows (successful artifact_cli call) ──
                            if _tuid in _pending_stage_watch:
                                _um_stage_rid = _pse.resolve_watch(
                                    _pending_stage_watch.pop(_tuid), getattr(_blk, "content", None))
                                if _um_stage_rid:
                                    for _ev in await self._pipeline_stage_events(_um_stage_rid):
                                        yield _ev
                        else:
                            # FAILED tool result: discard any pending write/delete/stage
                            # tracking so it can never surface later (symmetric with the
                            # AssistantMessage ToolResult branch). Turn-local dicts, so this
                            # is hygiene, not a cross-turn leak — but the two branches MUST
                            # behave identically.
                            _pending_file_changes.pop(_tuid, None)
                            _pending_file_deletes.pop(_tuid, None)
                            _pending_stage_watch.pop(_tuid, None)
                            _product_candidates.pop(_tuid, None)
                        # ── Dispatch cards (gone out or refused: both are shown), after
                        #    every Bash result: from the rows this session sent meanwhile ──
                        if _tuid in _bash_since:
                            for _ev in await self._bash_card_events(
                                    _pending_dispatch_watch.pop(_tuid, None), _bash_since.pop(_tuid),
                                    getattr(_blk, "content", None)):
                                yield _ev
                # ── Glitch prefix in history → clean + resume at this boundary ──
                # Tool results just came back, so the model is about to write
                # its next response from a history that still holds the glitch
                # word (copied by ~31% of later calls). With nothing open, hand
                # off to send()'s one-shot restart: kill, clean the transcript,
                # --resume, and continue the turn. Same guards and budget as the
                # leak restart (primary stream only, once per user message).
                if _glitch_pending and self._should_restart_for_glitch():
                    from .session_utils import (
                        LEAK_RESTART_KIND_PREFIX,
                        LEAK_RESTART_MARKER,
                    )

                    self._parent._leak_restart_eligible = False
                    logger.warning(
                        "session_unit.tool_call_glitch_restart session_id=%s — "
                        "glitch prefix in history; cleaning transcript + resume",
                        self._parent.session_id,
                    )
                    raise RuntimeError(
                        f"{LEAK_RESTART_MARKER} {LEAK_RESTART_KIND_PREFIX} "
                        f"(session_id={self._parent.session_id})"
                    )
                continue

            # ── AssistantMessage: full content blocks ─────────────
            if isinstance(message, AssistantMessage):
                saw_assistant_message = True
                # Per-request usage of the MAIN agent (a sub-agent's usage is its
                # own context) → the real current context size for the warning.
                _am_usage = getattr(message, "usage", None)
                if _am_usage and getattr(message, "parent_tool_use_id", None) is None:
                    self._parent._last_call_usage = _am_usage
                    # Publish it now, not at turn end: the context ring follows the
                    # backend snapshot request by request (deduped per API call).
                    if isinstance(_am_usage, dict):
                        try:
                            from .prompt_builder import PromptBuilder
                            _ctx_evt = self._parent._record_context_usage(
                                PromptBuilder.sum_usage_input_tokens(_am_usage),
                                basis="last_call",
                            )
                        except Exception:  # noqa: BLE001 — metadata must never break the stream
                            logger.debug("context usage record failed", exc_info=True)
                            _ctx_evt = None
                        if _ctx_evt is not None:
                            yield _ctx_evt
                self._parent._last_progress_time = awake_time()  # real content blocks
                if any(isinstance(b, (TextBlock, ToolUseBlock)) for b in message.content):
                    _progress.on_visible(self._parent._last_progress_time)
                content_blocks = []
                _msg_leaked = False
                # A sub-agent's message (the SDK forwards its tool calls with
                # parent_tool_use_id = the Agent step): its tool_use blocks are
                # stamped so the UI nests them under that step; its text/thinking
                # (only with forward_subagent_text) is not the main reply.
                _am_parent = getattr(message, "parent_tool_use_id", None)
                _synthetic = getattr(message, "model", None) == "<synthetic>" and _am_parent is None
                for block in message.content:
                    if _am_parent is not None and isinstance(block, (TextBlock, ThinkingBlock)):
                        continue
                    if _synthetic and isinstance(block, TextBlock) and _is_api_error_line(block.text):
                        # the CLI's own "API Error: ..." line is never a reply: the
                        # result below shows it once, as the turn's error (a 400 was
                        # shown twice, as text and as the error card), or, after
                        # real work and for a transient error, continues the turn
                        _api_error_text = block.text
                        _api_error_after_content = (
                            _is_transient_api_error_text(block.text)
                            and self._parent._content_emitted
                            and _api_error_continuations < self._MAX_API_ERROR_CONTINUATIONS)
                        continue
                    if isinstance(block, TextBlock):
                        # ── Tool-call XML leak guard (strip, never terminate) ──
                        # The model occasionally emits tool-call SYNTAX
                        # (‹invoke name=...>‹parameter ...>) as RAW plain text
                        # instead of a real tool_use block. The SDK hands it over
                        # as a TextBlock. Disposition (XG-directed, 去容灾化):
                        # STRIP the raw leak text (best-effort pollution
                        # reduction) and KEEP the block — the turn yields to its
                        # natural completion and the MODEL decides what to do
                        # next. We do NOT kill the subprocess and do NOT raise to
                        # force a --resume respawn: termination authority belongs
                        # to the model, and kill+respawn only upgraded a quiet
                        # half-answer into an interrupted+rerun (the pain this
                        # removes — STEERING #2 "容灾不能冒充正常逻辑"; a model
                        # bug is not survivable-by-restart, it is cleaned in place
                        # and left to the model). Pollution never persists
                        # regardless: `_clean_blocks_for_persist` (the assistant
                        # persist door), `session_pending` (the user persist door)
                        # and `context_injector` (the resume read side) each strip
                        # UNCONDITIONALLY, independent of this detect — and with a
                        # WIDER anchor that also catches the truncated form this
                        # detector misses. This strip is a best-effort live-stream
                        # clean on top of those durable layers.
                        #
                        # Strip removes the leak WITH its one-word opener line
                        # and no placeholder (nothing of a failed call is shown).
                        # `_leak_tail` marks it: if the turn ends right here the
                        # ResultMessage branch continues the conversation in the
                        # same warm process instead of dead-ending.
                        #
                        # One path for BOTH shapes (pure-leak AND leak alongside a
                        # real tool_use) — the former `_has_real_tool_use` fork was
                        # removed with the kill()+raise it gated: strip + keep is
                        # correct for both.
                        from .session_utils import (
                            detect_glitch_prefix,
                            detect_tool_call_leak,
                            strip_glitch_prefix,
                            strip_tool_call_leak,
                        )

                        if detect_tool_call_leak(block.text):
                            cleaned_text = strip_glitch_prefix(
                                strip_tool_call_leak(block.text)
                            )
                            logger.warning(
                                "session_unit.tool_call_leak_stripped "
                                "session_id=%s — tool-call XML in text channel; "
                                "stripped from persistence (block_len=%d→%d), "
                                "turn preserved (no kill/respawn: no disaster-recovery)",
                                self._parent.session_id,
                                len(block.text), len(cleaned_text),
                            )
                            # Always yield the (possibly empty) cleaned block: the
                            # frontend only drops its provisional streamed text
                            # when the assistant event carries a text block.
                            content_blocks.append(
                                {"type": "text", "text": cleaned_text}
                            )
                            _leak_tail = True
                            if not _msg_leaked:
                                _msg_leaked = True
                                self._count_leak()
                            continue
                        if block.text.strip():
                            _leak_tail = False  # model wrote real prose after it
                        _text = block.text
                        # ── Glitch-prefix shape (same glitch, second shape) ──
                        # A corrupted opener word left at the start of a
                        # narration line. Strip it from what is shown/persisted
                        # (always yield the block so the frontend replaces its
                        # provisional streamed text). Only main-thread text arms
                        # the restart: a sub-agent's text lives in its own
                        # sidechain transcript, which a parent restart can't clean.
                        if detect_glitch_prefix(_text):
                            _text = strip_glitch_prefix(_text)
                            if not getattr(message, "parent_tool_use_id", None):
                                _glitch_pending = True
                            logger.warning(
                                "session_unit.tool_call_glitch_prefix_stripped "
                                "session_id=%s block_len=%d→%d",
                                self._parent.session_id, len(block.text), len(_text),
                            )
                        content_blocks.append({"type": "text", "text": _text})
                    elif isinstance(block, ThinkingBlock):
                        # Skip content-free thinking blocks. Bedrock CAN emit
                        # thinking blocks with empty/whitespace content under
                        # certain conditions (signature-only, redacted reasoning)
                        # — persisting them pollutes the DB and renders ghost
                        # widgets. NOTE: this is conditional, NOT universal.
                        # Verified 2026-06-01 (v1.17.5, claude-opus-4-8): under
                        # adaptive thinking the common case is FULL plaintext
                        # (529 non-empty deltas vs 7 empty in one turn; 12/12
                        # blocks had 51-985 chars of content). The empty-block
                        # path is the rare exception, not the rule.
                        # See: Knowledge/Notes/2026-06-01-thinking-block-7layer-diagnosis.md
                        if block.thinking and block.thinking.strip():
                            content_blocks.append({
                                "type": "thinking",
                                "thinking": block.thinking,
                                # No `signature`: it is only needed to replay
                                # thinking to the API, and nothing does that
                                # from these blocks -- resume uses the SDK's
                                # own transcript. Stored, it was ~4x the size
                                # of the thinking text and read by nobody.
                                **_thought_ms(_thinking_since, message),
                            })
                            if not getattr(message, "parent_tool_use_id", None):
                                _thinking_since = None
                        else:
                            # The model DID respond (it produced a thinking block,
                            # just with redacted/empty content). Mark content as
                            # emitted so zombie-detection (streaming_dur<2s +
                            # not _content_emitted → kill+retry) and empty-result
                            # guards don't false-fire on a legitimate Opus 4.8
                            # turn whose only block is empty thinking. Skipping the
                            # block must not also remove the proof that the LLM
                            # answered.
                            self._parent._content_emitted = True
                    elif isinstance(block, ToolUseBlock):
                        # A real tool call = the model is acting again; any
                        # earlier leak in this response was recovered.
                        _leak_tail = False
                        _leak_continuations = 0
                        # ── Track EVERY open tool_use for hang detection (run_fb6e94a9) ──
                        # Records emission time; cleared when the matching
                        # ToolResultBlock arrives. The PID watchdog reads this
                        # to tell a stuck tool from genuine thinking. Skip
                        # AskUserQuestion — it intentionally blocks on the user
                        # (the hook owns its lifecycle) and would false-trip.
                        if block.name != "AskUserQuestion":
                            # Store (start_time, tool_name) so the watchdog can
                            # apply a per-tool-type open window (run_fb6e94a9):
                            # Agent/Bash legitimately run long, so they get a
                            # longer window before the CPU-liveness probe.
                            self._parent._open_tool_uses[block.id] = (
                                awake_time(), block.name,
                            )
                        # ── Track sub-agent (Agent tool) for progress observability ──
                        if block.name == "Agent" and isinstance(block.input, dict):
                            _agent_label = block.input.get("description") or block.input.get("prompt") or ""
                            self._parent._active_agent_tools[block.id] = {
                                "label": _agent_label[:80],
                                "start_time": awake_time(),
                            }
                        # ── File-change tracking (run_cce6f4b9: event-driven emit) ──
                        # Track WRITE + DELETE targets keyed by tool_use_id; the matching
                        # ToolResult(success) emits file_changed at that point (mid-stream,
                        # on the writing session's own stream → correct session stamp / tab
                        # isolation). This RESTORES the per-tool emit that run_4de279ca
                        # replaced with a per-turn global git sweep (the regression root
                        # cause). Resolution + verdict happen at the ToolResult point (a
                        # failed tool never surfaces; a read/grep never pays resolution).
                        #   (a) Write/Edit/NotebookEdit → block.input.file_path
                        #   (b) Bash `>`/tee/cp/mv-DEST  → parse_bash_write_targets
                        #   (b') Bash rm/mv-SRC          → parse_bash_delete_targets
                        # A single Bash command may BOTH write and delete (e.g. `mv A B`):
                        # separate dicts, both keyed by the same block.id.
                        if block.name in ("Edit", "Write", "NotebookEdit") and isinstance(block.input, dict):
                            _fp = block.input.get("file_path", "")
                            if _fp:
                                _pending_file_changes[block.id] = [_fp]
                        elif block.name == "Bash" and isinstance(block.input, dict):
                            from core.file_change_classifier import (
                                parse_bash_write_targets,
                                parse_bash_delete_targets,
                            )
                            _cmd = block.input.get("command", "")
                            _write_targets = parse_bash_write_targets(_cmd)
                            if _write_targets:
                                _pending_file_changes[block.id] = _write_targets
                            # G1 (run_5a7be540): a Bash rm/mv-SRC deletes files → track
                            # them so the ToolResult(success) emits operation=deleted and
                            # the rail drops the stale row.
                            _del_targets = parse_bash_delete_targets(_cmd)
                            if _del_targets:
                                _pending_file_deletes[block.id] = _del_targets
                            # ── Dispatch cards: the moment every Bash call was seen (a card
                            # shows only a row sent after it), and a literal Swarm Out
                            # dispatch or plan call's command (its refusal / "not sure"
                            # card, its plan card).
                            _bash_since[block.id] = _seen = time.time()
                            if _swarm_out_card.watched(_cmd):
                                _pending_dispatch_watch[block.id] = (_cmd, _seen)
                            # ── Pipeline stage rows: watch every artifact_cli call that
                            # names a run; its successful result yields the stages it
                            # finished (see _pipeline_stage_events). Seed the baseline
                            # now, normally before the call writes run.json.
                            _stage_run_id = _pse.parse_watched_run_id(_cmd)
                            if _stage_run_id:
                                _pending_stage_watch[block.id] = _stage_run_id
                                await self._watch_pipeline_stage_call(_stage_run_id)
                            elif _pse.is_run_create(_cmd):
                                # No id until the CLI mints it: resolved from the call's
                                # output; no baseline to seed (the run does not exist yet).
                                _pending_stage_watch[block.id] = _pse.RUN_CREATE_WATCH
                        # ── UI-action (ACT): agent drives its own UI (Run 2) ──
                        # The agent calls the ui_action tool; we observe it here,
                        # validate cmd against the fail-closed allowlist, and yield
                        # an ADDITIVE ui_command SSE event (the SDK still delivers the
                        # tool's normal result to the agent — this does not replace
                        # it). Mirrors the file_changed emit. The frontend derives its
                        # own event+target from cmd; a non-allowlisted cmd yields None
                        # here → nothing emitted (fail-closed at the source).
                        if block.name == UI_ACTION_FULL_TOOL_NAME and isinstance(block.input, dict):
                            # allow_abs: absolute host paths may reach the resolver
                            # ONLY on a genuine local-desktop session. _has_channel_context
                            # is True for ANY channel (owner-over-channel included), so
                            # `not _has_channel_context` == true local desktop. NOT
                            # is_channel_session (that is False for owner-over-channel →
                            # would leak abs paths into the owner's remote stream, C041).
                            # getattr default True → if the flag were ever absent, we
                            # treat it as "has channel context" → allow_abs False →
                            # fail CLOSED (reject abs). The attr is always init'd in
                            # SessionUnit.__init__, so this is belt-and-suspenders.
                            _has_chan = getattr(self._parent, "_has_channel_context", True)
                            _ui_ev = build_ui_command_event(
                                block.input.get("cmd"),
                                block.input.get("path"),
                                allow_abs=not _has_chan,
                                brain=block.input.get("brain"),
                            )
                            # a folder: the tool's own answer says so, and nothing opens
                            if _ui_ev is not None and not (
                                    _ui_ev.get("path") and await asyncio.to_thread(folder_refusal, _ui_ev["path"])):
                                yield _ui_ev
                            # fall through: do NOT `continue` — the SDK runs the tool
                            # and returns its ack result to the agent normally.
                        if block.name == "AskUserQuestion":
                            # The ask_question_gate PreToolUse hook intercepts this
                            # tool call BEFORE the CLI self-resolves it: it publishes
                            # {kind:"ask_user_question", tool_use_id, questions} on the
                            # session's prompt board and BLOCKS on wait_for_answer. The
                            # prompt branch above surfaces the question SSE and
                            # transitions to WAITING_INPUT; continue_with_answer →
                            # set_answer unblocks the hook, which injects answers via
                            # updatedInput. So here we only SKIP the tool_use block —
                            # do NOT render it as a content widget, do NOT self-resolve
                            # or drain (the old headless self-resolution bug). The hook
                            # owns the lifecycle; the stream continues normally.
                            continue
                        summary = summarize_tool_use(block.name, block.input)
                        category = get_tool_category(block.name)
                        # The strip's object (redacted, ≤2000) + merge key; this
                        # dict is both yielded and persisted, so live and history
                        # show the same thing (chat turn spec v6 §7.1).
                        display = tool_display(block.name, block.input)
                        _tu_block = {
                            "type": "tool_use", "id": block.id,
                            "name": block.name, "summary": summary, "category": category,
                            "display": display,
                        }
                        if _am_parent is not None:
                            _tu_block["parent_tool_use_id"] = _am_parent
                            _tool_parent[block.id] = _am_parent
                        content_blocks.append(_tu_block)
                        _tool_names[block.id] = block.name
                        try:
                            _cand = _turn_products.remote_candidate(block.name, block.input)
                        except Exception:  # noqa: BLE001 — a display aid never breaks the turn
                            logger.debug("turn_products: candidate failed", exc_info=True)
                            _cand = None
                        if _cand:
                            _product_candidates[block.id] = _cand
                        if block.name == "Agent" and _am_parent is None and isinstance(block.input, dict):
                            _agent_inputs[block.id] = {"description": block.input.get("description")}
                        if block.name == "Agent" and isinstance(block.input, dict) \
                                and block.input.get("run_in_background") and _am_parent is None:
                            _background_agents[block.id] = True
                            self._launch_background_agent(block.id, block.input)
                        # ── Record tool call for compaction guard ──
                        # Only the main agent's own calls: parallel review sub-agents
                        # each reading the same diff looked like one agent re-reading
                        # it ("Loop pattern detected", 388 log lines by 10-21), and an
                        # interrupt here would stop the parent for a child's pattern.
                        level = EscalationLevel.MONITORING
                        if _am_parent is None:
                            self._parent._compaction_guard.record_tool_call(
                                block.name, block.input, tool_use_id=block.id
                            )
                            level = self._parent._compaction_guard.check()
                        if level != EscalationLevel.MONITORING:
                            guard_event = self._parent._compaction_guard.build_guard_event(level)
                            if guard_event:
                                yield guard_event
                            if level in (
                                EscalationLevel.HARD_WARN,
                                EscalationLevel.KILL,
                            ):
                                # Flush accumulated content blocks before
                                # interrupting — otherwise text/tool_use blocks
                                # from earlier in this AssistantMessage are lost.
                                if content_blocks:
                                    yield {
                                        "type": "assistant",
                                        "content": content_blocks,
                                        "model": getattr(message, "model", None),
                                    }
                                logger.warning(
                                    "compaction_guard.interrupt "
                                    "session_id=%s action=%s",
                                    self._parent.session_id, level.value,
                                )
                                await self._parent.interrupt()
                                return
                    elif isinstance(block, ToolResultBlock):
                        # ── Clear sub-agent progress when Agent tool completes ──
                        self._parent._active_agent_tools.pop(block.tool_use_id, None)
                        # ── Clear open-tool tracking; the tool produced a result ──
                        # (run_fb6e94a9). A completed tool resets the once-per-
                        # episode interrupt guard so a LATER stuck tool in the
                        # same turn can still be escaped.
                        self._parent._open_tool_uses.pop(block.tool_use_id, None)
                        self._parent._tool_hang_interrupted = False
                        self._parent._tool_hang_interrupt_at = None
                        # Recovery + progress → reset escalation counter (v2 MED).
                        self._parent._tool_hang_episodes = 0
                        # The loop guard tells progress from a loop by the result too;
                        # it ignores a result for a call it did not record (a sub-agent's)
                        self._parent._compaction_guard.record_tool_result(
                            block.tool_use_id, block.content, getattr(block, "is_error", False))
                        block_content = str(block.content) if block.content else ""
                        truncated, was_truncated = truncate_tool_result(block_content)
                        content_blocks.append({
                            "type": "tool_result", "tool_use_id": block.tool_use_id,
                            "content": truncated, "is_error": getattr(block, "is_error", False),
                            "truncated": was_truncated,
                        })
                        # ── Emit file WRITE + DELETE event(s) (run_cce6f4b9) ──
                        # Event-driven live surfacing: a Write/Edit/Bash tool result here
                        # emits operation=written (restored per-tool emit, replacing the
                        # deleted per-turn git sweep); a rm/mv-SRC result emits
                        # operation=deleted (drops the stale rail row — the sweep can't see
                        # a gone file). Both fire only on a SUCCESSFUL result and are
                        # stamped by the writing session (correct tab isolation).
                        _fc_events: list[dict] = []
                        if not getattr(block, "is_error", False):
                            _written_paths = _pending_file_changes.pop(block.tool_use_id, None)
                            if _written_paths:
                                _fc_events += await self._build_file_write_events(
                                    _written_paths, _resolve_cache
                                )
                            _am_prod = self._product_event(
                                block.tool_use_id, list(_fc_events),
                                _product_candidates.pop(block.tool_use_id, None),
                                block.content, _tool_parent.get(block.tool_use_id))
                            if _am_prod:
                                _fc_events.append(_am_prod)
                            _deleted_paths = _pending_file_deletes.pop(block.tool_use_id, None)
                            if _deleted_paths:
                                _fc_events += await self._build_file_delete_events(
                                    _deleted_paths, _resolve_cache
                                )
                            # ── Pipeline stage rows (successful artifact_cli call) ──
                            # Queued AFTER the content_blocks flush below, so the
                            # stage row lands after the tool_result it came from.
                            _stage_rid = _pse.resolve_watch(
                                _pending_stage_watch.pop(block.tool_use_id, None), block.content)
                            if _stage_rid:
                                _fc_events += await self._pipeline_stage_events(_stage_rid)
                        else:
                            # a FAILED tool result: discard any pending tracking (never
                            # surface a write/delete/stage watch that errored)
                            # so it can't leak later.
                            _pending_file_changes.pop(block.tool_use_id, None)
                            _pending_file_deletes.pop(block.tool_use_id, None)
                            _pending_stage_watch.pop(block.tool_use_id, None)
                            _product_candidates.pop(block.tool_use_id, None)
                        # ── Dispatch cards (gone out or refused: both are shown), after
                        #    every Bash result: from the rows this session sent meanwhile ──
                        if block.tool_use_id in _bash_since:
                            _fc_events += await self._bash_card_events(
                                _pending_dispatch_watch.pop(block.tool_use_id, None),
                                _bash_since.pop(block.tool_use_id), block.content)
                        if _fc_events:
                            # Flush accumulated content blocks first (ordering:
                            # the tool_result must precede its file_changed).
                            if content_blocks:
                                self._parent._content_emitted = True
                                yield {
                                    "type": "assistant",
                                    "content": content_blocks,
                                    "model": getattr(message, "model", None),
                                }
                                content_blocks = []
                            for _ev in _fc_events:
                                yield _ev
                if content_blocks:
                    self._parent._content_emitted = True
                    yield {
                        "type": "assistant",
                        "content": content_blocks,
                        "model": getattr(message, "model", None),
                    }
                # ── Repeated leak → clean the transcript and restart ──
                # Leak text stays in the CLI's own history and primes more
                # leaks (6-8 per session once it starts). From the 2nd leak in
                # one SDK session, an in-process retry runs on that poisoned
                # history, so instead hand off to send()'s one-shot restart:
                # kill, strip the leak text from the transcript, --resume, and
                # continue the turn. Only when no tool is running (nothing real
                # is cut off) and only on the primary send() stream.
                if _msg_leaked and self._should_restart_for_leak(message):
                    from .session_utils import LEAK_RESTART_MARKER

                    self._parent._leak_restart_eligible = False
                    logger.warning(
                        "session_unit.tool_call_leak_restart session_id=%s "
                        "leaks_in_sdk_session=%d — cleaning transcript + resume",
                        self._parent.session_id, self._parent._leak_count,
                    )
                    raise RuntimeError(
                        f"{LEAK_RESTART_MARKER} (session_id={self._parent.session_id})"
                    )
                continue

            # ── ResultMessage — response complete or error ──────────
            if isinstance(message, ResultMessage):
                # What the result spent is recorded first, before any branch below can
                # yield (a consumer may stop there), kill the process or raise.
                self._record_token_usage_bg(message)
                _rate_line = _rate.log_line()
                if _rate_line:
                    logger.info("%s session_id=%s", _rate_line, self._parent.session_id)
                _rate.reset()
                # ── D6: a steer still to read → read its round, same turn ──
                # First, before the carry reset and every other branch (turn
                # limit, API-error continuation, empty-response retry, leak
                # continuation): for the user the steer IS the next step, and the
                # CLI runs it after any Result subtype (E1, E12, E13).
                _steer_ts = None if _steer_off else self._take_steer_stream()
                if _steer_ts is not None:
                    logger.info(
                        "session_unit.steer_continue session_id=%s uuid=%s subtype=%s",
                        self._parent.session_id, _steer_ts.uuid, getattr(message, "subtype", None))
                    _held_result = message
                    _held_state = (_leak_tail, _api_error_text, _api_error_after_content)
                    self._parent._turn_stream = _steer_ts
                    response_iter = self._turn_iter()
                    is_first_message = True
                    _awaiting_steer = True
                    _leak_tail = False
                    _api_error_text = None
                    _api_error_after_content = False
                    continue
                self._parent._steer_accepting = False
                # Turn over: later streams (injected turn) start clean. The
                # locals of THIS stream keep their (now detached) dicts.
                self.reset_turn_carry()
                is_error = getattr(message, "is_error", False)
                subtype = getattr(message, "subtype", None)

                # ── Turn limit reached (NOT a real error) ─────────
                # CLI emits is_error=True + subtype="error_max_turns"
                # when the configured max_turns limit is hit. This is a
                # graceful pause, not an error — the agent completed its
                # last tool call successfully but the CLI won't start
                # another API roundtrip. The user can Resume to continue.
                #
                # BUG FIX (2026-06-01): Previously this fell through to
                # the error path, yielding an error event that caused the
                # frontend to show "Interrupted" and potentially clear
                # streamed content. Now we emit a distinct event type so
                # the frontend can show "Turn limit reached" and preserve
                # all previously streamed content.
                #
                # Evidence: run_bbe3f167 — pipeline hit 101 turns (CLI
                # default maxTurns=100), emitted error_max_turns, frontend
                # showed "Interrupted" and user had to manually Resume.
                if is_error and subtype == "error_max_turns":
                    self._parent._active_agent_tools = {}  # Clear stale sub-agent progress
                    num_turns = getattr(message, "num_turns", None)
                    logger.info(
                        "session_unit.turn_limit_reached session_id=%s "
                        "num_turns=%s subtype=%s",
                        self._parent.session_id, num_turns, subtype,
                    )
                    # Yield a non-error event — frontend preserves content
                    yield {
                        "type": "turn_limit_reached",
                        "num_turns": num_turns,
                        "message": (
                            "Turn limit reached — send a message to continue."
                        ),
                    }
                    # Transition to IDLE (not error) — session is healthy,
                    # user can send the next message to continue work.
                    self._turn_over()
                    self._parent.last_used = awake_time()
                    # The CLI does NOT exit after error_max_turns: it reports
                    # idle and keeps reading stdin (measured 2026-10-25, design
                    # chat-steer §5 E13c/E14). Keep _client / _wrapper so the
                    # process stays owned (pid, RSS checks, kill). This branch
                    # leaves _last_turn_clean False, so the next send() recycles
                    # it through the poison guard (_crash_to_cold_async →
                    # _force_kill) and respawns with --resume. Clearing the
                    # references here used to leak the live CLI until the
                    # daemon restarted: nothing could reach its pid any more.
                    # Still emit usage/metadata for this completed segment
                    self._parent._lifecycle_response_count += 1
                    usage = getattr(message, "usage", None) or {}
                    logger.info(
                        "session_unit.result_usage session_id=%s "
                        "raw_usage=%s input_tokens=%s model=%s "
                        "lifecycle_response=%d",
                        self._parent.session_id,
                        usage,
                        usage.get("input_tokens") if usage else None,
                        self._parent._model_name,
                        self._parent._lifecycle_response_count,
                    )
                    # Yield result event so frontend knows the turn ended
                    yield self._with_steer_rounds(_steer_rounds, {
                        "type": "result",
                        "subtype": "turn_limit_reached",
                        "stop_reason": "turn_limit",
                        "session_id": self._parent.session_id,
                        "duration_ms": getattr(message, "duration_ms", 0),
                        "total_cost_usd": getattr(message, "total_cost_usd", None),
                        "num_turns": num_turns,
                        "usage": {
                            "input_tokens": usage.get("input_tokens"),
                            "output_tokens": usage.get("output_tokens"),
                            "cache_read_input_tokens": usage.get("cache_read_input_tokens"),
                            "cache_creation_input_tokens": usage.get("cache_creation_input_tokens"),
                        } if usage else None,
                    })

                    for meta_event in self._parent._emit_post_stream_metadata(
                        usage, num_turns=num_turns or 1,
                    ):
                        yield meta_event
                    return

                if is_error or subtype == "error_during_execution":
                    error_text = str(
                        getattr(message, "result", "")
                        or getattr(message, "error", "")
                    )
                    # ── Transient API error mid-turn → continue on the SAME CLI ──
                    # The model was already working (content emitted) when a
                    # request failed with 5xx / 429 / overloaded. The conversation
                    # is intact in the CLI; wait briefly and ask it to go on, like
                    # the leak continuation. A turn that produced nothing yet takes
                    # the respawn retry below; a user Stop is respected.
                    _api_err = _api_error_text if _api_error_after_content else None
                    if (
                        _api_err
                        and _api_error_continuations < self._MAX_API_ERROR_CONTINUATIONS
                        and not self._parent._interrupted
                        and not getattr(self._parent, "_user_stopped_current_turn", False)
                        and self._parent._client is not None
                    ):
                        _wait = self._API_ERROR_BACKOFF_S[min(_api_error_continuations, len(self._API_ERROR_BACKOFF_S) - 1)]
                        _api_error_continuations += 1
                        _api_error_text = None
                        _api_error_after_content = False
                        logger.warning(
                            "session_unit.api_error_continue session_id=%s attempt=%d/%d "
                            "wait=%.0fs error=%.120s — continuing the turn in-process",
                            self._parent.session_id, _api_error_continuations,
                            self._MAX_API_ERROR_CONTINUATIONS, _wait, _api_err,
                        )
                        self._record_token_usage_bg(message)
                        yield {"type": "reconnecting", "reason": "api_error",
                               "message": "The model service had a temporary error; continuing",
                               "attempt": _api_error_continuations, "delay": _wait}
                        await _api_error_wait(_wait)
                        if not (self._parent._interrupted
                                or getattr(self._parent, "_user_stopped_current_turn", False)
                                or self._parent._client is None):
                            await write_user_message(
                                self._parent, self._API_ERROR_CONTINUATION_PROMPT, kind="api_retry")
                            response_iter = self._turn_iter()
                            is_first_message = True
                            continue
                    if _api_error_text and not error_text:
                        error_text = _api_error_text

                    from .session_utils import (
                        _is_retriable_error,
                        _sanitize_sdk_error,
                        _build_error_event,
                        model_blocked_kind,
                        sdk_error_code,
                    )

                    if getattr(self._parent, "_user_stopped_current_turn", False) is True:
                        # The Stop's own result: the turn ends here with no terminal
                        # event (core/turn_outcome ``none``; the ``turn_stop`` block says
                        # it was stopped). Asked by the durable flag: ``interrupt()``
                        # clears ``_interrupted`` as soon as the CLI acknowledges it,
                        # often before this result is read, and the result then went on
                        # to the failure path below and was recorded as ``sdk_error``.
                        # Never retried, healed or continued. The unit may be past the
                        # turn already (the Stop recycles its process): left as it is.
                        self._parent._interrupted = False
                        if self._parent.state in (SessionState.STREAMING, SessionState.WAITING_INPUT):
                            self._parent._transition(SessionState.IDLE)
                        self._parent.last_used = awake_time()
                        logger.info(
                            "session_unit.stopped_turn_result session_id=%s subtype=%s "
                            "error_text=%.200s", self._parent.session_id, subtype, error_text)
                        return

                    if self._parent._interrupted:
                        self._parent._interrupted = False
                        self._parent._transition(SessionState.IDLE)
                        self._parent.last_used = awake_time()
                        # Still yield the error so the user sees what
                        # went wrong — silently swallowing SDK errors
                        # causes blank responses (e.g. unknown slash
                        # commands).  Only suppress if error_text is
                        # genuinely empty (pure cancellation).
                        if error_text.strip():
                            friendly, suggested = _sanitize_sdk_error(
                                error_text
                            )
                            yield _build_error_event(
                                code=sdk_error_code(error_text),
                                message=friendly,
                                suggested_action=suggested,
                            )
                        return

                    # ── Poisoned-subprocess self-heal (Layer 2) ───────
                    # A subprocess that was previously interrupted (by the
                    # CompactionGuard ladder or a user Stop) can be left in a
                    # corrupt turn-state.  When the NEXT send() reuses it, it
                    # returns an INSTANT error_during_execution with no error
                    # detail and no streamed content (≈ms after query).  This is
                    # the SAME failure as the zombie detector below (stream ended
                    # instantly after interrupt) but shaped as an error
                    # ResultMessage instead of an empty stream — so it bypassed
                    # that guard, was treated as non-retriable (empty text), and
                    # the dead subprocess was reused on every retry, producing
                    # the "response stops half-way / must send several times"
                    # loop.  Route it into the SAME kill + --resume respawn: a
                    # fresh subprocess loads the conversation from disk, not the
                    # poisoned in-memory state.  Guarded tightly (empty text +
                    # no content + <2s) so a genuine mid-generation error — which
                    # has real text or arrives after streamed content — is still
                    # surfaced, never silently retried.
                    _t0 = self._turn_started_at()
                    streaming_dur = awake_time() - _t0 if _t0 else 0.0
                    if (
                        subtype == "error_during_execution"
                        and not error_text.strip()
                        and not self._parent._content_emitted
                        and streaming_dur < 2.0
                    ):
                        logger.warning(
                            "session_unit.zombie_via_error session_id=%s "
                            "duration=%.3fs subtype=%s error_text=empty "
                            "content_emitted=False — killing for --resume respawn",
                            self._parent.session_id, streaming_dur, subtype,
                        )
                        await self._parent.kill()
                        # Same retriable signal as the empty-stream zombie path
                        # (matches the r"Zombie subprocess detected" pattern in
                        # _is_retriable_error) → send() respawns with --resume.
                        raise RuntimeError(
                            f"Zombie subprocess detected: error_during_execution "
                            f"with no content in {streaming_dur:.1f}s "
                            f"(session_id={self._parent.session_id})"
                        )

                    # ── Request too large for the model service → shed media once ──
                    # Resending the same history fails identically, so on the
                    # primary send() stream (once per user message) hand off to
                    # send()'s restart: stop the CLI, strip the oldest images from
                    # the transcript, --resume and continue. Otherwise it falls
                    # through to the terminal CONTEXT_TOO_LARGE error below.
                    from .session_utils import MEDIA_SHED_MARKER, is_context_overflow
                    if is_context_overflow(error_text) and self._should_restart_for_overflow():
                        self._parent._media_shed_eligible = False
                        logger.warning(
                            "session_unit.context_overflow_shed session_id=%s "
                            "error_text=%.120s — shedding transcript media + resume",
                            self._parent.session_id, error_text,
                        )
                        raise RuntimeError(
                            f"{MEDIA_SHED_MARKER} (session_id={self._parent.session_id})"
                        )

                    # ── An image that is not valid base64 → drop it once ──
                    # The same hand-off: the history carries it, so every later turn
                    # would be refused too.
                    from .session_utils import UNREADABLE_MEDIA_MARKER, is_unreadable_media
                    if is_unreadable_media(error_text) and self._should_restart_for_overflow():
                        self._parent._media_shed_eligible = False
                        logger.warning(
                            "session_unit.unreadable_media session_id=%s error_text=%.120s — "
                            "dropping it from the transcript + resume",
                            self._parent.session_id, error_text,
                        )
                        raise RuntimeError(
                            f"{UNREADABLE_MEDIA_MARKER} (session_id={self._parent.session_id})"
                        )

                    if _is_retriable_error(error_text):
                        raise RuntimeError(f"Retriable SDK error: {error_text}")

                    # Non-retriable error — yield error event and RETURN.
                    # BUG FIX (2026-06-14): Previously this had no return
                    # statement, causing fall-through to the normal result
                    # path below.  Result: (1) backend log showed normal
                    # streaming→idle with result_usage, zero error signal;
                    # (2) frontend received BOTH an error event AND a
                    # normal result event (double-delivery); (3) the
                    # output_tokens=0 empty-response guard (line ~2621)
                    # was bypassed because it checks `not is_error`.
                    # Evidence: session e2c335b9 2026-06-14 16:57-17:08,
                    # two turns with 392 and 0 output tokens showed as
                    # normal completions in logs.
                    logger.warning(
                        "session_unit.sdk_error session_id=%s is_error=%s "
                        "subtype=%s error_text=%.200s",
                        self._parent.session_id, is_error, subtype, error_text,
                    )
                    friendly, suggested = _sanitize_sdk_error(error_text)
                    # terminal=True: this branch is reached ONLY for a NON-retriable
                    # error — the retriable path raised at `if _is_retriable_error(...)`
                    # above, and the zombie path raised before that. A permanent error
                    # (e.g. 400 geo-block) will reproduce identically on re-send, so the
                    # pending-drain finalize must NOT roll the message back to pending
                    # (that re-drives it every IDLE edge forever, and poison_guard
                    # recycles once PER re-drive — the 764x-recycle incident, run_29959bcd).
                    # SCOPE: this cuts the drained-pending RE-DRIVE limb (the 764x driver).
                    # It does NOT change _last_turn_clean, so poison_guard's own design
                    # behavior — recycle-before-reuse ONCE on the next send to a session
                    # whose last turn ended non-clean — is intentionally unchanged (that is
                    # a single bounded recycle, not the unbounded loop this fix targets).
                    # The event is still yielded to the user below, so the error is
                    # surfaced, never silently dropped.
                    yield _build_error_event(
                        code=sdk_error_code(error_text), message=friendly,
                        # what the CLI said, for the card's disclosure: the message
                        # replaces it when the model could not be reached
                        detail=error_text[:300] if model_blocked_kind(error_text) else None,
                        suggested_action=suggested, terminal=True,
                    )
                    # Clear stale sub-agent progress (matches
                    # turn_limit_reached and interrupt paths).
                    self._parent._active_agent_tools = {}
                    # Transition to IDLE — session is not broken, just this
                    # turn failed.  User can retry.  Matches the interrupted
                    # path (line ~2484) which also transitions to IDLE.
                    self._turn_over()
                    self._parent.last_used = awake_time()
                    # If CLI subprocess died (the error it returned may have
                    # been its dying gasp), clear client refs so next send()
                    # respawns instead of writing to a dead pipe.
                    # _sdk_session_id is preserved for --resume on respawn.
                    if self._parent.pid:
                        try:
                            probe_pid(self._parent.pid)  # liveness check
                        except (ProcessLookupError, OSError):
                            # Process is dead — clear refs
                            self._parent._client = None
                            self._parent._wrapper = None
                    # Still track usage for cost accounting (even failed
                    # turns consume input tokens for the prompt).
                    self._parent._lifecycle_response_count += 1
                    usage = getattr(message, "usage", None) or {}
                    logger.info(
                        "session_unit.result_usage session_id=%s "
                        "raw_usage=%s input_tokens=%s model=%s "
                        "lifecycle_response=%d (ERROR path)",
                        self._parent.session_id,
                        usage,
                        usage.get("input_tokens") if usage else None,
                        self._parent._model_name,
                        self._parent._lifecycle_response_count,
                    )
                    # Yield result event so frontend knows the turn ended
                    yield self._with_steer_rounds(_steer_rounds, {
                        "type": "result",
                        "subtype": "sdk_error",
                        "stop_reason": "error",
                        "session_id": self._parent.session_id,
                        "duration_ms": getattr(message, "duration_ms", 0),
                        "total_cost_usd": getattr(message, "total_cost_usd", None),
                        "num_turns": getattr(message, "num_turns", 1),
                        "usage": {
                            "input_tokens": usage.get("input_tokens"),
                            "output_tokens": usage.get("output_tokens"),
                            "cache_read_input_tokens": usage.get("cache_read_input_tokens"),
                            "cache_creation_input_tokens": usage.get("cache_creation_input_tokens"),
                        } if usage else None,
                    })
                    # Emit context metadata so frontend updates context
                    # ring/bar — especially important for timeout errors
                    # that correlate with large contexts.
                    for meta_event in self._parent._emit_post_stream_metadata(
                        usage, num_turns=getattr(message, "num_turns", 1) or 1,
                    ):
                        yield meta_event
                    return

                # Yield result event with usage metrics
                self._parent._lifecycle_response_count += 1
                usage = getattr(message, "usage", None) or {}
                logger.info(
                    "session_unit.result_usage session_id=%s "
                    "raw_usage=%s input_tokens=%s model=%s "
                    "lifecycle_response=%d",
                    self._parent.session_id,
                    usage,
                    usage.get("input_tokens") if usage else None,
                    self._parent._model_name,
                    self._parent._lifecycle_response_count,
                )

                # ── Observability: cache miss detection ───────────
                # A cache miss (cache_read=0) with large context means
                # full prompt was re-sent to Bedrock — latency spike
                # risk and potential timeout trigger.  Log for
                # post-mortem diagnosis.
                cache_read = usage.get("cache_read_input_tokens") or 0
                cache_create = usage.get("cache_creation_input_tokens") or 0
                if cache_read == 0 and cache_create > 50_000:
                    logger.info(
                        "session_unit.cache_miss session_id=%s "
                        "cache_creation=%d cache_read=0 — full prompt "
                        "sent (latency risk)",
                        self._parent.session_id, cache_create,
                    )

                stop_reason = getattr(message, "stop_reason", None) or ""
                subtype = getattr(message, "subtype", "") or ""

                # Log stop_reason for observability — especially important
                # for detecting max_tokens truncation (model forced to stop
                # mid-sentence). Distinct from end_turn (model chose to stop).
                if stop_reason and stop_reason != "end_turn":
                    logger.warning(
                        "session_unit.non_standard_stop session_id=%s "
                        "stop_reason=%s subtype=%s output_tokens=%s "
                        "content_emitted=%s",
                        self._parent.session_id,
                        stop_reason,
                        subtype,
                        (usage.get("output_tokens") or 0) if usage else 0,
                        self._parent._content_emitted,
                    )

                # ── Retry guards — MUST run BEFORE yielding `result` ──
                # A `result` event is the definitive turn-end signal for the
                # frontend (it stops the spinner, marks the tab idle, clears
                # pending state). If we yield it and THEN raise-for-retry, the
                # frontend finalizes the turn while the backend respawns and
                # keeps streaming — a torn state: the retry's `session_start`
                # arrives in idle mode (reducer no-op, no setIsStreaming(true))
                # so the retried content streams into a tab the UI thinks is
                # done. Raising HERE means a blank/degraded turn never reaches
                # the frontend as a turn-end; send() respawns and the retry's
                # session_start lands while still STREAMING → UI stays armed.
                _t0 = self._turn_started_at()
                streaming_dur = awake_time() - _t0 if _t0 else None
                output_tok = (usage.get("output_tokens") or 0) if usage else 0

                # (a) Post-interrupt corruption: warm-but-broken subprocess
                # returns an empty ResultMessage instantly (<2s, no content).
                # See: 2026-03-22 12:36:08 instant idle after interrupt.
                if (
                    streaming_dur is not None
                    and streaming_dur < 2.0
                    and not self._parent._content_emitted
                    and not is_error
                    and saw_assistant_message  # Only degraded if LLM tried to respond
                ):
                    logger.warning(
                        "session_unit.empty_result_detected "
                        "session_id=%s duration=%.3fs — subprocess "
                        "degraded after interrupt, killing for respawn",
                        self._parent.session_id, streaming_dur,
                    )
                    await self._parent.kill()
                    raise RuntimeError(
                        f"Empty result from degraded subprocess: "
                        f"stream ended in {streaming_dur:.1f}s with no "
                        f"content (session_id={self._parent.session_id})"
                    )

                # (b) API empty / blank-success no-op at any duration:
                # Bedrock 429/503/timeout (empty subtype) OR a subtype="success"
                # envelope with 0 output tokens and no content — the live
                # blank-turn bug (session 2e87b27f 2026-06-26 17:43). Raising
                # triggers the send() retry loop (string matched by
                # _is_retriable_error). Predicate shared with the regression
                # test via _is_blank_api_result so the two can never drift.
                #
                # Not for a CLI-initiated turn: nobody sent it, so there is
                # nothing to retry (that path has no retry loop, and raising
                # there crash-killed the CLI). The CLI ends such a turn with a
                # zero-usage success and no model call when a queued message
                # takes over (session e4f3397f 2026-10-22: a stopped agent's
                # notification turn, run 40s later by the sink). It just ends.
                if _is_injected_turn(self._parent) and _is_blank_api_result(
                    content_emitted=self._parent._content_emitted,
                    is_error=is_error,
                    interrupted=(self._parent._interrupted
                                 or getattr(self._parent, "_user_stopped_current_turn", False) is True),
                    output_tokens=output_tok,
                    subtype=subtype,
                ):
                    logger.info(
                        "session_unit.injected_turn_empty session_id=%s — the CLI "
                        "ended its own turn with no output; ending it quietly",
                        self._parent.session_id,
                    )
                elif _is_blank_api_result(
                    content_emitted=self._parent._content_emitted,
                    is_error=is_error,
                    interrupted=(self._parent._interrupted
                                 or getattr(self._parent, "_user_stopped_current_turn", False) is True),
                    output_tokens=output_tok,
                    subtype=subtype,
                ):
                    # The CLI's own clock for this turn (duration_ms) and its
                    # model time (duration_api_ms); streaming_dur is since the
                    # turn's first frame, which for a buffered turn includes
                    # the time it sat queued (e4f3397f: "40.1s" for a 0ms turn).
                    _cli_s = (getattr(message, "duration_ms", 0) or 0) / 1000
                    _api_s = (getattr(message, "duration_api_ms", 0) or 0) / 1000
                    logger.warning(
                        "session_unit.api_empty_response session_id=%s "
                        "duration=%.1fs api=%.1fs since_first_frame=%.1fs "
                        "output_tokens=0 subtype='%s' — "
                        "raising for retry (before result yield)",
                        self._parent.session_id,
                        _cli_s, _api_s,
                        streaming_dur or 0,
                        subtype,
                    )
                    raise RuntimeError(
                        f"API returned empty response (output_tokens=0, "
                        f"duration={_cli_s:.1f}s) — likely "
                        f"transient 429/503/timeout "
                        f"(session_id={self._parent.session_id})"
                    )

                # ── Leak dead-end → continue on the SAME warm subprocess ──
                # The turn ended (stop_reason=end_turn) right after the model
                # wrote its tool call as text, so the action never ran and the
                # turn would stop with nothing done. The CLI already self-heals
                # the stop_reason=tool_use shape in-process ("Your tool call was
                # malformed…" → real tool_use); it misses this one. Do the same
                # here: no kill, no respawn, no --resume, and no `result` to the
                # frontend — just send a short corrective message into the live
                # conversation and keep reading the same stream, so the user
                # sees the action run. Bounded by _MAX_LEAK_CONTINUATIONS
                # consecutive tries without a real tool_use (loop guard only —
                # it never cuts off real work). A user Stop is respected.
                if (
                    _leak_tail
                    and _leak_continuations < self._MAX_LEAK_CONTINUATIONS
                    and not self._parent._interrupted
                    and not getattr(self._parent, "_user_stopped_current_turn", False)
                    and self._parent._client is not None
                ):
                    _leak_continuations += 1
                    _leak_tail = False
                    logger.warning(
                        "session_unit.tool_call_leak_continue session_id=%s "
                        "attempt=%d/%d stop_reason=%s — turn ended on a "
                        "text-channel tool call; continuing in-process",
                        self._parent.session_id, _leak_continuations,
                        self._MAX_LEAK_CONTINUATIONS, stop_reason,
                    )
                    self._record_token_usage_bg(message)
                    await write_user_message(
                        self._parent, self._LEAK_CONTINUATION_PROMPT, kind="leak")
                    response_iter = self._turn_iter()
                    is_first_message = True
                    continue
                if _leak_tail:
                    logger.warning(
                        "session_unit.tool_call_leak_unrecovered session_id=%s "
                        "continuations=%d — ending turn",
                        self._parent.session_id, _leak_continuations,
                    )

                # Glitch prefix seen but no safe mid-turn boundary came (or the
                # restart budget was used): the transcript still holds it. Flag
                # it so the next send() cleans it before the CLI reads it again.
                if _glitch_pending:
                    self._parent._transcript_poisoned = True
                    logger.warning(
                        "session_unit.tool_call_glitch_deferred_clean session_id=%s "
                        "— transcript flagged for cleaning before the next send",
                        self._parent.session_id,
                    )

                # run_cce6f4b9: the TURN-END git sweep (sweep_turn_delta) was DELETED —
                # live WRITE surfacing is now the event-driven per-tool emit above
                # (_build_file_write_events at each ToolResult), which is session-correct
                # and progressive. Non-parent writes (sub-agent/skill/CLI/hook) are not
                # surfaced live. Nothing to emit here — go straight to the `result` yield.

                yield self._with_steer_rounds(_steer_rounds, {
                    "type": "result",
                    "subtype": subtype,
                    "stop_reason": stop_reason,
                    "session_id": self._parent.session_id,
                    "duration_ms": getattr(message, "duration_ms", 0),
                    "total_cost_usd": getattr(message, "total_cost_usd", None),
                    "num_turns": getattr(message, "num_turns", 1),
                    "usage": {
                        "input_tokens": usage.get("input_tokens"),
                        "output_tokens": usage.get("output_tokens"),
                        "cache_read_input_tokens": usage.get("cache_read_input_tokens"),
                        "cache_creation_input_tokens": usage.get("cache_creation_input_tokens"),
                    } if usage else None,
                })


                # ── Context usage & metadata bridge ────────────────
                result_num_turns = getattr(message, "num_turns", 1) or 1
                for meta_event in self._parent._emit_post_stream_metadata(
                    usage, num_turns=result_num_turns,
                ):
                    yield meta_event

                # ── Health sensor: record turn metrics ─────────────
                # Fresh RSS feeds the self-healing system.
                # Uses get_process_rss_mb() for real-time sampling instead
                # of _peak_tree_rss_bytes (which only updates every 60s via
                # LifecycleManager). Falls back to peak if sampling returns 0.
                fresh_rss = get_process_rss_mb(self._parent.pid) if self._parent.pid else 0
                turn_rss = fresh_rss or (self._parent._peak_tree_rss_bytes // (1024 * 1024))
                self._parent._health_sensor.record_turn(
                    rss_mb=turn_rss,
                    had_error=False,
                )

                # ── MCP health check (first response only) ────────
                if not self._parent._mcp_health_checked and self._parent._configured_mcps:
                    try:
                        mcp_warning = await self._parent._check_mcp_health()
                        if mcp_warning:
                            yield mcp_warning
                    except Exception as mcp_exc:
                        logger.debug(
                            "session_unit.mcp_health_check_error "
                            "session_id=%s: %s",
                            self._parent.session_id, mcp_exc,
                        )

                # ── Post-interrupt corruption & blank-result retry guards ──
                # MOVED earlier — these now run BEFORE the `result` yield above
                # (a blank/degraded turn must never reach the frontend as a
                # turn-end, or the retry streams into a UI that thinks it's
                # done). See the "Retry guards" block above the yield.

                ended_here = self._turn_over()
                self._parent.last_used = awake_time()
                self._parent._retry_count = 0
                # Resume-poison guard: this is the ONE clean-completion point —
                # a real ResultMessage reached the user after the blank/degraded
                # retry guards above did NOT fire. Bless the subprocess so the
                # next send() may reuse it warm (fast path). Every other turn end
                # (interrupt / disconnect / error / max_turns) leaves the flag
                # False (set on STREAMING entry), forcing a recycle-before-reuse.
                if ended_here:
                    self._parent._last_turn_clean = True

                # ── Proactive RSS check (Trigger B: post-turn) ────
                # Now in IDLE: the lifecycle's one RSS restart, for this unit
                # (compact → kill → lazy resume on next send()).
                try:
                    from . import session_registry
                    if session_registry.lifecycle_manager is not None:
                        await session_registry.lifecycle_manager._proactive_rss_restart(
                            [self._parent])
                except Exception as rss_exc:
                    logger.debug(
                        "session_unit.post_turn_rss_check failed "
                        "(non-fatal): %s", rss_exc,
                    )

                # ── Proactive soft-compaction REMOVED (run_2b1957f8) ──
                # A post-turn LLM /compact at 60% held _client_io for up to
                # 300s, blocking the user's next send() at the turn boundary
                # ("streaming freezes at 60%"). Context is now managed by the
                # CLI's built-in autocompact (autoCompactWindow, 75% of the
                # window — prompt_builder) + manual refresh — neither holds our
                # _client_io lock, so no turn-boundary freeze.

                return

        # Stream ended without a result message.
        if self._parent.state == SessionState.STREAMING:
            # ── Zombie detection ──────────────────────────────────
            # If the stream ended very fast (< 2s) with no content,
            # the subprocess is likely dead (e.g. corrupted after
            # interrupt).  Kill it so the caller's retry logic can
            # respawn a fresh process with --resume.
            _t0 = self._turn_started_at()
            streaming_dur = awake_time() - _t0 if _t0 else 0.0
            if streaming_dur < 2.0 and not self._parent._content_emitted:
                logger.warning(
                    "session_unit.zombie_detected session_id=%s "
                    "duration=%.3fs content_emitted=False — killing "
                    "subprocess for respawn",
                    self._parent.session_id, streaming_dur,
                )
                await self._parent.kill()
                raise RuntimeError(
                    f"Zombie subprocess detected: stream ended in "
                    f"{streaming_dur:.1f}s with no content "
                    f"(session_id={self._parent.session_id})"
                )

            self._parent._transition(SessionState.IDLE)
            self._parent.last_used = awake_time()

    # ═══════════════════════════════════════════════════════════════
    # End of migrated methods
    # ═══════════════════════════════════════════════════════════════
