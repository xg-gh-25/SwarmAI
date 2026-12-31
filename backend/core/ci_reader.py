"""ci_reader — what CI concluded for one commit of one repository (the ship loop's CI reader).

Design docs/design/2026-12-01-ship-loop.md §4.2 and §8 part B. Keyed by repository and
**full** sha, with no side effects: ``read`` only asks. ``failed_log`` is the one call that
writes, and only the file it is asked for.

Two readers, chosen by ``[ship] ci`` (``repo_pipeline_config.ship_settings``):

- ``github-actions`` (default): ``gh -R <owner>/<name> run list --commit <sha> --json ...``.
  The repository comes from *repo*'s ``origin`` remote (``<host>/<owner>/<name>`` for a host
  other than github.com), never from the cwd. A host other than github.com is asked only
  when gh is logged in to it (its ``hosts.yml``) or an enterprise token is set; any other
  host (an internal git server) is ``wait`` at once with that reason, as gh would wait out
  its whole timeout there for every pending sha. Only runs whose ``headSha`` equals the full
  sha count, never a prefix. When one workflow file has several runs on the sha (a rerun,
  or a run of another event), its newest (``createdAt``, then id) decides; two workflow
  files that share a name are two workflows, and both must succeed. Only the
  ``ci_workflows`` decide; the other workflows are listed in ``runs`` and decide nothing.
- any other value: a repo-declared command, split like a shell line but run without a
  shell, in the repository root, with the sha as its last argument and a minimal
  environment (``_COMMAND_ENV``: no tokens or keys of the daemon; a CLI it calls reads
  its own credentials from its config). It exits 0 and prints exactly one line
  ``pass|fail|wait [<http(s) url>]`` (mapped to success | red | wait). Anything else is
  ``wait`` with a problem.

State per required workflow (newest run), then for the commit:

    completed + success                 -> success
    completed + failure                 -> red
    completed + cancelled               -> superseded (a newer push replaced the run)
    completed + any other conclusion    -> infra (startup_failure, timed_out, neutral, ...)
    not completed, or no run yet        -> wait

    commit: red > infra > wait > superseded > success (success only when every required
    workflow succeeded). ``cancelled`` never maps to red.

Every subprocess runs in its own process group with a bounded timeout that only guards a
hang; at the timeout the whole group is killed (``core.process_group.run``), so
nothing it started outlives the pass. A timeout, a gh error or an answer that is not the
expected JSON is ``wait`` with a problem, never ``red``. CI output is
data: nothing from it is interpreted; its strings are recorded, and a failed log goes to a
file whose path is returned. ``problems`` never carry CI-written text (a command's output, a
log); a gh error carries gh's own first stderr line. A sha that is not 40 or 64 hex digits is
a caller error (ValueError), so it can never match by prefix or reach gh or a command as a
flag.

``run_workflow`` says which workflow file one run ran (``gh api .../runs/<id>``: ``path``),
so core/ship_ci can read that file at the commit and know a job of one run is the same job
as one of another.
``run_jobs`` lists one run's jobs, of every attempt (``gh api .../runs/<id>/jobs
?filter=all``): name, attempt, status, conclusion and how many steps ran. It only asks, and
raises CiReadError when the answer is not the whole list in the expected shape (core/ship_ci
tells a job no runner picked up from one that ran and failed with it, so a partial list
must never pass for a whole one).
``branch_runs`` lists the newest runs of one workflow file on one branch, whatever started
them but a pull request (core/ship_ci's watched workflows, which belong to no push).

Synchronous; async callers wrap it in ``asyncio.to_thread``.

Public: ``read``, ``conclude``, ``run_jobs``, ``run_workflow``, ``branch_runs``,
``failed_log``, ``CiRun``, ``CiBranchRun``, ``CiJob``, ``CiWorkflow``, ``CiResult``, ``CiReadError``, ``STATES``.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shlex
import subprocess
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Union
from urllib.parse import quote, urlsplit

from core import process_group
from core.repo_pipeline_config import GITHUB_ACTIONS, ShipSettings

logger = logging.getLogger(__name__)

STATES = ("success", "superseded", "red", "infra", "wait")
_PRECEDENCE = ("red", "infra", "wait", "superseded")   # the first one present decides

GIT_TIMEOUT_S = 10
GH_TIMEOUT_S = 30
COMMAND_TIMEOUT_S = 60
LOG_TIMEOUT_S = 120

_RUN_FIELDS = "databaseId,workflowName,workflowDatabaseId,conclusion,status,url,headSha,createdAt"
_RUN_LIMIT = "100"
_SHA_RE = re.compile(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}")
_LINE_RE = re.compile(r"(pass|fail|wait)(?: (https?://\S{1,2000}))?")
_COMMAND_STATE = {"pass": ("completed", "success"), "fail": ("completed", "failure"),
                  "wait": ("in_progress", "")}
_SEGMENT_RE = re.compile(r"[A-Za-z0-9_.][A-Za-z0-9_.-]{0,99}")
_HOST_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}")
_SCP_RE = re.compile(r"(?:[^@/:]+@)?(?P<host>[^/:]+):(?P<path>[^/].*)")
# what the repo-declared command sees of the daemon's environment: locale, paths, temp dirs
# and what Windows needs to start a process; never a token or key (an allowlist, so a
# secret added to the daemon's environment later is not passed on either)
_COMMAND_ENV = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "LANGUAGE", "TZ", "TMPDIR", "TEMP",
                "TMP", "SYSTEMROOT", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "WINDIR",
                "USERPROFILE", "APPDATA", "LOCALAPPDATA")


class CiReadError(RuntimeError):
    """``failed_log`` could not save the log, or ``run_jobs`` / ``branch_runs`` could not list
    the jobs or runs (gh failed, timed out, answered something else, or no GitHub origin)."""


@dataclass(frozen=True)
class CiRun:
    """One workflow's newest run on the sha (or the command reader's one answer)."""
    id: Optional[int]
    workflow: str
    conclusion: str          # "" while the run is not completed
    status: str
    url: str


@dataclass(frozen=True)
class CiJob:
    """One job of one attempt of a run, as GitHub lists it. ``steps``: how many steps the
    job has (0: it never started, no runner picked it up). ``name`` is CI text (the
    workflow file's job name): compared, never shown unchecked."""
    name: str
    attempt: int
    status: str
    conclusion: str          # "" while the job is not completed
    steps: int


@dataclass(frozen=True)
class CiWorkflow:
    """The workflow file one run ran (``path``, from the repository root, as GitHub names
    it: a dynamic run's is not a file)."""
    path: str


@dataclass(frozen=True)
class CiBranchRun:
    """One run of a workflow file on a branch, at its newest attempt."""
    id: int
    attempt: int
    conclusion: str          # "" while the run is not completed
    status: str
    url: str
    sha: str


@dataclass(frozen=True)
class CiResult:
    """``state`` is one of ``STATES``; ``runs`` the newest run per workflow, by workflow
    name; ``required`` the workflows that decide (for the command reader, the command);
    ``problems`` why the answer is ``wait`` when the reader could not read CI."""
    state: str
    runs: list = field(default_factory=list)          # list[CiRun]
    required: list = field(default_factory=list)      # list[str]
    problems: list = field(default_factory=list)      # list[str]


# ── the mapping (§4.2) ──────────────────────────────────────────────────────────────

def _run_state(run: CiRun) -> str:
    if (run.status or "").lower() != "completed":
        return "wait"
    conclusion = (run.conclusion or "").lower()
    if conclusion == "success":
        return "success"
    if conclusion == "failure":
        return "red"
    if conclusion == "cancelled":
        return "superseded"
    return "infra"


def conclude(runs: list, required: list) -> str:
    """The commit's state from *runs* (newest run per workflow) for the *required*
    workflows: red > infra > wait > superseded > success. Every run listed under a
    required name counts (two workflow files may share a name). A required workflow with
    no run is wait; with nothing required, wait (nothing can be green)."""
    if not required:
        return "wait"
    states = set()
    for name in required:
        mine = {_run_state(r) for r in runs if r.workflow == name}
        states |= mine or {"wait"}
    for state in _PRECEDENCE:
        if state in states:
            return state
    return "success"


# ── subprocess seams ────────────────────────────────────────────────────────────────

def _env() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1",
               NO_COLOR="1", GH_PAGER="cat", PAGER="cat")
    return env


def _command_env() -> dict:
    env = {k: v for k, v in os.environ.items() if k in _COMMAND_ENV or k.startswith("LC_")}
    env.update(NO_COLOR="1", GIT_OPTIONAL_LOCKS="0")
    return env


def _bounded(argv: list, *, timeout: float, env: dict, cwd: Optional[str] = None,
             stdout=None, stderr=None, stdin=None) -> subprocess.CompletedProcess:
    """Run *argv* in its own process group (core/process_group): at *timeout* kill the group
    and raise TimeoutExpired; an exception in the caller and the daemon's shutdown kill it too,
    and what it leaves in its group after a normal end is ended. *stdout* / *stderr*: a binary
    file to stream into, or ``subprocess.DEVNULL`` (else captured). *stdin*: a binary file to
    read from (else nothing)."""
    return process_group.run(argv, cwd=cwd, env=env,
                             stdin=stdin if stdin is not None else subprocess.DEVNULL,
                             stdout=stdout if stdout is not None else subprocess.PIPE,
                             stderr=stderr if stderr is not None else subprocess.PIPE,
                             timeout=timeout, grace=0)


def _gh(args: list, *, timeout: float, stdout=None) -> subprocess.CompletedProcess:
    """The one place gh runs (tests stub it). *stdout*: a binary file to stream into."""
    return _bounded(["gh", *args], timeout=timeout, env=_env(), stdout=stdout)


def _first_line(raw: Optional[bytes]) -> str:
    text = (raw or b"").decode("utf-8", "replace").strip().splitlines()
    line = text[0] if text else ""
    return "".join(ch for ch in line if ch.isprintable())[:160]


def _gh_repo(repo: Union[str, Path]) -> tuple[Optional[str], Optional[str]]:
    """(``[host/]owner/name`` of *repo*'s origin, None) or (None, the problem)."""
    try:
        p = _bounded(["git", "-C", str(repo), "remote", "get-url", "origin"],
                     timeout=GIT_TIMEOUT_S, env=_env())
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"git could not read the origin remote ({type(exc).__name__})"
    if p.returncode != 0:
        return None, "the repository has no origin remote"
    slug = _slug(p.stdout.decode("utf-8", "replace").strip())
    if slug is None:            # the URL itself is not echoed: it may carry a token
        return None, "the origin remote is not a <host>/<owner>/<name> repository URL"
    return slug, None


def _slug(url: str) -> Optional[str]:
    if "://" in url:
        parts = urlsplit(url)
        if parts.scheme.lower() not in ("https", "http", "ssh", "git"):
            return None
        host, path = parts.hostname or "", parts.path
    else:
        m = _SCP_RE.fullmatch(url)
        if not m:
            return None
        host, path = m.group("host"), m.group("path")
    segs = [s for s in path.strip("/").split("/") if s]
    if len(segs) != 2:
        return None
    owner, name = segs[0], segs[1].removesuffix(".git")
    if not (_HOST_RE.fullmatch(host) and _SEGMENT_RE.fullmatch(owner)
            and _SEGMENT_RE.fullmatch(name)) or name in (".", ".."):
        return None
    host = host.lower()
    return f"{owner}/{name}" if host == "github.com" else f"{host}/{owner}/{name}"


def _full_sha(sha: str) -> str:
    if not isinstance(sha, str) or not _SHA_RE.fullmatch(sha):
        raise ValueError("ci_reader needs a full commit sha (40 or 64 hex digits)")
    return sha.lower()


# ── the readers ─────────────────────────────────────────────────────────────────────

def read(repo: Union[str, Path], sha: str, settings: ShipSettings) -> CiResult:
    """What CI concluded for *sha* in the repository at *repo*, under *settings* (the
    ``[ship]`` table read at ``origin/<branch>``). Raises ValueError when *sha* is not a
    full sha; every other failure is ``wait`` with a problem."""
    sha = _full_sha(sha)
    if settings.ci == GITHUB_ACTIONS:
        return _read_github(repo, sha, list(settings.ci_workflows))
    return _read_command(repo, sha, settings.ci)


def _waiting(required: list, problem: str, runs: Optional[list] = None) -> CiResult:
    return CiResult("wait", runs or [], required, [problem])


def _parse_runs(raw: bytes) -> Optional[list]:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError):
        return None
    if not isinstance(data, list):
        return None
    out = []
    for item in data:
        if not isinstance(item, dict):
            return None
        run_id, created, flow = item.get("databaseId"), item.get("createdAt"), \
            item.get("workflowDatabaseId")
        texts = [item.get(k) for k in ("workflowName", "status", "url", "headSha")]
        conclusion = item.get("conclusion") or ""
        if (not all(isinstance(n, int) and not isinstance(n, bool) for n in (run_id, flow))
                or not all(isinstance(t, str) for t in texts)
                or not isinstance(conclusion, str) or not isinstance(created, str)):
            return None
        try:
            when = datetime.fromisoformat(created.replace("Z", "+00:00"))
        except ValueError:
            return None
        if when.tzinfo is None:          # gh answers in UTC; never compare naive with aware
            when = when.replace(tzinfo=timezone.utc)
        out.append((when, run_id, flow, item["headSha"],
                    CiRun(run_id, item["workflowName"], conclusion, item["status"], item["url"])))
    return out


#: the token variables gh reads for a GitHub Enterprise host it has no hosts.yml entry for
_ENTERPRISE_TOKENS = ("GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")
_HOSTS_KEY = re.compile(r"^([A-Za-z0-9][A-Za-z0-9.-]*):\s*$")


def _gh_config_dir() -> Path:
    """Where gh keeps its config, the way gh looks it up: ``GH_CONFIG_DIR``, then
    ``$XDG_CONFIG_HOME/gh``, then ``%AppData%/GitHub CLI`` on Windows, then ``~/.config/gh``."""
    if os.environ.get("GH_CONFIG_DIR"):
        return Path(os.environ["GH_CONFIG_DIR"])
    if os.environ.get("XDG_CONFIG_HOME"):
        return Path(os.environ["XDG_CONFIG_HOME"]) / "gh"
    if os.name == "nt" and os.environ.get("AppData"):
        return Path(os.environ["AppData"]) / "GitHub CLI"
    return Path.home() / ".config" / "gh"


def _gh_knows(host: str) -> bool:
    """Whether gh can read *host*'s Actions: github.com always; another host only when gh
    is logged in to it (a top-level key of its ``hosts.yml``) or an enterprise token is
    set. Any other host (an internal git server, GitLab) is not a GitHub host: asking gh
    there waits for its whole timeout on a port nobody answers."""
    if host == "github.com" or any(os.environ.get(n) for n in _ENTERPRISE_TOKENS):
        return True
    try:
        text = (_gh_config_dir() / "hosts.yml").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return any((m := _HOSTS_KEY.match(line)) and m.group(1).lower() == host
               for line in text.splitlines())


def _read_github(repo, sha: str, required: list) -> CiResult:
    slug, problem = _gh_repo(repo)
    if slug is None:
        return _waiting(required, problem)
    host = slug.split("/")[0] if slug.count("/") == 2 else "github.com"
    if not _gh_knows(host):
        return _waiting(required, f"the origin's host {host} is not a GitHub host gh is logged "
                                  "in to: set a CI command for this repository")
    try:
        p = _gh(["run", "list", "-R", slug, "--commit", sha, "--limit", _RUN_LIMIT,
                 "--json", _RUN_FIELDS], timeout=GH_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return _waiting(required, f"gh run list timed out after {GH_TIMEOUT_S}s")
    except (OSError, subprocess.SubprocessError) as exc:
        return _waiting(required, f"gh could not run ({type(exc).__name__})")
    if p.returncode != 0:
        return _waiting(required, f"gh run list exited {p.returncode}: {_first_line(p.stderr)}")
    parsed = _parse_runs(p.stdout or b"")
    if parsed is None:
        return _waiting(required, "gh run list did not answer with the expected JSON")
    newest: dict[tuple, tuple] = {}      # (workflow name, workflow file id) -> newest run
    for when, run_id, flow, head, run in parsed:
        if head.lower() != sha:          # the full sha, never a prefix
            continue
        key, order = (run.workflow, flow), (when, run_id)
        if key not in newest or order > newest[key][0]:
            newest[key] = (order, run)
    runs = [newest[k][1] for k in sorted(newest)]
    return CiResult(conclude(runs, required), runs, required, [])


def _read_command(repo, sha: str, command: str) -> CiResult:
    required = [command]
    try:
        argv = shlex.split(command)
    except ValueError:
        argv = []
    if not argv:
        return _waiting(required, "the [ship] ci command is not a command line")
    try:
        p = _bounded([*argv, sha], cwd=str(repo), timeout=COMMAND_TIMEOUT_S,
                     env=_command_env())
    except subprocess.TimeoutExpired:
        return _waiting(required, f"the [ship] ci command timed out after {COMMAND_TIMEOUT_S}s")
    except (OSError, subprocess.SubprocessError) as exc:
        return _waiting(required, f"the [ship] ci command could not run ({type(exc).__name__})")
    if p.returncode != 0:
        return _waiting(required, f"the [ship] ci command exited {p.returncode}")
    lines = [ln.strip() for ln in (p.stdout or b"").decode("utf-8", "replace").splitlines()
             if ln.strip()]
    m = _LINE_RE.fullmatch(lines[0]) if len(lines) == 1 else None
    if m is None:                        # its output is not echoed: CI output is data
        return _waiting(required, "the [ship] ci command did not print one "
                                  "'pass|fail|wait <http(s) url>' line")
    status, conclusion = _COMMAND_STATE[m.group(1)]
    runs = [CiRun(None, command, conclusion, status, m.group(2) or "")]
    return CiResult(conclude(runs, required), runs, required, [])


# ── a run's jobs ───────────────────────────────────────────────────────────────────

#: the most jobs one run's listing may hold: one page of GitHub's jobs API
MAX_JOBS = 100


def _api(repo: Union[str, Path], route: str) -> bytes:
    """``gh api`` of *route* (after ``repos/<owner>/<name>/``) on *repo*'s origin: its
    stdout. Raises CiReadError when gh cannot answer."""
    slug, problem = _gh_repo(repo)
    if slug is None:
        raise CiReadError(problem)
    parts = slug.split("/")
    host, owner_name = (parts[0], "/".join(parts[1:])) if len(parts) == 3 else ("github.com", slug)
    if not _gh_knows(host):
        raise CiReadError(f"the origin's host {host} is not a GitHub host gh is logged in to")
    args = ["api", *(["--hostname", host] if host != "github.com" else []),
            f"repos/{owner_name}/{route}"]
    try:
        p = _gh(args, timeout=GH_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        raise CiReadError(f"gh api timed out after {GH_TIMEOUT_S}s") from None
    except (OSError, subprocess.SubprocessError) as exc:
        raise CiReadError(f"gh could not run ({type(exc).__name__})") from None
    if p.returncode != 0:
        raise CiReadError(f"gh api exited {p.returncode}: {_first_line(p.stderr)}")
    return p.stdout or b""


def run_workflow(repo: Union[str, Path], run_id) -> CiWorkflow:
    """Which workflow file run *run_id* ran (``CiWorkflow``). Raises CiReadError when gh
    cannot answer or the answer is not the expected JSON; ValueError for a run id that is
    not a positive integer."""
    raw = _api(repo, f"actions/runs/{_run_id(run_id)}")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError):
        data = None
    path = data.get("path") if isinstance(data, dict) else None
    if not isinstance(path, str) or not path:
        raise CiReadError("gh api did not answer with the expected run JSON")
    return CiWorkflow(path.split("@", 1)[0])


#: the newest runs one ``branch_runs`` lists
MAX_BRANCH_RUNS = 50


def branch_runs(repo: Union[str, Path], workflow: str, branch: str) -> "list[CiBranchRun]":
    """The runs of workflow file *workflow* on *branch*, newest first, among its last
    ``MAX_BRANCH_RUNS``, whatever started them but a pull request (one from a fork can carry
    the same branch name). Raises CiReadError when gh cannot answer or the answer is not the
    expected JSON."""
    raw = _api(repo, f"actions/workflows/{quote(workflow, safe='')}/runs?branch={quote(branch, safe='')}"
                     f"&exclude_pull_requests=true&per_page={MAX_BRANCH_RUNS}")
    runs = _parse_branch_runs(raw, branch)
    if runs is None:
        raise CiReadError("gh api did not answer with the expected runs JSON")
    return runs


def _parse_branch_runs(raw: bytes, branch: str) -> Optional[list]:
    """The runs on *branch* no pull request started, newest first (a run's id grows with
    its creation); None when the answer is not the expected JSON."""
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError):
        return None
    items = data.get("workflow_runs") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return None
    out = []
    for item in items:
        if not isinstance(item, dict):
            return None
        run_id, attempt = item.get("id"), item.get("run_attempt", 1)
        event, status, url, sha = (item.get(k) for k in ("event", "status", "html_url", "head_sha"))
        conclusion = item.get("conclusion") or ""
        if (not all(isinstance(n, int) and not isinstance(n, bool) and n > 0 for n in (run_id, attempt))
                or not all(isinstance(t, str) for t in (event, status, url, sha, conclusion))
                or not _SHA_RE.fullmatch(sha)):
            return None
        if item.get("head_branch") == branch and not event.startswith("pull_request"):
            out.append(CiBranchRun(run_id, attempt, conclusion, status, url, sha.lower()))
    return sorted(out, key=lambda r: r.id, reverse=True)


def run_jobs(repo: Union[str, Path], run_id) -> list:
    """Every job of every attempt of run *run_id* in *repo*'s origin (``CiJob``). Raises
    CiReadError when gh cannot answer, the answer is not the expected JSON, or it is not
    the whole list (more jobs than one page holds); ValueError for a run id that is not a
    positive integer."""
    raw = _api(repo, f"actions/runs/{_run_id(run_id)}/jobs?filter=all&per_page={MAX_JOBS}")
    jobs = _parse_jobs(raw)
    if jobs is None:
        raise CiReadError("gh api did not answer with the expected jobs JSON")
    return jobs


def _parse_jobs(raw: bytes) -> Optional[list]:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    items, total = data.get("jobs"), data.get("total_count")
    if not isinstance(items, list) or not isinstance(total, int) or isinstance(total, bool) \
            or total != len(items):
        return None                  # not the whole list: never decide on part of it
    out = []
    for item in items:
        if not isinstance(item, dict):
            return None
        name, status, steps = item.get("name"), item.get("status"), item.get("steps")
        attempt = item.get("run_attempt", 1)
        conclusion = item.get("conclusion") or ""
        if (not isinstance(name, str) or not isinstance(status, str)
                or not isinstance(conclusion, str) or not isinstance(steps, list)
                or not isinstance(attempt, int) or isinstance(attempt, bool)):
            return None
        out.append(CiJob(name, attempt, status, conclusion, len(steps)))
    return out


# ── the failed jobs' log ────────────────────────────────────────────────────────────

def _run_id(run_id) -> int:
    if isinstance(run_id, bool):
        raise ValueError("run_id must be a positive integer")
    if isinstance(run_id, str) and run_id.isascii() and run_id.isdigit():
        run_id = int(run_id)
    if not isinstance(run_id, int) or run_id <= 0:
        raise ValueError("run_id must be a positive integer")
    return run_id


def failed_log(repo: Union[str, Path], run_id, dest_dir: Union[str, Path]) -> Path:
    """Save ``gh run view <run_id> --log-failed`` of *repo*'s origin to a file in
    *dest_dir* and return its path (``ci-run-<id>-failed.log``). The text is never
    returned or read here: the caller hands on the location, as CI output (data), or its
    end with credentials redacted (core/return_ways ``red_text``). Raises
    CiReadError when gh fails or times out (no file is left), ValueError for a run id
    that is not a positive integer."""
    run_id = _run_id(run_id)
    slug, problem = _gh_repo(repo)
    if slug is None:
        raise CiReadError(problem)
    dest = Path(dest_dir)
    final = dest / f"ci-run-{run_id}-failed.log"
    tmp: Optional[Path] = None
    try:
        dest.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(dir=dest, prefix=f".{final.name}.", suffix=".tmp")
        tmp = Path(name)
        with os.fdopen(fd, "wb") as fh:  # one temp file per call: concurrent saves never share
            p = _gh(["run", "view", str(run_id), "--log-failed", "-R", slug],
                    timeout=LOG_TIMEOUT_S, stdout=fh)
        if p.returncode != 0:
            raise CiReadError(f"gh run view exited {p.returncode}: {_first_line(p.stderr)}")
        os.replace(tmp, final)
    except subprocess.TimeoutExpired:
        raise CiReadError(f"gh run view timed out after {LOG_TIMEOUT_S}s") from None
    except (OSError, subprocess.SubprocessError) as exc:
        raise CiReadError(f"the log could not be saved ({type(exc).__name__})") from None
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
    return final
