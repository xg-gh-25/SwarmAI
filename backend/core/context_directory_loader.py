"""Centralized context directory loader.

Reads markdown files from ``~/.swarm-ai/.context/`` and assembles them into
the system prompt with priority-based ordering, token budget enforcement,
and L0/L1 compaction support.

This module replaces the scattered context injection system with a single
centralized directory.  It is responsible for:

- ``ContextFileSpec``           — Frozen dataclass defining a source file's
                                  metadata (filename, priority, section_name,
                                  truncatable, user_customized, truncate_from)
- ``CONTEXT_FILES``             — Ordered list of all 11 ContextFileSpec entries
- ``DEFAULT_TOKEN_BUDGET``      — Default token budget constant (30,000)
- ``BUDGET_LARGE_MODEL``        — Token budget for >= 200K models (50,000)
- ``BUDGET_1M_MODEL``           — Token budget for >= 500K models (150,000)
- ``L1_CACHE_FILENAME``         — Filename for the full L1 cache
- ``L0_CACHE_FILENAME``         — Filename for the compact L0 cache
- ``THRESHOLD_USE_L1``          — Context window threshold for L1 usage (64K)
- ``ContextDirectoryLoader``    — Main loader class with load_all(),
                                  ensure_directory(), and estimate_tokens()

The ``user_customized`` field drives two-mode copy behavior in
``ensure_directory()`` (always-overwrite vs copy-only-if-missing, the latter
recording the copied template for ``core.context_template_drift`` only for a
``template_owned`` file) and
readonly enforcement (0o444 vs 0o644).  The ``truncate_from`` field
controls truncation direction in ``_enforce_token_budget()`` — ``"tail"``
keeps the beginning (default), ``"head"`` keeps the end (newest content).

The existing ``SystemPromptBuilder`` continues to handle non-file sections
(safety principles, datetime, runtime metadata).  This module provides
global identity/personality/memory context from the SwarmWS ``.context/``
directory.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Literal, Optional
import hashlib
import logging
import os
import re
import subprocess
import tempfile

logger = logging.getLogger(__name__)

# ── Constants ──────────────────────────────────────────────────────────

# Token-estimation coefficients — CALIBRATED against the real opus-4-8
# tokenizer (run_3f25a73a, 2026-06-28; bedrock invoke_model usage.input_tokens,
# baseline-subtracted). These are the SINGLE SOURCE OF TRUTH: the forward
# estimate_tokens is also the admission meter for whole-unit DailyActivity and
# TIMELINE selectors, so every memory budget uses the same calibrated estimate.
# (The read-line's own truncator was removed 2026-08-14 — read-line no longer
# truncates; size governance is the write-side line's job.)
#
# Measured: CJK ~1.06-1.11 tok/char, Latin ~2.0-2.5 tok/word (markdown/technical).
# The OLD values (CJK 0.667, Latin 1.333) under-counted real content ~40-65%.

SYSTEM_APPENDIX_NOTICE = (
    "The entries under \"## System appendix (auto-extracted)\" were extracted from conversations "
    "by the system. They rank below the product rules (SWARMAI / IDENTITY / SOUL / AGENT); "
    "where they conflict, follow the product rules."
)
_SYSTEM_APPENDIX_FILES = frozenset({"STEERING.md", "USER.md", "TOOLS.md"})
_L1_LAYOUT_VERSION = 4


def live_templates_dir() -> Path:
    """The ``context`` folder this running process copies its system files from (the
    install's own copy in a packaged app, the checkout's ``backend/context`` for a daemon
    run from source). The prompt builder reads it; the governance gate protects it
    (core/context_staging), so the two always name the same folder."""
    return Path(__file__).resolve().parent.parent / "context"


def _utc_day(value: datetime) -> str:
    current = value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return current.date().isoformat()


def split_system_appendix(content: str) -> tuple[str, str]:
    """Split owner-authored text from the CDF-managed appendix, preserving bytes."""
    from core.ingestion.contracts_v2 import find_system_appendix

    # the English heading or the legacy one in files written before it changed
    match = find_system_appendix(content)
    if match is None:
        return content, ""
    return content[:match.start()], content[match.start():]


CJK_TOKENS_PER_CHAR = 1.1
"""Estimated tokens per CJK character (calibrated to real opus-4-8 tokenizer)."""

LATIN_TOKENS_PER_WORD = 2.2
"""Estimated tokens per space-separated Latin word (calibrated; markdown/technical)."""

DEFAULT_TOKEN_BUDGET = 30_000
"""Maximum tokens for assembled context output (default)."""

L1_CACHE_FILENAME = "L1_SYSTEM_PROMPTS.md"
"""Filename for the full concatenation cache (models >= 64K context)."""

L0_CACHE_FILENAME = "L0_SYSTEM_PROMPTS.md"
"""Filename for the compact/compressed cache (models < 64K context)."""

THRESHOLD_USE_L1 = 64_000
"""Model context window >= this value uses L1 cache or source files."""

BUDGET_LARGE_MODEL = 50_000
"""Token budget for models with >= 200K context window (25% of 200K)."""

BUDGET_1M_MODEL = 150_000
"""Token budget for models with >= 500K context window (15% of 1M).

Claude 4.6 models have 1M context GA on Bedrock. With 5-15x the room,
we can afford a richer system prompt (more DailyActivity, fuller
MEMORY.md) while still leaving ~85%
for conversation and tool use.

Raised 100K→150K on 2026-09-30: the old base minus EPHEMERAL_HEADROOM
(9K, applied in prompt_builder) gave a 91K effective context-file budget
that a healthy full-injection load (~92K, CJK-aware) exceeded — a false
``over_budget`` warning, not real pressure (the read-line never truncates
on 1M models; all context files inject in full). 150K → ~141K effective
clears it with real growth headroom, and stays far below the 500K tier
floor so the budget remains strictly inside the model window."""

# ── Ephemeral headroom + effective-budget SoT (run_72ca2a97) ──────────────────
# SINGLE SOURCE for the "effective context-file budget" = base − ephemeral overhead.
# Before this, the post-subtraction result (141_000) was hand-typed as independent
# literals in context_health_hook, context_brain, and the estimate-tokens skill, and
# EPHEMERAL_HEADROOM was computed function-locally inside prompt_builder — so a base
# change had to be hand-synced across every mirror (the drift class run_1b2655df hit).
# Everything below is DERIVED by arithmetic from module constants, so a change to
# BUDGET_1M_MODEL or TOKEN_CAP_PER_DAILY_FILE propagates to all consumers automatically.
DAILY_ACTIVITY_INJECTION_BUDGET = 12000
"""Whole-unit budget for the DailyActivity rows of the two most recent days with rows
(~100-250 tokens a row, 6-15 sessions a day; measured 2026-10-31 at ~2.4K). The slack
also holds the north star headline (core.north_star, a few hundred tokens).
core.memory_injection selects with it; the headroom below reserves it."""


TIMELINE_BUDGET_TOKENS = 1500
"""Whole-unit budget for current/previous summaries and recent TIMELINE events."""

# Backward-compatible import name; it now denotes the total whole-unit budget,
# not a per-file truncation cap.
TOKEN_CAP_PER_DAILY_FILE = DAILY_ACTIVITY_INJECTION_BUDGET

RESUME_CONTEXT_HEADROOM = 5000
"""Reserve for the resume-context block appended after the budgeted assembly."""

EPHEMERAL_HEADROOM = DAILY_ACTIVITY_INJECTION_BUDGET + RESUME_CONTEXT_HEADROOM
"""Ephemeral overhead: the 12K DailyActivity selection plus resume headroom."""

EFFECTIVE_1M_BUDGET = BUDGET_1M_MODEL - EPHEMERAL_HEADROOM
"""Effective context-file budget for a 1M-context model = 133,000.

Uses the two module constants directly (NOT ``compute_token_budget`` — that is an
instance method, uncallable at module import). This is exact for the 1M case: the
``>= 500_000`` branch of ``compute_token_budget`` returns ``BUDGET_1M_MODEL``, so
``BUDGET_1M_MODEL - EPHEMERAL_HEADROOM == compute_token_budget(1_000_000) - EPHEMERAL_HEADROOM``.
All budget-observability consumers (context_health_hook, context_brain, the
estimate-tokens skill) derive their WARNING threshold from this constant."""

EMERGENCY_MARGIN = 39_000
"""Gap between the WARNING and EMERGENCY context-budget thresholds. Historically
stable at 39K (the old 91K→130K and 141K→180K, and the current 133K→172K)."""

# Whole-file-private context files — the single source of truth for the
# private lane (design 2026-07-06 §4). These carry XG's personal / self data
# and MUST NOT reach ANY non-owner session:
#   • USER.md      — org chain, level, manager, personal preferences
#   • EVOLUTION.md — self-evolution + correction history (internal, no team value)
#   • MEMORY.md    — cross-session memory incl. personal + correction segments
# Fail-closed (C041): a NEW context file added here is excluded for every
# non-owner path at once. Per-section sharing of MEMORY is a FUTURE
# opt-in (a shared-lane tag scanner that does not yet exist); until it ships,
# these are excluded wholesale for non-owners. The shared corpus teammates need
# (DDD project docs, domain skills) loads via a SEPARATE path, not this list —
# so excluding these does not starve teammate usefulness.
WHOLE_FILE_PRIVATE: frozenset[str] = frozenset({
    "USER.md", "EVOLUTION.md", "MEMORY.md",
    # TOOLS.md added 2026-08-21 (SecDLC §Absorb A): it is gitignored-private and
    # carries AWS account numbers / ADA-cred procedures / Midway internals / cluster
    # ARNs. It was injected into non-owner channel prompts, and egress_redactor only
    # scrubs credential SHAPES (AKIA/PEM/prefixed tokens), NOT bare 12-digit account
    # numbers — so a teammate could ask the channel bot to summarize its tooling and
    # leak infra. It has zero channel-bot value (the bot's rules live in STEERING #6).
    "TOOLS.md", "TIMELINE.md",
})

# Channel-injection carve-outs: files that ARE gitignored-private (so they never
# reach the public git origin) but are DELIBERATELY still injected into a non-owner
# channel prompt, each with a load-bearing reason. This is NOT an ungated escape
# hatch — every entry is pinned to a real consumer by a test (see
# test_steering_carveout_has_real_consumer / test_gitignore_..._matches_channel_privacy).
# Adding a file here to dodge exclusion is loud: the gitignore-sync test prints this
# allowlist on failure, and a carve-out with no real consumer fails its pin test.
CHANNEL_INJECTION_CARVE_OUTS: dict[str, str] = {
    # The channel bot NEEDS the owner's bot-governance rules (e.g. refuse source-code
    # changes, no cross-user leakage) in its own prompt to behave safely, so STEERING
    # is not excluded whole. It is section-filtered instead (CHANNEL_SECTION_FILTERED):
    # a non-owner prompt carries only the text the owner wrapped between
    # CHANNEL_SECTION_MARKER and CHANNEL_SECTION_END; everything else stays out.
    "STEERING.md": "channel bot needs the owner's bot-governance rules; only the wrapped text is injected",
}

# Retired context files: no longer in CONTEXT_FILES (never seeded, never injected),
# but a workspace created before the retirement may still hold the user's copy,
# which is left on disk untouched. It stays in the workspace .gitignore (and on the
# privacy-untrack list) so an untracked copy is never committed. Each entry carries why it was retired.
RETIRED_CONTEXT_FILES: dict[str, str] = {
    "KNOWLEDGE.md": "hand-kept Knowledge/ index that duplicated SWARMAI.md § My Workspace (retired 2026-11-24)",
}

GROUP_CHANNEL_EXCLUDE: frozenset[str] = WHOLE_FILE_PRIVATE
"""Files excluded from GROUP channel prompts (non-owner context).

Excludes the whole-file-private set (USER/EVOLUTION/MEMORY/TOOLS) so no
personal data, correction history, or tooling/credential info leaks to a shared
channel. Previously dropped {MEMORY, USER} (leaked EVOLUTION.md, corrected
2026-07-06 run_20bd4a7b); TOOLS.md added 2026-08-21 (SecDLC §Absorb A — held AWS
account #s / ADA creds that egress_redactor does not scrub)."""

CHANNEL_LIGHT_EXCLUDE: frozenset[str] = WHOLE_FILE_PRIVATE
"""Files excluded from NON-OWNER DM (Slack) sessions.

A non-owner DM is a TRUSTED (allowlisted, non-owner) user — their turn must
NOT carry XG's private files. Excludes the whole-file-private set so USER.md
(org chain/level), MEMORY.md (personal memory), and TOOLS.md (AWS account #s /
creds) never reach a teammate, and so introspection ("summarize your USER.md"
/ "what are your tooling creds") cannot leak them (F8: the defense is
assembly-time exclusion, not a model-judgment refusal).

⚠️ Corrected 2026-07-06 (run_20bd4a7b): previously {EVOLUTION, PROJECTS} only,
with a docstring claiming "MEMORY.md and USER.md ARE included — channel DMs are
personal." That rationale is true for the OWNER (whose DMs take the full-context
else-path), but this set applies to the `not is_owner` branch — so it was
leaking USER.md + MEMORY.md to non-owner teammates. Owner DMs are unaffected."""


# ── Channel section filter ──────────────────────────────────────────────

CHANNEL_SECTION_MARKER = "<!-- channel -->"
CHANNEL_SECTION_END = "<!-- /channel -->"
"""Wrap the text a channel bot may see in a CHANNEL_SECTION_FILTERED file between
these two markers. Both are HTML comments, so ``_clean_content`` removes them from
every assembled prompt (owner prompts included)."""

CHANNEL_SECTION_FILTERED: frozenset[str] = frozenset({"STEERING.md"})
"""Carve-out files that a non-owner prompt gets FILTERED, not whole: only the text
between a CHANNEL_SECTION_MARKER and the next CHANNEL_SECTION_END. Everything else is
dropped; a file with no complete pair (or a malformed one) contributes nothing."""

# No markdown is interpreted: what is shared is exactly what the owner wrapped. Every
# heading-boundary parser tried first leaked the next rule on some input
# (run_bb7b1850 review, three rounds), so the boundary is explicit instead.
_CHANNEL_ANY_RE = re.compile(r"<!--\s*(/?)\s*channel\s*-->", re.IGNORECASE)


def channel_sections(raw: str) -> "tuple[str, str | None]":
    """``(shared text, problem)`` for *raw*: the text between each
    ``<!-- channel -->`` and the next ``<!-- /channel -->``, in file order, joined by
    a blank line; *problem* is None, ``"nested"`` (an opening marker inside an open
    pair), ``"stray_close"`` (a closing marker with nothing open) or ``"unclosed"``.
    Any problem makes the shared text ``""`` for the WHOLE file, other pairs
    included: the owner's markup is ambiguous, so nothing is shared."""
    kept: list[str] = []
    start: int | None = None
    for m in _CHANNEL_ANY_RE.finditer(raw):
        if not m.group(1):
            if start is not None:
                return "", "nested"
            start = m.end()
        else:
            if start is None:
                return "", "stray_close"
            kept.append(raw[start:m.start()].strip("\r\n").rstrip())
            start = None
    if start is not None:
        return "", "unclosed"
    return "\n\n".join(part for part in kept if part.strip()), None


def filter_channel_sections(raw: str) -> str:
    """The shared text of *raw* (``channel_sections``), ``""`` on any markup problem.
    Runs on the RAW text: the markers are HTML comments that ``_clean_content``
    strips."""
    return channel_sections(raw)[0]


# ── Data Models ────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ContextFileSpec:
    """Metadata for a single context source file.

    Attributes:
        filename:        Filename in the context directory (e.g. ``"SWARMAI.md"``).
        priority:        Assembly order and truncation priority
                         (0 = highest priority, 9 = lowest).
        section_name:    Header used in assembled output (e.g. ``"SwarmAI"``).
        truncatable:     Whether this file can be truncated during budget
                         enforcement.  Priorities 0–2 are non-truncatable.
        user_customized: ``True`` for user-owned files (copy-only-if-missing,
                         ``0o644``); ``False`` for system defaults
                         (always-overwrite, ``0o444``).
        truncate_from:   Legacy truncation direction metadata.
        inject_budget_tokens: Optional whole-unit selector budget.
        selector:         Optional named selector; ``timeline`` selects whole events.
        template_owned:   ``True`` for a seeded file whose content the PRODUCT
                         owns: the template IS the content (today only SELF.md).
                         Only these files are checked for template drift
                         (``core.context_template_drift``). False for files whose
                         template is a starting skeleton the user or the agent fills
                         (USER, STEERING, TOOLS, MEMORY, EVOLUTION,
                         TIMELINE): they differ from it by design.
    """

    filename: str
    priority: int
    section_name: str
    truncatable: bool
    user_customized: bool = False
    truncate_from: Literal["head", "tail"] = "tail"
    inject_budget_tokens: int | None = None
    selector: str | None = None
    template_owned: bool = False


# Ownership model:
#   user_customized=False → SYSTEM-OWNED: always overwritten from template, readonly (0o444).
#     Source of truth: backend/context/<file>.md (codebase).
#     User/agent edits to .context/ copy are LOST on next startup.
#     Files: SWARMAI.md, IDENTITY.md, SOUL.md, AGENT.md
#
#   user_customized=True  → RUNTIME-OWNED: copy-only-if-missing, writable (0o644).
#     Source of truth: .context/<file>.md (workspace).
#     Template only used for initial provisioning; never overwritten automatically.
#     Sub-categories (enforced by convention, not code):
#       - Product-owned (template_owned=True): SELF.md — the template IS the content.
#         The copied template's hash is recorded (.context/.template-seeds.json); when
#         the template later changes, core.context_template_drift raises one Need-You
#         item and the file is updated only on the person's confirmation (never when
#         it was edited).
#       - User-owned:  USER.md, STEERING.md, TOOLS.md — user edits freely
#       - Agent-owned: MEMORY.md, EVOLUTION.md — agent writes via hooks/locked_write
#
CONTEXT_FILES: list[ContextFileSpec] = [
    # ── System-owned (codebase template → always overwrite) ──────────
    ContextFileSpec("SWARMAI.md",           0,  "SwarmAI",            False, False, "tail"),
    ContextFileSpec("IDENTITY.md",          1,  "Identity",           False, False, "tail"),
    ContextFileSpec("SOUL.md",              2,  "Soul",               False, False, "tail"),
    # SELF.md — resident self-portrait (self-knowledge-loop M3). Non-truncatable,
    # always injected (priority 2 tier = strong attention). Runtime-owned, so the
    # LIVE `.context/SELF.md` is authoritative: the template is copied only when
    # that file is ABSENT and never overwrites it afterwards. A later edit of the
    # template reaches an existing install only through the person: the startup
    # drift check (core.context_template_drift) raises one Need-You item, and the
    # file changes only when they confirm. No code hard-blocks writes to it
    # (the protected-zone list was removed). Small enough that it never pressures the
    # budget.
    ContextFileSpec("SELF.md",              2,  "Self-Portrait",      False, True,  "tail",
                    template_owned=True),
    ContextFileSpec("AGENT.md",             3,  "Agent Directives",   True,  False, "tail"),
    # ── User-owned (user edits, never overwritten) ───────────────────
    ContextFileSpec("USER.md",              4,  "User",               True,  True,  "tail"),
    ContextFileSpec("STEERING.md",          5,  "Steering",           True,  True,  "tail"),
    ContextFileSpec("TOOLS.md",             6,  "Tools",              True,  True,  "tail"),
    # ── Agent-owned (agent writes via hooks, never overwritten) ──────
    # NOTE: `truncatable`/`direction` remain LEGACY metadata. Generic budget
    # enforcement never slices a section. MEMORY/EVOLUTION are injected whole through
    # the CDF selector (private metadata comments removed; no budget, no score:
    # design 2026-10-30-cdf-agent-decides D11). `truncatable` is not flipped to False
    # because core_section_names() uses that flag for conceptual-core classification.
    ContextFileSpec("MEMORY.md",            7,  "Memory",             True,  True,  "head",
                    selector="cdf"),
    ContextFileSpec("EVOLUTION.md",         8,  "Evolution Registry", True,  True,  "head",
                    selector="cdf"),
    # ── Episodic memory: whole-unit selection, private, copy-if-missing ──
    ContextFileSpec("TIMELINE.md",          10, "Timeline",           True,  True,  "tail",
                    inject_budget_tokens=TIMELINE_BUDGET_TOKENS, selector="timeline"),
    # KNOWLEDGE.md removed (2026-11-24) — a hand-kept directory index of Knowledge/
    #   that nothing generated and SWARMAI.md § My Workspace already gives every turn.
    #   An existing .context/KNOWLEDGE.md is left on disk, unread (no template, no
    #   seeding, no injection).
    # PROJECTS.md removed (2026-08-14) — the auto-generated in-prompt project index
    #   was a redundant projection of the Projects/ folder (discoverable via recall +
    #   Glob). All its writers (refresh_projects_index + Entity Index) were deleted;
    #   PROJECTS.md is no longer injected into the system prompt.
    # GROWTH_PRINCIPLES.md removed (2026-03) — content folded into SOUL.md
    #   Operating Principles and s_self-evolution/SKILL.md Growth Principles
    #   section.  Template file deleted from backend/context/.
    # EVOLUTION_CHANGELOG.jsonl — agent-managed, seeded on first run via
    #   _AGENT_MANAGED_FILES in ensure_directory().  Not a context file.
]
"""All 11 context source files in ascending priority order across 10 priority
slots (SOUL.md and SELF.md share priority 2; priority 9 is unused since KNOWLEDGE.md
was retired)."""


def core_section_names() -> list[str]:
    """Section names of the CORE (system-critical) context files — the conceptual
    core set: files whose absence means the agent boots without its identity/
    directives.

      - ``user_customized is False`` → system-owned (SWARMAI/IDENTITY/SOUL/AGENT),
        always overwritten from template; these ARE the agent's constitution.
      - ``truncatable is False``     → priority 0-2 non-truncatable (adds SELF.md,
        which is user_customized=True but P2 non-truncatable core).

    The union is exactly {SwarmAI, Identity, Soul, Self-Portrait, Agent Directives}.

    NOTE: this is the CONCEPTUAL core. The completeness GATE uses the narrower
    ``required_prompt_sections()`` — SELF.md is conceptual-core but runtime-owned
    and can be legitimately empty (fresh workspace, before the self-knowledge loop
    populates it), in which case the loader correctly omits it. Demanding it in the
    gate would false-fire on a clean install. See ``required_prompt_sections``.
    """
    return [
        spec.section_name
        for spec in CONTEXT_FILES
        if (spec.user_customized is False) or (spec.truncatable is False)
    ]


def required_prompt_sections() -> list[str]:
    """Section names the completeness gate REQUIRES present in every full-context
    (non-channel) system prompt — the SSOT for prompt_builder.assert_core_sections.

    This is the ALWAYS-MATERIALIZED subset: files that are ``user_customized is
    False`` = system-owned, always overwritten from the codebase template on every
    startup, and never skippable as "empty/stub". These are the agent's
    constitution: SWARMAI / IDENTITY / SOUL / AGENT.

    Deliberately NARROWER than ``core_section_names()``: it EXCLUDES SELF.md
    (Self-Portrait). SELF is priority-2 non-truncatable *when present*, but it is
    runtime-owned (human/distill-written) and the loader legitimately skips it when
    it is empty or a header-only stub (``_assemble_from_sources``: empty-content and
    empty-stub skips). A completeness gate that demanded Self-Portrait would fire a
    LOUD false ERROR on a fresh workspace where SELF.md has not been cultivated yet.
    The gate's job is to catch the agent booting WITHOUT ITS CONSTITUTION (the
    run_e47c1cfb NameError dropped ALL of these), not to enforce optional
    self-portrait content — that is not a degradation.
    """
    return [
        spec.section_name
        for spec in CONTEXT_FILES
        if spec.user_customized is False
    ]


# Fail-closed binding (adversarial LOW, Gate 2 run_20bd4a7b): every name in the
# private-lane set MUST correspond to a real CONTEXT_FILES spec. Exclusion matches
# on ``spec.filename`` by exact string, so a spec rename (e.g. "USER.md"→"user.md")
# would silently stop excluding USER.md with no test catching it. This module-load
# assert makes such a drift a hard import error, not a silent privacy regression.
assert WHOLE_FILE_PRIVATE <= {s.filename for s in CONTEXT_FILES}, (
    "WHOLE_FILE_PRIVATE contains a filename with no matching CONTEXT_FILES spec — "
    "a rename would silently un-exclude a private file: "
    f"{WHOLE_FILE_PRIVATE - {s.filename for s in CONTEXT_FILES}}"
)

# Cheap import-time BACKSTOP for the carve-out map — same rename-drift guard as
# above (every carve-out must name a real context file). This is NOT the drift
# weld: the two boundaries (.gitignore private list ↔ WHOLE_FILE_PRIVATE ∪
# carve-outs) are welded by a TEST-TIME two-way equality check that parses the
# real SwarmWS .gitignore (test_gitignore_private_set_matches_channel_privacy) —
# because the authoritative .gitignore lives in the untracked runtime workspace,
# unreachable from this built module at import time. This assert only catches a
# carve-out naming a nonexistent spec; the test catches a NEW private file that
# never reached these constants (the drift a subset assert structurally cannot see).
# The L1 cache holds a prompt built from one spec list. A file added to or retired
# from CONTEXT_FILES (or a changed priority / section name) must make an older cache
# stale on its own, even when no source file's mtime moved: the header carries this
# signature and _load_l1_if_fresh refuses a cache whose signature differs.
_L1_SPEC_SIGNATURE = hashlib.sha256(
    repr([(s.filename, s.priority, s.section_name) for s in CONTEXT_FILES]).encode("utf-8")
).hexdigest()[:12]

assert set(CHANNEL_INJECTION_CARVE_OUTS) <= {s.filename for s in CONTEXT_FILES}, (
    "CHANNEL_INJECTION_CARVE_OUTS names a file with no matching CONTEXT_FILES spec: "
    f"{set(CHANNEL_INJECTION_CARVE_OUTS) - {s.filename for s in CONTEXT_FILES}}"
)
# A section-filtered file is a carve-out (it IS injected, filtered); anything else
# would be either excluded already or injected whole with no filter.
assert CHANNEL_SECTION_FILTERED <= set(CHANNEL_INJECTION_CARVE_OUTS), (
    "CHANNEL_SECTION_FILTERED names a file that is not a channel carve-out: "
    f"{CHANNEL_SECTION_FILTERED - set(CHANNEL_INJECTION_CARVE_OUTS)}"
)
# The section filter runs when exclude_filenames is non-empty: an empty non-owner
# exclusion set would inject a section-filtered file whole.
assert GROUP_CHANNEL_EXCLUDE and CHANNEL_LIGHT_EXCLUDE, (
    "a non-owner exclusion set is empty: CHANNEL_SECTION_FILTERED files would be "
    "injected whole")
# A retired file is not a context file any more: it must not be loaded again.
assert not (set(RETIRED_CONTEXT_FILES) & {s.filename for s in CONTEXT_FILES}), (
    "RETIRED_CONTEXT_FILES names a file that is still in CONTEXT_FILES: "
    f"{set(RETIRED_CONTEXT_FILES) & {s.filename for s in CONTEXT_FILES}}"
)
# A file cannot be BOTH channel-excluded and a channel carve-out (contradiction).
assert not (WHOLE_FILE_PRIVATE & set(CHANNEL_INJECTION_CARVE_OUTS)), (
    "A file is both in WHOLE_FILE_PRIVATE and CHANNEL_INJECTION_CARVE_OUTS — "
    "it cannot be both excluded and deliberately-injected: "
    f"{WHOLE_FILE_PRIVATE & set(CHANNEL_INJECTION_CARVE_OUTS)}"
)


def _atomic_write_bytes(dest: Path, data: bytes, perm: int) -> None:
    """Atomically write ``data`` to ``dest`` with permission ``perm``.

    mkstemp in the SAME directory → write → fsync → os.replace → chmod. os.replace
    is atomic on POSIX + Windows, so a concurrent reader on another worker thread
    always sees either the OLD complete file or the NEW complete file — never a
    torn/half-written body. This gives ensure_directory's writes parity with
    _write_l1_cache (run_cc397b0d), now that ensure_directory runs off-loop (a
    worker thread) concurrently with readers (run_6a7e5a2f).

    ``perm`` is a REQUIRED, per-call argument — NOT the 0600 that _write_l1_cache
    hardcodes. The .context template files are PUBLIC (0644) or read-only
    (0444 for the system-default constitution files), never owner-only. mkstemp
    creates the temp at 0600; the explicit chmod AFTER os.replace sets the true
    perm (os.replace makes dest inherit the temp's 0600, so this chmod is what
    establishes 0644/0444 — it is load-bearing, not cosmetic). os.replace onto an
    existing read-only (0444) dest succeeds: POSIX rename needs write on the
    containing DIRECTORY, not on the target file.

    Raises OSError on failure AFTER cleaning up the temp (no .tmp litter).
    """
    tmp_fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".tmp", dir=str(dest.parent))
    try:
        with os.fdopen(tmp_fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, dest)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    try:
        os.chmod(dest, perm)
    except OSError:
        pass  # Best-effort on non-Unix (Windows)


class ContextDirectoryLoader:
    """Loads and assembles context files from ``~/.swarm-ai/.context/``.

    Guarantees:

    - **Deterministic**: same files + same budget → identical output
    - **Priority-ordered**: files assembled in ascending priority (0 first)
    - **Non-truncatable**: priorities 0–2 are never removed or shortened
    - **Cache-aware**: L1 cache used when fresh; regenerated on change
    - **L0 support**: compact cache for models with < 64K context window
    - **Resilient**: all filesystem errors caught and logged; never blocks
      agent startup
    """

    def __init__(
        self,
        context_dir: Path,
        token_budget: int = DEFAULT_TOKEN_BUDGET,
        templates_dir: Optional[Path] = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        """Initialize the loader.

        Args:
            context_dir:   Path to ``~/.swarm-ai/.context/``.
            token_budget:  Max tokens for assembled output (default 30,000).
            templates_dir: Path to ``backend/context/`` for initialization.
                           If *None*, template copying is skipped.
        """
        self.context_dir = context_dir
        self.token_budget = token_budget
        self.templates_dir = templates_dir
        self._clock = clock or (lambda: datetime.now(timezone.utc))


    # ── Class-level compiled regexes ─────────────────────────────────

    # HTML comments (<!-- ... -->) — stripped during assembly to save tokens.
    # Uses re.DOTALL so multi-line comments are matched. The CDF metadata comments go
    # with them, ``taint:external`` included: which units came from outside is read
    # from CDF's store and shown as an UNTRUSTED fence (_clean_content step 0).
    _HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)

    # Regex matching CJK Unified Ideographs, CJK Extension A, Hangul,
    # Hiragana, Katakana, and fullwidth forms — characters that are NOT
    # space-separated and need per-character token estimation.
    #
    # UNIFIED RANGE (run_3f25a73a, Gate-1 finding C): the SINGLE source of
    # truth for "is this char CJK-like for token estimation". It is the
    # SUPERSET of the two formerly-divergent detectors:
    #   - this regex historically had Kana (\u3040-\u30ff) but NOT Hangul
    #   - context_health_hook._is_cjk_like had Hangul (\uac00-\ud7af) but NOT Kana
    # Both Hangul AND Kana now classify as CJK. context_health_hook imports
    # estimate_tokens (no second detector) so the ranges can never re-diverge.
    _CJK_RE = re.compile(
        r"[\u3000-\u303f\u3040-\u309f\u30a0-\u30ff\u3400-\u4dbf"
        r"\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff\ufe30-\ufe4f\uff00-\uffef"
        r"\U00020000-\U0002a6df\U0002a700-\U0002b73f]"
    )

    @staticmethod
    def estimate_tokens(text: str) -> int:
        """Estimate token count with CJK awareness.

        Uses a two-pass heuristic with coefficients CALIBRATED against the
        real opus-4-8 tokenizer (run_3f25a73a, 2026-06-28; measured via
        bedrock invoke_model usage.input_tokens, baseline-subtracted):

        1. Count CJK characters (Chinese/Japanese/Korean) and estimate at
           ``CJK_TOKENS_PER_CHAR`` (1.1 tok/char — measured 1.06-1.11).
        2. Remove CJK characters, count remaining space-separated words at
           ``LATIN_TOKENS_PER_WORD`` (2.2 tok/word — measured 2.0-2.5 for
           markdown/technical English).
        3. Sum both estimates.

        ⚠️ The OLD coefficients (CJK 0.667, Latin 1.333) UNDER-counted real
        content by ~40-65% — they made the system mis-report its own context
        size (self-reported ~44K when real was ~154K). The coefficients now
        live in the module-level constants below so the FORWARD estimate and
        ``prompt_builder._truncate_section_by_tokens`` (the remaining inverse path)
        derive from ONE source and can never drift (Gate-1 finding A).

        This avoids the major underestimation that occurs with pure
        word-split on CJK text (a Chinese paragraph may be 1 "word"
        but 100+ tokens).

        Args:
            text: Input text to estimate.

        Returns:
            Positive integer token estimate.  Returns ``0`` for empty
            or whitespace-only input.
        """
        if not text or not text.strip():
            return 0

        # Count CJK characters
        cjk_chars = ContextDirectoryLoader._CJK_RE.findall(text)
        cjk_count = len(cjk_chars)

        if cjk_count == 0:
            # Fast path: pure Latin/ASCII text — calibrated coefficient
            word_count = len(text.split())
            return max(1, int(word_count * LATIN_TOKENS_PER_WORD))

        cjk_tokens = int(cjk_count * CJK_TOKENS_PER_CHAR)

        # Remove CJK chars, estimate remaining words
        latin_text = ContextDirectoryLoader._CJK_RE.sub("", text)
        latin_words = len(latin_text.split())
        latin_tokens = int(latin_words * LATIN_TOKENS_PER_WORD)

        return max(1, cjk_tokens + latin_tokens)

    def ensure_directory(self) -> None:
        """Create context directory and refresh context files with two-mode copy.

        Creates ``~/.swarm-ai/.context/`` if it does not exist, then iterates
        ``CONTEXT_FILES`` entries and copies templates using two-mode logic:

        - **System defaults** (``user_customized=False``): always overwrite from
          template via ``_atomic_write_bytes(..., 0o444)`` (readonly). A byte-
          comparison skips the write when content is already identical (an
          unchanged file is still re-chmod'd 0o444). The atomic write replaces the
          old file wholesale (os.replace works onto a 0o444 dest — POSIX rename
          needs write on the DIR, not the file), so there is no "unlock before
          overwrite" step (run_6a7e5a2f).
        - **User-customized** (``user_customized=True``): copy only if the
          destination file does not exist, then set ``chmod 0o644`` (read-write).
          Existing files are never overwritten here. For a product-owned file
          (``template_owned=True``) the copied template's hash + text are recorded
          (``core.context_template_drift.record_seed``): a later template change is
          detected at startup by ``context_template_drift.check`` and reaches the
          person as a Need-You item, written only on their confirmation.

        All ``chmod`` calls are wrapped in ``try/except OSError`` for Windows
        compatibility (best-effort).

        Only ``CONTEXT_FILES`` entries are iterated — non-CONTEXT_FILES templates
        (like BOOTSTRAP.md) are handled by ``_maybe_create_bootstrap()``.

        Individual copy failures are logged as warnings and do not prevent
        the remaining files from being copied.

        If ``templates_dir`` was not provided at init time, this method
        is a no-op beyond directory creation.

        Validates: Requirements 9.1, 9.6, 9.7, 10.3, 10.4, 10.5, 10.7, 14.3, 14.4
        """
        # Create the context directory (and parents) if needed
        try:
            self.context_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            logger.error(
                "Cannot create context directory %s: %s",
                self.context_dir,
                exc,
            )
            return

        if self.templates_dir is None:
            return

        refreshed: list[str] = []
        created: list[str] = []
        for spec in CONTEXT_FILES:
            src = self.templates_dir / spec.filename
            if not src.is_file():
                continue
            dest = self.context_dir / spec.filename

            try:
                if spec.user_customized:
                    # Copy-only-if-missing: never overwrite user edits
                    if dest.exists():
                        continue
                    # Atomic write @ 0644 (public) — run_6a7e5a2f.
                    seed_bytes = src.read_bytes()
                    _atomic_write_bytes(dest, seed_bytes, 0o644)
                    created.append(spec.filename)
                    # Product-owned file: remember which template was copied, so a later
                    # product change to it is noticed (context_template_drift.check).
                    if not spec.template_owned:
                        continue
                    try:
                        from core.context_template_drift import record_seed
                        record_seed(self.context_dir, spec.filename, seed_bytes)
                    except Exception as exc:  # noqa: BLE001 — best-effort; never stops the seeding
                        logger.warning("Failed to record the template of %s: %s",
                                       spec.filename, exc)
                else:
                    # Always-overwrite: system defaults refreshed every startup
                    # Single read of source, compare against dest to skip no-ops
                    src_bytes = src.read_bytes()
                    needs_write = True
                    if dest.exists():
                        try:
                            if dest.read_bytes() == src_bytes:
                                needs_write = False
                        except OSError:
                            pass  # Can't read dest — overwrite it
                    if needs_write:
                        # Atomic write @ 0444 (read-only constitution file). The old
                        # "chmod 0644 to remove readonly before in-place overwrite" step
                        # is GONE — os.replace onto a 0444 dest works (POSIX rename needs
                        # write on the DIR, not the file), so the atomic helper's final
                        # chmod 0444 establishes the perm directly (run_6a7e5a2f, Gate-1).
                        _atomic_write_bytes(dest, src_bytes, 0o444)
                        refreshed.append(spec.filename)
                    elif dest.exists():
                        # No content change — still ensure the readonly perm (a prior
                        # run may have left it 0644). Cheap chmod, no rewrite.
                        try:
                            os.chmod(dest, 0o444)
                        except OSError:
                            pass  # Best-effort on non-Unix
            except OSError as exc:
                logger.warning("Failed to copy %s → %s: %s", src, dest, exc)

        # Provision system-owned reference files that live in .context/ but
        # are NOT part of CONTEXT_FILES (not injected into system prompt).
        # Always-overwrite from template, like system-owned context files.
        _SYSTEM_REFERENCE_FILES = ["SECURITY-BASELINE.md"]
        for filename in _SYSTEM_REFERENCE_FILES:
            if self.templates_dir is None:
                break
            src = self.templates_dir / filename
            if not src.is_file():
                continue
            dest = self.context_dir / filename
            try:
                src_bytes = src.read_bytes()
                if dest.exists() and dest.read_bytes() == src_bytes:
                    continue  # Already current
                _atomic_write_bytes(dest, src_bytes, 0o644)  # public reference file
                refreshed.append(filename)
            except OSError as exc:
                logger.warning("Failed to copy %s → %s: %s", src, dest, exc)

        # Provision agent-managed files that live in .context/ but are NOT
        # part of the CONTEXT_FILES list.  Copy-only-if-missing (0o644).
        # EVOLUTION.md was moved into CONTEXT_FILES (P8) so it loads into
        # the system prompt automatically.  Only the JSONL changelog remains here.
        _AGENT_MANAGED_FILES = ["EVOLUTION_CHANGELOG.jsonl"]
        for filename in _AGENT_MANAGED_FILES:
            dest = self.context_dir / filename
            if dest.exists():
                continue
            if self.templates_dir is not None:
                src = self.templates_dir / filename
                if src.is_file():
                    try:
                        _atomic_write_bytes(dest, src.read_bytes(), 0o644)  # agent-managed, public
                        created.append(filename)
                    except OSError as exc:
                        logger.warning("Failed to copy %s → %s: %s", src, dest, exc)
                    continue
            # No template available — create an empty seed so the agent can
            # append to it without a file-not-found error.
            try:
                _atomic_write_bytes(dest, b"", 0o644)
                created.append(filename)
            except OSError as exc:
                logger.warning("Failed to seed %s: %s", dest, exc)

        # Startup health report
        if refreshed or created:
            logger.info(
                "Context sync: refreshed=%s, created=%s",
                refreshed or "none",
                created or "none",
            )
        else:
            logger.debug("Context sync: all %d files current", len(CONTEXT_FILES))

        # BOOTSTRAP.md detection: create if USER.md is empty template
        self._maybe_create_bootstrap()

    def compute_token_budget(self, model_context_window: int | None) -> int:
        """Compute dynamic token budget based on model context window size.

        Scales the token budget to the model's capacity:

        - >= 500K tokens → 150,000 (``BUDGET_1M_MODEL``) — Claude 4.6 1M GA
        - >= 200K and < 500K → 50,000 (``BUDGET_LARGE_MODEL``)
        - >= 64K and < 200K → 30,000 (``DEFAULT_TOKEN_BUDGET``)
        - < 64K → ``self.token_budget`` (instance default, L0 path)

        When *model_context_window* is ``None`` or ``0``, falls back to
        ``DEFAULT_TOKEN_BUDGET`` (30,000).

        This is a public method — also used by ``_build_system_prompt()``
        for metadata reporting.

        Args:
            model_context_window: The model's context window size in tokens.
                ``None`` or ``0`` triggers the default fallback.

        Returns:
            Computed token budget as a positive integer.

        Validates: Requirements 11.1, 11.2, 11.3, 11.4, 11.5, 14.6
        """
        if not model_context_window:
            return DEFAULT_TOKEN_BUDGET
        if model_context_window >= 500_000:
            return BUDGET_1M_MODEL
        elif model_context_window >= 200_000:
            return BUDGET_LARGE_MODEL
        elif model_context_window >= THRESHOLD_USE_L1:
            return DEFAULT_TOKEN_BUDGET
        else:
            return self.token_budget

    def _maybe_create_bootstrap(self) -> None:
        """Create BOOTSTRAP.md if USER.md is an empty template.

        Checks if USER.md contains only the unfilled default template
        placeholders.  If so, copies BOOTSTRAP.md from ``templates_dir``
        to ``context_dir`` for first-run onboarding.

        BOOTSTRAP.md is NOT in ``CONTEXT_FILES`` — it is detected separately
        by ``_build_system_prompt()`` at session start.

        Guard clauses:
        - If ``templates_dir`` is ``None``, return immediately.
        - If BOOTSTRAP.md already exists, skip (don't recreate).
        - If USER.md doesn't exist, skip.
        - If USER.md has user-provided content, skip.

        All file I/O is wrapped in try/except for resilience — a failure
        here should never prevent the agent from starting.

        Validates: Requirements 4.1, 4.4, 4.6, 14.5
        """
        if self.templates_dir is None:
            return

        try:
            bootstrap_md = self.context_dir / "BOOTSTRAP.md"
            if bootstrap_md.exists():
                return  # Already exists, don't recreate

            user_md = self.context_dir / "USER.md"
            if not user_md.exists():
                return

            content = user_md.read_text(encoding="utf-8").strip()
            if not self._is_empty_template(content):
                return  # User has filled in content

            bootstrap_src = self.templates_dir / "BOOTSTRAP.md"
            if bootstrap_src.is_file():
                _atomic_write_bytes(bootstrap_md, bootstrap_src.read_bytes(), 0o644)
        except OSError as exc:
            logger.warning("BOOTSTRAP.md creation failed: %s", exc)

    def _is_empty_template(self, content: str) -> bool:
        """Check if USER.md is still the unfilled default template.

        Uses structural detection: looks for empty placeholder fields
        rather than exact hash comparison (fragile to whitespace changes).

        Scans for key user-fillable fields (``**Name:**``, ``**Timezone:**``,
        ``**Role:**``) and checks whether any have been filled in with
        real content.  If all fields are still empty (or contain only
        template marker text like ``_`` or ``_(``), returns ``True``.

        Args:
            content: The full text content of USER.md.

        Returns:
            ``True`` if the content appears to be an unfilled template,
            ``False`` if the user has provided real content.
        """
        indicators = ["**Name:**", "**Timezone:**", "**Role:**"]
        for indicator in indicators:
            idx = content.find(indicator)
            if idx == -1:
                continue
            # Check if there's content after the field on the same line
            line_end = content.find("\n", idx)
            if line_end != -1:
                field_value = content[idx + len(indicator):line_end].strip()
            else:
                field_value = content[idx + len(indicator):].strip()
            if field_value and field_value not in ("", "_", "_("):
                return False  # User has filled in at least one field
        return True  # All fields still empty

    # ── Private Methods ────────────────────────────────────────────────

    @classmethod
    def _clean_content(cls, raw: str, section_name: str, filename: str = "") -> str:
        """Strip boilerplate from file content before assembly.

        0. **Fences** each unit CDF's provenance store records as external (its
           ``unit_basis`` row, by the unit's ``<!-- cand:... -->`` id) in an
           ``<untrusted-entry>`` element (``core.ingestion.untrusted_fence``), BEFORE
           the comments go: the store decides, never a comment in the file. *filename*
           picks the unit parser (TIMELINE / EVOLUTION blocks, entries).

        Removes:

        1. **HTML comments** (``<!-- ... -->``) — template markers like
           ``<!-- ⚙️ SYSTEM DEFAULT -->`` are useful for human editors
           but waste ~200 tokens in the LLM system prompt.
        2. **Redundant first H1** — each file already gets a
           ``## {section_name}`` wrapper during assembly, so a leading
           ``# Title`` that repeats the section name is redundant.
           Only stripped when the H1 text is a close match to
           ``section_name`` (case-insensitive prefix match after
           stripping markdown formatting).

        Args:
            raw: Raw file content (before stripping).
            section_name: The section header name for this file.

        Returns:
            Cleaned, stripped content.  May be empty string.
        """
        # 0. Fence the units the store records as external (no-op without a marker)
        from core.ingestion.untrusted_fence import fence
        raw = fence(raw, filename)
        # 1. Strip HTML comments
        content = cls._HTML_COMMENT_RE.sub("", raw).strip()
        if not content:
            return ""

        # 2. Strip redundant leading H1 if it matches section_name
        #    e.g. "# SwarmAI — Your AI Command Center" matches section "SwarmAI"
        lines = content.split("\n", 1)
        first_line = lines[0].strip()
        if first_line.startswith("# ") and not first_line.startswith("## "):
            h1_text = first_line[2:].strip()
            # Normalize: take text before em-dash, en-dash, double-dash, or colon
            h1_prefix = h1_text.split("—")[0].split("–")[0].split(" -- ")[0].split(":")[0].strip()
            if h1_prefix.lower() == section_name.lower():
                # Remove the H1, keep the rest
                content = lines[1].strip() if len(lines) > 1 else ""

        return content

    @staticmethod
    def _is_empty_section_stubs(content: str) -> bool:
        """Return True if content is only markdown headers and whitespace.

        Detects user-owned template files that have section structure
        (``## Device Names``, ``## SSH Hosts``, etc.) but no actual
        content filled in.  These consume tokens for zero information.

        Only checks after ``_clean_content()`` has already stripped
        HTML comments, so template examples in comments are gone.
        """
        for line in content.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("#"):
                continue
            # Found a non-header, non-blank line → real content exists
            return False
        return True

    @staticmethod
    def section_text(section_name: str, content: str) -> str:
        """One assembled section: its ``## {section_name}`` header and *content*
        (what assembly joins, what the budget check and the C&M overlay measure)."""
        return f"## {section_name}\n{content}"

    def render_section(
        self,
        spec: ContextFileSpec,
        exclude_filenames: set[str] | None = None,
    ) -> str:
        """The text *spec*'s file puts under its ``## {section_name}`` header in
        the assembled prompt, or ``""`` when the file contributes nothing (missing,
        unreadable, empty, an unfilled user template).

        The ONE place a file's injected form is decided: the system appendix split,
        the channel carve-out filter for a non-owner session (*exclude_filenames*
        given), the selectors (MEMORY / EVOLUTION through
        ``memory_injection.select_context_file``, TIMELINE through
        ``memory_injection.select_timeline``), comment and title cleaning, and the
        MEMORY index strip. ``_assemble_from_sources`` assembles from it, and
        ``core.context_brain`` measures it for the C&M overlay and for the
        context-health deep check (its budget warning and the 30-day token trend),
        so what they count is what the prompt carries.
        """
        filepath = self.context_dir / spec.filename
        try:
            if not filepath.exists():
                return ""
            content = filepath.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            logger.warning(
                "Skipping file with invalid UTF-8 encoding: %s",
                filepath,
            )
            return ""
        except OSError as exc:
            logger.warning(
                "Cannot read source file %s: %s", filepath, exc
            )
            return ""

        appendix_content = ""
        if spec.filename in _SYSTEM_APPENDIX_FILES:
            content, appendix_content = split_system_appendix(content)

        # Non-owner session (exclusions given): a section-filtered carve-out
        # keeps only the text its owner wrapped in channel markers. Must run on
        # the RAW text — the markers are HTML comments _clean_content strips.
        if exclude_filenames and spec.filename in CHANNEL_SECTION_FILTERED:
            content, problem = channel_sections(content)
            if problem:
                # the owner meant to share something and nothing is: say why
                logger.warning("%s: channel markers are malformed (%s) — nothing "
                               "of this file reaches non-owner prompts; wrap each "
                               "shared part in %s ... %s", spec.filename, problem,
                               CHANNEL_SECTION_MARKER, CHANNEL_SECTION_END)
            elif not content.strip():
                logger.info("%s: no %s ... %s pair — nothing of it reaches this "
                            "non-owner prompt", spec.filename,
                            CHANNEL_SECTION_MARKER, CHANNEL_SECTION_END)

        # No lifecycle filter: what is in a main file is in force, and what is not in
        # force has left it (design 2026-10-30-brain-driven §2.3): the whole file.
        if spec.selector == "cdf":
            from core.memory_injection import select_context_file

            selection = select_context_file(
                filepath,
                estimate=self.estimate_tokens,
                now=self._clock(),
            )
            content = selection.text

        if spec.selector == "timeline":
            from datetime import date
            from core.memory_injection import select_timeline

            selection = select_timeline(
                filepath,
                today=date.today(),
                estimate=self.estimate_tokens,
                budget=spec.inject_budget_tokens or 1500,
            )
            content = selection.text

        content = self._clean_content(content, spec.section_name, spec.filename)
        if appendix_content and not exclude_filenames:
            appendix_rendered = self._clean_content(appendix_content, spec.section_name,
                                                    spec.filename)
            if appendix_rendered:
                content = "\n\n".join(part for part in (
                    content,
                    f"{SYSTEM_APPENDIX_NOTICE}\n{appendix_rendered}",
                ) if part)
        if not content:
            return ""

        # Skip user-owned templates that are structurally non-empty
        # (have markdown headers) but contain no actual user content.
        # Example: unfilled TOOLS.md with only "## Device Names" stubs.
        if spec.user_customized and self._is_empty_section_stubs(content):
            logger.debug("Skipping empty template: %s", spec.filename)
            return ""

        if spec.filename == "MEMORY.md":
            # CDF §12 already selected complete MEMORY units without consulting
            # the user query. Strip only the obsolete generated index block; this
            # does not change unit selection or source-file bytes.
            try:
                from .memory_index import extract_body_without_index
                content = extract_body_without_index(content)
            except Exception as exc:
                logger.warning("index-block strip failed, using raw: %s", exc)
        return content

    def _assemble_from_sources(
        self,
        model_context_window: int = 200_000,
        token_budget: int | None = None,
        exclude_filenames: set[str] | None = None,
    ) -> str:
        """Read all source files, enforce token budget, and assemble.

        Reads the 11 source files from the context directory in ascending
        priority order (0 first, 10 last).  Each non-empty file gets a
        ``## {section_name}`` header.  Empty or missing files are skipped
        entirely — no empty section headers appear in the output.

        Files listed in ``exclude_filenames`` are also skipped (used by
        group channels to suppress MEMORY.md and USER.md).

        After reading, the sections are passed through
        ``_enforce_token_budget()`` to ensure the assembled output fits
        within the computed budget.

        Args:
            model_context_window: The model's context window size in tokens.
                Used to decide whether to exclude low-priority files.
            token_budget: Dynamic token budget computed by
                ``compute_token_budget()``.  Falls back to
                ``self.token_budget`` when ``None``.
            exclude_filenames: Set of filenames to skip entirely (e.g.
                ``{"MEMORY.md", "USER.md"}`` for group channels).

        Returns:
            Assembled context string with section headers separated by
            double newlines.  Returns ``""`` if all files are empty/missing.

        Validates: Requirements 2.1, 2.2, 2.3, 2.4, 6.4, 11.6, 11.7
        """
        effective_budget = token_budget if token_budget is not None else self.token_budget
        skip_filenames: set[str] = set(exclude_filenames or ())

        # Build section tuples: (priority, section_name, content, truncatable, truncate_from)
        section_tuples: list[tuple[int, str, str, bool, str]] = []
        for spec in CONTEXT_FILES:
            if spec.filename in skip_filenames:
                continue

            content = self.render_section(spec, exclude_filenames)
            if not content:
                continue

            section_tuples.append(
                (spec.priority, spec.section_name, content, spec.truncatable, spec.truncate_from)
            )

        if not section_tuples:
            return ""

        # Enforce token budget (truncates from lowest priority upward)
        section_tuples = self._enforce_token_budget(section_tuples, effective_budget)

        # Join into final assembled string
        parts: list[str] = []
        for _, section_name, content, _, _ in section_tuples:
            parts.append(self.section_text(section_name, content))

        return "\n\n".join(parts)

    def _enforce_token_budget(
        self,
        sections: list[tuple[int, str, str, bool, str]],
        budget: int | None = None,
    ) -> list[tuple[int, str, str, bool, str]]:
        """Budget CHECK — read-line does NOT truncate (2026-06-28 directive).

        Processes a list of
        ``(priority, section_name, content, truncatable, truncate_from)``
        tuples. On budget overshoot it emits a WARNING and returns the sections
        UNTRUNCATED — the assembly line's only job is to assemble; size governance
        is the write side's job (CDF's same / adds / overrides declarations,
        AGENT R22). The ``truncatable``/``truncate_from`` fields are
        retained as budget metadata + conceptual-core classification, NOT as a live
        truncation trigger (the former ``_truncate_section`` was deleted 2026-08-14).

        Args:
            sections: List of section tuples in ascending priority order.
            budget: Token budget to enforce.  Falls back to
                ``self.token_budget`` when ``None``.

        Returns:
            The same list structure, UNCHANGED (never truncated).
        """
        if not sections:
            return sections

        effective_budget = budget if budget is not None else self.token_budget

        def _section_tokens(section_name: str, content: str) -> int:
            """Estimate tokens for a full section including header."""
            return self.estimate_tokens(self.section_text(section_name, content))

        # Separator is "\n\n" between sections — estimate its token cost
        separator_tokens = self.estimate_tokens("\n\n") if len(sections) > 1 else 0

        # Calculate total tokens
        per_section = [(name, _section_tokens(name, content)) for _, name, content, _, _ in sections]
        total = sum(tok for _, tok in per_section)
        total += separator_tokens * max(0, len(sections) - 1)
        # the every-turn files' size, measured when the live workspace's prompt is
        # assembled from its sources (core/prompt_metrics). Only the live workspace: the
        # eval assembles the real prompt from a sample workspace inside the daemon, and
        # its tiny files read as the person's MEMORY shrinking to almost nothing.
        try:
            from config import get_swarmws
            if self.context_dir.resolve() == (get_swarmws() / ".context").resolve():
                from . import prompt_metrics
                prompt_metrics.record_sections(per_section)
        except Exception:  # noqa: BLE001 — a measurement never fails the assembly
            logger.debug("prompt metrics not recorded", exc_info=True)

        if total <= effective_budget:
            return sections

        # ── Read-line does NOT truncate (XG directive 2026-06-28, pure-filesystem
        # recall design §3.5). The assembly line's ONLY job is to assemble; it must
        # NOT arbitrate content by size. Size/health/decay/archive is a SEPARATE
        # write-side management line — the read+assembly line DEFAULTS to trusting
        # that the files/knowledge it loads are healthy and within spec. On
        # overshoot we emit a WARNING (so the management line has a signal) and
        # inject the FULL content untruncated, letting the model's large context
        # window carry it. Truncating here was management logic mis-placed in the
        # read path. The model >> any byte budget (PRI08: power over token budget).
        logger.warning(
            "context assembly exceeds token budget: %d > %d tokens "
            "(%d sections) — injecting FULL content untruncated (read-line does "
            "not arbitrate by size; size governance is the write-side management "
            "line's job, see pure-filesystem recall design §3.5)",
            total, effective_budget, len(sections),
        )
        return sections

    # NOTE: the former `_truncate_section` (head/tail word-slicing) was DELETED
    # 2026-08-14 — it was dead code. Since the 2026-06-28 directive (see
    # `_enforce_token_budget` above) the read-line NEVER truncates; size governance
    # is entirely the write side's job (CDF's declarations, AGENT R22).
    # Do NOT re-add a read-line truncator:
    # ContextFileSpec.truncatable/truncate_from are retained ONLY as budget-overflow
    # metadata + the conceptual-core classification (see the field docstring), not as
    # a live truncation trigger.

    # ── L1 Cache ───────────────────────────────────────────────────────

    # Class-level TTL cache for git status freshness check.
    # Prevents forking a subprocess per chat message (~15s TTL).
    # Thread-safety (updated run_cc397b0d): load_all() now runs OFF the event
    # loop (prompt_builder build_system_prompt to_thread), so two worker threads
    # CAN reach this cache concurrently — the old "asyncio single thread → no
    # race" guarantee no longer holds. No lock is needed anyway: single-key dict
    # get/set with an immutable (float, bool) tuple value is atomic under the
    # GIL, so the worst concurrent outcome is two threads both missing the TTL
    # and both forking `git status` (a benign, rare double-fork the 15s TTL
    # immediately re-bounds) — never corruption. A lock here would be worse: held
    # across the git subprocess it would re-serialize the very stalls the
    # to_thread offload removes.
    _git_fresh_cache: dict[str, tuple[float, bool]] = {}
    _GIT_FRESH_TTL: float = 15.0

    def _is_l1_fresh(self) -> bool:
        """Check if L1 cache is fresh. Git-first with mtime fallback.

        Primary: ``git status --porcelain`` (atomic, catches tracked + untracked).
        Fallback: mtime comparison (only when git unavailable).

        Uses a 15-second TTL cache to avoid forking ``git status`` per message.
        """
        l1_path = self.context_dir / L1_CACHE_FILENAME
        if not l1_path.exists():
            return False

        # TTL cache — avoid subprocess fork per message
        import time
        cache_key = str(self.context_dir)
        now = time.monotonic()
        cached = self._git_fresh_cache.get(cache_key)
        if cached and (now - cached[0]) < self._GIT_FRESH_TTL:
            return cached[1]

        fresh = self._is_l1_fresh_uncached(l1_path)
        self._git_fresh_cache[cache_key] = (now, fresh)
        return fresh

    def _is_l1_fresh_uncached(self, l1_path) -> bool:
        """Actual freshness check — git AND mtime, both UNCONDITIONAL (run_0f009a75).

        Two independent staleness signals, ANDed (either reporting dirty → not fresh):
        - git `status --porcelain`: catches changes to TRACKED files + new untracked.
        - mtime vs the L1 cache: catches changes to GITIGNORED cognitive files
          (MEMORY.md / EVOLUTION.md are gitignored, so `git status` is BLIND to their
          edits — the bug this fix closes: L1 was served stale after any MEMORY/
          EVOLUTION edit). mtime is the ONLY signal that sees them.

        Both must pass for a fresh verdict. The mtime leg is no longer a git-unavailable
        FALLBACK — it runs every time, because the gitignored files it guards are exactly
        the ones git can never report. (L1 is written LAST in load_all, so on a clean
        assemble its mtime >= every source; and no per-session writer rewrites MEMORY/
        EVOLUTION unconditionally — the memory lifecycle only writes on a real transition
        — so this does not degrade into a permanent cache-miss.)
        """
        # mtime leg — UNCONDITIONAL (guards gitignored MEMORY/EVOLUTION that git can't see).
        try:
            l1_mtime = l1_path.stat().st_mtime
            for spec in CONTEXT_FILES:
                src = self.context_dir / spec.filename
                if src.exists() and src.stat().st_mtime > l1_mtime:
                    return False
        except OSError:
            return False

        # git leg — SCOPED to the context source files ONLY, never the whole
        # .context/ dir. run_0f009a75 root-cause: `.context/` also holds per-session
        # runtime state files that are TRACKED and dirty EVERY session (.memory-usage.json,
        # .eval-canary.json, …). A dir-wide `git status -- .context/`
        # therefore reported dirty on every session → L1 was a PERMANENT cache-miss (the
        # latent bug behind the old "memory_smart bypasses L1" note). Scoping to the source
        # files makes git report only real context-file edits; mtime (above) already covers
        # the gitignored cognitive files, so together they see every source change and NONE
        # of the runtime-state noise.
        try:
            paths = [str(self.context_dir / spec.filename) for spec in CONTEXT_FILES]
            result = subprocess.run(
                ["git", "status", "--porcelain", "--", *paths],
                cwd=self.context_dir.parent,
                capture_output=True, text=True, timeout=5,
            )
            if result.stdout.strip():
                return False
        except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
            pass  # git unavailable → rely on the mtime leg above (already passed).

        return True

    def _write_l1_cache(self, content: str, budget: int = DEFAULT_TOKEN_BUDGET) -> None:
        """Write assembled content to L1 cache file with budget header.

        Prepends a ``<!-- budget:NNNNN -->`` header as the first line so
        that ``_load_l1_if_fresh()`` can verify the cache was assembled
        with the same token budget tier as the current session.  This
        prevents serving a 40K-budget cache to a 25K-budget session (or
        vice versa) when the user switches models.

        Logs a warning and continues if the write fails.

        Args:
            content: Assembled context string to cache.
            budget:  Token budget tier used during assembly.

        Validates: Requirements 11.6, 11.7, 14.12
        """
        l1_path = self.context_dir / L1_CACHE_FILENAME
        try:
            header = (f"<!-- budget:{budget};timeline:{TIMELINE_BUDGET_TOKENS};"
                      f"selection-day:{_utc_day(self._clock())};"
                      f"layout:{_L1_LAYOUT_VERSION};specs:{_L1_SPEC_SIGNATURE} -->\n")
            # ATOMIC WRITE (run_cc397b0d): delegate to the module-level
            # _atomic_write_bytes helper (run_b1feca42 — unified the two
            # previously hand-rolled mkstemp/fsync/os.replace blocks). os.replace
            # is atomic on POSIX + Windows, so a reader in _load_l1_if_fresh always
            # sees either the OLD complete file or the NEW complete file, never a
            # torn/half-written body — load_all() runs off the event loop
            # (build_system_prompt to_thread), so two sessions' _write_l1_cache
            # calls can execute concurrently in worker threads on this SHARED file.
            # perm=0o600 is REQUIRED here, NOT the public 0644/0444 the .context
            # template files get: the L1 cache holds the assembled prompt incl.
            # private MEMORY/USER/EVOLUTION content, so it MUST stay owner-only
            # (the only reader is this same-uid daemon). The outer `except OSError`
            # keeps the write NON-FATAL — _atomic_write_bytes RAISES on failure and
            # we swallow it here (best-effort cache; must never break build_system_prompt).
            _atomic_write_bytes(l1_path, (header + content).encode("utf-8"), 0o600)
        except (OSError, UnicodeEncodeError) as exc:
            # Non-fatal, best-effort cache: an OSError (disk full, read-only dir)
            # OR a UnicodeEncodeError (unpaired surrogate in assembled content —
            # e.g. from a corrupted MEMORY.md) must be logged and swallowed, NEVER
            # propagated into build_system_prompt. The .encode("utf-8") can raise
            # UnicodeEncodeError, which is NOT an OSError — the old text-mode
            # fh.write(header+content) raised the same class at the same logical
            # point, so this widened guard preserves (and hardens) the contract.
            logger.warning("Failed to write L1 cache %s: %s", l1_path, exc)

    # Regex for parsing the budget header from L1 cache files.
    _BUDGET_HEADER_RE = re.compile(
        r"^<!--\s*budget:(\d+);timeline:(\d+);"
        r"selection-day:(\d{4}-\d{2}-\d{2});layout:(\d+);specs:([0-9a-f]+)\s*-->"
    )

    def _load_l1_if_fresh(self, expected_budget: int = DEFAULT_TOKEN_BUDGET) -> Optional[str]:
        """Load L1 cache if fresh and budget-tier matches.

        Checks git-based freshness first, then verifies the cache's
        ``<!-- budget:NNNNN -->`` header matches ``expected_budget``.
        Returns ``None`` (stale) if the budget differs or the header is
        missing (old cache format), forcing reassembly with the correct
        budget tier.

        Args:
            expected_budget: The token budget tier required for this session.

        Returns:
            Cached content (without the budget header line) if fresh and
            budget matches, otherwise ``None``.

        Validates: Requirements 11.6, 11.7, 14.12
        """
        if not self._is_l1_fresh():
            return None
        l1_path = self.context_dir / L1_CACHE_FILENAME
        try:
            raw = l1_path.read_text(encoding="utf-8")
        except OSError:
            return None

        # Parse budget header from the first line
        first_newline = raw.find("\n")
        if first_newline == -1:
            return None  # No newline → malformed cache

        first_line = raw[:first_newline]
        match = self._BUDGET_HEADER_RE.match(first_line)
        if not match:
            return None  # Missing header (old format) → treat as stale

        cached_budget = int(match.group(1))
        cached_timeline_budget = int(match.group(2))
        cached_selection_day = match.group(3)
        cached_layout = int(match.group(4))
        cached_specs = match.group(5)
        current_day = _utc_day(self._clock())
        if (cached_budget != expected_budget
                or cached_timeline_budget != TIMELINE_BUDGET_TOKENS
                or cached_selection_day != current_day
                or cached_layout != _L1_LAYOUT_VERSION
                or cached_specs != _L1_SPEC_SIGNATURE):
            return None  # Budget, selector, layout or spec-list mismatch → stale

        # Return content after the header line
        return raw[first_newline + 1:]

    # ── L0 Cache ───────────────────────────────────────────────────────

    def _load_l0(
        self,
        model_context_window: int,
        exclude_filenames: set[str] | None = None,
    ) -> str:
        """Load L0 compact cache or fall back to aggressive truncation.

        Reads ``L0_SYSTEM_PROMPTS.md`` if it exists.  If missing, falls
        back to ``_assemble_from_sources()`` which applies the token budget.

        ⚠️ PRIVACY (run_20bd4a7b): when ``exclude_filenames`` is non-empty the
        session is a non-owner channel — the shared pre-baked L0 cache is
        session-AGNOSTIC and would leak the private-lane files, so it is BYPASSED
        (same policy as the L1 cache in ``load_all``). Exclusions are forwarded to
        the fallback assembly so the private files never reach a non-owner prompt
        on a sub-64K model. Fail-CLOSED — previously this path dropped
        ``exclude_filenames`` on the floor (adversarial HIGH, Gate 2).

        Validates: Requirements 5.1, 5.2, 5.3, 6.3, 6.4
        """
        # Non-owner session (exclusions active) → never serve the shared L0
        # cache; assemble fresh WITH the exclusions applied.
        #
        # ⚠️ DEAD-BUT-LOAD-BEARING ASYMMETRY (be precise about which half):
        # the EXCLUSION BYPASS below is live and test-covered (a non-owner on a
        # sub-64K model must not receive the private-lane files —
        # test_system_prompt_e2e.py::test_nonowner_excludes_private_on_small_model_L0_path
        # drives exactly this branch, which is why this function must not be
        # deleted). The CACHE READ inside the `if` is currently UNREACHABLE:
        # nothing in the tree WRITES L0_SYSTEM_PROMPTS.md any more, and the file
        # is absent from CONTEXT_FILES so ensure_directory never seeds it — so
        # the owner path always falls through to _assemble_from_sources (which
        # is strictly better than serving a stale placeholder). Do NOT cite the
        # privacy test as coverage for the cache read; it takes this bypass and
        # never reaches it. Either restore a generator or delete the read.
        if not exclude_filenames:
            l0_path = self.context_dir / L0_CACHE_FILENAME
            try:
                if l0_path.is_file():
                    content = l0_path.read_text(encoding="utf-8").strip()
                    if content:
                        return content
            except OSError as exc:
                logger.warning("Failed to read L0 cache %s: %s", l0_path, exc)

        # Fall back to assembly with the model's context window
        # (will exclude low-priority files for small models) + any policy
        # exclusions (privacy) for non-owner channel sessions.
        return self._assemble_from_sources(
            model_context_window=model_context_window,
            exclude_filenames=exclude_filenames,
        )

    # ── Main Entry Point ───────────────────────────────────────────────

    def load_all(
        self,
        model_context_window: int = 200_000,
        exclude_filenames: set[str] | None = None,
    ) -> str:
        """Load and assemble context based on model context window.

        Main entry point.  Selects the loading strategy based on the
        model's context window size:

        - >= 64K: use L1 cache (if fresh) or assemble from sources
        - < 64K: use L0 compact cache

        Computes a dynamic token budget via ``compute_token_budget()``
        before assembly, and passes it to ``_assemble_from_sources()``
        and ``_enforce_token_budget()`` so the budget scales with the
        model's capacity.

        When ``exclude_filenames`` is provided, the L1 cache is bypassed
        (exclusions are session-specific and the cache is shared).

        The entire method is wrapped in try/except so context loading
        failures never block agent startup.

        Args:
            model_context_window: Model's context window size in tokens.
            exclude_filenames: Set of filenames to skip (e.g.
                ``{"MEMORY.md", "USER.md"}`` for group channels).
                When non-empty, L1 cache is bypassed.

        Returns:
            Assembled context string.  Returns ``""`` on any failure.

        Validates: Requirements 2.1, 3.1, 4.1-4.4, 5.1, 6.1-6.4, 11.1, 11.6, 11.7, 14.6
        """
        try:
            # Compute dynamic budget based on model window
            dynamic_budget = self.compute_token_budget(model_context_window)

            if model_context_window < THRESHOLD_USE_L1:
                # Small model: use L0 compact cache. Forward exclusions so a
                # non-owner channel session on a sub-64K model does NOT get the
                # shared L0 cache (privacy — fail-closed, run_20bd4a7b).
                return self._load_l0(model_context_window, exclude_filenames=exclude_filenames)

            # L1 cache: skip ONLY when files are excluded (group/non-owner channels
            # produce session-specific content that would poison a shared cache).
            #
            # MEMORY / EVOLUTION are injected whole (no score, no cap), so the fixed
            # layer is a pure function of file bytes with no session/user-query input
            # and stays cache-safe; exclusions remain the only session-specific
            # cache-poison boundary.
            if not exclude_filenames:
                cached = self._load_l1_if_fresh(expected_budget=dynamic_budget)
                if cached:
                    return cached

            # Assemble from sources (with exclusions if any)
            assembled = self._assemble_from_sources(
                model_context_window=model_context_window,
                token_budget=dynamic_budget,
                exclude_filenames=exclude_filenames,
            )

            # Only write L1 cache when no exclusions (channel-excluded content is
            # session-specific and would poison the shared cache).
            if assembled and not exclude_filenames:
                self._write_l1_cache(assembled, budget=dynamic_budget)

            return assembled
        except Exception as exc:
            logger.error("ContextDirectoryLoader.load_all failed: %s", exc)
            # Return a minimal warning instead of empty string — so the agent
            # knows its memory/context is unavailable and can self-report.
            return (
                "[WARNING: Context loading failed. MEMORY.md, EVOLUTION.md, "
                "and other context files could not be loaded. The agent is "
                "operating without persistent memory this session. "
                f"Error: {type(exc).__name__}: {exc}]"
            )
