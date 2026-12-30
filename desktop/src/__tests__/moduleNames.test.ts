/**
 * Two modules of one folder never differ only in case (`Feeds.tsx` beside `feeds.ts`): where
 * file names ignore case (macOS, Windows) an import of one opens the other, so the app does
 * not build there, while the Linux type check in CI passes.
 */
import { readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, it } from 'vitest';

const SRC = join(dirname(fileURLToPath(import.meta.url)), '..');

function clashes(files: string[]): string[][] {
  const seen = new Map<string, Set<string>>();
  for (const file of files) {
    const name = file.replace(/(\.d)?\.[jt]sx?$/, '');
    if (name === file) continue;
    const key = name.toLowerCase();
    seen.set(key, (seen.get(key) ?? new Set()).add(name));
  }
  return [...seen.values()].filter((names) => names.size > 1).map((names) => [...names]);
}

it('no two modules differ only in case', () => {
  expect(clashes(['a/Feeds.tsx', 'a/feeds.ts', 'b/feeds.ts', 'a/feeds.css'])).toEqual([['a/Feeds', 'a/feeds']]);
  expect(clashes(readdirSync(SRC, { recursive: true, encoding: 'utf8' }))).toEqual([]);
});
