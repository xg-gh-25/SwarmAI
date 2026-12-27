/**
 * A copy saved into a folder: the desktop shell gets the file's bytes, its name in any
 * script and the last folder, and shows the dialog itself. That a second save never writes
 * over the first is its own tests' (src-tauri/src/save_copy.rs); here, that the page has no
 * other way to write a file.
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const invoke = vi.fn();
vi.mock('@tauri-apps/api/core', () => ({ invoke: (...a: unknown[]) => invoke(...a) }));
const get = vi.fn();
vi.mock('../../../services/api', () => ({ default: { get: (...a: unknown[]) => get(...a) } }));

import { FileTooLarge, lastFolder, saveCopyToFolder } from './saveCopy';

const asked = (n: number) => JSON.parse(invoke.mock.calls[n][2].headers.ask);

beforeEach(() => {
  localStorage.clear();
  invoke.mockReset().mockResolvedValue('/Users/me/Desktop/Deck/计划 2.md');
  get.mockReset().mockResolvedValue({ data: { arrayBuffer: async () => new TextEncoder().encode('new').buffer } });
});

describe('saveCopyToFolder', () => {
  it('hands the bytes and the name to the shell, says where it went, and opens there next time', async () => {
    expect(await saveCopyToFolder('docs/计划.md', '计划.md', { lang: 'zh' })).toBe('/Users/me/Desktop/Deck/计划 2.md');
    expect(invoke.mock.calls[0][0]).toBe('save_copy');
    expect(new TextDecoder().decode(invoke.mock.calls[0][1])).toBe('new');
    expect(invoke.mock.calls[0][2].headers.ask).toMatch(/^[\x20-\x7e]+$/);
    expect(asked(0)).toEqual({ name: '计划.md', lang: 'zh', start: null });
    await saveCopyToFolder('docs/计划.md', '计划.md', { lang: 'en' });
    expect(asked(1).start).toBe('/Users/me/Desktop/Deck');
  });

  it('remembers a Windows folder too, and nothing when no folder was picked', async () => {
    invoke.mockResolvedValueOnce(null);
    expect(await saveCopyToFolder('a.md', 'a.md', { lang: 'en' })).toBeNull();
    expect(lastFolder()).toBeNull();
    invoke.mockResolvedValueOnce('C:\\Users\\me\\Deck\\a.md');
    await saveCopyToFolder('a.md', 'a.md', { lang: 'en' });
    expect(lastFolder()).toBe('C:\\Users\\me\\Deck');
  });

  it('reads a file outside home through the session that listed it', async () => {
    await saveCopyToFolder('/tmp/r.md', 'r.md', { lang: 'en', sessionId: 's1' });
    expect(get.mock.calls[0][1].params).toEqual({ path: '/tmp/r.md', download: 1, session_id: 's1' });
  });

  it('refuses a file too large to hand over, before any copy of it is made', async () => {
    const arrayBuffer = vi.fn();
    get.mockResolvedValueOnce({ data: { size: 1024 ** 3 + 1, arrayBuffer } });
    await expect(saveCopyToFolder('a.mov', 'a.mov', { lang: 'en' })).rejects.toBeInstanceOf(FileTooLarge);
    expect(arrayBuffer).not.toHaveBeenCalled();
    expect(invoke).not.toHaveBeenCalled();
  });

  it('is the only way: the page may not write files, and the shell has the command', () => {
    const shell = (file: string) => readFileSync(resolve(__dirname, '../../../../src-tauri', file), 'utf8');
    const ids = (JSON.parse(shell('capabilities/default.json')).permissions as (string | { identifier: string })[])
      .map((p) => (typeof p === 'string' ? p : p.identifier));
    expect(ids.filter((id) => /^fs:(allow-(write-(text-)?file|open|create|copy-file|rename)|write-)/.test(id))).toEqual([]);
    expect(shell('src/lib.rs')).toContain('save_copy::save_copy,');
  });
});
