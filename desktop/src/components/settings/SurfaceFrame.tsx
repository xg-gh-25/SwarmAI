/**
 * SurfaceFrame — the page of Capabilities, Quality and Usage in Settings: the first line, its
 * views as a segment in the head, and below it the view that is shown. It scrolls and is as wide
 * as the other settings pages (settings.css `.st`). Each surface draws it round its own content,
 * because its first line and its views are its own state.
 *
 * `Views` is a tab list: the arrows, Home and End move the choice, and only the shown view is in
 * the Tab order. `SurfaceLayer` is where a panel over the page is drawn (SurfacePanel), outside
 * what scrolls.
 *
 * `Stale` says over what is shown that it could not be read again; `whyUnread` says why nothing is.
 *
 * @exports SurfaceFrame, Views, Stale, whyUnread, SurfaceLayer, SURFACE_PANEL, View, ViewsProps
 */
import './settings.css';
import './surface.css';
import { createContext, useState, type KeyboardEvent, type ReactNode, type RefObject } from 'react';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import { isApiError } from '../../services/api';
import { Act } from '../look';
import { PlaceHead, PlacePage } from '../places/kit';

const HEAD = {
  capabilities: ['ui.navTable.capabilities', 'ui.Settings.capabilitiesSub'],
  eval: ['ui.navTable.osEval', 'ui.Settings.qualitySub'],
  usage: ['ui.navTable.usage', 'ui.Settings.usageSub'],
} as const;

/** The id of what the views switch; focus goes there when what opened a panel is gone. */
export const SURFACE_PANEL = 'surface-panel';
export const SurfaceLayer = createContext<HTMLElement | null>(null);

/** `testid` is also the button's id, which the panel is named by. */
export interface View<K extends string> { key: K; label: string; testid: string; count?: number }
export interface ViewsProps<K extends string> {
  items: View<K>[]; value: K; onChange: (k: K) => void; label: string; testid?: string;
  /** the id of what they switch */
  controls?: string;
}

export function Views<K extends string>({ items, value, onChange, label, testid, controls }: ViewsProps<K>) {
  const onKey = (e: KeyboardEvent<HTMLButtonElement>) => {
    const i = items.findIndex((x) => x.key === value), n = items.length;
    const next = e.key === 'ArrowRight' ? (i + 1) % n : e.key === 'ArrowLeft' ? (i - 1 + n) % n : e.key === 'Home' ? 0 : e.key === 'End' ? n - 1 : -1;
    if (next < 0) return;
    e.preventDefault();
    onChange(items[next].key);
    (e.currentTarget.parentElement?.children[next] as HTMLElement | undefined)?.focus();
  };
  return (
    <div className="lk-seg sf-views" role="tablist" aria-label={label} data-testid={testid}>
      {items.map((x) => (
        <button key={x.key} type="button" role="tab" id={x.testid} data-testid={x.testid} aria-selected={x.key === value} aria-controls={controls}
          tabIndex={x.key === value ? 0 : -1} onClick={() => onChange(x.key)} onKeyDown={onKey}>
          {x.label}{!!x.count && <span className="sf-views-n">{x.count}</span>}
        </button>
      ))}
    </div>
  );
}

/** For a read that failed: what it was, by the name the person sees, and whether it was refused. */
export const whyUnread = (e: unknown, name: string, t: TFunction): string =>
  (isApiError(e) && e.statusCode < 500 ? t('ui.SurfaceFrame.refused', { name, status: e.statusCode }) : t('ui.SurfaceFrame.failed', { name }));

interface Read { isError: boolean; isFetching: boolean; data?: unknown; refetch: () => unknown }
/** What was read before stays; without this line it would look current. */
export function Stale({ q }: { q: Read | Read[] }) {
  const { t } = useTranslation();
  const failed = [q].flat().filter((x) => x.isError && x.data);
  if (!failed.length) return null;
  const reading = failed.some((x) => x.isFetching);
  return (
    <p className="sf-stale" role="status" data-testid="surface-stale">
      <span>{t('ui.SurfaceFrame.stale')}</span><Act small icon="refresh" aria-busy={reading} onClick={() => { if (!reading) failed.forEach((x) => { void x.refetch(); }); }}>{t(reading ? 'common.status.loading' : 'common.button.retry')}</Act>
    </p>
  );
}

export function SurfaceFrame<K extends string>({ page, title, sub, views, testid, scrollRef, children }: {
  page: keyof typeof HEAD; /** instead of the page's own name and line */ title?: ReactNode; sub?: ReactNode;
  views: Omit<ViewsProps<K>, 'controls'>; testid: string; scrollRef?: RefObject<HTMLDivElement | null>; children: ReactNode;
}) {
  const { t } = useTranslation();
  const [layer, setLayer] = useState<HTMLElement | null>(null);
  const shown = views.items.find((x) => x.key === views.value);
  return (
    <div className="st sf" data-testid={`settings-surface-${page}`}>
      <SurfaceLayer.Provider value={layer}>
        <PlacePage testid={testid} scrollRef={scrollRef}>
          <PlaceHead title={title ?? t(HEAD[page][0])} sub={sub ?? t(HEAD[page][1])}><Views {...views} controls={SURFACE_PANEL} /></PlaceHead>
          <div id={SURFACE_PANEL} className="sf-panel" role="tabpanel" tabIndex={-1} aria-labelledby={shown?.testid}>{children}</div>
        </PlacePage>
      </SurfaceLayer.Provider>
      <div ref={setLayer} />
    </div>
  );
}
