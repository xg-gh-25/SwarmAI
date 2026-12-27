/**
 * ChangeParts — what the marks of a change look like (their places come from rehypeChanges in
 * the preview, from the line diff in the line view), and the bar's controls to step through
 * them.
 *
 * @exports ChangesContext, CHANGE_COMPONENTS, TakeBackButton, ChangesStep, and the type
 */
/* eslint-disable react-refresh/only-export-components */
import { createContext, useContext, useLayoutEffect, useRef, type ComponentType, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { BarButton } from '../../file-viewer/ViewerBar';
import { CHANGE, CHANGE_TAG, GONE_TAG, NEW_TAG, WHAT } from './rehypeChanges';
import type { Changes } from './textChanges';

export interface ChangesView {
  of: Changes;
  /** The one that was stepped to; -1: none yet. */
  at: number;
  /** Take the k-th back; none where the file cannot be written now. */
  takeBack?: (k: number) => void;
}
export const ChangesContext = createContext<ChangesView | null>(null);

export function TakeBackButton({ k, onTakeBack }: { k: number; onTakeBack: (k: number) => void }) {
  const { t } = useTranslation();
  return (
    <button
      type="button"
      className="md-take-back"
      // the preview reads its clicks as selections, a line of the line view as a comment
      onMouseUp={(e) => e.stopPropagation()}
      onDoubleClick={(e) => e.stopPropagation()}
      onClick={(e) => { e.stopPropagation(); onTakeBack(k); }}
      aria-label={t('ui.CanvasReview.takeBackN', { n: k + 1 })}
      title={t('ui.CanvasReview.takeBackTitle')}
      data-testid="take-back"
    >
      <span className="material-symbols-outlined icon-xs" aria-hidden="true">undo</span>
      {t('ui.CanvasReview.takeBack')}
    </button>
  );
}

interface Props { [CHANGE]?: number | string; [WHAT]?: string; 'data-whole'?: string; 'data-block'?: string; children?: ReactNode }

function ChangeFrame(props: Props) {
  const { t } = useTranslation();
  const view = useContext(ChangesContext);
  const k = Number(props[CHANGE]);
  return (
    <div className="md-change" role="group" aria-label={t('ui.CanvasReview.changeN', { n: k + 1 })} {...{ [CHANGE]: k, [WHAT]: props[WHAT] }} data-whole={props['data-whole']}
      data-current={view?.at === k || undefined} data-testid="change">
      {props.children}
      {view?.takeBack && <div className="md-change-end"><TakeBackButton k={k} onTakeBack={view.takeBack} /></div>}
    </div>
  );
}
const New = (props: Props) => <ins className="md-new" data-block={props['data-block']}>{props.children}</ins>;
const Gone = (props: Props) => <del className="md-gone" data-gone="" data-block={props['data-block']}>{props.children}</del>;

/** For the elements rehypeChanges makes. */
// eslint-disable-next-line @typescript-eslint/no-explicit-any -- react-markdown's component props
export const CHANGE_COMPONENTS: Record<string, ComponentType<any>> = {
  [CHANGE_TAG]: ChangeFrame, [NEW_TAG]: New, [GONE_TAG]: Gone,
};

/** On the control that shows the changes: it takes the focus when they are closed. */
export const SHOWS_CHANGES = { 'data-shows-changes': '' };

/** Back, on, which one of how many, and the end of it. */
export function ChangesStep({ at, count, onStep, onClose }: { at: number; count: number; onStep: (by: 1 | -1) => void; onClose: () => void }) {
  const { t } = useTranslation();
  const ref = useRef<HTMLSpanElement>(null);
  // it goes away with the button that has the focus: the keys stay in the bar
  useLayoutEffect(() => {
    const mine = ref.current;
    return () => {
      if (mine?.contains(document.activeElement)) mine.closest('[role="toolbar"]')?.querySelector<HTMLElement>('[data-shows-changes]')?.focus({ preventScroll: true });
    };
  }, []);
  return (
    <span ref={ref} role="group" aria-label={t('ui.CanvasReview.changes')} className="inline-flex items-center gap-px" data-testid="changes-step">
      <BarButton icon="keyboard_arrow_up" title={t('ui.CanvasReview.previousChange')} onClick={() => onStep(-1)} disabled={!count} testId="change-prev" />
      <span className="canvas-bar-num" aria-hidden="true" data-testid="change-at">{`${at + 1} / ${count}`}</span>
      <span className="sr-only" role="status">{t('ui.CanvasReview.changeOf', { n: at + 1, count })}</span>
      <BarButton icon="keyboard_arrow_down" title={t('ui.CanvasReview.nextChange')} onClick={() => onStep(1)} disabled={!count} testId="change-next" />
      <BarButton icon="close" title={t('ui.CanvasReview.closeChanges')} onClick={onClose} testId="changes-close" />
    </span>
  );
}
