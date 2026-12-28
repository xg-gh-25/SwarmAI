/**
 * SurfacePanel — what one thing on a settings surface opens at the right, over the page: a
 * skill, an eval case or its form, a finding. Escape, the close button or a press beside it asks
 * to close. The keyboard moves in, stays in, and goes back to what opened it, or to the shown
 * view when that is gone (hooks/useLayer). It stays mounted while closed: that is what gives the
 * focus back.
 *
 * `Said` is one line about something that did not go through. It stands at the foot of the surface,
 * over an open panel too: that is often where it was asked for. Escape takes it away before the
 * panel: Tab stays in the panel and never reaches its close button.
 *
 * @exports SurfacePanel, Said
 */
import './surface.css';
import { useContext, useRef, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import { useEscape, useLayerFocus } from '../../hooks/useLayer';
import { Act } from '../look';
import { SURFACE_PANEL, SurfaceLayer } from './SurfaceFrame';

const shownView = () => document.getElementById(SURFACE_PANEL);

export function Said({ children, onDismiss }: { children: string; onDismiss: () => void }) {
  const { t } = useTranslation();
  const layer = useContext(SurfaceLayer);
  useEscape(true, onDismiss);
  const line = (
    <div className="sf-said" role="status">
      <span>{children}</span><Act small icon="close" aria-label={t('common.button.close')} onClick={onDismiss} />
    </div>
  );
  return layer ? createPortal(line, layer) : line;
}

export function SurfacePanel({ open, onClose, children, testid, label, resetKey }: {
  open: boolean; onClose: () => void; children: ReactNode; testid?: string;
  /** what it is, read out when it opens */
  label: string;
  /** another thing in the open panel: the keyboard starts at its top again */
  resetKey?: string;
}) {
  const { t } = useTranslation();
  const ref = useRef<HTMLElement>(null);
  const layer = useContext(SurfaceLayer);
  useEscape(open, onClose);
  useLayerFocus(open, ref, { resetKey, fallback: shownView });
  if (!open) return null;
  const panel = (
    <div className="sf-over" onClick={onClose}>
      <aside ref={ref} data-testid={testid} role="dialog" aria-modal="true" aria-label={label} tabIndex={-1} className="sf-drawer" onClick={(e) => e.stopPropagation()}>
        <div className="sf-drawer-close"><Act icon="close" small aria-label={t('common.button.close')} onClick={onClose} /></div>
        <div className="sf-drawer-in">{children}</div>
      </aside>
    </div>
  );
  return layer ? createPortal(panel, layer) : panel;
}
