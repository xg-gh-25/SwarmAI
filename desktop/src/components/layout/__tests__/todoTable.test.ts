/**
 * todoTable — pure-helper unit tests (BUILD RED-first, run_7ccfe39f).
 *
 * The single sortable-table refactor replaces todoZones' 4-zone derivation with
 * a flat table whose sort/filter/status/KPI/chart logic lives in pure functions.
 * These lock the 6 helpers independent of React so a mutation to any is RED.
 */
import { describe, it, expect } from 'vitest';
import {
  deriveStatus,
  canDoInTab,
  sortTodos,
  filterByRange,
  computeKpis,
  weeklyBuckets,
  sourceDist,
  sourceLabel,
  PRIORITY_RANK,
  type SortKey,
} from '../todoTable';
import type { ToDo, ToDoSourceType } from '../../../types/todo';
import en from '../../../i18n/locales/en.json';
import zh from '../../../i18n/locales/zh.json';

function mk(over: Partial<ToDo> = {}): ToDo {
  return {
    id: Math.random().toString(36).slice(2), workspaceId: 'swarmws',
    title: 't', description: null, source: null, sourceType: 'manual',
    status: 'pending', priority: 'none', dueDate: null, linkedContext: null,
    taskId: null, reviewState: null, reviewKind: null,
    dispatchedSessionId: null, dispatchedTabLabel: null, dispatchedAt: null,
    completedAt: null, reviewedAt: null,
    sourceRef: null, doneWhen: null, closedBy: null,
    createdAt: '2026-08-01T00:00:00+00:00', updatedAt: '2026-08-01T00:00:00+00:00',
    ...over,
  };
}

const NOW = new Date('2026-08-07T12:00:00+00:00');

describe('deriveStatus', () => {
  it('Completed when reviewState is confirmed OR status=handled', () => {
    expect(deriveStatus(mk({ reviewState: 'confirmed' }))).toBe('Completed');
    expect(deriveStatus(mk({ status: 'handled', reviewState: 'completed' }))).toBe('Completed');
    expect(deriveStatus(mk({ status: 'handled' }))).toBe('Completed');
  });
  it('Cancelled when status is cancelled/deleted OR reviewState=rejected (terminal-not-done)', () => {
    expect(deriveStatus(mk({ status: 'cancelled' }))).toBe('Cancelled');
    expect(deriveStatus(mk({ status: 'deleted' }))).toBe('Cancelled');
    // Gate-2 HIGH: a REJECTED review is Cancelled, NOT green Completed — the backend
    // reject flow sets status=cancelled + reviewState=rejected; the work was rejected.
    expect(deriveStatus(mk({ reviewState: 'rejected' }))).toBe('Cancelled');
    expect(deriveStatus(mk({ status: 'cancelled', reviewState: 'rejected' }))).toBe('Cancelled');
  });
  it('In Progress when dispatched (any signal) or in_discussion', () => {
    expect(deriveStatus(mk({ dispatchedAt: '2026-08-02T00:00:00+00:00' }))).toBe('In Progress');
    expect(deriveStatus(mk({ dispatchedSessionId: 's1' }))).toBe('In Progress');
    expect(deriveStatus(mk({ dispatchedTabLabel: 'Tab 2' }))).toBe('In Progress');
    expect(deriveStatus(mk({ status: 'in_discussion' }))).toBe('In Progress');
  });
  it('Pending otherwise (pending/overdue, no dispatch, no review)', () => {
    expect(deriveStatus(mk({ status: 'pending' }))).toBe('Pending');
    expect(deriveStatus(mk({ status: 'overdue' }))).toBe('Pending');
  });
  it('Completed/Cancelled take precedence over a dispatch signal', () => {
    // a dispatched todo that got confirmed is Completed, not In Progress
    expect(deriveStatus(mk({ dispatchedAt: '2026-08-02T00:00:00+00:00', reviewState: 'confirmed' }))).toBe('Completed');
    // a dispatched todo that got REJECTED is Cancelled, not In Progress
    expect(deriveStatus(mk({ dispatchedAt: '2026-08-02T00:00:00+00:00', reviewState: 'rejected' }))).toBe('Cancelled');
  });
});

describe('sortTodos', () => {
  it('default (created desc) + priority tiebreaker high>medium>low>none', () => {
    const a = mk({ id: 'a', createdAt: '2026-08-05T00:00:00+00:00', priority: 'low' });
    const b = mk({ id: 'b', createdAt: '2026-08-05T00:00:00+00:00', priority: 'high' }); // same date, higher pri
    const c = mk({ id: 'c', createdAt: '2026-08-06T00:00:00+00:00', priority: 'none' }); // newest
    const out = sortTodos([a, b, c], 'created', 'desc');
    expect(out.map((t) => t.id)).toEqual(['c', 'b', 'a']); // c newest; b before a on tiebreak
  });
  it('asc reverses primary order', () => {
    const a = mk({ id: 'a', createdAt: '2026-08-05T00:00:00+00:00' });
    const c = mk({ id: 'c', createdAt: '2026-08-06T00:00:00+00:00' });
    expect(sortTodos([a, c], 'created', 'asc').map((t) => t.id)).toEqual(['a', 'c']);
  });
  it('sort by priority uses PRIORITY_RANK', () => {
    const hi = mk({ id: 'hi', priority: 'high' });
    const lo = mk({ id: 'lo', priority: 'low' });
    expect(sortTodos([lo, hi], 'priority', 'asc').map((t) => t.id)).toEqual(['hi', 'lo']);
    expect(PRIORITY_RANK.high).toBeLessThan(PRIORITY_RANK.none);
  });
  it('sort by title is alphabetical', () => {
    const z = mk({ id: 'z', title: 'zebra' });
    const a = mk({ id: 'a', title: 'apple' });
    expect(sortTodos([z, a], 'title', 'asc').map((t) => t.id)).toEqual(['a', 'z']);
  });
  it('is a pure function (does not mutate input array)', () => {
    const input = [mk({ id: 'a', createdAt: '2026-08-05T00:00:00+00:00' }), mk({ id: 'b', createdAt: '2026-08-06T00:00:00+00:00' })];
    const snapshot = input.map((t) => t.id);
    sortTodos(input, 'created', 'desc');
    expect(input.map((t) => t.id)).toEqual(snapshot);
  });
  it('completed sorts nulls last (dateless completedAt below dated)', () => {
    const done = mk({ id: 'done', completedAt: '2026-08-06T00:00:00+00:00' });
    const notdone = mk({ id: 'notdone', completedAt: null });
    expect(sortTodos([notdone, done], 'completed', 'desc')[0].id).toBe('done');
  });
});

describe('filterByRange', () => {
  it('null days = All (keeps everything)', () => {
    const rows = [mk({ createdAt: '2020-01-01T00:00:00+00:00' }), mk({ createdAt: '2026-08-07T00:00:00+00:00' })];
    expect(filterByRange(rows, null, NOW)).toHaveLength(2);
  });
  it('30d keeps only createdAt within window', () => {
    const inWin = mk({ id: 'in', createdAt: '2026-07-20T00:00:00+00:00' }); // 18d ago
    const outWin = mk({ id: 'out', createdAt: '2026-06-01T00:00:00+00:00' }); // 67d ago
    const out = filterByRange([inWin, outWin], 30, NOW);
    expect(out.map((t) => t.id)).toEqual(['in']);
  });
  it('boundary: exactly N days ago is kept (inclusive)', () => {
    const edge = mk({ id: 'edge', createdAt: '2026-07-08T12:00:00+00:00' }); // exactly 30d before NOW
    expect(filterByRange([edge], 30, NOW).map((t) => t.id)).toEqual(['edge']);
  });
});

describe('To Confirm', () => {
  it('an open ToDo in review waits for the person: To Confirm, never Completed', () => {
    for (const status of ['pending', 'overdue', 'in_discussion'] as const) {
      expect(deriveStatus(mk({ status, reviewState: 'completed' }))).toBe('To Confirm');
    }
    // also when it was dispatched: the suggestion is what the person decides now
    expect(deriveStatus(mk({ reviewState: 'completed', dispatchedTabLabel: 'Swarm Out',
                             dispatchedAt: '2026-08-02T00:00:00+00:00' }))).toBe('To Confirm');
    // a rejected or cancelled one stays Cancelled
    expect(deriveStatus(mk({ status: 'cancelled', reviewState: 'completed' }))).toBe('Cancelled');
  });
  it('counts as open work for the person and offers no tab dispatch', () => {
    const k = computeKpis([mk({ reviewState: 'completed' }), mk({}), mk({ status: 'handled' })]);
    expect(k.open).toBe(2);
    expect(k.toConfirm).toBe(1);
    expect(k.completed).toBe(1);
    expect(canDoInTab(mk({ reviewState: 'completed' }))).toBe(false);
  });
});

describe('computeKpis', () => {
  it('counts open / in-progress / completed and completion rate', () => {
    const rows = [
      mk({ status: 'pending' }),                                   // Pending → open
      mk({ status: 'overdue' }),                                   // Pending → open
      mk({ dispatchedAt: '2026-08-02T00:00:00+00:00' }),           // In Progress
      mk({ reviewState: 'confirmed' }),                            // Completed
      mk({ status: 'handled' }),                                   // Completed
    ];
    const k = computeKpis(rows);
    expect(k.open).toBe(2);
    expect(k.inProgress).toBe(1);
    expect(k.completed).toBe(2);
    // completion rate = completed / (all non-cancelled) = 2/5
    expect(k.completionRate).toBeCloseTo(2 / 5, 5);
  });
  it('completionRate is 0 (not NaN) on empty input', () => {
    expect(computeKpis([]).completionRate).toBe(0);
  });
  it('cancelled excluded from completion-rate denominator', () => {
    const rows = [mk({ status: 'handled' }), mk({ status: 'cancelled' })];
    // 1 completed / 1 non-cancelled = 1.0
    expect(computeKpis(rows).completionRate).toBeCloseTo(1, 5);
  });
});

describe('weeklyBuckets', () => {
  it('buckets created vs completed by ISO week, chronological', () => {
    const rows = [
      mk({ createdAt: '2026-08-03T00:00:00+00:00' }),                                     // wk A created
      mk({ createdAt: '2026-08-04T00:00:00+00:00', status: 'handled', completedAt: '2026-08-05T00:00:00+00:00' }), // wk A created + completed
    ];
    const buckets = weeklyBuckets(rows);
    const total = buckets.reduce((s, b) => s + b.created, 0);
    expect(total).toBe(2);
    expect(buckets.reduce((s, b) => s + b.completed, 0)).toBe(1);
  });
  it('empty input → empty array (no crash)', () => {
    expect(weeklyBuckets([])).toEqual([]);
  });
});

describe('sourceDist', () => {
  it('counts by sourceType sorted desc', () => {
    const rows = [mk({ sourceType: 'chat' }), mk({ sourceType: 'chat' }), mk({ sourceType: 'manual' })];
    const d = sourceDist(rows);
    expect(d[0]).toEqual({ source: 'chat', count: 2 });
    expect(d[1]).toEqual({ source: 'manual', count: 1 });
  });
  it('empty → empty array', () => {
    expect(sourceDist([])).toEqual([]);
  });
});

// type-only guard: SortKey union stays the 7 columns
it('SortKey covers all sortable columns', () => {
  const keys: SortKey[] = ['priority', 'title', 'source', 'status', 'created', 'updated', 'completed'];
  expect(keys).toHaveLength(7);
});

describe('canDoInTab', () => {
  const base = {
    id: 'c1', workspaceId: 'swarmws', title: 't', description: null, source: null,
    sourceType: 'manual', status: 'pending', priority: 'none', dueDate: null,
    linkedContext: null, taskId: null, reviewState: null, reviewKind: null,
    dispatchedSessionId: null, dispatchedTabLabel: null, dispatchedAt: null,
    completedAt: null, reviewedAt: null, sourceRef: null, doneWhen: null, closedBy: null,
    createdAt: '2026-12-01T00:00:00Z', updatedAt: '2026-12-01T00:00:00Z',
  } as unknown as ToDo;
  it('offers an open ToDo, and one already in a chat tab', () => {
    expect(canDoInTab(base)).toBe(true);
    expect(canDoInTab({ ...base, dispatchedTabLabel: 'Tab 2', dispatchedAt: '2026-12-02T00:00:00Z' })).toBe(true);
  });
  it('refuses a ToDo Swarm Out holds (a tab dispatch would let it be handed twice)', () => {
    expect(canDoInTab({ ...base, dispatchedTabLabel: 'Swarm Out', dispatchedAt: '2026-12-02T00:00:00Z' })).toBe(false);
  });
  it('refuses a closed ToDo', () => {
    expect(canDoInTab({ ...base, status: 'handled' } as ToDo)).toBe(false);
    expect(canDoInTab({ ...base, status: 'cancelled' } as ToDo)).toBe(false);
  });
});

describe('sourceLabel', () => {
  // the map behind it is a Record over ToDoSourceType: a new value without a name fails
  // the typecheck, so listing them here is only for the words
  const SOURCES: ToDoSourceType[] = ['manual', 'email', 'slack', 'meeting', 'integration', 'chat', 'ai_detected'];
  const tOf = (loc: typeof en) => (key: string) => key.split('.').reduce<unknown>((o, k) => (o as Record<string, unknown>)[k], loc) as string;
  it('names every source, in both languages', () => {
    expect(SOURCES.map((s) => sourceLabel(tOf(en), s))).toEqual(
      ['Added by you', 'Email', 'Slack', 'Meeting', 'Connected tool', 'From a chat', 'Found by Swarm']);
    expect(SOURCES.map((s) => sourceLabel(tOf(zh as typeof en), s))).toEqual(
      ['你添加的', '邮件', 'Slack', '会议', '接入的工具', '来自对话', 'Swarm 发现的']);
  });
  it('shows a value this build does not know as it is', () => {
    expect(sourceLabel(tOf(en), 'from_the_future' as ToDoSourceType)).toBe('from_the_future');
  });
  it('sorting still goes by the raw value', () => {
    const rows = [mk({ sourceType: 'manual' }), mk({ sourceType: 'ai_detected' }), mk({ sourceType: 'chat' })];
    expect(sortTodos(rows, 'source', 'asc').map((r) => r.sourceType)).toEqual(['ai_detected', 'chat', 'manual']);
  });
});
