"""The shapes CDF's stored decisions keep, and the DDD routing matrix.

- ``UnitDecision`` (with ``Card0Answer`` and ``Destination``): what pipeline_v2 decides
  for a unit and the worker stores. Decisions stored by the retired v1 cards (2026-10-29)
  also carry card answers (card1, card2, card3, card3b, ...); readers take them from the
  stored JSON as plain keys (writer._decision_value), never through these models.
- ``DDD_MATRIX`` / ``validate_ddd_matrix``: which project document and section a project
  unit of a topic and type goes to (contracts_v2.route_unit).
- The version strings a model call records (llm.BedrockJudge.version_vector).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from core.ddd_entry_lifecycle import VALID_TYPES

CONTRACT_VERSION = "cdf-contract-r15.1-v1"
NORMALIZER_VERSION = "cdf-normalizer-v1"
RULES_VERSION = "cdf-rules-r15.1-v1"
PROMPT_VERSION = "cdf-prompts-r15.1-v4"
VALID_TYPE = Literal["guideline", "pitfall", "decision", "model", "process", "principle", "correction"]
Topic = Literal["decision", "product", "architecture", "lesson"]
ContentForm = Literal["rule", "reference"]
EvidenceStrength = Literal["inferred", "run_lesson", "review", "measured", "user_explicit"]
class StrictModel(BaseModel):
    """Forbid accidental fields in persisted or judged structures."""

    model_config = ConfigDict(extra="forbid")


class Destination(StrictModel):
    """A single deterministic route for a unit."""

    store: Literal["KNOWLEDGE", "STEERING", "USER", "TOOLS", "EVOLUTION", "DDD", "MEMORY"]
    relative_path: str
    section: str | None = None
    project: str | None = None


class Card0Answer(StrictModel):
    """Deterministic card 0 result."""

    passed: bool
    reason: str = "pass"


class UnitDecision(StrictModel):
    """Complete audit result for one Phase A claim-group."""

    unit_id: str
    decision: Literal["write", "reinforce", "reject", "defer", "merged"]
    destination: Destination | None = None
    action: str
    reason: str
    card0: Card0Answer | None = None
    reroutes: int = 0
    version_vector: dict = Field(default_factory=dict)


_DDD_MATRIX: dict[str, dict[str, tuple[str, str]]] = {
    "decision": {t: ("PROJECT.md", "Recent Decisions") for t in VALID_TYPES},
    "product": {
        "principle": ("PRODUCT.md", "Vision"), "model": ("PRODUCT.md", "What Makes It Different"),
        "decision": ("PRODUCT.md", "Strategic Priorities"), "guideline": ("PRODUCT.md", "Success Criteria"),
        "process": ("PRODUCT.md", "Success Criteria"), "pitfall": ("PRODUCT.md", "Non-Goals"),
        "correction": ("PRODUCT.md", "Non-Goals"),
    },
    "architecture": {
        "principle": ("TECH.md", "Architecture"), "model": ("TECH.md", "Key Subsystems"),
        "decision": ("TECH.md", "Architecture"), "guideline": ("TECH.md", "Conventions"),
        "process": ("TECH.md", "Conventions"), "pitfall": ("TECH.md", "Runtime Traps"),
        "correction": ("TECH.md", "Runtime Traps"),
    },
    "lesson": {t: ("IMPROVEMENT.md", "What Failed" if t in {"pitfall", "correction"} else "What Worked") for t in VALID_TYPES},
}
DDD_MATRIX = _DDD_MATRIX
def _norm_heading(value: str) -> str:
    return " ".join(value.split())


def validate_ddd_matrix(template_root: Path | None = None) -> None:
    """Require every matrix heading to exist exactly after whitespace normalization.

    The one source of DDD section names is the skeleton every brain gets,
    ``backend/templates/ddd-skeleton/`` (new-brain design §5.11 C2); the SwarmAI seed
    under ``templates/swarmai-seed/`` is one project's content, not the template.
    """
    root = template_root or Path(__file__).resolve().parents[2] / "templates" / "ddd-skeleton"
    by_file: dict[str, set[str]] = {}
    for name in {cell[0] for row in DDD_MATRIX.values() for cell in row.values()}:
        text = (root / name).read_text(encoding="utf-8")
        by_file[name] = {_norm_heading(m.group(1)) for m in re.finditer(r"^##\s+(.+?)\s*$", text, re.MULTILINE)}
    missing = {(name, section) for row in DDD_MATRIX.values() for name, section in row.values()
               if _norm_heading(section) not in by_file[name]}
    if missing:
        raise ValueError(f"DDD matrix headings missing from templates: {sorted(missing)!r}")


validate_ddd_matrix()
