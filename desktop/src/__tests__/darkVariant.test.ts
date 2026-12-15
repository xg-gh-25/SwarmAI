/**
 * The dark look follows the app's theme switch, not the system setting.
 *
 * ThemeContext puts `.dark` / `.light` on <html>. Tailwind v4's default `dark:`
 * variant is a prefers-color-scheme media query, so without the class-based variant a
 * dark app on a light system drew the light colours of every `dark:` utility (and the
 * reverse). Native parts (scrollbars, form controls) follow `color-scheme`, which the
 * root sets per theme for the same reason. The stylesheet is compiled with the app's
 * own Tailwind PostCSS plugin, so the test reads what the app ships.
 *
 * @vitest-environment node
 */
import { describe, it, expect, beforeAll } from 'vitest';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import postcss from 'postcss';
import tailwind from '@tailwindcss/postcss';

const DESKTOP = join(__dirname, '..', '..');
const FROM = join(DESKTOP, 'src', 'index.css');
let css = '';

beforeAll(async () => {
  const out = await postcss([tailwind({ base: DESKTOP })]).process(readFileSync(FROM, 'utf8'), { from: FROM });
  css = out.css;
}, 120_000);

const rule = (selector: string) => {
  const i = css.indexOf(`${selector} {`);
  return i < 0 ? '' : css.slice(i, css.indexOf('}', i));
};

describe('dark styles follow the app theme', () => {
  it('a dark: utility applies under the .dark class, never under a system media query', () => {
    // ChangesCard's added-line colour, one of the dark: utilities the app uses
    expect(rule('.dark\\:text-green-400')).toContain(':where(.dark, .dark *)');
    expect(css).not.toMatch(/prefers-color-scheme/);
  });

  it('native controls take the theme the app chose', () => {
    expect(rule(':root')).toContain('color-scheme: light;');
    expect(rule(':root.dark')).toContain('color-scheme: dark;');
  });
});
