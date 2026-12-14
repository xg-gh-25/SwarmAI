/**
 * The worktree folder (`worktree_base`, backend core/worktree_base.py): where pipeline-run
 * and session worktrees live, outside any hidden folder. A new folder takes effect at the
 * next start of SwarmAI once the worktrees in the old one are gone, so the section says
 * which folder is in effect and, until the new one is, why not: the backend's reason, or
 * the worktrees that are still there.
 */
import { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { worktreeBaseService, type WorktreeBaseStatus } from '../../services/worktreeBase';

function refusalOf(err: unknown): string {
  const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  return typeof detail === 'string' ? detail : '';
}

export default function WorktreeBaseSection() {
  const { t } = useTranslation();
  const [value, setValue] = useState('');
  const [status, setStatus] = useState<WorktreeBaseStatus | null>(null);
  const [saveState, setSaveState] = useState<'idle' | 'saved' | 'error'>('idle');
  const [refusal, setRefusal] = useState('');

  const load = useCallback(async (fillInput: boolean) => {
    const s = await worktreeBaseService.status();
    setStatus(s);
    if (fillInput) setValue(s.configured);
  }, []);

  useEffect(() => {
    load(true).catch(() => setStatus(null));
  }, [load]);

  // Saving before the folder in use was read would send an empty field, which resets the
  // folder to the default: Save waits for the status.
  const save = async () => {
    try {
      await worktreeBaseService.save(value.trim());
    } catch (err) {
      setSaveState('error');
      setRefusal(refusalOf(err));
      return;
    }
    setSaveState('saved');
    setRefusal('');
    load(true).catch(() => { /* the save stands; the status shows at the next visit */ });
  };

  return (
    <section className="bg-[var(--color-card)] rounded-lg p-6 border border-[var(--color-border)]">
      <h2 className="text-lg font-semibold text-[var(--color-text)] mb-2">{t('settings.worktreeBase.title')}</h2>
      <p className="text-sm text-[var(--color-text-muted)] mb-4">{t('settings.worktreeBase.description')}</p>
      <div className="flex gap-3 items-center">
        <input
          aria-label={t('settings.worktreeBase.title')}
          value={value}
          onChange={(e) => { setValue(e.target.value); setSaveState('idle'); }}
          placeholder="~/SwarmAI"
          className="flex-1 px-3 py-2 rounded-lg text-sm font-mono bg-[var(--color-bg)] text-[var(--color-text)] border border-[var(--color-border)]"
        />
        <button onClick={save} disabled={!status} className="btn-md btn-primary disabled:opacity-50">
          {t('settings.worktreeBase.save')}
        </button>
      </div>
      {saveState !== 'idle' && (
        <p className={`text-xs mt-2 ${saveState === 'error' ? 'text-[var(--color-error)]' : 'text-[var(--color-text-muted)]'}`}>
          {saveState === 'error'
            ? (refusal || t('settings.worktreeBase.error'))
            : t('settings.worktreeBase.saved')}
        </p>
      )}
      {status && (
        <div className="text-xs mt-3 text-[var(--color-text-muted)]" data-testid="worktree-base-status">
          <p>{t('settings.worktreeBase.inEffect', { folder: status.effective })}</p>
          {!status.active && status.problem && (
            <p className="text-[var(--color-error)]">{t('settings.worktreeBase.problem', { reason: status.problem })}</p>
          )}
          {!status.active && !status.problem && status.pending.length > 0 && (
            <>
              <p>{t('settings.worktreeBase.pending', { count: status.pending.length })}</p>
              <ul className="font-mono mt-1">
                {status.pending.map((p) => <li key={p}>{p}</li>)}
              </ul>
            </>
          )}
          {!status.active && !status.problem && status.pending.length === 0 && (
            <p>{t('settings.worktreeBase.nextStart')}</p>
          )}
        </div>
      )}
    </section>
  );
}
