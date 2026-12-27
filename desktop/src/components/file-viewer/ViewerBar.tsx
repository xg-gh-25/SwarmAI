/**
 * ViewerBar — the one bar at the bottom of a file in the Canvas, the same for every type
 * (docs/design/2026-12-27-canvas-review-in-place.md §2).
 *
 * `ViewerBarHost` lays a renderer out above the bar and puts what every file has there
 * (refresh, send out). A renderer adds its own controls (zoom, pages, source) with
 * `BarControls`, wherever it is in its tree. The Markdown / text editor draws the same bar
 * itself (FileEditorCore), with the same classes: `.canvas-bar` in index.css also says what
 * a narrow bar drops (labels) and that it then wraps.
 *
 * @exports ViewerBarHost, BarControls, BarButton
 */
import { createContext, useContext, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import clsx from 'clsx';
import { useTranslation } from 'react-i18next';

const Slot = createContext<HTMLElement | null>(null);

export function ViewerBarHost({ common, comments, info, children }: {
  /** Controls every file has; none on a page that only looks at it. */
  common?: ReactNode;
  /** The chat's comments that are not sent yet, at the right. */
  comments?: ReactNode;
  /** A few words about the file ("1920 × 1080 · 340 KB"). */
  info?: string;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  return (
    <div className="flex h-full flex-col">
      <div className="min-h-0 flex-1 overflow-hidden"><Slot.Provider value={slot}>{children}</Slot.Provider></div>
      <div className="canvas-bar editor-float-ink shrink-0" data-testid="viewer-bar">
        <div className="canvas-bar-row px-2.5 py-2">
          <div className="editor-float-group" role="toolbar" aria-label={t('ui.FileEditorCore.fileViewAndActions')}>
            {/* `:empty` hides the rule after it when the type has no controls of its own */}
            <span ref={setSlot} className="canvas-bar-slot" />
            {common && <BarRule />}
            {common}
            {info && <span className="canvas-bar-info" data-testid="viewer-bar-info">{info}</span>}
          </div>
          <span className="canvas-bar-space" />
          {comments}
        </div>
      </div>
    </div>
  );
}

/** A renderer's own controls, in the bar. */
export function BarControls({ children }: { children: ReactNode }) {
  const slot = useContext(Slot);
  return slot ? createPortal(children, slot) : null;
}

export function BarRule() {
  return <span className="canvas-bar-rule" aria-hidden="true" />;
}

/** One control: an icon, and a word that a narrow bar drops (the title keeps it). */
export function BarButton({ icon, label, title, on, onClick, disabled, testId }: {
  icon?: string;
  label?: string;
  title: string;
  on?: boolean;
  onClick: () => void;
  disabled?: boolean;
  testId?: string;
}) {
  return (
    <button
      type="button"
      // WebKit gives a clicked button no focus, so the next key (a PDF's arrows) would go nowhere
      onClick={(e) => { e.currentTarget.focus({ preventScroll: true }); onClick(); }}
      disabled={disabled}
      title={title}
      aria-label={title}
      aria-pressed={on}
      data-testid={testId}
      className={clsx('canvas-bar-btn', on && 'editor-view-on')}
    >
      {icon && <span className="material-symbols-outlined icon-sm" aria-hidden="true">{icon}</span>}
      {label && <span className={icon ? 'canvas-bar-word' : undefined}>{label}</span>}
    </button>
  );
}
