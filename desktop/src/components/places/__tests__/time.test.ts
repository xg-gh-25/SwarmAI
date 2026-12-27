/** relativeTime: minutes, hours, days, then the date; empty when it cannot be read. */
import { expect, it } from 'vitest';
import { relativeTime } from '../time';

it('relativeTime says how long ago, then the date', () => {
  const NOW = new Date(2026, 8, 30, 12, 0).getTime();
  const at = (min: number) => relativeTime(new Date(NOW - min * 60_000).toISOString(), NOW);
  expect([at(0), at(5), at(180), at(2 * 1440), at(10 * 1440)]).toEqual(['now', '5m', '3h', '2d', '2026-09-20']);
  expect(relativeTime('not-a-date', NOW)).toBe('');
});
