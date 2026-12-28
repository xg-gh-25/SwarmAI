/**
 * SurfaceFrame — Capabilities, Quality and Usage as pages of Settings: the page's first line,
 * in the look of the other settings pages, over the surface's own content, which keeps its
 * scrolling and its views (they are in the bar). `overlaySurfaces` puts it round each.
 *
 * @exports SurfaceFrame
 */
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { PlaceHead } from '../places/kit';
import './settings.css';

const HEAD = {
  capabilities: ['ui.navTable.capabilities', 'ui.Settings.capabilitiesSub'],
  eval: ['ui.navTable.osEval', 'ui.Settings.qualitySub'],
  usage: ['ui.navTable.usage', 'ui.Settings.usageSub'],
} as const;

export function SurfaceFrame({ page, children }: { page: keyof typeof HEAD; children: ReactNode }) {
  const { t } = useTranslation();
  const [title, sub] = HEAD[page];
  return (
    <div className="st-surface" data-testid={`settings-surface-${page}`}>
      <div className="st-surface-head"><PlaceHead title={t(title)} sub={t(sub)} /></div>
      <div className="st-surface-body">{children}</div>
    </div>
  );
}
