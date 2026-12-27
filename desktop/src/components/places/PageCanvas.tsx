/**
 * PageCanvas — a file beside the page it was opened from: the page stays on the left, the
 * Canvas is on the right, by the same rules as beside a chat (file-viewer/CanvasBeside: the
 * grip, folding to a strip, the whole row, one remembered width).
 *
 * - `PageCanvasFrame` (OverlayHost puts it round a page's content) is the row. The page is
 *   its first child whether a file is open or not, so opening one never mounts the page again.
 * - `PageFileViewers` (OverlayHost, always mounted) owns one FileViewer per place that holds a
 *   file, each drawn into a node of its own; the frame of the place on screen takes that node
 *   in. So a page can be left with unsaved edits and they are there when it is opened again.
 *   One that throws takes down only itself (ErrorBoundary): nothing else is above it.
 * - `usePageCanvas()` is what a page uses: open, close, what is open, and the order ↑ and ↓
 *   walk through.
 * - A link to a file inside what a page shows (a report, an old conversation) fires
 *   `swarm:open-file` as everywhere. While a page is open the person's own click belongs to
 *   it: the frame takes it first and marks it (`detail.page`), so the chat hidden behind the
 *   page keeps the file it had. One for a named chat (`tabId`), one a chat opens by itself
 *   (`auto`) and the agent's (`by`, `cmdId`) go to that chat, as before.
 *
 * Asking for a change needs a chat: the header leads to the one that made the file
 * (`PageFile.from`). Nothing here writes to a chat (`noChat`): the one behind the page has
 * nothing to do with the file. Escape has one order, `pageFiles.escape` (out of the full row,
 * then the file, then a step inside the page: `usePageEscape`): the host asks it first, and the
 * editor when the key was pressed in it.
 *
 * @exports PageCanvasFrame, PageFileViewers, usePageCanvas, usePageEscape, usePageFileOrder, usePageSession
 */
import './place.css';
import { Suspense, createContext, lazy, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useSyncExternalStore, type ReactNode, type RefObject } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import { PLACES, type PlaceId } from '../layout/navTable';
import { OverlayLoading } from '../layout/OverlayState';
import { CanvasBeside, CanvasShown } from '../file-viewer/CanvasBeside';
import { ErrorBoundary } from '../common/ErrorBoundary';
import api, { isApiError } from '../../services/api';
import { useEscape } from '../../hooks/useLayer';
import { isRemote } from '../../services/remoteSession';
import { pageFiles, sameOutput, usePageFile, type PageFile } from './pageFiles';

const FileViewer = lazy(() => import('../file-viewer/FileViewer'));
const nameOf = (path: string) => path.slice(path.lastIndexOf('/') + 1);

/** One node per place, moved between "nowhere" and the frame on screen. */
const nodes = new Map<PlaceId, HTMLDivElement>();
function nodeOf(place: PlaceId): HTMLDivElement {
  let n = nodes.get(place);
  if (!n) {
    n = document.createElement('div');
    n.className = 'flex h-full min-h-0 min-w-0 flex-col';
    nodes.set(place, n);
  }
  return n;
}

/** `shown`: the place on screen. Another place keeps its viewer only while it holds unsaved
 *  edits; without any the file is simply read again when its page is opened. */
export function PageFileViewers({ shown }: { shown: PlaceId | null }) {
  const all = useSyncExternalStore(pageFiles.subscribe, pageFiles.all);
  return <>{(Object.keys(all) as PlaceId[]).filter((p) => all[p]?.file && (p === shown || all[p]?.dirty)).map((p) => <Viewer key={p} place={p} shown={p === shown} />)}</>;
}

function Viewer({ place, shown }: { place: PlaceId; shown: boolean }) {
  const { file, side } = usePageFile(place);
  const { path = '', sessionId, gitStatus, workspaceId, autoDiff, baseRef } = file ?? {};
  // one object per file: the viewer opens a file when this changes
  const initialFile = useMemo(() => ({ filePath: path, fileName: nameOf(path), sessionId, gitStatus, workspaceId, autoDiff, baseRef }),
    [path, sessionId, gitStatus, workspaceId, autoDiff, baseRef]);
  const onClose = useCallback(() => pageFiles.closed(place), [place]);
  const onDirty = useCallback((d: boolean) => pageFiles.setDirty(place, d), [place]);
  // Escape in the editor itself: the same order as anywhere on the page, not the editor's own
  const onEscape = useCallback(() => pageFiles.escape(place), [place]);
  if (!file) return null;
  return createPortal(
    <ErrorBoundary key={path} variant="region">
      {/* folded, or its page left: it takes no key and draws nothing over the window */}
      <CanvasShown.Provider value={shown && side !== 'folded'}><Suspense fallback={<OverlayLoading />}>
        <FileViewer variant="panel" noChat initialFile={initialFile} onClose={onClose} onDirtyChange={onDirty} onEscape={onEscape} />
      </Suspense></CanvasShown.Provider>
    </ErrorBoundary>, nodeOf(place), place);
}

interface PageCanvasApi {
  /** the file shown beside the page, or null; folded away it is still the one open */
  file: PageFile | null;
  /** The one already open: closed again, so a row is a switch. */
  open: (file: PageFile) => void;
  /** Whether a row's file, or another file of the same output, is the one open: the row is lit. */
  isOpen: (file: PageFile) => boolean;
  close: () => void;
  setOrder: (files: PageFile[]) => void;
  setSession: (id: string | null) => void;
}

const nothing = () => undefined;
const NONE: PageCanvasApi = { file: null, open: nothing, isOpen: () => false, close: nothing, setOrder: nothing, setSession: nothing };
const PageCanvasContext = createContext<PageCanvasApi>(NONE);
const PageRowContext = createContext<{ place: PlaceId; row: RefObject<HTMLDivElement | null> } | null>(null);
const nowhere: RefObject<HTMLDivElement | null> = { current: null };
export const usePageCanvas = () => useContext(PageCanvasContext);

/** The files of the page in the order they are listed: ↑ and ↓ open the one before or after. */
export function usePageFileOrder(files: PageFile[]): void {
  const { setOrder } = usePageCanvas();
  useEffect(() => { setOrder(files); }, [files, setOrder]);
  useEffect(() => () => setOrder([]), [setOrder]);
}

/** The chat this page is showing (an old conversation): a file it names is looked for among
 *  that chat's own files first, and one outside the workspace is read through it. */
export function usePageSession(id: string | null): void {
  const { setSession } = usePageCanvas();
  useEffect(() => { setSession(id); return () => setSession(null); }, [id, setSession]);
}

/** Escape for a step inside a page (an open chat, a chosen brain): the file goes first, then
 *  *back*, and the page only after both. */
export function usePageEscape(active: boolean, back: () => void): void {
  const at = useContext(PageRowContext);
  useEscape(active, () => { if (!at || !pageFiles.escape(at.place)) back(); }, at?.row ?? nowhere);
}

const toast = (message: string) => document.dispatchEvent(new CustomEvent('swarm:toast', { detail: { message, severity: 'warning', id: 'page-file' } }));

/** Typing, or in something that uses the arrow keys itself. */
const usesArrows = (el: Element | null) => !!el?.closest('input, textarea, select, [contenteditable="true"], [role="menu"], [role="listbox"], [role="tablist"], [data-own-arrows]');

export function PageCanvasFrame({ place, children }: { place: PlaceId; children: ReactNode }) {
  const { t } = useTranslation();
  const { file, side } = usePageFile(place);
  const row = useRef<HTMLDivElement>(null);
  const inRow = useMemo(() => ({ place, row }), [place]);
  const order = useRef<PageFile[]>([]);
  const close = useCallback(() => pageFiles.close(place), [place]);
  const open = useCallback((f: PageFile) => {
    const cur = pageFiles.of(place);
    if (!sameOutput(cur.file, f)) pageFiles.open(place, f);
    else if (cur.side === 'folded') pageFiles.setSide(place, 'split');
    else close();
  }, [place, close]);
  const setOrder = useCallback((files: PageFile[]) => { order.current = files; }, []);
  const session = useRef<string | null>(null);
  const setSession = useCallback((id: string | null) => { session.current = id; }, []);
  const page = useMemo<PageCanvasApi>(() => ({ file, open, isOpen: (f) => sameOutput(file, f), close, setOrder, setSession }),
    [file, open, close, setOrder, setSession]);

  // a link inside the page (module docstring). Capture on the window: before the chat's listener
  const links = useRef(0);
  useEffect(() => {
    let here = true;
    const onOpen = (e: Event) => {
      const d = (e as CustomEvent<Partial<PageFile> & { tabId?: string; auto?: boolean; by?: string; cmdId?: string; page?: true } | null>).detail;
      if (!d?.path || d.tabId || d.auto || d.by || d.cmdId) return;
      d.page = true;
      const { path: wanted, sessionId: own, gitStatus, workspaceId, autoDiff, baseRef } = d as PageFile;
      const sid = own ?? session.current ?? undefined;
      // a chat on another machine names that machine's files (useCanvasHost says the same)
      if (isRemote(sid)) { toast(t('swarmOut.hiveTab.noLocalOpen')); return; }
      // the last thing chosen wins, whatever answers first; nothing opens once the page is left
      const link = ++links.current, { turn } = pageFiles.of(place);
      const late = () => !here || link !== links.current || turn !== pageFiles.of(place).turn;
      void api.get<{ resolved_path: string; session_product?: boolean }>('/workspace/file/resolve', { params: { path: wanted, ...(sid && !own ? { session_id: sid } : {}) } })
        .then(({ data }) => {
          if (late()) return;
          const sessionId = own ?? (data.session_product ? sid : undefined);
          pageFiles.open(place, { path: data.resolved_path, gitStatus, workspaceId, autoDiff, baseRef, ...(sessionId && { sessionId }) });
        }, (err: unknown) => {
          if (late()) return;
          toast(!isApiError(err) || err.statusCode === 404 ? t('ui.useCanvasHost.fileNotFound', { path: wanted }) : err.message);
        });
    };
    window.addEventListener('swarm:open-file', onOpen, true);
    return () => { here = false; window.removeEventListener('swarm:open-file', onOpen, true); };
  }, [place, t]);

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (!file || side === 'folded' || (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') || e.altKey || e.metaKey || e.ctrlKey || e.shiftKey
      || e.defaultPrevented || usesArrows(e.target as Element)) return;
    // the file itself, else the thing it is a part of (two lines of a list can be parts of one)
    const own = order.current.findIndex((f) => f.path === file.path);
    const at = own >= 0 ? own : order.current.findIndex((f) => f.parts?.some((p) => p.path === file.path));
    const to = order.current[at + (e.key === 'ArrowDown' ? 1 : -1)];
    if (at < 0 || !to) return;
    e.preventDefault();
    pageFiles.open(place, to);
  };

  const slot = useCallback((el: HTMLDivElement | null) => { if (el) el.appendChild(nodeOf(place)); }, [place]);
  // the viewer's node outlives this frame: taken out before React removes what holds it. The
  // question about unsaved edits does not: it is asked where the file can be seen
  useLayoutEffect(() => () => { nodes.get(place)?.remove(); pageFiles.settle(place, false); }, [place]);

  return (
    <PageCanvasContext.Provider value={page}><PageRowContext.Provider value={inRow}>
      <div ref={row} className="app-row page-row" data-canvas-sheet="" data-file={file ? side : undefined}>
        {/* takes the focus of a click on a row (WebKit gives a clicked button none), so ↑ ↓ go on from it */}
        <div className="page-row-page" tabIndex={-1} onKeyDown={onKeyDown}>{children}</div>
        {file && (
          <CanvasBeside side={side} onSide={(next) => pageFiles.setSide(place, next)} leftLabel={t(PLACES[place].labelKey)}
            railLabel={file.title ?? nameOf(file.path)} railTestId="page-file-rail">
            {/* takes the focus of a click on the header (WebKit again): Escape is then the Canvas's, not the page's behind it */}
            <div tabIndex={-1} className="flex min-h-0 flex-1 flex-col outline-none">
              <PageFileHead place={place} file={file} onClose={close} />
              {file.about}
              <Unsaved place={place} />
              <div ref={slot} className="min-h-0 flex-1" data-testid="page-file" />
            </div>
          </CanvasBeside>
        )}
      </div>
    </PageRowContext.Provider></PageCanvasContext.Provider>
  );
}

/** Asked before unsaved edits are given up for another file or for closing this one. */
function Unsaved({ place }: { place: PlaceId }) {
  const { t } = useTranslation();
  const { file, held } = usePageFile(place);
  if (held === undefined || !file) return null;
  return (
    <div role="alert" className="mx-2 mb-2 flex flex-none flex-wrap items-center gap-2 rounded-lg px-3 py-1.5 text-small text-[var(--color-text)]"
      style={{ background: 'color-mix(in srgb, var(--color-status-warning) 14%, transparent)' }} data-testid="page-file-unsaved">
      <span className="min-w-0 flex-1">{t('ui.FileViewerPanel.unsavedIn')}<b>{file.title ?? nameOf(file.path)}</b></span>
      <button type="button" className="btn-sm btn-ghost" onClick={() => pageFiles.settle(place, false)} data-testid="page-file-keep">{t('ui.FileViewerPanel.keepEditing')}</button>
      <button type="button" className="btn-sm btn-warning" onClick={() => pageFiles.settle(place, true)} data-testid="page-file-discard">
        {held ? t('ui.FileViewerPanel.discardAndOpen', { name: held.title ?? nameOf(held.path) }) : t('ui.PageCanvas.discard')}
      </button>
    </div>
  );
}

function PageFileHead({ place, file, onClose }: { place: PlaceId; file: PageFile; onClose: () => void }) {
  const { t } = useTranslation();
  const { side } = usePageFile(place);
  const parts = file.parts && file.parts.length > 1 ? file.parts : null;
  const icon = (n: string) => <span className="material-symbols-outlined icon-sm" aria-hidden>{n}</span>;
  return (
    <header className="flex h-11 flex-none items-center gap-2 pl-4 pr-2" data-testid="page-file-head">
      <h2 className="min-w-0 truncate text-heading font-semibold" title={file.path}>{file.title ?? nameOf(file.path)}</h2>
      {parts && (
        <select className="max-w-[40%] min-w-0 truncate rounded-lg bg-transparent px-1.5 text-small text-[var(--color-text-secondary)]"
          aria-label={t('ui.PageCanvas.parts')} value={file.path} data-testid="page-file-parts"
          onChange={(e) => pageFiles.open(place, { ...file, path: e.target.value })}>
          {parts.map((p) => <option key={p.path} value={p.path}>{p.label}</option>)}
        </select>
      )}
      <span className="flex-1" />
      {file.from && (
        <button type="button" className="btn-sm btn-ghost min-w-0 max-w-[45%]" onClick={file.from.open} data-testid="page-file-chat"
          title={t('ui.PageCanvas.toChat', { name: file.from.label })}>
          {icon('forum')}<span className="truncate">{file.from.label}</span>
        </button>
      )}
      <button type="button" className="icon-btn" onClick={() => pageFiles.setSide(place, side === 'full' ? 'split' : 'full')} data-testid="page-file-full"
        title={t(side === 'full' ? 'ui.PageCanvas.beside' : 'ui.PageCanvas.full')} aria-label={t(side === 'full' ? 'ui.PageCanvas.beside' : 'ui.PageCanvas.full')}>
        {icon(side === 'full' ? 'close_fullscreen' : 'open_in_full')}
      </button>
      <button type="button" className="icon-btn" onClick={() => pageFiles.setSide(place, 'folded')} title={t('ui.PageCanvas.fold')} aria-label={t('ui.PageCanvas.fold')} data-testid="page-file-fold">
        {icon('right_panel_close')}
      </button>
      <button type="button" className="icon-btn" onClick={onClose} title={t('ui.PageCanvas.close')} aria-label={t('ui.PageCanvas.close')} data-testid="page-file-close">
        {icon('close')}
      </button>
    </header>
  );
}
