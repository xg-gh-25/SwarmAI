/**
 * OverlayHost — the single mounting + geometry authority for every fullscreen surface
 * (OverlayHost subsystem, design 2026-08-04). Rendered ONCE inside the `relative`
 * MainContentArea (ThreeColumnLayout MainChatPanel). Reads `activeOverlay` from
 * OverlayContext, looks up the registered OverlaySpec, and wraps the spec's content in
 * the scrim + panel + header + spout chrome.
 *
 * ── Why this kills the zoom bug at the root (D5) ─────────────────────────────────────
 * The legacy fullscreen path lived in Modal: `position: fixed` + a rect measured by
 * `chatAreaBounds` (getBoundingClientRect, post-zoom px) written back as INLINE px on
 * the fixed scrim. Under `<html style.zoom=Z>` WebKit multiplied those px by Z again
 * → the 6-times-patched overflow double-count. OverlayHost instead uses
 * `position: absolute; inset: 0` of the in-flow MainContentArea. `inset:0` reads NO
 * coordinate — the browser sizes the scrim to the parent's content box, and CSS `zoom`
 * scales parent+child uniformly. There is no measured px to double-count, so the bug
 * is STRUCTURALLY impossible, not patched. `chatAreaBounds` is deleted (M5).
 *
 * ── Spout geometry (zoom-corrected) ─────────────────────────────────────────────────
 * The spout points at the LeftNav card that opened the surface — a card OUTSIDE the
 * host. Both the card rect and the host rect are read via getBoundingClientRect, which
 * under `<html style.zoom=Z>` returns ZOOM-SCALED (visual) px. The spout-local Y is
 * their difference — but that difference is then applied as a CSS `top` (a LAYOUT value
 * the browser re-scales by Z at paint). A raw visual-px difference therefore lands at
 * distance×Z → the spout drifts from the card by the zoom factor whenever Z≠1.
 * (An earlier version of this comment wrongly claimed "same-space subtraction makes zoom
 * cancel, no --app-zoom-inv needed" — the subtraction cancels the OFFSET, but the result
 * is still re-scaled when used as a CSS coordinate. XG reproduced the drift live at ≠100%.)
 * FIX: multiply EVERY getBoundingClientRect-derived value (card centerY, scrim top,
 * scrim height→panelHeight clamp) by `--app-zoom-inv` (=1/Z, published inline on <html>
 * by useZoom.applyZoom) to convert visual px → layout px BEFORE the math, so the CSS
 * `top` + `transformOrigin` land correctly inside the zoomed subtree. All three reads
 * must be converted or the clamp compares mixed coordinate spaces (Gate-1 finding). Same
 * class of fix as TerminalPanel's `zoom: var(--app-zoom-inv)` counter-zoom.
 *
 * Chrome (enter/exit state machine, Esc, ref-counted scroll-lock, header, spout nub) is
 * ported faithfully from Modal's fullscreen branch — only the POSITIONING model changes.
 *
 * A surface that throws while rendering shows its error inside its own panel (an
 * ErrorBoundary around the content, below the header): the header's close still
 * works and nothing else in the app is affected.
 */
import { Suspense, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { QueryClientContext } from '@tanstack/react-query';
import clsx from 'clsx';
import { useTranslation } from 'react-i18next';
import { useOverlay } from '../../contexts/OverlayContext';
import type { OverlayId } from './overlayIds';
import { getOverlaySpec, getOverlayCtxBridge } from './overlayRegistry';
import { navEntry, ZONE_TINT } from './navTable';
import { overlayTiming, timingOpen, timingMounted, timingClose } from './overlayTiming';
import { useEscape, useLayerFocus } from '../../hooks/useLayer';
import { ErrorBoundary } from '../common/ErrorBoundary';
import { OverlayCrumbsContext, type Crumb } from './overlayCrumbs';

// Responsive width tiers — CSS clamp(min, preferred%, max), resolved by the browser
// against the panel's containing block (the scrim = MainContentArea). Ported verbatim
// from Modal.FS_WIDTH so migrated surfaces keep identical widths.
export const OVERLAY_WIDTH = {
  s: 'clamp(360px, 34%, 560px)',
  m: 'clamp(440px, 46%, 760px)',
  l: 'clamp(600px, 62%, 1080px)',
  xl: 'clamp(760px, 70%, 1200px)',
} as const;


const PANEL_GAP = 20;   // left/right/bottom breathing gap inside the scrim
const NUB = 20;         // spout square size
const EXIT_MS = 300;    // exit-transition backstop (> the 280ms card transform)

export function OverlayHost() {
  const { t } = useTranslation();
  const { activeOverlay, openOverlay, closeOverlay, agentId } = useOverlay();
  // optional: the host also renders without a QueryClientProvider (its own tests)
  const queryClient = useContext(QueryClientContext);
  const spec = getOverlaySpec(activeOverlay);

  const scrimRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const unmountTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  // `renderedId` keeps the surface mounted through its exit transition; `entered`
  // drives the .open visual state. Mirrors Modal's isRendering/entered machine.
  const [renderedId, setRenderedId] = useState<OverlayId | null>(activeOverlay);
  const [entered, setEntered] = useState(false);
  // The source card's viewport center-y, captured at open (null = no spout).
  const [spoutCenterY, setSpoutCenterY] = useState<number | null>(null);
  const [spoutY, setSpoutY] = useState<number | null>(null);
  const [tint, setTint] = useState<string | null>(null);
  // the shown surface's breadcrumb (overlayCrumbs); another overlay starts without one
  // (kept with the id that set them, shown only while that surface is the rendered one:
  // the old surface's cleanup clearing them runs after the new one is painted)
  const [crumbState, setCrumbState] = useState<{ id: OverlayId | null; crumbs: Crumb[] | null }>({ id: null, crumbs: null });
  const setCrumbs = useCallback((c: Crumb[] | null) => setCrumbState({ id: renderedId, crumbs: c }), [renderedId]);
  const crumbs = crumbState.id === renderedId ? crumbState.crumbs : null;

  const isOpen = activeOverlay != null;

  // ---- Enter / exit state machine (ported from Modal) ----
  useEffect(() => {
    if (unmountTimer.current) {
      clearTimeout(unmountTimer.current);
      unmountTimer.current = null;
    }

    if (isOpen && spec) {
      setRenderedId(activeOverlay);
      // dev-only timing table (overlayTiming): open → code mounted, open → data
      timingOpen(queryClient, activeOverlay, { agentId });
      // Capture the spout origin: the live rect of the nav item that opens this id
      // (`[data-nav-id=<id>]`, navTable). None (a deep-link-only id) → no spout.
      const card = document.querySelector<HTMLElement>(`[data-nav-id="${activeOverlay}"]`);
      if (card) {
        const r = card.getBoundingClientRect();
        setSpoutCenterY(r.top + r.height / 2);
      } else {
        setSpoutCenterY(null);
        setSpoutY(null);
      }
      // the panel accent = the item's zone colour (navTable.ZONE_TINT)
      const entry = navEntry(activeOverlay);
      setTint(entry ? ZONE_TINT[entry.zone] : null);

      let raf2 = 0;
      const raf1 = requestAnimationFrame(() => {
        raf2 = requestAnimationFrame(() => setEntered(true));
      });
      return () => {
        cancelAnimationFrame(raf1);
        if (raf2) cancelAnimationFrame(raf2);
      };
    }

    // Closing: play exit, then unmount after the backstop.
    timingClose();
    setEntered(false);
    if (renderedId != null) {
      unmountTimer.current = setTimeout(() => {
        setRenderedId(null);
        unmountTimer.current = null;
      }, EXIT_MS);
    }
    return undefined;
    // renderedId excluded — including it would re-arm the timer.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeOverlay]);

  // ---- Escape and focus (hooks/useLayer). The overlay is the bottom layer: a dialog
  // or panel opened inside it takes Escape first, and a field inside it that takes
  // Escape for itself (a rename, a search box) keeps it. Focus moves into the panel
  // when it opens or switches surface, and goes back to the nav card on close; Tab is
  // not trapped, because the left nav beside the overlay stays usable. ----
  useEscape(isOpen, closeOverlay, panelRef);
  useLayerFocus(isOpen && renderedId != null, panelRef, { trap: false, resetKey: renderedId ?? '' });

  // ---- ref-counted body-scroll-lock (gate on isOpen, ported from Modal) ----
  useEffect(() => {
    if (!isOpen) return;
    const w = window as unknown as { __modalLockCount?: number };
    w.__modalLockCount = (w.__modalLockCount ?? 0) + 1;
    document.body.style.overflow = 'hidden';
    return () => {
      w.__modalLockCount = Math.max(0, (w.__modalLockCount ?? 1) - 1);
      if (w.__modalLockCount === 0) document.body.style.overflow = '';
    };
  }, [isOpen]);

  useEffect(() => () => { if (unmountTimer.current) clearTimeout(unmountTimer.current); }, []);

  // Spout panel-local Y: (source card center-y) − (host/scrim top). Both spoutCenterY
  // and the scrim rect are getBoundingClientRect reads = ZOOM-SCALED (visual) px under
  // `<html style.zoom=Z>`. The result is applied as a CSS `top` (a layout value re-scaled
  // by Z at paint), so we must convert visual→layout px (×invZoom) FIRST or the spout
  // drifts by the zoom factor. ALL THREE grBCR-derived values are converted (centerY,
  // scrim top, scrim height) so the clamp bound stays in the same coordinate space as
  // `local` (Gate-1: converting only some would clamp layout-px against visual-px). The
  // scrim IS the panel's positioning parent and the panel is top:0 inside it, so
  // scrim.top == panel.top.
  useLayoutEffect(() => {
    if (!isOpen || spoutCenterY == null) {
      if (spoutCenterY == null) setSpoutY(null);
      return;
    }
    const scrim = scrimRef.current;
    if (!scrim) return;
    // invZoom = 1/Z, published inline on <html> by useZoom.applyZoom (default "1").
    // Zoom is NOT a dep on purpose: spoutY is a LAYOUT-px value (grBCR÷Z), and layout px
    // is zoom-INVARIANT (zoom rescales rendering, not layout-box positions). So a zoom
    // change while the overlay is open needs no recompute — the frozen spoutY still paints
    // aligned to the card at the new Z (verified: nub center = cardCenter_layout×Z for any Z).
    const invZoom = parseFloat(document.documentElement.style.getPropertyValue('--app-zoom-inv')) || 1;
    const scrimRect = scrim.getBoundingClientRect();
    const scrimTop = scrimRect.top * invZoom;
    const panelHeight = Math.max(0, scrimRect.height * invZoom - PANEL_GAP);
    const local = spoutCenterY * invZoom - scrimTop - NUB / 2;
    setSpoutY(Math.max(8, Math.min(local, panelHeight - NUB - 8)));
  }, [isOpen, spoutCenterY, renderedId]);

  if (renderedId == null) return null;
  // During the exit transition activeOverlay is already null but we still render the
  // last surface; fall back to the last spec for content until unmount.
  const renderSpec = spec ?? getOverlaySpec(renderedId);
  if (!renderSpec) return null;

  // chrome from navTable; an id with no nav row (tests) falls back to its id as title
  const chrome = navEntry(renderedId);
  const parentChrome = chrome?.parent ? navEntry(chrome.parent) : undefined;
  const width = OVERLAY_WIDTH[chrome?.width ?? 'l'];

  return (
    <div
      ref={scrimRef}
      data-testid="overlay-host-scrim"
      className={clsx(
        // absolute inset:0 of the relative MainContentArea — covers ONLY the chat
        // content area (leftNav is outside this parent), zero measured coords.
        // NO overflow-hidden: the panel is bounded inside by construction (left/right/
        // bottom gaps + maxWidth), so its 80px drop-shadow stays visible (the shadow-
        // clip constraint Modal.tsx documents).
        'absolute inset-0 z-50',
        'transition-opacity duration-[220ms] ease-out',
        entered ? 'opacity-100' : 'opacity-0',
      )}
      style={{ background: 'var(--color-scrim)' }}
      onMouseDown={(e) => { if (e.target === scrimRef.current) closeOverlay(); }}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-label={chrome ? t(chrome.navLabelKey) : renderedId}
        tabIndex={-1}
        className={clsx(
          'absolute rounded-[18px] flex flex-col bg-[var(--color-card)] border shadow-2xl outline-none',
          'transition-[transform,opacity] duration-[280ms] ease-[cubic-bezier(.16,1,.3,1)]',
          'border-[color-mix(in_srgb,var(--panel-accent)_45%,var(--color-border))]',
          'shadow-[var(--shadow-overlay)] ring-1 ring-[color-mix(in_srgb,var(--panel-accent)_18%,transparent)]',
          entered ? 'opacity-100 translate-x-0 scale-100' : 'opacity-0 -translate-x-[34px] scale-[0.9]',
        )}
        style={{
          left: PANEL_GAP,
          top: 0,
          width,
          minWidth: 320,
          maxWidth: `calc(100% - ${PANEL_GAP * 2}px)`,
          transformOrigin: spoutY != null ? `left ${spoutY + 10}px` : 'left center',
          ['--panel-accent' as string]: tint ?? 'var(--color-primary)',
          ...(renderSpec.autoHeight
            ? { maxHeight: `calc(100% - ${PANEL_GAP * 2}px)` }
            : { bottom: PANEL_GAP }),
        }}
        onMouseDown={(e) => e.stopPropagation()}
      >
        {spoutY != null && (
          // Anchor only, no visible nub: the Nav item that opened the overlay is the
          // active key, which already joins the sheet, so a nub pointing at it said the
          // same thing twice. The anchor keeps the zoom-corrected Y that the panel's
          // transform-origin (the open/close motion) grows from.
          <div
            data-testid="overlay-host-spout"
            aria-hidden
            className="absolute w-0 h-0 pointer-events-none"
            style={{ left: -11, top: spoutY }}
          />
        )}
        {/* Header — ported from Modal fullscreen branch */}
        <div className="relative flex items-center gap-3 h-[50px] px-5 shrink-0 rounded-t-[18px] bg-gradient-to-b from-[var(--color-bg-chrome)] to-[var(--color-card)] border-b border-[var(--color-border)] before:absolute before:inset-x-0 before:bottom-0 before:h-px before:bg-gradient-to-r before:from-transparent before:via-[var(--panel-accent)] before:to-transparent before:opacity-50">
          {chrome?.mode && (
            <span
              className=" text-meta font-semibold uppercase tracking-[0.12em] text-[var(--panel-accent)] bg-[color-mix(in_srgb,var(--panel-accent)_14%,transparent)] ring-1 ring-[color-mix(in_srgb,var(--panel-accent)_25%,transparent)] px-2 py-[3px] rounded-md"
              data-testid="overlay-host-mode-badge"
            >
              {chrome.mode}
            </span>
          )}
          {parentChrome && chrome?.parent && (
            <>
              <button
                type="button"
                onClick={() => openOverlay(chrome.parent!)}
                className="flex items-center gap-1 font-semibold text-heading tracking-tight text-[var(--color-text-muted)] hover:text-[var(--panel-accent)] transition-colors"
                aria-label={t('ui.OverlayHost.backTo', { name: t(parentChrome.navLabelKey) })}
                data-testid="overlay-host-parent"
              >
                <span className="material-symbols-outlined icon-md" aria-hidden>arrow_back</span>
                {t(parentChrome.navLabelKey)}
              </button>
              <span className="text-heading text-[var(--color-text-faint)]" aria-hidden>/</span>
            </>
          )}
          {chrome?.titleGoesHome ? (
            <h2 className="font-semibold text-heading tracking-tight text-[var(--color-text)]">
              <button
                type="button"
                // no target: the surface reads it as "go to your home" (BrainHub → gallery)
                onClick={() => window.dispatchEvent(new CustomEvent(`swarm:show-${renderedId}`))}
                className="hover:text-[var(--panel-accent)] transition-colors"
                title={t('ui.OverlayHost.home', { name: t(chrome.navLabelKey) })}
                data-testid="overlay-host-title-home"
              >
                {t(chrome.navLabelKey)}
              </button>
            </h2>
          ) : (
            <h2 className={`font-semibold text-heading tracking-tight ${crumbs?.length ? 'text-[var(--color-text-muted)]' : 'text-[var(--color-text)]'}`}>
              {chrome ? t(chrome.navLabelKey) : renderedId}
            </h2>
          )}
          {/* the surface's breadcrumb after the title (overlayCrumbs): it says where you
              are (such a surface has no mode badge in navTable: it would repeat the title) */}
          {crumbs?.map((c, i) => (
            <span key={`${i}:${c.label}`} className="flex min-w-0 items-center gap-3" data-testid="overlay-host-crumb">
              <span className="text-heading text-[var(--color-text-faint)]" aria-hidden>›</span>
              {c.onClick && i < crumbs.length - 1 ? (
                <button type="button" onClick={c.onClick} data-testid={c.testid}
                  className="truncate font-semibold text-heading tracking-tight text-[var(--color-text-muted)] hover:text-[var(--panel-accent)] transition-colors">
                  {c.label}
                </button>
              ) : (
                <span className="truncate font-semibold text-heading tracking-tight text-[var(--color-text)]" data-testid={c.testid}
                  aria-current={i === crumbs.length - 1 ? 'page' : undefined}>{c.label}</span>
              )}
            </span>
          ))}
          {chrome?.subtitleKey && (
            <span className="text-small text-[var(--color-text-muted)] truncate" data-testid="overlay-host-subtitle">
              {t(chrome.subtitleKey)}
            </span>
          )}
          <div className="ml-auto flex items-center gap-3">
            <span className="hidden sm:flex items-center gap-1.5 whitespace-nowrap tabular-nums text-meta text-[var(--color-text-faint)]">
              <kbd className="border border-[var(--color-border)] rounded px-1.5 py-0.5 bg-[var(--color-bg)]">ESC</kbd>
              {t('ui.OverlayHost.toClose')}
            </span>
            <button
              onClick={closeOverlay}
              className="icon-btn-lg text-[var(--color-text-muted)] hover:text-[var(--color-text)] hover:bg-[var(--color-hover)] transition-colors"
              aria-label={t('common.button.close')}
            >
              <span className="material-symbols-outlined icon-md">close</span>
            </button>
          </div>
        </div>
        {/* Content — the registry render fn; host provides definite-height clip.
            ctx = host-owned close + ChatPage-owned tab handlers (via the bridge).
            Suspense boundary is REQUIRED: G2 lazy()-splits the heavy surfaces
            (BrainHub/Settings/Eval), and a lazy component rendered without a boundary
            throws "suspended on synchronous input" (run_06c49540, Gate 1). Eager
            surfaces never suspend, so the fallback only shows during a lazy chunk fetch. */}
        <div className="flex-1 min-h-0 flex flex-col overflow-hidden">
          {/* One surface's render error stays inside its panel (variant "panel"): without
              this boundary it reached the app-level one and the whole app showed
              "Something went wrong". Keyed by surface, so opening another one starts clean. */}
          <ErrorBoundary key={renderedId ?? ''} variant="panel">
          <Suspense
            fallback={
              <div
                className="flex-1 flex items-center justify-center text-body text-[var(--color-text-muted)]"
                data-testid="overlay-loading"
              >
                {t('ui.OverlayHost.loading')}
              </div>
            }
          >
            {/* ctx = host-owned close + reactive agentId (from OverlayContext, so an
                open surface re-renders on agent switch) + ref-backed dispatch handlers
                (from the non-reactive module bridge — stable, never stale). */}
            <OverlayCrumbsContext.Provider value={setCrumbs}>
              {renderSpec.render({ close: closeOverlay, agentId, ...getOverlayCtxBridge() })}
            </OverlayCrumbsContext.Provider>
            {overlayTiming.enabled && <ContentMountMark id={renderedId} />}
          </Suspense>
          </ErrorBoundary>
        </div>
      </div>
    </div>
  );
}

/** Dev-only: rendered inside the Suspense with the content, so it mounts once the
 *  content's code has loaded; logs open → mounted for the real-machine check
 *  (design left-nav-overlay-single-source.md §5.5). Data arrival is each overlay's. */
function ContentMountMark({ id }: { id: OverlayId }) {
  useEffect(() => { timingMounted(id); }, [id]);
  return null;
}
