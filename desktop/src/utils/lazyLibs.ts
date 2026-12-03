/**
 * lazyLibs — the large libraries the app uses only for some content, loaded the first
 * time it is needed instead of at startup.
 *
 * highlight.js (every language, for code blocks and the editor), mermaid (diagrams) and
 * KaTeX (math) were imported statically and so were parsed on every start, about half of
 * the startup chunk, whether or not the screen showed any code, diagram or formula
 * (design: startup chunk, 2026-12-03). Each is now its own chunk, loaded once and kept:
 *
 * - `loadHighlighter()` / `loadedHighlighter()` / `useHighlighter()`: highlight.js.
 *   `preloadOnIdle()` starts loading it when the app is idle after its first render,
 *   so a code block shown later usually finds it ready.
 * - `loadMermaid()`: mermaid (only a diagram needs it).
 * - `loadKatex()` / `useKatexPlugin(content)`: rehype-katex and its stylesheet, only for
 *   content that holds math (`$$`, the one delimiter MarkdownRenderer parses).
 *
 * Until a library has loaded, its content is shown as plain text, as before the first
 * highlight pass. The startup chunk's contents are checked at build time
 * (scripts/startup-budget.mjs).
 *
 * @exports loadHighlighter, loadedHighlighter, useHighlighter, preloadOnIdle,
 *   loadMermaid, loadKatex, useKatexPlugin, hasMath
 */
import { useEffect, useState } from 'react';
import type { HLJSApi } from 'highlight.js';
import type { Pluggable } from 'unified';

type Mermaid = typeof import('mermaid').default;

/** One load per library: the module once it is in, and the promise while it loads.
 *  A load that fails is forgotten, so the next use tries again. */
function once<T>(load: () => Promise<T>) {
  let value: T | null = null;
  let pending: Promise<T> | null = null;
  return {
    get: (): T | null => value,
    load: (): Promise<T> => {
      if (value) return Promise.resolve(value);
      if (!pending) {
        pending = load().then((v) => { value = v; return v; }, (e) => { pending = null; throw e; });
      }
      return pending;
    },
  };
}

const highlighter = once<HLJSApi>(() => import('highlight.js').then((m) => m.default));
const mermaid = once<Mermaid>(() => import('mermaid').then((m) => m.default));
const katex = once<Pluggable>(async () => {
  const [plugin] = await Promise.all([import('rehype-katex'), import('katex/dist/katex.min.css')]);
  return [plugin.default, { strict: false }] as Pluggable;
});

export const loadHighlighter = highlighter.load;
/** highlight.js when it has loaded, else null (a caller then shows plain text). */
export const loadedHighlighter = highlighter.get;
export const loadMermaid = mermaid.load;
export const loadKatex = katex.load;

/** highlight.js for a component: null until it has loaded, then the library (the
 *  component renders again once it is in). */
export function useHighlighter(): HLJSApi | null {
  const [hljs, setHljs] = useState<HLJSApi | null>(loadedHighlighter);
  useEffect(() => {
    if (hljs) return;
    let live = true;
    loadHighlighter().then((h) => { if (live) setHljs(() => h); }, () => {/* plain text stays */});
    return () => { live = false; };
  }, [hljs]);
  return hljs;
}

// a fenced code block whose language is `math`: rehype-katex renders it as display math
const MATH_FENCE = /^ {0,3}(`{3,}|~{3,})[ \t]*math\b/m;

/** Whether markdown *content* holds math MarkdownRenderer renders: `$$…$$` (remark-math,
 *  single-dollar math off; it reads no `\(` or `\[`) or a ```math fence. */
export function hasMath(content: string): boolean {
  return content.includes('$$') || MATH_FENCE.test(content);
}

/** The rehype-katex plugin for *content*: null when it holds no math, or until KaTeX
 *  has loaded (until then the math shows as a plain code block of its source, once per
 *  app session). */
export function useKatexPlugin(content: string): Pluggable | null {
  const needed = hasMath(content);
  const [plugin, setPlugin] = useState<Pluggable | null>(katex.get);
  useEffect(() => {
    if (!needed || plugin) return;
    let live = true;
    loadKatex().then((p) => { if (live) setPlugin(() => p); }, () => {/* source stays */});
    return () => { live = false; };
  }, [needed, plugin]);
  return needed ? plugin : null;
}

let preloadStarted = false;

/** Start loading highlight.js once the app is idle after its first render (code is the
 *  content most sessions show); diagrams and math still load only when shown. */
export function preloadOnIdle(): void {
  if (preloadStarted) return;
  preloadStarted = true;
  const start = () => { void loadHighlighter().catch(() => { preloadStarted = false; }); };
  const ric = (globalThis as { requestIdleCallback?: (cb: () => void, o?: { timeout: number }) => number })
    .requestIdleCallback;
  if (ric) ric(start, { timeout: 5000 });
  else setTimeout(start, 2000);
}
