/**
 * P1 SSOT extraction (Canvas refactor) — the pure predicate that de-duplicates the
 * 4 inline kind filters (D2), and the rail's display order.
 *
 * isRailKind(kind): does a review-verdict kind belong in the OUTPUTS rail?
 *   drop process + source (mid-run coding edit); keep content/knowledge/
 *   source-final/external-diff/external-nodiff; undefined (older backend) → keep.

 */
import { describe, it, expect } from 'vitest';
import { isRailKind } from '../railSsot';

describe('isRailKind — SSOT for OUTPUTS rail membership', () => {
  it('keeps content and knowledge', () => {
    expect(isRailKind('content')).toBe(true);
    expect(isRailKind('knowledge')).toBe(true);
  });
  it('keeps source-final (pipeline-finish PR batch)', () => {
    expect(isRailKind('source-final')).toBe(true);
  });
  it('keeps the new external kinds', () => {
    expect(isRailKind('external-diff')).toBe(true);
    expect(isRailKind('external-nodiff')).toBe(true);
  });
  it('drops process (machine noise) and source (mid-run coding edit)', () => {
    expect(isRailKind('process')).toBe(false);
    expect(isRailKind('source')).toBe(false);
  });
  it('keeps undefined kind (older-backend migration, no regression)', () => {
    expect(isRailKind(undefined)).toBe(true);
  });
});

describe('railOrder (super-canvas L4): newest firstSeen first, A/M is not a sort key', () => {
  const r = (path: string, firstSeen: number, change?: 'new' | 'upd', extra: Record<string, unknown> = {}) =>
    ({ path, absolutePath: `/ws/${path}`, fileName: path, operation: 'written', firstSeen, count: 1, change, ...extra });
  it('orders by firstSeen desc, drops process/source kinds and Activity rows', async () => {
    const { railOrder } = await import('../railSsot');
    const written = [
      r('a-new-old.md', 1, 'new'), r('m-upd-newest.md', 5, 'upd'), r('b-new-mid.md', 3, 'new'),
      r('proc.md', 9, 'new', { kind: 'process' }), r('daily.md', 8, undefined, { role: 'Activity' }),
    ];
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    expect(railOrder({ written } as any).map((f) => f.path)).toEqual(['m-upd-newest.md', 'b-new-mid.md', 'a-new-old.md']);
    expect(railOrder(undefined)).toEqual([]);
  });
});
