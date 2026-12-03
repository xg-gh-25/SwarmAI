/**
 * todoHandOff: a dispatched ToDo goes to the conductor (the Swarm Out session), never
 * needs a free tab, sends its packet once even on a double click, and reports the
 * outcome. With no conductor session the caller puts it into the Swarm Out input (null).
 */
import { describe, expect, it, vi } from 'vitest';
import { conductorDraft, handOffTodo, type HandOffDeps } from './todoHandOff';
import type { ToDo } from '../../types/todo';

const todo = { id: 'todo-1', title: 'Fix the flaky walk' } as ToDo;

function deps(handOff: HandOffDeps['handOff']): HandOffDeps {
  return { handOff, packet: (t) => `packet of ${t.title}`, done: vi.fn(), failed: vi.fn(), inFlight: new Set() };
}

const settle = () => new Promise((r) => setTimeout(r, 0));

describe('handOffTodo', () => {
  it('sends the packet to the conductor session and keeps the overlay open', async () => {
    const d = deps(vi.fn().mockResolvedValue({ queued: true }));
    expect(handOffTodo(todo, 'sess-swarm-out', d)).toBe(false);
    expect(d.handOff).toHaveBeenCalledWith('todo-1', 'sess-swarm-out', 'packet of Fix the flaky walk');
    await settle();
    expect(d.done).toHaveBeenCalledWith(true);
    expect(d.failed).not.toHaveBeenCalled();
    expect(d.inFlight.size).toBe(0);
  });

  it('with no conductor session, leaves it to the caller', () => {
    const d = deps(vi.fn());
    expect(handOffTodo(todo, undefined, d)).toBeNull();
    expect(d.handOff).not.toHaveBeenCalled();
  });

  it('a second click while one is in flight sends nothing more', async () => {
    let finish: (v: { queued: boolean }) => void = () => {};
    const d = deps(vi.fn(() => new Promise<{ queued: boolean }>((r) => { finish = r; })));
    handOffTodo(todo, 'sess', d);
    expect(handOffTodo(todo, 'sess', d)).toBe(false);
    expect(d.handOff).toHaveBeenCalledTimes(1);
    finish({ queued: false });
    await settle();
    expect(d.done).toHaveBeenCalledWith(false);
    handOffTodo(todo, 'sess', d);                       // done: it may be sent again
    expect(d.handOff).toHaveBeenCalledTimes(2);
  });

  it('a hand-off the session did not take is reported and can be retried', async () => {
    const d = deps(vi.fn().mockRejectedValue(Object.assign(new Error('503'), { response: { status: 503 } })));
    handOffTodo(todo, 'sess', d);
    await settle();
    expect(d.failed).toHaveBeenCalledWith(false);
    expect(d.done).not.toHaveBeenCalled();
    expect(d.inFlight.has('todo-1')).toBe(false);
  });
});

it('a ToDo Swarm Out already has is reported as such', async () => {
  const d = deps(vi.fn().mockRejectedValue(Object.assign(new Error('409'), { response: { status: 409 } })));
  handOffTodo(todo, 'sess', d);
  await settle();
  expect(d.failed).toHaveBeenCalledWith(true);
});

describe('conductorDraft', () => {
  it('names the ToDo and the request, then the packet the person reads before sending', () => {
    const text = conductorDraft(todo, 'Fix the flaky walk\n\nNext step: rerun');
    expect(text.split('\n')[0]).toBe('Dispatched ToDo todo-1: the person asked for this ToDo to be solved '
      + 'end to end and its result reported on it (s_swarm-out, "A dispatched ToDo").');
    expect(text.endsWith('\n\nFix the flaky walk\n\nNext step: rerun')).toBe(true);
  });
});
