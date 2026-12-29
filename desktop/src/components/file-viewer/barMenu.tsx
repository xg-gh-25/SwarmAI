/**
 * barMenu — the frame of a menu opened from a file's bar (SendOut, the versions menu), and what
 * closes it: a press elsewhere, in a framed page too. The focus, Escape and the arrow keys are
 * the caller's (hooks/useLayer, utils/menuKeys).
 *
 * @exports BarPopover, useCloseOutside
 */
/* eslint-disable react-refresh/only-export-components */
import { useCallback, useEffect, type KeyboardEvent, type ReactNode, type RefObject } from 'react';
import { createPortal, flushSync } from 'react-dom';
import { rectToCssScale } from '../../utils/layoutViewport';
import { placedStyle, usePopoverPlacement, type PopoverTarget } from '../common/CommentPopover';

/** The frame, placed above the button. It takes no part in the focus or Escape: those need
 *  to outlive it (they give the focus back once it is gone). */
export function BarPopover({ boxRef, buttonRef, menu, label, noteId, testId, onKeyDown, children }: {
  boxRef: RefObject<HTMLDivElement | null>; buttonRef: RefObject<HTMLButtonElement | null>;
  menu: boolean; label: string; noteId?: string; testId: string; onKeyDown: (e: KeyboardEvent) => void; children: ReactNode;
}) {
  const getTarget = useCallback((): PopoverTarget | null => {
    const r = buttonRef.current?.getBoundingClientRect();
    const s = rectToCssScale();
    return r ? { top: r.top * s, bottom: r.bottom * s, left: r.left * s, prefer: 'above' } : null;
  }, [buttonRef]);
  const placement = usePopoverPlacement(boxRef, getTarget);
  return createPortal(
    <div
      ref={boxRef}
      tabIndex={-1}
      role={menu ? 'menu' : 'dialog'}
      aria-label={label}
      aria-describedby={noteId}
      onKeyDown={onKeyDown}
      className="fixed z-[1000] w-72 max-w-[calc(100*var(--app-vw)-16px)] rounded-xl border border-[var(--color-border)] bg-[var(--color-card)] p-1 shadow-2xl outline-none"
      // transparent, not hidden, until it is placed: a hidden element takes no focus
      style={placement ? placedStyle(placement) : { top: 0, left: 0, opacity: 0 }}
      data-testid={testId}
    >
      {children}
    </div>,
    document.body,
  );
}

export function useCloseOutside(open: boolean, close: () => void, boxRef: RefObject<HTMLElement | null>, buttonRef: RefObject<HTMLElement | null>) {
  useEffect(() => {
    if (!open) return undefined;
    const onDown = (e: MouseEvent) => {
      const at = e.target as Node;
      if (!boxRef.current?.contains(at) && !buttonRef.current?.contains(at)) close();
    };
    // a click in a framed page reaches this window only as the frame taking the focus
    const onBlur = () => {
      const page = document.activeElement;
      if (!(page instanceof HTMLIFrameElement)) return;
      flushSync(close);
      page.focus(); // where the person clicked, not back on the button
    };
    // in the capture phase: the editor keeps its clicks from reaching the document
    document.addEventListener('mousedown', onDown, true);
    window.addEventListener('blur', onBlur);
    return () => {
      document.removeEventListener('mousedown', onDown, true);
      window.removeEventListener('blur', onBlur);
    };
  }, [open, close, boxRef, buttonRef]);
}
