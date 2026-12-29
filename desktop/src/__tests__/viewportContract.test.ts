/**
 * The window's size is read in one place (utils/layoutViewport.ts): the contract lint that CI
 * runs (`npm run lint:contract`) fails on innerWidth / innerHeight anywhere else, however it is
 * written, and still holds the URL contract in the same files.
 *
 * Why: they are client px, a style length is layout CSS px. A panel placed from them left its
 * button and the window at app zoom 120%.
 */
import { describe, it, expect } from 'vitest';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { ESLint } from 'eslint';

const cwd = join(dirname(fileURLToPath(import.meta.url)), '../..');
const eslint = new ESLint({ cwd, overrideConfigFile: join(cwd, 'eslint.contract.config.js') });
const found = async (code: string, filePath = 'src/components/Example.tsx') =>
  (await eslint.lintText(code, { filePath: join(cwd, filePath) }))[0].messages.map((m) => m.message.split(':')[0]);

const PX = 'innerWidth / innerHeight are client px, not CSS px';

describe('the window size has one reader', () => {
  it.each([
    'export const w = window.innerWidth;',
    'export const h = innerHeight * 0.6;',
    'export const { innerWidth: w } = window;',
    "export const w = globalThis['innerWidth'];",
    'export const w = window.innerWidth; // eslint-disable-line no-restricted-syntax',
  ])('%s', async (code) => {
    expect(await found(code)).toContain(PX);
    expect(await found(code, 'src/hooks/useExample.ts')).toContain(PX);
  });

  it('leaves the module itself, tests and other names alone', async () => {
    const code = 'export const w = window.innerWidth;';
    expect(await found(code, 'src/utils/layoutViewport.ts')).toEqual([]);
    expect(await found(code, 'src/components/__tests__/Example.test.tsx')).toEqual([]);
    expect(await found('export const w = (e: HTMLElement) => e.clientWidth + e.offsetWidth;')).toEqual([]);
  });

  it('keeps the URL contract in the same files', async () => {
    expect(await found("import api from './api'; export const x = () => api.get('/api/attention');")).toEqual(['Double `/api` prefix']);
  });
});
