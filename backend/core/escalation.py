"""Escalation Protocol — human-in-the-loop for the autonomous pipeline.

Provides structured escalation from any pipeline stage when Swarm needs
human judgment.

Three escalation levels:

- **L0 INFORM** — "FYI, I did this."  Pipeline continues.  No action needed.
- **L1 CONSULT** — "I chose X, override within 24h."  Pipeline continues.
  Auto-accepts recommendation on timeout; shown in its run's chat, never in Needs You.
- **L2 BLOCK** — "I need your input."  Pipeline pauses until human responds; one
  Needs You item (core/attention_authority).

Escalation data is delivered to the frontend via SSE ``escalation`` events
and rendered by ``EscalationBlock.tsx``.

At L0 (no project), escalations are ephemeral (in-chat only).
At L1+ (project exists), escalations are persisted to ``.artifacts/escalations/``.

Public API:
  - ``inform()``            — L0: emit FYI annotation (no action needed)
  - ``consult()``           — L1: emit override-window question (pipeline continues)
  - ``block()``             — L2: emit blocking question (pipeline pauses)
  - ``resolve()``           — Resolve an open escalation
  - ``resolve_expired()``   — Auto-resolve expired L1 CONSULTs
  - ``build_sse_event()``   — Build SSE event dict from an Escalation
"""

from __future__ import annotations

import json
import logging
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from enum import IntEnum
from pathlib import Path
from uuid import uuid4

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Escalation levels and trigger types
# ─────────────────────────────────────────────────────────────────────────────

class Level(IntEnum):
    """Escalation urgency level."""
    INFORM = 0    # FYI — pipeline continues, no action needed
    CONSULT = 1   # Override window — pipeline continues, timeout auto-accepts (v2)
    BLOCK = 2     # Paused — pipeline waits for human decision


# The trigger types an escalation uses (s_evaluate, the one caller). Only a question the
# person alone can answer blocks (AGENT.md § Escalation, Needs You admission): what "done"
# means, which of their priorities wins, facts only they have. A cost, a queue, a design
# choice inside the work, a review finding or a failing test is Swarm's to decide, never a
# trigger; an L1 consult goes ahead on its own and is no Needs You item.
TRIGGER_TYPES = frozenset({
    "AMBIGUOUS_SCOPE",           # L2: can't determine what "done" looks like
    "CONFLICTING_PRIORITIES",    # L2: PRODUCT.md priorities contradict
    "MISSING_INFORMATION",       # L2: can't answer 2+ of 4 DDD questions
    "LOW_CONFIDENCE_ROI",        # L1: borderline ROI (2.5-3.5)
    "CLEAR_EVALUATION",          # L0: high-confidence go/defer/reject
})


# ─────────────────────────────────────────────────────────────────────────────
# Data model
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class Option:
    """A choice the human can make."""
    label: str
    description: str
    risk: str | None = None          # "low" / "medium" / "high"
    is_recommendation: bool = False


@dataclass
class Escalation:
    """A self-contained decision packet.

    Contains everything the human needs to decide without switching context.
    """
    id: str
    level: int                        # 0, 1, 2
    trigger: str                      # Machine-readable trigger type

    # Context
    title: str                        # One-line summary
    situation: str                    # What happened and why escalation fired
    options: list[Option] = field(default_factory=list)
    recommendation: str | None = None # Swarm's pick (None for L2 = genuinely unsure)
    evidence: list[str] = field(default_factory=list)

    # Pipeline context
    project: str | None = None
    pipeline_stage: str = ""          # evaluate/think/plan/build/review/test/deliver
    upstream_artifacts: list[str] = field(default_factory=list)

    # Lifecycle
    status: str = "open"              # open / resolved / expired
    created_at: str = ""
    timeout_at: str | None = None
    resolved_at: str | None = None
    resolved_by: str | None = None    # "user" / "timeout" / "swarm"
    resolution: str | None = None


# ─────────────────────────────────────────────────────────────────────────────
# Factory functions
# ─────────────────────────────────────────────────────────────────────────────

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _make_id() -> str:
    return f"esc_{uuid4().hex[:8]}"


def inform(
    title: str,
    situation: str,
    *,
    trigger: str = "CLEAR_EVALUATION",
    pipeline_stage: str = "",
    project: str | None = None,
    evidence: list[str] | None = None,
) -> Escalation:
    """Create an L0 INFORM escalation — FYI, no action needed.

    The pipeline continues immediately.  This is an annotation, not a gate.
    """
    return Escalation(
        id=_make_id(),
        level=Level.INFORM,
        trigger=trigger,
        title=title,
        situation=situation,
        evidence=evidence or [],
        project=project,
        pipeline_stage=pipeline_stage,
        status="resolved",       # L0 is auto-resolved on creation
        created_at=_now_iso(),
        resolved_at=_now_iso(),
        resolved_by="swarm",
    )


def block(
    title: str,
    situation: str,
    options: list[Option],
    *,
    trigger: str = "AMBIGUOUS_SCOPE",
    recommendation: str | None = None,
    pipeline_stage: str = "",
    project: str | None = None,
    evidence: list[str] | None = None,
    upstream_artifacts: list[str] | None = None,
) -> Escalation:
    """Create an L2 BLOCK escalation — pipeline pauses until human decides.

    Args:
        title: One-line summary (e.g. "Ambiguous scope: improve performance")
        situation: Full context (2-3 sentences)
        options: Choices for the human. Include a "Discuss" option if helpful.
        trigger: Machine-readable trigger type from TRIGGER_TYPES.
        recommendation: Swarm's pick, or None if genuinely unsure.
        pipeline_stage: Current pipeline stage (evaluate/think/plan/etc.)
        project: Project name, or None for L0 sessions.
        evidence: DDD doc excerpts, artifact references, data points.
        upstream_artifacts: IDs of artifacts consumed in this pipeline run.
    """
    return Escalation(
        id=_make_id(),
        level=Level.BLOCK,
        trigger=trigger,
        title=title,
        situation=situation,
        options=options,
        recommendation=recommendation,
        evidence=evidence or [],
        project=project,
        pipeline_stage=pipeline_stage,
        upstream_artifacts=upstream_artifacts or [],
        status="open",
        created_at=_now_iso(),
    )


def consult(
    title: str,
    situation: str,
    options: list[Option],
    *,
    trigger: str = "NON_OBVIOUS_CHOICE",
    recommendation: str | None = None,
    pipeline_stage: str = "",
    project: str | None = None,
    evidence: list[str] | None = None,
    upstream_artifacts: list[str] | None = None,
    timeout_hours: int = 24,
) -> Escalation:
    """Create an L1 CONSULT escalation — pipeline continues, override window.

    Swarm acts on its ``recommendation`` immediately.  The human has
    ``timeout_hours`` to override.  If no response, the recommendation
    is auto-accepted.

    Args:
        timeout_hours: Hours before auto-accepting the recommendation.
            Default 24h.  Set to 0 to disable timeout (acts like BLOCK).
    """
    now = datetime.now(timezone.utc)
    timeout_at = (
        (now + timedelta(hours=timeout_hours)).isoformat()
        if timeout_hours > 0 else None
    )
    return Escalation(
        id=_make_id(),
        level=Level.CONSULT,
        trigger=trigger,
        title=title,
        situation=situation,
        options=options,
        recommendation=recommendation,
        evidence=evidence or [],
        project=project,
        pipeline_stage=pipeline_stage,
        upstream_artifacts=upstream_artifacts or [],
        status="open",
        created_at=now.isoformat(),
        timeout_at=timeout_at,
    )


def resolve(esc: Escalation, resolution: str, *, resolved_by: str) -> Escalation:
    """Resolve an open escalation. *resolved_by* (required): ``user`` for the person, the
    caller's label for anyone else (``routers/escalations``), ``timeout`` for the expiry.

    Returns a new Escalation with updated status.  Does not mutate the input.
    """
    return Escalation(
        **{
            **asdict(esc),
            "options": esc.options,   # Preserve Option objects (asdict converts to dicts)
            "status": "resolved",
            "resolved_at": _now_iso(),
            "resolved_by": resolved_by,
            "resolution": resolution,
        }
    )


# ─────────────────────────────────────────────────────────────────────────────
# SSE event builder
# ─────────────────────────────────────────────────────────────────────────────

def build_sse_event(esc: Escalation) -> dict:
    """Build an SSE event dict from an Escalation.

    Returns a dict suitable for ``json.dumps()`` and delivery via the
    SSE streaming pipeline (``sse_with_heartbeat``).

    The frontend renders this via ``EscalationBlock.tsx``.
    """
    return {
        "type": "escalation",
        "id": esc.id,
        "level": esc.level,
        "levelName": Level(esc.level).name,
        "trigger": esc.trigger,
        "title": esc.title,
        "situation": esc.situation,
        "options": [asdict(o) for o in esc.options],
        "recommendation": esc.recommendation,
        "evidence": esc.evidence,
        "project": esc.project,
        "pipelineStage": esc.pipeline_stage,
        "status": esc.status,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Persistence (L1+ only — project has .artifacts/)
# ─────────────────────────────────────────────────────────────────────────────

def _escalations_dir(workspace_root: Path, project: str) -> Path:
    return workspace_root / "Projects" / project / ".artifacts" / "escalations"


def save_escalation(workspace_root: Path, esc: Escalation) -> None:
    """Persist an escalation to disk atomically.  No-op if no project."""
    if not esc.project:
        return
    esc_dir = _escalations_dir(workspace_root, esc.project)
    esc_dir.mkdir(parents=True, exist_ok=True)
    path = esc_dir / f"{esc.id}.json"
    data = asdict(esc)
    # Convert Option dataclasses to dicts for JSON serialization
    data["options"] = [asdict(o) if hasattr(o, "__dataclass_fields__") else o for o in esc.options]
    # Atomic write: temp file + rename prevents corruption on crash
    fd, tmp_path = tempfile.mkstemp(dir=str(esc_dir), suffix=".tmp")
    try:
        with open(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(data, indent=2))
        Path(tmp_path).replace(path)
    except BaseException:
        try:
            Path(tmp_path).unlink(missing_ok=True)
        except OSError:
            pass
        raise
    logger.info("escalation.saved id=%s project=%s level=%d", esc.id, esc.project, esc.level)


def load_escalation(workspace_root: Path, project: str, esc_id: str) -> Escalation | None:
    """Load a single escalation from disk."""
    path = _escalations_dir(workspace_root, project) / f"{esc_id}.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        data["options"] = [Option(**o) for o in data.get("options", [])]
        return Escalation(**data)
    except Exception as exc:
        logger.warning("escalation.load_failed id=%s: %s", esc_id, exc)
        return None


def get_open_escalations(workspace_root: Path, project: str) -> list[Escalation]:
    """List all open (unresolved) escalations for a project."""
    esc_dir = _escalations_dir(workspace_root, project)
    if not esc_dir.exists():
        return []
    results = []
    for path in sorted(esc_dir.glob("esc_*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("status") == "open":
                data["options"] = [Option(**o) for o in data.get("options", [])]
                results.append(Escalation(**data))
        except Exception:
            continue
    return results


# ─────────────────────────────────────────────────────────────────────────────
# Timeout Resolution (L1 CONSULT — auto-accept on expiry)
# ─────────────────────────────────────────────────────────────────────────────

def resolve_expired(workspace_root: Path, project: str) -> list[Escalation]:
    """Find and auto-resolve expired L1 CONSULT escalations.

    L1 escalations with ``timeout_at`` in the past are resolved with
    Swarm's recommendation (or "deferred" if no recommendation).

    Call this at session start or periodically — it's idempotent.

    Returns the list of escalations that were auto-resolved.
    """
    open_escs = get_open_escalations(workspace_root, project)
    now = datetime.now(timezone.utc)
    resolved_list = []

    for esc in open_escs:
        if esc.level != Level.CONSULT or not esc.timeout_at:
            continue

        try:
            timeout = datetime.fromisoformat(esc.timeout_at)
            if now <= timeout:
                continue  # Not expired yet
        except (ValueError, TypeError):
            continue  # Invalid timestamp — skip

        # Auto-resolve with recommendation or "deferred"
        resolution = esc.recommendation or "deferred (timeout)"
        resolved_esc = resolve(esc, resolution=resolution, resolved_by="timeout")
        save_escalation(workspace_root, resolved_esc)

        resolved_list.append(resolved_esc)
        logger.info(
            "escalation.timeout_resolved id=%s resolution=%s project=%s",
            esc.id, resolution, project,
        )

    return resolved_list

