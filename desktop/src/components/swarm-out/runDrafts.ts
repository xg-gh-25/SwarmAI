/**
 * What the person typed into a run's boxes and did not send yet, per run: it outlives the
 * pop-up, so walking on or closing it never loses words, and a correction that turned out not
 * to be sent can be sent again. In memory only. A command that went through forgets the words
 * it sent, wherever they show by then, and never ones typed since.
 *
 * @exports useDrafts, keepDraft, sentDraft, clearDrafts, Drafts
 */
import { useSyncExternalStore } from 'react';

export type Drafts = Readonly<Record<string, string | undefined>>;

const NONE: Drafts = {};
const kept = new Map<string, Drafts>();
const readers = new Set<() => void>();
const subscribe = (f: () => void) => { readers.add(f); return () => { readers.delete(f); }; };

export function useDrafts(run: string): Drafts {
  return useSyncExternalStore(subscribe, () => kept.get(run) ?? NONE);
}

export function keepDraft(run: string, box: string, text: string): void {
  const next = { ...kept.get(run), [box]: text || undefined };
  if (Object.values(next).some(Boolean)) kept.set(run, next); else kept.delete(run);
  readers.forEach((f) => f());
}

/** ``text`` went out from this box. */
export function sentDraft(run: string, box: string, text: string): void {
  if (kept.get(run)?.[box] === text) keepDraft(run, box, '');
}

/** Tests: start from nothing. */
export const clearDrafts = (): void => { kept.clear(); };
