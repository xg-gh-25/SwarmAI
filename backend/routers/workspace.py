"""Workspace router for the file browser's per-agent reads (``/{agent_id}/read`` and
``/{agent_id}/file-meta``).

Additional security:

- ``_validate_workspace_path`` — realpath-based traversal guard for the
  file attachment pipeline (Requirements 14.3, 14.4)
"""

import asyncio
import base64
import hashlib
import logging
import mimetypes
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query


from schemas.workspace import WorkspaceFileResponse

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
    from config import get_swarmws

    workspace = get_swarmws()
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


