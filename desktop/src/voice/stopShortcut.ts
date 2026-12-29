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
  /** the shortcut the shell refused to register for the lease that is active, or null */
  refusedKey(): string | null;
  /** the sessions holding a lease now */
  activeSessions(): string[];
  /** a new accelerator (Settings): registered at once while a lease is active. Refused, the one
   *  before stays and the reason is thrown to the caller */
  setAccelerator(accelerator: string): Promise<void>;
}

/** the key of a lease event that names no session */
const NO_SESSION = '';

export function createStopShortcutLifecycle(
  shell: StopShortcutShell,
  initialAccelerator: string,
): StopShortcutLifecycle {
  const leases = new Set<string>();
  let accelerator = initialAccelerator;
  /** the shortcut the shell holds, as far as it reported */
  let held: string | null = null;
  /** the shortcut it refused for the lease that is active */
  let refused: string | null = null;
  let chain: Promise<void> = Promise.resolve();

  const sync = (): Promise<void> => {
    chain = chain.then(async () => {
      const want = leases.size > 0 ? accelerator : null;
      if (want === null) refused = null;
      if (want === held) return;
      try {
        await shell.setStopShortcut(want !== null, accelerator);
        held = want;
        refused = null;
      } catch {
        // a failed unregister still holds it: the next lease or its end asks again
        refused = want;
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
          held = null;
          refused = null;
        } catch {
          // still registered, as the shell reported
        }
      });
      return chain;
    },
    isRegistered: () => held !== null,
    refusedKey: () => refused,
    activeSessions: () => [...leases],
    setAccelerator(next) {
      const done = chain.then(async () => {
        if (next === accelerator) return;
        const before = accelerator;
        accelerator = next;
        if (leases.size === 0) return;             // the next lease registers it
        try {
          await shell.setStopShortcut(true, next);   // the shell swaps the old one out
          held = next;
          refused = null;
        } catch (e) {
          // the shell let the old one go before it was refused: take it back
          accelerator = before;
          held = await shell.setStopShortcut(true, before).then(() => before, () => null);
          refused = held ? null : before;
          throw e;
        }
      });
      chain = done.catch(() => undefined);
      return done;
    },
  };
}
