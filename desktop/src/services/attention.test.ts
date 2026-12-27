/**
 * The attention client's reading of who an item waits on (backend handler_of): an item the
 * backend marks "agent" is Swarm's; anything else, a missing field included (an older
 * backend), is the person's; the person's and Swarm's counts follow the items when the
 * backend sends none.
 */
import { describe, it, expect, vi } from 'vitest';

const apiGet = vi.fn();
vi.mock('./api', () => ({ default: { get: (...a: unknown[]) => apiGet(...a) } }));

import { attentionService } from './attention';

const raw = (handler?: string, since?: string | null) => ({
  id: `x:${handler ?? 'none'}`, source: 'job', tier: 'blocking', brain: null, title: 't',
  ...(handler === undefined ? {} : { handler }), ...(since === undefined ? {} : { since }),
});

describe('attentionService.fetchAttention', () => {
  it('keeps the backend split and its counts', async () => {
    apiGet.mockResolvedValueOnce({ data: { items: [raw('agent', '2026-11-24T02:00:00+00:00'), raw('person', null)],
      counts: { blocking: 2, review: 0, person: 1, agent: 1 } } });
    const r = await attentionService.fetchAttention();
    expect(r.items.map((i) => i.handler)).toEqual(['agent', 'person']);
    expect(r.items[0].since).toBe('2026-11-24T02:00:00+00:00');
    expect(r.items[1].since).toBeNull();
    expect(r.counts).toEqual({ blocking: 2, review: 0, person: 1, agent: 1 });
  });

  it("an older backend's items, or an unknown handler, are the person's, and the counts follow", async () => {
    apiGet.mockResolvedValueOnce({ data: { items: [raw(), raw('robot'), raw('agent')], counts: { blocking: 3, review: 0 } } });
    const r = await attentionService.fetchAttention();
    expect(r.items.map((i) => i.handler)).toEqual(['person', 'person', 'agent']);
    expect(r.counts.person).toBe(2);
    expect(r.counts.agent).toBe(1);
  });

  it("how Swarm carries an item reads as auto; a missing or unknown state is null", async () => {
    apiGet.mockResolvedValueOnce({ data: { items: [
      { ...raw('agent'), id: 'a', auto: { state: 'running', at: '2026-11-24T02:00:00+00:00', note: '', session_id: 's1',
        attempts: 1, reason: null } },
      { ...raw('agent'), id: 'b', auto: { state: 'resolved', at: null, note: 'ok', session_id: null,
        clears_at: '2027-01-01T14:36:00+00:00' } },
      { ...raw('person'), id: 'e', auto: { state: 'person', at: null, note: 'sign in', session_id: 's2', attempts: 3,
        reason: 'account' } },
      { ...raw('agent'), id: 'f', auto: { state: 'not_resolved', at: null, note: 'x', session_id: null, attempts: 3,
        reason: 'budget_spent' } },
      { ...raw('agent'), id: 'c', auto: { state: 'failed' } },
      { ...raw('agent'), id: 'd' },
    ] } });
    const r = await attentionService.fetchAttention();
    expect(r.items.map((i) => i.auto)).toEqual([
      { state: 'running', at: '2026-11-24T02:00:00+00:00', note: '', sessionId: 's1', attempts: 1, reason: null, clearsAt: null },
      { state: 'resolved', at: null, note: 'ok', sessionId: null, attempts: 0, reason: null,
        clearsAt: '2027-01-01T14:36:00+00:00' },
      { state: 'person', at: null, note: 'sign in', sessionId: 's2', attempts: 3, reason: 'account', clearsAt: null },
      { state: 'not_resolved', at: null, note: 'x', sessionId: null, attempts: 3, reason: null, clearsAt: null },
      null,
      null,
    ]);
  });
});
