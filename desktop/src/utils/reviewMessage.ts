/**
 * reviewMessage — review comments as the ONE chat message that carries them: grouped by file,
 * each comment whole, with its place and the text it was made on.
 *
 * The quoted text and the element path come from the file (for an HTML page, from the page's
 * own script), so they are written as quoted data: every line of a quote keeps its `>`, and
 * a path cannot end its code span.
 *
 * @exports formatReview, quoted, hasLines, ReviewComment, DiffContext
 */

/** Diff context captured when a comment is made on a diff line. */
export interface DiffContext {
  type: 'added' | 'removed' | 'unchanged';
  oldLineNumber?: number;
  newLineNumber?: number;
  /** The actual line content from the diff. */
  content: string;
}

export interface ReviewComment {
  id: string;
  /** 1-based line number where the comment starts; 0 when the place has no line
   *  (a selection in the markdown preview, which has no line map — `quote` says where). */
  lineStart: number;
  /** 1-based line number where the comment ends (same as lineStart for single-line); 0 with lineStart. */
  lineEnd: number;
  /** The user's comment text. */
  text: string;
  /** Auto-detected section heading above this line. */
  sectionHeading: string | null;
  /** Timestamp when the comment was created. */
  timestamp: number;
  /** When comment was made on a diff line, captures the diff context. */
  diffContext?: DiffContext;
  /** Snapshot of the target line content at comment creation time. */
  originalLineContent?: string;
  /** The text the person selected, for a comment made on a selection. */
  quote?: string;
  /** An HTML page: the commented element, as a selector in the page. */
  elementPath?: string;
  /** An HTML deck: the page (1-based) the comment is on. */
  page?: number;
  /** An HTML page: a whole block was picked, not a selection. */
  block?: boolean;
  /** The comment is about the whole file. */
  wholeFile?: boolean;
}

/** Whether a comment is anchored to source lines (gutter/diff/source selection). */
export function hasLines(c: ReviewComment): boolean {
  return c.lineStart >= 1;
}

const LINE_BREAK = /\r\n|[\n\r\v\f\u0085\u2028\u2029]/;
/** Text of a file as quoted lines, each after a line break: whatever ends a line in it, no
 *  line of it stands without its `>`. */
export const quoted = (t: string, indent = ''): string =>
  t.replace(/\s+$/, '').split(LINE_BREAK).map((l) => `\n${indent}> ${l}`).join('');

/** One line of code, in more code marks than it has in a row. */
function codeSpan(line: string): string {
  const mark = '`'.repeat(Math.max(0, ...[...line.matchAll(/`+/g)].map((m) => m[0].length)) + 1);
  const pad = mark.length > 1 ? ' ' : '';
  return `${mark}${pad}${line.split(LINE_BREAK).join(' ')}${pad}${mark}`;
}

function whereOf(c: ReviewComment): string {
  const tags: string[] = [];
  if (hasLines(c)) {
    tags.push(`§${c.sectionHeading || 'top'}`);
    tags.push(c.lineStart === c.lineEnd ? `Line ${c.lineStart}` : `Lines ${c.lineStart}-${c.lineEnd}`);
  } else if (c.wholeFile) tags.push('whole file');
  else {
    if (c.page) tags.push(`page ${c.page}`);
    // eslint-disable-next-line no-control-regex -- a path of one line, without a code mark
    if (c.elementPath) tags.push(`element \`${c.elementPath.replace(/[`\u0000-\u001f\u2028\u2029]/g, '')}\``);
    if (!tags.length) tags.push('preview selection');
  }
  if (c.diffContext) tags.push(c.diffContext.type);
  return tags.join(', ');
}

function entryOf(c: ReviewComment, n: number): string {
  const entry = `${n}. [${whereOf(c)}] ${c.text}`;
  if (c.quote) return entry + quoted(c.quote, '   ');
  if (c.diffContext) {
    const prefix = c.diffContext.type === 'added' ? '+' : c.diffContext.type === 'removed' ? '-' : ' ';
    return `${entry}\n   ${codeSpan(`${prefix} ${c.diffContext.content}`)}`;
  }
  // A gutter comment: the line it was made on, so a stale line number still points somewhere.
  return c.originalLineContent?.trim() ? entry + quoted(c.originalLineContent, '   ') : entry;
}

/** Comments on lines in line order, then those without a line, a deck's by page, in the order
 *  they were made. */
function ordered(comments: ReviewComment[]): ReviewComment[] {
  const line = (c: ReviewComment) => (hasLines(c) ? c.lineStart : Number.MAX_SAFE_INTEGER);
  return [...comments].sort((a, b) => line(a) - line(b) || (a.page ?? 0) - (b.page ?? 0) || a.timestamp - b.timestamp);
}

/** All comments as ONE message; '' when there are none. */
export function formatReview(files: { path: string; comments: ReviewComment[] }[]): string {
  const some = files.filter((f) => f.comments.length > 0);
  if (some.length === 0) return '';
  const diff = some.some((f) => f.comments.some((c) => c.diffContext));
  const from = diff ? ' (from diff view)' : '';
  let n = 0;
  const lists = some.map((f) => ordered(f.comments).map((c) => entryOf(c, ++n)).join('\n'));
  if (some.length === 1) {
    return `📋 Review feedback on \`${some[0].path}\`${from}:\n\n${lists[0]}\n\nPlease address each point and update the ${diff ? 'code' : 'doc'}.`;
  }
  const groups = some.map((f, i) => `**\`${f.path}\`**\n${lists[i]}`).join('\n\n');
  return `📋 Review feedback on ${some.length} files${from}:\n\n${groups}\n\nPlease address each point and update the files.`;
}
