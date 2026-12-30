"""open_commands — the calls of one chat that can write files, and when each one ran.

A file a program wrote names no chat (core/workspace_surface_watcher). What tells whose it is
is the folder the chat's own command works in, and that the file changed while that command
ran. So this keeps each Bash call (its command), each file tool's call (the path it writes) and
each call of a tool that may write we know not what (an MCP tool), from its first frame to
``KEEP_S`` after its end: the watcher reports a file only once its debounce is over, and
later still when it is busy with an earlier batch. What is judged then is kept
(surface_injection), so no call has to be remembered longer.

One per chat (``SessionUnit.open_commands``): it outlives the CLI process, so what a chat wrote
just before a Stop or a crash is still known to be its own. Fed by the one reader of the
process's stream (core/cli_stream_reader), so a sub-agent's calls count too, in a turn or
between turns. A call ends with its result; one left running in the background with its task;
what never reports back ends with the turn, with the agent that made it, or with the process.

The folder a Bash call starts in is the CLI's own word (``cwd`` of its PreToolUse hook,
``create_folder_note``): a ``cd`` of an earlier call holds for the next ones, so the command
alone does not tell it. Its hook may come before or after the call's frame.

Bookkeeping on the event loop, no I/O; what a command names is read off the loop, once per call
(core/surface_injection). Times are wall-clock (``time.time``): they are compared with files'.
At most ``MAX_CALLS`` calls are kept: past that the ended ones go, then the oldest.

Public: ``OpenCommands``, ``Call``, ``create_folder_note``, ``CONTEXT_KEY``.
"""
from __future__ import annotations

import logging
import time
from collections import OrderedDict
from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Any, Optional

logger = logging.getLogger(__name__)

KEEP_S = 60.0
#: a file's time comes from a coarser clock than ours
_TICK_S = 0.05
#: how late a frame may reach us: a call this near a change can have made it, no more
SLACK_S = 2.0
#: a call still open after this lost its end (a background command has no sign of life)
MAX_RUN_S = 24 * 3600.0
MAX_CALLS = 200
#: a command is read up to here (a longer one is a file's text in a heredoc)
MAX_COMMAND = 65536
#: tools that write no file (an Agent's own calls are kept one by one)
_NO_WRITERS = frozenset({
    "Read", "Grep", "Glob", "WebFetch", "WebSearch", "TodoWrite", "AskUserQuestion", "Agent", "Task",
    "ToolSearch", "BashOutput", "TaskOutput", "KillShell", "TaskStop", "ExitPlanMode", "EnterPlanMode",
})
_FILE_TOOLS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path", "NotebookEdit": "notebook_path"}


@dataclass
class Call:
    """One call: the ``command`` of a Bash, the ``path`` a file tool writes, or neither (a
    tool that may write anywhere)."""
    command: str = ""
    path: str = ""
    cwd: str = ""                    # the folder a Bash call starts in; "" when not known
    agent: Optional[str] = None      # the outermost Agent call it works under
    started_at: float = field(default_factory=lambda: time.time())
    ended_at: Optional[float] = None
    #: what the command names (surface_injection reads it once, off the loop)
    named: Optional[list[str]] = None
    only_reads: bool = False
    background: bool = False         # its work goes on after its result (``left_running``)

    def ran_at(self, when: float, slack: float = _TICK_S) -> bool:
        return self.started_at - slack <= when <= (self.ended_at or float("inf")) + slack

    @property
    def may_write_elsewhere(self) -> bool:
        """It can have written a file it does not name (``only_reads`` is read by then)."""
        return not self.path and not self.only_reads


class OpenCommands:
    def __init__(self) -> None:
        self._calls: "OrderedDict[str, Call]" = OrderedDict()
        self._cwds: "OrderedDict[str, str]" = OrderedDict()     # said before the call's frame came

    def started(self, call_id: str, tool: str, tool_input: Any, agent: Optional[str] = None) -> None:
        if tool in _NO_WRITERS or not isinstance(tool_input, dict):
            return
        call = Call(agent=agent)
        if tool == "Bash":
            call.command = str(tool_input.get("command") or "")[:MAX_COMMAND]
            call.cwd = self._cwds.pop(call_id, "")
        elif tool in _FILE_TOOLS:
            call.path = str(tool_input.get(_FILE_TOOLS[tool]) or tool_input.get("file_path") or "")
        self._calls[call_id] = call
        if len(self._calls) > MAX_CALLS:
            self.recent()
            over = len(self._calls) - MAX_CALLS
            ended_first = sorted(self._calls, key=lambda cid: self._calls[cid].ended_at is None)
            for cid in ended_first[:max(0, over)]:
                del self._calls[cid]

    def starts_in(self, call_id: str, cwd: str) -> None:
        """The Bash call *call_id* starts in the folder *cwd*."""
        if call_id in self._calls:
            self._calls[call_id].cwd = cwd
            return
        self._cwds[call_id] = cwd
        while len(self._cwds) > MAX_CALLS:
            self._cwds.popitem(last=False)

    def left_running(self, call_id: str) -> None:
        """The call's work goes on as a background task: its result came and the task runs.
        That a task started says nothing by itself: the CLI reports one for every command that
        takes a few seconds, and ends it before the result when the command ran in the
        foreground."""
        if call_id in self._calls:
            self._calls[call_id].ended_at = None
            self._calls[call_id].background = True

    def is_over(self, call_id: str) -> bool:
        return call_id in self._calls and self._calls[call_id].ended_at is not None

    def ended(self, call_id: str, background: Collection[str] = ()) -> None:
        """The call ended, and with an Agent's call what its sub-agent still had open, but for
        the *background* calls: a command it left running outlives it."""
        for cid, call in self._calls.items():
            if cid == call_id or (call.ended_at is None and call.agent == call_id and cid not in background):
                call.ended_at = time.time()

    def end_all(self, background: Collection[str] = ()) -> None:
        """What still runs is over, but for the *background* calls and their sub-agents'."""
        for cid, call in self._calls.items():
            if call.ended_at is None and cid not in background and call.agent not in background:
                call.ended_at = time.time()

    def recent(self) -> list[Call]:
        """The calls that run now or ended within ``KEEP_S``."""
        now = time.time()
        for cid, call in list(self._calls.items()):
            if now - (call.ended_at or call.started_at + MAX_RUN_S) > KEEP_S:
                del self._calls[cid]
        return list(self._calls.values())


#: where a session's hook context holds its OpenCommands (SessionUnit puts it there)
CONTEXT_KEY = "_open_commands"


def create_folder_note(session_context: dict[str, Any]) -> Any:
    """A PreToolUse hook for Bash that only notes the folder the call starts in. It decides
    nothing and never raises."""
    async def note(input_data: Any, tool_use_id: Optional[str], _context: Any) -> dict:
        try:
            commands = session_context.get(CONTEXT_KEY)
            cwd = input_data.get("cwd")
            if commands is not None and tool_use_id and isinstance(cwd, str) and cwd:
                commands.starts_in(tool_use_id, cwd)
        except Exception as exc:  # noqa: BLE001 — a display aid never stops a command
            logger.debug("the folder of a call was not noted: %s", exc)
        return {}
    return note
