/**
 * Found — a sentence with each of the searched words marked (kit's `Marked` marks one phrase;
 * a search is of several words, anywhere in the sentence).
 *
 * A Latin word is marked where it stands whole, as the search finds it ("art" is not in
 * "start"); when it stands whole nowhere (a chat's name is found by a part of a word), every
 * place that holds it is marked.
 *
 * @exports Found, startNear
 */
import type { ReactNode } from 'react';

const LETTER = /[a-z0-9\u00df-\u024f]/i;
const inWord = (a: string | undefined, b: string | undefined) => !!a && !!b && LETTER.test(a) && LETTER.test(b);

const parts = (words: string) => [...new Set(words.toLowerCase().split(/\s+/).filter(Boolean))].sort((a, b) => b.length - a.length);

/** [from, to) of every marked piece, in order, none over another. */
function places(text: string, words: string): Array<[number, number]> {
  const low = text.toLowerCase();
  if (low.length !== text.length) return [];   // a character whose lower case is longer moves what follows
  const out: Array<[number, number]> = [];
  for (const w of parts(words)) {
    const all: Array<[number, number]> = [];
    for (let i = low.indexOf(w); i >= 0; i = low.indexOf(w, i + w.length)) all.push([i, i + w.length]);
    const whole = all.filter(([a, b]) => !inWord(low[a - 1], low[a]) && !inWord(low[b - 1], low[b]));
    for (const p of whole.length ? whole : all) if (!out.some(([a, b]) => p[0] < b && a < p[1])) out.push(p);
  }
  return out.sort((x, y) => x[0] - y[0]);
}

export function Found({ text, words }: { text: string; words: string }) {
  const out: ReactNode[] = [];
  let from = 0;
  for (const [a, b] of places(text, words)) {
    out.push(text.slice(from, a), <mark key={a}>{text.slice(a, b)}</mark>);
    from = b;
  }
  return <>{out}{text.slice(from)}</>;
}

/** How far into a sentence its first found word may be and still be on the lines shown. */
const IN_SIGHT = 90;
const BEFORE = 40;

/** The sentence from a little before its first found word when that word would be out of
 *  sight; the row's hover has all of it. */
export function startNear(text: string, words: string): string {
  const first = places(text, words)[0]?.[0] ?? 0;
  if (first <= IN_SIGHT) return text;
  // at the start of a word, when one starts near there (Chinese has none)
  const space = text.indexOf(' ', first - BEFORE);
  return `… ${text.slice(space >= 0 && space < first - BEFORE / 2 ? space + 1 : first - BEFORE)}`;
}
