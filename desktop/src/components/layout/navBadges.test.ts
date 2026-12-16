/**
 * navBadges — each surface's nav card counts what waits on the person there (Needs You
 * holds no pipeline run, Bot or Swarm Out run). Properties:
 * - Pipelines: this machine's runs only, by the overlay's "N for you" rule (a run asking
 *   a question or a confirmation; a stopped run is not "for you"); none while unread;
 * - Bots: the sum of the known attention_counts; the Inbox's replies counted once, through
 *   the Inbox Bot's count when it is known, else from /inbox/counts; none while unread.
 */
import { describe, it, expect } from 'vitest';
import type { BotCard } from '../../services/bots';
import type { PipelineAnalytics } from '../../services/pipelines';
import { botsWaiting, pipelineWaiting } from './navBadges';

const bot = (id: string, attention_count: number | null | undefined, o: Partial<BotCard> = {}) =>
  ({ id, name: id, attention_count, ...o }) as BotCard;

describe('botsWaiting', () => {
  it('sums each Bot\'s known count; the Inbox Bot\'s already holds the replies', () => {
    expect(botsWaiting([bot('inbox', 3), bot('review', 2)], 2)).toBe(5);
  });
  it('a Bot whose count is unknown adds nothing', () => {
    expect(botsWaiting([bot('inbox', 1), bot('review', null)], 1)).toBe(1);
  });
  it('the replies come from the Inbox counts when no Inbox Bot count holds them', () => {
    expect(botsWaiting([], 4)).toBe(4);                                   // no Inbox Bot listed
    expect(botsWaiting([bot('review', 2)], 4)).toBe(6);
    expect(botsWaiting([bot('inbox', null), bot('review', 2)], 4)).toBe(6); // its count unknown
    expect(botsWaiting([bot('inbox', 1, { draft: true })], 4)).toBe(5);     // a draft is 1, whatever waits
    expect(botsWaiting(undefined, 4)).toBe(4);                            // the list could not be read
  });
  it('nothing read: no badge; nothing waiting: 0 (the card shows none)', () => {
    expect(botsWaiting(undefined, undefined)).toBeUndefined();
    expect(botsWaiting([bot('inbox', 0)], 0)).toBe(0);
    expect(botsWaiting([bot('inbox', 0)], undefined)).toBe(0);
  });
});

const run = (o: Record<string, unknown>) => ({
  id: 'run_x', requirement: 'Req', status: 'completed', profile: 'full', progress: '8/8', cycleTimeMin: 20,
  tokensActual: null, createdAt: '2026-10-31T10:00:00Z', updatedAt: '2026-10-31T10:20:00Z', pauseKind: null,
  needsYou: false, landedAs: null, checkpointReason: null, ownerSessionId: 'owner-1', notLanded: false,
  reportPath: null, auditCard: null, finishedAt: '2026-10-31T10:20:00Z', activeS: null, billedTokens: null,
  costUsd: null, humanDecisions: 0, interventions: null, landing: 'landed', notLandedReason: null, rework: 0, audit: [], ...o,
});
const analytics = (runs: Record<string, unknown>[][]): PipelineAnalytics => ({
  overall: {} as PipelineAnalytics['overall'], trend: [],
  byProject: runs.map((r, i) => ({ project: `P${i}`, runs: r })) as unknown as PipelineAnalytics['byProject'],
});

describe('pipelineWaiting', () => {
  const A = analytics([
    [run({ id: 'done' }),
      run({ id: 'ask', status: 'paused', pauseKind: 'decision', needsYou: true, landing: null }),
      run({ id: 'drop', status: 'abandoned', needsYou: true, landing: null })],
    [run({ id: 'stop', status: 'paused', pauseKind: 'stopped', checkpointReason: 'user_stop', needsYou: true, landing: null }),
      run({ id: 'lost', status: 'paused', pauseKind: 'stopped', checkpointReason: 'session_lost', needsYou: true, landing: null }),
      run({ id: 'going', status: 'running', landing: null, finishedAt: null })],
  ]);

  it("counts only the person's own: a run's question and a run they stopped", () => {
    // the dropped run and the one whose tab closed are Swarm's to carry (its list)
    expect(pipelineWaiting(A)).toBe(2);
  });
  it('none while the analytics are unread; 0 when nothing waits', () => {
    expect(pipelineWaiting(undefined)).toBeUndefined();
    expect(pipelineWaiting(analytics([[run({ id: 'done' })]]))).toBe(0);
  });
});
