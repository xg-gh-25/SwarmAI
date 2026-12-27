"""Scheduled S4 scan for architecture drift in project-bound repositories.

The job reads complete commit records and hands them to ``s4_code``. It no longer writes
DDD proposal files or edits governed content.

What it reads of a repository is what no earlier scan read of two histories: the checkout's
HEAD (with the commits not pushed yet) and its branch's upstream, freshly fetched, so what
the team merged is read though nobody pulled here. The fetch (``_sync``, core/upstream_start)
moves the remote-tracking ref only, never the person's checkout, branch or files. A
repository without a remote, a branch without an upstream and a detached HEAD are read from
HEAD alone; so is a branch whose upstream was deleted at the remote, and the result says
so. A repository that could not be fetched is read as this machine has it and named,
and the job then reads as failed: a stale copy is not a success.

The scan state (``_state_path``) keeps the tips read so far, and git leaves out all they
reach: a commit is read once whether it came by a pull, a push or a fetch. A rebase or an
amend gives a commit a new id, and it is read once more under that id. A branch checked out
for the first time is read as far back as no scan has read it.

A repository that fails is recorded and left unmarked, so its commits are read at the next
scan, and the others are still read; the job then reads as failed and names it. An error
of the account or the network (``_hits_every_repository``) stops the job.
"""
from __future__ import annotations

import json
import logging
import os
import random
import subprocess
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Sequence

from core import process_group, upstream_start
from core.aws_account import model_refused
from core.ddd_bindings import governed_repo_roots
from core.ingestion.sources.s4_code import _bounded, extract_commits
from core.ingestion.unreachable import model_unreachable
from jobs.paths import PROJECTS_DIR, SWARMWS

logger = logging.getLogger(__name__)

_GIT_TIMEOUT = 30
# nobody is there to answer: no password dialog either (core/upstream_start turns off the
# other prompts of a fetch)
_NO_DIALOG = {"GIT_ASKPASS": "", "SSH_ASKPASS_REQUIRE": "never"}
_GIT_ENV = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0",
            "GCM_INTERACTIVE": "never", **_NO_DIALOG}
# seconds: one repository's fetch (a guard against a hang; a checkout far behind is slow),
# the answer of a host that already failed one, and all the fetches of a run together
FETCH_S = 120.0
ANSWER_S = 10.0
SYNC_S = 600.0
# tips of earlier scans kept as they are (two a week: half a year); older ones are kept only
# where no other tip reaches them
KEPT_TIPS = 50
# A repository never scanned before: the job runs weekly, so a week and a day.
FIRST_SCAN_DAYS = 8
FIRST_SCAN = f"{FIRST_SCAN_DAYS} days ago"


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    # in a group of its own: showing a commit nobody checked out makes git fetch its files
    # first where the clone is partial
    done = process_group.run(["git", *args], cwd=repo, stdin=subprocess.DEVNULL, capture_output=True,
                             timeout=_GIT_TIMEOUT, env=_GIT_ENV, grace=0)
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
        said = upstream_start.without_credentials(done.stderr.strip())
        raise RuntimeError(f"git {args[0]} failed ({done.returncode}): {said[:200]}")
    return done.stdout


def show_commit(repo: Path, sha: str) -> str:
    """One commit's whole record, as S4 reads it (header, message, diff)."""
    # no colour and short submodules whatever the person's git config says: s4_code finds
    # each file's diff by its first line
    return _git_output(repo, "show", "--format=fuller", "--no-ext-diff", "--no-color",
                       "--submodule=short", sha)


def _recent_commits(repo: Path, since: str | None = FIRST_SCAN, *, tips: Sequence[str] = ("HEAD",),
                    known: Sequence[str] = (),
                    shown: Callable[[str], str] = str) -> list[dict[str, Any]]:
    """Complete patches of the commits *tips* reach and *known* (commits earlier scans read
    up to) do not, those made since *since* when it is given; the rehearsal replay passes
    its own *since*. *shown* is applied to each patch as it is read."""
    listed = _git_output(repo, "log", "--format=%H", *([f"--since={since}"] if since else []),
                         *tips, *(["--not", *known] if known else []), "--")
    return [{"sha": sha, "repository": str(repo),
             "record": shown(show_commit(repo, sha))}
            for sha in (line.strip() for line in listed.splitlines()) if sha]


# what a repository is read up to: (its HEAD, its branch's upstream), None for what it has not
Tips = tuple[str | None, str | None]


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
    """{repository: what earlier scans read} (``_mark_scanned``); an entry written before
    upstreams were read holds only "head" and "at"."""
    return _read_state(_state_path())


def _commit(repo: Path, name: str) -> str | None:
    """The id of the commit *name* in *repo*, or None when it has no such commit."""
    found = _git(repo, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{name}^{{commit}}")
    return found.stdout.strip() or None if found.returncode == 0 else None


def _known(repo: Path, seen: dict[str, Any] | None) -> list[str]:
    """The tips earlier scans read (*seen*) that *repo* still has: git deletes the ones a
    rewrite of history left behind after a while."""
    read = (seen or {}).get("read") or [(seen or {}).get("head")]
    return [sha for sha in (_commit(repo, str(tip)) for tip in read if tip) if sha]


def _mark_scanned(repo: Path, tips: Tips, at: str, start: str | None = None) -> None:
    """Record that *repo* was read up to *tips*: ``read``, these and the ones read before
    (a branch left for another one stays read), the last KEPT_TIPS also where another one
    reaches them, for git may lose that one (a new clone in the same place); ``head`` and
    ``at``, the first tip and the time; ``start``, until its upstream was fetched once, where
    the first scan started."""
    state = _scanned()
    read = list(dict.fromkeys([*(tip for tip in tips if tip), *_known(repo, state.get(str(repo)))]))
    needed = _git_output(repo, "merge-base", "--independent", *read).split()
    state[str(repo)] = {"head": read[0], "at": at,
                        "read": [tip for n, tip in enumerate(read) if n < KEPT_TIPS or tip in needed],
                        **({"start": start} if start else {})}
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


def _upstream(repo: Path) -> dict[str, str] | None:
    """The upstream of the branch checked out in *repo* (core/upstream_start), or None when
    it has none or HEAD is on no branch. A branch that follows an address instead of a remote
    has none: git keeps no remote-tracking branch for it, and the address may hold a
    credential."""
    branch = _git(repo, "symbolic-ref", "-q", "HEAD")
    up = upstream_start.upstream(repo, branch.stdout.strip()) if branch.returncode == 0 else None
    return up if up and upstream_start.remote_url(repo, up["remote"]) else None


def _tips(repo: Path) -> Tips:
    """The commits to read *repo* up to: its HEAD (None on a branch with no commit yet), and
    its branch's upstream as last fetched."""
    head = _git(repo, "rev-parse", "HEAD")
    if head.returncode != 0 and _git(repo, "symbolic-ref", "-q", "HEAD").returncode != 0:
        raise RuntimeError(f"git cannot read HEAD: {head.stderr.strip()[:200]}")
    up = _upstream(repo)
    return (head.stdout.strip() if head.returncode == 0 else None,
            _commit(repo, up["ref"]) if up else None)


def _new_commits(repo: Path, seen: dict[str, Any] | None,
                 tips: Tips | None = None) -> tuple[list[dict[str, Any]], Tips | None]:
    """(the commits of *repo* no earlier scan read, the tips they were read up to: *tips*, or
    ``_tips`` now). The tips read before bound them exactly, also after a rewrite of history
    and however old the last scan is. When git has none of them any more, the time of the
    last scan does; a repository never scanned starts where ``_first_scans`` says. That start
    also bounds the upstream until it was fetched once: its past is not new, but whatever
    reached the checkout since is. (The job runs weekly: a fixed "24 hours" read one day in
    seven.)"""
    head, upstream = tips = tips or _tips(repo)
    if not any(tips):
        return [], None
    seen = seen or {}
    known, start = _known(repo, seen), seen.get("start")
    since = None if known else start or seen.get("at") or FIRST_SCAN
    rows = _recent_commits(repo, since, tips=[head], known=known, shown=_bounded) if head else []
    if upstream:
        rows += _recent_commits(repo, start or since, tips=[upstream], shown=_bounded,
                                known=[*known, *([head] if head else [])])
    return rows, tips


def _sync_one(repo: Path, ends: float, failed_hosts: set[str]) -> tuple[str, str] | None:
    """Fetch *repo*'s upstream (``_sync``): ("fetched", ""), ("failed", why) or ("alone", why
    there is nothing to fetch); None when it has no upstream."""
    from core.task_spec import _clone_host
    up = _upstream(repo)
    if up is None:
        return None
    left = ends - time.monotonic()
    host = _clone_host(upstream_start.remote_url(repo, up["remote"]) or "") or str(repo)
    if left < ANSWER_S:
        why = f"not tried: the {SYNC_S:.0f} s a run has for fetching were used up"
    else:
        why = (upstream_start.answer_error(repo, up, ANSWER_S, _NO_DIALOG) if host in failed_hosts
               else None) or upstream_start.fetch_error(repo, up, min(FETCH_S, left), _NO_DIALOG)
        if why and upstream_start.NO_SUCH_BRANCH in why:
            return "alone", f"{up['remote']} has no branch {up['branch']} any more"
        if why:
            failed_hosts.add(host)
    return ("failed", f"{up['remote']}/{up['branch']}: {why}") if why else ("fetched", "")


def _sync(repos: Sequence[Path]) -> dict[Path, tuple[str, str]]:
    """Fetch the upstream of each of *repos*; {repository: its outcome} (``_sync_one``) of
    those that have one. Bounded: FETCH_S for one, about SYNC_S for all. A host that failed
    one repository is first asked for an answer within ANSWER_S before another is fetched
    from it, so an unreachable one costs the full wait once, and one that only refused that
    repository still serves the others. In random order: when the time runs out, it is not
    for the same ones each week."""
    outcomes: dict[Path, tuple[str, str]] = {}
    failed_hosts: set[str] = set()
    ends = time.monotonic() + SYNC_S
    for repo in random.sample(list(repos), len(repos)):
        try:
            outcome = _sync_one(repo, ends, failed_hosts)
        except Exception as exc:  # noqa: BLE001 -- named in the result; the others are fetched
            outcome = "failed", f"{type(exc).__name__}: {exc}"
        if outcome:
            what, why = outcome
            outcomes[repo] = what, upstream_start.without_credentials(why)[:500]
            if why:
                logger.warning("ddd-refresh: %s: %s (%s)", repo, *outcomes[repo])
    return {repo: outcomes[repo] for repo in repos if repo in outcomes}


def _hits_every_repository(exc: Exception) -> bool:
    """Whether *exc* is the account's or the network's (credentials, region, a model this
    account may not call, no connection), so that every other repository would meet it. A
    throttled call or a connection lost midway is not: the next one may pass."""
    return model_unreachable(exc) or model_refused(exc)


def _failure_summary(failures: list[dict[str, str]], unsynced: dict[Path, str], checked: int,
                     stopped: str = "") -> str:
    """The failed and the *unsynced* repositories by name first (an alert shows only the
    start), then what *stopped* the job, if anything did, then why each failed."""
    failed = list(dict.fromkeys(f["repository"] for f in failures))
    return ((f"{len(failed)} of {checked} repositories failed: "
             + ", ".join(Path(r).name for r in failed) + ". " if failed else "")
            + (f"{len(unsynced)} of {checked} repositories could not be synced: "
               + ", ".join(repo.name for repo in unsynced) + ". " if unsynced else "")
            + (f"Then the job stopped: {stopped}. " if stopped else "")
            + ("The commits of what failed are read again at the next run. " if failed else "")
            + ("Of what could not be synced only this machine's copy is read; the newer commits "
               "are read at the next run that can reach them. " if unsynced else "")
            + "; ".join([f"{f['repository']} ({f['project']}): {f['reason']}" for f in failures]
                        + [f"{repo}: {why}" for repo, why in unsynced.items()]))


def run_ddd_refresh() -> dict[str, Any]:
    """Fetch every bound repo's upstream, then run S4 over the commits no earlier scan read
    of its HEAD and that upstream; a repo's scan is marked done only after its commits were
    handed to S4 for every project that binds it. A repository that fails is left unmarked,
    one that could not be fetched is read as it is here; both are named in the result, whose
    status is then ``failed``. One whose upstream was deleted at the remote is only named. An error every repository would meet is raised, and stops the job."""
    from datetime import datetime, timezone
    if not PROJECTS_DIR.is_dir():
        return {"status": "skipped", "reason": "no Projects/ directory"}
    bound = [(project_dir.name, repo) for project_dir in sorted(PROJECTS_DIR.iterdir())
             if project_dir.is_dir() and not project_dir.name.startswith(".")
             for repo in governed_repo_roots(project_dir)]
    repos = list(dict.fromkeys(repo for _project, repo in bound))
    commits = queued = 0
    scanned = _scanned()
    scanned = {**scanned, **_first_scans(repos, scanned)}
    synced = _sync(repos)
    unsynced = {repo: why for repo, (what, why) in synced.items() if what == "failed"}
    alone = "; ".join(f"{repo} ({why})" for repo, (what, why) in synced.items() if what == "alone")
    unread = Counter(repo for _project, repo in bound)   # projects still to read each repo
    first_read: dict[Path, tuple[Tips, str]] = {}        # {repo: (the tips read, when)}
    failures: list[dict[str, str]] = []
    for project, repo in bound:
        try:
            started = datetime.now(timezone.utc).isoformat()
            seen = scanned.get(str(repo)) or {}
            # every project reads up to the tips the first one read: a commit made since is
            # new to all of them at the next run
            rows, tips = _new_commits(repo, seen, first_read[repo][0] if repo in first_read else None)
            commits += len(rows)
            queued += len(extract_commits(
                rows, workspace=SWARMWS, project_hint=project,
                project_snapshot={"project": project, "repo": str(repo)}))
            unread[repo] -= 1
            if tips:
                first_read.setdefault(repo, (tips, started))
            if not unread[repo] and repo in first_read:      # a failed read keeps it above 0
                start = seen.get("start") or (None if seen.get("head") else seen.get("at"))
                fetched = synced.get(repo, ("", ""))[0] == "fetched"
                _mark_scanned(repo, *first_read[repo], None if fetched else start)
        except Exception as exc:  # noqa: BLE001 -- recorded and reported; the others are read
            if _hits_every_repository(exc):
                if not failures and not unsynced:
                    raise
                raise RuntimeError(_failure_summary(
                    failures, unsynced, len(repos), stopped=f"{type(exc).__name__}: {exc}")) from exc
            logger.error("ddd-refresh: %s (%s) failed", repo, project, exc_info=True)
            failures.append({"project": project, "repository": str(repo),
                             "reason": upstream_start.without_credentials(
                                 f"{type(exc).__name__}: {exc}")[:300]})
    result = {"status": "success", "repositories_checked": len(bound),
              "commits_seen": commits, "units_queued": queued}
    if alone:
        alone = f"Read from the checkout alone, for there is no upstream to fetch: {alone}."
        result["summary"] = f"DDD refresh completed. {alone}"
    if failures or unsynced:
        result.update(status="failed", failures=failures,
                      unsynced=[{"repository": str(repo), "reason": why} for repo, why in unsynced.items()],
                      summary=" ".join(filter(None, (_failure_summary(failures, unsynced, len(repos)), alone))))
    return result
