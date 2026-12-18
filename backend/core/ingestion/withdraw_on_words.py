"""Withdraw a written entry on the person's own words of this turn (the
``scripts.knowledge_withdraw`` command).

A withdrawal is the person's decision (``governed_edit.withdraw`` refuses status
``withdrawn`` for any actor but ``user``). The person makes it on the Brain page, in the
Flow view, or by saying in the desktop chat which entry to take out; then the agent runs
this command with the person's words as ``said``. The words are checked by
``core.person_words`` (shared with the Bot goal, imported, not copied): one whole sentence, or
several in a row, of the person's latest message of this session, read hash-checked from
``session_inputs``, long enough once normalized (``person_words.long_enough``). Only what they
typed counts: a fenced block or a ``>`` quote in the message (a pasted log, mail or page)
is left out, as no one asks for a withdrawal inside one. A channel turn, a turn the
person did not open, an earlier message, a part of a sentence or words they did not say
are refused and nothing changes.

The withdrawal is recorded as the person's (actor ``user``: every reader that counts a
person's withdrawal keeps counting it) with ``carried_by: agent`` and the words
(``said``) in its write-journal record, and the words as its reason (``redactions``); the
original goes to the vault as for any withdrawal, so it can be read back and restored.
Each completed withdrawal also appends one JSON line to
``<app data>/state/pipeline_agent_audit/knowledge_withdrawals.jsonl``, in the directory
the audit write gate protects from the agent's writes.

What this guards against is the agent's mistake: withdrawing an entry on its own
initiative (a correction of its own mistakes, say). The words prove the person asked for
a withdrawal in this turn; which entry they mean is the agent's reading of them (no model
call checks it, and no word list: the person writes in any language). So it does not stop
an agent misled by injected text from quoting an unrelated sentence the person typed; that
residual is bounded by what the withdrawal leaves behind: it is recorded as carried out
by the agent, with the words, on the Brain page and in the audit file, and the original
stays in the vault to be put back. Like every check made in the agent's own process, it
is no defence against an agent built to get around it (a command that hides its session
is not seen by the run owner gate, S6-3).

Public: ``WithdrawError``, ``AUDIT_FILE``, ``audit_file()``, ``resolve_at(ref)``,
``typed_text(text)``, ``withdraw_on_words(said, session_id, anchor=None, at=None)``.
"""
from __future__ import annotations

import datetime
import json
import logging
import re
import sqlite3
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

AUDIT_FILE = "knowledge_withdrawals.jsonl"
#: the longest quote: a withdrawal's reason is 1-500 printable characters
MAX_SAID_CHARS = 500


# what the person pasted rather than typed: a fenced block (to its closing fence, or the
# end of the message) and a ``>`` quote line
_FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})[^\n]*(?:\n.*?^[ \t]*\1[ \t]*$|.*\Z)", re.M | re.S)
_QUOTE_LINE = re.compile(r"^[ \t]*>[^\n]*$", re.M)


class WithdrawError(ValueError):
    """Why the entry was not withdrawn (the command prints it)."""


def audit_file() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / "state" / "pipeline_agent_audit" / AUDIT_FILE


def resolve_at(ref: str) -> str:
    """The anchor of the unit that holds line N of ``<path>:<N>`` (what ``cognition find``
    prints; the path absolute or relative to the workspace). Raises WithdrawError."""
    from config import get_swarmws
    from .materializer import is_governed
    from .units import parse_units
    path_text, sep, line_text = (ref or "").strip().rpartition(":")
    if not sep or not path_text or not line_text.isdigit() or int(line_text) < 1:
        raise WithdrawError("--at needs <path>:<line>, as cognition find prints it")
    line = int(line_text)
    workspace = Path(get_swarmws()).resolve(strict=False)
    target = Path(path_text)
    target = (target if target.is_absolute() else workspace / target).resolve(strict=False)
    if not target.is_relative_to(workspace) or not target.is_file() or not is_governed(target):
        raise WithdrawError(f"{path_text} is not a written knowledge file of this workspace")
    try:
        data = target.read_bytes()
        units = parse_units(target, root=workspace)
    except (OSError, UnicodeError, ValueError) as exc:
        raise WithdrawError(f"{path_text} cannot be read: {exc}") from None
    for unit in units:
        first = data[:unit.byte_start].count(b"\n") + 1
        last = first + data[unit.byte_start:unit.byte_end].rstrip(b"\n").count(b"\n")
        if first <= line <= last:
            return unit.anchor
    raise WithdrawError(f"no entry of {path_text} holds line {line}")


def typed_text(text: str) -> str:
    """*text* without its fenced blocks and ``>`` quote lines (each leaves a line break, so
    the sentences around it stay apart)."""
    return _QUOTE_LINE.sub("\n", _FENCE.sub("\n", text))


def _check_words(said: str, session_id: str) -> tuple[str, str]:
    """(event id, normalized key) when *said* is whole sentences of the person's latest
    message of this session. Raises WithdrawError."""
    from core import person_words as words
    if not words.long_enough(said):
        raise WithdrawError(f"--said needs at least {words.MIN_CHARS} characters of the person's "
                            f"words ({words.MIN_CHARS // 2} Chinese, Japanese or Korean ones)")
    if len(said) > MAX_SAID_CHARS:
        raise WithdrawError(f"--said is at most {MAX_SAID_CHARS} characters: quote the sentence that "
                            "asks for the withdrawal")
    try:
        event, text = words.persons_words(session_id)
    except words.RuleError as exc:
        raise WithdrawError(str(exc)) from None
    if not words.whole_sentences(said, typed_text(text)):
        raise WithdrawError("these words are not a whole sentence of the person's message of this "
                            "turn; copy the sentence in which they ask for the withdrawal exactly")
    return event, words.quote_key(said)


def _audit(row: dict[str, Any]) -> bool:
    try:
        path = audit_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return True
    except OSError:
        logger.warning("withdraw_on_words: audit line not written", exc_info=True)
        return False


def withdraw_on_words(said: str, session_id: str, *, anchor: Optional[str] = None,
                      at: Optional[str] = None) -> dict[str, Any]:
    """Withdraw the entry *anchor* (or the one holding ``<path>:<line>`` *at*) when *said*
    is the person's words of this turn (module docstring). ``{"withdrawn": anchor,
    "revision", "said", "audit"}``. Raises WithdrawError with the reason; then nothing
    is written."""
    from .api import StaleRevision
    from .governed_edit import withdraw
    said = (said or "").strip()
    if bool(anchor) == bool(at):
        raise WithdrawError("give the entry as --anchor or as --at <path>:<line>, one of them")
    event, key = _check_words(said, session_id)
    target = anchor.strip() if anchor else resolve_at(at or "")
    reason = " ".join(said.split())            # a quote of several lines: the reason is one line
    for attempt in (1, 2):
        try:
            revision = withdraw(target, reason, actor="user", status="withdrawn",
                                carried_by="agent", said=said)
            break
        except StaleRevision:
            # CDF wrote the file between the read and the write: one fresh attempt on the
            # file as it is now, as the Brain page's route does
            if attempt == 2:
                raise WithdrawError("the file is changing; try again in a moment") from None
        except (ValueError, PermissionError, OSError, RuntimeError, sqlite3.Error) as exc:
            # RuntimeError: the journal plan did not complete; sqlite3.Error: the CDF store
            # is busy or unreadable. Either way the command answers, it never crashes
            raise WithdrawError(f"this entry cannot be withdrawn: {exc}") from None
    audited = _audit({"key": key, "event": event, "anchor": target, "said": said,
                      "revision": revision, "session": session_id,
                      "at": datetime.datetime.now(datetime.timezone.utc).isoformat()})
    return {"withdrawn": target, "revision": revision, "said": said, "audit": audited}
