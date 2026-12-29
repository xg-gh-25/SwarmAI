/**
 * blocksOf — the source lines of a Markdown document's blocks as the preview draws them: a short
 * one whole (blockEdit/markdownBlocks), a long one with every entry of a list by itself
 * (markdownDocument).
 *
 * @exports blocksOf, LONG_FROM, isLong
 */
import { drawnBlocks, type LineRange } from '../blockEdit/markdownBlocks';
import { linesOfBlocks } from './markdownDocument';

/** Longer than this, a document is drawn in pieces. All of it at once holds up the page for 125 to
 *  170 ms at 60,000 characters, and longer the longer it is (WebKit; scripts/canvas-large-files);
 *  under it everything is on the page, and select-all and the like are the browser's own. */
export const LONG_FROM = 30_000;
export const isLong = (text: string): boolean => text.length > LONG_FROM;

/** *upTo*: the blocks after this line are not asked for. */
export const blocksOf = (text: string, upTo?: number): LineRange[] => (isLong(text) ? linesOfBlocks(text, upTo) : drawnBlocks(text));
