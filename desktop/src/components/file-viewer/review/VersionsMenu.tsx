/**
 * VersionsMenu — "v7" in a file's bar: every version of the file, newest first, with who made
 * it, why and when. Choosing one shows it in the file's place (VersionView). Not there for a
 * file without versions, nor where there is no chat.
 *
 * @exports VersionsMenu, useVersionWords, versionWhen
 */
/* eslint-disable react-refresh/only-export-components */
import { useCallback, useContext, useEffect, useRef, useState, type KeyboardEvent } from 'react';
import { flushSync } from 'react-dom';
import clsx from 'clsx';
import { useTranslation } from 'react-i18next';
import { useEscape, useLayerFocus } from '../../../hooks/useLayer';
import type { FileVersion } from '../../../services/canvasVersions';
import { menuItems, moveInMenu } from '../../../utils/menuKeys';
import { BarPopover, useCloseOutside } from '../barMenu';
import { CanvasShown } from '../CanvasBeside';
import { useReview } from './fileReview';

/** Why a version was made, in the reader's words. */
export function useVersionWords(): (v: FileVersion) => string {
  const { t } = useTranslation();
  return ({ why }) => {
    switch (why.kind) {
      case 'created': return t('ui.CanvasReview.whyCreated');
      case 'comments': return t('ui.CanvasReview.whyComments', { count: why.count ?? 1 });
      case 'edit': return (why.count ?? 1) > 1 ? t('ui.CanvasReview.whyEdits', { count: why.count }) : t('ui.CanvasReview.whyEdit');
      case 'restore': return t('ui.CanvasReview.whyRestore', { n: why.n });
      default: return t('ui.CanvasReview.whyTurn');
    }
  };
}

/** The time of today, else the day and the time. */
export function versionWhen(iso: string, lang: string, now = new Date()): string {
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return '';
  const time = { hour: '2-digit', minute: '2-digit' } as const;
  return at.toDateString() === now.toDateString() ? at.toLocaleTimeString(lang, time)
    : at.toLocaleString(lang, { month: 'short', day: 'numeric', ...time });
}

export function VersionsMenu() {
  const { t, i18n } = useTranslation();
  const words = useVersionWords();
  const review = useReview();
  const shown = useContext(CanvasShown);
  const [wanted, setWanted] = useState(false);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const boxRef = useRef<HTMLDivElement>(null);
  const versions = review?.file?.versions ?? [];
  const open = wanted && shown && versions.length > 0;
  const close = useCallback(() => setWanted(false), []);
  useEffect(() => { if (!shown) close(); }, [shown, close]);
  useLayerFocus(open, boxRef, { first: true, trap: false, fallback: () => buttonRef.current });
  useEscape(open, close, boxRef);
  useCloseOutside(open, close, boxRef, buttonRef);
  // The way back to the newest, or a restore, takes away the button that was pressed.
  const focusMenu = review?.focusMenu;
  useEffect(() => {
    if (!focusMenu?.current || !buttonRef.current) return;
    focusMenu.current = false;
    if (!document.activeElement || document.activeElement === document.body) buttonRef.current.focus({ preventScroll: true });
  });
  if (!review || !versions.length) return null;

  const at = review.seeing ?? versions[0];
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === 'Tab') { e.preventDefault(); close(); return; }
    moveInMenu(e, menuItems(boxRef.current));
  };
  return (
    <>
      <button
        ref={buttonRef}
        type="button"
        className={clsx('canvas-bar-btn', open && 'editor-view-on')}
        // WebKit gives a clicked button no focus, and the menu gives it back to what had it
        onClick={() => { buttonRef.current?.focus({ preventScroll: true }); setWanted(!open); }}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={t('ui.CanvasReview.versionsOf', { n: at.n })}
        title={t('ui.CanvasReview.versions')}
        data-testid="versions"
      >
        <span className="tabular-nums">{t('ui.CanvasReview.version', { n: at.n })}</span>
        <span className="material-symbols-outlined icon-xs" aria-hidden="true">expand_more</span>
      </button>
      {/* always there: a status is read out only when its text changes under it */}
      <span role="status" className="sr-only">{review.seeing ? t('ui.CanvasReview.lookingAt', { n: review.seeing.n }) : ''}</span>
      {open && (
        <BarPopover boxRef={boxRef} buttonRef={buttonRef} menu label={t('ui.CanvasReview.versions')} onKeyDown={onKeyDown} testId="versions-menu">
          {versions.map((v) => (
            <button
              key={v.id}
              type="button"
              role="menuitem"
              tabIndex={-1}
              aria-current={v.id === at.id || undefined}
              onClick={() => { flushSync(close); review.see(v.id === versions[0].id ? null : v); }}
              className={clsx('flex w-full min-w-0 items-baseline gap-2 rounded-md px-2.5 py-1.5 text-left text-small text-[var(--color-text)] outline-none hover:bg-[var(--color-hover)] focus:bg-[var(--color-hover)]',
                v.id === at.id && 'font-semibold')}
              data-testid="version-row"
            >
              <span className="w-7 shrink-0 tabular-nums text-[var(--color-text-muted)]">{t('ui.CanvasReview.version', { n: v.n })}</span>
              <span className="min-w-0 flex-1">
                <span className={v.by === 'person' ? 'text-[var(--line-person)]' : undefined}>{t(v.by === 'person' ? 'ui.CanvasReview.byYou' : 'ui.CanvasReview.bySwarm')}</span>
                {' '}{words(v)}
              </span>
              <time dateTime={v.at} className="shrink-0 text-meta font-normal tabular-nums text-[var(--color-text-muted)]">{versionWhen(v.at, i18n.language)}</time>
            </button>
          ))}
        </BarPopover>
      )}
    </>
  );
}
