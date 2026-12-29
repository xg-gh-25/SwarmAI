/**
 * BrainPage — "what does Swarm know" (docs/design/2026-12-27-places.md, "Brain"). One page for the
 * ids brain-hub, context, library, learning and health: the id says which view it opens on, and
 * going to another view here takes the id along, so what is open is always what the app says is
 * open. It opens on the overview (./HomeView); every other view has the list at its left
 * (./BrainList), which folds while a file is open beside the page.
 *
 * `swarm:show-brain-hub` with a Brain's name opens that Brain, also when it is what mounted this
 * page (overlayTarget); with none, and on the page's own name in the bar, it goes home.
 * `MemoryView`, `ContextFilesView`, `LibraryView` and `BetterView` are views of their own beside this file.
 *
 * It owns what outlives a view: the words searched for on the overview, the entries withdrawn
 * since it opened, and where the person came from.
 *
 * @exports BrainPage
 */
import './brain.css';
import { Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useQueryClient } from '@tanstack/react-query';
import { useOverlay } from '../../../contexts/OverlayContext';
import { brainsChanged, useBrainsWithPinned } from '../../../services/ddd';
import { takeOverlayTarget } from '../../../utils/overlayTarget';
import { ErrorBoundary } from '../../common/ErrorBoundary';
import type { OverlayId } from '../../layout/overlayIds';
import { invalidateOverlay, overlayQuery } from '../../layout/overlayQueries';
import type { DispatchPrompt } from '../../layout/overlayRegistry';
import { OverlayLoading } from '../../layout/OverlayState';
import { PAGE_HOME_EVENT } from '../../layout/pageBar';
import { Act } from '../../look';
import { PlaceHead, PlacePage, pressedIn, usePressed } from '../kit';
import { usePageCanvas, usePageEscape } from '../PageCanvas';
import { BetterView } from './BetterView';
import { BrainList, CellList, Switch, useOwnCells } from './BrainList';
import { ContextFilesView } from './ContextFilesView';
import { BrainPageContext, makeDrafts, say, type BrainPageApi } from './brainPageApi';
import { ALL, BETTER, brainRows, isClash, entriesOf, FILES, GENERAL, HOME, idOf, LIBRARY, MEMORY, targetView, viewOf, type ViewKey } from './brainRows';
import { GeneralBrain } from './GeneralBrain';
import { HomeView } from './HomeView';
import { MORE, NEW } from './Honeycomb';
import { LibraryView } from './LibraryView';
import { MemoryView } from './MemoryView';
import { OneBrain } from './OneBrain';
import { errorText } from './betterParts';

/** Longer than the Canvas takes to its width (`canvas-width-reveal`). */
const EASE_MS = 600;

export function BrainPage({ id, close, onDispatch }: { id: OverlayId; close: () => void; onDispatch?: DispatchPrompt }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const { openOverlay } = useOverlay();
  const { file } = usePageCanvas();
  const listQ = useBrainsWithPinned();
  const own = useOwnCells();
  const [view, setView] = useState<ViewKey>(() => viewOf(id));
  const [came, setCame] = useState<ViewKey | undefined>(undefined);
  const [words, setWords] = useState('');
  const [gone, setGone] = useState<ReadonlySet<string>>(new Set());
  const box = useRef<HTMLDivElement>(null);
  const now = useRef({ id, view });
  now.current = { id, view };

  const go = useCallback((to: ViewKey) => {
    if (to === NEW) { openOverlay('new-brain'); return; }
    const { id: shown, view: from } = now.current;
    const next = to === MORE ? ALL : to;
    if (next !== from) setCame(from);
    setView(next);
    const nextId = idOf(next, shown);
    if (nextId !== shown) openOverlay(nextId);
  }, [openOverlay]);
  // the id changed from outside (a link, the agent): the view it names, unless that is shown
  // (not when it opens: what it was opened at is on its way, and has another id)
  const wasId = useRef(id);
  useEffect(() => {
    if (wasId.current === id) return;
    wasId.current = id;
    setView((v) => (idOf(v, id) === id ? v : viewOf(id)));
  }, [id]);

  useLayoutEffect(() => {
    // the event that mounted this page has fired already: what it named waits here
    const waiting = takeOverlayTarget('brain-hub');
    if (waiting) go(targetView(waiting));
    const home = () => { setWords(''); go(HOME); };
    const onShow = (e: Event) => {
      const name = (e as CustomEvent<{ brain?: string } | null>).detail?.brain;
      takeOverlayTarget('brain-hub');
      if (!name) { home(); return; }
      const to = targetView(name);
      go(to);
      openOverlay(idOf(to, 'brain-hub')); // the event has just made it this page's own id
    };
    window.addEventListener('swarm:show-brain-hub', onShow);
    window.addEventListener(PAGE_HOME_EVENT, home);
    // Memory and Context Files are under one id: asked for by its event, it is Memory
    const onMemory = () => go(MEMORY);
    window.addEventListener('swarm:show-context', onMemory);
    return () => {
      window.removeEventListener('swarm:show-brain-hub', onShow);
      window.removeEventListener(PAGE_HOME_EVENT, home);
      window.removeEventListener('swarm:show-context', onMemory);
    };
  }, [go, openOverlay]);

  // what had the focus went with the view: the keyboard goes on from the new one
  useEffect(() => {
    if (document.activeElement !== document.body || view === HOME) return;
    (box.current?.querySelector<HTMLElement>('[data-testid="place-title"]') ?? box.current)?.focus({ preventScroll: true });
  }, [view]);

  const pressed = usePressed();
  // the page gets narrow: what the file was opened from stays in sight (PlacePage goes to the
  // first thing that is open, which here is often a list), also while the width still eases and
  // the lines above it wrap
  useLayoutEffect(() => {
    const el = box.current;
    if (!file || !el) return undefined;
    // several can show the same file: the one that was pressed, else the first that is lit
    const from = pressedIn(el, pressed);
    // walked to with the arrows, a row of the file tree has the focus: that row, though a list
    // of the page may show the same file
    const walked = () => (el.contains(document.activeElement) ? document.activeElement?.closest('[role="treeitem"]') : null);
    const keep = () => ((from?.isConnected ? from : null) ?? walked() ?? el.querySelector('.pl-file[data-open], .lk-act[aria-pressed="true"]'))?.scrollIntoView?.({ block: 'nearest' });
    keep();
    if (typeof ResizeObserver === 'undefined') return undefined;
    const eases = new ResizeObserver(keep);
    eases.observe(el);
    const done = setTimeout(() => eases.disconnect(), EASE_MS);
    return () => { clearTimeout(done); eases.disconnect(); };
  }, [file, pressed]);

  const list = listQ.data;
  const rows = useMemo(() => brainRows(list, t), [list, t]);
  const facts = useMemo(() => {
    if (!list) return '';
    const all = list.brains.reduce((n, b) => n + entriesOf(b), 0) + (list.general?.entries ?? 0);
    const week = [...list.brains, ...(list.general ? [list.general] : [])].reduce((n, b) => n + (b.learnedWeek ?? 0), 0);
    return [t('ui.BrainPage.brains', { count: rows.length }), all > 0 && t('ui.BrainPage.entries', { count: all, n: all.toLocaleString() }),
      week > 0 && t('ui.BrainPage.fromThisWeek', { n: week.toLocaleString() })].filter(Boolean).join(t('ui.BrainPage.comma'));
  }, [list, rows.length, t]);

  // a view is a step inside the page: Escape goes back to the overview before the page closes
  usePageEscape(view !== HOME, () => go(HOME));

  const [drafts] = useState(makeDrafts);
  const api = useMemo<BrainPageApi>(() => ({
    go, gone, drafts,
    toChat: (prompt, send) => {
      let landed = false;
      try { landed = onDispatch?.(prompt, { autoSend: send }) ?? false; } catch { landed = false; }
      if (landed) close(); else say(t('ui.BrainPage.noChat'), 'warning');
      return landed;
    },
    withdrawn: (anchor, brain) => {
      setGone((g) => new Set([...g, anchor]));
      void invalidateOverlay(qc, 'brain');
      brainsChanged(qc);
      // no name: it can be any Brain's
      for (const key of ['brain-knowledge', 'brain-detail']) void qc.invalidateQueries({ queryKey: brain ? [key, brain] : [key] });
      // what every reply carries, and what was learned, are other views of the same entries
      for (const key of ['ingestion', 'brain-entries', overlayQuery.contextLite().queryKey[0]]) void qc.invalidateQueries({ queryKey: [key] });
    },
  }), [go, gone, drafts, onDispatch, close, qc, t]);

  const error = listQ.isError ? errorText(listQ.error) : null;
  const retry = () => { void listQ.refetch(); };
  const note = error && !list ? <p role="alert">{t('ui.BrainPage.brainsFailed', { error })} <Act small icon="refresh" onClick={retry} data-testid="brain-list-retry">{t('common.button.retry')}</Act></p>
    : !list ? <p data-testid="brain-list-loading">{t('ui.BrainPage.brainsLoading')}</p> : null;
  const listProps = { rows, own, current: view, onOpen: go, note };
  const named = (key: ViewKey) => own.find((o) => o.key === key)?.name ?? rows.find((r) => r.key === key)?.name ?? key;
  /** The view's name; while the list is folded, the way to another view. */
  const title = <><span className="br-name">{named(view)}</span><Switch {...listProps} name={named(view)} /></>;

  const shown = (): ReactNode => {
    if (view === HOME) return <HomeView rows={rows} own={own} facts={facts} loading={!list && !error} error={error} onRetry={retry} words={words} onWords={setWords} at={came} onOpen={go} />;
    if (view === ALL) {
      return (
        <PlacePage width="text" testid="brain-all">
          <PlaceHead title={t('ui.BrainPage.brains', { count: rows.length })}><Act icon="arrow_back" onClick={() => go(HOME)} data-testid="brain-back">{t('ui.BrainPage.toOverview')}</Act></PlaceHead>
          <div className="lk-card"><CellList rows={rows} own={own} onOpen={go} onlyBrains /></div>
        </PlacePage>
      );
    }
    if (view === GENERAL) return <GeneralBrain general={list?.general ?? null} title={title} />;
    // called by their own names, so their title is the way to switch, as a Brain's is
    if (view === MEMORY) return <MemoryView title={title} />;
    if (view === FILES) return <ContextFilesView title={title} />;
    const of = view === LIBRARY ? <LibraryView /> : view === BETTER ? <BetterView onDispatch={onDispatch ?? (() => false)} close={close} onOpen={openOverlay} /> : null;
    if (of) return <><div className="br-bar"><Switch {...listProps} name={named(view)} /></div>{of}</>;
    return <OneBrain name={view} summary={list?.brains.find((b) => b.name === view)} listed={!!list} self={list?.pinned[0] === view} clash={isClash(list, view)} title={title} />;
  };

  return (
    <BrainPageContext.Provider value={api}>
      <div className="place-page br-page" data-list={file ? 'folded' : 'beside'} data-view={view} data-testid="brain-page">
        {view !== HOME && view !== ALL && <BrainList {...listProps} />}
        <div ref={box} key={view} className="br-view" tabIndex={-1} data-testid="brain-view">
          <ErrorBoundary variant="panel"><Suspense fallback={<OverlayLoading />}>{shown()}</Suspense></ErrorBoundary>
        </div>
      </div>
    </BrainPageContext.Provider>
  );
}
