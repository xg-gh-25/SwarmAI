"""bot_change_gate — PreToolUse (Bash): the person's approval card for a Bot setting change.

``"$SWARM_BACKEND_BIN" bots change ...`` names an exact change of a Brain's visibility to
Bots, a Bot's policy or the crux review source's ``own_changes`` (``core.bots.chat_change``).
The command writes nothing; the daemon applies it only with an approval this gate
recorded. This gate:

- recognises the command only as ONE simple command whose program is the backend binary
  (its ``$SWARM_BACKEND_BIN`` reference, or a path to the same file; a program elsewhere
  that only has the backend's file name is denied, never asked), with no shell
  metacharacter, ``$`` or backslash in its arguments, so the words this gate reads are the
  words the command runs with. A composed command that runs ``bots change`` is denied
  with the shape to use. A form it does not see (inside ``bash -c``, behind a wrapper)
  gets no card and so no approval: the daemon refuses it;
- denies at once, with no prompt, in a session nobody watches: a Hive run, a dispatched
  task (a Project Agent pin), an unattended session (a Bot's, an automatic Needs You run),
  a session whose human approval is off, and a channel session or one with no desktop
  unit (nobody can click a card there);
- builds the change from the settings as they are now and shows ``chat_change.card_text``
  (every change, before → after, one line each) on the permission prompt dangerous and
  off-machine actions use (``permission_mgr.request_decision``). Never a session approval:
  each command is asked;
- records the approval (``chat_change.record_approval``) only when the decision is
  ``approve`` AND its ``decided_by`` is ``person``. The Host's answer on a Hive is no
  approval of a Bot change, and an answer with no decider is a denial;
- writes one gate_decisions.jsonl row per decision (``source``: ``person``, ``timeout``,
  ``no_decider``, ``host``, ``unwatched``, ``dispatched_task``, ``approval_disabled`` or
  ``gate``), with the change's sha.

Its own errors fail open (the chain skips a hook that raises): the command then runs with
no approval and the daemon refuses it, so a broken gate never applies a change.

Public: ``create_bot_change_gate``, ``command_argv``, ``Composed``.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shlex
from datetime import datetime
from typing import Any, Optional
from uuid import uuid4

logger = logging.getLogger(__name__)

GATE = "bot_change_gate"
_MENTION = re.compile(r"\bbots\s+change\b")
_SHAPE = ("run it as one command on its own, with literal values: \"$SWARM_BACKEND_BIN\" bots "
          "change [<bot-id>] --brain <brain>=internal-ok ... (no pipe, chain, redirect, "
          "variable or substitution), so the approval card shows exactly what runs")


class Composed(ValueError):
    """The command runs ``bots change`` but is more than one simple command."""


def _is_backend(word: str) -> bool:
    """*word* runs THE backend binary: its ``$SWARM_BACKEND_BIN`` reference, the path that
    variable holds, or a path to the same file as this daemon's binary. A program elsewhere
    that only carries the backend's file name is not it."""
    from core.unattended_gate import _ENV_REFS, _program_ok
    if word in _ENV_REFS or _program_ok(word):
        return True
    from utils.backend_bin import backend_bin
    try:
        return os.path.samefile(word, backend_bin())
    except (OSError, ValueError):
        return False


def _looks_like_backend(word: str) -> bool:
    """What detection reads: the backend, or any program with its file name (which is then
    denied as a shape the gate cannot vouch for)."""
    from utils.backend_bin import is_backend_program
    return _is_backend(word) or is_backend_program(word)


def _invocation(tokens: list[str]) -> Optional[list[str]]:
    if len(tokens) >= 3 and _is_backend(tokens[0]) and tokens[1] == "bots" and tokens[2] == "change":
        return list(tokens[3:])
    return None


def _runs_change(tokens: list[str]) -> bool:
    """The segment runs ``bots change`` of the backend, or of a program named like it,
    anywhere in it (behind a wrapper too)."""
    return any(_looks_like_backend(tokens[i]) and tokens[i + 1:i + 3] == ["bots", "change"]
               for i in range(len(tokens)))


def command_argv(command: Any) -> Optional[list[str]]:
    """The words after ``bots change`` when *command* is that one simple command; None
    when it does not run ``bots change``; raises Composed when it does, in a shape this
    gate cannot read whole."""
    if not isinstance(command, str) or not _MENTION.search(command):
        return None
    from core.shell_segments import split_segments
    segments = split_segments(command)
    if segments is None:
        raise Composed(command)
    if not any(_runs_change(seg) for seg in segments):
        # "bots change" in the words of another program (a grep, an echo): not a change
        return None
    from core.unattended_gate import _ENV_REFS, _SHELL_META, _expands_unquoted
    stripped = command.strip()
    head = ""
    for ref in sorted(_ENV_REFS, key=len, reverse=True):
        for quoted in (f'"{ref}"', ref):
            if stripped.startswith(quoted):
                head = quoted
                break
        if head:
            break
    rest = stripped[len(head):]
    if (len(segments) != 1 or any(ch in _SHELL_META for ch in stripped) or "$" in rest
            or "\\" in rest or _expands_unquoted(rest)):
        raise Composed(command)
    try:
        tokens = shlex.split(stripped)
    except ValueError:
        raise Composed(command) from None
    argv = _invocation(tokens)
    if argv is None:
        raise Composed(command)
    return argv


def _deny(reason: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def _log(input_data: Any, session_id: Any, decision: str, reason: str, *, source: str,
         decided_by: Optional[str], prompted: bool, sha: Optional[str] = None) -> None:
    from core import gate_decision_log
    gate_decision_log.mark_self_logged(input_data)
    data = dict(input_data) if isinstance(input_data, dict) else {}
    data.setdefault("session_id", session_id)
    gate_decision_log.record_decision_soon(GATE, decision, data, reason, {
        "rule": "bot_change", "match": f"change {sha[:12]}" if sha else "bots change",
        "source": source, "decided_by": decided_by, "prompted": prompted, "change_sha": sha})


async def _unwatched(session_context: dict, session_id: str, enable_human_approval: bool,
                     unattended: bool) -> Optional[tuple[str, str]]:
    """(source, why) when nobody in this session can click the card; None when the person can."""
    if os.environ.get("SWARMAI_MODE", "daemon") == "hive":
        return ("unwatched", "this session runs on a Hive, where nobody can approve a Bot change")
    from core.project_agent_session import current_pin
    if await current_pin(session_context):
        return ("dispatched_task", "this is a dispatched task, so nobody is asked")
    if unattended:
        return ("unwatched", "this session runs unattended, so nobody is asked")
    if not enable_human_approval:
        return ("approval_disabled", "human approval is off for this session")
    from core import session_registry
    router = session_registry.session_router
    unit = router.get_unit(session_id) if router is not None else None
    if unit is None or getattr(unit, "_has_channel_context", True):
        return ("unwatched", "this is not a desktop chat (a channel session cannot show the "
                             "approval card)")
    return None


def create_bot_change_gate(session_context: dict, session_key: str, permission_mgr: Any, *,
                           enable_human_approval: bool = True, unattended: bool = False):
    """The PreToolUse (Bash) hook of one session (module docstring)."""

    async def bot_change_gate(input_data: dict, tool_use_id: Any, context: Any) -> dict:
        if input_data.get("tool_name") != "Bash":
            return {}
        command = (input_data.get("tool_input") or {}).get("command") or ""
        try:
            argv = command_argv(command)
        except Composed:
            reason = f"Bot change not asked: {_SHAPE}."
            _log(input_data, session_key, "deny", reason, source="gate", decided_by="gate",
                 prompted=False)
            return _deny(reason)
        if argv is None:
            return {}
        session_id = str(session_context.get("sdk_session_id") or session_key)
        why = await _unwatched(session_context, session_id, enable_human_approval, unattended)
        if why is not None:
            source, words = why
            reason = (f"Bot change denied: {words}. A Bot setting change is applied only with "
                      "the person's approval in their desktop chat; say in your reply what should "
                      "change, and they change it there or on the Bots page.")
            _log(input_data, session_id, "deny", reason, source=source, decided_by="gate",
                 prompted=False)
            return _deny(reason)
        from config import get_swarmws
        from core import executors
        from core.bots import chat_change
        from pathlib import Path
        try:
            spec = chat_change.parse_args(argv)
            change = await executors.run_in("nav", chat_change.build_change,
                                            Path(get_swarmws()), spec)
        except chat_change.ChangeError as exc:
            reason = f"Bot change not asked: {exc}"
            _log(input_data, session_id, "deny", reason, source="gate", decided_by="gate",
                 prompted=False)
            return _deny(reason)
        sha = chat_change.change_sha(change)
        card = chat_change.card_text(change)
        request_id = f"perm_{uuid4().hex[:12]}"
        tool_input = input_data.get("tool_input", {})
        permission_mgr.store_pending_request({
            "id": request_id, "session_id": session_id, "tool_name": "Bash",
            "tool_input": json.dumps(tool_input), "tool_call_id": tool_use_id,
            "reason": card, "rule": "bot_change", "status": "pending",
            "created_at": datetime.now().isoformat(),
        })
        from core import approval_class as _ac
        logger.warning("[PERMISSION_REQUEST] Bot change %s (request_id: %s)", sha[:12], request_id)
        try:
            decision = await permission_mgr.request_decision(session_id, {
                "sessionId": session_id, "requestId": request_id, "toolUseId": tool_use_id,
                "toolName": "Bash", "toolInput": tool_input, "reason": card,
                "options": ["approve", "deny"], "approval_class": _ac.UNKNOWN,
            })
        finally:
            decided_by = permission_mgr.pop_decided_by(request_id)
            permission_mgr.remove_pending_request(request_id)
        source = {"person": "person", "host": "host"}.get(
            decided_by, "timeout" if decision == "timeout" else "no_decider")
        if decision == "approve" and decided_by != "person":
            # the Host on a Hive, or no record of who decided: never the person's approval
            logger.warning("[DENIED] Bot change %s approved by %r, not the person", sha[:12], decided_by)
            decision = "deny"
        if decision == "approve":
            chat_change.record_approval(session_id, spec, change, by="person")
            _log(input_data, session_id, "approve", card, source="person", decided_by="person",
                 prompted=True, sha=sha)
            return {"decision": "approve"}
        _log(input_data, session_id, "timeout" if decision == "timeout" else "deny", card,
             source=source, decided_by=decided_by, prompted=True, sha=sha)
        if decision == "timeout":
            return _deny("审批超时（Approval timed out after 4 hours）: the Bot change was not "
                         "applied. Ask the person again if it is still wanted.")
        return _deny("The person denied the Bot change; nothing was applied.")

    return bot_change_gate
