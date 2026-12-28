/**
 * GithubBackup (Settings, This app) — the copy of the workspace in a private GitHub repository
 * (backend core/backup_manager): when the last one went there, back up now, which repository
 * and token (sent together, by the form's own button; the token is not shown again), and
 * bringing a workspace back from it, which only a fresh install takes. A running restore says
 * each of its steps, and that it is done. What went wrong is said in the backend's words.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { backupToastFor, systemService, type BackupStatus, type RestoreEvent } from '../../../services/system';
import { Act } from '../../look';
import { ReadFailed, reasonOf, Row } from '../kit';

/** The steps of a restore, in the backend's order. */
const STEPS = new Set(['clone', 'config', 'db_import', 'schema_migrate', 'verify']);

type Said = { ok: boolean; text: string } | null;

export default function GithubBackup() {
  const { t } = useTranslation();
  const [status, setStatus] = useState<BackupStatus | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<'setup' | 'restore' | null>(null);
  const [repoUrl, setRepoUrl] = useState('');
  const [token, setToken] = useState('');
  const [said, setSaid] = useState<Said>(null);
  const [restoring, setRestoring] = useState(false);
  const [events, setEvents] = useState<RestoreEvent[]>([]);

  const opener = useRef<HTMLButtonElement>(null);
  const close = () => { if (!busy && !restoring) { setOpen(null); opener.current?.focus(); } };

  const load = useCallback(async () => {
    try {
      const s = await systemService.getBackupStatus();
      setStatus(s);
      setFailed(false);
      if (s.repoUrl) setRepoUrl(s.repoUrl);
    } catch { setFailed(true); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  const backUp = async () => {
    setBusy(true); setSaid(null);
    try {
      const { severity, messageKey, messageParams } = backupToastFor(await systemService.runBackup());
      setSaid({ ok: severity === 'success' || severity === 'info', text: t(messageKey, messageParams) });
      await load();
    } catch (e) {
      setSaid({ ok: false, text: t('settings.backup.toast.backupFailed', { error: reasonOf(e) }) });
    } finally { setBusy(false); }
  };
  const save = async () => {
    setBusy(true); setSaid(null);
    try {
      await systemService.updateBackupConfig({ repoUrl: repoUrl || undefined, token: token || undefined });
      setToken('');
      setOpen(null);
      opener.current?.focus();
      setSaid({ ok: true, text: t('settings.backup.toast.configSaved') });
      await load();
    } catch { setSaid({ ok: false, text: t('settings.backup.toast.configFailed') }); } finally { setBusy(false); }
  };
  const restore = async () => {
    if (!repoUrl) { setSaid({ ok: false, text: t('settings.backup.toast.enterRepoFirst') }); setOpen('setup'); return; }
    setRestoring(true); setEvents([]); setSaid(null);
    try {
      for await (const event of systemService.restoreBackup(repoUrl, token || undefined)) {
        setEvents((was) => [...was, event]);
        if (event.error) { setSaid({ ok: false, text: event.error }); break; }
        if (event.progress === 100) setSaid({ ok: true, text: t('ui.Settings.githubRestored') });
      }
    } catch (e) {
      setSaid({ ok: false, text: t('settings.backup.toast.restoreFailed', { error: reasonOf(e) }) });
    } finally {
      setRestoring(false);
      await load();
    }
  };

  const setUp = !!status?.repoUrl;
  const last = status?.lastBackup ? new Date(status.lastBackup).toLocaleString() : t('settings.backup.never');
  const toggle = (what: 'setup' | 'restore') => (e: { currentTarget: HTMLButtonElement }) => { opener.current = e.currentTarget; setOpen(open === what ? null : what); };
  return (
    <Row testid="github-backup" title={t('ui.Settings.github')} onEscape={open ? close : undefined} note={(
      <>
        <p>{t('ui.Settings.githubNote')}{status && !setUp && ` · ${t('ui.Settings.githubNone')}`}</p>
        {status && setUp && <p>{t('ui.Settings.githubLast', { time: last })} <span className="st-code">{status.repoUrl}</span></p>}
        {status && !status.enabled && <p className="st-warn">{t('settings.backup.disabled')}</p>}
        <p role="status" className={said && !said.ok ? 'st-warn' : undefined} data-testid="github-backup-said">{said?.text}</p>
      </>
    )} below={failed && !status && <ReadFailed onRetry={() => { void load(); }} testid="github-backup-failed">{t('ui.Settings.githubUnread')}</ReadFailed>}
      more={open === 'setup' ? (
        <form className="st-form" onSubmit={(e) => { e.preventDefault(); void save(); }} data-testid="github-backup-form">
          <label>{t('settings.backup.repoUrlLabel')}
            <input className="st-field" value={repoUrl} onChange={(e) => setRepoUrl(e.target.value)} placeholder="https://github.com/user/repo.git" spellCheck={false} data-testid="github-backup-repo" />
          </label>
          <label>{t('settings.backup.tokenLabel')}
            <input className="st-field" type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)} data-testid="github-backup-token" />
            {t('settings.backup.tokenHint')}
          </label>
          <div className="lk-acts">
            <Act submit main icon="check" disabled={busy} data-testid="github-backup-save">{t('common.button.save')}</Act>
            <Act onClick={close}>{t('common.button.cancel')}</Act>
          </div>
        </form>
      ) : open === 'restore' ? (
        <div className="st-form" data-testid="github-restore">
          <p className="st-quiet">{t('settings.backup.restoreDesc')} {t('ui.Settings.githubHas')}</p>
          <div role="status" className="st-quiet st-live">
            {[...new Set(events.filter((e) => !e.error && STEPS.has(e.stage)).map((e) => e.stage))].map((step) => <p key={step}>{t(`ui.Settings.githubStep_${step}`)}</p>)}
          </div>
          {restoring && <div className="st-bar" aria-hidden><i style={{ width: `${events[events.length - 1]?.progress ?? 0}%` }} /></div>}
          <div className="lk-acts">
            <Act main icon="download" disabled={restoring} onClick={() => { void restore(); }} data-testid="github-restore-go">
              {t(said && !said.ok && events.length > 0 ? 'settings.backup.retryRestore' : 'settings.backup.restore')}
            </Act>
            <Act disabled={restoring} onClick={close}>{t('common.button.cancel')}</Act>
          </div>
        </div>
      ) : null}>
      {status && (
        <>
          {setUp && <Act small icon="cloud_upload" disabled={busy || restoring} onClick={() => { void backUp(); }} data-testid="github-backup-now">{busy ? t('settings.backup.backingUp') : t('settings.backup.backupNow')}</Act>}
          <Act small icon="settings" aria-expanded={open === 'setup'} onClick={toggle('setup')} data-testid="github-backup-setup">{t(setUp ? 'ui.Settings.githubChange' : 'ui.Settings.githubSetUp')}</Act>
          <Act small icon="download" aria-expanded={open === 'restore'} disabled={restoring} onClick={toggle('restore')} data-testid="github-restore-open">{t('ui.Settings.githubRestore')}</Act>
        </>
      )}
    </Row>
  );
}
