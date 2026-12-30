/**
 * Type in the component stylesheets: the app's own steps and weights only.
 *
 * navVisualSystem.test.ts reads tsx; a size written in a .css file passed it, and the Bots
 * and place pages grew more than twenty sizes of their own (up to 64px). Every stylesheet
 * under components/ and botPlugins/ is read here, so a new one is held to this without being listed.
 *
 * Allowed: `var(--text-<step>)` (also inside clamp), `inherit`, 0 (hidden text), an `em` size for inline code,
 * and any size for a Material Symbols glyph, which is an icon and not text.
 */
import { describe, expect, it } from 'vitest';
import { readdirSync, readFileSync } from 'node:fs';
import { join, relative } from 'node:path';

const SRC = join(__dirname, '..');
const STEPS = ['meta', 'small', 'body', 'heading', 'title', 'display', 'figure'];
const STEP = new RegExp(`var\\(--text-(?:${STEPS.join('|')})\\)`, 'g');

export function typeFaults(css: string): string[] {
  const out: string[] = [];
  const text = css.replace(/\/\*[\s\S]*?\*\//g, '');
  for (const [, selector, body] of text.matchAll(/([^{};]+)\{([^{}]*)\}/g)) {
    const at = selector.trim().replace(/\s+/g, ' ');
    for (const [, prop, raw] of body.matchAll(/(?:^|[;\s])(font-size|font-weight|font)\s*:\s*([^;]+)/g)) {
      const value = raw.trim();
      if (prop === 'font-weight') {
        if (!/^(?:400|600|inherit)$/.test(value)) out.push(`${at} { font-weight: ${value} }`);
      } else if (prop === 'font') {
        if (value !== 'inherit') out.push(`${at} { font: ${value} }`);
      } else {
        if (at.split(',').every((s) => /material-symbols/.test(s))) continue;
        if (value === '0' || value === 'inherit' || /^\.?\d*\.?\d+em$/.test(value)) continue;
        const rest = value.replace(STEP, '');
        const fits = rest === '' || (/^clamp\(/.test(value) && value.match(STEP)?.length === 2);
        if (!fits) out.push(`${at} { font-size: ${value} }`);
      }
    }
  }
  return out;
}

function stylesheets(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? stylesheets(join(dir, e.name)) : e.name.endsWith('.css') ? [join(dir, e.name)] : []);
}

describe('type in the component stylesheets', () => {
  const files = ['components', 'botPlugins'].flatMap((d) => stylesheets(join(SRC, d)));

  it('finds the page stylesheets', () => {
    const names = files.map((f) => relative(SRC, f).replace(/\\/g, '/'));
    expect(names).toEqual(expect.arrayContaining(['components/bots/bots.css', 'components/places/place.css', 'components/places/needs/needs.css', 'botPlugins/publishing/publish.css']));
  });

  it('every step has a size and a line height in index.css: an undefined one falls back silently', () => {
    const app = readFileSync(join(SRC, 'index.css'), 'utf8');
    const missing = STEPS.flatMap((s) => [`--text-${s}:`, `--text-${s}--line-height:`]).filter((v) => !app.includes(v));
    expect(missing).toEqual([]);
  });

  it.each(files.map((f) => [relative(SRC, f), f]))('%s uses only the type steps, 400 and 600', (_name, file) => {
    expect(typeFaults(readFileSync(file, 'utf8'))).toEqual([]);
  });

  it('refuses a hand-written size or weight, inside a container rule too', () => {
    expect(typeFaults('.a { font-size: 30px; }')).toHaveLength(1);
    expect(typeFaults('.a { font-size: 1.2rem }')).toHaveLength(1);
    expect(typeFaults('.a { font-weight: 650; }')).toHaveLength(1);
    expect(typeFaults('.a { font: 600 15px/1.4 sans-serif; }')).toHaveLength(1);
    expect(typeFaults('@container p (max-width: 9px) { .a { color: red; font-size: 24px; } }')).toHaveLength(1);
    expect(typeFaults('.a, .b .material-symbols-outlined { font-size: 17px; }')).toHaveLength(1);
  });

  it('lets the steps, inline code and icons through', () => {
    expect(typeFaults('.a { font-size: var(--text-body); font-weight: 600; font: inherit; }')).toEqual([]);
    expect(typeFaults('.a { font-size: clamp(var(--text-small), 2cqi, var(--text-heading)); }')).toEqual([]);
    expect(typeFaults('.a code { font-size: .88em; } .b .material-symbols-outlined { font-size: 19px; }')).toEqual([]);
  });
});
