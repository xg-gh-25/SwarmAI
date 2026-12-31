"""task_checks — run a dispatched task's setup and checks by id, and record each exit.

On a Hive, the Host sends a task's setup lines and checks (its Project Agent's, from
the repository's own CI) as part of the work order (core/hive_workspace ``prepare``,
``order["checks"]``). The agent runs them through this command instead of typing them,
so each run is recorded by the program that ran it, with its exit code; the Host reads
that record (``GET /api/hive/work/<id>/checks``) and shows the statuses from it
(core/swarm_out_results ``_checks``). How the agent writes its shell commands, and what
its reply says, no longer decide what the card shows.

    "$SWARM_BACKEND_BIN" py -m scripts.task_checks setup <work_id> [--again] [--detach [--wait <s>]]
    "$SWARM_BACKEND_BIN" py -m scripts.task_checks run <work_id> [<id> ...] [--run <run_id>] [--detach [--wait <s>]]
    "$SWARM_BACKEND_BIN" py -m scripts.task_checks wait <work_id> [<call> ...] [--wait <s>]
    "$SWARM_BACKEND_BIN" py -m scripts.task_checks stop <work_id> [<call>]
    "$SWARM_BACKEND_BIN" py -m scripts.task_checks list <work_id>

``setup`` runs every setup line in order, each with ``bash -e -c`` in the directory the
order names for it, and stops at the first that fails (its exit is this command's).
Like a GitHub Actions runner it gives each line two files, ``$GITHUB_PATH`` and
``$GITHUB_ENV``: a directory a line appends to the first is put on ``PATH`` for every
later line and check, a ``NAME=value`` (or ``NAME<<DELIM`` ... ``DELIM``) line appended to
the second sets that variable. So setup copied from a CI workflow runs unchanged, on
every repository that uses that workflow format; any other line is plain bash.

What setup collected is written twice, from the same state: ``env.json`` (``ENV_FILE``),
which ``run`` reads, and ``agent-env.sh`` (core/hive_workspace ``AGENT_ENV_FILE``), the
same PATH entries and variables as shell lines: the CLI of the order's own session
sources it before each of its Bash commands (core/hive_workspace ``task_session_env``),
so a test the agent runs by hand finds what setup installed. The values are the
repository's data: each is single-quoted, and a name that is not a shell identifier is
left out (and named in the output), as are the names that steer the shell or the loader
and the ones SwarmAI, the CLI and the AWS account of its settings put in the session's
environment (``SHELL_NEVER``, ``SHELL_NEVER_PREFIXES``): setup's variables still reach the
checks, never the session's own identity. Both files are replaced whole (a reader never
sees half of one).

``setup`` can be run again. ``setup-state.json`` (``STATE_FILE``) records whether a call
ever succeeded, how the last one ended (``running`` while it runs, so a call that was cut
off reads as not ended) and what each call made: the untracked or ignored paths of the
order's repositories that were not there before it (``git status``), such as the
``.venv`` a line created. A call after a successful one runs nothing and keeps the
environment (it says so); ``setup --again``, and a call after one that failed or was cut
off, first removes those paths (only those that are still untracked or ignored, never
following a link) and then runs every line. A call cut off before it could record them
(SIGKILL, a reboot) left the paths that were there when it started: the next call adds the
ignored ones made since then, whoever made them (an ignored file the agent wrote after the
cut and before that call is removed with them; the call names them in its output). An order whose setup succeeded before this state existed
(its last ``setup.jsonl`` row is the last line, passed) counts as succeeded. ``env.json`` and ``agent-env.sh`` are written
when a call succeeds, and, while no call ever has, after each line that passes (so the
checks after a failed first setup get what its passing lines collected, as before); a
call that fails after a successful one leaves both as that one wrote them. One call at a
time per order (a lock in the checks directory; a second one exits ``EXIT_BUSY``).
What setup made outside the repositories (task-tools' tools and venv, which it reuses)
is not removed.

The Hive package's own ``hive/bin`` (``PACKAGE_BIN``) is on ``PATH`` for setup and the
checks. It holds ``task-tools``, which the Host puts first in setup when the mode lists
its tools (core/task_spec): it installs them with the package's mise and adds them
through the same two files (design 2026-11-02-hive-task-toolchain).

``run`` runs the named checks (all of them without an id), one after the other (with
``--detach`` at the same time, "Detached calls" below), each in its own directory with what setup collected, and with ``SWARM_TASK_BASE``
(``TASK_BASE_ENV``) set to the full commit id the task's own change counts from in that
check's repository: the commit it started from (the order's ``base`` of it, else its
``sha``), or, once the task brought its commits onto its upstream's newer ones
(core/task_upstream), the upstream commit they sit on (``_task_base``, core/task_repos
``run_base``: what other people changed since is not this change's; the base run below, and
what "started from" means everywhere below, is the same commit): a check that diffs against a base names it, as a CI step diffs against the push's
previous tip (core/project_agent_draft ``_map_ci`` drafts such a step bound to it, and
the bound command skips, exit 0, when it is not set). It wins over the caller's
environment and over a variable setup collected; an order that names no commit id for
the repository leaves it unset (removed), and so does a run of the command outside
task_checks. A check reuses a pass only for the same task base (``task_base`` on its end
line: a check can read it without naming it, through a script or a make target), or, for
the same change on a newer base, as said below (``carried``). An id the order does not have is
refused and nothing runs. Each check writes two lines to the record: one when it starts
and one with its exit code when it ends, so a check cut off (the agent's own time limit,
SIGTERM) reads as started and not ended (a pass reused and a check the change cannot
affect, below, run nothing and write their end line only). The exit is 0 when every check
exited 0 or was not affected.

Each check's end line also records the code it ran on: ``trees``, the code tree of every
repository of the order (``_code_tree``: the files on disk as git sees them, untracked
files that are not ignored included, without ``.aidlc/deliverables/``, the pipeline
runs' reserved directory, where landings before 2026-12-15 put their REPORT),
``command_sha``, the check as the order declares it, and ``env_sha``, what setup collected for it. A check whose last line is a pass (exit 0) on
the same trees, command and setup is not run again:
``run`` appends one end line with exit 0, the same trees, the log of the run it reuses
and ``reused_from`` (when that run started), and says so. Nor is one whose last line is a
pass on the same change from before newer upstream commits came in under it
(``_carried``; core/task_upstream ``carried`` is the rule: from ``counts_from``,
the commit each repository's change counts from, recorded beside its tree): its end line also
has ``carried``, ``{"commit", "came"}``, the commit the check ran on (null when it ran on
uncommitted work) and how many commits came in since. Anything else runs it: another
change in any repository (a correction, a file added, a conflict resolved to something
else), a ``setup --again`` that
collected something else, a last line that is a failure or a start (a run cut off), or a
line without trees: one from before they were recorded, or a pass during which the code
changed while another check of the order ran (``_ran_beside``: which code it passed on is
not known). Decided from the record and git only. The trees
are read once per call and again after each check that ran. So a check verifies each code tree once: a pipeline run's
TEST runs it on the run's worktree, and the call after landing, on the order's clone
holding the landed commit, reuses that pass while the landed tree is the tested one.

A check the task's change cannot affect is not run (``_not_affected``), decided here on
every call from git, never by the agent, which calls every check: a check declared in a
directory of its repository (its ``cwd``) is unaffected when that directory's git tree in
the code tree it would run on (the trees above: committed, staged, unstaged and
untracked files that are not ignored, without ``.aidlc/deliverables/``) is the very
one it has at the commit the task started from (the order's ``base`` of that repository, else its ``sha``),
and so is every path the repository declares that directory's checks read from outside
it (``.swarmai/pipeline.toml`` ``[checks.reads]``, core/repo_pipeline_config
``check_reads``: a contract test reading another directory's schema), so a change to
another directory or another repository leaves it alone. The declaration is read from
that same commit, never from the change: a change cannot make its own checks skip.
``run`` appends one end line with ``not_affected`` (``{"dir", "base"}``: the directory and
the commit it compared against), the trees, ``command_sha`` and ``env_sha``, and no
``exit``, says so (naming the declared paths it compared), and counts it as 0 in its own
exit. A check declared at the repository root is always affected (a repository that
wants a check run on every change declares it there), and so is one whose base the order
does not name, whose code tree cannot be read, whose declaration cannot be read, is not
valid or declares a directory the base does not have (a typo: whose reads it meant cannot
be told), or whose directory or a declared path git cannot resolve on either side (added
by the change, or a declared path nothing has): it runs. A ``not_affected`` line
is never a pass to reuse. The tested tree and the landed one give the same answer, as
both are the same code tree. Nothing here knows a path, a file pattern or a language:
the rule is the directory the order declares and the paths the repository declares.

``--run <run_id>`` runs the checks on that pipeline run's worktrees instead of the
order's clones (``_run_roots``): the run must be one of the order's own (core/swarm_out
``pipeline_run_ids`` of the work id), each worktree's path is derived from the run id
(core/run_worktree ``wt_path``), and git must list it as a linked worktree of the order's
clone of that repository. Otherwise, or when the run has no worktree of the order's
repositories, nothing runs and the exit is 2. A repository the run has no worktree of
runs in its clone. The checks there get what setup collected (its PATH entries and
variables, which name the clone's paths) and the dependency directories the repository
links into a run worktree (``.swarmai/pipeline.toml`` ``[worktree] link``); another file
setup made in the clone is not there. What a code tree leaves out is the environment, not
the code: ignored files, and where the environment loads the repository's own code from.
An environment that loads it from the clone (an editable install of a src layout, a
workspace package link into the clone) makes a check on the worktree verify the clone's
code, and its pass is then reused after the landing: such a repository links or
installs that part in the worktree, as for any test run there (the TEST card says so).

**Build dirs** (design docs/design/2026-12-14-build-workspace-on-ssh-hives.md §2.3). A
repository whose work-order entry carries its binding's ``contract`` and whose clone's
origin a toolkit profile with a ``workspace`` provider matches (core/build_workspace
``task_matched``; the toolkit came from the Host, core/toolkit_sync) is built in a build
dir the provider makes: ``setup`` calls ``ensure_task`` for the order's clones (owner
``t-<work id>``, results in the checks directory's ``build-dirs.json``) before its first
line, and that repository's setup lines and checks run in ``<build dir>/<cwd>``. ``run``
makes them too when one is missing. With ``--run``, a check in the run's worktree runs in
the run's build dir (core/build_workspace ``run_build_dirs``, after its ``ensure_engine``
when one is missing). A check of such a repository that has no build dir is not run: its
end line has ``no_build_dir`` (the reason) and no ``exit``, the call's exit is 1, and the
Host shows it as a status of its own (core/swarm_out_results). Its setup lines run in the
clone, as before build dirs existed. The base below makes its own (owner ``t-<work
id>-b<n>``) for its clones, and removes it before the clones at the call's end; a check
of a repository the base has no build dir for records ``base_error``, never
``base_exit``. Every other repository runs as before. The daemon's sweep removes a
task's workspaces once the order is gone (core/build_workspace ``reconcile``).

A check that exits non-zero is run once more on the commit the run started from (the
order's ``base`` of each repository when it names one: a correction round starts at an
earlier round's tip, and a check that round broke is the run's own failure; else its
``sha``): ``_Base`` clones every repository of the order at that commit (core/hive_workspace ``base_clone``), runs the order's setup lines there,
then the same command in the same directory, and appends a third line, the check's end
line with ``base_exit`` (that run's exit) or ``base_error`` (why the base could not be
made or the check not run there). The Host reads a check that failed on both with the
same exit code as ``pre_existing`` (core/swarm_out_results ``_checks``). The base clones
are made at the first failed check of a call, in a directory of that call's own, and
removed when the call ends. A check that passes makes
no base run. The end line without the base result is written first, so a call stopped
during the base run leaves the check reading as failed, as before there was a base run.

A record is the Hive's word, not proof: the Hive's agent runs as the same OS user and
could write the record itself (core/hive_workspace module doc: no file on a Hive is out
of its reach). It removes the accidental misreport (a check run in a loop the Host
cannot read, a reply that says a failed check passed), not a deliberate forgery.

Only the commands of the order run, as the Host declared them (on the base too: its
setup lines and the check's command): nothing here builds a command from anything else. The record and the logs live in
``Hive/work/<work_id>/checks/``, which the release removes with the task. There is no
time limit here: a foreground call is capped by the agent (its Bash call's limit, or its
own wall-clock cap under it), and a check longer than that cap runs detached (below). One run of a check at a time
per order: a call holds the lock of each check it runs (``CHECK_LOCK``) for its whole
length, and a call naming a check another call holds runs nothing and exits
``EXIT_BUSY``. The check runs in a process group of its
own (never this process's: that group is the caller's, which on a Hive can hold the agent
and the daemon). The check is ended, with every process it started, whenever this
process stops it or stops itself: on SIGTERM, SIGALRM, SIGHUP or SIGQUIT (to this
process, or to the caller's group it belongs to), on any exception while it waits
(SIGINT raises one), and when the check ends (so a process the check left in the
background does not outlive it).

"Every process it started" is found by parent, not by group: a check's command may move
a process into a group of its own (GNU ``timeout`` does, to signal what it runs), and
ending only the check's group leaves that one running. So the end kills the check's
group and every descendant of this process, parents before their children, round after
round until none is left (a child forked before its parent was killed is found in the
next round). The signals this process handles are held while it does (they act once it
is done), so a second stop does not interrupt the first halfway; the hold is per thread,
so this holds when task_checks runs alone in its process (as a command), and a caller
running ``main`` with other threads may still see a nested end (which still kills all). Run as a command on Linux,
this process is a child subreaper (``PR_SET_CHILD_SUBREAPER``): a descendant whose parent
ends is adopted here instead of by init, so it is still found, including what a finished
check left in the background; one that ends while the check runs is collected within
``REAP_EVERY_S`` (``_reap_adopted``), so it does not linger as a zombie that the check's
own test of whether a process ended would still find. Elsewhere (macOS, a developer machine, not a Hive) an
orphan in another group escapes once its parent has ended. A pid read from the process
table can in principle be reused by an unrelated process before it is signalled (a
grandchild reaped by its own parent); with Linux's pid space this is not guarded
against. SIGKILL cannot be handled: a SIGKILL of this process, or of the caller's group,
leaves the check running unrecorded until it ends.

**Detached calls.** A foreground call ends with the agent's Bash call, so a check longer
than one call's time limit (a full test suite on a loaded Hive) could never be recorded,
and one sent to the background is still stopped at a limit. ``run --detach`` and ``setup --detach`` run the very same
call in a worker of their own: this process takes the call's lock, starts a short-lived
process that starts the worker in a session of its own with the locked descriptor and
exits, so the worker is no descendant of the agent's call (a kill of its group or tree,
or the agent's alarm, cannot reach it) and is never re-adopted by this process (which
does not make itself a subreaper; the worker does, as any process that runs checks).
The worker writes the record and the logs exactly as a foreground call does, then its
exit; this process waits for it up to ``--wait`` seconds and prints its output and
returns its exit, or, while it still runs, says so and returns ``EXIT_RUNNING``. ``run
--detach`` starts each of its checks as a call of its own, so they run at the same time:
as many as the machine's CPUs carry (``_at_once``: one per ``CPUS_PER_CHECK``, so a small
machine runs them one after the other), the others wait their turn; it waits for all of
them, prints each result as it ends, and its exit is 0 only when every one's is. ``wait``
waits for calls again (by default those of the order's latest command), ``stop`` ends one
(or every running one): its check is ended with everything it started and keeps its start line
and no end line, as a cut-off foreground check does. Nothing is timed out: a check that
hangs is ended by ``stop`` or with its order (core/hive_workspace ``_remove`` ends every
running call before it removes the directories), and ``wait`` says how long ago a running
check's log was last written. The files of a call: core/task_check_calls. A ``--detach``
caller, ``wait`` and ``stop`` run no check and end no process on a signal.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Optional

ENV_FILE = "env.json"
SETUP_FILE = "setup.jsonl"
#: whether setup succeeded, how its last call ended and what each call made (module doc)
STATE_FILE = "setup-state.json"
#: held while a setup call runs: one at a time per order
LOCK_FILE = "setup.lock"
#: the exit of a setup call refused because another one of the order is running
EXIT_BUSY = 75
#: a name the agent shell's environment may set (module doc)
SHELL_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
#: names it never sets, whatever setup collected: the ones that steer the shell itself
#: (BASH_ENV and ENV make every later shell source a file; IFS, the option sets and the
#: prompt hooks change how each command is read or what runs around it), the session's
#: own identity (HOME, SHELL, USER, PATH is only ever prefixed)
SHELL_NEVER = frozenset({"BASH_ENV", "ENV", "IFS", "SHELLOPTS", "BASHOPTS", "PS4", "PROMPT_COMMAND",
                         "CDPATH", "GLOBIGNORE", "BASH_XTRACEFD", "POSIXLY_CORRECT", "HISTFILE",
                         "HOME", "SHELL", "USER", "LOGNAME", "PATH"})
#: ... and no name with these prefixes: what SwarmAI and the CLI put in the session's
#: env at spawn (its session id, the backend command, CLAUDE_ENV_FILE), the AWS account
#: SwarmAI's settings give every service, and the dynamic loader's controls
SHELL_NEVER_PREFIXES = ("SWARM_", "SWARMAI_", "CLAUDE_", "ANTHROPIC_", "AWS_", "LD_", "DYLD_")
#: the Hive package's own commands (hive/bin: task-tools and the mise it runs)
PACKAGE_BIN = Path(__file__).resolve().parents[2] / "hive" / "bin"
#: lines of a check's log printed when it fails (the whole log stays in the file)
TAIL_LINES = 40
#: the variable a check finds the commit the task started from in (module doc)
TASK_BASE_ENV = "SWARM_TASK_BASE"
#: in the checks directory: held by the call that runs the check (``_check_locks``)
CHECK_LOCK = "check-{}.lock"
#: held while the check's command runs, not while it waits its turn (``_ran_beside``)
RUNNING_LOCK = "running-{}.lock"
#: the exit of ``run --detach``, ``setup --detach`` and ``wait`` while the call still runs
EXIT_RUNNING = 3
#: how long ``--detach`` and ``wait`` wait for the call by default: under the CLI's
#: default 120 s Bash time limit (a wait only reads: one cut off loses nothing)
DEFAULT_WAIT_S = 100
#: the CPUs one detached check is counted as (``_at_once``): what the heaviest ones take, a
#: test suite with a worker per CPU up to 16
CPUS_PER_CHECK = 16
#: this program's directory (``backend``), where a worker starts (``-m scripts.task_checks``)
BACKEND_DIR = Path(__file__).resolve().parents[1]

_child: Optional[subprocess.Popen] = None


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _workspace() -> Path:
    from core.project_registry import get_swarmws
    return Path(get_swarmws())


def _order(ws: Path, work_id: str) -> dict[str, Any]:
    from core import hive_workspace
    try:
        order = hive_workspace.load(ws, work_id)
    except hive_workspace.WorkError:
        order = None
    if order is None:
        raise SystemExit(f"task_checks: no work order {work_id!r} on this Hive")
    checks = order.get("checks")
    if not isinstance(checks, dict):
        raise SystemExit(f"task_checks: work order {work_id} was sent without checks; run its "
                         "commands as the task text lists them")
    return order


class _BadDir(SystemExit):
    """A directory a line cannot run in (``_dir``): exits the command with its message,
    and is told apart from the SystemExit a stopping signal raises (``_stop_child``)."""


def _dir(ws: Path, order: dict[str, Any], repo: str, cwd: str, base: Optional[str] = None,
         roots: Optional[dict[str, Path]] = None, build: Optional[dict[str, Path]] = None) -> Path:
    """Where a line runs: the order's clone of *repo*, then *cwd* inside it. Both come
    from the order the daemon wrote (core/hive_workspace ``_parse_checks``); this
    checks again that the path stays plain and inside the clone. *base*: the directory
    (relative to the workspace) holding the base clones (``_Base``), whose clone of
    *repo* is used instead. *roots*: the run worktrees ``--run`` names (``_run_roots``,
    already proved to be the order's): the one of *repo*, when there is one, is used
    instead of its clone. *build*: the build dir of each repository that has one where
    the line runs (``_build_roots``, ``_Base``: a link the provider made back to that
    clone or worktree, checked when it was read), used instead of it."""
    from core import hive_workspace
    match = [r for r in order.get("repos") or [] if isinstance(r, dict) and r.get("name") == repo]
    if not match or not isinstance(match[0].get("dir"), str):
        raise _BadDir(f"task_checks: repository {repo!r} is not in work order {order['work_id']}")
    if build and repo in build:
        root = build[repo]
        if not hive_workspace._plain_rel(cwd) or (cwd and not hive_workspace._plain(root, cwd)):
            raise _BadDir(f"task_checks: {cwd} is not a plain directory of {root}")
        d = root / cwd if cwd else root
        if not d.is_dir():
            raise _BadDir(f"task_checks: {d} does not exist")
        return d
    if roots and repo in roots and not base:
        root = roots[repo]
        if not hive_workspace._plain_rel(cwd) or (cwd and not hive_workspace._plain(root, cwd)):
            raise _BadDir(f"task_checks: {cwd} is not a plain directory of {root}")
        d = root / cwd if cwd else root
        if not d.is_dir():
            raise _BadDir(f"task_checks: {d} does not exist")
        return d
    rel = (f"{base}/{repo}" if base else match[0]["dir"]) + (f"/{cwd}" if cwd else "")
    # where it really is: no link on the way but the order's own (core/hive_workspace
    # ``work_path``), so the line runs at a path with no hidden folder when the order
    # lives in the hive-work root
    d = hive_workspace.work_path(ws, rel) if hive_workspace._plain_rel(cwd) else None
    if d is None:
        raise _BadDir(f"task_checks: {rel} is not a plain directory of the work order")
    if not d.is_dir():
        raise _BadDir(f"task_checks: {rel} does not exist")
    return d


def _checks_dir(ws: Path, work_id: str) -> Path:
    """The order's checks directory by its workspace name (the paths recorded are
    relative to the workspace), once the order's directory is its own
    (core/hive_workspace ``order_dir``: a link the Hive did not make is not followed)."""
    from core import hive_workspace
    if hive_workspace.order_dir(ws, work_id) is None:
        raise SystemExit(f"task_checks: the directory of work order {work_id} is not the one the "
                         "Hive prepared (a link on its way); nothing was run")
    d = hive_workspace.checks_dir(ws, work_id)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _load_env(cdir: Path) -> dict[str, Any]:
    try:
        got = json.loads((cdir / ENV_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"path": [], "env": {}}
    path = [p for p in got.get("path") or [] if isinstance(p, str)]
    env = {k: v for k, v in (got.get("env") or {}).items() if isinstance(k, str) and isinstance(v, str)}
    return {"path": path, "env": env}


def _env_for(state: dict[str, Any], extra: Optional[dict[str, str]] = None) -> dict[str, str]:
    env = {**os.environ, **state["env"], **(extra or {})}
    if state["path"]:
        env["PATH"] = os.pathsep.join([*state["path"], env.get("PATH", "")])
    return env


def _root_of(ws: Path, order: dict[str, Any], roots: dict[str, Path], repo: Any) -> Optional[Path]:
    """The checkout of *repo* the checks read: the run's worktree, else the order's clone."""
    from core import hive_workspace
    if repo in roots:
        return roots[repo]
    match = [r for r in order.get("repos") or [] if isinstance(r, dict) and r.get("name") == repo]
    return hive_workspace.work_path(ws, match[0]["dir"]) if match and isinstance(match[0].get("dir"), str) else None


def _task_base(ws: Path, order: dict[str, Any], roots: dict[str, Path], repo: Any) -> Optional[str]:
    """The full commit id the task's change counts from in *repo* (module doc): the order's
    ``base`` of it, else its ``sha``, moved to where the checkout leaves its upstream once
    the task took newer upstream commits in; None when the order names no commit id for
    it."""
    from core import hive_workspace, task_repos
    match = [r for r in order.get("repos") or [] if isinstance(r, dict) and r.get("name") == repo]
    at = (match[0].get("base") or match[0].get("sha")) if match else None
    if not isinstance(at, str) or not hive_workspace._SHA_RE.fullmatch(at):
        return None
    root = _root_of(ws, order, roots, repo)
    if root is None or not root.is_dir():
        return at
    now = task_repos.run_base(str(root), at, match[0].get("ref"), "HEAD",
                              match[0].get("sha") if match[0].get("base") else None)
    # only ever moved forward: a checkout that left the start another way keeps it
    return now if now and task_repos.is_ancestor(str(root), at, now) else at


def _check_env(state: dict[str, Any], base: Optional[str]) -> dict[str, str]:
    """A check's environment: what setup collected, and ``TASK_BASE_ENV`` set to *base*
    (``_task_base`` of its repository) over anything else, or removed when there is none
    (module doc)."""
    env = _env_for(state, {TASK_BASE_ENV: base} if base else None)
    if not base:
        env.pop(TASK_BASE_ENV, None)
    return env


def _read_github_path(f: Path, cwd: Path) -> list[str]:
    try:
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        line = line.strip()
        if line:
            p = Path(line)
            out.append(str(p if p.is_absolute() else (cwd / p)))
    return out


def _read_github_env(f: Path) -> dict[str, str]:
    """``NAME=value`` lines and ``NAME<<DELIM`` blocks, as a GitHub Actions runner reads
    ``$GITHUB_ENV``."""
    try:
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return {}
    out: dict[str, str] = {}
    i = 0
    while i < len(lines):
        line = lines[i]
        if "<<" in line and ("=" not in line or line.index("<<") < line.index("=")):
            name, delim = line.split("<<", 1)
            body = []
            i += 1
            while i < len(lines) and lines[i] != delim:
                body.append(lines[i])
                i += 1
            if name.strip():
                out[name.strip()] = "\n".join(body)
        elif "=" in line:
            name, value = line.split("=", 1)
            if name.strip():
                out[name.strip()] = value
        i += 1
    return out


def _append(f: Path, row: dict[str, Any]) -> None:
    with open(f, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


#: the signals this process handles (``main``), held while a check is ended
HANDLED = (signal.SIGTERM, signal.SIGALRM, signal.SIGHUP, signal.SIGQUIT, signal.SIGINT)
#: rounds of killing before the end gives up on a process that will not die (one in
#: uninterruptible sleep): a hang guard, each round is a few milliseconds
END_ROUNDS = 50
PR_SET_CHILD_SUBREAPER = 36
#: how often a running check's adopted processes that ended are collected
#: (``_reap_adopted``): a killed orphan is a zombie of this process until then
REAP_EVERY_S = 0.5
#: whether this process adopts a check's orphans (``_adopt_orphans`` succeeded)
_adopting = False
#: a hang guard on the process listing where it needs ps (it answers in milliseconds)
PS_WAIT_S = 2


def _adopt_orphans() -> None:
    """On Linux, make this process a child subreaper, so a check's process whose parent
    ends is reparented here and still found by ``_tree``. Elsewhere a no-op."""
    global _adopting
    if not sys.platform.startswith("linux"):
        return
    import ctypes
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) != 0:
            raise OSError(ctypes.get_errno(), "prctl(PR_SET_CHILD_SUBREAPER)")
        _adopting = True
    except (OSError, AttributeError) as exc:
        print(f"task_checks: cannot adopt a check's orphans ({exc}); a process a check "
              "leaves in another group may outlive it", file=sys.stderr)


def _table() -> list[tuple[int, int, str]]:
    """(pid, parent pid, state) of every process: from /proc where there is one, else ps."""
    rows = []
    proc = Path("/proc")
    if (proc / "self" / "stat").exists():
        for d in proc.iterdir():
            if not d.name.isdigit():
                continue
            try:
                stat = (d / "stat").read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue                              # it ended while being read
            # "pid (comm) state ppid ...": comm may hold spaces and parentheses
            rest = stat[stat.rfind(")") + 2:].split()
            if len(rest) >= 2 and rest[1].isdigit():
                rows.append((int(d.name), int(rest[1]), rest[0]))
        return rows
    # ps is a child of this process too: its own row is left out, or every walk finds it
    ps = subprocess.Popen(["ps", "-A", "-o", "pid=,ppid=,stat="], stdout=subprocess.PIPE,  # lifetime: a short system query; starts no children
                          stderr=subprocess.DEVNULL, text=True)
    try:
        out, _ = ps.communicate(timeout=PS_WAIT_S)
    except subprocess.TimeoutExpired:
        ps.kill()
        ps.wait()
        raise OSError("ps did not answer")
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0].isdigit() and parts[1].isdigit() and int(parts[0]) != ps.pid:
            rows.append((int(parts[0]), int(parts[1]), parts[2]))
    return rows


#: this process's descendants from before its first check (``main``): never a check's,
#: so the end leaves them (and what they start) alone, as when a caller runs ``main``
#: in-process
_spare: set[int] = set()


class _held:
    """Hold the signals this process handles until the block ends; one that came
    meanwhile acts then. Off the main thread (no handlers there) a no-op."""

    def __enter__(self):
        self.mask = None
        if threading.current_thread() is threading.main_thread():
            old = signal.pthread_sigmask(signal.SIG_BLOCK, ())
            try:
                signal.pthread_sigmask(signal.SIG_BLOCK, HANDLED)
            except BaseException:
                # a handler that ran inside the call (CPython runs pending ones there,
                # after the new mask is set) raised: put the old mask back, or the
                # signals stay held for good
                signal.pthread_sigmask(signal.SIG_SETMASK, old)
                raise
            self.mask = old

    def __exit__(self, *_exc):
        if self.mask is not None:
            signal.pthread_sigmask(signal.SIG_SETMASK, self.mask)


def _tree() -> list[tuple[int, str]]:
    """(pid, state) of every descendant of this process that the check started:
    ``_spare`` and what is below them are left out (not the check's)."""
    me = os.getpid()
    children: dict[int, list[int]] = {}
    state: dict[int, str] = {}
    for pid, ppid, st in _table():
        children.setdefault(ppid, []).append(pid)
        state[pid] = st
    found: list[int] = []
    todo = list(children.get(me, []))
    while todo:
        pid = todo.pop()
        if pid == me or pid in found or pid in _spare:
            continue
        found.append(pid)
        todo.extend(children.get(pid, []))
    return [(p, state.get(p, "")) for p in found]


def _reap(pids) -> None:
    """Collect the ended ones of *pids* that are this process's children (killed ones,
    and orphans adopted here). Only those: a caller running ``main`` in-process keeps
    the exit status of its own children."""
    for pid in pids:
        try:
            os.waitpid(pid, os.WNOHANG)
        except ChildProcessError:
            pass                                          # not a child here, or reaped


def _reap_adopted(keep: int) -> None:
    """Collect this process's children that ended while a check runs, except *keep* (the
    check itself, whose exit ``Popen.wait`` reads) and ``_spare``: only when this process
    adopts orphans (``_adopting``, run as a command), where every other child is one the
    check left behind. Uncollected, a killed orphan stays a zombie that ``kill(pid, 0)``
    still finds, so a check's own test that a process ended fails only here."""
    # Safe only while nothing else in this process has a child it will wait for: run as
    # a command, task_checks starts no threads and waits for every other subprocess
    # before it returns, so during a check's wait every other child is the check's.
    if not _adopting:
        return
    _reap([pid for pid, state in _own_children()
           if state.startswith("Z") and pid != keep and pid not in _spare])


def _own_children() -> list[tuple[int, str]]:
    """(pid, state) of this process's direct children: from ``/proc/self/task/*/children``
    (no scan of every process), else from the whole process table; empty when neither
    can be read (the end collects them)."""
    pids: set[int] = set()
    try:
        for task in Path("/proc/self/task").iterdir():
            pids.update(int(p) for p in (task / "children").read_text().split())
    except (OSError, ValueError):
        me = os.getpid()
        try:
            return [(pid, state) for pid, parent, state in _table() if parent == me]
        except OSError:
            return []
    out = []
    for pid in pids:
        try:
            stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue                                  # collected meanwhile
        rest = stat[stat.rfind(")") + 2:].split()
        if rest:
            out.append((pid, rest[0]))
    return out


def _end_group(child: Optional[subprocess.Popen]) -> None:
    """End the check with everything it started: its own process group, and every
    descendant of this process, whatever group it moved to (module doc). Never this
    process or its group, which is the caller's. A process already gone is fine."""
    with _held():
        group = child.pid if child is not None else None
        for _ in range(END_ROUNDS):
            try:
                tree = _tree()
            except OSError as exc:                     # no process table (no ps)
                print(f"task_checks: cannot list processes ({exc}); ending only the "
                      "check's group", file=sys.stderr)
                tree = []
            if group is not None:
                # in the round the tree was read in, while the group surely has members
                # (its pgid cannot have been handed out again yet)
                try:
                    os.killpg(group, signal.SIGKILL)
                except OSError:
                    pass
                group = None
            live = [p for p, st in tree if not st.startswith("Z")]
            for pid in live:                           # parents first: none forks after
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
            _reap([p for p, _ in tree])
            if not live:
                break
            time.sleep(0.01)


def _stop_child(signum, _frame) -> None:
    """A cap that ends this process (SIGALRM from ``perl -e 'alarm N'``, SIGTERM, an
    interrupt) ends the check with everything it started, so nothing keeps running
    unrecorded."""
    _end_group(_child)
    raise SystemExit(128 + signum)


def _run_one(command: str, cwd: Path, env: dict[str, str], log: Path) -> int:
    global _child
    # the directory as given, not its resolved path: a build dir is a link whose own path
    # is where a build system looks for its workspace, as after ``cd <build dir>``
    env = {**env, "PWD": str(cwd)}
    with open(log, "wb") as out:
        # a group of its own (core/process_group): ending it ends the check's whole tree
        # and nothing else; every exit path below ends it (_end_group)
        from core.process_group import NEW_GROUP
        _child = subprocess.Popen(["bash", "-e", "-c", command], cwd=str(cwd), env=env,
                                  stdout=out, stderr=subprocess.STDOUT, **NEW_GROUP)
        child = _child
        try:
            while True:
                try:
                    code = child.wait(timeout=REAP_EVERY_S)
                    break
                except subprocess.TimeoutExpired:
                    _reap_adopted(child.pid)    # what the check left that ended, as it ends
        except BaseException:
            _end_group(child)               # an interrupt or error while waiting: no orphan
            raise
        finally:
            _child = None
        _end_group(child)                   # what the check left in the background ends with it
        return code


def _tail(log: Path) -> str:
    try:
        return "\n".join(log.read_text(encoding="utf-8", errors="replace").splitlines()[-TAIL_LINES:])
    except OSError:
        return ""


def _setup_lines(ws: Path, order: dict[str, Any], files: Path, prefix: str,
                 base: Optional[str] = None, recorded: bool = True,
                 on_line=None, build: Optional[dict[str, Path]] = None) -> tuple[int, int, dict[str, Any]]:
    """Run the order's setup lines in order, each in its directory (of the base clones
    when *base* is given, ``_dir``), and stop at the first that fails: (its exit or 0,
    its line number or 0, the PATH and environment collected). Each line's
    ``$GITHUB_PATH`` / ``$GITHUB_ENV`` files and log are ``<prefix><n>.*`` in *files*.
    *recorded*: write each line to ``SETUP_FILE`` (the task's own setup, never the
    base's). *on_line*: called with the state after each line that passes. *build*: the
    build dirs the lines of their repositories run in (``_dir``)."""
    state = {"path": [str(PACKAGE_BIN)] if PACKAGE_BIN.is_dir() else [], "env": {}}
    for n, item in enumerate(order["checks"].get("setup") or [], 1):
        cwd = _dir(ws, order, item["repo"], item.get("cwd") or "", base, build=build)
        gh_path, gh_env = files / f"{prefix}{n}.path", files / f"{prefix}{n}.env"
        gh_path.write_text("")
        gh_env.write_text("")
        log = files / f"{prefix}{n}.log"
        started = _now()
        code = _run_one(item["command"], cwd,
                        _env_for(state, {"GITHUB_PATH": str(gh_path), "GITHUB_ENV": str(gh_env)}), log)
        if recorded:
            _append(files / SETUP_FILE, {"line": n, "exit": code, "started_at": started, "ended_at": _now(),
                                         "log": str(log.relative_to(ws))})
        if code != 0:
            return code, n, state
        state["path"] = [*reversed(_read_github_path(gh_path, cwd)), *state["path"]]
        state["env"].update(_read_github_env(gh_env))
        if on_line is not None:
            on_line(state)
        print(f"{'base ' if base else ''}setup line {n}: ok")
    return 0, 0, state


def _write_whole(f: Path, text: str) -> None:
    """Replace *f* with *text* in one step: a reader sees the old file or the new one."""
    tmp = f.parent / f".{f.name}.{os.getpid()}.{time.monotonic_ns()}.tmp"
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, f)
    finally:
        tmp.unlink(missing_ok=True)


def _quote(text: str) -> str:
    """*text* as one single-quoted shell word: the shell reads it as literal text."""
    return "'" + text.replace("'", "'\\''") + "'"


def agent_env(state: dict[str, Any]) -> tuple[str, list[str]]:
    """``agent-env.sh`` for *state* (module doc) and the names it leaves out. Each
    variable's export is on its own line and cannot stop the ones after it (a name the
    shell holds read-only fails quietly)."""
    lines = ["# scripts/task_checks setup: what it collected, for this task's Bash commands"]
    left_out = []
    for name, value in state["env"].items():
        if (not SHELL_NAME_RE.fullmatch(name) or name in SHELL_NEVER
                or name.startswith(SHELL_NEVER_PREFIXES) or "\x00" in value):
            left_out.append(name)
            continue
        lines.append(f"export {name}={_quote(value)} 2>/dev/null || :")
    path = [p for p in state["path"] if "\x00" not in p]
    if path:
        lines.append(f'export PATH={_quote(os.pathsep.join(path))}"${{PATH:+{os.pathsep}$PATH}}"')
    return "\n".join(lines) + "\n", left_out


def _write_env(cdir: Path, state: dict[str, Any]) -> list[str]:
    """Write ``agent-env.sh`` and ``env.json`` from *state*; the names left out of the
    first."""
    from core import hive_workspace
    text, left_out = agent_env(state)
    _write_whole(cdir / hive_workspace.AGENT_ENV_FILE, text)
    _write_whole(cdir / ENV_FILE, json.dumps({"path": state["path"], "env": state["env"]}))
    return left_out


def _load_state(cdir: Path) -> dict[str, Any]:
    try:
        got = json.loads((cdir / STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


@contextlib.contextmanager
def _setup_lock(cdir: Path, shared: bool = False):
    """True while this call holds the order's setup lock, False when another one does.
    Setup holds it alone; each ``run`` holds it *shared* (several runs at once, never a
    run while setup runs, which would read half of what setup collects, nor a setup,
    which may remove what a running check uses, while a check runs)."""
    try:
        import fcntl
    except ImportError:                     # no flock (not a Hive): no lock
        yield True
        return
    fd = os.open(str(cdir / LOCK_FILE), os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        try:
            fcntl.flock(fd, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True
    finally:
        os.close(fd)                        # closing the file ends the lock


def _setup_roots(ws: Path, order: dict[str, Any]) -> dict[str, Path]:
    """The clone of each repository a setup line runs in."""
    from core import hive_workspace
    names = {item.get("repo") for item in order["checks"].get("setup") or []}
    out = {}
    for r in order.get("repos") or []:
        clone = hive_workspace.work_path(ws, r["dir"]) \
            if isinstance(r, dict) and r.get("name") in names and isinstance(r.get("dir"), str) else None
        if clone is not None and clone.is_dir():
            out[r["name"]] = clone
    return out


def _untracked(root: Path, ignored_only: bool = False) -> Optional[set[str]]:
    """The untracked and ignored paths of the clone *root* as ``git status`` lists them
    (a directory holding nothing tracked is one entry), relative to it; only the ignored
    ones with *ignored_only*; None when git cannot say."""
    from core import hive_workspace
    p = hive_workspace._git(root, "status", "--porcelain=v1", "-z", "--ignored", "--untracked-files=normal")
    if not hive_workspace._ok(p):
        return None
    fields = p.stdout.split(b"\0")
    out: set[str] = set()
    i = 0
    while i < len(fields):
        f = fields[i]
        i += 1
        if len(f) < 4:
            continue
        xy = f[:2]
        if xy[:1] in (b"R", b"C"):
            i += 1                          # a rename's source path follows as a field of its own
        if xy == b"!!" or (xy == b"??" and not ignored_only):
            out.add(f[3:].decode("utf-8", "surrogateescape").rstrip("/"))
    return out


def _remove_made(root: Path, rel: str) -> bool:
    """Remove *rel* inside the clone *root*: never a path with a link on its way (a link
    itself is removed, not followed), never outside the clone. True when it is gone."""
    from core import hive_workspace
    if not rel or not hive_workspace._plain_rel(rel):
        return False
    parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
    if parent and not hive_workspace._plain(root, parent):
        return False
    p = root / rel
    try:
        if p.is_symlink() or p.is_file():
            p.unlink()
        elif p.is_dir():
            shutil.rmtree(p)
    except OSError:
        return False
    return not (p.exists() or p.is_symlink())


def _clean(roots: dict[str, Path], made: dict[str, Any]) -> tuple[list[str], dict[str, list[str]]]:
    """Remove what earlier setup calls made (``made``: repository -> paths) and is still
    untracked or ignored: (what was removed, what is left of ``made``)."""
    removed: list[str] = []
    left: dict[str, list[str]] = {}
    for name, rels in made.items():
        root = roots.get(name)
        rels = [r for r in rels if isinstance(r, str)] if isinstance(rels, list) else []
        if root is None:
            continue
        now = _untracked(root)
        for rel in rels:
            if now is not None and rel in now and _remove_made(root, rel):
                removed.append(f"{name}/{rel}")
            elif (root / rel).exists() or (root / rel).is_symlink():
                left.setdefault(name, []).append(rel)
    return removed, left


def _task_repos(ws: Path, order: dict[str, Any], base_root: Optional[Path] = None) -> list[dict[str, Any]]:
    """``{"name", "worktree", "contract"}`` of each repository of the order: its clone
    (in *base_root* for the base clones, ``_Base``) with the contract the work order
    carries for it (core/build_workspace ``ensure_task``)."""
    from core import hive_workspace
    out = []
    for r in order.get("repos") or []:
        if not isinstance(r, dict) or not isinstance(r.get("name"), str) or not isinstance(r.get("dir"), str):
            continue
        if base_root is not None:
            wt = base_root / r["name"]
        elif hive_workspace.work_path(ws, r["dir"]) is not None:
            wt = hive_workspace.work_path(ws, r["dir"])
        else:
            continue
        out.append({"name": r["name"], "worktree": wt, "contract": r.get("contract")})
    return out


#: why a repository a provider builds has no build dir when nothing says more
NO_BUILD_DIR = "no build directory was made for it"


def _build_dirs_of(result: Path, owner: str, repos: list[dict[str, Any]]
                   ) -> tuple[dict[str, Path], dict[str, str], list[str]]:
    """(build dir, reason it has none) of each of *repos* a provider builds
    (core/build_workspace ``task_matched``), and the providers called: read from
    *result*, after one ``ensure_task`` of *owner* when one of them has no valid build
    dir recorded there. A repository no provider builds is in neither."""
    from core import build_workspace as bw
    matched = bw.task_matched(repos)
    if not matched:
        return {}, {}, []
    wanted = [r for r in repos if r["name"] in matched]
    clones = {r["name"]: r["worktree"] for r in wanted}
    rows = bw.read_build_dirs(result, clones)
    note, profiles = "", []
    if any("build_dir" not in rows.get(n, {}) for n in matched):
        try:
            got = bw.ensure_task(owner=owner, repos=wanted, result=result)
            profiles = list(got.get("profiles") or [])
            note = got.get("note") or "" if got.get("busy") else ""
        except Exception as exc:  # noqa: BLE001 — no build dir: the reason says why
            note = bw.clean_line(f"the provider could not be run: {type(exc).__name__}: {exc}")
        rows = bw.read_build_dirs(result, clones)
    build = {n: Path(rows[n]["build_dir"]) for n in matched if "build_dir" in rows.get(n, {})}
    missing = {n: (rows.get(n) or {}).get("reason") or note or NO_BUILD_DIR
               for n in matched if n not in build}
    return build, missing, profiles


def _build_roots(ws: Path, order: dict[str, Any], cdir: Path) -> tuple[dict[str, Path], dict[str, str]]:
    """The build dirs of the order's clones (owner ``t-<work id>``, recorded in the checks
    directory's ``build-dirs.json``), made now when one is missing; and the reason of each
    repository a provider builds that has none."""
    from core import build_workspace as bw
    build, missing, _ = _build_dirs_of(cdir / bw.RESULT_FILE, bw.task_owner(order["work_id"]),
                                       _task_repos(ws, order))
    return build, missing


def _run_build_roots(ws: Path, order: dict[str, Any], roots: dict[str, Path], run_id: str
                     ) -> tuple[dict[str, Path], dict[str, str]]:
    """``--run``: the build dirs of the run's worktrees in *roots* that a provider builds
    (core/build_workspace ``run_build_dirs`` of the run, after its ``ensure_engine`` when
    one is missing), and the reason of each such worktree that has none."""
    from core import build_workspace as bw
    repos = [r for r in _task_repos(ws, order) if r["name"] in roots]
    matched = bw.task_matched(repos)
    if not matched:
        return {}, {}
    try:
        engine = _run_engine(ws, run_id)
        rows = bw.run_build_dirs(engine)
        if any("build_dir" not in rows.get(n, {}) for n in matched):
            bw.ensure_engine(engine)
            rows = bw.run_build_dirs(engine)
    except Exception as exc:  # noqa: BLE001 — no build dir: the reason says why
        why = bw.clean_line(f"the run's build directories could not be read: {type(exc).__name__}: {exc}")
        return {}, {n: why for n in matched}
    build = {n: Path(rows[n]["build_dir"]) for n in matched if "build_dir" in rows.get(n, {})}
    return build, {n: (rows.get(n) or {}).get("reason") or NO_BUILD_DIR for n in matched if n not in build}


def _run_engine(ws: Path, run_id: str) -> Any:
    """The pipeline run *run_id* of this workspace (its project read from where it is)."""
    from config import get_app_data_dir
    from core.run_protocol.engine import RunEngine, find_run_dir
    project = find_run_dir(ws, run_id).parents[2].name
    return RunEngine.load(data_dir=get_app_data_dir(), workspace=ws, project=project, run_id=run_id)


def setup(work_id: str, again: bool = False) -> int:
    ws = _workspace()
    order = _order(ws, work_id)
    cdir = _checks_dir(ws, work_id)
    with _setup_lock(cdir) as mine:
        if not mine:
            print(f"task_checks: another setup, or a check, of work order {work_id} is running "
                  "(a detached one: `task_checks wait`); nothing was run")
            return EXIT_BUSY
        return _setup(ws, order, cdir, work_id, again)


def _earlier_state(cdir: Path, order: dict[str, Any]) -> dict[str, Any]:
    """The state of an order whose setup ran before ``STATE_FILE`` existed: succeeded
    when its last ``SETUP_FILE`` row is the last line, passed (a call stops at the first
    line that fails) and ``env.json`` is there; else none."""
    n = len(order["checks"].get("setup") or [])
    try:
        rows = (cdir / SETUP_FILE).read_text(encoding="utf-8").splitlines()
        last = json.loads(rows[-1]) if rows else {}
    except (OSError, ValueError):
        return {}
    if n and isinstance(last, dict) and last.get("line") == n and last.get("exit") == 0 \
            and (cdir / ENV_FILE).is_file():
        return {"succeeded": True, "last": "ok", "made": {}}
    return {}


def _cut_off(roots: dict[str, Path], st: dict[str, Any], made: dict[str, list[str]]) -> None:
    """A call that was cut off before it could record what it made (SIGKILL, a reboot:
    ``last`` still ``running``): add to *made* the ignored paths that are new since its
    start (its saved ``before``), such as the ``.venv`` a line was making. Only ignored
    ones: an untracked file made since then may be the agent's own work."""
    before = st.get("before") if isinstance(st.get("before"), dict) else {}
    for name, root in roots.items():
        was = before.get(name)
        if not isinstance(was, list):
            continue
        now = _untracked(root, ignored_only=True)
        if now is None:
            continue
        new = now - set(x for x in was if isinstance(x, str))
        if new:
            made[name] = sorted(set(made.get(name, [])) | new)


def _setup(ws: Path, order: dict[str, Any], cdir: Path, work_id: str, again: bool) -> int:
    st = _load_state(cdir) or _earlier_state(cdir, order)
    if not again and st.get("succeeded") is True and st.get("last") == "ok":
        print(f"setup already ran and succeeded ({st.get('ended_at') or 'earlier'}); nothing was run "
              "again. The checks and this task's Bash commands keep its environment. To run its "
              f"lines again from a clean state of what setup made: setup {work_id} --again")
        return 0
    roots = _setup_roots(ws, order)
    earlier = dict(st.get("made")) if isinstance(st.get("made"), dict) else {}
    recovered: dict[str, list[str]] = {}
    if st.get("last") == "running":
        _cut_off(roots, st, recovered)
        for name, rels in recovered.items():
            earlier[name] = sorted(set(earlier.get(name, [])) | set(rels))
    removed, made = _clean(roots, earlier)
    if removed:
        print("removed what an earlier setup made: " + ", ".join(removed))
    if recovered:
        print("the earlier setup was cut off before it recorded what it made: the ignored paths "
              "new since it started were counted as its own ("
              + ", ".join(f"{n}/{r}" for n, rels in recovered.items() for r in rels) + ")")
    # the build dirs first: setup's lines of a repository a provider builds run there
    build, missing = _build_roots(ws, order, cdir)
    for name, d in sorted(build.items()):
        print(f"build directory of {name}: {d} (its setup lines and checks run there; build "
              "and test by hand there too)")
    for name, why in sorted(missing.items()):
        print(f"no build directory for {name}: {why}; its setup lines run in its clone, and its "
              "checks are not run")
    before = {name: _untracked(root) for name, root in roots.items()}
    succeeded = st.get("succeeded") is True
    # what was there before it, kept while it runs: a call cut off can still be cleaned
    _write_whole(cdir / STATE_FILE, json.dumps({
        **st, "succeeded": succeeded, "last": "running", "started_at": _now(), "made": made,
        "before": {name: sorted(got) for name, got in before.items() if got is not None}}))
    left_out: list[str] = []

    def save(state: dict[str, Any]) -> None:
        left_out[:] = _write_env(cdir, state)

    ok = False
    code, n = 1, 0
    try:
        # a successful setup's environment is never replaced by a call that fails
        code, n, state = _setup_lines(ws, order, cdir, "setup-", on_line=None if succeeded else save,
                                      build=build)
        if code == 0:
            if not order["checks"].get("setup"):
                print("no setup lines")
            save(state)
            ok = True
            linked = _link_into_runs(ws, order)
            if linked:
                print("linked what setup installed into the pipeline run's worktree: " + ", ".join(linked))
    finally:
        for name, root in roots.items():
            after = _untracked(root)
            if after is None or before.get(name) is None:
                print(f"task_checks: what setup made in {name} is not known (git status failed); "
                      "setup --again will not remove it")
                continue
            new = sorted((after - before[name]) | set(made.get(name, [])))
            if new:
                made[name] = new
        _write_whole(cdir / STATE_FILE, json.dumps({
            **{k: v for k, v in st.items() if k != "before"}, "succeeded": succeeded or ok,
            "last": "ok" if ok else "failed", "ended_at": _now(), "made": made}))
    if left_out:
        print("set for the checks but not in this task's Bash commands (not a shell variable "
              "name, one that steers the shell or the loader, one this session sets itself, or a "
              "value holding a NUL byte): "
              + ", ".join(json.dumps(x) for x in left_out))
    if not ok:
        log = cdir / f"setup-{n}.log"
        print(f"setup line {n} exited {code} (log {log.relative_to(ws)}):\n{_tail(log)}")
        if succeeded:
            print("the environment of the earlier successful setup is kept, for the checks and "
                  "this task's Bash commands; what it names may be gone, as this call removed "
                  f"what setup made first. Fix the cause and run setup {work_id} --again")
        return code
    return 0


#: the prefix of the directory a ``run`` call keeps its base clones in (``_Base``),
#: inside the checks directory: one of its own per call, so calls run at the same time
#: never remove or reuse each other's
BASE_DIR = "base-"


class _Base:
    """The base a failed check is run on once more: a clone of each repository of the
    order at the commit the task's change counts from (``_task_base``;
    core/hive_workspace ``base_clone``), with the order's own setup lines run there, as on the task's clones
    (the base's own lockfiles; nothing borrowed from the change's setup, whose output
    lives in the change's clones). Made at the first failed check of a ``run`` call,
    used for every failed check of that call, removed when the call ends (``remove``).
    When it cannot be made, ``error`` says why and no check runs on it."""

    def __init__(self, ws: Path, order: dict[str, Any], cdir: Path,
                 roots: Optional[dict[str, Path]] = None) -> None:
        self.ws, self.order, self.cdir, self.roots = ws, order, cdir, roots or {}
        self.root: Optional[Path] = None
        self.rel = ""
        self.made = False
        self.error: Optional[str] = None
        self.state: dict[str, Any] = {"path": [], "env": {}}
        # the base clones' own build dirs (owner ``t-<work id>-b<n>``), when a provider
        # builds one of the repositories; ``missing``: why one it builds has none
        self.build: dict[str, Path] = {}
        self.missing: dict[str, str] = {}
        self.owner: Optional[str] = None
        self.profiles: list[str] = []
        self.result: Optional[Path] = None

    def _make(self) -> None:
        import tempfile
        from core import hive_workspace
        self.made = True
        # this call's own (a call stopped by SIGKILL leaves one: the release removes it)
        self.root = Path(tempfile.mkdtemp(prefix=BASE_DIR, dir=self.cdir))
        self.rel = str(self.root.relative_to(self.ws))
        # inside the order's own directory: in the hive-work root when the order lives
        # there, so the base clones have no hidden folder on their real path either and a
        # tool that skips one fails on the base exactly when it fails on the change
        if hive_workspace.work_path(self.ws, self.rel) is None:
            raise _NoBase("the base directory is not a plain directory of the work order")
        for r in self.order.get("repos") or []:
            name = r.get("name") if isinstance(r, dict) else None
            try:
                hive_workspace.base_clone(self.ws, self.order, name, self.root / str(name),
                                          _task_base(self.ws, self.order, self.roots, name))
            except hive_workspace.WorkError as exc:
                raise _NoBase(f"{name}: {exc}") from None
        self._build()
        # its files beside the checks' own (``base-<call>-setup-<n>.log``), kept after the
        # clones go; named by this call's directory, as another call may make its base now
        own = f"{self.root.name}-setup-"
        code, n, self.state = _setup_lines(self.ws, self.order, self.cdir, own, base=self.rel,
                                           recorded=False, build=self.build)
        if code != 0:
            raise _NoBase(f"setup line {n} exited {code} on the base (log "
                          f"{(self.cdir / f'{own}{n}.log').relative_to(self.ws)})")

    def _build(self) -> None:
        """The base clones' build dirs: their own owner, so the base never shares the
        task's workspace (its links point at the task's clones)."""
        from core import build_workspace as bw
        repos = _task_repos(self.ws, self.order, base_root=self.root)
        if not bw.task_matched(repos):
            return
        global _BASES
        _BASES += 1
        self.owner = bw.task_owner(self.order["work_id"], os.getpid() * 1000 + _BASES)
        self.result = self.cdir / f"{self.root.name}.{bw.RESULT_FILE}"
        self.build, self.missing, self.profiles = _build_dirs_of(self.result, self.owner, repos)

    def run(self, item: dict[str, Any], cid: str) -> dict[str, Any]:
        """``{"base_exit", "base_log"}`` of *item* run on the base, or ``{"base_error"}``."""
        try:
            if not self.made:
                try:
                    self._make()
                except _BadDir as exc:                    # a setup line's directory the base lacks
                    raise _NoBase(str(exc)) from None
            if self.error:
                raise _NoBase(self.error)
            if item["repo"] in self.missing:          # this check's repository only
                return {"base_error": f"no build directory on the base for {item['repo']}: "
                                      f"{self.missing[item['repo']]}"}
            try:
                cwd = _dir(self.ws, self.order, item["repo"], item.get("cwd") or "", self.rel,
                           build=self.build)
            except _BadDir as exc:
                return {"base_error": str(exc)}       # this check's directory only
            log = self.cdir / f"{cid}.base.log"
            at = _task_base(self.ws, self.order, self.roots, item["repo"])
            code = _run_one(item["command"], cwd, _check_env(self.state, at), log)
            return {"base_exit": code, "base_log": str(log.relative_to(self.ws))}
        except OSError as exc:              # a directory or clone the file system refused
            self.error = f"the base could not be made ({type(exc).__name__})"
            return {"base_error": self.error}
        except _NoBase as exc:
            self.error = str(exc)
            return {"base_error": self.error}

    def remove(self) -> None:
        """The base's build workspace first (its links point into the clones), then the
        clones. A workspace that could not be removed is left to the daemon's sweep, which
        removes it once the order is gone (core/build_workspace ``reconcile``)."""
        if self.owner is not None:
            from core import build_workspace as bw
            why = bw.remove_owner(self.owner, self.profiles or None)
            if why:
                print(f"task_checks: the base's build workspace {self.owner} was not removed ({why}); "
                      "the sweep removes it once the work order is gone", file=sys.stderr)
            self.owner = None
        if self.result is not None:
            self.result.unlink(missing_ok=True)
        if self.root is not None:
            shutil.rmtree(self.root, ignore_errors=True)


#: base build owners this process made (``_Base._build``): with the pid, each one's own
_BASES = 0


class _NoBase(Exception):
    """The base cannot be made (``_Base``)."""


class _BadRun(Exception):
    """``--run`` names no worktree of the order's own (``_run_roots``)."""


def _run_roots(ws: Path, order: dict[str, Any], run_id: str) -> dict[str, Path]:
    """The worktree of each repository of the order that the pipeline run *run_id* has:
    the run must be one of the order's own (its id is derived from the work id, as the
    Host counts them: core/swarm_out ``pipeline_run_ids``), its worktree's path is
    derived from the run id (core/run_worktree ``wt_path``, never a path from the
    caller), and git must list that path as a linked worktree of the order's clone of
    the repository, with no link on the way. _BadRun when any of that fails, or the run
    has no worktree of any repository of the order."""
    from core import hive_workspace, run_worktree
    from core.swarm_out import pipeline_run_ids
    wid = order["work_id"]
    if run_id not in pipeline_run_ids(wid):
        raise _BadRun(f"task_checks: {run_id!r} is not a pipeline run of work order {wid}; nothing was run")
    roots: dict[str, Path] = {}
    for r in order.get("repos") or []:
        name = r.get("name") if isinstance(r, dict) else None
        if not isinstance(name, str) or not isinstance(r.get("dir"), str):
            continue
        try:
            path = run_worktree.wt_path(run_id, name)
        except run_worktree.WorktreeError as exc:
            raise _BadRun(f"task_checks: {exc.message}; nothing was run") from None
        if not os.path.lexists(path):
            continue                            # a repository this run does not change
        clone = hive_workspace.work_path(ws, r["dir"])
        if clone is None or not _is_run_worktree(ws, r["dir"], path):
            raise _BadRun(f"task_checks: {path} is not run {run_id}'s worktree of {name} (a linked "
                          "worktree of the work order's clone); nothing was run")
        _link_deps(clone, path)
        roots[name] = path
    if not roots:
        raise _BadRun(f"task_checks: run {run_id} has no worktree of work order {wid}'s repositories; "
                      "nothing was run")
    return roots


def _is_run_worktree(ws: Path, rel: str, path: Path) -> bool:
    """*path* (core/run_worktree ``wt_path``) is a linked worktree of the order's clone at
    *rel* (where it really is, core/hive_workspace ``work_path``), with no link on the way."""
    from core import hive_workspace, run_worktree
    clone = hive_workspace.work_path(ws, rel)
    return bool(clone is not None and clone.is_dir() and run_worktree._no_symlinks(path)
                and os.path.realpath(path) == str(path) and path.is_dir()
                and run_worktree.is_listed(clone, path) is True)


def _link_deps(clone: Path, path: Path) -> list[str]:
    """The dependency dirs the repository declares for a run worktree (``.swarmai/
    pipeline.toml`` ``[worktree] link``, core/run_worktree ``_link_dependencies``) made in
    *path* now when it lacks them. A dispatched pipeline task's run worktree is made when
    its session starts, before setup installs those dirs in the clone, and the worktree
    links only what the clone has when it is made: without this, its tests and checks run
    with no installed dependencies. One already there is left as it is."""
    from core import run_worktree
    try:
        return run_worktree._link_dependencies(clone, path)
    except Exception as exc:  # noqa: BLE001 — no link: the check then fails visibly, saying why
        print(f"task_checks: the dependency links of {path} were not made ({type(exc).__name__})",
              file=sys.stderr)
        return []


def _link_into_runs(ws: Path, order: dict[str, Any]) -> list[str]:
    """``_link_deps`` for every pipeline run worktree of the order that exists now (its
    runs' ids come from the work id: core/swarm_out ``pipeline_run_ids``), after setup
    installed the dirs; the ``<run>/<repo>/<dir>`` linked."""
    from core import hive_workspace, run_worktree
    from core.swarm_out import pipeline_run_ids
    out: list[str] = []
    for rid in sorted(pipeline_run_ids(order["work_id"])):
        for r in order.get("repos") or []:
            name = r.get("name") if isinstance(r, dict) else None
            if not isinstance(name, str) or not isinstance(r.get("dir"), str):
                continue
            try:
                path = run_worktree.wt_path(rid, name)
            except run_worktree.WorktreeError:
                continue
            if os.path.lexists(path) and _is_run_worktree(ws, r["dir"], path):
                out += [f"{rid}/{name}/{rel}" for rel in _link_deps(hive_workspace.work_path(ws, r["dir"]), path)]
    return out


#: the pipeline runs' reserved directory (core/run_worktree ``deliverable_prefix``; a
#: landing before 2026-12-15 put its REPORT there): never code, so never part of a code
#: tree (``_code_tree``)
DELIVERABLES = ".aidlc/deliverables"
_TREE_RE = re.compile(r"[0-9a-f]{40,64}")


def _code_tree(root: Path) -> Optional[str]:
    """The code of the checkout *root* as one git tree id: its files on disk as git sees
    them (a private copy of its index, then ``add -A``: every tracked file as it is now,
    deletions, and every untracked file that is not ignored), without ``DELIVERABLES``.
    So a run's worktree and the clone its change landed in give the same id exactly
    when their files are the same; what setup installed (ignored: a venv, node_modules)
    does not count, a new file nobody added to git does. None when git cannot say."""
    import tempfile
    from core import hive_workspace
    p = hive_workspace._git(root, "rev-parse", "--git-path", "index")
    if not hive_workspace._ok(p):
        return None
    real = Path(p.stdout.decode("utf-8", "surrogateescape").strip())
    real = real if real.is_absolute() else root / real
    fd, index = tempfile.mkstemp(prefix="task-checks-index-")
    os.close(fd)
    env = {"GIT_INDEX_FILE": index}
    try:
        if real.is_file():
            # copy2: the index's own mtime is kept, which git compares with each entry's
            # to tell a file edited in the instant the index was written
            shutil.copy2(real, index)
            steps: list[tuple[str, ...]] = []
        else:
            os.unlink(index)                    # git makes a valid one; an empty file is not
            steps = [("read-tree", "HEAD")]
        # no pathspec: "." errors on an index with no tracked file (an empty base)
        steps += [("add", "-A"), ("rm", "-r", "-q", "--cached", "--ignore-unmatch", "--", DELIVERABLES),
                  ("write-tree",)]
        for args in steps:
            p = hive_workspace._git(root, *args, env=env)
            if not hive_workspace._ok(p):
                return None
        tree = p.stdout.decode("utf-8", "replace").strip()
        return tree if _TREE_RE.fullmatch(tree) else None
    except OSError:
        return None
    finally:
        with contextlib.suppress(OSError):
            os.unlink(index)


def _trees(ws: Path, order: dict[str, Any], roots: dict[str, Path]) -> Optional[dict[str, str]]:
    """The code tree (``_code_tree``) of every repository of the order, where a check
    run now would find it: the run worktree in *roots*, else the order's clone. None
    when one of them cannot be read (the check then runs, and its line can never be
    reused)."""
    from core import hive_workspace
    out: dict[str, str] = {}
    for r in order.get("repos") or []:
        name = r.get("name") if isinstance(r, dict) else None
        if not isinstance(name, str) or not isinstance(r.get("dir"), str):
            return None
        root = roots.get(name) or hive_workspace.work_path(ws, r["dir"])
        if root is None:
            return None
        tree = _code_tree(root) if root.is_dir() else None
        if tree is None:
            return None
        out[name] = tree
    return out or None


def _command_sha(item: dict[str, Any]) -> str:
    """What the check is, as the order declares it: its repository, directory and command."""
    import hashlib
    text = json.dumps([item.get("repo"), item.get("cwd") or "", item.get("command")])
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _env_sha(state: dict[str, Any]) -> str:
    """What setup collected for the checks (``env.json``: PATH entries and variables)."""
    import hashlib
    text = json.dumps({"path": state["path"], "env": state["env"]}, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _bases(ws: Path, order: dict[str, Any], roots: dict[str, Path]) -> dict[str, Optional[str]]:
    """The commit the task's change counts from in each repository (``_task_base``)."""
    return {r["name"]: _task_base(ws, order, roots, r["name"]) for r in order.get("repos") or []
            if isinstance(r, dict) and isinstance(r.get("name"), str)}


def _head(root: Optional[Path]) -> Optional[str]:
    """The commit the checkout *root* is on, or None when it has work not committed: a check
    run there did not run on that commit."""
    from core import hive_workspace, task_repos
    if root is None:
        return None
    p = hive_workspace._git(root, "status", "--porcelain")
    return task_repos._sha(str(root), "rev-parse", "HEAD") if hive_workspace._ok(p) and not p.stdout.strip() else None


def _carried(ws: Path, order: dict[str, Any], roots: dict[str, Path], last: dict[str, Any],
             trees: Optional[dict[str, str]], bases: dict[str, Optional[str]],
             code_of: dict[str, Any]) -> Optional[dict[str, Any]]:
    """``{"commit", "came"}`` when the check's *last* line is a pass that stands on the code as
    it is now: in every repository whose code differs, the same change on a newer base
    (core/task_upstream ``carried``). ``came`` counts from
    the run that really happened, over all the order's repositories. None: the check runs, as
    it does when the task has changed nothing yet: then there is no change that passed."""
    from core import task_upstream
    was, on = last.get("trees"), last.get("counts_from")
    if (not _passed(last, code_of) or trees is None or not isinstance(was, dict) or not isinstance(on, dict)
            or set(was) != set(trees)):
        return None
    came, mine = 0, False
    for name, tree in trees.items():
        root = _root_of(ws, order, roots, name)
        # DELIVERABLES are in no code tree: a base that tracks them is no change of the task
        mine = mine or bool(root and bases.get(name) and any(
            not p.startswith(DELIVERABLES + "/") for p in task_upstream.changed(root, bases[name], tree) or ()))
        if was[name] == tree and on.get(name) == bases.get(name):
            continue
        n = task_upstream.carried(root, (on.get(name), was[name]), (bases.get(name), tree)) if root else None
        if n is None:
            return None
        came += n
    if not came or not mine:
        return None
    before = last["carried"]["came"] if isinstance(last.get("carried"), dict) else 0
    return {"commit": last.get("commit"), "came": before + came}


def _passed(last: dict[str, Any], code_of: dict[str, Any]) -> bool:
    """The record line *last* is a pass (exit 0) of this command with what setup collected."""
    code = last.get("exit")
    return (isinstance(code, int) and not isinstance(code, bool) and code == 0
            and last.get("command_sha") == code_of["command_sha"] and last.get("env_sha") == code_of["env_sha"])


def _reusable(last: Optional[dict[str, Any]], trees: Optional[dict[str, str]],
              code_of: dict[str, Any]) -> bool:
    """A check's last record line is a pass on these very trees, with this command and
    what setup collected: an end line whose exit is 0, with the same ``trees``,
    ``command_sha`` and ``env_sha``, and the same ``task_base`` (``TASK_BASE_ENV``; a
    line from before it was recorded has none). A cut-off run (its start line is last), a
    failure, a line written before trees were recorded, any repository's code differing,
    a ``setup --again`` that collected something else, or another task base: not
    reusable."""
    if not isinstance(last, dict) or trees is None:
        return False
    return (_passed(last, code_of) and last.get("trees") == trees
            and last.get("task_base") == code_of.get("task_base"))


def _subtree(root: Path, rev: str, cwd: str) -> Optional[str]:
    """The git object id of the path *cwd* (a directory, or a file) in the commit or tree
    *rev* of the checkout *root*, or None when git cannot resolve it (no such object, no
    such path there)."""
    from core import hive_workspace
    p = hive_workspace._git(root, "rev-parse", "--verify", "--quiet", f"{rev}:{cwd}")
    if not hive_workspace._ok(p):
        return None
    oid = p.stdout.decode("utf-8", "replace").strip()
    return oid if _TREE_RE.fullmatch(oid) else None


def _not_affected(ws: Path, order: dict[str, Any], roots: dict[str, Path],
                  trees: Optional[dict[str, str]], item: dict[str, Any],
                  at: Optional[str]) -> Optional[dict[str, Any]]:
    """``{"dir", "base", "reads"}`` when the task's change cannot affect the check *item*,
    else None (module doc). Only a check declared in a directory of its repository (``cwd``)
    can be unaffected: when that directory's git object in the code tree a check run now
    would find (*trees*, ``_code_tree``: committed, staged, unstaged and untracked files
    that are not ignored) is the very one it has at the commit the task's change counts
    from (*at*, ``_task_base``), and so is the object of every
    path the repository declares that directory's checks read (core/repo_pipeline_config
    ``check_reads``, read from that same commit, never from the change, and
    ``reads_for``). A check at the root, a base the order does not name, a code tree that
    cannot be read, a declaration that cannot be read or is not valid or declares a
    directory the base does not have, or a directory or declared path git cannot resolve
    on either side: None, the check runs. ``reads``
    lists the declared paths compared: ``run`` prints them and records ``{"dir", "base"}``
    (the shape every Host reader keeps, core/swarm_out_results ``check_line``)."""
    from core import hive_workspace
    from core import repo_pipeline_config as rpc
    cwd, repo = item.get("cwd") or "", item.get("repo")
    if not cwd or not hive_workspace._plain_rel(cwd) or trees is None or not isinstance(trees.get(repo), str):
        return None
    root = _root_of(ws, order, roots, repo)
    if at is None or root is None:
        return None
    now = _subtree(root, trees[repo], cwd)
    if now is None or now != _subtree(root, at, cwd):
        return None
    try:
        # the commit the task started from: a change cannot make its own checks skip
        declared = rpc.check_reads(str(root), at)
    except rpc.ConfigError:
        return None
    # a declared directory that names nothing there (a typo) cannot say whose reads it
    # meant: every check of the repository runs
    if any(_subtree(root, at, key) is None for key in declared):
        return None
    reads = rpc.reads_for(declared, cwd)
    for path in reads:
        now = _subtree(root, trees[repo], path)
        if now is None or now != _subtree(root, at, path):
            return None
    return {"dir": cwd, "base": at, "reads": list(reads)}


def _last_line(ws: Path, work_id: str, cid: str) -> Optional[dict[str, Any]]:
    from core import hive_workspace
    mine = [x for x in hive_workspace.checks_record(ws, work_id) if x.get("id") == cid]
    return mine[-1] if mine else None


def _run_args(ws: Path, order: dict[str, Any], work_id: str, ids: list[str],
              run_id: Optional[str]) -> "tuple[dict[str, dict[str, Any]], dict[str, Path]] | int":
    """The order's checks by id and the run worktrees ``--run`` names, or 2 (said on
    stderr) for an id the order does not have or a run that is not the order's: checked
    before anything runs, by ``run`` and by ``run --detach`` before it starts a worker."""
    checks = order["checks"].get("validations") or []
    by_id = {c["id"]: c for c in checks}
    unknown = [i for i in ids if i not in by_id]
    if unknown:
        print(f"task_checks: not a check of work order {work_id}: {', '.join(unknown)}; "
              f"its checks are: {', '.join(by_id) or 'none'}", file=sys.stderr)
        return 2
    roots: dict[str, Path] = {}
    if run_id is not None:
        try:
            roots = _run_roots(ws, order, run_id)
        except _BadRun as exc:
            print(str(exc), file=sys.stderr)
            return 2
    return by_id, roots


@contextlib.contextmanager
def _check_locks(cdir: Path, ids: list[str]):
    """Hold the lock of each check in *ids* (``CHECK_LOCK``) for the block; yields the
    ids another call holds (then none is kept). One run of a check at a time per order:
    two runs of one check (a detached one and a foreground one) would interleave its log
    and its record lines. No flock (not a Hive): no locks."""
    try:
        import fcntl
    except ImportError:
        yield []
        return
    fds: list[int] = []
    busy: list[str] = []
    try:
        for cid in dict.fromkeys(ids):
            fd = os.open(str(cdir / CHECK_LOCK.format(cid)),
                         os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
            fds.append(fd)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                busy.append(cid)
        if busy:
            for fd in fds:
                os.close(fd)
            fds = []
        yield busy
    finally:
        for fd in fds:
            os.close(fd)                    # closing the file ends the lock


@contextlib.contextmanager
def _flock(path: Path):
    """Hold the lock file *path* for the block, waiting for it. No flock: no lock."""
    try:
        import fcntl
    except ImportError:
        yield
        return
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)                        # closing the file ends the lock


def _at_once() -> int:
    """How many detached checks of an order run at the same time: as many as the machine's
    CPUs carry (``CPUS_PER_CHECK``), at least one."""
    try:
        cpus = len(os.sched_getaffinity(0))
    except AttributeError:                  # macOS
        cpus = os.cpu_count() or 1
    return max(1, cpus // CPUS_PER_CHECK)


@contextlib.contextmanager
def _place(cdir: Path, ids: list[str], places: int):
    """Hold one of the order's *places* for a running detached check, waiting while they are
    all taken."""
    import fcntl
    fds = [os.open(str(cdir / f"place-{n}.lock"), os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
           for n in range(places)]

    def taken() -> bool:
        for fd in fds:
            with contextlib.suppress(OSError):
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return False
        return True
    try:
        if taken():
            print(f"{', '.join(ids)}: waits for a check that runs now to end")
            while taken():
                time.sleep(0.2)
        yield
    finally:
        for fd in fds:
            os.close(fd)


def run(work_id: str, ids: list[str], run_id: Optional[str] = None, places: Optional[int] = None) -> int:
    """*places*: this is the worker of a detached call; it takes its turn among that many
    (``_place``)."""
    ws = _workspace()
    order = _order(ws, work_id)
    got = _run_args(ws, order, work_id, ids, run_id)
    if isinstance(got, int):
        return got
    by_id, roots = got
    cdir = _checks_dir(ws, work_id)
    with _setup_lock(cdir, shared=True) as free, _check_locks(cdir, ids or list(by_id)) as busy:
        if not free:
            print(f"task_checks: the setup of work order {work_id} is running (a detached one: "
                  "`task_checks wait`); nothing was run")
            return EXIT_BUSY
        if busy:
            print(f"task_checks: {', '.join(busy)} of work order {work_id} is being run by another "
                  "call now (a detached one: `task_checks wait`); nothing was run")
            return EXIT_BUSY
        with _place(cdir, ids or list(by_id), places) if places else contextlib.nullcontext():
            return _run(ws, order, work_id, by_id, ids, run_id, roots, cdir)


def _ran_beside(ws: Path, work_id: str, cid: str, started: str) -> bool:
    """Whether another check of the order ran at some moment since *started*: its last run
    in the record ended later (to the second), or has not ended and it does run
    (``RUNNING_LOCK``: one that was stopped has not ended either). A line that ran nothing
    (``reused_from``, ``not_affected``) does not count."""
    from core import hive_workspace, task_check_calls as tcc
    cdir = _checks_dir(ws, work_id)
    last: dict[Any, dict[str, Any]] = {}
    for x in hive_workspace.checks_record(ws, work_id):
        if x.get("id") != cid and not x.get("reused_from") and not x.get("not_affected"):
            last[x.get("id")] = x
    return any(x["ended_at"] >= started if x.get("ended_at") else tcc.held(cdir / RUNNING_LOCK.format(other))
               for other, x in last.items())


def _run(ws: Path, order: dict[str, Any], work_id: str, by_id: dict[str, dict[str, Any]],
         ids: list[str], run_id: Optional[str], roots: dict[str, Path], cdir: Path) -> int:
    from core import hive_workspace
    state = _load_env(cdir)
    # where each check runs: the build dir of its repository's clone (or, with --run, of
    # the run's worktree) when a provider builds it; one it builds that has none records
    # ``no_build_dir`` and is not run
    # one call at a time: calls that start together would each find one missing and make it
    with _flock(cdir / "build-dirs.lock"):
        build, missing = _build_roots(ws, order, cdir)
        run_build, run_missing = _run_build_roots(ws, order, roots, run_id) if roots else ({}, {})
    if roots:
        for name in roots:
            build.pop(name, None)
            missing.pop(name, None)
        build.update(run_build)
        missing.update(run_missing)
    base = _Base(ws, order, cdir, roots)
    env_sha = _env_sha(state)
    worst = 0
    # the code the next check runs on: read once, and again only after a check that ran
    # (its command may have changed files); a reused pass runs nothing
    trees, bases = _trees(ws, order, roots), _bases(ws, order, roots)
    try:
        for cid in ids or list(by_id):
            item = by_id[cid]
            cwd = None if item["repo"] in missing else \
                _dir(ws, order, item["repo"], item.get("cwd") or "", roots=roots, build=build)
            log = cdir / f"{cid}.log"
            record = cdir / hive_workspace.CHECKS_FILE
            # what a later call compares
            code_of: dict[str, Any] = {"command_sha": _command_sha(item), "env_sha": env_sha}
            if trees is not None:
                code_of.update(trees=trees, counts_from=bases)
            if run_id is not None:
                code_of["run_id"] = run_id
            # what the check finds in TASK_BASE_ENV: a check may read it without naming it
            at = code_of["task_base"] = bases.get(item["repo"])
            # decided by the program on every call, never by the agent (module doc)
            unaffected = _not_affected(ws, order, roots, trees, item, at)
            if unaffected is not None:
                now = _now()
                reads = unaffected.pop("reads")
                _append(record, {"id": cid, "not_affected": unaffected, "started_at": now, "ended_at": now,
                                 **code_of})
                also = (f" nor any path its repository declares the directory's checks read "
                        f"({', '.join(reads)})" if reads else "")
                print(f"{cid}: not affected: the change touches no file under {item['repo']}/"
                      f"{unaffected['dir']}{also} (compared with the commit the task started from, "
                      f"{unaffected['base'][:12]}); not run")
                continue
            last = _last_line(ws, work_id, cid)
            same = _reusable(last, trees, code_of)
            carried = None if last is None else last.get("carried") if same \
                else _carried(ws, order, roots, last, trees, bases, code_of)
            if same or carried:
                now = _now()
                since = last.get("reused_from") or last.get("started_at")
                _append(record, {"id": cid, "exit": 0, "started_at": now, "ended_at": now,
                                 "log": last.get("log"), **code_of, "commit": last.get("commit"),
                                 "reused_from": since,
                                 **({"carried": carried} if carried else {})})
                where = "this same code" if not carried else \
                    f"commit {carried['commit'][:12]}" if carried["commit"] else "this change before it was committed"
                more = f"; {carried['came']} commit(s) came in since, and your change is still the same" \
                    if carried else ""
                print(f"{cid}: passed on {where} at {since} (log {last.get('log')}){more}; not run again")
                continue
            if cwd is None:
                now = _now()
                _append(record, {"id": cid, "no_build_dir": missing[item["repo"]], "started_at": now,
                                 "ended_at": now, **code_of})
                print(f"{cid}: not run: {item['repo']} has no build directory ({missing[item['repo']]})")
                worst = 1
                continue
            started = _now()
            code_of["commit"] = _head(_root_of(ws, order, roots, item["repo"]))
            _append(record, {"id": cid, "started_at": started})
            with _flock(cdir / RUNNING_LOCK.format(cid)):
                code = _run_one(item["command"], cwd, _check_env(state, at), log)
            before, trees, bases = trees, _trees(ws, order, roots), _bases(ws, order, roots)
            if before is not None and trees != before and _ran_beside(ws, work_id, cid, started):
                del code_of["trees"], code_of["counts_from"]
                print(f"{cid}: files changed while it and another check ran, so this result counts for no code: "
                      "it runs again when it is asked for again")
            ended = {"id": cid, "exit": code, "started_at": started, "ended_at": _now(),
                     "log": str(log.relative_to(ws)), **code_of}
            # written before the base run: a call stopped during it leaves this line last,
            # which reads as the check's own failure (errored), as before the base run existed
            _append(record, ended)
            print(f"{cid}: exit {code} (log {log.relative_to(ws)})")
            if code == 0:
                continue
            print(_tail(log))
            worst = 1
            print(f"{cid}: running it once more on the commit the task started from "
                  "(with the setup lines first), to tell a failure the base already has from "
                  "one this change caused")
            got = base.run(item, cid)
            _append(record, {**ended, **got})
            if "base_exit" in got:
                print(f"{cid}: on the base, exit {got['base_exit']} (log {got['base_log']}): "
                      + ("it fails there too, with the same exit (already failing on the base)"
                         if got["base_exit"] == code else
                         "it passes there, so this change makes it fail" if got["base_exit"] == 0 else
                         "it fails there another way, so it reads as this change's failure"))
            else:
                print(f"{cid}: not run on the base ({got['base_error']}); it reads as failed")
    finally:
        base.remove()
    return worst


# ── detached calls (module doc "Detached calls") ──────────────────────────────

#: the short-lived process between the caller and the worker: it starts the worker in a
#: session of its own, with the call's locked descriptor and its output file, and exits,
#: so the worker is nobody's descendant in the caller's process tree
_SPAWN = ("import subprocess, sys\n"
          "out, fd = sys.argv[1], int(sys.argv[2])\n"
          "with open(out, 'ab') as f:\n"
          "    subprocess.Popen(sys.argv[3:], stdin=subprocess.DEVNULL, stdout=f, "
          "stderr=subprocess.STDOUT, start_new_session=True, pass_fds=(fd,), close_fds=True)\n")


def _python() -> list[str]:
    """How this program runs Python: the packaged binary's ``py`` command, else this
    interpreter (desktop_main ``run_py``)."""
    return [sys.executable, "py"] if getattr(sys, "frozen", False) else [sys.executable]


def _detach(work_id: str, wanted: list[tuple[list[str], list[str]]], wait_s: float) -> int:
    """Start each of *wanted* (its command line, ``run ...`` or ``setup ...``, and the checks
    it runs) as a detached call of the order and wait for them all up to *wait_s*
    (``_await``)."""
    from core import task_check_calls as tcc
    try:
        import fcntl  # noqa: F401
    except ImportError:
        print("task_checks: --detach needs flock (a POSIX system); run without it", file=sys.stderr)
        return 2
    ws = _workspace()
    cdir = _checks_dir(ws, work_id)
    tcc.calls_dir(cdir).mkdir(exist_ok=True)
    calls = [tcc.new_call_id() for _ in wanted]
    started = [c for c, (args, ids) in zip(calls, wanted) if _start(cdir, work_id, c, args, ids, calls)]
    code = _await(ws, work_id, cdir, started, wait_s) if started else 0
    return code or int(len(started) != len(calls))


def _start(cdir: Path, work_id: str, call: str, args: list[str], ids: list[str], together: list[str]) -> bool:
    """Start *args* as the detached call *call*, one of those one command made (*together*).
    The caller takes the call's lock before the worker exists and hands it over, so the call
    reads as running from the start."""
    import fcntl
    from core import task_check_calls as tcc
    lock = tcc.path(cdir, call, ".lock")
    # the lock first: a call is listed by its .json, and from then on reads as running
    fd = os.open(str(lock), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        tcc.write_whole(tcc.path(cdir, call, ".json"),
                        {"call": call, "work_id": work_id, "args": args, "ids": ids, "together": together,
                         "made_at": _now()})
        worker = [*_python(), "-m", "scripts.task_checks", *args, "--as-call", call, "--lock-fd", str(fd)]
        spawn = [*_python(), "-c", _SPAWN, str(tcc.path(cdir, call, ".out")), str(fd), *worker]
        try:
            code = subprocess.run(spawn, cwd=str(BACKEND_DIR), stdin=subprocess.DEVNULL,  # lifetime: outlives this call on purpose: the detached check worker holds the call's lock and runs its command in a group of its own (_run_one)
                                  pass_fds=(fd,), close_fds=True).returncode
        except OSError as exc:
            code = f"{type(exc).__name__}: {exc}"
    finally:
        os.close(fd)                        # the worker holds its own copy of the lock
    if code != 0:
        print(f"task_checks: the detached call could not be started ({code}); nothing runs",
              file=sys.stderr)
        if not tcc.held(lock):              # no worker took it: the call never was
            for suffix in (".json", ".out", ".lock"):
                with contextlib.suppress(OSError):
                    tcc.path(cdir, call, suffix).unlink()
        return False
    print(f"task_checks: call {call} runs `{' '.join(args)}` in a process of its own, outside "
          "this command's time limit; its record is written as in the foreground")
    return True


def _await(ws: Path, work_id: str, cdir: Path, calls: list[str], wait_s: float) -> int:
    """Wait up to *wait_s* for *calls*: print the output of each as it ends (``_ended``) and
    return the first exit that is not 0, or 0; while one still runs, say so and return
    ``EXIT_RUNNING``. Reads only: stopping this wait never touches a call."""
    from core import task_check_calls as tcc
    deadline = time.monotonic() + max(0.0, wait_s)
    left, code = list(calls), 0
    while True:
        for call in [c for c in left if not tcc.held(tcc.path(cdir, c, ".lock"))]:
            left.remove(call)
            got = _ended(cdir, call)
            code = code or got
        if not left:
            return code
        rest = deadline - time.monotonic()
        if rest <= 0:
            return _still_running(ws, work_id, cdir, left, calls)
        time.sleep(min(0.5, rest))


def _ended(cdir: Path, call: str) -> int:
    """Print the output of *call*, which ended, and return its exit (1 when it recorded
    none)."""
    from core import task_check_calls as tcc
    print(_output(cdir, call), end="")
    ended = tcc.read(tcc.path(cdir, call, ".exit"))
    code = ended.get("exit") if ended else None
    if isinstance(code, int) and not isinstance(code, bool):
        print(f"task_checks: call {call} ended at {ended.get('ended_at')}, exit {code}")
        if code == EXIT_RUNNING:
            # a setup line's own exit 3: never read as "still running" (the exit space
            # of --detach and wait is its own)
            print(f"task_checks: exit {EXIT_RUNNING} is what a call still running returns; this one "
                  "ended, so this command exits 1")
            return 1
        return code
    print(f"task_checks: call {call} ended without recording its exit (it was killed, or it "
          "could not start); a check it had started reads as started and not ended")
    return 1


def _output(cdir: Path, call: str) -> str:
    from core import task_check_calls as tcc
    try:
        return tcc.path(cdir, call, ".out").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _still_running(ws: Path, work_id: str, cdir: Path, left: list[str], calls: list[str]) -> int:
    """What a wait that ends before its *calls* do says of the ones *left*: each one's output
    so far, and for each check of it that has started and not ended, its log and how long ago
    it was last written (a log that stopped growing is how a hang shows)."""
    from core import task_check_calls as tcc
    for call in left:
        so_far = _output(cdir, call)
        if so_far:
            print(so_far, end="" if so_far.endswith("\n") else "\n")
        for cid in (tcc.read(tcc.path(cdir, call, ".json")) or {}).get("ids") or []:
            last = _last_line(ws, work_id, str(cid))
            if last is None or "exit" in last or "ended_at" in last:
                continue
            log = cdir / f"{cid}.log"
            try:
                quiet = f"{time.time() - log.stat().st_mtime:.0f} s ago"
            except OSError:
                quiet = "not yet"
            print(f"{cid}: running since {last.get('started_at')}; its log {log.relative_to(ws)} "
                  f"was last written {quiet} (call {call})")
    run = '"$SWARM_BACKEND_BIN" py -m scripts.task_checks'
    print(f"task_checks: call {', '.join(left)} is still running. Wait again with "
          f"`{run} wait {work_id} {' '.join(calls)} --wait <seconds>`; end one that hangs with "
          f"`{run} stop {work_id} <call>` (without a call: every one)")
    return EXIT_RUNNING


def _the_calls(cdir: Path, work_id: str, calls: list[str]) -> list[str]:
    """*calls*, or those of the order's latest command; [] (said) when there is none, or
    one of them is not the order's."""
    from core import task_check_calls as tcc
    known = tcc.calls(cdir)
    if not calls and known:
        together = (tcc.read(tcc.path(cdir, known[-1], ".json")) or {}).get("together") or known[-1:]
        return [c for c in together if c in known]
    if not known:
        print(f"task_checks: work order {work_id} has no detached call", file=sys.stderr)
        return []
    for call in calls:
        if call not in known:
            print(f"task_checks: {call!r} is not a detached call of work order {work_id}; its calls: "
                  f"{', '.join(known)}", file=sys.stderr)
            return []
    return calls


def wait(work_id: str, calls: list[str], wait_s: float) -> int:
    """``wait``: *calls*, by default those of the order's latest detached command."""
    ws = _workspace()
    _order(ws, work_id)
    cdir = _checks_dir(ws, work_id)
    calls = _the_calls(cdir, work_id, calls)
    return _await(ws, work_id, cdir, calls, wait_s) if calls else 2


def stop(work_id: str, call: Optional[str]) -> int:
    """``stop``: end *call*, or every running detached call of the order. The worker
    ends its check with everything the check started (``_stop_child``); the check's
    record keeps its start line and no end line (no exit is made up for it)."""
    from core import task_check_calls as tcc
    ws = _workspace()
    _order(ws, work_id)
    cdir = _checks_dir(ws, work_id)
    if call is not None:
        if not _the_calls(cdir, work_id, [call]):
            return 2
        done = {call: tcc.stop(cdir, call, work_id=work_id)}
    else:
        done = tcc.end_all(cdir, work_id)
    if not done:
        print(f"task_checks: no detached call of work order {work_id} is running")
    for c, what in done.items():
        print(f"task_checks: call {c}: {what.replace('_', ' ')}")
    return 1 if "unknown_pid" in done.values() else 0


def _as_worker(work_id: str, call: str, fd: int, body) -> int:
    """The worker of a detached call: check that *fd* is the call's lock (handed over
    locked by ``_detach``), keep it to the end and out of every child, write the pid,
    run *body*, and write the exit before exiting (the lock ends with this process)."""
    from core import task_check_calls as tcc
    ws = _workspace()
    cdir = _checks_dir(ws, work_id)
    try:
        mine = os.fstat(fd)
        there = os.stat(tcc.path(cdir, call, ".lock"), follow_symlinks=False)
        os.set_inheritable(fd, False)
    except (OSError, ValueError):
        mine = there = None
    if mine is None or (mine.st_dev, mine.st_ino) != (there.st_dev, there.st_ino):
        print(f"task_checks: descriptor {fd} is not the lock of call {call}; nothing was run",
              file=sys.stderr)
        return 2
    with contextlib.suppress(AttributeError, ValueError):
        sys.stdout.reconfigure(line_buffering=True)
    tcc.write_whole(tcc.path(cdir, call, ".pid"), {"pid": os.getpid(), "started_at": _now()})
    code: Any = 1
    try:
        code = body()
    except SystemExit as exc:                # a stop (``_stop_child``) or a refusal
        if isinstance(exc.code, str):
            print(exc.code, file=sys.stderr)
        code = exc.code if isinstance(exc.code, int) else (1 if exc.code else 0)
    finally:
        sys.stdout.flush()
        tcc.write_whole(tcc.path(cdir, call, ".exit"), {"exit": code, "ended_at": _now()})
    return code


def list_checks(work_id: str) -> int:
    order = _order(_workspace(), work_id)
    for c in order["checks"].get("validations") or []:
        print(f"{c['id']}: {c['command']}" + (f" (in {c['repo']}/{c['cwd']})" if c.get("cwd") else f" (in {c['repo']})"))
    return 0


def main(argv: Optional[list[str]] = None, command: bool = False) -> int:
    """*command*: this process is the ``task_checks`` command (``__main__``), not a
    caller running ``main`` in-process: then the process that runs checks makes itself
    a child subreaper (``_adopt_orphans``). A ``--detach`` caller, ``wait`` and ``stop``
    run no check, so they neither adopt orphans nor end any process on a signal: a
    signal ends them alone, never a detached call."""
    p = argparse.ArgumentParser(prog="task_checks", allow_abbrev=False,
                                description="Run a dispatched task's setup and checks by id.")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("setup", help="run the order's setup lines (once; --again: once more)")
    s.add_argument("work_id")
    s.add_argument("--again", action="store_true",
                   help="remove what earlier setup calls made and run the lines again")
    r = sub.add_parser("run", help="run the order's checks (all, or the ids given)")
    r.add_argument("work_id")
    r.add_argument("ids", nargs="*")
    r.add_argument("--run", dest="run_id", default=None,
                   help="run them on this pipeline run's worktree (one of the order's own runs)")
    for q in (s, r):
        q.add_argument("--detach", action="store_true",
                       help="run in a process of its own, outside this command's time limit, and "
                            "wait for it up to --wait seconds (then follow it with `wait`)")
        q.add_argument("--wait", dest="wait_s", type=float, default=DEFAULT_WAIT_S,
                       help=f"with --detach: seconds to wait for the call (default {DEFAULT_WAIT_S})")
        q.add_argument("--as-call", dest="as_call", default=None, help=argparse.SUPPRESS)
        q.add_argument("--lock-fd", dest="lock_fd", type=int, default=None, help=argparse.SUPPRESS)
    r.add_argument("--places", type=int, default=None, help=argparse.SUPPRESS)
    w = sub.add_parser("wait", help="wait for detached calls (default: those of the latest command)")
    w.add_argument("work_id")
    w.add_argument("calls", nargs="*", metavar="call")
    w.add_argument("--wait", dest="wait_s", type=float, default=DEFAULT_WAIT_S,
                   help=f"seconds to wait (default {DEFAULT_WAIT_S})")
    st = sub.add_parser("stop", help="end a detached call (default: every running one of the order)")
    st.add_argument("work_id")
    st.add_argument("call", nargs="?", default=None)
    li = sub.add_parser("list", help="list the order's checks")
    li.add_argument("work_id")
    args = p.parse_args(argv)
    if args.cmd == "wait":
        return wait(args.work_id, args.calls, args.wait_s)
    if args.cmd == "stop":
        return stop(args.work_id, args.call)
    if args.cmd == "list":
        return list_checks(args.work_id)
    worker = args.as_call is not None
    if worker != (args.lock_fd is not None) or (worker and args.detach):
        p.error("--as-call and --lock-fd go together, and only without --detach")
    if args.detach:
        if args.cmd == "run":
            ws = _workspace()
            got = _run_args(ws, _order(ws, args.work_id), args.work_id, args.ids, args.run_id)
            if isinstance(got, int):
                return got                  # refused before any worker exists
            rest = [*(["--run", args.run_id] if args.run_id else []), "--places", str(_at_once())]
            return _detach(args.work_id, [(["run", args.work_id, cid, *rest], [cid])
                                          for cid in dict.fromkeys(args.ids or got[0])], args.wait_s)
        _order(_workspace(), args.work_id)
        return _detach(args.work_id, [(["setup", args.work_id, *(["--again"] if args.again else [])], [])],
                       args.wait_s)
    # from here this process runs the lines and checks itself
    if command:
        _adopt_orphans()
    with _held():
        try:
            spare = {pid for pid, _ in _tree()}
        except OSError:
            spare = set()
        _spare.clear()
        _spare.update(spare)
    # SIGINT needs no handler: it raises KeyboardInterrupt in the wait, which ends the group
    for sig in (signal.SIGTERM, signal.SIGALRM, signal.SIGHUP, signal.SIGQUIT):
        signal.signal(sig, _stop_child)

    def body() -> int:
        if args.cmd == "setup":
            return setup(args.work_id, again=args.again)
        return run(args.work_id, args.ids, args.run_id, args.places)
    if worker:
        return _as_worker(args.work_id, args.as_call, args.lock_fd, body)
    return body()


if __name__ == "__main__":
    sys.exit(main(command=True))
