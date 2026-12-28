/**
 * services/updater: an update is one thing for the whole app. Asked for twice (the pop-up at the
 * start and the settings page) it is downloaded once and both follow it; once installed it is
 * never downloaded again; one that failed can be.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Update } from '@tauri-apps/plugin-updater';

const check = vi.hoisted(() => vi.fn());
vi.mock('@tauri-apps/plugin-updater', () => ({ check }));
vi.mock('@tauri-apps/plugin-process', () => ({ relaunch: vi.fn() }));

type Tell = (e: { event: string; data?: object }) => void;
let u: typeof import('../updater');
let tell: Tell, done: () => void, fail: (e: Error) => void;
const get = vi.fn((on: Tell) => { tell = on; return new Promise<void>((yes, no) => { done = yes; fail = no; }); });
const update = { version: '2.11.0', downloadAndInstall: get } as unknown as Update;

beforeEach(async () => {
  vi.resetModules();
  get.mockClear();
  check.mockReset().mockResolvedValue(update);
  u = await import('../updater');
});

describe('one install for the whole app', () => {
  it('asked for twice: one download, both follow it, then neither starts another', async () => {
    const first = vi.fn(), second = vi.fn(), changed = vi.fn();
    u.onUpdateChange(changed);
    const a = u.downloadAndInstallUpdate(update, first), b = u.downloadAndInstallUpdate(update, second);
    expect(u.currentInstall()).toMatchObject({ phase: 'downloading' });
    tell({ event: 'Started', data: { contentLength: 100 } });
    tell({ event: 'Progress', data: { chunkLength: 50 } });
    for (const on of [first, second]) expect(on).toHaveBeenLastCalledWith({ downloaded: 50, total: 100, percentage: 50 });
    expect(u.currentInstall()?.progress?.percentage).toBe(50);
    done();
    await Promise.all([a, b]);
    expect(u.currentInstall()?.phase).toBe('ready');
    expect(changed).toHaveBeenCalled();
    await u.downloadAndInstallUpdate(update);
    expect(get).toHaveBeenCalledTimes(1);
  });

  it('one that failed says why, and can be started again; a new look forgets it', async () => {
    const a = u.downloadAndInstallUpdate(update);
    fail(new Error('no room'));
    await expect(a).rejects.toThrow('no room');
    expect(u.currentInstall()).toMatchObject({ phase: 'failed', error: new Error('no room') });
    void u.downloadAndInstallUpdate(update).catch(() => undefined);
    expect(get).toHaveBeenCalledTimes(2);
    fail(new Error('again'));
    await vi.waitFor(() => expect(u.currentInstall()?.phase).toBe('failed'));
    await u.checkForUpdates();
    expect(u.currentInstall()).toBeUndefined();
    expect(u.lastUpdateCheck()?.update).toBe(update);
  });
});
