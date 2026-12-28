/**
 * Shared parts of "by folder" (design workspace-working-location.md v5 §2.1).
 *
 * - `LocationHeader`     a location's own row of the page's bar: full path with copy, "local
 *                        main", N changed (pressed, the folders that hold changes unfold), last
 *                        commit; then the tools of its tree (`children`) and refresh
 * - `PaneFooter`         "updated <ago>" under the tree, after what else is to be said of it
 * - `TreeSkeleton3`      three grey lines (no spinner)
 */
import { useEffect, useState, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { overlayQuery } from '../layout/overlayQueries';
import { CopyPathButton } from '../common/CopyPathButton';
import { Act, Icon, Tag } from '../look';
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

export function LocationHeader({ loc, onRefresh, refreshing, refreshFailed, onChanged, children }: {
  loc: WorkspaceLocation;
  onRefresh: () => void;
  refreshing: boolean;
  refreshFailed: boolean;
  onChanged: () => void;
  children?: ReactNode;
}) {
  const { t } = useTranslation();
  const summary = useQuery(overlayQuery.workspaceSummary(loc.key));
  const now = useMinuteTick();
  const s = summary.data;
  const lastCommit = s?.lastCommitAt ? agoText(s.lastCommitAt * 1000, now, t) : '';
  const again = t('ui.workspaceParts.refreshLabel', { label: loc.label });
  return (
    <div className="ou-bar-row" data-testid="workspace-location-header">
      <div className="ou-facts">
        <span className="ou-path"><code title={loc.path} data-testid="workspace-location-path"><bdi>{loc.path || loc.label}</bdi></code>
          {loc.path && <CopyPathButton path={loc.path} testId="workspace-copy-root" iconSize="xs" className="icon-btn ou-copy" />}</span>
        <Tag icon="account_tree">{t('ui.workspaceParts.localMain')}</Tag>
        {s && s.changed > 0 && (
          <button type="button" className="lk-tag ou-changed text-left" data-hue="soon" onClick={onChanged} title={t('ui.workspaceParts.showChanged')} data-testid="workspace-changed">
            {t('ui.workspaceParts.changed', { count: s.changed })}<Icon n="chevron_right" size="xs" /></button>
        )}
        {lastCommit && <span className="pl-quiet" data-testid="workspace-last-commit">{t('ui.workspaceParts.lastCommit', { ago: lastCommit })}</span>}
      </div>
      <div className="ou-tools" data-busy={refreshing || undefined}>
        {children}
        <Act icon="refresh" onClick={onRefresh} title={again} aria-label={again} data-testid="workspace-refresh" />
        {refreshFailed && (
          <span title={t('ui.workspaceParts.refreshFailed')} role="img" aria-label={t('ui.workspaceParts.refreshFailed')} data-testid="workspace-refresh-failed"
            className="material-symbols-outlined icon-sm text-[var(--color-warning)]">warning</span>
        )}
      </div>
    </div>
  );
}

export function PaneFooter({ left, updatedAt }: { left?: string; updatedAt: number | null }) {
  const { t } = useTranslation();
  const now = useMinuteTick();
  return (
    <div className="ou-place-foot">
      {left && <span>{left}</span>}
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
