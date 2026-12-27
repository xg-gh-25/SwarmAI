/**
 * OverlayHost — the one page that is open, if any (OverlayContext.activeOverlay).
 *
 * A page is not a panel over the chat: it takes the whole content row, on the window's own
 * colour, the way the Swarm Out dashboard does. Its bar takes the tab strip's row
 * (ChatHeader draws it: the way back to the chats, the place's name in its colour), and
 * this component fills that bar's slot (pageBar) with the page's own part: the place's
 * tabs, where the person is inside the shown surface (overlayCrumbs), and at the right end
 * the surface's own views (SurfaceTabs, through HeaderSlotContext). With no bar on screen
 * (a test, a host rendered on its own) the same part is a header above the content.
 *
 * What a page is called, its tabs and its colour come from navTable (PLACES, SURFACES); its
 * content from the registry (overlayRegistry). Only one page shows at a time, and pages hold
 * no message box: talking happens in the chat tabs and in Swarm Out, and a page that needs
 * words sends its item there (overlayRegistry.dispatchPrompt).
 *
 * The chats stay mounted behind it, hidden (`.app-row[data-page]`, index.css), so coming
 * back costs nothing and nothing behind a page takes the focus. Geometry: `absolute
 * inset-0` of the content row, no measured coordinate, so the app's CSS zoom cannot shift
 * it. Escape closes it; a dialog or drawer opened inside takes Escape first (useLayer).
 *
 * A surface that throws shows its error in its own place (ErrorBoundary): the bar, the nav
 * and the rest of the app keep working.
 */
import { Suspense, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { QueryClientContext } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { useOverlay } from '../../contexts/OverlayContext';
import type { OverlayId } from './overlayIds';
import { getOverlaySpec, getOverlayCtxBridge } from './overlayRegistry';
import { PLACES, placeOf, surfaceOf } from './navTable';
import { prefetchNav } from './overlayQueries';
import { HeaderSlotContext, ViewSwitch } from '../overlay';
import { SettingsRail } from './SettingsRail';
import { pageBar } from './pageBar';
import { overlayTiming, timingOpen, timingMounted, timingClose } from './overlayTiming';
import { useEscape, useLayerFocus } from '../../hooks/useLayer';
import { ErrorBoundary } from '../common/ErrorBoundary';
import { OverlayCrumbsContext, type Crumb } from './overlayCrumbs';
import { PageCanvasFrame, PageFileViewers } from '../places/PageCanvas';
import { pageFiles } from '../places/pageFiles';

/** The page, and the viewers of the files opened beside pages: those outlive the page, so
 *  unsaved edits are still there when it is opened again. */
export function OverlayHost() {
  const { activeOverlay } = useOverlay();
  return <><PageFileViewers shown={placeOf(activeOverlay)} /><Page /></>;
}

function Page() {
  const { t } = useTranslation();
  const { activeOverlay: id, openOverlay, closeOverlay, agentId } = useOverlay();
  // optional: the host also renders without a QueryClientProvider (its own tests)
  const queryClient = useContext(QueryClientContext);
  const spec = getOverlaySpec(id);
  const isOpen = id != null && spec != null;
  const placeId = placeOf(id);
  const pageRef = useRef<HTMLDivElement>(null);
  const bar = pageBar.use();
  // the bar's place for the shown surface's own controls (state, so a surface that mounted
  // first draws there once it exists)
  const [slot, setSlot] = useState<HTMLElement | null>(null);

  // the shown surface's breadcrumb, kept with the id that set it: another surface starts
  // without one (the old surface's cleanup runs after the new one is painted)
  const [crumbState, setCrumbState] = useState<{ id: OverlayId | null; crumbs: Crumb[] | null }>({ id: null, crumbs: null });
  const setCrumbs = useCallback((c: Crumb[] | null) => setCrumbState({ id, crumbs: c }), [id]);
  const crumbs = crumbState.id === id ? crumbState.crumbs : null;

  // dev-only timing table (overlayTiming): open → code mounted, open → data. A layout
  // effect: content that is already loaded marks its mount in the same commit, after this
  useLayoutEffect(() => {
    if (id && isOpen) timingOpen(queryClient, id, { agentId }); else timingClose();
    // the agent is what the page opened with, not a reason to time it again
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, isOpen]);

  // The page is the bottom layer: a dialog or drawer inside it takes Escape first, and so
  // does a field that uses it (a rename, a search box). Focus moves into the page when it
  // opens or changes, and back to where it was on close; Tab is not trapped, because the
  // left nav beside it stays usable.
  // the file beside the page goes before the page
  useEscape(isOpen, () => { if (!placeId || !pageFiles.escape(placeId)) closeOverlay(); }, pageRef, { below: true });
  useLayerFocus(isOpen, pageRef, { trap: false, resetKey: id ?? '' });

  if (!isOpen) return null;

  // an id with no row (tests) falls back to itself as its title
  const surface = surfaceOf(id);
  const place = placeId ? PLACES[placeId] : undefined;
  // a file opened on this page is shown beside it (places/PageCanvas)
  const framed = (content: ReactNode) => (placeId && place?.files ? <PageCanvasFrame place={placeId}>{content}</PageCanvasFrame> : content);
  const parent = surface?.parent;
  const title = place ? t(place.labelKey) : id;
  const tabs = !parent ? place?.tabs : undefined;
  const chooseTab = (next: OverlayId) => {
    if (next !== id) { openOverlay(next); return; }
    // no target: the surface reads it as "go to your first page" (All Brains → its gallery)
    if (surface?.tabGoesHome) window.dispatchEvent(new CustomEvent(`swarm:show-${id}`));
  };

  const head = (
    <>
      {parent && (
        <button type="button" onClick={() => openOverlay(parent)} className="swarm-out-back" data-testid="page-parent"
          aria-label={t('ui.OverlayHost.backTo', { name: t(surfaceOf(parent)!.labelKey) })}>
          <span className="material-symbols-outlined icon-sm" aria-hidden>arrow_back</span>
          {t(surfaceOf(parent)!.labelKey)}
        </button>
      )}
      {parent && <Step>{surface ? t(surface.labelKey) : id}</Step>}
      {tabs && (
        // loaded on hover, like the nav entry itself
        <div className="flex-none" onMouseOver={(e) => {
          const over = (e.target as Element).closest('[data-testid^="page-tab-"]')?.getAttribute('data-testid')?.slice('page-tab-'.length);
          if (over && queryClient && surfaceOf(over)) prefetchNav(queryClient, over as OverlayId, { agentId });
        }}>
          <ViewSwitch label={title} testid="page-tabs" value={id} onChange={chooseTab}
            items={tabs.map((k) => ({ key: k, label: t(surfaceOf(k)!.labelKey), testid: `page-tab-${k}` }))} />
        </div>
      )}
      {crumbs?.map((c, i) => (
        <Step key={`${i}:${c.label}`} testid={c.testid} current={i === crumbs.length - 1}
          onClick={i < crumbs.length - 1 ? c.onClick : undefined}>{c.label}</Step>
      ))}
      <div ref={setSlot} className="page-slot" data-testid="page-slot" />
    </>
  );

  return (
    <div ref={pageRef} role="region" aria-label={title} tabIndex={-1} className="app-raised page-stage" data-testid="page-stage" data-page={id}>
      {bar ? createPortal(head, bar) : (
        <header className="flex h-[54px] flex-none items-center gap-3 px-4" data-testid="page-header">
          <h2 className="flex-none text-heading font-semibold">{title}</h2>
          {head}
        </header>
      )}
      <div className="flex min-h-0 flex-1">
        {place?.rail && <SettingsRail active={id} />}
        <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
          {/* Keyed by surface, so opening another one starts clean; surfaces that are parts of
              one page (spec.page) keep it. The Suspense boundary is
              required: every surface's content is a lazy chunk (overlayChunks). */}
          <ErrorBoundary key={spec.page ?? id} variant="panel">
            <Suspense fallback={(
              <div className="flex flex-1 items-center justify-center text-body text-[var(--color-text-muted)]" data-testid="page-loading">
                {t('ui.OverlayHost.loading')}
              </div>
            )}>
              {/* ctx = the host's close + the reactive agentId (OverlayContext) + ChatPage's
                  ref-backed handlers (the module bridge: stable, never stale) */}
              <OverlayCrumbsContext.Provider value={setCrumbs}>
                <HeaderSlotContext.Provider value={slot}>
                  {framed(spec.render({ close: closeOverlay, agentId, ...getOverlayCtxBridge() }))}
                </HeaderSlotContext.Provider>
              </OverlayCrumbsContext.Provider>
              {overlayTiming.enabled && <ContentMountMark id={id} />}
            </Suspense>
          </ErrorBoundary>
        </div>
      </div>
    </div>
  );
}

/** One step of where the person is inside the page, after its name. */
function Step({ children, current, onClick, testid }: { children: ReactNode; current?: boolean; onClick?: () => void; testid?: string }) {
  return (
    <span className="flex min-w-0 items-center gap-2.5 text-body" data-testid="page-crumb">
      <span className="text-[var(--color-text-muted)]" aria-hidden>›</span>
      {onClick ? (
        <button type="button" onClick={onClick} data-testid={testid} className="truncate text-[var(--color-text-secondary)] hover:text-[var(--color-text)]">{children}</button>
      ) : (
        <span className="truncate font-semibold text-[var(--color-text)]" data-testid={testid} aria-current={current ? 'page' : undefined}>{children}</span>
      )}
    </span>
  );
}

/** Dev-only: rendered inside the Suspense with the content, so it mounts once the
 *  content's code has loaded; logs open → mounted for the real-machine check. */
function ContentMountMark({ id }: { id: OverlayId }) {
  useEffect(() => { timingMounted(id); }, [id]);
  return null;
}
