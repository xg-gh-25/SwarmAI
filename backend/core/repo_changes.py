"""repo_changes — which repos are bound, and which roots a diff may be read from.

The bound code repos come from Projects/*/bindings.yaml only (never run.json). One
object store is one repo (``repo_identities``); ``authorized_root`` admits a bound
repo or the main checkout of a bound repo's store, and is what the Canvas Changes
tree diffs (core/session_changes.tree_diff) and the terminal's working repo check.

Read-only (``GIT_OPTIONAL_LOCKS=0``), bounded by GIT_TIMEOUT_S. Blocking: run it in
an executor pool.

Which Brains hide SwarmAI in a repository (``hidden_brains``, ``attribution_off_roots``)
is read from the same files: a Brain whose ``bindings.yaml`` says ``attribution: none``
(``core.ddd_bindings.BindingsDoc``) hides it in every repository it binds.

Public: ``allowed_roots``, ``repo_identities``, ``authorized_root``, ``attribution_off_roots``,
``hidden_brains``, ``harness_state``, ``RepoChangesError``.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import threading

logger = logging.getLogger(__name__)

GIT_TIMEOUT_S = 10.0


class RepoChangesError(Exception):
    """Bad input (unknown repo, malformed sha or path) or a failed git call."""


def _git(root: str, *args: str, ok: tuple[int, ...] = (0,)) -> str:
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C"}
    try:
        r = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True,  # lifetime: a short local git command; starts no long-lived children
                           timeout=GIT_TIMEOUT_S, env=env)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RepoChangesError(f"git {args[0]} failed: {exc}") from exc
    if r.returncode not in ok:
        raise RepoChangesError(f"git {args[0]}: {(r.stderr or r.stdout).strip()[:200]}")
    return r.stdout


def allowed_roots() -> dict[str, str]:
    """{realpath root: repo name} of every bound code repo with a checkout on disk."""
    return {root: name for root, (name, _project) in _bindings().items()}


def bound_projects() -> dict[str, str]:
    """{realpath root: project} of every bound code repo with a checkout on disk."""
    return {root: project for root, (_name, project) in _bindings().items()}


def attribution_off_roots() -> set[str]:
    """Realpath roots of the bound code repos with a checkout on disk that a Brain whose
    ``bindings.yaml`` says ``attribution: none`` binds (``hidden_brains``: any binding
    Brain saying it makes the repository hidden)."""
    return set(hidden_brains())


def hidden_brains() -> dict[str, list[str]]:
    """{realpath root: [Brain, ...]} of the bound code repos with a checkout on disk, each
    with the Brains binding it whose ``bindings.yaml`` says ``attribution: none``, sorted;
    a repository no such Brain binds is not in it. ``harness_state`` also says which
    hiding Brains' bindings could not be read."""
    return harness_state()[0]


def harness_state() -> "tuple[dict[str, list[str]], list[str]]":
    """(``hidden_brains``, the hiding Brains whose repositories cannot be known: a Brain
    whose ``bindings.yaml`` is there but cannot be loaded while what it says about
    ``attribution`` is not plainly ``swarm`` (``_may_hide``), or ``*`` when the workspace's
    ``Projects/`` cannot be listed). A reader that must not let SwarmAI's identity through
    (SHIP's harness check) holds while the second list is not empty: it cannot tell whether
    the repository it delivers is one of theirs."""
    failed: list[str] = []
    out: dict[str, list[str]] = {}
    for project, doc in _docs(failed):
        if getattr(doc, "attribution", "swarm") != "none":
            continue
        for root, _name in _roots(doc):
            brains = out.setdefault(root, [])
            if project not in brains:
                brains.append(project)
    unresolved = sorted(p for p in failed if p == "*" or _may_hide(p))
    return {root: sorted(brains) for root, brains in out.items()}, unresolved


def hidden_clones() -> dict[str, list[str]]:
    """{``clone_key`` of a binding's ``clone``: [Brain, ...]} of every binding (with a
    checkout on disk or not) of the Brains whose ``bindings.yaml`` says ``attribution:
    none``, sorted. It names a repository the way ``hidden_brains`` cannot: by its remote,
    so a clone at a path no binding names (a Hive's per-dispatch clone, any other checkout)
    is still known as one of theirs (``origin_key``). One remote is one repository: a
    checkout another Brain binds by its path is hidden too when a hiding Brain binds its
    remote, as any binding Brain saying ``attribution: none`` hides a repository. A
    ``clone`` that is no accepted git URL has no key and is not in it."""
    out: dict[str, list[str]] = {}
    for project, doc in _docs():
        if getattr(doc, "attribution", "swarm") != "none":
            continue
        for b in doc.bindings:
            key = clone_key(getattr(b, "clone", None))
            if key is None:
                continue
            brains = out.setdefault(key, [])
            if project not in brains:
                brains.append(project)
    return {key: sorted(brains) for key, brains in out.items()}


def clone_key(url: "str | None") -> "str | None":
    """One repository's remote as ``<host>/<path>``, by the rule a Hive accepts a dispatched
    repository's URL with (``task_repos._split``): the https, ``git@`` and ``ssh://`` forms
    of one host and path are one repository, whatever the port, the ssh user, a trailing
    ``.git`` or the case of the host. None for what that rule does not accept (a local path,
    a ``file://`` URL, an internal binding's checkout command, an empty value): such a
    binding is known by its checkout path only."""
    from core.task_repos import TaskRepoError, _split
    text = str(url or "").strip().rstrip("/")
    if not text:
        return None
    try:
        host, segs = _split(text)
    except TaskRepoError:
        return None
    return "/".join([host, *segs])


_REMOTE = re.compile(r'^\s*\[\s*remote\s+"origin"\s*\]\s*$', re.IGNORECASE)
_SECTION = re.compile(r"^\s*\[")
_URL_LINE = re.compile(r"^\s*url\s*=\s*(.+?)\s*$", re.IGNORECASE)


def _first_line(path: str) -> "str | None":
    """The first line of the regular file *path*, at most 4096 characters (a FIFO, a
    directory or anything else is never opened: the guidance hook must not block)."""
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.readline(4096).strip()


def origin_key(root: str) -> "str | None":
    """``clone_key`` of the ``origin`` remote of the repository at *root* (a checkout or a
    linked worktree, whose config is its common git directory's), read from the config
    file itself: no git runs in a path a tool call names, and only regular files are
    opened. None when *root* holds no git directory, has no origin, or its config cannot
    be read. Read as git writes a clone's config (``url = <url>`` under ``[remote
    "origin"]``, an unquoted ``#`` or ``;`` comment dropped); an ``[include]``, a
    ``config.worktree`` or a ``url.<base>.insteadOf`` rewrite is not followed (fail open:
    the repository is then known by its path only)."""
    try:
        dot = os.path.join(root, ".git")
        if os.path.isdir(dot):
            gitdir = dot
        else:
            line = _first_line(dot)
            if not line or not line.startswith("gitdir:"):
                return None
            gitdir = os.path.join(root, line[len("gitdir:"):].strip())
        common = gitdir
        shared = _first_line(os.path.join(gitdir, "commondir"))
        if shared:
            common = os.path.join(gitdir, shared)
        config = os.path.join(common, "config")
        if not os.path.isfile(config):
            return None
        with open(config, encoding="utf-8", errors="replace") as fh:
            inside = False
            for raw in fh.read(1 << 20).splitlines():
                if _REMOTE.match(raw):
                    inside = True
                elif _SECTION.match(raw):
                    inside = False
                elif inside:
                    m = _URL_LINE.match(raw)
                    if m:
                        value = m.group(1).strip()
                        if value.startswith('"'):
                            value = value[1:].split('"', 1)[0]
                        else:
                            value = re.split(r"\s[#;]", value, 1)[0].strip()
                        return clone_key(value)
    except (OSError, ValueError):
        return None
    return None


#: a top-level ``attribution:`` line of a bindings.yaml YAML itself cannot read
_ATTRIBUTION_LINE = re.compile(r"^attribution[ \t]*:(.*)$", re.MULTILINE)


def _may_hide(project: str) -> bool:
    """Whether the Brain *project*, whose bindings.yaml did not load, may say
    ``attribution: none``: True unless what the file says about ``attribution`` is
    plainly the default (no key, an empty one, ``swarm``, or a file that is not a mapping
    at all, so has no such key). Read as YAML first, then,
    when YAML cannot read it, from a top-level ``attribution:`` line; a file that cannot
    be read at all may say anything (True)."""
    try:
        import yaml
        from core.project_registry import get_swarmws
        path = os.path.join(str(get_swarmws()), "Projects", project, "bindings.yaml")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except Exception as exc:  # noqa: BLE001 — unreadable: it may say anything
        logger.warning("repo_changes: %s bindings.yaml unreadable (%s); it may hide SwarmAI",
                       project, type(exc).__name__)
        return True
    try:
        data = yaml.safe_load(text)
    except Exception as exc:  # noqa: BLE001 — not YAML: look for the line itself
        logger.debug("repo_changes: %s bindings.yaml is not YAML (%s)", project, type(exc).__name__)
        found = _ATTRIBUTION_LINE.search(text)
        if found is None:
            return False
        value = found.group(1).split("#", 1)[0].strip().strip("'\"")
        return value not in ("", "swarm", "~", "null")
    if not isinstance(data, dict):
        return False         # no top-level key at all: it says nothing about attribution
    return data.get("attribution") not in (None, "swarm")


def _bindings() -> dict[str, tuple[str, str]]:
    """{realpath root: (repo name, project)} from every Projects/<P>/bindings.yaml —
    the project is the one whose bindings name the repo, not a name match."""
    out: dict[str, tuple[str, str]] = {}
    for project, doc in _docs():
        for real, name in _roots(doc):
            out.setdefault(real, (name, project))
    return out


def _docs(failed: "list[str] | None" = None):
    """(project, BindingsDoc) of every readable Projects/<P>/bindings.yaml, by name.
    *failed*: gets the name of each project whose bindings.yaml is there but cannot be
    loaded, and ``*`` when ``Projects/`` cannot be listed (a workspace with no ``Projects/``
    has no bindings: nothing is added)."""
    try:
        from core.ddd_bindings import load_bindings
        from core.project_registry import get_swarmws
        projects = os.path.join(str(get_swarmws()), "Projects")
        names = sorted(os.listdir(projects))
    except FileNotFoundError:
        return                       # no Projects/: no Brain binds anything
    except Exception as exc:  # noqa: BLE001 — no workspace = no rows
        logger.debug("repo_changes: bindings unavailable: %s", exc)
        if failed is not None:
            failed.append("*")
        return
    for project in names:
        path = os.path.join(projects, project, "bindings.yaml")
        if not os.path.isfile(path):
            continue
        try:
            doc = load_bindings(path)
        except Exception as exc:  # noqa: BLE001 — one bad project never hides the others
            logger.warning("repo_changes: %s unreadable, skipped: %s", path, exc)
            if failed is not None:
                failed.append(project)
            continue
        yield project, doc


def _roots(doc) -> list[tuple[str, str]]:
    """(realpath root, repo name) of *doc*'s bindings with a checkout on disk."""
    out = []
    for b in doc.bindings:
        wt = getattr(b, "worktree", None)
        if not wt:
            continue
        real = os.path.realpath(os.path.expanduser(wt))
        if os.path.isdir(real):
            out.append((real, b.repo))
    return out


# Repo identity (design canvas-changes-from-turns.md D3): one object store = one
# repo. Two bindings that are worktrees of one store are one repo; a turn card's
# gitRoot (the store's main checkout, turn_changes._main_checkout) is authorized
# when its store is bound. git runs only in bound paths, never in a path a request
# names. Cached for the same set of bound paths.
_IDENT_CACHE: tuple[tuple, list[dict]] = ((), [])
_IDENT_LOCK = threading.Lock()


def _git_entry_id(root: str) -> tuple[int, int] | None:
    """(device, inode) of *root*/.git (a directory or a worktree's file); None if absent."""
    try:
        st = os.stat(os.path.join(root, ".git"))
    except OSError:
        return None
    return (st.st_dev, st.st_ino)


def repo_identities() -> list[dict]:
    """One entry per object store among the bound repos: ``{common, store, root, name,
    roots}`` — ``store`` the common dir plus its inode (a cache key that changes when
    the store is replaced), ``root`` the store's main checkout (else its first bound
    path), ``roots`` every bound path of it plus that main checkout. Blocking."""
    global _IDENT_CACHE
    bound = allowed_roots()
    # the .git entry's identity is in the key: a repo replaced at the same path
    # (re-cloned, relinked) is looked up again
    key = tuple(sorted((root, name, _git_entry_id(root)) for root, name in bound.items()))
    with _IDENT_LOCK:
        if _IDENT_CACHE[0] == key and key:
            return _IDENT_CACHE[1]
    by_common: dict[str, dict] = {}
    for root, name in sorted(bound.items()):
        try:
            common = os.path.realpath(_git(root, "rev-parse", "--path-format=absolute",
                                           "--git-common-dir").strip())
        except RepoChangesError as exc:
            logger.info("repo_changes: %s has no git store: %s", root, exc)
            continue
        main = os.path.dirname(common) if os.path.basename(common) == ".git" else root
        try:
            st = os.stat(common)
            store = f"{common}|{st.st_dev}:{st.st_ino}"
        except OSError:
            store = common
        ident = by_common.setdefault(common, {"common": common, "store": store,
                                              "root": main if os.path.isdir(main) else root,
                                              "name": name, "roots": set()})
        ident["roots"].update({root, ident["root"]})
    out = list(by_common.values())
    with _IDENT_LOCK:
        _IDENT_CACHE = (key, out)
    return out


def authorized_root(root: str) -> str | None:
    """*root* as a real path when it is a bound repo or the main checkout of a bound
    repo's object store, else None. No git call on *root*; no run.json."""
    real = os.path.realpath(root or "")
    if not real:
        return None
    for ident in repo_identities():
        if real in ident["roots"]:
            return real
    return None

