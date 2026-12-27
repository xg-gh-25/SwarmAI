/**
 * The look of the shell, read from index.css as text (jsdom paints nothing):
 * - every theme token the shell adds has a light and a dark value;
 * - in dark the chat keeps its near-black, and every other area is one colour;
 * - a page and Swarm Out are not framed by a coloured edge, and no blue edge marks a choice;
 * - the open page hides what is behind it without unmounting or resizing it;
 * - the movement of the shell stops with prefers-reduced-motion.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const CSS = readFileSync(join(__dirname, '..', 'index.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
/** the declarations of every rule with exactly this selector */
const rule = (selector: string): string => [...CSS.matchAll(/([^{}]+)\{([^{}]*)\}/g)]
  .filter((m) => m[1].split(',').some((s) => s.trim() === selector)).map((m) => m[2]).join('\n');

describe('the shell', () => {
  it.each(['--color-tab-edge', '--nav-key-face', '--nav-key-drop', '--color-chat'])('%s has a light and a dark value', (token) => {
    expect(CSS.match(new RegExp(`${token}:`, 'g'))?.length).toBe(2);
  });

  it('dark: the chat is the near-black it always was', () => {
    const dark = rule(':root.dark');
    expect(dark).toMatch(/--color-chat:\s*(#111318|var\(--color-bg\))/);
    expect(dark).toMatch(/--color-bg:\s*#111318/);
  });

  it('an open page takes the row and only hides what is behind it', () => {
    expect(rule('.page-stage')).toMatch(/position:\s*absolute/);
    expect(rule('.page-stage')).toMatch(/inset:\s*0/);
    expect(CSS).toMatch(/\.app-row\[data-page\][^{]*\{[^}]*visibility:\s*hidden/);
    expect(CSS).not.toMatch(/\.app-row\[data-page\][^{]*\{[^}]*display:\s*none/);
  });

  it('no blue edge marks a choice in the nav, the tabs, the bars or the Canvas list', () => {
    for (const s of ['.nav-key[aria-pressed="true"]', '.nav-row[aria-pressed="true"]', '.chat-tab[aria-selected="true"]', '.swarm-out-bar', '.page-stage', '.canvas-row-sel']) {
      expect(rule(s), s).not.toBe('');
      expect(rule(s), s).not.toMatch(/(border|box-shadow|outline)[^;]*--color-primary/);
    }
  });

  it('the Swarm key and the spinner stop with reduced motion', () => {
    const reduced = [...CSS.matchAll(/@media \(prefers-reduced-motion: reduce\)\s*\{((?:[^{}]*\{[^{}]*\})*)/g)].map((m) => m[1]).join('\n');
    expect(reduced).toMatch(/\.swarm-key/);
    expect(reduced).toMatch(/\.state-spin/);
  });
});
