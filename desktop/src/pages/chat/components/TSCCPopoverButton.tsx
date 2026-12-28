/**
 * The ``layers`` button of the ChatInput bottom row and the panel it opens: "What Swarm sees
 * in this chat" (components/sees; docs/design/2026-12-29-what-swarm-sees.md). This file owns
 * where the panel stands and when it goes; what is in it is ``SeesPanel``'s.
 *
 * PANEL GEOMETRY (the reason this is not a plain popover):
 *   The panel is ANCHORED at its bottom-right corner to the button and grows toward the
 *   TOP-LEFT, flying out with a scale+fade animation whose transform-origin is bottom-right.
 *   It is bounded to a SAFE region so it can never overlap the chrome or leave the window:
 *     - left  edge ≥ LEFT_NAV (160px) + margin  → never covers the left nav
 *     - top   edge ≥ CHAT_TOP (74px)  + margin  → never covers the chat tab bar
 *     - right/bottom clamped inside the window   → never overflows the app window
 *   It is as wide as that region allows, up to MAX_W, and as high as its content, up to the
 *   region: past that it scrolls INSIDE. Recomputed on open + scroll + resize, and when
 *   anything around the button changes size (the Canvas beside the chat moves the button
 *   after the window's own resize event).
 *
 * Rendered via ``createPortal`` to ``document.body`` to escape overflow-hidden
 * ancestors. Dismissal: click-outside, Escape (the reader over it goes first), its own close
 * button, tab-switch (sessionId change).
 */

import { useState, useRef, useEffect, useCallback } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import type { SystemPromptMetadata } from '../../../types';
import { SeesPanel } from '../../../components/sees/SeesPanel';
import { useEscape } from '../../../hooks/useLayer';

export interface TSCCPopoverButtonProps {
  sessionId: string | null;
  metadata: SystemPromptMetadata | null;
  /** What the ring beside this button says (the conversation and its tools counted too). */
  ringPct?: number | null;
  /** The refresh beside the ring: restarts the chat with a summary. */
  onRestart?: () => void;
  /** Swarm is answering, so the chat cannot be restarted now. */
  busy?: boolean;
  /** It cannot be restarted now for another reason (no connection, a restart going on). */
  restartOff?: boolean;
}

// Safe-bound constants: LayoutContext's LEFT_SIDEBAR_WIDTH (160), and the chat's top
// edge = TopBar (28px) + sheet inset (6px) + ChatHeader (40px). Kept as local consts;
// if the layout changes, update here.
const LEFT_NAV_RIGHT = 160;
const CHAT_TOP = 74;
const MARGIN = 12; // breathing room from each chrome edge
/** Wide enough for its rows of three files and four tiles; no wider on a large screen. */
const MAX_W = 880;
// Below this the panel is not usable at all. Under the floor we close rather than render a
// sliver (or keep a stale oversized box that would overlap the chrome).
const FLOOR = 120;

interface PanelBox {
  right: number; // px from viewport right edge
  bottom: number; // px from viewport bottom edge
  width: number;
  maxHeight: number;
}

export function TSCCPopoverButton({ sessionId, metadata, ringPct, onRestart, busy, restartOff }: TSCCPopoverButtonProps) {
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

  // Closed by the person: the focus goes back to the button. (Not when a press elsewhere
  // closed it: that press has already said where the focus goes.)
  const close = useCallback(() => {
    setIsOpen(false);
    buttonRef.current?.focus();
  }, []);

  // Click-outside + Escape dismissal — listeners only while open.
  useEffect(() => {
    if (!isOpen) return;
    const handleMouseDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (
        popoverRef.current?.contains(target) ||
        buttonRef.current?.contains(target) ||
        // the reader is over the panel, not outside it
        (target instanceof Element && target.closest('[data-sees-reader]'))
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
  // Escape closes the panel; the reader opened from it is a layer above it and takes
  // Escape first.
  useEscape(isOpen, close, popoverRef);

  // Compute the safe box: anchored bottom-right to the button, grown toward
  // top-left, clamped so it never crosses the nav / tab bar / window edges.
  const [box, setBox] = useState<PanelBox | null>(null);

  const recompute = useCallback(() => {
    const btn = buttonRef.current;
    if (!btn) return;
    const rect = btn.getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;

    // Anchor: bottom-right corner sits just above the button's top edge,
    // right-aligned to the button's right edge.
    const right = Math.max(MARGIN, vw - rect.right);
    const bottom = Math.max(MARGIN, vh - rect.top + 8);

    // Available space growing up-and-left from that anchor, respecting chrome.
    const availW = vw - right - (LEFT_NAV_RIGHT + MARGIN);
    const availH = vh - bottom - (CHAT_TOP + MARGIN);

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
    //     overlaps the left-nav and tab-bar, contradicting the guarantee below
    //     (review run_abab234c, LOW #12). Clear the box instead: the `&& box`
    //     render gate closes the panel until the window can hold it, so nothing
    //     overlaps and no 0px-sized dialog is left focusable to a screen reader.
    if (!Number.isFinite(availW) || !Number.isFinite(availH)
        || availW < FLOOR || availH < FLOOR) {
      setBox(null);
      return;
    }

    setBox({ right, bottom, width: Math.min(availW, MAX_W), maxHeight: availH });
  }, []);

  const handleToggle = () => {
    setIsOpen((prev) => {
      if (!prev) recompute();
      return !prev;
    });
  };

  const shown = isOpen && !!box;
  useEffect(() => { if (shown) popoverRef.current?.focus(); }, [shown]);

  useEffect(() => {
    if (!isOpen) return;
    const on = () => recompute();
    window.addEventListener('resize', on);
    window.addEventListener('scroll', on, true);
    const around = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(on);
    for (let el = buttonRef.current?.parentElement; el; el = el.parentElement) around?.observe(el);
    return () => {
      around?.disconnect();
      window.removeEventListener('resize', on);
      window.removeEventListener('scroll', on, true);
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

      {isOpen && sessionId && box && createPortal(
        <div
          ref={popoverRef}
          role="dialog"
          tabIndex={-1}
          aria-label={t('ui.TSCCPopoverButton.panelLabel')}
          style={{ right: box.right, bottom: box.bottom, width: box.width, maxHeight: box.maxHeight, zIndex: 9999 }}
          className="sw-panel app-raised animate-tscc-panel"
          data-testid="sees-panel"
        >
          <SeesPanel key={sessionId} sessionId={sessionId} named={metadata} ringPct={ringPct} onRestart={onRestart} busy={busy} restartOff={restartOff} onClose={close} />
        </div>,
        document.body,
      )}
    </div>
  );
}
