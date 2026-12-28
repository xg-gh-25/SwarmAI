"""placement_count — how long each chat of this machine has executed here.

Execution is the time of a chat's shell commands and of its sub-agents, the ones that only read
included. A command is judged by the seconds it took, never by its name or language, so short ones
add up; the CLI's ``duration_ms`` leaves out approval prompts and hooks. Not counted: a command
that conducts work elsewhere (``_conducts``: the Swarm Out, ship and session-worktree CLIs), a
sub-agent's own commands (its whole time counts), and the time a sub-agent itself waited for the
person's approval. Parallel work adds up, as runs on Hives do.

A line that has a command run on a Hive (``swarm_out exec``) never counts, whatever else is on it,
and a sub-agent's time is without such lines of its own: that time is the Hive's
(core/placement_measure), and only the whole line's is known here.

Whose: a session the person's Hives may be named in (``AUDIENCE_KEY``, set by the router for each
send: core/session_router ``_placement_audience``), so never another person's channel session, a
worker or a session nobody watches.

Two uses, from the same seconds:

- **the session's count** (``of``), in its hook context: seconds since it last sent work out, by
  what ran. It goes on across turns and begins again at each dispatch, and only there: a stay does
  not stop it. It is kept in memory: a daemon restart begins it again.
- **the record** (core/placement_record ``executed``): the seconds of all chats together, a row
  each time ``ROW_S`` of them have come together, so a restart loses less than that. None for a
  person without a Hive.

Memory only on the event loop; the row is written on a pool thread. Known gaps: a command moved to
the background counts until it was moved; one that ran while the machine slept counts at most the
awake time of its turn; what a sub-agent's own sub-agent ran on a Hive counts here too; a
sub-agent whose command on a Hive went on while the machine slept counts too little.

Public: ``AUDIENCE_KEY``, ``Count``, ``of``, ``call_ended``, ``agent_named``, ``agent_changed``, ``stayed``,
``record``.
"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from core import placement_record, placement_state
from core.awake_clock import awake_time

logger = logging.getLogger(__name__)

#: hook context key: whether the send that runs now may be told the person's Hives (bool)
AUDIENCE_KEY = "_placement_audience"
_COUNT = "_placement_count"
_AGENTS = "_placement_agents"       # background sub-agents running: tool use id -> awake clock at launch
_ON_HIVES = "_placement_on_hives"   # sub-agents running: agent id -> seconds of its lines with a command on a Hive
_NAMED = "_placement_agent_ids"     # Agent calls running: tool use id -> the sub-agent's id
#: seconds that make one row of the record
ROW_S = 60
#: the most characters of a command shown for it
_LABEL_MAX = 60
_SHELLS = frozenset({"Bash", "PowerShell"})
_CONDUCTING = frozenset({"scripts.swarm_out", "scripts.session_worktree"})
#: what a line has around its work, and waiting: never what the line is for
_GLUE = frozenset({"cd", "export", "set", "for", "while", "until", "if", "do", "done", "then", "else", "fi", "echo",
                   "printf", "sleep", "wait", "test", "[", "true", ":"})
_WAITS = frozenset({"sleep", "wait"})
#: the bookkeeping that stands beside a conducting command or a wait; on any other line it counts as
#: what the line does
_BESIDE = frozenset({"git", "cat", "ls", "head", "tail", "grep", "rg", "sed", "awk", "jq", "wc", "sort", "cut", "tr",
                     "mkdir", "rm", "cp", "mv", "pwd", "date", "diff"})
_SEPARATOR = re.compile(r"&&|\|\||;|\n")
#: the ``swarm_out exec`` options that wait for no command
_NO_WAIT = frozenset({"--stop", "--help", "-h"})

_unwritten = 0.0


@dataclass
class Count:
    """What one session executed since it last sent work out (``sent_at``, None: it never did)."""
    sent_at: Optional[float]
    #: ``seconds`` at which the session is to be reminded next; None: not set yet (core/placement_nudge)
    due: Optional[float] = None
    seconds: float = 0.0
    by: dict[str, float] = field(default_factory=dict)
    #: ``seconds`` when it last recorded why work stays
    stayed: Optional[float] = None

    def longest(self, n: int = 2) -> list[tuple[str, float]]:
        return sorted(self.by.items(), key=lambda kv: -kv[1])[:n]


def of(ctx: dict) -> Count:
    """The session's count, begun again when it sent work out since the last look."""
    from core import swarm_out_dispatch_index
    sent = swarm_out_dispatch_index.last_sent(ctx.get("sdk_session_id"))
    got = ctx.get(_COUNT)
    if got is None or got.sent_at != sent:
        got = ctx[_COUNT] = Count(sent)
    return got


def _conducts(words: list[str]) -> bool:
    from core.command_wrappers import _BACKEND_REFS, _python_module
    from utils.backend_bin import is_backend_program
    if words[1:2] == ["ship"] and (words[0] in _BACKEND_REFS or is_backend_program(words[0])):
        return True
    module = _python_module(words)
    return module is not None and module[0] in _CONDUCTING


def _parts(command: str) -> list[list[list[str]]]:
    """The commands of each part of a line, a pipe being one part."""
    from core.command_wrappers import MAX_LINE_CHARS, commands_in
    from core.rerun_nudge import _HEREDOC, _split_unquoted
    text = _HEREDOC.sub(lambda m: m.group(2), command)[:MAX_LINE_CHARS]     # a heredoc's body is data
    text = text.replace("\\\n", " ")                    # a line continued on the next
    return [commands_in(part) for part in _split_unquoted(text, _SEPARATOR)]


def _runs_on_hive(command: str) -> bool:
    """Whether the line has a ``swarm_out exec`` that waits for its command."""
    from core.command_wrappers import _python_module
    if "scripts.swarm_out" not in command:
        return False
    for words in _parts(command):
        for w in words:
            module = _python_module(w)
            if module is None or module[0] != "scripts.swarm_out" or w[module[1]:module[1] + 1] != ["exec"]:
                continue
            own = w[module[1] + 1:]
            if not _NO_WAIT.intersection(own[:own.index("--")] if "--" in own else own):
                return True
    return False


def _shell_label(command: str) -> Optional[str]:
    """The first words of the command a line is for, or None when it executes nothing: it only
    waits or conducts, with nothing beside that but bookkeeping (``_BESIDE``). Each part of the
    line is judged by the command at the head of its pipe, so what reads a conducting
    command's output is no work of its own. Tests on the same line as a landing are, and then the
    whole line counts, since only its whole time is known."""
    parts = _parts(command)
    heads = [head for words in parts if (head := next((w for w in words if w[0] not in _GLUE), None))]
    work = [h for h in heads if not _conducts(h)]
    if len(work) < len(heads) or any(w[0] in _WAITS for words in parts for w in words):
        work = [h for h in work if h[0] not in _BESIDE]
    if not work:
        return None
    words = work[0]
    label = words[0][:_LABEL_MAX]
    for word in words[1:]:
        if len(label) + 1 + len(word) > _LABEL_MAX:
            break
        label += " " + word
    return " ".join(label.split())


def _agent_label(description: Any) -> str:
    return " ".join(["sub-agent", *str(description or "").split()])[:_LABEL_MAX]


def call_ended(ctx: dict, call: dict) -> None:
    """A tool call of the session ended (PostToolUse or PostToolUseFailure input): count it."""
    tool, took = call.get("tool_name"), call.get("duration_ms")
    named = ctx.get(_NAMED, {}).pop(call.get("tool_use_id"), None)
    if not isinstance(took, (int, float)) or took <= 0:
        return
    seconds = took / 1000
    said, agent = call.get("tool_input") or {}, call.get("agent_id")
    on_hive = tool in _SHELLS and _runs_on_hive(str(said.get("command") or ""))
    if agent and on_hive:
        waits = ctx.setdefault(_ON_HIVES, {})   # whole: it may have begun turns ago
        waits[agent] = waits.get(agent, 0.0) + seconds
    if agent or on_hive:
        return
    if tool in _SHELLS:
        label = _shell_label(str(said.get("command") or ""))
    elif tool in ("Agent", "Task"):
        label = _agent_label(said.get("description"))
    else:
        return
    if label is None:
        return
    began = ctx.get("_turn_started_at")
    if isinstance(began, (int, float)):     # the machine's sleep is not work
        seconds = min(seconds, max(0.0, awake_time() - began))
    if tool not in _SHELLS:
        answer = call.get("tool_response")
        # one that failed has no answer
        seconds -= _waited(ctx, (answer.get("agentId") if isinstance(answer, dict) else None) or named, seconds)
    _add(ctx, seconds, label)


def agent_named(ctx: Any, tool_use_id: Optional[str], agent_id: Optional[str]) -> None:
    """The sub-agent an Agent call of the session started has the id *agent_id* in its own calls."""
    if isinstance(ctx, dict) and tool_use_id and agent_id:
        ctx.setdefault(_NAMED, {})[tool_use_id] = agent_id


def agent_changed(ctx: Any, entry: dict, agent_id: Optional[str] = None) -> None:
    """A background sub-agent of the session was launched or ended (core/background_agents
    ``on_change``); *agent_id*: its id in its own tool calls. Never raises."""
    try:
        if not isinstance(ctx, dict):
            return
        running = ctx.setdefault(_AGENTS, {})
        key = entry.get("toolUseId")
        if entry.get("status") == "running":
            running.setdefault(key, awake_time())
            return
        began = running.pop(key, None)
        seconds = (entry.get("durationMs") or 0) / 1000
        if began is not None:
            seconds = min(seconds, max(0.0, awake_time() - began))
        _add(ctx, seconds - _waited(ctx, agent_id, seconds), _agent_label(entry.get("description")))
    except Exception:  # noqa: BLE001 — a count, never the stream's problem
        logger.debug("placement_count: sub-agent not counted", exc_info=True)


def _waited(ctx: dict, agent_id: Optional[str], seconds: float) -> float:
    """How much of the last *seconds* that sub-agent waited for the person's approval or for a
    command on a Hive."""
    from core.permission_manager import permission_manager
    now = time.time()
    return (permission_manager.waited(ctx.get("sdk_session_id") or "", agent_id, now - seconds, now)
            + ctx.get(_ON_HIVES, {}).pop(agent_id, 0.0))


def _add(ctx: dict, seconds: float, label: str) -> None:
    if ctx.get(AUDIENCE_KEY) is not True or seconds <= 0:
        return
    _keep(seconds)
    count = of(ctx)
    if count.sent_at is not None:       # what ran before the dispatch is not since it
        seconds = min(seconds, max(0.0, time.time() - count.sent_at))
    count.seconds += seconds
    count.by[label] = count.by.get(label, 0.0) + seconds


def stayed(ctx: dict) -> None:
    """The session recorded why work stays here: what comes after is counted beside the whole."""
    count = of(ctx)
    count.stayed = count.seconds


def _keep(seconds: float) -> None:
    """Add to the record, a row when enough has come together."""
    global _unwritten
    facts = placement_state.current()
    if facts is not None and not facts.has_hive:
        _unwritten = 0.0
        return
    _unwritten += seconds
    if facts is None or _unwritten < ROW_S:
        return
    whole, _unwritten = round(_unwritten), 0.0
    record("executed", None, None, seconds=whole)


def record(event: str, session: Any, turn: Optional[str], **fields: Any) -> None:
    """Write a row of the record on a pool thread, stamped now. Never waits, never raises: a row
    that cannot be written is logged."""
    at = placement_record.stamp()

    def write() -> None:
        try:
            placement_record.append(event, session, turn, at, **fields)
        except Exception:  # noqa: BLE001 — a record, never the turn's problem
            logger.warning("placement: %s not recorded", event, exc_info=True)
    try:
        from core import executors
        executors.get_pool("io").submit(write)
    except RuntimeError:        # shutting down
        logger.debug("placement: %s not recorded", event, exc_info=True)
