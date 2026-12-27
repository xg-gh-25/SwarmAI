/**
 * deciding — what happens when the person decides an item: its source's own person-only route
 * is called, and once it took the decision the item leaves the queue at once, for the nav's
 * number, the page and the Welcome card alike (they read one cache). The queue is then read
 * again behind it: that read is the truth, and takes seconds on a busy machine. A refused call
 * changes nothing and shows the backend's reason.
 *
 * `useDecided` is what the person decided on this page since the app started, newest first: no
 * route lists it, and each source keeps its own record.
 *
 * @exports useAct, HeadFocus, settle, useDecided, decidedLog, Decided
 */
import { createContext, useContext, useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { useQueryClient, type QueryClient } from '@tanstack/react-query';
import type { AttentionEntry, AttentionResult } from '../../../services/attention';
import { extractErrorResponse } from '../../../services/api';
import { invalidateOverlay, overlayQuery } from '../../layout/overlayQueries';
import { faceOf, keyOf } from './item';
import { focusFree } from './parts';

/** `what`: the words of the button that decided it. */
export interface Decided { key: string; head: string; what: string; at: string }

const KEPT = 50;
let log: Decided[] = [];
const listeners = new Set<() => void>();
const put = (next: Decided[]) => { log = next; listeners.forEach((l) => l()); };
export const decidedLog = {
  add: (d: Decided) => put([d, ...log].slice(0, KEPT)),
  /** Tests start with none. */
  reset: () => put([]),
};
export const useDecided = (): Decided[] =>
  useSyncExternalStore((l) => { listeners.add(l); return () => { listeners.delete(l); }; }, () => log);

/** The item was decided: out of the queue now, and the queue read again. */
export function settle(qc: QueryClient, it: AttentionEntry, what: string): void {
  const key = keyOf(it);
  decidedLog.add({ key, head: faceOf(it).head, what, at: new Date().toISOString() });
  qc.setQueryData<AttentionResult>(overlayQuery.needsYou().queryKey, (d) => {
    if (!d) return d;
    const items = d.items.filter((x) => keyOf(x) !== key);
    const gone = d.items.length - items.length;
    return { items, counts: { ...d.counts, person: Math.max(0, d.counts.person - gone), [it.tier]: Math.max(0, d.counts[it.tier] - gone) } };
  });
  void invalidateOverlay(qc, 'needs-you');
}

/** Puts the focus on the heading of the item being decided (Hero). */
export const HeadFocus = createContext<() => void>(() => undefined);

/** One item's buttons: which one runs (the others are off meanwhile) and why it was refused. */
export function useAct(it: AttentionEntry) {
  const qc = useQueryClient();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState('');
  // a button that is off, or gone with what it did, drops the focus: back to it, else the heading
  const toHead = useContext(HeadFocus);
  const pressed = useRef<HTMLElement | null>(null);
  useEffect(() => {
    if (busy !== null || !pressed.current) return;
    const back = pressed.current;
    pressed.current = null;
    if (!focusFree(back)) return;
    if (back.isConnected) back.focus(); else toHead();
  }, [busy, toHead]);
  /** Run `fn` for button `key`. `said`: the item is decided by it, in these words; without it
   *  the item stays (a recovery is only recorded, more changes are left) and is read again. */
  const run = async (key: string, fn: () => Promise<unknown>, said?: string): Promise<boolean> => {
    pressed.current = focusFree() ? null : document.activeElement as HTMLElement;
    setBusy(key);
    setError('');
    try {
      await fn();
      if (said !== undefined) settle(qc, it, said);
      else await invalidateOverlay(qc, 'needs-you');
      return true;
    } catch (e) {
      setError(extractErrorResponse(e).message);
      return false;
    } finally {
      setBusy(null);
    }
  };
  return { busy, error, run };
}
