"""Pipeline run schema definitions for the Radar pipeline panel API.

Defines Pydantic models for the ``/api/pipelines`` endpoint: Pipeline v1 runs only
(a protected contract), every value from the run's projection through
``core.pipeline_metrics``; a value never measured is None.

Key models:

- ``PipelineRunStatus``   -- Enum: running, paused, completed, failed, abandoned
- ``PipelineRunResponse`` -- What Needs You reads of one run

The frontend service layer converts to camelCase in
``desktop/src/services/pipelines.ts``.
"""

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class PipelineRunStatus(str, Enum):
    """Pipeline run execution status."""
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    ABANDONED = "abandoned"   # a signed abandon event (cancelled by the user included)


class PipelineRunResponse(BaseModel):
    """What ``attention_authority._collect_run_work`` reads of one run."""
    id: str = Field(..., description="Pipeline run ID (run_<uuid8>)")
    requirement: str = Field(..., description="Requirement text (truncated to 80 chars)")
    status: PipelineRunStatus
    pause_kind: Optional[str] = Field(
        None, description="What the run needs from a person: 'decision' / 'stopped' / "
                          "'worktree' / 'idle' (core.pipeline_metrics.pause_kind), else None")


# ── Retro-Analytics dashboard (run_f8494370) ─────────────────────────────────
# The WORK-zone Pipeline NavCard is a RETROSPECTIVE surface (chat is the live
# surface). These models back GET /api/pipelines/analytics (by project) and the ``detail`` of GET /api/pipelines/{run_id}/view (per-run retro detail).

class PipelineRunSummary(BaseModel):
    """One run's row in the by-project roster (subset for the list view)."""
    id: str
    requirement: str
    status: str
    profile: str
    progress: str = ""
    cycle_time_min: Optional[float] = Field(None, description="duration_minutes; None if not finished")
    tokens_actual: Optional[int] = None  # None when unmeasured (or any run in it is)
    created_at: str = ""
    updated_at: str = ""
    pause_kind: Optional[str] = None
    needs_you: bool = Field(False, description="the user has to act on this run (core.pipeline_metrics.needs_you)")
    landed_as: Optional[dict[str, str]] = Field(
        None, description="an abandoned run whose change is on main all the same: repo -> commit")
    checkpoint_reason: Optional[str] = None
    owner_session_id: Optional[str] = Field(
        None, description="Pipeline v1: the chat session that drives the run now")
    not_landed: bool = Field(
        False, description="a completed run whose change did not land (it is not on main)")
    # the facts a Run's card shows beside a Hive run's (design 2026-10-30-brain-runs-one-card);
    # None when the run never recorded them
    finished_at: Optional[str] = None
    billed_tokens: Optional[int] = Field(None, description="every token billed, cache reads too")
    cost_usd: Optional[float] = Field(None, description="book cost (run_protocol.usage.measure)")
    interventions: Optional[dict] = Field(None, description="{answers, corrections, rescues, total} (core.run_interventions)")
    landing: Optional[str] = Field(None, description="landed | not_landed | partial | … as recorded")
    rework: Optional[int] = Field(None, description="stage attempts beyond the first, summed")
    audit: list[dict] = Field(default_factory=list, description="the audit's rows: dim, verdict")
    # the stage the run is at, as Swarm Out shows it; None when run.json does not record it
    stage: Optional[str] = Field(None, description="the current stage (run.json stage)")
    stages: Optional[list[dict]] = Field(
        None, description="the profile's stages in order: {name, status, attempts}")
    stage_timeline: Optional[dict[str, dict]] = Field(
        None, description="per stage entered: {entered_at, active_s, wait_s} "
                          "(core.run_protocol.timeline); None when it cannot be read")
    knowledge: Optional[dict] = Field(
        None, description="{used, new}: entries recalled into the run, cognition units its "
                          "REFLECT submitted (core.run_protocol.knowledge_counts); None if unread")


class PipelineProjectGroup(BaseModel):
    """A project/DDD group: its runs."""
    project: str
    runs: list[PipelineRunSummary] = Field(default_factory=list)


class PipelineAnalytics(BaseModel):
    """GET /api/pipelines/analytics — the retro dashboard payload."""
    by_project: list[PipelineProjectGroup] = Field(default_factory=list)


class PipelineCommit(BaseModel):
    """A commit this run landed (the run's landing progress)."""
    repo: str = ""
    sha: str = ""
    files: list[str] = Field(default_factory=list)


class PipelineDecisionOption(BaseModel):
    """One option of a pending Pipeline v1 decision (core/run_protocol/decision.py)."""
    id: str
    choice: str = ""
    consequence: str = ""
    reversible: Optional[bool] = None
    risk: Optional[str] = None


class PipelineDecision(BaseModel):
    """The question a Pipeline v1 run is waiting on a person to answer."""
    request_id: str
    kind: Optional[str] = None
    question: str = ""
    why_evidence_insufficient: Optional[str] = None
    options: list[PipelineDecisionOption] = Field(default_factory=list)


class PipelineDecisionAnswer(BaseModel):
    """POST /api/pipelines/{run_id}/decision — a person's pick on the dashboard."""
    request_id: str
    option_id: str


class PipelineRunDetail(BaseModel):
    """``detail`` of GET /api/pipelines/{run_id}/view — one run's full retrospective."""
    id: str
    project: str = ""
    continue_prompt: str = Field(
        "", description="what the owner session is asked to run to carry the run on "
                        "(routers.pipelines.continue_prompt: the pipeline command form is "
                        "the backend's, never the frontend's)")
    requirement: str = ""
    status: str = ""
    profile: str = ""
    report_md: str = Field("", description="REPORT.md body if present, else empty")
    report_path: Optional[str] = Field(
        None,
        description=(
            "Workspace-relative path to REPORT.md if present, else None. The detail "
            "drawer's 'View report in Canvas' button dispatches swarm:open-file{path}."
        ),
    )
    reflect_lessons: list[str] = Field(default_factory=list)
    commits: list[PipelineCommit] = Field(default_factory=list)
    checkpoint_reason: Optional[str] = None
    decision: Optional[PipelineDecision] = Field(
        None, description="Pipeline v1: the pending human decision, if any")
    owner_session_id: Optional[str] = Field(
        None, description="Pipeline v1: the chat session that drives the run now")
    landed_as: Optional[dict[str, str]] = Field(
        None, description="an abandoned run whose change is on main all the same: repo -> commit")
    created_at: str = ""
    audit_card: Optional[str] = Field(None, description="Renderer-owned final run audit card")
