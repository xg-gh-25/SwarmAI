"""FastAPI router for the SwarmWS single-workspace model.

This module provides the REST API endpoints for managing the singleton
SwarmWS workspace and its filesystem operations (folders,
files, renaming).  It is registered with a prefix in ``main.py``.

Public endpoints:

- ``GET  /workspace``              — Retrieve singleton workspace config
- ``GET  /workspace/locations``    — SwarmWS + declared local repos (Workspace overlay)
- ``GET  /workspace/summary``      — One location's uncommitted count / last commit
- ``GET  /workspace/tree``         — Return a location's filesystem tree as nested JSON
- ``GET  /workspace/file/committed`` — Return last committed version of a file (git show HEAD:<path>)
- ``POST /workspace/folders``      — Create a folder inside the workspace
- ``POST /workspace/upload``       — Put a file from the person's computer into a folder
- ``PUT  /workspace/rename``       — Rename / move an item

Helper functions:

- ``_should_include``      — Root-level filter: hide infrastructure, pass system items + user dirs
- ``_get_git_status``      — Run ``git status --porcelain`` and return {path: status} dict
- ``_build_tree``          — Recursive tree builder with depth bounding, sorting, and git status
- ``_is_readonly_context_file`` — Check if a path is a readonly system-default context file

Helper models (request bodies):

- ``FolderCreateRequest``  — ``path: str``
- ``FolderDeleteRequest``  — ``path: str``
- ``FolderRenameRequest``  — ``old_path: str``, ``new_path: str``
"""

import base64
import functools
import hashlib
import itertools
import json
import logging
import asyncio
import mimetypes
import os
import re
import shutil
import subprocess
import threading
import time
import unicodedata
from pathlib import Path
from typing import BinaryIO, Callable, Iterator, Optional

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict
from send2trash import send2trash
from starlette.datastructures import UploadFile as StarletteUploadFile

from core import caller_identity, executors, file_ticket
from core import workspace_locations as wl
from core.context_directory_loader import CONTEXT_FILES
from core.swarm_workspace_manager import SYSTEM_MANAGED_FOLDERS, swarm_workspace_manager
from database import db
from utils.disk_spelling import on_disk
from utils.newlines import keep_newlines, to_lf
from utils.text_sniff import is_text_on_disk
from schemas.workspace_config import WorkspaceConfigResponse

logger = logging.getLogger(__name__)


def _GIT_READ_ENV() -> dict:
    """Environment for this module's git calls: ``GIT_OPTIONAL_LOCKS=0`` so a
    read (status / diff / log) never refreshes the index, which would take
    .git/index.lock and collide with chat's per-turn snapshot (design
    left-nav-backend-and-visual-system.md B5)."""
    return {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}

# Latch so the readonly-context check's fail-open degrade (see
# _is_readonly_context_file) is warned once per process rather than on every
# workspace file resolution.
_WARNED_READONLY_CHECK: set[bool] = set()

# ─── ETag / tree cache ────────────────────────────────────────────────────────
# The frontend polls /workspace/tree every 30s.  Running `git status` +
# recursive iterdir on every poll wastes ~50ms CPU per call — the #1 source
# of idle CPU burn.  This cache short-circuits the work:
#   - _etag_cache stores (etag_value, response_bytes, timestamp)
#   - If <5s have passed since last computation, reuse cached ETag directly
#   - Even when recomputing, git+fs work is offloaded to a thread
_ETAG_CACHE_TTL = 5.0  # seconds — at most 1 real scan per 5s; frontend polls every 30s
_etag_cache: dict[str, tuple[str, bytes, float]] = {}  # key=depth → (etag, body, time)
# Thread safety: _etag_cache is read from the event loop (fast path) and written
# from asyncio.to_thread (slow path).  Python's GIL makes individual dict ops
# atomic, and _invalidate_tree_cache().clear() is also atomic.  The worst case
# is serving one stale response after a mutation — acceptable for a polling cache.


def _invalidate_tree_cache() -> None:
    """Clear the ETag cache after a workspace mutation (create/delete/rename/save).

    Forces the next ``/workspace/tree`` poll to recompute git+fs state.
    """
    _etag_cache.clear()
    wl.invalidate()

router = APIRouter(tags=["workspace-api"])

MAX_PREVIEW_SIZE = 50 * 1024 * 1024  # 50 MB


# ─────────────────────────────────────────────────────────────────────────────
# Request body models for folder operations
# ─────────────────────────────────────────────────────────────────────────────

class FolderCreateRequest(BaseModel):
    """Request body for creating a folder."""
    model_config = ConfigDict(extra="forbid")  # a Workspace repo location is read-only
    path: str
    expected_revision: str | None = None


class FolderDeleteRequest(BaseModel):
    """Request body for deleting a folder or file."""
    model_config = ConfigDict(extra="forbid")  # a Workspace repo location is read-only
    path: str
    expected_revision: str | None = None


class FolderRenameRequest(BaseModel):
    """Request body for renaming / moving an item."""
    model_config = ConfigDict(extra="forbid")  # a Workspace repo location is read-only
    old_path: str
    new_path: str
    expected_revision: str | None = None


def _cdf_revision(path: Path) -> str:
    """Use WRITER's revision helper; hash locally only before that workstream lands."""
    from core.ingestion import api
    try:
        return api.revision_of(path)
    except ModuleNotFoundError:
        return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""


def _cdf_is_governed(path: Path) -> bool:
    """Use WRITER's runtime classifier; pre-integration branches have no classifier."""
    from core.ingestion import api
    try:
        return api.is_governed(path)
    except ModuleNotFoundError:
        return False


# ─────────────────────────────────────────────────────────────────────────────
# Helper
# ─────────────────────────────────────────────────────────────────────────────

async def _get_workspace_path() -> str:
    """Return the expanded absolute workspace root path.

    Reads the singleton workspace config from the database and expands
    any path placeholders.

    Returns:
        Expanded absolute path to the workspace root.

    Raises:
        HTTPException: 404 if no workspace config exists.
    """
    config = await db.workspace_config.get_config()
    if config is None:
        raise HTTPException(status_code=404, detail="Workspace not configured")
    return swarm_workspace_manager.expand_path(config["file_path"])

def _validate_relative_path(relative_path: str, workspace_root: str) -> Path:
    """Validate that a relative path resolves within the workspace root.

    Prevents path traversal attacks by resolving the full path and
    verifying it stays under the workspace root.

    Args:
        relative_path: User-supplied relative path.
        workspace_root: Expanded absolute workspace root.

    Returns:
        The resolved absolute Path.

    Raises:
        HTTPException: 400 if path is empty, contains traversal, or escapes root.
    """
    stripped = relative_path.strip("/").replace("\\", "/")
    if not stripped:
        raise HTTPException(status_code=400, detail="Path cannot be empty")

    resolved = (Path(workspace_root) / stripped).resolve()
    root_resolved = Path(workspace_root).resolve()

    if not resolved.is_relative_to(root_resolved):
        raise HTTPException(status_code=400, detail="Path traversal not allowed")

    return resolved


# ─────────────────────────────────────────────────────────────────────────────
# Workspace config endpoints
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/workspace", response_model=WorkspaceConfigResponse)
async def get_workspace():
    """Get the singleton workspace configuration."""
    config = await db.workspace_config.get_config()
    if config is None:
        raise HTTPException(status_code=404, detail="Workspace not configured")

    config["file_path"] = swarm_workspace_manager.expand_path(config["file_path"])
    return WorkspaceConfigResponse(**config)


# ─────────────────────────────────────────────────────────────────────────────
# Workspace tree endpoint
# ─────────────────────────────────────────────────────────────────────────────


# Internal directories that exist on disk but should not appear in the
# workspace explorer tree.  These are runtime/system data, not user content.
# .git is excluded because its internals are not useful to browse.
_HIDDEN_DIRS = frozenset({"chats", ".git", "Services"})

# Root-level items that the frontend displays in a separate "System" section.
# These MUST pass through _should_include so the frontend can extract them.
_SYSTEM_ITEMS = frozenset({".context", ".claude", "config.json", "proactive_state.json"})

# Root-level directories that are system/infrastructure — hidden from explorer.
# Not in _SYSTEM_ITEMS (frontend doesn't use them), not user content.
_HIDDEN_ROOT_DIRS = frozenset({
    ".pytest_cache",  # Dev artifact
    "config-backup",  # System backup
    "db-export",      # Database export (system)
    "output",         # Legacy output dir
    "workspace",      # System workspace dir
})


def _should_include(
    name: str, *, is_root: bool = False, is_dir: bool = False
) -> bool:
    """Return True if a file/directory name should appear in the tree.

    Filtering strategy:
    - At root level: show _SYSTEM_ITEMS (frontend extracts to System section),
      show user content directories (Knowledge, Projects, Attachments, etc.),
      hide everything else (infrastructure files, system-only dirs).
    - At all levels: hide directories in ``_HIDDEN_DIRS`` (chats, .git, Services).
    - Below root: show everything (user content lives in subdirectories).
    """
    if name in _HIDDEN_DIRS:
        return False
    if is_root:
        # System items always pass through (frontend needs them)
        if name in _SYSTEM_ITEMS:
            return True
        if not is_dir:
            # All other root-level files are infrastructure artifacts
            return False
        if name in _HIDDEN_ROOT_DIRS:
            return False
    return True


def _get_git_status(workspace_root: Path, pathspec: str | None = None) -> dict[str, str]:
    """Run ``git status --porcelain -z`` and return a dict of {relative_path: status}.

    Uses ``-z`` for NUL-separated output to avoid quoting of paths with spaces
    or special characters.

    Status values match the GitStatus type on the frontend:
    - 'added', 'modified', 'deleted', 'renamed', 'untracked', 'conflicting'

    *pathspec* (optional): when provided, git scopes the scan to that
    workspace-relative path (``git status ... -- <pathspec>``) instead of the
    whole repo. Returned keys stay workspace-relative regardless — git always
    reports paths relative to the repo root, not to the pathspec — so
    ``_build_tree`` prefix-matching is unaffected. Used by the lazy-expand
    endpoint to avoid an O(whole-repo) scan on every directory expand.

    Returns an empty dict if the workspace is not a git repo or git fails.
    """
    git_dir = workspace_root / ".git"
    if not git_dir.is_dir():
        return {}

    try:
        # Use -unormal (default) instead of -uall.  -uall recursively
        # enumerates every untracked file in every directory — extremely
        # expensive on large repos (100ms+).  -unormal shows untracked
        # *directories* as a single entry, which is sufficient for the
        # explorer's change indicators and costs ~5ms instead.
        cmd = ["git", "status", "--porcelain", "-z", "-unormal"]
        if pathspec:
            # Everything after ``--`` is a pathspec, not a flag — safe even if
            # the path begins with a dash. Scopes the scan to this subtree.
            cmd += ["--", pathspec]
        result = subprocess.run(  # lifetime: a short local git command; starts no long-lived children
            cmd,
            cwd=str(workspace_root),
            capture_output=True,
            text=True,
            timeout=5,
            env=_GIT_READ_ENV(),
        )
        if result.returncode != 0:
            return {}
    except (OSError, subprocess.TimeoutExpired):
        return {}

    status_map: dict[str, str] = {}
    # -z output: entries separated by NUL, renames have two NUL-separated paths
    entries = result.stdout.split("\0")
    i = 0
    while i < len(entries):
        entry = entries[i]
        if len(entry) < 4:
            i += 1
            continue

        xy = entry[:2]
        filepath = entry[3:]

        # Renames: the next NUL-separated entry is the destination path
        if xy[0] == "R" or xy[1] == "R":
            i += 1
            if i < len(entries):
                filepath = entries[i]  # use the destination (new) path

        # Normalize path separators
        filepath = filepath.replace("\\", "/")

        # Map git status codes to our GitStatus enum
        if "U" in xy or (xy[0] == "A" and xy[1] == "A") or (xy[0] == "D" and xy[1] == "D"):
            status_map[filepath] = "conflicting"
        elif xy[0] == "R" or xy[1] == "R":
            status_map[filepath] = "renamed"
        elif xy == "??":
            status_map[filepath] = "untracked"
        elif "D" in xy:
            status_map[filepath] = "deleted"
        elif "A" in xy:
            status_map[filepath] = "added"
        elif "M" in xy or "T" in xy:
            status_map[filepath] = "modified"

        i += 1

    return status_map


def _build_tree(
    root: Path,
    workspace_root: Path,
    depth: int,
    git_status: dict[str, str] | None = None,
    subrepo_status_fn: "Callable[[Path], dict[str, str]] | None" = None,
    *,
    repo_mode: bool = False,
) -> list[dict]:
    """Build a nested tree of workspace entries.

    Walks *root* up to *depth* levels, excluding hidden entries (except
    ``.project.json``).  Directories are sorted before files; both groups
    are sorted alphabetically.

    *subrepo_status_fn* is an optional cached git-status getter that avoids
    duplicate subprocess spawns for symlinked sub-repos across calls.

    *repo_mode* (a Workspace repo location, read-only): list every entry except
    ``workspace_locations.REPO_SKIP_DIRS``, flag dot entries ``hidden``, and never
    descend a symlinked directory (it may point out of the repo).
    Directories carry ``changed_count``: how many changed entries sit under them.

    Each node is a plain dict, so it can be serialised directly by FastAPI.
    """
    if depth <= 0:
        return []

    try:
        entries = list(root.iterdir())
    except OSError:
        return []

    # Partition into dirs and files, filtering hidden entries
    is_root = root == workspace_root
    dirs: list[Path] = []
    files: list[Path] = []
    for entry in entries:
        entry_is_dir = entry.is_dir()
        if repo_mode:
            if entry.name == ".git" or (entry_is_dir and entry.name in wl.REPO_SKIP_DIRS):
                continue
        elif not _should_include(entry.name, is_root=is_root, is_dir=entry_is_dir):
            continue
        if entry_is_dir:
            dirs.append(entry)
        else:
            files.append(entry)

    # Sort: directories first (alphabetically), then files (alphabetically)
    dirs.sort(key=lambda p: p.name.lower())
    files.sort(key=lambda p: p.name.lower())

    result: list[dict] = []

    for d in dirs:
        rel_path = str(d.relative_to(workspace_root)).replace("\\", "/")

        # Detect symlinked directories that are separate git repos.
        # The parent workspace's git status won't cover files inside these —
        # we need to run git status from the symlink target's own repo root.
        child_git_status = git_status
        if repo_mode and d.is_symlink():
            node = {"name": d.name, "path": rel_path, "type": "directory", "children": None,
                    "is_symlink": True}
            if d.name.startswith("."):
                node["hidden"] = True
            result.append(node)
            continue
        resolved = d.resolve()
        git_path = resolved / ".git"
        if not repo_mode and d.is_symlink() and (git_path.is_dir() or git_path.is_file()):
            # Use cached getter if available to avoid duplicate subprocess spawns
            sub_status = subrepo_status_fn(resolved) if subrepo_status_fn else _get_git_status(resolved)
            # Re-key sub-repo paths relative to the workspace root
            child_git_status = dict(git_status) if git_status else {}
            for sub_path, sub_st in sub_status.items():
                child_git_status[f"{rel_path}/{sub_path}"] = sub_st

        children = _build_tree(d, workspace_root, depth - 1, child_git_status, subrepo_status_fn,
                               repo_mode=repo_mode) if depth > 1 else None

        # Directory git status: check direct match first, then inherit from children
        dir_status = None
        effective_status = child_git_status or git_status
        if effective_status:
            # Check if this directory itself has a git status entry (e.g., symlink flat-path)
            if rel_path in effective_status:
                dir_status = effective_status[rel_path]
            # Also check if any child file has a git status (prefix scan).
            # Note: if children have status, we upgrade to "modified" even if
            # the directory itself had a more specific status (e.g., "untracked").
            # This is intentional — "modified" is the correct aggregate indicator.
            prefix = rel_path + "/"
            for gpath, gstatus in effective_status.items():
                if gpath.startswith(prefix):
                    dir_status = "modified"
                    break

        node: dict = {
            "name": d.name,
            "path": rel_path,
            "type": "directory",
            "children": children,
        }
        if d.is_symlink():
            node["is_symlink"] = True
        if dir_status:
            node["git_status"] = dir_status
        changed = wl.changed_under(effective_status, rel_path) if effective_status else 0
        if changed:
            node["changed_count"] = changed
        if repo_mode and d.name.startswith("."):
            node["hidden"] = True
        result.append(node)

    for f in files:
        rel_path = str(f.relative_to(workspace_root)).replace("\\", "/")
        node: dict = {
            "name": f.name,
            "path": rel_path,
            "type": "file",
            "children": None,
        }
        if git_status and rel_path in git_status:
            node["git_status"] = git_status[rel_path]
        if repo_mode and f.name.startswith("."):
            node["hidden"] = True
        result.append(node)

    return result


def _collect_subrepo_status_cached(
    entry: Path,
    rel_prefix: str,
    items: list[tuple[str, str]],
    get_status: Callable[[Path], dict[str, str]],
) -> None:
    """If *entry* is a symlink pointing to a separate git repo, run git status
    on that repo and append results (re-keyed under *rel_prefix*) to *items*.

    Handles both standard repos (.git is a directory) and worktrees (.git is
    a file containing ``gitdir: ...``). The *get_status* callable should be a per-invocation cached function
    that deduplicates git status calls across ETag computation and tree building.
    """
    if entry.is_symlink() and entry.is_dir():
        try:
            resolved = entry.resolve()
            git_path = resolved / ".git"
            if git_path.is_dir() or git_path.is_file():
                sub_status = get_status(resolved)
                for sp, ss in sub_status.items():
                    items.append((f"{rel_prefix}/{sp}", ss))
        except OSError:
            pass


def _tree_fingerprint(nodes: list[dict]) -> str:
    """Derive a deterministic structure fingerprint from an ALREADY-BUILT tree.

    Replaces the old ``_fs_fingerprint`` second filesystem walk: ``_build_tree``
    has already visited (and filtered + sorted) every included entry, so the tree
    it returns encodes the exact same visible structure. Walking it in-memory
    costs zero extra ``iterdir()`` syscalls.

    Encodes ``name:type`` per node (so a file↔directory type-flip at the same name
    changes the fingerprint) and recurses into children. A depth-truncated dir
    (``children is None``) contributes its own ``name:type`` — its presence is the
    signal — and recursion stops there, exactly where the fs walk stopped at its
    depth bound. Detects adds/deletes (name set changes), renames (name changes),
    and type-flips (type token changes). ETag value need not match the old scheme —
    ETags are opaque and reset on deploy; only determinism + change-sensitivity matter.
    """
    parts: list[str] = []
    for n in nodes:
        token = f"{n['name']}:{n['type']}"
        children = n.get("children")
        if isinstance(children, list):
            token += "(" + _tree_fingerprint(children) + ")"
        parts.append(token)
    return ",".join(parts)


def _compute_etag_and_tree_sync(workspace_root: Path, depth: int) -> tuple[str, bytes]:
    """Compute ETag + serialised tree JSON in a worker thread.

    This is the EXPENSIVE function that runs ``git status``, iterdir(),
    and tree building.  By running it in ``asyncio.to_thread`` we keep
    the event loop free for SSE heartbeats and other I/O.

    Uses a per-invocation sub-repo cache so each symlinked project is
    scanned at most once (shared between ETag computation and tree building).
    """
    # The same cached, single-flight scan /workspace/summary uses, so one overlay
    # open runs git status in SwarmWS once (workspace_locations.status_map).
    git_status = wl.status_map(workspace_root)

    # Per-invocation cache: resolved_path → {relative_path: status}
    # Prevents duplicate git status calls for symlinked sub-repos
    # (called once during ETag scan, reused during _build_tree).
    subrepo_cache: dict[str, dict[str, str]] = {}

    def _get_subrepo_status_cached(resolved: Path) -> dict[str, str]:
        """Return git status for a sub-repo, caching by resolved path."""
        key = str(resolved)
        if key not in subrepo_cache:
            subrepo_cache[key] = _get_git_status(resolved)
        return subrepo_cache[key]

    # Collect sub-repo status (symlinked projects)
    all_status_items = list(git_status.items())
    try:
        for entry in workspace_root.iterdir():
            _collect_subrepo_status_cached(entry, entry.name, all_status_items, _get_subrepo_status_cached)
            if entry.is_dir():
                try:
                    for child in entry.iterdir():
                        _collect_subrepo_status_cached(
                            child, f"{entry.name}/{child.name}", all_status_items, _get_subrepo_status_cached,
                        )
                except OSError:
                    pass
    except OSError:
        pass
    git_hash = hashlib.md5(json.dumps(sorted(all_status_items)).encode(), usedforsecurity=False).hexdigest()

    # Build the tree ONCE, then derive the structure fingerprint from the
    # in-memory result — no second filesystem walk. _build_tree has already
    # filtered + sorted every visible entry, so _tree_fingerprint(tree) reflects
    # the same structure the old _fs_fingerprint fs-walk did, at zero extra
    # iterdir() cost. (Previously this function walked the FS twice per cache
    # miss: once for the fingerprint, once for the tree.)
    tree = _build_tree(workspace_root, workspace_root, depth, git_status, _get_subrepo_status_cached)
    body = json.dumps(tree).encode()

    fs_hash = hashlib.md5(_tree_fingerprint(tree).encode(), usedforsecurity=False).hexdigest()[:8]
    etag = hashlib.md5(f"{git_hash}:{fs_hash}:{depth}".encode(), usedforsecurity=False).hexdigest()
    etag_value = f'"{etag}"'

    return etag_value, body


async def _location_root(location: str | None) -> tuple[Path, str]:
    """(root, kind) of a Workspace location key; 404 for an unknown key. ``None``
    and ``swarmws`` are SwarmWS (design workspace-working-location.md §3.2)."""
    ws = await _get_workspace_path()
    # not a str: called in-process without the Query default resolved -> SwarmWS
    if not isinstance(location, str) or not location or location == wl.SWARMWS_KEY:
        return Path(ws), "default"
    try:
        return await executors.run_nav(wl.resolve, location, ws)
    except LookupError:
        raise HTTPException(status_code=404, detail="Unknown workspace location")


@router.get("/workspace/locations")
async def list_workspace_locations() -> list[dict]:
    """SwarmWS first, then each declared local repo (a main checkout active in the
    last 30 days). Stats only; no git. Each location is browsed on its own."""
    return await executors.run_nav(wl.list_locations, await _get_workspace_path())


@router.get("/workspace/summary")
async def get_workspace_summary(
    location: str = Query(..., description="A key from /workspace/locations"),
) -> dict:
    """ONE location's light stats: ``changed`` (uncommitted entries on local main)
    and, for a repo, ``last_commit_at`` (epoch seconds)."""
    root, kind = await _location_root(location)
    return await executors.run_nav(wl.summary, root, kind)


def _repo_tree_sync(root: Path, depth: int) -> tuple[str, bytes]:
    """A repo location's tree + ETag (nav pool): one cached status scan, repo filter."""
    tree = _build_tree(root, root, depth, wl.status_map(root), None, repo_mode=True)
    body = json.dumps(tree).encode()
    return f'"{hashlib.md5(body, usedforsecurity=False).hexdigest()}"', body


@router.get("/workspace/tree")
async def get_workspace_tree(
    depth: int = Query(default=3, ge=1, le=10),
    if_none_match: Optional[str] = Header(default=None),
    location: Optional[str] = Query(None, description="A key from /workspace/locations; default SwarmWS"),
    fresh: bool = Query(False, description="The user pressed refresh: rescan now"),
) -> list[dict]:
    """Return the SwarmWS filesystem tree as nested JSON.

    Supports conditional requests via ETag / If-None-Match.
    Returns 304 Not Modified when the workspace tree has not changed.

    Walks the workspace root directory up to ``depth`` levels.
    Each node includes:

    - name: str (display name)
    - path: str (relative to workspace root)
    - type: ``"file"`` | ``"directory"``
    - children: list[node] (for directories, if expanded)

    All files are user-manageable — no lock badges or system-managed
    restrictions.

    Performance: git+fs scan is offloaded to a thread pool and cached
    for 5s to match the 30s frontend poll interval. Sub-repo git status
    calls are deduplicated via per-invocation cache.

    Requirements: 10.1, 11.5, 15.1
    """
    workspace_root, kind = await _location_root(location)

    if not workspace_root.is_dir():
        raise HTTPException(
            status_code=500,
            detail="Workspace root directory does not exist",
        )

    cache_key = str(depth) if kind == "default" else f"{location}:{depth}"
    now = time.monotonic()

    # Fast path: serve from cache if fresh (< 2s old)
    if fresh is True:                     # `is True`: a direct in-process call passes the Query
        _etag_cache.pop(cache_key, None)
        wl.invalidate(workspace_root)
    cached = _etag_cache.get(cache_key)
    if cached:
        cached_etag, cached_body, cached_time = cached
        if now - cached_time < _ETAG_CACHE_TTL:
            if if_none_match and if_none_match.strip() == cached_etag:
                return Response(status_code=304, headers={"ETag": cached_etag})
            return Response(
                content=cached_body,
                media_type="application/json",
                headers={"ETag": cached_etag},
            )

    # Slow path: offload git+fs scan to thread pool (frees event loop)
    etag_value, body = await executors.run_nav(
        _compute_etag_and_tree_sync if kind == "default" else _repo_tree_sync,
        workspace_root, depth,
    )

    # Update cache
    _etag_cache[cache_key] = (etag_value, body, time.monotonic())

    if if_none_match and if_none_match.strip() == etag_value:
        return Response(status_code=304, headers={"ETag": etag_value})

    return Response(
        content=body,
        media_type="application/json",
        headers={"ETag": etag_value},
    )


# ─────────────────────────────────────────────────────────────────────────────
# Lazy-expand: fetch children of a single directory
# ─────────────────────────────────────────────────────────────────────────────


@router.get("/workspace/tree/expand")
async def expand_tree_directory(
    path: str = Query(..., description="Relative path of the directory to expand"),
    depth: int = Query(default=2, ge=1, le=5),
    location: Optional[str] = Query(None, description="A key from /workspace/locations; default SwarmWS"),
) -> list[dict]:
    """Expand a single directory in the workspace tree (lazy loading).

    Returns the children of the specified directory at the given depth.
    Used by the frontend when the user expands a directory that was
    previously returned with ``children: null`` (depth-truncated).
    """
    workspace_root, kind = await _location_root(location)
    target = workspace_root / path

    # Security: ensure path doesn't escape workspace root (BEFORE any fs operation)
    try:
        target.resolve().relative_to(workspace_root.resolve())
    except ValueError:
        raise HTTPException(status_code=403, detail="Path escapes workspace root")

    if not target.is_dir():
        raise HTTPException(status_code=404, detail=f"Directory not found: {path}")

    if kind == "repo":
        status = await executors.run_nav(wl.status_map, workspace_root)
        return await executors.run_nav(_build_tree, target, workspace_root, depth, status, None,
                                       repo_mode=True)

    # Scope the git-status scan to the target subtree only. The full-repo scan
    # (~230ms on a large repo) dominated per-expand latency, yet the expand
    # response only contains this subtree — ancestor status propagation (the
    # reason the full-tree endpoint scans everything) does not apply here.
    # Keys stay workspace-relative, so _build_tree prefix-matching is unaffected.
    git_status = await executors.run_nav(_get_git_status, workspace_root, path)

    # Local subrepo cache for this request (mirrors the closure in _compute_etag_and_tree_sync)
    subrepo_cache: dict[str, dict[str, str]] = {}

    def _subrepo_status_cached(resolved: Path) -> dict[str, str]:
        key = str(resolved)
        if key not in subrepo_cache:
            subrepo_cache[key] = _get_git_status(resolved)
        return subrepo_cache[key]

    children = await executors.run_nav(
        _build_tree, target, workspace_root, depth, git_status, _subrepo_status_cached,
    )
    return children


# ─────────────────────────────────────────────────────────────────────────────
# Workspace file content endpoint
# ─────────────────────────────────────────────────────────────────────────────


def _holds_context_file(target: Path) -> bool:
    """*target* is, or (a directory) holds, a context file read into every prompt
    (``core.context_staging.protected_target``: any protected name in a ``.context``
    directory)."""
    from core import context_staging
    if context_staging.protected_target(str(target)) is not None:
        return True
    try:
        if target.is_dir():
            if target.name == ".context":
                return True
            return any(True for _ in target.rglob(".context"))
    except OSError:
        return True   # cannot tell: treated as holding one
    return False


def write_actor(http: Request, *targets: Path) -> str:
    """The governed-edit journal actor for this request's write of *targets*, after the
    caller checks every workspace write route makes (``request.state.caller``,
    core/caller_identity.py): a context file read into every prompt is the person's to
    edit from the app (``require_person``: 403 for an agent, a job or the system; an
    agent's file-tool write to one is staged by governance_file_gate instead); so is a
    project's ``.project.json``, which holds its level (core/content_level; an agent has
    the project routes and ``PUT /api/ddd/brains/{name}/level``); a job may
    not write what its own sandbox may not (``caller_policy.refuse_job_path``). Returns
    ``user`` for the person, else the caller's label."""
    from core.bots import plugins
    from core.caller_policy import refuse_job_path
    from core.content_level import holds_level
    caller = caller_identity.of_request(http)
    for target in targets:
        if plugins.holds_private(target):
            caller_identity.require_person(caller, "changing a Bot's private folder")
        if _holds_context_file(target):
            caller_identity.require_person(caller, "editing a context file read into every prompt")
        if holds_level(target):
            caller_identity.require_person(caller, "editing the file that holds a project's level")
        refuse_job_path(caller, target)
    return caller_identity.journal_actor(caller)


def _is_readonly_context_file(relative_path: str) -> bool:
    """Check if a file path corresponds to a readonly system-default context file.

    Only applies to files in the ``.context/`` directory.  Returns ``True``
    when the file matches a ``ContextFileSpec`` with ``user_customized=False``
    (system default → readonly).  Returns ``False`` for all other files,
    including user-customized context files and non-context files.

    Falls back to ``False`` on any error (permissive default per Req 9.4).
    """
    try:
        normalized = relative_path.replace("\\", "/")
        if not normalized.startswith(".context/"):
            return False
        filename = normalized.split("/")[-1]
        for spec in CONTEXT_FILES:
            if spec.filename == filename and not spec.user_customized:
                return True
        return False
    except Exception as exc:  # noqa: BLE001
        # Degrade-OBSERVABLE. The permissive default is a documented decision
        # (Req 9.4, see docstring) so it is preserved — but note what permissive
        # MEANS here: False says "not readonly", which ALLOWS the write. If
        # CONTEXT_FILES is ever unimportable or malformed, this fails open and the
        # 0o444 system-default identity files (SWARMAI/IDENTITY/SOUL) become
        # writable through the API. That must not be able to happen quietly.
        # Latch: the failure mode is process-persistent (a broken import/module
        # stays broken), so warn ONCE per process rather than on every file
        # resolution — an unlatched warning here floods the log on every
        # workspace file read and drowns out the signal (mirrors
        # daily_activity_writer._WARNED_SCANNER_IMPORT).
        if not _WARNED_READONLY_CHECK:
            _WARNED_READONLY_CHECK.add(True)
            logger.warning("readonly-context check failed for %r, defaulting to WRITABLE "
                           "(Req 9.4 permissive default) — 0o444 identity files are "
                           "writable through the API until this is fixed: %s",
                           relative_path, exc)
        return False


def _is_path_under(child: Path, parent: Path) -> bool:
    """Return True if *child* is equal to or a descendant of *parent*.

    Uses ``Path.parts`` comparison instead of ``str().startswith()`` to avoid
    prefix-collision attacks (e.g., ``/workspace-evil`` matching ``/workspace``).
    Both paths should be resolved before calling.
    """
    child_parts = child.resolve().parts
    parent_parts = parent.resolve().parts
    return child_parts[: len(parent_parts)] == parent_parts


def _resolve_file_path(
    path: str, workspace_root: Path, *, allowed_external: "set[str] | None" = None,
    map_landed: bool = False, elsewhere: "Callable[[Path], bool] | None" = None,
) -> tuple[Path, bool]:
    """Resolve a file path to an absolute target with external flag.

    Handles both absolute paths (``/Users/.../foo.py``) and workspace-relative
    paths (``Knowledge/Notes/foo.md``).

    Args:
        path: Absolute or workspace-relative file path.
        workspace_root: Resolved workspace root directory.
        allowed_external: An OPT-IN allowlist of resolved-absolute path strings a
            READ caller may render even though they live outside ``$HOME`` — the
            Canvas "surfaced this session" set (run_c014a4f3). Only read routes pass
            it (``_read_target``); every write caller passes
            ``None`` → the home-only guard is preserved (so this NEVER widens the
            PUT write path — the Gate-0 arbitrary-write hole stays closed). Membership
            is compared on the RESOLVED string form (``str(target)``), matching what
            the emit gate records (``str(Path(abs).resolve())``).
        map_landed: READ callers only (``_read_target``): a missing file inside a
            released pipeline-run worktree resolves to the same file in the main
            checkout once that run landed (``run_worktree.landed_path``). The home
            guard still applies to the mapped path.
        elsewhere: READ callers only (``_elsewhere``): whether the resolved file, which is
            in neither place, opens all the same for this request. Asked of the file that
            would be read, after every link and mapping.

    Returns:
        ``(target, is_external)`` — *target* is the resolved absolute path,
        *is_external* is True when the file lives outside the workspace
        (either an absolute path pointing elsewhere, or a symlink traversal).

    Raises:
        HTTPException 400: For relative paths with ``..`` traversal that
            don't resolve through a trusted workspace symlink, or an external
            absolute path neither under ``$HOME`` nor in ``allowed_external`` that
            ``elsewhere`` does not open.
    """
    # Expand a leading ``~`` → ``$HOME`` BEFORE the absolute/relative split, so a path
    # like ``~/Desktop/x.md`` becomes an absolute $HOME path (which the home-only guard
    # then validates) instead of falling into the workspace-relative branch and
    # resolving to a bogus ``<workspace>/~/Desktop/...`` → 404. ``expanduser`` only
    # expands a LEADING ~, so an embedded ``foo/~/bar`` is left intact (no mid-path
    # $HOME injection). This does NOT widen the home-only guard: a ~-expanded path IS
    # under $HOME and is validated by the SAME check below.
    normalized = os.path.expanduser(os.path.normpath(path))

    # ── Absolute path — allow under $HOME, OR (read-only) if surfaced this session or
    #    opened by the person at this computer (``elsewhere``) ──
    if os.path.isabs(normalized):
        target = Path(normalized).resolve()
        home = Path.home().resolve()
        # A Canvas-surfaced external path (recorded at emit time) is renderable even
        # outside $HOME — this is what makes "listed in rail ⇒ renderable" hold. The
        # allowlist is per-session + read-only-caller-only, so it cannot be used to
        # read/write an arbitrary path the session never surfaced (Gate-0 hole).
        surfaced_ok = allowed_external is not None and str(target) in allowed_external
        if map_landed and not target.exists():
            # READ caller only: a rail row recorded inside a pipeline-run worktree that
            # was released after its change landed → the landed file in the main
            # checkout (pipeline-run-worktree §6.4). The home guard below still applies.
            try:
                from core.run_worktree import landed_path
                moved = landed_path(target, workspace_root)
            except Exception as exc:  # noqa: BLE001 — a failed lookup is a plain 404
                logger.debug("landed_path lookup failed for %s: %s", target, exc)
                moved = None
            if moved is not None:
                target = moved
        # a file of the workspace by its whole path is what its relative path names, wherever
        # the data folder is (outside $HOME for some installs)
        is_external = not _is_path_under(target, workspace_root)
        if (is_external and not _is_path_under(target, home) and not surfaced_ok
                and not (elsewhere is not None and elsewhere(target))):
            raise HTTPException(
                status_code=400,
                detail=f"Absolute path must be under user home directory: {path}",
            )
        return target, is_external

    # ── Relative path — apply traversal guard ──
    if ".." in path.split("/"):
        raise HTTPException(status_code=400, detail=f"Path traversal not allowed: {path}")

    target = (workspace_root / path).resolve()
    is_external = not _is_path_under(target, workspace_root)

    # Relative path that escapes the workspace must go through a symlink
    if is_external and not _is_symlink_traversal(workspace_root, path):
        raise HTTPException(status_code=400, detail=f"Path outside workspace: {path}")

    return target, is_external


@functools.lru_cache(maxsize=64)
def _find_git_root_cached(parent_dir: str) -> Optional[str]:
    """Cached git root lookup by parent directory string.

    Caching by *str* (not Path) so the LRU key is hashable.
    Returns the git root as a string, or None.
    """
    try:
        result = subprocess.run(  # lifetime: a short local git command; starts no long-lived children
            ["git", "rev-parse", "--show-toplevel"],
            cwd=parent_dir,
            capture_output=True,
            text=True,
            timeout=5,
            env=_GIT_READ_ENV(),
        )
        if result.returncode == 0:
            return result.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def _find_git_root(file_path: Path) -> Optional[Path]:
    """Find the git repository root containing the given file.

    Uses an LRU cache keyed on parent directory to avoid repeated
    ``git rev-parse`` subprocess calls for files in the same repo.
    """
    parent = file_path.parent if file_path.is_file() else file_path
    if not parent.is_dir():
        return None
    root_str = _find_git_root_cached(str(parent))
    return Path(root_str) if root_str else None


def _is_symlink_traversal(workspace_root: Path, relative_path: str) -> bool:
    """Return True if *relative_path* reaches outside the workspace through a
    symlink that itself lives inside the workspace (e.g., Projects/SwarmAI/...).

    **Security model — write-through-symlinks:**
    This function intentionally allows reads/writes to files outside the
    workspace IF reached through a trusted symlink (e.g.,
    ``Projects/SwarmAI → ~/Desktop/SwarmAI-Workspace/swarmai``).  This is a
    deliberate security surface expansion required for the project-linking
    feature (``s_project-manager``).  The trust boundary is:

    1. The symlink itself must live inside the workspace (not injected from outside).
    2. The final resolved target must be a descendant of the symlink's resolved
       target — i.e., you can't use the symlink to escape *above* the linked
       directory via ``..`` segments that survive after resolution.
    3. Only the first symlink hop is trusted; nested symlinks inside the target
       are not given additional escape privileges.
    """
    parts = Path(relative_path).parts
    ws_resolved = workspace_root.resolve()
    for i in range(1, len(parts)):
        ancestor = workspace_root / Path(*parts[:i])
        if ancestor.is_symlink():
            # The symlink itself must be inside the workspace
            symlink_parent = ancestor.parent.resolve()
            if not _is_path_under(symlink_parent, ws_resolved):
                return False
            # The final target must be under the symlink's resolved root
            symlink_target = ancestor.resolve()
            full_target = (workspace_root / relative_path).resolve()
            if not _is_path_under(full_target, symlink_target):
                return False
            return True
    return False


async def _landed_session_path(path: str, session_id: "str | None") -> str:
    """READ routes only: *path* inside a REMOVED session worktree -> the same file in
    the main checkout it was landed into (session_landings.landed_path, design
    2026-10-25-landings-consumers.md D1); else *path* unchanged. The result goes
    through ``_resolve_file_path`` like any path, so its guard (home, the session's
    allowlist) is checked on the mapped file: the mapping grants no access. The git
    read runs off the event loop; a path not under the session-worktree root costs a
    realpath only."""
    p = os.path.expanduser(os.path.normpath(path))
    if not os.path.isabs(p) or await asyncio.to_thread(os.path.lexists, p):
        return path
    try:
        from scripts.session_worktree import root as _sw_root
        if not os.path.realpath(p).startswith(os.path.realpath(str(_sw_root())) + os.sep):
            return path
        from core import session_landings
        moved = await asyncio.to_thread(session_landings.landed_path, p, session_id)
    except Exception as exc:  # noqa: BLE001 — a failed lookup is a plain 404
        logger.debug("session landed_path lookup failed for %s: %s", path, exc)
        return path
    return moved or path


async def _allowed_external_for(session_id: str | None) -> "set[str] | None":
    """The external absolute paths a session surfaced to its Canvas rail (read-only
    render gate). For ``_read_target`` only."""
    # Canvas render-gate consistency (run_c014a4f3): if this GET carries an owning
    # session_id, allow rendering the external absolute paths THAT session surfaced
    # to the rail (read-only). PUT/write keep the home-only guard.
    _allowed_external: "set[str] | None" = None
    if session_id:
        try:
            from core import session_registry as _sr
            _live = _sr.surfaced_paths.get(session_id)
            # Hand the gate a COPY, never the live session set — the gate only reads it,
            # but a defensive copy means no future caller can mutate session state
            # through this reference (frozenset would also work; copy keeps the type).
            _allowed_external = set(_live) if _live else None
        except Exception:  # noqa: BLE001 — fail-safe: no allowlist → home-only guard
            logger.debug("get_workspace_file: suppressed exception on a fail-safe path", exc_info=True)
            _allowed_external = None
        # The same paths survive a restart in the session's Canvas record
        # (core/session_outputs: the external rows that emit gate admitted), so a
        # persisted rail row stays renderable — still only for that session.
        try:
            from core import executors, session_outputs
            _rec = await executors.run_in("canvas_session", session_outputs.external_paths, session_id)
            if _rec:
                _allowed_external = (_allowed_external or set()) | _rec
        except Exception:  # noqa: BLE001 — fail-safe: the live set alone
            logger.debug("get_workspace_file: canvas record unavailable", exc_info=True)
    return _allowed_external


#: Folders whose files are devices, other programs' memory and the kernel's switches
_NOT_FILES = frozenset({"dev", "proc", "sys"})


def _ordinary_place(target: Path) -> bool:
    if target.anchor == "/" and len(target.parts) > 1 and target.parts[1].casefold() in _NOT_FILES:
        raise HTTPException(status_code=400, detail="This belongs to the system and is no file to show")
    return True


def _elsewhere(http: "Request | None", ticket: "str | None" = None) -> "Callable[[Path], bool] | None":
    """What lets a READ route open a file in neither the workspace nor the home folder: the
    person's own key on their own computer opens any ordinary file (the home folder was never
    a wall around secrets: ``~/.ssh`` is in it), and a ticket opens the one file it was given
    for (core/file_ticket). None for an agent, a job, no key, and everybody on a Hive: the home
    rule. No write route asks this."""
    if caller_identity.is_person_here(caller_identity.of_request(http)):
        return _ordinary_place
    if isinstance(ticket, str) and ticket:       # called as a function, it is the Query itself
        return lambda target: file_ticket.opens(ticket, target)
    return None


async def _read_target(http: "Request | None", path: str, root: Path, session_id: "str | None" = None,
                       ticket: "str | None" = None) -> tuple[Path, bool]:
    """``(file, is_external)`` for a READ route: *path* under the workspace or the home folder,
    surfaced by *session_id*, or opened by ``_elsewhere``; it may not exist. 400 otherwise, and
    403 where this computer does not let the backend read it. The file is first looked for off
    the event loop (so is ``_landed_session_path``'s look): one on a volume that does not
    answer then holds up this request, not every chat."""
    allowed = await _allowed_external_for(session_id)
    elsewhere = _elsewhere(http, ticket)

    def resolve() -> tuple[Path, bool]:
        found = _resolve_file_path(path, root, allowed_external=allowed, map_landed=True, elsewhere=elsewhere)
        if elsewhere is not None and found[1] and found[0].is_file():
            open(found[0], "rb").close()
        return found

    try:
        return await asyncio.to_thread(resolve)
    except PermissionError:
        if elsewhere is None:
            raise
        raise HTTPException(status_code=403, detail="This computer does not let SwarmAI read this file")


def _persons_only(http: "Request | None", target: Path, root: Path) -> bool:
    """The person asks for *target*, and nobody but the person may: it is in neither the
    workspace nor the home folder."""
    return (caller_identity.is_person_here(caller_identity.of_request(http))
            and not _is_path_under(target, root) and not _is_path_under(target, Path.home()))


_TICKET = Query(None, max_length=128, description="The ticket GET /workspace/file/meta gave for this one "
                                                  "file outside the home folder (core/file_ticket)")


async def readable_path(path: str, session_id: str | None, http: "Request | None" = None,
                        ticket: "str | None" = None) -> Path:
    """The file GET /workspace/file would read for *path* (it may not exist): see
    ``_read_target``. Without *http* nobody is asking: the home rule."""
    root = Path(await _get_workspace_path())
    path = await _landed_session_path(path, session_id)
    return (await _read_target(http, path, root, session_id, ticket))[0]


def _rel_on_disk(target: Path, root: Path) -> str:
    """*target* below the workspace as the disk spells it, for the rules that read a path as
    text: macOS and Windows open ``.Claude/skills`` for ``.claude/skills``. Blocking."""
    return on_disk(target).relative_to(on_disk(root)).as_posix()


async def restorable_path(http: Request, path: str) -> tuple[Path, str]:
    """``(file, journal actor)`` for a route that writes back *path*, an absolute path of its
    own store: what PUT /workspace/file refuses is refused here (403), and so is a file
    outside the workspace, which the Canvas shows read-only."""
    from jobs.paths import is_protected_job_file
    root = Path(await _get_workspace_path()).resolve()
    target, is_external = _resolve_file_path(path, root)
    actor = await asyncio.to_thread(write_actor, http, target)
    if is_external:
        raise HTTPException(status_code=403, detail="Files outside the workspace are read-only")
    rel = await asyncio.to_thread(_rel_on_disk, target, root)
    if is_protected_job_file(target) or rel.startswith(".claude/skills/") or _is_readonly_context_file(rel):
        raise HTTPException(status_code=403, detail="This file is read-only")
    return target, actor


@router.get("/workspace/file")
async def get_workspace_file(
    path: str = Query(..., description="Absolute or workspace-relative file path"),
    session_id: str | None = Query(
        None,
        description="Owning session id of a Canvas rail row (run_c014a4f3). When the "
        "path is an external absolute path surfaced by THIS session, it is rendered "
        "read-only. Absent → the home rule, and any file for the person at this computer.",
    ),
    text_only: bool = Query(
        False,
        description="The caller can only show text (the viewer's editor route). A file "
        "that is not text then returns 415 after an 8 KB sniff instead of its whole "
        "body as base64 (docs/design/canvas-file-types.md P0).",
    ),
    location: Optional[str] = Query(
        None,
        description="A Workspace repo location key: ``path`` is then relative to that "
        "repo and the file is read-only. Default SwarmWS.",
    ),
    exact: bool = Query(
        False,
        description="Text with the file's own line ends, for a caller that puts it back with "
        "``exact`` too (words changed in a page). Default: every line end as a newline.",
    ),
    http: Request = None,
):
    """Read a file's content by path.

    Accepts both absolute paths (``/Users/.../foo.py``) and workspace-relative
    paths (``Knowledge/Notes/foo.md``).  An absolute path opens a file under the home
    folder for every caller, and anywhere on this computer for the person's own key
    (``_elsewhere``). A file outside the workspace comes ``readonly`` and ``outside``.

    Returns ``{ "content": "...", "encoding": "utf-8" }`` for text files.
    Returns ``{ "content": "<base64>", "encoding": "base64", ... }`` for binary files.
    Returns 404 if the file does not exist.
    Returns 400 if a relative path attempts directory traversal, or an absolute one may not
    be read; 403 if this computer does not let the backend read it.
    Returns 413 if the file exceeds 50 MB.
    Returns 415 ``{detail: "binary"}`` when ``text_only`` and the file is not text.
    """
    loc_root, loc_kind = await _location_root(location)
    if loc_kind == "repo":
        if os.path.isabs(path) or ".." in Path(path).parts:
            raise HTTPException(status_code=400, detail="Path must be relative to the location")
        target = (loc_root / path).resolve()
        if not _is_path_under(target, loc_root):
            raise HTTPException(status_code=400, detail="Path outside the location")
        is_external = True                # rendered read-only
    else:
        workspace_root = loc_root
        path = await _landed_session_path(path, session_id)
        target, is_external = await _read_target(http, path, workspace_root, session_id)

    if not target.is_file():
        raise HTTPException(status_code=404, detail=f"File not found: {path}")

    # Check file size BEFORE reading (prevents loading huge files into memory)
    file_size = target.stat().st_size
    if file_size > MAX_PREVIEW_SIZE:
        raise HTTPException(
            status_code=413,
            detail=f"File too large to preview ({file_size // (1024 * 1024)} MB). Maximum is 50 MB.",
        )

    if text_only and not await asyncio.to_thread(is_text_on_disk, target):
        raise HTTPException(status_code=415, detail="binary")

    try:
        # Offload the blocking read off the event loop (a large file blocks all
        # concurrent HTTP otherwise — the file's established pattern, cf :632/:682).
        # The bytes are read once: the revision must be of the text that was served, or a
        # write landing between two reads would let the next save overwrite it unseen.
        body = await asyncio.to_thread(target.read_bytes)
        content = body.decode("utf-8")
        if exact is not True:                 # called as a function, it is the Query itself
            content = to_lf(content)
    except UnicodeDecodeError:
        # Binary fallback: base64 encode
        logger.info("Binary file fallback for %s (size=%d, not valid UTF-8)", path, file_size)
        raw = await asyncio.to_thread(target.read_bytes)
        mime_type, _ = mimetypes.guess_type(target.name)
        if mime_type is None:
            mime_type = "application/octet-stream"
        return {
            "content": base64.b64encode(raw).decode("ascii"),
            "path": path,
            "name": target.name,
            "encoding": "base64",
            "mime_type": mime_type,
            "size": file_size,
            # Never editable as text: saving it back through PUT would overwrite the
            # binary (PUT refuses that too — P0 B1).
            "readonly": True,
            "outside": is_external,
            "revision": _cdf_revision(target),
        }
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Failed to read file: {exc}")

    # Projected skill files and context files are always readonly (workspace-internal only)
    is_readonly = False
    if not is_external:
        path_parts = Path(path).parts
        is_skill_file = len(path_parts) >= 2 and path_parts[0] == ".claude" and path_parts[1] == "skills"
        is_readonly = _is_readonly_context_file(path) or is_skill_file
    else:
        # Files outside the workspace render READ-ONLY (run_c014a4f3): the rail is
        # provenance, not an edit surface. PUT has its own guard, which no file outside
        # the home folder passes.
        is_readonly = True

    return {
        "content": content,
        "path": path,
        "name": target.name,
        "readonly": is_readonly,
        "outside": is_external,
        "encoding": "utf-8",
        "revision": hashlib.sha256(body).hexdigest(),
    }


def resolve_path_to_physical(path: str, workspace_root: Path) -> dict | None:
    """Resolve a partial/relative/absolute path to BOTH a workspace-relative
    display path and its PHYSICAL absolute path.

    Extracted (Extract≠Extend, run_e626e121) from ``resolve_workspace_file`` so
    non-HTTP callers (the streaming orchestrator, resolving a written file's real
    absolute path for the unified Canvas file-change event + copy-path) reuse the
    exact same cascade without an HTTP round-trip. The HTTP endpoint delegates here.

    Cascade: absolute → direct → project-symlink (Projects/*/{path}) → bare-name
    recursive walk (depth-8, prunes node_modules/.git/etc) → bound-worktree (Stage 5).
    Stage 5 (run_1e791215) resolves a MULTI-SEGMENT relative path under the code-repo
    worktrees a DDD GOVERNs but does NOT contain (declared in Projects/*/bindings.yaml,
    allowlist-scoped via needs_human_review._worktree_roots) — e.g. a link to SwarmAI's own
    source that lives outside the workspace and is not symlinked in. Stages 0-4 are
    behavior-preserving; Stage 5 is additive + last (only reached when 0-4 miss).

    Returns ``{"relative": <ws-relative-or-absolute-str>, "absolute": <physical abs>}``
    on success, or ``None`` if not found / invalid. **Fails SAFE to None** — unlike
    the endpoint it NEVER raises (it runs on the streaming hot path; a null byte /
    traversal / miss must not crash the turn, just skip the surface).
    """
    if "\x00" in path:
        return None

    # --- Stage 0: Absolute path handling ---
    # Expand a leading ``~`` → ``$HOME`` first (P8 all-doors: same blind spot as
    # ``_resolve_file_path``). Without this, a ``~/...`` path is not absolute, falls
    # through Stages 1-4, is never found, and silently returns None on the streaming
    # hot path. ``expanduser`` only expands a LEADING ~ (embedded ~ left intact).
    normalized = os.path.expanduser(os.path.normpath(path))
    if os.path.isabs(normalized):
        abs_path = Path(normalized).resolve()
        projects_dir = workspace_root / "Projects"
        if projects_dir.is_dir():
            for project in sorted(projects_dir.iterdir()):
                if not project.is_dir():
                    continue
                try:
                    symlink_target = project.resolve()
                    rel = abs_path.relative_to(symlink_target)
                    return {
                        "relative": f"Projects/{project.name}/{rel}",
                        "absolute": str(abs_path),
                    }
                except ValueError:
                    continue
        # No project match — accept the absolute path as-is if the file exists.
        if abs_path.is_file():
            return {"relative": str(abs_path), "absolute": str(abs_path)}
        return None

    # Reject ".." traversal after normalization (relative paths only)
    if normalized.startswith(".."):
        return None

    # --- Stage 1: Direct lookup (already workspace-relative) ---
    direct = (workspace_root / path).resolve()
    if direct.is_file() and (
        _is_path_under(direct, workspace_root) or _is_symlink_traversal(workspace_root, path)
    ):
        return {"relative": path, "absolute": str(direct)}

    # --- Stage 2: Try under each project in Projects/{name}/{path} ---
    projects_dir = workspace_root / "Projects"
    if projects_dir.is_dir():
        for project in sorted(projects_dir.iterdir()):
            if not project.is_dir():
                continue
            candidate_rel = f"Projects/{project.name}/{path}"
            candidate = (workspace_root / candidate_rel).resolve()
            if candidate.is_file() and (
                _is_path_under(candidate, workspace_root)
                or _is_symlink_traversal(workspace_root, candidate_rel)
            ):
                return {"relative": candidate_rel, "absolute": str(candidate)}

    # --- Stage 3 & 4: Bare filename → recursive search (depth-capped, pruned) ---
    _MAX_DEPTH = 8
    _EXCLUDED_DIRS = {'.git', 'node_modules', '__pycache__', '.pytest_cache', '.venv', '.mypy_cache'}
    # G4 (run_5a7be540): a wall-time budget on the bare-name walk. Depth-8 + dir
    # pruning already bound the DEPTH, but a very WIDE tree (many dirs, 100K files
    # spread across them) could still take seconds — and this runs on the streaming
    # file-change hot path (per emitted deliverable). The check fires BETWEEN os.walk
    # yields (per-directory), so it bounds the common wide-tree-of-directories case.
    # KNOWN RESIDUAL (Gate-2): a single PATHOLOGICAL directory with ~1M entries in ONE
    # dir can still block inside a single listdir() past the budget before the next
    # check — os.walk gives no mid-listdir hook, so bounding that would mean replacing
    # os.walk (ceremony for an exotic case). Accepted: the common case is bounded; the
    # exotic single-mega-dir case degrades to the pre-G4 behavior, never worse. On
    # budget-exceed we bail to None = "not found" (safe: caller drops an unresolvable
    # write). Never raises. monotonic() so a wall-clock change can't skew it.
    _WALK_BUDGET_S = 2.0
    _walk_deadline = time.monotonic() + _WALK_BUDGET_S
    if "/" not in path and "\\" not in path:
        # Stage 3: inside Projects/ (symlinked repos)
        if projects_dir.is_dir():
            for project in sorted(projects_dir.iterdir()):
                if not project.is_dir():
                    continue
                project_resolved = project.resolve()
                for root, dirs, files in os.walk(project_resolved):
                    if time.monotonic() > _walk_deadline:
                        return None  # G4: walk budget exceeded → treat as not-found
                    dirs[:] = sorted(d for d in dirs if d not in _EXCLUDED_DIRS)
                    try:
                        rel_root = Path(root).relative_to(project_resolved)
                    except ValueError:
                        continue
                    if len(rel_root.parts) >= _MAX_DEPTH:
                        dirs.clear()
                        continue
                    if path in files:
                        return {
                            "relative": f"Projects/{project.name}/{rel_root / path}",
                            "absolute": str(Path(root) / path),
                        }
        # Stage 4: workspace root (Knowledge/, .context/, Services/, …), excl Projects/
        _STAGE4_EXCLUDE = _EXCLUDED_DIRS | {'Projects'}
        for root, dirs, files in os.walk(workspace_root):
            if time.monotonic() > _walk_deadline:
                return None  # G4: walk budget exceeded → treat as not-found
            dirs[:] = sorted(d for d in dirs if d not in _STAGE4_EXCLUDE)
            try:
                rel_root = Path(root).relative_to(workspace_root)
            except ValueError:
                continue
            if len(rel_root.parts) >= _MAX_DEPTH:
                dirs.clear()
                continue
            if path in files:
                return {"relative": str(rel_root / path), "absolute": str(Path(root) / path)}

    # --- Stage 5: governed-but-not-CONTAINED repo (bindings.yaml worktree) ---
    # A DDD may GOVERN a code-repo whose source lives OUTSIDE the workspace and is
    # NOT symlinked into Projects/<X>/ (the "GOVERNs, never CONTAINS" paradigm). Try
    # a MULTI-SEGMENT relative path under each declared bound-worktree root. Null-byte
    # + ".." were already rejected above; absolute paths were handled by Stage 0 — so
    # `path` here is a safe relative path. Direct {worktree}/{path} join is O(1) (no
    # walk on the hot path); bare names are left to Stages 3/4 (already tried above).
    #
    # Worktree roots are read from the SINGLE-SOURCE bindings cache in
    # needs_human_review._worktree_roots (already lru-cached AND invalidated on
    # bind/unbind via clear_worktree_cache() in ddd_bindings.bind_repo:319) —
    # NOT a second private cache here (that would silt a stale allowlist that
    # never sees a new binding until daemon restart; C042/R25 — reuse, don't
    # duplicate). Roots are pre-resolved + longest-first sorted (nested worktree
    # wins). We still re-`.resolve()` the candidate so an in-worktree symlink
    # pointing outside is caught by the _is_path_under containment check.
    if "/" in path or "\\" in path:
        from core.needs_human_review import _worktree_roots

        for wt_abs, _repo in _worktree_roots(str(workspace_root)):
            root = Path(wt_abs)
            candidate = (root / path).resolve()
            # Containment: the resolved file must stay UNDER the declared worktree
            # (a symlink inside the worktree pointing outside is rejected here).
            if candidate.is_file() and _is_path_under(candidate, root):
                # Outside the workspace → return the absolute path as display too
                # (mirrors Stage 0 line ~970; the content-fetch endpoint accepts an
                # absolute path under $HOME).
                return {"relative": str(candidate), "absolute": str(candidate)}

    return None


def _session_product_matches(session_id: str, ref: str) -> list[str]:
    """The absolute paths of *session_id*'s live products (core/session_outputs, the
    Canvas rail's record) that *ref* names: an absolute *ref* equal to a product, or a
    relative *ref* whose whole segments end a product's path. Deleted rows and files no
    longer on disk are skipped. Blocking (runs on the canvas_session pool)."""
    from core import session_outputs
    try:
        rows = session_outputs.read(session_id)["rows"]
    except Exception:  # noqa: BLE001 — no record: no product match, the cascade decides
        logger.debug("resolve: session products unavailable", exc_info=True)
        return []
    norm = os.path.normpath(os.path.expanduser(ref))
    if norm in (".", ""):
        return []
    out: list[str] = []
    for row in rows:
        ap = row.get("absolutePath")
        if row.get("deleted") or not isinstance(ap, str) or not os.path.isabs(ap):
            continue
        real = os.path.realpath(ap)
        hit = (real == os.path.realpath(norm)) if os.path.isabs(norm) else (
            ap == norm or ap.endswith(os.sep + norm) or real.endswith(os.sep + norm))
        if hit and os.path.isfile(real) and real not in out:
            out.append(real)
    return out


@router.get("/workspace/file/resolve")
async def resolve_workspace_file(
    path: str = Query(..., description="Partial or relative file path to resolve", max_length=1024),
    session_id: str | None = Query(None, description="The session whose own products are matched first", max_length=128),
):
    """Resolve a partial file path to a workspace-relative path.

    Used by clickable file links in chat messages. The agent often outputs
    paths relative to the source codebase (e.g., ``backend/routers/foo.py``)
    rather than the workspace root. This endpoint searches:

    1. Direct: ``{wsRoot}/{path}`` (already workspace-relative)
    2. Under each project symlink: ``Projects/*/{path}``

    Returns ``{ "resolved_path": "Projects/SwarmAI/backend/routers/foo.py" }``
    on success, or 404 if not found anywhere.
    """
    expanded_path = await _get_workspace_path()
    workspace_root = Path(expanded_path)

    # Reject null bytes early — they crash Path.resolve() and are a classic
    # injection vector. The HTTP contract distinguishes 400 (bad input) from 404
    # (not found); the shared helper collapses both to None (it runs on the hot
    # path and must never raise), so we re-assert the 400 cases here before
    # delegating the cascade.
    if "\x00" in path:
        raise HTTPException(status_code=400, detail="Invalid path: contains null byte")
    normalized = os.path.normpath(path)
    if not os.path.isabs(normalized) and normalized.startswith(".."):
        raise HTTPException(status_code=400, detail=f"Path traversal not allowed: {path}")

    # The session's own products first (design 2026-10-26-session-products.md §3.4):
    # a file the session wrote is what its answer names, wherever it lives (a
    # Desktop report, a session worktree). Several matches are not guessed between.
    if session_id:
        matches = await executors.run_in("canvas_session", _session_product_matches, session_id, path)
        if len(matches) > 1:
            raise HTTPException(status_code=409, detail={"message": "Several files this session wrote match",
                                                         "candidates": matches})
        if matches:
            # The same display form the cascade gives that file: workspace-relative
            # inside SwarmWS, Projects/<name>/... through a project link, else absolute.
            real_ws = os.path.realpath(workspace_root)
            if matches[0].startswith(real_ws + os.sep):
                return {"resolved_path": os.path.relpath(matches[0], real_ws), "session_product": True}
            hit = await asyncio.to_thread(resolve_path_to_physical, matches[0], workspace_root)
            if hit is not None:
                return {"resolved_path": hit["relative"], "session_product": True}

    # The bare-name branch walks the tree — keep it off the event loop.
    resolved = await asyncio.to_thread(resolve_path_to_physical, path, workspace_root)
    if resolved is not None:
        # Endpoint contract is unchanged: it returns the workspace-relative
        # display path under "resolved_path" (the helper additionally exposes the
        # physical absolute path for non-HTTP callers).
        return {"resolved_path": resolved["relative"]}

    raise HTTPException(status_code=404, detail=f"Could not resolve file: {path}")


OFFICE_PREVIEW_TIMEOUT_S = 10


@router.get("/workspace/file/preview")
async def get_workspace_file_preview(
    path: str = Query(..., description="Absolute or workspace-relative file path"),
    format: str = Query("json", pattern="^(json|html)$", description="json (sheets / slides / kind) or html (a docx as a document)"),
    session_id: str | None = Query(None, description="Owning session id of a Canvas rail row (same render gate as GET /workspace/file)"),
    ticket: Optional[str] = _TICKET,
    http: Request = None,
):
    """Read-only preview of an Office file (docs/design/canvas-file-types.md P1).

    - xlsx / xlsm → ``{kind: "sheets", sheets: [{name, rows, totalRows, totalCols, truncated}]}``
    - pptx → ``{kind: "slides", slides: [{index, title, body, tables, notes, images}]}``
    - docx → ``{kind: "html"}``; ``format=html`` serves the document as ``text/html``
      for a script-less sandboxed iframe (mammoth output is not sanitized).

    The file is untrusted: 50 MB cap, zip-bomb guard, 10 s conversion cap, generic
    errors (415 not previewable, 422 cannot read, 504 too slow). On 504 the worker
    thread finishes in the background (a thread cannot be killed); the request
    returns at once.
    """
    from core import office_preview as op

    expanded_path = await _get_workspace_path()
    path = await _landed_session_path(path, session_id)
    target, _ = await _read_target(http, path, Path(expanded_path), session_id, ticket)
    if not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    if op.preview_kind(target.name) is None:
        raise HTTPException(status_code=415, detail="No preview for this file type")
    if target.stat().st_size > MAX_PREVIEW_SIZE:
        raise HTTPException(status_code=413, detail="File too large to preview. Maximum is 50 MB.")

    def _convert():
        result = op.build_preview(target)
        if format == "html":
            if result["kind"] != "html":
                raise op.OfficePreviewError("no document view for this file type")
            return op.preview_docx_html(target)  # build_preview ran the zip guard
        return result

    try:
        out = await asyncio.wait_for(asyncio.to_thread(_convert), timeout=OFFICE_PREVIEW_TIMEOUT_S)
    except asyncio.TimeoutError:
        raise HTTPException(status_code=504, detail="Preview took too long")
    except op.OfficePreviewError as exc:
        logger.info("office preview refused for %s: %s", target, exc)
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception:  # noqa: BLE001 — never leak parser internals to the client
        logger.warning("office preview failed for %s", target, exc_info=True)
        raise HTTPException(status_code=422, detail="Could not read this file")
    if format == "html":
        # The document is shown in a sandbox WITHOUT scripts; CSP repeats that.
        return Response(content=out, media_type="text/html; charset=utf-8",
                        headers={"Content-Security-Policy": "default-src 'none'; img-src data:; style-src 'unsafe-inline'",
                                 "X-Content-Type-Options": "nosniff"})
    return out


@router.get("/workspace/file/meta")
async def get_workspace_file_meta(
    path: str = Query(..., description="Absolute or workspace-relative file path"),
    http: Request = None,
):
    """Return lightweight file metadata (size, mime type, absolute path) without
    reading content.

    Used by the FileViewer's UnsupportedRenderer (PPTX/DOCX/XLSX/…) to show file
    size + type and to power the OS-level actions (Open in Default App / Reveal in
    Finder / Copy Path) — those need the PHYSICAL absolute path, which a
    workspace-relative path can't provide. Content is never read here (the point is
    to avoid fetching a potentially large binary just to show a metadata card).

    ``outside``: the file is not in the workspace, so the viewer says it is read-only. For
    one that only the person's key opens there is a ``ticket``: what the viewer shows by
    address (GET /workspace/file/raw, the document of /file/preview) takes it instead of
    the key.
    """
    expanded_path = await _get_workspace_path()
    workspace_root = Path(expanded_path)
    path = await _landed_session_path(path, None)
    target, is_external = await _read_target(http, path, workspace_root)

    if not target.is_file():
        raise HTTPException(status_code=404, detail=f"File not found: {path}")

    try:
        stat = target.stat()
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Cannot stat file: {exc}")

    mime_type, _ = mimetypes.guess_type(target.name)
    if mime_type is None:
        mime_type = "application/octet-stream"

    return {
        "name": target.name,
        "path": path,
        "size": stat.st_size,
        "mime_type": mime_type,
        # PHYSICAL absolute path (run_405d221c). `target` is the resolved on-disk
        # Path; the FileViewer's UnsupportedRenderer needs it for Open-in-System-App
        # / Reveal-in-Finder / Copy-Path — a workspace-relative path is meaningless
        # to the OS opener. Additive: existing fields unchanged.
        "absolute_path": str(target),
        "outside": is_external,
        **({"ticket": file_ticket.issue(target)} if _persons_only(http, target, workspace_root) else {}),
    }


@router.get("/workspace/file/raw")
async def get_workspace_file_raw(
    path: str = Query(..., description="Absolute or workspace-relative file path"),
    session_id: Optional[str] = Query(None, description="The session that surfaced a file outside home"),
    download: bool = Query(False, description="As a file to save, of any size, not a page to show"),
    canvas: Optional[str] = Query(None, max_length=64, description="The Canvas preview's number for this "
                                                                   "load: an HTML page comes with its scripts"),
    ticket: Optional[str] = _TICKET,
    http: Request = None,
):
    """Serve a file as raw binary with proper Content-Type.

    Used by the markdown preview to render local images directly via
    ``<img src="http://localhost:{port}/api/workspace/file/raw?path=...">``, and by the
    Canvas to save a copy of the shown file. Accepts both absolute and workspace-relative
    paths, and with *session_id* or the person's key exactly the files GET /workspace/file
    reads for it. An address has no key: with *ticket* it opens that one file.

    ``canvas`` (only the app's own preview sends it) adds one script before an HTML page's own
    and one after its bytes (core/canvas_page); its value is read by them, never by this route.
    Without it, and for every other type, the bytes are the file's.
    """
    target = await readable_path(path, session_id, http, ticket)

    if not target.is_file():
        raise HTTPException(status_code=404, detail=f"File not found: {path}")
    plain = raw_response(target, target.name, download=download)
    if canvas is None or download or plain.media_type != "text/html":
        return plain
    from core.canvas_page import in_parts, with_script
    # what raw_response sends, minus what describes the file's own bytes; never cached: the
    # same address shows the next version after a rewrite; and the address, which holds the
    # number the app knows the page by, is told to no page it leads to
    headers = {k: v for k, v in plain.headers.items()
               if k in ("content-security-policy", "x-content-type-options")}
    page = with_script(await asyncio.to_thread(target.read_bytes))
    return StreamingResponse(in_parts(page), media_type="text/html",
                             headers={**headers, "Content-Length": str(len(page)),
                                      "Cache-Control": "no-store", "Referrer-Policy": "strict-origin"})


def raw_response(target: Path, name: str, *, download: bool = False) -> FileResponse:
    """The bytes of *target* as the file *name*: its type, and the headers every raw route
    sends (this one, and a version's in routers/canvas_review). *download*: sent as an
    attachment, which no browser runs as a page, so the size cap below does not apply."""
    mime_type, _ = mimetypes.guess_type(name)
    mime_type = mime_type or "application/octet-stream"
    # FileResponse streams the file in chunks and answers Range requests, so no size
    # is ever read into memory here. The 50 MB cap stays for the types a browser runs
    # as a page; a type it only shows (image, audio, video, PDF) has none, or a long
    # film or a large PDF cannot open in the viewer at all.
    file_size = target.stat().st_size
    if file_size > MAX_PREVIEW_SIZE and not download and not _inert(mime_type):
        raise HTTPException(status_code=413, detail="File too large")
    # A file opened from here as a page (the browser, a frame without its own sandbox)
    # never gets this origin: it is an opaque origin and cannot call the API with the
    # App's header (ops-registry design §5.5). Every type gets the sandbox except the
    # ones a browser only shows (a sandboxed top-level PDF does not open); the Canvas
    # iframe has the same sandbox already, and an <img>/<video> ignores the header.
    headers = {"X-Content-Type-Options": "nosniff"}
    # a picture is written again under the same address (the Canvas, a preview that shows it)
    if mime_type.startswith("image/"):
        headers["Cache-Control"] = "no-cache"
    if not _inert(mime_type):
        headers["Content-Security-Policy"] = _SANDBOX_CSP
    return FileResponse(target, media_type=mime_type, headers=headers, filename=name if download else None)


_SANDBOX_CSP = "sandbox allow-scripts allow-popups"


def _inert(mime_type: str) -> bool:
    """A type a browser shows and never runs: PDF, and image / audio / video except the
    XML-based ones (SVG runs scripts)."""
    if mime_type == "application/pdf":
        return True
    major = mime_type.split("/", 1)[0]
    return major in ("image", "audio", "video") and not mime_type.endswith("+xml")


@router.get("/workspace/content-url")
async def get_workspace_content_url(
    path: str = Query(..., description="Absolute or workspace-relative file path"),
    http: Request = None,
):
    """The URL the file viewer opens in the system browser: the read-only content
    origin (``core.content_origin``), which serves the file and its directory and no
    API. ``{"url": null}`` when that origin is not running (dev, Hive) or the file's
    directory is too wide to open (the workspace root, a folder directly in the home
    folder): the viewer keeps the raw URL, which carries the sandbox CSP above. So it is for
    a file only the person's key opens, with its ``ticket`` for that URL: this origin
    serves the file's whole folder to the page, which would be all of ``/tmp``."""
    from core import content_origin
    expanded_path = await _get_workspace_path()
    path = await _landed_session_path(path, None)
    target, _is_ext = await _read_target(http, path, Path(expanded_path))
    if not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    if _persons_only(http, target, Path(expanded_path)):
        return {"url": None, "ticket": file_ticket.issue(target)}
    return {"url": content_origin.url_for(target, refuse=(Path(expanded_path),))}


# A safe git ref for the diff baseline (run_030dc98e): an abbreviated-or-full sha,
# optionally suffixed with ONE `^` (the parent — this-run's pre-change baseline). This
# is deliberately NARROW: it rejects a leading `-` (so a crafted ref can NEVER be
# parsed by git as an OPTION like `--upload-pack=`, verified: `git show -x:p` errors),
# rejects `:`/spaces/path-traversal, and permits only hex + one trailing `^`. Anything
# else → treated as absent (fall back to HEAD), never passed to git.
_SAFE_GIT_REF = re.compile(r"^[0-9a-fA-F]{7,40}\^?$")


@router.get("/workspace/file/committed")
async def get_workspace_file_committed(
    path: str = Query(..., description="Absolute or workspace-relative file path"),
    ref: str | None = Query(
        None,
        description="Optional git ref to diff AGAINST (e.g. '<sha>^' for a run's "
        "pre-change baseline). Strict-allowlisted (hex sha + optional '^'); an "
        "unsafe/absent ref falls back to HEAD. Default HEAD (back-compat).",
    ),
    http: Request = None,
):
    """Return a committed version of a file via ``git show <ref>:<path>`` (``ref``
    defaults to HEAD).

    Finds the containing git repo automatically — works for both workspace
    files and external source files.

    ``ref`` (run_030dc98e): when a Canvas OUTPUTS row carries a ``baseRef`` (a
    source-final row's ``<sha>^``), it is passed here so the diff baseline is the
    state BEFORE this run's change — otherwise a just-committed file diffs
    HEAD-vs-working-tree (identical) and shows an empty diff. An unsafe or missing
    ref falls back to HEAD (the historical behavior).

    Returns ``{"content": "<committed text>"}`` for tracked text files (the diff
    baseline), and ``{"content": ""}`` (no 400) for every case where a text baseline
    cannot be produced: an untracked file, a binary/non-UTF-8 one, a path the
    resolver's security guard rejects, no containing git repo, a git error/timeout.

    This is a best-effort DIFF BASELINE endpoint, so "no baseline available" is a
    normal answer — NOT an HTTP error the frontend only catches and logs. The
    shared ``_resolve_file_path`` security guard is intentionally NOT weakened
    here: the other read routes and every write still 400 on a rejected path; only this
    derivative baseline endpoint swallows it (verified by
    test_get_workspace_file_still_rejects_outside_home).
    Returns 404 if the file doesn't exist on disk (a genuinely missing path is
    distinct from an un-diffable one — the caller asked for a file that is not
    there, which is a real not-found, not a "no baseline" case).
    """
    expanded_path = await _get_workspace_path()
    workspace_root = Path(expanded_path)
    path = await _landed_session_path(path, None)
    try:
        target, _is_ext = await _read_target(http, path, workspace_root)
    except HTTPException:
        # Path rejected by the shared guard (outside home / traversal). This
        # endpoint has no baseline to offer for such a path — fail open, don't
        # surface a 400 the caller only wants to swallow anyway.
        return {"content": ""}

    if not target.is_file():
        raise HTTPException(status_code=404, detail=f"File not found: {path}")

    # Find the git repo containing this file
    git_root = await asyncio.to_thread(_find_git_root, target)
    if git_root is None:
        return {"content": ""}  # no repo

    # Compute path relative to the git root
    try:
        git_relative = str(target.resolve().relative_to(git_root))
    except ValueError:
        return {"content": ""}  # can't relativize

    # Resolve the baseline ref: a strict-allowlisted caller ref, else HEAD. An unsafe
    # ref is silently downgraded to HEAD (not a 400 — this is a best-effort baseline
    # endpoint; a bad ref just yields the historical HEAD baseline, never a git error).
    safe_ref = ref if (isinstance(ref, str) and _SAFE_GIT_REF.fullmatch(ref)) else "HEAD"
    # An unpacked download is a repository too, and names no program to run: a partial clone
    # would fetch what it misses with its own ssh command. Both settings: an older git knows
    # only the second.
    env = {**_GIT_READ_ENV(), "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""}

    try:
        # Offload the blocking git subprocess off the event loop — a burst of N
        # committed-fetches would otherwise
        # serialize N × ~79ms on the loop, stalling all concurrent HTTP (cf :632/:682).
        # `<rev>:<path>` is a SINGLE gitrevision arg (no `--` separator applies); the
        # regex already bars a dash-leading rev, so it can never be read as an option.
        result = await asyncio.to_thread(
            subprocess.run,  # lifetime: a short local git command; starts no long-lived children
            ["git", "show", f"{safe_ref}:{git_relative}"],
            cwd=str(git_root),
            capture_output=True,
            timeout=10,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {"content": ""}  # git failed

    if result.returncode != 0:
        # git could not show HEAD:<path> → file is untracked / not in HEAD.
        return {"content": ""}

    # Decode manually — a binary/non-UTF-8 file IS in HEAD (tracked) but has no
    # text baseline to diff against, so fail open like the branches above rather
    # than raise a 400 the frontend only catches-and-ignores.
    try:
        content = result.stdout.decode("utf-8")
    except UnicodeDecodeError:
        return {"content": ""}

    return {"content": content}


#: PUT's answer when the file is not the one the edit was made on
CHANGED_ON_DISK = "changed_on_disk"
_SAVE_LOCK = threading.Lock()


class _ChangedOnDisk(Exception):
    pass


def _with_own_newlines(target: Path, content: str, exact: bool = False) -> bytes:
    """*content* (the editor's text, ``\\n`` only) as bytes with the line ends the file
    on disk has; with *exact*, which has its own, as it is. Blocking."""
    if exact:
        return content.encode("utf-8")
    try:
        old = target.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return content.encode("utf-8")
    return keep_newlines(old, content).encode("utf-8")


@router.put("/workspace/file")
async def put_workspace_file(
    http: Request,
    path: str = Query(..., description="Absolute or workspace-relative file path"),
    body: dict = None,
    location: Optional[str] = Query(None, include_in_schema=False),
    session_id: Optional[str] = Query(None, max_length=128, description="The chat session whose "
                                      "Canvas saves: its listed outputs keep versions"),
):
    """Write text content to a file by path.

    Accepts both absolute paths and workspace-relative paths so the file
    editor can save any file the user has open.
    Expects ``{ "content": "<utf-8 text>", "expected_revision": "<sha256>" }``: the
    revision GET returned for the text being edited ("" for a file that did not exist).
    When the file on disk is another one, nothing is written and the answer is 409
    ``changed_on_disk``; a caller that sends no ``expected_revision`` is not checked
    (governed files always are). The file keeps its own line ends; ``"exact": true`` says the
    content has them already (it was read with ``exact``). Returns the new ``revision``.
    """
    if isinstance(location, str):
        raise HTTPException(status_code=422, detail="Workspace repo locations are read-only")
    if body is None or "content" not in body:
        raise HTTPException(status_code=400, detail="Request body must include 'content'")

    expanded_path = await _get_workspace_path()
    workspace_root = Path(expanded_path)
    target, is_external = _resolve_file_path(path, workspace_root)
    actor = await asyncio.to_thread(write_actor, http, target)

    # Security: deny overwriting the
    # job-system control files (RCE chain write link). This endpoint is a SECOND
    # write path alongside workspace.py::write_file — the guard MUST run here too
    # (R27: a contract enforced at one writer but not its sibling is not enforced).
    from jobs.paths import is_protected_job_file
    if is_protected_job_file(target):
        raise HTTPException(
            status_code=403,
            detail="Access denied: job-system control files are not writable via the workspace API",
        )

    # Readonly guards only apply to workspace-internal paths
    if not is_external:
        rel = await asyncio.to_thread(_rel_on_disk, target, workspace_root)
        if rel.startswith(".claude/skills/"):
            raise HTTPException(status_code=403, detail="Skill files are read-only")
        if _is_readonly_context_file(rel):
            raise HTTPException(status_code=403, detail="System-default context files are read-only")

    from core import output_versions
    await output_versions.before_user_save(target, session_id, actor)

    # Governed corpus writes are optimistic and journaled. Non-governed files
    # retain the existing editor behavior.
    from core.ingestion.api import StaleRevision, apply_user_edit
    from core.memory_guard import MemoryGuardError
    expected = body.get("expected_revision")
    exact = body.get("exact") is True
    if _cdf_is_governed(target):
        if not isinstance(expected, str):
            raise HTTPException(
                status_code=409,
                detail="This governed file must be reloaded before saving (expected_revision missing).",
            )
        try:
            new_bytes = await asyncio.to_thread(_with_own_newlines, target, body["content"], exact)
            revision = await asyncio.to_thread(
                apply_user_edit, target, new_bytes,
                expected_revision=expected, actor=actor,
            )
        except StaleRevision:
            raise HTTPException(status_code=409, detail=CHANGED_ON_DISK)
        except MemoryGuardError as exc:
            # the person's own text, with the phrase to reword (never a 500 with no reason)
            raise HTTPException(status_code=422, detail=str(exc))
        await output_versions.after_user_save(target, session_id, actor)
        if not is_external:
            _invalidate_tree_cache()
        return {"success": True, "path": path, "revision": revision}

    # Never overwrite a binary file with text (docs/design/canvas-file-types.md P0
    # B1): the viewer once opened an unlisted binary as its base64 and Save wrote that
    # text over the file. New files and text files write as before.
    if await asyncio.to_thread(lambda: target.is_file() and not is_text_on_disk(target)):
        raise HTTPException(status_code=409, detail="binary file, not overwritten")

    # mkdir + write_text are blocking FS I/O — off the event loop in one worker
    # thread (run_6ea3cb12).
    def _write() -> str:
        # check and write in one step under one lock: two saves cannot both pass the check
        with _SAVE_LOCK:
            if isinstance(expected, str) and _cdf_revision(target) != expected:
                raise _ChangedOnDisk
            data = _with_own_newlines(target, body["content"], exact)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            return hashlib.sha256(data).hexdigest()

    try:
        revision = await asyncio.to_thread(_write)
    except _ChangedOnDisk:
        raise HTTPException(status_code=409, detail=CHANGED_ON_DISK)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Failed to write file: {exc}")
    await output_versions.after_user_save(target, session_id, actor)

    # Only invalidate tree cache for workspace-internal writes
    if not is_external:
        _invalidate_tree_cache()
    return {"success": True, "path": path, "revision": revision}


# ─────────────────────────────────────────────────────────────────────────────
# Project endpoints — REMOVED
# Legacy project CRUD endpoints have been extracted to the dedicated
# ``routers/projects.py`` router (registered separately in main.py).
# ─────────────────────────────────────────────────────────────────────────────


# ─────────────────────────────────────────────────────────────────────────────
# Folder / file operations
# ─────────────────────────────────────────────────────────────────────────────


@router.post("/workspace/file")
async def create_file(request: FolderCreateRequest, http: Request):
    """Create an empty file inside the workspace.

    Creates parent directories as needed.  Returns HTTP 409 if the file
    already exists to prevent accidental overwrites.
    Returns HTTP 403 if the target is inside a system-managed directory.
    """
    expanded_path = await _get_workspace_path()
    target = _validate_relative_path(request.path, expanded_path)
    actor = await asyncio.to_thread(write_actor, http, target)

    # Security: deny CREATING a
    # job-control file too. The exists()→409 below stops overwriting an existing
    # user-jobs.yaml, but on a fresh install (file absent) create would otherwise
    # let a caller plant the initial malicious job definition. Third writer of
    # the same contract — guard here as well (R27).
    from jobs.paths import is_protected_job_file
    if is_protected_job_file(target):
        raise HTTPException(
            status_code=403,
            detail="Access denied: job-system control files are not writable via the workspace API",
        )

    # Note: We intentionally allow file creation inside system-managed folders
    # (Knowledge/, Projects/, etc.).  SYSTEM_MANAGED_FOLDERS protects the
    # folder *structure* from being deleted/renamed, not from having files
    # added to it — that's the whole point of these directories.
    rel_path = await asyncio.to_thread(_rel_on_disk, target, Path(expanded_path))

    if target.exists():
        raise HTTPException(status_code=409, detail="File already exists")

    # Reject creation of system-default context files (readonly, overwritten on startup)
    if _is_readonly_context_file(rel_path):
        raise HTTPException(status_code=403, detail="System-default context files are read-only")

    # Validate depth
    is_valid, error_msg = swarm_workspace_manager.validate_depth(request.path)
    if not is_valid:
        raise HTTPException(status_code=400, detail=error_msg)

    from core.ingestion.api import StaleRevision, apply_user_edit
    if _cdf_is_governed(target):
        # an explorer "new file" expects no file there: revision "" unless one was sent
        expected = request.expected_revision if request.expected_revision is not None else ""
        try:
            revision = await asyncio.to_thread(
                apply_user_edit, target, b"", expected_revision=expected,
                actor=actor,
            )
        except StaleRevision:
            raise HTTPException(status_code=409, detail="The target revision is stale")
        _invalidate_tree_cache()
        return {"path": request.path, "revision": revision}

    # mkdir + touch are blocking FS I/O — off the loop in one worker thread (run_6ea3cb12).
    def _create():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.touch()

    await asyncio.to_thread(_create)

    _invalidate_tree_cache()
    logger.info("Created file: %s", request.path)
    return {"path": request.path}


# what a file name cannot have on every system the workspace may be opened on; a name of one of
# Windows' devices opens the device
_UNFIT_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_DEVICE_NAMES = re.compile(r"(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\.|$)", re.I)


def _upload_name(sent: str) -> str:
    """The name an added file gets: *sent* in one Unicode form (macOS sends decomposed names)
    with what is unfit for a file replaced by ``_``. "" when nothing is left of it, or when it
    would be a hidden file: nobody sees one in the tree, and git and the tools read theirs."""
    name = _UNFIT_CHARS.sub("_", unicodedata.normalize("NFC", sent)).strip().rstrip(". ")
    if not name or name.startswith("."):
        return ""
    return f"_{name}" if _DEVICE_NAMES.match(name) else name


def _names_for(name: str) -> Iterator[str]:
    """*name*, then ``stem-1.ext``, ``stem-2.ext``…: what is already there is never replaced."""
    yield name
    stem, ext = os.path.splitext(name)
    for n in itertools.count(1):
        yield f"{stem}-{n}{ext}"


class _NotText(Exception):
    pass


def _store_upload(folder: Path, name: str, source: BinaryIO, actor: str) -> tuple[Path, bool]:
    """Copy *source* into *folder* under the first free name; blocking. (the file, whether it was
    stored other than it was sent). A governed place (the knowledge documents) takes it as one
    journaled edit, like every write there, which leaves out secrets and invisible characters."""
    from core.ingestion.api import apply_user_edit
    for candidate in _names_for(name):
        target = folder / candidate
        if os.path.lexists(target):
            continue
        if _cdf_is_governed(target):
            data = source.read()
            try:
                data.decode("utf-8")
            except UnicodeDecodeError:
                raise _NotText
            apply_user_edit(target, data, expected_revision="", actor=actor)
            return target, target.read_bytes() != data
        try:
            out = open(target, "xb")
        except FileExistsError:                  # another one took the name meanwhile
            continue
        try:
            with out:
                shutil.copyfileobj(source, out, 1024 * 1024)
        except BaseException:                    # a full disk: half a file is not left behind
            target.unlink(missing_ok=True)
            raise
        return target, False
    raise AssertionError("unreachable")


def _upload_folder(folder: str, workspace: str) -> tuple[Path, Path]:
    """(workspace root, *folder* in it), both spelled as the disk has them: on a disk that takes
    ``services`` for ``Services`` the checks below, and those of the write itself, would not
    know the folder by its other name. Blocking."""
    root = on_disk(workspace)
    target = on_disk(_validate_relative_path(folder, workspace))
    parts = target.relative_to(root).parts
    if not parts:
        raise HTTPException(status_code=400, detail="Choose a folder of the workspace")
    # .context, .claude, .git: what is in them steers the app or runs; Services: the app runs it
    if any(p.startswith(".") for p in parts) or parts[0] == "Services":
        raise HTTPException(status_code=403, detail="Files cannot be added to this folder")
    if not target.is_dir():
        raise HTTPException(status_code=404, detail="Folder not found")
    return root, target


@router.post("/workspace/upload", status_code=201)
async def upload_file(
    http: Request,
    folder: str = Query(..., max_length=4096, description="Workspace-relative folder"),
    name: str = Query(..., max_length=1024, description="The file's name (a form field cannot carry every character)"),
):
    """Put one file from the person's computer (multipart field ``file``) into a folder of the
    workspace. Only for the person: an agent has its own file tools, and their limits.

    ``{"path", "renamed", "cleaned"}``. ``renamed``: ``taken`` (the name was, so it got a number;
    nothing is ever overwritten), ``unfit`` (characters a file cannot have everywhere) or null.
    ``cleaned``: a knowledge document was stored without what looked like a secret or cannot be
    seen. Any kind and size: copied in pieces, but a knowledge document is read whole.

    400 for the workspace itself or an unusable name, 403 for a folder whose content steers or
    is run by the app (``_upload_folder``), 404 when the folder is not there."""
    caller_identity.require_person(caller_identity.of_request(http), "adding files from the computer")
    root, target_dir = await asyncio.to_thread(_upload_folder, folder, await _get_workspace_path())
    kept = _upload_name(name)
    if not kept:
        raise HTTPException(status_code=400, detail="A file with this name cannot be added")
    actor = await asyncio.to_thread(write_actor, http, target_dir / kept)

    from core.ingestion.api import StaleRevision
    from core.memory_guard import MemoryGuardError
    form = None
    try:
        form = await http.form(max_files=1, max_fields=1)
        sent = form.get("file")
        if not isinstance(sent, StarletteUploadFile):
            raise HTTPException(status_code=400, detail="'file' must be a file")
        stored, cleaned = await asyncio.to_thread(_store_upload, target_dir, kept, sent.file, actor)
    except StaleRevision:
        raise HTTPException(status_code=409, detail="The folder changed meanwhile; try again")
    except MemoryGuardError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except _NotText:
        raise HTTPException(status_code=422, detail="A knowledge document must be UTF-8 text")
    except OSError as exc:                       # also while it is received: a large one is spooled
        logger.warning("adding a file to %s failed: %s", folder, exc)
        raise HTTPException(status_code=500, detail=f"The file could not be written: {exc.strerror or 'disk error'}")
    finally:
        if form is not None:
            await form.close()
    _invalidate_tree_cache()
    return {"path": stored.relative_to(root).as_posix(), "cleaned": cleaned,
            "renamed": "taken" if stored.name != kept else "unfit" if kept != unicodedata.normalize("NFC", name) else None}


@router.post("/workspace/folders")
async def create_folder(request: FolderCreateRequest, http: Request):
    """Create a folder inside the workspace.

    Increments project_files_version for context cache invalidation
    when the path is under a project directory (Requirement 34.2).
    """
    expanded_path = await _get_workspace_path()
    target = _validate_relative_path(request.path, expanded_path)
    await asyncio.to_thread(write_actor, http, target)

    # Validate depth
    is_valid, error_msg = swarm_workspace_manager.validate_depth(request.path)
    if not is_valid:
        raise HTTPException(status_code=400, detail=error_msg)

    target.mkdir(parents=True, exist_ok=True)

    # Increment project_files_version for context cache invalidation (Req 34.2)

    _invalidate_tree_cache()
    logger.info("Created folder: %s", request.path)
    return {"path": request.path}


@router.post("/workspace/trash")
async def trash_item(request: FolderDeleteRequest, http: Request):
    """Move a file or folder to the OS trash (recoverable from the Trash / Recycle Bin).

    Never falls back to permanent delete — if trashing fails, the error is
    surfaced to the user so they can decide what to do.

    **Symlink handling:** If the target path is a symlink, only the link
    itself is removed (``os.unlink``).  The real target directory is
    preserved.  This prevents accidental data loss when trashing linked
    project folders (e.g., ``Projects/SwarmAI → ~/real/repo``).

    Returns HTTP 403 if the target is a system-managed directory.
    Returns HTTP 500 if trashing fails (filesystem error, permissions, etc.).
    """
    expanded_path = await _get_workspace_path()
    workspace_root = Path(expanded_path)

    # Build the unresolved path BEFORE _validate_relative_path (which resolves
    # symlinks).  We need the unresolved path to detect symlinks and to pass
    # the correct filesystem entry to send2trash / unlink.
    stripped = request.path.replace("\\", "/").strip("/")
    unresolved_path = workspace_root / stripped

    target = _validate_relative_path(request.path, expanded_path)

    # Reject trash on system-managed folders
    rel_path = request.path.replace("\\", "/").strip("/")
    if rel_path in SYSTEM_MANAGED_FOLDERS:
        raise HTTPException(
            status_code=403,
            detail=f"Cannot delete system-managed directory: {rel_path}",
        )

    if not target.exists() and not unresolved_path.is_symlink():
        raise HTTPException(status_code=404, detail="Path not found")
    actor = await asyncio.to_thread(write_actor, http, target, unresolved_path)

    from core.ingestion.api import StaleRevision, apply_user_edit
    if target.is_dir():
        governed = await asyncio.to_thread(
            lambda: any(_cdf_is_governed(item) for item in target.rglob("*") if item.is_file())
        )
        if governed:
            raise HTTPException(
                status_code=409,
                detail="Directory contains governed files; trash files individually.",
            )
    elif _cdf_is_governed(target):
        # an explorer delete/trash acts on the file as it is now: still one journaled,
        # archived governed edit (the single write path), without a stale check
        expected = (request.expected_revision if request.expected_revision is not None
                    else _cdf_revision(target))
        try:
            await asyncio.to_thread(
                apply_user_edit, target, None,
                expected_revision=expected, actor=actor,
            )
        except StaleRevision:
            raise HTTPException(status_code=409, detail="The target revision is stale")
        _invalidate_tree_cache()
        return {"path": request.path, "trashed": True, "governed": True}

    # Symlink guard: if the path is a symlink, remove the link itself — never
    # trash the real target directory.  This prevents accidental data loss when
    # trashing linked project folders (e.g., Projects/SwarmAI → ~/real/repo).
    # os.unlink removes the symlink without touching the target.
    if unresolved_path.is_symlink():
        try:
            await asyncio.to_thread(os.unlink, str(unresolved_path))
        except OSError as exc:
            raise HTTPException(
                status_code=500,
                detail=f"Failed to remove symlink: {exc}",
            )
        logger.info("Removed symlink (target preserved): %s", request.path)
        return {"path": request.path, "trashed": True}

    # Move to the OS trash (recoverable): the macOS Trash, the Windows Recycle Bin,
    # or the freedesktop trash on Linux. send2trash picks the platform's own way and
    # names a duplicate itself; no osascript, no Apple Events, no TCC popup.
    try:
        await asyncio.to_thread(send2trash, str(target))
    except OSError as exc:  # TrashPermissionError is a PermissionError
        logger.error("Trash failed for %s: %s", request.path, exc)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to trash: {exc}",
        )

    _invalidate_tree_cache()
    logger.info("Trashed (recoverable): %s", request.path)
    return {"path": request.path, "trashed": True}


@router.put("/workspace/rename")
async def rename_item(request: FolderRenameRequest, http: Request):
    """Rename or move an item inside the workspace.

    Increments project_files_version for context cache invalidation
    when project files are renamed or moved (Requirement 34.2).

    Returns HTTP 403 if the source or destination is a system-managed
    directory (Requirement 12.9).
    """
    expanded_path = await _get_workspace_path()

    # Reject rename on system-managed folders (Req 12.9)
    normalized_old = request.old_path.replace("\\", "/").strip("/")
    if normalized_old in SYSTEM_MANAGED_FOLDERS:
        raise HTTPException(
            status_code=403,
            detail=f"Cannot delete/rename system-managed directory: {normalized_old}",
        )

    # Note: We intentionally do NOT block moves INTO system-managed folders.
    # SYSTEM_MANAGED_FOLDERS protects the folders themselves from being
    # renamed/deleted (checked above for old_path).  Users should be able
    # to move files into Knowledge/, Knowledge/Designs/, Projects/, etc.

    old_target = _validate_relative_path(request.old_path, expanded_path)
    new_target = _validate_relative_path(request.new_path, expanded_path)

    if not old_target.exists():
        raise HTTPException(status_code=404, detail="Source path not found")
    actor = await asyncio.to_thread(write_actor, http, old_target, new_target)

    if new_target.exists():
        raise HTTPException(status_code=409, detail=f"Destination already exists: {request.new_path}")

    if old_target.is_dir():
        governed = await asyncio.to_thread(
            lambda: any(_cdf_is_governed(item) for item in old_target.rglob("*") if item.is_file())
        )
        if governed:
            raise HTTPException(
                status_code=409,
                detail="Directory contains governed files; only project tree moves are supported.",
            )
    elif _cdf_is_governed(old_target) or _cdf_is_governed(new_target):
        if not (_cdf_is_governed(old_target) and _cdf_is_governed(new_target)):
            raise HTTPException(
                status_code=409,
                detail="A file can be moved into or out of the knowledge folders only by copying it.",
            )
        from core.ingestion.api import StaleRevision, apply_user_edit
        from core.ingestion.writer import _installed_project

        def _package(path: Path) -> str | None:
            parts = path.resolve().relative_to(Path(expanded_path).resolve()).parts
            return parts[1] if _installed_project(path) and len(parts) > 1 else None
        if (_package(old_target) or _package(new_target)) and _package(old_target) != _package(new_target):
            # trust follows the path: an installed Brain package's file moved out of it
            # would read as the user's own text
            raise HTTPException(
                status_code=409,
                detail="A file of an installed Brain package can be moved only within its project.",
            )

        def _governed_rename() -> None:
            # two journaled governed edits; a crash between them leaves a copy, never a loss. The
            # entries' history follows in between (ingestion/rehome): the second edit ends what
            # still names an entry of the old file
            from core.ingestion.rehome import follow_document
            data = old_target.read_bytes()
            apply_user_edit(new_target, data, expected_revision="", actor=actor,
                            moved_from=old_target)
            follow_document(old_target, new_target, expanded_path)
            # the revision of the bytes copied: a change made since refuses the delete
            apply_user_edit(old_target, None, expected_revision=hashlib.sha256(data).hexdigest(),
                            actor=actor)
        from core.memory_guard import MemoryGuardError
        try:
            await asyncio.to_thread(_governed_rename)
        except StaleRevision:
            raise HTTPException(status_code=409, detail="The file changed while it was being moved")
        except MemoryGuardError as exc:
            # the person's own text, with the phrase to reword (never a 500 with no reason)
            raise HTTPException(status_code=422, detail=str(exc))
        _invalidate_tree_cache()
        logger.info("Renamed governed file '%s' → '%s'", request.old_path, request.new_path)
        return {"old_path": request.old_path, "new_path": request.new_path}

    # If the destination is a directory path, validate depth
    if new_target.suffix == "" or old_target.is_dir():
        is_valid, error_msg = swarm_workspace_manager.validate_depth(request.new_path)
        if not is_valid:
            raise HTTPException(status_code=400, detail=error_msg)

    # mkdir + rename are blocking FS I/O — off the loop in one worker thread (run_6ea3cb12).
    # No revision is compared: a rename writes no content, the file moves as it is now. The new
    # name is asked again right before the move, under the lock saves write under: ``rename``
    # replaces a file that took the name since the check above.
    def _rename():
        with _SAVE_LOCK:
            if new_target.exists():
                raise HTTPException(status_code=409, detail=f"Destination already exists: {request.new_path}")
            new_target.parent.mkdir(parents=True, exist_ok=True)
            old_target.rename(new_target)

    await asyncio.to_thread(_rename)

    # Increment project_files_version for context cache invalidation (Req 34.2)

    _invalidate_tree_cache()
    logger.info("Renamed '%s' → '%s'", request.old_path, request.new_path)
    return {"old_path": request.old_path, "new_path": request.new_path}
