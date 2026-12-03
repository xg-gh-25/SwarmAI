/**
 * The startup budget (scripts/startup-budget.mjs): what loads before the first screen.
 * A third-party package over the free size must be listed with why; the app's own
 * code is never counted against a list; the set is the entry and its static imports,
 * never a dynamic import; a listed package no longer over the line is reported.
 */
import { describe, expect, it } from 'vitest';
import { judge, packageOf, startupChunks } from '../../scripts/startup-budget.mjs';

const KB = 1024;
const mod = (bytes: number) => ({ renderedLength: bytes });

function chunk(fileName: string, modules: Record<string, number>, extra: Record<string, unknown> = {}) {
  return { type: 'chunk' as const, fileName, code: 'x'.repeat(10), imports: [] as string[],
    modules: Object.fromEntries(Object.entries(modules).map(([id, b]) => [id, mod(b)])), ...extra };
}

const rules = { libraries: { 'react-dom': 'renders the app' }, freeBytes: 30 * KB, ceiling: 1000 * KB };

describe('startup budget', () => {
  it('names a large unlisted library and where it came in', () => {
    const { problems } = judge([chunk('index.js', {
      '/w/node_modules/react-dom/cjs/client.js': 500 * KB,
      '/w/node_modules/highlight.js/lib/index.js': 900 * KB,
    })], rules);
    expect(problems).toHaveLength(1);
    expect(problems[0]).toMatch(/^highlight\.js adds 900 kB .*node_modules\/highlight\.js\/lib\/index\.js/);
  });

  it('counts a package across its modules, and lets a small one and the app code through', () => {
    const { problems, byPackage } = judge([chunk('index.js', {
      '/w/node_modules/@scope/lib/a.js': 20 * KB,
      '/w/node_modules/@scope/lib/b.js': 20 * KB,
      '/w/node_modules/tiny/index.js': 10 * KB,
      '/w/src/pages/ChatPage.tsx': 900 * KB,
      '\0vite/preload-helper.js': 2 * KB,
    })], rules);
    expect(byPackage.get('@scope/lib')?.bytes).toBe(40 * KB);
    expect(problems.map((p) => p.split(' ')[0])).toEqual(['@scope/lib']);
  });

  it('reports a listed library that is no longer over the line', () => {
    const { problems, unneeded } = judge([chunk('index.js', { '/w/node_modules/react-dom/x.js': 5 * KB })], rules);
    expect(problems).toEqual([]);
    expect(unneeded).toEqual(['react-dom']);
  });

  it('fails over the ceiling', () => {
    const big = { ...chunk('index.js', {}), code: 'x'.repeat(1001 * KB) };
    expect(judge([big], rules).problems[0]).toMatch(/over the 1,000 kB ceiling/);
  });

  it('the startup set is the entry and its static imports, not a dynamic import', () => {
    const bundle = {
      'index.js': chunk('index.js', {}, { isEntry: true, imports: ['locales.js'], dynamicImports: ['hljs.js'] }),
      'locales.js': chunk('locales.js', {}, { imports: ['shared.js'] }),
      'shared.js': chunk('shared.js', {}),
      'hljs.js': chunk('hljs.js', { '/w/node_modules/highlight.js/lib/index.js': 900 * KB }),
      'style.css': { type: 'asset' as const },
    };
    expect(startupChunks(bundle).map((c) => c.fileName).sort()).toEqual(['index.js', 'locales.js', 'shared.js']);
  });

  it('reads the package name, scoped or not, from the last node_modules', () => {
    expect(packageOf('/a/node_modules/x/node_modules/@tauri-apps/api/core.js')).toBe('@tauri-apps/api');
    expect(packageOf('C:\\w\\node_modules\\axios\\index.js')).toBe('axios');
    expect(packageOf('/w/src/main.tsx')).toBeNull();
  });
});
