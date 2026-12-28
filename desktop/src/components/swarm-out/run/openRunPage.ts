/**
 * What is open on the Swarm Out page: one run, in the order previous and next walk. One small
 * store, because the board, the history, a link and a run's Hive session all open a run there
 * and none of them draws it (./RunPage does).
 *
 * Words typed and not sent, or an answer half given, are never left without a question: while
 * the page holds some (``holdRunPage``), whatever would replace or close it waits in ``asking``
 * until the person says so (``answerRunPage``).
 *
 * @exports openRunPage, closeRunPage, leaveRunPage, answerRunPage, holdRunPage, dropFromRunPage,
 *          useRunPage, readRunPage, resetRunPage, OpensPageContext, RunWalk, OpenRun
 */
import { createContext, useSyncExternalStore } from 'react';

/** what the order is: the runs that wait for the person, a list of runs, the history's records */
export type RunWalk = 'waiting' | 'runs' | 'records';
export interface OpenRun {
  id: string; order: string[]; walk: RunWalk;
  /** opened with no order to walk: the page looks for its task's */
  alone?: boolean;
}
interface State {
  open: OpenRun | null;
  /** what goes on once the person agrees to leave what they have not sent */
  asking: { go: () => void; stay?: () => void } | null;
}

const NOTHING: State = { open: null, asking: null };
let state: State = NOTHING;
let held = false;
const readers = new Set<() => void>();
const set = (next: State) => { state = next; readers.forEach((f) => f()); };
const subscribe = (f: () => void) => { readers.add(f); return () => { readers.delete(f); }; };

/** In the Swarm Out view a run opens as a page; elsewhere the same list opens its pop-up. */
export const OpensPageContext = createContext(false);

export const readRunPage = (): State => state;
export const useRunPage = (): State => useSyncExternalStore(subscribe, readRunPage);

/** Do *go* now, or once the person agreed to leave what they have not sent (*stay* when they do
 *  not). True: done. */
export function leaveRunPage(go: () => void, stay?: () => void): boolean {
  if (state.open && held) { set({ ...state, asking: { go, stay } }); return false; }
  go();
  return true;
}

/** Open a run. Without an order it keeps the one it is walked in, when the run is in it.
 *  True: it is shown now. */
export function openRunPage(id: string, order?: string[], walk?: RunWalk): boolean {
  const now = state.open;
  const kept = order?.includes(id) ? order : now?.order.includes(id) ? now.order : null;
  const next: OpenRun = {
    id, order: kept ?? [id], walk: walk ?? (order ? 'runs' : now?.walk ?? 'runs'),
    ...(kept ? (kept === now?.order && now.alone ? { alone: true } : {}) : { alone: true }),
  };
  if (now?.id === id) { set({ ...state, open: next }); return true; }
  return leaveRunPage(() => { held = false; set({ open: next, asking: null }); });
}

export function closeRunPage(): boolean {
  if (!state.open) return true;
  return leaveRunPage(() => { held = false; set(NOTHING); });
}

/** The person's answer to "leave what is not sent?". */
export function answerRunPage(leave: boolean): void {
  const { asking } = state;
  if (!asking) return;
  set({ ...state, asking: null });
  if (leave) { held = false; asking.go(); } else asking.stay?.();
}

/** The page has words not sent, or an answer half given. */
export function holdRunPage(on: boolean): void { held = on; }

/** A run was settled from its page: previous and next pass it. */
export function dropFromRunPage(id: string): void {
  if (state.open) set({ ...state, open: { ...state.open, order: state.open.order.filter((x) => x !== id) } });
}

/** Tests: start from nothing. */
export function resetRunPage(): void { held = false; set(NOTHING); }
