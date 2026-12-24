/**
 * Model waits store: which sessions' last turn could not reach the model and goes on by
 * itself when it can (backend core/model_wait).
 *
 * Fed by the session state, like stores/backgroundAgentsStore: the `session_state` push
 * (one session) and every `streaming-state` read (all of them). The failed turn's card
 * (components/chat/ModelBlockedCard) reads it.
 *
 * `MODEL_BLOCKED_KIND` / `isModelBlocked(code)`: the error codes of such a turn (backend
 * session_utils MODEL_BLOCKED_CODES).
 *
 * Key exports: `ModelWait`, `toModelWait`, `modelWaitStore` (`apply`, `applySnapshot`,
 * `get`, `subscribe`), `useModelWait(sessionId)`.
 */
import { useSyncExternalStore } from 'react';

export const MODEL_BLOCKED_KIND = {
  MODEL_REGION_BLOCKED: 'region',
  MODEL_UNREACHABLE: 'connection',
  MODEL_CREDENTIALS_MISSING: 'credentials',
} as const;
export type ModelBlockedCode = keyof typeof MODEL_BLOCKED_KIND;

export const isModelBlocked = (code: string | null | undefined): code is ModelBlockedCode =>
  !!code && Object.prototype.hasOwnProperty.call(MODEL_BLOCKED_KIND, code);

export interface ModelWait {
  kind: string;
  /** the `at` of the `turn_outcome` that failed: the card the wait belongs to */
  outcomeAt: string;
}

export function toModelWait(raw: unknown): ModelWait | null {
  const r = raw && typeof raw === 'object' ? raw as Record<string, unknown> : null;
  return r && typeof r.kind === 'string' && typeof r.outcome_at === 'string'
    ? { kind: r.kind, outcomeAt: r.outcome_at } : null;
}

const same = (a: ModelWait | null | undefined, b: ModelWait | null | undefined) =>
  (!a && !b) || (!!a && !!b && a.kind === b.kind && a.outcomeAt === b.outcomeAt);

function createModelWaitStore() {
  const bySession = new Map<string, ModelWait>();
  const listeners = new Set<() => void>();
  const set = (sid: string, wait: ModelWait | null): boolean => {
    if (same(bySession.get(sid), wait)) return false;
    if (wait) bySession.set(sid, wait); else bySession.delete(sid);
    return true;
  };
  const emit = () => listeners.forEach((l) => l());
  return {
    /** One session's wait, from its pushed state (null: it does not wait). */
    apply(sessionId: string, wait: ModelWait | null) {
      if (set(sessionId, wait)) emit();
    },
    /** Every session's wait, from a streaming-state read. */
    applySnapshot(all: Record<string, ModelWait | null>) {
      let changed = false;
      for (const sid of [...bySession.keys()]) if (!all[sid]) changed = set(sid, null) || changed;
      for (const [sid, wait] of Object.entries(all)) changed = set(sid, wait) || changed;
      if (changed) emit();
    },
    get: (sessionId: string | undefined): ModelWait | null => (sessionId && bySession.get(sessionId)) || null,
    subscribe(l: () => void) { listeners.add(l); return () => { listeners.delete(l); }; },
  };
}

export const modelWaitStore = createModelWaitStore();

export function useModelWait(sessionId: string | undefined): ModelWait | null {
  return useSyncExternalStore(modelWaitStore.subscribe, () => modelWaitStore.get(sessionId));
}
