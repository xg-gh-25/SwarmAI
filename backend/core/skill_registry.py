"""Skill Registry — skill tier, category and visibility derivation.

The Claude Agent SDK handles skill listing via system-reminder injection
(reads each SKILL.md and injects name+description+triggers). This module
provides pure helpers the skill list uses:

- ``resolve_tier``      — load-tier precedence and clamping (skill_manager.py).
- ``derive_category`` / ``derive_visibility`` — user-facing grouping
  (routers/skills.py).
- ``SKILL_CATEGORIES``  — Known category mapping for skill names.
"""
from __future__ import annotations

from typing import Optional

# Category mapping for known skill prefixes/names
SKILL_CATEGORIES: dict[str, list[str]] = {
    "Memory": ["persist", "save-context", "memory-distill"],
    "Development": ["qa", "skill-builder", "estimate-tokens"],
    "Research": ["deep-research", "github-research", "tavily-search"],
    "Writing": ["narrative-writing", "humanize", "pptx", "docx", "xlsx", "pdf"],
    "Automation": ["autonomous-pipeline", "browser-agent", "computer-use", "job-manager"],
    "Workspace": ["project-manager"],
    "Ops": ["radar-todo", "system-health", "health-check", "chat-brain-check", "evaluate"],
    "Content": ["weather"],
    "UI": ["frontend-design"],
    "System": ["self-evolution"],
}

# Reverse map: skill_name -> category
_SKILL_TO_CATEGORY: dict[str, str] = {}
for _cat, _skills in SKILL_CATEGORIES.items():
    for _s in _skills:
        _SKILL_TO_CATEGORY[_s] = _cat

# ---------------------------------------------------------------------------
# Capabilities-domain: user-facing category + visibility derivation
# (run_b5d98151). PURE functions of the folder name and the SKILL.md
# frontmatter (no session/request context) so they compute once at list-build
# time and cache with the skill list. Consumed by
# routers/skills.py::_skill_info_to_response.
# ---------------------------------------------------------------------------

# Valid load tiers: `always` (SKILL.md is the full body) or `lazy` (SKILL.md is a stub
# pointing at INSTRUCTIONS.md). Either way the body loads only when the skill is invoked;
# the model sees name + description in the CLI's skill listing. Anything else is clamped
# to `lazy` (see resolve_tier).
_VALID_TIERS: tuple[str, ...] = ("always", "lazy")
DEFAULT_TIER = "lazy"


def resolve_tier(
    manifest_present: bool,
    manifest_tier: Optional[str] = None,
    frontmatter_tier: Optional[str] = None,
) -> str:
    """Resolve a skill's load tier — the SINGLE source of precedence + clamping.

    Precedence: ``manifest.yaml`` is TERMINAL when present (even if its ``tier`` defaulted to
    ``lazy``, it wins over any frontmatter value) > SKILL.md frontmatter ``tier`` >
    ``DEFAULT_TIER``.

    CLAMP (run_a85e6641 Gate-1 BLOCK-5): ``SkillManifest.tier`` is an UNVALIDATED
    ``str`` — a ``manifest.yaml`` with ``tier: eager`` (typo) would otherwise flow
    verbatim into ``SkillResponse.tier`` (a ``Literal["always","lazy"]``) and raise a
    pydantic ValidationError → 500 on the WHOLE skills list. So any value not in
    ``_VALID_TIERS`` is clamped to ``DEFAULT_TIER``.
    """
    if manifest_present:
        chosen = manifest_tier
    elif frontmatter_tier is not None:
        chosen = frontmatter_tier
    else:
        chosen = DEFAULT_TIER
    return chosen if chosen in _VALID_TIERS else DEFAULT_TIER


# The fallback category — a skill with no mapping never vanishes from the UI.
DEFAULT_CATEGORY = "Utilities"

def _strip_prefix(folder_name: str) -> str:
    """Strip the ``s_`` folder prefix to get the mapping key. Safe on empty."""
    if folder_name.startswith("s_"):
        return folder_name[2:]
    return folder_name


def derive_visibility(
    folder_name: str,
    frontmatter_visibility: Optional[str] = None,
) -> str:
    """Return ``"internal"`` or ``"public"`` for a skill.

    Only the SKILL.md frontmatter ``visibility:`` decides; without it (or with a
    value other than ``public`` / ``internal``) a skill is ``"public"``. The name
    never makes a skill internal: an owner-only skill says so in its frontmatter
    (non-owner surfaces then hide it, routers/skills.py). *folder_name* is kept
    for the callers' symmetry with ``derive_category``.
    """
    if frontmatter_visibility in ("public", "internal"):
        return frontmatter_visibility
    return "public"


def derive_category(
    folder_name: str,
    frontmatter_category: Optional[str] = None,
    frontmatter_visibility: Optional[str] = None,
) -> str:
    """Return the user-facing category group name for a skill.

    Priority: explicit frontmatter ``category:`` > an internal skill (frontmatter
    ``visibility: internal``) is "Internal" > curated ``SKILL_CATEGORIES`` map >
    ``DEFAULT_CATEGORY`` fallback. An unmapped skill lands in Utilities, never
    vanishes.
    """
    if frontmatter_category:
        return frontmatter_category
    # Internal skills group under a single owner-only "Internal" group,
    # regardless of what functional bucket they'd otherwise map to.
    if derive_visibility(folder_name, frontmatter_visibility) == "internal":
        return "Internal"
    name = _strip_prefix(folder_name)
    return _SKILL_TO_CATEGORY.get(name, DEFAULT_CATEGORY)
