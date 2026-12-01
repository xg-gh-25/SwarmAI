"""The test session's own setup step for code intel's tree-sitter grammars.

core.code_intel.grammars loads only grammars already on disk and never downloads one inside a
process (the library's download holds the GIL and stops every thread), so a checkout that
never ran scripts/bundle_tree_sitter_grammars.py has none: a fresh clone, a pipeline run's
worktree (``generated/`` is gitignored, so a worktree never has it), a CI runner. Code intel
then takes its regex path, and the tests that check what only the tree-sitter path computes
(a call's arguments, a receiver's type, a signature change that breaks a caller) fail there
while they pass on a machine whose checkout has the folder.

The grammars must match the test environment's own tree-sitter-language-pack version (the
folder is per version, and its layout changed between versions), which only a process
running that environment knows: a Hive's install tree, for one, runs another version than a
task clone's locked venv. So the session puts them there itself, before any test runs
(``tests/conftest.py`` ``pytest_sessionstart``): the bundle script, as its own process with
the session's interpreter, under a deadline. The script is a no-op when the folder is
complete for the installed version (measured 0.1 s), so it runs every session: a check here
that only compared the version would miss a language added to code intel. One run at a
time per checkout (a file lock: the script removes what an interrupted run left, which
would be another session's work in progress), never in an xdist worker (the controller ran
it before the workers started). A failure (offline, a stalled download ended by the
deadline) is a warning: the tests still run, with the regex path.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

BACKEND = Path(__file__).resolve().parents[1]
#: the bundle script and its output folder, relative to backend/
BUNDLE = ("scripts/bundle_tree_sitter_grammars.py", "generated/tree_sitter_grammars")
DEADLINE_S = 120
LOCK = "generated/tree_sitter_grammars.lock"      # gitignored (*.lock)


def should_bundle(config: Any) -> bool:
    """Whether this pytest process is the one that bundles: not an xdist worker."""
    return not hasattr(config, "workerinput")


def ensure_grammars(backend: Path = BACKEND, *, python: str | None = None,
                    deadline: int = DEADLINE_S,
                    run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> str | None:
    """Run the bundle script for *backend*; None when it succeeded, else the warning to show."""
    from utils.file_lock import flock_exclusive, flock_unlock
    lock = backend / LOCK
    try:
        lock.parent.mkdir(parents=True, exist_ok=True)
        fh = open(lock, "a")
    except OSError as exc:
        return f"tree-sitter grammars not bundled: no lock file ({exc}); code-intel tests take the regex path"
    try:
        flock_exclusive(fh)
        try:
            proc = run([python or sys.executable, *BUNDLE, "--deadline", str(deadline)],
                       cwd=str(backend), capture_output=True, text=True, timeout=deadline + 60)
        finally:
            flock_unlock(fh)
    except (OSError, subprocess.SubprocessError) as exc:
        return f"tree-sitter grammars not bundled ({type(exc).__name__}: {exc}); code-intel tests take the regex path"
    finally:
        fh.close()
    if proc.returncode != 0:
        last = ((proc.stderr or "").strip() or (proc.stdout or "").strip()).splitlines()[-1:] or [""]
        return (f"tree-sitter grammars not bundled (exit {proc.returncode}: {last[0][:300]}); "
                "code-intel tests take the regex path")
    return None
