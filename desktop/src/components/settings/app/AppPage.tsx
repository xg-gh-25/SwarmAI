/**
 * AppPage (Settings, This app; also what `backup`, `system` and `about` open) — whether all is
 * well with the app: the first line says what is not, or cannot be told (the service, the
 * hourly backup, an update that waits), the line under it the version and whether it is the newest. Then the
 * update, the person's data (the hourly backup on this machine, the copy on GitHub, where it
 * is), what to look at when something is wrong (the service, the tools it needs, the logs,
 * the setup wizard again), and about.
 *
 * On a Hive's web UI there is no update, no folder to open and no tools to check.
 */
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { systemService } from '../../../services/system';
import { isDesktop } from '../../../services/tauri';
import { defaultDataDir, detectOs, isMac, joinDir } from '../../../utils/platform';
import { State } from '../../places/kit';
import { OpenFolder, Part, reasonOf, Row, SetPage, type Landing } from '../kit';
import { useAppVersion } from '../settingsData';
import GithubBackup from './GithubBackup';
import HourlyBackup, { useHourlyBackup } from './HourlyBackup';
import UpdateRow from './UpdateRow';
import { useUpdate } from './useUpdate';
import { hasTools, useService, useTools } from './useService';

const OS_NAME = { mac: 'macOS', windows: 'Windows', linux: 'Linux' } as const;
const APP_BUNDLE = '/Applications/SwarmAI.app/';

export default function AppPage({ at }: { at?: Landing }) {
  const { t } = useTranslation();
  const version = useAppVersion();
  const flow = useUpdate();
  const { service, again } = useService();
  const { tools, checking, again: checkTools } = useTools();
  const backup = useHourlyBackup();
  // the real folder, from the backend; the system's default until it answers
  const [dataDir, setDataDir] = useState('');
  useEffect(() => {
    systemService.getStatus().then((s) => setDataDir(s.dataDir)).catch(() => { /* the default is shown */ });
  }, []);
  const data = dataDir ? joinDir(dataDir, '') : defaultDataDir();
  const [setupFailed, setSetupFailed] = useState('');
  const restartSetup = async () => {
    setSetupFailed('');
    try { await systemService.resetOnboarding(); window.location.reload(); } catch (e) { setSetupFailed(reasonOf(e)); }
  };
  const title = firstLine();
  function firstLine(): string {
    if (!service) return t('ui.Settings.appLooking');
    if (!service.running) return t('ui.Settings.appStopped');
    if (backup.isPending) return t('ui.Settings.appLooking');
    if (!backup.data) return t('ui.Settings.appBackupUnread');
    if (backup.data.last_error) return t('ui.Settings.appBackup');
    if (!backup.data.enabled) return t('ui.Settings.appBackupOff');
    if (flow.state === 'ready') return t('ui.Settings.appRestart');
    return flow.version ? t('ui.Settings.appUpdate', { version: flow.version }) : t('ui.Settings.appWell');
  }
  const sub = version && (flow.newest ? t('ui.Settings.appNewest', { version }) : t('ui.Settings.appVersion', { version }));
  const tool = (v: string | null | undefined) => (v === undefined ? t('ui.Settings.reading') : v ?? t('ui.Settings.toolMissing'));
  return (
    <SetPage at={at} ready={!!service && !backup.isPending} title={title} sub={sub}>
      {hasTools() && <UpdateRow flow={flow} />}
      <Part id="backup" title={t('ui.Settings.data')}>
        <HourlyBackup />
        <GithubBackup />
        <Row title={t('ui.Settings.where')} note={t('ui.Settings.whereNote')} testid="app-data">
          <span className="st-code" data-testid="about-data-dir">{data}</span>
          <OpenFolder path={dataDir} testid="app-data-open" />
        </Row>
      </Part>
      <Part id="service" title={t('ui.Settings.trouble')}>
        <Row title={t('ui.Settings.service')} testid="app-service"
          note={service && t(service.is_daemon_mode ? 'ui.Settings.serviceAlways' : 'ui.Settings.serviceWithApp')}>
          {service ? (
            <>
              <State state={service.running ? 'done' : 'waiting'}>{t(service.running ? 'ui.Settings.serviceRuns' : 'ui.Settings.serviceStopped')}</State>
              <span className="st-quiet">{t('ui.Settings.servicePort', { port: service.port })}</span>
              {!service.running && <button type="button" className="bt-link" onClick={again}>{t('ui.Settings.checkAgain')}</button>}
            </>
          ) : <span className="st-quiet">{t('ui.Settings.reading')}</span>}
        </Row>
        {hasTools() && (
          <Row title={t('ui.Settings.tools')} note={t('ui.Settings.toolsNote')} testid="app-tools">
            <span className={tools.node === null ? 'st-warn' : undefined}>Node.js {tool(tools.node)}</span>
            <span className={tools.python === null ? 'st-warn' : undefined}>Python {tool(tools.python?.replace(/^Python /, '') ?? tools.python)}</span>
            <button type="button" className="bt-link" disabled={checking} onClick={checkTools}>{t('ui.Settings.checkAgain')}</button>
          </Row>
        )}
        <Row title={t('ui.Settings.logs')} note={t('ui.Settings.logsNote')} testid="app-logs">
          <span className="st-code">{joinDir(data, 'logs')}</span>
          <OpenFolder path={dataDir && joinDir(dataDir, 'logs')} testid="app-logs-open" />
        </Row>
        <Row title={t('ui.Settings.setup')} note={t('ui.Settings.setupNote')} testid="app-setup"
          below={setupFailed && <p role="alert" className="st-failed" data-testid="app-setup-failed">{t('ui.Settings.setupFailed', { why: setupFailed })}</p>}>
          <button type="button" className="btn-md btn-secondary" onClick={() => { void restartSetup(); }} data-testid="app-setup-again">{t('ui.Settings.setupStart')}</button>
        </Row>
      </Part>
      <Part id="about" title={t('ui.Settings.about')}>
        <Row title={t('ui.Settings.version')} testid="app-version"><span>{version || t('ui.Settings.reading')}</span></Row>
        <Row title={t('ui.Settings.platform')}><span>{OS_NAME[detectOs()]}</span></Row>
        {/* the bundle's place is a macOS one; elsewhere the installer chose it */}
        {isDesktop() && isMac() && <Row title={t('ui.Settings.bundle')} note={t('ui.Settings.bundleNote')}><span className="st-code">{APP_BUNDLE}</span></Row>}
      </Part>
    </SetPage>
  );
}
