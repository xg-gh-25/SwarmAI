/**
 * pageFiles — the file each place shows beside its page (docs/design/2026-12-27-places.md):
 * one per place, kept while the app runs, so leaving a page and coming back finds the same
 * file and what was being written in it. A chat's own Canvas is another thing
 * (hooks/useCanvasHost) and is never read or written here.
 *
 * A file with unsaved edits is never replaced or closed by itself: the wish is held (`held`)
 * and the page asks, in a line above the file, whether to throw the edits away. Keeping them
 * drops the wish; so does leaving the page.
 *
 * @exports PageFile, PageFileSlice, Side, pageFiles, usePageFile, sameOutput
 */
import { useSyncExternalStore, type ReactNode } from 'react';
import type { PlaceId } from '../layout/navTable';
import type { FileViewerProps } from '../file-viewer/FileViewer';

type Opened = NonNullable<FileViewerProps['initialFile']>;

export interface PageFile extends Pick<Opened, 'gitStatus' | 'workspaceId' | 'autoDiff' | 'baseRef'> {
  /** as GET /workspace/file takes it */
  path: string;
  /** what the person knows it by; the file's name when absent */
  title?: string;
  /** the files of the one thing it belongs to, itself included; the header switches between them */
  parts?: Array<{ path: string; label: string }>;
  /** the chat it was made in: its name, and the way to it */
  from?: { label: string; open: () => void };
  /** what else the page has to say about it, in a line under its name */
  about?: ReactNode;
  /** a file outside the workspace is read through the session that showed it, never edited */
  sessionId?: string;
}

export type Side = 'split' | 'full' | 'folded';

export interface PageFileSlice {
  file: PageFile | null;
  side: Side;
  /** the editor holds edits that are not saved */
  dirty: boolean;
  /** what waits for the unsaved edits to be given up: another file, or null (closed) */
  held?: PageFile | null;
  /** goes up with every file chosen or closed here: an answer that comes late knows it is late */
  turn: number;
}

const EMPTY: PageFileSlice = { file: null, side: 'split', dirty: false, turn: 0 };
let slices: Partial<Record<PlaceId, PageFileSlice>> = {};
const listeners = new Set<() => void>();

function put(place: PlaceId, change: Partial<PageFileSlice>): void {
  slices = { ...slices, [place]: { ...pageFiles.of(place), ...change } };
  listeners.forEach((l) => l());
}

/** Whether `file` is what is open, itself or another file of the same output. */
export const sameOutput = (open: PageFile | null, file: PageFile): boolean =>
  !!open && (open.path === file.path || !!file.parts?.some((p) => p.path === open.path));

export const pageFiles = {
  of: (place: PlaceId): PageFileSlice => slices[place] ?? EMPTY,
  /** every place that holds a file */
  all: () => slices,
  open(place: PlaceId, file: PageFile): void {
    const cur = pageFiles.of(place);
    const turn = cur.turn + 1;
    const side = cur.side === 'full' ? 'full' : 'split';
    // what is known of it stays when a link names only its path
    if (cur.file?.path === file.path) put(place, { file: { ...cur.file, ...file }, held: undefined, side, turn });
    else if (cur.dirty) put(place, { held: file, side, turn });
    else put(place, { file, held: undefined, side, turn });
  },
  /** What is said about the open file, when that is known later or changes. Only that: its
   *  edits, what waits for them and the side it is on stay. Another file than `path`: nothing. */
  say(place: PlaceId, path: string, said: Omit<PageFile, 'path' | 'sessionId'>): void {
    const { file } = pageFiles.of(place);
    if (file?.path === path) put(place, { file: { ...file, ...said } });
  },
  close(place: PlaceId): void {
    const cur = pageFiles.of(place);
    if (!cur.file) return;
    if (cur.dirty) put(place, { held: null, side: cur.side === 'folded' ? 'split' : cur.side, turn: cur.turn + 1 });
    else pageFiles.closed(place);
  },
  /** The viewer let it go by itself (its own close, a file that is gone). */
  closed: (place: PlaceId) => put(place, { file: null, held: undefined, dirty: false, side: 'split', turn: pageFiles.of(place).turn + 1 }),
  /** The person's answer about the unsaved edits. */
  settle(place: PlaceId, discard: boolean): void {
    const { held, turn } = pageFiles.of(place);
    if (held === undefined) return;
    if (!discard) put(place, { held: undefined });
    else if (held) put(place, { file: held, held: undefined, dirty: false, turn: turn + 1 });
    else pageFiles.closed(place);
  },
  setSide: (place: PlaceId, side: Side) => put(place, { side }),
  setDirty(place: PlaceId, dirty: boolean): void {
    const cur = pageFiles.of(place);
    if (cur.dirty === dirty) return;
    // saved while the question stood: what was asked for goes ahead
    put(place, { dirty });
    if (!dirty && cur.held !== undefined) pageFiles.settle(place, true);
  },
  /** Escape on a page: the file first. False when there is nothing here for it. */
  escape(place: PlaceId): boolean {
    const { file, side, held } = pageFiles.of(place);
    if (!file || side === 'folded') return false;
    if (held !== undefined) pageFiles.settle(place, false);
    else if (side === 'full') put(place, { side: 'split' });
    else pageFiles.close(place);
    return true;
  },
  subscribe(l: () => void) { listeners.add(l); return () => { listeners.delete(l); }; },
  /** Tests start with none. */
  reset() { slices = {}; listeners.forEach((l) => l()); },
};

export function usePageFile(place: PlaceId): PageFileSlice {
  return useSyncExternalStore(pageFiles.subscribe, () => pageFiles.of(place));
}
