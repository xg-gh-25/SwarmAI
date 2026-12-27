/**
 * viewFixtures — what the backend answers the three views of the Brain page, in the shape its
 * response models have (routers/cognition_health, ingestion, eval, library_api,
 * recall_metrics_api): snake_case, as served. `served()` is one set; a test changes the part it
 * is about. `answer(data, url, params)` is a GET.
 */
const DAY = 86_400_000;
export const isoDay = (ago: number, now = Date.now()) => {
  const d = new Date(now - ago * DAY);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
};
const noon = (ago: number, minute = 0) => { const d = new Date(); d.setHours(12, minute, 0, 0); d.setDate(d.getDate() - ago); return d.getTime() / 1000; };

const entry = (title: string, type: string, ago: number | null, text: string, extra: Record<string, unknown> = {}) =>
  ({ title, meta: '', type, date: ago == null ? null : isoDay(ago), text, anchor: null, ...extra });
const evo = (id: string, label: string, ago: number, text: string, type = 'correction') =>
  entry(`${id} | ${isoDay(ago)}`, type, ago, text, { id, label, anchor: `.context/EVOLUTION.md#Corrections Captured#cand:cand-${id.toLowerCase()}.unit` });
const graph = (entries: Array<{ type: string }>) => {
  const n = new Map<string, number>();
  entries.forEach((e) => n.set(e.type, (n.get(e.type) ?? 0) + 1));
  return { nodes: [...n].map(([type, count]) => ({ type, count })), entries, total: entries.length };
};

const FILE = (name: string, tokens: number, owner: string, priority: number, extra: Record<string, unknown> = {}) =>
  ({ name, tokens, disk_tokens: tokens + 60, pct: 1, owner, priority, locked: false, health: 'fresh', health_counts: null, ...extra });
export const PER_FILE = [
  FILE('SWARMAI.md', 6287, 'system', 0, { locked: true }), FILE('IDENTITY.md', 358, 'system', 1, { locked: true }),
  FILE('SELF.md', 4991, 'system', 2, { locked: true }), FILE('SOUL.md', 6404, 'system', 2, { locked: true }),
  FILE('AGENT.md', 15488, 'system', 3), FILE('USER.md', 1133, 'user', 4), FILE('STEERING.md', 5015, 'user', 5), FILE('TOOLS.md', 7470, 'user', 6),
  FILE('MEMORY.md', 15269, 'agent', 7, { health_counts: { entries: 61, duplicate: 0 } }), FILE('EVOLUTION.md', 8190, 'agent', 8, { health_counts: { entries: 37, duplicate: 0 } }),
  FILE('TIMELINE.md', 587, 'user', 10, { disk_tokens: 71064 }),
];

const recent = (path: string, source: string, ago: number, extra: Record<string, unknown> = {}) =>
  ({ path, category: path.split('/')[1], mtime: noon(ago), size: 100, source, cdf_units: 0, title: null, ...extra });

const week = (i: number, rate: number | null, judged: number, extra: Record<string, unknown> = {}) => ({
  week: `2026-W${40 + i}`, start: `2026-${i < 5 ? '11' : '12'}-${String([2, 9, 16, 23, 30, 7, 14, 21][i]).padStart(2, '0')}`,
  sessions: judged + 2, judged, corrected: rate == null ? 0 : Math.round(judged * (1 - rate)), not_corrected_rate: rate,
  corrections: 0, repeats: 0, repeat_rate: null, record_corrected: 0, record_clean: 0, ...extra,
});
const rate = (now: number, before: number, margin: number, direction: string) => ({ now, before, difference: now - before, low: 0, high: 1, margin, direction });

const place = (key: string, group: string, useful: number, weak: number, withdraw: number, extra: Record<string, unknown> = {}) => {
  const scored = useful + weak + withdraw;
  return { key, group, target: group === 'every_turn' ? 0.95 : 0.9, scored, useful, weak, withdraw, rate: scored ? useful / scored : null, written: scored * 3, trend: [], samples: [], ...extra };
};
const none = { S1: 0, S3: 0, S4: 0, S6: 0, S7: 0, other: 0 };
const utcDay = (ago: number) => new Date(Date.now() - ago * DAY).toISOString().slice(0, 10);

export const UNIT = {
  unit_id: 'c1.unit', candidate_id: 'c1', created_at: '2026-10-30T13:50:09Z', source: 'S7', source_ref: 'session-1', kind: 'cognition', type: 'process',
  title: 'Check where units landed', text: 'Search the stores for the title.', scope: 'project:SwarmAI', state: 'written', reason: 'adds', group: 'adds',
  store: 'DDD', project: 'SwarmAI', path: 'Projects/SwarmAI/2-understanding/IMPROVEMENT.md', section: 'What Worked', moved_from: 'EVOLUTION', relation: 'adds',
  target: 'R22 quota defers units', basis: 'inferred', entry_id: null, holds: [] as string[], can_redact: true,
  redaction_anchor: 'Projects/SwarmAI/2-understanding/IMPROVEMENT.md#What Worked#cand:c1.unit' as string | null, withdrawn_as: null as string | null,
};
export const DROPPED = { ...UNIT, unit_id: 'c2.unit', candidate_id: 'c2', title: 'A lesson about another project', type: 'pitfall', scope: 'project:Elsewhere', state: 'rejected',
  reason: 'project_outside_brain', group: 'place', store: null, project: null, path: null, section: null, moved_from: null, relation: null, target: null, can_redact: false, redaction_anchor: null };
export const CORRECTION = { ...UNIT, unit_id: 'c3.unit', candidate_id: 'c3', type: 'correction', group: 'new', reason: 'new', title: "Write every reply in the user's language",
  store: 'EVOLUTION', project: null, path: '.context/EVOLUTION.md', section: 'Corrections Captured', moved_from: null, relation: null, target: null, basis: 'user', scope: 'agent',
  entry_id: 'C225', redaction_anchor: '.context/EVOLUTION.md#Corrections Captured#cand:c3.unit' };
export const CLASS_ENTRY = { ...CORRECTION, unit_id: 'c4.unit', candidate_id: 'c4', title: "Reply in the user's language", entry_id: 'C081', holds: ['C079', 'C081', 'C115'],
  redaction_anchor: '.context/EVOLUTION.md#Corrections Captured#cand:c4.unit' };
export const page = (items: unknown[], extra: Record<string, unknown> = {}) => ({ items, page: 1, page_size: 25, total: items.length, has_next: false, search_capped: false, ...extra });

export const needsYouItem = (id: string, source: string, context: Record<string, unknown>, auto: { state: string; note?: string; attempts?: number } | null, title = id, handler = 'agent') => ({
  id, source, tier: 'review', brain: null, title, summary: '', detail: '', handler, since: null, dispatch: { message: `about ${id}`, context },
  auto: auto && { at: null, session_id: null, reason: null, note: '', attempts: 0, ...auto },
});

export function served() {
  const memory = [
    entry('Rename the source of truth, not its copies', 'guideline', 2, 'A copy is written again at the next start. **Why:** the edit was lost twice. **Applies when:** a file says it is generated.', { anchor: '.context/MEMORY.md#Guidelines#cand:cand-m1.unit' }),
    entry('The shared base lands first, then the pages', 'decision', 5, '**Why:** four parts were built at once on it. **Rejected:** each page brings its own.'),
    entry('A test that never fails proves nothing', 'principle', 9, 'Take the fix out and see it go red.'),
    entry('`git stash` in a shared checkout takes other people’s work', 'pitfall', 20, 'Use a worktree. The id was <task_id>.'),
    entry('Merge, then check what the merge took back', 'pitfall', 21, 'x'), entry('Read the log after the process', 'process', 22, 'x'), entry('One writer per file', 'model', 30, 'x'),
  ];
  const evolution = [
    evo('C261', 'Say where a number comes from', 0, '**Correction in the person’s words:** “which week is this?” Every number carries its unit and its window.'),
    evo('C260', 'Do not ask what you can look up', 1, 'I asked for a path that was in the repository. **Why:** it cost an hour.'),
    evo('K014', 'Reading a long log from its end', 12, 'Start at the failure and go up.', 'competence'),
    evo('C231', 'Reply in the language of the last message', 15, 'x', 'class'),
    ...[1, 2, 3, 4, 5].map((i) => evo(`C22${i}`, `An older correction ${i}`, 20 + i, 'x')),
  ];
  const rules = [
    entry('Short messages', 'rule', 6, 'Draft the short form first.', { meta: 'Standing Rules', anchor: '.context/STEERING.md#Standing Rules#cand:cand-r1.unit' }),
    entry('Never deploy on a Friday.', 'rule', null, '', { meta: 'Standing Rules' }),
  ];
  return {
    memory: graph(memory), evolution: graph(evolution), rules: graph(rules),
    archivesMemory: { files: [{ name: 'MEMORY-archive-2026-10.md', bytes: 9, period: '2026-10', entry_count: 700 }, { name: 'MEMORY-archive-2026-09.md', bytes: 9, period: '2026-09', entry_count: 102 }], total_files: 2, source: 'memory' },
    archivesEvolution: { files: [{ name: 'EVOLUTION-archive-2026-11.md', bytes: 9, period: '2026-11', entry_count: 100 }], total_files: 1, source: 'evolution' },
    archiveHits: { results: [] as unknown[], q: '', source: 'memory' },
    lite: {
      token_block: { total_tokens: PER_FILE.reduce((n, f) => n + f.tokens, 0), disk_tokens: 144415, budget: 133000, warning_threshold: 133000, emergency_threshold: 172000, over_budget: false, per_file: PER_FILE } as Record<string, unknown> | null,
      governance_pending_count: 1,
      north_star: { at: '2026-11-24T08:43:06+00:00', measures: { cdf: { every_turn: { MEMORY: [15269, 15018], EVOLUTION: [8190, 7673] }, every_turn_days: { MEMORY: 7, EVOLUTION: 7 } } } } as Record<string, unknown> | null,
    },
    native: { source: 'native', root: 'Knowledge/', category_count: 2, categories: [{ name: 'Designs', file_count: 12, total_bytes: 34_000_000 }, { name: 'Notes', file_count: 5830, total_bytes: 8000 }] },
    recent: {
      window_days: 7, count: 7, this_week: 7, last_week: 126, by_source: { cdf: 2, chat: 3, job: 2 },
      items: [
        recent('Knowledge/Library/uv.md', 'cdf', 0, { cdf_units: 4 }),
        recent('Knowledge/Designs/2026-12-27-places.md', 'chat', 0, { title: 'Needs You, All Chats, Outputs and Brain as full pages' }),
        recent('Knowledge/JobResults/2026-11-23-smoke-canary.md', 'job', 1),
        recent('Knowledge/Notes/flock-is-unreliable-cand-67f29fddef1c-unit.md', 'cdf', 1, { cdf_units: 1 }),
        recent('Knowledge/Reports/a.md', 'chat', 2), recent('Knowledge/Designs/plan.md', 'chat', 4),
        recent('Knowledge/DailyActivity/2026-11-19.md', 'job', 5),
      ],
    },
    mounts: { count: 2, registry_ready: true, mounts: [
      { id: 'm1', path: '/Users/x/repos/foo', kind: 'code', health: 'fresh', enabled: true, last_synced: new Date(Date.now() - 2 * DAY).toISOString().slice(0, 19).replace('T', ' ') },
      { id: 'm2', path: '/Users/x/Desktop/Decks', kind: 'docs', health: 'stale', enabled: true, last_synced: new Date(Date.now() - 25 * DAY).toISOString().slice(0, 19).replace('T', ' ') },
    ] } as { count: number; registry_ready: boolean; mounts: unknown[] },
    libraryHealth: { generated_at: 1, root: 'Knowledge/', clean: true, findings: [] } as Record<string, unknown>,
    found: { query: 'uv', scope: 'GLOBAL', count: 3, hits: [
      { domain: 'library', title: 'uv: the lock file', source: 'Knowledge/Library/uv.md', content: 'uv sync', mount_id: null },
      { domain: 'library', title: 'Setup with uv', source: '/Users/x/Desktop/Decks/setup.md', content: 'uv', mount_id: 'm2' },
      { domain: 'codeintel', title: 'run_uv', source: 'core/uv.py', content: '', mount_id: null },
    ] } as Record<string, unknown>,
    level: {
      weeks: [week(0, 0.56, 41), week(1, 0.74, 35), week(2, 0.64, 44), week(3, 0.58, 38), week(4, 0.5, 40), week(5, 0.57, 51), week(6, 0.36, 47), week(7, 0.42, 31, { corrections: 126, repeats: 50, repeat_rate: 0.4 })],
      marks: [{ at: '2026-12-09T12:00:00', kind: 'governance', label: 'SOUL' }], covered_from: null, latest: null, earliest: null,
      trend: {
        weeks: 4, now: { from: 'W44', to: 'W47', judged: 169, corrected: 93, rate: 0.55, compared: 160, even_rate: 0.54 },
        before: { from: 'W40', to: 'W43', judged: 158, corrected: 65, rate: 0.41, compared: 150, even_rate: 0.41 },
        by_length: [], difference: 0.13, low: 0.02, high: 0.24, margin: 11, direction: 'worse' as string | null, min_judged: 10,
      } as Record<string, unknown> | null,
      messages: { weeks: 4, messages: 2744, before_messages: 1782, corrections: rate(29.1, 25.4, 5.3, 'same'), repeats: rate(4.7, 2, 1.1, 'worse') } as Record<string, unknown> | null,
      audit: { month: '2026-12', baseline: false, total: 45, outcomes: { 事先没有: 31, 有但没送到: 8, 送到仍犯: 4, 'DDD 内容过时': 2 }, previous: null } as Record<string, unknown> | null,
      used: { used_rate: 0.06, mature_written: 3120, mature_used: 187, window_days: 14 },
      agreement: { corrected_total: 14, corrected_agreed: 13, clean_total: 0, clean_agreed: 0 },
    },
    health: {
      window: '7d', generated_at: '2026-12-26T09:00:00+00:00' as string | null, running: false,
      value: {
        rate: 0.927 as number | null, target: 0.95, scored: 396, trend: [{ week: 'W49', rate: 0.88, scored: 80 }, { week: 'W50', rate: 0.91, scored: 96 }, { week: 'W51', rate: 0.927, scored: 110 }],
        destinations: [
          place('MEMORY', 'every_turn', 4, 0, 0), place('EVOLUTION', 'every_turn', 95, 1, 0), place('TIMELINE', 'every_turn', 101, 5, 2),
          place('DDD', 'on_demand', 92, 3, 2),
          place('GENERAL', 'on_demand', 47, 5, 7, { samples: [
            { unit_id: 'g1.unit', title: 'A note about where a build stood', project: 'Taskei', verdict: 'withdraw', klass: 'status', reason_en: 'Only says how far it was.', reason_zh: '只说了进行到哪。', user_verdict: null, written_at: '2026-12-25T08:00:00+00:00' },
            { unit_id: 'g2.unit', title: 'Retries need a budget', project: null, verdict: 'useful', klass: null, reason_en: 'It holds anywhere.', reason_zh: '到处都成立。', user_verdict: 'weak', written_at: '2026-12-25T08:00:00+00:00' }] }),
          place('REFERENCE', 'other', 32, 3, 1),
        ],
      },
      used: { used_rate: 0.06, mature_written: 3120, mature_used: 187, window_days: 14 },
      checks: [
        { id: 'C1', status: 'pass', value: { missing: 0, sessions: 51 }, requirement: '0' },
        { id: 'C3', status: 'fail', value: { invalid: 7, units: 100 }, requirement: '<= 5%' },
        { id: 'C8', status: 'fail', value: { alarms: 3 }, requirement: '0' },
        { id: 'C10', status: 'no_data', value: { used: 0, written: 0 }, requirement: '> 0' },
      ],
      checks_trend: [],
      cost: { cdf_usd: 248, system_usd: 2060, share: 0.12, unpriced_calls: 2, per_useful_usd: 0.07,
        features: [{ feature: 'cdf.s7', usd: 180, calls: 420, avg_usd: 0.43 }, { feature: 'cdf.s4', usd: 60, calls: 90, avg_usd: 0.67 }],
        days: [0, 1, 2, 3, 4, 5, 6].map((i) => ({ day: `2026-12-${21 + i}`, system_usd: 200 + i * 40, cdf_usd: 20 + i * 5 })) },
      reading: { en: { seen: ['Most entries hold.'], why: ['Written right after the work.'], suggest: ['Ask if it still holds.'] }, zh: { seen: ['大多数有用。'], why: ['刚做完就写下。'], suggest: ['多问一句还成立吗。'] },
        at: '2026-12-26T09:00:00+00:00', input_hash: 'h', model: 'm', basis: { scored: 396, checks: 3, window: '7d' } } as Record<string, unknown> | null,
      reading_failed: false, agreement: { judged_by_person: 12, agreed: 10, rate: 0.83 },
      carried_by: { C4: ['stalled'], C8: ['poison', 'summary_failed', 'relation_skipped'] },
    },
    landed: {
      window: '7d', since: '', total: 20,
      series: Array.from({ length: 7 }, (_, i) => (i === 6 ? { bucket: utcDay(0), captured: 20, learned: 10, reinforced: 3, not_kept: 7, learned_by_source: { ...none, S4: 6, S7: 4 } }
        : { bucket: utcDay(6 - i), captured: 0, learned: 0, reinforced: 0, not_kept: 0, learned_by_source: none })),
      previous: { captured: 16, learned: 5, reinforced: 3, not_kept: 8 } as Record<string, number> | null,
      totals: { new: 4, adds: 6, reinforced: 3, not_kept: 7, waiting: 0 }, groups: { new: 4, adds: 6, reinforced: 3, known: 5, place: 2 }, reasons: {}, sources: { S7: 12, S4: 8 },
      steps: { captured: 20, basic_dropped: 0, place_dropped: 2, moved: 3, reinforced: 3, known: 5, withdrawn: 1, older: 0, written: 10 },
      landed: [
        { store: 'DDD', project: 'SwarmAI', path: 'Projects/SwarmAI/2-understanding/TECH.md', written: 6, reinforced: 2 },
        { store: 'DDD', project: 'SwarmAI', path: 'Projects/SwarmAI/2-understanding/IMPROVEMENT.md', written: 3, reinforced: 1 },
        { store: 'DDD', project: 'GitHub_Community', path: 'Projects/GitHub_Community/2-understanding/PROJECT.md', written: 1, reinforced: 0 },
        // only confirmed: it learned nothing new, so it is named with the idle ones
        { store: 'DDD', project: 'AIDLC', path: 'Projects/AIDLC/2-understanding/TECH.md', written: 0, reinforced: 1 },
        { store: 'EVOLUTION', project: null, path: '.context/EVOLUTION.md', written: 1, reinforced: 0 },
        { store: 'COMMON_DDD', project: 'Taskei', path: 'Knowledge/Library/taskei.md', written: 2, reinforced: 0 },
      ],
      moved: [{ from: 'EVOLUTION', to: 'DDD', count: 3 }], attention: [] as unknown[],
      store_bytes: 522 * 1024 * 1024, oldest_at: '2026-09-01T00:00:00Z', learned_sources: { ...none, S4: 6, S7: 4 }, learned_refs: { ...none, S4: 3, S7: 2 },
      brains: ['AIDLC', 'GitHub_Community', 'SwarmAI', 'gbrain'],
    },
    units: page([UNIT, DROPPED]),
    detail: { candidate: {}, envelope: {}, units: [{ unit_id: 'c1.unit' }], writes: [{ unit_id: 'c1.unit', open_file: '/ws/Projects/SwarmAI/2-understanding/IMPROVEMENT.md' }], relations: [], detail_offset: 0, has_more: false, next_offset: null, paged_fields: [] },
    flow: { window: '7d', since: '', total_units: 20, denominator_units: 20, written_rate: 0.5, reinforced_rate: 0.1, rejected_rate: 0.3, outcomes: {}, extraction_coverage: { S7: { attempts: 9, zero_unit_attempts: 1, units_emitted: 12, units_invalid: 2 } },
      link_status: {}, same_origin_reroute_count: 0, lanes: {}, sources: {}, states: {}, reasons: {} },
    stats: { days: 365, rows: [{ utc_day: '2026-12-15', state: 'written', units: 40 }, { utc_day: '2026-12-22', state: 'reinforced', units: 9 }] },
    store: { lanes: { session: { backlog: 2, oldest_wait_seconds: 7200 } }, events: [], last_cleanup_at: null, inbox_count: 1, inbox_bytes: 100, memory_bytes: 88 * 1024, evolution_bytes: 54 * 1024,
      llm_by_source: [{ utc_day: utcDay(0), source: 'S7', calls: 12, input_tokens: 900_000, output_tokens: 300_000 }],
      review: { agent_self_written: 2, agent_self_withdrawn: 0, agent_self_withdrawn_rate: 0, by_type: { code: { reviews: 1, units: 2, invalid: 0 }, files: { reviews: 0, units: 0, invalid: 0 }, conversation: { reviews: 3, units: 4, invalid: 1 } } } },
    recall: {
      window_days: 7,
      contexts: { session_prompt: { runs: 102, hits: 90, prev_runs: 65, prev_hits: 59 }, session_followup: { runs: 247, hits: 213, prev_runs: 158, prev_hits: 135 }, session_ddd: { runs: 77, hits: 52, prev_runs: 38, prev_hits: 30 } } as Record<string, unknown>,
      stores: { projects: { brains: 9, entries: 5727 }, general: { files: 104 }, sessions: 289 as number | null, archives: { files: 13, entries: 902 } },
    },
    attention: { counts: { blocking: 0, review: 4, person: 0, agent: 4 }, items: [
      needsYouItem('cdf_health:C3', 'cdf_health', { kind: 'cdf_health', check: 'C3' }, { state: 'running' }),
      needsYouItem('cdf_health:dest:GENERAL', 'cdf_health', { kind: 'cdf_health', dest: 'GENERAL' }, { state: 'not_resolved', note: 'The cause is in what is asked for.', attempts: 3 }),
      needsYouItem('ingestion:summary_failed', 'ingestion', { kind: 'summary_failed', event_id: 4 }, { state: 'queued' }, 'Month summary keeps failing'),
      needsYouItem('ingestion:relation_skipped', 'ingestion', { kind: 'relation_skipped', event_id: 5 }, { state: 'resolved' }, 'A link was skipped'),
    ] as unknown[] },
  };
}
export type Served = ReturnType<typeof served>;

const ROUTES: Array<[RegExp, (s: Served, url: string) => unknown]> = [
  [/brain-graph\?source=(\w+)/, (s, u) => (u.endsWith('memory') ? s.memory : u.endsWith('evolution') ? s.evolution : s.rules)],
  [/archive-list/, (s, u) => (u.endsWith('memory') ? s.archivesMemory : s.archivesEvolution)],
  [/archive-search/, (s, u) => (u.includes('source=memory') ? s.archiveHits : { results: [] })],
  [/context-health\/lite/, (s) => s.lite], [/recall\/knowledge/, (s) => s.recall],
  [/library\/native/, (s) => s.native], [/library\/recent/, (s) => s.recent], [/library\/mounts/, (s) => s.mounts], [/library\/health/, (s) => s.libraryHealth], [/library\/search/, (s) => s.found],
  [/ingestion\/cognition-level/, (s) => s.level], [/ingestion\/cognition-health/, (s) => s.health], [/ingestion\/landed/, (s) => s.landed], [/ingestion\/units/, (s) => s.units],
  [/ingestion\/items\//, (s) => s.detail], [/ingestion\/flow/, (s) => s.flow], [/ingestion\/stats/, (s) => s.stats], [/ingestion\/health/, (s) => s.store], [/attention/, (s) => s.attention],
];

/** What a GET of `url` answers; undefined for one no view makes. */
export const answer = (s: Served, url: string): unknown => ROUTES.find(([re]) => re.test(url))?.[1](s, url);
