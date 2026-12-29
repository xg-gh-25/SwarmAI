/**
 * editorLimits — the sizes at which the text editor works another way, in one module so
 * FileEditorCore and filePreviews share them without an import cycle. Measured in WebKit with
 * scripts/canvas-large-files.
 *
 * @exports HIGHLIGHT_MAX_CHARS, shouldProcessSync, TEXT_BOX_MAX_CHARS
 */

/**
 * Longer than this, a text gets no syntax colours. highlight.js reads all of it at one go, on the
 * page's own thread: about 60 ms for 100,000 characters and 0.4 to 0.9 s for 1 to 2 MB, each time
 * after somebody typed.
 */
export const HIGHLIGHT_MAX_CHARS = 100_000;

/** Whether a text of this length gets its colours. */
export function shouldProcessSync(contentLength: number): boolean {
  return contentLength <= HIGHLIGHT_MAX_CHARS;
}

/**
 * Longer than this, a text is edited in longText and not in the browser's text box, which lays out
 * all of it (and the coloured copy under it) for every key and every width. At 20,000 characters
 * that takes up to 97 ms, at 30,000 134 ms, at 97,000 400 ms; in longText under 50 ms at any size.
 */
export const TEXT_BOX_MAX_CHARS = 20_000;
