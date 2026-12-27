/**
 * gutterVirtualization — shared virtual-scroll math for the editor line gutters.
 *
 * Extracted from FileEditorCore to break a circular import: FileEditorCore
 * imports the ReviewModeGutter COMPONENT, and ReviewModeGutter needs this
 * window math — importing it back from FileEditorCore created a cycle. This is
 * a leaf module (no component imports), so both gutters depend on it and the
 * cycle is gone.
 *
 * Pure logic + constants only — no React, no DOM.
 */
import { lineAt, type LineLayout } from './lineLayout';

/**
 * Above this line count, gutters virtualize (render only the visible window).
 * Below it, they render every line.
 *
 * NOTE: 2000 is a CONSERVATIVE SAFE value (virtualize early rather than late),
 * not an empirically measured cutover point. The real "gutter starts to jank at
 * N lines" threshold has not been profiled (SOUL P3 / PIT28 measure-before-
 * mechanism) — picking low is safe because the virtualized path is visually
 * identical to the full path. Follow-up: profile the actual jank onset and
 * raise this if 2000 is needlessly conservative.
 */
export const GUTTER_VIRTUALIZE_MIN_LINES = 2_000;

/** Extra lines rendered above+below the viewport so fast scroll shows no gap. */
export const GUTTER_OVERSCAN = 40;

/** Viewport-height fallback when the real height is unavailable (initial mount,
 *  or jsdom where clientHeight is 0) — renders a sensible first window. */
export const GUTTER_FALLBACK_VIEWPORT_PX = 1_200;

/**
 * Compute the visible line-number window [start, end) for a virtualized gutter: 0-based,
 * `end` exclusive. A wrapped line takes several rows, so the first line is found in
 * *layout*; as many lines as the viewport has rows is then always enough. Falls back to a
 * default viewport height when `viewportHeight` is 0 so the first paint is never empty.
 */
export function computeGutterWindow(
  layout: LineLayout,
  scrollTop: number,
  viewportHeight: number,
): { start: number; end: number } {
  const lineCount = layout.rowsBefore.length - 1;
  const vh = viewportHeight > 0 ? viewportHeight : GUTTER_FALLBACK_VIEWPORT_PX;
  const visible = Math.ceil(vh / layout.lineHeight) + GUTTER_OVERSCAN * 2;
  const start = Math.max(0, lineAt(layout, scrollTop) - 1 - GUTTER_OVERSCAN);
  const end = Math.min(lineCount, start + visible);
  return { start, end };
}
