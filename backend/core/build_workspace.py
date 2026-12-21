"""build_workspace — a build workspace for a run's or a session's worktree, made by the
person's own toolkit (design docs/design/2026-12-14-build-workspace-provider.md §4.1,
§4.3, §4.5).

Some build systems build a package only inside a workspace of their own (``src/<pkg>``
under a registered workspace folder); a worktree is in none. A code host profile of the
internal toolkit may then name a provider (core/code_host_profiles ``workspace``): three
command lines of the toolkit that lend an owner such a workspace, list the owners holding
one and give an owner's back. The worktree stays where it is; the provider lends a
workspace whose ``src/<pkg>`` links back to the worktree and tells us each repository's **build dir** (that link path, the folder its
builds and checks run in). The product knows nothing of the build system: what it passes
is the binding's ``delivery_contract`` as written, and only on stdin, never in argv
(the binding is a file an agent can edit; the provider checks the values before a build
tool sees them).

The contract with a provider (every command run as a list, no shell, from the toolkit
directory, with a bound against a hang: ``prepare`` 900 s, ``list`` / ``remove`` 120 s):

- ``prepare``: stdin ``{"owner", "repos": [{"name", "worktree", "contract"}]}``; stdout
  ``{"repos": [{"name", "build_dir"} | {"name", "reason"}], "roots": [...]}``. Idempotent
  per owner. Exit code not 0, a timeout or output that is not that JSON fails every repo
  of the call. Each ``build_dir`` is kept only when it is an absolute, printable one-line
  path that is a symlink (``os.path.islink``) whose ``realpath`` is the worktree's, lies
  neither at the worktree nor inside it, and no other repository got the same one;
  otherwise the repository has no build dir. A ``reason`` is kept as one printable line
  of at most 200 characters.
- ``list``: stdout ``{"owners": [...]}``, the owners that hold a workspace now.
- ``remove --owner <owner>``: gives that owner's build workspace back: after it nothing
  of the provider's points at the owner's worktrees. A provider may keep long-lived
  workspaces (their dependencies and build outputs, so the next build is incremental) and
  lend them to the next owner, or delete a workspace it made for that owner alone; which,
  is the provider's (design docs/design/2026-12-16-host-disk-growth.md §2.4). Exit code
  not 0 is a failure (the provider refuses when ``src/`` holds anything that is not a link).
- ``reclaim`` (optional; design docs/design/2026-12-15-build-workspace-reclaim-and-land-on-
  latest.md §2.1): stdin ``{"min_free_gb": N}``; stdout ``{"free_gb_before", "free_gb_after"}``,
  both non-negative numbers. The provider looks at the disks it manages (its workspaces'
  root, the disk its build tools' caches are on) and, while one has less than N GB free,
  deletes what can be made again, least recently used first and only until N is free: its
  build tools' package caches and build outputs. It never removes a workspace (which ones
  are still owned only the product knows: ``reconcile`` gives those back, under each
  owner's lock), never touches the person's sources, their own workspaces or their tools' own
  folders, and keeps what a build or ``prepare`` running now uses (the contract; the
  product cannot check it, the toolkit is the person's own code, as its delivery commands
  are). Exit code not 0, output that is not that JSON, or no end within what is left of
  ``RECLAIM_TIMEOUT_S`` (the bound of one whole reclaim, all providers together) is a
  failure, logged only: the disk that is short is already said by ``disk_full``.

Owners: ``r-<run id>`` for a run; ``s-<name>-<repo key>-<8 hex>`` for a session worktree,
one per repository (``<root>/<name>/<repo key>``; the hex keeps two of them apart);
``t-<work id>`` for a dispatched task's clones on a Hive and ``t-<work id>-b<n>`` for the
clones its failed checks run on once more at the base (scripts/task_checks; design
docs/design/2026-12-14-build-workspace-on-ssh-hives.md §2.3).

On a Hive the repositories are the work order's: each entry of the order carries its
binding's contract as the Host wrote it (core/task_spec ``contract``), and ``ensure_task``
(a task's clones) and a pipeline run or a session worktree made on one of those clones use
that contract (none when the order sent none), never a binding looked up on the Hive (two
Brains may bind one repository; ``_order_or``). Any other checkout takes the contract of
its binding: the one whose checkout is that path, else, as on a Hive where a clone never
sits at the path a binding names (or a second checkout on the person's machine), the one
whose ``clone`` URL is the checkout's ``origin`` (``_contract_in`` / ``_contract_anywhere``,
path first over every Brain, then the first Brain by name). A provider there
gets only ``PATH``, ``HOME`` and ``LANG`` of the daemon's environment (``_provider_env``):
the toolkit came from the Host (core/toolkit_sync) and needs nothing of the daemon's own.

Entry points: ``ensure_engine`` / ``ensure_run`` / ``ensure_session`` (the one entry,
``scripts/build_workspace.py ensure``) and ``ensure_task`` (scripts/task_checks), which
hold no run lock (only a per-owner try-lock,
so two ensures of one owner never run prepare at once and a sweep never removes an owner
while its prepare runs). Results go to the run's ``artifacts/build-dirs.json`` or
``<app data>/build-dirs/<owner>.json``; they are for the agent only (``next`` shows them,
nothing decides on them) and never under ``WT_ROOT/<run>/``, which the sweep quarantines.
``reconcile`` is the one cleanup, called by the daemon's worktree sweep outside every lock:
an owner with no live run (a run record and a worktree under ``WT_ROOT/<run>/``), no
session worktree left or no work order left (a ``t-`` owner: the order's release, or the
order sweep after its retention, removed it) gives its workspace back (``remove``), and
its results file is deleted. An owner a task's agent named by its work id when it called the
provider itself (``so_<id>``, ``hive-so_<id>-…``: ``_TASK_NAMED_RE``) is that task's and goes
the same way once its order is gone; a name of any other shape is no one's this module
knows of and is left alone
(a task's lives in the order's checks directory, which the release removed); a base's
owner also gives its workspace back at the end of the check run that made it
(``remove_owner``); a remove that fails is
recorded for Needs You (``remove_failures``), and nothing here deletes a provider's folder
itself.

``reclaim`` is called by the same sweep each round, after ``reconcile`` and outside every
lock of a run (``RECLAIM_TARGET_GB``), and on a Hive when its Host asks (routers/hive_brains
``POST /api/hive/reclaim``: an SSH machine whose disk is nearly full, core/carriers/ssh);
both through ``start_reclaim``, on a worker thread of its own, so neither the scheduler's
next job nor the Hive's thread pool waits for it; one reclaim at a time per machine (a
try-lock: a second caller is told ``busy``).

Public: ``providers()``, ``ensure_engine``, ``ensure_run``, ``ensure_session``,
``ensure_task``, ``task_matched``, ``task_owner``, ``remove_owner``, ``read_build_dirs``,
``run_needs_ensure``, ``run_build_dirs``, ``reconcile``, ``remove_failures``, ``reclaim``,
``start_reclaim``,
``RESULT_FILE``, ``OWNER_RE``, ``AUTO_ATTEMPTS_PER_STAGE``, ``MIN_FREE_GB``,
``RECLAIM_TARGET_GB``.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shlex
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

from core import process_group

logger = logging.getLogger(__name__)

PREPARE_TIMEOUT_S = 900.0
LIST_TIMEOUT_S = 120.0
REMOVE_TIMEOUT_S = 120.0
#: a guard against a ``reclaim`` that hangs, as ``prepare``'s: a cleanup ends by itself. It
#: bounds one whole reclaim, every provider's together (a Host waits for one answer)
RECLAIM_TIMEOUT_S = 900.0
#: a machine with less than this free (GB) on its home's disk or on docker's takes no install
#: and no task (``disk_full``, core/carriers/ssh; hive/ssh_provisioner reads it from here): a
#: task clones and sets up its repositories in the home (a full SwarmAI setup measured 5.2
#: GB), and an update builds the new image beside the running one on docker's disk. A floor
#: in GB, not a percentage: what a task needs does not grow with the size of the disk (95% of
#: a 1 TB disk still leaves 50 GB).
MIN_FREE_GB = 5
#: what ``reclaim`` asks a provider to free up to: above the floor, so one reclaim does not
#: fall back under it at the next build
RECLAIM_TARGET_GB = 2 * MIN_FREE_GB
REASON_MAX = 200
OUTPUT_MAX = 2000
RESULT_FILE = "build-dirs.json"
FAILURES_FILE = "remove-failures.json"
OWNER_RE = re.compile(r"^[rst]-[A-Za-z0-9._-]{1,200}$")
#: a task's owner, ``t-<work id>`` or a base's ``t-<work id>-b<n>``
_TASK_OWNER_RE = re.compile(r"^t-(so_[0-9a-f]{12})(?:-b[0-9]{1,20})?$")
#: an owner a task's agent named itself when it called the provider directly instead of
#: through this module: its work id, bare or with a prefix and a suffix of its own
#: (``so_<id>``, ``hive-so_<id>``, ``so_<id>-native``). Nothing here makes one, so no
#: live run or session has it; it is that task's, live while its order is (``reconcile``).
_TASK_NAMED_RE = re.compile(r"^(?:[a-z]{1,16}-)?(so_[0-9a-f]{12})(?:[-_.][A-Za-z0-9._-]{1,60})?$")
#: the daemon's variables a provider on a Hive gets (``_provider_env``)
PROVIDER_ENV_KEEP = ("PATH", "HOME", "LANG")
_RUN_ID_RE = re.compile(r"^run_[A-Za-z0-9_]{1,64}$")
_PATH_MAX = 4096


# ── where things live ────────────────────────────────────────────────────────
def _data_dir() -> Path:
    from config import get_app_data_dir
    return Path(os.path.realpath(str(get_app_data_dir())))


def state_dir() -> Path:
    """``<app data>/build-dirs``: session results, per-owner locks, remove failures."""
    return _data_dir() / "build-dirs"


def _lock_dir(owner: str) -> Path:
    return state_dir() / "locks" / owner


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean_line(text: Any, limit: int = REASON_MAX) -> str:
    """*text* as one line of printable characters, whitespace collapsed, at most *limit*."""
    s = "".join(ch if ch.isprintable() else " " for ch in str(text or ""))
    return " ".join(s.split())[:limit]


# ── profiles ─────────────────────────────────────────────────────────────────
def providers() -> list:
    """The toolkit's code host profiles that declare a ``workspace`` provider ([] with no
    toolkit profiles, none that declares one, or profiles that cannot be read)."""
    from core import code_host_profiles as chp
    try:
        if not chp.internal_profiles_dir().is_dir():
            return []
        return [p for p in chp.load_profiles()
                if p.workspace is not None and not any(p is q for q in chp.PUBLIC_PROFILES)]
    except Exception as exc:  # noqa: BLE001 — unreadable profiles provide nothing
        logger.warning("build workspace providers not read: %s", exc)
        return []


def _profile_for(main: "str | Path", origin: Optional[str] = None) -> Any:
    """The provider profile the repository at *main* (a main checkout) matches by its
    origin (*origin* when the caller read it already: one read gives both the profile and
    the binding, ``_contract_in``), or None."""
    from core import code_host_profiles as chp
    origin = origin or _origin(main)
    if not origin:
        return None
    try:
        prof = chp.for_origin(origin)
    except Exception as exc:  # noqa: BLE001 — unreadable profiles provide nothing
        logger.warning("build workspace profile of %s not read: %s", main, exc)
        return None
    return prof if prof is not None and prof.workspace is not None else None


def _contract(binding: Any) -> Optional[dict]:
    """The binding's ``delivery_contract`` with only the fields its file sets."""
    return binding.delivery_contract.model_dump(mode="json", exclude_unset=True)


def _same_clone(a: Any, b: Any) -> bool:
    """Whether two clone URLs name one repository, as Hive repositories are compared
    (core/task_repos ``_same_repo``: the ``https``, ``git@`` and ``ssh://`` forms of one
    host and path are the same; the host's case, a port, the ssh user name, a trailing
    ``.git`` and userinfo of an ``https`` clone do not matter), after a trailing ``/`` is
    dropped and the scheme lowercased. False for anything that is not such a URL (an
    internal binding's checkout command, a local path)."""
    from core import task_repos
    if not isinstance(a, str) or not isinstance(b, str):
        return False

    def form(u: str) -> str:
        u = u.strip().rstrip("/")
        m = re.match(r"[A-Za-z][A-Za-z0-9+.-]*://", u)
        if m:
            u = m.group(0).lower() + u[m.end():]
        return task_repos._origin_key(u)
    return task_repos._same_repo(form(a), form(b))


def _contract_by_path(project_dir: Path, main: "str | Path") -> Optional[dict]:
    """The contract of the binding of *project_dir* whose checkout is *main*, or None."""
    from core.project_agent import _bindings, repo_roots
    real = os.path.realpath(str(main))
    roots = repo_roots(Path(project_dir))
    for name, binding in _bindings(Path(project_dir)).items():
        if name in roots and os.path.realpath(str(roots[name])) == real:
            return _contract(binding)
    return None


def _contract_by_url(project_dir: Path, origin: Optional[str]) -> Optional[dict]:
    """The contract of the first binding of *project_dir* (in file order) whose ``clone``
    is the repository at *origin* (``_same_clone``), or None (also for no origin)."""
    from core.project_agent import _bindings
    if not origin:
        return None
    for binding in _bindings(Path(project_dir)).values():
        if _same_clone(binding.clone, origin):
            return _contract(binding)
    return None


def _origin(main: "str | Path") -> Optional[str]:
    """*main*'s ``origin`` URL, read from its ``.git/config`` (run_worktree), or None."""
    from core.run_worktree import _origin_from_config
    return _origin_from_config(Path(main))


def _contract_in(project_dir: Path, main: "str | Path",
                 origin: Optional[str] = None) -> Optional[dict]:
    """The ``delivery_contract`` (as written) of the binding of *project_dir* whose checkout
    is *main*, else of the first whose ``clone`` URL is *main*'s ``origin`` (*origin* when
    given), or None. The second is a Hive's case, where a clone never sits at the path a
    binding names (that is the person's machine), and on the person's machine a second
    checkout of a bound repository (as the internal toolkit's delivery finds a binding).
    A work order's clone never comes here (``_order_or``)."""
    c = _contract_by_path(project_dir, main)
    return c if c is not None else _contract_by_url(project_dir, origin or _origin(main))


def _contract_anywhere(main: "str | Path", origin: Optional[str] = None) -> Optional[dict]:
    """The contract of the first Brain (by name) whose binding's checkout is *main*
    (``_contract_by_path``, over every Brain first), else of the first whose binding's
    ``clone`` URL is *main*'s ``origin`` (``_contract_by_url``), or None."""
    try:
        from config import get_swarmws
        projects = Path(os.path.realpath(str(get_swarmws()))) / "Projects"
        dirs = sorted(d for d in projects.iterdir() if d.is_dir())
    except OSError:                 # no workspace: no binding
        return None
    for d in dirs:
        c = _contract_by_path(d, main)
        if c is not None:
            return c
    origin = origin or _origin(main)
    for d in dirs if origin else ():
        c = _contract_by_url(d, origin)
        if c is not None:
            return c
    return None


def _order_or(workspace: Path, main: "str | Path",
              binding: Callable[[], Optional[dict]]) -> Optional[dict]:
    """On a Hive, for a work order's clone *main* (by its place, ``hive_workspace.
    clone_contract``): the contract the order sent for it, or None when it sent none,
    never a binding read on the Hive (two Brains may bind one repository). Any other
    checkout: ``binding()``."""
    from core import hive_workspace
    try:
        is_clone, c = hive_workspace.clone_contract(Path(workspace), main)
    except Exception as exc:  # noqa: BLE001 — an unreadable order sent no contract
        logger.debug("build workspace: order contract of %s unread (%s)", main, exc)
        is_clone, c = hive_workspace.is_order_clone_place(main), None
    return c if is_clone else binding()


# ── running the provider ─────────────────────────────────────────────────────
def _toolkit_cwd() -> Optional[str]:
    try:
        from core.internal_toolkit import toolkit_dir
        d = toolkit_dir()
        return str(d) if d.is_dir() else None
    except Exception as exc:  # noqa: BLE001 — no toolkit dir: the provider runs from here
        logger.debug("build workspace: toolkit dir unknown (%s)", exc)
        return None


def _provider_env() -> Optional[dict[str, str]]:
    """The environment a provider runs with: on a Hive only ``PROVIDER_ENV_KEEP`` of the
    daemon's (none of its own credentials or settings reach a program of the toolkit),
    elsewhere None (the person's own daemon, the person's own toolkit: as it is)."""
    if os.environ.get("SWARMAI_MODE") != "hive":
        return None
    return {k: os.environ[k] for k in PROVIDER_ENV_KEEP if k in os.environ}


def _exec(argv: list[str], stdin: str, timeout: float) -> "tuple[Optional[int], str, str]":
    """Run *argv* (no shell) with *stdin*: (exit code, stdout, stderr), or (None, "", why)
    when it could not start or did not end within *timeout*. It runs in its own process group
    (core/process_group): at the timeout, on an exception here and at the daemon's shutdown
    the provider and everything it started end, and what it left after a normal end too."""
    try:
        done = process_group.run(argv, input=stdin, capture_output=True, text=True,
                                 cwd=_toolkit_cwd(), env=_provider_env(), timeout=timeout,
                                 grace=0)
    except subprocess.TimeoutExpired:
        return None, "", f"did not finish within {timeout:.0f}s"
    except (OSError, ValueError) as exc:
        return None, "", f"could not start: {type(exc).__name__}: {exc}"
    return done.returncode, done.stdout or "", done.stderr or ""


def _failed(what: str, rc: Optional[int], out: str, err: str) -> str:
    if rc is None:
        return clean_line(f"{what} failed: {err}")
    tail = (err.strip() or out.strip()).splitlines()[-1:] or [""]
    return clean_line(f"{what} exited {rc}: {tail[0]}")


def _printable_path(value: Any) -> bool:
    return (isinstance(value, str) and 0 < len(value) <= _PATH_MAX and os.path.isabs(value)
            and all(ch.isprintable() for ch in value))


def valid_build_dir(build_dir: Any, worktree: "str | Path") -> bool:
    """Whether *build_dir* may be a build dir of *worktree* (the module doc's rules, all but
    "no other repository got the same one", which needs every result)."""
    if not _printable_path(build_dir) or not os.path.islink(build_dir):
        return False
    wt = os.path.realpath(str(worktree))
    if os.path.realpath(build_dir) != wt:
        return False
    norm = os.path.normpath(build_dir)
    where = os.path.join(os.path.realpath(os.path.dirname(norm)), os.path.basename(norm))
    for loc in (norm, where):
        for root in (wt, os.path.normpath(str(worktree))):
            if loc == root or loc.startswith(root.rstrip(os.sep) + os.sep):
                return False
    return True


def _validate(stdout: str, repos: list[dict]) -> "tuple[dict, list[str]]":
    """{name: {"build_dir"} | {"reason"}} for each of *repos* and the roots, from a
    prepare's stdout. Raises ValueError when it is not the contract's JSON."""
    doc = json.loads(stdout)
    if not isinstance(doc, dict) or not isinstance(doc.get("repos"), list):
        raise ValueError("its output has no repos list")
    wanted = {r["name"]: r for r in repos}
    rows: dict[str, dict] = {}
    for item in doc["repos"]:
        if not isinstance(item, dict) or item.get("name") not in wanted or item["name"] in rows:
            continue
        if "build_dir" in item:
            rows[item["name"]] = {"build_dir": item["build_dir"]}
        else:
            rows[item["name"]] = {"reason": clean_line(item.get("reason")) or
                                  "the provider gave no build directory"}
    seen: dict[str, int] = {}
    for row in rows.values():
        if _printable_path(row.get("build_dir")):
            key = os.path.normpath(row["build_dir"])
            seen[key] = seen.get(key, 0) + 1
    out: dict[str, dict] = {}
    for name, repo in wanted.items():
        row = rows.get(name) or {"reason": "the provider returned nothing for this repository"}
        bd = row.get("build_dir")
        if "build_dir" in row:
            if _printable_path(bd) and seen.get(os.path.normpath(bd), 0) > 1:
                row = {"reason": "the provider gave this build directory to more than one "
                                 "repository"}
            elif not valid_build_dir(bd, repo["worktree"]):
                row = {"reason": "the provider's build directory is not a link to this "
                                 "repository's worktree"}
        out[name] = {"worktree": str(repo["worktree"]), **row}
    roots = [r for r in doc.get("roots") or [] if _printable_path(r)] \
        if isinstance(doc.get("roots"), list) else []
    return out, roots[:64]


def _prepare(owner: str, entries: list[dict]) -> "tuple[dict, list[str]]":
    """One ``prepare`` per provider profile among *entries*; {name: row}, roots."""
    by_profile: dict[str, list[dict]] = {}
    for e in entries:
        by_profile.setdefault(e["profile"].name, []).append(e)
    rows: dict[str, dict] = {}
    roots: list[str] = []
    for group in by_profile.values():
        prof = group[0]["profile"]
        payload = {"owner": owner, "repos": [
            {"name": e["name"], "worktree": str(e["worktree"]), "contract": e["contract"]}
            for e in group]}
        rc, out, err = _exec(shlex.split(prof.workspace.prepare), json.dumps(payload),
                             PREPARE_TIMEOUT_S)
        reason = None
        if rc != 0:
            reason = _failed("prepare", rc, out, err)
        else:
            try:
                got, got_roots = _validate(out, [{"name": e["name"], "worktree": e["worktree"]}
                                                 for e in group])
                rows.update(got)
                roots += [r for r in got_roots if r not in roots]
            except (ValueError, TypeError) as exc:
                reason = clean_line(f"prepare's output is not the expected JSON: {exc}")
        if reason is not None:
            for e in group:
                rows[e["name"]] = {"worktree": str(e["worktree"]), "reason": reason}
    return rows, roots


#: how many ``prepare`` calls one stage of a run makes on its own while a matched repo
#: has no build dir: the first, and one retry (a provider that answers with a reason, or
#: hangs to its bound, is not called again on every command); ``ensure`` by hand always runs
AUTO_ATTEMPTS_PER_STAGE = 2


def _ensure(owner: str, entries: list[dict], result: Path, stage: Optional[str] = None) -> dict:
    from core.run_lock import atomic_write_json, try_run_lock
    if not entries:
        return {"ok": True, "owner": owner, "repos": {}}
    with try_run_lock(_lock_dir(owner)) as got:
        if not got:
            return {"ok": True, "owner": owner, "repos": {}, "busy": True,
                    "note": "another ensure of this owner is running; run ensure again"}
        rows, roots = _prepare(owner, entries)
        failed = any("build_dir" not in rows.get(e["name"], {}) for e in entries)
        before = _read(result).get("attempts") if stage is not None else None
        same = isinstance(before, dict) and before.get("stage") == stage
        count = (int(before.get("failed") or 0) if same else 0) + 1 if failed else 0
        doc = {"owner": owner, "at": _now(), "repos": rows, "roots": roots}
        if stage is not None:
            doc["attempts"] = {"stage": stage, "failed": count}
        result.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(result, doc)
    return {"ok": True, "owner": owner, "repos": rows, "roots": roots, "file": str(result)}


# ── runs ─────────────────────────────────────────────────────────────────────
def run_owner(run_id: str) -> str:
    return f"r-{run_id}"


def _run_contract(project_dir: Path, main: "str | Path",
                  origin: Optional[str] = None) -> Optional[dict]:
    """A run's contract for its repository at *main*: the work order's for an order's
    clone, else the binding's in the run's Brain (``_contract_in``)."""
    return _order_or(Path(project_dir).parent.parent, main,
                     lambda: _contract_in(project_dir, main, origin))


def _run_entries(run_id: str, project_dir: Path, repos: Mapping[str, str],
                 with_contract: bool = True) -> list[dict]:
    from core.run_worktree import WorktreeError, wt_path
    if not providers():
        return []
    out = []
    for name, main in repos.items():
        try:
            wt = wt_path(run_id, name)
        except WorktreeError:       # an unsafe name has no worktree
            continue
        if not wt.is_dir():
            continue
        origin = _origin(main)
        prof = _profile_for(main, origin)
        if prof is None:
            continue
        out.append({"name": name, "worktree": wt, "profile": prof,
                    "contract": _run_contract(project_dir, main, origin) if with_contract else None})
    return out


def _engine_repos(engine: Any) -> dict[str, str]:
    roots = engine.contract.get("repo_roots") or {}
    return {n: str(roots[n]) for n in engine.contract.get("expected_repos") or [] if n in roots}


def _engine_project_dir(engine: Any) -> Path:
    return Path(engine.workspace) / "Projects" / str(engine.project)


def result_file(run_dir: "str | Path") -> Path:
    return Path(run_dir) / "artifacts" / RESULT_FILE


def ensure_run(*, run_id: str, run_dir: "str | Path", project_dir: "str | Path",
               repos: Mapping[str, str], stage: Optional[str] = None) -> dict:
    """``prepare`` for the run's repositories that a provider matches and whose worktree
    exists (*repos*: name -> main checkout); results in ``<run_dir>/artifacts/build-dirs.json``.
    A run with no such repository: nothing runs, nothing is written. *stage*: the run's
    stage, when the call is ``next``'s own (counted, ``AUTO_ATTEMPTS_PER_STAGE``)."""
    entries = _run_entries(run_id, Path(project_dir), repos)
    return _ensure(run_owner(run_id), entries, result_file(run_dir), stage)


def _stage(engine: Any) -> Optional[str]:
    try:
        return str(engine.projection().get("stage") or "")
    except Exception as exc:  # noqa: BLE001 — an unreadable state counts as no stage
        logger.debug("build workspace: stage of %s unread (%s)", getattr(engine, "run_id", "?"), exc)
        return None


def ensure_engine(engine: Any, *, auto: bool = False) -> dict:
    """``ensure_run`` for *engine*'s run; *auto*: the call is ``next``'s own."""
    return ensure_run(run_id=engine.run_id, run_dir=engine.run_dir,
                      project_dir=_engine_project_dir(engine), repos=_engine_repos(engine),
                      stage=_stage(engine) if auto else None)


def _read(path: Path) -> dict:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def run_needs_ensure(engine: Any) -> bool:
    """Whether a repository of the run that a provider matches has its worktree but no
    valid build dir recorded, and this stage has not made its ``AUTO_ATTEMPTS_PER_STAGE``
    failed attempts yet (``next`` then calls ``ensure`` before its lock)."""
    entries = _run_entries(engine.run_id, _engine_project_dir(engine), _engine_repos(engine),
                           with_contract=False)
    if not entries:
        return False
    doc = _read(result_file(engine.run_dir))
    rows = doc.get("repos")
    if isinstance(rows, dict) and all(
            isinstance(rows.get(e["name"]), dict)
            and valid_build_dir(rows[e["name"]].get("build_dir"), e["worktree"])
            for e in entries):
        return False
    tried = doc.get("attempts")
    return not (isinstance(tried, dict) and tried.get("stage") == _stage(engine)
                and int(tried.get("failed") or 0) >= AUTO_ATTEMPTS_PER_STAGE)


def run_build_dirs(engine: Any) -> dict[str, dict]:
    """{repo: {"build_dir"} | {"reason"}} recorded for the run, each build dir checked
    again now; {} when nothing was recorded (no provider matched)."""
    from core.run_worktree import WorktreeError, wt_path
    rows = _read(result_file(engine.run_dir)).get("repos")
    if not isinstance(rows, dict):
        return {}
    out: dict[str, dict] = {}
    for name in engine.contract.get("expected_repos") or []:
        row = rows.get(name)
        if not isinstance(row, dict):
            continue
        try:
            wt = wt_path(engine.run_id, name)
        except WorktreeError:
            continue
        if "build_dir" in row:
            out[name] = ({"build_dir": row["build_dir"]} if valid_build_dir(row["build_dir"], wt)
                         else {"reason": "its build directory is no longer a link to the "
                                         "worktree"})
        else:
            out[name] = {"reason": clean_line(row.get("reason")) or "unknown"}
    return out


# ── session worktrees ────────────────────────────────────────────────────────
def _repo_key(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "-", name)[:100] or "repo"


def session_owner(name: str, repo_dir: str) -> str:
    """``s-<name>-<repo key>-<8 hex>``: the hex is of the name and the repo dir, so two
    session worktrees never share an owner (``a-b``/``c`` and ``a``/``b-c`` would)."""
    import hashlib
    digest = hashlib.sha256(f"{name}\0{repo_dir}".encode("utf-8")).hexdigest()[:8]
    return f"s-{name}-{_repo_key(repo_dir)}-{digest}"


def _session_root() -> Path:
    from scripts.session_worktree import root
    return Path(os.path.realpath(str(root())))


def session_result_file(owner: str) -> Path:
    return state_dir() / f"{owner}.json"


def _session_contract(main: Path, origin: Optional[str]) -> Optional[dict]:
    """A session worktree's contract: the work order's when its main checkout is an
    order's clone (a session opened from a task's clone on a Hive), else the binding's
    (``_contract_anywhere``)."""
    from config import get_swarmws
    return _order_or(get_swarmws(), main, lambda: _contract_anywhere(main, origin))


def ensure_session(path: "str | Path") -> dict:
    """``prepare`` for the session worktree at *path* (``<root>/<name>/<repo>``) when a
    provider matches its repository; results in ``<app data>/build-dirs/<owner>.json``.
    ValueError when *path* is not a session worktree."""
    from core.run_worktree import _common_dir
    wt = Path(os.path.realpath(str(path)))
    try:
        parts = wt.relative_to(_session_root()).parts
    except ValueError:
        raise ValueError(f"{wt} is not a session worktree (under {_session_root()})") from None
    if len(parts) != 2 or not wt.is_dir():
        raise ValueError(f"{wt} is not a session worktree (<root>/<name>/<repo>)")
    owner = session_owner(parts[0], parts[1])
    if not providers():
        return {"ok": True, "owner": owner, "repos": {}}
    main = Path(os.path.realpath(str(Path(_common_dir(wt)).parent)))
    origin = _origin(main)
    prof = _profile_for(main, origin)
    entries = [] if prof is None else [{"name": parts[1], "worktree": wt, "profile": prof,
                                        "contract": _session_contract(main, origin)}]
    return _ensure(owner, entries, session_result_file(owner))


def session_build_dirs(path: "str | Path") -> dict[str, str]:
    """The build dirs ``ensure_session`` recorded for the session worktree at *path* and
    that are still on disk ({repo: build dir}); runs no provider. Empty when none is
    recorded or *path* is not a session worktree."""
    wt = Path(os.path.realpath(str(path)))
    try:
        parts = wt.relative_to(_session_root()).parts
    except ValueError:
        return {}
    if len(parts) != 2:
        return {}
    rows = _read(session_result_file(session_owner(parts[0], parts[1]))).get("repos")
    out: dict[str, str] = {}
    for name, row in (rows.items() if isinstance(rows, dict) else ()):
        d = row.get("build_dir") if isinstance(row, dict) else None
        if isinstance(d, str) and d and os.path.isdir(d):
            out[str(name)] = d
    return out


# ── a dispatched task's clones on a Hive ─────────────────────────────────────
def task_owner(work_id: str, base: Optional[int] = None) -> str:
    """``t-<work id>``, or ``t-<work id>-b<n>`` for the base clones of one check call."""
    return f"t-{work_id}" if base is None else f"t-{work_id}-b{int(base)}"


def _task_entries(repos: list[dict]) -> list[dict]:
    """The entries of *repos* (``{"name", "worktree", "contract"}``) a provider builds:
    one that carries a contract (a JSON object) and whose clone's origin a profile with a
    ``workspace`` provider matches."""
    if not providers():
        return []
    out = []
    for r in repos:
        if not isinstance(r.get("contract"), dict) or not Path(str(r.get("worktree"))).is_dir():
            continue
        prof = _profile_for(r["worktree"])
        if prof is not None:
            # the clone as it really is: on a Hive its workspace name goes through the
            # order's link (core/hive_workspace), and the tools a build dir serves read
            # the real path; the provider links to it and the build dir is checked
            # against it (``valid_build_dir``)
            out.append({"name": r["name"], "worktree": Path(os.path.realpath(str(r["worktree"]))),
                        "profile": prof, "contract": r["contract"]})
    return out


def task_matched(repos: list[dict]) -> list[str]:
    """The names of *repos* ``ensure_task`` makes a build dir for."""
    return [e["name"] for e in _task_entries(repos)]


def ensure_task(*, owner: str, repos: list[dict], result: "str | Path") -> dict:
    """``prepare`` for a dispatched task's clones on a Hive (*repos*: ``{"name",
    "worktree", "contract"}``, the contract as the work order carries it, never a binding
    read here); results in *result*. ``profiles``: the providers it called (what
    ``remove_owner`` removes the owner from). Nothing runs for a repository without a
    contract or that no provider matches."""
    if not OWNER_RE.fullmatch(owner or "") or not owner.startswith("t-"):
        raise ValueError(f"{owner!r} is not a task's owner")
    entries = _task_entries(repos)
    out = _ensure(owner, entries, Path(result))
    out["profiles"] = sorted({e["profile"].name for e in entries})
    return out


def read_build_dirs(result: "str | Path", worktrees: Mapping[str, "str | Path"]) -> dict[str, dict]:
    """{name: {"build_dir"} | {"reason"}} recorded in *result* for each of *worktrees*
    (name -> the worktree or clone), each build dir checked again now; a name with no row
    is left out."""
    rows = _read(Path(result)).get("repos")
    if not isinstance(rows, dict):
        return {}
    out: dict[str, dict] = {}
    for name, wt in worktrees.items():
        row = rows.get(name)
        if not isinstance(row, dict):
            continue
        if "build_dir" in row:
            out[name] = ({"build_dir": row["build_dir"]} if valid_build_dir(row["build_dir"], wt)
                         else {"reason": "its build directory is no longer a link to the clone"})
        else:
            out[name] = {"reason": clean_line(row.get("reason")) or "unknown"}
    return out


def remove_owner(owner: str, profiles: Optional[list[str]] = None) -> Optional[str]:
    """``remove --owner`` of *owner* (gives its build workspace back) by each provider
    named in *profiles* (all of them with None); why one failed, or None. An owner whose
    ensure runs at the moment is left (said); ``reconcile`` gives back what is left once
    the owner is no longer live."""
    from core.run_lock import try_run_lock
    if not OWNER_RE.fullmatch(owner or ""):
        return f"{owner!r} is not an owner"
    failed = []
    for prof in providers():
        if profiles is not None and prof.name not in profiles:
            continue
        with try_run_lock(_lock_dir(owner)) as got:
            if not got:
                failed.append(f"{prof.name}: an ensure of {owner} is running")
                continue
            rc, out, err = _exec([*shlex.split(prof.workspace.remove), "--owner", owner], "",
                                 REMOVE_TIMEOUT_S)
        if rc != 0:
            failed.append(f"{prof.name}: " + _failed("remove", rc, out, err))
    return clean_line("; ".join(failed), OUTPUT_MAX) or None


# ── reconcile (the daemon sweep) ─────────────────────────────────────────────
def _failures_path() -> Path:
    return state_dir() / FAILURES_FILE


def remove_failures() -> list[dict]:
    """The removes that failed and are not fixed yet: [{owner, provider, output, at}]."""
    doc = _read(_failures_path())
    return [v for v in doc.values() if isinstance(v, dict) and v.get("owner")]


def _live_run_owners(workspace: "str | Path") -> "tuple[set[str], dict[str, Path]]":
    """(owners of runs with a record and a worktree under WT_ROOT/<run>/, {run id: run dir})."""
    from core.run_worktree import _WS_STAMP, _iter_runs, wt_root
    dirs: dict[str, Path] = {}
    for f, data in _iter_runs(workspace):
        dirs[str(data.get("id") or f.parent.name)] = f.parent
    live = set()
    for rid in dirs:
        d = wt_root() / rid
        try:
            if any(c.name != _WS_STAMP and c.is_dir() and (c / ".git").exists()
                   for c in d.iterdir()):
                live.add(run_owner(rid))
        except OSError:
            continue
    return live, dirs


def _live_session_owners() -> set[str]:
    root = _session_root()
    out = set()
    try:
        for name in root.iterdir():
            if name.is_dir():
                out |= {session_owner(name.name, w.name) for w in name.iterdir() if w.is_dir()}
    except OSError:
        pass
    return out


def _live_task_ids() -> set[str]:
    """The work ids of the orders this Hive holds (none elsewhere): their ``t-`` owners
    are live (core/hive_workspace: an order's release or its retention sweep ends it)."""
    from core import hive_workspace
    try:
        return set(hive_workspace.order_ids())
    except Exception as exc:  # noqa: BLE001 — unreadable orders: every task owner is kept
        logger.warning("build workspace: work orders not read (%s); task owners kept", exc)
        return {"*"}


def _task_id(owner: str) -> Optional[str]:
    """The work id of a task's owner (``_TASK_OWNER_RE``) or of an owner its agent named by
    it (``_TASK_NAMED_RE``), else None."""
    m = _TASK_OWNER_RE.fullmatch(owner) or _TASK_NAMED_RE.fullmatch(owner)
    return m.group(1) if m else None


def _task_live(owner: str, ids: set[str]) -> bool:
    wid = _task_id(owner)
    if wid is None:
        return False                    # not a task's owner shape: no order can hold it
    return "*" in ids or wid in ids


def _drop_result(owner: str, run_dirs: Mapping[str, Path]) -> None:
    if owner.startswith("t-"):
        return                          # in the order's checks directory, gone with it
    if not OWNER_RE.fullmatch(owner):
        return                          # an owner a task named itself: no results file here
    if owner.startswith("r-"):
        d = run_dirs.get(owner[2:])
        target = result_file(d) if d is not None else None
    else:
        target = session_result_file(owner)
    if target is not None:
        try:
            target.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            logger.warning("build dirs file %s not removed: %s", target, exc)


def reconcile(workspace: "str | Path") -> dict:
    """For each provider: ``list`` its owners, and ``remove`` (give back the workspace of)
    each one no live run or session worktree has (the module doc). Called outside every lock; an owner whose ensure runs at
    the moment is left for the next round."""
    from core.run_lock import atomic_write_json, try_run_lock
    report: dict = {"removed": [], "kept": [], "failed": [], "errors": []}
    failures = {k: v for k, v in _read(_failures_path()).items() if isinstance(v, dict)}
    provs = providers()
    names = {p.name for p in provs}
    for key in [k for k, v in failures.items() if v.get("provider") not in names]:
        failures.pop(key)                   # its provider is gone: nothing can remove it now
    run_dirs: dict[str, Path] = {}
    for prof in provs:
        rc, out, err = _exec(shlex.split(prof.workspace.list), "", LIST_TIMEOUT_S)
        try:
            if rc != 0:
                raise ValueError(_failed("list", rc, out, err))
            listed = json.loads(out).get("owners")
            if not isinstance(listed, list):
                raise ValueError("list printed no owners list")
        except (ValueError, AttributeError) as exc:
            report["errors"].append(clean_line(f"{prof.name}: {exc}", OUTPUT_MAX))
            continue
        # this module's owners, and those a task's agent named by its work id; any other
        # name is no one's this module knows of, and is left alone
        owners = [o for o in listed if isinstance(o, str)
                  and (OWNER_RE.fullmatch(o) or _TASK_NAMED_RE.fullmatch(o))]
        for key in [k for k, v in failures.items()
                    if v.get("provider") == prof.name and v.get("owner") not in owners]:
            failures.pop(key)               # removed some other way since
        live_runs, run_dirs = _live_run_owners(workspace)     # judged after the list
        live = live_runs | _live_session_owners()
        tasked = [o for o in owners if _task_id(o) is not None]
        tasks = _live_task_ids() if tasked else set()
        for owner in owners:
            if owner in live or (owner in tasked and _task_live(owner, tasks)):
                report["kept"].append(owner)
                continue
            with try_run_lock(_lock_dir(owner)) as got:
                if not got:
                    report["kept"].append(f"{owner} (an ensure is running)")
                    continue
                rc, out, err = _exec([*shlex.split(prof.workspace.remove), "--owner", owner],
                                     "", REMOVE_TIMEOUT_S)
                key = f"{prof.name}:{owner}"
                if rc == 0:
                    report["removed"].append(owner)
                    failures.pop(key, None)
                    _drop_result(owner, run_dirs)
                else:
                    output = clean_line(err.strip() or out.strip() or
                                        _failed("remove", rc, out, err), OUTPUT_MAX)
                    failures[key] = {"owner": owner, "provider": prof.name, "output": output,
                                     "exit": rc, "at": _now()}
                    report["failed"].append(owner)
    try:
        if failures or _failures_path().exists():
            state_dir().mkdir(parents=True, exist_ok=True)
            atomic_write_json(_failures_path(), failures)
    except OSError as exc:
        report["errors"].append(f"remove failures not recorded: {exc}")
    return report


# ── reclaim (the sweep, and a Hive's Host) ───────────────────────────────────
def _free_gb(value: Any) -> Optional[float]:
    """*value* as a non-negative finite number of GB, else None (a bool is no number)."""
    import math
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    v = float(value)
    return v if math.isfinite(v) and v >= 0 else None


def _reclaimed(stdout: str) -> dict:
    """``{"free_gb_before", "free_gb_after"}`` from a reclaim's stdout; ValueError when it
    is not that JSON."""
    doc = json.loads(stdout)
    if not isinstance(doc, dict):
        raise ValueError("its output is not a JSON object")
    got = {k: _free_gb(doc.get(k)) for k in ("free_gb_before", "free_gb_after")}
    bad = [k for k, v in got.items() if v is None]
    if bad:
        raise ValueError(f"{bad[0]} is not a non-negative number")
    return got


def reclaim(min_free_gb: float = RECLAIM_TARGET_GB) -> dict:
    """``reclaim`` of each provider that declares one, with *min_free_gb* (module doc):
    ``{"providers": [{"provider", "free_gb_before", "free_gb_after"}], "errors": [...],
    "freed_gb": <what they freed together>}``, ``"busy": True`` (nothing run) while another
    reclaim of this machine runs. A failure is logged and listed, never raised; no
    provider with ``reclaim``: nothing runs."""
    from core.run_lock import try_run_lock
    report: dict = {"providers": [], "errors": [], "freed_gb": 0.0}
    provs = [p for p in providers() if p.workspace.reclaim]
    if not provs:
        return report
    import time
    payload = json.dumps({"min_free_gb": min_free_gb})
    with try_run_lock(state_dir() / "locks" / "reclaim") as got:
        if not got:
            report["busy"] = True
            return report
        deadline = time.monotonic() + RECLAIM_TIMEOUT_S
        for prof in provs:
            left = deadline - time.monotonic()
            if left < 1:
                rc, out, err = None, "", "not run: the reclaim's time was used up"
            else:
                rc, out, err = _exec(shlex.split(prof.workspace.reclaim), payload, left)
            try:
                if rc != 0:
                    raise ValueError(_failed("reclaim", rc, out, err))
                row = _reclaimed(out)
            except (ValueError, TypeError) as exc:
                why = clean_line(f"{prof.name}: {exc}", OUTPUT_MAX)
                logger.warning("build workspace reclaim failed: %s", why)
                report["errors"].append(why)
                continue
            report["providers"].append({"provider": prof.name, **row})
    report["freed_gb"] = round(sum(max(0.0, r["free_gb_after"] - r["free_gb_before"])
                                   for r in report["providers"]), 1)
    return report


#: the one worker ``start_reclaim`` runs reclaims on: never the scheduler's thread or the
#: Hive's default pool, which other requests share
_RECLAIM_POOL: "Optional[Any]" = None


def start_reclaim(min_free_gb: float = RECLAIM_TARGET_GB, first: Optional[Callable[[], dict]] = None) -> Any:
    """``reclaim`` on this process's reclaim worker; the ``concurrent.futures.Future`` of its
    report (a failure is logged by ``reclaim``; an exception is logged here as well).
    *first*: run on the same worker before the providers, its result in the report as
    ``scratch`` (routers/hive_brains: the Hive's scratch, core/hive_workspace
    ``clear_scratch``); a failure of it is logged and the providers still run."""
    global _RECLAIM_POOL
    from concurrent.futures import ThreadPoolExecutor
    if _RECLAIM_POOL is None:
        _RECLAIM_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="build-reclaim")

    def both(gb: float) -> dict:
        try:
            done = first() if first is not None else None
        except Exception as exc:  # noqa: BLE001 — the providers' reclaim still runs
            logger.warning("build workspace reclaim: its first step failed (%s)", type(exc).__name__)
            done = {"cleared": False, "why": "failed", "removed": 0, "freed_gb": 0.0}
        report = reclaim(gb)
        return report if first is None else {**report, "scratch": done}
    fut = _RECLAIM_POOL.submit(both, min_free_gb)

    def done(f: Any) -> None:
        if not f.cancelled() and f.exception() is not None:
            logger.warning("build workspace reclaim failed: %s", f.exception())
        elif not f.cancelled() and (f.result() or {}).get("freed_gb"):
            logger.info("build workspace reclaim freed %s GB: %s", f.result()["freed_gb"],
                        f.result()["providers"])
    fut.add_done_callback(done)
    return fut
