"""Git identity (and unborn-HEAD index) helpers for the product's own commits in SwarmWS.

**Fallback identity.** A machine where git has no usable identity (a fresh Hive,
a CI worker) makes every ``git commit`` fail with "Author identity unknown". The
product's own SwarmWS commits (the initial commit, session-close auto-commits,
the backup commit) then pass the product identity per command, as ``-c``
options, so it is never written into the user's global config or the
repository's ``.git/config``.

When git can already name both the author and the committer (``git var``
succeeds: config, ``GIT_AUTHOR_*`` / ``GIT_COMMITTER_*`` or ``EMAIL`` env vars,
``author.*`` / ``committer.*`` keys, or git's own auto-detection), nothing is
added and the commit runs exactly as before. Otherwise only the ``user.*`` key
git has no value for gets a fallback: ``-c`` on the command line outranks every
config file, so passing it for a configured key would override the user.

**Unborn HEAD.** A SwarmWS whose first commit failed keeps an index that earlier
``git add -A`` runs filled under an older ``.gitignore``; a rule added since
does not drop a path that is already staged. With no commit there is nothing
the index must keep, so it is emptied before the next ``git add -A`` (the index
only: the working tree is never touched).

**A checkout's identity for a Hive's clone.** A writable clone a Hive makes of a
dispatched repository (core/hive_workspace ``_clone_into``) commits as the person whose
Host sent the task: ``checkout_identity`` reads the ``user.name`` / ``user.email`` the
Host's own checkout of the repository has in git's config (an ``includeIf`` included),
which the work order carries as the repository's ``author`` (core/task_repos
``author_value``). None, and the clone keeps the product identity, when the checkout has
no explicit pair (git's guess from the host name is never sent) or the repository's
``[landing] author`` is ``swarm`` (core/repo_pipeline_config).

Public: ``fallback_identity_args``, ``drop_index_if_unborn``, ``checkout_identity``.
"""
from __future__ import annotations

import logging
import os
import subprocess

from core.repo_pipeline_config import SWARM_IDENTITY

logger = logging.getLogger(__name__)

_PROBE_TIMEOUT_S = 10


def _git(args: list[str], cwd: str) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,  # lifetime: a short local git command; starts no long-lived children
                              timeout=_PROBE_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("git %s failed in %s: %s", " ".join(args), cwd, exc)
        return None


def _has_value(key: str, cwd: str) -> bool | None:
    """True when git has a non-empty value for *key* in *cwd*, False when it has
    none, None when git could not be asked."""
    r = _git(["config", "--get", key], cwd)
    if r is None:
        return None
    if r.returncode == 0:
        return bool(r.stdout.strip())
    if r.returncode == 1:  # the key is not set
        return False
    return None


def fallback_identity_args(cwd: str | os.PathLike[str]) -> list[str]:
    """``-c`` options giving the product identity for each ``user.*`` key git has
    no value for in *cwd*; empty when git can already name the author and the
    committer, or when git could not be asked (the commit then runs as before)."""
    cwd = str(cwd)
    idents = [_git(["var", var], cwd) for var in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT")]
    if all(r is not None and r.returncode == 0 for r in idents):
        return []
    args: list[str] = []
    name, email = SWARM_IDENTITY
    if _has_value("user.name", cwd) is False:
        args += ["-c", f"user.name={name}"]
    if not os.environ.get("EMAIL") and _has_value("user.email", cwd) is False:
        args += ["-c", f"user.email={email}"]
    return args


def drop_index_if_unborn(cwd: str | os.PathLike[str]) -> bool:
    """Empty the index of the repository at *cwd* when its HEAD has no commit, so
    the next ``git add -A`` stages under the current ``.gitignore``. Returns True
    when HEAD is unborn (whether or not the index could be emptied)."""
    cwd = str(cwd)
    head = _git(["rev-parse", "--verify", "-q", "HEAD"], cwd)
    if head is None or head.returncode != 1:
        return False
    r = _git(["read-tree", "--empty"], cwd)
    if r is None or r.returncode != 0:
        logger.warning("could not empty the index of unborn %s: %s", cwd,
                       r.stderr.strip() if r else "git did not run")
    return True


def checkout_identity(checkout: str | os.PathLike[str]) -> dict[str, str] | None:
    """``{"name", "email"}``: the git identity the repository checked out at *checkout*
    commits with on this machine, from git's config there (``user.name`` and
    ``user.email``, both set and non-empty); None when either is missing, git could not
    be asked, the value is not one a work order keeps (core/task_repos ``author_value``),
    or the repository's committed ``.swarmai/pipeline.toml`` says ``[landing] author =
    "swarm"`` (or git could not read it)."""
    from core import repo_pipeline_config
    from core.task_repos import TaskRepoError, author_value
    cwd = str(checkout)
    values = []
    for key in ("user.name", "user.email"):
        r = _git(["config", "--get", key], cwd)
        if r is None or r.returncode != 0 or not r.stdout.strip():
            return None
        values.append(r.stdout.strip())
    settings = repo_pipeline_config.read_at(cwd, "HEAD", timeout=_PROBE_TIMEOUT_S)
    if settings is None or settings.author == "swarm":
        return None
    try:
        return author_value({"name": values[0], "email": values[1]})
    except TaskRepoError:
        return None
