/**
 * The backend of the Brain page's tests: `api` (services/api) answers from `backend`, in the
 * shapes of GET /ddd/…. Imports no app module: `vi.mock('services/api')` loads this file while
 * the app is still loading.
 */
import { vi } from 'vitest';
import type { BrainDetail, BrainHit, BrainSummary, GeneralBrain, KnowledgeItem } from '../../../../services/ddd';

export const hoursAgo = (h: number) => new Date(Date.now() - h * 3_600_000).toISOString();

export const brain = (name: string, entries: number, week = 0, extra: Partial<BrainSummary> = {}): BrainSummary => ({
  name, kind: 'knowledge', lifecycleStage: 'GROW',
  sectionsPresent: { identity: true, knowledge: true, gates: false, capabilities: false, delivery: true, refresher: true },
  health: { pending: 0, liveRun: false, lastChangeRelative: '2h ago' }, pendingBySource: {},
  typeCounts: { guideline: entries, pitfall: 0, decision: 0, model: 0, process: 0, principle: 0, correction: 0 },
  description: `What ${name} is about`, learnedWeek: week, projectAgentStatus: 'ready', setupState: 'ready', setupProgress: null, setupParked: null, ...extra,
} as BrainSummary);

export const general = (extra: Partial<GeneralBrain> = {}): GeneralBrain => ({
  name: 'General', description: 'What belongs to no project', library: { files: 52, bytes: 1000 }, projectAgentStatus: 'ready', shadowed: false,
  learnedWeek: 3, entries: 90, ...extra,
} as GeneralBrain);

export const hit = (title: string, extra: Partial<BrainHit> = {}): BrainHit => ({
  title, text: `${title}, in full.`, type: 'decision', store: 'brain', brain: 'SwarmAI', doc: 'PROJECT.md', section: 'Recent Decisions',
  path: 'Projects/SwarmAI/2-understanding/PROJECT.md', line: 12, date: hoursAgo(2), archived: false,
  anchor: `Projects/SwarmAI/2-understanding/PROJECT.md#Recent Decisions#${title}`, ...extra,
});

export const item = (title: string, extra: Partial<KnowledgeItem> = {}): KnowledgeItem => ({
  anchor: `TECH#${title}`, unit_id: title, doc: 'TECH.md', path: 'Projects/SwarmAI/2-understanding/TECH.md', section: 'Architecture', type: 'decision', layer: 'cognitive',
  title, text: `- [decision] **${title}** Pack only what changed.`, written_at: hoursAgo(3), collected: false, source: 'S7', source_ref: 'sess-1', adds_to: null, ...extra,
} as KnowledgeItem);

export const detail = (name = 'SwarmAI', extra: Partial<BrainDetail> = {}): BrainDetail => ({
  name, kind: 'knowledge', specs: [], hasCodeIntel: false, hasSpecs: false, setupState: 'ready', pendingBySource: {},
  health: { escalationPending: 0, recall: { value: null, experimental: true } },
  sections: ([['identity', ['AGENTS.md']], ['knowledge', ['2-understanding/PRODUCT.md', '2-understanding/TECH.md']], ['gates', []], ['capabilities', ['4-capabilities/s_ship-it', '4-capabilities/experts']],
    ['delivery', ['bindings.yaml']], ['refresher', ['REFRESHER.md']]] as const).map(([key, files]) => ({
    key, num: '①', label: key, ownGovern: 'OWN', curator: 'Owner', entries: key === 'knowledge' ? [{ title: 'x', entryType: 'decision', section: 's', source: '', file: 'f' }] : [],
    members: files.map((path) => ({ path, gitStatus: 'clean', mtime: '5h ago' })), completeNotBroken: !files.length })),
  projectAgent: null, ...extra,
} as BrainDetail);

type Answer = unknown | ((params: Record<string, unknown>) => unknown);
/** What the backend answers, by path; a function sees the query. Thrown or an Error: it fails. */
export const backend: Record<string, Answer> = {};
/** Every request made, "GET /path?a=b". */
export const asked: string[] = [];

export function resetBackend(brains: BrainSummary[] = [brain('SwarmAI', 700, 40), brain('AIDLC', 120)], g: GeneralBrain | null = general()) {
  for (const k of Object.keys(backend)) delete backend[k];
  asked.length = 0;
  Object.assign(backend, {
    '/ddd/brains': { brains, pinned: ['SwarmAI'], general: g },
    '/ddd/brain/recent': (p: Record<string, unknown>) => (p.brain ? { decisions: [], week_by_doc: {} } : { decisions: [], corrections: [] }),
    '/ddd/brain/search': (p: Record<string, unknown>) => ({ query: p.q, items: [], unread: [] }),
    '/eval/context-health/lite': { token_block: { per_file: [{ name: 'MEMORY.md', health_counts: { entries: 61 } }, { name: 'EVOLUTION.md', health_counts: { entries: 37 } }] }, governance_pending_count: 0, north_star: null },
    '/library/recent': { window_days: 7, count: 5, items: [] },
    '/pipelines/analytics': { overall: null, trend: [], by_project: [] },
    '/ddd/runner-agent': { projectAgent: null },
  });
  for (const b of brains) {
    backend[`/ddd/brains/${b.name}`] = detail(b.name);
    backend[`/ddd/brains/${b.name}/local-roots`] = { localRoots: [] };
  }
}

/** The `api` of services/api. */
export const api = {
  get: vi.fn(async (path: string, opts?: { params?: Record<string, unknown> }) => {
    const params = opts?.params ?? {};
    asked.push(`GET ${path}${Object.keys(params).length ? `?${new URLSearchParams(params as Record<string, string>)}` : ''}`);
    if (!(path in backend)) throw new Error(`no answer for ${path}`);
    const a = backend[path];
    const out = typeof a === 'function' ? await (a as (p: typeof params) => unknown)(params) : a;
    if (out instanceof Error) throw out;
    return { data: out };
  }),
  post: vi.fn(async (path: string, body?: unknown) => {
    asked.push(`POST ${path} ${JSON.stringify(body)}`);
    const a = backend[`POST ${path}`];
    const out = typeof a === 'function' ? await (a as (p: unknown) => unknown)(body) : a;
    if (out instanceof Error) throw out;
    return { data: out ?? {} };
  }),
  put: vi.fn(), delete: vi.fn(), patch: vi.fn(),
};
