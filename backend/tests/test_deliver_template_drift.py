"""Drift-detection tests for the review prompt templates: the scope-budget contract
has one authority (no path-referenced template restates it), and the skill text
carries no volatile measured values. (The adversarial-classifier contract this file
first pinned went away with the adversarial commit gate, design
2026-10-24-swarmai-usable-by-anyone; the numeric-cap check of the gate prompts went
with spawn_budget.py, cleanup 2026-12-16 D1-10.)
"""
import re
from pathlib import Path

# ---------------------------------------------------------------------------
# Scope-budget contract — ONE authority, not one copy per template
# ---------------------------------------------------------------------------
# WHY a budget at all: an unbounded task framing ("prove no problem exists")
# has no termination condition, so the sub-agent searches until it gives up.
# Bounding SCOPE terminates by construction; bounding the CLOCK would truncate
# a live review that is still finding real issues (STEERING #2).
#
# WHY the authority is the CALLER side: review/adversarial spawn prompts are
# written by the orchestrator at spawn time, not copied from these template
# files — so the constraint has to live where the ORCHESTRATOR reads it. An
# earlier version of this module asserted the marker in each of a hardcoded
# 7-file list, which turned the duplication into a contract: consolidating to a
# single authority went RED until this test was retargeted. Guard the authority
# and the per-spawn parameters, never the number of copies.
_SKILL_ROOT = Path(__file__).resolve().parents[1] / "skills" / "s_autonomous-pipeline"

# Files that are referenced by PATH only (never pasted). They must not carry a
# second, differently-worded copy of the contract.
#
# R1 Expert Library migration: the 12 code experts moved out of
# `s_autonomous-pipeline/{stages/specialists,review-agents}/` into the top-level
# `backend/experts/code/` asset, and `security-safety.md` merged INTO `security.md`.
# So these path-referenced templates now live under _EXPERTS_ROOT, and the
# security-safety entry is gone (its content is union-merged into security.md,
# which is NOT a contract-restating template and need not be listed).
_EXPERTS_ROOT = Path(__file__).resolve().parents[1] / "experts"

_PATH_REFERENCED_TEMPLATES = (
    _EXPERTS_ROOT / "code" / "security.md",
    _EXPERTS_ROOT / "code" / "ux.md",
)




def test_contract_is_not_restated_in_path_referenced_templates():
    """No second, differently-worded copy of the contract (single authority)."""
    duplicated = [
        str(p.relative_to(_EXPERTS_ROOT))
        for p in _PATH_REFERENCED_TEMPLATES
        if "authorize skipping" in p.read_text()
        or "never the checklist" in p.read_text()
    ]
    assert not duplicated, (
        f"{duplicated} restate the bounded-spawn contract. These files are "
        "referenced by path and are not pasted into spawn prompts, so a copy here "
        "adds no constraint and guarantees two-source drift (already caught once). "
        "Point at the caller-side rule in INSTRUCTIONS.md instead."
    )


def test_no_volatile_measured_values_in_skill_text():
    """Product text must not embed values that expire (a model name, a corpus
    size, a run id, a percentage delta). Store the durable claim; the numbers
    belong in the pipeline run record, which is dated and reproducible."""
    banned = re.compile(
        r"\b(?:sonnet|opus|haiku|fable)-[\d.-]+\b"      # model names with a version
        r"|\bclaude-(?:opus|sonnet|haiku)-\d"
        r"|\b5537\b|\b27\.8h\b|\b10\.8%|\+0\.07",
        re.I,
    )
    offenders: list[str] = []
    # R1 Expert Library migration: the experts moved OUT of _SKILL_ROOT into
    # backend/experts/, so a sweep of _SKILL_ROOT alone would silently STOP covering
    # them (THINK falsified the "repoint-only" assumption). Scan BOTH trees so the
    # moved experts keep the volatile-value guard.
    scan_roots = [_SKILL_ROOT, _EXPERTS_ROOT]
    for root in scan_roots:
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.md")):
            for i, line in enumerate(path.read_text().splitlines(), 1):
                if banned.search(line):
                    offenders.append(f"{path.relative_to(root)}:{i}: {line.strip()[:70]}")
    assert not offenders, (
        "skill text embeds values that will expire:\n  " + "\n  ".join(offenders) +
        "\nReplace each with a claim that stays true across a model or corpus "
        "change; keep the measurement in the run record."
    )
