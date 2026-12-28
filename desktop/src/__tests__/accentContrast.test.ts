/**
 * A button filled with the accent reads for every accent the person can choose: what is
 * written on it is >= 4.5:1. White on --color-primary measured 2.1:1 on orange.
 */
import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

const css = readFileSync(join(__dirname, '..', 'index.css'), 'utf8');
const lum = (hex: string) => {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const contrast = (a: string, b: string) => { const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m); return (x + 0.05) / (y + 0.05); };
const of = (block: string, name: string) => new RegExp(`${name}: (#[0-9a-f]{6})`).exec(block)?.[1];

describe('the accents', () => {
  const blocks = ['', ...['purple', 'green', 'orange', 'rose'].map((a) => new RegExp(`data-accent="${a}"\\]\\s*\\{([^}]*)\\}`).exec(css)![1])];
  it.each(blocks.map((b, i) => [['blue', 'purple', 'green', 'orange', 'rose'][i], b]))('%s: the text on a filled button', (_name, block) => {
    const fill = of(block, '--color-primary-fill') ?? of(block, '--color-primary') ?? '#2b6cee';
    expect(contrast(of(block, '--color-on-primary') ?? '#ffffff', fill)).toBeGreaterThanOrEqual(4.5);
  });
});
