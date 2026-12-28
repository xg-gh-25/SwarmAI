/**
 * Which of a chat's plan cards is the newest of its plan (contract docs/design/
 * 2026-12-28-swarm-out-and-settings.md, "The plan card in a chat"): read from the messages
 * alone, so no card waits for its plan to know its shape. Whoever lays out a chat's messages
 * provides it (TabView, a chat read on a page); a card with no place given is open.
 *
 *  - ``open``: the newest full card of its plan, the one with the list. A plan with only
 *    compact cards (the second card of a turn) opens the last of them;
 *  - ``before``: an earlier card, one line;
 *  - ``after``: a compact card under the open one, one line too: its list is above it.
 *
 * The map keeps its identity until a card's place changes, so a streamed token draws no card.
 *
 * @exports planCardPlaces, usePlanCardPlaces, PlanCardsContext, PlanCardPlace
 */
import { createContext, useMemo, useRef } from 'react';
import type { Message, SwarmOutPlanContent } from '../../types';

export type PlanCardPlace = 'open' | 'before' | 'after';
type PlanCardPlaces = ReadonlyMap<string, PlanCardPlace>;

export const PlanCardsContext = createContext<PlanCardPlaces | null>(null);

// a message that did not change keeps its content array: only the streaming one is read again
const read = new WeakMap<Message['content'], SwarmOutPlanContent[]>();

function cardsOf(content: Message['content']): SwarmOutPlanContent[] {
  let cards = read.get(content);
  if (!cards) {
    cards = content.filter((b): b is SwarmOutPlanContent => b.type === 'swarm_out_plan');
    read.set(content, cards);
  }
  return cards;
}

export function planCardPlaces(messages: Message[]): PlanCardPlaces {
  const cards = messages.flatMap((m) => cardsOf(m.content));
  const open = new Map<string, number>();
  cards.forEach((c, i) => {
    const held = open.get(c.planId);
    if (held === undefined || !c.compact || cards[held].compact) open.set(c.planId, i);
  });
  return new Map(cards.map((c, i) => {
    const at = open.get(c.planId) as number;
    return [c.cardId, i === at ? 'open' : i < at ? 'before' : 'after'];
  }));
}

const same = (a: PlanCardPlaces, b: PlanCardPlaces) => a.size === b.size && [...b].every(([id, p]) => a.get(id) === p);

/** ``planCardPlaces``, the same object while no place changed. */
export function usePlanCardPlaces(messages: Message[]): PlanCardPlaces {
  const held = useRef<PlanCardPlaces | null>(null);
  return useMemo(() => {
    const places = planCardPlaces(messages);
    if (!held.current || !same(held.current, places)) held.current = places;
    return held.current;
  }, [messages]);
}
