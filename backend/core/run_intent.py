"""run_intent — tell git about a new file a file tool writes into a run's worktree.

A pipeline run's change is what git was told (run_protocol/git_tree.write_tree: the
worktree's index plus its tracked files as on disk); an untracked file nobody added is
left out of the landing and named in the REPORT. A new file the agent creates with the
Write tool is part of its work, so this PostToolUse hook marks it intent-to-add
(``git add -N``) right after the write: the tool call is the system's record that the
run wrote it. A file a shell command creates (a generator, a copy, a download) is not
added: the agent adds it with ``git add`` when it belongs to the change.

Only paths inside a live run worktree (``run_worktree.run_for_path``) are touched; a file
already tracked, or one git's ignore rules cover, is left alone. The work runs on the
dedicated ``run_intent`` pool, bounded by ``TIMEOUT_S``, and fails open (it never denies,
never changes the call, adds nothing to the context): a file it could not add is simply
an untracked file the REPORT names.

Public: ``create_run_intent_hook``, ``mark_intent``, ``MATCHER``.
"""
from __future__ import annotations

import asyncio
import logging
import os
import subprocess
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

MATCHER = "Write"
TIMEOUT_S = 5.0


def mark_intent(file_path: str) -> bool:
    """``git add -N`` *file_path* in the run worktree it lies in, when it is a new,
    untracked, not ignored file there. True when it was added."""
    from core import run_worktree
    if not isinstance(file_path, str) or not file_path:
        return False
    found = run_worktree.run_for_path(file_path)
    if found is None:
        return False
    wt = run_worktree.wt_path(*found)
    try:
        rel = Path(os.path.realpath(file_path)).relative_to(os.path.realpath(str(wt)))
    except ValueError:
        return False
    if not (wt / rel).is_file():
        return False
    import time
    deadline = time.monotonic() + TIMEOUT_S       # one budget for all three git calls

    def git(*args: str) -> subprocess.CompletedProcess:
        left = deadline - time.monotonic()
        if left <= 0:
            raise subprocess.TimeoutExpired(["git", *args], TIMEOUT_S)
        return subprocess.run(["git", "-C", str(wt), *args], capture_output=True, timeout=left)  # lifetime: a short local git command; starts no long-lived children

    name = rel.as_posix()
    if git("ls-files", "--error-unmatch", "--", name).returncode == 0:
        return False                                   # already tracked
    if git("check-ignore", "-q", "--", name).returncode == 0:
        return False                                   # git's ignore rules cover it
    return git("add", "-N", "--", name).returncode == 0


def create_run_intent_hook():
    """PostToolUse hook (matcher ``MATCHER``) that runs ``mark_intent`` off the loop."""
    async def _hook(input_data: dict, tool_use_id: Any, context: Any) -> dict:
        try:
            path = ((input_data or {}).get("tool_input") or {}).get("file_path")
            if not path:
                return {}
            from core import executors
            await asyncio.wait_for(executors.run_in("run_intent", mark_intent, str(path)),
                                   timeout=TIMEOUT_S)
        except Exception:  # noqa: BLE001 -- fail open: the REPORT names what was not added
            logger.debug("run_intent: add -N failed", exc_info=True)
        return {}
    return _hook


__all__ = ["create_run_intent_hook", "mark_intent", "MATCHER"]
