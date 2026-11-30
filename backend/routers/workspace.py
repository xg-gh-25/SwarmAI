"""Workspace router for file browser API.

Increments context snapshot cache version counters when files are
written to the workspace filesystem (Requirement 34.2):

- ``project_files_version`` — for any file write inside the workspace
- ``memory_version``        — specifically when Memory/ files are written

Additional security:

- ``_validate_workspace_path`` — realpath-based traversal guard for the
  file attachment pipeline (Requirements 14.3, 14.4)
"""

import asyncio
import base64
import hashlib
import logging
import mimetypes
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query


from schemas.workspace import (
    WorkspaceFileInfo,
    WorkspaceFileResponse,
    WorkspaceListRequest,
    WorkspaceListResponse,
    WorkspaceUploadRequest,
    WorkspaceUploadResponse,
    WorkspaceWriteRequest,
    WorkspaceWriteResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["workspace"])


async def ensure_workspace_exists(agent_id: str, workspace_root: Path, base_path: str | None) -> None:
    """Ensure workspace directory exists, auto-creating if necessary.

    Args:
        agent_id: The agent ID
        workspace_root: The workspace root path
        base_path: Optional custom base path (if provided, won't auto-create)

    Raises:
        HTTPException: If workspace doesn't exist and can't be created
    """
    if workspace_root.exists():
        return

    if base_path:
        # User-selected path doesn't exist - can't auto-create
        raise HTTPException(status_code=404, detail=f"Directory not found: {base_path}")

    # Auto-create workspace directory
    logger.info(f"Auto-creating missing workspace directory for agent {agent_id}")
    workspace_root.mkdir(parents=True, exist_ok=True)
    logger.info(f"Workspace directory created: {workspace_root}")


def _cdf_revision(path: Path) -> str:
    """Use WRITER's revision helper; hash locally until that module lands."""
    from core.ingestion import api
    try:
        return api.revision_of(path)
    except ModuleNotFoundError:
        return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""


def _cdf_is_governed(path: Path) -> bool:
    """Use WRITER's classifier; isolated source branches treat paths as ordinary."""
    from core.ingestion import api
    try:
        return api.is_governed(path)
    except ModuleNotFoundError:
        return False


# File size limits
MAX_TEXT_FILE_SIZE = 1 * 1024 * 1024  # 1MB for text files
MAX_IMAGE_FILE_SIZE = 5 * 1024 * 1024  # 5MB for images

# Text file extensions (for encoding detection)
TEXT_EXTENSIONS = {
    ".txt",
    ".md",
    ".py",
    ".js",
    ".ts",
    ".tsx",
    ".jsx",
    ".json",
    ".yaml",
    ".yml",
    ".xml",
    ".html",
    ".css",
    ".scss",
    ".less",
    ".sh",
    ".bash",
    ".zsh",
    ".fish",
    ".go",
    ".rs",
    ".java",
    ".c",
    ".cpp",
    ".h",
    ".hpp",
    ".rb",
    ".php",
    ".sql",
    ".env",
    ".gitignore",
    ".dockerignore",
    ".editorconfig",
    ".eslintrc",
    ".prettierrc",
    "Dockerfile",
    "Makefile",
    ".toml",
    ".ini",
    ".cfg",
    ".conf",
    ".log",
    ".csv",
}

# Image file extensions
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico", ".bmp"}


def get_workspace_root(agent_id: str, base_path: str | None = None) -> Path:
    """Get the workspace root directory for an agent.

    All agents use the single SwarmWorkspace path. If a custom ``base_path`` is
    provided, it is constrained to the workspace tree (see security note).

    Args:
        agent_id: The agent ID
        base_path: Optional custom base path. If provided, it MUST resolve to the
                   default workspace root or a descendant of it — see the
                   allowlist below. Historically this backed a "work in a folder"
                   feature; the only live caller (frontend ``effectiveBasePath``)
                   is always the workspace root.

    Returns:
        The workspace root path

    Raises:
        HTTPException(403): If ``base_path`` resolves outside the workspace tree.

    Security (TT V2265734761 — Cataphract Critical, fix 1): ``base_path`` used to
    be returned verbatim as ``Path(base_path)``, so an (unauthenticated) caller
    could pass ``base_path=/`` and write anywhere on disk (``~/.aws/credentials``,
    launchd plists, cross-user files) — the first link of an RCE chain. We now
    require the RESOLVED ``base_path`` to be the workspace root or a descendant.
    A workspace-tree allowlist (not a home-tree one) is used deliberately: the
    workspace lives under ``~/.swarm-ai``, so a home-tree allowlist would still
    permit ``~/.aws``. An allowlist (never a denylist of sensitive dirs) is used
    so a path we did not anticipate is denied by default, not allowed.
    """
    from core.initialization_manager import initialization_manager

    workspace = Path(initialization_manager.get_cached_workspace_path())
    if base_path:
        workspace_resolved = workspace.resolve()
        requested = Path(base_path).resolve()
        if requested != workspace_resolved and not requested.is_relative_to(
            workspace_resolved
        ):
            raise HTTPException(
                status_code=403,
                detail="Access denied: base_path is outside the workspace",
            )
        return Path(base_path)
    return workspace


def validate_path(workspace_root: Path, requested_path: str) -> Path:
    """Validate that the requested path is within the workspace.

    Args:
        workspace_root: The workspace root directory
        requested_path: The relative path requested

    Returns:
        The resolved absolute path

    Raises:
        HTTPException: If path traversal is detected or path doesn't exist
    """
    # Normalize the requested path to prevent .. traversal
    # Use os.path.normpath to handle .. without following symlinks
    import os
    normalized = os.path.normpath(requested_path)

    # Check for path traversal attempts (paths that would escape workspace)
    if normalized.startswith('..') or normalized.startswith('/'):
        raise HTTPException(
            status_code=403, detail="Access denied: path traversal detected"
        )

    # Build the full path without resolving symlinks first — this preserves
    # support for symlinks that live INSIDE the workspace and point elsewhere
    # (a deliberate feature; do NOT resolve full_path or those files break).
    full_path = workspace_root / normalized

    # Containment check (TT V2265734761 — Cataphract Critical, fix 2): the old
    # check OR'd `str(full_path).startswith(str(workspace_root))`, which is
    # trivially true when workspace_root == "/" — every path "starts with" "/".
    # Combined with an unconstrained base_path (fix 1), that let workspace_root
    # itself become "/" and pass any path. `is_relative_to` is a purely lexical
    # containment test on the UN-resolved path — it closes the "/" bypass while
    # preserving the in-workspace-symlink behavior above (the leading-".."/"/"
    # traversal guard already fired earlier, so a lexical check is safe here).
    if not (full_path == workspace_root or full_path.is_relative_to(workspace_root)):
        raise HTTPException(
            status_code=403, detail="Access denied: path traversal detected"
        )

    return full_path


def _validate_workspace_path(path: str, workspace_dir: str) -> str:
    """Validate that a file path resolves within the workspace directory.

    This is an additional defense-in-depth check for the file attachment
    pipeline (Requirement 14.3, 14.4).  It uses ``os.path.realpath`` to
    resolve symlinks and ``..`` segments, then verifies the result stays
    inside *workspace_dir*.

    Args:
        path: The relative file path to validate.
        workspace_dir: The workspace root directory.

    Returns:
        The resolved absolute path as a string.

    Raises:
        HTTPException(400): If the path escapes the workspace.
    """
    import os

    full_path = os.path.realpath(os.path.join(workspace_dir, path))
    workspace_real = os.path.realpath(workspace_dir)

    if not full_path.startswith(workspace_real + os.sep) and full_path != workspace_real:
        raise HTTPException(
            status_code=400,
            detail=f"Path traversal not allowed: {path}",
        )
    return full_path


def is_text_file(path: Path) -> bool:
    """Check if a file is likely a text file based on extension."""
    suffix = path.suffix.lower()
    name = path.name.lower()
    return suffix in TEXT_EXTENSIONS or name in TEXT_EXTENSIONS


def is_image_file(path: Path) -> bool:
    """Check if a file is an image based on extension."""
    return path.suffix.lower() in IMAGE_EXTENSIONS


@router.post("/browse", response_model=WorkspaceListResponse)
async def browse_filesystem(request: WorkspaceListRequest):
    """Browse the server filesystem for folder selection.

    This endpoint allows browsing directories on the server,
    used by FolderPickerModal in web browser mode.

    Security: Browsing is restricted to user's home directory and below
    to prevent unauthorized access to system directories.

    Args:
        request: The list request containing the path to browse

    Returns:
        WorkspaceListResponse with directories and navigation info
    """
    import os

    # Use ~/.swarm-ai/ as default starting point to avoid macOS TCC prompts
    # for protected directories (Desktop, Documents, etc.)
    from config import get_app_data_dir
    home_dir = Path.home()
    default_dir = get_app_data_dir()

    # Parse the requested path
    requested_path = request.path
    if requested_path == "." or requested_path == "/" or not requested_path:
        target_path = default_dir
    else:
        # Handle paths - could be absolute or relative to home
        if requested_path.startswith("/"):
            target_path = Path(requested_path)
        else:
            target_path = home_dir / requested_path

    # Normalize the path
    target_path = Path(os.path.normpath(target_path))

    # SECURITY: Resolve symlinks and verify path stays within home directory
    try:
        resolved_path = target_path.resolve()
        home_resolved = home_dir.resolve()

        # Check if the resolved path is within home directory
        if not (str(resolved_path).startswith(str(home_resolved) + os.sep) or
                resolved_path == home_resolved):
            raise HTTPException(
                status_code=403,
                detail="Access denied: cannot browse outside home directory"
            )
    except (OSError, ValueError):
        raise HTTPException(
            status_code=403,
            detail="Access denied: invalid path"
        )

    # Check if path exists and is a directory
    if not target_path.exists():
        raise HTTPException(status_code=404, detail=f"Path not found: {requested_path}")

    if not target_path.is_dir():
        raise HTTPException(
            status_code=400, detail=f"Path is not a directory: {requested_path}"
        )

    # List directory contents (directories only for folder picker).
    # iterdir() + per-item stat() is blocking FS I/O — run the WHOLE walk in one
    # worker thread (run_6ea3cb12), never per-item to_thread inside the loop.
    def _walk() -> list[WorkspaceFileInfo]:
        out: list[WorkspaceFileInfo] = []
        for item in sorted(target_path.iterdir(), key=lambda x: x.name.lower()):
            # Skip hidden files/directories (starting with .)
            if item.name.startswith('.'):
                continue
            try:
                stat = item.stat()
                out.append(
                    WorkspaceFileInfo(
                        name=item.name,
                        type="directory" if item.is_dir() else "file",
                        size=0 if item.is_dir() else stat.st_size,
                        modified=datetime.fromtimestamp(stat.st_mtime),
                    )
                )
            except (PermissionError, OSError):
                # Skip files we can't access
                continue
        return out

    try:
        files = await asyncio.to_thread(_walk)
    except PermissionError:
        raise HTTPException(status_code=403, detail="Permission denied")

    # Calculate current path (absolute)
    current_path = str(target_path)

    # Calculate parent path (None if at home directory - security boundary)
    parent_path = None
    if target_path != home_dir and target_path.parent != target_path:
        # Only allow navigation to parent if we're below home directory
        parent_resolved = target_path.parent.resolve()
        if (str(parent_resolved).startswith(str(home_resolved) + os.sep) or
                parent_resolved == home_resolved):
            parent_path = str(target_path.parent)

    return WorkspaceListResponse(
        files=files,
        current_path=current_path,
        parent_path=parent_path,
    )


@router.post("/{agent_id}/list", response_model=WorkspaceListResponse)
async def list_files(
    agent_id: str,
    request: WorkspaceListRequest,
    base_path: str | None = Query(None, description="Custom base path for file browser")
):
    """List files and directories in the specified path.

    Args:
        agent_id: The agent ID
        request: The list request containing the relative path
        base_path: Optional custom base path (e.g., from "work in a folder" selection)

    Returns:
        WorkspaceListResponse with files and navigation info
    """
    workspace_root = get_workspace_root(agent_id, base_path)

    # Ensure workspace exists (auto-create if needed)
    await ensure_workspace_exists(agent_id, workspace_root, base_path)

    # Validate and resolve the path
    target_path = validate_path(workspace_root, request.path)

    # Check if path exists and is a directory
    if not target_path.exists():
        raise HTTPException(status_code=404, detail=f"Path not found: {request.path}")

    if not target_path.is_dir():
        raise HTTPException(
            status_code=400, detail=f"Path is not a directory: {request.path}"
        )

    # List directory contents.
    # Hide advisory sidecars ONLY in the managed DDD workspace (run_419ff7d4).
    # base_path is set = the "work in a folder" feature pointed at an ARBITRARY repo,
    # where *.lock is legit user content (Cargo.lock, uv.lock, poetry.lock, …) —
    # Gate-2 caught that a blanket filter would hide those. In the managed workspace
    # every *.lock is an advisory flock sidecar and *.tmp is atomic-write scratch.
    filter_sidecars = base_path is None

    # iterdir() + per-item stat() is blocking FS I/O — run the WHOLE walk in one
    # worker thread (run_6ea3cb12), never per-item to_thread inside the loop.
    def _walk() -> list[WorkspaceFileInfo]:
        out: list[WorkspaceFileInfo] = []
        for item in sorted(target_path.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
            # FILES only — a directory named e.g. "foo.lock" is real content, keep it
            # (Gate-2: the suffix check must not swallow directories).
            if filter_sidecars and not item.is_dir() and item.name.endswith((".lock", ".tmp")):
                continue
            try:
                stat = item.stat()
                out.append(
                    WorkspaceFileInfo(
                        name=item.name,
                        type="directory" if item.is_dir() else "file",
                        size=0 if item.is_dir() else stat.st_size,
                        modified=datetime.fromtimestamp(stat.st_mtime),
                    )
                )
            except (PermissionError, OSError):
                # Skip files we can't access
                continue
        return out

    try:
        files = await asyncio.to_thread(_walk)
    except PermissionError:
        raise HTTPException(status_code=403, detail="Permission denied")

    # Calculate current and parent paths
    # Don't resolve symlinks - use the logical path within the workspace
    # This allows symlinked directories (like skills) to work correctly
    try:
        relative_path = target_path.relative_to(workspace_root)
    except ValueError:
        # If target_path was resolved (e.g., /private/tmp on macOS), try resolving workspace_root too
        relative_path = target_path.resolve().relative_to(workspace_root.resolve())
    current_path = str(relative_path) if str(relative_path) != "." else "."

    # Calculate parent path (None if at root)
    parent_path = None
    if current_path != ".":
        parent = relative_path.parent
        parent_path = str(parent) if str(parent) != "." else "."

    return WorkspaceListResponse(
        files=files,
        current_path=current_path,
        parent_path=parent_path,
    )


@router.get("/{agent_id}/read", response_model=WorkspaceFileResponse)
async def read_file(
    agent_id: str,
    path: str = Query(..., description="Relative path to file"),
    base_path: str | None = Query(None, description="Custom base path for file browser")
):
    """Read the content of a file.

    Args:
        agent_id: The agent ID
        path: The relative path to the file
        base_path: Optional custom base path (e.g., from "work in a folder" selection)

    Returns:
        WorkspaceFileResponse with file content and metadata
    """
    workspace_root = get_workspace_root(agent_id, base_path)

    # Ensure workspace exists (auto-create if needed)
    await ensure_workspace_exists(agent_id, workspace_root, base_path)

    # Validate and resolve the path
    file_path = validate_path(workspace_root, path)

    # Additional realpath-based traversal check (Requirement 14.3, 14.4)
    _validate_workspace_path(path, str(workspace_root))

    # Check if file exists and is a file
    if not file_path.exists():
        raise HTTPException(status_code=404, detail=f"File not found: {path}")

    if file_path.is_dir():
        raise HTTPException(status_code=400, detail=f"Path is a directory: {path}")

    # Get file info
    try:
        stat = file_path.stat()
        file_size = stat.st_size
    except (PermissionError, OSError) as e:
        raise HTTPException(status_code=403, detail=f"Cannot access file: {e}")

    # Detect MIME type
    mime_type, _ = mimetypes.guess_type(str(file_path))
    if mime_type is None:
        mime_type = "application/octet-stream"

    # Determine if text or binary
    is_text = is_text_file(file_path)
    is_image = is_image_file(file_path)

    # Check file size limits
    if is_text and file_size > MAX_TEXT_FILE_SIZE:
        raise HTTPException(
            status_code=413,
            detail=f"File too large for preview. Max size: {MAX_TEXT_FILE_SIZE // 1024}KB",
        )

    if is_image and file_size > MAX_IMAGE_FILE_SIZE:
        raise HTTPException(
            status_code=413,
            detail=f"Image too large for preview. Max size: {MAX_IMAGE_FILE_SIZE // 1024 // 1024}MB",
        )

    # Read file content off the event loop (run_b2d3ece0). The WHOLE read/encode
    # decision — incl. the UTF-8→base64 fallback and every read_bytes branch — is one
    # sync helper so no disk read (happy path OR fallback) blocks the loop. The size
    # 413 checks stay above (fast in-memory); PermissionError/OSError→HTTP mapping
    # stays OUTSIDE to_thread (to_thread re-raises the worker exception unchanged).
    def _read_content() -> tuple[str, str, str]:
        mt = mime_type
        if is_text:
            try:
                return file_path.read_text(encoding="utf-8"), "utf-8", mt
            except UnicodeDecodeError:
                # Fallback to binary if UTF-8 fails
                return (base64.b64encode(file_path.read_bytes()).decode("ascii"),
                        "base64", "application/octet-stream")
        elif is_image:
            return base64.b64encode(file_path.read_bytes()).decode("ascii"), "base64", mt
        else:
            # Binary file - check size limit (use text file limit for safety)
            if file_size > MAX_TEXT_FILE_SIZE:
                raise HTTPException(
                    status_code=413,
                    detail=f"Binary file too large for preview. Max size: {MAX_TEXT_FILE_SIZE // 1024}KB",
                )
            return base64.b64encode(file_path.read_bytes()).decode("ascii"), "base64", mt

    try:
        content, encoding, mime_type = await asyncio.to_thread(_read_content)
    except HTTPException:
        raise  # the 413 from the binary branch — propagate unchanged
    except PermissionError:
        raise HTTPException(status_code=403, detail="Permission denied")
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"Error reading file: {e}")

    return WorkspaceFileResponse(
        content=content,
        encoding=encoding,
        size=file_size,
        mime_type=mime_type,
        revision=_cdf_revision(file_path),
    )


@router.get("/{agent_id}/file-meta")
async def read_file_meta(
    agent_id: str,
    path: str = Query(..., description="Relative path to file"),
    base_path: str | None = Query(None, description="Custom base path for file browser"),
):
    """Return lightweight file metadata (size, mime, PHYSICAL absolute path) without
    reading content — the agent-scoped, base_path-aware counterpart of ``/read``.

    Used by FilePreviewModal's unsupported-file card (Office/binary): it needs the
    absolute path for OS-level actions (Open in Default App / Reveal in Finder /
    Copy Path) but must NOT fetch a potentially large binary just to show a card.
    Mirrors the global ``/workspace/file/meta`` (workspace_api.py) but resolves
    through ``get_workspace_root(agent_id, base_path)`` so the "work in a folder"
    base is honored (the global endpoint is base_path-unaware). Named ``file-meta``
    (not ``meta``) so ``/{agent_id}/meta`` does NOT shadow the sibling router's
    literal ``/workspace/file/meta`` (agent_id would capture "file").
    """
    workspace_root = get_workspace_root(agent_id, base_path)
    await ensure_workspace_exists(agent_id, workspace_root, base_path)

    # Same resolution + traversal guards as /read (validate_path returns an absolute
    # resolved Path; _validate_workspace_path re-checks via realpath).
    file_path = validate_path(workspace_root, path)
    _validate_workspace_path(path, str(workspace_root))

    if not file_path.exists():
        raise HTTPException(status_code=404, detail=f"File not found: {path}")
    if file_path.is_dir():
        raise HTTPException(status_code=400, detail=f"Path is a directory: {path}")

    try:
        file_size = file_path.stat().st_size
    except (PermissionError, OSError) as e:
        raise HTTPException(status_code=403, detail=f"Cannot access file: {e}")

    mime_type, _ = mimetypes.guess_type(str(file_path))
    if mime_type is None:
        mime_type = "application/octet-stream"

    return {
        "name": file_path.name,
        "path": path,
        "size": file_size,
        "mime_type": mime_type,
        # PHYSICAL absolute path — what the OS opener needs (run_a3292e2f).
        "absolute_path": str(file_path),
    }


# Maximum upload file size (10MB for TXT/CSV)
MAX_UPLOAD_SIZE = 10 * 1024 * 1024

# Allowed upload extensions for text files
ALLOWED_UPLOAD_EXTENSIONS = {".txt", ".csv"}


@router.post("/{agent_id}/upload", response_model=WorkspaceUploadResponse)
async def upload_file(agent_id: str, request: WorkspaceUploadRequest):
    """Upload a file to the agent's workspace.

    This endpoint is used for uploading TXT/CSV files that Claude
    will read using the Read tool (rather than base64 embedding).

    Args:
        agent_id: The agent ID
        request: Upload request with filename, content (base64), and optional path

    Returns:
        WorkspaceUploadResponse with the saved file path
    """
    workspace_root = get_workspace_root(agent_id)

    # Check if workspace exists, create if not
    if not workspace_root.exists():
        try:
            workspace_root.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise HTTPException(status_code=500, detail=f"Failed to create workspace: {e}")

    # Validate filename extension
    filename = request.filename
    suffix = Path(filename).suffix.lower()

    if suffix not in ALLOWED_UPLOAD_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"File type not allowed. Only {', '.join(ALLOWED_UPLOAD_EXTENSIONS)} files are supported for upload."
        )

    # Decode base64 content
    try:
        file_bytes = base64.b64decode(request.content)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid base64 content: {e}")

    # Check file size
    if len(file_bytes) > MAX_UPLOAD_SIZE:
        raise HTTPException(
            status_code=413,
            detail=f"File too large. Max size: {MAX_UPLOAD_SIZE // 1024 // 1024}MB"
        )

    # Validate and resolve the target directory
    target_dir = validate_path(workspace_root, request.path)

    # Create directory if it doesn't exist
    if not target_dir.exists():
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise HTTPException(status_code=500, detail=f"Failed to create directory: {e}")

    if not target_dir.is_dir():
        raise HTTPException(status_code=400, detail=f"Target path is not a directory: {request.path}")

    # Generate unique filename if file already exists
    target_path = target_dir / filename
    counter = 1
    original_stem = target_path.stem
    original_suffix = target_path.suffix

    while target_path.exists():
        target_path = target_dir / f"{original_stem}_{counter}{original_suffix}"
        counter += 1

    # Write file off the event loop (run_b2d3ece0)
    if _cdf_is_governed(target_path):
        if request.expected_revision is None:
            raise HTTPException(status_code=409, detail="expected_revision is required")
        from core.ingestion.api import StaleRevision, apply_user_edit
        from core.memory_guard import MemoryGuardError
        try:
            await asyncio.to_thread(
                apply_user_edit, target_path, file_bytes,
                expected_revision=request.expected_revision, actor="user",
            )
        except StaleRevision:
            raise HTTPException(status_code=409, detail="The target revision is stale")
        except MemoryGuardError as exc:
            # the person's own text, with the phrase to reword (never a 500 with no reason)
            raise HTTPException(status_code=422, detail=str(exc))
    else:
        try:
            await asyncio.to_thread(target_path.write_bytes, file_bytes)
        except (PermissionError, OSError) as e:
            raise HTTPException(status_code=500, detail=f"Failed to write file: {e}")

    # Calculate relative path from workspace root
    try:
        relative_path = target_path.relative_to(workspace_root)
    except ValueError:
        relative_path = target_path.resolve().relative_to(workspace_root.resolve())

    # Increment version counters for context cache invalidation (Req 34.2)
    rel_str = str(relative_path).replace("\\", "/")
    if "Knowledge/Memory" in rel_str:
        pass

    return WorkspaceUploadResponse(
        path=str(relative_path),
        filename=target_path.name,
        size=len(file_bytes)
    )


@router.put("/{agent_id}/write", response_model=WorkspaceWriteResponse)
async def write_file(
    agent_id: str,
    request: WorkspaceWriteRequest,
    base_path: str | None = Query(None, description="Custom base path for file browser")
):
    """Write content to a file.

    This endpoint writes UTF-8 text content to a file, creating it if it doesn't exist
    or overwriting if it does. Used by the File Editor Modal.

    Args:
        agent_id: The agent ID
        request: The write request containing path and content
        base_path: Optional custom base path (e.g., from "work in a folder" selection)

    Returns:
        WorkspaceWriteResponse with the file path and size
    """
    workspace_root = get_workspace_root(agent_id, base_path)

    # Ensure workspace exists (auto-create if needed)
    await ensure_workspace_exists(agent_id, workspace_root, base_path)

    # Validate and resolve the path
    file_path = validate_path(workspace_root, request.path)

    # Security (TT V2265734761 — Cataphract Critical, fix 3): deny writing the
    # job-system control files — the scheduler turns them into shell execution,
    # so an (unauthenticated) HTTP overwrite is the RCE chain's write link. See
    # jobs.paths.is_protected_job_file. This same guard MUST run on every write
    # endpoint (workspace_api.put_workspace_file / create_file too — R27).
    from jobs.paths import is_protected_job_file
    if is_protected_job_file(file_path):
        raise HTTPException(
            status_code=403,
            detail="Access denied: job-system control files are not writable via the workspace API",
        )

    # Check content size (use same limit as text files)
    content_bytes = request.content.encode('utf-8')
    if len(content_bytes) > MAX_TEXT_FILE_SIZE:
        raise HTTPException(
            status_code=413,
            detail=f"Content too large. Max size: {MAX_TEXT_FILE_SIZE // 1024}KB"
        )

    # Never overwrite a binary file with text (same guard as
    # workspace_api.put_workspace_file — R27, docs/design/canvas-file-types.md P0 B1).
    from utils.text_sniff import is_text_on_disk
    if await asyncio.to_thread(lambda: file_path.is_file() and not is_text_on_disk(file_path)):
        raise HTTPException(status_code=409, detail="binary file, not overwritten")

    from core.ingestion.api import StaleRevision, apply_user_edit
    from core.memory_guard import MemoryGuardError
    if _cdf_is_governed(file_path):
        if request.expected_revision is None:
            raise HTTPException(status_code=409, detail="expected_revision is required")
        try:
            revision = await asyncio.to_thread(
                apply_user_edit, file_path, content_bytes,
                expected_revision=request.expected_revision, actor="user",
            )
        except StaleRevision:
            raise HTTPException(
                status_code=409,
                detail="This governed file changed on disk. Reload it before saving.",
            )
        except MemoryGuardError as exc:
            # the person's own text, with the phrase to reword (never a 500 with no reason)
            raise HTTPException(status_code=422, detail=str(exc))
        try:
            relative_path = file_path.relative_to(workspace_root)
        except ValueError:
            relative_path = file_path.resolve().relative_to(workspace_root.resolve())
        return WorkspaceWriteResponse(
            path=str(relative_path), size=len(content_bytes), revision=revision,
        )

    # Ensure parent directory exists
    parent_dir = file_path.parent
    if not parent_dir.exists():
        try:
            parent_dir.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise HTTPException(status_code=500, detail=f"Failed to create directory: {e}")

    # Write file off the event loop (run_b2d3ece0)
    try:
        await asyncio.to_thread(file_path.write_text, request.content, encoding='utf-8')
    except PermissionError:
        raise HTTPException(status_code=403, detail="Permission denied")
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"Error writing file: {e}")

    # Calculate relative path from workspace root
    try:
        relative_path = file_path.relative_to(workspace_root)
    except ValueError:
        relative_path = file_path.resolve().relative_to(workspace_root.resolve())

    # Increment version counters for context cache invalidation (Req 34.2)
    rel_str = str(relative_path).replace("\\", "/")
    if "Knowledge/Memory" in rel_str:
        pass

    return WorkspaceWriteResponse(
        path=str(relative_path),
        size=len(content_bytes),
        revision=_cdf_revision(file_path),
    )
