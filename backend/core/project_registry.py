"""Project registry — single source of truth for project paths and discovery.

All project path resolution flows through this module. Skills, hooks, jobs,
and context builders import from here instead of hardcoding project names.

This eliminates the class of bugs where renaming a project requires editing
20+ files across 7 subsystems.

Key functions:
    list_projects()       — discover all DDD projects from filesystem
    get_swarmws()         — resolve SwarmWS root path
"""

from __future__ import annotations

from pathlib import Path

# ─── Constants ───────────────────────────────────────────────────────────────

# The four canonical DDD documents, in priority order. This is the SINGLE
# SOURCE OF TRUTH — every loop that reads/indexes/checks-completeness of DDD
# docs (recall, cultivation, bindings, health, reports, metrics) MUST import
# this rather than hardcoding the tuple. A stray literal
# ("PRODUCT.md","TECH.md","IMPROVEMENT.md","PROJECT.md") elsewhere is a bug —
# guarded by tests/test_ddd_canonical_docs_single_source.py (grep gate).
# Rationale: run_393e3dc1 (code-intel v3 Run 0). 22 hardcoded copies across
# ~15 files were the GUI10/OT07 "add-a-doc → hunt-every-file" bug class.
DDD_CANONICAL_DOCS = ("PRODUCT.md", "TECH.md", "IMPROVEMENT.md", "PROJECT.md")

# The authoritative source of projects is always filesystem discovery (list_projects()).
# The default project every workspace is seeded with (protected: never renamed or
# deleted). The ONE definition: swarm_workspace_manager provisions it, and any feature
# that needs "a project" when it truly has none uses this instead of a literal.
DEFAULT_PROJECT_NAME = "SwarmAI"


# ─── Core Functions ──────────────────────────────────────────────────────────

def get_swarmws() -> Path:
    """The SwarmWS root: ``config.get_swarmws`` (the one resolver)."""
    from config import get_swarmws as _resolve
    return _resolve()


def get_projects_dir() -> Path:
    """Resolve the Projects/ directory."""
    return get_swarmws() / "Projects"


def canonical_project_name(name: str) -> str:
    """The spelling of the existing project folder *name* names, case ignored; *name*
    itself when no folder (or more than one) matches: a new project keeps the name it
    was given.

    A file system that ignores case (macOS) opens ``Projects/swarmai`` as
    ``Projects/SwarmAI``, so a name typed in lower case works there and is then written
    into paths and records; on one that does not (Linux, a Hive) the same name creates
    a second directory. Every name that becomes a path goes through here first, so both
    behave the same."""
    try:
        names = [p.name for p in get_projects_dir().iterdir() if p.is_dir() and not p.is_symlink()]
    except OSError:
        return name
    if name in names:
        return name
    folded = [found for found in names if found.casefold() == str(name).casefold()]
    return folded[0] if len(folded) == 1 else name


def _has_any_ddd_doc(d: Path) -> bool:
    """True if the project dir has at least one canonical DDD doc, in EITHER layout.

    Strangler-aware: the numbered-layout redesign (commit ad7f6623) moved the 4
    canonical docs under 2-understanding/, so a root-only `(d / f).exists()` probe
    silently STOPS DISCOVERING every migrated project (live-confirmed: list_projects
    returned only 1 of N projects — SwarmAI/AIDLC/SecDLC were all invisible). Route
    through the same resolver everything else uses. LAZY import: core.ddd_paths
    imports DDD_CANONICAL_DOCS from THIS module, so a top-level import would be
    circular — import inside the function. Off-host fallback (no SwarmAI core) checks
    2-understanding/ then root, matching ddd_path's on-host order.
    """
    try:  # ddd-six-section-fallback
        from core.ddd_paths import ddd_path
        return any(ddd_path(d, f).exists() for f in DDD_CANONICAL_DOCS)
    except ImportError:
        return any(
            (d / "2-understanding" / f).exists() or (d / f).exists()
            for f in DDD_CANONICAL_DOCS
        )


def list_projects() -> list[Path]:
    """Discover all DDD projects from filesystem.

    A valid project is any directory under Projects/ that contains
    at least one DDD file (PRODUCT.md, TECH.md, etc.) and doesn't
    start with a dot.

    Returns:
        Sorted list of project directory Paths.
    """
    projects_dir = get_projects_dir()
    if not projects_dir.is_dir():
        return []

    result = []
    for d in sorted(projects_dir.iterdir()):
        if not d.is_dir() or d.name.startswith("."):
            continue
        # At least one DDD doc must exist (either layout — see _has_any_ddd_doc).
        if _has_any_ddd_doc(d):
            result.append(d)
    return result


def list_project_names() -> list[str]:
    """Return sorted list of project names (directory names only)."""
    return [p.name for p in list_projects()]


def project_exists(name: str) -> bool:
    """Check if a project exists by name."""
    return (get_projects_dir() / name).is_dir()


# ─── Pinned gallery / Welcome-Top-N order ────────────────────────────────────
# The default project is ALWAYS first (the protected primary brain). The rest are the
# projects whose own .project.json carries "pinned": true -- a per-project choice, not
# a code const (usable-by-anyone P7: the const named XG's own projects). Existence is
# implied: only directories on disk are scanned.


def get_pinned_projects() -> list[str]:
    """Ordered pinned project names: the default project first (when it exists), then
    every project whose ``.project.json`` has ``"pinned": true``, by name."""
    import json
    projects = get_projects_dir()
    out = [DEFAULT_PROJECT_NAME] if project_exists(DEFAULT_PROJECT_NAME) else []
    if not projects.is_dir():
        return out
    for d in sorted(projects.iterdir(), key=lambda p: p.name.lower()):
        if not d.is_dir() or d.name == DEFAULT_PROJECT_NAME:
            continue
        try:
            meta = json.loads((d / ".project.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(meta, dict) and meta.get("pinned") is True:
            out.append(d.name)
    return out
