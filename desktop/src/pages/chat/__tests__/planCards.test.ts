/**
 * Which plan card of a chat has the list (../planCards), from the messages alone: the newest
 * full one of its plan; and does the answer keep its identity while no card's place changes
 * (a streamed token must draw no card)?
 */
import { describe, expect, it } from 'vitest';
import { renderHook } from '@testing-library/react';
import type { ContentBlock, Message } from '../../../types';
import { planCardPlaces, usePlanCardPlaces } from '../planCards';

const card = (cardId: string, planId = 'pl_1', compact = false) => ({ type: 'swarm_out_plan', cardId, planId, title: 't', did: 'sent',
  sent: [], notSent: [], dirty: [], compact, at: '' }) as ContentBlock;
const text = (s: string) => ({ type: 'text', text: s }) as ContentBlock;
const msg = (id: string, ...content: ContentBlock[]): Message => ({ id, role: 'assistant', content, timestamp: '' });
const places = (...m: Message[]) => Object.fromEntries(planCardPlaces(m));

describe('planCardPlaces', () => {
  it('opens the newest card of each plan', () => {
    expect(places(msg('1', card('a'), card('x', 'pl_2')), msg('2', text('t'), card('b')), msg('3', card('c'))))
      .toEqual({ a: 'before', x: 'open', b: 'before', c: 'open' });
  });

  it('keeps a turn’s first card open over its compact ones, wherever they stand to it', () => {
    expect(places(msg('1', card('a'), card('b', 'pl_1', true)))).toEqual({ a: 'open', b: 'after' });
    expect(places(msg('1', card('a'), card('b', 'pl_1', true)), msg('2', card('c')))).toEqual({ a: 'before', b: 'before', c: 'open' });
  });

  it('opens the last compact card of a plan that has no other', () => {
    expect(places(msg('1', card('a', 'pl_1', true), card('b', 'pl_1', true)))).toEqual({ a: 'before', b: 'open' });
  });

  it('is the same object until a place changes', () => {
    const first = msg('1', card('a'));
    const { result, rerender } = renderHook(({ m }) => usePlanCardPlaces(m), { initialProps: { m: [first, msg('2', text('h'))] } });
    const was = result.current;
    rerender({ m: [first, msg('2', text('he'))] });
    expect(result.current).toBe(was);
    rerender({ m: [first, msg('2', text('he'), card('b'))] });
    expect(Object.fromEntries(result.current)).toEqual({ a: 'before', b: 'open' });
  });
});
