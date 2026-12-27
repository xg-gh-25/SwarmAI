/**
 * useCurrent — which item is the large one: the first, or the one the person picked. It stays
 * while the queue changes around it (a read every half minute); once it has gone, decided here
 * or by its source, the one after it comes up, or the first when it was the last.
 *
 * @exports useCurrent
 */
import { useEffect, useState } from 'react';
import type { AttentionEntry } from '../../../services/attention';
import { keyOf } from './item';

export function useCurrent(items: AttentionEntry[]): { current: AttentionEntry | null; pick: (it: AttentionEntry) => void } {
  const [held, setHeld] = useState<{ key: string | null; order: string[] }>({ key: null, order: [] });
  const order = items.map(keyOf);
  const key = held.key !== null && order.includes(held.key) ? held.key
    : (held.key === null ? undefined : held.order.slice(held.order.indexOf(held.key) + 1).find((k) => order.includes(k))) ?? order[0] ?? null;
  const is = JSON.stringify([key, order]);
  useEffect(() => { const [k, o] = JSON.parse(is) as [string | null, string[]]; setHeld({ key: k, order: o }); }, [is]);
  return { current: items.find((it) => keyOf(it) === key) ?? null, pick: (it) => setHeld({ key: keyOf(it), order }) };
}
