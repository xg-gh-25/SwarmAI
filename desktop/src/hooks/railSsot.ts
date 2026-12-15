/**
 * railSsot — the PURE helpers that de-fragment the Canvas rail (D2).
 *
 * Before this module the "which kinds belong in the rail" rule was copy-pasted in
 * 4 places (CanvasOutputRail / useReferencedFiles + arrival-filter /
 * useCanvasAutoSurface). This module is the single source of truth they consume,
 * so a new kind is added in ONE place.
 *
 * @exports isRailKind — rail membership by review-verdict kind
 * @exports orderOutputs / railOrder — the rail's rows in display order (newest
 *   firstSeen first); the Canvas default selection opens railOrder()[0]
 *   (docs/design/super-canvas.md)
 * @exports outputRowOpenDetail — the open-file detail a rail row (and the default
 *   selection) dispatches
 */

import type { ChangeStatus, GroupedReferencedFiles, ReferencedFile, ReviewKind } from './useReferencedFiles';

/**
 * Does a review-verdict kind belong in the OUTPUTS rail?
 *
 * DROP: `process` (machine noise, also dropped server-side) and `source` (a mid-run
 * coding edit — suppressed while working; the finish batch re-emits as `source-final`).
 * KEEP: content | knowledge | source-final | external-diff | external-nodiff, and
 * `undefined` (an older backend that sends no kind → keep, no regression).
 *
 * SSOT so the ChatHeader output-count pill and the rail's visible rows can never
 * drift apart — both derive rail membership from THIS one predicate.
 */
export function isRailKind(kind: ReviewKind | undefined): boolean {
  return kind !== 'process' && kind !== 'source';
}

/** The rail's rows in display order: real deliverables (backend `kind`), newest
 *  first by firstSeen. A/M is a badge, not a sort key (XG 2026-10-23: the first row
 *  is the newest output, the same one a default selection opens). Pure; a missing
 *  `written` (stubbed/legacy caller) yields []. */
export function orderOutputs(grouped: GroupedReferencedFiles | undefined): ReferencedFile[] {
  return (grouped?.written ?? [])
    .filter((f) => isRailKind(f.kind))
    .sort((a, b) => b.firstSeen - a.firstSeen);
}

/** The rail's MAIN rows (Activity rows fold under their own toggle) in display
 *  order. The single ordering both the rail and the panel's default selection use. */
export function railOrder(grouped: GroupedReferencedFiles | undefined): ReferencedFile[] {
  return orderOutputs(grouped).filter((f) => f.role !== 'Activity');
}

/**
 * Build the swarm:open-file event detail for an output row. Pure — unit-tested.
 *
 * CONTENT-DEFAULT (run_d3cc1f2c, XG directive): a row (and the pipeline-finish
 * auto-open) renders the file's CONTENT — `autoDiff:false`; the diff is a per-file
 * "Show Changes" toggle inside FileEditorCore. The ABSOLUTE path is the resolve
 * anchor when present (a source-final row's display `path` is repo-relative and would
 * 404 at /workspace/file/resolve). `baseRef` (run_030dc98e) is a source-final row's
 * `<sha>^` diff baseline; `sessionId` (run_c014a4f3) lets an external file render
 * read-only.
 */
export function outputRowOpenDetail(
  path: string,
  _badge: ChangeStatus | undefined,
  absolutePath?: string,
  baseRef?: string,
  sessionId?: string,
): { path: string; autoDiff: boolean; baseRef?: string; sessionId?: string } {
  return { path: absolutePath || path, autoDiff: false, baseRef, sessionId };
}
