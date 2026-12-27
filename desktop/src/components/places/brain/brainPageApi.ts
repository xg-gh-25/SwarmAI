/**
 * brainPageApi — what every part of the open Brain page shares: going to another view, putting
 * words into a chat, opening a document beside the page, drafts not sent yet, and the entries that were withdrawn
 * and are hidden at once wherever they are listed. BrainPage provides it.
 *
 * @exports BrainPageApi, BrainPageContext, useBrainPage, Drafts, makeDrafts, useDraft,
 *          useOpenDoc, say
 */
import { createContext, useCallback, useContext, useState, useSyncExternalStore } from 'react';
import { usePageCanvas } from '../PageCanvas';
import type { ViewKey } from './brainRows';

export interface BrainPageApi {
  go: (view: ViewKey) => void;
  /** Into a chat tab; `send`: sent at once. The page closes when it landed; when no chat can
   *  take it the person is told and false comes back. */
  toChat: (prompt: string, send: boolean) => boolean;
  drafts: Drafts;
  /** anchors withdrawn since the page opened */
  gone: ReadonlySet<string>;
  /** `brain`: whose numbers and lists are read again (null: a store of no Brain) */
  withdrawn: (anchor: string, brain: string | null) => void;
}

const NONE: BrainPageApi = { go: () => undefined, toChat: () => false, drafts: makeDrafts(), gone: new Set(), withdrawn: () => undefined };
export const BrainPageContext = createContext<BrainPageApi>(NONE);
export const useBrainPage = () => useContext(BrainPageContext);

/** What was typed or added and not sent yet, by field, while the page is open. */
export function makeDrafts() {
  const kept = new Map<string, unknown>();
  const heard = new Set<() => void>();
  return {
    of: <T,>(key: string, empty: T): T => (kept.has(key) ? kept.get(key) as T : empty),
    keep: (key: string, value: unknown) => { kept.set(key, value); heard.forEach((f) => f()); },
    subscribe: (f: () => void) => { heard.add(f); return () => { heard.delete(f); }; },
  };
}
export type Drafts = ReturnType<typeof makeDrafts>;

/** State that outlives its component: closing a group, a search or another Brain keeps it, and
 *  an answer that comes after it closed still lands. */
export function useDraft<T>(key: string, empty: T) {
  const { drafts } = useBrainPage();
  const [none] = useState(empty);
  const value = useSyncExternalStore(drafts.subscribe, () => drafts.of(key, none));
  const set = useCallback((up: T | ((was: T) => T)) => drafts.keep(key, typeof up === 'function' ? (up as (was: T) => T)(drafts.of(key, none)) : up), [drafts, key, none]);
  return [value, set] as const;
}

/** Opens a workspace file beside the page; the one that is open closes. */
export function useOpenDoc() {
  const { file, open } = usePageCanvas();
  return { path: file?.path ?? null, open: (path: string, title?: string) => open({ path, title }) };
}

/** Said by the app, wherever the person is then. */
export const say = (message: string, severity: 'info' | 'warning' = 'info') =>
  document.dispatchEvent(new CustomEvent('swarm:toast', { detail: { message, severity, id: 'brain-page' } }));
