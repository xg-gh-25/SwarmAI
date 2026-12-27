"""Whether the Bots can use the model now (the account's sign-in, the network, the region).

A wake needs the model. When it cannot be reached, every wake fails the same way and says
nothing about the Bot or its work, so the runtime holds the wakes instead of repeating them:

- ``blocked()``: why the model cannot be reached, as a kind of
  ``core.ingestion.unreachable.KINDS`` (``credentials``, ``region``, ``connection``), or
  ``""``. The account's sign-in is read from its record (``aws_account.sign_in_lost``: no
  call, so a sign-in that ended is known before any wake fails); the other kinds, and a
  sign-in the record does not know about, are what a wake's model call failed with
  (``note``).
- ``core.bots.triggers`` wakes no Bot for work that needs the model while it is blocked (the
  work stays outstanding), and a wake that runs all the same (a timer: the day's digest
  needs no model; a reminder due) takes up none of it and is recorded with ``blocked``,
  which the failure streak skips (``core.bots.ledger``).
- ``came_back(now)``: asked at each tick of the runtime; a noted block is probed with one
  call for one token (``core.model_wait.probe_model``, on its own thread pool) every
  ``PROBE_EVERY_S``, and the first tick that finds the model back says so once, so every
  Bot is checked at once. The probe and a session can take different paths: a wake that
  fails within ``WRONG_WITHIN_S`` of a probe that answered makes the next one wait that
  long. A sign-in that ended needs no probe, and once it is back nothing waits.

Kept in memory: a new backend learns it again from the record or from one failed wake.

Public: ``blocked``, ``status``, ``note``, ``kind_of``, ``hold``, ``ask_soon``,
``came_back``, ``words``, ``PROBE_EVERY_S``, ``WRONG_WITHIN_S``.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any, Optional

logger = logging.getLogger(__name__)

PROBE_EVERY_S = 120.0
WRONG_WITHIN_S = 600.0

_WORDS = {"credentials": "the AWS sign-in for the model has ended",
          "region": "the model refuses calls from this network's region",
          "connection": "the network cannot reach the model"}

#: ``kind``: what a model call failed with ("" when none did since the last probe that
#: answered); ``since``: when it was first seen; ``ask_at``: the monotonic time from which
#: the next probe may run; ``held``: a wake was held or failed for it, so its end is news;
#: ``back_at``: the monotonic time of the last probe that answered
_state: dict[str, Any] = {"kind": "", "since": "", "ask_at": 0.0, "held": False, "back_at": None}


def _sign_in_lost() -> bool:
    from core import aws_account
    return aws_account.sign_in_lost() and aws_account.get_chat_via() != "bedrock_key"


def _since(kind: str) -> None:
    if not _state["since"]:
        _state["since"] = datetime.now(timezone.utc).isoformat()
        logger.info("bots: the model cannot be reached (%s); wakes wait for it", kind)


def blocked() -> str:
    """Why the model cannot be reached now, or ``""``. No network."""
    return "credentials" if _sign_in_lost() else str(_state["kind"])


def status() -> Optional[dict]:
    """``{"kind", "since"}`` while blocked (``since`` ISO, empty when no wake met it yet)."""
    kind = blocked()
    return {"kind": kind, "since": _state["since"]} if kind else None


def words(kind: str) -> str:
    """What a wake's record says it waits for."""
    return f"the model could not be reached: {_WORDS.get(kind, kind)}. It goes on by itself"


def kind_of(error: Any) -> str:
    """The kind of a failed model call: an SDK exception, or the error code of a session
    (``UnattendedRun.code``); ``""`` when it says anything else."""
    if isinstance(error, BaseException):
        from core.ingestion.unreachable import unreachable_kind
        return unreachable_kind(error)
    from core.session_utils import MODEL_BLOCKED_CODES
    if error == "CREDENTIALS_EXPIRED":
        return "credentials"
    return next((kind for kind, code in MODEL_BLOCKED_CODES.items() if error and code == error), "")


def note(kind: str, now: Optional[float] = None) -> str:
    """A model call of a wake failed with *kind* (``kind_of``; ``""`` changes nothing)."""
    if kind:
        at = time.monotonic() if now is None else now
        if not _state["kind"]:
            back = _state["back_at"]
            wrong = back is not None and at - back < WRONG_WITHIN_S
            _state["ask_at"] = at + WRONG_WITHIN_S if wrong else 0.0
        _state.update(kind=kind, held=True)
        _since(kind)
    return kind


def ask_soon() -> None:
    """The person asked for a Bot to go on: the next tick asks the model whatever the pause."""
    _state["ask_at"] = 0.0


def hold() -> bool:
    """Whether a wake asked for now waits for the model (remembered, so ``came_back``
    tells when it can go on)."""
    kind = blocked()
    if kind:
        _state["held"] = True
        _since(kind)
    return bool(kind)


async def came_back(now: Optional[float] = None) -> bool:
    """Whether the model answers again since a wake was held (once; module docstring).
    *now*: the monotonic time, the gate's own clock (an event loop's may differ from it)."""
    from core import executors
    at = time.monotonic() if now is None else now
    if _sign_in_lost():
        _state.update(ask_at=0.0, back_at=None)     # its end is known without a pause
        return False
    if _state["kind"]:
        if at < _state["ask_at"]:
            return False
        _state["ask_at"] = at + PROBE_EVERY_S
        from core.model_wait import probe_model
        kind = await executors.run_in("model_probe", probe_model)
        if kind:
            _state["kind"] = kind
            return False
        _state["back_at"] = at
    held = bool(_state["held"])
    _state.update(kind="", since="", held=False)
    if held:
        logger.info("bots: the model answers again; every Bot is checked now")
    return held
