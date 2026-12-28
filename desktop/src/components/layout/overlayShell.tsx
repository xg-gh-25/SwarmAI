/**
 * overlayShell — the thin, SHARED frame primitives for workbench surfaces
 * (OverlayHost subsystem, M4, run_fdeaead8). These are NOT a "WorkbenchShell"
 * god-component: each surface keeps its own views / banners / forms / drawer
 * CONTENT. What these capture is the genuinely-identical, repeated chrome that
 * was hand-rolled 3-5× across ToDo/Jobs/Pipeline/Pollinate:
 *
 *   • fmtTs           — absolute "YYYY-MM-DD HH:MM" stamp (XG: no "1 hour ago").
 *                       3 byte-identical copies collapsed to one.
 *   • OverlayDrawer   — the right-side detail/create drawer POSITIONING shell
 *                       (`absolute inset-y-0 right-0 z-N`, border-l, stop-propagation).
 *                       5 copies. Extracting the *positioning* keeps geometry in one
 *                       place (the D5 "one geometry authority" principle applied to
 *                       drawers too) while each drawer supplies its own header+body
 *                       as children — so no header structure is forced.
 *
 * Everything here is presentational + stateless. The host (OverlayHost) owns
 * the page and its bar; these live INSIDE a surface's render(ctx).
 */
import type { ReactNode } from 'react';

/** Absolute timestamp (XG rule: no relative "1 hour ago"). Tolerates null/invalid → —.
 *  The single source for what were 3 identical per-overlay copies. */
export function fmtTs(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (isNaN(d.getTime())) return '—';
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

/**
 * The right-side drawer POSITIONING shell (detail drawers + inline create forms).
 * Absolute, anchored inset-y/right-0 inside the surface's `relative` root, so the
 * roster/board never compresses (it is layered OVER, not a flex sibling). Owns ONLY
 * the frame + width + z-order + click-stop; each drawer passes its own header+body
 * as `children` (and its own `data-testid` for the tests that assert it).
 *
 * It sits above the surface's own floating parts (z 20) and stops clicks from bubbling to
 * what is behind it.
 */
export function OverlayDrawer({ widthPx, maxWidthPct, testid, children }: {
  /** Fixed drawer width in px. */
  widthPx: number;
  /** Cap as a % of the surface so it never overflows on a narrow panel. */
  maxWidthPct: number;
  testid?: string;
  children: ReactNode;
}) {
  return (
    <div
      className="absolute inset-y-0 right-0 bg-[var(--color-card)] border-l border-[var(--color-border)] shadow-2xl flex flex-col"
      style={{ width: widthPx, maxWidth: `${maxWidthPct}%`, zIndex: 20 }}
      data-testid={testid}
      onClick={(e) => e.stopPropagation()}
    >
      {children}
    </div>
  );
}
