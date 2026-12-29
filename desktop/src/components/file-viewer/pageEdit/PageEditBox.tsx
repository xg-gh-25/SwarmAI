/**
 * PageEditBox — the app's own box over words of a framed page: the words as the file has them,
 * typed here and never in the page (usePageEdit decides what becomes of them).
 *
 * Enter saves, and so does leaving the box: a press elsewhere, Tab. Escape gives up. The page
 * cannot do either: what is over it while the box is open takes the presses (usePageEdit's
 * `cover`), so the focus goes into the page only when a script of it takes it, and then it
 * comes back here. A box the page's word opened takes no key until none came for a moment:
 * what is being typed into the page at that time was not meant for the file.
 *
 * @exports PageEditBox
 */
import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import { useEscape } from '../../../hooks/useLayer';
import { SETTLE_MS } from '../../../hooks/usePressGuard';
import { placedStyle, usePopoverPlacement, type PopoverTarget } from '../../common/CommentPopover';

export interface PageEditBoxProps {
  /** What it covers, layout CSS px, and how wide that is. */
  getTarget: () => (PopoverTarget & { width: number }) | null;
  text: string;
  select: [number, number];
  /** The words have lines of their own: Shift+Enter makes one. */
  lines: boolean;
  /** A message of the page opened it, not a press in the app. */
  byPage: boolean;
  /** Being saved: it waits as it is. */
  busy: boolean;
  /** A question about it is open. */
  away: boolean;
  inputRef: RefObject<HTMLTextAreaElement | null>;
  /** False once it is closed, also before it is gone from the page: the focus is not its any more. */
  isOpen: () => boolean;
  onTyped: (text: string) => void;
  /** Save and close. `key`: the focus goes back to the page. */
  onLeave: (by: 'key' | 'blur') => void;
  onGiveUp: () => void;
  /** Say it to Swarm instead; offered until something is typed. */
  onComment: () => void;
}

export function PageEditBox({ getTarget, text: shown, select, lines, byPage, busy, away, inputRef, isOpen, onTyped, onLeave, onGiveUp, onComment }: PageEditBoxProps) {
  const { t } = useTranslation();
  const [text, setText] = useState(shown);
  const [ready, setReady] = useState(!byPage);
  const boxRef = useRef<HTMLDivElement>(null);
  const placement = usePopoverPlacement(boxRef, getTarget);
  const placed = placement !== null;
  const width = getTarget()?.width ?? 0;
  useEscape(!away, onGiveUp, boxRef);

  // from the last key on: who is still typing did not mean this box
  const [early, setEarly] = useState(0);
  useEffect(() => {
    if (ready) return undefined;
    const timer = setTimeout(() => setReady(true), SETTLE_MS);
    return () => clearTimeout(timer);
  }, [ready, early]);

  // hidden until it is placed, and a hidden element takes no focus
  useEffect(() => {
    const el = inputRef.current;
    if (!el || !placed) return;
    el.focus({ preventScroll: true });
    el.setSelectionRange(select[0], select[1]);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, when it is there
  }, [placed]);

  useLayoutEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = 'auto';
    if (el.scrollHeight) el.style.height = `${el.scrollHeight + 2}px`;
  }, [text, inputRef, width]);

  const latest = useRef({ onLeave, away });
  latest.current = { onLeave, away };
  useEffect(() => {
    // also when the focus is elsewhere already, after a save that did not go through
    const onDown = (e: MouseEvent) => {
      if (!latest.current.away && !boxRef.current?.contains(e.target as Node)) latest.current.onLeave('blur');
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, []);
  const onBlur = (e: React.FocusEvent) => {
    // still the focused element: the person went to another window
    if (document.activeElement === e.target) return;
    setTimeout(() => {
      const el = inputRef.current;
      const at = document.activeElement;
      if (!el || !isOpen() || latest.current.away || boxRef.current?.contains(at)) return;
      if (at?.tagName === 'IFRAME') {
        // keys may have gone into the page meanwhile, unseen here: the wait begins again
        setEarly((n) => n + 1);
        el.focus({ preventScroll: true });
      } else latest.current.onLeave('blur');
    }, 0);
  };

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (!ready) setEarly((n) => n + 1);
    // a key that ends an input-method composition is the input method's (WebKit: only the code says so)
    if (e.nativeEvent.isComposing || e.keyCode === 229) { e.stopPropagation(); return; }
    // to the box's own Comment, while it is there
    if (e.key === 'Tab' && !e.shiftKey && ready && text === shown && e.target === inputRef.current) { e.stopPropagation(); return; }
    const enter = e.key === 'Enter' && e.target === inputRef.current;
    const save = (enter && !(lines && e.shiftKey)) || e.key === 'Tab' || ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's');
    if (e.key === 'Escape') return;                     // useEscape's
    e.stopPropagation();
    if (!save) return;
    e.preventDefault();
    // held down: it is still the press that opened the box
    if (ready && !(enter && e.repeat)) onLeave('key');
  };

  return createPortal(
    <div
      ref={boxRef}
      className={`fixed z-[1000] flex flex-col gap-1 rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] p-1.5 shadow-2xl ${away ? 'invisible' : ''}`}
      style={{ ...placedStyle(placement), width, minWidth: 'min(26rem, calc(100 * var(--app-vw) - 16px))', maxWidth: 'calc(100 * var(--app-vw) - 16px)' }}
      onKeyDown={onKeyDown}
      onBlur={onBlur}
      data-testid="page-edit"
    >
      <textarea
        ref={inputRef}
        value={text}
        rows={1}
        readOnly={!ready || busy}
        onChange={(e) => { setText(e.target.value); onTyped(e.target.value); }}
        aria-label={t('ui.PageEdit.boxLabel')}
        aria-describedby="page-edit-hint"
        spellCheck={false}
        autoCapitalize="off"
        autoCorrect="off"
        className="block max-h-[calc(45*var(--app-vh))] w-full resize-none overflow-y-auto rounded-md border border-[var(--color-text-muted)] bg-[var(--color-input-bg)] px-2 py-1 text-[1rem] leading-[1.6] text-[var(--color-text)] outline-none [overflow-wrap:anywhere]"
        data-testid="page-edit-input"
      />
      <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
        <span id="page-edit-hint" className="min-w-0 px-1 text-[11.5px] text-[var(--color-text-muted)]">{t(lines ? 'ui.PageEdit.boxHintLines' : 'ui.PageEdit.boxHint')}</span>
        {text === shown && (
          <button type="button" className="btn-sm btn-ghost ml-auto" onMouseDown={(e) => e.preventDefault()} onClick={() => { if (ready) onComment(); }} data-testid="page-edit-comment">
            <span className="material-symbols-outlined icon-xs" aria-hidden="true">comment</span>
            {t('ui.FileEditorCore.comment')}
          </button>
        )}
      </div>
    </div>,
    document.body,
  );
}
