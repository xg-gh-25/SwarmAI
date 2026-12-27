/**
 * FileDecisions — the items that decide about a file:
 * - `DriftDecision`: the product's new version of a file the person edited. The difference
 *   (theirs → the new one), then: let Swarm merge and look at it after (sent to a chat), take
 *   the new version (confirmed: theirs goes to the Trash first), keep theirs.
 * - `RecoveryDecision`: data that was set aside because it could not be read. Its file, size and
 *   age, then: try to recover (a database only; recorded, it takes effect when the backend is
 *   next started: a live database is never swapped) or discard (confirmed, to the Trash). A
 *   settings file is only discarded; its repair is asked in a chat.
 *
 * @exports DriftDecision, RecoveryDecision, sizeText
 */
import { useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import type { AttentionEntry } from '../../../services/attention';
import { needsYouActions } from '../../../services/needsYouActions';
import { agoText } from '../../layout/needYouParts';
import { OverlayError } from '../../layout/OverlayState';
import { ctxOf, promptOf, str } from './item';
import { useAct } from './deciding';
import { Acts, Confirm, Diff, ErrorLine } from './parts';

export function DriftDecision({ it, onSend, aside }: { it: AttentionEntry; onSend: (p: string) => void; aside: ReactNode }) {
  const { t } = useTranslation();
  const c = ctxOf(it);
  const file = str(c.file);
  const q = useQuery({ queryKey: ['overlay', 'needs-you', 'drift', file], queryFn: () => needsYouActions.readDrift(file), staleTime: 0 });
  const { busy, error, run } = useAct(it);
  const [asking, setAsking] = useState(false);
  const off = busy !== null || asking;
  const sha = q.data?.template_sha256 || str(c.template_sha256);
  const take = t('needYou.decide.drift.takeNewDropMine'), keep = t('needYou.decide.drift.keepMine');
  return (
    <>
      {q.isPending && <p className="bt-note">{t('needYou.decide.drift.loading')}</p>}
      {q.isError && !q.data && <OverlayError compact className="mt-3" message={t('needYou.decide.drift.loadFailed')} retryTestid="needs-you-drift-retry" onRetry={() => { void q.refetch(); }} />}
      {q.data?.diff && <><p className="bt-note">{t('needYou.decide.drift.diffLabel')}</p><Diff diff={q.data.diff} testid="needs-you-drift-diff" /></>}
      <Acts aside={aside}>
        <button type="button" className="btn-md btn-primary" disabled={off} data-testid="needs-you-drift-merge"
          onClick={() => onSend(promptOf(it))}>{t('needYou.decide.drift.merge')}</button>
        <button type="button" className="btn-md btn-secondary" disabled={off} data-testid="needs-you-drift-replace" onClick={() => setAsking(true)}>{take}</button>
        <button type="button" className="btn-md btn-secondary" disabled={off} data-testid="needs-you-drift-keep"
          onClick={() => { void run('keep', () => needsYouActions.keepMyDrift(file), keep); }}>{keep}</button>
      </Acts>
      {asking && (
        <Confirm testid="needs-you-drift-replace" what={take} consequence={t('needYou.decide.drift.dropConfirm')} busy={busy !== null}
          onCancel={() => setAsking(false)}
          onConfirm={() => { void run('replace', () => needsYouActions.replaceDrift(file, sha), take).then(() => setAsking(false)); }} />
      )}
      <ErrorLine error={error} />
    </>
  );
}

/** A file size in the units people read ("12 KB", "1.3 MB"). */
export function sizeText(bytes: unknown): string {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes < 0) return '';
  if (bytes < 1024) return `${bytes} B`;
  const units = ['KB', 'MB', 'GB', 'TB'];
  let v = bytes / 1024;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i += 1; }
  return `${v >= 10 ? Math.round(v) : v.toFixed(1)} ${units[i]}`;
}

export function RecoveryDecision({ it, aside }: { it: AttentionEntry; aside: ReactNode }) {
  const { t } = useTranslation();
  const c = ctxOf(it);
  const path = str(c.isolated_path);
  const isDb = c.variant === 'db';
  const recorded = isDb && c.decision === 'recover';
  const { busy, error, run } = useAct(it);
  const [asking, setAsking] = useState(false);
  const off = busy !== null || asking;
  const written = agoText(t, str(c.modified_at) || null);
  const discard = t('needYou.decide.db.discard');
  return (
    <>
      <p className="bt-note" data-testid="needs-you-db-file">
        {[`${t('needYou.decide.db.file')} ${path}`, sizeText(c.size), written && t('needYou.decide.db.modified', { ago: written })].filter(Boolean).join(' · ')}
      </p>
      {str(c.recover_error) && <p className="bt-note" data-tone="warning" data-testid="needs-you-db-last-error">{t('needYou.decide.db.lastTryFailed', { why: str(c.recover_error) })}</p>}
      {recorded && <p className="bt-note" data-tone="good" role="status" data-testid="needs-you-db-recorded">{t('needYou.decide.db.recorded')}</p>}
      <Acts aside={aside}>
        {isDb && !recorded && (
          <button type="button" className="btn-md btn-primary" disabled={off} data-testid="needs-you-db-recover"
            onClick={() => { void run('recover', () => needsYouActions.recoverDb(path)); }}>
            {busy === 'recover' ? t('needYou.decide.db.checking') : t('needYou.decide.db.recover')}</button>
        )}
        {!recorded && <button type="button" className="btn-md btn-danger" disabled={off} data-testid="needs-you-db-discard" onClick={() => setAsking(true)}>{discard}</button>}
      </Acts>
      {asking && (
        <Confirm testid="needs-you-db-discard" what={discard} consequence={t('needYou.decide.db.discardConfirm')} busy={busy !== null}
          onCancel={() => setAsking(false)}
          onConfirm={() => { void run('discard', () => needsYouActions.discardDb(path), discard).then(() => setAsking(false)); }} />
      )}
      <ErrorLine error={error} />
    </>
  );
}
