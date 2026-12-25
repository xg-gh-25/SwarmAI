"""The Health tab of the Needs You overlay (design docs/design/2026-10-31-cdf-health.md).

- ``GET /api/ingestion/cognition-health?window=7d|30d``: what the tab shows; reads only.
- ``POST /api/ingestion/cognition-health/recheck``: one pass in a background thread
  (``core.ingestion.health.start_recheck``); 409 while a pass runs. Like every write it
  needs a caller credential (the middleware answers 401 without one).
- ``GET /api/ingestion/cognition-level``: Swarm's cognition level (first Needs You tab).
- ``PUT /api/ingestion/cognition-health/verdicts/{unit_id}``: the person's verdict on a
  sampled entry: the person's only (``caller_identity.require_person``, 403 for any other
  caller), because the person's verdict is what calibrates the judge.
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from core import executors
from core.ingestion import health

router = APIRouter(prefix="/api/ingestion/cognition-health", tags=["ingestion"])
level_router = APIRouter(prefix="/api/ingestion/cognition-level", tags=["ingestion"])

Verdict = Literal["useful", "weak", "withdraw"]
Status = Literal["pass", "fail", "no_data"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WeekRate(Strict):
    week: str
    rate: float | None
    scored: int


class Sample(Strict):
    unit_id: str
    title: str
    project: str | None
    verdict: Verdict
    klass: str | None
    reason_en: str
    reason_zh: str
    user_verdict: Verdict | None
    written_at: str


class Destination(Strict):
    key: str
    group: Literal["every_turn", "on_demand", "other"]
    target: float
    scored: int
    useful: int
    weak: int
    withdraw: int
    rate: float | None
    written: int
    trend: list[WeekRate]
    samples: list[Sample]


class Value(Strict):
    rate: float | None
    target: float
    scored: int
    trend: list[WeekRate]
    destinations: list[Destination]


class Used(Strict):
    used_rate: float | None
    mature_written: int
    mature_used: int
    window_days: int


class Check(Strict):
    id: str
    status: Status
    value: dict[str, float | int | str] | None
    requirement: str


class ChecksPoint(Strict):
    at: str
    passed: int
    measured: int
    total: int


class Feature(Strict):
    feature: str
    usd: float
    calls: int
    avg_usd: float | None


class Day(Strict):
    day: str
    system_usd: float
    cdf_usd: float


class Cost(Strict):
    cdf_usd: float
    system_usd: float
    share: float | None
    unpriced_calls: int
    per_useful_usd: float | None
    features: list[Feature]
    days: list[Day]


class ReadingPart(Strict):
    seen: list[str]
    why: list[str]
    suggest: list[str]


class ReadingBasis(Strict):
    scored: int
    checks: int
    window: str


class Reading(Strict):
    en: ReadingPart
    zh: ReadingPart
    at: str
    input_hash: str
    model: str
    basis: ReadingBasis


class Agreement(Strict):
    judged_by_person: int
    agreed: int
    rate: float | None


class HealthOverview(Strict):
    window: str
    generated_at: str | None
    running: bool
    value: Value
    used: Used
    checks: list[Check]
    checks_trend: list[ChecksPoint]
    cost: Cost
    reading: Reading | None
    reading_failed: bool
    agreement: Agreement
    # check id -> the Needs You item kinds that carry it (health.CARRIED_BY_KINDS)
    carried_by: dict[str, list[str]]


class LevelWeek(Strict):
    week: str
    start: str
    sessions: int
    judged: int
    corrected: int
    not_corrected_rate: float | None
    corrections: int
    repeats: int
    repeat_rate: float | None
    record_corrected: int
    record_clean: int


class LevelAgreement(Strict):
    corrected_total: int
    corrected_agreed: int
    clean_total: int
    clean_agreed: int


class TrendWindow(Strict):
    from_: str = Field(alias="from")
    to: str
    judged: int
    corrected: int
    rate: float | None          # the plain corrected share
    compared: int               # judged sessions in length bands both windows have
    even_rate: float | None     # the corrected share at the windows' common length mix


class LengthCount(Strict):
    judged: int
    corrected: int


class TrendBand(Strict):
    """One session-length band, by the person's messages (``to`` None: no upper end)."""
    from_: int = Field(alias="from")
    to: int | None
    now: LengthCount
    before: LengthCount


class LevelTrend(Strict):
    """The corrected share's trend (cognition_level.trend): four weeks pooled against the
    four before, compared at equal session length, a 95% interval of the difference;
    direction None with too few compared."""
    weeks: int
    now: TrendWindow
    before: TrendWindow
    by_length: list[TrendBand]
    difference: float | None
    low: float | None
    high: float | None
    margin: int | None
    direction: Literal["better", "worse", "same"] | None
    min_judged: int


class MessageRate(Strict):
    """A count per 100 of the person's messages, the last weeks against those before
    (message_rate.rates); None with too few labelled sessions."""
    now: float | None
    before: float | None
    difference: float | None
    low: float | None
    high: float | None
    margin: float | None
    direction: Literal["better", "worse", "same"] | None


class MessageRates(Strict):
    weeks: int
    messages: int
    before_messages: int
    corrections: MessageRate
    repeats: MessageRate


class LevelMark(Strict):
    at: str
    kind: str
    label: str


class AuditTotals(Strict):
    month: str
    outcomes: dict[str, int]
    total: int


class PreviousAudit(AuditTotals):
    baseline: bool              # a baseline measured another way, not the month before


class Audit(AuditTotals):
    baseline: bool
    previous: PreviousAudit | None


class CognitionLevel(Strict):
    weeks: list[LevelWeek]
    marks: list[LevelMark]
    covered_from: str | None
    latest: LevelWeek | None
    earliest: LevelWeek | None
    trend: LevelTrend | None
    messages: MessageRates | None
    audit: Audit | None
    used: Used
    agreement: LevelAgreement


class RecheckResponse(Strict):
    started: bool


class VerdictRequest(Strict):
    verdict: Verdict


class VerdictResponse(Strict):
    unit_id: str
    user_verdict: Verdict


@router.get("", response_model=HealthOverview)
async def get_cognition_health(window: str = Query("7d", pattern="^(7d|30d)$")) -> HealthOverview:
    return HealthOverview.model_validate(await executors.run_nav(health.overview, window))


@level_router.get("", response_model=CognitionLevel)
async def get_cognition_level() -> CognitionLevel:
    """Swarm's cognition level for the first Needs You tab (core/ingestion/cognition_level)."""
    from core.ingestion import cognition_level
    return CognitionLevel.model_validate(await executors.run_nav(cognition_level.level))


@router.post("/recheck", response_model=RecheckResponse)
async def recheck() -> RecheckResponse:
    if not await executors.run_nav(health.start_recheck):
        raise HTTPException(status_code=409, detail="A health check is already running")
    return RecheckResponse(started=True)


@router.put("/verdicts/{unit_id}", response_model=VerdictResponse)
async def set_verdict(
    body: VerdictRequest,
    request: Request,
    unit_id: str = Path(..., min_length=3, max_length=200),
) -> VerdictResponse:
    # the person's verdict is what calibrates the check: theirs only (403 otherwise)
    from core import caller_identity
    caller_identity.require_person(caller_identity.of_request(request), "giving a verdict on a sampled entry")
    if not await executors.run_nav(health.set_user_verdict, unit_id, body.verdict):
        raise HTTPException(status_code=404, detail="This entry was not sampled")
    return VerdictResponse(unit_id=unit_id, user_verdict=body.verdict)
