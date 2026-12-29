/**
 * useLineMarks — marks lines of a long Markdown document as it is drawn: the whole line of the
 * source that holds certain words (a password, a key), wherever it is on the page. With the CSS
 * Custom Highlight API, like find: the page's own DOM is not touched.
 *
 * @exports useLineMarks, LineWords, LINE_MARK
 */
import { useEffect, type RefObject } from 'react';
import { findIn, rangeOf, readShown } from '../previewFind/previewText';
import { highlightRegistry } from '../highlightRegistry';
import type { LongView } from './LongMarkdown';
import type { MarkdownDocument } from './markdownDocument';

/** Marked in the page; styled in index.css. */
export const LINE_MARK = 'swarm-line-mark';
/** Line *line* of the source (1-based), which holds *words*. */
export interface LineWords { line: number; words: string }

const ENDS = /[\n\0]/; // (NUL: the cut between blocks)

export function useLineMarks({ marks, doc, read, view, viewRef }: {
  marks: LineWords[] | undefined;
  doc: MarkdownDocument | null;
  read: number;
  view: RefObject<LongView | null>;
  viewRef: RefObject<HTMLDivElement | null>;
}) {
  useEffect(() => {
    const paint = highlightRegistry();
    const box = viewRef.current;
    if (!marks?.length || !doc || !paint || !box) return undefined;
    const lines = doc.text.split('\n');
    const draw = () => {
      const found = new paint.Highlight();
      for (const { block, el } of view.current?.shown() ?? []) {
        const mine = marks.filter((m) => m.line >= block.from && m.line <= block.to);
        if (!mine.length) continue;
        const shown = readShown(el);
        for (const { line, words } of mine) {
          // which one of the places in the block that say it
          const nth = lines.slice(block.from - 1, line - 1).reduce((n, l) => n + l.split(words).length - 1, 0);
          const hit = findIn(shown.text, words)[nth];
          if (!hit) continue;
          let [a, b] = hit;
          while (a > 0 && !ENDS.test(shown.text[a - 1])) a -= 1;
          while (b < shown.text.length && !ENDS.test(shown.text[b])) b += 1;
          found.add(new StaticRange(rangeOf(shown, [a, b])));
        }
      }
      paint.registry.set(LINE_MARK, found);
    };
    let frame = 0;
    const later = () => { frame ||= requestAnimationFrame(() => { frame = 0; draw(); }); };
    draw();
    // other blocks on the page, or one that was coloured late
    const redrawn = new MutationObserver(later);
    redrawn.observe(box, { childList: true, characterData: true, subtree: true });
    return () => { redrawn.disconnect(); cancelAnimationFrame(frame); paint.registry.delete(LINE_MARK); };
  }, [marks, doc, read, view, viewRef]);
}
