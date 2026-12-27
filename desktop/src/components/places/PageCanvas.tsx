/**
 * PageCanvas — a file beside the page it was opened from: the page stays on the left, the
 * Canvas is on the right. It has the width of `.page-file` (place.css) until the Canvas's own
 * divider (docs/design/2026-12-27-canvas-review-in-place.md) can stand beside a page too.
 *
 * - `PageCanvasFrame` (OverlayHost puts it round a page's content) is the row. The page is
 *   its first child whether a file is open or not, so opening one never mounts the page again.
 * - `PageFileViewers` (OverlayHost, always mounted) owns one FileViewer per place that holds a
 *   file, each drawn into a node of its own; the frame of the place on screen takes that node
 *   in. So a page can be left with unsaved edits and they are there when it is opened again.
 * - `usePageCanvas()` is what a page uses: open, close, what is open, and the order ↑ and ↓
 *   walk through.
 * - A link to a file inside what a page shows (a report, an old conversation) fires
 *   `swarm:open-file` as everywhere. While a page is open the person's own click belongs to
 *   it: the frame takes it first and marks it (`detail.page`), so the chat hidden behind the
 *   page keeps the file it had. One for a named chat (`tabId`), one a chat opens by itself
 *   (`auto`) and the agent's (`by`, `cmdId`) go to that chat, as before.
 *
 * Asking for a change needs a chat: the header leads to the one that made the file
 * (`PageFile.from`). There is no message box here.
 *
 * @exports PageCanvasFrame, PageFileViewers, usePageCanvas, usePageFileOrder, usePageSession
 */
import { Suspense, createContext, lazy, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useSyncExternalStore, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import type { PlaceId } from '../layout/navTable';
import { OverlayLoading } from '../layout/OverlayState';
import { useEscape } from '../../hooks/useLayer';
import api, { isApiError } from '../../services/api';
import { pageFiles, usePageFile, type PageFile } from './pageFiles';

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
  return <>{(Object.keys(all) as PlaceId[]).filter((p) => all[p]?.file && (p === shown || all[p]?.dirty)).map((p) => <Viewer key={p} place={p} />)}</>;
}

function Viewer({ place }: { place: PlaceId }) {
  const { file, ask } = usePageFile(place);
  const { path, sessionId } = file ?? { path: '', sessionId: undefined };
  // one object per file: the viewer opens a file when this changes
  const initialFile = useMemo(() => ({ filePath: path, fileName: nameOf(path), sessionId }), [path, sessionId]);
  const onClose = useCallback(() => pageFiles.answered(place), [place]);
  const onDirty = useCallback((d: boolean) => pageFiles.setDirty(place, d), [place]);
  if (!file) return null;
  return createPortal(
    <Suspense fallback={<OverlayLoading />}>
      <FileViewer variant="panel" initialFile={initialFile} onClose={onClose} closeRequest={ask} onDirtyChange={onDirty} />
    </Suspense>, nodeOf(place), place);
}

interface PageCanvasApi {
  /** the file shown beside the page, or null; folded away it is still the one open */
  file: PageFile | null;
  /** The one already open: closed again, so a row is a switch. */
  open: (file: PageFile) => void;
  close: () => void;
  setOrder: (files: PageFile[]) => void;
  setSession: (id: string | null) => void;
}

const nothing = () => undefined;
const NONE: PageCanvasApi = { file: null, open: nothing, close: nothing, setOrder: nothing, setSession: nothing };
const PageCanvasContext = createContext<PageCanvasApi>(NONE);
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

const toast = (message: string) => document.dispatchEvent(new CustomEvent('swarm:toast', { detail: { message, severity: 'warning', id: 'page-file' } }));

/** Typing, or in something that uses the arrow keys itself. */
const usesArrows = (el: Element | null) => !!el?.closest('input, textarea, select, [contenteditable="true"], [role="menu"], [role="listbox"], [role="tablist"], [data-own-arrows]');

export function PageCanvasFrame({ place, children }: { place: PlaceId; children: ReactNode }) {
  const { t } = useTranslation();
  const { file, side } = usePageFile(place);
  const order = useRef<PageFile[]>([]);
  const row = useRef<HTMLDivElement>(null);
  const close = useCallback(() => pageFiles.close(place), [place]);
  const open = useCallback((f: PageFile) => {
    const cur = pageFiles.of(place);
    if (cur.file?.path === f.path && cur.side !== 'folded') close(); else pageFiles.open(place, f);
  }, [place, close]);
  const setOrder = useCallback((files: PageFile[]) => { order.current = files; }, []);
  const session = useRef<string | null>(null);
  const setSession = useCallback((id: string | null) => { session.current = id; }, []);
  const page = useMemo<PageCanvasApi>(() => ({ file, open, close, setOrder, setSession }), [file, open, close, setOrder, setSession]);

  // a link inside the page (module docstring). Capture on the window: before the chat's listener
  const asked = useRef(0);
  useEffect(() => {
    const onOpen = (e: Event) => {
      const d = (e as CustomEvent<{ path?: string; sessionId?: string; tabId?: string; auto?: boolean; by?: string; cmdId?: string; page?: true } | null>).detail;
      if (!d?.path || d.tabId || d.auto || d.by || d.cmdId) return;
      d.page = true;
      const wanted = d.path, own = d.sessionId, sid = own ?? session.current ?? undefined, mine = ++asked.current;
      void api.get<{ resolved_path: string; session_product?: boolean }>('/workspace/file/resolve', { params: { path: wanted, ...(sid && !own ? { session_id: sid } : {}) } })
        .then(({ data }) => {
          // a later click wins, whatever answers first
          if (mine === asked.current) pageFiles.open(place, { path: data.resolved_path, sessionId: own ?? (data.session_product ? sid : undefined) });
        }, (err: unknown) => { if (mine === asked.current) toast(isApiError(err) && err.statusCode < 500 && err.statusCode !== 404 ? err.message : t('ui.useCanvasHost.fileNotFound', { path: wanted })); });
    };
    window.addEventListener('swarm:open-file', onOpen, true);
    return () => window.removeEventListener('swarm:open-file', onOpen, true);
  }, [place, t]);

  // Escape closes the file first, the page only after it (the page's own layer is under this one)
  useEscape(!!file && side === 'split', close, row);

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (!file || (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') || e.altKey || e.metaKey || e.ctrlKey || e.shiftKey
      || e.defaultPrevented || usesArrows(e.target as Element)) return;
    const at = order.current.findIndex((f) => f.path === file.path || f.parts?.some((p) => p.path === file.path));
    const to = order.current[at + (e.key === 'ArrowDown' ? 1 : -1)];
    if (at < 0 || !to) return;
    e.preventDefault();
    pageFiles.open(place, to);
  };

  const slot = useCallback((el: HTMLDivElement | null) => { if (el) el.appendChild(nodeOf(place)); }, [place]);
  // the viewer's node outlives this frame: taken out before React removes what holds it
  useLayoutEffect(() => () => { nodes.get(place)?.remove(); }, [place]);

  return (
    <PageCanvasContext.Provider value={page}>
      <div ref={row} className="app-row page-row" data-file={file ? side : undefined}>
        <div className="page-row-page" onKeyDown={onKeyDown}>{children}</div>
        {file && (side === 'folded' ? (
          <button type="button" className="canvas-rail page-file-rail" onClick={() => pageFiles.setSide(place, 'split')} data-testid="page-file-rail"
            title={t('ui.PageCanvas.beside')}>
            <span className="canvas-rail-text text-small">{file.title ?? nameOf(file.path)}</span>
          </button>
        ) : (
          <section className="page-file" aria-label={file.title ?? nameOf(file.path)}>
            <PageFileHead place={place} file={file} onClose={close} />
            <div ref={slot} className="min-h-0 flex-1" data-testid="page-file" />
          </section>
        ))}
      </div>
    </PageCanvasContext.Provider>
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
