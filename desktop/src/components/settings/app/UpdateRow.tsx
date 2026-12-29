/** UpdateRow (Settings, This app) — the version this is, looking for a newer one, getting it and
 *  restarting into it (./useUpdate). Only in the installed desktop app. */
import { useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { formatBytes, restartApp } from '../../../services/updater';
import { Act } from '../../look';
import { Row } from '../kit';
import type { UpdateFlow } from './useUpdate';

export default function UpdateRow({ flow: { state, version, newest, progress, error, check, download }, name }: { flow: UpdateFlow; name: ReactNode }) {
  const { t } = useTranslation();
  const [restartFailed, setRestartFailed] = useState(false);
  const restart = async () => {
    setRestartFailed(false);
    try { await restartApp(); } catch (e) { console.error('[Updater] Restart failed:', e); setRestartFailed(true); }
  };
  const look = (label: string) => (
    <Act small icon="sync" onClick={() => { void check(); }} data-testid="update-check">{label}</Act>
  );
  return (
    <Row testid="app-update" title={name} note={(
      <>
        <p>{t('ui.Settings.updateNote')}</p>
        <p role="status" className={state === 'error' || (state === 'ready' && restartFailed) ? 'st-warn' : undefined} data-testid="update-said">
          {state === 'checking' && t('ui.Settings.updateChecking')}
          {state === 'idle' && newest && t('ui.Settings.updateNewest')}
          {state === 'available' && t('ui.Settings.updateFound', { version })}
          {state === 'downloading' && t('ui.Settings.updateDownloading', { size: formatBytes(progress?.downloaded ?? 0) })}
          {state === 'ready' && t(restartFailed ? 'ui.Settings.updateRestartFailed' : 'ui.Settings.updateReady')}
          {state === 'error' && error}
        </p>
      </>
    )} below={state === 'downloading' && (
      <div className="st-bar" role="progressbar" aria-label={t('ui.Settings.update')} aria-valuenow={progress?.percentage ?? 0} aria-valuemin={0} aria-valuemax={100}>
        <i style={{ width: `${progress?.percentage ?? 0}%` }} />
      </div>
    )}>
      {state === 'idle' && look(t('ui.Settings.updateCheck'))}
      {state === 'error' && look(t('common.button.retry'))}
      {state === 'available' && <Act small main icon="download" onClick={() => { void download(); }} data-testid="update-download">{t('ui.Settings.updateDownload')}</Act>}
      {state === 'ready' && <Act small main icon="restart_alt" onClick={() => { void restart(); }} data-testid="update-restart">{t('ui.Settings.updateRestart')}</Act>}
    </Row>
  );
}
