/**
 * seesText — a part's text as the Canvas shows it, which is also the text "Find in all of it"
 * counts in. It is what Swarm was given, letter for letter, but for what was looked up: that is
 * shown thing by thing, each under its name, and none can pass for another one.
 *
 * @exports PartText, textOf, keysOf
 */
import type { TFunction } from 'i18next';
import type { PromptPart, RecallSnapshot, SecretPlace } from '../../types';
import { parse, type TreeNode } from '../common/blockEdit/markdownBlocks';
import { fromOf } from './seesData';

export interface PartText {
  text: string;
  /** The line each looked-up thing's name stands on (1-based). */
  hits: number[];
}

/** *words* as they are, whatever they mean in Markdown. */
const plain = (words: string) => words.replace(/\s+/g, ' ').trim().replace(/[!-/:-@[-`{-~]/g, '\\$&');

const NAME = '## x';

/** *text*, one of the things looked up, so that it is read by itself: anyone may have written it.
 *  Its headings stand below its name, or one would look like another thing. What would reach into
 *  the others is shown as it is written: a code block or a comment that is not closed takes the
 *  next one's name with it, and an address or a footnote it gives a name holds for all of them.
 *  It is read between two names, as it will stand. */
function apart(text: string): string {
  const from = NAME.length + 2;
  const { children = [] } = parse(`${NAME}\n\n${text}\n\n${NAME}`);
  const next = children[children.length - 1];
  let whole = next.type === 'heading' && next.depth === 2 && next.position?.start.offset === from + text.length + 2;
  const lower: [start: number, end: number, to: string][] = [];
  const read = (n: TreeNode, top: boolean) => {
    if (n.type === 'definition' || n.type === 'footnoteDefinition') whole = false;
    if (n.type === 'heading') {
      const [start, end] = [n.position!.start.offset! - from, n.position!.end.offset! - from];
      const [is, sign] = [text.slice(start, end), '#'.repeat(Math.min(6, n.depth! + 2))];
      if (is.startsWith('#')) lower.push([start, end, is.replace(/^#+/, sign)]);
      else if (top) lower.push([start, end, `${sign} ${is.split('\n').slice(0, -1).map((l) => l.trim()).join(' ')}`]);
      else whole = false; // underlined, in a quote or an entry: its lines are not only its own
    }
    n.children?.forEach((c) => read(c, false));
  };
  children.slice(1, -1).forEach((n) => read(n, true));
  if (whole) return lower.reverse().reduce((is, [start, end, to]) => is.slice(0, start) + to + is.slice(end), text);
  const fence = '`'.repeat(Math.max(3, ...(text.match(/`+/g) ?? []).map((run) => run.length + 1)));
  return `${fence}\n${text}\n${fence}`;
}

const made = new WeakMap<RecallSnapshot, { lang: string; is: PartText }>();

function lookedUp(recall: RecallSnapshot, t: TFunction, lang: string): PartText {
  const known = made.get(recall);
  if (known?.lang === lang) return known.is;
  const blocks: string[] = [];
  const hits: number[] = [];
  let line = 1;
  const say = (block: string) => { blocks.push(block); line += block.split('\n').length + 1; };
  for (const h of recall.hits) {
    hits.push(line);
    say(`## ${plain(h.title) || t('ui.WhatSwarmSees.untitledChat')}`);
    const from = fromOf(h, t, lang);
    if (from) say(plain(from));
    // (a U+FEFF is nothing to see, and hides at the start of a line what the line is)
    if (h.text.trim()) say(apart(h.text.replace(/\uFEFF/g, '').replace(/\r\n?/g, '\n')));
  }
  if (!recall.hits.length) {
    if (recall.keywords.length) say(`${t('ui.WhatSwarmSees.searchedFor')} **${plain(recall.keywords.join(', '))}**`);
    say(t('ui.WhatSwarmSees.toldAgain'));
  }
  const is = { text: blocks.join('\n\n'), hits };
  made.set(recall, { lang, is });
  return is;
}

export function textOf(part: PromptPart, recall: RecallSnapshot | null, t: TFunction, lang: string): PartText {
  return part.id === 'looked' && recall?.ran ? lookedUp(recall, t, lang) : { text: part.text, hits: [] };
}

/** Where the passwords and keys of *part* stand in *shown*, its text as it is shown. A line of
 *  the text as it was given is looked for as it is, else (`apart` changed it) by the key it holds. */
export function keysOf(part: PromptPart, secrets: ReadonlyArray<SecretPlace>, shown: string): { line: number; words: string }[] {
  const mine = secrets.filter((s) => s.part === part.id);
  if (shown === part.text || !mine.length) return mine.map((s) => ({ line: s.line, words: s.value }));
  const given = part.text.split('\n');
  const lines = shown.split('\n');
  return mine.flatMap((s) => {
    const line = (lines.indexOf(given[s.line - 1]) + 1) || (lines.findIndex((l) => l.includes(s.value)) + 1);
    return line ? [{ line, words: s.value }] : [];
  });
}
