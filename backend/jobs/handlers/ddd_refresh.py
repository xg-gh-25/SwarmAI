"""Scheduled S4 scan for architecture drift in project-bound repositories.

The job reads complete recent commit records and hands them to ``s4_code``. It no
longer writes DDD proposal files or edits governed content.

A repository that fails is recorded and left unmarked, so its commits are read at the next
scan, and the others are still read; the job then reads as failed and names it. An error
of the account or the network (``_hits_every_repository``) stops the job.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

from core.aws_account import model_refused
from core.ddd_bindings import governed_repo_roots
from core.ingestion.sources.s4_code import extract_commits
from core.ingestion.unreachable import model_unreachable
from jobs.paths import PROJECTS_DIR, SWARMWS

logger = logging.getLogger(__name__)

_GIT_TIMEOUT = 30
_GIT_ENV = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}
# A repository never scanned before: the job runs weekly, so a week and a day.
FIRST_SCAN_DAYS = 8
FIRST_SCAN = f"{FIRST_SCAN_DAYS} days ago"


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    done = subprocess.run(["git", *args], cwd=repo, capture_output=True,  # lifetime: a short local git command; starts no long-lived children
                          timeout=_GIT_TIMEOUT, env=_GIT_ENV)
    return subprocess.CompletedProcess(done.args, done.returncode, _text(done.stdout), _text(done.stderr))


def _text(output: bytes) -> str:
    """Git's output as text. A diff holds the files' own bytes: one that is not UTF-8 does
    not fail the repository, and a lone carriage return inside a line stays one (text mode
    would start a new line there, which s4_code could take for the next file's diff)."""
    return output.decode("utf-8", errors="replace").replace("\r\n", "\n")


def _git_output(repo: Path, *args: str) -> str:
    """The output of a git command that must succeed: a commit that could not be read is
    a failure of its repository, never a commit that was not there."""
    done = _git(repo, *args)
    if done.returncode != 0:
        raise RuntimeError(f"git {args[0]} failed ({done.returncode}): {done.stderr.strip()[:200]}")
    return done.stdout


def _recent_commits(repo: Path, since: str = FIRST_SCAN, *,
                    after: str | None = None) -> list[dict[str, Any]]:
    """Complete patches of the commits after *after* (a commit this scan already read),
    else since *since*; the rehearsal replay passes its own *since*."""
    listed = _git_output(repo, "log", f"{after}..HEAD" if after else f"--since={since}",
                         "--format=%H")
    # no colour and short submodules whatever the person's git config says: s4_code finds
    # each file's diff by its first line
    return [{"sha": sha, "repository": str(repo),
             "record": _git_output(repo, "show", "--format=fuller", "--no-ext-diff",
                                   "--no-color", "--submodule=short", sha)}
            for sha in (line.strip() for line in listed.splitlines()) if sha]


def _state_path() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / "state" / "s4_scanned.json"


def _read_state(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _write_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _scanned() -> dict[str, Any]:
    """{repository: {"head": the last commit read, "at": when}} of earlier scans."""
    return _read_state(_state_path())


def _mark_scanned(repo: Path, head: str, at: str) -> None:
    state = _scanned()
    state[str(repo)] = {"head": head, "at": at}
    _write_state(_state_path(), state)


def _first_scans(repos: list[Path], scanned: dict[str, Any]) -> dict[str, dict[str, str]]:
    """{repository: {"at": where its first scan starts}} of the *repos* never *scanned*.
    The start is kept from the first try: a first scan that failed is read again from
    there, not from FIRST_SCAN before the retry, which would skip most of its commits."""
    from datetime import datetime, timedelta, timezone
    path = _state_path().with_name("s4_first_scan.json")
    known = _read_state(path)
    start = {"at": (datetime.now(timezone.utc) - timedelta(days=FIRST_SCAN_DAYS)).isoformat()}
    waiting = {str(repo): known.get(str(repo)) or start for repo in repos if str(repo) not in scanned}
    if waiting != known:
        _write_state(path, waiting)
    return waiting


def _new_commits(repo: Path, seen: dict[str, Any] | None) -> tuple[list[dict[str, Any]], str | None]:
    """(the commits since the last scan of *repo*, its HEAD now). The last scan's head
    bounds it exactly while it is still an ancestor of HEAD; after a rewrite of history
    the time of the last scan does; a repository never scanned starts at FIRST_SCAN.
    (The job runs weekly: a fixed "24 hours" read one day in seven.)"""
    head = _git(repo, "rev-parse", "HEAD")
    if head.returncode != 0:
        if _git(repo, "symbolic-ref", "-q", "HEAD").returncode == 0:
            return [], None                     # a branch with no commit yet
        raise RuntimeError(f"git cannot read HEAD: {head.stderr.strip()[:200]}")
    head_sha = head.stdout.strip()
    last = (seen or {}).get("head")
    if last and _git(repo, "merge-base", "--is-ancestor", str(last), "HEAD").returncode == 0:
        return _recent_commits(repo, after=str(last)), head_sha
    return _recent_commits(repo, since=str((seen or {}).get("at") or FIRST_SCAN)), head_sha


def _hits_every_repository(exc: Exception) -> bool:
    """Whether *exc* is the account's or the network's (credentials, region, a model this
    account may not call, no connection), so that every other repository would meet it. A
    throttled call or a connection lost midway is not: the next one may pass."""
    return model_unreachable(exc) or model_refused(exc)


def _failure_summary(failures: list[dict[str, str]], checked: int, stopped: str = "") -> str:
    """The failed repositories by name first (an alert shows only the start), then what
    *stopped* the job, if anything did, then why each failed."""
    repositories = list(dict.fromkeys(f["repository"] for f in failures))
    return (f"{len(repositories)} of {checked} repositories failed: "
            + ", ".join(Path(r).name for r in repositories) + ". "
            + (f"Then the job stopped: {stopped}. " if stopped else "")
            + "Their commits are read again at the next run. "
            + "; ".join(f"{f['repository']} ({f['project']}): {f['reason']}" for f in failures))


def run_ddd_refresh() -> dict[str, Any]:
    """Run S4 for every bound repo over the commits since its last scan; a repo's scan
    is marked done only after its commits were handed to S4 for every project that binds
    it. A repository that fails is left unmarked and named in the result, whose status is
    then ``failed``; an error every repository would meet is raised, and stops the job."""
    from datetime import datetime, timezone
    if not PROJECTS_DIR.is_dir():
        return {"status": "skipped", "reason": "no Projects/ directory"}
    bound = [(project_dir.name, repo) for project_dir in sorted(PROJECTS_DIR.iterdir())
             if project_dir.is_dir() and not project_dir.name.startswith(".")
             for repo in governed_repo_roots(project_dir)]
    repositories = len({repo for _project, repo in bound})
    commits = queued = 0
    scanned = _scanned()
    scanned = {**scanned, **_first_scans([repo for _project, repo in bound], scanned)}
    unread = Counter(repo for _project, repo in bound)   # projects still to read each repo
    first_read: dict[Path, tuple[str, str]] = {}         # {repo: (its HEAD, when)}
    failures: list[dict[str, str]] = []
    for project, repo in bound:
        try:
            started = datetime.now(timezone.utc).isoformat()
            rows, head = _new_commits(repo, scanned.get(str(repo)))
            commits += len(rows)
            queued += len(extract_commits(
                rows, workspace=SWARMWS, project_hint=project,
                project_snapshot={"project": project, "repo": str(repo)}))
            unread[repo] -= 1
            if head:
                # the first HEAD read: a commit made since then is new to that project
                first_read.setdefault(repo, (head, started))
            if not unread[repo] and repo in first_read:      # a failed read keeps it above 0
                _mark_scanned(repo, *first_read[repo])
        except Exception as exc:  # noqa: BLE001 -- recorded and reported; the others are read
            if _hits_every_repository(exc):
                if not failures:
                    raise
                raise RuntimeError(_failure_summary(
                    failures, repositories, stopped=f"{type(exc).__name__}: {exc}")) from exc
            logger.error("ddd-refresh: %s (%s) failed", repo, project, exc_info=True)
            failures.append({"project": project, "repository": str(repo),
                             "reason": f"{type(exc).__name__}: {exc}"[:300]})
    result = {"status": "success", "repositories_checked": len(bound),
              "commits_seen": commits, "units_queued": queued}
    if failures:
        result.update(status="failed", failures=failures,
                      summary=_failure_summary(failures, repositories))
    return result
