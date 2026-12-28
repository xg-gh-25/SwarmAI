/** UpdateRow (Settings, This app) — looking for a newer version, getting it and restarting into
 *  it (./useUpdate). Only in the installed desktop app. */
import { useTranslation } from 'react-i18next';
import { formatBytes, restartApp } from '../../../services/updater';
import { Row } from '../kit';
import type { UpdateFlow } from './useUpdate';

export default function UpdateRow({ flow: { state, version, newest, progress, error, check, download } }: { flow: UpdateFlow }) {
  const { t } = useTranslation();
  const look = (label: string) => (
    <button type="button" className="btn-md btn-secondary" onClick={() => { void check(); }} data-testid="update-check">{label}</button>
  );
  return (
    <Row testid="app-update" title={t('ui.Settings.update')} note={(
      <>
        <p>{t('ui.Settings.updateNote')}</p>
        <p role="status" className={state === 'error' ? 'st-warn' : undefined} data-testid="update-said">
          {state === 'checking' && t('ui.Settings.updateChecking')}
          {state === 'idle' && newest && t('ui.Settings.updateNewest')}
          {state === 'available' && t('ui.Settings.updateFound', { version })}
          {state === 'downloading' && t('ui.Settings.updateDownloading', { size: formatBytes(progress?.downloaded ?? 0) })}
          {state === 'ready' && t('ui.Settings.updateReady')}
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
      {state === 'available' && <button type="button" className="btn-md btn-primary" onClick={() => { void download(); }} data-testid="update-download">{t('ui.Settings.updateDownload')}</button>}
      {state === 'ready' && <button type="button" className="btn-md btn-primary" onClick={() => { void restartApp(); }} data-testid="update-restart">{t('ui.Settings.updateRestart')}</button>}
    </Row>
  );
}
