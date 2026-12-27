/**
 * pageFiles — the file each place shows beside its page (docs/design/2026-12-27-places.md):
 * one per place, kept while the app runs, so leaving a page and coming back finds the same
 * file, the same width and what was being written in it. A chat's own Canvas is another
 * thing (hooks/useCanvasHost) and is never read or written here.
 *
 * A file with unsaved edits is never replaced or closed by itself: the wish is held
 * (`next`), the editor is asked to close (`ask` goes up, its own question about unsaved
 * edits), and only its answer (`answered`) lets the next one in.
 *
 * @exports PageFile, PageFileSlice, pageFiles, usePageFile
 */
import { useSyncExternalStore } from 'react';
import type { PlaceId } from '../layout/navTable';

export interface PageFile {
  /** as GET /workspace/file takes it */
  path: string;
  /** what the person knows it by; the file's name when absent */
  title?: string;
  /** the files of the one thing it belongs to, itself included; the header switches between them */
  parts?: Array<{ path: string; label: string }>;
  /** the chat it was made in: its name, and the way to it */
  from?: { label: string; open: () => void };
  /** a file outside the workspace is read through the session that showed it, never edited */
  sessionId?: string;
}

export type Side = 'split' | 'full' | 'folded';

export interface PageFileSlice {
  file: PageFile | null;
  side: Side;
  /** the editor holds edits that are not saved */
  dirty: boolean;
  /** what comes once the editor let go: another file, or nothing (closed) */
  next: PageFile | null | undefined;
  /** goes up each time the editor is asked to close */
  ask: number;
}

const EMPTY: PageFileSlice = { file: null, side: 'split', dirty: false, next: undefined, ask: 0 };
let slices: Partial<Record<PlaceId, PageFileSlice>> = {};
const listeners = new Set<() => void>();

function put(place: PlaceId, change: Partial<PageFileSlice>): void {
  slices = { ...slices, [place]: { ...pageFiles.of(place), ...change } };
  listeners.forEach((l) => l());
}

export const pageFiles = {
  of: (place: PlaceId): PageFileSlice => slices[place] ?? EMPTY,
  /** every place that holds a file (each keeps its viewer) */
  all: () => slices,
  open(place: PlaceId, file: PageFile): void {
    const cur = pageFiles.of(place);
    const same = cur.file?.path === file.path;
    if (cur.dirty && !same) { put(place, { next: file, ask: cur.ask + 1, side: 'split' }); return; }
    // the same file from elsewhere: what is said about it may be newer, the viewer stays
    put(place, { file, next: undefined, side: cur.side === 'full' ? 'full' : 'split' });
  },
  close(place: PlaceId): void {
    const cur = pageFiles.of(place);
    if (!cur.file) return;
    if (cur.dirty) put(place, { next: null, ask: cur.ask + 1, side: cur.side === 'folded' ? 'split' : cur.side });
    else put(place, { file: null, next: undefined, side: 'split' });
  },
  /** The editor let the file go (nothing unsaved, saved, or thrown away on the person's word). */
  answered(place: PlaceId): void {
    const { next } = pageFiles.of(place);
    put(place, { file: next ?? null, next: undefined, dirty: false, side: 'split' });
  },
  setSide: (place: PlaceId, side: Side) => put(place, { side }),
  setDirty(place: PlaceId, dirty: boolean): void {
    if (pageFiles.of(place).dirty !== dirty) put(place, { dirty });
  },
  subscribe(l: () => void) { listeners.add(l); return () => { listeners.delete(l); }; },
  /** Tests start with none. */
  reset() { slices = {}; listeners.forEach((l) => l()); },
};

export function usePageFile(place: PlaceId): PageFileSlice {
  return useSyncExternalStore(pageFiles.subscribe, () => pageFiles.of(place));
}
