"""model_wait — a chat turn that failed because the model could not be reached waits, and
continues by itself once when the model is reachable again.

Design: docs/design/2026-12-24-chat-turn-waits-for-model.md. The region refusal, a
connection failure and missing credentials (``session_utils.MODEL_BLOCKED_CODES``, one
classifier with CDF: ``core/ingestion/unreachable.py``) say nothing about the turn: sent
again at once it fails again, sent when the network is back it works. No other error ever
waits, so this is not a retry of failed turns.

Who waits: a turn the person started (a message they typed, one of theirs that was
queued, a continuation of this module or after a restart (``core/restart_continue``), and
an answer or a background report that follows one of those), and the word that a run or a
red line needs the session (``core/swarm_out_wake``; while it waits, that module sends it
nothing more). Never in a channel's session and never in one dispatched to a Hive. The
router says so on the unit (``TurnWait``) when it admits a turn; a Bot, a job and an item of
Needs You have their own way to try again, so their turns carry none.

What a wait is: one row per session (``model_waits``), read into memory at start-up. It
is gone when any of these deletes it, and exactly one can: its continuation (``take``,
once the turn is claimed and holds a slot), the person's next message, Stop, Stop
waiting, deleting the session (``end``). A continuation that took its row runs or is lost
with the process; it is never started a second time here (one the process's end cut is
closed and continued by ``core/restart_continue``, like any turn).

The probe: one model call with one output token for all waits together, ``PROBE_PAUSES``
apart, by a loop that ends when nothing waits. ``try_now`` runs one at once, or joins the
one running.

The continuation is a turn with no user message (``run_conversation(resume_wait=)``,
source ``resume``): the CLI resumes its own transcript, tool results included, and gets
``PROMPT``. When it is refused again with nothing produced (the probe and the CLI can take
different paths), the session waits on with a pause (``PAUSES``), and after
``MAX_FRUITLESS`` such turns in a row no more.

Public: ``TurnWait``, ``Wait``, ``ModelWaits``, ``waits()``, ``probe_model``, ``PROMPT``.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from contextlib import aclosing
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Callable, Optional
from uuid import uuid4

logger = logging.getLogger(__name__)

#: seconds before the first probe, the second, ...; the last one repeats
PROBE_PAUSES = (15.0, 30.0, 60.0, 120.0)
#: how long a session is left alone after its 0th, 1st, 2nd continuation in a row that was
#: refused with nothing produced
PAUSES = (0.0, 60.0, 300.0)
MAX_FRUITLESS = len(PAUSES)
#: one probe: connect and read bounds are the Bedrock client's (jobs.bedrock)
PROBE_READ_TIMEOUT_S = 15

PROMPT = (
    "[System: your last model request was not sent because the model could not be reached "
    "from this network. It can be reached again. Continue from where the conversation "
    "stopped: finish what was asked and is not answered yet. Work already done stays "
    "done: do not repeat a tool call whose result is already in the conversation.]"
)


@dataclass(frozen=True)
class TurnWait:
    """On a unit: its current turn is one that waits when the model cannot be reached.
    ``enable_*``: how the turn was sent, so its continuation gets the same tools.
    ``fruitless``: for a continuation, the refused ones in a row before it."""
    enable_skills: bool = False
    enable_mcp: bool = False
    fruitless: int = 0


@dataclass(frozen=True)
class Wait:
    """One ``model_waits`` row. ``outcome_at``: the ``at`` of the turn_outcome that
    failed, so the chat shows the wait on that turn's card."""
    session_id: str
    wait_id: str
    kind: str
    outcome_at: str
    attempts: int = 0
    not_before: float = 0.0
    enable_skills: bool = False
    enable_mcp: bool = False
    created_at: str = ""


def still_waiting_event(wait: Wait) -> dict:
    """The error that ends a continuation of *wait* which never reached the model: the
    one it waits for, so its turn waits on as one that was refused (``turn_ended``)."""
    from .session_utils import MODEL_BLOCKED_CODES, _build_error_event, model_blocked_text
    message, action = model_blocked_text(wait.kind)
    return _build_error_event(code=MODEL_BLOCKED_CODES[wait.kind], message=message,
                              suggested_action=action, terminal=True)


async def continuation_events(events: AsyncIterator[dict], wait: Wait) -> AsyncIterator[dict]:
    """The events of the continuation of *wait*, with every way it can fail told as an
    error of the turn (nobody holds its request, so nothing else would show it):

    - it was not sent (the unit was busy after all), or the CLI's transcript was gone (the
      next one starts from the stored history): it waits on, ``still_waiting_event``;
    - an exception: an error like any other, with Continue on its card. One raised before
      the first event is not the turn's (it had not taken its wait): nothing is shown, and
      a wait that is still stored waits on."""
    from .session_utils import _build_error_event, _sanitize_sdk_error, sdk_error_code
    begun = False                    # the first event comes after ``take``
    try:
        async with aclosing(events) as inner:   # type: ignore[type-var]
            async for event in inner:
                begun = True
                if event.get("type") == "error" and (
                        event.get("history_dropped") or event.get("code") == "SESSION_BUSY"):
                    event = still_waiting_event(wait)
                yield event
    except Exception as exc:  # noqa: BLE001 — told to the person, logged for us
        if not begun:
            raise                    # logged by ``ModelWaits._continue``
        logger.exception("model_wait.continuation_broke session_id=%s", wait.session_id)
        message, action = _sanitize_sdk_error(str(exc))
        yield _build_error_event(code=sdk_error_code(str(exc), "CONVERSATION_ERROR"),
                                 message=message or type(exc).__name__, suggested_action=action,
                                 terminal=True)


def _service_refused(exc: BaseException) -> bool:
    """The model service itself answered with an error of its own (throttled, no access to
    this model, ...): it can be reached. A 5xx, and a 4xx page of something in between (a
    proxy: botocore then has only the number as the code), are not that."""
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return False
    status = (response.get("ResponseMetadata") or {}).get("HTTPStatusCode")
    code = str((response.get("Error") or {}).get("Code") or "")
    return isinstance(status, int) and 400 <= status < 500 and bool(code) and not code.isdigit()


def _probe_endpoint(base: str, model_id: str) -> str:
    """The probe at the person's own Bedrock endpoint (a company gateway): the request the
    CLI sends there, with the Bedrock API key when chat runs on one. Any answer but the
    region refusal and a 5xx means the endpoint is there."""
    from urllib.parse import quote

    import httpx

    from core.ingestion.unreachable import REGION_BLOCK
    from jobs.bedrock import CONNECT_TIMEOUT, chat_api_key
    key = chat_api_key()
    try:
        answer = httpx.post(
            f"{base.rstrip('/')}/model/{quote(model_id, safe='')}/invoke",
            headers={"authorization": f"Bearer {key}"} if key else {},
            json={"anthropic_version": "bedrock-2023-05-31", "max_tokens": 1,
                  "messages": [{"role": "user", "content": "ok"}]},
            timeout=httpx.Timeout(PROBE_READ_TIMEOUT_S, connect=CONNECT_TIMEOUT))
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        logger.info("model_wait.probe reached=False own_endpoint error=%s", type(exc).__name__)
        return "connection"
    kind = ("region" if REGION_BLOCK in answer.text.lower()
            else "connection" if answer.status_code >= 500 else "")
    logger.info("model_wait.probe reached=%s own_endpoint status=%d", not kind, answer.status_code)
    return kind


def probe_model() -> str:
    """Ask the chat's default model for one token, where the CLI asks: Bedrock, or the
    endpoint the person set in ``ANTHROPIC_BEDROCK_BASE_URL``. ``""`` when the model was
    reached, else why not (``unreachable.KINDS``). Blocking."""
    from core.app_config_manager import DEFAULT_CONFIG, AppConfigManager
    from core.ingestion.unreachable import unreachable_kind
    from jobs.bedrock import converse_with_retry, get_model_id
    model = AppConfigManager.instance().get("default_model") or DEFAULT_CONFIG["default_model"]
    own_endpoint = os.environ.get("ANTHROPIC_BEDROCK_BASE_URL", "").strip()
    if own_endpoint:
        return _probe_endpoint(own_endpoint, get_model_id(model))
    try:
        converse_with_retry(messages=[{"role": "user", "content": [{"text": "ok"}]}], system=[],
                            inference_config={"maxTokens": 1}, model_id=get_model_id(model),
                            read_timeout=PROBE_READ_TIMEOUT_S, max_attempts=1, feature="model_probe")
        return ""
    except Exception as exc:  # noqa: BLE001 — every failure of the call is an answer
        kind = unreachable_kind(exc)
        reached = not kind and _service_refused(exc)
        logger.info("model_wait.probe reached=%s kind=%s error=%s", reached, kind or "-",
                    type(exc).__name__)
        return "" if reached else (kind or "connection")


class ModelWaits:
    """The waits of this backend (module docstring). ``probe``: the blocking call that
    says whether the model is reachable (tests give their own)."""

    def __init__(self, probe: Optional[Callable[[], str]] = None) -> None:
        self._probe_call = probe
        self._router: Any = None
        self._waits: dict[str, Wait] = {}
        self._loaded = False
        self._lock = asyncio.Lock()              # the memory and the table change together
        self._loop_task: Optional[asyncio.Task] = None
        self._probe_task: Optional[asyncio.Task] = None
        self._running: dict[str, asyncio.Task] = {}   # continuations, by session
        # the open turn a Stop came for, by session, until that turn's end is handled: a
        # turn stopped while it was closing has no wait to delete yet
        self._stopped: dict[str, str] = {}

    # ── life ──────────────────────────────────────────────────────

    async def start(self, router: Any) -> None:
        """Read the waits a restart left and go on waiting for them. Never raises."""
        from database import db
        self._router = router
        try:
            async with self._lock:
                for row in await db.list_model_waits():
                    wait = Wait(**{**row, "enable_skills": bool(row["enable_skills"]),
                                   "enable_mcp": bool(row["enable_mcp"])})
                    session = await db.sessions.get(wait.session_id)
                    if session is None:
                        await db.delete_model_wait(wait.session_id)
                        continue
                    # its state (the waiting card) is read from the unit
                    router.get_or_create_unit(wait.session_id, session["agent_id"])
                    self._waits[wait.session_id] = wait
                self._loaded = True
        except Exception as exc:  # noqa: BLE001 — chat works without the waits
            logger.error("model_wait.load_failed: %s", exc)
            return
        if self._waits:
            logger.info("model_wait.loaded waits=%d", len(self._waits))
            self._restart_loop()

    def close(self) -> None:
        """The backend stops: no more probes (the rows stay)."""
        for task in (self._loop_task, self._probe_task):
            if task is not None and not task.done():
                task.cancel()

    # ── what the router and the routes ask ────────────────────────

    def waiting(self, session_id: str) -> bool:
        return session_id in self._waits

    def entry(self, session_id: str) -> Optional[dict]:
        """The session's wait as its state carries it (core/session_state)."""
        wait = self._waits.get(session_id)
        return {"kind": wait.kind, "outcome_at": wait.outcome_at} if wait else None

    async def turn_ended(self, router: Any, session_id: Optional[str], unit: Any,
                         outcome: dict, *, source: str, produced: bool) -> None:
        """A turn ended with *outcome* (its ``turn_outcome`` block), while it still holds
        the session: store a wait when it is one that waits. ``source``: the turn's;
        ``produced``: the model wrote something in it. Never raises."""
        try:
            await self._turn_ended(router, session_id, unit, outcome, source, produced)
        except Exception as exc:  # noqa: BLE001 — the turn ended either way
            logger.error("model_wait.store_failed session_id=%s: %s", session_id, exc)
        finally:
            self._stopped.pop(session_id or "", None)

    async def _turn_ended(self, router: Any, session_id: Optional[str], unit: Any,
                          outcome: dict, source: str, produced: bool) -> None:
        from .session_utils import MODEL_BLOCKED_CODES
        turn = getattr(unit, "_model_wait", None)
        kind = next((k for k, code in MODEL_BLOCKED_CODES.items() if code == outcome.get("code")), None)
        if (not session_id or kind is None or outcome.get("ended") != "error"
                or not isinstance(turn, TurnWait)
                or getattr(unit, "_user_stopped_current_turn", False) is True):
            return
        attempts = turn.fruitless + 1 if source == "resume" and not produced else 0
        if attempts >= MAX_FRUITLESS:
            logger.warning("model_wait.gave_up session_id=%s after=%d", session_id, attempts)
            return
        from . import hive_review
        if await asyncio.to_thread(hive_review.immediate, session_id):
            return   # a dispatched task: whoever sent it decides
        await self._put(router, Wait(
            session_id=session_id, wait_id=uuid4().hex, kind=kind,
            outcome_at=str(outcome.get("at") or ""), attempts=attempts,
            not_before=time.time() + PAUSES[attempts] if attempts else 0.0,
            enable_skills=turn.enable_skills, enable_mcp=turn.enable_mcp,
            created_at=datetime.now(timezone.utc).isoformat()))

    async def _put(self, router: Any, wait: Wait) -> None:
        from database import db

        from . import session_events
        async with self._lock:
            stopped = self._stopped.get(wait.session_id)
            if stopped is not None and stopped == session_events.hub().open_turn_id(wait.session_id):
                logger.info("model_wait.not_stored session_id=%s: stopped while it ended",
                            wait.session_id)
                return
            await db.put_model_wait(asdict(wait))
            first = not self._waits
            self._waits[wait.session_id] = wait
        self._router = self._router or router
        logger.info("model_wait.waiting session_id=%s kind=%s attempts=%d", wait.session_id,
                    wait.kind, wait.attempts)
        self._publish(wait.session_id)
        if first or self._loop_task is None or self._loop_task.done():
            self._restart_loop()

    async def end(self, session_id: str, why: str) -> bool:
        """The session waits no more (the person wrote, stopped, deleted it): nothing
        continues it. True when it was waiting."""
        from database import db
        async with self._lock:       # asked under it: a wait being stored now is ended too
            if self._loaded and session_id not in self._waits:
                return False
            known = self._waits.pop(session_id, None) is not None
            try:
                known = await db.delete_model_wait(session_id) or known
            except Exception as exc:  # noqa: BLE001 — not continued by this process either way
                logger.error("model_wait.delete_failed session_id=%s: %s", session_id, exc)
        if known:
            logger.info("model_wait.ended session_id=%s why=%s", session_id, why)
            self._publish(session_id)
        return known

    async def stop(self, session_id: str, why: str) -> bool:
        """``end``, for the turn that is open now too: when that one cannot reach the
        model it stores no wait. A continuation that has not begun to answer yet is
        cancelled, as a send is when its request is aborted; one that streams is the
        unit's to stop."""
        from . import session_events
        turn_id = session_events.hub().open_turn_id(session_id)
        if turn_id is not None:
            self._stopped[session_id] = turn_id      # before any await: see _put
        ended = await self.end(session_id, why)
        task = self._running.get(session_id)
        if task is not None and not task.done():
            unit = self._router.get_unit(session_id) if self._router is not None else None
            if getattr(getattr(unit, "state", None), "value", None) not in ("streaming", "waiting_input"):
                task.cancel()
                return True
        return ended

    async def take(self, wait: Wait) -> bool:
        """The continuation of *wait* is about to run: True for exactly one caller, and
        only while the session still waits on it."""
        from database import db
        async with self._lock:
            current = self._waits.get(wait.session_id)
            if current is None or current.wait_id != wait.wait_id:
                return False
            del self._waits[wait.session_id]
            try:
                taken = await db.delete_model_wait(wait.session_id, wait.wait_id)
            except Exception as exc:  # noqa: BLE001 — not run rather than run twice
                logger.error("model_wait.take_failed session_id=%s: %s", wait.session_id, exc)
                taken = False
        self._publish(wait.session_id)
        return taken

    async def try_now(self, session_id: str) -> dict:
        """The person asked: probe now. ``reachable`` is None when nothing waits."""
        if session_id not in self._waits:
            return {"waiting": False, "reachable": None}
        reachable = await self.probe() == ""
        wait = self._waits.get(session_id)
        if reachable:
            if wait is not None:
                self._waits[session_id] = replace(wait, not_before=0.0)
            self._continue_due()
        return {"waiting": wait is not None, "reachable": reachable}

    # ── the probe and its loop ────────────────────────────────────

    async def probe(self) -> str:
        """One probe at a time: a second asker gets the running one's answer."""
        if self._probe_task is None or self._probe_task.done():
            from . import executors
            self._probe_task = asyncio.ensure_future(
                executors.run_in("model_probe", self._probe_call or probe_model))
        try:
            return await asyncio.shield(self._probe_task)
        except Exception as exc:  # noqa: BLE001 — a probe that broke is "not reached"
            logger.error("model_wait.probe_broke: %s", exc, exc_info=True)
            return "connection"

    def _restart_loop(self) -> None:
        if self._loop_task is not None and not self._loop_task.done():
            self._loop_task.cancel()
        self._loop_task = asyncio.create_task(self._run(), name="model-wait")

    async def _run(self) -> None:
        n = 0
        while self._waits:
            pause = PROBE_PAUSES[min(n, len(PROBE_PAUSES) - 1)]
            earliest = min(w.not_before for w in self._waits.values()) - time.time()
            await asyncio.sleep(max(pause, earliest))
            n += 1
            if not self._due():
                continue
            if await self.probe() == "":
                self._continue_due()

    def _due(self) -> list[Wait]:
        """The waits whose pause is over and whose session is free to take a turn."""
        now = time.time()
        return [w for w in self._waits.values()
                if w.not_before <= now and w.session_id not in self._running
                and not self._router.is_busy(w.session_id)]

    def _continue_due(self) -> None:
        for wait in self._due():
            self._running[wait.session_id] = asyncio.create_task(
                self._continue(wait), name=f"model-wait-{wait.session_id[:8]}")

    async def _continue(self, wait: Wait) -> None:
        """Run the session's continuation turn to its end. The turn takes the wait itself
        (``take``) once it holds the session and a slot; when it cannot, the wait stays."""
        from database import db
        try:
            session = await db.sessions.get(wait.session_id)
            if session is None:
                await self.end(wait.session_id, "session gone")
                return
            logger.info("model_wait.continue session_id=%s", wait.session_id)
            turn = self._router.run_conversation(
                agent_id=session["agent_id"], user_message=PROMPT, session_id=wait.session_id,
                enable_skills=wait.enable_skills, enable_mcp=wait.enable_mcp,
                input_origin="system", steer=False, resume_wait=wait)
            async with aclosing(turn) as events:
                async for _event in events:
                    pass
        except Exception as exc:  # noqa: BLE001 — it had not begun: a later round tries again
            logger.warning("model_wait.continue_failed session_id=%s: %s", wait.session_id,
                           type(exc).__name__, exc_info=True)
        finally:
            self._running.pop(wait.session_id, None)

    def _publish(self, session_id: str) -> None:
        if self._router is not None:
            from . import session_state
            session_state.publish(self._router, session_id)


_WAITS: Optional[ModelWaits] = None


def waits() -> ModelWaits:
    """This backend's waits."""
    global _WAITS
    if _WAITS is None:
        _WAITS = ModelWaits()
    return _WAITS
