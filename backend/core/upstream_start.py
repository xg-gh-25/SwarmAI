"""upstream_start — start work from the latest code without moving the person's checkout
(design docs/design/2026-12-14-build-workspace-on-ssh-hives.md §2.4).

A person's checkout often lags its upstream: they have not pulled. Work that starts from
its HEAD then starts from old code (a build fails because old code does not fit new
data; a Hive task starts dozens of commits behind). Every reader here asks one question
about a main checkout, decided from git alone, and never moves it unless the work lands:

- ``upstream(repo, branch)``: the branch's upstream (``<branch>@{upstream}``, else
  ``origin/<branch>`` when that remote-tracking branch exists here): ``{"remote",
  "branch", "ref"}``, or None when it has none.
- ``follow_refusal(repo)``: why the checkout may not follow its upstream, or None when it
  may: it is on a branch, has no uncommitted change to a tracked file, and is in no
  rebase, merge, cherry-pick, revert or bisect (core/run_worktree ``_STATE_FILES``).
- ``behind_only(repo, head, ref)``: *head* is an ancestor of the upstream tip (no commit
  of its own; equal counts).
- ``fetch(repo, up)``: one bounded ``git fetch`` of the upstream branch
  (``FETCH_TIMEOUT_S``, a guard against a hang, its process group killed then), with no
  prompt: ``GIT_TERMINAL_PROMPT=0``, ssh in ``BatchMode=yes``, hooks off. False on any
  failure. ``fetch_error`` is the same fetch and returns why it failed (None when it did
  not), and ``answer_error`` why the remote does not answer, asking it only for the branch's
  tip; both without any credential a remote's URL holds (``without_credentials``).
  jobs/handlers/ddd_refresh uses them.
- ``default_branch(repo, remote)`` / ``recorded_default_branch``: the remote's main branch, as
  the remote names it now, or as this clone recorded it. core/ingestion/commit_mainline uses
  them.
- ``start_point(repo)``: where new work on the checkout starts: the upstream tip after a
  fetch when the checkout may follow it (``follow_refusal`` None) and has no commit of its
  own, else HEAD (also when the fetch fails, and always on a Hive). ``{"sha", "from":
  "upstream" | "head", "why"}``. core/run_worktree ``create`` and scripts/session_worktree
  ``create`` use it; the checkout itself is not touched.
- ``landing_point(repo, branch_ref, base)``: where a local pipeline run's landing rebases
  onto (design docs/design/2026-12-15-build-workspace-reclaim-and-land-on-latest.md §2.2):
  the upstream tip after one fetch, when the checkout is on *branch_ref*, may follow it
  (``follow_refusal``), is only behind it (``behind_only``) and the run's *base* is on it;
  else no commit and why (also when the fetch fails, and always on a Hive). ``{"sha": tip
  | None, "why"}``. The engine asks it once per run and keeps the answer
  (core/run_protocol/engine ``_landing_onto``); ``landing_point_holds`` checks the kept
  commit again at each later attempt, with no fetch. scripts/session_worktree ``land``
  asks it at each landing of a session worktree (§2.5), with the branch's fork on the
  upstream as *base*.
- ``fast_forward(repo, branch_ref, to)``: ``merge --ff-only`` of the main checkout to the
  commit *to* when it is on *branch_ref*, may follow (``follow_refusal``; a run's landing
  also with uncommitted changes, which git's fast-forward never overwrites) and its HEAD is
  a strict ancestor of *to*; the reason it did not, or None when it did. Used when work
  that started from the upstream lands (core/run_worktree ``land``, core/hive_return).

Nothing here reads a file of the repository or runs its hooks. A fetch runs with the
person's own git config (their credential helper, their ssh command), as their own
``git fetch`` would: on the person's machine only, never on a Hive (``start_point``).
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Optional

from core import process_group
from core.credential_patterns import redact_credentials

#: a guard against a fetch that hangs (a network that never answers); slow is normal, so
#: a fetch that runs out of it only means the work starts from HEAD
FETCH_TIMEOUT_S = 30.0
LOCAL_TIMEOUT_S = 60.0
_DROP_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
             "GIT_OBJECT_DIRECTORY", "GIT_LITERAL_PATHSPECS")


def _env(extra: Optional[dict] = None) -> dict:
    # the person's own config (GIT_CONFIG_GLOBAL included) applies; config injected through
    # the environment (GIT_CONFIG_COUNT / KEY_n / VALUE_n / PARAMETERS) does not
    e = {k: v for k, v in os.environ.items() if k not in _DROP_ENV
         and not (k.startswith("GIT_CONFIG_") and k not in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM"))
         and k != "GIT_CONFIG_PARAMETERS"}
    e.update({"GIT_TERMINAL_PROMPT": "0", "GIT_EDITOR": "true", "GIT_MERGE_AUTOEDIT": "no",
              "GCM_INTERACTIVE": "never", "LC_ALL": "C"})
    e.update(extra or {})
    return e


def _run(repo: "str | Path", *args: str, timeout: float = LOCAL_TIMEOUT_S,
         env: Optional[dict] = None) -> "tuple[int, str, str]":
    """(exit code, stdout, stderr) of a list-form git in *repo* with hooks off; (-1, "",
    why) when it could not run or did not end within *timeout*. It runs in its own process group
    (core/process_group): the timeout, an exception here and the daemon's shutdown end it
    with the ssh or remote helper a fetch starts."""
    try:
        done = process_group.run(["git", "-C", str(repo), "-c", "core.hooksPath=" + os.devnull,
                                  "-c", "core.fsmonitor=false", *args],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True, errors="replace",
                                 env=_env(env), timeout=timeout, grace=0)
    except OSError as exc:
        return -1, "", f"git could not run: {exc}"
    except subprocess.TimeoutExpired:
        return -1, "", f"no answer within {timeout:.0f} s"
    return done.returncode, (done.stdout or "").strip(), (done.stderr or "").strip()


def _git(repo: "str | Path", *args: str, timeout: float = LOCAL_TIMEOUT_S,
         env: Optional[dict] = None) -> "tuple[int, str]":
    """(exit code, stdout) of ``_run``."""
    return _run(repo, *args, timeout=timeout, env=env)[:2]


def _ok(repo: "str | Path", *args: str) -> bool:
    return _git(repo, *args)[0] == 0


def _rev(repo: "str | Path", ref: str) -> Optional[str]:
    rc, out = _git(repo, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}")
    return out if rc == 0 and out else None


def is_ancestor(repo: "str | Path", a: str, b: str) -> bool:
    return _ok(repo, "merge-base", "--is-ancestor", a, b)


def _branch(repo: "str | Path") -> Optional[str]:
    rc, out = _git(repo, "symbolic-ref", "--quiet", "HEAD")
    return out if rc == 0 and out.startswith("refs/heads/") else None


def _short(branch: str) -> str:
    return branch[len("refs/heads/"):] if branch.startswith("refs/heads/") else branch


def upstream(repo: "str | Path", branch: str) -> Optional[dict]:
    """The upstream of *branch* (short or ``refs/heads/`` name) in *repo*: its configured
    one (``branch.<b>.remote`` / ``.merge``, a remote other than ``.``), else ``origin``'s
    branch of the same name when the repository has an ``origin``. ``{"remote", "branch"
    (the remote's branch name), "ref" (the remote-tracking ref, which may not exist yet)}``,
    or None."""
    b = _short(branch)
    rc, remote = _git(repo, "config", "--get", f"branch.{b}.remote")
    rc2, merge = _git(repo, "config", "--get", f"branch.{b}.merge")
    if rc == 0 and rc2 == 0 and remote and remote != "." and merge.startswith("refs/heads/"):
        rb = merge[len("refs/heads/"):]
        code, full = _git(repo, "rev-parse", "--symbolic-full-name", "--verify", "--quiet", f"{b}@{{upstream}}")
        ref = full if code == 0 and full.startswith("refs/remotes/") else f"refs/remotes/{remote}/{rb}"
        return {"remote": remote, "branch": rb, "ref": ref}
    if _git(repo, "config", "--get", "remote.origin.url")[0] == 0 \
            and _rev(repo, f"refs/remotes/origin/{b}") is not None:
        return {"remote": "origin", "branch": b, "ref": f"refs/remotes/origin/{b}"}
    return None


def remote_url(repo: "str | Path", remote: str) -> Optional[str]:
    rc, out = _git(repo, "config", "--get", f"remote.{remote}.url")
    return out if rc == 0 and out else None


def _in_operation(repo: "str | Path") -> Optional[str]:
    """The name of the operation the checkout is in the middle of, else None."""
    from core.run_worktree import _STATE_FILES
    args = [a for name in _STATE_FILES for a in ("--git-path", name)]
    rc, out = _git(repo, "rev-parse", *args)
    paths = out.splitlines() if rc == 0 else []
    if len(paths) != len(_STATE_FILES):
        return "an unreadable git state"
    for name, p in zip(_STATE_FILES, paths):
        path = Path(p) if os.path.isabs(p) else Path(repo) / p
        if os.path.lexists(path):
            return name
    return None


def follow_refusal(repo: "str | Path") -> Optional[str]:
    """Why the main checkout *repo* may not follow its upstream (module doc), else None."""
    if _branch(repo) is None:
        return "it is not on a branch"
    op = _in_operation(repo)
    if op:
        return f"it is in the middle of {op}"
    rc, out = _git(repo, "status", "--porcelain", "--untracked-files=no")
    if rc != 0:
        return "git status failed"
    if out:
        return "it has uncommitted changes"
    return None


def behind_only(repo: "str | Path", head: str, ref: str) -> bool:
    """*head* is an ancestor of (or the same commit as) the tip of *ref*."""
    tip = _rev(repo, ref)
    return tip is not None and is_ancestor(repo, head, tip)


def _ssh_command(repo: "str | Path") -> str:
    """The ssh command git would use, with ``BatchMode=yes`` added: no password or host
    key prompt can wait for an answer."""
    base = os.environ.get("GIT_SSH_COMMAND") or ""
    if not base:
        rc, out = _git(repo, "config", "--get", "core.sshCommand")
        base = out if rc == 0 and out else "ssh"
    return f"{base} -o BatchMode=yes"


#: how git says that the remote answered and has no such branch (any more)
NO_SUCH_BRANCH = "couldn't find remote ref"
#: what git adds to every failure of a remote, whatever the cause
_GENERIC = ("fatal: Could not read from remote repository.", "and the repository exists.",
            "Please make sure you have the correct access rights")
_USERINFO = re.compile(r"://[^\s'\"]*@")


def without_credentials(text: str) -> str:
    """*text* a git command printed, with no credential of a remote's URL: all that stands
    before the host goes, for a token is often the user name with no password."""
    return redact_credentials(_USERINFO.sub("://", text), command_output=True)


def _remote_error(repo: "str | Path", *args: str, timeout: float, env: Optional[dict]) -> Optional[str]:
    """Why a git command that talks to a remote failed, else None; never a prompt for a
    password or a host key. The end of what git and ssh said: a banner comes before it."""
    rc, _out, err = _run(repo, *args, timeout=timeout,
                         env={"GIT_SSH_COMMAND": _ssh_command(repo), **(env or {})})
    if rc == 0:
        return None
    said = " ".join(line.strip() for line in without_credentials(err).splitlines()
                    if line.strip() and line.strip() not in _GENERIC)
    return said[-300:] or f"git {args[0]} failed ({rc})"


def fetch_error(repo: "str | Path", up: dict, timeout: float = FETCH_TIMEOUT_S,
                env: Optional[dict] = None) -> Optional[str]:
    """One bounded fetch of the upstream branch *up* (``upstream``) into its remote-
    tracking ref (module doc): why it failed or ran out of *timeout*, else None. *env* is
    added to git's environment. No other ref moves: the empty ``--refmap`` keeps out the
    remote's configured refspecs, which in a mirror clone write local branches."""
    rb = up["branch"]
    spec = f"+refs/heads/{rb}:{up['ref']}" if up["ref"].startswith("refs/remotes/") else rb
    return _remote_error(repo, "fetch", "--quiet", "--no-tags", "--no-recurse-submodules",
                         "--no-write-fetch-head", "--refmap=", "--end-of-options", up["remote"], spec,
                         timeout=timeout, env=env)


def fetch(repo: "str | Path", up: dict, timeout: float = FETCH_TIMEOUT_S) -> bool:
    """Whether ``fetch_error`` fetched the upstream branch *up*."""
    return fetch_error(repo, up, timeout) is None


def answer_error(repo: "str | Path", up: dict, timeout: float,
                 env: Optional[dict] = None) -> Optional[str]:
    """Why the remote of *up* does not answer within *timeout*, else None: it is asked only
    for the tip of the branch, so a host that is up and lets the person in answers at once,
    however much there is to fetch."""
    return _remote_error(repo, "ls-remote", "--quiet", "--end-of-options", up["remote"],
                         f"refs/heads/{up['branch']}", timeout=timeout, env=env)


def default_branch(repo: "str | Path", remote: str, timeout: float,
                   env: Optional[dict] = None) -> Optional[str]:
    """The remote's default branch (what its HEAD names), asked of the remote itself within
    *timeout* with no prompt; None when it does not answer or names none."""
    rc, out, _err = _run(repo, "ls-remote", "--symref", "--end-of-options", remote, "HEAD", timeout=timeout,
                         env={"GIT_SSH_COMMAND": _ssh_command(repo), **(env or {})})
    found = re.search(r"^ref: refs/heads/(\S+)\tHEAD$", out, re.MULTILINE) if rc == 0 else None
    return found.group(1) if found else None


def recorded_default_branch(repo: "str | Path", remote: str) -> Optional[str]:
    """The remote's default branch as this clone recorded it (``refs/remotes/<remote>/HEAD``,
    set when it was cloned), or None."""
    prefix = f"refs/remotes/{remote}/"
    rc, out = _git(repo, "symbolic-ref", "--quiet", f"{prefix}HEAD")
    return out[len(prefix):] if rc == 0 and out.startswith(prefix) else None


def start_point(repo: "str | Path", do_fetch: bool = True) -> dict:
    """Where new work on the main checkout *repo* starts (module doc). On a Hive, always
    its HEAD: a Hive's checkouts are the work orders' clones, started where the Host put
    them, and their config is the Hive agent's to write (a fetch there would run the
    credential helper or ssh command that config names with the daemon's environment)."""
    head = _rev(repo, "HEAD")
    if head is None:
        return {"sha": None, "from": "head", "why": "HEAD names no commit"}
    if os.environ.get("SWARMAI_MODE") == "hive":
        return {"sha": head, "from": "head", "why": "on a Hive, work starts where its work order put it"}
    why = follow_refusal(repo)
    if why:
        return {"sha": head, "from": "head", "why": why}
    up = upstream(repo, _branch(repo) or "")
    if up is None:
        return {"sha": head, "from": "head", "why": "its branch has no upstream"}
    if do_fetch and not fetch(repo, up):
        return {"sha": head, "from": "head", "why": f"fetching {up['remote']}/{up['branch']} failed"}
    tip = _rev(repo, up["ref"])
    if tip is None:
        return {"sha": head, "from": "head", "why": f"{up['ref']} names no commit"}
    if not is_ancestor(repo, head, tip):
        return {"sha": head, "from": "head", "why": "it has commits its upstream lacks"}
    return {"sha": tip, "from": "upstream" if tip != head else "head",
            "why": f"{up['remote']}/{up['branch']}" if tip != head else "it is at its upstream"}


def landing_point(repo: "str | Path", branch_ref: str, base: str) -> dict:
    """Where a landing of a run on *base* rebases onto (module doc): ``{"sha", "why"}``,
    ``sha`` None when it stays on the main checkout's HEAD, ``why`` saying why (in words for
    the run's ``next``). On a Hive never a fetch: its checkouts are work orders' clones and
    their upstream a mirror only the work order's preparation updates."""
    if os.environ.get("SWARMAI_MODE") == "hive":
        return {"sha": None, "why": "on a Hive a landing never fetches its upstream"}
    if _branch(repo) != branch_ref:
        return {"sha": None, "why": f"the main checkout does not have {_short(branch_ref)} "
                                    "checked out"}
    why = follow_refusal(repo)
    if why:
        return {"sha": None, "why": f"the main checkout may not follow its upstream: {why}"}
    up = upstream(repo, branch_ref)
    if up is None:
        return {"sha": None, "why": f"{_short(branch_ref)} has no upstream"}
    where = f"{up['remote']}/{up['branch']}"
    if not fetch(repo, up):
        return {"sha": None, "why": f"fetching {where} failed"}
    tip, head = _rev(repo, up["ref"]), _rev(repo, "HEAD")
    if tip is None or head is None:
        return {"sha": None, "why": f"{up['ref']} names no commit"}
    if not is_ancestor(repo, head, tip):
        return {"sha": None, "why": f"the main checkout has commits {where} lacks"}
    if not is_ancestor(repo, base, tip):
        return {"sha": None, "why": f"the base {base[:12]} is not on {where}"}
    return {"sha": tip, "why": f"{where} at {tip[:12]}"}


def landing_point_holds(repo: "str | Path", branch_ref: str, sha: str) -> Optional[str]:
    """Why the commit *sha* a run's landing kept (``landing_point``) can no longer be landed
    onto, else None: the branch's upstream (as last fetched; nothing is fetched here) still
    has it and the main checkout's *branch_ref* is still only behind it."""
    up = upstream(repo, branch_ref)
    if up is None:
        return f"{_short(branch_ref)} has no upstream any more"
    if not behind_only(repo, sha, up["ref"]):
        return f"{up['remote']}/{up['branch']} no longer has {sha[:12]}"
    tip = _rev(repo, branch_ref)
    if tip is None or not is_ancestor(repo, tip, sha):
        return f"the main checkout's {_short(branch_ref)} moved past {sha[:12]}"
    return None


def fast_forward(repo: "str | Path", branch_ref: str, to: str,
                 uncommitted_ok: bool = False) -> Optional[str]:
    """``merge --ff-only`` of the main checkout *repo* to *to* (module doc); why it did
    not, or None when it did. *uncommitted_ok*: uncommitted changes do not refuse it (a
    run's landing, which carries them over anyway): git's own fast-forward then refuses
    when it would have to write a file that has one, so none is ever lost."""
    if _branch(repo) != branch_ref:
        return f"it does not have {_short(branch_ref)} checked out"
    why = follow_refusal(repo)
    if why and not (uncommitted_ok and why == "it has uncommitted changes"):
        return why
    head = _rev(repo, "HEAD")
    if head is None or head == to or not is_ancestor(repo, head, to):
        return "it is not behind that commit only"
    rc, _out = _git(repo, "merge", "--ff-only", "--quiet", "--no-stat", to, timeout=120.0,
                    env={"GIT_REFLOG_ACTION": "swarm: fast-forward to the upstream the work started from"})
    if rc != 0:
        return ("git merge --ff-only was refused (a file it would write is in the way, or "
                "another git command holds the checkout's index)")
    return None
