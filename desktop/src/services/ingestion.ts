/**
 * Cognitive Distillation Flow API client.
 *
 * All backend snake_case payloads pass through the single `mapIngestionValue`
 * mapper before typed data reaches the dashboard.
 *
 * Key exports: `ingestionService`, `mapIngestionValue`, and Flow data types.
 */
import api from './api';

export type IngestionWindow = '24h' | '7d' | '30d';
/** The unit list also takes `all`: one scope's entries whatever their age (a scope is required). */
export type UnitWindow = IngestionWindow | 'all';
/** The sources the bars name on their own (backend flow_view.SOURCE_GROUPS); the rest are `other`. */
export type SourceGroup = 'S1' | 'S3' | 'S4' | 'S6' | 'S7' | 'other';

export interface FlowOverview {
  window: IngestionWindow;
  since: string;
  totalUnits: number;
  denominatorUnits: number;
  writtenRate: number;
  reinforcedRate: number;
  rejectedRate: number;
  outcomes: Record<string, number>;
  extractionCoverage: Record<string, { attempts: number; zeroUnitAttempts: number; unitsEmitted: number; unitsInvalid: number }>;
  linkStatus: Record<string, number>;
  sameOriginRerouteCount: number;
  lanes: Record<string, number>;
  sources: Record<string, number>;
  states: Record<string, number>;
  reasons: Record<string, number>;
}

/** Where kept units landed (one store / project / file). */
export interface LandedRow { store: string; project: string | null; path: string | null; written: number; reinforced: number }
export interface MovedRow { from: string; to: string; count: number }
/** An anomaly worth a person's look; the view phrases it by `code`. */
export interface FlowAttention { code: string; count?: number | null; example?: string | null; bytes?: number | null; since?: string | null }

/** One bucket of the window's trend (an hour for 24h, a day for 7d / 30d; UTC prefix). */
export interface TrendPoint {
  bucket: string; captured: number; learned: number; reinforced: number; notKept: number;
  /** What was learned in the bucket, per source; sums to `learned`. */
  learnedBySource: Record<SourceGroup, number>;
}

/** GET /ingestion/landed — what the Cognition flow view shows first (backend flow_view.py). */
export interface LandedOverview {
  window: IngestionWindow;
  since: string;
  total: number;
  series: TrendPoint[];
  /** The window before, for the change; null when the store does not reach that far. */
  previous: Omit<TrendPoint, 'bucket' | 'learnedBySource'> | null;
  totals: { new: number; adds: number; reinforced: number; notKept: number; waiting: number };
  groups: Record<string, number>;
  reasons: Record<string, Record<string, number>>;
  sources: Record<string, number>;
  steps: { captured: number; basicDropped: number; placeDropped: number; moved: number; reinforced: number; known: number; withdrawn: number; older: number; written: number };
  landed: LandedRow[];
  moved: MovedRow[];
  attention: FlowAttention[];
  storeBytes: number;
  /** The oldest item still in the store (the 30-day cleanup keeps it younger than that). */
  oldestAt: string | null;
  /** What was learned in the window, per source. */
  learnedSources: Record<SourceGroup, number>;
  /** How many distinct origins (commits, runs, sessions) it came from, per source. */
  learnedRefs: Record<SourceGroup, number>;
  /** The workspace's project Brains by name, so one that learned nothing can be named. */
  brains: string[];
}

export type UnitOutcome = 'all' | 'new' | 'adds' | 'reinforced' | 'not_kept' | 'waiting';
export type UnitPlace = 'every_turn' | 'project' | 'general';

export interface UnitFilters {
  window: UnitWindow;
  outcome: UnitOutcome;
  place?: UnitPlace;
  source?: string;
  store?: string;
  project?: string;
  path?: string;
  /** Where the unit really landed starts with this (case-sensitive): one project's files. */
  pathPrefix?: string;
  keyword?: string;
}

/** One unit as a person reads it (GET /ingestion/units). */
export interface FlowUnit {
  unitId: string;
  candidateId: string;
  createdAt: string;
  source: string;
  sourceRef: string;
  kind: string;
  type: string | null;
  title: string;
  text: string;
  scope: string | null;
  state: string;
  reason: string | null;
  /** The decision step behind the outcome (flow_view.reason_group). */
  group: string;
  store: string | null;
  project: string | null;
  path: string | null;
  section: string | null;
  movedFrom: string | null;
  relation: 'same' | 'adds' | null;
  target: string | null;
  basis: string | null;
  /** The entry's visible number (an Evolution C/K number), when it has one. */
  entryId: string | null;
  /** The numbers a class entry holds (its Holds line). */
  holds: string[];
  /** Whether the person can withdraw it; the anchor POST /ingestion/redact takes. */
  canRedact: boolean;
  redactionAnchor: string | null;
  /** Already taken out of its file: withdrawn / overridden / closed / done. */
  withdrawnAs: string | null;
}

export interface UnitsPage { items: FlowUnit[]; page: number; pageSize: number; total: number; hasNext: boolean; searchCapped: boolean }

export interface IngestionDetail {
  candidate: Record<string, unknown>;
  envelope: Record<string, unknown>;
  units: Array<Record<string, unknown>>;
  writes: Array<Record<string, unknown>>;
  relations: Array<Record<string, unknown>>;
  detailOffset: number;
  hasMore: boolean;
  nextOffset: number | null;
  pagedFields: string[];
}

export interface IngestionStats {
  days: number;
  rows: Array<Record<string, unknown>>;
}

export interface LlmSourceDay {
  utcDay: string;
  source: string;
  calls: number;
  inputTokens: number;
  outputTokens: number;
}

export interface ReviewTypeStats {
  reviews: number;
  units: number;
  invalid: number;
}

/** After-session review metrics (docs/design/2026-10-29-cdf-session-review.md §12). */
export interface ReviewHealth {
  byType: Record<'code' | 'files' | 'conversation', ReviewTypeStats>;
  agentSelfWritten: number;
  agentSelfWithdrawn: number;
  agentSelfWithdrawnRate: number | null;
}

export interface IngestionHealth {
  lanes: Record<string, { backlog: number; oldestWaitSeconds: number | null }>;
  events: Array<Record<string, unknown>>;
  lastCleanupAt: string | null;
  inboxCount: number;
  inboxBytes: number;
  memoryBytes: number;
  evolutionBytes: number;
  llmBySource: LlmSourceDay[];
  review?: ReviewHealth;
}

/** GET /ingestion/cognition-health — the Health tab (backend core/ingestion/health.py). */
export type HealthWindow = '7d' | '30d';
export type HealthVerdict = 'useful' | 'weak' | 'withdraw';
export type CheckStatus = 'pass' | 'fail' | 'no_data';
export interface WeekRate { week: string; rate: number | null; scored: number }
export interface HealthSample {
  unitId: string; title: string; project: string | null; verdict: HealthVerdict; klass: string | null;
  reasonEn: string; reasonZh: string; userVerdict: HealthVerdict | null; writtenAt: string;
}
export interface HealthDestination {
  key: string; group: 'every_turn' | 'on_demand' | 'other'; target: number; scored: number;
  useful: number; weak: number; withdraw: number; rate: number | null; written: number;
  trend: WeekRate[]; samples: HealthSample[];
}
export interface HealthCheck { id: string; status: CheckStatus; value: Record<string, number | string> | null; requirement: string }
export interface HealthCostFeature { feature: string; usd: number; calls: number; avgUsd: number | null }
export interface HealthReadingPart { seen: string[]; why: string[]; suggest: string[] }
export interface CognitionHealth {
  window: HealthWindow; generatedAt: string | null; running: boolean;
  value: { rate: number | null; target: number; scored: number; trend: WeekRate[]; destinations: HealthDestination[] };
  used: { usedRate: number | null; matureWritten: number; matureUsed: number; windowDays: number };
  checks: HealthCheck[];
  checksTrend: Array<{ at: string; passed: number; measured: number; total: number }>;
  cost: {
    cdfUsd: number; systemUsd: number; share: number | null; unpricedCalls: number; perUsefulUsd: number | null;
    features: HealthCostFeature[]; days: Array<{ day: string; systemUsd: number; cdfUsd: number }>;
  };
  reading: { en: HealthReadingPart; zh: HealthReadingPart; at: string; inputHash: string; model: string;
    basis: { scored: number; checks: number; window: string } } | null;
  readingFailed: boolean;
  agreement: { judgedByPerson: number; agreed: number; rate: number | null };
  /** Check id → the Needs You item kinds that carry it (backend health.CARRIED_BY_KINDS:
   *  C8's alarm kinds, C4's stall); every other row is carried by its own cdf_health item. */
  carriedBy: Record<string, string[]>;
}

/** GET /ingestion/cognition-level — Swarm's cognition level (backend core/ingestion/cognition_level.py). */
export interface LevelWeek {
  week: string; start: string; sessions: number; judged: number; corrected: number;
  notCorrectedRate: number | null; corrections: number; repeats: number; repeatRate: number | null;
  recordCorrected: number; recordClean: number;
}
/** One window of the trend: pooled weeks, ``rate`` the plain corrected share, ``evenRate``
 *  the corrected share at the length mix both windows are weighted to (over ``compared`` of
 *  the judged sessions; null with too few to compare). */
export interface TrendWindow {
  from: string; to: string; judged: number; corrected: number; rate: number | null;
  compared: number; evenRate: number | null;
}
/** The corrected share's trend, computed once by the backend (cognition_level.trend): the
 *  last four weeks pooled against the four before, compared at equal session length
 *  (``byLength``: the bands), with a 95% interval of the difference of the even rates.
 *  `direction` is better / worse only when the interval excludes zero; null with too few. */
export interface LevelTrend {
  weeks: number; now: TrendWindow; before: TrendWindow; difference: number | null;
  byLength: Array<{ from: number; to: number | null;
    now: { judged: number; corrected: number }; before: { judged: number; corrected: number } }>;
  low: number | null; high: number | null; margin: number | null;
  direction: 'better' | 'worse' | 'same' | null; minJudged: number;
}
/** A count per 100 of the person's messages, the last four weeks against the four before
 *  (backend message_rate.rates); all null with too few labelled conversations. */
export interface MessageRate {
  now: number | null; before: number | null; difference: number | null; low: number | null; high: number | null;
  margin: number | null; direction: 'better' | 'worse' | 'same' | null;
}
export interface CognitionLevelData {
  weeks: LevelWeek[];
  trend: LevelTrend | null;
  messages: { weeks: number; messages: number; beforeMessages: number; corrections: MessageRate; repeats: MessageRate } | null;
  marks: Array<{ at: string; kind: string; label: string }>;
  coveredFrom: string | null;
  latest: LevelWeek | null;
  earliest: LevelWeek | null;
  audit: { month: string; baseline: boolean; outcomes: Record<string, number>; total: number;
    previous: { month: string; outcomes: Record<string, number>; total: number; baseline?: boolean } | null } | null;
  used: { usedRate: number | null; matureWritten: number; matureUsed: number; windowDays: number };
  agreement: { correctedTotal: number; correctedAgreed: number; cleanTotal: number; cleanAgreed: number };
}

function camelKey(key: string): string {
  return key.replace(/_([a-z])/g, (_, letter: string) => letter.toUpperCase());
}

export function mapIngestionValue<T>(value: unknown): T {
  if (Array.isArray(value)) return value.map((entry) => mapIngestionValue(entry)) as T;
  if (value !== null && typeof value === 'object') {
    return Object.fromEntries(Object.entries(value as Record<string, unknown>)
      .map(([key, entry]) => [camelKey(key), mapIngestionValue(entry)])) as T;
  }
  return value as T;
}

async function getMapped<T>(path: string, params?: Record<string, unknown>): Promise<T> {
  const response = await api.get(path, { params });
  return mapIngestionValue<T>(response.data);
}

export const ingestionService = {
  flow: (window: IngestionWindow) => getMapped<FlowOverview>('/ingestion/flow', { window }),
  landed: (window: IngestionWindow) => getMapped<LandedOverview>('/ingestion/landed', { window }),
  units: (filters: UnitFilters, page: number, pageSize = 25) => getMapped<UnitsPage>('/ingestion/units', {
    window: filters.window, outcome: filters.outcome, place: filters.place, source: filters.source,
    store: filters.store, project: filters.project, path: filters.path, path_prefix: filters.pathPrefix,
    keyword: filters.keyword?.trim() || undefined, page, page_size: pageSize,
  }),
  detail: (id: string, offset = 0) => getMapped<IngestionDetail>(
    `/ingestion/items/${encodeURIComponent(id)}`, { offset }),
  stats: (range = 30) => getMapped<IngestionStats>('/ingestion/stats', { range }),
  health: () => getMapped<IngestionHealth>('/ingestion/health'),
  cognitionLevel: () => getMapped<CognitionLevelData>('/ingestion/cognition-level'),
  cognitionHealth: (window: HealthWindow) => getMapped<CognitionHealth>('/ingestion/cognition-health', { window }),
  recheckHealth: async () => {
    const response = await api.post('/ingestion/cognition-health/recheck');
    return mapIngestionValue<{ started: boolean }>(response.data);
  },
  setHealthVerdict: async (unitId: string, verdict: HealthVerdict) => {
    const response = await api.put(`/ingestion/cognition-health/verdicts/${encodeURIComponent(unitId)}`,
      { verdict });
    return mapIngestionValue<{ unitId: string; userVerdict: HealthVerdict }>(response.data);
  },
  redact: async (anchor: string, reason: string) => {
    const response = await api.post('/ingestion/redact', { anchor, reason });
    return mapIngestionValue<{ revision: string }>(response.data);
  },
};
