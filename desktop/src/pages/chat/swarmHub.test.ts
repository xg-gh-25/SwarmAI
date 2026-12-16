import { describe, it, expect, vi } from 'vitest';
import { adoptSwarmHub, hubToAdopt, type HubTab } from './swarmHub';

describe('swarmHub — the Swarm Out tab takes the session the backend started', () => {
  it('takes it only while the tab has no session and nothing in flight', () => {
    expect(hubToAdopt({}, 'h1')).toBe('h1');
    expect(hubToAdopt(undefined, 'h1')).toBeNull();
    expect(hubToAdopt({}, null)).toBeNull();
    expect(hubToAdopt({ sessionId: 'mine' }, 'h1')).toBeNull();
    expect(hubToAdopt({ isStreaming: true }, 'h1')).toBeNull();
    expect(hubToAdopt({ pendingQuestion: { q: 1 } }, 'h1')).toBeNull();
    expect(hubToAdopt({ pendingPermissionRequestId: 'r1' }, 'h1')).toBeNull();
  });

  it('asks, claims, then binds', async () => {
    const tab: HubTab = {};
    const bind = vi.fn();
    const adopt = vi.fn(async () => {});
    const got = await adoptSwarmHub({ getTab: () => tab, hub: async () => ({ sessionId: 'h1' }), adopt, bind });
    expect(got).toBe('h1');
    expect(adopt).toHaveBeenCalledWith('h1');
    expect(bind).toHaveBeenCalledWith('h1');
  });

  it('does nothing for a tab with a session, and never asks the backend', async () => {
    const hub = vi.fn(async () => ({ sessionId: 'h1' }));
    const bind = vi.fn();
    expect(await adoptSwarmHub({ getTab: () => ({ sessionId: 'mine' }), hub, adopt: vi.fn(), bind })).toBeNull();
    expect(hub).not.toHaveBeenCalled();
    expect(bind).not.toHaveBeenCalled();
  });

  it('a refused claim, or a turn that started meanwhile, binds nothing', async () => {
    const bind = vi.fn();
    const refused = vi.fn(async () => { throw new Error('409'); });
    expect(await adoptSwarmHub({ getTab: () => ({}), hub: async () => ({ sessionId: 'h1' }), adopt: refused, bind })).toBeNull();
    const tab: HubTab = {};
    const startsTyping = vi.fn(async () => { tab.isStreaming = true; });
    expect(await adoptSwarmHub({ getTab: () => tab, hub: async () => ({ sessionId: 'h1' }), adopt: startsTyping, bind })).toBeNull();
    expect(await adoptSwarmHub({ getTab: () => ({}), hub: async () => ({ sessionId: null }), adopt: vi.fn(), bind })).toBeNull();
    expect(await adoptSwarmHub({ getTab: () => ({}), hub: async () => { throw new Error('down'); }, adopt: vi.fn(), bind })).toBeNull();
    expect(bind).not.toHaveBeenCalled();
  });
});
