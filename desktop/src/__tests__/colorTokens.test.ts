/**
 * Every colour name the app uses is defined. A `var(--color-x)` nobody defines is not an error
 * anywhere: the background is simply not painted, or the border takes the text's colour, and
 * a fallback written after it hides that the name means nothing (and ignores the theme).
 */
import { expect, it } from 'vitest';
import { readdirSync, readFileSync } from 'node:fs';
import { join, relative } from 'node:path';

const SRC = join(__dirname, '..');
const files = (dir: string): string[] => readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
  const at = join(dir, e.name);
  if (e.isDirectory()) return e.name === '__tests__' ? [] : files(at);
  return /\.(tsx?|css)$/.test(e.name) && !/\.test\.tsx?$/.test(e.name) ? [at] : [];
});

it('every var(--color-…) names a colour a stylesheet defines', () => {
  const read = files(SRC).map((f) => ({ f: relative(SRC, f), text: readFileSync(f, 'utf8').replace(/\/\*[\s\S]*?\*\//g, '') }));
  const defined = new Set(read.filter(({ f }) => f.endsWith('.css'))
    .flatMap(({ text }) => [...text.matchAll(/(--color-[\w-]+)\s*:/g)].map((x) => x[1])));
  expect(defined.has('--color-card')).toBe(true);
  const unknown = read.flatMap(({ f, text }) => [...text.matchAll(/var\(\s*(--color-[\w-]*\w)(?=\s*[,)])/g)]
    .filter(([, name]) => !defined.has(name)).map(([, name]) => `${f}: ${name}`));
  expect([...new Set(unknown)]).toEqual([]);
});
