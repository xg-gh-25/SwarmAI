/**
 * The dev UI opened in a normal browser (`npm run dev`, http://localhost:1420) never
 * writes to the daemon, so it needs no caller credential (and a browser page can prove
 * nothing that would entitle it to the person's).
 *
 * Questions these tests answer:
 *  - off the Tauri shell, with no VITE_API_URL (only a Hive build sets one), is the API
 *    base the page's own origin, the vite dev server, rather than a daemon port?
 *  - does the vite dev server forward nothing to the daemon (no `proxy` in vite.config.ts)?
 *  - does such a page hold no caller key and add none to a write?
 */
import { describe, it, expect, beforeEach } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { getApiBaseUrl, isDesktop } from '../tauri';
import { callerKeyHeader, isDaemonUrl, refreshCallerKey } from '../callerKey';

describe('the dev UI in a browser never reaches the daemon', () => {
  beforeEach(() => {
    const w = window as unknown as Record<string, unknown>;
    delete w.__TAURI_INTERNALS__;
    delete w.__TAURI__;
  });

  it('the dev UI in a browser never reaches the daemon', async () => {
    expect(isDesktop()).toBe(false);
    expect(import.meta.env.VITE_API_URL ?? '').toBe('');
    expect(getApiBaseUrl()).toBe('');                       // same origin: the vite server

    // the config module itself cannot load in the DOM test environment (esbuild), so its
    // text is read: a `proxy` entry anywhere in it would forward the page's requests
    const viteConfig = readFileSync(resolve(__dirname, '../../../vite.config.ts'), 'utf8');
    expect(viteConfig).toContain('server: {');
    expect(viteConfig).not.toMatch(/\bproxy\s*:/);

    await refreshCallerKey(false);
    for (const url of ['/api/chat/stream', 'http://localhost:8000/api/x', 'http://localhost:18321/api/x']) {
      expect(isDaemonUrl(url)).toBe(false);
      expect(callerKeyHeader('POST', url)).toEqual({});
    }
  });
});
