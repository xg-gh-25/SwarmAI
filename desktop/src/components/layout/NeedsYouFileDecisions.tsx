/**
 * The Needs You cards that decide about a file (design 2026-12-14-needs-you-direct-actions):
 *   - template_drift: the diff from the person's file to the product's new version (GET
 *     /context-template-drift/{file}). An edited copy: Let Swarm merge, then I review
 *     (primary: sends the item's prompt) / Use the new version, drop my changes
 *     (confirmed; their file goes to the Trash first) / Keep my version. A copy whose
 *     origin is unknown ("unrecorded") is compared in chat only (an untouched copy is
 *     never an item: the backend applies the new version at startup);
 *   - db_recovery: the preserved file, its size and when it was last written. A database:
 *     Try to recover (recorded; it takes effect after the person restarts the backend: the
 *     route never swaps a live database) / Discard this old data (confirmed; to the
 *     Trash). A preserved settings file: Discard only (a recover is a JSON repair, asked
 *     in chat). A file left in place is handled in chat.
 * Diffs and file names are untrusted: plain text only.
 *
 * @exports fileDecides, DriftDecision, DbRecoveryDecision, sizeText
 */
import { useState, type CSSProperties, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import type { AttentionEntry } from '../../services/attention';
import { needsYouActions } from '../../services/needsYouActions';
import { MUTED, agoText } from './needYouParts';
import { bodyOf } from './StagedChanges';
import {
  BTN_PRIMARY, BTN_SECONDARY, Buttons, Confirm, ErrorLine, WARN_TEXT, ctxOf, promptOf, str, useAct,
} from './needsYouDecideParts';

/** Whether a file item is decided on its card. */
export function fileDecides(it: AttentionEntry): boolean {
  const c = ctxOf(it);
  if (c.kind === 'template_drift') return !!str(c.file) && c.drift === 'edited';
  if (c.kind === 'db_recovery') return !!str(c.isolated_path) && (c.variant === 'db' || c.variant === 'file');
  return false;
}

function DiffBlock({ diff, testid }: { diff: string; testid: string }) {
  return (
    <pre className="mt-1.5 max-h-72 overflow-auto rounded-md bg-[var(--color-bg-chrome)] px-2.5 py-2 font-mono text-[11.5px] leading-[1.5] whitespace-pre-wrap break-words"
      data-testid={testid}>
      {bodyOf(diff).map((l, n) => <span key={n} className="block" style={lineStyle(l)}>{l || ' '}</span>)}
    </pre>
  );
}

function lineStyle(l: string): CSSProperties {
  if (l.startsWith('+')) return { color: 'var(--color-status-success)' };
  if (l.startsWith('-')) return { color: 'var(--color-status-error)' };
  return { color: 'var(--color-text-muted)' };
}

export function DriftDecision({ it, onSend, ask }: { it: AttentionEntry; onSend: (p: string) => void; ask: ReactNode }) {
  const { t } = useTranslation();
  const c = ctxOf(it);
  const file = str(c.file);
  const q = useQuery({ queryKey: ['overlay', 'needs-you', 'drift', file], queryFn: () => needsYouActions.readDrift(file), staleTime: 0 });
  const { busy, error, run } = useAct();
  const [confirming, setConfirming] = useState(false);
  const off = busy !== null || confirming;
  const sha = q.data?.template_sha256 || str(c.template_sha256);
  return (
    <>
      {q.isPending && <p className={`mt-2 text-small ${MUTED}`}>{t('needYou.decide.drift.loading')}</p>}
      {q.isError && <p className="mt-2 text-small" style={WARN_TEXT}>{t('needYou.decide.drift.loadFailed')}</p>}
      {q.data?.diff && (
        <div className="mt-2">
          <p className={`text-small ${MUTED}`}>{t('needYou.decide.drift.diffLabel')}</p>
          <DiffBlock diff={q.data.diff} testid="needs-you-drift-diff" />
        </div>
      )}
      <Buttons ask={ask}>
        <button type="button" className={BTN_PRIMARY} disabled={off} data-testid="needs-you-drift-merge"
          onClick={() => onSend(promptOf(it))}>{t('needYou.decide.drift.merge')}</button>
        <button type="button" className={BTN_SECONDARY} disabled={off} data-testid="needs-you-drift-replace"
          onClick={() => setConfirming(true)}>{t('needYou.decide.drift.takeNewDropMine')}</button>
        <button type="button" className={BTN_SECONDARY} disabled={off} data-testid="needs-you-drift-keep"
          onClick={() => { void run('keep', () => needsYouActions.keepMyDrift(file)); }}>{t('needYou.decide.drift.keepMine')}</button>
      </Buttons>
      {confirming && (
        <Confirm testid="needs-you-drift-replace" what={t('needYou.decide.drift.takeNewDropMine')}
          consequence={t('needYou.decide.drift.dropConfirm')} busy={busy !== null} onCancel={() => setConfirming(false)}
          onConfirm={() => { void run('replace', () => needsYouActions.replaceDrift(file, sha)).then(() => setConfirming(false)); }} />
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

export function DbRecoveryDecision({ it, ask }: { it: AttentionEntry; ask: ReactNode }) {
  const { t } = useTranslation();
  const c = ctxOf(it);
  const path = str(c.isolated_path);
  const isDb = c.variant === 'db';
  const recorded = isDb && c.decision === 'recover';
  const { busy, error, run } = useAct();
  const [confirming, setConfirming] = useState(false);
  const off = busy !== null || confirming;
  const size = sizeText(c.size);
  const written = agoText(t, str(c.modified_at) || null);
  return (
    <>
      <p className="mt-2 text-small break-all" data-testid="needs-you-db-file">
        <span className={MUTED}>{t('needYou.decide.db.file')}</span> {path}
        {size && <span className={MUTED}> · {size}</span>}
        {written && <span className={MUTED}> · {t('needYou.decide.db.modified', { ago: written })}</span>}
      </p>
      {str(c.recover_error) && (
        <p className="mt-1.5 text-small" style={WARN_TEXT} data-testid="needs-you-db-last-error">
          {t('needYou.decide.db.lastTryFailed', { why: str(c.recover_error) })}
        </p>
      )}
      {recorded && (
        <p className="mt-1.5 text-small" role="status" style={{ color: 'var(--color-status-success)' }} data-testid="needs-you-db-recorded">
          {t('needYou.decide.db.recorded')}
        </p>
      )}
      <Buttons ask={ask}>
        {isDb && !recorded && (
          <button type="button" className={BTN_PRIMARY} disabled={off} data-testid="needs-you-db-recover"
            onClick={() => { void run('recover', () => needsYouActions.recoverDb(path)); }}>
            {busy === 'recover' ? t('needYou.decide.db.checking') : t('needYou.decide.db.recover')}
          </button>
        )}
        {!recorded && (
          <button type="button" className="btn-sm btn-danger disabled:opacity-50" disabled={off} data-testid="needs-you-db-discard"
            onClick={() => setConfirming(true)}>{t('needYou.decide.db.discard')}</button>
        )}
      </Buttons>
      {confirming && (
        <Confirm testid="needs-you-db-discard" what={t('needYou.decide.db.discard')} consequence={t('needYou.decide.db.discardConfirm')}
          busy={busy !== null} onCancel={() => setConfirming(false)}
          onConfirm={() => { void run('discard', () => needsYouActions.discardDb(path)).then(() => setConfirming(false)); }} />
      )}
      <ErrorLine error={error} />
    </>
  );
}
