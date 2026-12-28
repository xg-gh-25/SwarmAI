/**
 * navBadges — each place's nav key counts what waits on the person there. Bots: the sum of the
 * known attention_counts; none while unread. (Swarm Out's number: swarmOutCounts.test.tsx, and
 * against its page swarm-out/home/__tests__/runsView.test.tsx.)
 */
import { describe, it, expect } from 'vitest';
import type { BotCard } from '../../services/bots';
import { botsWaiting } from './navBadges';

const bot = (id: string, attention_count: number | null | undefined) =>
  ({ id, name: id, attention_count }) as BotCard;

describe('botsWaiting', () => {
  it('sums each Bot\'s known count; one whose count is unknown adds nothing', () => {
    expect(botsWaiting([bot('inbox', 3), bot('review', 2), bot('other', null), bot('old', undefined)])).toBe(5);
  });
  it('nothing read: no badge; nothing waiting: 0 (the card shows none)', () => {
    expect(botsWaiting(undefined)).toBeUndefined();
    expect(botsWaiting([bot('inbox', 0)])).toBe(0);
  });
});
