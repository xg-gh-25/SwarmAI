/**
 * todo — the rules of the person's own list: a ToDo's state, the order it is listed in, when it
 * is due, what was finished lately, where it may go, its source's name, and that an edit of its
 * next step loses nothing else it carries.
 */
import { describe, it, expect } from 'vitest';
import {
  deriveStatus,
  canDoInTab,
  dueDay,
  dueState,
  endOfDay,
  mergeRows,
  mergeWorkPacket,
  orderOpen,
  settledWithin,
  sourceLabel, waitOf,
  withSwarmOut,
} from '../todo';
import type { ToDo, ToDoSourceType } from '../../../../types/todo';
import en from '../../../../i18n/locales/en.json';
import zh from '../../../../i18n/locales/zh.json';

function mk(over: Partial<ToDo> = {}): ToDo {
  return {
    id: Math.random().toString(36).slice(2), workspaceId: 'swarmws',
    title: 't', description: null, source: null, sourceType: 'manual',
    status: 'pending', priority: 'none', dueDate: null, linkedContext: null,
    taskId: null, reviewState: null, reviewKind: null,
    dispatchedSessionId: null, dispatchedTabLabel: null, dispatchedAt: null,
    completedAt: null, reviewedAt: null,
    sourceRef: null, doneWhen: null, closedBy: null, closedByJudge: null, owner: 'person',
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

describe('orderOpen', () => {
  const now = new Date(2026, 7, 7, 12);
  const ids = (rows: ToDo[]) => orderOpen(rows, now).map((t) => t.id);
  it('what is late or due within a week first, by its day; then by priority, the newest first', () => {
    expect(ids([
      mk({ id: 'low', priority: 'low' }), mk({ id: 'old', priority: 'medium', createdAt: '2026-08-01T00:00:00+00:00' }),
      mk({ id: 'new', priority: 'medium', createdAt: '2026-08-05T00:00:00+00:00' }), mk({ id: 'high', priority: 'high' }),
      mk({ id: 'far', priority: 'high', dueDate: '2026-12-31', createdAt: '2026-07-01T00:00:00+00:00' }), mk({ id: 'soon', priority: 'low', dueDate: '2026-08-10' }),
      mk({ id: 'late', priority: 'low', dueDate: '2026-08-01' }),
    ])).toEqual(['late', 'soon', 'high', 'far', 'new', 'old', 'low']);
  });
  it('what somebody already works on comes last, whatever its priority and day', () => {
    expect(ids([mk({ id: 'with', priority: 'high', dueDate: '2026-08-01', dispatchedTabLabel: 'Swarm Out' }), mk({ id: 'mine', priority: 'low' })])).toEqual(['mine', 'with']);
    // and among those, the one that is late first
    expect(ids([mk({ id: 'no day', priority: 'high', dispatchedTabLabel: 'x' }), mk({ id: 'late', priority: 'low', dueDate: '2026-08-01', dispatchedTabLabel: 'x' })])).toEqual(['late', 'no day']);
  });
  it('leaves the rows it was given as they are', () => {
    const rows = [mk({ id: 'a', priority: 'low' }), mk({ id: 'b', priority: 'high' })];
    orderOpen(rows, now);
    expect(rows.map((t) => t.id)).toEqual(['a', 'b']);
  });
});

describe('when it is due', () => {
  const now = new Date(2026, 7, 7, 12);
  it('is a day: a bare date as written, a time with a zone in the person\'s own zone', () => {
    expect(dueDay(mk({ dueDate: '2026-12-31' }))).toBe('2026-12-31');
    expect(dueDay(mk({ dueDate: '2026-12-31T00:00:00' }))).toBe('2026-12-31');
    // written by the form for this day, read back as this day in any zone
    expect(dueDay(mk({ dueDate: endOfDay('2026-12-31') }))).toBe('2026-12-31');
    // a bare date as the backend gives it back: that day, west of Greenwich too
    for (const v of ['2026-12-31T00:00:00Z', '2026-12-31T00:00:00+00:00', '2026-12-31T00:00:00.000Z']) expect(dueDay(mk({ dueDate: v }))).toBe('2026-12-31');
    expect(dueDay(mk())).toBe('');
    expect(dueDay(mk({ dueDate: 'tomorrow' }))).toBe('');
  });
  it('today is not late yet; a week away is soon', () => {
    const at = (dueDate: string) => dueState(mk({ dueDate }), now);
    expect([at('2026-08-06'), at('2026-08-07'), at('2026-08-14'), at('2026-08-15')]).toEqual(['late', 'soon', 'soon', 'later']);
    expect(dueState(mk(), now)).toBeNull();
  });
});

describe('mergeRows', () => {
  it('one row per ToDo, the newer of two, and none that was deleted', () => {
    const rows = mergeRows([mk({ id: 'a', title: 'old' }), mk({ id: 'x', status: 'deleted' })],
      [mk({ id: 'a', title: 'new', updatedAt: '2026-08-02T00:00:00+00:00' }), mk({ id: 'b' })]);
    expect(rows.map((t) => [t.id, t.title])).toEqual([['a', 'new'], ['b', 't']]);
  });
});

describe('mergeWorkPacket', () => {
  it('changes what it is given and keeps every other key, known or not', () => {
    const had = { next_step: 'old', files: ['a.ts'], commits: ['abc'], notes: 'keep', later_key: { x: 1 } };
    expect(JSON.parse(mergeWorkPacket(JSON.stringify(had), { next_step: 'new' }))).toEqual({ ...had, next_step: 'new' });
  });
  it('an emptied only key is sent as "", which is stored (undefined would be dropped)', () => {
    expect(mergeWorkPacket(JSON.stringify({ next_step: 'old' }), { next_step: '' })).toBe('');
  });
});

describe('settledWithin', () => {
  const day = (iso: string) => ({ completedAt: iso, updatedAt: '2026-08-07T00:00:00+00:00', status: 'handled' as const });
  it('null days = all of them', () => {
    expect(settledWithin([mk(day('2020-01-01T00:00:00+00:00')), mk(day('2026-08-07T00:00:00+00:00'))], null, NOW)).toHaveLength(2);
  });
  it('goes by when it was completed, not when it was made or last touched; exactly N days ago is kept', () => {
    const rows = [
      mk({ id: 'in', ...day('2026-07-20T00:00:00+00:00'), createdAt: '2025-01-01T00:00:00+00:00' }),
      mk({ id: 'edge', ...day('2026-07-08T12:00:00+00:00') }),   // exactly 30 days before NOW
      mk({ id: 'out', ...day('2026-07-08T11:59:00+00:00') }),
    ];
    expect(settledWithin(rows, 30, NOW).map((t) => t.id)).toEqual(['in', 'edge']);
  });
  it('one with no completion time (a cancelled ToDo) goes by its last change', () => {
    const rows = [mk({ id: 'in', status: 'cancelled', updatedAt: '2026-08-01T00:00:00+00:00' }),
      mk({ id: 'out', status: 'cancelled', updatedAt: '2026-05-01T00:00:00+00:00' })];
    expect(settledWithin(rows, 30, NOW).map((t) => t.id)).toEqual(['in']);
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
  it('offers no tab dispatch', () => {
    expect(canDoInTab(mk({ reviewState: 'completed' }))).toBe(false);
  });
});

it('why one waits for the person: done, the rest is theirs, or its date passed', () => {
  const w = (wp: object | null) => waitOf(mk({ reviewState: 'completed', linkedContext: wp && JSON.stringify(wp) }));
  expect([w(null), w({ review_suggested_by: 'swarm' }), w({ review_suggested_by: 'close_judge' }), w({ review_suggested_then: 'expire' })]).toEqual(['done', 'done', 'yours', 'lapsed']);
});

describe('canDoInTab', () => {
  const base = {
    id: 'c1', workspaceId: 'swarmws', title: 't', description: null, source: null,
    sourceType: 'manual', status: 'pending', priority: 'none', dueDate: null,
    linkedContext: null, taskId: null, reviewState: null, reviewKind: null,
    dispatchedSessionId: null, dispatchedTabLabel: null, dispatchedAt: null,
    completedAt: null, reviewedAt: null, sourceRef: null, doneWhen: null, closedBy: null, closedByJudge: null, owner: 'person',
    createdAt: '2026-12-01T00:00:00Z', updatedAt: '2026-12-01T00:00:00Z',
  } as unknown as ToDo;
  it('offers an open ToDo, and one already in a chat tab', () => {
    expect(canDoInTab(base)).toBe(true);
    expect(canDoInTab({ ...base, dispatchedTabLabel: 'Tab 2', dispatchedAt: '2026-12-02T00:00:00Z' })).toBe(true);
  });
  it('refuses a ToDo Swarm Out holds (a tab dispatch would let it be handed twice)', () => {
    const held = { ...base, dispatchedTabLabel: 'Swarm Out', dispatchedAt: '2026-12-02T00:00:00Z' };
    expect(canDoInTab(held)).toBe(false);
    expect(withSwarmOut(held)).toBe(true);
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
});
