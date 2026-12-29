/**
 * textChanges — what changed between two versions of a text, block by block, and how to take
 * one change back (docs/design/2026-12-27-canvas-review-in-place.md §4).
 *
 * - The diff is by line (utils/lineDiff). A line ending is not part of a line, so another
 *   newline style is no change.
 * - A change is what a reader sees as one: the changed lines of one block of the document, a
 *   block that was added, or lines that are gone. Two places changed in one paragraph or one
 *   list are one change. A text without blocks (`blocks` empty) has one per run of lines.
 * - Taking a change back gives exactly its lines their old text; every other byte stays.
 * - Inside a block the words that changed (`wordDiff`): a language written without spaces is
 *   compared by its characters. When little is left of the old wording it reads as replaced.
 *
 * Lines are 1-based. Pure: no DOM, no React.
 *
 * @exports changesOf, takeBack, lineNow, placeOf, wordsOf, wordDiff, and the types
 */
import { computeLineDiff, type DiffLine } from '../../../utils/lineDiff';
import { lineSpans, type LineRange } from '../blockEdit/markdownBlocks';

/** Lines `from`..`to` of the text now stand where the lines *old* stood. `to` < `from`: nothing
 *  stands there now, and what is gone was before line `from`. */
export interface Hunk { old: string[]; oldFrom: number; from: number; to: number }

export interface TextChange {
  hunks: Hunk[];
  /** The blocks it is in; none: lines between blocks are gone, or it is no block's. */
  blocks: LineRange[];
  /** `added`: everything in its blocks is new; `removed`: nothing of it is left. */
  kind: 'changed' | 'added' | 'removed';
}

export interface Changes {
  /** The text these are the changes of. */
  now: string;
  list: TextChange[];
  lines: DiffLine[];
}

const linesIn = (text: string) => lineSpans(text).map(([a, b]) => text.slice(a, b));
const isBlank = (h: Hunk, now: string[]) => ![...h.old, ...now.slice(h.from - 1, h.to)].some((l) => l.trim());

function hunksOf(lines: DiffLine[]): Hunk[] {
  const out: Hunk[] = [];
  let open: Hunk | null = null;
  let oldNext = 1;
  let next = 1;
  for (const l of lines) {
    if (l.type === 'unchanged') {
      open = null;
      oldNext = l.oldLineNumber! + 1;
      next = l.newLineNumber! + 1;
      continue;
    }
    if (!open) { open = { old: [], oldFrom: oldNext, from: next, to: next - 1 }; out.push(open); }
    if (l.type === 'removed') open.old.push(l.content); else open.to++;
  }
  return out;
}

/** Each block is compared with all of the old text while that is this little work (words of the one
 *  times words of the other), in one place and in all of them together. */
const WORK = 60_000;
const ALL_WORK = 3_000_000;

/** The blocks that hold a line of `from`..`to`. *blocks*: in order. */
function blocksIn(blocks: LineRange[], from: number, to: number): LineRange[] {
  let low = 0;
  let high = blocks.length;
  while (low < high) { const mid = (low + high) >> 1; if (blocks[mid].to < from) low = mid + 1; else high = mid; }
  let end = low;
  while (end < blocks.length && blocks[end].from <= to) end += 1;
  return blocks.slice(low, end);
}

/** Many blocks were changed that stand one under the other (a word in every entry of a list): each
 *  has the old lines that begin as its own do, or that stood where it stands. */
function aligned(h: Hunk, inside: LineRange[], now: string[]): Hunk[] {
  const starts = [h.from, ...inside.map((b) => b.from).filter((from) => from > h.from)];
  const key = (l: string) => l.slice(0, 100).replace(/[^\p{L}\p{N}]+/gu, ' ').trim().slice(0, 24);
  const pairs = computeLineDiff(h.old.map(key).join('\n'), now.slice(h.from - 1, h.to).map(key).join('\n'))
    .flatMap((l) => (l.type === 'unchanged' && l.content ? [[l.oldLineNumber! - 1, h.from + l.newLineNumber! - 1]] : []));
  const share = h.old.length / (h.to - h.from + 1);
  const cuts: number[] = [];
  let p = 0;
  for (const start of starts) {
    while (p < pairs.length && pairs[p][1] < start) p += 1;
    const last = pairs[p - 1];
    const next = pairs[p];
    const least = Math.max(last ? last[0] + 1 : 0, cuts[cuts.length - 1] ?? 0);
    // between two lines that are known: as far on in the old text as it is in the new one
    const by = last ? last[0] + (start - last[1]) : Math.round((start - h.from) * (next || !pairs.length ? share : 1));
    cuts.push(next && next[1] === start ? Math.max(least, next[0]) : Math.max(least, Math.min(by, next ? next[0] : h.old.length)));
  }
  cuts[0] = 0;
  return starts.flatMap((from, i) => {
    const to = (starts[i + 1] ?? h.to + 1) - 1;
    const old = h.old.slice(cuts[i], cuts[i + 1] ?? h.old.length);
    // the diff gave up on this many lines: the ones that are the same are no change
    if (old.length === to - from + 1 && old.every((l, k) => l === now[from - 1 + k])) return [];
    return [{ old, oldFrom: h.oldFrom + cuts[i], from, to }];
  });
}

/** Lines that hold several blocks, a hunk for each that was added. One paragraph that was
 *  changed with others put right before or after it: the one that says most of it is the change,
 *  the blank lines between go with the added ones. */
function apart(h: Hunk, blocks: LineRange[], now: string[], left: { work: number }): Hunk[] {
  if (h.old.length) {
    const mine = blocksIn(blocks, h.from, h.to);
    const whole = mine.filter((b) => b.from >= h.from && b.to <= h.to);
    if (whole.length < 2) return [h];
    const old = h.old.join('\n');
    const said = (from: number, to: number) => now.slice(from - 1, to).join('\n');
    // (a word is a character at least)
    const long = whole[whole.length - 1].to - whole[0].from > WORK || old.length > WORK;
    const work = long ? Infinity : wordsOf(old).length * wordsOf(said(whole[0].from, whole[whole.length - 1].to)).length;
    if (work > WORK || work > left.work) return aligned(h, mine, now);
    left.work -= work;
    if (h.old.some((l) => !l.trim())) return [h];
    const alike = whole.map((b) => {
      const text = said(b.from, b.to);
      const words = wordsOf(text).map((w) => text.slice(w.at, w.end));
      return wordDiff(old, words).added.filter((isNew) => !isNew).length / Math.max(1, words.length);
    });
    const best = Math.max(...alike);
    if (!best) return [h];
    const { from, to } = whole[alike.indexOf(best)];
    const put = (a: number, b: number): Hunk[] => (b < a ? [] : apart({ ...h, old: [], from: a, to: b }, blocks, now, left));
    return [...put(h.from, from - 1), { ...h, from, to }, ...put(to + 1, h.to)];
  }
  const mine = blocksIn(blocks, h.from, h.to);
  const starts = mine.filter((b) => b.from > h.from).map((b) => b.from);
  const inside = mine.some((b) => b.from <= h.from);
  // the blank lines before the first block go with it
  const cuts = [h.from, ...(inside ? starts : starts.slice(1))];
  return cuts.map((from, i) => ({ ...h, from, to: (cuts[i + 1] ?? h.to + 1) - 1 }));
}

/** The changes from *before* to *now*, in order. *blocks*: the lines of the blocks of *now*. */
export function changesOf(before: string, now: string, blocks: LineRange[] = []): Changes {
  const nowLines = linesIn(now);
  const lines = computeLineDiff(linesIn(before).join('\n'), nowLines.join('\n'));
  const list: TextChange[] = [];
  const left = { work: ALL_WORK };
  for (const h of hunksOf(lines).flatMap((x) => apart(x, blocks, nowLines, left))) {
    const mine = h.to < h.from ? blocksIn(blocks, h.from, h.from).filter((b) => b.from < h.from) : blocksIn(blocks, h.from, h.to);
    if (blocks.length && !mine.length && isBlank(h, nowLines)) continue;      // nothing to see
    const last = list[list.length - 1];
    if (last && mine.length && last.blocks[last.blocks.length - 1]?.from === mine[0].from) {
      last.hunks.push(h);
      last.blocks.push(...mine.slice(1));
      last.kind = 'changed';
      continue;
    }
    const whole = !h.old.length && mine.every((b) => b.from >= h.from && b.to <= h.to);
    list.push({ hunks: [h], blocks: [...mine], kind: h.to < h.from && !mine.length ? 'removed' : whole ? 'added' : 'changed' });
  }
  return { now, list, lines };
}

/** *now* with one change taken back: its lines have their old text again. */
export function takeBack(now: string, change: TextChange): string {
  const spans = lineSpans(now);
  const own = now.includes('\r\n') ? '\r\n' : now.includes('\n') || !now.includes('\r') ? '\n' : '\r';
  const lines = spans.map(([a, b], i) => ({ text: now.slice(a, b), end: now.slice(b, spans[i + 1]?.[0] ?? b) }));
  const out: typeof lines = [];
  let at = 1;
  for (const h of change.hunks) {
    out.push(...lines.slice(at - 1, h.from - 1), ...h.old.map((text) => ({ text, end: own })));
    at = Math.max(h.to, h.from - 1) + 1;
  }
  out.push(...lines.slice(at - 1));
  // the last line has no end, and only the last
  return out.map((l, i) => l.text + (i === out.length - 1 ? '' : l.end || own)).join('');
}

/** Where line *line* of the old text is now; null when it is not there any more. */
export function lineNow({ lines }: Changes, line: number): number | null {
  return lines.find((l) => l.type === 'unchanged' && l.oldLineNumber === line)?.newLineNumber ?? null;
}

/** Where line *line* of the old text is now, or what stands in its place; and which change
 *  that is in (-1: none). */
export function placeOf(changes: Changes, line: number): { line: number; change: number } {
  const at = lineNow(changes, line);
  const last = lineSpans(changes.now).length;
  const change = changes.list.findIndex((c) => (at === null ? c.hunks.some((h) => h.old.length && h.oldFrom <= line && line < h.oldFrom + h.old.length)
    : c.blocks.some((b) => b.from <= at && at <= b.to)));
  const hunk = at === null ? changes.list[change]?.hunks.find((h) => h.oldFrom <= line && line < h.oldFrom + h.old.length) : undefined;
  return { line: Math.min(at ?? hunk?.from ?? 1, last), change };
}

/* ------------------------------ words ------------------------------ */

const TOKEN = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]|(?:(?![\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}])[\p{L}\p{M}\p{N}_])+|[^\s\p{L}\p{M}\p{N}_]/gu;
/** Less than this share of the words is common: the text reads as replaced. */
const ALIKE = 0.35;

export interface WordDiff {
  /** Which of the new tokens are new. */
  added: boolean[];
  /** Old words that are gone, by the new token they stood before (`now.length`: at the end). */
  gone: Map<number, string>;
}

export const wordsOf = (text: string): { at: number; end: number }[] =>
  [...text.matchAll(TOKEN)].map((m) => ({ at: m.index, end: m.index + m[0].length }));

/** The old text against the new one's tokens (`wordsOf`, whatever pieces they come from). */
export function wordDiff(before: string, now: string[]): WordDiff {
  const old = wordsOf(before);
  const oldWords = old.map((w) => before.slice(w.at, w.end));
  const diff = old.length && now.length ? computeLineDiff(oldWords.join('\n'), now.join('\n')) : [];
  const same: [number, number][] = [];
  for (const d of diff) if (d.type === 'unchanged') same.push([d.oldLineNumber! - 1, d.newLineNumber! - 1]);
  // one sign or one character left between two changes says nothing: read them as one change
  const kept = same.filter(([o, n], i) => {
    const joins = (k: number) => k >= 0 && k < same.length && Math.abs(same[k][0] - o) === 1 && Math.abs(same[k][1] - n) === 1;
    const edge = (o === 0 && n === 0) || (o === old.length - 1 && n === now.length - 1);
    return edge || joins(i - 1) || joins(i + 1) || now[n].length > 1;
  });
  const pairs = kept.length < ALIKE * Math.max(old.length, now.length) ? [] : kept;
  const added = now.map(() => true);
  const gone = new Map<number, string>();
  let o = 0;
  let n = 0;
  for (const [po, pn] of [...pairs, [old.length, now.length]]) {
    if (po > o) gone.set(n, before.slice(old[o].at, old[po - 1].end));
    if (pn < now.length) added[pn] = false;
    o = po + 1;
    n = pn + 1;
  }
  return { added, gone };
}
