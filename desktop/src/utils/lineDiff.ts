/**
 * Line-based diff computation using the Longest Common Subsequence (LCS) algorithm.
 *
 * This module provides a lightweight, dependency-free diff utility that compares
 * two text strings at line granularity. It is used by the FileEditorModal's
 * inline diff view to highlight added and removed lines.
 *
 * Key exports:
 * - `DiffLine`            — Interface describing a single diff output line
 * - `computeLineDiff()`   — Computes a line-based diff between two text strings
 *
 * The LCS approach was chosen over `diff-match-patch` to avoid a ~50KB dependency
 * while keeping the implementation simple (~40 lines for the core algorithm).
 *
 * The lines both texts start and end with are matched first, so the work grows with what
 * lies between the changes, not with the file. When that part is still too large for the
 * LCS table, the shortest edit is searched for instead (Myers): its cost grows with the
 * number of changed lines. Only when most of a very large part changed is it shown as
 * replaced whole.
 */

/** A single line in the diff output. */
export interface DiffLine {
  type: 'added' | 'removed' | 'unchanged';
  content: string;
  /** 1-based line number in the original text (undefined for added lines). */
  oldLineNumber?: number;
  /** 1-based line number in the new text (undefined for removed lines). */
  newLineNumber?: number;
}

/**
 * Build the LCS length table for two arrays of strings.
 *
 * Returns a table of rows of `newLines.length + 1` where row i, column j is the length of the
 * LCS of `oldLines[0..i-1]` and `newLines[0..j-1]`: never more than the shorter of the two,
 * which MAX_TABLE_CELLS keeps far under what 16 bits hold.
 */
function buildLCSTable(oldLines: string[], newLines: string[]): Uint16Array {
  // equal lines have one number: numbers compare faster than long lines
  const ids = new Map<string, number>();
  const id = (line: string) => { let k = ids.get(line); if (k === undefined) ids.set(line, k = ids.size); return k; };
  const a = Int32Array.from(oldLines, id);
  const b = Int32Array.from(newLines, id);
  const width = b.length + 1;
  const dp = new Uint16Array((a.length + 1) * width);

  for (let i = 1; i <= a.length; i++) {
    const row = i * width;
    for (let j = 1; j <= b.length; j++) {
      dp[row + j] = a[i - 1] === b[j - 1] ? dp[row - width + j - 1] + 1 : Math.max(dp[row - width + j], dp[row + j - 1]);
    }
  }

  return dp;
}

/**
 * Backtrack through the LCS table to extract the common subsequence indices.
 *
 * Returns an array of `[oldIndex, newIndex]` pairs (0-based) representing
 * lines that appear in both texts.
 */
function backtrackLCS(
  dp: Uint16Array,
  oldLines: string[],
  newLines: string[],
): [number, number][] {
  const result: [number, number][] = [];
  let i = oldLines.length;
  let j = newLines.length;
  const width = j + 1;

  while (i > 0 && j > 0) {
    if (oldLines[i - 1] === newLines[j - 1]) {
      result.push([i - 1, j - 1]);
      i--;
      j--;
    } else if (dp[(i - 1) * width + j] >= dp[i * width + j - 1]) {
      i--;
    } else {
      j--;
    }
  }

  return result.reverse();
}

/** The largest LCS table built (rows times columns): 8 MB and a few hundredths of a second. */
const MAX_TABLE_CELLS = 4_000_000;
/** The most changed lines searched for in a part too large for the table. */
const MAX_EDITS = 3000;

/**
 * The matched line pairs of the shortest edit from *a* to *b* (Myers' greedy O(ND) search),
 * for texts too long for the LCS table. With more than MAX_EDITS changed lines: no pair,
 * the part reads as replaced whole.
 */
function shortestEdit(a: string[], b: string[]): [number, number][] {
  const n = a.length;
  const m = b.length;
  const max = Math.min(n + m, MAX_EDITS);
  // far[k + max + 1]: the furthest line of *a* reached on diagonal k (a line minus b line)
  const far = new Int32Array(2 * max + 3);
  const trail: Int32Array[] = [];
  const from = (k: number, d: number, v: Int32Array, mid: number) =>
    (k === -d || (k !== d && v[mid + k - 1] < v[mid + k + 1]) ? k + 1 : k - 1);
  for (let d = 0; d <= max; d++) {
    trail.push(far.slice(max + 1 - d - 1, max + 1 + d + 2));   // diagonals -(d+1)..d+1
    for (let k = -d; k <= d; k += 2) {
      const prev = from(k, d, far, max + 1);
      let x = prev === k + 1 ? far[max + 1 + prev] : far[max + 1 + prev] + 1;
      while (x < n && x - k < m && x - k >= 0 && a[x] === b[x - k]) x++;
      far[max + 1 + k] = x;
      if (x >= n && x - k >= m) {
        const pairs: [number, number][] = [];
        let i = n;
        let j = m;
        for (let e = d; e >= 0; e--) {
          const v = trail[e];                                   // as it was before step e
          const at = i - j;
          const p = from(at, e, v, e + 1);
          const px = e === 0 ? 0 : v[e + 1 + p];
          const py = e === 0 ? 0 : px - p;
          while (i > px && j > py && a[i - 1] === b[j - 1]) { pairs.push([i - 1, j - 1]); i--; j--; }
          i = px;
          j = py;
        }
        return pairs.reverse();
      }
    }
  }
  return [];
}

/**
 * Compute a line-based diff between two text strings.
 *
 * Splits both texts by newline, computes the LCS of the resulting line arrays,
 * then walks both arrays against the LCS to produce a sequence of `DiffLine`
 * entries:
 * - `'unchanged'` — line exists in both texts (has both line numbers)
 * - `'removed'`   — line only in the old text (has `oldLineNumber` only)
 * - `'added'`     — line only in the new text (has `newLineNumber` only)
 *
 * Line numbers are 1-based.
 */
export function computeLineDiff(oldText: string, newText: string): DiffLine[] {
  const oldLines = oldText.split('\n');
  const newLines = newText.split('\n');

  // the lines both start and end with
  const most = Math.min(oldLines.length, newLines.length);
  let head = 0;
  while (head < most && oldLines[head] === newLines[head]) head++;
  let tail = 0;
  while (tail < most - head && oldLines[oldLines.length - 1 - tail] === newLines[newLines.length - 1 - tail]) tail++;
  const oldMid = oldLines.slice(head, oldLines.length - tail);
  const newMid = newLines.slice(head, newLines.length - tail);
  const pairs = oldMid.length * newMid.length <= MAX_TABLE_CELLS
    ? backtrackLCS(buildLCSTable(oldMid, newMid), oldMid, newMid)
    : shortestEdit(oldMid, newMid);

  const result: DiffLine[] = [];
  let oldIdx = 0;
  let newIdx = 0;
  /** what was removed and added before the next matched pair, then the pair itself */
  const upTo = (oldEnd: number, newEnd: number) => {
    for (; oldIdx < oldEnd; oldIdx++) result.push({ type: 'removed', content: oldLines[oldIdx], oldLineNumber: oldIdx + 1 });
    for (; newIdx < newEnd; newIdx++) result.push({ type: 'added', content: newLines[newIdx], newLineNumber: newIdx + 1 });
  };
  const same = () => {
    result.push({ type: 'unchanged', content: oldLines[oldIdx], oldLineNumber: oldIdx + 1, newLineNumber: newIdx + 1 });
    oldIdx++;
    newIdx++;
  };
  while (oldIdx < head) same();
  for (const [o, n] of pairs) { upTo(head + o, head + n); same(); }
  upTo(oldLines.length - tail, newLines.length - tail);
  while (oldIdx < oldLines.length) same();
  return result;
}
