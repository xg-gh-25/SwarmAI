/**
 * What a block of the Markdown preview needs to become its own source text and back:
 * given by useBlockEdit, read by MarkdownBlock. Null where nothing is edited in place.
 */
import { createContext } from 'react';
import type { LineRange, Span } from './markdownBlocks';

/** The block being edited. Its lines are those of *base*, the document it was opened on. */
export interface OpenBox extends LineRange {
  base: string;
  /** The block's source, with \n line ends. */
  source: string;
  /** What is selected in the box when it opens. */
  select: Span;
  /** The pointer's height in the window when it opened the box: the caret goes there. */
  clientY?: number;
}

export interface BlockEditValue {
  box: OpenBox | null;
  /** id of the sentence that says how a focused block is opened; none when it cannot be. */
  hintId?: string;
  /** id of the line that says how to save and how to give up, while a box is open. */
  boxHintId: string;
  /** What was typed so far. */
  draft: () => string;
  /** The box is on the page, its caret set; *caret* is where the caret is in the window. */
  opened: (box: HTMLTextAreaElement, caret: { top: number; bottom: number } | null) => void;
  typed: (draft: string) => void;
  /** The caret or the selection moved: keep it in sight, clear of what floats over the preview. */
  follow: (caret: { top: number; bottom: number } | null) => void;
  /** Leave the box and save. `key`: focus goes back to the block. */
  leave: (by: 'key' | 'blur') => void;
  giveUp: () => void;
}

export const BlockEditContext = createContext<BlockEditValue | null>(null);
