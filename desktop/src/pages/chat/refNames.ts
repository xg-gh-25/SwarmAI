/**
 * Which pieces of an assistant's markdown are internal ids, and the rehype step that marks
 * them for RefName (pages/chat/components/RefName.tsx), which shows what they stand for.
 *
 * Marked, by shape only (the backend says which are real; core/ref_names):
 * - `so_…`, `pl_…`, `run_…` ids, and what a dispatch's `source_ref` looks like
 *   (`<kind>:<id>`, `<kind>#<id>`, `KEY-123`; a URL only as inline code, a bare one is a
 *   link): in running text, or as the whole of an inline code span;
 * - a commit hash: 7-40 hex as the whole of an inline code span, or in running text when it
 *   has both a digit and a letter (a number or a word is not a hash).
 *
 * An id alone between two brackets (emphasised or not) gets the mode `icon`: its name is
 * already in the sentence. Never touched: links, fenced code, math, and an inline code span
 * that holds anything besides the id. While the text streams, what is at its very end is left
 * alone (the rest of the id may still come), and so is what follows an unclosed backtick or
 * link. The text is a model's: every pattern here is run on a bounded piece of it, and a text
 * gets at most MAX_REFS marks (each is a lookup).
 *
 * The step only wraps: the marked element keeps the original nodes as its children, so an
 * id nobody knows renders exactly as written.
 *
 * @exports refKind, rehypeRefNames, REF_TAG, RefHostContext, RefHost
 */
import { createContext } from 'react';

/** The element the step makes; the renderer's components map it to RefName. */
export const REF_TAG = 'swarm-ref';

/** What the message an id is in gives it (AssistantMessageView). */
export interface RefHost {
  /** the chat session: a plan it answers for opens in its own Canvas */
  sessionId?: string;
  /** Open a dispatch's big card. The message holds it, not the id's chip: a turn's text moves
   *  to another zone when the turn ends, and a card in it would close on what was typed. */
  openRun: (dispatchId: string) => void;
  /** the dispatch whose card was asked for and is not on the screen yet */
  opening: string | null;
}
export const RefHostContext = createContext<RefHost | null>(null);

export type RefKind = 'record' | 'commit';

const RECORD_ID = 'so_[0-9a-f]{6,40}|pl_[0-9a-f]{8}|run_[0-9a-f]{6,40}';
const RECORD = new RegExp(`^(?:${RECORD_ID})$`);
/** an id after a label or before a colon with no space: `run:run_…`, `id=so_…`, `so_…:` */
const LABELLED = new RegExp(`^([A-Za-z_]+[:=])?(${RECORD_ID})(?=$|:)`);
const LABELLED_COMMIT = /^((?:commit|sha)[:=])([0-9a-f]{7,40})$/i;
const HEX = /^[0-9a-f]{7,40}$/i;
const SOURCE_REF = /^(?:[A-Za-z][\w+-]*[:#]\S+|[A-Z][A-Z0-9]+-\d+)$/;
/** core/source_ref MAX_CHARS */
const SOURCE_REF_MAX = 200;
/** a longer run of token characters is no id with its label and punctuation */
const TOKEN_MAX = 300;
const MAX_REFS = 200;

/** What *s*, whole, may be an id of; null when it is none. */
export function refKind(s: string): RefKind | null {
  if (RECORD.test(s)) return 'record';
  if (HEX.test(s)) return 'commit';
  return s.length <= SOURCE_REF_MAX && SOURCE_REF.test(s) ? 'record' : null;
}

interface HastNode {
  type: string;
  tagName?: string;
  value?: string;
  properties?: Record<string, unknown>;
  children?: HastNode[];
}

const TOKEN = /[A-Za-z0-9_~:/#@+=%&?!.\\-]+/g;
/** punctuation the sentence, not the id, ends with */
const TRAILING = '.:?!&-';
const PAIRS: Record<string, string> = { '(': ')', '[': ']', '（': '）', '［': '］', '【': '】' };
/** A link not closed yet, from its bracket: `[text`, `[text]`, `[text](url`. */
const OPEN_LINK = /^\[[^\]]*(?:\](?:\([^)]*)?)?$/;

/** Where the streaming text stops being settled: at a backtick or a bracket that may still
 *  become inline code or a link, else at its last character. */
function settledEnd(value: string): number {
  const tick = value.lastIndexOf('`');
  const link = value.lastIndexOf('[');
  const open = [tick, link >= 0 && OPEN_LINK.test(value.slice(link)) ? link : -1].filter((i) => i >= 0);
  return open.length ? Math.min(...open) : value.trimEnd().length;
}

const bracketed = (before: string, after: string): boolean => {
  const close = PAIRS[before.trimEnd().slice(-1)];
  return close !== undefined && after.trimStart().startsWith(close);
};

const mark = (id: string, kind: RefKind, icon: boolean, child: HastNode): HastNode => ({
  type: 'element', tagName: REF_TAG,
  properties: { 'data-ref-id': id, 'data-ref-kind': kind, 'data-ref-mode': icon ? 'icon' : 'chip' },
  children: [child],
});

/** *value* with its ids marked, or null when it has none. Nothing from *end* on is read. */
function splitText(value: string, end: number, around: Around, left: { refs: number }): HastNode[] | null {
  const out: HastNode[] = [];
  let at = 0;
  for (const m of value.matchAll(TOKEN)) {
    if (left.refs <= 0) break;
    if (m[0].length > TOKEN_MAX) continue;
    // punctuation around an id is the sentence's
    let from = 0;
    let to = m[0].length;
    while (to > 0 && TRAILING.includes(m[0][to - 1])) to -= 1;
    while (from < to && '.:?!'.includes(m[0][from])) from += 1;
    let token = m[0].slice(from, to);
    const labelled = LABELLED.exec(token) ?? LABELLED_COMMIT.exec(token);
    if (labelled) {
      from += labelled[1]?.length ?? 0;
      token = labelled[2];
    }
    const start = m.index + from;
    const kind = refKind(token);
    if (!kind || start + token.length >= end) continue;
    if (kind === 'commit' && !(/\d/.test(token) && /[a-f]/i.test(token))) continue;
    if (start > at) out.push({ type: 'text', value: value.slice(at, start) });
    at = start + token.length;
    left.refs -= 1;
    const icon = bracketed(value.slice(0, start).trim() ? value.slice(Math.max(0, start - 9), start) : around.before,
      value.slice(at).trim() ? value.slice(at, at + 9) : around.after);
    out.push(mark(token, kind, icon, { type: 'text', value: token }));
  }
  if (!out.length) return null;
  if (at < value.length) out.push({ type: 'text', value: value.slice(at) });
  return out;
}

/** The last text of the document that says something. */
function lastText(node: HastNode): HastNode | null {
  for (const c of [...(node.children ?? [])].reverse()) {
    if (c.type === 'text' && c.value?.trim()) return c;
    if (c.children) {
      const got = lastText(c);
      if (got) return got;
    }
  }
  return null;
}

/** The text on both sides of a node, for one that is all there is between them. */
interface Around { before: string; after: string }
const NOTHING: Around = { before: '', after: '' };
const EMPHASIS = new Set(['strong', 'em', 'del']);

const textOf = (n: HastNode | undefined): string => (n?.type === 'text' ? n.value ?? '' : '');

/** The rehype step. `live`: the text is still growing. */
export function rehypeRefNames({ live = false }: { live?: boolean } = {}) {
  return (tree: HastNode): void => {
    const growing = live ? lastText(tree) : null;
    const left = { refs: MAX_REFS };
    const walk = (parent: HastNode, around: Around): void => {
      const kids = parent.children ?? [];
      parent.children = kids.flatMap((n, i): HastNode[] => {
        if (n.type === 'text') {
          const value = n.value ?? '';
          const alone = kids.length === 1 ? around : NOTHING;
          return splitText(value, n === growing ? settledEnd(value) : Infinity, alone, left) ?? [n];
        }
        if (n.type !== 'element' || n.tagName === 'a' || n.tagName === 'pre') return [n];
        const here: Around = kids.length === 1 ? around : { before: textOf(kids[i - 1]), after: textOf(kids[i + 1]) };
        if (n.tagName === 'code') {
          // a class is math waiting for KaTeX, not inline code
          const id = !n.properties?.className && n.children?.length === 1 ? textOf(n.children[0]) : '';
          const kind = id ? refKind(id) : null;
          if (!kind || left.refs <= 0) return [n];
          left.refs -= 1;
          return [mark(id, kind, bracketed(here.before, here.after), n)];
        }
        walk(n, n.tagName && EMPHASIS.has(n.tagName) ? here : NOTHING);
        return [n];
      });
    };
    walk(tree, NOTHING);
  };
}
