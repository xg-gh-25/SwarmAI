/**
 * openExternal opens only http, https and mailto links. Anything else is refused before the
 * opener plugin or window.open sees it: a catch-all fallback once handed a link the
 * plugin's scope refused (file:, javascript:) to window.open, which bypassed that scope.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const openUrl = vi.fn();
vi.mock('@tauri-apps/plugin-opener', () => ({ openUrl: (u: string) => openUrl(u) }));

const desktop = vi.hoisted(() => ({ is: true }));
vi.mock('../../services/tauri', () => ({ isDesktop: () => desktop.is }));

import { openExternal } from '../openExternal';

describe('openExternal', () => {
  let winOpen: ReturnType<typeof vi.spyOn>;
  beforeEach(() => { desktop.is = true; openUrl.mockReset(); winOpen = vi.spyOn(window, 'open').mockImplementation(() => null); });
  afterEach(() => winOpen.mockRestore());

  it.each(['javascript:alert(1)', 'file:///etc/passwd', 'vscode://x', 'not a url'])('refuses %s and opens nothing', async (u) => {
    await expect(openExternal(u)).rejects.toThrow();
    expect(openUrl).not.toHaveBeenCalled();
    expect(winOpen).not.toHaveBeenCalled();
  });

  it.each(['https://example.com/a', 'http://127.0.0.1:18321/x', 'mailto:a@example.com'])('opens %s through the plugin', async (u) => {
    await openExternal(u);
    expect(openUrl).toHaveBeenCalledWith(u);
    expect(winOpen).not.toHaveBeenCalled();
  });

  it('says so when the system opened nothing, and never leaves it to a tab the app cannot open', async () => {
    openUrl.mockRejectedValueOnce(new Error('no browser'));
    await expect(openExternal('https://example.com/b')).rejects.toThrow('no browser');
    expect(winOpen).not.toHaveBeenCalled();
  });

  it('opens a new tab in a browser', async () => {
    desktop.is = false;
    await openExternal('https://example.com/b');
    expect(openUrl).not.toHaveBeenCalled();
    expect(winOpen).toHaveBeenCalledWith('https://example.com/b', '_blank', 'noopener,noreferrer');
  });
});
