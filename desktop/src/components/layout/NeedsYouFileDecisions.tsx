/**
 * The Needs You cards that decide about a file (design 2026-12-14-needs-you-direct-actions):
 *   - template_drift: the diff from the person's file to the product's new version (GET
 *     /context-template-drift/{file}). An edited copy: Let Swarm merge, then I review
 *     (primary: sends the item's prompt) / Use the new version, drop my changes
 *     (confirmed; their file goes to the Trash first) / Keep my version. An untouched copy
 *     (nothing of theirs to merge or lose): Use the new version / Keep my version. A copy
 *     whose origin is unknown ("unrecorded") is compared in chat only;
 *   - brain_skill_copy: how many files and lines the kept copy changes against the
 *     product's version, its diff on "See the difference"; Keep it as this Brain's skill /
 *     Let this copy go (confirmed; it moves to the Trash);
 *   - db_recovery: the preserved file, its size and when it was last written. A database:
 *     Try to recover (recorded; it takes effect after the person restarts the backend: the
 *     route never swaps a live database) / Discard this old data (confirmed; to the
 *     Trash). A preserved settings file: Discard only (a recover is a JSON repair, asked
 *     in chat). A file left in place is handled in chat.
 * Diffs and file names are untrusted: plain text only.
 *
 * @exports fileDecides, DriftDecision, SkillCopyDecision, DbRecoveryDecision, sizeText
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
  if (c.kind === 'template_drift') return !!str(c.file) && (c.drift === 'edited' || c.drift === 'untouched');
  if (c.kind === 'brain_skill_copy') return !!str(c.brain) && !!str(c.skill);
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
  const edited = c.drift === 'edited';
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
        {edited ? (
          <>
            <button type="button" className={BTN_PRIMARY} disabled={off} data-testid="needs-you-drift-merge"
              onClick={() => onSend(promptOf(it))}>{t('needYou.decide.drift.merge')}</button>
            <button type="button" className={BTN_SECONDARY} disabled={off} data-testid="needs-you-drift-replace"
              onClick={() => setConfirming(true)}>{t('needYou.decide.drift.takeNewDropMine')}</button>
          </>
        ) : (
          <button type="button" className={BTN_PRIMARY} disabled={off} data-testid="needs-you-drift-apply"
            onClick={() => { void run('apply', () => needsYouActions.applyDrift(file)); }}>{t('needYou.decide.drift.takeNew')}</button>
        )}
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

export function SkillCopyDecision({ it, ask }: { it: AttentionEntry; ask: ReactNode }) {
  const { t } = useTranslation();
  const c = ctxOf(it);
  const brain = str(c.brain);
  const skill = str(c.skill);
  const q = useQuery({ queryKey: ['overlay', 'needs-you', 'skill-copy', brain, skill],
    queryFn: () => needsYouActions.readSkillCopy(brain, skill), staleTime: 0 });
  const { busy, error, run } = useAct();
  const [open, setOpen] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const off = busy !== null || confirming;
  const files = q.data?.files ?? [];
  return (
    <>
      {q.isError && <p className="mt-2 text-small" style={WARN_TEXT}>{t('needYou.decide.skill.loadFailed')}</p>}
      {q.data && (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <span className="text-small" data-testid="needs-you-skill-summary">
            {t('needYou.decide.skill.summary', { count: files.length, lines: q.data.changed_lines })}
          </span>
          <button type="button" className={BTN_SECONDARY} data-testid="needs-you-skill-diff" aria-expanded={open}
            onClick={() => setOpen((o) => !o)}>{open ? t('needYou.decide.skill.hideDiff') : t('needYou.decide.skill.showDiff')}</button>
        </div>
      )}
      {open && files.map((f) => (
        <div key={f.file} className="mt-2" data-testid="needs-you-skill-file">
          <p className={`text-small ${MUTED}`}>{f.file}{f.note ? ` · ${f.note}` : ''}</p>
          {f.diff && <DiffBlock diff={f.diff} testid="needs-you-skill-file-diff" />}
        </div>
      ))}
      <Buttons ask={ask}>
        <button type="button" className={BTN_PRIMARY} disabled={off} data-testid="needs-you-skill-keep"
          onClick={() => { void run('keep', () => needsYouActions.keepSkillCopy(brain, skill)); }}>{t('needYou.decide.skill.keep')}</button>
        <button type="button" className={BTN_SECONDARY} disabled={off} data-testid="needs-you-skill-let-go"
          onClick={() => setConfirming(true)}>{t('needYou.decide.skill.letGo')}</button>
      </Buttons>
      {confirming && (
        <Confirm testid="needs-you-skill-let-go" what={t('needYou.decide.skill.letGo')} consequence={t('needYou.decide.skill.letGoConfirm')}
          busy={busy !== null} onCancel={() => setConfirming(false)}
          onConfirm={() => { void run('let-go', () => needsYouActions.letGoSkillCopy(brain, skill)).then(() => setConfirming(false)); }} />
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
