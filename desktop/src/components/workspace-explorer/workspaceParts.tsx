/**
 * Shared parts of "by folder" (design workspace-working-location.md v5 §2.1): each
 * location's header, footer and first-load skeleton.
 *
 * - `LocationHeader`     full path, the location's OWN stats (local main,
 *                        N changed, last commit), copy-path and refresh
 * - `PaneFooter`         left text + "updated <ago>"
 * - `TreeSkeleton3`      three grey lines (no spinner)
 */
import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { overlayQuery } from '../layout/overlayQueries';
import { CopyPathButton } from '../common/CopyPathButton';
import type { WorkspaceLocation } from '../../services/workspace';

function agoText(ms: number | null | undefined, now: number, t: TFunction): string {
  if (!ms) return '';
  const s = Math.max(0, Math.round((now - ms) / 1000));
  if (s < 45) return t('ui.workspaceParts.justNow');
  if (s < 3600) return t('ui.workspaceParts.minutesAgo', { n: Math.round(s / 60) });
  if (s < 86400) return t('ui.workspaceParts.hoursAgo', { n: Math.round(s / 3600) });
  return t('ui.workspaceParts.daysAgo', { n: Math.round(s / 86400) });
}

/** Re-render once a minute so "x ago" stays true while the overlay is open. */
function useMinuteTick(): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 60_000);
    return () => clearInterval(id);
  }, []);
  return now;
}

export function LocationHeader({ loc, onRefresh, refreshing, refreshFailed }: {
  loc: WorkspaceLocation;
  onRefresh: () => void;
  refreshing: boolean;
  refreshFailed: boolean;
}) {
  const { t } = useTranslation();
  const summary = useQuery(overlayQuery.workspaceSummary(loc.key));
  const now = useMinuteTick();
  const s = summary.data;
  const lastCommit = s?.lastCommitAt ? agoText(s.lastCommitAt * 1000, now, t) : '';
  return (
    <div className="ou-place-head" data-testid="workspace-location-header">
      <span title={loc.path} data-testid="workspace-location-path" className="ou-place-path"><bdi>{loc.path || loc.label}</bdi></span>
      <span className="ou-place-facts">
        <span>{t('ui.workspaceParts.localMain')}</span>
        {s && s.changed > 0 && <span data-testid="workspace-changed" data-changed>{t('ui.workspaceParts.changed', { count: s.changed })}</span>}
        {lastCommit && <span data-testid="workspace-last-commit">{t('ui.workspaceParts.lastCommit', { ago: lastCommit })}</span>}
      </span>
      <div className="flex items-center gap-1">
        {refreshFailed && (
          <span title={t('ui.workspaceParts.refreshFailed')} data-testid="workspace-refresh-failed"
            className="material-symbols-outlined icon-sm text-[var(--color-warning)]">warning</span>
        )}
        {loc.path && <CopyPathButton path={loc.path} testId="workspace-copy-root" />}
        <button type="button" onClick={onRefresh} title={t('ui.workspaceParts.refreshLabel', { label: loc.label })} aria-label={t('ui.workspaceParts.refreshLabel', { label: loc.label })}
          data-testid="workspace-refresh"
          className="icon-btn text-[var(--color-text-muted)] hover:bg-[var(--color-hover)] hover:text-[var(--color-text)]">
          <span className={`material-symbols-outlined icon-sm ${refreshing ? 'animate-spin motion-reduce:animate-none' : ''}`}>refresh</span>
        </button>
      </div>
    </div>
  );
}

export function PaneFooter({ left, updatedAt }: { left: string; updatedAt: number | null }) {
  const { t } = useTranslation();
  const now = useMinuteTick();
  return (
    <div className="ou-place-foot">
      <span className="truncate">{left}</span>
      {updatedAt ? <span>{t('ui.workspaceParts.updated', { ago: agoText(updatedAt, now, t) })}</span> : null}
    </div>
  );
}

export function TreeSkeleton3() {
  return (
    <div className="py-3 space-y-3" data-testid="workspace-skeleton">
      {['60%', '45%', '52%'].map((w) => (
        <div key={w} className="h-2.5 rounded bg-[var(--color-hover)]" style={{ width: w }} />
      ))}
    </div>
  );
}
