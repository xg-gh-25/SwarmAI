/**
 * The stop shortcut's registration lifecycle (design 2026-12-18-computer-use §3.5): the shell holds
 * the stop key only while a computer_lease is active, never otherwise.
 */
import { describe, expect, it, vi } from 'vitest';
import { createStopShortcutLifecycle } from '../stopShortcut';

function fakeShell() {
  const calls: Array<[boolean, string]> = [];
  let held: string | null = null;
  const shell = {
    setStopShortcut: vi.fn(async (active: boolean, accelerator: string) => {
      calls.push([active, accelerator]);
      held = active ? accelerator : null;
    }),
  };
  return { shell, calls, held: () => held };
}

const active = (sessionId: string | null, app = 'Notes') => ({ state: 'active' as const, app, sessionId });
const ended = (sessionId: string | null) => ({ state: 'ended' as const, app: null, sessionId });

describe('stop shortcut lifecycle', () => {
  it('registers when a lease starts and unregisters when it ends', async () => {
    const { shell, calls, held } = fakeShell();
    const lc = createStopShortcutLifecycle(shell, 'Alt+Shift+Escape');
    expect(lc.isRegistered()).toBe(false);
    await lc.apply(active('s1'));
    expect(held()).toBe('Alt+Shift+Escape');
    expect(lc.isRegistered()).toBe(true);
    await lc.apply(ended('s1'));
    expect(held()).toBeNull();
    expect(lc.isRegistered()).toBe(false);
    expect(calls).toEqual([[true, 'Alt+Shift+Escape'], [false, 'Alt+Shift+Escape']]);
  });

  it('never registers without a lease: an ended event alone does nothing', async () => {
    const { shell, held } = fakeShell();
    const lc = createStopShortcutLifecycle(shell, 'Alt+Shift+Escape');
    await lc.apply(ended('s1'));
    expect(shell.setStopShortcut).not.toHaveBeenCalled();
    expect(held()).toBeNull();
  });

  it('stays registered until the LAST lease ends (two sessions)', async () => {
    const { shell, held } = fakeShell();
    const lc = createStopShortcutLifecycle(shell, 'K');
    await lc.apply(active('a'));
    await lc.apply(active('b'));
    await lc.apply(active('a'));                       // a repeat does not register twice
    expect(shell.setStopShortcut).toHaveBeenCalledTimes(1);
    await lc.apply(ended('a'));
    expect(held()).toBe('K');
    await lc.apply(ended('b'));
    expect(held()).toBeNull();
    expect(lc.activeSessions()).toEqual([]);
  });

  it('an ended event naming no session ends them all', async () => {
    const { shell, held } = fakeShell();
    const lc = createStopShortcutLifecycle(shell, 'K');
    await lc.apply(active('a'));
    await lc.apply(active('b'));
    await lc.apply(ended(null));
    expect(held()).toBeNull();
  });

  it('a lease ending while its register is in flight still ends unregistered, in order', async () => {
    const order: string[] = [];
    let held = false;
    const shell = {
      setStopShortcut: vi.fn((activeNow: boolean) => new Promise<void>((resolve) => {
        // the register answers later than the unregister would: order must still hold
        setTimeout(() => { held = activeNow; order.push(activeNow ? 'register' : 'unregister'); resolve(); }, activeNow ? 20 : 0);
      })),
    };
    const lc = createStopShortcutLifecycle(shell, 'K');
    const p1 = lc.apply(active('a'));
    await Promise.resolve();                           // the register is now in flight
    await Promise.resolve();
    expect(shell.setStopShortcut).toHaveBeenCalledTimes(1);
    const p2 = lc.apply(ended('a'));                   // the lease ends before the shell answered
    await Promise.all([p1, p2]);
    expect(order).toEqual(['register', 'unregister']);
    expect(held).toBe(false);
    expect(lc.isRegistered()).toBe(false);
  });

  it('reset drops every lease and unregisters (mount and unmount)', async () => {
    const { shell, held } = fakeShell();
    const lc = createStopShortcutLifecycle(shell, 'K');
    await lc.apply(active('a'));
    await lc.reset();
    expect(held()).toBeNull();
    expect(lc.activeSessions()).toEqual([]);
    expect(shell.setStopShortcut).toHaveBeenLastCalledWith(false, 'K');
  });

  it('a failed register is retried on the next lease event', async () => {
    let fail = true;
    const shell = {
      setStopShortcut: vi.fn(async (activeNow: boolean) => {
        if (activeNow && fail) throw new Error('taken by another app');
      }),
    };
    const lc = createStopShortcutLifecycle(shell, 'K');
    await lc.apply(active('a'));
    expect(lc.isRegistered()).toBe(false);
    fail = false;
    await lc.apply(active('b'));
    expect(lc.isRegistered()).toBe(true);
  });

  it('a new key replaces one the shell could not let go of', async () => {
    const { shell, held } = fakeShell();
    const lc = createStopShortcutLifecycle(shell, 'K1');
    await lc.apply(active('a'));
    shell.setStopShortcut.mockRejectedValueOnce(new Error('busy'));
    await lc.apply(ended('a'));                        // the unregister failed: K1 is still held
    expect(lc.isRegistered()).toBe(true);
    await lc.setAccelerator('K2');
    await lc.apply(active('a'));
    expect(held()).toBe('K2');
  });

  it('names the refused key only once the shell refused it, and only during the lease', async () => {
    const { shell } = fakeShell();
    const lc = createStopShortcutLifecycle(shell, 'K');
    await lc.apply(active('a'));
    const seen: Array<string | null> = [];
    const first = lc.apply(ended('a')).then(() => { seen.push(lc.refusedKey()); });
    const second = lc.apply(active('b')).then(() => { seen.push(lc.refusedKey()); });   // before the unregister answered
    await Promise.all([first, second]);
    expect(seen).toEqual([null, null]);
    await lc.apply(ended('b'));
    shell.setStopShortcut.mockRejectedValueOnce(new Error('taken'));
    await lc.apply(active('c'));
    expect(lc.refusedKey()).toBe('K');
    await lc.apply(ended('c'));
    expect(lc.refusedKey()).toBeNull();
  });

  it('a new accelerator re-registers at once only while a lease is active', async () => {
    const { shell, held } = fakeShell();
    const lc = createStopShortcutLifecycle(shell, 'K1');
    await lc.setAccelerator('K2');
    expect(shell.setStopShortcut).not.toHaveBeenCalled();
    await lc.apply(active('a'));
    expect(held()).toBe('K2');
    await lc.setAccelerator('K3');
    expect(held()).toBe('K3');
  });
});
