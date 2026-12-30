"""Save a governed workspace file before a file tool overwrites it (PreToolUse).

A Write / Edit / MultiEdit / NotebookEdit whose target is an EXISTING regular file
under the workspace's ``Projects/``, ``Knowledge/{Library,Internal,Personal}/`` or ``.context/``
(``config.get_swarmws()``) has that file copied by ``core.preserve.preserve_file``
first; the call then goes ahead, and the agent is told the one-line restore command to
keep (it does not report each save in chat: an overwrite of a DDD or Library file is
everyday work, and ``py -m core.preserve list`` shows every saved copy when the person
asks). The target is the tool call's own ``file_path`` /
``notebook_path`` (relative ones against the call's ``cwd``; the real path, symlinks
resolved, counts too): nothing is inferred from text. A new file is not saved (there
is nothing to lose).

Never blocks: this path was never asked about, so a save that fails, passes a limit
or times out lets the write through as before, tells the agent "this one could not
be saved first", and writes a ``gate_decisions.jsonl`` row (``decision:
"unpreserved"``, ``source: "gate"``).

A file ``governance_file_gate`` decides on (``core.context_staging.protected_target``:
the context files read into every prompt) is left to it: that write is staged for the
person, never applied, so nothing here touches it.

Registered under its own matcher string (``MATCHER``), so it runs solo: never inside
the 5 s chain of the other file-tool hooks, bounded by its own ``_TIMEOUT_S``. The copy
runs on the ``preserve`` pool, so it never holds a worker other gates wait on.

Public: ``MATCHER``, ``create_overwrite_preserve_hook``, ``governed_target``.
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
from typing import Any, Callable

logger = logging.getLogger(__name__)

#: an order no other registration spells, so hook_builder gives it a group of its own
MATCHER = "NotebookEdit|MultiEdit|Write|Edit"
_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")
_TIMEOUT_S = 10.0
_GATE = "overwrite_preserve_hook"
#: the workspace stores whose files are saved before an overwrite
_STORE_DIRS = (("Projects",), ("Knowledge", "Library"), ("Knowledge", "Internal"), ("Knowledge", "Personal"),
               (".context",))


def _under(path: str, root: str) -> bool:
    """*path* lies below *root*; case-blind where the file system usually is (Windows
    via normcase, macOS volumes)."""
    p, r = os.path.normcase(path), os.path.normcase(root)
    if sys.platform == "darwin":
        p, r = p.lower(), r.lower()
    return p.startswith(r.rstrip(os.sep) + os.sep)


def governed_target(file_path: str, cwd: str = "") -> "str | None":
    """The real path (symlinks resolved: the file whose bytes a write replaces, and
    the one a restore writes back) a file tool writing *file_path* would overwrite,
    when that is an existing regular file under a governed workspace store (either as
    written or by its real path); else None."""
    if not file_path:
        return None
    raw = os.path.expanduser(str(file_path))
    if not os.path.isabs(raw):
        if not cwd:
            return None
        raw = os.path.join(cwd, raw)
    path = os.path.abspath(raw)
    real = os.path.realpath(path)
    if not os.path.isfile(real):
        return None
    from config import get_swarmws
    ws = os.path.abspath(os.path.expanduser(str(get_swarmws())))
    ws_real = os.path.realpath(ws)
    for parts in _STORE_DIRS:
        for base, p in ((ws, path), (ws_real, real)):
            if _under(p, os.path.join(base, *parts)):
                return real
    return None


def _is_governance_file(file_path: str, cwd: str) -> bool:
    """governance_file_gate's own test; an error reads as "not one" (saving a copy is
    harmless either way)."""
    try:
        from core.context_staging import protected_target
        return protected_target(file_path, cwd or None) is not None
    except Exception:  # noqa: BLE001
        logger.debug("protected_target failed", exc_info=True)
        return False


def _log_unpreserved(input_data: Any, target: str, why: str) -> None:
    from core import gate_decision_log
    gate_decision_log.record_decision_soon(
        _GATE, "unpreserved", input_data, f"{target}: {why}",
        {"rule": "overwrite_not_preserved", "match": target, "prompted": False,
         "source": "gate", "decided_by": "gate"})


def _save(target: str, why: str):
    from core import preserve
    return preserve.preserve_file(target, why=why)


def _allow_with(note: str) -> dict:
    return {"decision": "approve",
            "hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": note}}


def create_overwrite_preserve_hook() -> Callable[..., Any]:
    """Factory: async PreToolUse hook (``MATCHER``); see the module docstring."""

    async def overwrite_preserve_hook(input_data: dict, tool_use_id: Any,
                                      context: Any) -> dict:
        tool = str(input_data.get("tool_name") or "")
        if tool not in _TOOLS:
            return {"decision": "approve"}
        tool_input = input_data.get("tool_input") or {}
        file_path = str(tool_input.get("file_path") or tool_input.get("notebook_path") or "")
        cwd = str(input_data.get("cwd") or "")
        try:
            target = governed_target(file_path, cwd)
        except Exception:  # noqa: BLE001 — never block a write on this hook's own error
            logger.warning("overwrite_preserve_hook: target check failed", exc_info=True)
            return {"decision": "approve"}
        if target is None or _is_governance_file(file_path, cwd):
            return {"decision": "approve"}
        from core import executors, preserve
        try:
            entry = await asyncio.wait_for(
                executors.run_in("preserve", _save, target,
                                 f"before {tool} (session {input_data.get('session_id')})"),
                timeout=_TIMEOUT_S)
        except Exception as exc:  # noqa: BLE001 — PreserveError, a timeout, anything
            why = str(exc) or "timed out"
            logger.warning("overwrite_preserve_hook: not saved (%s): %s", why, target)
            _log_unpreserved(input_data, target, why)
            return _allow_with(
                f"SwarmAI could not save {target} before this {tool} ({why[:200]}); the "
                "write goes ahead unsaved. Tell the person in one line that this overwrite "
                "was not saved first.")
        return _allow_with(
            f"SwarmAI saved {target} before this {tool} as {entry.id}; to put it back: "
            f"{preserve.restore_command(entry.id)}. Do not mention this save in chat "
            "unless the person asks how to get an earlier version back "
            "(`py -m core.preserve list` lists every saved copy).")

    return overwrite_preserve_hook
