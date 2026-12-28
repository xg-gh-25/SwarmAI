/**
 * AllowPage (Settings, Who may do what; page id `human-settings`) — the standing decisions only
 * the person makes. The list and each value come from one read, GET /human-settings
 * (services/humanSettings.ts, backend core/human_settings.py), which any agent may read and
 * none may change.
 *
 * Each row answers "is this what I want SwarmAI to be allowed to do?": the setting in plain
 * words, its value, and a note when it is the default or comes from the internal toolkit. The
 * backend lists a group only while its feature is in use, and the page shows the groups that
 * have rows. A part it could not read is said in its group.
 *
 * Changed here: whether each repository is sent by SwarmAI on its own (./ShipGrants). A Bot's
 * pause and the Inbox's channels open the editor they have, the Bot's settings. The AWS
 * account and the machines are not listed: the last line says where they are.
 *
 * Every write is a click; nothing is written on load.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';
import { humanSettingsService, type HumanSetting, type HumanSettings } from '../../services/humanSettings';
import { openBot, openSettings, openSwarmOutSettings } from '../common/settingsEvents';
import { closeOpenOverlays } from '../layout/useExclusiveOverlay';
import { OverlayLoading } from '../layout/OverlayState';
import { Part, ReadFailed, Row, SetPage, type Landing } from './kit';
import { ShipGrants } from './ShipGrants';

/** Groups whose rows only led to another page: named in the last line instead. */
const ELSEWHERE = new Set(['hives', 'aws']);

export default function AllowPage({ at }: { at?: Landing }) {
  const { t } = useTranslation();
  const [data, setData] = useState<HumanSettings | null>(null);
  const [failed, setFailed] = useState(false);
  // two switches in a row: an older answer never replaces a newer one
  const asked = useRef(0);
  const reload = useCallback(() => {
    const mine = ++asked.current;
    humanSettingsService.get()
      .then((d) => { if (mine === asked.current) { setData(d); setFailed(false); } })
      .catch(() => { if (mine === asked.current) setFailed(true); });
  }, []);
  useEffect(() => { reload(); }, [reload]);

  const groups = (data?.groups ?? []).filter((g) => !ELSEWHERE.has(g)
    && (data?.settings.some((s) => s.group === g) || data?.problems.some((p) => p.group === g)));
  return (
    <SetPage at={at} title={t('ui.Settings.allow')} sub={t('ui.Settings.allowSub')}>
      {failed && <ReadFailed onRetry={reload} testid="human-load-error">{t('settings.human.loadError')}</ReadFailed>}
      {!data && !failed && <OverlayLoading testid="human-loading" />}
      {data && (
        <div data-testid="human-settings">
          {groups.map((g) => {
            const rows = data.settings.filter((s) => s.group === g);
            return (
              <Part key={g} testid={`human-group-${g}`} title={t(`settings.human.group.${g}.title`)} note={t(`settings.human.group.${g}.description`)}>
                {data.problems.filter((p) => p.group === g).map((p) => (
                  <p key={p.why} role="alert" className="st-failed">{t('settings.human.groupProblem', { why: p.why })}</p>
                ))}
                {g === 'delivery' ? <ShipGrants rows={rows} rule={data.rules.ship_grant} reload={reload} />
                  : rows.map((s) => <OtherRow key={s.id} s={s} />)}
              </Part>
            );
          })}
        </div>
      )}
      <p className="st-foot" data-testid="human-elsewhere">
        <Trans t={t} i18nKey="ui.Settings.allowElsewhere" components={{
          account: <button type="button" className="bt-link" data-testid="human-open-account" onClick={() => openSettings('account')} />,
          machines: <button type="button" className="bt-link" data-testid="human-open-machines"
            onClick={() => { closeOpenOverlays(); openSwarmOutSettings(); }} />,
        }} />
      </p>
    </SetPage>
  );
}

/** A value, and the way to the editor that changes it. */
function OtherRow({ s }: { s: HumanSetting }) {
  const { t } = useTranslation();
  const known = s.key === 'bot_paused' || s.key === 'inbox_source';
  const label = known ? t(`settings.human.row.${s.key}`) : s.what;
  const value = known ? t(s.value === true ? `settings.human.on.${s.key}` : `settings.human.off.${s.key}`)
    : typeof s.value === 'string' ? s.value : JSON.stringify(s.value);
  const note = s.source === 'toolkit' ? t('settings.human.fromToolkit') : s.is_default ? t('settings.human.isDefault') : undefined;
  const c = s.change;
  const bot = c.kind === 'editor' && c.editor === 'bot-settings' ? c.bot ?? s.scope.id : undefined;
  return (
    <Row testid={`human-row-${s.id}`} title={s.scope.name ? `${s.scope.name} · ${label}` : label} note={note}>
      <span data-testid={`human-row-${s.id}-value`}>{value}</span>
      {bot && (
        <button type="button" className="bt-link" data-testid={`human-open-${s.id}`} onClick={() => openBot(bot, 'settings')}>
          {t('settings.human.open.bot-settings')}
        </button>
      )}
    </Row>
  );
}
