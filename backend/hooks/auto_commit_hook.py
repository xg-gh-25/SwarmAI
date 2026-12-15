"""Smart workspace auto-commit hook with conventional commit messages.

Replaces the per-turn ``_auto_commit_workspace()`` with an intelligent
session-close commit that analyzes ``git diff --stat``, categorizes
changes by file path, and generates meaningful commit messages.

Uses a shared ``asyncio.Lock`` (provided by ``BackgroundHookExecutor``)
to serialize git operations across concurrent session hooks, preventing
``.git/index.lock`` contention.

Key public symbols:

- ``WorkspaceAutoCommitHook``  — Implements ``SessionLifecycleHook``.
- ``COMMIT_CATEGORIES``        — Path prefix → commit prefix mapping.
- ``EXTENSION_CATEGORIES``     — File extension → commit prefix mapping.
"""

from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import time

from core import executors
from core.session_hooks import HookContext
from core.initialization_manager import initialization_manager

logger = logging.getLogger(__name__)

# Path prefix → conventional commit prefix
COMMIT_CATEGORIES: dict[str, str] = {
    ".context/": "framework",
    ".claude/skills/": "skills",
    ".claude/settings/": "config",
    ".claude/mcps/": "config",
    "Knowledge/": "content",
    "Projects/": "project",
}

# File extension → conventional commit prefix
EXTENSION_CATEGORIES: dict[str, str] = {
    ".pdf": "output",
    ".pptx": "output",
    ".docx": "output",
    ".png": "output",
    ".jpg": "output",
}

DEFAULT_CATEGORY = "chore"


def _git_running_in(ws_path: str) -> bool:
    """True when a git process works on the repo at *ws_path*: a process whose name
    starts with ``git`` (git, git-remote-https …) whose cwd is inside the repo or
    whose arguments name a path inside it (``git -C <ws> …`` from elsewhere), or
    when that cannot be told (fail toward keeping the lock)."""
    try:
        import psutil
    except ImportError:
        return True
    root = os.path.realpath(ws_path)
    prefix = os.path.join(root, "")

    def _inside(p: str) -> bool:
        p = os.path.realpath(os.path.expanduser(p))
        return p == root or p.startswith(prefix)

    for proc in psutil.process_iter(["name"]):
        try:
            if not (proc.info.get("name") or "").startswith("git"):
                continue
            if _inside(proc.cwd()):
                return True
            if any(a and not a.startswith("-") and ("/" in a or a.startswith("~")) and _inside(a)
                   for a in proc.cmdline()[1:]):
                return True
        except (psutil.NoSuchProcess, psutil.ZombieProcess):
            continue
        except psutil.AccessDenied:
            return True
    return False


def _git(args: "list[str]", cwd: str, timeout: float, text: bool = False) -> subprocess.CompletedProcess:
    """Run a git command; on timeout end it with SIGTERM first, SIGKILL only if it
    does not exit within 3s, then raise TimeoutExpired.

    subprocess.run(timeout=) SIGKILLs at once, and a git killed mid-``add`` leaves
    .git/index.lock behind (48 stale locks removed 10-14 → 10-21, some up to 49
    min old). git removes its own lock files on SIGTERM, so ending it that way
    leaves none."""
    proc = subprocess.Popen(["git", *args], cwd=cwd, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=text)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.terminate()
        try:
            proc.communicate(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
        raise
    return subprocess.CompletedProcess(proc.args, proc.returncode, out, err)

class WorkspaceAutoCommitHook:
    """Smart git commit at session close with conventional commit messages.

    Analyzes changed files via ``git diff --stat``, categorizes them by
    path pattern, generates a meaningful commit message, and skips
    trivial changes.

    Accepts an optional shared ``asyncio.Lock`` to serialize git
    operations across concurrent hook executions (multiple sessions
    closing at the same time).

    All git subprocesses have a 10-second timeout to prevent hanging on
    ``.git/index.lock`` contention with live agent sessions.
    """

    name = "workspace_auto_commit"

    # Timeout for individual git subprocess calls (seconds).
    # Must be short — a hanging git command should fail fast,
    # not block the background hook for 30s.
    GIT_TIMEOUT = 10

    # A .git/index.lock older than this is DEFINITELY stale: every live hook
    # commit self-bounds at GIT_TIMEOUT=10s and holds the lock for milliseconds,
    # so a lock this old cannot belong to a live commit — it is a zombie left by
    # a crashed/wedged git. Matches context_health_hook.py's staleness threshold
    # (keep them in sync). Age is the PRIMARY staleness judge; pgrep is only a
    # secondary guard for YOUNG locks (see _cleanup_stale_git_lock).
    STALE_LOCK_AGE_SECONDS = 300

    def __init__(self, git_lock: asyncio.Lock | None = None) -> None:
        self._git_lock = git_lock

    async def execute(self, context: HookContext) -> None:
        """Analyze changes and commit with a smart message."""
        ws_path = initialization_manager.get_cached_workspace_path()
        # R29 fix: files another LIVE session is mid-edit must NOT be swept into
        # THIS session's commit (DEC30). Computed here (async ctx) so _smart_commit
        # stays a pure thread body.
        exclude = self._other_live_sessions_touched(context.session_id)
        if self._git_lock:
            async with self._git_lock:
                await executors.run_in("subprocess", self._smart_commit, ws_path, exclude)
        else:
            await executors.run_in("subprocess", self._smart_commit, ws_path, exclude)

    @staticmethod
    def _other_live_sessions_touched(current_session_id: str) -> set[str]:
        """Absolute paths currently being edited by OTHER live sessions.

        Reads each live SessionUnit's stable hook-context dict
        (``_hook_session_context['_files_touched']`` — populated by the
        file_tracker PostToolUse hook, session_router.py:1993). These are the
        paths a sibling session has Read/Edit/Written this turn; committing them
        from THIS session would sweep a sibling's in-flight work (R29/DEC30).

        FAIL-SAFE: any error (registry not ready, attr missing) → empty set, so
        the caller falls back to plain ``git add -A`` — never crashes the commit.
        """
        try:
            from core import session_registry
            router = session_registry.session_router
            if router is None:
                return set()
            others: set[str] = set()
            mine: set[str] = set()
            for sid, unit in list(getattr(router, "_units", {}).items()):
                ctx = getattr(unit, "_hook_session_context", None)
                if not ctx:
                    continue
                touched = ctx.get("_files_touched")
                if not touched:
                    continue
                bucket = mine if sid == current_session_id else others
                bucket.update(str(p) for p in touched)
            # Gate-2 finding B: subtract MY OWN touched paths. A file BOTH this
            # session and a sibling edited must stay committed here (dropping it
            # would silently lose my own legitimate change to a shared file).
            return others - mine
        except Exception as e:
            logger.debug("auto_commit: could not compute sibling-touched set: %s", e)
            return set()

    @classmethod
    def _cleanup_stale_git_lock(cls, ws_path: str) -> None:
        """Remove a stale .git/index.lock. Lock AGE is the primary judge.

        Prevents cascading failures when the backend was killed mid-commit AND
        the WEDGED-GIT failure mode: a git process stuck for hours (crashed
        parent, hung FS) matches ``pgrep -f "git.*ws"`` just like a live one, so
        a pure process-presence check would skip cleanup forever — the lock
        accumulates and concurrent auto-commit hooks saturate the thread pool
        (observed 2026-07-24: 3 zombie git procs held the lock, froze all tabs).

        Decision:
        - age > STALE_LOCK_AGE_SECONDS → delete UNCONDITIONALLY. A live hook
          commit self-bounds at GIT_TIMEOUT=10s, so a 300s lock is provably a
          zombie; a matching git process is itself wedged and must not block us.
        - young lock (<= threshold) → delete only if no process named ``git``
          runs with its cwd in this repo (_git_running_in); else skip.
        """
        lock_file = os.path.join(ws_path, ".git", "index.lock")
        if not os.path.exists(lock_file):
            return
        try:
            # TOCTOU-safe: the lock may vanish between checks (another process
            # cleaned it). getmtime/remove raising FileNotFoundError is benign.
            age = time.time() - os.path.getmtime(lock_file)

            if age > cls.STALE_LOCK_AGE_SECONDS:
                os.remove(lock_file)
                logger.warning(
                    "Removed stale .git/index.lock (age=%.0fs > %ds — a wedged "
                    "git cannot block cleanup)", age, cls.STALE_LOCK_AGE_SECONDS,
                )
                return

            # Young lock — a live commit may hold it; only remove a true orphan:
            # no process NAMED git is running in this repo. The old test,
            # `pgrep -f "git.*<ws>"`, matched command lines, and every claude CLI's
            # names both git and the workspace path, so it always said "running".
            if not _git_running_in(ws_path):
                os.remove(lock_file)
                logger.warning("Removed orphan .git/index.lock (young, no git in %s)", ws_path)
            else:
                logger.info("Git index.lock is young and git is running — skipping cleanup")
        except FileNotFoundError:
            # Lock removed by another process between check and use — fine.
            pass
        except Exception as e:
            logger.warning("Failed to check/clean stale git lock: %s", e)

    def _unstage_paths(self, ws_path: str, exclude: set[str]) -> None:
        """`git reset` the excluded paths (unstage only — working tree untouched).

        Paths are made relative to ``ws_path``; ones outside the repo are dropped.
        Batched to respect argv limits. Fail-safe: errors are logged, not raised.
        """
        rels: list[str] = []
        ws = os.path.realpath(ws_path)
        for p in exclude:
            try:
                rp = os.path.relpath(os.path.realpath(p), ws)
            except (ValueError, OSError):
                continue
            if rp.startswith(".."):  # outside the workspace repo — ignore
                continue
            rels.append(rp)
        if not rels:
            return
        try:
            for i in range(0, len(rels), 100):  # batch to stay under argv limits
                _git(["reset", "-q", "--", *rels[i:i + 100]], ws_path, self.GIT_TIMEOUT)
            logger.info("auto_commit: unstaged %d sibling-session path(s) (R29)", len(rels))
        except (subprocess.TimeoutExpired, OSError) as e:
            logger.warning("auto_commit: unstage of sibling paths failed (non-fatal): %s", e)

    def _smart_commit(
        self,
        ws_path: str,
        exclude: set[str] | None = None,
    ) -> None:
        """Run git operations in a background thread.

        All subprocess calls use ``GIT_TIMEOUT`` so a hung git fails fast rather
        than blocking the hook.  A ``TimeoutExpired`` aborts the commit attempt
        (the log names the command) — the changes will be picked up next time.

        ``exclude``: absolute paths another live session is mid-edit — unstaged
        after the bulk add so a sibling's in-flight work is never swept into this
        session's commit (R29/DEC30). Empty/None → prior ``git add -A`` behavior.
        """
        # 0. Clean stale lock from previous crash
        self._cleanup_stale_git_lock(ws_path)

        try:
            # 1. Check for changes. A new file over the size bound is excluded first
            # (core/workspace_git), so the add never takes it in and never compresses
            # hundreds of MB against the timeout; first, too, because that step also
            # drops the lines of excluded files that are gone or small again, which
            # status would otherwise not see.
            from core.workspace_git import exclude_large_new
            exclude_large_new(ws_path, timeout=self.GIT_TIMEOUT)
            status = _git(["status", "--porcelain"], ws_path, self.GIT_TIMEOUT, text=True)
            if not status.stdout.strip():
                return  # No changes

            # 2. Stage all changes. With no commit yet (a first commit that failed,
            # e.g. no git identity), first drop what earlier attempts staged under
            # an older .gitignore, so ignored paths are not swept into it.
            from core.git_identity import drop_index_if_unborn
            drop_index_if_unborn(ws_path)
            add_result = _git(["add", "-A"], ws_path, self.GIT_TIMEOUT)
            if add_result.returncode != 0:
                logger.warning("git add failed: %s", add_result.stderr)
                return

            # 2b. R29: unstage paths a sibling session is actively editing, so this
            # commit carries THIS session's work + auto-generated files (DailyActivity/
            # EVOLUTION/index — never in any _files_touched set) but NOT a sibling's
            # in-flight edits. `git reset` only unstages (working tree untouched), so
            # the sibling's changes stay on disk for ITS own commit. Fail-safe: a reset
            # error is logged, not fatal — worst case is the prior sweep behavior.
            if exclude:
                self._unstage_paths(ws_path, set(exclude))

            # 3. Analyze staged changes
            diff_stat = _git(["diff", "--cached", "--stat"], ws_path, self.GIT_TIMEOUT, text=True)
            if diff_stat.returncode == 0 and not diff_stat.stdout.strip():
                return  # nothing staged (every change excluded): no commit to make
            changed_files = self._parse_diff_stat(diff_stat.stdout)

            # 4. Generate commit message
            if not changed_files:
                message = "chore: session changes"
            elif self._is_trivial(changed_files):
                message = f"chore: session sync ({len(changed_files)} files)"
            else:
                message = self._generate_commit_message(changed_files)

            # 5. Commit. Where git has no usable identity (a Hive), the product
            # identity is passed per command (core.git_identity), never written to config.
            from core.git_identity import fallback_identity_args
            commit_result = _git([*fallback_identity_args(ws_path), "commit", "-m", message],
                                 ws_path, self.GIT_TIMEOUT)
            if commit_result.returncode == 0:
                logger.info("Auto-committed workspace: %s", message)
            else:
                err = commit_result.stderr or commit_result.stdout or b""
                logger.warning(
                    "Auto-commit failed (exit %d), changes stay for the next commit: %s",
                    commit_result.returncode, err.decode("utf-8", "replace").strip(),
                )

            # 5b. Emit GIT_COMMIT event for DDD cultivation v2
            if commit_result.returncode == 0:
                try:
                    from core.cultivation_dispatcher import (
                        EventType, emit_cultivation_event_threadsafe,
                    )
                    emit_cultivation_event_threadsafe(
                        EventType.GIT_COMMIT,
                        source="auto_commit_hook",
                        payload={"files": changed_files, "message": message},
                        priority=2,
                    )
                except Exception:
                    pass  # Non-blocking: cultivation emit failure never breaks commit

                # 5c. Emit git_commit event for job scheduler (code_intel reindex)
                # Uses emit_event_atomic to avoid race condition: hook loading
                # stale state would overwrite scheduler's successful job updates.
                try:
                    from jobs.scheduler import emit_event_atomic
                    emit_event_atomic("git_commit", data={
                        "files": changed_files,
                        "message": message,
                    })
                except Exception as e:
                    logger.debug("Failed to emit git_commit event: %s", e)

        except subprocess.TimeoutExpired as exc:
            cmd = exc.cmd if isinstance(exc.cmd, (list, tuple)) else [str(exc.cmd)]
            logger.warning(
                "`%s` timed out after %ds — skipping auto-commit, changes will be "
                "picked up next time",
                " ".join(str(c) for c in cmd), self.GIT_TIMEOUT,
            )
            return

        # NOTE: This hook is LOCAL-COMMIT ONLY. It deliberately does NOT push.
        # Auto-push was removed (run_76932250): pushing the SwarmWS workspace
        # (MEMORY/USER/Knowledge/Projects — personal + business data) to the
        # PUBLIC origin is exactly the leak STEERING #5 forbids ("绝不 auto-push
        # 到 GitHub"). The workspace is persisted on local disk via these commits;
        # any push to a remote is a deliberate, user-initiated action.

    @staticmethod
    def _parse_diff_stat(diff_output: str) -> list[str]:
        """Extract file paths from ``git diff --stat`` output."""
        files = []
        for line in diff_output.strip().splitlines():
            if "|" in line:
                file_path = line.split("|")[0].strip()
                if file_path:
                    files.append(file_path)
        return files

    @staticmethod
    def _categorize_file(file_path: str) -> str:
        """Map a file path to a conventional commit category."""
        for prefix, category in COMMIT_CATEGORIES.items():
            if file_path.startswith(prefix):
                return category
        for ext, category in EXTENSION_CATEGORIES.items():
            if file_path.endswith(ext):
                return category
        return DEFAULT_CATEGORY

    def _is_trivial(self, files: list[str]) -> bool:
        """Check if all changes are trivial (only skill config syncs)."""
        return all(
            self._categorize_file(f) in ("skills", "chore")
            for f in files
        )

    def _generate_commit_message(self, files: list[str]) -> str:
        """Generate a conventional commit message from changed files."""
        categories: dict[str, int] = {}
        for f in files:
            cat = self._categorize_file(f)
            categories[cat] = categories.get(cat, 0) + 1

        if not categories:
            return "chore: session changes"

        dominant = max(categories, key=lambda k: (categories[k], k))
        total = sum(categories.values())

        if total == 1:
            return f"{dominant}: update {files[0]}"
        elif len(categories) == 1:
            return f"{dominant}: update {total} files"
        else:
            parts = [
                f"{cat} ({n})"
                for cat, n in sorted(categories.items(), key=lambda x: -x[1])
            ]
            return f"{dominant}: {', '.join(parts)}"
