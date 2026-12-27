/**
 * cancelMessage (docs/design/2026-10-24-chat-steer.md D9): what a cancel does to the
 * tabs, the input box and the notices, for each answer of the server.
 *
 * Methodology: the real MessageStore per tab; the server's answer, the input box and the
 * notices are recorded.
 */
import { describe, it, expect, beforeEach } from 'vitest';
import { cancelMessage, type CancelMessageDeps } from '../cancelMessage';
import { messageStoreRegistry } from '../../../stores/MessageStore';
import type { UnifiedTab } from '../../../hooks/useUnifiedTabState';
import type { Message, UnifiedAttachment } from '../../../types';

type Answer = Awaited<ReturnType<CancelMessageDeps['cancelPending']>>;
const file = { id: 'f1', name: 'a.png' } as unknown as UnifiedAttachment;
const bubble = (over: Partial<Message> = {}): Message => ({ id: 'local-s', role: 'user', timestamp: '',
  content: [{ type: 'text', text: 'the first 200 characters' }], metadata: { client_id: 'local-s' }, steerWaiting: true, ...over });

function setup(answer: Answer | Error, over: Partial<Message> = {}, tabs: Record<string, Partial<UnifiedTab>> = { A: {} }) {
  const map = new Map(Object.entries(tabs).map(([id, t]) => [id, { id, sessionId: 'S', ...t } as unknown as UnifiedTab]));
  for (const id of map.keys()) messageStoreRegistry.getOrCreate(id, { sessionId: 'S' }).append(bubble(over));
  const back: unknown[] = []; const notices: string[] = []; const asked: unknown[] = [];
  const d: CancelMessageDeps = {
    tabs: map,
    store: (id) => messageStoreRegistry.get(id),
    cancelPending: async (...a) => { asked.push(a); if (answer instanceof Error) throw answer; return answer; },
    giveBack: (id, m) => { back.push([id, m]); },
    notice: (_t, _s, n) => { notices.push(n.message); },
    sync: () => {},
    t: ((k: string) => `<${k}>`) as never,
  };
  const shown = (id: string) => messageStoreRegistry.get(id)!.messages.map((m) => m.id);
  return { d, map, back, notices, asked, shown };
}

beforeEach(() => { for (const id of ['A', 'B', 'C']) messageStoreRegistry.get(id)?.replace([]); });

describe('cancelMessage', () => {
  it('taken back: gone from every tab of the session, text and files back in this tab', async () => {
    const h = setup({ result: 'cancelled', text: 'server', blocks: 2 }, {}, {
      A: { _steerLocal: new Map([['local-s', 1]]), _serverSteering: [{ clientId: 'local-s', preview: '' }] },
      B: { _sentDrafts: new Map([['local-s', { text: 'as typed ', attachments: [file] }]]) },
      C: { sessionId: 'other' },
    });
    await cancelMessage(h.d, 'A', 'local-s');
    expect(h.asked).toEqual([['S', 'local-s']]);
    expect([h.shown('A'), h.shown('B'), h.shown('C')]).toEqual([[], [], ['local-s']]);
    expect(h.back).toEqual([['A', { text: 'as typed ', attachments: [file] }]]);
    expect(h.notices).toEqual([]);
    const a = h.map.get('A')!;
    expect([a._steerLocal!.size, a._serverSteering, a._cancelledCids!.has('local-s')]).toEqual([0, [], true]);
    expect(h.map.get('B')!._sentDrafts!.size).toBe(0);
  });

  it('a message this window did not send: the whole text from the server, its files to attach again', async () => {
    const h = setup({ result: 'cancelled', text: 'the whole long text', blocks: 2 });
    await cancelMessage(h.d, 'A', 'local-s');
    expect(h.back).toEqual([['A', { text: 'the whole long text', attachments: [] }]]);
    expect(h.notices).toHaveLength(1);
    const older = setup({ result: 'cancelled' });   // a Hive that does not send the text
    await cancelMessage(older.d, 'A', 'local-s');
    expect(older.back).toEqual([['A', { text: 'the first 200 characters', attachments: [] }]]);
    expect(older.notices).toEqual([]);
  });

  it('only files, no text: the placeholder does not go into the input box', async () => {
    const h = setup({ result: 'cancelled' }, { content: [{ type: 'text', text: '[Attachments]' }] });
    await cancelMessage(h.d, 'A', 'local-s');
    expect(h.back).toEqual([['A', { text: '', attachments: [] }]]);
  });

  it.each(['claimed', 'missing'] as const)('already read (%s): it stays, and a notice says so', async (result) => {
    const h = setup({ result });
    await cancelMessage(h.d, 'A', 'local-s');
    expect(h.shown('A')).toEqual(['local-s']);
    expect(h.back).toEqual([]);
    expect(h.notices).toEqual(['<chat.steer.alreadyRead>']);
  });

  it('a queued message being sent keeps its own words; no answer: try again', async () => {
    const queued = { steerWaiting: undefined, isQueued: true };
    const h = setup({ result: 'claimed' }, queued);
    await cancelMessage(h.d, 'A', 'local-s');
    expect(h.notices).toEqual(['<chat.queued.alreadySending>']);
    const f = setup(new Error('503'), queued);
    await cancelMessage(f.d, 'A', 'local-s');
    expect([f.notices, f.shown('A').length > 0, f.back]).toEqual([['<chat.queued.cancelFailed>'], true, []]);
  });
});
