/**
 * PreviewOutline — the headings of a Markdown preview, in a list over the file's bar
 * (docs/design/2026-12-27-canvas-review-in-place.md §8). One goes there with a click or Enter.
 *
 * - The headings are the blocks the preview marked as such from the parsed document
 *   (blockEdit/markdownBlocks), levels 1 to 4: a `#` in a code block is none, and two headings
 *   of one text are two places. Under three there is no button.
 * - The one being read is marked and followed while the preview scrolls, once per frame, and
 *   only while the list is open; the row the keys go on from moves with it.
 * - The list has the focus: ↑/↓, Page Up/Down, Home and End move, Enter goes, Escape and Tab give the focus
 *   back to the button. It closes when the focus goes elsewhere.
 *
 * @exports PreviewOutline, OUTLINE_FROM
 */
import { useCallback, useEffect, useId, useRef, useState, type KeyboardEvent, type RefObject } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import clsx from 'clsx';
import { useEscape } from '../../../hooks/useLayer';
import { rectToCssScale } from '../../../utils/layoutViewport';
import { KIND } from '../blockEdit/markdownBlocks';
import { FLOATS } from '../blockEdit/useBlockEdit';
import { placedStyle, usePopoverPlacement, type PopoverTarget } from '../CommentPopover';
import { readShown } from './previewText';

/** A document with fewer headings is seen at a glance. */
export const OUTLINE_FROM = 3;
const HEADINGS = [1, 2, 3, 4].map((n) => `[${KIND}="h${n}"]`).join();
/** Where a heading stands after a jump: this far under the preview's top edge. */
const UNDER_TOP = 8;
/** Rows a Page key goes. */
const PAGE = 10;

interface Heading { el: HTMLElement; level: number; name: string }

function readHeadings(view: HTMLElement | null): Heading[] {
  return [...(view?.querySelectorAll<HTMLElement>(HEADINGS) ?? [])].flatMap((el) => {
    const name = readShown(el).text.replace(/[\s\u0000]+/g, ' ').trim(); // eslint-disable-line no-control-regex -- the cut between blocks
    return name ? [{ el, level: Number(el.getAttribute(KIND)!.slice(1)), name }] : [];
  });
}

/** The heading whose part is at the top of the view, -1 above the first one. The two ends of the
 *  document cannot be scrolled to that line: there it is the first or the last heading in view. */
function readingAt(view: HTMLElement, headings: Heading[], under: number): number {
  const frame = view.getBoundingClientRect();
  const sc = rectToCssScale();
  const left = view.scrollHeight - view.clientHeight - view.scrollTop;
  const line = view.scrollTop <= 1 ? 0 : left <= 1 ? view.clientHeight - FLOATS : under + 2 * UNDER_TOP;
  const top = frame.top + line / sc;
  let low = 0;
  let high = headings.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    if (headings[mid].el.getBoundingClientRect().top <= top) low = mid + 1;
    else high = mid;
  }
  if (view.scrollTop <= 1 && !low && headings[0].el.getBoundingClientRect().top < frame.bottom - FLOATS / sc) return 0;
  return low - 1;
}

export function PreviewOutline({ on, busy, under = UNDER_TOP, text, viewRef, className }: {
  /** The file's Markdown preview is what is on screen. */
  on: boolean;
  /** A block is being edited in place: the list stays closed. */
  busy: boolean;
  /** A heading that was gone to stands this far down: more when something lies over the top. */
  under?: number;
  /** The text the preview draws. */
  text: string;
  /** The preview's scroll box. */
  viewRef: RefObject<HTMLDivElement | null>;
  className?: string;
}) {
  const { t } = useTranslation();
  const [headings, setHeadings] = useState<Heading[]>([]);
  const [wanted, setWanted] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  // The headings jumped to near the end of a document cannot reach the top: where the last jump
  // went, and the scroll place it gave.
  const went = useRef<{ el: HTMLElement; scrollTop: number } | null>(null);
  // After the paint: set in a layout effect, this would run the editor's own mount effects
  // before the person sees it (FileEditorCore.mountEdit.test).
  useEffect(() => { if (on) setHeadings(readHeadings(viewRef.current)); }, [on, text, viewRef]);
  const available = on && headings.length >= OUTLINE_FROM;
  const open = wanted && available && !busy;
  useEffect(() => { if (!open) setWanted(false); }, [open]);

  const reading = useCallback(() => {
    const view = viewRef.current;
    if (!view) return -1;
    const last = went.current;
    if (last && Math.abs(view.scrollTop - last.scrollTop) <= 1) {
      const at = headings.findIndex((h) => h.el === last.el);
      if (at >= 0) return at;
    }
    return readingAt(view, headings, under);
  }, [headings, under, viewRef]);

  const close = useCallback((focus: HTMLElement | null) => {
    setWanted(false);
    focus?.focus({ preventScroll: true });
  }, []);
  const go = (h: Heading) => {
    const view = viewRef.current;
    if (view) {
      view.scrollTop += (h.el.getBoundingClientRect().top - view.getBoundingClientRect().top) * rectToCssScale() - under;
      went.current = { el: h.el, scrollTop: view.scrollTop };
    }
    // reading goes on there by the keyboard too; a read-only preview's blocks take no focus
    close(h.el.hasAttribute('tabindex') ? h.el : button.current);
  };

  if (!available) return null;
  const label = t('ui.PreviewOutline.open');
  return (
    <>
      <button
        ref={button}
        type="button"
        disabled={busy}
        // the list keeps the focus, so this click closes it instead of opening it again
        onMouseDown={(e) => { if (open) e.preventDefault(); }}
        onClick={() => (open ? close(button.current) : setWanted(true))}
        className={clsx(className, open ? 'editor-view-on' : 'text-[var(--color-text-muted)] hover:text-[var(--color-text)] hover:bg-[var(--color-hover)]', 'transition-colors')}
        title={label}
        aria-label={label}
        aria-haspopup="listbox"
        aria-expanded={open}
        data-testid="preview-outline-button"
      >
        <span className="material-symbols-outlined icon-sm" aria-hidden="true">toc</span>
      </button>
      {open && <OutlineList headings={headings} reading={reading} viewRef={viewRef} button={button} onGo={go} onClose={close} />}
    </>
  );
}

function OutlineList({ headings, reading, viewRef, button, onGo, onClose }: {
  headings: Heading[];
  reading: () => number;
  viewRef: RefObject<HTMLDivElement | null>;
  button: RefObject<HTMLButtonElement | null>;
  onGo: (h: Heading) => void;
  onClose: (focus: HTMLElement | null) => void;
}) {
  const { t } = useTranslation();
  const uid = useId();
  const card = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const [current, setCurrent] = useState(reading);
  // the row the person moved to; until then, and again once they scroll on, the one being read
  const [picked, setPicked] = useState<number | null>(null);
  useEffect(() => setPicked(null), [current]);
  const active = Math.min(picked ?? Math.max(0, current), headings.length - 1);
  const top = Math.min(...headings.map((h) => h.level));
  useEscape(true, () => onClose(button.current), list);

  const getTarget = useCallback((): PopoverTarget | null => {
    const r = button.current?.getBoundingClientRect();
    const s = rectToCssScale();
    return r ? { top: r.top * s, bottom: r.bottom * s, left: r.left * s, prefer: 'above' } : null;
  }, [button]);
  const placement = usePopoverPlacement(card, getTarget);
  const placed = placement !== null;
  // once it is placed: what is hidden takes no focus
  useEffect(() => { if (placed) list.current?.focus({ preventScroll: true }); }, [placed]);
  useEffect(() => {
    if (placed) list.current?.querySelector('[aria-selected="true"]')?.scrollIntoView?.({ block: 'nearest' });
  }, [placed, active]);

  useEffect(() => {
    const view = viewRef.current;
    if (!view) return undefined;
    let frame = 0;
    const onScroll = () => { frame ||= requestAnimationFrame(() => { frame = 0; setCurrent(reading()); }); };
    setCurrent(reading());
    view.addEventListener('scroll', onScroll, { passive: true });
    return () => { view.removeEventListener('scroll', onScroll); cancelAnimationFrame(frame); };
  }, [reading, viewRef]);

  const onKeyDown = (e: KeyboardEvent) => {
    const to = { ArrowDown: active + 1, ArrowUp: active - 1, PageDown: active + PAGE, PageUp: active - PAGE, Home: 0, End: headings.length - 1 }[e.key];
    if (to !== undefined) setPicked(Math.max(0, Math.min(headings.length - 1, to)));
    else if (e.key === 'Enter' && !e.repeat) onGo(headings[active]);
    else if (e.key === 'Tab') onClose(button.current);
    else if (e.key !== ' ') return; // a space would scroll the list away from its row
    e.preventDefault();
  };

  return createPortal(
    <div
      ref={card}
      className="fixed z-[1000] w-[22rem] max-w-[calc(100vw-16px)] rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] shadow-lg"
      style={placedStyle(placement)}
    >
    <div
      ref={list}
      role="listbox"
      tabIndex={-1}
      aria-label={t('ui.PreviewOutline.list')}
      aria-activedescendant={`${uid}-${active}`}
      onKeyDown={onKeyDown}
      // still the focused element: the person went to another window
      onBlur={() => { if (document.activeElement !== list.current) onClose(null); }}
      // not over the whole document: it is read beside the list
      className="max-h-[min(26rem,50vh)] overflow-y-auto p-1 text-small outline-none"
      data-testid="preview-outline"
    >
      {headings.map((h, i) => (
        <div
          key={i}
          id={`${uid}-${i}`}
          role="option"
          aria-selected={i === active}
          aria-current={i === current ? 'location' : undefined}
          title={h.name}
          aria-label={t('ui.PreviewOutline.row', { name: h.name, level: h.level })}
          // not when the list moved under a pointer that rests (the arrow keys scroll it)
          onMouseMove={(e) => { if (e.movementX || e.movementY) setPicked(i); }}
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => onGo(h)}
          style={{ paddingLeft: 8 + (h.level - top) * 14 }}
          className={clsx('flex cursor-pointer items-center gap-2 rounded-md py-1 pr-2',
            i === active && 'canvas-row-sel',
            i === current ? 'font-semibold text-[var(--color-text)]' : 'text-[var(--color-text-secondary)]')}
          data-testid="preview-outline-row"
        >
          <span className="min-w-0 flex-1 truncate">{h.name}</span>
          {i === current && <span className="shrink-0 text-meta font-normal text-[var(--color-text-muted)]">{t('ui.PreviewOutline.here')}</span>}
        </div>
      ))}
    </div>
    </div>,
    document.body,
  );
}
