"""unattended — one SwarmAI session that nobody watches, run to its end.

Two callers start a session by themselves: ``core.attention_auto`` (a Needs You item
Swarm can carry out) and a Bot's research step (``core.bots.research``, design
docs/design/2026-11-27-bots.md §4 ③). Both go through ``run_unattended``, which starts
the session on the backend's own session router, reads its stream to the end and
returns the whole text with how it stopped. What each caller makes of the text (a
``RESULT:`` line, an ``ACTIONS`` block) is the caller's.

What a session may do is set here, from three arguments, and enforced by the CLI (in
``bypassPermissions`` only PreToolUse hooks and permission deny rules are enforced;
``can_use_tool`` never runs):

- ``tools=None``: the attention_auto session. Its agent config is marked
  ``unattended``: web, questions, file writes and sub-agents are denied
  (``unattended_gate.DENIED_TOOLS``) and Bash runs only the allowlist of
  ``core.unattended_gate``, bound to ``scope`` (the item's own job or CDF kind).
- ``tools=("Read", "Grep", "Glob")`` (any tuple): only these tools. Every other
  built-in is on the disallowed list, and a PreToolUse hook with no matcher
  (``create_tool_scope_gate``, registered by ``hook_builder`` for an agent config with
  ``unattended_tools``) denies every other tool, MCP included. Fails closed.
- ``read_scope``: the directories the file tools may reach. A path is resolved
  (symlinks followed) and must be inside the workspace, inside one of the roots and
  outside every credential path (``protected_paths.credential_paths``); a Glob or Grep
  with no path, or with a pattern that names a path of its own (absolute, ``~``,
  ``..``), is denied. The credential stores are also ``Read(...)`` deny rules in the
  session's CLI settings (``prompt_builder``), a second layer. Every read the gate lets
  through is recorded and returned (``UnattendedRun.reads``).
- ``sealed=True``: the session's context is only what the caller put in. Its prompt
  holds the product-owned context files only (``SEALED_EXCLUDE`` leaves out every
  user- or agent-owned one: USER, MEMORY, EVOLUTION, TOOLS, STEERING, TIMELINE), no
  session-context block (DailyActivity, north star, sibling digest), no per-message
  recall and no DDD block (``session_router``), and its transcript never reaches the
  session-end hooks (``lifecycle_manager.enqueue_hooks`` skips ``is_sealed`` ids, after a
  restart too: the mark is also a file, ``seal``), so nothing derived from it reaches
  DailyActivity or Cognitive Distillation.

Every unattended session gets no UI tool and no MCP, and a skill is never enabled.

It runs on the backend's main event loop, through ``session_registry.session_router``:
a process where that router was never initialized (the job scheduler, a script) is
refused with ``UnattendedRefused`` before anything starts.

A turn that asks a question or an approval nobody can give is stopped and reported as
``stopped="question"`` / ``"approval"``; an error event as ``stopped="error"`` with its
text. The caller's hang guard is its own (``asyncio.wait_for`` around this call).

However the run ends (a result, an error, a question, an approval, an exception, a
cancel, the caller's timeout), its session ends with it: nobody continues a one-shot
session, so its CLI process is closed before the call returns (``_close_session``; one
still starting when the run is cancelled is closed once it is up). The turn's stream is
read to its end, never left at ``result`` or ``error``: the turn moves its unit out of
STREAMING only after it has yielded that event, so a reader that leaves there keeps the
unit STREAMING, and its process alive, until the watchdog kills it.

Public: ``ReadScope``, ``UnattendedRun``, ``UnattendedRefused``, ``run_unattended``,
``unattended_config``, ``create_tool_scope_gate``, ``seal``, ``is_sealed``, ``is_sealed_strict``,
``SEALED_EXCLUDE``,
``READ_TOOLS``.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import secrets
from contextlib import aclosing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional
from uuid import uuid4

logger = logging.getLogger(__name__)

#: the tools a read-only unattended session (a Bot's research) is given
READ_TOOLS = ("Read", "Grep", "Glob")

#: the context files a sealed session never gets: every file the user or the agent owns
#: (SWARMAI.md § My 11 Context Files). The product-owned ones (SWARMAI, IDENTITY, SOUL,
#: SELF, AGENT) stay: they hold no personal fact.
SEALED_EXCLUDE = frozenset({"USER.md", "MEMORY.md", "EVOLUTION.md", "TOOLS.md",
                            "STEERING.md", "TIMELINE.md"})

#: built-ins a ``tools`` tuple leaves out unless it names them (the gate denies any
#: other tool too; this list keeps them out of the model's tool list as well)
_BUILTINS = ("Bash", "BashOutput", "KillShell", "KillBash", "Read", "Write", "Edit",
             "MultiEdit", "NotebookEdit", "Glob", "Grep", "WebFetch", "WebSearch",
             "AskUserQuestion", "Agent", "Task", "Skill", "SlashCommand", "TodoWrite",
             "ExitPlanMode", "EnterPlanMode", "ToolSearch", "Monitor")

#: the input key holding the path of each file tool the scope gate checks
_PATH_KEY = {"Read": "file_path", "Grep": "path", "Glob": "path"}


class UnattendedRefused(RuntimeError):
    """``run_unattended`` was called where no backend session router runs."""


@dataclass(frozen=True)
class ReadScope:
    """Where the file tools of a read-only session may read: inside ``workspace`` and
    inside one of ``roots`` (absolute directories)."""
    roots: tuple[str, ...]
    workspace: str

    def to_config(self) -> dict:
        return {"roots": list(self.roots), "workspace": self.workspace}

    @classmethod
    def from_config(cls, value: Any) -> Optional["ReadScope"]:
        if not isinstance(value, dict):
            return None
        roots = tuple(str(r) for r in value.get("roots") or () if r)
        return cls(roots=roots, workspace=str(value.get("workspace") or ""))


@dataclass
class UnattendedRun:
    """How a session ended. ``text``: every assistant text block, joined (the streamed
    deltas when no block came). ``stopped``: None when the turn ended on its own, else
    ``error`` / ``question`` / ``approval`` (``detail`` carries the error text, ``code``
    the error event's code)."""
    text: str = ""
    session_id: Optional[str] = None
    stopped: Optional[str] = None
    detail: str = ""
    code: str = ""
    reads: list[dict] = field(default_factory=list)


# Sessions whose context is sealed (lifecycle hooks skip them). Kept in memory and, since
# a session's rows outlive the process (the startup scan of sessions that missed their
# hooks, ``LifecycleManager._scan_unprocessed_sessions``, reaches them after a restart),
# as a marker file per session under the audit write gate's directory.
_SEALED: set[str] = set()
_SID_RE = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.:-]{0,159}")
#: a marker older than this is removed when a new one is written (the startup scan looks
#: back 24 hours for a session with no hook record, and a sealed one never gets a record:
#: ``LifecycleManager._owe_hooks`` leaves it out and its hooks never run)
SEAL_KEEP_S = 30 * 24 * 3600
# Reads each running scoped session's gate let through, by run token.
_READS: dict[str, list[dict]] = {}
# The closes under way (``_close_session``), kept referenced: one goes on to its end when
# the run that started it is cancelled again.
_CLOSING: "set[asyncio.Task]" = set()


def _sealed_dir() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / "state" / "pipeline_agent_audit" / "sealed_sessions"


def seal(session_id: str) -> None:
    """Mark *session_id* sealed, in memory and on disk. Blocking (one small write)."""
    import time
    _SEALED.add(session_id)
    if not _SID_RE.fullmatch(session_id or ""):
        logger.warning("unattended: session id %r not sealed on disk (unexpected shape)",
                       session_id)
        return
    folder = _sealed_dir()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / session_id).write_text("sealed\n", encoding="utf-8")
    cutoff = time.time() - SEAL_KEEP_S
    for old in folder.iterdir():
        try:
            if old.stat().st_mtime < cutoff:
                old.unlink()
        except OSError:
            continue


def is_sealed(session_id: Optional[str]) -> bool:
    """Whether *session_id* is a sealed unattended session (this process's, or one whose
    marker a process before it wrote). A marker that cannot be checked counts as sealed:
    the hooks are the side that must not run."""
    if not session_id:
        return False
    if session_id in _SEALED:
        return True
    if not _SID_RE.fullmatch(session_id):
        return False
    try:
        return (_sealed_dir() / session_id).exists()
    except OSError:
        return True


def is_sealed_strict(session_id: Optional[str]) -> bool:
    """Whether *session_id* is a sealed session, for a check that acts on it (the close
    judge's shell): its seal is in this process or its marker file is there. A marker that
    cannot be read is no seal here (``is_sealed`` counts it as one: the hooks are the side
    that must not run)."""
    if not session_id:
        return False
    if session_id in _SEALED:
        return True
    if not _SID_RE.fullmatch(session_id):
        return False
    try:
        return (_sealed_dir() / session_id).is_file()
    except (OSError, ValueError):
        return False


def unattended_config(base: dict, *, scope: Optional[dict] = None,
                      tools: Optional[tuple[str, ...]] = None,
                      read_scope: Optional[ReadScope] = None,
                      sealed: bool = False, run_token: str = "") -> dict:
    """The agent config *base*, scoped for a session nobody watches (see the module
    docstring for what each argument does)."""
    from core.unattended_gate import DENIED_TOOLS
    cfg = dict(base)
    cfg["unattended"] = True
    cfg["unattended_scope"] = dict(scope or {})
    cfg["enable_web_tools"] = False
    denied = [*cfg.get("extra_disallowed_tools", ()), *DENIED_TOOLS]
    if tools is not None:
        allowed = tuple(tools)
        denied += [t for t in _BUILTINS if t not in allowed]
        cfg["unattended_tools"] = list(allowed)
    if read_scope is not None:
        cfg["unattended_read_scope"] = read_scope.to_config()
    if sealed:
        cfg["sealed_context"] = True
    if run_token:
        cfg["unattended_run_token"] = run_token
    cfg["extra_disallowed_tools"] = list(dict.fromkeys(denied))
    return cfg


# ── the tool-scope gate ──────────────────────────────────────────────────────

def _inside(path: str, root: str) -> bool:
    root = root.rstrip(os.sep) or os.sep
    if root == os.sep:
        return path.startswith(os.sep)
    return path == root or path.startswith(root + os.sep)


def _credential_paths() -> list[str]:
    from core.protected_paths import credential_paths
    return [os.path.realpath(p) for p in credential_paths()]


def resolve_read(tool: str, tool_input: dict, scope: ReadScope,
                 credentials: Optional[list[str]] = None) -> tuple[Optional[str], str]:
    """(why it may not read, or None; the resolved path it reads). Pure apart from
    resolving symlinks. A relative path is taken from the workspace, never from the
    process's own directory."""
    key = _PATH_KEY.get(tool)
    if key is None:
        return f"{tool} is not available in this session.", ""
    for extra in ("pattern", "glob") if tool in ("Glob", "Grep") else ():
        if tool == "Grep" and extra == "pattern":
            continue  # Grep's pattern is a regex over contents, not a path
        pat = str(tool_input.get(extra) or "")
        if pat.startswith(("/", "~")) or ".." in pat:
            return "A pattern may not name a path of its own; give the path instead.", ""
    raw = str(tool_input.get(key) or "")
    roots = [os.path.realpath(r) for r in scope.roots if r]
    where = "Only these folders can be read: " + ", ".join(roots or ["(none)"])
    if not raw or raw.startswith("~"):
        return where, ""
    workspace = os.path.realpath(scope.workspace) if scope.workspace else ""
    if not workspace:
        return where, ""
    real = os.path.realpath(raw if os.path.isabs(raw) else os.path.join(workspace, raw))
    if not _inside(real, workspace) or not any(_inside(real, r) for r in roots):
        return where, real
    creds = _credential_paths() if credentials is None else credentials
    if any(_inside(real, c) for c in creds):
        return "Credential files cannot be read in this session.", real
    return None, real


def create_tool_scope_gate(tools: list[str], read_scope: Optional[ReadScope],
                           run_token: str = ""):
    """PreToolUse (no matcher: every tool) for a session limited to *tools*, its file
    tools to *read_scope*. Records each read it lets through under *run_token*. Fails
    closed: it is registered only for unattended sessions, so nobody is blocked by it."""
    allowed = frozenset(tools)

    def _deny(reason: str) -> dict:
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                       "permissionDecision": "deny",
                                       "permissionDecisionReason": reason}}

    async def tool_scope_gate(input_data: Any, _tool_use_id: Any, _context: Any) -> dict:
        try:
            tool = str((input_data or {}).get("tool_name") or "")
            tool_input = dict((input_data or {}).get("tool_input") or {})
            if tool not in allowed:
                return _deny(f"{tool or 'This tool'} is not available in this session; "
                             f"only {', '.join(sorted(allowed))}.")
            if read_scope is not None and tool in _PATH_KEY:
                why, real = resolve_read(tool, tool_input, read_scope)
                if why:
                    return _deny(why)
                if run_token in _READS:
                    _READS[run_token].append({"tool": tool, "path": real})
            return {}
        except Exception:  # noqa: BLE001 — fail closed: the deny is the safe side
            logger.warning("tool_scope_gate: the check failed; the call is denied",
                           exc_info=True)
            return _deny("Not available in this session.")

    return tool_scope_gate


# ── the run ──────────────────────────────────────────────────────────────────

async def run_unattended(message: str, *, preamble: str,
                         tools: Optional[tuple[str, ...]] = None,
                         read_scope: Optional[ReadScope] = None,
                         scope: Optional[dict] = None, sealed: bool = False,
                         on_session: Optional[Callable[[Optional[str]], None]] = None,
                         agent_id: str = "default", title: str = "") -> UnattendedRun:
    """Run one unattended session on *preamble* + *message* to its end (module
    docstring). *title*: what History calls it (what it is about; the preamble is the
    same for every one). Raises ``UnattendedRefused`` outside the backend process, and
    ``LookupError`` when the agent's config cannot be loaded."""
    from core import session_registry
    from core.agent_defaults import build_agent_config

    router = session_registry.session_router
    if router is None:
        raise UnattendedRefused("an unattended session runs only in the backend process, "
                                "on its session router")
    base = await build_agent_config(agent_id)
    if not base:
        raise LookupError(f"the {agent_id} agent could not be loaded")
    token = secrets.token_hex(8) if read_scope is not None else ""
    if token:
        _READS[token] = []
    config = unattended_config(base, scope=scope, tools=tools, read_scope=read_scope,
                               sealed=sealed, run_token=token)
    config["session_title"] = " ".join(title.split())[:80]
    out = UnattendedRun()
    texts: list[str] = []
    deltas: list[str] = []
    # named here, not read off an event: the session can be closed whatever was seen
    session_id = str(uuid4())
    ended = False       # the turn said how it ended; what follows is its bookkeeping
    try:
        try:
            if sealed:
                from core import executors
                await executors.run_in("io", seal, session_id)
            async with aclosing(router.run_conversation(
                agent_id=agent_id, user_message=preamble + message, agent_config=config,
                enable_skills=False, enable_mcp=False, input_origin="system",
                session_id=session_id,
            )) as conversation:
                async for event in conversation:
                    if out.session_id is None and event.get("sessionId"):
                        out.session_id = session_id     # the router took it
                        if on_session is not None:
                            on_session(session_id)
                    if ended:
                        continue
                    kind = event.get("type")
                    if kind == "assistant":
                        for block in event.get("content") or []:
                            if isinstance(block, dict) and block.get("type") == "text":
                                texts.append(str(block.get("text") or ""))
                    elif kind == "text_delta":
                        deltas.append(str(event.get("text") or ""))
                    elif kind == "error":
                        ended = True
                        out.stopped = "error"
                        out.code = str(event.get("code") or "")
                        out.detail = " ".join(
                            str(event.get("error") or "unknown error").split())[:200]
                    elif kind == "ask_user_question":
                        ended = True
                        out.stopped = "question"
                    elif kind == "cmd_permission_request":
                        ended = True
                        out.stopped = "approval"
                    elif kind == "result":
                        ended = True
        except Exception:  # noqa: BLE001 — raised again unless the run's outcome is known
            if not ended:
                raise
            logger.warning("unattended: session %s failed after its turn ended", session_id,
                           exc_info=True)
    finally:
        try:
            closing = asyncio.create_task(
                _close_session(router, session_id, _open_turn(router, session_id)),
                name=f"unattended-close-{session_id[:8]}")
            _CLOSING.add(closing)
            closing.add_done_callback(_CLOSING.discard)
            await asyncio.shield(closing)
        finally:
            if token:
                out.reads = _READS.pop(token, [])
    out.text = "\n".join(texts) if texts else "".join(deltas)
    return out


def _open_turn(router: Any, session_id: str) -> Optional[int]:
    """The run's own turn when it is still open (the unit's send generation), else None.
    Asked the moment the run's stream is over, before anything is awaited: no other turn
    can have started by then, and none can start while this one is open."""
    from core.session_unit import SessionState
    unit = router.get_unit(session_id)
    if unit is None or unit.state not in (SessionState.STREAMING, SessionState.WAITING_INPUT):
        return None
    return unit._send_generation


async def _close_session(router: Any, session_id: str, open_turn: Optional[int]) -> None:
    """End the session of a run that is over, however it ended. Never raises.

    The run's turn is stopped when it is still open (``_open_turn``), then the CLI process
    is closed. ``release_session`` leaves a unit that streams alone, so a turn the person
    started on the session after the run's own is not ended with it."""
    force = False
    if open_turn is not None:
        try:
            await router.interrupt_session(session_id)
        except Exception:  # noqa: BLE001 — the release below ends the turn instead
            force = _open_turn(router, session_id) == open_turn
            logger.warning("unattended: could not stop session %s", session_id, exc_info=True)
    try:
        await router.release_session(session_id, force=force)
    except Exception:  # noqa: BLE001 — the run's outcome stands
        logger.error("unattended: could not close session %s", session_id, exc_info=True)


def scope_gate_for(agent_config: dict):
    """The tool-scope gate an agent config asks for (``hook_builder``), or None."""
    tools = agent_config.get("unattended_tools")
    if not agent_config.get("unattended") or tools is None:
        return None
    return create_tool_scope_gate(list(tools),
                                  ReadScope.from_config(agent_config.get("unattended_read_scope")),
                                  str(agent_config.get("unattended_run_token") or ""))


def workspace_root() -> Path:
    from config import get_swarmws
    return Path(get_swarmws())
