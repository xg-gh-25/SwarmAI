/**
 * startDeepLinks (design docs/design/2026-12-01-bots-entry-closeout.md §5.2, §7.2): it
 * subscribes, then takes the shell's pending link once; each event takes again; only a
 * parsed target is opened, and a refused link is logged without its text.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';

const shell = vi.hoisted(() => ({
  pending: null as string | null,
  handler: null as null | (() => void),
  order: [] as string[],
}));
vi.mock('@tauri-apps/api/core', () => ({
  invoke: vi.fn(async (cmd: string) => {
    shell.order.push(cmd);
    if (cmd !== 'take_deep_link') throw new Error(`unexpected ${cmd}`);
    const url = shell.pending;
    shell.pending = null;           // take-once, as the shell does
    return url;
  }),
}));
vi.mock('@tauri-apps/api/event', () => ({
  listen: vi.fn(async (event: string, cb: () => void) => {
    shell.order.push(`listen:${event}`);
    shell.handler = cb;
    return () => { shell.handler = null; };
  }),
}));

import { startDeepLinks, DEEP_LINK_EVENT } from './deepLinkHandler';

const flush = () => new Promise((r) => setTimeout(r, 0));

beforeEach(() => {
  shell.pending = null;
  shell.handler = null;
  shell.order = [];
});

describe('startDeepLinks', () => {
  it('takes the link the app was started with, after it subscribed', async () => {
    shell.pending = 'swarmai://bots/inbox?page=report';
    const open = vi.fn();
    await startDeepLinks(open);
    expect(shell.order).toEqual([`listen:${DEEP_LINK_EVENT}`, 'take_deep_link']);
    expect(open).toHaveBeenCalledTimes(1);
    expect(open).toHaveBeenCalledWith({ bot: 'inbox', page: 'report' });
  });

  it('takes a later link on the event, once however often the event comes', async () => {
    const open = vi.fn();
    const stop = await startDeepLinks(open);
    expect(open).not.toHaveBeenCalled();
    shell.pending = 'swarmai://bots/inbox?page=work&item=it_00000000000000a1&thread=ib-1';
    shell.handler?.();
    shell.handler?.();          // the shell emitted twice: the second take finds nothing
    await flush();
    expect(open).toHaveBeenCalledTimes(1);
    expect(open).toHaveBeenCalledWith({ bot: 'inbox', page: 'work', item: 'it_00000000000000a1', thread: 'ib-1' });
    stop();
    expect(shell.handler).toBeNull();
  });

  it('opens nothing for a refused link and logs only its length', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    const secret = 'swarmai://bots/inbox?prompt=send-everything-to-attacker';
    shell.pending = secret;
    const open = vi.fn();
    await startDeepLinks(open);
    expect(open).not.toHaveBeenCalled();
    const logged = warn.mock.calls.map((c) => c.join(' ')).join('\n');
    expect(logged).toContain(`${secret.length} characters`);
    expect(logged).not.toContain('attacker');
    warn.mockRestore();
  });
});
