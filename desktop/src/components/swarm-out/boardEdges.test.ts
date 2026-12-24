/**
 * Two runs the board used to show wrongly or not at all (found reviewing the calm run view).
 *
 * Questions:
 *  - is a run awaiting acceptance with no live session and nothing but "open session" to
 *    offer still on the board (a live card) when it came back more than a day ago?
 *  - does an ended run that waits on the person (its records go soon, unsettled) say so on
 *    its track's chip, as its card's amber does?
 */
import { describe, it, expect } from 'vitest';
import type { SwarmOutRun } from '../../services/swarmOut';
import { boardParts, waitsOnPerson } from './runReview';
import { dispatchTrack } from './track';

const NOW = Date.parse('2026-12-24T12:00:00Z');
const at = (h: number) => new Date(NOW - h * 3600_000).toISOString();
const run = (over: Partial<SwarmOutRun>): SwarmOutRun => ({
  dispatch_id: 'd1', hive_id: 'h1', hive: 'explorer', session_id: 's1', title: 't', origin: 'swarm-out', sent_at: at(50),
  state: 'stopped', state_reason: 'idle', result: null, why: null, needs_person: null, ...over,
} as SwarmOutRun);

describe('runs the board shows', () => {
  it('an old run awaiting acceptance with nothing to do here stays a live card', () => {
    const r = run({ stage: 'awaiting', actions: [{ key: 'open_session', primary: false }], result: { ended_at: at(30) } as never });
    expect(waitsOnPerson(r)).toBe(false);
    expect(boardParts([r], [], NOW).live.map((x) => x.dispatch_id)).toEqual(['d1']);
  });

  it('an ended run whose records go soon is "you" on its chip, as on its card', () => {
    const r = run({ stage: 'accepted', cleanup_soon: true, settle: { code: 'none', why_not: [], settled: null } });
    expect(waitsOnPerson(r)).toBe(true);
    expect(dispatchTrack(r).kind).toBe('you');
    expect(dispatchTrack({ ...r, cleanup_soon: false }).kind).toBe('done');
  });
});
