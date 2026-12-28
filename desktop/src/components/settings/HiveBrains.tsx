/**
 * HiveBrains — the Brains of a running machine, as one of its facts in Swarm Out's settings
 * (design docs/design/2026-10-28-project-agent-flow.md §6).
 *
 * It answers two decisions: which Brains can I send to this machine, and does any of
 * them need a sync first? Closed it is one line (how many of them can be sent here or go with
 * the first task that uses them, "Sync N" while some are out of date); the per-Brain rows (why one
 * cannot be sent, files the Hive changed, runs using it) are behind "See which".
 *
 * "Sync" only updates Brains the Hive already holds, plus the SwarmAI and General
 * Brains. A project Brain that was never sent stays on this machine until a task that
 * uses it is dispatched (the dispatch syncs it, core/swarm_out.py): a Brain leaves the
 * machine because a task needs it, never because a button counted it as stale.
 *
 * Data: GET /hive/instances/{id}/brains (hiveService.brainStatus). The host computes
 * every verdict and reason; from the Hive it only gets digests, times and counts.
 * The first time this session shows a Hive whose SwarmAI or General Brain is missing
 * or out of date, it syncs those two (design: "synced by default") and reloads.
 *
 * It renders as display:contents: the line stands among what is beside it, the rows and an
 * error take the whole width under it.
 *
 * @exports HiveBrains, resetHiveBrainsAutoSync
 */
import { useEffect, useState, type ReactNode } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { hiveService, type HiveBrainRow } from '../../services/hive';
import { Act, Go } from '../look';
import { friendlyError } from './hiveComponents';

// Hives whose default Brains this app session already tried to sync (once each).
const autoSynced = new Set<string>();

/** Tests only: forget which Hives were auto-synced. */
export function resetHiveBrainsAutoSync(): void {
  autoSynced.clear();
}

/** On the Hive already (out of date or current), or one of the two default Brains. */
const kept = (b: HiveBrainRow) => b.isDefault || b.hiveDigest !== null;
const needsSync = (b: HiveBrainRow) => b.syncable && !b.synced && !b.localError && kept(b);
/** A valid project Brain not on this Hive: the first task that uses it brings it. */
const sentWithTask = (b: HiveBrainRow) => b.syncable && !b.synced && !b.localError && !kept(b);

function verdict(b: HiveBrainRow, t: TFunction): { text: string; tone?: 'good' | 'soon' } {
  if (b.dispatchable) return { text: t('ui.HiveBrains.canBeSent'), tone: 'good' };
  if (sentWithTask(b)) return { text: t('ui.HiveBrains.sentWithTask'), tone: 'good' };
  if (needsSync(b) && b.reasons.every((r) => r === 'not synced' || r === 'out of date')) {
    return { text: b.hiveDigest ? t('ui.HiveBrains.outOfDate') : t('ui.HiveBrains.notOnHiveYet'), tone: 'soon' };
  }
  return { text: b.localError ?? b.reasons.join(' · ') };
}

export function HiveBrains({ instanceId }: { instanceId: string }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const key = ['hive', 'brains', instanceId];
  const q = useQuery({ queryKey: key, queryFn: () => hiveService.brainStatus(instanceId), staleTime: 30_000 });
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);     // brain being synced, or '*'
  const [error, setError] = useState<string | null>(null);
  const reload = () => qc.invalidateQueries({ queryKey: key });

  const data = q.data;
  useEffect(() => {
    if (!data?.supported || autoSynced.has(instanceId)) return;
    if (!data.brains.some((b) => b.isDefault && needsSync(b))) return;
    autoSynced.add(instanceId);
    setBusy('*');
    hiveService.syncDefaultBrains(instanceId)
      .catch((e) => setError(friendlyError(e)))
      .finally(() => { setBusy(null); void reload(); });
    // reload is stable enough for a once-per-Hive effect
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, instanceId]);

  const sync = async (brains: string[], label: string) => {
    setBusy(label);
    setError(null);
    try {
      for (const b of brains) await hiveService.syncBrain(instanceId, b);
    } catch (e) {
      setError(friendlyError(e));
    } finally {
      setBusy(null);
      void reload();
    }
  };

  let summary: ReactNode;
  let stale: HiveBrainRow[] = [];
  if (q.isPending) {
    summary = t('ui.HiveBrains.checking');
  } else if (q.isError || !data) {
    summary = (
      <span data-testid="hive-brains-error">
        {t('ui.HiveBrains.couldNotRead', { error: friendlyError(q.error) })}{' '}
        <Act small icon="refresh" onClick={() => { void q.refetch(); }}>{t('common.button.retry')}</Act>
      </span>
    );
  } else if (!data.supported) {
    summary = <span data-testid="hive-brains-unsupported">{t('ui.HiveBrains.unsupported')}</span>;
  } else {
    const ready = data.brains.filter((b) => b.dispatchable || sentWithTask(b)).length;
    stale = data.brains.filter(needsSync);
    summary = <span data-testid="hive-brains-summary" title={t('ui.HiveBrains.readyCount', { ready, total: data.brains.length })}>
      {t('ui.HiveBrains.summaryLine', { ready, total: data.brains.length })}</span>;
  }
  return (
    <div className="contents" data-testid="hive-brains">
      {summary}
      {busy === '*' && <span>{t('ui.HiveBrains.syncingDefaults')}</span>}
      {stale.length > 0 && (
        <Act small icon="sync" disabled={busy !== null} onClick={() => void sync(stale.map((b) => b.brain), 'all')} data-testid="hive-brains-sync-all">
          {busy === 'all' ? t('ui.HiveBrains.syncing') : t('ui.HiveBrains.syncMany', { count: stale.length })}</Act>
      )}
      {data?.supported && data.brains.length > 0 && (
        <Go down onClick={() => setOpen((o) => !o)} aria-expanded={open} data-testid="hive-brains-toggle">{t(open ? 'ui.HiveBrains.hide' : 'ui.HiveBrains.details')}</Go>
      )}
      {error && <p className="sh-line" data-tone="error" role="alert" data-testid="hive-brains-sync-error">{error}</p>}
      {open && data?.supported && (
        <ul className="sh-brains" data-testid="hive-brains-rows">
          {data.brains.map((b) => {
            const v = verdict(b, t);
            const notes = [
              v.text,
              b.hiveChangedFiles ? t('ui.HiveBrains.hiveChangedFiles', { count: b.hiveChangedFiles }) : null,
              b.running ? t('ui.HiveBrains.running', { count: b.running }) : null,
            ].filter(Boolean);
            return (
              <li key={b.brain} data-testid={`hive-brain-${b.brain}`}>
                <b title={
                  t('ui.HiveBrains.digestTitle', {
                    local: b.localDigest?.slice(0, 8) ?? '—',
                    hive: b.hiveDigest?.slice(0, 8) ?? '—',
                  }) + (b.installedAt ? t('ui.HiveBrains.syncedAt', { time: b.installedAt }) : '')
                }>{b.brain}</b>
                <span data-tone={v.tone}>{notes.join(' · ')}</span>
                {needsSync(b) && (
                  <Act small icon="sync" disabled={busy !== null} onClick={() => void sync([b.brain], b.brain)} data-testid={`hive-brain-sync-${b.brain}`}>
                    {busy === b.brain ? t('ui.HiveBrains.syncing') : t('common.button.sync')}</Act>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
