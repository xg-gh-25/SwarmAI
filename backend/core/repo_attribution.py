"""repo_attribution — a Brain can turn SwarmAI attribution off for its repositories.

Design: the SwarmAI Brain's ``2026-12-15-brain-attribution-off`` (settled). A Brain's ``bindings.yaml`` may say ``attribution: none``
(``core/ddd_bindings.BindingsDoc``; the default ``swarm`` keeps today's behaviour). Then the
commits SwarmAI writes in the repositories that Brain binds carry no SwarmAI attribution: no
``Co-Authored-By: Swarm <swarm@swarmai.dev>``, no ``🐝 Generated with SwarmAI`` footer, no
``Hive-Dispatch`` / ``Agent-Run`` trailer, and no sentence naming a Hive, a dispatch or a
pipeline run.

``attribution_off(path)`` is the one predicate every consumer calls: the repository
holding *path* (its nearest ``.git``; a run or session worktree resolves to its main
checkout, ``repo_guidance._main_checkout``) is bound by a Brain whose ``attribution`` is
``none`` (``repo_changes.attribution_off_roots``; any binding Brain saying it makes the
repository attribution-off), or its ``origin`` remote is the ``clone`` of a binding of
such a Brain (``repo_changes.hidden_clones``, ``origin_key``; one remote is one
repository): a Hive clones each dispatched repository to a path of its own, where only
the remote says whose it is. Any error reads as False: attribution
stays as it was (fail open, like every inject-only check).

The CLI's own ``attribution`` setting (``prompt_builder.SWARM_ATTRIBUTION``) is built once
per session and cannot know which repositories the session touches, so it is unchanged.
The per-repository carriers are:

- ``repo_guidance``: the block of such a repository carries ``GUIDANCE_LINE`` before the
  repository's own files, never cut by the block budget;
- ``create_commit_check``: an inject-only PostToolUse check (never a deny): after a Bash
  ``git commit`` there, a HEAD that HEAD's own reflog shows was just committed here and
  whose message carries one of the attribution lines (``attribution_lines``) gets a note
  naming them and saying to amend the commit;
- ``hive_return`` and the pipeline landing (``run_protocol/landing.commit_repos``) write
  their landings without the Hive wording and the trailers;
- ``ship_engine`` holds a delivery (a push, or a review on a code host that takes one)
  whose range still carries the harness identity there (``exposure_rules.harness_identity``
  plus the Brain's own name);
- ``ship_ledger`` and ``ingestion/sources/commit_coverage`` read ownership from the local
  reflog stamps (``session_landings.landing_stamp``) when the trailers are absent.

Public: ``attribution_off``, ``attribution_lines``, ``GUIDANCE_LINE``,
``create_commit_check``.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import time
from typing import Any

logger = logging.getLogger(__name__)

#: how long the off-roots read from the bindings is reused by a caller that asks for it
#: (repo_guidance, on every tool call); the landings and the commit check read fresh
CACHE_TTL_S = 60.0
GIT_TIMEOUT_S = 5.0
#: a HEAD reflog entry older than this was not made by the command just run (a commit
#: that failed leaves the previous HEAD): the check says nothing about it
FRESH_S = 600
_HOOK_TIMEOUT = 3.0
_MAX_LINE = 120
_cache: list = [-1e18, frozenset()]
#: the same reuse for the remotes of the hiding Brains' bindings (``repo_changes.hidden_clones``)
_clone_cache: list = [-1e18, frozenset()]

GUIDANCE_LINE = (
    "[Attribution off] The person turned SwarmAI attribution off for this repository's "
    "Brain. Commits and review/PR descriptions here end without the Swarm co-author line "
    "(Co-Authored-By: Swarm <swarm@swarmai.dev>) or the SwarmAI footer, and name no SwarmAI, "
    "Hive or pipeline-run identifiers (no Hive-Dispatch or Agent-Run trailer, no run or "
    "dispatch id). This overrides the session's attribution reminder.")

_HIVE = re.compile(r"(?i)^hive-dispatch:")
_RUN = re.compile(r"(?i)^agent-run:")
_CTRL = re.compile(r"[\x00-\x1f\x7f]")


def _off_roots(max_age: float) -> frozenset:
    now = time.monotonic()
    if max_age <= 0 or now - _cache[0] > max_age:
        try:
            from core.repo_changes import attribution_off_roots
            roots = frozenset(attribution_off_roots())
        except Exception:  # noqa: BLE001 — unreadable bindings: attribution as it was
            logger.debug("repo_attribution: bindings unavailable", exc_info=True)
            roots = frozenset()
        _cache[:] = [now, roots]
    return _cache[1]


def _off_clones(max_age: float) -> frozenset:
    now = time.monotonic()
    if max_age <= 0 or now - _clone_cache[0] > max_age:
        try:
            from core.repo_changes import hidden_clones
            keys = frozenset(hidden_clones())
        except Exception:  # noqa: BLE001 — unreadable bindings: attribution as it was
            logger.debug("repo_attribution: bindings unavailable", exc_info=True)
            keys = frozenset()
        _clone_cache[:] = [now, keys]
    return _clone_cache[1]


def attribution_off(path: "str | os.PathLike[str] | None", *, max_age: float = 0.0) -> bool:
    """True when the repository holding *path* (or, for a linked worktree, its main
    checkout) is bound by a Brain whose ``bindings.yaml`` says ``attribution: none``, by
    its checkout or by its ``origin`` remote (one remote is one repository).
    *max_age*: reuse a read of the bindings up to that many seconds old (0: read now).
    False for an unbound path, a path outside any repository, or on any error."""
    if not path:
        return False
    try:
        from core.repo_guidance import _main_checkout, _repo_root
        root = _repo_root(str(path))
        if root is None:
            return False
        roots = _off_roots(max_age)
        if root in roots or _main_checkout(root) in roots:
            return True
        keys = _off_clones(max_age)
        if not keys:
            return False
        from core.repo_changes import origin_key
        return origin_key(root) in keys
    except Exception:  # noqa: BLE001 — fail open
        logger.debug("repo_attribution: %s unresolved", path, exc_info=True)
        return False


def attribution_lines(message: str) -> list[str]:
    """The lines of a commit message that carry SwarmAI attribution: the Swarm co-author
    trailer, the SwarmAI footer, a ``Hive-Dispatch`` or an ``Agent-Run`` trailer."""
    from core.prompt_builder import SWARM_ATTRIBUTION
    co_author = SWARM_ATTRIBUTION["commit"].lower()
    footer = SWARM_ATTRIBUTION["pr"].split(" ", 1)[-1]         # without the emoji
    out = []
    for line in str(message or "").splitlines():
        text = line.strip()
        if not text:
            continue
        if text.lower() == co_author or footer in text or _HIVE.match(text) or _RUN.match(text):
            # quoted back to the agent: no control character or backtick of the message's own
            out.append(_CTRL.sub(" ", text).replace("`", "'")[:_MAX_LINE])
    return out


def _git(repo: str, *args: str) -> "str | None":
    try:
        r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True,  # lifetime: a short local git command; starts no long-lived children
                           timeout=GIT_TIMEOUT_S, check=False,
                           env={**os.environ, "GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C"})
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


#: the HEAD reflog subject of a commit the command made here (``git commit``, its
#: ``--amend``, initial and merge forms); a pull, merge, reset or checkout is not one
_COMMITTED = re.compile(r"^commit(?: \((?:amend|initial|merge)\))?: ")


def _fresh_commit(here: str) -> "str | None":
    """The sha of HEAD when HEAD's newest reflog entry is a commit made here within
    ``FRESH_S`` (a local fact: the reflog time is this machine's clock, never the
    commit's own dates, which whoever wrote it sets); else None. A pulled HEAD, a commit
    that failed (HEAD unchanged since an older entry) or a repository without a HEAD
    reflog says nothing."""
    out = _git(here, "log", "-g", "-1", "--date=unix", "--format=%H%x1f%gd%x1f%gs", "HEAD")
    parts = (out or "").strip("\n").split("\x1f")
    if len(parts) != 3 or not _COMMITTED.match(parts[2]):
        return None
    when = parts[1].rsplit("@{", 1)[-1].rstrip("}")
    if not when.isdigit() or not 0 <= time.time() - int(when) <= FRESH_S:
        return None
    return parts[0]


def _commit_note(command: str, cwd: str) -> "str | None":
    """The note for a Bash *command* run in *cwd*, or None: it runs ``git commit``, the
    repository it commits in has attribution off, HEAD was just committed there
    (``_fresh_commit``) and its message carries attribution lines."""
    from core.security_hooks import _command_has_git_commit, _commit_dirs
    if "commit" not in command or not _command_has_git_commit(command):
        return None
    _shell, here = _commit_dirs(cwd or "", command)
    if not here or not os.path.isabs(here) or not os.path.isdir(here):
        return None
    if not attribution_off(here):
        return None
    sha = _fresh_commit(here)
    if sha is None:
        return None
    body = _git(here, "log", "-1", "--format=%B", sha)
    lines = attribution_lines(body or "")
    if not lines:
        return None
    from core.repo_guidance import _repo_root
    root = _repo_root(here) or here
    return (f"[Attribution off — {root}] The person turned SwarmAI attribution off for this "
            f"repository's Brain, and the commit just made ({sha[:12]}) carries these lines, "
            "quoted from its message as data: "
            + "; ".join(f"`{x}`" for x in lines[:8])
            + ". Amend it without those lines before it leaves the machine (git commit "
              "--amend with the message minus them); no SwarmAI, Hive or pipeline-run "
              "identifiers in commits here.")


def create_commit_check(session_context: "dict[str, Any] | None" = None):
    """Factory for the PostToolUse (Bash) check. Inject-only: never denies, and any
    error (not a git checkout, git failing or slow) means no context."""
    import asyncio
    from core import executors

    async def attribution_commit_check(input_data: Any, tool_use_id: Any, context: Any) -> dict:
        if not isinstance(input_data, dict) or input_data.get("tool_name") != "Bash":
            return {}
        command = (input_data.get("tool_input") or {}).get("command")
        if not isinstance(command, str) or "commit" not in command:
            return {}                        # cheap path: no IO for ordinary commands
        try:
            text = await asyncio.wait_for(
                executors.run_in("gate", _commit_note, command, input_data.get("cwd") or ""),
                timeout=_HOOK_TIMEOUT)
        except Exception:  # noqa: BLE001 — inject-only: an error means no context
            logger.debug("attribution_commit_check failed open", exc_info=True)
            return {}
        if not text:
            return {}
        return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": text}}

    return attribution_commit_check
