/**
 * The ``layers`` button of the ChatInput bottom row and the panel it opens: "What Swarm sees
 * in this chat" (components/sees; docs/design/2026-12-29-what-swarm-sees.md). This file owns
 * where the panel stands and when it goes; what is in it is ``SeesPanel``'s.
 *
 * PANEL GEOMETRY (the reason this is not a plain popover):
 *   The panel is ANCHORED at its bottom-right corner to the button (a small tip points at the
 *   button's centre) and grows toward the TOP-LEFT, flying out with a scale+fade animation
 *   whose transform-origin is bottom-right. It is bounded to a SAFE region so it can never
 *   overlap the chrome or leave the window:
 *     - right of the left nav and under the chat's bar, each measured where it stands
 *     - right/bottom clamped inside the window
 *   It is one narrow list, as wide as that region allows up to MAX_W, and as high as its content,
 *   up to the region: past that it scrolls INSIDE. Recomputed on open + scroll + resize + app zoom, and
 *   when anything around the button changes size (the Canvas beside the chat moves the button
 *   after the window's own resize event).
 *   All of it is in layout CSS px: a rect is scaled first (utils/layoutViewport), or the panel
 *   leaves its button and the window at any app zoom but 100%.
 *
 * Rendered via ``createPortal`` to ``document.body`` to escape overflow-hidden
 * ancestors. What is pressed in it is read in the Canvas beside the chat, so a press in the Canvas
 * leaves it open. Dismissal: a press anywhere else, Escape (the search first), its own close
 * button, tab-switch (sessionId change), a page opened over the chat. While the Canvas has the
 * whole row its button is not there: it is out of sight, takes no key, and comes back with it.
 */

import { useState, useRef, useEffect, useCallback, type CSSProperties } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import type { SystemPromptMetadata } from '../../../types';
import { SeesPanel } from '../../../components/sees/SeesPanel';
import { readAgain, setTyped, typedIn } from '../../../components/sees/seesStore';
import type { SeesView } from '../../../components/sees/seesView';
import { wasInCanvas } from '../../../components/file-viewer/canvasPress';
import { useEscape } from '../../../hooks/useLayer';
import { APP_ZOOM_EVENT, layoutViewportHeight, layoutViewportWidth, rectToCssScale } from '../../../utils/layoutViewport';

export interface TSCCPopoverButtonProps {
  sessionId: string | null;
  metadata: SystemPromptMetadata | null;
  /** What the Canvas shows of what Swarm was given, if anything. */
  shown?: SeesView | null;
  /** A page covers the chat. */
  covered?: boolean;
  /** The refresh beside the ring: restarts the chat with a summary. */
  onRestart?: () => void;
  /** Swarm is answering, so the chat cannot be restarted now. */
  busy?: boolean;
  /** It cannot be restarted now for another reason (no connection, a restart going on). */
  restartOff?: boolean;
}

/** What the panel stays right of and under: the left nav and the bar over the chat. */
const NAV = '.app-nav';
const CHAT_BAR = '.app-bar';
/** The macOS title bar lies over the window's top (TitleBarStyle::Overlay), bar or no bar. */
const TITLE_BAR = 28;
const MARGIN = 12; // breathing room from each chrome edge
const GAP = 10; // between the button and the panel: the tip stands in it
/** Wide enough for a file, how it is loaded and its size in one line. */
const MAX_W = 470;
// Below this the panel is not usable at all. Under the floor it is hidden rather than drawn as a
// sliver (or in a stale oversized box that would overlap the chrome).
const FLOOR = 120;

interface PanelBox {
  right: number; // CSS px from viewport right edge
  bottom: number; // CSS px from viewport bottom edge
  width: number;
  maxHeight: number;
  /** From the panel's right edge to the button's centre: where the tip points. */
  tip: number;
}

export function TSCCPopoverButton({ sessionId, metadata, shown = null, covered, onRestart, busy, restartOff }: TSCCPopoverButtonProps) {
  const { t } = useTranslation();
  const [isOpen, setIsOpen] = useState<boolean>(false);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const popoverRef = useRef<HTMLDivElement>(null);

  const isDisabled = sessionId === null;

  const prevSessionIdRef = useRef<string | null>(sessionId);
  useEffect(() => {
    if (prevSessionIdRef.current !== sessionId) {
      setIsOpen(false);
    }
    prevSessionIdRef.current = sessionId;
  }, [sessionId]);
  useEffect(() => { if (covered) setIsOpen(false); }, [covered]);

  // A turn of this chat ended: whoever shows what it was given reads it again.
  const told = useRef({ sessionId, metadata });
  useEffect(() => {
    const was = told.current;
    told.current = { sessionId, metadata };
    if (sessionId && was.sessionId === sessionId && was.metadata !== metadata) readAgain(sessionId);
  }, [sessionId, metadata]);

  // Closed by the person: the focus goes back to the button, unless they are at work elsewhere
  // (in the Canvas). (Not when a press elsewhere closed it: that press has already said where
  // the focus goes.)
  const close = useCallback(() => {
    const at = document.activeElement;
    setIsOpen(false);
    if (!at || at === document.body || popoverRef.current?.contains(at)) buttonRef.current?.focus();
  }, []);

  // Click-outside + Escape dismissal — listeners only while open.
  useEffect(() => {
    if (!isOpen) return;
    const handleMouseDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (
        popoverRef.current?.contains(target) ||
        buttonRef.current?.contains(target) ||
        wasInCanvas(e)
      ) {
        return;
      }
      setIsOpen(false);
    };
    document.addEventListener('mousedown', handleMouseDown);
    return () => {
      document.removeEventListener('mousedown', handleMouseDown);
    };
  }, [isOpen]);
  // Compute the safe box: anchored bottom-right to the button, grown toward
  // top-left, clamped so it never crosses the nav / tab bar / window edges.
  const [box, setBox] = useState<PanelBox | null>(null);

  const recompute = useCallback(() => {
    const btn = buttonRef.current;
    if (!btn) return;
    const scale = rectToCssScale();
    const edge = (of: string, side: 'right' | 'bottom') => (document.querySelector(of)?.getBoundingClientRect()[side] ?? 0) * scale;
    const rect = btn.getBoundingClientRect();
    const vw = layoutViewportWidth();
    const vh = layoutViewportHeight();

    // Anchor: bottom-right corner sits just above the button's top edge,
    // right-aligned to the button's right edge.
    const right = Math.max(MARGIN, vw - rect.right * scale);
    const bottom = Math.max(MARGIN, vh - rect.top * scale + GAP);
    const tip = vw - right - ((rect.left + rect.right) / 2) * scale;

    // Available space growing up-and-left from that anchor, respecting chrome.
    const availW = vw - right - (edge(NAV, 'right') + MARGIN);
    const availH = vh - bottom - (Math.max(TITLE_BAR, edge(CHAT_BAR, 'bottom')) + MARGIN);

    // Two different "cannot size it" cases, which must NOT be treated alike.
    //
    // (a) Degenerate viewport — innerWidth/innerHeight ~0 during Tauri boot
    //     frames, or a non-finite measurement. Nothing real is being reported,
    //     so keep the last good box rather than thrashing the panel closed.
    if (!Number.isFinite(vw) || !Number.isFinite(vh) || vw < 1 || vh < 1) {
      return;
    }
    // (b) A REAL viewport that is genuinely too small for a usable panel. Here
    //     an early return would retain the previous, larger box — which then
    //     overlaps the left-nav and tab-bar, contradicting the guarantee below.
    //     Clear the box instead: without one the panel is hidden until there is room
    //     again, so nothing overlaps and no 0px-sized dialog is left focusable to a
    //     screen reader. (The same when the button itself is not laid out.)
    if (!Number.isFinite(availW) || !Number.isFinite(availH)
        || availW < FLOOR || availH < FLOOR) {
      setBox(null);
      return;
    }

    setBox({ right, bottom, width: Math.min(availW, MAX_W), maxHeight: availH, tip });
  }, []);

  const handleToggle = () => {
    setIsOpen((prev) => {
      if (!prev) recompute();
      return !prev;
    });
  };

  // Escape ends the search, then closes the panel; what is in the Canvas stays.
  const visible = isOpen && !!box;
  useEscape(visible, () => { if (sessionId && typedIn(sessionId)) setTyped(sessionId, ''); else close(); }, popoverRef);

  useEffect(() => {
    if (!isOpen) return;
    const on = () => recompute();
    window.addEventListener('resize', on);
    window.addEventListener('scroll', on, true);
    window.addEventListener(APP_ZOOM_EVENT, on);
    const around = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(on);
    for (let el = buttonRef.current?.parentElement; el; el = el.parentElement) around?.observe(el);
    return () => {
      around?.disconnect();
      window.removeEventListener('resize', on);
      window.removeEventListener('scroll', on, true);
      window.removeEventListener(APP_ZOOM_EVENT, on);
    };
  }, [isOpen, recompute]);

  return (
    <div className="relative">
      <button
        ref={buttonRef}
        type="button"
        aria-haspopup="dialog"
        aria-expanded={isOpen}
        aria-label={t('ui.TSCCPopoverButton.buttonLabel')}
        disabled={isDisabled}
        onClick={isDisabled ? undefined : handleToggle}
        className={`
          icon-btn
          transition-colors
          ${isDisabled
            ? 'text-[var(--color-text-muted)]/50 cursor-not-allowed'
            : isOpen
              ? 'text-[var(--color-primary)] bg-[var(--color-hover)] cursor-pointer'
              : 'text-[var(--color-text-muted)] hover:text-[var(--color-text)] hover:bg-[var(--color-hover)] cursor-pointer'
          }
        `}
      >
        <span className="material-symbols-outlined icon-sm">layers</span>
      </button>

      {isOpen && sessionId && createPortal(
        <div
          ref={popoverRef}
          role="dialog"
          hidden={!box}
          aria-label={t('ui.TSCCPopoverButton.panelLabel')}
          style={box ? { right: box.right, bottom: box.bottom, width: box.width, maxHeight: box.maxHeight, zIndex: 9999, '--sw-tip': `${box.tip}px` } as CSSProperties : undefined}
          className="sw-panel app-raised animate-tscc-panel"
          data-testid="sees-panel"
        >
          <SeesPanel key={sessionId} sessionId={sessionId} named={metadata} shown={shown} onRestart={onRestart} busy={busy} restartOff={restartOff} onClose={close} />
        </div>,
        document.body,
      )}
    </div>
  );
}
