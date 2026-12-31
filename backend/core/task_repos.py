"""The repositories a dispatched task works on, and what the task did to each.

Design: docs/design/2026-10-28-swarm-out-run-results.md §4.4. A Swarm Out dispatch
carries a list of repositories (``[{url, ref}]``). Before the session starts the Hive's
backend prepares a worktree of each at the declared commit (core/hive_workspace, design
2026-10-30-run-spec §4.3); the Host writes the prepared workspace into the task text
(``task_text``) and the Hive records it on the session (``sessions.metadata.task_repos``,
each entry's ``dir`` the worktree). At every turn end the Hive reads, for each declared repository, what the task changed
against the version it pulled (``repo_facts``), for the ``turn_outcome`` block.

The shared clone's directory comes from the URL alone (``repo_dir``), and a worktree's
from the work order (``Hive/work/<id>/repos/<name>``), so the Host and the Hive name the
same one without asking each other. Only the git commands below run, with fixed
arguments, no shell, external diff, textconv and fsmonitor off, and only inside
``<workspace>/Hive/repos/`` or a work order's ``Hive/work/<id>/repos/``. The working tree is never read: the Hive's agent can
write a repository's config (and a submodule's), and git runs configured commands
(filter drivers) whenever it reads working-tree files. So only commits are counted
(``base..HEAD``, tree against tree) plus the number of untracked files, and no command
of the repository's own runs here; uncommitted changes are not measured.

What the task changed is measured from a fixed point: the run's ``base`` when the entry
names one (a correction round on Elastic Workers starts at the previous round's returned
tip, ``sha``, and ``base`` is where the run started, core/carriers/agentcore
``_returned_starts``: every round's commits not landed yet are the run's change, and the
bundle builds on a commit the Host's branch has), else the declared ``sha`` when there is
one, else the upstream as it was when the task pulled it, read from the remote-tracking
ref's reflog at the session's start (``_pulled_upstream``), so a task that pushes to the
declared branch still shows its commits instead of moving its own base.

A task brings its commits onto its upstream's newest commit before it returns them
(core/task_upstream), so the upstream's commits then lie between that fixed point and
``HEAD``. They are not the task's change: ``run_base`` moves the point to the commit where
``HEAD`` leaves the upstream, and commits, files and the bundle count from there. A rebase
that stopped half way (a conflict nobody resolved) never comes back as half a change:
``unfinished_rebase`` names the branch as it was before it, and that is what is reported
and bundled (``head_ref``).

- ``parse(items)``        — validated ``[{url, ref, dir}]``; raises ``TaskRepoError``.
- ``author_value(v)``     — a repository's ``author`` (the git identity a writable clone
  commits as) as kept in a work order, or None.
- ``hive_max_repos(state)`` — how many repositories a Hive takes in a task, from its
  admission state.
- ``repo_dir(url)``       — the workspace-relative directory of a repository.
- ``task_text(order, returns)`` — the paragraph the Host puts before the task, from the
  work order the Hive prepared (core/hive_workspace) and what the task returns.
- ``repo_facts(workspace, repos, since)`` — per repository: present, origin, base,
  commits, changed files, untracked count, pushed. Blocking (runs git): call it in a
  pool. ``since``: the session's start (unix seconds), the point the base is read at.
- ``run_base(cwd, start, ref)`` — where the run's own commits count from (above); the one
  rule for the facts, the bundle and the checks' task base (scripts/task_checks).
"""
from __future__ import annotations

import logging
import os
import re
import unicodedata
import subprocess
from pathlib import Path
from typing import Any, Iterable, Optional

from core import process_group

logger = logging.getLogger(__name__)

#: a task carries at most this many repositories: a smoke alarm against a runaway list,
#: never the size of a Brain. A Brain binds any number of repositories (bindings.yaml has
#: no limit) and a task carries every one unless it names the ones it needs (``repos``,
#: core/task_spec). 32: the largest Brain seen binds 22, and at each turn end the Hive
#: records every carried repository's facts in one turn record (``repo_facts``, at most
#: MAX_FILES paths of up to 300 characters and MAX_COMMITS commits each, about 19 kB at
#: worst), which must stay under core/hive_records MAX_BYTES["turn"] (1 MiB): 32 at worst
#: is about 600 kB, 64 would not fit. The Host and the Hive both enforce it: a Hive says its
#: own in its admission state (``max_repos``), and one that says none takes LEGACY_MAX_REPOS.
MAX_REPOS = 32
#: what a Hive from before ``max_repos`` enforces (its MAX_REPOS was 10)
LEGACY_MAX_REPOS = 10
#: how a refusal tells the agent to narrow a task (the CLI flag and the package field)
NARROW_HINT = "name the repositories the task needs (--repos A,B, or \"repos\" in a plan package)"
#: per repository in a turn_outcome: commits and files listed (the totals are exact)
MAX_COMMITS = 20
MAX_FILES = 50
#: hang guard for one git command on a local repository
GIT_TIMEOUT_S = 10

#: every ``error`` a repository fact can carry (``/runs`` passes only these through)
ERR_OUTSIDE = "the directory leads outside Hive/repos"
ERR_NO_HEAD = "the repository has no commit checked out"
ERR_NO_REF = "the declared ref is not among the repository's remote refs"
ERR_NO_HISTORY = "HEAD and the declared ref share no history"
ERR_NO_COMMIT = "the person's commit is not in the repository"
ERR_DIFF = "git diff failed"
ERR_TIMEOUT = "reading the repository timed out"
ERROR_UNREADABLE = "could not read the repository"
ERRORS = (ERR_OUTSIDE, ERR_NO_HEAD, ERR_NO_REF, ERR_NO_HISTORY, ERR_NO_COMMIT, ERR_DIFF,
          ERR_TIMEOUT, ERROR_UNREADABLE)

REPOS_ROOT = ("Hive", "repos")

_SEG = r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}"
_HOST = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,62}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,62}[A-Za-z0-9])?)+"
_HTTPS_RE = re.compile(rf"https://(?P<host>{_HOST})(?::\d{{1,5}})?/(?P<path>{_SEG}(?:/{_SEG}){{1,5}})/?")
_SSH_RE = re.compile(rf"git@(?P<host>{_HOST}):(?P<path>{_SEG}(?:/{_SEG}){{1,5}})")
#: a plain user name in an ``ssh://`` URL (no password, no ``%``-escape, never ``-``-led)
_USER = r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}"
_SSH_URL_RE = re.compile(
    rf"ssh://(?:{_USER}@)?(?P<host>{_HOST})(?::\d{{1,5}})?/(?P<path>{_SEG}(?:/{_SEG}){{1,5}})/?")
_REF_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._/-]{0,99}")
_SHA_RE = re.compile(r"[0-9a-f]{40,64}")


class TaskRepoError(ValueError):
    """A declared repository that is not accepted; the message is safe to show."""


def _split(url: str) -> tuple[str, list[str]]:
    """(lowercase host, path segments without a trailing ``.git``) of an accepted URL:
    ``https://host[:port]/owner/name``, ``git@host:owner/name`` or
    ``ssh://[user@]host[:port]/owner/name`` (2 to 6 segments each). The port and the ssh
    user name are not part of the identity: the three forms of one host and path are the
    same repository."""
    m = _HTTPS_RE.fullmatch(url) or _SSH_RE.fullmatch(url) or _SSH_URL_RE.fullmatch(url)
    if m is None:
        raise TaskRepoError(
            f"repository {url[:120]!r} is not an https://host/owner/name, "
            "git@host:owner/name or ssh://[user@]host[:port]/owner/name URL")
    segs = m.group("path").split("/")
    if segs[-1].endswith(".git"):
        segs[-1] = segs[-1][:-4]
    if any(s in ("", ".", "..") or s.startswith(".") for s in segs):
        raise TaskRepoError(f"repository {url[:120]!r} has an unexpected path")
    return m.group("host").lower(), segs


def repo_dir(url: str) -> str:
    """``Hive/repos/<host>/<owner>/<name>`` for an accepted URL (``/``-separated)."""
    host, segs = _split(url)
    return "/".join([*REPOS_ROOT, host, *segs])


def _same_repo(a: str, b: str) -> bool:
    """Two accepted URLs name the same repository (the ``https``, ``git@`` and ``ssh://``
    forms of one host/path are the same; ``.git``, the port, the ssh user name and the
    case of the host do not matter)."""
    try:
        return _split(a) == _split(b)
    except TaskRepoError:
        return False


#: a work order's worktree of a repository (core/hive_workspace.repo_rel)
_WORK_DIR_RE = re.compile(rf"Hive/work/so_[0-9a-f]{{12}}/repos/{_SEG}")


#: the largest delivery contract a work order carries for a repository (its JSON text)
MAX_CONTRACT_CHARS = 4096


def contract_value(v: Any) -> Optional[dict[str, Any]]:
    """A repository's ``contract`` (its binding's ``delivery_contract`` as written, which a
    Hive's build workspace provider gets on stdin, core/build_workspace ``ensure_task``)
    as kept in a work order: None for none; a JSON object of at most
    ``MAX_CONTRACT_CHARS`` with string keys, its values plain JSON. Nothing here reads
    what it says (the provider checks the values). Raises TaskRepoError otherwise."""
    import json
    if v is None:
        return None
    if not isinstance(v, dict) or not all(isinstance(k, str) for k in v):
        raise TaskRepoError("a repository's contract is not an object")
    try:
        text = json.dumps(v, ensure_ascii=False, allow_nan=False, sort_keys=True)
    except (TypeError, ValueError):
        raise TaskRepoError("a repository's contract is not plain JSON") from None
    if len(text) > MAX_CONTRACT_CHARS:
        raise TaskRepoError(f"a repository's contract is longer than {MAX_CONTRACT_CHARS} characters")
    return json.loads(text)


#: the longest name or e-mail an ``author`` may carry (git takes longer ones; a work
#: order's identity is a person's, never a document)
MAX_AUTHOR_CHARS = 200
_AUTHOR_BAD = re.compile(r"[<>]")
#: control, format (bidi and zero-width marks) and line / paragraph separator characters:
#: none belongs in a name, and each can make a commit's author read as someone else's
_AUTHOR_BAD_CATEGORIES = frozenset({"Cc", "Cf", "Zl", "Zp"})


def author_value(v: Any) -> Optional[dict[str, str]]:
    """A repository's ``author`` as kept in a work order: ``{"name", "email"}``, the git
    identity the Host's own checkout of the repository commits with (core/git_identity
    ``checkout_identity``), which the Hive's writable clone of it is given
    (core/hive_workspace ``_clone_into``) so the task's commits are the person's. None
    for none. Each part one line of 1 to ``MAX_AUTHOR_CHARS`` characters with no control
    character (nor a format or line-separator one), no ``<`` or ``>`` (git's own
    delimiters) and no leading ``-``, the e-mail with an ``@``.
    Raises TaskRepoError otherwise."""
    if v is None:
        return None
    if not isinstance(v, dict) or set(v) != {"name", "email"}:
        raise TaskRepoError("a repository's author is not {name, email}")
    name, email = v["name"], v["email"]
    for part in (name, email):
        if not isinstance(part, str) or not part.strip() or len(part) > MAX_AUTHOR_CHARS \
                or _AUTHOR_BAD.search(part) or part != part.strip() or part.startswith("-") \
                or any(unicodedata.category(ch) in _AUTHOR_BAD_CATEGORIES for ch in part):
            raise TaskRepoError("a repository's author is not a git name and e-mail")
    if "@" not in email or " " in email:
        raise TaskRepoError("a repository's author e-mail is not an e-mail")
    return {"name": name, "email": email}


def parse(items: Any) -> list[dict[str, Optional[str]]]:
    """Validated ``[{url, ref, dir[, sha, name, access, contract, author]}]`` (``ref`` None = the remote's
    default branch; ``sha``: the host's commit, its bundle kept on the Hive,
    core/hive_repo_inbox), one entry per directory. ``dir``: the shared clone's
    (``repo_dir``), or a work order's worktree when the entry names one
    (``Hive/work/<id>/repos/<name>``, design 2026-10-30-run-spec §4.3) with its ``name``
    and ``access`` (``read`` / ``write``). Raises TaskRepoError on anything not accepted."""
    if items is None:
        return []
    if not isinstance(items, list):
        raise TaskRepoError("repos must be a list")
    if len(items) > MAX_REPOS:
        raise TaskRepoError(f"a task carries at most {MAX_REPOS} repositories, and this one "
                            f"carries {len(items)}: {NARROW_HINT}")
    out: list[dict[str, Optional[str]]] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("url"), str):
            raise TaskRepoError("each repository needs a url")
        url = item["url"].strip()
        if len(url) > 300:
            raise TaskRepoError("a repository URL is longer than 300 characters")
        ref = item.get("ref")
        if ref is not None:
            if not isinstance(ref, str) or not _REF_RE.fullmatch(ref) or ".." in ref \
                    or ref.endswith((".lock", "/", ".")) or "//" in ref:
                raise TaskRepoError(f"ref {str(ref)[:60]!r} is not a branch or tag name")
        sha = item.get("sha")
        if sha is not None and not (isinstance(sha, str) and _SHA_RE.fullmatch(sha)):
            raise TaskRepoError("a repository's commit is not a sha")
        base = item.get("base")
        if base is not None and not (isinstance(base, str) and _SHA_RE.fullmatch(base) and sha is not None):
            raise TaskRepoError("a repository's base is not a sha (or it has no commit)")
        if sha is not None and ref is None:
            raise TaskRepoError("a repository with a commit needs its branch")
        contract = contract_value(item.get("contract"))
        author = author_value(item.get("author"))
        d = repo_dir(url)
        work = item.get("dir")
        if work == d:
            work = None                    # the shared clone's own (a record from before work orders)
        if work is not None:
            if not (isinstance(work, str) and _WORK_DIR_RE.fullmatch(work)
                    and item.get("access") in ("read", "write")
                    and isinstance(item.get("name"), str) and work.rsplit("/", 1)[1] == item["name"]):
                raise TaskRepoError("a repository's worktree is not one a work order makes")
            d = work
        if d in seen:
            continue
        seen.add(d)
        entry: dict[str, Optional[str]] = {"url": url, "ref": ref, "dir": d}
        if sha is not None:
            entry["sha"] = sha
        if base is not None:
            entry["base"] = base
        if contract is not None:
            entry["contract"] = contract
        if author is not None:
            entry["author"] = author
        if work is not None:
            entry["name"], entry["access"] = item["name"], item["access"]
        else:
            # a work order's request carries them before the Hive made the worktree
            if isinstance(item.get("name"), str) and re.fullmatch(_SEG, item["name"]):
                entry["name"] = item["name"]
            if item.get("access") in ("read", "write"):
                entry["access"] = item["access"]
        out.append(entry)
    return out


def hive_max_repos(state: Any) -> int:
    """How many repositories a Hive takes in one task, from its admission state
    (``GET /api/chat/sessions/admission-state``, ``max_repos``): LEGACY_MAX_REPOS when it
    says none (a Hive from before it), never more than this Host's own MAX_REPOS."""
    v = state.get("max_repos") if isinstance(state, dict) else None
    if not isinstance(v, int) or isinstance(v, bool) or v < 1:
        return LEGACY_MAX_REPOS
    return min(v, MAX_REPOS)


def too_many_for_hive(name: str, state: Any, carried: int) -> Optional[str]:
    """Why a Hive cannot take a task that carries *carried* repositories (its version
    takes fewer, ``hive_max_repos``), else None; the reason says nothing was sent."""
    most = hive_max_repos(state)
    if carried <= most:
        return None
    return (f"Hive {name}'s version takes at most {most} repositories in a task and this one carries "
            f"{carried}: update the Hive, or {NARROW_HINT}; nothing was sent")


def task_text(order: Optional[dict[str, Any]], returns: Optional[str] = None) -> str:
    """The paragraph that tells the Hive's agent the workspace its backend prepared
    (core/hive_workspace): each repository's worktree, read-only or on its branch, and
    the directory for deliverables, and where scratch and build output go (``$TMPDIR``,
    ``$CARGO_TARGET_DIR``: core/hive_workspace ``task_session_env``, removed with the
    order). It names no command: nothing is to be cloned or checked out. *returns*: what
    the task returns (core/task_spec ``RETURNS``; None, a dispatch without a Task Spec,
    returns its commits). A writable repository of a task that returns no commits is one
    delivered from where the work is (core/task_spec ``delivers_in_place``): the agent
    commits on its branch and delivers it the repository's own way, and its commits do
    not come back."""
    if not order:
        return ""
    back = returns in (None, "commits")
    lines = ["Workspace (prepared for this task; every path below is relative to the workspace "
             "root, the directory this session starts in, never to a folder you `cd` into):"]
    for r in order.get("repos") or []:
        sha = str(r.get("sha") or "")[:12]
        if r.get("access") == "write" and back:
            lines.append(f"- {r['dir']}: {r['name']} at {sha} on branch {r['branch']}. Change code "
                         "and commit here; do not push, do not switch or reset the branch.")
        elif r.get("access") == "write":
            lines.append(f"- {r['dir']}: {r['name']} at {sha} on branch {r['branch']}. Change code "
                         "and commit here, then deliver the change the way this repository delivers "
                         "from its checkout (for example its code review command); do not push, do "
                         "not switch or reset the branch. Its commits do not come back to the "
                         "person's machine: what comes back is your result.")
        else:
            lines.append(f"- {r['dir']}: {r['name']} at {sha}, read-only. Do not commit here: "
                         "nothing in it comes back.")
    commits = (" except the commits on the branches above"
               if back and any(r.get("access") == "write" for r in order.get("repos") or []) else "")
    lines.append(f"- {order['outputs']}/ at the workspace root, next to Hive/: put documents, data "
                 "and other deliverables that do not go into a repository here. Nothing under Hive/ "
                 f"comes back{commits}, so never write a deliverable there (not as "
                 f"Hive/work/{order['work_id']}/{order['outputs']}/ either).")
    if back and order.get("upstream_command") is True \
            and any(r.get("access") == "write" for r in order.get("repos") or []):
        lines.append(_upstream_text(str(order["work_id"])))
    else:
        lines.append("Do not clone, fetch, pull or check out anything: the workspace is ready.")
    lines.append("Put scratch and build output (cargo, npm or pytest targets, virtual environments) "
                 "under $TMPDIR (this task's own temporary folder) or inside the repository's "
                 "folder above, never in /tmp by its literal path or next to the worktrees: what "
                 "lands there outlives the task and fills the Hive's disk. Where $CARGO_TARGET_DIR "
                 "is set, it is inside this task's folder: do not set another.")
    return "\n".join(lines) + "\n\n"


def upstream_command(work_id: str) -> str:
    """The command that brings a task's commits onto its upstream's newest commit
    (core/task_upstream), as every text that names it writes it."""
    return f'"$SWARM_BACKEND_BIN" py -m scripts.task_upstream {work_id}'


#: what follows the command wherever a task is told to run it: the tests on the new base, the
#: page walks (once: task_spec.PAGE_CHANGES),
#: and what the report says
AFTER_UPSTREAM = (
    "What passed on your change stands while it is still the same change: a check or a page walk asked for "
    "again reports its earlier pass, and runs only when a conflict made your change another one. Where both "
    "sides changed the same code files, run the tests that reach those files, never the whole check set. "
    "Replay your change's page walks there where this machine can (where it cannot, write \"not run here\" and why): "
    "outside a pipeline run that is the one time they are replayed. Say in your report "
    "which upstream commit your commits sit on.")


def _upstream_text(work_id: str) -> str:
    """What a task that returns commits is told about its upstream (only for a Hive whose
    backend has the command: the order says so, ``upstream_command``)."""
    return (f"Before your last turn ends, bring your commits onto the newest upstream: commit, then run "
            f"`{upstream_command(work_id)}`. It fetches each writable repository's own branch, puts your "
            "commits on its newest commit and names the files both sides changed; on a conflict it says how "
            "to go on: resolve it keeping what both sides meant. " + AFTER_UPSTREAM + " In a pipeline run, "
            "run it right before `land`: the landing then takes the run onto that commit and asks for the "
            "tests again only when its change is no longer the one they ran on. When it cannot fetch (a private remote this machine "
            "has no access to), it says so: write that in your report, and the commits come back on the commit "
            "they started from. Apart from that command do not clone, fetch, pull or check out anything: the "
            "workspace is ready.")


# ── facts ─────────────────────────────────────────────────────────────────────

_GIT_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C"}


def _git(cwd: str, *args: str) -> Optional[str]:
    """stdout of one read-only git command, or None when it failed. It runs in a
    repository the Hive's agent works in, with the environment and pins of the daemon's
    own git there (core/hive_workspace: no daemon secret, nothing the repository
    configures runs)."""
    from core.hive_workspace import GIT_SAFE_OPTS, git_env
    env = {**git_env(), **_GIT_ENV}
    try:
        p = process_group.run(["git", *GIT_SAFE_OPTS, "-c", "core.pager=cat", *args],
                           cwd=cwd, env=env, capture_output=True, timeout=GIT_TIMEOUT_S,
                           check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if p.returncode != 0:
        return None
    return p.stdout.decode("utf-8", "replace")


#: bytes of a ref's reflog read at most, from its end (the newest updates)
MAX_REFLOG_BYTES = 1 << 20


def _pulled_upstream(cwd: str, upstream: str, since: Optional[float]) -> Optional[str]:
    """The upstream commit the task started from, from the remote-tracking ref's own
    reflog (``old new who ts tz<TAB>message`` per update): the first update at or after
    ``since`` tells it — a clone/fetch/pull brought the task its start (its new value),
    anything else (the task's own push) moved away from it (its old value). None when
    no update came after ``since`` (the ref's current value is then the start), or the
    reflog does not say (none kept, a tag, no ``since``)."""
    if since is None:
        return None
    ref = upstream
    if ref == "refs/remotes/origin/HEAD":
        target = (_git(cwd, "symbolic-ref", "-q", ref) or "").strip()
        if not target.startswith("refs/remotes/origin/"):
            return None
        ref = target
    if not ref.startswith("refs/remotes/origin/"):
        return None                          # a tag: it does not move
    log = (_git(cwd, "rev-parse", "--git-path", f"logs/{ref}") or "").strip()
    if not log:
        return None
    raw = _read_tail(Path(cwd) / log)
    if raw is None:
        return None
    for line in raw.splitlines():            # oldest first
        head, _, message = line.partition("\t")
        parts = head.split()
        if len(parts) < 4 or not (_SHA_RE.fullmatch(parts[0]) and _SHA_RE.fullmatch(parts[1])):
            continue
        try:
            ts = int(parts[-2])
        except ValueError:
            continue
        if ts < since:
            continue
        value = parts[1] if message.startswith(("clone", "fetch", "pull")) else parts[0]
        if set(value) == {"0"}:
            # the task created this branch by pushing it: it started from the
            # remote's default branch
            default = (_git(cwd, "rev-parse", "--verify", "--quiet",
                            "refs/remotes/origin/HEAD^{commit}") or "").strip()
            return default if _SHA_RE.fullmatch(default) else None
        return value
    return None


def _read_tail(path: Path) -> Optional[str]:
    """The last MAX_REFLOG_BYTES of the file, from its first whole line; None when it
    cannot be read. The Hive's agent can put anything at that path: a FIFO would block
    a plain open() forever, so it is opened non-blocking and not through a symlink (a
    FIFO then reads as empty, a directory fails to read)."""
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(str(path), flags)
    except OSError:
        return None
    try:
        start = max(0, os.fstat(fd).st_size - MAX_REFLOG_BYTES)
        os.lseek(fd, start, os.SEEK_SET)
        data = os.read(fd, MAX_REFLOG_BYTES)
    except OSError:
        return None
    finally:
        os.close(fd)
    text = data.decode("utf-8", "replace")
    if start > 0:
        text = text.partition("\n")[2]      # the first line is cut
    return text


def _origin_key(origin: str) -> str:
    """An origin URL in the form ``_split`` reads: userinfo removed from ``https://``
    (a token clone); ``_split`` reads the ``git@`` and ``ssh://`` forms as they are."""
    o = origin.strip()
    m = re.fullmatch(r"https://[^/@\s]+@(.+)", o)
    if m:
        return "https://" + m.group(1)
    return o


def _inside(root: Path, path: Path) -> bool:
    try:
        return os.path.commonpath([str(root), str(path)]) == str(root)
    except ValueError:
        return False


def _numstat(out: str) -> tuple[list[dict[str, Any]], int, int, int]:
    """(files listed, total files, added, deleted) of ``git diff --numstat -z``."""
    files: list[dict[str, Any]] = []
    total = added = deleted = 0
    for entry in out.split("\0"):
        if not entry:
            continue
        parts = entry.split("\t", 2)
        if len(parts) != 3:
            continue
        a, d, path = parts
        a_n = int(a) if a.isdigit() else None        # "-" for a binary file
        d_n = int(d) if d.isdigit() else None
        total += 1
        added += a_n or 0
        deleted += d_n or 0
        if len(files) < MAX_FILES:
            files.append({"path": path[:300], "added": a_n, "deleted": d_n})
    return files, total, added, deleted


def _sha(cwd: str, *args: str) -> Optional[str]:
    out = (_git(cwd, *args) or "").strip()
    return out if _SHA_RE.fullmatch(out) else None


def is_ancestor(cwd: str, a: str, b: str) -> bool:
    """*a* is *b* or an ancestor of it (False too when git cannot tell)."""
    return _git(cwd, "merge-base", "--is-ancestor", a, b) is not None


#: a reflog entry of HEAD that only moved it to a commit made elsewhere: every other entry
#: is a commit made in this clone (a commit, a pick, a pipeline run's landing)
_MOVED_ONLY = re.compile(r"clone|checkout|reset|fetch|branch|initial pull|swarm: fast-forward"
                         r"|(?:pull|rebase)\b[^:]*\((?:start|finish|abort)\)|rebase finished"
                         r"|(?:pull|merge|rebase)\b.*: Fast-forward$")


def _made_here(cwd: str, base: str, head: str, earlier: Optional[str]) -> bool:
    """Whether one of ``base..head`` is the task's: a commit HEAD's reflog says was made in
    this clone, or *earlier* (the tip a correction round started at, an earlier round's
    commit)."""
    listed = set((_git(cwd, "rev-list", f"{base}..{head}") or "").split())
    if earlier in listed:
        return True
    for line in (_git(cwd, "log", "-g", "--no-show-signature", "--format=%H%x09%gs", "HEAD") or "").splitlines():
        sha, _, what = line.partition("\t")
        if sha in listed and not _MOVED_ONLY.match(what):
            return True
    return False


def run_base(cwd: str, start: str, ref: Optional[str], head: str = "HEAD",
             earlier: Optional[str] = None) -> Optional[str]:
    """The commit the task's own commits at *head* count from: where *head* leaves *start*
    (the commit the run started from) or, when the task took its upstream's newer commits
    in (``refs/remotes/origin/<ref>`` as last fetched here), where it leaves the upstream.
    None when they share no history. When all of *head* is on the upstream it is *head*
    itself (the task made nothing). A task that delivered commits of its own to the upstream
    (``_made_here``: one of those was made in this clone) counts from *start* all the same:
    better the upstream's commits listed with its own than its own left out. *earlier*:
    the tip a correction round started at. The upstream ref is the agent's to write: the
    Host checks the commits against its own fetch (core/hive_return ``_catch_up``)."""
    base = _sha(cwd, "merge-base", head, start)
    if base is None or not ref:
        return base
    fork = _sha(cwd, "merge-base", head, f"refs/remotes/origin/{ref}")
    if fork is None or fork == base or not is_ancestor(cwd, base, fork):
        return base
    if _made_here(cwd, base, fork, earlier):
        return base
    return fork


def unfinished_rebase(cwd: str) -> Optional[str]:
    """The branch (``refs/heads/...``) a rebase stopped half way was started on, else None:
    git moves it only when the rebase ends, so it still names every commit from before."""
    for name in ("rebase-merge", "rebase-apply"):
        d = (_git(cwd, "rev-parse", "--git-path", name) or "").strip()
        raw = _read_tail(Path(cwd) / d / "head-name") if d else None
        ref = (raw or "").strip()
        if re.fullmatch(r"refs/heads/[A-Za-z0-9_][A-Za-z0-9._/-]{0,199}", ref) and ".." not in ref \
                and _sha(cwd, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"):
            return ref
    return None


def _one(workspace: Path, repo: dict[str, Optional[str]], since: Optional[float] = None) -> dict[str, Any]:
    fact: dict[str, Any] = {"url": repo["url"], "ref": repo.get("ref"), "dir": repo["dir"],
                            "access": repo.get("access"),
                            "present": False, "origin_matches": None, "base": None,
                            "head": None, "commits": [], "commits_total": 0, "files": [],
                            "files_total": 0, "added": 0, "deleted": 0, "untracked": 0,
                            "pushed": "unknown", "error": None}
    # a work order's worktree is checked inside its own Hive/work/<id>/repos, where that
    # really is (core/hive_workspace ``work_path``: the order's directory in the hive-work
    # root when Hive/work/<id> is the link the Hive made, never another link)
    if repo["dir"].startswith("Hive/work/"):
        from core.hive_workspace import work_path
        repos = work_path(workspace, "/".join(repo["dir"].split("/")[:4]))
        if repos is None:
            fact["error"] = ERR_OUTSIDE
            return fact
        root = repos.resolve()
    else:
        root = (workspace / Path(*REPOS_ROOT)).resolve()
    target = (workspace / repo["dir"])
    try:
        real = target.resolve()
    except OSError:
        return fact
    if not _inside(root, real):
        fact["error"] = ERR_OUTSIDE
        return fact
    if not real.is_dir():
        return fact
    top = _git(str(real), "rev-parse", "--show-toplevel")
    if top is None or Path(top.strip()).resolve() != real:
        return fact                                    # not a repository of its own
    fact["present"] = True
    origin = _git(str(real), "config", "--get", "remote.origin.url")    # as written, no insteadOf
    fact["origin_matches"] = bool(origin) and _same_repo(_origin_key(origin), repo["url"])
    if not fact["origin_matches"]:
        return fact                                    # not the declared repository
    at = "HEAD"
    if repo["dir"].startswith("Hive/work/"):
        from core import task_upstream
        why = task_upstream.last_error(workspace, repo["dir"])
        if why:
            fact["upstream_error"] = why             # the newest upstream was asked for, not reached
        stopped = unfinished_rebase(str(real))
        if stopped is not None:
            at = fact["head_ref"] = stopped          # whole, as it was before the rebase
    fact["head"] = _sha(str(real), "rev-parse", "--verify", "--quiet", at)
    ref = repo.get("ref")
    candidates = [f"refs/remotes/origin/{ref}", f"refs/tags/{ref}"] if ref else ["refs/remotes/origin/HEAD"]
    upstream = None
    for c in candidates:
        if _git(str(real), "rev-parse", "--verify", "--quiet", c + "^{commit}") is not None:
            upstream = c
            break
    if fact["head"] is None:
        fact["error"] = ERR_NO_HEAD
        return fact
    declared = repo.get("sha")
    began = repo.get("base")
    if declared and began:
        # a correction round: its commits count from where the run started, not from
        # where this round started (the earlier round's tip), so they hold every round's;
        # a base not here is said, never replaced by the round's own start
        if _git(str(real), "cat-file", "-e", f"{began}^{{commit}}") is None:
            fact["error"] = ERR_NO_COMMIT
            return fact
        start = began
    elif declared:
        # the host's commit the task was told to start from; not fetched = said, never
        # replaced by a guess from the remote
        if _git(str(real), "cat-file", "-e", f"{declared}^{{commit}}") is None:
            fact["error"] = ERR_NO_COMMIT
            return fact
        start = declared
    elif upstream is None:
        fact["error"] = ERR_NO_REF
        return fact
    else:
        start = _pulled_upstream(str(real), upstream, since) or upstream
    # a task pinned to the host's commit: its upstream's newer commits it took in are not its own
    base = run_base(str(real), start, ref, at, declared if began else None) if declared \
        else _sha(str(real), "merge-base", at, start)
    if base is None:
        fact["error"] = ERR_NO_HISTORY
        return fact
    fact["base"] = base
    count = (_git(str(real), "rev-list", "--count", f"{base}..{at}") or "").strip()
    fact["commits_total"] = int(count) if count.isdigit() else 0
    listed = _git(str(real), "rev-list", f"--max-count={MAX_COMMITS}", f"{base}..{at}") or ""
    fact["commits"] = [s for s in listed.split() if _SHA_RE.fullmatch(s)]
    # commits only, tree against tree: the working tree is never read (module doc)
    diff = _git(str(real), "diff", "--numstat", "-z", "--no-renames", "--no-ext-diff",
                "--no-textconv", base, at)
    if diff is None:
        fact["error"] = ERR_DIFF
    else:
        fact["files"], fact["files_total"], fact["added"], fact["deleted"] = _numstat(diff)
    untracked = _git(str(real), "ls-files", "--others", "--exclude-standard", "-z")
    fact["untracked"] = sum(1 for e in (untracked or "").split("\0") if e)
    if fact["commits_total"] == 0:
        fact["pushed"] = "nothing_to_push"
    else:
        remote = _git(str(real), "branch", "-r", "--contains", at)
        fact["pushed"] = "unknown" if remote is None else ("yes" if remote.strip() else "no")
    return fact


def repo_facts(workspace: str, repos: Iterable[dict[str, Optional[str]]],
               since: Optional[float] = None) -> list[dict[str, Any]]:
    """What the task did to each declared repository (one entry each, in order). A
    repository whose read fails carries ``error``; the others are unaffected."""
    ws = Path(workspace)
    out = []
    for r in repos:
        try:
            out.append(_one(ws, r, since))
        except Exception as exc:  # noqa: BLE001 — one repository never hides the others
            out.append({"url": r.get("url"), "ref": r.get("ref"), "dir": r.get("dir"),
                        "present": None, "error": ERROR_UNREADABLE})
            logger.warning("task_repos: reading %s failed (%s)", r.get("dir"), type(exc).__name__)
    return out
