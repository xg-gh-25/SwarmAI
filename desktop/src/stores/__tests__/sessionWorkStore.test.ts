/**
 * What the daemon last said about each session (stores/sessionWorkStore).
 *
 * Questions: does an older answer never replace a newer one, whichever channel brought it;
 * does a whole read drop what it does not list, except what began after it was sent; does
 * a failed read keep the answers but mark them; are the tasks read from the wire.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createSessionWorkStore, toSessionWork } from '../sessionWorkStore';

const answer = (seq: number, work: boolean, at = 100) =>
  toSessionWork({ activity: 'idle', activity_seq: seq, background_work: work, background_tasks: [] }, undefined, at);

describe('sessionWorkStore', () => {
  let store: ReturnType<typeof createSessionWorkStore>;
  beforeEach(() => { store = createSessionWorkStore(); });
  const of = (sid: string) => store.get().bySession.get(sid);

  it('drops an older answer from either channel', () => {
    store.apply('s', answer(5, true));
    store.apply('s', answer(4, false));
    expect(of('s')?.work).toBe(true);
    store.applySnapshot({ s: answer(4, false) }, 200);
    expect(of('s')?.work).toBe(true);
    store.apply('s', answer(6, false));
    expect(of('s')?.work).toBe(false);
  });

  it('the same seq from a read sent earlier is older; a read sent before the last one applied changes nothing', () => {
    store.apply('s', answer(5, false, 300));
    store.applySnapshot({ s: answer(5, true, 200) }, 200);
    expect(of('s')?.work).toBe(false);
    store.applySnapshot({ s: answer(5, false, 400) }, 400);
    store.applySnapshot({}, 350);
    store.fail(350);
    expect([of('s')?.work, store.get().failedAt]).toEqual([false, 0]);
  });

  it('the same answer after a failed read, or one that was asked for, is announced', () => {
    const l = vi.fn();
    store.applySnapshot({ s: answer(1, false, 1) }, 1);
    store.fail(2);
    store.subscribe(l);
    store.apply('s', answer(1, false, Date.now() + 10));
    expect(l).toHaveBeenCalledTimes(1);
    store.applySnapshot({ s: answer(1, false, Date.now() + 20) }, Date.now() + 20);
    l.mockClear();
    const t = Date.now() + 100;
    store.want(t);
    store.applySnapshot({ s: answer(1, false, t - 50) }, t - 50);   // a read already out lands first
    expect(l).not.toHaveBeenCalled();
    store.applySnapshot({ s: answer(1, false, t) }, t);
    expect(l).toHaveBeenCalledTimes(1);
  });

  it('the same activity said again without the prompt keeps the prompt', () => {
    const entry = { waitingInput: true, pendingQuestion: { toolUseId: 'q', questions: [] } } as never;
    store.apply('s', toSessionWork({ activity: 'waiting_input', activity_seq: 5 }, entry));
    store.apply('s', toSessionWork({ activity: 'waiting_input', activity_seq: 5 }));
    expect(of('s')?.prompt?.waiting).toBe(true);
    store.apply('s', toSessionWork({ activity: 'streaming', activity_seq: 6 }));
    expect(of('s')?.prompt).toBeUndefined();
  });

  it('a whole read drops a session it does not list, not one that began after it was sent', () => {
    store.apply('old', answer(1, true, 100));
    store.apply('new', answer(1, true, 300));
    store.applySnapshot({}, 200);
    expect(store.get().loaded).toBe(true);
    expect([of('old'), of('new')?.work]).toEqual([undefined, true]);
  });

  it('a failed read keeps the answers and is over with the next one', () => {
    store.applySnapshot({ s: answer(1, false) }, 0);
    store.fail();
    expect(store.get().failedAt).toBeGreaterThan(0);
    expect(of('s')?.work).toBe(false);
    store.applySnapshot({ s: answer(1, false) }, 0);
    expect(store.get().failedAt).toBe(0);
  });

  it('notifies only on a change', () => {
    const l = vi.fn();
    store.applySnapshot({ s: answer(1, false, 1) }, 0);
    store.subscribe(l);
    store.applySnapshot({ s: answer(1, false, 2) }, 1);
    store.apply('s', answer(1, false, 3));
    expect(l).not.toHaveBeenCalled();
    store.apply('s', answer(1, true, 4));
    expect(l).toHaveBeenCalledTimes(1);
  });

  it('reads the tasks, and says nothing about work an older backend does not name', () => {
    const w = toSessionWork({ activity: 'idle', activity_seq: 1, background_work: true,
      background_tasks: [{ id: 't', tool_use_id: 'toolu', title: 'npm  run\nbuild' }, { nope: 1 }, null] });
    expect(w.tasks).toEqual([{ id: 't', toolUseId: 'toolu', title: 'npm run build' }]);
    expect(toSessionWork({ activity: 'idle', activity_seq: 1 }).work).toBeUndefined();
    expect(toSessionWork({ relay_connected: false }).unreachable).toBe(true);
  });
});
