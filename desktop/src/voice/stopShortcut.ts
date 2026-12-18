/**
 * The stop shortcut's lifecycle (design docs/design/2026-12-18-computer-use.md §3.5): the shell
 * registers the stop key ONLY while SwarmAI operates an app, so it never holds a key the person
 * uses otherwise. This module decides when, from the `computer_lease` events: it tracks the
 * active leases (one per session; two sessions may operate apps one after another, and the
 * events of one may arrive late), asks the shell to register when the first lease starts and to
 * unregister when the last one ends. Calls to the shell run one after another in the order the
 * events came, so a quick active → ended never leaves the key registered.
 *
 * `reset()` drops every lease and unregisters: on mount (a reloaded window cannot know which
 * leases are still open, and the shell keeps its registration across a reload) and on unmount.
 *
 * @module voice/stopShortcut
 */
import type { ComputerLeaseEvent } from './computerLease';

export interface StopShortcutShell {
  /** register (`active`) or unregister the stop shortcut (src-tauri voice_set_stop_shortcut) */
  setStopShortcut(active: boolean, accelerator: string): Promise<void>;
}

export interface StopShortcutLifecycle {
  /** follow one lease event; resolves once the shell has been told */
  apply(ev: ComputerLeaseEvent): Promise<void>;
  /** forget every lease and unregister */
  reset(): Promise<void>;
  /** whether the shell holds the stop shortcut now (as far as it reported) */
  isRegistered(): boolean;
  /** the sessions holding a lease now */
  activeSessions(): string[];
  /** a new accelerator (Settings): re-registered at once while a lease is active */
  setAccelerator(accelerator: string): Promise<void>;
  /** the last registration error, or null */
  lastError(): string | null;
}

/** the key of a lease event that names no session */
const NO_SESSION = '';

export function createStopShortcutLifecycle(
  shell: StopShortcutShell,
  initialAccelerator: string,
): StopShortcutLifecycle {
  const leases = new Set<string>();
  let accelerator = initialAccelerator;
  let registered = false;
  let error: string | null = null;
  let chain: Promise<void> = Promise.resolve();

  const sync = (): Promise<void> => {
    chain = chain.then(async () => {
      const want = leases.size > 0;
      if (want === registered) return;
      try {
        await shell.setStopShortcut(want, accelerator);
        registered = want;
        error = null;
      } catch (e) {
        // the shell kept what it had: a failed register holds none, a failed unregister still holds it
        error = e instanceof Error ? e.message : String(e);
      }
    });
    return chain;
  };

  return {
    apply(ev) {
      const key = ev.sessionId ?? NO_SESSION;
      if (ev.state === 'active') {
        leases.add(key);
      } else if (ev.sessionId === null) {
        leases.clear(); // an `ended` that names no session ends them all
      } else {
        leases.delete(key);
        leases.delete(NO_SESSION);
      }
      return sync();
    },
    reset() {
      leases.clear();
      chain = chain.then(async () => {
        try {
          await shell.setStopShortcut(false, accelerator);
          registered = false;
          error = null;
        } catch (e) {
          error = e instanceof Error ? e.message : String(e);
        }
      });
      return chain;
    },
    isRegistered: () => registered,
    activeSessions: () => [...leases],
    setAccelerator(next) {
      if (next === accelerator) return chain;
      accelerator = next;
      if (!registered) return chain;
      // re-register under the new key: the shell swaps the old one out
      chain = chain.then(async () => {
        try {
          await shell.setStopShortcut(true, accelerator);
          error = null;
        } catch (e) {
          error = e instanceof Error ? e.message : String(e);
          registered = false;
        }
      });
      return chain;
    },
    lastError: () => error,
  };
}
