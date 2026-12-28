"""
Self-Eval API endpoints — serves OS Eval Dashboard.

The agent's self-awareness surface: exposes behavioral contract health,
eval history, and golden set management.

Read endpoints: health score, run history, case details.
Mutation endpoints: CRUD on golden set cases, run triggers, promotions.
"""

from core import executors

import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

# Module-scope (not lazy): it lets tests monkeypatch `routers.eval.build_context_token_block`.
# context_brain has no import-time side effects / no routers import (verified: no circular).
# Keep it here — don't "optimize" back to a local import.
from core.context_brain import build_context_token_block
from core.eval_service import get_eval_service

logger = logging.getLogger(__name__)

router = APIRouter()

# Valid archive/brain sources (memory | evolution). Defined at module top so the
# archive endpoints read it. Single source of truth for the source allowlist.
_ARCHIVE_SOURCES = {"memory", "evolution"}


# ─── Request Models ──────────────────────────────────────────────────────────


class CreateCaseRequest(BaseModel):
    id: str = Field(..., min_length=1, description="Unique case ID (e.g. GS021)")
    category: str
    dimension: str
    title: str = ""
    # {en: ..., zh: ...}: what the case protects and what breaks if it fails.
    # add_case rejects a new case without one (eval-as-product §3.2).
    purpose: dict = Field(default_factory=dict)
    level: str = "session"
    source: str = ""
    affected_by: list[str] = Field(default_factory=list)
    evaluators: list[str] = Field(default_factory=list)
    scenario: dict = Field(default_factory=dict)
    verification: dict = Field(default_factory=dict)
    expected_trajectory: list[str] = Field(default_factory=list)
    assertions: list[str] = Field(default_factory=list)
    # gate | watch (core/eval_release.tier_of); absent = watch, the default for a new case
    gating: Optional[str] = None
    # programmatic (quick check) | behavior (offline case); absent = derived from the
    # scenario (a prompt means an offline case), see EvalService._with_defaults
    eval_method: Optional[str] = None
    # offline case: "PASS only if …; FAIL if …" for the judge, and how the steps match
    decision_rubric: Optional[str] = None
    trajectory_match: Optional[str] = None
    allowed_tools: Optional[list[str]] = None


class UpdateCaseRequest(BaseModel):
    title: Optional[str] = None
    purpose: Optional[dict] = None
    category: Optional[str] = None
    dimension: Optional[str] = None
    level: Optional[str] = None
    source: Optional[str] = None
    affected_by: Optional[list[str]] = None
    evaluators: Optional[list[str]] = None
    scenario: Optional[dict] = None
    verification: Optional[dict] = None
    expected_trajectory: Optional[list[str]] = None
    assertions: Optional[list[str]] = None
    gating: Optional[str] = None
    tier: Optional[str] = None
    eval_method: Optional[str] = None
    decision_rubric: Optional[str] = None
    trajectory_match: Optional[str] = None
    allowed_tools: Optional[list[str]] = None


class TriggerRunRequest(BaseModel):
    trigger: str = Field(default="manual", description="Trigger type")
    case_ids: Optional[list[str]] = Field(default=None, description="Specific case IDs to run")
    include_behavior: bool = Field(
        default=False,
        description="Opt-in to run the behavior tier (real agent spawns, ~17-120s/case + "
        "Bedrock cost). Default False keeps a blanket manual sweep safe — behavior cases "
        "are excluded unless explicitly requested, mirroring the CLI --include-behavior and "
        "the scheduled handler's explicit opt-in.",
    )


class CalibrationRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=200)
    human: str = Field(..., description="agree | disagree")


class HardDeleteRequest(BaseModel):
    case_ids: list[str] = Field(min_length=1, max_length=500,
                                description="Case IDs to PHYSICALLY remove (not soft-archive)")


# ─── GET Endpoints (P2) ─────────────────────────────────────────────────────


@router.get("/health")
async def get_eval_health():
    """The latest release decision and five-dimension summary, the two follow-up
    lists (``follow_ups``: problems with the evaluation itself; ``evolution``: signals
    about the agent's behaviour, core.eval_followups) and the three lines."""
    svc = get_eval_service()
    health = svc.get_health()
    items = await executors.run_in("io", svc.get_follow_ups)
    health["follow_ups"] = [i for i in items if i.get("kind") != "evolution"]
    health["evolution"] = [i for i in items if i.get("kind") == "evolution"]
    health["lines"] = svc.get_lines()
    return health


@router.get("/history")
async def get_eval_history(limit: int = Query(default=20, ge=1, le=100)):
    """List eval runs sorted by date (newest first)."""
    svc = get_eval_service()
    return svc.get_history(limit=limit)


@router.get("/golden-set")
async def get_golden_set(category: Optional[str] = Query(default=None)):
    """Return golden set cases (optionally filtered by category)."""
    svc = get_eval_service()
    return svc.get_golden_set(category=category)


@router.get("/session-quality")
async def get_session_quality():
    """The Online tab: the last online-scoring run (checks O1, O3–O5 over the owner's
    sessions from the last 7 days, low-scoring sessions, weekly trend)."""
    svc = get_eval_service()
    return await executors.run_in("io", svc.get_session_quality)


@router.get("/judges")
async def get_judges():
    """The LLM judges: model, prompt, settings, cases that use them, calibration."""
    return await executors.run_nav(get_eval_service().get_judges)


@router.post("/calibration")
async def record_calibration(req: CalibrationRequest, request: Request):
    """The owner labels an online-judge score: a low one, or a normal one drawn at random
    (the person's label: 403 for any other caller)."""
    from core import caller_identity
    caller = caller_identity.of_request(request)
    caller_identity.require_person(caller, "labelling a judge's score")
    try:
        return await executors.run_nav(lambda: get_eval_service().record_calibration(
            req.session_id, req.human, caller=caller))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/golden-set/{case_id}")
async def get_case_detail(case_id: str):
    """Return full detail for a single golden set case."""
    svc = get_eval_service()
    detail = svc.get_case_detail(case_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Case '{case_id}' not found")
    return detail


@router.get("/runs/{run_id}")
async def get_run_detail(run_id: str):
    """Get a specific eval run by ID."""
    svc = get_eval_service()
    run = svc.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")
    return run


# ─── POST Endpoints (P3 — Mutations) ────────────────────────────────────────


@router.post("/golden-set/try")
async def try_case(req: CreateCaseRequest):
    """Run every admission check on a case without saving it: the validator gates
    and, for a quick check, a trial run of its command and negative command. Runs
    on the subprocess pool (the trial runs commands)."""
    svc = get_eval_service()
    return await executors.run_in("subprocess", svc.try_case, req.model_dump(exclude_none=True))


@router.post("/golden-set")
async def create_case(req: CreateCaseRequest):
    """Create one of the user's own cases (full admission, then stamped)."""
    svc = get_eval_service()
    try:
        case = await executors.run_in("subprocess", svc.add_case, req.model_dump(exclude_none=True))
        return {"status": "created", "case": case}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.put("/golden-set/{case_id}")
async def update_case(case_id: str, req: UpdateCaseRequest):
    """Update an existing golden set case."""
    svc = get_eval_service()
    updates = req.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    try:
        case = await executors.run_in("subprocess", svc.update_case, case_id, updates)
        return {"status": "updated", "case": case}
    except ValueError as e:
        raise HTTPException(status_code=404 if "not found" in str(e) else 400, detail=str(e))


@router.delete("/golden-set/{case_id}")
async def delete_case(case_id: str):
    """Delete one of the user's own cases (removed from the file, not archived)."""
    svc = get_eval_service()
    try:
        svc.delete_case(case_id)
        return {"status": "deleted", "case_id": case_id}
    except ValueError as e:
        raise HTTPException(status_code=404 if "not found" in str(e) else 400, detail=str(e))


@router.post("/golden-set/hard-delete")
async def hard_delete_cases(req: HardDeleteRequest):
    """PHYSICALLY remove cases from the golden_set file(s) — not soft-archive.
    Runs in the daemon's EvalService singleton so its in-memory state updates in
    the same act (no cross-process stale-memory resurrection — run_110678fb)."""
    svc = get_eval_service()
    result = svc.hard_delete_cases(req.case_ids)
    return {"status": "hard_deleted", **result}


@router.post("/run")
async def trigger_eval_run(req: TriggerRunRequest):
    """Trigger a full eval run in background. Returns run_id immediately."""
    svc = get_eval_service()
    try:
        run_id = svc.trigger_run(trigger=req.trigger, case_ids=req.case_ids,
                                 include_behavior=req.include_behavior)
        resp = {"status": "started", "run_id": run_id}
        if req.include_behavior:
            # Gate-2 MED#1: surface the real-agent-spawn cost magnitude so the
            # caller/GUI knows this opt-in sweep is expensive (~17-120s each).
            resp["behavior_cases"] = svc.behavior_case_count()
        return resp
    except (RuntimeError, ValueError) as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.post("/canary")
def run_canary():
    """Run programmatic-only eval cases synchronously (<5s).

    Note: sync def so FastAPI runs in threadpool, not blocking event loop.
    """
    svc = get_eval_service()
    try:
        result = svc.run_canary()
        return result
    except Exception as e:
        logger.error("eval canary failed: %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/run-cases")
async def run_specific_cases(req: TriggerRunRequest):
    """Run specific case IDs. Same as /run but requires case_ids."""
    if not req.case_ids:
        raise HTTPException(status_code=400, detail="case_ids required")
    svc = get_eval_service()
    try:
        run_id = svc.trigger_run(trigger=req.trigger, case_ids=req.case_ids,
                                 include_behavior=req.include_behavior)
        resp = {"status": "started", "run_id": run_id}
        if req.include_behavior:
            resp["behavior_cases"] = svc.behavior_case_count()
        return resp
    except (RuntimeError, ValueError) as e:
        raise HTTPException(status_code=409, detail=str(e))


# ─── Context Health (DDD & Memory Auto-Refresh) ────────────────────────────


@router.get("/context-health/lite")
async def get_context_health_lite():
    """What the Brain page reads when it opens: the calibrated token_block, the count of
    pending governance proposals and the north star readings
    (``core.north_star.measures_for_ui``: read from its snapshot file, no database).

    Fail-soft: any read error / missing workspace → 200 with safe defaults (token_block
    null, 0, north_star null), never a 500.
    """
    from pathlib import Path
    from config import get_swarmws

    result = {"token_block": None, "governance_pending_count": 0, "north_star": None}

    # The north star readings: one small file, independent of the workspace path.
    try:
        from core.north_star import measures_for_ui
        result["north_star"] = measures_for_ui()
    except Exception as exc:
        logger.debug("context-health/lite: north star failed: %s", exc)

    ws_path = str(get_swarmws())
    root = Path(ws_path)

    # 1. Calibrated per-file token block (the one unavoidable cost — bounded file reads
    #    plus the loader's per-file selection, e.g. TIMELINE's unit parse). Off the
    #    event loop, on the nav pool like the other overlay reads.
    try:
        result["token_block"] = await executors.run_nav(build_context_token_block, root / ".context")
    except Exception as exc:
        logger.debug("context-health/lite: token block failed: %s", exc)

    # 2. Governance-pending count (Approve) — same source as the overlay badge. Off the
    #    event loop: an anchored GC row's count is read from the CDF store.
    try:
        pending = await executors.run_nav(get_eval_service().get_pending_governance)
        result["governance_pending_count"] = pending["total"]
    except Exception as exc:
        logger.debug("context-health/lite: governance count failed: %s", exc)

    return result


@router.get("/brain-graph")
async def get_brain_graph(source: str = "memory"):
    """The entries of MEMORY.md, EVOLUTION.md or STEERING.md, whole, with their type counts.

    ``source=memory`` (default): the 7-type ontology from parse_entries(MEMORY.md).
    ``source=evolution``: EVOLUTION.md's ``###`` blocks by kind (correction,
    competence, …). ``source=rules``: the person's standing rules in STEERING.md.
    ``{nodes, entries, total}`` (core/brain_graph): nodes are the types that have entries,
    in display-priority order (the frontend renders them in order, never re-sorts); every
    entry carries its date, its text and, when it can be withdrawn, its anchor; newest
    first. Empty-but-valid when the file is absent; one that cannot be read is an error (503),
    never "no entries".
    """
    from pathlib import Path
    from config import get_swarmws
    from core import brain_graph as bg

    rel, build = {
        "evolution": (bg.EVOLUTION_PATH, bg.build_evolution_graph),
        "rules": (bg.STEERING_PATH, bg.build_rules_graph),
    }.get(source, (bg.MEMORY_PATH, bg.build_brain_graph))
    file_path = Path(str(get_swarmws())) / rel

    def _read() -> dict:
        return build(file_path.read_text(encoding="utf-8") if file_path.is_file() else "")

    try:
        return await executors.run_nav(_read)  # the read and the parse, off the event loop
    except (OSError, UnicodeDecodeError) as e:
        logger.warning("brain-graph: %s could not be read: %s", rel, e)
        raise HTTPException(status_code=503, detail=f"{file_path.name} could not be read") from e


# ─── Archive browse + recall (Run B, run_8f852625) ──────────────────────────
# The C&M overlay Memory + Evolution tabs surface the COLD archive layer: WHAT the
# size-valve moved out of the always-injected live file (list) + on-demand FTS5
# recall of it (search). Archive-only scope (XG): live files are full-injected, so
# searching them is redundant + a privacy concern. Zero LLM (deterministic + FTS5).
# (_ARCHIVE_SOURCES is defined at module top.)


@router.get("/archive-list")
async def get_archive_list(source: str = "memory"):
    """List archived SHARDS as a FILE list (Run C) — name · bytes · period · entry
    count, one row per shard. NOT a per-entry content dump (nobody reads a wall of
    archived entries — XG); the user opens a file to read it, and Recall-searches to
    find one entry. ``source`` = memory (MEMORY-archive-*) | evolution
    (EVOLUTION-archive*). Empty-but-valid ({files:[],total_files:0}) when no shards."""
    from pathlib import Path
    from config import get_swarmws
    from core.archive_browse import list_archive_files

    src = source if source in _ARCHIVE_SOURCES else "memory"
    ws_path = str(get_swarmws())

    return await executors.run_nav(list_archive_files, Path(ws_path), src)


@router.get("/archive-search")
async def get_archive_search(q: str = "", source: str = "memory"):
    """FTS5/BM25 recall over the cold archive layer, ARCHIVE-ONLY.

    Reuses the shared knowledge FTS5 index; results are fail-closed filtered to the
    requested archive family's ``.context/Archives/<FAMILY>-archive`` source_file
    prefix, so active files + Knowledge/ library docs never leak in. Pure FTS5, no
    embedding (PRI11). Empty-but-valid on blank query / no index."""
    from core.archive_browse import search_archive

    src = source if source in _ARCHIVE_SOURCES else "memory"
    return await executors.run_nav(search_archive, q, src)


# ─── Reports (HTML) ───────────────────────────────────────────────────────


@router.get("/reports/{filename}")
async def get_report(filename: str):
    """Return HTML content of a specific eval report."""
    from pathlib import Path
    from fastapi.responses import HTMLResponse
    from config import get_swarmws

    # Safety: only allow .html files, no path traversal
    if not filename.endswith(".html") or "/" in filename or "\\" in filename:
        raise HTTPException(status_code=400, detail="Invalid filename")

    ws_path = str(get_swarmws())

    reports_dir = Path(ws_path) / "Eval" / "EvalHistory"
    report_path = reports_dir / filename

    # Defense in depth: resolve symlinks and verify path stays within reports_dir
    if not report_path.is_file():
        raise HTTPException(status_code=404, detail=f"Report '{filename}' not found")
    if report_path.is_symlink() or not report_path.resolve().is_relative_to(reports_dir.resolve()):
        raise HTTPException(status_code=403, detail="Access denied")

    content = await executors.run_nav(report_path.read_text, encoding="utf-8")
    # The report is opened as a page in the backend's own origin (CasesTab openExternal).
    # The sandbox makes it an opaque origin, as the raw file route does: on a Hive the
    # Origin guard trusts the Hive's own origin, and an agent can write this file.
    from routers.workspace_api import _SANDBOX_CSP
    return HTMLResponse(content=content, headers={
        "Content-Security-Policy": _SANDBOX_CSP, "X-Content-Type-Options": "nosniff"})


# --- v3 Phase 3: Governance proposal review ---

class GovernanceDecisionRequest(BaseModel):
    """Accept / reject / defer a governance proposal."""

    proposal_id: str = Field(..., min_length=1)
    decision: str = Field(..., pattern="^(accept|reject|defer)$")
    notes: Optional[str] = None


@router.get("/governance/pending")
async def get_pending_governance():
    """List governance proposals (rule/gate) awaiting human decision.

    Derived from EVOLUTION.md's Governance Candidates table. Each item carries
    `id` (= gc_id) for accept/reject; `accepted` lists each accepted rule with the
    repeats of its mistake before and after acceptance.
    """
    svc = get_eval_service()
    return await executors.run_nav(svc.get_pending_governance, True)


@router.post("/governance/decision")
async def decide_governance(req: GovernanceDecisionRequest, request: Request):
    """Accept or reject (the verdict is written into the GC row) or defer.

    NEVER writes SOUL/AGENT/STEERING: writing an accepted rule into a governance
    file is the s_self-evolution path, on the user's approval. Runs off the event
    loop: the write-back waits on EVOLUTION.md's file lock.
    """
    from core import caller_identity
    caller = caller_identity.of_request(request)
    caller_identity.require_person(caller, "deciding a governance proposal")
    svc = get_eval_service()
    result = await executors.run_nav(lambda: svc.decide_governance(req.proposal_id, req.decision,
                                                                   caller=caller))
    if result.get("status") == "not_found":
        raise HTTPException(status_code=404, detail=f"proposal {req.proposal_id} not found")
    if result.get("status") == "error":
        raise HTTPException(status_code=400, detail=result.get("error", "bad request"))
    return result
