/**
 * colours — the syntax colours of the text in LongTextEditor: highlight.js reads the text once it
 * was not typed in for a moment, as it does under the browser's text box, and what it says of each
 * piece becomes a mark. Between two readings the marks move with the text.
 *
 * Not for a text over HIGHLIGHT_MAX_CHARS: the library reads all of it at one go (editorLimits).
 *
 * @exports coloursOf, colouring
 */
import { StateEffect, StateField } from '@codemirror/state';
import { Decoration, EditorView, ViewPlugin, type DecorationSet } from '@codemirror/view';
import type { HLJSApi } from 'highlight.js';
import { HIGHLIGHT_MAX_CHARS } from '../editorLimits';

/** So long after the last key, as under the text box. */
const PAUSE_MS = 150;

const LETTERS: Record<string, number> = { '&amp;': 1, '&lt;': 1, '&gt;': 1, '&quot;': 1, '&#x27;': 1 };

/** The pieces of highlight.js's answer: where in the text each one stands, the outer before the inner. */
export function coloursOf(html: string): { from: number; to: number; name: string }[] {
  const all: { from: number; to: number; name: string }[] = [];
  const open: { from: number; to: number; name: string }[] = [];
  let at = 0;
  let last = 0;
  for (const m of html.matchAll(/<span class="([^"]*)">|<\/span>|&(?:amp|lt|gt|quot|#x27);/g)) {
    at += m.index - last;
    last = m.index + m[0].length;
    if (m[1] !== undefined) { const is = { from: at, to: at, name: m[1] }; all.push(is); open.push(is); }
    else if (m[0] === '</span>') { const is = open.pop(); if (is) is.to = at; }
    else at += LETTERS[m[0]];
  }
  return all.filter((x) => x.to > x.from);
}

const put = StateEffect.define<DecorationSet>();
const field = StateField.define<DecorationSet>({
  create: () => Decoration.none,
  update: (is, tr) => tr.effects.reduce((d, e) => (e.is(put) ? e.value : d), tr.docChanged ? is.map(tr.changes) : is),
  provide: (f) => EditorView.decorations.from(f),
});
const looks = new Map<string, Decoration>();
const look = (name: string) => { let d = looks.get(name); if (!d) looks.set(name, d = Decoration.mark({ class: name })); return d; };

/** The colours of *language*. *load*: the library, asked for when there is something to colour. */
export const colouring = (language: string, load: () => Promise<HLJSApi>) => [field, ViewPlugin.define((view) => {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let gone = false;
  const read = async () => {
    const { doc } = view.state;
    if (doc.length > HIGHLIGHT_MAX_CHARS) { view.dispatch({ effects: put.of(Decoration.none) }); return; }
    try {
      const hljs = await load();
      if (gone || view.state.doc !== doc) return; // typed meanwhile: it is read again after that
      const { value } = hljs.highlight(doc.toString(), { language });
      await new Promise((r) => { setTimeout(r, 0); }); // the page's turn: this was most of a frame
      if (gone || view.state.doc !== doc) return;
      view.dispatch({ effects: put.of(Decoration.set(coloursOf(value).map((c) => look(c.name).range(c.from, c.to)), true)) });
    } catch { /* the text stays plain */ }
  };
  const later = (wait: number) => { clearTimeout(timer); timer = setTimeout(() => { void read(); }, wait); };
  later(PAUSE_MS / 3); // the text itself is on the page first
  return {
    update(u) { if (u.docChanged) later(PAUSE_MS); },
    destroy() { gone = true; clearTimeout(timer); },
  };
})];
