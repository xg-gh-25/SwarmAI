"""Filesystem-based skill Pydantic models.

This module defines the API response schema for the filesystem-backed
skills system.  Database-specific models have been removed; identity is now
the skill's folder name (kebab-case string) rather than a DB UUID.

Public models:

- ``SkillResponse``              — API response for a single skill
"""

from typing import Literal

from pydantic import BaseModel


class SkillResponse(BaseModel):
    """API response for a single skill."""

    folder_name: str
    name: str
    description: str
    version: str = "1.0.0"
    source_tier: Literal["built-in", "ddd", "user", "plugin"]
    read_only: bool
    content: str | None = None
    # Capabilities-domain (run_b5d98151): user-facing group + visibility.
    # Computed per-skill; internal skills are omitted for non-owner (hive/
    # unknown) run modes at the list endpoint (backend-primary, fail-closed).
    category: str = "Utilities"
    visibility: Literal["public", "internal"] = "public"
    # Load tier (run_a85e6641): always (full SKILL.md at session start) or lazy
    # (stub + on-invocation Read). resolve_tier CLAMPS to these two values so a
    # malformed manifest.yaml tier can never crash this Literal (Gate-1 BLOCK-5).
    tier: Literal["always", "lazy"] = "lazy"


